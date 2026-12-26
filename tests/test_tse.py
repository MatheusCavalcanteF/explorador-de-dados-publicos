"""TSE: código de município, turnos e cargos que não se somam, contas da apuração, voto por partido, contrato e linha de comando. Os arquivos
são sintéticos, no formato dos reais: nenhum teste usa rede."""
import copy
import importlib.util
import io
import json
import re
import zipfile
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from conftest import catalogo_com_chave

from pipeline import rede, tse
from pipeline.contrato import ErroDeContrato

RAIZ = Path(__file__).resolve().parent.parent
REGRAS = tse.carregar_regras()
MEDICAO = json.loads((RAIZ / "docs" / "medicoes" / "resultados" / "tse.json").read_text(encoding="utf-8"))
RIO_BRANCO, SP, ESPIGAO, DF, NORONHA, NOVO, BOA_SAUDE = "1200401", "3550308", "1100098", "5300108", "2605459", "5101837", "2405306"
MUNICIPIOS = {RIO_BRANCO: ("AC", "Rio Branco"), SP: ("SP", "São Paulo"), ESPIGAO: ("RO", "Espigão D'Oeste"), DF: ("DF", "Brasília"), NORONHA: ("PE", "Fernando de Noronha"),
              NOVO: ("MT", "Boa Esperança do Norte"), BOA_SAUDE: ("RN", "Januário Cicco")}
CODIGO_TSE = {RIO_BRANCO: "01392", SP: "71072", ESPIGAO: "00256", DF: "97012", NORONHA: "30015", NOVO: "73709", BOA_SAUDE: "17035"}
NOME_NO_TSE = {SP: "São Paulo", ESPIGAO: "Espigão Do Oeste", BOA_SAUDE: "Boa Saúde"}
PAIS_FORA = "29289"
GERADO = ("25/12/2026", "16:31:46")


def correspondencia():
    return [{"SG_UF": uf, "CD_UF_IBGE": c[:2], "CD_MUNICIPIO_TSE": CODIGO_TSE[c], "NM_MUNICIPIO_TSE": NOME_NO_TSE.get(c, nome), "CD_MUNICIPIO_IBGE": c, "NM_MUNICIPIO_IBGE": nome}
            for c, (uf, nome) in MUNICIPIOS.items()]


def apuracao(proporcional, por_eleitor):
    """Uma zona que fecha: 110 aptos, 100 comparecem."""
    votos = 100 * por_eleitor
    legenda = 10 if proporcional else 0
    return {"QT_APTOS": 110, "QT_ELEITORES_SECOES_NAO_INSTALADAS": 1, "QT_COMPARECIMENTO": 100, "QT_ABSTENCOES": 9, "QT_VOTOS": votos, "QT_VOTOS_CONCORRENTES": votos - 12,
            "QT_TOTAL_VOTOS_VALIDOS": votos - 17, "QT_VOTOS_NOMINAIS_VALIDOS": votos - 17 - legenda, "QT_TOTAL_VOTOS_LEG_VALIDOS": legenda, "QT_TOTAL_VOTOS_ANULADOS": 3,
            "QT_TOTAL_VOTOS_ANUL_SUBJUD": 2, "QT_VOTOS_BRANCOS": 5, "QT_TOTAL_VOTOS_NULOS": 6, "QT_VOTOS_ANULADOS_APU_SEP": 1}


def lugares(ano, turno, cargo):
    regra = REGRAS["cargos"][cargo]
    dentro = [c for c, (uf, _) in MUNICIPIOS.items() if c not in REGRAS["eleicoes"][ano]["sem_eleicao"] and uf not in regra.get("fora", ()) and uf in regra.get("so_em", [uf])]
    if turno == 2 and cargo == "prefeito":
        return [SP]
    return [c for c in dentro if turno == 1 or cargo == "presidente" or MUNICIPIOS[c][0] in REGRAS["eleicoes"][ano]["turnos"][2]["onde"][cargo]]


def resultados(ano):
    """(linhas do detalhe, linhas por partido) de um ano. São Paulo tem duas zonas, e o presidente, uma linha no exterior."""
    detalhe, partidos = [], []
    for turno, t in REGRAS["eleicoes"][ano]["turnos"].items():
        for eleicao, cargos in t["codigos"].items():
            for cargo in cargos:
                regra = REGRAS["cargos"][cargo]
                quem = [(MUNICIPIOS[c][0], CODIGO_TSE[c], z) for c in lugares(ano, turno, cargo) for z in (("1", "2") if c == SP else ("1",))]
                quem += [("ZZ", PAIS_FORA, "1")] if regra.get("exterior") else []
                for uf, codigo, zona in quem:
                    base = {"ANO_ELEICAO": ano, "CD_TIPO_ELEICAO": 2, "NR_TURNO": turno, "CD_ELEICAO": eleicao, "DT_ELEICAO": t["data"], "TP_ABRANGENCIA": regra["abrangencia"], "SG_UF": uf,
                            "CD_MUNICIPIO": codigo, "NR_ZONA": zona, "CD_CARGO": regra["codigo"], "ST_VOTO_EM_TRANSITO": "N", "NM_MUNICIPIO": "CIDADE COM Ç"}
                    contagem = apuracao(regra["proporcional"], REGRAS["eleicoes"][ano]["votos_por_eleitor"].get(cargo, 1))
                    detalhe.append(base | contagem | {"DT_ULTIMA_TOTALIZACAO": "18/12/2026"})
                    nominais, legenda = contagem["QT_VOTOS_NOMINAIS_VALIDOS"], contagem["QT_TOTAL_VOTOS_LEG_VALIDOS"]
                    # O 13 vem em duas linhas, como acontece quando concorre por mais de uma lista.
                    for partido, sigla, n, l in ((13, "PT", 20, legenda), (13, "PT", 5, 0), (22, "PL", nominais - 25, 0)):
                        partidos.append(base | {"NR_PARTIDO": partido, "SG_PARTIDO": sigla, "QT_VOTOS_NOMINAIS_VALIDOS": n, "QT_TOTAL_VOTOS_LEG_VALIDOS": l})
    return detalhe, partidos


def pacote(nome, linhas, ano=None, cabecalho=None, codificacao="latin-1", outros=None):
    """O .zip com o .csv nacional, uma repetição dele com outro nome, como a origem faz por UF, e o leia-me."""
    arquivo = REGRAS["coleta"]["arquivos"][nome]
    colunas, membro = arquivo["colunas"], arquivo["membro"].format(ano=ano)
    texto = (cabecalho or ";".join(f'"{c}"' for c in colunas)) + "\r\n"
    for l in linhas:
        l = {"DT_GERACAO": GERADO[0], "HH_GERACAO": GERADO[1]} | l
        texto += ";".join(f'"{l.get(c, "")}"' for c in colunas) + "\r\n"
    corpo = io.BytesIO()
    with zipfile.ZipFile(corpo, "w", zipfile.ZIP_DEFLATED) as z:
        for n in outros if outros is not None else [membro, *([membro.replace("_BRASIL", "_SP")] if ano else [])]:
            z.writestr(n, texto.encode(codificacao))
        z.writestr("leiame.pdf", b"nada")
    return corpo.getvalue()


