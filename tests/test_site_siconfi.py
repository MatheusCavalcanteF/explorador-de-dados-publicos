"""Página do município com as finanças públicas, no build local (--siconfi-local), e a impressão da página. A publicação (--siconfi) está em
test_siconfi_isolado.py.

Os arquivos saem da própria coleta (pipeline.siconfi), com a API sintética de test_siconfi e números inventados. Sem rede.
"""
import ast
import copy
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from test_siconfi import DEDUCAO, DESPESA, FUNCAO, FUNDEB, OUTRAS, RECEITA, Api, declaracao
from test_site import coleta, ler
from test_site_agropecuaria import agro_sintetica
from test_site_cnes import cnes_sintetico
from test_site_educacao import educacao_sintetica
from test_site_pib import Pagina, pib_sintetico
from test_site_sim_sinasc import sim_sinasc_sintetico

from pipeline import __main__ as cli
from pipeline import catalogo, siconfi, site, site_siconfi

RAIZ = Path(__file__).resolve().parent.parent
REAIS = siconfi.carregar_regras()
SANTOS, HERVAL, NOVO, NORONHA, DF = "3548500", "4206504", "5101837", "2605459", "5300108"
ESTOURADO, ENTREGUE, SEM_RECEITA, SEM_ANEXOS, AUSENTE = "4116000", "3500105", "4100806", "3306305", "1506609"
MUNICIPIOS = {SANTOS: "SP", HERVAL: "SC", NOVO: "MT", NORONHA: "PE", DF: "DF", ESTOURADO: "PR", ENTREGUE: "SP", SEM_RECEITA: "PR", SEM_ANEXOS: "RJ", AUSENTE: "PA"}
CSS = (RAIZ / "web" / "estilo.css").read_text(encoding="utf-8")


def de(ano, codigo, **partes):
    """Uma declaração de `codigo`, pela de Santos, que test_siconfi sabe montar."""
    ente = int(REAIS["entes"].get(codigo, codigo))
    return [i | {"cod_ibge": ente, "uf": MUNICIPIOS[codigo]} for i in declaracao(ano, SANTOS, **partes)]


def tirar(itens, *anexos):
    return [i for i in itens if i["anexo"].removeprefix("DCA-Anexo ") not in anexos]


def deducoes(outras):
    return {FUNDEB: DEDUCAO, OUTRAS: dict.fromkeys(DEDUCAO, outras)}


def siconfi_sintetico(pasta, quando="2026-12-26T02:29:11Z", dobrar=False):
    """A saída de `python -m pipeline.siconfi coletar`, com um município para cada situação, coletada em `quando`. Com `dobrar`, Santos
    retificou 2025, e os Parquets mudam."""
    trocas = {(a, c): de(a, c) for a in REAIS["anos"] for c in MUNICIPIOS}
    trocas[2024, SANTOS] = de(2024, SANTOS, receita={c: v * 2 for c, v in RECEITA.items()}, despesa={c: v * 3 for c, v in DESPESA.items()}, funcao={c: v * 3 for c, v in FUNCAO.items()})
    # A dedução igual à receita bruta, em 2024, e maior que ela, em 2025. E, em 2024, mais paga que liquidada.
    trocas[2024, ESTOURADO] = de(2024, ESTOURADO, deducoes=deducoes(920), estagios=(1, 0.5, 1))
    trocas[2025, ESTOURADO] = de(2025, ESTOURADO, deducoes=deducoes(1040.5))
    trocas[2025, SEM_RECEITA] = tirar(de(2025, SEM_RECEITA), "I-C")
    trocas[2025, SEM_ANEXOS] = tirar(de(2025, SEM_ANEXOS), "I-C", "I-D", "I-E")
    if dobrar:
        trocas[2025, SANTOS] = trocas[2024, SANTOS]
        trocas[2025, SANTOS] = [i | {"exercicio": 2025} for i in trocas[2025, SANTOS]]
    trocas |= {(2025, HERVAL): [], (2025, ENTREGUE): [], (2024, AUSENTE): [], (2025, AUSENTE): []}
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(siconfi, "_agora", lambda: quando)
        siconfi.coletar(MUNICIPIOS, pasta, None, None, REAIS | {"cobertura_minima_pct": 40}, Api(trocas, extrato=[ENTREGUE]), dormir=lambda s: None)
    return pasta


@pytest.fixture(autouse=True)
def fora_do_ci(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)


@pytest.fixture(scope="module")
def pasta(tmp_path_factory):
    return siconfi_sintetico(tmp_path_factory.mktemp("financas") / "siconfi")


@pytest.fixture(scope="module")
def dados(pasta):
    return site_siconfi.carregar(pasta)


@pytest.fixture
def copia(pasta, tmp_path):
    """Uma cópia que o teste pode estragar."""
    return Path(shutil.copytree(pasta, tmp_path / "copia"))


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
        site.construir(coleta(), catalogo.carregar(), raiz / "com", execucao="1", siconfi_local=pasta)
    return arquivos(raiz / "sem"), arquivos(raiz / "com")


def secao(codigo, dados, nome="Lugar"):
    html = site_siconfi.secao({"codigo": codigo, "nome": nome}, dados)
    Pagina(html)
    return html


def tabelas(html):
    return [Pagina(t).linhas for t in re.findall(r"<table .*?</table>", html, re.S)]


