"""Ataque conjunto do SINESP (pipeline/sinesp_versoes.py): a leitura da versão anterior, a herança das ocultas, as diferenças entre as duas
versões nos dois motores, a saída serializada e o comando com --no-ar.

Quem julga o resultado é o deduzidor de test_sim_sinasc_versoes.py, que só faz contas de subtração e não usa nenhum dos motores. As
contagens são inventadas, e as planilhas, as de test_sinesp.py. Sem rede. Precisa de requirements-sih.txt.
"""
import copy
import hashlib
import itertools
import json
import os
import random
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

pytest.importorskip("numpy")
pytest.importorskip("pandas")
pytest.importorskip("scipy")
pytest.importorskip("datasus_dbc")

import pyarrow as pa  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402
from test_pasta_presa import atalho  # noqa: E402
from test_sim_sinasc_versoes import vazamentos  # noqa: E402
from test_sinesp import (AGORA, ASSU, BORA, CAMPINAS, DF, HOMICIDIO, MANDADO, MUNICIPIOS, NATAL, NORONHA, NOVO, REAIS, RECIFE, REGRAS, SANTOS, SP, TENTATIVA,  # noqa: E402
                         TRANSITO, Fonte, em_branco)

from pipeline import deducao_lp, educacao_versoes, pasta_presa, sim_sinasc, sim_sinasc_versoes, sinesp, sinesp_versoes as versoes  # noqa: E402
from pipeline.contrato import ErroDeContrato  # noqa: E402
from pipeline.educacao_versoes import ErroDeVersoes  # noqa: E402
from pipeline.sim_sinasc import ErroDeDeducao  # noqa: E402

ZERO = {"intervalos": 0, "programacao_linear": 0}
# Um país com a célula sem município de cada UF, em 00000. O DF não tem: o que vem sem município lá é de Brasília, sozinha na UF dela.
SEM_SP, SEM_RN, SEM_PE = "3500000", "2400000", "2600000"
PAIS = {SANTOS: 60, BORA: 3, SP: 80, CAMPINAS: 24, SEM_SP: 0, ASSU: 18, NATAL: 70, SEM_RN: 40, RECIFE: 100, NORONHA: 0, SEM_PE: 12, DF: 86}
UFS = {c: {"35": "SP", "24": "RN", "26": "PE", "53": "DF"}[c[:2]] for c in PAIS}
VITIMAS = ("homicidio_doloso", "tentativa_homicidio", "morte_transito", "morte_transito_rodovia_federal")
DEPOIS = AGORA + timedelta(days=30)


def antes_de(contagem, ufs=UFS):
    """A contagem como uma primeira publicação a mostra."""
    valores, _ = sim_sinasc.suprimir(contagem, ufs, REGRAS, "anterior")
    return sim_sinasc_versoes.AnoNoAr(valores, sum(contagem.values()), "", {})


def proteger(contagem, antes, ufs=UFS, regras=REGRAS):
    publicado, situacao, ataque = versoes.suprimir("homicidio_doloso", contagem, ufs, regras, antes, "x")
    assert ataque == ZERO == sim_sinasc.atacar(publicado, contagem, ufs, 5, "x") and situacao["celulas_ocultas"] == list(publicado.values()).count(None)
    return publicado


# --- A diferença entre as duas versões ------------------------------------------------------------------------


@pytest.mark.parametrize("delta", [-4, -3, -2, -1, 1, 2, 3, 4])
def test_mudanca_de_1_a_4_passa_em_cada_versao_e_falha_no_par(delta):
    antes, depois = antes_de(PAIS), PAIS | {SP: 80 + delta}
    sozinha, _ = sim_sinasc.suprimir(depois, UFS, REGRAS, "x")
    # As duas passam, cada uma no seu teste, e a subtração entrega a mudança.
    assert sim_sinasc.atacar(sozinha, depois, UFS, 5, "x") == ZERO and sozinha[SP] - antes.valores[SP] == delta
    with pytest.raises(ErroDeDeducao, match=r"deduziu contagem ou diferença \(\{'intervalos': [1-9], 'programacao_linear': [1-9]"):
        versoes.atacar("x", sozinha, depois, UFS, antes, 5, "x")
    publicado = proteger(depois, antes)
    assert publicado[SP] is None and vazamentos(antes.valores, PAIS, publicado, depois, UFS) == set()


@pytest.mark.parametrize("de, para, sai", [(0, 4, None), (0, 5, 5), (4, 0, 0), (5, 0, 0), (5, 9, None), (9, 5, None), (5, 10, 10), (10, 5, 5), (3, 8, None), (80, 84, None), (80, 85, 85),
                                           (80, 76, None), (80, 75, 75)])
def test_limites_de_0_e_5_na_contagem_e_na_diferenca(de, para, sai):
    """Diferença de 5 ou mais aparece; de 1 a 4, não. Zero é sempre público, e a oculta de antes só volta a aparecer como zero."""
    antes, depois = antes_de(PAIS | {NATAL: de}), PAIS | {NATAL: para}
    publicado = proteger(depois, antes)
    assert publicado[NATAL] == sai and vazamentos(antes.valores, PAIS | {NATAL: de}, publicado, depois, UFS) == set()


@pytest.mark.parametrize("de, para", [(0, 3), (3, 0), (12, 14), (14, 12), (12, 0), (0, 12), (3, 4)])
def test_o_que_veio_sem_municipio_e_uma_celula_como_as_outras(de, para):
    pais = PAIS | {SEM_PE: de}
    antes, depois = antes_de(pais), pais | {SEM_PE: para}
    publicado = proteger(depois, antes)
    assert publicado[SEM_PE] == (para if not para or (de, para) == (0, 12) else None) and vazamentos(antes.valores, pais, publicado, depois, UFS) == set()


def test_brasilia_some_dos_arquivos_e_a_margem_publica_e_registrada():
    antes, depois = antes_de(PAIS), PAIS | {DF: 88}
    publicado = proteger(depois, antes)
    assert publicado[DF] is None and vazamentos(antes.valores, PAIS, publicado, depois, UFS) == set()
    # Quem tem o total da UF tem o de Brasília. Isso não depende do que mudou, e por isso o registro não diz se mudou.
    assert versoes.margem_publica(publicado, UFS) == ["DF"] == versoes.margem_publica(antes.valores, UFS)
    assert versoes.margem_publica(PAIS | {SEM_PE: 0}, UFS) == ["DF", "PE"]


def test_mudanca_pequena_so_no_total_da_uf_sai_da_soma_e_se_fecha():
    """Natal sobe 7, e Assú desce 5: cada mudança é grande, e a do Rio Grande do Norte é 2."""
    antes, depois = antes_de(PAIS), PAIS | {NATAL: 77, ASSU: 13}
    sozinha, _ = sim_sinasc.suprimir(depois, UFS, REGRAS, "x")
    assert vazamentos(antes.valores, PAIS, sozinha, depois, UFS) == {("RN", False)}
    with pytest.raises(ErroDeDeducao, match="deduziu contagem ou diferença"):
        versoes.atacar("x", sozinha, depois, UFS, antes, 5, "x")
    assert vazamentos(antes.valores, PAIS, proteger(depois, antes), depois, UFS) == set()


def test_oculta_sozinha_na_uf_sai_do_total_dela():
    """Uma oculta em São Paulo e outra em Pernambuco: só com os nossos arquivos, uma cobre a outra. Com os totais das UFs, não."""
    pais = PAIS | {BORA: 13}
    antes, depois = antes_de(pais), pais | {SP: 82}
    publicado = depois | {SP: None, RECIFE: None}
    assert None not in antes.valores.values() and vazamentos(antes.valores, pais, publicado, depois, UFS) == {(SP, True)}
    with pytest.raises(ErroDeDeducao, match="deduziu contagem ou diferença"):
        versoes.atacar("x", publicado, depois, UFS, antes, 5, "x")


def test_mudanca_de_mascara_a_oculta_de_antes_continua_oculta():
    antes, depois = antes_de(PAIS), PAIS | {BORA: 40}
    sozinha, _ = sim_sinasc.suprimir(depois, UFS, REGRAS, "x")
    assert antes.valores[BORA] is antes.valores[CAMPINAS] is None and sozinha == depois
    publicado = proteger(depois, antes)
    assert publicado[BORA] is publicado[CAMPINAS] is None
    with pytest.raises(ErroDeDeducao, match="2 célula.s. oculta.s. na versão no ar voltaram a aparecer"):
        versoes.atacar("x", sozinha, depois, UFS, antes, 5, "x")


def test_versao_identica_da_a_mesma_mascara():
    antes = antes_de(PAIS)
    assert proteger(PAIS, antes) == antes.valores


def test_revisoes_sorteadas_ou_se_fecham_ou_sao_recusadas():
    fechadas = 0
    for semente in range(16):
        sorteio, depois = random.Random(semente), dict(PAIS)
        for c in sorteio.sample(sorted(PAIS), sorteio.randint(1, 6)):
            depois[c] = max(0, depois[c] + sorteio.choice([-9, -5, -4, -2, -1, 1, 2, 3, 4, 5, 8]))
        antes = antes_de(PAIS)
        try:
            publicado = proteger(depois, antes)
        except (ErroDeDeducao, ErroDeVersoes) as recusa:
            assert not [c for c in PAIS if c in str(recusa)], semente
            continue
        fechadas += 1
        assert vazamentos(antes.valores, PAIS, publicado, depois, UFS) == set(), semente
    # Recusar tudo também não vazaria nada.
    assert fechadas >= 10


def possiveis(publicado, contagem):
    """{lugar: os valores que ele pode ter}, por enumeração: cada oculta vale ao menos 1, e as de uma UF somam o que falta para o total dela."""
    saida = {c: {v} if v is not None else set() for c, v in publicado.items()}
    for uf in set(UFS.values()):
        grupo = [c for c, v in publicado.items() if v is None and UFS[c] == uf]
        falta = sum(contagem[c] for c in grupo)
        for valores in itertools.product(range(1, falta + 1), repeat=len(grupo) - 1) if grupo else ():
            if (ultimo := falta - sum(valores)) >= 1:
                for c, v in zip(grupo, (*valores, ultimo)):
                    saida[c].add(v)
    return saida


def test_conhecer_tambem_o_total_antigo_de_cada_uf_nao_entrega_nada_a_mais():
    """O ataque conjunto não usa o total que a UF tinha na versão anterior, porque ele não está nos arquivos. Aqui, por enumeração, quem lê
    conhece os totais das UFs e do Brasil nas duas versões."""
    pais, conferidas = {SANTOS: 9, BORA: 2, SP: 11, ASSU: 6, NATAL: 8, SEM_RN: 3, RECIFE: 12, NORONHA: 7, DF: 10}, 0
    for semente in range(20):
        sorteio, depois = random.Random(semente), dict(pais)
        for c in sorteio.sample(sorted(pais), 2):
            depois[c] = max(0, depois[c] + sorteio.choice([-3, -2, -1, 1, 2, 3, 5]))
        antes = antes_de(pais, {c: UFS[c] for c in pais})
        try:
            publicado = proteger(depois, antes, {c: UFS[c] for c in pais})
        except (ErroDeDeducao, ErroDeVersoes):
            continue
        conferidas += 1
        a, b = possiveis(antes.valores, pais), possiveis(publicado, depois)
        for c in pais:
            diferencas = {y - x for x in a[c] for y in b[c]}
            assert depois[c] in b[c] and pais[c] in a[c]
            if UFS[c] not in versoes.margem_publica(publicado, UFS):
                assert not (len(b[c]) == 1 and 1 <= min(b[c]) < 5) and not (len(diferencas) == 1 and 1 <= abs(min(diferencas)) < 5), (semente, c)
    assert conferidas >= 10


