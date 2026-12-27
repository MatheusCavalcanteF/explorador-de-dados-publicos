"""O SIM e o SINASC entre versões (pipeline/sim_sinasc_versoes.py): o ano publicado, que fica congelado, a leitura da versão no ar e o ataque
conjunto, que hoje é só do SINESP: herança do que já estava oculto, diferenças entre duas versões nos dois motores e reforço.

Quem julga o resultado é um deduzidor escrito aqui, por contas de subtração e sem usar nenhum dos motores. A origem é a de
test_sim_sinasc.py, com registros inventados. Sem rede. Precisa de requirements-sih.txt.
"""
import ast
import collections
import copy
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("pandas")
pytest.importorskip("scipy")
pytest.importorskip("datasus_dbc")

import pyarrow as pa  # noqa: E402
import pyarrow.compute as pc  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402
import test_sim_sinasc as base  # noqa: E402
from test_sih_algoritmo import _nomes, _sem_docstrings  # noqa: E402
from test_sim_sinasc import (FECHADOS, REAIS, REGRAS, SAO_PAULO, Ftp, Origem, arquivos, ate, como_em_27_12, dbc_sem_compressao, registros,  # noqa: E402, F401
                             regravada, sem_registro)

from pipeline import educacao, educacao_versoes, isoladas, sim_sinasc, sim_sinasc_versoes as versoes  # noqa: E402
from pipeline.educacao_versoes import ErroDeVersoes  # noqa: E402
from pipeline.sim_sinasc import ErroDeDeducao  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
MEDIDO = json.loads((RAIZ / "docs" / "medicoes" / "resultados" / "sim_sinasc_versoes.json").read_text(encoding="utf-8"))
# Três UFs com vários municípios e o DF, sozinho. Um município sem ninguém e um com contagem pequena.
PAIS = {"3500105": 60, "3500204": 3, "3500303": 80, "3500402": 24, "3500501": 0, "1100015": 25, "1100023": 12, "1100031": 40, "5100102": 300, "5100201": 36, "5100300": 30,
        "5300108": 900}
UFS = {c: {"35": "SP", "11": "RO", "51": "MT", "53": "DF"}[c[:2]] for c in PAIS}
PEQUENO, COMPANHEIRO, SP, RO, MT, DF = "3500204", "3500402", "3500303", "1100031", "5100102", "5300108"


def regras(**supressao):
    """As do catálogo, sem o critério: num país de 12 municípios, esconder dois já é muito."""
    r = copy.deepcopy(REAIS)
    r["supressao"] |= {"criterio_publicacao": {"valor_oculto_pct_max": 100, "celulas_ocultas_pct_max": 100}} | supressao
    return r


ABERTAS = regras()


def no_ar(contagem, ufs=UFS):
    """A contagem como uma primeira publicação a mostra."""
    valores, _ = sim_sinasc.suprimir(contagem, ufs, ABERTAS, "no ar")
    return versoes.AnoNoAr(valores, sum(contagem.values()), "0" * 64, {"supressao": {"celulas_ocultas": list(valores.values()).count(None)}})


def candidata(contagem, antes, ufs=UFS, r=ABERTAS):
    publicado, situacao, conjunto = versoes.suprimir("obitos", contagem, ufs, r, antes, "2024")
    assert conjunto["ataque_ao_arquivo_pronto"] == {"intervalos": 0, "programacao_linear": 0} == sim_sinasc.atacar(publicado, contagem, ufs, 5, "2024")
    assert situacao["celulas_ocultas"] == list(publicado.values()).count(None)
    return publicado


# --- Quem lê, sem os motores ----------------------------------------------------------------------------------


def sabe(publicado, contagem, ufs, com_uf):
    """({município: valor}, {UF: total}) que saem por conta. Com a UF conhecida, cada UF é uma soma; sem, só o Brasil e as UFs em que tudo
    aparece. Um grupo de ocultas se entrega quando é de uma só, ou quando a soma é tão pequena que cada uma só pode valer 1."""
    municipios = {c: v for c, v in publicado.items() if v is not None}
    escondidas = collections.defaultdict(list)
    for c, v in publicado.items():
        if v is None:
            escondidas[ufs[c]].append(c)
    total = collections.Counter()
    for c, n in contagem.items():
        total[ufs[c]] += n
    grupos = [cs for cs in escondidas.values()] if com_uf else [[c for cs in escondidas.values() for c in cs]]
    for grupo in grupos:
        soma = sum(contagem[c] for c in grupo)
        if len(grupo) == 1 or soma == len(grupo):
            municipios |= {c: contagem[c] for c in grupo}
    # Sem as UFs, a única com oculta sai do Brasil menos as outras.
    ufs_exatas = {u: n for u, n in total.items() if com_uf or u not in escondidas or len(escondidas) == 1 or all(c in municipios for c in escondidas[u])}
    return municipios, ufs_exatas


def vazamentos(antes, contagem_antes, depois, contagem_depois, ufs=UFS):
    """O que as duas versões entregam a quem tem as duas: contagens de 1 a 4 da nova e diferenças de 1 a 4."""
    pequeno, saida = lambda n: 1 <= abs(n) < 5, set()
    alguem = collections.Counter(ufs[c] for c, n in contagem_depois.items() if n)
    for com_uf in (True, False):
        (m0, u0), (m1, u1) = sabe(antes, contagem_antes, ufs, com_uf), sabe(depois, contagem_depois, ufs, com_uf)
        for c in m1:
            # O município sozinho na UF é o total dela: conhecida a UF, não há o que esconder.
            if (pequeno(m1[c]) or (c in m0 and pequeno(m1[c] - m0[c]))) and not (com_uf and alguem[ufs[c]] == 1):
                saida.add((c, com_uf))
        if not com_uf:
            saida |= {(u, com_uf) for u in u1 if u in u0 and pequeno(u1[u] - u0[u])}
    return saida


