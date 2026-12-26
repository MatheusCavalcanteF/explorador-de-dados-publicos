"""Eleições (TSE): comparecimento, votos e votação por partido, por município. Coleta, contrato e os arquivos agregados.

    python -m pipeline.tse coletar --municipios build/coleta/ibge.json --saida build/tse [--isolar PASTA]
        Baixa de cdn.tse.jus.br a tabela de códigos do TSE e do IBGE e dois .zip por eleição de catalogo/tse.yaml (66 MB no total),
        confere tudo e grava votacao.parquet, um partidos_ANO.parquet por eleição e tse.json. Se algo não passa, nada é gravado. Cada
        .csv, de até 181 MB, é lido em fluxo de dentro do .zip, que fica só na memória do comando. Não há cache: a origem gera os
        arquivos de novo quase todo dia, com a hora dentro, e o SHA-256 deles muda mesmo quando os votos não mudam. Com --isolar, a
        pasta da coleta do IBGE, falha da fonte não para o Publicar: o motivo vai para reprovadas.json, e o TSE segue como base isolada
        (isoladas.py). Erro que não é da fonte, como o de regra ou o da lista de municípios, continua parando.

    python -m pipeline.tse alcance --saida build/medicao/alcance.json
        Um pedido pequeno a cada rota oficial, para saber quais respondem a esta máquina. Nunca termina com erro.

    python -m pipeline.tse publicacao
        publicar=true ou publicar=false, por publicacao.site do catálogo. A saída vai para $GITHUB_OUTPUT, e por isso os erros saem em
        stderr.

As regras estão em catalogo/tse.yaml e saíram da medição da fonte real (docs/medicoes/scripts/medir_tse.py). Só usa o que está em
requirements.txt.

**O que nunca se soma.** Turno com turno, cargo com cargo, eleição suplementar com a ordinária, e o arquivo nacional com os estaduais, que
repetem os mesmos registros no mesmo .zip. A única soma é a das zonas eleitorais de um município, no mesmo turno e cargo.

**Município.** O código do TSE não é o do IBGE. A correspondência é a tabela que o próprio TSE publica, conferida com a DTB por UF e nome,
nos dois sentidos: 5.571 para 5.571. Voto no exterior não tem município: fica fora das tabelas, com o total em tse.json.

**Candidato.** O arquivo por candidato, com nome de pessoa, não é baixado. O voto por partido vem de um arquivo que só tem partido.

**Contrato.** A coleta reprova quando:
- o .zip não abre ou não tem o arquivo nacional, ou o cabeçalho, o separador, as aspas ou a codificação mudaram;
- a origem não diz quando o arquivo foi modificado, ou quando foi gerado: as páginas mostram as duas datas;
- um código do TSE não está na tabela, um município está em outra UF, ou o nome dele difere do da DTB sem estar em `nomes_diferentes`;
- aparece eleição, turno, data ou cargo que o catálogo não traz, linha repetida, ou número que não é contagem (a origem usa -1 e -3);
- falta um município onde o cargo foi votado, ou aparece um que o catálogo diz que não votou;
- em qualquer zona, aptos não é comparecimento + abstenções + eleitores de seções não instaladas; os votos não são o comparecimento vezes
  os votos por eleitor; ou não são válidos + anulados + sub judice + em separado + brancos + nulos;
- o arquivo por partido tem mais votos válidos que o de detalhe, ou menos em mais municípios do que o catálogo aceita;
- os totais do país não são os da outra publicação do TSE que o catálogo cita.
"""
from __future__ import annotations

import argparse
import collections
import csv
import io
import json
import os
import re
import sys
import unicodedata
import zipfile
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from . import dtb, ibge_ftp, isoladas, rede
from .contrato import ErroDeContrato
from .inep import ILEGIVEL, _Problemas
from .pib import PASTA_NO_SITE, _gravar_json

CATALOGO = Path(__file__).resolve().parent.parent / "catalogo" / "tse.yaml"
BASE, ONDE, LICENCA = "tse_resultados", "TSE", "cc-by"
CDN = "https://cdn.tse.jus.br/estatistica/sead/odsele/"
VOTACAO, PARTIDOS, RESUMO = "votacao.parquet", "partidos_{ano}.parquet", "tse.json"
ARQUIVOS = ("correspondencia", "detalhe", "partidos")
SIGLAS_UF = {sigla for sigla, _ in dtb.UFS.values()}
EXTERIOR = "ZZ"
SUPLEMENTAR, ORDINARIA = "1", "2"
ESTADO, PAIS, MUNICIPAL = "E", "F", "M"
CODIGO_IBGE, CODIGO_TSE = re.compile(r"[0-9]{7}"), re.compile(r"[0-9]{5}")
DATA = re.compile(r"[0-9]{2}/[0-9]{2}/[0-9]{4}")
GERADO_EM = "%d/%m/%Y %H:%M:%S"
# Caractere de controle nunca aparece em Latin 1. Em UTF-8, quase toda maiúscula acentuada vira um: é assim que a troca de codificação aparece.
CONTROLE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
MAX_CSV = 600_000_000                                       # medido: 181 MB o maior
# Medida publicada: coluna do arquivo de detalhe.
MEDIDAS = {"aptos": "QT_APTOS", "aptos_sem_secao": "QT_ELEITORES_SECOES_NAO_INSTALADAS", "comparecimento": "QT_COMPARECIMENTO", "abstencoes": "QT_ABSTENCOES",
           "votos": "QT_VOTOS", "votos_validos": "QT_TOTAL_VOTOS_VALIDOS", "votos_nominais": "QT_VOTOS_NOMINAIS_VALIDOS", "votos_legenda": "QT_TOTAL_VOTOS_LEG_VALIDOS",
           "votos_brancos": "QT_VOTOS_BRANCOS", "votos_nulos": "QT_TOTAL_VOTOS_NULOS", "votos_anulados": "QT_TOTAL_VOTOS_ANULADOS",
           "votos_sub_judice": "QT_TOTAL_VOTOS_ANUL_SUBJUD", "votos_em_separado": "QT_VOTOS_ANULADOS_APU_SEP"}