def test_tres_versoes_ficam_fora_do_que_se_demonstra():
    """70, 80 e 72: cada par vizinho muda 5 ou mais e passa. A primeira com a terceira entrega 2, e ninguém as comparou."""
    um, dois, tres = PAIS, PAIS | {NATAL: 80}, PAIS | {NATAL: 72}
    primeira_ = antes_de(um)
    segunda = sim_sinasc_versoes.AnoNoAr(proteger(dois, primeira_), sum(dois.values()), "", {})
    terceira = proteger(tres, segunda)
    assert vazamentos(primeira_.valores, um, segunda.valores, dois, UFS) == vazamentos(segunda.valores, dois, terceira, tres, UFS) == set()
    assert (NATAL, True) in vazamentos(primeira_.valores, um, terceira, tres, UFS)
    assert any("três ou mais" in t for t in REAIS["versoes"]["nao_demonstrado"])


@pytest.mark.parametrize("contagem, medida, limite", [
    # Uma cidade com 10% das vítimas muda em 2: escondê-la passa dos 5% do valor.
    ({"3500001": 1002}, "pct_valor_oculto", 5), ({f"35{i:05d}": 8 for i in range(2, 32)}, "pct_celulas_ocultas", 50)])
def test_criterio_de_publicacao_do_catalogo_vale_depois_da_comparacao(contagem, medida, limite):
    pais = {"3500001": 1000, "3300001": 9000, "3300002": 7, "3300003": 7} | {f"35{i:05d}": 6 for i in range(2, 32)}
    ufs, sup = {c: {"35": "SP", "33": "RJ"}[c[:2]] for c in pais}, REAIS["supressao"]
    assert sup["criterio_publicacao"] == {"valor_oculto_pct_max": 5, "celulas_ocultas_pct_max": 50}
    antes = antes_de(pais, ufs)
    assert proteger(pais, antes, ufs, REAIS) == pais
    with pytest.raises(ErroDeDeducao, match=rf"{medida} de [0-9.]+, acima de {limite}"):
        versoes.suprimir("x", pais | contagem, ufs, REAIS, antes, "x")


def duas_ufs(sp, rj_menores, total):
    """Cinco municípios em cada UF, e o primeiro do Rio de Janeiro com o que falta para o total do país."""
    pais = {f"35{i:05d}": n for i, n in enumerate(sp, 1)} | {f"33{i:05d}": n for i, n in enumerate((total - sum(sp) - sum(rj_menores), *rj_menores), 1)}
    return pais, {c: {"35": "SP", "33": "RJ"}[c[:2]] for c in pais}


@pytest.mark.parametrize("total, passa", [(999_999, False), (1_000_000, True), (1_000_001, True)])
def test_o_arredondamento_nao_faz_caber_na_supressao_com_a_versao_anterior(total, passa):
    """A primeira cidade de São Paulo muda em 2 e some, e com ela vão 50.000 vítimas: 5,000005% de 999.999, que arredondado é 5,0%."""
    pais, ufs = duas_ufs([49_982, 6, 14_000, 17_000, 26_000], [6, 6, 14_000, 14_017], total)
    antes = antes_de(pais | {"3500001": 49_980}, ufs)
    if passa:
        publicado = proteger(pais, antes, ufs, REAIS)
        assert sum(pais[c] for c, v in publicado.items() if v is None) == 50_000
        return
    with pytest.raises(ErroDeDeducao, match="valor_oculto_pct_max.*sem arredondar"):
        versoes.suprimir("x", pais, ufs, REAIS, antes, "x")


@pytest.mark.parametrize("total, passa", [(999_999, False), (1_000_000, True), (1_000_001, True)])
def test_o_arredondamento_nao_faz_caber_na_primeira_supressao(total, passa):
    pais, ufs = duas_ufs([3, 49_997, 60_000, 70_000, 80_000], [70_000, 71_000, 72_000, 73_000], total)
    if passa:
        publicado, _ = sinesp.suprimir(pais, ufs, REAIS, "x")
        assert sum(pais[c] for c, v in publicado.items() if v is None) == 50_000
        return
    with pytest.raises(ErroDeDeducao, match="valor_oculto_pct_max.*sem arredondar.*percentual mostrado é arredondado") as erro:
        sinesp.suprimir(pais, ufs, REAIS, "x")
    assert "50000" not in str(erro.value) and "999999" not in str(erro.value)


@pytest.mark.parametrize("limite, passa", [(33.33, False), (33.34, True)])
def test_o_limite_de_celulas_e_o_do_catalogo_e_nao_arredonda(limite, passa):
    """Duas ocultas em seis são 33,333...%, que arredondado é 33,33%."""
    pais, regras = {"3500001": 3, "3500002": 10, "3500003": 20, "3300001": 30, "3300002": 40, "3300003": 50}, copy.deepcopy(REGRAS)
    regras["supressao"]["criterio_publicacao"]["celulas_ocultas_pct_max"] = limite
    ufs = {c: {"35": "SP", "33": "RJ"}[c[:2]] for c in pais}
    for suprimir in (lambda: sinesp.suprimir(pais, ufs, regras, "x"), lambda: versoes.suprimir("x", pais, ufs, regras, antes_de(pais, ufs), "x")):
        if passa:
            assert list(suprimir()[0].values()).count(None) == 2
            continue
        with pytest.raises(ErroDeDeducao, match="celulas_ocultas_pct_max.*sem arredondar"):
            suprimir()


def test_o_arredondamento_para_cima_nao_recusa_o_que_cabe():
    """Duas ocultas em três são 66,666...%, que cabem em 66,667% e, arredondados, viram 66,67%."""
    pais, regras = {"3500001": 3, "3500002": 10, "3300001": 30}, copy.deepcopy(REGRAS)
    regras["supressao"]["criterio_publicacao"]["celulas_ocultas_pct_max"] = 66.667
    ufs = {"3500001": "SP", "3500002": "SP", "3300001": "RJ"}
    for publicado, situacao, *_ in (sinesp.suprimir(pais, ufs, regras, "x"), versoes.suprimir("x", pais, ufs, regras, antes_de(pais, ufs), "x")):
        assert publicado == {"3500001": None, "3500002": None, "3300001": 30} and situacao["pct_celulas_ocultas"] == 66.67


def test_a_primeira_coleta_usa_o_criterio_sem_arredondar(tmp_path):
    """No país das planilhas, 48 das 548 vítimas ficam ocultas: 8,7591%, que arredondado é 8,759%."""
    regras = copy.deepcopy(REGRAS)
    regras["supressao"]["criterio_publicacao"]["valor_oculto_pct_max"] = 8.759
    with pytest.raises(ErroDeDeducao, match="homicidio_doloso.*valor_oculto_pct_max.*sem arredondar"):
        coletar(tmp_path, regras=regras)
    assert not (tmp_path / "nova").exists()


# --- Motor que não responde -----------------------------------------------------------------------------------


@pytest.mark.parametrize("motor", ["_por_intervalos", "_por_programacao_linear"])
def test_um_motor_sozinho_basta_para_recusar(motor, monkeypatch):
    antes, depois = antes_de(PAIS), PAIS | {SP: 82}
    sozinha, _ = sim_sinasc.suprimir(depois, UFS, REGRAS, "x")
    monkeypatch.setattr(educacao_versoes, motor, lambda j: educacao_versoes.Achado(0, 0, 0))
    with pytest.raises(ErroDeDeducao, match="deduziu contagem ou diferença"):
        versoes.atacar("x", sozinha, depois, UFS, antes, 5, "x")


@pytest.mark.parametrize("falha", [ImportError("scipy"), RuntimeError("7 em Borá"), ValueError("7"), AssertionError("7"), MemoryError()])
def test_motor_que_falha_recusa_e_nao_repete_o_que_ele_disse(falha, monkeypatch):
    def quebrar(*a, **k):
        raise falha
    antes = antes_de(PAIS)
    monkeypatch.setattr(deducao_lp, "atacar", quebrar)
    for chamar in (lambda: versoes.suprimir("x", PAIS, UFS, REGRAS, antes, "x"), lambda: versoes.atacar("x", antes.valores, PAIS, UFS, antes, 5, "x")):
        with pytest.raises(ErroDeDeducao, match="motor") as erro:
            chamar()
        assert "7" not in str(erro.value) and "Borá" not in str(erro.value)


def test_resposta_inconclusiva_conta_contra(monkeypatch):
    antes = antes_de(PAIS)
    monkeypatch.setattr(educacao_versoes, "_por_programacao_linear", lambda j: educacao_versoes.Achado(0, 0, 0, inconclusivas=1))
    for chamar in (lambda: versoes.suprimir("x", PAIS, UFS, REGRAS, antes, "x"), lambda: versoes.atacar("x", antes.valores, PAIS, UFS, antes, 5, "x")):
        with pytest.raises(ErroDeDeducao, match="não foi localizada"):
            chamar()


# --- Da planilha aos arquivos, com --no-ar --------------------------------------------------------------------


def revisar(*mudancas):
    """Cada mudança é (evento, nome na planilha, delta, ano), somada na linha de janeiro."""
    def mexer(ano, linhas):
        for evento, onde, delta, quando in mudancas:
            if ano == quando:
                dia = (date(ano, 1, 1) - date(1899, 12, 30)).days
                l = next(l for l in linhas if (l["evento"], l["municipio"], l["data_referencia"]) == (evento, onde, dia))
                for coluna in ("total",) if evento == MANDADO else ("masculino", "total_vitima"):
                    l[coluna] += delta
    return mexer


GERADAS = itertools.count(1)


def origem(tmp_path, mexer=None):
    """As planilhas de outra geração do ministério: a data de dentro delas muda, e com ela o SHA-256 de todas, ainda que os números não mudem."""
    n = next(GERADAS)
    return Fonte(tmp_path, mexer, criada=f"2027-01-17T{n // 3600:02}:{n // 60 % 60:02}:{n % 60:02}Z")


def coletar(tmp_path, mexer=None, nome="nova", no_ar=None, regras=REGRAS, municipios=MUNICIPIOS, agora=DEPOIS, fonte=None, **opcoes):
    return sinesp.coletar(municipios, tmp_path / nome, regras, fonte or origem(tmp_path, mexer), agora, no_ar=no_ar, **opcoes)


@pytest.fixture(scope="module")
def primeira(tmp_path_factory):
    pasta = tmp_path_factory.mktemp("primeira")
    fonte = Fonte(pasta)
    sinesp.coletar(MUNICIPIOS, pasta / "saida", REGRAS, fonte, AGORA)
    return pasta / "saida", fonte


@pytest.fixture
def anterior(tmp_path, primeira):
    return Path(shutil.copytree(primeira[0], tmp_path / "anterior"))


@pytest.fixture(scope="module")
def segunda(tmp_path_factory, primeira):
    """Uma versão que já foi comparada com a primeira, e traz o registro disso."""
    pasta = tmp_path_factory.mktemp("segunda")
    coletar(pasta, no_ar=primeira[0])
    return pasta / "nova"


