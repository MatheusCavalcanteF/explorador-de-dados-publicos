"""Meio ambiente (INPE): desmatamento anual por município e bioma (PRODES) e focos de queimada por município, ano e mês. Coleta, contrato e
os dois arquivos.

    python -m pipeline.inpe coletar --municipios build/coleta/ibge.json --saida build/inpe [--isolar PASTA]
        Baixa os arquivos de catalogo/inpe.yaml (cerca de 150 MB), confere tudo e grava prodes.parquet, focos_satelite_referencia.parquet,
        licenca.txt e inpe.json. Se algo não passa, nada é gravado. Os arquivos da origem ficam só na memória do comando. Com --isolar, a
        pasta da coleta do IBGE, falha da fonte não para o Publicar: o motivo vai para reprovadas.json, e o INPE segue como base isolada
        (isoladas.py). Erro que não é da fonte, como o de regra ou o da lista de municípios, continua parando.

    python -m pipeline.inpe alcance --saida build/medicao/alcance.json
        Um pedido pequeno a cada rota oficial, para saber quais respondem a esta máquina. Nunca termina com erro.

    python -m pipeline.inpe publicacao
        publicar=true ou publicar=false, por publicacao.site do catálogo. A saída vai para $GITHUB_OUTPUT, e por isso os erros saem em
        stderr.

As regras estão em catalogo/inpe.yaml e saíram da medição da fonte real (docs/medicoes/medir_inpe.py). Só usa o que está em
requirements.txt: o INPE já publica o PRODES somado por município, e nada aqui cruza mapas.

**PRODES.** Uma linha por município, recorte e período. O recorte é o bioma; na Amazônia são dois, floresta e vegetação não florestal. O ano é o
final do período, de agosto a julho, e `anos_no_periodo` diz quantos anos o número cobre: até 2018, vários períodos têm dois ou mais. Todo
município da lista do recorte tem linha: sem área na origem, é zero, como no painel do INPE. Município fora do recorte não tem linha.

**Focos.** Uma linha por município e ano, com o total e os doze meses, só do satélite de referência. Sem foco é zero. Município que a malha do
INPE não tem fica nulo.

**DETER não entra.** É alerta, não medida anual, e aponta desmatamento que o PRODES mede depois. O motivo está em `fora`, no catálogo.

**Licença.** Os dois programas declaram CC BY-SA 4.0. Cada Parquet leva a licença e a atribuição do seu, e a pasta leva licenca.txt.

**Contrato.** A coleta reprova quando:
- uma das duas páginas deixa de declarar a licença;
- a data de atualização do PRODES não é a do catálogo, ou mudou um período, a lista de municípios ou o total de um recorte;
- a soma dos municípios não é a da UF, ou há área em UF sem município no recorte;
- há arquivo anual de focos que o catálogo não conhece, ou falta um dele;
- o satélite de referência mudou, ou as colunas do arquivo de focos mudaram;
- os focos de alguma UF e mês não são os da página de estatísticas do INPE, ou o total do ano não é o do catálogo;
- um município está fora da DTB, em outra UF ou repetido, ou um nome não é reconhecido.
"""
from __future__ import annotations

import argparse
import collections
import io
import json
import math
import re
import sys
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pcsv
import pyarrow.parquet as pq
import yaml

from . import dtb, ibge_ftp, isoladas, rede
from .contrato import ErroDeContrato
from .inep import ILEGIVEL, _Problemas
from .pib import PASTA_NO_SITE, _gravar_json, _positivo
from .tse import ler_municipios, normalizar

CATALOGO = Path(__file__).resolve().parent.parent / "catalogo" / "inpe.yaml"
BASE, ONDE = "inpe_meio_ambiente", "INPE"
RESUMO, LICENCA = "inpe.json", "licenca.txt"
CC_BY_SA = "creativecommons.org/licenses/by-sa/4.0"
CONJUNTOS, FORA = ("prodes", "focos"), ("deter", "prodes_amazonia_legal", "focos_de_todos_os_satelites", "focos_do_ano_em_curso")
MESES = tuple(f"focos_{m:02d}" for m in range(1, 13))
UF, MUNICIPIO = 1, 2                                        # `gid` de cada lista de lugares nos arquivos do PRODES
CORTE_RASO = 1                                              # o único `type` de área que existe neles
CASAS = 6                                                   # km² com 6 casas: 1 m²
ARREDONDAMENTO, DIFERENCA_DA_NOTA = 0.006, 0.02             # km²: o total do catálogo tem 2 casas, e as notas arredondam ou cortam
MAX_CSV = 200_000_000                                       # medido: 53 MB o maior arquivo anual aberto
CODIGO, DATA = re.compile(r"[0-9]{7}"), re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
PASTA = re.compile(r"[a-z0-9_-]+")
UM_KB = {"Range": "bytes=0-1023"}
UFS = {normalizar(nome): sigla for sigla, nome in dtb.UFS.values()}
_PRODES = "https://terrabrasilis.dpi.inpe.br/app/prodes/dashboard/deforestation/files/"
_FOCOS = "https://dataserver-coids.inpe.br/queimadas/queimadas/focos/csv/anual/Brasil_sat_ref/"
_ESTATISTICAS = "https://data.inpe.br/queimadas/estatisticas/"
ROTAS = {
    "prodes_data": (_PRODES + "last_update_date.json", None),
    "prodes_pantanal": (_PRODES + "data/prodes_pantanal.json", None),
    "prodes_licenca": ("https://terrabrasilis.dpi.inpe.br/citacoes-e-licenca-de-uso/", None),
    "focos_listagem": (_FOCOS, None),
    "focos_arquivo": (_FOCOS + "focos_br_ref_2025.zip", UM_KB),
    "focos_satelite": (_ESTATISTICAS + "config-sa/satelite.yaml", None),
    "focos_estatisticas": (_ESTATISTICAS + "media/estatistica/aqua_m-t/paises/brasil.json", UM_KB),
    "focos_licenca": ("https://terrabrasilis.dpi.inpe.br/queimadas/portal/pages/secao_informacoes/faq/index.html", None),
}


