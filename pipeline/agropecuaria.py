"""Agropecuária municipal (IBGE): lavouras da PAM, tabela 5457, e rebanhos da PPM, tabela 3939. Coleta, contrato e arquivos.
Fora do site.

    python -m pipeline.agropecuaria coletar --municipios build/coleta/ibge.json --saida build/agropecuaria [--cache PASTA]
                                            [--isolar PASTA]
        Pede à API de agregados do IBGE os produtos, os rebanhos e os anos de catalogo/agropecuaria.yaml, confere tudo e grava
        um Parquet por produto (pam/soja.parquet) e por rebanho (ppm/bovinos.parquet), mais agropecuaria.json. Se algo não
        passa, nada é gravado. Com --cache, a resposta guardada só vale se a data de modificação do ano na origem for a
        mesma e o SHA-256 bater. Com --isolar, a pasta da coleta do IBGE, falha da fonte não para o Publicar: o motivo vai
        para reprovadas.json, e a agropecuária segue como base isolada (isoladas.py). Erro que não é da fonte, como o de regra
        ou o da lista de municípios, continua parando.

    python -m pipeline.agropecuaria alcance --saida build/medicao/alcance.json
        Um pedido pequeno a cada rota oficial, para saber quais respondem a esta máquina. Nunca termina com erro.

    python -m pipeline.agropecuaria publicacao
        publicar=true ou publicar=false, por publicacao.site do catálogo. A saída vai para $GITHUB_OUTPUT, e por isso os erros
        saem em stderr.

As regras estão em catalogo/agropecuaria.yaml e saíram da medição da fonte real (docs/medicoes/scripts/medir_agropecuaria.py).
Só usa o que está em requirements.txt.

**Sinais.** No lugar do número, a tabela pode trazer `-`, `..`, `...` ou `X`, e cada um diz uma coisa. Nenhum vira zero: o
valor sai nulo, e o sinal vai na coluna `sinal`, como veio. O "0" escrito é outra coisa, um positivo que o arredondamento
levou a zero, e sai 0, sem sinal. Numa linha, os sinais são sempre do mesmo tipo; dois diferentes reprovam a coleta, porque a
coluna não daria conta deles.

**Contrato.** A coleta reprova quando:
- a resposta não tem exatamente as variáveis, unidades, produtos ou rebanhos, nomes e ano pedidos, ou a origem já tem um ano
  mais novo que o do catálogo;
- os municípios não são os da DTB, com 7 dígitos, menos os que o catálogo declara sem dado; ou falta uma UF;
- um valor não é inteiro nem um dos quatro sinais;
- a soma dos municípios não dá o total da UF ou do Brasil, ou a das UFs, o do Brasil. Com algum `X` entre as parcelas, a soma
  do que se vê não pode passar do total, e a célula conta como sigilo. A tolerância é zero, a não ser no valor da produção,
  que a origem arredonda para mil reais em cada município: aí é meio por parcela;
- a área colhida passa da plantada, ou uma parte (matrizes de suínos) passa do total dela, fora as células que o catálogo
  declara, uma a uma, com os textos da origem;
- o rendimento, o preço ou o rebanho do Brasil sai da faixa do catálogo, que é o que pega um engano de unidade.

Nada é suprimido: é um agregado oficial, e o sigilo do IBGE, o `X`, é mantido.
"""
from __future__ import annotations

import argparse
import collections
import gzip
import io
import json
import os
import re
import sys
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from . import dtb, isoladas, rede
from .contrato import ErroDeContrato
from .inep import _Problemas
from .pib import PASTA_NO_SITE, _gravar_json, _ler_indice, _positivo, ler_municipios

CATALOGO = Path(__file__).resolve().parent.parent / "catalogo" / "agropecuaria.yaml"
# No Publicar (--isolar), a coleta que passa disto é falha da fonte. Servidor lento não é erro para ninguém, e sem prazo ele levaria o job ao
# limite de 60 min, que cancela a publicação das outras bases junto. O pior caso medido é de 1.087 s, em 27/12/2026.
PRAZO_S = 30 * 60
# O leitor em C: o build consulta estas regras mais de uma vez (isoladas.bases).
LEITOR = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
BASE = "ibge_agropecuaria"                                  # o id da base, no catálogo, em reprovadas.json e no manifesto
ONDE = "Agropecuária municipal"
V3 = "https://servicodados.ibge.gov.br/api/v3/agregados"
RESUMO, INDICE = "agropecuaria.json", "indice.json"
TRACO, NAO_SE_APLICA, NAO_DISPONIVEL, SIGILO = "-", "..", "...", "X"
SINAIS = (TRACO, NAO_SE_APLICA, NAO_DISPONIVEL, SIGILO)
INTEIRO = re.compile(r"0|[1-9][0-9]*")
MAIOR_INTEIRO = 2**31 - 1                   # as colunas são de 32 bits, que o navegador lê como número comum
BRASIL = "1"
LUGARES = "N1[all]|N3[all]|N6[all]"        # Brasil, UFs e municípios
# (fim do nome da variável, unidade na origem): os dois dizem a mesma coisa, ou o catálogo não vale.
UNIDADES = (("_ha", "Hectares"), ("_t", "Toneladas"), ("_mil_reais", "Mil Reais"), ("cabecas", "Cabeças"))
# Um pedido pequeno a cada rota oficial e sem chave. O pipeline usa a primeira; as outras são para comparar o alcance.
ROTAS = {
    "api_v3": f"{V3}/3939/periodos/2025/variaveis/105?localidades=N6%5B3548500%5D&classificacao=79%5B2670%5D",
    "apisidra": "https://apisidra.ibge.gov.br/values/t/3939/n6/3548500/v/105/p/2025/c79/2670",
    "ftp": "https://ftp.ibge.gov.br/Producao_Agricola/",
    "ipeadata": "http://www.ipeadata.gov.br/api/odata4/Metadados('QUANTBOVINOS')",
}


