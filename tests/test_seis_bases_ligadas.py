"""O Publicar com as bases ligadas ao mesmo tempo, na primeira publicação, na seguinte e com as fontes fora do ar. Primeiro as seis de
26/12/2026: educação, PIB, agropecuária, CNES, óbitos com nascidos vivos e eleições, com as finanças públicas (Siconfi) desligadas numa cópia do
catálogo. No fim, as sete, com o catálogo do repositório, inclusive as finanças entrando com as seis já no ar.

As execuções seguem o próprio publicar.yml, com o executor de test_educacao_isolada.py. Cada coleta grava uma saída sintética, porque a de
verdade tem os próprios testes. Só o catálogo das eleições é uma cópia: os totais do país que ele confere são os de um país de nove
municípios. Sem rede e sem requirements-sih.txt.
"""
import functools
import json
import re
import shutil
from pathlib import Path

import pytest
import yaml
from conftest import COM_CHAVE, catalogo_com_chave
from test_educacao_isolada import DECISOES, SEMANA_SEGUINTE, WORKFLOWS, Parou, Publicar, passos_do
from test_isoladas import SERIE, arquivos, ler
from test_populacao_por_ano import coleta_com_serie
from test_site_agropecuaria import agro_sintetica
from test_site_cnes import cnes_sintetico
from test_site_pib import Pagina, pib_sintetico
from test_site_siconfi import siconfi_sintetico
from test_site_sim_sinasc import sim_sinasc_sintetico
from test_site_tse import tse_sintetico

from pipeline import (agropecuaria, caged, catalogo, cnes, educacao_no_ar, inpe, isoladas, pib, projeto, rede, siconfi, sim_sinasc, sinesp,
                      sinisa, site, tse)

AS_SEIS = {"inep_educacao": "educacao", "ibge_pib_municipios": "pib", "ibge_agropecuaria": "agropecuaria", "ms_cnes": "cnes",
           "ms_sim_sinasc": "sim_sinasc", "tse_resultados": "tse"}
SERIE_POR_ANO = "ibge_pop_ano"
METRICAS = ["populacao_estimada", "pib", "pib_per_capita", "bovinos", "ovinos", "escolas_municipais", "estabelecimentos"]
FICHAS = {f"dados/consulta/{nome}.json" for nome in ("bovinos_por_ano", "ovinos_por_ano", "escolas_municipais_por_ano", "estabelecimentos")}
SERIES = FICHAS | {f"dados/consulta/{nome}_por_ano.{ext}" for nome in ("pib", "pib_per_capita") for ext in ("parquet", "json")}
RECORTE = {f"dados/consulta/comparecimento_presidente.{ext}" for ext in ("parquet", "json")}
SANTOS = "municipio/3548500/index.html"
COM_COLETA = {"pib": pib, "agropecuaria": agropecuaria, "cnes": cnes, "tse": tse, "sim_sinasc": sim_sinasc}
SICONFI_DO_REPOSITORIO = siconfi.CATALOGO
COLETAR = {nome: modulo.coletar for nome, modulo in COM_COLETA.items()}


def fora_do_ar(*args, **opcoes):
    raise rede.ErroDeRede("a fonte não respondeu após 3 tentativas (HTTP 503)")


@pytest.fixture(autouse=True)
def fora_do_ci(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)


@pytest.fixture(scope="module")
def versoes(tmp_path_factory):
    """O que cada coleta grava quando passa. A da educação sai no passo das tabelas, pelo executor."""
    raiz = tmp_path_factory.mktemp("versoes")
    return {"pib": pib_sintetico(raiz / "pib"), "agropecuaria": agro_sintetica(raiz / "agropecuaria"), "cnes": cnes_sintetico(raiz / "cnes"),
            "sim_sinasc": sim_sinasc_sintetico(raiz / "sim_sinasc"), "tse": tse_sintetico(raiz, ligado=True)}