DO_PARTIDO = ("QT_VOTOS_NOMINAIS_VALIDOS", "QT_TOTAL_VOTOS_LEG_VALIDOS")
UM_KB = {"Range": "bytes=0-1023"}
ROTAS = {
    "catalogo": ("https://dadosabertos.tse.jus.br/dataset/resultados-2026", None),
    "correspondencia": (CDN + "municipio_tse_ibge/municipio_tse_ibge.zip", UM_KB),
    "detalhe": (CDN + "detalhe_votacao_munzona/detalhe_votacao_munzona_2026.zip", UM_KB),
    "partidos": (CDN + "votacao_partido_munzona/votacao_partido_munzona_2026.zip", UM_KB),
}


class ErroDeRegras(ValueError):
    """catalogo/tse.yaml contradiz as próprias regras."""


# ---------------------------------------------------------------------------------------------------------------
# Regras


def publicar_no_site(regras: dict) -> bool:
    return regras["publicacao"]["site"]


def pasta_no_site(regras: dict) -> str:
    return regras["superficie"]["pasta"]


def nomes_dos_arquivos(regras: dict) -> list[str]:
    """tse.json e os Parquets: tudo o que a coleta grava, e só isso vai para o site."""
    return [RESUMO, VOTACAO, *(PARTIDOS.format(ano=ano) for ano in regras["eleicoes"])]


def isolada(regras: dict) -> dict[str, dict]:
    """O TSE como base isolada (isoladas.bases), ou nada, enquanto o catálogo não mandar publicar."""
    if not publicar_no_site(regras):
        return {}
    pasta = pasta_no_site(regras)
    arquivos = [f"{pasta}/{nome}" for nome in nomes_dos_arquivos(regras)]

    def conferir(copia: Path) -> str | None:
        """O que impede a página de ser desenhada com a versão que está no site: em geral, o catálogo que mudou desde ela."""
        from . import site_tse
        try:
            site_tse.carregar(copia / pasta)
        except site_tse.ErroTse as erro:
            return str(erro)
        return None

    # Só os nomes da lista viram caminho no disco: o que o manifesto trouxer além deles não é pedido nem gravado.
    return {BASE: {"rotulo": "Eleições", "arquivos": arquivos, "reconhecer": arquivos.__contains__, "conferir": conferir}}


def validar(regras: dict) -> None:
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroDeRegras(f"catalogo/tse.yaml: {mensagem}")

    exigir(isinstance(regras, dict) and regras.get("versao") == 1, "versão 1")
    publicacao, superficie = regras.get("publicacao"), regras.get("superficie")
    exigir(isinstance(publicacao, dict) and set(publicacao) == {"site"} and type(publicacao["site"]) is bool, "publicacao só aceita site, como true ou false")
    exigir(isinstance(superficie, dict) and set(superficie) == {"pasta", "maximo_bytes_por_arquivo"} and PASTA_NO_SITE.fullmatch(str(superficie["pasta"]))
           and type(superficie["maximo_bytes_por_arquivo"]) is int, "superficie só aceita pasta, como dados/tse, e maximo_bytes_por_arquivo")
    base = regras.get("base") or {}
    licenca, supressao = base.get("licenca") or {}, base.get("supressao") or {}
    exigir(base.get("id") == BASE and base.get("nome") and base.get("orgao"), f"base precisa de nome, orgao e do id {BASE}")
    exigir(licenca.get("id") == LICENCA and all(str(licenca.get(c) or "").strip() for c in ("nome", "url", "atribuicao", "alteracoes")),
           f"base.licenca: {LICENCA}, com nome, url, atribuicao e alteracoes, que a licença pede")
    exigir(supressao.get("aplica") is False and str(supressao.get("motivo") or "").strip(), "base.supressao: aplica: false, com o motivo")

    arquivos = (regras.get("coleta") or {}).get("arquivos") or {}
    exigir(tuple(arquivos) == ARQUIVOS, f"coleta.arquivos: {', '.join(ARQUIVOS)}")
    for nome, a in arquivos.items():
        url, membro, colunas = str(a.get("url")), str(a.get("membro")), a.get("colunas")
        exigir(url.startswith(CDN) and url.endswith(".zip") and membro.endswith(".csv"), f"{nome}: url de {CDN} e membro .csv")
        exigir(nome == "correspondencia" or ("{ano}" in url and membro.endswith("_{ano}_BRASIL.csv")), f"{nome}: url com {{ano}} e só o membro nacional, _BRASIL")
        exigir(isinstance(colunas, list) and len(set(colunas)) == len(colunas) and all(isinstance(c, str) and re.fullmatch("[A-Z_]+", c) for c in colunas), f"{nome}: colunas")
    exigir(set(MEDIDAS.values()) <= set(arquivos["detalhe"]["colunas"]) and set(DO_PARTIDO) <= set(arquivos["partidos"]["colunas"]), "colunas: falta uma que o pipeline lê")

    nomes = regras.get("nomes_diferentes")
    exigir(isinstance(nomes, dict) and all(isinstance(c, str) and CODIGO_IBGE.fullmatch(c) and isinstance(n.get("tse"), str) and CODIGO_TSE.fullmatch(n["tse"])
                                           and n.get("nome_tse") and n.get("nome_ibge") and normalizar(n["nome_tse"]) != normalizar(n["nome_ibge"]) for c, n in nomes.items()),
           "nomes_diferentes: código do IBGE e do TSE entre aspas, e dois nomes que diferem de fato")
    exigir(len({n["tse"] for n in nomes.values()}) == len(nomes), "nomes_diferentes: código do TSE repetido")

    cargos = regras.get("cargos")
    exigir(isinstance(cargos, dict) and cargos and len({c.get("codigo") for c in cargos.values()}) == len(cargos), "cargos: um código da origem para cada um")
    for nome, c in cargos.items():
        exigir(isinstance(c.get("codigo"), str) and c.get("rotulo") and c.get("abrangencia") in (ESTADO, PAIS, MUNICIPAL) and type(c.get("proporcional")) is bool,
               f"{nome}: codigo entre aspas, rotulo, abrangencia e proporcional")
        exigir(set(c.get("fora", [])) | set(c.get("so_em", [])) <= SIGLAS_UF and not ("fora" in c and "so_em" in c), f"{nome}: fora ou so_em, com siglas de UF")

    eleicoes, codigos = regras.get("eleicoes"), []
    exigir(isinstance(eleicoes, dict) and eleicoes and all(type(a) is int for a in eleicoes) and list(eleicoes) == sorted(eleicoes), "eleicoes: por ano, em ordem")
    for ano, e in eleicoes.items():
        exigir(e.get("rotulo") and type(e.get("partidos_incompletos")) is int and e["partidos_incompletos"] >= 0, f"{ano}: rotulo e partidos_incompletos")
        sem = e.get("sem_eleicao")
        exigir(isinstance(sem, dict) and all(isinstance(c, str) and CODIGO_IBGE.fullmatch(c) and str(m or "").strip() for c, m in sem.items()),
               f"{ano}: sem_eleicao, o código de 7 dígitos entre aspas e o motivo")
        votos = e.get("votos_por_eleitor")
        exigir(isinstance(votos, dict) and all(c in cargos and type(n) is int and n > 1 for c, n in votos.items()), f"{ano}: votos_por_eleitor, só onde é mais de um")
        exigir(isinstance(e.get("turnos"), dict) and list(e["turnos"]) in ([1], [1, 2]), f"{ano}: turnos 1 e 2")
        for turno, t in e["turnos"].items():
            onde, eleitos = f"{ano}, turno {turno}", [c for lista in (t.get("codigos") or {}).values() for c in lista]
            exigir(DATA.fullmatch(str(t.get("data"))) and str(t["data"]).endswith(str(ano)), f"{onde}: data, como 02/10/2022")
            exigir(eleitos and set(eleitos) <= set(cargos) and len(set(eleitos)) == len(eleitos) and all(isinstance(c, str) and c.isdigit() for c in t["codigos"]),
                   f"{onde}: codigos, o da eleição entre aspas e os cargos dela")
            codigos += list(t["codigos"])
            abertos = {c for c in eleitos if turno == 2 and cargos[c]["abrangencia"] != PAIS}
            lugares = t.get("onde", {})
            exigir(set(lugares) == abertos and all((type(v) is int and v > 0) if cargos[c]["abrangencia"] == MUNICIPAL else (isinstance(v, list) and v and set(v) <= SIGLAS_UF)
                                                   for c, v in lugares.items()), f"{onde}: onde, as UFs ou o número de municípios de cada cargo que não é do país inteiro")
            oficial = t.get("oficial") or {}
            exigir(oficial.get("cargo") in eleitos and oficial.get("fonte") and set(oficial) - {"cargo", "fonte"} <= set(MEDIDAS) and type(oficial.get("aptos")) is int,
                   f"{onde}: oficial, com cargo, fonte e aptos")
    exigir(len(set(codigos)) == len(codigos), "eleicoes: código de eleição repetido")
    exigir(isinstance(regras.get("ressalvas"), list) and regras["ressalvas"], "ressalvas")


