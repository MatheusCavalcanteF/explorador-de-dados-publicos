"""Página do município com a educação, no build local (--educacao-local), sobre partições sintéticas.

Sem rede e sem dependências de requirements-sih.txt (apenas biblioteca padrão, pyarrow, yaml e pytest).
"""
import ast
import copy
import hashlib
import json
import re
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from test_site import coleta, ler

from pipeline import __main__ as cli
from pipeline import catalogo, site, site_educacao

RAIZ = Path(__file__).resolve().parent.parent
ETAPAS = ["infantil", "fund_iniciais", "fund_finais", "medio", "eja"]
HASH_FONTE = "1" * 64


def _gravar_parquet(pasta: Path, relativo: str, tabela: pa.Table) -> dict:
    destino = pasta / relativo
    destino.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(tabela, destino, compression="NONE")
    bruto = destino.read_bytes()
    return {relativo: {"linhas": tabela.num_rows, "bytes": len(bruto), "sha256": hashlib.sha256(bruto).hexdigest()}}


def _tabela_rede(ano: int, linhas: list[dict]) -> pa.Table:
    return pa.table({
        "ano": pa.array([ano] * len(linhas), pa.int16()),
        "codigo": pa.array([l["codigo"] for l in linhas], pa.string()),
        "uf": pa.array([l["uf"] for l in linhas], pa.string()),
        "rede": pa.array([l["rede"] for l in linhas], pa.string()),
        "escolas": pa.array([l["escolas"] for l in linhas], pa.int32()),
        "matriculas": pa.array([l["matriculas"] for l in linhas], pa.int32()),
        "docentes": pa.array([l["docentes"] for l in linhas], pa.int32()),
        "turmas": pa.array([l["turmas"] for l in linhas], pa.int32()),
    })


def _tabela_etapa(ano: int, linhas: list[dict]) -> pa.Table:
    registros = []
    for l in linhas:
        etapas = l["etapas"]
        for etapa in ETAPAS:
            registros.append((ano, l["codigo"], l["uf"], l["rede"], etapa, etapas[etapa]))
    return pa.table({
        "ano": pa.array([r[0] for r in registros], pa.int16()),
        "codigo": pa.array([r[1] for r in registros], pa.string()),
        "uf": pa.array([r[2] for r in registros], pa.string()),
        "rede": pa.array([r[3] for r in registros], pa.string()),
        "etapa": pa.array([r[4] for r in registros], pa.string()),
        "matriculas": pa.array([r[5] for r in registros], pa.int32()),
    })


def _tabela_ideb(linhas: list[tuple]) -> pa.Table:
    return pa.table({
        "codigo": pa.array([l[0] for l in linhas], pa.string()),
        "uf": pa.array([l[1] for l in linhas], pa.string()),
        "etapa": pa.array([l[2] for l in linhas], pa.string()),
        "rede": pa.array([l[3] for l in linhas], pa.string()),
        "ano": pa.array([l[4] for l in linhas], pa.int16()),
        "ideb": pa.array([l[5] for l in linhas], pa.float64()),
    })


def _linhas_padrao(ano: int) -> list[dict]:
    """Santos (SP) tem 3 redes com células visíveis, zeros e ocultas; Herval (SC) tem 1 rede só em 2024 e escola
    paralisada com zeros; Boa Esperança do Norte (5101837) não tem escolas em nenhum ano."""
    delta = (ano - 2019) * 10
    linhas = [
        {"codigo": "3548500", "uf": "SP", "rede": "federal", "escolas": 1, "matriculas": 450 + delta,
         "docentes": None, "turmas": 15,
         "etapas": {"infantil": 0, "fund_iniciais": 0, "fund_finais": 0, "medio": 400 + delta, "eja": None}},
        {"codigo": "3548500", "uf": "SP", "rede": "municipal", "escolas": 80, "matriculas": 25000 + delta,
         "docentes": 1400 + delta, "turmas": 920,
         "etapas": {"infantil": 9000, "fund_iniciais": 11000, "fund_finais": 4500, "medio": 0, "eja": 500 + delta}},
        {"codigo": "3548500", "uf": "SP", "rede": "privada", "escolas": 42, "matriculas": 12000,
         "docentes": 800, "turmas": 510,
         "etapas": {"infantil": 3000, "fund_iniciais": 4000, "fund_finais": 2500, "medio": 2400, "eja": 100}},
    ]
    if ano == 2024:
        linhas.append({
            "codigo": "4206504", "uf": "SC", "rede": "municipal", "escolas": 5, "matriculas": None,
            "docentes": 30, "turmas": 18,
            "etapas": {"infantil": None, "fund_iniciais": 120, "fund_finais": 0, "medio": 0, "eja": None},
        })
        linhas.append({
            "codigo": "4206504", "uf": "SC", "rede": "privada", "escolas": 0, "matriculas": 0,
            "docentes": 0, "turmas": 0,
            "etapas": {"infantil": 0, "fund_iniciais": 0, "fund_finais": 0, "medio": 0, "eja": 0},
        })
    return linhas


