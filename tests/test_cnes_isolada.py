"""A publicação do CNES, e ele como base isolada: se a coleta reprova, o resto do site é publicado, ele fica
com a versão que está no ar, e a execução termina vermelha.

As execuções seguem o próprio publicar.yml, com o executor de test_educacao_isolada.py: os passos são lidos dele, com as
condições e os comandos. O OpenDataSUS e o site no ar são falsos. Aqui as bases partem todas desligadas, em cópias do catálogo, e os testes
ligam as que usam. Sem rede e sem requirements-sih.txt.
"""
import copy
import functools
import json
import re
import shutil
import types
from pathlib import Path

import pytest
import test_cnes as pequena
import yaml
from conftest import resposta
from test_cnes import PESSOAIS
from test_educacao_isolada import DECISOES, FIM, SEMANA_SEGUINTE, Publicar, copia_do_catalogo, passos_do
from test_isoladas import REPROVACAO, SERIE, SiteNoAr, arquivos, ler
from test_populacao_por_ano import coleta_com_serie
from test_site import coleta
from test_site_agropecuaria import agro_sintetica
from test_site_cnes import cnes_sintetico
from test_site_educacao import educacao_sintetica
from test_site_pib import Pagina, ligar, pib_sintetico

from pipeline import __main__ as cli
from pipeline import agropecuaria, catalogo, cnes, educacao_no_ar, isoladas, pib, projeto, rede, site, site_cnes

# Cada teste liga só a base de que precisa: todas partem desligadas, qualquer que seja a chave no repositório.
pytestmark = pytest.mark.usefixtures("desligadas")

RAIZ = Path(__file__).resolve().parent.parent
BASE, PASTA = "ms_cnes", "dados/cnes/"
RESUMO, LEITOS, ESTABELECIMENTOS = (PASTA + n for n in ("cnes.json", "leitos.parquet", "estabelecimentos.parquet"))
OS_TRES = sorted([RESUMO, LEITOS, ESTABELECIMENTOS])
REGRAS = cnes.carregar_regras()
SANTOS = "municipio/3548500/index.html"
COLETAR = cnes.coletar
PASSO = "CNES: coleta e contrato"
LIGADO = [*DECISOES[:3], PASSO, *DECISOES[3:], *FIM]
DE_2025, DE_2027 = (f"{cnes.S3}Leitos_SUS/Leitos_csv_{ano}.zip" for ano in (2025, 2027))


# --- O OpenDataSUS de mentira ---------------------------------------------------------------------------------


def fora_do_ar(url, **opcoes):
    raise rede.ErroDeRede(f"{url} não respondeu após 3 tentativas (HTTP 503)")


def recusa(url, **opcoes):
    """O S3 responde 403 a tudo: é também o que ele diz do arquivo que não existe, como o do ano seguinte."""
    return resposta(b"<Error><Code>AccessDenied</Code></Error>", status=403)


def ano_novo(url, metodo="GET", **opcoes):
    """Saiu o arquivo de leitos de 2027, e o catálogo ainda não o conhece."""
    assert (metodo, url) == ("HEAD", DE_2027)
    return resposta(b"")


def responde(corpo, data):
    def origem(url, metodo="GET", **opcoes):
        return recusa(url) if metodo == "HEAD" else resposta(corpo, cabecalhos={"Last-Modified": data} if data else {})
    return origem


# Um .zip que perdeu o começo: o leitor tenta ir para antes do byte zero, e o erro dele não é o de .zip estragado.
SEM_O_COMECO = pequena.Origem().arquivos["Leitos_SUS/Leitos_csv_2025.zip"][0][40:]
DATA = "Mon, 21 Dec 2026 02:32:06 GMT"
FALHAS = [
    (fora_do_ar, "ErroDeRede", f"{DE_2027} não respondeu após 3 tentativas (HTTP 503)"),
    (recusa, "ErroDeContrato", f"CNES: HTTP 403 em {DE_2025}"),
    (ano_novo, "ErroDeContrato", f"CNES: a origem já tem o arquivo de leitos de 2027 ({DE_2027})"),
    (responde(b"<html>manutencao</html>", DATA), "ErroDeContrato", "CNES: leitos de 2025: o arquivo da origem não abre (BadZipFile"),
    (responde(SEM_O_COMECO, DATA), "ErroDeContrato", "CNES: leitos de 2025: o arquivo da origem não abre (ValueError"),
    (responde(b"x", None), "ErroDeContrato", f"CNES: {DE_2025} sem cabeçalho Last-Modified válido"),
]


@pytest.fixture(autouse=True)
def fora_do_ci(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)


@pytest.fixture(scope="module")
def versao(tmp_path_factory):
    """O que a coleta grava quando passa."""
    return cnes_sintetico(tmp_path_factory.mktemp("cnes") / "cnes")


def modificada(quando, dia, coletado):
    """A versão em que a origem trocou o cadastro em `quando`, que em Brasília é `dia`."""
    def mudar(resumo):
        for fonte in resumo["fontes"].values():
            fonte["last_modified"] = "Fri, 02 Oct 2026 02:00:00 GMT"
        resumo["fontes"]["estabelecimentos"]["last_modified"], resumo["estabelecimentos"]["posicao_em"] = quando, dia
        resumo["coletado_em"] = coletado
    return mudar


@pytest.fixture(scope="module")
def versao_nova(tmp_path_factory):
    """Modificada na origem depois da coleta do IBGE que as outras páginas usam: é ela que manda na data de cada página."""
    return cnes_sintetico(tmp_path_factory.mktemp("cnes") / "cnes", modificada("Fri, 15 Jan 2027 02:30:00 GMT", "2027-01-14", "2027-01-17T01:00:00Z"))


