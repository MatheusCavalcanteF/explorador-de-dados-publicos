"""CNES (pipeline/cnes.py): catálogo, medição da fonte, código de 6 para 7 dígitos, estoque por competência, contrato, privacidade,
cache e arquivos.

A origem é montada aqui, no formato dos arquivos do OpenDataSUS, com estabelecimentos e nomes inventados. Sem rede e sem
requirements-sih.txt.
"""
import ast
import copy
import csv
import ftplib
import hashlib
import io
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pyarrow.parquet as pq
import pytest
import yaml
from conftest import catalogo_com_chave, resposta

from pipeline import catalogo, cnes, dtb, rede
from pipeline.contrato import ErroDeContrato

RAIZ = Path(__file__).resolve().parent.parent
REAIS = cnes.carregar_regras()
MEDIDO = json.loads((RAIZ / "docs" / "medicoes" / "resultados" / "cnes.json").read_text(encoding="utf-8"))
AGORA = datetime(2026, 12, 25, 6, 0, tzinfo=timezone.utc)
SANTOS, BRASILIA, BOA, SEM_ATIVO = "3548500", "5300108", "5101837", "3117207"
# Um município por UF, para nenhuma faltar, mais os quatro que os testes olham. Boa Esperança não tem leito.
MUNICIPIOS = {f"{uf}00203": sigla for uf, (sigla, _) in dtb.UFS.items() if sigla != "DF"} | {SANTOS: "SP", BRASILIA: "DF", BOA: "MT", SEM_ATIVO: "MG"}
SIGLAS = {uf: sigla for uf, (sigla, _) in dtb.UFS.items()}
UTIS = ("ADULTO", "PEDIATRICO", "NEONATAL", "QUEIMADO", "CORONARIANA")
# Nome, telefone e e-mail inventados: não podem aparecer em arquivo, resumo nem mensagem de erro.
PESSOAIS = ("FULANA DE TAL", "(13) 99999-0000", "fulana@exemplo.com")


def regras_de_teste():
    """As do catálogo, com as faixas do tamanho deste Brasil."""
    r = copy.deepcopy(REAIS)
    r["tabelas"]["leitos"] |= {"faixas": {"leitos_existentes": [500, 5000], "municipios": [20, 40]}, "variacao_mensal_maxima_pct": 5}
    r["tabelas"]["estabelecimentos"] |= {"faixas": {"estabelecimentos": [30, 500]}, "maximo_sem_tipo": 1, "maximo_municipios_sem_ativo": 1}
    cnes.validar(r)
    return r


REGRAS = regras_de_teste()


def unidade(competencia, codigo, registro, existentes=20, sus=10, uti=0, uti_sus=0, **mudar):
    """Uma linha do arquivo de leitos: uma unidade numa competência."""
    l = dict.fromkeys(REAIS["coleta"]["leitos"]["colunas"], "")
    l |= {c: "0" for c in l if c.startswith("UTI_")}
    l |= {"COMP": str(competencia), "UF": SIGLAS[codigo[:2]], "CO_IBGE": codigo[:6], "MUNICIPIO": "Município", "CNES": registro, "NOME_ESTABELECIMENTO": PESSOAIS[0],
          "NU_TELEFONE": PESSOAIS[1], "NO_EMAIL": PESSOAIS[2], "CO_TIPO_UNIDADE": "05", "DS_TIPO_UNIDADE": "HOSPITAL GERAL", "NATUREZA_JURIDICA": "1244",
          "LEITOS_EXISTENTES": str(existentes), "LEITOS_SUS": str(sus), "UTI_TOTAL_EXIST": str(uti), "UTI_TOTAL_SUS": str(uti_sus),
          "UTI_ADULTO_EXIST": str(uti), "UTI_ADULTO_SUS": str(uti_sus)}
    return l | mudar


def leitos_da_origem(ate=11):
    """{ano: linhas}. Santos ganha um leito por mês: cada competência tem um número só dela. A segunda unidade abre em 2026."""
    saida = {}
    for ano, meses in ((2025, range(1, 13)), (2026, range(1, ate + 1))):
        linhas = []
        for mes in meses:
            competencia, n = ano * 100 + mes, (ano - 2025) * 12 + mes
            for i, codigo in enumerate(c for c in MUNICIPIOS if c not in (SANTOS, BOA, SEM_ATIVO)):
                linhas.append(unidade(competencia, codigo, f"01{i:05d}"))
            linhas.append(unidade(competencia, SANTOS, "0000019", 100 + n, 50 + n, 12, 5, UTI_ADULTO_EXIST="8", UTI_NEONATAL_EXIST="4"))
            if ano == 2026:
                linhas.append(unidade(competencia, SANTOS, "9000019", 7, 7, CO_TIPO_UNIDADE="21", DS_TIPO_UNIDADE="PRONTO SOCORRO ESPECIALIZADO"))
        saida[ano] = linhas
    return saida


def estabelecimento(registro, codigo, tipo="2", natureza="1244", motivo="", **mudar):
    """Uma linha do cadastro. O CNES e o tipo vêm sem os zeros da esquerda, como na origem."""
    l = dict.fromkeys(REAIS["coleta"]["estabelecimentos"]["colunas"], "")
    return l | {"CO_CNES": str(registro), "CO_UF": codigo[:2], "CO_IBGE": codigo[:6], "NO_RAZAO_SOCIAL": PESSOAIS[0], "NO_FANTASIA": PESSOAIS[0], "NU_TELEFONE": PESSOAIS[1],
                "NO_EMAIL": PESSOAIS[2], "TP_UNIDADE": tipo, "CO_NATUREZA_JUR": natureza, "CO_MOTIVO_DESAB": motivo} | mudar


def cadastro_da_origem():
    linhas = [estabelecimento(100 + i, c) for i, c in enumerate(MUNICIPIOS) if c != SEM_ATIVO]
    linhas += [estabelecimento(19, SANTOS, "5"), estabelecimento(9000019, SANTOS, "21"), estabelecimento(27, SANTOS, "73"), estabelecimento(35, SANTOS, "70"),
               estabelecimento(43, SANTOS, "1"), estabelecimento(51, SANTOS, "36"), estabelecimento(60, SANTOS, ""),
               # Consultório de pessoa física: conta no total, e em mais nada.
               estabelecimento(78, SANTOS, "22", "4000"),
               # Desativados: nenhum conta, nem o de uma região administrativa do DF, com código que não está na DTB.
               estabelecimento(86, SANTOS, "5", motivo="08"), estabelecimento(94, SEM_ATIVO, motivo="08"), estabelecimento(7, "5301807", "22", "4000", "04")]
    return linhas


def zipar(linhas, colunas, membro, extra=None):
    texto = io.StringIO(newline="")
    escritor = csv.writer(texto, delimiter=";", lineterminator="\r\n")
    escritor.writerow(colunas)
    escritor.writerows([l.get(c, "") for c in colunas] for l in linhas)
    corpo = io.BytesIO()
    with zipfile.ZipFile(corpo, "w", zipfile.ZIP_DEFLATED) as z:
        for nome, dados in {membro: texto.getvalue().encode("latin-1"), **(extra or {})}.items():
            z.writestr(zipfile.ZipInfo(nome, (2026, 12, 24, 2, 42, 26)), dados)
    return corpo.getvalue()