class ErroDeRegras(ValueError):
    """catalogo/inpe.yaml contradiz as próprias regras."""


# ---------------------------------------------------------------------------------------------------------------
# Regras


def publicar_no_site(regras: dict) -> bool:
    return regras["publicacao"]["site"]


def pasta_no_site(regras: dict) -> str:
    return regras["superficie"]["pasta"]


def nomes_dos_arquivos(regras: dict) -> list[str]:
    """inpe.json, o aviso da licença e os dois Parquets: tudo o que a coleta grava, e só isso vai para o site."""
    return [RESUMO, LICENCA, *(c["arquivo"] for c in regras["conjuntos"].values())]


def isolada(regras: dict) -> dict[str, dict]:
    """O INPE como base isolada (isoladas.bases), ou nada, enquanto o catálogo não mandar publicar."""
    if not publicar_no_site(regras):
        return {}
    pasta = pasta_no_site(regras)
    arquivos = [f"{pasta}/{nome}" for nome in nomes_dos_arquivos(regras)]

    def conferir(copia: Path) -> str | None:
        """O que impede a página de ser desenhada com a versão que está no site: em geral, o catálogo que mudou desde ela."""
        from . import site_inpe
        try:
            site_inpe.carregar(copia / pasta)
        except site_inpe.ErroInpe as erro:
            return str(erro)
        return None

    def coletado_em(saida: Path) -> str:
        """A data que a página mostra, do resumo já conferido: a coleta do INPE é outro passo, depois da do IBGE."""
        return json.loads((saida / pasta / RESUMO).read_text(encoding="utf-8"))["coletado_em"]

    # Só os nomes da lista viram caminho no disco: o que o manifesto trouxer além deles não é pedido nem gravado.
    return {BASE: {"rotulo": "Desmatamento e focos de queimada", "arquivos": arquivos, "reconhecer": arquivos.__contains__, "conferir": conferir, "coletado_em": coletado_em}}


def _texto(valor) -> bool:
    return isinstance(valor, str) and bool(valor.strip())


def _do_inpe(valor) -> bool:
    return bool(re.match(r"https://([a-z0-9-]+\.)*inpe\.br/", str(valor)))


def _por_ano(valor) -> bool:
    return isinstance(valor, dict) and bool(valor) and all(type(a) is int for a in valor) and list(valor) == sorted(valor)


def periodos(recorte: dict) -> dict[int, int]:
    """{ano final: ano inicial} de cada período: um começa onde o anterior acaba."""
    anos = [recorte["base_ate"], *recorte["totais_km2"]]
    return dict(zip(anos[1:], anos))


def _validar_prodes(prodes: dict, exigir) -> None:
    exigir(_do_inpe(prodes.get("raiz")) and DATA.fullmatch(str(prodes.get("atualizado_em"))), "prodes: raiz no INPE e atualizado_em, entre aspas")
    recortes = prodes.get("recortes")
    exigir(isinstance(recortes, dict) and recortes, "prodes.recortes")
    for nome, r in recortes.items():
        exigir(re.fullmatch("[a-z_]+", nome) and _texto(r.get("rotulo")) and _texto(r.get("nome_na_origem")) and re.fullmatch("prodes_[a-z_]+", str(r.get("arquivo"))),
               f"prodes.{nome}: rotulo, nome_na_origem e arquivo, como prodes_cerrado")
        exigir("legal_amazon" not in r["arquivo"], f"prodes.{nome}: a Amazônia Legal se sobrepõe aos biomas, e somar os dois contaria a mesma área duas vezes")
        totais, preliminares = r.get("totais_km2"), r.get("preliminares", {})
        exigir(_por_ano(totais) and all(_positivo(v) for v in totais.values()) and type(r.get("base_ate")) is int and r["base_ate"] < min(totais),
               f"prodes.{nome}: totais_km2 por ano, em ordem, depois de base_ate")
        exigir(type(r.get("municipios")) is int and r["municipios"] > 0 and _positivo(r.get("tolerancia_km2")) and r["tolerancia_km2"] < 1,
               f"prodes.{nome}: municipios e tolerancia_km2, menor que 1")
        exigir(isinstance(preliminares, dict) and set(preliminares) <= {max(totais)} and all(_texto(m) for m in preliminares.values()),
               f"prodes.{nome}: preliminares, só o último ano, com o motivo")
        notas, diferencas = r.get("notas_tecnicas_km2", {}), r.get("diferencas", {})
        exigir(set(notas) <= set(totais) and set(diferencas) <= set(notas) and all(_texto(m) for m in diferencas.values()), f"prodes.{nome}: notas_tecnicas_km2 e diferencas, de anos de totais_km2")
        for ano, nota in notas.items():
            exigir((abs(totais[ano] - nota) > DIFERENCA_DA_NOTA) == (ano in diferencas),
                   f"prodes.{nome}: em {ano}, a nota técnica traz {nota} km² e o total é {totais[ano]}: diferença de mais de {DIFERENCA_DA_NOTA} pede o motivo em diferencas, e só ela")
    arquivos = [r["arquivo"] for r in recortes.values()]
    exigir(len(set(arquivos)) == len(arquivos), "prodes.recortes: arquivo repetido")


