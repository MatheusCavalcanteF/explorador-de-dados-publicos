"""Página do município com os óbitos e os nascidos vivos, no build local (--sim-sinasc-local), sobre Parquets sintéticos no formato da coleta.

Os arquivos são montados aqui, com números inventados, e não pela coleta, que precisa de requirements-sih.txt: a página não precisa. Um
teste confere que a saída da coleta também serve, quando as dependências existem. Sem rede.
"""
import ast
import copy
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from test_site import coleta, ler
from test_site_agropecuaria import agro_sintetica
from test_site_cnes import cnes_sintetico
from test_site_educacao import educacao_sintetica
from test_site_pib import Pagina, pib_sintetico

from pipeline import __main__ as cli
from pipeline import catalogo, sim_sinasc, site, site_sim_sinasc

RAIZ = Path(__file__).resolve().parent.parent
REAIS = sim_sinasc.carregar_regras()
ANOS = list(range(2016, 2026))
SANTOS, HERVAL, NOVO, OUTRO, ZERADO = "3548500", "4206504", "5101837", "3500105", "3507209"
OBITOS, NASCIDOS = "obitos", "nascidos_vivos"
# Santos tem um valor diferente em cada ano e tabela; Herval, ocultas; o município novo, o primeiro ano dele; Borá, um zero.
VALORES = {OBITOS: {SANTOS: lambda a: 4000 + a, HERVAL: lambda a: None if a in (2018, 2025) else a - 2000, OUTRO: lambda a: None if a in (2018, 2025) else 50, ZERADO: lambda a: 9},
           NASCIDOS: {SANTOS: lambda a: 5000 + a, HERVAL: lambda a: None if a == 2020 else 70, OUTRO: lambda a: None if a == 2020 else 60, ZERADO: lambda a: 0 if a == 2023 else 8}}


