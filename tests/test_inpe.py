"""INPE: PRODES por município e recorte, focos do satélite de referência, licença, contrato e linha de comando. As respostas da origem são
sintéticas, no formato das reais: nenhum teste usa rede."""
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

from pipeline import inpe, rede
from pipeline.contrato import ErroDeContrato

RAIZ = Path(__file__).resolve().parent.parent
REGRAS = inpe.carregar_regras()
PRODES, FOCOS = REGRAS["conjuntos"]["prodes"], REGRAS["conjuntos"]["focos"]
MEDICAO = json.loads((RAIZ / "docs" / "medicoes" / "resultados" / "inpe.json").read_text(encoding="utf-8"))
RO, MT, ACU, NOVO = "1100015", "5107875", "2400208", "5101837"
MUNICIPIOS = {RO: ("RO", "Alta Floresta D'Oeste"), MT: ("MT", "Sapezal"), ACU: ("RN", "Assú"), NOVO: ("MT", "Boa Esperança do Norte")}
ESTADOS = {"RO": "Rondônia", "MT": "Mato Grosso", "RN": "Rio Grande do Norte"}
# {recorte: {ano final: {código: km²}}}. Em cerrado, o período de 2010 a 2012 é um número só para dois anos.
AREAS = {"amazonia_floresta": {2024: {RO: 1.5, MT: 2.25}, 2025: {RO: 0.75}, 2026: {MT: 9.0}}, "cerrado": {2012: {MT: 8.0}, 2013: {MT: 3.0}}}
LISTAS = {"amazonia_floresta": [RO, MT], "cerrado": [MT, RO]}
# (foco_id, data, estado, município). Os nomes vêm em maiúsculas, com acento, e Assú vem com a grafia antiga.
FOCOS_DE = {2024: [("a", "2024-01-31 17:00:00", "RONDÔNIA", "ALTA FLORESTA D'OESTE"), ("b", "2024-09-01 17:10:00", "RONDÔNIA", "ALTA FLORESTA D'OESTE"),
                   ("c", "2024-09-30 16:10:00", "RONDÔNIA", "ALTA FLORESTA D'OESTE"), ("d", "2024-10-02 16:10:00", "RIO GRANDE DO NORTE", "AÇU")],
            2025: [("e", "2025-08-15 16:10:00", "MATO GROSSO", "SAPEZAL")]}
FAIXAS = [{"satelite": "NOAA-12", "inicio": "1998-05-01", "fim": "2002-07-03"}, {"satelite": "AQUA_M-T", "inicio": "2002-07-04", "fim": "2026-12-25"}]


def pequenas():
    """As regras com dois recortes, dois anos de focos e os totais do país de quatro municípios."""
    regras = copy.deepcopy(REGRAS)
    prodes, focos = regras["conjuntos"]["prodes"], regras["conjuntos"]["focos"]
    prodes["recortes"] = {n: prodes["recortes"][n] for n in AREAS}
    for nome, r in prodes["recortes"].items():
        r |= {"totais_km2": {a: sum(v.values()) for a, v in AREAS[nome].items()}, "base_ate": min(AREAS[nome]) - (2 if nome == "cerrado" else 1), "municipios": len(LISTAS[nome])}
        r.pop("notas_tecnicas_km2", None)
    focos["totais"] = {a: len(f) for a, f in FOCOS_DE.items()}
    focos["nomes_diferentes"] = {ACU: focos["nomes_diferentes"][ACU]}
    inpe.validar(regras)
    return regras


def arquivos_prodes(nome, regras):
    """(lugares, áreas) de um recorte, com o mapa inicial e uma unidade de conservação, que não é município."""
    r = regras["conjuntos"]["prodes"]["recortes"][nome]
    gid = {c: 100 + i for i, c in enumerate(LISTAS[nome])}
    uf = {s: 10 + i for i, s in enumerate(sorted({MUNICIPIOS[c][0] for c in LISTAS[nome]}))}
    lugares = {"lois": [{"gid": 1, "name": "uf", "loinames": [{"gid": g, "loiname": ESTADOS[s]} for s, g in uf.items()]},
                        {"gid": 2, "name": "mun", "loinames": [{"gid": g, "loiname": f"{MUNICIPIOS[c][1]}_{ESTADOS[MUNICIPIOS[c][0]]}", "codibge": int(c)} for c, g in gid.items()]}]}

    def periodo(inicio, fim, areas):
        por_uf = {}
        for c, v in areas.items():
            por_uf[MUNICIPIOS[c][0]] = por_uf.get(MUNICIPIOS[c][0], 0) + v
        lista = [(1, uf[s], v) for s, v in por_uf.items()] + [(2, gid[c], v) for c, v in areas.items()] + [(3, 999, 0.5)]
        return {"startDate": {"year": inicio, "month": 8, "day": 1}, "endDate": {"year": fim, "month": 7, "day": 31},
                "features": [{"loi": l, "loiname": g, "areas": [{"type": 1, "area": v}]} for l, g, v in lista]}

    periodos = [periodo(i, f, AREAS[nome][f]) for f, i in inpe.periodos(r).items()] + [periodo(1500, r["base_ate"], {MT: 700.0})]
    return lugares, {"name": r["nome_na_origem"], "clazz": "deforestation", "periods": periodos}


def zip_de_focos(ano, focos=None, cabecalho=None, membro="tmp/focos_br_ref_{ano}.csv", pais="Brasil"):
    linhas = [",".join(cabecalho or FOCOS["cabecalho"])]
    linhas += [f'hash{i},{i}, -10.123400, -50.987600,{quando},{pais},{estado},{nome},Amazônia' for i, quando, estado, nome in (FOCOS_DE[ano] if focos is None else focos)]
    pacote = io.BytesIO()
    with zipfile.ZipFile(pacote, "w") as z:
        z.writestr(membro.format(ano=ano), "\n".join(linhas) + "\n")
    return pacote.getvalue()


