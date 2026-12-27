"""Página do município com as eleições, no build local (--tse-local), sobre Parquets sintéticos.

Os arquivos saem de tse.coletar(), com a origem falsa de test_tse.py e um país de nove municípios: o formato é o da coleta, e não uma
cópia feita aqui. As regras são as do catálogo, com as exceções e os totais oficiais desse país. Sem rede e sem requirements-sih.txt.
"""
import copy
import json
import re
from pathlib import Path
from unittest import mock

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import test_tse as origem_falsa
import yaml
from test_site import coleta
from test_site_agropecuaria import agro_sintetica
from test_site_cnes import cnes_sintetico
from test_site_educacao import educacao_sintetica
from test_site_pib import Pagina, pib_sintetico
from test_site_sim_sinasc import sim_sinasc_sintetico
from test_tse import BOA_SAUDE, CODIGO_TSE, DF, MUNICIPIOS, NORONHA, NOVO, REGRAS, RIO_BRANCO, SP, Fonte

from pipeline import __main__ as cli
from pipeline import catalogo, rede, site, site_tse, tse

RAIZ = Path(__file__).resolve().parent.parent
SANTOS, HERVAL = "3548500", "4206504"
NOMES = {SANTOS: "Santos", HERVAL: "Herval d'Oeste & <Teste>", NOVO: "Boa Esperança do Norte"}
OS_CINCO = ["partidos_2022.parquet", "partidos_2024.parquet", "partidos_2026.parquet", "tse.json", "votacao.parquet"]
PARTIDOS_EM_SANTOS = [(13, "PT", 30), (22, "PL", 25), (55, "PSD", 10), (70, "AVANTE", 8), (14, "MISSÃO", 5), (30, "NOVO", 3), (45, "PSDB", 2), (16, "PSTU", 0)]


def _do_municipio(linhas, codigo, cargo, turno=1):
    return [l for l in linhas if (l["CD_MUNICIPIO"], l["CD_CARGO"], l["NR_TURNO"]) == (CODIGO_TSE[codigo], REGRAS["cargos"][cargo]["codigo"], turno)]


def casos(ano, detalhe, partidos):
    """Um número de aptos para cada linha, e um município para cada caso que a página trata."""
    for i, l in enumerate(detalhe):
        l["QT_APTOS"] += 1000 * (ano - 2021) + i
        l["QT_ABSTENCOES"] += 1000 * (ano - 2021) + i
    if ano == 2026:
        velhas = _do_municipio(partidos, SANTOS, "presidente")
        partidos[:] = [l for l in partidos if l not in velhas] + [velhas[0] | {"NR_PARTIDO": n, "SG_PARTIDO": s, "QT_VOTOS_NOMINAIS_VALIDOS": v} for n, s, v in PARTIDOS_EM_SANTOS]
    if ano == 2024:
        # O buraco da origem: o voto por partido sem os nominais.
        for l in _do_municipio(partidos, HERVAL, "prefeito") + _do_municipio(partidos, HERVAL, "vereador"):
            l["QT_VOTOS_NOMINAIS_VALIDOS"] = 0
        # Candidatura única anulada: nenhum voto é válido, e o do partido vem com zero.
        for l in _do_municipio(detalhe, BOA_SAUDE, "prefeito"):
            l.update(QT_TOTAL_VOTOS_ANULADOS=l["QT_TOTAL_VOTOS_ANULADOS"] + l["QT_TOTAL_VOTOS_VALIDOS"], QT_TOTAL_VOTOS_VALIDOS=0, QT_VOTOS_NOMINAIS_VALIDOS=0)
        for l in _do_municipio(partidos, BOA_SAUDE, "prefeito"):
            l["QT_VOTOS_NOMINAIS_VALIDOS"] = 0
        # Eleição refeita.
        for linhas in (detalhe, partidos):
            linhas.append(_do_municipio(linhas, RIO_BRANCO, "prefeito")[0] | {"CD_TIPO_ELEICAO": 1, "CD_ELEICAO": "6042", "DT_ELEICAO": "06/04/2025"})


