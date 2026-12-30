"""Escolas da rede municipal na página de consulta (pipeline/site_escolas.py): a ficha única, que aponta para o Parquet de cada ano já
publicado, e o que ela acrescenta ao catálogo embutido, ao JSON-LD e ao sitemap. Tudo sintético e sem rede."""
import hashlib
import json
from pathlib import Path

import pytest
from conftest import catalogo_com_chave
from test_consulta import coleta_da_consulta, embutido, rodar_no_node
from test_educacao_no_ar import arquivos
from test_site import coleta, jsonld, lastmods, ler
from test_site_educacao import ETAPAS, educacao_sintetica

from pipeline import buscadores, catalogo, educacao_no_ar, projeto, site, site_consulta, site_educacao, site_escolas

pytestmark = pytest.mark.usefixtures("desligadas")

METRICA, FICHA, PASTA = "escolas_municipais", "dados/consulta/escolas_municipais_por_ano.json", "dados/educacao"
SANTOS, HERVAL, BOA = "3548500", "4206504", "5101837"
# Números de pessoas que não aparecem por acaso em outro lugar.
MATRICULAS, DOCENTES = 987654321, 876543219


def linha(codigo, uf, rede, escolas):
    return {"codigo": codigo, "uf": uf, "rede": rede, "escolas": escolas, "matriculas": MATRICULAS, "docentes": DOCENTES, "turmas": 3,
            "etapas": dict.fromkeys(ETAPAS, MATRICULAS)}


def montar(saida, **opcoes):
    """A educação já na pasta do site, e o que as páginas leram dela."""
    return site_educacao.carregar(educacao_sintetica(saida / PASTA, **opcoes))


def gravar(saida, dados):
    return site_escolas.gravar(dados, coleta()["municipios"], saida, PASTA)


def ler_ficha(saida):
    return json.loads((saida / FICHA).read_text(encoding="utf-8"))


def editar_resumo(pasta, mudar):
    caminho = pasta / "educacao.json"
    resumo = json.loads(caminho.read_text(encoding="utf-8"))
    mudar(resumo)
    caminho.write_text(json.dumps(resumo), encoding="utf-8")


@pytest.fixture
def ligada(tmp_path, monkeypatch, desligadas):
    monkeypatch.setattr(educacao_no_ar, "CATALOGO", catalogo_com_chave("educacao.yaml", True, tmp_path))


@pytest.fixture(scope="module")
def publicado(tmp_path_factory, desligadas):
    """O site com a educação de 2023 e 2024 publicada: a pasta dele e a das tabelas."""
    pasta = tmp_path_factory.mktemp("escolas")
    dados, cat = coleta_da_consulta()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(educacao_no_ar, "CATALOGO", catalogo_com_chave("educacao.yaml", True, pasta))
        edu = educacao_sintetica(pasta / "edu", anos=(2023, 2024), coletado_em="2026-12-27T06:39:35Z")
        site.construir(dados, cat, pasta / "site", execucao="1", construtor=True, educacao=edu)
    return pasta / "site", edu


# --- A ficha ----------------------------------------------------------------------------------------------------


def test_ficha_aponta_para_cada_parquet_publicado_sem_derivar_nem_tocar_na_base(publicado):
    pasta, edu = publicado
    ficha = ler_ficha(pasta)
    assert arquivos(pasta / PASTA) == arquivos(edu)
    assert [n for n in arquivos(pasta) if n.startswith("dados/consulta/")] == [FICHA]
    assert "arquivo" not in ficha and list(ficha["anos"]) == ["2023", "2024"]
    assert (ficha["metrica"], ficha["rotulo"], ficha["unidade"]) == (METRICA, "Escolas com matrícula na rede municipal", "escolas")
    assert (ficha["coluna"], ficha["filtro"]) == ("escolas", {"rede": "municipal"})
    for ano, item in ficha["anos"].items():
        bruto = (pasta / item["arquivo"]).read_bytes()
        assert item["arquivo"] == f"{PASTA}/ano={ano}/censo_mun_rede.parquet"
        assert (item["parquet_bytes"], item["parquet_sha256"]) == (len(bruto), hashlib.sha256(bruto).hexdigest())
        # A origem é a do .zip daquele ano, e não se confunde com o Parquet.
        assert item["url"].endswith(f"_{ano}.zip") and item["bytes"] == 25_000_000 + int(ano) and item["sha256"].startswith(ano)
        assert (item["coletado_em"], item["valores_desde"]) == ("2026-12-27T06:39:35Z", "2026-07-08T12:22:27Z")
    assert ficha["sem_dado"] == {"anos": [], "ressalva": None} and ficha["fonte"]["licenca"] is None
    assert b"\r" not in (pasta / FICHA).read_bytes()


