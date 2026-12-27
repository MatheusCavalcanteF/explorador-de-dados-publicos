"""Página do município com o SIH, no build local (--sih-local), sobre partições sintéticas."""
import copy
import hashlib
import json
import re
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from test_site import coleta, ler

from pipeline import catalogo, sih, site, site_sih

RAIZ = Path(__file__).resolve().parent.parent


def _gravar(pasta, cid, uf, linhas):
    caminho = pasta / cid / f"uf={uf}.parquet"
    caminho.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table({c: [linha[c] for linha in linhas] for c in linhas[0]}), caminho)
    bruto = caminho.read_bytes()
    return {f"{cid}/uf={uf}.parquet": {"bytes": len(bruto), "sha256": hashlib.sha256(bruto).hexdigest()}}


def _celula(internacoes, oculto=False, prelim=True, arred=None, **extra):
    arred = (not oculto and prelim and internacoes >= 5) if arred is None else arred
    return {"internacoes": None if oculto else internacoes, "oculto": oculto, "preliminar": prelim, "arredondado": arred} | extra


def particoes(pasta: Path, fora_2025: dict | None = None) -> Path:
    """2025 (abril a dezembro preliminares) e 2026 até julho, gravados como o pipeline grava, pela troca do
    conjunto do ano. Em 2026, faixa etária x sexo não passou no critério. Herval d'Oeste (SC) não tem hospital."""
    for ano, ultimo in ((2025, 202607), (2026, 202607)):
        prelim = [str(m) for m in range(ano * 100 + 1, min(ano * 100 + 12, ultimo) + 1) if m > 202503]
        fora = dict(fora_2025 or {}) if ano == 2025 else {"sih_res_ano_faixa12_sexo": {"motivo": "6,3% das internações ficariam ocultas (limite: 5%)"}}
        publicados = ["sih_res_ano", "sih_hosp_ano", "sih_res_mes", "sih_res_ano_capitulo", "sih_res_ano_faixa12_sexo"]
        situacao = {"ano": ano, "coletado_em": "2026-11-08T12:00:00Z", "versao_dos_arquivos": "2026-10-16T17:30",
                    "ultimo_mes": ultimo, "ultimo_mes_fechado": 202503, "preliminares": prelim, "arredondar_multiplo": 5,
                    "publicados": [p for p in publicados if p not in fora], "nao_publicados": fora,
                    "deducao": {"rodou": True, "passou": True, "pequenas_reveladas": 0, "obitos_passou": True}}

        def gravar(p, ano=ano, prelim=prelim, fora=fora):
            arquivos = {}
            gravar_se = lambda cid, uf, linhas: {} if cid in fora else _gravar(p, cid, uf, linhas)
            anual = dict(dias=9000, valor=1.5e6, obitos=55, obitos_oculto=False, obitos_arredondado=True)
            arquivos |= gravar_se("sih_res_ano", "35", [{"mun_res": "3548500"} | _celula(1235, **anual)])
            arquivos |= gravar_se("sih_res_ano", "42", [{"mun_res": "4206504"} | _celula(
                0, oculto=True, dias=None, valor=None, obitos=None, obitos_oculto=True, obitos_arredondado=False)])
            arquivos |= gravar_se("sih_hosp_ano", "35", [{"mun_hosp": "3548500"} | _celula(2410, **anual)])
            # Mês preliminar visível sai em múltiplo de 5, como o pipeline grava (101 vira 100).
            meses = [{"mun_res": "3548500", "mes": str(m)} | _celula((100 + m % 100 + 2) // 5 * 5 if str(m) in prelim else 100 + m % 100,
                                                                       oculto=(m % 100 == 2), prelim=str(m) in prelim, dias=1, valor=1.0)
                     for m in range(ano * 100 + 1, min(ano * 100 + 12, ultimo) + 1)]
            arquivos |= gravar_se("sih_res_mes", "35", meses)
            arquivos |= _gravar(p, "sih_res_ano_capitulo", "35", [{"mun_res": "3548500", "capitulo": "10"} | _celula(300),
                                                                  {"mun_res": "3548500", "capitulo": "15"} | _celula(0, oculto=True)])
            if ano == 2025:
                arquivos |= _gravar(p, "sih_res_ano_faixa12_sexo", "35",
                                    [{"mun_res": "3548500", "faixa12": "20-29", "sexo": s} | _celula(v, oculto=o)
                                     for s, v, o in (("M", 40, False), ("F", 0, True), ("I", 0, True))])
            return arquivos
        sih.gravar_ano(pasta, ano, gravar, situacao)
    return pasta


