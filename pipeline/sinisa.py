"""Saneamento (SINISA, Ministério das Cidades): indicadores por município dos cinco módulos. Coleta, contrato e o arquivo agregado.
Fora do site.

    python -m pipeline.sinisa coletar --municipios build/coleta/ibge.json --saida build/sinisa
        Baixa de www.gov.br as dez planilhas de catalogo/sinisa.yaml (cinco módulos, dois anos, 128 MB), confere tudo e grava
        sinisa.parquet e sinisa.json. Se algo não passa, nada é gravado. Não há cache: a origem não manda Last-Modified nem ETag, e
        uma cópia guardada não teria como saber que o arquivo foi trocado. As planilhas ficam só na memória do comando.

    python -m pipeline.sinisa alcance --saida build/medicao/alcance.json
        Um pedido pequeno a cada rota oficial, para saber quais respondem a esta máquina. Nunca termina com erro.

    python -m pipeline.sinisa publicacao
        publicar=false: o catálogo ainda não aceita outra coisa. A saída vai para $GITHUB_OUTPUT, e por isso os erros saem em stderr.

As regras estão em catalogo/sinisa.yaml e saíram da medição da fonte real (docs/medicoes/scripts/medir_sinisa.py). Só usa o que está
em requirements.txt.

**Quem respondeu.** O código do município na planilha não quer dizer que ele respondeu. Em cada ano e módulo, o município tem uma situação:
- `respondente`: respondeu ao módulo. Um indicador dele ainda pode não ter valor, e o motivo é contado em sinisa.json;
- `nao_respondeu`: está na planilha, marcado pela origem como quem não respondeu;
- `fora_da_planilha`: não está nela. Só em água e esgoto, que trazem apenas quem entrou no módulo. Pode ser falta de rede ou de resposta;
- `antes_de_existir`: o município ainda não tinha sido instalado.
Só `respondente` tem valor. Nos outros, e onde a origem não calculou, o valor é nulo, nunca zero.

**Contato.** As planilhas trazem nome de prestador, secretaria e conselho, CNPJ, link e texto livre. O leitor só converte as células das
colunas do catálogo, e as mensagens de erro dizem a linha, o município e a coluna, nunca o texto que estava na célula.

**Contrato.** A coleta reprova quando:
- o menu do SINISA aponta para uma edição que o catálogo não conhece, ou a página da edição deixou de apontar para um arquivo;
- o arquivo não abre, ou o título, a primeira linha com dado, o código, o nome ou a unidade de uma coluna mudou;
- um município está fora da DTB, em outra UF, repetido, ou falta onde a planilha devia ter todos;
- há valor em quem não respondeu, texto que o catálogo não conhece, ou número fora do limite que não está em `acima_do_limite`;
- os municípios que responderam, ou a população deles, não são os do relatório oficial da mesma edição.
"""
from __future__ import annotations

import argparse
import collections
import fnmatch
import html
import io
import math
import os
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from . import ibge_ftp, rede, xlsx
from .contrato import ErroDeContrato
from .inep import ILEGIVEL, _Problemas
from .pib import PASTA_NO_SITE, _gravar_json, _positivo, ler_municipios

CATALOGO = Path(__file__).resolve().parent.parent / "catalogo" / "sinisa.yaml"
SINISA = "https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/saneamento/sinisa"
BASE, ONDE = "mcid_sinisa", "SINISA"
PARQUET, RESUMO = "sinisa.parquet", "sinisa.json"
MODULOS = ("gestao", "agua", "esgoto", "residuos", "pluviais")
RESPONDENTE, NAO_RESPONDEU, FORA, ANTES = SITUACOES = ("respondente", "nao_respondeu", "fora_da_planilha", "antes_de_existir")
NULO = "null"                                               # o que a origem escreve em toda informação de quem não respondeu
EM_BRANCO, ACIMA = "em_branco", "acima_do_limite"
SIM_NAO, PERCENTUAL, MASSA = "sim ou não", "%", "kg/hab.dia"
# A unidade como a origem escreve, em minúsculas, para cada unidade do catálogo.
UNIDADES = {SIM_NAO: "(sim/não)", PERCENTUAL: "percentual", MASSA: "kg/hab.dia"}
CASAS = 2
CODIGO = re.compile(r"[0-9]{7}")
# Número escrito como texto: 0,25 ou 8.226,85, com espaços em volta.
NUMERO_PT = re.compile(r"-?(0|[1-9][0-9]{0,2}(\.[0-9]{3})*),[0-9]{2}")
EDICAO = re.compile(r"/resultados-sinisa/(?:resultados-sinisa-)?(20[0-9]{2})/?$")
ATUALIZADA = re.compile(r"Atualizado em\s*</span>\s*<span[^>]*>\s*([0-9]{2}/[0-9]{2}/[0-9]{4} [0-9]{2}h[0-9]{2})\s*</span>")
# Como no resto do site: o Brasil não tem horário de verão desde 2019.
BRASILIA = timezone(timedelta(hours=-3))
MAX_ARQUIVO, MAX_XML = 60_000_000, 80_000_000               # medido: 24 MB o maior .zip e 25 MB a maior folha
UM_KB = {"Range": "bytes=0-1023"}
ROTAS = {
    "menu": (SINISA, None),
    "edicao": (SINISA + "/resultados-sinisa/2026", None),
    "planilha": (SINISA + "/resultados-sinisa/2026/planilha-de-informacoes-gm_2026.zip", UM_KB),
    "painel": ("https://indicadores-sinisa-2025.cidades.gov.br/", None),
}