def pequenas(detalhes):
    """As regras para o país de sete municípios: as exceções de nome, o segundo turno e os totais oficiais dele."""
    regras = copy.deepcopy(REGRAS)
    regras["nomes_diferentes"] = {c: n for c, n in regras["nomes_diferentes"].items() if c in MUNICIPIOS}
    for ano, e in regras["eleicoes"].items():
        for turno, t in e["turnos"].items():
            for cargo, onde in t.get("onde", {}).items():
                t["onde"][cargo] = 1 if type(onde) is int else [uf for uf in onde if uf in {uf for uf, _ in MUNICIPIOS.values()}]
            codigo = regras["cargos"][t["oficial"]["cargo"]]["codigo"]
            for medida in set(t["oficial"]) & set(tse.MEDIDAS):
                t["oficial"][medida] = sum(l[tse.MEDIDAS[medida]] for l in detalhes[ano] if (l["NR_TURNO"], l["CD_CARGO"], l["CD_TIPO_ELEICAO"]) == (turno, codigo, 2))
    return regras


class Fonte:
    """cdn.tse.jus.br com a tabela de códigos e os dois arquivos de cada eleição. `mexer(ano, detalhe, partidos)` altera as linhas antes de virarem .zip."""

    def __init__(self, mexer=None, tabela=None, trocar=None):
        self.pedidos, self.corpos, originais = [], {}, {}
        arquivos = REGRAS["coleta"]["arquivos"]
        self.corpos[arquivos["correspondencia"]["url"]] = pacote("correspondencia", tabela if tabela is not None else correspondencia())
        for ano in REGRAS["eleicoes"]:
            detalhe, partidos = resultados(ano)
            originais[ano] = copy.deepcopy(detalhe)
            if mexer:
                mexer(ano, detalhe, partidos)
            self.corpos[arquivos["detalhe"]["url"].format(ano=ano)] = pacote("detalhe", detalhe, ano)
            self.corpos[arquivos["partidos"]["url"].format(ano=ano)] = pacote("partidos", partidos, ano)
        self.corpos |= trocar or {}
        self.regras = pequenas(originais)

    def __call__(self, url, **opcoes):
        self.pedidos.append(url)
        corpo = self.corpos.get(url)
        if corpo is None:
            return rede.Resposta(404, {}, b"", 0.1)
        return rede.Resposta(200, {"Content-Length": str(len(corpo)), "Last-Modified": "Fri, 25 Dec 2026 19:42:46 GMT"}, corpo, 0.1)


def coletar(tmp_path, nome="saida", **opcoes):
    fonte = Fonte(**opcoes)
    return tse.coletar(MUNICIPIOS, tmp_path / nome, fonte.regras, fonte)


def recusa(tmp_path, mensagem, **opcoes):
    with pytest.raises(ErroDeContrato, match=mensagem) as erro:
        coletar(tmp_path, **opcoes)
    assert not (tmp_path / "saida").exists()
    return str(erro.value)


def votacao(tmp_path, **filtro):
    linhas = pq.read_table(tmp_path / "saida" / "votacao.parquet").to_pylist()
    return [l for l in linhas if all(l[c] == v for c, v in filtro.items())]


def url(nome, ano=None):
    return REGRAS["coleta"]["arquivos"][nome]["url"].format(ano=ano)


def so(ano_alvo, acao):
    """`mexer` que só age num ano."""
    return lambda ano, detalhe, partidos: acao(detalhe, partidos) if ano == ano_alvo else None


def achar(linhas, cargo, municipio, turno=1, zona="1"):
    codigo = REGRAS["cargos"][cargo]["codigo"]
    return next(l for l in linhas if (l["CD_CARGO"], l["CD_MUNICIPIO"], l["NR_TURNO"], l["NR_ZONA"]) == (codigo, CODIGO_TSE.get(municipio, municipio), turno, zona))


# --- Catálogo ------------------------------------------------------------------------------------------------------


def test_catalogo_nao_manda_publicar_e_aceita_true():
    ligado = copy.deepcopy(REGRAS)
    ligado["publicacao"]["site"] = False
    tse.validar(ligado)
    assert tse.publicar_no_site(ligado) is False and tse.isolada(ligado) == {}
    ligado["publicacao"]["site"] = True
    tse.validar(ligado)
    assert tse.publicar_no_site(ligado) is True and list(tse.isolada(ligado)) == [tse.BASE]
    ligado["publicacao"]["site"] = "sim"
    with pytest.raises(tse.ErroDeRegras, match="só aceita site, como true ou false"):
        tse.validar(ligado)
    assert "tse" not in (RAIZ / "catalogo" / "catalogo.yaml").read_text(encoding="utf-8").lower()


def _em(caminho, valor):
    def estragar(regras):
        *meio, ultimo = [int(c) if c.isdigit() and len(c) < 5 else c for c in caminho.split("/")]
        alvo = regras
        for c in meio:
            alvo = alvo[c]
        alvo[ultimo] = valor
    return estragar


@pytest.mark.parametrize("estragar, mensagem", [
    (_em("publicacao/pagina", True), "só aceita site"),
    (_em("superficie/pasta", "../fora"), "superficie"),
    (_em("base/supressao/aplica", True), "aplica: false"),
    (_em("base/supressao/motivo", " "), "com o motivo"),
    (_em("base/licenca/id", "odbl"), "cc-by"),
    (_em("base/licenca/alteracoes", ""), "alteracoes"),
    (_em("coleta/arquivos/detalhe/url", "https://exemplo.org/{ano}.zip"), "url"),
    (_em("coleta/arquivos/detalhe/membro", "detalhe_votacao_munzona_{ano}_SP.csv"), "_BRASIL"),
    (_em("coleta/arquivos/partidos/membro", "votacao_partido_munzona_{ano}_BR.csv"), "_BRASIL"),
    (_em("coleta/arquivos/detalhe/colunas", ["QT_APTOS"]), "falta uma"),
    (_em("nomes_diferentes", {1100098: {"tse": "00256", "nome_tse": "a", "nome_ibge": "b"}}), "nomes_diferentes"),
    (_em("nomes_diferentes/1100098/nome_ibge", "ESPIGAO DO OESTE"), "diferem de fato"),
    (_em("cargos/senador/codigo", "3"), "um código da origem"),
    (_em("cargos/senador/abrangencia", "X"), "abrangencia"),
    (_em("eleicoes/2026/votos_por_eleitor", {"senador": 1}), "votos_por_eleitor"),
    (_em("eleicoes/2024/sem_eleicao", {"5300108": ""}), "o motivo"),
    (_em("eleicoes/2024/partidos_incompletos", None), "partidos_incompletos"),
    (_em("eleicoes/2026/turnos/2/data", "25/10/2024"), "data"),
    (_em("eleicoes/2026/turnos/1/codigos", {"544": ["presidente"]}), "oficial|repetido"),
    (_em("eleicoes/2026/turnos/2/onde", {}), "onde"),
    (_em("eleicoes/2024/turnos/2/onde", {"prefeito": ["SP"]}), "onde"),
    (_em("eleicoes/2026/turnos/1/oficial", {"cargo": "presidente", "fonte": "x"}), "aptos"),
    (_em("ressalvas", []), "ressalvas"),
])
def test_catalogo_errado_nao_valida(estragar, mensagem):
    regras = copy.deepcopy(REGRAS)
    estragar(regras)
    with pytest.raises(tse.ErroDeRegras, match=mensagem):
        tse.validar(regras)