def tse_sintetico(raiz, mudar=lambda resumo: None, mexer=lambda tabelas: None, ligado=False):
    """A saída de `python -m pipeline.tse coletar` em `raiz`/tse, e em `raiz`/tse.yaml o catálogo dela. `mexer` troca as tabelas, com o SHA-256
    refeito, e `mudar`, o resumo no fim."""
    pasta, detalhes = Path(raiz) / "tse", {}

    def guardar(ano, detalhe, partidos):
        casos(ano, detalhe, partidos)
        detalhes[ano] = detalhe
    with mock.patch.dict(MUNICIPIOS, {SANTOS: ("SP", "Santos"), HERVAL: ("SC", NOMES[HERVAL])}), mock.patch.dict(CODIGO_TSE, {SANTOS: "70997", HERVAL: "81418"}):
        fonte = Fonte(mexer=guardar)
        regras = origem_falsa.pequenas(detalhes)
        tse.coletar(dict(MUNICIPIOS), pasta, regras, fonte)
    regras["publicacao"]["site"] = ligado
    (Path(raiz) / "tse.yaml").write_text(yaml.safe_dump(regras, allow_unicode=True, sort_keys=False), encoding="utf-8")
    resumo = json.loads((pasta / "tse.json").read_text(encoding="utf-8"))
    tabelas = {n: pq.read_table(pasta / n) for n in resumo["arquivos"]}
    originais = dict(tabelas)
    mexer(tabelas)
    for nome, tabela in tabelas.items():
        if tabela is not originais[nome]:
            pq.write_table(tabela, pasta / nome, compression="NONE")
            bruto = (pasta / nome).read_bytes()
            resumo["arquivos"][nome] = {"linhas": tabela.num_rows, "bytes": len(bruto), "sha256": rede.sha256(bruto)}
    mudar(resumo)
    (pasta / "tse.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1), encoding="utf-8")
    return pasta


@pytest.fixture(scope="module")
def pasta(tmp_path_factory):
    return tse_sintetico(tmp_path_factory.mktemp("tse"))


@pytest.fixture(autouse=True)
def catalogo_pequeno(pasta, monkeypatch):
    """O catálogo do país de nove municípios. E fora do CI, onde a opção local para."""
    monkeypatch.setattr(tse, "CATALOGO", pasta.parent / "tse.yaml")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)


@pytest.fixture
def dados(pasta):
    return site_tse.carregar(pasta)


def arquivos(raiz):
    return {p.relative_to(raiz).as_posix(): p.read_bytes() for p in Path(raiz).rglob("*") if p.is_file()}


def montar(destino, **opcoes):
    site.construir(coleta(), catalogo.carregar(), destino, **opcoes)
    return arquivos(destino)


def secao(dados, codigo, nome=None):
    html = site_tse.secao({"codigo": codigo, "nome": nome or NOMES.get(codigo) or MUNICIPIOS[codigo][1]}, dados)
    Pagina(html)
    return html


def tabelas(html):
    """{título da tabela: linhas}. O título é o do <h3> ou o do <summary> acima dela."""
    return {t: Pagina(corpo).linhas for t, corpo in re.findall(r"<(?:h3|summary)>([^<]*)</(?:h3|summary)>\s*(<table.*?</table>)", html.replace('<div class="rolagem">', ""), re.S)}


def grupos(linhas):
    """{título do grupo: linhas} das tabelas recolhidas."""
    saida = {}
    for l in linhas[1:]:
        if len(l) == 1 and l[0] != "Nenhum voto válido":
            atual = saida[l[0]] = []
        else:
            atual.append(l)
    return saida


def notas(html):
    return re.findall(r'<p class="nota">(.*?)</p>', html)


PRESIDENTE, PREFEITO, TODOS, PARTIDOS = "Presidente, eleições gerais de 2026", "Prefeito, eleições municipais de 2024", "Todos os cargos e turnos, 2022, 2024 e 2026", "Partidos mais votados"


# --- Isolamento -----------------------------------------------------------------------------------------------


def test_a_opcao_so_acrescenta_dois_blocos_as_paginas_de_municipio(tmp_path, pasta, dados):
    sem, com = montar(tmp_path / "sem"), montar(tmp_path / "com", tse_local=pasta)
    paginas = {f"municipio/{c}/index.html": c for c in NOMES}
    assert sem.keys() == com.keys()                        # os Parquets não vão para o site, e o sitemap não muda
    assert {n for n in sem if sem[n] != com[n]} == {"versao.json", *paginas}
    assert not any("Eleições" in sem[p].decode("utf-8") or "TSE" in sem[p].decode("utf-8") for p in paginas)
    for pagina, codigo in paginas.items():
        html = com[pagina].decode("utf-8")
        Pagina(html)
        for trecho in map(site.sem_fechos, ("\n" + secao(dados, codigo), "\n" + site_tse.fonte(dados))):
            assert html.count(trecho) == 1
            html = html.replace(trecho, "")
        # Tirando os dois, sobra a página de sempre, byte a byte.
        assert html.encode("utf-8") == sem[pagina]
    versao = json.loads(com["versao.json"])
    assert versao.pop("tse") == "build local, fora do catálogo publicado" and versao == json.loads(sem["versao.json"])