class ErroDeRegras(ValueError):
    """catalogo/sinisa.yaml contradiz as próprias regras."""


# ---------------------------------------------------------------------------------------------------------------
# Regras


def publicar_no_site(regras: dict) -> bool:
    return regras["publicacao"]["site"]


def _codigos(lista) -> bool:
    return isinstance(lista, list) and bool(lista) and all(isinstance(c, str) and CODIGO.fullmatch(c) for c in lista)


def _totais(valor) -> bool:
    return isinstance(valor, dict) and all(type(valor.get(c)) is int and valor[c] > 0 for c in ("municipios", "populacao"))


def _nome(metrica: dict, ano: int) -> str | None:
    return metrica["nome"] if "nome" in metrica else (metrica.get("nomes") or {}).get(ano)


def validar(regras: dict) -> None:
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroDeRegras(f"catalogo/sinisa.yaml: {mensagem}")

    exigir(isinstance(regras, dict) and regras.get("versao") == 1, "versão 1")
    publicacao, superficie = regras.get("publicacao"), regras.get("superficie")
    exigir(isinstance(publicacao, dict) and set(publicacao) == {"site"} and type(publicacao["site"]) is bool, "publicacao só aceita site, como true ou false")
    exigir(publicacao["site"] is False, "publicacao.site ainda não pode ser true: faltam as páginas e a publicação isolada")
    exigir(isinstance(superficie, dict) and set(superficie) == {"pasta", "maximo_bytes_por_arquivo"} and PASTA_NO_SITE.fullmatch(str(superficie["pasta"]))
           and type(superficie["maximo_bytes_por_arquivo"]) is int, "superficie só aceita pasta, como dados/sinisa, e maximo_bytes_por_arquivo")
    base = regras.get("base") or {}
    licenca, supressao = base.get("licenca") or {}, base.get("supressao") or {}
    exigir(base.get("id") == BASE and base.get("nome") and base.get("orgao"), f"base precisa de nome, orgao e do id {BASE}")
    exigir(licenca.get("id") and licenca.get("atribuicao"), "base.licenca precisa de id e atribuicao")
    exigir(supressao.get("aplica") is False and str(supressao.get("motivo") or "").strip(), "base.supressao: aplica: false, com o motivo")

    coleta = regras.get("coleta") or {}
    edicoes = coleta.get("edicoes")
    exigir(coleta.get("indice") == SINISA, f"coleta.indice é {SINISA}")
    exigir(isinstance(edicoes, dict) and edicoes and list(edicoes) == list(range(min(edicoes), max(edicoes) + 1)), "coleta.edicoes: anos de referência seguidos, em ordem")
    exigir(all(e.get("edicao") == ano + 1 and str(e.get("pagina")).startswith(SINISA + "/") for ano, e in edicoes.items()),
           "coleta.edicoes: cada ano de referência sai na edição do ano seguinte, com a página dela")
    novos = regras.get("municipios_novos")
    exigir(isinstance(novos, dict) and all(isinstance(c, str) and CODIGO.fullmatch(c) and m.get("nome") and type(m.get("desde")) is int for c, m in novos.items()),
           "municipios_novos: código de 7 dígitos entre aspas, nome e desde")
    sem_valor = regras.get("sem_valor")
    exigir(isinstance(sem_valor, dict) and all(isinstance(t, str) and t.strip() == t != NULO and re.fullmatch("[a-z_]+", str(m)) and m not in (EM_BRANCO, ACIMA)
                                               for t, m in sem_valor.items()), "sem_valor: o texto exato da origem e o motivo")

    modulos, colunas = regras.get("modulos"), []
    exigir(isinstance(modulos, dict) and tuple(modulos) == MODULOS, f"modulos: {', '.join(MODULOS)}")
    for modulo, regra in modulos.items():
        exigir(regra.get("rotulo") and regra.get("lista") in ("todos", "so_quem_entrou"), f"{modulo}: rotulo e lista, todos ou so_quem_entrou")
        respostas = regra.get("respostas")
        exigir(sorted((respostas or {}).values()) == [False, True] if regra["lista"] == "todos" else respostas is None,
               f"{modulo}: respostas, um texto para quem respondeu e outro para quem não, só quando a planilha tem todos")
        exigir(isinstance(regra.get("arquivos"), dict) and list(regra["arquivos"]) == list(edicoes), f"{modulo}: um arquivo para cada ano de coleta.edicoes")
        for ano, arquivo in regra["arquivos"].items():
            onde, url, membros = f"{modulo} em {ano}", str(arquivo.get("url")), arquivo.get("membros")
            exigir(url.startswith(SINISA + "/") and url.endswith((".zip", ".xlsx")), f"{onde}: url de {SINISA}")
            exigir(isinstance(membros, list) and bool(membros) == url.endswith(".zip") and all(str(m).endswith((".zip", ".xlsx")) for m in membros)
                   and [url, *membros][-1].endswith(".xlsx"), f"{onde}: membros, o caminho até o .xlsx dentro do .zip")
            cabecalho, oficial = arquivo.get("cabecalho") or {}, arquivo.get("oficial")
            exigir(set(cabecalho) == {"primeira_linha", "titulo", "codigo", "uf"} | ({"resposta"} if respostas else set()) and type(cabecalho["primeira_linha"]) is int
                   and str(ano) in str(cabecalho["titulo"]), f"{onde}: cabecalho, com a primeira linha, o título com o ano e as colunas de identificação")
            exigir(_totais(oficial) and set(oficial) <= {"municipios", "populacao", "na_planilha", "motivo"}, f"{onde}: oficial, com municipios e populacao do relatório")
            exigir(("na_planilha" in oficial) == ("motivo" in oficial) and ("na_planilha" not in oficial or (_totais(oficial["na_planilha"]) and str(oficial["motivo"]).strip())),
                   f"{onde}: oficial.na_planilha pede os dois totais e o motivo da diferença")
        exigir(isinstance(regra.get("metricas"), dict) and regra["metricas"], f"{modulo}: metricas")
        for m, r in regra["metricas"].items():
            exigir(re.fullmatch(rf"{modulo}(_[a-z]+)+", m) and r.get("rotulo") and re.fullmatch(r"[A-Z]{3}[0-9]{4}", str(r.get("coluna"))), f"{m}: nome, rotulo e coluna")
            exigir(r.get("unidade") in UNIDADES and (r["unidade"] == PERCENTUAL) == m.endswith("_pct"), f"{m}: unidade, uma de {', '.join(UNIDADES)}")
            exigir(("nome" in r) != ("nomes" in r) and all(str(_nome(r, ano) or "").strip() for ano in edicoes), f"{m}: nome da coluna, um só ou um por ano")
            exigir((r["unidade"] == MASSA) == ("maximo" in r) and _positivo(r.get("maximo", 1)), f"{m}: maximo, só no que não é percentual")
            acima = r.get("acima_do_limite", {})
            exigir(isinstance(acima, dict) and set(acima) <= set(edicoes) and all(_codigos(lista) for lista in acima.values()),
                   f"{m}: acima_do_limite, por ano, os códigos de 7 dígitos entre aspas")
        colunas += [r["coluna"] for r in regra["metricas"].values()]
    exigir(len(set(colunas)) == len(colunas), "metricas: coluna repetida")
    exigir([m for m, r in modulos.items() if r.get("populacao")] == ["gestao"], "populacao: só em gestao, que tem a de todos os municípios")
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
# Páginas e arquivos da origem


