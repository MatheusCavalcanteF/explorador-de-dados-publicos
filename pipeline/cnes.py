"""Cadastro Nacional de Estabelecimentos de Saúde (Ministério da Saúde): leitos e estabelecimentos por município. Coleta, contrato e
os arquivos agregados. Fora do site.

    python -m pipeline.cnes coletar --municipios build/coleta/ibge.json --saida build/cnes [--cache PASTA] [--isolar PASTA]
        Baixa do OpenDataSUS os arquivos de leitos dos anos de catalogo/cnes.yaml e a cópia do dia do cadastro, confere tudo e
        grava leitos.parquet, estabelecimentos.parquet e cnes.json. Se algo não passa, nada é gravado. Com --cache, a cópia
        guardada só vale se o tamanho, a data e o ETag forem os que a origem diz agora e o SHA-256 bater. A cópia do cadastro
        tem nome e contato de quem atende como pessoa física: PASTA nunca vai para o git. Com --isolar, a pasta da coleta do
        IBGE, falha da fonte não para o Publicar: o motivo vai para reprovadas.json, e o CNES segue como base isolada
        (isoladas.py). Erro que não é da fonte, como o de regra ou o da lista de municípios, continua parando.

    python -m pipeline.cnes alcance --saida build/medicao/alcance.json
        Um pedido pequeno a cada rota oficial, para saber quais respondem a esta máquina. Nunca termina com erro.

    python -m pipeline.cnes publicacao
        publicar=true ou publicar=false, por publicacao.site do catálogo. A saída vai para $GITHUB_OUTPUT, e por isso os erros
        saem em stderr.

As regras estão em catalogo/cnes.yaml e saíram da medição da fonte real (docs/medicoes/scripts/medir_cnes.py). Só usa o que está
em requirements.txt.

**Estoque.** Leito e estabelecimento são quantidades num momento, e não acontecimentos: somar meses contaria o mesmo leito várias
vezes. O arquivo de leitos de um ano traz um mês embaixo do outro, e daqui sai uma competência só de cada ano: dezembro, se o ano
fechou, ou a última, se ainda está aberto. As outras servem para conferir a série, e não entram em conta nenhuma. O cadastro não
tem competência: a posição é a data do arquivo.

**Município.** A origem usa 6 dígitos, e a DTB, 7. Os 6 primeiros são únicos na DTB, e é por eles que o código vira o de 7. O código
é sempre texto. Um que não está na DTB reprova a coleta, a não ser em registro desativado do cadastro, que não é contado.

**Contrato.** A coleta reprova quando:
- o .zip não abre, tem outro arquivo dentro, ou o .csv mudou de colunas, de ordem ou de largura;
- a origem não diz a data de modificação do arquivo, ou já tem o arquivo de um ano que o catálogo não conhece;
- falta um mês no meio do ano, o ano fechado não vai até dezembro, ou a última competência do aberto é anterior à do catálogo;
- uma unidade aparece duas vezes na mesma competência, ou um estabelecimento, duas vezes no cadastro;
- um número não é inteiro, uma parte passa do total (leitos do SUS, de UTI) ou as UTIs não somam o total delas;
- a UF não é a do código do município, um tipo de unidade não está no catálogo, ou falta alguma UF;
- um grupo que seria publicado tem estabelecimento de pessoa física;
- o total do país sai da faixa do catálogo, ou muda de um mês para o seguinte mais do que o arquivo inteiro mudaria.

As mensagens de erro dizem a linha do arquivo e o código do município, e nunca o nome nem o registro do estabelecimento.
"""
from __future__ import annotations

import argparse
import collections
import csv
import ftplib
import io
import json
import re
import sys
import time
import zipfile
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from . import dtb, isoladas, rede
from .contrato import ErroDeContrato
from .inep import ILEGIVEL, _Problemas
from .pib import PASTA_NO_SITE, _gravar_json, _ler_indice, _positivo, ler_municipios

CATALOGO = Path(__file__).resolve().parent.parent / "catalogo" / "cnes.yaml"
LEITOR = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
BASE = "ms_cnes"                                            # o id da base, no catálogo, em reprovadas.json e no manifesto
ONDE = "CNES"
S3 = "https://s3.sa-east-1.amazonaws.com/ckan.saude.gov.br/"
RESUMO, INDICE = "cnes.json", "indice.json"
UNIDADES, TOTAL = "unidades_com_leito", "estabelecimentos"  # as duas métricas que são contagem de linhas
INTEIRO = re.compile(r"0|[1-9][0-9]{0,8}")                  # cabe em 32 bits, que o navegador lê como número comum
CODIGO_6 = re.compile(r"[0-9]{6}")
PESSOA_FISICA = "4"                                         # o começo do código de natureza jurídica
# Como no resto do site: o Brasil não tem horário de verão desde 2019.
BRASILIA = timezone(timedelta(hours=-3))
UM_KB = {"Range": "bytes=0-1023"}
# Um pedido pequeno a cada rota oficial e sem credencial: endereço e cabeçalhos. O pipeline usa as duas primeiras; as outras são
# para comparar o alcance, como o FTP do DATASUS (_no_ftp).
ROTAS = {
    "s3_leitos": (S3 + "Leitos_SUS/Leitos_csv_2026.zip", UM_KB),
    "s3_estabelecimentos": (S3 + "CNES/cnes_estabelecimentos_csv.zip", UM_KB),
    "catalogo": ("https://dadosabertos.saude.gov.br/dataset/hospitais-e-leitos", None),
    "api": ("https://apidadosabertos.saude.gov.br/assistencia-a-saude/cnes-leitos?nu_comp=202512&limit=1&offset=0", None),
    "tabnet": ("http://tabnet.datasus.gov.br/cgi/deftohtm.exe?cnes/cnv/leiintbr.def", None),
}
FTP, ARQUIVO_FTP = "ftp.datasus.gov.br", "/dissemin/publicos/CNES/200508_/Dados/LT/LTRR2512.dbc"


