"""Página de consulta: só entra com a chave, a página de município ganha só o link, o catálogo embutido não leva
o SIH, e o caminho do endereço até a consulta de modelo roda no Node, sem rede (tests/consulta.test.cjs). O PIB, quando está
no site, entra com duas séries próprias, tiradas do pib.parquet pelo build (tests/consulta-pib.test.cjs)."""
import copy
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from conftest import catalogo_com_chave

from pipeline import agropecuaria, buscadores, catalogo, pib, projeto, rede, referencias_pib, site, site_consulta, site_pib
from pipeline.contrato import sha256_valores
from test_populacao_por_ano import coleta_com_serie
from test_site import coleta as coleta_do_site, jsonld
from test_site_agropecuaria import AGUAS, BOA, HERVAL, agro_sintetica, valores_padrao
from test_site_pib import ANOS as ANOS_DO_PIB, SANTOS, linha, linhas_padrao, pib_sintetico

RAIZ = Path(__file__).resolve().parent.parent
TESTE = Path(__file__).with_name("consulta.test.cjs")
TESTE_DA_TELA = Path(__file__).with_name("consulta-tela.test.cjs")
TESTE_DO_PIB = Path(__file__).with_name("consulta-pib.test.cjs")
SORRISO = {"codigo": "5107925", "nome": "Sorriso", "uf": "MT", "uf_nome": "Mato Grosso",
           "populacao_estimada": 110635, "populacao_censo": 110635}
# No PIB sintético, Guamaré é negativo em 2012, Mojuí dos Campos começa em 2013, e Sorriso e Boa Esperança do Norte não têm nada.
GUAMARE = {"codigo": "2404507", "nome": "Guamaré", "uf": "RN", "uf_nome": "Rio Grande do Norte",
           "populacao_estimada": 16000, "populacao_censo": 15300}
MOJUI = {"codigo": "1504752", "nome": "Mojuí dos Campos", "uf": "PA", "uf_nome": "Pará",
         "populacao_estimada": 25000, "populacao_censo": 23500}
LINK = re.compile(r'<p class="serie-link">.*?</p>')
SERIES_DO_PIB = {"pib": "dados/consulta/pib_por_ano", "pib_per_capita": "dados/consulta/pib_per_capita_por_ano"}


def coleta_da_consulta(*mais):
    """A coleta com a série dos testes do site, mais Sorriso, que tem nota do IBGE em 2024, e os municípios de `mais`."""
    coleta, cat = coleta_com_serie()
    coleta = copy.deepcopy(coleta)
    novos = (SORRISO, *mais)
    coleta["municipios"] += [dict(m) for m in novos]
    serie = coleta["populacao_por_ano"]
    for ano, valores in serie["valores"].items():
        valores |= {m["codigo"]: m["populacao_estimada"] - (2026 - int(ano)) * 100 for m in novos}
        serie["anos"][ano].update(municipios=len(valores), soma=sum(valores.values()), sha256_valores=sha256_valores(valores))
    return coleta, cat


@pytest.fixture(scope="module")
def sites(tmp_path_factory):
    pasta = tmp_path_factory.mktemp("consulta")
    coleta, cat = coleta_da_consulta()
    site.construir(coleta, cat, pasta / "com", execucao="1", construtor=True)
    site.construir(coleta, cat, pasta / "sem", execucao="1", construtor=False)
    return pasta / "com", pasta / "sem", coleta, cat


@pytest.fixture(scope="module")
def com_pib(tmp_path_factory):
    """O site com o PIB publicado, qualquer que seja a chave no repositório: a pasta, a coleta e o PIB que entrou."""
    pasta = tmp_path_factory.mktemp("com-pib")
    coleta, cat = coleta_da_consulta(GUAMARE, MOJUI)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(pib, "CATALOGO", catalogo_com_chave("pib.yaml", True, pasta))
        site.construir(coleta, cat, pasta / "site", execucao="1", construtor=True, pib=pib_sintetico(pasta / "pib"))
    return pasta / "site", coleta, site_pib.carregar(pasta / "pib")


