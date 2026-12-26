"""Agropecuária municipal (pipeline/agropecuaria.py): catálogo, contrato da resposta, sinais, somas, cache e arquivos.

A origem é montada aqui, no formato da API de agregados do IBGE, com valores inventados. Sem rede e sem requirements-sih.txt.
"""
import ast
import copy
import gzip
import hashlib
import json
import re
import sys
import zlib
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

import pyarrow.parquet as pq
import pytest
import yaml
from conftest import catalogo_com_chave, codigos, resposta

from pipeline import agropecuaria as agro
from pipeline import catalogo, dtb, rede
from pipeline.contrato import ErroDeContrato

RAIZ = Path(__file__).resolve().parent.parent
REAIS = agro.carregar_regras()
AGORA = datetime(2026, 12, 24, 5, 0, tzinfo=timezone.utc)
SP, SANTOS, CAMPINAS, SORRISO, SINOP, NORONHA, NOVO = ("3550308", "3548500", "3509502", "5107925", "5107909", "2605459", "5101837")
MUNICIPIOS = {SP: "SP", SANTOS: "SP", CAMPINAS: "SP", SORRISO: "MT", SINOP: "MT", NORONHA: "PE", NOVO: "MT"}
PLANTADA, COLHIDA, QUANTIDADE, VALOR = "area_plantada_ha", "area_colhida_ha", "quantidade_t", "valor_mil_reais"
AREAS = (PLANTADA, COLHIDA, QUANTIDADE, VALOR)
CABECAS = "cabecas"


def regras_de_teste():
    """As do catálogo, com menos anos, municípios, produtos e rebanhos, e as faixas do tamanho deste Brasil."""
    r = copy.deepcopy(REAIS)
    r["anos"] = {"primeiro": 2024, "ultimo": 2025}
    pam, ppm = r["tabelas"]["pam"], r["tabelas"]["ppm"]
    pam["categorias"] = {c: pam["categorias"][c] for c in ("soja", "trigo", "acai")}
    pam["categorias"]["acai"]["desde"] = 2025
    ppm["categorias"] = {c: ppm["categorias"][c] for c in ("bovinos", "suinos", "suinos_matrizes")}
    for c in pam["categorias"].values():
        c["faixas"] = {"rendimento_t_ha": [1, 10], "preco_reais_t": [500, 5000]}
    for c in ppm["categorias"].values():
        c["faixas"] = {"cabecas": [100, 90_000]}
    pam["municipios_sem_dado"] = {NORONHA: {"nome": "Fernando de Noronha"}, NOVO: {"nome": "Boa Esperança do Norte", "ate": 2024}}
    ppm["municipios_sem_dado"] = {NOVO: {"nome": "Boa Esperança do Norte", "ate": 2024}}
    ppm["parte_maior_que_o_total"] = []
    agro.validar(r)
    return r


REGRAS = regras_de_teste()
PAM, PPM = REGRAS["tabelas"]["pam"], REGRAS["tabelas"]["ppm"]


def valores_da_origem():
    """{(tabela, categoria, ano): {município: textos na ordem das variáveis}}. São Paulo não planta soja e não tem informação de
    trigo; Santos perdeu a lavoura de trigo inteira; Sinop tem um valor que o arredondamento levou a zero."""
    saida = {}
    for ano in (2024, 2025):
        n = ano - 2023
        soja = {SP: ["-"] * 4, SANTOS: ["10", "10", "31", "47"], CAMPINAS: ["200", "190", "640", "1003"],
                SORRISO: ["600000", "600000", str(2_000_000 * n), str(3_000_000 * n)], SINOP: ["2", "2", "5", "0"]}
        trigo = {SP: ["..."] * 4, SANTOS: ["40", "-", "-", "-"], CAMPINAS: ["100", "90", "270", "341"], SORRISO: ["-"] * 4, SINOP: ["-"] * 4}
        acai = {c: ["..."] * 4 if ano == 2024 else ["-"] * 4 for c in soja} | ({} if ano == 2024 else {SANTOS: ["3", "3", "12", "30"]})
        if ano == 2025:
            for valores in (soja, trigo, acai):
                valores[NOVO] = ["-"] * 4
        saida |= {("pam", "soja", ano): soja, ("pam", "trigo", ano): trigo, ("pam", "acai", ano): acai}
        bovinos = {SP: ["120"], SANTOS: ["-"], CAMPINAS: ["9000"], SORRISO: ["40000"], SINOP: ["0"], NORONHA: ["..."]}
        suinos = {SP: ["15"], SANTOS: ["-"], CAMPINAS: ["700"], SORRISO: ["50000"], SINOP: ["-"], NORONHA: ["..."]}
        matrizes = {SP: ["15"], SANTOS: ["-"], CAMPINAS: ["80"], SORRISO: ["6000"], SINOP: ["-"], NORONHA: ["..."]}
        for nome, valores in (("bovinos", bovinos), ("suinos", suinos), ("suinos_matrizes", matrizes)):
            saida["ppm", nome, ano] = valores | ({NOVO: ["300"]} if ano == 2025 else {})
    return saida


def total(textos):
    """O total que a origem publica: a soma dos números, `...` se não há informação de ninguém, `-` se não há nada."""
    numeros = [int(x) for x in textos if x not in agro.SINAIS]
    return str(sum(numeros)) if numeros else "..." if set(textos) == {"..."} else "-"


class Origem:
    """servicodados.ibge.gov.br falso. `valores` são os municípios; os totais de UF e Brasil saem deles, a não ser os que
    `totais` troca, {(tabela, categoria, ano, lugar): textos}. `mexer(resposta)` altera, no lugar, a resposta já montada."""

    def __init__(self, valores=None, totais=None, mexer=None):
        self.valores, self.totais, self.mexer = valores or valores_da_origem(), totais or {}, mexer
        self.modificacao = {"pam": {2024: "10/09/2025", 2025: "23/10/2026"}, "ppm": {2024: "30/09/2026", 2025: "23/10/2026"}}
        self.pedidos = []

    def __call__(self, url, **opcoes):
        self.pedidos.append(url)
        assert opcoes["cabecalhos"] == {"Accept-Encoding": "gzip"}
        caminho = unquote(url).removeprefix(agro.V3)
        sigla, t = next((s, t) for s, t in REGRAS["tabelas"].items() if caminho.startswith(f"/{t['tabela']}/"))
        if caminho.endswith("/periodos"):
            # A origem tem anos antes dos do catálogo, que não interessam.
            return resposta([{"id": str(a), "literals": [str(a)], "modificacao": m} for a, m in ({1974: "x"} | self.modificacao[sigla]).items()])
        ano, variaveis, classe, categorias = re.fullmatch(
            r"/\d+/periodos/(\d{4})/variaveis/([\d|]+)\?localidades=N1\[all\]\|N3\[all\]\|N6\[all\]&classificacao=(\d+)\[([\d,]+)\]", caminho).groups()
        blocos = [self.bloco(sigla, t, int(ano), v, classe, categorias.split(",")) for v in variaveis.split("|")]
        if self.mexer:
            self.mexer(blocos)
        return resposta(blocos)

    def bloco(self, sigla, t, ano, id_variavel, classe, ids):
        i, regra = next((i, v) for i, v in enumerate(t["variaveis"].values()) if str(v["id"]) == id_variavel)
        resultados = []
        for id_ in ids:
            nome, categoria = next((n, c) for n, c in t["categorias"].items() if str(c["id"]) == id_)
            valores = {c: textos[i] for c, textos in self.valores[sigla, nome, ano].items()}
            brasil = total(valores.values())
            # A UF sem município neste Brasil não produz nada, ou não tem informação se ninguém tem.
            textos = {"1": brasil} | {uf: total([x for c, x in valores.items() if c[:2] == uf] or [brasil if brasil in agro.SINAIS else "-"]) for uf in dtb.UFS}
            textos |= {l: x[i] for (s, n, a, l), x in self.totais.items() if (s, n, a) == (sigla, nome, ano)}
            nivel = lambda l: {1: "N1", 2: "N3"}.get(len(l), "N6")
            resultados.append({"classificacoes": [{"id": classe, "nome": t["classificacao"]["nome"], "categoria": {id_: categoria["nome"]}}],
                               "series": [{"localidade": {"id": l, "nivel": {"id": nivel(l), "nome": ""}, "nome": "Lugar"}, "serie": {str(ano): x}}
                                          for l, x in (textos | valores).items()]})
        return {"id": id_variavel, "variavel": regra["nome"], "unidade": regra["unidade"], "resultados": resultados}