def test_arquivo_por_candidato_nao_e_pedido(tmp_path):
    fonte = Fonte()
    tse.coletar(MUNICIPIOS, tmp_path / "saida", fonte.regras, fonte)
    assert len(fonte.pedidos) == 7 and not any("candidato" in u for u in fonte.pedidos)
    pedidas = {c for a in REGRAS["coleta"]["arquivos"].values() for c in a["colunas"]}
    assert not [c for c in pedidas if re.search("CANDIDATO|CPF|EMAIL|TITULO|NASCIMENTO", c)]


# --- Município -------------------------------------------------------------------------------------------------------


def test_codigo_do_tse_vira_codigo_do_ibge(tmp_path):
    resumo = coletar(tmp_path)
    assert resumo["correspondencia"]["municipios"] == 7
    linhas = votacao(tmp_path)
    assert {l["codigo"] for l in linhas} == set(MUNICIPIOS)
    # Mesmo com nome diferente nos dois órgãos, e com o zero à esquerda que o código do TSE tem.
    assert votacao(tmp_path, codigo=ESPIGAO, ano=2022, turno=1, cargo="governador")[0]["aptos"] == 110


def test_zero_a_esquerda_que_a_origem_tira_nao_atrapalha(tmp_path):
    """O arquivo por partido escreve o código como número: 256 no lugar de 00256."""
    def tirar(detalhe, partidos):
        for l in detalhe + partidos:
            l["CD_MUNICIPIO"] = l["CD_MUNICIPIO"].lstrip("0")
    coletar(tmp_path, mexer=so(2022, tirar))
    assert votacao(tmp_path, codigo=ESPIGAO, ano=2022, cargo="senador")


@pytest.mark.parametrize("mudanca, mensagem", [
    (lambda t: t.pop(), "município da DTB sem código do TSE"),
    (lambda t: t.append(dict(t[0], CD_MUNICIPIO_TSE="99999")), "código do TSE ou do IBGE repetido"),
    (lambda t: t.append(dict(t[0], CD_MUNICIPIO_IBGE=SP)), "código do TSE ou do IBGE repetido"),
    (lambda t: t[0].update(CD_MUNICIPIO_TSE="1392"), "sem 5 dígitos"),
    (lambda t: t[0].update(CD_MUNICIPIO_IBGE="1200402"), "fora da DTB"),
    (lambda t: t[0].update(SG_UF="AM"), "UF diferente"),
    (lambda t: t[0].update(NM_MUNICIPIO_TSE="Rio Preto"), "que nomes_diferentes não traz.*'Rio Preto'"),
    # Dois municípios com o código trocado: os números existem nos dois lados, e só o nome denuncia.
    (lambda t: (t[0].update(CD_MUNICIPIO_TSE="71072"), t[1].update(CD_MUNICIPIO_TSE="01392"), t[0].update(NM_MUNICIPIO_TSE="São Paulo"), t[1].update(NM_MUNICIPIO_TSE="Rio Branco")),
     "que nomes_diferentes não traz: 2"),
    (lambda t: next(l for l in t if l["CD_MUNICIPIO_IBGE"] == ESPIGAO).update(NM_MUNICIPIO_TSE="Espigão D'Oeste"), "não descreve mais"),
    (lambda t: next(l for l in t if l["CD_MUNICIPIO_IBGE"] == ESPIGAO).update(NM_MUNICIPIO_TSE="Espigão"), "não descreve mais"),
])
def test_tabela_de_codigos_fora_do_contrato_reprova(tmp_path, mudanca, mensagem):
    tabela = correspondencia()
    mudanca(tabela)
    recusa(tmp_path, mensagem, tabela=tabela)


def test_nome_repetido_na_mesma_uf_reprova(tmp_path):
    """Com dois homônimos na UF, o nome não confere o código."""
    fonte = Fonte()
    with pytest.raises(ErroDeContrato, match="nome que se repete na mesma UF"):
        tse.coletar(MUNICIPIOS | {"1200402": ("AC", "RIO BRANCO")}, tmp_path / "saida", fonte.regras, fonte)


@pytest.mark.parametrize("arquivo", [0, 1])
def test_codigo_do_tse_desconhecido_reprova(tmp_path, arquivo):
    recusa(tmp_path, "código do TSE que a tabela de municípios não traz.*12345",
           mexer=so(2026, lambda *a: a[arquivo][0].update(CD_MUNICIPIO="12345")))


def test_uf_diferente_da_dtb_reprova(tmp_path):
    recusa(tmp_path, "UF diferente da DTB", mexer=so(2026, lambda d, p: achar(d, "governador", SP).update(SG_UF="RJ")))


# --- Exterior ---------------------------------------------------------------------------------------------------------


def test_exterior_fica_fora_da_tabela_com_o_total_a_parte(tmp_path):
    resumo = coletar(tmp_path)
    presidente = resumo["anos"]["2026"]["turnos"]["1"]["cargos"]["presidente"]
    assert presidente["no_exterior"]["comparecimento"] == 100 and presidente["nos_municipios"]["comparecimento"] == 800     # sete municípios, oito zonas
    assert "no_exterior" not in resumo["anos"]["2026"]["turnos"]["1"]["cargos"]["governador"]
    assert sum(l["comparecimento"] for l in votacao(tmp_path, ano=2026, turno=1, cargo="presidente")) == 800
    assert all(re.fullmatch("[0-9]{7}", l["codigo"]) for l in pq.read_table(tmp_path / "saida" / "partidos_2026.parquet").to_pylist())


def test_exterior_com_codigo_brasileiro_ou_em_cargo_que_nao_tem_reprova(tmp_path):
    recusa(tmp_path, "exterior com código de município brasileiro", mexer=so(2026, lambda d, p: achar(d, "presidente", PAIS_FORA).update(CD_MUNICIPIO="71072")))
    recusa(tmp_path, "voto no exterior em cargo que não tem", mexer=so(2026, lambda d, p: d.append(dict(achar(d, "governador", SP), SG_UF="ZZ", CD_MUNICIPIO=PAIS_FORA))))


# --- Nunca somar indevidamente ------------------------------------------------------------------------------------------


