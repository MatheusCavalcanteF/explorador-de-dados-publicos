"""Página do município com as lavouras e os rebanhos, no build local (--agropecuaria-local), sobre Parquets sintéticos. A
publicação está em test_agropecuaria_isolada.py.

Sem rede e sem dependências de requirements-sih.txt (apenas biblioteca padrão, pyarrow, yaml e pytest). Os arquivos saem das
funções de gravação da própria coleta, para o formato ser o mesmo.
"""
import ast
import copy
import json
import re
import sys
from pathlib import Path

import pyarrow as pa
import pytest
import test_agropecuaria as origem_falsa
import yaml
from test_site import coleta, ler
from test_site_educacao import educacao_sintetica
from test_site_pib import Pagina, pib_sintetico

from pipeline import __main__ as cli
from pipeline import agropecuaria as agro
from pipeline import catalogo, site, site_agropecuaria

RAIZ = Path(__file__).resolve().parent.parent
REGRAS = yaml.safe_load((RAIZ / "catalogo" / "agropecuaria.yaml").read_text(encoding="utf-8"))
PAM, PPM = REGRAS["tabelas"]["pam"], REGRAS["tabelas"]["ppm"]
ANOS = range(2013, 2026)
NBSP = " "
SANTOS, HERVAL, BOA = "3548500", "4206504", "5101837"
JAPERI, ANTIGO, ZERADO, SEM_INFORMACAO = "3302270", "1100015", "2605459", "1100023"
# Declarados sem dado no catálogo: um nas duas pesquisas, um só na PAM e um só na PPM.
SAO_CAETANO, SANTA_CRUZ, AGUAS = "3548807", "1506401", "3500600"
NAS_TABELAS = sorted([SANTOS, HERVAL, BOA, JAPERI, ANTIGO, ZERADO, SEM_INFORMACAO, SANTA_CRUZ, AGUAS])
# A página põe o valor primeiro. É a ordem inversa da coleta, que é a de DE_SANTOS e dos valores sintéticos.
CABECALHO = [f"Valor da produção (R${NBSP}mil)", "Quantidade (t)", "Área colhida (ha)", "Área plantada (ha)"]
# As sete lavouras de Santos em 2025, da maior para a menor em valor.
DE_SANTOS = {"banana": (310, 300, 4500, 9100), "mandioca": (120, 118, 2100, 3050), "milho": (90, 90, 480, 610), "arroz": (70, 65, 210, 402),
             "feijao": (40, 40, 38, 201), "tomate": (2, 2, 95, 190), "uva": (1, 1, 12, 77)}


def valores_padrao():
    """{(tabela, categoria): {(município, ano): células}}, com o número ou o sinal da origem. O que não está aqui é `-`."""
    v = {(s, c): {} for s, t in REGRAS["tabelas"].items() for c in t["categorias"]}
    for ano in ANOS:
        n = ano - 2012
        for lavoura, celulas in DE_SANTOS.items():
            v["pam", lavoura][SANTOS, ano] = tuple(x * n for x in celulas)
        if ano <= 2020:
            v["pam", "cafe"][SANTOS, ano] = (50, 50, 60, 900_000)
        for rebanho, cabecas in {"bovinos": 1200, "suinos": 800, "suinos_matrizes": 90, "galinaceos": 51_000, "galinhas": 30_000}.items():
            v["ppm", rebanho][SANTOS, ano] = (cabecas * n,)
        # Herval tem um caso de cada: lavoura perdida, valor sem número, sigilo, não se aplica, sem dado e o zero escrito.
        v["pam", "soja"][HERVAL, ano] = (1000, 990, 3300, 5005)
        v["pam", "trigo"][HERVAL, ano] = (40, "-", "-", "-")
        v["pam", "fumo"][HERVAL, ano] = (7, 7, 15, "-")
        v["pam", "cacau"][HERVAL, ano] = ("X", "X", "X", "X")
        v["pam", "uva"][HERVAL, ano] = ("..",) * 4
        v["pam", "laranja"][HERVAL, ano] = ("...",) * 4
        v["ppm", "bovinos"][HERVAL, ano] = (0,)
        v["ppm", "equinos"][HERVAL, ano] = ("X",)
        v["ppm", "ovinos"][HERVAL, ano] = ("...",)
        v["ppm", "caprinos"][HERVAL, ano] = (25,)
        v["ppm", "bovinos"][JAPERI, ano] = (900,)
        for s, t in REGRAS["tabelas"].items():
            for c in t["categorias"]:
                sem = ("...",) * len(t["variaveis"])
                # Boa Esperança só tem número em 2025; o outro tem dado até 2022, e o terceiro, nunca.
                if ano < 2025:
                    v[s, c][BOA, ano] = sem
                if ano > 2022:
                    v[s, c][ANTIGO, ano] = sem
                v[s, c][SEM_INFORMACAO, ano] = sem
        v["pam", "soja"][BOA, 2025], v["ppm", "bovinos"][BOA, 2025] = (90_000, 90_000, 310_000, 540_000), (12_000,)
        if ano <= 2022:
            v["pam", "milho"][ANTIGO, ano], v["ppm", "suinos"][ANTIGO, ano] = (30, 30, 120, 95), (44,)
    v["ppm", "galinhas"][JAPERI, 2017] = (120,)                  # a célula declarada no catálogo, com `-` no total
    return v