def test_zero_rede_ausente_municipio_ausente_e_fora_da_dtb_sao_coisas_diferentes(tmp_path):
    linhas = [linha(SANTOS, "SP", "estadual", 9), linha(HERVAL, "SC", "municipal", 0), linha("3599999", "SP", "municipal", 4)]
    gravar(tmp_path, montar(tmp_path, anos=(2024,), linhas_por_ano={2024: linhas}))
    item = ler_ficha(tmp_path)["anos"]["2024"]
    assert (item["linhas"], item["municipios_com_valor"], item["municipios_sem_valor"], item["zeros"]) == (3, 1, 2, 1)
    assert (item["sem_rede_municipal"], item["ausentes"], item["fora_da_dtb"]) == ([SANTOS], [BOA], ["3599999"])


def test_nenhum_numero_de_pessoas_sai_na_ficha_nem_no_que_vai_para_a_pagina(tmp_path):
    grupo = gravar(tmp_path, montar(tmp_path, anos=(2024,), linhas_por_ano={2024: [linha(SANTOS, "SP", "municipal", 80)]}))
    for texto in ((tmp_path / FICHA).read_text(encoding="utf-8"), json.dumps(grupo, ensure_ascii=False)):
        assert str(MATRICULAS) not in texto and str(DOCENTES) not in texto
    assert not {"matriculas", "docentes", "turmas"} & {*site_escolas.COLUNAS_LIDAS, *ler_ficha(tmp_path)["colunas"]}


def test_ano_retido_e_lacuna_ficam_sem_numero_e_com_motivos_diferentes(tmp_path):
    dados = montar(tmp_path, anos=(2019, 2021, 2022), nao_publicados={2021: {"censo_mun_rede": "motivo interno"}})
    grupo, ficha = gravar(tmp_path, dados), ler_ficha(tmp_path)
    assert 2021 in dados.anos_censo and list(ficha["anos"]) == ["2019", "2022"]
    assert (ficha["nao_publicados"], ficha["lacunas"], ficha["sem_dado"]["anos"]) == ([2021], [2020], [2020, 2021])
    ressalva = ficha["sem_dado"]["ressalva"]
    assert "Censo Escolar de 2021 não passou" in ressalva and "Censo Escolar de 2020 não está" in ressalva and "não é zero" in ressalva
    assert "motivo interno" not in json.dumps(ficha, ensure_ascii=False)
    (cruzamento,) = grupo["cruzamentos_da_origem"]
    assert cruzamento["anos"] == {"primeiro": 2019, "sem_dado": [2020, 2021], "nao_publicados": [2021], "lacunas": [2020],
                                  "sem_dado_ressalva": ressalva}


def test_retidos_nas_pontas_ficam_no_catalogo_fora_dos_anos_publicados(tmp_path):
    retida = {"censo_mun_rede": "retida"}
    grupo = gravar(tmp_path, montar(tmp_path, anos=(2021, 2022, 2023, 2024), nao_publicados=dict.fromkeys((2021, 2023, 2024), retida)))
    ficha, (cruzamento,) = ler_ficha(tmp_path), grupo["cruzamentos_da_origem"]
    assert list(ficha["anos"]) == ["2022"] and cruzamento["anos"]["primeiro"] == 2022
    for anos in (ficha, cruzamento["anos"]):
        assert (anos["nao_publicados"], anos["lacunas"]) == ([2021, 2023, 2024], [])
    assert cruzamento["anos"]["sem_dado"] == [2021, 2023, 2024]


def test_so_a_tabela_por_etapa_retida_nao_tira_o_ano(tmp_path):
    gravar(tmp_path, montar(tmp_path, anos=(2023, 2024), nao_publicados={2024: {"censo_mun_rede_etapa": "retida"}}))
    ficha = ler_ficha(tmp_path)
    assert list(ficha["anos"]) == ["2023", "2024"] and ficha["nao_publicados"] == []


