"""Os caminhos estáveis dos dados abertos: o que o build grava é o que a documentação promete, e o que já foi prometido não
muda de nome, de tipo nem de lugar. Coluna nova é permitida, desde que entre na documentação."""
import json
import re
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from test_populacao_por_ano import coleta_com_serie
from test_site_agropecuaria import agro_sintetica
from test_site_cnes import cnes_sintetico
from test_site_educacao import educacao_sintetica
from test_site_pib import pib_sintetico
from test_site_siconfi import siconfi_sintetico
from test_site_sim_sinasc import sim_sinasc_sintetico
from test_site_tse import tse_sintetico

from pipeline import agropecuaria, isoladas, projeto, rede, siconfi, site, site_siconfi, tse

RAIZ = Path(__file__).resolve().parent.parent
CENSO = {"ano": "int16", "codigo": "string", "uf": "string", "rede": "string"}
PARTIDOS = {"ano": "int16", "turno": "int8", "cargo": "string", "codigo": "string", "partido": "int16", "sigla": "string", "votos_nominais": "int32", "votos_legenda": "int32"}
CONTAS = {"codigo": "string", "ano": "int16", "situacao": "string"}
RECEITAS = CONTAS | dict.fromkeys((f"{c}_reais" for c in (
    "receita_total", "impostos", "taxas", "contribuicoes", "patrimonial", "agropecuaria", "industrial", "servicos", "transferencias_da_uniao",
    "transferencias_dos_estados", "outras_transferencias", "outras_correntes", "operacoes_de_credito", "alienacao_de_bens", "amortizacao_de_emprestimos",
    "transferencias_de_capital", "outras_de_capital", "receita_bruta", "deducao_fundeb", "deducao_transferencias", "outras_deducoes",
    "receita_intraorcamentaria")), "double")
ESTAGIOS = ("empenhada", "liquidada", "paga")
DESPESAS = CONTAS | dict.fromkeys((f"{c}_{e}_reais" for c in (
    "despesa_total", "pessoal", "juros", "outras_correntes", "investimentos", "inversoes", "amortizacao_da_divida", "intraorcamentaria") for e in ESTAGIOS), "double")
FUNCOES = CONTAS | dict.fromkeys((f"{c}_{e}_reais" for c in (
    "despesa_total", "legislativa", "judiciaria", "essencial_a_justica", "administracao", "defesa_nacional", "seguranca_publica", "relacoes_exteriores",
    "assistencia_social", "previdencia_social", "saude", "trabalho", "educacao", "cultura", "direitos_da_cidadania", "urbanismo", "habitacao", "saneamento",
    "gestao_ambiental", "ciencia_e_tecnologia", "agricultura", "organizacao_agraria", "industria", "comercio_e_servicos", "comunicacoes", "energia",
    "transporte", "desporto_e_lazer", "encargos_especiais", "intraorcamentaria") for e in ESTAGIOS), "double")