def coletar(tmp_path, origem=None, nome="agro", **opcoes):
    return agro.coletar(MUNICIPIOS, tmp_path / nome, regras=opcoes.pop("regras", REGRAS), pedir=origem or Origem(), agora=AGORA, **opcoes)


def ler(tmp_path, arquivo, nome="agro"):
    """{(ano, código): linha} do Parquet."""
    return {(l["ano"], l["codigo"]): l for l in pq.read_table(tmp_path / nome / arquivo).to_pylist()}


def com(tabela, categoria, ano, codigo, *textos):
    valores = valores_da_origem()
    valores[tabela, categoria, ano][codigo] = list(textos)
    return valores


# --- Catálogo -------------------------------------------------------------------------------------------------


def test_catalogo_manda_publicar_fica_fora_do_geral_e_sem_supressao_com_o_motivo():
    assert REAIS["publicacao"] == {"site": True} and agro.publicar_no_site(REAIS) is True
    supressao = REAIS["base"]["supressao"]
    assert supressao["aplica"] is False and "X" in supressao["motivo"]
    assert not [b for b in catalogo.carregar()["bases"] if "agro" in b]
    # O tema já está na lista do catálogo do site, sem nenhuma base.
    assert not re.search(r"tema: agropecuaria|agropecuaria\.yaml", (RAIZ / "catalogo" / "catalogo.yaml").read_text(encoding="utf-8"))


def test_catalogo_nao_mistura_unidades_nem_soma_partes():
    pam, ppm = REAIS["tabelas"]["pam"], REAIS["tabelas"]["ppm"]
    assert {v: r["unidade"] for v, r in pam["variaveis"].items()} == {PLANTADA: "Hectares", COLHIDA: "Hectares", QUANTIDADE: "Toneladas", VALOR: "Mil Reais"}
    assert {v: r["unidade"] for v, r in ppm["variaveis"].items()} == {CABECAS: "Cabeças"}
    # Nem o total das lavouras, nem abacaxi e coco, em mil frutos, nem as duas partes do café, que já está inteiro.
    ids = {c["id"] for c in pam["categorias"].values()}
    assert not ids & {0, 40092, 40145, 40140, 40141} and 40139 in ids
    assert {c: r["parte_de"] for c, r in ppm["categorias"].items() if "parte_de" in r} == {"suinos_matrizes": "suinos", "galinhas": "galinaceos"}


def test_catalogo_diz_o_que_a_medicao_da_fonte_real_achou():
    medido = json.loads((RAIZ / "docs" / "medicoes" / "resultados" / "agropecuaria_pam_ppm.json").read_text(encoding="utf-8"))
    for sigla, t in REAIS["tabelas"].items():
        origem, serie = medido["tabelas"][sigla], agro._serie(REAIS)
        assert (origem["tabela"], origem["nome"], origem["classificacao"]) == (t["tabela"], t["nome"], t["classificacao"])
        assert origem["periodos"][1] == str(serie[-1]) and list(medido[sigla]) == [str(a) for a in serie]
        for v in t["variaveis"].values():
            assert origem["variaveis"][str(v["id"])]["nome"] == v["nome"]
            assert medido["unidades_na_resposta"][f"{sigla} {v['id']}"] == [v["unidade"]]
        assert {str(c["id"]): c["nome"] for c in t["categorias"].values()}.items() <= origem["categorias"].items()
        for ano, a in medido[sigla].items():
            assert a["da_dtb_fora_da_tabela"] == sorted(agro._ausentes(t, int(ano))) and a["fora_da_dtb"] == [] and a["ufs"] == 27
            for nome, v in t["variaveis"].items():
                da_variavel = a["variaveis"][nome]
                assert set(da_variavel["celulas"]) <= {"numero", "0", *agro.SINAIS}
                assert da_variavel["da_folga_do_arredondamento"] <= (1 if v.get("arredondada") else 0) and da_variavel["totais_que_contradizem_os_municipios"] == []
            # O Brasil de cada produto fica dentro da faixa, em todo ano que tem dado.
            for c in t["categorias"].values():
                if int(ano) < c.get("desde", int(ano)):
                    assert {a["variaveis"][v]["categorias"][str(c["id"])]["brasil"] for v in t["variaveis"]} == {"..."}
                    continue
                for nome, r in t["razoes"].items():
                    cima, baixo = (int(a["variaveis"][v]["categorias"][str(c["id"])]["brasil"]) if v else 1 for v in (r["numerador"], r.get("denominador")))
                    minimo, maximo = c["faixas"][nome]
                    assert minimo < cima * r.get("vezes", 1) / baixo < maximo, (c["rotulo"], ano, nome)
    assert {str(c["id"]) for c in REAIS["tabelas"]["ppm"]["categorias"].values()} == set(medido["tabelas"]["ppm"]["categorias"])
    # As células incoerentes da origem são as do catálogo, com os mesmos textos, e nenhuma outra.
    ids = {str(c["id"]): n for n, c in REAIS["tabelas"]["ppm"]["categorias"].items()}
    achadas = [{"categoria": ids[x["categoria"]], "ano": x["ano"], "municipio": x["lugar"], "parte": x["parte"], "total": x["total"]} for x in medido["maiores_que_o_total"]["ppm"]]
    assert achadas == REAIS["tabelas"]["ppm"]["parte_maior_que_o_total"] and medido["maiores_que_o_total"]["pam_colhida_acima_da_plantada"] == []
    # As conferências com outras fontes, célula a célula.
    assert not [c for t in ("pam", "ppm") for c in medido["sidra"][t] if c.endswith("_diferentes") and medido["sidra"][t][c]]


def excecao(regras):
    return regras["tabelas"]["ppm"]["parte_maior_que_o_total"][0]


