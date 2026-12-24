"""Ataque conjunto da educação (pipeline/educacao_versoes.py): quem guarda a versão no ar e a nova não acha contagem
nem diferença de 1 a 4 pessoas.

As escolas são inventadas, e as versões são o mesmo conjunto com algumas revisadas. Nenhum teste usa rede. As
conferências de Leitor não usam o código do pipeline: partem das tabelas publicadas e do resumo.
"""
import copy
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("pandas")
pytest.importorskip("scipy")

import pyarrow as pa  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402
from test_educacao import (A, B, C, CENSO, D, E, ESCOLAS, EST, ETAPAS, F, FED, GRANDES, INEP, MUN, MUNICIPIOS, PRIV, REGRAS,  # noqa: E402
                           aleatorias, arquivos, cache, esc, gravar_censo, ibge, ler, linhas_do_censo, saida)
from test_inep import NOME_DA_ESCOLA, censo_zip  # noqa: E402

from pipeline import deducao_lp, educacao, educacao_versoes, inep  # noqa: E402
from pipeline.contrato import ErroDeContrato  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
MOTORES = ("intervalos", "programacao_linear")
NOME = {FED: "federal", EST: "estadual", MUN: "municipal", PRIV: "privada"}
CATEGORIAS = [*ETAPAS, educacao.FORA]
COLUNA = dict(REGRAS["censo"]["etapas"])
__all__ = ["cache", "ibge", "saida"]      # as fixtures de test_educacao, usadas aqui também


# --- Duas versões ---------------------------------------------------------------------------------------------


def revisar(escolas, *mudancas):
    """As mesmas escolas com correções: (município, rede, {etapa, "fora" ou "doc": quanto muda}), na primeira da rede."""
    novas = [dict(e) for e in escolas]
    for municipio, rede, quanto in mudancas:
        alvo = next(e for e in novas if (e["municipio"], e["dependencia"]) == (municipio, rede))
        for campo, delta in quanto.items():
            if campo == "doc":
                alvo["QT_DOC_BAS"] += delta
                continue
            if campo != "fora":
                alvo[COLUNA[campo]] += delta
            alvo["QT_MAT_BAS"] += delta
    return novas


class Par:
    """A versão no ar, publicada sozinha, e a candidata, protegida contra ela. Sem o critério de publicação: num
    conjunto deste tamanho, poucas células já passam do limite."""

    def __init__(self, antes, depois, pasta, regras=REGRAS, exigir_lp=True, municipios=None):
        self.dados = [ler(pasta, e, regras=regras) if municipios is None else ler_com(municipios, pasta, e) for e in (antes, depois)]
        self.anos = [educacao.construir_ano(self.dados[0], regras, aplicar_criterio=False)]
        self.no_ar = educacao_versoes.ano_no_ar(2024, self.anos[0].tabelas, self.anos[0].situacao, regras)
        self.anos.append(educacao.construir_ano(self.dados[1], regras, exigir_lp, aplicar_criterio=False, no_ar=self.no_ar))
        self.situacao = self.anos[1].situacao

    def rede(self, municipio, rede, versao=1):
        return next(l for l in self.anos[versao].tabelas["censo_mun_rede"].to_pylist()
                    if (l["codigo"], l["rede"]) == (municipio, NOME[rede]))

    def etapas(self, municipio, rede, versao=1):
        return {l["etapa"]: l["matriculas"] for l in self.anos[versao].tabelas["censo_mun_rede_etapa"].to_pylist()
                if (l["codigo"], l["rede"]) == (municipio, NOME[rede])}


def ler_com(municipios, pasta, escolas):
    arquivo = censo_zip(pasta / "microdados_censo_escolar_2024.zip", 2024, linhas_do_censo(2024, escolas))
    return educacao.ler_censo(arquivo, 2024, CENSO, municipios, REGRAS)


def zero_nos_dois(situacao):
    assert situacao["publicavel"]
    for medida in ("matriculas", "docentes"):
        conjunto = situacao["versoes"]["conjunto"][medida]
        assert conjunto["passou"] and situacao["deducao"][medida]["passou"]
        for motor in MOTORES:
            r = conjunto["motores"][motor]
            assert (r["rodou"], r["reveladas_no_ar"], r["reveladas_na_candidata"], r["diferencas"]) == (True, 0, 0, 0), (medida, motor, r)
        assert conjunto["motores"]["programacao_linear"]["inconclusivas"] == 0