def _links(pagina: bytes) -> set[str]:
    return {html.unescape(h).strip() for h in re.findall(r'href="([^"]+)"', pagina.decode("utf-8", "replace"))}


def conferir_edicao(menu: bytes, regras: dict) -> None:
    """A última edição do catálogo é a mais nova do menu do SINISA."""
    ultima = max(e["edicao"] for e in regras["coleta"]["edicoes"].values())
    achadas = {int(m[1]) for m in map(EDICAO.search, _links(menu)) if m}
    if ultima not in achadas:
        raise ErroDeContrato(f"{ONDE}: o menu em {regras['coleta']['indice']} não aponta para a edição de {ultima}. Achei {sorted(achadas)}")
    if max(achadas) > ultima:
        raise ErroDeContrato(f"{ONDE}: há edição mais nova que a de {ultima} do catálogo: {max(achadas)}. Meça a nova com docs/medicoes/scripts/medir_sinisa.py e revise "
                             "catalogo/sinisa.yaml (arquivos, cabeçalhos, quem respondeu, totais do relatório e ressalvas).")


def conferir_pagina(pagina: bytes, ano: int, regras: dict) -> str:
    """A página da edição aponta para os arquivos do catálogo. Devolve quando ela foi atualizada: é a única data que a origem dá."""
    endereco, links = regras["coleta"]["edicoes"][ano]["pagina"], _links(pagina)
    sumiram = [r["arquivos"][ano]["url"].rsplit("/", 1)[-1] for r in regras["modulos"].values() if r["arquivos"][ano]["url"] not in links]
    if sumiram:
        raise ErroDeContrato(f"{ONDE}: {endereco} não aponta mais para {sumiram}. A origem trocou o arquivo: confira qual é o novo e revise catalogo/sinisa.yaml")
    achada = ATUALIZADA.search(pagina.decode("utf-8", "replace"))
    if achada is None:
        raise ErroDeContrato(f"{ONDE}: {endereco} sem a data de atualização")
    try:
        quando = datetime.strptime(achada[1], "%d/%m/%Y %Hh%M").replace(tzinfo=BRASILIA)
    except ValueError:
        raise ErroDeContrato(f"{ONDE}: {endereco} com data de atualização que não existe") from None
    return quando.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def abrir(corpo: bytes, membros: list[str], onde: str) -> bytes:
    """O .xlsx, seguindo os .zip de `membros`. O nome é um padrão, porque os acentos vêm trocados na lista do .zip."""
    try:
        for padrao in membros:
            with zipfile.ZipFile(io.BytesIO(corpo)) as z:
                achados = [m for m in z.infolist() if fnmatch.fnmatchcase(m.filename.replace("\\", "/").rsplit("/", 1)[-1], padrao)]
                if len(achados) != 1:
                    raise ErroDeContrato(f"{onde}: esperava um {padrao} no .zip, achei {len(achados)}")
                if achados[0].file_size > MAX_ARQUIVO:
                    raise ErroDeContrato(f"{onde}: {padrao} com {achados[0].file_size} bytes, acima do limite")
                corpo = z.read(achados[0])
        with zipfile.ZipFile(io.BytesIO(corpo)) as z:
            maior = max((m.file_size for m in z.infolist()), default=0)
    except ErroDeContrato:
        raise
    except (*ILEGIVEL, ValueError) as erro:
        raise ErroDeContrato(f"{onde}: o arquivo da origem não abre ({type(erro).__name__})") from None
    if maior > MAX_XML:
        raise ErroDeContrato(f"{onde}: folha com {maior} bytes, acima do limite")
    return corpo