class ErroDeRegras(ValueError):
    """catalogo/agropecuaria.yaml contradiz as próprias regras."""


# ---------------------------------------------------------------------------------------------------------------
# Regras


def _exigir(condicao, mensagem: str) -> None:
    if not condicao:
        raise ErroDeRegras(f"catalogo/agropecuaria.yaml: {mensagem}")


def publicar_no_site(regras: dict) -> bool:
    return regras["publicacao"]["site"]


def pasta_no_site(regras: dict) -> str:
    return regras["superficie"]["pasta"]


def isolada(regras: dict) -> dict[str, dict]:
    """A agropecuária como base isolada (isoladas.bases), ou nada, enquanto o catálogo não mandar publicar."""
    if not publicar_no_site(regras):
        return {}
    pasta = pasta_no_site(regras)
    arquivos = [f"{pasta}/{RESUMO}", *(f"{pasta}/{sigla}/{c}.parquet" for sigla, t in regras["tabelas"].items() for c in t["categorias"])]

    def conferir(copia: Path) -> str | None:
        """O que impede a página de ser desenhada com a versão que está no site: em geral, o catálogo que mudou desde ela."""
        from . import site_agropecuaria
        try:
            site_agropecuaria.carregar(copia / pasta)
        except site_agropecuaria.ErroAgropecuaria as erro:
            return str(erro)
        return None

    # Só os nomes da lista viram caminho no disco: o que o manifesto trouxer além deles não é pedido nem gravado.
    return {BASE: {"rotulo": ONDE, "arquivos": arquivos, "reconhecer": arquivos.__contains__, "conferir": conferir}}


def validar(regras: dict) -> None:
    _exigir(isinstance(regras, dict) and regras.get("versao") == 1, "versão 1")
    publicacao, superficie = regras.get("publicacao"), regras.get("superficie")
    _exigir(isinstance(publicacao, dict) and set(publicacao) == {"site"} and type(publicacao["site"]) is bool,
            "publicacao só aceita site, como true ou false")
    _exigir(isinstance(superficie, dict) and set(superficie) == {"pasta", "maximo_bytes_por_arquivo"}
            and PASTA_NO_SITE.fullmatch(str(superficie["pasta"])) and type(superficie["maximo_bytes_por_arquivo"]) is int,
            "superficie só aceita pasta, como dados/agropecuaria, e maximo_bytes_por_arquivo")
    base, coleta = regras.get("base") or {}, regras.get("coleta") or {}
    _exigir(all(base.get(c) for c in ("nome", "orgao", "licenca")) and base.get("id") == BASE, f"base precisa de nome, orgao, licenca e do id {BASE}")
    supressao = base.get("supressao") or {}
    _exigir(supressao.get("aplica") is False and str(supressao.get("motivo") or "").strip(), "base.supressao: aplica: false, com o motivo")
    _exigir(coleta.get("origem") == V3, f"coleta.origem é {V3}")
    _exigir(type(coleta.get("valores_por_pedido")) is int and 0 < coleta["valores_por_pedido"] <= 100_000,
            "coleta.valores_por_pedido: até 100000, o limite da origem")
    anos = regras.get("anos") or {}
    _exigir(all(type(anos.get(c)) is int for c in ("primeiro", "ultimo")) and anos["primeiro"] <= anos["ultimo"], "anos: primeiro e ultimo")
    _exigir(isinstance(regras.get("sinais"), dict) and set(regras["sinais"]) == set(SINAIS) and all(regras["sinais"].values()),
            f"sinais: o significado de cada um de {list(SINAIS)}")
    tabelas = regras.get("tabelas")
    _exigir(isinstance(tabelas, dict) and set(tabelas) == {"pam", "ppm"}, "tabelas: pam e ppm")
    for sigla, t in tabelas.items():
        _validar_tabela(sigla, t, range(anos["primeiro"], anos["ultimo"] + 1))
    _exigir(isinstance(regras.get("ressalvas"), list) and regras["ressalvas"], "ressalvas")