@pytest.mark.parametrize("estragar, mensagem", [
    (lambda r: r.update(versao=2), "versão 1"),
    (lambda r: r.pop("publicacao"), "publicacao só aceita site"),
    (lambda r: r["publicacao"].update(site="false"), "publicacao só aceita site"),
    (lambda r: r["publicacao"].update(releases=False), "publicacao só aceita site"),
    (lambda r: r["superficie"].update(pasta="../fora"), "superficie só aceita pasta"),
    (lambda r: r["superficie"].pop("maximo_bytes_por_arquivo"), "superficie só aceita pasta"),
    (lambda r: r["base"].pop("licenca"), "licenca"),
    (lambda r: r["base"].update(id="outra"), "do id ibge_agropecuaria"),
    (lambda r: r["base"]["supressao"].update(aplica=True), "aplica: false, com o motivo"),
    (lambda r: r["base"]["supressao"].update(motivo=" "), "aplica: false, com o motivo"),
    (lambda r: r["coleta"].update(origem="https://apisidra.ibge.gov.br/values"), "coleta.origem"),
    (lambda r: r["coleta"].update(valores_por_pedido=100_001), "até 100000"),
    (lambda r: r["anos"].update(ultimo=2012), "anos"),
    (lambda r: r["sinais"].pop("X"), "sinais"),
    (lambda r: r["sinais"].update({"x": "sigilo"}), "sinais"),
    (lambda r: r["tabelas"].pop("ppm"), "pam e ppm"),
    (lambda r: r["tabelas"]["pam"]["variaveis"][QUANTIDADE].update(unidade="Mil Reais"), "quantidade_t: o nome da variável termina na unidade"),
    (lambda r: r["tabelas"]["pam"]["variaveis"].update(rendimento=dict(id=112, nome="Rendimento", unidade="Quilogramas por Hectare")), "termina na unidade"),
    (lambda r: r["tabelas"]["pam"]["variaveis"][QUANTIDADE].update(arredondada=True), "só o valor em mil reais é arredondado"),
    (lambda r: r["tabelas"]["pam"]["categorias"].update(abacaxi=dict(r["tabelas"]["pam"]["categorias"]["soja"], id=40092, nome="Abacaxi*")), "asterisco"),
    (lambda r: r["tabelas"]["pam"]["categorias"]["trigo"].update(id=40124), "id repetido"),
    (lambda r: r["tabelas"]["pam"]["categorias"]["trigo"].update(nome="Soja (em grão)"), "nome repetido"),
    (lambda r: r["tabelas"]["pam"]["categorias"]["trigo"].update(desde=2012), "desde"),
    (lambda r: r["tabelas"]["pam"]["categorias"]["trigo"]["faixas"].update(preco_reais_t=[1, 1000]), "abaixo de mil vezes o mínimo"),
    (lambda r: r["tabelas"]["pam"]["categorias"]["trigo"]["faixas"].pop("preco_reais_t"), "uma faixa para cada razão"),
    (lambda r: r["tabelas"]["ppm"]["categorias"]["suinos_matrizes"].update(parte_de="porcos"), "parte_de"),
    (lambda r: r["tabelas"]["ppm"]["categorias"]["suinos"].update(parte_de="suinos_matrizes"), "parte_de"),
    (lambda r: r["tabelas"]["pam"].update(nao_passa_de=[[COLHIDA, "area"]]), "nao_passa_de"),
    (lambda r: r["tabelas"]["pam"].update(nao_passa_de=False), "nao_passa_de"),
    (lambda r: r["tabelas"]["pam"].update(nao_passa_de=None), "nao_passa_de"),
    (lambda r: r["tabelas"]["pam"]["razoes"]["preco_reais_t"].update(denominador="toneladas"), "razoes.preco_reais_t"),
    (lambda r: r["tabelas"]["pam"]["municipios_sem_dado"].update({3300258: {"nome": "Arraial do Cabo"}}), "7 dígitos entre aspas"),
    (lambda r: r["tabelas"]["pam"]["municipios_sem_dado"].update({"330025": {"nome": "Arraial do Cabo"}}), "7 dígitos entre aspas"),
    (lambda r: excecao(r).update(categoria="suinos"), "parte_maior_que_o_total"),
    (lambda r: excecao(r).update(categoria="porcos"), "parte_maior_que_o_total"),
    (lambda r: excecao(r).update(categoria=["galinhas"]), "parte_maior_que_o_total"),
    (lambda r: r["tabelas"]["ppm"].update(parte_maior_que_o_total={}), "parte_maior_que_o_total"),
    (lambda r: r["tabelas"]["ppm"].update(parte_maior_que_o_total=False), "parte_maior_que_o_total"),
    (lambda r: r["tabelas"]["ppm"].update(parte_maior_que_o_total=None), "parte_maior_que_o_total"),
    (lambda r: excecao(r).update(ano=2012), "parte_maior_que_o_total"),
    (lambda r: excecao(r).update(municipio=3302270), "7 dígitos e os dois textos entre aspas"),
    (lambda r: excecao(r).update(municipio="33"), "7 dígitos"),
    (lambda r: excecao(r).update(parte=120), "os dois textos entre aspas"),
    (lambda r: excecao(r).update(total="..."), "a parte maior que o total"),
    (lambda r: excecao(r).update(total="120"), "a parte maior que o total"),
    (lambda r: excecao(r).update(motivo="erro"), "parte_maior_que_o_total"),
    (lambda r: r["tabelas"]["ppm"]["parte_maior_que_o_total"].append(excecao(r) | {"parte": "130"}), "sem repetir"),
    (lambda r: r.update(ressalvas=[]), "ressalvas"),
])
def test_catalogo_que_se_contradiz_nao_valida(estragar, mensagem):
    regras = copy.deepcopy(REAIS)
    estragar(regras)
    with pytest.raises(agro.ErroDeRegras, match=mensagem):
        agro.validar(regras)


@pytest.mark.parametrize("data", [None, "", "ontem", "2026-10-23", "31/02/2026"])
def test_data_de_modificacao_que_a_pagina_nao_leria_reprova_na_coleta(tmp_path, data):
    # Aceita aqui, ela só quebraria na construção do site, que para tudo, em vez de reprovar só a agropecuária.
    origem = Origem()
    origem.modificacao["pam"][2024] = data
    with pytest.raises(ErroDeContrato, match=r"tabela 5457 tem data de modificação que não é dia/mês/ano: \{2024: "):
        coletar(tmp_path, origem)
    assert not (tmp_path / "agro").exists()


def test_comando_publicacao_segue_o_catalogo_e_erro_nao_vira_false(tmp_path, monkeypatch, capsys):
    for ligada in (True, False):
        monkeypatch.setattr(agro, "CATALOGO", catalogo_com_chave("agropecuaria.yaml", ligada, tmp_path))
        assert agro.main(["publicacao"]) == 0 and capsys.readouterr().out == f"publicar={str(ligada).lower()}\n"
    caminho = tmp_path / "agropecuaria.yaml"
    monkeypatch.setattr(agro, "CATALOGO", caminho)
    for texto in ("publicacao: [", "versao: 1"):
        caminho.write_text(texto, encoding="utf-8")
        assert agro.main(["publicacao"]) == 1
        lido = capsys.readouterr()
        assert lido.out == "" and "::error title=Agropecuária, publicação::" in lido.err


def test_so_precisa_do_que_esta_em_requirements():
    importados = set()
    for no in ast.walk(ast.parse((RAIZ / "pipeline" / "agropecuaria.py").read_text(encoding="utf-8"))):
        if isinstance(no, ast.Import):
            importados |= {a.name.split(".")[0] for a in no.names}
        elif isinstance(no, ast.ImportFrom) and not no.level:
            importados.add(no.module.split(".")[0])
    assert importados - set(sys.stdlib_module_names) == {"pyarrow", "yaml"}


# --- Pedidos --------------------------------------------------------------------------------------------------


def test_pedidos_cabem_no_limite_da_origem_e_cobrem_o_catalogo():
    lugares = 5571 + 27 + 1
    for t in REAIS["tabelas"].values():
        grupos = agro.grupos(t, lugares, REAIS["coleta"]["valores_por_pedido"])
        assert [c for g in grupos for c in g] == list(t["categorias"])
        assert all(len(g) * len(t["variaveis"]) * lugares <= 100_000 for g in grupos)
    assert [len(agro.grupos(t, lugares, 100_000)) for t in REAIS["tabelas"].values()] == [4, 1]
    with pytest.raises(ErroDeContrato, match="já passa de 100"):
        agro.grupos(PAM, lugares, 100)


def test_coleta_so_usa_a_api_de_agregados_e_pede_cada_ano_uma_vez(tmp_path):
    origem = Origem()
    coletar(tmp_path, origem)
    assert all(u.startswith("https://servicodados.ibge.gov.br/api/v3/agregados/") for u in origem.pedidos)
    assert len(origem.pedidos) == len(set(origem.pedidos)) == 2 + 2 * 2          # os períodos e, por tabela, um pedido por ano


def test_ano_novo_ou_faltando_na_origem_para_antes_de_pedir_valores(tmp_path):
    for datas, mensagem in (({2024: "x", 2025: "x", 2026: "x"}, r"já tem \[2026\], e o catálogo vai até 2025"), ({2024: "x"}, r"não tem mais os anos \[2025\]")):
        origem = Origem()
        origem.modificacao["ppm"] = datas
        with pytest.raises(ErroDeContrato, match="tabela 3939 " + mensagem):
            coletar(tmp_path, origem)
        assert len(origem.pedidos) == 2 and not (tmp_path / "agro").exists()
    with pytest.raises(ErroDeContrato, match="mudou de forma"):
        agro.modificacoes(b'{"erro": 1}', PAM, range(2024, 2026))


@pytest.mark.parametrize("status, erro, mensagem", [(403, rede.ErroDeRede, "recusou esta máquina, e não o pedido"), (404, ErroDeContrato, "HTTP 404 em https://servicodados")])
def test_origem_que_recusa_para_e_diz_por_que(tmp_path, status, erro, mensagem):
    with pytest.raises(erro, match=mensagem):
        coletar(tmp_path, lambda url, **o: resposta(b"<html>", status=status))
    assert not (tmp_path / "agro").exists()


