"""Siconfi: contrato, contas sem dupla contagem, ausência que não é zero, licença e linha de comando. A API é sintética: nenhum teste usa rede."""
import copy
import importlib.util
import json
import re
import urllib.parse
from pathlib import Path

import pyarrow.parquet as pq
import pytest
import yaml
from conftest import catalogo_com_chave

from pipeline import rede, siconfi
from pipeline.contrato import ErroDeContrato

RAIZ = Path(__file__).resolve().parent.parent
REGRAS = siconfi.carregar_regras()
MEDICAO = json.loads((RAIZ / "docs" / "medicoes" / "resultados" / "siconfi.json").read_text(encoding="utf-8"))
SANTOS, DF, NORONHA, NOVO = "3548500", "5300108", "2605459", "5101837"
MUNICIPIOS = {SANTOS: "SP", DF: "DF", NORONHA: "PE", NOVO: "MT", "1100015": "RO", "2304400": "CE", "4314902": "RS"}
BRUTA, FUNDEB, OUTRAS = "Receitas Brutas Realizadas", "Deduções - FUNDEB", "Outras Deduções da Receita"
ESTAGIOS = ("Despesas Empenhadas", "Despesas Liquidadas", "Despesas Pagas")

# Uma declaração pequena, com as repetições da origem: total, categoria, origem, espécie e detalhe dizem o mesmo dinheiro.
RECEITA = {"TotalReceitas": 1100, "ReceitasExcetoIntraOrcamentarias": 1000, "ReceitasIntraOrcamentarias": 100,
           "RO1.0.0.0.00.0.0": 900, "RO1.1.0.0.00.0.0": 300, "RO1.1.1.0.00.0.0": 250.5, "RO1.1.1.2.50.0.0": 250.5, "RO1.1.2.0.00.0.0": 49.5,
           "RO1.7.0.0.00.0.0": 600, "RO1.7.1.0.00.0.0": 400, "RO1.7.5.0.00.0.0": 200, "RO2.0.0.0.00.0.0": 100, "RO2.4.0.0.00.0.0": 100,
           "RI7.0.0.0.00.0.0": 100, "RI7.2.0.0.00.0.0": 100}
DEDUCAO = {"TotalReceitas": 80, "ReceitasExcetoIntraOrcamentarias": 80, "RO1.0.0.0.00.0.0": 80, "RO1.7.0.0.00.0.0": 80, "RO1.7.1.0.00.0.0": 80}
DESPESA = {"TotalDespesas": 1000, "DO3.0.00.00.00.00": 850, "DO3.1.00.00.00.00": 500, "DO3.1.90.00.00.00": 400, "DO3.1.90.11.00.00": 400, "DI3.1.91.00.00.00": 100,
           "DI3.1.91.13.00.00": 100, "DO3.3.00.00.00.00": 350, "DO3.3.90.00.00.00": 350, "DO4.0.00.00.00.00": 150, "DO4.4.00.00.00.00": 150, "DO4.4.90.00.00.00": 150}
FUNCAO = {"Despesas Exceto Intraorçamentárias": 900, "Despesas Intraorçamentárias": 100, "10 - Saúde": 500, "10.301 - Atenção Básica": 450, "FU10 - Demais Subfunções": 50,
          "12 - Educação": 400, "12.361 - Ensino Fundamental": 400}


def item(ano, codigo, anexo, coluna, cod_conta, conta, valor, **mudancas):
    return {"exercicio": ano, "instituicao": "Prefeitura", "cod_ibge": int(REGRAS["entes"].get(codigo, codigo)), "uf": MUNICIPIOS[codigo], "anexo": f"DCA-Anexo {anexo}",
            "rotulo": "Padrão", "coluna": coluna, "cod_conta": cod_conta, "conta": conta, "valor": valor, "populacao": 1000} | mudancas


def declaracao(ano, codigo, receita=RECEITA, deducoes=None, despesa=DESPESA, funcao=FUNCAO, estagios=(1, 0.5, 0.5)):
    deducoes = {FUNDEB: DEDUCAO} if deducoes is None else deducoes
    itens = [item(ano, codigo, "I-AB", f"31/12/{ano}", "P1.0.0.0.0.00.00", "Ativo", 5)]
    itens += [item(ano, codigo, "I-C", coluna, c, c, v) for coluna, contas in {BRUTA: receita, **deducoes}.items() for c, v in contas.items()]
    for coluna, fator in zip(ESTAGIOS, estagios):
        itens += [item(ano, codigo, "I-D", coluna, c, c, v * fator) for c, v in despesa.items()]
        itens += [item(ano, codigo, "I-E", coluna, "TotalDespesas", c, v * fator) for c, v in funcao.items()]
    return itens + [item(ano, codigo, "I-D", "Inscrição de Restos a Pagar Processados", "TotalDespesas", "Total", 7)]


