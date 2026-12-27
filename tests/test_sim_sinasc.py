"""SIM e SINASC (pipeline/sim_sinasc.py): catálogo, medição da fonte, residência, código de 6 para 7 dígitos, supressão e os dois
motores, ano preliminar, contrato, privacidade, cache, arquivos, linha de comando e workflow.

A origem é montada aqui, no formato dos arquivos do OpenDataSUS e do FTP do DATASUS, com registros inventados. Sem rede. Os testes que
coletam precisam de requirements-sih.txt; os outros, só de requirements.txt.
"""
import ast
import copy
import csv
import ftplib
import functools
import hashlib
import importlib.util
import io
import json
import re
import struct
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from conftest import catalogo_com_chave, resposta

from pipeline import catalogo, dtb, rede, sim_sinasc
from pipeline.contrato import ErroDeContrato

RAIZ = Path(__file__).resolve().parent.parent
REAIS = sim_sinasc.carregar_regras()
MEDIDO = json.loads((RAIZ / "docs" / "medicoes" / "resultados" / "sim_sinasc.json").read_text(encoding="utf-8"))
AGORA = datetime(2026, 12, 25, 6, 0, tzinfo=timezone.utc)
SISTEMA = {"obitos": "sim", "nascidos_vivos": "sinasc"}
SANTOS, SAO_PAULO, BORA, VAZIO, BRASILIA, NOVO = "3548500", "3550308", "3507209", "3500105", "5300108", "5101837"
MUNICIPIOS = {SANTOS: "SP", BORA: "SP", VAZIO: "SP", "3550308": "SP", "3509502": "SP", BRASILIA: "DF", NOVO: "MT", "5107925": "MT", "5103403": "MT",
              "1100205": "RO", "1100015": "RO", "1100023": "RO"}
ANOS, FECHADOS = (2022, 2023, 2024, 2025), (2022, 2023, 2024)
# Só existem nas colunas que ninguém deve ler. Se uma aparece num arquivo, no log ou num erro, um registro vazou.
PESSOAIS = ("31121931", "X959*MARCA", "7654321", "FULANA DE TAL")
DATA_S3 = "Mon, 31 Aug 2026 19:32:18 GMT"

precisa_dos_motores = pytest.mark.skipif(any(importlib.util.find_spec(m) is None for m in ("numpy", "pandas", "scipy", "datasus_dbc")),
                                         reason="precisa de requirements-sih.txt")


# --- A origem de mentira --------------------------------------------------------------------------------------


COLUNAS = {"obitos": ["contador", "TIPOBITO", "DTOBITO", "DTNASC", "SEXO", "CODMUNRES", "CODESTAB", "CODMUNOCOR", "LINHAA", "ATESTANTE"],
           "nascidos_vivos": ["contador", "CODESTAB", "CODMUNNASC", "CODMUNRES", "DTNASC", "DTNASCMAE", "SEXO", "CODPAISRES", "LINHAA", "ATESTANTE"]}


def quantos(nome, ano):
    """{código de 7 dígitos: registros}. Borá tem 3, menos em 2023, quando tem 9; o município novo só aparece no ano dele."""
    base = {SANTOS: 60, BORA: 9 if ano == 2023 else 3, "3550308": 80, "3509502": 24, BRASILIA: 40, "5107925": 36, "5103403": 30, "1100205": 25, "1100015": 12, "1100023": 13}
    base = {c: n + (ano - 2022) * 2 if n > 20 else n for c, n in base.items()}
    return base | ({NOVO: 12} if ano >= {"obitos": 2025, "nascidos_vivos": 2024}[nome] else {})


def registros(nome, ano, meses=12, contagem=None, ignorada=6):
    """Um por pessoa. As datas passam por todos os meses e por dias de um e de dois dígitos, e a ocorrência é sempre em outro lugar."""
    linhas, contagem = [], quantos(nome, ano) if contagem is None else contagem
    for codigo in [c for c, n in contagem.items() for _ in range(n)] + ["3500000"] * ignorada:
        i = len(linhas)
        data = f"{1 + i % 28:02d}{1 + i % meses:02d}{ano}"
        linha = {"contador": str(i + 1), "DTOBITO": data, "DTNASC": data if nome == "nascidos_vivos" else PESSOAIS[0], "DTNASCMAE": PESSOAIS[0], "SEXO": "1", "TIPOBITO": "2",
                 "CODMUNRES": codigo[:6], "CODMUNOCOR": "355030", "CODMUNNASC": "355030", "CODESTAB": PESSOAIS[2], "LINHAA": PESSOAIS[1], "ATESTANTE": PESSOAIS[3], "CODPAISRES": "1"}
        linhas.append({c: linha[c] for c in COLUNAS[nome]})
    return linhas


def em_csv(linhas, colunas, aspas=True):
    texto = io.StringIO(newline="")
    escritor = csv.writer(texto, delimiter=";", lineterminator="\r\n", quoting=csv.QUOTE_ALL if aspas else csv.QUOTE_MINIMAL)
    escritor.writerow(colunas)
    escritor.writerows([l.get(c, "") for c in colunas] for l in linhas)
    return texto.getvalue().encode("latin-1")


def zipar(corpo, membro, **mais):
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w") as z:
        for nome, dados in {membro: corpo, **mais}.items():
            z.writestr(zipfile.ZipInfo(nome, (2026, 8, 31, 0, 0, 0)), dados, zipfile.ZIP_DEFLATED)
    return saida.getvalue()


def dbf(linhas, colunas):
    """Um .dbf com colunas de texto. O .dbc é a versão comprimida dele, e os testes trocam o descompressor por um que não faz nada."""
    largura = {c: max([len(l[c]) for l in linhas] + [1]) for c in colunas}
    cabecalho = struct.pack("<4BIHH20x", 3, 126, 12, 23, len(linhas), 32 + 32 * len(colunas) + 1, 1 + sum(largura.values()))
    campos = b"".join(struct.pack("<11sc4xBB14x", c.encode(), b"C", largura[c], 0) for c in colunas)
    return cabecalho + campos + b"\r" + b"".join(b" " + b"".join(l[c].ljust(largura[c]).encode("latin-1") for c in colunas) for l in linhas)


def curtas(linhas, coluna):
    """As datas como em 2022 e 2023: sem o zero da esquerda."""
    return [l | {coluna: l[coluna].removeprefix("0")} for l in linhas]


class Origem:
    """O S3 do OpenDataSUS, falso: {caminho: (corpo, Last-Modified)}. O que não existe responde 403, como lá. `linhas` troca os
    registros de (tabela, ano)."""

    def __init__(self, linhas=None, trocar=None):
        self.linhas = {(nome, ano): registros(nome, ano, 7 if ano == 2025 else 12) for nome in COLUNAS for ano in ANOS} | (linhas or {})
        self.arquivos, self.pedidos = {}, []
        for (nome, ano), l in self.linhas.items():
            origem, colunas = REAIS["tabelas"][nome]["origem"], COLUNAS[nome]
            if (nome, ano) == ("obitos", 2022):
                l = curtas(l, "DTOBITO")
            if ano == 2023:
                # Em alguns anos o cabeçalho vem em minúsculas e sem aspas.
                corpo = em_csv([{c.lower(): v for c, v in x.items()} for x in l], [c.lower() for c in colunas], aspas=False)
            else:
                corpo = em_csv(l, colunas)
            self.arquivos[origem["arquivo"].format(ano=ano)] = (zipar(corpo, origem["membro"].format(ano=ano)), DATA_S3)
        self.arquivos |= trocar or {}

    def __call__(self, url, metodo="GET", **opcoes):
        caminho = url.removeprefix(sim_sinasc.S3)
        self.pedidos.append((metodo, caminho))
        assert metodo == "HEAD" or opcoes == {"tempo": 600, "descomprimir": False}
        if caminho not in self.arquivos:
            return resposta(b"<Error><Code>AccessDenied</Code></Error>", status=403)
        corpo, data = self.arquivos[caminho]
        cabecalhos = {"Content-Length": str(len(corpo)), "ETag": f'"{hashlib.md5(corpo).hexdigest()}"'} | ({"Last-Modified": data} if data is not None else {})
        return resposta(b"" if metodo == "HEAD" else corpo, cabecalhos=cabecalhos)

    def baixados(self):
        return [c for m, c in self.pedidos if m == "GET"]


class Ftp:
    """O FTP do DATASUS, falso: que anos estão em cada pasta, e o SIM de 2024."""

    def __init__(self, linhas=None, definitivos=FECHADOS, preliminares=(2025,), modificado="20251223184740", corpo=None):
        self.anos, self.modificado, self.baixados = {"definitivos": definitivos, "preliminares": preliminares}, modificado, []
        self.corpo = corpo or dbf(linhas or registros("obitos", 2024), COLUNAS["obitos"])

    def listar(self, pasta):
        for t in REAIS["tabelas"].values():
            for situacao, anos in self.anos.items():
                if t["origem"]["ftp"][situacao] == pasta:
                    prefixo = t["origem"]["ftp"]["prefixo"]
                    return [f"{prefixo}{a}.dbc" for a in anos] + [f"{prefixo[:2]}SP{a}.dbc" for a in anos] + ["LEIAME.TXT"]
        raise AssertionError(pasta)

    def ficha(self, caminho):
        return {"tamanho": len(self.corpo), "modificado_em": self.modificado}

    def baixar(self, caminho):
        self.baixados.append(caminho)
        return self.corpo


def regras_de_teste(origem=None):
    """As do catálogo, com três anos fechados e um preliminar, e o número de registros desta origem."""
    r, origem = copy.deepcopy(REAIS), origem or Origem()
    for nome, t in r["tabelas"].items():
        t["fechados"] = {a: {"registros": len(origem.linhas[nome, a]), "residencia_ignorada": sum(l["CODMUNRES"].endswith("0000") for l in origem.linhas[nome, a])} for a in FECHADOS}
        t["preliminares"], t["municipios_novos"] = [2025], {NOVO: {"obitos": 2025, "nascidos_vivos": 2024}[nome]}
    r["tabelas"]["obitos"] |= {"do_ftp": {2024: "teste"}, "data_sem_zero": [2022]}
    # Com 12 municípios, esconder dois já é muito: o limite do catálogo é para 5.571.
    r["supressao"]["criterio_publicacao"] = {"valor_oculto_pct_max": 60, "celulas_ocultas_pct_max": 60}
    sim_sinasc.validar(r)
    return r