def _validar_focos(focos: dict, exigir) -> None:
    satelite, totais, nomes = focos.get("satelite") or {}, focos.get("totais"), focos.get("nomes_diferentes")
    exigir(_do_inpe(focos.get("listagem")) and str(focos["listagem"]).endswith("/Brasil_sat_ref/") and "{ano}" in str(focos.get("nome_do_arquivo")),
           "focos: listagem é a pasta Brasil_sat_ref, a do satélite de referência, e nome_do_arquivo tem {ano}")
    exigir(set(satelite) == {"id", "desde", "pasta", "configuracao", "estatisticas"} and _texto(satelite["id"]) and DATA.fullmatch(str(satelite["desde"]))
           and PASTA.fullmatch(str(satelite["pasta"])) and _do_inpe(satelite["configuracao"]) and _do_inpe(satelite["estatisticas"])
           and f"/{satelite['pasta']}/" in satelite["estatisticas"], "focos.satelite: id, desde, pasta, configuracao e estatisticas, que é da mesma pasta")
    exigir(isinstance(focos.get("cabecalho"), list) and {"foco_id", "data_pas", "pais", "estado", "municipio"} <= set(focos["cabecalho"]), "focos.cabecalho")
    exigir(_por_ano(totais) and list(totais) == list(range(min(totais), max(totais) + 1)) and all(type(n) is int and n > 0 for n in totais.values()),
           "focos.totais: anos seguidos, com o total do país")
    exigir(f"{min(totais)}-01-01" >= satelite["desde"], "focos.totais: o primeiro ano precisa ser inteiro do satélite de referência")
    exigir(isinstance(nomes, dict) and all(isinstance(c, str) and CODIGO.fullmatch(c) and c[:2] in dtb.UFS and _texto(n.get("inpe")) and _texto(n.get("ibge"))
                                           and normalizar(n["inpe"]) != normalizar(n["ibge"]) for c, n in nomes.items()),
           "focos.nomes_diferentes: código de 7 dígitos entre aspas, com os nomes inpe e ibge, que precisam diferir")
    exigir(len({(c[:2], normalizar(n["inpe"])) for c, n in nomes.items()}) == len(nomes), "focos.nomes_diferentes: o mesmo nome em dois municípios da UF")


def validar(regras: dict) -> None:
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroDeRegras(f"catalogo/inpe.yaml: {mensagem}")

    exigir(isinstance(regras, dict) and regras.get("versao") == 1, "versão 1")
    publicacao, superficie = regras.get("publicacao"), regras.get("superficie")
    exigir(isinstance(publicacao, dict) and set(publicacao) == {"site"} and type(publicacao["site"]) is bool, "publicacao só aceita site, como true ou false")
    exigir(isinstance(superficie, dict) and set(superficie) == {"pasta", "maximo_bytes_por_arquivo"} and PASTA_NO_SITE.fullmatch(str(superficie["pasta"]))
           and type(superficie["maximo_bytes_por_arquivo"]) is int, "superficie só aceita pasta, como dados/inpe, e maximo_bytes_por_arquivo")
    base = regras.get("base") or {}
    licenca, supressao = base.get("licenca") or {}, base.get("supressao") or {}
    exigir(base.get("id") == BASE and base.get("nome") and base.get("orgao"), f"base precisa de nome, orgao e do id {BASE}")
    exigir(licenca.get("id") == "CC-BY-SA-4.0" and licenca.get("compartilha_igual") is True, "base.licenca é a CC-BY-SA-4.0, com compartilha_igual: true")
    exigir(_texto(licenca.get("nome")) and CC_BY_SA in str(licenca.get("url")) and _texto(licenca.get("alteracoes")), "base.licenca precisa de nome, url e alteracoes, que a licença pede")
    exigir(supressao.get("aplica") is False and _texto(supressao.get("motivo")), "base.supressao: aplica: false, com o motivo")
    malha = regras.get("fora_da_malha")
    exigir(isinstance(malha, dict) and all(isinstance(c, str) and CODIGO.fullmatch(c) and _texto(m.get("nome")) and _texto(m.get("motivo")) for c, m in malha.items()),
           "fora_da_malha: código de 7 dígitos entre aspas, nome e motivo")

    conjuntos = regras.get("conjuntos")
    exigir(isinstance(conjuntos, dict) and tuple(conjuntos) == CONJUNTOS, f"conjuntos: {' e '.join(CONJUNTOS)}, e mais nenhum")
    for nome, c in conjuntos.items():
        exigir(_texto(c.get("nome")) and re.fullmatch(r"[a-z_]+\.parquet", str(c.get("arquivo"))), f"{nome}: nome e arquivo, um .parquet")
        exigir("Instituto Nacional de Pesquisas Espaciais" in str(c.get("atribuicao")) and _do_inpe(c.get("declarada_em")), f"{nome}: atribuicao ao INPE e declarada_em, a página que declara a licença")
    exigir(len({c["arquivo"] for c in conjuntos.values()}) == len(conjuntos), "conjuntos: um arquivo para cada um, porque km² e focos não se misturam")
    _validar_prodes(conjuntos["prodes"], exigir)
    _validar_focos(conjuntos["focos"], exigir)
    fora = regras.get("fora")
    exigir(isinstance(fora, dict) and tuple(fora) == FORA and all(_texto(m) for m in fora.values()), f"fora: o motivo de {', '.join(FORA)}")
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
# Origem


def _baixar(url: str, pedir) -> tuple[bytes, dict]:
    resposta = ibge_ftp.baixar(url, pedir, ONDE)
    return resposta.corpo, {"url": url, "bytes": len(resposta.corpo), "sha256": rede.sha256(resposta.corpo), "last_modified": resposta.cabecalho("Last-Modified")}


def _json(corpo: bytes, onde: str) -> dict:
    try:
        valor = json.loads(corpo)
    except ValueError:
        raise ErroDeContrato(f"{onde}: a origem não mandou um JSON") from None
    if not isinstance(valor, dict):
        raise ErroDeContrato(f"{onde}: o JSON da origem mudou de forma")
    return valor