# ---------------------------------------------------------------------------------------------------------------
# Contrato da planilha


def _limpo(valor) -> str:
    return " ".join(str(valor).split()) if valor is not None else ""


class _Cabecalho:
    """As linhas acima do primeiro município. A coluna é achada pelo texto, em qualquer dessas linhas, porque a ordem muda entre edições."""

    def __init__(self, onde: str):
        self.onde, self.linhas = onde, []

    def coluna(self, texto: str) -> int:
        achadas = {i for linha in self.linhas for i, celula in enumerate(linha) if celula in (texto, texto + "*")}
        if len(achadas) != 1:
            raise ErroDeContrato(f"{self.onde}: esperava a coluna {texto!r} uma vez no cabeçalho, achei {len(achadas)}")
        return achadas.pop()

    def exigir(self, posicao: int, texto: str, o_que: str) -> None:
        if texto.casefold() not in {linha[posicao].casefold() for linha in self.linhas if posicao < len(linha)}:
            raise ErroDeContrato(f"{self.onde}: mudou {o_que}: esperava {texto!r}")

    def posicoes(self, regra: dict, ano: int) -> dict[str, int]:
        nomes = regra["arquivos"][ano]["cabecalho"]
        if nomes["titulo"] not in {celula for linha in self.linhas for celula in linha}:
            raise ErroDeContrato(f"{self.onde}: o título {nomes['titulo']!r} não está no cabeçalho")
        saida = {c: self.coluna(nomes[c]) for c in ("codigo", "uf", "resposta") if c in nomes}
        if "populacao" in regra:
            saida["populacao"] = self.coluna(regra["populacao"])
        for metrica, r in regra["metricas"].items():
            saida[metrica] = self.coluna(r["coluna"])
            self.exigir(saida[metrica], _nome(r, ano), f"o nome da coluna {r['coluna']}")
            self.exigir(saida[metrica], UNIDADES[r["unidade"]], f"a unidade da coluna {r['coluna']}")
        return saida