# --- Sinais ---------------------------------------------------------------------------------------------------


def test_sinais_saem_nulos_com_o_codigo_e_nunca_zero(tmp_path):
    coletar(tmp_path)
    soja, trigo, bovinos = ler(tmp_path, "pam/soja.parquet"), ler(tmp_path, "pam/trigo.parquet"), ler(tmp_path, "ppm/bovinos.parquet")
    so_valores = lambda linha: [linha[v] for v in AREAS] + [linha["sinal"]]
    assert so_valores(soja[2025, SP]) == [None, None, None, None, "-"]
    assert so_valores(trigo[2025, SP]) == [None, None, None, None, "..."]
    assert so_valores(trigo[2025, SANTOS]) == [40, None, None, None, "-"]                # lavoura perdida: plantou e não colheu
    assert so_valores(soja[2025, SORRISO]) == [600_000, 600_000, 4_000_000, 6_000_000, None]
    assert (bovinos[2025, SANTOS][CABECAS], bovinos[2025, SANTOS]["sinal"]) == (None, "-")
    assert (bovinos[2025, NORONHA][CABECAS], bovinos[2025, NORONHA]["sinal"]) == (None, "...")
    # O zero escrito é um positivo que o arredondamento levou a zero: é número, e não sinal.
    assert so_valores(soja[2025, SINOP]) == [2, 2, 5, 0, None]
    assert (bovinos[2025, SINOP][CABECAS], bovinos[2025, SINOP]["sinal"]) == (0, None)


@pytest.mark.parametrize("sinal", agro.SINAIS)
@pytest.mark.parametrize("tabela, categoria, colunas", [("pam", "soja", AREAS), ("ppm", "bovinos", (CABECAS,))])
def test_cada_sinal_das_duas_tabelas_e_contado_e_preservado(tmp_path, tabela, categoria, colunas, sinal):
    valores, totais = com(tabela, categoria, 2025, CAMPINAS, *[sinal] * len(colunas)), {}
    if sinal == "X":            # o total da origem inclui o que ela omitiu do município
        original = valores_da_origem()[tabela, categoria, 2025]
        for lugar in ("1", "35"):
            totais[tabela, categoria, 2025, lugar] = [total([x[i] for c, x in original.items() if c.startswith(lugar) or lugar == "1"]) for i in range(len(colunas))]
    resumo = coletar(tmp_path, Origem(valores, totais))
    linha = ler(tmp_path, f"{tabela}/{categoria}.parquet")[2025, CAMPINAS]
    assert [linha[c] for c in colunas] == [None] * len(colunas) and linha["sinal"] == sinal
    ano = resumo["tabelas"][tabela]["anos"]["2025"]
    assert all(ano["celulas"][c][sinal] >= 1 for c in colunas)
    # Com sigilo, a UF e o Brasil não são conferidos por igualdade, e o resumo diz quantas somas são assim.
    assert ano["somas"]["sigilo"] == (2 * len(colunas) if sinal == "X" else 0)


@pytest.mark.parametrize("texto", ["", " ", "x", "–", "- ", "....", "1.234", "12,5", "-5", "+5", "007", "1e3", "٣", None, 12, 1.5, True])
@pytest.mark.parametrize("tabela, categoria, n", [("pam", "soja", 4), ("ppm", "bovinos", 1)])
def test_texto_que_nao_e_inteiro_nem_sinal_conhecido_para(tmp_path, tabela, categoria, n, texto):
    # Só no município: o total que a origem publica continua o mesmo.
    def mexer(blocos):
        for b in blocos:
            for s in b["resultados"][0]["series"]:
                if s["localidade"]["id"] == CAMPINAS and b["variavel"] in ("Valor da produção", "Efetivo dos rebanhos"):
                    s["serie"] = {a: texto for a in s["serie"]}

    with pytest.raises(ErroDeContrato, match=r"valor que não é inteiro nem um dos sinais - \.\. \.\.\. X"):
        coletar(tmp_path, Origem(mexer=mexer))


def test_linha_com_dois_sinais_diferentes_para(tmp_path):
    with pytest.raises(ErroDeContrato, match=f"linha com dois sinais diferentes: 1 .*trigo, {SANTOS}: 40 - - \\.\\.\\."):
        coletar(tmp_path, Origem(com("pam", "trigo", 2025, SANTOS, "40", "-", "-", "...")))


# --- Cobertura e forma da resposta ----------------------------------------------------------------------------


def mudar_series(funcao):
    """`funcao(series)` em cada produto ou rebanho de cada variável da resposta."""
    def mexer(blocos):
        for b in blocos:
            for r in b["resultados"]:
                funcao(r["series"])
    return mexer


def trocar_codigo(de, para):
    def funcao(series):
        for s in series:
            if s["localidade"]["id"] == de:
                s["localidade"]["id"] = para
    return mudar_series(funcao)


@pytest.mark.parametrize("mexer, mensagem", [
    (trocar_codigo(CAMPINAS, CAMPINAS[:6]), r"fora da DTB.*N6 '350950'"),
    (trocar_codigo(CAMPINAS, "9999999"), r"fora da DTB.*N6 '9999999'"),
    (trocar_codigo(CAMPINAS, SANTOS), "lugar repetido"),
    (trocar_codigo("35", "99"), r"fora da DTB.*N3 '99'"),
    (mudar_series(lambda s: s.pop(next(i for i, x in enumerate(s) if x["localidade"]["id"] == SORRISO))), f"municipios_sem_dado não declara.*{SORRISO}"),
    (mudar_series(lambda s: s.pop(next(i for i, x in enumerate(s) if x["localidade"]["id"] == "11"))), "não declara.*N3 '11'"),
    (mudar_series(lambda s: s.pop(0)), "não declara.*N1 '1'"),
    (mudar_series(lambda s: s[0]["localidade"]["nivel"].update(id="N2")), "nível que não foi pedido"),
    (mudar_series(lambda s: s[5].update(serie={"2019": "1"})), "ano diferente do pedido"),
    (mudar_series(lambda s: s[5]["serie"].update({"2019": "1"})), "ano diferente do pedido"),
    (lambda b: b[0].update(unidade="Toneladas" if b[0]["unidade"] != "Toneladas" else "Quilogramas"), "outro nome ou unidade"),
    (lambda b: b[-1].update(unidade="Mil Reais [1994 a 2025]"), "outro nome ou unidade"),
    (lambda b: b[0].update(variavel="Rendimento médio da produção"), "outro nome ou unidade"),
    (lambda b: b.append(copy.deepcopy(b[0]) | {"id": "112"}), "pedi as variáveis"),
    (lambda b: b.pop(), "pedi as variáveis"),
    (lambda b: b[0]["resultados"].pop(), "categorias diferentes das pedidas"),
    (lambda b: b[0]["resultados"].append(b[0]["resultados"][0]), "categorias diferentes das pedidas"),
    (lambda b: b[0]["resultados"][0]["classificacoes"][0].update(categoria={"40092": "Abacaxi*"}), "categoria que não foi pedida"),
    (lambda b: b[0]["resultados"][0]["classificacoes"][0].update(id="81"), "categoria que não foi pedida"),
    (lambda b: b[0]["resultados"][0]["classificacoes"][0]["categoria"].update({k: "Outra" for k in b[0]["resultados"][0]["classificacoes"][0]["categoria"]}), "categoria com outro nome"),
    (lambda b: b[0]["resultados"][0]["classificacoes"].append({}), "não tem a forma esperada"),
    (lambda b: b[0].pop("unidade"), "não tem a forma esperada"),
])
def test_resposta_fora_do_pedido_para_nas_duas_tabelas(tmp_path, mexer, mensagem):
    for tabela in ("5457", "3939"):
        original = Origem()

        def so_nesta(url, **opcoes):
            origem = Origem(mexer=mexer if f"/{tabela}/periodos/" in url else None)
            origem.modificacao = original.modificacao
            return origem(url, **opcoes)

        with pytest.raises(ErroDeContrato, match=f"tabela {tabela}, 2024.*{mensagem}"):
            coletar(tmp_path, so_nesta)
    assert not (tmp_path / "agro").exists()