def arquivos(pasta):
    return {p.name: p.read_bytes() for p in pasta.iterdir()}


def linhas_de(pasta, tabela, **filtro):
    return {l["codigo"]: l for l in pq.read_table(pasta / f"{tabela}.parquet").to_pylist() if all(l[c] == v for c, v in filtro.items())}


def test_primeiro_uso_sem_anterior_nao_muda_e_nao_diz_que_comparou(tmp_path):
    dito = []
    resumo = coletar(tmp_path, registrar=dito.append)
    assert "versoes" not in resumo and "versoes" not in json.loads((tmp_path / "nova" / "sinesp.json").read_text(encoding="utf-8"))
    assert [t for t in dito if "sem versão anterior" in t and "não foi feita" in t]


def test_primeira_coleta_nao_grava_resumo_que_a_seguinte_recusaria(tmp_path, primeira):
    """Os Parquets cabem no teto, e o sinesp.json, não."""
    tamanhos, regras = {n: len(b) for n, b in arquivos(primeira[0]).items()}, copy.deepcopy(REGRAS)
    resumo = tamanhos.pop("sinesp.json")
    regras["superficie"]["maximo_bytes_por_arquivo"] = max(tamanhos.values())
    assert resumo > max(tamanhos.values())
    with pytest.raises(sinesp.ErroDeContrato, match="sinesp.json com .* acima do limite"):
        coletar(tmp_path, regras=regras)
    assert not (tmp_path / "nova").exists()


BRASILIA = timezone(timedelta(hours=-3))


def test_horario_com_fuso_vira_utc_antes_de_comparar_e_de_gravar(tmp_path, anterior, primeira):
    """A anterior é das 12h UTC. Dez da manhã em Brasília são 13h UTC, depois dela; oito e meia são 11h30, antes."""
    with pytest.raises(ErroDeVersoes, match="coletada depois da candidata"):
        coletar(tmp_path, no_ar=anterior, fonte=nao_pedir, agora=datetime(2026, 12, 26, 8, 30, tzinfo=BRASILIA))
    resumo = coletar(tmp_path, no_ar=anterior, fonte=primeira[1], agora=datetime(2026, 12, 26, 10, tzinfo=BRASILIA))
    assert resumo["coletado_em"] == "2026-12-26T13:00:00Z" == json.loads((tmp_path / "nova" / "sinesp.json").read_text(encoding="utf-8"))["coletado_em"]
    # Onze da noite em Brasília já é o dia seguinte.
    assert sinesp.em_utc(datetime(2026, 12, 31, 23, tzinfo=BRASILIA)) == "2027-01-01T02:00:00Z" and sinesp.em_utc(AGORA) == "2026-12-26T12:00:00Z"


def test_horario_sem_fuso_e_recusado_antes_de_pedir_qualquer_coisa(tmp_path):
    with pytest.raises(ErroDeContrato, match="sem fuso"):
        coletar(tmp_path, fonte=nao_pedir, agora=datetime(2026, 12, 26, 12))
    assert not (tmp_path / "nova").exists()


def test_versao_identica_repete_os_parquets_e_registra_a_comparacao(tmp_path, anterior, primeira):
    guardada, dito = arquivos(anterior), []
    resumo = coletar(tmp_path, no_ar=anterior, fonte=primeira[1], registrar=dito.append)
    nova = arquivos(tmp_path / "nova")
    assert {n: nova[n] for n in ("vitimas.parquet", "mandados.parquet")} == {n: guardada[n] for n in ("vitimas.parquet", "mandados.parquet")}
    r = resumo["versoes"]
    assert r["no_ar"] == {"coletado_em": "2026-12-26T12:00:00Z", "sinesp_json_sha256": hashlib.sha256(guardada["sinesp.json"]).hexdigest()}
    assert r["ataque_conjunto"] == {n: {"2024-2025": ZERO} for n in VITIMAS} | {"mandados_cumpridos": {"2024": ZERO, "2025": ZERO}}
    assert r["margem_publica_ja_entrega"]["homicidio_doloso"] == {"2024-2025": ["DF", "MT", "PE"]} and r["nao_demonstrado"] == REAIS["versoes"]["nao_demonstrado"]
    assert r["cobertura_dos_mandados"] == {a: {"passaram_a_ter_dado": 0, "deixaram_de_ter_dado": 0, "outros_meses": 0} for a in ("2024", "2025")}
    assert [t for t in dito if "zero nos dois motores" in t and "duas versões" in t] and arquivos(anterior) == guardada


def test_colunas_revistas_ao_mesmo_tempo_se_protegem_cada_uma_por_si(tmp_path, anterior):
    guardada = arquivos(anterior)
    # São Paulo muda em duas colunas, uma por 2 e outra por 40. Natal, só nos mandados de 2024.
    regras = copy.deepcopy(REGRAS)
    regras["coleta"]["desvio_maximo_do_oficial_pct"] = 5
    resumo = coletar(tmp_path, revisar((HOMICIDIO, "SÃO PAULO", 2, 2025), (TENTATIVA, "SÃO PAULO", -3, 2024), (TRANSITO, "SÃO PAULO", 10, 2025), (MANDADO, "NATAL", 1, 2024)), no_ar=anterior, regras=regras)
    antes, v = linhas_de(anterior, "vitimas"), linhas_de(tmp_path / "nova", "vitimas")
    assert (v[SP]["homicidio_doloso"], v[SP]["tentativa_homicidio"], v[SP]["morte_transito"], v[SP]["morte_transito_rodovia_federal"]) == (None, None, 170, 160)
    assert {c: l["morte_transito_rodovia_federal"] for c, l in v.items()} == {c: l["morte_transito_rodovia_federal"] for c, l in antes.items()}
    assert (v[SP]["ano_inicial"], v[SP]["ano_final"]) == (2024, 2025) and list(v[SP]) == ["codigo", "ano_inicial", "ano_final", *VITIMAS]
    m = {a: linhas_de(tmp_path / "nova", "mandados", ano=a) for a in (2024, 2025)}
    assert m[2024][NATAL]["mandados_cumpridos"] is None and m[2025] == linhas_de(anterior, "mandados", ano=2025)
    assert all(q == ZERO for i in resumo["versoes"]["ataque_conjunto"].values() for q in i.values()) and arquivos(anterior) == guardada


def test_uma_coluna_que_nao_passa_recusa_a_candidata_inteira(tmp_path, anterior):
    regras = copy.deepcopy(REGRAS)
    regras["supressao"]["criterio_publicacao"] = {"valor_oculto_pct_max": 20, "celulas_ocultas_pct_max": 90}
    coletar(tmp_path, no_ar=anterior, regras=regras, nome="igual")
    with pytest.raises(ErroDeDeducao, match="tentativa_homicidio de 2024-2025.*pct_valor_oculto"):
        coletar(tmp_path, revisar((TENTATIVA, "SÃO PAULO", 2, 2025)), no_ar=anterior, regras=regras)
    assert not (tmp_path / "nova").exists()


def test_sem_municipio_e_brasilia_da_planilha_ao_resumo(tmp_path, anterior):
    """No DF, o que vem sem município é de Brasília; no RN, é uma célula, e só aparece em sinesp.json."""
    resumo = coletar(tmp_path, revisar((HOMICIDIO, "BRASÍLIA", 1, 2025), (TENTATIVA, "NÃO INFORMADO", -2, 2025)), no_ar=anterior)
    v, periodo = linhas_de(tmp_path / "nova", "vitimas"), lambda n: resumo["indicadores"][n]["periodos"]["2024-2025"]
    assert v[DF]["homicidio_doloso"] is None and v[DF]["tentativa_homicidio"] == linhas_de(anterior, "vitimas")[DF]["tentativa_homicidio"]
    assert periodo("homicidio_doloso")["sem_municipio"] == {"RN": None} == periodo("tentativa_homicidio")["sem_municipio"]
    assert not [c for c in v if c.endswith("00000")] and NOVO not in v


def test_uf_sem_detalhe_o_periodo_inteiro_pode_ter_vitimas_sem_municipio(tmp_path):
    """No Rio Grande do Norte, nenhum município tem detalhe em mês nenhum, e as 6 vítimas por ano que vieram sem município continuam contadas."""
    def mexer(ano, linhas):
        for l in linhas:
            if l["evento"] == HOMICIDIO and l["uf"] == "RN":
                if l["municipio"] != "NÃO INFORMADO":
                    l.update(dict.fromkeys(("feminino", "masculino", "nao_informado")) | {"total_vitima": 0})
                elif l["total_vitima"]:
                    l.update(masculino=6, total_vitima=6)
    regras = copy.deepcopy(REGRAS)
    regras["coleta"]["maximo_meses_da_uf_em_branco"] = 12
    regras["indicadores"]["homicidio_doloso"]["oficial"] = {"fonte": "Outra edição", "brasil": {2024: 229, 2025: 229}}
    resumo = coletar(tmp_path, mexer, regras=regras)
    assert homicidio(resumo)["uf_inteira_sem_detalhe_e_total_zero"] == {"2024": {"RN": 12}, "2025": {"RN": 12}} and periodo(resumo)["sem_municipio"] == {"RN": 12}
    assert versoes.ler_pasta(tmp_path / "nova", regras).colunas["homicidio_doloso", "2024-2025"].valores[NATAL] == 0


def test_sem_dado_oculta_zero_parcial_e_fora_da_origem_nao_se_confundem(tmp_path, anterior):
    def mexer(ano, l):
        if ano == 2025:
            em_branco(l, MANDADO, "SP", range(1, 13), {"SANTOS"})
            em_branco(l, MANDADO, "SP", [3, 4], {"SÃO PAULO"})
    regras = copy.deepcopy(REGRAS)
    regras["indicadores"]["mandados_cumpridos"]["oficial"] = {"fonte": "Outra edição", "brasil": {2024: REGRAS["indicadores"]["mandados_cumpridos"]["oficial"]["brasil"][2024]}}
    resumo = coletar(tmp_path, mexer, no_ar=anterior, regras=regras, nome="b")
    m = {c: (l["mandados_cumpridos"], l["meses_sem_dado"]) for c, l in linhas_de(tmp_path / "b", "mandados", ano=2025).items()}
    assert m[SANTOS] == (None, 12) and m[SP] == (80, 2) and m[BORA] == (None, 0) and m[NORONHA] == (0, 0) and NOVO not in m
    assert resumo["versoes"]["cobertura_dos_mandados"]["2025"] == {"passaram_a_ter_dado": 0, "deixaram_de_ter_dado": 1, "outros_meses": 1}
    lida = versoes.ler_pasta(tmp_path / "b", regras)
    # Falta de dado não é zero nem oculta: não está entre os valores.
    assert SANTOS not in lida.colunas["mandados_cumpridos", "2025"].valores and lida.colunas["mandados_cumpridos", "2024"].valores[SANTOS] == 30
    assert lida.meses[2025][SANTOS] == 12 and lida.meses[2025][SP] == 2 and NOVO in lida.fora
    # O caminho de volta: o ano que não tinha dado passa a ter, e o que era parcial se completa com 2.
    volta = coletar(tmp_path, revisar((MANDADO, "SÃO PAULO", 2, 2025)), no_ar=tmp_path / "b", regras=regras, nome="c")
    m = {c: (l["mandados_cumpridos"], l["meses_sem_dado"]) for c, l in linhas_de(tmp_path / "c", "mandados", ano=2025).items()}
    assert m[SANTOS] == (30, 0) and m[SP] == (None, 0)
    assert volta["versoes"]["cobertura_dos_mandados"]["2025"] == {"passaram_a_ter_dado": 1, "deixaram_de_ter_dado": 0, "outros_meses": 1}