def _valor(celula, regra: dict, sem_valor: dict[str, str]) -> tuple[float | bool | None, str | None, str | None]:
    """(valor, motivo de não ter valor, problema) da célula de quem respondeu. O problema nunca repete o texto da célula."""
    texto = celula.strip() if isinstance(celula, str) else None
    if celula is None or texto == "":
        return None, EM_BRANCO, None
    if texto in sem_valor:
        return None, sem_valor[texto], None
    if regra["unidade"] == SIM_NAO:
        if texto is None:
            return None, None, "com valor que não é sim nem não"
        return ({"Sim": True, "Não": False}[texto], None, None) if texto in ("Sim", "Não") else (None, None, "com texto que o catálogo não conhece")
    if texto is not None:
        if not NUMERO_PT.fullmatch(texto):
            return None, None, "com texto que o catálogo não conhece"
        celula = float(texto.replace(".", "").replace(",", "."))
    if isinstance(celula, bool) or not math.isfinite(celula):
        return None, None, "com valor que não é número"
    if round(celula, CASAS) != celula:
        return None, None, f"com mais de {CASAS} casas decimais"
    return float(celula), None, None


def ler(planilha: bytes, modulo: str, ano: int, regras: dict, municipios: dict[str, str]) -> dict:
    """{linhas: {código: {respondeu, valores, motivos}}, acima: {métrica: [códigos]}, populacao: {código: moradores}}, depois do contrato."""
    regra, onde = regras["modulos"][modulo], f"{ONDE}, {modulo} em {ano}"
    primeira, respostas = regra["arquivos"][ano]["cabecalho"]["primeira_linha"], regra.get("respostas")
    cabecalho, posicoes = _Cabecalho(onde), {}
    problemas, saida, populacao, acima = _Problemas(), {}, {}, collections.defaultdict(list)

    def colunas(numero: int) -> set[int] | None:
        """No cabeçalho, tudo. No primeiro município ele já foi lido inteiro, e dali em diante só entram as colunas do catálogo."""
        if numero < primeira:
            return None
        if not posicoes:
            posicoes.update(cabecalho.posicoes(regra, ano))
        return set(posicoes.values())

    try:
        for numero, valores in xlsx.linhas(io.BytesIO(planilha), nome=onde, colunas=colunas):
            if numero < primeira:
                if any(CODIGO.fullmatch(_limpo(v)) for v in valores[:3]):
                    raise ErroDeContrato(f"{onde}: há dado antes da linha {primeira}, que é a primeira do catálogo: na linha {numero}")
                cabecalho.linhas.append([_limpo(v) for v in valores])
                continue
            celula = {nome: valores[i] if i < len(valores) else None for nome, i in posicoes.items()}
            if all(v in (None, "") for v in celula.values()):
                continue
            codigo = str(celula["codigo"]) if type(celula["codigo"]) in (int, str) else ""
            if codigo not in municipios:
                problemas("município fora da DTB", f"linha {numero}" + (f": {codigo}" if CODIGO.fullmatch(codigo) else ""))
                continue
            lugar = f"linha {numero}, {codigo}"
            if codigo in saida:
                problemas("município repetido", lugar)
                continue
            if celula["uf"] != municipios[codigo]:
                problemas("UF diferente da DTB", lugar)
            respondeu = True if respostas is None else respostas.get(celula["resposta"]) if isinstance(celula["resposta"], str) else None
            if respondeu is None:
                problemas("resposta que o catálogo não conhece", lugar)
            if "populacao" in posicoes:
                if type(celula["populacao"]) is int and celula["populacao"] > 0:
                    populacao[codigo] = celula["populacao"]
                else:
                    problemas("população que não é inteiro positivo", lugar)
            linha = saida[codigo] = {"respondeu": bool(respondeu), "valores": {}, "motivos": {}}
            for metrica, r in regra["metricas"].items():
                if not respondeu:
                    if respondeu is False and celula[metrica] != NULO:
                        problemas(f"{r['coluna']} com valor em quem não respondeu", lugar)
                    continue
                valor, motivo, problema = _valor(celula[metrica], r, regras["sem_valor"])
                if problema:
                    problemas(f"{r['coluna']} {problema}", lugar)
                elif motivo is None and r["unidade"] != SIM_NAO and not 0 <= valor <= r.get("maximo", 100):
                    if valor > 0 and codigo in r.get("acima_do_limite", {}).get(ano, []):
                        acima[metrica].append(codigo)
                        valor, motivo = None, ACIMA
                    else:
                        problemas(f"{r['coluna']} fora de 0 a {r.get('maximo', 100)}", f"{lugar}: {valor}")
                if valor is not None:
                    linha["valores"][metrica] = valor
                elif motivo:
                    linha["motivos"][metrica] = motivo
    except ErroDeContrato:
        raise
    except xlsx.ErroDePlanilha as erro:
        raise ErroDeContrato(f"{onde}: {erro}") from None
    except (*ILEGIVEL, ET.ParseError, ValueError, IndexError, KeyError) as erro:
        # Sem a mensagem do erro: ela pode trazer o conteúdo de uma célula.
        raise ErroDeContrato(f"{onde}: a planilha não pôde ser lida ({type(erro).__name__})") from None
    problemas.levantar(onde)
    _conferir_presenca(set(saida), modulo, ano, regras, municipios)
    for metrica, r in regra["metricas"].items():
        declarados = sorted(r.get("acima_do_limite", {}).get(ano, []))
        if sorted(acima[metrica]) != declarados:
            raise ErroDeContrato(f"{onde}: {metrica}.acima_do_limite tem {declarados}, e a planilha, {sorted(acima[metrica])}. A origem corrigiu o valor: revise catalogo/sinisa.yaml")
    return {"linhas": saida, "acima": {m: sorted(c) for m, c in acima.items() if c}, "populacao": populacao}


