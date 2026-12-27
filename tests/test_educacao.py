"""Tabelas da educação (pipeline/educacao.py): agregação, supressão, dedução com os dois motores e partições.

As escolas são inventadas, no formato dos arquivos reais (os .zip de test_inep). Nenhum teste usa rede.
"""
import copy
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pd = pytest.importorskip("pandas")
pytest.importorskip("scipy")

import pyarrow.parquet as pq  # noqa: E402
from test_inep import COLUNAS, NOME_DA_ESCOLA, censo_v2_zip, censo_zip, escola, ideb_zip  # noqa: E402

from pipeline import deducao_lp, educacao, inep, site_educacao  # noqa: E402
from pipeline.contrato import ErroDeContrato  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
REGRAS, INEP = educacao.carregar_regras(), inep.carregar_regras()
CENSO = INEP["bases"]["inep_censo_escolar"]
A, B, C, D = "1100015", "1100023", "1100031", "1100049"      # Rondônia
E, F = "1200013", "1200054"                                  # Acre
SEM_ESCOLA = "5101837"
PAULISTAS = [f"35{n:05d}" for n in range(100, 220, 10)]
MUNICIPIOS = {A: "RO", B: "RO", C: "RO", D: "RO", E: "AC", F: "AC", SEM_ESCOLA: "MT", **{c: "SP" for c in PAULISTAS}}
FED, EST, MUN, PRIV = "1", "2", "3", "4"
ETAPAS = list(REGRAS["censo"]["etapas"])
MOTORES = ("intervalos", "programacao_linear")