@pytest.mark.parametrize("corpo", [b"<html>", b"", {"message": "erro"}, "erro", [1]])
def test_resposta_que_nao_e_a_lista_de_variaveis_para(tmp_path, corpo):
    origem = Origem()
    with pytest.raises(ErroDeContrato, match="não tem a forma esperada"):
        coletar(tmp_path, lambda url, **o: resposta(corpo) if "variaveis" in url else origem(url, **o))


def test_municipio_declarado_sem_dado_que_aparece_para(tmp_path):
    valores = valores_da_origem()
    for categoria in PAM["categorias"]:
        valores["pam", categoria, 2025][NORONHA] = ["-"] * 4
    with pytest.raises(ErroDeContrato, match=f"municipios_sem_dado diz que falta.*{NORONHA}"):
        coletar(tmp_path, Origem(valores))


# --- Somas ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("oficial, parcelas, arredondada, problema, situacao", [
    ("30", ["10", "20"], False, None, "iguais"),
    ("30", ["10", "20", "-", "...", ".."], False, None, "iguais"),
    ("31", ["10", "20"], False, "soma 30, total 31", ""),
    ("29", ["10", "20"], False, "soma 30, total 29", ""),
    ("0", ["0", "-"], False, None, "iguais"),
    # O valor da produção: meio por parcela e meio do total. Com duas parcelas, 1,5.
    ("31", ["10", "20"], True, None, "arredondamento"),
    ("29", ["10", "20", "-", "-", "-"], True, None, "arredondamento"),
    ("32", ["10", "20"], True, "soma 30, total 32", ""),
    ("28", ["10", "20", "-", "-", "-"], True, "soma 30, total 28", ""),
    # Com sigilo, o que se vê é no máximo o total.
    ("30", ["10", "20", "X"], False, None, "sigilo"),
    ("900", ["10", "20", "X"], False, None, "sigilo"),
    ("29", ["10", "20", "X"], False, "o que se vê soma 30, mais que o total 29", ""),
    ("29", ["10", "20", "X"], True, None, "sigilo"),
    ("28", ["10", "20", "X"], True, "mais que o total 28", ""),
    ("5", ["X", "X"], False, None, "sigilo"),
    # Total sem número.
    ("-", ["-", "-"], False, None, "sem_total"),
    ("-", [], False, None, "sem_total"),
    ("...", ["...", "-"], False, None, "sem_total"),
    ("-", ["10", "-"], False, "total '-', com número nas parcelas, que somam 10", ""),
    ("...", ["10"], False, "que somam 10", ""),
    ("..", ["10", ".."], True, "que somam 10", ""),
    # O zero escrito é um positivo arredondado: contradiz um total que diz que não há nada, ou que não se sabe.
    ("-", ["0", "-"], False, "com número nas parcelas, que somam 0", ""),
    ("...", ["0"], False, "que somam 0", ""),
    ("X", ["X", "-"], False, None, "sigilo"),
    ("X", ["10", "20", "X"], False, None, "sigilo"),
    ("X", ["-", "-"], False, "com 0 parcelas em sigilo", ""),
    ("X", ["10", "20"], False, "com 0 parcelas em sigilo", ""),
    ("-", ["X", "-"], False, "com 1 parcelas em sigilo", ""),
    # Total com número, mesmo o zero escrito, sem nenhum nos municípios e sem sigilo que explique.
    ("7", ["...", "-"], False, "total 7, sem nenhum número nas parcelas", ""),
    ("0", ["-", "-"], False, "total 0, sem nenhum número nas parcelas", ""),
    ("0", ["...", "-"], True, "total 0, sem nenhum número nas parcelas", ""),
    ("0", ["0", "-"], True, None, "iguais"),
    ("0", ["X", "-"], True, None, "sigilo"),
])
def test_soma_das_parcelas_contra_o_total_oficial(oficial, parcelas, arredondada, problema, situacao):
    achado, qual, _ = agro.conferir_soma(oficial, parcelas, arredondada)
    assert (achado is None) == (problema is None) and (problema or "") in (achado or "")
    if problema is None:
        assert qual == situacao


@pytest.mark.parametrize("tabela, categoria, totais, quem", [
    ("pam", "soja", {"51": ["600002", "600002", "4000006", "6000000"]}, "soja, quantidade_t, MT: soma 4000005, total 4000006"),
    ("pam", "soja", {"1": ["600212", "600202", "4000677", "6001050"]}, "soja, quantidade_t, Brasil: soma 4000676, total 4000677"),
    ("ppm", "bovinos", {"35": ["9121"]}, "bovinos, cabecas, SP: soma 9120, total 9121"),
    ("ppm", "bovinos", {"11": ["5"]}, "bovinos, cabecas, RO: total 5, sem nenhum número nas parcelas"),
])
def test_total_de_uf_ou_brasil_que_os_municipios_nao_dao_para(tmp_path, tabela, categoria, totais, quem):
    with pytest.raises(ErroDeContrato, match=f"soma das parcelas diferente do total oficial: .*{quem}"):
        coletar(tmp_path, Origem(totais={(tabela, categoria, 2025, l): x for l, x in totais.items()}))


def test_arredondamento_do_valor_passa_e_sai_contado(tmp_path):
    # SP tem dois municípios com valor (47 e 1003): cabem 1,5 de diferença.
    totais = {("pam", "soja", 2025, "35"): ["210", "200", "671", "1051"], ("pam", "soja", 2025, "1"): ["600212", "600202", "4000676", "6001051"]}
    somas = coletar(tmp_path, Origem(totais=totais))["tabelas"]["pam"]["anos"]["2025"]["somas"]
    assert somas["arredondamento"] == 2 and somas["maior_diferenca"] == 1          # os municípios contra SP e contra o Brasil
    totais["pam", "soja", 2025, "35"][3] = "1052"
    with pytest.raises(ErroDeContrato, match="soja, valor_mil_reais, SP: soma 1050, total 1052"):
        coletar(tmp_path, Origem(totais=totais))


def test_ufs_que_nao_dao_o_brasil_param_mesmo_quando_os_municipios_dao(tmp_path):
    # 4 municípios com valor deixam 2,5 de folga contra o Brasil; as 2 UFs, 1,5. Uma diferença de 2 só aparece nas UFs.
    with pytest.raises(ErroDeContrato, match="total oficial: 1 .*soja, valor_mil_reais, Brasil: soma 6001050, total 6001052"):
        coletar(tmp_path, Origem(totais={("pam", "soja", 2025, "1"): ["600212", "600202", "4000676", "6001052"]}))
    # Com um município em sigilo, os municípios só dizem que o total não é menor. As UFs, todas à vista, têm de dar o total.
    totais = {("ppm", "bovinos", 2025, "35"): ["9500"], ("ppm", "bovinos", 2025, "1"): ["50000"]}
    with pytest.raises(ErroDeContrato, match="total oficial: 1 .*bovinos, cabecas, Brasil: soma 49800, total 50000"):
        coletar(tmp_path, Origem(com("ppm", "bovinos", 2025, SANTOS, "X"), totais))


def test_total_tambem_em_sigilo_passa_e_nunca_vira_zero(tmp_path):
    totais = {("ppm", "bovinos", 2025, l): ["X"] for l in ("1", "35")}
    with pytest.raises(ErroDeContrato, match="Brasil sem número: .*bovinos, cabecas: 'X'"):
        coletar(tmp_path, Origem(com("ppm", "bovinos", 2025, SANTOS, "X"), totais))
    # Só a UF em sigilo: o Brasil continua com número, e as somas que passam por ela contam como sigilo.
    totais = {("ppm", "bovinos", 2025, "35"): ["X"], ("ppm", "bovinos", 2025, "1"): ["49800"]}
    ano = coletar(tmp_path, Origem(com("ppm", "bovinos", 2025, SANTOS, "X"), totais))["tabelas"]["ppm"]["anos"]["2025"]
    assert ano["somas"]["sigilo"] == 3 and ano["brasil"]["bovinos"] == {CABECAS: 49_800}


