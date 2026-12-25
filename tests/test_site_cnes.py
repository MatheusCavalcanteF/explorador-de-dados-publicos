"""Página do município com os leitos e os estabelecimentos de saúde, no build local (--cnes-local), sobre Parquets sintéticos.

Os arquivos saem de cnes.coletar(), com a origem falsa de test_cnes.py: o formato é o da coleta, e não uma cópia feita aqui. Sem
rede e sem requirements-sih.txt.
"""
import ast
import copy
import hashlib
import json
import re
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import test_cnes as origem_falsa
from test_cnes import AGORA, PESSOAIS, REAIS, Origem, estabelecimento, unidade
from test_site import coleta, ler
from test_site_agropecuaria import agro_sintetica
from test_site_educacao import educacao_sintetica
from test_site_pib import Pagina, pib_sintetico

from pipeline import __main__ as cli
from pipeline import catalogo, cnes, site, site_cnes

RAIZ = Path(__file__).resolve().parent.parent
SANTOS, HERVAL, BOA = "3548500", "4206504", "5101837"
# Um de cada caso, além dos três do site de teste: ganhou leito, perdeu leito, só uma competência com UTI, hospital ativo sem
# leito, leito sem hospital ativo e nenhum estabelecimento ativo.
GANHOU, PERDEU, UTI_NOVA, SEM_LEITO, SEM_HOSPITAL, SEM_ATIVO = "5106174", "2313955", "2101202", "1100023", "2916302", "3117207"
MUNICIPIOS = origem_falsa.MUNICIPIOS | {HERVAL: "SC", GANHOU: "MT", PERDEU: "CE", UTI_NOVA: "MA", SEM_LEITO: "RO", SEM_HOSPITAL: "BA"}
CABECALHO = ["Quantidade", "dezembro de 2025", "novembro de 2026"]


def leitos_da_origem():
    """Os de test_cnes, com os municípios daqui. Em Santos, cada competência tem um número só dela."""
    saida = origem_falsa.leitos_da_origem()
    for ano, linhas in saida.items():
        for competencia in sorted({l["COMP"] for l in linhas}):
            extras = [(HERVAL, "8000001", 1234, 1000, 40, 25), (SEM_HOSPITAL, "8000005", 12, 12, 0, 0)]
            extras += [(GANHOU, "8000002", 2, 1, 0, 0)] if ano == 2026 else [(PERDEU, "8000003", 20, 20, 0, 0)]
            extras += [(UTI_NOVA, "8000004", 30, 20, 10 if ano == 2026 else 0, 6 if ano == 2026 else 0)]
            linhas += [unidade(competencia, codigo, registro, *valores) for codigo, registro, *valores in extras]
    return saida


def cadastro_da_origem():
    linhas = [estabelecimento(1000 + i, c) for i, c in enumerate(MUNICIPIOS) if c not in (SEM_ATIVO, HERVAL)]
    novos = [(SANTOS, "5"), (SANTOS, "21"), (SANTOS, "73"), (SANTOS, "70"), (SANTOS, "1"), (SANTOS, "36"), (SANTOS, "22"), (HERVAL, "5"), (HERVAL, "43"), (GANHOU, "5"),
             (PERDEU, "5"), (UTI_NOVA, "7"), (SEM_LEITO, "15")]
    linhas += [estabelecimento(2000 + i, c, t, "4000" if t == "22" else "1244") for i, (c, t) in enumerate(novos)]
    return [*linhas, estabelecimento(3000, SEM_ATIVO, motivo="08")]


def regras():
    r = copy.deepcopy(REAIS)
    r["tabelas"]["leitos"] |= {"faixas": {"leitos_existentes": [500, 9000], "municipios": [20, 60]}, "variacao_mensal_maxima_pct": 5}
    r["tabelas"]["estabelecimentos"] |= {"faixas": {"estabelecimentos": [30, 500]}, "maximo_municipios_sem_ativo": 1}
    return r