@pytest.mark.parametrize("variavel", ["GITHUB_ACTIONS", "CI"])
def test_opcao_local_para_no_ci_sem_criar_saida(tmp_path, monkeypatch, variavel, pasta):
    antes = (RAIZ / "catalogo" / "tse.yaml").read_bytes()
    monkeypatch.setenv(variavel, "true")
    with pytest.raises(site.ErroBuildLocal, match="--tse-local é só para build local: no CI, as eleições seguem publicacao.site de catalogo/tse.yaml"):
        site.construir(coleta(), catalogo.carregar(), tmp_path / "site", tse_local=pasta)
    assert not (tmp_path / "site").exists() and (RAIZ / "catalogo" / "tse.yaml").read_bytes() == antes


def test_nenhum_workflow_usa_a_opcao_local(capsys):
    for workflow in (RAIZ / ".github" / "workflows").glob("*.yml"):
        assert "--tse-local" not in workflow.read_text(encoding="utf-8"), workflow.name
    with pytest.raises(SystemExit):
        cli.main(["construir", "--help"])
    assert set(re.findall(r"--tse[a-z-]*", capsys.readouterr().out)) == {"--tse", "--tse-local"}


# --- A seção --------------------------------------------------------------------------------------------------


def test_municipio_com_dois_turnos_tem_uma_coluna_para_cada_um(dados):
    html = secao(dados, SP)
    achadas = tabelas(html)
    assert list(achadas) == [PRESIDENTE, PREFEITO, TODOS, PARTIDOS]
    for titulo, ano, cargo, datas in ((PRESIDENTE, 2026, "presidente", ("04/10/2026", "25/10/2026")), (PREFEITO, 2024, "prefeito", ("06/10/2024", "27/10/2024"))):
        cabecalho, *linhas = achadas[titulo]
        assert cabecalho == ["Quantidade", f"1º turno, {datas[0]}", f"2º turno, {datas[1]}"]
        um, dois = (dados.votacao[SP][ano, t, cargo] for t in (1, 2))
        assert um["aptos"] != dois["aptos"]
        assert dict((r, (a, b)) for r, a, b in linhas)["Eleitores aptos"] == (site_tse.numero(um["aptos"]), site_tse.numero(dois["aptos"]))
        assert [l[0] for l in linhas] == ["Eleitores aptos", "Comparecimento", "Abstenções", "Votos válidos", "Votos brancos", "Votos nulos", "Votos anulados", "Anulados sub judice",
                                          "Apurados em separado", "Aptos de seções não instaladas"]
    assert "Não houve segundo turno" not in html and notas(html) == []


def test_municipio_so_com_primeiro_turno_diz_que_nao_houve_o_segundo(dados):
    html = secao(dados, SANTOS)
    assert tabelas(html)[PREFEITO][0] == ["Quantidade", "1º turno, 06/10/2024"] and html.count("<p>Não houve segundo turno para prefeito.</p>") == 1
    assert [g[0] for g in grupos(tabelas(html)[TODOS])["Eleições municipais de 2024"]] == ["Prefeito, 1º turno", "Vereador"]


def test_nenhum_numero_da_pagina_junta_turnos_cargos_ou_municipios(dados):
    """Os aptos de cada linha são diferentes: toda célula precisa ser a da própria linha do Parquet."""
    for codigo, dele in dados.votacao.items():
        medidas = site_tse._medidas(list(dele.values()))
        achados = grupos(tabelas(secao(dados, codigo))[next(t for t in tabelas(secao(dados, codigo)) if t.startswith("Todos"))])
        esperados = {}
        for ano in sorted({a for a, _, _ in dele}, reverse=True):
            dois = {"presidente", "governador", "prefeito"}
            esperados[REGRAS["eleicoes"][ano]["rotulo"]] = [
                [REGRAS["cargos"][c]["rotulo"] + (f", {t}º turno" if c in dois else ""), *(site_tse.numero(dele[ano, t, c][m]) for m in medidas)]
                for t in (1, 2) for c in REGRAS["cargos"] if (ano, t, c) in dele]
        assert achados == esperados, codigo
    assert "não se somam" in secao(dados, SANTOS)