class Api:
    """Responde como a do Tesouro. `trocas` dá outra resposta a (ano, código); `extrato`, os que o extrato diz que entregaram."""

    def __init__(self, trocas=None, extrato=(), falhas=()):
        self.trocas, self.extrato, self.falhas, self.pedidos = trocas or {}, set(extrato), list(falhas), []

    def __call__(self, url, tentativas=3):
        assert tentativas == 1                 # a repetição é do coletor, que a faz passar pelo ritmo
        self.pedidos.append(url)
        if self.falhas:
            falha = self.falhas.pop(0)
            if isinstance(falha, Exception):
                raise falha
            return rede.Resposta(falha, {}, b"", 0.1)
        partes = urllib.parse.urlsplit(url)
        q = {c: v[0] for c, v in urllib.parse.parse_qs(partes.query).items()}
        codigo = {"53": DF}.get(q["id_ente"], q["id_ente"])
        if partes.path.endswith("/extrato_entregas"):
            itens = [{"entregavel": "Relatório de Gestão Fiscal"}] + [{"entregavel": "Balanço Anual (DCA)"}] * (codigo in self.extrato)
        else:
            ano = int(q["an_exercicio"])
            itens = self.trocas.get((ano, codigo), None)
            itens = declaracao(ano, codigo) if itens is None else itens
        if isinstance(itens, bytes):
            return rede.Resposta(200, {}, itens, 0.1)
        return rede.Resposta(200, {}, json.dumps({"items": itens, "hasMore": False, "limit": 5000, "count": len(itens)}).encode(), 0.1)


def coletar(tmp_path, api=None, anos=(2025,), nome="saida", regras=None, cache=None, **resto):
    regras = regras or {**REGRAS, "cobertura_minima_pct": 50}
    return siconfi.coletar(MUNICIPIOS, tmp_path / nome, list(anos), cache, regras, api or Api(), dormir=lambda s: None, **resto)


def linhas(tmp_path, tabela, ano=2025, nome="saida"):
    return {l["codigo"]: l for l in pq.read_table(tmp_path / nome / f"{tabela}_{ano}.parquet").to_pylist()}


def trocar(itens, onde, **mudancas):
    """Uma cópia dos itens com os campos trocados no primeiro que tiver o anexo, a coluna e a conta."""
    itens = copy.deepcopy(itens)
    alvo = next(i for i in itens if (i["anexo"][10:], i["coluna"], i["conta"]) == onde)
    alvo.update(mudancas)
    return itens


# --- Catálogo ------------------------------------------------------------------------------------------------------


def test_catalogo_aceita_publicar_e_so_true_ou_false():
    ligado = copy.deepcopy(REGRAS)
    ligado["publicacao"] = {"site": True}
    siconfi.validar(ligado)
    assert siconfi.publicar_no_site(ligado) is True and siconfi.publicar_no_site(REGRAS | {"publicacao": {"site": False}}) is False
    for ruim in ({"site": "sim"}, {"site": 1}, {}, {"site": True, "desde": 2027}, None):
        with pytest.raises(siconfi.ErroDeRegras, match="publicacao só aceita site"):
            siconfi.validar(REGRAS | {"publicacao": ruim})
    assert "siconfi" not in (RAIZ / "catalogo" / "catalogo.yaml").read_text(encoding="utf-8").lower()


def _em(caminho, valor):
    def estragar(regras):
        *meio, ultimo = caminho.split("/")
        alvo = regras
        for c in meio:
            alvo = alvo[c]
        alvo[ultimo] = valor
    return estragar


@pytest.mark.parametrize("estragar, mensagem", [
    (_em("base/licenca/id", "CC-BY-4.0"), "ODbL-1.0"),
    (_em("base/licenca/compartilha_igual", False), "compartilha_igual"),
    (_em("base/licenca/atribuicao", "Fonte oficial"), "atribuicao ao Tesouro"),
    (_em("superficie/pasta", "dados/pib"), "dados/siconfi por causa da licença"),
    (_em("base/supressao/motivo", " "), "com o motivo"),
    (_em("base/supressao/aplica", True), "aplica é false"),
    (_em("coleta/intervalo_segundos", 0.5), "limite que a API declara"),
    (_em("anos", [2025, 2024]), "em ordem"),
    (_em("municipios_novos", {5101837: 2025}), "entre aspas"),
    (_em("tabelas/receitas/partes/impostos/contas", ["1.1.1", "1.7"]), r"contam duas vezes \['1.7.1'"),
    (_em("tabelas/receitas/partes/impostos/contas", ["1.2"]), r"contam duas vezes \['1.2'\]"),
    (_em("tabelas/despesas/partes/pessoal/contas", ["3.1.90"]), "no formato da origem"),
    (_em("tabelas/funcoes/partes/saude/contas", ["10.301"]), "no formato da origem"),
    (_em("tabelas/funcoes/arquivo", "dados.parquet"), "funcoes_{ano}.parquet"),
])
def test_catalogo_que_se_contradiz_nao_valida(estragar, mensagem):
    regras = copy.deepcopy(REGRAS)
    estragar(regras)
    with pytest.raises(siconfi.ErroDeRegras, match=mensagem):
        siconfi.validar(regras)


