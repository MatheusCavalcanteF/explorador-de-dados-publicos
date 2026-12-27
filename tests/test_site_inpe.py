"""Página do município com o desmatamento e os focos de queimada, no build local (--inpe-local), sobre Parquets sintéticos.

Os arquivos saem de inpe.coletar(), com a origem falsa de test_inpe.py e um país de seis municípios: o formato é o da coleta, e não uma cópia
feita aqui. As regras são as do catálogo, com os biomas, os anos e os totais desse país. Sem rede e sem requirements-sih.txt.
"""
import copy
import json
import re
from decimal import Decimal
from pathlib import Path
from unittest import mock

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import test_inpe as origem_falsa
import yaml
from conftest import NOMES_UF, com_fechos
from test_inpe import ACU, MT, NOVO, RO
from test_site import coleta
from test_site_agropecuaria import agro_sintetica
from test_site_cnes import cnes_sintetico
from test_site_educacao import educacao_sintetica
from test_site_pib import Pagina, pib_sintetico
from test_site_siconfi import siconfi_sintetico
from test_site_sim_sinasc import sim_sinasc_sintetico
from test_site_tse import tse_sintetico

from pipeline import __main__ as cli
from pipeline import catalogo, inpe, rede, site, site_inpe, tse

RAIZ = Path(__file__).resolve().parent.parent
REGRAS = inpe.carregar_regras()
SANTOS, HERVAL = "3548500", "4206504"
# Herval d'Oeste está nos focos, e em bioma nenhum.
NOMES = {SANTOS: "Santos", HERVAL: "Herval d'Oeste & <Teste>", NOVO: "Boa Esperança do Norte"}
PRODES, FOCOS = "prodes.parquet", "focos_satelite_referencia.parquet"
OS_QUATRO = [FOCOS, "inpe.json", "licenca.txt", PRODES]
CERRADO, MATA = {2012: {MT: 8.0, SANTOS: 3.25}, 2013: {MT: 3.0, SANTOS: 0.0}}, {2023: {SANTOS: 0.004}, 2025: {SANTOS: 1234.567}}
FOCOS_A_MAIS = {2024: [("h", "2024-08-15 16:10:00", "SANTA CATARINA", NOMES[HERVAL].upper())],
                2025: [(f"s{i}", f"2025-0{1 + i % 9}-10 16:10:00", "SÃO PAULO", "SANTOS") for i in range(1203)]}


def inpe_sintetico(raiz, mudar=lambda resumo: None, mexer=lambda tabelas: None, ligado=False, cerrado=CERRADO, origem=lambda fonte: None):
    """A saída de `python -m pipeline.inpe coletar` em `raiz`/inpe, e em `raiz`/inpe.yaml o catálogo dela. `mexer` troca as tabelas, com o
    SHA-256 refeito, `mudar`, o resumo no fim, `cerrado`, as áreas que a origem traz, e `origem`, o resto dela."""
    pasta = Path(raiz) / "inpe"
    with mock.patch.dict(origem_falsa.MUNICIPIOS, {SANTOS: ("SP", "Santos"), HERVAL: ("SC", NOMES[HERVAL])}), \
         mock.patch.dict(origem_falsa.ESTADOS, {"SP": "São Paulo", "SC": "Santa Catarina"}), \
         mock.patch.dict(origem_falsa.AREAS, {"cerrado": cerrado, "mata_atlantica": MATA}), \
         mock.patch.dict(origem_falsa.LISTAS, {"cerrado": [MT, RO, SANTOS], "mata_atlantica": [MT, SANTOS]}), \
         mock.patch.dict(origem_falsa.FOCOS_DE, {a: f + FOCOS_A_MAIS[a] for a, f in origem_falsa.FOCOS_DE.items()}):
        fonte = origem_falsa.Fonte()
        origem(fonte)
        inpe.coletar(dict(origem_falsa.MUNICIPIOS), pasta, fonte.regras, fonte)
    regras = fonte.regras
    regras["publicacao"]["site"] = ligado
    (Path(raiz) / "inpe.yaml").write_text(yaml.safe_dump(regras, allow_unicode=True, sort_keys=False), encoding="utf-8")
    resumo = json.loads((pasta / "inpe.json").read_text(encoding="utf-8"))
    tabelas = {n: pq.read_table(pasta / n) for n in resumo["arquivos"]}
    originais = dict(tabelas)
    mexer(tabelas)
    for nome, tabela in tabelas.items():
        if tabela is not originais[nome]:
            pq.write_table(tabela, pasta / nome, compression="NONE")
            bruto = (pasta / nome).read_bytes()
            resumo["arquivos"][nome] |= {"linhas": tabela.num_rows, "bytes": len(bruto), "sha256": rede.sha256(bruto)}
    mudar(resumo)
    (pasta / "inpe.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1), encoding="utf-8")
    return pasta


@pytest.fixture(scope="module")
def pasta(tmp_path_factory):
    return inpe_sintetico(tmp_path_factory.mktemp("inpe"))


@pytest.fixture(autouse=True)
def catalogo_pequeno(pasta, monkeypatch):
    """O catálogo do país de seis municípios. E fora do CI, onde a opção local para."""
    monkeypatch.setattr(inpe, "CATALOGO", pasta.parent / "inpe.yaml")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)


@pytest.fixture
def dados(pasta):
    return site_inpe.carregar(pasta)


def arquivos(raiz):
    return {p.relative_to(raiz).as_posix(): p.read_bytes() for p in Path(raiz).rglob("*") if p.is_file()}


def montar(destino, **opcoes):
    site.construir(coleta(), catalogo.carregar(), destino, **opcoes)
    return arquivos(destino)


def do_municipio(codigo, nome=None):
    return {"codigo": codigo, "nome": nome or NOMES.get(codigo) or origem_falsa.MUNICIPIOS[codigo][1]}


def coleta_do_pais():
    """A coleta do IBGE com os seis municípios que os focos trazem. Uma publicação nova só passa com essa cobertura."""
    base = coleta()
    ufs = {c: origem_falsa.MUNICIPIOS[c][0] for c in (RO, MT, ACU)}
    base["municipios"] += [base["municipios"][0] | do_municipio(c) | {"uf": uf, "uf_nome": NOMES_UF[uf]} for c, uf in ufs.items()]
    return base


def secao(dados, codigo, nome=None):
    html = site_inpe.secao(do_municipio(codigo, nome), dados)
    Pagina(html)
    return html


def notas(html):
    return re.findall(r'<p class="nota">(.*?)</p>', html)