def cnes_sintetico(pasta, mudar=lambda resumo: None, mexer=lambda tabelas: None):
    """A saída de `python -m pipeline.cnes coletar`. `mexer` troca as tabelas, com o SHA-256 refeito, e `mudar`, o resumo no fim."""
    cnes.coletar(MUNICIPIOS, pasta, regras=regras(), pedir=Origem(leitos_da_origem(), cadastro_da_origem()), agora=AGORA)
    resumo = json.loads((pasta / "cnes.json").read_text(encoding="utf-8"))
    tabelas = {n: pq.read_table(pasta / n) for n in resumo["arquivos"]}
    originais = dict(tabelas)
    mexer(tabelas)
    for nome, tabela in tabelas.items():
        if tabela is not originais[nome]:
            pq.write_table(tabela, pasta / nome, compression="NONE")
            bruto = (pasta / nome).read_bytes()
            resumo["arquivos"][nome] = {"linhas": tabela.num_rows, "bytes": len(bruto), "sha256": hashlib.sha256(bruto).hexdigest()}
    mudar(resumo)
    (pasta / "cnes.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return pasta


@pytest.fixture(autouse=True)
def fora_do_ci(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)


@pytest.fixture(scope="module")
def pasta(tmp_path_factory):
    return cnes_sintetico(tmp_path_factory.mktemp("cnes") / "cnes")


@pytest.fixture(scope="module")
def dados(pasta):
    return site_cnes.carregar(pasta)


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
        site.construir(coleta(), catalogo.carregar(), raiz / "com", execucao="1", cnes_local=pasta)
    return arquivos(raiz / "sem"), arquivos(raiz / "com")


def secao(codigo, dados, nome="Município"):
    html = site_cnes.secao({"codigo": codigo, "nome": nome}, dados)
    Pagina(html)
    return html


def bloco(html, titulo):
    """Da marca <h3> que começa com `titulo` até a próxima."""
    (parte,) = [p for p in html.split("<h3>")[1:] if p.startswith(titulo)]
    return "<h3>" + parte.replace("\n</section>", "")


def linhas(html):
    """As linhas das tabelas. O rótulo vem com a parte de baixo separada por espaço."""
    return Pagina(re.sub(r'<br>(<span class="situacao">)?', " ", html.replace("</span>", ""))).linhas


def paragrafos(html):
    return re.findall(r"<p[^>]*>(.*?)</p>", html)


# --- Isolamento -----------------------------------------------------------------------------------------------


def test_so_usa_a_biblioteca_padrao_pyarrow_e_yaml():
    importados = set()
    for no in ast.walk(ast.parse((RAIZ / "pipeline" / "site_cnes.py").read_text(encoding="utf-8"))):
        if isinstance(no, ast.Import):
            importados |= {a.name.split(".")[0] for a in no.names}
        elif isinstance(no, ast.ImportFrom):
            assert not no.level, "nenhum módulo do pipeline"
            importados.add(no.module.split(".")[0])
    assert importados - set(sys.stdlib_module_names) == {"pyarrow", "yaml"}


def test_sem_a_opcao_nao_ha_vestigio_do_cnes(sites):
    sem, _ = sites
    for nome, bruto in sem.items():
        if nome.startswith("municipio/"):
            html = bruto.decode("utf-8")
            for termo in ("CNES", "cnes", "Leito", "leito", "UTI", "Estabelecimentos de saúde", "OpenDataSUS"):
                assert termo not in html, (nome, termo)
    assert "cnes" not in json.loads(sem["versao.json"]) and not [n for n in sem if "cnes" in n]


def test_a_opcao_so_acrescenta_dois_blocos_as_paginas_de_municipio(sites, dados):
    sem, com = sites
    paginas = {f"municipio/{c}/index.html": (c, n) for c, n in ((SANTOS, "Santos"), (HERVAL, "Herval d'Oeste & <Teste>"), (BOA, "Boa Esperança do Norte"))}
    assert sem.keys() == com.keys()                        # os Parquets não vão para o site
    assert {n for n in sem if sem[n] != com[n]} == {"versao.json", *paginas}
    for pagina, (codigo, nome) in paginas.items():
        html = com[pagina].decode("utf-8")
        Pagina(html)
        for trecho in ("\n" + site_cnes.secao({"codigo": codigo, "nome": nome}, dados), "\n" + site_cnes.fonte(dados)):
            assert html.count(trecho) == 1
            html = html.replace(trecho, "")
        # Tirando os dois, sobra a página de sempre, byte a byte.
        assert html.encode("utf-8") == sem[pagina]
    versao = json.loads(com["versao.json"])
    assert versao.pop("cnes") == "build local, fora do catálogo publicado" and versao == json.loads(sem["versao.json"])


@pytest.mark.parametrize("variavel", ["GITHUB_ACTIONS", "CI"])
def test_opcao_local_para_no_ci_sem_criar_saida_nem_tocar_catalogo(tmp_path, monkeypatch, variavel, pasta):
    catalogos = [RAIZ / "catalogo" / n for n in ("catalogo.yaml", "cnes.yaml")]
    antes = [c.read_bytes() for c in catalogos]
    monkeypatch.setenv(variavel, "true")
    with pytest.raises(site.ErroBuildLocal, match="--cnes-local é só para build local: no CI, o CNES segue publicacao.site de catalogo/cnes.yaml"):
        site.construir(coleta(), catalogo.carregar(), tmp_path / "site", cnes_local=pasta)
    assert not (tmp_path / "site").exists() and [c.read_bytes() for c in catalogos] == antes and REAIS["publicacao"] == {"site": False}


def test_nenhum_workflow_usa_a_opcao_e_nao_ha_opcao_que_publique(capsys):
    for workflow in (RAIZ / ".github" / "workflows").glob("*.yml"):
        assert "--cnes" not in workflow.read_text(encoding="utf-8"), workflow.name
    with pytest.raises(SystemExit):
        cli.main(["construir", "--help"])
    assert set(re.findall(r"--cnes[a-z-]*", capsys.readouterr().out)) == {"--cnes-local"}


# --- Leitos ---------------------------------------------------------------------------------------------------


def test_leitos_com_uma_coluna_por_competencia_e_a_parte_dita_em_cada_linha(dados):
    html = secao(SANTOS, dados, "Santos")
    assert html.startswith('<section class="cnes" aria-labelledby="cnes">\n<h2 id="cnes">Leitos e estabelecimentos de saúde</h2>\n<h3>Leitos em dezembro de 2025 e novembro de 2026</h3>')
    for proibido in ("<svg", "<script", "style=", "<details"):
        assert proibido not in html
    leitos = bloco(html, "Leitos em")
    # 100 + 12 em dezembro de 2025; 100 + 23 mais 7 da segunda unidade em novembro de 2026.
    assert linhas(leitos) == [
        CABECALHO, ["Leitos existentes", "112", "130"], ["Leitos que atendem o SUS parte dos existentes", "62", "80"], ["Leitos de UTI parte dos existentes", "12", "12"],
        ["Leitos de UTI que atendem o SUS parte dos dois acima", "5", "5"], ["Unidades com leito hospitais e outras", "1", "2"]]
    assert paragrafos(leitos) == ["Leito é estoque: cada coluna é a quantidade cadastrada naquele mês, e os meses não se somam. Leito cadastrado não quer dizer leito livre nem ocupado."]
    assert linhas(secao(HERVAL, dados))[1] == ["Leitos existentes", "1.234", "1.234"]


def test_nenhuma_soma_de_competencias_nem_de_partes(dados):
    html = secao(SANTOS, dados)
    for soma in (112 + 130, 62 + 80, 112 + 62, 130 + 80, 130 + 80 + 12, 1 + 2, 12 + 5):
        assert f">{soma}<" not in html
    assert not re.search(r"\b2025 a 2026\b|no ano|total de leitos", html, re.I)


def test_partes_ditas_na_tela_sao_as_do_catalogo():
    metricas, pares = REAIS["tabelas"]["leitos"]["metricas"], REAIS["tabelas"]["leitos"]["nao_passa_de"]
    assert set(site_cnes.LINHAS_DE_LEITOS) == set(metricas)
    for metrica, (rotulo, parte) in site_cnes.LINHAS_DE_LEITOS.items():
        de = {metricas[metrica].get("parte_de")} | {todo for m, todo in pares if m == metrica}
        assert {"": {None}, "hospitais e outras": {None}, "parte dos existentes": {"leitos_existentes"}, "parte dos dois acima": {"leitos_uti", "leitos_sus"}}[parte] == de
        if metrica != "unidades_com_leito":
            assert rotulo.replace("<br>", " ") == metricas[metrica]["rotulo"]
    # "Acima" vale porque a ordem é esta.
    assert list(site_cnes.LINHAS_DE_LEITOS)[:4] == ["leitos_existentes", "leitos_sus", "leitos_uti", "leitos_uti_sus"]
    grupos = {m: r["rotulo"] for m, r in REAIS["tabelas"]["estabelecimentos"]["metricas"].items() if m != "estabelecimentos"}
    assert {g: r.replace("<br>", " ").replace(" (CAPS)", "") for g, (r, _) in site_cnes.GRUPOS.items()} == grupos
    assert all(r.replace("<br>", " ").lower() == frase.lower() for r, frase in site_cnes.GRUPOS.values())


@pytest.mark.parametrize("codigo, valores, quando", [
    (GANHOU, [["0", "2"], ["0", "1"], ["0", "1"]], "Em dezembro de 2025, o CNES não listava nenhuma unidade com leito em Lugar."),
    (PERDEU, [["20", "0"], ["20", "0"], ["1", "0"]], "Em novembro de 2026, o CNES não listava nenhuma unidade com leito em Lugar."),
])
def test_quem_tem_leito_numa_competencia_e_zero_na_outra_mostra_as_duas(dados, codigo, valores, quando):
    leitos = bloco(secao(codigo, dados, "Lugar"), "Leitos em dezembro de 2025 e novembro de 2026")
    cabecalho, *corpo = linhas(leitos)
    assert cabecalho == CABECALHO and [l[1:] for l in corpo] == valores and f'<p class="nota">{quando}</p>' in leitos
    assert "Nenhum leito de UTI cadastrado em dezembro de 2025 nem em novembro de 2026." in leitos and "Leitos de UTI" not in leitos


def test_uti_em_uma_so_competencia_mostra_as_linhas_com_o_zero(dados):
    leitos = bloco(secao(UTI_NOVA, dados), "Leitos em")
    assert linhas(leitos)[3:5] == [["Leitos de UTI parte dos existentes", "0", "10"], ["Leitos de UTI que atendem o SUS parte dos dois acima", "0", "6"]]
    assert "Nenhum leito de UTI" not in leitos and "não listava" not in leitos


def test_municipio_sem_leito_nas_duas_tem_so_o_texto(dados):
    leitos = bloco(secao(BOA, dados, "Boa Esperança do Norte"), "Leitos")
    assert leitos.strip() == ('<h3>Leitos</h3>\n<p class="nota">Em dezembro de 2025 e em novembro de 2026, nenhum hospital, unidade mista ou pronto-socorro de Boa Esperança do Norte '
                              "tinha leito cadastrado no CNES.</p>\n<p>Hospital-dia, clínicas e CAPS também podem ter leito, e esta lista não os cobre.</p>")
    assert "<table" not in leitos


# --- Estabelecimentos -----------------------------------------------------------------------------------------


def test_estabelecimentos_no_dia_da_copia_com_os_quatro_grupos(dados):
    html = bloco(secao(SANTOS, dados), "Estabelecimentos de saúde ativos em 23/12/2026")
    assert linhas(html) == [["Estabelecimentos", "23/12/2026"], ["Total de ativos", "8"], ["Postos e centros de saúde", "2"], ["Hospitais, unidades mistas e prontos-socorros", "2"],
                            ["Unidades de pronto atendimento", "1"], ["Centros de atenção psicossocial (CAPS)", "1"]]
    # O total tem o consultório de pessoa física e a clínica. A página diz que ele os inclui, e não quantos são.
    assert paragrafos(html) == ["Os grupos são partes do total, que inclui também consultórios, clínicas, farmácias, laboratórios e serviços de gestão, públicos e privados. O total "
                                "não é o número de lugares que atendem pelo SUS."]


def test_grupo_que_o_municipio_nao_tem_vira_frase(dados):
    html = bloco(secao(BOA, dados), "Estabelecimentos")
    assert linhas(html)[1:] == [["Total de ativos", "1"], ["Postos e centros de saúde", "1"]] and paragrafos(html)[0].startswith("O grupo é parte do total, que inclui também")
    assert ("Nenhum ativo destes tipos: hospitais, unidades mistas e prontos-socorros; unidades de pronto atendimento; centros de atenção psicossocial (CAPS)." in paragrafos(html))
    so_um = copy.deepcopy(dados)
    so_um.estabelecimentos[SANTOS] |= {"caps": 0}
    assert "Nenhum ativo deste tipo: centros de atenção psicossocial (CAPS)." in secao(SANTOS, so_um)


def test_municipio_so_com_estabelecimentos_de_fora_dos_grupos(dados):
    # Só farmácias e consultórios, por exemplo: a tabela tem o total, e a frase não fala de um grupo que não está nela.
    so_total = copy.deepcopy(dados)
    so_total.estabelecimentos[BOA] = dict.fromkeys(so_total.estabelecimentos[BOA], 0) | {"estabelecimentos": 3}
    html = bloco(secao(BOA, so_total), "Estabelecimentos")
    assert linhas(html)[1:] == [["Total de ativos", "3"]]
    assert paragrafos(html) == [
        "O total inclui consultórios, clínicas, farmácias, laboratórios e serviços de gestão, públicos e privados. Não é o número de lugares que atendem pelo SUS.",
        "Nenhum ativo destes tipos: postos e centros de saúde; hospitais, unidades mistas e prontos-socorros; unidades de pronto atendimento; centros de atenção psicossocial (CAPS)."]


def test_municipio_sem_nenhum_ativo_tem_so_o_texto(dados):
    html = secao(SEM_ATIVO, dados, "Conceição das Pedras")
    assert bloco(html, "Estabelecimentos").strip() == ('<h3>Estabelecimentos de saúde</h3>\n<p class="nota">Em 23/12/2026, o cadastro não tinha nenhum estabelecimento ativo em '
                                                       "Conceição das Pedras.</p>\n<p>O cadastro desativa e reativa registros de um dia para o outro: o zero pode ser passageiro.</p>")
    assert "<table" not in html and "ativos em" not in html


@pytest.mark.parametrize("codigo, aviso", [
    (SEM_LEITO, "Unidade hospitalar ativa pode não ter leito cadastrado: a lista de leitos é de novembro de 2026, e o cadastro, de 23/12/2026."),
    (PERDEU, "Unidade hospitalar ativa pode não ter leito cadastrado: a lista de leitos é de novembro de 2026, e o cadastro, de 23/12/2026."),
    (SEM_HOSPITAL, "A lista de leitos é de novembro de 2026, e o cadastro, de 23/12/2026: entre as duas datas, a unidade com leito saiu dos hospitais ativos."),
])
def test_as_duas_tabelas_que_parecem_se_contradizer_sao_explicadas(dados, codigo, aviso):
    assert f'<p class="nota">{aviso}</p>' in bloco(secao(codigo, dados), "Estabelecimentos")
    for outro in (SANTOS, HERVAL, BOA, GANHOU):
        assert "a lista de leitos é de" not in secao(outro, dados).lower()


def test_municipio_que_a_coleta_nao_traz(dados):
    assert "<table" not in (html := secao("9999999", dados, "Lugar")) and "A coleta do CNES não traz Lugar. A ausência não é zero." in html


# --- Fonte e método -------------------------------------------------------------------------------------------


def test_fonte_diz_orgao_acesso_periodo_arquivos_licenca_supressao_e_ressalvas(sites, dados):
    html = sites[1][f"municipio/{SANTOS}/index.html"].decode("utf-8")
    texto = site_cnes.fonte(dados)
    assert texto in html[html.index('<details class="fonte">'):] and texto == site_cnes.fonte(dados, coleta())
    fichas = dict(re.findall(r"<dt>(.*?)</dt><dd>(.*?)</dd>", texto, re.S))
    assert list(fichas) == ["Órgão e pesquisa", "Acesso", "Período de referência", "Tipos com leito na lista", "Coleta", "Arquivos de origem", "Licença", "Supressão", "Ressalvas"]
    assert fichas["Órgão e pesquisa"] == "Ministério da Saúde. Cadastro Nacional de Estabelecimentos de Saúde (CNES)."
    links = re.findall(r'<a href="(.*?)">', fichas["Acesso"])
    medido = json.loads((RAIZ / "docs" / "medicoes" / "resultados" / "cnes.json").read_text(encoding="utf-8"))["catalogo_opendatasus"]
    assert links[:2] == [medido["hospitais-e-leitos"]["url"], medido["cnes-cadastro-nacional-de-estabelecimentos-de-saude"]["url"]] and all(l.startswith(site_cnes.TABNET) for l in links[2:])
    assert fichas["Período de referência"].startswith("Leitos: dezembro de 2025 e novembro de 2026. Estabelecimentos: 23/12/2026. ") and "Meses não se somam" in fichas["Período de referência"]
    assert fichas["Tipos com leito na lista"] == "hospital geral, hospital especializado, unidade mista, pronto socorro geral e pronto socorro especializado."
    # 06:00 UTC de 25/12 é 03:00 em Brasília; 02:30 UTC de 24/12 ainda é 23/12.
    assert fichas["Coleta"] == "Arquivos baixados em 25/12/2026."
    de_noite = copy.deepcopy(dados)
    de_noite.coletado_em = "2026-12-25T01:30:00Z"
    assert "Arquivos baixados em 24/12/2026." in site_cnes.fonte(de_noite)
    for item in dados.fontes.values():
        assert f'<a href="{item["url"]}">{item["url"].rsplit("/", 1)[1]}</a>' in fichas["Arquivos de origem"] and item["sha256"] in fichas["Arquivos de origem"]
    assert "Cadastro de estabelecimentos: " in fichas["Arquivos de origem"] and "MB, de 23/12/2026. SHA-256" in fichas["Arquivos de origem"]
    licenca = medido["hospitais-e-leitos"]
    assert f'<a href="{licenca["license_url"]}">Creative Commons Atribuição (CC BY)</a>' in fichas["Licença"] and REAIS["base"]["licenca"]["atribuicao"] in fichas["Licença"]
    assert fichas["Supressão"] == f"Não se aplica. {REAIS['base']['supressao']['motivo']}"
    assert fichas["Ressalvas"].count("<li>") == len(REAIS["ressalvas"]) and all(r in fichas["Ressalvas"] for r in REAIS["ressalvas"])


# --- Escape e privacidade -------------------------------------------------------------------------------------


def test_nome_do_municipio_e_textos_do_catalogo_sao_escapados(sites, dados):
    html = sites[1][f"municipio/{HERVAL}/index.html"].decode("utf-8")
    assert "<Teste>" not in html
    ataque, escapado = '<script>alert("x")</script>', "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;"
    ruim = copy.deepcopy(dados)
    ruim.regras["ressalvas"].append(ataque)
    ruim.regras["base"]["supressao"]["motivo"] = ruim.regras["base"]["orgao"] = ruim.regras["base"]["nome"] = ruim.regras["estoque"]["regra"] = ataque
    ruim.regras["base"]["licenca"]["atribuicao"] = ruim.regras["tipos"]["05"] = ruim.fontes["leitos_2025"]["sha256"] = ataque
    ruim.fontes["leitos_2026"]["url"] = f'https://exemplo.org/"onclick="x/{ataque}'
    assert site_cnes.fonte(ruim).count(escapado) >= 8 and "<script" not in site_cnes.fonte(ruim) and '"onclick' not in site_cnes.fonte(ruim)
    # Em todo caso que cita o nome: sem leito, em transição, sem ativo e fora da coleta.
    for codigo in (BOA, GANHOU, PERDEU, SEM_ATIVO, "9999999"):
        texto = secao(codigo, ruim, ataque)
        assert "<script" not in texto and escapado in texto, codigo


def test_nada_de_pessoa_chega_a_pagina(sites, dados):
    for pagina, bruto in sites[1].items():
        for dado in PESSOAIS:
            assert dado.encode() not in bruto, pagina
    for codigo in MUNICIPIOS:
        html = secao(codigo, dados)
        assert not re.search(r"<t[hd][^>]*>[^<]*(consult|pessoa|particular)", html, re.I) and "pessoa física" not in html


@pytest.mark.parametrize("coluna, valores", [("nome", pa.string()), ("consultorios", pa.int32())])
def test_coluna_a_mais_para_o_build(tmp_path, coluna, valores):
    mexer = lambda t: t.update({"estabelecimentos.parquet": t["estabelecimentos.parquet"].append_column(coluna, pa.nulls(len(MUNICIPIOS), valores))})
    with pytest.raises(site_cnes.ErroCnes, match=f"estabelecimentos.parquet: colunas .*'{coluna}'.*, esperadas"):
        site_cnes.carregar(cnes_sintetico(tmp_path / "cnes", mexer=mexer))


# --- Validação ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("mudar, mensagem", [
    *[(lambda r, c=c: r.pop(c), f"falta {c}") for c in ("base", "supressao", "estoque", "tipos", "tabelas", "ressalvas")],
    (lambda r: r["base"].update(orgao="Outro"), "base diverge de catalogo/cnes.yaml: rode de novo"),
    (lambda r: r.update(estoque="Pode somar."), "estoque diverge"),
    (lambda r: r["ressalvas"].pop(), "ressalvas diverge"),
    (lambda r: r["supressao"].update(motivo=""), "supressao diverge"),
    (lambda r: r["tabelas"]["leitos"]["metricas"]["leitos_uti"].pop("parte_de"), "tabelas diverge"),
    (lambda r: r["tabelas"]["estabelecimentos"]["metricas"].update(consultorios={"rotulo": "x", "unidade": "x"}), "tabelas diverge"),
    (lambda r: r.pop("coletado_em"), "sem a data da coleta"),
    (lambda r: r.update(coletado_em="2026-13-45T00:00:00Z"), "sem a data da coleta"),
    (lambda r: r.pop("fontes"), "fontes não são"),
    (lambda r: r["fontes"].pop("leitos_2025"), "fontes não são"),
    (lambda r: r["fontes"]["leitos_2025"].update(url="https://exemplo.org/x.zip"), "fontes.leitos_2025: o endereço diverge"),
    (lambda r: r["fontes"]["leitos_2025"].update(sha256="abc"), "fontes.leitos_2025 sem bytes ou SHA-256"),
    (lambda r: r["fontes"]["leitos_2025"].update(bytes="1"), "fontes.leitos_2025 sem bytes ou SHA-256"),
    (lambda r: r["fontes"]["leitos_2025"].update(bytes=0), "fontes.leitos_2025 sem bytes ou SHA-256"),
    # Passaria na conferência se virasse texto nela, e só quebraria ao desenhar a página.
    (lambda r: r["fontes"]["leitos_2025"].update(sha256=int("1" * 64)), "fontes.leitos_2025 sem bytes ou SHA-256"),
    (lambda r: r["fontes"]["leitos_2025"].update(last_modified="ontem"), "fontes.leitos_2025 sem a data de modificação"),
    (lambda r: r.pop("leitos"), "leitos sem as competências"),
    (lambda r: r["leitos"].update(competencias={"202613": {}}), "leitos sem as competências"),
    # Uma competência só de cada ano: duas do mesmo ano, uma a menos, a ordem trocada ou uma mais velha que a do catálogo param.
    (lambda r: r["leitos"]["competencias"].update({"202612": r["leitos"]["competencias"]["202611"]}), r"as competências \[202512, 202611, 202612\] não são dezembro de cada ano fechado"),
    (lambda r: r["leitos"]["competencias"].pop("202512"), r"as competências \[202611\] não são"),
    (lambda r: r["leitos"].update(competencias=dict(reversed(r["leitos"]["competencias"].items()))), r"as competências \[202611, 202512\] não são"),
    (lambda r: r["leitos"]["competencias"].update({"202610": r["leitos"]["competencias"].pop("202611")}), r"as competências \[202512, 202610\] não são"),
    (lambda r: r["leitos"].update(tipos=["05"]), "leitos.tipos diverge"),
    (lambda r: r["leitos"]["competencias"]["202611"].pop("municipios_com_leito"), "competência 202611 sem a cobertura"),
    (lambda r: r["leitos"]["competencias"]["202611"]["brasil"].pop("leitos_sus"), "leitos de 202611: sem o total do país"),
    (lambda r: r["leitos"]["competencias"]["202611"]["brasil"].update(leitos_sus=1), "a soma dos municípios em 202611 não é o total que cnes.json declara"),
    (lambda r: r["leitos"]["competencias"]["202512"].update(municipios_com_leito=1), "a cobertura de 202512 não é a que cnes.json declara"),
    (lambda r: r.pop("estabelecimentos"), "estabelecimentos sem a data da posição"),
    (lambda r: r["estabelecimentos"].update(posicao_em="25/12/2026"), "estabelecimentos sem a data da posição"),
    (lambda r: r["estabelecimentos"].update(posicao_em="2026-12-24"), "a data da posição dos estabelecimentos não é a do arquivo de origem"),
    (lambda r: r["estabelecimentos"].pop("municipios_sem_ativo"), "estabelecimentos sem a cobertura"),
    (lambda r: r["estabelecimentos"]["municipios_sem_ativo"].clear(), "os municípios sem nenhum ativo não são os que cnes.json declara"),
    (lambda r: r["estabelecimentos"].update(ativos=1), "a soma dos municípios não é o total"),
    (lambda r: r["estabelecimentos"]["brasil"].update(caps=9), "a soma dos municípios não é o total"),
    (lambda r: r.pop("arquivos"), "arquivos não são os dois do catálogo"),
    (lambda r: r["arquivos"].update({"../fora.parquet": {}}), "arquivos não são os dois do catálogo"),
    (lambda r: r["arquivos"]["leitos.parquet"].pop("bytes"), "metadados inválidos para leitos.parquet"),
    (lambda r: r["arquivos"]["leitos.parquet"].update(bytes=1), "bytes, mas cnes.json declara 1"),
    (lambda r: r["arquivos"]["leitos.parquet"].update(sha256="0" * 64), "SHA-256 de leitos.parquet não confere"),
    (lambda r: r["arquivos"]["leitos.parquet"].update(linhas=1), "leitos.parquet: tem .* linhas, e cnes.json declara 1"),
])
def test_resumo_que_nao_confere_para(tmp_path, mudar, mensagem):
    with pytest.raises(site_cnes.ErroCnes, match=mensagem):
        site_cnes.carregar(cnes_sintetico(tmp_path / "cnes", mudar=mudar))