def test_todos_os_anos_retidos_omitem_a_metrica(tmp_path, ligada):
    dados, cat = coleta_da_consulta()
    edu = educacao_sintetica(tmp_path / "edu", anos=(2023, 2024), nao_publicados={a: {"censo_mun_rede": "retida"} for a in (2023, 2024)})
    site.construir(dados, cat, tmp_path / "site", execucao="1", construtor=True, educacao=edu)
    assert not (tmp_path / "site" / FICHA).exists() and METRICA not in embutido(tmp_path / "site")["metricas"]
    assert "Inep" not in jsonld(ler(tmp_path / "site", "consulta/index.html"))["description"]


def test_versao_sem_datas_nao_ganha_datas_inventadas(tmp_path):
    dados = montar(tmp_path, anos=(2024,))
    dados.fontes["microdados_censo_escolar_2024.zip"].pop("last_modified")
    grupo = gravar(tmp_path, dados)
    assert not {"coletado_em", "valores_desde"} & ler_ficha(tmp_path)["anos"]["2024"].keys()
    # Sem data nenhuma, o ano não entra na conta da última mudança.
    assert site_consulta.alterado_em(coleta(), escolas=grupo) == site_consulta.alterado_em(coleta())


# --- O que não confere para o build -----------------------------------------------------------------------------


@pytest.mark.parametrize("linhas, mensagem", [
    ([linha(SANTOS, "RJ", "municipal", 80)], "com a UF 'RJ'"),
    ([linha("3599999", "SC", "municipal", 1)], "com a UF 'SC'"),
    ([linha("9900001", "SP", "municipal", 1)], "código de município inválido"),
    ([linha("354850", "SP", "municipal", 1)], "código de município inválido"),
])
def test_codigo_ou_uf_errados_param_o_build(linhas, mensagem, tmp_path):
    dados = montar(tmp_path, anos=(2024,), linhas_por_ano={2024: linhas})
    with pytest.raises(site_educacao.ErroEducacao, match=mensagem):
        gravar(tmp_path, dados)
    assert not (tmp_path / FICHA).exists()


def test_arquivo_trocado_depois_de_lido_para(tmp_path):
    dados = montar(tmp_path, anos=(2023, 2024))
    destino = tmp_path / PASTA / "ano=2024/censo_mun_rede.parquet"
    destino.write_bytes((tmp_path / PASTA / "ano=2023/censo_mun_rede.parquet").read_bytes())
    with pytest.raises(site_educacao.ErroEducacao, match="o arquivo no site não é o que educacao.json descreve"):
        gravar(tmp_path, dados)


def test_duas_edicoes_nao_se_misturam(tmp_path):
    dados = montar(tmp_path / "uma", anos=(2024,))
    montar(tmp_path / "outra", anos=(2024,), linhas_por_ano={2024: [linha(SANTOS, "SP", "municipal", 81)]})
    with pytest.raises(site_educacao.ErroEducacao, match="a versão no site não é a que as páginas mostram"):
        gravar(tmp_path / "outra", dados)


def test_numero_diferente_do_que_as_paginas_mostram_para(tmp_path):
    dados = montar(tmp_path, anos=(2024,))
    dados.censo_rede[SANTOS][2024]["municipal"] = (81, *dados.censo_rede[SANTOS][2024]["municipal"][1:])
    with pytest.raises(site_educacao.ErroEducacao, match="diverge do que as páginas de município mostram"):
        gravar(tmp_path, dados)


@pytest.mark.parametrize("mudar, mensagem", [
    (lambda f: f.pop("microdados_censo_escolar_2024.zip"), "0 fontes do Censo Escolar de 2024"),
    (lambda f: f.update(outra=dict(f["microdados_censo_escolar_2024.zip"])), "2 fontes do Censo Escolar de 2024"),
    (lambda f: f["microdados_censo_escolar_2024.zip"].pop("url"), "sem endereço, tamanho ou SHA-256"),
    (lambda f: f["microdados_censo_escolar_2024.zip"].pop("sha256"), "sem endereço, tamanho ou SHA-256"),
])
def test_ano_sem_fonte_certa_para(mudar, mensagem, tmp_path):
    dados = montar(tmp_path, anos=(2024,))
    mudar(dados.fontes)
    with pytest.raises(site_educacao.ErroEducacao, match=mensagem):
        gravar(tmp_path, dados)