def _existe(codigo: str, ano: int, regras: dict) -> bool:
    return codigo not in regras["municipios_novos"] or ano >= regras["municipios_novos"][codigo]["desde"]


def _conferir_presenca(presentes: set[str], modulo: str, ano: int, regras: dict, municipios: dict[str, str]) -> None:
    problemas = _Problemas()
    for codigo in sorted(presentes):
        if not _existe(codigo, ano, regras):
            problemas("município com linha antes de existir", codigo)
    if regras["modulos"][modulo]["lista"] == "todos":
        for codigo in sorted(set(municipios) - presentes):
            if _existe(codigo, ano, regras):
                problemas("município da DTB sem linha", codigo)
    problemas.levantar(f"{ONDE}, {modulo} em {ano}")


# ---------------------------------------------------------------------------------------------------------------
# Totais e arquivos


def situacao(codigo: str, ano: int, lido: dict, regras: dict) -> str:
    if not _existe(codigo, ano, regras):
        return ANTES
    if codigo not in lido["linhas"]:
        return FORA
    return RESPONDENTE if lido["linhas"][codigo]["respondeu"] else NAO_RESPONDEU


def resumir_modulo(modulo: str, ano: int, lido: dict, populacao: dict[str, int], regras: dict, municipios: dict[str, str]) -> dict:
    """Situações, UFs e métricas de um módulo num ano, com os totais conferidos com os do relatório oficial."""
    regra, onde = regras["modulos"][modulo], f"{ONDE}, {modulo} em {ano}"
    existentes = [c for c in municipios if _existe(c, ano, regras)]
    situacoes = collections.Counter(situacao(c, ano, lido, regras) for c in municipios)
    responderam = [c for c, l in lido["linhas"].items() if l["respondeu"]]
    moradores = sum(populacao[c] for c in responderam)
    oficial = regra["arquivos"][ano]["oficial"]
    esperado = oficial.get("na_planilha", oficial)
    if len(responderam) != esperado["municipios"]:
        raise ErroDeContrato(f"{onde}: {len(responderam)} municípios que responderam, e o catálogo, pelo relatório oficial, espera {esperado['municipios']}. A origem pode ter "
                             "retificado a planilha: meça de novo e revise catalogo/sinisa.yaml")
    if moradores != esperado["populacao"]:
        raise ErroDeContrato(f"{onde}: {moradores} moradores dos municípios que responderam, e o catálogo, pelo relatório oficial, espera {esperado['populacao']}")
    ufs = {uf: {"municipios": 0, "responderam": 0} for uf in sorted({municipios[c] for c in existentes})}
    for codigo in existentes:
        ufs[municipios[codigo]]["municipios"] += 1
    for codigo in responderam:
        ufs[municipios[codigo]]["responderam"] += 1
    metricas = {}
    for metrica, r in regra["metricas"].items():
        valores = [l["valores"][metrica] for l in lido["linhas"].values() if metrica in l["valores"]]
        motivos = collections.Counter(l["motivos"][metrica] for l in lido["linhas"].values() if metrica in l["motivos"])
        contagem = {"sim": sum(valores), "nao": len(valores) - sum(valores)} if r["unidade"] == SIM_NAO else {"zeros": valores.count(0)}
        metricas[metrica] = {"com_valor": len(valores)} | contagem | {"sem_valor": dict(sorted(motivos.items()))}
        if metrica in lido["acima"]:
            metricas[metrica][ACIMA] = lido["acima"][metrica]
    relatorio = {"municipios": oficial["municipios"], "populacao": oficial["populacao"], "diferenca_municipios": oficial["municipios"] - len(responderam)}
    return {"situacoes": {s: situacoes[s] for s in SITUACOES}, "populacao": moradores, "populacao_pct": round(moradores / sum(populacao.values()) * 100, 2),
            "relatorio": relatorio | ({"motivo": oficial["motivo"]} if "motivo" in oficial else {}), "ufs": ufs, "metricas": metricas}