def mudar(contagem, **deltas):
    return contagem | {c.removeprefix("m"): contagem[c.removeprefix("m")] + d for c, d in deltas.items()}


def test_o_deduzidor_acha_o_que_uma_conta_de_subtrair_acha():
    publicado = {"3500105": 60, "3500204": None, "3500303": 80, "3500402": None, "3500501": 0} | {c: n for c, n in PAIS.items() if not c.startswith("35")}
    assert sabe(publicado, PAIS, UFS, True)[0].keys() == PAIS.keys() - {"3500204", "3500402"}
    # Sem as UFs, só SP tem oculta: o total dela sai do Brasil.
    assert sabe(publicado, PAIS, UFS, False)[1] == {"SP": 167, "RO": 77, "MT": 366, "DF": 900}
    assert sabe(publicado | {"3500402": 24}, PAIS, UFS, True)[0]["3500204"] == 3
    assert sabe(publicado | {RO: None}, PAIS, UFS, False)[1].keys() == {"MT", "DF"}


# --- A diferença entre versões --------------------------------------------------------------------------------


@pytest.mark.parametrize("delta", [-4, -3, -2, -1, 1, 2, 3, 4])
def test_sem_a_comparacao_a_diferenca_de_1_a_4_sai_por_subtracao_e_com_ela_nao(delta):
    antes, depois = no_ar(PAIS), mudar(PAIS, m3500303=delta)
    sozinha, _ = sim_sinasc.suprimir(depois, UFS, ABERTAS, "x")
    # Cada versão passa sozinha, e as duas juntas entregam a mudança no município e na UF.
    assert antes.valores[SP] == 80 and sozinha[SP] == 80 + delta and vazamentos(antes.valores, PAIS, sozinha, depois) == {(SP, True), (SP, False), ("SP", False)}
    publicado = candidata(depois, antes)
    assert publicado[SP] is None and vazamentos(antes.valores, PAIS, publicado, depois) == set()


@pytest.mark.parametrize("delta", [-5, 5, 60])
def test_diferenca_de_5_ou_mais_continua_visivel(delta):
    antes, depois = no_ar(PAIS), mudar(PAIS, m3500303=delta)
    publicado = candidata(depois, antes)
    assert publicado == sim_sinasc.suprimir(depois, UFS, ABERTAS, "x")[0] and publicado[SP] == 80 + delta


def test_versao_igual_nao_esconde_nada_a_mais():
    antes = no_ar(PAIS)
    assert candidata(PAIS, antes) == antes.valores


@pytest.mark.parametrize("contagem, quem", [({"3500303": 82}, 1), ({"1100031": 47, "1100015": 20}, "uf"), ({"5300108": 902}, 1), ({"5100102": 304, "1100031": 39}, 2)])
def test_os_dois_motores_pegam_a_diferenca_e_cada_um_sozinho_basta(contagem, quem, monkeypatch):
    """O ataque às duas versões prontas, com a candidata que só foi protegida por si."""
    antes, depois = no_ar(PAIS), PAIS | contagem
    sozinha, _ = sim_sinasc.suprimir(depois, UFS, ABERTAS, "x")
    assert vazamentos(antes.valores, PAIS, sozinha, depois)
    with pytest.raises(ErroDeDeducao, match=r"'intervalos': [1-9], 'programacao_linear': [1-9]"):
        versoes.atacar("obitos", sozinha, depois, UFS, antes, 5, "x")
    nada = educacao_versoes.Achado(0, 0, 0)
    for desligado, sobra in (("_por_intervalos", r"'intervalos': 0, 'programacao_linear': [1-9]"), ("_por_programacao_linear", r"'intervalos': [1-9], 'programacao_linear': 0")):
        with monkeypatch.context() as m:
            m.setattr(educacao_versoes, desligado, lambda j: nada)
            with pytest.raises(ErroDeDeducao, match=sobra):
                versoes.atacar("obitos", sozinha, depois, UFS, antes, 5, "x")
    assert vazamentos(antes.valores, PAIS, candidata(depois, antes), depois) == set()


# Com oculta só em SP, o total dela sai do Brasil menos as outras: aí o reforço esconde em mais uma UF.
@pytest.mark.parametrize("contagem, de_saida", [({"3500303": 82}, 1), ({"3500303": 77, "1100015": 26, "5100102": 304}, 0), ({"5300108": 902}, 0)])
def test_a_diferenca_comeca_oculta_e_o_reforco_sozinho_tambem_fecha(contagem, de_saida, monkeypatch):
    antes, depois = no_ar(PAIS), PAIS | contagem
    _, _, conjunto = versoes.suprimir("obitos", depois, UFS, ABERTAS, antes, "x")
    assert conjunto["rodadas_de_reforco"] == de_saida
    # Sem esconder de saída o que mudou pouco, os motores acham, e o reforço esconde até eles darem zero.
    monkeypatch.setattr(versoes, "_inicio", lambda j: {no: j.levar(no, j.escondida[no] & (no == versoes.MUNICIPIO)) for no in j.vista.conhecidos})
    publicado, _, conjunto = versoes.suprimir("obitos", depois, UFS, ABERTAS, antes, "x")
    assert conjunto["rodadas_de_reforco"] >= 1 and conjunto["ataque_ao_arquivo_pronto"] == {"intervalos": 0, "programacao_linear": 0}
    assert vazamentos(antes.valores, PAIS, publicado, depois) == set()