REGRAS = regras_de_teste()


@pytest.fixture(autouse=True)
def dbc_sem_compressao(monkeypatch):
    if importlib.util.find_spec("datasus_dbc"):
        import datasus_dbc
        monkeypatch.setattr(datasus_dbc, "decompress_bytes", bytes)


def coletar(tmp_path, origem=None, ftp=None, regras=REGRAS, nome="saida", municipios=MUNICIPIOS, agora=AGORA, **opcoes):
    return sim_sinasc.coletar(municipios, tmp_path / nome, regras=regras, pedir=origem or Origem(), ftp=ftp or Ftp(), agora=agora, **opcoes)


def ate(ultimo):
    """As regras de quando `ultimo` era o último ano fechado: os seguintes ainda são preliminares."""
    r = copy.deepcopy(REGRAS)
    for t in r["tabelas"].values():
        t["preliminares"] = [*(a for a in t["fechados"] if a > ultimo), *t["preliminares"]]
        t["fechados"] = {a: f for a, f in t["fechados"].items() if a <= ultimo}
        t["do_ftp"] = {a: m for a, m in (t.get("do_ftp") or {}).items() if a <= ultimo}
    sim_sinasc.validar(r)
    return r


def regravada(a_mais, anos=FECHADOS):
    """O DATASUS depois de regravar `anos` nas duas tabelas: gente que passa de Santos para São Paulo, com o mesmo total no país."""
    linhas = {}
    for nome in COLUNAS:
        for ano in anos:
            c = quantos(nome, ano)
            linhas[nome, ano] = registros(nome, ano, contagem=c | {SANTOS: c[SANTOS] - a_mais, SAO_PAULO: c[SAO_PAULO] + a_mais})
    return {"origem": Origem(linhas), "ftp": Ftp(linhas.get(("obitos", 2024)))}


def como_em_27_12(resumo):
    """O formato da versão que está no ar em 27/12/2026: a data e as regras só no topo, e em cada ano a comparação que a coleta fazia."""
    for anos in resumo["anos"].values():
        for item in anos.values():
            item.pop("coletado_em", None)
            item.pop("calculo", None)
            item["versoes"] = {"situacao": "reaproveitado", "motivo": "mesmo arquivo do DATASUS e mesmas regras: as linhas são as da versão no ar", "conjunto": None}
    return resumo


def valores(tmp_path, tabela="obitos", nome="saida"):
    """{(ano, código): valor ou None}."""
    return {(l["ano"], l["codigo"]): l[tabela] for l in pq.read_table(tmp_path / nome / f"{tabela}.parquet").to_pylist()}


def arquivos(pasta):
    return {p.relative_to(pasta).as_posix(): p.read_bytes() for p in sorted(pasta.rglob("*")) if p.is_file()}


def sem_registro(texto):
    assert not [p for p in PESSOAIS if p in texto], texto[:300]


# --- Catálogo e medição ---------------------------------------------------------------------------------------


def test_catalogo_manda_publicar_e_a_base_fica_fora_do_catalogo_geral():
    assert REAIS["publicacao"] == {"site": True} and sim_sinasc.publicar_no_site(REAIS) is True
    geral = (RAIZ / "catalogo" / "catalogo.yaml").read_text(encoding="utf-8")
    assert "sim_sinasc" not in geral and not [b for b in catalogo.carregar()["bases"] if "sinasc" in b]
    # Desligar também é aceito, e a pasta não muda.
    for regras in (REAIS, copy.deepcopy(REAIS) | {"publicacao": {"site": False}}):
        sim_sinasc.validar(regras)
        assert sim_sinasc.publicar_no_site(regras) is regras["publicacao"]["site"] and sim_sinasc.pasta_no_site(regras) == "dados/sim_sinasc"


@pytest.mark.parametrize("estragar, mensagem", [
    (lambda r: r.update(versao=2), "versão 1"),
    (lambda r: r.update(publicacao={"site": "não"}), "publicacao só aceita site"),
    (lambda r: r.update(publicacao={"site": 1}), "publicacao só aceita site"), (lambda r: r.update(publicacao={"site": True, "releases": True}), "publicacao só aceita site"),
    (lambda r: r.update(superficie={"pasta": "../x", "maximo_bytes_por_arquivo": 1}), "superficie só aceita"),
    (lambda r: r["base"].update(id="sim"), "do id ms_sim_sinasc"),
    (lambda r: r["supressao"].update(aplica=False), "são contagens de pessoas"),
    (lambda r: r["supressao"].update(k=4), "supressao.k"), (lambda r: r["supressao"].update(k=5.0), "supressao.k"),
    (lambda r: r["supressao"].update(motivo_por_celula=True), "o motivo entrega a contagem"),
    (lambda r: r["supressao"].update(motores=["intervalos"]), "os dois precisam dar zero"),
    (lambda r: r["supressao"].update(margens_supostas_conhecidas=["brasil"]), "são uf e brasil"),
    (lambda r: r["supressao"]["criterio_publicacao"].pop("valor_oculto_pct_max"), "criterio_publicacao"),
    (lambda r: r["supressao"]["recortes_medidos"]["sexo"].update(entra=True), "entra: false"),
    (lambda r: r["coleta"].update(origem="https://exemplo.org/"), "coleta: origem"),
    (lambda r: r["coleta"].update(minimo_do_mes_pct=9), "minimo_do_mes_pct"),
    (lambda r: r["tabelas"].pop("obitos"), "tabelas são"),
    (lambda r: r["tabelas"]["obitos"].update(chave=["codigo"]), "obitos: arquivo"),
    # Trocar a residência pela ocorrência nunca valida.
    (lambda r: r["tabelas"]["obitos"]["origem"].update(residencia="CODMUNOCOR"), "a residência é CODMUNRES"),
    (lambda r: r["tabelas"]["obitos"]["origem"].update(ocorrencia_nao_lida="CODMUNRES"), "não é lido"),
    (lambda r: r["tabelas"]["obitos"]["origem"].update(so_aceita={"TIPOBITO": [2]}), "listas de textos"),
    (lambda r: r["tabelas"]["obitos"]["origem"]["ftp"].pop("preliminares"), "as duas pastas"),
    (lambda r: r["tabelas"]["obitos"]["fechados"][2020].pop("registros"), "registros e residencia_ignorada de cada ano"),
    (lambda r: r["tabelas"]["nascidos_vivos"]["fechados"][2020].update(residencia_ignorada=3), "residencia_ignorada de 1 a 4"),
    (lambda r: r["tabelas"]["obitos"]["fechados"].pop(2020), "anos seguidos"),
    (lambda r: r["tabelas"]["obitos"].update(preliminares=[]), "anos seguidos"),
    (lambda r: r["tabelas"]["obitos"].update(preliminares=[2025, 2026]), "anos seguidos"),
    (lambda r: r["tabelas"]["obitos"].update(data_sem_zero=[2026]), "só com anos fechados"),
    (lambda r: r["tabelas"]["obitos"].update(do_ftp={2024: " "}), "do_ftp com o motivo"),
    (lambda r: r["tabelas"]["obitos"].update(municipios_novos={5101837: 2026}), "entre aspas"),
    (lambda r: r.update(ressalvas=[]), "ressalvas"),
])
def test_catalogo_que_se_contradiz_nao_valida(estragar, mensagem):
    regras = copy.deepcopy(REAIS)
    estragar(regras)
    with pytest.raises(sim_sinasc.ErroDeRegras, match=mensagem):
        sim_sinasc.validar(regras)


@pytest.mark.parametrize("nome", COLUNAS)
def test_catalogo_diz_o_que_a_medicao_da_fonte_real_achou(nome):
    t, m, k = REAIS["tabelas"][nome], MEDIDO[SISTEMA[nome]], REAIS["supressao"]["k"]
    assert MEDIDO["k"] == k and MEDIDO["municipios_da_dtb"] == 5571
    assert {m["catalogo"]["license_id"]} == {REAIS["base"]["licenca"]["id"]} == {"cc-by"} and m["catalogo"]["version"] == ""
    # Os anos: o que o DATASUS dá como definitivo, pela pasta do FTP, e o que o OpenDataSUS chama de prévia.
    assert set(t["fechados"]) <= {int(a) for a in m["ftp"]["definitivos"]["anos"]} and [int(a) for a in m["ftp"]["preliminares"]["anos"]] == t["preliminares"]
    assert all("2026" in n for n in m["catalogo"]["chamados_de_previa"]) and m["catalogo"]["chamados_de_previa"]
    assert m["s3"][str(max(t["preliminares"]) + 1)] == {"status": 403}
    for ano, fechado in t["fechados"].items():
        medido, tabnet = m["anos"][str(ano)], m["tabnet"][str(ano)]
        # O número fixado é o do TabNet, e o arquivo que a coleta usa tem os mesmos municípios que ele.
        assert (fechado["registros"], fechado["residencia_ignorada"]) == (tabnet["tabnet_em_municipio"] + tabnet["tabnet_ignorada"], tabnet["tabnet_ignorada"])
        do_ftp = tabnet.get("arquivo_do_ftp")
        assert (ano in (t.get("do_ftp") or {})) == (do_ftp is not None) == (tabnet["municipios_iguais"] != tabnet["municipios"])
        if do_ftp:
            assert do_ftp["registros"] == fechado["registros"] and do_ftp["municipios_iguais"] == tabnet["municipios"]
            assert do_ftp["url"] == f"ftp://{sim_sinasc.FTP}{t['origem']['ftp']['definitivos']}/{t['origem']['ftp']['prefixo']}{ano}.dbc"
        else:
            assert medido["registros"] == fechado["registros"] and medido["url"] == sim_sinasc.S3 + t["origem"]["arquivo"].format(ano=ano)
        # O contrato: larguras, residências, datas, meses e zeros.
        assert medido["membro"] == t["origem"]["membro"].format(ano=ano)
        assert medido["residencia"]["larguras"] == [6] and medido["residencia"]["vazia"] == medido["residencia"]["outro_codigo"] == 0
        assert medido["datas"]["invalidas_ou_de_outro_ano"] == 0 and (medido["datas"]["sem_o_zero_da_esquerda"] > 0) == (ano in (t.get("data_sem_zero") or []))
        assert len(medido["datas"]["por_mes"]) == 12 and min(medido["datas"]["por_mes"]) * 100 > REAIS["coleta"]["minimo_do_mes_pct"] * medido["registros"]
        zerados = set(medido["residencia"]["municipios_sem_registro"])
        novos = {c for c, primeiro in t["municipios_novos"].items() if ano < primeiro}
        assert novos <= zerados and len(zerados - novos) < REAIS["coleta"]["maximo_municipios_sem_registro"]
        # A supressão do total anual passa folgada, com zero nos dois motores.
        total = m["supressao"]["total"][str(ano)]
        assert total["motores"]["reveladas_no_fim"] == {"intervalos": 0, "programacao_linear": 0} and total["motores"]["margens_que_teriam_de_sumir"] == 0
        assert total["municipio"]["pct_valor_oculto"] < 0.1 and total["municipio"]["pct_celulas_ocultas"] < 1
    for coluna, aceitos in t["origem"]["so_aceita"].items():
        campo = {"TIPOBITO": "tipo_de_obito", "CODPAISRES": "pais_de_residencia"}[coluna]
        assert {"" if v == "sem_informacao" else v for a in m["anos"].values() for v in a[campo]} == set(aceitos)