def test_relatorio_e_mensagens_nao_dizem_o_que_mudou(tmp_path, anterior):
    dito = []
    resumo = coletar(tmp_path, revisar((HOMICIDIO, "SÃO PAULO", 3, 2025)), no_ar=anterior, registrar=dito.append)
    assert set(resumo["versoes"]) == {"no_ar", "ataque_conjunto", "margem_publica_ja_entrega", "cobertura_dos_mandados", "nao_demonstrado"}
    texto = json.dumps(resumo["versoes"], ensure_ascii=False) + "\n".join(dito)
    assert not [c for c, (_, nome) in MUNICIPIOS.items() if c in texto or (c != DF and nome in texto)]
    for motivo in ("herdad", "forçad", "mudou de 1", "primária", "complementar"):
        assert motivo not in texto


def test_a_saida_serializada_e_que_e_atacada(tmp_path, anterior, monkeypatch):
    """A supressão acerta, e a gravação troca uma célula: quem barra é a leitura do que iria para o disco."""
    original = pq.write_table

    def trocar(celulas):
        def gravar(tabela, *a, **k):
            if "homicidio_doloso" in tabela.schema.names:
                j, novos = tabela.schema.names.index("homicidio_doloso"), dict(zip(tabela["codigo"].to_pylist(), tabela["homicidio_doloso"].to_pylist())) | celulas
                valores = [novos[c] for c in tabela["codigo"].to_pylist()]
                tabela = tabela.set_column(j, "homicidio_doloso", pa.array(valores, pa.int32()))
            return original(tabela, *a, **k)
        return gravar
    # São Paulo de volta, com o valor certo; Borá à vista; uma nula a mais; e dois valores errados que mantêm todas as somas.
    for celulas, mensagem in (({SP: 162}, "a supressão declarada não é a dos arquivos"), ({BORA: 2}, "mostra contagem de 1 a 4"), ({SANTOS: None}, "a supressão declarada não é a dos arquivos"),
                              ({SANTOS: 50, NATAL: 90}, "valor que não é o contado")):
        with monkeypatch.context() as m:
            m.setattr(versoes, "conferir_tabelas", lambda *a: None)
            m.setattr(sinesp.pq, "write_table", trocar(celulas))
            with pytest.raises((ErroDeDeducao, ErroDeVersoes), match=mensagem):
                coletar(tmp_path, revisar((HOMICIDIO, "SÃO PAULO", 2, 2025)), no_ar=anterior)
    assert not (tmp_path / "nova").exists()


def test_o_par_e_atacado_de_novo_depois_de_serializar(tmp_path, anterior, monkeypatch):
    """Com a supressão entre versões desligada, cada coluna passa sozinha, e a conferência final recusa."""
    def so_uma(nome, contagem, ufs, regras, antes, onde):
        return *sim_sinasc.suprimir(contagem, ufs, regras, onde), dict(ZERO)
    monkeypatch.setattr(versoes, "suprimir", so_uma)
    with pytest.raises(ErroDeDeducao, match="homicidio_doloso de 2024-2025.*deduziu contagem ou diferença"):
        coletar(tmp_path, revisar((HOMICIDIO, "SÃO PAULO", 2, 2025)), no_ar=anterior)
    assert not (tmp_path / "nova").exists()


@pytest.mark.parametrize("valores, brasil, passa", [
    ({"a": None, "b": 285_000}, 300_000, False), ({"a": None, "b": 284_999}, 300_000, True), ({c: None for c in range(20_000)} | {-c: 1000 for c in range(1, 20_001)}, 20_020_000, False),
    ({c: None for c in range(20_001)} | {-c: 1000 for c in range(1, 20_001)}, 20_020_001, True)])
def test_o_arredondamento_nao_faz_caber_no_criterio(valores, brasil, passa):
    """15.001 de 300.000 é 5,0003%, e 20.001 de 40.001 é 50,001%: arredondados, os dois virariam o próprio limite."""
    assert versoes.passa_do_criterio(sim_sinasc_versoes.AnoNoAr(valores, brasil, "", {}), REAIS["supressao"]["criterio_publicacao"]) is passa


@pytest.mark.parametrize("limite", ["valor_oculto_pct_max", "celulas_ocultas_pct_max"])
def test_criterio_e_medido_de_novo_nos_bytes_gravados(anterior, limite):
    regras = copy.deepcopy(REGRAS)
    regras["supressao"]["criterio_publicacao"][limite] = 1
    lida = versoes.ler_pasta(anterior, regras)
    with pytest.raises(ErroDeDeducao, match="na saída serializada: passa do critério"):
        versoes.conferir_pronta(arquivos(anterior), lida, dict.fromkeys(lida.colunas, {}), lida.meses, {}, regras)


def test_motor_que_falha_no_comando_nao_grava_nada(tmp_path, anterior, monkeypatch):
    def quebrar(*a, **k):
        raise RuntimeError("não parou")
    monkeypatch.setattr(educacao_versoes, "_por_programacao_linear", quebrar)
    with pytest.raises(ErroDeDeducao, match="motor"):
        coletar(tmp_path, no_ar=anterior)
    assert not (tmp_path / "nova").exists()


# --- A versão anterior e o que não se compara -----------------------------------------------------------------


def editar(pasta, mudar_resumo=lambda r: None, tabela=None, mexer=None):
    """Muda o resumo e, se pedido, um Parquet, com linhas, tamanho e SHA-256 refeitos: só o conteúdo fica errado."""
    resumo = json.loads((pasta / "sinesp.json").read_text(encoding="utf-8"))
    if tabela:
        arquivo = pasta / f"{tabela}.parquet"
        lida = mexer(pq.read_table(arquivo))
        pq.write_table(lida, arquivo, compression="NONE")
        bruto = arquivo.read_bytes()
        resumo["arquivos"][arquivo.name] = {"linhas": lida.num_rows, "bytes": len(bruto), "sha256": hashlib.sha256(bruto).hexdigest()}
    mudar_resumo(resumo)
    (pasta / "sinesp.json").write_text(json.dumps(resumo, ensure_ascii=False), encoding="utf-8")


def celula(codigo, nome, valor, **filtro):
    def mexer(t):
        linhas = t.to_pylist()
        for l in linhas:
            if l["codigo"] == codigo and all(l[c] == v for c, v in filtro.items()):
                l[nome] = valor
        return pa.Table.from_pylist(linhas, schema=t.schema)
    return mexer


def trocar_coluna(nome, valores, tipo):
    return lambda t: t.set_column(t.schema.names.index(nome), nome, pa.array(valores(t[nome].to_pylist()), tipo))


homicidio = lambda r: r["indicadores"]["homicidio_doloso"]
periodo = lambda r: homicidio(r)["periodos"]["2024-2025"]
MANDADOS = "mandados_cumpridos"


@pytest.mark.parametrize("resumo, mensagem", [
    (lambda r: r["supressao"].update(k=3), "k = 3, e as regras de agora têm k = 5"),
    (lambda r: r["supressao"].update(aplica=False), "foi calculada"),
    (lambda r: r["supressao"].update(motores=["intervalos"]), "motores ou os totais supostos conhecidos"),
    (lambda r: r["supressao"].update(margens_supostas_conhecidas=["uf"]), "motores ou os totais supostos conhecidos"),
    (lambda r: r["base"].update(id="ms_cnes"), "não é uma versão do SINESP"),
    (lambda r: r.pop("ressalvas"), "as chaves de sinesp.json"),
    (lambda r: r.update(anotacao=1), "as chaves de sinesp.json"),
    (lambda r: r.update(versoes=[]), "as chaves de sinesp.json"),
    (lambda r: r.update(coletado_em="26/12/2026"), "coletado_em"),
    (lambda r: r.update(coletado_em="2027-06-01T00:00:00Z"), "coletada depois da candidata"),
    (lambda r: r["arquivos"].pop("vitimas.parquet"), "os arquivos não são"),
    (lambda r: r["arquivos"]["vitimas.parquet"].update(sha256="0" * 64), "vitimas.parquet: não confere com o SHA-256"),
    (lambda r: r["arquivos"]["vitimas.parquet"].update(bytes=1), "vitimas.parquet: não confere com o SHA-256"),
    (lambda r: r["arquivos"]["mandados.parquet"].update(linhas=1), "mandados.parquet: não confere com o SHA-256"),
    (lambda r: r["tabelas"]["vitimas"].update(chave=["codigo", "ano"]), "tabelas ou indicadores"),
    (lambda r: r["indicadores"].pop("morte_transito"), "tabelas ou indicadores"),
    (lambda r: homicidio(r).update(evento="Feminicídio"), "tabelas ou indicadores"),
    (lambda r: homicidio(r).update(periodos={"2023-2024": periodo(r)}), "homicidio_doloso: o período não é o do catálogo, que é fixo"),
    (lambda r: homicidio(r)["periodos"].update({"2023-2024": periodo(r)}), "homicidio_doloso: o período não é o do catálogo, que é fixo"),
    (lambda r: r["indicadores"][MANDADOS]["periodos"].pop("2024"), "mandados_cumpridos: o período não é o do catálogo, que é fixo"),
    (lambda r: homicidio(r)["brasil_por_ano"].pop("2024"), "homicidio_doloso: o período não é o do catálogo, que é fixo"),
    (lambda r: r["fontes"].pop("2024"), "fontes"),
    (lambda r: r["fontes"]["2024"].update(sha256=None), "fontes"),
    (lambda r: r["fontes"]["2024"].update(sha256="z" * 64), "fontes"),
    (lambda r: r["fontes"]["2024"].update(sha256=r["fontes"]["2024"]["sha256"].upper()), "fontes"),
    (lambda r: periodo(r).update(brasil=periodo(r)["brasil"] + 1), "o total do Brasil não fecha"),
    (lambda r: periodo(r).update(brasil=str(periodo(r)["brasil"])), "o total do Brasil não fecha"),
    (lambda r: homicidio(r)["brasil_por_ano"].update({"2024": 1}), "o total do Brasil não fecha"),
    (lambda r: homicidio(r)["oficial"]["anos"]["2024"].update(planilha=1), "o total do Brasil não fecha"),
    (lambda r: periodo(r)["supressao"].update(celulas_ocultas=1), "a supressão declarada não é a dos arquivos"),
    (lambda r: periodo(r)["supressao"].update(pct_valor_oculto=0.0), "a supressão declarada não é a dos arquivos"),
    (lambda r: periodo(r)["supressao"]["motores"]["programacao_linear"].update(rodou=False), "não passou no teste de dedução"),
    (lambda r: periodo(r)["ataque_ao_arquivo_pronto"].update(intervalos=1), "não passou no teste de dedução"),
    (lambda r: periodo(r).update(sem_municipio={"RN": 3}), "mostra contagem de 1 a 4"),
    (lambda r: periodo(r).update(sem_municipio={"RN": None, "DF": None}), "sem_municipio"),
    (lambda r: periodo(r).update(sem_municipio={"RN": None, "SP": 0}), "sem_municipio"),
    (lambda r: periodo(r).update(sem_municipio={}), "a supressão declarada não é a dos arquivos"),
    (lambda r: r["indicadores"][MANDADOS]["municipios_sem_dado"]["2024"].update(parte_do_ano=1), "meses sem dado"),
    (lambda r: r["correspondencia"].update(municipios=9), "correspondencia"),
    (lambda r: r["correspondencia"].update(fora_da_origem={SP: "x"}), "correspondencia"),
    (lambda r: r["correspondencia"].update(fora_da_origem={}), "correspondencia"),
    (lambda r: r["correspondencia"]["fora_da_origem"].update({"3552205": "x"}), "correspondencia"),
    (lambda r: r["correspondencia"].update(fora_da_origem=[NOVO]), "correspondencia"),
    (lambda r: r.update(coletado_em="2026-12-26T9:00:00Z"), "coletado_em"),
    (lambda r: r.update(indicadores=[]), r"não é uma saída de pipeline.sinesp"),
    (lambda r: periodo(r).update(supressao=None), r"não é uma saída de pipeline.sinesp"),
])
def test_resumo_incoerente_e_recusado_antes_de_pedir_qualquer_coisa(tmp_path, anterior, resumo, mensagem):
    editar(anterior, resumo)
    recusada_sem_pedir(tmp_path, anterior, mensagem)