class ErroDeRegras(ValueError):
    """catalogo/cnes.yaml contradiz as próprias regras."""


# ---------------------------------------------------------------------------------------------------------------
# Regras


def publicar_no_site(regras: dict) -> bool:
    return regras["publicacao"]["site"]


def pasta_no_site(regras: dict) -> str:
    return regras["superficie"]["pasta"]


def isolada(regras: dict) -> dict[str, dict]:
    """O CNES como base isolada (isoladas.bases), ou nada, enquanto o catálogo não mandar publicar."""
    if not publicar_no_site(regras):
        return {}
    pasta = pasta_no_site(regras)
    arquivos = [f"{pasta}/{nome}" for nome in (RESUMO, *(t["arquivo"] for t in regras["tabelas"].values()))]

    def conferir(copia: Path) -> str | None:
        """O que impede a página de ser desenhada com a versão que está no site: em geral, o catálogo que mudou desde ela."""
        from . import site_cnes
        try:
            site_cnes.carregar(copia / pasta)
        except site_cnes.ErroCnes as erro:
            return str(erro)
        return None

    # Só os nomes da lista viram caminho no disco: o que o manifesto trouxer além deles não é pedido nem gravado.
    return {BASE: {"rotulo": "Leitos e estabelecimentos de saúde", "arquivos": arquivos, "reconhecer": arquivos.__contains__, "conferir": conferir}}


def _faixa(valor) -> bool:
    return isinstance(valor, list) and len(valor) == 2 and all(type(v) is int for v in valor) and 0 < valor[0] < valor[1]


