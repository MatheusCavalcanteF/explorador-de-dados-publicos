"""A publicação do desmatamento e dos focos de queimada (INPE), e eles como base isolada: se a coleta reprova, o resto do site é publicado,
eles ficam com a versão que está no ar, e a execução termina vermelha. No repositório, a publicação está desligada.

As execuções seguem o próprio publicar.yml, com o executor de test_educacao_isolada.py: os passos são lidos dele, com as condições e os
comandos. O INPE e o site no ar são falsos. Aqui as bases partem todas desligadas, em cópias do catálogo, e os testes ligam as que usam, com os
totais do país de seis municípios de test_site_inpe.py. Sem rede e sem requirements-sih.txt.
"""
import copy
import functools
import json
import re
import shutil
import types
from pathlib import Path

import pytest
import test_inpe as pequena
import test_populacao_por_ano
import yaml
from conftest import catalogo_com_chave, resposta
from test_educacao_isolada import DECISOES, FIM, SEMANA_SEGUINTE, Publicar, passos_do
from test_isoladas import REPROVACAO, SERIE, SiteNoAr, arquivos, ler
from test_populacao_por_ano import coleta_com_serie
from test_site_agropecuaria import agro_sintetica
from test_site_cnes import cnes_sintetico
from test_site_educacao import educacao_sintetica
from test_site_pib import Pagina, ligar, pib_sintetico
from test_site_inpe import FOCOS, PRODES, coleta_do_pais as coleta, inpe_sintetico, linhas_de
from test_site_siconfi import siconfi_sintetico
from test_site_sim_sinasc import sim_sinasc_sintetico
from test_site_tse import tse_sintetico

from pipeline import __main__ as cli
from pipeline import agropecuaria, catalogo, cnes, educacao_no_ar, inpe, isoladas, pib, projeto, rede, siconfi, sim_sinasc, site, site_inpe, tse

# Cada teste liga só a base de que precisa: todas partem desligadas, qualquer que seja a chave no repositório.
pytestmark = pytest.mark.usefixtures("desligadas")

BASE, PASTA = "inpe_meio_ambiente", "dados/inpe/"
OS_QUATRO = sorted(PASTA + n for n in ("inpe.json", "licenca.txt", "prodes.parquet", "focos_satelite_referencia.parquet"))
REGRAS = inpe.carregar_regras()
SANTOS = "municipio/3548500/index.html"
COLETAR = inpe.coletar
DECIDE, PASSO = "O catálogo manda publicar o desmatamento e os focos?", "INPE: coleta e contrato"
LIGADO = [*DECISOES[:DECISOES.index(DECIDE) + 1], PASSO, *DECISOES[DECISOES.index(DECIDE) + 1:], *FIM]
PRIMEIRA = REGRAS["conjuntos"]["prodes"]["declarada_em"]


# --- O INPE de mentira -----------------------------------------------------------------------------------------


def fora_do_ar(url, **opcoes):
    raise rede.ErroDeRede(f"{url} não respondeu após 3 tentativas (HTTP 503)")


def recusa(url, **opcoes):
    return resposta(b"Forbidden", status=403)


def manutencao(url, **opcoes):
    return resposta(b"<html>manutencao</html>")


class Trocada(pequena.Fonte):
    """O INPE de test_inpe.py, com uma das respostas trocada."""

    def __init__(self, url, corpo):
        super().__init__()
        self.paginas[url] = corpo


PRODES_NOVO = Trocada(REGRAS["conjuntos"]["prodes"]["raiz"] + "/last_update_date.json", '{"last_date": "2027-01-10"}')
ANO_NOVO = Trocada(REGRAS["conjuntos"]["focos"]["listagem"], "".join(f'<a href="focos_br_ref_{a}.zip">x</a>' for a in (2024, 2025, 2026)))
FALHAS = [
    (fora_do_ar, "ErroDeRede", f"{PRIMEIRA} não respondeu após 3 tentativas (HTTP 503)"),
    (recusa, "ErroDeContrato", f"INPE: HTTP 403 em {PRIMEIRA}"),
    (manutencao, "ErroDeContrato", f"INPE: {PRIMEIRA} não aponta mais para a CC BY-SA 4.0"),
    (PRODES_NOVO, "ErroDeContrato", "INPE, PRODES: atualizado em 2027-01-10, e o catálogo é de 2026-10-16"),
]


@pytest.fixture(autouse=True)
def fora_do_ci(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)


@pytest.fixture(autouse=True)
def ibge_com_os_seis(monkeypatch):
    """A coleta do IBGE do Publicar traz os municípios que os focos trazem: sem isso, uma publicação nova para."""
    monkeypatch.setattr(test_populacao_por_ano, "coleta_do_site", coleta)


def modificada(quando, coletado):
    """A versão em que o INPE publicou o arquivo de focos de 2025 em `quando`."""
    def mudar(resumo):
        resumo["conjuntos"]["focos"]["anos"]["2025"]["fonte"]["last_modified"], resumo["coletado_em"] = quando, coletado
    return mudar


@pytest.fixture(scope="module")
def versao_nova(tmp_path_factory):
    """Modificada na origem depois da coleta do IBGE que as outras páginas usam: é ela que manda na data de cada página."""
    return inpe_sintetico(tmp_path_factory.mktemp("nova"), modificada("Fri, 15 Jan 2027 02:30:00 GMT", "2027-01-17T01:00:00Z"), ligado=True)