def test_a_pasta_e_so_desta_base():
    for caminho in (RAIZ / "catalogo").glob("*.yaml"):
        if caminho.name != "siconfi.yaml":
            assert "dados/siconfi" not in caminho.read_text(encoding="utf-8"), caminho.name
    # O site lê a pasta do catálogo, que não valida com outra.
    assert "dados/siconfi" not in (RAIZ / "pipeline" / "site.py").read_text(encoding="utf-8")


def test_catalogo_diz_o_que_a_medicao_da_fonte_real_achou():
    rotas = MEDICAO["rotas"]
    assert [r for r in rotas if rotas[r]["serve"]] == ["api"] and MEDICAO["licenca"]["id"] == "odc-odbl"
    assert REGRAS["anos"] == [int(a) for a in MEDICAO["cobertura"]["completa"]] == [int(a) for a in MEDICAO["contas"]]
    for ano, item in MEDICAO["cobertura"]["completa"].items():
        # Todo código da DTB foi consultado, e o mínimo do catálogo tem folga sobre o que se mediu.
        assert item["consultados"] == 5571 == item["com_os_tres_anexos"] + item["sem_declaracao"] + len(item["sem_algum_dos_tres"])
        assert 100 * item["com_os_tres_anexos"] / 5571 > REGRAS["cobertura_minima_pct"] + 1
        assert NORONHA in item["sem_declaracao_codigos"] and (NOVO in item["sem_declaracao_codigos"]) == (int(ano) < 2025)
        assert MEDICAO["contas"][ano]["funcoes"] == len(REGRAS["tabelas"]["funcoes"]["partes"]) == 28
    assert MEDICAO["api"]["itens_por_declaracao"]["maximo"] < 5000       # o tamanho da página: nenhuma declaração foi partida


def test_as_somas_do_contrato_fecham_na_origem_inteira_e_os_parquets_batem():
    for ano in map(str, REGRAS["anos"]):
        contas = MEDICAO["contas"][ano]
        abertas = {n for n, i in contas["identidades"].items() if i["que_nao_fecham"]}
        assert len(abertas) == 1 and "não é regra" in min(abertas)
        assert contas["contas_repetidas"] == contas["fracoes_de_centavo"] == 0
        # Somar a lista inteira conta o mesmo dinheiro várias vezes. É o erro que as `partes` evitam.
        assert all(i["vezes"] > 1.9 for i in contas["soma_de_todas_as_linhas"].values())
        for tabela, item in MEDICAO["parquets"][ano].items():
            assert item["linhas"] == 5571 and item["codigos_iguais_aos_da_dtb"] and item["diferentes"] == 0 < item["iguais"], tabela
            assert item["bytes"] <= REGRAS["superficie"]["maximo_bytes_por_arquivo"]


def test_medicao_confere_com_a_planilha_do_tesouro():
    for ano in map(str, REGRAS["anos"]):
        item = MEDICAO["capag"]["anos"][ano]
        assert item["municipios_comparados"] > 5400 and item["valores_diferentes"] < 0.01 * item["valores_iguais"]
    assert MEDICAO["capag"]["poupanca_corrente_refeita"]["iguais"] > 5000


def test_o_que_difere_da_planilha_mudou_depois_dela():
    for ano in map(str, REGRAS["anos"]):
        item = MEDICAO["capag"]["anos"][ano]
        assert len(item["municipios_que_diferem"]) == item["deles_com_entrega_conhecida"] == item["deles_mudados_no_dia_da_planilha_ou_depois"] > 0
        assert item["presenca"]["API com, planilha: Não"] == item["entregues_no_dia_da_planilha_ou_depois"]


def _medir():
    ficha = importlib.util.spec_from_file_location("medir_siconfi", RAIZ / "docs" / "medicoes" / "scripts" / "medir_siconfi.py")
    modulo = importlib.util.module_from_spec(ficha)
    ficha.loader.exec_module(modulo)
    return modulo


def test_a_conta_da_medicao_bate_com_a_do_pipeline_mesmo_sem_um_anexo(tmp_path):
    medir, inteira = _medir(), declaracao(2025, SANTOS)
    sem_receita = [i for i in inteira if i["anexo"] != "DCA-Anexo I-C"]
    coletar(tmp_path, Api({(2025, SANTOS): sem_receita, (2025, "1100015"): []}), cache=tmp_path / "cache")
    contas, proprias = medir.medir_contas(tmp_path / "cache", 2025)
    assert set(proprias[SANTOS]) == {"despesas", "funcoes"} and "1100015" not in proprias
    conferidos = medir.conferir_parquets(tmp_path / "saida", 2025, proprias, MUNICIPIOS)
    assert all(i["diferentes"] == 0 < i["iguais"] for i in conferidos.values())
    # Sem o anexo, a receita é nula dos dois lados, e não zero de um deles: Santos, o que não declarou e Noronha.
    assert conferidos["receitas"]["nulos_dos_dois_lados"] == 3 * len(siconfi.colunas_de("receitas", REGRAS))
    assert contas["receita_total_zero_ou_negativa"] == [] and contas["municipios"] == 5