# O contrato com quem lê os arquivos fora do site. Só cresce: tirar ou mudar uma linha daqui quebra quem já usa o caminho, e a
# versão nova tem de sair em outro. AAAA, PRODUTO e REBANHO valem por vários arquivos, todos com as mesmas colunas.
CONTRATO = {
    "dados/ibge/populacao.parquet": {"codigo": "string", "nome": "string", "uf": "string", "populacao_estimada": "int32", "populacao_censo_2022": "int32"},
    "dados/ibge/populacao_por_ano.parquet": {"codigo": "string", "ano": "int16", "populacao": "int32", "comparavel_desde": "int16"},
    "dados/educacao/ano=AAAA/censo_mun_rede.parquet": CENSO | dict.fromkeys(("escolas", "matriculas", "docentes", "turmas"), "int32"),
    "dados/educacao/ano=AAAA/censo_mun_rede_etapa.parquet": CENSO | {"etapa": "string", "matriculas": "int32"},
    "dados/educacao/ideb.parquet": {"codigo": "string", "uf": "string", "etapa": "string", "rede": "string", "ano": "int16", "ideb": "double"},
    "dados/pib/pib.parquet": {"codigo": "string", "ano": "int16"} | dict.fromkeys((
        "pib_mil_reais", "pib_per_capita_reais", "vab_agropecuaria_mil_reais", "vab_industria_mil_reais", "vab_servicos_mil_reais",
        "vab_administracao_mil_reais", "vab_total_mil_reais", "impostos_mil_reais"), "double"),
    "dados/consulta/pib_por_ano.parquet": {"codigo": "string", "ano": "int16", "pib_reais": "int64", "comparavel_desde": "int16"},
    "dados/consulta/pib_per_capita_por_ano.parquet": {"codigo": "string", "ano": "int16", "pib_per_capita_reais": "double", "comparavel_desde": "int16"},
    "dados/agropecuaria/pam/PRODUTO.parquet": {"produto": "string", "codigo": "string", "ano": "int16", "area_plantada_ha": "int32", "area_colhida_ha": "int32",
                                               "quantidade_t": "int32", "valor_mil_reais": "int32", "sinal": "string"},
    "dados/agropecuaria/ppm/REBANHO.parquet": {"rebanho": "string", "codigo": "string", "ano": "int16", "cabecas": "int32", "sinal": "string"},
    "dados/cnes/leitos.parquet": {"codigo": "string"} | dict.fromkeys((
        "competencia", "unidades_com_leito", "leitos_existentes", "leitos_sus", "leitos_uti", "leitos_uti_sus"), "int32"),
    "dados/cnes/estabelecimentos.parquet": {"codigo": "string"} | dict.fromkeys((
        "estabelecimentos", "unidades_basicas", "hospitalares", "pronto_atendimento", "caps"), "int32"),
    "dados/sim_sinasc/obitos.parquet": {"codigo": "string", "ano": "int16", "obitos": "int32"},
    "dados/sim_sinasc/nascidos_vivos.parquet": {"codigo": "string", "ano": "int16", "nascidos_vivos": "int32"},
    "dados/consulta/comparecimento_presidente.parquet": {"codigo": "string", "ano": "int16", "comparecimento": "int32"},
    "dados/tse/votacao.parquet": {"codigo": "string", "ano": "int16", "turno": "int8", "cargo": "string", "votos_por_eleitor": "int8"} | dict.fromkeys((
        "aptos", "aptos_sem_secao", "comparecimento", "abstencoes", "votos", "votos_validos", "votos_nominais", "votos_legenda", "votos_brancos",
        "votos_nulos", "votos_anulados", "votos_sub_judice", "votos_em_separado"), "int32") | {"partidos_completos": "bool"},
    "dados/tse/partidos_2022.parquet": PARTIDOS, "dados/tse/partidos_2024.parquet": PARTIDOS, "dados/tse/partidos_2026.parquet": PARTIDOS,
    "dados/siconfi/receitas_2024.parquet": RECEITAS, "dados/siconfi/receitas_2025.parquet": RECEITAS,
    "dados/siconfi/despesas_2024.parquet": DESPESAS, "dados/siconfi/despesas_2025.parquet": DESPESAS,
    "dados/siconfi/funcoes_2024.parquet": FUNCOES, "dados/siconfi/funcoes_2025.parquet": FUNCOES,
}
DO_SICONFI = [c for c in CONTRATO if c.startswith("dados/siconfi/")]
# O aviso da ODbL, que acompanha os arquivos do Siconfi.
LICENCA = "dados/siconfi/licenca.txt"
FICHA = "dados/ibge/populacao_por_ano.json"
# As séries que o build tira do PIB para a consulta, com fichas no contrato da de cima, mais a lista de ressalvas.
DA_CONSULTA = {f"dados/consulta/{nome}_por_ano.json" for nome in ("pib", "pib_per_capita")}
FICHAS_PPM = {f"dados/consulta/{nome}_por_ano.json": f"dados/agropecuaria/ppm/{nome}.parquet" for nome in ("bovinos", "ovinos")}
# Uma ficha só para vários Parquets: os da educação, um por ano. Por isso não traz `arquivo` no topo.
FICHA_ESCOLAS = "dados/consulta/escolas_municipais_por_ano.json"
FICHA_CNES = "dados/consulta/estabelecimentos.json"
FICHA_TSE = "dados/consulta/comparecimento_presidente.json"
CAMPOS_DA_FICHA = {"cruzamento", "metrica", "rotulo", "unidade", "arquivo", "parquet_sha256", "parquet_bytes", "colunas", "fonte", "coletado_em", "anos", "sem_dado", "quebras", "notas", "supressao"}
# Das fichas das bases com catálogo próprio, só `arquivos` é prometido.
FICHAS = {f"dados/{nome}/{nome}.json" for nome in ("educacao", "pib", "agropecuaria", "cnes", "sim_sinasc", "tse", "siconfi")}
CHAVES = {
    "dados/ibge/populacao.parquet": ["codigo"], "dados/ibge/populacao_por_ano.parquet": ["codigo", "ano"],
    "dados/educacao/ano=AAAA/censo_mun_rede.parquet": ["ano", "codigo", "rede"], "dados/educacao/ano=AAAA/censo_mun_rede_etapa.parquet": ["ano", "codigo", "rede", "etapa"],
    "dados/educacao/ideb.parquet": ["codigo", "etapa", "rede", "ano"], "dados/pib/pib.parquet": ["codigo", "ano"],
    "dados/consulta/pib_por_ano.parquet": ["codigo", "ano"], "dados/consulta/pib_per_capita_por_ano.parquet": ["codigo", "ano"],
    "dados/agropecuaria/pam/PRODUTO.parquet": ["codigo", "ano"], "dados/agropecuaria/ppm/REBANHO.parquet": ["codigo", "ano"],
    "dados/cnes/leitos.parquet": ["codigo", "competencia"], "dados/cnes/estabelecimentos.parquet": ["codigo"],
    "dados/sim_sinasc/obitos.parquet": ["codigo", "ano"], "dados/sim_sinasc/nascidos_vivos.parquet": ["codigo", "ano"],
    "dados/consulta/comparecimento_presidente.parquet": ["codigo", "ano"],
    "dados/tse/votacao.parquet": ["codigo", "ano", "turno", "cargo"],
    **dict.fromkeys((f"dados/tse/partidos_{ano}.parquet" for ano in (2022, 2024, 2026)), ["codigo", "turno", "cargo", "partido"]),
    **dict.fromkeys(DO_SICONFI, ["codigo"]),
}
# Alimenta a busca do site. Não é prometido a ninguém.
INTERNOS = {"dados/municipios.json"}


