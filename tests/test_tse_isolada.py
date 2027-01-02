"""A publicação das eleições (TSE), e elas como base isolada: se a coleta reprova, o resto do site é publicado, elas
ficam com a versão que está no ar, e a execução termina vermelha.

As execuções seguem o próprio publicar.yml, com o executor de test_educacao_isolada.py: os passos são lidos dele, com as condições e os
comandos. O cdn.tse.jus.br e o site no ar são falsos. Aqui as bases partem todas desligadas, em cópias do catálogo, e os testes ligam as que usam,
com os totais do país de nove municípios de test_site_tse.py. Sem rede e sem requirements-sih.txt.
"""
import copy
import functools
import json
import re
import shutil
import types
from pathlib import Path

import pytest
import test_tse as pequena
import yaml
from conftest import resposta
from test_educacao_isolada import DECISOES, FIM, SEMANA_SEGUINTE, Publicar, passos_do
from test_isoladas import REPROVACAO, SERIE, SiteNoAr, arquivos, ler
from test_populacao_por_ano import coleta_com_serie
from test_site import coleta
from test_site_agropecuaria import agro_sintetica
from test_site_cnes import cnes_sintetico
from test_site_educacao import educacao_sintetica
from test_site_pib import Pagina, ligar, pib_sintetico
from test_site_tse import tse_sintetico

from pipeline import __main__ as cli
from pipeline import agropecuaria, catalogo, cnes, educacao_no_ar, isoladas, pib, projeto, rede, site, site_consulta, site_tse, tse

# Cada teste liga só a base de que precisa: todas partem desligadas, qualquer que seja a chave no repositório.
pytestmark = pytest.mark.usefixtures("desligadas")

BASE, PASTA = "tse_resultados", "dados/tse/"
OS_CINCO = sorted(PASTA + n for n in ("tse.json", "votacao.parquet", "partidos_2022.parquet", "partidos_2024.parquet", "partidos_2026.parquet"))
REGRAS = tse.carregar_regras()
SANTOS = "municipio/3548500/index.html"
RECORTE = {f"dados/consulta/comparecimento_presidente.{ext}" for ext in ("json", "parquet")}


def sem_link(html, codigo="3548500"):
    link = (site_consulta.link_tse(codigo) + "\n").encode()
    assert html.count(link) == 1
    return html.replace(link, b"")
COLETAR = tse.coletar
DECIDE, PASSO = "O catálogo manda publicar as eleições?", "TSE: coleta e contrato"
LIGADO = [*DECISOES[:DECISOES.index(DECIDE) + 1], PASSO, *DECISOES[DECISOES.index(DECIDE) + 1:], *FIM]
CODIGOS = REGRAS["coleta"]["arquivos"]["correspondencia"]["url"]


# --- O TSE de mentira -----------------------------------------------------------------------------------------


def fora_do_ar(url, **opcoes):
    raise rede.ErroDeRede(f"{url} não respondeu após 3 tentativas (HTTP 503)")


def recusa(url, **opcoes):
    return resposta(b"Forbidden", status=403)


def responde(corpo, data="Fri, 25 Dec 2026 19:42:46 GMT"):
    return lambda url, **opcoes: resposta(corpo, cabecalhos={"Last-Modified": data} if data else {})


# Um .zip que perdeu o começo: o leitor tenta ir para antes do byte zero, e o erro dele não é o de .zip estragado.
SEM_O_COMECO = pequena.pacote("correspondencia", pequena.correspondencia())[40:]
FALHAS = [
    (fora_do_ar, "ErroDeRede", f"{CODIGOS} não respondeu após 3 tentativas (HTTP 503)"),
    (recusa, "ErroDeContrato", f"TSE: HTTP 403 em {CODIGOS}"),
    (responde(b"<html>manutencao</html>"), "ErroDeContrato", "TSE, códigos de município: o arquivo da origem não pôde ser lido (BadZipFile"),
    (responde(SEM_O_COMECO), "ErroDeContrato", "TSE, códigos de município: o arquivo da origem não pôde ser lido (ValueError"),
    (responde(b"x", None), "ErroDeContrato", f"TSE: {CODIGOS} sem cabeçalho Last-Modified válido"),
]


@pytest.fixture(autouse=True)
def fora_do_ci(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)


def modificada(quando, coletado):
    """A versão em que a origem gerou o arquivo por partido de 2024 em `quando`, e os outros, antes de tudo o que as páginas usam."""
    def mudar(resumo):
        fontes = [resumo["correspondencia"]["fonte"], *(f for ano in resumo["anos"].values() for f in ano["fontes"].values())]
        for fonte in fontes:
            fonte["last_modified"] = "Fri, 02 Oct 2026 02:00:00 GMT"
        resumo["anos"]["2024"]["fontes"]["partidos"]["last_modified"], resumo["coletado_em"] = quando, coletado
    return mudar