def test_turnos_e_cargos_ficam_em_linhas_separadas_e_so_as_zonas_se_somam(tmp_path):
    coletar(tmp_path)
    chaves = [(l["codigo"], l["ano"], l["turno"], l["cargo"]) for l in votacao(tmp_path)]
    assert len(set(chaves)) == len(chaves)
    assert [(l["turno"], l["cargo"], l["aptos"]) for l in votacao(tmp_path, codigo=SP, ano=2022)] == [
        (1, "presidente", 220), (1, "governador", 220), (1, "senador", 220), (1, "deputado_federal", 220), (1, "deputado_estadual", 220), (2, "presidente", 220), (2, "governador", 220)]
    assert [(l["turno"], l["cargo"]) for l in votacao(tmp_path, codigo=SP, ano=2024)] == [(1, "prefeito"), (1, "vereador"), (2, "prefeito")]
    assert votacao(tmp_path, codigo=RIO_BRANCO, ano=2022, turno=1, cargo="presidente")[0]["aptos"] == 110


def test_so_o_arquivo_nacional_e_lido(tmp_path):
    """O .zip da origem repete cada registro no arquivo da UF: ler os dois dobraria tudo."""
    detalhe, _ = resultados(2024)
    membro = "detalhe_votacao_munzona_2024_BRASIL.csv"
    fonte = Fonte(trocar={url("detalhe", 2024): pacote("detalhe", detalhe, 2024, outros=[membro, "detalhe_votacao_munzona_2024_SP.csv", "detalhe_votacao_munzona_2024_BR.csv"])})
    tse.coletar(MUNICIPIOS, tmp_path / "saida", fonte.regras, fonte)
    assert votacao(tmp_path, codigo=SP, ano=2024, turno=1, cargo="prefeito")[0]["votos"] == 200
    for outros, quantos in ((["detalhe_votacao_munzona_2024_SP.csv"], 0), (["detalhe_votacao_munzona_2022_BRASIL.csv"], 0)):
        recusa_dir = tmp_path / f"r{quantos}{len(outros[0])}"
        fonte.corpos[url("detalhe", 2024)] = pacote("detalhe", detalhe, 2024, outros=outros)
        with pytest.raises(ErroDeContrato, match=f"esperava um {membro} no .zip, achei {quantos}"):
            tse.coletar(MUNICIPIOS, recusa_dir, fonte.regras, fonte)


def test_eleicao_suplementar_e_contada_e_nao_entra(tmp_path):
    def acrescentar(detalhe, partidos):
        for linhas in (detalhe, partidos):
            linhas.append(dict(achar(linhas, "prefeito", RIO_BRANCO), CD_TIPO_ELEICAO=1, CD_ELEICAO="6042", DT_ELEICAO="06/04/2025", SG_PARTIDO="OUTRA SIGLA"))
    resumo = coletar(tmp_path, mexer=so(2024, acrescentar))
    assert votacao(tmp_path, codigo=RIO_BRANCO, ano=2024, cargo="prefeito")[0]["comparecimento"] == 100
    assert resumo["anos"]["2024"]["suplementares_fora_das_tabelas"] == [{"eleicao": "6042", "data": "2025-04-06", "cargo": "prefeito", "municipios": [RIO_BRANCO]}]


@pytest.mark.parametrize("mudanca", [{"CD_ELEICAO": "9999"}, {"CD_CARGO": "11"}])
def test_eleicao_ou_cargo_que_o_catalogo_nao_conhece_reprova(tmp_path, mudanca):
    recusa(tmp_path, "eleição ou cargo que o catálogo não conhece", mexer=so(2026, lambda d, p: d[0].update(mudanca)))


@pytest.mark.parametrize("mudanca, mensagem", [
    ({"NR_TURNO": 2}, "turno, data"), ({"DT_ELEICAO": "05/10/2026"}, "turno, data"), ({"TP_ABRANGENCIA": "M"}, "abrangência"), ({"ST_VOTO_EM_TRANSITO": "S"}, "voto em trânsito"),
    ({"CD_TIPO_ELEICAO": 3}, "tipo de eleição"), ({"ANO_ELEICAO": 2022}, "ano ou tipo")])
def test_linha_de_outro_turno_data_ou_tipo_reprova(tmp_path, mudanca, mensagem):
    recusa(tmp_path, mensagem, mexer=so(2026, lambda d, p: d[0].update(mudanca)))
    recusa(tmp_path, mensagem, mexer=so(2026, lambda d, p: p[0].update(mudanca)))


def test_zona_repetida_reprova(tmp_path):
    recusa(tmp_path, "zona repetidos no mesmo turno e cargo", mexer=so(2024, lambda d, p: d.append(dict(d[0]))))


# --- Contas da apuração ---------------------------------------------------------------------------------------------------


def test_senador_de_2026_tem_dois_votos_por_eleitor(tmp_path):
    coletar(tmp_path)
    (dois,), (um,) = votacao(tmp_path, codigo=RIO_BRANCO, ano=2026, cargo="senador"), votacao(tmp_path, codigo=RIO_BRANCO, ano=2022, cargo="senador")
    assert (dois["votos_por_eleitor"], dois["comparecimento"], dois["votos"]) == (2, 100, 200) and (um["votos_por_eleitor"], um["votos"]) == (1, 100)


def test_senador_com_um_voto_em_2026_ou_dois_em_2022_reprova(tmp_path):
    recusa(tmp_path, "votos diferente de 2 por eleitor", mexer=so(2026, lambda d, p: achar(d, "senador", SP).update(apuracao(False, 1))))
    recusa(tmp_path, "votos diferente de 1 por eleitor", mexer=so(2022, lambda d, p: achar(d, "senador", SP).update(apuracao(False, 2))))


def test_validos_brancos_nulos_e_anulados_ficam_separados(tmp_path):
    coletar(tmp_path)
    (l,) = votacao(tmp_path, codigo=RIO_BRANCO, ano=2024, cargo="vereador")
    assert {c: l[c] for c in tse.MEDIDAS} == {
        "aptos": 110, "aptos_sem_secao": 1, "comparecimento": 100, "abstencoes": 9, "votos": 100, "votos_validos": 83, "votos_nominais": 73, "votos_legenda": 10, "votos_brancos": 5,
        "votos_nulos": 6, "votos_anulados": 3, "votos_sub_judice": 2, "votos_em_separado": 1}


@pytest.mark.parametrize("coluna, mensagem", [
    ("QT_APTOS", "aptos diferente"), ("QT_ABSTENCOES", "aptos diferente"), ("QT_ELEITORES_SECOES_NAO_INSTALADAS", "aptos diferente"), ("QT_COMPARECIMENTO", "por eleitor que compareceu"),
    ("QT_TOTAL_VOTOS_ANULADOS", "válidos, anulados e sub judice"), ("QT_TOTAL_VOTOS_ANUL_SUBJUD", "válidos, anulados e sub judice"), ("QT_VOTOS_BRANCOS", "brancos e nulos"),
    ("QT_TOTAL_VOTOS_NULOS", "brancos e nulos"), ("QT_VOTOS_ANULADOS_APU_SEP", "em separado, brancos e nulos"), ("QT_VOTOS_NOMINAIS_VALIDOS", "nominais e legenda")])