@pytest.fixture(scope="module")
def com_referencias(tmp_path_factory):
    """Edição fictícia inteira, com três UFs e quatro municípios no PIB. Boa Esperança ainda não existia."""
    pasta = tmp_path_factory.mktemp("com-referencias")
    coleta, cat = coleta_da_consulta(SORRISO | {"codigo": AGUAS, "nome": "Águas de São Pedro", "uf": "SP", "uf_nome": "São Paulo"})
    valores = [(SANTOS, 1000, 10000), (AGUAS, 9000, 40000), (HERVAL, 1000, 10000), (SORRISO["codigo"], 9000, 20000)]
    linhas = [linha(c, a) | {site_pib.PIB: n * v / 1000, site_pib.PER_CAPITA: v} for c, n, v in valores for a in ANOS_DO_PIB]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(pib, "CATALOGO", catalogo_com_chave("pib.yaml", True, pasta))
        mp.setattr(referencias_pib, "UFS", {"35": "SP", "42": "SC", "51": "MT"})
        mp.setattr(referencias_pib, "MUNICIPIOS", dict.fromkeys(ANOS_DO_PIB, len(valores)))
        site.construir(coleta, cat, pasta / "site", execucao="1", construtor=True, pib=pib_sintetico(pasta / "pib", linhas))
    return pasta / "site"


@pytest.fixture(scope="module")
def com_ppm(tmp_path_factory):
    """População, PIB e PPM juntos. Um município com todos os sinais, outro fora da PPM e outro só com número no último ano."""
    pasta = tmp_path_factory.mktemp("com-ppm")
    coleta, cat = coleta_da_consulta(SORRISO | {"codigo": AGUAS, "nome": "Águas de São Pedro", "uf": "SP", "uf_nome": "São Paulo"})
    valores = valores_padrao()
    for ano, valor in enumerate([0, "-", "..", "...", "X", 100, 120, "X", 150, 180, 0, 200, 220], 2013):
        valores["ppm", "bovinos"][HERVAL, ano] = (valor,)
    for ano, valor in enumerate([0, "-", "..", "...", "X", 50, 60, "...", 70, 80, 0, 90, 100], 2013):
        valores["ppm", "ovinos"][HERVAL, ano] = (valor,)
        valores["ppm", "ovinos"][SANTOS, ano] = (17 * (ano - 2012),)
    valores["ppm", "ovinos"][BOA, 2025] = (38,)
    with pytest.MonkeyPatch.context() as mp:
        for modulo, arquivo in [(pib, "pib.yaml"), (agropecuaria, "agropecuaria.yaml")]:
            mp.setattr(modulo, "CATALOGO", catalogo_com_chave(arquivo, True, pasta))
        site.construir(coleta, cat, pasta / "site", execucao="1", construtor=True, pib=pib_sintetico(pasta / "pib"),
                       agropecuaria=agro_sintetica(pasta / "agro", valores))
    return pasta / "site"


@pytest.fixture(scope="module")
def outro_pib(com_pib, tmp_path_factory):
    """O Parquet do PIB em outra coleta: os mesmos municípios e anos, com R$ 1 mil a mais em cada valor."""
    pasta = tmp_path_factory.mktemp("outro-pib")
    linhas = [l | {"pib_mil_reais": l["pib_mil_reais"] + 1} for l in linhas_padrao()]
    site_consulta.gravar_pib(site_pib.carregar(pib_sintetico(pasta / "pib", linhas)), com_pib[1]["municipios"], pasta)
    return pasta / f"{SERIES_DO_PIB['pib']}.parquet"


@pytest.fixture(scope="module", params=["sem_pib", "com_pib"])
def consulta(request, sites, tmp_path_factory):
    """O site sem o PIB e com ele, porque o que a consulta faz com a população é igual nos dois, e o Parquet da população em outra
    coleta: os mesmos municípios e anos com valor, e uma pessoa a mais em cada um."""
    pasta, coleta = (sites[0], sites[2]) if request.param == "sem_pib" else request.getfixturevalue("com_pib")[:2]
    coleta = copy.deepcopy(coleta)
    for valores in coleta["populacao_por_ano"]["valores"].values():
        valores.update({codigo: valor + 1 for codigo, valor in valores.items()})
    outra = tmp_path_factory.mktemp("outra")
    return pasta, outra / site.populacao_por_ano(coleta, sites[3], outra)[0]