def estatisticas(focos_de=None):
    linhas = {}
    for ano, focos in (focos_de or FOCOS_DE).items():
        for _, quando, estado, _ in focos:
            linha = linhas.setdefault((ano, estado), dict.fromkeys(map(str, range(1, 13))))
            linha[str(int(quando[5:7]))] = (linha[str(int(quando[5:7]))] or 0) + 1
    # O ano em curso está sempre lá, e não é lido.
    linhas[2026, "RONDÔNIA"] = {"1": 77}
    return {"meta": {"faixas_de_satelite": copy.deepcopy(FAIXAS)},
            "historico_mensal": [{"ano": a, "estado": {"nome_estado": e.title()}, "bioma": {"nome_bioma": "Amazônia"}, "meses": m} for (a, e), m in linhas.items()]}


class Fonte:
    """Os três servidores do INPE. `prodes`, `estatisticas` e `paginas` podem ser estragados antes da coleta."""

    def __init__(self):
        self.regras, self.pedidos = pequenas(), []
        self.prodes = {n: arquivos_prodes(n, self.regras) for n in AREAS}
        self.focos = {a: zip_de_focos(a) for a in FOCOS_DE}
        self.estatisticas = estatisticas()
        licenca = '<a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a>'
        self.paginas = {PRODES["declarada_em"]: licenca, FOCOS["declarada_em"]: licenca, PRODES["raiz"] + "/last_update_date.json": json.dumps({"last_date": PRODES["atualizado_em"]}),
                        FOCOS["listagem"]: "".join(f'<a href="focos_br_ref_{a}.zip">focos_br_ref_{a}.zip</a>' for a in FOCOS_DE),
                        FOCOS["satelite"]["configuracao"]: "# comentário\npasta_do_satelite: \"aqua_m-t\"\ntroca_de_satelite:\n  disponivel: false\n"}

    def corpo(self, url):
        if url in self.paginas:
            return self.paginas[url].encode("utf-8")
        if url == FOCOS["satelite"]["estatisticas"]:
            return json.dumps(self.estatisticas).encode("utf-8")
        for nome, (lugares, areas) in self.prodes.items():
            arquivo = PRODES["recortes"][nome]["arquivo"]
            if url == f"{PRODES['raiz']}/config/loinames/{arquivo}.json":
                return json.dumps(lugares).encode("utf-8")
            if url == f"{PRODES['raiz']}/data/{arquivo}.json":
                return json.dumps(areas).encode("utf-8")
        return next((c for a, c in self.focos.items() if url == f"{FOCOS['listagem']}focos_br_ref_{a}.zip"), None)

    def __call__(self, url, **opcoes):
        self.pedidos.append(url)
        corpo = self.corpo(url)
        if corpo is None:
            return rede.Resposta(404, {}, b"", 0.1)
        return rede.Resposta(200, {"Content-Length": str(len(corpo)), "Last-Modified": "Thu, 15 Oct 2026 14:03:41 GMT"}, corpo, 0.1)

    def coletar(self, tmp_path, nome="saida"):
        return inpe.coletar(MUNICIPIOS, tmp_path / nome, self.regras, self)


def recusa(tmp_path, fonte, mensagem):
    """A coleta para com a mensagem, sem gravar nada."""
    with pytest.raises(ErroDeContrato, match=mensagem) as erro:
        fonte.coletar(tmp_path)
    assert not (tmp_path / "saida").exists()
    return str(erro.value)


def linhas(tmp_path, arquivo):
    return pq.read_table(tmp_path / "saida" / arquivo).to_pylist()


# --- Catálogo ------------------------------------------------------------------------------------------------------


def test_catalogo_nao_manda_publicar_mas_aceita():
    assert inpe.publicar_no_site(REGRAS) is False
    ligado = copy.deepcopy(REGRAS)
    ligado["publicacao"]["site"] = True
    inpe.validar(ligado)
    assert inpe.publicar_no_site(ligado) is True
    assert "inpe" not in (RAIZ / "catalogo" / "catalogo.yaml").read_text(encoding="utf-8").lower()


def _em(caminho, valor):
    def estragar(regras):
        *meio, ultimo = caminho.split("/")
        alvo = regras
        for c in meio:
            alvo = alvo[int(c) if c.isdigit() else c]
        alvo[int(ultimo) if ultimo.isdigit() else ultimo] = valor
    return estragar


P, F = "conjuntos/prodes", "conjuntos/focos"


@pytest.mark.parametrize("estragar, mensagem", [
    (_em("publicacao/pagina", True), "só aceita site"),
    (_em("publicacao/site", "sim"), "true ou false"),
    (_em("superficie/pasta", "../fora"), "superficie"),
    (_em("base/licenca/id", "CC-BY-4.0"), "CC-BY-SA-4.0"),
    (_em("base/licenca/compartilha_igual", False), "compartilha_igual"),
    (_em("base/licenca/alteracoes", ""), "alteracoes"),
    (_em("base/supressao/aplica", True), "aplica: false"),
    (_em("base/supressao/motivo", " "), "com o motivo"),
    (_em("fora_da_malha", {5101837: {"nome": "x", "motivo": "y"}}), "entre aspas"),
    (_em("conjuntos/deter", {}), "e mais nenhum"),
    (_em(f"{P}/atribuicao", "Tesouro Nacional"), "atribuicao ao INPE"),
    (_em(f"{P}/declarada_em", "https://exemplo.org/inpe.br/"), "declarada_em"),
    (_em(f"{P}/arquivo", "focos_satelite_referencia.parquet"), "não se misturam"),
    (_em(f"{P}/raiz", "https://inpe.br.exemplo.org/"), "raiz no INPE"),
    (_em(f"{P}/recortes/cerrado/arquivo", "prodes_legal_amazon"), "mesma área duas vezes"),
    (_em(f"{P}/recortes/cerrado/arquivo", "prodes_pampa"), "arquivo repetido"),
    (_em(f"{P}/recortes/cerrado/base_ate", 2002), "depois de base_ate"),
    (_em(f"{P}/recortes/cerrado/tolerancia_km2", 5), "tolerancia_km2"),
    (_em(f"{P}/recortes/cerrado/preliminares", {2024: "x"}), "só o último ano"),
    (_em(f"{P}/recortes/cerrado/notas_tecnicas_km2/2025", 7000), "pede o motivo em diferencas"),
    (_em(f"{P}/recortes/pampa/diferencas", {}), "pede o motivo em diferencas"),
    (_em(f"{F}/listagem", FOCOS["listagem"].replace("Brasil_sat_ref", "Brasil_todos_sats")), "satélite de referência"),
    (_em(f"{F}/satelite/pasta", "noaa-20"), "da mesma pasta"),
    (_em(f"{F}/totais", {2002: 321414, 2003: 341237}), "inteiro do satélite de referência"),
    (_em(f"{F}/totais", {2003: 1, 2005: 1}), "anos seguidos"),
    (_em(f"{F}/nomes_diferentes/2400208", {"inpe": "ASSÚ", "ibge": "Assú"}), "precisam diferir"),
    (_em("fora/deter", ""), "fora"),
    (_em("ressalvas", []), "ressalvas"),
])
def test_catalogo_errado_nao_valida(estragar, mensagem):
    regras = copy.deepcopy(REGRAS)
    estragar(regras)
    with pytest.raises(inpe.ErroDeRegras, match=mensagem):
        inpe.validar(regras)