# --- A conferência, célula por célula -------------------------------------------------------------------------


def _conferir_area(celula, km2, onde):
    if celula == "menos de 0,01":
        assert 0 < km2 < 0.01, onde
    elif celula == "0":
        assert km2 == 0, onde
    else:
        assert re.fullmatch(r"\d{1,3}(\.\d{3})*,\d\d", celula) and km2 >= 0.01, (onde, celula)
        assert abs(Decimal(celula.replace(".", "").replace(",", ".")) - Decimal(repr(km2))) <= Decimal("0.005"), (onde, celula, km2)


def _periodo(texto):
    ano, _, anos = re.fullmatch(r"(\d{4})( \((\d+) anos\))?", texto).groups()
    assert anos is None or int(anos) > 1
    return int(ano), int(anos or 1)


def conferir_celulas(html, prodes, focos, rotulos):
    """Relê a seção de um município e confere todas as células com as linhas dele nos Parquets, lidos sem passar por site_inpe. Devolve quantas
    células com número conferiu. Célula a mais, linha que falta ou tabela desconhecida reprovam."""
    linhas, conferidas = Pagina(re.search(r'<section class="inpe".*?</section>', html, re.S)[0]).linhas, 0
    if not prodes and all(l["focos_ano"] is None for l in focos):
        assert linhas == [], "município sem número com tabela"
        return 0
    areas = {(rotulos[l["recorte"]], l["ano"]): (l["anos_no_periodo"], l["incremento_km2"]) for l in prodes}
    faltam = {"último": {(r, max(a for s, a in areas if s == r)) for r, _ in areas}, "série": set(areas), "foco": {max(l["ano"] for l in focos)}, "focos": {l["ano"] for l in focos}}
    por_ano, tabela, bioma, ano_do_foco = {l["ano"]: l for l in focos}, None, None, None
    for linha in linhas:
        if linha[0] in ("Bioma", "Ano", "Quantidade"):
            tabela = {("Bioma", 3): "último", ("Ano", 2): "série", ("Quantidade", 2): "foco", ("Ano", 14): "focos"}[linha[0], len(linha)]
            if tabela == "foco":
                ano_do_foco = int(linha[1])
        elif tabela == "série" and len(linha) == 1:
            bioma = linha[0]
        elif tabela in ("último", "série"):
            nome, periodo, celula = linha if tabela == "último" else (bioma, *linha)
            ano, no_periodo = _periodo(periodo)
            faltam[tabela].remove((nome, ano))
            assert areas[nome, ano][0] == no_periodo, (nome, ano)
            _conferir_area(celula, areas[nome, ano][1], (nome, ano))
            conferidas += 1
        else:
            ano, *celulas = linha if tabela == "focos" else (str(ano_do_foco), linha[1])
            faltam[tabela].remove(int(ano))
            colunas = ["focos_ano", *(f"focos_{m:02d}" for m in range(1, 13))][:len(celulas)]
            assert all(re.fullmatch(r"\d{1,3}(\.\d{3})*", c) for c in celulas) and len(celulas) == (13 if tabela == "focos" else 1), (ano, celulas)
            assert [int(c.replace(".", "")) for c in celulas] == [por_ano[int(ano)][c] for c in colunas], (ano, celulas)
            conferidas += len(celulas)
    assert not any(faltam.values()), faltam
    return conferidas


def ler_linhas(pasta):
    """{código: linhas} de cada Parquet, direto do arquivo."""
    saida = []
    for nome in (PRODES, FOCOS):
        por_codigo = {}
        for l in pq.read_table(Path(pasta) / nome).to_pylist():
            por_codigo.setdefault(l["codigo"], []).append(l)
        saida.append(por_codigo)
    return saida


def test_todas_as_celulas_da_pagina_sao_as_dos_parquets(tmp_path, pasta):
    """Da página gravada no site, e não da função que a desenha."""
    prodes, focos = ler_linhas(pasta)
    rotulos = {n: r["rotulo"] for n, r in inpe.carregar_regras()["conjuntos"]["prodes"]["recortes"].items()}
    site.construir(coleta_do_pais(), catalogo.carregar(), tmp_path / "site", inpe_local=pasta)
    conferidas = {c: conferir_celulas((tmp_path / "site" / "municipio" / c / "index.html").read_text(encoding="utf-8"), prodes.get(c, []), focos[c], rotulos) for c in focos}
    # Cada município tem 1 total e 2 anos de 13 números de focos, mais o último ano e a série de cada bioma dele.
    assert conferidas == {RO: 27 + 2 + 4, MT: 27 + 3 + 6, SANTOS: 27 + 2 + 4, ACU: 27, HERVAL: 27, NOVO: 0}


@pytest.mark.parametrize("velho, novo", [("<td>1.234,57</td>", "<td>1.234,58</td>"), ("<td>menos de 0,01</td>", "<td>0</td>"), ("<td>3,25</td>", "<td>1,63</td>"), ("<td>1.203</td>", "<td>1.204</td>"),
                                         ("2012 (2 anos)", "2012"), ("2025 (2 anos)", "2025"), ('<tr><th scope="row">2023</th><td>menos de 0,01</td></tr>', ""),
                                         ('<th scope="row">2024</th><td>0</td>', '<th scope="row">2024</th><td>1</td>')])
def test_a_conferencia_pega_celula_trocada_e_linha_que_falta(dados, pasta, velho, novo):
    prodes, focos = ler_linhas(pasta)
    rotulos = {n: r["rotulo"] for n, r in dados.regras["conjuntos"]["prodes"]["recortes"].items()}
    html = secao(dados, SANTOS)
    assert conferir_celulas(html, prodes[SANTOS], focos[SANTOS], rotulos) == 33 and velho in html
    with pytest.raises(AssertionError):
        conferir_celulas(html.replace(velho, novo, 1), prodes[SANTOS], focos[SANTOS], rotulos)


# --- Isolamento -----------------------------------------------------------------------------------------------