def sim_sinasc_sintetico(pasta, mudar=lambda resumo: None, mexer=lambda linhas: linhas, colunas=None):
    """A saída de `python -m pipeline.sim_sinasc coletar`. `mexer` troca as linhas dos óbitos, com o SHA-256 refeito, e `mudar`, o resumo
    no fim. O total do país é o do catálogo: o que falta para ele fica num município grande, São Paulo."""
    pasta.mkdir(parents=True)
    resumo = {"coletado_em": "2026-12-25T01:30:00Z", "publicacao": REAIS["publicacao"], "base": {c: REAIS["base"][c] for c in ("id", "nome", "orgao", "licenca")},
              "supressao": {c: REAIS["supressao"][c] for c in ("aplica", "k", "regra", "motores", "margens_supostas_conhecidas", "criterio_publicacao")}, "ressalvas": REAIS["ressalvas"],
              "tabelas": {n: {c: t[c] for c in ("sistema", "arquivo", "chave", "rotulo", "unidade", "municipios_novos") if c in t} for n, t in REAIS["tabelas"].items()},
              "anos": {}, "preliminares": {}, "fontes": {}, "arquivos": {}}
    for nome, t in REAIS["tabelas"].items():
        origem, linhas, resumo["anos"][nome], resumo["fontes"][nome] = t["origem"], [], {}, {}
        for ano, fixado in t["fechados"].items():
            do_ano = {c: f(ano) for c, f in VALORES[nome].items()}
            if ano >= t["municipios_novos"][NOVO]:
                do_ano[NOVO] = 18
            em_municipios = fixado["registros"] - fixado["residencia_ignorada"]
            do_ano["3550308"] = em_municipios - sum(v or 0 for v in do_ano.values()) - 30 * (None in do_ano.values())
            linhas += [(c, ano, v) for c, v in sorted(do_ano.items())]
            resumo["anos"][nome][str(ano)] = {"situacao": "fechado", "brasil": fixado["registros"], "residencia_ignorada": fixado["residencia_ignorada"], "municipios": len(do_ano),
                                              "supressao": {"celulas_ocultas": list(do_ano.values()).count(None)}, "ataque_ao_arquivo_pronto": {"intervalos": 0, "programacao_linear": 0}}
        for ano in [*t["fechados"], *t["preliminares"]]:
            url = (f"ftp://{REAIS['coleta']['ftp']}{origem['ftp']['definitivos']}/{origem['ftp']['prefixo']}{ano}.dbc" if ano in (t.get("do_ftp") or {})
                   else REAIS["coleta"]["origem"] + origem["arquivo"].format(ano=ano))
            resumo["fontes"][nome][str(ano)] = {"url": url, "bytes": 95_400_000, "last_modified": "Tue, 01 Sep 2026 01:30:00 GMT", "sha256": f"{ano:064x}"}
        resumo["preliminares"][nome] = {str(a): {"situacao": "preliminar", "na_tabela": False, "ultimo_mes_com_registro": 8, "brasil": 912010} for a in t["preliminares"]}
        if nome == OBITOS:
            linhas = mexer(linhas)
        tabela = pa.table({"codigo": pa.array([l[0] for l in linhas], pa.string()), "ano": pa.array([l[1] for l in linhas], pa.int16()), nome: pa.array([l[2] for l in linhas], pa.int32())})
        if colunas and nome == OBITOS:
            tabela = colunas(tabela)
        pq.write_table(tabela, pasta / t["arquivo"], compression="NONE")
        bruto = (pasta / t["arquivo"]).read_bytes()
        resumo["arquivos"][t["arquivo"]] = {"linhas": tabela.num_rows, "bytes": len(bruto), "sha256": hashlib.sha256(bruto).hexdigest()}
    resumo = copy.deepcopy(resumo)                         # até aqui, partes dele são as do catálogo
    mudar(resumo)
    (pasta / "sim_sinasc.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return pasta


@pytest.fixture(autouse=True)
def fora_do_ci(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)


@pytest.fixture(scope="module")
def pasta(tmp_path_factory):
    return sim_sinasc_sintetico(tmp_path_factory.mktemp("vitais") / "sim_sinasc")


@pytest.fixture(scope="module")
def dados(pasta):
    return site_sim_sinasc.carregar(pasta)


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
        site.construir(coleta(), catalogo.carregar(), raiz / "com", execucao="1", sim_sinasc_local=pasta)
    return arquivos(raiz / "sem"), arquivos(raiz / "com")


def secao(codigo, dados, nome="Município"):
    html = site_sim_sinasc.secao({"codigo": codigo, "nome": nome}, dados)
    Pagina(html)
    return html


def tabelas(html):
    """As linhas de cada tabela da seção, na ordem."""
    return [Pagina(t).linhas for t in re.findall(r"<table>.*?</table>", html, re.S)]


# --- Isolamento -----------------------------------------------------------------------------------------------


def test_so_usa_a_biblioteca_padrao_pyarrow_e_yaml():
    importados = set()
    for no in ast.walk(ast.parse((RAIZ / "pipeline" / "site_sim_sinasc.py").read_text(encoding="utf-8"))):
        if isinstance(no, ast.Import):
            importados |= {a.name.split(".")[0] for a in no.names}
        elif isinstance(no, ast.ImportFrom):
            assert not no.level, "nenhum módulo do pipeline"
            importados.add(no.module.split(".")[0])
    assert importados - set(sys.stdlib_module_names) == {"pyarrow", "yaml"}


def test_sem_a_opcao_nao_ha_vestigio(sites):
    sem, _ = sites
    for nome, bruto in sem.items():
        if nome.startswith("municipio/"):
            html = bruto.decode("utf-8")
            for termo in ("SIM e SINASC", "sinasc", "bitos", "ascidos vivos", "OpenDataSUS", "oculto"):
                assert termo not in html, (nome, termo)
    assert "sim_sinasc" not in json.loads(sem["versao.json"]) and not [n for n in sem if "sinasc" in n]


def test_a_opcao_so_acrescenta_dois_blocos_as_paginas_de_municipio(sites, dados):
    sem, com = sites
    paginas = {f"municipio/{c}/index.html": (c, n) for c, n in ((SANTOS, "Santos"), (HERVAL, "Herval d'Oeste & <Teste>"), (NOVO, "Boa Esperança do Norte"))}
    assert sem.keys() == com.keys()                        # os Parquets não vão para o site
    assert {n for n in sem if sem[n] != com[n]} == {"versao.json", *paginas}
    for pagina, (codigo, nome) in paginas.items():
        html = com[pagina].decode("utf-8")
        Pagina(html)
        for trecho in map(site.sem_fechos, ("\n" + site_sim_sinasc.secao({"codigo": codigo, "nome": nome}, dados), "\n" + site_sim_sinasc.fonte(dados))):
            assert html.count(trecho) == 1
            html = html.replace(trecho, "")
        # Tirando os dois, sobra a página de sempre, byte a byte.
        assert html.encode("utf-8") == sem[pagina]
    versao = json.loads(com["versao.json"])
    assert versao.pop("sim_sinasc") == "build local, fora do catálogo publicado" and versao == json.loads(sem["versao.json"])


@pytest.mark.parametrize("variavel", ["GITHUB_ACTIONS", "CI"])
def test_opcao_local_para_no_ci_sem_criar_saida_nem_tocar_catalogo(tmp_path, monkeypatch, variavel, pasta):
    catalogos = [RAIZ / "catalogo" / n for n in ("catalogo.yaml", "sim_sinasc.yaml")]
    antes = [c.read_bytes() for c in catalogos]
    monkeypatch.setenv(variavel, "true")
    with pytest.raises(site.ErroBuildLocal, match="--sim-sinasc-local é só para build local: no CI, os óbitos e nascidos vivos seguem publicacao.site de catalogo/sim_sinasc.yaml"):
        site.construir(coleta(), catalogo.carregar(), tmp_path / "site", sim_sinasc_local=pasta)
    assert not (tmp_path / "site").exists() and [c.read_bytes() for c in catalogos] == antes


def test_nenhum_workflow_usa_a_opcao_local(capsys):
    for workflow in (RAIZ / ".github" / "workflows").glob("*.yml"):
        assert "--sim-sinasc-local" not in workflow.read_text(encoding="utf-8"), workflow.name
    with pytest.raises(SystemExit):
        cli.main(["construir", "--help"])
    assert set(re.findall(r"--sim-sinasc[a-z-]*", capsys.readouterr().out)) == {"--sim-sinasc", "--sim-sinasc-local"}


# --- A seção --------------------------------------------------------------------------------------------------


def test_ultimo_ano_em_destaque_e_a_serie_recolhida(dados):
    html = secao(SANTOS, dados, "Santos")
    assert html.startswith('<section class="sim-sinasc" aria-labelledby="sim-sinasc">\n<h2 id="sim-sinasc">Óbitos e nascidos vivos</h2>\n<p>Óbitos de quem morava em Santos e nascidos '
                           "vivos de mães que moram lá. Conta o município de residência, e não o do hospital, do óbito ou do parto.</p>\n<h3>Em 2025, o último ano fechado</h3>")
    for proibido in ("<svg", "<script", "style=", "oculto", "sem dado", "2026"):
        assert proibido not in html
    destaque, serie = tabelas(html)
    assert destaque == [["Quantidade", "2025"], ["Óbitos de residentes", "6.025"], ["Nascidos vivos de mães residentes", "7.025"]]
    assert serie == [["Ano", "Óbitos", "Nascidos vivos"]] + [[str(a), f"{4000 + a:,}".replace(",", "."), f"{5000 + a:,}".replace(",", ".")] for a in reversed(ANOS)]
    # O destaque vem aberto, e a série, dentro do <details>.
    antes, dentro = html.split('<details class="detalhe"><summary>Ano a ano, de 2016 a 2025</summary>')
    assert antes.count("<table>") == dentro.count("<table>") == 1 and "<details" not in dentro


def test_nenhuma_soma_nem_taxa(dados):
    html = secao(SANTOS, dados)
    assert not re.search(r"total de|soma|por mil|crescimento|saldo|m[eé]dia", html, re.I) and f"{7025 - 6025:,}".replace(",", ".") + "<" not in html


def test_celula_oculta_sai_igual_em_todo_lugar_e_sem_motivo(dados):
    html = secao(HERVAL, dados)
    destaque, serie = tabelas(html)
    assert destaque[1:] == [["Óbitos de residentes", "oculto"], ["Nascidos vivos de mães residentes", "70"]]
    por_ano = {l[0]: l[1:] for l in serie[1:]}
    assert (por_ano["2025"], por_ano["2018"], por_ano["2020"], por_ano["2019"]) == (["oculto", "70"], ["oculto", "70"], ["20", "oculto"], ["19", "70"])
    # Toda célula oculta é a mesma marca, com a mesma classe, e nada nela ou na página diz qual é pequena e qual só protege.
    ocultas = re.findall(r"<td[^>]*>oculto</td>", html)
    assert len(ocultas) == 4 and set(ocultas) == {'<td class="oculto">oculto</td>'}
    assert not re.search(r"title=|data-|prim[áa]ri|complementar|pequena|<5|&lt;|menos de", html, re.I)
    aviso = "Oculto não é zero. Contagem de 1 a 4 não é publicada, e outras são ocultadas junto para que ela não saia por subtração. A página não diz qual é o caso."
    assert html.count(aviso) == 1 and "Oculto não é zero" not in secao(SANTOS, dados)
    # O vizinho que esconde a mesma coisa sai com as mesmas marcas: quem é o pequeno, a página não sabe.
    assert [c.replace("50", "X") for c in re.findall(r"<td[^>]*>oculto</td>", secao(OUTRO, dados))] == ocultas


def test_os_dados_da_pagina_nao_guardam_o_motivo(dados, pasta):
    assert set(vars(dados)) == {"anos", "valores", "fontes", "coletas", "regras", "arquivos", "resumo_sha256"} and REAIS["supressao"]["motivo_por_celula"] is False
    assert not re.search(r"primaria|complementar|motivo", (pasta / "sim_sinasc.json").read_text(encoding="utf-8"))


def test_municipio_novo_mostra_ausencia_e_nunca_zero(dados):
    html = secao(NOVO, dados, "Boa Esperança do Norte")
    # Só o primeiro ano dele: não há série para recolher.
    assert tabelas(html) == [[["Quantidade", "2025"], ["Óbitos de residentes", "sem dado"], ["Nascidos vivos de mães residentes", "18"]]] and "<details" not in html
    assert ('<p class="nota">Sem dado de Boa Esperança do Norte: óbitos de 2016 a 2025; nascidos vivos de 2016 a 2024. A ausência não é zero: a origem não traz o código deste município '
            "nesses anos.</p>") in html
    assert ">0<" not in html and ">oculto<" not in html


def test_municipio_novo_com_mais_de_um_ano_tem_serie_so_com_os_dele(dados):
    depois = copy.deepcopy(dados)
    depois.valores[NASCIDOS][NOVO] = {2024: 20, 2025: 30}
    depois.valores[OBITOS][NOVO] = {2025: 7}
    html = secao(NOVO, depois)
    assert tabelas(html)[1] == [["Ano", "Óbitos", "Nascidos vivos"], ["2025", "7", "30"], ["2024", "sem dado", "20"]] and "Ano a ano, de 2024 a 2025" in html
    assert "óbitos de 2016 a 2024; nascidos vivos de 2016 a 2023." in html


def test_municipio_que_nenhuma_tabela_traz(dados):
    html = secao("9999999", dados, "Lugar")
    assert "<table" not in html and "Sem dado de Lugar: óbitos e nascidos vivos de 2016 a 2025. A ausência não é zero" in html


def test_zero_sai_como_zero(dados):
    _, serie = tabelas(secao(ZERADO, dados))
    assert {l[0]: l[2] for l in serie[1:]}["2023"] == "0" and "oculto" not in secao(ZERADO, dados)


@pytest.mark.parametrize("anos, texto", [([2020], "em 2020"), ([2016, 2017], "de 2016 a 2017"), ([2016, 2017, 2019], "de 2016 a 2017 e em 2019"), ([2016, 2018, 2020, 2021], "em 2016, em 2018 e de 2020 a 2021")])
def test_faixas_de_anos(anos, texto):
    assert site_sim_sinasc._faixas(anos) == texto


# --- Fonte e método -------------------------------------------------------------------------------------------


def test_fonte_diz_orgao_acesso_periodo_arquivos_licenca_privacidade_e_ressalvas(sites, dados):
    html = sites[1][f"municipio/{SANTOS}/index.html"].decode("utf-8")
    texto = site_sim_sinasc.fonte(dados)
    assert texto in html[html.index('<details class="fonte">'):] and texto == site_sim_sinasc.fonte(dados, coleta())
    fichas = dict(re.findall(r"<dt>(.*?)</dt><dd>(.*?)</dd>", texto, re.S))
    assert list(fichas) == ["Órgão e pesquisa", "Acesso", "Período de referência", "Coleta", "Arquivos de origem", "Licença", "Privacidade", "Ressalvas"]
    medido = json.loads((RAIZ / "docs" / "medicoes" / "resultados" / "sim_sinasc.json").read_text(encoding="utf-8"))
    links = re.findall(r'<a href="(.*?)">', fichas["Acesso"])
    assert links[:2] == [medido[s]["catalogo"]["url"] for s in ("sim", "sinasc")] and all(l.startswith(site_sim_sinasc.TABNET) for l in links[2:]) and len(links) == 4
    assert fichas["Período de referência"] == "Anos que o DATASUS dá como definitivos, de 2016 a 2025. O dado preliminar, em 2026, está incompleto e não entra."
    # 01:30 UTC de 25/12 ainda é 24/12 em Brasília, e 01:30 de 01/09, 31/08.
    assert fichas["Coleta"] == "Arquivos baixados em 24/12/2026 (de 2016 a 2025). O ano já publicado não é mais atualizado aqui, e o TabNet pode mostrar outro número."
    origem = fichas["Arquivos de origem"]
    assert "Óbitos: 2016 (95,4 MB, 31/08/2026)" in origem and origem.count("95,4 MB") == 20 and "2026 (" not in origem
    # Cada arquivo tem um registro por pessoa: a página não leva a ele, e sim ao conjunto.
    assert "href" not in origem and "Mortalidade_Geral" not in texto
    assert REAIS["tabelas"][OBITOS]["do_ftp"][2024] in origem and "Óbitos de 2024, do FTP do DATASUS: " in origem
    licenca = medido["sim"]["catalogo"]
    assert f'<a href="{licenca["license_url"]}">Creative Commons Atribuição (CC BY)</a>' in fichas["Licença"] and REAIS["base"]["licenca"]["atribuicao"] in fichas["Licença"]
    for trecho in ("Contagem de 1 a 4 não é publicada", "totais da UF e do Brasil", "um por intervalos e outro por programação linear", "sem dizer por que foi ocultada nem quanto pode valer"):
        assert trecho in fichas["Privacidade"]
    assert fichas["Ressalvas"].count("<li>") == len(REAIS["ressalvas"]) and all(r in fichas["Ressalvas"] for r in REAIS["ressalvas"])


def test_a_data_da_coleta_e_a_de_cada_ano_e_nunca_a_da_execucao(tmp_path):
    """O ano congelado guarda quando foi baixado. 02:00 UTC de 27/12 ainda é 26/12 em Brasília, e as duas coletas do dia saem juntas."""
    def mudar(resumo):
        resumo["coletado_em"] = "2027-11-14T06:00:00Z"
        for nome in (OBITOS, NASCIDOS):
            for ano, item in resumo["anos"][nome].items():
                item["coletado_em"] = "2027-11-07T06:00:00Z" if ano == "2025" else "2026-12-27T02:00:00Z" if ano == "2016" else "2026-12-26T12:00:00Z"
    dados = site_sim_sinasc.carregar(sim_sinasc_sintetico(tmp_path / "v", mudar))
    texto = site_sim_sinasc.fonte(dados)
    assert "<dd>Arquivos baixados em 26/12/2026 (de 2016 a 2024); em 07/11/2027 (de 2025). O ano já publicado" in texto and "14/11/2027" not in texto


def test_endereco_novo_no_catalogo_vale_para_os_anos_seguintes(tmp_path, monkeypatch):
    """O DATASUS mudou o arquivo de lugar: o do ano congelado continua sendo o de quando ele foi baixado."""
    pasta, regras = sim_sinasc_sintetico(tmp_path / "v"), copy.deepcopy(REAIS)
    regras["tabelas"][OBITOS]["origem"]["arquivo"] = "SIM/novo/DO_{ano}.zip"
    monkeypatch.setattr(site_sim_sinasc, "_regras", lambda: regras)
    assert site_sim_sinasc.carregar(pasta).anos == ANOS


# --- Escape ---------------------------------------------------------------------------------------------------


def test_nome_do_municipio_e_textos_do_catalogo_sao_escapados(sites, dados):
    html = sites[1][f"municipio/{HERVAL}/index.html"].decode("utf-8")
    assert "<Teste>" not in html
    ataque, escapado = '<script>alert("x")</script>', "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;"
    ruim = copy.deepcopy(dados)
    ruim.regras["ressalvas"].append(ataque)
    ruim.regras["base"]["orgao"] = ruim.regras["base"]["nome"] = ruim.regras["base"]["licenca"]["atribuicao"] = ruim.regras["tabelas"][OBITOS]["do_ftp"][2024] = ataque
    for t in ruim.regras["tabelas"].values():
        t["rotulo"] = ataque
    for codigo in (SANTOS, NOVO):
        html = site_sim_sinasc.secao({"codigo": codigo, "nome": ataque}, ruim)
        Pagina(html)
        assert "<script" not in html and html.count(escapado) >= 3
    texto = site_sim_sinasc.fonte(ruim)
    Pagina(texto)
    assert "<script" not in texto and texto.count(escapado) == 5


# --- Leitura e validação --------------------------------------------------------------------------------------


def trocar(codigo, ano, valor):
    return lambda linhas: [(c, a, valor if (c, a) == (codigo, ano) else v) for c, a, v in linhas]


@pytest.mark.parametrize("mexer, mensagem", [
    # A célula que devia estar oculta: em nenhuma hipótese vira página.
    *((trocar(SANTOS, 2020, n), "contagem de 1 a 4 à vista: ela deveria estar oculta") for n in (1, 2, 3, 4)),
    (trocar(SANTOS, 2020, -1), "valor negativo"),
    (trocar(SANTOS, 2020, 6021), "2020: a soma dos municípios não fecha com o total do país"),
    (trocar(SANTOS, 2020, None), "2020: municípios ou células ocultas diferentes"),
    (lambda l: l + [l[0]], "linha repetida"), (lambda l: l[1:], "2016: municípios ou células ocultas diferentes"),
    (lambda l: [(c, 2026 if a == 2025 else a, v) for c, a, v in l], "linha de 2026, que não é ano fechado do catálogo"),
    (lambda l: [("354850", a, v) if c == SANTOS else (c, a, v) for c, a, v in l], "município fora de 7 dígitos"),
    # O município novo com número antes da hora: seria um ano que a origem não tem.
    (lambda l: [(NOVO, a, v) if c == ZERADO else (c, a, v) for c, a, v in l], "município novo com linha antes de 2026"),
])
def test_tabela_incoerente_e_recusada_sem_dizer_a_celula(tmp_path, mexer, mensagem):
    pasta = sim_sinasc_sintetico(tmp_path / "v", mexer=mexer)
    with pytest.raises(site_sim_sinasc.ErroSimSinasc, match=f"obitos.parquet: .*{mensagem}") as erro:
        site_sim_sinasc.carregar(pasta)
    assert SANTOS not in str(erro.value) and "354850" not in str(erro.value)


@pytest.mark.parametrize("ocultas, resto, passa", [(1, 30, False), (2, 2, False), (2, 30, True), (3, 3, False)])
def test_ano_em_que_a_oculta_sairia_por_subtracao_e_recusado(tmp_path, ocultas, resto, passa):
    """O total do país menos o que aparece é a soma das ocultas: de uma só, ou só de uns, ela as entrega."""
    escondidos = [HERVAL, OUTRO, ZERADO][:ocultas]

    def mexer(linhas):
        do_ano = {c: v for c, a, v in linhas if a == 2017}
        soltos = sum(v for c, v in do_ano.items() if c not in escondidos and c != "3550308")
        fixado = REAIS["tabelas"][OBITOS]["fechados"][2017]
        novo = {c: None for c in escondidos} | {"3550308": fixado["registros"] - fixado["residencia_ignorada"] - soltos - resto}
        return [(c, a, novo.get(c, v) if a == 2017 else v) for c, a, v in linhas]
    pasta = sim_sinasc_sintetico(tmp_path / "v", mexer=mexer, mudar=lambda r: r["anos"][OBITOS]["2017"]["supressao"].update(celulas_ocultas=ocultas))
    if passa:
        assert site_sim_sinasc.carregar(pasta).valores[OBITOS][HERVAL][2017] is None
    else:
        with pytest.raises(site_sim_sinasc.ErroSimSinasc, match="2017: a soma dos municípios não fecha"):
            site_sim_sinasc.carregar(pasta)


@pytest.mark.parametrize("colunas, mensagem", [
    (lambda t: t.append_column("idade", pa.array([30] * t.num_rows)), r"colunas \['codigo', 'ano', 'obitos', 'idade'\], e não"),
    (lambda t: t.drop_columns("ano"), "colunas"), (lambda t: t.set_column(2, OBITOS, t[OBITOS].cast(pa.float64())), "tipos .*'double'"),
    (lambda t: t.set_column(0, "codigo", t["codigo"].cast(pa.large_string())), "tipos"),
])
def test_coluna_ou_tipo_diferente_e_recusado(tmp_path, colunas, mensagem):
    with pytest.raises(site_sim_sinasc.ErroSimSinasc, match=mensagem):
        site_sim_sinasc.carregar(sim_sinasc_sintetico(tmp_path / "v", colunas=colunas))


@pytest.mark.parametrize("mudar, mensagem", [
    (lambda r: r.pop("ressalvas"), "falta ressalvas"), (lambda r: r["ressalvas"].pop(), "ressalvas diverge de catalogo/sim_sinasc.yaml"),
    (lambda r: r["supressao"].update(k=3), "supressao diverge"), (lambda r: r["supressao"].update(motores=["intervalos"]), "supressao diverge"),
    (lambda r: r["tabelas"][OBITOS].update(rotulo="Mortes"), "tabelas diverge"), (lambda r: r["base"].update(id="x"), "base diverge"),
    (lambda r: r.update(coletado_em="ontem"), "sem a data da coleta"), (lambda r: r.pop("preliminares"), "preliminares sem uma das tabelas"),
    (lambda r: r["anos"][OBITOS].pop("2020"), "obitos: os anos não são os fechados"), (lambda r: r["anos"][OBITOS]["2020"].update(situacao="preliminar"), "obitos de 2020: não passou no teste"),
    (lambda r: r["anos"][OBITOS]["2020"]["ataque_ao_arquivo_pronto"].update(programacao_linear=2), "obitos de 2020: não passou no teste de dedução"),
    (lambda r: r["anos"][NASCIDOS]["2020"].update(brasil=1), "nascidos_vivos de 2020: o total do país não é o do catálogo"),
    (lambda r: r["anos"][NASCIDOS]["2020"].pop("supressao"), "nascidos_vivos de 2020: sem a cobertura"),
    (lambda r: r["anos"][OBITOS]["2020"].update(coletado_em=None), "obitos de 2020: sem a data da coleta"),
    (lambda r: r["preliminares"][OBITOS]["2026"].update(na_tabela=True), "obitos: ano preliminar sem a marca"), (lambda r: r["preliminares"][OBITOS].clear(), "obitos: ano preliminar"),
    (lambda r: r["fontes"][OBITOS].pop("2020"), "obitos: fontes de outros anos"),
    (lambda r: r["fontes"][OBITOS]["2024"].update(url=REAIS["coleta"]["origem"] + "SIM/csv/Mortalidade_Geral_2024_csv.zip"), "fontes de obitos, 2024: o endereço diverge"),
    (lambda r: r["fontes"][OBITOS]["2020"].update(sha256="x"), "fontes de obitos, 2020: sem bytes ou SHA-256"),
    (lambda r: r["fontes"][OBITOS]["2020"].update(last_modified=None), "fontes de obitos, 2020: sem a data de modificação"),
    (lambda r: r["arquivos"].pop("obitos.parquet"), "arquivos não são os dois do catálogo"), (lambda r: r["arquivos"]["obitos.parquet"].update(linhas="5"), "metadados inválidos para obitos.parquet"),
    (lambda r: r["arquivos"]["obitos.parquet"].update(linhas=5), "linhas, mas sim_sinasc.json declara 5"),
])
def test_resumo_incoerente_e_recusado(tmp_path, mudar, mensagem):
    with pytest.raises(site_sim_sinasc.ErroSimSinasc, match=mensagem):
        site_sim_sinasc.carregar(sim_sinasc_sintetico(tmp_path / "v", mudar))


@pytest.mark.parametrize("estragar, mensagem", [
    (lambda p: (p / "sim_sinasc.json").unlink(), "falta sim_sinasc.json; rode antes `python -m pipeline.sim_sinasc coletar`"),
    (lambda p: (p / "sim_sinasc.json").write_text("{", encoding="utf-8"), "JSON inválido"), (lambda p: (p / "sim_sinasc.json").write_bytes(b"\xff\xfe"), "JSON inválido"),
    (lambda p: (p / "sim_sinasc.json").write_text("[]", encoding="utf-8"), "estrutura inválida"),
    (lambda p: (p / "obitos.parquet").unlink(), "falta o arquivo declarado obitos.parquet"),
    (lambda p: (p / "obitos.parquet").write_bytes((p / "obitos.parquet").read_bytes() + b"x"), "bytes, mas sim_sinasc.json declara"),
    (lambda p: (p / "obitos.parquet").write_bytes((p / "obitos.parquet").read_bytes()[:-1] + b"x"), "SHA-256 de obitos.parquet não confere"),
    (lambda p: (p / "outro.parquet").write_bytes(b"x"), "arquivos fora de sim_sinasc.json: outro.parquet"),
])
def test_pasta_incompleta_adulterada_ou_com_sobra_para_antes_de_mexer_na_saida(tmp_path, estragar, mensagem):
    pasta, saida = sim_sinasc_sintetico(tmp_path / "v"), tmp_path / "site"
    estragar(pasta)
    saida.mkdir()
    (saida / "index.html").write_text("site anterior", encoding="utf-8")
    with pytest.raises(site_sim_sinasc.ErroSimSinasc, match=mensagem):
        site.construir(coleta(), catalogo.carregar(), saida, sim_sinasc_local=pasta)
    assert [p.name for p in saida.iterdir()] == ["index.html"]


def test_parquet_ilegivel_com_o_sha_certo_para(tmp_path):
    pasta = sim_sinasc_sintetico(tmp_path / "v", mudar=lambda r: r["arquivos"]["obitos.parquet"].update(bytes=13, sha256=hashlib.sha256(b"nao e parquet").hexdigest()))
    (pasta / "obitos.parquet").write_bytes(b"nao e parquet")
    with pytest.raises(site_sim_sinasc.ErroSimSinasc, match="não foi possível ler"):
        site_sim_sinasc.carregar(pasta)


@pytest.mark.skipif(any(importlib.util.find_spec(m) is None for m in ("numpy", "pandas", "scipy", "datasus_dbc")), reason="precisa de requirements-sih.txt")
def test_a_saida_da_coleta_serve_para_a_pagina(tmp_path, monkeypatch):
    """O formato montado aqui é o da coleta, e não uma cópia: com o catálogo de teste dela, a página lê o que ela grava."""
    import datasus_dbc
    import test_sim_sinasc as coletor
    import yaml
    monkeypatch.setattr(datasus_dbc, "decompress_bytes", bytes)
    resumo = coletor.coletar(tmp_path, nome="saida")
    caminho = tmp_path / "sim_sinasc.yaml"
    caminho.write_text(yaml.safe_dump(coletor.REGRAS, allow_unicode=True, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr(site_sim_sinasc, "CATALOGO", caminho)
    lidos = site_sim_sinasc.carregar(tmp_path / "saida")
    assert lidos.anos == [2022, 2023, 2024] and lidos.valores[OBITOS][coletor.BORA] == {2022: None, 2023: 9, 2024: None}
    assert tabelas(secao(coletor.BORA, lidos))[0][1:] == [["Óbitos de residentes", "oculto"], ["Nascidos vivos de mães residentes", "oculto"]]
    # E com a versão no ar, que acrescenta campos ao resumo.
    coletor.coletar(tmp_path, nome="nova", no_ar=tmp_path / "saida")
    assert site_sim_sinasc.carregar(tmp_path / "nova").valores == lidos.valores and set(resumo["versoes"]) == {"calculo"}


# --- Build ----------------------------------------------------------------------------------------------------


def test_linha_de_comando_reprodutivel_e_sem_mudar_o_sitemap(tmp_path, pasta):
    origem = tmp_path / "coleta"
    origem.mkdir()
    (origem / "ibge.json").write_text(json.dumps(coleta(), ensure_ascii=False), encoding="utf-8")
    construir = lambda nome, *mais: cli.main(["construir", "--coleta", str(origem), "--saida", str(tmp_path / nome), *mais])
    assert construir("sem") == construir("a", "--sim-sinasc-local", str(pasta)) == construir("b", "--sim-sinasc-local", str(pasta)) == 0
    sem, a, b = (arquivos(tmp_path / n) for n in ("sem", "a", "b"))
    assert a == b and a["sitemap.xml"] == sem["sitemap.xml"] and a.keys() == sem.keys()
    assert "Óbitos e nascidos vivos".encode() in a[f"municipio/{SANTOS}/index.html"]


def test_as_cinco_bases_locais_na_mesma_pagina_na_ordem_e_dentro_do_limite(tmp_path, pasta):
    versao = site.construir(coleta(), catalogo.carregar(), tmp_path / "site", sim_sinasc_local=pasta, cnes_local=cnes_sintetico(tmp_path / "cnes"),
                            educacao_local=educacao_sintetica(tmp_path / "edu", anos=tuple(range(2019, 2026))), pib_local=pib_sintetico(tmp_path / "pib"),
                            agropecuaria_local=agro_sintetica(tmp_path / "agro"))
    assert {versao[b] for b in ("cnes", "sim_sinasc", "educacao", "pib", "agropecuaria")} == {"build local, fora do catálogo publicado"}
    assert versao["tamanho"]["maior_pagina_bytes"] < 80_000
    html = ler(tmp_path / "site", f"municipio/{SANTOS}/index.html")
    Pagina(html)
    ordem = [html.index(t) for t in ('<h2 id="cnes">', '<h2 id="sim-sinasc">', '<h2 id="educacao">', '<h2 id="pib">', '<h2 id="agropecuaria">', '<details class="fonte">', 'id="f-cnes"',
                                     'id="f-sim-sinasc"', 'id="f-ideb"', 'id="f-pib"', 'id="f-agropecuaria"', 'id="f-municipio"')]
    assert ordem == sorted(ordem)


def test_a_secao_e_o_bloco_de_fonte_sao_pequenos_no_pior_caso(dados):
    grande = copy.deepcopy(dados)
    for nome in (OBITOS, NASCIDOS):
        grande.valores[nome][SANTOS] = dict.fromkeys(ANOS, None) | {2016: 2**31 - 1}
    assert len(secao(SANTOS, grande, "N" * 60).encode()) < 2_500 and len(site_sim_sinasc.fonte(grande).encode()) < 5_000


def test_pagina_acima_do_limite_para_o_build(tmp_path, pasta):
    cat = copy.deepcopy(catalogo.carregar())
    montar = lambda nome, **opcoes: site.construir(coleta(), cat, tmp_path / nome, **opcoes)["tamanho"]["maior_pagina_bytes"]
    cat["limites"]["pagina_html_kb"] = montar("sem") / 1000
    montar("sem-de-novo")                                  # no limite exato, passa
    with pytest.raises(site.ErroDeLimite, match=f"municipio/{SANTOS}/index.html"):
        montar("com", sim_sinasc_local=pasta)