def test_sigilo_com_o_visivel_acima_do_total_para(tmp_path):
    valores = com("ppm", "bovinos", 2025, SANTOS, "X")
    # Santos em sigilo, e SP com menos bois do que os municípios que se veem.
    with pytest.raises(ErroDeContrato, match="bovinos, cabecas, SP: o que se vê soma 9120, mais que o total 9119"):
        coletar(tmp_path, Origem(valores, {("ppm", "bovinos", 2025, "35"): ["9119"]}))
    somas = coletar(tmp_path, Origem(valores, {("ppm", "bovinos", 2025, "35"): ["9500"], ("ppm", "bovinos", 2025, "1"): ["49800"]}))
    assert somas["tabelas"]["ppm"]["anos"]["2025"]["somas"]["sigilo"] == 2


# --- Unidades e relações --------------------------------------------------------------------------------------


@pytest.mark.parametrize("indice, razao", [(2, "rendimento_t_ha"), (3, "preco_reais_t")])
@pytest.mark.parametrize("fator", [1000, 0.001])
def test_unidade_trocada_sai_da_faixa_mesmo_com_a_soma_certa(tmp_path, indice, razao, fator):
    valores = valores_da_origem()
    valores["pam", "trigo", 2025][CAMPINAS] = ["10000", "9000", "27000", "34000"]
    valores["pam", "trigo", 2025][CAMPINAS][indice] = str(round(int(valores["pam", "trigo", 2025][CAMPINAS][indice]) * fator))
    with pytest.raises(ErroDeContrato, match=f"sugere troca de unidade: .*trigo, {razao}"):
        coletar(tmp_path, Origem(valores))


def test_rebanho_do_brasil_fora_da_faixa_para(tmp_path):
    valores = valores_da_origem()
    valores["ppm", "bovinos", 2025] = {c: ["-"] for c in MUNICIPIOS} | {SP: ["49"]}
    with pytest.raises(ErroDeContrato, match="sugere troca de unidade: .*bovinos, cabecas: 49, "):
        coletar(tmp_path, Origem(valores))


def test_valor_que_nao_cabe_na_coluna_para(tmp_path):
    with pytest.raises(ErroDeContrato, match=f"não cabe em 32 bits: .*soja, valor_mil_reais, {SORRISO}: 2147483648"):
        coletar(tmp_path, Origem(com("pam", "soja", 2025, SORRISO, "600000", "600000", "4000000", "2147483648")))


def test_area_colhida_maior_que_a_plantada_para(tmp_path):
    for textos in (["200", "201", "640", "1003"], ["-", "190", "640", "1003"]):
        with pytest.raises(ErroDeContrato, match=f"area_colhida_ha maior que area_plantada_ha: .*soja, {CAMPINAS}"):
            coletar(tmp_path, Origem(com("pam", "soja", 2025, CAMPINAS, *textos)))


def test_matrizes_acima_do_rebanho_param(tmp_path):
    with pytest.raises(ErroDeContrato, match=f"suinos_matrizes maior que suinos: .*cabecas, {CAMPINAS}: 701 e 700"):
        coletar(tmp_path, Origem(com("ppm", "suinos_matrizes", 2025, CAMPINAS, "701")))


def com_excecao(**mudanca):
    regras = copy.deepcopy(REGRAS)
    regras["tabelas"]["ppm"]["parte_maior_que_o_total"] = [{"categoria": "suinos_matrizes", "ano": 2025, "municipio": CAMPINAS, "parte": "701", "total": "700"} | mudanca]
    agro.validar(regras)
    return regras


def test_parte_maior_que_o_total_so_passa_na_celula_e_com_os_textos_declarados(tmp_path):
    # São Paulo com menos matrizes, para a UF continuar abaixo do total dela: a exceção é da célula, e não alcança a UF.
    valores = com("ppm", "suinos_matrizes", 2025, CAMPINAS, "701")
    with pytest.raises(ErroDeContrato, match="suinos_matrizes maior que suinos: .*cabecas, 35: 716 e 715"):
        coletar(tmp_path, Origem(valores), regras=com_excecao())
    valores["ppm", "suinos_matrizes", 2025][SP] = ["10"]
    origem = lambda: Origem(valores)
    resumo = coletar(tmp_path, origem(), regras=com_excecao())
    # O número sai como veio, e o resumo diz onde.
    assert ler(tmp_path, "ppm/suinos_matrizes.parquet")[2025, CAMPINAS][CABECAS] == 701
    anos = resumo["tabelas"]["ppm"]["anos"]
    assert anos["2025"]["partes_maiores_que_o_total"] == [{"categoria": "suinos_matrizes", "municipio": CAMPINAS}] and anos["2024"]["partes_maiores_que_o_total"] == []
    for outra in ({"ano": 2024}, {"municipio": SORRISO}, {"parte": "702"}, {"total": "699"}, {"total": "-"}):
        with pytest.raises(ErroDeContrato, match=f"suinos_matrizes maior que suinos: .*{CAMPINAS}: 701 e 700"):
            coletar(tmp_path, origem(), regras=com_excecao(**outra))


def test_parte_declarada_com_total_em_traco_passa_e_a_origem_corrigida_tambem(tmp_path):
    # São Paulo sem nenhum suíno e com 15 matrizes, como a origem faz numa das células reais.
    regras = com_excecao(municipio=SP, parte="15", total="-")
    ano = coletar(tmp_path, Origem(com("ppm", "suinos", 2025, SP, "-")), regras=regras)["tabelas"]["ppm"]["anos"]["2025"]
    assert ano["partes_maiores_que_o_total"] == [{"categoria": "suinos_matrizes", "municipio": SP}]
    ano = coletar(tmp_path, regras=regras)["tabelas"]["ppm"]["anos"]["2025"]
    assert ano["partes_maiores_que_o_total"] == []


def test_produto_antes_do_primeiro_ano_so_pode_ter_reticencias(tmp_path):
    coletar(tmp_path)
    acai = ler(tmp_path, "pam/acai.parquet")
    assert {l["sinal"] for (ano, _), l in acai.items() if ano == 2024} == {"..."} and acai[2025, SANTOS][QUANTIDADE] == 12
    with pytest.raises(ErroDeContrato, match="declara em desde: .*acai em 2024"):
        coletar(tmp_path, Origem(com("pam", "acai", 2024, SANTOS, "3", "3", "12", "30")))


def test_brasil_sem_numero_num_ano_que_devia_ter_para(tmp_path):
    valores = valores_da_origem()
    valores["pam", "trigo", 2025] = {c: ["..."] * 4 for c in valores["pam", "trigo", 2025]}
    with pytest.raises(ErroDeContrato, match="Brasil sem número: .*trigo"):
        coletar(tmp_path, Origem(valores))


# --- Arquivos -------------------------------------------------------------------------------------------------


def test_um_parquet_por_produto_e_por_rebanho_com_sha256_e_unidade_no_nome(tmp_path):
    resumo = coletar(tmp_path)
    assert set(resumo["arquivos"]) == {f"pam/{c}.parquet" for c in PAM["categorias"]} | {f"ppm/{c}.parquet" for c in PPM["categorias"]}
    for caminho, item in resumo["arquivos"].items():
        bruto = (tmp_path / "agro" / caminho).read_bytes()
        assert (len(bruto), hashlib.sha256(bruto).hexdigest()) == (item["bytes"], item["sha256"])
        t = pq.read_table(tmp_path / "agro" / caminho)
        chave, colunas = ("produto", AREAS) if caminho.startswith("pam") else ("rebanho", (CABECAS,))
        assert t.column_names == [chave, "codigo", "ano", *colunas, "sinal"]
        assert {str(t.schema.field(c).type) for c in colunas} == {"int32"} and str(t.schema.field("codigo").type) == "string"
        assert set(t[chave].to_pylist()) == {Path(caminho).stem}
        chaves = list(zip(t["ano"].to_pylist(), t["codigo"].to_pylist()))
        assert chaves == sorted(set(chaves)) and t.num_rows == item["linhas"] == (11 if chave == "produto" else 13)
        # Número ou sinal: nenhuma célula fica vazia sem dizer por quê.
        assert all(l["sinal"] or None not in [l[c] for c in colunas] for l in t.to_pylist())
        assert pq.ParquetFile(tmp_path / "agro" / caminho).metadata.row_group(0).column(0).compression == "UNCOMPRESSED"