def test_celula_vazia_da_planilha_e_conta_ausente():
    linha = {"ID_ENTE": SANTOS, "2025RO1.0.0.0.00.0.0Receitas Brutas Realizadas": 10.5, "2025RI7.0.0.0.00.0.0Receitas Brutas Realizadas": None,
             "2024RO1.0.0.0.00.0.0Receitas Brutas Realizadas": 9, "2025DividaConsolidada": 3}
    assert _medir().contas_da_planilha(linha, 2025) == {"RO1.0.0.0.00.0.0Receitas Brutas Realizadas": 1050}


# --- Contas, sem dupla contagem --------------------------------------------------------------------------------------


def test_receita_soma_so_as_partes_e_desconta_as_deducoes(tmp_path):
    coletar(tmp_path)
    l = linhas(tmp_path, "receitas")[SANTOS]
    partes = [f"{p}_reais" for p in REGRAS["tabelas"]["receitas"]["partes"]]
    assert l["receita_bruta_reais"] == 1000 and l["deducao_fundeb_reais"] == 80 and l["receita_total_reais"] == 920
    assert sum(l[p] for p in partes) == l["receita_total_reais"]
    # O detalhe (1.1.1.2.50) não se soma ao imposto, a dedução sai da transferência de onde veio, e a intraorçamentária fica à parte.
    assert (l["impostos_reais"], l["taxas_reais"], l["transferencias_da_uniao_reais"], l["outras_transferencias_reais"]) == (250.5, 49.5, 320, 200)
    assert l["receita_intraorcamentaria_reais"] == 100 and l["situacao"] == "com_dado"
    assert sum(RECEITA.values()) > 4 * l["receita_total_reais"]             # o que daria somar a lista inteira


def test_despesa_separa_a_intraorcamentaria_e_os_estagios(tmp_path):
    coletar(tmp_path)
    l = linhas(tmp_path, "despesas")[SANTOS]
    colunas = [*REGRAS["tabelas"]["despesas"]["partes"], "intraorcamentaria"]
    for estagio, total in (("empenhada", 1000), ("liquidada", 500), ("paga", 500)):
        assert sum(l[f"{c}_{estagio}_reais"] for c in colunas) == l[f"despesa_total_{estagio}_reais"] == total
    assert (l["pessoal_empenhada_reais"], l["intraorcamentaria_empenhada_reais"]) == (400, 100)      # e não 500 com 100


def test_funcao_nao_soma_subfuncao_e_vem_do_texto_da_conta(tmp_path):
    coletar(tmp_path)
    l = linhas(tmp_path, "funcoes")[SANTOS]
    colunas = [*REGRAS["tabelas"]["funcoes"]["partes"], "intraorcamentaria"]
    assert (l["saude_empenhada_reais"], l["educacao_empenhada_reais"], l["cultura_empenhada_reais"]) == (500, 400, 0)
    assert sum(l[f"{c}_empenhada_reais"] for c in colunas) == l["despesa_total_empenhada_reais"] == 1000


@pytest.mark.parametrize("onde, valor, mensagem", [
    (("I-C", BRUTA, "TotalReceitas"), 1100.01, "receita total diferente das partes"),
    (("I-C", BRUTA, "RO1.7.0.0.00.0.0"), 601, "categoria de receita diferente da soma das origens"),
    (("I-C", BRUTA, "RO1.7.5.0.00.0.0"), 199.99, "receita sem intraorçamentária diferente da soma das partes"),
    (("I-C", FUNDEB, "RO1.7.1.0.00.0.0"), 81, "receita sem intraorçamentária diferente da soma das partes"),
    (("I-D", ESTAGIOS[0], "DO3.0.00.00.00.00"), 851, "despesa total diferente de correntes mais capital"),
    (("I-D", ESTAGIOS[1], "DO3.1.00.00.00.00"), 251, "categoria de despesa diferente da soma dos grupos"),
    (("I-D", ESTAGIOS[0], "DI3.1.91.00.00.00"), 99, "grupo de despesa diferente da soma das modalidades"),
    (("I-E", ESTAGIOS[0], "10 - Saúde"), 501, "função diferente da soma das subfunções"),
    (("I-E", ESTAGIOS[2], "FU10 - Demais Subfunções"), 0, "função diferente da soma das subfunções"),
    (("I-E", ESTAGIOS[0], "Despesas Intraorçamentárias"), 101, "despesa total por natureza diferente da despesa total por função"),
])
def test_soma_que_nao_fecha_no_centavo_reprova_e_nao_grava(tmp_path, onde, valor, mensagem):
    ruim = trocar(declaracao(2025, SANTOS), onde, valor=valor)
    with pytest.raises(ErroDeContrato, match=mensagem) as erro:
        coletar(tmp_path, Api({(2025, SANTOS): ruim}))
    assert SANTOS in str(erro.value) and not (tmp_path / "saida").exists()


