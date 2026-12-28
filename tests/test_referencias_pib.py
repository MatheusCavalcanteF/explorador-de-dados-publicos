"""Referências do PIB por habitante numa edição fictícia."""
import pytest

from pipeline import referencias_pib as ref, site_pib
from test_site_pib import HERVAL, MOJUI, SANTOS, pib_sintetico


def parcela(reais, pessoa):
    return ref._parcelas({site_pib.PIB: reais / 1000 if reais is not None else None, site_pib.PER_CAPITA: pessoa})


@pytest.mark.parametrize("total,pessoa", [(None, 20), (10, None), (0, 10), (1000, 0), (-10, 10), (3005, 10)])
def test_ausencia_zero_ou_populacao_incompativel_impedem_a_referencia(total, pessoa):
    assert parcela(total, pessoa) is None
    assert ref._referencia([parcela(10000000, 10000), parcela(total, pessoa)]) == {"motivo": "denominador"}


def test_razao_dos_totais_preserva_o_sinal_e_nao_da_a_media_de_25000():
    a, b = parcela(10000000, 10000), parcela(360000000, 40000)
    assert ref._referencia([a, b]) == {"reais": 37000, "municipios": 2}
    negativa = parcela(-10000000, -10000)
    assert ref._referencia([negativa, b])["reais"] == 35000
    assert ref._referencia([negativa])["reais"] == -10000
    assert ref._referencia([negativa, a])["reais"] == 0


def test_variar_todos_os_inteiros_e_tambem_o_numerador_ate_o_arredondamento_final():
    ambiguo = parcela(100000000000, 10000)
    assert ambiguo == (100000000000, 9999995, 10000005)
    assert ref._referencia([ambiguo]) == {"reais": 10000, "municipios": 1}
    assert ref._referencia([parcela(100005000000, 10000.50)]) == {"motivo": "arredondamento"}
    # Mesmo com denominador único, a margem de meio real por município pode mudar a resposta.
    for sinal in (-1, 1):
        exato = parcela(sinal * 10000500, sinal * 10000.50)
        assert exato[1:] == (1000, 1000)
        assert ref._referencia([exato]) == {"motivo": "arredondamento"}


@pytest.fixture
def pequena(tmp_path, monkeypatch):
    dados = site_pib.carregar(pib_sintetico(tmp_path / "pib"))
    # Acrescenta uma cidade que já existia no Pará antes de Mojuí.
    dados.municipios["1500000"] = dados.municipios[SANTOS]
    for serie in dados.municipios.values():
        for linha in serie.values():
            if linha[site_pib.PIB] > 0:
                linha.update({site_pib.PIB: 10000, site_pib.PER_CAPITA: 10000})
    ufs = {"35": "SP", "42": "SC", "24": "RN", "15": "PA"}
    municipios = [{"codigo": c, "uf": ufs[c[:2]]} for c in dados.municipios]
    monkeypatch.setattr(ref, "UFS", ufs)
    monkeypatch.setattr(ref, "MUNICIPIOS", {a: 4 if a < 2013 else 5 for a in dados.anos})
    return dados, municipios


def test_municipio_novo_negativo_e_mudancas_de_base(pequena):
    dados, municipios = pequena
    anos = ref.ficha(dados, municipios)["anos"]
    assert anos["2012"]["territorios"]["RN"]["reais"] == -1460
    assert anos["2012"]["territorios"]["PA"]["municipios"] == 1
    assert anos["2013"]["territorios"]["PA"]["municipios"] == 2
    assert [(anos[a]["populacao"], anos[a]["ano_base"]) for a in ["2021", "2022", "2023"]] == [
        ("estimativa anual", 2021), ("Censo", 2022), ("Censo", 2022)]
    assert anos["2023"]["territorios"]["BR"]["municipios"] == 5
    for m in municipios:
        m.update(populacao_estimada=None, populacao_censo=0)
    assert ref.ficha(dados, municipios)["anos"] == anos


def test_territorio_diferente_e_cobertura_parcial_nao_viram_comparacao(pequena):
    dados, municipios = pequena
    incompleta = {"motivo": "cobertura"}
    trocada = [m if m["codigo"] != HERVAL else m | {"codigo": "4200000"} for m in municipios]
    lugares = ref._territorios(dados, trocada, 2023)
    assert lugares["BR"] == lugares["SC"] == incompleta
    assert lugares["SP"]["municipios"] == 1
    nova = municipios + [{"codigo": "3500000", "uf": "SP"}]
    lugares = ref._territorios(dados, nova, 2023)
    assert lugares["SP"] == lugares["BR"] == incompleta
    errada = [m if m["codigo"] != HERVAL else m | {"uf": "SP"} for m in municipios]
    assert ref._territorios(dados, errada, 2023)["SP"] == incompleta
    del dados.municipios[MOJUI]
    parcial = [m for m in municipios if m["codigo"] != MOJUI]
    assert ref._territorios(dados, parcial, 2023)["BR"] == incompleta


def test_nao_aplicar_a_outra_edicao_ou_com_supressao(pequena):
    dados, municipios = pequena
    dados.regras["coleta"]["edicao"] = "2024"
    assert ref.ficha(dados, municipios) is None
    dados.regras["coleta"]["edicao"] = "2022_2023"
    dados.regras["base"]["supressao"]["aplica"] = True
    assert ref.ficha(dados, municipios) is None