class Leitor:
    """Quem guardou as duas versões, sem o código do pipeline: uma incógnita inteira por versão, município, rede e
    categoria, e cada número publicado é uma igualdade. Conhece também as margens da candidata que o pipeline diz que
    uma página pode mostrar."""

    def __init__(self, par, medida):
        self.par, self.medida = par, medida
        self.categorias = CATEGORIAS if medida == "matriculas" else ["docentes"]
        linhas = sorted({(m, r) for d in par.dados for m, r in zip(d.redes["codigo"], d.redes["rede"].astype(str))})
        self.folhas = [(m, r, c) for m, r in linhas for c in self.categorias]
        self.verdade = [np.array([d.get(f, 0) for f in self.folhas]) for d in (self._verdade(x) for x in par.dados)]
        nos = {}
        for i, (m, r, c) in enumerate(self.folhas):
            for lugar in (m, MUNICIPIOS[m], "BR"):
                for rede in (r, "*"):
                    for categoria in ((c, "FORA" if c == educacao.FORA else "ETAPAS", "*") if medida == "matriculas" else ("*",)):
                        nos.setdefault((lugar, rede, categoria), []).append(i)
        self.nos = {no: np.isin(np.arange(len(self.folhas)), ii).astype(float) for no, ii in nos.items()}
        self.regras = [self._publicado(0), self._publicado(1) + self._margens()]

    def _verdade(self, dados):
        valores = dados.redes[self.categorias].to_numpy()
        return {(m, r, c): int(v) for m, r, linha in zip(dados.redes["codigo"], dados.redes["rede"].astype(str), valores)
                for c, v in zip(self.categorias, linha)}

    def _publicado(self, v):
        """[(vetor sobre as folhas, mínimo, máximo)] do que as tabelas e o resumo de uma versão mostram."""
        saida, ano = [], self.par.anos[v]
        redes = {(l["codigo"], l["rede"]): l for l in ano.tabelas["censo_mun_rede"].to_pylist()}
        for m, r in {(m, r) for m, r, _ in self.folhas}:
            l = redes.get((m, r))
            if l is None:
                saida.append((self.nos[m, r, "*"], 0, 0))
                continue
            valor = l[self.medida]
            # Escola com matrícula e sem docente informado existe: ali o piso de quem lê estaria errado, e vale o verdadeiro.
            piso = min(max(1, l["escolas"], l["turmas"] if self.medida == "matriculas" else 0), int(self.nos[m, r, "*"] @ self.verdade[v]))
            saida.append((self.nos[m, r, "*"], *((piso, np.inf) if valor is None else (valor, valor))))
        if self.medida == "matriculas":
            for l in ano.tabelas["censo_mun_rede_etapa"].to_pylist():
                valor = l["matriculas"]
                saida.append((self.nos[l["codigo"], l["rede"], l["etapa"]], *((1, np.inf) if valor is None else (valor, valor))))
            relacao = ano.situacao["relacao_etapas_total"]
            for campo, categoria in (("qt_mat_bas", "*"), ("diferenca", "FORA"), ("soma_etapas", "ETAPAS")):
                if relacao[campo] is not None:
                    saida.append((self.nos["BR", "*", categoria], relacao[campo], relacao[campo]))
        return saida

    def _margens(self):
        saida, vista, dados = [], self.par.anos[1].vistas[self.medida], self.par.dados[1].redes
        posicoes = np.flatnonzero(dados[self.categorias].to_numpy().ravel())
        for no in vista.margens:
            for c in np.flatnonzero(vista.visivel[no]):
                linha, categoria = divmod(int(posicoes[vista.cubo.primeira[no][c]]), len(self.categorias))
                m = dados["codigo"].iloc[linha]
                chave = (m if "codigo" in no else MUNICIPIOS[m] if "uf" in no else "BR",
                         str(dados["rede"].iloc[linha]) if "rede" in no else "*", self.categorias[categoria] if "etapa" in no else "*")
                valor = self.nos[chave] @ self.verdade[1]
                saida.append((self.nos[chave], valor, valor))
        if self.medida == "matriculas":     # quem lê sabe em que rede existe curso fora das etapas
            for i, (m, r, c) in enumerate(self.folhas):
                if c == educacao.FORA:
                    tem = self.verdade[1][i] > 0
                    saida.append((np.eye(len(self.folhas))[i], int(tem), np.inf if tem else 0))
        return saida

    def somas_visiveis_nas_duas(self):
        """Diferença de cada soma que se monta só com células visíveis nas duas versões."""
        exatas = []
        for regras in self.regras:
            exata = {}
            for vetor, minimo, maximo in regras:
                if minimo == maximo:
                    exata[vetor.tobytes()] = minimo
            exatas.append(exata)
        saida = {}
        for no, vetor in self.nos.items():
            valores = []
            for exata in exatas:
                partes = [self.nos[m, r, "*"] for m, r in sorted({self.folhas[i][:2] for i in np.flatnonzero(vetor)})]
                folhas = [np.eye(len(self.folhas))[i] for i in np.flatnonzero(vetor)]
                for grupo in ([vetor], partes if no[2] == "*" else folhas, folhas):
                    if all(p.tobytes() in exata for p in grupo):
                        valores.append(sum(exata[p.tobytes()] for p in grupo))
                        break
            if len(valores) == 2:
                saida[no] = valores[1] - valores[0]
        return saida

    def alvos(self):
        """Tudo o que não pode ficar exato: a diferença de 1 a 4 de qualquer soma e a contagem de 1 a 4 de cada versão."""
        n, saida = len(self.folhas), []
        for no, vetor in self.nos.items():
            antes, depois = (int(vetor @ v) for v in self.verdade)
            if 1 <= abs(depois - antes) <= 4:
                saida.append((f"diferença em {no}", np.concatenate([-vetor, vetor])))
            for v, valor in enumerate((antes, depois)):
                if 1 <= valor <= 4:
                    saida.append((f"contagem da versão {v} em {no}", np.concatenate([vetor if i == v else np.zeros(n) for i in (0, 1)])))
        return saida

    def conferir(self):
        """Acha o menor e o maior valor inteiro de cada alvo com as duas versões juntas. Devolve quantos conferiu."""
        from scipy.optimize import Bounds, LinearConstraint, milp
        n = len(self.folhas)
        linhas = [(np.concatenate([vetor if i == v else np.zeros(n) for i in (0, 1)]), minimo, maximo)
                  for v in (0, 1) for vetor, minimo, maximo in self.regras[v]]
        a, minimo, maximo = (np.array(x, float) for x in zip(*linhas))
        verdade = a @ np.concatenate(self.verdade)
        assert ((verdade >= minimo) & (verdade <= maximo)).all(), "o publicado não bate com o verdadeiro"
        alvos = self.alvos()
        for nome, alvo in alvos:
            extremos = []
            for sinal in (1, -1):
                r = milp(sinal * alvo, constraints=LinearConstraint(a, minimo, maximo), integrality=np.ones(2 * n),
                         bounds=Bounds(0, 20_000))
                assert r.status == 0, (nome, r.message)
                extremos.append(round(sinal * r.fun))
            assert extremos[0] < extremos[1], (self.medida, nome, extremos)
        return len(alvos)


def sem_diferenca_a_vista(par):
    for medida in ("matriculas", "docentes"):
        expostas = {no: d for no, d in Leitor(par, medida).somas_visiveis_nas_duas().items() if 1 <= abs(d) <= 4}
        assert not expostas, (medida, expostas)


# --- Diferenças entre versões ---------------------------------------------------------------------------------


def test_sem_a_versao_no_ar_a_revisao_de_uma_escola_sairia_por_subtracao(tmp_path):
    # O problema que o módulo resolve: cada versão passa sozinha, e as duas juntas entregam a correção de 3 matrículas.
    antes, depois = (educacao.construir_ano(ler(tmp_path, e), REGRAS, aplicar_criterio=False).tabelas["censo_mun_rede"].to_pylist()
                     for e in (ESCOLAS, revisar(ESCOLAS, (C, EST, {"medio": 3}))))
    valores = [next(l["matriculas"] for l in t if (l["codigo"], l["rede"]) == (C, "estadual")) for t in (antes, depois)]
    assert valores[1] - valores[0] == 3


@pytest.mark.parametrize("campo, delta", [("medio", 3), ("medio", -4), ("doc", 1), ("doc", -2)])
def test_diferenca_direta_de_1_a_4_some_da_candidata(campo, delta, tmp_path):
    par = Par(ESCOLAS, revisar(ESCOLAS, (C, EST, {campo: delta})), tmp_path)
    antes, depois = par.rede(C, EST, 0), par.rede(C, EST)
    medida = "docentes" if campo == "doc" else "matriculas"
    assert antes[medida] is not None and depois[medida] is None
    if campo != "doc":
        assert par.etapas(C, EST, 0)["medio"] == 120 and par.etapas(C, EST)["medio"] is None
    zero_nos_dois(par.situacao)
    sem_diferenca_a_vista(par)
    assert Leitor(par, medida).conferir() > 0