def arquivos(pasta):
    return {p.relative_to(pasta).as_posix() for p in pasta.rglob("*") if p.is_file()}


def test_chave_do_projeto_esta_ligada_e_recusa_valor_que_nao_e_booleano(tmp_path):
    assert projeto.CONSTRUTOR is True
    arquivo = tmp_path / "projeto.yaml"
    arquivo.write_text("repositorio: https://github.com/dono/nome\nsite: https://dono.github.io/nome/\nconstrutor: sim\n",
                       encoding="utf-8")
    with pytest.raises(projeto.ErroDeConfiguracao, match="construtor"):
        projeto.carregar(arquivo)


def test_sem_a_chave_nada_da_consulta_vai_para_o_site(sites):
    _, sem, coleta, _ = sites
    assert not any(a.startswith(site_consulta.CAMINHO) for a in arquivos(sem))
    assert not set(site_consulta.ARQUIVOS_WEB) & arquivos(sem)
    for m in coleta["municipios"]:
        assert "consulta/" not in (sem / f"municipio/{m['codigo']}/index.html").read_text(encoding="utf-8")


def test_com_a_chave_entram_a_pagina_os_scripts_e_o_link_e_mais_nada(sites):
    com, sem, coleta, _ = sites
    assert arquivos(com) - arquivos(sem) == {"consulta/index.html", *site_consulta.ARQUIVOS_WEB}
    assert arquivos(sem) <= arquivos(com)
    assert site_consulta.ESTILO_DO_LINK not in arquivos(com) | arquivos(sem)
    paginas = {f"municipio/{m['codigo']}/index.html" for m in coleta["municipios"]}
    for nome in sorted(arquivos(sem)):
        antes, depois = (sem / nome).read_bytes(), (com / nome).read_bytes()
        if nome == "estilo.css":
            # Com a chave, a regra do link vai ao fim de estilo.css, e só ela.
            assert depois == antes + (RAIZ / "web" / site_consulta.ESTILO_DO_LINK).read_bytes()
            assert b".serie-link" not in antes
        elif nome == "sitemap.xml":
            # Com a chave, o sitemap ganha só a entrada da página de consulta.
            linha_consulta = re.compile(rf"<url><loc>{re.escape(projeto.SITE)}consulta/</loc><lastmod>[^<]+</lastmod></url>\n")
            texto = depois.decode("utf-8")
            assert f"{projeto.SITE}consulta/" not in antes.decode("utf-8")
            assert len(linha_consulta.findall(texto)) == 1
            assert linha_consulta.sub("", texto).encode("utf-8") == antes
        elif nome in paginas:
            # A página de município muda só no parágrafo do link, um por página.
            texto = depois.decode("utf-8")
            assert len(LINK.findall(texto)) == 1, nome
            assert LINK.sub("", texto).encode("utf-8") == antes, nome
        else:
            assert depois == antes, nome


def test_link_vai_do_primeiro_ao_ultimo_ano_com_valor_do_municipio(sites):
    com, _, _, _ = sites
    ler = lambda codigo: (com / f"municipio/{codigo}/index.html").read_text(encoding="utf-8")
    assert ('<a href="../../consulta/#v=1&amp;p=m:populacao_estimada;t:n,3548500;p:2013,2026;g:linha">'
            'População estimada ano a ano, de 2013 a 2026') in ler("3548500")
    # Boa Esperança do Norte só tem estimativa de 2025 em diante.
    assert "t:n,5101837;p:2025,2026;g:linha" in ler("5101837") and "de 2025 a 2026" in ler("5101837")
    assert site_consulta.estado("populacao_estimada", "5101837", 2026, 2026) == "v=1&p=m:populacao_estimada;t:n,5101837;p:2026;g:numero"


