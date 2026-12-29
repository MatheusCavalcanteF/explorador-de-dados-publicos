"""A publicação da agropecuária, e ela como base isolada: se a coleta reprova, o resto do site é
publicado, ela fica com a versão que está no ar, e a execução termina vermelha.

As execuções seguem o próprio publicar.yml, com o executor de test_educacao_isolada.py: os passos são lidos dele, com as
condições e os comandos. O IBGE e o site no ar são falsos. Aqui as bases partem todas desligadas, em cópias do catálogo, e os testes ligam
as que usam. Sem rede e sem requirements-sih.txt.
"""
import copy
import functools
import json
import re
import shutil
import types
from pathlib import Path

import pytest
import test_agropecuaria as pequena
import yaml
from conftest import resposta
from test_educacao_isolada import DECISOES, FIM, SEMANA_SEGUINTE, Publicar, copia_do_catalogo, passos_do
from test_isoladas import REPROVACAO, SERIE, SiteNoAr, arquivos, ler
from test_populacao_por_ano import coleta_com_serie
from test_site import coleta
from test_site_agropecuaria import agro_sintetica
from test_site_educacao import educacao_sintetica
from test_site_pib import Pagina, ligar, pib_sintetico

from pipeline import __main__ as cli
from pipeline import agropecuaria as agro
from pipeline import catalogo, educacao_no_ar, isoladas, pib, projeto, rede, site, site_agropecuaria

# Cada teste liga só a base de que precisa: todas partem desligadas, qualquer que seja a chave no repositório.
pytestmark = pytest.mark.usefixtures("desligadas")

RAIZ = Path(__file__).resolve().parent.parent
BASE, PASTA, RESUMO = "ibge_agropecuaria", "dados/agropecuaria/", "dados/agropecuaria/agropecuaria.json"
REGRAS = agro.carregar_regras()
OS_27 = sorted([RESUMO, *(f"{PASTA}{s}/{c}.parquet" for s, t in REGRAS["tabelas"].items() for c in t["categorias"])])
FICHAS_PPM = {f"dados/consulta/{nome}_por_ano.json" for nome in ("bovinos", "ovinos")}
SANTOS = "municipio/3548500/index.html"
COLETAR = agro.coletar
PASSO = "Agropecuária: coleta e contrato"
PERIODOS = f"{agro.V3}/5457/periodos"


# --- O IBGE de mentira ----------------------------------------------------------------------------------------


def fora_do_ar(url, **opcoes):
    raise rede.ErroDeRede(f"{url} não respondeu após 3 tentativas (HTTP 503)")


def recusa(url, **opcoes):
    """O que aconteceu com o runner em 23/12/2026."""
    return resposta(b"Forbidden", status=403)


def ano_novo(url, **opcoes):
    """O IBGE publicou 2026, e o catálogo ainda não o conhece."""
    assert url == PERIODOS
    return resposta([{"id": str(a), "modificacao": "23/10/2026"} for a in range(2013, 2027)])


def sem_data(url, **opcoes):
    assert url == PERIODOS
    return resposta([{"id": str(a), "modificacao": None} for a in range(2013, 2026)])


def demora(url, **opcoes):
    """Cada resposta chega certa, mas depois do prazo da coleta inteira."""
    demora.agora += agro.PRAZO_S
    return resposta([{"id": str(a), "modificacao": "23/10/2026"} for a in range(2013, 2026)])


demora.agora = 0
FALHAS = [
    (demora, "ErroDeRede", "a coleta passou do prazo de 20 min antes de https://servicodados.ibge.gov.br/api/v3/agregados/3939/periodos"),
    (fora_do_ar, "ErroDeRede", f"{PERIODOS} não respondeu após 3 tentativas (HTTP 503)"),
    (recusa, "ErroDeRede", f"HTTP 403 em {PERIODOS}: o servidor do IBGE recusou esta máquina"),
    (ano_novo, "ErroDeContrato", "Agropecuária municipal: a tabela 5457 já tem [2026], e o catálogo vai até 2025"),
    (sem_data, "ErroDeContrato", "Agropecuária municipal: a tabela 5457 tem data de modificação que não é dia/mês/ano"),
]


@pytest.fixture(autouse=True)
def fora_do_ci(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)


@pytest.fixture(scope="module")
def versao(tmp_path_factory):
    """O que a coleta grava quando passa."""
    return agro_sintetica(tmp_path_factory.mktemp("agro") / "agropecuaria")


def revisada(resumo):
    """Modificada na origem depois da coleta do IBGE que as outras páginas usam: é ela que manda na data de cada página."""
    resumo["tabelas"]["ppm"]["anos"]["2025"]["modificacao"] = "15/01/2027"
    resumo["coletado_em"] = "2027-01-17T01:00:00Z"


@pytest.fixture(scope="module")
def versao_nova(tmp_path_factory):
    return agro_sintetica(tmp_path_factory.mktemp("agro") / "agropecuaria", mudar=revisada)


@pytest.fixture
def ligada(tmp_path, monkeypatch):
    """O catálogo da agropecuária com publicacao.site: true, só para o teste."""
    ligar(tmp_path, monkeypatch, agro, "agropecuaria.yaml")