def test_com_o_total_da_uf_a_oculta_sozinha_entrega_a_diferenca():
    """Uma oculta em cada UF: só pelos arquivos daqui, uma cobre a outra; com o total da UF, que o TabNet mostra, não."""
    pais = PAIS | {PEQUENO: 13}
    antes, depois = no_ar(pais), mudar(pais, m3500303=2)
    publicado = depois | {SP: None, RO: None}
    assert vazamentos(antes.valores, pais, publicado, depois) == {(SP, True)}
    vista, codigos = sim_sinasc.montar_vista(depois, UFS, 5)
    j = versoes.alinhar("obitos", depois, vista, codigos, UFS, antes, "x")
    vista.oculta = {no: np.zeros(vista.cubo.valor[no].size, dtype=bool) for no in vista.conhecidos}
    vista.oculta[versoes.MUNICIPIO] = np.array([publicado[c] is None for c in codigos])
    so_daqui, _ = versoes._atacar(j, False, "x")
    com_a_uf, alvos = versoes._atacar(j, True, "x")
    assert so_daqui == {"intervalos": 0, "programacao_linear": 0} and all(com_a_uf.values()) and alvos[versoes.MUNICIPIO][codigos.index(SP)]
    with pytest.raises(ErroDeDeducao, match="deduziu contagem ou diferença"):
        versoes.atacar("obitos", publicado, depois, UFS, antes, 5, "x")


def test_mudanca_pequena_so_no_total_da_uf_tambem_se_fecha():
    """Um município sobe 7, e outro desce 5: cada mudança é grande, e a da UF, 2, sai da soma do que aparece."""
    antes, depois = no_ar(PAIS), mudar(PAIS, m1100031=7, m1100015=-5)
    sozinha, _ = sim_sinasc.suprimir(depois, UFS, ABERTAS, "x")
    assert vazamentos(antes.valores, PAIS, sozinha, depois) == {("RO", False)}
    publicado = candidata(depois, antes)
    assert vazamentos(antes.valores, PAIS, publicado, depois) == set() and sum(publicado[c] is None for c in PAIS if UFS[c] == "RO") >= 2


def test_uf_que_so_se_esconde_com_oculta_em_outra():
    """Sem oculta em mais lugar nenhum, o Brasil menos as outras UFs entrega o total da que mudou."""
    pais = PAIS | {PEQUENO: 13}
    antes, depois = no_ar(pais), mudar(pais, m1100031=7, m1100015=-5)
    assert None not in antes.valores.values()
    publicado = candidata(depois, antes)
    assert len({UFS[c] for c, v in publicado.items() if v is None}) >= 2 and vazamentos(antes.valores, pais, publicado, depois) == set()


def test_municipio_sozinho_na_uf():
    antes, depois = no_ar(PAIS), mudar(PAIS, m5300108=2)
    publicado = candidata(depois, antes)
    assert publicado[DF] is None and vazamentos(antes.valores, PAIS, publicado, depois) == set()


def test_o_total_do_brasil_nao_e_alvo_porque_esta_no_catalogo():
    antes, depois = no_ar(PAIS), mudar(PAIS, m3500303=9, m5100102=-7)
    assert sum(depois.values()) - sum(PAIS.values()) == 2
    publicado = candidata(depois, antes)
    assert publicado == sim_sinasc.suprimir(depois, UFS, ABERTAS, "x")[0]


# --- Herança --------------------------------------------------------------------------------------------------


def test_celula_oculta_no_ar_continua_oculta_ainda_que_agora_pudesse_aparecer():
    antes, depois = no_ar(PAIS), PAIS | {PEQUENO: 40}
    assert antes.valores[PEQUENO] is None and antes.valores[COMPANHEIRO] is None
    assert None not in sim_sinasc.suprimir(depois, UFS, ABERTAS, "x")[0].values()
    publicado = candidata(depois, antes)
    assert publicado[PEQUENO] is None and publicado[COMPANHEIRO] is None
    # E a conferência do arquivo pronto não aceita que ela volte.
    with pytest.raises(ErroDeDeducao, match="2 célula.s. oculta.s. na versão no ar voltaram a aparecer"):
        versoes.atacar("obitos", dict(depois), depois, UFS, antes, 5, "x")


def test_oculta_que_virou_zero_sai_como_zero_e_nova_oculta_ganha_companhia():
    antes, depois = no_ar(PAIS), PAIS | {PEQUENO: 0}
    publicado = candidata(depois, antes)
    assert publicado[PEQUENO] == 0 and publicado[COMPANHEIRO] is None and vazamentos(antes.valores, PAIS, publicado, depois) == set()


def test_municipio_novo_entra_como_quem_tinha_zero():
    antes = no_ar(PAIS)
    ufs, depois = UFS | {"5101837": "MT", "5109999": "MT"}, PAIS | {"5101837": 45, "5109999": 2, MT: 250}
    publicado = candidata(depois, antes, ufs)
    assert publicado["5101837"] == 45 and publicado["5109999"] is None