@pytest.mark.parametrize("codigo, motivo", [(DF, "O Distrito Federal não tem prefeito nem vereador."),
                                            (NORONHA, "Fernando de Noronha é distrito estadual de Pernambuco, sem prefeito nem vereador.")])
def test_quem_nao_tem_eleicao_municipal_tem_o_motivo_no_lugar_da_tabela(dados, codigo, motivo):
    html = secao(dados, codigo)
    assert notas(html) == [f"Não houve votação para prefeito aqui em 2024. {motivo}"]
    achadas = tabelas(html)
    assert list(achadas) == [PRESIDENTE, "Todos os cargos e turnos, 2022 e 2026", PARTIDOS] and "Não houve segundo turno" not in html
    assert list(grupos(achadas[PARTIDOS])) == ["Presidente, 1º turno de 2026", "Presidente, 2º turno de 2026", "Deputado federal, 2026"]
    cargos = {l[0] for linhas in grupos(achadas["Todos os cargos e turnos, 2022 e 2026"]).values() for l in linhas}
    assert ("Deputado distrital" in cargos, "Deputado estadual" in cargos) == (codigo == DF, codigo != DF)


def test_municipio_novo_nao_tem_2022_e_a_pagina_diz_por_que(dados):
    html = secao(dados, NOVO)
    assert notas(html) == ["Sem votação em 2022. " + REGRAS["eleicoes"][2022]["sem_eleicao"][NOVO]]
    assert list(tabelas(html)) == [PRESIDENTE, PREFEITO, "Todos os cargos e turnos, 2024 e 2026", PARTIDOS]


def test_voto_por_partido_incompleto_vira_aviso_e_nenhuma_tabela(dados):
    html = secao(dados, HERVAL)
    (aviso,) = notas(html)
    assert aviso.startswith("Voto por partido incompleto: no arquivo do TSE faltam votos de Herval d&#x27;Oeste &amp; &lt;Teste&gt; para prefeito e vereador em 2024")
    assert "Os votos válidos vêm de outro arquivo e estão inteiros." in aviso
    # Os outros cargos continuam, e o total de votos válidos também.
    assert list(grupos(tabelas(html)[PARTIDOS])) == ["Presidente, 1º turno de 2026", "Presidente, 2º turno de 2026", "Deputado federal, 2026"]
    assert ["Votos válidos", "83"] in tabelas(html)[PREFEITO]
    assert not [c for c in dados.votacao if c != HERVAL and "incompleto" in secao(dados, c)]


def test_so_os_cinco_mais_votados_e_os_outros_numa_linha(dados):
    votados = grupos(tabelas(secao(dados, SANTOS))[PARTIDOS])
    assert list(votados) == ["Presidente, 1º turno de 2026", "Presidente, 2º turno de 2026", "Deputado federal, 2026", "Prefeito, 1º turno de 2024", "Vereador, 2024"]
    # O PSTU, com zero, não entra nem na conta dos outros.
    assert votados["Presidente, 1º turno de 2026"] == [["PT", "30"], ["PL", "25"], ["PSD", "10"], ["AVANTE", "8"], ["MISSÃO", "5"], ["Outros 2 partidos", "5"]]
    # Nominais e legenda juntos, que são os votos válidos do partido.
    assert votados["Vereador, 2024"] == [["PL", "48"], ["PT", "35"]]
    um_a_mais = [("A", 9), ("B", 8), ("C", 7), ("D", 6), ("E", 5), ("F", 4)]
    html = site_tse._mais_votados({(2026, 1, "presidente"): um_a_mais}, dados.regras)
    assert Pagina(html).linhas[-1] == ["Outro partido", "4"]


def test_votacao_toda_anulada(dados):
    achadas = tabelas(secao(dados, BOA_SAUDE))
    assert ["Votos válidos", "0"] in achadas[PREFEITO] and ["Votos anulados", "86"] in achadas[PREFEITO]
    assert grupos(achadas[PARTIDOS])["Prefeito, 1º turno de 2024"] == [["Nenhum voto válido"]]


def test_votacao_toda_anulada_sem_linha_nenhuma_por_partido_mostra_o_mesmo(tmp_path, dados):
    """A coleta aceita os dois formatos: partido com zero, ou partido que nem vem. O cargo não some da página em nenhum deles."""
    sem_linhas = linhas_de("partidos_2024.parquet", lambda ls: [l for l in ls if not (l["codigo"] == BOA_SAUDE and l["cargo"] == "prefeito")])
    outros = site_tse.carregar(tse_sintetico(tmp_path, mexer=sem_linhas))
    assert (2024, 1, "prefeito") not in outros.incompletos.get(BOA_SAUDE, []) and secao(outros, BOA_SAUDE) == secao(dados, BOA_SAUDE)