def carregar_regras(caminho: Path | None = None) -> dict:
    caminho = Path(caminho or CATALOGO)
    try:
        regras = yaml.safe_load(caminho.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as erro:
        raise ErroDeRegras(f"{caminho}: não foi possível ler as regras ({erro})") from None
    validar(regras)
    return regras


# ---------------------------------------------------------------------------------------------------------------
# Municípios


def normalizar(nome: str) -> str:
    """Só letras e algarismos, em maiúsculas e sem acento: "Olho d'Água" e "OLHO D AGUA" ficam iguais."""
    sem_acento = unicodedata.normalize("NFKD", nome.upper()).encode("ascii", "ignore").decode("ascii")
    return re.sub("[^A-Z0-9]", "", sem_acento)


def ler_municipios(caminho: Path) -> dict[str, tuple[str, str]]:
    """{código: (UF, nome)} da DTB, da coleta do IBGE (ibge.json)."""
    try:
        municipios = {m["codigo"]: (m["uf"], m["nome"]) for m in json.loads(Path(caminho).read_text(encoding="utf-8"))["municipios"]}
    except (OSError, ValueError, KeyError, TypeError) as erro:
        raise ErroDeContrato(f"{caminho}: não é a lista de municípios da DTB ({type(erro).__name__}: {erro})") from None
    if not municipios:
        raise ErroDeContrato(f"{caminho}: lista de municípios vazia")
    return municipios


def ler_correspondencia(corpo: bytes, regras: dict, municipios: dict[str, tuple[str, str]]) -> tuple[dict[str, str], str]:
    """({código do TSE: código do IBGE}, quando o arquivo foi gerado). Todo município da DTB tem um código do TSE, e só um."""
    problemas, saida, vistos, gerado = _Problemas(), {}, set(), None
    repetidos = [chave for chave, n in collections.Counter((uf, normalizar(nome)) for uf, nome in municipios.values()).items() if n > 1]
    for uf, nome in repetidos:
        problemas("nome que se repete na mesma UF da DTB", f"{nome}, {uf}")
    for numero, l in _linhas(corpo, regras["coleta"]["arquivos"]["correspondencia"], None, "códigos de município"):
        gerado = gerado or _gerado(l)
        tse, ibge, lugar = l["CD_MUNICIPIO_TSE"], l["CD_MUNICIPIO_IBGE"], f"linha {numero}, {l['CD_MUNICIPIO_TSE']}"
        if not CODIGO_TSE.fullmatch(tse) or ibge not in municipios:
            problemas("código do TSE sem 5 dígitos ou código do IBGE fora da DTB", lugar)
            continue
        if tse in saida or ibge in vistos:
            problemas("código do TSE ou do IBGE repetido", lugar)
            continue
        saida[tse] = ibge
        vistos.add(ibge)
        uf, nome = municipios[ibge]
        if l["SG_UF"] != uf or l["CD_UF_IBGE"] != ibge[:2]:
            problemas("UF diferente da DTB", lugar)
        declarado, igual = regras["nomes_diferentes"].get(ibge), normalizar(l["NM_MUNICIPIO_TSE"]) == normalizar(nome)
        if declarado is None and not igual:
            problemas("nome diferente do da DTB, que nomes_diferentes não traz", f"{lugar}: {l['NM_MUNICIPIO_TSE']!r} e {nome!r}")
        elif declarado and (igual or declarado["tse"] != tse or normalizar(declarado["nome_tse"]) != normalizar(l["NM_MUNICIPIO_TSE"])
                            or normalizar(declarado["nome_ibge"]) != normalizar(nome)):
            problemas("nomes_diferentes não descreve mais o caso", f"{lugar}: {l['NM_MUNICIPIO_TSE']!r} e {nome!r}")
    for ibge in sorted(set(municipios) - vistos):
        problemas("município da DTB sem código do TSE", ibge)
    problemas.levantar(f"{ONDE}: a tabela de códigos de município")
    return saida, gerado


# ---------------------------------------------------------------------------------------------------------------
# Leitura e contrato dos resultados


def _linhas(corpo: bytes, arquivo: dict, ano: int | None, assunto: str):
    """(número da linha, {coluna: texto}) do .csv nacional, em fluxo, depois de conferir o cabeçalho inteiro."""
    onde, membro, colunas = f"{ONDE}, {assunto}", arquivo["membro"].format(ano=ano), arquivo["colunas"]
    try:
        with zipfile.ZipFile(io.BytesIO(corpo)) as z:
            achados = [m for m in z.infolist() if m.filename == membro]
            if len(achados) != 1:
                raise ErroDeContrato(f"{onde}: esperava um {membro} no .zip, achei {len(achados)}")
            if achados[0].compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise ErroDeContrato(f"{onde}: {membro} está no .zip com o método de compressão {achados[0].compress_type}, que não é o da origem")
            if achados[0].file_size > MAX_CSV:
                raise ErroDeContrato(f"{onde}: {membro} com {achados[0].file_size} bytes, acima do limite")
            with z.open(achados[0]) as bruto:
                texto = io.TextIOWrapper(bruto, encoding="latin-1", newline="")
                cabecalho = texto.readline().rstrip("\r\n")
                if cabecalho != ";".join(f'"{c}"' for c in colunas):
                    achadas = [c.strip('"') for c in cabecalho.split(";")]
                    raise ErroDeContrato(f"{onde}: o cabeçalho de {membro} mudou. Faltam {sorted(set(colunas) - set(achadas))[:5]}, há {len(set(achadas) - set(colunas))} que "
                                         "o catálogo não traz, ou mudou a ordem, o separador, as aspas ou a codificação")
                vazio = True
                for numero, celulas in enumerate(csv.reader(texto, delimiter=";", strict=True), start=2):
                    if len(celulas) != len(colunas):
                        raise ErroDeContrato(f"{onde}: linha {numero} com {len(celulas)} colunas, e não {len(colunas)}")
                    if CONTROLE.search("".join(celulas)):
                        raise ErroDeContrato(f"{onde}: linha {numero} com caractere de controle: o arquivo não está mais em Latin 1")
                    vazio = False
                    yield numero, dict(zip(colunas, celulas))
                if vazio:
                    raise ErroDeContrato(f"{onde}: {membro} não tem nenhuma linha")
    except ErroDeContrato:
        raise
    # ValueError é o de um .zip que perdeu o começo: o leitor tenta ir para antes do byte zero.
    except (*ILEGIVEL, csv.Error, OSError, ValueError) as erro:
        raise ErroDeContrato(f"{onde}: o arquivo da origem não pôde ser lido ({type(erro).__name__})") from None


def _gerado(linha: dict) -> str:
    texto = f"{linha['DT_GERACAO']} {linha['HH_GERACAO']}"
    if instante(texto) is None:
        raise ErroDeContrato(f"{ONDE}: {texto!r} não é a data e a hora em que o arquivo foi gerado")
    return texto


def instante(gerado_em: object) -> datetime | None:
    """O DT_GERACAO com o HH_GERACAO, que é no horário de Brasília, ou None se não for uma data."""
    try:
        return datetime.strptime(gerado_em, GERADO_EM)
    except (TypeError, ValueError):
        return None


def modificado(last_modified: object) -> datetime | None:
    """Um Last-Modified em UTC, ou None se não for uma data."""
    try:
        lido = parsedate_to_datetime(last_modified)
        return (lido if lido.tzinfo else lido.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def _contagem(texto: str) -> int | None:
    """Inteiro sem sinal. A origem escreve -1 e -3 no lugar do que não tem, e isso não é contagem."""
    return int(texto) if texto.isascii() and texto.isdigit() else None


class _Apuracao:
    """O que vale para as linhas dos dois arquivos de um ano: que eleição, turno, cargo e lugar é cada uma."""

    def __init__(self, ano: int, regras: dict, codigos: dict[str, str], municipios: dict[str, tuple[str, str]], problemas: _Problemas):
        self.ano, self.codigos, self.municipios, self.problemas = ano, codigos, municipios, problemas
        self.cargos, self.eleicao = regras["cargos"], regras["eleicoes"][ano]
        self.esperado = {(eleicao, self.cargos[c]["codigo"]): (turno, c, t["data"]) for turno, t in self.eleicao["turnos"].items()
                         for eleicao, lista in t["codigos"].items() for c in lista}
        self.suplementares = collections.defaultdict(set)

    def situar(self, numero: int, l: dict) -> tuple[int, str, str, str] | None:
        """(turno, cargo, código do IBGE ou ZZ-código, zona) de uma linha de eleição ordinária. None se for suplementar ou se não passar."""
        lugar, problemas = f"linha {numero}", self.problemas
        if l["ANO_ELEICAO"] != str(self.ano) or l["CD_TIPO_ELEICAO"] not in (SUPLEMENTAR, ORDINARIA):
            problemas("ano ou tipo de eleição que o catálogo não conhece", lugar)
            return None
        # O arquivo por partido perde o zero à esquerda do código.
        tse, uf = l["CD_MUNICIPIO"].zfill(5), l["SG_UF"]
        ibge = self.codigos.get(tse)
        if uf == EXTERIOR:
            if ibge is not None or not CODIGO_TSE.fullmatch(tse):
                problemas("lugar no exterior com código de município brasileiro", f"{lugar}, {tse}")
                return None
        elif ibge is None:
            problemas("código do TSE que a tabela de municípios não traz", f"{lugar}, {tse} em {uf}")
            return None
        elif self.municipios[ibge][0] != uf:
            problemas("UF diferente da DTB", f"{lugar}, {tse} em {uf}")
            return None
        if l["CD_TIPO_ELEICAO"] == SUPLEMENTAR:
            if not DATA.fullmatch(l["DT_ELEICAO"]):
                problemas("eleição suplementar sem data", lugar)
                return None
            self.suplementares[l["CD_ELEICAO"], l["DT_ELEICAO"], l["CD_CARGO"]].add(ibge or tse)
            return None
        achado = self.esperado.get((l["CD_ELEICAO"], l["CD_CARGO"]))
        if achado is None:
            problemas("eleição ou cargo que o catálogo não conhece", f"{lugar}: eleição {l['CD_ELEICAO']}, cargo {l['CD_CARGO']}")
            return None
        turno, cargo, data = achado
        if l["NR_TURNO"] != str(turno) or l["DT_ELEICAO"] != data or l["TP_ABRANGENCIA"] != self.cargos[cargo]["abrangencia"] or l["ST_VOTO_EM_TRANSITO"] != "N":
            problemas("turno, data, abrangência ou voto em trânsito fora do que o catálogo descreve", f"{lugar}, eleição {l['CD_ELEICAO']}")
            return None
        if uf == EXTERIOR and not self.cargos[cargo].get("exterior"):
            problemas("voto no exterior em cargo que não tem", lugar)
            return None
        return turno, cargo, ibge or f"{EXTERIOR}{tse}", l["NR_ZONA"]


def _conferir_contas(m: dict[str, int], concorrentes: int, por_eleitor: int, proporcional: bool) -> list[str]:
    """As contas que fecham em toda zona. O que não fechar, por extenso."""
    contas = {
        "aptos diferente de comparecimento, abstenções e eleitores de seções não instaladas": m["aptos"] == m["comparecimento"] + m["abstencoes"] + m["aptos_sem_secao"],
        f"votos diferente de {por_eleitor} por eleitor que compareceu": m["votos"] == m["comparecimento"] * por_eleitor,
        "votos a concorrentes diferente de válidos, anulados e sub judice": concorrentes == m["votos_validos"] + m["votos_anulados"] + m["votos_sub_judice"],
        "votos diferente de concorrentes, em separado, brancos e nulos": m["votos"] == concorrentes + m["votos_em_separado"] + m["votos_brancos"] + m["votos_nulos"],
        "válidos diferente de nominais e legenda": m["votos_validos"] == m["votos_nominais"] + m["votos_legenda"],
        "voto de legenda em cargo majoritário": proporcional or m["votos_legenda"] == 0,
    }
    return [conta for conta, fecha in contas.items() if not fecha]


def ler_detalhe(corpo: bytes, ano: int, regras: dict, codigos: dict[str, str], municipios: dict[str, tuple[str, str]]) -> dict:
    """{votacao: {(turno, cargo, código): medidas}, exterior: {(turno, cargo): medidas}, zonas, suplementares, ...}, depois do contrato."""
    onde, problemas = f"{ano}, detalhe da apuração", _Problemas()
    apuracao, zonas = _Apuracao(ano, regras, codigos, municipios, problemas), {}
    votacao, exterior = collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter)
    gerado, ultima, por_eleitor = None, "", apuracao.eleicao["votos_por_eleitor"]
    for numero, l in _linhas(corpo, regras["coleta"]["arquivos"]["detalhe"], ano, onde):
        gerado = gerado or _gerado(l)
        chave = apuracao.situar(numero, l)
        if chave is None:
            continue
        turno, cargo, codigo, _ = chave
        lugar = f"linha {numero}, {cargo} em {codigo}, turno {turno}"
        if chave in zonas:
            problemas("município e zona repetidos no mesmo turno e cargo", lugar)
            continue
        medidas = {nome: _contagem(l[coluna]) for nome, coluna in MEDIDAS.items()}
        concorrentes = _contagem(l["QT_VOTOS_CONCORRENTES"])
        if concorrentes is None or None in medidas.values() or not DATA.fullmatch(l["DT_ULTIMA_TOTALIZACAO"]):
            problemas("quantidade que não é contagem, ou data de totalização que não é data", lugar)
            continue
        for conta in _conferir_contas(medidas, concorrentes, por_eleitor.get(cargo, 1), apuracao.cargos[cargo]["proporcional"]):
            problemas(conta, lugar)
        zonas[chave] = (medidas["votos_nominais"], medidas["votos_legenda"])
        alvo = exterior[turno, cargo] if codigo.startswith(EXTERIOR) else votacao[turno, cargo, codigo]
        for nome, n in medidas.items():
            alvo[nome] += n
        dia, mes, a = l["DT_ULTIMA_TOTALIZACAO"].split("/")
        ultima = max(ultima, f"{a}-{mes}-{dia}")
    problemas.levantar(f"{ONDE}, {onde}")
    _conferir_presenca(set(votacao), ano, regras, municipios)
    _conferir_oficial(votacao, exterior, ano, regras)
    return {"gerado_em": gerado, "ultima_totalizacao": ultima, "votacao": votacao, "exterior": exterior, "zonas": zonas, "suplementares": dict(apuracao.suplementares)}


def _conferir_presenca(chaves: set[tuple[int, str, str]], ano: int, regras: dict, municipios: dict[str, tuple[str, str]]) -> None:
    """Em cada turno e cargo, exatamente os municípios que votaram: todos os da DTB, menos os que o catálogo declara."""
    problemas, eleicao = _Problemas(), regras["eleicoes"][ano]
    presentes = collections.defaultdict(set)
    for turno, cargo, codigo in chaves:
        presentes[turno, cargo].add(codigo)
    for turno, t in eleicao["turnos"].items():
        for cargo in (c for lista in t["codigos"].values() for c in lista):
            regra, limite, achados = regras["cargos"][cargo], t.get("onde", {}).get(cargo), presentes[turno, cargo]
            if type(limite) is int:                           # segundo turno para prefeito: só se sabe quantos são
                esperados = achados - set(eleicao["sem_eleicao"])
                if len(achados) != limite:
                    problemas(f"{cargo}, turno {turno}: municípios em número diferente de {limite}", len(achados))
            else:
                esperados = {c for c, (uf, _) in municipios.items() if c not in eleicao["sem_eleicao"] and uf not in regra.get("fora", ())
                             and uf in (limite or regra.get("so_em") or SIGLAS_UF)}
            for codigo in sorted(esperados - achados):
                problemas(f"{cargo}, turno {turno}: município sem linha", codigo)
            for codigo in sorted(achados - esperados):
                problemas(f"{cargo}, turno {turno}: município onde o catálogo diz que não houve votação", codigo)
    problemas.levantar(f"{ONDE}, {ano}: a cobertura")


def _total(votacao: dict, turno: int, cargo: str) -> dict[str, int]:
    soma = dict.fromkeys(MEDIDAS, 0)
    for (t, c, _), medidas in votacao.items():
        if (t, c) == (turno, cargo):
            for nome in MEDIDAS:
                soma[nome] += medidas[nome]
    return soma


def _conferir_oficial(votacao: dict, exterior: dict, ano: int, regras: dict) -> None:
    for turno, t in regras["eleicoes"][ano]["turnos"].items():
        oficial = t["oficial"]
        cargo, total = oficial["cargo"], _total(votacao, turno, oficial["cargo"])
        for medida in (m for m in MEDIDAS if m in oficial):
            achado = total[medida] + exterior.get((turno, cargo), {}).get(medida, 0)
            if achado != oficial[medida]:
                raise ErroDeContrato(f"{ONDE}, {ano}, turno {turno}: {achado} em {medida} para {cargo}, e a publicação oficial ({oficial['fonte']}) tem {oficial[medida]}. "
                                     "Se a Justiça totalizou de novo, meça outra vez e revise catalogo/tse.yaml")


def ler_partidos(corpo: bytes, ano: int, regras: dict, codigos: dict[str, str], municipios: dict[str, tuple[str, str]], detalhe: dict) -> dict:
    """{votos: {(turno, cargo, código, partido): [nominais, legenda]}, siglas, incompletos}, conferido zona a zona com o detalhe."""
    onde, problemas = f"{ano}, votação por partido", _Problemas()
    apuracao, siglas, gerado = _Apuracao(ano, regras, codigos, municipios, problemas), {}, None
    votos, somas = collections.defaultdict(lambda: [0, 0]), collections.defaultdict(lambda: [0, 0])
    for numero, l in _linhas(corpo, regras["coleta"]["arquivos"]["partidos"], ano, onde):
        gerado = gerado or _gerado(l)
        chave = apuracao.situar(numero, l)
        if chave is None:
            continue
        partido, nominais, legenda = _contagem(l["NR_PARTIDO"]), *(_contagem(l[c]) for c in DO_PARTIDO)
        if None in (partido, nominais, legenda) or not l["SG_PARTIDO"] or siglas.setdefault(partido, l["SG_PARTIDO"]) != l["SG_PARTIDO"]:
            problemas("quantidade que não é contagem, ou número de partido sem sigla ou com duas siglas", f"linha {numero}, partido {l['NR_PARTIDO']}")
            continue
        # O mesmo partido vem em mais de uma linha da zona quando concorreu por mais de uma lista: as linhas se somam, e a conferência é a do detalhe.
        turno, cargo, codigo, _ = chave
        for alvo in (somas[chave], *([] if codigo.startswith(EXTERIOR) else [votos[turno, cargo, codigo, partido]])):
            alvo[0] += nominais
            alvo[1] += legenda
    incompletos = set()
    for chave in somas.keys() - detalhe["zonas"].keys():
        problemas("zona que o detalhe da apuração não traz", f"{chave[1]} em {chave[2]}, zona {chave[3]}")
    for chave, validos in detalhe["zonas"].items():
        achados = somas.get(chave, (0, 0))
        if any(a > v for a, v in zip(achados, validos)):
            problemas("mais votos válidos por partido que no detalhe da apuração", f"{chave[1]} em {chave[2]}, zona {chave[3]}: {tuple(achados)} e {validos}")
        elif tuple(achados) != validos:
            incompletos.add(chave[:3])
    problemas.levantar(f"{ONDE}, {onde}")
    lugares, maximo = {codigo for _, _, codigo in incompletos}, regras["eleicoes"][ano]["partidos_incompletos"]
    if len(lugares) > maximo or any(c.startswith(EXTERIOR) for c in lugares):
        raise ErroDeContrato(f"{ONDE}, {onde}: {len(lugares)} municípios com menos votos por partido que no detalhe da apuração, e o catálogo aceita {maximo}. "
                             f"Por exemplo, {sorted(lugares)[:3]}")
    return {"gerado_em": gerado, "siglas": siglas, "incompletos": incompletos, "votos": {c: v for c, v in votos.items() if c[:3] not in incompletos}}


# ---------------------------------------------------------------------------------------------------------------
# Arquivos


def tabela_votacao(anos: dict[int, dict], regras: dict) -> pa.Table:
    """Uma linha por município, eleição, turno e cargo em que ele votou."""
    ordem = {c: i for i, c in enumerate(regras["cargos"])}
    chaves = sorted(((codigo, ano, turno, cargo) for ano, a in anos.items() for turno, cargo, codigo in a["detalhe"]["votacao"]), key=lambda c: (*c[:3], ordem[c[3]]))
    medidas = [anos[ano]["detalhe"]["votacao"][turno, cargo, codigo] for codigo, ano, turno, cargo in chaves]
    colunas = {"codigo": pa.array([c[0] for c in chaves], pa.string()), "ano": pa.array([c[1] for c in chaves], pa.int16()), "turno": pa.array([c[2] for c in chaves], pa.int8()),
               "cargo": pa.array([c[3] for c in chaves], pa.string()),
               "votos_por_eleitor": pa.array([regras["eleicoes"][c[1]]["votos_por_eleitor"].get(c[3], 1) for c in chaves], pa.int8())}
    colunas |= {m: pa.array([linha[m] for linha in medidas], pa.int32()) for m in MEDIDAS}
    return pa.table(colunas | {"partidos_completos": pa.array([(turno, cargo, codigo) not in anos[ano]["partidos"]["incompletos"] for codigo, ano, turno, cargo in chaves], pa.bool_())})


def tabela_partidos(ano: int, partidos: dict, regras: dict) -> pa.Table:
    """Uma linha por município, turno, cargo e partido que concorreu, só com votos válidos."""
    ordem = {c: i for i, c in enumerate(regras["cargos"])}
    chaves = sorted(partidos["votos"], key=lambda c: (c[0], ordem[c[1]], c[2], c[3]))
    return pa.table({
        "ano": pa.array([ano] * len(chaves), pa.int16()), "turno": pa.array([c[0] for c in chaves], pa.int8()), "cargo": pa.array([c[1] for c in chaves], pa.string()),
        "codigo": pa.array([c[2] for c in chaves], pa.string()), "partido": pa.array([c[3] for c in chaves], pa.int16()),
        "sigla": pa.array([partidos["siglas"][c[3]] for c in chaves], pa.string()),
        "votos_nominais": pa.array([partidos["votos"][c][0] for c in chaves], pa.int32()), "votos_legenda": pa.array([partidos["votos"][c][1] for c in chaves], pa.int32())})


def resumir(ano: int, detalhe: dict, partidos: dict, regras: dict) -> dict:
    """O que tse.json diz de uma eleição: totais do país por turno e cargo, o exterior à parte, e o que ficou de fora."""
    eleicao, cargos = regras["eleicoes"][ano], {c["codigo"]: nome for nome, c in regras["cargos"].items()}
    turnos = {}
    for turno, t in eleicao["turnos"].items():
        por_cargo = {}
        for cargo in (c for lista in t["codigos"].values() for c in lista):
            por_cargo[cargo] = {"municipios": sum(chave[:2] == (turno, cargo) for chave in detalhe["votacao"]), "votos_por_eleitor": eleicao["votos_por_eleitor"].get(cargo, 1),
                                "nos_municipios": _total(detalhe["votacao"], turno, cargo)}
            if (turno, cargo) in detalhe["exterior"]:
                por_cargo[cargo]["no_exterior"] = {m: detalhe["exterior"][turno, cargo][m] for m in MEDIDAS}
        turnos[str(turno)] = {"data": t["data"], "oficial": t["oficial"], "cargos": por_cargo}
    suplementares = [{"eleicao": e, "data": "-".join(reversed(data.split("/"))), "cargo": cargos.get(cargo, cargo), "municipios": sorted(lugares)}
                     for (e, data, cargo), lugares in detalhe["suplementares"].items()]
    return {"rotulo": eleicao["rotulo"], "ultima_totalizacao": detalhe["ultima_totalizacao"], "turnos": turnos, "sem_eleicao": eleicao["sem_eleicao"],
            "partidos": {str(n): partidos["siglas"][n] for n in sorted(partidos["siglas"])},
            "partidos_incompletos": [{"codigo": codigo, "turno": turno, "cargo": cargo} for codigo, turno, cargo in sorted((c, t, g) for t, g, c in partidos["incompletos"])],
            "suplementares_fora_das_tabelas": sorted(suplementares, key=lambda s: (s["data"], s["eleicao"], s["cargo"]))}


def gravar(tabelas: dict[str, pa.Table], resumo: dict, saida: Path, regras: dict) -> dict:
    """Os Parquets e, por último, tse.json com o SHA-256 deles: sem o tse.json, a pasta não vale. Devolve o resumo."""
    limite, brutos = regras["superficie"]["maximo_bytes_por_arquivo"], {}
    for nome, dados in tabelas.items():
        destino = pa.BufferOutputStream()
        # Sem compressão, como os outros arquivos: o host comprime em gzip, e o leitor do navegador dispensa descompressor.
        pq.write_table(dados, destino, compression="NONE")
        brutos[nome] = destino.getvalue().to_pybytes()
        if len(brutos[nome]) > limite:
            raise ErroDeContrato(f"{ONDE}: {nome} com {len(brutos[nome])} bytes, acima do limite de {limite}")
    saida.mkdir(parents=True, exist_ok=True)
    (saida / RESUMO).unlink(missing_ok=True)
    for nome, bruto in brutos.items():
        parcial = saida / (nome + ".part")
        parcial.write_bytes(bruto)
        os.replace(parcial, saida / nome)
    resumo = resumo | {"arquivos": {nome: {"linhas": tabelas[nome].num_rows, "bytes": len(bruto), "sha256": rede.sha256(bruto)} for nome, bruto in brutos.items()}}
    _gravar_json(saida / RESUMO, resumo)
    return resumo


def coletar(municipios: dict[str, tuple[str, str]], saida: Path, regras: dict | None = None, pedir=None, agora: datetime | None = None) -> dict:
    regras, pedir = regras or carregar_regras(), pedir or rede.pedir
    arquivos, coletado_em = regras["coleta"]["arquivos"], (agora or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def baixar(nome: str, ano: int | None = None) -> tuple[bytes, dict]:
        url = arquivos[nome]["url"].format(ano=ano)
        resposta = ibge_ftp.baixar(url, pedir, ONDE)
        if modificado(resposta.cabecalho("Last-Modified")) is None:
            raise ErroDeContrato(f"{ONDE}: {url} sem cabeçalho Last-Modified válido")
        return resposta.corpo, {"url": url, "bytes": len(resposta.corpo), "last_modified": resposta.cabecalho("Last-Modified"), "sha256": rede.sha256(resposta.corpo)}

    corpo, fonte = baixar("correspondencia")
    codigos, gerado = ler_correspondencia(corpo, regras, municipios)
    correspondencia = {"fonte": fonte | {"gerado_em": gerado}, "municipios": len(codigos), "nomes_diferentes": regras["nomes_diferentes"]}
    lidos, anos, tabelas = {}, {}, {}
    for ano in regras["eleicoes"]:
        corpo, fonte_detalhe = baixar("detalhe", ano)
        detalhe = ler_detalhe(corpo, ano, regras, codigos, municipios)
        corpo, fonte_partidos = baixar("partidos", ano)
        partidos = ler_partidos(corpo, ano, regras, codigos, municipios, detalhe)
        anos[str(ano)] = {"fontes": {"detalhe": fonte_detalhe | {"gerado_em": detalhe["gerado_em"]}, "partidos": fonte_partidos | {"gerado_em": partidos["gerado_em"]}},
                          **resumir(ano, detalhe, partidos, regras)}
        tabelas[PARTIDOS.format(ano=ano)] = tabela_partidos(ano, partidos, regras)
        lidos[ano] = {"detalhe": {"votacao": detalhe["votacao"]}, "partidos": {"incompletos": partidos["incompletos"]}}
    base = regras["base"]
    resumo = {
        "coletado_em": coletado_em, "catalogo": "catalogo/tse.yaml", "publicacao": regras["publicacao"],
        "base": {c: base[c] for c in ("id", "nome", "orgao", "licenca")}, "supressao": base["supressao"],
        "cargos": {nome: c["rotulo"] for nome, c in regras["cargos"].items()}, "medidas": MEDIDAS,
        "correspondencia": correspondencia, "ressalvas": regras["ressalvas"], "anos": anos}
    return gravar({VOTACAO: tabela_votacao(lidos, regras)} | tabelas, resumo, Path(saida), regras)


def alcance(rotas: dict = ROTAS, pedir=None) -> dict:
    saida = {}
    for nome, (url, cabecalhos) in rotas.items():
        try:
            r = (pedir or rede.pedir)(url, tentativas=1, cabecalhos=cabecalhos, descomprimir=False)
            saida[nome] = {"url": url, "status": r.status, "segundos": round(r.segundos, 2)}
        except rede.ErroDeRede as erro:
            saida[nome] = {"url": url, "erro": str(erro)}
    return saida


# ---------------------------------------------------------------------------------------------------------------
# Linha de comando


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.tse")
    sub = parser.add_subparsers(dest="comando", required=True)
    p = sub.add_parser("coletar")
    p.add_argument("--municipios", type=Path, required=True, help="ibge.json de `python -m pipeline coletar`: a lista de municípios da DTB")
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--isolar", type=Path, metavar="PASTA",
                   help="a pasta da coleta do IBGE: falha da fonte vai para reprovadas.json dela, e o comando termina sem erro")
    p = sub.add_parser("alcance", help="que rotas oficiais respondem a esta máquina")
    p.add_argument("--saida", type=Path, required=True)
    sub.add_parser("publicacao", help="publicar=true ou false, para $GITHUB_OUTPUT")
    args = parser.parse_args(argv)
    if args.comando == "publicacao":
        try:
            print(f"publicar={'true' if publicar_no_site(carregar_regras()) else 'false'}")
        except ErroDeRegras as erro:
            print(f"::error title=TSE, publicação::{erro}", file=sys.stderr)
            return 1
        return 0
    if args.comando == "alcance":
        rotas = alcance()
        args.saida.parent.mkdir(parents=True, exist_ok=True)
        _gravar_json(args.saida, rotas)
        for nome, rota in rotas.items():
            print(f"{nome}: " + (rota["erro"] if "erro" in rota else f"HTTP {rota['status']} em {rota['segundos']} s"))
        return 0
    try:
        # Fora do isolamento: as regras e a lista de municípios são do próprio build, e não da fonte do TSE.
        regras, municipios = carregar_regras(), ler_municipios(args.municipios)
        if args.isolar is None:
            resumo = coletar(municipios, args.saida, regras)
        elif not isolada(regras):
            raise ErroDeRegras("--isolar só vale com publicacao: {site: true} em catalogo/tse.yaml: sem isso o TSE não vai ao site, e não há o que isolar")
        else:
            resumo, reprovacao = isoladas.tentar(lambda: coletar(municipios, args.saida, regras))
            quando = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            isoladas.registrar(args.isolar, "coleta", {BASE: reprovacao}, quando, juntar=True)
            if reprovacao:
                print(f"::warning title=Base reprovada: {BASE}::{reprovacao['motivo']} O Publicar segue sem ela; o passo seguinte tenta "
                      "manter a versão que está no site, e a execução termina vermelha.")
                return 0
    except (ErroDeContrato, ErroDeRegras, rede.ErroDeRede) as erro:
        print(f"::error title=TSE, {type(erro).__name__}::{erro}")
        return 1
    print(f"Correspondência: {resumo['correspondencia']['municipios']} municípios, {len(resumo['correspondencia']['nomes_diferentes'])} com nome diferente nos dois órgãos")
    for ano, item in resumo["anos"].items():
        for turno, t in item["turnos"].items():
            for cargo, c in t["cargos"].items():
                n = c["nos_municipios"]
                print(f"{ano}, turno {turno}, {cargo}: {c['municipios']} municípios, {n['aptos']} aptos, {n['comparecimento']} compareceram, {n['votos_validos']} votos válidos")
        print(f"{ano}: {len({p['codigo'] for p in item['partidos_incompletos']})} municípios sem o voto por partido; {len(item['suplementares_fora_das_tabelas'])} eleições suplementares fora")
    for nome, arquivo in resumo["arquivos"].items():
        print(f"{nome}: {arquivo['linhas']} linhas, {arquivo['bytes']} bytes, em {args.saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