@pytest.mark.parametrize("semente", range(40))
def test_republicacao_sorteada_nao_entrega_contagem_nem_diferenca(semente):
    """Países e correções sorteados, com muita contagem pequena, e o deduzidor daqui como juiz."""
    sorteio = np.random.default_rng(semente)
    ufs = {f"{uf}{i:05d}": uf for uf in ("11", "35", "51") for i in range(int(sorteio.integers(3, 9)))} | {"5300108": "53"}
    contagem = {c: int(sorteio.choice([0, 1, 2, 4, 6, 9, 30, 200], p=[.05, .05, .05, .05, .2, .2, .3, .1])) for c in ufs} | {"5300108": 500}
    correcao = {c: max(0, n + int(sorteio.choice([0, 0, 0, 1, -1, 2, -3, 4, 6, -8, 40]))) for c, n in contagem.items()}
    try:
        antes = no_ar(contagem, ufs)
    except ErroDeDeducao:
        pytest.skip("este país não tem uma primeira versão publicável")
    try:
        publicado = candidata(correcao, antes, ufs)
    except (ErroDeDeducao, ErroDeVersoes):
        return                                                    # não sair é sempre seguro
    assert vazamentos(antes.valores, contagem, publicado, correcao, ufs) == set()
    assert all(publicado[c] is None for c, v in antes.valores.items() if v is None and correcao[c])


def test_a_maioria_dos_sorteios_chega_ao_fim():
    """O teste acima passaria à toa se tudo fosse recusado."""
    feitos = 0
    for semente in range(40):
        try:
            test_republicacao_sorteada_nao_entrega_contagem_nem_diferenca(semente)
        except pytest.skip.Exception:
            continue
        feitos += 1
    assert feitos >= 30


# --- Quando não dá --------------------------------------------------------------------------------------------


def test_reforco_esgotado_ou_motor_que_nao_roda_nao_vira_tabela(monkeypatch):
    antes, depois = no_ar(PAIS), mudar(PAIS, m1100031=7, m1100015=-5)
    with pytest.raises(ErroDeDeducao, match="não chegou a zero em 0 rodada.s. de reforço .na candidata: 0; entre as versões: .'intervalos': 1, 'programacao_linear': 1"):
        candidata(depois, antes, r=regras(reforco_max_rodadas=0))
    # Uma UF só, com um município só: não há companhia para esconder a mudança dela.
    with pytest.raises(ErroDeDeducao, match="não chegou a zero"):
        candidata({DF: 902}, no_ar({DF: 900}, {DF: "DF"}), {DF: "DF"})

    def sem_scipy(j):
        raise ImportError("No module named 'scipy'")
    monkeypatch.setattr(educacao_versoes, "_por_programacao_linear", sem_scipy)
    with pytest.raises(ErroDeDeducao, match="um dos motores não pôde rodar"):
        candidata(depois, antes)


def test_o_que_o_motor_revela_e_nao_localiza_conta_contra(monkeypatch):
    antes = no_ar(PAIS)
    monkeypatch.setattr(educacao_versoes, "_por_programacao_linear", lambda j: educacao_versoes.Achado(0, 0, 1))
    with pytest.raises(ErroDeDeducao, match="não foi localizada .programacao_linear"):
        candidata(PAIS, antes)


def test_criterio_e_medido_depois_de_esconder_as_diferencas():
    antes, depois = no_ar(PAIS), mudar(PAIS, m5300108=2)
    with pytest.raises(ErroDeDeducao, match="com a versão no ar: pct_valor_oculto de .*, acima de 10"):
        candidata(depois, antes, r=regras(criterio_publicacao={"valor_oculto_pct_max": 10, "celulas_ocultas_pct_max": 50}))


def test_versao_no_ar_que_ja_revela_sozinha_para_tudo():
    antes = no_ar(PAIS)
    for valores, mensagem in ((antes.valores | {COMPANHEIRO: 24}, "sozinha, já revela a única célula oculta de 1 UF"),
                              ({c: v for c, v in antes.valores.items() if c not in (SP, "3500105")} | {SP: 999, "3500105": 60}, "não fecha com as próprias somas")):
        with pytest.raises(ErroDeVersoes, match=f"Versão no ar, 2024, com a versão no ar: .*{mensagem}"):
            candidata(PAIS, versoes.AnoNoAr(valores, antes.em_municipios, "0" * 64, {}))
    # Duas ocultas que somam 2 só podem ser 1 e 1.
    pouco = {"3500105": 1, "3500204": 1, "3500303": 80}
    with pytest.raises(ErroDeVersoes, match="sozinha, já revela 2 contagem"):
        candidata({c: 40 for c in pouco}, versoes.AnoNoAr({"3500105": None, "3500204": None, "3500303": 80}, 82, "0" * 64, {}), {c: "SP" for c in pouco})


def test_municipio_que_sumiu_da_candidata_para():
    antes = no_ar(PAIS)
    with pytest.raises(ErroDeVersoes, match=r"1 município\(s\) que a candidata não tem"):
        candidata({c: n for c, n in PAIS.items() if c != RO}, antes)


# --- O comando, de ponta a ponta --------------------------------------------------------------------------------


def coletar(tmp_path, origem=None, nome="nova", no_ar=None, r=REGRAS, ftp=None, **opcoes):
    return base.coletar(tmp_path, origem, ftp, r, nome, no_ar=no_ar, **opcoes)


@pytest.fixture
def publicada(tmp_path, dbc_sem_compressao):  # noqa: F811
    coletar(tmp_path, nome="publicada")
    return tmp_path / "publicada"


PARQUETS = ("obitos.parquet", "nascidos_vivos.parquet")
DIAS = [datetime(2026, 12, 27, 6, tzinfo=timezone.utc), datetime(2027, 1, 3, 6, tzinfo=timezone.utc), datetime(2027, 1, 10, 6, tzinfo=timezone.utc)]
INSTANTES = [d.strftime("%Y-%m-%dT%H:%M:%SZ") for d in DIAS]


