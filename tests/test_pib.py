"""PIB dos Municípios (pipeline/pib.py): catálogo, contrato da planilha, conferência com as Contas Regionais, cache e arquivos.

A origem é montada aqui, no formato da real: o .zip com a planilha .xlsx, a tabela .ods das Contas Regionais e a listagem da
pasta. Os valores são inventados. Sem rede e sem requirements-sih.txt.
"""
import ast
import copy
import hashlib
import io
import json
import re
import sys
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from conftest import ods_folhas, resposta, xlsx_de_teste

from pipeline import catalogo, dtb, pib, rede
from pipeline.contrato import ErroDeContrato

RAIZ = Path(__file__).resolve().parent.parent
REAIS = pib.carregar_regras()
AGORA = datetime(2026, 12, 24, 5, 0, tzinfo=timezone.utc)
SP, SANTOS, RIO, GUAMARE, NATAL, DF, MOJUI, BOA = ("3550308", "3548500", "3304557", "2404507", "2408102", "5300108", "1504752", "5101837")
MUNICIPIOS = {SP: "SP", SANTOS: "SP", RIO: "RJ", GUAMARE: "RN", NATAL: "RN", DF: "DF", MOJUI: "PA", BOA: "MT"}
PESSOAS = {SP: 12_000_000, SANTOS: 430_000, RIO: 6_700_000, GUAMARE: 15_000, NATAL: 890_000, DF: 3_000_000, MOJUI: 16_000}
ANOS = range(2020, 2024)
PARCELAS = REAIS["somas"][0]["parcelas"]
AGRO, INDUSTRIA, SERVICOS, ADMINISTRACAO = PARCELAS
VAB, IMPOSTOS, PIB, PER_CAPITA = "vab_total_mil_reais", "impostos_mil_reais", "pib_mil_reais", "pib_per_capita_reais"


def regras_de_teste():
    """As do catálogo, com menos anos e municípios e os limites de população do tamanho deste Brasil."""
    r = copy.deepcopy(REAIS)
    r["anos"] = {"primeiro": 2020, "ultimo": 2023}
    r["municipios_sem_dado"] = {MOJUI: {"nome": "Mojuí dos Campos", "ate": 2020}, BOA: {"nome": "Boa Esperança do Norte", "ate": 2023}}
    r["pib_negativo"] = {2021: [GUAMARE]}
    r["populacao_implicita"]["brasil"] = [15_000_000, 30_000_000]
    r["quebras"] = [q for q in r["quebras"] if q["a_partir_de"] == 2022]
    pib.validar(r)
    return r


REGRAS = regras_de_teste()


def linhas_da_origem():
    """{(ano, código): linha}, como a planilha traz: R$ mil com três casas, per capita em R$ com duas, e as parcelas vazias em
    2022 e 2023. Guamaré tem PIB negativo em 2021, e Mojuí dos Campos entra em 2021, sem agropecuária."""
    saida = {}
    for ano in ANOS:
        for i, (codigo, pessoas) in enumerate(PESSOAS.items()):
            if (ano, codigo) == (2020, MOJUI):
                continue
            pessoas = round(pessoas * (0.95 if ano >= 2022 else 1))        # a troca da base, que o catálogo declara
            linha = dict(zip(PARCELAS, (round(pessoas * f * (1 + (ano - 2020) / 10) + i / 1000, 3) for f in (0.5, 6.1, 14.3, 5.7))))
            if codigo == MOJUI:
                linha[AGRO] = 0
            if (ano, codigo) == (2021, GUAMARE):
                linha[INDUSTRIA] = -400_000.123
            linha[VAB] = round(sum(linha.values()), 3)
            linha[IMPOSTOS] = round(pessoas * 3.3 + 0.007, 3)
            linha[PIB] = round(linha[VAB] + linha[IMPOSTOS], 3)
            linha[PER_CAPITA] = round(linha[PIB] * 1000 / pessoas, 2)
            if ano >= 2022:
                linha |= dict.fromkeys((*PARCELAS, VAB, IMPOSTOS))
            saida[ano, codigo] = {"ano": ano, "codigo": int(codigo), "uf": MUNICIPIOS[codigo], **linha}
    return saida


COLUNAS = {**REGRAS["chave"], **{m: r["coluna"] for m, r in REGRAS["metricas"].items()}}


def como_no_excel(coluna):
    """O nome da coluna com as quebras de linha da planilha real."""
    return coluna.replace(", a preços correntes", ",\na preços correntes").replace(" (R$", "\n(R$")


def planilha(tmp_path, linhas, ordem=None, cabecalho=None, extras=True, nome="PIB dos Municípios - base de dados 2010-2023.xlsx"):
    """O .zip da origem. `ordem` são as colunas, e `cabecalho`, os nomes que elas levam."""
    ordem = ordem or list(COLUNAS)
    cabecalho = cabecalho or [como_no_excel(COLUNAS[c]) for c in ordem]
    folha = {1: [*cabecalho, *(["Nome do Município"] if extras else [])]}
    for n, linha in enumerate(linhas, start=2):
        folha[n] = [linha[c] for c in ordem] + (["Nome"] if extras else [])
    arquivo = xlsx_de_teste(tmp_path / "base.xlsx", folha)
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(nome, arquivo.read_bytes())
    return saida.getvalue()


def regionais_de(linhas):
    """{ano: {UF ou BR: R$ milhão}} que fecha com `linhas`."""
    somas = {ano: dict.fromkeys([*(s for s, _ in dtb.UFS.values()), "BR"], 0) for ano in ANOS}
    for (ano, codigo), linha in linhas.items():
        for lugar in (MUNICIPIOS[codigo], "BR"):
            somas[ano][lugar] += linha[PIB] / 1000
    return {ano: {lugar: round(v) for lugar, v in s.items()} for ano, s in somas.items()}