oficial = lambda r: homicidio(r)["oficial"]
motores = lambda r: periodo(r)["supressao"]["motores"]
vitimas = lambda r: r["arquivos"]["vitimas.parquet"]
NAN, INF, LIVRE = float("nan"), float("inf"), "TEXTO-LIVRE-123"


@pytest.mark.parametrize("resumo, mensagem", [
    # O que a versão diz de si, e do que o catálogo mandava.
    (lambda r: r["publicacao"].update(site=True), "publicacao"),
    (lambda r: r["publicacao"].update(site=0), "publicacao"),
    (lambda r: r["publicacao"].update({LIVRE: False}), "publicacao"),
    (lambda r: r.update(catalogo=LIVRE), "catalogo"),
    (lambda r: r["base"].pop("licenca"), "base"),
    (lambda r: r["base"]["licenca"].update(atribuicao=None), "base"),
    (lambda r: r["base"].update(orgao=" "), "base"),
    (lambda r: r.update(ressalvas=[]), "ressalvas"),
    (lambda r: r.update(ressalvas=[1]), "ressalvas"),
    (lambda r: r["supressao"].update(k=LIVRE), "supressao"),
    (lambda r: r["supressao"].update(k=5.0), "supressao"),
    (lambda r: r["supressao"].update({LIVRE: 1}), "supressao"),
    (lambda r: r["supressao"].update(regra=1), "supressao"),
    *[(lambda r, c=c, v=v: r["supressao"]["criterio_publicacao"].update({c: v}), "critério de publicação")
      for c in ("valor_oculto_pct_max", "celulas_ocultas_pct_max") for v in (1000, -1, 100.5, True, None, LIVRE)],
    (lambda r: r["supressao"]["criterio_publicacao"].pop("valor_oculto_pct_max"), "critério de publicação"),
    (lambda r: r["supressao"]["criterio_publicacao"].update(valor_oculto_pct_max=1), "homicidio_doloso de 2024-2025: passa do critério que ela mesma declara"),
    (lambda r: r["tabelas"]["vitimas"].update(rotulo=""), "tabelas ou indicadores"),
    (lambda r: r["tabelas"]["vitimas"].update({LIVRE: 1}), "tabelas ou indicadores"),
    (lambda r: homicidio(r).update({LIVRE: 1}), "tabelas ou indicadores"),
    (lambda r: homicidio(r).update(rotulo=None), "tabelas ou indicadores"),
    # Os totais do país e a conferência com a outra publicação.
    (lambda r: oficial(r).update(anos={}), "homicidio_doloso: a conferência oficial"),
    (lambda r: oficial(r).update(fonte=""), "homicidio_doloso: a conferência oficial"),
    (lambda r: oficial(r)["anos"].update({"2019": oficial(r)["anos"]["2024"]}), "homicidio_doloso: a conferência oficial"),
    (lambda r: oficial(r)["anos"].pop("2025"), "homicidio_doloso: a conferência oficial"),
    (lambda r: oficial(r)["anos"]["2024"].update(publicado=0), "homicidio_doloso: a conferência oficial"),
    (lambda r: oficial(r)["anos"]["2024"].update(publicado=270, desvio_pct=1.481), "homicidio_doloso: a conferência oficial"),
    (lambda r: (oficial(r).update(fonte="Outra"), oficial(r)["anos"]["2024"].update(publicado=100, desvio_pct=174.0)), "homicidio_doloso: a conferência oficial"),
    (lambda r: oficial(r)["anos"]["2024"].update(desvio_pct=1.5), "homicidio_doloso: a conferência oficial"),
    (lambda r: oficial(r)["anos"]["2024"].update(desvio_pct=0), "homicidio_doloso: a conferência oficial"),
    (lambda r: oficial(r)["anos"]["2024"].update(desvio_pct=False), "homicidio_doloso: a conferência oficial"),
    (lambda r: oficial(r)["anos"]["2024"].update(planilha=274.0), "o total do Brasil não fecha"),
    (lambda r: homicidio(r)["brasil_por_ano"].update({"2024": 274.0}), "o total do Brasil não fecha"),
    (lambda r: periodo(r).update(brasil=548.0), "o total do Brasil não fecha"),
    (lambda r: homicidio(r).update(uf_inteira_sem_detalhe_e_total_zero={"2019": {"SP": 1}}), "uf_inteira_sem_detalhe"),
    (lambda r: homicidio(r).update(uf_inteira_sem_detalhe_e_total_zero={"2024": {"SP": 13}}), "uf_inteira_sem_detalhe"),
    (lambda r: homicidio(r).update(uf_inteira_sem_detalhe_e_total_zero={"2024": {"SP": True}}), "uf_inteira_sem_detalhe"),
    (lambda r: homicidio(r).update(uf_inteira_sem_detalhe_e_total_zero={"2024": {"AC": 1}}), "uf_inteira_sem_detalhe"),
    (lambda r: homicidio(r).update(uf_inteira_sem_detalhe_e_total_zero={"2024": {"SP": 12}, "2025": {"SP": 12}}), "homicidio_doloso: os municípios mostram mais vítimas do que cabe"),
    (lambda r: r["indicadores"][MANDADOS]["municipios_sem_dado"]["2024"].update(parte_do_ano=False), "meses sem dado"),
    # O resultado da supressão e dos motores.
    *[(lambda r, m=m, c=c, v=v: motores(r)[m].update({c: v}), "não passou no teste de dedução")
      for m, c in (("intervalos", "reveladas"), ("programacao_linear", "reveladas"), ("programacao_linear", "inconclusivas")) for v in (None, False, 0.0, "", 1)],
    (lambda r: motores(r)["programacao_linear"].pop("inconclusivas"), "não passou no teste de dedução"),
    (lambda r: motores(r)["intervalos"].update(rodou=1), "não passou no teste de dedução"),
    (lambda r: periodo(r)["ataque_ao_arquivo_pronto"].update(intervalos=False), "não passou no teste de dedução"),
    (lambda r: periodo(r)["ataque_ao_arquivo_pronto"].update(programacao_linear=0.0), "não passou no teste de dedução"),
    (lambda r: periodo(r)["supressao"].update(celulas_ocultas=4.0), "a supressão declarada não é a dos arquivos"),
    (lambda r: periodo(r)["supressao"].update(pct_celulas_ocultas=40), "a supressão declarada não é a dos arquivos"),
    (lambda r: periodo(r)["supressao"].update(rodadas_de_reforco=-1), "a supressão declarada não é a dos arquivos"),
    (lambda r: periodo(r)["supressao"].update({LIVRE: 1}), "a supressão declarada não é a dos arquivos"),
    (lambda r: periodo(r).update({LIVRE: 1}), "homicidio_doloso de 2024-2025"),
    # De onde veio, e o que foi gravado.
    (lambda r: r["correspondencia"].update(municipios=10.0), "correspondencia"),
    (lambda r: r["correspondencia"].update(pelo_nome=10), "correspondencia"),
    (lambda r: r["correspondencia"].update(nomes_diferentes={LIVRE: {"sinesp": "a", "ibge": "b"}}), "correspondencia"),
    (lambda r: r["correspondencia"]["fora_da_origem"].update({NOVO: None}), "correspondencia"),
    *[(lambda r, v=v: r["fontes"]["2024"].update(bytes=v), "fontes") for v in (0, -1, 1.0, True, None, LIVRE, sinesp.MAX_ARQUIVO + 1)],
    (lambda r: r["fontes"]["2024"].update(gerada_em=LIVRE), "fontes"),
    (lambda r: r["fontes"]["2024"].update(url=f"https://exemplo.invalid/{LIVRE}/bancovde-2024.xlsx"), "fontes"),
    (lambda r: r["fontes"]["2024"].update(url=r["fontes"]["2025"]["url"]), "fontes"),
    (lambda r: r["fontes"]["2024"].update({LIVRE: 1}), "fontes"),
    (lambda r: vitimas(r).update(linhas=10.0), "vitimas.parquet: não confere"),
    (lambda r: vitimas(r).update(bytes=float(vitimas(r)["bytes"])), "vitimas.parquet: não confere"),
    (lambda r: vitimas(r).update({LIVRE: 1}), "vitimas.parquet: não confere"),
    # Número que não é número, em qualquer lugar.
    (lambda r: r["fontes"]["2024"].update(bytes=NAN), "número que não é finito"),
    (lambda r: periodo(r)["supressao"].update(pct_valor_oculto=INF), "número que não é finito"),
    (lambda r: r["supressao"]["criterio_publicacao"].update(valor_oculto_pct_max=-INF), "número que não é finito"),
])
def test_metadado_ou_resultado_que_a_coleta_nao_gravaria_e_recusado(anterior, resumo, mensagem):
    editar(anterior, resumo)
    with pytest.raises(ErroDeVersoes, match=mensagem) as erro:
        versoes.ler_pasta(anterior, REGRAS)
    assert LIVRE not in str(erro.value)


def por_ano(um, dois, **brancos):
    """O país com `um` homicídios em 2024 e `dois` em 2025, conferido com outra publicação, e os meses sem detalhe de cada UF: SP=(12, 0)."""
    def mudar(r):
        homicidio(r)["brasil_por_ano"] = {"2024": um, "2025": dois}
        homicidio(r)["oficial"] = {"fonte": "Outra", "anos": {"2024": {"publicado": um, "planilha": um, "desvio_pct": 0.0}}}
        homicidio(r)["uf_inteira_sem_detalhe_e_total_zero"] = {a: x for i, a in enumerate(("2024", "2025")) if (x := {uf: m[i] for uf, m in brancos.items() if m[i]})}
    return mudar