def test_catalogo_diz_o_que_cada_recorte_medido_esconde():
    """Sexo e faixa etária passam do critério; o capítulo da CID atinge quase todo município; e a idade da mãe caberia."""
    sup = REAIS["supressao"]
    limite, texto = sup["criterio_publicacao"], {n: r["motivo"] for n, r in sup["recortes_medidos"].items()}
    dizer = lambda n: f"{n:.1f}%".replace(".", ",")
    celulas = {(s, r): {a: m["municipio_e_categoria"] | {"motores": m["motores"], "do_total": m["municipio"]["ocultas"]} for a, m in anos.items()}
               for s in SISTEMA.values() for r, anos in MEDIDO[s]["supressao"].items() if r != "total"}
    assert {r for _, r in celulas} == set(texto) and all(m["motores"]["reveladas_no_fim"] == {"intervalos": 0, "programacao_linear": 0}
                                                         for (_, r), anos in celulas.items() for m in anos.values() if r != "capitulo_da_cid")
    for s in SISTEMA.values():
        valor = [m["pct_valor_oculto"] for m in celulas[s, "sexo"].values()]
        assert min(valor) > limite["valor_oculto_pct_max"] and f"de {dizer(min(valor))} a {dizer(max(valor))} dos" in texto["sexo"]
    faixa, capitulo = celulas["sim", "faixa_etaria"]["2025"], celulas["sim", "capitulo_da_cid"]["2025"]
    assert faixa["pct_celulas_ocultas"] > limite["celulas_ocultas_pct_max"] and dizer(faixa["pct_celulas_ocultas"]) in texto["faixa_etaria"]
    assert capitulo["motores"] is None and capitulo["municipios_com_oculta"] == 5538 and dizer(capitulo["pct_celulas_ocultas"]) in texto["capitulo_da_cid"]
    mae = celulas["sinasc", "idade_da_mae"].values()
    assert len(mae) == 10 and all(m["pct_valor_oculto"] <= limite["valor_oculto_pct_max"] and m["pct_celulas_ocultas"] <= limite["celulas_ocultas_pct_max"] for m in mae)
    for campo, ate in (("pct_celulas_ocultas", "das células"), ("pct_valor_oculto", "dos nascidos vivos")):
        assert f"de {dizer(min(m[campo] for m in mae))} a {dizer(max(m[campo] for m in mae))} {ate}" in texto["idade_da_mae"]
    atingidos = [m["municipios_com_oculta"] for m in mae]
    assert f"de {min(atingidos)} a {max(atingidos):,} municípios".replace(",", ".") in texto["idade_da_mae"] and f"tira até {max(m['do_total'] for m in mae)} do total" in texto["idade_da_mae"]


def test_medicao_so_tem_agregados_e_nenhuma_contagem_pequena_de_pessoas():
    texto = json.dumps(MEDIDO, ensure_ascii=False)
    assert len(texto) < 100_000 and not re.search(r"primaria|pequena", texto)
    pessoas = ("registros", "em_municipio_da_dtb", "ignorada", "vazia", "outro_codigo", "fora_do_municipio_de_residencia", "ocorrencia_fora_da_dtb", "sexo_ignorado",
               "invalidas_ou_de_outro_ano", "sem_o_zero_da_esquerda", "tabnet_em_municipio", "tabnet_ignorada", "arquivo_em_municipio")

    def andar(no, chave=""):
        if isinstance(no, dict):
            for c, v in no.items():
                andar(v, c if chave not in ("pais_de_residencia", "tipo_de_obito") else "registros")
        elif isinstance(no, list):
            for v in no:
                andar(v, "registros" if chave == "por_mes" else chave)
        elif chave in pessoas:
            assert no is None or no == 0 or no >= 5, (chave, no)
    andar({s: {c: v for c, v in MEDIDO[s].items() if c != "api"} for s in ("sim", "sinasc")})
    for ano in (a for s in SISTEMA.values() for a in MEDIDO[s]["anos"].values()):
        partes = [a for a in (ano.get("tipo_de_obito"), ano.get("pais_de_residencia")) if a]
        partes.append({c: ano["residencia"][c] for c in ("em_municipio_da_dtb", "ignorada", "vazia", "outro_codigo")})
        # O total está à vista: uma parte escondida sozinha sairia por subtração. Ou todas aparecem, ou nenhuma.
        assert all(len({v is None for v in p.values()}) == 1 for p in partes)
    # A API devolve registros de pessoas: só a contagem deles está aqui.
    assert set(MEDIDO["sim"]["api"]) <= {"status", "limite_pedido", "registros", "erro"}


def script_de_medicao():
    """docs/medicoes/scripts/medir_sim_sinasc.py, que não está em pacote nenhum."""
    ficha = importlib.util.spec_from_file_location("medir_sim_sinasc", RAIZ / "docs" / "medicoes" / "scripts" / "medir_sim_sinasc.py")
    modulo = importlib.util.module_from_spec(ficha)
    ficha.loader.exec_module(modulo)
    return modulo


def ano_medido(medir, residencias, datas=None):
    """O que o script grava de um ano com estas residências {código de 6 dígitos ou outro: quantos} e datas {texto: quantos}."""
    codigos = [c for c, n in residencias.items() for _ in range(n)]
    textos = [d for d, n in (datas or {"15062025": len(codigos)}).items() for _ in range(n)]
    assert len(codigos) == len(textos)
    colunas = {"CODMUNRES": codigos, "CODMUNOCOR": ["355030"] * len(codigos), "DTOBITO": textos, "TIPOBITO": ["2"] * len(codigos), "SEXO": ["1"] * len(codigos)}
    return medir.medir_ano(pa.table({c: pa.array(v, pa.string()) for c, v in colunas.items()}), medir.SISTEMAS["sim"], 2025, {c[:6]: c for c in MUNICIPIOS})[0]


@pytest.mark.parametrize("fora_da_dtb, escondidas", [
    ({"350000": 50, "": 0, "999999": 0}, False), ({"350000": 50, "": 10, "999999": 7}, False),
    # Uma parte pequena: o total menos as outras a entregaria, então somem todas.
    ({"350000": 50, "": 0, "999999": 2}, True), ({"350000": 50, "": 3, "999999": 0}, True),
    # Só a ignorada, e pequena: o total menos os municípios já a diria.
    ({"350000": 2, "": 0, "999999": 0}, True),
    ({"350000": 0, "": 0, "999999": 2}, True),
])
@precisa_dos_motores
def test_medicao_nao_entrega_residencia_pequena_por_subtracao(fora_da_dtb, escondidas):
    medir = script_de_medicao()
    ficha = ano_medido(medir, {SANTOS[:6]: 900} | fora_da_dtb)
    partes = [ficha["residencia"][c] for c in ("em_municipio_da_dtb", "ignorada", "vazia", "outro_codigo")]
    # Cada registro está numa parte só: o vazio não conta também como outro código.
    esperadas = [900, fora_da_dtb["350000"], fora_da_dtb[""], fora_da_dtb["999999"]]
    assert ficha["registros"] == sum(esperadas) and partes == ([None] * 4 if escondidas else esperadas)
    # Com todos os municípios iguais, os números do TabNet são os nossos: também somem, senão o total os entregaria.
    nossos, ignorada = {SANTOS[:6]: 900}, fora_da_dtb["350000"]
    comparado = medir.comparar(nossos, nossos, ignorada, ficha["residencia"]["em_municipio_da_dtb"])
    assert comparado["municipios_iguais"] == comparado["municipios"] == 1 and (comparado["arquivo_em_municipio"] is None) == escondidas
    assert (comparado["tabnet_em_municipio"], comparado["tabnet_ignorada"]) == ((None, None) if escondidas else (900, ignorada))


