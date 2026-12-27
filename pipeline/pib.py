"""PIB dos Municípios (IBGE): coleta, contrato e o arquivo agregado. Fora do site.

    python -m pipeline.pib coletar --municipios build/coleta/ibge.json --saida build/pib [--cache PASTA] [--isolar PASTA]
        Baixa de ftp.ibge.gov.br a planilha da edição que catalogo/pib.yaml declara e a tabela de conferência das Contas
        Regionais, confere tudo e grava pib.parquet e pib.json. Se algo não passa, nada é gravado. Com --cache, a cópia
        guardada só vale se o tamanho e o Last-Modified forem os que a origem diz agora e o SHA-256 bater. Com --isolar, a
        pasta da coleta do IBGE, falha da fonte não para o Publicar: o motivo vai para reprovadas.json, e o PIB segue como
        base isolada (isoladas.py). Erro que não é da fonte, como o de regra ou o da lista de municípios, continua parando.

    python -m pipeline.pib publicacao
        publicar=true ou publicar=false, por publicacao.site de catalogo/pib.yaml. A saída vai para $GITHUB_OUTPUT, e por
        isso os erros saem em stderr.

As regras (colunas, unidades, o que falta em cada ano, tolerâncias) estão em catalogo/pib.yaml e saíram da medição da fonte
real (docs/medicoes/scripts/medir_pib.py). Só usa o que está em requirements.txt.

**Unidade.** O PIB vem em R$ mil e o per capita, em R$. A unidade está no nome da coluna da origem, que precisa ser o do
catálogo, e no nome da coluna publicada. E é conferida nos valores, de duas formas: a soma dos municípios de cada UF precisa
dar o PIB dela nas Contas Regionais, e o PIB dividido pelo per capita precisa dar uma população inteira e possível.

**Contrato.** A planilha reprova quando:
- falta ou se repete uma coluna no cabeçalho, ou a pasta da origem tem edição mais nova que a do catálogo;
- a linha tem ano fora da série, município fora da DTB ou em outra UF, ou ano e município repetidos;
- falta um município que o catálogo não declara, ou aparece um que ele diz que falta;
- um valor não é número finito, tem mais casas que as da origem, falta onde devia haver ou existe onde o catálogo diz que não;
- as parcelas não somam o total, fora a tolerância do arredondamento; ou o PIB é negativo num caso que o catálogo não traz;
- a soma de uma UF não é a das Contas Regionais, ou a população implícita muda de patamar sem estar nas quebras.

Vazio é ausência e sai nulo, nunca zero. Zero e negativo são valores da origem. Nada é suprimido: é um agregado oficial, e o
motivo está no catálogo.
"""
from __future__ import annotations

import argparse
import io
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from . import dtb, ibge_ftp, isoladas, rede, xlsx
from .contrato import ErroDeContrato
from .inep import ILEGIVEL, _Problemas

CATALOGO = Path(__file__).resolve().parent.parent / "catalogo" / "pib.yaml"
HOST = "https://ftp.ibge.gov.br/"
BASE = "ibge_pib_municipios"                                # o id da base, no catálogo, em reprovadas.json e no manifesto
PARQUET, RESUMO, INDICE = "pib.parquet", "pib.json", "indice.json"
PIB, PER_CAPITA = "pib_mil_reais", "pib_per_capita_reais"
# (fim do nome da métrica, unidade, fim do nome da coluna na origem): os três dizem a mesma coisa, ou o catálogo não vale.
UNIDADES = (("_mil_reais", "R$ mil", "(R$ 1.000)"), ("_reais", "R$", "(R$ 1,00)"))
PASTA_NO_SITE = re.compile(r"dados/[a-z0-9_-]+")
MAX_XML = 400_000_000        # a folha de 2010 a 2023 tem 134 MB
ONDE = "PIB dos Municípios"


class ErroDeRegras(ValueError):
    """catalogo/pib.yaml contradiz as próprias regras."""


# ---------------------------------------------------------------------------------------------------------------
# Regras


def _unidade(metrica: str) -> tuple[str, str] | None:
    """(unidade, fim do nome da coluna) que o nome da métrica exige. "_mil_reais" também termina em "_reais": vale o primeiro."""
    return next(((unidade, coluna) for fim, unidade, coluna in UNIDADES if metrica.endswith(fim)), None)


def _problema_na_publicacao(regras) -> str | None:
    """O que há de errado em `publicacao` e `superficie`, ou None."""
    publicacao, superficie = (regras.get(c) if isinstance(regras, dict) else None for c in ("publicacao", "superficie"))
    if not isinstance(publicacao, dict) or set(publicacao) != {"site"} or type(publicacao["site"]) is not bool:
        return "publicacao só aceita site, como true ou false"
    if (not isinstance(superficie, dict) or set(superficie) != {"pasta"} or not isinstance(superficie["pasta"], str)
            or not PASTA_NO_SITE.fullmatch(superficie["pasta"])):
        return "superficie só aceita pasta, como dados/pib"
    return None