def esc(municipio, rede, inf=0, ai=0, af=0, med=0, eja=0, fora=0, doc=None, tur=None):
    """Uma escola: as cinco etapas, as matrículas fora delas (`fora`), docentes e turmas."""
    bas = inf + ai + af + med + eja + fora
    return {"municipio": municipio, "dependencia": rede, "QT_MAT_INF": inf, "QT_MAT_FUND_AI": ai, "QT_MAT_FUND_AF": af,
            "QT_MAT_MED": med, "QT_MAT_EJA": eja, "QT_MAT_BAS": bas, "QT_MAT_PROF": fora, "QT_MAT_ESP": 0,
            "QT_DOC_BAS": (bas // 15 + 6 if bas else 0) if doc is None else doc,
            "QT_TUR_BAS": (bas // 25 + 1 if bas else 0) if tur is None else tur}


# Toda soma acima do município é grande. Pequenas: EJA estadual em A (3), matrícula só de curso técnico na federal
# de A (3), a rede privada de B inteira (2 matrículas, 1 docente) e os docentes da privada de E (4).
ESCOLAS = [
    esc(A, MUN, inf=120, ai=200), esc(A, MUN, ai=100, af=200, eja=40), esc(A, EST, af=150, med=400, eja=3),
    esc(A, FED, med=200, eja=12, fora=3), esc(A, PRIV, inf=30, ai=25, fora=12),
    esc(B, MUN, inf=80, ai=200, af=90, eja=22), esc(B, EST, af=60, med=180, eja=35), esc(B, PRIV, inf=2, doc=1, tur=1),
    esc(B, FED, med=90, eja=9, fora=40),
    esc(C, MUN, inf=60, ai=150, af=70, eja=18), esc(C, EST, af=45, med=120, eja=14), esc(C, PRIV, inf=41, ai=33, fora=25),
    esc(D, MUN, inf=55, ai=130, af=66), esc(D, EST, med=95, eja=16), {**esc(D, PRIV), "parada": True},
    esc(E, MUN, inf=300, ai=500, af=200, eja=60), esc(E, EST, ai=90, af=400, med=700, eja=80),
    esc(E, PRIV, inf=70, ai=60, med=20, doc=4, tur=5), esc(E, FED, med=250, fora=300),
    esc(F, MUN, inf=90, ai=210, af=50, eja=21), esc(F, EST, af=130, med=240, eja=33), esc(F, PRIV, inf=25, ai=44, fora=18),
]
# Com estas redes grandes, o que ESCOLAS oculta fica dentro do critério de publicação.
GRANDES = [e for i, m in enumerate(PAULISTAS, 1) for e in (
    esc(m, MUN, inf=900 * i, ai=2100 * i, af=800 * i, eja=110 * i), esc(m, EST, ai=600 * i, af=1900 * i, med=2500 * i, eja=190 * i),
    esc(m, PRIV, inf=300 * i, ai=700 * i, af=500 * i, med=400 * i, fora=90 * i))]


def linhas_do_censo(ano, escolas):
    saida = []
    for n, e in enumerate(escolas):
        valores = {c: str(v) for c, v in e.items() if c.startswith("QT_")}
        if e.get("parada"):      # desde 2022, a escola paralisada vem com as contagens vazias
            valores = {c: "" for c in valores}
        saida.append(escola(ano, f"9100{n:04d}", e["municipio"], e["dependencia"], **valores))
    return saida


def fora_dos_csvs(linhas):
    """Os pares (papel, código) que o INEP deixa fora dos CSVs do v2: a escola sem matrícula não está em Matrícula e, se
    também não tem docente nem turma, só está no cadastro."""
    fora = set()
    for linha in linhas:
        e = dict(zip(COLUNAS, linha))
        vazia = lambda coluna: e[coluna] in ("", "0")
        if vazia("QT_MAT_BAS"):
            fora.add(("matricula", e["CO_ENTIDADE"]))
            if vazia("QT_DOC_BAS") and vazia("QT_TUR_BAS"):
                fora |= {("docente", e["CO_ENTIDADE"]), ("turma", e["CO_ENTIDADE"])}
    return fora


def gravar_censo(caminho, ano, escolas):
    """O .zip do ano no esquema dele."""
    linhas = linhas_do_censo(ano, escolas)
    return censo_v2_zip(caminho, ano, linhas, fora_dos_csvs(linhas)) if ano in CENSO["v2"]["anos"] else censo_zip(caminho, ano, linhas)


def ler(tmp_path, escolas, ano=2024, regras=REGRAS):
    arquivo = censo_zip(tmp_path / f"microdados_censo_escolar_{ano}.zip", ano, linhas_do_censo(ano, escolas))
    return educacao.ler_censo(arquivo, ano, CENSO, MUNICIPIOS, regras)


def tabelas(escolas, tmp_path, regras=REGRAS):
    """({(município, rede): linha}, {(município, rede, etapa): matrículas}, situação do ano). Sem o critério de
    publicação: num conjunto deste tamanho, poucas células já passam do limite."""
    ano = educacao.construir_ano(ler(tmp_path, escolas, regras=regras), regras, aplicar_criterio=False)
    redes = {(l["codigo"], l["rede"]): l for l in ano.tabelas["censo_mun_rede"].to_pylist()}
    etapas = {(l["codigo"], l["rede"], l["etapa"]): l["matriculas"] for l in ano.tabelas["censo_mun_rede_etapa"].to_pylist()}
    return redes, etapas, ano.situacao


def zero_nos_dois(situacao):
    for medida in ("matriculas", "docentes"):
        r = situacao["deducao"][medida]
        assert r["passou"] and [r["motores"][m]["reveladas"] for m in MOTORES] == [0, 0], (medida, r)
        assert r["motores"]["programacao_linear"]["inconclusivas"] == 0


# --- Regras ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("estragar, mensagem", [
    (lambda r: r["supressao"].update(k=1), "k"),
    (lambda r: r["supressao"].update(motivo_por_celula=True), "motivo_por_celula"),
    (lambda r: r["supressao"].update(motores=["intervalos"]), "motores"),
    (lambda r: r["supressao"]["criterio_publicacao"].pop("valor_oculto_pct_max"), "criterio_publicacao"),
    (lambda r: r["censo"]["etapas"].update(especial="QT_MAT_ESP"), "etapas"),
    (lambda r: r["censo"]["redes"].pop("4"), "redes"),
    (lambda r: r["tabelas"]["censo_mun_rede"]["metricas"]["turmas"]["supressao"].pop("motivo"), "turmas.*motivo"),
    (lambda r: r["tabelas"]["censo_mun_rede"]["metricas"]["docentes"].update(supressao={"aplica": False, "motivo": "x"}), "docentes"),
    (lambda r: r["ideb"]["redes"].pop("Federal"), "ideb.redes"),
    (lambda r: r.pop("publicacao"), "publicacao só aceita site"),
    (lambda r: r["publicacao"].update(site="false"), "publicacao só aceita site"),
    (lambda r: r["superficie"].update(pasta="../fora"), "superficie só aceita pasta"),
])
def test_regras_que_enfraquecem_a_privacidade_ou_se_contradizem_param(estragar, mensagem):
    regras = copy.deepcopy(REGRAS)
    estragar(regras)
    with pytest.raises(educacao.ErroDeRegras, match=mensagem):
        educacao.validar(regras, INEP)


# --- Agregação do Censo ---------------------------------------------------------------------------------------


def test_escolas_somadas_por_municipio_e_rede_com_a_diferenca_para_o_total(tmp_path):
    dados = ler(tmp_path, ESCOLAS)
    linha = dados.redes.set_index(["codigo", "rede"]).loc[(A, "municipal")]
    assert (linha["uf"], linha["escolas"], linha["matriculas"]) == ("RO", 2, 660)
    assert [linha[e] for e in ETAPAS] == [120, 300, 200, 0, 40] and linha[educacao.FORA] == 0
    parada = dados.redes.set_index(["codigo", "rede"]).loc[(D, "privada")]
    assert (parada["escolas"], parada["matriculas"], parada["docentes"], parada["turmas"]) == (0, 0, 0, 0)
    fora = sum(e["QT_MAT_BAS"] - sum(e[c] for c in REGRAS["censo"]["etapas"].values()) for e in ESCOLAS)
    total = sum(e["QT_MAT_BAS"] for e in ESCOLAS)
    assert dados.relacao == {"qt_mat_bas": total, "soma_etapas": total - fora, "diferenca": fora,
                             "escolas_com_diferenca": 6, "pares_municipio_rede_com_diferenca": 6, "escolas_com_soma_maior": 0}
    assert SEM_ESCOLA not in set(dados.redes["codigo"])


def test_soma_das_etapas_maior_que_o_total_e_recusada_por_escola(tmp_path):
    # Outra escola da mesma rede compensaria a diferença: a conferência é por escola, antes de somar.
    errada = {**esc(A, MUN, ai=50), "QT_MAT_BAS": 47}
    with pytest.raises(ErroDeContrato, match=r"2024.*soma das etapas passa de QT_MAT_BAS em 1 escola\(s\).*linha 3"):
        ler(tmp_path, [esc(A, MUN, ai=30, fora=20), errada])


def test_arquivo_fora_do_contrato_da_coleta_e_recusado(tmp_path):
    with pytest.raises(ErroDeContrato, match="CO_MUNICIPIO fora da DTB"):
        ler(tmp_path, [esc("9999999", MUN, ai=50)])


def test_diferenca_nacional_de_1_a_4_nao_vai_para_o_resumo(tmp_path):
    dados = ler(tmp_path, [esc(A, MUN, ai=50, af=40), esc(A, FED, med=90, fora=3), esc(B, MUN, ai=70, af=30)])
    assert dados.relacao["diferenca"] is None and dados.relacao["soma_etapas"] is None
    assert dados.relacao["qt_mat_bas"] == 283


# --- Agregação do Censo no esquema v2 (2025) ------------------------------------------------------------------

# Uma escola de cada caso que só os quatro CSVs separam. A ordem dá o código: 91000000, 91000001...
CASOS_V2 = [
    esc(A, MUN, ai=100, doc=8, tur=4),
    {**esc(A, PRIV), "parada": True},                      # paralisada: só no cadastro, e é a única da rede no município
    esc(B, FED, doc=7, tur=2),                             # com docentes e turmas, e sem matrícula
    esc(B, FED, med=90, fora=10, doc=9, tur=3),
    esc(C, EST, med=60, doc="", tur=2),                    # sem linha em Docente
    esc(C, EST, med=70, doc="", tur=3),                    # com a linha, e a contagem vazia
    esc(C, EST, med=50, doc=0, tur=1),
]


def ler_v2(pasta, linhas, fora, regra=CENSO):
    return educacao.ler_censo(censo_v2_zip(pasta / "microdados_censo_escolar_2025_.zip", 2025, linhas, fora), 2025, regra, MUNICIPIOS, REGRAS)


def test_escolas_do_v2_juntadas_pelo_cadastro(tmp_path):
    linhas = linhas_do_censo(2025, CASOS_V2)
    fora = fora_dos_csvs(linhas) | {("docente", "91000004")}
    assert fora == {("matricula", "91000001"), ("docente", "91000001"), ("turma", "91000001"), ("matricula", "91000002"), ("docente", "91000004")}
    dados = ler_v2(tmp_path, linhas, fora)
    redes = dados.redes.set_index(["codigo", "rede"])
    colunas = ["uf", "escolas", "matriculas", "docentes", "turmas", educacao.FORA]
    assert redes[colunas].to_dict("index") == {
        (A, "municipal"): dict(zip(colunas, ("RO", 1, 100, 8, 4, 0))),
        (A, "privada"): dict(zip(colunas, ("RO", 0, 0, 0, 0, 0))),             # a rede continua no município
        (B, "federal"): dict(zip(colunas, ("RO", 1, 100, 16, 5, 10))),         # 7 + 9 docentes e 2 + 3 turmas, uma escola com matrícula
        (C, "estadual"): dict(zip(colunas, ("RO", 3, 180, 0, 6, 0)))}
    assert (redes[ETAPAS].loc[(A, "privada")] == 0).all() and redes.loc[(B, "federal"), "medio"] == 90
    assert dados.sem_docente == 3
    assert (dados.contrato["linhas"], dados.contrato["municipios"], dados.contrato["total_qt_mat_bas"]) == (7, 3, 380)
    assert dados.relacao["qt_mat_bas"] == 380 and dados.relacao["diferenca"] == 10


@pytest.mark.parametrize("escolas", [ESCOLAS + CASOS_V2, "aleatorias"], ids=["casos", "aleatorias"])
def test_os_mesmos_dados_nos_dois_esquemas_dao_o_mesmo_resultado(escolas, tmp_path):
    """O mesmo ano, 2025, lido de um CSV só e dos quatro. A escola fora de um CSV do v2 está no v1 com a contagem vazia."""
    escolas = aleatorias(7) + CASOS_V2 if escolas == "aleatorias" else escolas
    linhas = linhas_do_censo(2025, escolas)
    como_v1 = copy.deepcopy(CENSO)
    como_v1["v2"]["anos"] = []
    v1 = educacao.ler_censo(censo_zip(tmp_path / "v1.zip", 2025, linhas), 2025, como_v1, MUNICIPIOS, REGRAS)
    v2 = ler_v2(tmp_path, linhas, fora_dos_csvs(linhas))
    pd.testing.assert_frame_equal(v1.redes, v2.redes)
    assert (v1.relacao, v1.sem_docente) == (v2.relacao, v2.sem_docente) and v1.sem_docente >= 3
    comuns = ("md5", "linhas", "municipios", "municipios_da_dtb_sem_linha", "total_qt_mat_bas")
    assert {c: v1.contrato[c] for c in comuns} == {c: v2.contrato[c] for c in comuns}
    a, b = (educacao.construir_ano(d, REGRAS, aplicar_criterio=False) for d in (v1, v2))
    assert a.situacao == b.situacao and a.tabelas.keys() == b.tabelas.keys() == {"censo_mun_rede", "censo_mun_rede_etapa"}
    assert all(a.tabelas[t].equals(b.tabelas[t]) for t in a.tabelas)
    zero_nos_dois(b.situacao)


def test_soma_das_etapas_maior_que_o_total_no_v2_diz_a_linha_de_matricula(tmp_path):
    # No cadastro a escola está na linha 3. Em Matrícula, que vem na ordem contrária e sem a paralisada, está na 4.
    escolas = [CASOS_V2[0], {**esc(A, MUN, ai=50), "QT_MAT_BAS": 47}, CASOS_V2[1], CASOS_V2[3], CASOS_V2[4]]
    linhas = linhas_do_censo(2025, escolas)
    with pytest.raises(ErroDeContrato, match=r"_2025_.zip: em tabela_matricula_2025_v2.csv, a soma das etapas passa de QT_MAT_BAS em "
                                             r"1 escola\(s\) \(por exemplo, linha 4\)"):
        ler_v2(tmp_path, linhas, fora_dos_csvs(linhas))


def test_v2_fora_do_contrato_nao_chega_a_soma(tmp_path):
    linhas = linhas_do_censo(2025, CASOS_V2)
    arquivo = censo_v2_zip(tmp_path / "x_.zip", 2025, linhas, mudar=lambda t: t["docente"][0].update(CO_ENTIDADE="99999999"))
    with pytest.raises(ErroDeContrato, match="tabela_docente_2025_v2.csv não passa no contrato. CO_ENTIDADE que não está em"):
        educacao.ler_censo(arquivo, 2025, CENSO, MUNICIPIOS, REGRAS)
    # A junção também confere: escola sem cadastro nunca some em silêncio.
    with pytest.raises(ErroDeContrato, match="tabela_docente_2025_v2.csv tem escola que não está no cadastro"):
        educacao._escolas(arquivo, 2025, CENSO, CENSO["contagens"], "QT_MAT_BAS")


# --- Supressão ------------------------------------------------------------------------------------------------


def test_pequenas_somem_com_complementares_e_o_que_nao_e_pessoa_fica(tmp_path):
    redes, etapas, situacao = tabelas(ESCOLAS, tmp_path)
    # Primárias.
    assert etapas[A, "estadual", "eja"] is None and etapas[B, "privada", "infantil"] is None
    assert redes[B, "privada"]["matriculas"] is None and redes[B, "privada"]["docentes"] is None
    assert redes[E, "privada"]["docentes"] is None
    # Complementares: com a rede visível, outra etapa dela some junto; no município, outra rede.
    assert redes[A, "estadual"]["matriculas"] == 553
    assert sum(etapas[A, "estadual", e] is None for e in ETAPAS) >= 2
    for medida in ("matriculas", "docentes"):
        assert sum(redes[B, r][medida] is None for r in ("federal", "estadual", "municipal", "privada")) >= 2
    assert sum(redes[E, r]["docentes"] is None for r in ("federal", "estadual", "municipal", "privada")) >= 2
    # A rede oculta esconde as etapas positivas dela.
    for (m, r), linha in redes.items():
        if linha["matriculas"] is None:
            assert all(etapas[m, r, e] in (None, 0) for e in ETAPAS)
    zero_nos_dois(situacao)
    # Nada de 1 a 4 fica visível, escolas e turmas nunca somem, e todo zero continua zero.
    verdade = ler(tmp_path, ESCOLAS).redes.set_index(["codigo", "rede"])
    for (m, r), linha in redes.items():
        v = verdade.loc[(m, r)]
        assert (linha["escolas"], linha["turmas"]) == (v["escolas"], v["turmas"])
        pares = [(linha["matriculas"], v["matriculas"]), (linha["docentes"], v["docentes"])]
        for publicado, real in pares + [(etapas[m, r, e], v[e]) for e in ETAPAS]:
            assert publicado == real or (publicado is None and real > 0)
            assert publicado is None or not 1 <= publicado <= 4
    assert redes[D, "privada"] | {"ano": 0} == {"ano": 0, "codigo": D, "uf": "RO", "rede": "privada", "escolas": 0,
                                                "matriculas": 0, "docentes": 0, "turmas": 0}
    assert [etapas[D, "privada", e] for e in ETAPAS] == [0] * 5


def test_diferenca_pequena_para_o_total_nao_sai_por_subtracao(tmp_path):
    # Na federal de A, 3 matrículas são só de curso técnico. Com o total e as cinco etapas visíveis, 215 - 212 = 3.
    redes, etapas, situacao = tabelas(ESCOLAS, tmp_path)
    total, partes = redes[A, "federal"]["matriculas"], [etapas[A, "federal", e] for e in ETAPAS]
    assert total is None or None in partes
    zero_nos_dois(situacao)
    # A diferença grande não pede nada: a privada de C tem 25 fora das etapas, e tudo dela pode aparecer.
    assert redes[C, "privada"]["matriculas"] == 99


def test_rede_so_com_matricula_fora_das_etapas(tmp_path):
    escolas = ESCOLAS + [esc(C, FED, fora=70), esc(F, FED, fora=4, doc=9)]
    redes, etapas, situacao = tabelas(escolas, tmp_path)
    assert [etapas[C, "federal", e] for e in ETAPAS] == [0] * 5 == [etapas[F, "federal", e] for e in ETAPAS]
    assert redes[F, "federal"]["matriculas"] is None
    zero_nos_dois(situacao)


def test_diferenca_que_so_as_margens_revelam_precisa_do_reforco(tmp_path):
    # Só uma rede do estado tem matrícula fora das etapas, 3. O total do estado menos o estado por etapa dá 3, sem
    # passar por nenhuma célula do município: a complementar não vê, e o ataque por intervalos vê.
    escolas = [{**e} for e in ESCOLAS if e["municipio"] in (A, B, C, D)]
    escolas = [esc(e["municipio"], e["dependencia"], inf=e["QT_MAT_INF"], ai=e["QT_MAT_FUND_AI"], af=e["QT_MAT_FUND_AF"],
                   med=e["QT_MAT_MED"], eja=e["QT_MAT_EJA"], fora=3 if (e["municipio"], e["dependencia"]) == (A, FED) else 0)
               for e in escolas]
    _, _, situacao = tabelas(escolas, tmp_path)
    rodadas = situacao["deducao"]["matriculas"]["rodadas"]
    assert rodadas[0]["intervalos"] > 0 and len(rodadas) > 1
    zero_nos_dois(situacao)


def test_diferenca_pequena_nao_sai_pelas_diferencas_visiveis_das_outras_redes(tmp_path):
    # O estado tem 41 matrículas fora das etapas: 1 na federal de A e 40 na de B, com tudo de B visível. Esconder só
    # células de A não resolve: 41 - 40 = 1. A diferença de B também precisa deixar de ser exata.
    escolas = [esc(A, FED, med=214, fora=1), esc(B, FED, med=3900, eja=5900, fora=40), esc(E, FED, med=300, eja=310),
               esc(F, FED, med=320, eja=330)]
    for m, vezes in ((A, 1), (B, 10), (C, 11), (D, 12), (E, 2), (F, 3)):
        escolas += [esc(m, MUN, inf=250 * vezes, ai=730 * vezes, af=310 * vezes, eja=34 * vezes),
                    esc(m, EST, af=300 * vezes, med=360 * vezes, eja=48 * vezes),
                    esc(m, PRIV, inf=99 * vezes, ai=200 * vezes, af=95 * vezes, med=44 * vezes)]
    redes, etapas, situacao = tabelas(escolas, tmp_path)
    assert situacao["deducao"]["matriculas"]["rodadas"][0]["intervalos"] > 0
    assert redes[B, "federal"]["matriculas"] is None or None in [etapas[B, "federal", e] for e in ETAPAS]
    zero_nos_dois(situacao)


def test_numero_de_escolas_visivel_nao_fecha_a_soma_dos_docentes(tmp_path):
    # Duas ocultas que somam 5 passam na complementar. Mas são 1 e 4 escolas, cada uma com um docente ao menos: 1 e 4.
    escolas = [esc(A, MUN, ai=900), esc(A, FED, med=60, doc=1), *[esc(A, PRIV, inf=20, doc=1) for _ in range(4)],
               esc(B, MUN, ai=800), esc(B, FED, med=70, doc=3), esc(B, PRIV, inf=60, doc=3), esc(C, MUN, ai=700),
               esc(C, EST, med=500)]
    redes, _, situacao = tabelas(escolas, tmp_path)
    assert redes[A, "privada"]["escolas"] == 4 and redes[A, "privada"]["docentes"] is None
    assert situacao["deducao"]["docentes"]["rodadas"][0]["intervalos"] > 0
    assert redes[A, "municipal"]["docentes"] is None
    zero_nos_dois(situacao)


def ponte():
    """Docentes em que só a programação linear acha uma contagem, a da rede municipal de B.

    Ocultas, todas com 3: federal e estadual em A e B, municipal em B, C e D, privada em C e D. Cada soma tem ao
    menos duas ocultas e 6 docentes. A + B somam 15 ocultas; federal + estadual, 12, todas em A e B: sobra 3 em B."""
    pequenas = {(A, FED), (A, EST), (B, FED), (B, EST), (B, MUN), (C, MUN), (D, MUN), (C, PRIV), (D, PRIV)}
    grandes = {(A, MUN): 41, (A, PRIV): 52, (B, PRIV): 43, (C, EST): 64, (D, EST): 75, (C, FED): 36, (D, FED): 37}
    return [esc(m, r, ai=400, af=300, doc=3) for m, r in sorted(pequenas)] + \
        [esc(m, r, ai=500, af=600, doc=d) for (m, r), d in grandes.items()]


def test_contagem_que_so_a_programacao_linear_acha_tambem_e_protegida(tmp_path):
    redes, _, situacao = tabelas(ponte(), tmp_path)
    rodadas = situacao["deducao"]["docentes"]["rodadas"]
    assert rodadas[0] == {"ocultas": 9, "intervalos": 0, "programacao_linear": 1}
    assert len(rodadas) > 1 and rodadas[-1]["ocultas"] > 9
    assert redes[B, "municipal"]["docentes"] is None
    zero_nos_dois(situacao)


def test_reforco_esgotado_nao_vira_tabela(tmp_path):
    regras = copy.deepcopy(REGRAS)
    regras["supressao"]["reforco_max_rodadas"] = 0
    with pytest.raises(educacao.ErroDeDeducao, match="2024, docentes: .*programacao_linear.*1"):
        tabelas(ponte(), tmp_path, regras)


def aleatorias(semente):
    """Escolas sorteadas, com muitas células pequenas, redes ausentes e matrículas fora das etapas."""
    rng = np.random.default_rng(semente)
    escolas = []
    for m in (A, B, C, D, E, F):
        for r in (FED, EST, MUN, PRIV):
            if rng.random() < 0.2:
                continue
            for _ in range(rng.integers(1, 3)):
                v = rng.choice([0, 0, 1, 2, 3, 4, 6, 9, 30, 80, 200], size=6)
                v[5] = 0 if rng.random() < 0.6 else v[5]
                escolas.append(esc(m, r, *map(int, v), doc=int(rng.choice([1, 2, 3, 5, 8, 20, 40])) if v.sum() else 0,
                                   tur=int(min(v.sum(), rng.integers(1, 5)))))
    return escolas


# 2: a diferença de uma rede sai pelas das outras. 108 e 149: só as margens mais altas ainda revelam.
@pytest.mark.parametrize("semente", [2, 108, 149])
def test_programa_inteiro_independente_nao_fixa_nenhuma_contagem_pequena(semente, tmp_path):
    """Outro ataque, sem o código do pipeline: as células da rede e etapa são inteiros, e cada soma visível é uma
    igualdade. Toda contagem oculta de 1 a 4 precisa ter pelo menos dois valores possíveis."""
    from scipy.optimize import Bounds, LinearConstraint, milp
    dados = ler(tmp_path, aleatorias(semente))
    ano = educacao.construir_ano(dados, REGRAS, aplicar_criterio=False)
    zero_nos_dois(ano.situacao)
    conferidas = 0
    for medida, vista in ano.vistas.items():
        cubo, folha = vista.cubo, vista.cubo.folha
        n = cubo.valor[folha].size
        # (folhas da soma, mínimo, máximo): exata onde a célula aparece; onde não, só o piso de escolas e turmas.
        somas = [((cubo.grupo[no] == c).astype(float), *((v, v) if visivel[c] else (vista.piso.get(no, np.ones_like(cubo.valor[no]))[c], np.inf)))
                 for no, visivel in vista.visivel.items() for c, v in enumerate(cubo.valor[no])]
        a, minimo, maximo = (np.array(x, float) for x in zip(*somas))
        verdade = a @ cubo.valor[folha]
        assert ((verdade >= minimo) & (verdade <= maximo)).all()
        for no, visivel in vista.visivel.items():
            for c in np.flatnonzero(~visivel & (cubo.valor[no] < 5)):
                alvo, extremos = (cubo.grupo[no] == c).astype(float), []
                for sinal in (1, -1):
                    r = milp(sinal * alvo, constraints=LinearConstraint(a, minimo, maximo), integrality=np.ones(n), bounds=Bounds(1, 10_000))
                    extremos.append(round(sinal * r.fun))
                assert extremos[0] < extremos[1], (medida, no, c, extremos)
                conferidas += 1
    assert conferidas > 10


def test_reforco_nao_abre_mao_de_margem_sem_precisar(tmp_path):
    # Sem margem nenhuma tudo passaria. Em 2, basta tirar a exatidão da diferença de outra rede; em 149, só parte sai.
    fora = {}
    for semente in (2, 149):
        ano = educacao.construir_ano(ler(tmp_path, aleatorias(semente)), REGRAS, aplicar_criterio=False)
        vista = ano.vistas["matriculas"]
        fora[semente] = (ano.situacao["deducao"]["matriculas"]["margens_que_nao_podem_ser_publicadas"],
                         sum(int((~vista.nunca[no]).sum()) for no in vista.margens))
    assert fora[2][0] == 0 and 0 < fora[149][0] < fora[149][1] / 2


# --- Critério e motores ---------------------------------------------------------------------------------------


def test_tabela_que_passa_do_criterio_nao_e_publicada_e_leva_a_filha(tmp_path):
    regras = copy.deepcopy(REGRAS)
    dados = ler(tmp_path, ESCOLAS)
    resumo = educacao.construir_ano(dados, regras).situacao["tabelas"]
    # Um limite entre os percentuais das duas tabelas reprova só a das etapas.
    pct = {t: max(m["pct_celulas_ocultas"] for m in r["metricas"].values()) for t, r in resumo.items()}
    assert pct["censo_mun_rede"] != pct["censo_mun_rede_etapa"]
    regras["supressao"]["criterio_publicacao"] = {"valor_oculto_pct_max": 100, "celulas_ocultas_pct_max": 0}
    ano = educacao.construir_ano(dados, regras)
    assert ano.tabelas == {} and "das células" in ano.situacao["nao_publicados"]["censo_mun_rede"]
    assert set(ano.situacao["nao_publicados"]) == {"censo_mun_rede", "censo_mun_rede_etapa"}
    # A mãe passa e a filha não: a mãe continua.
    regras["supressao"]["criterio_publicacao"] = {"valor_oculto_pct_max": 100, "celulas_ocultas_pct_max": pct["censo_mun_rede"]}
    if pct["censo_mun_rede_etapa"] > pct["censo_mun_rede"]:
        assert set(educacao.construir_ano(dados, regras).tabelas) == {"censo_mun_rede"}


def test_sem_a_programacao_linear_o_resultado_nao_e_publicavel(tmp_path, monkeypatch):
    dados = ler(tmp_path, ESCOLAS)
    monkeypatch.setitem(sys.modules, "scipy", None)
    monkeypatch.setitem(sys.modules, "scipy.optimize", None)
    with pytest.raises(educacao.ErroDeDeducao, match="programação linear não pôde rodar"):
        educacao.construir_ano(dados, REGRAS, exigir_lp=True)
    situacao = educacao.construir_ano(dados, REGRAS, exigir_lp=False).situacao
    assert not situacao["publicavel"]
    assert situacao["deducao"]["matriculas"]["motores"]["programacao_linear"] == {"rodou": False}


def test_celula_que_o_motor_nao_decide_conta_como_revelada(tmp_path, monkeypatch):
    original, regras = deducao_lp.atacar, copy.deepcopy(REGRAS)
    regras["supressao"]["reforco_max_rodadas"] = 0

    def sem_decidir(*args):
        r = original(*args)
        r["detalhe"]["inconclusivas"] += sum(r["reveladas"][0].values())
        return r | {"reveladas": [{}]}
    monkeypatch.setattr(deducao_lp, "atacar", sem_decidir)
    with pytest.raises(educacao.ErroDeDeducao, match=r"docentes: .*programacao_linear 0, com 1 inconclusiva"):
        tabelas(ponte(), tmp_path, regras)


def test_revelada_que_nao_foi_localizada_nao_vira_zero(tmp_path, monkeypatch):
    regras = copy.deepcopy(REGRAS)
    regras["supressao"]["reforco_max_rodadas"] = 0
    monkeypatch.setattr(educacao, "_candidatas", lambda *_: [])
    with pytest.raises(educacao.ErroDeDeducao, match="docentes: .*programacao_linear 1, com 0 inconclusiva"):
        tabelas(ponte(), tmp_path, regras)


def test_inconclusiva_so_pelo_limite_do_motor_e_decidida_em_partes(tmp_path, monkeypatch):
    # O motor desiste do que passa de um número de células por chamada. Dividir as células decide todas.
    dados, original, chamadas = ler(tmp_path, ESCOLAS), deducao_lp.atacar, []

    def com_limite(versoes, arestas, iguais, escondidas, k, pares):
        r = original(versoes, arestas, iguais, escondidas, k, pares)
        chamadas.append(sum(int(m.sum()) for m in escondidas[0].values()))
        r["detalhe"]["inconclusivas"] += max(0, chamadas[-1] - 40)
        return r
    monkeypatch.setattr(deducao_lp, "atacar", com_limite)
    zero_nos_dois(educacao.construir_ano(dados, REGRAS, aplicar_criterio=False).situacao)
    assert max(chamadas) > 40 and min(chamadas) <= 40


# --- Ideb -----------------------------------------------------------------------------------------------------

DADOS_IDEB = [["RO", int(A), "Município A", "Estadual", 4.1, "-", "ND", "ND*", 5.2, 4.7],
              ["RO", int(A), "Município A", "Pública", 4.0, 4.4, 4.6, 5.1, 6, 4.6],
              ["AC", int(E), "Município E", "Municipal", 4.0, "ND***", 0, 5.3, "-", 5.0]]


def test_marcas_do_ideb_viram_nulo_e_sao_contadas(tmp_path):
    arquivo = ideb_zip(tmp_path / "x.zip", "anos_finais", dados=DADOS_IDEB)
    linhas, marcas = educacao.ler_ideb(arquivo, "anos_finais", INEP["bases"]["inep_ideb"], MUNICIPIOS, REGRAS)
    valores = {(l[0], l[3], l[4]): l[5] for l in linhas}
    assert {valores[A, "estadual", a] for a in (2019, 2021, 2023)} == {None} and valores[A, "estadual", 2025] == 5.2
    assert valores[A, "publica", 2025] == 6.0 and valores[E, "municipal", 2025] is None
    # O zero da planilha é valor, não ausência; a marca nunca vira zero.
    assert valores[E, "municipal", 2021] == 0.0 and valores[E, "municipal", 2019] is None
    assert all(l[1] == MUNICIPIOS[l[0]] and l[2] == "anos_finais" for l in linhas) and len(linhas) == 12
    assert marcas == {"2019": {"com_valor": 1, "-": 1, "ND***": 1}, "2021": {"com_valor": 2, "ND": 1},
                      "2023": {"com_valor": 2, "ND*": 1}, "2025": {"com_valor": 2, "-": 1}}


# --- Linha de comando e partições -----------------------------------------------------------------------------


def montar_cache(pasta):
    """O cache como a coleta o deixa: os 10 arquivos, com 2025 no esquema v2, e o índice com tamanho, Last-Modified e SHA-256."""
    indice = {}
    for item in inep.esperados(INEP):
        destino = pasta / item["nome"]
        if item["base"] == "inep_censo_escolar":
            # Cada ano com um número diferente numa célula grande, para as partições não saírem iguais.
            gravar_censo(destino, item["ano"], ESCOLAS + GRANDES + [esc(E, MUN, ai=item["ano"] - 2000)])
        else:
            ideb_zip(destino, item["etapa"], dados=DADOS_IDEB)
        dados = destino.read_bytes()
        indice[item["nome"]] = {"caminho": item["caminho"], "bytes": len(dados), "sha256": hashlib.sha256(dados).hexdigest(),
                                "last_modified": "Wed, 08 Jul 2026 12:22:27 GMT"}
    (pasta / inep.INDICE).write_text(json.dumps(indice), encoding="utf-8")
    return pasta


@pytest.fixture(scope="module")
def cache(tmp_path_factory):
    return montar_cache(tmp_path_factory.mktemp("inep"))


@pytest.fixture(scope="module")
def ibge(tmp_path_factory):
    arquivo = tmp_path_factory.mktemp("ibge") / "ibge.json"
    arquivo.write_text(json.dumps({"municipios": [{"codigo": c, "uf": u} for c, u in MUNICIPIOS.items()]}), encoding="utf-8")
    return arquivo


@pytest.fixture(scope="module")
def saida(cache, ibge, tmp_path_factory):
    """O comando de ponta a ponta, num processo à parte, como no uso real."""
    pasta = tmp_path_factory.mktemp("saida") / "educacao"
    r = subprocess.run([sys.executable, "-m", "pipeline.educacao", "construir", "--cache", str(cache), "--municipios", str(ibge),
                        "--saida", str(pasta)], cwd=RAIZ, capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "EXIGIR_SIH": "1", "PYTHONIOENCODING": "utf-8"})
    assert r.returncode == 0, r.stdout + r.stderr
    return pasta