# --- PRODES --------------------------------------------------------------------------------------------------------


def test_prodes_tem_uma_linha_por_municipio_recorte_e_periodo_e_zero_e_zero(tmp_path):
    resumo = Fonte().coletar(tmp_path)
    assert [tuple(l.values()) for l in linhas(tmp_path, "prodes.parquet")] == [
        (RO, "amazonia_floresta", 2024, 1, 1.5), (RO, "amazonia_floresta", 2025, 1, 0.75), (RO, "cerrado", 2012, 2, 0.0), (RO, "cerrado", 2013, 1, 0.0),
        (MT, "amazonia_floresta", 2024, 1, 2.25), (MT, "amazonia_floresta", 2025, 1, 0.0), (MT, "cerrado", 2012, 2, 8.0), (MT, "cerrado", 2013, 1, 3.0)]
    cerrado = resumo["conjuntos"]["prodes"]["recortes"]["cerrado"]
    assert cerrado["anos"]["2012"] == {"anos_no_periodo": 2, "total_km2": 8.0, "municipios_com_area": 1, "ufs_km2": {"MT": 8.0}}


def test_periodo_de_dois_anos_nao_e_dividido_e_o_mapa_inicial_nao_entra(tmp_path):
    """O painel do INPE divide 8 km² em 4 e 4. Aqui sai um número, com quantos anos ele cobre."""
    Fonte().coletar(tmp_path)
    do_mt = {l["ano"]: l for l in linhas(tmp_path, "prodes.parquet") if l["codigo"] == MT and l["recorte"] == "cerrado"}
    assert set(do_mt) == {2012, 2013} and (do_mt[2012]["incremento_km2"], do_mt[2012]["anos_no_periodo"]) == (8.0, 2)


def test_ano_preliminar_e_conferido_mas_nao_vira_linha(tmp_path):
    """Em 2026, a Amazônia só foi analisada em parte: o zero de um município não analisado seria falso."""
    resumo = Fonte().coletar(tmp_path)
    assert not [l for l in linhas(tmp_path, "prodes.parquet") if l["ano"] == 2026]
    assert "271 dos 516" in resumo["conjuntos"]["prodes"]["recortes"]["amazonia_floresta"]["anos"]["2026"]["preliminar"]


def test_municipio_fora_do_recorte_nao_tem_linha(tmp_path):
    Fonte().coletar(tmp_path)
    assert {l["codigo"] for l in linhas(tmp_path, "prodes.parquet")} == {RO, MT}


def _municipio(campo, valor):
    return lambda lugares, areas: lugares["lois"][1]["loinames"][0].update({campo: valor})


def _periodo(funcao):
    return lambda lugares, areas: funcao(areas["periods"])


def _area(valor):
    def estragar(periodos):
        feicao = next(f for f in periodos[0]["features"] if f["loi"] == 2)
        feicao["areas"][0]["area"] = valor
    return _periodo(estragar)


@pytest.mark.parametrize("estragar, mensagem", [
    (_municipio("codibge", 9999999), "município fora da DTB"),
    (_municipio("codibge", int(NOVO)), "fora da malha"),
    (_municipio("codibge", int(RO)), "UF diferente da DTB"),
    (_municipio("loiname", "Sapezal_Acre"), "UF diferente da DTB"),
    (lambda l, a: l["lois"][1]["loinames"].pop(), "1 municípios na lista"),
    (lambda l, a: l["lois"][1]["loinames"].append(l["lois"][1]["loinames"][0]), "município repetido"),
    (lambda l, a: l["lois"][0]["loinames"][0].update(loiname="Guanabara"), "UF desconhecida"),
    (lambda l, a: l.pop("lois"), "lista de lugares mudou de forma"),
    (lambda l, a: a.update(name="DETER CERRADO"), "diz ser 'DETER CERRADO'"),
    (lambda l, a: a.update(clazz="deforestation_rates"), "deforestation_rates"),
    (_area(-1.0), "não é número positivo"), (_area("8,0"), "não é número positivo"), (_area(True), "não é número positivo"),
    (_area(8.5), "soma dos municípios diferente da UF"),
    (_periodo(lambda p: p[0]["features"][-2]["areas"].append({"type": 2, "area": 1.0})), "mudou de forma"),
    (_periodo(lambda p: p[0]["features"].append(p[0]["features"][0])), "lugar repetido"),
    (_periodo(lambda p: p[0]["features"].append({"loi": 2, "loiname": 555, "areas": [{"type": 1, "area": 1.0}]})), "não está na lista"),
    # Menos que a tolerância: a soma dos municípios não a pega, e a página não aceitaria.
    (lambda l, a: (l["lois"][0]["loinames"].append({"gid": 99, "loiname": "Acre"}), a["periods"][0]["features"].append({"loi": 1, "loiname": 99, "areas": [{"type": 1, "area": 0.004}]})),
     "UF sem município no recorte.*AC em 2012"),
    (_periodo(lambda p: p[0]["startDate"].update(month=1)), "agosto a julho"),
    (_periodo(lambda p: p[0]["startDate"].update(year=2011)), r"períodos mudaram: \[2012\]"),
    (_periodo(lambda p: p.pop(0)), r"períodos mudaram: \[2012\]"),
    (_periodo(lambda p: p.append({**p[1], "startDate": {"year": 2013, "month": 8, "day": 1}, "endDate": {"year": 2014, "month": 7, "day": 31}})), r"períodos mudaram: \[2014\]"),
    (_periodo(lambda p: p.pop()), "falta o mapa inicial"),
])
def test_prodes_fora_do_contrato_reprova(tmp_path, estragar, mensagem):
    fonte = Fonte()
    estragar(*fonte.prodes["cerrado"])
    recusa(tmp_path, fonte, mensagem)


