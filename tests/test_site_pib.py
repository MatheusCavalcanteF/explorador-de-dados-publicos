"""Página do município com o PIB, no build local (--pib-local) e publicado (--pib), sobre um pib.parquet sintético.

Sem rede e sem dependências de requirements-sih.txt (apenas biblioteca padrão, pyarrow, yaml e pytest).
"""
import ast
import copy
import hashlib
import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from conftest import catalogo_com_chave
from test_site import coleta, ler
from test_site_educacao import educacao_sintetica

from pipeline import __main__ as cli
from pipeline import catalogo, educacao_no_ar, pib, site, site_pib

# Cada teste liga só a base de que precisa: todas partem desligadas, qualquer que seja a chave no repositório.
pytestmark = pytest.mark.usefixtures("desligadas")

RAIZ = Path(__file__).resolve().parent.parent
REGRAS = yaml.safe_load((RAIZ / "catalogo" / "pib.yaml").read_text(encoding="utf-8"))
ANOS = range(2010, 2024)
METRICAS = list(REGRAS["metricas"])
DETALHE = REGRAS["sem_dado"]["metricas"]
PIB, PER_CAPITA = "pib_mil_reais", "pib_per_capita_reais"
AGRO, INDUSTRIA, SERVICOS, ADMINISTRACAO, VAB, IMPOSTOS = DETALHE
SANTOS, HERVAL, BOA, GUAMARE, MOJUI = "3548500", "4206504", "5101837", "2404507", "1504752"
NBSP = "\u00a0"
MENOS = "\u2212"


def linha(codigo, ano, escala=1.0):
    """Um município num ano, em R$ mil e R$. Em 2022 e 2023, só PIB e per capita."""
    fator = escala * (1 + (ano - 2010) / 10)
    partes = {AGRO: 5249.337, INDUSTRIA: 2150156.499, SERVICOS: 15770943.5, ADMINISTRACAO: 2400186.501}
    valores = {m: round(v * fator, 3) for m, v in partes.items()}
    valores[VAB] = round(sum(valores.values()), 3)
    valores[IMPOSTOS] = round(3763637.383 * fator, 3)
    valores[PIB] = round(valores[VAB] + valores[IMPOSTOS], 3)
    valores[PER_CAPITA] = round(valores[PIB] / 430, 2)
    if ano in REGRAS["sem_dado"]["anos"]:
        valores |= dict.fromkeys(DETALHE)
    return {"codigo": codigo, "ano": ano, **valores}


def linhas_padrao():
    """Santos e Herval em toda a série, Guamaré negativo em 2012, Mojuí dos Campos a partir de 2013, e ninguém de Boa Esperança."""
    linhas = [linha(c, a, e) for c, e in ((SANTOS, 1.0), (HERVAL, 0.01), (GUAMARE, 0.05)) for a in ANOS]
    linhas += [linha(MOJUI, a, 0.002) for a in ANOS if a >= 2013]
    for l in linhas:
        if (l["codigo"], l["ano"]) == (GUAMARE, 2012):
            l |= {PIB: -19046.434, PER_CAPITA: -1459.83, AGRO: 17190.9, INDUSTRIA: -417323.2, SERVICOS: 196522.6, ADMINISTRACAO: 111531.3, VAB: -92078.4, IMPOSTOS: 73031.966}
        if (l["codigo"], l["ano"]) == (HERVAL, 2021):
            l[AGRO] = 0.0                                  # zero da origem é zero, não ausência
    return linhas