@pytest.fixture(scope="module")
def versao_antiga(tmp_path_factory):
    """Modificada antes de tudo o que as páginas usam: publicá-la não muda a data de nenhuma."""
    return cnes_sintetico(tmp_path_factory.mktemp("cnes") / "cnes", modificada("Sat, 03 Oct 2026 02:30:00 GMT", "2026-10-02", "2026-12-25T06:00:00Z"))


@pytest.fixture
def ligada(tmp_path, monkeypatch):
    """O catálogo do CNES com publicacao.site: true, só para o teste."""
    ligar(tmp_path, monkeypatch, cnes, "cnes.yaml")


class Execucoes(Publicar):
    """O Publicar inteiro, do passo que consulta os catálogos até o site. `fonte` é None (a coleta passa e grava `versao`) ou o
    que o OpenDataSUS responde. A educação fica desligada, e por isso o INEP é de enfeite."""

    def __init__(self, raiz, monkeypatch, capsys, versao):
        self.raiz, self.mp, self.capsys, self.versao = raiz, monkeypatch, capsys, versao
        self.numero, self.no_ar_dir, self.manifesto_dir, self.cache = 0, raiz / "vazio", None, {}
        self.no_ar_dir.mkdir(parents=True)
        self.inep, self.consultar = types.SimpleNamespace(falhar=None, pedidos=[]), educacao_no_ar.consultar

    def __call__(self, fonte=None, **opcoes):
        def coletar(municipios, saida, cache, regras):
            assert cache is None                                 # o cadastro tem nome e contato de pessoas: nada dele fica no disco
            shutil.copytree(self.versao, saida)
            return ler(Path(saida) / "cnes.json")
        self.mp.setattr(cnes, "coletar", functools.partial(COLETAR, pedir=fonte) if fonte else coletar)
        return super().__call__(**opcoes)

    def do_cnes(self):
        return {n: d for n, d in self.site.items() if n.startswith(PASTA)}

    def pedidos_ao_site(self):
        return sorted(u.split("?manter=")[0].removeprefix(projeto.SITE) for u, _ in self.site_no_ar.pedidos)


@pytest.fixture
def publicar(tmp_path, monkeypatch, capsys, versao):
    return Execucoes(tmp_path / "execucoes", monkeypatch, capsys, versao)


def blocos(html):
    """A seção do CNES e o bloco dele em Fonte e método."""
    return re.findall(r'<section class="cnes".*?</section>|<section class="fonte__bloco" aria-labelledby="f-cnes">.*?</section>', html, re.S)


def sem_ele(execucao):
    return not execucao.do_cnes() and not blocos(execucao.pagina()) and "cnes" not in json.loads(execucao.site["versao.json"])


# --- Desligada: nada muda -------------------------------------------------------------------------------------


def test_ligada_no_repositorio():
    assert REGRAS["publicacao"] == {"site": True} and list(cnes.isolada(REGRAS)) == [BASE]
    assert REGRAS["base"]["id"] == cnes.BASE == BASE and cnes.pasta_no_site(REGRAS) + "/" == PASTA


def test_desligada_fica_fora_das_bases_isoladas():
    cat, regras = catalogo.carregar(), cnes.carregar_regras()
    assert regras["publicacao"] == {"site": False} and cnes.isolada(regras) == {} and isoladas.bases(cat) == cat["isoladas"]


def test_comando_publicacao_diz_o_que_o_catalogo_manda(ligada, capsys):
    assert cnes.main(["publicacao"]) == 0 and capsys.readouterr().out == "publicar=true\n"


def test_desligada_o_publicar_nao_pede_nada_e_o_site_sai_igual(publicar, tmp_path):
    def proibido(url, **opcoes):
        raise AssertionError(f"pedido ao OpenDataSUS com a publicação desligada: {url}")
    e = publicar(proibido)
    assert e.rodaram == [*DECISOES, *FIM] and e.saidas["cnes"] == {"publicar": "false"}
    assert (e.codigo, e.erros, list(e.registro), e.site_no_ar.pedidos, e.reprovadas()) == (0, [], ["ibge_pop_ano"], [], {})
    # Byte a byte, o que sai sem passo nenhum do Publicar.
    site.construir(coleta_com_serie()[0], catalogo.carregar(), tmp_path / "direto", execucao="1")
    assert e.site == arquivos(tmp_path / "direto") and sem_ele(e)


def test_isolar_e_recusado_com_a_publicacao_desligada(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cnes, "coletar", functools.partial(COLETAR, pedir=fora_do_ar))
    pasta = tmp_path / "coleta"
    pasta.mkdir()
    (pasta / "ibge.json").write_text(json.dumps(coleta()), encoding="utf-8")
    assert cnes.main(["coletar", "--municipios", str(pasta / "ibge.json"), "--saida", str(tmp_path / "cnes"), "--isolar", str(pasta)]) == 1
    assert "::error title=CNES, ErroDeRegras::--isolar só vale com publicacao: {site: true}" in capsys.readouterr().out
    assert not (pasta / "reprovadas.json").exists() and not (tmp_path / "cnes").exists()
    # E uma reprovação dele não é aceita pelos passos seguintes.
    isoladas.registrar(pasta, "coleta", {BASE: {"erro": "x", "motivo": "y"}}, "agora")
    with pytest.raises(isoladas.ErroDeIsolamento, match="não estão em isoladas no catálogo"):
        isoladas.ler_reprovadas(pasta, catalogo.carregar())