@precisa_dos_motores
def test_medicao_esconde_o_tabnet_pequeno_e_o_que_o_ftp_igual_a_ele_esconde():
    medir = script_de_medicao()
    totais = lambda c: (c["tabnet_em_municipio"], c["tabnet_ignorada"], c["arquivo_em_municipio"])
    # A ignorada pequena é só do TabNet: o nosso total continua.
    assert totais(medir.comparar({"a": 890}, {"a": 900}, 2, 890)) == (None, None, 890)
    comparado = medir.comparar({"a": 890}, {"a": 900}, 50, 890)
    assert totais(comparado) == (900, 50, 890) and comparado["municipios_iguais"] == 0
    # O arquivo do FTP tem 900 em município e 2 fora: 902 menos o total do TabNet diria os 2.
    escondido = medir.com_o_ftp(comparado, {"registros": 902, "em_municipio_da_dtb": None}, 1)
    assert totais(escondido) == (None, None, 890) and escondido["arquivo_do_ftp"] == {"registros": 902, "em_municipio_da_dtb": None, "municipios_iguais": 1}
    assert totais(medir.com_o_ftp(comparado, {"registros": 950, "em_municipio_da_dtb": 900}, 1)) == (900, 50, 890)


@pytest.mark.parametrize("quantos, sai", [(0, True), (3, False), (5, True), (95, True), (98, False), (100, True)])
@precisa_dos_motores
def test_medicao_esconde_o_numero_cujo_resto_do_total_e_pequeno(quantos, sai):
    medir = script_de_medicao()
    n, resto = quantos, 100 - quantos
    valores = {"CODMUNRES": ["355030"] * 100, "CODMUNOCOR": ["999999"] * n + ["355030"] * resto, "DTOBITO": ["5012025"] * n + ["15012025"] * resto,
               "TIPOBITO": ["2"] * 100, "SEXO": ["9"] * n + ["1"] * resto}
    ficha = medir.medir_ano(pa.table({c: pa.array(v, pa.string()) for c, v in valores.items()}), medir.SISTEMAS["sim"], 2025, {"355030": "3550308"})[0]
    medidos = {c: ficha[c] for c in ("fora_do_municipio_de_residencia", "ocorrencia_fora_da_dtb", "sexo_ignorado")} | {"zero": ficha["datas"]["sem_o_zero_da_esquerda"]}
    assert ficha["registros"] == 100 and medidos == dict.fromkeys(medidos, quantos if sai else None)


@pytest.mark.parametrize("ignorada", [2, 6])
@precisa_dos_motores
def test_medicao_do_ftp_nao_entrega_residencia_ignorada_pequena(tmp_path, ignorada):
    medir = script_de_medicao()
    (tmp_path / "DOBR2024.dbc").write_bytes(dbf(registros("obitos", 2024, contagem={SANTOS: 40}, ignorada=ignorada), COLUNAS["obitos"]))
    (tmp_path / "DOBR2024.dbc.meta.json").write_text(json.dumps(dict.fromkeys(("url", "bytes", "modificado_em", "sha256"), "x")), encoding="utf-8")
    ficha, _ = medir.do_ftp(tmp_path, medir.SISTEMAS["sim"], 2024, {c[:6]: c for c in MUNICIPIOS})
    assert ficha["registros"] == 40 + ignorada and ficha["em_municipio_da_dtb"] == (None if ignorada < 5 else 40)


@precisa_dos_motores
def test_medicao_separa_a_data_de_outro_ano_e_nao_mostra_mes_pequeno():
    medir = script_de_medicao()
    datas = lambda textos: ano_medido(medir, {SANTOS[:6]: sum(textos.values())}, textos)["datas"]
    # Dezembro de 2024 não é dezembro de 2025.
    assert datas({"15012025": 20, "15022025": 30, "31122024": 6}) == {"sem_o_zero_da_esquerda": 0, "invalidas_ou_de_outro_ano": 6, "por_mes": [20, 30]}
    # Os meses e as inválidas somam o total, que aparece: uma parte pequena esconde todas.
    for pequena in ({"31122024": 3}, {"15032025": 3}, {"x": 1}):
        assert datas({"15012025": 20, "15022025": 30} | pequena) == {"sem_o_zero_da_esquerda": 0, "invalidas_ou_de_outro_ano": None, "por_mes": [None] * (3 if "15032025" in pequena else 2)}
    assert datas({"15012025": 20, "5012025": 3})["sem_o_zero_da_esquerda"] is None and datas({"15012025": 20, "5012025": 8})["sem_o_zero_da_esquerda"] == 8
    assert datas({"31122024": 9})["por_mes"] == datas({"ontem": 9})["por_mes"] == []


# --- Dependências ---------------------------------------------------------------------------------------------


def test_no_topo_so_o_que_esta_em_requirements():
    modulo, importados = ast.parse((RAIZ / "pipeline" / "sim_sinasc.py").read_text(encoding="utf-8")), set()
    for no in modulo.body:
        if isinstance(no, ast.Import):
            importados |= {a.name.split(".")[0] for a in no.names}
        elif isinstance(no, ast.ImportFrom) and not no.level:
            importados.add(no.module.split(".")[0])
        elif isinstance(no, ast.ImportFrom):
            assert {no.module, *(a.name for a in no.names)}.isdisjoint({"dbf_reader", "supressao", "deducao", "deducao_lp", "educacao"})
    assert importados - set(sys.stdlib_module_names) == {"pyarrow", "yaml"}


def test_alcance_e_publicacao_rodam_sem_as_dependencias_do_sih(tmp_path):
    codigo = f"""
import sys
class Falta:
    def find_spec(self, nome, *resto):
        if nome.split(".")[0] in ("numpy", "pandas", "scipy", "datasus_dbc", "duckdb"):
            raise ModuleNotFoundError(nome, name=nome)
sys.meta_path.insert(0, Falta())
from pipeline import rede, sim_sinasc
sim_sinasc.alcance.__defaults__ = (sim_sinasc.ROTAS, lambda url, **o: rede.Resposta(200, {{}}, b"", 0.1), lambda: {{"bytes": 1, "segundos": 0.1}})
assert sim_sinasc.main(["publicacao"]) == 0 and sim_sinasc.main(["alcance", "--saida", {str(tmp_path / "a.json")!r}]) == 0
assert sim_sinasc.main(["coletar", "--municipios", {str(tmp_path / "ibge.json")!r}, "--saida", {str(tmp_path / "s")!r}]) == 1
"""
    (tmp_path / "ibge.json").write_text(json.dumps({"municipios": [{"codigo": SANTOS, "uf": "SP"}]}), encoding="utf-8")
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", codigo], cwd=RAIZ, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    assert "publicar=true" in r.stdout and "tabnet: HTTP 200" in r.stdout and "ErroDeDeducao::SIM e SINASC: falta" in r.stdout and "requirements-sih.txt" in r.stdout
    assert (tmp_path / "a.json").exists() and not (tmp_path / "s").exists()


@pytest.mark.parametrize("falta", ["scipy.optimize", "numpy", "datasus_dbc"])
def test_sem_um_dos_motores_para_antes_de_pedir_qualquer_coisa(tmp_path, monkeypatch, falta):
    monkeypatch.setitem(sys.modules, falta, None)
    origem = Origem()
    with pytest.raises(sim_sinasc.ErroDeDeducao, match="precisam de requirements-sih.txt"):
        coletar(tmp_path, origem)
    assert origem.pedidos == [] and not (tmp_path / "saida").exists()


# --- De 6 para 7 dígitos, e residência ------------------------------------------------------------------------


@precisa_dos_motores
def test_codigo_de_6_digitos_vira_o_de_7_da_dtb_como_texto(tmp_path):
    coletar(tmp_path)
    for nome in COLUNAS:
        tabela = pq.read_table(tmp_path / "saida" / f"{nome}.parquet")
        assert [str(c.type) for c in tabela.schema] == ["string", "int16", "int32"] and tabela.column_names == ["codigo", "ano", nome]
        assert set(tabela["codigo"].to_pylist()) <= set(MUNICIPIOS) and tabela.num_rows == len(valores(tmp_path, nome))
    assert valores(tmp_path)[2022, SANTOS] == 60


def test_correspondencia_exige_prefixo_unico_e_7_digitos():
    assert sim_sinasc.correspondencia({SANTOS: "SP", "1100015": "RO"}) == {"354850": SANTOS, "110001": "1100015"}
    for ruim in ({SANTOS: "SP", "3548501": "SP"}, {"354850": "SP"}, {"0110001X": "RO"}):
        with pytest.raises(ErroDeContrato, match="fora de 7 dígitos, ou dois com os mesmos 6"):
            sim_sinasc.correspondencia(ruim)


@precisa_dos_motores
def test_o_municipio_e_o_de_residencia_e_o_de_ocorrencia_nao_muda_nada(tmp_path):
    """Na origem daqui, todo mundo mora num lugar e morre ou nasce em São Paulo."""
    coletar(tmp_path)
    outra = {(n, a): [l | {"CODMUNOCOR" if n == "obitos" else "CODMUNNASC": "530010"} for l in registros(n, a, 7 if a == 2025 else 12)] for n in COLUNAS for a in ANOS}
    coletar(tmp_path, Origem(outra), Ftp(outra["obitos", 2024]), nome="outra")
    for nome in COLUNAS:
        assert (tmp_path / "saida" / f"{nome}.parquet").read_bytes() == (tmp_path / "outra" / f"{nome}.parquet").read_bytes()
        assert valores(tmp_path, nome)[2022, "3550308"] == 80 and valores(tmp_path, nome)[2022, VAZIO] == 0


@precisa_dos_motores
def test_residencia_ignorada_conta_no_pais_e_em_nenhum_municipio(tmp_path):
    resumo = coletar(tmp_path)
    for nome in COLUNAS:
        for ano in FECHADOS:
            item, contagem = resumo["anos"][nome][str(ano)], quantos(nome, ano)
            assert (item["brasil"], item["residencia_ignorada"]) == (sum(contagem.values()) + 6, 6)
            # Em 2023 não há oculta: as linhas somam o país menos os ignorados.
            soma = sum(v or 0 for (a, _), v in valores(tmp_path, nome).items() if a == ano)
            assert soma == item["brasil"] - 6 if ano == 2023 else soma < item["brasil"] - 6