def test_diferenca_de_5_ou_mais_continua_visivel(tmp_path):
    par = Par(ESCOLAS, revisar(ESCOLAS, (C, EST, {"medio": 9, "doc": 6})), tmp_path)
    assert (par.rede(C, EST)["matriculas"], par.rede(C, EST)["docentes"]) == \
        (par.rede(C, EST, 0)["matriculas"] + 9, par.rede(C, EST, 0)["docentes"] + 6)
    zero_nos_dois(par.situacao)


@pytest.mark.parametrize("mudancas, no", [
    # Duas etapas da mesma rede, +7 e -5: cada uma pode aparecer, e o total da rede muda 2.
    ([(C, EST, {"medio": 7, "fund_finais": -5})], (C, "estadual", "*")),
    # A mesma etapa em duas redes: município e etapa não está em tabela nem em margem, mas soma-se com o que aparece.
    ([(C, EST, {"medio": 40, "eja": 7}), (C, MUN, {"infantil": 60, "eja": -5})], (C, "*", "eja")),
    # Dois municípios da mesma rede: só a margem da UF e as de cima mudam 1.
    ([(C, EST, {"medio": 7}), (B, EST, {"medio": -6})], ("RO", "estadual", "medio")),
    ([(C, EST, {"doc": 7}), (B, EST, {"doc": -6})], ("RO", "estadual", "*")),
    ([(C, EST, {"doc": 9}), (C, MUN, {"doc": -6})], (C, "*", "*")),
])
def test_diferenca_em_cadeia_pelas_somas(mudancas, no, tmp_path):
    par = Par(ESCOLAS, revisar(ESCOLAS, *mudancas), tmp_path)
    medida = "docentes" if any("doc" in q for _, _, q in mudancas) else "matriculas"
    leitor = Leitor(par, medida)
    antes, depois = (int(leitor.nos[no] @ v) for v in leitor.verdade)
    assert 1 <= abs(depois - antes) <= 4
    zero_nos_dois(par.situacao)
    sem_diferenca_a_vista(par)
    assert leitor.conferir() > 0


@pytest.mark.parametrize("rede, mudanca", [
    ((C, PRIV), {"fora": 2, "infantil": 5}),            # 25 -> 27, com o total mudando 7
    ((C, PRIV), {"fora": -3, "infantil": -6}),
    ((C, EST), {"fora": 4, "medio": 6}),                # nasce: na versão no ar a conta dá exatamente zero
    ((A, PRIV), {"fora": -12, "infantil": 9}),          # some por inteiro, e o total muda 3
    ((C, PRIV), {"fora": 2}),
])
def test_diferenca_pequena_fora_das_etapas(rede, mudanca, tmp_path):
    par = Par(ESCOLAS, revisar(ESCOLAS, (*rede, mudanca)), tmp_path)
    zero_nos_dois(par.situacao)
    sem_diferenca_a_vista(par)
    if abs(mudanca["fora"]) <= 4:
        total, partes = par.rede(*rede)["matriculas"], par.etapas(*rede).values()
        assert total is None or None in partes
    assert Leitor(par, "matriculas").conferir() > 0


def test_total_nacional_do_resumo_tambem_e_subtraido(tmp_path):
    # O resumo publica o total de matrículas e quantas ficam fora das etapas. Uma escola que muda 3 muda os dois.
    par = Par(ESCOLAS, revisar(ESCOLAS, (C, PRIV, {"fora": 3})), tmp_path)
    antes, depois = (a.situacao["relacao_etapas_total"] for a in par.anos)
    assert antes["qt_mat_bas"] and antes["diferenca"] and antes["soma_etapas"]
    assert depois["qt_mat_bas"] is None and depois["diferenca"] is None
    # Só a soma das etapas, que não mudou, continua.
    assert depois["soma_etapas"] in (None, antes["soma_etapas"])
    # O total muda 10, visível; fora das etapas, 3: a diferença some do resumo, e com ela a soma que a devolveria.
    par = Par(ESCOLAS, revisar(ESCOLAS, (C, PRIV, {"fora": 3, "infantil": 7})), tmp_path)
    depois = par.situacao["relacao_etapas_total"]
    assert depois["diferenca"] is None and None in (depois["qt_mat_bas"], depois["soma_etapas"])
    zero_nos_dois(par.situacao)


def test_revisao_grande_deixa_o_resumo_inteiro(tmp_path):
    par = Par(ESCOLAS, revisar(ESCOLAS, (C, PRIV, {"fora": 30, "infantil": 70})), tmp_path)
    depois = par.situacao["relacao_etapas_total"]
    assert depois == par.dados[1].relacao and None not in depois.values()


def ponte(deltas):
    """Docentes de quatro municípios em que as células que mudam formam a ponte de test_educacao.ponte: a soma das
    linhas de A e B menos as redes federal e estadual sobra a municipal de B, e nenhum intervalo sozinho a alcança."""
    base = {(m, r): 30 + 7 * i for i, (m, r) in enumerate((m, r) for m in (A, B, C, D) for r in (FED, EST, MUN, PRIV))}
    return [esc(m, r, ai=4000 + 100 * i, af=3000, doc=d + deltas.get((m, r), 0)) for i, ((m, r), d) in enumerate(base.items())]


PONTE = {(A, FED): 4, (A, EST): 4, (B, FED): 4, (B, EST): 4, (B, MUN): 3, (C, MUN): 4, (D, MUN): 4, (C, PRIV): 4, (D, PRIV): 4}


def test_diferenca_que_so_a_programacao_linear_acha_tambem_e_protegida(tmp_path):
    par = Par(ponte({}), ponte(PONTE), tmp_path)
    rodadas = par.situacao["deducao"]["docentes"]["rodadas"]
    assert rodadas[0] == {"ocultas": 9, "intervalos": 0, "programacao_linear": 1}
    assert len(rodadas) > 1 and (rodadas[-1]["ocultas"] > 9 or par.situacao["deducao"]["docentes"]["margens_que_nao_podem_ser_publicadas"] > 0)
    assert par.rede(B, MUN, 0)["docentes"] is not None and par.rede(B, MUN)["docentes"] is None
    zero_nos_dois(par.situacao)
    assert Leitor(par, "docentes").conferir() >= 9


# Oito UFs com três municípios cada, as quatro redes em todos e nenhuma célula pequena: tudo fica visível no ar.
UFS_DO_PAIS = {"11": "RO", "12": "AC", "13": "AM", "14": "RR", "15": "PA", "16": "AP", "17": "TO", "21": "MA"}
PAIS = {f"{uf}{n:05d}": sigla for uf, sigla in UFS_DO_PAIS.items() for n in (10, 20, 30)}


def pais():
    escolas = []
    for i, m in enumerate(PAIS, 1):
        escolas += [esc(m, FED, med=60 + 7 * i, eja=31 + i, fora=20 + i), esc(m, EST, af=300 + 11 * i, med=500 + 13 * i, eja=80 + i),
                    esc(m, MUN, inf=400 + 17 * i, ai=700 + 19 * i, af=250 + i, eja=60 + 3 * i), esc(m, PRIV, inf=90 + i, ai=120 + 5 * i, med=70 + i)]
    return escolas