def trocar(arquivo, coluna, funcao, tipo=None):
    """Refaz uma coluna de um dos Parquets: funcao(linha) dá o valor novo."""
    def mexer(tabelas):
        t = tabelas[arquivo]
        i = t.schema.names.index(coluna)
        tabelas[arquivo] = t.set_column(i, coluna, pa.array([funcao(l) for l in t.to_pylist()], tipo or t.schema.field(coluna).type))
    return mexer


def em_santos(coluna, valor):
    """A célula de Santos em novembro de 2026, ou no cadastro, com outro valor."""
    return lambda l: valor if l["codigo"] == SANTOS and l.get("competencia", 202611) == 202611 else l[coluna]


LEITOS, CADASTRO = "leitos.parquet", "estabelecimentos.parquet"


@pytest.mark.parametrize("mexer, mensagem", [
    (trocar(LEITOS, "leitos_sus", em_santos("leitos_sus", -1)), "leitos_sus com número negativo"),
    (trocar(CADASTRO, "caps", em_santos("caps", -1)), "caps com número negativo"),
    (trocar(LEITOS, "leitos_sus", em_santos("leitos_sus", 131)), "leitos_sus maior que leitos_existentes"),
    (trocar(LEITOS, "leitos_uti", em_santos("leitos_uti", 131)), "leitos_uti maior que leitos_existentes"),
    (trocar(LEITOS, "leitos_uti_sus", em_santos("leitos_uti_sus", 13)), "leitos_uti_sus maior que leitos_uti"),
    (trocar(LEITOS, "leitos_sus", em_santos("leitos_sus", 4)), "leitos_uti_sus maior que leitos_sus"),
    (trocar(CADASTRO, "caps", em_santos("caps", 9)), "caps maior que estabelecimentos"),
    (trocar(CADASTRO, "caps", em_santos("caps", 5)), f"os grupos somam mais que o total \\({SANTOS}\\)"),
    (trocar(LEITOS, "unidades_com_leito", em_santos("unidades_com_leito", 0)), f"unidade sem leito, ou leito sem unidade \\({SANTOS} em 202611\\)"),
    (trocar(LEITOS, "unidades_com_leito", em_santos("unidades_com_leito", 131)), f"mais unidades que leitos \({SANTOS} em 202611\)"),
    (trocar(LEITOS, "leitos_sus", em_santos("leitos_sus", 79)), "a soma dos municípios em 202611 não é o total"),
    (trocar(LEITOS, "leitos_sus", em_santos("leitos_sus", None)), "leitos_sus com valor vazio"),
    (trocar(LEITOS, "leitos_sus", lambda l: l["leitos_sus"], pa.float64()), "a coluna leitos_sus precisa ser inteira"),
    (trocar(LEITOS, "codigo", lambda l: int(l["codigo"]), pa.int64()), "a coluna codigo precisa ser texto"),
    (trocar(CADASTRO, "codigo", lambda l: l["codigo"][:6]), "código de município inválido"),
    (trocar(LEITOS, "competencia", lambda l: 202512), "linha repetida"),
    (trocar(LEITOS, "competencia", lambda l: 202610 if l["competencia"] == 202611 else 202512), r"competência que cnes.json não declara \(202610\)"),
    (trocar(CADASTRO, "codigo", lambda l: "3548501" if l["codigo"] == SANTOS else l["codigo"]), "os municípios não são os mesmos do arquivo de leitos"),
    (lambda t: t.update({LEITOS: t[LEITOS].slice(0, len(MUNICIPIOS) + 5)}), "municípios sem alguma das competências"),
    (lambda t: t.update({LEITOS: t[LEITOS].drop_columns(["leitos_uti"])}), "colunas .*, esperadas"),
    (lambda t: t.update({CADASTRO: t[CADASTRO].select(["estabelecimentos", "codigo", *t[CADASTRO].column_names[2:]])}), "colunas .*, esperadas"),
])
def test_parquet_que_nao_confere_para(tmp_path, mexer, mensagem):
    with pytest.raises(site_cnes.ErroCnes, match=mensagem):
        site_cnes.carregar(cnes_sintetico(tmp_path / "cnes", mexer=mexer))