def test_total_do_prodes_diferente_do_catalogo_reprova(tmp_path):
    """Município e UF mudam juntos numa revisão: só o total medido mostra."""
    fonte = Fonte()
    for f in fonte.prodes["cerrado"][1]["periods"][0]["features"][:2]:
        f["areas"][0]["area"] = 8.1
    recusa(tmp_path, fonte, r"total diferente do catálogo.*2012: 8\.10 e 8\.00")


def test_prodes_atualizado_reprova_ate_medir_de_novo(tmp_path):
    fonte = Fonte()
    fonte.paginas[PRODES["raiz"] + "/last_update_date.json"] = '{"last_date":"2027-03-10"}'
    assert "medir_inpe.py" in recusa(tmp_path, fonte, "atualizado em 2027-03-10")


def test_resposta_que_nao_e_json_reprova(tmp_path):
    fonte = Fonte()
    fonte.paginas[PRODES["raiz"] + "/last_update_date.json"] = "<html>manutenção</html>"
    recusa(tmp_path, fonte, "não mandou um JSON")


# --- Focos ---------------------------------------------------------------------------------------------------------


def test_focos_tem_todo_municipio_em_todo_ano_com_o_total_e_os_meses(tmp_path):
    Fonte().coletar(tmp_path)
    lidos = {(l["codigo"], l["ano"]): l for l in linhas(tmp_path, "focos_satelite_referencia.parquet")}
    assert sorted(lidos) == [(c, a) for c in sorted(MUNICIPIOS) for a in (2024, 2025)]
    alta = lidos[RO, 2024]
    assert (alta["focos_ano"], alta["focos_01"], alta["focos_09"], alta["focos_10"]) == (3, 1, 2, 0)
    # Sem foco é zero.
    assert set(list(lidos[RO, 2025].values())[2:]) == {0}


def test_nome_antigo_vai_para_o_codigo_certo_e_fora_da_malha_fica_nulo(tmp_path):
    resumo = Fonte().coletar(tmp_path)
    lidos = {(l["codigo"], l["ano"]): l for l in linhas(tmp_path, "focos_satelite_referencia.parquet")}
    assert lidos[ACU, 2024]["focos_10"] == 1
    assert set(list(lidos[NOVO, 2025].values())[2:]) == {None}
    assert resumo["conjuntos"]["focos"]["correspondencia"] == {"nomes_diferentes": 1, "fora_da_malha": [NOVO]}


def test_nome_desconhecido_reprova_em_vez_de_adivinhar(tmp_path):
    fonte = Fonte()
    fonte.focos[2025] = zip_de_focos(2025, [("e", "2025-08-15 16:10:00", "MATO GROSSO", "SAPESAL")])
    recusa(tmp_path, fonte, "SAPESAL, MATO GROSSO")
    # O nome existe, mas em outra UF.
    fonte.focos[2025] = zip_de_focos(2025, [("e", "2025-08-15 16:10:00", "RONDÔNIA", "SAPEZAL")])
    recusa(tmp_path, fonte, "SAPEZAL, RONDÔNIA")


def test_municipio_novo_que_aparece_reprova(tmp_path):
    fonte = Fonte()
    fonte.focos[2025] = zip_de_focos(2025, [("e", "2025-08-15 16:10:00", "MATO GROSSO", "BOA ESPERANÇA DO NORTE")])
    recusa(tmp_path, fonte, "fora da malha")


def test_excecao_de_nome_precisa_valer(tmp_path):
    casos = (({"9999999": {"inpe": "A", "ibge": "B"}}, "não é o da DTB"), ({ACU: {"inpe": "AÇU", "ibge": "Açu do Norte"}}, "não é o da DTB"),
             ({MT: {"inpe": "BOA ESPERANÇA DO NORTE", "ibge": "Sapezal"}}, "a DTB já tem na UF"))
    for nomes, mensagem in casos:
        with pytest.raises(ErroDeContrato, match=mensagem):
            inpe.Correspondencia(MUNICIPIOS, nomes, {})
    fonte = Fonte()
    fonte.regras["conjuntos"]["focos"]["nomes_diferentes"][MT] = {"inpe": "SAPEZAL VELHO", "ibge": "Sapezal"}
    recusa(tmp_path, fonte, "não aparecem em ano nenhum.*5107875")


@pytest.mark.parametrize("opcoes, mensagem", [
    ({"cabecalho": [*FOCOS["cabecalho"][:-1], "satelite"]}, "as colunas mudaram"),
    ({"membro": "outro.csv"}, "esperava só focos_br_ref_2025.csv"),
    ({"pais": "Bolivia"}, "foco de outro país"),
    ({"focos": [("e", "2024-08-15 16:10:00", "MATO GROSSO", "SAPEZAL")]}, "data de outro ano"),
    ({"focos": [("e", "2025-13-15 16:10:00", "MATO GROSSO", "SAPEZAL")]}, "data de outro ano"),
    ({"focos": [("e", "2025-08-15 16:10:00", "MATO GROSSO", "SAPEZAL")] * 2}, "foco_id repetido"),
    ({"focos": [("e", "2025-07-15 16:10:00", "MATO GROSSO", "SAPEZAL")]}, r"MT em 07/2025: 1 e 0"),
    ({"focos": [("e", "2025-08-15 16:10:00", "MATO GROSSO", "SAPEZAL"), ("f", "2025-08-15 16:10:00", "MATO GROSSO", "SAPEZAL")]}, r"MT em 08/2025: 2 e 1"),
])
def test_focos_fora_do_contrato_reprova(tmp_path, opcoes, mensagem):
    fonte = Fonte()
    fonte.focos[2025] = zip_de_focos(2025, **opcoes)
    recusa(tmp_path, fonte, mensagem)