@pytest.mark.parametrize("campo", ["fund_iniciais", "doc"])
def test_margem_escondida_nao_se_refaz_pelas_de_baixo(campo, tmp_path):
    # Rondônia muda 3, o Acre 7: o Brasil muda 10 e continua conhecido, e Rondônia sairia dele menos as outras UFs. Outra
    # UF precisa ser fechada também, e em todos os níveis: a UF se refaz pelos municípios, pelas redes e pelas etapas.
    municipios = list(PAIS)
    par = Par(pais(), revisar(pais(), (municipios[0], MUN, {campo: 3}), (municipios[3], MUN, {campo: 7})), tmp_path, municipios=PAIS)
    zero_nos_dois(par.situacao)
    medida = "docentes" if campo == "doc" else "matriculas"
    deducao = par.situacao["deducao"][medida]
    assert len(deducao["rodadas"]) - 1 <= 3
    # Só o necessário: a rede corrigida e uma de outra UF, com as etapas delas e uma que faça par.
    assert deducao["rodadas"][-1]["ocultas"] <= (16 if medida == "matriculas" else 6)


def test_celula_oculta_no_ar_continua_oculta(tmp_path):
    # A estadual de A tem 3 na EJA, e outra etapa some com ela. Se a EJA vai a zero, nada mais pediria esconder a outra:
    # mostrá-la entregaria, com o total antigo, o 3 que a versão no ar escondeu.
    par = Par(ESCOLAS, revisar(ESCOLAS, (A, EST, {"eja": -3, "medio": 50})), tmp_path)
    antes, depois = par.etapas(A, EST, 0), par.etapas(A, EST)
    ocultas = {e for e, v in antes.items() if v is None}
    assert "eja" in ocultas and len(ocultas) >= 2
    assert depois["eja"] == 0 and all(depois[e] is None for e in ocultas - {"eja"})
    zero_nos_dois(par.situacao)
    assert Leitor(par, "matriculas").conferir() > 0


# --- Rede que nasce ou desaparece -----------------------------------------------------------------------------


@pytest.mark.parametrize("nova, oculta", [(esc(C, FED, med=3, doc=2, tur=1), True), (esc(C, FED, med=70, eja=20, doc=11), False)])
def test_rede_que_nasce(nova, oculta, tmp_path):
    par = Par(ESCOLAS, ESCOLAS + [nova], tmp_path)
    assert (par.rede(C, FED)["matriculas"] is None, par.rede(C, FED)["docentes"] is None) == (oculta, oculta)
    zero_nos_dois(par.situacao)
    sem_diferenca_a_vista(par)
    leitor = Leitor(par, "matriculas")
    assert leitor.conferir() > 0 and Leitor(par, "docentes").conferir() > 0


@pytest.mark.parametrize("municipio, rede", [(B, PRIV), (C, PRIV)])       # 2 matrículas e 1 docente; 99 e 12
def test_rede_que_desaparece(municipio, rede, tmp_path):
    restam = [e for e in ESCOLAS if (e["municipio"], e["dependencia"]) != (municipio, rede)]
    par = Par(ESCOLAS, restam, tmp_path)
    assert not any((l["codigo"], l["rede"]) == (municipio, NOME[rede]) for l in par.anos[1].tabelas["censo_mun_rede"].to_pylist())
    zero_nos_dois(par.situacao)
    sem_diferenca_a_vista(par)
    assert Leitor(par, "matriculas").conferir() > 0 and Leitor(par, "docentes").conferir() > 0


# --- O que a versão no ar deixa ver ---------------------------------------------------------------------------


def test_versao_no_ar_entra_so_com_o_que_mostra(tmp_path):
    dados = ler(tmp_path, ESCOLAS)
    ano = educacao.construir_ano(dados, REGRAS, aplicar_criterio=False)
    no_ar = educacao_versoes.ano_no_ar(2024, ano.tabelas, ano.situacao, REGRAS)
    vista, linha, posicoes = educacao.vista_das_matriculas(dados.redes, 5)
    juntas = educacao_versoes.alinhar("matriculas", dados.redes, vista, no_ar, 5)
    folha = educacao.MUN_REDE_ETAPA
    lo, hi = juntas.lo[folha], juntas.hi[folha]
    onde = {(dados.redes["codigo"][i], str(dados.redes["rede"][i]), CATEGORIAS[j]): n
            for n, (i, j) in enumerate(zip(*np.divmod(juntas.posicoes, 6)))}
    # Tudo visível: a diferença para o total é conhecida exatamente, e a rede sem ela nem tem a célula (vale zero).
    visiveis = {(l["codigo"], l["rede"], l["etapa"]): l["matriculas"] for l in ano.tabelas["censo_mun_rede_etapa"].to_pylist()}
    assert None not in [visiveis[E, "federal", e] for e in ETAPAS]
    assert (lo[onde[E, "federal", "fora_das_etapas"]], hi[onde[E, "federal", "fora_das_etapas"]]) == (300, 300)
    assert (C, "municipal", "fora_das_etapas") not in onde
    # Uma etapa oculta: a diferença pode ser zero, e quem lê não sabe. A etapa oculta tem ao menos uma pessoa.
    assert None in [visiveis[A, "federal", e] for e in ETAPAS]
    assert lo[onde[A, "federal", "fora_das_etapas"]] == 0 and hi[onde[A, "federal", "fora_das_etapas"]] > 10**9
    assert lo[onde[B, "privada", "infantil"]] == 1 and hi[onde[B, "privada", "infantil"]] > 10**9
    # O total nacional e a diferença nacional vêm do resumo.
    assert juntas.lo[()][0] == juntas.hi[()][0] == dados.relacao["qt_mat_bas"]
    assert dados.relacao["diferenca"] in juntas.lo["grupo",].tolist()


def test_rede_oculta_no_ar_tem_ao_menos_uma_matricula_por_turma(tmp_path):
    escolas = ESCOLAS + [esc(D, FED, inf=4, doc=3, tur=3)]
    dados = ler(tmp_path, escolas)
    ano = educacao.construir_ano(dados, REGRAS, aplicar_criterio=False)
    no_ar = educacao_versoes.ano_no_ar(2024, ano.tabelas, ano.situacao, REGRAS)
    for medida, vista, piso in (("matriculas", educacao.vista_das_matriculas(dados.redes, 5)[0], 3),
                                ("docentes", educacao.vista_dos_docentes(dados.redes, 5)[0], 1)):
        juntas = educacao_versoes.alinhar(medida, dados.redes, vista, no_ar, 5)
        celula = [i for i, linha in enumerate(juntas.linhas) if (dados.redes["codigo"][linha], dados.redes["rede"][linha]) == (D, "federal")]
        assert juntas.lo[educacao.MUN_REDE][celula].tolist() == [piso] and juntas.escondida[educacao.MUN_REDE][celula].all()