@pytest.mark.parametrize("codigo, mostrado", [("999999", "'999999'"), ("990000", "'990000'"), ("000000", "'000000'"), *((c, "vazia ou fora de 6 dígitos") for c in ("3548500", "1012023", "35485", "", "FULANA DE TAL", " 354850"))])
@precisa_dos_motores
def test_residencia_fora_da_dtb_ou_do_pais_reprova_sem_repetir_o_que_veio(tmp_path, codigo, mostrado):
    linhas = registros("nascidos_vivos", 2023)
    linhas[7]["CODMUNRES"] = codigo
    with pytest.raises(ErroDeContrato, match="SINASC de 2023: residência que não é município da DTB nem UF com 0000: ") as erro:
        coletar(tmp_path, Origem({("nascidos_vivos", 2023): linhas}))
    assert mostrado in str(erro.value) and (codigo in mostrado or codigo.strip() not in str(erro.value)) and not (tmp_path / "saida").exists()
    sem_registro(str(erro.value))


@precisa_dos_motores
def test_municipio_novo_nao_tem_linha_antes_do_ano_dele(tmp_path):
    resumo = coletar(tmp_path)
    assert {a for a, c in valores(tmp_path, "obitos") if c == NOVO} == set() and {a for a, c in valores(tmp_path, "nascidos_vivos") if c == NOVO} == {2024}
    assert resumo["anos"]["obitos"]["2022"]["municipios"] == len(MUNICIPIOS) - 1 and NOVO not in resumo["anos"]["obitos"]["2022"]["municipios_com_zero"]
    # Se a origem passa a usar o código antes, o catálogo precisa ser revisto.
    cedo = registros("obitos", 2023, contagem=quantos("obitos", 2023) | {NOVO: 7})
    with pytest.raises(ErroDeContrato, match=r"SIM de 2023: \['5101837'\] só devia aparecer a partir de 2025"):
        coletar(tmp_path, Origem({("obitos", 2023): cedo}), nome="b")


# --- Supressão e os dois motores ------------------------------------------------------------------------------


@precisa_dos_motores
def test_contagem_pequena_some_com_uma_vizinha_e_o_zero_fica(tmp_path):
    resumo = coletar(tmp_path)
    for nome in COLUNAS:
        publicado = valores(tmp_path, nome)
        for ano in FECHADOS:
            verdade = quantos(nome, ano)
            do_ano = {c: v for (a, c), v in publicado.items() if a == ano}
            ocultas = {c for c, v in do_ano.items() if v is None}
            assert {c for c, n in verdade.items() if n < 5 and c in do_ano} <= ocultas and do_ano[VAZIO] == 0
            assert all(v == verdade.get(c, 0) and not 1 <= v < 5 for c, v in do_ano.items() if v is not None)
            # Borá some com o menor de São Paulo, e a soma dos dois, que a UF entrega, não diz quanto é cada um.
            assert ocultas == (set() if ano == 2023 else {BORA, "3509502"})
            item = resumo["anos"][nome][str(ano)]
            assert item["supressao"]["celulas_ocultas"] == len(ocultas) and item["municipios_com_zero"] == [VAZIO]
            assert item["ataque_ao_arquivo_pronto"] == {"intervalos": 0, "programacao_linear": 0}
            assert {m: d["reveladas"] for m, d in item["supressao"]["motores"].items()} == {"intervalos": 0, "programacao_linear": 0}
    # O arquivo não diz quais, nem quantas, das ocultas são pequenas.
    assert not re.search(r"primaria|pequena|complementar|motivo", json.dumps({c: v for c, v in resumo.items() if c != "supressao"}, ensure_ascii=False))


PUBLICADO = {SANTOS: 60, BORA: None, "3550308": 80, "3509502": None, BRASILIA: 40}
VERDADE = PUBLICADO | {BORA: 3, "3509502": 24}


@precisa_dos_motores
def test_o_ataque_ao_arquivo_pronto_nao_confia_na_supressao(monkeypatch):
    from pipeline import deducao, deducao_lp
    atacar = functools.partial(sim_sinasc.atacar, contagem=VERDADE, ufs=MUNICIPIOS, k=5, onde="x")
    assert atacar(PUBLICADO) == {"intervalos": 0, "programacao_linear": 0} == sim_sinasc.atacar(VERDADE | {BORA: 9}, VERDADE | {BORA: 9}, MUNICIPIOS, 5, "x")
    # Uma oculta só na UF sai por subtração, seja a pequena, seja a que a protegia.
    for sozinha in (BORA, "3509502"):
        with pytest.raises(sim_sinasc.ErroDeDeducao, match="o ataque ao arquivo pronto deduziu célula oculta"):
            sim_sinasc.atacar({c: None if c == sozinha else 9 if n < 5 else n for c, n in VERDADE.items()}, VERDADE | {BORA: 9}, MUNICIPIOS, 5, "x")
    # A única da UF é o total dela, que o ataque já supõe conhecido: oculta, só conta se for pequena.
    sem_brasilia = PUBLICADO | {BRASILIA: None}
    assert atacar(sem_brasilia) == {"intervalos": 0, "programacao_linear": 0}
    with pytest.raises(sim_sinasc.ErroDeDeducao, match="'intervalos': 1, 'programacao_linear': 1"):
        sim_sinasc.atacar(sem_brasilia, VERDADE | {BRASILIA: 4}, MUNICIPIOS, 5, "x")
    for errado in (VERDADE, PUBLICADO | {SANTOS: 61}):
        with pytest.raises(sim_sinasc.ErroDeDeducao, match="1 célula.s. à vista com contagem de 1 a 4, ou com valor que não é o contado"):
            atacar(errado)
    # Duas ocultas que somam 2 só podem ser 1 e 1, porque zero seria público.
    with pytest.raises(sim_sinasc.ErroDeDeducao, match="'intervalos': 2"):
        sim_sinasc.atacar({SANTOS: None, BORA: None}, {SANTOS: 1, BORA: 1}, MUNICIPIOS, 5, "x")
    # Cada motor basta para reprovar, e o que a programação linear não conclui conta contra.
    vazio = {"reveladas": [{}], "detalhe": {"inconclusivas": 0}}
    for linear in ({**vazio, "reveladas": [{"municipio": 1}]}, {**vazio, "detalhe": {"inconclusivas": 1}}):
        with monkeypatch.context() as m:
            m.setattr(deducao_lp, "atacar", lambda *a, **o: linear)
            with pytest.raises(sim_sinasc.ErroDeDeducao, match="'intervalos': 0, 'programacao_linear': 1"):
                atacar(PUBLICADO)
    with monkeypatch.context() as m:
        m.setattr(deducao_lp, "atacar", lambda *a, **o: vazio)
        m.setattr(deducao.Sistema, "propagar", lambda s: s.nos["municipio"].hi.__setitem__(slice(None), s.nos["municipio"].lo))
        m.setattr(deducao.Sistema, "conferir_solidez", lambda s: None)
        with pytest.raises(sim_sinasc.ErroDeDeducao, match="'intervalos': 2"):
            atacar(PUBLICADO)


@precisa_dos_motores
def test_deducao_que_nao_chega_a_zero_ou_esconde_demais_nao_grava_nada(tmp_path, monkeypatch):
    from pipeline import educacao
    (tmp_path / "saida").mkdir()
    (tmp_path / "saida" / "sim_sinasc.json").write_text("versão anterior", encoding="utf-8")
    apertado = copy.deepcopy(REGRAS)
    apertado["supressao"]["criterio_publicacao"] = REAIS["supressao"]["criterio_publicacao"]
    with pytest.raises(sim_sinasc.ErroDeDeducao, match="SIM de 2022: pct_valor_oculto de .*, acima de 5"):
        coletar(tmp_path, regras=apertado)

    def nao_chega(*a):
        raise educacao.ErroDeDeducao("o teste de dedução não chegou a zero")
    monkeypatch.setattr(educacao, "suprimir_ate_passar", nao_chega)
    with pytest.raises(sim_sinasc.ErroDeDeducao, match="não chegou a zero"):
        coletar(tmp_path)
    assert list(arquivos(tmp_path / "saida").values()) == ["versão anterior".encode()]


@precisa_dos_motores
def test_supressao_com_o_brasil_inteiro_nao_deixa_nada_deduzivel():
    """5.571 municípios e contagens sorteadas, com muito mais pequenas que na fonte real."""
    import numpy as np

    from pipeline import deducao_lp
    sorteio, codigos = np.random.default_rng(7), [f"{uf}{i:05d}" for uf in dtb.UFS for i in range(1 if uf == "53" else 214)]
    ufs = {c: dtb.UFS[c[:2]][0] for c in codigos}
    contagem = {c: int(n) for c, n in zip(codigos, sorteio.choice([0, 1, 2, 3, 4, 5, 7, 30, 200, 9000], size=len(codigos), p=[.02, .02, .02, .02, .02, .05, .15, .3, .3, .1]))}
    contagem["5300000"] = 20_000
    publicado, situacao = sim_sinasc.suprimir(contagem, ufs, REAIS, "x")
    # Mais ocultas do que a programação linear confere por chamada: nenhuma pode ficar sem resposta.
    assert all(publicado[c] is None for c, n in contagem.items() if 1 <= n < 5) and deducao_lp.LIMITE_INTEIRO * 5 < situacao["celulas_ocultas"] < 520
    assert sim_sinasc.atacar(publicado, contagem, ufs, 5, "x") == {"intervalos": 0, "programacao_linear": 0}
    # Com uma UF em que só uma é oculta, no meio de todas as outras do país, os dois motores acham a dela.
    rondonia = [c for c in codigos if c.startswith("11")]
    for c in rondonia[1:]:
        contagem[c] = publicado[c] = max(contagem[c], 5)
    contagem[rondonia[0]], publicado[rondonia[0]] = 3, None
    with pytest.raises(sim_sinasc.ErroDeDeducao, match="'intervalos': 1, 'programacao_linear': 1"):
        sim_sinasc.atacar(publicado, contagem, ufs, 5, "x")