def test_pagina_de_consulta_cabe_no_limite_e_o_catalogo_embutido_nao_leva_o_sih(sites):
    com, _, _, cat = sites
    pagina = (com / "consulta/index.html").read_text(encoding="utf-8")
    assert len(pagina.encode("utf-8")) <= cat["limites"]["pagina_html_kb"] * 1000
    embutido = json.loads(re.search(r'<script type="application/json" id="catalogo">(.*?)</script>', pagina, re.S).group(1))
    assert set(embutido["bases"]) == {"ibge_dtb", "ibge_estimativa", "ibge_censo_2022"}
    assert set(embutido["metricas"]) == {"populacao_estimada", "populacao_censo"}
    assert embutido["cruzamentos"] == [] and [c["id"] for c in embutido["cruzamentos_da_origem"]] == ["ibge_pop_ano"]
    assert set(embutido["dimensoes"]) == {"municipio"} and "referencias" not in embutido
    # A regra interna da coleta não é o que a tela precisa; as quebras, com os documentos, sim.
    serie = embutido["cruzamentos_da_origem"][0]
    assert "quebra_nao_declarada" not in serie and serie["quebras"][0]["documentos"]
    for proibido in ("sih", "SIH", "DATASUS", "internac", "Internaç"):
        assert proibido not in pagina, proibido
    assert f'<link rel="canonical" href="{projeto.SITE}consulta/">' in pagina
    dado = jsonld(pagina)
    buscadores.validar(dado, projeto.SITE + "consulta/")
    assert {d["contentUrl"] for d in dado["distribution"]} == {
        projeto.SITE + "dados/ibge/populacao_por_ano.parquet", projeto.SITE + "dados/ibge/populacao_por_ano.json"}
    assert {p["temporalCoverage"] for p in dado["hasPart"]} == {"2025-12-31", "2013/2026"}
    scripts = re.findall(r'<script src="\.\./([^"]+)" defer>', pagina)
    par = ("especificacao.js", "consulta.js")
    versao = rede.sha256(b"\0".join((com / nome).read_bytes() for nome in par))[:16]
    assert scripts == [nome + ("?v=" + versao if nome in par else "") for nome in site_consulta.SCRIPTS]


@pytest.mark.parametrize("alterado", ["especificacao.js", "consulta.js"])
def test_mudar_um_dos_scripts_troca_os_dois_enderecos(tmp_path, monkeypatch, sites, alterado):
    com, _, coleta, cat = sites
    for nome in site_consulta.SCRIPTS:
        shutil.copyfile(com / nome, tmp_path / nome)
    monkeypatch.setattr(site, "WEB", tmp_path)
    versoes = lambda: re.findall(r'<script src="\.\./(?:especificacao|consulta)\.js\?v=([0-9a-f]{16})"', site_consulta.pagina(cat, coleta))
    antes = versoes()
    with (tmp_path / alterado).open("ab") as arquivo:
        arquivo.write(b"\n")
    depois = versoes()
    assert len(antes) == len(depois) == 2 and antes[0] == antes[1] != depois[0] == depois[1]


def test_ressalva_neutra_no_catalogo_e_completa_so_na_pagina_de_municipio(sites):
    com, sem, _, cat = sites
    neutra = "É estimativa do IBGE, não contagem. A contagem mais recente é a do Censo 2022."
    assert cat["metricas"]["populacao_estimada"]["ressalvas"] == [neutra]
    for pasta in (com, sem):
        pagina = (pasta / "municipio/3548500/index.html").read_text(encoding="utf-8")
        assert "<li>É estimativa do IBGE, não contagem. A contagem mais recente é a do Censo 2022, logo abaixo.</li>" in pagina
    consulta = (com / "consulta/index.html").read_text(encoding="utf-8")
    assert neutra in consulta and "logo abaixo" not in consulta
    assert "ficam em “Fonte e método”, abaixo da tabela." in consulta


def test_json_embutido_nao_fecha_o_script():
    texto = site_consulta._json_no_html({"x": "</script><!-- y"})
    assert "</" not in texto and "<!--" not in texto and json.loads(texto) == {"x": "</script><!-- y"}