def conferir_licenca(pagina: bytes, conjunto: dict) -> None:
    if CC_BY_SA not in pagina.decode("utf-8", "replace"):
        raise ErroDeContrato(f"{ONDE}: {conjunto['declarada_em']} não aponta mais para a CC BY-SA 4.0. A licença pode ter mudado: confira antes de usar os dados e revise catalogo/inpe.yaml")


# ---------------------------------------------------------------------------------------------------------------
# PRODES


def conferir_atualizacao(corpo: bytes, prodes: dict) -> None:
    data = _json(corpo, f"{ONDE}, PRODES").get("last_date")
    if data != prodes["atualizado_em"]:
        raise ErroDeContrato(f"{ONDE}, PRODES: atualizado em {data}, e o catálogo é de {prodes['atualizado_em']}. A origem revê também os anos antigos: meça de novo com "
                             "docs/medicoes/medir_inpe.py e revise catalogo/inpe.yaml (períodos, totais, preliminares e notas técnicas)")


def _ler_lugares(corpo: bytes, recorte: dict, onde: str, municipios: dict[str, tuple[str, str]], fora_da_malha: dict) -> tuple[dict[int, str], dict[int, str]]:
    """({identificador da UF: sigla}, {identificador do município: código do IBGE})."""
    problemas, ufs, codigos = _Problemas(), {}, {}
    try:
        listas = {lista["gid"]: lista["loinames"] for lista in _json(corpo, onde)["lois"]}
        for lugar in listas[UF]:
            ufs[lugar["gid"]] = UFS.get(normalizar(lugar["loiname"]))
            if ufs[lugar["gid"]] is None:
                problemas("UF desconhecida", lugar["loiname"])
        vistos = set()
        for lugar in listas[MUNICIPIO]:
            codigo, uf = str(lugar["codibge"]), UFS.get(normalizar(lugar["loiname"].rpartition("_")[2]))
            if codigo not in municipios:
                problemas("município fora da DTB", codigo)
            elif codigo in fora_da_malha:
                problemas("município que o catálogo diz estar fora da malha do INPE", codigo)
            elif uf != municipios[codigo][0]:
                problemas("UF diferente da DTB", codigo)
            if codigo in vistos or lugar["gid"] in codigos:
                problemas("município repetido", codigo)
            vistos.add(codigo)
            codigos[lugar["gid"]] = codigo
    except (KeyError, TypeError, AttributeError) as erro:
        raise ErroDeContrato(f"{onde}: a lista de lugares mudou de forma ({type(erro).__name__})") from None
    problemas.levantar(onde)
    if len(codigos) != recorte["municipios"]:
        raise ErroDeContrato(f"{onde}: {len(codigos)} municípios na lista, e o catálogo espera {recorte['municipios']}")
    return ufs, codigos


def ler_prodes(dados: bytes, lugares: bytes, nome: str, prodes: dict, municipios: dict[str, tuple[str, str]], fora_da_malha: dict) -> dict:
    """{linhas: {(código, ano): km²}, anos: {ano: totais}}, depois do contrato. Preliminar é conferido, e não vira linha."""
    recorte, onde = prodes["recortes"][nome], f"{ONDE}, PRODES, {nome}"
    ufs, codigos = _ler_lugares(lugares, recorte, onde, municipios, fora_da_malha)
    corpo, problemas, com_municipio = _json(dados, onde), _Problemas(), {municipios[c][0] for c in codigos.values()}
    if (corpo.get("name"), corpo.get("clazz")) != (recorte["nome_na_origem"], "deforestation"):
        raise ErroDeContrato(f"{onde}: o arquivo diz ser {corpo.get('name')!r}, {corpo.get('clazz')!r}")
    lidos = {}
    try:
        for periodo in corpo["periods"]:
            inicio, fim = periodo["startDate"], periodo["endDate"]
            if (inicio["month"], fim["month"], fim["day"]) != (8, 7, 31) or fim["year"] in lidos:
                raise ErroDeContrato(f"{onde}: período que não vai de agosto a julho, ou repetido, com fim em {fim['year']}")
            areas = lidos[fim["year"]] = {"desde": inicio["year"], UF: {}, MUNICIPIO: {}}
            for lugar in periodo["features"]:
                if lugar["loi"] not in (UF, MUNICIPIO):         # unidade de conservação e terra indígena
                    continue
                (area,) = lugar["areas"]
                valor, chave = area["area"], (ufs if lugar["loi"] == UF else codigos).get(lugar["loiname"])
                if chave is None:
                    problemas("área de lugar que não está na lista", lugar["loiname"])
                elif lugar["loi"] == UF and chave not in com_municipio:
                    problemas("UF sem município no recorte", f"{chave} em {fim['year']}")
                elif chave in areas[lugar["loi"]]:
                    problemas("lugar repetido no período", f"{chave} em {fim['year']}")
                elif area["type"] != CORTE_RASO or type(valor) not in (int, float) or not math.isfinite(valor) or valor < 0:
                    problemas("área que não é número positivo, ou de outro tipo", f"{chave} em {fim['year']}")
                else:
                    areas[lugar["loi"]][chave] = valor
    except ErroDeContrato:
        raise
    except (KeyError, TypeError, ValueError, AttributeError) as erro:
        raise ErroDeContrato(f"{onde}: o arquivo de áreas mudou de forma ({type(erro).__name__})") from None
    problemas.levantar(onde)

    esperados = periodos(recorte)
    achados = {ano: p["desde"] for ano, p in lidos.items() if ano > recorte["base_ate"]}
    if achados != esperados or recorte["base_ate"] not in lidos:
        diferentes = sorted(a for a in set(achados) | set(esperados) if achados.get(a) != esperados.get(a))
        raise ErroDeContrato(f"{onde}: os períodos mudaram: {diferentes or 'falta o mapa inicial'}. Meça de novo e revise catalogo/inpe.yaml")
    linhas, anos = {}, {}
    for ano, desde in esperados.items():
        por_uf = collections.defaultdict(float)
        for codigo, valor in lidos[ano][MUNICIPIO].items():
            por_uf[municipios[codigo][0]] += valor
        for uf in sorted(set(por_uf) | set(lidos[ano][UF])):
            if abs(por_uf[uf] - lidos[ano][UF].get(uf, 0)) > recorte["tolerancia_km2"]:
                problemas("soma dos municípios diferente da UF", f"{uf} em {ano}: {por_uf[uf]:.3f} e {lidos[ano][UF].get(uf, 0):.3f} km²")
        total = math.fsum(lidos[ano][UF].values())
        if abs(total - recorte["totais_km2"][ano]) > ARREDONDAMENTO:
            problemas("total diferente do catálogo", f"{ano}: {total:.2f} e {recorte['totais_km2'][ano]:.2f} km²")
        anos[ano] = {"anos_no_periodo": ano - desde, "total_km2": round(total, 2), "municipios_com_area": len(lidos[ano][MUNICIPIO]),
                     "ufs_km2": {uf: round(v, 2) for uf, v in sorted(lidos[ano][UF].items())}}
        if ano in recorte.get("preliminares", {}):
            anos[ano]["preliminar"] = recorte["preliminares"][ano]
            continue
        for codigo in codigos.values():
            linhas[codigo, ano] = round(lidos[ano][MUNICIPIO].get(codigo, 0.0), CASAS)
    problemas.levantar(onde)
    return {"linhas": linhas, "anos": anos}