def test_intraorcamentaria_por_natureza_e_por_funcao_podem_diferir(tmp_path):
    # Na origem, parte dos municípios classifica diferente nos dois anexos, com o mesmo total: não é regra.
    funcao = FUNCAO | {"Despesas Exceto Intraorçamentárias": 1000, "Despesas Intraorçamentárias": 0, "12 - Educação": 500, "12.361 - Ensino Fundamental": 500}
    coletar(tmp_path, Api({(2025, SANTOS): declaracao(2025, SANTOS, funcao=funcao)}))
    assert linhas(tmp_path, "funcoes")[SANTOS]["intraorcamentaria_empenhada_reais"] == 0
    assert linhas(tmp_path, "despesas")[SANTOS]["intraorcamentaria_empenhada_reais"] == 100


# --- Ausência, zero e negativo ---------------------------------------------------------------------------------------


def test_ausencia_e_nula_com_motivo_e_nunca_zero(tmp_path):
    sem_orcamento = [i for i in declaracao(2024, "4314902") if i["anexo"] == "DCA-Anexo I-AB"]
    api = Api({(2024, "1100015"): [], (2024, "2304400"): [], (2024, "4314902"): sem_orcamento}, extrato=["2304400"])
    resumo = coletar(tmp_path, api, anos=[2024], regras={**REGRAS, "cobertura_minima_pct": 30})
    esperado = {SANTOS: "com_dado", DF: "com_dado", NORONHA: "sem_prefeitura", NOVO: "antes_de_existir", "1100015": "sem_declaracao",
                "2304400": "entregue_e_ausente_na_api", "4314902": "declaracao_sem_o_anexo"}
    for tabela in siconfi.TABELAS:
        lidas = linhas(tmp_path, tabela, 2024)
        assert {c: l["situacao"] for c, l in lidas.items()} == esperado and set(esperado.values()) == set(siconfi.SITUACOES)
        for codigo, l in lidas.items():
            assert {v is None for c, v in l.items() if c.endswith("_reais")} == {esperado[codigo] != "com_dado"}
        assert resumo["anos"]["2024"]["tabelas"][tabela]["sem_dado"]["sem_declaracao"] == ["1100015"]
    # Quem não tem prefeitura, ou ainda não existia, nem é pedido. O extrato só é consultado para quem veio vazio.
    pedidos = "\n".join(api.pedidos)
    assert NORONHA not in pedidos and NOVO not in pedidos and pedidos.count("extrato_entregas") == 2


def test_conta_que_a_declaracao_nao_traz_vale_zero(tmp_path):
    coletar(tmp_path)
    l = linhas(tmp_path, "receitas")[SANTOS]
    assert (l["operacoes_de_credito_reais"], l["outras_deducoes_reais"]) == (0, 0)


def test_municipio_novo_entra_no_primeiro_ano_dele_e_o_df_pelo_codigo_53(tmp_path):
    api = Api()
    coletar(tmp_path, api)
    assert linhas(tmp_path, "receitas")[NOVO]["situacao"] == "com_dado" and linhas(tmp_path, "despesas")[DF]["situacao"] == "com_dado"
    assert any(u.endswith("id_ente=53") for u in api.pedidos) and not any(DF in u for u in api.pedidos)


def test_valor_negativo_e_da_origem_sai_como_veio_e_e_contado(tmp_path):
    estorno = {"TotalReceitas": -20.5, "ReceitasExcetoIntraOrcamentarias": -20.5, "RO1.0.0.0.00.0.0": -20.5, "RO1.1.0.0.00.0.0": -20.5, "RO1.1.1.0.00.0.0": -20.5}
    resumo = coletar(tmp_path, Api({(2025, SANTOS): declaracao(2025, SANTOS, deducoes={OUTRAS: estorno})}))
    l = linhas(tmp_path, "receitas")[SANTOS]
    assert (l["outras_deducoes_reais"], l["impostos_reais"], l["receita_total_reais"]) == (-20.5, 271, 1020.5)
    assert resumo["anos"]["2025"]["tabelas"]["receitas"]["negativos"] == {"outras_deducoes_reais": 1}


def test_estagio_fora_de_ordem_e_contado_e_nao_reprova(tmp_path):
    resumo = coletar(tmp_path, Api({(2025, SANTOS): declaracao(2025, SANTOS, estagios=(1, 2, 1))}))
    assert resumo["anos"]["2025"]["estagios_fora_de_ordem"] == {"liquidada_maior_que_empenhada": [SANTOS], "paga_maior_que_liquidada": []}