def pib_sintetico(pasta, linhas=None, mudar=lambda resumo: None, colunas=None, tipos=None):
    """A saída de `python -m pipeline.pib coletar`: pib.parquet e o pib.json que o descreve. `mudar` altera o resumo no fim."""
    pasta.mkdir(parents=True, exist_ok=True)
    linhas = linhas_padrao() if linhas is None else linhas
    colunas = colunas or ["codigo", "ano", *METRICAS]
    tipos = {"codigo": pa.string(), "ano": pa.int16()} | (tipos or {})
    pq.write_table(pa.table({c: pa.array([l.get(c) for l in linhas], tipos.get(c, pa.float64())) for c in colunas}), pasta / "pib.parquet",
                   compression="NONE")
    bruto = (pasta / "pib.parquet").read_bytes()
    edicao = REGRAS["coleta"]
    origem = lambda url, sha, quando: {"url": url, "bytes": 20_696_280, "last_modified": quando, "sha256": sha * 64, "coletado_em": "2026-12-25T01:30:00Z"}
    resumo = {
        "coletado_em": "2026-12-25T01:30:00Z", "publicavel": True, "catalogo": "catalogo/pib.yaml", "publicacao": REGRAS["publicacao"],
        "base": {c: REGRAS["base"][c] for c in ("id", "nome", "orgao", "licenca")},
        "fonte": origem(f"{edicao['origem']}{edicao['edicao']}/{edicao['arquivo']}", "a", "Tue, 23 Dec 2025 12:57:00 GMT"),
        "conferencia": origem(edicao["contas_regionais"]["url"], "b", "Mon, 17 Nov 2025 13:00:01 GMT"),
        "metricas": {m: {c: r[c] for c in ("rotulo", "unidade", "coluna")} for m, r in REGRAS["metricas"].items()},
        "supressao": REGRAS["base"]["supressao"], "sem_dado": REGRAS["sem_dado"], "quebras": REGRAS["quebras"], "ressalvas": REGRAS["ressalvas"],
        "anos": {str(a): {"municipios": sum(l["ano"] == a for l in linhas), "municipios_sem_dado": [MOJUI, BOA] if a < 2013 else [BOA],
                          "metricas_sem_dado": DETALHE if a >= 2022 else []} for a in ANOS},
        "arquivos": {"pib.parquet": {"linhas": len(linhas), "bytes": len(bruto), "sha256": hashlib.sha256(bruto).hexdigest()}}}
    resumo = json.loads(json.dumps(resumo))
    mudar(resumo)
    (pasta / "pib.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return pasta


@pytest.fixture(autouse=True)
def fora_do_ci(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)


@pytest.fixture(scope="module")
def pasta(tmp_path_factory):
    return pib_sintetico(tmp_path_factory.mktemp("pib") / "pib")


@pytest.fixture(scope="module")
def dados(pasta):
    return site_pib.carregar(pasta)


@pytest.fixture(scope="module")
def com_pib(pasta, tmp_path_factory):
    saida = tmp_path_factory.mktemp("com_pib") / "site"
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv("GITHUB_ACTIONS", raising=False)
        mp.delenv("CI", raising=False)
        versao = site.construir(coleta(), catalogo.carregar(), saida, execucao="local", pib_local=pasta)
    return saida, versao


class Pagina(HTMLParser):
    """Confere que toda marca aberta fecha na ordem, que os ids não se repetem, e guarda o texto de cada linha de tabela.

    O fechamento de célula e de linha pode faltar só onde o padrão do HTML deixa: antes de outra célula, de outra linha, ou do fim da linha
    ou do grupo de linhas (site.sem_fechos). Em qualquer outro lugar, continua sendo erro."""
    VAZIAS = {"meta", "link", "br", "input", "path"}
    CELULA, GRUPO = ("td", "th"), ("thead", "tbody", "tfoot")

    def __init__(self, html):
        super().__init__()
        self.pilha, self.ids, self.linhas = [], [], []
        self.feed(html)
        self.close()
        assert self.pilha == [] and len(self.ids) == len(set(self.ids))

    def handle_starttag(self, marca, atributos):
        self.ids += [v for k, v in atributos if k == "id"]
        if marca in (*self.CELULA, "tr") and self.pilha[-1:] and self.pilha[-1] in self.CELULA:
            self.pilha.pop()
        if marca == "tr" and self.pilha[-1:] == ["tr"]:
            self.pilha.pop()
        if marca not in self.VAZIAS:
            self.pilha.append(marca)
        if marca == "tr":
            self.linhas.append([])
        elif marca in ("td", "th"):
            self.linhas[-1].append("")

    def handle_startendtag(self, marca, atributos):
        pass

    def handle_endtag(self, marca):
        if marca in ("tr", *self.GRUPO) and self.pilha[-1] in self.CELULA:
            self.pilha.pop()
        if marca in self.GRUPO and self.pilha[-1] == "tr":
            self.pilha.pop()
        assert self.pilha.pop() == marca, (marca, self.getpos())

    def handle_data(self, texto):
        if self.pilha and self.pilha[-1] in ("td", "th"):
            self.linhas[-1][-1] += texto


def secao_de(html):
    inicio = html.index('<section class="pib"')
    return html[inicio:html.index("</section>", inicio) + len("</section>")]


def serie_de(html):
    """{ano: {cabeçalho: célula}} da série recolhida."""
    cabecalho, *linhas = Pagina(html[html.index("<details"):html.index("</details>") + len("</details>")]).linhas
    return {l[0]: dict(zip(cabecalho, l)) for l in linhas}


def municipio(codigo, nome="Município"):
    return {"codigo": codigo, "nome": nome}


# --- Isolamento -----------------------------------------------------------------------------------------------


def test_site_pib_so_usa_a_biblioteca_padrao_pyarrow_e_yaml():
    import sys
    importados = set()
    for no in ast.walk(ast.parse((RAIZ / "pipeline" / "site_pib.py").read_text(encoding="utf-8"))):
        if isinstance(no, ast.Import):
            importados |= {a.name.split(".")[0] for a in no.names}
        elif isinstance(no, ast.ImportFrom):
            assert not no.level, "nenhum módulo do pipeline"
            importados.add(no.module.split(".")[0])
    assert importados - set(sys.stdlib_module_names) == {"pyarrow", "yaml"}


def test_sem_a_opcao_nao_ha_vestigio_do_pib(tmp_path):
    saida = tmp_path / "site"
    site.construir(coleta(), catalogo.carregar(), saida, execucao="1")
    for pagina in saida.glob("municipio/*/index.html"):
        html = pagina.read_text(encoding="utf-8")
        for termo in ("PIB", "Produto Interno Bruto", 'class="pib"', "f-pib", "per capita"):
            assert termo not in html, (pagina.parent.name, termo)
    assert "pib" not in json.loads(ler(saida, "versao.json"))
    assert not [p for p in saida.rglob("*") if "pib" in p.name.lower()]


def test_a_opcao_so_muda_as_paginas_de_municipio_e_a_versao(com_pib, tmp_path):
    saida, versao = com_pib
    sem = tmp_path / "sem"
    site.construir(coleta(), catalogo.carregar(), sem, execucao="local")
    arquivos = lambda p: {f.relative_to(p).as_posix(): f.read_bytes() for f in p.rglob("*") if f.is_file()}
    a, b = arquivos(sem), arquivos(saida)
    assert a.keys() == b.keys()                            # o Parquet do PIB não vai para o site
    assert {n for n in a if a[n] != b[n]} == {"versao.json", *(f"municipio/{c}/index.html" for c in (SANTOS, HERVAL, BOA))}
    assert versao["pib"] == json.loads(b["versao.json"])["pib"] == "build local, fora do catálogo publicado"


@pytest.mark.parametrize("variavel", ["GITHUB_ACTIONS", "CI"])
def test_opcao_local_para_no_ci_sem_criar_saida_nem_tocar_catalogo(tmp_path, monkeypatch, variavel, pasta):
    catalogos = [RAIZ / "catalogo" / n for n in ("catalogo.yaml", "pib.yaml")]
    antes = [c.read_bytes() for c in catalogos]
    monkeypatch.setenv(variavel, "true")
    with pytest.raises(site.ErroBuildLocal, match="--pib-local é só para build local: no CI, o PIB segue publicacao.site de catalogo/pib.yaml"):
        site.construir(coleta(), catalogo.carregar(), tmp_path / "site", pib_local=pasta)
    assert not (tmp_path / "site").exists() and [c.read_bytes() for c in catalogos] == antes


def test_nenhum_workflow_usa_a_opcao():
    for workflow in (RAIZ / ".github" / "workflows").glob("*.yml"):
        assert "--pib-local" not in workflow.read_text(encoding="utf-8"), workflow.name


# --- Números e unidades ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("valor, metrica, texto", [
    (30961718.45, PIB, "30.961.718"), (1066825104.983, PIB, "1.066.825.105"), (0.0, AGRO, "0"), (None, AGRO, "—"), (None, PIB, "—"),
    # Meio vai para longe de zero, como na tabela da SIDRA; o arredondamento do Python iria para o par.
    (1234.5, PIB, "1.235"), (1235.5, PIB, "1.236"), (-1234.5, PIB, f"{MENOS}1.235"),
    (-19046.434, PIB, f"{MENOS}19.046"), (-1459.83, PER_CAPITA, f"{MENOS}1.459,83"),
    (73963.51, PER_CAPITA, "73.963,51"), (301.6, PER_CAPITA, "301,60"), (920828.36, PER_CAPITA, "920.828,36"),
    # Valor pequeno não vira zero nem menos zero.
    (0.3, IMPOSTOS, "0,300"), (-0.3, IMPOSTOS, f"{MENOS}0,300"),
])
def test_numero_no_formato_brasileiro_e_com_sinal(valor, metrica, texto):
    assert site_pib.numero(valor, metrica) == texto