@pytest.mark.parametrize("estragar, mensagem", [
    (lambda p: (p / "cnes.json").unlink(), "falta cnes.json; rode antes `python -m pipeline.cnes coletar`"),
    (lambda p: (p / "cnes.json").write_text("{", encoding="utf-8"), "JSON inválido"),
    (lambda p: (p / "cnes.json").write_bytes(b"\xff\xfe"), "JSON inválido"),
    (lambda p: (p / "cnes.json").write_text("[]", encoding="utf-8"), "estrutura inválida"),
    (lambda p: (p / LEITOS).unlink(), "falta o arquivo declarado leitos.parquet"),
    (lambda p: (p / LEITOS).write_bytes((p / LEITOS).read_bytes() + b"x"), "bytes, mas cnes.json declara"),
    (lambda p: (p / LEITOS).write_bytes((p / LEITOS).read_bytes()[:-1] + b"x"), "SHA-256 de leitos.parquet não confere"),
    (lambda p: (p / "outro.parquet").write_bytes(b"x"), "arquivos fora de cnes.json: outro.parquet"),
])
def test_pasta_incompleta_adulterada_ou_com_sobra_para_antes_de_mexer_na_saida(tmp_path, estragar, mensagem):
    pasta, saida = cnes_sintetico(tmp_path / "cnes"), tmp_path / "site"
    estragar(pasta)
    saida.mkdir()
    (saida / "index.html").write_text("site anterior", encoding="utf-8")
    with pytest.raises(site_cnes.ErroCnes, match=mensagem):
        site.construir(coleta(), catalogo.carregar(), saida, cnes_local=pasta)
    assert [p.name for p in saida.iterdir()] == ["index.html"]