def validar(regras: dict) -> None:
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroDeRegras(f"catalogo/cnes.yaml: {mensagem}")

    exigir(isinstance(regras, dict) and regras.get("versao") == 1, "versão 1")
    publicacao, superficie = regras.get("publicacao"), regras.get("superficie")
    exigir(isinstance(publicacao, dict) and set(publicacao) == {"site"} and type(publicacao["site"]) is bool,
           "publicacao só aceita site, como true ou false")
    exigir(isinstance(superficie, dict) and set(superficie) == {"pasta", "maximo_bytes_por_arquivo"}
           and PASTA_NO_SITE.fullmatch(str(superficie["pasta"])) and type(superficie["maximo_bytes_por_arquivo"]) is int,
           "superficie só aceita pasta, como dados/cnes, e maximo_bytes_por_arquivo")
    base = regras.get("base") or {}
    exigir(all(base.get(c) for c in ("nome", "orgao", "licenca")) and base.get("id") == BASE, f"base precisa de nome, orgao, licenca e do id {BASE}")
    supressao = base.get("supressao") or {}
    exigir(supressao.get("aplica") is False and str(supressao.get("motivo") or "").strip(), "base.supressao: aplica: false, com o motivo")

    estoque = regras.get("estoque") or {}
    exigir(str(estoque.get("regra") or "").strip(), "estoque.regra: por que os meses não se somam")
    leitos = estoque.get("leitos") or {}
    fechados, aberto = leitos.get("fechados"), leitos.get("aberto") or {}
    exigir(isinstance(fechados, dict) and fechados and all(type(a) is int and c == a * 100 + 12 for a, c in fechados.items()),
           "estoque.leitos.fechados: de cada ano fechado, só a competência de dezembro")
    exigir(type(aberto.get("ano")) is int and type(aberto.get("minima")) is int and aberto["minima"] // 100 == aberto["ano"] and 1 <= aberto["minima"] % 100 <= 12,
           "estoque.leitos.aberto: o ano e a competência mínima dele")
    exigir([*sorted(fechados), aberto["ano"]] == list(range(min(fechados), aberto["ano"] + 1)), "estoque.leitos: anos seguidos, e o aberto é o último")

    coleta = regras.get("coleta") or {}
    exigir(coleta.get("origem") == S3 and coleta.get("codificacao") == "latin-1" and coleta.get("separador") == ";", f"coleta: origem {S3}, latin-1 e ;")
    tipos = regras.get("tipos")
    exigir(isinstance(tipos, dict) and tipos and all(isinstance(t, str) and re.fullmatch(r"[0-9]{2}", t) and n for t, n in tipos.items()),
           "tipos: código de 2 dígitos entre aspas, e o nome")
    tabelas = regras.get("tabelas")
    exigir(isinstance(tabelas, dict) and set(tabelas) == {"leitos", "estabelecimentos"}, "tabelas: leitos e estabelecimentos")
    for nome, t in tabelas.items():
        origem, metricas = coleta.get(nome) or {}, t.get("metricas") or {}
        colunas = origem.get("colunas")
        exigir(isinstance(colunas, list) and len(set(colunas)) == len(colunas) > 1 and str(origem.get("arquivo")).endswith(".zip")
               and str(origem.get("membro")).endswith(".csv"), f"coleta.{nome}: arquivo .zip, membro .csv e colunas sem repetição")
        exigir(re.fullmatch(r"[a-z]+\.parquet", str(t.get("arquivo"))) and t.get("chave") == {"leitos": ["codigo", "competencia"], "estabelecimentos": ["codigo"]}[nome],
               f"{nome}: arquivo .parquet e chave")
        exigir(next(iter(metricas), None) == {"leitos": UNIDADES, "estabelecimentos": TOTAL}[nome], f"{nome}: a primeira métrica é a contagem de unidades")
        for m, r in metricas.items():
            exigir(re.fullmatch(r"[a-z]+(_[a-z]+)*", m) and r.get("rotulo") and r.get("unidade"), f"{m}: nome, rotulo e unidade")
            exigir(r.get("coluna", colunas[0]) in colunas, f"{m}: coluna que não está em coleta.{nome}.colunas")
            exigir(r.get("parte_de") is None or (r["parte_de"] in metricas and r["parte_de"] != m), f"{m}: parte_de é outra métrica da tabela")
            exigir(set(r.get("tipos", [])) <= set(tipos), f"{m}: tipo que não está em tipos")
        exigir(all(_faixa(f) for f in (t.get("faixas") or {"": None}).values()), f"{nome}: faixas, com mínimo e máximo")
    leitos, cadastro = tabelas["leitos"], tabelas["estabelecimentos"]
    exigir(set(leitos["faixas"]) == {"leitos_existentes", "municipios"} and set(cadastro["faixas"]) == {TOTAL}, "faixas: leitos_existentes e municipios; e estabelecimentos")
    exigir(leitos.get("tipos") and set(leitos["tipos"]) <= set(tipos), "leitos.tipos: os tipos de unidade da lista")
    exigir(all(r.get("coluna") for m, r in leitos["metricas"].items() if m != UNIDADES), "leitos: a coluna de cada métrica")
    colunas = coleta["leitos"]["colunas"]
    exigir(isinstance(leitos.get("somas"), list) and all({s["total"], *s["parcelas"]} <= set(colunas) and len(s["parcelas"]) > 1 for s in leitos["somas"]),
           "leitos.somas: total e parcelas, colunas do arquivo")
    pares = leitos.get("nao_passa_de")
    exigir(isinstance(pares, list) and all(isinstance(p, list) and len(p) == 2 and set(p) <= set(leitos["metricas"]) - {UNIDADES} for p in pares),
           "leitos.nao_passa_de: lista de pares de métricas de leitos")
    exigir(_positivo(leitos.get("variacao_mensal_maxima_pct")) and leitos["variacao_mensal_maxima_pct"] <= 5, "leitos.variacao_mensal_maxima_pct: até 5")
    grupos = {m: r for m, r in cadastro["metricas"].items() if m != TOTAL}
    exigir(all(r.get("tipos") and r.get("parte_de") == TOTAL for r in grupos.values()), "estabelecimentos: cada grupo tem os tipos e é parte do total")
    usados = [t for r in grupos.values() for t in r["tipos"]]
    exigir(len(set(usados)) == len(usados), "estabelecimentos: um tipo em dois grupos seria contado duas vezes")
    # O consultório isolado é, quase sempre, uma pessoa: sozinho num grupo, a contagem seria a de profissionais.
    exigir("22" not in usados, "estabelecimentos: consultório isolado (22) não pode ser recorte")
    exigir(all(type(cadastro.get(c)) is int and cadastro[c] >= 0 for c in ("maximo_sem_tipo", "maximo_municipios_sem_ativo")),
           "estabelecimentos: maximo_sem_tipo e maximo_municipios_sem_ativo")
    exigir(isinstance(regras.get("ressalvas"), list) and regras["ressalvas"], "ressalvas")


def carregar_regras(caminho: Path | None = None) -> dict:
    caminho = Path(caminho or CATALOGO)
    try:
        regras = yaml.load(caminho.read_text(encoding="utf-8"), Loader=LEITOR)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as erro:
        raise ErroDeRegras(f"{caminho}: não foi possível ler as regras ({erro})") from None
    validar(regras)
    return regras


def correspondencia(municipios: dict[str, str]) -> dict[str, str]:
    """{6 primeiros dígitos: código de 7}. Só vale se os 6 forem únicos, como são na DTB."""
    de6 = {codigo[:6]: codigo for codigo in municipios}
    if len(de6) != len(municipios) or not all(re.fullmatch(r"[0-9]{7}", c) for c in municipios):
        raise ErroDeContrato(f"{ONDE}: a lista de municípios tem código fora de 7 dígitos, ou dois com os mesmos 6 primeiros")
    return de6


# ---------------------------------------------------------------------------------------------------------------
# Origem e cache