def test_deducao_que_engole_a_receita_sai_como_veio_e_e_contada(tmp_path):
    # Na origem, há prefeitura que lança a receita inteira também como dedução: o total vira zero, e zero não entra na conta dos negativos.
    resto = {c: v for c, v in RECEITA.items() if not c.startswith(("Total", "RI", "ReceitasIntra"))} | {"TotalReceitas": 1000}
    resumo = coletar(tmp_path, Api({(2025, SANTOS): declaracao(2025, SANTOS, deducoes={OUTRAS: resto})}))
    l = linhas(tmp_path, "receitas")[SANTOS]
    assert (l["situacao"], l["receita_total_reais"], l["receita_bruta_reais"], l["outras_deducoes_reais"]) == ("com_dado", 0, 1000, 1000)
    assert resumo["anos"]["2025"]["receita_total_zero_ou_negativa"] == [SANTOS]


def test_cobertura_abaixo_do_minimo_reprova(tmp_path):
    with pytest.raises(ErroDeContrato, match="só 5 de 6 municípios têm receitas"):
        coletar(tmp_path, Api({(2025, SANTOS): []}), regras=REGRAS)


# --- Contrato dos itens ----------------------------------------------------------------------------------------------


TOTAL = ("I-C", BRUTA, "TotalReceitas")


@pytest.mark.parametrize("onde, mudancas, mensagem", [
    (TOTAL, {"cod_ibge": 3550308}, "de outro ente ou de outro ano"),
    (TOTAL, {"cod_ibge": 354850}, "de outro ente ou de outro ano"),                 # 6 dígitos não é o código do município
    (TOTAL, {"exercicio": 2024}, "de outro ente ou de outro ano"),
    (TOTAL, {"uf": "RJ"}, "UF diferente da DTB"),
    (TOTAL, {"valor": None}, "não é número em reais e centavos"),
    (TOTAL, {"valor": "1100"}, "não é número em reais e centavos"),
    (TOTAL, {"valor": 1100.001}, "não é número em reais e centavos"),
    (TOTAL, {"coluna": "Receitas Previstas"}, "coluna desconhecida em receitas"),
    (TOTAL, {"cod_conta": "RO1.0.0.0.00.0.0"}, "conta repetida em receitas"),
    (TOTAL, {"cod_conta": "RO7.0.0.0.00.0.0"}, "conta de receita fora do padrão"),
    (TOTAL, {"anexo": "Anexo I-C"}, "anexo fora do padrão da DCA"),
    (("I-D", ESTAGIOS[0], "TotalDespesas"), {"coluna": "Despesas Fixadas"}, "coluna desconhecida em despesas"),
    (("I-D", ESTAGIOS[0], "DO3.1.90.11.00.00"), {"cod_conta": "X"}, "conta de despesa fora do padrão"),
    (("I-E", ESTAGIOS[0], "10 - Saúde"), {"cod_conta": "10"}, "não é TotalDespesas"),
    (("I-E", ESTAGIOS[0], "10 - Saúde"), {"conta": "29 - Clima"}, "função que o catálogo não tem"),
    (("I-E", ESTAGIOS[0], "10 - Saúde"), {"conta": "Saúde"}, "conta de função fora do padrão"),
])
def test_item_fora_do_contrato_reprova(tmp_path, onde, mudancas, mensagem):
    with pytest.raises(ErroDeContrato, match=mensagem):
        coletar(tmp_path, Api({(2025, SANTOS): trocar(declaracao(2025, SANTOS), onde, **mudancas)}))
    assert not (tmp_path / "saida").exists()


@pytest.mark.parametrize("corpo, mensagem", [
    (b"<html>", "resposta fora do formato"),
    (b'{"items": []}', "resposta fora do formato"),
    (b'{"items": [], "hasMore": true, "count": 0}', "mais de uma página"),
    (b'{"items": [], "hasMore": false, "count": 3}', "mais de uma página"),
])
def test_resposta_partida_ou_ilegivel_reprova_em_vez_de_misturar_versoes(tmp_path, corpo, mensagem):
    with pytest.raises(ErroDeContrato, match=mensagem):
        coletar(tmp_path, Api({(2025, SANTOS): corpo}))


def test_valor_alto_com_centavos_passa_pelo_ponto_flutuante():
    assert siconfi._centavos(96_350_123_456.78) == 9_635_012_345_678 and siconfi._centavos(-0.01) == -1
    assert [siconfi._centavos(v) for v in (True, float("nan"), float("inf"), 0.005, None)] == [None] * 5


def test_municipio_do_catalogo_fora_da_dtb_reprova(tmp_path):
    sem_ele = {c: u for c, u in MUNICIPIOS.items() if c != NOVO}
    with pytest.raises(ErroDeContrato, match=rf"não está na DTB: \['{NOVO}'\]"):
        siconfi.coletar(sem_ele, tmp_path, [2025], None, REGRAS, Api(), dormir=lambda s: None)


# --- Ritmo, repetição e cópia local ------------------------------------------------------------------------------------


def test_ritmo_espaca_o_inicio_dos_pedidos():
    agora, esperas = [100.0], []

    def dormir(s):
        esperas.append(round(s, 6))
        agora[0] += s
    ritmo = siconfi.Ritmo(1.0, lambda: agora[0], dormir)
    ritmo()
    agora[0] += 0.25                       # o pedido anterior levou menos que o intervalo
    ritmo()
    agora[0] += 3                          # e este, mais: não há o que esperar
    ritmo()
    assert esperas == [0.75]