def agro_sintetica(pasta, valores=None, mudar=lambda resumo: None, mexer=lambda tabelas: None):
    """A saída de `python -m pipeline.agropecuaria coletar`. `mexer` troca Parquets antes da gravação, e `mudar`, o resumo no fim."""
    valores, tabelas, fichas = valores or valores_padrao(), {}, {}
    for sigla, t in REGRAS["tabelas"].items():
        presentes = [c for c in NAS_TABELAS if c not in t["municipios_sem_dado"]]
        for categoria in t["categorias"]:
            partes = []
            for ano in ANOS:
                linhas = []
                for codigo in presentes:
                    celulas = valores[sigla, categoria].get((codigo, ano), ("-",) * len(t["variaveis"]))
                    sinais = {x for x in celulas if x in agro.SINAIS}
                    linhas.append((codigo, [None if x in agro.SINAIS else x for x in celulas], min(sinais, default=None)))
                partes.append(agro.tabela(t, categoria, ano, linhas))
            tabelas[f"{sigla}/{categoria}.parquet"] = pa.concat_tables(partes)
        fichas[sigla] = {c: t[c] for c in ("tabela", "nome", "chave", "classificacao", "variaveis")} | {
            "categorias": {c: {k: r[k] for k in ("id", "nome", "rotulo", "desde", "parte_de") if k in r} for c, r in t["categorias"].items()},
            "anos": {str(a): {"modificacao": "23/10/2026" if a == 2025 else "18/09/2025", "municipios": len(presentes),
                              "municipios_sem_dado": sorted(t["municipios_sem_dado"]), "municipios_so_com_reticencias": [],
                              "somas": {"iguais": 0, "arredondamento": 0, "sigilo": 0, "sem_total": 0, "maior_diferenca": 0},
                              "partes_maiores_que_o_total": [{"categoria": "galinhas", "municipio": JAPERI}] if (sigla, a) == ("ppm", 2017) else []} for a in ANOS}}
    mexer(tabelas)
    base = REGRAS["base"]
    pedido = lambda i: {"url": f"{agro.V3}/5457/periodos/{i}", "modificacao": "23/10/2026", "bytes": 10_025_340, "sha256": "a" * 64}
    resumo = {"coletado_em": "2026-12-25T01:30:00Z", "catalogo": "catalogo/agropecuaria.yaml", "publicacao": REGRAS["publicacao"],
              "base": {c: base[c] for c in ("id", "nome", "orgao", "licenca")}, "supressao": base["supressao"], "sinais": REGRAS["sinais"],
              "ressalvas": REGRAS["ressalvas"], "tabelas": fichas, "pedidos": [pedido(i) for i in range(65)]}
    agro.gravar(tabelas, resumo, pasta, REGRAS)
    lido = json.loads((pasta / "agropecuaria.json").read_text(encoding="utf-8"))
    mudar(lido)
    (pasta / "agropecuaria.json").write_text(json.dumps(lido, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return pasta


@pytest.fixture(autouse=True)
def fora_do_ci(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)


@pytest.fixture(scope="module")
def pasta(tmp_path_factory):
    return agro_sintetica(tmp_path_factory.mktemp("agro") / "agropecuaria")


@pytest.fixture(scope="module")
def dados(pasta):
    return site_agropecuaria.carregar(pasta)


def arquivos(pasta):
    return {p.relative_to(pasta).as_posix(): p.read_bytes() for p in sorted(pasta.rglob("*")) if p.is_file()}


@pytest.fixture(scope="module")
def sites(pasta, tmp_path_factory):
    """(sem a opção, com a opção): os arquivos dos dois sites."""
    raiz = tmp_path_factory.mktemp("sites")
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv("GITHUB_ACTIONS", raising=False)
        mp.delenv("CI", raising=False)
        site.construir(coleta(), catalogo.carregar(), raiz / "sem", execucao="1")
        site.construir(coleta(), catalogo.carregar(), raiz / "com", execucao="1", agropecuaria_local=pasta)
    return arquivos(raiz / "sem"), arquivos(raiz / "com")


def municipio(codigo, nome="Município"):
    return {"codigo": codigo, "nome": nome}


def secao(codigo, dados, nome="Município"):
    html = site_agropecuaria.secao(municipio(codigo, nome), dados)
    Pagina(html)
    return html


def bloco(html, titulo):
    """Da marca <h3> que começa com `titulo` até a próxima."""
    (parte,) = [p for p in html.split("<h3>")[1:] if p.startswith(titulo)]
    return "<h3>" + parte.replace("\n</section>", "")


def aberto(html):
    return html.split("<details")[0]


def linhas(html):
    return Pagina(html).linhas


def series(html):
    """{título: {ano: {cabeçalho: célula}}} das séries recolhidas de um bloco."""
    saida = {}
    for parte in html[html.index("<summary>"):].split("<div class=\"rolagem\">")[1:]:
        cabecalho, *corpo = linhas('<div class="rolagem">' + parte[:parte.index("</div>")] + "</div>")
        saida[len(saida)] = {l[0]: dict(zip(cabecalho[1:], l[1:], strict=True)) for l in corpo}
    titulos = re.findall(r"<h4>(.*?)</h4>", html) or ["rebanhos"]
    return dict(zip(titulos, saida.values(), strict=True))


def brasileiro(n):
    return f"{n:,}".replace(",", ".")


# --- Isolamento -----------------------------------------------------------------------------------------------


def test_so_usa_a_biblioteca_padrao_pyarrow_e_yaml():
    importados = set()
    for no in ast.walk(ast.parse((RAIZ / "pipeline" / "site_agropecuaria.py").read_text(encoding="utf-8"))):
        if isinstance(no, ast.Import):
            importados |= {a.name.split(".")[0] for a in no.names}
        elif isinstance(no, ast.ImportFrom):
            assert not no.level, "nenhum módulo do pipeline"
            importados.add(no.module.split(".")[0])
    assert importados - set(sys.stdlib_module_names) == {"pyarrow", "yaml"}


def test_sem_a_opcao_nao_ha_vestigio_da_agropecuaria(sites):
    sem, _ = sites
    # A página de consulta fica de fora: a lista de temas do catálogo já tinha a agropecuária, sem nenhuma base.
    paginas = {n: d.decode("utf-8") for n, d in sem.items() if n.endswith(".html") and n != "consulta/index.html"}
    assert len([n for n in paginas if n.startswith("municipio/")]) == 3
    for nome, html in paginas.items():
        for termo in ("gropecu", "Lavoura", "lavoura", "Rebanho", "rebanho", "PAM", "PPM"):
            assert termo not in html, (nome, termo)
    assert "agropecuaria" not in json.loads(sem["versao.json"]) and not [n for n in sem if "agro" in n]


def test_a_opcao_so_acrescenta_dois_blocos_as_paginas_de_municipio(sites, dados):
    sem, com = sites
    paginas = {f"municipio/{c}/index.html": (c, n) for c, n in ((SANTOS, "Santos"), (HERVAL, "Herval d'Oeste & <Teste>"), (BOA, "Boa Esperança do Norte"))}
    assert sem.keys() == com.keys()                        # os Parquets não vão para o site
    assert {n for n in sem if sem[n] != com[n]} == {"versao.json", *paginas}
    for pagina, (codigo, nome) in paginas.items():
        html = com[pagina].decode("utf-8")
        for trecho in ("\n" + site_agropecuaria.secao(municipio(codigo, nome), dados), "\n" + site_agropecuaria.fonte(dados)):
            assert html.count(trecho) == 1
            html = html.replace(trecho, "")
        # Tirando os dois, sobra a página de sempre, byte a byte.
        assert html.encode("utf-8") == sem[pagina]
    versao = json.loads(com["versao.json"])
    assert versao.pop("agropecuaria") == "build local, fora do catálogo publicado" and versao == json.loads(sem["versao.json"])


@pytest.mark.parametrize("variavel", ["GITHUB_ACTIONS", "CI"])
def test_opcao_local_para_no_ci_sem_criar_saida_nem_tocar_catalogo(tmp_path, monkeypatch, variavel, pasta):
    catalogos = [RAIZ / "catalogo" / n for n in ("catalogo.yaml", "agropecuaria.yaml")]
    antes = [c.read_bytes() for c in catalogos]
    monkeypatch.setenv(variavel, "true")
    with pytest.raises(site.ErroBuildLocal, match="--agropecuaria-local é só para build local: no CI, a agropecuária segue publicacao.site de catalogo/agropecuaria.yaml"):
        site.construir(coleta(), catalogo.carregar(), tmp_path / "site", agropecuaria_local=pasta)
    assert not (tmp_path / "site").exists() and [c.read_bytes() for c in catalogos] == antes
    assert REGRAS["publicacao"] == {"site": False}


def test_nenhum_workflow_usa_a_opcao():
    for workflow in (RAIZ / ".github" / "workflows").glob("*.yml"):
        assert "--agropecuaria-local" not in workflow.read_text(encoding="utf-8"), workflow.name


# --- Lavouras -------------------------------------------------------------------------------------------------


def test_lavouras_do_ultimo_ano_em_ordem_de_valor_com_a_unidade_em_cada_coluna(dados):
    html = secao(SANTOS, dados, "Santos")
    assert html.startswith('<section class="agropecuaria" aria-labelledby="agropecuaria">\n<h2 id="agropecuaria">Agropecuária</h2>\n<p>Lavouras e rebanhos de Santos, ')
    assert "toneladas de lavouras diferentes não se somam, nem cabeças de rebanhos diferentes" in html and "a preços correntes, sem correção pela inflação" in html
    for proibido in ("<svg", "<script", "style=", "<details open"):
        assert proibido not in html
    lavouras = aberto(bloco(html, "Lavouras em 2025"))
    cabecalho, *corpo = linhas(lavouras)
    assert cabecalho == ["Lavoura", *CABECALHO]
    assert corpo == [[PAM["categorias"][c]["rotulo"], *(brasileiro(13 * x) for x in celulas[::-1])] for c, celulas in DE_SANTOS.items()]
    # O que não está na tabela está dito, e a lavoura que acabou em 2020 está entre as que têm zero.
    zero = re.search(r"<p>Com zero em 2025: (.*?)\.</p>", lavouras)[1]
    assert zero == "soja, cana-de-açúcar, café (arábica e canephora), algodão herbáceo em caroço, laranja, fumo em folha, cacau em amêndoa, açaí cultivado e trigo"
    assert "Sem dado" not in lavouras and "Nas células" not in lavouras


def test_a_pagina_mostra_todas_as_variaveis_do_catalogo_na_unidade_dele():
    assert set(site_agropecuaria.COLUNAS) == set(PAM["variaveis"]) and list(PPM["variaveis"]) == ["cabecas"]
    curta = {"Hectares": "(ha)", "Toneladas": "(t)", "Mil Reais": f"(R${NBSP}mil)"}
    for variavel, regra in PAM["variaveis"].items():
        assert site_agropecuaria.COLUNAS[variavel].endswith(curta[regra["unidade"]]), variavel


def test_serie_das_principais_lavouras_recolhida(dados):
    lavouras = bloco(secao(SANTOS, dados), "Lavouras em 2025")
    assert lavouras.count('<details class="detalhe"><summary>Série das principais lavouras (2013–2025)</summary>') == 1
    assert "Das 8 lavouras com registro no período, estão aqui as 5 mais recentes e de maior valor." in lavouras
    # O café valia mais que todas, mas acabou em 2020: não passa à frente do que o município ainda planta.
    assert list(series(lavouras)) == [PAM["categorias"][c]["rotulo"] for c in ("banana", "mandioca", "milho", "arroz", "feijao")]
    for categoria, serie in zip(DE_SANTOS, series(lavouras).values()):
        assert list(serie) == [str(a) for a in reversed(ANOS)]
        for ano, celulas in serie.items():
            assert celulas == dict(zip(CABECALHO, (brasileiro((int(ano) - 2012) * x) for x in DE_SANTOS[categoria][::-1])))


def test_lavoura_que_acabou_entra_na_serie_depois_das_atuais(dados):
    poucas = copy.deepcopy(dados)
    linhas_ = poucas.pesquisas["pam"].linhas[SANTOS]
    for chave in [k for k in linhas_ if k[0] not in ("milho", "uva", "cafe")]:
        del linhas_[chave]
    lavouras = bloco(secao(SANTOS, poucas), "Lavouras em 2025")
    assert list(series(lavouras)) == ["Milho", "Uva", "Café (arábica e canephora)"] and "mais recentes" not in lavouras
    cafe = series(lavouras)["Café (arábica e canephora)"]
    assert set(cafe["2021"].values()) == {"zero"} and cafe["2020"]["Quantidade (t)"] == "60"
    assert "Nas células, “zero” é o que o IBGE registrou como nenhum." in lavouras


# --- Rebanhos -------------------------------------------------------------------------------------------------


def test_rebanhos_na_ordem_do_catalogo_com_a_parte_separada_do_total(dados):
    rebanhos = bloco(secao(SANTOS, dados), "Rebanhos em 2025")
    assert linhas(aberto(rebanhos)) == [
        ["Rebanho", "2025 (cabeças)"], ["Bovinos", "15.600"], ["Suínos", "10.400"], ["Matrizes de suínos, parte de suínos", "1.170"],
        ["Galináceos", "663.000"], ["Galinhas, parte de galináceos", "390.000"]]
    # A parte também se distingue na cor, e só ela.
    assert re.findall(r'<tr class="situacao"><th scope="row">(.*?),', rebanhos) == ["Matrizes de suínos", "Galinhas"]
    assert '<p class="nota">Não some a parte com o total: matrizes de suínos já estão em suínos e galinhas já estão em galináceos.</p>' in aberto(rebanhos)
    assert "Com zero em 2025: bubalinos, equinos, caprinos, ovinos e codornas." in aberto(rebanhos)
    (serie,) = series(rebanhos).values()
    assert "Série dos rebanhos (2013–2025)" in rebanhos and list(serie) == [str(a) for a in reversed(ANOS)]
    assert serie["2013"] == {"Bovinos (cabeças)": "1.200", "Suínos (cabeças)": "800", "Matrizes de suínos, parte de suínos (cabeças)": "90",
                             "Galináceos (cabeças)": "51.000", "Galinhas, parte de galináceos (cabeças)": "30.000"}


def test_quem_nao_tem_a_parte_nao_ganha_o_aviso_dela(dados):
    rebanhos = bloco(secao(HERVAL, dados), "Rebanhos em 2025")
    assert "parte" not in rebanhos and 'class="situacao"' not in rebanhos


def test_nenhuma_soma_de_lavouras_ou_de_rebanhos(dados):
    html = secao(SANTOS, dados)
    assert not re.search(r"\btotal (geral|das|dos)\b|<th[^>]*>Total", html, re.I)
    for ano in ANOS:
        n = ano - 2012
        for i in range(4):
            assert f">{brasileiro(n * sum(v[i] for v in DE_SANTOS.values()))}<" not in html
        for soma in (1200 + 800 + 51_000, 1200 + 800 + 90 + 51_000 + 30_000, 800 + 90, 51_000 + 30_000):
            assert f">{brasileiro(n * soma)}<" not in html


def test_parte_maior_que_o_total_na_origem_e_dita_so_no_municipio_dela(dados):
    html = secao(JAPERI, dados, "Japeri")
    nota = "Em 2017, o IBGE publica mais galinhas (120) do que galináceos (zero), embora a parte esteja no total. Os números estão como na origem."
    assert html.count(f'<p class="nota">{nota}</p>') == 1
    (serie,) = series(bloco(html, "Rebanhos em 2025")).values()
    # A coluna do total não tem número em ano nenhum e fica fora: a nota é que diz o que a origem traz nele.
    assert serie["2017"] == {"Bovinos (cabeças)": "900", "Galinhas, parte de galináceos (cabeças)": "120"}
    assert serie["2018"]["Galinhas, parte de galináceos (cabeças)"] == "zero"
    for codigo in (SANTOS, HERVAL, BOA, ANTIGO):
        assert "publica mais" not in secao(codigo, dados)


# --- Sinais ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("celula, html", [
    (0, "<td>0</td>"), (1234567, "<td>1.234.567</td>"), ("-", '<td class="oculto">zero</td>'), ("...", '<td class="oculto">sem dado</td>'),
    ("..", '<td class="oculto">não se aplica</td>'), ("X", '<td class="oculto">sigilo</td>'),
])
def test_cada_sinal_tem_o_proprio_texto(celula, html):
    assert site_agropecuaria._celula(celula) == html