def resumo_de(pasta):
    return json.loads((pasta / "sim_sinasc.json").read_text(encoding="utf-8"))


def celulas(pasta, nome, *anos):
    return {(l["ano"], l["codigo"]): l[nome] for l in pq.read_table(pasta / f"{nome}.parquet").to_pylist() if l["ano"] in anos}


def igual_ao_que_estava_no_ar(depois, antes):
    """Tudo o que se publica dos anos fechados: as células, a ficha de cada ano e a origem dele."""
    assert [(depois / p).read_bytes() == (antes / p).read_bytes() for p in PARQUETS] == [True, True]
    novo, velho = resumo_de(depois), resumo_de(antes)
    assert novo["anos"] == velho["anos"] and all(novo["fontes"][n][str(a)] == velho["fontes"][n][str(a)] for n in base.COLUNAS for a in FECHADOS)


def test_tres_execucoes_com_a_origem_mudando_dao_uma_versao_so_de_cada_ano(tmp_path, publicada):
    """São Paulo com 80, 90 e 81: quem guarda as três não acha a mudança de 1, porque o site só mostrou 80."""
    no_ar = publicada
    for n, a_mais in ((1, 10), (2, 1)):
        resumo = coletar(tmp_path, nome=str(n), no_ar=no_ar, agora=DIAS[n], **regravada(a_mais))
        assert resumo["coletado_em"] == INSTANTES[n]
        assert resumo["versoes"]["no_ar"] == {"sim_sinasc_json_sha256": hashlib.sha256((no_ar / "sim_sinasc.json").read_bytes()).hexdigest()}
        no_ar = tmp_path / str(n)
        igual_ao_que_estava_no_ar(no_ar, publicada)
    # Também quando a saída é a própria pasta da versão no ar.
    coletar(tmp_path, nome="2", no_ar=no_ar, **regravada(4))
    igual_ao_que_estava_no_ar(no_ar, publicada)


def test_nenhum_pedido_de_ano_congelado(tmp_path, publicada):
    """Os arquivos deles nem precisam mais existir na origem."""
    origem, ftp, log = Origem(), Ftp(), []
    abertos = {REAIS["tabelas"][n]["origem"]["arquivo"].format(ano=a) for n in base.COLUNAS for a in (2025, 2026)}
    origem.arquivos = {c: v for c, v in origem.arquivos.items() if c in abertos}
    ftp.ficha = ftp.baixar = lambda caminho: pytest.fail(f"pedido de {caminho}")
    # Com cache, cada arquivo tem também um HEAD.
    coletar(tmp_path, origem, no_ar=publicada, ftp=ftp, cache=tmp_path / "cache", registrar=log.append)
    assert {c for _, c in origem.pedidos} == abertos
    igual_ao_que_estava_no_ar(tmp_path / "nova", publicada)
    assert len([l for l in log if "congelado" in l]) == 2 * len(FECHADOS)


def test_ano_novo_entra_protegido_e_fica_congelado_na_execucao_seguinte(tmp_path, publicada):
    primeira, segunda, terceira = (tmp_path / n for n in "123")
    coletar(tmp_path, nome="1", r=ate(2023), ftp=Ftp(definitivos=(2022, 2023), preliminares=(2024, 2025)), agora=DIAS[0])
    resumo = coletar(tmp_path, nome="2", no_ar=primeira, agora=DIAS[1], **regravada(10, (2022, 2023)))
    for nome in base.COLUNAS:
        assert celulas(segunda, nome, 2022, 2023) == celulas(primeira, nome, 2022, 2023, 2024)
        # O ano novo sai como numa primeira publicação: a contagem de 3 e uma vizinha ocultas, o zero à vista e zero nos dois motores.
        novo, anos = celulas(segunda, nome, 2024), resumo["anos"][nome]
        assert novo == celulas(publicada, nome, 2024) and novo[2024, base.BORA] is None and novo[2024, base.VAZIO] == 0 and list(novo.values()).count(None) >= 2
        assert anos["2024"]["ataque_ao_arquivo_pronto"] == {"intervalos": 0, "programacao_linear": 0}
        assert [anos[a]["coletado_em"] for a in ("2022", "2023", "2024")] == [INSTANTES[0], INSTANTES[0], INSTANTES[1]]
    coletar(tmp_path, nome="3", no_ar=segunda, agora=DIAS[2], **regravada(1))
    igual_ao_que_estava_no_ar(terceira, segunda)


def test_cada_tabela_tem_os_proprios_anos_congelados(tmp_path, publicada):
    """2024 está no ar só nos óbitos: nos nascidos vivos, ele é novo."""
    def sem_2024(resumo):
        for campo in ("anos", "fontes"):
            del resumo[campo]["nascidos_vivos"]["2024"]
    editar(publicada, sem_2024, "nascidos_vivos", lambda t: t.filter(pc.not_equal(t["ano"], 2024)))
    opcoes = regravada(10)
    coletar(tmp_path, no_ar=publicada, **opcoes)
    pedidos = [c for _, c in opcoes["origem"].pedidos if "2025" not in c and "2026" not in c]
    assert pedidos == ["SINASC/csv/SINASC_2024_csv.zip"] and opcoes["ftp"].baixados == []
    assert celulas(tmp_path / "nova", "nascidos_vivos", 2024)[2024, SAO_PAULO] == base.quantos("nascidos_vivos", 2024)[SAO_PAULO] + 10
    assert celulas(tmp_path / "nova", "obitos", 2024)[2024, SAO_PAULO] == base.quantos("obitos", 2024)[SAO_PAULO]