@pytest.fixture(scope="module")
def versao_nova(tmp_path_factory):
    """Modificada na origem depois da coleta do IBGE que as outras páginas usam: é ela que manda na data de cada página."""
    return tse_sintetico(tmp_path_factory.mktemp("nova"), modificada("Fri, 15 Jan 2027 02:30:00 GMT", "2027-01-17T01:00:00Z"), ligado=True)


@pytest.fixture(scope="module")
def versao(tmp_path_factory):
    """Modificada antes de tudo o que as páginas usam: publicá-la não muda a data de nenhuma."""
    return tse_sintetico(tmp_path_factory.mktemp("versao"), modificada("Sat, 03 Oct 2026 02:30:00 GMT", "2026-12-26T06:00:00Z"), ligado=True)


@pytest.fixture
def ligada(monkeypatch, versao):
    """O catálogo do TSE com publicacao.site: true, só para o teste."""
    monkeypatch.setattr(tse, "CATALOGO", versao.parent / "tse.yaml")


class Execucoes(Publicar):
    """O Publicar inteiro, do passo que consulta os catálogos até o site. `fonte` é None (a coleta passa e grava `versao`) ou o que o TSE
    responde. A educação fica desligada, e por isso o INEP é de enfeite."""

    def __init__(self, raiz, monkeypatch, capsys, versao):
        self.raiz, self.mp, self.capsys, self.versao = raiz, monkeypatch, capsys, versao
        self.numero, self.no_ar_dir, self.manifesto_dir, self.cache = 0, raiz / "vazio", None, {}
        self.no_ar_dir.mkdir(parents=True)
        self.inep, self.consultar = types.SimpleNamespace(falhar=None, pedidos=[]), educacao_no_ar.consultar

    def __call__(self, fonte=None, **opcoes):
        def coletar(municipios, saida, regras):
            shutil.copytree(self.versao, saida)
            return ler(Path(saida) / "tse.json")
        self.mp.setattr(tse, "coletar", functools.partial(COLETAR, pedir=fonte) if fonte else coletar)
        return super().__call__(**opcoes)

    def do_tse(self):
        return {n: d for n, d in self.site.items() if n.startswith(PASTA)}

    def pedidos_ao_site(self):
        return sorted(u.split("?manter=")[0].removeprefix(projeto.SITE) for u, _ in self.site_no_ar.pedidos)


@pytest.fixture
def publicar(tmp_path, monkeypatch, capsys, versao):
    return Execucoes(tmp_path / "execucoes", monkeypatch, capsys, versao)


def blocos(html):
    """A seção das eleições e o bloco delas em Fonte e método."""
    return re.findall(r'<section class="tse".*?</section>|<section class="fonte__bloco" aria-labelledby="f-tse">.*?</section>', html, re.S)


def sem_ele(execucao):
    return not execucao.do_tse() and not blocos(execucao.pagina()) and "tse" not in json.loads(execucao.site["versao.json"])


# --- Desligada: nada muda -------------------------------------------------------------------------------------


def test_ligada_no_repositorio():
    assert REGRAS["publicacao"] == {"site": True} and list(tse.isolada(REGRAS)) == [BASE]
    assert REGRAS["base"]["id"] == tse.BASE == BASE and sorted(f"{tse.pasta_no_site(REGRAS)}/{n}" for n in tse.nomes_dos_arquivos(REGRAS)) == OS_CINCO


def test_desligada_fica_fora_das_bases_isoladas():
    cat, regras = catalogo.carregar(), tse.carregar_regras()
    assert regras["publicacao"] == {"site": False} and tse.isolada(regras) == {} and isoladas.bases(cat) == cat["isoladas"]


def test_ligada_entra_nas_isoladas_com_os_cinco_arquivos(ligada, capsys):
    assert tse.main(["publicacao"]) == 0 and capsys.readouterr().out == "publicar=true\n"
    regra = isoladas.bases(catalogo.carregar())[BASE]
    assert sorted(regra["arquivos"]) == OS_CINCO and all(map(regra["reconhecer"], OS_CINCO)) and regra["rotulo"] == "Eleições"


def test_desligada_o_publicar_nao_pede_nada_e_o_site_sai_igual(publicar, tmp_path):
    def proibido(url, **opcoes):
        raise AssertionError(f"pedido ao TSE com a publicação desligada: {url}")
    e = publicar(proibido)
    assert e.rodaram == [*DECISOES, *FIM] and e.saidas["tse"] == {"publicar": "false"}
    assert (e.codigo, e.erros, list(e.registro), e.site_no_ar.pedidos, e.reprovadas()) == (0, [], ["ibge_pop_ano"], [], {})
    # Byte a byte, o que sai sem passo nenhum do Publicar.
    site.construir(coleta_com_serie()[0], catalogo.carregar(), tmp_path / "direto", execucao="1")
    assert e.site == arquivos(tmp_path / "direto") and sem_ele(e)