class Execucoes(Publicar):
    """O Publicar inteiro, com as seis ligadas. `sem_fonte` são as bases cuja origem não responde nesta execução."""

    def __init__(self, raiz, monkeypatch, capsys, versoes):
        super().__init__(raiz, monkeypatch, capsys)
        self.versoes = versoes

    def _gravar(self, nome):
        def coletar(municipios, saida, *args, **opcoes):
            shutil.copytree(self.versoes[nome], saida)
            # O resumo sintético do PIB não tem o total do país de cada ano, que o comando só mostra no log.
            return ler(Path(saida) / f"{nome}.json") | ({"anos": {}} if nome == "pib" else {})
        return coletar

    def __call__(self, sem_fonte=(), **opcoes):
        for nome, modulo in COM_COLETA.items():
            falha = functools.partial(COLETAR[nome], pedir=fora_do_ar)
            self.mp.setattr(modulo, "coletar", falha if nome in sem_fonte else self._gravar(nome))
        self.mp.setattr(sim_sinasc, "conferir_anos", fora_do_ar if "sim_sinasc" in sem_fonte else lambda *args: None)
        return super().__call__(falhar=fora_do_ar if "educacao" in sem_fonte else None, **opcoes)

    def das_seis(self):
        return {n: d for n, d in self.site.items() if n.split("/")[:2] in [["dados", p] for p in AS_SEIS.values()]}

    def cruzamentos_da_consulta(self):
        embutido = json.loads(re.search(r'id="catalogo">(.*?)</script>', self.site["consulta/index.html"].decode("utf-8"), re.S)[1])
        return embutido["cruzamentos_da_origem"]

    def metricas_da_consulta(self):
        return [m for c in self.cruzamentos_da_consulta() for m in c["metricas"]], {n: d for n, d in self.site.items() if n.startswith("dados/consulta/")}

    def situacoes(self):
        return {base: item["situacao"] for base, item in self.registro.items()}


@pytest.fixture
def publicar(tmp_path, monkeypatch, capsys, versoes):
    """Só as seis: as finanças públicas ficam desligadas, qualquer que seja a chave no repositório."""
    monkeypatch.setattr(siconfi, "CATALOGO", catalogo_com_chave("siconfi.yaml", False, tmp_path))
    monkeypatch.setattr(tse, "CATALOGO", versoes["tse"].parent / "tse.yaml")
    return Execucoes(tmp_path / "execucoes", monkeypatch, capsys, versoes)


# --- O que o repositório manda publicar -----------------------------------------------------------------------


def test_as_sete_estao_ligadas_e_as_outras_cinco_nao():
    assert set(COM_CHAVE.values()) == {"educacao_no_ar", "siconfi", "inpe", *COM_COLETA}
    assert all(m.publicar_no_site(m.carregar_regras()) for m in (educacao_no_ar, siconfi, *COM_COLETA.values()))
    cat = catalogo.carregar()
    assert cat["bases"]["sih"]["publicacao"] == {"site": False}
    assert not any(m.publicar_no_site(m.carregar_regras()) for m in (caged, sinisa, sinesp, inpe))
    assert set(isoladas.bases(cat)) == {SERIE_POR_ANO, *AS_SEIS, siconfi.BASE}


def test_o_job_que_coleta_tem_uma_hora():
    """A conta está em docs/plano/ci-e-historico.md, em "As seis bases no Publicar"."""
    jobs = yaml.safe_load((WORKFLOWS / "publicar.yml").read_text(encoding="utf-8"))["jobs"]
    assert {nome: job["timeout-minutes"] for nome, job in jobs.items()} == {"construir": 60, "publicar": 15, "conferir": 20}


# --- As execuções ----------------------------------------------------------------------------------------------


def test_primeira_publicacao_e_a_seguinte(publicar):
    e = publicar()
    # Todo passo do job entre a primeira decisão e o site roda, uma vez: nenhuma condição deixa uma das bases para trás. As dependências do
    # SIM e do SINASC já foram instaladas pela educação, a Release do Siconfi, desligado, não é lida, e o INPE, também desligado, não é coletado.
    nomes = [p["name"] for p in passos_do("construir") if p.get("name")]
    esperados = nomes[nomes.index(DECISOES[0]):nomes.index("Site") + 1]
    assert e.rodaram == [n for n in esperados if n not in ("SIM e SINASC: dependências", "Siconfi: Release mensal", "INPE: coleta e contrato")]
    assert (e.codigo, e.erros, e.reprovadas()) == (0, [], {})
    assert e.situacoes() == dict.fromkeys((SERIE_POR_ANO, *AS_SEIS), "publicada")
    # O manifesto só conhecia o que não tem supressão: o 404 das duas que têm, com o site respondendo, é a primeira publicação.
    pedidos = [u.removeprefix(projeto.SITE).split("?")[0] for u, _ in e.site_no_ar.pedidos]
    assert pedidos == ["dados/educacao/educacao.json", "", "dados/sim_sinasc/sim_sinasc.json", ""]
    assert "Educação no ar: nenhuma versão; primeira publicação" in e.log and "SIM e SINASC no ar: nenhuma versão; primeira publicação" in e.log
    # Cada arquivo publicado está no manifesto com o SHA-256 dele, e nada a mais foi para as pastas das bases.
    registrados = {n: a for base in AS_SEIS for n, a in e.registro[base]["arquivos"].items()}
    assert registrados == {n: {"sha256": rede.sha256(d), "bytes": len(d)} for n, d in e.das_seis().items()}
    versao = json.loads(e.site["versao.json"])
    assert all(versao[chave].endswith(f"com os arquivos em dados/{chave}") for chave in AS_SEIS.values())
    html = e.pagina()
    Pagina(html)
    assert len(e.site[SANTOS]) < 100_000
    for secao in ("educacao", "pib", "agropecuaria", "cnes", "sim-sinasc", "tse"):
        assert html.count(f'<h2 id="{secao}"') == 1, secao
    metricas, series = e.metricas_da_consulta()
    assert metricas == METRICAS + ["comparecimento_presidente"] and set(series) == SERIES | RECORTE
    assert not e.cruzamentos_da_consulta()[-1]["mantida"] and not RECORTE.intersection(registrados)
    # A seguinte confere no site as duas que têm supressão, e publica tudo de novo.
    antes = e.das_seis()
    e = publicar(coleta=SEMANA_SEGUINTE)
    assert (e.codigo, e.erros) == (0, []) and e.das_seis() == antes and set(e.situacoes().values()) == {"publicada"}
    pedidos = {u.removeprefix(projeto.SITE).split("?")[0] for u, _ in e.site_no_ar.pedidos}
    assert pedidos == {n for n in antes if n.startswith(("dados/educacao/", "dados/sim_sinasc/"))}
    assert e.metricas_da_consulta() == (metricas, series)