@pytest.mark.parametrize("mudar, cabe", [
    # Em São Paulo, 220 à vista e duas nulas, que valem ao menos 1 cada. Sem detalhe em 2024, os 222 são de 2025.
    (por_ano(326, 222, SP=(12, 0)), True), (por_ano(327, 221, SP=(12, 0)), False), (por_ano(221, 327, SP=(0, 12)), False), (por_ano(221, 327, SP=(12, 0)), True),
    # Um mês com detalhe basta para o ano contar.
    (por_ano(327, 221, SP=(11, 0)), True),
    # Pernambuco mostra 100 e uma nula. Cada uma cabe sozinha em 2025, e as duas juntas, não.
    (por_ano(274, 274, SP=(12, 0)), True), (por_ano(274, 274, PE=(12, 0)), True), (por_ano(274, 274, SP=(12, 0), PE=(12, 0)), False), (por_ano(274, 274, SP=(12, 0), PE=(0, 12)), True),
    # O que vem sem município em Brasília soma nela, e não diz em que mês: ela fica de fora, com 46 e sem detalhe em ano nenhum.
    (por_ano(274, 274, DF=(12, 12)), True), (por_ano(326, 222, SP=(12, 0), DF=(12, 12)), True),
])
def test_o_que_os_municipios_mostram_cabe_nos_anos_em_que_a_uf_tem_detalhe(anterior, mudar, cabe):
    editar(anterior, mudar)
    if cabe:
        assert versoes.ler_pasta(anterior, REGRAS).codigos
        return
    with pytest.raises(ErroDeVersoes, match="homicidio_doloso: os municípios mostram mais vítimas do que cabe") as erro:
        versoes.ler_pasta(anterior, REGRAS)
    assert not [n for n in ("220", "221", "222", "274", "327") if n in str(erro.value).split("homicidio_doloso")[1]]


@pytest.mark.parametrize("de, para, mensagem", [
    ('"desvio_pct": 0.0', '"desvio_pct": 1e999', "número que não é finito"),
    ('"reveladas": 0', '"reveladas": -1e999', "número que não é finito"),
    ('"ressalvas": [', '"ressalvas": [' + "[" * 200_000, "não é uma saída de pipeline.sinesp"),
])
def test_json_que_estoura_e_recusado(anterior, de, para, mensagem):
    arquivo = anterior / "sinesp.json"
    texto = arquivo.read_text(encoding="utf-8")
    assert de in texto
    arquivo.write_text(texto.replace(de, para, 1), encoding="utf-8")
    with pytest.raises(ErroDeVersoes, match=mensagem):
        versoes.ler_pasta(anterior, REGRAS)


def test_texto_e_criterio_que_o_catalogo_mudou_desde_entao_nao_impedem_a_comparacao(anterior):
    """Resolver a licença, trocar um rótulo ou apertar o critério não pode deixar a versão que está no ar sem sucessora."""
    def mudar(r):
        r["base"]["licenca"] = {"id": "outra", "atribuicao": "Ministério"}
        r["tabelas"]["vitimas"]["rotulo"] = homicidio(r)["rotulo"] = "Outro"
        r["ressalvas"] = ["Outra"]
        r["supressao"]["criterio_publicacao"] = {"valor_oculto_pct_max": 60.5, "celulas_ocultas_pct_max": 70}
    editar(anterior, mudar)
    assert versoes.ler_pasta(anterior, REGRAS).codigos


def test_ano_que_a_mesma_publicacao_nao_tem_no_catalogo_e_recusado(anterior):
    """A versão anterior diz conferir 2025 com uma publicação que, no catálogo, só tem 2024. Com outra publicação, cada uma tem os seus anos."""
    regras = copy.deepcopy(REGRAS)
    regras["indicadores"]["homicidio_doloso"]["oficial"]["brasil"].pop(2025)
    with pytest.raises(ErroDeVersoes, match="homicidio_doloso: a conferência oficial"):
        versoes.ler_pasta(anterior, regras)
    regras["indicadores"]["homicidio_doloso"]["oficial"]["fonte"] = "Outra edição"
    assert versoes.ler_pasta(anterior, regras).codigos


@pytest.fixture
def etapas(monkeypatch):
    """O que foi aberto e o que foi lido na pasta da versão anterior, na ordem."""
    feitas = []
    for etapa in ("abrir", "ler"):
        original = getattr(pasta_presa.PastaPresa, etapa)
        monkeypatch.setattr(pasta_presa.PastaPresa, etapa, lambda p, nome, etapa=etapa, original=original: feitas.append((etapa, nome)) or original(p, nome))
    return feitas


@pytest.mark.parametrize("maior", [False, True])
def test_arquivo_trocado_depois_da_conferencia_nao_e_lido(tmp_path, anterior, monkeypatch, maior):
    """Entre a conferência da pasta e a abertura, o nome passa a levar a outro arquivo, do mesmo tamanho, ou o arquivo cresce."""
    alvo, fora, lidos, original = anterior / "vitimas.parquet", tmp_path / "fora", [], pasta_presa.PastaPresa.abrir
    shutil.copy(alvo, fora)

    def abrir(presa, nome):
        if nome == alvo.name and maior:
            with alvo.open("ab") as f:
                f.write(b" ")
        elif nome == alvo.name:
            os.replace(fora, alvo)
        return original(presa, nome)
    monkeypatch.setattr(pasta_presa.PastaPresa, "abrir", abrir)
    monkeypatch.setattr(os, "read", lambda *a: lidos.append(a))
    with pytest.raises(ErroDeVersoes, match="vitimas.parquet mudou durante a leitura"):
        versoes.ler_pasta(anterior, REGRAS)
    assert lidos == []


def test_tudo_e_identificado_e_aberto_antes_do_primeiro_byte(anterior, etapas):
    versoes.ler_pasta(anterior, REGRAS)
    assert [e for e, _ in etapas] == ["abrir"] * 3 + ["ler"] * 3 and {n for e, n in etapas if e == "ler"} == set(arquivos(anterior))
    # Nada ficou aberto: no Windows, um handle esquecido impediria isto.
    anterior.rename(anterior.with_name("outra"))


def test_pasta_da_anterior_que_e_link_e_recusada(tmp_path, anterior, etapas):
    recusada_sem_pedir(tmp_path, atalho(tmp_path / "atalho", anterior), "é um link")
    recusada_sem_pedir(tmp_path, anterior / "sinesp.json", "é um link, ou não é uma pasta")
    assert etapas == []


@pytest.mark.parametrize("nome", ["sinesp.json", "vitimas.parquet", "mandados.parquet"])
def test_arquivo_acima_do_teto_e_recusado_sem_ser_aberto(anterior, etapas, nome):
    regras = copy.deepcopy(REGRAS)
    regras["superficie"]["maximo_bytes_por_arquivo"] = 50_000
    with (anterior / nome).open("ab") as f:
        f.write(b" " * 50_000)
    with pytest.raises(ErroDeVersoes, match="acima do limite de 50000 bytes"):
        versoes.ler_pasta(anterior, regras)
    assert etapas == []


def test_tamanho_declarado_e_conferido_antes_de_ler_os_parquets(anterior, etapas):
    editar(anterior, lambda r: r["arquivos"]["mandados.parquet"].update(bytes=1))
    with pytest.raises(ErroDeVersoes, match="mandados.parquet: não confere"):
        versoes.ler_pasta(anterior, REGRAS)
    assert [n for e, n in etapas if e == "ler"] == ["sinesp.json"]


@pytest.mark.parametrize("vezes, declaradas", [(1, 11), (2000, 20_000)])
def test_linhas_sao_conferidas_antes_de_ler_a_tabela(anterior, monkeypatch, vezes, declaradas):
    """Um Parquet pequeno pode trazer milhões de linhas repetidas, e o rodapé dele diz quantas são."""
    editar(anterior, lambda r: vitimas(r).update(linhas=declaradas), "vitimas", lambda t: pa.concat_tables([t] * vezes))

    def ler(*a, **k):
        raise AssertionError("leu a tabela")
    monkeypatch.setattr(pq, "read_table", ler)
    monkeypatch.setattr(pq.ParquetFile, "read", ler)
    with pytest.raises(ErroDeVersoes, match="vitimas.parquet: não confere"):
        versoes.ler_pasta(anterior, REGRAS)


def nao_pedir(url, **opcoes):
    raise AssertionError(f"pediu {url}")


def recusada_sem_pedir(tmp_path, anterior, mensagem, **opcoes):
    with pytest.raises(ErroDeVersoes, match=mensagem) as erro:
        coletar(tmp_path, no_ar=anterior, fonte=nao_pedir, **opcoes)
    assert not (tmp_path / "nova").exists()
    return str(erro.value)


@pytest.mark.parametrize("tabela, mexer, mensagem", [
    ("vitimas", lambda t: pa.concat_tables([t, t.slice(0, 1)]), "vitimas com linha repetida"),
    ("mandados", lambda t: pa.concat_tables([t, t.slice(3, 1)]), "mandados com linha repetida"),
    ("vitimas", lambda t: t.slice(1), "as duas tabelas não têm os mesmos municípios"),
    ("mandados", lambda t: t.slice(1), "mandados sem município em algum ano"),
    ("vitimas", lambda t: t.slice(0, 0), "vitimas sem nenhuma linha"),
    ("vitimas", lambda t: t.append_column("idade", pa.array([1] * t.num_rows)), "vitimas com outras colunas ou outros tipos"),
    ("vitimas", lambda t: t.drop_columns(["morte_transito"]), "vitimas com outras colunas ou outros tipos"),
    ("vitimas", trocar_coluna("homicidio_doloso", list, pa.int64()), "vitimas com outras colunas ou outros tipos"),
    ("vitimas", trocar_coluna("homicidio_doloso", list, pa.float64()), "vitimas com outras colunas ou outros tipos"),
    ("mandados", trocar_coluna("meses_sem_dado", list, pa.int32()), "mandados com outras colunas ou outros tipos"),
    ("vitimas", trocar_coluna("codigo", lambda v: [c[:6] for c in v], pa.string()), "código de município"),
    ("vitimas", trocar_coluna("codigo", lambda v: ["3500000", *v[1:]], pa.string()), "código de município"),
    ("vitimas", trocar_coluna("codigo", lambda v: ["9900001", *v[1:]], pa.string()), "código de município"),
    ("vitimas", trocar_coluna("codigo", lambda v: [None, *v[1:]], pa.string()), "vitimas com nulo onde não cabe"),
    ("mandados", trocar_coluna("meses_sem_dado", lambda v: [None, *v[1:]], pa.int8()), "mandados com nulo onde não cabe"),
    ("vitimas", trocar_coluna("ano_inicial", lambda v: [2023] * len(v), pa.int16()), "vitimas: o período não é o do catálogo, que é fixo"),
    ("vitimas", trocar_coluna("ano_final", lambda v: [2026, *v[1:]], pa.int16()), "vitimas: o período não é o do catálogo, que é fixo"),
    ("mandados", trocar_coluna("ano", lambda v: [a + 1 for a in v], pa.int16()), "mandados: o período não é o do catálogo, que é fixo"),
    ("vitimas", celula(SP, "homicidio_doloso", 3), "mostra contagem de 1 a 4"),
    ("vitimas", celula(SP, "homicidio_doloso", -7), "valor negativo"),
    ("vitimas", celula(SP, "homicidio_doloso", 161), "a supressão declarada não é a dos arquivos"),
    ("vitimas", celula(SP, "homicidio_doloso", None), "a supressão declarada não é a dos arquivos"),
    ("vitimas", celula(BORA, "homicidio_doloso", 0), "a supressão declarada não é a dos arquivos"),
    ("mandados", celula(SP, "meses_sem_dado", 13, ano=2024), "meses sem dado"),
    ("mandados", celula(SP, "meses_sem_dado", 12, ano=2024), "meses sem dado"),
    ("mandados", celula(SP, "meses_sem_dado", 2, ano=2024), "meses sem dado"),
])
def test_tabela_incoerente_e_recusada_sem_dizer_o_municipio(tmp_path, anterior, tabela, mexer, mensagem):
    editar(anterior, tabela=tabela, mexer=mexer)
    lido = recusada_sem_pedir(tmp_path, anterior, mensagem)
    assert not [c for c in MUNICIPIOS if c in lido]