# --- Fechado e preliminar -------------------------------------------------------------------------------------


@precisa_dos_motores
def test_ano_preliminar_fica_fora_da_tabela_e_sai_sinalizado_so_no_total(tmp_path):
    resumo = coletar(tmp_path)
    for nome in COLUNAS:
        assert {a for a, _ in valores(tmp_path, nome)} == set(FECHADOS) == {int(a) for a in resumo["anos"][nome]}
        assert resumo["preliminares"][nome] == {"2025": {"situacao": "preliminar", "na_tabela": False, "ultimo_mes_com_registro": 7, "brasil": sum(quantos(nome, 2025).values()) + 6}}
        assert set(resumo["fontes"][nome]) == {str(a) for a in ANOS}
    # Um total nacional pequeno, no começo do ano, também não sai.
    poucos = regras_de_teste()
    resumo = coletar(tmp_path, Origem({("obitos", 2025): registros("obitos", 2025, 1, {SANTOS: 3}, 0)}), regras=poucos, nome="b")
    assert resumo["preliminares"]["obitos"]["2025"]["brasil"] is None


@pytest.mark.parametrize("ftp, mensagem", [
    ({"definitivos": (2022, 2023)}, r"obitos: \[2024\] fechado\(s\) no catálogo, e fora da pasta de definitivos do DATASUS"),
    ({"definitivos": ANOS}, r"obitos: \[2025\] já é definitivo no DATASUS. Confira o arquivo do OpenDataSUS com o TabNet"),
])
@precisa_dos_motores
def test_o_datasus_e_quem_diz_o_que_e_definitivo(tmp_path, ftp, mensagem):
    origem = Origem()
    with pytest.raises(ErroDeContrato, match=mensagem):
        coletar(tmp_path, origem, Ftp(**ftp))
    assert origem.baixados() == [] and not (tmp_path / "saida").exists()


@precisa_dos_motores
def test_arquivo_do_ano_seguinte_para_antes_de_baixar_qualquer_coisa(tmp_path):
    origem = Origem(trocar={"SINASC/csv/SINASC_2026_csv.zip": (b"x", DATA_S3)})
    with pytest.raises(ErroDeContrato, match="a origem já tem o arquivo de 2026 .*medir_sim_sinasc.py e revise catalogo/sim_sinasc.yaml"):
        coletar(tmp_path, origem)
    assert origem.baixados() == []


@precisa_dos_motores
def test_ano_fechado_com_outro_numero_de_registros_para(tmp_path):
    """Foi o que aconteceu com o SIM de 2024 no OpenDataSUS: o arquivo existe, abre, e não é o definitivo."""
    linhas = registros("obitos", 2023)
    n = len(linhas)
    with pytest.raises(ErroDeContrato, match=f"SIM de 2023: {n - 1} registros, 6 com residência ignorada, e o catálogo, conferido com o TabNet, tem {n} e 6. A origem trocou o arquivo"):
        coletar(tmp_path, Origem({("obitos", 2023): linhas[1:]}))
    # O mesmo total, com um registro que passou de ignorado a município, também é outro arquivo; e quantos sobraram, se poucos, não sai.
    linhas[-1]["CODMUNRES"] = linhas[-2]["CODMUNRES"] = SANTOS[:6]
    with pytest.raises(ErroDeContrato, match=f"{n} registros, menos de 5 com residência ignorada"):
        coletar(tmp_path, Origem({("obitos", 2023): linhas}))


@precisa_dos_motores
def test_ano_fechado_precisa_dos_doze_meses(tmp_path):
    for meses, mensagem in ((11, "ano fechado com 11 meses"), (range(2, 14), "faltam meses no meio do ano")):
        linhas = registros("obitos", 2023, 11)
        if meses != 11:
            linhas = [l | {"DTOBITO": l["DTOBITO"][:2] + "02" + l["DTOBITO"][4:] if l["DTOBITO"][2:4] == "01" else l["DTOBITO"]} for l in linhas]
        with pytest.raises(ErroDeContrato, match=mensagem):
            coletar(tmp_path, Origem({("obitos", 2023): linhas}))
    # Dezembro com um registro só: o ano parou de ser alimentado antes do fim.
    linhas = registros("obitos", 2023, 11)
    linhas[0]["DTOBITO"] = "31122023"
    with pytest.raises(ErroDeContrato, match="ano fechado com 12 meses, ou com mês abaixo de 5% do ano"):
        coletar(tmp_path, Origem({("obitos", 2023): linhas}))


# --- Contrato de cada registro --------------------------------------------------------------------------------


@pytest.mark.parametrize("nome, ano, mudar, mensagem", [
    ("obitos", 2023, {"DTOBITO": "31022023"}, "SIM de 2023: DTOBITO que não é uma data de 2023 em menos de 5 registro"),
    ("obitos", 2023, {"DTOBITO": "01012022"}, "não é uma data de 2023"), ("obitos", 2023, {"DTOBITO": ""}, "não é uma data de 2023"),
    ("obitos", 2023, {"DTOBITO": "2023-01-01"}, "não é uma data de 2023"), ("obitos", 2023, {"DTOBITO": "1012023"}, "sem o zero da esquerda em menos de 5 registro.*não prevê isso"),
    ("obitos", 2022, {"DTOBITO": "0132022"}, "não é uma data de 2022"), ("obitos", 2022, {"DTOBITO": "112022"}, "não é uma data de 2022"),
    ("nascidos_vivos", 2022, {"DTNASC": "1012022"}, "SINASC de 2022: DTNASC sem o zero da esquerda"),
    ("obitos", 2023, {"TIPOBITO": "1"}, r"TIPOBITO fora de \['2'\] em menos de 5 registro"), ("obitos", 2023, {"TIPOBITO": ""}, "TIPOBITO fora de"),
    ("nascidos_vivos", 2023, {"CODPAISRES": "105"}, r"CODPAISRES fora de \['1', ''\]"),
])
@precisa_dos_motores
def test_registro_fora_do_contrato_reprova_sem_dizer_qual(tmp_path, capsys, nome, ano, mudar, mensagem):
    linhas = registros(nome, ano)
    linhas[5] |= mudar
    with pytest.raises(ErroDeContrato, match=mensagem) as erro:
        coletar(tmp_path, Origem({(nome, ano): linhas}))
    texto = str(erro.value) + capsys.readouterr().out
    sem_registro(texto)
    # Nem o valor que veio, nem a linha.
    assert not [v for v in mudar.values() if len(v) > 5 and v in texto] and "linha" not in texto and not (tmp_path / "saida").exists()


@precisa_dos_motores
def test_data_sem_o_zero_da_esquerda_vale_so_nos_anos_do_catalogo_e_da_o_mesmo_numero(tmp_path):
    coletar(tmp_path)                                                                # o SIM de 2022 desta origem vem sem o zero
    regras = copy.deepcopy(REGRAS)
    regras["tabelas"]["obitos"]["data_sem_zero"] = []
    with pytest.raises(ErroDeContrato, match="SIM de 2022: DTOBITO sem o zero da esquerda em [0-9]+ registro.s., e o catálogo não prevê isso neste ano"):
        coletar(tmp_path, regras=regras, nome="b")
    assert valores(tmp_path)[2022, SANTOS] == 60


@precisa_dos_motores
def test_municipios_demais_sem_registro_reprovam(tmp_path):
    poucos, regras = {SANTOS: 100, "3550308": 50, BRASILIA: 40}, copy.deepcopy(REGRAS)
    regras["tabelas"]["obitos"]["fechados"][2023] = {"registros": 196, "residencia_ignorada": 6}
    with pytest.raises(ErroDeContrato, match=r"SIM de 2023: 8 municípios sem nenhum registro, como \['1100015', '1100023', '1100205'\]"):
        coletar(tmp_path, Origem({("obitos", 2023): registros("obitos", 2023, contagem=poucos)}), regras=regras)


# --- Arquivo da origem ----------------------------------------------------------------------------------------


CAMINHO = "SIM/csv/Mortalidade_Geral_2023_csv.zip"
MEMBRO = "Mortalidade_Geral_2023.csv"
BOM = em_csv(registros("obitos", 2023), COLUNAS["obitos"])


def cifrar(zip_):
    """A marca de cifrado, no cabeçalho do arquivo e no diretório do fim."""
    b, central = bytearray(zip_), zip_.rindex(b"PK\x01\x02")
    b[6] |= 1
    b[central + 8] |= 1
    return bytes(b)


def trocar_byte(zip_, onde):
    b = bytearray(zip_)
    b[onde] ^= 0xFF
    return bytes(b)