def test_eleicao_refeita_e_avisada_ao_lado_da_original(dados):
    assert notas(secao(dados, RIO_BRANCO)) == ["A eleição para prefeito de 2024 foi refeita em 06/04/2025. Os números daqui são os da original."]


def test_eleicao_refeita_de_cargo_que_o_catalogo_nao_tem_nao_para_o_build(tmp_path):
    outro = tse_sintetico(tmp_path, lambda r: r["anos"]["2024"]["suplementares_fora_das_tabelas"][0].update(cargo="99"))
    assert notas(secao(site_tse.carregar(outro), RIO_BRANCO)) == []


def test_senador_com_dois_votos_por_eleitor_so_em_2026(dados):
    html = secao(dados, SANTOS)
    assert html.count("Em 2026, cada eleitor deu dois votos para senador: a soma dos votos é o dobro do comparecimento.") == 1 and "Em 2022, cada" not in html
    linhas, cabecalho = grupos(tabelas(html)[TODOS]), tabelas(html)[TODOS][0]
    for ano, vezes in ((2026, 2), (2022, 1)):
        (senador,) = [dict(zip(cabecalho, l)) for l in linhas[f"Eleições gerais de {ano}"] if l[0] == "Senador"]
        assert sum(int(senador[c]) for c in ("Válidos", "Brancos", "Nulos", "Anulados", "Sub judice", "Em separado")) == vezes * int(senador["Comparecimento"])


def test_medida_rara_so_aparece_onde_houve_alguma(dados):
    limpo = {k: l | dict.fromkeys(site_tse.SE_HOUVER, 0) for k, l in dados.votacao[SANTOS].items()}
    html = secao(copy.replace(dados, votacao=dados.votacao | {SANTOS: limpo}), SANTOS)
    assert tabelas(html)[TODOS][0] == ["Cargo", "Aptos", "Comparecimento", "Abstenções", "Válidos", "Brancos", "Nulos"] and len(tabelas(html)[PRESIDENTE]) == 7
    assert "Votos anulados e sub judice só aparecem onde houve algum" in html
    limpo[2022, 1, "senador"]["votos_anulados"] = 7
    html = secao(copy.replace(dados, votacao=dados.votacao | {SANTOS: limpo}), SANTOS)
    assert tabelas(html)[TODOS][0][-1] == "Anulados" and len(tabelas(html)[PRESIDENTE]) == 7


def test_municipio_que_a_coleta_nao_traz(dados):
    assert notas(secao(dados, "9999999", "Outro")) == ["A coleta do TSE não traz Outro. A ausência não é zero."]


def test_html_sem_script_sem_svg_e_com_o_nome_escapado(dados):
    for codigo in dados.votacao:
        html = secao(dados, codigo)
        assert not re.search(r"<script|<svg|style=|onclick", html) and "<Teste>" not in html
    malicioso = secao(dados, HERVAL, '<img src=x onerror="alert(1)">')
    assert "<img" not in malicioso and "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;" in malicioso
    trocada = copy.replace(dados, partidos={SANTOS: {(2026, 1, "presidente"): [("<b>P&T</b>", 3)]}})
    assert "&lt;b&gt;P&amp;T&lt;/b&gt;" in secao(trocada, SANTOS)


# --- Fonte e método -------------------------------------------------------------------------------------------


def test_fonte_diz_orgao_acesso_datas_licenca_supressao_e_ressalvas(dados):
    html = site_tse.fonte(dados)
    Pagina(html)
    assert '<h3 id="f-tse">Eleições (TSE)</h3>' in html and "Tribunal Superior Eleitoral. Resultados das eleições, por município." in html
    for ano in (2022, 2024, 2026):
        assert f'<a href="https://dadosabertos.tse.jus.br/dataset/resultados-{ano}">{ano}</a>' in html
        for nome in ("detalhe", "partidos"):
            assert f'<a href="{REGRAS["coleta"]["arquivos"][nome]["url"].format(ano=ano)}">' in html
    assert html.count("gerado em 25/12/2026") == 7 and "2026 em 18/12/2026" in html and re.search(r"Arquivos baixados em \d\d/\d\d/\d{4}\.", html)
    licenca = REGRAS["base"]["licenca"]
    assert f'<a href="{licenca["url"]}">Creative Commons Atribuição, sem versão declarada</a> (CC BY)' in html
    assert f"Atribuição: {licenca['atribuicao']}. Alterações: {licenca['alteracoes']}" in html
    assert "<dt>Supressão</dt><dd>Não se aplica. São totais oficiais de apuração" in html
    ressalvas = re.findall(r"<li>(.*?)</li>", html[html.index("<dt>Ressalvas"):])
    assert len(ressalvas) == len(REGRAS["ressalvas"]) and not re.search("partidos_completos|tse.json|fora da tabela", " ".join(ressalvas))
    # Toda frase trocada ainda está no catálogo: se ele mudar, a troca não some em silêncio.
    assert all(sum(frase in r for r in REGRAS["ressalvas"]) == 1 for frase in site_tse.NA_PAGINA)