def test_prazo_da_coleta_inteira(tmp_path):
    """Servidor lento é falha da fonte, e as tentativas de um pedido não passam do que resta. Sem prazo, nada muda."""
    origem, relogio, tempos = Origem(), iter(range(0, 10**6, 100)), []

    def lento(url, **opcoes):
        tempos.append(opcoes["tempo"])
        return origem(url, **opcoes)
    with pytest.raises(rede.ErroDeRede, match=r"a coleta passou do prazo de 10 min antes de https://servicodados.ibge.gov.br/.*: o servidor do IBGE está lento"):
        coletar(tmp_path, lento, prazo_s=600, relogio=lambda: next(relogio))
    # O relógio anda 100 s por pedido: restam 500, 400, 300, 200 e 100 s, um terço para cada tentativa.
    assert tempos == [500 / 3, 400 / 3, 100, 200 / 3, 100 / 3] and not (tmp_path / "agro").exists()
    tempos.clear()
    assert coletar(tmp_path, lento, prazo_s=10**9, relogio=lambda: 0) == json.loads((tmp_path / "agro" / agro.RESUMO).read_text(encoding="utf-8"))
    assert set(tempos) == {300}
    tempos.clear()
    coletar(tmp_path, lento, nome="sem-prazo")
    assert set(tempos) == {300}


def test_resumo_diz_fonte_cobertura_sinais_e_total_do_brasil(tmp_path):
    origem = Origem()
    resumo = coletar(tmp_path, origem)
    assert json.loads((tmp_path / "agro" / agro.RESUMO).read_text(encoding="utf-8")) == resumo
    assert resumo["coletado_em"] == "2026-12-24T05:00:00Z" and resumo["publicacao"] == REGRAS["publicacao"] and resumo["sinais"] == REAIS["sinais"]
    assert [p["url"] for p in resumo["pedidos"]] == [u for u in origem.pedidos if not u.endswith("/periodos")]
    assert all(re.fullmatch(r"[0-9a-f]{64}", p["sha256"]) and p["bytes"] and p["modificacao"] for p in resumo["pedidos"])
    pam = resumo["tabelas"]["pam"]["anos"]
    assert (pam["2024"]["municipios"], pam["2024"]["municipios_sem_dado"]) == (5, [NORONHA, NOVO])
    assert (pam["2025"]["municipios"], pam["2025"]["municipios_sem_dado"], pam["2025"]["modificacao"]) == (6, [NORONHA], "23/10/2026")
    assert pam["2025"]["brasil"]["soja"] == {PLANTADA: 600_212, COLHIDA: 600_202, QUANTIDADE: 4_000_676, VALOR: 6_001_050}
    assert pam["2024"]["brasil"]["acai"] == dict.fromkeys(AREAS, "...")
    # 6 municípios x 3 produtos: o que não é número está contado pelo sinal.
    assert pam["2025"]["celulas"][QUANTIDADE] == {"-": 11, "...": 1, "numero": 6}
    ppm = resumo["tabelas"]["ppm"]["anos"]["2025"]
    assert ppm["municipios_so_com_reticencias"] == [NORONHA] and ppm["celulas"][CABECAS] == {"-": 5, "...": 3, "numero": 13}
    # Só metadados e totais: nenhum valor por município.
    assert SORRISO not in json.dumps(resumo)


def test_municipio_com_numero_e_reticencias_na_mesma_linha_tem_dado(tmp_path):
    # Todas as linhas de São Paulo com `...`; numa delas, a área plantada tem número.
    valores = valores_da_origem()
    for categoria in PAM["categorias"]:
        valores["pam", categoria, 2025][SP] = ["..."] * 4
        valores["pam", categoria, 2025][SINOP] = ["..."] * 4
    valores["pam", "trigo", 2025][SP] = ["40", "...", "...", "..."]
    ano = coletar(tmp_path, Origem(valores))["tabelas"]["pam"]["anos"]["2025"]
    assert ano["municipios_so_com_reticencias"] == [SINOP]


def test_mesma_origem_da_os_mesmos_bytes(tmp_path):
    for nome in ("a", "b"):
        coletar(tmp_path, nome=nome)
    arquivos = lambda nome: {p.relative_to(tmp_path / nome).as_posix(): p.read_bytes() for p in (tmp_path / nome).rglob("*") if p.is_file()}
    assert arquivos("a") == arquivos("b") and len(arquivos("a")) == 7


def test_arquivo_acima_do_limite_do_celular_para_sem_tocar_na_pasta(tmp_path):
    resumo = coletar(tmp_path)
    antes = {p: p.read_bytes() for p in (tmp_path / "agro").rglob("*") if p.is_file()}
    regras = copy.deepcopy(REGRAS)
    regras["superficie"]["maximo_bytes_por_arquivo"] = 1000
    with pytest.raises(ErroDeContrato, match=r"pam/soja.parquet tem \d+ bytes, e o limite para o que o celular baixa inteiro é 1000"):
        coletar(tmp_path, regras=regras)
    # Quando o que não cabe é o último, os que vêm antes dele também não podem mudar.
    bovinos, soja = (pq.read_table(tmp_path / "agro" / c) for c in ("ppm/bovinos.parquet", "pam/soja.parquet"))
    tamanho = resumo["arquivos"]["pam/soja.parquet"]["bytes"]
    regras["superficie"]["maximo_bytes_por_arquivo"] = tamanho - 1
    with pytest.raises(ErroDeContrato, match=f"pam/soja.parquet tem {tamanho} bytes"):
        agro.gravar({"ppm/bovinos.parquet": bovinos.slice(0, 1), "pam/soja.parquet": soja}, {}, tmp_path / "agro", regras)
    assert {p: p.read_bytes() for p in (tmp_path / "agro").rglob("*") if p.is_file()} == antes


def test_gravacao_interrompida_nao_deixa_o_resumo_antigo(tmp_path):
    coletar(tmp_path)
    alvo = tmp_path / "agro" / "ppm" / "suinos.parquet"
    alvo.unlink()
    alvo.mkdir()                        # escrever aqui falha no meio, com os arquivos da PAM já trocados
    with pytest.raises(OSError):
        coletar(tmp_path)
    assert not (tmp_path / "agro" / agro.RESUMO).exists()


def test_contrato_reprovado_nao_grava_e_preserva_a_saida_anterior(tmp_path):
    coletar(tmp_path)
    antes = {p: p.read_bytes() for p in (tmp_path / "agro").rglob("*") if p.is_file()}
    ruim = Origem(com("ppm", "bovinos", 2025, SANTOS, "sem dado"))
    for nome in ("agro", "nova"):
        with pytest.raises((ErroDeContrato, ValueError)):
            coletar(tmp_path, ruim, nome)
    assert {p: p.read_bytes() for p in (tmp_path / "agro").rglob("*") if p.is_file()} == antes and not (tmp_path / "nova").exists()


def test_produto_que_saiu_do_catalogo_nao_deixa_arquivo_velho(tmp_path):
    coletar(tmp_path)
    regras = copy.deepcopy(REGRAS)
    del regras["tabelas"]["pam"]["categorias"]["trigo"]
    coletar(tmp_path, regras=regras)
    assert sorted(p.name for p in (tmp_path / "agro" / "pam").iterdir()) == ["acai.parquet", "soja.parquet"]