@pytest.mark.parametrize("corpo, mensagem", [
    (b"<html>manutencao</html>", "não abre .BadZipFile"), (b"", "não abre .BadZipFile"),
    (cifrar(zipar(BOM, MEMBRO)), "não abre .RuntimeError"), (zipar(BOM, MEMBRO)[:-30], "não abre .BadZipFile"), (zipar(BOM, MEMBRO)[40:], "não abre .ValueError"),
    (trocar_byte(zipar(BOM, MEMBRO), 400), "não abre|leitor não entende|colunas, e o cabeçalho"),
    (zipar(BOM, "outro.csv"), "esperava só Mortalidade_Geral_2023.csv no .zip, achei .'outro.csv'"), (zipar(BOM, MEMBRO, **{"b.csv": b""}), "esperava só"),
    (zipar(b"", MEMBRO), "o .csv não tem, ou tem mais de uma vez, .'CODMUNRES', 'DTOBITO', 'TIPOBITO'"),
    (zipar(BOM.replace(b"CODMUNRES", b"CODMUNRESI"), MEMBRO), "não tem, ou tem mais de uma vez, .'CODMUNRES'"),
    (zipar(BOM.replace(b"CODMUNOCOR", b"codmunres"), MEMBRO), "não tem, ou tem mais de uma vez, .'CODMUNRES'"),
    (zipar(BOM.split(b"\r\n")[0] + b"\r\n", MEMBRO), "arquivo sem nenhum registro"),
    # O leitor põe a linha inteira na mensagem dele: aqui só sai a contagem de colunas.
    (zipar(BOM + ";".join([*PESSOAIS, "1"]).encode() + b"\r\n", MEMBRO), "linha com 5 colunas, e o cabeçalho, com 10"),
    (zipar(BOM + b'"' + ";".join(PESSOAIS).encode() + b"\r\n", MEMBRO), "linha com 1 colunas|leitor não entende"),
    (zipar(BOM.replace(b'"354850"', b'"3548\xff0"', 1), MEMBRO), "texto ou aspas que o leitor não entende"),
])
@precisa_dos_motores
def test_arquivo_estragado_ou_com_outra_forma_reprova_sem_vazar_o_registro(tmp_path, capsys, corpo, mensagem):
    with pytest.raises(ErroDeContrato, match=f"SIM de 2023: .*({mensagem})") as erro:
        coletar(tmp_path, Origem(trocar={CAMINHO: (corpo, DATA_S3)}))
    sem_registro(str(erro.value) + capsys.readouterr().out)
    assert erro.value.__cause__ is None and erro.value.__suppress_context__ | (erro.value.__context__ is None) and not (tmp_path / "saida").exists()


def test_zip_com_um_bit_trocado_nunca_levanta_outra_coisa():
    """Em qualquer ponto do .zip: ou o leitor nem percebe, ou é falha da fonte. E nenhuma mensagem traz pedaço de registro."""
    origem, linha = REAIS["tabelas"]["obitos"]["origem"], ";".join(["1", "2", "01012023", *PESSOAIS, "354850", "355030", "x"])
    bom = zipar(b"contador;TIPOBITO;DTOBITO;A;B;C;D;CODMUNRES;E;F\r\n" + (linha + "\r\n").encode() * 5, MEMBRO)
    certo = {"CODMUNRES": {"354850": 5}, "DTOBITO": {"01012023": 5}, "TIPOBITO": {"2": 5}}
    assert sim_sinasc.ler_zip(bom, 2023, origem, ";", "x") == certo
    lidos = 0
    for bruto in [bom[:i] + bytes([bom[i] ^ (1 << b)]) + bom[i + 1:] for i in range(len(bom)) for b in range(8)] + [bom[:i] for i in range(len(bom))]:
        try:
            assert sim_sinasc.ler_zip(bruto, 2023, origem, ";", "x") == certo
            lidos += 1
        except ErroDeContrato as erro:
            sem_registro(str(erro))
    assert lidos


@pytest.mark.parametrize("data", [None, "", "ontem", "2026-12-24"])
@precisa_dos_motores
def test_arquivo_sem_data_de_modificacao_para_ja_na_coleta(tmp_path, data):
    corpo, _ = Origem().arquivos[CAMINHO]
    with pytest.raises(ErroDeContrato, match=f"{CAMINHO} sem cabeçalho Last-Modified válido"):
        coletar(tmp_path, Origem(trocar={CAMINHO: (corpo, data)}))


@precisa_dos_motores
def test_dbc_do_ftp_estragado_ou_sem_data_reprova(tmp_path):
    bom = dbf(registros("obitos", 2024), COLUNAS["obitos"])
    for ftp, mensagem in ((Ftp(corpo=bom[:-20]), "SIM de 2024: o .dbc não abre ou não tem .*DBFFormatError"), (Ftp(corpo=bom.replace(b"CODMUNRES", b"CODMUNREZ")), "KeyError"),
                          (Ftp(modificado="ontem"), "DOBR2024.dbc sem data de modificação válida")):
        with pytest.raises(ErroDeContrato, match=mensagem) as erro:
            coletar(tmp_path, ftp=ftp)
        sem_registro(str(erro.value))
    assert not (tmp_path / "saida").exists()


@precisa_dos_motores
def test_recusa_da_origem_reprova(tmp_path):
    origem = Origem()
    del origem.arquivos[CAMINHO]
    with pytest.raises(ErroDeContrato, match=f"HTTP 403 em {re.escape(sim_sinasc.S3 + CAMINHO)}"):
        coletar(tmp_path, origem)


def test_ftp_tenta_de_novo_e_quem_nao_responde_e_falha_de_rede(monkeypatch):
    class Falso:
        erros, corpo = [], b"0123456789"

        def __init__(self, host, timeout):
            assert host == "ftp.datasus.gov.br"
            if Falso.erros:
                raise Falso.erros.pop()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        login = voidcmd = lambda self, *a: None
        nlst = lambda self, pasta: [f"{pasta}/DOBR2024.dbc", "DOSP2024.dbc"]
        size = lambda self, caminho: 10
        sendcmd = lambda self, c: "213 20251223184740"

        def retrbinary(self, comando, receber, bloco):
            receber(Falso.corpo)
    monkeypatch.setattr(ftplib, "FTP", Falso)
    esperas, ftp = [], sim_sinasc.Datasus(dormir=lambda s: esperas.append(s))
    Falso.erros = [TimeoutError("caiu"), ftplib.error_temp("421 cheio")]
    assert ftp.listar("/x") == ["DOBR2024.dbc", "DOSP2024.dbc"] and esperas == [5.0, 10.0]
    assert ftp.ficha("/x/a.dbc") == {"tamanho": 10, "modificado_em": "20251223184740"} and ftp.baixar("/x/a.dbc") == Falso.corpo
    Falso.corpo = b"01234"
    with pytest.raises(rede.ErroDeRede, match="ftp://ftp.datasus.gov.br/x/a.dbc não respondeu após 3 tentativas .EOFError: arquivo pela metade"):
        ftp.baixar("/x/a.dbc")


# --- Privacidade e arquivos -----------------------------------------------------------------------------------


@precisa_dos_motores
def test_nenhum_registro_sai_em_arquivo_resumo_ou_log(tmp_path, capsys):
    coletar(tmp_path, registrar=print)
    escritos = arquivos(tmp_path)
    assert sorted(escritos) == ["saida/nascidos_vivos.parquet", "saida/obitos.parquet", "saida/sim_sinasc.json"]
    log = capsys.readouterr().out
    for texto in [log, *(b.decode("latin-1") for b in escritos.values())]:
        sem_registro(texto)
        # Nenhuma data de óbito ou de nascimento: a única com dia é a da coleta e a dos arquivos.
        assert not re.search(r"(?<!\d)(0[1-9]|[12]\d|3[01])(0[1-9]|1[0-2])202[2-5](?!\d)", texto)
    assert "obitos de 2022: " in log and "dedução: zero nos dois motores" in log and "obitos de 2025, preliminar: " in log
    # Uma linha por município e ano, e nada mais fino.
    for nome in COLUNAS:
        tabela = pq.read_table(tmp_path / "saida" / f"{nome}.parquet")
        assert len({(l["codigo"], l["ano"]) for l in tabela.to_pylist()}) == tabela.num_rows
    # O número escondido não está em lugar nenhum do resumo: nem o verdadeiro de Borá, nem o total da UF.
    resumo = json.loads(escritos["saida/sim_sinasc.json"])
    assert BORA not in json.dumps(resumo) and "SP" not in json.dumps(resumo["anos"])


@precisa_dos_motores
def test_parquets_sem_compressao_com_sha256_e_resumo_com_a_fonte(tmp_path):
    resumo = coletar(tmp_path)
    pasta = tmp_path / "saida"
    assert json.loads((pasta / "sim_sinasc.json").read_text(encoding="utf-8")) == json.loads(json.dumps(resumo))
    assert b"\r" not in (pasta / "sim_sinasc.json").read_bytes()
    for nome, item in resumo["arquivos"].items():
        bruto, meta = (pasta / nome).read_bytes(), pq.read_metadata(pasta / nome)
        assert (item["bytes"], item["sha256"], item["linhas"]) == (len(bruto), rede.sha256(bruto), meta.num_rows)
        assert {meta.row_group(0).column(i).compression for i in range(meta.num_columns)} == {"UNCOMPRESSED"}
    linhas = [(l["ano"], l["codigo"]) for l in pq.read_table(pasta / "obitos.parquet").to_pylist()]
    assert linhas == sorted(set(linhas)) and len(linhas) == 3 * (len(MUNICIPIOS) - 1)
    fontes = resumo["fontes"]["obitos"]
    assert fontes["2024"] == {"url": "ftp://ftp.datasus.gov.br/dissemin/publicos/SIM/CID10/DORES/DOBR2024.dbc", "bytes": len(Ftp().corpo),
                              "last_modified": "Tue, 23 Dec 2025 18:47:40 GMT", "sha256": rede.sha256(Ftp().corpo)}
    assert fontes["2023"]["url"] == sim_sinasc.S3 + CAMINHO and fontes["2023"]["last_modified"] == DATA_S3
    assert (resumo["publicacao"], resumo["supressao"]["k"], resumo["coletado_em"]) == (REGRAS["publicacao"], 5, "2026-12-25T06:00:00Z")


@precisa_dos_motores
def test_mesma_origem_da_os_mesmos_bytes_em_qualquer_ordem_de_registro(tmp_path):
    coletar(tmp_path)
    coletar(tmp_path, nome="de_novo")
    trocadas = {c: l[::-1] for c, l in Origem().linhas.items()}
    coletar(tmp_path, Origem(trocadas), Ftp(trocadas["obitos", 2024]), nome="ao_contrario")
    a, b, c = (arquivos(tmp_path / n) for n in ("saida", "de_novo", "ao_contrario"))
    assert a == b and all(a[n] == c[n] for n in a if n.endswith(".parquet"))