@pytest.mark.parametrize("mudar", [
    lambda r, m: r["supressao"].update(reforco_max_rodadas=7), lambda r, m: r["coleta"].update(minimo_do_mes_pct=4),
    # O critério vale para o ano que entra: nenhum destes passaria nele.
    lambda r, m: r["supressao"].update(criterio_publicacao={"valor_oculto_pct_max": 0, "celulas_ocultas_pct_max": 0}),
    lambda r, m: m.setattr(versoes, "ALGORITMO_DO_SIM_SINASC", 99)])
def test_regra_ou_algoritmo_novo_nao_descongela(tmp_path, publicada, monkeypatch, mudar):
    r, antigo = copy.deepcopy(REGRAS), resumo_de(publicada)["versoes"]["calculo"]
    mudar(r, monkeypatch)
    resumo = coletar(tmp_path, no_ar=publicada, r=r, **regravada(10))
    igual_ao_que_estava_no_ar(tmp_path / "nova", publicada)
    # Cada ano diz com que regras foi calculado, e a execução, as dela.
    assert resumo["versoes"]["calculo"] != antigo and all(i["calculo"] == antigo for anos in resumo["anos"].values() for i in anos.values())


def test_lista_de_municipios_nova_nao_descongela(tmp_path, publicada):
    """Um município entrou na DTB, e outro saiu: o ano publicado fica com os de quando foi publicado."""
    lista = {c: u for c, u in base.MUNICIPIOS.items() if c != "1100023"} | {"3599999": "SP"}
    linhas = {(n, 2025): registros(n, 2025, 7, {c: q for c, q in base.quantos(n, 2025).items() if c in lista}) for n in base.COLUNAS}
    coletar(tmp_path, Origem(linhas), no_ar=publicada, municipios=lista)
    igual_ao_que_estava_no_ar(tmp_path / "nova", publicada)


@pytest.mark.parametrize("mudar, mensagem", [
    (lambda r: r["tabelas"]["obitos"]["fechados"].pop(2022), "obitos: 2022 está no ar e saiu de fechados.*devolva o ano a fechados"),
    # O ano que voltaria a ser preliminar.
    (lambda r: r["tabelas"].update(ate(2023)["tabelas"]), "obitos: 2024 está no ar e saiu de fechados"),
    (lambda r: r["tabelas"]["obitos"]["fechados"][2023].update(registros=999),
     r"obitos: 2023 está no ar com \d+ registros e 6 de residência ignorada, e o catálogo diz 999 e 6.*volte o número do catálogo"),
    (lambda r: r["tabelas"]["nascidos_vivos"]["fechados"][2024].update(residencia_ignorada=0), "nascidos_vivos: 2024 está no ar com .* e 0.*volte o número do catálogo"),
])
def test_catalogo_que_contradiz_o_que_esta_no_ar_para_sem_pedir_nem_gravar(tmp_path, publicada, mudar, mensagem):
    r, opcoes = copy.deepcopy(REGRAS), regravada(10)
    mudar(r)
    shutil.copytree(publicada, tmp_path / "saida")
    with pytest.raises(sim_sinasc.ErroDeRegras, match=mensagem) as erro:
        coletar(tmp_path, nome="saida", no_ar=publicada, r=r, **opcoes)
    assert opcoes["origem"].pedidos == [] and arquivos(tmp_path / "saida") == arquivos(publicada)
    # Não é falha da fonte: --isolar não a alcança, e o job para.
    assert not isinstance(erro.value, isoladas.FALHAS_DE_FONTE)


def test_procedencia_de_cada_ano_vem_da_versao_de_hoje_e_sobrevive_as_seguintes(tmp_path, publicada):
    editar(publicada, como_em_27_12)
    velho, no_ar, r = resumo_de(publicada), publicada, copy.deepcopy(REGRAS)
    r["supressao"]["reforco_max_rodadas"] = 7
    for n in (1, 2):
        resumo = coletar(tmp_path, nome=str(n), no_ar=no_ar, r=r, agora=DIAS[n], **regravada(n))
        no_ar = tmp_path / str(n)
        for nome, anos in velho["anos"].items():
            for ano, item in anos.items():
                esperado = {c: v for c, v in item.items() if c != "versoes"} | {"coletado_em": velho["coletado_em"], "calculo": velho["versoes"]["calculo"]}
                assert resumo["anos"][nome][ano] == esperado and resumo["fontes"][nome][ano] == velho["fontes"][nome][ano]
        assert resumo["coletado_em"] == INSTANTES[n] != velho["coletado_em"] and resumo["versoes"]["calculo"] != velho["versoes"]["calculo"]