@pytest.mark.parametrize("ci", [True, False])
def test_cnes_recusado_enquanto_o_catalogo_nao_mandar(ci, tmp_path, monkeypatch, versao):
    if ci:
        monkeypatch.setenv("CI", "true")
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
    saida = tmp_path / "site"
    saida.mkdir()
    (saida / "index.html").write_text("site anterior", encoding="utf-8")
    with pytest.raises(site.ErroDePublicacao, match=r"--cnes publica o CNES, e catalogo/cnes.yaml tem publicacao: \{site: false\}"):
        site.construir(coleta(), catalogo.carregar(), saida, cnes=versao)
    assert list(arquivos(saida)) == ["index.html"]


def test_publicar_e_conferir_nao_andam_juntas(tmp_path, ligada, versao, capsys):
    with pytest.raises(SystemExit):
        cli.main(["construir", "--coleta", "c", "--saida", str(tmp_path / "s"), "--cnes", str(versao), "--cnes-local", str(versao)])
    assert "not allowed with argument" in capsys.readouterr().err
    with pytest.raises(site.ErroDePublicacao, match="--cnes e --cnes-local não andam juntas"):
        site.construir(coleta(), catalogo.carregar(), tmp_path / "s", cnes=versao, cnes_local=versao)
    assert not (tmp_path / "s").exists()


# --- A cópia para o site --------------------------------------------------------------------------------------


def test_copia_so_os_tres_arquivos_conferidos(tmp_path, versao):
    origem, destino = shutil.copytree(versao, tmp_path / "cnes"), tmp_path / "site" / "dados" / "cnes"
    # O cadastro da origem, com nome e telefone, esquecido na pasta: não pode ir junto.
    (origem / "cnes_estabelecimentos_csv.zip").write_bytes(pequena.Origem().arquivos["CNES/cnes_estabelecimentos_csv.zip"][0])
    (origem / "cache").mkdir()
    (origem / "cache" / "cnes_estabelecimentos.csv").write_text(";".join(PESSOAIS), encoding="utf-8")
    dados = site_cnes.carregar(origem)
    assert [PASTA + n for n in site_cnes.copiar(origem, destino, dados)] == OS_TRES and sorted(PASTA + n for n in arquivos(destino)) == OS_TRES
    assert arquivos(destino) == arquivos(versao) and not any(p.encode() in b for b in arquivos(destino).values() for p in PESSOAIS)
    # O que foi publicado serve de entrada, e destino que já existe não é misturado nem sobrescrito.
    assert site_cnes.carregar(destino).resumo_sha256 == dados.resumo_sha256 == rede.sha256((versao / "cnes.json").read_bytes())
    with pytest.raises(site_cnes.ErroCnes, match="misturaria duas versões"):
        site_cnes.copiar(origem, destino, dados)


@pytest.mark.parametrize("nome, estragar", [
    ("leitos.parquet", lambda b: b[:-1] + b"x"), ("estabelecimentos.parquet", lambda b: b + b"x"), ("leitos.parquet", lambda b: b""),
    # O cnes.json não está na lista de arquivos dele mesmo: qualquer mudança conta.
    ("cnes.json", lambda b: b.replace(b"2026-12-25T06:00:00Z", b"2026-12-26T06:00:00Z")), ("cnes.json", lambda b: b + b"\n"),
])
def test_arquivo_que_muda_depois_de_carregar_nao_e_copiado(tmp_path, versao, nome, estragar):
    origem = shutil.copytree(versao, tmp_path / "cnes")
    dados = site_cnes.carregar(origem)
    antes = (origem / nome).read_bytes()
    (origem / nome).write_bytes(estragar(antes))
    assert (origem / nome).read_bytes() != antes
    with pytest.raises(site_cnes.ErroCnes, match=f"{nome}: mudou depois de conferido"):
        site_cnes.copiar(origem, tmp_path / "destino", dados)
    assert not (tmp_path / "destino").exists()


def test_versao_inteira_trocada_depois_de_carregar_tambem_para(tmp_path, versao, versao_nova):
    """Os três arquivos conferem entre si, e não com o que as páginas mostram."""
    origem = shutil.copytree(versao, tmp_path / "cnes")
    dados = site_cnes.carregar(origem)
    shutil.copytree(versao_nova, origem, dirs_exist_ok=True)
    site_cnes.carregar(origem)
    with pytest.raises(site_cnes.ErroCnes, match="cnes.json: mudou depois de conferido"):
        site_cnes.copiar(origem, tmp_path / "destino", dados)


# --- Ligada: a publicação -------------------------------------------------------------------------------------


def test_coleta_que_passa_leva_a_secao_e_os_tres_arquivos(ligada, publicar, versao_antiga, tmp_path):
    publicar.versao = versao_antiga
    e = publicar()
    assert e.rodaram == LIGADO and (e.codigo, e.erros, e.site_no_ar.pedidos) == (0, [], [])
    assert e.do_cnes() == {PASTA + n: d for n, d in arquivos(versao_antiga).items()} and sorted(e.do_cnes()) == OS_TRES
    item = e.registro[BASE]
    assert (item["rotulo"], item["situacao"], item["execucao"], item["reprovada"]) == ("Leitos e estabelecimentos de saúde", "publicada", "1", None)
    assert item["arquivos"] == {n: {"sha256": rede.sha256(d), "bytes": len(d)} for n, d in e.do_cnes().items()}
    assert json.loads(e.site["versao.json"])["cnes"] == "publicado, com os arquivos em dados/cnes"
    assert e.registro["ibge_pop_ano"]["situacao"] == "publicada"
    # As páginas são as que o build local mostra, e o resto do site é o de sempre. A data do IBGE é mais nova: o sitemap não muda.
    cat, base = catalogo.carregar(), coleta_com_serie()[0]
    site.construir(base, cat, tmp_path / "sem", execucao="1")
    site.construir(base, cat, tmp_path / "local", execucao="1", cnes_local=versao_antiga)
    sem, local = arquivos(tmp_path / "sem"), arquivos(tmp_path / "local")
    paginas = {n for n in sem if n.startswith("municipio/")}
    assert len(paginas) == 3 and all(e.site[n] == local[n] != sem[n] for n in paginas) and local.keys() == sem.keys()
    assert {n for n in sem if e.site[n] != sem[n]} == paginas | {"versao.json", "consulta/index.html"}
    assert e.site.keys() - sem.keys() == {*OS_TRES, "dados/consulta/estabelecimentos.json"}
    assert local["consulta/index.html"] == sem["consulta/index.html"]