def test_versao_no_ar_sem_a_tabela_das_etapas(tmp_path):
    dados = [ler(tmp_path, e) for e in (ESCOLAS, revisar(ESCOLAS, (C, EST, {"medio": 3})))]
    ano = educacao.construir_ano(dados[0], REGRAS, aplicar_criterio=False)
    so_redes = {"censo_mun_rede": ano.tabelas["censo_mun_rede"]}
    situacao = ano.situacao | {"nao_publicados": {"censo_mun_rede_etapa": "não passou"}}
    no_ar = educacao_versoes.ano_no_ar(2024, so_redes, situacao, REGRAS)
    novo = educacao.construir_ano(dados[1], REGRAS, aplicar_criterio=False, no_ar=no_ar)
    zero_nos_dois(novo.situacao)
    linha = next(l for l in novo.tabelas["censo_mun_rede"].to_pylist() if (l["codigo"], l["rede"]) == (C, "estadual"))
    assert linha["matriculas"] is None


def trocar(tabela, coluna, filtro, valor):
    """A tabela com um valor trocado na primeira linha que passa no filtro."""
    linhas = tabela.to_pylist()
    next(l for l in linhas if filtro(l))[coluna] = valor
    return pa.Table.from_pylist(linhas, schema=tabela.schema)


@pytest.mark.parametrize("tid, coluna, filtro, valor, mensagem", [
    ("censo_mun_rede", "matriculas", lambda l: l["matriculas"] is None, 3, "de 1 a 4"),
    ("censo_mun_rede", "matriculas", lambda l: (l["codigo"], l["rede"]) == (C, "privada"), 20, "menor que a soma"),
    ("censo_mun_rede", "escolas", lambda l: True, None, "nulo em escolas"),
    ("censo_mun_rede", "rede", lambda l: l["rede"] == "privada", "municipal", "repetida"),
    ("censo_mun_rede", "ano", lambda l: True, 2023, "outro ano"),
    ("censo_mun_rede_etapa", "codigo", lambda l: True, C, "etapa"),
])
def test_versao_no_ar_incoerente_e_recusada(tid, coluna, filtro, valor, mensagem, tmp_path):
    ano = educacao.construir_ano(ler(tmp_path, ESCOLAS), REGRAS, aplicar_criterio=False)
    tabelas = ano.tabelas | {tid: trocar(ano.tabelas[tid], coluna, filtro, valor)}
    with pytest.raises(educacao_versoes.ErroDeVersoes, match=mensagem):
        educacao_versoes.ano_no_ar(2024, tabelas, ano.situacao, REGRAS)


def test_versao_no_ar_que_ja_revela_uma_contagem_para_tudo(tmp_path):
    # Se alguém mostrasse a etapa complementar da estadual de A, a EJA (3) sairia por subtração na própria versão.
    dados = ler(tmp_path, ESCOLAS)
    ano = educacao.construir_ano(dados, REGRAS, aplicar_criterio=False)
    tabela = ano.tabelas["censo_mun_rede_etapa"]
    verdade = dados.redes.set_index(["codigo", "rede"]).loc[(A, "estadual")]
    for l in [l for l in tabela.to_pylist() if (l["codigo"], l["rede"]) == (A, "estadual") and l["matriculas"] is None and l["etapa"] != "eja"]:
        tabela = trocar(tabela, "matriculas", lambda x: (x["codigo"], x["rede"], x["etapa"]) == (A, "estadual", l["etapa"]), int(verdade[l["etapa"]]))
    # Com o total nacional menos o resto, e uma pessoa ao menos na EJA, a diferença ainda poderia ser de curso técnico:
    # aqui o total da rede é trocado para não sobrar dúvida, 1 na EJA e 0 fora das etapas.
    redes = trocar(ano.tabelas["censo_mun_rede"], "matriculas", lambda x: (x["codigo"], x["rede"]) == (A, "estadual"), 551)
    situacao = copy.deepcopy(ano.situacao)
    situacao["relacao_etapas_total"] |= {"qt_mat_bas": None, "diferenca": None, "soma_etapas": None}
    no_ar = educacao_versoes.ano_no_ar(2024, ano.tabelas | {"censo_mun_rede_etapa": tabela, "censo_mun_rede": redes}, situacao, REGRAS)
    with pytest.raises(educacao_versoes.ErroDeVersoes, match="Versão no ar.*sozinha.*1 contagem"):
        educacao.construir_ano(dados, REGRAS, aplicar_criterio=False, no_ar=no_ar)


# --- Ataque independente --------------------------------------------------------------------------------------


def revisao_aleatoria(escolas, semente):
    """Algumas escolas mudam de 1 a 4 numa etapa, fora delas ou nos docentes; uma ou outra muda muito, some ou nasce."""
    rng, novas = np.random.default_rng(1000 + semente), [dict(e) for e in escolas]
    for e in rng.permutation(len(novas))[:7]:
        campo = ["infantil", "fund_iniciais", "fund_finais", "medio", "eja", "fora", "doc"][rng.integers(7)]
        delta = int(rng.choice([-9, -4, -3, -2, -1, 1, 2, 3, 4, 6]))
        alvo = novas[e]
        atual = alvo["QT_DOC_BAS"] if campo == "doc" else alvo["QT_MAT_BAS"] - sum(alvo[c] for c in COLUNA.values()) \
            if campo == "fora" else alvo[COLUNA[campo]]
        delta = max(delta, -atual)
        if campo == "doc":
            alvo["QT_DOC_BAS"] += delta
            continue
        if campo != "fora":
            alvo[COLUNA[campo]] += delta
        alvo["QT_MAT_BAS"] += delta
    for e in novas:
        e["QT_TUR_BAS"] = min(e["QT_TUR_BAS"], e["QT_MAT_BAS"])
    del novas[int(rng.integers(len(novas)))]
    return novas + [esc(C, FED, med=int(rng.integers(1, 9)), doc=2, tur=1)]


@pytest.mark.parametrize("semente", [2, 3, 11, 108])
def test_programa_inteiro_independente_nao_fixa_contagem_nem_diferenca(semente, tmp_path):
    escolas = aleatorias(semente)
    par = Par(escolas, revisao_aleatoria(escolas, semente), tmp_path)
    zero_nos_dois(par.situacao)
    sem_diferenca_a_vista(par)
    assert Leitor(par, "matriculas").conferir() > 20 and Leitor(par, "docentes").conferir() > 5


# --- Motores e falhas -----------------------------------------------------------------------------------------


def test_reforco_esgotado_nao_vira_tabela(tmp_path):
    regras = copy.deepcopy(REGRAS)
    regras["supressao"]["reforco_max_rodadas"] = 0
    with pytest.raises(educacao.ErroDeDeducao, match="2024, docentes, com a versão no ar: .*programacao_linear.*1"):
        Par(ponte({}), ponte(PONTE), tmp_path, regras)