def test_a_opcao_so_acrescenta_dois_blocos_as_paginas_de_municipio(tmp_path, pasta, dados):
    sem, com = montar(tmp_path / "sem"), montar(tmp_path / "com", inpe_local=pasta)
    paginas, dados = {f"municipio/{c}/index.html": c for c in NOMES}, copy.replace(dados, aviso_no_site=False)
    assert sem.keys() == com.keys()                        # nem os Parquets nem licenca.txt vão para o site, e o sitemap não muda
    assert {n for n in sem if sem[n] != com[n]} == {"versao.json", *paginas}
    assert not any(termo in sem[p].decode("utf-8") for p in paginas for termo in ("INPE", "PRODES", "queimada"))
    for pagina, codigo in paginas.items():
        html = com[pagina].decode("utf-8")
        Pagina(html)
        for trecho in map(site.sem_fechos, ("\n" + secao(dados, codigo), "\n" + site_inpe.fonte(do_municipio(codigo), dados))):
            assert html.count(trecho) == 1
            html = html.replace(trecho, "")
        # Tirando os dois, sobra a página de sempre, byte a byte.
        assert html.encode("utf-8") == sem[pagina]
    versao = json.loads(com["versao.json"])
    assert versao.pop("inpe") == "build local, fora do catálogo publicado" and versao == json.loads(sem["versao.json"])


@pytest.mark.parametrize("variavel", ["GITHUB_ACTIONS", "CI"])
def test_opcao_local_para_no_ci_sem_criar_saida(tmp_path, monkeypatch, variavel, pasta):
    monkeypatch.setenv(variavel, "true")
    with pytest.raises(site.ErroBuildLocal, match="--inpe-local é só para build local: no CI, o desmatamento e os focos de queimada seguem publicacao.site de catalogo/inpe.yaml"):
        site.construir(coleta(), catalogo.carregar(), tmp_path / "site", inpe_local=pasta)
    assert not (tmp_path / "site").exists()


def test_nenhum_workflow_usa_a_opcao_local(capsys):
    for workflow in (RAIZ / ".github" / "workflows").glob("*.yml"):
        assert "--inpe-local" not in workflow.read_text(encoding="utf-8"), workflow.name
    with pytest.raises(SystemExit):
        cli.main(["construir", "--help"])
    assert set(re.findall(r"--inpe[a-z-]*", capsys.readouterr().out)) == {"--inpe", "--inpe-local"}


# --- A seção --------------------------------------------------------------------------------------------------


def test_o_ultimo_ano_de_cada_bioma_fica_a_vista_e_a_serie_recolhida(dados):
    html = secao(dados, SANTOS)
    vista, recolhida = html.split("<details", 1)
    assert Pagina(vista[vista.index("<div"):vista.index("</div>") + 6]).linhas == [["Bioma", "Ano", "Área desmatada, em km²"], ["Cerrado", "2013", "0"], ["Mata Atlântica", "2025 (2 anos)", "1.234,57"]]
    assert "<summary>Série do PRODES, de 2012 a 2025</summary>" in recolhida and "Entre parênteses, quantos anos o número cobre, quando é mais de um. Ele não foi dividido." in recolhida
    # O período de dois anos sai inteiro, com os anos ao lado.
    assert '<th scope="row">2012 (2 anos)</th><td>3,25</td>' in recolhida
    assert "<summary>Focos por ano e mês, de 2024 a 2025</summary>" in recolhida and html.count("<details") == 2
    assert "<h3>Focos de queimada em 2025</h3>" in html and '<th scope="row">Focos do satélite de referência</th><td>1.203</td>' in html


def test_periodos_de_um_ano_so_dispensam_o_aviso_dos_parenteses(dados):
    html = secao(dados, RO)
    assert "parênteses" in html                            # o Cerrado dele tem 2012, com dois anos
    so_floresta = copy.replace(dados, prodes={RO: {"amazonia_floresta": dados.prodes[RO]["amazonia_floresta"]}})
    assert "parênteses" not in secao(so_floresta, RO) and "anos)" not in secao(so_floresta, RO)


def test_avisos_obrigatorios_em_toda_pagina_com_numero(dados):
    for codigo in (SANTOS, HERVAL, RO, MT, ACU):
        html = secao(dados, codigo)
        for aviso in ("não se somam", "área desmatada, em km²", "Conta só as detecções do AQUA_M-T", "Não é o total de todos os satélites nem a área queimada.", "Os alertas do DETER ficam fora"):
            assert aviso in html, (codigo, aviso)


def test_municipio_fora_da_malha_tem_o_motivo_e_nenhum_numero(dados):
    html = secao(dados, NOVO)
    (nota,) = notas(html)
    assert REGRAS["fora_da_malha"][NOVO]["motivo"] in nota and "Boa Esperança do Norte" in nota and nota.endswith("A ausência não é zero.")
    assert "<table" not in html and "<td" not in html and "<details" not in html


def test_municipio_fora_de_todos_os_biomas_do_prodes_tem_frase_propria_e_os_focos(dados):
    html = secao(dados, HERVAL)
    assert notas(html) == ["O PRODES não lista Herval d&#x27;Oeste &amp; &lt;Teste&gt; em nenhum dos biomas que acompanha. Não há área medida aqui, e a ausência não é zero."]
    assert "Série do PRODES" not in html and "<h3>Focos de queimada em 2025</h3>" in html


def test_municipio_que_a_coleta_nao_traz(dados):
    assert notas(secao(dados, "9999999", "Outro")) == ["A coleta do INPE não traz Outro. A ausência não é zero."]


@pytest.mark.parametrize("km2, texto", [(0, "0"), (0.000001, "menos de 0,01"), (0.0099, "menos de 0,01"), (0.01, "0,01"), (0.996, "1,00"), (1234567.891, "1.234.567,89")])
def test_area_nunca_arredonda_para_zero(km2, texto):
    assert site_inpe.area(km2) == texto


def test_html_sem_script_sem_svg_e_com_o_nome_escapado(dados):
    for codigo in dados.focos:
        assert not re.search(r"<script|<svg|style=|onclick|<Teste>", secao(dados, codigo))
    malicioso = secao(dados, HERVAL, '<img src=x onerror="alert(1)">')
    assert "<img" not in malicioso and "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;" in malicioso


# --- Fonte e método -------------------------------------------------------------------------------------------