@pytest.mark.parametrize("mil_reais, texto", [
    (1066825104.983, "R$ 1,07 trilhão"), (2000000000.0, "R$ 2,00 trilhões"), (30961718.45, "R$ 30,96 bilhões"), (1200000.0, "R$ 1,20 bilhão"),
    (1996000.0, "R$ 2,00 bilhões"), (457251.0, "R$ 457,25 milhões"), (1000.0, "R$ 1,00 milhão"), (999.0, "R$ 999,00 mil"),
    (-19046.434, f"{MENOS}R$ 19,05 milhões"),
])
def test_por_extenso_na_escala_certa_no_singular_e_no_plural(mil_reais, texto):
    assert site_pib.por_extenso(mil_reais) == texto.replace(" ", NBSP)


def test_unidade_e_a_do_catalogo():
    assert {m: site_pib.unidade(m).replace(NBSP, " ") for m in METRICAS} == {m: r["unidade"] for m, r in REGRAS["metricas"].items()}


def test_toda_coluna_da_serie_diz_a_unidade_e_ela_nao_quebra_no_meio(dados):
    html = site_pib.secao(municipio(SANTOS), dados)
    cabecalho = list(serie_de(html)["2023"])
    assert cabecalho == ["Ano", f"PIB (R${NBSP}mil)", "PIB per capita (R$)", f"Agropecuária (R${NBSP}mil)", f"Indústria (R${NBSP}mil)",
                         f"Serviços (R${NBSP}mil)", f"Adm. pública (R${NBSP}mil)", f"Valor adicionado total (R${NBSP}mil)", f"Impostos líquidos (R${NBSP}mil)"]
    # Fora do texto corrido, "R$ mil" nunca tem espaço comum: quebrado em duas linhas, sobraria "R$" ao lado do PIB.
    assert "R$ mil" not in "".join(re.findall(r"<t[hd][^>]*>[^<]*", html))
    assert "em milhares de reais (R$ mil), e o PIB per capita, em reais (R$)" in html


# --- Seção ----------------------------------------------------------------------------------------------------


def test_secao_completa_com_o_ultimo_ano_a_composicao_e_a_serie(com_pib, dados):
    html = ler(com_pib[0], f"municipio/{SANTOS}/index.html")
    Pagina(html)
    secao = secao_de(html)
    assert secao == site_pib.secao(municipio(SANTOS, "Santos"), dados)
    assert secao.startswith('<section class="pib" aria-labelledby="pib">\n<h2 id="pib">PIB municipal</h2>')
    assert "<svg" not in secao and "<script" not in secao and "style=" not in secao
    aberto = secao[:secao.index("<details")]
    linhas = Pagina(aberto + "</section>").linhas
    de_2023, de_2021 = linha(SANTOS, 2023), linha(SANTOS, 2021)
    assert "<h3>PIB em 2023</h3>" in aberto and "<h3>Composição do PIB em 2021</h3>" in aberto
    assert linhas == [
        ["Medida", "Unidade", "2023"],
        ["PIB a preços correntes", f"R${NBSP}mil", site_pib.numero(de_2023[PIB], PIB)],
        ["PIB per capita", "R$", site_pib.numero(de_2023[PER_CAPITA], PER_CAPITA)],
        ["Componente", f"2021 (R${NBSP}mil)"],
        *[[rotulo, site_pib.numero(de_2021[m], m)] for rotulo, m in (
            ("Agropecuária", AGRO), ("Indústria", INDUSTRIA), ("Serviços, exceto administração pública", SERVICOS), ("Administração pública", ADMINISTRACAO),
            ("Valor adicionado bruto total", VAB), ("Impostos, líquidos de subsídios", IMPOSTOS), ("PIB (valor adicionado mais impostos)", PIB))]]
    assert "2021 é o último ano com a composição. Para 2022 e 2023, o IBGE divulgou só o PIB e o PIB per capita, conforme a nota técnica 02/2024" in aberto
    assert "a preços correntes, sem correção pela inflação" in aberto
    assert "Não compare o PIB per capita de antes e de depois de 2013, 2018 e 2022: nesses anos, muda a população usada na conta." in secao
    assert "negativos" not in secao and "a partir de" not in secao