def regionais_zip(valores, unidade="Produto Interno Bruto (1 000 000 R$)", sem=()):
    numero = lambda n: f"{n:,}".replace(",", " ")
    nomes = {"BR": "Brasil"} | {sigla: nome for sigla, nome in dtb.UFS.values()}
    linhas = [["Tabela 1 - Produto Interno Bruto (valores correntes)"], ["Brasil, Grandes Regiões\ne\nUnidades da Federação", unidade],
              ["", *map(str, ANOS)]]
    linhas += [[nome, *(numero(valores[a][lugar]) for a in ANOS)] for lugar, nome in nomes.items() if lugar not in sem]
    linhas.insert(4, ["Norte", *(["1"] * len(ANOS))])                      # Grande Região: não é conferida
    linhas.append(["Fonte: IBGE"])
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w") as z:
        z.writestr("tab01.ods", ods_folhas([("Tabela1", linhas)]))
        z.writestr("tab02.ods", b"nao e lida")
    return saida.getvalue()


class Origem:
    """ftp.ibge.gov.br falso: conteúdo e Last-Modified por endereço, e os pedidos que chegaram."""

    def __init__(self, tmp_path, linhas=None, pastas=("2010_2013/", "2021/", "2022_2023/", "Notas_Metodologicas_2010/")):
        linhas = linhas or linhas_da_origem()
        coleta = REGRAS["coleta"]
        self.base = f"{coleta['origem']}{coleta['edicao']}/{coleta['arquivo']}"
        self.regionais = coleta["contas_regionais"]["url"]
        listagem = "".join(f'<tr><td><a href="{p}">{p}</a></td></tr>' for p in ("?C=N;O=D", *pastas)).encode()
        self.conteudo = {coleta["origem"]: listagem, self.base: planilha(tmp_path, linhas.values()), self.regionais: regionais_zip(regionais_de(linhas))}
        self.last_modified = dict.fromkeys(self.conteudo, "Tue, 23 Dec 2025 12:57:00 GMT")
        self.pedidos = []

    def __call__(self, url, metodo="GET", **opcoes):
        self.pedidos.append((metodo, url))
        if url not in self.conteudo:
            return resposta(b"Not Found", status=404)
        corpo = self.conteudo[url]
        cabecalhos = {"Content-Length": str(len(corpo))}
        if self.last_modified[url] is not None:
            cabecalhos["Last-Modified"] = self.last_modified[url]
        return resposta(b"" if metodo == "HEAD" else corpo, cabecalhos=cabecalhos)

    def baixados(self):
        return [u for m, u in self.pedidos if m == "GET" and u != REGRAS["coleta"]["origem"]]


def coletar(tmp_path, origem, nome="pib", **opcoes):
    return pib.coletar(MUNICIPIOS, tmp_path / nome, regras=REGRAS, pedir=origem, **{"agora": AGORA, **opcoes})


def ler(tmp_path, linhas, **opcoes):
    return pib.ler(planilha(tmp_path, linhas.values() if isinstance(linhas, dict) else linhas, **opcoes), REGRAS, MUNICIPIOS)[1]


# --- Catálogo -------------------------------------------------------------------------------------------------


def test_catalogo_do_pib_manda_publicar_fica_fora_do_geral_e_sem_supressao_com_o_motivo():
    assert REAIS["publicacao"] == {"site": True}
    assert REAIS["base"]["supressao"]["aplica"] is False and REAIS["base"]["supressao"]["motivo"].strip()
    assert not [b for b in catalogo.carregar()["bases"] if "pib" in b]
    # A unidade está no nome da métrica, no campo unidade e no nome da coluna da origem.
    assert {m: (r["unidade"], r["coluna"][-10:]) for m, r in REAIS["metricas"].items() if m in (PIB, PER_CAPITA)} == {
        PIB: ("R$ mil", "(R$ 1.000)"), PER_CAPITA: ("R$", " (R$ 1,00)")}


def test_catalogo_diz_o_que_a_medicao_da_fonte_real_achou():
    medido = json.loads((RAIZ / "docs" / "medicoes" / "resultados" / "pib_municipios.json").read_text(encoding="utf-8"))
    assert medido["edicao_mais_recente"] == REAIS["coleta"]["edicao"] + "/" and medido["anos"] == list(REAIS["anos"].values())
    assert set(REAIS["chave"].values()) | {m["coluna"] for m in REAIS["metricas"].values()} <= set(medido["planilha"]["cabecalho"])
    assert {m.removesuffix("_mil_reais").removesuffix("_reais"): r["casas"] for m, r in REAIS["metricas"].items()} == medido["casas_decimais"]
    for soma, diferencas in zip(REAIS["somas"], medido["diferencas_das_somas_mil_reais"].values()):
        assert soma["tolerancia"] == max(map(float, diferencas))
    pessoas = [a["populacao_implicita"] for a in medido["por_ano"].values()]
    minimo, maximo = REAIS["populacao_implicita"]["municipio"]
    assert minimo < min(p["menor_municipio"] for p in pessoas) and max(p["maior_municipio"] for p in pessoas) < maximo
    for ano, a in medido["por_ano"].items():
        assert a["da_dtb_sem_linha"] == sorted(pib._ausentes(int(ano), REAIS)) and a["fora_da_dtb"] == []
        assert a["pib_negativo"] == REAIS["pib_negativo"].get(int(ano), [])
        vazias = {c for c, v in a["colunas"].items() if v["vazias"]}
        assert vazias == ({m.removesuffix("_mil_reais") for m in REAIS["sem_dado"]["metricas"]} if int(ano) in REAIS["sem_dado"]["anos"] else set())
    assert not any("diferentes" in c or "so_na_sidra" in c or "so_na_planilha" in c for a in medido["sidra_5938"]["por_ano"].values() for c in a.values())