def test_fonte_diz_atribuicao_alteracoes_licenca_atualizacao_e_satelite(dados):
    html = site_inpe.fonte(do_municipio(SANTOS), dados)
    Pagina(html)
    licenca, conjuntos = REGRAS["base"]["licenca"], REGRAS["conjuntos"]
    assert f'<a href="{licenca["url"]}">{licenca["nome"]}</a> (CC BY-SA 4.0)' in html and licenca["alteracoes"] in html and "precisa usar a mesma licença" in html
    assert all(c["atribuicao"] in html for c in conjuntos.values())
    assert '<a href="../../dados/inpe/licenca.txt">Aviso completo</a>' in html
    assert "<dt>Atualização do PRODES</dt><dd>16/10/2026, como informa o INPE.</dd>" in html and "<dt>Satélite de referência</dt><dd>AQUA_M-T, desde 04/07/2002.</dd>" in html
    assert "PRODES, em anos de agosto a julho: Cerrado, até 2013; Mata Atlântica, até 2025. Focos: de 2024 a 2025." in html
    assert REGRAS["fora"]["deter"] in html and REGRAS["fora"]["focos_de_todos_os_satelites"] in html and "Não se aplica. " + REGRAS["base"]["supressao"]["motivo"] in html
    ressalvas = re.findall(r"<li>(.*?)</li>", html[html.index("<dt>Ressalvas"):])
    assert len(ressalvas) == len(REGRAS["ressalvas"]) + 1 and "anos_no_periodo" not in html
    # Toda frase trocada ainda está no catálogo: se ele mudar, a troca não some em silêncio.
    assert all(sum(frase in r for r in REGRAS["ressalvas"]) == 1 for frase in site_inpe.NA_PAGINA)


def test_build_local_nao_aponta_para_o_aviso_que_ele_nao_copia(tmp_path, pasta):
    com, licenca = montar(tmp_path / "s", inpe_local=pasta), REGRAS["base"]["licenca"]
    assert not any(n.startswith("dados/inpe/") for n in com)
    for codigo in NOMES:
        html = com[f"municipio/{codigo}/index.html"].decode("utf-8")
        assert "licenca.txt" not in html and "Aviso completo" not in html
        # O que a licença pede continua na página: a atribuição, o que mudou e o texto dela, no endereço de fora.
        assert f'<a href="{licenca["url"]}">{licenca["nome"]}</a> (CC BY-SA 4.0)' in html and licenca["alteracoes"] in html
        assert all(c["atribuicao"] in html for c in REGRAS["conjuntos"].values()) and "precisa usar a mesma licença.</dd>" in com_fechos(html)


def test_fonte_leva_ao_arquivo_de_cada_bioma_do_municipio_e_so_dele(dados):
    raiz = REGRAS["conjuntos"]["prodes"]["raiz"]
    links = lambda codigo: re.findall(rf'href="{re.escape(raiz)}/data/(\w+)\.json"', site_inpe.fonte(do_municipio(codigo), dados))
    assert (links(SANTOS), links(RO), links(HERVAL), links(NOVO)) == (["prodes_cerrado", "prodes_mata_atlantica"], ["prodes_amazon", "prodes_cerrado"], [], [])
    # O ano preliminar que ficou fora só interessa a quem está no bioma dele.
    motivo = REGRAS["conjuntos"]["prodes"]["recortes"]["amazonia_floresta"]["preliminares"][2026]
    assert motivo in site_inpe.fonte(do_municipio(RO), dados) and motivo not in site_inpe.fonte(do_municipio(SANTOS), dados)


def test_textos_do_catalogo_sao_escapados(dados):
    regras = copy.deepcopy(dados.regras)
    regras["ressalvas"][0], regras["base"]["licenca"]["alteracoes"] = "a < b & c", "<i>x</i>"
    html = site_inpe.fonte(do_municipio(SANTOS), copy.replace(dados, regras=regras))
    assert "<li>a &lt; b &amp; c</li>" in html and "&lt;i&gt;x&lt;/i&gt;" in html


def test_data_da_coleta_em_brasilia(dados):
    assert "Arquivos baixados em 26/12/2026." in site_inpe.fonte(do_municipio(SANTOS), copy.replace(dados, coletado_em="2026-12-27T02:00:00Z"))


# --- Leitura --------------------------------------------------------------------------------------------------


def em(caminho, valor):
    def mudar(resumo):
        *meio, ultimo = caminho.split("/")
        for c in meio:
            resumo = resumo[c]
        resumo[ultimo] = valor
    return mudar


def juntas(*mudancas):
    def mudar(resumo):
        for m in mudancas:
            m(resumo)
    return mudar


P, F = "conjuntos/prodes", "conjuntos/focos"
UFS_DE_2012 = f"{P}/recortes/cerrado/anos/2012/ufs_km2"


@pytest.mark.parametrize("mudar, mensagem", [
    (em("base/orgao", "Outro"), "base diverge"), (em("ressalvas", []), "ressalvas diverge"), (em("supressao/motivo", "x"), "supressao diverge"), (em("fora/deter", "x"), "fora diverge"),
    (em("fora_da_malha", {}), "fora_da_malha diverge"), (lambda r: r.pop("fora"), "falta fora"), (em("coletado_em", "ontem"), "sem a data da coleta"),
    (em("municipios", 7), "6 municípios, e inpe.json declara 7"), (lambda r: r["conjuntos"].pop("focos"), "conjuntos não são os de"),
    (em(f"{P}/atribuicao", "INPE"), "prodes: nome, arquivo ou atribuição diverge"), (em(f"{P}/atualizado_em", "2026-10-17"), "data de atualização não é a de"),
    (lambda r: r["conjuntos"]["prodes"]["recortes"].pop("cerrado"), "os biomas não são os de"), (em(f"{P}/recortes/cerrado/rotulo", "x"), "prodes, cerrado: rotulo"),
    (em(f"{P}/recortes/cerrado/anos/2012/anos_no_periodo", 1), "os períodos não são os de"), (lambda r: r["conjuntos"]["prodes"]["recortes"]["amazonia_floresta"]["anos"]["2026"].pop("preliminar"), "os períodos não são"),
    (em(f"{P}/recortes/cerrado/anos/2012/total_km2", 1.0), "os totais não são os de"), (em(f"{P}/recortes/cerrado/anos/2012/total_km2", 11.254), "os totais não são os de"),
    (em(f"{UFS_DE_2012}/SP", 9.0), "prodes, cerrado, 2012: a soma das UFs não confere com o total nacional"),
    # A área que sai de SP e entra em MT mantém o total nacional, e não a soma de cada UF.
    (juntas(em(f"{UFS_DE_2012}/MT", 8.02), em(f"{UFS_DE_2012}/SP", 3.23)), r"cerrado, 2012: a soma dos municípios não é a que inpe.json declara em \['MT', 'SP'\]"),
    # O ano preliminar não vira linha: só o resumo o traz.
    (em(f"{P}/recortes/amazonia_floresta/anos/2026/ufs_km2/MT", 8.0), "prodes, amazonia_floresta, 2026: a soma das UFs não confere com o total nacional"),
    (lambda r: r["conjuntos"]["prodes"]["recortes"]["amazonia_floresta"]["anos"]["2026"]["ufs_km2"].clear(), "amazonia_floresta, 2026: a soma das UFs não confere"),
    (em(f"{F}/satelite/id", "NOAA-20"), "satélite de referência não é o de"), (em(f"{F}/anos/2025/focos", 1), "os anos ou os totais não são"),
    (em(f"{F}/anos/2025/ufs/SP", 1), "2025: a soma das UFs não confere"),
    (em(f"{P}/recortes/cerrado/anos/2012/ufs_km2/ZZ", 0), "UF ou área estadual inválida"),
    (em(f"{F}/anos/2025/ufs/ZZ", 0), "UFs ou contagens estaduais inválidas"),
    (lambda r: r["conjuntos"]["focos"]["anos"]["2025"]["ufs"].pop("DF"), "UFs ou contagens estaduais inválidas"),
    *[(em(f"{P}/recortes/cerrado/anos/2012/ufs_km2/SP", v), "UF ou área estadual inválida")
      for v in (float("nan"), float("inf"), -1, False, None, "3.25", 3.254)],
    *[(em(f"{F}/anos/2025/ufs/DF", v), "UFs ou contagens estaduais inválidas") for v in (None, False, -1, 0.0)],
    (lambda r: r["arquivos"].pop(PRODES), "arquivos não são"), (lambda r: r["arquivos"].update({"deter.parquet": {}}), "arquivos não são"),
    (em(f"arquivos/{PRODES}/sha256", "0" * 64), f"SHA-256 de {PRODES} não confere"), (em(f"arquivos/{PRODES}/sha256", "x"), "metadados inválidos"),
    (em(f"arquivos/{PRODES}/bytes", 1), "bytes, mas inpe.json declara 1"), (em(f"arquivos/{PRODES}/linhas", 1), "linhas, e inpe.json declara 1"),
])
def test_resumo_que_nao_confere_para(tmp_path, mudar, mensagem):
    with pytest.raises(site_inpe.ErroInpe, match=mensagem):
        site_inpe.carregar(inpe_sintetico(tmp_path, mudar))