def test_serie_recolhida_do_mais_recente_ao_mais_antigo_com_traco_onde_falta(dados):
    html = site_pib.secao(municipio(HERVAL), dados)
    assert '<details class="detalhe"><summary>Série completa do PIB (2010–2023)</summary>' in html and "<details open" not in html
    serie = serie_de(html)
    assert list(serie) == [str(a) for a in reversed(ANOS)]
    for ano, celulas in serie.items():
        ano_, pib, per_capita, *detalhe = celulas.values()
        esperada = linha(HERVAL, int(ano), 0.01)
        assert (pib, per_capita) == (site_pib.numero(esperada[PIB], PIB), site_pib.numero(esperada[PER_CAPITA], PER_CAPITA))
        # Ausência é traço, nunca zero nem vazio; e o zero da origem continua zero.
        assert (detalhe == ["—"] * 6) if int(ano) >= 2022 else ("—" not in detalhe and "" not in detalhe)
    assert list(serie["2021"].values())[3] == "0"
    assert "Traço (—) é valor que o IBGE não divulgou, nunca zero." in html


def test_valor_negativo_sai_com_o_sinal(dados):
    html = site_pib.secao(municipio(GUAMARE, "Guamaré"), dados)
    assert list(serie_de(html)["2012"].values()) == ["2012", f"{MENOS}19.046", f"{MENOS}1.459,83", "17.191", f"{MENOS}417.323", "196.523", "111.531",
                                                    f"{MENOS}92.078", "73.032"]
    assert "Os valores negativos são os que o IBGE publicou, e não erro de leitura." in html
    # Também no destaque, se o último ano for negativo.
    negativo = copy.deepcopy(dados)
    negativo.municipios[GUAMARE][2023] |= {PIB: -19046.434, PER_CAPITA: -1459.83}
    assert f"é de cerca de {MENOS}R${NBSP}19,05{NBSP}milhões" in site_pib.secao(municipio(GUAMARE), negativo)


def test_municipio_que_entra_na_serie_depois(dados):
    html = site_pib.secao(municipio(MOJUI, "Mojuí dos Campos"), dados)
    assert "O PIB de Mojuí dos Campos aparece na série do IBGE a partir de 2013. Não há valor de 2010 a 2012, e a ausência não é zero." in html
    assert list(serie_de(html)) == [str(a) for a in range(2023, 2012, -1)] and "Série completa do PIB (2013–2023)" in html
    # 2013 é o primeiro ano dele: não há "antes" para comparar.
    assert "de antes e de depois de 2018 e 2022: nesses anos" in html


def test_ano_que_falta_no_meio_ou_no_fim_e_dito(dados):
    com_falha = copy.deepcopy(dados)
    for ano in (2014, 2021, 2023):
        del com_falha.municipios[SANTOS][ano]
    html = site_pib.secao(municipio(SANTOS, "Santos"), com_falha)
    assert "A série do IBGE não traz o PIB de Santos em 2014, 2021 e 2023. A ausência não é zero." in html
    assert "<h3>" not in html and list(serie_de(html))[0] == "2022"


def test_municipio_sem_pib_tem_so_o_texto(com_pib):
    html = ler(com_pib[0], f"municipio/{BOA}/index.html")
    Pagina(html)
    secao = secao_de(html)
    assert "O IBGE não traz o PIB de Boa Esperança do Norte na série de 2010 a 2023. A ausência não é zero." in secao
    for vazio in ("<table", "<details", "<h3", "—", "R$"):
        assert vazio not in secao, vazio
    assert '<section class="fonte__bloco" aria-labelledby="f-pib">' in html


def test_nome_do_municipio_e_textos_do_catalogo_sao_escapados(com_pib, dados):
    html = ler(com_pib[0], f"municipio/{HERVAL}/index.html")
    assert "Produto Interno Bruto de Herval d&#x27;Oeste &amp; &lt;Teste&gt;, a preços correntes" in html
    ataque = '<script>alert("x")</script>'
    escapado = "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;"
    ruim = copy.deepcopy(dados)
    ruim.regras["ressalvas"].append(ataque)
    ruim.regras["quebras"][0]["ressalva"] = ruim.regras["sem_dado"]["motivo"] = ruim.regras["base"]["supressao"]["motivo"] = ruim.regras["base"]["orgao"] = ataque
    ruim.fonte["sha256"], ruim.fonte["url"] = ataque, f'https://exemplo.org/"onclick="x/{ataque}'
    for codigo in (SANTOS, MOJUI, BOA):
        texto = site_pib.secao(municipio(codigo, ataque), ruim) + site_pib.fonte(ruim)
        assert "<script" not in texto and '"onclick' not in texto and texto.count(escapado) >= 7, codigo


# --- Fonte e método -------------------------------------------------------------------------------------------


def test_fonte_diz_orgao_periodo_unidade_coleta_supressao_arquivos_quebras_e_ressalvas(com_pib, dados):
    html = ler(com_pib[0], f"municipio/{SANTOS}/index.html")
    bloco = site_pib.fonte(dados)
    assert bloco in html[html.index('<details class="fonte">'):]
    fichas = dict(re.findall(r"<dt>(.*?)</dt><dd>(.*?)</dd>", bloco, re.S))
    assert list(fichas) == ["Órgão e pesquisa", "Período de referência", "Unidades", "Coleta", "Supressão", "Arquivos de origem", "Quebras metodológicas", "Ressalvas"]
    assert fichas["Órgão e pesquisa"].startswith("Produto Interno Bruto dos Municípios. IBGE, em parceria") and fichas["Período de referência"] == "2010–2023"
    assert "em R$ mil" in fichas["Unidades"] and "PIB per capita em R$, com centavos" in fichas["Unidades"] and site_pib.SIDRA in fichas["Unidades"]
    assert fichas["Supressão"] == f"Não se aplica. {REGRAS['base']['supressao']['motivo']}"
    for url, sha in ((dados.fonte["url"], "a" * 64), (dados.conferencia["url"], "b" * 64)):
        assert f'<a href="{url}">{url.rsplit("/", 1)[1]}</a>, 20,7 MB. SHA-256 <code class="hash">{sha}</code>' in fichas["Arquivos de origem"]
    assert re.findall(r"<li>(\d{4}), per capita: ", fichas["Quebras metodológicas"]) == ["2013", "2018", "2022"]
    assert [r for r in REGRAS["ressalvas"] if r not in fichas["Ressalvas"]] == [] and "sem correção pela inflação" in fichas["Ressalvas"]