@pytest.mark.parametrize("estragar, mensagem", [
    (lambda r: r.update(versao=2), "versão 1"),
    (lambda r: r.pop("publicacao"), "publicacao só aceita site"),
    (lambda r: r["publicacao"].update(site="false"), "publicacao só aceita site"),
    (lambda r: r["publicacao"].update(releases=False), "publicacao só aceita site"),
    (lambda r: r.pop("superficie"), "superficie só aceita pasta"),
    (lambda r: r["superficie"].update(arquivo="x"), "superficie só aceita pasta"),
    *[(lambda r, p=p: r["superficie"].update(pasta=p), "superficie só aceita pasta") for p in (
        "../fora", "dados/..", "dados/../..", "dados/pib/..", "/dados/pib", "dados/pib/", "dados\\pib", "C:/pib", "pib", "dados/", "dados/PIB",
        "dados/pib\n", "", None, 1)],
    (lambda r: r["base"].pop("licenca"), "licenca"),
    (lambda r: r["base"].update(id="outra"), "base.id é ibge_pib_municipios"),
    (lambda r: r["base"]["supressao"].update(aplica=True), "supressao.aplica é false"),
    (lambda r: r["base"]["supressao"].update(motivo="  "), "precisa do motivo"),
    (lambda r: r["base"].pop("supressao"), "supressao.aplica é false"),
    (lambda r: r["coleta"].update(origem="https://exemplo.org/"), "coleta.origem"),
    (lambda r: r["coleta"].update(edicao=20222023), "entre aspas"),
    (lambda r: r["coleta"].update(edicao="2021"), "anos.ultimo"),
    (lambda r: r["coleta"].update(arquivo="base/base_de_dados_2010_2023_txt.zip"), "xlsx"),
    (lambda r: r["coleta"]["contas_regionais"].pop("unidade"), "contas_regionais"),
    (lambda r: r["metricas"].pop("pib_mil_reais"), "metricas precisa de"),
    # A mesma unidade em três lugares: um deles trocado não valida.
    (lambda r: r["metricas"][PIB].update(unidade="R$"), "a unidade é R\\$ mil"),
    (lambda r: r["metricas"][PIB].update(coluna="Produto Interno Bruto, a preços correntes (R$ 1,00)"), "termina em \\(R\\$ 1.000\\)"),
    (lambda r: r["metricas"][PER_CAPITA].update(unidade="R$ mil"), "a unidade é R\\$,"),
    (lambda r: r["metricas"].update(pib_dolares=dict(r["metricas"][PIB])), "termina em _mil_reais ou _reais"),
    (lambda r: r["metricas"][VAB].update(coluna=r["metricas"][IMPOSTOS]["coluna"]), "colunas repetidas"),
    (lambda r: r["sem_dado"].update(motivo=""), "sem_dado"),
    (lambda r: r["sem_dado"]["metricas"].append(PIB), "sem_dado"),
    (lambda r: r["sem_dado"].update(anos=[2024]), "sem_dado"),
    (lambda r: r["municipios_sem_dado"].update({5101837: {"nome": "x", "ate": 2023}}), "entre aspas"),
    (lambda r: r["somas"][1]["parcelas"].append(PER_CAPITA), "mesma unidade"),
    (lambda r: r["somas"][0].pop("tolerancia"), "tolerancia"),
    (lambda r: r.update(pib_negativo={2012: [2404507]}), "entre aspas"),
    (lambda r: r["populacao_implicita"].update(brasil=[200_000, 220_000_000]), "dez vezes"),
    (lambda r: r["quebras"][0].pop("ressalva"), "quebras"),
    (lambda r: r.update(ressalvas=[]), "ressalvas"),
    # O que a consulta mostra sai das métricas e das ressalvas daqui.
    (lambda r: r.pop("consulta"), "consulta.metricas"),
    (lambda r: r["consulta"]["metricas"].update(renda="renda_reais"), "consulta.metricas"),
    (lambda r: r["consulta"].update(precos_correntes="Outro texto."), "repetem uma das ressalvas"),
    (lambda r: r["consulta"]["notas"][0].update(anos=[2024]), "consulta.notas"),
    (lambda r: r["consulta"]["notas"][1].pop("resumo"), "consulta.notas"),
])
def test_catalogo_que_se_contradiz_nao_valida(estragar, mensagem):
    regras = copy.deepcopy(REAIS)
    estragar(regras)
    with pytest.raises(pib.ErroDeRegras, match=mensagem):
        pib.validar(regras)


def test_comando_publicacao_segue_o_catalogo_e_erro_nao_vira_false(tmp_path, monkeypatch, capsys):
    assert pib.publicar_no_site(REAIS) is True and pib.pasta_no_site(REAIS) == "dados/pib"
    assert pib.main(["publicacao"]) == 0
    assert capsys.readouterr().out == "publicar=true\n"
    texto, caminho = (RAIZ / "catalogo" / "pib.yaml").read_text(encoding="utf-8"), tmp_path / "pib.yaml"
    monkeypatch.setattr(pib, "CATALOGO", caminho)
    for troca, saida in (("{ site: true }", "publicar=true\n"), ("{ site: false }", "publicar=false\n"), ('{ site: "true" }', None), ("{ site: 1 }", None), ("{ site: [ }", None)):
        caminho.write_text(texto.replace("publicacao: { site: true }", f"publicacao: {troca}"), encoding="utf-8")
        assert pib.main(["publicacao"]) == (1 if saida is None else 0), troca
        lido = capsys.readouterr()
        # Nada em stdout quando há erro: o workflow grava stdout em $GITHUB_OUTPUT.
        assert (lido.out, "::error title=PIB, publicação::" in lido.err) == (saida or "", saida is None), troca
    caminho.unlink()
    assert pib.main(["publicacao"]) == 1 and capsys.readouterr().out == ""


@pytest.mark.parametrize("regras", [None, {}, {"publicacao": {"site": True}}, {"publicacao": {"site": True}, "superficie": {"pasta": "../x"}}])
def test_publicacao_e_pasta_nao_saem_de_regras_erradas(regras):
    for funcao in (pib.publicar_no_site, pib.pasta_no_site):
        with pytest.raises(pib.ErroDeRegras, match="catalogo/pib.yaml: (publicacao|superficie) só aceita"):
            funcao(regras)