def _validar_tabela(sigla: str, t: dict, serie: range) -> None:
    def exigir(condicao, mensagem: str) -> None:
        _exigir(condicao, f"{sigla}: {mensagem}")

    exigir(type(t.get("tabela")) is int and t.get("nome") and re.fullmatch(r"[a-z]+", str(t.get("chave"))), "tabela, nome e chave")
    exigir(type((t.get("classificacao") or {}).get("id")) is int and t["classificacao"].get("nome"), "classificacao: id e nome")
    variaveis, categorias, razoes = t.get("variaveis") or {}, t.get("categorias") or {}, t.get("razoes") or {}
    exigir(variaveis and categorias and razoes, "variaveis, categorias e razoes")
    for nome, v in variaveis.items():
        unidade = next((u for fim, u in UNIDADES if nome.endswith(fim)), None)
        exigir(unidade and v.get("unidade") == unidade, f"{nome}: o nome da variável termina na unidade da origem, e a dela seria {unidade}")
        exigir(type(v.get("id")) is int and v.get("nome") and type(v.get("arredondada", False)) is bool, f"{nome}: id, nome e arredondada")
        exigir(not v.get("arredondada") or unidade == "Mil Reais", f"{nome}: só o valor em mil reais é arredondado na origem")
    for nome, r in razoes.items():
        exigir(r.get("numerador") in variaveis and r.get("denominador", r["numerador"]) in variaveis and _positivo(r.get("vezes", 1)),
               f"razoes.{nome}: numerador, denominador e vezes")
    nao_passa_de, maiores = t.get("nao_passa_de", []), t.get("parte_maior_que_o_total", [])
    exigir(isinstance(nao_passa_de, list), "nao_passa_de: uma lista, ou sem a chave")
    for par in nao_passa_de:
        exigir(isinstance(par, list) and len(par) == 2 and set(par) <= set(variaveis), "nao_passa_de: pares de variáveis")
    for nome, c in categorias.items():
        exigir(re.fullmatch(r"[a-z]+(_[a-z]+)*", nome) and type(c.get("id")) is int and c.get("nome") and c.get("rotulo"), f"{nome}: id, nome e rotulo")
        # O asterisco da origem marca o que ela conta em mil frutos, e não na unidade que a tabela diz.
        exigir("*" not in c["nome"], f"{nome}: produto com asterisco não é medido em toneladas")
        exigir(c.get("desde", serie[0]) in serie, f"{nome}: desde é um ano da série")
        total = c.get("parte_de")
        exigir(total is None or (total in categorias and "parte_de" not in categorias[total]), f"{nome}: parte_de é outra categoria, inteira")
        faixas = c.get("faixas") or {}
        # Mais larga que mil vezes, a faixa deixaria passar a troca de reais por mil reais, ou de quilo por tonelada.
        exigir(set(faixas) == set(razoes) and all(len(f) == 2 and _positivo(f[0]) and f[0] < f[1] < 1000 * f[0] for f in faixas.values()),
               f"{nome}: uma faixa para cada razão, com o máximo abaixo de mil vezes o mínimo")
    for grupo, campo in ((variaveis, "id"), (categorias, "id"), (categorias, "nome")):
        exigir(len({x[campo] for x in grupo.values()}) == len(grupo), f"{campo} repetido")
    exigir(isinstance(maiores, list) and all(
        isinstance(e, dict) and set(e) == {"categoria", "ano", "municipio", "parte", "total"}
        and all(isinstance(e[c], str) for c in ("categoria", "municipio", "parte", "total"))
        and "parte_de" in categorias.get(e["categoria"], {}) and type(e["ano"]) is int and e["ano"] in serie
        and re.fullmatch(r"[0-9]{7}", e["municipio"]) and INTEIRO.fullmatch(e["parte"]) and (e["total"] == TRACO or INTEIRO.fullmatch(e["total"]))
        and _comparavel(e["parte"]) > _comparavel(e["total"]) for e in maiores) and len(_maiores_declaradas(t)) == len(maiores),
        "parte_maior_que_o_total: categoria com parte_de, ano da série, município de 7 dígitos e os dois textos entre aspas, a parte maior que o total, sem repetir")
    ausentes = t.get("municipios_sem_dado")
    exigir(isinstance(ausentes, dict) and all(isinstance(c, str) and re.fullmatch(r"[0-9]{7}", c) and m.get("nome") and m.get("ate", serie[-1]) in serie
                                              for c, m in ausentes.items()), "municipios_sem_dado: código de 7 dígitos entre aspas, nome e, se voltou, ate")


def carregar_regras(caminho: Path | None = None) -> dict:
    caminho = Path(caminho or CATALOGO)
    try:
        regras = yaml.load(caminho.read_text(encoding="utf-8"), Loader=LEITOR)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as erro:
        raise ErroDeRegras(f"{caminho}: não foi possível ler as regras ({erro})") from None
    validar(regras)
    return regras


def _serie(regras: dict) -> range:
    return range(regras["anos"]["primeiro"], regras["anos"]["ultimo"] + 1)


def _maiores_declaradas(t: dict) -> dict[tuple, tuple[str, str]]:
    """{(categoria, ano, município): (texto da parte, texto do total)} do que a própria origem publica incoerente."""
    return {(e["categoria"], e["ano"], e["municipio"]): (e["parte"], e["total"]) for e in t.get("parte_maior_que_o_total", [])}


def _ausentes(t: dict, ano: int) -> set[str]:
    return {c for c, m in t["municipios_sem_dado"].items() if ano <= m.get("ate", ano)}


# ---------------------------------------------------------------------------------------------------------------
# Origem e cache


def url_dos_valores(t: dict, ano: int, categorias: list[str]) -> str:
    variaveis = "|".join(str(v["id"]) for v in t["variaveis"].values())
    pedidas = ",".join(str(t["categorias"][c]["id"]) for c in categorias)
    return (f"{V3}/{t['tabela']}/periodos/{ano}/variaveis/{quote(variaveis)}?localidades={quote(LUGARES)}"
            f"&classificacao={quote(f'{t['classificacao']['id']}[{pedidas}]', safe=',')}")