def comparacao(html):
    return html[html.index("<summary>Comparar"):]


def mudar_resumo(pasta, mudar):
    resumo = json.loads((pasta / "siconfi.json").read_text(encoding="utf-8"))
    mudar(resumo)
    (pasta / "siconfi.json").write_text(json.dumps(resumo, ensure_ascii=False), encoding="utf-8", newline="\n")


def mudar_parquet(pasta, nome, mudar):
    """Troca a tabela, com o tamanho, as linhas e o SHA-256 refeitos: só o conteúdo fica errado."""
    pq.write_table(mudar(pq.read_table(pasta / nome)), pasta / nome, compression="NONE")
    bruto = (pasta / nome).read_bytes()
    meta = {"linhas": pq.read_table(pasta / nome).num_rows, "bytes": len(bruto), "sha256": hashlib.sha256(bruto).hexdigest()}
    mudar_resumo(pasta, lambda r: r["arquivos"].update({nome: meta}))


def valor(coluna, codigo, novo):
    def mudar(tabela):
        lista = [novo if c == codigo else v for c, v in zip(tabela["codigo"].to_pylist(), tabela[coluna].to_pylist())]
        return tabela.set_column(tabela.schema.get_field_index(coluna), tabela.schema.field(coluna), pa.array(lista, tabela.schema.field(coluna).type))
    return mudar


# --- Isolamento -----------------------------------------------------------------------------------------------


def test_so_usa_a_biblioteca_padrao_pyarrow_e_yaml():
    importados = set()
    for no in ast.walk(ast.parse((RAIZ / "pipeline" / "site_siconfi.py").read_text(encoding="utf-8"))):
        if isinstance(no, ast.Import):
            importados |= {a.name.split(".")[0] for a in no.names}
        elif isinstance(no, ast.ImportFrom):
            assert not no.level, "nenhum módulo do pipeline"
            importados.add(no.module.split(".")[0])
    assert importados - set(sys.stdlib_module_names) == {"pyarrow", "yaml"}
    # O que ele repete da coleta é igual ao dela.
    assert site_siconfi.SITUACOES == set(siconfi.SITUACOES)
    assert all([f"{c}_reais" for c in site_siconfi.colunas_de(t, REAIS)] == siconfi.colunas_de(t, REAIS) for t in siconfi.TABELAS)


def test_sem_a_opcao_nao_ha_vestigio(sites):
    sem, _ = sites
    for nome, bruto in sem.items():
        if nome.startswith("municipio/"):
            for termo in ("siconfi", "Siconfi", "Finanças", "ODbL", "Tesouro"):
                assert termo not in bruto.decode("utf-8"), (nome, termo)
    assert "siconfi" not in json.loads(sem["versao.json"])


def test_a_opcao_so_acrescenta_dois_blocos_e_nenhum_arquivo(sites, dados):
    sem, com = sites
    paginas = {f"municipio/{c}/index.html": (c, n) for c, n in ((SANTOS, "Santos"), (HERVAL, "Herval d'Oeste & <Teste>"), (NOVO, "Boa Esperança do Norte"))}
    assert sem.keys() == com.keys()                        # nem os Parquets nem licenca.txt vão para o site
    assert {n for n in sem if sem[n] != com[n]} == {"versao.json", *paginas}
    for pagina, (codigo, nome) in paginas.items():
        html, municipio = com[pagina].decode("utf-8"), {"codigo": codigo, "nome": nome}
        Pagina(html)
        for trecho in map(site.sem_fechos, ("\n" + site_siconfi.secao(municipio, dados), "\n" + site_siconfi.fonte(municipio, dados))):
            assert html.count(trecho) == 1
            html = html.replace(trecho, "")
        assert html.encode("utf-8") == sem[pagina]
    versao = json.loads(com["versao.json"])
    assert versao.pop("siconfi") == "build local, fora do catálogo publicado" and versao == json.loads(sem["versao.json"])


@pytest.mark.parametrize("variavel", ["GITHUB_ACTIONS", "CI"])
def test_opcao_local_para_no_ci_sem_criar_saida_nem_tocar_catalogo(tmp_path, monkeypatch, variavel, pasta):
    antes = (RAIZ / "catalogo" / "siconfi.yaml").read_bytes()
    monkeypatch.setenv(variavel, "true")
    with pytest.raises(site.ErroBuildLocal, match="--siconfi-local é só para build local: no CI, as finanças públicas seguem publicacao.site de catalogo/siconfi.yaml"):
        site.construir(coleta(), catalogo.carregar(), tmp_path / "site", siconfi_local=pasta)
    assert not (tmp_path / "site").exists() and (RAIZ / "catalogo" / "siconfi.yaml").read_bytes() == antes


def test_nenhum_workflow_usa_a_opcao_local(capsys):
    for workflow in (RAIZ / ".github" / "workflows").glob("*.yml"):
        assert "--siconfi-local" not in workflow.read_text(encoding="utf-8"), workflow.name
    with pytest.raises(SystemExit):
        cli.main(["construir", "--help"])
    assert set(re.findall(r"--siconfi[a-z-]*", capsys.readouterr().out)) == {"--siconfi", "--siconfi-local"}


# --- Município com os dois anos -------------------------------------------------------------------------------