def test_data_da_coleta_e_a_do_pib_no_horario_de_brasilia(dados):
    # 01:30 UTC de 25/12 ainda é 24/12 em Brasília. A coleta do IBGE das outras seções, de novembro, não entra.
    assert coleta()["coletado_em"].startswith("2026-11-07")
    for bloco in (site_pib.fonte(dados), site_pib.fonte(dados, coleta())):
        assert "<dt>Coleta</dt><dd>Planilhas do IBGE modificadas na origem até 23/12/2025, coletadas em 24/12/2026.</dd>" in bloco
    assert site_pib.ultima_alteracao(dados) == "2025-12-23T12:57:00Z"
    trocada = copy.deepcopy(dados)
    trocada.conferencia["last_modified"] = "Thu, 01 Jan 2026 02:00:00 GMT"
    assert site_pib.ultima_alteracao(trocada) == "2026-01-01T02:00:00Z" and "até 31/12/2025" in site_pib.fonte(trocada)


# --- Validação ------------------------------------------------------------------------------------------------


def test_codigo_do_municipio_e_texto_e_guarda_o_zero_a_esquerda(tmp_path):
    dados = site_pib.carregar(pib_sintetico(tmp_path / "zero", [linha("0123456", a) for a in ANOS]))
    assert list(dados.municipios) == ["0123456"] and dados.anos == list(ANOS) and dados.ano_detalhe == 2021
    with pytest.raises(site_pib.ErroPib, match="codigo precisa ser texto"):
        site_pib.carregar(pib_sintetico(tmp_path / "numero", [linha(3548500, a) for a in ANOS], tipos={"codigo": pa.int64()}))


@pytest.mark.parametrize("mudar, mensagem", [
    (lambda r: r.update(publicavel=False), "não estão marcados como publicáveis"),
    (lambda r: r.pop("publicavel"), "não estão marcados como publicáveis"),
    (lambda r: r.update(publicavel="true"), "não estão marcados como publicáveis"),
    *[(lambda r, c=c: r.pop(c), f"falta {c}") for c in ("fonte", "conferencia", "quebras", "ressalvas", "sem_dado", "supressao", "metricas", "base")],
    (lambda r: r.pop("anos"), "anos não são os de catalogo/pib.yaml"),
    (lambda r: r["anos"].pop("2010"), "anos não são os de catalogo/pib.yaml \\(2010 a 2023\\)"),
    (lambda r: r["anos"]["2015"].pop("municipios"), "ano 2015 sem a cobertura"),
    (lambda r: r["anos"]["2015"].update(municipios=99), "2015 tem 4 municípios, e pib.json declara 99"),
    (lambda r: r["anos"]["2015"]["municipios_sem_dado"].append(SANTOS), "2015 tem linha de \\['3548500'\\], que pib.json declara sem dado"),
    (lambda r: r["quebras"].pop(), "quebras diverge de catalogo/pib.yaml: rode de novo"),
    (lambda r: r["ressalvas"].append("outra"), "ressalvas diverge de catalogo/pib.yaml"),
    (lambda r: r["supressao"].update(motivo=""), "supressao diverge de catalogo/pib.yaml"),
    (lambda r: r["sem_dado"].update(anos=[2023]), "sem_dado diverge de catalogo/pib.yaml"),
    (lambda r: r["metricas"][PIB].update(unidade="R$"), "metricas diverge de catalogo/pib.yaml"),
    (lambda r: r["fonte"].update(url="https://exemplo.org/x.zip"), "fonte.url diverge"),
    (lambda r: r["fonte"].update(sha256="abc"), "fonte sem bytes ou SHA-256"),
    (lambda r: r["conferencia"].update(bytes="1"), "conferencia sem bytes ou SHA-256"),
    (lambda r: r["fonte"].update(last_modified="ontem"), "fonte sem a data de modificação"),
    (lambda r: r.update(coletado_em="2026-13-45T00:00:00Z"), "sem a data da coleta"),
    (lambda r: r.pop("coletado_em"), "sem a data da coleta"),
    (lambda r: r.pop("arquivos"), "arquivos lista só pib.parquet"),
    (lambda r: r["arquivos"].update({"../fora.parquet": {}}), "arquivos lista só pib.parquet"),
    (lambda r: r["arquivos"]["pib.parquet"].pop("bytes"), "metadados inválidos"),
    (lambda r: r["arquivos"]["pib.parquet"].update(bytes=1), "bytes, mas pib.json declara 1"),
    (lambda r: r["arquivos"]["pib.parquet"].update(sha256="0" * 64), "SHA-256 de pib.parquet não confere"),
    (lambda r: r["arquivos"]["pib.parquet"].update(linhas=1), "linhas, e pib.json declara 1"),
])
def test_resumo_que_nao_confere_para(tmp_path, mudar, mensagem):
    with pytest.raises(site_pib.ErroPib, match=mensagem):
        site_pib.carregar(pib_sintetico(tmp_path / "pib", mudar=mudar))


def com(municipio_, ano_, **valores):
    """As linhas padrão com uma delas alterada."""
    return [l | valores if (l["codigo"], l["ano"]) == (municipio_, ano_) else l for l in linhas_padrao()]