ZIP = "https://download.inep.gov.br/dados_abertos/microdados_censo_escolar_"


@pytest.mark.parametrize("campo, valor", [
    ("url", f"{ZIP}2023.zip"),
    ("url", f"{ZIP}2024_.zip"),
    ("url", f"{ZIP}2024.zip?v=2"),
    ("url", f"{ZIP}2024.zip\n"),
    ("url", f"{ZIP}2024.zip".replace("https:", "http:")),
    ("url", f"{ZIP}2024.zip".replace("gov.br", "gov.br.exemplo.net")),
    ("url", f"{ZIP}2024.zip".replace("dados_abertos/", "")),
    ("url", [f"{ZIP}2024.zip"]),
    ("sha256", "A" * 64),
    ("sha256", "a" * 63),
    ("sha256", "a" * 64 + "\n"),
    ("sha256", "g" * 64),
    ("bytes", 0),
    ("bytes", -1),
    ("bytes", True),
    ("bytes", 25_000_000.0),
])
def test_origem_do_ano_invalida_para(campo, valor, tmp_path):
    dados = montar(tmp_path, anos=(2024,))
    dados.fontes["microdados_censo_escolar_2024.zip"][campo] = valor
    with pytest.raises(site_educacao.ErroEducacao, match="Censo Escolar de 2024 está sem endereço, tamanho ou SHA-256"):
        gravar(tmp_path, dados)
    assert not (tmp_path / FICHA).exists()


@pytest.mark.parametrize("nome", ["2025.zip", "2025_.zip"])
def test_as_duas_edicoes_de_2025_sao_aceitas(nome, tmp_path):
    dados = montar(tmp_path, anos=(2024, 2025))
    dados.fontes["microdados_censo_escolar_2025.zip"]["url"] = ZIP + nome
    gravar(tmp_path, dados)
    assert [i["url"] for i in ler_ficha(tmp_path)["anos"].values()] == [f"{ZIP}2024.zip", ZIP + nome]


# --- A página, os buscadores e o sitemap ------------------------------------------------------------------------


def test_catalogo_embutido_ganha_a_metrica_do_inep(publicado):
    cat = embutido(publicado[0])
    metrica = cat["metricas"][METRICA]
    assert (metrica["rotulo"], metrica["unidade"], metrica["base"]) == ("Escolas com matrícula na rede municipal", "escolas", "inep_censo_escolar")
    assert metrica["fonte"]["orgao"] == cat["bases"]["inep_censo_escolar"]["orgao"] != "IBGE"
    (cruzamento,) = [c for c in cat["cruzamentos_da_origem"] if METRICA in c["metricas"]]
    assert (cruzamento["id"], cruzamento["ficha"], cruzamento["rede"]) == ("inep_escolas_municipais_ano", FICHA, "municipal")
    assert "arquivo" not in cruzamento and cruzamento["anos"] == {"primeiro": 2023}


def test_descricao_e_dados_estruturados_atribuem_as_escolas_ao_inep(publicado):
    html = ler(publicado[0], "consulta/index.html")
    dado = jsonld(html)
    buscadores.validar(dado, projeto.SITE + "consulta/")
    assert dado["description"].startswith("População estimada pelo IBGE e escolas com matrícula na rede municipal pelo Inep, por município e ano")
    partes = [p for p in dado["hasPart"] if p["name"].startswith("Escolas com matrícula na rede municipal")]
    assert [p["temporalCoverage"] for p in partes] == ["2023", "2024"]
    for parte in partes:
        assert parte["creator"]["name"] != "IBGE" and parte["license"] == site_escolas.LICENCA
        assert parte["isBasedOn"] == parte["distribution"]["contentUrl"] and parte["isBasedOn"].endswith(f"_{parte['temporalCoverage']}.zip")
    enderecos = {d["contentUrl"].removeprefix(projeto.SITE) for d in dado["distribution"]}
    assert {FICHA, *(f"{PASTA}/ano={a}/censo_mun_rede.parquet" for a in (2023, 2024))} <= enderecos
    assert all((publicado[0] / e).is_file() for e in enderecos)