def test_sinais_nao_se_confundem_com_zero_nem_entre_si(dados):
    html = secao(HERVAL, dados)
    lavouras = bloco(html, "Lavouras em 2025")
    assert linhas(aberto(lavouras)) == [
        ["Lavoura", *CABECALHO], ["Soja", "5.005", "3.300", "990", "1.000"],
        # Sem número no valor, vão para o fim, na ordem do catálogo: valor registrado como nenhum, sigilo e lavoura perdida.
        ["Fumo em folha", "zero", "15", "7", "7"], ["Cacau em amêndoa", *["sigilo"] * 4], ["Trigo", "zero", "zero", "zero", "40"]]
    assert ("Nas células, “zero” é o que o IBGE registrou como nenhum; “sigilo” não é zero, é número que o IBGE omite para não identificar quem informou."
            in aberto(lavouras))
    frases = re.search(r"<p>(Com zero em 2025: .*?)</p>", lavouras)[1]
    assert frases.endswith(" e açaí cultivado. Sem dado em 2025, o que não é zero: laranja. Não se aplica em 2025: uva.")
    assert "laranja" not in frases.split(".")[0] and "uva" not in frases.split(".")[0] and "cacau" not in frases
    rebanhos = bloco(html, "Rebanhos em 2025")
    # O zero escrito na origem é número, e a legenda diz de onde ele vem.
    assert linhas(aberto(rebanhos)) == [["Rebanho", "2025 (cabeças)"], ["Bovinos", "0"], ["Equinos", "sigilo"], ["Caprinos", "25"]]
    assert "“0” é um valor pequeno, que o arredondamento levou a zero" in aberto(rebanhos)
    assert "Sem dado em 2025, o que não é zero: ovinos." in rebanhos
    # Nenhuma célula vazia, e nenhum traço: no PIB, na mesma página, ele quer dizer que não há dado.
    celulas = [c for l in linhas(html) for c in l]
    assert not {"", "-", "—", "...", "..", "X"} & set(celulas)