def test_publicar_e_o_que_roda_no_ci(ligada, tmp_path, monkeypatch, versao):
    monkeypatch.setenv("CI", "true")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    resultado = site.construir(coleta(), catalogo.carregar(), tmp_path / "s", cnes=versao)
    assert resultado["cnes"].startswith("publicado") and resultado["isoladas"][BASE]["situacao"] == "publicada"


def test_revisao_na_origem_muda_sitemap_e_data_so_quando_publicada(ligada, tmp_path, versao_nova):
    cat = catalogo.carregar()
    montar = lambda nome, **opcoes: (site.construir(coleta(), cat, tmp_path / nome, **opcoes), arquivos(tmp_path / nome))[1]
    sem, local, publicado = montar("sem"), montar("local", cnes_local=versao_nova), montar("publicado", cnes=versao_nova)
    data = b"2027-01-15T02:30:00Z"
    assert local["sitemap.xml"] == sem["sitemap.xml"] and data not in local["sitemap.xml"] and data not in local[SANTOS]
    # Todas as páginas de município e a consulta. A inicial e as de UF não mostram o CNES.
    assert publicado["sitemap.xml"].count(b"<lastmod>" + data + b"</lastmod>") == len(coleta()["municipios"]) + 1 == 4
    assert b'"dateModified":"' + data + b'"' in publicado["consulta/index.html"].replace(b" ", b"")
    assert b'"dateModified":"' + data + b'"' in publicado[SANTOS].replace(b" ", b"")
    # A data do dado e a da coleta, que a página mostra em Brasília, são as mesmas nos dois.
    assert blocos(publicado[SANTOS].decode("utf-8")) == blocos(local[SANTOS].decode("utf-8"))
    assert "Estabelecimentos: 14/01/2027" in blocos(publicado[SANTOS].decode("utf-8"))[1] and "baixados em 16/01/2027" in blocos(publicado[SANTOS].decode("utf-8"))[1]


def test_alteracao_do_municipio_e_a_mais_nova_entre_todas(versao, versao_nova, versao_antiga):
    fontes, atual, nova, antiga = coleta()["fontes"], *(site_cnes.carregar(p) for p in (versao, versao_nova, versao_antiga))
    # Entre os três arquivos do CNES, vale o mais recente: aqui, o cadastro.
    assert site_cnes.ultima_alteracao(atual) == "2026-12-24T02:30:00Z" and site_cnes.ultima_alteracao(nova) == "2027-01-15T02:30:00Z"
    assert site_cnes.ultima_alteracao(antiga) == "2026-10-03T02:30:00Z" < site.alteracao_municipio(fontes, None)
    assert site.alteracao_municipio(fontes, None, cnes=antiga) == site.alteracao_municipio(fontes, None)
    assert site.alteracao_municipio(fontes, None, cnes=nova) == "2027-01-15T02:30:00Z"
    assert site.alteracao_municipio(fontes, {"detectada_em": "2027-02-01T00:00:00Z"}, cnes=nova) == "2027-02-01T00:00:00Z"


def test_a_ultima_alteracao_pode_ser_a_de_um_arquivo_de_leitos_e_compara_instantes(versao):
    dados = site_cnes.carregar(versao)
    datas = {"leitos_2025": "Mon, 21 Dec 2026 02:32:06 GMT", "leitos_2026": "Fri, 25 Dec 2026 01:00:00 GMT", "estabelecimentos": "Thu, 24 Dec 2026 23:00:00 GMT"}
    com = lambda trocas: copy.replace(dados, fontes={n: f | {"last_modified": (datas | trocas)[n]} for n, f in dados.fontes.items()})
    assert site_cnes.ultima_alteracao(com({})) == "2026-12-25T01:00:00Z"
    # 23h de Brasília são 2h do dia seguinte em UTC: a ordem é a do instante, e não a do texto.
    assert site_cnes.ultima_alteracao(com({"leitos_2025": "Thu, 24 Dec 2026 23:00:00 -0300"})) == "2026-12-25T02:00:00Z"


def test_arquivos_passam_pelo_limite_do_site(tmp_path, ligada, versao):
    cat = copy.deepcopy(catalogo.carregar())
    cat["limites"]["arquivo_mib"] = 0.0001
    with pytest.raises(site.ErroDeLimite, match="dados/cnes/cnes.json"):
        site.construir(coleta(), cat, tmp_path / "site", cnes=versao)


def test_as_quatro_bases_publicadas_juntas_cabem_na_pagina(ligada, tmp_path, monkeypatch, versao):
    for modulo, nome in ((pib, "pib.yaml"), (agropecuaria, "agropecuaria.yaml"), (educacao_no_ar, "educacao.yaml")):
        ligar(tmp_path, monkeypatch, modulo, nome)
    resultado = site.construir(coleta(), catalogo.carregar(), tmp_path / "s", cnes=versao, pib=pib_sintetico(tmp_path / "pib"),
                               agropecuaria=agro_sintetica(tmp_path / "agro"), educacao=educacao_sintetica(tmp_path / "edu", anos=(2024, 2025)))
    assert {b: i["situacao"] for b, i in resultado["isoladas"].items()} == dict.fromkeys(("ibge_pib_municipios", "ibge_agropecuaria", BASE, "inep_educacao"), "publicada")
    assert resultado["tamanho"]["maior_pagina_bytes"] < 100_000
    Pagina((tmp_path / "s" / SANTOS).read_text(encoding="utf-8"))


