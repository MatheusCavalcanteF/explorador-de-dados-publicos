"""A navegação por assunto: o índice da página de município, montado a partir das seções que ela tem, e o acesso da página inicial à consulta."""
import re
from pathlib import Path

import pytest
from conftest import sem_indice
from test_site import coleta
from test_site_agropecuaria import agro_sintetica
from test_site_cnes import cnes_sintetico
from test_site_educacao import educacao_sintetica
from test_site_inpe import inpe_sintetico
from test_site_pib import Pagina, pib_sintetico
from test_site_siconfi import siconfi_sintetico
from test_site_sim_sinasc import sim_sinasc_sintetico
from test_site_tse import tse_sintetico

from pipeline import catalogo, inpe, projeto, site, tse

CSS = (Path(__file__).resolve().parent.parent / "web" / "estilo.css").read_text(encoding="utf-8")
CODIGOS = [m["codigo"] for m in coleta()["municipios"]]
INDICE = re.compile(r'<nav class="assuntos" aria-label="Assuntos desta página">.*?</nav>', re.S)
AS_OITO = [("cnes", "Leitos e estabelecimentos de saúde"), ("sim-sinasc", "Óbitos e nascidos vivos"), ("educacao", "Educação"), ("pib", "PIB municipal"),
           ("agropecuaria", "Agropecuária"), ("inpe", "Desmatamento e focos de queimada"), ("siconfi", "Finanças públicas"), ("tse", "Eleições")]


@pytest.fixture(scope="module")
def montar(tmp_path_factory):
    """Monta o site com as bases pedidas, pelo nome da opção local, e devolve o HTML de cada município."""
    raiz = tmp_path_factory.mktemp("navegacao")
    pastas = {"cnes": cnes_sintetico(raiz / "cnes"), "sim_sinasc": sim_sinasc_sintetico(raiz / "vitais"), "pib": pib_sintetico(raiz / "pib"),
              "educacao": educacao_sintetica(raiz / "edu", anos=(2024, 2025)), "agropecuaria": agro_sintetica(raiz / "agro"), "inpe": inpe_sintetico(raiz),
              "siconfi": siconfi_sintetico(raiz / "siconfi"), "tse": tse_sintetico(raiz)}

    def construir(*bases, **opcoes):
        saida = tmp_path_factory.mktemp("site") / "site"
        dados = coleta()
        if "sih" in bases:
            from test_site_sih import particoes  # precisa do pandas, que o Publicar não instala para os testes
            pastas["sih"] = particoes(raiz / "sih")
            dados["fontes"]["estimativa"]["periodo"] = "2025"
        site.construir(dados, catalogo.carregar(), saida, **{f"{b}_local": pastas[b] for b in bases}, **opcoes)
        return {c: (saida / "municipio" / c / "index.html").read_text(encoding="utf-8") for c in CODIGOS}
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv("GITHUB_ACTIONS", raising=False)
        mp.delenv("CI", raising=False)
        mp.setattr(inpe, "CATALOGO", raiz / "inpe.yaml")
        mp.setattr(tse, "CATALOGO", raiz / "tse.yaml")
        construir.todas = tuple(pastas)
        yield construir


@pytest.fixture(scope="module")
def com_as_oito(montar):
    return montar(*montar.todas)


def indice(html):
    """Os pares (âncora, texto) do índice da página, que é um só."""
    nav, = INDICE.findall(html)
    return re.findall(r'<li><a href="#([^"]+)">([^<]+)</a></li>', nav)


def assuntos(html):
    """O que a página tem de seção antes de Fonte e método, pelo que a própria seção declara."""
    antes = html[:html.index('<details class="fonte">')]
    return [(nome, re.search(rf'<h2 id="{nome}"[^>]*>(.*?)</h2>', antes)[1]) for nome in re.findall(r'<section [^>]*aria-labelledby="([\w-]+)"', antes)]


def test_o_indice_tem_todos_os_assuntos_da_pagina_com_o_titulo_e_na_ordem_deles(com_as_oito):
    for codigo, html in com_as_oito.items():
        assert indice(html) == assuntos(html) == AS_OITO, codigo


def test_todo_link_do_indice_leva_o_foco_para_uma_ancora_da_mesma_pagina(com_as_oito):
    for codigo, html in com_as_oito.items():
        ids = Pagina(html).ids
        for nome, _ in indice(html):
            assert ids.count(nome) == 1 and html.count(f'<h2 id="{nome}" tabindex="-1">') == 1, (codigo, nome)


