"""Contrato das planilhas .ods oficiais do IBGE em ftp.ibge.gov.br (Estimativas e Censo 2022)."""
import pytest

from pipeline import ibge_ftp
from pipeline.contrato import ErroDeContrato
from conftest import FonteFalsa, indice, ods_censo_2022, ods_estimativa, ods_folhas, resposta


def test_escolher_planilha_pega_maior_data_ou_dou_e_recusa_empate_ou_nome_estranho():
    assert ibge_ftp.escolher_planilha(2025, [
        "estimativa_dou_2025.ods", "POP2025_20251031.ods", "POP2025_20260828.ods", "POP2025_20260113.ods", "outro.pdf"
    ]) == "POP2025_20260828.ods"
    assert ibge_ftp.escolher_planilha(2015, [
        "estimativa_dou_2015_20150915.ods", "estimativa_TCU_2015_20170614.ods"
    ]) == "estimativa_TCU_2015_20170614.ods"
    assert ibge_ftp.escolher_planilha(2013, ["estimativa_2013_TCU_20170614.ods"]) == "estimativa_2013_TCU_20170614.ods"
    assert ibge_ftp.escolher_planilha(2027, ["estimativa_dou_2027.ods", "estimativa_dou_2027.pdf"]) == "estimativa_dou_2027.ods"
    assert ibge_ftp.escolher_planilha(2027, ["leiame.pdf"]) is None
    with pytest.raises(ErroDeContrato, match="empate na data 20260828"):
        ibge_ftp.escolher_planilha(2025, ["POP2025_20260828.ods", "estimativa_dou_2025_20260828.ods"])
    with pytest.raises(ErroDeContrato, match="fora do padrão"):
        ibge_ftp.escolher_planilha(2026, ["POP2026_20261029.ods", "retificacao_especial_2026.ods"])
    with pytest.raises(ErroDeContrato, match="fora do padrão"):
        ibge_ftp.escolher_planilha(2026, ["estimativa_TCU_20261029.ods"])
    with pytest.raises(ErroDeContrato, match="fora do padrão"):
        ibge_ftp.escolher_planilha(2026, ["POP2025_20261029.ods"])


def test_achar_mais_recente_pula_pasta_vazia_e_escolhe_a_ultima_com_ods():
    urls = {
        ibge_ftp.RAIZ_ESTIMATIVAS: resposta(indice(["Estimativas_2025/", "Estimativas_2026/", "Estimativas_2027/"])),
        ibge_ftp.RAIZ_ESTIMATIVAS + "Estimativas_2027/": resposta(indice(["nota.pdf"])),
        ibge_ftp.RAIZ_ESTIMATIVAS + "Estimativas_2026/": resposta(indice(["estimativa_dou_2026.ods", "POP2026_20261029.ods"])),
    }
    assert ibge_ftp.achar_mais_recente(FonteFalsa(urls)) == (
        "2026", ibge_ftp.RAIZ_ESTIMATIVAS + "Estimativas_2026/POP2026_20261029.ods")


def test_ler_estimativa_aceita_nota_de_rodape_e_valida_soma_uf_e_titulo():
    ods = ods_estimativa("2026", {"3548500": "429.528 (1)", "4206504": "22.000(2)"}, total_brasil=451528,
                         notas=("(1) Nota judicial",))
    total, valores = ibge_ftp.ler_estimativa(ods, "2026", "teste")
    assert total == 451528 and valores == {"3548500": 429528, "4206504": 22000}
    assert ibge_ftp.conferir_soma_brasil(valores, total, 2026, "teste") == 451528
    # Exceção documentada de 2015 (-600) passa; qualquer outro valor ou outro ano reprova.
    assert ibge_ftp.conferir_soma_brasil({"3548500": 1000}, 1600, 2015, "2015") == 1000
    with pytest.raises(ErroDeContrato, match="difere do total do Brasil"):
        ibge_ftp.conferir_soma_brasil({"3548500": 1000}, 1601, 2015, "2015")
    with pytest.raises(ErroDeContrato, match="difere do total do Brasil"):
        ibge_ftp.conferir_soma_brasil({"3548500": 1000}, 1600, 2026, "2026")


@pytest.mark.parametrize("valor", ["-", "...", "X", "0", "-10", "12,5", ""])
def test_ler_estimativa_recusa_valor_que_nao_e_contagem_positiva(valor):
    ods = ods_estimativa("2026", {"3548500": valor}, total_brasil=100)
    with pytest.raises(ErroDeContrato, match="não é contagem positiva"):
        ibge_ftp.ler_estimativa(ods, "2026", "teste")


def test_ler_estimativa_recusa_ano_errado_uf_trocada_repetido_e_dado_apos_notas():
    with pytest.raises(ErroDeContrato, match="não corresponde ao ano 2026"):
        ibge_ftp.ler_estimativa(ods_estimativa("2025", {"3548500": 100}), "2026", "teste")
    folha_br = [["ESTIMATIVAS 2026"], ["Brasil", "100"]]
    # UF RJ com código 35 (SP)
    uf_errada = ods_folhas([("Brasil", folha_br), ("Municípios", [
        ["ESTIMATIVAS 2026"], ["UF", "COD. UF", "COD. MUNIC", "NOME", "POPULAÇÃO ESTIMADA"],
        ["RJ", "35", "48500", "Santos", "100"]])])
    with pytest.raises(ErroDeContrato, match="UF 'RJ' não confere com o código '35'"):
        ibge_ftp.ler_estimativa(uf_errada, "2026", "teste")
    repetido = ods_folhas([("Brasil", folha_br), ("Municípios", [
        ["ESTIMATIVAS 2026"], ["UF", "COD. UF", "COD. MUNIC", "NOME", "POPULAÇÃO ESTIMADA"],
        ["SP", "35", "48500", "Santos", "50"], ["SP", "35", "48500", "Santos", "50"]])])
    with pytest.raises(ErroDeContrato, match="código 3548500 repetido"):
        ibge_ftp.ler_estimativa(repetido, "2026", "teste")
    apos_notas = ods_folhas([("Brasil", folha_br), ("Municípios", [
        ["ESTIMATIVAS 2026"], ["UF", "COD. UF", "COD. MUNIC", "NOME", "POPULAÇÃO ESTIMADA"],
        ["SP", "35", "48500", "Santos", "50"], ["Fonte: IBGE"], ["SC", "42", "06504", "Herval", "50"]])])
    with pytest.raises(ErroDeContrato, match="depois das notas"):
        ibge_ftp.ler_estimativa(apos_notas, "2026", "teste")


def test_ler_censo_2022_valida_valores_e_soma_do_brasil():
    ods = ods_censo_2022({"3548500": 418608, "4206504": 21000})
    assert ibge_ftp.ler_censo_2022(ods) == {"3548500": 418608, "4206504": 21000}
    errado = ods_censo_2022({"3548500": 418608, "4206504": 21000}, total_brasil=999)
    with pytest.raises(ErroDeContrato, match="difere do total do Brasil"):
        ibge_ftp.ler_censo_2022(errado)