@pytest.fixture(scope="module")
def publicado(tmp_path_factory):
    """O site como o catálogo de hoje manda publicar, com as sete bases ligadas nele. Só o das eleições é uma cópia: os totais do país que ele
    confere são os de um país de nove municípios."""
    raiz = tmp_path_factory.mktemp("dados-abertos")
    coleta, cat = coleta_com_serie()
    eleicoes = tse_sintetico(raiz, ligado=True)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(tse, "CATALOGO", eleicoes.parent / "tse.yaml")
        versao = site.construir(coleta, cat, raiz / "site", execucao="1", educacao=educacao_sintetica(raiz / "educacao"), pib=pib_sintetico(raiz / "pib"),
                                agropecuaria=agro_sintetica(raiz / "agropecuaria"), cnes=cnes_sintetico(raiz / "cnes"),
                                sim_sinasc=sim_sinasc_sintetico(raiz / "sim_sinasc"), tse=eleicoes, siconfi=siconfi_sintetico(raiz / "siconfi"))
        # Base ligada no catálogo que faltar aqui apareceria no site sem passar por este contrato.
        assert set(versao["isoladas"]) == set(isoladas.bases(cat))
    return raiz / "site"


@pytest.fixture(scope="module")
def secao():
    texto = (RAIZ / "docs/plano/arquitetura.md").read_text(encoding="utf-8")
    return re.search(r"### Dados abertos e caminhos estáveis\n(.*?)\n### ", texto, re.S)[1]


def esquema(pasta, caminho):
    return {c.name: str(c.type) for c in pq.read_schema(pasta / caminho)}


def nomes(secao, marca):
    """Os valores que a documentação dá a PRODUTO, a REBANHO ou a ESTAGIO."""
    return re.findall(r"`(\w+)`", re.search(rf"^- `{marca}`[^:]*: (.*)$", secao, re.M)[1])


def concretos(publicado, caminho):
    """Os arquivos do site que um caminho do contrato descreve. Pelo menos um."""
    padrao = re.escape(caminho).replace("AAAA", "[0-9]{4}").replace("PRODUTO", r"\w+").replace("REBANHO", r"\w+")
    achados = [n for n in no_ar(publicado) if re.fullmatch(padrao, n)]
    assert achados, caminho
    return achados


def no_ar(publicado):
    return {p.relative_to(publicado).as_posix() for p in (publicado / "dados").rglob("*") if p.is_file()} - INTERNOS