def test_so_precisa_do_que_esta_em_requirements():
    importados = set()
    for no in ast.walk(ast.parse((RAIZ / "pipeline" / "pib.py").read_text(encoding="utf-8"))):
        if isinstance(no, ast.Import):
            importados |= {a.name.split(".")[0] for a in no.names}
        elif isinstance(no, ast.ImportFrom) and not no.level:
            importados.add(no.module.split(".")[0])
    assert importados - set(sys.stdlib_module_names) == {"pyarrow", "yaml"}


# --- Leitura da planilha --------------------------------------------------------------------------------------


def test_planilha_lida_pelo_nome_das_colunas_com_a_unidade_da_origem(tmp_path):
    origem = linhas_da_origem()
    linhas = ler(tmp_path, origem)
    assert [(l["codigo"], l["ano"]) for l in linhas] == sorted((c, a) for a, c in origem)
    for linha in linhas:
        esperada = origem[linha["ano"], linha["codigo"]]
        assert {m: linha[m] for m in REGRAS["metricas"]} == {m: esperada[m] for m in REGRAS["metricas"]}
        assert linha["pessoas"] == round(PESSOAS[linha["codigo"]] * (0.95 if linha["ano"] >= 2022 else 1))
    por_chave = {(l["ano"], l["codigo"]): l for l in linhas}
    # Negativo e zero são valores; vazio é ausência.
    assert por_chave[2021, GUAMARE][PIB] < 0 and por_chave[2021, GUAMARE][PER_CAPITA] < 0
    assert por_chave[2021, MOJUI][AGRO] == 0 and por_chave[2022, MOJUI][AGRO] is None
    # Outra ordem de colunas e de linhas dá o mesmo.
    assert ler(tmp_path, list(origem.values())[::-1], ordem=list(COLUNAS)[::-1]) == linhas


def test_codigo_e_celula_vazia_como_texto_tambem_valem(tmp_path):
    origem = linhas_da_origem()
    como_texto = [{c: "" if v is None else str(v) if c == "codigo" else v for c, v in l.items()} for l in origem.values()]
    assert ler(tmp_path, como_texto + [dict.fromkeys(COLUNAS, "")], extras=False) == ler(tmp_path, origem)


@pytest.mark.parametrize("trocar, mensagem", [
    ({PIB: "Produto Interno Bruto"}, r"faltam \['Produto Interno Bruto, a preços correntes \(R\$ 1.000\)'\]"),
    # A unidade faz parte do nome: a mesma coluna em R$ é outra coluna.
    ({PIB: "Produto Interno Bruto, \na preços correntes\n(R$ 1,00)"}, r"faltam \['Produto Interno Bruto, a preços correntes \(R\$ 1.000\)'\]"),
    ({"codigo": "Codigo do Municipio"}, r"faltam \['Código do Município'\]"),
    ({"uf": COLUNAS[PIB]}, r"faltam \['Sigla da Unidade da Federação'\] e se repetem \['Produto Interno Bruto, a preços correntes"),
    ({"uf": "Ano "}, r"se repetem \['Ano'\]"),
])
def test_cabecalho_com_coluna_faltando_ou_repetida_para(tmp_path, trocar, mensagem):
    with pytest.raises(ErroDeContrato, match=mensagem):
        ler(tmp_path, linhas_da_origem(), cabecalho=[trocar.get(c, COLUNAS[c]) for c in COLUNAS])


def test_coluna_repetida_que_o_catalogo_nao_usa_tambem_para(tmp_path):
    with pytest.raises(ErroDeContrato, match=r"se repetem \['Nome do Município'\]"):
        ler(tmp_path, linhas_da_origem(), ordem=[*COLUNAS, "ano"], cabecalho=[*COLUNAS.values(), "Nome do Município"])


@pytest.mark.parametrize("chave, mudar, mensagem", [
    ((2021, SANTOS), {"codigo": 9999999}, "município fora da DTB: 1 .*'9999999'"),
    ((2021, SANTOS), {"codigo": 354850}, "município fora da DTB: 1 .*'354850'"),
    ((2021, SANTOS), {"codigo": None}, "município fora da DTB: 1"),
    ((2021, SANTOS), {"codigo": int(RIO), "uf": "RJ"}, f"ano e município repetidos: 1 .*{RIO} em 2021"),
    ((2021, SANTOS), {"uf": "RJ"}, f"UF diferente da DTB: 1 .*{SANTOS} em 2021: 'RJ'"),
    ((2021, SANTOS), {"ano": 2024}, "ano fora de 2020 a 2023: 1 .*2024"),
    ((2021, SANTOS), {"ano": "2021"}, "ano fora de 2020 a 2023: 1 .*'2021'"),
    # Ausência onde devia haver valor, e valor onde o catálogo diz que não há: nem o zero passa por ausência.
    ((2021, SANTOS), {AGRO: None}, f"{AGRO} vazia: 1"),
    ((2021, SANTOS), {PIB: ""}, f"{PIB} vazia: 1"),
    ((2022, SANTOS), {AGRO: 0}, f"{AGRO} com valor, num ano que o catálogo declara sem dado: 1"),
    ((2023, SANTOS), {VAB: 1234.5}, f"{VAB} com valor, num ano que o catálogo declara sem dado: 1"),
    ((2022, SANTOS), {IMPOSTOS: "..."}, f"{IMPOSTOS} com valor, num ano que o catálogo declara sem dado: 1"),
    ((2023, SANTOS), {PIB: None}, f"{PIB} vazia: 1"),
    *[((2021, SANTOS), {PIB: valor}, f"{PIB} que não é número: 1") for valor in ("...", "-", "X", "1.234,5", "0", True)],
    *[((2021, SANTOS), {PIB: valor}, f"{PIB} que não é número finito: 1") for valor in (float("nan"), float("inf"), float("-inf"))],
    ((2021, SANTOS), {PIB: 123.4567}, f"{PIB} com mais de 3 casas decimais: 1"),
    ((2021, SANTOS), {PER_CAPITA: 123.456}, f"{PER_CAPITA} com mais de 2 casas decimais: 1"),
])
def test_linha_fora_do_contrato_para_e_diz_onde(tmp_path, chave, mudar, mensagem):
    linhas = linhas_da_origem()
    linhas[chave] |= mudar
    with pytest.raises(ErroDeContrato, match=mensagem):
        ler(tmp_path, linhas)