def test_municipio_com_os_dois_anos_mostra_o_ultimo_e_recolhe_o_resto(dados):
    html = secao(SANTOS, dados, "Santos")
    assert html.startswith('<section class="siconfi" aria-labelledby="siconfi">\n<h2 id="siconfi">Finanças públicas</h2>\n<p>O que a prefeitura de Santos declarou ao Tesouro Nacional nas '
                           "contas de 2025. São valores correntes, em reais, sem correção pela inflação.</p>\n<h3>Receita realizada em 2025</h3>")
    for proibido in ("<svg", "<script", "style=", 'class="nota"', "sem dado", "ausência"):
        assert proibido not in html, proibido
    receita, origem, natureza, maiores, funcoes, anos = tabelas(html)
    assert receita == [["Receita", "Em R$"], ["Receita total, sem as deduções e sem a intraorçamentária", "920,00"], ["Receita bruta, sem a intraorçamentária", "1.000,00"],
                       ["Dedução para o Fundeb", "80,00"], ["Receita intraorçamentária, já sem as deduções, fora do total", "100,00"]]
    assert origem == [["Origem", "Em R$"], ["Impostos", "250,50"], ["Taxas e contribuição de melhoria", "49,50"], ["Transferências correntes da União", "320,00"],
                      ["Outras transferências correntes, inclusive as do Fundeb", "200,00"], ["Transferências de capital", "100,00"], ["Receita total", "920,00"]]
    assert natureza[0] == ["Despesa, em R$", "Empenhada", "Liquidada", "Paga"] and natureza[1] == ["Despesa total, com a intraorçamentária", "1.000,00", "500,00", "500,00"]
    assert natureza[-1] == ["Despesa intraorçamentária, como a contribuição patronal para a previdência própria", "100,00", "50,00", "50,00"] and len(natureza) == 6
    assert maiores == [["Maiores funções", "Empenhada, em R$"], ["Saúde", "500,00"], ["Educação", "400,00"]]
    assert [l[0] for l in funcoes[1:]] == ["Despesa total, com a intraorçamentária", "Saúde", "Educação", "Despesa intraorçamentária, que a origem não divide por função neste anexo"]
    assert anos == [["Em R$", "2024", "2025"], ["Receita total", "1.920,00", "920,00"], ["Receita bruta", "2.000,00", "1.000,00"], ["Despesa total empenhada", "3.000,00", "1.000,00"],
                    ["Despesa total liquidada", "1.500,00", "500,00"], ["Despesa total paga", "1.500,00", "500,00"], ["Pessoal e encargos sociais, empenhada", "1.200,00", "400,00"],
                    ["Investimentos, empenhada", "450,00", "150,00"], ["Saúde, empenhada", "1.500,00", "500,00"], ["Educação, empenhada", "1.200,00", "400,00"]]
    # À vista ficam a receita, a despesa por natureza e as maiores funções.
    recolhidos = re.findall(r'<details class="detalhe"><summary>(.*?)</summary>.*?</details>', html, re.S)
    assert recolhidos == ["Receita por origem, já sem as deduções", "Todas as funções, em cada estágio", "Comparar 2024 e 2025"] and "open" not in html
    assert len(tabelas(re.sub(r"<details.*?</details>", "", html, flags=re.S))) == 3


def test_as_notas_que_evitam_a_soma_errada(dados):
    html = secao(SANTOS, dados)
    for nota in ("São estágios da mesma despesa: as colunas não se somam.", "somada, contaria o mesmo dinheiro duas vezes", "não são o mínimo que a Constituição exige",
                 "Valores correntes: parte da diferença entre os anos é inflação."):
        assert html.count(nota) == 1, nota


def test_conta_em_zero_vira_frase_e_nao_linha(dados):
    html = secao(SANTOS, dados)
    assert "<p>Em zero, ou fora da declaração: Dedução por transferências constitucionais; Outras deduções, como restituições e descontos.</p>" in html
    assert "Em zero, ou fora da declaração: Juros e encargos da dívida; Inversões financeiras; Amortização da dívida." in html
    assert "0,00</td>" not in re.sub(r"\d0,00</td>", "", html)
    # Zero num estágio só continua na tabela.
    parcial = copy.deepcopy(dados)
    linha = list(parcial.valores["despesas", 2025][SANTOS])
    linha[parcial.colunas["despesas"]["juros_empenhada"]] = 700
    parcial.valores["despesas", 2025][SANTOS] = tuple(linha)
    assert ["Juros e encargos da dívida", "7,00", "0,00", "0,00"] in tabelas(secao(SANTOS, parcial))[2]


def test_so_as_cinco_maiores_funcoes_ficam_a_vista_e_em_ordem(dados):
    muitas, posicao = copy.deepcopy(dados), dados.colunas["funcoes"]
    linha = list(muitas.valores["funcoes", 2025][SANTOS])
    for i, nome in enumerate(("legislativa", "administracao", "cultura", "urbanismo", "habitacao", "energia"), 1):
        linha[posicao[f"{nome}_empenhada"]] = i * 1_000_000
    linha[posicao["transporte_empenhada"]] = -9_000_000                          # negativa não é das maiores, e continua na tabela inteira
    muitas.valores["funcoes", 2025][SANTOS] = tuple(linha)
    html = secao(SANTOS, muitas)
    assert [l[0] for l in tabelas(html)[3][1:]] == ["Energia", "Habitação", "Urbanismo", "Cultura", "Administração"]
    assert ["Transporte", "−90.000,00", "0,00", "0,00"] in tabelas(html)[4] and "Valor negativo está como veio" in html