class Origem:
    """O S3 do OpenDataSUS, falso: {caminho: (corpo, Last-Modified)}. O que não existe responde 403, como lá."""

    def __init__(self, leitos=None, cadastro=None, colunas_de_leitos=None, colunas_do_cadastro=None, **mais):
        coleta, leitos = REAIS["coleta"], leitos or leitos_da_origem()
        self.arquivos = {coleta["leitos"]["arquivo"].format(ano=ano): (zipar(l, colunas_de_leitos or coleta["leitos"]["colunas"], f"Leitos_{ano}.csv"), "Mon, 21 Dec 2026 02:32:06 GMT")
                         for ano, l in leitos.items()}
        self.arquivos["CNES/cnes_estabelecimentos_csv.zip"] = (zipar(cadastro_da_origem() if cadastro is None else cadastro, colunas_do_cadastro or coleta["estabelecimentos"]["colunas"],
                                                                     "cnes_estabelecimentos.csv"), "Thu, 24 Dec 2026 02:30:00 GMT")
        self.arquivos |= mais.get("trocar", {})
        self.pedidos = []

    def __call__(self, url, metodo="GET", **opcoes):
        self.pedidos.append((metodo, url.removeprefix(cnes.S3)))
        assert metodo == "HEAD" or opcoes == {"tempo": 300, "descomprimir": False}
        achado = self.arquivos.get(url.removeprefix(cnes.S3))
        if achado is None:
            return resposta(b"<Error><Code>AccessDenied</Code></Error>", status=403)
        corpo, data = achado
        cabecalhos = {"Content-Length": str(len(corpo)), "ETag": f'"{hashlib.md5(corpo).hexdigest()}"'} | ({"Last-Modified": data} if data is not None else {})
        return resposta(b"" if metodo == "HEAD" else corpo, cabecalhos=cabecalhos)

    def baixados(self):
        return [c for m, c in self.pedidos if m == "GET"]


def coletar(tmp_path, origem=None, nome="cnes", regras=REGRAS, municipios=MUNICIPIOS, **opcoes):
    return cnes.coletar(municipios, tmp_path / nome, regras=regras, pedir=origem or Origem(), agora=AGORA, **opcoes)


def ler(tmp_path, arquivo, nome="cnes"):
    return pq.read_table(tmp_path / nome / arquivo).to_pylist()


def leitos_de(tmp_path, codigo, nome="cnes"):
    """{competência: linha} do Parquet de leitos."""
    return {l["competencia"]: l for l in ler(tmp_path, "leitos.parquet", nome) if l["codigo"] == codigo}


def arquivos(pasta):
    return {p.relative_to(pasta).as_posix(): p.read_bytes() for p in sorted(pasta.rglob("*")) if p.is_file()}


# --- Catálogo -------------------------------------------------------------------------------------------------


def test_catalogo_manda_publicar_fica_fora_do_geral_e_sem_supressao_com_o_motivo():
    assert REAIS["publicacao"] == {"site": True} and cnes.publicar_no_site(REAIS) is True
    geral = (RAIZ / "catalogo" / "catalogo.yaml").read_text(encoding="utf-8")
    assert "cnes.yaml" not in geral and cnes.BASE not in geral and not [b for b in catalogo.carregar()["bases"] if "cnes" in b]
    # Desligado, não é base isolada, e o Publicar pula a coleta (test_cnes_isolada.py).
    assert list(cnes.isolada(REAIS)) == [cnes.BASE] and cnes.isolada(REAIS | {"publicacao": {"site": False}}) == {}
    supressao = REAIS["base"]["supressao"]
    assert supressao["aplica"] is False and "pessoa física" in supressao["motivo"] and "não de pessoas" in supressao["motivo"]


def test_catalogo_diz_o_que_a_medicao_da_fonte_real_achou():
    leitos, cadastro, coleta = REAIS["tabelas"]["leitos"], REAIS["tabelas"]["estabelecimentos"], REAIS["coleta"]
    for ano, arquivo in MEDIDO["arquivos_de_leitos"].items():
        assert arquivo["colunas"] == coleta["leitos"]["colunas"] and arquivo["linhas_com_outra_largura"] == 0
        assert arquivo["url"] == cnes.S3 + coleta["leitos"]["arquivo"].format(ano=ano) and arquivo["membro"] == coleta["leitos"]["membro"].format(ano=ano)
        assert (arquivo["codificacao"], arquivo["separador"]) == (coleta["codificacao"], coleta["separador"])
    do_cadastro = MEDIDO["arquivo_do_cadastro"]
    assert do_cadastro["colunas"] == coleta["estabelecimentos"]["colunas"] and do_cadastro["url"] == cnes.S3 + coleta["estabelecimentos"]["arquivo"]
    assert {c["license_id"] for c in MEDIDO["catalogo_opendatasus"].values()} == {REAIS["base"]["licenca"]["id"]} == {"cc-by"}
    # As competências: o ano fechado vai até dezembro, e a mínima do aberto é a última medida.
    meses, estoque = MEDIDO["leitos"]["competencias"], REAIS["estoque"]["leitos"]
    assert list(meses) == [str(a * 100 + m) for a, n in ((2025, 12), (2026, 11)) for m in range(1, n + 1)]
    assert estoque == {"fechados": {2025: 202512}, "aberto": {"ano": 2026, "minima": int(max(meses))}}
    # As faixas e a trava deixam passar todos os meses medidos, com folga.
    for m in meses.values():
        for medido, faixa in ((m["LEITOS_EXISTENTES"], leitos["faixas"]["leitos_existentes"]), (m["municipios"], leitos["faixas"]["municipios"])):
            assert faixa[0] < medido < faixa[1]
        assert m["ufs"] == 27 and m["cnes_repetidos"] == 0
        assert m["variacao_dos_leitos_pct"] is None or abs(m["variacao_dos_leitos_pct"]) * 4 < leitos["variacao_mensal_maxima_pct"]
    assert set(MEDIDO["leitos"]["regras"].values()) == {0} and sorted(MEDIDO["leitos"]["tipos"]) == leitos["tipos"]
    # Os códigos: nenhum de leito fora da DTB, e no cadastro só os de registros desativados.
    assert MEDIDO["leitos"]["codigos"]["fora_da_dtb"] == {} and MEDIDO["cadastro"]["codigos"]["ativos_fora_da_dtb"] == {}
    assert all(c.startswith("53") for c in MEDIDO["cadastro"]["codigos"]["fora_da_dtb"])
    # O cadastro: os tipos, os grupos sem pessoa física e o que o texto da supressão diz.
    medido = MEDIDO["cadastro"]
    assert set(medido["tipos_dos_ativos"]) - {""} <= set(REAIS["tipos"]) and MEDIDO["api"]["tipos_de_unidade"].items() <= REAIS["tipos"].items()
    assert set(REAIS["tipos"]) - set(MEDIDO["api"]["tipos_de_unidade"]) == {"16"}
    for nome, grupo in medido["grupos"].items():
        assert grupo["tipos"] == cadastro["metricas"][nome]["tipos"] and grupo["pessoa_fisica"] == 0
    assert set(medido["grupos"]) == set(cadastro["metricas"]) - {"estabelecimentos"} and medido["pessoa_fisica"]["municipios_com_um"] > 0
    assert cadastro["faixas"]["estabelecimentos"][0] < medido["ativos"] < cadastro["faixas"]["estabelecimentos"][1]
    assert medido["tipos_dos_ativos"][""] < cadastro["maximo_sem_tipo"] and len(medido["municipios"]["sem_ativo"]) < cadastro["maximo_municipios_sem_ativo"]


