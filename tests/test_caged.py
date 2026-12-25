"""Novo CAGED (pipeline/caged.py): catálogo, medição da fonte, MOV + FOR - EXC, corte de cada ano, código de 6 para 7 dígitos, município
ignorado, máscara por medida, o saldo e os dois motores, ano preliminar, contrato, privacidade, cache, arquivos, linha de comando e workflow.

A origem é montada aqui, no formato dos .7z do ministério, com registros inventados. Sem rede. Os testes que coletam precisam de
requirements-sih.txt; os outros, só de requirements.txt.
"""
import ast
import collections
import copy
import ftplib
import functools
import importlib.util
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pyarrow.parquet as pq
import pytest
import yaml
from conftest import montar_7z

from pipeline import caged, catalogo, rede
from pipeline.contrato import ErroDeContrato

RAIZ = Path(__file__).resolve().parent.parent
REAIS = caged.carregar_regras()
MEDIDO = json.loads((RAIZ / "docs" / "medicoes" / "resultados" / "caged.json").read_text(encoding="utf-8"))
AGORA = datetime(2026, 12, 25, 6, 0, tzinfo=timezone.utc)
SANTOS, BORA, VAZIO, BRASILIA, NOVO = "3548500", "3507209", "3500105", "5300108", "5101837"
SAO_PAULO, CAMPINAS = "3550308", "3509502"
MUNICIPIOS = {SANTOS: "SP", BORA: "SP", VAZIO: "SP", SAO_PAULO: "SP", CAMPINAS: "SP", BRASILIA: "DF", NOVO: "MT", "5107925": "MT", "5103403": "MT",
              "1100205": "RO", "1100015": "RO", "1100023": "RO"}
FECHADOS, ULTIMA = (2021, 2022), 202402
# Só existem nas colunas que ninguém deve ler. Se uma aparece num arquivo, no log ou num erro, um registro vazou.
PESSOAIS = ("98765,43", "715299", "4713904", "FULANA DE TAL")
ZERO = {"a_vista": 0, "por_subtracao": 0, "intervalos": 0, "programacao_linear": 0}

precisa_dos_motores = pytest.mark.skipif(any(importlib.util.find_spec(m) is None for m in ("numpy", "pandas", "scipy")), reason="precisa de requirements-sih.txt")


# --- A origem de mentira --------------------------------------------------------------------------------------