def test_arquivo_de_focos_estragado_ou_cortado_reprova(tmp_path):
    fonte = Fonte()
    fonte.focos[2025] = b"<html>manutencao</html>"
    recusa(tmp_path, fonte, "não abre")
    fonte = Fonte()

    def cortada(url, **opcoes):
        r = fonte(url, **opcoes)
        return rede.Resposta(200, {"Content-Length": str(len(r.corpo) + 1)}, r.corpo, 0.1) if url.endswith("_2025.zip") else r

    with pytest.raises(ErroDeContrato, match="bytes recebidos de"):
        inpe.coletar(MUNICIPIOS, tmp_path / "saida", fonte.regras, cortada)
    assert not (tmp_path / "saida").exists()


def test_revisao_de_focos_nas_duas_publicacoes_ainda_e_pega_pelo_catalogo(tmp_path):
    fonte, novos = Fonte(), {**FOCOS_DE, 2025: [*FOCOS_DE[2025], ("f", "2025-08-16 16:10:00", "MATO GROSSO", "SAPEZAL")]}
    fonte.focos[2025], fonte.estatisticas = zip_de_focos(2025, novos[2025]), estatisticas(novos)
    recusa(tmp_path, fonte, "total diferente do catálogo.*2 e 1")


def test_ano_novo_ou_que_sumiu_da_listagem_reprova(tmp_path):
    fonte = Fonte()
    fonte.paginas[FOCOS["listagem"]] += '<a href="focos_br_ref_2026.zip">x</a>'
    recusa(tmp_path, fonte, r"não conhece: \[2026\]")
    fonte.paginas[FOCOS["listagem"]] = '<a href="focos_br_ref_2025.zip">x</a>'
    recusa(tmp_path, fonte, r"não tem mais os anos \[2024\]")


# --- Satélite de referência ----------------------------------------------------------------------------------------


def test_troca_do_satelite_de_referencia_reprova(tmp_path):
    """O INPE já deixou pronta a troca do AQUA pelo NOAA-20, que vê de 6 a 7 vezes mais focos. No dia em que ela valer, a coleta para."""
    fonte = Fonte()
    configuracao = FOCOS["satelite"]["configuracao"]
    fonte.paginas[configuracao] = fonte.paginas[configuracao].replace("aqua_m-t", "noaa-20")
    assert "não se comparam" in recusa(tmp_path, fonte, "passou de 'aqua_m-t' para 'noaa-20'")


@pytest.mark.parametrize("faixas", [
    [FAIXAS[0], {**FAIXAS[1], "fim": "2025-06-30"}, {"satelite": "NOAA-20", "inicio": "2025-07-01", "fim": "2026-12-25"}],
    [FAIXAS[0], {**FAIXAS[1], "fim": "2025-06-30"}],
    [FAIXAS[0], {**FAIXAS[1], "satelite": "NPP-375"}],
    [FAIXAS[0], {**FAIXAS[1], "inicio": "2024-07-04"}],
])
def test_mais_de_um_satelite_nos_anos_coletados_reprova(tmp_path, faixas):
    fonte = Fonte()
    fonte.estatisticas["meta"]["faixas_de_satelite"] = faixas
    recusa(tmp_path, fonte, "esperava só o AQUA_M-T")


def test_satelite_que_nao_da_para_ler_reprova(tmp_path):
    fonte = Fonte()
    fonte.estatisticas["meta"] = {}
    recusa(tmp_path, fonte, "não foi possível ler qual é o satélite")


def test_so_a_pasta_do_satelite_de_referencia_e_pedida_e_nada_do_deter(tmp_path):
    fonte = Fonte()
    fonte.coletar(tmp_path)
    assert all(re.match(r"https://(terrabrasilis\.dpi|dataserver-coids|data)\.inpe\.br/", u) for u in fonte.pedidos)
    for proibido in ("todos_sats", "deter", "geoserver", "legal_amazon", "rates", "mensal", "diario"):
        assert not [u for u in fonte.pedidos if proibido in u.lower()], proibido


# --- PRODES, focos e DETER não se misturam -------------------------------------------------------------------------


def test_cada_conjunto_no_seu_arquivo_com_a_unidade_no_nome_da_coluna(tmp_path):
    resumo = Fonte().coletar(tmp_path)
    assert sorted(a.name for a in (tmp_path / "saida").iterdir()) == ["focos_satelite_referencia.parquet", "inpe.json", "licenca.txt", "prodes.parquet"]
    prodes, focos = (pq.read_schema(tmp_path / "saida" / n).names for n in ("prodes.parquet", "focos_satelite_referencia.parquet"))
    assert prodes == ["codigo", "recorte", "ano", "anos_no_periodo", "incremento_km2"]
    assert focos == ["codigo", "ano", "focos_ano", *(f"focos_{m:02d}" for m in range(1, 13))]
    assert set(resumo["conjuntos"]) == {"prodes", "focos"} and [r["unidade"] for r in resumo["conjuntos"].values()] == ["km²", "focos"]
    # DETER fica de fora, com o motivo escrito no que sai.
    assert "alerta" in resumo["fora"]["deter"] and "duas vezes" in resumo["fora"]["deter"]
    assert "deter" not in {r for l in linhas(tmp_path, "prodes.parquet") for r in l["recorte"].split("_")}


def test_coordenada_e_identificador_de_foco_nao_saem_em_arquivo_nenhum(tmp_path):
    Fonte().coletar(tmp_path)
    for arquivo in (tmp_path / "saida").iterdir():
        bruto = arquivo.read_bytes().decode("latin-1")
        assert not [t for t in ("10.1234", "50.9876", "hash") if t in bruto], arquivo.name


# --- Licença -------------------------------------------------------------------------------------------------------