def _coleta_estimativa(periodo):
    c = copy.deepcopy(coleta())
    c["fontes"]["estimativa"]["periodo"] = periodo
    return c


@pytest.fixture(scope="module")
def com_sih(tmp_path_factory):
    """O site com o SIH, montado uma vez para os testes que só leem as páginas."""
    pasta = tmp_path_factory.mktemp("com_sih")
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv("GITHUB_ACTIONS", raising=False)
        mp.delenv("CI", raising=False)
        site.construir(_coleta_estimativa("2025"), catalogo.carregar(), pasta / "site", execucao="local",
                       sih_local=particoes(pasta / "particoes"))
    return pasta / "site"


def test_sem_a_opcao_local_nao_ha_sih_no_site(tmp_path):
    saida = tmp_path / "site"
    site.construir(coleta(), catalogo.carregar(), saida, execucao="1")
    assert not (saida / "sih.js").exists()
    html = ler(saida, "municipio/3548500/index.html")
    assert "Internações no SUS" not in html and "sih.js" not in html
    assert "sih" not in json.loads(ler(saida, "versao.json"))


def test_celula_oculta_aparece_sempre_igual_e_sem_intervalo(com_sih):
    html = ler(com_sih, "municipio/3548500/index.html")
    assert 'data-v="" data-s="oculto" class="oculto">oculto</td>' in html
    assert "contagem_pequena" not in html and "complementar" not in html
    for pagina in com_sih.rglob("*.html"):
        texto = pagina.read_text(encoding="utf-8")
        assert not re.search(r"&lt;\s*5|<\s*5\b|menos de 5", texto), pagina
    assert "Contagens de 1 a 4 não são publicadas" in html and "Toda célula oculta aparece do mesmo jeito" in html


def test_graficos_saem_das_tabelas_e_o_html_nao_leva_svg(com_sih):
    html = ler(com_sih, "municipio/3548500/index.html")
    secao = html[html.index('<section class="sih"'):html.index("</section>", html.index('<section class="sih"'))]
    assert "<svg" not in secao
    for id_, tipo in (("sih-mes", "colunas"), ("sih-cap-2025", "barras"), ("sih-idade-2025", "piramide")):
        assert f'<div id="{id_}" class="grafico-sih" data-tipo="{tipo}" data-tabela="{id_}-tab"' in secao
        assert f'<table id="{id_}-tab"' in secao
    # O gráfico mensal marca a faixa preliminar pelas linhas da tabela; a pirâmide acha as séries pelo cabeçalho.
    assert '<tr data-p=1><th scope="row" data-v="202504">abr/2025</th>' in secao
    assert 'data-serie="M">Masculino</th><th scope="col" data-serie="F">Feminino</th>' in secao


def test_preliminar_arredondado_marcado_e_taxa_so_em_ano_completo(com_sih):
    html = ler(com_sih, "municipio/3548500/index.html")
    assert 'data-v="1235" data-s="preliminar, arredondado">1.235</td>' in html
    # 2025 está completo e tem estimativa do mesmo ano: a taxa usa o valor arredondado.
    taxa = f"{1000 * 1235 / 429528:.1f}"
    assert f'data-v="{taxa}" data-s="preliminar, arredondado"' in html
    # 2026 só vai até julho: sem taxa, para não comparar meses com um ano inteiro.
    linha_2026 = re.search(r'<tr><th scope="row" data-v="2026">2026 \(até jul/2026\)</th>(.*?)</tr>', html).group(1)
    assert "<td>—</td>" in linha_2026
    assert 'data-v="101" data-s="">101</td>' in html