def test_conta_que_nao_fecha_reprova(tmp_path, coluna, mensagem):
    linha = lambda d: achar(d, "vereador", SP)  # noqa: E731
    recusa(tmp_path, mensagem, mexer=so(2024, lambda d, p: linha(d).update({coluna: linha(d)[coluna] + 1})))


def test_voto_de_legenda_em_cargo_majoritario_reprova(tmp_path):
    recusa(tmp_path, "voto de legenda em cargo majoritário", mexer=so(2024, lambda d, p: achar(d, "prefeito", SP).update(QT_VOTOS_NOMINAIS_VALIDOS=82, QT_TOTAL_VOTOS_LEG_VALIDOS=1)))


@pytest.mark.parametrize("valor", ["-1", "-3", "#NULO", "", "1.0", "1 000", "٣"])
def test_sinal_no_lugar_do_numero_reprova(tmp_path, valor):
    if valor == "٣":
        assert tse._contagem(valor) is None                       # não existe em Latin 1, mas isdigit() o aceitaria
        return
    recusa(tmp_path, "não é contagem", mexer=so(2024, lambda d, p: d[0].update(QT_APTOS=valor)))
    recusa(tmp_path, "não é contagem", mexer=so(2024, lambda d, p: p[0].update(QT_VOTOS_NOMINAIS_VALIDOS=valor)))


def test_total_que_nao_e_o_da_outra_publicacao_reprova(tmp_path):
    fonte = Fonte()
    fonte.regras["eleicoes"][2026]["turnos"][2]["oficial"]["votos_brancos"] += 1
    with pytest.raises(ErroDeContrato, match="2026, turno 2: 45 em votos_brancos para presidente.*tem 46"):
        tse.coletar(MUNICIPIOS, tmp_path / "saida", fonte.regras, fonte)


# --- Cobertura --------------------------------------------------------------------------------------------------------------


def test_quem_nao_vota_num_cargo_nao_tem_linha(tmp_path):
    resumo = coletar(tmp_path)
    assert votacao(tmp_path, codigo=DF, ano=2024) == votacao(tmp_path, codigo=NORONHA, ano=2024) == votacao(tmp_path, codigo=NOVO, ano=2022) == []
    assert {l["cargo"] for l in votacao(tmp_path, codigo=DF, ano=2022)} == {"presidente", "governador", "senador", "deputado_federal", "deputado_distrital"}
    assert votacao(tmp_path, codigo=NORONHA, ano=2026) and votacao(tmp_path, codigo=NOVO, ano=2024)
    assert set(resumo["anos"]["2024"]["sem_eleicao"]) == {DF, NORONHA} and set(resumo["anos"]["2022"]["sem_eleicao"]) == {NOVO}


def test_municipio_que_falta_ou_sobra_reprova(tmp_path):
    def tirar(cargo, municipio, turno=1):
        def acao(detalhe, partidos):
            codigo = REGRAS["cargos"][cargo]["codigo"]
            detalhe[:] = [l for l in detalhe if (l["CD_CARGO"], l["CD_MUNICIPIO"], l["NR_TURNO"]) != (codigo, CODIGO_TSE[municipio], turno)]
        return acao
    recusa(tmp_path, f"vereador, turno 1: município sem linha.*{RIO_BRANCO}", mexer=so(2024, tirar("vereador", RIO_BRANCO)))
    recusa(tmp_path, "governador, turno 2: município sem linha", mexer=so(2026, tirar("governador", DF, 2)))
    recusa(tmp_path, "prefeito, turno 2: municípios em número diferente de 1", mexer=so(2024, tirar("prefeito", SP, 2)))
    recusa(tmp_path, f"prefeito, turno 1: município onde o catálogo diz que não houve votação.*{DF}",
           mexer=so(2024, lambda d, p: d.append(dict(achar(d, "prefeito", SP), SG_UF="DF", CD_MUNICIPIO="97012"))))


# --- Voto por partido ---------------------------------------------------------------------------------------------------------


def test_voto_por_partido_soma_as_linhas_e_separa_nominal_de_legenda(tmp_path):
    resumo = coletar(tmp_path)
    linhas = [l for l in pq.read_table(tmp_path / "saida" / "partidos_2024.parquet").to_pylist() if l["codigo"] == SP and l["cargo"] == "vereador"]
    assert linhas == [{"ano": 2024, "turno": 1, "cargo": "vereador", "codigo": SP, "partido": 13, "sigla": "PT", "votos_nominais": 50, "votos_legenda": 20},
                      {"ano": 2024, "turno": 1, "cargo": "vereador", "codigo": SP, "partido": 22, "sigla": "PL", "votos_nominais": 96, "votos_legenda": 0}]
    assert sum(l["votos_nominais"] + l["votos_legenda"] for l in linhas) == votacao(tmp_path, codigo=SP, ano=2024, cargo="vereador")[0]["votos_validos"]
    assert resumo["anos"]["2024"]["partidos"] == {"13": "PT", "22": "PL"}


def _sem_nominais(detalhe, partidos):
    """O buraco de 2024: o arquivo por partido vem com a legenda e sem os votos nominais."""
    for l in partidos:
        if l["CD_CARGO"] == "13" and l["CD_MUNICIPIO"] == CODIGO_TSE[SP] and l["NR_ZONA"] == "2":
            l["QT_VOTOS_NOMINAIS_VALIDOS"] = 0


def test_municipio_com_votos_a_menos_por_partido_fica_sem_eles_e_marcado(tmp_path):
    resumo = coletar(tmp_path, mexer=so(2024, _sem_nominais))
    assert resumo["anos"]["2024"]["partidos_incompletos"] == [{"codigo": SP, "turno": 1, "cargo": "vereador"}]
    partidos = pq.read_table(tmp_path / "saida" / "partidos_2024.parquet").to_pylist()
    assert {(l["turno"], l["cargo"]) for l in partidos if l["codigo"] == SP} == {(1, "prefeito"), (2, "prefeito")}
    completos = {(l["codigo"], l["cargo"], l["turno"]): l["partidos_completos"] for l in votacao(tmp_path, ano=2024)}
    assert [c for c, completo in completos.items() if not completo] == [(SP, "vereador", 1)]
    assert votacao(tmp_path, codigo=SP, ano=2024, cargo="vereador")[0]["votos_validos"] == 166