def grupos(t: dict, lugares: int, limite: int) -> list[list[str]]:
    """As categorias da tabela, em grupos que cabem no limite de valores por pedido."""
    nomes, quantas = list(t["categorias"]), limite // (lugares * len(t["variaveis"]))
    if not quantas:
        raise ErroDeContrato(f"{ONDE}: um ano de uma só categoria, com {lugares} lugares, já passa de {limite} valores por pedido")
    return [nomes[i:i + quantas] for i in range(0, len(nomes), quantas)]


def _baixar(url: str, pedir) -> bytes:
    # Com o pedido de gzip, a origem manda oito vezes menos bytes.
    resposta = pedir(url, cabecalhos={"Accept-Encoding": "gzip"}, tempo=300)
    if resposta.status == 403:
        raise rede.ErroDeRede(f"HTTP 403 em {url}: o servidor do IBGE recusou esta máquina, e não o pedido. Já aconteceu com o runner do GitHub "
                              "(docs/plano/fontes.md). `python -m pipeline.agropecuaria alcance` diz que rotas respondem daqui.")
    if resposta.status != 200:
        raise ErroDeContrato(f"{ONDE}: HTTP {resposta.status} em {url}")
    return resposta.corpo


def _com_prazo(pedir, prazo_s: float, relogio):
    """`pedir`, até o prazo da coleta inteira. As três tentativas de um pedido dividem o tempo que resta."""
    inicio = relogio()

    def pedir_no_prazo(url: str, **opcoes):
        resta = prazo_s - (relogio() - inicio)
        if resta <= 0:
            raise rede.ErroDeRede(f"a coleta passou do prazo de {prazo_s / 60:.0f} min antes de {url}: o servidor do IBGE está lento")
        return pedir(url, **opcoes | {"tempo": min(opcoes["tempo"], resta / 3)})
    return pedir_no_prazo


def _e_data(texto: str) -> bool:
    try:
        return bool(datetime.strptime(texto, "%d/%m/%Y"))
    except ValueError:
        return False


def modificacoes(corpo: bytes, t: dict, serie: range) -> dict[int, str]:
    """{ano: data de modificação} da lista de períodos da tabela. O último ano do catálogo precisa ser o último da origem."""
    try:
        datas = {int(p["id"]): str(p["modificacao"]) for p in json.loads(corpo)}
    except (ValueError, KeyError, TypeError) as erro:
        raise ErroDeContrato(f"{ONDE}: a lista de períodos da tabela {t['tabela']} mudou de forma ({type(erro).__name__}: {erro})") from None
    if faltam := sorted(set(serie) - set(datas)):
        raise ErroDeContrato(f"{ONDE}: a tabela {t['tabela']} não tem mais os anos {faltam}")
    if novos := sorted(a for a in datas if a > serie[-1]):
        raise ErroDeContrato(f"{ONDE}: a tabela {t['tabela']} já tem {novos}, e o catálogo vai até {serie[-1]}. Meça com "
                             "docs/medicoes/scripts/medir_agropecuaria.py e revise catalogo/agropecuaria.yaml (anos, municípios sem dado, faixas e ressalvas).")
    # A data vai para a página e para o sitemap: sem ela aqui, quem pararia é a construção do site, e não só esta base.
    if sem_data := {a: datas[a] for a in serie if not _e_data(datas[a])}:
        raise ErroDeContrato(f"{ONDE}: a tabela {t['tabela']} tem data de modificação que não é dia/mês/ano: {sem_data}")
    return {ano: datas[ano] for ano in serie}


def obter(url: str, modificacao: str, cache: Path | None, pedir) -> tuple[bytes, dict]:
    """(corpo, fonte). Com `cache`, usa a cópia se a origem ainda diz a mesma data de modificação e o SHA-256 confere."""
    if cache is None:
        corpo = _baixar(url, pedir)
        return corpo, _fonte(url, corpo, modificacao)
    cache.mkdir(parents=True, exist_ok=True)
    indice, arquivo = _ler_indice(cache), cache / (rede.sha256(url.encode())[:16] + ".json.gz")
    guardado = indice.get(url) or {}
    if guardado.get("modificacao") == modificacao and arquivo.is_file():
        try:
            corpo = gzip.decompress(arquivo.read_bytes())
        except (OSError, EOFError, zlib.error):
            corpo = b""
        if rede.sha256(corpo) == guardado.get("sha256"):
            return corpo, _fonte(url, corpo, modificacao)
    corpo = _baixar(url, pedir)
    fonte = _fonte(url, corpo, modificacao)
    parcial = arquivo.with_name(arquivo.name + ".part")
    parcial.write_bytes(gzip.compress(corpo, 6, mtime=0))
    os.replace(parcial, arquivo)
    _gravar_json(cache / INDICE, indice | {url: fonte})
    return corpo, fonte


def _fonte(url: str, corpo: bytes, modificacao: str) -> dict:
    return {"url": url, "modificacao": modificacao, "bytes": len(corpo), "sha256": rede.sha256(corpo)}