def _ideb_padrao() -> list[tuple]:
    return [
        # Fora de ordem de propósito, para testar ordenação por etapa e rede.
        ("3548500", "SP", "ensino_medio", "estadual", 2019, 4.9),
        ("3548500", "SP", "ensino_medio", "estadual", 2021, None),
        ("3548500", "SP", "ensino_medio", "estadual", 2023, 5.1),
        ("3548500", "SP", "ensino_medio", "estadual", 2025, 5.4),
        ("3548500", "SP", "anos_iniciais", "municipal", 2019, 6.4),
        ("3548500", "SP", "anos_iniciais", "municipal", 2021, 6.0),
        ("3548500", "SP", "anos_iniciais", "municipal", 2023, 6.6),
        ("3548500", "SP", "anos_iniciais", "municipal", 2025, 6.8),
        ("3548500", "SP", "anos_iniciais", "publica", 2019, 6.3),
        ("3548500", "SP", "anos_iniciais", "publica", 2021, None),
        ("3548500", "SP", "anos_iniciais", "publica", 2023, 6.5),
        ("3548500", "SP", "anos_iniciais", "publica", 2025, 6.7),
        ("4206504", "SC", "anos_finais", "municipal", 2019, None),
        ("4206504", "SC", "anos_finais", "municipal", 2021, 5.2),
        ("4206504", "SC", "anos_finais", "municipal", 2023, None),
        ("4206504", "SC", "anos_finais", "municipal", 2025, 5.8),
    ]