@pytest.mark.parametrize("opcoes, mensagem", [
    *[({"linhas": com(SANTOS, 2021, **{PIB: v})}, f"{PIB} que não é número finito \\({SANTOS} em 2021\\)") for v in (float("nan"), float("inf"), float("-inf"))],
    ({"linhas": com(SANTOS, 2023, **{PER_CAPITA: float("nan")})}, f"{PER_CAPITA} que não é número finito"),
    ({"linhas": com(SANTOS, 2021, **{AGRO: None})}, f"{AGRO} vazia \\({SANTOS} em 2021\\)"),
    ({"linhas": com(SANTOS, 2023, **{PIB: None})}, f"{PIB} vazia"),
    # Ausência que virou zero: a página diria "0" onde o IBGE não divulgou.
    ({"linhas": com(SANTOS, 2022, **{AGRO: 0.0})}, f"{AGRO} com valor em 2022, que catalogo/pib.yaml declara sem dado"),
    ({"linhas": com(SANTOS, 2022, **{VAB: float("nan")})}, f"{VAB} com valor em 2022"),
    ({"linhas": com(SANTOS, 2021, codigo="354850")}, "código de município inválido \\('354850'\\)"),
    ({"linhas": com(SANTOS, 2021, codigo=None)}, "código de município inválido"),
    ({"linhas": [*linhas_padrao(), linha(SANTOS, 2015)]}, f"linha repetida de município e ano \\({SANTOS} em 2015\\)"),
    ({"linhas": [*linhas_padrao(), linha(SANTOS, 2009)]}, "ano fora da série \\(2009\\)"),
    ({"colunas": ["codigo", "ano", *METRICAS[1:]]}, "colunas .*, esperadas"),
    ({"colunas": ["ano", "codigo", *METRICAS]}, "colunas .*, esperadas"),
    ({"linhas": [l | {PIB: str(l[PIB])} for l in linhas_padrao()], "tipos": {PIB: pa.string()}}, f"a coluna {PIB} precisa ser numérica"),
])
def test_parquet_que_nao_confere_para(tmp_path, opcoes, mensagem):
    with pytest.raises(site_pib.ErroPib, match=mensagem):
        site_pib.carregar(pib_sintetico(tmp_path / "pib", **opcoes))


@pytest.mark.parametrize("estragar, mensagem", [
    (lambda p: (p / "pib.json").unlink(), "falta pib.json; rode antes `python -m pipeline.pib coletar`"),
    (lambda p: (p / "pib.json").write_text("{", encoding="utf-8"), "JSON inválido"),
    (lambda p: (p / "pib.json").write_bytes(b"\xff\xfe"), "JSON inválido"),
    (lambda p: (p / "pib.json").write_text("[]", encoding="utf-8"), "estrutura inválida"),
    (lambda p: (p / "pib.parquet").unlink(), "falta o arquivo declarado pib.parquet"),
    (lambda p: (p / "pib.parquet").write_bytes((p / "pib.parquet").read_bytes() + b"x"), "bytes, mas pib.json declara"),
    (lambda p: (p / "pib.parquet").write_bytes((p / "pib.parquet").read_bytes()[:-1] + b"x"), "SHA-256 de pib.parquet não confere"),
    (lambda p: (p / "outro.parquet").write_bytes(b"x"), "arquivos fora de pib.json: outro.parquet"),
    (lambda p: ((p / "sub").mkdir(), (p / "sub" / "x.parquet").write_bytes(b"x")), "arquivos fora de pib.json: sub/x.parquet"),
])
def test_pasta_incompleta_adulterada_ou_com_sobra_para_antes_de_mexer_na_saida(tmp_path, estragar, mensagem):
    pasta, saida = pib_sintetico(tmp_path / "pib"), tmp_path / "site"
    estragar(pasta)
    saida.mkdir()
    (saida / "index.html").write_text("site anterior", encoding="utf-8")
    with pytest.raises(site_pib.ErroPib, match=mensagem):
        site.construir(coleta(), catalogo.carregar(), saida, pib_local=pasta)
    assert [p.name for p in saida.iterdir()] == ["index.html"]


def test_parquet_ilegivel_com_o_sha_certo_para(tmp_path):
    pasta = pib_sintetico(tmp_path / "pib")
    (pasta / "pib.parquet").write_bytes(b"nao e parquet")
    resumo = json.loads((pasta / "pib.json").read_text(encoding="utf-8"))
    resumo["arquivos"]["pib.parquet"] |= {"bytes": 13, "sha256": hashlib.sha256(b"nao e parquet").hexdigest()}
    (pasta / "pib.json").write_text(json.dumps(resumo), encoding="utf-8")
    with pytest.raises(site_pib.ErroPib, match="não foi possível ler"):
        site_pib.carregar(pasta)


# --- Build ----------------------------------------------------------------------------------------------------


def test_linha_de_comando_reprodutivel_dentro_do_limite_e_sem_mudar_o_sitemap(tmp_path, pasta):
    origem = tmp_path / "coleta"
    origem.mkdir()
    (origem / "ibge.json").write_text(json.dumps(coleta(), ensure_ascii=False), encoding="utf-8")
    construir = lambda nome, *mais: cli.main(["construir", "--coleta", str(origem), "--saida", str(tmp_path / nome), *mais])
    assert construir("sem") == construir("a", "--pib-local", str(pasta)) == construir("b", "--pib-local", str(pasta)) == 0
    arquivos = lambda n: {p.relative_to(tmp_path / n).as_posix(): p.read_bytes() for p in (tmp_path / n).rglob("*") if p.is_file()}
    sem, a, b = arquivos("sem"), arquivos("a"), arquivos("b")
    assert a == b and a["sitemap.xml"] == sem["sitemap.xml"]
    assert b"PIB municipal" in a[f"municipio/{SANTOS}/index.html"] and max(len(d) for n, d in a.items() if n.endswith(".html")) <= 100_000


def test_pib_e_educacao_na_mesma_pagina(tmp_path, pasta):
    edu = educacao_sintetica(tmp_path / "edu", anos=tuple(range(2019, 2026)))
    versao = site.construir(coleta(), catalogo.carregar(), tmp_path / "site", pib_local=pasta, educacao_local=edu)
    assert versao["pib"] == versao["educacao"] == "build local, fora do catálogo publicado"
    assert versao["tamanho"]["maior_pagina_bytes"] <= 100_000
    html = ler(tmp_path / "site", f"municipio/{SANTOS}/index.html")
    Pagina(html)
    ordem = [html.index(t) for t in ('<h2 id="educacao"', '<h2 id="pib"', '<details class="fonte">', 'id="f-ideb"', 'id="f-pib"', 'id="f-municipio"')]
    assert ordem == sorted(ordem)


# --- Publicação: `construir --pib` ----------------------------------------------------------------------------