def alcance(rotas: dict = ROTAS, pedir=rede.pedir) -> dict:
    saida = {}
    for nome, url in rotas.items():
        try:
            r = pedir(url, tentativas=1)
            saida[nome] = {"url": url, "status": r.status, "segundos": round(r.segundos, 2), "servidor": r.cabecalho("Server")}
        except rede.ErroDeRede as erro:
            saida[nome] = {"url": url, "erro": str(erro)}
    return saida


# ---------------------------------------------------------------------------------------------------------------
# Contrato da resposta


def ler(corpo: bytes, t: dict, ano: int, categorias: list[str], esperados: set[str]) -> dict[str, dict[str, dict[str, str]]]:
    """{categoria: {variável: {lugar: texto}}}, com o que foi pedido e só isso. O lugar é "1" (Brasil), a UF, com 2 dígitos, ou o
    município, com 7. `esperados` são os municípios que o ano precisa ter."""
    onde, problemas = f"{ONDE}: tabela {t['tabela']}, {ano}", _Problemas()
    variaveis = {str(v["id"]): nome for nome, v in t["variaveis"].items()}
    ids = {str(t["categorias"][c]["id"]): c for c in categorias}
    lugares = {"N1": {BRASIL}, "N3": set(dtb.UFS), "N6": esperados}
    saida: dict[str, dict[str, dict[str, str]]] = {c: {} for c in categorias}
    try:
        blocos = json.loads(corpo)
        if sorted(str(b["id"]) for b in blocos) != sorted(variaveis):
            raise ErroDeContrato(f"{onde}: pedi as variáveis {sorted(variaveis)} e vieram {sorted(str(b['id']) for b in blocos)}")
        for bloco in blocos:
            nome = variaveis[str(bloco["id"])]
            regra = t["variaveis"][nome]
            if (bloco["variavel"], bloco["unidade"]) != (regra["nome"], regra["unidade"]):
                problemas("variável com outro nome ou unidade", f"{nome}: {bloco['variavel']!r} em {bloco['unidade']!r}")
            vieram = []
            for resultado in bloco["resultados"]:
                (classe,) = resultado["classificacoes"]
                ((id_, rotulo),) = classe["categoria"].items()
                vieram.append(id_)
                if str(classe["id"]) != str(t["classificacao"]["id"]) or id_ not in ids:
                    problemas("categoria que não foi pedida", f"{classe['id']}/{id_} {rotulo!r}")
                    continue
                if rotulo != t["categorias"][ids[id_]]["nome"]:
                    problemas("categoria com outro nome", f"{ids[id_]}: {rotulo!r}")
                saida[ids[id_]][nome] = _textos(resultado["series"], ano, lugares, f"{ids[id_]}, {nome}", problemas)
            if sorted(vieram) != sorted(ids):
                problemas("categorias diferentes das pedidas", f"{nome}: {len(vieram)} de {len(ids)}")
    except ErroDeContrato:
        raise
    except (ValueError, KeyError, TypeError, AttributeError) as erro:
        raise ErroDeContrato(f"{onde}: a resposta não tem a forma esperada ({type(erro).__name__}: {erro})") from None
    problemas.levantar(onde)
    return saida


def _textos(series: list, ano: int, lugares: dict[str, set[str]], onde: str, problemas: _Problemas) -> dict[str, str]:
    textos: dict[str, str] = {}
    vistos: dict[str, set[str]] = {nivel: set() for nivel in lugares}
    for serie in series:
        lugar, nivel = serie["localidade"]["id"], serie["localidade"]["nivel"]["id"]
        if nivel not in lugares or lugar in vistos[nivel]:
            problemas("lugar repetido ou de nível que não foi pedido", f"{onde}: {nivel} {lugar!r}")
            continue
        vistos[nivel].add(lugar)
        if list(serie["serie"]) != [str(ano)]:
            problemas("ano diferente do pedido", f"{onde}, {lugar}: {list(serie['serie'])}")
            continue
        texto = serie["serie"][str(ano)]
        if not isinstance(texto, str) or (texto not in SINAIS and not INTEIRO.fullmatch(texto)):
            problemas(f"valor que não é inteiro nem um dos sinais {' '.join(SINAIS)}", f"{onde}, {lugar}: {texto!r}")
            continue
        if nivel == "N6" and texto not in SINAIS and int(texto) > MAIOR_INTEIRO:
            problemas("valor que não cabe em 32 bits", f"{onde}, {lugar}: {texto}")
        textos[lugar] = texto
    for nivel, esperados in lugares.items():
        for lugar in sorted(vistos[nivel] - esperados):
            problemas("lugar fora da DTB, ou que municipios_sem_dado diz que falta", f"{onde}: {nivel} {lugar!r}")
        for lugar in sorted(esperados - vistos[nivel]):
            problemas("lugar que falta na tabela e municipios_sem_dado não declara", f"{onde}: {nivel} {lugar!r}")
    return textos


# ---------------------------------------------------------------------------------------------------------------
# Conferências de um ano