class Execucoes(Publicar):
    """O Publicar inteiro, do passo que consulta os catálogos até o site. `fonte` é None (a coleta passa e grava `versao`) ou o
    que o IBGE responde. A educação fica desligada, e por isso o INEP é de enfeite."""

    def __init__(self, raiz, monkeypatch, capsys, versao):
        self.raiz, self.mp, self.capsys, self.versao = raiz, monkeypatch, capsys, versao
        self.numero, self.no_ar_dir, self.manifesto_dir, self.cache = 0, raiz / "vazio", None, {}
        self.no_ar_dir.mkdir(parents=True)
        self.inep, self.consultar = types.SimpleNamespace(falhar=None, pedidos=[]), educacao_no_ar.consultar

    def __call__(self, fonte=None, **opcoes):
        def coletar(municipios, saida, cache, regras, prazo_s):
            shutil.copytree(self.versao, saida)
            return ler(Path(saida) / "agropecuaria.json")
        self.mp.setattr(agro, "coletar", functools.partial(COLETAR, pedir=fonte, relogio=lambda: demora.agora) if fonte else coletar)
        return super().__call__(**opcoes)

    def da_agropecuaria(self):
        return {n: d for n, d in self.site.items() if n.startswith(PASTA)}

    def pedidos_ao_site(self):
        return sorted(u.split("?manter=")[0].removeprefix(projeto.SITE) for u, _ in self.site_no_ar.pedidos)


@pytest.fixture
def publicar(tmp_path, monkeypatch, capsys, versao):
    return Execucoes(tmp_path / "execucoes", monkeypatch, capsys, versao)


def blocos(html):
    """A seção da agropecuária e o bloco dela em Fonte e método."""
    return re.findall(r'<section class="agropecuaria".*?</section>|<section class="fonte__bloco" aria-labelledby="f-agropecuaria">.*?</section>', html, re.S)


def sem_ela(execucao):
    return (not execucao.da_agropecuaria() and not blocos(execucao.pagina()) and "agropecuaria" not in json.loads(execucao.site["versao.json"])
            and FICHAS_PPM.isdisjoint(execucao.site) and b"ibge_agropecuaria" not in execucao.site["consulta/index.html"]
            and all(nome not in execucao.site["consulta/index.html"] for nome in (b'"bovinos"', b'"ovinos"')))


# --- Desligada: nada muda -------------------------------------------------------------------------------------


def test_ligada_no_repositorio():
    assert REGRAS["publicacao"] == {"site": True} and list(agro.isolada(REGRAS)) == [BASE]
    assert REGRAS["base"]["id"] == BASE and agro.pasta_no_site(REGRAS) + "/" == PASTA


def test_desligada_fica_fora_das_bases_isoladas():
    cat, regras = catalogo.carregar(), agro.carregar_regras()
    assert regras["publicacao"] == {"site": False} and agro.isolada(regras) == {} and isoladas.bases(cat) == cat["isoladas"]


def test_comando_publicacao_diz_o_que_o_catalogo_manda(ligada, capsys):
    assert agro.main(["publicacao"]) == 0 and capsys.readouterr().out == "publicar=true\n"


def test_desligada_o_publicar_nao_pede_nada_e_o_site_sai_igual(publicar, tmp_path):
    def proibido(url, **opcoes):
        raise AssertionError(f"pedido ao IBGE com a publicação desligada: {url}")
    e = publicar(proibido)
    assert e.rodaram == [*DECISOES, *FIM] and e.saidas["agropecuaria"] == {"publicar": "false"}
    assert (e.codigo, e.erros, list(e.registro), e.site_no_ar.pedidos, e.reprovadas()) == (0, [], ["ibge_pop_ano"], [], {})
    # Byte a byte, o que sai sem passo nenhum do Publicar.
    site.construir(coleta_com_serie()[0], catalogo.carregar(), tmp_path / "direto", execucao="1")
    assert e.site == arquivos(tmp_path / "direto") and sem_ela(e)