def test_desvios_de_linhas_diferentes_saem_num_erro_so(tmp_path):
    linhas = linhas_da_origem()
    linhas[2020, SP]["uf"] = "MG"
    linhas[2021, RIO][SERVICOS] = "..."
    linhas[2023, DF][PER_CAPITA] = None
    with pytest.raises(ErroDeContrato) as erro:
        ler(tmp_path, linhas)
    for trecho in ("UF diferente da DTB", f"{SERVICOS} que não é número", f"{PER_CAPITA} vazia"):
        assert trecho in str(erro.value)


def test_arredondamento_medido_passa_e_um_milesimo_a_mais_nao(tmp_path):
    def com(metrica, delta):
        linhas = linhas_da_origem()
        linha = linhas[2020, SANTOS]
        linha[metrica] = round(linha[metrica] + delta, 3)
        return linhas

    # Mexer numa parcela só muda a soma do valor adicionado; nos impostos, só a do PIB.
    for metrica, delta in ((INDUSTRIA, 0.002), (INDUSTRIA, -0.002), (IMPOSTOS, 0.001), (IMPOSTOS, -0.001)):
        assert len(ler(tmp_path, com(metrica, delta))) == 27
    for metrica, delta, total in ((INDUSTRIA, 0.003, VAB), (INDUSTRIA, -0.003, VAB), (IMPOSTOS, 0.002, PIB), (IMPOSTOS, -50.0, PIB)):
        with pytest.raises(ErroDeContrato, match=f"{total} diferente da soma das parcelas: 1 .*{SANTOS} em 2020: {abs(delta):.3f} R\\$ mil"):
            ler(tmp_path, com(metrica, delta))


def test_pib_negativo_so_onde_o_catalogo_declara(tmp_path):
    linhas = linhas_da_origem()
    linha = linhas[2020, GUAMARE]
    linha[INDUSTRIA] -= 2_000_000
    linha[VAB] = round(sum(linha[p] for p in PARCELAS), 3)
    linha[PIB] = round(linha[VAB] + linha[IMPOSTOS], 3)
    linha[PER_CAPITA] = round(linha[PIB] * 1000 / PESSOAS[GUAMARE], 2)
    with pytest.raises(ErroDeContrato, match=f"{PIB} negativo que o catálogo não declara: 1 .*{GUAMARE} em 2020"):
        ler(tmp_path, linhas)


# --- Unidade, cobertura e conjunto ----------------------------------------------------------------------------


def test_troca_de_r_mil_por_r_e_o_contrario_param(tmp_path):
    casos = [({m: 1000 for m in REGRAS["metricas"] if m != PER_CAPITA}, "em pib_mil_reais e pib_per_capita_reais fora de 500 a 15000000"),
             ({PER_CAPITA: 1000}, "população implícita em .* fora de"), ({m: 0.001 for m in REGRAS["metricas"] if m != PER_CAPITA}, "população implícita em .* fora de")]
    for fatores, mensagem in casos:
        linhas = linhas_da_origem()
        for linha in linhas.values():
            linha |= {m: round(linha[m] * f, 3 if m != PER_CAPITA else 2) for m, f in fatores.items() if linha[m] is not None}
        with pytest.raises(ErroDeContrato, match=mensagem):
            ler(tmp_path, linhas)


def test_um_municipio_so_em_outra_unidade_nao_passa_pelas_contas_regionais(tmp_path):
    # Em 2022 não há parcelas para conferir, e 15 mil habitantes vezes mil ainda é uma população possível.
    linhas = linhas_da_origem()
    certas = regionais_de(linhas)
    linhas[2022, GUAMARE][PIB] = round(linhas[2022, GUAMARE][PIB] * 1000, 3)
    lidas = ler(tmp_path, linhas)
    with pytest.raises(ErroDeContrato, match="soma dos municípios diferente do PIB das Contas Regionais: 2 .*RN em 2022"):
        pib.conferir_conjunto(lidas, certas, REGRAS, MUNICIPIOS)


def test_per_capita_que_nao_da_uma_populacao_inteira_para(tmp_path):
    linhas = linhas_da_origem()
    linhas[2023, MOJUI][PER_CAPITA] = round(linhas[2023, MOJUI][PER_CAPITA] * 1.00003, 2)     # 15.200 pessoas virariam 15.199,5
    with pytest.raises(ErroDeContrato, match=f"não dão uma população inteira: 1 .*{MOJUI} em 2023"):
        ler(tmp_path, linhas)


def test_cobertura_e_a_da_dtb_menos_o_que_o_catalogo_declara(tmp_path):
    linhas = linhas_da_origem()
    del linhas[2022, SANTOS]
    with pytest.raises(ErroDeContrato, match=f"município da DTB sem linha, que municipios_sem_dado não declara: 1 .*{SANTOS} em 2022"):
        ler(tmp_path, linhas)
    linhas = linhas_da_origem()
    linhas[2023, BOA] = linhas[2023, SANTOS] | {"codigo": int(BOA), "uf": "MT"}
    with pytest.raises(ErroDeContrato, match=f"município que municipios_sem_dado diz que falta, com linha: 1 .*{BOA} em 2023"):
        ler(tmp_path, linhas)