def test_serie_que_saiu_do_site_tira_o_link_e_a_pagina_fica(tmp_path):
    reprovada = {"ibge_pop_ano": {"erro": "ErroDeContrato", "motivo": "teste", "etapa": "coleta", "em": "2026-11-07T23:23:20Z"}}
    versao = site.construir(coleta_do_site(), catalogo.carregar(), tmp_path / "site", construtor=True, reprovadas=reprovada)
    assert versao["isoladas"]["ibge_pop_ano"]["situacao"] == "fora"
    assert (tmp_path / "site/consulta/index.html").exists()
    assert "serie-link" not in (tmp_path / "site/municipio/3548500/index.html").read_text(encoding="utf-8")
    # Sem a série no site, o JSON-LD da consulta continua válido e não aponta para arquivos ausentes.
    dado = jsonld((tmp_path / "site/consulta/index.html").read_text(encoding="utf-8"))
    buscadores.validar(dado, projeto.SITE + "consulta/")
    assert "distribution" not in dado


# --- O PIB na consulta -----------------------------------------------------------------------------------------


def embutido(pasta):
    pagina = (pasta / "consulta/index.html").read_text(encoding="utf-8")
    return json.loads(re.search(r'<script type="application/json" id="catalogo">(.*?)</script>', pagina, re.S).group(1))


def test_cada_metrica_do_pib_ganha_uma_serie_no_contrato_da_populacao(com_pib):
    pasta, coleta, dados = com_pib
    da_populacao = json.loads((pasta / "dados/ibge/populacao_por_ano.json").read_text(encoding="utf-8"))
    do_pib = {(l["codigo"], l["ano"]): l for l in pq.read_table(pasta / "dados/pib/pib.parquet").to_pylist()}
    codigos = sorted(m["codigo"] for m in coleta["municipios"])
    quebras = {"pib": [], "pib_per_capita": [2013, 2018, 2022]}
    for nome, caminho in SERIES_DO_PIB.items():
        ficha = json.loads((pasta / f"{caminho}.json").read_text(encoding="utf-8"))
        bruto = (pasta / f"{caminho}.parquet").read_bytes()
        assert set(da_populacao) <= set(ficha) and set(da_populacao["fonte"]) == set(ficha["fonte"])
        assert set(da_populacao["anos"]["2013"]) == set(ficha["anos"]["2013"])
        assert (ficha["metrica"], ficha["unidade"], ficha["arquivo"]) == (nome, "R$", f"{nome}_por_ano.parquet")
        assert (ficha["parquet_sha256"], ficha["parquet_bytes"]) == (rede.sha256(bruto), len(bruto))
        assert (ficha["coletado_em"], ficha["anos"]["2023"]["url"]) == (dados.coletado_em, dados.fonte["url"])
        tabela = pq.read_table(pasta / f"{caminho}.parquet")
        assert tabela.schema.names == list(ficha["colunas"]) == ["codigo", "ano", f"{nome}_reais", "comparavel_desde"]
        linhas = tabela.to_pylist()
        # Uma linha para cada município da lista em cada ano: quem falta no PIB fica nulo, e nunca zero.
        assert [(l["codigo"], l["ano"]) for l in linhas] == [(c, a) for c in codigos for a in ANOS_DO_PIB]
        for l in linhas:
            origem = do_pib.get((l["codigo"], l["ano"]))
            # Em reais: R$ mil com três casas viram R$ inteiros, sem perder nada.
            esperado = None if origem is None else round(origem["pib_mil_reais"] * 1000) if nome == "pib" else origem["pib_per_capita_reais"]
            assert l[f"{nome}_reais"] == esperado, (l["codigo"], l["ano"])
            assert l["comparavel_desde"] == max([2010, *(q for q in quebras[nome] if q <= l["ano"])])
        for ano, item in ficha["anos"].items():
            com_valor = sum(l["ano"] == int(ano) and l[f"{nome}_reais"] is not None for l in linhas)
            assert (item["municipios_com_valor"], item["municipios_sem_valor"]) == (com_valor, len(codigos) - com_valor)
        assert [q["a_partir_de"] for q in ficha["quebras"]] == quebras[nome]