def linhas_de(nome, mudar):
    """`mexer` que troca as linhas de um Parquet, com o esquema de sempre."""
    def mexer(tabelas):
        linhas = tabelas[nome].to_pylist()
        tabelas[nome] = pa.Table.from_pylist(mudar(linhas) or linhas, schema=tabelas[nome].schema)
    return mexer


def uma(mudancas, **filtro):
    def mudar(linhas):
        next(l for l in linhas if all(l[c] == v for c, v in filtro.items())).update(mudancas)
    return mudar


def outra_coluna(tabelas):
    tabelas[FOCOS] = tabelas[FOCOS].append_column("lat", pa.array([1.0] * tabelas[FOCOS].num_rows))


def outro_tipo(tabelas):
    t = tabelas[FOCOS]
    tabelas[FOCOS] = t.set_column(t.schema.get_field_index("focos_ano"), "focos_ano", t["focos_ano"].cast(pa.float64()))


def outra_licenca(tabelas):
    tabelas[PRODES] = tabelas[PRODES].replace_schema_metadata(dict(tabelas[PRODES].schema.metadata) | {b"licenca": b"CC-BY-4.0"})


sem = lambda **filtro: lambda ls: [l for l in ls if not all(l[c] == v for c, v in filtro.items())]


@pytest.mark.parametrize("mexer, mensagem", [
    (outra_coluna, "colunas .*lat"), (outro_tipo, r"tipo trocado em \['focos_ano'\]"), (outra_licenca, "a licença e a atribuição nos metadados"),
    (linhas_de(PRODES, lambda ls: ls + [ls[0]]), "linha repetida"), (linhas_de(FOCOS, lambda ls: ls + [ls[0]]), "linha repetida"),
    (linhas_de(PRODES, uma({"codigo": "354850"}, codigo=SANTOS)), r"código de município inválido \(\['354850'\]\)"), (linhas_de(PRODES, uma({"recorte": None}, codigo=SANTOS)), "chave com valor vazio"),
    (linhas_de(PRODES, uma({"ano": 2026}, codigo=RO, recorte="amazonia_floresta")), "bioma ou ano que catalogo/inpe.yaml não traz"),
    (linhas_de(PRODES, uma({"recorte": "amazonia_legal"}, codigo=RO)), "bioma ou ano que"), (linhas_de(PRODES, uma({"anos_no_periodo": 1}, codigo=SANTOS, ano=2012)), "anos no período diferente"),
    (linhas_de(PRODES, uma({"incremento_km2": None}, codigo=SANTOS)), "área que não é número positivo"), (linhas_de(PRODES, uma({"incremento_km2": -1.0}, codigo=SANTOS)), "área que não é número positivo"),
    (linhas_de(PRODES, uma({"incremento_km2": float("nan")}, codigo=SANTOS)), "área que não é número positivo"),
    (linhas_de(PRODES, uma({"incremento_km2": 1234.0}, codigo=SANTOS, ano=2025)), "a soma dos municípios não é a que inpe.json declara"),
    (linhas_de(PRODES, sem(codigo=RO, recorte="cerrado")), "cerrado: 2 municípios, e catalogo/inpe.yaml traz 3"), (linhas_de(PRODES, sem(codigo=RO, recorte="cerrado", ano=2013)), "falta um período do PRODES"),
    # RO tem zero no Cerrado: trocar o código não muda soma nenhuma de MT nem de SP.
    (linhas_de(PRODES, lambda ls: [l | {"codigo": NOVO} if (l["codigo"], l["recorte"]) == (RO, "cerrado") else l for l in ls]), "fora da malha do INPE"),
    (linhas_de(FOCOS, uma({"ano": 2023}, codigo=SANTOS)), "ano que catalogo/inpe.yaml não traz"), (linhas_de(FOCOS, uma({"focos_ano": 0}, codigo=NOVO)), "número em município que o catálogo diz estar fora da malha"),
    (linhas_de(FOCOS, uma({"focos_03": None}, codigo=SANTOS)), "focos com valor vazio ou negativo"), (linhas_de(FOCOS, uma({"focos_01": -1, "focos_ano": -1}, codigo=SANTOS, ano=2024)), "vazio ou negativo"),
    (linhas_de(FOCOS, uma({"focos_ano": 9}, codigo=SANTOS)), "os meses não somam o ano"), (linhas_de(FOCOS, uma({"focos_ano": 1, "focos_01": 1}, codigo=SANTOS, ano=2024)), "2024: a soma dos municípios não é a que"),
    (linhas_de(FOCOS, sem(codigo=ACU, ano=2025)), "falta um ano de focos"), (linhas_de(FOCOS, sem(codigo=NOVO)), "5 municípios, e inpe.json declara 6"),
])
def test_parquet_que_nao_confere_para(tmp_path, mexer, mensagem):
    with pytest.raises(site_inpe.ErroInpe, match=mensagem):
        site_inpe.carregar(inpe_sintetico(tmp_path, mexer=mexer))