def conferir_soma(oficial: str, parcelas: list[str], arredondada: bool) -> tuple[str | None, str, int]:
    """(problema ou None, situação, diferença) da soma das parcelas contra o total que a origem publica.

    `...` nas parcelas não entra no total da origem: nela, os números que há já dão o total. Sem `X`, a soma é igual, fora meio
    por parcela e meio do total no que é arredondado. Com `X`, o que se vê é no máximo o total, e o total também pode vir em
    sigilo. Um total com outro sinal não tem número nenhum embaixo dele, nem zero escrito, e um total com número, mesmo o zero
    escrito, tem ao menos um."""
    numeros = [int(p) for p in parcelas if p not in SINAIS]
    soma, sigilo = sum(numeros), SIGILO in parcelas
    if oficial in SINAIS:
        if sigilo != (oficial == SIGILO):
            return f"total {oficial!r}, com {parcelas.count(SIGILO)} parcelas em sigilo", "", 0
        if numeros and not sigilo:
            return f"total {oficial!r}, com número nas parcelas, que somam {soma}", "", 0
        return None, "sigilo" if sigilo else "sem_total", 0
    if not numeros and not sigilo:
        return f"total {oficial}, sem nenhum número nas parcelas", "", 0
    excesso = soma - int(oficial)
    # Em meios, para não usar ponto flutuante.
    folga = len(numeros) + 1 if arredondada else 0
    if sigilo:
        return (f"o que se vê soma {soma}, mais que o total {oficial}" if 2 * excesso > folga else None), "sigilo", 0
    if 2 * abs(excesso) > folga:
        return f"soma {soma}, total {oficial}", "", 0
    return None, "arredondamento" if excesso else "iguais", abs(excesso)


def _conferir_somas(textos: dict[str, dict[str, dict[str, str]]], t: dict, problemas: _Problemas) -> dict:
    """Municípios contra cada UF e contra o Brasil, e UFs contra o Brasil, em cada categoria e variável."""
    conta, maior = collections.Counter({"iguais": 0, "arredondamento": 0, "sigilo": 0, "sem_total": 0}), 0
    for categoria, por_variavel in textos.items():
        for variavel, valores in por_variavel.items():
            por_uf = collections.defaultdict(list)
            for lugar, texto in valores.items():
                if len(lugar) == 7:
                    por_uf[lugar[:2]].append(texto)
            pares = [(uf, por_uf[uf]) for uf in dtb.UFS]
            pares += [(BRASIL, [x for uf in dtb.UFS for x in por_uf[uf]]), (BRASIL, [valores[uf] for uf in dtb.UFS])]
            for lugar, parcelas in pares:
                problema, situacao, diferenca = conferir_soma(valores[lugar], parcelas, t["variaveis"][variavel].get("arredondada", False))
                if problema:
                    nome = "Brasil" if lugar == BRASIL else dtb.UFS[lugar][0]
                    problemas("soma das parcelas diferente do total oficial", f"{categoria}, {variavel}, {nome}: {problema}")
                    continue
                conta[situacao] += 1
                maior = max(maior, diferenca)
    return dict(conta) | {"maior_diferenca": maior}


def _comparavel(texto: str) -> int | None:
    """O número para comparar grandezas: `-` é zero, e não se sabe nada dos outros sinais. Só para conferir, nunca para gravar."""
    return 0 if texto == TRACO else None if texto in SINAIS else int(texto)


def _conferir_limites(textos: dict, t: dict, ano: int, problemas: _Problemas) -> list[dict]:
    """O que não pode passar de outra coisa no mesmo lugar: a área colhida, da plantada; as matrizes, do rebanho. Devolve as células
    declaradas em parte_maior_que_o_total que vieram com os textos de lá."""
    declaradas, achadas = _maiores_declaradas(t), []
    pares = [(f"{menor} maior que {maior}", c, None, por_variavel[menor], por_variavel[maior])
             for c, por_variavel in textos.items() for menor, maior in t.get("nao_passa_de", [])]
    pares += [(f"{c} maior que {r['parte_de']}", v, c, textos[c][v], textos[r["parte_de"]][v])
              for c, r in t["categorias"].items() if "parte_de" in r for v in t["variaveis"]]
    for tipo, onde, parte, menores, maiores in pares:
        for lugar, texto in menores.items():
            menor, maior = _comparavel(texto), _comparavel(maiores[lugar])
            if menor is None or maior is None or menor <= maior:
                continue
            if declaradas.get((parte, ano, lugar)) == (texto, maiores[lugar]):
                achadas.append({"categoria": parte, "municipio": lugar})
            else:
                problemas(tipo, f"{onde}, {lugar}: {menor} e {maior}")
    return achadas


def _conferir_faixas(textos: dict, t: dict, ano: int, problemas: _Problemas) -> None:
    """As razões do Brasil (rendimento, preço, rebanho) dentro da faixa do catálogo. Antes de `desde`, a categoria não tem dado."""
    for categoria, por_variavel in textos.items():
        regra = t["categorias"][categoria]
        if ano < regra.get("desde", ano):
            if set().union(*(set(v.values()) for v in por_variavel.values())) != {NAO_DISPONIVEL}:
                problemas("dado antes do ano que o catálogo declara em desde", f"{categoria} em {ano}")
            continue
        for nome, r in t["razoes"].items():
            cima, baixo = (por_variavel[v][BRASIL] if v else "1" for v in (r["numerador"], r.get("denominador")))
            if cima in SINAIS or baixo in SINAIS or baixo == "0":
                problemas("Brasil sem número", f"{categoria}, {nome}: {cima!r} e {baixo!r}")
                continue
            razao, (minimo, maximo) = int(cima) * r.get("vezes", 1) / int(baixo), regra["faixas"][nome]
            if not minimo <= razao <= maximo:
                problemas("razão do Brasil fora da faixa do catálogo, o que sugere troca de unidade", f"{categoria}, {nome}: {razao:.4g}, e a faixa é de {minimo} a {maximo}")