def test_buraco_em_ano_que_o_catalogo_nao_aceita_reprova(tmp_path):
    recusa(tmp_path, "1 municípios com menos votos por partido.*aceita 0", mexer=so(2026, lambda d, p: achar(p, "senador", SP).update(QT_VOTOS_NOMINAIS_VALIDOS=0)))
    recusa(tmp_path, "menos votos por partido", mexer=so(2026, lambda d, p: achar(p, "presidente", PAIS_FORA).update(QT_VOTOS_NOMINAIS_VALIDOS=0)))
    fonte = Fonte(mexer=so(2024, _sem_nominais))
    fonte.regras["eleicoes"][2024]["partidos_incompletos"] = 0
    with pytest.raises(ErroDeContrato, match="aceita 0"):
        tse.coletar(MUNICIPIOS, tmp_path / "saida", fonte.regras, fonte)


def test_voto_por_partido_a_mais_reprova_sempre(tmp_path):
    """Contagem dupla não é buraco: não há limite que a aceite."""
    recusa(tmp_path, "mais votos válidos por partido", mexer=so(2024, lambda d, p: p.append(dict(achar(p, "vereador", SP)))))
    recusa(tmp_path, "zona que o detalhe da apuração não traz", mexer=so(2024, lambda d, p: p.append(dict(achar(p, "vereador", SP), NR_ZONA="77"))))


def test_numero_de_partido_com_duas_siglas_na_mesma_eleicao_reprova(tmp_path):
    recusa(tmp_path, "duas siglas", mexer=so(2024, lambda d, p: p[-1].update(SG_PARTIDO="OUTRO")))
    recusa(tmp_path, "partido sem sigla", mexer=so(2024, lambda d, p: [l.update(SG_PARTIDO="") for l in p]))


# --- Formato da origem -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("nome, ano", [("correspondencia", None), ("detalhe", 2024), ("partidos", 2026)])
def test_cabecalho_separador_aspas_ou_codificacao_trocada_reprova(tmp_path, nome, ano):
    colunas = REGRAS["coleta"]["arquivos"][nome]["colunas"]
    linhas = correspondencia() if ano is None else resultados(ano)[nome == "partidos"]
    certo = ";".join(f'"{c}"' for c in colunas)
    for cabecalho in (";".join(colunas), certo.replace(";", ","), ";".join(f'"{c}"' for c in reversed(colunas)), certo + ';"QT_NOVA"', certo.replace("DT_GERACAO", "DT_GERADO")):
        recusa(tmp_path, "o cabeçalho de .* mudou", trocar={url(nome, ano): pacote(nome, linhas, ano, cabecalho)})
    recusa(tmp_path, "não está mais em Latin 1", trocar={url(nome, ano): pacote(nome, [linhas[0] | {"NM_MUNICIPIO": "Ç", "NM_MUNICIPIO_IBGE": "Ç"}, *linhas[1:]], ano, codificacao="utf-8")})
    recusa(tmp_path, "o cabeçalho de .* mudou", trocar={url(nome, ano): pacote(nome, linhas, ano, codificacao="utf-8-sig")})
    recusa(tmp_path, "nenhuma linha", trocar={url(nome, ano): pacote(nome, [], ano)})


def test_linha_cortada_ou_com_aspas_abertas_reprova(tmp_path):
    arquivo = REGRAS["coleta"]["arquivos"]["detalhe"]
    cabecalho = ";".join(f'"{c}"' for c in arquivo["colunas"])
    for resto, mensagem in (('"25/12/2026";"16:31:46"\r\n', "linha 2 com 2 colunas, e não 47"), ('"25/12/2026;1\r\n', "não pôde ser lido")):
        corpo = io.BytesIO()
        with zipfile.ZipFile(corpo, "w") as z:
            z.writestr(arquivo["membro"].format(ano=2024), (cabecalho + "\r\n" + resto).encode("latin-1"))
        recusa(tmp_path, mensagem, trocar={url("detalhe", 2024): corpo.getvalue()})


def test_zip_estragado_cortado_ou_ausente_reprova(tmp_path):
    bom = pacote("detalhe", resultados(2024)[0], 2024)
    ruim = bytearray(bom)
    ruim[200:220] = bytes(20)
    for corpo in (b"<html>manutencao</html>", bom[:-30], bytes(ruim)):
        recusa(tmp_path, "não pôde ser lido", trocar={url("detalhe", 2024): corpo})
    fonte = Fonte()
    del fonte.corpos[url("partidos", 2026)]
    with pytest.raises(ErroDeContrato, match="HTTP 404"):
        tse.coletar(MUNICIPIOS, tmp_path / "saida", fonte.regras, fonte)


def test_zip_estragado_em_qualquer_ponto_e_falha_da_fonte_e_nao_do_programa():
    """Um bit trocado muda o método de compressão, marca o arquivo como cifrado ou manda ler antes do começo; e a resposta pode vir sem o
    começo. Qualquer que seja o erro do leitor, a base reprova, em vez de parar o Publicar."""
    corpo, arquivo = io.BytesIO(), {"membro": "x.csv", "colunas": ["A", "B"]}
    with zipfile.ZipFile(corpo, "w") as z:
        z.writestr(zipfile.ZipInfo("x.csv", (2026, 12, 24, 0, 0, 0)), '"A";"B"\r\n' + '"1";"2"\r\n' * 30, zipfile.ZIP_DEFLATED)
    bom, passaram, reprovaram = corpo.getvalue(), 0, set()
    metodo = bom.index(b"PK\x01\x02") + 10
    assert bom[metodo] == zipfile.ZIP_DEFLATED
    for bruto in [*(bom[:i] + bytes([bom[i] ^ (1 << bit)]) + bom[i + 1:] for i in range(len(bom)) for bit in range(8)),
                  *(bom[:metodo] + bytes([m]) + bom[metodo + 1:] for m in (12, 14, 93)), *(bom[i:] for i in range(1, len(bom))), *(bom[:i] for i in range(len(bom)))]:
        try:
            linhas = list(tse._linhas(bruto, arquivo, None, "aqui"))
        except ErroDeContrato as erro:
            reprovaram.add(str(erro).split(" (")[0])
        else:
            passaram += 1
            assert linhas == [(n, {"A": "1", "B": "2"}) for n in range(2, 32)]         # só o que o leitor ignora, como a data
    assert passaram and "TSE, aqui: o arquivo da origem não pôde ser lido" in reprovaram


def test_data_que_a_pagina_mostra_precisa_vir_da_origem(tmp_path):
    recusa(tmp_path, "eleição suplementar sem data", mexer=so(2024, lambda d, p: d.append(dict(d[0], CD_TIPO_ELEICAO=1, DT_ELEICAO=""))))
    recusa(tmp_path, "não é a data e a hora em que o arquivo foi gerado", mexer=so(2024, lambda d, p: d[0].update(DT_GERACAO="2026-12-25")))
    for ruim in (None, "", "ontem", "Fri, 31 Dec 9999 23:59:59 -1200"):
        fonte = Fonte()
        def sem_data(url, **opcoes):
            r = fonte(url, **opcoes)
            return r if "partido" not in url else rede.Resposta(200, {"Last-Modified": ruim} if ruim is not None else {}, r.corpo, 0.1)
        with pytest.raises(ErroDeContrato, match="votacao_partido_munzona_2022.zip sem cabeçalho Last-Modified válido"):
            tse.coletar(MUNICIPIOS, tmp_path / "saida", fonte.regras, sem_data)
    assert not (tmp_path / "saida").exists()