def tabela_prodes(lidos: dict[str, dict], prodes: dict) -> pa.Table:
    chaves = sorted((codigo, recorte, ano) for recorte, lido in lidos.items() for codigo, ano in lido["linhas"])
    return pa.table({
        "codigo": pa.array([c for c, _, _ in chaves], pa.string()), "recorte": pa.array([r for _, r, _ in chaves], pa.string()),
        "ano": pa.array([a for _, _, a in chaves], pa.int16()),
        "anos_no_periodo": pa.array([lidos[r]["anos"][a]["anos_no_periodo"] for _, r, a in chaves], pa.int8()),
        "incremento_km2": pa.array([lidos[r]["linhas"][c, a] for c, r, a in chaves], pa.float64())})


def coletar_prodes(regras: dict, municipios: dict[str, tuple[str, str]], pedir) -> tuple[pa.Table, dict]:
    prodes, lidos, recortes = regras["conjuntos"]["prodes"], {}, {}
    conferir_licenca(_baixar(prodes["declarada_em"], pedir)[0], prodes)
    conferir_atualizacao(_baixar(prodes["raiz"] + "/last_update_date.json", pedir)[0], prodes)
    for nome, recorte in prodes["recortes"].items():
        lugares, fonte_dos_lugares = _baixar(f"{prodes['raiz']}/config/loinames/{recorte['arquivo']}.json", pedir)
        dados, fonte = _baixar(f"{prodes['raiz']}/data/{recorte['arquivo']}.json", pedir)
        lidos[nome] = ler_prodes(dados, lugares, nome, prodes, municipios, regras["fora_da_malha"])
        recortes[nome] = {"rotulo": recorte["rotulo"], "municipios": recorte["municipios"], "fontes": {"areas": fonte, "lugares": fonte_dos_lugares},
                          "notas_tecnicas_km2": {str(a): v for a, v in recorte.get("notas_tecnicas_km2", {}).items()},
                          "diferencas": {str(a): v for a, v in recorte.get("diferencas", {}).items()}, "anos": {str(a): v for a, v in lidos[nome]["anos"].items()}}
    # A origem pode trocar um arquivo no meio da coleta.
    conferir_atualizacao(_baixar(prodes["raiz"] + "/last_update_date.json", pedir)[0], prodes)
    return tabela_prodes(lidos, prodes), {"unidade": "km²", "atualizado_em": prodes["atualizado_em"], "recortes": recortes}


# ---------------------------------------------------------------------------------------------------------------
# Focos


def conferir_listagem(pagina: bytes, focos: dict) -> None:
    antes, depois = map(re.escape, focos["nome_do_arquivo"].split("{ano}"))
    achados = {int(a) for a in re.findall(rf'href="{antes}([0-9]{{4}}){depois}\.zip"', pagina.decode("utf-8", "replace"))}
    if novos := sorted(achados - set(focos["totais"])):
        raise ErroDeContrato(f"{ONDE}, focos: há arquivo anual que o catálogo não conhece: {novos}. Meça de novo com docs/medicoes/medir_inpe.py e revise catalogo/inpe.yaml")
    if faltam := sorted(set(focos["totais"]) - achados):
        raise ErroDeContrato(f"{ONDE}, focos: {focos['listagem']} não tem mais os anos {faltam}")