def test_o_que_foi_prometido_continua_no_lugar_com_o_mesmo_tipo(publicado):
    assert CHAVES.keys() == CONTRATO.keys()
    for prometido, colunas in CONTRATO.items():
        for caminho in concretos(publicado, prometido):
            assert colunas.items() <= esquema(publicado, caminho).items(), caminho
            tabela = pq.read_table(publicado / caminho)
            assert tabela.group_by(CHAVES[prometido]).aggregate([]).num_rows == tabela.num_rows, f"{caminho}: chave repetida"
    for caminho in (FICHA, *DA_CONSULTA, *FICHAS_PPM):
        ficha, parquet = json.loads((publicado / caminho).read_text(encoding="utf-8")), caminho.replace(".json", ".parquet")
        if caminho in FICHAS_PPM:
            parquet = FICHAS_PPM[caminho]
            assert ficha["arquivo"] == parquet
        dados = (publicado / parquet).read_bytes()
        assert CAMPOS_DA_FICHA <= set(ficha) and set(ficha["colunas"]) == set(esquema(publicado, parquet)), caminho
        assert (ficha["parquet_bytes"], ficha["parquet_sha256"]) == (len(dados), rede.sha256(dados)), caminho


def test_a_ficha_das_escolas_aponta_para_o_parquet_de_cada_ano(publicado, secao):
    ficha = json.loads((publicado / FICHA_ESCOLAS).read_text(encoding="utf-8"))
    por_ano = {re.search(r"ano=(\d{4})/", c)[1]: c for c in concretos(publicado, "dados/educacao/ano=AAAA/censo_mun_rede.parquet")}
    assert {ano: item["arquivo"] for ano, item in ficha["anos"].items()} == por_ano
    assert (ficha["metrica"], ficha["coluna"], ficha["filtro"]) == ("escolas_municipais", "escolas", {"rede": "municipal"})
    # A ficha não entra na lista da base isolada, e não ganha Parquet próprio.
    assert not any("escolas_municipais" in c for c in no_ar(publicado) - {FICHA_ESCOLAS})
    assert "escolas_municipais" not in (publicado / "dados/educacao/educacao.json").read_text(encoding="utf-8")

    descritos = set(re.findall(r"`(\w+)`", re.search(r"^\*\*Cada ano da ficha das escolas\*\*: (.*)$", secao, re.M)[1]))
    for ano, item in ficha["anos"].items():
        dados, linhas = (publicado / item["arquivo"]).read_bytes(), pq.read_table(publicado / item["arquivo"]).to_pylist()
        assert (item["parquet_bytes"], item["parquet_sha256"], item["linhas"]) == (len(dados), rede.sha256(dados), len(linhas)), ano
        assert {l["ano"] for l in linhas} == {int(ano)} and set(ficha["colunas"]) <= set(esquema(publicado, item["arquivo"])), ano
        municipais = [l["escolas"] for l in linhas if l["rede"] == "municipal" and l["codigo"] not in item["fora_da_dtb"]]
        assert (item["municipios_com_valor"], item["zeros"]) == (len(municipais), municipais.count(0)), ano
        # As duas datas só existem no ano em que a versão as guardou.
        assert set(item) <= descritos and descritos - set(item) <= {"coletado_em", "valores_desde"}, ano
    campos = re.search(r"^\*\*`escolas_municipais_por_ano\.json`\*\*: (.*)$", secao, re.M)[1]
    assert set(re.findall(r"`(\w+)`", campos)) == set(ficha)


def test_a_ficha_do_recorte_presidencial_identifica_os_arquivos(publicado, secao):
    ficha = json.loads((publicado / FICHA_TSE).read_text(encoding="utf-8"))
    campos = re.search(r"^\*\*`comparecimento_presidente\.json`\*\* inclui (.*)$", secao, re.M)[1]
    assert set(re.findall(r"`(\w+)`", campos)) == set(ficha)
    assert ficha["filtro"] == {"cargo": "presidente", "turno": 1} and set(ficha["anos"]) == {"2022", "2026"}
    parquet = FICHA_TSE.replace(".json", ".parquet")
    assert ficha["arquivo"] == parquet and set(ficha["colunas"]) == set(esquema(publicado, parquet))
    dados = (publicado / parquet).read_bytes()
    assert (ficha["parquet_bytes"], ficha["parquet_sha256"]) == (len(dados), rede.sha256(dados))
    for campo, caminho in (("resumo", "dados/tse/tse.json"), ("votacao", "dados/tse/votacao.parquet")):
        assert ficha[campo]["arquivo"] == caminho and ficha[campo]["sha256"] == rede.sha256((publicado / caminho).read_bytes())