def cerrado_de_2012(**km2):
    """`mexer` que troca a área de 2012 no Cerrado em cada município de `km2`."""
    codigos = {"mt": MT, "sp": SANTOS, "ro": RO}
    def mudar(linhas):
        for nome, v in km2.items():
            uma({"incremento_km2": v}, codigo=codigos[nome], recorte="cerrado", ano=2012)(linhas)
    return linhas_de(PRODES, mudar)


# O total de 2012 é 11,25 km²: 8 em MT e 3,25 em SP. Com duas UFs, os três arredondamentos para duas casas somam até 0,015 km².
@pytest.mark.parametrize("no_resumo, km2", [(em(f"{UFS_DE_2012}/SP", 0.0), 0.0), (lambda r: r["conjuntos"]["prodes"]["recortes"]["cerrado"]["anos"]["2012"]["ufs_km2"].pop("SP"), 0.0),
                                            (em(f"{UFS_DE_2012}/SP", 3.23), 3.23), (em(f"{UFS_DE_2012}/SP", 3.27), 3.27)], ids=["zero", "sem_sp", "a_menos", "a_mais"])
def test_sp_adulterado_no_resumo_e_no_parquet_ao_mesmo_tempo_para(tmp_path, no_resumo, km2):
    """Com o SHA-256 refeito, as UFs e os municípios concordam entre si, e só o total nacional os desmente."""
    pasta = inpe_sintetico(tmp_path, no_resumo, cerrado_de_2012(sp=km2))
    with pytest.raises(site_inpe.ErroInpe, match="prodes, cerrado, 2012: a soma das UFs não confere com o total nacional"):
        site_inpe.carregar(pasta)


@pytest.mark.parametrize("uf, sp, mensagem", [("SC", 3.27, "2012: UF sem município no bioma"), ("SC", 3.23, "2012: UF sem município no bioma"),
                                              ("RO", 3.27, "2012: a soma das UFs não confere"), ("RO", 3.23, "2012: a soma das UFs não confere")])
def test_uf_com_zero_a_mais_nao_aumenta_a_folga(tmp_path, uf, sp, mensagem):
    """SC não tem município no Cerrado, e RO tem um, sem área em 2012: nenhuma das duas explica 0,02 km² de diferença."""
    no_resumo = juntas(em(f"{UFS_DE_2012}/SP", sp), em(f"{UFS_DE_2012}/{uf}", 0.0))
    with pytest.raises(site_inpe.ErroInpe, match=mensagem):
        site_inpe.carregar(inpe_sintetico(tmp_path, no_resumo, cerrado_de_2012(sp=sp)))


@pytest.mark.parametrize("no_resumo, ro", [(lambda r: None, 0.0), (em(f"{UFS_DE_2012}/RO", 0.0), 0.0), (em(f"{UFS_DE_2012}/RO", 0.0), 0.0001)], ids=["duas_ufs", "ro_com_zero", "ro_com_area_minima"])
def test_municipios_sao_conferidos_tambem_com_o_total_nacional(tmp_path, no_resumo, ro):
    """0,014 km² a mais em MT e em SP cabem na regra de cada uma. Mas, com 0,01 de tolerância, elas têm ao menos 8,004 e 3,254 km²: 11,258, que não
    arredonda para 11,25. RO não muda isso: a área dela não é negativa."""
    with pytest.raises(site_inpe.ErroInpe, match="cerrado, 2012: a soma dos municípios não confere com o total nacional"):
        site_inpe.carregar(inpe_sintetico(tmp_path, no_resumo, cerrado_de_2012(mt=8.014, sp=3.264, ro=ro)))


def test_municipio_com_area_em_uf_que_o_resumo_nao_traz_so_passa_na_tolerancia(tmp_path):
    assert site_inpe.carregar(inpe_sintetico(tmp_path / "a", mexer=cerrado_de_2012(ro=0.01)))
    with pytest.raises(site_inpe.ErroInpe, match=r"cerrado, 2012: a soma dos municípios não é a que inpe.json declara em \['RO'\]"):
        site_inpe.carregar(inpe_sintetico(tmp_path / "b", mexer=cerrado_de_2012(ro=0.0101)))


def test_zeros_de_outros_municipios_nao_diminuem_a_area_minima_da_uf():
    recorte = {"municipios": 3, "base_ate": 2011, "totais_km2": {2012: 0.0}, "tolerancia_km2": 0.01}
    regras = {"conjuntos": {"prodes": {"recortes": {"cerrado": recorte}}}, "fora_da_malha": {}}
    ano = {"total_km2": 0.0, "ufs_km2": {}}
    resumo = {"conjuntos": {"prodes": {"recortes": {"cerrado": {"anos": {"2012": ano}}}}}}
    linhas = [{"codigo": f"110000{i}", "ano": 2012, "anos_no_periodo": 1, "recorte": "cerrado", "incremento_km2": v}
              for i, v in enumerate((0.0, 0.0, 0.010001), 1)]
    with pytest.raises(site_inpe.ErroInpe, match="a soma dos municípios não é a que"):
        site_inpe._indexar_prodes(linhas, resumo, regras, "teste")
    linhas[-1]["incremento_km2"] = 0.01
    assert len(site_inpe._indexar_prodes(linhas, resumo, regras, "teste")) == 3


def test_uf_de_fora_do_bioma_para_tambem_no_ano_preliminar(tmp_path):
    with pytest.raises(site_inpe.ErroInpe, match="prodes, amazonia_floresta, 2026: UF sem município no bioma"):
        site_inpe.carregar(inpe_sintetico(tmp_path, em(f"{P}/recortes/amazonia_floresta/anos/2026/ufs_km2/SP", 0.0)))