# --- Ligada: a fonte falha ------------------------------------------------------------------------------------


@pytest.mark.parametrize("fonte, erro, motivo", FALHAS, ids=["fora_do_ar", "recusa", "ano_novo", "html_no_lugar_do_zip", "zip_sem_o_comeco", "sem_data"])
def test_falha_da_fonte_mantem_a_versao_que_esta_no_ar(fonte, erro, motivo, ligada, publicar, versao_nova):
    publicar.versao = versao_nova
    antes = publicar()
    site_antes, registro_antes = antes.site, antes.registro[BASE]
    e = publicar(fonte, coleta=SEMANA_SEGUINTE)
    # O passo não para o job: os seguintes rodam, e a reprovação fica na pasta da coleta.
    assert e.rodaram == LIGADO and f"::warning title=Base reprovada: {BASE}::{motivo}" in e.log
    assert (e.reprovadas()[BASE]["erro"], e.reprovadas()[BASE]["etapa"]) == (erro, "coleta") and e.reprovadas()[BASE]["motivo"].startswith(motivo)
    assert not (e.pasta / "build" / "cnes").exists()
    # Os três arquivos vêm do site, um pedido para cada um, conferidos com o manifesto, e vão para o novo iguais byte a byte.
    assert e.pedidos_ao_site() == OS_TRES and e.do_cnes() == {n: site_antes[n] for n in OS_TRES}
    assert {n: rede.sha256(d) for n, d in e.do_cnes().items()} == {n: a["sha256"] for n, a in registro_antes["arquivos"].items()}
    # As páginas saem deles, com a data da coleta da versão, e não a desta execução. O sitemap também não anda.
    assert blocos(e.pagina()) == blocos(site_antes[SANTOS].decode("utf-8")) and len(blocos(e.pagina())) == 2
    assert "baixados em 16/01/2027" in blocos(e.pagina())[1] and "20/12/2026" not in blocos(e.pagina())[1]
    assert e.site["sitemap.xml"].count(b"<lastmod>2027-01-15T02:30:00Z</lastmod>") == 4
    assert b'"mantida":true' in e.site["consulta/index.html"].replace(b" ", b"")
    assert e.site["dados/consulta/estabelecimentos.json"] == site_antes["dados/consulta/estabelecimentos.json"]
    assert b'"dateModified":"2027-01-15T02:30:00Z"' in e.site[SANTOS].replace(b" ", b"")
    assert json.loads(e.site["versao.json"])["cnes"] == "mantido como estava no site, com os arquivos em dados/cnes"
    item = e.registro[BASE]
    assert (item["situacao"], item["arquivos"], item["execucao"], item["coletado_em"]) == ("mantida", registro_antes["arquivos"], "1", registro_antes["coletado_em"])
    # O resto não reprova junto, e a execução fica vermelha com uma linha só, que diz o que houve e o que foi ao ar.
    assert (e.registro["ibge_pop_ano"]["situacao"], e.registro["ibge_pop_ano"]["execucao"], e.codigo) == ("publicada", "2", 1)
    assert e.erros == [f"::error::Leitos e estabelecimentos de saúde ({BASE}) reprovou na coleta, e o resto do site foi publicado; o site saiu com a versão "
                       f"anterior dela, coletada em 07/11/2026, igual byte a byte à registrada no manifesto. Motivo: {item['reprovada']['motivo']}"]


def test_falha_que_se_repete_mantem_a_mesma_versao_e_a_volta_publica(ligada, publicar):
    primeira = publicar().do_cnes()
    for _ in range(2):
        e = publicar(recusa)
        assert (e.registro[BASE]["execucao"], e.registro[BASE]["situacao"], e.codigo) == ("1", "mantida", 1) and e.do_cnes() == primeira
    e = publicar()
    assert (e.codigo, e.registro[BASE]["situacao"], e.registro[BASE]["execucao"], e.reprovadas()) == (0, "publicada", "4", {})


@pytest.mark.parametrize("fonte", [recusa, ano_novo])
def test_falha_na_primeira_publicacao_deixa_o_site_sem_ele(fonte, ligada, publicar, tmp_path):
    e = publicar(fonte)
    # O site é, byte a byte, o que sairia sem CNES nenhum, e nada é pedido ao que está no ar.
    site.construir(coleta_com_serie()[0], catalogo.carregar(), tmp_path / "sem", execucao="1")
    assert e.site == arquivos(tmp_path / "sem") and e.site_no_ar.pedidos == [] and sem_ele(e)
    item = e.registro[BASE]
    assert (item["situacao"], item["ultima_publicada"]) == ("fora", None) and "arquivos" not in item
    assert e.codigo == 1 and len(e.erros) == 1 and e.erros[0].startswith(
        f"::error::Leitos e estabelecimentos de saúde ({BASE}) reprovou na coleta, e o resto do site foi publicado; o site saiu sem ela, porque o "
        "manifesto da última publicação não tem versão desta base no site. Motivo: ")