def test_licenca_vai_em_cada_parquet_com_a_atribuicao_do_seu_conjunto(tmp_path):
    Fonte().coletar(tmp_path)
    dentro = {}
    for nome, c in REGRAS["conjuntos"].items():
        m = {k.decode(): v.decode("utf-8") for k, v in pq.read_schema(tmp_path / "saida" / c["arquivo"]).metadata.items() if not k.startswith(b"ARROW")}
        dentro[nome] = m
        assert (m["conjunto"], m["licenca"], m["compartilha_igual"], m["atribuicao"]) == (nome, "CC-BY-SA-4.0", "true", c["atribuicao"])
        assert m["licenca_url"] == "https://creativecommons.org/licenses/by-sa/4.0/" and "modificados" in m["alteracoes"]
    assert dentro["focos"]["satelite_de_referencia"] == "AQUA_M-T" and "satelite_de_referencia" not in dentro["prodes"]
    assert dentro["focos"]["atribuicao"] != dentro["prodes"]["atribuicao"]


def test_aviso_da_licenca_e_resumo(tmp_path):
    resumo = Fonte().coletar(tmp_path)
    aviso = (tmp_path / "saida" / "licenca.txt").read_bytes().decode("utf-8")
    licenca = REGRAS["base"]["licenca"]
    for texto in (licenca["nome"], licenca["url"], licenca["alteracoes"], *(c[k] for c in REGRAS["conjuntos"].values() for k in ("arquivo", "atribuicao", "declarada_em"))):
        assert texto in aviso
    assert "\r" not in aviso and "pela mesma licença" in aviso
    assert resumo["base"]["licenca"] == licenca and licenca["compartilha_igual"] is True


@pytest.mark.parametrize("conjunto", ["prodes", "focos"])
def test_pagina_que_deixa_de_declarar_a_licenca_reprova(tmp_path, conjunto):
    fonte = Fonte()
    fonte.paginas[REGRAS["conjuntos"][conjunto]["declarada_em"]] = '<a href="https://creativecommons.org/licenses/by-nc/4.0/">nova</a>'
    recusa(tmp_path, fonte, "não aponta mais para a CC BY-SA 4.0")


# --- Saída ---------------------------------------------------------------------------------------------------------


def test_saida_ordenada_repetivel_e_com_o_sha_de_cada_arquivo(tmp_path):
    resumo = Fonte().coletar(tmp_path)
    Fonte().coletar(tmp_path, "outra")
    for nome, item in resumo["arquivos"].items():
        bruto = (tmp_path / "saida" / nome).read_bytes()
        assert (item["bytes"], item["sha256"]) == (len(bruto), rede.sha256(bruto)) and (tmp_path / "outra" / nome).read_bytes() == bruto
    assert json.loads((tmp_path / "saida" / "inpe.json").read_text(encoding="utf-8")) == resumo
    fonte = resumo["conjuntos"]["prodes"]["recortes"]["cerrado"]["fontes"]["areas"]
    assert fonte["url"].endswith("/data/prodes_cerrado.json") and re.fullmatch("[0-9a-f]{64}", fonte["sha256"]) and fonte["last_modified"]
    assert resumo["publicacao"] == {"site": False} and resumo["supressao"]["aplica"] is False and resumo["ressalvas"] == REGRAS["ressalvas"]


def test_arquivo_acima_do_limite_reprova_sem_gravar(tmp_path):
    fonte = Fonte()
    fonte.regras["superficie"]["maximo_bytes_por_arquivo"] = 100
    recusa(tmp_path, fonte, "acima do limite de 100")


# --- Linha de comando ----------------------------------------------------------------------------------------------


def test_publicacao_segue_o_catalogo_e_erro_de_regra_vai_para_stderr(tmp_path, monkeypatch, capsys):
    assert inpe.main(["publicacao"]) == 0
    assert capsys.readouterr().out == "publicar=false\n"
    texto, copia = (RAIZ / "catalogo" / "inpe.yaml").read_text(encoding="utf-8"), tmp_path / "inpe.yaml"
    monkeypatch.setattr(inpe, "CATALOGO", copia)
    copia.write_text(texto.replace("{ site: false }", "{ site: true }"), encoding="utf-8")
    assert inpe.main(["publicacao"]) == 0 and capsys.readouterr().out == "publicar=true\n"
    copia.write_text(texto.replace("{ site: false }", "{ site: talvez }"), encoding="utf-8")
    assert inpe.main(["publicacao"]) == 1
    saida = capsys.readouterr()
    assert saida.out == "" and "true ou false" in saida.err


def test_alcance_nunca_termina_com_erro(tmp_path, monkeypatch):
    def pedir(url, **opcoes):
        if url.endswith(".zip"):
            assert opcoes["cabecalhos"] == {"Range": "bytes=0-1023"}
            raise rede.ErroDeRede("não respondeu")
        return rede.Resposta(200, {}, b"x", 0.25)
    monkeypatch.setattr(inpe.rede, "pedir", pedir)
    assert inpe.main(["alcance", "--saida", str(tmp_path / "medicao" / "alcance.json")]) == 0
    rotas = json.loads((tmp_path / "medicao" / "alcance.json").read_text(encoding="utf-8"))
    assert set(rotas) == set(inpe.ROTAS) and rotas["prodes_data"]["status"] == 200 and rotas["focos_arquivo"]["erro"] == "não respondeu"


def test_alcance_testa_os_enderecos_do_catalogo():
    urls = {u for u, _ in inpe.ROTAS.values()}
    assert {PRODES["declarada_em"], FOCOS["declarada_em"], FOCOS["listagem"], FOCOS["satelite"]["configuracao"], FOCOS["satelite"]["estatisticas"],
            PRODES["raiz"] + "/last_update_date.json"} <= urls


def test_coletar_pela_linha_de_comando(tmp_path, monkeypatch, capsys):
    fonte = Fonte()
    monkeypatch.setattr(inpe.rede, "pedir", fonte)
    monkeypatch.setattr(inpe, "carregar_regras", lambda: fonte.regras)
    dtb = tmp_path / "ibge.json"
    dtb.write_text(json.dumps({"municipios": [{"codigo": c, "uf": u, "nome": n} for c, (u, n) in MUNICIPIOS.items()]}), encoding="utf-8")
    assert inpe.main(["coletar", "--municipios", str(dtb), "--saida", str(tmp_path / "saida")]) == 0
    saida = capsys.readouterr().out
    # O último ano que virou linha, e não o preliminar.
    assert "PRODES, Floresta no bioma Amazônia: 2 municípios, 0.75 km² em 2025" in saida and "Focos em 2024: 4, em 2 municípios" in saida and "prodes.parquet: 8 linhas" in saida
    fonte.paginas.clear()
    assert inpe.main(["coletar", "--municipios", str(dtb), "--saida", str(tmp_path / "saida")]) == 1
    assert "::error title=INPE, ErroDeContrato::" in capsys.readouterr().out