def test_isolar_e_recusado_com_a_publicacao_desligada(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(agro, "coletar", functools.partial(COLETAR, pedir=fora_do_ar))
    pasta = tmp_path / "coleta"
    pasta.mkdir()
    (pasta / "ibge.json").write_text(json.dumps(coleta()), encoding="utf-8")
    assert agro.main(["coletar", "--municipios", str(pasta / "ibge.json"), "--saida", str(tmp_path / "agro"), "--isolar", str(pasta)]) == 1
    assert "::error title=Agropecuária, ErroDeRegras::--isolar só vale com publicacao: {site: true}" in capsys.readouterr().out
    assert not (pasta / "reprovadas.json").exists() and not (tmp_path / "agro").exists()
    # E uma reprovação dela não é aceita pelos passos seguintes.
    isoladas.registrar(pasta, "coleta", {BASE: {"erro": "x", "motivo": "y"}}, "agora")
    with pytest.raises(isoladas.ErroDeIsolamento, match="não estão em isoladas no catálogo"):
        isoladas.ler_reprovadas(pasta, catalogo.carregar())


@pytest.mark.parametrize("ci", [True, False])
def test_agropecuaria_recusada_enquanto_o_catalogo_nao_mandar(ci, tmp_path, monkeypatch, versao):
    if ci:
        monkeypatch.setenv("CI", "true")
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
    saida = tmp_path / "site"
    saida.mkdir()
    (saida / "index.html").write_text("site anterior", encoding="utf-8")
    with pytest.raises(site.ErroDePublicacao, match=r"--agropecuaria publica a agropecuária, e catalogo/agropecuaria.yaml tem publicacao: \{site: false\}"):
        site.construir(coleta(), catalogo.carregar(), saida, agropecuaria=versao)
    assert list(arquivos(saida)) == ["index.html"]


def test_publicar_e_conferir_nao_andam_juntas(tmp_path, ligada, versao, capsys):
    with pytest.raises(SystemExit):
        cli.main(["construir", "--coleta", "c", "--saida", str(tmp_path / "s"), "--agropecuaria", str(versao), "--agropecuaria-local", str(versao)])
    assert "not allowed with argument" in capsys.readouterr().err
    with pytest.raises(site.ErroDePublicacao, match="--agropecuaria e --agropecuaria-local não andam juntas"):
        site.construir(coleta(), catalogo.carregar(), tmp_path / "s", agropecuaria=versao, agropecuaria_local=versao)
    assert not (tmp_path / "s").exists()


# --- A cópia para o site --------------------------------------------------------------------------------------


def test_copia_so_os_27_arquivos_conferidos(tmp_path, versao):
    origem, destino = shutil.copytree(versao, tmp_path / "agro"), tmp_path / "site" / "dados" / "agropecuaria"
    (origem / "notas.txt").write_text("não vai", encoding="utf-8")
    dados = site_agropecuaria.carregar(origem)
    assert [PASTA + n for n in site_agropecuaria.copiar(origem, destino, dados)] == OS_27 and len(OS_27) == 27
    assert arquivos(destino) == {n: d for n, d in arquivos(origem).items() if n != "notas.txt"}
    # O que foi publicado serve de entrada, e destino que já existe não é misturado nem sobrescrito.
    assert site_agropecuaria.carregar(destino).resumo_sha256 == dados.resumo_sha256
    with pytest.raises(site_agropecuaria.ErroAgropecuaria, match="misturaria duas versões"):
        site_agropecuaria.copiar(origem, destino, dados)


@pytest.mark.parametrize("nome, estragar", [
    ("pam/soja.parquet", lambda b: b[:-1] + b"x"), ("ppm/codornas.parquet", lambda b: b + b"x"), ("ppm/bovinos.parquet", lambda b: b""),
    # O agropecuaria.json não está na lista de arquivos dele mesmo: qualquer mudança conta.
    ("agropecuaria.json", lambda b: b.replace(b"2026-12-25T01:30:00Z", b"2026-12-26T01:30:00Z")), ("agropecuaria.json", lambda b: b + b"\n"),
])
def test_arquivo_que_muda_depois_de_carregar_nao_e_copiado(tmp_path, versao, nome, estragar):
    origem = shutil.copytree(versao, tmp_path / "agro")
    dados = site_agropecuaria.carregar(origem)
    antes = (origem / nome).read_bytes()
    (origem / nome).write_bytes(estragar(antes))
    assert (origem / nome).read_bytes() != antes
    with pytest.raises(site_agropecuaria.ErroAgropecuaria, match=f"{Path(nome).name}: mudou depois de conferido"):
        site_agropecuaria.copiar(origem, tmp_path / "destino", dados)
    assert not (tmp_path / "destino").exists()


# --- Ligada: a publicação -------------------------------------------------------------------------------------


def test_coleta_que_passa_leva_a_secao_e_os_27_arquivos(ligada, publicar, versao, tmp_path):
    e = publicar()
    assert e.rodaram == [*DECISOES[:2], PASSO, *DECISOES[2:], *FIM] and (e.codigo, e.erros, e.site_no_ar.pedidos) == (0, [], [])
    assert e.da_agropecuaria() == {PASTA + n: d for n, d in arquivos(versao).items()} and sorted(e.da_agropecuaria()) == OS_27
    item = e.registro[BASE]
    assert (item["rotulo"], item["situacao"], item["execucao"], item["reprovada"]) == ("Agropecuária municipal", "publicada", "1", None)
    assert item["arquivos"] == {n: {"sha256": rede.sha256(d), "bytes": len(d)} for n, d in e.da_agropecuaria().items()}
    assert json.loads(e.site["versao.json"])["agropecuaria"] == "publicada, com os arquivos em dados/agropecuaria"
    assert e.registro["ibge_pop_ano"]["situacao"] == "publicada"
    # As páginas são as que o build local mostra, e o resto do site é o de sempre. A data do IBGE é mais nova: o sitemap não muda.
    cat, base = catalogo.carregar(), coleta_com_serie()[0]
    site.construir(base, cat, tmp_path / "sem", execucao="1")
    site.construir(base, cat, tmp_path / "local", execucao="1", agropecuaria_local=versao)
    sem, local = arquivos(tmp_path / "sem"), arquivos(tmp_path / "local")
    paginas = {n for n in sem if n.startswith("municipio/")}
    assert len(paginas) == 3 and all(e.site[n] == local[n] != sem[n] for n in paginas) and local.keys() == sem.keys()
    assert local["consulta/index.html"] == sem["consulta/index.html"]
    assert {n for n in sem if e.site[n] != sem[n]} == paginas | {"versao.json", "consulta/index.html"}
    assert e.site.keys() - sem.keys() == set(OS_27) | FICHAS_PPM


def test_publicar_e_o_que_roda_no_ci(ligada, tmp_path, monkeypatch, versao):
    monkeypatch.setenv("CI", "true")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    resultado = site.construir(coleta(), catalogo.carregar(), tmp_path / "s", agropecuaria=versao)
    assert resultado["agropecuaria"].startswith("publicada") and resultado["isoladas"][BASE]["situacao"] == "publicada"


def test_revisao_na_origem_muda_sitemap_e_data_so_quando_publicada(ligada, tmp_path, versao_nova):
    cat = catalogo.carregar()
    montar = lambda nome, **opcoes: (site.construir(coleta(), cat, tmp_path / nome, **opcoes), arquivos(tmp_path / nome))[1]
    sem, local, publicado = montar("sem"), montar("local", agropecuaria_local=versao_nova), montar("publicado", agropecuaria=versao_nova)
    # O IBGE só diz o dia: 15/01/2027 começa às 03:00 UTC.
    data = b"2027-01-15T03:00:00Z"
    assert local["sitemap.xml"] == sem["sitemap.xml"] and data not in local["sitemap.xml"] and data not in local[SANTOS]
    # Páginas de município e consulta, sem mudar a inicial nem as de UF.
    assert publicado["sitemap.xml"].count(b"<lastmod>" + data + b"</lastmod>") == len(coleta()["municipios"]) + 1 == 4
    assert b'"dateModified":"' + data + b'"' in publicado["consulta/index.html"].replace(b" ", b"")
    assert b'"dateModified":"' + data + b'"' in publicado[SANTOS].replace(b" ", b"")
    # Nos dois, a data mostrada na página é a mesma.
    assert "modificadas na origem até 15/01/2027 e coletadas em 16/01/2027" in blocos(publicado[SANTOS].decode("utf-8"))[1]


def test_alteracao_do_municipio_e_a_mais_nova_entre_todas(versao, versao_nova):
    fontes, antiga, nova = coleta()["fontes"], *(site_agropecuaria.carregar(p) for p in (versao, versao_nova))
    assert site_agropecuaria.ultima_alteracao(antiga) == "2026-10-23T03:00:00Z" < site.alteracao_municipio(fontes, None)
    assert site.alteracao_municipio(fontes, None, agropecuaria=antiga) == site.alteracao_municipio(fontes, None)
    assert site.alteracao_municipio(fontes, None, agropecuaria=nova) == "2027-01-15T03:00:00Z"
    assert site.alteracao_municipio(fontes, {"detectada_em": "2027-02-01T00:00:00Z"}, agropecuaria=nova) == "2027-02-01T00:00:00Z"


def test_arquivos_passam_pelo_limite_do_site(tmp_path, ligada, versao):
    cat = copy.deepcopy(catalogo.carregar())
    cat["limites"]["arquivo_mib"] = 0.0001
    with pytest.raises(site.ErroDeLimite, match="dados/agropecuaria/pam/soja.parquet"):
        site.construir(coleta(), cat, tmp_path / "site", agropecuaria=versao)


def test_as_tres_bases_publicadas_juntas_cabem_na_pagina(ligada, tmp_path, monkeypatch, versao):
    ligar(tmp_path, monkeypatch, pib, "pib.yaml")
    ligar(tmp_path, monkeypatch, educacao_no_ar, "educacao.yaml")
    resultado = site.construir(coleta(), catalogo.carregar(), tmp_path / "s", agropecuaria=versao, pib=pib_sintetico(tmp_path / "pib"),
                               educacao=educacao_sintetica(tmp_path / "edu", anos=(2024, 2025)))
    assert {b: i["situacao"] for b, i in resultado["isoladas"].items()} == dict.fromkeys(("ibge_pib_municipios", BASE, "inep_educacao"), "publicada")
    assert resultado["tamanho"]["maior_pagina_bytes"] < 100_000
    Pagina((tmp_path / "s" / SANTOS).read_text(encoding="utf-8"))


# --- Ligada: a fonte falha ------------------------------------------------------------------------------------


@pytest.mark.parametrize("fonte, erro, motivo", FALHAS)
def test_falha_da_fonte_mantem_a_versao_que_esta_no_ar(fonte, erro, motivo, ligada, publicar, versao_nova):
    publicar.versao = versao_nova
    antes = publicar()
    site_antes, registro_antes = antes.site, antes.registro[BASE]
    e = publicar(fonte, coleta=SEMANA_SEGUINTE)
    # O passo não para o job: os seguintes rodam, e a reprovação fica na pasta da coleta.
    assert e.rodaram == [*DECISOES[:2], PASSO, *DECISOES[2:], *FIM] and f"::warning title=Base reprovada: {BASE}::{motivo}" in e.log
    assert (e.reprovadas()[BASE]["erro"], e.reprovadas()[BASE]["etapa"]) == (erro, "coleta") and e.reprovadas()[BASE]["motivo"].startswith(motivo)
    assert not (e.pasta / "build" / "agropecuaria").exists()
    # Os 27 arquivos vêm do site, um pedido para cada um, conferidos com o manifesto, e vão para o novo iguais byte a byte.
    assert e.pedidos_ao_site() == OS_27 and e.da_agropecuaria() == {n: site_antes[n] for n in OS_27}
    # As páginas saem deles, com a data da coleta da versão, e não a desta execução. O sitemap também não anda.
    assert blocos(e.pagina()) == blocos(site_antes[SANTOS].decode("utf-8")) and len(blocos(e.pagina())) == 2
    assert "coletadas em 16/01/2027" in blocos(e.pagina())[1] and "20/12/2026" not in blocos(e.pagina())[1]
    assert e.site["sitemap.xml"].count(b"<lastmod>2027-01-15T03:00:00Z</lastmod>") == 4
    assert e.site["consulta/index.html"] == site_antes["consulta/index.html"]
    for caminho in FICHAS_PPM:
        assert e.site[caminho] == site_antes[caminho]
        assert json.loads(e.site[caminho])["anos"]["2025"]["coletado_em"] == "2027-01-17T01:00:00Z"
    assert b'"dateModified":"2027-01-15T03:00:00Z"' in e.site[SANTOS].replace(b" ", b"")
    assert json.loads(e.site["versao.json"])["agropecuaria"] == "mantida como estava no site, com os arquivos em dados/agropecuaria"
    item = e.registro[BASE]
    assert (item["situacao"], item["arquivos"], item["execucao"], item["coletado_em"]) == ("mantida", registro_antes["arquivos"], "1", registro_antes["coletado_em"])
    # O resto não reprova junto, e a execução fica vermelha com uma linha só, que diz o que houve e o que foi ao ar.
    assert (e.registro["ibge_pop_ano"]["situacao"], e.registro["ibge_pop_ano"]["execucao"], e.codigo) == ("publicada", "2", 1)
    assert e.erros == [f"::error::Agropecuária municipal ({BASE}) reprovou na coleta, e o resto do site foi publicado; o site saiu com a versão "
                       f"anterior dela, coletada em 07/11/2026, igual byte a byte à registrada no manifesto. Motivo: {item['reprovada']['motivo']}"]


def test_falha_que_se_repete_mantem_a_mesma_versao_e_a_volta_publica(ligada, publicar):
    primeira = publicar().da_agropecuaria()
    for _ in range(2):
        e = publicar(recusa)
        assert (e.registro[BASE]["execucao"], e.registro[BASE]["situacao"], e.codigo) == ("1", "mantida", 1) and e.da_agropecuaria() == primeira
    e = publicar()
    assert (e.codigo, e.registro[BASE]["situacao"], e.registro[BASE]["execucao"], e.reprovadas()) == (0, "publicada", "4", {})


@pytest.mark.parametrize("fonte", [recusa, ano_novo])
def test_falha_na_primeira_publicacao_deixa_o_site_sem_ela(fonte, ligada, publicar, tmp_path):
    e = publicar(fonte)
    # O site é, byte a byte, o que sairia sem agropecuária nenhuma, e nada é pedido ao que está no ar.
    site.construir(coleta_com_serie()[0], catalogo.carregar(), tmp_path / "sem", execucao="1")
    assert e.site == arquivos(tmp_path / "sem") and e.site_no_ar.pedidos == [] and sem_ela(e)
    item = e.registro[BASE]
    assert (item["situacao"], item["ultima_publicada"]) == ("fora", None) and "arquivos" not in item
    assert e.codigo == 1 and len(e.erros) == 1 and e.erros[0].startswith(
        f"::error::Agropecuária municipal ({BASE}) reprovou na coleta, e o resto do site foi publicado; o site saiu sem ela, porque o "
        "manifesto da última publicação não tem versão desta base no site. Motivo: ")


@pytest.mark.parametrize("trocas, porque", [
    ({f"{PASTA}pam/soja.parquet": resposta(b"outro")}, "a cópia de dados/agropecuaria/pam/soja.parquet no site não confere com o manifesto"),
    ({f"{PASTA}ppm/codornas.parquet": resposta(b"Not Found", status=404)}, "o site respondeu HTTP 404 para https://.*codornas.parquet"),
    ({RESUMO: rede.ErroDeRede("timeout")}, r"o site não respondeu para dados/agropecuaria/agropecuaria.json \(timeout\)"),
])
def test_copia_que_nao_confere_tira_a_agropecuaria_e_nada_mais(trocas, porque, ligada, publicar):
    publicar()
    e = publicar(recusa, trocas=trocas)
    item = e.registro[BASE]
    assert item["situacao"] == "fora" and re.search(porque, item["porque"]) and item["ultima_publicada"]["execucao"] == "1"
    assert sem_ela(e) and set(SERIE) <= set(e.site) and e.codigo == 1
    # Nem a parte que conferia fica à mão do build.
    assert set(arquivos(e.pasta / "build" / "mantidos")) == {"mantidas.json"}


def sem_uva(regras):
    del regras["tabelas"]["pam"]["categorias"]["uva"]


def com_cevada(regras):
    regras["tabelas"]["pam"]["categorias"]["cevada"] = {"id": 40107, "nome": "Cevada (em grão)", "rotulo": "Cevada",
                                                        "faixas": {"rendimento_t_ha": [1, 9], "preco_reais_t": [300, 3000]}}


@pytest.mark.parametrize("mudar, porque", [
    (lambda r: r["ressalvas"].append("Ressalva do ano novo."), "não serve para a página de hoje .*ressalvas diverge de catalogo/agropecuaria.yaml"),
    (lambda r: r["anos"].update(ultimo=2026), r"não serve para a página de hoje .*pam: anos não são os de catalogo/agropecuaria.yaml \(2013 a 2026\)"),
    (com_cevada, "não serve para a página de hoje .*pam.categorias diverge de catalogo/agropecuaria.yaml"),
    (sem_uva, r"arquivos que não são os que ela põe no site hoje \(\['dados/agropecuaria/pam/uva.parquet'\]\)"),
])
def test_catalogo_que_mudou_desde_a_ultima_publicacao_a_tira_sem_parar_o_site(mudar, porque, ligada, publicar, tmp_path, monkeypatch):
    """O catálogo já foi atualizado, e a coleta nova falha: a versão que está no ar não é mais a que ele descreve."""
    publicar()
    novo = copia_do_catalogo(tmp_path, "agropecuaria.yaml", lambda r: (r["publicacao"].update(site=True), mudar(r)))
    monkeypatch.setattr(agro, "CATALOGO", novo)
    monkeypatch.setattr(site_agropecuaria, "CATALOGO", novo)
    e = publicar(fora_do_ar)
    item = e.registro[BASE]
    assert item["situacao"] == "fora" and re.search(porque, item["porque"]) and item["ultima_publicada"]["execucao"] == "1"
    assert sem_ela(e) and set(arquivos(e.pasta / "build" / "mantidos")) == {"mantidas.json"}
    assert e.codigo == 1 and "o site saiu sem ela" in e.erros[0] and e.registro["ibge_pop_ano"]["situacao"] == "publicada"


# --- O manifesto não escolhe caminhos ---------------------------------------------------------------------------


@pytest.mark.parametrize("caminho", [
    "dados/agropecuaria/../../index.html", "dados/agropecuaria/pam/../../../x.parquet", "dados/agropecuaria/pam\\soja.parquet", "/dados/agropecuaria/pam/soja.parquet",
    "dados/agropecuaria//pam/soja.parquet", "dados/agropecuaria/pam/soja.parquet\n", "dados/agropecuaria/pam/abacaxi.parquet", "dados/agropecuaria/ppm/soja.parquet",
    "C:/dados/agropecuaria/pam/soja.parquet", "dados/ibge/populacao.parquet", "agropecuaria.json", "",
])
def test_caminho_fora_da_lista_nao_e_reconhecido_nem_pedido(caminho, ligada, publicar):
    regra = isoladas.bases(catalogo.carregar())[BASE]
    assert not regra["reconhecer"](caminho) and all(map(regra["reconhecer"], OS_27)) and sorted(regra["arquivos"]) == OS_27
    publicar()
    registro = ler(publicar.manifesto_dir / "publicado.json")
    registro["bases"][BASE]["arquivos"][caminho] = {"sha256": "0" * 64, "bytes": 1}
    (publicar.manifesto_dir / "publicado.json").write_text(json.dumps(registro), encoding="utf-8")
    e = publicar(recusa)
    assert e.registro[BASE]["situacao"] == "fora" and "não são os que ela põe no site hoje" in e.registro[BASE]["porque"]
    assert e.site_no_ar.pedidos == [] and sem_ela(e) and set(arquivos(e.pasta / "build" / "mantidos")) == {"mantidas.json"}


@pytest.mark.parametrize("falta, porque", [(f"{PASTA}pam/uva.parquet", "falta o arquivo declarado pam/uva.parquet"), (RESUMO, "falta agropecuaria.json")])
def test_manifesto_com_arquivo_a_menos_tira_a_agropecuaria(falta, porque, ligada, publicar):
    publicar()
    registro = ler(publicar.manifesto_dir / "publicado.json")
    del registro["bases"][BASE]["arquivos"][falta]
    (publicar.manifesto_dir / "publicado.json").write_text(json.dumps(registro), encoding="utf-8")
    e = publicar(recusa)
    assert e.registro[BASE]["situacao"] == "fora" and porque in e.registro[BASE]["porque"] and sem_ela(e)


# --- As outras bases ------------------------------------------------------------------------------------------


def test_pib_e_agropecuaria_reprovam_cada_um_por_si(ligada, publicar, tmp_path, monkeypatch):
    ligar(tmp_path, monkeypatch, pib, "pib.yaml")
    monkeypatch.setattr(pib, "coletar", functools.partial(pib.coletar, pedir=fora_do_ar))
    e = publicar()
    assert {b: i["situacao"] for b, i in e.registro.items()} == {"ibge_pop_ano": "publicada", "ibge_pib_municipios": "fora", BASE: "publicada"}
    assert list(e.reprovadas()) == ["ibge_pib_municipios"] and len(e.erros) == 1 and blocos(e.pagina())
    e = publicar(recusa)
    assert list(e.reprovadas()) == ["ibge_pib_municipios", BASE] and e.registro[BASE]["situacao"] == "mantida"
    assert len(e.erros) == 2 and [BASE in linha for linha in e.erros] == [True, False]


def test_desligar_depois_de_publicada_a_tira_e_guarda_o_registro(ligada, publicar, monkeypatch, desligadas):
    publicar()
    ligado = agro.CATALOGO
    monkeypatch.setattr(agro, "CATALOGO", desligadas["agropecuaria.yaml"])
    e = publicar(recusa)
    assert (e.codigo, e.erros) == (0, []) and sem_ela(e) and PASSO not in e.rodaram
    assert (e.registro[BASE]["situacao"], e.registro[BASE]["porque"]) == ("fora", "o catálogo não a publica mais")
    assert e.registro[BASE]["ultima_publicada"]["execucao"] == "1"
    monkeypatch.setattr(agro, "CATALOGO", ligado)
    assert publicar().registro[BASE]["situacao"] == "publicada"


# --- Só a fonte é isolada -------------------------------------------------------------------------------------


@pytest.fixture
def comando(tmp_path, monkeypatch):
    """`coletar --isolar` com as regras pequenas e a origem de test_agropecuaria, ligadas, e a pasta da coleta do IBGE."""
    caminho, pasta = tmp_path / "agropecuaria.yaml", tmp_path / "coleta"
    caminho.write_text(yaml.safe_dump(pequena.REGRAS | {"publicacao": {"site": True}}, allow_unicode=True, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr(agro, "CATALOGO", caminho)
    pasta.mkdir()
    (pasta / "ibge.json").write_text(json.dumps({"municipios": [{"codigo": c, "uf": u} for c, u in pequena.MUNICIPIOS.items()]}), encoding="utf-8")
    isoladas.registrar(pasta, "coleta", REPROVACAO, "antes")

    def rodar(origem):
        with monkeypatch.context() as m:
            m.setattr(agro, "coletar", functools.partial(COLETAR, pedir=origem))
            return agro.main(["coletar", "--municipios", str(pasta / "ibge.json"), "--saida", str(tmp_path / "agro"), "--isolar", str(pasta)])
    return rodar, pasta


def test_reprovacao_junta_com_as_outras_e_sai_quando_a_coleta_passa(comando, tmp_path):
    rodar, pasta = comando
    assert rodar(fora_do_ar) == 0
    reprovadas = ler(pasta / "reprovadas.json")
    assert list(reprovadas) == ["ibge_pop_ano", BASE] and reprovadas["ibge_pop_ano"]["em"] == "antes"
    # A coleta que passa tira a reprovação que uma rodada anterior deixou, e só a dela.
    assert rodar(pequena.Origem()) == 0
    assert list(ler(pasta / "reprovadas.json")) == ["ibge_pop_ano"] and (tmp_path / "agro" / "agropecuaria.json").exists()


@pytest.mark.parametrize("origem, motivo", [
    (lambda: pequena.Origem(mexer=lambda blocos: blocos[0].update(unidade="Quilos")), "variável com outro nome ou unidade"),
    (lambda: pequena.Origem(mexer=lambda blocos: blocos.append(None)), "a resposta não tem a forma esperada"),
    (lambda: pequena.Origem(pequena.com("ppm", "suinos_matrizes", 2025, pequena.CAMPINAS, "701")), "suinos_matrizes maior que suinos"),
])
def test_contrato_reprovado_no_meio_da_coleta_tambem_e_isolado(comando, tmp_path, origem, motivo):
    rodar, pasta = comando
    assert rodar(origem()) == 0 and motivo in ler(pasta / "reprovadas.json")[BASE]["motivo"] and not (tmp_path / "agro").exists()


def test_o_que_nao_e_falha_da_fonte_continua_parando(comando, monkeypatch, capsys):
    rodar, pasta = comando
    antes = (pasta / "reprovadas.json").read_bytes()
    # Regra do catálogo: nem a coleta nem os passos seguintes seguem.
    certo = agro.CATALOGO.read_text(encoding="utf-8")
    agro.CATALOGO.write_text(certo.replace("versao: 1", "versao: 2"), encoding="utf-8")
    assert rodar(fora_do_ar) == 1 and "::error title=Agropecuária, ErroDeRegras::" in capsys.readouterr().out
    with pytest.raises(agro.ErroDeRegras):
        isoladas.bases(catalogo.carregar())
    agro.CATALOGO.write_text(certo, encoding="utf-8")
    # A lista de municípios, que é da coleta do IBGE, ainda que o erro seja de contrato.
    lista = (pasta / "ibge.json").read_text(encoding="utf-8")
    for ruim in ("{", '{"municipios": []}'):
        (pasta / "ibge.json").write_text(ruim, encoding="utf-8")
        assert rodar(fora_do_ar) == 1 and "::error title=Agropecuária, ErroDeContrato::" in capsys.readouterr().out
    (pasta / "ibge.json").write_text(lista, encoding="utf-8")
    # Erro do programa, no meio da coleta.
    monkeypatch.setattr(agro, "conferir_ano", lambda *a: {}["chave"])
    with pytest.raises(KeyError):
        rodar(pequena.Origem())
    assert (pasta / "reprovadas.json").read_bytes() == antes


# --- Estados que o build não espera ---------------------------------------------------------------------------


def test_build_que_a_esquece_ou_muda_a_copia_para(ligada, publicar, tmp_path):
    publicar()
    e = publicar(recusa)
    base, mantidos, cat = coleta_com_serie()[0], e.pasta / "build" / "mantidos", catalogo.carregar()
    reprovadas = isoladas.ler_reprovadas(e.pasta / "build" / "coleta", cat)
    # Reprovou, e --agropecuaria não veio: as páginas ainda saem da versão mantida, e não diferentes dos arquivos.
    site.construir(base, cat, tmp_path / "s0", execucao="2", reprovadas=reprovadas, mantidos=mantidos)
    assert arquivos(tmp_path / "s0") == e.site
    # Um arquivo mantido mudou entre a conferência e o build.
    (mantidos / PASTA / "ppm" / "ovinos.parquet").write_bytes(b"x")
    with pytest.raises(isoladas.ErroDeIsolamento, match="dados/agropecuaria/ppm/ovinos.parquet mudou entre a conferência com o manifesto e o build"):
        site.construir(base, cat, tmp_path / "s1", reprovadas=reprovadas, mantidos=mantidos, agropecuaria=tmp_path / "agro")
    assert not (tmp_path / "s1").exists()
    # Não reprovou, e o build não recebeu --agropecuaria: a base não some em silêncio.
    limpos = tmp_path / "limpos"
    isoladas.registrar(tmp_path, "coleta", {}, "agora")
    isoladas.manter(tmp_path, cat, tmp_path / "nao-existe.json", limpos, pedir=SiteNoAr(None))
    with pytest.raises(isoladas.ErroDeIsolamento, match=f"{BASE} não reprovou, e o build não gravou os arquivos dela"):
        site.construir(base, cat, tmp_path / "s2", mantidos=limpos)


def test_build_local_com_ela_reprovada_sai_sem_ela(ligada, tmp_path):
    reprovada = {BASE: {"erro": "ErroDeRede", "motivo": "x", "etapa": "coleta", "em": "agora"}}
    resultado = site.construir(coleta_com_serie()[0], catalogo.carregar(), tmp_path / "s", reprovadas=reprovada, agropecuaria=tmp_path / "nao-existe")
    assert resultado["isoladas"][BASE]["situacao"] == "fora" and "build local" in resultado["isoladas"][BASE]["porque"] and "agropecuaria" not in resultado


# --- publicar.yml ---------------------------------------------------------------------------------------------


def posicao(passos, trecho):
    (achado,) = [i for i, p in enumerate(passos) if trecho in p.get("run", "")]
    return achado


def test_o_publicar_so_a_coleta_quando_o_catalogo_manda():
    passos = passos_do("construir")
    decide, coletar_ = posicao(passos, "pipeline.agropecuaria publicacao"), posicao(passos, "pipeline.agropecuaria coletar")
    assert passos[decide]["id"] == "agropecuaria" and passos[decide]["run"] == 'python -m pipeline.agropecuaria publicacao >> "$GITHUB_OUTPUT"'
    assert "if" not in passos[decide] and passos[coletar_]["if"] == "steps.agropecuaria.outputs.publicar == 'true'"
    assert passos[coletar_]["run"] == ("python -m pipeline.agropecuaria coletar --municipios build/coleta/ibge.json --saida build/agropecuaria "
                                       "--isolar build/coleta")
    assert not any("continue-on-error" in passos[i] for i in (decide, coletar_))
    # A lista de municípios vem antes; a versão no ar e o site, depois.
    ordem = [posicao(passos, "pipeline coletar"), decide, coletar_, posicao(passos, "pipeline manter"), posicao(passos, "pipeline construir")]
    assert ordem == sorted(ordem)
    # Fora desses dois passos e do site, nenhum outro, em job nenhum, fala da agropecuária.
    for job in ("construir", "publicar", "conferir"):
        for passo in passos_do(job):
            if "agropecuaria" in json.dumps(passo).lower():
                assert passo in (passos[decide], passos[coletar_]) or passo["name"] == "Site", passo


def test_o_site_a_recebe_pela_variavel_e_so_com_a_decisao():
    passos = passos_do("construir")
    passo = passos[posicao(passos, "pipeline construir")]
    assert passo["env"] == {f"PUBLICAR_{n.upper()}": f"${{{{ steps.{n.replace('_', '-')}.outputs.publicar }}}}" for n in ("educacao", "pib", "agropecuaria", "cnes", "sim_sinasc", "tse", "siconfi", "inpe")}
    assert "${{" not in passo["run"] and "if" not in passo
    linhas = passo["run"].splitlines()
    assert linhas[4:6] == ["agropecuaria=()", 'if [ "$PUBLICAR_AGROPECUARIA" = "true" ]; then agropecuaria=(--agropecuaria build/agropecuaria); fi']
    (comando,) = [l for l in linhas if l.startswith("python -m pipeline construir ")]
    assert ' "${agropecuaria[@]}" ' in comando and passo["run"].count("--agropecuaria") == 1


def test_nada_dela_vira_artefato_nem_release():
    # A medição manual sobe só o agropecuaria.json, e tem o próprio teste (test_agropecuaria.py).
    for workflow in (w for w in (RAIZ / ".github" / "workflows").glob("*.yml") if w.name != "agropecuaria-medicao.yml"):
        for job in yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"].values():
            for passo in job["steps"]:
                if "upload-artifact" in passo.get("uses", "") or "gh release" in passo.get("run", ""):
                    assert "agropecuaria" not in json.dumps(passo).lower(), (workflow.name, passo.get("name"))