def test_medicao_confere_com_as_fontes_oficiais_e_o_texto_do_catalogo_com_ela():
    for nome, item in MEDIDO["tabnet"].items():
        if nome.startswith("leitos"):
            assert item["municipios_iguais"] == item["municipios"] and item["tabnet_internacao"] + item["tabnet_complementares"] == item["opendatasus"]
    for competencia in ("202512", "202611"):
        do_ftp = MEDIDO["ftp_datasus"][f"leitos_{competencia}"]
        assert do_ftp["unidades_no_opendatasus"] == do_ftp["com_os_mesmos_leitos"] == do_ftp["no_mesmo_municipio"] and do_ftp["hospitalares_so_no_ftp"] == 0
    texto = (RAIZ / "catalogo" / "cnes.yaml").read_text(encoding="utf-8")
    do_ftp, somar = MEDIDO["ftp_datasus"]["leitos_202611"], MEDIDO["leitos"]["somar_os_meses"]
    assert f"{do_ftp['leitos_so_no_ftp'] / do_ftp['leitos_no_ftp'] * 100:.1f}%".replace(".", ",") == "3,6%" and "3,6% dos leitos do país" in texto
    milhar = lambda n: f"{n:,}".replace(",", ".")
    for numero in (*somar.values(), MEDIDO["cadastro"]["ativos"]):
        assert milhar(numero) in texto, numero
    # Só metadados e contagens nacionais: nem e-mail, nem telefone, nem CPF, nem CNPJ.
    assert not re.search(r"@|\(\d\d\)|\d{3}\.\d{3}\.\d{3}-|\b\d{14}\b", json.dumps(MEDIDO, ensure_ascii=False))


@pytest.mark.parametrize("estragar, mensagem", [
    (lambda r: r.update(versao=2), "versão 1"),
    (lambda r: r["publicacao"].update(site="false"), "publicacao só aceita site"),
    (lambda r: r["publicacao"].update(releases=False), "publicacao só aceita site"),
    (lambda r: r["superficie"].update(pasta="../fora"), "superficie só aceita pasta"),
    (lambda r: r["superficie"].pop("maximo_bytes_por_arquivo"), "superficie só aceita pasta"),
    (lambda r: r["base"].update(id="outra"), "do id ms_cnes"),
    (lambda r: r["base"].pop("licenca"), "licenca"),
    (lambda r: r["base"]["supressao"].update(aplica=True), "aplica: false, com o motivo"),
    (lambda r: r["base"]["supressao"].update(motivo=" "), "aplica: false, com o motivo"),
    (lambda r: r["estoque"].pop("regra"), "por que os meses não se somam"),
    (lambda r: r["estoque"]["leitos"].update(fechados={2025: 202511}), "só a competência de dezembro"),
    (lambda r: r["estoque"]["leitos"].update(fechados={2025: [202511, 202512]}), "só a competência de dezembro"),
    (lambda r: r["estoque"]["leitos"].update(fechados={}), "só a competência de dezembro"),
    (lambda r: r["estoque"]["leitos"]["aberto"].update(minima=202711), "competência mínima dele"),
    (lambda r: r["estoque"]["leitos"]["aberto"].update(minima=202613), "competência mínima dele"),
    (lambda r: r["estoque"]["leitos"]["aberto"].update(ano=2027, minima=202701), "anos seguidos"),
    (lambda r: r["coleta"].update(origem="https://exemplo.org/"), "coleta: origem"),
    (lambda r: r["coleta"]["leitos"]["colunas"].append("COMP"), "colunas sem repetição"),
    (lambda r: r["tipos"].update({5: "HOSPITAL"}), "código de 2 dígitos entre aspas"),
    (lambda r: r["tabelas"].pop("estabelecimentos"), "tabelas: leitos e estabelecimentos"),
    (lambda r: r["tabelas"]["leitos"].update(chave=["codigo"]), "leitos: arquivo .parquet e chave"),
    (lambda r: r["tabelas"]["leitos"]["metricas"]["leitos_sus"].update(coluna="LEITOS"), "leitos_sus: coluna que não está"),
    (lambda r: r["tabelas"]["leitos"]["metricas"]["leitos_sus"].update(parte_de="leitos"), "leitos_sus: parte_de"),
    (lambda r: r["tabelas"]["leitos"]["metricas"]["leitos_sus"].pop("coluna"), "leitos: a coluna de cada métrica"),
    (lambda r: r["tabelas"]["leitos"]["somas"][0].update(total="UTI"), "leitos.somas"),
    (lambda r: r["tabelas"]["leitos"].update(nao_passa_de=[["leitos_uti_sus", "LEITOS_SUS"]]), "leitos.nao_passa_de"),
    (lambda r: r["tabelas"]["leitos"].update(nao_passa_de=[["leitos_uti_sus"]]), "leitos.nao_passa_de"),
    (lambda r: r["tabelas"]["leitos"].update(nao_passa_de=None), "leitos.nao_passa_de"),
    (lambda r: r["tabelas"]["leitos"]["faixas"].update(leitos_existentes=[600000, 450000]), "faixas, com mínimo e máximo"),
    (lambda r: r["tabelas"]["leitos"]["faixas"].pop("municipios"), "faixas: leitos_existentes e municipios"),
    (lambda r: r["tabelas"]["leitos"].update(variacao_mensal_maxima_pct=50), "variacao_mensal_maxima_pct: até 5"),
    (lambda r: r["tabelas"]["leitos"].update(tipos=["99"]), "leitos.tipos"),
    # O recorte que contaria pessoas, e o que contaria duas vezes.
    (lambda r: r["tabelas"]["estabelecimentos"]["metricas"].update(consultorios={"rotulo": "x", "unidade": "x", "tipos": ["22"], "parte_de": "estabelecimentos"}), "consultório isolado"),
    (lambda r: r["tabelas"]["estabelecimentos"]["metricas"]["caps"].update(tipos=["73"]), "um tipo em dois grupos"),
    (lambda r: r["tabelas"]["estabelecimentos"]["metricas"]["caps"].pop("parte_de"), "é parte do total"),
    (lambda r: r["tabelas"]["estabelecimentos"]["metricas"]["caps"].update(tipos=["99"]), "caps: tipo que não está em tipos"),
    (lambda r: r["tabelas"]["estabelecimentos"].pop("maximo_sem_tipo"), "maximo_sem_tipo"),
    (lambda r: r.update(ressalvas=[]), "ressalvas"),
])
def test_catalogo_que_se_contradiz_nao_valida(estragar, mensagem):
    regras = copy.deepcopy(REAIS)
    estragar(regras)
    with pytest.raises(cnes.ErroDeRegras, match=mensagem):
        cnes.validar(regras)


def test_so_precisa_do_que_esta_em_requirements():
    importados = set()
    for no in ast.walk(ast.parse((RAIZ / "pipeline" / "cnes.py").read_text(encoding="utf-8"))):
        if isinstance(no, ast.Import):
            importados |= {a.name.split(".")[0] for a in no.names}
        elif isinstance(no, ast.ImportFrom) and not no.level:
            importados.add(no.module.split(".")[0])
        elif isinstance(no, ast.ImportFrom):
            assert not {a.name for a in no.names} & {"dbf_reader", "supressao", "deducao", "deducao_lp"} and "sih" not in (no.module or "")
    assert importados - set(sys.stdlib_module_names) == {"pyarrow", "yaml"}