def test_o_catalogo_embutido_ganha_o_pib_depois_da_populacao(com_pib, sites):
    com, sem = embutido(com_pib[0]), embutido(sites[0])
    assert [c["metricas"] for c in com["cruzamentos_da_origem"]] == [["populacao_estimada"], ["pib"], ["pib_per_capita"]]
    assert com["cruzamentos_da_origem"][0] == sem["cruzamentos_da_origem"][0]
    assert set(com["metricas"]) - set(sem["metricas"]) == {"pib", "pib_per_capita"}
    assert set(com["bases"]) - set(sem["bases"]) == {"ibge_pib_municipios"}
    assert {n: com["metricas"][n] for n in sem["metricas"]} == sem["metricas"]
    for c in com["cruzamentos_da_origem"][1:]:
        (nome,) = c["metricas"]
        assert c["arquivo"] == f"{SERIES_DO_PIB[nome]}.parquet" and (com_pib[0] / c["arquivo"]).is_file()
        # O que sai junto do gráfico é o que o catálogo do PIB diz, palavra por palavra.
        assert {c["precos_correntes"], *(n["ressalva"] for n in c["notas"])} <= set(com["metricas"][nome]["ressalvas"])


def test_a_pagina_descreve_o_pib_para_os_buscadores_e_a_populacao_continua_o_padrao(com_pib, sites):
    pagina, antes = ((p / "consulta/index.html").read_text(encoding="utf-8") for p in (com_pib[0], sites[0]))
    assert len(pagina.encode("utf-8")) <= sites[3]["limites"]["pagina_html_kb"] * 1000
    dado = jsonld(pagina)
    buscadores.validar(dado, projeto.SITE + "consulta/")
    assert {d["contentUrl"] for d in dado["distribution"]} == {
        projeto.SITE + f"{c}.{tipo}" for c in ("dados/ibge/populacao_por_ano", *SERIES_DO_PIB.values()) for tipo in ("parquet", "json")}
    do_pib = next(p for p in dado["hasPart"] if p["name"] == "PIB a preços correntes de cada município do Brasil, 2010/2023")
    assert do_pib["distribution"]["encodingFormat"] == "application/zip" and do_pib["variableMeasured"]["unitText"] == "R$"
    assert "PIB per capita a preços correntes" in dado["description"] and "PIB" not in jsonld(antes)["description"]
    for texto in (pagina, antes):
        assert re.search(r'id="titulo">(.*?)<', texto)[1] == "População estimada"


def test_construtor_na_linha_de_comando_para_no_ci(monkeypatch):
    monkeypatch.setenv("CI", "true")
    with pytest.raises(site.ErroBuildLocal, match="--construtor .*chave construtor"):
        site.exigir_build_local("--construtor")


PASTAS_DO_LEITOR = ("ferramentas/leitor", "ferramentas/empacotar")
MESMA_VERSAO = ("O hyparquet do site (web/leitor.js) e o da conferência do site publicado no CI (ferramentas/leitor) "
                "precisam ser a mesma versão. Suba ferramentas/leitor e ferramentas/empacotar juntas e gere web/leitor.js "
                "de novo: npm ci --prefix ferramentas/empacotar && node ferramentas/empacotar/empacotar.mjs.")


def versoes_do_hyparquet(raiz: Path) -> dict[str, str]:
    """Cada lugar que fixa a versão do hyparquet: o cabeçalho de web/leitor.js e, nas duas pastas, o package.json,
    o que o package-lock.json declara e o que ele instalou."""
    cabecalho = (raiz / "web/leitor.js").read_text(encoding="utf-8").splitlines()[0]
    achado = re.match(r"/\* hyparquet (\S+), empacotado por ferramentas/empacotar/empacotar\.mjs\.", cabecalho)
    versoes = {"web/leitor.js": achado.group(1) if achado else "sem cabeçalho"}
    for pasta in PASTAS_DO_LEITOR:
        pacote = json.loads((raiz / pasta / "package.json").read_text(encoding="utf-8"))
        trava = json.loads((raiz / pasta / "package-lock.json").read_text(encoding="utf-8"))
        versoes[f"{pasta}/package.json"] = pacote["dependencies"]["hyparquet"]
        versoes[f"{pasta}/package-lock.json, declarada"] = trava["packages"][""]["dependencies"]["hyparquet"]
        versoes[f"{pasta}/package-lock.json, instalada"] = trava["packages"]["node_modules/hyparquet"]["version"]
    return versoes