def test_municipio_que_so_tem_dado_no_ultimo_ano_nao_ganha_serie(dados):
    html = secao(BOA, dados, "Boa Esperança do Norte")
    lavouras, rebanhos = bloco(html, "Lavouras em 2025"), bloco(html, "Rebanhos em 2025")
    assert linhas(lavouras)[1:] == [["Soja", "540.000", "310.000", "90.000", "90.000"]] and linhas(rebanhos)[1:] == [["Bovinos", "12.000"]]
    for parte, quem in ((lavouras, "das lavouras"), (rebanhos, "dos rebanhos")):
        assert f'<p class="nota">O IBGE não tem dado {quem} de Boa Esperança do Norte de 2013 a 2024. A falta de dado não é zero.</p>' in parte
    # Doze linhas de "sem dado" não diriam mais que a frase.
    assert "<details" not in html and "<td class=\"oculto\">" not in html


def test_ano_sem_dado_nenhum_sai_da_serie_e_e_dito(dados):
    falhas = copy.deepcopy(dados)
    for pesquisa in falhas.pesquisas.values():
        for ano in (2013, 2014, 2019):
            for c, r in pesquisa.regra["categorias"].items():
                pesquisa.linhas[SANTOS][c, ano] = ("...",) * len(pesquisa.regra["variaveis"])
    html = secao(SANTOS, falhas, "Santos")
    for titulo, quem in (("Lavouras em 2025", "das lavouras"), ("Rebanhos em 2025", "dos rebanhos")):
        parte = bloco(html, titulo)
        assert f"O IBGE não tem dado {quem} de Santos de 2013 a 2014 e em 2019. A falta de dado não é zero.</p>" in parte
        for serie in series(parte).values():
            assert list(serie) == [str(a) for a in range(2025, 2014, -1) if a != 2019]
        assert "(2015–2025)</summary>" in parte