def test_repete_o_que_e_passageiro_no_mesmo_ritmo_e_para_no_que_nao_muda(tmp_path):
    api = Api(falhas=[rede.ErroDeRede("caiu"), 429, 503])
    coletar(tmp_path, api)
    assert len(api.pedidos) == 6 + 3
    with pytest.raises(ErroDeContrato, match="HTTP 404"):
        coletar(tmp_path, Api(falhas=[404]), nome="b")
    with pytest.raises(rede.ErroDeRede, match="após 5 tentativas"):
        coletar(tmp_path, Api(falhas=[rede.ErroDeRede("caiu")] * 100), nome="c")
    assert not (tmp_path / "b").exists() and not (tmp_path / "c").exists()


def test_coleta_interrompida_continua_e_copia_estragada_e_pedida_de_novo(tmp_path):
    cache, primeira, segunda, terceira = tmp_path / "cache", Api(), Api(), Api()
    coletar(tmp_path, primeira, cache=cache)
    with (cache / "indice.jsonl").open("a", encoding="utf-8") as arquivo:
        arquivo.write('{"tipo": "dca", "ano": 20')                   # a execução caiu no meio da linha
    coletar(tmp_path, segunda, cache=cache, nome="b")
    assert len(primeira.pedidos) == 6 and segunda.pedidos == []
    assert linhas(tmp_path, "receitas") == linhas(tmp_path, "receitas", nome="b")
    (cache / "dca_2025" / f"{SANTOS}.json.gz").write_bytes(b"x")
    coletar(tmp_path, terceira, cache=cache, nome="c")
    assert len(terceira.pedidos) == 1 and terceira.pedidos[0].endswith(SANTOS)


# --- Arquivos --------------------------------------------------------------------------------------------------------


def test_arquivos_com_licenca_sha256_e_um_por_ano(tmp_path):
    resumo = coletar(tmp_path, anos=REGRAS["anos"])
    pasta, licenca = tmp_path / "saida", REGRAS["base"]["licenca"]
    parquets = [f"{t}_{a}.parquet" for a in REGRAS["anos"] for t in siconfi.TABELAS]
    assert sorted(p.name for p in pasta.iterdir()) == sorted([*parquets, "licenca.txt", "siconfi.json"])
    assert json.loads((pasta / "siconfi.json").read_text(encoding="utf-8")) == json.loads(json.dumps(resumo))
    assert resumo["base"]["licenca"]["id"] == "ODbL-1.0" and resumo["publicacao"] == REGRAS["publicacao"] and resumo["supressao"]["aplica"] is False
    aviso = (pasta / "licenca.txt").read_text(encoding="utf-8")
    assert licenca["atribuicao"] in aviso and licenca["url"] in aviso and "mesma licença" in aviso
    for nome in parquets:
        bruto = (pasta / nome).read_bytes()
        arquivo = pq.ParquetFile(pasta / nome)
        assert resumo["arquivos"][nome] == {"linhas": len(MUNICIPIOS), "bytes": len(bruto), "sha256": rede.sha256(bruto)}
        assert arquivo.schema_arrow.metadata[b"licenca"] == b"ODbL-1.0" and arquivo.metadata.row_group(0).column(0).compression == "UNCOMPRESSED"
        tabela = arquivo.read()
        assert tabela["codigo"].to_pylist() == sorted(MUNICIPIOS) and all(re.fullmatch(r"\d{7}", c) for c in tabela["codigo"].to_pylist())
        assert tabela.column_names == ["codigo", "ano", "situacao", *siconfi.colunas_de(nome[:-13], REGRAS)] and len(set(tabela["ano"].to_pylist())) == 1
    assert b"\r" not in (pasta / "siconfi.json").read_bytes() + (pasta / "licenca.txt").read_bytes()


def test_mesmos_valores_dao_os_mesmos_bytes_em_qualquer_ordem(tmp_path):
    coletar(tmp_path)
    coletar(tmp_path, Api({(2025, SANTOS): declaracao(2025, SANTOS)[::-1]}), nome="b")
    for tabela in siconfi.TABELAS:
        assert (tmp_path / "saida" / f"{tabela}_2025.parquet").read_bytes() == (tmp_path / "b" / f"{tabela}_2025.parquet").read_bytes()


def test_limite_de_tamanho_preserva_a_saida_anterior(tmp_path):
    coletar(tmp_path)
    antes = {p.name: p.read_bytes() for p in (tmp_path / "saida").iterdir()}
    apertadas = {**REGRAS, "cobertura_minima_pct": 50, "superficie": {**REGRAS["superficie"], "maximo_bytes_por_arquivo": 500}}
    with pytest.raises(ErroDeContrato, match="receitas_2025.parquet tem .* bytes, e o limite"):
        coletar(tmp_path, regras=apertadas)
    assert {p.name: p.read_bytes() for p in (tmp_path / "saida").iterdir()} == antes