def test_linha_de_comando_com_a_versao_no_ar(tmp_path, publicada, monkeypatch, capsys):
    lista, original = tmp_path / "ibge.json", sim_sinasc.coletar
    lista.write_text(json.dumps({"municipios": [{"codigo": c, "uf": u} for c, u in base.MUNICIPIOS.items()]}), encoding="utf-8")
    (origem, ftp), r = regravada(10).values(), copy.deepcopy(REGRAS)
    monkeypatch.setattr(sim_sinasc, "coletar", lambda municipios, saida, cache, _, registrar, no_ar, isolar: original(municipios, saida, cache, r, origem, ftp, DIAS[1], registrar, no_ar, isolar))
    comando = ["coletar", "--municipios", str(lista), "--saida", str(tmp_path / "nova"), "--no-ar"]
    assert sim_sinasc.main([*comando, str(publicada)]) == 0
    lido = capsys.readouterr().out
    assert "obitos de 2023: congelado, como está no ar desde a coleta de 2026-12-25T06:00:00Z" in lido and "obitos de 2025, preliminar: " in lido
    sem_registro(lido + "".join(b.decode("latin-1") for b in arquivos(tmp_path / "nova").values()))
    # Alguém aceitou a revisão no catálogo: o comando para, e a mensagem diz o que fazer.
    origem.pedidos.clear()
    r["tabelas"]["obitos"]["fechados"][2023]["registros"] += 2
    assert sim_sinasc.main([*comando, str(publicada)]) == 1
    assert "::error title=SIM e SINASC, ErroDeRegras::" in (lido := capsys.readouterr().out) and "volte o número do catálogo" in lido and origem.pedidos == []
    # Sem saber o que está no ar, para antes de pedir qualquer coisa.
    assert sim_sinasc.main([*comando, str(tmp_path / "nao-existe")]) == 1
    assert "ErroNoAr::" in (lido := capsys.readouterr().out) and "não dá para saber se há versão no ar do SIM e do SINASC" in lido and origem.pedidos == []


# --- A leitura da versão no ar ----------------------------------------------------------------------------------


def editar(pasta, mudar_resumo=lambda r: None, tabela=None, mexer=None):
    """Muda o resumo e, se pedido, um Parquet, com o tamanho e o SHA-256 refeitos: só o conteúdo fica errado."""
    caminho = pasta / "sim_sinasc.json"
    resumo = json.loads(caminho.read_text(encoding="utf-8"))
    if tabela:
        arquivo = pasta / f"{tabela}.parquet"
        lida = mexer(pq.read_table(arquivo))
        pq.write_table(lida, arquivo, compression="NONE")
        bruto = arquivo.read_bytes()
        resumo["arquivos"][arquivo.name] = {"linhas": lida.num_rows, "bytes": len(bruto), "sha256": hashlib.sha256(bruto).hexdigest()}
    mudar_resumo(resumo)
    caminho.write_text(json.dumps(resumo, ensure_ascii=False), encoding="utf-8")


def trocar(ano, codigo, valor):
    def mexer(t):
        linhas = t.to_pylist()
        nome = t.schema.names[2]
        for l in linhas:
            if (l["ano"], l["codigo"]) == (ano, codigo):
                l[nome] = valor
        return pa.Table.from_pylist(linhas, schema=t.schema)
    return mexer


@pytest.mark.parametrize("resumo, mexer, mensagem", [
    (lambda r: r["supressao"].update(k=3), None, "foi calculada com k = 3, e as regras de agora têm k = 5"),
    (lambda r: r["supressao"].update(aplica=False), None, "foi calculada com k = 5"),
    (lambda r: r["supressao"].update(motores=["intervalos"]), None, "não passou pelos motores"),
    (lambda r: r["base"].update(id="ms_cnes"), None, "não é uma versão do SIM e do SINASC"),
    (lambda r: r["arquivos"].pop("obitos.parquet"), None, "não são os dois do SIM e do SINASC"),
    (lambda r: r["arquivos"]["obitos.parquet"].update(sha256="0" * 64), None, "obitos.parquet: não confere com o SHA-256"),
    (lambda r: r["anos"]["obitos"]["2023"]["ataque_ao_arquivo_pronto"].update(intervalos=1), None, "obitos de 2023: não passou no teste de dedução"),
    (lambda r: r["anos"]["obitos"]["2023"].update(municipios=5), None, "obitos de 2023: linhas ou ocultas diferentes"),
    (lambda r: r["anos"]["obitos"]["2022"]["supressao"].update(celulas_ocultas=1), None, "obitos de 2022: linhas ou ocultas diferentes"),
    (lambda r: r["anos"]["obitos"]["2023"].update(brasil=10), None, "obitos de 2023: o total do Brasil não fecha com a tabela"),
    (lambda r: r["anos"]["obitos"].pop("2023"), None, "obitos: os anos não são os de sim_sinasc.json"),
    (lambda r: r["fontes"]["obitos"]["2023"].update(sha256=None), None, "obitos de 2023: sem o SHA-256 da origem"),
    (lambda r: r.pop("anos"), None, r"não é uma saída de pipeline.sim_sinasc \(KeyError\)"),
    (lambda r: None, trocar(2023, "3550308", 3), "obitos mostra contagem de 1 a 4"),
    (lambda r: None, trocar(2023, "3550308", -7), "obitos com valor negativo"),
    (lambda r: None, trocar(2023, "3550308", 81), "obitos de 2023: o total do Brasil não fecha com a tabela"),
    (lambda r: None, trocar(2022, "3507209", 9), "obitos de 2022: linhas ou ocultas diferentes"),
    (lambda r: None, lambda t: pa.concat_tables([t, t.slice(0, 1)]), "obitos com linha repetida"),
    (lambda r: None, lambda t: t.append_column("idade", pa.array([1] * t.num_rows)), "obitos com as colunas"),
    (lambda r: None, lambda t: t.set_column(2, "obitos", t["obitos"].cast(pa.int64())), "obitos com as colunas"),
    (lambda r: None, lambda t: t.set_column(0, "codigo", pa.array([c[:6] for c in t["codigo"].to_pylist()])), "código de município fora de 7 dígitos"),
])
def test_versao_no_ar_incoerente_e_recusada_antes_de_pedir_qualquer_coisa(tmp_path, publicada, resumo, mexer, mensagem):
    editar(publicada, resumo, "obitos" if mexer else None, mexer)
    origem = Origem()
    with pytest.raises(ErroDeVersoes, match=mensagem) as erro:
        coletar(tmp_path, origem, no_ar=publicada)
    # Nem o município nem o valor da célula aparecem na mensagem.
    assert origem.pedidos == [] and not (tmp_path / "nova").exists() and not [c for c in base.MUNICIPIOS if c in str(erro.value)]