def educacao_sintetica(pasta: Path, anos: tuple[int, ...] = (2019, 2020, 2021, 2022, 2023, 2024),
                       nao_publicados: dict[int, dict[str, str]] | None = None,
                       publicavel: bool = True, publicavel_ano: dict[int, bool] | None = None,
                       k: int = 5, linhas_por_ano: dict[int, list[dict]] | None = None,
                       linhas_ideb: list[tuple] | None = None, coletado_em: str | None = None) -> Path:
    """Sem `coletado_em`, os anos não dizem quando foram coletados, como na versão que estava no ar em 27/12/2026."""
    pasta.mkdir(parents=True, exist_ok=True)
    nao_publicados = nao_publicados or {}
    publicavel_ano = publicavel_ano or {}
    arquivos: dict[str, dict] = {}
    anos_json: dict[str, dict] = {}
    fontes: dict[str, dict] = {}

    for ano in anos:
        fora = dict(nao_publicados.get(ano, {}))
        linhas = linhas_por_ano[ano] if linhas_por_ano and ano in linhas_por_ano else _linhas_padrao(ano)
        if "censo_mun_rede" not in fora:
            arquivos |= _gravar_parquet(pasta, f"ano={ano}/censo_mun_rede.parquet", _tabela_rede(ano, linhas))
        if "censo_mun_rede_etapa" not in fora:
            arquivos |= _gravar_parquet(pasta, f"ano={ano}/censo_mun_rede_etapa.parquet", _tabela_etapa(ano, linhas))
        ok_ano = publicavel_ano.get(ano, True)
        anos_json[str(ano)] = {
            "publicavel": ok_ano,
            "municipios": len({l["codigo"] for l in linhas}),
            "nao_publicados": fora,
            "deducao": {
                "matriculas": {"passou": ok_ano, "motores": {"intervalos": {"rodou": True, "reveladas": 0},
                                                             "programacao_linear": {"rodou": ok_ano, "reveladas": 0, "inconclusivas": 0}}},
                "docentes": {"passou": ok_ano, "motores": {"intervalos": {"rodou": True, "reveladas": 0},
                                                           "programacao_linear": {"rodou": ok_ano, "reveladas": 0, "inconclusivas": 0}}},
            },
        } | ({"coletado_em": coletado_em} if coletado_em else {})
        fontes[f"microdados_censo_escolar_{ano}.zip"] = {
            "base": "inep_censo_escolar", "ano": ano,
            "url": f"https://download.inep.gov.br/dados_abertos/microdados_censo_escolar_{ano}.zip",
            "bytes": 25_000_000 + ano, "last_modified": "Wed, 08 Jul 2026 12:22:27 GMT",
            "sha256": f"{ano:04d}" + HASH_FONTE[4:],
        }

    ideb_dados = _ideb_padrao() if linhas_ideb is None else linhas_ideb
    arquivos |= _gravar_parquet(pasta, "ideb.parquet", _tabela_ideb(ideb_dados))
    for i, etapa in enumerate(("anos_iniciais", "anos_finais", "ensino_medio"), 1):
        fontes[f"divulgacao_{etapa}_municipios_2025.zip"] = {
            "base": "inep_ideb", "etapa": etapa, "edicao": 2025,
            "url": f"https://download.inep.gov.br/ideb/resultados/divulgacao_{etapa}_municipios_2025.zip",
            "bytes": 10_000_000 * i, "last_modified": "Wed, 05 Aug 2026 20:14:35 GMT",
            "sha256": f"e{i}" + HASH_FONTE[2:],
        }

    resumo = {
        "publicavel": publicavel,
        "supressao": {
            "k": k,
            "criterio_publicacao": {"valor_oculto_pct_max": 5, "celulas_ocultas_pct_max": 50},
            "motores": ["intervalos", "programacao_linear"],
        },
        "anos": anos_json,
        "ideb": {"marcas": {"anos_iniciais": {"2021": {"-": 12, "com_valor": 100}}}},
        "fontes": fontes,
        "arquivos": arquivos,
    }
    (pasta / "educacao.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return pasta


@pytest.fixture(scope="module")
def com_educacao(tmp_path_factory):
    pasta = tmp_path_factory.mktemp("com_educacao")
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv("GITHUB_ACTIONS", raising=False)
        mp.delenv("CI", raising=False)
        edu = educacao_sintetica(pasta / "educacao")
        versao = site.construir(coleta(), catalogo.carregar(), pasta / "site", execucao="local", educacao_local=edu)
    return pasta / "site", versao, edu


def _secao_educacao(html: str) -> str:
    inicio = html.index('<section class="educacao"')
    fim = html.index("</section>", inicio) + len("</section>")
    return html[inicio:fim]


def test_site_educacao_nao_depende_de_requirements_sih():
    arvore = ast.parse((RAIZ / "pipeline" / "site_educacao.py").read_text(encoding="utf-8"))
    proibidos = {"numpy", "pandas", "scipy", "duckdb", "dbfread", "educacao", "educacao_versoes", "site_sih"}
    importados = set()
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            importados.update(a.name.split(".")[0] for a in no.names)
        elif isinstance(no, ast.ImportFrom):
            if no.module:
                importados.add(no.module.split(".")[0])
            importados.update(a.name.split(".")[0] for a in no.names)
    assert not (importados & proibidos), importados & proibidos


def test_sem_opcao_local_nao_ha_vestigio_de_educacao(tmp_path):
    saida = tmp_path / "site"
    site.construir(coleta(), catalogo.carregar(), saida, execucao="1")
    html = ler(saida, "municipio/3548500/index.html")
    for termo in ("Educação", "Censo Escolar", "Ideb observado", "f-censo-escolar", "f-ideb"):
        assert termo not in html, termo
    versao = json.loads(ler(saida, "versao.json"))
    assert "educacao" not in versao


def test_2025_aberto_e_os_anos_de_2019_a_2024_recolhidos(tmp_path):
    dados = site_educacao.carregar(educacao_sintetica(tmp_path / "edu", anos=tuple(range(2019, 2026))))
    aberto, recolhido = site_educacao.secao({"codigo": "3548500", "nome": "Santos"}, dados).split("<details", 1)
    assert "<h3>Censo Escolar (2025)</h3>" in aberto and "25.060" in aberto
    assert "Anos anteriores do Censo Escolar (2019–2024)" in recolhido and "<h4>2024</h4>" in recolhido and "<h4>2025</h4>" not in recolhido
    # Herval só tem linhas em 2024: a falta em 2025 é dita, e o ano anterior continua recolhido.
    aberto, recolhido = site_educacao.secao({"codigo": "4206504", "nome": "Herval d'Oeste"}, dados).split("<details", 1)
    assert "Sem escolas registradas no Censo Escolar em 2025." in aberto and '<td class="oculto">oculto</td>' in recolhido


def test_build_com_educacao_renderiza_censo_ideb_e_fonte_sem_svg_nem_js_extra(com_educacao):
    saida, versao, _ = com_educacao
    assert versao["educacao"] == "build local, fora do catálogo publicado"
    assert json.loads(ler(saida, "versao.json"))["educacao"] == "build local, fora do catálogo publicado"
    assert not (saida / "sih.js").exists()

    html = ler(saida, "municipio/3548500/index.html")
    assert "sih.js" not in html
    secao = _secao_educacao(html)
    assert "<svg" not in secao and "<script" not in secao
    assert '<h2 id="educacao">Educação</h2>' in secao
    # Último ano (2024) aberto fora de <details>.
    antes_details = secao.split('<details class="detalhe">')[0]
    assert "<h3>Censo Escolar (2024)</h3>" in antes_details
    assert '<th scope="col">Rede</th><th scope="col">Escolas</th><th scope="col">Matrículas</th><th scope="col">Docentes</th><th scope="col">Turmas</th>' in antes_details
    assert '<th scope="col">Rede</th><th scope="col">Infantil</th><th scope="col">Fund. iniciais</th><th scope="col">Fund. finais</th><th scope="col">Médio</th><th scope="col">EJA</th>' in antes_details
    assert '<tr><th scope="row">Municipal</th><td>80</td><td>25.050</td><td>1.450</td><td>920</td></tr>' in antes_details
    # Nenhuma linha de total do município somando redes.
    assert "Total" not in secao
    # Rede ausente em Santos (estadual) não gera linha fictícia.
    assert '<tr><th scope="row">Estadual</th>' not in antes_details
    # Anos anteriores agrupados em <details class="detalhe">, do mais recente ao mais antigo.
    assert '<details class="detalhe"><summary>Anos anteriores do Censo Escolar (2019–2023)</summary>' in secao
    details = secao.split('<details class="detalhe">')[1].split("</details>")[0]
    posicoes = [details.index(f"<h4>{a}</h4>") for a in (2023, 2022, 2021, 2020, 2019)]
    assert posicoes == sorted(posicoes)
    # Ideb pivotado por ano, ordenado por etapa e rede, vírgula decimal.
    ideb_html = secao.split("<h3>Ideb observado</h3>")[1]
    assert '<th scope="col">Etapa</th><th scope="col" class="situacao">Rede</th><th scope="col">2019</th><th scope="col">2021</th><th scope="col">2023</th><th scope="col">2025</th>' in ideb_html
    i_ai_mun = ideb_html.index('<tr><th scope="row">Anos iniciais</th><td class="situacao">Municipal</td><td>6,4</td><td>6,0</td><td>6,6</td><td>6,8</td></tr>')
    i_ai_pub = ideb_html.index('<tr><th scope="row">Anos iniciais</th><td class="situacao">Pública</td><td>6,3</td><td>—</td><td>6,5</td><td>6,7</td></tr>')
    i_em_est = ideb_html.index('<tr><th scope="row">Ensino médio</th><td class="situacao">Estadual</td><td>4,9</td><td>—</td><td>5,1</td><td>5,4</td></tr>')
    assert i_ai_mun < i_ai_pub < i_em_est
    # Painel Fonte e método com Censo Escolar, Ideb, data da coleta, marcas oficiais e SHA-256.
    assert 'id="f-censo-escolar">Censo Escolar (INEP)</h3>' in html
    assert 'id="f-ideb">Ideb (INEP)</h3>' in html
    quando = site.dia(coleta()["coletado_em"])
    # Os anos desta versão não dizem quando foram coletados, e a página não põe no lugar a data da execução.
    assert "<dt>Coleta</dt><dd>Arquivos do INEP modificados na origem até 08/07/2026. O ano já publicado não é mais atualizado aqui" in html
    assert f"<dt>Coleta</dt><dd>Planilhas do INEP modificadas na origem até 05/08/2026, coletadas em {quando}.</dd>" in html
    for marca in ("-", "ND", "ND*", "ND***"):
        assert f"<code>{marca}</code>" in html
    assert f'<code class="hash">2024{HASH_FONTE[4:]}</code>' in html
    assert f'<code class="hash">e1{HASH_FONTE[2:]}</code>' in html


def coleta_do_censo(dados):
    return re.search(r"<dt>Coleta</dt><dd>(.*?)</dd>", site_educacao.fonte(dados, {"coletado_em": "2027-01-10T06:00:00Z"}))[1]


def test_cada_ano_do_censo_diz_quando_foi_coletado_e_que_nao_e_mais_atualizado(tmp_path):
    pasta = educacao_sintetica(tmp_path / "edu", anos=(2023, 2024, 2025), coletado_em="2026-12-27T06:39:35Z")
    _editar_resumo(pasta, lambda r: r["anos"]["2024"].update(coletado_em="2027-01-03T06:00:00Z"))
    dados = site_educacao.carregar(pasta)
    assert dados.coletas == {"27/12/2026": [2023, 2025], "03/01/2027": [2024]}
    assert coleta_do_censo(dados) == ("Arquivos do INEP modificados na origem até 08/07/2026, coletados em 27/12/2026 (2023, 2025); em 03/01/2027 (2024). "
                                      "O ano já publicado não é mais atualizado aqui, e o INEP pode mostrar outro número.")
    # A data da versão mantida é a do Ideb, e só vale para o ano que não diz a dele.
    assert site_educacao.carregar(pasta, coletado_em="2027-01-05T06:00:00Z").coletas == dados.coletas
    assert "Planilhas do INEP modificadas na origem até 05/08/2026, coletadas em 10/01/2027." in site_educacao.fonte(dados, {"coletado_em": "2027-01-10T06:00:00Z"})


def test_ano_sem_a_data_da_coleta_usa_a_do_manifesto_e_nunca_a_da_execucao(tmp_path):
    pasta = educacao_sintetica(tmp_path / "edu", anos=(2024, 2025))
    assert "coletados em 27/12/2026 (2024, 2025). O ano já publicado" in coleta_do_censo(site_educacao.carregar(pasta, coletado_em="2026-12-27T06:39:35Z"))
    sem_data = site_educacao.carregar(pasta)
    assert sem_data.coletas == {} and "coletados" not in coleta_do_censo(sem_data)


def test_nome_do_zip_de_ano_publicado_pode_mudar_no_catalogo(tmp_path):
    """O INEP trocou o esquema ou o endereço do arquivo: o do ano congelado continua sendo o de quando ele foi baixado."""
    pasta = educacao_sintetica(tmp_path / "edu", anos=(2024, 2025), coletado_em="2026-12-27T06:39:35Z")
    regras = site_educacao._carregar_yaml(site_educacao.CATALOGO)
    _editar_resumo(pasta, lambda r: r.update(tabelas=regras["tabelas"]))
    site_educacao.conferir_mantida(pasta)                 # o de 2025 aqui é microdados_censo_escolar_2025.zip, sem o "_" do catálogo
    _editar_resumo(pasta, lambda r: r["fontes"].update({"divulgacao_x.zip": r["fontes"].pop("divulgacao_ensino_medio_municipios_2025.zip")}))
    with pytest.raises(site_educacao.ErroEducacao, match="não lista mais divulgacao_x.zip"):
        site_educacao.conferir_mantida(pasta)


def _editar_resumo(pasta, mudar):
    caminho = pasta / "educacao.json"
    resumo = json.loads(caminho.read_text(encoding="utf-8"))
    mudar(resumo)
    caminho.write_text(json.dumps(resumo, ensure_ascii=False), encoding="utf-8")


def test_privacidade_celulas_ocultas_uniformes_e_sem_intervalo_nem_motivo(com_educacao):
    saida, _, _ = com_educacao
    santos = ler(saida, "municipio/3548500/index.html")
    assert '<td class="oculto">oculto</td>' in santos
    # Federal de Santos tem docentes oculto e EJA oculto em 2024.
    assert '<tr><th scope="row">Federal</th><td>1</td><td>500</td><td class="oculto">oculto</td><td>15</td></tr>' in santos
    assert '<tr><th scope="row">Federal</th><td>0</td><td>0</td><td>0</td><td>450</td><td class="oculto">oculto</td></tr>' in santos
    for pagina in saida.rglob("*.html"):
        texto = pagina.read_text(encoding="utf-8")
        for proibido in ("contagem_pequena", "complementar", "primaria", "primária", "fora_das_etapas"):
            assert proibido not in texto.lower(), (pagina, proibido)
        assert not re.search(r"&lt;\s*5|<\s*5\b|menos de 5", texto), pagina


def test_semantica_zero_no_censo_traco_no_ideb_e_municipio_sem_escolas(com_educacao):
    saida, _, _ = com_educacao
    # Herval (SC): escola paralisada em privada (tudo 0), sem escolas nos anos anteriores (2019-2023), Ideb com None -> —.
    herval = _secao_educacao(ler(saida, "municipio/4206504/index.html"))
    assert '<tr><th scope="row">Privada</th><td>0</td><td>0</td><td>0</td><td>0</td></tr>' in herval
    assert '<tr><th scope="row">Privada</th><td>0</td><td>0</td><td>0</td><td>0</td><td>0</td></tr>' in herval
    assert '<tr><th scope="row">Municipal</th><td>5</td><td class="oculto">oculto</td><td>30</td><td>18</td></tr>' in herval
    assert "Sem escolas registradas no Censo Escolar em 2023." in herval
    ideb_herval = herval.split("<h3>Ideb observado</h3>")[1]
    assert '<tr><th scope="row">Anos finais</th><td class="situacao">Municipal</td><td>—</td><td>5,2</td><td>—</td><td>5,8</td></tr>' in ideb_herval
    assert "oculto" not in ideb_herval
    assert "<td>0</td>" not in ideb_herval

    # Boa Esperança do Norte (5101837): sem escolas em nenhum ano e sem Ideb.
    boa = _secao_educacao(ler(saida, "municipio/5101837/index.html"))
    assert "Sem escolas registradas no Censo Escolar nos anos coletados." in boa
    assert "Sem Ideb registrado para Boa Esperança do Norte nas edições coletadas." in boa
    assert "<table" not in boa


def test_nao_publicado_e_escape_xss(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)
    motivo_xss = 'critério: <script>alert("xss")</script> & limite "5%"'
    edu = educacao_sintetica(
        tmp_path / "edu",
        anos=(2023, 2024),
        nao_publicados={2024: {"censo_mun_rede_etapa": motivo_xss}},
    )
    dados_coleta = copy.deepcopy(coleta())
    dados_coleta["municipios"][1]["nome"] = 'Herval <script>alert("m")</script> & "Teste"'
    saida = tmp_path / "site"
    site.construir(dados_coleta, catalogo.carregar(), saida, execucao="local", educacao_local=edu)

    html = ler(saida, "municipio/4206504/index.html")
    assert '<script>alert("xss")</script>' not in html
    assert '<script>alert("m")</script>' not in html
    assert "não publicado em 2024, porque critério: &lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt; &amp; limite &quot;5%&quot;." in html
    assert "Herval &lt;script&gt;alert(&quot;m&quot;)&lt;/script&gt; &amp; &quot;Teste&quot;" in html
    # Tabela mãe (censo_mun_rede) segue publicada normalmente em 2024.
    assert '<tr><th scope="row">Municipal</th><td>5</td><td class="oculto">oculto</td><td>30</td><td>18</td></tr>' in html
    # Motivo também escapado em Fonte e método.
    assert "<li>2024, matrículas por município, rede e etapa: critério: &lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt; &amp; limite &quot;5%&quot;.</li>" in html


def test_ambas_tabelas_reprovadas_no_ano_nao_viram_zero(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)
    edu = educacao_sintetica(
        tmp_path / "edu",
        anos=(2024,),
        nao_publicados={2024: {
            "censo_mun_rede": "docentes: 6,0% do total oculto (limite: 5%)",
            "censo_mun_rede_etapa": "depende de censo_mun_rede, que não passou no critério",
        }},
    )
    saida = tmp_path / "site"
    site.construir(coleta(), catalogo.carregar(), saida, execucao="local", educacao_local=edu)
    secao = _secao_educacao(ler(saida, "municipio/3548500/index.html"))
    assert "não publicado em 2024, porque docentes: 6,0% do total oculto (limite: 5%)." in secao
    assert "não publicado em 2024, porque depende de censo_mun_rede, que não passou no critério." in secao
    assert "Sem escolas registradas" not in secao
    assert "<td>0</td>" not in secao
    # Com apenas 1 ano coletado, não cria <details> vazio de anos anteriores.
    assert '<details class="detalhe">' not in secao


def test_carregar_recusa_manifesto_invalido_ou_faltando(tmp_path):
    # Falta educacao.json
    with pytest.raises(site_educacao.ErroEducacao, match="falta educacao.json"):
        site_educacao.carregar(tmp_path / "vazia")

    # JSON inválido
    p_inv = tmp_path / "json_invalido"
    p_inv.mkdir()
    (p_inv / "educacao.json").write_text("{invalido", encoding="utf-8")
    with pytest.raises(site_educacao.ErroEducacao, match="JSON inválido"):
        site_educacao.carregar(p_inv)

    # publicavel False no topo
    p_np = educacao_sintetica(tmp_path / "nao_pub", anos=(2024,), publicavel=False)
    with pytest.raises(site_educacao.ErroEducacao, match="publicáveis"):
        site_educacao.carregar(p_np)

    # publicavel False em um ano
    p_ano = educacao_sintetica(tmp_path / "ano_np", anos=(2024,), publicavel=True, publicavel_ano={2024: False})
    with pytest.raises(site_educacao.ErroEducacao, match="2024 não é publicável"):
        site_educacao.carregar(p_ano)

    # supressao.k diverge de educacao.yaml
    p_k = educacao_sintetica(tmp_path / "k_errado", anos=(2024,), k=3)
    with pytest.raises(site_educacao.ErroEducacao, match=r"supressao\.k diverge"):
        site_educacao.carregar(p_k)


def test_carregar_recusa_parquet_ausente_corrompido_ou_extra(tmp_path):
    # Parquet ausente
    p_falta = educacao_sintetica(tmp_path / "falta", anos=(2024,))
    (p_falta / "ano=2024" / "censo_mun_rede.parquet").unlink()
    with pytest.raises(site_educacao.ErroEducacao, match="falta o arquivo declarado"):
        site_educacao.carregar(p_falta)

    # SHA-256 não bate (mesmo tamanho, conteúdo alterado)
    p_sha = educacao_sintetica(tmp_path / "sha", anos=(2024,))
    alvo = p_sha / "ideb.parquet"
    original = bytearray(alvo.read_bytes())
    original[0] ^= 0xFF
    alvo.write_bytes(bytes(original))
    with pytest.raises(site_educacao.ErroEducacao, match="SHA-256"):
        site_educacao.carregar(p_sha)

    # Tamanho não bate
    p_tam = educacao_sintetica(tmp_path / "tam", anos=(2024,))
    (p_tam / "ideb.parquet").write_bytes((p_tam / "ideb.parquet").read_bytes() + b"x")
    with pytest.raises(site_educacao.ErroEducacao, match="bytes"):
        site_educacao.carregar(p_tam)

    # Arquivo parquet extra fora do manifesto
    p_extra = educacao_sintetica(tmp_path / "extra", anos=(2024,))
    (p_extra / "intruso.parquet").write_bytes(b"PAR1")
    with pytest.raises(site_educacao.ErroEducacao, match="fora de educacao.json"):
        site_educacao.carregar(p_extra)


@pytest.mark.parametrize("campo,valor", [
    ("matriculas", 1),
    ("matriculas", 4),
    ("docentes", 2),
    ("etapa_infantil", 3),
])
def test_carregar_recusa_contagem_de_pessoas_entre_1_e_k_menos_1(tmp_path, campo, valor):
    linhas = copy.deepcopy(_linhas_padrao(2024))
    if campo == "etapa_infantil":
        linhas[0]["etapas"]["infantil"] = valor
    else:
        linhas[0][campo] = valor
    pasta = educacao_sintetica(tmp_path / f"vaza_{campo}_{valor}", anos=(2024,), linhas_por_ano={2024: linhas})
    with pytest.raises(site_educacao.ErroEducacao, match="abaixo do limite k=5"):
        site_educacao.carregar(pasta)


def test_carregar_recusa_ideb_invalido(tmp_path):
    pasta = educacao_sintetica(
        tmp_path / "ideb_nan", anos=(2024,),
        linhas_ideb=[("3548500", "SP", "anos_iniciais", "municipal", 2025, float("nan"))],
    )
    with pytest.raises(site_educacao.ErroEducacao, match="fora da escala"):
        site_educacao.carregar(pasta)


@pytest.mark.parametrize("variavel", ["GITHUB_ACTIONS", "CI"])
def test_opcao_local_para_no_ci_sem_criar_saida_nem_tocar_catalogo(tmp_path, monkeypatch, variavel):
    antes = hashlib.sha256((RAIZ / "catalogo" / "catalogo.yaml").read_bytes()).hexdigest()
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv(variavel, "true")
    edu = educacao_sintetica(tmp_path / "edu", anos=(2024,))
    saida = tmp_path / "site"
    with pytest.raises(site.ErroBuildLocal, match="--educacao-local"):
        site.construir(coleta(), catalogo.carregar(), saida, educacao_local=edu)
    assert not saida.exists()
    assert hashlib.sha256((RAIZ / "catalogo" / "catalogo.yaml").read_bytes()).hexdigest() == antes


def test_nenhum_workflow_usa_educacao_local():
    for workflow in (RAIZ / ".github" / "workflows").glob("*.yml"):
        assert "--educacao-local" not in workflow.read_text(encoding="utf-8"), workflow.name


def test_reprodutibilidade_byte_a_byte_e_limite_100_kb(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)
    edu = educacao_sintetica(tmp_path / "edu")
    cat = catalogo.carregar()
    s1, s2 = tmp_path / "s1", tmp_path / "s2"
    v1 = site.construir(coleta(), cat, s1, execucao="local", educacao_local=edu)
    v2 = site.construir(coleta(), cat, s2, execucao="local", educacao_local=edu)
    assert v1 == v2
    assert v1["tamanho"]["maior_pagina_bytes"] <= 100_000
    arqs1 = sorted(p.relative_to(s1).as_posix() for p in s1.rglob("*") if p.is_file())
    arqs2 = sorted(p.relative_to(s2).as_posix() for p in s2.rglob("*") if p.is_file())
    assert arqs1 == arqs2
    for rel in arqs1:
        assert (s1 / rel).read_bytes() == (s2 / rel).read_bytes(), rel


def test_cli_repassa_educacao_local_e_nao_altera_sitemap(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)
    pasta_coleta = tmp_path / "coleta"
    pasta_coleta.mkdir()
    (pasta_coleta / "ibge.json").write_text(json.dumps(coleta(), ensure_ascii=False), encoding="utf-8")
    edu = educacao_sintetica(tmp_path / "edu", anos=(2023, 2024))
    sem, com = tmp_path / "sem", tmp_path / "com"
    assert cli.main(["construir", "--coleta", str(pasta_coleta), "--saida", str(sem)]) == 0
    assert cli.main(["construir", "--coleta", str(pasta_coleta), "--saida", str(com), "--educacao-local", str(edu)]) == 0
    assert (com / "sitemap.xml").read_bytes() == (sem / "sitemap.xml").read_bytes()
    assert '<h2 id="educacao">Educação</h2>' in ler(com, "municipio/3548500/index.html")
    assert "Educação" not in ler(sem, "municipio/3548500/index.html")


def test_educacao_publicada_atualiza_sitemap_quando_mais_recente_que_ibge(tmp_path, monkeypatch):
    from pipeline import educacao_no_ar
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)
    edu = educacao_sintetica(tmp_path / "edu", anos=(2024,))
    resumo_path = edu / "educacao.json"
    resumo = json.loads(resumo_path.read_text(encoding="utf-8"))
    resumo["fontes"]["microdados_censo_escolar_2024.zip"]["last_modified"] = "Fri, 15 Jan 2027 12:00:00 GMT"
    resumo_path.write_text(json.dumps(resumo, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")

    regras_orig = educacao_no_ar.carregar_regras()
    regras_ligadas = copy.deepcopy(regras_orig)
    regras_ligadas["publicacao"]["site"] = True
    monkeypatch.setattr(educacao_no_ar, "carregar_regras", lambda caminho=None: regras_ligadas)

    sem, local, pub = tmp_path / "sem", tmp_path / "local", tmp_path / "pub"
    cat = catalogo.carregar()
    site.construir(coleta(), cat, sem, execucao="1")
    site.construir(coleta(), cat, local, execucao="1", educacao_local=edu)
    site.construir(coleta(), cat, pub, execucao="1", educacao=edu)

    # Local mantém sitemap intacto; publicação atualiza lastmod e dateModified quando a educação é mais recente.
    assert (local / "sitemap.xml").read_bytes() == (sem / "sitemap.xml").read_bytes()
    assert "2027-01-15T12:00:00Z" not in ler(sem, "sitemap.xml")
    assert "<lastmod>2027-01-15T12:00:00Z</lastmod>" in ler(pub, "sitemap.xml")
    assert '"dateModified":"2027-01-15T12:00:00Z"' in ler(pub, "municipio/3548500/index.html").replace(" ", "")