def test_sem_a_programacao_linear_o_conjunto_nao_e_publicavel(tmp_path, monkeypatch):
    dados = [ler(tmp_path, e) for e in (ESCOLAS, revisar(ESCOLAS, (C, EST, {"medio": 3})))]
    ano = educacao.construir_ano(dados[0], REGRAS, aplicar_criterio=False)
    no_ar = educacao_versoes.ano_no_ar(2024, ano.tabelas, ano.situacao, REGRAS)
    monkeypatch.setitem(sys.modules, "scipy", None)
    monkeypatch.setitem(sys.modules, "scipy.optimize", None)
    with pytest.raises(educacao.ErroDeDeducao, match="programação linear não pôde rodar"):
        educacao.construir_ano(dados[1], REGRAS, exigir_lp=True, no_ar=no_ar)
    situacao = educacao.construir_ano(dados[1], REGRAS, exigir_lp=False, no_ar=no_ar).situacao
    assert situacao["publicavel"] is False
    conjunto = situacao["versoes"]["conjunto"]["matriculas"]
    assert not conjunto["passou"] and conjunto["motores"]["programacao_linear"] == {"rodou": False}


def test_o_que_o_motor_nao_decide_e_provado_ou_conta_contra(tmp_path, monkeypatch):
    original = deducao_lp.atacar

    def desistir(*args, **kwargs):
        r = original(*args, **kwargs)
        r["detalhe"]["inconclusivas"] += 7
        return r
    # O motor desiste de sete células que são seguras: cada uma que sobra é decidida à parte, e o ano passa.
    monkeypatch.setattr(deducao_lp, "atacar", desistir)
    par = Par.__new__(Par)
    dados = [ler(tmp_path, e) for e in (ESCOLAS, revisar(ESCOLAS, (C, EST, {"medio": 3})))]
    monkeypatch.setattr(deducao_lp, "atacar", original)
    ano = educacao.construir_ano(dados[0], REGRAS, aplicar_criterio=False)
    par.no_ar = educacao_versoes.ano_no_ar(2024, ano.tabelas, ano.situacao, REGRAS)
    monkeypatch.setattr(deducao_lp, "atacar", desistir)
    zero_nos_dois(educacao.construir_ano(dados[1], REGRAS, aplicar_criterio=False, no_ar=par.no_ar).situacao)
    # Se nem à parte dá para decidir, conta como revelada.
    monkeypatch.setattr(deducao_lp.Programa, "resolver", lambda self, *a, **k: (None, 1))
    regras = copy.deepcopy(REGRAS)
    regras["supressao"]["reforco_max_rodadas"] = 0
    with pytest.raises(educacao.ErroDeDeducao, match="inconclusiva"):
        educacao.construir_ano(dados[1], regras, aplicar_criterio=False, no_ar=par.no_ar)


def test_diferenca_revelada_que_nao_foi_localizada_nao_vira_zero(tmp_path, monkeypatch):
    monkeypatch.setattr(educacao_versoes, "_sobreviventes", lambda *a: np.zeros(0, dtype=np.int64))
    with pytest.raises(educacao.ErroDeDeducao, match="docentes, com a versão no ar: .*não foi localizada"):
        Par(ponte({}), ponte(PONTE), tmp_path)


def test_criterio_de_publicacao_e_reavaliado_depois_do_reforco(tmp_path):
    regras, escolas = copy.deepcopy(REGRAS), ESCOLAS + GRANDES
    dados = [ler(tmp_path, e) for e in (escolas, revisar(escolas, *[(m, EST, {"medio": 3}) for m in list(MUNICIPIOS)[-6:]]))]
    antes = educacao.construir_ano(dados[0], regras)
    assert antes.situacao["nao_publicados"] == {} == educacao.construir_ano(dados[1], regras).situacao["nao_publicados"]
    no_ar = educacao_versoes.ano_no_ar(2024, antes.tabelas, antes.situacao, regras)
    novo = educacao.construir_ano(dados[1], regras, no_ar=no_ar)
    zero_nos_dois(novo.situacao)
    assert "do total oculto" in novo.situacao["nao_publicados"]["censo_mun_rede"] and novo.tabelas == {}


# --- Pastas e linha de comando --------------------------------------------------------------------------------


def outro_cache(cache, pasta, escolas, ano=2024):
    """Uma cópia do cache em que o INEP republicou um ano."""
    pasta.mkdir()
    for p in cache.iterdir():
        (pasta / p.name).write_bytes(p.read_bytes())
    nome = next(i["nome"] for i in inep.esperados(INEP) if i.get("ano") == ano)
    gravar_censo(pasta / nome, ano, escolas)
    dados, indice = (pasta / nome).read_bytes(), json.loads((pasta / inep.INDICE).read_text(encoding="utf-8"))
    indice[nome] |= {"bytes": len(dados), "sha256": hashlib.sha256(dados).hexdigest()}
    (pasta / inep.INDICE).write_text(json.dumps(indice), encoding="utf-8")
    return pasta


def escolas_de(ano):
    """As que a fixture `cache` usa em cada ano."""
    return ESCOLAS + GRANDES + [esc(E, MUN, ai=ano - 2000)]


def rodar(cache, ibge, saida, *mais):
    return educacao.main(["construir", "--cache", str(cache), "--municipios", str(ibge), "--saida", str(saida), *mais])