def test_oculta_marcada_como_falta_de_dado_e_recusada(tmp_path, anterior):
    """Nula com 12 meses sem dado é falta de dado. Marcar assim uma oculta a tiraria do ataque."""
    editar(anterior, lambda r: r["indicadores"][MANDADOS]["municipios_sem_dado"]["2024"].update(o_ano_inteiro=1), "mandados", celula(BORA, "meses_sem_dado", 12, ano=2024))
    recusada_sem_pedir(tmp_path, anterior, "a supressão declarada não é a dos arquivos")


@pytest.mark.parametrize("estragar, mensagem", [
    (lambda p: (p / "sinesp.json").unlink(), "não dá para saber"),
    (lambda p: shutil.rmtree(p), "não dá para saber"),
    (lambda p: (p / "sinesp.json").write_text("{"), "JSONDecodeError"),
    (lambda p: (p / "sinesp.json").write_text("[]"), "não é uma saída de pipeline.sinesp"),
    (lambda p: (p / "mandados.parquet").unlink(), "os arquivos não são"),
    (lambda p: (p / "contagens.parquet").write_bytes(b"x"), "os arquivos não são"),
    (lambda p: (p / "sinesp.json").write_text((p / "sinesp.json").read_text(encoding="utf-8").replace('"coletado_em"', '"base": {}, "coletado_em"', 1), encoding="utf-8"), "chave repetida"),
])
def test_pasta_estragada_para(tmp_path, anterior, estragar, mensagem):
    estragar(anterior)
    recusada_sem_pedir(tmp_path, anterior, mensagem)


def test_parquet_ilegivel_com_o_resumo_certo_para(tmp_path, anterior):
    lixo = b"PAR1" + b"\0" * 40 + b"PAR1"
    (anterior / "vitimas.parquet").write_bytes(lixo)
    editar(anterior, lambda r: r["arquivos"].update({"vitimas.parquet": {"linhas": 10, "bytes": len(lixo), "sha256": hashlib.sha256(lixo).hexdigest()}}))
    recusada_sem_pedir(tmp_path, anterior, "não é uma saída de pipeline.sinesp")


def test_municipio_que_some_ou_aparece_nao_vira_intersecao(tmp_path, anterior):
    sem_natal = {c: m for c, m in MUNICIPIOS.items() if c != NATAL}
    assert "1 a menos" in recusada_sem_pedir(tmp_path, anterior, "não têm os mesmos municípios", municipios=sem_natal)
    a_mais = MUNICIPIOS | {"3552205": ("SP", "Sorocaba")}
    assert "1 a mais" in recusada_sem_pedir(tmp_path, anterior, "não têm os mesmos municípios", municipios=a_mais)
    # O que estava fora da origem e passa a ser esperado também muda a lista.
    dentro = copy.deepcopy(REGRAS)
    dentro["fora_da_origem"] = {}
    recusada_sem_pedir(tmp_path, anterior, "correspondencia", regras=dentro)


def test_periodo_que_anda_e_recusado(tmp_path, anterior):
    regras = copy.deepcopy(REGRAS)
    regras["coleta"] |= {"anos": [2025, 2026], "ano_aberto": 2027}
    recusada_sem_pedir(tmp_path, anterior, "o período não é o do catálogo, que é fixo", regras=regras)
    assert REAIS["coleta"]["anos"] == [2021, 2022, 2023, 2024, 2025]


def test_mesma_planilha_com_outro_valor_nao_e_a_mesma_origem(tmp_path, anterior, primeira):
    """O SHA-256 da planilha é público. Se ele não mudou, as contagens também não podem ter mudado."""
    def mover(t):
        linhas = {l["codigo"]: l for l in t.to_pylist()}
        linhas[SP]["homicidio_doloso"] += 10
        linhas[SANTOS]["homicidio_doloso"] -= 10
        return pa.Table.from_pylist(list(linhas.values()), schema=t.schema)
    editar(anterior, tabela="vitimas", mexer=mover)
    with pytest.raises(ErroDeVersoes, match="mesma planilha.*homicidio_doloso|homicidio_doloso.*mesma planilha"):
        coletar(tmp_path, no_ar=anterior, fonte=primeira[1])
    assert not (tmp_path / "nova").exists()


def outros_anos(r):
    homicidio(r)["brasil_por_ano"] = {"2024": 273, "2025": 275}
    oficial(r)["anos"] = {"2024": {"publicado": 274, "planilha": 273, "desvio_pct": -0.365}, "2025": {"publicado": 274, "planilha": 275, "desvio_pct": 0.365}}


@pytest.mark.parametrize("mudar", [outros_anos, lambda r: homicidio(r).update(uf_inteira_sem_detalhe_e_total_zero={"2024": {"SP": 1}}), lambda r: r["fontes"]["2024"].update(bytes=1), lambda r: r["fontes"]["2024"].update(gerada_em="2020-01-01T00:00:00Z")])
def test_mesma_planilha_com_outro_total_no_ano_ou_outra_ficha_e_recusada(tmp_path, anterior, primeira, mudar):
    """O total do período e os municípios continuam certos: só o ano, os meses sem detalhe, o tamanho ou a data denunciam."""
    editar(anterior, mudar)
    with pytest.raises(ErroDeVersoes, match="mesma planilha"):
        coletar(tmp_path, no_ar=anterior, fonte=primeira[1])
    assert not (tmp_path / "nova").exists()


def test_so_parte_das_planilhas_igual_e_recusada(tmp_path, anterior, primeira):
    """O SHA-256 diz que 2024 não mudou. Então a mudança de cada município é só de 2025, e o total da UF nesse ano, que é público, a limita: um
    lugar que tinha zero e aparece nulo, numa UF com uma vítima em 2025, tem 1. O ataque não conhece os totais por ano, e a candidata não passa."""
    fonte, planilha = origem(tmp_path, revisar((HOMICIDIO, "FERNANDO DE NORONHA", 1, 2025))), REAIS["coleta"]["planilha"].format(ano=2024)
    fonte.corpos[planilha] = primeira[1].corpos[planilha]
    with pytest.raises(ErroDeVersoes, match="só parte das planilhas mudou"):
        coletar(tmp_path, no_ar=anterior, fonte=fonte)
    assert not (tmp_path / "nova").exists()
    # Com todas geradas de novo, nada liga um ano ao outro, e a mesma revisão passa.
    coletar(tmp_path, revisar((HOMICIDIO, "FERNANDO DE NORONHA", 1, 2025)), no_ar=anterior)
    assert linhas_de(tmp_path / "nova", "vitimas")[NORONHA]["homicidio_doloso"] is None


def trocar_meses(t):
    """Os meses sem dado de Santos e de São Paulo, em 2025, um no lugar do outro: os totais por ano continuam certos."""
    linhas = t.to_pylist()
    a, b = (next(l for l in linhas if (l["codigo"], l["ano"]) == (c, 2025)) for c in (SANTOS, SP))
    a["meses_sem_dado"], b["meses_sem_dado"] = b["meses_sem_dado"], a["meses_sem_dado"]
    return pa.Table.from_pylist(linhas, schema=t.schema)


def test_meses_sem_dado_no_municipio_errado_sao_recusados(tmp_path, anterior, monkeypatch):
    fonte = origem(tmp_path, lambda ano, l: em_branco(l, MANDADO, "SP", [3, 4], {"SÃO PAULO"}) if ano == 2025 else None)
    original = pq.write_table
    with monkeypatch.context() as m:
        m.setattr(versoes, "conferir_tabelas", lambda *a: None)
        m.setattr(sinesp.pq, "write_table", lambda t, *a, **k: original(trocar_meses(t) if "meses_sem_dado" in t.schema.names else t, *a, **k))
        with pytest.raises(ErroDeVersoes, match="meses sem dado.*não são os da coleta"):
            coletar(tmp_path, no_ar=anterior, fonte=fonte)
    assert not (tmp_path / "nova").exists()
    # E na versão anterior, quando ela diz sair das mesmas planilhas.
    coletar(tmp_path, no_ar=anterior, fonte=fonte, nome="b")
    editar(tmp_path / "b", tabela="mandados", mexer=trocar_meses)
    with pytest.raises(ErroDeVersoes, match="mesma planilha"):
        coletar(tmp_path, no_ar=tmp_path / "b", fonte=fonte)


@pytest.mark.parametrize("mudar_registro", [
    lambda v: v.clear(),
    lambda v: v.pop("nao_demonstrado"),
    lambda v: v.update(nao_demonstrado=[]),
    lambda v: v.update(anotacao="x"),
    lambda v: v["ataque_conjunto"]["homicidio_doloso"]["2024-2025"].update(programacao_linear=1),
    lambda v: v["ataque_conjunto"]["homicidio_doloso"]["2024-2025"].update(programacao_linear=False),
    lambda v: v["ataque_conjunto"]["homicidio_doloso"]["2024-2025"].update(intervalos=0.0),
    lambda v: v["ataque_conjunto"]["homicidio_doloso"]["2024-2025"].pop("intervalos"),
    lambda v: v["ataque_conjunto"]["mandados_cumpridos"].pop("2024"),
    lambda v: v["ataque_conjunto"].pop("morte_transito"),
    lambda v: v["margem_publica_ja_entrega"]["homicidio_doloso"].update({"2024-2025": []}),
    lambda v: v["cobertura_dos_mandados"].pop("2025"),
    lambda v: v["cobertura_dos_mandados"]["2025"].update(outros_meses=-1),
    lambda v: v["cobertura_dos_mandados"]["2025"].update(outros_meses=11),
    lambda v: v["cobertura_dos_mandados"]["2025"].update(deixaram_de_ter_dado=1),
    lambda v: v["no_ar"].update(sinesp_json_sha256="z" * 64),
    lambda v: v["no_ar"].update(coletado_em="2027-06-01T00:00:00Z"),
])
def test_registro_de_comparacao_contraditorio_e_recusado(tmp_path, segunda, mudar_registro):
    pasta = Path(shutil.copytree(segunda, tmp_path / "segunda"))
    assert versoes.ler_pasta(pasta, REGRAS).comparacao["no_ar"]["coletado_em"] == "2026-12-26T12:00:00Z"
    editar(pasta, lambda r: mudar_registro(r["versoes"]))
    recusada_sem_pedir(tmp_path, pasta, "o registro da comparação dela não fecha")


def test_registro_gravado_e_o_que_os_ataques_deram(tmp_path, anterior, monkeypatch):
    """O registro diz outra versão anterior, com tudo o mais certo: quem confere é a releitura da saída."""
    original, chamadas = versoes.registro, []

    def outro(*a):
        chamadas.append(original(*a))
        if len(chamadas) == 1:
            chamadas[0]["no_ar"]["sinesp_json_sha256"] = "0" * 64
        return chamadas[-1]
    monkeypatch.setattr(versoes, "registro", outro)
    with pytest.raises(ErroDeVersoes, match="o registro da comparação não é o que os ataques deram"):
        coletar(tmp_path, no_ar=anterior)
    assert len(chamadas) == 2 and not (tmp_path / "nova").exists()