def _exigir_publicacao(regras) -> dict:
    if problema := _problema_na_publicacao(regras):
        raise ErroDeRegras(f"catalogo/pib.yaml: {problema}")
    return regras


def publicar_no_site(regras: dict) -> bool:
    return _exigir_publicacao(regras)["publicacao"]["site"]


def pasta_no_site(regras: dict) -> str:
    return _exigir_publicacao(regras)["superficie"]["pasta"]


def isolada(regras: dict) -> dict[str, dict]:
    """O PIB como base isolada (isoladas.bases), ou nada, enquanto o catálogo não mandar publicar."""
    if not publicar_no_site(regras):
        return {}
    pasta = pasta_no_site(regras)

    def conferir(copia: Path) -> str | None:
        """O que impede a página de ser desenhada com a versão que está no site: em geral, o catálogo que mudou desde ela."""
        from . import site_pib
        try:
            site_pib.carregar(copia / pasta)
        except site_pib.ErroPib as erro:
            return str(erro)
        return None

    return {BASE: {"rotulo": ONDE, "arquivos": [f"{pasta}/{RESUMO}", f"{pasta}/{PARQUET}"], "conferir": conferir}}


def validar(regras: dict) -> None:
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroDeRegras(f"catalogo/pib.yaml: {mensagem}")

    exigir(isinstance(regras, dict) and regras.get("versao") == 1, "versão 1")
    _exigir_publicacao(regras)
    base, coleta = regras.get("base") or {}, regras.get("coleta") or {}
    exigir(all(base.get(c) for c in ("id", "nome", "orgao", "licenca")), "base precisa de id, nome, orgao e licenca")
    exigir(base["id"] == BASE, f"base.id é {BASE}")
    supressao = base.get("supressao") or {}
    exigir(supressao.get("aplica") is False, "base.supressao.aplica é false: o PIB não é contagem de pessoas")
    exigir(str(supressao.get("motivo") or "").strip(), "base.supressao: sem supressão, precisa do motivo")

    regionais = coleta.get("contas_regionais") or {}
    exigir(str(coleta.get("origem")).startswith(HOST) and str(coleta.get("origem")).endswith("/"), f"coleta.origem é uma pasta de {HOST}")
    # Entre aspas: sem elas, o YAML lê 2022_2023 como o número 20222023.
    exigir(isinstance(coleta.get("edicao"), str) and re.fullmatch(r"[0-9]{4}(_[0-9]{4})?", coleta["edicao"]),
           'coleta.edicao é o nome da pasta, entre aspas, como "2022_2023"')
    exigir(str(coleta.get("arquivo")).endswith("_xlsx.zip"), "coleta.arquivo é o .zip com a planilha .xlsx")
    exigir(str(regionais.get("url")).startswith(HOST) and regionais.get("planilha") and regionais.get("unidade")
           and _positivo(regionais.get("tolerancia_milhoes")), "coleta.contas_regionais precisa de url, planilha, unidade e tolerancia_milhoes")

    anos = regras.get("anos") or {}
    exigir(all(type(anos.get(c)) is int for c in ("primeiro", "ultimo")) and anos["primeiro"] < anos["ultimo"], "anos: primeiro e ultimo")
    serie = range(anos["primeiro"], anos["ultimo"] + 1)
    exigir(coleta["edicao"][-4:] == str(anos["ultimo"]), "o último ano de coleta.edicao é anos.ultimo")
    exigir(set(regras.get("chave") or {}) == {"ano", "codigo", "uf"}, "chave: ano, codigo e uf")

    metricas = regras.get("metricas") or {}
    exigir({PIB, PER_CAPITA} <= set(metricas), f"metricas precisa de {PIB} e {PER_CAPITA}")
    for nome, m in metricas.items():
        exigir(_unidade(nome), f"{nome}: o nome da métrica termina em _mil_reais ou _reais")
        unidade, fim = _unidade(nome)
        exigir(m.get("unidade") == unidade and str(m.get("coluna")).endswith(fim),
               f"{nome}: a unidade é {unidade}, e a coluna da origem termina em {fim}")
        exigir(m.get("rotulo") and type(m.get("casas")) is int, f"{nome}: rotulo e casas")
    colunas = [*regras["chave"].values(), *(m["coluna"] for m in metricas.values())]
    exigir(len(set(colunas)) == len(colunas) and all(c == " ".join(c.split()) for c in colunas), "colunas repetidas ou com espaço a mais")

    sem_dado = regras.get("sem_dado") or {}
    exigir(set(sem_dado.get("anos") or [None]) <= set(serie) and set(sem_dado.get("metricas") or [None]) <= set(metricas) - {PIB, PER_CAPITA}
           and str(sem_dado.get("motivo") or "").strip(), "sem_dado: anos da série, métricas que não o PIB nem o per capita, e o motivo")
    ausentes = regras.get("municipios_sem_dado")
    exigir(isinstance(ausentes, dict) and all(isinstance(c, str) and re.fullmatch(r"[0-9]{7}", c) and m.get("nome") and m.get("ate") in serie
                                              for c, m in ausentes.items()), "municipios_sem_dado: código de 7 dígitos entre aspas, nome e ate")
    for soma in regras.get("somas") or [{}]:
        exigir(soma.get("total") in metricas and len(soma.get("parcelas") or []) > 1 and set(soma["parcelas"]) <= set(metricas)
               and {_unidade(m) for m in soma["parcelas"]} == {_unidade(soma["total"])} and _positivo(soma.get("tolerancia")),
               "somas: total, parcelas na mesma unidade e tolerancia")
    negativos = regras.get("pib_negativo")
    exigir(isinstance(negativos, dict) and set(negativos) <= set(serie)
           and all(isinstance(c, str) and re.fullmatch(r"[0-9]{7}", c) for codigos in negativos.values() for c in codigos),
           "pib_negativo: {ano da série: [códigos de 7 dígitos entre aspas]}")
    populacao = regras.get("populacao_implicita") or {}
    exigir(all(len(populacao.get(c) or []) == 2 and 0 < populacao[c][0] < populacao[c][1] for c in ("municipio", "brasil"))
           and _positivo(populacao.get("variacao_anual_pct")), "populacao_implicita: municipio, brasil e variacao_anual_pct")
    # Limites largos demais deixariam passar a troca de R$ mil por R$, que é o que eles existem para pegar.
    exigir(populacao["brasil"][1] < 10 * populacao["brasil"][0], "populacao_implicita.brasil não pode variar mais de dez vezes")
    quebras = regras.get("quebras")
    exigir(isinstance(quebras, list) and all(q.get("metrica") in metricas and q.get("a_partir_de") in serie and str(q.get("ressalva") or "").strip()
                                             for q in quebras), "quebras: metrica, a_partir_de e ressalva")
    ressalvas = regras.get("ressalvas")
    exigir(isinstance(ressalvas, list) and ressalvas, "ressalvas")
    consulta = regras.get("consulta") or {}
    notas = consulta.get("notas") or []
    exigir(consulta.get("metricas") and set(consulta["metricas"].values()) <= set(metricas), "consulta.metricas: {nome no link: métrica}")
    exigir({consulta.get("precos_correntes"), consulta.get("negativo"), *(n.get("ressalva") for n in notas)} <= set(ressalvas),
           "consulta: precos_correntes, negativo e cada nota repetem uma das ressalvas")
    exigir(all(n.get("resumo") and set(n.get("anos") or []) <= set(serie) and n.get("metrica", PIB) in metricas for n in notas),
           "consulta.notas: resumo e, se a nota não vale sempre, anos da série e metrica")