@pytest.mark.parametrize("trocas, porque", [
    ({LEITOS: resposta(b"outro")}, "a cópia de dados/cnes/leitos.parquet no site não confere com o manifesto"),
    ({ESTABELECIMENTOS: resposta(b"Not Found", status=404)}, "o site respondeu HTTP 404 para https://.*estabelecimentos.parquet"),
    ({RESUMO: rede.ErroDeRede("timeout")}, r"o site não respondeu para dados/cnes/cnes.json \(timeout\)"),
])
def test_copia_que_nao_confere_tira_o_cnes_e_nada_mais(trocas, porque, ligada, publicar):
    publicar()
    e = publicar(recusa, trocas=trocas)
    item = e.registro[BASE]
    assert item["situacao"] == "fora" and re.search(porque, item["porque"]) and item["ultima_publicada"]["execucao"] == "1"
    assert sem_ele(e) and set(SERIE) <= set(e.site) and e.codigo == 1
    # Nem a parte que conferia fica à mão do build.
    assert set(arquivos(e.pasta / "build" / "mantidos")) == {"mantidas.json"}


def ano_fechado(regras):
    """A revisão de quando sai o arquivo de 2027: 2026 passa para os fechados."""
    regras["estoque"]["leitos"] = {"fechados": {2025: 202512, 2026: 202612}, "aberto": {"ano": 2027, "minima": 202701}}


@pytest.mark.parametrize("mudar, porque", [
    (lambda r: r["ressalvas"].append("Ressalva do ano novo."), "não serve para a página de hoje .*ressalvas diverge de catalogo/cnes.yaml"),
    (ano_fechado, r"não serve para a página de hoje .*fontes não são \['estabelecimentos', 'leitos_2025', 'leitos_2026', 'leitos_2027'\]"),
    (lambda r: r["tabelas"]["leitos"].update(arquivo="camas.parquet"), r"arquivos que não são os que ela põe no site hoje \(\['dados/cnes/leitos.parquet'\]\)"),
])
def test_catalogo_que_mudou_desde_a_ultima_publicacao_o_tira_sem_parar_o_site(mudar, porque, ligada, publicar, tmp_path, monkeypatch):
    """O catálogo já foi atualizado, e a coleta nova falha: a versão que está no ar não é mais a que ele descreve."""
    publicar()
    novo = copia_do_catalogo(tmp_path, "cnes.yaml", lambda r: (r["publicacao"].update(site=True), mudar(r)))
    monkeypatch.setattr(cnes, "CATALOGO", novo)
    monkeypatch.setattr(site_cnes, "CATALOGO", novo)
    e = publicar(fora_do_ar)
    item = e.registro[BASE]
    assert item["situacao"] == "fora" and re.search(porque, item["porque"]) and item["ultima_publicada"]["execucao"] == "1"
    assert sem_ele(e) and set(arquivos(e.pasta / "build" / "mantidos")) == {"mantidas.json"}
    assert e.codigo == 1 and "o site saiu sem ela" in e.erros[0] and e.registro["ibge_pop_ano"]["situacao"] == "publicada"


# --- O manifesto não escolhe caminhos ---------------------------------------------------------------------------


@pytest.mark.parametrize("caminho", [
    "dados/cnes/../../index.html", "dados/cnes/../ibge/populacao.parquet", "dados/cnes\\leitos.parquet", "/dados/cnes/leitos.parquet", "dados/cnes//leitos.parquet",
    "dados/cnes/leitos.parquet\n", "dados/cnes/LEITOS.parquet", "dados/cnes/profissionais.parquet", "dados/cnes/cnes_estabelecimentos.csv",
    "C:/dados/cnes/leitos.parquet", "dados/ibge/populacao.parquet", "cnes.json", "dados/cnes/", "",
])
def test_caminho_fora_da_lista_nao_e_reconhecido_nem_pedido(caminho, ligada, publicar):
    regra = isoladas.bases(catalogo.carregar())[BASE]
    assert not regra["reconhecer"](caminho) and all(map(regra["reconhecer"], OS_TRES)) and sorted(regra["arquivos"]) == OS_TRES
    publicar()
    registro = ler(publicar.manifesto_dir / "publicado.json")
    registro["bases"][BASE]["arquivos"][caminho] = {"sha256": "0" * 64, "bytes": 1}
    (publicar.manifesto_dir / "publicado.json").write_text(json.dumps(registro), encoding="utf-8")
    e = publicar(recusa)
    assert e.registro[BASE]["situacao"] == "fora" and "não são os que ela põe no site hoje" in e.registro[BASE]["porque"]
    assert e.site_no_ar.pedidos == [] and sem_ele(e) and set(arquivos(e.pasta / "build" / "mantidos")) == {"mantidas.json"}


@pytest.mark.parametrize("falta, porque", [(LEITOS, "falta o arquivo declarado leitos.parquet"), (ESTABELECIMENTOS, "falta o arquivo declarado estabelecimentos.parquet"),
                                           (RESUMO, "falta cnes.json")])
def test_manifesto_com_arquivo_a_menos_tira_o_cnes(falta, porque, ligada, publicar):
    publicar()
    registro = ler(publicar.manifesto_dir / "publicado.json")
    del registro["bases"][BASE]["arquivos"][falta]
    (publicar.manifesto_dir / "publicado.json").write_text(json.dumps(registro), encoding="utf-8")
    e = publicar(recusa)
    assert e.registro[BASE]["situacao"] == "fora" and porque in e.registro[BASE]["porque"] and sem_ele(e)


# --- As outras bases ------------------------------------------------------------------------------------------


def test_pib_e_cnes_reprovam_cada_um_por_si(ligada, publicar, tmp_path, monkeypatch):
    ligar(tmp_path, monkeypatch, pib, "pib.yaml")
    monkeypatch.setattr(pib, "coletar", functools.partial(pib.coletar, pedir=fora_do_ar))
    e = publicar()
    assert {b: i["situacao"] for b, i in e.registro.items()} == {"ibge_pop_ano": "publicada", "ibge_pib_municipios": "fora", BASE: "publicada"}
    assert list(e.reprovadas()) == ["ibge_pib_municipios"] and len(e.erros) == 1 and blocos(e.pagina())
    e = publicar(recusa)
    assert set(e.reprovadas()) == {"ibge_pib_municipios", BASE} and e.registro[BASE]["situacao"] == "mantida"
    assert len(e.erros) == 2 and sorted(BASE in linha for linha in e.erros) == [False, True]