# --- Saída ------------------------------------------------------------------------------------------------------------------------


def test_arquivos_ordenados_repetiveis_e_descritos(tmp_path):
    resumo = coletar(tmp_path)
    pasta = tmp_path / "saida"
    assert sorted(p.name for p in pasta.iterdir()) == ["partidos_2022.parquet", "partidos_2024.parquet", "partidos_2026.parquet", "tse.json", "votacao.parquet"]
    assert json.loads((pasta / "tse.json").read_text(encoding="utf-8")) == resumo
    for nome, item in resumo["arquivos"].items():
        bruto = (pasta / nome).read_bytes()
        assert item == {"linhas": pq.read_metadata(pasta / nome).num_rows, "bytes": len(bruto), "sha256": rede.sha256(bruto)}
    # A origem gera os arquivos de novo todo dia, e a ordem das linhas pode mudar: o Parquet é o mesmo.
    coletar(tmp_path, nome="outra", mexer=lambda ano, detalhe, partidos: (detalhe.reverse(), partidos.reverse()))
    for nome in resumo["arquivos"]:
        assert (tmp_path / "outra" / nome).read_bytes() == (pasta / nome).read_bytes(), nome


def test_resumo_traz_fonte_licenca_ressalvas_e_datas(tmp_path):
    resumo = coletar(tmp_path)
    assert resumo["publicacao"] == REGRAS["publicacao"] and resumo["supressao"]["aplica"] is False
    assert resumo["base"]["licenca"]["id"] == "cc-by" and resumo["ressalvas"] == REGRAS["ressalvas"]
    ano = resumo["anos"]["2026"]
    fonte = ano["fontes"]["detalhe"]
    assert fonte["url"] == url("detalhe", 2026) and re.fullmatch("[0-9a-f]{64}", fonte["sha256"]) and fonte["last_modified"] and fonte["gerado_em"] == "25/12/2026 16:31:46"
    assert ano["ultima_totalizacao"] == "2026-12-18" and ano["turnos"]["1"]["oficial"]["fonte"]


def test_arquivo_acima_do_limite_reprova_sem_gravar(tmp_path):
    fonte = Fonte()
    fonte.regras["superficie"]["maximo_bytes_por_arquivo"] = 100
    with pytest.raises(ErroDeContrato, match="acima do limite de 100"):
        tse.coletar(MUNICIPIOS, tmp_path / "saida", fonte.regras, fonte)
    assert not (tmp_path / "saida").exists()


# --- Linha de comando ---------------------------------------------------------------------------------------------------------------


def test_publicacao_diz_o_que_o_catalogo_manda_e_erro_de_regra_vai_para_stderr(tmp_path, monkeypatch, capsys):
    for ligada in (True, False):
        monkeypatch.setattr(tse, "CATALOGO", catalogo_com_chave("tse.yaml", ligada, tmp_path))
        assert tse.main(["publicacao"]) == 0 and capsys.readouterr().out == f"publicar={str(ligada).lower()}\n"
    ruim = tmp_path / "tse.yaml"
    ruim.write_text((RAIZ / "catalogo" / "tse.yaml").read_text(encoding="utf-8").replace("{ site: true }", "{ site: sim }"), encoding="utf-8")
    monkeypatch.setattr(tse, "CATALOGO", ruim)
    assert tse.main(["publicacao"]) == 1
    saida = capsys.readouterr()
    assert saida.out == "" and "só aceita site, como true ou false" in saida.err


def test_alcance_nunca_termina_com_erro(tmp_path, monkeypatch):
    def pedir(url, **opcoes):
        if url.endswith(".zip"):
            assert opcoes["cabecalhos"] == {"Range": "bytes=0-1023"}
            raise rede.ErroDeRede("não respondeu")
        return rede.Resposta(200, {}, b"x", 0.25)
    monkeypatch.setattr(tse.rede, "pedir", pedir)
    assert tse.main(["alcance", "--saida", str(tmp_path / "medicao" / "alcance.json")]) == 0
    rotas = json.loads((tmp_path / "medicao" / "alcance.json").read_text(encoding="utf-8"))
    assert set(rotas) == {"catalogo", "correspondencia", "detalhe", "partidos"} and rotas["catalogo"]["status"] == 200 and rotas["detalhe"]["erro"] == "não respondeu"


def test_coletar_pela_linha_de_comando(tmp_path, monkeypatch, capsys):
    fonte = Fonte()
    monkeypatch.setattr(tse.rede, "pedir", fonte)
    monkeypatch.setattr(tse, "carregar_regras", lambda: fonte.regras)
    dtb = tmp_path / "ibge.json"
    dtb.write_text(json.dumps({"municipios": [{"codigo": c, "uf": uf, "nome": nome} for c, (uf, nome) in MUNICIPIOS.items()]}), encoding="utf-8")
    comando = ["coletar", "--municipios", str(dtb), "--saida", str(tmp_path / "saida")]
    assert tse.main(comando) == 0
    saida = capsys.readouterr().out
    assert "Correspondência: 7 municípios, 2 com nome diferente" in saida and "2024, turno 2, prefeito: 1 municípios, 220 aptos" in saida
    fonte.corpos.clear()
    assert tse.main(comando) == 1
    assert "::error title=TSE, ErroDeContrato::" in capsys.readouterr().out
    dtb.write_text('{"municipios": [{"codigo": "1200401"}]}', encoding="utf-8")
    assert tse.main(comando) == 1


# --- Medição e workflow ----------------------------------------------------------------------------------------------------------------


def test_correspondencia_medida_cobre_a_dtb_inteira():
    medida = MEDICAO["correspondencia"]
    assert medida["municipios_na_dtb"] == medida["linhas_na_tabela"] == medida["codigos_tse_distintos"] == medida["codigos_ibge_distintos"] == 5571
    assert medida["ibge_fora_da_dtb"] == medida["da_dtb_fora_da_tabela"] == [] and medida["uf_diferente_da_dtb"] == medida["nomes_repetidos_na_mesma_uf"] == 0
    assert medida["so_com_uf_e_nome"] == {"iguais_a_tabela": 5571 - len(REGRAS["nomes_diferentes"]), "sem_municipio": len(REGRAS["nomes_diferentes"]), "municipio_errado": 0}
    medidos = {e["ibge"]: (e["tse"], tse.normalizar(e["nome_tse"]), tse.normalizar(e["nome_ibge"])) for e in medida["nomes_diferentes"]}
    assert medidos == {c: (n["tse"], tse.normalizar(n["nome_tse"]), tse.normalizar(n["nome_ibge"])) for c, n in REGRAS["nomes_diferentes"].items()}
    for ano, item in medida["nos_arquivos_de_resultado"].items():
        assert item["codigos_fora_da_tabela"] == [] and item["da_tabela_sem_linha"] == sorted(REGRAS["eleicoes"][int(ano)]["sem_eleicao"])