@pytest.fixture(scope="module")
def versao(tmp_path_factory):
    """Modificada antes de tudo o que as páginas usam: publicá-la não muda a data de nenhuma."""
    return inpe_sintetico(tmp_path_factory.mktemp("versao"), modificada("Wed, 11 Feb 2026 18:32:07 GMT", "2026-12-26T06:00:00Z"), ligado=True)


@pytest.fixture
def ligada(monkeypatch, versao):
    """O catálogo do INPE com publicacao.site: true, só para o teste."""
    monkeypatch.setattr(inpe, "CATALOGO", versao.parent / "inpe.yaml")


class Execucoes(Publicar):
    """O Publicar inteiro, do passo que consulta os catálogos até o site. `fonte` é None (a coleta passa e grava `versao`) ou o que o INPE
    responde. A educação fica desligada, e por isso o INEP é de enfeite."""

    def __init__(self, raiz, monkeypatch, capsys, versao):
        self.raiz, self.mp, self.capsys, self.versao = raiz, monkeypatch, capsys, versao
        self.numero, self.no_ar_dir, self.manifesto_dir, self.cache = 0, raiz / "vazio", None, {}
        self.no_ar_dir.mkdir(parents=True)
        self.inep, self.consultar = types.SimpleNamespace(falhar=None, pedidos=[]), educacao_no_ar.consultar

    def __call__(self, fonte=None, **opcoes):
        def coletar(municipios, saida, regras):
            shutil.copytree(self.versao, saida)
            return ler(Path(saida) / "inpe.json")
        self.mp.setattr(inpe, "coletar", functools.partial(COLETAR, pedir=fonte) if fonte else coletar)
        return super().__call__(**opcoes)

    def do_inpe(self):
        return {n: d for n, d in self.site.items() if n.startswith(PASTA)}

    def pedidos_ao_site(self):
        return sorted(u.split("?manter=")[0].removeprefix(projeto.SITE) for u, _ in self.site_no_ar.pedidos)


@pytest.fixture
def publicar(tmp_path, monkeypatch, capsys, versao):
    return Execucoes(tmp_path / "execucoes", monkeypatch, capsys, versao)


AVISO = ' <a href="../../dados/inpe/licenca.txt">Aviso completo</a>.'


def leva_ao_aviso(paginas):
    """Toda página de município tem um link para o aviso da licença, e o arquivo está no site."""
    dos_municipios = [d.decode("utf-8") for n, d in paginas.items() if n.startswith("municipio/")]
    return len(dos_municipios) == 6 and all(html.count(AVISO) == 1 for html in dos_municipios) and PASTA + "licenca.txt" in paginas


def blocos(html):
    """A seção do INPE e o bloco dele em Fonte e método."""
    return re.findall(r'<section class="inpe".*?</section>|<section class="fonte__bloco" aria-labelledby="f-inpe">.*?</section>', html, re.S)


def sem_ele(execucao):
    return not execucao.do_inpe() and not blocos(execucao.pagina()) and "inpe" not in json.loads(execucao.site["versao.json"])


# --- Desligada: nada muda -------------------------------------------------------------------------------------


def test_desligada_no_repositorio_e_o_catalogo_aceita_ligar(tmp_path):
    assert REGRAS["publicacao"] == {"site": False} and inpe.isolada(REGRAS) == {}
    assert REGRAS["base"]["id"] == inpe.BASE == BASE and sorted(f"{inpe.pasta_no_site(REGRAS)}/{n}" for n in inpe.nomes_dos_arquivos(REGRAS)) == OS_QUATRO
    ligadas = inpe.carregar_regras(catalogo_com_chave("inpe.yaml", True, tmp_path))
    assert ligadas["publicacao"] == {"site": True} and list(inpe.isolada(ligadas)) == [BASE]


def test_desligada_fica_fora_das_bases_isoladas():
    cat, regras = catalogo.carregar(), inpe.carregar_regras()
    assert regras["publicacao"] == {"site": False} and inpe.isolada(regras) == {} and isoladas.bases(cat) == cat["isoladas"]


def test_ligada_entra_nas_isoladas_com_os_quatro_arquivos(ligada, capsys):
    assert inpe.main(["publicacao"]) == 0 and capsys.readouterr().out == "publicar=true\n"
    regra = isoladas.bases(catalogo.carregar())[BASE]
    assert sorted(regra["arquivos"]) == OS_QUATRO and all(map(regra["reconhecer"], OS_QUATRO)) and regra["rotulo"] == "Desmatamento e focos de queimada"


def test_desligada_o_publicar_nao_pede_nada_e_o_site_sai_igual(publicar, tmp_path):
    def proibido(url, **opcoes):
        raise AssertionError(f"pedido ao INPE com a publicação desligada: {url}")
    e = publicar(proibido)
    assert e.rodaram == [*DECISOES, *FIM] and e.saidas["inpe"] == {"publicar": "false"}
    assert (e.codigo, e.erros, list(e.registro), e.site_no_ar.pedidos, e.reprovadas()) == (0, [], ["ibge_pop_ano"], [], {})
    # Byte a byte, o que sai sem passo nenhum do Publicar.
    site.construir(coleta_com_serie()[0], catalogo.carregar(), tmp_path / "direto", execucao="1")
    assert e.site == arquivos(tmp_path / "direto") and sem_ele(e)