def arquivos(pasta):
    return {p.relative_to(pasta).as_posix(): p.read_bytes() for p in sorted(pasta.rglob("*")) if p.is_file()}


def ligar(tmp_path, monkeypatch, modulo, nome):
    """O catálogo com publicacao.site: true, só para o teste."""
    monkeypatch.setattr(modulo, "CATALOGO", catalogo_com_chave(nome, True, tmp_path))


@pytest.fixture
def ligado(tmp_path, monkeypatch):
    ligar(tmp_path, monkeypatch, pib, "pib.yaml")


@pytest.fixture
def construir(tmp_path):
    """O comando, com a coleta sintética do IBGE. Devolve os arquivos do site."""
    origem = tmp_path / "coleta"
    origem.mkdir()
    (origem / "ibge.json").write_text(json.dumps(coleta(), ensure_ascii=False), encoding="utf-8")

    def rodar(nome, *mais):
        assert cli.main(["construir", "--coleta", str(origem), "--saida", str(tmp_path / nome), *map(str, mais)]) == 0
        return arquivos(tmp_path / nome)
    return rodar


def test_copia_so_os_dois_arquivos_conferidos(tmp_path):
    origem, destino = pib_sintetico(tmp_path / "pib"), tmp_path / "site" / "dados" / "pib"
    (origem / "notas.txt").write_text("não vai", encoding="utf-8")
    dados = site_pib.carregar(origem)
    assert site_pib.copiar(origem, destino, dados) == ["pib.json", "pib.parquet"]
    assert arquivos(destino) == {n: d for n, d in arquivos(origem).items() if n != "notas.txt"}
    # O que foi publicado serve de entrada, e destino que já existe não é misturado nem sobrescrito.
    assert site_pib.carregar(destino).resumo_sha256 == dados.resumo_sha256
    with pytest.raises(site_pib.ErroPib, match="misturaria duas versões"):
        site_pib.copiar(origem, destino, dados)


@pytest.mark.parametrize("nome, estragar", [
    ("pib.parquet", lambda b: b[:-1] + b"x"), ("pib.parquet", lambda b: b + b"x"), ("pib.parquet", lambda b: b""),
    # O pib.json não está na lista de arquivos dele mesmo: qualquer mudança conta, não só a dos SHA-256 que ele traz.
    ("pib.json", lambda b: b.replace(b"2026-12-25T01:30:00Z", b"2026-12-26T01:30:00Z")), ("pib.json", lambda b: b + b"\n"), ("pib.json", lambda b: b"{}"),
])
def test_arquivo_que_muda_depois_de_carregar_nao_e_copiado(tmp_path, nome, estragar):
    origem = pib_sintetico(tmp_path / "pib")
    dados = site_pib.carregar(origem)
    antes = (origem / nome).read_bytes()
    (origem / nome).write_bytes(estragar(antes))
    assert (origem / nome).read_bytes() != antes
    with pytest.raises(site_pib.ErroPib, match=f"{nome}: mudou depois de conferido"):
        site_pib.copiar(origem, tmp_path / "destino", dados)
    assert not (tmp_path / "destino").exists()


@pytest.mark.parametrize("ci", [True, False])
def test_pib_recusado_enquanto_o_catalogo_nao_mandar(ci, tmp_path, monkeypatch, pasta):
    if ci:
        monkeypatch.setenv("CI", "true")
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
    saida = tmp_path / "site"
    saida.mkdir()
    (saida / "index.html").write_text("site anterior", encoding="utf-8")
    with pytest.raises(site.ErroDePublicacao, match=r"catalogo/pib.yaml tem publicacao: \{site: false\}"):
        site.construir(coleta(), catalogo.carregar(), saida, pib=pasta)
    assert list(arquivos(saida)) == ["index.html"]


def test_pib_e_pib_local_nao_andam_juntas(tmp_path, ligado, pasta, capsys):
    with pytest.raises(SystemExit):
        cli.main(["construir", "--coleta", "c", "--saida", str(tmp_path / "s"), "--pib", str(pasta), "--pib-local", str(pasta)])
    assert "not allowed with argument" in capsys.readouterr().err
    with pytest.raises(site.ErroDePublicacao, match="não andam juntas"):
        site.construir(coleta(), catalogo.carregar(), tmp_path / "s", pib=pasta, pib_local=pasta)
    assert not (tmp_path / "s").exists()


def test_pib_publicado_leva_a_secao_e_os_dois_arquivos(ligado, construir, pasta, monkeypatch):
    sem, local = construir("sem"), construir("local", "--pib-local", pasta)
    monkeypatch.setenv("CI", "true")                       # publicar é justamente o que roda no CI
    publicado = construir("publicado", "--pib", pasta)
    novos = {f"dados/pib/{n}": d for n, d in arquivos(pasta).items()}
    # E as duas séries que a consulta lê, tiradas dele pelo build, fora da pasta da base.
    da_consulta = {f"dados/consulta/{n}_por_ano.{tipo}" for n in ("pib", "pib_per_capita") for tipo in ("json", "parquet")}
    assert set(novos) == {"dados/pib/pib.json", "dados/pib/pib.parquet"} and publicado.keys() - sem.keys() == set(novos) | da_consulta
    assert {n: publicado[n] for n in novos} == novos
    # As páginas são as que o build local mostra, e o resto do site é o de sempre. A data do IBGE é mais nova: o sitemap não muda.
    paginas = {n for n in sem if n.startswith("municipio/")}
    assert all(publicado[n] == local[n] != sem[n] for n in paginas)
    assert {n for n in sem if publicado[n] != sem[n]} == paginas | {"versao.json", "consulta/index.html"}
    assert json.loads(publicado["versao.json"])["pib"] == "publicado, com os arquivos em dados/pib"
    # Com a chave ligada e sem --pib, nada do PIB aparece.
    assert construir("sem-de-novo") == sem and "pib" not in json.loads(sem["versao.json"])