def test_da_ficha_a_tela_no_node(publicado):
    """A ficha, o modelo, a tela, o CSV e o PNG com dados em memória, e os Parquets do site construído com o leitor da página."""
    rodar_no_node(Path(__file__).with_name("consulta-escolas.test.cjs"), publicado[0])


def test_sitemap_da_consulta_segue_a_mudanca_na_origem(tmp_path, ligada):
    dados, cat = coleta_da_consulta()
    edu = educacao_sintetica(tmp_path / "edu", anos=(2024,))
    editar_resumo(edu, lambda r: r["fontes"]["microdados_censo_escolar_2024.zip"].update(last_modified="Wed, 30 Dec 2026 10:00:00 GMT"))
    site.construir(dados, cat, tmp_path / "site", execucao="1", construtor=True, educacao=edu)
    assert lastmods(tmp_path / "site")[projeto.SITE + "consulta/"] == "2026-12-30T10:00:00Z"
    assert jsonld(ler(tmp_path / "site", "consulta/index.html"))["dateModified"] == "2026-12-30T10:00:00Z"


# --- Quando a métrica entra -------------------------------------------------------------------------------------


def test_versao_mantida_da_a_mesma_ficha(publicado, tmp_path, ligada):
    antes, _ = publicado
    mantidos, da_base = tmp_path / "mantidos", {f"{PASTA}/{n}": d for n, d in arquivos(antes / PASTA).items()}
    for nome, corpo in da_base.items():
        (mantidos / nome).parent.mkdir(parents=True, exist_ok=True)
        (mantidos / nome).write_bytes(corpo)
    registro = {"situacao": "mantida", "coletado_em": "2026-12-27T06:39:35Z", "execucao": "1",
                "arquivos": {n: {"sha256": hashlib.sha256(d).hexdigest(), "bytes": len(d)} for n, d in da_base.items()}}
    (mantidos / "mantidas.json").write_text(json.dumps({"consultado_em": "2026-12-29T06:00:00Z", "bases": {educacao_no_ar.BASE: registro}}),
                                            encoding="utf-8")
    dados, cat = coleta_da_consulta()
    falha = {"erro": "ErroDeRede", "motivo": "o servidor não respondeu", "etapa": "coleta", "em": "2026-12-29T06:00:00Z"}
    site.construir(dados, cat, tmp_path / "site", execucao="2", construtor=True, reprovadas={educacao_no_ar.BASE: falha}, mantidos=mantidos)
    assert arquivos(tmp_path / "site" / PASTA) == arquivos(antes / PASTA)
    assert (tmp_path / "site" / FICHA).read_bytes() == (antes / FICHA).read_bytes()
    assert embutido(tmp_path / "site") == embutido(antes)


def test_ensaio_local_construtor_desligado_e_site_sem_educacao_ficam_sem_a_metrica(tmp_path, ligada, monkeypatch):
    for variavel in ("GITHUB_ACTIONS", "CI"):
        monkeypatch.delenv(variavel, raising=False)
    dados, cat = coleta_da_consulta()
    edu = educacao_sintetica(tmp_path / "edu", anos=(2024,))
    casos = {"sem": {"construtor": True}, "local": {"construtor": True, "educacao_local": edu}, "desligado": {"construtor": False, "educacao": edu}}
    for nome, opcoes in casos.items():
        site.construir(dados, cat, tmp_path / nome, execucao="1", **opcoes)
        assert not (tmp_path / nome / FICHA).exists(), nome
    assert not (tmp_path / "desligado" / "consulta").exists()
    # O ensaio local não muda nada na consulta.
    assert ler(tmp_path / "local", "consulta/index.html") == ler(tmp_path / "sem", "consulta/index.html")
    assert METRICA not in embutido(tmp_path / "sem")["metricas"]


def test_chamada_antiga_da_pagina_continua_valendo():
    html = site_consulta.pagina(catalogo.carregar(), coleta())
    assert METRICA not in html and jsonld(html)["description"].startswith("População estimada pelo IBGE, por município e ano")