def test_cache_so_vale_enquanto_a_origem_e_a_copia_forem_as_mesmas(tmp_path):
    cache, dos_valores = tmp_path / "cache", lambda o: [u for u in o.pedidos if "variaveis" in u]
    primeira = coletar(tmp_path, cache=cache)
    origem = Origem()
    assert coletar(tmp_path, origem, cache=cache) == primeira and dos_valores(origem) == []
    # A origem revisou um ano de uma tabela: só ele é pedido de novo.
    origem = Origem()
    origem.modificacao["ppm"][2024] = "01/12/2026"
    coletar(tmp_path, origem, cache=cache)
    (pedido,) = dos_valores(origem)
    assert "/3939/periodos/2024/" in pedido
    # Cópia estragada: sem gzip, gzip de outra coisa, cortada, e com o cabeçalho certo e o miolo corrompido. E índice ilegível.
    copias = sorted(cache.glob("*.json.gz"))
    bom = copias[3].read_bytes()
    for copia, bruto in zip(copias, (b"nada", gzip.compress(b"[]"), copias[2].read_bytes()[:-30], bom[:10] + b"\xff" * (len(bom) - 10)), strict=True):
        copia.write_bytes(bruto)
    with pytest.raises(zlib.error):
        gzip.decompress(copias[3].read_bytes())
    origem = Origem()
    origem.modificacao["ppm"][2024] = "01/12/2026"
    coletar(tmp_path, origem, cache=cache)
    assert len(dos_valores(origem)) == 4 and not list(cache.glob("*.part"))
    (cache / agro.INDICE).write_text("{", encoding="utf-8")
    origem = Origem()
    coletar(tmp_path, origem, cache=cache)
    assert len(dos_valores(origem)) == 4


# --- Linha de comando e workflow ------------------------------------------------------------------------------


def test_linha_de_comando(tmp_path, monkeypatch, capsys):
    ibge = tmp_path / "ibge.json"
    ibge.write_text(json.dumps({"municipios": [{"codigo": c, "uf": u} for c, u in MUNICIPIOS.items()]}), encoding="utf-8")
    origem, original = Origem(), agro.coletar
    # O comando passa as regras do catálogo; a origem falsa só conhece as deste arquivo.
    monkeypatch.setattr(agro, "coletar", lambda municipios, saida, cache, regras: original(municipios, saida, cache, REGRAS, origem))
    comando = ["coletar", "--municipios", str(ibge), "--saida", str(tmp_path / "agro"), "--cache", str(tmp_path / "cache")]
    assert agro.main(comando) == 0
    texto = capsys.readouterr().out
    assert "pam 2025: 6 municípios, 0 só com `...`; somas iguais ao total: " in texto and "ppm 2025: 7 municípios, 1 só com `...`" in texto
    assert "6 Parquets, 72 linhas, " in texto
    origem.modificacao["pam"][2026] = "01/10/2027"
    assert agro.main(comando) == 1
    assert "::error title=Agropecuária, ErroDeContrato::" in capsys.readouterr().out
    monkeypatch.setattr(agro, "coletar", lambda *a: (_ for _ in ()).throw(rede.ErroDeRede("não respondeu")))
    assert agro.main(comando) == 1 and "ErroDeRede::não respondeu" in capsys.readouterr().out
    ibge.write_text('{"municipios": []}', encoding="utf-8")
    assert agro.main(comando) == 1 and "ErroDeContrato" in capsys.readouterr().out


def test_alcance_registra_recusa_e_falha_sem_parar(tmp_path, monkeypatch, capsys):
    def pedir(url, tentativas):
        assert tentativas == 1
        if "ipeadata" in url:
            raise rede.ErroDeRede("sem conexão")
        return resposta(b"", status=403 if "servicodados" in url else 200, cabecalhos={"Server": "cloudflare"})

    rotas = agro.alcance(pedir=pedir)
    assert set(rotas) == {"api_v3", "apisidra", "ftp", "ipeadata"}
    assert (rotas["api_v3"]["status"], rotas["ftp"]["status"], rotas["ipeadata"]["erro"]) == (403, 200, "sem conexão")
    monkeypatch.setattr(agro, "alcance", lambda: rotas)
    saida = tmp_path / "medicao" / "alcance.json"
    assert agro.main(["alcance", "--saida", str(saida)]) == 0
    assert json.loads(saida.read_text(encoding="utf-8")) == rotas
    assert "api_v3: HTTP 403 em 0.01 s" in capsys.readouterr().out


def test_medicao_e_manual_so_le_e_so_sobe_o_resumo():
    texto = (RAIZ / ".github" / "workflows" / "agropecuaria-medicao.yml").read_text(encoding="utf-8")
    w = yaml.safe_load(texto)
    assert w[True] == {"workflow_dispatch": None}                     # o YAML lê a chave "on" como true
    assert w["permissions"] == {"contents": "read"} and w["concurrency"] == {"group": "agropecuaria-medicao", "cancel-in-progress": False}
    (job,) = w["jobs"].values()
    assert job["runs-on"] == "ubuntu-latest" and job["timeout-minutes"] == 60 and "permissions" not in job
    comandos = "\n".join(p.get("run", "") for p in job["steps"])
    assert "pip install -r requirements.txt" in comandos and "requirements-sih" not in texto
    onde = [comandos.index(c) for c in ("pipeline.agropecuaria alcance --saida build/medicao/alcance.json", "pipeline coletar --saida build/coleta",
                                        "pipeline.agropecuaria coletar --municipios build/coleta/ibge.json --saida build/agropecuaria\n")]
    assert onde == sorted(onde)                                       # o alcance é medido antes de a coleta poder falhar
    # Não publica, não escreve no repositório, não usa segredo, e uma coleta reprovada deixa a execução vermelha.
    for proibido in ("deploy-pages", "upload-pages", "git push", "gh release", "secrets.", "github.token", "continue-on-error", "${{"):
        assert proibido not in texto, proibido
    (artefato,) = [p for p in job["steps"] if "upload-artifact" in p.get("uses", "")]
    assert artefato["if"] == "always()" and artefato["with"]["path"].split() == ["build/medicao/alcance.json", "build/agropecuaria/agropecuaria.json"]
    assert (artefato["with"]["if-no-files-found"], artefato["with"]["retention-days"]) == ("error", 30)


def test_coleta_com_a_malha_inteira_passa_por_todos_os_grupos(tmp_path):
    """As regras reais, com 5.571 municípios inventados e quase tudo `-`: confere a divisão em grupos e a montagem."""
    municipios = {c: dtb.UFS[c[:2]][0] for c in codigos()}
    regras = copy.deepcopy(REAIS)
    regras["anos"] = {"primeiro": 2025, "ultimo": 2025}
    for t in regras["tabelas"].values():
        t["municipios_sem_dado"] = {}
    produtor = codigos()[0]

    def pedir(url, **opcoes):
        caminho = unquote(url)
        t = next(t for t in regras["tabelas"].values() if f"/{t['tabela']}/" in caminho)
        if caminho.endswith("/periodos"):
            return resposta([{"id": "2025", "modificacao": "23/10/2026"}])
        ids = re.search(r"\[([\d,]+)\]$", caminho)[1].split(",")
        blocos = []
        for nome, v in t["variaveis"].items():
            resultados = []
            for id_ in ids:
                c = next(c for c in t["categorias"].values() if str(c["id"]) == id_)
                meio = {r: (f[0] * f[1]) ** 0.5 for r, f in c["faixas"].items()}
                valor = str(round(meio["cabecas"])) if nome == CABECAS else str(round(
                    {PLANTADA: 10_000, COLHIDA: 10_000, QUANTIDADE: 10_000 * meio["rendimento_t_ha"], VALOR: 10 * meio["rendimento_t_ha"] * meio["preco_reais_t"]}[nome]))
                lugares = {"1": valor} | {uf: valor if uf == produtor[:2] else "-" for uf in dtb.UFS} | {m: valor if m == produtor else "-" for m in municipios}
                resultados.append({"classificacoes": [{"id": str(t["classificacao"]["id"]), "categoria": {id_: c["nome"]}}],
                                   "series": [{"localidade": {"id": l, "nivel": {"id": {1: "N1", 2: "N3"}.get(len(l), "N6")}}, "serie": {"2025": x}} for l, x in lugares.items()]})
            blocos.append({"id": str(v["id"]), "variavel": v["nome"], "unidade": v["unidade"], "resultados": resultados})
        return resposta(blocos)

    resumo = agro.coletar(municipios, tmp_path / "agro", regras=regras, pedir=pedir, agora=AGORA)
    assert [len(t["anos"]["2025"]["brasil"]) for t in resumo["tabelas"].values()] == [len(t["categorias"]) for t in REAIS["tabelas"].values()]
    assert {a["linhas"] for a in resumo["arquivos"].values()} == {5571} and len(resumo["pedidos"]) == 5