def tabela(lidos: dict[tuple[int, str], dict], regras: dict, municipios: dict[str, str]) -> pa.Table:
    """Uma linha por município e ano, com a situação em cada módulo ao lado dos indicadores dele."""
    chaves = [(codigo, ano) for codigo in sorted(municipios) for ano in regras["coleta"]["edicoes"]]
    colunas = {"codigo": pa.array([c for c, _ in chaves], pa.string()), "ano": pa.array([a for _, a in chaves], pa.int16())}
    for modulo, regra in regras["modulos"].items():
        colunas[f"{modulo}_situacao"] = pa.array([situacao(c, a, lidos[a, modulo], regras) for c, a in chaves], pa.string())
        for metrica, r in regra["metricas"].items():
            valores = [lidos[a, modulo]["linhas"].get(c, {"valores": {}})["valores"].get(metrica) for c, a in chaves]
            colunas[metrica] = pa.array(valores, pa.bool_() if r["unidade"] == SIM_NAO else pa.float64())
    return pa.table(colunas)


def gravar(dados: pa.Table, resumo: dict, saida: Path, regras: dict) -> dict:
    """sinisa.parquet e, por último, sinisa.json com o SHA-256 dele: sem o sinisa.json, a pasta não vale. Devolve o resumo."""
    limite, destino = regras["superficie"]["maximo_bytes_por_arquivo"], pa.BufferOutputStream()
    # Sem compressão, como os outros arquivos: o host comprime em gzip, e o leitor do navegador dispensa descompressor.
    pq.write_table(dados, destino, compression="NONE")
    bruto = destino.getvalue().to_pybytes()
    if len(bruto) > limite:
        raise ErroDeContrato(f"{ONDE}: {PARQUET} com {len(bruto)} bytes, acima do limite de {limite}")
    saida.mkdir(parents=True, exist_ok=True)
    (saida / RESUMO).unlink(missing_ok=True)
    parcial = saida / (PARQUET + ".part")
    parcial.write_bytes(bruto)
    os.replace(parcial, saida / PARQUET)
    resumo = resumo | {"arquivos": {PARQUET: {"linhas": dados.num_rows, "bytes": len(bruto), "sha256": rede.sha256(bruto)}}}
    _gravar_json(saida / RESUMO, resumo)
    return resumo