# --- Medição e workflow --------------------------------------------------------------------------------------------


def test_catalogo_e_o_que_a_medicao_achou():
    """Períodos, totais, municípios, notas técnicas, focos por ano e nomes do catálogo são os do resultado versionado."""
    medido = MEDICAO["prodes"]
    assert medido["atualizado_em"] == PRODES["atualizado_em"] and set(medido["recortes"]) == {*PRODES["recortes"], "amazonia_legal"}
    for nome, r in PRODES["recortes"].items():
        m = medido["recortes"][nome]
        assert m["municipios"] == r["municipios"] and m["codigos_fora_da_dtb"] == [] and m["maior_diferenca_numa_uf_depois_do_mapa_inicial_km2"] <= r["tolerancia_km2"], nome
        anos = {int(a): v for a, v in m["anos"].items() if v["desde"] != 1500}
        assert {a: v["desde"] for a, v in anos.items()} == inpe.periodos(r), nome
        assert all(abs(v["total_km2"] - r["totais_km2"][a]) <= inpe.ARREDONDAMENTO for a, v in anos.items()), nome
        assert {int(a): v["nota_km2"] for a, v in medido["notas_tecnicas"].get(nome, {}).items()} == r.get("notas_tecnicas_km2", {}), nome
    focos = MEDICAO["focos"]
    assert {int(a): v["focos"] for a, v in focos["anos"].items()} == FOCOS["totais"] and focos["colunas_do_arquivo_anual"] == [FOCOS["cabecalho"]]
    assert {c: {k: n[k] for k in ("inpe", "ibge")} for c, n in focos["correspondencia"]["nomes_diferentes"].items()} == FOCOS["nomes_diferentes"]
    assert focos["correspondencia"]["nunca_vistos"] == list(MEDICAO["prodes"]["cobertura"]["em_nenhum"]) == list(REGRAS["fora_da_malha"])


def test_medicao_sustenta_o_satelite_de_referencia_a_licenca_e_o_deter_fora():
    focos = MEDICAO["focos"]
    assert all(v["ufs_e_meses_diferentes"] == 0 and v["focos"] == v["oficial"] for v in focos["anos"].values())
    vezes = {a: v["todos_os_satelites"] for a, v in focos["anos"].items() if "todos_os_satelites" in v}
    assert all(v["aqua_m-t_igual_ao_arquivo_de_referencia"] for v in vezes.values()) and vezes["2003"]["vezes_o_de_referencia"] < 3 and round(vezes["2024"]["vezes_o_de_referencia"]) == 29
    assert focos["satelite_de_referencia"]["pasta_em_uso"] == FOCOS["satelite"]["pasta"]
    assert all(any(inpe.CC_BY_SA in u for u in l["aponta_para"]) and l["texto"] for l in MEDICAO["licencas"].values())
    assert MEDICAO["deter"]["amazonia"]["tem_codigo_do_ibge"] is True and MEDICAO["deter"]["cerrado"]["tem_codigo_do_ibge"] is False
    assert MEDICAO["parquets"]["prodes"]["diferentes"] == MEDICAO["parquets"]["focos"]["diferentes"] == 0


def script_da_medicao():
    spec = importlib.util.spec_from_file_location("medir_inpe", RAIZ / "docs" / "medicoes" / "medir_inpe.py")
    medir = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(medir)
    return medir


def test_script_da_medicao_ve_linha_repetida_nulo_indevido_e_linha_que_falta(tmp_path, monkeypatch):
    medir = script_da_medicao()
    monkeypatch.setattr(medir, "ANOS", range(2024, 2026))
    M, fora = dict.fromkeys(("1100015", "3548500", "5101837")), ["5101837"]
    pq.write_table(pa.table({"codigo": ["1100015"], "recorte": ["cerrado"], "ano": [2024], "anos_no_periodo": [1], "incremento_km2": [2.5]}), tmp_path / "prodes.parquet")
    linha = lambda c, a, meses: {"codigo": c, "ano": a, "focos_ano": None if meses is None else sum(meses)} | {f"focos_{m:02d}": None if meses is None else meses[m - 1] for m in range(1, 13)}
    zero = [0] * 12
    certas = [linha("1100015", 2024, [3, *zero[1:]]), linha("1100015", 2025, zero), linha("3548500", 2024, zero), linha("3548500", 2025, zero),
              linha("5101837", 2024, None), linha("5101837", 2025, None)]
    def diferentes(linhas):
        pq.write_table(pa.Table.from_pylist(linhas), tmp_path / "focos_satelite_referencia.parquet")
        return medir.conferir_parquets(tmp_path, M, {("1100015", "cerrado", 2024): (1, 2.5)}, {("1100015", 2024, 1): 3}, fora)["focos"]["diferentes"]
    assert diferentes(certas) == 0
    assert diferentes([*certas[:3], certas[2], *certas[4:]]) > 0                                # Santos, 2024 duas vezes, e 2025 nenhuma: as linhas e a soma batem
    assert diferentes([*certas[:3], linha("3548500", 2025, None), *certas[4:]]) > 0             # nulo no lugar do zero de quem está na malha
    assert diferentes([*certas[:5], linha("5101837", 2025, zero)]) > 0                          # zero em quem o INPE não olhou
    assert diferentes(certas[:5]) > 0
    # No PRODES, a linha repetida conta mesmo quando a última é a certa.
    pq.write_table(pa.table({"codigo": ["1100015"] * 2, "recorte": ["cerrado"] * 2, "ano": [2024] * 2, "anos_no_periodo": [1] * 2, "incremento_km2": [9.9, 2.5]}), tmp_path / "prodes.parquet")
    lido = medir.conferir_parquets(tmp_path, M, {("1100015", "cerrado", 2024): (1, 2.5)}, {}, fora)["prodes"]
    assert lido["repetidas"] == 1 and lido["diferentes"] > 0
    assert MEDICAO["parquets"]["prodes"]["repetidas"] == 0