def test_a_ficha_de_cada_base_lista_os_arquivos_que_estao_no_ar(publicado):
    listados = set()
    for ficha in FICHAS:
        pasta = ficha.rsplit("/", 1)[0]
        for nome, item in json.loads((publicado / ficha).read_text(encoding="utf-8"))["arquivos"].items():
            dados = (publicado / pasta / nome).read_bytes()
            assert (item["linhas"], item["bytes"], item["sha256"]) == (pq.read_metadata(publicado / pasta / nome).num_rows, len(dados), rede.sha256(dados)), nome
            listados.add(f"{pasta}/{nome}")
    assert listados == {n for n in no_ar(publicado) if n.endswith(".parquet") and not n.startswith(("dados/ibge/", "dados/consulta/"))}


def test_ausencia_e_nula_e_nunca_zero(publicado):
    for caminho, coluna in (("dados/ibge/populacao.parquet", "populacao_censo_2022"), ("dados/ibge/populacao_por_ano.parquet", "populacao"),
                            ("dados/consulta/pib_por_ano.parquet", "pib_reais"), ("dados/consulta/pib_per_capita_por_ano.parquet", "pib_per_capita_reais")):
        valores = pq.read_table(publicado / caminho)[coluna].to_pylist()
        assert None in valores and 0 not in valores, caminho
    # Na agropecuária, a linha sem número diz por quê, e a que tem número não leva sinal.
    linhas = [l for c in ("dados/agropecuaria/pam/PRODUTO.parquet", "dados/agropecuaria/ppm/REBANHO.parquet")
              for caminho in concretos(publicado, c) for l in pq.read_table(publicado / caminho).to_pylist()]
    valores = lambda l: [v for c, v in l.items() if c in ("area_plantada_ha", "area_colhida_ha", "quantidade_t", "valor_mil_reais", "cabecas")]
    assert any(l["sinal"] for l in linhas) and all((l["sinal"] is not None) == (None in valores(l)) for l in linhas)

    # Nas finanças municipais, só quem tem declaração tem valor, e a situação dos outros diz por quê.
    for caminho in DO_SICONFI:
        linhas = pq.read_table(publicado / caminho).to_pylist()
        reais = [c for c in CONTRATO[caminho] if c.endswith("_reais")]
        assert {l["situacao"] == "com_dado" for l in linhas} == {True, False}, caminho
        assert all(all((l[c] is not None) == (l["situacao"] == "com_dado") for c in reais) for l in linhas), caminho


def test_a_licenca_acompanha_as_financas_e_so_elas(publicado, secao):
    regras = siconfi.carregar_regras()
    assert sorted(c for c in no_ar(publicado) if c.startswith("dados/siconfi/")) == sorted([*DO_SICONFI, LICENCA, "dados/siconfi/siconfi.json"]) and len(DO_SICONFI) == 6
    assert (publicado / LICENCA).read_text(encoding="utf-8") == siconfi.texto_da_licenca(regras)
    assert json.loads((publicado / "dados/siconfi/siconfi.json").read_text(encoding="utf-8"))["base"]["licenca"]["id"] == "ODbL-1.0"
    com_aviso = {c for c in CONTRATO for caminho in concretos(publicado, c) if (pq.read_schema(publicado / caminho).metadata or {}).get(b"licenca") == b"ODbL-1.0"}
    assert com_aviso == set(DO_SICONFI)
    assert "A licença de `dados/siconfi/` é a [ODbL-1.0]" in secao