@pytest.mark.parametrize("km2", [2.99, 2.995])
def test_com_uma_uf_so_ela_e_o_total_nacional(tmp_path, km2):
    """Os dois saem do mesmo número antes de arredondar. Em 2013, só MT tem área no Cerrado: 3 km²."""
    no_parquet = linhas_de(PRODES, uma({"incremento_km2": km2}, codigo=MT, recorte="cerrado", ano=2013))
    with pytest.raises(site_inpe.ErroInpe, match="prodes, cerrado, 2013: a soma das UFs não confere com o total nacional"):
        site_inpe.carregar(inpe_sintetico(tmp_path, em(f"{P}/recortes/cerrado/anos/2013/ufs_km2", {"MT": 2.99}), no_parquet))


def test_uf_que_arredonda_para_zero_ainda_explica_o_total(tmp_path):
    """Da própria coleta: 8,004 em MT e 0,004 em SP são 8,00 e 0,00 por UF, e 8,01 no país."""
    pasta = inpe_sintetico(tmp_path, cerrado={2012: {MT: 8.004, SANTOS: 0.004}, 2013: CERRADO[2013]})
    ano = json.loads((pasta / "inpe.json").read_text(encoding="utf-8"))["conjuntos"]["prodes"]["recortes"]["cerrado"]["anos"]["2012"]
    assert (ano["ufs_km2"], ano["total_km2"]) == ({"MT": 8.0, "SP": 0.0}, 8.01)
    with mock.patch.object(inpe, "CATALOGO", pasta.parent / "inpe.yaml"):
        assert site_inpe.carregar(pasta).prodes[SANTOS]["cerrado"][0] == (2012, 2, 0.004)


def so_na_uf(fonte):
    """0,004 km² em SP que a origem não põe em município nenhum: cabe na tolerância do Cerrado, de 0,01."""
    lugares, areas = fonte.prodes["cerrado"]
    (sp,) = [l["gid"] for l in lugares["lois"][0]["loinames"] if l["loiname"] == "São Paulo"]
    areas["periods"][0]["features"].append({"loi": 1, "loiname": sp, "areas": [{"type": 1, "area": 0.004}]})
    fonte.regras["conjuntos"]["prodes"]["recortes"]["cerrado"]["totais_km2"][2012] = 8.01


@pytest.mark.parametrize("de_2012, origem, ufs, total", [
    ({MT: 8.004}, so_na_uf, {"MT": 8.0, "SP": 0.0}, 8.01),
    # Empates: 0,125 vira 0,12, e 0,375 vira 0,38, nas UFs e no total.
    ({MT: 0.125, RO: 0.125, SANTOS: 0.125}, lambda fonte: None, {"MT": 0.12, "RO": 0.12, "SP": 0.12}, 0.38),
    ({MT: 0.375, RO: 0.375, SANTOS: 0.375}, lambda fonte: None, {"MT": 0.38, "RO": 0.38, "SP": 0.38}, 1.12),
    ({MT: 5.005, RO: 5.005, SANTOS: 5.005}, lambda fonte: None, {"MT": 5.0, "RO": 5.0, "SP": 5.0}, 15.02),
], ids=["area_so_na_uf", "empate_para_baixo", "empate_para_cima", "soma_em_ponto_flutuante"])
def test_o_que_a_coleta_aceita_a_pagina_tambem_aceita(tmp_path, de_2012, origem, ufs, total):
    pasta = inpe_sintetico(tmp_path, cerrado={2012: de_2012, 2013: CERRADO[2013]}, origem=origem)
    ano = json.loads((pasta / "inpe.json").read_text(encoding="utf-8"))["conjuntos"]["prodes"]["recortes"]["cerrado"]["anos"]["2012"]
    assert (ano["ufs_km2"], ano["total_km2"]) == (ufs, total)
    with mock.patch.object(inpe, "CATALOGO", pasta.parent / "inpe.yaml"):
        assert site_inpe.carregar(pasta).prodes[MT]["cerrado"][0] == (2012, 2, de_2012[MT])


@pytest.mark.parametrize("ufs, total, confere", [
    ([], 0.0, True), ([], 0.01, False), ([5.0], 5.0, True), ([5.0], 5.01, False), ([5.0], 4.99, False), ([5.0, 5.0], 10.01, True), ([5.0, 5.0], 9.99, True), ([5.0, 5.0], 10.02, False),
    # A UF que saiu como zero tinha de 0 a 0,005 km²: só pode explicar um total maior que a soma.
    ([5.0, 0.0], 5.01, True), ([5.0, 0.0], 4.99, False), ([5.0, 0.0], 5.02, False), ([5.0, 5.0, 0.0, 0.0], 10.02, True), ([5.0, 5.0, 0.0, 0.0], 9.98, False),
    # Empates exatos e arredondamento da soma em ponto flutuante, como 5,005 três vezes.
    ([0.12] * 3, 0.38, True), ([0.38] * 3, 1.12, True), ([0.13] * 3, 0.41, False), ([0.37] * 3, 1.09, False),
    ([5.0] * 3, 15.02, True), ([5.0] * 3, 15.03, False), ([0.12], 0.13, False), ([0.38], 0.37, False)])
def test_ufs_que_podem_dar_o_total_nacional(ufs, total, confere):
    assert site_inpe._cabem([site_inpe._antes_de_arredondar(v) for v in ufs], total) is confere


def test_diferenca_que_a_regra_da_uf_e_o_arredondamento_explicam_passa(tmp_path):
    # 0,01 em cada UF, o que a tolerância do Cerrado aceita, e 0,003 do arredondamento do total.
    assert site_inpe.carregar(inpe_sintetico(tmp_path / "a", mexer=cerrado_de_2012(mt=8.0115, sp=3.2615))).prodes[SANTOS]["cerrado"][0] == (2012, 2, 3.2615)
    # Da própria coleta: 8,004 e 3,254 são 8,00 e 3,25 por UF, e 11,26 no país.
    pasta = inpe_sintetico(tmp_path / "b", cerrado={2012: {MT: 8.004, SANTOS: 3.254}, 2013: CERRADO[2013]})
    ano = json.loads((pasta / "inpe.json").read_text(encoding="utf-8"))["conjuntos"]["prodes"]["recortes"]["cerrado"]["anos"]["2012"]
    assert (ano["ufs_km2"], ano["total_km2"]) == ({"MT": 8.0, "SP": 3.25}, 11.26)
    with mock.patch.object(inpe, "CATALOGO", pasta.parent / "inpe.yaml"):
        assert site_inpe.carregar(pasta).prodes[SANTOS]["cerrado"][0] == (2012, 2, 3.254)