def linhas_da_categoria(por_variavel: dict[str, dict[str, str]], onde: str, problemas: _Problemas) -> list[tuple]:
    """(município, valores na ordem das variáveis, sinal), por código. O valor com sinal sai nulo, e nunca zero."""
    saida = []
    for codigo in sorted(l for l in next(iter(por_variavel.values())) if len(l) == 7):
        textos = [v[codigo] for v in por_variavel.values()]
        sinais = {x for x in textos if x in SINAIS}
        if len(sinais) > 1:
            problemas("linha com dois sinais diferentes", f"{onde}, {codigo}: {' '.join(textos)}")
        saida.append((codigo, [None if x in SINAIS else int(x) for x in textos], min(sinais, default=None)))
    return saida


def conferir_ano(textos: dict, t: dict, ano: int) -> tuple[dict[str, list[tuple]], dict]:
    """(linhas de cada categoria, o que agropecuaria.json diz do ano), depois de todas as conferências."""
    problemas = _Problemas()
    somas = _conferir_somas(textos, t, problemas)
    maiores = _conferir_limites(textos, t, ano, problemas)
    _conferir_faixas(textos, t, ano, problemas)
    linhas = {c: linhas_da_categoria({v: textos[c][v] for v in t["variaveis"]}, c, problemas) for c in t["categorias"]}
    problemas.levantar(f"{ONDE}: tabela {t['tabela']}, {ano}")
    municipios = [l[0] for l in next(iter(linhas.values()))]
    sinais = {v: collections.Counter("numero" if x not in SINAIS else x for c in textos for l, x in textos[c][v].items() if len(l) == 7) for v in t["variaveis"]}
    com_dado = {codigo for c in linhas.values() for codigo, valores, sinal in c if sinal != NAO_DISPONIVEL or any(x is not None for x in valores)}
    brasil = {c: {v: x if (x := textos[c][v][BRASIL]) in SINAIS else int(x) for v in t["variaveis"]} for c in t["categorias"]}
    return linhas, {"municipios": len(municipios), "municipios_sem_dado": sorted(_ausentes(t, ano)), "municipios_so_com_reticencias": sorted(set(municipios) - com_dado),
                    "celulas": {v: dict(sorted(c.items())) for v, c in sinais.items()}, "somas": somas,
                    "partes_maiores_que_o_total": maiores, "brasil": brasil}


# ---------------------------------------------------------------------------------------------------------------
# Arquivos


def tabela(t: dict, categoria: str, ano: int, linhas: list[tuple]) -> pa.Table:
    """Uma linha por município, com todas as células: a que não tem número diz por quê em `sinal`."""
    colunas = {t["chave"]: pa.array([categoria] * len(linhas), pa.string()), "codigo": pa.array([l[0] for l in linhas], pa.string()),
               "ano": pa.array([ano] * len(linhas), pa.int16())}
    colunas |= {v: pa.array([l[1][i] for l in linhas], pa.int32()) for i, v in enumerate(t["variaveis"])}
    return pa.table(colunas | {"sinal": pa.array([l[2] for l in linhas], pa.string())})


def gravar(tabelas: dict[str, pa.Table], resumo: dict, saida: Path, regras: dict) -> dict:
    """Os Parquets e, por último, agropecuaria.json com o SHA-256 de cada um: sem ele, a pasta não vale. Devolve o resumo. A pasta
    só muda depois que todos os arquivos cabem no limite."""
    limite, brutos, arquivos = regras["superficie"]["maximo_bytes_por_arquivo"], {}, {}
    for caminho, dados in tabelas.items():
        corpo = io.BytesIO()
        # Sem compressão, como os outros arquivos do site: o host comprime em gzip, e o leitor do navegador dispensa descompressor.
        pq.write_table(dados, corpo, compression="NONE")
        brutos[caminho] = bruto = corpo.getvalue()
        if len(bruto) > limite:
            raise ErroDeContrato(f"{ONDE}: {caminho} tem {len(bruto)} bytes, e o limite para o que o celular baixa inteiro é {limite}")
        arquivos[caminho] = {"linhas": dados.num_rows, "bytes": len(bruto), "sha256": rede.sha256(bruto)}
    saida.mkdir(parents=True, exist_ok=True)
    (saida / RESUMO).unlink(missing_ok=True)
    for caminho, bruto in brutos.items():
        (saida / caminho).parent.mkdir(exist_ok=True)
        (saida / caminho).write_bytes(bruto)
    # O que ficou de uma coleta com outro catálogo não é desta.
    for velho in (a for sigla in regras["tabelas"] for a in (saida / sigla).glob("*.parquet")):
        if velho.relative_to(saida).as_posix() not in arquivos:
            velho.unlink()
    resumo = resumo | {"arquivos": arquivos}
    _gravar_json(saida / RESUMO, resumo)
    return resumo