def _positivo(valor) -> bool:
    return type(valor) in (int, float) and valor > 0


def carregar_regras(caminho: Path | None = None) -> dict:
    caminho = Path(caminho or CATALOGO)
    try:
        regras = yaml.safe_load(caminho.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as erro:
        raise ErroDeRegras(f"{caminho}: não foi possível ler as regras ({erro})") from None
    validar(regras)
    return regras


def ler_municipios(caminho: Path) -> dict[str, str]:
    """Código e UF de cada município da DTB, da coleta do IBGE (ibge.json)."""
    try:
        municipios = {m["codigo"]: m["uf"] for m in json.loads(Path(caminho).read_text(encoding="utf-8"))["municipios"]}
    except (OSError, ValueError, KeyError, TypeError) as erro:
        raise ErroDeContrato(f"{caminho}: não é a lista de municípios da DTB ({type(erro).__name__}: {erro})") from None
    if not municipios:
        raise ErroDeContrato(f"{caminho}: lista de municípios vazia")
    return municipios


# ---------------------------------------------------------------------------------------------------------------
# Origem e cache


def conferir_edicao(html: bytes, regras: dict) -> None:
    """A edição do catálogo é a mais nova da pasta de origem."""
    edicao, origem = regras["coleta"]["edicao"], regras["coleta"]["origem"]
    pastas = [p[:-1] for p in dtb._links(html) if re.fullmatch(r"\d{4}(_\d{4})?/", p)]
    if edicao not in pastas:
        raise ErroDeContrato(f"{ONDE}: a pasta {edicao}/ não está mais em {origem}. Há {pastas[-5:]}")
    novas = sorted(p for p in pastas if int(p[-4:]) > int(edicao[-4:]))
    if novas:
        raise ErroDeContrato(f"{ONDE}: há edição mais nova que a {edicao} do catálogo: {novas} em {origem}. Meça a nova com "
                             "docs/medicoes/scripts/medir_pib.py e revise catalogo/pib.yaml (anos, o que falta, quebras e ressalvas).")


def obter(url: str, cache: Path | None, pedir, coletado_em: str) -> tuple[bytes, dict]:
    """(corpo, fonte). Com `cache`, usa a cópia se a origem ainda diz o mesmo tamanho e Last-Modified e o SHA-256 confere."""
    arquivo = indice = None
    if cache is not None:
        cache.mkdir(parents=True, exist_ok=True)
        arquivo, indice = cache / url.rsplit("/", 1)[-1], _ler_indice(cache)
        agora = pedir(url, metodo="HEAD")
        if agora.status != 200:
            raise ErroDeContrato(f"{ONDE}: HTTP {agora.status} em {url}")
        guardado = indice.get(url)
        identidade = {"bytes": agora.cabecalho("Content-Length"), "last_modified": agora.cabecalho("Last-Modified")}
        if guardado and arquivo.is_file() and None not in identidade.values() \
                and (str(guardado.get("bytes")), guardado.get("last_modified")) == tuple(identidade.values()):
            corpo = arquivo.read_bytes()
            if rede.sha256(corpo) == guardado.get("sha256"):
                return corpo, _fonte(url, corpo, guardado["last_modified"], coletado_em)
    resposta = ibge_ftp.baixar(url, pedir, ONDE)
    fonte = _fonte(url, resposta.corpo, resposta.cabecalho("Last-Modified"), coletado_em)
    if cache is not None:
        arquivo.write_bytes(resposta.corpo)
        _gravar_json(cache / INDICE, indice | {url: {c: fonte[c] for c in ("bytes", "last_modified", "sha256")}})
    return resposta.corpo, fonte


def _e_data_http(valor: object) -> bool:
    """Data HTTP ou ISO em UTC, como `site_pib._iso` exige na construção do site."""
    if not isinstance(valor, str):
        return False
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", valor):
        try:
            datetime.strptime(valor, "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            return False
        return True
    try:
        parsedate_to_datetime(valor)
    except (TypeError, ValueError):
        return False
    return True


def _fonte(url: str, corpo: bytes, last_modified: str | None, coletado_em: str) -> dict:
    # A data vai para a página e para o sitemap: sem ela aqui, quem pararia é a construção do site, e não só o PIB.
    if not _e_data_http(last_modified):
        raise ErroDeContrato(f"{ONDE}: {url} sem cabeçalho Last-Modified válido ({last_modified!r})")
    return {"url": url, "bytes": len(corpo), "last_modified": last_modified, "sha256": rede.sha256(corpo), "coletado_em": coletado_em}


def _ler_indice(cache: Path) -> dict:
    """Índice ausente ou estragado: nenhuma cópia é usada."""
    try:
        indice = json.loads((cache / INDICE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return indice if isinstance(indice, dict) and all(isinstance(v, dict) for v in indice.values()) else {}


# ---------------------------------------------------------------------------------------------------------------
# Contrato da planilha


def _planilha(zip_: bytes) -> tuple[str, io.BytesIO]:
    try:
        with zipfile.ZipFile(io.BytesIO(zip_)) as z:
            membros = [m for m in z.infolist() if m.filename.lower().endswith(".xlsx")]
            if len(membros) != 1:
                raise ErroDeContrato(f"{ONDE}: esperava uma planilha .xlsx no .zip, achei {len(membros)}")
            dados = z.read(membros[0])
        with zipfile.ZipFile(io.BytesIO(dados)) as interno:
            maior = max((m.file_size for m in interno.infolist()), default=0)
    except ErroDeContrato:
        raise
    except (*ILEGIVEL, ValueError) as erro:
        raise ErroDeContrato(f"{ONDE}: o arquivo da origem não abre ({erro})") from None
    if maior > MAX_XML:
        raise ErroDeContrato(f"{ONDE}: folha com {maior} bytes, acima do limite")
    return membros[0].filename.replace("\\", "/").rsplit("/", 1)[-1], io.BytesIO(dados)


def _cabecalho(valores: list, regras: dict) -> dict[str, int]:
    """A posição de cada coluna do catálogo, achada pelo nome. As quebras de linha do nome valem um espaço."""
    nomes = [" ".join(str(v).split()) if v is not None else "" for v in valores]
    pedidas = regras["chave"] | {nome: m["coluna"] for nome, m in regras["metricas"].items()}
    faltam = [c for c in pedidas.values() if c not in nomes]
    repetidas = sorted({c for c in nomes if c and nomes.count(c) > 1})
    if faltam or repetidas:
        raise ErroDeContrato(f"{ONDE}: no cabeçalho, faltam {faltam} e se repetem {repetidas}")
    return {nome: nomes.index(coluna) for nome, coluna in pedidas.items()}


def _milesimos(valor: float) -> int:
    """R$ mil com três casas viram R$ inteiros, para somar e comparar sem erro de ponto flutuante."""
    return round(valor * 1000)


def _celula(valores: list, posicao: int):
    """O valor da célula, ou None: texto vazio e célula ausente são a mesma coisa na planilha."""
    valor = valores[posicao] if posicao < len(valores) else None
    return None if valor == "" else valor


def _conferir_valor(valor, casas: int) -> str | None:
    """O que há de errado num valor que devia ser número, ou None."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return "que não é número"
    if not math.isfinite(valor):
        return "que não é número finito"
    return None if round(valor, casas) == valor else f"com mais de {casas} casas decimais"


def _conferir_linha(linha: dict, codigo: str, regras: dict, onde: str, problemas: _Problemas) -> None:
    """As somas, o sinal do PIB e a população implícita de um município num ano. Só com todos os valores já conferidos."""
    for soma in regras["somas"]:
        if None in (linha[m] for m in (soma["total"], *soma["parcelas"])):
            continue
        diferenca = abs(_milesimos(linha[soma["total"]]) - sum(_milesimos(linha[m]) for m in soma["parcelas"]))
        if diferenca > _milesimos(soma["tolerancia"]):
            problemas(f"{soma['total']} diferente da soma das parcelas", f"{onde}: {diferenca / 1000:.3f} R$ mil")
    pib, per_capita = linha[PIB], linha[PER_CAPITA]
    if pib < 0 and codigo not in regras["pib_negativo"].get(linha["ano"], []):
        problemas(f"{PIB} negativo que o catálogo não declara", f"{onde}: {pib}")
    # R$ mil x 1.000 / (R$ por pessoa) = pessoas. A folga é a do arredondamento dos dois na origem.
    pessoas = pib * 1000 / per_capita if per_capita else 0.0
    folga = (0.5 + abs(pessoas) * 0.005) / abs(per_capita) * 1.001 if per_capita else 0.0
    minimo, maximo = regras["populacao_implicita"]["municipio"]
    if not minimo <= pessoas <= maximo:
        problemas(f"população implícita em {PIB} e {PER_CAPITA} fora de {minimo} a {maximo}", f"{onde}: {pessoas:.0f}")
    elif abs(pessoas - round(pessoas)) > folga:
        problemas(f"{PIB} e {PER_CAPITA} que não dão uma população inteira", onde)
    linha["pessoas"] = round(pessoas)


def ler(zip_: bytes, regras: dict, municipios: dict[str, str]) -> tuple[str, list[dict]]:
    """(nome da planilha, uma linha por município e ano, ordenadas), depois do contrato da planilha."""
    nome, planilha = _planilha(zip_)
    metricas, serie = regras["metricas"], range(regras["anos"]["primeiro"], regras["anos"]["ultimo"] + 1)
    vazias = {(ano, m) for ano in regras["sem_dado"]["anos"] for m in regras["sem_dado"]["metricas"]}
    indice, linhas, problemas = None, {}, _Problemas()
    try:
        for numero, valores in xlsx.linhas(planilha, nome=nome):
            if indice is None:
                indice = _cabecalho(valores, regras)
                continue
            if all(v in (None, "") for v in valores):
                continue
            onde, ano, codigo, uf = f"linha {numero}", *(_celula(valores, indice[c]) for c in ("ano", "codigo", "uf"))
            codigo = str(codigo) if type(codigo) is int else codigo
            if type(ano) is not int or ano not in serie:
                problemas(f"ano fora de {serie[0]} a {serie[-1]}", f"{onde}: {ano!r}")
                continue
            if codigo not in municipios:
                problemas("município fora da DTB", f"{onde}: {str(codigo)[:12]!r}")
                continue
            onde = f"linha {numero}, {codigo} em {ano}"
            if uf != municipios[codigo]:
                problemas("UF diferente da DTB", f"{onde}: {uf!r}")
            if (ano, codigo) in linhas:
                problemas("ano e município repetidos", onde)
                continue
            linha, certa = {"ano": ano, "codigo": codigo}, True
            for metrica, m in metricas.items():
                valor = _celula(valores, indice[metrica])
                if (ano, metrica) in vazias:
                    erro = None if valor is None else "com valor, num ano que o catálogo declara sem dado"
                else:
                    erro = "vazia" if valor is None else _conferir_valor(valor, m["casas"])
                if erro:
                    problemas(f"{metrica} {erro}", f"{onde}: {str(valor)[:20]!r}")
                    certa = False
                linha[metrica] = valor
            linhas[ano, codigo] = linha
            if certa:
                _conferir_linha(linha, codigo, regras, onde, problemas)
    except (xlsx.ErroDePlanilha, *ILEGIVEL, ET.ParseError, ValueError, IndexError) as erro:
        if isinstance(erro, ErroDeContrato):
            raise
        raise ErroDeContrato(f"{ONDE}: {nome} não pôde ser lida ({type(erro).__name__}: {erro})") from None
    if indice is None:
        raise ErroDeContrato(f"{ONDE}: {nome} está vazia")
    problemas.levantar(f"{ONDE}: {nome}")
    _conferir_cobertura(set(linhas), regras, municipios, serie)
    return nome, [linhas[c] for c in sorted(linhas, key=lambda c: (c[1], c[0]))]


def _ausentes(ano: int, regras: dict) -> set[str]:
    return {c for c, m in regras["municipios_sem_dado"].items() if ano <= m["ate"]}


def _conferir_cobertura(chaves: set, regras: dict, municipios: dict[str, str], serie: range) -> None:
    """Cada ano tem todos os municípios da DTB, menos os que o catálogo declara, e só eles."""
    problemas = _Problemas()
    for ano in serie:
        presentes, declarados = {c for a, c in chaves if a == ano}, _ausentes(ano, regras)
        for codigo in sorted(set(municipios) - declarados - presentes):
            problemas("município da DTB sem linha, que municipios_sem_dado não declara", f"{codigo} em {ano}")
        for codigo in sorted(presentes & declarados):
            problemas("município que municipios_sem_dado diz que falta, com linha", f"{codigo} em {ano}")
    problemas.levantar(f"{ONDE}: a cobertura")


# ---------------------------------------------------------------------------------------------------------------
# Conferências do conjunto


def ler_regionais(zip_: bytes, regras: dict) -> dict[int, dict[str, int]]:
    """{ano: {sigla da UF ou BR: PIB em R$ milhão}} da tabela 1 das Contas Regionais."""
    regra, onde = regras["coleta"]["contas_regionais"], "Contas Regionais"
    try:
        with zipfile.ZipFile(io.BytesIO(zip_)) as z:
            linhas = ibge_ftp.folhas_ods(z.read(regra["planilha"]), onde)[0][1]
    except ErroDeContrato:
        raise
    except (*ILEGIVEL, KeyError, ValueError) as erro:
        raise ErroDeContrato(f"{onde}: {regra['planilha']} não pôde ser lida ({type(erro).__name__}: {erro})") from None
    if not any(regra["unidade"] in celula for linha in linhas[:5] for celula in linha):
        raise ErroDeContrato(f"{onde}: a tabela não diz que está em {regra['unidade']}")
    anos = next((l for l in linhas if len(l) > 2 and all(re.fullmatch(r"\d{4}", c) for c in l[1:])), None)
    if anos is None:
        raise ErroDeContrato(f"{onde}: linha com os anos não encontrada")
    nomes = {nome: sigla for sigla, nome in dtb.UFS.values()} | {"Brasil": "BR"}
    saida: dict[int, dict[str, int]] = {int(a): {} for a in anos[1:]}
    for linha in linhas:
        if (sigla := nomes.get(linha[0].strip())) is None:
            continue
        for ano, texto in zip(anos[1:], linha[1:]):
            limpo = re.sub(r"\s", "", texto)
            if not (limpo.isascii() and limpo.isdigit()) or sigla in saida[int(ano)]:
                raise ErroDeContrato(f"{onde}: {linha[0]} em {ano} repetido ou sem número ({texto!r})")
            saida[int(ano)][sigla] = int(limpo)
    return saida


def conferir_conjunto(linhas: list[dict], regionais: dict[int, dict[str, int]], regras: dict, municipios: dict[str, str]) -> dict[int, dict]:
    """Por ano, a soma do PIB de cada UF contra as Contas Regionais e a população implícita. Devolve o que foi conferido."""
    regra, limites = regras["coleta"]["contas_regionais"], regras["populacao_implicita"]
    somas: dict[int, dict[str, int]] = {}
    quantos: dict[tuple[int, str], int] = {}
    pessoas: dict[int, int] = {}
    for linha in linhas:
        do_ano = somas.setdefault(linha["ano"], dict.fromkeys([*(s for s, _ in dtb.UFS.values()), "BR"], 0))
        for lugar in (municipios[linha["codigo"]], "BR"):
            do_ano[lugar] += _milesimos(linha[PIB])
            quantos[linha["ano"], lugar] = quantos.get((linha["ano"], lugar), 0) + 1
        pessoas[linha["ano"]] = pessoas.get(linha["ano"], 0) + linha["pessoas"]
    problemas, saida = _Problemas(), {}
    minimo, maximo = limites["brasil"]
    quebras = {q["a_partir_de"] for q in regras["quebras"] if q["metrica"] == PER_CAPITA}
    for ano, do_ano in sorted(somas.items()):
        oficial = regionais.get(ano) or {}
        if set(oficial) != set(do_ano):
            raise ErroDeContrato(f"Contas Regionais: {ano} sem {sorted(set(do_ano) - set(oficial))}")
        # Em R$ inteiros. O total oficial é arredondado, e cada município também, em até R$ 0,50: as duas folgas se somam.
        diferencas = {lugar: abs(soma - oficial[lugar] * 1_000_000) for lugar, soma in do_ano.items()}
        for lugar, diferenca in diferencas.items():
            if diferenca > regra["tolerancia_milhoes"] * 1_000_000 + 0.5 * quantos.get((ano, lugar), 0):
                problemas("soma dos municípios diferente do PIB das Contas Regionais", f"{lugar} em {ano}: {diferenca / 1e6:.6f} R$ milhões")
        if not minimo <= pessoas[ano] <= maximo:
            problemas(f"população implícita no Brasil fora de {minimo} a {maximo}", f"{pessoas[ano]} em {ano}")
        variacao = (pessoas[ano] / pessoas[ano - 1] - 1) * 100 if pessoas.get(ano - 1) else None
        if variacao is not None and abs(variacao) > limites["variacao_anual_pct"] and ano not in quebras:
            problemas(f"população implícita que varia mais de {limites['variacao_anual_pct']}% sem estar em quebras", f"{variacao:.2f}% em {ano}")
        saida[ano] = {"populacao_implicita": pessoas[ano], "variacao_da_populacao_pct": None if variacao is None else round(variacao, 2),
                      "contas_regionais": {"brasil_milhoes": oficial["BR"], "maior_diferenca_milhoes": round(max(diferencas.values()) / 1e6, 3)}}
    problemas.levantar(f"{ONDE}: o conjunto")
    return saida


# ---------------------------------------------------------------------------------------------------------------
# Arquivos


def tabela(linhas: list[dict], regras: dict) -> pa.Table:
    """Uma linha por município e ano, na ordem de `linhas`. A unidade está no nome da coluna."""
    return pa.table({"codigo": pa.array([l["codigo"] for l in linhas], pa.string()), "ano": pa.array([l["ano"] for l in linhas], pa.int16())}
                    | {m: pa.array([None if l[m] is None else float(l[m]) for l in linhas], pa.float64()) for m in regras["metricas"]})


def _gravar_json(caminho: Path, valor) -> None:
    parcial = caminho.with_name(caminho.name + ".part")
    parcial.write_text(json.dumps(valor, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    os.replace(parcial, caminho)


def gravar(linhas: list[dict], resumo: dict, saida: Path, regras: dict) -> dict:
    """pib.parquet e, por último, pib.json com o SHA-256 dele: sem o pib.json, a pasta não vale. Devolve o resumo."""
    saida.mkdir(parents=True, exist_ok=True)
    (saida / RESUMO).unlink(missing_ok=True)
    parcial = saida / (PARQUET + ".part")
    # Sem compressão, como os outros arquivos do site: o host comprime em gzip, e o leitor do navegador dispensa descompressor.
    # Dicionário só nas chaves: nos valores, quase todos diferentes, ele só ocupa espaço (5,8 MB em vez de 4,7 MB).
    pq.write_table(tabela(linhas, regras), parcial, compression="NONE", use_dictionary=["codigo", "ano"])
    os.replace(parcial, saida / PARQUET)
    bruto = (saida / PARQUET).read_bytes()
    resumo = resumo | {"arquivos": {PARQUET: {"linhas": len(linhas), "bytes": len(bruto), "sha256": rede.sha256(bruto)}}}
    _gravar_json(saida / RESUMO, resumo)
    return resumo


def resumir(linhas: list[dict], conjunto: dict[int, dict], regras: dict) -> dict:
    """O que pib.json diz de cada ano: cobertura, soma do Brasil por métrica e o que não tem dado."""
    anos = {}
    for ano, conferido in conjunto.items():
        do_ano = [l for l in linhas if l["ano"] == ano]
        sem = [m for m in regras["metricas"] if all(l[m] is None for l in do_ano)]
        # O per capita não se soma: o do Brasil não é a soma nem a média dos municípios.
        brasil = {m: sum(_milesimos(l[m]) for l in do_ano) / 1000 for m in regras["metricas"] if m != PER_CAPITA and m not in sem}
        anos[str(ano)] = {"municipios": len(do_ano), "municipios_sem_dado": sorted(_ausentes(ano, regras)), "brasil": brasil,
                          "metricas_sem_dado": sem} | conferido
    return anos


def coletar(municipios: dict[str, str], saida: Path, cache: Path | None = None, regras: dict | None = None, pedir=rede.pedir,
            agora: datetime | None = None) -> dict:
    regras = regras or carregar_regras()
    coleta, coletado_em = regras["coleta"], (agora or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conferir_edicao(ibge_ftp.baixar(coleta["origem"], pedir, ONDE).corpo, regras)
    corpo, fonte = obter(f"{coleta['origem']}{coleta['edicao']}/{coleta['arquivo']}", cache, pedir, coletado_em)
    corpo_regionais, fonte_regionais = obter(coleta["contas_regionais"]["url"], cache, pedir, coletado_em)
    planilha, linhas = ler(corpo, regras, municipios)
    conjunto = conferir_conjunto(linhas, ler_regionais(corpo_regionais, regras), regras, municipios)
    base = regras["base"]
    resumo = {
        "coletado_em": coletado_em, "publicavel": True, "catalogo": "catalogo/pib.yaml", "publicacao": regras["publicacao"],
        "base": {c: base[c] for c in ("id", "nome", "orgao", "licenca")},
        "fonte": fonte | {"edicao": coleta["edicao"], "planilha": planilha},
        "conferencia": fonte_regionais | {"planilha": coleta["contas_regionais"]["planilha"]},
        "metricas": {m: {c: r[c] for c in ("rotulo", "unidade", "coluna")} for m, r in regras["metricas"].items()},
        "supressao": base["supressao"], "sem_dado": regras["sem_dado"], "quebras": regras["quebras"], "ressalvas": regras["ressalvas"],
        "anos": resumir(linhas, conjunto, regras)}
    return gravar(linhas, resumo, Path(saida), regras)


# ---------------------------------------------------------------------------------------------------------------
# Linha de comando


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.pib")
    sub = parser.add_subparsers(dest="comando", required=True)
    p = sub.add_parser("coletar")
    p.add_argument("--municipios", type=Path, required=True, help="ibge.json de `python -m pipeline coletar`: a lista de municípios da DTB")
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--cache", type=Path, metavar="PASTA", help="guarda os arquivos da origem e só baixa de novo o que mudou nela")
    p.add_argument("--isolar", type=Path, metavar="PASTA",
                   help="a pasta da coleta do IBGE: falha da fonte vai para reprovadas.json dela, e o comando termina sem erro")
    sub.add_parser("publicacao", help="publicar=true ou false, para $GITHUB_OUTPUT")
    args = parser.parse_args(argv)
    if args.comando == "publicacao":
        try:
            print(f"publicar={'true' if publicar_no_site(carregar_regras()) else 'false'}")
        except ErroDeRegras as erro:
            print(f"::error title=PIB, publicação::{erro}", file=sys.stderr)
            return 1
        return 0
    try:
        # Fora do isolamento: as regras e a lista de municípios são do próprio build, e não da fonte do PIB.
        regras, municipios = carregar_regras(), ler_municipios(args.municipios)
        if args.isolar is None:
            resumo = coletar(municipios, args.saida, args.cache, regras)
        elif not isolada(regras):
            raise ErroDeRegras("--isolar só vale com publicacao: {site: true} em catalogo/pib.yaml: sem isso o PIB não vai ao site, e não há o que isolar")
        else:
            resumo, reprovacao = isoladas.tentar(lambda: coletar(municipios, args.saida, args.cache, regras))
            quando = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            isoladas.registrar(args.isolar, "coleta", {BASE: reprovacao}, quando, juntar=True)
            if reprovacao:
                print(f"::warning title=Base reprovada: {BASE}::{reprovacao['motivo']} O Publicar segue sem ela; o passo seguinte tenta "
                      "manter a versão que está no site, e a execução termina vermelha.")
                return 0
    except (ErroDeContrato, ErroDeRegras, rede.ErroDeRede) as erro:
        print(f"::error title=PIB, {type(erro).__name__}::{erro}")
        return 1
    for ano, item in resumo["anos"].items():
        sem = f"; sem dado em {len(item['metricas_sem_dado'])} métricas" if item["metricas_sem_dado"] else ""
        print(f"{ano}: {item['municipios']} municípios, PIB de R$ {item['brasil'][PIB] / 1e6:.3f} bilhões; maior diferença por UF para as "
              f"Contas Regionais: R$ {item['contas_regionais']['maior_diferenca_milhoes']} milhões{sem}")
    arquivo = resumo["arquivos"][PARQUET]
    print(f"{PARQUET}: {arquivo['linhas']} linhas, {arquivo['bytes']} bytes, em {args.saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