def test_lavoura_sem_dado_num_ano_que_tem_os_outros_nao_vira_zero(dados):
    # Como o açaí, que só tem número a partir de 2015.
    acai = copy.deepcopy(dados)
    for ano in ANOS:
        acai.pesquisas["pam"].linhas[BOA]["soja", ano] = (10, 10, 30, 50)
        acai.pesquisas["pam"].linhas[BOA]["acai", ano] = ("...",) * 4 if ano < 2015 else (3, 3, 12, 30)
    lavouras = bloco(secao(BOA, acai), "Lavouras em 2025")
    serie = series(lavouras)["Açaí cultivado"]
    assert {a for a, l in serie.items() if set(l.values()) == {"sem dado"}} == {"2013", "2014"} and len(serie) == 13
    assert "Nas células, “sem dado” não é zero, é número que o IBGE não tem." in lavouras


def test_sem_dado_no_ultimo_ano_mostra_o_ultimo_que_tem_e_diz(dados):
    html = secao(ANTIGO, dados, "Alta Floresta D'Oeste")
    lavouras, rebanhos = bloco(html, "Lavouras em 2022"), bloco(html, "Rebanhos em 2022")
    assert ("O IBGE não tem dado das lavouras de Alta Floresta D&#x27;Oeste de 2023 a 2025. A falta de dado não é zero. "
            "O que está abaixo é de 2022, o último ano com informação.") in lavouras
    assert "dado dos rebanhos de Alta Floresta" in rebanhos and "em 2025" not in html
    assert [list(s) for s in series(lavouras).values()] == [[str(a) for a in range(2022, 2012, -1)]]
    assert linhas(aberto(lavouras))[1] == ["Milho", "95", "120", "30", "30"] and linhas(aberto(rebanhos)) == [["Rebanho", "2022 (cabeças)"], ["Suínos", "44"]]


def test_zero_no_ultimo_ano_nao_recua_para_um_ano_antigo(dados):
    # Quem deixou de plantar tem zero em 2025, que é informação; o que plantava fica na série.
    parou = copy.deepcopy(dados)
    for (categoria, ano) in list(parou.pesquisas["pam"].linhas[SANTOS]):
        if ano > 2019:
            del parou.pesquisas["pam"].linhas[SANTOS][categoria, ano]
    lavouras = bloco(secao(SANTOS, parou), "Lavouras em 2025")
    assert '<p class="nota">Em 2025, o IBGE registra zero nas 16 lavouras desta página.</p>' in lavouras
    assert "<table" not in aberto(lavouras) and list(series(lavouras))[0] == "Café (arábica e canephora)"


# --- Estado vazio ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("codigo, nome, lavouras, rebanhos", [
    (SAO_CAETANO, "São Caetano do Sul", "A Produção Agrícola Municipal (PAM), do IBGE, não traz São Caetano do Sul de 2013 a 2025. A ausência não é zero.",
     "A Pesquisa da Pecuária Municipal (PPM), do IBGE, não traz São Caetano do Sul de 2013 a 2025. A ausência não é zero."),
    (SEM_INFORMACAO, "Ariquemes", "O IBGE não tem dado das lavouras de Ariquemes de 2013 a 2025. A falta de dado não é zero.",
     "O IBGE não tem dado dos rebanhos de Ariquemes de 2013 a 2025. A falta de dado não é zero."),
    (ZERADO, "Fernando de Noronha", "O IBGE registra zero nas 16 lavouras desta página, em Fernando de Noronha, de 2013 a 2025.",
     "O IBGE registra zero nos 10 rebanhos desta página, em Fernando de Noronha, de 2013 a 2025."),
])
def test_municipio_sem_producao_tem_so_o_texto(dados, codigo, nome, lavouras, rebanhos):
    html = secao(codigo, dados, nome)
    assert html == ('<section class="agropecuaria" aria-labelledby="agropecuaria">\n<h2 id="agropecuaria">Agropecuária</h2>\n'
                    f'<h3>Lavouras</h3>\n<p class="nota">{lavouras}</p>\n<h3>Rebanhos</h3>\n<p class="nota">{rebanhos}</p>\n</section>')


def test_zero_em_tudo_com_anos_sem_dado_diz_as_duas_coisas(dados):
    misto = copy.deepcopy(dados)
    misto.pesquisas["pam"].linhas[ZERADO] = {(c, a): ("...",) * 4 for c in PAM["categorias"] for a in range(2016, 2026)}
    html = secao(ZERADO, misto, "Lugar")
    assert ("O IBGE registra zero nas 16 lavouras desta página, em Lugar, de 2013 a 2015. O IBGE não tem dado das lavouras de Lugar de 2016 a 2025. "
            "A falta de dado não é zero.") in bloco(html, "Lavouras")
    assert "<table" not in html and "<details" not in html


def test_municipio_so_numa_das_pesquisas(dados):
    for codigo, fora in ((SANTA_CRUZ, "Lavouras"), (AGUAS, "Rebanhos")):
        com_algo = copy.deepcopy(dados)
        sigla, categoria, celulas = ("ppm", "bubalinos", (70,)) if fora == "Lavouras" else ("pam", "cana", (5, 5, 300, 40))
        com_algo.pesquisas[sigla].linhas[codigo] = {(categoria, 2025): celulas}
        html = secao(codigo, com_algo, "Lugar")
        assert "<table" not in bloco(html, fora) and "do IBGE, não traz Lugar" in bloco(html, fora)
        assert len(linhas(html)) == 2 + 14                   # a tabela do ano e a série do que existe
        assert "não se somam" in html and ("valor da produção" in html.split("<h3>")[0]) == (fora == "Rebanhos")


# --- Fonte e método -------------------------------------------------------------------------------------------