# --- De 6 para 7 dígitos --------------------------------------------------------------------------------------


def test_codigo_de_6_digitos_vira_o_de_7_da_dtb_como_texto(tmp_path):
    coletar(tmp_path)
    for arquivo in ("leitos.parquet", "estabelecimentos.parquet"):
        tabela = pq.read_table(tmp_path / "cnes" / arquivo)
        assert str(tabela.schema.field("codigo").type) == "string" and set(tabela["codigo"].to_pylist()) == set(MUNICIPIOS)
    # O Distrito Federal é um município só, e a região administrativa, que só tem registro desativado, não vira outro.
    assert leitos_de(tmp_path, BRASILIA)[202611]["leitos_existentes"] == 20


def test_correspondencia_exige_prefixo_unico_e_7_digitos():
    assert cnes.correspondencia({SANTOS: "SP", BRASILIA: "DF"}) == {"354850": SANTOS, "530010": BRASILIA}
    for ruim in ({SANTOS: "SP", "3548501": "SP"}, {"354850": "SP"}):
        with pytest.raises(ErroDeContrato, match="fora de 7 dígitos, ou dois com os mesmos 6 primeiros"):
            cnes.correspondencia(ruim)


def test_a_dtb_medida_tem_os_5571_prefixos_unicos_e_nenhum_codigo_de_leito_sobra():
    assert MEDIDO["municipios_da_dtb"] == 5571 and MEDIDO["leitos"]["codigos"]["larguras"] == {"6": MEDIDO["leitos"]["codigos"]["distintos"]}
    assert MEDIDO["leitos"]["codigos"]["do_distrito_federal"] == ["530010"] and MEDIDO["cadastro"]["municipios"]["boa_esperanca_do_norte"] > 0


# --- Estoque --------------------------------------------------------------------------------------------------


def test_sai_dezembro_do_ano_fechado_e_a_ultima_competencia_do_aberto_sem_somar_nada(tmp_path):
    resumo = coletar(tmp_path)
    santos = leitos_de(tmp_path, SANTOS)
    # Em dezembro de 2025, 100 + 12; em novembro de 2026, 100 + 23, mais os 7 da unidade que abriu. Nenhuma soma de meses.
    assert santos == {202512: {"codigo": SANTOS, "competencia": 202512, "unidades_com_leito": 1, "leitos_existentes": 112, "leitos_sus": 62, "leitos_uti": 12, "leitos_uti_sus": 5},
                      202611: {"codigo": SANTOS, "competencia": 202611, "unidades_com_leito": 2, "leitos_existentes": 130, "leitos_sus": 80, "leitos_uti": 12, "leitos_uti_sus": 5}}
    linhas = ler(tmp_path, "leitos.parquet")
    chaves = [(l["competencia"], l["codigo"]) for l in linhas]
    assert chaves == sorted(set(chaves)) and len(chaves) == 2 * len(MUNICIPIOS) and {c for c, _ in chaves} == {202512, 202611}
    # O resumo diz por que cada competência saiu, e os outros meses ficam só como conferência, um por um.
    competencias = resumo["leitos"]["competencias"]
    assert {c: i["porque"] for c, i in competencias.items()} == {"202512": "dezembro do ano fechado", "202611": "última do ano aberto"}
    outros = len(MUNICIPIOS) - 3
    assert competencias["202611"]["brasil"] == {"unidades_com_leito": outros + 2, "leitos_existentes": 20 * outros + 130, "leitos_sus": 10 * outros + 80, "leitos_uti": 12, "leitos_uti_sus": 5}
    assert len(resumo["leitos"]["conferidas"]) == 23 and resumo["leitos"]["conferidas"]["202501"] == 20 * outros + 101
    assert "não se somam" in resumo["estoque"] and not re.search(r'"(total_do_ano|soma)', json.dumps(resumo))


def test_competencia_nova_entra_sozinha_e_toma_o_lugar_da_anterior(tmp_path):
    resumo = coletar(tmp_path, Origem(leitos_da_origem(ate=12)))
    assert list(resumo["leitos"]["competencias"]) == ["202512", "202612"] and leitos_de(tmp_path, SANTOS)[202612]["leitos_existentes"] == 100 + 24 + 7


def test_municipio_sem_unidade_na_lista_tem_zero(tmp_path):
    resumo = coletar(tmp_path)
    for linha in leitos_de(tmp_path, BOA).values():
        assert {v for c, v in linha.items() if c not in ("codigo", "competencia")} == {0}
    assert resumo["leitos"]["competencias"]["202611"]["municipios_sem_leito"] == 2