@precisa_dos_motores
def test_reprovacao_e_limite_de_tamanho_preservam_a_saida_anterior(tmp_path):
    coletar(tmp_path)
    antes, apertadas, ruim = arquivos(tmp_path / "saida"), copy.deepcopy(REGRAS), registros("nascidos_vivos", 2024)
    apertadas["superficie"]["maximo_bytes_por_arquivo"] = 500
    with pytest.raises(ErroDeContrato, match="obitos.parquet tem .* bytes, e o limite"):
        coletar(tmp_path, regras=apertadas)
    # O último ano da última tabela: tudo o que veio antes já tinha passado.
    ruim[0]["DTNASC"] = "x"
    with pytest.raises(ErroDeContrato):
        coletar(tmp_path, Origem({("nascidos_vivos", 2024): ruim}))
    assert arquivos(tmp_path / "saida") == antes


@precisa_dos_motores
def test_cache_so_vale_enquanto_a_origem_e_a_copia_forem_as_mesmas(tmp_path):
    cache = tmp_path / "cache"
    primeira, ftp = Origem(), Ftp()
    coletar(tmp_path, primeira, ftp, cache=cache)
    assert len(primeira.baixados()) == 7 and ftp.baixados == ["/dissemin/publicos/SIM/CID10/DORES/DOBR2024.dbc"]
    segunda, ftp = Origem(), Ftp()
    coletar(tmp_path, segunda, ftp, cache=cache, nome="b")
    assert segunda.baixados() == [] and ftp.baixados == [] and arquivos(tmp_path / "saida") == arquivos(tmp_path / "b")
    # Uma cópia que mudou no disco, um arquivo com outra data na origem e um .dbc republicado são baixados de novo.
    (cache / "SINASC_2022_csv.zip").write_bytes(b"x")
    terceira, ftp = Origem(trocar={CAMINHO: (primeira.arquivos[CAMINHO][0], "Tue, 01 Sep 2026 00:00:00 GMT")}), Ftp(modificado="20260101000000")
    coletar(tmp_path, terceira, ftp, cache=cache, nome="c")
    assert sorted(terceira.baixados()) == [CAMINHO, "SINASC/csv/SINASC_2022_csv.zip"] and len(ftp.baixados) == 1


# --- Linha de comando e alcance -------------------------------------------------------------------------------


def test_comando_publicacao_diz_o_que_o_catalogo_manda_e_erro_nao_vira_false(tmp_path, monkeypatch, capsys):
    for ligada in (True, False):
        monkeypatch.setattr(sim_sinasc, "CATALOGO", catalogo_com_chave("sim_sinasc.yaml", ligada, tmp_path))
        assert sim_sinasc.main(["publicacao"]) == 0 and capsys.readouterr().out == f"publicar={str(ligada).lower()}\n"
    caminho = tmp_path / "sim_sinasc.yaml"
    monkeypatch.setattr(sim_sinasc, "CATALOGO", caminho)
    ligado = (RAIZ / "catalogo" / "sim_sinasc.yaml").read_text(encoding="utf-8")
    for texto in ("publicacao: [", "versao: 1", ligado.replace("{ site: true }", "{ site: sim }")):
        caminho.write_text(texto, encoding="utf-8")
        assert sim_sinasc.main(["publicacao"]) == 1
        lido = capsys.readouterr()
        assert lido.out == "" and "::error title=SIM e SINASC, publicação::" in lido.err


@precisa_dos_motores
def test_linha_de_comando(tmp_path, monkeypatch, capsys):
    lista, original = tmp_path / "ibge.json", sim_sinasc.coletar
    lista.write_text(json.dumps({"municipios": [{"codigo": c, "uf": u} for c, u in MUNICIPIOS.items()]}), encoding="utf-8")
    trocar = lambda origem: monkeypatch.setattr(sim_sinasc, "coletar", lambda municipios, saida, cache, regras, registrar, no_ar, isolar: original(
        municipios, saida, cache, REGRAS, origem, Ftp(), AGORA, registrar, no_ar, isolar))
    comando = ["coletar", "--municipios", str(lista), "--saida", str(tmp_path / "saida"), "--cache", str(tmp_path / "cache")]
    trocar(Origem())
    assert sim_sinasc.main(comando) == 0
    assert f"obitos.parquet: {3 * (len(MUNICIPIOS) - 1)} linhas, " in capsys.readouterr().out
    trocar(Origem(trocar={CAMINHO: (zipar(BOM + ";".join(PESSOAIS).encode() + b"\r\n", MEMBRO), DATA_S3)}))
    assert sim_sinasc.main(comando) == 1
    lido = capsys.readouterr()
    assert "::error title=SIM e SINASC, ErroDeContrato::" in lido.out
    sem_registro(lido.out + lido.err)

    def fora_do_ar(*a, **o):
        raise rede.ErroDeRede("não respondeu")
    monkeypatch.setattr(sim_sinasc, "coletar", fora_do_ar)
    assert sim_sinasc.main(comando) == 1 and "ErroDeRede::não respondeu" in capsys.readouterr().out
    lista.write_text('{"municipios": []}', encoding="utf-8")
    assert sim_sinasc.main(comando) == 1 and "ErroDeContrato" in capsys.readouterr().out


def test_alcance_registra_recusa_e_falha_sem_guardar_o_corpo(tmp_path, monkeypatch, capsys):
    def pedir(url, tentativas, cabecalhos, descomprimir):
        assert tentativas == 1 and descomprimir is False
        # Dos arquivos de registros, só o primeiro KB, comprimido; e a API, só na página dela.
        assert (cabecalhos == {"Range": "bytes=0-1023"}) == url.startswith(sim_sinasc.S3) and "limit=" not in url and "vigilancia" not in url
        if "tabnet" in url:
            raise rede.ErroDeRede("sem conexão")
        return resposta(PESSOAIS[3].encode(), status=403 if "apidadosabertos" in url else 206, cabecalhos={"Server": "AmazonS3"})

    def sem_ftp():
        raise ftplib.error_temp("421 cheio")
    rotas = sim_sinasc.alcance(pedir=pedir, ftp=lambda: {"bytes": 2325, "segundos": 0.12})
    assert set(rotas) == {"s3_obitos", "s3_nascidos_vivos", "catalogo", "api", "tabnet", "ftp"}
    assert (rotas["s3_obitos"]["status"], rotas["api"]["status"], rotas["tabnet"]["erro"], rotas["ftp"]["bytes"]) == (206, 403, "sem conexão", 2325)
    assert sim_sinasc.alcance(pedir=pedir, ftp=sem_ftp)["ftp"]["erro"] == "error_temp: 421 cheio"
    monkeypatch.setattr(sim_sinasc, "alcance", lambda: rotas)
    saida = tmp_path / "medicao" / "alcance.json"
    assert sim_sinasc.main(["alcance", "--saida", str(saida)]) == 0 and json.loads(saida.read_text(encoding="utf-8")) == rotas
    texto = capsys.readouterr().out
    assert "s3_obitos: HTTP 206 em 0.01 s" in texto and "tabnet: sem conexão" in texto and "ftp: 2325 bytes em 0.12 s" in texto
    sem_registro(texto + saida.read_text(encoding="utf-8"))


def test_as_rotas_do_alcance_sao_as_da_coleta():
    for nome, t in REAIS["tabelas"].items():
        assert sim_sinasc.ROTAS[f"s3_{nome}"][0] == sim_sinasc.S3 + t["origem"]["arquivo"].format(ano=max(t["preliminares"]))
    pastas = REAIS["tabelas"]["obitos"]["origem"]["ftp"]
    (ano,) = REAIS["tabelas"]["obitos"]["do_ftp"]
    assert sim_sinasc.ARQUIVO_FTP == f"{pastas['definitivos']}/{pastas['prefixo']}{ano}.dbc"


# --- Workflow -------------------------------------------------------------------------------------------------


def test_medicao_e_manual_so_le_e_so_sobe_agregado():
    texto = (RAIZ / ".github" / "workflows" / "sim-sinasc-medicao.yml").read_text(encoding="utf-8")
    w = yaml.safe_load(texto)
    assert w[True] == {"workflow_dispatch": None}                     # o YAML lê a chave "on" como true
    assert w["permissions"] == {"contents": "read"} and w["concurrency"] == {"group": "sim-sinasc-medicao", "cancel-in-progress": False}
    (job,) = w["jobs"].values()
    assert job["runs-on"] == "ubuntu-latest" and job["timeout-minutes"] <= 60 and "permissions" not in job
    comandos = "\n".join(p.get("run", "") for p in job["steps"])
    # O alcance é medido antes, só com requirements.txt; as dependências do SIH entram para a supressão e os dois motores.
    onde = [comandos.index(c) for c in ("pip install -r requirements.txt", "pipeline.sim_sinasc alcance --saida build/medicao/alcance.json", "pipeline coletar --saida build/coleta",
                                        "pip install -r requirements-sih.txt", "pipeline.sim_sinasc coletar --municipios build/coleta/ibge.json --saida build/sim_sinasc\n")]
    assert onde == sorted(onde)
    for proibido in ("schedule:", "deploy-pages", "upload-pages", "git push", "gh release", "secrets.", "github.token", "continue-on-error", "${{", "actions/cache"):
        assert proibido not in texto, proibido
    # Os registros individuais nunca vão para o disco do runner, nem para cache ou artefato. O cache que existe é o do pip.
    assert "--cache" not in comandos
    assert [p["with"]["cache"] for p in job["steps"] if "cache" in p.get("with", {})] == ["pip"]
    (artefato,) = [p for p in job["steps"] if "upload-artifact" in p.get("uses", "")]
    assert artefato["if"] == "always()" and artefato["with"]["path"].split() == ["build/medicao/alcance.json", "build/sim_sinasc/sim_sinasc.json"]


def test_fora_a_medicao_e_o_publicar_nenhum_workflow_mexe_com_sim_e_sinasc():
    for caminho in (RAIZ / ".github" / "workflows").glob("*.yml"):
        if caminho.name not in ("sim-sinasc-medicao.yml", "publicar.yml"):        # o Publicar, em test_sim_sinasc_no_ar.py
            assert "sim_sinasc" not in caminho.read_text(encoding="utf-8"), caminho.name