def test_fonte_diz_orgao_acesso_cobertura_unidades_sinais_coleta_e_ressalvas(sites, dados):
    html = sites[1][f"municipio/{SANTOS}/index.html"].decode("utf-8")
    Pagina(html)
    texto = site_agropecuaria.fonte(dados)
    assert texto in html[html.index('<details class="fonte">'):] and texto == site_agropecuaria.fonte(dados, coleta())
    fichas = dict(re.findall(r"<dt>(.*?)</dt><dd>(.*?)</dd>", texto, re.S))
    assert list(fichas) == ["Órgão e pesquisa", "Acesso", "Período de referência", "Cobertura", "Unidades", "Sinais do IBGE", "Coleta", "Supressão", "Ressalvas"]
    assert fichas["Órgão e pesquisa"] == "IBGE. Produção Agrícola Municipal e Pesquisa da Pecuária Municipal."
    assert re.findall(r'<a href="(.*?)">', fichas["Acesso"]) == ["https://sidra.ibge.gov.br/tabela/5457", "https://sidra.ibge.gov.br/tabela/3939"]
    assert fichas["Período de referência"] == "2013–2025" and "As 16 lavouras" in fichas["Cobertura"] and "os 10 rebanhos" in fichas["Cobertura"]
    assert all(u in fichas["Unidades"] for u in ("hectares (ha)", "toneladas (t)", "R$ mil", "cabeças"))
    for sinal, nosso in (("-", "zero"), ("..", "não se aplica"), ("...", "sem dado"), ("X", "sigilo")):
        assert f"<li><code>{sinal}</code> sai como “{nosso}”: {REGRAS['sinais'][sinal]}.</li>" in fichas["Sinais do IBGE"]
    # 01:30 UTC de 25/12 ainda é 24/12 em Brasília. A data na origem é a mais nova entre as dos anos, e não a última lida.
    assert fichas["Coleta"].startswith("65 respostas da API de agregados do IBGE (651,6 MB), modificadas na origem até 23/10/2026 e coletadas em 24/12/2026.")
    assert fichas["Supressão"].startswith("Não se aplica. Agregado oficial")
    # As crases do catálogo viram marcação, e as quatro células incoerentes da origem estão ditas.
    assert fichas["Ressalvas"].count("<li>") == len(REGRAS["ressalvas"]) and "`" not in texto and "<code>...</code> quer dizer" in texto
    assert all(m in fichas["Ressalvas"] for m in ("Japeri (RJ) em 2017", "Primavera (PE) em 2020", "Itaquara (BA) em 2021", "Andradina (SP) em 2023"))


def test_nome_do_municipio_e_textos_do_catalogo_sao_escapados(sites, dados):
    html = sites[1][f"municipio/{HERVAL}/index.html"].decode("utf-8")
    assert "Lavouras e rebanhos de Herval d&#x27;Oeste &amp; &lt;Teste&gt;, " in html
    ataque, escapado = '<script>alert("x")</script>', "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;"
    ruim = copy.deepcopy(dados)
    ruim.regras["ressalvas"].append(ataque)
    ruim.regras["base"]["supressao"]["motivo"] = ruim.regras["base"]["orgao"] = ruim.regras["base"]["nome"] = ruim.regras["sinais"]["X"] = ataque
    for t in ruim.regras["tabelas"].values():
        for c in t["categorias"].values():
            c["rotulo"] = ataque
    for codigo in (SANTOS, HERVAL, BOA, JAPERI, ANTIGO, SAO_CAETANO, ZERADO, SEM_INFORMACAO):
        texto = site_agropecuaria.secao(municipio(codigo, ataque), ruim) + site_agropecuaria.fonte(ruim)
        assert "<script" not in texto and texto.count(escapado) >= 7, codigo


# --- Validação ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("mudar, mensagem", [
    *[(lambda r, c=c: r.pop(c), f"falta {c}") for c in ("base", "supressao", "sinais", "ressalvas")],
    (lambda r: r["base"].update(orgao="Outro"), "base diverge de catalogo/agropecuaria.yaml: rode de novo"),
    (lambda r: r["sinais"].update(X="zero"), "sinais diverge"),
    (lambda r: r["ressalvas"].pop(), "ressalvas diverge"),
    (lambda r: r["supressao"].update(motivo=""), "supressao diverge"),
    (lambda r: r.pop("coletado_em"), "sem a data da coleta"),
    (lambda r: r.update(coletado_em="2026-13-45T00:00:00Z"), "sem a data da coleta"),
    (lambda r: r.pop("pedidos"), "pedidos sem o endereço"),
    (lambda r: r.update(pedidos=[]), "pedidos sem o endereço"),
    (lambda r: r["pedidos"][3].update(url="https://exemplo.org/x"), "pedidos sem o endereço"),
    (lambda r: r["pedidos"][3].update(sha256="abc"), "pedidos sem o endereço, os bytes ou o SHA-256"),
    (lambda r: r["pedidos"][3].update(bytes="1"), "pedidos sem o endereço, os bytes"),
    (lambda r: r.pop("tabelas"), "tabelas não são"),
    (lambda r: r["tabelas"].pop("ppm"), "tabelas não são"),
    (lambda r: r["tabelas"]["pam"].pop("variaveis"), "falta pam.variaveis"),
    (lambda r: r["tabelas"]["pam"]["variaveis"]["quantidade_t"].update(unidade="Quilogramas"), "pam.variaveis diverge"),
    (lambda r: r["tabelas"]["ppm"]["categorias"]["galinhas"].pop("parte_de"), "ppm.categorias diverge"),
    (lambda r: r["tabelas"]["ppm"].update(tabela=1), "ppm.tabela diverge"),
    (lambda r: r["tabelas"]["pam"].pop("anos"), "pam: anos não são os de catalogo/agropecuaria.yaml \\(2013 a 2025\\)"),
    (lambda r: r["tabelas"]["pam"]["anos"].pop("2013"), "pam: anos não são"),
    (lambda r: r["tabelas"]["pam"]["anos"]["2015"].pop("municipios"), "pam 2015 sem a cobertura"),
    (lambda r: r["tabelas"]["pam"]["anos"]["2015"].update(municipios=99), "2015 tem 8 municípios, e agropecuaria.json declara 99"),
    (lambda r: r["tabelas"]["pam"]["anos"]["2015"].update(modificacao="ontem"), "pam 2015 sem a data de modificação"),
    (lambda r: r["tabelas"]["ppm"]["anos"]["2015"]["municipios_sem_dado"].pop(), "ppm 2015: municipios_sem_dado diverge"),
    (lambda r: r["tabelas"]["ppm"]["anos"]["2015"].pop("partes_maiores_que_o_total"), "ppm 2015: partes_maiores_que_o_total diverge"),
    # Só as quatro células do catálogo podem estar lá, no ano delas.
    (lambda r: r["tabelas"]["ppm"]["anos"]["2018"].update(partes_maiores_que_o_total=[{"categoria": "galinhas", "municipio": JAPERI}]), "ppm 2018: partes_maiores"),
    (lambda r: r.pop("arquivos"), "arquivos não são um por lavoura"),
    (lambda r: r["arquivos"].pop("pam/soja.parquet"), "arquivos não são um por lavoura"),
    (lambda r: r["arquivos"].update({"../fora.parquet": {}}), "arquivos não são um por lavoura"),
    (lambda r: r["arquivos"]["pam/soja.parquet"].pop("bytes"), "metadados inválidos para pam/soja.parquet"),
    (lambda r: r["arquivos"]["pam/soja.parquet"].update(bytes=1), "bytes, mas agropecuaria.json declara 1"),
    (lambda r: r["arquivos"]["pam/soja.parquet"].update(sha256="0" * 64), "SHA-256 de pam/soja.parquet não confere"),
    (lambda r: r["arquivos"]["pam/soja.parquet"].update(linhas=1), "pam/soja.parquet: tem 104 linhas, e agropecuaria.json declara 1"),
])
def test_resumo_que_nao_confere_para(tmp_path, mudar, mensagem):
    with pytest.raises(site_agropecuaria.ErroAgropecuaria, match=mensagem):
        site_agropecuaria.carregar(agro_sintetica(tmp_path / "agro", mudar=mudar))