def test_um_formato_de_mes_so(com_sih):
    html = ler(com_sih, "municipio/3548500/index.html")
    assert "de jan/2025 a jul/2026" in html and "a partir de abr/2025" in html and "Meses fechados até mar/2025" in html
    meses = "janeiro|fevereiro|março|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro"
    assert not re.search(rf"\b({meses}) de 20\d\d", html)
    assert not re.search(r"\b(jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez)\.? de 20\d\d", html)


def test_municipio_sem_hospital_diz_isso_em_vez_de_zeros(com_sih):
    html = ler(com_sih, "municipio/4206504/index.html")
    assert "Nenhuma internação pelo SUS em hospital de Herval d&#x27;Oeste &amp; &lt;Teste&gt; de jan/2025 a jul/2026" in html
    assert "Internações nos hospitais do município" not in html
    assert "Internações nos hospitais do município" in ler(com_sih, "municipio/3548500/index.html")


def test_cruzamento_reprovado_no_ano_diz_por_que(com_sih):
    html = ler(com_sih, "municipio/3548500/index.html")
    assert "não publicado em 2026, porque 6,3% das internações ficariam ocultas (limite: 5%)." in html
    assert "<li>2026, moradores por faixa etária e sexo: 6,3% das internações ficariam ocultas (limite: 5%).</li>" in html


def test_cruzamento_retirado_do_ano_mostra_o_motivo_e_nunca_zero(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)
    motivo = {"motivo": "o teste de dedução revelou contagens com ele no ano"}
    fora = {"sih_res_ano": motivo, "sih_hosp_ano": motivo, "sih_res_mes": motivo}
    saida = tmp_path / "site"
    site.construir(_coleta_estimativa("2025"), catalogo.carregar(), saida, sih_local=particoes(tmp_path / "p", fora))
    html = ler(saida, "municipio/3548500/index.html")
    linha = re.search(r'<tr><th scope="row" data-v="2025">2025</th>(.*?)</tr>', html).group(1)
    nao = ('<td data-v="" data-s="não publicado" data-motivo="o teste de dedução revelou contagens com ele no ano" '
           'class="oculto">não publicado</td>')
    # Internações, taxa, óbitos e hospital: o motivo, em vez de zero ou de uma taxa.
    assert linha.count(nao) == 4 and 'data-v="0"' not in linha
    assert 'class="situacao">Moradores por ano: não publicado, o teste de dedução revelou contagens com ele no ano' in linha
    for nome in ("Moradores por ano", "Hospitais do município por ano", "Moradores por mês"):
        assert f"<strong>{nome}:</strong> não publicado em 2025, porque o teste de dedução revelou contagens com ele no ano." in html
    # A série mensal de 2025 também: nenhum mês como zero; 2026, publicado, segue normal.
    meses = re.findall(r'data-v="2025(\d\d)">[a-z]+/2025</th>(<td[^>]*>[^<]*</td>)', html)
    assert len(meses) == 12 and all(td == nao for _, td in meses)
    assert 'class="situacao">não publicado: o teste de dedução revelou contagens com ele no ano</td>' in html
    assert 'data-v="202601">jan/2026</th><td data-v="100"' in html
    # O município sem linha em 2026 continua com zero onde o cruzamento foi publicado, e sem a frase de "sem hospital",
    # porque em 2025 não dá para saber.
    herval = ler(saida, "municipio/4206504/index.html")
    assert "Nenhuma internação pelo SUS em hospital de" not in herval
    assert re.search(r'data-v="2026">2026 \(até jul/2026\)</th>.*?<td data-v="0" data-s="">0</td><td class="situacao">', herval)