def test_pib_mais_recente_que_o_ibge_muda_sitemap_e_data_so_quando_publicado(tmp_path, ligado, construir):
    origem = pib_sintetico(tmp_path / "pib", mudar=lambda r: r["fonte"].update(last_modified="Fri, 15 Jan 2027 12:00:00 GMT"))
    sem, local, publicado = construir("sem"), construir("local", "--pib-local", origem), construir("publicado", "--pib", origem)
    data, pagina = b"2027-01-15T12:00:00Z", f"municipio/{SANTOS}/index.html"
    assert local["sitemap.xml"] == sem["sitemap.xml"] and data not in local["sitemap.xml"] and data not in local[pagina]
    # As páginas de município e a consulta, e só elas: a inicial e as de UF não mostram o PIB.
    assert publicado["sitemap.xml"].count(b"<lastmod>" + data + b"</lastmod>") == len(coleta()["municipios"]) + 1 == 4
    assert b"consulta/</loc><lastmod>" + data in publicado["sitemap.xml"]
    assert b'"dateModified":"' + data + b'"' in publicado[pagina].replace(b" ", b"")


def test_alteracao_do_municipio_e_a_mais_nova_entre_ibge_educacao_e_pib(dados):
    fontes = coleta()["fontes"]
    do_ibge = site.alteracao_municipio(fontes, None)
    assert site.alteracao_municipio(fontes, None, pib=dados) == do_ibge > site_pib.ultima_alteracao(dados)
    novo = copy.deepcopy(dados)
    novo.conferencia["last_modified"] = "Fri, 15 Jan 2027 12:00:00 GMT"
    assert site.alteracao_municipio(fontes, None, pib=novo) == "2027-01-15T12:00:00Z"
    assert site.alteracao_municipio(fontes, {"detectada_em": "2027-02-01T00:00:00Z"}, pib=novo) == "2027-02-01T00:00:00Z"


def test_arquivos_do_pib_passam_pelo_limite_do_site(tmp_path, ligado, pasta):
    cat = copy.deepcopy(catalogo.carregar())
    cat["limites"]["arquivo_mib"] = 0.0001
    with pytest.raises(site.ErroDeLimite, match="dados/pib/pib.parquet"):
        site.construir(coleta(), cat, tmp_path / "site", pib=pasta)


def test_pib_e_educacao_publicados_juntos(tmp_path, monkeypatch, ligado, construir, pasta):
    ligar(tmp_path, monkeypatch, educacao_no_ar, "educacao.yaml")
    edu = educacao_sintetica(tmp_path / "edu", anos=(2024, 2025))
    juntos = construir("juntos", "--pib", pasta, "--educacao", edu)
    assert {n for n in juntos if n.startswith("dados/pib/")} == {"dados/pib/pib.json", "dados/pib/pib.parquet"}
    assert {n for n in juntos if n.startswith("dados/educacao/")} == {f"dados/educacao/{n}" for n in arquivos(edu)}
    versao = json.loads(juntos["versao.json"])
    assert versao["pib"].startswith("publicado") and versao["educacao"].startswith("publicada")


# --- O Publicar -----------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def jobs():
    return yaml.safe_load((RAIZ / ".github" / "workflows" / "publicar.yml").read_text(encoding="utf-8"))["jobs"]


def posicao(passos, trecho):
    (achado,) = [i for i, p in enumerate(passos) if trecho in p.get("run", "")]
    return achado


def test_o_publicar_so_coleta_o_pib_quando_o_catalogo_manda(jobs):
    passos = jobs["construir"]["steps"]
    decide, coleta_pib = posicao(passos, "pipeline.pib publicacao"), posicao(passos, "pipeline.pib coletar")
    assert passos[decide]["id"] == "pib" and passos[decide]["run"] == 'python -m pipeline.pib publicacao >> "$GITHUB_OUTPUT"' and "if" not in passos[decide]
    assert passos[coleta_pib]["if"] == "steps.pib.outputs.publicar == 'true'"
    assert passos[coleta_pib]["run"] == "python -m pipeline.pib coletar --municipios build/coleta/ibge.json --saida build/pib --isolar build/coleta"
    assert not any("continue-on-error" in passos[i] for i in (decide, coleta_pib))
    # A lista de municípios vem antes, e o site, depois.
    assert posicao(passos, "pipeline coletar") < decide < coleta_pib < posicao(passos, "pipeline construir")
    # Fora desses dois passos e do site, nenhum outro, em job nenhum, fala do PIB.
    outros = [p for j in jobs.values() for p in j["steps"] if p not in (passos[decide], passos[coleta_pib]) and p.get("name") != "Site"]
    assert not [p for p in outros if "pib" in json.dumps(p).lower()]


def test_o_site_recebe_o_pib_pela_variavel_e_so_com_a_decisao(jobs):
    passos = jobs["construir"]["steps"]
    passo = passos[posicao(passos, "pipeline construir")]
    assert passo["env"]["PUBLICAR_PIB"] == "${{ steps.pib.outputs.publicar }}"
    assert "${{" not in passo["run"] and "if" not in passo
    linhas = passo["run"].splitlines()
    assert linhas[2:4] == ["pib=()", 'if [ "$PUBLICAR_PIB" = "true" ]; then pib=(--pib build/pib); fi']
    (comando,) = [l for l in linhas if "pipeline construir" in l]
    assert comando.endswith('--mantidos build/mantidos "${educacao[@]}" "${pib[@]}" "${agropecuaria[@]}" "${cnes[@]}" "${sim_sinasc[@]}" "${tse[@]}" "${siconfi[@]}" "${inpe[@]}"') and passo["run"].count("--pib") == 1


def test_nada_do_pib_vira_artefato_nem_release():
    # A medição manual sobe só o pib.json, e tem o próprio teste (test_pib_isolado.py).
    for workflow in (w for w in (RAIZ / ".github" / "workflows").glob("*.yml") if w.name != "pib-medicao.yml"):
        for job in yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"].values():
            for passo in job["steps"]:
                if "upload-artifact" in passo.get("uses", "") or "gh release" in passo.get("run", ""):
                    assert "pib" not in json.dumps(passo).lower(), (workflow.name, passo.get("name"))