def test_data_da_coleta_em_brasilia(dados):
    assert "Arquivos baixados em 26/12/2026." in site_tse.fonte(copy.replace(dados, coletado_em="2026-12-27T02:00:00Z"))


def test_textos_do_catalogo_sao_escapados(dados):
    regras = copy.deepcopy(dados.regras)
    regras["ressalvas"][0], regras["base"]["licenca"]["alteracoes"] = "a < b & c", "<i>x</i>"
    html = site_tse.fonte(copy.replace(dados, regras=regras))
    assert "<li>a &lt; b &amp; c</li>" in html and "&lt;i&gt;x&lt;/i&gt;" in html


# --- Leitura --------------------------------------------------------------------------------------------------


def em(caminho, valor):
    def mudar(resumo):
        *meio, ultimo = caminho.split("/")
        for c in meio:
            resumo = resumo[c]
        resumo[ultimo] = valor
    return mudar


@pytest.mark.parametrize("mudar, mensagem", [
    (em("base/orgao", "Outro"), "base diverge"), (em("ressalvas", []), "ressalvas diverge"), (em("supressao/motivo", "x"), "supressao diverge"),
    (em("cargos/prefeito", "Alcaide"), "cargos diverge"), (em("medidas/aptos", "X"), "medidas diverge"), (lambda r: r.pop("medidas"), "falta medidas"),
    (em("coletado_em", "ontem"), "sem a data da coleta"), (em("correspondencia/nomes_diferentes", {}), "correspondencia diverge"),
    (em("correspondencia/municipios", 10), "9 municípios, e tse.json declara 10"),
    (em("correspondencia/fonte/url", "https://exemplo.org"), "o endereço diverge"),
    (lambda r: r["anos"].pop("2022"), "as eleições não são as de"), (em("anos/2024/sem_eleicao", {}), "rotulo ou sem_eleicao diverge"),
    (em("anos/2026/ultima_totalizacao", None), "última totalização"), (em("anos/2026/fontes/detalhe/last_modified", "ontem"), "data de modificação"),
    (em("anos/2026/fontes/detalhe/gerado_em", "2026-12-25"), "data de modificação ou a de geração"), (em("anos/2026/fontes/partidos/sha256", "x"), "sem bytes ou SHA-256"),
    (em("anos/2026/turnos/2/data", "26/10/2026"), "data ou cargos divergem"), (lambda r: r["anos"]["2024"]["turnos"].pop("2"), "turnos divergem"),
    (em("anos/2026/turnos/1/cargos/senador/nos_municipios/aptos", 1), r"a soma dos municípios não é o total do país .*senador, turno 1 de 2026"),
    (em("anos/2026/turnos/1/cargos/senador/municipios", 1), "número de municípios diferente"),
    (em("anos/2024/partidos_incompletos", []), "os municípios sem o voto por partido não são os que"),
    (em("anos/2024/partidos/13", "OUTRO"), "partido ou sigla que tse.json não traz"),
    (lambda r: r["anos"]["2024"]["suplementares_fora_das_tabelas"][0].update(cargo=None), "suplementares sem data, cargo"),
    (lambda r: r["arquivos"].pop("votacao.parquet"), "arquivos não são"), (lambda r: r["arquivos"].update({"candidatos.parquet": {}}), "arquivos não são"),
    (em("arquivos/votacao.parquet/sha256", "0" * 64), "SHA-256 de votacao.parquet não confere"), (em("arquivos/votacao.parquet/bytes", 1), "bytes, mas tse.json declara 1"),
    (em("arquivos/votacao.parquet/linhas", 1), "linhas, e tse.json declara 1"),
])
def test_resumo_que_nao_confere_para(tmp_path, mudar, mensagem):
    with pytest.raises(site_tse.ErroTse, match=mensagem):
        site_tse.carregar(tse_sintetico(tmp_path, mudar))