@pytest.mark.parametrize("centavos, texto", [(0, "0,00"), (1, "0,01"), (-1, "−0,01"), (123456789, "1.234.567,89"), (-19516306332, "−195.163.063,32"), (100000, "1.000,00")])
def test_valor_com_os_centavos_e_o_sinal(centavos, texto):
    assert site_siconfi.reais(centavos) == texto


# --- Receita zero ou negativa, e estágio fora de ordem --------------------------------------------------------


def test_receita_negativa_aparece_como_veio_com_o_aviso(dados):
    html = secao(ESTOURADO, dados)
    aviso = ('<p class="nota">A receita total de 2025 está como veio, em R$ −120,50: as deduções declaradas, de R$ 1.120,50, passam da receita bruta, de R$ 1.000,00. '
             "É um erro evidente da declaração, e não o que o município arrecadou.</p>")
    assert html.count(aviso) == 1 and html.index(aviso) < html.index("<table")
    assert tabelas(html)[0][1:5] == [["Receita total, sem as deduções e sem a intraorçamentária", "−120,50"], ["Receita bruta, sem a intraorçamentária", "1.000,00"],
                                     ["Dedução para o Fundeb", "80,00"], ["Outras deduções, como restituições e descontos", "1.040,50"]]
    # O de 2024 fica junto da comparação, com o estágio fora de ordem daquele ano.
    dentro = comparacao(html)
    assert "A receita total de 2024 está como veio, em R$ 0,00: as deduções declaradas, de R$ 1.000,00, são iguais à receita bruta, de R$ 1.000,00." in dentro
    assert "Na declaração de 2024, a despesa paga é maior que a liquidada, o que não deveria acontecer. Os números estão como vieram." in dentro
    assert "está como veio, em" not in secao(SANTOS, dados) and "fora de ordem" not in secao(SANTOS, dados)


def test_receita_zero_sem_deducao_nao_culpa_a_deducao(dados):
    nula = copy.deepcopy(dados)
    nula.valores["receitas", 2025][SANTOS] = (0,) * len(dados.colunas["receitas"])
    html = secao(SANTOS, nula)
    assert "em R$ 0,00: a própria receita bruta declarada é de R$ 0,00." in html and "deduções declaradas" not in html


# --- Sem dado -------------------------------------------------------------------------------------------------


def test_so_com_2024_avisa_antes_dos_numeros_e_nao_compara(dados):
    html = secao(HERVAL, dados, "Herval")
    aviso = ('<p class="nota">Em 25/12/2026, dia da coleta, a API do Tesouro não tinha a declaração de 2025, e o extrato de entregas também não. A ausência não é zero. '
             "Os números abaixo são de 2024.</p>")
    assert html.count(aviso) == 1 and html.index(aviso) < html.index("<table") and "nas contas de 2024." in html
    assert "Receita realizada em 2024" in html and " em 2025</h3>" not in html and "Comparar" not in html


def test_entregue_e_ausente_na_api_nao_e_o_mesmo_que_sem_declaracao(dados):
    html = secao(ENTREGUE, dados)
    assert "O extrato de entregas do Tesouro lista a declaração de 2025, mas em 25/12/2026, dia da coleta, a API não tinha os valores. A ausência não é zero. Os números abaixo são de 2024." in html
    assert "o extrato de entregas também não" not in html


def test_sem_declaracao_em_ano_nenhum_tem_so_o_motivo(dados):
    assert secao(AUSENTE, dados) == ('<section class="siconfi" aria-labelledby="siconfi">\n<h2 id="siconfi">Finanças públicas</h2>\n<p class="nota">Em 25/12/2026, dia da coleta, a API do '
                                     "Tesouro não tinha as declarações de 2024 e 2025, e o extrato de entregas também não. A ausência não é zero.</p>\n</section>")


def test_fernando_de_noronha_nao_presta_contas(dados):
    html = secao(NORONHA, dados, "Fernando de Noronha")
    assert "<table" not in html and "0,00" not in html
    assert ('<p class="nota">Fernando de Noronha está na lista de municípios do IBGE, mas não tem prefeitura e não presta contas como município. A ausência não é zero.</p>') in html
    assert "an_exercicio" not in site_siconfi.fonte({"codigo": NORONHA}, dados)


def test_boa_esperanca_do_norte_so_tem_contas_desde_2025(dados):
    html = secao(NOVO, dados, "Boa Esperança do Norte")
    assert '<p class="nota">Em 2024, Boa Esperança do Norte ainda não tinha contas próprias. A ausência não é zero.</p>' in html
    assert "Receita realizada em 2025" in html and "Comparar" not in html and "Os números abaixo" not in html


def test_distrito_federal_nao_se_compara_com_prefeitura(dados):
    html = secao(DF, dados, "Brasília")
    nota = '<p class="nota">O Distrito Federal declara junto o que nos outros lugares é do estado e do município. Não compare estes valores com os das prefeituras.</p>'
    assert "<p>O que o governo do Distrito Federal declarou ao Tesouro Nacional" in html and "prefeitura de" not in html
    assert html.count(nota) == 1 and html.index(nota) < html.index("<table") and nota not in secao(SANTOS, dados)
    # Na API, ele é o ente 53.
    assert f'{REAIS["coleta"]["api"]}/dca?an_exercicio=2025&amp;id_ente=53">2025</a>' in site_siconfi.fonte({"codigo": DF}, dados)