def test_desligar_depois_de_publicado_o_tira_e_guarda_o_registro(ligada, publicar, monkeypatch, desligadas):
    publicar()
    ligado = cnes.CATALOGO
    monkeypatch.setattr(cnes, "CATALOGO", desligadas["cnes.yaml"])
    e = publicar(recusa)
    assert (e.codigo, e.erros) == (0, []) and sem_ele(e) and PASSO not in e.rodaram
    assert (e.registro[BASE]["situacao"], e.registro[BASE]["porque"]) == ("fora", "o catálogo não a publica mais")
    assert e.registro[BASE]["ultima_publicada"]["execucao"] == "1"
    monkeypatch.setattr(cnes, "CATALOGO", ligado)
    assert publicar().registro[BASE]["situacao"] == "publicada"


# --- Só a fonte é isolada -------------------------------------------------------------------------------------


@pytest.fixture
def comando(tmp_path, monkeypatch):
    """`coletar --isolar` com as faixas e a origem de test_cnes, ligadas, e a pasta da coleta do IBGE."""
    caminho, pasta = tmp_path / "cnes.yaml", tmp_path / "coleta"
    caminho.write_text(yaml.safe_dump(pequena.REGRAS | {"publicacao": {"site": True}}, allow_unicode=True, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr(cnes, "CATALOGO", caminho)
    pasta.mkdir()
    (pasta / "ibge.json").write_text(json.dumps({"municipios": [{"codigo": c, "uf": u} for c, u in pequena.MUNICIPIOS.items()]}), encoding="utf-8")
    isoladas.registrar(pasta, "coleta", REPROVACAO, "antes")

    def rodar(origem):
        with monkeypatch.context() as m:
            m.setattr(cnes, "coletar", functools.partial(COLETAR, pedir=origem))
            return cnes.main(["coletar", "--municipios", str(pasta / "ibge.json"), "--saida", str(tmp_path / "cnes"), "--isolar", str(pasta)])
    return rodar, pasta


def test_reprovacao_junta_com_as_outras_e_sai_quando_a_coleta_passa(comando, tmp_path, capsys):
    rodar, pasta = comando
    assert rodar(fora_do_ar) == 0 and "::warning title=Base reprovada: ms_cnes::" in capsys.readouterr().out
    reprovadas = ler(pasta / "reprovadas.json")
    assert list(reprovadas) == ["ibge_pop_ano", BASE] and reprovadas["ibge_pop_ano"]["em"] == "antes"
    # A coleta que passa tira a reprovação que uma rodada anterior deixou, e só a dela.
    assert rodar(pequena.Origem()) == 0 and "::warning" not in capsys.readouterr().out
    assert list(ler(pasta / "reprovadas.json")) == ["ibge_pop_ano"]
    # Da origem, com nome e telefone, só ficam os três arquivos agregados: nada bruto no disco do runner.
    assert sorted(PASTA + n for n in arquivos(tmp_path / "cnes")) == OS_TRES
    assert not any(p.encode() in bruto for bruto in arquivos(tmp_path).values() for p in PESSOAIS)


@pytest.mark.parametrize("origem, motivo", [
    (lambda: pequena.Origem(cadastro=[*pequena.cadastro_da_origem(), pequena.estabelecimento(99, pequena.SANTOS, "5", "4000")]), "pessoa física num grupo que seria publicado"),
    (lambda: pequena.Origem(cadastro=pequena.cadastro_da_origem()[:20]), "estabelecimentos ativos no país fora de"),
    (lambda: pequena.Origem(pequena.leitos_da_origem(ate=10)), "a última competência é anterior a 202611"),
])
def test_contrato_reprovado_no_meio_da_coleta_tambem_e_isolado_sem_dizer_de_quem_e(comando, tmp_path, capsys, origem, motivo):
    rodar, pasta = comando
    assert rodar(origem()) == 0 and motivo in ler(pasta / "reprovadas.json")[BASE]["motivo"] and not (tmp_path / "cnes").exists()
    # O motivo vai para o log do Actions e para o manifesto, que são públicos.
    publico = capsys.readouterr().out + (pasta / "reprovadas.json").read_text(encoding="utf-8")
    assert not any(p in publico for p in PESSOAIS)


def test_o_que_nao_e_falha_da_fonte_continua_parando(comando, monkeypatch, capsys):
    rodar, pasta = comando
    antes = (pasta / "reprovadas.json").read_bytes()
    # Regra do catálogo: nem a coleta nem os passos seguintes seguem.
    certo = cnes.CATALOGO.read_text(encoding="utf-8")
    cnes.CATALOGO.write_text(certo.replace("versao: 1", "versao: 2"), encoding="utf-8")
    assert rodar(fora_do_ar) == 1 and "::error title=CNES, ErroDeRegras::" in capsys.readouterr().out
    with pytest.raises(cnes.ErroDeRegras):
        isoladas.bases(catalogo.carregar())
    cnes.CATALOGO.write_text(certo, encoding="utf-8")
    # A lista de municípios, que é da coleta do IBGE, ainda que o erro seja de contrato.
    lista = (pasta / "ibge.json").read_text(encoding="utf-8")
    for ruim in ("{", '{"municipios": []}'):
        (pasta / "ibge.json").write_text(ruim, encoding="utf-8")
        assert rodar(fora_do_ar) == 1 and "::error title=CNES, ErroDeContrato::" in capsys.readouterr().out
    (pasta / "ibge.json").write_text(lista, encoding="utf-8")
    # Erro do programa, no meio da coleta.
    monkeypatch.setattr(cnes, "conferir_serie", lambda *a: {}["chave"])
    with pytest.raises(KeyError):
        rodar(pequena.Origem())
    assert (pasta / "reprovadas.json").read_bytes() == antes


# --- Estados que o build não espera ---------------------------------------------------------------------------


def test_build_que_o_esquece_ou_muda_a_copia_para(ligada, publicar, tmp_path):
    publicar()
    e = publicar(recusa)
    base, mantidos, cat = coleta_com_serie()[0], e.pasta / "build" / "mantidos", catalogo.carregar()
    reprovadas = isoladas.ler_reprovadas(e.pasta / "build" / "coleta", cat)
    # Reprovou, e --cnes não veio: as páginas ainda saem da versão mantida, e não diferentes dos arquivos.
    site.construir(base, cat, tmp_path / "s0", execucao="2", reprovadas=reprovadas, mantidos=mantidos)
    assert arquivos(tmp_path / "s0") == e.site
    # Um arquivo mantido mudou entre a conferência e o build.
    (mantidos / PASTA / "leitos.parquet").write_bytes(b"x")
    with pytest.raises(isoladas.ErroDeIsolamento, match="dados/cnes/leitos.parquet mudou entre a conferência com o manifesto e o build"):
        site.construir(base, cat, tmp_path / "s1", reprovadas=reprovadas, mantidos=mantidos, cnes=tmp_path / "cnes")
    assert not (tmp_path / "s1").exists()
    # Não reprovou, e o build não recebeu --cnes: a base não some em silêncio.
    limpos = tmp_path / "limpos"
    isoladas.registrar(tmp_path, "coleta", {}, "agora")
    isoladas.manter(tmp_path, cat, tmp_path / "nao-existe.json", limpos, pedir=SiteNoAr(None))
    with pytest.raises(isoladas.ErroDeIsolamento, match=f"{BASE} não reprovou, e o build não gravou os arquivos dela"):
        site.construir(base, cat, tmp_path / "s2", mantidos=limpos)


def test_build_local_com_ele_reprovado_sai_sem_ele(ligada, tmp_path):
    reprovada = {BASE: {"erro": "ErroDeRede", "motivo": "x", "etapa": "coleta", "em": "agora"}}
    resultado = site.construir(coleta_com_serie()[0], catalogo.carregar(), tmp_path / "s", reprovadas=reprovada, cnes=tmp_path / "nao-existe")
    assert resultado["isoladas"][BASE]["situacao"] == "fora" and "build local" in resultado["isoladas"][BASE]["porque"] and "cnes" not in resultado


# --- publicar.yml ---------------------------------------------------------------------------------------------


def posicao(passos, trecho):
    (achado,) = [i for i, p in enumerate(passos) if trecho in p.get("run", "")]
    return achado


def test_o_publicar_so_o_coleta_quando_o_catalogo_manda():
    passos = passos_do("construir")
    decide, coletar_ = posicao(passos, "pipeline.cnes publicacao"), posicao(passos, "pipeline.cnes coletar")
    assert passos[decide] == {"name": "O catálogo manda publicar o CNES?", "id": "cnes", "run": 'python -m pipeline.cnes publicacao >> "$GITHUB_OUTPUT"'}
    # Sem --cache: o cadastro tem nome e contato de pessoas, e não pode ficar no disco nem em cache do Actions.
    assert passos[coletar_] == {"name": PASSO, "if": "steps.cnes.outputs.publicar == 'true'",
                                "run": "python -m pipeline.cnes coletar --municipios build/coleta/ibge.json --saida build/cnes --isolar build/coleta"}
    # A lista de municípios vem antes; a versão no ar e o site, depois.
    ordem = [posicao(passos, "pipeline coletar"), decide, coletar_, posicao(passos, "pipeline manter"), posicao(passos, "pipeline construir")]
    assert ordem == sorted(ordem)
    # Fora desses dois passos e do site, nenhum outro, em job nenhum, fala do CNES.
    for job in ("construir", "publicar", "conferir"):
        for passo in passos_do(job):
            if "cnes" in json.dumps(passo).lower():
                assert passo in (passos[decide], passos[coletar_]) or passo["name"] == "Site", passo


def test_o_site_o_recebe_pela_variavel_e_so_com_a_decisao():
    passos = passos_do("construir")
    passo = passos[posicao(passos, "pipeline construir")]
    assert passo["env"]["PUBLICAR_CNES"] == "${{ steps.cnes.outputs.publicar }}" and "${{" not in passo["run"] and "if" not in passo
    linhas = passo["run"].splitlines()
    assert linhas[6:8] == ["cnes=()", 'if [ "$PUBLICAR_CNES" = "true" ]; then cnes=(--cnes build/cnes); fi']
    (comando,) = [l for l in linhas if l.startswith("python -m pipeline construir ")]
    assert ' "${cnes[@]}"' in comando
    assert passo["run"].count("--cnes") == 1 and "--cnes-local" not in passo["run"]


def test_nada_dele_vira_artefato_nem_release():
    # A medição manual sobe só o cnes.json, e tem o próprio teste (test_cnes.py).
    for workflow in (w for w in (RAIZ / ".github" / "workflows").glob("*.yml") if w.name != "cnes-medicao.yml"):
        for job in yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"].values():
            for passo in job["steps"]:
                if "upload-artifact" in passo.get("uses", "") or "actions/cache" in passo.get("uses", "") or "gh release" in passo.get("run", ""):
                    assert "cnes" not in json.dumps(passo).lower(), (workflow.name, passo.get("name"))