def linhas_de(nome, mudar):
    """`mexer` que troca as linhas de um Parquet, com o esquema de sempre."""
    def mexer(tabelas):
        linhas = tabelas[nome].to_pylist()
        tabelas[nome] = pa.Table.from_pylist(mudar(linhas) or linhas, schema=tabelas[nome].schema)
    return mexer


def uma(mudancas, **filtro):
    def mudar(linhas):
        next(l for l in linhas if all(l[c] == v for c, v in filtro.items())).update(mudancas)
    return mudar


def outra_coluna(tabelas):
    tabelas["partidos_2026.parquet"] = tabelas["partidos_2026.parquet"].append_column("candidato", pa.array(["FULANO"] * tabelas["partidos_2026.parquet"].num_rows))


def outro_tipo(tabelas):
    t = tabelas["votacao.parquet"]
    tabelas["votacao.parquet"] = t.set_column(t.schema.get_field_index("aptos"), "aptos", t["aptos"].cast(pa.float64()))


NOVA, P26, P24 = "votacao.parquet", "partidos_2026.parquet", "partidos_2024.parquet"
PREFEITO_DE_SANTOS = {"codigo": SANTOS, "ano": 2024, "cargo": "prefeito"}


@pytest.mark.parametrize("mexer, mensagem", [
    (outra_coluna, "colunas .*candidato"), (outro_tipo, r"tipo trocado em \['aptos'\]"),
    (linhas_de(NOVA, lambda ls: ls + [ls[0]]), "linha repetida"), (linhas_de(P26, lambda ls: ls + [ls[0]]), "linha repetida"),
    (linhas_de(NOVA, uma({"codigo": "354850"}, codigo=SANTOS)), r"código de município inválido \(\['354850'\]\)"),
    (linhas_de(P26, uma({"codigo": "99"}, codigo=SANTOS)), "código de município inválido"),
    (linhas_de(NOVA, uma({"aptos": None}, codigo=SANTOS)), "aptos com valor vazio"), (linhas_de(NOVA, uma({"votos_nulos": -1}, codigo=SANTOS)), "votos_nulos com número negativo"),
    (linhas_de(NOVA, uma({"aptos": 1}, **PREFEITO_DE_SANTOS)), "os aptos não fecham"), (linhas_de(NOVA, uma({"votos_brancos": 9}, **PREFEITO_DE_SANTOS)), "os votos não fecham"),
    (linhas_de(NOVA, uma({"votos_legenda": 9}, **PREFEITO_DE_SANTOS)), "os votos válidos não fecham"),
    (linhas_de(NOVA, uma({"votos_por_eleitor": 1}, codigo=SANTOS, ano=2026, cargo="senador")), "votos por eleitor diferente"),
    (linhas_de(NOVA, uma({"cargo": "rei"}, **PREFEITO_DE_SANTOS)), "que catalogo/tse.yaml não traz"),
    # Cobertura: um município a menos num cargo, e um a mais onde não há eleição.
    (linhas_de(NOVA, lambda ls: [l for l in ls if not (l["codigo"] == SANTOS and l["cargo"] == "vereador")]), "vereador, turno 1: município sem linha"),
    (linhas_de(NOVA, lambda ls: ls + [next(l for l in ls if l["codigo"] == SANTOS and l["cargo"] == "prefeito") | {"codigo": DF}]), "onde o catálogo diz que não houve votação"),
    (linhas_de(NOVA, uma({"partidos_completos": False}, **PREFEITO_DE_SANTOS)), "os municípios sem o voto por partido não são os que"),
    (linhas_de(P24, uma({"votos_nominais": 1}, **PREFEITO_DE_SANTOS)), "votos por partido que não somam os válidos"),
    (linhas_de(P24, lambda ls: ls + [ls[0] | {"codigo": HERVAL, "cargo": "prefeito"}]), "votos por partido onde o arquivo do TSE está incompleto"),
    (linhas_de(P24, lambda ls: ls + [ls[0] | {"codigo": DF, "cargo": "prefeito"}]), "partido onde não houve votação"),
    (linhas_de(P24, uma({"ano": 2022}, codigo=SANTOS)), "linha de ano diferente de 2024"), (linhas_de(P24, uma({"sigla": "XX"}, codigo=SANTOS)), "partido ou sigla"),
])
def test_parquet_que_nao_confere_para(tmp_path, mexer, mensagem):
    with pytest.raises(site_tse.ErroTse, match=mensagem):
        site_tse.carregar(tse_sintetico(tmp_path, mexer=mexer))