def test_anexo_que_falta_e_de_uma_tabela_so(dados):
    html = secao(SEM_RECEITA, dados)
    assert '<p class="nota">A declaração de 2025 não traz o anexo com a receita. A ausência não é zero.</p>' in html
    assert "Receita realizada" not in html and "Despesa por natureza em 2025" in html
    assert tabelas(html)[-1][1:4] == [["Receita total", "920,00", "sem dado"], ["Receita bruta", "1.000,00", "sem dado"], ["Despesa total empenhada", "1.000,00", "1.000,00"]]
    # O contrário: o ano que falta na comparação é o outro.
    trocado = copy.deepcopy(dados)
    del trocado.valores["funcoes", 2024][SANTOS]
    trocado.situacoes["funcoes", 2024][SANTOS] = site_siconfi.SEM_ANEXO
    assert "A declaração de 2024 não traz o anexo com a despesa por função." in comparacao(secao(SANTOS, trocado))


def test_declaracao_sem_nenhum_anexo_volta_ao_ano_anterior(dados):
    html = secao(SEM_ANEXOS, dados)
    assert "A declaração de 2025 não traz os anexos de receita e de despesa. A ausência não é zero. Os números abaixo são de 2024." in html


def test_municipio_que_a_coleta_nao_traz(dados):
    html = secao("9999999", dados)
    assert "<table" not in html and "A coleta do Siconfi não traz Lugar. A ausência não é zero." in html


# --- Fonte e método, e escape ---------------------------------------------------------------------------------


def test_fonte_diz_orgao_acesso_coleta_licenca_e_ressalvas(sites, dados):
    html, texto = sites[1][f"municipio/{SANTOS}/index.html"].decode("utf-8"), site_siconfi.fonte({"codigo": SANTOS}, dados)
    assert texto in html[html.index('<details class="fonte">'):] and texto.count('id="f-siconfi"') == 1
    fichas = dict(re.findall(r"<dt>(.*?)</dt><dd>(.*?)</dd>", texto, re.S))
    assert list(fichas) == ["Órgão e pesquisa", "Acesso", "Período de referência", "Coleta", "Licença", "Supressão", "Ressalvas"]
    licenca = REAIS["base"]["licenca"]
    assert fichas["Órgão e pesquisa"] == "Secretaria do Tesouro Nacional. Finanças dos municípios (Siconfi, Declaração das Contas Anuais) (DCA)."
    assert [f"{REAIS['coleta']['api']}/dca?an_exercicio={a}&amp;id_ente={SANTOS}" for a in (2024, 2025)] + [licenca["declarada_em"]] == re.findall(r'<a href="(.*?)">', fichas["Acesso"])
    assert all(a in fichas["Acesso"] for a in REAIS["coleta"]["anexos"].values())
    # 02:29 UTC de 26/12 ainda é 25/12 em Brasília.
    assert "contas de 2024 e 2025 em 25/12/2026." in fichas["Coleta"]
    assert f'<a href="{licenca["url"]}">{licenca["nome"]}</a> (<code>ODbL-1.0</code>)' in fichas["Licença"] and licenca["atribuicao"] in fichas["Licença"]
    assert "quem adaptar a base e distribuir precisa usar a mesma licença" in fichas["Licença"]
    assert fichas["Ressalvas"].count("<li>") == len(REAIS["ressalvas"])
    # A ressalva que cita o arquivo da coleta fala, na página, do aviso.
    (frase, trocada), = site_siconfi.NA_PAGINA.items()
    assert sum(frase in r for r in REAIS["ressalvas"]) == 1 and trocada in fichas["Ressalvas"] and "siconfi.json" not in texto
    assert f"id_ente={HERVAL}" in (so_2024 := site_siconfi.fonte({"codigo": HERVAL}, dados)) and "an_exercicio=2025" not in so_2024


def test_nome_do_municipio_e_textos_do_catalogo_sao_escapados(sites, dados):
    assert "<Teste>" not in sites[1][f"municipio/{HERVAL}/index.html"].decode("utf-8")
    ataque, escapado = '<script>alert("x")</script>', "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;"
    ruim = copy.deepcopy(dados)
    ruim.regras["ressalvas"].append(ataque)
    ruim.regras["base"]["orgao"] = ruim.regras["base"]["nome"] = ruim.regras["base"]["licenca"]["atribuicao"] = ruim.regras["base"]["supressao"]["motivo"] = ataque
    for t in ruim.regras["tabelas"].values():
        t["total"] = dict.fromkeys(t["total"], ataque)
        for parte in t["partes"].values():
            parte["rotulo"] = ataque
    for codigo in MUNICIPIOS:
        html = secao(codigo, ruim, ataque)
        assert "<script" not in html and (escapado in html or codigo in (AUSENTE, DF))
    texto = site_siconfi.fonte({"codigo": SANTOS}, ruim)
    Pagina(texto)
    assert "<script" not in texto and texto.count(escapado) == 5


# --- Leitura e validação --------------------------------------------------------------------------------------