def test_a_documentacao_descreve_exatamente_as_colunas_gravadas(publicado, secao):
    campos_cnes = re.search(r"^\*\*`estabelecimentos\.json`\*\*: (.*)$", secao, re.M)[1]
    assert set(re.findall(r"`(\w+)`", campos_cnes)) == set(json.loads((publicado / FICHA_CNES).read_text(encoding="utf-8")))
    for prometido in CONTRATO:
        nome = re.sub(r"_[0-9]{4}\.parquet$", "_AAAA.parquet", prometido.rsplit("/", 1)[1])
        tabela = re.search(rf"\*\*`{re.escape(nome)}`\*\*\n\n(.*?)\n\n", secao, re.S)[1]
        linhas = re.findall(r"^\| `(\w+)` \| (\w+) \|", tabela, re.M)
        descritas = {c.replace("ESTAGIO", e): tipo for c, tipo in linhas for e in (nomes(secao, "ESTAGIO") if "ESTAGIO" in c else [""])}
        for caminho in concretos(publicado, prometido):
            assert descritas == esquema(publicado, caminho), caminho
    campos = re.search(r"\*\*`populacao_por_ano\.json`\*\*: (.*)", secao)[1]
    ficha = json.loads((publicado / FICHA).read_text(encoding="utf-8"))
    assert set(re.findall(r"`(\w+)`", campos)) == set(ficha)
    for caminho in DA_CONSULTA:
        campos_pib = set(ficha) | {"ressalvas"}
        da_serie = json.loads((publicado / caminho).read_text(encoding="utf-8"))
        if caminho == "dados/consulta/pib_per_capita_por_ano.json":
            campos_pib.add("referencias")
            assert set(da_serie["referencias"]) == {"edicao", "metodo", "unidade", "ufs", "anos"}
            assert da_serie["referencias"]["anos"].keys() == da_serie["anos"].keys()
        assert set(da_serie) == campos_pib, caminho
    assert ("**`pib_por_ano.json`** e **`pib_per_capita_por_ano.json`** têm os mesmos campos de `populacao_por_ano.json`, mais `ressalvas`. "
            "Só `pib_per_capita_por_ano.json` inclui também `referencias`.") in secao
    # Os valores de cargo que o texto lista são os do catálogo.
    cargos = re.search(r"^\| `cargo` \| string \| (`presidente`.*?)\. ", secao, re.M)[1]
    assert set(re.findall(r"`(\w+)`", cargos)) == set(tse.carregar_regras()["cargos"])
    # E os de estágio e de situação, os que o Siconfi grava.
    assert nomes(secao, "ESTAGIO") == list(ESTAGIOS) == list(siconfi.carregar_regras()["estagios"])
    situacoes = re.search(r"^\| `situacao` \| string \| (`com_dado`.*?)\. ", secao, re.M)[1]
    assert set(re.findall(r"`(\w+)`", situacoes)) == site_siconfi.SITUACOES


def test_a_lista_de_caminhos_e_a_dos_arquivos_que_o_site_publica(publicado, secao):
    """Base desligada não está na lista; a que for ligada reprova este teste até entrar nela."""
    tabelas = agropecuaria.carregar_regras()["tabelas"]
    valores = {"PRODUTO": nomes(secao, "PRODUTO"), "REBANHO": nomes(secao, "REBANHO"), "AAAA": sorted({n.split("ano=")[1][:4] for n in no_ar(publicado) if "ano=" in n})}
    assert valores["PRODUTO"] == list(tabelas["pam"]["categorias"]) and valores["REBANHO"] == list(tabelas["ppm"]["categorias"])
    documentados = re.findall(r"^\| `(dados/[^`]+)` \|", secao, re.M)
    assert set(documentados) == {*CONTRATO, FICHA, *DA_CONSULTA, *FICHAS_PPM, FICHA_ESCOLAS, FICHA_CNES, FICHA_TSE, *FICHAS, LICENCA} and len(documentados) == len(set(documentados))
    expandidos = set()
    for caminho in documentados:
        marca = next((m for m in valores if m in caminho), None)
        expandidos |= {caminho.replace(marca, v) for v in valores[marca]} if marca else {caminho}
    assert expandidos == no_ar(publicado)


def test_o_readme_lista_a_populacao_arquivo_por_arquivo_e_as_sete_bases_pela_ficha(publicado, secao):
    leiame = (RAIZ / "README.md").read_text(encoding="utf-8")
    da_populacao = {c for c in no_ar(publicado) if c.startswith("dados/ibge/")}
    assert dict(re.findall(r"^\| \[`(dados/[^`]+)`\]\((\S+)\) \|", leiame, re.M)) == {c: projeto.SITE + c for c in da_populacao}
    assert dict(re.findall(r"^\| [^|\[]+ \| \[`(dados/[^`]+)`\]\((\S+)\) \|", leiame, re.M)) == {c: projeto.SITE + c for c in FICHAS}
    for texto in (secao, leiame):
        assert "publicacao: {site: false}" in texto
    for desligada in ("dados/sih", "dados/caged", "dados/sinisa", "dados/sinesp", "dados/inpe"):
        assert desligada not in secao and desligada not in leiame
    # As colunas do README são as mesmas, na mesma ordem.
    for caminho in (c for c in CONTRATO if c in da_populacao):
        linha = next(l for l in leiame.splitlines() if l.startswith(f"| [`{caminho}`]"))
        assert re.findall(r"`(\w+)`", linha.rsplit("|", 2)[1]) == list(esquema(publicado, caminho)), caminho