@pytest.mark.parametrize("cid,celulas_anuais,meses_fora", [("sih_res_ano", 3, 0), ("sih_hosp_ano", 1, 0), ("sih_res_mes", 0, 12)])
def test_retirada_isolada_preserva_os_outros_cruzamentos(tmp_path, monkeypatch, cid, celulas_anuais, meses_fora):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)
    motivo = 'critério do ano: "indisponível" <verificação>'
    pasta = particoes(tmp_path / "p", {cid: {"motivo": motivo}})
    saida = tmp_path / "site"
    site.construir(_coleta_estimativa("2025"), catalogo.carregar(), saida, sih_local=pasta)
    html = ler(saida, "municipio/3548500/index.html")
    linha = re.search(r'<tr><th scope="row" data-v="2025">2025</th>(.*?)</tr>', html).group(1)
    assert linha.count('data-s="não publicado"') == celulas_anuais
    assert 'data-v="0"' not in linha
    if celulas_anuais:
        assert 'critério do ano: &quot;indisponível&quot; &lt;verificação&gt;' in linha
    if cid != "sih_res_ano":
        assert 'data-v="1235"' in linha and 'data-v="55"' in linha
    if cid != "sih_hosp_ano":
        assert 'data-v="2410"' in linha
    meses = re.findall(r'data-v="2025\d\d">[a-z]+/2025</th>(<td[^>]*>[^<]*</td>)', html)
    assert len(meses) == 12 and sum('data-s="não publicado"' in td for td in meses) == meses_fora
    assert 'data-v="202601">jan/2026</th><td data-v="100"' in html


@pytest.mark.parametrize("motivo", [None, "", "ausente"])
def test_cruzamento_ausente_dos_publicados_sem_motivo_nao_vira_zero(tmp_path, monkeypatch, motivo):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)
    pasta = particoes(tmp_path / "p", {"sih_res_ano": {"motivo": "reprovado"}})
    arquivo = pasta / "ano=2025" / "situacao.json"
    situacao = json.loads(arquivo.read_text(encoding="utf-8"))
    if motivo == "ausente":
        situacao["nao_publicados"].pop("sih_res_ano")
    else:
        situacao["nao_publicados"]["sih_res_ano"]["motivo"] = motivo
    arquivo.write_text(json.dumps(situacao), encoding="utf-8")
    saida = tmp_path / "site"
    site.construir(_coleta_estimativa("2025"), catalogo.carregar(), saida, sih_local=pasta)
    html = ler(saida, "municipio/3548500/index.html")
    linha = re.search(r'<tr><th scope="row" data-v="2025">2025</th>(.*?)</tr>', html).group(1)
    assert linha.count('data-s="não publicado"') == 3
    assert "motivo não informado" in linha and 'data-v="0"' not in linha


def test_particao_ausente_para_o_build_e_linha_ausente_e_zero(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)
    pasta = particoes(tmp_path / "particoes")
    # Linha ausente num arquivo que existe é zero: Herval não aparece em sih_hosp_ano, e a página diz isso.
    assert "4206504" not in pq.read_table(pasta / "ano=2025" / "sih_hosp_ano" / "uf=35.parquet").column("mun_hosp").to_pylist()
    (pasta / "ano=2025" / "sih_hosp_ano" / "uf=35.parquet").unlink()
    with pytest.raises(site_sih.ErroSIH, match=r"sih_hosp_ano.uf=35.parquet: listado em situacao.json de 2025, mas ausente"):
        site.construir(coleta(), catalogo.carregar(), tmp_path / "site", sih_local=pasta)


def test_opcao_local_para_no_ci_e_nao_toca_no_catalogo(tmp_path, monkeypatch):
    antes = hashlib.sha256((RAIZ / "catalogo" / "catalogo.yaml").read_bytes()).hexdigest()
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    with pytest.raises(site.ErroBuildLocal):
        site.construir(coleta(), catalogo.carregar(), tmp_path / "site", sih_local=particoes(tmp_path / "p"))
    assert not (tmp_path / "site").exists()
    assert hashlib.sha256((RAIZ / "catalogo" / "catalogo.yaml").read_bytes()).hexdigest() == antes