def meses(de, ate):
    return [a * 100 + m for a in range(de // 100, ate // 100 + 1) for m in range(1, 13) if de <= a * 100 + m <= ate]


def depois(mes, n):
    indice = mes // 100 * 12 + mes % 100 - 1 + n
    return indice // 12 * 100 + indice % 12 + 1


COMPETENCIAS = meses(202101, ULTIMA)
# {código: (admissões, desligamentos)} por mês. Borá admite 3 e desliga 9: só uma das medidas é pequena.
POR_MES = {SANTOS: (30, 28), BORA: (3, 9), SAO_PAULO: (40, 44), CAMPINAS: (12, 11), BRASILIA: (20, 21), "5107925": (18, 17), "5103403": (15, 16),
           "1100205": (13, 12), "1100015": (7, 8), "1100023": (9, 6), "999999": (6, 7)}


def registro(tipo, competencia, codigo, mes, saldo, **mais):
    linha = {"competênciamov": str(mes), "município": codigo[:6], "saldomovimentação": saldo, "competênciadec": str(competencia), "indicadordeforadoprazo": "1" if tipo == "FOR" else "0",
             "competênciaexc": str(competencia), "uf": "35", "seção": "G", "subclasse": PESSOAIS[2], "cbo2002ocupação": PESSOAIS[1], "idade": "47", "sexo": "3",
             "salário": PESSOAIS[0], "valorsaláriofixo": PESSOAIS[0], "tipodedeficiência": PESSOAIS[3], "indicadordeexclusão": "1"}
    return linha | mais


def registros():
    """{(tipo, competência): registros}. Em todo mês, Santos ganha duas admissões declaradas um mês depois e um desligamento doze meses
    depois, e perde uma admissão que a empresa cancelou no mês seguinte."""
    saida = {(t, c): [] for c in COMPETENCIAS for t in caged.TIPOS}
    for c in COMPETENCIAS:
        saida["MOV", c] = [registro("MOV", c, codigo, c, saldo) for codigo, (a, d) in POR_MES.items() for saldo, n in (("1", a), ("-1", d)) for _ in range(n)]
        for atraso, saldo, n in ((1, "1", 2), (12, "-1", 1)):
            saida["FOR", c] += [registro("FOR", c, SANTOS, depois(c, -atraso), saldo)] * n
        saida["EXC", c] = [registro("EXC", c, SANTOS, depois(c, -1), "1", competênciadec=str(depois(c, -1)))]
    return saida


# O que MOV + FOR - EXC dá em Santos, por mês, com os arquivos até o corte.
SANTOS_CERTO = (30 + 2 - 1, 28 + 1)


def em_txt(linhas, colunas, fim="\r\n"):
    return "".join(";".join(l) + fim for l in [colunas, *([l.get(c, "0") for c in colunas] for l in linhas)]).encode("utf-8")


class Ftp:
    """O FTP do ministério, falso. `linhas` troca os registros de (tipo, competência); `corpos`, o arquivo inteiro."""

    def __init__(self, linhas=None, corpos=None, competencias=COMPETENCIAS, modificado="20260616171404"):
        self.linhas, self.corpos, self.competencias, self.modificado, self.baixados = registros() | (linhas or {}), corpos or {}, list(competencias), modificado, []
        self.faltam = set()

    def listar(self, pasta):
        partes = pasta.removeprefix(caged.PASTA).strip("/").split("/")
        if partes == [""]:
            return ["Leia-me.txt", "Legado", "2020", *sorted({str(c // 100) for c in self.competencias})]
        if len(partes) == 1:
            return [str(c) for c in self.competencias if c // 100 == int(partes[0])]
        return [f"CAGED{t}{partes[1]}.7z" for t in caged.TIPOS if (t, int(partes[1])) not in self.faltam] + ["Aviso.txt"]

    def corpo(self, tipo, competencia):
        if (tipo, competencia) in self.corpos:
            return self.corpos[tipo, competencia]
        return _comprimir(em_txt(self.linhas[tipo, competencia], REAIS["coleta"]["colunas"][tipo]), f"CAGED{tipo}{competencia}.txt")

    def _qual(self, caminho):
        m = re.fullmatch(re.escape(caged.PASTA) + r"/(\d{4})/(\1\d\d)/CAGED(MOV|FOR|EXC)(\2)\.7z", caminho)
        return m[3], int(m[2])

    def ficha(self, caminho):
        return {"tamanho": len(self.corpo(*self._qual(caminho))), "modificado_em": self.modificado}

    def baixar(self, caminho):
        self.baixados.append(caminho.rsplit("/", 1)[-1])
        return self.corpo(*self._qual(caminho))


@functools.lru_cache(maxsize=512)
def _comprimir(conteudo, nome):
    return montar_7z(conteudo, nome)


def contar(linhas, ano, corte):
    """MOV + FOR - EXC de outro jeito, registro a registro: {(código de 6 dígitos, mês): [admissões, desligamentos]}."""
    conta = collections.defaultdict(lambda: [0, 0])
    for (tipo, competencia), do_arquivo in linhas.items():
        for l in do_arquivo if competencia <= corte else []:
            if l["competênciamov"].startswith(str(ano)):
                conta[l["município"], int(l["competênciamov"])][l["saldomovimentação"] == "-1"] += -1 if tipo == "EXC" else 1
    return conta


def regras_de_teste(linhas=None):
    """As do catálogo, com dois anos fechados e dois preliminares, e os totais desta origem."""
    r, linhas = copy.deepcopy(REAIS), linhas or registros()
    total = lambda conta, quais: {m: sum(v[i] for (c, _), v in conta.items() if quais(c)) for i, m in enumerate(caged.MEDIDAS)}
    r["fechados"] = {a: {"brasil": total(conta, lambda c: True), "municipio_ignorado": total(conta, lambda c: c == "999999")}
                     for a in FECHADOS for conta in [contar(linhas, a, a * 100 + 112)]}
    r["preliminares"], r["municipios_novos"] = [2023, 2024], {NOVO: 2023}
    # Com 12 municípios, esconder dois já é muito: o limite do catálogo é para 5.571.
    r["supressao"]["criterio_publicacao"] = {"valor_oculto_pct_max": 60, "celulas_ocultas_pct_max": 60}
    caged.validar(r)
    return r


REGRAS = regras_de_teste()


def coletar(tmp_path, ftp=None, regras=REGRAS, nome="saida", municipios=MUNICIPIOS, **opcoes):
    return caged.coletar(municipios, tmp_path / nome, regras=regras, ftp=ftp or Ftp(), agora=AGORA, **opcoes)


def valores(tmp_path, tabela="municipio_mes", nome="saida"):
    """{(ano, código, mês, se houver): (admissões, desligamentos, saldo)}."""
    return {tuple(l[c] for c in ("ano", "codigo", "mes") if c in l): tuple(l[m] for m in ("admissoes", "desligamentos", "saldo"))
            for l in pq.read_table(tmp_path / nome / f"{tabela}.parquet").to_pylist()}


def arquivos(pasta):
    return {p.relative_to(pasta).as_posix(): p.read_bytes() for p in sorted(pasta.rglob("*")) if p.is_file()}


def sem_registro(texto):
    assert not [p for p in PESSOAIS if p in texto], texto[:300]


# --- Catálogo e medição ---------------------------------------------------------------------------------------


def test_catalogo_nao_manda_publicar_e_nem_aceita():
    assert REAIS["publicacao"] == {"site": False} and caged.publicar_no_site(REAIS) is False
    geral = (RAIZ / "catalogo" / "catalogo.yaml").read_text(encoding="utf-8")
    assert "caged" not in geral.lower() and not [b for b in catalogo.carregar()["bases"] if "caged" in b]
    ligado = copy.deepcopy(REAIS) | {"publicacao": {"site": True}}
    with pytest.raises(caged.ErroDeRegras, match="publicacao.site ainda não pode ser true"):
        caged.validar(ligado)


@pytest.mark.parametrize("estragar, mensagem", [
    (lambda r: r.update(versao=2), "versão 1"),
    (lambda r: r.update(publicacao={"site": "não"}), "publicacao só aceita site"), (lambda r: r.update(publicacao={"site": 0}), "publicacao só aceita site"),
    (lambda r: r.update(superficie={"pasta": "../x", "maximo_bytes_por_arquivo": 1}), "superficie só aceita"),
    (lambda r: r["base"].update(id="caged"), "do id mte_novo_caged"),
    (lambda r: r["supressao"].update(aplica=False), "são contagens de pessoas"),
    (lambda r: r["supressao"].update(k=4), "supressao.k"), (lambda r: r["supressao"].update(k=5.0), "supressao.k"),
    (lambda r: r["supressao"].update(motivo_por_celula=True), "o motivo entrega a contagem"),
    (lambda r: r["supressao"].update(mascara="unica"), "mascara é por_medida"),
    (lambda r: r["supressao"].update(saldo="sempre"), "a outra sai por subtração"),
    (lambda r: r["supressao"].update(motores=["intervalos"]), "os dois precisam dar zero"),
    (lambda r: r["supressao"].update(margens_supostas_conhecidas=["brasil"]), "são uf e brasil"),
    (lambda r: r["supressao"]["criterio_publicacao"].pop("valor_oculto_pct_max"), "criterio_publicacao"),
    (lambda r: r["supressao"]["recortes_medidos"]["sexo"].update(entra=True), "entra: false"),
    (lambda r: r["coleta"].update(ftp="ftp.exemplo.org"), "coleta: ftp"),
    (lambda r: r["coleta"].update(atraso_maximo_do_for=11), "é dele que sai o corte"),
    (lambda r: r["coleta"].update(conexoes=20), "conexoes, de 1 a 6"),
    (lambda r: r["coleta"]["colunas"]["EXC"].remove("competênciaexc"), "coleta.colunas"), (lambda r: r["coleta"]["colunas"].pop("FOR"), "coleta.colunas"),
    (lambda r: r["fechados"][2022].pop("municipio_ignorado"), "fechados, com brasil e municipio_ignorado"),
    (lambda r: r["fechados"][2022]["municipio_ignorado"].update(admissoes=3), "total de 1 a 4"),
    (lambda r: r["fechados"].pop(2022), "anos seguidos"), (lambda r: r.update(preliminares=[]), "anos seguidos"), (lambda r: r.update(preliminares=[2026]), "anos seguidos"),
    (lambda r: r.update(municipios_novos={5101837: 2025}), "entre aspas"),
    (lambda r: r["tabelas"].pop("municipio_mes"), "tabelas são"),
    (lambda r: r["tabelas"]["municipio_mes"].update(chave=["codigo", "mes"]), "municipio_mes: arquivo"),
    (lambda r: r.update(ressalvas=[]), "ressalvas"),
])
def test_catalogo_que_se_contradiz_nao_valida(estragar, mensagem):
    regras = copy.deepcopy(REAIS)
    regras["coleta"]["colunas"] = {t: list(c) for t, c in regras["coleta"]["colunas"].items()}
    estragar(regras)
    with pytest.raises(caged.ErroDeRegras, match=mensagem):
        caged.validar(regras)


def test_catalogo_diz_o_que_a_medicao_da_fonte_real_achou():
    origem, registros_, k = MEDIDO["origem"], MEDIDO["registros"], REAIS["supressao"]["k"]
    assert MEDIDO["k"] == k and MEDIDO["municipios_da_dtb"] == 5571 and origem["url"] == f"ftp://{caged.FTP}{caged.PASTA}"
    assert origem["colunas"] == REAIS["coleta"]["colunas"]
    # O atraso: o FOR para em 12 meses, que é o corte, e o EXC não para.
    atraso = {t: (a["minimo"], a["maximo"]) for t, a in registros_["atraso_em_meses"].items()}
    assert atraso["MOV"] == (0, 0) and atraso["FOR"][1] == REAIS["coleta"]["atraso_maximo_do_for"] and atraso["EXC"][1] > 72
    contrato = registros_["contrato"]
    assert contrato["saldos"] == ["-1", "1"] and contrato["largura_do_municipio"] == [6] and contrato["fora_da_dtb"] == [caged.IGNORADO]
    assert all(v is True for v in contrato.values() if isinstance(v, bool)) and sum(isinstance(v, bool) for v in contrato.values()) == 4
    (novo,) = REAIS["municipios_novos"].items()
    assert novo[0][:6] == registros_["boa_esperanca_do_norte"]["codigo"] and novo[1] == registros_["boa_esperanca_do_norte"]["primeiro_mes"] // 100
    for ano, fechado in REAIS["fechados"].items():
        corte = MEDIDO["reconciliacao"][str(ano)]["no_corte"]
        assert corte["arquivos_ate"] == caged.corte(ano) <= origem["competencias"][1] and corte["contagens_negativas"] == 0
        assert fechado == {"brasil": corte["brasil"], "municipio_ignorado": corte["municipio_ignorado"]}
        assert len(set(corte["municipios_sem_movimentacao"]) - set(REAIS["municipios_novos"])) <= REAIS["coleta"]["maximo_municipios_sem_registro"] / 2
        # A supressão do total passa com folga, com zero nos dois motores e sem supor desconhecido nenhum total público.
        total = MEDIDO["supressao"]["total"][str(ano)]
        assert total["situacao"] == "fechado" and total["saldo"]["so_com_as_duas_medidas"] == ZERO
        for medida in total["medidas"].values():
            assert medida["reveladas_no_fim"] == {"intervalos": 0, "programacao_linear": 0} and medida["totais_publicos_que_teriam_de_sumir"] == 0
            assert medida["municipio_e_coluna"]["pct_valor_oculto"] < 0.2 and medida["municipio_e_coluna"]["pct_celulas_ocultas"] < 20
    assert caged.corte(REAIS["preliminares"][0]) > origem["competencias"][1] and MEDIDO["supressao"]["total"]["2025"]["situacao"] == "preliminar"
    # 2020 fica fora porque a origem se contradiz.
    assert MEDIDO["reconciliacao"]["2020"]["no_corte"]["contagens_negativas"] > 0 and "reprovado" in MEDIDO["supressao"]["total"]["2020"]


def test_medicao_confere_com_o_ministerio_municipio_a_municipio():
    oficial = MEDIDO["oficial"]
    for edicao in ("202412", "202512", "202610"):
        o = oficial[edicao]
        assert o["municipios_e_meses"] > 300_000 and set(o["meses_que_divergem_em_massa"]) == {"202001", "202003"}
        assert o["iguais"] == o["municipios_e_meses"] - sum(o["meses_que_divergem_em_massa"].values()) - o["divergentes_nos_outros_meses"]
        assert o["divergentes_nos_outros_meses"] == 0 or edicao == "202610" and o["divergentes_nos_outros_meses"] < 20
    # O ano no corte é o da divulgação de dezembro do ano seguinte: os dois que têm a planilha guardada são iguais a ela.
    for ano in (2023, 2024):
        assert oficial[str(caged.corte(ano))]["pais_por_ano"][str(ano)]["ministerio"] == REAIS["fechados"][ano]["brasil"]


def test_catalogo_diz_por_que_cada_recorte_ficou_de_fora():
    sup, texto = MEDIDO["supressao"], {n: r["motivo"] for n, r in REAIS["supressao"]["recortes_medidos"].items()}
    assert set(texto) == set(sup) - {"total"}
    limite = REAIS["supressao"]["criterio_publicacao"]
    for recorte, motivo in texto.items():
        por_ano = {a: {m: v[m] for m in caged.MEDIDAS if m in v} for a, v in sup[recorte].items()}
        reprovados = {a for a, medidas in por_ano.items() for m in medidas.values()
                      if m["totais_publicos_que_teriam_de_sumir"] or m["municipio_e_coluna"]["pct_valor_oculto"] > limite["valor_oculto_pct_max"]
                      or m["municipio_e_coluna"]["pct_celulas_ocultas"] > limite["celulas_ocultas_pct_max"]}
        assert reprovados and all(a in motivo for a in reprovados), (recorte, reprovados)
        sumiriam = max(m["totais_publicos_que_teriam_de_sumir"] for medidas in por_ano.values() for m in medidas.values())
        assert f"até {sumiriam} totais" in motivo, (recorte, sumiriam)
    valor = max(v[m]["municipio_e_coluna"]["pct_valor_oculto"] for v in sup["sexo"].values() for m in caged.MEDIDAS)
    assert f"{valor:.1f}%".replace(".", ",") in texto["sexo"]


def test_medicao_so_tem_agregados_e_nenhuma_contagem_pequena_de_pessoas():
    texto = json.dumps(MEDIDO, ensure_ascii=False)
    assert len(texto) < 150_000 and not re.search(r"primaria|pequena", texto)

    def pessoas(no, dentro=False):
        for c, v in no.items() if isinstance(no, dict) else ():
            aqui = c in ("registros", "sem_municipio", "nao_identificados", "brasil", "municipio_ignorado", "ministerio", "calculado")
            if isinstance(v, dict):
                pessoas(v, dentro or aqui)
            elif (dentro or aqui) and not isinstance(v, (bool, str, list)):
                assert v is None or v == 0 or v >= 5, (c, v)
    # "registros" também é o nome do bloco de contrato: dele, só as contagens.
    pessoas({c: v for c, v in MEDIDO.items() if c != "registros"})
    pessoas({t: a["registros"] for t, a in MEDIDO["registros"]["atraso_em_meses"].items()}, dentro=True)
    pessoas(MEDIDO["registros"]["sem_municipio"], dentro=True)


# --- Dependências ---------------------------------------------------------------------------------------------


def test_no_topo_so_o_que_esta_em_requirements():
    for nome, permitido in (("caged.py", {"pyarrow", "yaml"}), ("sete_zip.py", set())):
        modulo, importados = ast.parse((RAIZ / "pipeline" / nome).read_text(encoding="utf-8")), set()
        for no in modulo.body:
            if isinstance(no, ast.Import):
                importados |= {a.name.split(".")[0] for a in no.names}
            elif isinstance(no, ast.ImportFrom) and not no.level:
                importados.add(no.module.split(".")[0])
            elif isinstance(no, ast.ImportFrom):
                assert {no.module, *(a.name for a in no.names)}.isdisjoint({"supressao", "deducao", "deducao_lp", "educacao"})
        assert importados - set(sys.stdlib_module_names) == permitido
    assert "7z" not in (RAIZ / "requirements-sih.txt").read_text(encoding="utf-8")


def test_alcance_e_publicacao_rodam_sem_as_dependencias_do_sih(tmp_path):
    codigo = f"""
import sys
class Falta:
    def find_spec(self, nome, *resto):
        if nome.split(".")[0] in ("numpy", "pandas", "scipy", "datasus_dbc", "duckdb"):
            raise ModuleNotFoundError(nome, name=nome)
sys.meta_path.insert(0, Falta())
from pipeline import caged
caged.Mte.listar = lambda self, pasta: ["2026"] if pasta == caged.PASTA else ["202609", "202610"]
caged.Mte.ficha = lambda self, caminho: {{"tamanho": 9, "modificado_em": "20261130143700"}}
assert caged.main(["publicacao"]) == 0 and caged.main(["alcance", "--saida", {str(tmp_path / "a.json")!r}]) == 0
assert caged.main(["coletar", "--municipios", {str(tmp_path / "ibge.json")!r}, "--saida", {str(tmp_path / "s")!r}]) == 1
"""
    (tmp_path / "ibge.json").write_text(json.dumps({"municipios": [{"codigo": SANTOS, "uf": "SP"}]}), encoding="utf-8")
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", codigo], cwd=RAIZ, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    assert "publicar=false" in r.stdout and "última competência 202610" in r.stdout and "ErroDeDeducao::Novo CAGED: falta" in r.stdout and "requirements-sih.txt" in r.stdout
    assert (tmp_path / "a.json").exists() and not (tmp_path / "s").exists()


@pytest.mark.parametrize("falta", ["scipy.optimize", "numpy", "pandas"])
def test_sem_um_dos_motores_para_antes_de_pedir_qualquer_coisa(tmp_path, monkeypatch, falta):
    monkeypatch.setitem(sys.modules, falta, None)
    ftp = Ftp()
    ftp.listar = None
    with pytest.raises(caged.ErroDeDeducao, match="precisam de requirements-sih.txt"):
        coletar(tmp_path, ftp)
    assert ftp.baixados == [] and not (tmp_path / "saida").exists()


# --- MOV + FOR - EXC, corte e município -----------------------------------------------------------------------


@precisa_dos_motores
def test_soma_os_tres_arquivos_por_mes_da_movimentacao(tmp_path):
    resumo = coletar(tmp_path)
    mensal, anual, linhas = valores(tmp_path), valores(tmp_path, "municipio_ano"), registros()
    for ano in FECHADOS:
        certo = contar(linhas, ano, ano * 100 + 112)
        for mes in range(1, 13):
            a, d = SANTOS_CERTO
            assert mensal[ano, SANTOS, mes] == (a, d, a - d) and certo[SANTOS[:6], ano * 100 + mes] == [a, d]
        assert anual[ano, SANTOS] == (12 * a, 12 * d, 12 * (a - d))
        brasil = resumo["anos"][str(ano)]["brasil"]
        assert (brasil["admissoes"], brasil["desligamentos"]) == tuple(sum(v[i] for v in certo.values()) for i in (0, 1)) and brasil["saldo"] == brasil["admissoes"] - brasil["desligamentos"]
    # Só com o MOV, Santos teria 30 e 28.
    assert SANTOS_CERTO != POR_MES[SANTOS]


@precisa_dos_motores
def test_exclusao_depois_do_corte_nao_muda_o_ano_fechado(tmp_path):
    """O ministério segue excluindo registros antigos. Sem o corte, quem guardasse as duas versões veria a diferença de 1."""
    coletar(tmp_path)
    linhas = {("EXC", 202401): registros()["EXC", 202401] + [registro("EXC", 202401, SANTOS, 202105, "1", competênciadec="202105")]}
    coletar(tmp_path, Ftp(linhas), nome="depois")
    parquets = lambda nome: {n: b for n, b in arquivos(tmp_path / nome).items() if n.endswith(".parquet")}
    assert parquets("saida") == parquets("depois")
    # Dentro do prazo, conta, e o total do catálogo deixa de bater.
    dentro = {("EXC", 202212): registros()["EXC", 202212] + [registro("EXC", 202212, SANTOS, 202105, "1", competênciadec="202105")]}
    with pytest.raises(ErroDeContrato, match="Novo CAGED de 2021: .* A origem trocou os arquivos: meça de novo"):
        coletar(tmp_path, Ftp(dentro), nome="b")


@precisa_dos_motores
def test_municipio_ignorado_conta_no_pais_e_em_nenhum_municipio(tmp_path):
    resumo = coletar(tmp_path)
    for ano in FECHADOS:
        item, anual = resumo["anos"][str(ano)], {c: v for (a, c), v in valores(tmp_path, "municipio_ano").items() if a == ano}
        assert item["municipio_ignorado"] == {"admissoes": 72, "desligamentos": 84} and not [c for c in anual if "9999" in c]
        assert sum(v[0] for v in anual.values()) == item["brasil"]["admissoes"] - 72 and sum(v[1] for v in anual.values()) == item["brasil"]["desligamentos"] - 84


@precisa_dos_motores
def test_codigo_de_6_digitos_vira_o_de_7_da_dtb_como_texto(tmp_path):
    coletar(tmp_path)
    esperado = {"municipio_ano": ["string", "int16", "int32", "int32", "int32"], "municipio_mes": ["string", "int16", "int8", "int32", "int32", "int32"]}
    for nome, tipos in esperado.items():
        tabela = pq.read_table(tmp_path / "saida" / f"{nome}.parquet")
        assert [str(c.type) for c in tabela.schema] == tipos and tabela.column_names == [*REAIS["tabelas"][nome]["chave"], "admissoes", "desligamentos", "saldo"]
        assert set(tabela["codigo"].to_pylist()) == set(MUNICIPIOS) - {NOVO}
    assert caged.correspondencia({SANTOS: "SP", "1100015": "RO"}) == {"354850": SANTOS, "110001": "1100015"}
    for ruim in ({SANTOS: "SP", "3548501": "SP"}, {"354850": "SP"}, {"0110001X": "RO"}):
        with pytest.raises(ErroDeContrato, match="fora de 7 dígitos, ou dois com os mesmos 6"):
            caged.correspondencia(ruim)


@precisa_dos_motores
def test_municipio_novo_nao_tem_linha_antes_do_ano_dele(tmp_path):
    resumo = coletar(tmp_path)
    assert not [c for c in valores(tmp_path) if c[1] == NOVO] and resumo["anos"]["2022"]["municipios"] == len(MUNICIPIOS) - 1
    cedo = registros()["MOV", 202206] + [registro("MOV", 202206, NOVO, 202206, "1")]
    with pytest.raises(ErroDeContrato, match=r"de 2022: \['5101837'\] só devia aparecer depois"):
        coletar(tmp_path, Ftp({("MOV", 202206): cedo}), nome="b")
    # No ano preliminar, ele já conta.
    assert coletar(tmp_path, Ftp({("MOV", 202306): registros()["MOV", 202306] + [registro("MOV", 202306, NOVO, 202306, "1")]}), nome="c")


@precisa_dos_motores
def test_exclusao_que_deixa_a_conta_negativa_reprova(tmp_path):
    """É o que acontece em 2020: dois arquivos de uma versão, e as exclusões de outra."""
    linhas = {("EXC", 202106): [registro("EXC", 202106, "1100023", 202105, "-1", competênciadec="202105")] * 7}
    with pytest.raises(ErroDeContrato, match="o EXC tira mais desligamentos do que o MOV e o FOR põem em 1 município") as erro:
        coletar(tmp_path, Ftp(linhas), regras=regras_de_teste(registros() | linhas))
    assert "1100023" not in str(erro.value) and not (tmp_path / "saida").exists()
    # Num ano preliminar, a origem ainda está se acertando, e só o total do país sai.
    assert coletar(tmp_path, Ftp({("EXC", 202306): [registro("EXC", 202306, "1100023", 202305, "-1", competênciadec="202305")] * 7}))


# --- Supressão, saldo e os dois motores -----------------------------------------------------------------------


@precisa_dos_motores
def test_cada_medida_tem_a_sua_mascara_e_o_saldo_some_com_qualquer_uma(tmp_path):
    resumo = coletar(tmp_path)
    mensal, certo = valores(tmp_path), {a: contar(registros(), a, a * 100 + 112) for a in FECHADOS}
    for (ano, codigo, mes), (a, d, s) in mensal.items():
        verdade = certo[ano][codigo[:6], ano * 100 + mes]
        assert a in (None, verdade[0]) and d in (None, verdade[1]) and not (a and a < 5) and not (d and d < 5)
        assert s == (None if a is None or d is None else a - d)
        if codigo == BORA:
            # Admite 3 e desliga 9: só as admissões somem, e o saldo com elas. À vista, 9 - 6 diria 3.
            assert (a, d, s) == (None, 9, None)
        if codigo == VAZIO:
            assert (a, d, s) == (0, 0, 0)
    # Em cada mês some mais alguém de São Paulo: sozinha, Borá sairia do total da UF.
    for ano in FECHADOS:
        for mes in range(1, 13):
            assert sum(v[0] is None for (a, c, m), v in mensal.items() if (a, m) == (ano, mes) and MUNICIPIOS[c] == "SP") >= 2
        tabelas = resumo["anos"][str(ano)]["supressao"]["tabelas"]
        ocultas = sum(v[0] is None for (a, _, _), v in mensal.items() if a == ano)
        assert tabelas["municipio_mes"]["admissoes"]["celulas_ocultas"] == ocultas == tabelas["municipio_mes"]["saldo"]["celulas_ocultas"] >= 24
        assert tabelas["municipio_mes"]["desligamentos"]["celulas_ocultas"] == 0
        assert resumo["anos"][str(ano)]["ataque_ao_arquivo_pronto"] == ZERO
    # O arquivo não diz quais, nem quantas, das ocultas são pequenas.
    assert not re.search(r"primaria|pequena|complementar|motivo", json.dumps({c: v for c, v in resumo.items() if c != "supressao"}, ensure_ascii=False))


def caso(admissoes, desligamentos, ocultas_a=(), ocultas_d=(), saldo=None, ano_a=(), ano_d=()):
    """(publicado, contado, municípios) numa UF só. As matrizes têm um município por linha e os primeiros meses por coluna, e o resto do ano é
    zero. As ocultas são (município, mês), e `saldo` diz onde ele aparece: sem ele, só com as duas medidas."""
    import numpy as np
    codigos, mensal, anual = [f"35{i:05d}" for i in range(len(admissoes))], {}, {}
    for m, v in (("admissoes", admissoes), ("desligamentos", desligamentos)):
        mensal[m] = np.zeros((len(codigos), 12), dtype=np.int64)
        mensal[m][:, :len(v[0])] = v
        anual[m] = mensal[m].sum(axis=1, keepdims=True)
    contado, publicado = caged.Contado(codigos, {caged.ANUAL: anual, caged.MENSAL: mensal}, {}, {}), {}
    for nome, verdade, quais in ((caged.MENSAL, mensal, (ocultas_a, ocultas_d)), (caged.ANUAL, anual, ([(i, 0) for i in ano_a], [(i, 0) for i in ano_d]))):
        mascaras = {m: np.zeros(verdade[m].shape, dtype=bool) for m in caged.MEDIDAS}
        for m, celulas in zip(caged.MEDIDAS, quais):
            for c in celulas:
                mascaras[m][c] = True
        a, d = mascaras.values()
        publicado[nome] = {m: np.ma.array(verdade[m], mask=mascaras[m]) for m in caged.MEDIDAS}
        publicado[nome]["saldo"] = np.ma.array(verdade["admissoes"] - verdade["desligamentos"], mask=(a | d) if saldo is None else ~saldo(a, d))
    return publicado, contado, dict.fromkeys(codigos, "SP")


A = [[3, 9, 8], [6, 7, 9], [20, 30, 40]]
D = [[9, 8, 7], [8, 9, 6], [25, 20, 30]]
QUADRADO = [(0, 0), (0, 1), (1, 0), (1, 1)]


@precisa_dos_motores
def test_saldo_a_vista_com_uma_medida_entrega_a_outra_por_subtracao():
    # Quatro ocultas em dois municípios e dois meses: nenhuma soma as separa, e o saldo oculto junto fecha a conta.
    assert caged.deduzir(*caso(A, D, QUADRADO), 5) == ZERO == caged.atacar(*caso(A, D, QUADRADO), 5, "x")
    sempre = lambda a, d: (a | True)
    assert caged.deduzir(*caso(A, D, QUADRADO, saldo=sempre), 5) == ZERO | {"por_subtracao": 4}
    # O mesmo do outro lado, nos desligamentos, e no total do ano.
    assert caged.deduzir(*caso(D, A, (), QUADRADO, saldo=sempre), 5) == ZERO | {"por_subtracao": 4}
    assert caged.deduzir(*caso(A, D, QUADRADO, saldo=sempre, ano_a=[0, 1]), 5)["por_subtracao"] == 6
    with pytest.raises(caged.ErroDeDeducao, match="x: o ataque ao arquivo pronto achou .*'por_subtracao': 4"):
        caged.atacar(*caso(A, D, QUADRADO, saldo=sempre), 5, "x")


@precisa_dos_motores
def test_saldo_a_vista_com_as_duas_ocultas_amarra_uma_a_outra():
    """Com as duas medidas ocultas, o saldo não diz nenhuma delas sozinho. Mas, se as somas revelam uma, ele entrega a outra."""
    so_as_duas = lambda a, d: a == d
    # As duas em quadrado: cada uma se protege, e o saldo não acrescenta nada que feche.
    quadrado = caso(A, D, QUADRADO, QUADRADO, saldo=so_as_duas)
    assert not quadrado[0][caged.MENSAL]["saldo"].mask.any() and caged.deduzir(*quadrado, 5) == ZERO
    # Nos desligamentos, só (0, 0) é oculta, e os 9 saem do total do mês. As quatro admissões continuam protegidas entre si, até o saldo de
    # (0, 0) aparecer: 9 - 6 diz 3, e daí as somas entregam as outras.
    sem_saldo = caged.deduzir(*caso(A, D, QUADRADO, [(0, 0)]), 5)
    com_saldo = caged.deduzir(*caso(A, D, QUADRADO, [(0, 0)], saldo=so_as_duas), 5)
    assert sem_saldo == ZERO
    assert com_saldo["intervalos"] == 1 and com_saldo["programacao_linear"] >= 1 and com_saldo["por_subtracao"] == 0


@precisa_dos_motores
def test_o_ataque_ao_arquivo_pronto_nao_confia_na_supressao(monkeypatch):
    from pipeline import deducao, deducao_lp
    # Uma oculta só no mês, ou só no ano do município, sai por subtração, nos dois motores.
    for ocultas in ([(0, 0)], [(0, 0), (0, 1)], [(0, 0), (1, 0)]):
        achado = caged.deduzir(*caso(A, D, ocultas), 5)
        assert achado["intervalos"] == achado["programacao_linear"] == 1, ocultas
    # Contagem pequena à vista, ou valor que não é o contado.
    assert caged.deduzir(*caso(A, D), 5) == ZERO | {"a_vista": 1}
    publicado, contado, municipios = caso(A, D, QUADRADO)
    publicado[caged.MENSAL]["desligamentos"][2, 2] += 1
    assert caged.deduzir(publicado, contado, municipios, 5)["a_vista"] == 1
    # Cada motor basta para reprovar, e o que a programação linear não conclui conta contra.
    vazio = {"reveladas": [{}], "detalhe": {"inconclusivas": 0}}
    for linear in ({**vazio, "reveladas": [{"municipio_mes": 1}]}, {**vazio, "detalhe": {"inconclusivas": 1}}):
        with monkeypatch.context() as m:
            m.setattr(deducao_lp, "atacar", lambda *a, **o: linear)
            m.setattr("pipeline.educacao._candidatas", lambda *a: [("municipio_mes", 0)])
            with pytest.raises(caged.ErroDeDeducao, match="'intervalos': 0, 'programacao_linear': 1"):
                caged.atacar(*caso(A, D, QUADRADO), 5, "x")
    with monkeypatch.context() as m:
        m.setattr(deducao_lp, "atacar", lambda *a, **o: vazio)
        m.setattr(deducao.Sistema, "propagar", lambda s: s.nos["municipio_mes"].hi.__setitem__(slice(None), s.nos["municipio_mes"].lo))
        m.setattr(deducao.Sistema, "conferir_solidez", lambda s: None)
        with pytest.raises(caged.ErroDeDeducao, match="'intervalos': 1"):
            caged.atacar(*caso(A, D, QUADRADO), 5, "x")


@precisa_dos_motores
def test_so_a_programacao_linear_acha_o_que_sai_de_varias_somas_juntas():
    """Dois blocos de ocultas ligados pelo município do meio. Toda soma tem ao menos duas ocultas, e os intervalos param. Mas janeiro mais
    fevereiro, menos os dois primeiros municípios, dá a célula do meio em fevereiro."""
    ocultas = [(0, 0), (0, 1), (1, 0), (1, 1), (2, 1), (2, 2), (3, 2), (3, 3), (4, 2), (4, 3)]
    a = [[7, 8, 20, 20], [9, 6, 20, 20], [20, 3, 8, 20], [20, 20, 7, 9], [20, 20, 6, 8]]
    d = [[50] * 4] * 5
    achado = caged.deduzir(*caso(a, d, ocultas), 5)
    assert achado["intervalos"] == 0 and achado["programacao_linear"] == 1
    with pytest.raises(caged.ErroDeDeducao, match="'intervalos': 0, 'programacao_linear': 1"):
        caged.atacar(*caso(a, d, ocultas), 5, "x")
    # Com mais uma oculta que liga os blocos, a mesma conta não fecha mais.
    assert caged.deduzir(*caso(a, d, [*ocultas, (0, 2)]), 5) == ZERO


@precisa_dos_motores
def test_supressao_com_o_brasil_inteiro_nao_deixa_nada_deduzivel():
    """5.571 municípios em doze meses, com contagens sorteadas e muito mais pequenas que na fonte real."""
    import numpy as np

    from pipeline import dtb
    sorteio, codigos = np.random.default_rng(7), sorted(f"{uf}{i:05d}" for uf in dtb.UFS for i in range(1 if uf == "53" else 60))
    municipios = {c: dtb.UFS[c[:2]][0] for c in codigos}
    porte = sorteio.choice([1, 4, 12, 60, 900], size=(len(codigos), 1), p=[.1, .15, .25, .3, .2])
    mensal = {m: sorteio.poisson(porte, size=(len(codigos), 12)).astype(np.int64) for m in caged.MEDIDAS}
    for m in mensal:
        mensal[m][codigos.index("5300000")] = 20_000
    contado = caged.Contado(codigos, {caged.ANUAL: {m: v.sum(axis=1, keepdims=True) for m, v in mensal.items()}, caged.MENSAL: mensal}, {}, {})
    publicado, situacao = caged.suprimir(contado, municipios, REAIS | {"supressao": REAIS["supressao"] | {"criterio_publicacao": {"valor_oculto_pct_max": 60, "celulas_ocultas_pct_max": 60}}}, "x")
    assert caged.atacar(publicado, contado, municipios, 5, "x") == ZERO
    for nome, verdade in contado.contagem.items():
        a, d = (np.ma.getmaskarray(publicado[nome][m]) for m in caged.MEDIDAS)
        assert all(np.ma.getmaskarray(publicado[nome][m])[(verdade[m] >= 1) & (verdade[m] < 5)].all() for m in caged.MEDIDAS)
        assert (np.ma.getmaskarray(publicado[nome]["saldo"]) == (a | d)).all() and (a != d).any()
    assert situacao["tabelas"][caged.MENSAL]["admissoes"]["celulas_ocultas"] > 500
    # Uma pequena que fique sozinha em janeiro na UF dela, no meio de todas as outras do país, é achada pelos dois.
    rondonia = np.array([municipios[c] == "RO" for c in codigos])
    primeira = int(np.flatnonzero(rondonia)[0])
    mensal["admissoes"][rondonia, 0] = np.maximum(mensal["admissoes"][rondonia, 0], 5)
    mensal["admissoes"][primeira, 0] = 3
    contado.contagem[caged.ANUAL]["admissoes"] = mensal["admissoes"].sum(axis=1, keepdims=True)
    for nome, verdade in contado.contagem.items():
        a, d = (np.ma.getmaskarray(publicado[nome][m]).copy() for m in caged.MEDIDAS)
        if nome == caged.MENSAL:
            a[rondonia, 0], a[primeira, 0] = False, True
        publicado[nome] = {"admissoes": np.ma.array(verdade["admissoes"], mask=a), "desligamentos": np.ma.array(verdade["desligamentos"], mask=d),
                           "saldo": np.ma.array(verdade["admissoes"] - verdade["desligamentos"], mask=a | d)}
    achado = caged.deduzir(publicado, contado, municipios, 5)
    assert achado["a_vista"] == achado["por_subtracao"] == 0 and achado["intervalos"] >= 1 and achado["programacao_linear"] >= 1


@precisa_dos_motores
def test_deducao_que_nao_chega_a_zero_ou_esconde_demais_nao_grava_nada(tmp_path, monkeypatch):
    from pipeline import educacao
    (tmp_path / "saida").mkdir()
    (tmp_path / "saida" / "caged.json").write_text("versão anterior", encoding="utf-8")
    apertado = copy.deepcopy(REGRAS)
    apertado["supressao"]["criterio_publicacao"] = {"valor_oculto_pct_max": 0.1, "celulas_ocultas_pct_max": 60}
    with pytest.raises(caged.ErroDeDeducao, match="Novo CAGED de 2021, municipio_mes, admissoes: pct_valor_oculto de .*, acima de 0.1"):
        coletar(tmp_path, regras=apertado)
    original = educacao.suprimir_ate_passar
    # Passar só porque um total público foi suposto desconhecido também não vale.
    monkeypatch.setattr(educacao, "suprimir_ate_passar", lambda *a: original(*a) | {"margens_que_nao_podem_ser_publicadas": 2})
    with pytest.raises(caged.ErroDeDeducao, match="só passaria se 2 total.is. de UF ou do Brasil fossem desconhecidos"):
        coletar(tmp_path)

    def nao_chega(*a):
        raise educacao.ErroDeDeducao("o teste de dedução não chegou a zero")
    monkeypatch.setattr(educacao, "suprimir_ate_passar", nao_chega)
    with pytest.raises(caged.ErroDeDeducao, match="não chegou a zero"):
        coletar(tmp_path)
    assert list(arquivos(tmp_path / "saida").values()) == ["versão anterior".encode()]


# --- Fechado e preliminar -------------------------------------------------------------------------------------


@precisa_dos_motores
def test_ano_preliminar_fica_fora_das_tabelas_e_sai_sinalizado_so_no_total(tmp_path):
    resumo = coletar(tmp_path)
    assert {a for a, *_ in valores(tmp_path)} == set(FECHADOS) == {int(a) for a in resumo["anos"]}
    p = resumo["preliminares"]
    assert set(p) == {"2023", "2024"} and all(i["situacao"] == "preliminar" and i["na_tabela"] is False and i["arquivos_ate"] == ULTIMA for i in p.values())
    assert list(p["2023"]["meses"]) == [str(m) for m in meses(202301, 202312)] and list(p["2024"]["meses"]) == ["202401", "202402"]
    certo = contar(registros(), 2024, ULTIMA)
    a, d = (sum(v[i] for (_, m), v in certo.items() if m == 202401) for i in (0, 1))
    assert p["2024"]["meses"]["202401"] == {"admissoes": a, "desligamentos": d, "saldo": a - d}


@pytest.mark.parametrize("competencias, faltam, mensagem", [
    (COMPETENCIAS + meses(202403, 202412), set(), "2023 já fechou: a origem tem os arquivos até 202412. Meça com"),
    (COMPETENCIAS + meses(202403, 202501), set(), "já tem a competência 202501, de um ano que o catálogo não conhece"),
    (meses(202101, 202311), set(), "só vai até 202311, e 2022, fechado no catálogo, precisa dos arquivos até 202312"),
    ([c for c in COMPETENCIAS if c != 202207], set(), "não tem a competência 202207"), (COMPETENCIAS[1:], set(), "não tem a competência 202101"), ([], set(), "não tem a competência 202101"),
    (COMPETENCIAS, {("EXC", 202305)}, "a competência 202305 está na origem sem o arquivo de EXC"),
])
@precisa_dos_motores
def test_competencias_da_origem_que_nao_batem_com_o_catalogo_param_antes_de_baixar(tmp_path, competencias, faltam, mensagem):
    ftp = Ftp(competencias=competencias)
    ftp.faltam = faltam
    with pytest.raises(ErroDeContrato, match=mensagem):
        coletar(tmp_path, ftp)
    assert ftp.baixados == []


@precisa_dos_motores
def test_municipios_demais_sem_movimentacao_ou_mes_vazio_reprovam(tmp_path):
    apertadas = copy.deepcopy(REGRAS)
    apertadas["coleta"]["maximo_municipios_sem_registro"] = 0
    with pytest.raises(ErroDeContrato, match=r"1 municípios sem nenhuma movimentação, como \['3500105'\]"):
        coletar(tmp_path, regras=apertadas)
    # Um mês em que o país inteiro não admite ninguém não é ano fechado.
    linhas = registros()
    linhas["MOV", 202107] = [l for l in linhas["MOV", 202107] if l["saldomovimentação"] == "-1"]
    linhas["FOR", 202108], linhas["EXC", 202108] = linhas["FOR", 202108][2:], [registro("EXC", 202108, SANTOS, 202106, "1", competênciadec="202106")]
    with pytest.raises(ErroDeContrato, match=r"ano fechado sem nenhuma movimentação em \[202107\]"):
        coletar(tmp_path, Ftp(linhas), regras=regras_de_teste(linhas))


# --- Contrato dos arquivos ------------------------------------------------------------------------------------


COLUNAS = REAIS["coleta"]["colunas"]


@pytest.mark.parametrize("tipo, competencia, mudar, mensagem", [
    ("MOV", 202103, {"competênciamov": "202102"}, "declaração no prazo com outra competência"), ("MOV", 202103, {"indicadordeforadoprazo": "1"}, "declaração no prazo com outra"),
    ("MOV", 202103, {"competênciamov": PESSOAIS[0]}, "competência que não é um mês"), ("MOV", 202103, {"competênciamov": "202113"}, "competência que não é um mês"),
    ("MOV", 202103, {"saldomovimentação": "2"}, "saldomovimentação que não é 1 nem -1"), ("MOV", 202103, {"saldomovimentação": ""}, "saldomovimentação que não é"),
    ("MOV", 202103, {"município": PESSOAIS[1]}, "município que não é da DTB nem 999999"), ("MOV", 202103, {"município": SANTOS}, "município que não é da DTB"),
    ("MOV", 202103, {"município": "359999"}, "município que não é da DTB"),
    ("FOR", 202203, {"competênciamov": "202203"}, "atraso que não é de 1 a 12 meses"), ("FOR", 202203, {"competênciamov": "202102"}, "atraso que não é de 1 a 12 meses"),
    ("FOR", 202203, {"competênciamov": "202204"}, "atraso que não é de 1 a 12 meses"), ("FOR", 202203, {"indicadordeforadoprazo": "0"}, "fora do prazo com outra competência, ou sem a marca"),
    ("FOR", 202203, {"competênciadec": "202202"}, "fora do prazo com outra competência"),
    ("EXC", 202203, {"competênciaexc": "202202"}, "exclusão com outra competência"), ("EXC", 202203, {"competênciamov": "202204"}, "exclusão de uma movimentação posterior"),
    ("EXC", 202203, {"competênciadec": "202201"}, "declarada antes de acontecer"), ("EXC", 202203, {"competênciamov": "201912"}, "anterior a janeiro de 2020"),
])
@precisa_dos_motores
def test_registro_fora_do_contrato_reprova_sem_dizer_qual(tmp_path, capsys, tipo, competencia, mudar, mensagem):
    linhas = registros()[tipo, competencia]
    linhas = [linhas[0] | mudar, *linhas[1:]]
    with pytest.raises(ErroDeContrato, match=f"Novo CAGED: CAGED{tipo}{competencia}: .*{mensagem}.* em menos de 5 registro") as erro:
        coletar(tmp_path, Ftp({(tipo, competencia): linhas}), registrar=print)
    sem_registro(str(erro.value) + capsys.readouterr().out)
    assert not (tmp_path / "saida").exists()


BOM = em_txt(registros()["MOV", 202103], COLUNAS["MOV"])
CABECALHO, _, RESTO = BOM.partition(b"\r\n")


@pytest.mark.parametrize("corpo, mensagem", [
    (b"", "não é um .7z"), (b"<html>manutencao</html>" * 9, "não é um .7z"), (montar_7z(BOM, "CAGEDMOV202103.txt")[:-40], "cortado|corrompido"),
    (montar_7z(BOM, "CAGEDMOV202102.txt"), "esperava só CAGEDMOV202103.txt"), (montar_7z(BOM, "CAGEDMOV202103.txt", crc=7), "o tamanho ou o CRC-32"),
    (montar_7z(BOM, "CAGEDMOV202103.txt", metodo_7z=b"\x03\x04\x01"), "método 030401"),
    (montar_7z(RESTO, "CAGEDMOV202103.txt"), r"tem 28 colunas, e o contrato, 28; faltam \['competênciamov'"),
    (montar_7z(BOM.replace("município".encode(), b"cidade", 1), "CAGEDMOV202103.txt"), r"faltam \['município'\]"),
    (montar_7z(CABECALHO + b";nova\r\n" + RESTO, "CAGEDMOV202103.txt"), "tem 29 colunas, e o contrato, 28, noutra ordem ou com nome novo"),
    (montar_7z(BOM.decode().encode("latin-1"), "CAGEDMOV202103.txt"), "cabeçalho do .txt não é UTF-8"),
    (montar_7z(CABECALHO + b"\r\n", "CAGEDMOV202103.txt"), "nenhum"), (montar_7z(b"", "CAGEDMOV202103.txt"), "colunas|7z"),
    (montar_7z(BOM + ";".join(PESSOAIS).encode() + b"\r\n", "CAGEDMOV202103.txt"), "linha com 4 colunas, e o cabeçalho, com 28"),
    (montar_7z(BOM + b'"' + PESSOAIS[3].encode() + b";1\r\n", "CAGEDMOV202103.txt"), "o .txt tem"),
])
@precisa_dos_motores
def test_arquivo_estragado_ou_com_outra_forma_reprova_sem_vazar_o_registro(tmp_path, capsys, corpo, mensagem):
    with pytest.raises(ErroDeContrato, match=f"CAGEDMOV202103: .*({mensagem})") as erro:
        coletar(tmp_path, Ftp(corpos={("MOV", 202103): corpo}), registrar=print)
    sem_registro(str(erro.value) + capsys.readouterr().out)
    assert erro.value.__cause__ is None and not (tmp_path / "saida").exists()


@precisa_dos_motores
def test_total_do_pais_diferente_do_catalogo_para_sem_dizer_onde(tmp_path):
    a_mais = registros()["MOV", 202103] + [registro("MOV", 202103, SANTOS, 202103, "1")]
    with pytest.raises(ErroDeContrato, match="Novo CAGED de 2021: .* no país, .* sem município, e o catálogo, conferido com o ministério, tem") as erro:
        coletar(tmp_path, Ftp({("MOV", 202103): a_mais}))
    assert "3548" not in str(erro.value)


@pytest.mark.parametrize("modificado", [None, "", "ontem", "20261340000000"])
@precisa_dos_motores
def test_arquivo_sem_data_de_modificacao_reprova(tmp_path, modificado):
    with pytest.raises(ErroDeContrato, match="sem data de modificação válida"):
        coletar(tmp_path, Ftp(modificado=modificado))


def test_ftp_tenta_de_novo_e_quem_nao_responde_e_falha_de_rede(monkeypatch):
    class Falso:
        erros, corpo, onde = [], b"0123456789", []

        def __init__(self, host, timeout, encoding):
            assert (host, encoding) == ("ftp.mtps.gov.br", "latin-1")
            if Falso.erros:
                raise Falso.erros.pop()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        login = voidcmd = lambda self, *a: None
        # A pasta tem um espaço no nome: a lista vem de dentro dela, e não com ela no pedido.
        cwd = lambda self, pasta: Falso.onde.append(pasta)
        nlst = lambda self: ["2026", "Legado"]
        size = lambda self, caminho: 10
        sendcmd = lambda self, c: "213 20261130143700"

        def retrbinary(self, comando, receber, bloco):
            receber(Falso.corpo)
    monkeypatch.setattr(ftplib, "FTP", Falso)
    esperas, ftp = [], caged.Mte(dormir=lambda s: esperas.append(s))
    Falso.erros = [TimeoutError("caiu"), ftplib.error_temp("421 cheio")]
    assert ftp.listar(caged.PASTA) == ["2026", "Legado"] and esperas == [5.0, 10.0] and Falso.onde == [caged.PASTA]
    assert ftp.ficha("/x/a.7z") == {"tamanho": 10, "modificado_em": "20261130143700"} and ftp.baixar("/x/a.7z") == Falso.corpo
    Falso.corpo = b"01234"
    with pytest.raises(rede.ErroDeRede, match="ftp://ftp.mtps.gov.br/x/a.7z não respondeu após 3 tentativas .EOFError: arquivo pela metade"):
        ftp.baixar("/x/a.7z")


# --- Privacidade e arquivos -----------------------------------------------------------------------------------


@precisa_dos_motores
def test_nenhum_registro_sai_em_arquivo_resumo_ou_log(tmp_path, capsys):
    coletar(tmp_path, registrar=print)
    escritos, log = arquivos(tmp_path), capsys.readouterr().out
    assert sorted(escritos) == ["saida/caged.json", "saida/municipio_ano.parquet", "saida/municipio_mes.parquet"]
    for texto in [log, *(b.decode("latin-1") for b in escritos.values())]:
        sem_registro(texto)
    assert "lidos os arquivos até 202402: " in log and "2021: " in log and "dedução: zero por subtração e nos dois motores" in log
    for nome in REAIS["tabelas"]:
        assert len(valores(tmp_path, nome)) == pq.read_metadata(tmp_path / "saida" / f"{nome}.parquet").num_rows
    # O número escondido não está em lugar nenhum do resumo: nem o verdadeiro de Borá, nem o total da UF.
    resumo = json.loads(escritos["saida/caged.json"])
    assert BORA not in json.dumps(resumo) and "SP" not in json.dumps(resumo["anos"])


@precisa_dos_motores
def test_a_contagem_escondida_nao_fica_debaixo_do_nulo():
    publicado, contado, _ = caso(A, D, QUADRADO)
    coluna = caged.tabela_final(caged.MENSAL, {2021: (contado.codigos, publicado[caged.MENSAL])})["admissoes"].combine_chunks()
    dados = memoryview(coluna.buffers()[1]).cast("i")
    assert coluna.null_count == 4 and [dados[i] for i, v in enumerate(coluna.to_pylist()) if v is None] == [0] * 4


@precisa_dos_motores
def test_parquets_sem_compressao_com_sha256_e_resumo_com_a_fonte(tmp_path):
    resumo, pasta = coletar(tmp_path), tmp_path / "saida"
    assert json.loads((pasta / "caged.json").read_text(encoding="utf-8")) == json.loads(json.dumps(resumo)) and b"\r" not in (pasta / "caged.json").read_bytes()
    for nome, item in resumo["arquivos"].items():
        bruto, meta = (pasta / nome).read_bytes(), pq.read_metadata(pasta / nome)
        assert (item["bytes"], item["sha256"], item["linhas"]) == (len(bruto), rede.sha256(bruto), meta.num_rows)
        assert {meta.row_group(0).column(i).compression for i in range(meta.num_columns)} == {"UNCOMPRESSED"}
    linhas = [(l["ano"], l["codigo"], l["mes"]) for l in pq.read_table(pasta / "municipio_mes.parquet").to_pylist()]
    assert linhas == sorted(set(linhas)) and len(linhas) == 2 * 12 * (len(MUNICIPIOS) - 1)
    corpo, fonte = Ftp().corpo("EXC", 202101), resumo["fontes"]["CAGEDEXC202101"]
    assert fonte == {"url": "ftp://ftp.mtps.gov.br/pdet/microdados/NOVO CAGED/2021/202101/CAGEDEXC202101.7z", "bytes": len(corpo), "modificado_em": "2026-06-16T17:14:04Z",
                     "sha256": rede.sha256(corpo), "registros": None}
    assert len(resumo["fontes"]) == 3 * len(COMPETENCIAS) and resumo["fontes"]["CAGEDMOV202101"]["registros"] == sum(map(sum, POR_MES.values()))
    assert (resumo["publicacao"], resumo["supressao"]["k"], resumo["coletado_em"]) == ({"site": False}, 5, "2026-12-25T06:00:00Z")


@precisa_dos_motores
def test_mesma_origem_da_os_mesmos_bytes_em_qualquer_ordem_de_registro(tmp_path):
    coletar(tmp_path)
    coletar(tmp_path, nome="de_novo")
    coletar(tmp_path, Ftp({c: l[::-1] for c, l in registros().items()}), nome="ao_contrario")
    a, b, c = (arquivos(tmp_path / n) for n in ("saida", "de_novo", "ao_contrario"))
    assert a == b and all(a[n] == c[n] for n in a if n.endswith(".parquet"))


@precisa_dos_motores
def test_limite_de_tamanho_preserva_a_saida_anterior(tmp_path):
    coletar(tmp_path)
    antes, apertadas = arquivos(tmp_path / "saida"), copy.deepcopy(REGRAS)
    apertadas["superficie"]["maximo_bytes_por_arquivo"] = 500
    with pytest.raises(ErroDeContrato, match="municipio_ano.parquet tem .* bytes, e o limite"):
        coletar(tmp_path, regras=apertadas)
    assert arquivos(tmp_path / "saida") == antes


@precisa_dos_motores
def test_cache_so_vale_enquanto_a_origem_e_a_copia_forem_as_mesmas(tmp_path):
    cache, primeira, segunda = tmp_path / "cache", Ftp(), Ftp()
    coletar(tmp_path, primeira, cache=cache)
    assert len(primeira.baixados) == 3 * len(COMPETENCIAS) == len(list(cache.glob("*.7z")))
    coletar(tmp_path, segunda, cache=cache, nome="b")
    assert segunda.baixados == [] and arquivos(tmp_path / "saida") == arquivos(tmp_path / "b")
    # A cópia que mudou no disco é baixada de novo, e a origem com outra data, inteira.
    (cache / "CAGEDFOR202205.7z").write_bytes(b"x")
    terceira, quarta = Ftp(), Ftp(modificado="20270101000000")
    coletar(tmp_path, terceira, cache=cache, nome="c")
    coletar(tmp_path, quarta, cache=cache, nome="d")
    assert terceira.baixados == ["CAGEDFOR202205.7z"] and len(quarta.baixados) == 3 * len(COMPETENCIAS)


# --- Linha de comando e alcance -------------------------------------------------------------------------------


def test_comando_publicacao_diz_false_e_erro_nao_vira_false(tmp_path, monkeypatch, capsys):
    assert caged.main(["publicacao"]) == 0 and capsys.readouterr().out == "publicar=false\n"
    caminho, texto = tmp_path / "caged.yaml", (RAIZ / "catalogo" / "caged.yaml").read_text(encoding="utf-8")
    monkeypatch.setattr(caged, "CATALOGO", caminho)
    for ruim in ("publicacao: [", "versao: 1", texto.replace("{ site: false }", "{ site: true }")):
        caminho.write_text(ruim, encoding="utf-8")
        assert caged.main(["publicacao"]) == 1
        lido = capsys.readouterr()
        assert lido.out == "" and "::error title=Novo CAGED, publicação::" in lido.err


@precisa_dos_motores
def test_linha_de_comando(tmp_path, monkeypatch, capsys):
    for variavel in ("CI", "GITHUB_ACTIONS"):
        monkeypatch.delenv(variavel, raising=False)
    lista, original = tmp_path / "ibge.json", caged.coletar
    lista.write_text(json.dumps({"municipios": [{"codigo": c, "uf": u} for c, u in MUNICIPIOS.items()]}), encoding="utf-8")
    trocar = lambda ftp: monkeypatch.setattr(caged, "coletar", lambda municipios, saida, cache, regras, registrar: original(municipios, saida, cache, REGRAS, ftp, AGORA, registrar))
    comando = ["coletar", "--municipios", str(lista), "--saida", str(tmp_path / "saida")]
    trocar(Ftp())
    assert caged.main([*comando, "--cache", str(tmp_path / "cache")]) == 0
    assert f"municipio_mes.parquet: {2 * 12 * (len(MUNICIPIOS) - 1)} linhas, " in capsys.readouterr().out
    trocar(Ftp(corpos={("MOV", 202103): montar_7z(BOM + ";".join(PESSOAIS).encode() + b"\r\n", "CAGEDMOV202103.txt")}))
    assert caged.main(comando) == 1
    lido = capsys.readouterr()
    assert "::error title=Novo CAGED, ErroDeContrato::" in lido.out
    sem_registro(lido.out + lido.err)

    def fora_do_ar(*a, **o):
        raise rede.ErroDeRede("não respondeu")
    monkeypatch.setattr(caged, "coletar", fora_do_ar)
    assert caged.main(comando) == 1 and "ErroDeRede::não respondeu" in capsys.readouterr().out


@pytest.mark.parametrize("variavel", ["CI", "GITHUB_ACTIONS"])
def test_cache_e_recusado_em_ci(tmp_path, monkeypatch, capsys, variavel):
    monkeypatch.setenv(variavel, "true")
    monkeypatch.setattr(caged, "coletar", lambda *a, **o: pytest.fail("não devia coletar"))
    assert caged.main(["coletar", "--municipios", "x", "--saida", str(tmp_path / "s"), "--cache", str(tmp_path / "c")]) == 1
    assert "--cache não vale em CI" in capsys.readouterr().out and not (tmp_path / "c").exists()


def test_alcance_registra_falha_sem_baixar_nada(tmp_path, monkeypatch, capsys):
    ftp = Ftp()
    achado = caged.alcance(ftp)
    assert achado["ultima_competencia"] == ULTIMA and set(achado["arquivos"]) == set(caged.TIPOS) and ftp.baixados == []

    def fora(pasta):
        raise rede.ErroDeRede("sem conexão")
    ftp.listar = fora
    assert caged.alcance(ftp)["erro"] == "sem conexão"
    ftp.listar = lambda pasta: ["Legado"]
    assert caged.alcance(ftp)["erro"] == "o FTP respondeu sem nenhuma competência"
    monkeypatch.setattr(caged, "alcance", lambda: achado)
    saida = tmp_path / "medicao" / "alcance.json"
    assert caged.main(["alcance", "--saida", str(saida)]) == 0 and json.loads(saida.read_text(encoding="utf-8")) == achado
    assert f"última competência {ULTIMA}, em " in capsys.readouterr().out


# --- Workflow -------------------------------------------------------------------------------------------------


def test_medicao_e_manual_so_le_e_so_sobe_agregado():
    texto = (RAIZ / ".github" / "workflows" / "caged-medicao.yml").read_text(encoding="utf-8")
    w = yaml.safe_load(texto)
    assert w[True] == {"workflow_dispatch": None}                     # o YAML lê a chave "on" como true
    assert w["permissions"] == {"contents": "read"} and w["concurrency"] == {"group": "caged-medicao", "cancel-in-progress": False}
    (job,) = w["jobs"].values()
    assert job["runs-on"] == "ubuntu-latest" and job["timeout-minutes"] <= 120 and "permissions" not in job
    comandos = "\n".join(p.get("run", "") for p in job["steps"])
    onde = [comandos.index(c) for c in ("pip install -r requirements.txt", "pipeline.caged alcance --saida build/medicao/alcance.json", "pipeline coletar --saida build/coleta",
                                        "pip install -r requirements-sih.txt", "pipeline.caged coletar --municipios build/coleta/ibge.json --saida build/caged\n")]
    assert onde == sorted(onde) and "/usr/bin/time -v" in comandos
    for proibido in ("schedule:", "deploy-pages", "upload-pages", "git push", "gh release", "secrets.", "github.token", "continue-on-error", "${{", "actions/cache"):
        assert proibido not in texto, proibido
    # Os registros individuais nunca vão para o disco do runner, nem para cache ou artefato. O cache que existe é o do pip.
    assert "--cache" not in comandos and [p["with"]["cache"] for p in job["steps"] if "cache" in p.get("with", {})] == ["pip"]
    (artefato,) = [p for p in job["steps"] if "upload-artifact" in p.get("uses", "")]
    assert artefato["if"] == "always()"
    assert artefato["with"]["path"].split() == ["build/medicao/alcance.json", *(f"build/caged/{n}" for n in ("caged.json", *(t["arquivo"] for t in REAIS["tabelas"].values())))]


def test_fora_a_medicao_nenhum_workflow_coleta_o_caged():
    for caminho in (RAIZ / ".github" / "workflows").glob("*.yml"):
        if caminho.name != "caged-medicao.yml":
            assert "pipeline.caged" not in caminho.read_text(encoding="utf-8") and "build/caged" not in caminho.read_text(encoding="utf-8"), caminho.name