def test_isolar_e_recusado_com_a_publicacao_desligada(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(inpe, "coletar", functools.partial(COLETAR, pedir=fora_do_ar))
    pasta = tmp_path / "coleta"
    pasta.mkdir()
    (pasta / "ibge.json").write_text(json.dumps(coleta()), encoding="utf-8")
    assert inpe.main(["coletar", "--municipios", str(pasta / "ibge.json"), "--saida", str(tmp_path / "inpe"), "--isolar", str(pasta)]) == 1
    assert "::error title=INPE, ErroDeRegras::--isolar só vale com publicacao: {site: true}" in capsys.readouterr().out
    assert not (pasta / "reprovadas.json").exists() and not (tmp_path / "inpe").exists()
    # E uma reprovação dele não é aceita pelos passos seguintes.
    isoladas.registrar(pasta, "coleta", {BASE: {"erro": "x", "motivo": "y"}}, "agora")
    with pytest.raises(isoladas.ErroDeIsolamento, match="não estão em isoladas no catálogo"):
        isoladas.ler_reprovadas(pasta, catalogo.carregar())


@pytest.mark.parametrize("ci", [True, False])
def test_inpe_recusado_enquanto_o_catalogo_nao_mandar(ci, tmp_path, monkeypatch, versao):
    if ci:
        monkeypatch.setenv("CI", "true")
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
    saida = tmp_path / "site"
    saida.mkdir()
    (saida / "index.html").write_text("site anterior", encoding="utf-8")
    with pytest.raises(site.ErroDePublicacao, match=r"--inpe publica o desmatamento e os focos de queimada, e catalogo/inpe.yaml tem publicacao: \{site: false\}"):
        site.construir(coleta(), catalogo.carregar(), saida, inpe=versao)
    assert list(arquivos(saida)) == ["index.html"]


def test_publicar_e_conferir_nao_andam_juntas(tmp_path, ligada, versao, capsys):
    with pytest.raises(SystemExit):
        cli.main(["construir", "--coleta", "c", "--saida", str(tmp_path / "s"), "--inpe", str(versao), "--inpe-local", str(versao)])
    assert "not allowed with argument" in capsys.readouterr().err
    with pytest.raises(site.ErroDePublicacao, match="--inpe e --inpe-local não andam juntas"):
        site.construir(coleta(), catalogo.carregar(), tmp_path / "s", inpe=versao, inpe_local=versao)
    assert not (tmp_path / "s").exists()


# --- A cópia para o site --------------------------------------------------------------------------------------


def test_copia_so_os_quatro_arquivos_conferidos(tmp_path, ligada, versao):
    origem, destino = shutil.copytree(versao, tmp_path / "inpe"), tmp_path / "site" / "dados" / "inpe"
    # Um arquivo da origem, com a coordenada de cada foco, esquecido na pasta: não pode ir junto.
    (origem / "focos_br_ref_2025.zip").write_bytes(b"-10.1234,-50.9876")
    (origem / "cache").mkdir()
    (origem / "cache" / "focos.csv").write_text("-10.1234,-50.9876", encoding="utf-8")
    dados = site_inpe.carregar(origem)
    assert [PASTA + n for n in site_inpe.copiar(origem, destino, dados)] == OS_QUATRO
    assert arquivos(destino) == arquivos(versao)
    # O que foi publicado serve de entrada, e destino que já existe não é misturado nem sobrescrito.
    assert site_inpe.carregar(destino).sha256 == dados.sha256 == {n: rede.sha256(d) for n, d in arquivos(versao).items()}
    with pytest.raises(site_inpe.ErroInpe, match="misturaria duas versões"):
        site_inpe.copiar(origem, destino, dados)


@pytest.mark.parametrize("nome, estragar", [
    ("prodes.parquet", lambda b: b[:-1] + b"x"), ("focos_satelite_referencia.parquet", lambda b: b + b"x"), ("licenca.txt", lambda b: b""), ("licenca.txt", lambda b: b + b"\n"),
    # O inpe.json não está na lista de arquivos dele mesmo: qualquer mudança conta.
    ("inpe.json", lambda b: b.replace(b"2026-12-26T06:00:00Z", b"2026-12-27T06:00:00Z")), ("inpe.json", lambda b: b + b"\n"),
])
def test_arquivo_que_muda_depois_de_carregar_nao_e_copiado(tmp_path, ligada, versao, nome, estragar):
    origem = shutil.copytree(versao, tmp_path / "inpe")
    dados = site_inpe.carregar(origem)
    antes = (origem / nome).read_bytes()
    (origem / nome).write_bytes(estragar(antes))
    assert (origem / nome).read_bytes() != antes
    with pytest.raises(site_inpe.ErroInpe, match=f"{nome}: mudou depois de conferido"):
        site_inpe.copiar(origem, tmp_path / "destino", dados)
    assert not (tmp_path / "destino").exists()


def test_versao_inteira_trocada_depois_de_carregar_tambem_para(tmp_path, ligada, versao, versao_nova):
    """Os quatro arquivos conferem entre si, e não com o que as páginas mostram."""
    origem = shutil.copytree(versao, tmp_path / "inpe")
    dados = site_inpe.carregar(origem)
    shutil.copytree(versao_nova, origem, dirs_exist_ok=True)
    site_inpe.carregar(origem)
    with pytest.raises(site_inpe.ErroInpe, match="inpe.json: mudou depois de conferido"):
        site_inpe.copiar(origem, tmp_path / "destino", dados)


# --- Ligada: a publicação -------------------------------------------------------------------------------------


def test_coleta_que_passa_leva_a_secao_e_os_quatro_arquivos(ligada, publicar, versao, tmp_path):
    e = publicar()
    assert e.rodaram == LIGADO and (e.codigo, e.erros, e.site_no_ar.pedidos) == (0, [], [])
    assert e.do_inpe() == {PASTA + n: d for n, d in arquivos(versao).items()} and sorted(e.do_inpe()) == OS_QUATRO
    item = e.registro[BASE]
    assert (item["rotulo"], item["situacao"], item["execucao"], item["reprovada"]) == ("Desmatamento e focos de queimada", "publicada", "1", None)
    # A data é a da coleta do INPE, em UTC, e não a do IBGE.
    assert item["coletado_em"] == json.loads(e.do_inpe()[PASTA + "inpe.json"])["coletado_em"] == "2026-12-26T06:00:00Z"
    assert e.registro["ibge_pop_ano"]["coletado_em"] == "2026-11-07T23:23:20Z" and leva_ao_aviso(e.site)
    assert item["arquivos"] == {n: {"sha256": rede.sha256(d), "bytes": len(d)} for n, d in e.do_inpe().items()}
    assert json.loads(e.site["versao.json"])["inpe"] == "publicados, com os arquivos em dados/inpe"
    # As páginas são as que o build local mostra, fora o link para o aviso, que ele não copia, e o resto do site é o de sempre. A data do
    # IBGE é mais nova: o sitemap não muda.
    cat, base = catalogo.carregar(), coleta_com_serie()[0]
    site.construir(base, cat, tmp_path / "sem", execucao="1")
    site.construir(base, cat, tmp_path / "local", execucao="1", inpe_local=versao)
    sem, local = arquivos(tmp_path / "sem"), arquivos(tmp_path / "local")
    paginas = {n for n in sem if n.startswith("municipio/")}
    assert len(paginas) == 6 and all(e.site[n].decode("utf-8").replace(AVISO, "") == local[n].decode("utf-8") != sem[n].decode("utf-8") for n in paginas) and local.keys() == sem.keys()
    assert {n for n in sem if e.site[n] != sem[n]} == paginas | {"versao.json"} and e.site.keys() - sem.keys() == set(OS_QUATRO)


def test_publicar_e_o_que_roda_no_ci(ligada, tmp_path, monkeypatch, versao):
    monkeypatch.setenv("CI", "true")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    resultado = site.construir(coleta(), catalogo.carregar(), tmp_path / "s", inpe=versao)
    assert resultado["inpe"].startswith("publicados") and resultado["isoladas"][BASE]["situacao"] == "publicada"


def test_revisao_na_origem_muda_sitemap_e_data_so_quando_publicada(ligada, tmp_path, versao_nova):
    cat = catalogo.carregar()
    montar = lambda nome, **opcoes: (site.construir(coleta(), cat, tmp_path / nome, **opcoes), arquivos(tmp_path / nome))[1]
    sem, local, publicado = montar("sem"), montar("local", inpe_local=versao_nova), montar("publicado", inpe=versao_nova)
    data = b"2027-01-15T02:30:00Z"
    assert local["sitemap.xml"] == sem["sitemap.xml"] and data not in local["sitemap.xml"] and data not in local[SANTOS]
    # Todas as páginas de município, e só elas: a inicial e as de UF não mostram o INPE.
    assert publicado["sitemap.xml"].count(b"<lastmod>" + data + b"</lastmod>") == len(coleta()["municipios"]) == 6
    assert b'"dateModified":"' + data + b'"' in publicado[SANTOS].replace(b" ", b"")
    assert blocos(publicado[SANTOS].decode("utf-8").replace(AVISO, "")) == blocos(local[SANTOS].decode("utf-8"))
    assert "baixados em 16/01/2027" in blocos(publicado[SANTOS].decode("utf-8"))[1]


def test_alteracao_do_municipio_e_a_mais_nova_entre_todas(ligada, versao, versao_nova):
    fontes, antiga, nova = coleta()["fontes"], site_inpe.carregar(versao), site_inpe.carregar(versao_nova)
    # Na antiga manda a atualização do PRODES; na nova, o arquivo anual de focos. A página de estatísticas, que muda todo dia, não conta.
    assert site_inpe.ultima_alteracao(antiga) == "2026-10-16T00:00:00Z" and site_inpe.ultima_alteracao(nova) == "2027-01-15T02:30:00Z"
    assert site.alteracao_municipio(fontes, None, inpe=antiga) == site.alteracao_municipio(fontes, None) > "2026-10-16T00:00:00Z"
    assert site.alteracao_municipio(fontes, None, inpe=nova) == "2027-01-15T02:30:00Z"
    assert site_inpe.ultima_alteracao(copy.replace(nova, focos_modificados=None)) == "2026-10-16T00:00:00Z"


def com_o_codigo(velho, novo):
    """O código de um município trocado em todas as linhas dos dois Parquets: as contagens e as somas por UF continuam iguais."""
    def mexer(tabelas):
        for nome in (PRODES, FOCOS):
            linhas_de(nome, lambda ls: [l | {"codigo": novo} if l["codigo"] == velho else l for l in ls])(tabelas)
    return mexer


def test_publicacao_nova_para_com_codigo_que_a_dtb_do_build_nao_tem(ligada, tmp_path):
    trocada, saida = inpe_sintetico(tmp_path, mexer=com_o_codigo("3548500", "3599999"), ligado=True), tmp_path / "site"
    assert "3599999" in site_inpe.carregar(trocada).focos                   # sozinhos, os quatro arquivos conferem
    saida.mkdir()
    (saida / "index.html").write_text("site anterior", encoding="utf-8")
    with pytest.raises(site_inpe.ErroInpe, match=r"não são os da DTB deste build: faltam 1 \(\['3548500'\]\) e sobram 1 \(\['3599999'\]\)"):
        site.construir(coleta(), catalogo.carregar(), saida, inpe=trocada)
    assert list(arquivos(saida)) == ["index.html"]
    # No ensaio local, a pasta pode ser de outra malha: a página diz que a coleta não traz o município.
    local = tmp_path / "ensaio"
    site.construir(coleta(), catalogo.carregar(), local, inpe_local=trocada)
    assert "A coleta do INPE não traz Santos. A ausência não é zero." in (local / SANTOS).read_text(encoding="utf-8")
    assert (saida / "index.html").read_text(encoding="utf-8") == "site anterior"


@pytest.mark.parametrize("mudar, mensagem", [
    (lambda ms: ms.pop(), r"faltam 0 \(\[\]\) e sobram 1 \(\['2400208'\]\)"),
    (lambda ms: ms.append(ms[0] | {"codigo": "3500105"}), r"faltam 1 \(\['3500105'\]\) e sobram 0 \(\[\]\)"),
    # Seis linhas, como nos focos, com Santos duas vezes no lugar de Assú.
    (lambda ms: ms.__setitem__(-1, dict(ms[0])), r"município repetido na DTB deste build \(\['3548500'\]\)"),
], ids=["a_menos", "a_mais", "repetido"])
def test_publicacao_nova_compara_codigos_e_nao_quantidades(ligada, tmp_path, versao, mudar, mensagem):
    base = coleta()
    mudar(base["municipios"])
    with pytest.raises(site_inpe.ErroInpe, match=mensagem):
        site.construir(base, catalogo.carregar(), tmp_path / "s", inpe=versao)
    assert not (tmp_path / "s").exists()


def test_versao_mantida_pode_ser_da_malha_anterior(ligada, publicar, monkeypatch):
    """A DTB ganhou um município, e a coleta nova falhou: a versão no ar é de antes dele, e a página dele diz isso."""
    antes, base = publicar().do_inpe(), coleta()
    base["municipios"].append(base["municipios"][0] | {"codigo": "3500105", "nome": "Adamantina"})
    monkeypatch.setattr(test_populacao_por_ano, "coleta_do_site", lambda: copy.deepcopy(base))
    e = publicar(recusa)
    assert e.registro[BASE]["situacao"] == "mantida" and e.do_inpe() == antes
    assert "A coleta do INPE não traz Adamantina. A ausência não é zero." in e.pagina("municipio/3500105/index.html") and len(blocos(e.pagina())) == 2


def test_arquivos_passam_pelo_limite_do_site(tmp_path, ligada, versao):
    cat = copy.deepcopy(catalogo.carregar())
    cat["limites"]["arquivo_mib"] = 0.0001
    with pytest.raises(site.ErroDeLimite, match="dados/inpe/prodes.parquet"):
        site.construir(coleta(), cat, tmp_path / "site", inpe=versao)


def test_as_oito_bases_publicadas_cabem_na_pagina(ligada, tmp_path, monkeypatch, versao):
    for modulo, nome in ((pib, "pib.yaml"), (agropecuaria, "agropecuaria.yaml"), (educacao_no_ar, "educacao.yaml"), (cnes, "cnes.yaml"), (sim_sinasc, "sim_sinasc.yaml"), (siconfi, "siconfi.yaml")):
        ligar(tmp_path, monkeypatch, modulo, nome)
    eleicoes = tse_sintetico(tmp_path, ligado=True)
    monkeypatch.setattr(tse, "CATALOGO", eleicoes.parent / "tse.yaml")
    resultado = site.construir(coleta(), catalogo.carregar(), tmp_path / "s", inpe=versao, cnes=cnes_sintetico(tmp_path / "cnes"), pib=pib_sintetico(tmp_path / "pib"),
                               agropecuaria=agro_sintetica(tmp_path / "agro"), educacao=educacao_sintetica(tmp_path / "edu", anos=(2024, 2025)), tse=eleicoes,
                               sim_sinasc=sim_sinasc_sintetico(tmp_path / "sim"), siconfi=siconfi_sintetico(tmp_path / "siconfi"))
    assert {b: i["situacao"] for b, i in resultado["isoladas"].items()} == dict.fromkeys(
        ("ibge_pib_municipios", "ibge_agropecuaria", "ms_cnes", "tse_resultados", "stn_siconfi_dca", BASE, "inep_educacao", "ms_sim_sinasc"), "publicada")
    assert resultado["tamanho"]["maior_pagina_bytes"] < 95_000
    Pagina((tmp_path / "s" / SANTOS).read_text(encoding="utf-8"))
    # Cada licença na pasta dela: nada do INPE fora de dados/inpe, e nada de outra base lá dentro.
    com_aviso = {n for n, d in arquivos(tmp_path / "s").items() if n.endswith(".parquet") and b"CC-BY-SA-4.0" in d}
    assert com_aviso == {n for n in OS_QUATRO if n.endswith(".parquet")}
    assert (tmp_path / "s" / PASTA / "licenca.txt").read_text(encoding="utf-8") == inpe.texto_da_licenca(inpe.carregar_regras())


# --- Ligada: a fonte falha ------------------------------------------------------------------------------------


@pytest.mark.parametrize("fonte, erro, motivo", FALHAS, ids=["fora_do_ar", "recusa", "sem_a_licenca", "prodes_atualizado"])
def test_falha_da_fonte_mantem_a_versao_que_esta_no_ar(fonte, erro, motivo, ligada, publicar, versao_nova):
    publicar.versao = versao_nova
    antes = publicar()
    site_antes, registro_antes = antes.site, antes.registro[BASE]
    e = publicar(fonte, coleta=SEMANA_SEGUINTE)
    # O passo não para o job: os seguintes rodam, e a reprovação fica na pasta da coleta.
    assert e.rodaram == LIGADO and f"::warning title=Base reprovada: {BASE}::{motivo}" in e.log
    assert (e.reprovadas()[BASE]["erro"], e.reprovadas()[BASE]["etapa"]) == (erro, "coleta") and e.reprovadas()[BASE]["motivo"].startswith(motivo)
    assert not (e.pasta / "build" / "inpe").exists()
    # Os quatro arquivos vêm do site, um pedido para cada um, conferidos com o manifesto, e vão para o novo iguais byte a byte.
    assert e.pedidos_ao_site() == OS_QUATRO and e.do_inpe() == {n: site_antes[n] for n in OS_QUATRO}
    # As páginas saem deles, com a data da coleta da versão, e não a desta execução. O sitemap também não anda.
    assert blocos(e.pagina()) == blocos(site_antes[SANTOS].decode("utf-8")) and len(blocos(e.pagina())) == 2 and "baixados em 16/01/2027" in blocos(e.pagina())[1]
    assert e.site["sitemap.xml"].count(b"<lastmod>2027-01-15T02:30:00Z</lastmod>") == 6 and leva_ao_aviso(e.site)
    assert json.loads(e.site["versao.json"])["inpe"] == "mantidos como estavam no site, com os arquivos em dados/inpe"
    item = e.registro[BASE]
    assert (item["situacao"], item["arquivos"], item["execucao"], item["coletado_em"]) == ("mantida", registro_antes["arquivos"], "1", "2027-01-17T01:00:00Z")
    assert registro_antes["coletado_em"] == "2027-01-17T01:00:00Z"
    # O resto não reprova junto, e a execução fica vermelha com uma linha só, que diz o que houve e o que foi ao ar. O dia é o da página: 01:00
    # UTC de 17/01 ainda é 16/01 em Brasília.
    assert (e.registro["ibge_pop_ano"]["situacao"], e.registro["ibge_pop_ano"]["execucao"], e.codigo) == ("publicada", "2", 1)
    assert e.erros == [f"::error::Desmatamento e focos de queimada ({BASE}) reprovou na coleta, e o resto do site foi publicado; o site saiu com a versão anterior dela, coletada em "
                       f"16/01/2027, igual byte a byte à registrada no manifesto. Motivo: {item['reprovada']['motivo']}"]


def test_falha_que_se_repete_mantem_a_mesma_versao_e_a_volta_publica(ligada, publicar):
    primeira = publicar().do_inpe()
    for _ in range(2):
        e = publicar(recusa)
        assert (e.registro[BASE]["execucao"], e.registro[BASE]["situacao"], e.codigo) == ("1", "mantida", 1) and e.do_inpe() == primeira
    e = publicar()
    assert (e.codigo, e.registro[BASE]["situacao"], e.registro[BASE]["execucao"], e.reprovadas()) == (0, "publicada", "4", {})


def test_falha_na_primeira_publicacao_deixa_o_site_sem_elas(ligada, publicar, tmp_path):
    e = publicar(fora_do_ar)
    # O site é, byte a byte, o que sairia sem INPE nenhum, e nada é pedido ao que está no ar.
    site.construir(coleta_com_serie()[0], catalogo.carregar(), tmp_path / "sem", execucao="1")
    assert e.site == arquivos(tmp_path / "sem") and e.site_no_ar.pedidos == [] and sem_ele(e)
    assert (e.registro[BASE]["situacao"], e.registro[BASE]["ultima_publicada"]) == ("fora", None)
    assert e.codigo == 1 and len(e.erros) == 1 and "o site saiu sem ela, porque o manifesto da última publicação não tem versão desta base no site" in e.erros[0]


@pytest.mark.parametrize("trocas, porque", [
    ({PASTA + "prodes.parquet": resposta(b"outro")}, "a cópia de dados/inpe/prodes.parquet no site não confere com o manifesto"),
    ({PASTA + "licenca.txt": resposta(b"Not Found", status=404)}, "o site respondeu HTTP 404 para https://.*licenca.txt"),
    ({PASTA + "inpe.json": rede.ErroDeRede("timeout")}, r"o site não respondeu para dados/inpe/inpe.json \(timeout\)"),
])
def test_copia_que_nao_confere_tira_o_inpe_e_nada_mais(trocas, porque, ligada, publicar):
    publicar()
    e = publicar(recusa, trocas=trocas)
    item = e.registro[BASE]
    assert item["situacao"] == "fora" and re.search(porque, item["porque"]) and item["ultima_publicada"]["execucao"] == "1"
    assert sem_ele(e) and set(SERIE) <= set(e.site) and e.codigo == 1
    # Nem a parte que conferia fica à mão do build.
    assert set(arquivos(e.pasta / "build" / "mantidos")) == {"mantidas.json"}


def ano_fechado(regras):
    """A revisão de quando o INPE publica mais um ano de focos."""
    regras["conjuntos"]["focos"]["totais"][2026] = 10


def prodes_revisto(regras):
    regras["conjuntos"]["prodes"]["atualizado_em"] = "2027-01-10"


@pytest.mark.parametrize("mudar, porque", [
    (lambda r: r["ressalvas"].append("Ressalva nova."), "não serve para a página de hoje .*ressalvas diverge de catalogo/inpe.yaml"),
    (ano_fechado, "não serve para a página de hoje .*focos: os anos ou os totais não são os de catalogo/inpe.yaml"),
    (prodes_revisto, "não serve para a página de hoje .*prodes: a data de atualização não é a de catalogo/inpe.yaml"),
])
def test_catalogo_que_mudou_desde_a_ultima_publicacao_o_tira_sem_parar_o_site(mudar, porque, ligada, publicar, tmp_path, monkeypatch):
    """O catálogo já foi atualizado, e a coleta nova falha: a versão que está no ar não é mais a que ele descreve."""
    publicar()
    regras = yaml.safe_load(inpe.CATALOGO.read_text(encoding="utf-8"))
    mudar(regras)
    (tmp_path / "novo.yaml").write_text(yaml.safe_dump(regras, allow_unicode=True, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr(inpe, "CATALOGO", tmp_path / "novo.yaml")
    e = publicar(fora_do_ar)
    item = e.registro[BASE]
    assert item["situacao"] == "fora" and re.search(porque, item["porque"]) and item["ultima_publicada"]["execucao"] == "1"
    assert sem_ele(e) and set(arquivos(e.pasta / "build" / "mantidos")) == {"mantidas.json"}
    assert e.codigo == 1 and "o site saiu sem ela" in e.erros[0] and e.registro["ibge_pop_ano"]["situacao"] == "publicada"


# --- O manifesto não escolhe caminhos -------------------------------------------------------------------------


@pytest.mark.parametrize("caminho", [
    "dados/inpe/../../index.html", "dados/inpe\\prodes.parquet", "/dados/inpe/prodes.parquet", "dados/inpe//prodes.parquet", "dados/inpe/prodes.parquet\n", "dados/inpe/PRODES.parquet",
    "dados/inpe/deter.parquet", "C:/dados/inpe/prodes.parquet", "dados/siconfi/licenca.txt", "inpe.json", "dados/inpe/", "",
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


@pytest.mark.parametrize("falta", OS_QUATRO)
def test_manifesto_com_arquivo_a_menos_tira_o_inpe(falta, ligada, publicar):
    publicar()
    registro = ler(publicar.manifesto_dir / "publicado.json")
    del registro["bases"][BASE]["arquivos"][falta]
    (publicar.manifesto_dir / "publicado.json").write_text(json.dumps(registro), encoding="utf-8")
    e = publicar(recusa)
    assert e.registro[BASE]["situacao"] == "fora" and re.search(f"falta (o arquivo declarado )?{falta.removeprefix(PASTA)}", e.registro[BASE]["porque"]) and sem_ele(e)


# --- As outras bases ------------------------------------------------------------------------------------------


def test_pib_e_inpe_reprovam_cada_um_por_si(ligada, publicar, tmp_path, monkeypatch):
    ligar(tmp_path, monkeypatch, pib, "pib.yaml")
    monkeypatch.setattr(pib, "coletar", functools.partial(pib.coletar, pedir=fora_do_ar))
    e = publicar()
    assert {b: i["situacao"] for b, i in e.registro.items()} == {"ibge_pop_ano": "publicada", "ibge_pib_municipios": "fora", BASE: "publicada"}
    e = publicar(recusa)
    assert set(e.reprovadas()) == {"ibge_pib_municipios", BASE} and e.registro[BASE]["situacao"] == "mantida" and len(e.erros) == 2


def test_desligar_depois_de_publicado_o_tira_e_guarda_o_registro(ligada, publicar, monkeypatch, desligadas):
    publicar()
    ligado = inpe.CATALOGO
    monkeypatch.setattr(inpe, "CATALOGO", desligadas["inpe.yaml"])
    e = publicar(recusa)
    assert (e.codigo, e.erros) == (0, []) and sem_ele(e) and PASSO not in e.rodaram
    assert (e.registro[BASE]["situacao"], e.registro[BASE]["porque"]) == ("fora", "o catálogo não a publica mais")
    monkeypatch.setattr(inpe, "CATALOGO", ligado)
    assert publicar().registro[BASE]["situacao"] == "publicada"


# --- Só a fonte é isolada -------------------------------------------------------------------------------------


@pytest.fixture
def comando(tmp_path, monkeypatch):
    """`coletar --isolar` com o país e a origem de test_inpe, e a publicação ligada."""
    fonte, pasta, caminho = pequena.Fonte(), tmp_path / "coleta", tmp_path / "inpe.yaml"
    caminho.write_text(yaml.safe_dump(fonte.regras | {"publicacao": {"site": True}}, allow_unicode=True, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr(inpe, "CATALOGO", caminho)
    pasta.mkdir()
    (pasta / "ibge.json").write_text(json.dumps({"municipios": [{"codigo": c, "uf": uf, "nome": nome} for c, (uf, nome) in pequena.MUNICIPIOS.items()]}), encoding="utf-8")
    isoladas.registrar(pasta, "coleta", REPROVACAO, "antes")

    def rodar(origem):
        with monkeypatch.context() as m:
            m.setattr(inpe, "coletar", functools.partial(COLETAR, pedir=origem))
            return inpe.main(["coletar", "--municipios", str(pasta / "ibge.json"), "--saida", str(tmp_path / "inpe"), "--isolar", str(pasta)])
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
    assert sorted(PASTA + n for n in arquivos(tmp_path / "inpe")) == OS_QUATRO and site_inpe.carregar(tmp_path / "inpe")


@pytest.mark.parametrize("fonte, motivo", [(PRODES_NOVO, "A origem revê também os anos antigos"), (ANO_NOVO, "há arquivo anual que o catálogo não conhece: [2026]")], ids=["prodes", "focos"])
def test_atualizacao_da_origem_reprova_no_meio_da_coleta_e_e_isolada(fonte, motivo, comando, tmp_path):
    rodar, pasta = comando
    assert rodar(fonte) == 0 and not (tmp_path / "inpe").exists()
    assert motivo in ler(pasta / "reprovadas.json")[BASE]["motivo"]


def test_o_que_nao_e_falha_da_fonte_continua_parando(comando, monkeypatch, capsys):
    rodar, pasta = comando
    antes = (pasta / "reprovadas.json").read_bytes()
    # Regra do catálogo: nem a coleta nem os passos seguintes seguem.
    certo = inpe.CATALOGO.read_text(encoding="utf-8")
    inpe.CATALOGO.write_text(certo.replace("versao: 1", "versao: 2"), encoding="utf-8")
    assert rodar(fora_do_ar) == 1 and "::error title=INPE, ErroDeRegras::" in capsys.readouterr().out
    with pytest.raises(inpe.ErroDeRegras):
        isoladas.bases(catalogo.carregar())
    inpe.CATALOGO.write_text(certo, encoding="utf-8")
    # A lista de municípios, que é da coleta do IBGE, ainda que o erro seja de contrato.
    lista = (pasta / "ibge.json").read_text(encoding="utf-8")
    for ruim in ("{", '{"municipios": []}'):
        (pasta / "ibge.json").write_text(ruim, encoding="utf-8")
        assert rodar(fora_do_ar) == 1 and "::error title=INPE, ErroDeContrato::" in capsys.readouterr().out
    (pasta / "ibge.json").write_text(lista, encoding="utf-8")
    # Erro do programa, no meio da coleta.
    monkeypatch.setattr(inpe, "tabela_prodes", lambda *a: {}["chave"])
    with pytest.raises(KeyError):
        rodar(pequena.Fonte())
    assert (pasta / "reprovadas.json").read_bytes() == antes


# --- Estados que o build não espera ---------------------------------------------------------------------------


def test_build_que_o_esquece_ou_muda_a_copia_para(ligada, publicar, tmp_path):
    publicar()
    e = publicar(recusa)
    base, mantidos, cat = coleta_com_serie()[0], e.pasta / "build" / "mantidos", catalogo.carregar()
    reprovadas = isoladas.ler_reprovadas(e.pasta / "build" / "coleta", cat)
    # Reprovou, e --inpe não veio: as páginas ainda saem da versão mantida, e não diferentes dos arquivos.
    site.construir(base, cat, tmp_path / "s0", execucao="2", reprovadas=reprovadas, mantidos=mantidos)
    assert arquivos(tmp_path / "s0") == e.site
    # Um arquivo mantido mudou entre a conferência e o build.
    (mantidos / PASTA / "prodes.parquet").write_bytes(b"x")
    with pytest.raises(isoladas.ErroDeIsolamento, match="dados/inpe/prodes.parquet mudou entre a conferência com o manifesto e o build"):
        site.construir(base, cat, tmp_path / "s1", reprovadas=reprovadas, mantidos=mantidos, inpe=tmp_path / "inpe")
    # Não reprovou, e o build não recebeu --inpe: a base não some em silêncio.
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
    decide, coletar_ = posicao(passos, "pipeline.inpe publicacao"), posicao(passos, "pipeline.inpe coletar")
    assert passos[decide] == {"name": DECIDE, "id": "inpe", "run": 'python -m pipeline.inpe publicacao >> "$GITHUB_OUTPUT"'}
    assert passos[coletar_] == {"name": PASSO, "if": "steps.inpe.outputs.publicar == 'true'",
                                "run": "python -m pipeline.inpe coletar --municipios build/coleta/ibge.json --saida build/inpe --isolar build/coleta"}
    # A lista de municípios vem antes; a versão no ar e o site, depois.
    ordem = [posicao(passos, "pipeline coletar"), decide, coletar_, posicao(passos, "pipeline manter"), posicao(passos, "pipeline construir")]
    assert ordem == sorted(ordem)
    # Fora desses dois passos e do site, nenhum outro, em job nenhum, fala do INPE: nada dele vira artefato, cache ou Release.
    for job in ("construir", "publicar", "conferir"):
        for passo in passos_do(job):
            if re.search(r"\binpe\b", json.dumps(passo).lower()):
                assert passo in (passos[decide], passos[coletar_]) or passo["name"] == "Site", passo


def test_o_site_o_recebe_pela_variavel_e_so_com_a_decisao():
    passos = passos_do("construir")
    passo = passos[posicao(passos, "pipeline construir")]
    assert passo["env"]["PUBLICAR_INPE"] == "${{ steps.inpe.outputs.publicar }}" and "${{" not in passo["run"] and "if" not in passo
    linhas = passo["run"].splitlines()
    assert linhas[14:16] == ["inpe=()", 'if [ "$PUBLICAR_INPE" = "true" ]; then inpe=(--inpe build/inpe); fi']
    (comando,) = [l for l in linhas if l.startswith("python -m pipeline construir ")]
    assert ' "${inpe[@]}"' in comando
    assert passo["run"].count("--inpe") == 1 and "--inpe-local" not in passo["run"]