def test_parquet_ilegivel_com_o_sha_certo_para(tmp_path):
    pasta = cnes_sintetico(tmp_path / "cnes", mudar=lambda r: r["arquivos"][LEITOS].update(bytes=13, sha256=hashlib.sha256(b"nao e parquet").hexdigest()))
    (pasta / LEITOS).write_bytes(b"nao e parquet")
    with pytest.raises(site_cnes.ErroCnes, match="não foi possível ler"):
        site_cnes.carregar(pasta)


def test_competencia_seguinte_aparece_com_o_proprio_mes(tmp_path):
    """Em janeiro, a última do ano aberto passa a ser dezembro: a página troca o mês sem mudar o catálogo."""
    leitos = leitos_da_origem()
    leitos[2026] += [l | {"COMP": "202612"} for l in leitos[2026] if l["COMP"] == "202611"]
    cnes.coletar(MUNICIPIOS, tmp_path / "cnes", regras=regras(), pedir=Origem(leitos, cadastro_da_origem()), agora=AGORA)
    dados = site_cnes.carregar(tmp_path / "cnes")
    assert dados.competencias == [202512, 202612] and linhas(secao(SANTOS, dados))[0] == ["Quantidade", "dezembro de 2025", "dezembro de 2026"]


# --- Build ----------------------------------------------------------------------------------------------------