def conferir_satelite(configuracao: bytes, estatisticas: dict, focos: dict) -> None:
    """O satélite de referência é o do catálogo, do primeiro ao último dia dos anos coletados."""
    esperado, aviso = focos["satelite"], "Séries de satélites diferentes não se comparam: confira como o INPE trata a troca e revise catalogo/inpe.yaml"
    try:
        lido = yaml.safe_load(configuracao.decode("utf-8"))
        pasta = lido["pasta_do_satelite"]
        faixas = [(f["satelite"], f["inicio"], f["fim"]) for f in estatisticas["meta"]["faixas_de_satelite"]]
        dias = [(date.fromisoformat(i), date.fromisoformat(f)) for _, i, f in faixas]
    except (UnicodeDecodeError, yaml.YAMLError, KeyError, TypeError, ValueError) as erro:
        raise ErroDeContrato(f"{ONDE}, focos: não foi possível ler qual é o satélite de referência ({type(erro).__name__})") from None
    if pasta != esperado["pasta"]:
        raise ErroDeContrato(f"{ONDE}, focos: o satélite de referência passou de {esperado['pasta']!r} para {pasta!r}. {aviso}")
    primeiro, ultimo = date(min(focos["totais"]), 1, 1), date(max(focos["totais"]), 12, 31)
    no_periodo = [faixa for faixa, (inicio, fim) in zip(faixas, dias) if inicio <= ultimo and fim >= primeiro]
    if [(s, i) for s, i, _ in no_periodo] != [(esperado["id"], esperado["desde"])] or no_periodo[0][2] < ultimo.isoformat():
        raise ErroDeContrato(f"{ONDE}, focos: de {primeiro} a {ultimo}, esperava só o {esperado['id']}, desde {esperado['desde']}, e a origem diz {no_periodo}. {aviso}")


def ler_estatisticas(estatisticas: dict, focos: dict) -> dict[int, collections.Counter]:
    """{ano: {(UF, mês): focos}} da página de estatísticas do INPE."""
    saida, onde = {ano: collections.Counter() for ano in focos["totais"]}, f"{ONDE}, focos, estatísticas oficiais"
    try:
        for linha in estatisticas["historico_mensal"]:
            if linha["ano"] in saida:
                uf = UFS[normalizar(linha["estado"]["nome_estado"])]
                for mes, quantos in linha["meses"].items():
                    saida[linha["ano"]][uf, int(mes)] += quantos or 0
    except (KeyError, TypeError, ValueError, AttributeError) as erro:
        raise ErroDeContrato(f"{onde}: o arquivo mudou de forma ({type(erro).__name__})") from None
    return saida


class Correspondencia:
    """(UF, nome do INPE) -> código do IBGE. O nome precisa ser o da DTB na mesma UF, ou uma das exceções do catálogo."""

    def __init__(self, municipios: dict[str, tuple[str, str]], nomes: dict, fora_da_malha: dict):
        problemas, self.codigos, self.fora, self.usadas = _Problemas(), {}, set(fora_da_malha), set()
        self.excecoes = {(municipios[c][0], normalizar(n["inpe"])): c for c, n in nomes.items() if c in municipios}
        for codigo, (uf, nome) in municipios.items():
            if (uf, normalizar(nome)) in self.codigos:
                problemas("nome que se repete na mesma UF da DTB", f"{nome}, {uf}")
            self.codigos[uf, normalizar(nome)] = codigo
        for codigo, n in nomes.items():
            if codigo not in municipios or normalizar(municipios[codigo][1]) != normalizar(n["ibge"]):
                problemas("nomes_diferentes com nome que não é o da DTB", codigo)
        for (uf, nome), codigo in self.excecoes.items():
            if (uf, nome) in self.codigos:
                problemas("nomes_diferentes com nome que a DTB já tem na UF", codigo)
        problemas.levantar(f"{ONDE}, focos, nomes de município")
        self.codigos |= self.excecoes

    def achar(self, uf: str | None, nome: str) -> str | None:
        chave = (uf, normalizar(nome))
        if chave in self.excecoes:
            self.usadas.add(chave)
        return self.codigos.get(chave)


def abrir_focos(corpo: bytes, ano: int, focos: dict) -> pa.Table:
    """As colunas usadas do CSV anual. Coordenada não é lida."""
    onde, nome = f"{ONDE}, focos em {ano}", focos["nome_do_arquivo"].format(ano=ano) + ".csv"
    colunas = ["foco_id", "data_pas", "pais", "estado", "municipio"]
    try:
        with zipfile.ZipFile(io.BytesIO(corpo)) as z:
            membros = [m for m in z.infolist() if not m.is_dir()]
            if len(membros) != 1 or membros[0].filename.rsplit("/", 1)[-1] != nome:
                raise ErroDeContrato(f"{onde}: esperava só {nome} no .zip, achei {len(membros)} arquivos")
            if membros[0].file_size > MAX_CSV:
                raise ErroDeContrato(f"{onde}: {nome} com {membros[0].file_size} bytes, acima do limite")
            bruto = z.read(membros[0])
        cabecalho = bruto.split(b"\n", 1)[0].decode("utf-8").strip().split(",")
        if cabecalho != focos["cabecalho"]:
            raise ErroDeContrato(f"{onde}: as colunas mudaram: {cabecalho}")
        return pcsv.read_csv(io.BytesIO(bruto), convert_options=pcsv.ConvertOptions(include_columns=colunas, column_types=dict.fromkeys(colunas, pa.string()), strings_can_be_null=False))
    except ErroDeContrato:
        raise
    except (*ILEGIVEL, ValueError, pa.ArrowException) as erro:
        raise ErroDeContrato(f"{onde}: o arquivo da origem não abre ({type(erro).__name__})") from None