@pytest.mark.parametrize("mentir", [
    lambda r: r["fontes"]["2024"].update(sha256="0" * 64),
    lambda r: r["fontes"]["2024"].update(bytes=1),
    lambda r: r["fontes"]["2024"].update(gerada_em="2020-01-01T00:00:00Z"),
    lambda r: r["base"].update(orgao="Outro órgão"),
    lambda r: homicidio(r).update(uf_inteira_sem_detalhe_e_total_zero={"2024": {"SP": 1}}),
    # Os dois anos trocam 1 entre si, com a conferência refeita: o total do período continua certo.
    lambda r: (homicidio(r).update(brasil_por_ano={"2024": 273, "2025": 275}),
               oficial(r)["anos"].update({"2024": {"publicado": 274, "planilha": 273, "desvio_pct": -0.365}, "2025": {"publicado": 274, "planilha": 275, "desvio_pct": 0.365}})),
])
@pytest.mark.parametrize("com_anterior", [True, False])
def test_saida_que_nao_diz_o_que_a_coleta_apurou_e_recusada(tmp_path, anterior, monkeypatch, mentir, com_anterior):
    """Cada mentira é coerente com o resto do arquivo: só a coleta sabe que não foi isso. Vale também na primeira."""
    original = sinesp.gravar

    def gravar(tabelas, resumo, *a):
        mentir(resumo)
        return original(tabelas, resumo, *a)
    monkeypatch.setattr(sinesp, "gravar", gravar)
    with pytest.raises(ErroDeVersoes, match="não diz o que a coleta apurou"):
        coletar(tmp_path, no_ar=anterior if com_anterior else None)
    assert not (tmp_path / "nova").exists()


def trocar_entre(nome, a, b, **filtro):
    """O valor de um município no lugar do de outro, seja número ou nulo."""
    def mexer(t):
        linhas = t.to_pylist()
        um, outro = (next(l for l in linhas if l["codigo"] == c and all(l[x] == v for x, v in filtro.items())) for c in (a, b))
        assert um[nome] != outro[nome]
        um[nome], outro[nome] = outro[nome], um[nome]
        return pa.Table.from_pylist(linhas, schema=t.schema)
    return mexer


TROCAS = [
    ("vitimas", trocar_entre("homicidio_doloso", SANTOS, SP)),                               # dois números à vista
    ("vitimas", trocar_entre("morte_transito", SANTOS, CAMPINAS)),                           # um número e uma nula
    ("mandados", trocar_entre("mandados_cumpridos", RECIFE, NATAL, ano=2024)),
    ("mandados", trocar_entre("mandados_cumpridos", SP, BORA, ano=2025)),
    ("mandados", trocar_meses),
]


@pytest.mark.parametrize("tabela, mexer", TROCAS)
@pytest.mark.parametrize("com_anterior", [True, False])
def test_tabela_trocada_que_mantem_os_totais_e_recusada_e_a_saida_de_antes_fica(tmp_path, anterior, monkeypatch, tabela, mexer, com_anterior):
    """Linhas, tamanho, esquema e somas são os mesmos, e o SHA-256 é refeito: o arquivo é coerente, e só a coleta sabe que não foi isso."""
    fonte = origem(tmp_path, lambda ano, l: em_branco(l, MANDADO, "SP", [3, 4], {"SÃO PAULO"}) if ano == 2025 else None)
    saida, original, trocadas = Path(shutil.copytree(anterior, tmp_path / "nova")), pq.write_table, []

    def gravar(t, *a, **k):
        if (tabela == "vitimas") == ("ano_inicial" in t.schema.names):
            trocadas.append((t.nbytes, mexer(t).nbytes))
            t = mexer(t)
        return original(t, *a, **k)
    guardada = arquivos(saida)
    monkeypatch.setattr(sinesp.pq, "write_table", gravar)
    with pytest.raises(ErroDeVersoes, match=f"as linhas de {tabela} não são as que a coleta apurou") as erro:
        coletar(tmp_path, no_ar=anterior if com_anterior else None, fonte=fonte)
    assert len(trocadas) == 1 and trocadas[0][0] == trocadas[0][1]
    assert arquivos(saida) == guardada and not [c for c in MUNICIPIOS if c in str(erro.value)]


def test_tabela_montada_errado_e_recusada_na_primeira_coleta(tmp_path, monkeypatch):
    """A troca acontece antes, em quem monta a tabela: o esperado sai da supressão, e não dela."""
    original = sinesp.tabela_dos_mandados
    monkeypatch.setattr(sinesp, "tabela_dos_mandados", lambda *a: trocar_meses(original(*a)))
    with pytest.raises(ErroDeVersoes, match="as linhas de mandados não são as que a coleta apurou"):
        coletar(tmp_path, fonte=origem(tmp_path, lambda ano, l: em_branco(l, MANDADO, "SP", [3, 4], {"SÃO PAULO"}) if ano == 2025 else None))
    assert not (tmp_path / "nova").exists()


@pytest.mark.parametrize("ja_havia", [True, False])
@pytest.mark.parametrize("qual", range(1, 7))
def test_falha_no_meio_da_gravacao_devolve_a_saida_de_antes(tmp_path, anterior, monkeypatch, qual, ja_havia):
    """São três trocas para guardar o que havia e três para pôr o novo. Falhe qual falhar, a pasta fica como estava."""
    saida, original, feitas = tmp_path / "nova", os.replace, []
    if ja_havia:
        shutil.copytree(anterior, saida)
    guardada = arquivos(saida) if ja_havia else {}

    def trocar(de, para):
        feitas.append(para)
        if len(feitas) == qual:
            raise PermissionError("em uso")
        return original(de, para)
    monkeypatch.setattr(sinesp.os, "replace", trocar)
    if not ja_havia and qual > 3:
        coletar(tmp_path)
        assert len(feitas) == 3 and versoes.ler_pasta(saida, REGRAS).codigos
        return
    with pytest.raises(PermissionError):
        coletar(tmp_path)
    assert arquivos(saida) == guardada


def test_falha_ao_escrever_ao_lado_nao_toca_na_saida_de_antes(tmp_path, anterior):
    saida = Path(shutil.copytree(anterior, tmp_path / "nova"))
    guardada = arquivos(saida)
    (saida / "sinesp.json.part").mkdir()
    with pytest.raises(OSError):
        coletar(tmp_path)
    (saida / "sinesp.json.part").rmdir()
    assert arquivos(saida) == guardada


def test_anterior_que_ja_revela_sozinha_para(tmp_path, anterior):
    """Só uma oculta em São Paulo, com tudo refeito para parecer coerente: o total da UF a entrega."""
    def ajustar(r):
        sup, p = periodo(r)["supressao"], periodo(r)
        sup["celulas_ocultas"] -= 1
        sup["pct_celulas_ocultas"] = round(100 * sup["celulas_ocultas"] / sup["celulas_positivas"], 2)
        sup["pct_valor_oculto"] = round(100 * (2 + 18 + 4) / p["brasil"], 3)
    editar(anterior, ajustar, "vitimas", celula(CAMPINAS, "homicidio_doloso", 24))
    with pytest.raises(ErroDeVersoes, match="sozinha, já revela"):
        coletar(tmp_path, no_ar=anterior)
    assert not (tmp_path / "nova").exists()


@pytest.mark.parametrize("saida", ["anterior", "anterior/dentro", "."])
def test_a_anterior_e_imutavel_e_nao_pode_ser_a_saida(tmp_path, anterior, saida):
    guardada = arquivos(anterior)
    with pytest.raises(ErroDeVersoes, match="não pode ser a pasta da saída"):
        coletar(tmp_path, no_ar=anterior, nome=saida, fonte=nao_pedir)
    assert arquivos(anterior) == guardada


def test_link_na_saida_para_a_anterior_nao_deixa_mudar_os_bytes_dela(tmp_path, anterior):
    """Um nome provisório que já existe pode ser outro nome do arquivo da anterior: escrever nele escreveria nela."""
    guardada, saida = arquivos(anterior), tmp_path / "nova"
    saida.mkdir()
    for nome in guardada:
        os.link(anterior / nome, saida / nome)
        os.link(anterior / nome, saida / (nome + ".part"))
    coletar(tmp_path, revisar((HOMICIDIO, "SÃO PAULO", 2, 2025)), no_ar=anterior)
    assert arquivos(anterior) == guardada and set(arquivos(saida)) == set(guardada) and arquivos(saida)["sinesp.json"] != guardada["sinesp.json"]


@pytest.mark.parametrize("a_mais", ["contagens.csv", "dentro/contagens.csv"])
def test_arquivo_a_mais_na_anterior_e_recusado_sem_ser_aberto(anterior, etapas, a_mais):
    (anterior / a_mais).parent.mkdir(exist_ok=True)
    (anterior / a_mais).write_text("não é público", encoding="utf-8")
    with pytest.raises(ErroDeVersoes, match="os arquivos não são"):
        versoes.ler_pasta(anterior, REGRAS)
    assert etapas == []


def test_link_no_lugar_de_um_arquivo_da_anterior_e_recusado(tmp_path, anterior, etapas):
    """A junction, que o Windows deixa criar sem administrador, fica no lugar do arquivo. O link simbólico de arquivo está em test_pasta_presa.py."""
    (anterior / "mandados.parquet").unlink()
    (tmp_path / "fora").mkdir()
    atalho(anterior / "mandados.parquet", tmp_path / "fora")
    recusada_sem_pedir(tmp_path, anterior, "os arquivos não são")
    assert etapas == []


def test_linha_de_comando_com_a_versao_anterior(tmp_path, anterior, monkeypatch, capsys):
    fonte = origem(tmp_path, revisar((HOMICIDIO, "SÃO PAULO", 2, 2025)))
    monkeypatch.setattr(sinesp.rede, "pedir", fonte)
    monkeypatch.setattr(sinesp, "carregar_regras", lambda: REGRAS)
    dtb = tmp_path / "ibge.json"
    dtb.write_text(json.dumps({"municipios": [{"codigo": c, "uf": uf, "nome": nome} for c, (uf, nome) in MUNICIPIOS.items()]}), encoding="utf-8")
    comando = ["coletar", "--municipios", str(dtb), "--saida", str(tmp_path / "nova"), "--no-ar"]
    assert sinesp.main([*comando, str(anterior)]) == 0
    assert "duas versões" in capsys.readouterr().out and linhas_de(tmp_path / "nova", "vitimas")[SP]["homicidio_doloso"] is None
    fonte.pedidos.clear()
    assert sinesp.main([*comando, str(tmp_path / "nao-existe")]) == 1
    assert "ErroDeVersoes::" in capsys.readouterr().out and fonte.pedidos == []


# --- Catálogo -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("ruim", [None, {}, {"ataque_conjunto_obrigatorio": False, "herdar_ocultas": True, "nao_demonstrado": ["x"]},
                                  {"ataque_conjunto_obrigatorio": True, "herdar_ocultas": False, "nao_demonstrado": ["x"]},
                                  {"ataque_conjunto_obrigatorio": True, "herdar_ocultas": True, "nao_demonstrado": []}])
def test_catalogo_nao_desliga_a_comparacao_nem_cala_o_limite_dela(ruim):
    regras = copy.deepcopy(REAIS)
    regras["versoes"] = ruim
    with pytest.raises(sinesp.ErroDeRegras, match="duas versões entregam a diferença"):
        sinesp.validar(regras)