def test_linha_de_comando_reprodutivel_e_sem_mudar_o_sitemap(tmp_path, pasta):
    origem = tmp_path / "coleta"
    origem.mkdir()
    (origem / "ibge.json").write_text(json.dumps(coleta(), ensure_ascii=False), encoding="utf-8")
    construir = lambda nome, *mais: cli.main(["construir", "--coleta", str(origem), "--saida", str(tmp_path / nome), *mais])
    assert construir("sem") == construir("a", "--cnes-local", str(pasta)) == construir("b", "--cnes-local", str(pasta)) == 0
    sem, a, b = (arquivos(tmp_path / n) for n in ("sem", "a", "b"))
    assert a == b and a["sitemap.xml"] == sem["sitemap.xml"] and a.keys() == sem.keys()
    assert "Leitos em dezembro de 2025".encode() in a[f"municipio/{SANTOS}/index.html"]


def test_as_quatro_bases_locais_na_mesma_pagina_na_ordem_e_dentro_do_limite(tmp_path, pasta):
    edu = educacao_sintetica(tmp_path / "edu", anos=tuple(range(2019, 2026)))
    versao = site.construir(coleta(), catalogo.carregar(), tmp_path / "site", cnes_local=pasta, educacao_local=edu, pib_local=pib_sintetico(tmp_path / "pib"),
                            agropecuaria_local=agro_sintetica(tmp_path / "agro"))
    assert {versao[b] for b in ("cnes", "educacao", "pib", "agropecuaria")} == {"build local, fora do catálogo publicado"}
    assert versao["tamanho"]["maior_pagina_bytes"] < 70_000
    html = ler(tmp_path / "site", f"municipio/{SANTOS}/index.html")
    Pagina(html)
    ordem = [html.index(t) for t in ('<h2 id="cnes">', '<h2 id="educacao">', '<h2 id="pib">', '<h2 id="agropecuaria">', '<details class="fonte">', 'id="f-cnes"', 'id="f-ideb"',
                                     'id="f-pib"', 'id="f-agropecuaria"', 'id="f-municipio"')]
    assert ordem == sorted(ordem)


def test_a_secao_e_o_bloco_de_fonte_sao_pequenos_no_pior_caso(dados):
    grande = copy.deepcopy(dados)
    for do_mes in grande.leitos[SANTOS].values():
        do_mes |= dict.fromkeys(do_mes, 2**31 - 1)
    grande.estabelecimentos[SANTOS] |= dict.fromkeys(grande.estabelecimentos[SANTOS], 2**31 - 1)
    assert len(secao(SANTOS, grande, "N" * 60).encode()) < 3_000 and len(site_cnes.fonte(grande).encode()) < 6_000


def test_pagina_acima_do_limite_para_o_build(tmp_path, pasta):
    cat = copy.deepcopy(catalogo.carregar())
    montar = lambda nome, **opcoes: site.construir(coleta(), cat, tmp_path / nome, **opcoes)["tamanho"]["maior_pagina_bytes"]
    cat["limites"]["pagina_html_kb"] = montar("sem") / 1000
    montar("sem-de-novo")                                  # no limite exato, passa
    with pytest.raises(site.ErroDeLimite, match=f"municipio/{SANTOS}/index.html"):
        montar("com", cnes_local=pasta)