def arquivos(pasta):
    return {p.relative_to(pasta).as_posix(): p.read_bytes() for p in sorted(pasta.rglob("*")) if p.is_file()}


def test_particoes_sem_compressao_com_sha256_e_so_o_que_o_resumo_lista(saida):
    gravados = arquivos(saida)
    resumo = json.loads(gravados.pop("educacao.json"))
    esperados = {f"ano={a}/{t}.parquet" for a in range(2019, 2026) for t in ("censo_mun_rede", "censo_mun_rede_etapa")}
    assert set(gravados) == esperados | {"ideb.parquet"} == set(resumo["arquivos"])
    for nome, dados in gravados.items():
        item = resumo["arquivos"][nome]
        assert (item["bytes"], item["sha256"]) == (len(dados), hashlib.sha256(dados).hexdigest())
        meta = pq.read_metadata(saida / nome)
        assert item["linhas"] == meta.num_rows > 0
        assert {meta.row_group(g).column(c).compression for g in range(meta.num_row_groups) for c in range(meta.num_columns)} == {"UNCOMPRESSED"}
    assert resumo["publicavel"] is True and set(resumo["anos"]) == {str(a) for a in range(2019, 2026)}
    for situacao in resumo["anos"].values():
        zero_nos_dois(situacao)
        assert situacao["relacao_etapas_total"]["escolas_com_soma_maior"] == 0 and situacao["nao_publicados"] == {}