@pytest.mark.parametrize("estragar, mensagem", [
    (lambda p: (p / "inpe.json").unlink(), "falta inpe.json"), (lambda p: (p / "inpe.json").write_text("{", encoding="utf-8"), "JSON inválido"),
    (lambda p: (p / "inpe.json").write_text("[]", encoding="utf-8"), "estrutura inválida"), (lambda p: (p / PRODES).unlink(), f"falta o arquivo declarado {PRODES}"),
    (lambda p: (p / PRODES).write_bytes((p / PRODES).read_bytes()[:-1] + b"x"), f"SHA-256 de {PRODES} não confere"), (lambda p: (p / "deter.parquet").write_bytes(b"x"), "arquivos fora de inpe.json"),
    (lambda p: (p / "licenca.txt").unlink(), "falta licenca.txt, o aviso da licença"), (lambda p: (p / "licenca.txt").write_text("CC BY", encoding="utf-8"), "licenca.txt não é o aviso que"),
])
def test_pasta_incompleta_adulterada_ou_com_sobra_para_antes_de_mexer_na_saida(tmp_path, estragar, mensagem):
    pasta, saida = inpe_sintetico(tmp_path), tmp_path / "site"
    estragar(pasta)
    saida.mkdir()
    (saida / "index.html").write_text("site anterior", encoding="utf-8")
    with pytest.raises(site_inpe.ErroInpe, match=mensagem):
        site.construir(coleta(), catalogo.carregar(), saida, inpe_local=pasta)
    assert list(arquivos(saida)) == ["index.html"]


def test_parquet_ilegivel_com_o_sha_certo_para(tmp_path):
    pasta = inpe_sintetico(tmp_path, em(f"arquivos/{PRODES}", {"linhas": 1, "bytes": 4, "sha256": rede.sha256(b"PAR1")}))
    (pasta / PRODES).write_bytes(b"PAR1")
    with pytest.raises(site_inpe.ErroInpe, match="não foi possível ler"):
        site_inpe.carregar(pasta)


# --- Linha de comando e tamanho -------------------------------------------------------------------------------


def test_linha_de_comando_reprodutivel(tmp_path, pasta):
    pasta_coleta = tmp_path / "coleta"
    pasta_coleta.mkdir()
    (pasta_coleta / "ibge.json").write_text(json.dumps(coleta()), encoding="utf-8")
    for nome in ("a", "b"):
        assert cli.main(["construir", "--coleta", str(pasta_coleta), "--saida", str(tmp_path / nome), "--inpe-local", str(pasta)]) == 0
    assert arquivos(tmp_path / "a") == arquivos(tmp_path / "b") and b'id="f-inpe"' in arquivos(tmp_path / "a")[f"municipio/{SANTOS}/index.html"]


def test_as_oito_bases_na_mesma_pagina_na_ordem_e_dentro_do_limite(tmp_path, pasta, monkeypatch):
    eleicoes = tse_sintetico(tmp_path)
    monkeypatch.setattr(tse, "CATALOGO", eleicoes.parent / "tse.yaml")
    resultado = site.construir(coleta(), catalogo.carregar(), tmp_path / "s", tse_local=eleicoes, cnes_local=cnes_sintetico(tmp_path / "cnes"), pib_local=pib_sintetico(tmp_path / "pib"),
                               agropecuaria_local=agro_sintetica(tmp_path / "agro"), educacao_local=educacao_sintetica(tmp_path / "edu", anos=(2024, 2025)),
                               sim_sinasc_local=sim_sinasc_sintetico(tmp_path / "sim"), siconfi_local=siconfi_sintetico(tmp_path / "siconfi"), inpe_local=pasta)
    html = (tmp_path / "s" / "municipio" / SANTOS / "index.html").read_text(encoding="utf-8")
    Pagina(html)
    ordem = ["cnes", "sim-sinasc", "educacao", "pib", "agropecuaria", "inpe", "siconfi", "tse"]
    assert re.findall(r'<section class="(?!fonte)([\w-]+)" aria', html) == ordem
    assert re.findall(r'id="f-(\w+)"', html)[-5:] == ["agropecuaria", "inpe", "siconfi", "tse", "municipio"]
    assert resultado["tamanho"]["maior_pagina_bytes"] < 95_000


# --- O fechamento que o HTML dispensa -------------------------------------------------------------------------


def test_sem_fechos_tira_so_o_que_o_padrao_dispensa():
    inteiro = ('<table class="tabela"><thead><tr><th scope="col">A</th><th scope="col">B</th></tr></thead><tbody>\n<tr class="total"><th scope="row">x<br>y</th><td>1</td></tr>\n'
               '<tr><th scope="row">z</th><td class="oculto"></td></tr>\n</tbody></table>\n<p>1 </p>')
    curto = ('<table class="tabela"><thead><tr><th scope="col">A<th scope="col">B</thead><tbody>\n<tr class="total"><th scope="row">x<br>y<td>1<tr><th scope="row">z<td class="oculto"></tbody></table>\n<p>1 </p>')
    assert site.sem_fechos(inteiro) == curto and site.sem_fechos(curto) == curto
    # Tag que só começa igual não conta, e espaço dentro da célula continua lá.
    assert site.sem_fechos("<tr><td>a </td><track></tr>") == "<tr><td>a </td><track></tr>" and site.sem_fechos("<tr><td>a </td></tr><tr>") == "<tr><td>a <tr>"
    assert Pagina(curto).linhas == Pagina(inteiro).linhas == [["A", "B"], ["xy", "1"], ["z", ""]]
    assert com_fechos(curto) == re.sub(r"</tr>\n", "</tr>", inteiro)


@pytest.mark.parametrize("torto", ["<table><tbody><tr><td>1</tbody>", "<table><tr><td><p>1</tr></table>", "<table><tbody><tr><td>1</table>", "<p><b>1</p></b>"])
def test_o_leitor_dos_testes_so_aceita_a_falta_que_o_padrao_dispensa(torto):
    with pytest.raises(AssertionError):
        Pagina(torto)


def test_as_paginas_saem_sem_fechos_e_com_as_mesmas_tabelas(tmp_path, pasta, dados):
    html = montar(tmp_path / "s", inpe_local=pasta)[f"municipio/{SANTOS}/index.html"].decode("utf-8")
    assert "</td>" not in html and "</th>" not in html and "</tr>" not in html
    inteiro = com_fechos(html)
    assert secao(dados, SANTOS) in inteiro and Pagina(inteiro).linhas == Pagina(html).linhas