def test_conjunto_confere_uf_populacao_e_quebras(tmp_path):
    origem = linhas_da_origem()
    linhas, regionais = ler(tmp_path, origem), regionais_de(origem)
    conferido = pib.conferir_conjunto(linhas, regionais, REGRAS, MUNICIPIOS)
    assert list(conferido) == list(ANOS) and conferido[2022]["variacao_da_populacao_pct"] == -5.0 and conferido[2020]["variacao_da_populacao_pct"] is None
    assert all(c["contas_regionais"]["maior_diferenca_milhoes"] <= 0.5 for c in conferido.values())
    errada = copy.deepcopy(regionais)
    errada[2023]["SP"] += 1
    with pytest.raises(ErroDeContrato, match="soma dos municípios diferente do PIB das Contas Regionais: 1 .*SP em 2023"):
        pib.conferir_conjunto(linhas, errada, REGRAS, MUNICIPIOS)
    del errada[2023]["SP"]
    with pytest.raises(ErroDeContrato, match=r"2023 sem \['SP'\]"):
        pib.conferir_conjunto(linhas, errada, REGRAS, MUNICIPIOS)
    sem_quebra = copy.deepcopy(REGRAS)
    sem_quebra["quebras"] = []
    with pytest.raises(ErroDeContrato, match="varia mais de 1.5% sem estar em quebras: 1 .*-5.00% em 2022"):
        pib.conferir_conjunto(linhas, regionais, sem_quebra, MUNICIPIOS)
    limites = copy.deepcopy(REGRAS)
    limites["populacao_implicita"]["brasil"] = [185_000_000, 220_000_000]
    with pytest.raises(ErroDeContrato, match="população implícita no Brasil fora de 185000000 a 220000000: 4"):
        pib.conferir_conjunto(linhas, regionais, limites, MUNICIPIOS)


def test_folga_da_soma_por_uf_e_o_arredondamento_dela_mais_o_dos_municipios(tmp_path):
    # SP tem dois municípios aqui: meio milhão de reais do total oficial, mais R$ 0,50 de cada um.
    origem = linhas_da_origem()
    linhas, regionais = ler(tmp_path, origem), regionais_de(origem)
    alvo = next(l for l in linhas if (l["ano"], l["codigo"]) == (2023, SANTOS))
    outro = next(l for l in linhas if (l["ano"], l["codigo"]) == (2023, SP))
    for reais, passa in ((500_000, True), (500_001, True), (500_002, False), (-500_001, True), (-500_002, False)):
        alvo[PIB] = round((regionais[2023]["SP"] * 1_000_000 + reais) / 1000 - outro[PIB], 3)
        # O Brasil acompanha a UF, para que só ela esteja em jogo.
        no_brasil = {**regionais, 2023: regionais[2023] | {"BR": round(sum(l[PIB] for l in linhas if l["ano"] == 2023) / 1000)}}
        if passa:
            pib.conferir_conjunto(linhas, no_brasil, REGRAS, MUNICIPIOS)
        else:
            with pytest.raises(ErroDeContrato, match="soma dos municípios diferente do PIB das Contas Regionais: 1 .*SP em 2023: 0.500002"):
                pib.conferir_conjunto(linhas, no_brasil, REGRAS, MUNICIPIOS)


def test_tabela_das_contas_regionais_pelo_nome_da_uf_e_na_unidade_do_catalogo():
    valores = regionais_de(linhas_da_origem())
    assert pib.ler_regionais(regionais_zip(valores), REGRAS) == valores
    with pytest.raises(ErroDeContrato, match="não diz que está em"):
        pib.ler_regionais(regionais_zip(valores, unidade="Produto Interno Bruto (1 000 R$)"), REGRAS)
    with pytest.raises(ErroDeContrato, match="tab01.ods não pôde ser lida"):
        pib.ler_regionais(b"PK nada", REGRAS)
    sem_ac = pib.ler_regionais(regionais_zip(valores, sem=("AC",)), REGRAS)
    assert "AC" not in sem_ac[2020] and len(sem_ac[2020]) == 27


# --- Origem, cache e arquivos ---------------------------------------------------------------------------------


def test_edicao_nova_na_origem_para_antes_de_baixar(tmp_path):
    origem = Origem(tmp_path, pastas=("2021/", "2022_2023/", "2024/"))
    with pytest.raises(ErroDeContrato, match=r"edição mais nova que a 2022_2023 do catálogo: \['2024'\]"):
        coletar(tmp_path, origem)
    assert origem.baixados() == [] and not (tmp_path / "pib").exists()
    with pytest.raises(ErroDeContrato, match="a pasta 2022_2023/ não está mais em"):
        coletar(tmp_path, Origem(tmp_path, pastas=("2021/",)))