def trocar(coluna, funcao, tipo=None, arquivo="pam/soja.parquet"):
    """Refaz uma coluna de um dos Parquets: funcao(linha) dá o valor novo."""
    def mexer(tabelas):
        t = tabelas[arquivo]
        i = t.schema.names.index(coluna)
        tabelas[arquivo] = t.set_column(i, coluna, pa.array([funcao(l) for l in t.to_pylist()], tipo or t.schema.field(coluna).type))
    return mexer


EM_SOJA = lambda l: (l["codigo"], l["ano"]) == (HERVAL, 2020)


@pytest.mark.parametrize("mexer, mensagem", [
    # Ausência que perdeu o sinal: a página não teria como dizer por que não há número.
    (trocar("sinal", lambda l: None), "célula vazia sem sinal, ou sinal numa linha sem célula vazia"),
    (trocar("sinal", lambda l: "X" if EM_SOJA(l) else l["sinal"]), "célula vazia sem sinal, ou sinal numa linha sem célula vazia"),
    (trocar("quantidade_t", lambda l: None if EM_SOJA(l) else l["quantidade_t"]), "célula vazia sem sinal"),
    (trocar("sinal", lambda l: "?" if l["sinal"] == "-" else l["sinal"]), "sinal desconhecido \\(\\?\\)"),
    (trocar("quantidade_t", lambda l: -1 if EM_SOJA(l) else l["quantidade_t"]), "quantidade_t com número negativo"),
    (trocar("quantidade_t", lambda l: l["quantidade_t"], pa.float64()), "a coluna quantidade_t precisa ser inteira"),
    (trocar("codigo", lambda l: int(l["codigo"]), pa.int64()), "a coluna codigo precisa ser texto"),
    (trocar("produto", lambda l: "milho"), "a coluna produto tem outra coisa além de soja"),
    (trocar("codigo", lambda l: l["codigo"][:6]), "código de município inválido \\('110001'\\)"),
    (trocar("ano", lambda l: 2012 if l["ano"] == 2013 else l["ano"]), "ano fora da série \\(2012\\)"),
    (trocar("ano", lambda l: 2014 if l["ano"] == 2013 else l["ano"]), "linha repetida de município e ano"),
    (trocar("codigo", lambda l: SAO_CAETANO if l["codigo"] == SANTOS else l["codigo"]), "2013 tem linha de \\['3548807'\\], que agropecuaria.json declara sem dado"),
    # Os outros arquivos da mesma pesquisa têm as chaves do primeiro.
    (trocar("codigo", lambda l: "3548501" if l["codigo"] == SANTOS else l["codigo"], arquivo="pam/uva.parquet"), "pam/uva.parquet: municípios e anos diferentes"),
    (lambda t: t.update({"pam/soja.parquet": t["pam/soja.parquet"].drop_columns(["sinal"])}), "colunas .*, esperadas"),
    (lambda t: t.update({"pam/soja.parquet": t["pam/soja.parquet"].slice(1)}), "2013 tem 7 municípios, e agropecuaria.json declara 8"),
])
def test_parquet_que_nao_confere_para(tmp_path, mexer, mensagem):
    with pytest.raises(site_agropecuaria.ErroAgropecuaria, match=mensagem):
        site_agropecuaria.carregar(agro_sintetica(tmp_path / "agro", mexer=mexer))


@pytest.mark.parametrize("estragar, mensagem", [
    (lambda p: (p / "agropecuaria.json").unlink(), "falta agropecuaria.json; rode antes `python -m pipeline.agropecuaria coletar`"),
    (lambda p: (p / "agropecuaria.json").write_text("{", encoding="utf-8"), "JSON inválido"),
    (lambda p: (p / "agropecuaria.json").write_bytes(b"\xff\xfe"), "JSON inválido"),
    (lambda p: (p / "agropecuaria.json").write_text("[]", encoding="utf-8"), "estrutura inválida"),
    (lambda p: (p / "ppm/bovinos.parquet").unlink(), "falta o arquivo declarado ppm/bovinos.parquet"),
    (lambda p: (p / "ppm/bovinos.parquet").write_bytes((p / "ppm/bovinos.parquet").read_bytes() + b"x"), "bytes, mas agropecuaria.json declara"),
    (lambda p: (p / "ppm/bovinos.parquet").write_bytes((p / "ppm/bovinos.parquet").read_bytes()[:-1] + b"x"), "SHA-256 de ppm/bovinos.parquet não confere"),
    (lambda p: (p / "pam/abacaxi.parquet").write_bytes(b"x"), "arquivos fora de agropecuaria.json: pam/abacaxi.parquet"),
])
def test_pasta_incompleta_adulterada_ou_com_sobra_para_antes_de_mexer_na_saida(tmp_path, estragar, mensagem):
    pasta, saida = agro_sintetica(tmp_path / "agro"), tmp_path / "site"
    estragar(pasta)
    saida.mkdir()
    (saida / "index.html").write_text("site anterior", encoding="utf-8")
    with pytest.raises(site_agropecuaria.ErroAgropecuaria, match=mensagem):
        site.construir(coleta(), catalogo.carregar(), saida, agropecuaria_local=pasta)
    assert [p.name for p in saida.iterdir()] == ["index.html"]