@pytest.mark.parametrize("estragar, mensagem", [
    (lambda p: (p / "siconfi.json").unlink(), "falta siconfi.json; rode antes `python -m pipeline.siconfi coletar`"),
    (lambda p: (p / "siconfi.json").write_text("{", encoding="utf-8"), "JSON inválido"), (lambda p: (p / "siconfi.json").write_text("[]", encoding="utf-8"), "estrutura inválida"),
    (lambda p: (p / "licenca.txt").unlink(), "licenca.txt: falta o aviso da licença"), (lambda p: (p / "licenca.txt").write_text("CC0", encoding="utf-8"), "licenca.txt: sem nome da base"),
    (lambda p: (p / "licenca.txt").write_text((p / "licenca.txt").read_text(encoding="utf-8").replace("odbl/1-0", "by/1-0"), encoding="utf-8"), "licenca.txt: sem url"),
    (lambda p: (p / "licenca.txt").write_bytes(b"\xff\xfe"), "licenca.txt: não foi possível ler"),
    (lambda p: (p / "receitas_2024.parquet").unlink(), "falta o arquivo declarado receitas_2024.parquet"),
    (lambda p: (p / "funcoes_2025.parquet").write_bytes((p / "funcoes_2025.parquet").read_bytes() + b"x"), "funcoes_2025.parquet tem .* bytes, mas siconfi.json declara"),
    (lambda p: (p / "despesas_2025.parquet").write_bytes((p / "despesas_2025.parquet").read_bytes()[:-1] + b"x"), "SHA-256 de despesas_2025.parquet não confere"),
    (lambda p: (p / "outro.parquet").write_bytes(b"x"), "arquivos fora de siconfi.json: outro.parquet"),
])
def test_pasta_incompleta_adulterada_ou_com_sobra_para_antes_de_mexer_na_saida(tmp_path, copia, estragar, mensagem):
    saida = tmp_path / "site"
    estragar(copia)
    saida.mkdir()
    (saida / "index.html").write_text("site anterior", encoding="utf-8")
    with pytest.raises(site_siconfi.ErroSiconfi, match=mensagem):
        site.construir(coleta(), catalogo.carregar(), saida, siconfi_local=copia)
    assert [p.name for p in saida.iterdir()] == ["index.html"]


@pytest.mark.parametrize("mudar, mensagem", [
    (lambda r: r.pop("ressalvas"), "falta ressalvas"), (lambda r: r["ressalvas"].pop(), "ressalvas diverge de catalogo/siconfi.yaml"),
    (lambda r: r["base"]["licenca"].update(id="CC-BY-4.0"), "base diverge"), (lambda r: r.update(unidade="R$ mil"), "unidade diverge"),
    (lambda r: r["tabelas"]["receitas"]["colunas"].update(impostos="Tributos"), "tabelas diverge"), (lambda r: r["fonte"].update(api="https://exemplo.org"), "fonte diverge"),
    (lambda r: r["situacoes"].pop("sem_declaracao"), "situacoes não são"), (lambda r: r["anos"].pop("2024"), r"os anos não são \[2024, 2025\]"),
    (lambda r: r["anos"]["2025"].update(coletado_ate="ontem"), "2025: sem a data da coleta"), (lambda r: r.update(coletado_em="2026-12-27T00:00:00Z"), "coletado_em não é o fim"), (lambda r: r["anos"]["2025"]["tabelas"].pop("funcoes"), "2025: sem uma das tabelas"),
    (lambda r: r["anos"]["2025"]["tabelas"]["funcoes"].pop("brasil"), "2025: funcoes sem a cobertura"), (lambda r: r["arquivos"].pop("receitas_2024.parquet"), "arquivos não são os do catálogo"),
    (lambda r: r["arquivos"]["receitas_2024.parquet"].update(linhas="5"), "metadados inválidos para receitas_2024.parquet"),
    (lambda r: r["arquivos"]["receitas_2024.parquet"].update(linhas=5), "10 linhas, mas siconfi.json declara 5"),
    (lambda r: r["anos"]["2025"]["tabelas"]["receitas"]["brasil"].update(impostos_reais=1.0), "a soma dos municípios não é o total do país"),
    (lambda r: r["anos"]["2025"]["tabelas"]["receitas"]["situacoes"].update(com_dado=1), "as situações não são as que siconfi.json declara"),
    (lambda r: r["anos"]["2025"].update(receita_total_zero_ou_negativa=[]), "receita zero ou negativa em municípios que siconfi.json não lista"),
])
def test_resumo_incoerente_e_recusado(copia, mudar, mensagem):
    mudar_resumo(copia, mudar)
    with pytest.raises(site_siconfi.ErroSiconfi, match=mensagem):
        site_siconfi.carregar(copia)


