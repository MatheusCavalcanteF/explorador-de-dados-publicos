"""Ataque conjunto da educação: a versão no ar e a candidata, vistas por quem guardou as duas.

O INEP republica anos antigos (os microdados de 2024 mudaram em 08/07/2026). Se uma escola corrige 3 matrículas, a rede
do município muda 3, e quem tem as duas versões acha essas 3 pessoas por subtração, ainda que cada versão passe sozinha
no teste de dedução. `python -m pipeline.educacao construir --no-ar PASTA` põe esta etapa entre a supressão e a gravação.

**A versão no ar** é lida só do que ela publicou: as tabelas de cada ano e o educacao.json, conferidos pelo SHA-256.
Nada dos microdados antigos entra. Para quem lê, uma célula dela é:
- visível: o valor exato. Par de município e rede que não aparece vale zero;
- nula: ao menos 1; a matrícula da rede, ao menos o número de turmas, e os docentes, ao menos o de escolas;
- FORA (o total menos as cinco etapas): exata, inclusive zero, onde o total e as etapas da rede aparecem; senão, de zero
  para cima, porque a versão no ar não diz em que rede ela existe;
- uma soma: exata quando todas as parcelas são. As margens (educacao.MARGENS) não saem em arquivo nenhum, então a de
  uma versão no ar com parcela oculta não é conhecida aqui. As do Brasil que o resumo traz (relacao_etapas_total) são.
Arquivo que este módulo não conhece para tudo: o dia em que uma página mostrar margens, elas têm de entrar no ataque.

**A candidata** entra como no teste de uma versão só: as tabelas, as margens que não estão marcadas e onde existe FORA.

**Um ano** da versão no ar (`planejar`) pode ser:
- reaproveitado: o mesmo SHA-256 do arquivo do INEP e as mesmas regras (`calculo`). Os arquivos são copiados, byte a byte;
- idêntico: a mesma origem, mas a versão no ar não registra as regras (foi construída sem --no-ar). O ano é refeito e,
  se sai igual, ficam os arquivos dela. Nos dois casos toda diferença é zero;
- recalculado: a origem ou as regras mudaram, e o ano só sai se passar no ataque conjunto;
- novo: a versão no ar não publica nada dele.

**A proteção** só mexe na candidata. Começam ocultas as células que já estavam ocultas no ar e as que mudaram de 1 a k-1
em relação a um valor que a versão no ar entrega. A supressão normal completa o resto, e os dois motores atacam as duas
versões juntas até darem zero contagem e zero diferença de 1 a k-1, em toda soma que se pode montar. O que a versão no
ar já revela sozinha não tem conserto: o ano para com erro.

O critério de publicação é medido depois disso. Não cobre: quem guarda três versões ou mais, porque cada uma só é
comparada com a anterior; a herança das células ocultas reduz esse risco, mas não o elimina.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from . import deducao, deducao_lp, educacao, supressao
from .contrato import ErroDeContrato
from .educacao import ETAPAS, FORA, MUN_REDE, MUN_REDE_ETAPA, REDE, REDE_ETAPA, No, Vista

# Versão do código que decide as células da educação. Um ano só é reaproveitado de uma versão no ar com o mesmo número.
# Suba quando uma mudança puder mudar uma célula publicada ou o veredito de um teste: test_educacao_algoritmo.py confere.
ALGORITMO_DA_EDUCACAO = 2
OCULTA = -1                       # célula nula na versão no ar, dentro das tabelas lidas
CATEGORIAS = [*ETAPAS, FORA]
ARQUIVO = re.compile(r"ideb\.parquet|ano=(\d{4})/(censo_mun_rede|censo_mun_rede_etapa)\.parquet")
NO_AR, CANDIDATA, DIFERENCA = 0, 1, 2


class ErroDeVersoes(ErroDeContrato):
    """A versão no ar não pode ser lida, não fecha com ela mesma ou já revela alguma contagem. Nada é gravado."""


# ---------------------------------------------------------------------------------------------------------------
# A versão no ar


@dataclass
class AnoNoAr:
    """Um ano como a versão no ar o publicou."""
    ano: int
    redes: pd.DataFrame            # codigo, uf, rede, escolas, turmas, matriculas e docentes, com OCULTA onde é nula
    etapas: np.ndarray | None      # linha de `redes` x etapa, com OCULTA; None se a tabela das etapas não saiu
    tabelas: dict[str, pa.Table]
    situacao: dict


@dataclass
class VersaoNoAr:
    anos: dict[int, AnoNoAr]       # só os que têm alguma tabela
    origens: dict[int, str]        # SHA-256 do arquivo do INEP de cada ano
    calculo: dict | None           # as regras com que foi calculada; None na que foi construída sem --no-ar
    arquivos: dict[str, tuple[dict, bytes]]
    sha256: str                    # do educacao.json


@dataclass
class Plano:
    situacao: str                  # reaproveitado, verificar, recalculado ou novo
    motivo: str


def calculo(regras: dict, regras_inep: dict) -> dict:
    """As regras que decidem as células do Censo Escolar, para registrar na versão e comparar com a seguinte. Qualquer
    mudança conta, inclusive de texto: recalcular é sempre seguro. O Ideb fica de fora, porque não tem supressão."""
    # Um ano novo não muda os outros: as listas de anos ficam de fora, a da base e a do esquema v2.
    coleta = {c: v for c, v in regras_inep["bases"]["inep_censo_escolar"].items() if c != "anos"}
    coleta["v2"] = {c: v for c, v in coleta["v2"].items() if c != "anos"}
    partes = {"supressao": regras["supressao"], "versoes": regras["versoes"], "censo": regras["censo"], "tabelas": {t: regras["tabelas"][t] for t in (REDE, REDE_ETAPA)},
              "coleta": coleta, "margens": educacao.MARGENS}
    texto = json.dumps(partes, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return {"regras_sha256": hashlib.sha256(texto.encode("utf-8")).hexdigest(), "algoritmo_da_educacao": ALGORITMO_DA_EDUCACAO,
            "algoritmo_de_supressao": supressao.ALGORITMO_DE_SUPRESSAO}


def ano_no_ar(ano: int, tabelas: dict[str, pa.Table], situacao: dict, regras: dict) -> AnoNoAr:
    """Confere que as tabelas são o que este pipeline publicaria e as devolve alinhadas. ErroDeVersoes se não forem."""
    onde, k, ordem = f"Versão no ar da educação, {ano}", regras["supressao"]["k"], list(regras["censo"]["redes"].values())

    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroDeVersoes(f"{onde}: {mensagem}")

    def ler(tid: str) -> pd.DataFrame:
        tabela, colunas = tabelas[tid], [*educacao.CHAVES[tid], *educacao.METRICAS[tid]]
        exigir(tabela.schema.names == colunas, f"{tid} com as colunas {tabela.schema.names}, e não {colunas}")
        for coluna in colunas:
            pessoas = (tid, coluna) in educacao.DE_PESSOAS
            exigir(pessoas or not tabela[coluna].null_count, f"{tid} com valor nulo em {coluna}")
            if coluna in educacao.METRICAS[tid]:
                exigir(pa.types.is_integer(tabela.schema.field(coluna).type), f"{tid}.{coluna} não é um número inteiro")
                valor = tabela[coluna].to_numpy(zero_copy_only=False)
                exigir(not (valor < 0).any(), f"{tid}.{coluna} com valor negativo")
                exigir(not pessoas or not ((valor >= 1) & (valor < k)).any(), f"{tid} mostra {coluna} de 1 a {k - 1}")
        df = pd.DataFrame({c: tabela[c].fill_null(OCULTA).to_numpy() if c in educacao.METRICAS[tid] else tabela[c].to_pylist() for c in colunas})
        exigir((df["ano"] == ano).all(), f"{tid} com linha de outro ano")
        exigir(df["rede"].isin(ordem).all(), f"{tid} com rede fora de {ordem}")
        exigir(not df.duplicated(educacao.CHAVES[tid]).any(), f"{tid} com linha repetida")
        return df

    relacao = situacao.get("relacao_etapas_total") or {}
    exigir(all(c in relacao and (relacao[c] is None or type(relacao[c]) is int) for c in ("qt_mat_bas", "soma_etapas", "diferenca")),
           "relacao_etapas_total sem os totais do Brasil")
    exigir(REDE in tabelas and set(tabelas) <= {REDE, REDE_ETAPA}, f"tabelas {sorted(tabelas)}: sem {REDE} não há o que comparar")
    redes = ler(REDE)
    redes["rede"] = pd.Categorical(redes["rede"], categories=ordem)
    redes = redes.sort_values(["codigo", "rede"], ignore_index=True)
    # A mesma rede com outra UF não é linha repetida, mas quebraria o alinhamento.
    exigir(not redes.duplicated(["codigo", "rede"]).any(), f"{REDE} com linha repetida de município e rede")
    exigir((redes.groupby("codigo")["uf"].nunique() == 1).all(), f"{REDE} com município em duas UFs")
    etapas = None
    if REDE_ETAPA in tabelas:
        df = ler(REDE_ETAPA)
        linha = pd.MultiIndex.from_arrays([redes["codigo"], redes["uf"], redes["rede"].astype(str)]).get_indexer(
            pd.MultiIndex.from_frame(df[["codigo", "uf", "rede"]]))
        exigir((linha >= 0).all() and df["etapa"].isin(ETAPAS).all() and len(df) == len(redes) * len(ETAPAS),
               f"{REDE_ETAPA} não tem uma linha por etapa de cada município e rede de {REDE}")
        etapas = np.zeros((len(redes), len(ETAPAS)), dtype=np.int64)
        etapas[linha, df["etapa"].map(ETAPAS.index)] = df["matriculas"]
        total = redes["matriculas"].to_numpy()
        # Cada oculta tem ao menos uma pessoa.
        minimo = np.where(etapas == OCULTA, 1, etapas).sum(axis=1)
        exigir(not ((total != OCULTA) & (total < minimo)).any(), "total da rede menor que a soma das etapas")
    return AnoNoAr(ano, redes, etapas, dict(tabelas), situacao)


def ler_no_ar(pasta: Path, regras: dict, regras_inep: dict) -> VersaoNoAr:
    """Uma saída de `pipeline.educacao construir`, inteira na memória, depois de conferida. ErroDeVersoes se faltar
    arquivo, se algum não bater com o SHA-256 declarado, se ela não for publicável ou se as regras não permitirem a
    comparação: outro k, outros motores ou contagem de pessoas sem supressão."""
    pasta = Path(pasta)

    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroDeVersoes(f"Versão no ar da educação, {pasta}: {mensagem}")

    try:
        bruto = (pasta / educacao.RESUMO).read_bytes()
        resumo = json.loads(bruto)
        situacoes, declarados, fontes = resumo["anos"], resumo["arquivos"], resumo["fontes"]
        sup, tabelas = resumo["supressao"], resumo["tabelas"]
        exigir(resumo["publicavel"] is True, "a versão não é publicável")
        exigir(sup["k"] == regras["supressao"]["k"], f"foi calculada com k = {sup['k']}, e as regras de agora têm k = "
               f"{regras['supressao']['k']}. O ataque conjunto não compara versões com k diferente")
        exigir(sup["motores"] == educacao.MOTORES, f"não passou pelos motores {educacao.MOTORES}: {sup['motores']}")
        for tid, nome in educacao.DE_PESSOAS:
            exigir(tabelas[tid]["metricas"][nome]["supressao"]["aplica"] is True, f"{tid}.{nome} foi publicada sem supressão")
        arquivos, por_ano = {}, {}
        for nome, item in declarados.items():
            partes = ARQUIVO.fullmatch(nome)
            exigir(partes, f"{nome}: arquivo que o ataque conjunto não conhece")
            exigir((pasta / nome).is_file(), f"{nome}: falta o arquivo")
            dados = (pasta / nome).read_bytes()
            exigir(len(dados) == item["bytes"] and hashlib.sha256(dados).hexdigest() == item["sha256"],
                   f"{nome}: não confere com o SHA-256 de {educacao.RESUMO}")
            arquivos[nome] = (item, dados)
            if partes[1]:
                por_ano.setdefault(int(partes[1]), {})[partes[2]] = pq.read_table(io.BytesIO(dados))
        sobra = sorted({p.relative_to(pasta).as_posix() for p in pasta.rglob("*.parquet")} - set(declarados))
        exigir(not sobra, f"{', '.join(sobra)}: fora da lista de {educacao.RESUMO}")
        exigir(set(por_ano) <= {int(a) for a in situacoes}, f"arquivos de um ano que não está em {educacao.RESUMO}")
        origens = {f["ano"]: f["sha256"] for f in fontes.values() if f["base"] == "inep_censo_escolar"}
        anos = {}
        for ano, situacao in sorted((int(a), s) for a, s in situacoes.items()):
            exigir(situacao["publicavel"] is True, f"{ano} não é publicável")
            exigir(set(por_ano.get(ano, {})) == {REDE, REDE_ETAPA} - set(situacao["nao_publicados"]),
                   f"as tabelas de {ano} não são as que {educacao.RESUMO} diz publicar")
            exigir(isinstance(origens.get(ano), str), f"fontes sem o arquivo do Censo Escolar de {ano}")
            if ano in por_ano:
                anos[ano] = ano_no_ar(ano, por_ano[ano], situacao, regras)
        return VersaoNoAr(anos, origens, (resumo.get("versoes") or {}).get("calculo"), arquivos, hashlib.sha256(bruto).hexdigest())
    except ErroDeVersoes:
        raise
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as erro:
        raise ErroDeVersoes(f"Versão no ar da educação, {pasta}: não é uma saída de pipeline.educacao "
                            f"({educacao.RESUMO}: {type(erro).__name__}: {erro})") from None


def planejar(no_ar: VersaoNoAr, ano: int, origem_sha256: str, atual: dict) -> Plano:
    """O que fazer com um ano desta execução, dada a versão no ar."""
    if ano not in no_ar.anos:
        return Plano("novo", "a versão no ar não publica nada deste ano")
    motivos = []
    if no_ar.origens[ano] != origem_sha256:
        motivos.append("o arquivo do INEP mudou (SHA-256 diferente)")
    if no_ar.calculo is not None and no_ar.calculo != atual:
        motivos.append("as regras da educação ou o algoritmo mudaram")
    if motivos:
        return Plano("recalculado", " e ".join(motivos))
    if no_ar.calculo is None:
        return Plano("verificar", "mesmo arquivo do INEP; a versão no ar não registra as regras com que foi calculada")
    return Plano("reaproveitado", "mesmo arquivo do INEP e mesmas regras: os arquivos são os da versão no ar")


# ---------------------------------------------------------------------------------------------------------------
# As duas versões nas mesmas células


@dataclass
class Juntas:
    """Uma medida nas duas versões. As células são as de `cubo`, com as folhas de uma ou de outra."""
    medida: str
    k: int
    cubo: educacao.Cubo                      # com os valores verdadeiros da candidata, zero onde ela não tem a célula
    posicoes: np.ndarray                     # de cada folha: linha da união de municípios e redes x categoria
    linhas: np.ndarray                       # de cada célula de município x rede: a linha da união
    lo: dict[No, np.ndarray]                 # a versão no ar, como quem lê a vê
    hi: dict[No, np.ndarray]
    escondida: dict[No, np.ndarray]
    exata: dict[No, np.ndarray] = field(default_factory=dict)          # a versão no ar entrega o valor, à vista ou por conta
    valor_no_ar: dict[No, np.ndarray] = field(default_factory=dict)    # esse valor; só vale onde `exata`
    vista: Vista | None = None
    na_candidata: dict[No, np.ndarray] = field(default_factory=dict)   # a célula de `vista.cubo`, ou -1 se nela é zero

    @property
    def arestas(self) -> list[tuple[str, str, np.ndarray]]:
        return [(educacao._nome(a), educacao._nome(b), i) for a, b, i in self.cubo.arestas]

    def levar(self, no: No, mascara: np.ndarray) -> np.ndarray:
        """Uma máscara das células comuns nas células da candidata. A que nela é zero fica de fora: zero é público."""
        onde = self.na_candidata[no]
        saida = np.zeros(self.vista.cubo.valor[no].size, dtype=bool)
        saida[onde[mascara & (onde >= 0)]] = True
        return saida

    def candidata(self) -> tuple[dict, dict, dict]:
        """O menor e o maior valor de cada célula e a máscara das escondidas, com a supressão que `vista` tem agora."""
        saida = []
        for lado, vazio in zip(educacao._limites(self.vista), (0, 0, False)):
            # O índice -1 cai no valor acrescentado no fim: célula que na candidata é zero.
            saida.append({no: np.append(lado[no], vazio)[onde] for no, onde in self.na_candidata.items()})
        return tuple(saida)


def _folhas_no_ar(no_ar: AnoNoAr, medida: str) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """(mínimo e máximo de cada categoria por linha, mínimo e máximo do total da rede) para quem lê a versão no ar."""
    redes = no_ar.redes
    total = redes[medida].to_numpy(np.int64)
    piso = np.maximum(redes[["escolas", "turmas"] if medida == "matriculas" else ["escolas"]].max(axis=1).to_numpy(np.int64), 1)
    t_lo, t_hi = np.where(total == OCULTA, piso, total), np.where(total == OCULTA, deducao.INF, total)
    if medida == "docentes":
        return t_lo[:, None], t_hi[:, None], t_lo, t_hi
    lo, hi = np.zeros((total.size, len(CATEGORIAS)), dtype=np.int64), np.full((total.size, len(CATEGORIAS)), deducao.INF, dtype=np.int64)
    if no_ar.etapas is not None:
        etapas, ocultas = no_ar.etapas, no_ar.etapas == OCULTA
        lo[:, :-1], hi[:, :-1] = np.where(ocultas, 1, etapas), np.where(ocultas, deducao.INF, etapas)
        inteira = (total != OCULTA) & ~ocultas.any(axis=1)
        lo[inteira, -1] = hi[inteira, -1] = (total - etapas.sum(axis=1))[inteira]
    # Rede sem matrícula não tem nada em categoria nenhuma.
    hi[total == 0] = 0
    return lo, hi, t_lo, t_hi


def _montar(medida: str, k: int, uniao: pd.DataFrame, valores: np.ndarray, folhas: tuple, relacao: dict | None, onde: str) -> Juntas:
    """O lado da versão no ar em todas as somas, com `folhas` já alinhadas às linhas de `uniao`."""
    f_lo, f_hi, t_lo, t_hi = folhas
    categorias = valores.shape[1]
    posicoes = np.flatnonzero((valores > 0) | (f_hi > 0))
    origem, categoria = np.divmod(posicoes, categorias)
    lugares = educacao._lugares(uniao, origem)
    if medida == "matriculas":
        lugares |= {"etapa": categoria, "grupo": (categoria == len(ETAPAS)).astype(np.int64)}
    cubo = educacao.Cubo(lugares, valores.ravel()[posicoes])
    linhas = origem[cubo.primeira[MUN_REDE]]
    base = {MUN_REDE: (t_lo[linhas], t_hi[linhas])}
    base[cubo.folha] = (f_lo.ravel()[posicoes], f_hi.ravel()[posicoes]) if medida == "matriculas" else base[MUN_REDE]
    lo, hi, escondida = {}, {}, {}
    for no in cubo.nos:
        fino = cubo.folha if {"etapa", "grupo"} & set(no) else MUN_REDE
        if no in base:
            lo[no], hi[no] = (v.copy() for v in base[no])
        else:
            # Soma: o mínimo é o das parcelas; exata quando todas são. O resto, os motores deduzem.
            grupo, n = cubo.linha(fino, no), cubo.valor[no].size
            lo[no] = np.zeros(n, dtype=np.int64)
            np.add.at(lo[no], grupo, base[fino][0])
            incerta = np.bincount(grupo, weights=base[fino][0] != base[fino][1], minlength=n) > 0
            hi[no] = np.where(incerta, deducao.INF, lo[no])
        # À vista, só as células das tabelas. FORA nunca está.
        escondida[no] = np.ones(cubo.valor[no].size, dtype=bool)
    escondida[MUN_REDE] = base[MUN_REDE][0] != base[MUN_REDE][1]
    if medida == "matriculas":
        escondida[MUN_REDE_ETAPA] = (base[cubo.folha][0] != base[cubo.folha][1]) | (categoria == len(ETAPAS))
    juntas = Juntas(medida, k, cubo, posicoes, linhas, lo, hi, escondida)
    for no, celulas, valor in _do_resumo(cubo, categoria, relacao):
        if (valor < lo[no][celulas]).any() or (valor > hi[no][celulas]).any() or (valor and not celulas.any()):
            raise ErroDeVersoes(f"{onde}: o total do Brasil em {educacao.RESUMO} não fecha com as tabelas")
        lo[no][celulas] = hi[no][celulas] = valor
    return juntas


def _do_resumo(cubo: educacao.Cubo, categoria: np.ndarray, relacao: dict | None) -> list[tuple[No, np.ndarray, int]]:
    """As somas do Brasil que o resumo do ano publica: matrículas, as das cinco etapas e as de fora delas."""
    if relacao is None:
        return []
    fora = categoria[cubo.primeira["grupo",]] == len(ETAPAS)
    somas = [((), np.ones(cubo.valor[()].size, dtype=bool), relacao["qt_mat_bas"]), (("grupo",), ~fora, relacao["soma_etapas"]),
             (("grupo",), fora, relacao["diferenca"])]
    return [s for s in somas if s[2] is not None]


def _fechar_no_ar(j: Juntas, onde: str) -> None:
    """O que a versão no ar entrega sozinha. Se ela se contradiz, ou já revela alguma contagem, nada aqui a conserta."""
    sistema = _sistema(j, j.lo, j.hi, j.escondida, None)
    try:
        sistema.propagar()
    except ValueError as erro:
        raise ErroDeVersoes(f"{onde}: não fecha com as próprias somas. {erro}") from None
    if reveladas := sistema.total_pequenas_reveladas():
        raise ErroDeVersoes(f"{onde}: sozinha, já revela {reveladas} contagem(ns) de {j.medida} de 1 a {j.k - 1}")
    j.valor_no_ar = {no: sistema.nos[educacao._nome(no)].lo for no in j.cubo.nos}
    j.exata = {no: sistema.nos[educacao._nome(no)].hi == j.valor_no_ar[no] for no in j.cubo.nos}


def _onde(no_ar: AnoNoAr) -> str:
    return f"Versão no ar da educação, {no_ar.ano}"


def _relacao(no_ar: AnoNoAr, medida: str) -> dict | None:
    return no_ar.situacao["relacao_etapas_total"] if medida == "matriculas" else None


def conferir_ano(no_ar: AnoNoAr, k: int) -> None:
    """Confere um ano antes de reaproveitá-lo: fecha com as próprias somas e não revela nada sozinho."""
    for medida in ("matriculas", "docentes"):
        folhas = _folhas_no_ar(no_ar, medida)
        _fechar_no_ar(_montar(medida, k, no_ar.redes, np.zeros_like(folhas[0]), folhas, _relacao(no_ar, medida), _onde(no_ar)), _onde(no_ar))


def alinhar(medida: str, redes: pd.DataFrame, vista: Vista, no_ar: AnoNoAr, k: int) -> Juntas:
    """As duas versões nas mesmas células: a união dos pares de município e rede. O que uma não tem vale zero nela."""
    chaves = [d[["codigo", "uf", "rede"]].astype({"rede": redes["rede"].dtype}) for d in (no_ar.redes, redes)]
    uniao = pd.concat(chaves).drop_duplicates().sort_values(["codigo", "rede"], ignore_index=True)
    if uniao.groupby("codigo")["uf"].nunique().max() > 1:
        raise ErroDeVersoes(f"{_onde(no_ar)}: município em outra UF que não a da DTB de agora")
    linha_no_ar, linha = (pd.MultiIndex.from_frame(uniao[["codigo", "rede"]]).get_indexer(pd.MultiIndex.from_frame(c[["codigo", "rede"]]))
                          for c in chaves)
    colunas = CATEGORIAS if medida == "matriculas" else [medida]
    valores = np.zeros((len(uniao), len(colunas)), dtype=np.int64)
    valores[linha] = redes[colunas].to_numpy(np.int64)
    folhas = []
    for lado in _folhas_no_ar(no_ar, medida):
        inteiro = np.zeros((len(uniao), *lado.shape[1:]), dtype=np.int64)
        inteiro[linha_no_ar] = lado
        folhas.append(inteiro)
    j = _montar(medida, k, uniao, valores, tuple(folhas), _relacao(no_ar, medida), _onde(no_ar))
    # A folha da candidata em cada folha comum, e daí as somas: as mesmas folhas caem nas células que se correspondem.
    da_candidata = np.flatnonzero(redes[colunas].to_numpy(np.int64).ravel())
    onde, categoria = np.divmod(da_candidata, len(colunas))
    folha = np.searchsorted(j.posicoes, linha[onde] * len(colunas) + categoria)
    for no in j.cubo.nos:
        j.na_candidata[no] = np.full(j.cubo.valor[no].size, -1, dtype=np.int64)
        j.na_candidata[no][j.cubo.grupo[no][folha]] = vista.cubo.grupo[no]
    j.vista = vista
    _fechar_no_ar(j, _onde(no_ar))
    return j


# ---------------------------------------------------------------------------------------------------------------
# O ataque, com os dois motores


@dataclass
class Achado:
    """O que um motor revelou com as duas versões juntas, e onde, nas células da candidata."""
    no_ar: int
    candidata: int
    diferencas: int
    inconclusivas: int = 0
    contagens: dict[No, np.ndarray] = field(default_factory=dict)      # da candidata, exatas
    mudancas: dict[No, np.ndarray] = field(default_factory=dict)       # diferenças de 1 a k-1, exatas

    @property
    def total(self) -> int:
        return self.no_ar + self.candidata + self.diferencas + self.inconclusivas


def _sistema(j: Juntas, lo: dict, hi: dict, escondida: dict, valor: dict | None) -> deducao.Sistema:
    s = deducao.Sistema(j.k)
    for no in j.cubo.nos:
        s.no(educacao._nome(no), np.where(escondida[no], deducao.LIVRE, deducao.VISIVEL), None if valor is None else valor[no],
             no in (MUN_REDE, MUN_REDE_ETAPA), lo=lo[no], hi=hi[no])
    for fino, grosso, indice in j.arestas:
        s.aresta(fino, grosso, indice)
    return s


def _por_intervalos(j: Juntas) -> Achado:
    lo, hi, escondida = j.candidata()
    sistemas = [_sistema(j, j.lo, j.hi, j.escondida, None), _sistema(j, lo, hi, escondida, j.cubo.valor)]
    try:
        deducao.atacar_juntos(sistemas, [])
        intervalos = [{nome: (no.lo, no.hi) for nome, no in s.nos.items()} for s in sistemas]
        pares = deducao.diferencas(*intervalos, j.arestas, j.k)
    except ValueError as erro:
        raise ErroDeVersoes(f"As duas versões não fecham entre si ({j.medida}): {erro}") from None
    sistemas[1].conferir_solidez()
    achado = Achado(sistemas[0].total_pequenas_reveladas(), sistemas[1].total_pequenas_reveladas(),
                    sum(p["pequenas_diretas"] + p["pequenas_pela_cadeia"] for p in pares.values()))
    if achado.total:
        d_lo, d_hi, _ = deducao._intervalos_da_diferenca(*intervalos)
        deducao._propagar_diferencas(d_lo, d_hi, j.arestas)
        for no in j.cubo.nos:
            nome, vista = educacao._nome(no), j.vista
            exata = j.levar(no, escondida[no] & (intervalos[1][nome][0] == intervalos[1][nome][1]))
            # Uma oculta grande que ficou exata deixa de proteger as vizinhas, como no teste de uma versão só.
            protege = vista.oculta[no] & ~vista.nunca[no] if no in vista.oculta else np.zeros(exata.size, dtype=bool)
            achado.contagens[no] = exata & (protege | (vista.cubo.valor[no] < j.k))
            achado.mudancas[no] = j.levar(no, (d_lo[nome] == d_hi[nome]) & supressao.pequena(np.abs(d_lo[nome]), j.k))
    return achado


@dataclass
class Alvos:
    """O que a programação linear decide: `const` + variável `b` - variável `a` (-1 quando a parcela é fixa)."""
    tipo: np.ndarray               # NO_AR, CANDIDATA ou DIFERENCA
    no: np.ndarray                 # posição em cubo.nos
    celula: np.ndarray
    a: np.ndarray
    b: np.ndarray
    const: np.ndarray

    def valor(self, x: np.ndarray) -> np.ndarray:
        x = np.append(x, 0.0)
        return self.const + x[self.b] - x[self.a]

    def objetivo(self, pesos: np.ndarray, quais: np.ndarray, livres: int) -> np.ndarray:
        return (np.bincount(np.where(self.b[quais] < 0, livres, self.b[quais]), weights=pesos[quais], minlength=livres + 1)
                - np.bincount(np.where(self.a[quais] < 0, livres, self.a[quais]), weights=pesos[quais], minlength=livres + 1))[:livres]


def _alvos(j: Juntas, programa: deducao_lp.Programa, escondidas: list[dict]) -> Alvos:
    partes = []
    for i, no in enumerate(j.cubo.nos):
        nome = educacao._nome(no)
        for tipo in (NO_AR, CANDIDATA):
            celulas = np.flatnonzero(escondidas[tipo][nome])
            b, const = programa.termo(tipo, nome, celulas)
            partes.append((np.full(celulas.size, tipo), np.full(celulas.size, i), celulas, np.full(celulas.size, -1), b, const))
        celulas = np.arange(j.cubo.valor[no].size)
        (a, ca), (b, cb) = programa.termo(NO_AR, nome, celulas), programa.termo(CANDIDATA, nome, celulas)
        partes.append((np.full(celulas.size, DIFERENCA), np.full(celulas.size, i), celulas, a, b, cb - ca))
    return Alvos(*(np.concatenate(c) for c in zip(*partes)))


def _sobreviventes(j: Juntas, programa: deducao_lp.Programa, alvos: Alvos) -> np.ndarray:
    """Os alvos que os limites das variáveis e alguns pontos viáveis não bastam para dar como seguros. Descartar com
    ponto viável é sempre certo: dois pontos com inteiros diferentes, ou um com valor que não é de 1 a k-1, mostram que o
    alvo não está fixo numa contagem pequena. Sobrar não quer dizer revelado: quem diz isso é `_decidir`."""
    dif = alvos.tipo == DIFERENCA
    lo, hi = np.append(programa.lo, 0.0), np.append(programa.hi, 0.0)
    possivel = lambda baixo, alto: deducao_lp._possivel(baixo, alto, j.k, dif)
    viva = possivel(deducao_lp._acima(alvos.const + lo[alvos.b] - hi[alvos.a]), deducao_lp._abaixo(alvos.const + hi[alvos.b] - lo[alvos.a]))
    menor, maior = np.full(dif.size, np.inf), np.full(dif.size, -np.inf)
    sorteio, sinais = np.random.default_rng(20261223), np.ones(dif.size)
    for amostra in range(educacao.AMOSTRAS):
        # Todos para cima; depois, em pares, uma direção sorteada e a oposta.
        if amostra:
            sinais = -sinais if amostra % 2 == 0 else sorteio.choice([-1.0, 1.0], size=dif.size)
        if not (viva & ((alvos.a >= 0) | (alvos.b >= 0))).any():
            break
        ponto, _ = programa.resolver(alvos.objetivo(sinais, viva, programa.livres), maximizar=True, teto=True)
        if ponto is not None:
            valor = alvos.valor(ponto)
            menor, maior = np.minimum(menor, valor), np.maximum(maior, valor)
            viva &= possivel(deducao_lp._abaixo(maior), deducao_lp._acima(menor))
    return np.flatnonzero(viva)


def _decidir(j: Juntas, programa: deducao_lp.Programa, alvos: Alvos, t: int) -> bool | None:
    """Se o alvo está revelado; None quando não dá para saber. O teto das variáveis só encolhe o conjunto: pode dar como
    revelado o que não está, nunca o contrário."""
    objetivo = alvos.objetivo(np.ones(alvos.tipo.size), np.arange(alvos.tipo.size) == t, programa.livres)
    extremos = []
    for maximizar in (False, True):
        ponto, _ = programa.resolver(objetivo, maximizar=maximizar, teto=True)
        if ponto is None:
            return None
        extremos.append(np.array([alvos.const[t] + objetivo @ ponto]))
    baixo, alto = deducao_lp._acima(extremos[0]), deducao_lp._abaixo(extremos[1])
    return bool(baixo[0] == alto[0] and deducao_lp._possivel(baixo, alto, j.k, alvos.tipo[t] == DIFERENCA)[0])


def _por_programacao_linear(j: Juntas) -> Achado:
    """O motor decide se há algo revelado. Ele diz quantas células, não quais, e desiste do que passa de LIMITE_INTEIRO.
    Quando algo sobra, cada alvo é decidido à parte, com o mesmo programa. ImportError quando falta o scipy."""
    import scipy.optimize  # noqa: F401  # antes de tudo: sem ele, o motor não rodou, e isso nunca é zero

    lados = [{educacao._nome(no): v for no, v in lado.items()} for lado in (j.lo, j.hi, j.escondida, *j.candidata())]
    versoes, escondidas = [(lados[0], lados[1]), (lados[3], lados[4])], [lados[2], lados[5]]
    try:
        r = deducao_lp.atacar(versoes, j.arestas, [], escondidas, j.k, [(0, 1)])
    except deducao_lp.SemSolucao as erro:
        raise ErroDeVersoes(f"As duas versões não fecham entre si ({j.medida}): {erro}") from None
    achado = Achado(*(sum(c.values()) for c in (*r["reveladas"], r["diferencas"]["0-1"])), r["detalhe"]["inconclusivas"])
    if not achado.total:
        return achado
    programa = deducao_lp.Programa(versoes, j.arestas, [])
    alvos, certas, em_aberto = _alvos(j, programa, escondidas), [0, 0, 0], 0
    expostas = [{no: np.zeros(j.cubo.valor[no].size, dtype=bool) for no in j.cubo.nos} for _ in range(3)]
    for t in _sobreviventes(j, programa, alvos):
        revelado = _decidir(j, programa, alvos, t)
        if revelado is False:
            continue
        expostas[alvos.tipo[t]][j.cubo.nos[alvos.no[t]]][alvos.celula[t]] = True
        em_aberto += revelado is None
        certas[alvos.tipo[t]] += revelado is True
    # O que o motor declarou revelado vale, ainda que a célula não tenha sido localizada.
    return Achado(max(achado.no_ar, certas[NO_AR]), max(achado.candidata, certas[CANDIDATA]), max(achado.diferencas, certas[DIFERENCA]), em_aberto,
                  {no: j.levar(no, m) for no, m in expostas[CANDIDATA].items()}, {no: j.levar(no, m) for no, m in expostas[DIFERENCA].items()})


# ---------------------------------------------------------------------------------------------------------------
# A proteção da candidata


def _livrar(vista: Vista, alvos: dict[No, np.ndarray], forcadas: dict[No, np.ndarray]) -> int:
    """Esconde o que falta para cada alvo ter dois valores possíveis. Altera `forcadas` e devolve quantas são novas.

    O teste de uma versão só quebra uma soma de cada vez, e entre versões isso não basta: a correção de uma escola muda o
    município, a UF e o Brasil, e a margem que se esconde num nível se refaz pela do nível de baixo. Aqui a pergunta é
    feita inteira, num programa linear por alvo: qual a mudança mais barata nas células, dentro do que quem lê aceita, que
    deixa o alvo uma unidade maior? O que está à vista e muda nela precisa sumir; com isso, o valor verdadeiro e o seguinte
    servem os dois. Custa mais mexer em célula publicada, pelo valor dela, do que em margem, que não sai em arquivo."""
    from scipy import sparse
    from scipy.optimize import linprog

    cubo, folha, visivel = vista.cubo, vista.cubo.folha, vista.visivel
    somas = [no for no in vista.conhecidos if no != folha]
    n = cubo.valor[folha].size

    def preco(no: No) -> np.ndarray:
        valor = cubo.valor[no]
        if no in vista.tabelas:
            # O total escondido leva junto as etapas da rede.
            base = 10.0 + valor * (1 if no == folha else 2)
        else:
            base = np.full(valor.size, 5.0 if no in ((), ("etapa",)) else 1.0)       # as do Brasil, que o resumo mostra
        # Um desempate pequeno e fixo, para que o mais barato seja um só.
        return base + 0.5 * np.arange(valor.size) / max(valor.size, 1)

    def folga(no: No) -> np.ndarray:
        piso = vista.piso.get(no, np.ones(cubo.valor[no].size)) if no in vista.tabelas else np.zeros(cubo.valor[no].size)
        return (cubo.valor[no] - piso).astype(float)

    # Variáveis: quanto cada folha sobe e desce, e quanto cada soma conhecida sobe e desce.
    blocos = [sparse.csr_matrix((np.ones(n), (cubo.grupo[no], np.arange(n))), shape=(cubo.valor[no].size, n)) for no in somas]
    soma = sparse.vstack(blocos).tocsr()
    igualdades = sparse.hstack([soma, -soma, -sparse.identity(soma.shape[0]), sparse.identity(soma.shape[0])]).tocsr()
    precos = {no: np.where(visivel[no], preco(no), 0.0) for no in (folha, *somas)}
    desce = np.concatenate([folga(folha), *(folga(no) for no in somas)])
    sobe = np.full(desce.size, np.inf)
    limites = np.column_stack([np.zeros(2 * desce.size), np.concatenate([sobe[:n], desce[:n], sobe[n:], desce[n:]])])
    novas, feitos = 0, set()
    for no in cubo.nos:
        for celula in np.flatnonzero(alvos[no]):
            if int(cubo.classe[no][celula]) in feitos:
                continue
            feitos.add(int(cubo.classe[no][celula]))
            dentro = (cubo.grupo[no] == celula).astype(float)
            alvo = sparse.csr_matrix(np.concatenate([dentro, -dentro, np.zeros(2 * soma.shape[0])]))
            custo = np.concatenate([precos[folha], precos[folha], *[np.concatenate([precos[s] for s in somas])] * 2])
            r = linprog(custo, A_eq=sparse.vstack([igualdades, alvo]).tocsr(), b_eq=np.append(np.zeros(soma.shape[0]), 1.0),
                        bounds=limites, method="highs")
            if r.status != 0:
                continue
            muda = np.concatenate([r.x[:n] - r.x[n:2 * n], r.x[2 * n:2 * n + soma.shape[0]] - r.x[2 * n + soma.shape[0]:]])
            onde = 0
            for s in (folha, *somas):
                parte = np.abs(muda[onde:onde + cubo.valor[s].size]) > 1e-7
                onde += parte.size
                some = parte & visivel[s]
                novas += int(some.sum())
                forcadas[s] |= some
                visivel[s] &= ~some
                precos[s][some] = 0.0
    return novas


def _reforcar(j: Juntas, achado: Achado, forcadas: dict[No, np.ndarray]) -> int:
    """O que ocultar a mais depois de um ataque que revelou algo, na candidata. Sem o scipy, o resultado não vai poder ser
    publicado, e serve o reforço do teste de uma versão só."""
    alvos = {no: achado.contagens[no] | achado.mudancas[no] for no in j.cubo.nos}
    try:
        return _livrar(j.vista, alvos, forcadas)
    except ImportError:
        return educacao._reforcar(j.vista, alvos, forcadas)


def _inicio(j: Juntas, no_ar: AnoNoAr) -> dict[No, np.ndarray]:
    """As células que a candidata já começa escondendo: as nulas da versão no ar, que ela não pode passar a mostrar, e as
    que mudaram de 1 a k-1 em relação a um valor que a versão no ar entrega."""
    forcadas = {}
    for no in j.vista.conhecidos:
        mudou = j.exata[no] & supressao.pequena(np.abs(j.cubo.valor[no] - j.valor_no_ar[no]), j.k)
        forcadas[no] = j.levar(no, mudou) & ~j.vista.nunca[no]
        if no in j.vista.tabelas and (no != MUN_REDE_ETAPA or no_ar.etapas is not None):
            forcadas[no] |= j.levar(no, j.escondida[no]) & ~j.vista.nunca[no]
    return forcadas


def suprimir_ate_passar(j: Juntas, no_ar: AnoNoAr, max_rodadas: int, exigir_lp: bool, rotulo: str) -> tuple[dict, dict]:
    """Supressão da candidata, os dois motores sobre as duas versões e reforço, até os dois darem zero. Devolve o
    resultado no formato de educacao.suprimir_ate_passar e o do conjunto. ErroDeDeducao se não chegar a zero."""
    vista, forcadas, rodadas, rotulo = j.vista, _inicio(j, no_ar), [], f"{rotulo}, com a versão no ar"
    while True:
        vista.oculta = educacao._suprimir(vista, forcadas)
        achado, linear = _por_intervalos(j), None
        ocultas = sum(int((vista.oculta[t] & ~vista.nunca[t]).sum()) for t in vista.tabelas)
        rodada = {"ocultas": ocultas, "intervalos": achado.total, "programacao_linear": None}
        rodadas.append(rodada)
        if achado.total == 0:
            try:
                achado = linear = _por_programacao_linear(j)
            except ImportError as erro:
                if exigir_lp:
                    raise educacao.ErroDeDeducao(f"{rotulo}: o motor por programação linear não pôde rodar: {erro}") from None
                break
            rodada["programacao_linear"] = linear.total
            if linear.total == 0:
                break
        if achado.no_ar:
            raise ErroDeVersoes(f"{_onde(no_ar)}: sozinha, já revela {achado.no_ar} contagem(ns) de {j.medida} de 1 a {j.k - 1}")
        falta = (f"Reveladas: intervalos {rodada['intervalos']}, programacao_linear {'não rodou' if linear is None else linear.total}, "
                 f"com {achado.inconclusivas} inconclusiva(s)")
        if not any(m.any() for lado in (achado.contagens, achado.mudancas) for m in lado.values()):
            raise educacao.ErroDeDeducao(f"{rotulo}: há contagem ou diferença revelada que não foi localizada. {falta}")
        if len(rodadas) > max_rodadas or not _reforcar(j, achado, forcadas):
            raise educacao.ErroDeDeducao(f"{rotulo}: o teste de dedução não chegou a zero em {len(rodadas) - 1} rodada(s) de reforço. {falta}")
    # A margem com parcela oculta no ar não é conhecida aqui, mas pode ser de quem a tem por outra fonte: a nova não sai.
    sem_par = {no: j.levar(no, ~j.exata[no]) & ~vista.nunca[no] for no in vista.margens}
    fechadas = {no: vista.oculta[no] & ~vista.nunca[no] for no in vista.margens}
    motores = {"intervalos": {"rodou": True}, "programacao_linear": {"rodou": linear is not None}}
    zero = {"reveladas_no_ar": 0, "reveladas_na_candidata": 0, "diferencas": 0}
    return ({"passou": linear is not None,
             "motores": {"intervalos": {"rodou": True, "reveladas": 0},
                         "programacao_linear": {"rodou": False} if linear is None else {"rodou": True, "reveladas": 0, "inconclusivas": 0}},
             "rodadas": rodadas, "margens_que_nao_podem_ser_publicadas": sum(int((fechadas[no] | sem_par[no]).sum()) for no in vista.margens)},
            {"passou": linear is not None, "rodadas_de_reforco": len(rodadas) - 1,
             "motores": {"intervalos": motores["intervalos"] | zero,
                         "programacao_linear": motores["programacao_linear"] | (zero | {"inconclusivas": 0} if linear is not None else {})},
             "margens_sem_par_na_versao_no_ar": sum(int(m.sum()) for m in sem_par.values())})


def relacao_publicavel(relacao: dict, vista: Vista) -> dict:
    """A soma das etapas contra o total, no Brasil, só com o que as margens que a candidata pode mostrar já dizem."""
    total = bool(vista.visivel[()].all())
    etapas = bool((vista.visivel["etapa",] | vista.nunca["etapa",]).all())
    return relacao | {"qt_mat_bas": relacao["qt_mat_bas"] if total else None, "soma_etapas": relacao["soma_etapas"] if etapas else None,
                      "diferenca": relacao["diferenca"] if total and etapas else None}


def registro(situacao: str, motivo: str, conjunto: dict | None = None) -> dict:
    """O que o resumo do ano diz da comparação com a versão no ar. Sem conjunto, não há diferença: ou os arquivos são os
    mesmos, ou não há versão anterior do ano."""
    return {"situacao": situacao, "motivo": motivo, "conjunto": conjunto}