# --- Linha de comando e workflow ----------------------------------------------------------------------------------------


def test_comando_publicacao_diz_o_que_o_catalogo_manda_e_erro_nao_vira_false(tmp_path, monkeypatch, capsys):
    for ligada in (False, True):
        monkeypatch.setattr(siconfi, "CATALOGO", catalogo_com_chave("siconfi.yaml", ligada, tmp_path))
        assert siconfi.main(["publicacao"]) == 0 and capsys.readouterr().out == f"publicar={str(ligada).lower()}\n"
    caminho, texto = tmp_path / "siconfi.yaml", siconfi.CATALOGO.read_text(encoding="utf-8")
    monkeypatch.setattr(siconfi, "CATALOGO", caminho)
    for ruim in ("publicacao: [", "versao: 1", texto.replace("{ site: true }", "{ site: talvez }")):
        caminho.write_text(ruim, encoding="utf-8")
        assert siconfi.main(["publicacao"]) == 1
        lido = capsys.readouterr()
        assert lido.out == "" and "::error title=Siconfi, publicação::" in lido.err


def test_linha_de_comando(tmp_path, monkeypatch, capsys):
    lista, original = tmp_path / "ibge.json", siconfi.coletar
    lista.write_text(json.dumps({"municipios": [{"codigo": c, "uf": u} for c, u in MUNICIPIOS.items()]}), encoding="utf-8")
    monkeypatch.setattr(siconfi, "coletar", lambda *a, **o: original(*a, **o, pedir=Api(), dormir=lambda s: None))
    comando = ["coletar", "--municipios", str(lista), "--saida", str(tmp_path / "saida")]
    assert siconfi.main([*comando, "--anos", "2025"]) == 0
    assert f"funcoes_2025.parquet: {len(MUNICIPIOS)} linhas, " in capsys.readouterr().out
    # Ano que ninguém mediu não entra pela linha de comando.
    assert siconfi.main([*comando, "--anos", "2013"]) == 1
    assert "::error title=Siconfi, ErroDeRegras::[2013] não está em anos" in capsys.readouterr().out


def test_alcance_registra_falha_sem_parar():
    achado = siconfi.alcance(REGRAS, Api({(2025, "3550308"): []}, falhas=[rede.ErroDeRede("não respondeu")]), dormir=lambda s: None)
    assert achado["responderam"] == 2 and [i.get("erro") for i in achado["pedidos"]] == ["não respondeu", None, None]


def test_medicao_e_manual_so_le_e_nao_publica():
    texto = (RAIZ / ".github" / "workflows" / "siconfi-medicao.yml").read_text(encoding="utf-8")
    w = yaml.safe_load(texto)
    assert w[True] == {"workflow_dispatch": None}                     # o YAML lê a chave "on" como true
    assert w["permissions"] == {"contents": "read"} and w["concurrency"] == {"group": "siconfi-medicao", "cancel-in-progress": False}
    (job,) = w["jobs"].values()
    assert job["runs-on"] == "ubuntu-latest" and "permissions" not in job
    # Cabe no limite de 360 minutos do runner, com folga sobre o tempo medido.
    medido = sum(i["minutos"] for i in MEDICAO["api"]["ano_inteiro"].values())
    assert 1.2 * medido < job["timeout-minutes"] < 360
    comandos = "\n".join(p.get("run", "") for p in job["steps"])
    onde = [comandos.index(c) for c in ("pip install -r requirements.txt", "pipeline.siconfi alcance --saida build/medicao/alcance.json", "pipeline coletar --saida build/coleta",
                                        "pipeline.siconfi coletar --municipios build/coleta/ibge.json --saida build/siconfi\n")]
    assert onde == sorted(onde) and "/usr/bin/time -v" in comandos and "requirements-sih" not in texto
    for proibido in ("schedule:", "deploy-pages", "upload-pages", "git push", "gh release", "secrets.", "github.token", "continue-on-error", "${{", "actions/cache", "matrix"):
        assert proibido not in texto, proibido
    (artefato,) = [p for p in job["steps"] if "upload-artifact" in p.get("uses", "")]
    assert artefato["if"] == "always()" and artefato["with"]["path"].split() == ["build/medicao/alcance.json", "build/siconfi/"]


def test_so_a_medicao_e_a_coleta_mensal_pedem_ao_tesouro():
    """O Publicar lê a Release (test_siconfi_isolado.py)."""
    for caminho in (RAIZ / ".github" / "workflows").glob("*.yml"):
        texto = caminho.read_text(encoding="utf-8")
        if caminho.name not in ("siconfi-medicao.yml", "coletar-siconfi.yml"):
            assert "pipeline.siconfi coletar" not in texto and "pipeline.siconfi alcance" not in texto, caminho.name
            assert caminho.name == "publicar.yml" or "pipeline.siconfi" not in texto and "build/siconfi" not in texto, caminho.name