def test_colunas_das_tabelas_sem_motivo_e_sem_nada_de_escola(saida):
    colunas = {t: pq.read_schema(saida / a).names for t, a in (("censo_mun_rede", "ano=2024/censo_mun_rede.parquet"),
               ("censo_mun_rede_etapa", "ano=2024/censo_mun_rede_etapa.parquet"), ("ideb", "ideb.parquet"))}
    assert colunas == {"censo_mun_rede": ["ano", "codigo", "uf", "rede", "escolas", "matriculas", "docentes", "turmas"],
                       "censo_mun_rede_etapa": ["ano", "codigo", "uf", "rede", "etapa", "matriculas"],
                       "ideb": ["codigo", "uf", "etapa", "rede", "ano", "ideb"]}
    etapas = pq.read_table(saida / "ano=2024/censo_mun_rede_etapa.parquet").column("etapa").to_pylist()
    assert set(etapas) == set(ETAPAS)                      # a categoria de fora das etapas não sai
    for nome, dados in arquivos(saida).items():
        for proibido in (NOME_DA_ESCOLA.encode(), NOME_DA_ESCOLA.encode("latin-1"), b"9100000", b"contagem_pequena",
                         b"complementar", b"primaria", educacao.FORA.encode()):
            assert proibido not in dados, (nome, proibido)