@pytest.mark.parametrize("estragar, mensagem", [
    (lambda p: (p / "sim_sinasc.json").unlink(), "não dá para saber o que está no ar"), (lambda p: (p / "sim_sinasc.json").write_text("{"), "JSONDecodeError"),
    (lambda p: (p / "sim_sinasc.json").write_text("[]"), "TypeError"), (lambda p: (p / "obitos.parquet").unlink(), "obitos.parquet: falta o arquivo"),
    (lambda p: (p / "extra.parquet").write_bytes(b"x"), "extra.parquet: fora da lista"),
    (lambda p: (p / "obitos.parquet").write_bytes((p / "obitos.parquet").read_bytes()[:-1] + b"x"), "não confere com o SHA-256"),
])
def test_pasta_no_ar_estragada_para(tmp_path, publicada, estragar, mensagem):
    estragar(publicada)
    with pytest.raises(ErroDeVersoes, match=mensagem):
        coletar(tmp_path, no_ar=publicada)


# --- Regras, algoritmo e medição ------------------------------------------------------------------------------


def test_impressao_das_regras_muda_com_o_que_decide_as_celulas_e_nao_com_um_ano_novo():
    atual = versoes.calculo(REAIS)
    for mudar_regra in (lambda r: r["supressao"].update(k=6), lambda r: r["coleta"].update(minimo_do_mes_pct=4), lambda r: r["tabelas"]["obitos"]["municipios_novos"].clear(),
                        lambda r: r["tabelas"]["obitos"]["origem"].update(residencia="OUTRA"), lambda r: r["supressao"]["criterio_publicacao"].update(valor_oculto_pct_max=9)):
        r = copy.deepcopy(REAIS)
        mudar_regra(r)
        assert versoes.calculo(r)["regras_sha256"] != atual["regras_sha256"]
    r = copy.deepcopy(REAIS)
    r["tabelas"]["obitos"]["fechados"][2026] = {"registros": 9, "residencia_ignorada": 0}
    r["ressalvas"].append("x")
    assert versoes.calculo(r) == atual


# O que decide uma célula publicada: tudo, menos quem pede, guarda, mede alcance e lê a linha de comando.
MODULOS, FORA = ("sim_sinasc", "sim_sinasc_versoes"), {"main", "alcance", "_no_ftp", "ROTAS", "ARQUIVO_FTP", "UM_KB", "Datasus", "_do_cache", "_guardar", "do_s3", "do_ftp", "gravar",
                                                      "publicar_no_site", "ALGORITMO_DO_SIM_SINASC"}
IMPRESSOES = {1: "8a54376a5c4420507eb44624de02e23dc0d6540a31adfc84a9fc641ace9ad30f"}


def impressao(pasta=RAIZ / "pipeline"):
    partes = []
    for modulo in MODULOS:
        arvore = _sem_docstrings(ast.parse((pasta / f"{modulo}.py").read_text(encoding="utf-8")))
        partes += [ast.dump(no) for no in arvore.body if not _nomes(no) & FORA]
    return hashlib.sha256("\n".join(partes).encode("utf-8")).hexdigest()


def test_algoritmo_acompanha_o_codigo():
    """Cada ano publicado diz com que algoritmo foi calculado, e fica com ele. Se alguma célula ou veredito do ano que entra pode mudar, suba
    ALGORITMO_DO_SIM_SINASC e registre a impressão; se não, troque-a."""
    atual = impressao()
    assert IMPRESSOES.get(versoes.ALGORITMO_DO_SIM_SINASC) == atual, f"a impressão do código agora é {atual}"


def test_medicao_do_caso_real_e_dos_simulados():
    real, criterio = MEDIDO["real"], REAIS["supressao"]["criterio_publicacao"]
    assert MEDIDO["criterio_publicacao"] == criterio and MEDIDO["fontes"]["no_ar"]["url"].endswith("Mortalidade_Geral_2024_csv.zip") and MEDIDO["fontes"]["candidata"]["url"].endswith("DOBR2024.dbc")
    for caso in (real, *MEDIDO["simulado"]):
        assert caso["ataque_ao_arquivo_pronto"] == {"intervalos": 0, "programacao_linear": 0}
        assert caso["cabe_no_criterio"] == (caso["pct_valor_oculto"] <= criterio["valor_oculto_pct_max"] and caso["pct_celulas_ocultas"] <= criterio["celulas_ocultas_pct_max"])
        assert caso["diferencas_que_sairiam_sem_a_comparacao"] is None or caso["diferencas_que_sairiam_sem_a_comparacao"] >= 5 and caso["ocultos_com_a_comparacao"] > caso["ocultos_sem_a_comparacao"]
    assert real["registros_a_mais"] == 4635 and not real["cabe_no_criterio"]
    texto = versoes.__doc__.replace("\n", " ")
    assert f"em {real['de_1_a_4']:,} municípios".replace(",", ".") in texto and f"{real['pct_dos_obitos_nos_que_mudaram_de_1_a_4']:.1f}% dos óbitos".replace(".", ",") in texto