def sem(competencia):
    return lambda o: o.update({competencia // 100: [l for l in o[competencia // 100] if l["COMP"] != str(competencia)]})


@pytest.mark.parametrize("mexer, mensagem", [
    (sem(202512), r"ano fechado sem os doze meses.*2025: \[202501, "),
    (sem(202506), "ano fechado sem os doze meses"),
    (sem(202605), r"falta um mês no meio do ano aberto.*2026: "),
    (sem(202611), r"a última competência é anterior a 202611, que a origem já teve.*2026: \[202610\]"),
    (lambda o: o.update({2026: []}), "a última competência é anterior a 202611"),
    (lambda o: o.update({2026: [l for l in o[2026] if not (l["COMP"] == "202607" and l["UF"] == "RR")]}), r"UF sem nenhuma unidade.*202607: \['RR'\]"),
    (lambda o: [l.update(LEITOS_EXISTENTES="165") for l in o[2026] if l["COMP"] == "202604" and l["CNES"] == "0000019"], "muda mais de 5% de um mês para o outro.*202604"),
    (lambda o: [l.update(LEITOS_EXISTENTES="900") for a in o for l in o[a]], "leitos_existentes no país fora de 500 a 5000"),
])
def test_serie_com_mes_faltando_ou_incompleta_para(tmp_path, mexer, mensagem):
    leitos = leitos_da_origem()
    mexer(leitos)
    with pytest.raises(ErroDeContrato, match=f"CNES: a série de leitos não passa no contrato.*{mensagem}"):
        coletar(tmp_path, Origem(leitos))
    assert not (tmp_path / "cnes").exists()


def test_a_trava_deixa_passar_o_que_muda_menos_e_compara_dezembro_com_janeiro_do_arquivo_seguinte(tmp_path):
    leitos = leitos_da_origem()
    for l in leitos[2026]:
        if (l["COMP"], l["CNES"]) == ("202604", "0000019"):
            l["LEITOS_EXISTENTES"] = "135"                 # 20 a mais em cerca de 670: 3%
    coletar(tmp_path, Origem(leitos), nome="passa")
    for l in leitos[2026]:
        l["LEITOS_EXISTENTES"] = str(int(l["LEITOS_EXISTENTES"]) * 2)
    with pytest.raises(ErroDeContrato, match=r"de um mês para o outro: 1 \(por exemplo, 202601: "):
        coletar(tmp_path, Origem(leitos))


def test_arquivo_do_ano_seguinte_para_antes_de_baixar_qualquer_coisa(tmp_path):
    origem = Origem(trocar={"Leitos_SUS/Leitos_csv_2027.zip": (b"x", "Fri, 29 Jan 2027 16:49:55 GMT")})
    with pytest.raises(ErroDeContrato, match="já tem o arquivo de leitos de 2027 .*passe 2026 para os anos fechados"):
        coletar(tmp_path, origem)
    assert origem.pedidos == [("HEAD", "Leitos_SUS/Leitos_csv_2027.zip")]
    with pytest.raises(ErroDeContrato, match="HTTP 429"):
        cnes.conferir_ano_novo(REGRAS, lambda url, metodo: resposta(b"", status=429))


# --- Contrato dos leitos --------------------------------------------------------------------------------------


@pytest.mark.parametrize("mudar, mensagem", [
    ({"COMP": "202713"}, "competência que não é um mês de 2026: 1 .*'202713'"),
    ({"COMP": "202512"}, "competência que não é um mês de 2026"),
    ({"COMP": "2026-11"}, "competência que não é um mês de 2026"),
    ({"CO_IBGE": "354851"}, "município que não está na DTB: 1 .*'354851'"),
    ({"CO_IBGE": SANTOS}, "município que não está na DTB: 1 .*'3548500'"),
    ({"CO_IBGE": ""}, "município que não está na DTB"),
    ({"UF": "RJ"}, "UF diferente da do código do município: 1 .*354850 e 'RJ'"),
    ({"CNES": "19"}, "CNES fora de 7 dígitos"),
    ({"CNES": "9000019"}, "unidade repetida na mesma competência: 1 .*202611"),
    ({"CO_TIPO_UNIDADE": "62"}, "tipo de unidade que a lista não cobre: 1 .*'62'"),
    ({"MOTIVO_DESABILITACAO": "FECHADO"}, "unidade desativada na lista"),
    ({"LEITOS_EXISTENTES": "-1"}, "valor que não é inteiro sem sinal: 1 .*LEITOS_EXISTENTES"),
    ({"LEITOS_EXISTENTES": "1.0"}, "valor que não é inteiro sem sinal"),
    ({"LEITOS_EXISTENTES": "012"}, "valor que não é inteiro sem sinal"),
    ({"LEITOS_SUS": ""}, "valor que não é inteiro sem sinal: 1 .*LEITOS_SUS"),
    ({"UTI_QUEIMADO_SUS": "x"}, "valor que não é inteiro sem sinal: 1 .*UTI_QUEIMADO_SUS"),
    ({"LEITOS_SUS": "9999"}, "leitos_sus maior que leitos_existentes: 1 .*9999 e 123"),
    ({"UTI_TOTAL_EXIST": "130", "UTI_ADULTO_EXIST": "126"}, "leitos_uti maior que leitos_existentes"),
    ({"UTI_TOTAL_SUS": "13", "UTI_ADULTO_SUS": "13"}, "leitos_uti_sus maior que leitos_uti"),
    # Cabe na UTI e nos leitos existentes, e mesmo assim passa dos leitos que atendem o SUS.
    ({"LEITOS_SUS": "4"}, "leitos_uti_sus maior que leitos_sus: 1 .*5 e 4"),
    ({"UTI_ADULTO_EXIST": "9"}, "UTI_TOTAL_EXIST diferente da soma das partes"),
    ({"UTI_ADULTO_SUS": "4"}, "UTI_TOTAL_SUS diferente da soma das partes"),
    ({"LEITOS_EXISTENTES": "0", "LEITOS_SUS": "0", **{f"UTI_{p}_{s}": "0" for p in ("TOTAL", *UTIS) for s in ("EXIST", "SUS")}}, "unidade sem nenhum leito"),
])
def test_linha_de_leitos_que_nao_confere_para_sem_gravar(tmp_path, mudar, mensagem):
    leitos = leitos_da_origem()
    next(l for l in leitos[2026] if l["COMP"] == "202611" and l["CNES"] == "0000019").update(mudar)
    with pytest.raises(ErroDeContrato, match=f"CNES: leitos de 2026 não passa no contrato.*{mensagem}") as erro:
        coletar(tmp_path, Origem(leitos))
    assert not (tmp_path / "cnes").exists() and not [p for p in PESSOAIS if p in str(erro.value)]


# --- Contrato do cadastro -------------------------------------------------------------------------------------


def test_cadastro_conta_so_os_ativos_e_separa_os_grupos(tmp_path):
    resumo = coletar(tmp_path)
    linhas = {l["codigo"]: l for l in ler(tmp_path, "estabelecimentos.parquet")}
    assert list(linhas) == sorted(MUNICIPIOS)
    # 1 posto comum a todos, mais hospital, pronto-socorro, pronto atendimento, CAPS, outro posto, clínica, um sem tipo e o consultório.
    assert linhas[SANTOS] == {"codigo": SANTOS, "estabelecimentos": 9, "unidades_basicas": 2, "hospitalares": 2, "pronto_atendimento": 1, "caps": 1}
    assert linhas[SEM_ATIVO] == {"codigo": SEM_ATIVO, "estabelecimentos": 0, "unidades_basicas": 0, "hospitalares": 0, "pronto_atendimento": 0, "caps": 0}
    cadastro = resumo["estabelecimentos"]
    # 02:30 UTC de 24/12 ainda é 23/12 em Brasília.
    assert cadastro["posicao_em"] == "2026-12-23" and cadastro["municipios_sem_ativo"] == [SEM_ATIVO]
    assert {c: cadastro[c] for c in ("registros", "ativos", "ativos_sem_tipo", "desativados", "desativados_fora_da_dtb")} == {
        "registros": len(MUNICIPIOS) + 10, "ativos": len(MUNICIPIOS) + 7, "ativos_sem_tipo": 1, "desativados": 3, "desativados_fora_da_dtb": 1}
    assert cadastro["brasil"]["estabelecimentos"] == cadastro["ativos"]


@pytest.mark.parametrize("linha, mensagem", [
    (estabelecimento(19, SANTOS), "estabelecimento repetido"),
    (estabelecimento("0000019", SANTOS), "estabelecimento repetido"),
    (estabelecimento("", SANTOS), "CNES que não é número de até 7 dígitos"),
    (estabelecimento("12A", SANTOS), "CNES que não é número de até 7 dígitos"),
    (estabelecimento(12345678, SANTOS), "CNES que não é número de até 7 dígitos"),
    (estabelecimento(500, SANTOS, CO_IBGE="35485"), "código de município fora de 6 dígitos: 1 .*'35485'"),
    (estabelecimento(500, SANTOS, CO_IBGE=SANTOS), "código de município fora de 6 dígitos"),
    (estabelecimento(500, "5301807"), "estabelecimento ativo em município que não está na DTB: 1 .*'530180'"),
    (estabelecimento(500, "3500000"), "estabelecimento ativo em município que não está na DTB"),
    (estabelecimento(500, SANTOS, CO_UF="33"), "UF diferente da do código do município"),
    (estabelecimento(500, SANTOS, "99"), "tipo de unidade que não está no catálogo: 1 .*'99'"),
    (estabelecimento(500, SANTOS, "99", motivo="08"), "tipo de unidade que não está no catálogo"),
    (estabelecimento(500, SANTOS, ""), "mais de 1 ativos sem tipo de unidade: 1 .*2"),
    (estabelecimento(500, SANTOS, "70", "4000"), "pessoa física num grupo que seria publicado: 1 .*tipo 70"),
])
def test_linha_do_cadastro_que_nao_confere_para_sem_gravar(tmp_path, linha, mensagem):
    with pytest.raises(ErroDeContrato, match=f"CNES: cadastro de estabelecimentos não passa no contrato.*{mensagem}") as erro:
        coletar(tmp_path, Origem(cadastro=[*cadastro_da_origem(), linha]))
    assert not (tmp_path / "cnes").exists() and not [p for p in PESSOAIS if p in str(erro.value)]


def test_cadastro_pela_metade_para(tmp_path):
    todos = cadastro_da_origem()
    with pytest.raises(ErroDeContrato, match="estabelecimentos ativos no país fora de 30 a 500: 1 .*20.*mais de 1 municípios sem nenhum estabelecimento ativo"):
        coletar(tmp_path, Origem(cadastro=todos[:20]))


# --- Arquivo da origem ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("opcoes, mensagem", [
    ({"colunas_de_leitos": [c for c in REAIS["coleta"]["leitos"]["colunas"] if c != "CO_IBGE"]}, r"leitos de 2025: as colunas mudaram. Faltam \['CO_IBGE'\], sobram \[\]"),
    ({"colunas_de_leitos": [*REAIS["coleta"]["leitos"]["colunas"], "NOVA"]}, r"Faltam \[\], sobram \['NOVA'\]"),
    ({"colunas_do_cadastro": REAIS["coleta"]["estabelecimentos"]["colunas"][::-1]}, "cadastro de estabelecimentos: as colunas mudaram.*a ordem é outra"),
    ({"trocar": {"CNES/cnes_estabelecimentos_csv.zip": (b"<html>manutencao</html>", "Thu, 24 Dec 2026 02:30:00 GMT")}}, "o arquivo da origem não abre .BadZipFile"),
    ({"trocar": {"Leitos_SUS/Leitos_csv_2025.zip": (zipar([], ["COMP"], "outro.csv"), "Thu, 24 Dec 2026 02:30:00 GMT")}}, "esperava só Leitos_2025.csv no .zip, achei .'outro.csv'"),
    ({"trocar": {"Leitos_SUS/Leitos_csv_2025.zip": (zipar([], ["COMP"], "Leitos_2025.csv", {"b.csv": b""}), "Thu, 24 Dec 2026 02:30:00 GMT")}}, "esperava só Leitos_2025.csv no .zip"),
])
def test_arquivo_com_outra_forma_para(tmp_path, opcoes, mensagem):
    with pytest.raises(ErroDeContrato, match=mensagem) as erro:
        coletar(tmp_path, Origem(**opcoes))
    # Só o que não abre diz que não abre: o resto diz o que mudou.
    assert ("não abre" in str(erro.value)) == ("não abre" in mensagem) and not (tmp_path / "cnes").exists()