def coletar(municipios: dict[str, str], saida: Path, regras: dict | None = None, pedir=None, agora: datetime | None = None) -> dict:
    regras, pedir = regras or carregar_regras(), pedir or rede.pedir
    coleta, coletado_em = regras["coleta"], (agora or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conferir_edicao(ibge_ftp.baixar(coleta["indice"], pedir, ONDE).corpo, regras)
    lidos, anos = {}, {}
    for ano, edicao in coleta["edicoes"].items():
        atualizada, fontes = conferir_pagina(ibge_ftp.baixar(edicao["pagina"], pedir, ONDE).corpo, ano, regras), {}
        for modulo, regra in regras["modulos"].items():
            arquivo = regra["arquivos"][ano]
            corpo = ibge_ftp.baixar(arquivo["url"], pedir, ONDE).corpo
            fontes[modulo] = {"url": arquivo["url"], "bytes": len(corpo), "sha256": rede.sha256(corpo)}
            lidos[ano, modulo] = ler(abrir(corpo, arquivo["membros"], f"{ONDE}, {modulo} em {ano}"), modulo, ano, regras, municipios)
        populacao = lidos[ano, "gestao"]["populacao"]
        anos[str(ano)] = {
            "edicao": edicao["edicao"], "pagina": edicao["pagina"], "pagina_atualizada_em": atualizada,
            "municipios": sum(_existe(c, ano, regras) for c in municipios),
            "modulos": {m: {"fonte": fontes[m]} | resumir_modulo(m, ano, lidos[ano, m], populacao, regras, municipios) for m in regras["modulos"]}}
    base = regras["base"]
    resumo = {
        "coletado_em": coletado_em, "catalogo": "catalogo/sinisa.yaml", "publicacao": regras["publicacao"],
        "base": {c: base[c] for c in ("id", "nome", "orgao", "licenca")}, "supressao": base["supressao"],
        "modulos": {m: r["rotulo"] for m, r in regras["modulos"].items()},
        "metricas": {nome: {"modulo": m} | {c: r[c] for c in ("rotulo", "unidade", "coluna")} for m, regra in regras["modulos"].items() for nome, r in regra["metricas"].items()},
        "municipios_novos": regras["municipios_novos"], "ressalvas": regras["ressalvas"], "anos": anos}
    return gravar(tabela(lidos, regras, municipios), resumo, Path(saida), regras)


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
    parser = argparse.ArgumentParser(prog="python -m pipeline.sinisa")
    sub = parser.add_subparsers(dest="comando", required=True)
    p = sub.add_parser("coletar")
    p.add_argument("--municipios", type=Path, required=True, help="ibge.json de `python -m pipeline coletar`: a lista de municípios da DTB")
    p.add_argument("--saida", type=Path, required=True)
    p = sub.add_parser("alcance", help="que rotas oficiais respondem a esta máquina")
    p.add_argument("--saida", type=Path, required=True)
    sub.add_parser("publicacao", help="publicar=false, para $GITHUB_OUTPUT")
    args = parser.parse_args(argv)
    if args.comando == "publicacao":
        try:
            print(f"publicar={'true' if publicar_no_site(carregar_regras()) else 'false'}")
        except ErroDeRegras as erro:
            print(f"::error title=SINISA, publicação::{erro}", file=sys.stderr)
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
        resumo = coletar(ler_municipios(args.municipios), args.saida, carregar_regras())
    except (ErroDeContrato, ErroDeRegras, rede.ErroDeRede) as erro:
        print(f"::error title=SINISA, {type(erro).__name__}::{erro}")
        return 1
    for ano, item in resumo["anos"].items():
        for modulo, m in item["modulos"].items():
            s = m["situacoes"]
            print(f"{ano}, {modulo}: {s[RESPONDENTE]} de {item['municipios']} responderam, {s[NAO_RESPONDEU]} não, {s[FORA]} fora da planilha; "
                  f"{m['populacao_pct']}% da população")
    arquivo = resumo["arquivos"][PARQUET]
    print(f"{PARQUET}: {arquivo['linhas']} linhas, {arquivo['bytes']} bytes, em {args.saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