def ler_focos(corpo: bytes, ano: int, focos: dict, correspondencia: Correspondencia, oficial: collections.Counter) -> dict[str, list[int]]:
    """{código: focos em cada um dos 12 meses}, depois do contrato. Só tem quem teve algum foco."""
    onde, tabela, problemas = f"{ONDE}, focos em {ano}", abrir_focos(corpo, ano, focos), _Problemas()
    if pc.count_distinct(tabela["foco_id"]).as_py() != tabela.num_rows:
        problemas("foco_id repetido", ano)
    if fora := set(pc.unique(tabela["pais"]).to_pylist()) - {"Brasil"}:
        problemas("foco de outro país", sorted(fora)[0])
    if not pc.all(pc.match_substring_regex(tabela["data_pas"], f"^{ano}-(0[1-9]|1[0-2])-[0-3][0-9] ")).as_py():
        problemas("data de outro ano ou ilegível", ano)
    problemas.levantar(onde)
    grupos = pa.table({"estado": tabela["estado"], "municipio": tabela["municipio"], "mes": pc.utf8_slice_codeunits(tabela["data_pas"], 5, 7)}).group_by(["estado", "municipio", "mes"])
    saida, por_uf = {}, collections.Counter()
    for g in grupos.aggregate([([], "count_all")]).to_pylist():
        uf, mes, quantos = UFS.get(normalizar(g["estado"])), int(g["mes"]), g["count_all"]
        codigo = correspondencia.achar(uf, g["municipio"])
        if codigo is None:
            problemas("município que a DTB e nomes_diferentes não têm", f"{g['municipio']}, {g['estado']}")
        elif codigo in correspondencia.fora:
            problemas("município que o catálogo diz estar fora da malha do INPE", codigo)
        else:
            saida.setdefault(codigo, [0] * 12)[mes - 1] += quantos
        por_uf[uf, mes] += quantos
    problemas.levantar(onde)
    for uf, mes in sorted(set(por_uf) | set(oficial)):
        if por_uf[uf, mes] != oficial[uf, mes]:
            problemas("UF e mês diferentes das estatísticas oficiais", f"{uf} em {mes:02d}/{ano}: {por_uf[uf, mes]} e {oficial[uf, mes]}")
    if tabela.num_rows != focos["totais"][ano]:
        problemas("total diferente do catálogo", f"{tabela.num_rows} e {focos['totais'][ano]}")
    problemas.levantar(onde)
    return saida


def tabela_focos(lidos: dict[int, dict[str, list[int]]], municipios: dict, fora_da_malha: dict) -> pa.Table:
    """Uma linha por município da DTB e ano. Sem foco é zero; fora da malha do INPE, nulo."""
    chaves = [(codigo, ano) for codigo in sorted(municipios) for ano in sorted(lidos)]
    linhas = [None if c in fora_da_malha else lidos[a].get(c, [0] * 12) for c, a in chaves]
    colunas = {"codigo": pa.array([c for c, _ in chaves], pa.string()), "ano": pa.array([a for _, a in chaves], pa.int16()),
               "focos_ano": pa.array([None if l is None else sum(l) for l in linhas], pa.int32())}
    return pa.table(colunas | {nome: pa.array([None if l is None else l[i] for l in linhas], pa.int32()) for i, nome in enumerate(MESES)})


def coletar_focos(regras: dict, municipios: dict[str, tuple[str, str]], pedir) -> tuple[pa.Table, dict]:
    focos, satelite = regras["conjuntos"]["focos"], regras["conjuntos"]["focos"]["satelite"]
    conferir_licenca(_baixar(focos["declarada_em"], pedir)[0], focos)
    conferir_listagem(_baixar(focos["listagem"], pedir)[0], focos)
    corpo, fonte_oficial = _baixar(satelite["estatisticas"], pedir)
    estatisticas = _json(corpo, f"{ONDE}, focos, estatísticas oficiais")
    conferir_satelite(_baixar(satelite["configuracao"], pedir)[0], estatisticas, focos)
    oficial, lidos, anos = ler_estatisticas(estatisticas, focos), {}, {}
    correspondencia = Correspondencia(municipios, focos["nomes_diferentes"], regras["fora_da_malha"])
    for ano in focos["totais"]:
        corpo, fonte = _baixar(f"{focos['listagem']}{focos['nome_do_arquivo'].format(ano=ano)}.zip", pedir)
        lidos[ano] = ler_focos(corpo, ano, focos, correspondencia, oficial[ano])
        ufs = collections.Counter()
        for codigo, meses in lidos[ano].items():
            ufs[municipios[codigo][0]] += sum(meses)
        anos[str(ano)] = {"fonte": fonte, "focos": sum(ufs.values()), "municipios_com_foco": len(lidos[ano]), "ufs": {uf: ufs[uf] for uf in sorted(UFS.values())}}
    if sobram := sorted(c for chave, c in correspondencia.excecoes.items() if chave not in correspondencia.usadas):
        raise ErroDeContrato(f"{ONDE}, focos: nomes_diferentes que não aparecem em ano nenhum: {sobram}. O INPE pode ter trocado a grafia: revise catalogo/inpe.yaml")
    return tabela_focos(lidos, municipios, regras["fora_da_malha"]), {
        "unidade": "focos", "satelite": {c: satelite[c] for c in ("id", "desde")}, "conferido_com": fonte_oficial,
        "correspondencia": {"nomes_diferentes": len(correspondencia.excecoes), "fora_da_malha": sorted(regras["fora_da_malha"])}, "anos": anos}


# ---------------------------------------------------------------------------------------------------------------
# Arquivos


def com_licenca(tabela: pa.Table, conjunto: str, regras: dict) -> pa.Table:
    """A licença e a atribuição do conjunto, e só dele, dentro do Parquet."""
    licenca, c = regras["base"]["licenca"], regras["conjuntos"][conjunto]
    metadados = {"conjunto": conjunto, "licenca": licenca["id"], "licenca_url": licenca["url"], "compartilha_igual": "true", "atribuicao": c["atribuicao"], "alteracoes": licenca["alteracoes"]}
    if conjunto == "focos":
        metadados["satelite_de_referencia"] = c["satelite"]["id"]
    return tabela.replace_schema_metadata(metadados)