def test_primeira_publicacao_sem_eleicoes_preserva_as_demais_consultas(publicar):
    e = publicar(sem_fonte=["tse"])
    assert e.codigo == 1 and set(e.reprovadas()) == {tse.BASE}
    assert e.situacoes() == dict.fromkeys((SERIE_POR_ANO, *AS_SEIS), "publicada") | {tse.BASE: "fora"}
    metricas, series = e.metricas_da_consulta()
    assert metricas == METRICAS and set(series) == SERIES
    assert "comparecimento_presidente" not in e.pagina() and not any(n.startswith("dados/tse/") for n in e.site)


def test_primeira_publicacao_com_todas_as_fontes_fora_do_ar_sai_sem_as_seis(publicar, tmp_path):
    e = publicar(sem_fonte=AS_SEIS.values())
    assert set(e.reprovadas()) == set(AS_SEIS) and e.codigo == 1 and len(e.erros) == 6 and e.site_no_ar.pedidos == []
    assert e.situacoes() == {SERIE_POR_ANO: "publicada"} | dict.fromkeys(AS_SEIS, "fora") and not e.das_seis()
    assert all("não tem versão desta base no site" in e.registro[b]["porque"] for b in AS_SEIS)
    assert e.metricas_da_consulta() == (["populacao_estimada"], {})
    # O resto do site é, byte a byte, o de sempre.
    site.construir(coleta_com_serie()[0], catalogo.carregar(), tmp_path / "direto", execucao="1")
    assert e.site == arquivos(tmp_path / "direto") and set(SERIE) <= set(e.site)
    # E a execução seguinte, com as fontes de volta, ainda é a primeira publicação delas.
    e = publicar()
    assert (e.codigo, e.erros) == (0, []) and set(e.situacoes().values()) == {"publicada"}


@pytest.mark.parametrize("sem_fonte", [*([nome] for nome in AS_SEIS.values()), list(AS_SEIS.values())], ids=[*AS_SEIS.values(), "todas"])
def test_fonte_fora_do_ar_depois_de_publicada_mantem_a_versao_no_ar(sem_fonte, publicar):
    antes, da_consulta = publicar().das_seis(), publicar.metricas_da_consulta()
    e = publicar(sem_fonte=sem_fonte, coleta=SEMANA_SEGUINTE)
    caidas = {base for base, nome in AS_SEIS.items() if nome in sem_fonte}
    assert set(e.reprovadas()) == caidas and e.codigo == 1 and len(e.erros) == len(caidas)
    assert e.situacoes() == {b: "mantida" if b in caidas else "publicada" for b in (SERIE_POR_ANO, *AS_SEIS)}
    # Igual byte a byte ao que estava no ar, com a seção na página.
    assert e.das_seis() == antes and all(f"dados/{nome}/" in "".join(antes) for nome in AS_SEIS.values())
    assert e.pagina().count("<h2 id=") >= 6
    # A consulta deriva os mesmos arquivos da versão publicada ou mantida, sem acrescentá-los ao manifesto.
    assert e.metricas_da_consulta() == da_consulta and set(da_consulta[1]) == SERIES | RECORTE
    recorte, = [c for c in e.cruzamentos_da_consulta() if c["base"] == tse.BASE]
    assert recorte["mantida"] is ("tse" in sem_fonte)
    assert {recorte["ficha"], recorte["arquivo"]} == RECORTE
    assert not RECORTE.intersection(e.registro[tse.BASE]["arquivos"])