@pytest.mark.parametrize("nome, mudar, mensagem", [
    ("receitas_2025.parquet", lambda t: t.append_column("prefeito", pa.array(["x"] * t.num_rows)), "as colunas não são as de catalogo/siconfi.yaml"),
    ("receitas_2025.parquet", lambda t: t.set_column(1, "ano", t["ano"].cast(pa.int64())), "tipos .*int64"),
    ("receitas_2025.parquet", lambda t: t.replace_schema_metadata(None), "sem a licença e a atribuição nos metadados"),
    ("receitas_2025.parquet", lambda t: pa.concat_tables([t, t.slice(0, 1)]), "município repetido"),
    ("receitas_2025.parquet", valor("codigo", SANTOS, "354850"), "código de município fora de 7 dígitos"),
    ("receitas_2025.parquet", valor("ano", SANTOS, 2024), "linha que não é de 2025"),
    ("receitas_2025.parquet", valor("situacao", SANTOS, "talvez"), r"situação desconhecida \(\['talvez'\]\)"),
    ("receitas_2025.parquet", valor("situacao", SANTOS, "sem_declaracao"), f"situação sem_declaracao que os valores contradizem .{SANTOS}"),
    # A ausência que virou zero, e o zero que virou ausência.
    ("receitas_2025.parquet", valor("impostos_reais", AUSENTE, 0.0), f"situação sem_declaracao que os valores contradizem .{AUSENTE}"),
    ("receitas_2025.parquet", valor("servicos_reais", SANTOS, None), f"situação com_dado que os valores contradizem .{SANTOS}"),
    ("receitas_2025.parquet", valor("impostos_reais", SANTOS, 250.505), "valor com fração de centavo"),
    ("receitas_2025.parquet", valor("impostos_reais", SANTOS, float("nan")), "valor que não é número"),
    ("receitas_2025.parquet", valor("impostos_reais", SANTOS, 300.0), f"as partes não somam o total .{SANTOS}"),
    ("receitas_2025.parquet", valor("receita_bruta_reais", SANTOS, 1001.0), f"as partes não somam o total .{SANTOS}"),
    ("despesas_2025.parquet", valor("pessoal_paga_reais", SANTOS, 1.0), f"as partes não somam o total .{SANTOS}"),
    ("receitas_2025.parquet", lambda t: t.slice(1), "as situações não são as que siconfi.json declara"),
    ("receitas_2025.parquet", valor("situacao", NORONHA, "sem_declaracao"), "município sem prefeitura, ou antes de existir, diferente"),
])
def test_parquet_incoerente_com_o_sha_certo_e_recusado(copia, nome, mudar, mensagem):
    mudar_parquet(copia, nome, mudar)
    with pytest.raises(site_siconfi.ErroSiconfi, match=f"{nome}: .*{mensagem}"):
        site_siconfi.carregar(copia)


def test_parquet_ilegivel_com_o_sha_certo_para(copia):
    (copia / "receitas_2024.parquet").write_bytes(b"nao e parquet")
    mudar_resumo(copia, lambda r: r["arquivos"]["receitas_2024.parquet"].update(bytes=13, sha256=hashlib.sha256(b"nao e parquet").hexdigest()))
    with pytest.raises(site_siconfi.ErroSiconfi, match="não foi possível ler"):
        site_siconfi.carregar(copia)


def test_tabelas_que_nao_combinam_entre_si_sao_recusadas(dados):
    outra = copy.deepcopy(dados)
    linha, i = list(outra.valores["funcoes", 2025][SANTOS]), dados.colunas["funcoes"]["despesa_total_paga"]
    linha[i] += 1
    outra.valores["funcoes", 2025][SANTOS] = tuple(linha)
    with pytest.raises(site_siconfi.ErroSiconfi, match="2025: despesa paga por natureza diferente da por função"):
        site_siconfi._conferir_entre_tabelas(outra, Path("pasta"))
    outra = copy.deepcopy(dados)
    outra.situacoes["funcoes", 2025][SANTOS] = "sem_declaracao"
    with pytest.raises(site_siconfi.ErroSiconfi, match="situações que não combinam entre as tabelas"):
        site_siconfi._conferir_entre_tabelas(outra, Path("pasta"))
    del outra.situacoes["funcoes", 2025][SANTOS]
    with pytest.raises(site_siconfi.ErroSiconfi, match="não trazem os mesmos municípios"):
        site_siconfi._conferir_entre_tabelas(outra, Path("pasta"))


# --- Build ----------------------------------------------------------------------------------------------------


def test_linha_de_comando_reprodutivel_e_sem_mudar_o_sitemap(tmp_path, pasta):
    origem = tmp_path / "coleta"
    origem.mkdir()
    (origem / "ibge.json").write_text(json.dumps(coleta(), ensure_ascii=False), encoding="utf-8")
    construir = lambda nome, *mais: cli.main(["construir", "--coleta", str(origem), "--saida", str(tmp_path / nome), *mais])
    assert construir("sem") == construir("a", "--siconfi-local", str(pasta)) == construir("b", "--siconfi-local", str(pasta)) == 0
    sem, a, b = (arquivos(tmp_path / n) for n in ("sem", "a", "b"))
    assert a == b and a["sitemap.xml"] == sem["sitemap.xml"] and a.keys() == sem.keys()
    assert "Finanças públicas".encode() in a[f"municipio/{SANTOS}/index.html"]