def test_script_da_medicao_confere_os_focos_com_os_municipios_que_o_inpe_nunca_viu(tmp_path, monkeypatch):
    """O que focos() devolve, no formato da medição versionada, chega a conferir_parquets pela linha de comando."""
    medir, recebido = script_da_medicao(), {}
    for nome, saida in (("licencas", {}), ("prodes", ({}, {"p": 1})), ("deter", {}), ("focos", (MEDICAO["focos"], {"f": 1}))):
        monkeypatch.setattr(medir, nome, lambda *a, saida=saida: saida)
    monkeypatch.setattr(medir, "conferir_parquets", lambda pasta, M, do_prodes, dos_focos, fora_da_malha: recebido.update(p=do_prodes, f=dos_focos, fora=fora_da_malha) or {})
    (tmp_path / "ibge.json").write_text('{"municipios": [{"codigo": "5101837"}]}', encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["medir_inpe.py", "--municipios", str(tmp_path / "ibge.json"), "--trabalho", str(tmp_path / "t"), "--saida", str(tmp_path / "s.json"), "--parquet", str(tmp_path)])
    medir.main()
    assert recebido == {"p": {"p": 1}, "f": {"f": 1}, "fora": ["5101837"]}


def test_script_da_medicao_conta_lugar_sem_uf_e_uf_que_so_a_nota_tem():
    medir = script_da_medicao()
    M = {"1302603": {"uf_nome": "Amazonas"}, "3548500": {"uf_nome": "São Paulo"}}
    assert medir.uf_diferente({1: ("1302603", "Manaus", "Amazonas"), 2: ("3548500", "Santos", "São Paulo")}, M, True) == 0
    assert medir.uf_diferente({1: ("1302603", "", "Manaus"), 2: ("3548500", "Santos", "Amazonas")}, M, True) == 2
    # A cidade com o nome do estado, sem a UF, também conta. E um recorte inteiro sem ela não passa em branco.
    M |= {"3550308": {"uf_nome": "São Paulo"}}
    assert medir.uf_diferente({1: ("3550308", "", "São Paulo")}, M, True) == 1
    # Na Amazônia Legal, nenhum nome traz a UF.
    assert medir.uf_diferente({1: ("1302603", "", "Manaus")}, M, False) == 0
    assert medir.maior_diferenca({"MG": 240.01, "SP": 7.54}, {"MG": 240.0, "SP": 7.54}) == pytest.approx(0.01)
    assert medir.maior_diferenca({"MG": 240.01, "SP": 7.54}, {"SP": 7.54}) == 240.01 and medir.maior_diferenca({"SP": 7.54}, {"SP": 7.54, "CE": 3.0}) == 3.0


def test_script_da_medicao_abre_sem_rede_e_normaliza_como_a_coleta():
    medir = script_da_medicao()
    assert all(medir.norm(n) == inpe.normalizar(n) for n in ("Olho d'Água", "SÃO THOMÉ DAS LETRAS", "Alta Floresta D'Oeste"))
    assert set(filter(None, medir.RECORTES.values())) == set(PRODES["recortes"])


def test_medicao_no_runner_e_manual_so_le_e_nao_guarda_a_origem():
    texto = (RAIZ / ".github" / "workflows" / "inpe-medicao.yml").read_text(encoding="utf-8")
    w = yaml.safe_load(texto)
    assert w[True] == {"workflow_dispatch": None}                     # o YAML lê a chave "on" como true
    assert w["permissions"] == {"contents": "read"} and w["concurrency"] == {"group": "inpe-medicao", "cancel-in-progress": False}
    (job,) = w["jobs"].values()
    assert job["runs-on"] == "ubuntu-latest" and "permissions" not in job and job["timeout-minutes"] <= 20
    comandos = "\n".join(p.get("run", "") for p in job["steps"])
    onde = [comandos.index(c) for c in ("pip install -r requirements.txt", "pipeline.inpe alcance --saida build/medicao/alcance.json", "pipeline coletar --saida build/coleta",
                                        "pipeline.inpe coletar --municipios build/coleta/ibge.json --saida build/inpe\n")]
    assert onde == sorted(onde) and "/usr/bin/time -v" in comandos and "requirements-sih" not in texto
    for proibido in ("schedule:", "deploy-pages", "upload-pages", "git push", "gh release", "secrets.", "github.token", "continue-on-error", "${{", "actions/cache", "matrix",
                     ".zip", ".csv", "curl"):
        assert proibido not in texto, proibido
    (artefato,) = [p for p in job["steps"] if "upload-artifact" in p.get("uses", "")]
    assert artefato["if"] == "always()"
    # A licença acompanha os arquivos aonde eles forem.
    assert artefato["with"]["path"].split() == ["build/medicao/alcance.json", *(f"build/inpe/{n}" for n in ("inpe.json", "prodes.parquet", "focos_satelite_referencia.parquet", "licenca.txt"))]


def test_fora_a_medicao_e_o_publicar_nenhum_workflow_coleta_o_inpe():
    """No Publicar, a coleta depende do catálogo (test_inpe_isolada.py)."""
    for caminho in (RAIZ / ".github" / "workflows").glob("*.yml"):
        if caminho.name not in ("inpe-medicao.yml", "publicar.yml"):
            texto = caminho.read_text(encoding="utf-8")
            assert "pipeline.inpe" not in texto and "build/inpe" not in texto, caminho.name


def test_dependencias_nao_cresceram():
    """O PRODES por município vem pronto do INPE: nada aqui precisa de biblioteca de mapas."""
    texto = "".join((RAIZ / n).read_text(encoding="utf-8").lower() for n in ("requirements.txt", "requirements-sih.txt"))
    assert not [p for p in ("geopandas", "shapely", "fiona", "gdal", "rasterio", "pyproj") if p in texto]