def test_metadados_dizem_por_que_escolas_turmas_e_ideb_nao_tem_supressao(saida):
    resumo = json.loads((saida / "educacao.json").read_text(encoding="utf-8"))
    supressao = {(t, m): r["supressao"] for t, d in resumo["tabelas"].items() for m, r in d["metricas"].items()}
    assert {c for c, s in supressao.items() if not s["aplica"]} == {("censo_mun_rede", "escolas"), ("censo_mun_rede", "turmas"),
                                                                    ("ideb", "ideb")}
    assert all(s["motivo"].strip() for s in supressao.values() if not s["aplica"])
    fonte = resumo["fontes"]["microdados_censo_escolar_2024.zip"]
    assert fonte["url"].startswith("https://download.inep.gov.br/") and len(fonte["sha256"]) == 64
    assert resumo["ideb"]["marcas"]["ensino_medio"]["2019"] == {"com_valor": 1, "-": 1, "ND***": 1}
    ideb = pq.read_table(saida / "ideb.parquet").to_pylist()
    assert len(ideb) == 36 and sum(l["ideb"] is None for l in ideb) == 3 * 5


def test_o_site_abre_2025_e_recolhe_os_anos_do_v1(saida):
    dados = site_educacao.carregar(saida)
    assert dados.anos_censo == list(range(2019, 2026))
    aberto, recolhido = site_educacao.secao({"codigo": A, "nome": "Município A"}, dados).split("<details", 1)
    assert "<h3>Censo Escolar (2025)</h3>" in aberto and "Escolas, matrículas, docentes e turmas por rede" in aberto
    assert "(2019–2024)" in recolhido and [f"<h4>{a}</h4>" in recolhido for a in range(2019, 2026)] == [True] * 6 + [False]
    assert "/dados_abertos/microdados_censo_escolar_2025_.zip" in site_educacao.fonte(dados)