def resumo_de(pasta):
    return json.loads((pasta / "educacao.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def republicado(cache, tmp_path_factory):
    # O ano de 2024 com três correções pequenas em redes pequenas perto das de São Paulo, para passar no critério.
    escolas = revisar(escolas_de(2024), (C, EST, {"medio": 3}), (F, PRIV, {"fora": 2, "infantil": 6}), (D, MUN, {"doc": -2}))
    return outro_cache(cache, tmp_path_factory.mktemp("republicado") / "inep", escolas)


@pytest.fixture(scope="module")
def segunda(saida, republicado, ibge, tmp_path_factory):
    """A segunda versão, contra a primeira, num processo à parte, como no uso real."""
    pasta = tmp_path_factory.mktemp("segunda") / "educacao"
    r = subprocess.run([sys.executable, "-m", "pipeline.educacao", "construir", "--cache", str(republicado), "--municipios", str(ibge),
                        "--saida", str(pasta), "--no-ar", str(saida)], cwd=RAIZ, capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "EXIGIR_SIH": "1", "PYTHONIOENCODING": "utf-8"})
    assert r.returncode == 0, r.stdout + r.stderr
    return pasta


def test_comando_com_a_versao_no_ar_de_ponta_a_ponta(saida, segunda):
    antes, depois, resumo = arquivos(saida), arquivos(segunda), resumo_de(segunda)
    assert set(antes) == set(depois) and resumo["publicavel"] is True
    mudaram = {n for n in antes if antes[n] != depois[n]}
    assert mudaram == {"educacao.json", "ano=2024/censo_mun_rede.parquet", "ano=2024/censo_mun_rede_etapa.parquet"}
    for ano in (*range(2019, 2024), 2025):
        assert resumo["anos"][str(ano)]["versoes"]["situacao"] == "identico"
        assert {k: v for k, v in resumo["anos"][str(ano)].items() if k != "versoes"} == resumo_de(saida)["anos"][str(ano)]
    versoes = resumo["anos"]["2024"]["versoes"]
    assert versoes["situacao"] == "recalculado" and "SHA-256" in versoes["motivo"]
    zero_nos_dois(resumo["anos"]["2024"])
    assert resumo["versoes"]["no_ar"]["educacao_json_sha256"] == hashlib.sha256(antes["educacao.json"]).hexdigest()
    for nome, dados in depois.items():
        for proibido in (NOME_DA_ESCOLA.encode(), b"contagem_pequena", b"complementar", educacao.FORA.encode()):
            assert proibido not in dados, (nome, proibido)
    # O que é de cada arquivo continua conferível.
    for nome, item in resumo["arquivos"].items():
        assert (item["bytes"], item["sha256"]) == (len(depois[nome]), hashlib.sha256(depois[nome]).hexdigest())


def test_sem_diferenca_de_1_a_4_nos_arquivos_publicados(saida, segunda):
    for tid, chave, medidas in (("censo_mun_rede", ("codigo", "rede"), ("matriculas", "docentes")),
                                ("censo_mun_rede_etapa", ("codigo", "rede", "etapa"), ("matriculas",))):
        antes, depois = ({tuple(l[c] for c in chave): l for l in pq.read_table(p / f"ano=2024/{tid}.parquet").to_pylist()} for p in (saida, segunda))
        for c in antes.keys() & depois.keys():
            for m in medidas:
                assert None in (antes[c][m], depois[c][m]) or not 1 <= abs(depois[c][m] - antes[c][m]) <= 4, (c, m)


def test_segunda_versao_e_deterministica_e_a_terceira_reaproveita_todos_os_anos(saida, segunda, republicado, ibge, tmp_path, capsys, monkeypatch):
    de_novo = tmp_path / "de-novo"
    assert rodar(republicado, ibge, de_novo, "--no-ar", str(saida)) == 0 and arquivos(de_novo) == arquivos(segunda)
    # A segunda registra as regras com que foi calculada: agora nenhum ano precisa ser refeito.
    monkeypatch.setattr(educacao, "construir_ano", lambda *a, **k: pytest.fail("nenhum ano deveria ser recalculado"))
    terceira = tmp_path / "terceira"
    assert rodar(republicado, ibge, terceira, "--no-ar", str(segunda)) == 0
    antes, depois, resumo = arquivos(segunda), arquivos(terceira), resumo_de(terceira)
    assert {n for n in antes if antes[n] != depois[n]} == {"educacao.json"}
    assert {a["versoes"]["situacao"] for a in resumo["anos"].values()} == {"reaproveitado"} and resumo["publicavel"] is True
    assert "2024: igual à versão no ar" in capsys.readouterr().out


def test_2025_republicado_no_esquema_v2_passa_pelo_ataque(segunda, republicado, ibge, tmp_path):
    escolas = revisar(escolas_de(2025), (C, EST, {"medio": 3}), (F, PRIV, {"fora": 2, "infantil": 6}), (D, MUN, {"doc": -2}))
    terceira = tmp_path / "terceira"
    assert rodar(outro_cache(republicado, tmp_path / "inep", escolas, 2025), ibge, terceira, "--no-ar", str(segunda)) == 0
    antes, depois, anos = arquivos(segunda), arquivos(terceira), resumo_de(terceira)["anos"]
    assert {n for n in antes if antes[n] != depois[n]} == {"educacao.json", "ano=2025/censo_mun_rede.parquet", "ano=2025/censo_mun_rede_etapa.parquet"}
    assert {a: s["versoes"]["situacao"] for a, s in anos.items()} == {**{str(a): "reaproveitado" for a in range(2019, 2025)}, "2025": "recalculado"}
    zero_nos_dois(anos["2025"])


def test_ano_v2_que_a_versao_no_ar_nao_tem_entra_como_novo_sem_mexer_nos_outros(cache, ibge, segunda, republicado, tmp_path):
    # A versão no ar é de antes de 2025, e registra as regras: os anos do v1 ficam como estão.
    no_ar = copiar(segunda, tmp_path / "no-ar")
    editar(no_ar, lambda r: (r["anos"].pop("2025"), r["fontes"].pop("microdados_censo_escolar_2025_.zip"),
                             [r["arquivos"].pop(n) for n in list(r["arquivos"]) if "2025" in n]))
    for p in (no_ar / "ano=2025").iterdir():
        p.unlink()
    assert rodar(republicado, ibge, tmp_path / "nova", "--no-ar", str(no_ar)) == 0
    anos = resumo_de(tmp_path / "nova")["anos"]
    assert {a: s["versoes"]["situacao"] for a, s in anos.items()} == {**{str(a): "reaproveitado" for a in range(2019, 2025)}, "2025": "novo"}
    depois = arquivos(tmp_path / "nova")
    assert {n for n, d in arquivos(segunda).items() if d != depois[n]} == {"educacao.json"}


def test_versao_no_ar_pode_ser_a_propria_pasta_de_saida(segunda, saida, republicado, ibge, tmp_path):
    pasta = tmp_path / "educacao"
    for nome, dados in arquivos(saida).items():
        (pasta / nome).parent.mkdir(parents=True, exist_ok=True)
        (pasta / nome).write_bytes(dados)
    assert rodar(republicado, ibge, pasta, "--no-ar", str(pasta)) == 0 and arquivos(pasta) == arquivos(segunda)


def test_regra_mudada_recalcula_e_passa_pelo_ataque(segunda, republicado, tmp_path):
    regras = copy.deepcopy(REGRAS)
    regras["supressao"]["reforco_max_rodadas"] = 14
    municipios = MUNICIPIOS
    resumo = educacao.construir(republicado, municipios, tmp_path / "nova", regras, exigir_lp=True, no_ar=segunda)
    assert {a["versoes"]["situacao"] for a in resumo["anos"].values()} == {"recalculado"}
    assert "regras" in resumo["anos"]["2020"]["versoes"]["motivo"]
    for situacao in resumo["anos"].values():
        zero_nos_dois(situacao)
    # Mesmos dados e mesma célula oculta: nada muda para quem lê.
    assert {n for n, d in arquivos(tmp_path / "nova").items() if d != arquivos(segunda)[n]} == {"educacao.json"}


def test_ano_que_a_versao_no_ar_nao_tem_entra_como_novo(cache, ibge, saida, tmp_path):
    pasta = copiar(saida, tmp_path / "no-ar")
    editar(pasta, lambda r: (r["anos"].pop("2019"), [r["arquivos"].pop(n) for n in list(r["arquivos"]) if "2019" in n]))
    for p in (pasta / "ano=2019").iterdir():
        p.unlink()
    no_ar = educacao_versoes.ler_no_ar(pasta, REGRAS, INEP)
    assert set(no_ar.anos) == set(range(2020, 2026))
    plano = educacao_versoes.planejar(no_ar, 2019, "a" * 64, educacao_versoes.calculo(REGRAS, INEP))
    assert plano.situacao == "novo"


def test_impressao_das_regras_muda_com_o_que_decide_as_celulas():
    base = educacao_versoes.calculo(REGRAS, INEP)
    assert base == educacao_versoes.calculo(copy.deepcopy(REGRAS), copy.deepcopy(INEP))
    for mudar in (lambda r, i: r["supressao"].update(k=6), lambda r, i: r["censo"].update(docentes="QT_DOC_INF"),
                  lambda r, i: r["supressao"]["criterio_publicacao"].update(valor_oculto_pct_max=6),
                  lambda r, i: i["bases"]["inep_censo_escolar"].update(separador=","),
                  lambda r, i: i["bases"]["inep_censo_escolar"]["v2"]["csvs"]["turma"].update(csv="outra_{ano}.csv")):
        regras, regras_inep = copy.deepcopy(REGRAS), copy.deepcopy(INEP)
        mudar(regras, regras_inep)
        assert educacao_versoes.calculo(regras, regras_inep) != base
    # Um ano novo, nas duas listas, não obriga a refazer os que já existem.
    regras_inep = copy.deepcopy(INEP)
    for bloco in (regras_inep["bases"]["inep_censo_escolar"], regras_inep["bases"]["inep_censo_escolar"]["v2"]):
        bloco["anos"].append(2026)
    assert educacao_versoes.calculo(REGRAS, regras_inep) == base
    # Ligar a publicação também não: as células são as mesmas.
    regras = copy.deepcopy(REGRAS)
    regras["publicacao"]["site"] = True
    assert educacao_versoes.calculo(regras, INEP) == base
    # O Ideb não passa por supressão, e a regra dele não obriga a refazer o Censo.
    regras = copy.deepcopy(REGRAS)
    regras["tabelas"]["ideb"]["ressalvas"].append("outra")
    assert educacao_versoes.calculo(regras, INEP) == base


@pytest.mark.parametrize("regra", ["ataque_conjunto_obrigatorio", "herdar_ocultas"])
def test_catalogo_nao_desliga_a_protecao_entre_versoes(regra):
    for valor in (False, None):
        regras = copy.deepcopy(REGRAS)
        regras["versoes"][regra] = valor
        with pytest.raises(educacao.ErroDeRegras, match=regra):
            educacao.validar(regras, INEP)


def copiar(origem, destino):
    for nome, dados in arquivos(origem).items():
        (destino / nome).parent.mkdir(parents=True, exist_ok=True)
        (destino / nome).write_bytes(dados)
    return destino


def editar(pasta, mudar):
    resumo = resumo_de(pasta)
    mudar(resumo)
    (pasta / "educacao.json").write_text(json.dumps(resumo, ensure_ascii=False), encoding="utf-8")


def adulterar(pasta):
    alvo = pasta / "ano=2024" / "censo_mun_rede.parquet"
    alvo.write_bytes(alvo.read_bytes()[:-1] + b"x")


def tabela_a_mais(pasta):
    alvo = pasta / "ano=2024" / "censo_mun.parquet"
    alvo.write_bytes((pasta / "ano=2024" / "censo_mun_rede.parquet").read_bytes())


@pytest.mark.parametrize("estragar, mensagem", [
    (adulterar, "censo_mun_rede.parquet.*SHA-256"),
    (lambda p: (p / "ano=2022" / "censo_mun_rede_etapa.parquet").unlink(), "ano=2022/censo_mun_rede_etapa.parquet.*falta"),
    (lambda p: (p / "educacao.json").unlink(), "educacao.json"),
    (lambda p: (p / "educacao.json").write_text("{", encoding="utf-8"), "educacao.json"),
    (lambda p: editar(p, lambda r: r.update(publicavel=False)), "não é publicável"),
    (lambda p: editar(p, lambda r: r["anos"]["2023"].update(publicavel=False)), "2023.*não é publicável"),
    (lambda p: editar(p, lambda r: r["supressao"].update(k=3)), "k = 3"),
    (lambda p: editar(p, lambda r: r["supressao"].update(motores=["intervalos"])), "motores"),
    (lambda p: editar(p, lambda r: r["tabelas"]["censo_mun_rede"]["metricas"]["docentes"]["supressao"].update(aplica=False)), "docentes"),
    (lambda p: editar(p, lambda r: r["arquivos"].pop("ano=2021/censo_mun_rede.parquet")), "2021"),
    (lambda p: editar(p, lambda r: r["fontes"].pop("microdados_censo_escolar_2020.zip")), "fontes sem o arquivo do Censo Escolar de 2020"),
    (tabela_a_mais, "ano=2024/censo_mun.parquet"),
    (lambda p: editar(p, lambda r: r["arquivos"].update({"../fora.parquet": {}})), "fora.parquet"),
])
def test_versao_no_ar_estragada_para_sem_gravar_nada(estragar, mensagem, cache, ibge, saida, tmp_path, capsys):
    pasta = copiar(saida, tmp_path / "no-ar")
    estragar(pasta)
    with pytest.raises(educacao_versoes.ErroDeVersoes, match=mensagem):
        educacao_versoes.ler_no_ar(pasta, REGRAS, INEP)
    anterior = copiar(saida, tmp_path / "anterior")
    assert rodar(cache, ibge, anterior, "--no-ar", str(pasta)) == 1
    assert "ErroDeVersoes" in capsys.readouterr().out and arquivos(anterior) == arquivos(saida)
    assert rodar(cache, ibge, tmp_path / "nova", "--no-ar", str(pasta)) == 1 and not (tmp_path / "nova").exists()


def test_reforco_que_nao_chega_a_zero_no_comando_preserva_a_saida_anterior(saida, republicado, ibge, tmp_path, capsys, monkeypatch):
    anterior = copiar(saida, tmp_path / "anterior")
    monkeypatch.setattr(educacao_versoes, "_reforcar", lambda *a: 0)
    assert rodar(republicado, ibge, anterior, "--no-ar", str(saida)) == 1
    assert "ErroDeDeducao" in capsys.readouterr().out and arquivos(anterior) == arquivos(saida)


def test_erro_de_versoes_e_de_contrato():
    assert issubclass(educacao_versoes.ErroDeVersoes, ErroDeContrato)