def _instante(last_modified: object) -> datetime | None:
    """Um Last-Modified em UTC, ou None se não for uma data."""
    try:
        lido = parsedate_to_datetime(last_modified)
        return (lido if lido.tzinfo else lido.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def conferir_ano_novo(regras: dict, pedir) -> None:
    """O ano aberto do catálogo é o último da origem. Arquivo que não existe responde 403 no S3."""
    seguinte = regras["estoque"]["leitos"]["aberto"]["ano"] + 1
    url = S3 + regras["coleta"]["leitos"]["arquivo"].format(ano=seguinte)
    status = pedir(url, metodo="HEAD").status
    if status == 200:
        raise ErroDeContrato(f"{ONDE}: a origem já tem o arquivo de leitos de {seguinte} ({url}). Meça com docs/medicoes/scripts/medir_cnes.py, passe "
                             f"{seguinte - 1} para os anos fechados e revise catalogo/cnes.yaml.")
    if status not in (403, 404):
        raise ErroDeContrato(f"{ONDE}: HTTP {status} em {url}")


def obter(url: str, cache: Path | None, pedir) -> tuple[bytes, dict]:
    """(corpo, fonte). Com `cache`, usa a cópia se a origem ainda diz o mesmo tamanho, data e ETag e o SHA-256 confere."""
    arquivo = indice = None
    if cache is not None:
        cache.mkdir(parents=True, exist_ok=True)
        arquivo, indice = cache / url.rsplit("/", 1)[-1], _ler_indice(cache)
        # Recusa não traz ETag: segue para o pedido inteiro, que diz o status.
        guardado, identidade = indice.get(url) or {}, _identidade(pedir(url, metodo="HEAD"))
        if None not in identidade.values() and {c: guardado.get(c) for c in identidade} == identidade and arquivo.is_file():
            corpo = arquivo.read_bytes()
            if rede.sha256(corpo) == guardado.get("sha256"):
                return corpo, _fonte(url, corpo, guardado["last_modified"])
    resposta = pedir(url, tempo=300, descomprimir=False)
    if resposta.status != 200:
        raise ErroDeContrato(f"{ONDE}: HTTP {resposta.status} em {url}")
    fonte = _fonte(url, resposta.corpo, resposta.cabecalho("Last-Modified"))
    if cache is not None:
        parcial = arquivo.with_name(arquivo.name + ".part")
        parcial.write_bytes(resposta.corpo)
        parcial.replace(arquivo)
        _gravar_json(cache / INDICE, indice | {url: _identidade(resposta) | {"sha256": fonte["sha256"]}})
    return resposta.corpo, fonte


def _identidade(resposta: rede.Resposta) -> dict:
    return {"tamanho": resposta.cabecalho("Content-Length"), "last_modified": resposta.cabecalho("Last-Modified"), "etag": resposta.cabecalho("ETag")}


def _fonte(url: str, corpo: bytes, last_modified: str | None) -> dict:
    # A data diz de que dia é o cadastro, e vai para a página: sem ela, o número não teria referência.
    if _instante(last_modified) is None:
        raise ErroDeContrato(f"{ONDE}: {url} sem cabeçalho Last-Modified válido ({last_modified!r})")
    return {"url": url, "bytes": len(corpo), "last_modified": last_modified, "sha256": rede.sha256(corpo)}


# ---------------------------------------------------------------------------------------------------------------
# Contrato dos arquivos


def _linhas(zip_: bytes, origem: dict, coleta: dict, membro: str, onde: str):
    """(número da linha, valores) do .csv dentro do .zip, depois de conferir as colunas. O arquivo é lido aos poucos."""
    try:
        with zipfile.ZipFile(io.BytesIO(zip_)) as z:
            nomes = [m.filename for m in z.infolist()]
            if nomes != [membro]:
                raise ErroDeContrato(f"{onde}: esperava só {membro} no .zip, achei {nomes[:5]}")
            if (metodo := z.getinfo(membro).compress_type) not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise ErroDeContrato(f"{onde}: {membro} está no .zip com o método de compressão {metodo}, que não é o da origem")
            with z.open(membro) as aberto, io.TextIOWrapper(aberto, encoding=coleta["codificacao"], newline="") as texto:
                leitor = csv.reader(texto, delimiter=coleta["separador"], strict=True)
                colunas = next(leitor, None)
                if colunas != origem["colunas"]:
                    lidas = colunas or []
                    raise ErroDeContrato(f"{onde}: as colunas mudaram. Faltam {sorted(set(origem['colunas']) - set(lidas))}, sobram "
                                         f"{sorted(set(lidas) - set(origem['colunas']))[:5]}, e a ordem {'é outra' if sorted(lidas) == sorted(origem['colunas']) else 'não foi comparada'}")
                for valores in leitor:
                    if len(valores) != len(colunas):
                        raise ErroDeContrato(f"{onde}: a linha {leitor.line_num} tem {len(valores)} colunas, e o cabeçalho, {len(colunas)}")
                    yield leitor.line_num, valores
    except ErroDeContrato:
        raise
    # Tudo aqui é lido da memória. ValueError é o de um .zip que manda ler antes do começo dele, e RuntimeError, o de um marcado
    # como cifrado.
    except (*ILEGIVEL, csv.Error, ValueError, RuntimeError) as erro:
        raise ErroDeContrato(f"{onde}: o arquivo da origem não abre ({type(erro).__name__}: {erro})") from None


def ler_leitos(zip_: bytes, ano: int, regras: dict, municipios: dict[str, str], de6: dict[str, str]) -> dict[int, dict[str, list[int]]]:
    """{competência: {município de 7 dígitos: valores na ordem das métricas}} de um ano. Cada competência é um estoque à parte."""
    coleta, tabela = regras["coleta"], regras["tabelas"]["leitos"]
    origem, onde = coleta["leitos"], f"{ONDE}: leitos de {ano}"
    posicao = {c: i for i, c in enumerate(origem["colunas"])}
    metricas = {m: posicao[r["coluna"]] for m, r in tabela["metricas"].items() if m != UNIDADES}
    partes = [(m, r["parte_de"]) for m, r in tabela["metricas"].items() if r.get("parte_de")] + tabela["nao_passa_de"]
    somas = [(s["total"], posicao[s["total"]], [posicao[p] for p in s["parcelas"]]) for s in tabela["somas"]]
    numericas = sorted({*metricas.values(), *(i for _, total, parcelas in somas for i in (total, *parcelas))})
    comp, uf, codigo, tipo, cnes, motivo = (posicao[c] for c in ("COMP", "UF", "CO_IBGE", "CO_TIPO_UNIDADE", "CNES", "MOTIVO_DESABILITACAO"))
    meses, vistos, problemas = {}, set(), _Problemas()
    for numero, l in _linhas(zip_, origem, coleta, origem["membro"].format(ano=ano), onde):
        aqui = f"linha {numero}"
        if not re.fullmatch(rf"{ano}(0[1-9]|1[0-2])", l[comp]):
            problemas(f"competência que não é um mês de {ano}", f"{aqui}: {l[comp]!r}")
            continue
        if (municipio := de6.get(l[codigo])) is None:
            problemas("município que não está na DTB", f"{aqui}: {l[codigo]!r}")
            continue
        if municipios[municipio] != l[uf]:
            problemas("UF diferente da do código do município", f"{aqui}: {l[codigo]} e {l[uf]!r}")
        if not re.fullmatch(r"[0-9]{7}", l[cnes]):
            problemas("CNES fora de 7 dígitos", aqui)
        if (l[comp], l[cnes]) in vistos:
            problemas("unidade repetida na mesma competência", f"{aqui}, {l[comp]}")
        vistos.add((l[comp], l[cnes]))
        if l[tipo] not in tabela["tipos"]:
            problemas("tipo de unidade que a lista não cobre", f"{aqui}: {l[tipo]!r}")
        if l[motivo]:
            problemas("unidade desativada na lista", aqui)
        if ruins := [origem["colunas"][i] for i in numericas if not INTEIRO.fullmatch(l[i])]:
            problemas("valor que não é inteiro sem sinal", f"{aqui}: {', '.join(ruins)}")
            continue
        valores = {m: int(l[i]) for m, i in metricas.items()}
        if not valores["leitos_existentes"]:
            problemas("unidade sem nenhum leito, numa lista só das que têm", aqui)
        for parte, todo in partes:
            if valores[parte] > valores[todo]:
                problemas(f"{parte} maior que {todo}", f"{aqui}: {valores[parte]} e {valores[todo]}")
        for nome, total, parcelas in somas:
            if sum(int(l[i]) for i in parcelas) != int(l[total]):
                problemas(f"{nome} diferente da soma das partes", aqui)
        do_municipio = meses.setdefault(int(l[comp]), {}).setdefault(municipio, [0] * (len(metricas) + 1))
        for i, valor in enumerate((1, *valores.values())):
            do_municipio[i] += valor
    problemas.levantar(onde)
    return meses


def conferir_serie(meses: dict[int, dict[str, list[int]]], regras: dict, municipios: dict[str, str]) -> dict[int, str]:
    """{competência a publicar: por que ela}. Confere que não falta mês, que cada mês tem o país inteiro e que o total não salta."""
    estoque, tabela = regras["estoque"]["leitos"], regras["tabelas"]["leitos"]
    aberto, problemas = estoque["aberto"], _Problemas()
    escolhidas = {c: "dezembro do ano fechado" for c in estoque["fechados"].values()}
    for ano in [*estoque["fechados"], aberto["ano"]]:
        do_ano = sorted(c for c in meses if c // 100 == ano)
        if ano in estoque["fechados"]:
            if do_ano != [ano * 100 + m for m in range(1, 13)]:
                problemas("ano fechado sem os doze meses", f"{ano}: {do_ano}")
        elif do_ano != [ano * 100 + m for m in range(1, len(do_ano) + 1)]:
            problemas("falta um mês no meio do ano aberto", f"{ano}: {do_ano}")
        elif not do_ano or do_ano[-1] < aberto["minima"]:
            problemas(f"a última competência é anterior a {aberto['minima']}, que a origem já teve", f"{ano}: {do_ano[-1:]}")
        else:
            escolhidas[do_ano[-1]] = "última do ano aberto"
    onde, anterior = list(tabela["metricas"]).index("leitos_existentes"), None
    for competencia, do_mes in sorted(meses.items()):
        faltam = sorted({sigla for sigla, _ in dtb.UFS.values()} - {municipios[c] for c in do_mes})
        if faltam:
            problemas("UF sem nenhuma unidade", f"{competencia}: {faltam}")
        leitos = sum(v[onde] for v in do_mes.values())
        for nome, valor in (("leitos_existentes", leitos), ("municipios", len(do_mes))):
            minimo, maximo = tabela["faixas"][nome]
            if not minimo <= valor <= maximo:
                problemas(f"{nome} no país fora de {minimo} a {maximo}", f"{competencia}: {valor}")
        if anterior and abs(leitos / anterior - 1) * 100 > tabela["variacao_mensal_maxima_pct"]:
            problemas(f"total de leitos que muda mais de {tabela['variacao_mensal_maxima_pct']}% de um mês para o outro", f"{competencia}: {anterior} e {leitos}")
        anterior = leitos
    problemas.levantar(f"{ONDE}: a série de leitos")
    return dict(sorted(escolhidas.items()))


def ler_estabelecimentos(zip_: bytes, regras: dict, municipios: dict[str, str], de6: dict[str, str]) -> tuple[dict[str, list[int]], dict]:
    """({município de 7 dígitos: valores na ordem das métricas}, o que cnes.json diz do cadastro). Só conta os ativos."""
    coleta, tabela = regras["coleta"], regras["tabelas"]["estabelecimentos"]
    origem, onde = coleta["estabelecimentos"], f"{ONDE}: cadastro de estabelecimentos"
    posicao = {c: i for i, c in enumerate(origem["colunas"])}
    cnes, uf, codigo, tipo, natureza, motivo = (posicao[c] for c in ("CO_CNES", "CO_UF", "CO_IBGE", "TP_UNIDADE", "CO_NATUREZA_JUR", "CO_MOTIVO_DESAB"))
    grupo = {t: i for i, r in enumerate(tabela["metricas"].values()) for t in r.get("tipos", [])}
    valores = {c: [0] * len(tabela["metricas"]) for c in municipios}
    conta, vistos, problemas = collections.Counter(), set(), _Problemas()
    for numero, l in _linhas(zip_, origem, coleta, origem["membro"], onde):
        aqui = f"linha {numero}"
        # O cadastro tira os zeros da esquerda do CNES e do tipo; a lista de leitos, não.
        registro, unidade = (l[cnes].zfill(7) if l[cnes] else ""), (l[tipo].zfill(2) if l[tipo] else "")
        if not re.fullmatch(r"[0-9]{7}", registro):
            problemas("CNES que não é número de até 7 dígitos", aqui)
        if registro in vistos:
            problemas("estabelecimento repetido", aqui)
        vistos.add(registro)
        if not CODIGO_6.fullmatch(l[codigo]):
            problemas("código de município fora de 6 dígitos", f"{aqui}: {l[codigo]!r}")
            continue
        if l[uf] != l[codigo][:2]:
            problemas("UF diferente da do código do município", f"{aqui}: {l[codigo]} e {l[uf]!r}")
        if unidade and unidade not in regras["tipos"]:
            problemas("tipo de unidade que não está no catálogo", f"{aqui}: {l[tipo]!r}")
        municipio = de6.get(l[codigo])
        if l[motivo]:
            conta["desativados"] += 1
            conta["desativados_fora_da_dtb"] += municipio is None
            continue
        if municipio is None:
            problemas("estabelecimento ativo em município que não está na DTB", f"{aqui}: {l[codigo]!r}")
            continue
        conta["ativos"] += 1
        conta["ativos_sem_tipo"] += not unidade
        valores[municipio][0] += 1
        if unidade in grupo:
            valores[municipio][grupo[unidade]] += 1
            if l[natureza].startswith(PESSOA_FISICA):
                problemas("pessoa física num grupo que seria publicado", f"{aqui}: tipo {unidade}")
    minimo, maximo = tabela["faixas"][TOTAL]
    if not minimo <= conta["ativos"] <= maximo:
        problemas(f"estabelecimentos ativos no país fora de {minimo} a {maximo}", str(conta["ativos"]))
    if conta["ativos_sem_tipo"] > tabela["maximo_sem_tipo"]:
        problemas(f"mais de {tabela['maximo_sem_tipo']} ativos sem tipo de unidade", str(conta["ativos_sem_tipo"]))
    sem_ativo = sorted(c for c, v in valores.items() if not v[0])
    if len(sem_ativo) > tabela["maximo_municipios_sem_ativo"]:
        problemas(f"mais de {tabela['maximo_municipios_sem_ativo']} municípios sem nenhum estabelecimento ativo", f"{len(sem_ativo)}, como {sem_ativo[:3]}")
    problemas.levantar(onde)
    return valores, {"registros": len(vistos)} | {c: conta[c] for c in ("ativos", "ativos_sem_tipo", "desativados", "desativados_fora_da_dtb")} | {
        "municipios_sem_ativo": sem_ativo}


# ---------------------------------------------------------------------------------------------------------------
# Arquivos


def tabela_de_leitos(meses: dict[int, dict[str, list[int]]], competencias: list[int], regras: dict, municipios: dict[str, str]) -> pa.Table:
    """Uma linha por município e competência escolhida, por competência e código. Sem unidade na lista, zero."""
    metricas = list(regras["tabelas"]["leitos"]["metricas"])
    chaves = [(competencia, codigo) for competencia in sorted(competencias) for codigo in sorted(municipios)]
    linhas = [meses[competencia].get(codigo, [0] * len(metricas)) for competencia, codigo in chaves]
    return pa.table({"codigo": pa.array([c for _, c in chaves], pa.string()), "competencia": pa.array([c for c, _ in chaves], pa.int32())}
                    | {m: pa.array([l[i] for l in linhas], pa.int32()) for i, m in enumerate(metricas)})


def tabela_de_estabelecimentos(valores: dict[str, list[int]], regras: dict) -> pa.Table:
    codigos = sorted(valores)
    return pa.table({"codigo": pa.array(codigos, pa.string())}
                    | {m: pa.array([valores[c][i] for c in codigos], pa.int32()) for i, m in enumerate(regras["tabelas"]["estabelecimentos"]["metricas"])})


def _brasil(tabela: pa.Table, metricas) -> dict[str, int]:
    return {m: sum(tabela[m].to_pylist()) for m in metricas}


def gravar(tabelas: dict[str, pa.Table], resumo: dict, saida: Path, regras: dict) -> dict:
    """Os Parquets e, por último, cnes.json com o SHA-256 de cada um: sem ele, a pasta não vale. Devolve o resumo. A pasta só muda
    depois que todos os arquivos cabem no limite."""
    limite, brutos, arquivos = regras["superficie"]["maximo_bytes_por_arquivo"], {}, {}
    for nome, dados in tabelas.items():
        corpo = io.BytesIO()
        # Sem compressão, como os outros arquivos do site: o host comprime em gzip, e o leitor do navegador dispensa descompressor.
        pq.write_table(dados, corpo, compression="NONE")
        brutos[nome] = bruto = corpo.getvalue()
        if len(bruto) > limite:
            raise ErroDeContrato(f"{ONDE}: {nome} tem {len(bruto)} bytes, e o limite para o que o celular baixa inteiro é {limite}")
        arquivos[nome] = {"linhas": dados.num_rows, "bytes": len(bruto), "sha256": rede.sha256(bruto)}
    saida.mkdir(parents=True, exist_ok=True)
    (saida / RESUMO).unlink(missing_ok=True)
    for nome, bruto in brutos.items():
        (saida / nome).write_bytes(bruto)
    resumo = resumo | {"arquivos": arquivos}
    _gravar_json(saida / RESUMO, resumo)
    return resumo


def coletar(municipios: dict[str, str], saida: Path, cache: Path | None = None, regras: dict | None = None, pedir=rede.pedir,
            agora: datetime | None = None) -> dict:
    regras = regras or carregar_regras()
    coletado_em = (agora or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    de6, coleta, tabelas = correspondencia(municipios), regras["coleta"], regras["tabelas"]
    conferir_ano_novo(regras, pedir)
    fontes, meses = {}, {}
    estoque = regras["estoque"]["leitos"]
    for ano in [*estoque["fechados"], estoque["aberto"]["ano"]]:
        corpo, fontes[f"leitos_{ano}"] = obter(S3 + coleta["leitos"]["arquivo"].format(ano=ano), cache, pedir)
        meses |= ler_leitos(corpo, ano, regras, municipios, de6)
    escolhidas = conferir_serie(meses, regras, municipios)
    corpo, fontes[TOTAL] = obter(S3 + coleta["estabelecimentos"]["arquivo"], cache, pedir)
    ativos, cadastro = ler_estabelecimentos(corpo, regras, municipios, de6)
    leitos, estabelecimentos = tabela_de_leitos(meses, list(escolhidas), regras, municipios), tabela_de_estabelecimentos(ativos, regras)

    metricas = list(tabelas["leitos"]["metricas"])
    competencias = {}
    for competencia, porque in escolhidas.items():
        do_mes = meses[competencia]
        competencias[str(competencia)] = {"porque": porque, "municipios_com_leito": len(do_mes), "municipios_sem_leito": len(municipios) - len(do_mes),
                                          "brasil": {m: sum(v[i] for v in do_mes.values()) for i, m in enumerate(metricas)}}
    base, existentes = regras["base"], metricas.index("leitos_existentes")
    descrever = lambda t: {"chave": t["chave"], "metricas": {m: {c: r[c] for c in ("rotulo", "unidade", "tipos", "parte_de") if c in r} for m, r in t["metricas"].items()}}
    resumo = {
        "coletado_em": coletado_em, "catalogo": "catalogo/cnes.yaml", "publicacao": regras["publicacao"],
        "base": {c: base[c] for c in ("id", "nome", "orgao", "licenca")}, "supressao": base["supressao"], "estoque": regras["estoque"]["regra"],
        "ressalvas": regras["ressalvas"], "tipos": regras["tipos"], "tabelas": {nome: descrever(t) for nome, t in tabelas.items()}, "fontes": fontes,
        # Os meses que só serviram de conferência vêm com o total do país, um por um: não são uma série para somar.
        "leitos": {"tipos": tabelas["leitos"]["tipos"], "competencias": competencias,
                   "conferidas": {str(c): sum(v[existentes] for v in do_mes.values()) for c, do_mes in sorted(meses.items())}},
        "estabelecimentos": {"posicao_em": _instante(fontes[TOTAL]["last_modified"]).astimezone(BRASILIA).strftime("%Y-%m-%d")} | cadastro | {
            "brasil": _brasil(estabelecimentos, tabelas["estabelecimentos"]["metricas"])}}
    return gravar({tabelas["leitos"]["arquivo"]: leitos, tabelas["estabelecimentos"]["arquivo"]: estabelecimentos}, resumo, Path(saida), regras)


# ---------------------------------------------------------------------------------------------------------------
# Alcance


def _no_ftp() -> dict:
    """Se o FTP do DATASUS responde, com o tamanho de um arquivo, sem baixar nada."""
    inicio = time.monotonic()
    with ftplib.FTP(FTP, timeout=60) as f:
        f.login()
        f.voidcmd("TYPE I")
        return {"bytes": f.size(ARQUIVO_FTP), "segundos": round(time.monotonic() - inicio, 2)}


def alcance(rotas: dict = ROTAS, pedir=rede.pedir, ftp=_no_ftp) -> dict:
    saida = {}
    for nome, (url, cabecalhos) in rotas.items():
        try:
            r = pedir(url, tentativas=1, cabecalhos=cabecalhos, descomprimir=False)
            saida[nome] = {"url": url, "status": r.status, "segundos": round(r.segundos, 2), "servidor": r.cabecalho("Server")}
        except rede.ErroDeRede as erro:
            saida[nome] = {"url": url, "erro": str(erro)}
    endereco = f"ftp://{FTP}{ARQUIVO_FTP}"
    try:
        saida["ftp"] = {"url": endereco} | ftp()
    except (OSError, EOFError, ftplib.Error) as erro:
        saida["ftp"] = {"url": endereco, "erro": f"{type(erro).__name__}: {erro}"}
    return saida


# ---------------------------------------------------------------------------------------------------------------
# Linha de comando


def _situacao(rota: dict) -> str:
    if "erro" in rota:
        return rota["erro"]
    return (f"HTTP {rota['status']}" if "status" in rota else f"{rota['bytes']} bytes") + f" em {rota['segundos']} s"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.cnes")
    sub = parser.add_subparsers(dest="comando", required=True)
    p = sub.add_parser("coletar")
    p.add_argument("--municipios", type=Path, required=True, help="ibge.json de `python -m pipeline coletar`: a lista de municípios da DTB")
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--cache", type=Path, metavar="PASTA", help="guarda os arquivos da origem, com nomes e contatos: nunca no git")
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
            print(f"::error title=CNES, publicação::{erro}", file=sys.stderr)
            return 1
        return 0
    if args.comando == "alcance":
        rotas = alcance()
        args.saida.parent.mkdir(parents=True, exist_ok=True)
        _gravar_json(args.saida, rotas)
        for nome, rota in rotas.items():
            print(f"{nome}: {_situacao(rota)}")
        return 0
    try:
        # Fora do isolamento: as regras e a lista de municípios são do próprio build, e não da fonte do CNES.
        regras, municipios = carregar_regras(), ler_municipios(args.municipios)
        if args.isolar is None:
            resumo = coletar(municipios, args.saida, args.cache, regras)
        elif not isolada(regras):
            raise ErroDeRegras("--isolar só vale com publicacao: {site: true} em catalogo/cnes.yaml: sem isso o CNES não vai ao site, e não há o "
                               "que isolar")
        else:
            resumo, reprovacao = isoladas.tentar(lambda: coletar(municipios, args.saida, args.cache, regras))
            quando = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            isoladas.registrar(args.isolar, "coleta", {BASE: reprovacao}, quando, juntar=True)
            if reprovacao:
                print(f"::warning title=Base reprovada: {BASE}::{reprovacao['motivo']} O Publicar segue sem ela; o passo seguinte tenta "
                      "manter a versão que está no site, e a execução termina vermelha.")
                return 0
    except (ErroDeContrato, ErroDeRegras, rede.ErroDeRede) as erro:
        print(f"::error title=CNES, {type(erro).__name__}::{erro}")
        return 1
    for competencia, item in resumo["leitos"]["competencias"].items():
        b = item["brasil"]
        print(f"leitos em {competencia} ({item['porque']}): {b['leitos_existentes']}, {b['leitos_sus']} do SUS, em {b[UNIDADES]} unidades de {item['municipios_com_leito']} municípios")
    cadastro = resumo["estabelecimentos"]
    print(f"estabelecimentos em {cadastro['posicao_em']}: {cadastro['ativos']} ativos; {len(cadastro['municipios_sem_ativo'])} municípios sem nenhum")
    for nome, arquivo in resumo["arquivos"].items():
        print(f"{nome}: {arquivo['linhas']} linhas, {arquivo['bytes']} bytes, em {args.saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