def test_o_indice_vem_depois_da_populacao_e_antes_da_primeira_secao_e_o_pular_continua_o_primeiro(com_as_oito):
    for codigo, html in com_as_oito.items():
        ordem = [html.index(t) for t in ('<a class="pular" href="#conteudo">', "População, em pessoas", '<main class="coluna">', '<nav class="assuntos"', '<section class="cnes"')]
        assert ordem == sorted(ordem) and html.index("<a ") == ordem[0], codigo
    # O aviso sobre a população, de quem não tem Censo, fica junto dela, antes do índice.
    novo = com_as_oito["5101837"]
    assert novo.index("O Censo 2022 não traz dado") < novo.index('<nav class="assuntos"')


@pytest.mark.parametrize("fora", ["pib", "tse", "educacao"])
def test_base_ausente_some_do_indice(montar, fora):
    """Desligada e reprovada sem versão no ar chegam do mesmo jeito à página: sem a seção."""
    for html in montar(*(b for b in montar.todas if b != fora)).values():
        assert indice(html) == assuntos(html) == [par for par in AS_OITO if par[0] != fora]


def test_base_reprovada_sem_versao_no_ar_some_do_indice(montar):
    reprovada = {"ibge_pib_municipios": {"erro": "ErroDeContrato", "motivo": "teste", "etapa": "coleta", "em": "2026-11-07T23:23:20Z"}}
    for html in montar("cnes", "agropecuaria", reprovadas=reprovada).values():
        assert [nome for nome, _ in indice(html)] == ["cnes", "agropecuaria"]


def test_a_secao_de_internacoes_que_tem_outros_atributos_tambem_entra(montar):
    pytest.importorskip("pandas")
    for html in montar("sih", "pib").values():
        assert indice(html) == assuntos(html) == [("sih", "Internações no SUS"), ("pib", "PIB municipal")]


def test_com_uma_secao_so_nao_ha_indice(montar):
    for html in montar("pib").values():
        assert len(assuntos(html)) == 1 and '<h2 id="pib">PIB municipal</h2>' in html
        assert "assuntos" not in html and "tabindex" not in html


def test_sem_as_bases_isoladas_a_pagina_nao_muda(montar):
    for html in montar().values():
        assert assuntos(html) == [] and "assuntos" not in html and "tabindex" not in html
        assert re.search(r'(<main class="coluna">|</p>)\n+<details class="fonte">', html)


def test_o_indice_so_acrescenta_e_custa_menos_de_1_kb(montar, com_as_oito):
    """Tirados o índice e o que torna o título focável, cada seção é a que o módulo dela escreveu."""
    sozinha = montar("pib")
    for codigo, html in com_as_oito.items():
        limpo = sem_indice(html)
        assert "tabindex" not in limpo and "assuntos" not in limpo and len(html.encode()) - len(limpo.encode()) < 1_000
        secao = re.search(r'<section class="pib".*?</section>', sozinha[codigo], re.S)[0]
        assert secao in limpo


# --- Estilo ---------------------------------------------------------------------------------------------------


def regra(seletor):
    return re.search(rf"^{re.escape(seletor)} \{{(.*?)\}}", CSS, re.S | re.M)[1]


def test_o_indice_quebra_a_linha_e_o_titulo_nao_cola_no_topo_ao_saltar():
    assert "flex-wrap: wrap" in regra(".assuntos ul") and "nowrap" not in regra(".assuntos ul") + regra(".assuntos a")
    assert "scroll-margin-top" in regra(".coluna h2[tabindex]")
    # O foco visível é o do site: ninguém o desliga.
    assert ":focus-visible { outline: 3px solid var(--foco)" in CSS and "outline: none" not in CSS and "outline: 0" not in CSS


def test_o_indice_nao_sai_no_papel():
    impressao = CSS[CSS.index("@media print"):]
    assert ".assuntos" in re.search(r"([^{};]+)\{ display: none; \}", impressao)[1]


# --- Página inicial -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("ligada", [True, False], ids=["com_a_consulta", "sem_a_consulta"])
def test_pagina_inicial_leva_a_consulta_so_quando_ela_existe(ligada, tmp_path, monkeypatch):
    """A chave é a de projeto.yaml, que manda no site publicado."""
    monkeypatch.setattr(projeto, "CONSTRUTOR", ligada)
    site.construir(coleta(), catalogo.carregar(), tmp_path / "site")
    html = (tmp_path / "site" / "index.html").read_text(encoding="utf-8")
    Pagina(html)
    assert html.count('<a href="consulta/">Comparar municípios</a>') == html.count("consulta/") == int(ligada)
    assert (tmp_path / "site" / "consulta" / "index.html").exists() == ligada
    assert html.index("<a ") == html.index('<a class="pular" href="#conteudo">')
    if ligada:
        # Na placa, junto da busca, e fora do formulário, que só aparece com JavaScript.
        assert html.index('class="placa__lead"') < html.index("Comparar municípios") < html.index("<form")