def test_catalogo_e_o_que_a_medicao_achou():
    for ano, eleicao in REGRAS["eleicoes"].items():
        medido = MEDICAO["anos"][str(ano)]
        ordinarias = {(e["turno"], e["cargo"]): e for e in medido["eleicoes"]["ordinarias"]}
        assert {(turno, c): (codigo, t["data"]) for turno, t in eleicao["turnos"].items() for codigo, lista in t["codigos"].items() for c in lista} == {
            k: (e["eleicao"], e["data"]) for k, e in ordinarias.items()}
        for turno, t in eleicao["turnos"].items():
            oficial = t["oficial"]
            assert {m: v for m, v in oficial.items() if m in tse.MEDIDAS} == {m: ordinarias[turno, oficial["cargo"]]["com_o_exterior"][m] for m in oficial if m in tse.MEDIDAS}
            for cargo, onde in t.get("onde", {}).items():
                achado = ordinarias[turno, cargo]
                assert (achado["lugares"] if type(onde) is int else achado["ufs"]) == (onde if type(onde) is int else len(onde))
        assert medido["por_partido"]["municipios_com_validos_a_menos"] <= eleicao["partidos_incompletos"] and medido["por_partido"]["zonas_com_validos_a_mais"] == 0
        assert all(n["mesmas_linhas"] for n in medido["nacional_contra_os_outros_csv"].values())
        assert not any(medido["por_secao"]["diferentes"].values())
        assert all(medido["parquet"][t]["linhas_unicas"] and medido["parquet"][t]["mesmas_chaves"] for t in ("votacao", "partidos"))
        assert medido["parquet"]["votacao"]["valores_diferentes"] == medido["parquet"]["partidos"]["linhas_diferentes"] == 0
    assert all(o["diferentes"] == {} for o in MEDICAO["contra_outras_publicacoes"])
    assert MEDICAO["anos"]["2024"]["comparecimento_e_abstencao"]["aptos"] == {str(t): r["oficial"]["aptos"] for t, r in REGRAS["eleicoes"][2024]["turnos"].items()}
    assert all(c["licenca"] == REGRAS["base"]["licenca"]["id"] for c in MEDICAO["conjuntos"].values())
    assert all(t["bytes"] <= REGRAS["superficie"]["maximo_bytes_por_arquivo"] for t in MEDICAO["tamanhos"].values())


def test_medicao_ve_linha_repetida_e_separa_o_que_nao_vai_para_a_tabela(tmp_path):
    """Falta de voto numa suplementar ou no exterior não é município incompleto, e linha repetida no Parquet aparece."""
    spec = importlib.util.spec_from_file_location("medir_tse", RAIZ / "docs" / "medicoes" / "scripts" / "medir_tse.py")
    medir = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(medir)
    fonte = Fonte()
    tse.coletar(MUNICIPIOS, tmp_path / "saida", fonte.regras, fonte)
    detalhe, partidos = (fonte.corpos[url(n, 2026)] for n in ("detalhe", "partidos"))
    detalhe = medir.linhas(detalhe, "_BRASIL.csv")
    codigos = {int(t): c for c, t in CODIGO_TSE.items()} | {int(PAIS_FORA): f"ZZ{PAIS_FORA}"}
    falta = {"turno": 1, "zona": 1}
    a_menos = [falta | {"municipio": SP, "cargo": "governador", "suplementar": True}, falta | {"municipio": f"ZZ{PAIS_FORA}", "cargo": "presidente", "suplementar": False}]
    conferir = lambda: medir.conferir_parquet(tmp_path / "saida", 2026, detalhe, partidos, a_menos, codigos)  # noqa: E731
    certo = conferir()
    assert certo["votacao"]["marca_de_partidos_incompletos_certa"] and certo["partidos"]["mesmas_chaves"] and certo["partidos"]["linhas_unicas"]
    caminho = tmp_path / "saida" / "partidos_2026.parquet"
    tabela = pq.read_table(caminho)
    pq.write_table(pa.concat_tables([tabela, tabela.slice(0, 1)]), caminho)
    assert conferir()["partidos"]["linhas_unicas"] is False


def test_resultado_da_medicao_nao_tem_dado_de_pessoa():
    texto = json.dumps(MEDICAO, ensure_ascii=False)
    assert not re.search(r"[\w.]+@[\w.]+\.\w+", texto) and not re.search(r"\d{3}\.\d{3}\.\d{3}-\d{2}", texto)
    script = (RAIZ / "docs" / "medicoes" / "scripts" / "medir_tse.py").read_text(encoding="utf-8")
    assert not re.search("NM_CANDIDATO|NM_URNA|NM_SOCIAL|SQ_CANDIDATO|NR_CPF", script)


def test_medicao_no_runner_e_manual_so_le_e_nao_guarda_a_origem():
    texto = (RAIZ / ".github" / "workflows" / "tse-medicao.yml").read_text(encoding="utf-8")
    w = yaml.safe_load(texto)
    assert w[True] == {"workflow_dispatch": None}                     # o YAML lê a chave "on" como true
    assert w["permissions"] == {"contents": "read"} and w["concurrency"] == {"group": "tse-medicao", "cancel-in-progress": False}
    (job,) = w["jobs"].values()
    assert job["runs-on"] == "ubuntu-latest" and "permissions" not in job and job["timeout-minutes"] <= 20
    comandos = "\n".join(p.get("run", "") for p in job["steps"])
    onde = [comandos.index(c) for c in ("pip install -r requirements.txt", "pipeline.tse alcance --saida build/medicao/alcance.json", "pipeline coletar --saida build/coleta",
                                        "pipeline.tse coletar --municipios build/coleta/ibge.json --saida build/tse\n")]
    assert onde == sorted(onde) and "/usr/bin/time -v" in comandos and "requirements-sih" not in texto
    for proibido in ("schedule:", "deploy-pages", "upload-pages", "git push", "gh release", "secrets.", "github.token", "continue-on-error", "${{", "actions/cache", "matrix", ".zip", ".csv", "curl"):
        assert proibido not in texto, proibido
    (artefato,) = [p for p in job["steps"] if "upload-artifact" in p.get("uses", "")]
    assert artefato["if"] == "always()"
    assert artefato["with"]["path"].split() == ["build/medicao/alcance.json", "build/tse/tse.json", "build/tse/*.parquet"]


def test_fora_a_medicao_e_o_publicar_nenhum_workflow_coleta_o_tse():
    # No Publicar, só quando o catálogo manda (test_tse_isolada.py).
    for caminho in (RAIZ / ".github" / "workflows").glob("*.yml"):
        if caminho.name not in ("tse-medicao.yml", "publicar.yml"):
            texto = caminho.read_text(encoding="utf-8")
            assert "pipeline.tse" not in texto and "build/tse" not in texto, caminho.name