def test_parquet_ilegivel_com_o_sha_certo_para(tmp_path):
    import hashlib
    pasta = agro_sintetica(tmp_path / "agro", mudar=lambda r: r["arquivos"]["pam/soja.parquet"].update(bytes=13, sha256=hashlib.sha256(b"nao e parquet").hexdigest()))
    (pasta / "pam/soja.parquet").write_bytes(b"nao e parquet")
    with pytest.raises(site_agropecuaria.ErroAgropecuaria, match="não foi possível ler"):
        site_agropecuaria.carregar(pasta)


def test_o_que_a_coleta_grava_e_o_que_a_pagina_le(tmp_path, monkeypatch):
    """A saída de coletar(), com a origem falsa dos testes dela, e não o gerador daqui: se o formato de um lado mudar, isto quebra."""
    origem_falsa.coletar(tmp_path)
    regras = tmp_path / "agropecuaria.yaml"
    regras.write_text(yaml.safe_dump(origem_falsa.REGRAS, allow_unicode=True, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr(site_agropecuaria, "CATALOGO", regras)
    dados = site_agropecuaria.carregar(tmp_path / "agro")
    lavouras = bloco(secao(origem_falsa.SANTOS, dados), "Lavouras em 2025")
    # Açaí e soja têm valor; no trigo, a lavoura inteira se perdeu.
    assert linhas(aberto(lavouras))[1:] == [["Soja", "47", "31", "10", "10"], ["Açaí cultivado", "30", "12", "3", "3"], ["Trigo", "zero", "zero", "zero", "40"]]
    sinop = secao(origem_falsa.SINOP, dados)
    assert linhas(aberto(bloco(sinop, "Lavouras em 2025")))[1] == ["Soja", "0", "5", "2", "2"] and "“0” é um valor pequeno" in sinop
    noronha = secao(origem_falsa.NORONHA, dados)
    assert "<table" not in noronha and "não traz Município" in noronha and "O IBGE não tem dado dos rebanhos de Município" in noronha
    # Município que só entra na tabela em 2025: nos anos anteriores, não há dado.
    novo = bloco(secao(origem_falsa.NOVO, dados), "Rebanhos em 2025")
    assert {l[1] for l in linhas(novo)[1:]} == {"300"} and "O IBGE não tem dado dos rebanhos de Município em 2024." in novo


# --- Build ----------------------------------------------------------------------------------------------------


def test_linha_de_comando_reprodutivel_e_sem_mudar_o_sitemap(tmp_path, pasta):
    origem = tmp_path / "coleta"
    origem.mkdir()
    (origem / "ibge.json").write_text(json.dumps(coleta(), ensure_ascii=False), encoding="utf-8")
    construir = lambda nome, *mais: cli.main(["construir", "--coleta", str(origem), "--saida", str(tmp_path / nome), *mais])
    assert construir("sem") == construir("a", "--agropecuaria-local", str(pasta)) == construir("b", "--agropecuaria-local", str(pasta)) == 0
    sem, a, b = (arquivos(tmp_path / n) for n in ("sem", "a", "b"))
    assert a == b and a["sitemap.xml"] == sem["sitemap.xml"] and a.keys() == sem.keys()
    assert "Lavouras em 2025".encode() in a[f"municipio/{SANTOS}/index.html"]


def test_pior_caso_cabe_na_pagina_com_educacao_e_pib(tmp_path):
    """Todas as lavouras e todos os rebanhos, com o maior número que a coluna aceita em toda célula."""
    valores = valores_padrao()
    for (sigla, _), celulas in valores.items():
        for ano in ANOS:
            celulas[SANTOS, ano] = (agro.MAIOR_INTEIRO,) * len(REGRAS["tabelas"][sigla]["variaveis"])
    pasta = agro_sintetica(tmp_path / "agro", valores)
    html = secao(SANTOS, site_agropecuaria.carregar(pasta))
    assert html.count("<tr") == 1 + 16 + 5 * 14 + 1 + 10 + 14
    assert len(html.encode("utf-8")) < 20_000
    edu = educacao_sintetica(tmp_path / "edu", anos=tuple(range(2019, 2026)))
    versao = site.construir(coleta(), catalogo.carregar(), tmp_path / "site", pib_local=pib_sintetico(tmp_path / "pib"), educacao_local=edu, agropecuaria_local=pasta)
    assert versao["tamanho"]["maior_pagina"] == f"municipio/{SANTOS}/index.html" and versao["tamanho"]["maior_pagina_bytes"] < 70_000
    html = ler(tmp_path / "site", f"municipio/{SANTOS}/index.html")
    Pagina(html)
    ordem = [html.index(t) for t in ('<h2 id="educacao">', '<h2 id="pib">', '<h2 id="agropecuaria">', '<details class="fonte">', 'id="f-ideb"', 'id="f-pib"',
                                     'id="f-agropecuaria"', 'id="f-municipio"')]
    assert ordem == sorted(ordem)


def test_pagina_acima_do_limite_para_o_build(tmp_path, pasta):
    cat = copy.deepcopy(catalogo.carregar())
    maior = lambda nome, **opcoes: site.construir(coleta(), cat, tmp_path / nome, **opcoes)["tamanho"]["maior_pagina_bytes"]
    cat["limites"]["pagina_html_kb"] = maior("sem") / 1000
    maior("sem-de-novo")                                   # no limite exato, passa
    with pytest.raises(site.ErroDeLimite, match=f"municipio/{SANTOS}/index.html"):
        maior("com", agropecuaria_local=pasta)