@pytest.mark.parametrize("estragar, mensagem", [
    (lambda p: (p / "tse.json").unlink(), "falta tse.json"), (lambda p: (p / "tse.json").write_text("{", encoding="utf-8"), "JSON inválido"),
    (lambda p: (p / "tse.json").write_text("[]", encoding="utf-8"), "estrutura inválida"), (lambda p: (p / P26).unlink(), f"falta o arquivo declarado {P26}"),
    (lambda p: (p / P26).write_bytes((p / P26).read_bytes()[:-1] + b"x"), f"SHA-256 de {P26} não confere"), (lambda p: (p / "candidatos.parquet").write_bytes(b"x"), "arquivos fora de tse.json"),
])
def test_pasta_incompleta_adulterada_ou_com_sobra_para_antes_de_mexer_na_saida(tmp_path, estragar, mensagem):
    pasta, saida = tse_sintetico(tmp_path), tmp_path / "site"
    estragar(pasta)
    saida.mkdir()
    (saida / "index.html").write_text("site anterior", encoding="utf-8")
    with pytest.raises(site_tse.ErroTse, match=mensagem):
        site.construir(coleta(), catalogo.carregar(), saida, tse_local=pasta)
    assert list(arquivos(saida)) == ["index.html"]


def test_parquet_ilegivel_com_o_sha_certo_para(tmp_path):
    pasta = tse_sintetico(tmp_path, em(f"arquivos/{NOVA}", {"linhas": 1, "bytes": 4, "sha256": rede.sha256(b"PAR1")}))
    (pasta / NOVA).write_bytes(b"PAR1")
    with pytest.raises(site_tse.ErroTse, match="não foi possível ler"):
        site_tse.carregar(pasta)


# --- Linha de comando e tamanho -------------------------------------------------------------------------------


def test_linha_de_comando_reprodutivel(tmp_path, pasta):
    pasta_coleta = tmp_path / "coleta"
    pasta_coleta.mkdir()
    (pasta_coleta / "ibge.json").write_text(json.dumps(coleta()), encoding="utf-8")
    for nome in ("a", "b"):
        assert cli.main(["construir", "--coleta", str(pasta_coleta), "--saida", str(tmp_path / nome), "--tse-local", str(pasta)]) == 0
    assert arquivos(tmp_path / "a") == arquivos(tmp_path / "b") and b'id="f-tse"' in arquivos(tmp_path / "a")[f"municipio/{SANTOS}/index.html"]


def test_as_bases_locais_na_mesma_pagina_na_ordem_e_dentro_do_limite(tmp_path, pasta):
    resultado = site.construir(coleta(), catalogo.carregar(), tmp_path / "s", tse_local=pasta, cnes_local=cnes_sintetico(tmp_path / "cnes"), pib_local=pib_sintetico(tmp_path / "pib"),
                               agropecuaria_local=agro_sintetica(tmp_path / "agro"), educacao_local=educacao_sintetica(tmp_path / "edu", anos=(2024, 2025)),
                               sim_sinasc_local=sim_sinasc_sintetico(tmp_path / "sim"))
    html = (tmp_path / "s" / "municipio" / SANTOS / "index.html").read_text(encoding="utf-8")
    Pagina(html)
    assert re.findall(r'<section class="(?!fonte)(\w+)" aria', html)[-1] == "tse" and re.findall(r'id="f-(\w+)"', html)[-2:] == ["tse", "municipio"]
    assert resultado["tamanho"]["maior_pagina_bytes"] < 100_000


def test_a_secao_e_o_bloco_de_fonte_sao_pequenos_no_pior_caso(dados):
    """Todos os turnos, todas as medidas raras e sete algarismos em tudo, que nenhum município tem: a maior seção de verdade tem 7,8 KB."""
    pior = {k: dict.fromkeys(l, 9_999_999) for k, l in dados.votacao[SP].items()}
    votados = {k: [(f"REPUBLICANOS{i}", 9_999_999) for i in range(30)] for k in dados.partidos[SP]}
    html = secao(copy.replace(dados, votacao={SP: pior}, partidos={SP: votados}), SP, "Vila Bela da Santíssima Trindade")
    assert len(html.encode("utf-8")) < 10_500 and len(site_tse.fonte(dados).encode("utf-8")) < 5_000