@pytest.mark.parametrize("corpo, mensagem", [
    (b"<html>manutencao</html>", "o arquivo da origem não abre"),
    ("sem planilha", "esperava uma planilha .xlsx no .zip, achei 0"),
    ("xlsx falso", "o arquivo da origem não abre|não pôde ser lida"),
    ("cortada", "não pôde ser lida"),
    ("sem folha", "não pôde ser lida .*falta xl/worksheets/sheet1.xml no pacote"),
])
def test_arquivo_que_nao_e_a_planilha_para(tmp_path, corpo, mensagem):
    if isinstance(corpo, str):
        dados = {"sem planilha": ("base.txt", b"x"), "xlsx falso": ("base.xlsx", b"nao e xlsx"), "cortada": ("base.xlsx", None), "sem folha": ("base.xlsx", None)}[corpo]
        if dados[1] is None:
            planilha(tmp_path, linhas_da_origem().values())
            interno = io.BytesIO()
            with zipfile.ZipFile(tmp_path / "base.xlsx") as velho, zipfile.ZipFile(interno, "w") as novo:
                for m in velho.infolist():
                    if corpo == "sem folha" and m.filename.endswith("sheet1.xml"):
                        continue
                    conteudo = velho.read(m)
                    novo.writestr(m.filename, conteudo[:len(conteudo) // 2] if m.filename.endswith("sheet1.xml") else conteudo)
            dados = ("base.xlsx", interno.getvalue())
        saida = io.BytesIO()
        with zipfile.ZipFile(saida, "w") as z:
            z.writestr(*dados)
        corpo = saida.getvalue()
    with pytest.raises(ErroDeContrato, match=mensagem):
        pib.ler(corpo, REGRAS, MUNICIPIOS)


@pytest.mark.parametrize("onde, levanta", [("conteúdo", zlib.error), ("nome", UnicodeDecodeError), ("tipo", NotImplementedError)])
def test_zip_estragado_por_dentro_e_falha_da_fonte(tmp_path, onde, levanta):
    """O índice do .zip abre, e um arquivo dele não: o zipfile levanta erros que não são BadZipFile."""
    def estragar(dados, nome):
        saida = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(dados)) as velho, zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as novo:
            novo.writestr(nome, velho.read(nome))
            inicio = novo.getinfo(nome).header_offset
        fora = bytearray(saida.getvalue())
        tamanho = int.from_bytes(fora[inicio + 26:inicio + 28], "little")
        if onde == "conteúdo":
            fora[inicio + 30 + tamanho:inicio + 90 + tamanho] = b"\xff" * 60
        elif onde == "nome":
            fora[inicio + 7] |= 0x08                                  # diz que o nome é UTF-8, e ele não é
            fora[inicio + 30:inicio + 30 + tamanho] = b"\xff" * tamanho
        else:
            indice = fora.rindex(b"PK\x01\x02")
            fora[indice + 8] |= 0x20                                  # "compressed patched data", que o zipfile não lê
        with pytest.raises(levanta), zipfile.ZipFile(io.BytesIO(bytes(fora))) as z:
            z.read(nome)
        return bytes(fora)
    with pytest.raises(ErroDeContrato, match="PIB dos Municípios: .* não (abre|pôde ser lida)"):
        pib.ler(estragar(planilha(tmp_path, linhas_da_origem().values(), nome="base.xlsx"), "base.xlsx"), REGRAS, MUNICIPIOS)
    with pytest.raises(ErroDeContrato, match="Contas Regionais: tab01.ods não pôde ser lida"):
        pib.ler_regionais(estragar(regionais_zip(regionais_de(linhas_da_origem())), "tab01.ods"), REGRAS)


def test_arquivos_gravados_com_sha256_chave_unica_e_unidade_no_nome(tmp_path):
    origem = Origem(tmp_path)
    resumo = coletar(tmp_path, origem)
    pasta = tmp_path / "pib"
    assert sorted(p.name for p in pasta.iterdir()) == ["pib.json", "pib.parquet"]
    assert json.loads((pasta / "pib.json").read_text(encoding="utf-8")) == resumo
    bruto = (pasta / "pib.parquet").read_bytes()
    assert resumo["arquivos"] == {"pib.parquet": {"linhas": 27, "bytes": len(bruto), "sha256": hashlib.sha256(bruto).hexdigest()}}
    tabela, meta = pq.read_table(pasta / "pib.parquet"), pq.read_metadata(pasta / "pib.parquet")
    assert tabela.schema.names == ["codigo", "ano", *REGRAS["metricas"]]
    assert [str(t) for t in tabela.schema.types] == ["string", "int16", *["double"] * 8]
    assert {meta.row_group(0).column(c).compression for c in range(meta.num_columns)} == {"UNCOMPRESSED"}
    linhas = tabela.to_pylist()
    chaves = [(l["codigo"], l["ano"]) for l in linhas]
    assert chaves == sorted(set(chaves)) and all(re.fullmatch(r"\d{7}", c) for c, _ in chaves)
    # O que está no arquivo é o que está na origem, e vazio saiu nulo.
    da_origem = linhas_da_origem()
    assert all(l[m] == da_origem[l["ano"], l["codigo"]][m] for l in linhas for m in REGRAS["metricas"])
    assert all((l[AGRO] is None) == (l["ano"] >= 2022) for l in linhas)


def test_resumo_diz_fonte_cobertura_soma_e_o_que_falta(tmp_path):
    origem = Origem(tmp_path)
    resumo, linhas = coletar(tmp_path, origem), linhas_da_origem()
    assert resumo["publicavel"] is True and resumo["publicacao"] == REGRAS["publicacao"] and resumo["coletado_em"] == "2026-12-24T05:00:00Z"
    dados = origem.conteudo[origem.base]
    assert resumo["fonte"] == {"url": origem.base, "bytes": len(dados), "last_modified": "Tue, 23 Dec 2025 12:57:00 GMT", "coletado_em": "2026-12-24T05:00:00Z",
                               "sha256": hashlib.sha256(dados).hexdigest(), "edicao": "2022_2023", "planilha": "PIB dos Municípios - base de dados 2010-2023.xlsx"}
    assert resumo["conferencia"]["url"] == origem.regionais and resumo["supressao"]["aplica"] is False and resumo["ressalvas"] == REGRAS["ressalvas"]
    anos = resumo["anos"]
    assert {a: (i["municipios"], i["municipios_sem_dado"]) for a, i in anos.items()} == {
        "2020": (6, [MOJUI, BOA]), "2021": (7, [BOA]), "2022": (7, [BOA]), "2023": (7, [BOA])}
    for ano, item in anos.items():
        assert item["brasil"][PIB] == pytest.approx(sum(l[PIB] for (a, _), l in linhas.items() if a == int(ano)), abs=0.0005)
        assert PER_CAPITA not in item["brasil"]
        assert item["metricas_sem_dado"] == ([m for m in REGRAS["metricas"] if m not in (PIB, PER_CAPITA)] if int(ano) >= 2022 else [])
        assert not set(item["metricas_sem_dado"]) & set(item["brasil"])


def test_mesma_origem_da_os_mesmos_bytes(tmp_path):
    origem = Origem(tmp_path)
    a = coletar(tmp_path, origem, "a")
    b = coletar(tmp_path, origem, "b", agora=datetime(2027, 1, 2, tzinfo=timezone.utc))
    assert (tmp_path / "a" / "pib.parquet").read_bytes() == (tmp_path / "b" / "pib.parquet").read_bytes()
    data = lambda r: json.loads(json.dumps(r).replace(r["coletado_em"], "x"))
    assert a != b and data(a) == data(b)


def test_cache_so_vale_enquanto_a_origem_e_a_copia_forem_as_mesmas(tmp_path):
    origem, cache = Origem(tmp_path), tmp_path / "cache"

    def rodada():
        origem.pedidos.clear()
        resumo = coletar(tmp_path, origem, cache=cache)
        return origem.baixados(), resumo

    baixados, primeiro = rodada()
    assert baixados == [origem.base, origem.regionais]
    baixados, segundo = rodada()
    assert baixados == [] and segundo == primeiro and ("HEAD", origem.base) in origem.pedidos      # a origem é consultada sempre
    copia = cache / origem.regionais.rsplit("/", 1)[-1]
    copia.write_bytes(copia.read_bytes()[:-1] + b"x")
    assert rodada()[0] == [origem.regionais]
    origem.last_modified[origem.base] = "Wed, 24 Dec 2025 10:00:00 GMT"
    baixados, terceiro = rodada()
    assert baixados == [origem.base] and terceiro["fonte"]["last_modified"] == "Wed, 24 Dec 2025 10:00:00 GMT"
    (cache / "indice.json").write_text("{", encoding="utf-8")
    assert rodada()[0] == [origem.base, origem.regionais]
    # Sem o cache, nada é guardado, e a consulta por HEAD não é feita.
    origem.pedidos.clear()
    coletar(tmp_path, origem, "sem-cache")
    assert {m for m, _ in origem.pedidos} == {"GET"}


def test_contrato_reprovado_nao_grava_e_preserva_a_saida_anterior(tmp_path):
    coletar(tmp_path, Origem(tmp_path))
    antes = {p.name: p.read_bytes() for p in (tmp_path / "pib").iterdir()}
    linhas = linhas_da_origem()
    linhas[2021, SANTOS][PIB] = "..."
    ruim = Origem(tmp_path)
    ruim.conteudo[ruim.base] = planilha(tmp_path, linhas.values())
    for nome in ("pib", "nova"):
        with pytest.raises(ErroDeContrato, match=f"{PIB} que não é número"):
            coletar(tmp_path, ruim, nome)
    assert {p.name: p.read_bytes() for p in (tmp_path / "pib").iterdir()} == antes and not (tmp_path / "nova").exists()


def test_arquivo_cortado_ou_ausente_na_origem_para(tmp_path):
    origem = Origem(tmp_path)
    cortar = lambda url, metodo="GET", **o: (lambda r: rede.Resposta(r.status, r.cabecalhos, r.corpo[:-5] if url == origem.base else r.corpo, 0.1))(origem(url, metodo))
    with pytest.raises(ErroDeContrato, match="bytes recebidos de"):
        coletar(tmp_path, cortar)
    del origem.conteudo[origem.regionais]
    for cache in (None, tmp_path / "cache"):
        with pytest.raises(ErroDeContrato, match="HTTP 404 em .*Especiais_2010_2023_ods.zip"):
            coletar(tmp_path, origem, cache=cache)
    assert not (tmp_path / "pib").exists()


def test_last_modified_ausente_ou_invalido_reprova_na_coleta(tmp_path):
    for alvo_nome in ("base", "regionais"):
        for valor in (None, "", "ontem", "2025-13-40T00:00:00Z"):
            origem = Origem(tmp_path)
            origem.last_modified[getattr(origem, alvo_nome)] = valor
            with pytest.raises(ErroDeContrato, match="sem cabeçalho Last-Modified válido"):
                coletar(tmp_path, origem)
    assert not (tmp_path / "pib").exists()


def test_zip_cifrado_vira_erro_de_contrato_no_pib(tmp_path):
    def cifrar(bruto: bytes) -> bytes:
        dados = bytearray(bruto)
        dados[6] |= 1
        cd = dados.find(b"PK\x01\x02")
        dados[cd + 8] |= 1
        return bytes(dados)

    for alvo_nome in ("base", "regionais"):
        origem = Origem(tmp_path)
        alvo = getattr(origem, alvo_nome)
        origem.conteudo[alvo] = cifrar(origem.conteudo[alvo])
        with pytest.raises(ErroDeContrato):
            coletar(tmp_path, origem)
    assert not (tmp_path / "pib").exists()


# --- Linha de comando -----------------------------------------------------------------------------------------


def test_linha_de_comando(tmp_path, monkeypatch, capsys):
    ibge = tmp_path / "ibge.json"
    ibge.write_text(json.dumps({"municipios": [{"codigo": c, "uf": u} for c, u in MUNICIPIOS.items()]}), encoding="utf-8")
    origem, original = Origem(tmp_path), pib.coletar
    monkeypatch.setattr(pib, "coletar", lambda municipios, saida, cache, regras: original(municipios, saida, cache, REGRAS, origem))
    comando = ["coletar", "--municipios", str(ibge), "--saida", str(tmp_path / "pib"), "--cache", str(tmp_path / "cache")]
    assert pib.main(comando) == 0
    texto = capsys.readouterr().out
    assert "2023: 7 municípios, PIB de R$ " in texto and "sem dado em 6 métricas" in texto and "pib.parquet: 27 linhas" in texto
    origem.conteudo[origem.base] = b"nada"
    assert pib.main(comando) == 1
    assert "::error title=PIB, ErroDeContrato::" in capsys.readouterr().out
    monkeypatch.setattr(pib, "coletar", lambda *a: (_ for _ in ()).throw(rede.ErroDeRede("não respondeu")))
    assert pib.main(comando) == 1 and "ErroDeRede::não respondeu" in capsys.readouterr().out
    for conteudo in ('{"municipios": []}', "{", '{"outra": 1}'):
        ibge.write_text(conteudo, encoding="utf-8")
        assert pib.main(comando) == 1 and "ErroDeContrato" in capsys.readouterr().out