def test_isolar_e_recusado_com_a_publicacao_desligada(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(tse, "coletar", functools.partial(COLETAR, pedir=fora_do_ar))
    pasta = tmp_path / "coleta"
    pasta.mkdir()
    (pasta / "ibge.json").write_text(json.dumps(coleta()), encoding="utf-8")
    assert tse.main(["coletar", "--municipios", str(pasta / "ibge.json"), "--saida", str(tmp_path / "tse"), "--isolar", str(pasta)]) == 1
    assert "::error title=TSE, ErroDeRegras::--isolar só vale com publicacao: {site: true}" in capsys.readouterr().out
    assert not (pasta / "reprovadas.json").exists() and not (tmp_path / "tse").exists()
    # E uma reprovação dele não é aceita pelos passos seguintes.
    isoladas.registrar(pasta, "coleta", {BASE: {"erro": "x", "motivo": "y"}}, "agora")
    with pytest.raises(isoladas.ErroDeIsolamento, match="não estão em isoladas no catálogo"):
        isoladas.ler_reprovadas(pasta, catalogo.carregar())


@pytest.mark.parametrize("ci", [True, False])
def test_tse_recusado_enquanto_o_catalogo_nao_mandar(ci, tmp_path, monkeypatch, versao):
    if ci:
        monkeypatch.setenv("CI", "true")
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
    saida = tmp_path / "site"
    saida.mkdir()
    (saida / "index.html").write_text("site anterior", encoding="utf-8")
    with pytest.raises(site.ErroDePublicacao, match=r"--tse publica as eleições, e catalogo/tse.yaml tem publicacao: \{site: false\}"):
        site.construir(coleta(), catalogo.carregar(), saida, tse=versao)
    assert list(arquivos(saida)) == ["index.html"]


def test_publicar_e_conferir_nao_andam_juntas(tmp_path, ligada, versao, capsys):
    with pytest.raises(SystemExit):
        cli.main(["construir", "--coleta", "c", "--saida", str(tmp_path / "s"), "--tse", str(versao), "--tse-local", str(versao)])
    assert "not allowed with argument" in capsys.readouterr().err
    with pytest.raises(site.ErroDePublicacao, match="--tse e --tse-local não andam juntas"):
        site.construir(coleta(), catalogo.carregar(), tmp_path / "s", tse=versao, tse_local=versao)
    assert not (tmp_path / "s").exists()


# --- A cópia para o site --------------------------------------------------------------------------------------


def test_copia_so_os_cinco_arquivos_conferidos(tmp_path, ligada, versao):
    origem, destino = shutil.copytree(versao, tmp_path / "tse"), tmp_path / "site" / "dados" / "tse"
    # Um arquivo da origem, por candidato, esquecido na pasta: não pode ir junto.
    (origem / "votacao_candidato_munzona_2024.zip").write_bytes(b"FULANO DE TAL")
    (origem / "cache").mkdir()
    (origem / "cache" / "candidatos.csv").write_text("FULANO DE TAL", encoding="utf-8")
    dados = site_tse.carregar(origem)
    assert [PASTA + n for n in site_tse.copiar(origem, destino, dados)] == OS_CINCO
    assert arquivos(destino) == arquivos(versao)
    # O que foi publicado serve de entrada, e destino que já existe não é misturado nem sobrescrito.
    assert site_tse.carregar(destino).resumo_sha256 == dados.resumo_sha256 == rede.sha256((versao / "tse.json").read_bytes())
    with pytest.raises(site_tse.ErroTse, match="misturaria duas versões"):
        site_tse.copiar(origem, destino, dados)


@pytest.mark.parametrize("nome, estragar", [
    ("votacao.parquet", lambda b: b[:-1] + b"x"), ("partidos_2022.parquet", lambda b: b + b"x"), ("partidos_2024.parquet", lambda b: b""), ("partidos_2026.parquet", lambda b: b[1:]),
    # O tse.json não está na lista de arquivos dele mesmo: qualquer mudança conta.
    ("tse.json", lambda b: b.replace(b"2026-12-26T06:00:00Z", b"2026-12-27T06:00:00Z")), ("tse.json", lambda b: b + b"\n"),
])
def test_arquivo_que_muda_depois_de_carregar_nao_e_copiado(tmp_path, ligada, versao, nome, estragar):
    origem = shutil.copytree(versao, tmp_path / "tse")
    dados = site_tse.carregar(origem)
    antes = (origem / nome).read_bytes()
    (origem / nome).write_bytes(estragar(antes))
    assert (origem / nome).read_bytes() != antes
    with pytest.raises(site_tse.ErroTse, match=f"{nome}: mudou depois de conferido"):
        site_tse.copiar(origem, tmp_path / "destino", dados)
    assert not (tmp_path / "destino").exists()


def test_versao_inteira_trocada_depois_de_carregar_tambem_para(tmp_path, ligada, versao, versao_nova):
    """Os cinco arquivos conferem entre si, e não com o que as páginas mostram."""
    origem = shutil.copytree(versao, tmp_path / "tse")
    dados = site_tse.carregar(origem)
    shutil.copytree(versao_nova, origem, dirs_exist_ok=True)
    site_tse.carregar(origem)
    with pytest.raises(site_tse.ErroTse, match="tse.json: mudou depois de conferido"):
        site_tse.copiar(origem, tmp_path / "destino", dados)


# --- Ligada: a publicação -------------------------------------------------------------------------------------


def test_coleta_que_passa_leva_a_secao_e_os_cinco_arquivos(ligada, publicar, versao, tmp_path):
    e = publicar()
    assert e.rodaram == LIGADO and (e.codigo, e.erros, e.site_no_ar.pedidos) == (0, [], [])
    assert e.do_tse() == {PASTA + n: d for n, d in arquivos(versao).items()} and sorted(e.do_tse()) == OS_CINCO
    item = e.registro[BASE]
    assert (item["rotulo"], item["situacao"], item["execucao"], item["reprovada"]) == ("Eleições", "publicada", "1", None)
    assert item["arquivos"] == {n: {"sha256": rede.sha256(d), "bytes": len(d)} for n, d in e.do_tse().items()}
    assert json.loads(e.site["versao.json"])["tse"] == "publicadas, com os arquivos em dados/tse"
    # Só a versão publicada ganha o link e a comparação. A data do IBGE é mais nova: o sitemap não muda.
    cat, base = catalogo.carregar(), coleta_com_serie()[0]
    site.construir(base, cat, tmp_path / "sem", execucao="1")
    site.construir(base, cat, tmp_path / "local", execucao="1", tse_local=versao)
    sem, local = arquivos(tmp_path / "sem"), arquivos(tmp_path / "local")
    paginas = {n for n in sem if n.startswith("municipio/")}
    assert len(paginas) == 3 and all(sem_link(e.site[n], n.split("/")[1]) == local[n] != sem[n] for n in paginas) and local.keys() == sem.keys()
    assert {n for n in sem if e.site[n] != sem[n]} == paginas | {"versao.json", "consulta/index.html"}
    assert e.site.keys() - sem.keys() == set(OS_CINCO) | RECORTE


def test_publicar_e_o_que_roda_no_ci(ligada, tmp_path, monkeypatch, versao):
    monkeypatch.setenv("CI", "true")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    resultado = site.construir(coleta(), catalogo.carregar(), tmp_path / "s", tse=versao)
    assert resultado["tse"].startswith("publicadas") and resultado["isoladas"][BASE]["situacao"] == "publicada"


def test_revisao_na_origem_muda_sitemap_e_data_so_quando_publicada(ligada, tmp_path, versao_nova):
    cat = catalogo.carregar()
    montar = lambda nome, **opcoes: (site.construir(coleta(), cat, tmp_path / nome, **opcoes), arquivos(tmp_path / nome))[1]
    sem, local, publicado = montar("sem"), montar("local", tse_local=versao_nova), montar("publicado", tse=versao_nova)
    data = b"2027-01-15T02:30:00Z"
    assert local["sitemap.xml"] == sem["sitemap.xml"] and data not in local["sitemap.xml"] and data not in local[SANTOS]
    # Todas as páginas de município, e só elas: a inicial e as de UF não mostram as eleições.
    assert publicado["sitemap.xml"].count(b"<lastmod>" + data + b"</lastmod>") == len(coleta()["municipios"]) == 3
    assert b'"dateModified":"' + data + b'"' in publicado[SANTOS].replace(b" ", b"")
    assert blocos(sem_link(publicado[SANTOS]).decode("utf-8")) == blocos(local[SANTOS].decode("utf-8"))
    assert "baixados em 16/01/2027" in blocos(publicado[SANTOS].decode("utf-8"))[1]


def test_alteracao_do_municipio_e_a_mais_nova_entre_todas(ligada, versao, versao_nova):
    fontes, antiga, nova = coleta()["fontes"], site_tse.carregar(versao), site_tse.carregar(versao_nova)
    assert site_tse.ultima_alteracao(antiga) == "2026-10-03T02:30:00Z" and site_tse.ultima_alteracao(nova) == "2027-01-15T02:30:00Z"
    assert site.alteracao_municipio(fontes, None, tse=antiga) == site.alteracao_municipio(fontes, None) > "2026-10-03T02:30:00Z"
    assert site.alteracao_municipio(fontes, None, tse=nova) == "2027-01-15T02:30:00Z"
    # 23h30 de Brasília são 2h30 do dia seguinte em UTC: a ordem é a do instante, e não a do texto.
    outra = copy.deepcopy(nova.fontes)
    outra["correspondencia"]["tabela"]["last_modified"] = "Thu, 14 Jan 2027 23:45:00 -0300"
    assert site_tse.ultima_alteracao(copy.replace(nova, fontes=outra)) == "2027-01-15T02:45:00Z"


def test_arquivos_passam_pelo_limite_do_site(tmp_path, ligada, versao):
    cat = copy.deepcopy(catalogo.carregar())
    cat["limites"]["arquivo_mib"] = 0.0001
    with pytest.raises(site.ErroDeLimite, match="dados/tse/votacao.parquet"):
        site.construir(coleta(), cat, tmp_path / "site", tse=versao)


def test_publicadas_com_as_outras_bases_cabem_na_pagina(ligada, tmp_path, monkeypatch, versao):
    for modulo, nome in ((pib, "pib.yaml"), (agropecuaria, "agropecuaria.yaml"), (educacao_no_ar, "educacao.yaml"), (cnes, "cnes.yaml")):
        ligar(tmp_path, monkeypatch, modulo, nome)
    resultado = site.construir(coleta(), catalogo.carregar(), tmp_path / "s", tse=versao, cnes=cnes_sintetico(tmp_path / "cnes"), pib=pib_sintetico(tmp_path / "pib"),
                               agropecuaria=agro_sintetica(tmp_path / "agro"), educacao=educacao_sintetica(tmp_path / "edu", anos=(2024, 2025)))
    assert {b: i["situacao"] for b, i in resultado["isoladas"].items()} == dict.fromkeys(("ibge_pib_municipios", "ibge_agropecuaria", "ms_cnes", BASE, "inep_educacao"), "publicada")
    assert resultado["tamanho"]["maior_pagina_bytes"] < 100_000
    Pagina((tmp_path / "s" / SANTOS).read_text(encoding="utf-8"))


# --- Ligada: a fonte falha ------------------------------------------------------------------------------------


@pytest.mark.parametrize("fonte, erro, motivo", FALHAS, ids=["fora_do_ar", "recusa", "html_no_lugar_do_zip", "zip_sem_o_comeco", "sem_data"])
def test_falha_da_fonte_mantem_a_versao_que_esta_no_ar(fonte, erro, motivo, ligada, publicar, versao_nova):
    publicar.versao = versao_nova
    antes = publicar()
    site_antes, registro_antes = antes.site, antes.registro[BASE]
    e = publicar(fonte, coleta=SEMANA_SEGUINTE)
    # O passo não para o job: os seguintes rodam, e a reprovação fica na pasta da coleta.
    assert e.rodaram == LIGADO and f"::warning title=Base reprovada: {BASE}::{motivo}" in e.log
    assert (e.reprovadas()[BASE]["erro"], e.reprovadas()[BASE]["etapa"]) == (erro, "coleta") and e.reprovadas()[BASE]["motivo"].startswith(motivo)
    assert not (e.pasta / "build" / "tse").exists()
    # Os cinco arquivos vêm do site, um pedido para cada um, conferidos com o manifesto, e vão para o novo iguais byte a byte.
    assert e.pedidos_ao_site() == OS_CINCO and e.do_tse() == {n: site_antes[n] for n in OS_CINCO}
    assert all(e.site[n] == site_antes[n] for n in RECORTE)
    assert re.search(rb'"mantida":\s*true', e.site["consulta/index.html"])
    # As páginas saem deles, com a data da coleta da versão, e não a desta execução. O sitemap também não anda.
    assert blocos(e.pagina()) == blocos(site_antes[SANTOS].decode("utf-8")) and len(blocos(e.pagina())) == 2 and "baixados em 16/01/2027" in blocos(e.pagina())[1]
    assert e.site["sitemap.xml"].count(b"<lastmod>2027-01-15T02:30:00Z</lastmod>") == 3
    assert json.loads(e.site["versao.json"])["tse"] == "mantidas como estavam no site, com os arquivos em dados/tse"
    item = e.registro[BASE]
    assert (item["situacao"], item["arquivos"], item["execucao"], item["coletado_em"]) == ("mantida", registro_antes["arquivos"], "1", registro_antes["coletado_em"])
    # O resto não reprova junto, e a execução fica vermelha com uma linha só, que diz o que houve e o que foi ao ar.
    assert (e.registro["ibge_pop_ano"]["situacao"], e.registro["ibge_pop_ano"]["execucao"], e.codigo) == ("publicada", "2", 1)
    assert e.erros == [f"::error::Eleições ({BASE}) reprovou na coleta, e o resto do site foi publicado; o site saiu com a versão anterior dela, coletada em "
                       f"07/11/2026, igual byte a byte à registrada no manifesto. Motivo: {item['reprovada']['motivo']}"]


def test_falha_que_se_repete_mantem_a_mesma_versao_e_a_volta_publica(ligada, publicar):
    primeira = publicar().do_tse()
    for _ in range(2):
        e = publicar(recusa)
        assert (e.registro[BASE]["execucao"], e.registro[BASE]["situacao"], e.codigo) == ("1", "mantida", 1) and e.do_tse() == primeira
    e = publicar()
    assert (e.codigo, e.registro[BASE]["situacao"], e.registro[BASE]["execucao"], e.reprovadas()) == (0, "publicada", "4", {})


def test_falha_na_primeira_publicacao_deixa_o_site_sem_elas(ligada, publicar, tmp_path):
    e = publicar(fora_do_ar)
    # O site é, byte a byte, o que sairia sem TSE nenhum, e nada é pedido ao que está no ar.
    site.construir(coleta_com_serie()[0], catalogo.carregar(), tmp_path / "sem", execucao="1")
    assert e.site == arquivos(tmp_path / "sem") and e.site_no_ar.pedidos == [] and sem_ele(e)
    assert (e.registro[BASE]["situacao"], e.registro[BASE]["ultima_publicada"]) == ("fora", None)
    assert e.codigo == 1 and len(e.erros) == 1 and "o site saiu sem ela, porque o manifesto da última publicação não tem versão desta base no site" in e.erros[0]


@pytest.mark.parametrize("trocas, porque", [
    ({PASTA + "votacao.parquet": resposta(b"outro")}, "a cópia de dados/tse/votacao.parquet no site não confere com o manifesto"),
    ({PASTA + "partidos_2024.parquet": resposta(b"Not Found", status=404)}, "o site respondeu HTTP 404 para https://.*partidos_2024.parquet"),
    ({PASTA + "tse.json": rede.ErroDeRede("timeout")}, r"o site não respondeu para dados/tse/tse.json \(timeout\)"),
])
def test_copia_que_nao_confere_tira_o_tse_e_nada_mais(trocas, porque, ligada, publicar):
    publicar()
    e = publicar(recusa, trocas=trocas)
    item = e.registro[BASE]
    assert item["situacao"] == "fora" and re.search(porque, item["porque"]) and item["ultima_publicada"]["execucao"] == "1"
    assert sem_ele(e) and set(SERIE) <= set(e.site) and e.codigo == 1
    # Nem a parte que conferia fica à mão do build.
    assert set(arquivos(e.pasta / "build" / "mantidos")) == {"mantidas.json"}


def eleicao_nova(regras):
    """A revisão de quando sai a eleição de 2028: a lista de arquivos muda junto."""
    velha = regras["eleicoes"][2024]
    regras["eleicoes"][2028] = copy.deepcopy(velha) | {"turnos": {t: v | {"data": v["data"].replace("2024", "2028"), "codigos": {str(9000 + t): lista for lista in v["codigos"].values()}}
                                                                 for t, v in copy.deepcopy(velha["turnos"]).items()}}


@pytest.mark.parametrize("mudar, porque", [
    (lambda r: r["ressalvas"].append("Ressalva nova."), "não serve para a página de hoje .*ressalvas diverge de catalogo/tse.yaml"),
    (eleicao_nova, "não serve para a página de hoje .*as eleições não são as de catalogo/tse.yaml"),
])
def test_catalogo_que_mudou_desde_a_ultima_publicacao_o_tira_sem_parar_o_site(mudar, porque, ligada, publicar, tmp_path, monkeypatch):
    """O catálogo já foi atualizado, e a coleta nova falha: a versão que está no ar não é mais a que ele descreve."""
    publicar()
    regras = yaml.safe_load(tse.CATALOGO.read_text(encoding="utf-8"))
    mudar(regras)
    (tmp_path / "novo.yaml").write_text(yaml.safe_dump(regras, allow_unicode=True, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr(tse, "CATALOGO", tmp_path / "novo.yaml")
    e = publicar(fora_do_ar)
    item = e.registro[BASE]
    assert item["situacao"] == "fora" and re.search(porque, item["porque"]) and item["ultima_publicada"]["execucao"] == "1"
    assert sem_ele(e) and set(arquivos(e.pasta / "build" / "mantidos")) == {"mantidas.json"}
    assert e.codigo == 1 and "o site saiu sem ela" in e.erros[0] and e.registro["ibge_pop_ano"]["situacao"] == "publicada"


# --- O manifesto não escolhe caminhos -------------------------------------------------------------------------


@pytest.mark.parametrize("caminho", [
    "dados/tse/../../index.html", "dados/tse\\votacao.parquet", "/dados/tse/votacao.parquet", "dados/tse//votacao.parquet", "dados/tse/votacao.parquet\n", "dados/tse/VOTACAO.parquet",
    "dados/tse/partidos_2020.parquet", "dados/tse/candidatos.parquet", "C:/dados/tse/votacao.parquet", "dados/ibge/populacao.parquet", "tse.json", "dados/tse/", "",
])
def test_caminho_fora_da_lista_nao_e_reconhecido_nem_pedido(caminho, ligada, publicar):
    assert not isoladas.bases(catalogo.carregar())[BASE]["reconhecer"](caminho)
    publicar()
    registro = ler(publicar.manifesto_dir / "publicado.json")
    registro["bases"][BASE]["arquivos"][caminho] = {"sha256": "0" * 64, "bytes": 1}
    (publicar.manifesto_dir / "publicado.json").write_text(json.dumps(registro), encoding="utf-8")
    e = publicar(recusa)
    assert e.registro[BASE]["situacao"] == "fora" and "não são os que ela põe no site hoje" in e.registro[BASE]["porque"]
    assert e.site_no_ar.pedidos == [] and sem_ele(e)


@pytest.mark.parametrize("falta", OS_CINCO)
def test_manifesto_com_arquivo_a_menos_tira_o_tse(falta, ligada, publicar):
    publicar()
    registro = ler(publicar.manifesto_dir / "publicado.json")
    del registro["bases"][BASE]["arquivos"][falta]
    (publicar.manifesto_dir / "publicado.json").write_text(json.dumps(registro), encoding="utf-8")
    e = publicar(recusa)
    assert e.registro[BASE]["situacao"] == "fora" and re.search(f"falta (o arquivo declarado )?{falta.removeprefix(PASTA)}", e.registro[BASE]["porque"]) and sem_ele(e)


# --- As outras bases ------------------------------------------------------------------------------------------


def test_pib_e_tse_reprovam_cada_um_por_si(ligada, publicar, tmp_path, monkeypatch):
    ligar(tmp_path, monkeypatch, pib, "pib.yaml")
    monkeypatch.setattr(pib, "coletar", functools.partial(pib.coletar, pedir=fora_do_ar))
    e = publicar()
    assert {b: i["situacao"] for b, i in e.registro.items()} == {"ibge_pop_ano": "publicada", "ibge_pib_municipios": "fora", BASE: "publicada"}
    e = publicar(recusa)
    assert set(e.reprovadas()) == {"ibge_pib_municipios", BASE} and e.registro[BASE]["situacao"] == "mantida" and len(e.erros) == 2


def test_desligar_depois_de_publicado_o_tira_e_guarda_o_registro(ligada, publicar, monkeypatch, desligadas):
    publicar()
    ligado = tse.CATALOGO
    monkeypatch.setattr(tse, "CATALOGO", desligadas["tse.yaml"])
    e = publicar(recusa)
    assert (e.codigo, e.erros) == (0, []) and sem_ele(e) and PASSO not in e.rodaram
    assert (e.registro[BASE]["situacao"], e.registro[BASE]["porque"]) == ("fora", "o catálogo não a publica mais")
    monkeypatch.setattr(tse, "CATALOGO", ligado)
    assert publicar().registro[BASE]["situacao"] == "publicada"


# --- Só a fonte é isolada -------------------------------------------------------------------------------------


@pytest.fixture
def comando(tmp_path, monkeypatch):
    """`coletar --isolar` com o país e a origem de test_tse, e a publicação ligada."""
    fonte, pasta, caminho = pequena.Fonte(), tmp_path / "coleta", tmp_path / "tse.yaml"
    caminho.write_text(yaml.safe_dump(fonte.regras | {"publicacao": {"site": True}}, allow_unicode=True, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr(tse, "CATALOGO", caminho)
    pasta.mkdir()
    (pasta / "ibge.json").write_text(json.dumps({"municipios": [{"codigo": c, "uf": uf, "nome": nome} for c, (uf, nome) in pequena.MUNICIPIOS.items()]}), encoding="utf-8")
    isoladas.registrar(pasta, "coleta", REPROVACAO, "antes")

    def rodar(origem):
        with monkeypatch.context() as m:
            m.setattr(tse, "coletar", functools.partial(COLETAR, pedir=origem))
            return tse.main(["coletar", "--municipios", str(pasta / "ibge.json"), "--saida", str(tmp_path / "tse"), "--isolar", str(pasta)])
    return rodar, pasta


def test_reprovacao_junta_com_as_outras_e_sai_quando_a_coleta_passa(comando, tmp_path, capsys):
    rodar, pasta = comando
    assert rodar(fora_do_ar) == 0 and f"::warning title=Base reprovada: {BASE}::" in capsys.readouterr().out
    reprovadas = ler(pasta / "reprovadas.json")
    assert list(reprovadas) == ["ibge_pop_ano", BASE] and reprovadas["ibge_pop_ano"]["em"] == "antes"
    # A coleta que passa tira a reprovação que uma rodada anterior deixou, e só a dela.
    assert rodar(pequena.Fonte()) == 0 and "::warning" not in capsys.readouterr().out
    assert list(ler(pasta / "reprovadas.json")) == ["ibge_pop_ano"]
    # Nada bruto no disco do runner, e o que a coleta aceita, a página também aceita.
    assert sorted(PASTA + n for n in arquivos(tmp_path / "tse")) == OS_CINCO and site_tse.carregar(tmp_path / "tse")


def test_nova_totalizacao_reprova_no_meio_da_coleta_e_e_isolada(comando, tmp_path):
    rodar, pasta = comando
    def totalizar(detalhe, partidos):
        linha = pequena.achar(detalhe, "presidente", pequena.SP)
        linha["QT_APTOS"], linha["QT_ABSTENCOES"] = linha["QT_APTOS"] + 1, linha["QT_ABSTENCOES"] + 1
    assert rodar(pequena.Fonte(mexer=pequena.so(2026, totalizar))) == 0 and not (tmp_path / "tse").exists()
    assert "Se a Justiça totalizou de novo" in ler(pasta / "reprovadas.json")[BASE]["motivo"]


def test_o_que_nao_e_falha_da_fonte_continua_parando(comando, monkeypatch, capsys):
    rodar, pasta = comando
    antes = (pasta / "reprovadas.json").read_bytes()
    # Regra do catálogo: nem a coleta nem os passos seguintes seguem.
    certo = tse.CATALOGO.read_text(encoding="utf-8")
    tse.CATALOGO.write_text(certo.replace("versao: 1", "versao: 2"), encoding="utf-8")
    assert rodar(fora_do_ar) == 1 and "::error title=TSE, ErroDeRegras::" in capsys.readouterr().out
    with pytest.raises(tse.ErroDeRegras):
        isoladas.bases(catalogo.carregar())
    tse.CATALOGO.write_text(certo, encoding="utf-8")
    # A lista de municípios, que é da coleta do IBGE, ainda que o erro seja de contrato.
    lista = (pasta / "ibge.json").read_text(encoding="utf-8")
    for ruim in ("{", '{"municipios": []}'):
        (pasta / "ibge.json").write_text(ruim, encoding="utf-8")
        assert rodar(fora_do_ar) == 1 and "::error title=TSE, ErroDeContrato::" in capsys.readouterr().out
    (pasta / "ibge.json").write_text(lista, encoding="utf-8")
    # Erro do programa, no meio da coleta.
    monkeypatch.setattr(tse, "tabela_votacao", lambda *a: {}["chave"])
    with pytest.raises(KeyError):
        rodar(pequena.Fonte())
    assert (pasta / "reprovadas.json").read_bytes() == antes


# --- Estados que o build não espera ---------------------------------------------------------------------------


def test_build_que_o_esquece_ou_muda_a_copia_para(ligada, publicar, tmp_path):
    publicar()
    e = publicar(recusa)
    base, mantidos, cat = coleta_com_serie()[0], e.pasta / "build" / "mantidos", catalogo.carregar()
    reprovadas = isoladas.ler_reprovadas(e.pasta / "build" / "coleta", cat)
    # Reprovou, e --tse não veio: as páginas ainda saem da versão mantida, e não diferentes dos arquivos.
    site.construir(base, cat, tmp_path / "s0", execucao="2", reprovadas=reprovadas, mantidos=mantidos)
    assert arquivos(tmp_path / "s0") == e.site
    # Um arquivo mantido mudou entre a conferência e o build.
    (mantidos / PASTA / "votacao.parquet").write_bytes(b"x")
    with pytest.raises(isoladas.ErroDeIsolamento, match="dados/tse/votacao.parquet mudou entre a conferência com o manifesto e o build"):
        site.construir(base, cat, tmp_path / "s1", reprovadas=reprovadas, mantidos=mantidos, tse=tmp_path / "tse")
    # Não reprovou, e o build não recebeu --tse: a base não some em silêncio.
    limpos = tmp_path / "limpos"
    isoladas.registrar(tmp_path, "coleta", {}, "agora")
    isoladas.manter(tmp_path, cat, tmp_path / "nao-existe.json", limpos, pedir=SiteNoAr(None))
    with pytest.raises(isoladas.ErroDeIsolamento, match=f"{BASE} não reprovou, e o build não gravou os arquivos dela"):
        site.construir(base, cat, tmp_path / "s2", mantidos=limpos)


# --- publicar.yml ---------------------------------------------------------------------------------------------


def posicao(passos, trecho):
    (achado,) = [i for i, p in enumerate(passos) if trecho in p.get("run", "")]
    return achado


def test_o_publicar_so_o_coleta_quando_o_catalogo_manda():
    passos = passos_do("construir")
    decide, coletar_ = posicao(passos, "pipeline.tse publicacao"), posicao(passos, "pipeline.tse coletar")
    assert passos[decide] == {"name": DECIDE, "id": "tse", "run": 'python -m pipeline.tse publicacao >> "$GITHUB_OUTPUT"'}
    assert passos[coletar_] == {"name": PASSO, "if": "steps.tse.outputs.publicar == 'true'",
                                "run": "python -m pipeline.tse coletar --municipios build/coleta/ibge.json --saida build/tse --isolar build/coleta"}
    # A lista de municípios vem antes; a versão no ar e o site, depois.
    ordem = [posicao(passos, "pipeline coletar"), decide, coletar_, posicao(passos, "pipeline manter"), posicao(passos, "pipeline construir")]
    assert ordem == sorted(ordem)
    # Fora desses dois passos e do site, nenhum outro, em job nenhum, fala do TSE: nada dele vira artefato, cache ou Release.
    for job in ("construir", "publicar", "conferir"):
        for passo in passos_do(job):
            if re.search(r"\btse\b", json.dumps(passo).lower()):
                assert passo in (passos[decide], passos[coletar_]) or passo["name"] == "Site", passo


def test_o_site_o_recebe_pela_variavel_e_so_com_a_decisao():
    passos = passos_do("construir")
    passo = passos[posicao(passos, "pipeline construir")]
    assert passo["env"]["PUBLICAR_TSE"] == "${{ steps.tse.outputs.publicar }}" and "${{" not in passo["run"] and "if" not in passo
    linhas = passo["run"].splitlines()
    assert linhas[10:12] == ["tse=()", 'if [ "$PUBLICAR_TSE" = "true" ]; then tse=(--tse build/tse); fi']
    (comando,) = [l for l in linhas if l.startswith("python -m pipeline construir ")]
    assert ' "${tse[@]}"' in comando
    assert passo["run"].count("--tse") == 1 and "--tse-local" not in passo["run"]