def crua(texto):
    corpo = io.BytesIO()
    with zipfile.ZipFile(corpo, "w") as z:
        z.writestr("Leitos_2025.csv", texto)
    return {"Leitos_SUS/Leitos_csv_2025.zip": (corpo.getvalue(), "Thu, 24 Dec 2026 02:30:00 GMT")}


def test_linha_cortada_arquivo_vazio_e_zip_corrompido_no_meio_param(tmp_path):
    cabecalho = ";".join(REAIS["coleta"]["leitos"]["colunas"])
    for texto, mensagem in ((cabecalho + "\r\n202501;NORTE\r\n", "a linha 2 tem 2 colunas, e o cabeçalho, 35"), ("", "as colunas mudaram"), (cabecalho + '\r\n"202501', "não abre .Error")):
        with pytest.raises(ErroDeContrato, match=mensagem):
            coletar(tmp_path, Origem(trocar=crua(texto)))
    bom, data = Origem().arquivos["Leitos_SUS/Leitos_csv_2026.zip"]
    ruim = bytearray(bom)
    ruim[len(ruim) // 2] ^= 0xFF
    with pytest.raises(ErroDeContrato, match="o arquivo da origem não abre"):
        coletar(tmp_path, Origem(trocar={"Leitos_SUS/Leitos_csv_2026.zip": (bytes(ruim), data)}))
    assert not (tmp_path / "cnes").exists()


def test_zip_estragado_em_qualquer_ponto_e_falha_da_fonte_e_nao_do_programa():
    """Um bit trocado muda o método de compressão, marca o arquivo como cifrado ou manda ler antes do começo; e a resposta pode vir
    sem o começo. Qualquer que seja o erro do leitor, a base reprova, em vez de parar o Publicar."""
    corpo = io.BytesIO()
    with zipfile.ZipFile(corpo, "w") as z:
        z.writestr(zipfile.ZipInfo("x.csv", (2026, 12, 24, 0, 0, 0)), "a;b\r\n" + "1;2\r\n" * 30, zipfile.ZIP_DEFLATED)
    bom, passaram, reprovaram = corpo.getvalue(), 0, set()
    trocados = [bom[:i] + bytes([bom[i] ^ (1 << bit)]) + bom[i + 1:] for i in range(len(bom)) for bit in range(8)]
    # O método fica 10 bytes depois da marca da entrada, no fim do arquivo. Cada leitor (bz2, lzma, zstd) erra de um jeito.
    metodo = bom.index(b"PK\x01\x02") + 10
    assert bom[metodo] == zipfile.ZIP_DEFLATED
    for bruto in [*trocados, *(bom[:metodo] + bytes([m]) + bom[metodo + 1:] for m in (12, 14, 93)), *(bom[i:] for i in range(1, len(bom))), *(bom[:i] for i in range(len(bom)))]:
        try:
            linhas = list(cnes._linhas(bruto, {"colunas": ["a", "b"]}, REAIS["coleta"], "x.csv", "aqui"))
        except ErroDeContrato as erro:
            reprovaram.add(str(erro).split(" (")[0])
        else:
            passaram += 1
            assert linhas == [(n, ["1", "2"]) for n in range(2, 32)]         # só o que o leitor ignora, como a data
    assert passaram and "aqui: o arquivo da origem não abre" in reprovaram


@pytest.mark.parametrize("data", [None, "", "ontem", "2026-12-24", "Fri, 31 Dec 9999 23:59:59 -1200"])
@pytest.mark.parametrize("caminho", ["Leitos_SUS/Leitos_csv_2026.zip", "CNES/cnes_estabelecimentos_csv.zip"])
def test_arquivo_sem_data_de_modificacao_para_ja_na_coleta(tmp_path, data, caminho):
    origem = Origem()
    origem.arquivos[caminho] = (origem.arquivos[caminho][0], data)
    with pytest.raises(ErroDeContrato, match=f"{caminho} sem cabeçalho Last-Modified válido"):
        coletar(tmp_path, origem)
    assert not (tmp_path / "cnes").exists()


def test_arquivo_que_a_origem_recusa_para(tmp_path):
    for caminho in ("Leitos_SUS/Leitos_csv_2025.zip", "CNES/cnes_estabelecimentos_csv.zip"):
        origem = Origem()
        del origem.arquivos[caminho]
        with pytest.raises(ErroDeContrato, match=f"HTTP 403 em .*{caminho}"):
            coletar(tmp_path, origem)
        with pytest.raises(ErroDeContrato, match=f"HTTP 403 em .*{caminho}"):
            coletar(tmp_path, origem, cache=tmp_path / "cache")


# --- Privacidade ----------------------------------------------------------------------------------------------


def test_nada_de_pessoa_sai_nos_arquivos(tmp_path):
    resumo = coletar(tmp_path)
    for nome, bruto in arquivos(tmp_path / "cnes").items():
        for dado in (*PESSOAIS, "4000", "CONSULTORIOS"):
            assert dado.encode() not in bruto and dado.encode("latin-1") not in bruto, (nome, dado)
    assert set(ler(tmp_path, "estabelecimentos.parquet")[0]) == {"codigo", "estabelecimentos", "unidades_basicas", "hospitalares", "pronto_atendimento", "caps"}
    assert set(ler(tmp_path, "leitos.parquet")[0]) == {"codigo", "competencia", "unidades_com_leito", "leitos_existentes", "leitos_sus", "leitos_uti", "leitos_uti_sus"}
    # Nem o registro do estabelecimento, nem quantos são de pessoa física, que em 576 municípios é uma pessoa só.
    texto = json.dumps(resumo, ensure_ascii=False)
    assert "9000019" not in texto and not re.search(r'"(pessoa|cnpj|cpf|natureza)', texto) and "pessoa física" in resumo["supressao"]["motivo"]


# --- Arquivos e cache -----------------------------------------------------------------------------------------


def test_parquets_sem_compressao_com_sha256_e_resumo_com_a_fonte(tmp_path):
    resumo = coletar(tmp_path)
    assert json.loads((tmp_path / "cnes" / "cnes.json").read_text(encoding="utf-8")) == resumo
    assert set(resumo["arquivos"]) == {"leitos.parquet", "estabelecimentos.parquet"} and set(arquivos(tmp_path / "cnes")) == {*resumo["arquivos"], "cnes.json"}
    for nome, item in resumo["arquivos"].items():
        bruto = (tmp_path / "cnes" / nome).read_bytes()
        assert (len(bruto), hashlib.sha256(bruto).hexdigest()) == (item["bytes"], item["sha256"]) and pq.ParquetFile(io.BytesIO(bruto)).metadata.num_rows == item["linhas"]
        esquema = pq.read_schema(io.BytesIO(bruto))
        assert {str(esquema.field(c).type) for c in esquema.names if c != "codigo"} == {"int32"}
        assert pq.ParquetFile(io.BytesIO(bruto)).metadata.row_group(0).column(0).compression == "UNCOMPRESSED"
    assert set(resumo["fontes"]) == {"leitos_2025", "leitos_2026", "estabelecimentos"}
    assert all(re.fullmatch(r"[0-9a-f]{64}", f["sha256"]) and f["bytes"] and f["last_modified"] and f["url"].startswith(cnes.S3) for f in resumo["fontes"].values())
    assert resumo["coletado_em"] == "2026-12-25T06:00:00Z" and resumo["publicacao"] == REGRAS["publicacao"] and resumo["base"]["licenca"]["id"] == "cc-by"
    assert resumo["tabelas"]["leitos"]["metricas"]["leitos_sus"]["parte_de"] == "leitos_existentes" and resumo["ressalvas"] == REAIS["ressalvas"]


def test_mesma_origem_da_os_mesmos_bytes_em_qualquer_ordem_de_linha(tmp_path):
    coletar(tmp_path, nome="a")
    leitos = {ano: l[::-1] for ano, l in leitos_da_origem().items()}
    coletar(tmp_path, Origem(leitos, cadastro_da_origem()[::-1]), nome="b", municipios=dict(reversed(MUNICIPIOS.items())))
    a, b = arquivos(tmp_path / "a"), arquivos(tmp_path / "b")
    assert all(a[n] == b[n] for n in ("leitos.parquet", "estabelecimentos.parquet"))


def test_reprovacao_e_limite_de_tamanho_preservam_a_saida_anterior(tmp_path):
    coletar(tmp_path)
    antes = arquivos(tmp_path / "cnes")
    for origem, regras in ((Origem(cadastro=cadastro_da_origem()[:20]), REGRAS), (Origem(trocar=crua("")), REGRAS)):
        with pytest.raises(ErroDeContrato):
            coletar(tmp_path, origem, regras=regras)
    # O segundo arquivo é o que não cabe: o primeiro também não pode mudar.
    pequeno = copy.deepcopy(REGRAS)
    pequeno["superficie"]["maximo_bytes_por_arquivo"] = len(antes["estabelecimentos.parquet"]) - 1
    leitos, estabelecimentos = (pq.read_table(tmp_path / "cnes" / f"{n}.parquet") for n in ("leitos", "estabelecimentos"))
    with pytest.raises(ErroDeContrato, match=r"estabelecimentos.parquet tem \d+ bytes, e o limite para o que o celular baixa inteiro é \d+"):
        cnes.gravar({"leitos.parquet": leitos.slice(0, 1), "estabelecimentos.parquet": estabelecimentos}, {}, tmp_path / "cnes", pequeno)
    assert arquivos(tmp_path / "cnes") == antes


def test_gravacao_interrompida_nao_deixa_o_resumo_antigo(tmp_path):
    coletar(tmp_path)
    alvo = tmp_path / "cnes" / "estabelecimentos.parquet"
    alvo.unlink()
    alvo.mkdir()                        # escrever aqui falha no meio, com o de leitos já trocado
    with pytest.raises(OSError):
        coletar(tmp_path)
    assert not (tmp_path / "cnes" / "cnes.json").exists()


def test_cache_so_vale_enquanto_a_origem_e_a_copia_forem_as_mesmas(tmp_path):
    cache = tmp_path / "cache"
    primeira = coletar(tmp_path, cache=cache)
    origem = Origem()
    assert coletar(tmp_path, origem, cache=cache) == primeira and origem.baixados() == [] and len(origem.pedidos) == 4
    # O cadastro do dia seguinte: só ele é baixado de novo. A data sozinha já basta, ainda que o conteúdo seja o mesmo.
    cadastro = "CNES/cnes_estabelecimentos_csv.zip"
    origem = Origem()
    origem.arquivos[cadastro] = (origem.arquivos[cadastro][0], "Fri, 25 Dec 2026 06:11:49 GMT")
    assert coletar(tmp_path, origem, cache=cache)["estabelecimentos"]["posicao_em"] == "2026-12-25" and origem.baixados() == [cadastro]
    # Mesma data e mesmo tamanho, com outro conteúdo: o ETag denuncia.
    outra = Origem(cadastro=[l | ({"CO_CNES": "28"} if l["CO_CNES"] == "27" else {}) for l in cadastro_da_origem()])
    outra.arquivos[cadastro] = (outra.arquivos[cadastro][0], "Fri, 25 Dec 2026 06:11:49 GMT")
    coletar(tmp_path, outra, cache=cache)
    assert outra.baixados() == [cadastro]
    # Cópia estragada, índice ilegível e origem que não diz o ETag: nenhuma cópia é usada.
    (cache / "Leitos_csv_2025.zip").write_bytes(b"nada")
    de_novo = Origem(trocar=outra.arquivos)
    coletar(tmp_path, de_novo, cache=cache)
    assert de_novo.baixados() == ["Leitos_SUS/Leitos_csv_2025.zip"] and not list(cache.glob("*.part"))
    (cache / "indice.json").write_text("{", encoding="utf-8")
    de_novo = Origem()
    coletar(tmp_path, de_novo, cache=cache)
    assert len(de_novo.baixados()) == 3


# --- Linha de comando, alcance e workflow -----------------------------------------------------------------------


def test_comando_publicacao_segue_o_catalogo_e_erro_nao_vira_false(tmp_path, monkeypatch, capsys):
    for ligada in (True, False):
        monkeypatch.setattr(cnes, "CATALOGO", catalogo_com_chave("cnes.yaml", ligada, tmp_path))
        assert cnes.main(["publicacao"]) == 0 and capsys.readouterr().out == f"publicar={str(ligada).lower()}\n"
    caminho = tmp_path / "cnes.yaml"
    monkeypatch.setattr(cnes, "CATALOGO", caminho)
    for texto in ("publicacao: [", "versao: 1"):
        caminho.write_text(texto, encoding="utf-8")
        assert cnes.main(["publicacao"]) == 1
        lido = capsys.readouterr()
        assert lido.out == "" and "::error title=CNES, publicação::" in lido.err


def test_linha_de_comando(tmp_path, monkeypatch, capsys):
    lista, original, origem = tmp_path / "ibge.json", cnes.coletar, Origem()
    lista.write_text(json.dumps({"municipios": [{"codigo": c, "uf": u} for c, u in MUNICIPIOS.items()]}), encoding="utf-8")
    # O comando passa as regras do catálogo; esta origem só cabe nas faixas daqui.
    monkeypatch.setattr(cnes, "coletar", lambda municipios, saida, cache, regras: original(municipios, saida, cache, REGRAS, origem))
    comando = ["coletar", "--municipios", str(lista), "--saida", str(tmp_path / "cnes"), "--cache", str(tmp_path / "cache")]
    assert cnes.main(comando) == 0
    texto = capsys.readouterr().out
    assert "leitos em 202611 (última do ano aberto): " in texto and "ativos; 1 municípios sem nenhum" in texto and f"leitos.parquet: {2 * len(MUNICIPIOS)} linhas, " in texto
    origem.arquivos["Leitos_SUS/Leitos_csv_2027.zip"] = (b"x", "Fri, 29 Jan 2027 16:49:55 GMT")
    assert cnes.main(comando) == 1 and "::error title=CNES, ErroDeContrato::" in capsys.readouterr().out
    monkeypatch.setattr(cnes, "coletar", lambda *a: (_ for _ in ()).throw(rede.ErroDeRede("não respondeu")))
    assert cnes.main(comando) == 1 and "ErroDeRede::não respondeu" in capsys.readouterr().out
    lista.write_text('{"municipios": []}', encoding="utf-8")
    assert cnes.main(comando) == 1 and "ErroDeContrato" in capsys.readouterr().out


def test_alcance_registra_recusa_e_falha_sem_parar(tmp_path, monkeypatch, capsys):
    def pedir(url, tentativas, cabecalhos, descomprimir):
        assert tentativas == 1 and descomprimir is False
        # Dos arquivos grandes, só o começo.
        assert (cabecalhos == {"Range": "bytes=0-1023"}) == url.startswith(cnes.S3)
        if "tabnet" in url:
            raise rede.ErroDeRede("sem conexão")
        return resposta(b"", status=403 if "apidadosabertos" in url else 206, cabecalhos={"Server": "AmazonS3"})

    def sem_ftp():
        raise ftplib.error_temp("421 cheio")
    rotas = cnes.alcance(pedir=pedir, ftp=lambda: {"bytes": 2325, "segundos": 0.12})
    assert set(rotas) == {"s3_leitos", "s3_estabelecimentos", "catalogo", "api", "tabnet", "ftp"}
    assert (rotas["s3_leitos"]["status"], rotas["api"]["status"], rotas["tabnet"]["erro"], rotas["ftp"]["bytes"]) == (206, 403, "sem conexão", 2325)
    assert cnes.alcance(pedir=pedir, ftp=sem_ftp)["ftp"]["erro"] == "error_temp: 421 cheio"
    monkeypatch.setattr(cnes, "alcance", lambda: rotas)
    saida = tmp_path / "medicao" / "alcance.json"
    assert cnes.main(["alcance", "--saida", str(saida)]) == 0 and json.loads(saida.read_text(encoding="utf-8")) == rotas
    texto = capsys.readouterr().out
    assert "s3_leitos: HTTP 206 em 0.01 s" in texto and "tabnet: sem conexão" in texto and "ftp: 2325 bytes em 0.12 s" in texto


def test_as_rotas_do_alcance_sao_as_da_coleta():
    coleta, aberto = REAIS["coleta"], REAIS["estoque"]["leitos"]["aberto"]["ano"]
    assert cnes.ROTAS["s3_leitos"][0] == cnes.S3 + coleta["leitos"]["arquivo"].format(ano=aberto)
    assert cnes.ROTAS["s3_estabelecimentos"][0] == cnes.S3 + coleta["estabelecimentos"]["arquivo"]


def test_medicao_e_manual_so_le_e_so_sobe_o_resumo():
    texto = (RAIZ / ".github" / "workflows" / "cnes-medicao.yml").read_text(encoding="utf-8")
    w = yaml.safe_load(texto)
    assert w[True] == {"workflow_dispatch": None}                     # o YAML lê a chave "on" como true
    assert w["permissions"] == {"contents": "read"} and w["concurrency"] == {"group": "cnes-medicao", "cancel-in-progress": False}
    (job,) = w["jobs"].values()
    assert job["runs-on"] == "ubuntu-latest" and job["timeout-minutes"] == 20 and "permissions" not in job
    comandos = "\n".join(p.get("run", "") for p in job["steps"])
    assert "pip install -r requirements.txt" in comandos and "requirements-sih" not in texto
    onde = [comandos.index(c) for c in ("pipeline.cnes alcance --saida build/medicao/alcance.json", "pipeline coletar --saida build/coleta",
                                        "pipeline.cnes coletar --municipios build/coleta/ibge.json --saida build/cnes\n")]
    assert onde == sorted(onde)                                       # o alcance é medido antes de a coleta poder falhar
    # Não publica, não escreve no repositório, não usa segredo, não guarda o cadastro, e uma coleta reprovada fica vermelha.
    for proibido in ("schedule", "deploy-pages", "upload-pages", "git push", "gh release", "secrets.", "github.token", "continue-on-error", "${{", "actions/cache"):
        assert proibido not in texto, proibido
    assert "--cache" not in comandos
    (artefato,) = [p for p in job["steps"] if "upload-artifact" in p.get("uses", "")]
    assert artefato["if"] == "always()" and artefato["with"]["path"].split() == ["build/medicao/alcance.json", "build/cnes/cnes.json"]
    assert (artefato["with"]["if-no-files-found"], artefato["with"]["retention-days"]) == ("error", 30)
    # As ações são as mesmas, na mesma versão, da medição da agropecuária.
    usadas = lambda nome: [p["uses"] for j in yaml.safe_load((RAIZ / ".github" / "workflows" / nome).read_text(encoding="utf-8"))["jobs"].values() for p in j["steps"] if "uses" in p]
    assert usadas("cnes-medicao.yml") == usadas("agropecuaria-medicao.yml")