def texto_da_licenca(regras: dict) -> str:
    base, conjuntos = regras["base"], regras["conjuntos"].values()
    licenca = base["licenca"]
    return (f"{base['nome']}\n\n" + "".join(f"{c['arquivo']}\n{c['nome']}\n{c['atribuicao']}\nOnde a origem declara a licença: {c['declarada_em']}\n\n" for c in conjuntos)
            + f"{licenca['alteracoes']}\n\nOs arquivos desta pasta também estão sob a {licenca['nome']}: você pode copiar, adaptar e distribuir,\n"
              f"desde que mantenha estas atribuições, diga o que mudou e distribua o resultado pela mesma licença.\n\nTexto da licença: {licenca['url']}\n")


def _parquet(tabela: pa.Table) -> bytes:
    """Sem compressão, como os outros arquivos: o host comprime em gzip, e o leitor do navegador dispensa descompressor."""
    corpo = io.BytesIO()
    pq.write_table(tabela, corpo, compression="NONE", use_dictionary=[n for n in tabela.column_names if n != "incremento_km2"])
    return corpo.getvalue()


def gravar(tabelas: dict[str, pa.Table], resumo: dict, saida: Path, regras: dict) -> dict:
    """Os Parquets, licenca.txt e, por último, inpe.json com o SHA-256 de cada um: sem ele, a pasta não vale. A pasta só muda depois que
    todos os arquivos cabem no limite. Devolve o resumo."""
    limite, brutos, arquivos = regras["superficie"]["maximo_bytes_por_arquivo"], {}, {}
    for conjunto, dados in tabelas.items():
        nome = regras["conjuntos"][conjunto]["arquivo"]
        brutos[nome] = bruto = _parquet(com_licenca(dados, conjunto, regras))
        if len(bruto) > limite:
            raise ErroDeContrato(f"{ONDE}: {nome} com {len(bruto)} bytes, acima do limite de {limite}")
        arquivos[nome] = {"conjunto": conjunto, "linhas": dados.num_rows, "bytes": len(bruto), "sha256": rede.sha256(bruto)}
    brutos[LICENCA] = texto_da_licenca(regras).encode("utf-8")
    saida.mkdir(parents=True, exist_ok=True)
    (saida / RESUMO).unlink(missing_ok=True)
    for nome, bruto in brutos.items():
        (saida / nome).write_bytes(bruto)
    resumo = resumo | {"arquivos": arquivos}
    _gravar_json(saida / RESUMO, resumo)
    return resumo


def coletar(municipios: dict[str, tuple[str, str]], saida: Path, regras: dict | None = None, pedir=None, agora: datetime | None = None) -> dict:
    regras, pedir = regras or carregar_regras(), pedir or rede.pedir
    coletado_em = (agora or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    if faltam := sorted(set(regras["fora_da_malha"]) - set(municipios)):
        raise ErroDeContrato(f"{ONDE}: fora_da_malha com município que a DTB não tem: {faltam}")
    tabelas, resumos = {}, {}
    for conjunto, coletar_conjunto in (("prodes", coletar_prodes), ("focos", coletar_focos)):
        tabelas[conjunto], resumos[conjunto] = coletar_conjunto(regras, municipios, pedir)
        resumos[conjunto] = {c: regras["conjuntos"][conjunto][c] for c in ("nome", "arquivo", "atribuicao", "declarada_em")} | resumos[conjunto]
    base = regras["base"]
    resumo = {
        "coletado_em": coletado_em, "catalogo": "catalogo/inpe.yaml", "publicacao": regras["publicacao"],
        "base": {c: base[c] for c in ("id", "nome", "orgao", "licenca")}, "supressao": base["supressao"], "municipios": len(municipios),
        "fora_da_malha": regras["fora_da_malha"], "fora": regras["fora"], "ressalvas": regras["ressalvas"], "conjuntos": resumos}
    return gravar(tabelas, resumo, Path(saida), regras)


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
    parser = argparse.ArgumentParser(prog="python -m pipeline.inpe")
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
            print(f"::error title=INPE, publicação::{erro}", file=sys.stderr)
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
        # Fora do isolamento: as regras e a lista de municípios são do próprio build, e não da fonte do INPE.
        regras, municipios = carregar_regras(), ler_municipios(args.municipios)
        if args.isolar is None:
            resumo = coletar(municipios, args.saida, regras)
        elif not isolada(regras):
            raise ErroDeRegras("--isolar só vale com publicacao: {site: true} em catalogo/inpe.yaml: sem isso o INPE não vai ao site, e não há o que isolar")
        else:
            resumo, reprovacao = isoladas.tentar(lambda: coletar(municipios, args.saida, regras))
            quando = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            isoladas.registrar(args.isolar, "coleta", {BASE: reprovacao}, quando, juntar=True)
            if reprovacao:
                print(f"::warning title=Base reprovada: {BASE}::{reprovacao['motivo']} O Publicar segue sem ela; o passo seguinte tenta "
                      "manter a versão que está no site, e a execução termina vermelha.")
                return 0
    except (ErroDeContrato, ErroDeRegras, rede.ErroDeRede) as erro:
        print(f"::error title=INPE, {type(erro).__name__}::{erro}")
        return 1
    for r in resumo["conjuntos"]["prodes"]["recortes"].values():
        ano, ultimo = max(((a, v) for a, v in r["anos"].items() if "preliminar" not in v), key=lambda par: int(par[0]))
        print(f"PRODES, {r['rotulo']}: {r['municipios']} municípios, {ultimo['total_km2']} km² em {ano}")
    for ano, a in resumo["conjuntos"]["focos"]["anos"].items():
        print(f"Focos em {ano}: {a['focos']}, em {a['municipios_com_foco']} municípios")
    for nome, arquivo in resumo["arquivos"].items():
        print(f"{nome}: {arquivo['linhas']} linhas, {arquivo['bytes']} bytes, em {args.saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