def test_hyparquet_do_site_e_da_conferencia_na_mesma_versao():
    """web/leitor.js é gerado por ferramentas/empacotar e vai para o git; ferramentas/leitor confere no CI o Parquet
    publicado. Os dois leem com a mesma versão, fixa, sem faixa: quem confere lê como o navegador."""
    versoes = versoes_do_hyparquet(RAIZ)
    assert len(set(versoes.values())) == 1, f"{MESMA_VERSAO} Versões: {versoes}"
    assert re.fullmatch(r"\d+\.\d+\.\d+", versoes["web/leitor.js"])
    pacote = json.loads((RAIZ / "ferramentas/empacotar/package.json").read_text(encoding="utf-8"))
    assert all(re.fullmatch(r"\d+\.\d+\.\d+", v) for v in pacote["dependencies"].values())


def test_subir_so_a_conferencia_e_barrado(tmp_path):
    """O que o Dependabot propõe para ferramentas/leitor (1.32.0 para 1.33.0, no package.json e no lock), sem gerar
    web/leitor.js de novo: o teste de cima reprova."""
    for nome in ["web/leitor.js", *(f"{p}/{a}" for p in PASTAS_DO_LEITOR for a in ("package.json", "package-lock.json"))]:
        (tmp_path / nome).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / nome).write_bytes((RAIZ / nome).read_bytes())
    atual = versoes_do_hyparquet(tmp_path)["web/leitor.js"]
    for nome in ("ferramentas/leitor/package.json", "ferramentas/leitor/package-lock.json"):
        texto = (tmp_path / nome).read_text(encoding="utf-8")
        (tmp_path / nome).write_text(texto.replace(f"hyparquet-{atual}", "hyparquet-1.33.0")
                                     .replace(f'"{atual}"', '"1.33.0"'), encoding="utf-8")
    versoes = versoes_do_hyparquet(tmp_path)
    assert versoes["ferramentas/leitor/package.json"] == versoes["ferramentas/leitor/package-lock.json, instalada"] == "1.33.0"
    assert versoes["web/leitor.js"] == atual and len(set(versoes.values())) == 2