def test_as_seis_bases_locais_na_mesma_pagina_na_ordem_e_dentro_do_limite(tmp_path, pasta):
    versao = site.construir(coleta(), catalogo.carregar(), tmp_path / "site", siconfi_local=pasta, sim_sinasc_local=sim_sinasc_sintetico(tmp_path / "vitais"), cnes_local=cnes_sintetico(tmp_path / "cnes"),
                            educacao_local=educacao_sintetica(tmp_path / "edu", anos=tuple(range(2019, 2026))), pib_local=pib_sintetico(tmp_path / "pib"),
                            agropecuaria_local=agro_sintetica(tmp_path / "agro"))
    assert {versao[b] for b in ("cnes", "sim_sinasc", "educacao", "pib", "agropecuaria", "siconfi")} == {"build local, fora do catálogo publicado"}
    assert versao["tamanho"]["maior_pagina_bytes"] < 90_000
    html = ler(tmp_path / "site", f"municipio/{SANTOS}/index.html")
    Pagina(html)
    ordem = [html.index(t) for t in ('<h2 id="cnes">', '<h2 id="sim-sinasc">', '<h2 id="educacao">', '<h2 id="pib">', '<h2 id="agropecuaria">', '<h2 id="siconfi">', '<details class="fonte">',
                                     'id="f-agropecuaria"', 'id="f-siconfi"', 'id="f-municipio"')]
    assert ordem == sorted(ordem)


def test_a_secao_e_pequena_no_pior_caso(dados):
    """Todas as contas com valor, do tamanho das de São Paulo, nos dois anos: nenhuma vira frase."""
    grande = copy.deepcopy(dados)
    for (tabela, _), valores in grande.valores.items():
        valores[SANTOS] = (-12_345_678_901_234,) * len(dados.colunas[tabela])
    assert len(secao(SANTOS, grande, "N" * 60).encode()) < 13_000 and len(site_siconfi.fonte({"codigo": SANTOS}, grande).encode()) < 4_000


# --- Impressão ------------------------------------------------------------------------------------------------


def _impressao():
    """O bloco @media print de estilo.css, com as chaves contadas."""
    assert CSS.count("@media print") == 1
    inicio = fim = CSS.index("@media print")
    abertas = 0
    for fim in range(inicio, len(CSS)):
        abertas += (CSS[fim] == "{") - (CSS[fim] == "}")
        if CSS[fim] == "}" and not abertas:
            break
    return CSS[inicio:fim + 1], CSS[fim + 1:]


def test_impressao_em_a4_com_tinta_escura_no_branco_mesmo_no_tema_escuro():
    bloco, depois = _impressao()
    # É a última regra do arquivo: com a mesma especificidade, ela vence as cores do tema escuro.
    assert not depois.strip() and CSS.rindex("prefers-color-scheme: dark") < CSS.index("@media print")
    assert re.search(r"@page \{ size: A4; margin: \d+mm \d+mm; \}", bloco)
    raiz = re.search(r":root \{(.*?)\}", bloco, re.S)[1]
    cores = dict(re.findall(r"(--[a-z-]+): (#[0-9a-f]{6});", raiz))
    assert "color-scheme: light" in raiz and cores["--chao"] == cores["--placa"] == "#ffffff" and cores["--tinta"] == cores["--placa-tinta"] == "#000000"

    def luminancia(cor):
        canais = [int(cor[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        return sum(p * (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4) for p, c in zip((0.2126, 0.7152, 0.0722), canais))
    for nome in ("--tinta", "--tinta-suave", "--link", "--falha", "--placa-tinta", "--placa-suave"):
        assert 1.05 / (luminancia(cores[nome]) + 0.05) >= 7, nome
    # Toda cor que o tema escuro troca, e que aparece no papel, é trocada de volta.
    escuro = set(re.findall(r"(--[a-z-]+):", re.search(r"@media \(prefers-color-scheme: dark\) \{\s*:root \{(.*?)\}", CSS, re.S)[1]))
    assert escuro - set(cores) == {"--foco", "--selecao"}


def test_impressao_esconde_a_navegacao_e_cuida_das_quebras():
    bloco, _ = _impressao()
    escondidos = {s.strip() for seletor in re.findall(r"([^{};]+)\{ display: none; \}", bloco) for s in seletor.split(",")}
    assert {".barra", ".pular", ".trilha", ".busca", ".exportar", ".anos"} <= escondidos
    # O que não pode sumir do papel: os números, os avisos e as fontes.
    assert not {".tabela", ".nota", ".fonte", ".rodape", ".placa", ".detalhe"} & escondidos
    regra = lambda seletor: re.search(re.escape(seletor) + r" \{(.*?)\}", bloco, re.S)[1]
    assert "break-after: avoid" in regra("h1, h2, h3, h4, h5, summary") and "break-inside: avoid" in regra("tr, figure") and "break-inside: avoid" in regra("\n  .tabela")
    assert "break-after: avoid" in regra("p:has(+ .rolagem), p:has(+ .tabela)")
    assert "overflow: visible" in regra(".rolagem") and "white-space: normal" in regra(".tabela tbody th, .tabela .situacao")
    # A fonte sai mesmo recolhida, e a tabela recolhida diz que ficou de fora.
    assert "content-visibility: visible" in regra(".fonte::details-content") and "tabela recolhida" in bloco


def test_impressao_nao_pede_script_nem_muda_o_html(sites):
    html = sites[1][f"municipio/{SANTOS}/index.html"].decode("utf-8")
    assert "window.print" not in html and "onclick" not in html and "<script src" not in html
    # No papel, só o que tem classe conhecida some: a barra e o atalho de teclado existem na página.
    assert 'class="barra"' in html and 'class="pular"' in html and 'class="trilha"' in html
    assert _impressao()[0] in sites[0]["estilo.css"].decode("utf-8")