def test_mesma_entrada_da_os_mesmos_bytes_e_troca_a_versao_anterior(cache, ibge, saida, tmp_path, capsys):
    def sem_a_data(pasta):
        """A data da coleta de cada ano é a única coisa que muda de uma execução para outra."""
        gravados = arquivos(pasta)
        gravados["educacao.json"], datas = re.subn(rb'"coletado_em": "20[0-9T:-]+Z"', b"", gravados["educacao.json"])
        assert datas == 7
        return gravados

    outra = tmp_path / "educacao"
    comando = ["construir", "--cache", str(cache), "--municipios", str(ibge), "--saida", str(outra)]
    assert educacao.main(comando) == 0 and sem_a_data(outra) == sem_a_data(saida)
    (outra / "ano=2018").mkdir()
    (outra / "ano=2018" / "censo_mun_rede.parquet").write_bytes(b"sobra de outra versao")
    assert educacao.main(comando) == 0 and sem_a_data(outra) == sem_a_data(saida)
    assert [p.name for p in tmp_path.iterdir()] == ["educacao"]
    assert NOME_DA_ESCOLA not in capsys.readouterr().out


def test_comando_para_sem_gravar_nada(cache, ibge, tmp_path, capsys, monkeypatch):
    def rodar(pasta_cache, municipios=ibge, saida=tmp_path / "nova"):
        codigo = educacao.main(["construir", "--cache", str(pasta_cache), "--municipios", str(municipios), "--saida", str(saida)])
        return codigo, capsys.readouterr().out

    copia = tmp_path / "copia"
    copia.mkdir()
    for p in cache.iterdir():
        (copia / p.name).write_bytes(p.read_bytes())
    alvo = copia / "microdados_censo_escolar_2020.zip"
    censo_zip(alvo, 2020, linhas_do_censo(2020, ESCOLAS))
    codigo, texto = rodar(copia)
    assert codigo == 1 and "microdados_censo_escolar_2020.zip" in texto and "índice" in texto
    alvo.unlink()
    codigo, texto = rodar(copia)
    assert codigo == 1 and "microdados_censo_escolar_2020.zip" in texto and "pipeline.inep" in texto
    vazio = tmp_path / "vazio.json"
    vazio.write_text('{"municipios": []}', encoding="utf-8")
    codigo, texto = rodar(cache, vazio)
    assert codigo == 1 and "municípios" in texto
    # A versão anterior fica como estava quando a nova não sai, mesmo que a falha seja na troca das pastas.
    anterior = tmp_path / "anterior"
    anterior.mkdir()
    (anterior / "educacao.json").write_text("versao anterior")
    assert rodar(copia, saida=anterior)[0] == 1
    original = Path.rename
    monkeypatch.setattr(Path, "rename", lambda self, alvo: (_ for _ in ()).throw(PermissionError("em uso"))
                        if self.name.endswith(".novo") else original(self, alvo))
    with pytest.raises(PermissionError):
        rodar(cache, saida=anterior)
    monkeypatch.undo()
    assert arquivos(anterior) == {"educacao.json": b"versao anterior"}
    # Pasta que não é de uma versão anterior das tabelas não é apagada.
    alheia = tmp_path / "alheia"
    alheia.mkdir()
    (alheia / "importante.txt").write_text("x")
    codigo, texto = rodar(cache, saida=alheia)
    assert codigo == 1 and "importante.txt" in [p.name for p in alheia.iterdir()] and "alheia" in texto
    assert not (tmp_path / "nova").exists()