def rodar_no_node(teste, *argumentos):
    node = shutil.which("node")
    if node is None:
        if os.environ.get("CI"):
            pytest.fail("Node não encontrado: os testes de web/consulta.js não rodaram")
        pytest.skip("Node não instalado nesta máquina")
    r = subprocess.run([node, str(teste), *map(str, argumentos)], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r.returncode == 0, r.stderr + r.stdout


def test_do_endereco_ate_a_consulta_de_modelo_no_node(consulta, sites, tmp_path):
    inteiro = tmp_path / "catalogo.json"
    inteiro.write_text(json.dumps(sites[3], ensure_ascii=False), encoding="utf-8")
    rodar_no_node(TESTE, consulta[0], inteiro, consulta[1])


def test_acrescentar_e_tirar_paineis_na_tela(consulta):
    """A tela inteira, com um DOM mínimo: endereço, foco, anúncios, histórico, 12 painéis, 1.800 caracteres e a ficha
    nova com o Parquet de outra coleta."""
    rodar_no_node(TESTE_DA_TELA, *consulta)


def test_o_pib_do_link_ao_csv_e_na_tela(com_pib, sites, outro_pib, com_referencias):
    """As duas métricas do PIB: trocar de métrica, painéis de métricas diferentes, unidades, ressalvas, e o PIB que falha ou falta."""
    rodar_no_node(TESTE_DO_PIB, com_pib[0], sites[0], outro_pib, com_referencias)


@pytest.mark.parametrize("nome, rotulo, categoria", [("bovinos", "Efetivo bovino", 2670), ("ovinos", "Efetivo ovino", 2677)])
def test_ppm_reutiliza_o_parquet_e_a_ficha_indica_a_cobertura(com_ppm, nome, rotulo, categoria):
    pasta = com_ppm
    cat = embutido(pasta)
    c, = [c for c in cat["cruzamentos_da_origem"] if c.get("rebanho") == nome]
    assert c["metricas"] == [nome] and c["arquivo"] == f"dados/agropecuaria/ppm/{nome}.parquet"
    assert c["ficha"] == f"dados/consulta/{nome}_por_ano.json"
    assert not (pasta / f"dados/consulta/{nome}_por_ano.parquet").exists()
    ficha = json.loads((pasta / c["ficha"]).read_text(encoding="utf-8"))
    assert ficha["cruzamento"] == c["id"] == f"ibge_{nome}_ano" and ficha["metrica"] == nome
    assert ficha["rotulo"] == cat["metricas"][nome]["rotulo"] == rotulo
    assert ficha["unidade"] == "cabeças" and ficha["quebras"] == [] and ficha["notas"] == c["notas"]
    url = f"https://apisidra.ibge.gov.br/values/t/3939/n6/{{municipio}}/v/105/p/{{periodo}}/c79/{categoria}"
    assert ficha["fonte"]["valor_exato"] == cat["metricas"][nome]["fonte"]["acesso"]["url"] == url
    bruto = (pasta / c["arquivo"]).read_bytes()
    assert (ficha["parquet_bytes"], ficha["parquet_sha256"]) == (len(bruto), rede.sha256(bruto))
    assert ficha["anos"]["2017"]["sinais"]["X"] == 1 and AGUAS in ficha["anos"]["2017"]["ausentes"]
    assert ficha["anos"]["2020"]["sinais"].get("X", 0) == (1 if nome == "bovinos" else 0)
    assert ficha["anos"]["2013"]["valores_desde"] == "2025-09-18T03:00:00Z"
    assert ficha["anos"]["2025"]["valores_desde"] == "2026-10-23T03:00:00Z"
    dado = jsonld((pasta / "consulta/index.html").read_text(encoding="utf-8"))
    buscadores.validar(dado, projeto.SITE + "consulta/")
    assert {projeto.SITE + c[k] for k in ("arquivo", "ficha")} <= {d["contentUrl"] for d in dado["distribution"]}
    parte, = [p for p in dado["hasPart"] if p.get("variableMeasured", {}).get("name") == rotulo]
    assert parte["temporalCoverage"] == "2013/2025" and parte["isBasedOn"].endswith("/3939")
    assert parte["citation"] == ficha["fonte"]["atribuicao"] and parte["license"]["name"] == "Licença não declarada na origem"
    assert parte["distribution"]["contentUrl"] == url.format(municipio="all", periodo=",".join(map(str, range(2013, 2026))))


@pytest.mark.parametrize("nome", ["bovinos", "ovinos"])
def test_ppm_do_link_ao_csv_e_na_tela(com_ppm, sites, nome):
    rodar_no_node(Path(__file__).with_name("consulta-ppm.test.cjs"), com_ppm, sites[0], nome)


def test_leitura_dos_graficos_por_toque_ponteiro_e_teclado(com_ppm):
    rodar_no_node(Path(__file__).with_name("consulta-graficos.test.cjs"), com_ppm)


def test_csv_e_png_do_painel_e_link_da_consulta(com_ppm, com_pib, com_referencias):
    rodar_no_node(Path(__file__).with_name("consulta-exportar.test.cjs"), com_ppm, com_pib[0], com_referencias)


def test_o_png_copia_o_contorno_do_rotulo_do_grafico():
    """O último valor passa por cima da linha de quebra. Sem paint-order na lista do PNG, o contorno sairia por cima do número."""
    web = Path(__file__).resolve().parent.parent / "web"
    rotulo = re.search(r"^\.grafico \.valor \{(.*?)\}", (web / "consulta.css").read_text(encoding="utf-8"), re.M)[1]
    copiadas = re.search(r"const PROPS = \[(.*?)\]", (web / "consulta.js").read_text(encoding="utf-8"))[1]
    usadas = re.findall(r"([\w-]+):", rotulo)
    assert "paint-order" in usadas and all(f"'{p}'" in copiadas for p in usadas)