def coletar(municipios: dict[str, str], saida: Path, cache: Path | None = None, regras: dict | None = None, pedir=rede.pedir,
            agora: datetime | None = None, prazo_s: float | None = None, relogio=time.monotonic) -> dict:
    """Os Parquets e o resumo, numa pasta que só muda quando tudo passou. Com `prazo_s`, a coleta que demora mais do que isso é ErroDeRede."""
    regras = regras or carregar_regras()
    pedir = pedir if prazo_s is None else _com_prazo(pedir, prazo_s, relogio)
    serie, coletado_em = _serie(regras), (agora or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    fichas, pedidos, arquivos = {}, [], {}
    datas = {sigla: modificacoes(_baixar(f"{V3}/{t['tabela']}/periodos", pedir), t, serie) for sigla, t in regras["tabelas"].items()}
    for sigla, t in regras["tabelas"].items():
        partes, anos = {c: [] for c in t["categorias"]}, {}
        for ano in serie:
            esperados, textos = set(municipios) - _ausentes(t, ano), {}
            for grupo in grupos(t, len(esperados) + len(dtb.UFS) + 1, regras["coleta"]["valores_por_pedido"]):
                corpo, fonte = obter(url_dos_valores(t, ano, grupo), datas[sigla][ano], cache, pedir)
                textos |= ler(corpo, t, ano, grupo, esperados)
                pedidos.append(fonte)
            do_ano, ficha = conferir_ano(textos, t, ano)
            for categoria, linhas in do_ano.items():
                partes[categoria].append(tabela(t, categoria, ano, linhas))
            anos[str(ano)] = {"modificacao": datas[sigla][ano]} | ficha
        arquivos |= {f"{sigla}/{c}.parquet": pa.concat_tables(p) for c, p in partes.items()}
        fichas[sigla] = {c: t[c] for c in ("tabela", "nome", "chave", "classificacao", "variaveis")} | {
            "categorias": {c: {k: r[k] for k in ("id", "nome", "rotulo", "desde", "parte_de") if k in r} for c, r in t["categorias"].items()}, "anos": anos}
    base = regras["base"]
    resumo = {"coletado_em": coletado_em, "catalogo": "catalogo/agropecuaria.yaml", "publicacao": regras["publicacao"],
              "base": {c: base[c] for c in ("id", "nome", "orgao", "licenca")}, "supressao": base["supressao"], "sinais": regras["sinais"],
              "ressalvas": regras["ressalvas"], "tabelas": fichas, "pedidos": pedidos}
    return gravar(arquivos, resumo, Path(saida), regras)


# ---------------------------------------------------------------------------------------------------------------
# Linha de comando


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.agropecuaria")
    sub = parser.add_subparsers(dest="comando", required=True)
    p = sub.add_parser("coletar")
    p.add_argument("--municipios", type=Path, required=True, help="ibge.json de `python -m pipeline coletar`: a lista de municípios da DTB")
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--cache", type=Path, metavar="PASTA", help="guarda as respostas da origem e só pede de novo o que mudou nela")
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
            print(f"::error title=Agropecuária, publicação::{erro}", file=sys.stderr)
            return 1
        return 0
    if args.comando == "alcance":
        rotas = alcance()
        args.saida.parent.mkdir(parents=True, exist_ok=True)
        _gravar_json(args.saida, rotas)
        for nome, r in rotas.items():
            print(f"{nome}: {'HTTP ' + str(r['status']) + ' em ' + str(r['segundos']) + ' s' if 'status' in r else r['erro']}")
        return 0
    try:
        # Fora do isolamento: as regras e a lista de municípios são do próprio build, e não da fonte da agropecuária.
        regras, municipios = carregar_regras(), ler_municipios(args.municipios)
        if args.isolar is None:
            resumo = coletar(municipios, args.saida, args.cache, regras)
        elif not isolada(regras):
            raise ErroDeRegras("--isolar só vale com publicacao: {site: true} em catalogo/agropecuaria.yaml: sem isso a agropecuária não vai ao "
                               "site, e não há o que isolar")
        else:
            resumo, reprovacao = isoladas.tentar(lambda: coletar(municipios, args.saida, args.cache, regras, prazo_s=PRAZO_S))
            quando = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            isoladas.registrar(args.isolar, "coleta", {BASE: reprovacao}, quando, juntar=True)
            if reprovacao:
                print(f"::warning title=Base reprovada: {BASE}::{reprovacao['motivo']} O Publicar segue sem ela; o passo seguinte tenta "
                      "manter a versão que está no site, e a execução termina vermelha.")
                return 0
    except (ErroDeContrato, ErroDeRegras, rede.ErroDeRede) as erro:
        print(f"::error title=Agropecuária, {type(erro).__name__}::{erro}")
        return 1
    for sigla, t in resumo["tabelas"].items():
        for ano, item in t["anos"].items():
            somas = item["somas"]
            print(f"{sigla} {ano}: {item['municipios']} municípios, {len(item['municipios_so_com_reticencias'])} só com `...`; somas iguais ao total: "
                  f"{somas['iguais']}, no arredondamento: {somas['arredondamento']}, com sigilo: {somas['sigilo']}, sem total: {somas['sem_total']}")
    arquivos = resumo["arquivos"].values()
    print(f"{len(arquivos)} Parquets, {sum(a['linhas'] for a in arquivos)} linhas, {sum(a['bytes'] for a in arquivos)} bytes "
          f"(o maior, {max(a['bytes'] for a in arquivos)}), em {args.saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