def test_versao_no_ar_que_nao_responde_para_o_job_antes_do_site(publicar):
    """Sem saber o que está no ar, as duas bases com supressão não seguem. O site anterior continua no ar, com as seis."""
    publicar()
    no_ar = publicar.no_ar_dir
    for caminho, quem in (("dados/educacao/educacao.json", "Educação"), ("dados/sim_sinasc/sim_sinasc.json", "SIM e SINASC")):
        with pytest.raises(Parou, match=f"{quem}: versão no ar"):
            publicar(trocas={caminho: rede.ErroDeRede("timeout")})
        assert publicar.no_ar_dir == no_ar and not (publicar.pasta / "build" / "site").exists() and publicar.reprovadas() == {}


# --- As sete, com as finanças públicas -------------------------------------------------------------------------


@pytest.fixture
def com_siconfi(publicar, tmp_path, monkeypatch):
    """`publicar`, com o catálogo do Siconfi que está no repositório. A Release é o que `release["serve"]` diz."""
    versao, release = siconfi_sintetico(tmp_path / "release"), {"serve": True}
    def baixar(saida, regras):
        if not release["serve"]:
            fora_do_ar()
        shutil.copytree(versao, saida)
        return ler(saida / "siconfi.json")
    monkeypatch.setattr(siconfi, "CATALOGO", SICONFI_DO_REPOSITORIO)
    monkeypatch.setattr(siconfi, "baixar", baixar)
    return publicar, release


def test_as_sete_na_primeira_publicacao_na_seguinte_e_sem_a_release(com_siconfi):
    publicar, release = com_siconfi
    e = publicar()
    as_sete = (*AS_SEIS, siconfi.BASE)
    assert (e.codigo, e.erros, e.situacoes()) == (0, [], dict.fromkeys((SERIE_POR_ANO, *as_sete), "publicada"))
    assert "Siconfi: Release mensal" in e.rodaram
    html, do_siconfi = e.pagina(), {n: d for n, d in e.site.items() if n.startswith("dados/siconfi/")}
    Pagina(html)
    assert len(e.site[SANTOS]) < 100_000 and html.count('<h2 id="siconfi"') == 1 and len(do_siconfi) == 8
    assert all(len(d) < 100_000 for n, d in e.site.items() if n.endswith(".html"))
    assert e.registro[siconfi.BASE]["arquivos"] == {n: {"sha256": rede.sha256(d), "bytes": len(d)} for n, d in do_siconfi.items()}
    das_seis = e.das_seis()
    # A Release some: só as finanças públicas reprovam, e o site inteiro sai com os mesmos arquivos.
    release["serve"] = False
    e = publicar(coleta=SEMANA_SEGUINTE)
    assert set(e.reprovadas()) == {siconfi.BASE} and e.codigo == 1 and len(e.erros) == 1
    assert e.situacoes() == dict.fromkeys((SERIE_POR_ANO, *AS_SEIS), "publicada") | {siconfi.BASE: "mantida"}
    assert e.das_seis() == das_seis and {n: d for n, d in e.site.items() if n.startswith("dados/siconfi/")} == do_siconfi
    # Todas fora do ar ao mesmo tempo: o site continua com as sete.
    e = publicar(sem_fonte=AS_SEIS.values())
    assert set(e.reprovadas()) == set(as_sete) and len(e.erros) == 7 and e.situacoes() == {SERIE_POR_ANO: "publicada"} | dict.fromkeys(as_sete, "mantida")
    assert e.das_seis() == das_seis and e.pagina().count('<h2 id="siconfi"') == 1


@pytest.mark.parametrize("serve", [True, False], ids=["com_a_release", "sem_a_release"])
def test_as_financas_entram_com_as_seis_ja_no_ar(serve, com_siconfi, tmp_path, monkeypatch):
    """A primeira execução depois de ligar: o manifesto conhece as seis, e das finanças não há versão anterior para manter."""
    publicar, release = com_siconfi
    monkeypatch.setattr(siconfi, "CATALOGO", catalogo_com_chave("siconfi.yaml", False, tmp_path))
    e = publicar()
    assert (e.codigo, e.situacoes()) == (0, dict.fromkeys((SERIE_POR_ANO, *AS_SEIS), "publicada")) and "Siconfi: Release mensal" not in e.rodaram
    das_seis = e.das_seis()
    monkeypatch.setattr(siconfi, "CATALOGO", SICONFI_DO_REPOSITORIO)
    release["serve"] = serve
    e = publicar(coleta=SEMANA_SEGUINTE)
    assert e.situacoes() == dict.fromkeys((SERIE_POR_ANO, *AS_SEIS), "publicada") | {siconfi.BASE: "publicada" if serve else "fora"}
    assert (e.codigo, len(e.erros), set(e.reprovadas())) == ((0, 0, set()) if serve else (1, 1, {siconfi.BASE})) and e.das_seis() == das_seis
    assert sum(n.startswith("dados/siconfi/") for n in e.site) == (8 if serve else 0) and e.pagina().count('<h2 id="siconfi"') == int(serve)