def test_sih_continua_fora_da_publicacao():
    cat = catalogo.carregar()
    assert cat["bases"]["sih"]["publicacao"] == {"site": False}
    for workflow in (RAIZ / ".github" / "workflows").glob("*.yml"):
        assert "--sih-local" not in workflow.read_text(encoding="utf-8"), workflow.name
    # No Publicar, o SIH só roda se o catálogo mandar publicar, e com a versão no ar como anterior. O que
    # ele grava não vira artefato nem entra no site. Os detalhes estão em test_release.py.
    import yaml
    passos = yaml.safe_load((RAIZ / ".github" / "workflows" / "publicar.yml").read_text(encoding="utf-8"))["jobs"]
    for job in passos.values():
        for passo in job["steps"]:
            texto = json.dumps(passo, ensure_ascii=False)
            if "pipeline sih " in texto or "pipeline no-ar" in texto:
                assert passo.get("if") == "steps.sih.outputs.publicar == 'true'", passo.get("name")
            # As mesmas dependências servem à educação, que só as instala quando a coleta do INEP passou, e ela só roda se o
            # catálogo da educação mandar (test_educacao_no_ar.py), e quando o SIH não rodou. E ao SIM com o SINASC, que só as instala
            # quando nenhum dos dois instalou (test_sim_sinasc_no_ar.py).
            if "requirements-sih" in texto:
                assert passo.get("if") in ("steps.sih.outputs.publicar == 'true'",
                                           "steps.inep-coleta.outputs.segue == 'true' && steps.sih.outputs.publicar != 'true'",
                                           "steps.sim-sinasc-consulta.outputs.segue == 'true' && steps.sih.outputs.publicar != 'true' "
                                           "&& steps.inep-coleta.outputs.segue != 'true'"), passo.get("name")
            assert "particoes" not in texto and "build/sih" not in texto.replace("--trabalho build/sih --saida build/sih-medicao", "")


def test_a_pagina_mostra_exatamente_a_superficie(tmp_path, monkeypatch):
    """A página desenhada das partições e a desenhada do arquivo da superfície são a mesma: a superfície é tudo o
    que a página mostra do SIH, e o arquivo guarda exatamente isso."""
    from pipeline import sih_superficie
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)
    cat = catalogo.carregar()
    assert set(site_sih.TABELAS) == set(cat["bases"]["sih"]["superficie"]["cruzamentos"])
    pasta = particoes(tmp_path / "particoes")
    sup = sih_superficie.extrair(pasta, cat)
    arquivo = tmp_path / "superficie.parquet"
    sih_superficie.gravar(sup, arquivo, cat)
    from pipeline.saidas import DestinoInvalido
    with pytest.raises(DestinoInvalido, match="entrada"):
        site.construir(_coleta_estimativa("2025"), cat, pasta, execucao="local", sih_local=pasta)
    paginas = {}
    for nome, origem in (("particoes", pasta), ("arquivo", arquivo)):
        destino = tmp_path / f"site-{nome}"
        site.construir(_coleta_estimativa("2025"), cat, destino, execucao="local", sih_local=origem)
        paginas[nome] = {m: ler(destino, f"municipio/{m}/index.html") for m in ("3548500", "4206504")}
    assert paginas["particoes"] == paginas["arquivo"]
    # Óbitos só por residência no ano; dias e valor pago, que a página não mostra, não estão na superfície.
    assert set(sup.tabelas[2025, "sih_hosp_ano"].column_names) == {"mun_hosp", "internacoes", "oculto", "arredondado", "preliminar"}
    assert "obitos" in sup.tabelas[2025, "sih_res_ano"].column_names
    assert not any({"dias", "valor"} & set(t.column_names) for t in sup.tabelas.values())


def test_detalhe_publicavel_fora_da_superficie_nao_vira_zero():
    """Ano que saiu dos dois mais novos com um só dos detalhes no ar: o outro não aparece como zero."""
    publicados = ["sih_res_ano", "sih_res_ano_capitulo", "sih_res_ano_faixa12_sexo"]
    dados = {"anos": [2024, 2025, 2026], "situacoes": {2024: {
        "publicados": publicados, "nao_publicados": {}, "detalhe_mantido": ["sih_res_ano_capitulo"],
        "superficie": {"sih_res_ano": ["internacoes", "obitos"], "sih_res_ano_capitulo": ["internacoes"]}}}}
    assert site_sih._nao_publicado(dados, "sih_res_ano_capitulo", 2024) is None
    assert site_sih._nao_publicado(dados, "sih_res_ano_faixa12_sexo", 2024) == (
        "esse detalhe não estava publicado quando o ano saiu dos dois mais novos")
