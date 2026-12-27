"""Segurança pública (SINESP VDE, Ministério da Justiça) por município: vítimas de 2021 a 2025, somadas, e mandados de prisão cumpridos por
ano. Coleta, contrato, supressão, teste de dedução e os arquivos agregados. Fora do site: o catálogo ainda não aceita publicar.

    python -m pipeline.sinesp coletar --municipios build/coleta/ibge.json --saida build/sinesp
        Baixa de www.gov.br as cinco planilhas anuais de catalogo/sinesp.yaml (124 MB), confere tudo, liga cada nome ao código do IBGE, oculta
        as contagens pequenas e ataca o resultado com os dois motores. Grava vitimas.parquet, mandados.parquet e sinesp.json. Se algo não
        passa, nada é gravado. **Precisa de requirements-sih.txt**: a supressão usa numpy e pandas, e a programação linear, scipy. Não há
        cache: a origem não manda Last-Modified nem ETag, e as planilhas ficam só na memória do comando. Com --no-ar PASTA, a saída
        anterior deste comando, a candidata também passa pelo ataque às duas versões juntas (sinesp_versoes.py).

    python -m pipeline.sinesp alcance --saida build/medicao/alcance.json
        Um pedido pequeno a cada rota oficial, para saber quais respondem a esta máquina. Nunca termina com erro.

    python -m pipeline.sinesp publicacao
        publicar=false: o catálogo ainda não aceita outra coisa. A saída vai para $GITHUB_OUTPUT, e por isso os erros saem em stderr. Este e
        o alcance só usam requirements.txt.

As regras estão em catalogo/sinesp.yaml e saíram da medição da fonte real (docs/medicoes/scripts/medir_sinesp.py).

**O que nunca se soma.** Vítima com ocorrência, um evento com outro, e a contagem do estado com a da Polícia Rodoviária Federal, que podem
trazer a mesma morte. As únicas somas são de meses, de anos do período fixo e de linhas do mesmo município e evento.

**Município.** A planilha só traz UF e nome. O nome, sem acento, espaço nem pontuação, precisa ser o da DTB na mesma UF, ou um dos que
`nomes_diferentes` declara. Não há correspondência aproximada: nome desconhecido, ambíguo ou que caia num código já usado reprova.

**Sem município.** O que o estado informou sem dizer o município entra na supressão como uma célula a mais da UF, porque o total da UF
menos os municípios a entregaria. Ela sai em sinesp.json, com a mesma regra, e em nenhuma linha das tabelas. No Distrito Federal, é de
Brasília, o único município.

**Contrato.** A coleta reprova quando:
- a página do ministério deixa de apontar para uma planilha, ou aponta para um ano que o catálogo não conhece;
- o arquivo não abre, ou o cabeçalho, um evento, uma abrangência ou a data de referência não são os do catálogo;
- há número na coluna errada (vítima em `total`, ocorrência em `total_vitima`), que não é contagem, ou menor que a soma dos sexos;
- um nome não é achado, ou falta município, mês ou evento, ou uma linha se repete onde o catálogo não prevê;
- uma UF inteira ficou em branco por mais meses do que o catálogo aceita, ou municípios demais ficaram sem número de mandados;
- o total do país se afasta demais do que outra publicação oficial traz.

**Mensagens.** Elas dizem a linha, o município e a coluna, nunca a contagem que estava lá.

**Supressão.** Primária (1 a k-1), complementar e reforço, até os dois motores darem zero, e o ataque que recomeça do arquivo pronto: são os
de sim_sinasc.py, com o total de cada UF e o do Brasil supostos conhecidos. Zero é público, e célula oculta vale ao menos 1.

**Entre versões.** Sem --no-ar, só a candidata é atacada, e nada diz que ela foi comparada com outra. Quem publicar uma segunda versão
precisa entregar a primeira aqui.
"""
from __future__ import annotations

import argparse
import collections
import contextlib
import copy
import io
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from fractions import Fraction
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import yaml

from . import dtb, ibge_ftp, rede, sim_sinasc, xlsx
from .contrato import ErroDeContrato
from .inep import ILEGIVEL, _Problemas
from .pib import PASTA_NO_SITE, _gravar_json
from .sim_sinasc import ErroDeDeducao
from .tse import ler_municipios, normalizar

CATALOGO = Path(__file__).resolve().parent.parent / "catalogo" / "sinesp.yaml"
ESTATISTICA = "https://www.gov.br/mj/pt-br/assuntos/sua-seguranca/seguranca-publica/estatistica"
BASE, ONDE, RESUMO = "mjsp_sinesp_vde", "SINESP", "sinesp.json"
VITIMAS, MANDADOS = "vitimas", "mandados"
MOTORES = ["intervalos", "programacao_linear"]
# O que o evento conta: a coluna onde o número vem.
CONTA = {"vitimas": "total_vitima", "ocorrencias": "total", "peso": "total_peso"}
SEXO = ("feminino", "masculino", "nao_informado")
DETALHE = ("agente", "arma", "faixa_etaria")
CODIGO = re.compile(r"[0-9]{7}")
SIGLAS_UF = {sigla: codigo for codigo, (sigla, _) in dtb.UFS.items()}
MAX_ARQUIVO, MAX_XML = 80_000_000, 800_000_000              # medido: 27 MB a maior planilha e 355 MB a maior folha
MAX_DESVIO_PCT = 5                                           # o máximo que coleta.desvio_maximo_do_oficial_pct pode aceitar
UM_KB = {"Range": "bytes=0-1023"}
ROTAS = {
    "pagina": (ESTATISTICA + "/dados-nacionais-1/base-de-dados-e-notas-metodologicas-dos-gestores-estaduais-sinesp-vde-2022-e-2023", None),
    "planilha": (ESTATISTICA + "/download/dnsp-base-de-dados/bancovde-2025.xlsx/@@download/file", UM_KB),
    "mapa": (ESTATISTICA + "/download/mapa-de-seguranca-publica-2026.pdf", UM_KB),
}


class ErroDeRegras(ValueError):
    """catalogo/sinesp.yaml contradiz as próprias regras."""


# ---------------------------------------------------------------------------------------------------------------
# Regras


def publicar_no_site(regras: dict) -> bool:
    return regras["publicacao"]["site"]


def _codigo(valor) -> bool:
    return isinstance(valor, str) and CODIGO.fullmatch(valor) is not None


def _texto(valor) -> bool:
    return isinstance(valor, str) and bool(valor.strip())


def validar(regras: dict) -> None:
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroDeRegras(f"catalogo/sinesp.yaml: {mensagem}")

    exigir(isinstance(regras, dict) and regras.get("versao") == 1, "versão 1")
    publicacao, superficie = regras.get("publicacao"), regras.get("superficie")
    exigir(isinstance(publicacao, dict) and set(publicacao) == {"site"} and type(publicacao["site"]) is bool, "publicacao só aceita site, como true ou false")
    exigir(publicacao["site"] is False, "publicacao.site ainda não pode ser true: faltam as páginas, a publicação isolada e a licença")
    exigir(isinstance(superficie, dict) and set(superficie) == {"pasta", "maximo_bytes_por_arquivo"} and PASTA_NO_SITE.fullmatch(str(superficie["pasta"]))
           and type(superficie["maximo_bytes_por_arquivo"]) is int, "superficie só aceita pasta, como dados/sinesp, e maximo_bytes_por_arquivo")
    base = regras.get("base") or {}
    licenca = base.get("licenca") or {}
    exigir(base.get("id") == BASE and base.get("nome") and base.get("orgao"), f"base precisa de nome, orgao e do id {BASE}")
    exigir(licenca.get("id") and licenca.get("atribuicao"), "base.licenca precisa de id e atribuicao")

    sup = regras.get("supressao") or {}
    exigir(sup.get("aplica") is True, "supressao.aplica é true: são contagens de vítimas e de pessoas presas")
    exigir(type(sup.get("k")) is int and sup["k"] >= 5, "supressao.k é um inteiro de 5 para cima")
    exigir(sup.get("motivo_por_celula") is False, "supressao.motivo_por_celula é false: o motivo entrega a contagem")
    exigir(sup.get("motores") == MOTORES, f"supressao.motores é {MOTORES}: os dois precisam dar zero")
    exigir(type(sup.get("reforco_max_rodadas")) is int and sup["reforco_max_rodadas"] >= 0, "supressao.reforco_max_rodadas")
    exigir(sup.get("margens_supostas_conhecidas") == ["uf", "brasil"], "supressao.margens_supostas_conhecidas são uf e brasil")
    criterio = sup.get("criterio_publicacao") or {}
    exigir(all(type(criterio.get(c)) in (int, float) and 0 <= criterio[c] <= 100 for c in ("valor_oculto_pct_max", "celulas_ocultas_pct_max")),
           "supressao.criterio_publicacao com valor_oculto_pct_max e celulas_ocultas_pct_max, de 0 a 100")
    exigir(all(isinstance(r, dict) and r.get("entra") is False and _texto(r.get("motivo")) for r in (sup.get("recortes_medidos") or {"": None}).values()),
           "supressao.recortes_medidos: cada um com entra: false e o motivo")

    versoes = regras.get("versoes")
    exigir(isinstance(versoes, dict) and set(versoes) == {"ataque_conjunto_obrigatorio", "herdar_ocultas", "nao_demonstrado"} and versoes["ataque_conjunto_obrigatorio"] is True
           and versoes["herdar_ocultas"] is True and isinstance(versoes["nao_demonstrado"], list) and versoes["nao_demonstrado"] and all(map(_texto, versoes["nao_demonstrado"])),
           "versoes: ataque_conjunto_obrigatorio e herdar_ocultas são true, porque duas versões entregam a diferença, e nao_demonstrado diz o que o ataque não alcança")

    coleta = regras.get("coleta") or {}
    exigir(str(coleta.get("pagina")).startswith(ESTATISTICA + "/") and str(coleta.get("planilha")).startswith(ESTATISTICA + "/") and "{ano}" in coleta["planilha"],
           f"coleta: pagina e planilha, com {{ano}}, em {ESTATISTICA}")
    anos = coleta.get("anos")
    exigir(isinstance(anos, list) and anos and all(type(a) is int for a in anos) and anos == list(range(anos[0], anos[-1] + 1)) and coleta.get("ano_aberto") == anos[-1] + 1,
           "coleta.anos seguidos, e ano_aberto logo depois do último")
    colunas = coleta.get("colunas")
    exigir(isinstance(colunas, list) and len(set(colunas)) == len(colunas) and {"uf", "municipio", "evento", "data_referencia", "abrangencia", *CONTA.values(), *SEXO, *DETALHE} == set(colunas),
           "coleta.colunas: o cabeçalho inteiro da planilha")
    exigir(isinstance(coleta.get("abrangencias"), list) and coleta["abrangencias"] and _texto(coleta.get("sem_municipio")), "coleta: abrangencias e sem_municipio")
    unico = coleta.get("municipio_unico")
    exigir(isinstance(unico, dict) and all(uf in SIGLAS_UF and _codigo(c) and c[:2] == SIGLAS_UF[uf] for uf, c in unico.items()), "coleta.municipio_unico: UF e código de 7 dígitos entre aspas")
    exigir(all(type(coleta.get(c)) is int and coleta[c] >= 0 for c in ("maximo_meses_da_uf_em_branco", "maximo_municipios_com_mes_sem_dado"))
           and type(coleta.get("desvio_maximo_do_oficial_pct")) in (int, float) and 0 <= coleta["desvio_maximo_do_oficial_pct"] <= MAX_DESVIO_PCT,
           f"coleta: maximo_meses_da_uf_em_branco, maximo_municipios_com_mes_sem_dado e desvio_maximo_do_oficial_pct, de 0 a {MAX_DESVIO_PCT}")

    nomes, fora = regras.get("nomes_diferentes"), regras.get("fora_da_origem")
    exigir(isinstance(nomes, dict) and all(_codigo(c) and _texto(n.get("sinesp")) and _texto(n.get("ibge")) and normalizar(n["sinesp"]) != normalizar(n["ibge"]) for c, n in nomes.items()),
           "nomes_diferentes: código de 7 dígitos entre aspas, e dois nomes que diferem de fato")
    exigir(len({(c[:2], normalizar(n["sinesp"])) for c, n in nomes.items()}) == len(nomes), "nomes_diferentes: o mesmo nome do SINESP em dois municípios da UF")
    exigir(isinstance(fora, dict) and all(_codigo(c) and _texto(m) for c, m in fora.items()) and not set(fora) & set(nomes), "fora_da_origem: código de 7 dígitos entre aspas e o motivo")

    eventos, tabelas, indicadores = regras.get("eventos"), regras.get("tabelas"), regras.get("indicadores")
    exigir(isinstance(eventos, dict) and eventos and all(isinstance(e, dict) and e.get("conta") in CONTA and e.get("lugar") in ("municipio", "uf") for e in eventos.values()),
           f"eventos: conta, uma de {', '.join(CONTA)}, e lugar, municipio ou uf")
    exigir(isinstance(coleta.get("linhas_somadas"), list) and set(coleta["linhas_somadas"]) <= set(eventos), "coleta.linhas_somadas: só nomes de eventos")
    exigir(isinstance(tabelas, dict) and tuple(tabelas) == (VITIMAS, MANDADOS), f"tabelas são {VITIMAS} e {MANDADOS}")
    for nome, conta, chave in ((VITIMAS, "vitimas", ["codigo"]), (MANDADOS, "ocorrencias", ["codigo", "ano"])):
        t = tabelas[nome]
        exigir(t.get("arquivo") == f"{nome}.parquet" and t.get("conta") == conta and t.get("chave") == chave and t.get("rotulo"), f"{nome}: arquivo {nome}.parquet, conta {conta}, chave {chave} e rotulo")
    exigir(isinstance(indicadores, dict) and {i.get("tabela") for i in indicadores.values()} == set(tabelas), "indicadores: ao menos um em cada tabela")
    for nome, i in indicadores.items():
        evento, oficial = eventos.get(i.get("evento")) or {}, i.get("oficial") or {}
        exigir(re.fullmatch("[a-z_]+", nome) and i.get("rotulo") and i.get("unidade") and evento.get("lugar") == "municipio" and i.get("abrangencia") in coleta["abrangencias"],
               f"{nome}: rotulo, unidade, e um evento que venha por município, com a abrangencia")
        exigir(evento["conta"] == tabelas[i["tabela"]]["conta"], f"{nome}: vítimas e ocorrências ficam em tabelas separadas")
        exigir(_texto(oficial.get("fonte")) and isinstance(oficial.get("brasil"), dict) and oficial["brasil"] and all(a in anos and type(n) is int and n > 0 for a, n in oficial["brasil"].items()),
               f"{nome}: oficial, com a fonte e o total do país em ao menos um dos anos")
    exigir(len({(i["evento"], i["abrangencia"]) for i in indicadores.values()}) == len(indicadores), "indicadores: evento e abrangência repetidos")
    exigir(sum(i["tabela"] == MANDADOS for i in indicadores.values()) == 1, f"{MANDADOS}: um indicador só")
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


class Correspondencia:
    """De (UF, nome da planilha) para o código do IBGE. Só há dois jeitos de achar: o nome da DTB ou uma exceção do catálogo."""

    def __init__(self, municipios: dict[str, tuple[str, str]], regras: dict):
        problemas, self.codigos, self.excecoes = _Problemas(), {}, set()
        fora, nomes = regras["fora_da_origem"], regras["nomes_diferentes"]
        self.esperados = set(municipios) - set(fora)
        self.fora = {}
        for codigo, (uf, nome) in sorted(municipios.items()):
            if codigo in nomes and normalizar(nomes[codigo]["ibge"]) != normalizar(nome):
                problemas("nomes_diferentes não tem mais o nome da DTB", f"{codigo}, {nome}")
            declarado = nomes[codigo]["sinesp"] if codigo in nomes else nome
            chave, onde = (uf, normalizar(declarado)), self.fora if codigo in fora else self.codigos
            if chave in self.codigos or chave in self.fora:
                problemas("dois municípios com o mesmo nome na mesma UF", f"{declarado}, {uf}")
            onde[chave] = codigo
            if codigo in nomes:
                self.excecoes.add(chave)
        for codigo in sorted((set(nomes) | set(fora)) - set(municipios)):
            problemas("código do catálogo fora da DTB", codigo)
        problemas.levantar(f"{ONDE}: a lista de municípios")

    def achar(self, uf: str, nome: str) -> str | None:
        return self.codigos.get((uf, normalizar(nome)))


# ---------------------------------------------------------------------------------------------------------------
# Página e planilha


def conferir_pagina(pagina: bytes, regras: dict) -> None:
    """A página aponta para as planilhas do catálogo, e para nenhuma de um ano que ele não conhece."""
    coleta = regras["coleta"]
    achados = {int(a) for a in re.findall(r"bancovde-(20[0-9]{2})\.xlsx", pagina.decode("utf-8", "replace"))}
    if falta := sorted(set(coleta["anos"]) - achados):
        raise ErroDeContrato(f"{ONDE}: {coleta['pagina']} não aponta mais para a planilha de {falta}")
    if max(achados) > coleta["ano_aberto"]:
        raise ErroDeContrato(f"{ONDE}: há planilha de {max(achados)}, e {coleta['ano_aberto']} já fechou. Meça com docs/medicoes/scripts/medir_sinesp.py e revise catalogo/sinesp.yaml, sem "
                             "deslizar o período das vítimas: ele é fixo")


def abrir(corpo: bytes, onde: str) -> str:
    """Quando a planilha foi gerada, a única data que a origem dá, depois de conferir que ela abre e cabe na memória."""
    try:
        if len(corpo) > MAX_ARQUIVO:
            raise ErroDeContrato(f"{onde}: planilha com {len(corpo)} bytes, acima do limite")
        with zipfile.ZipFile(io.BytesIO(corpo)) as z:
            if (maior := max((m.file_size for m in z.infolist()), default=0)) > MAX_XML:
                raise ErroDeContrato(f"{onde}: folha com {maior} bytes, acima do limite")
            achada = re.search(rb"<dcterms:created[^>]*>([^<]*)<", z.read("docProps/core.xml"))
    except ErroDeContrato:
        raise
    except (*ILEGIVEL, KeyError, ValueError) as erro:
        raise ErroDeContrato(f"{onde}: a planilha não abre ({type(erro).__name__})") from None
    try:
        # O formato aceita fração de segundo e fuso. Sem fuso, não se sabe que hora é.
        gerada = datetime.fromisoformat(achada[1].decode().strip())
        if gerada.tzinfo is None:
            raise ValueError
    except (TypeError, ValueError):
        raise ErroDeContrato(f"{onde}: planilha sem a data em que foi gerada, ou com data que não se lê") from None
    return gerada.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _contagem(valor) -> int | None:
    """Inteiro sem sinal, ou None quando não é contagem."""
    if type(valor) is float and valor.is_integer():
        valor = int(valor)
    return valor if type(valor) is int and valor >= 0 else None


@dataclass
class Lido:
    """Um indicador num ano, com os valores verdadeiros: não sai do pipeline. O código da UF com 00000 é o que veio sem município."""
    contagem: collections.Counter = field(default_factory=collections.Counter)
    linhas: collections.Counter = field(default_factory=collections.Counter)        # {(código, mês): linhas}
    em_branco: collections.Counter = field(default_factory=collections.Counter)     # as linhas acima em que a origem não detalhou, ou não disse o número

    def meses_sem_dado(self, codigo: str) -> int:
        return sum(self.em_branco[codigo, mes] == self.linhas[codigo, mes] for mes in range(1, 13))


def _conferir_numeros(celula: dict, conta: str) -> tuple[int | None, bool, str | None]:
    """(contagem, se veio em branco, problema) de uma linha. A de peso não é contagem, e volta None."""
    coluna, sexos = CONTA[conta], [celula[s] for s in SEXO]
    if any(celula[c] is not None for c in CONTA.values() if c != coluna) or (conta != "vitimas" and any(s is not None for s in sexos)):
        return None, False, f"número fora de {coluna}, onde o evento conta {conta}"
    if conta == "peso":
        valido = celula[coluna] is None or (type(celula[coluna]) in (int, float) and celula[coluna] >= 0)
        return None, False, None if valido else f"{coluna} que não é peso"
    if celula[coluna] is None:
        return None, True, "vítimas sem total" if conta == "vitimas" else None
    if (total := _contagem(celula[coluna])) is None:
        return None, False, f"{coluna} que não é contagem"
    if conta != "vitimas":
        return total, False, None
    partes = [_contagem(s) for s in sexos if s is not None]
    if None in partes:
        return None, False, "sexo que não é contagem"
    if sum(partes) > total or (len(partes) == len(SEXO) and sum(partes) != total):
        return None, False, "sexos que não somam o total de vítimas"
    # Sem nenhum dos três sexos e com total maior que zero, a origem nunca veio: se vier, é outra coisa.
    return total, not partes, "vítimas sem nenhum dos campos de sexo" if total and not partes else None


def ler(planilha: bytes, ano: int, regras: dict, correspondencia: Correspondencia) -> dict[str, Lido]:
    """{indicador: Lido} de um ano, depois do contrato de cada linha e da cobertura. As linhas dos outros eventos são conferidas e não entram."""
    onde, coleta, problemas = f"{ONDE} de {ano}", regras["coleta"], _Problemas()
    esperado = {(i["evento"], i["abrangencia"]): nome for nome, i in regras["indicadores"].items()}
    lidos, meses = {nome: Lido() for nome in esperado.values()}, {(date(ano, m, 1) - date(1899, 12, 30)).days: m for m in range(1, 13)}
    achados, colunas = {}, None
    try:
        for numero, valores in xlsx.linhas(io.BytesIO(planilha), nome=onde):
            if colunas is None:
                colunas = coleta["colunas"]
                if valores != colunas:
                    raise ErroDeContrato(f"{onde}: o cabeçalho mudou. Faltam {sorted(set(colunas) - set(map(str, valores)))}, há {len(set(map(str, valores)) - set(colunas))} coluna(s) que o catálogo não "
                                         "traz, ou mudou a ordem")
                continue
            if len(valores) > len(colunas):
                problemas("linha com coluna a mais", f"linha {numero}")
                continue
            celula = dict.fromkeys(colunas) | dict(zip(colunas, valores))
            evento, mes, uf = regras["eventos"].get(celula["evento"]), meses.get(celula["data_referencia"]), celula["uf"]
            if evento is None or celula["abrangencia"] not in coleta["abrangencias"]:
                problemas("evento ou abrangência que o catálogo não conhece", f"linha {numero}: {celula['evento']!r}, {celula['abrangencia']!r}")
                continue
            if mes is None or uf not in SIGLAS_UF or not isinstance(celula["municipio"], str):
                problemas(f"data que não é o primeiro dia de um mês de {ano}, UF que não existe ou linha sem nome de município", f"linha {numero}")
                continue
            lugar = (uf, celula["municipio"])
            if lugar not in achados:
                sem_nome = lugar[1] == coleta["sem_municipio"]
                achados[lugar] = coleta["municipio_unico"].get(uf, SIGLAS_UF[uf] + "00000") if sem_nome else correspondencia.achar(*lugar)
                if achados[lugar] is None:
                    novo = (uf, normalizar(lugar[1])) in correspondencia.fora
                    problemas("município que fora_da_origem diz que não aparece" if novo else "nome que não é da DTB nem de nomes_diferentes", f"linha {numero}: {lugar[1]}, {uf}")
            codigo = achados[lugar]
            if codigo is None:
                continue
            if evento["lugar"] == "uf" and lugar[1] != coleta["sem_municipio"]:
                problemas("evento que só vinha por UF com nome de município", f"linha {numero}: {celula['evento']}")
                continue
            total, branco, problema = _conferir_numeros(celula, evento["conta"])
            nome = esperado.get((celula["evento"], celula["abrangencia"]))
            if problema or (nome and any(celula[c] is not None for c in DETALHE)):
                problemas(problema or "agente, arma ou faixa etária em evento que não tinha", f"linha {numero}: {celula['evento']}, {lugar[1]}, {uf}")
                continue
            if nome is None:
                continue
            # A linha sem município do Distrito Federal soma em Brasília, e não diz nada dos meses dela.
            lido, com_nome = lidos[nome], lugar[1] != coleta["sem_municipio"]
            lido.contagem[codigo] += total or 0
            if com_nome:
                lido.linhas[codigo, mes] += 1
                lido.em_branco[codigo, mes] += branco
    except ErroDeContrato:
        raise
    except xlsx.ErroDePlanilha as erro:
        raise ErroDeContrato(f"{onde}: {erro}") from None
    except (*ILEGIVEL, ET.ParseError, ValueError, IndexError, KeyError) as erro:
        raise ErroDeContrato(f"{onde}: a planilha não pôde ser lida ({type(erro).__name__})") from None
    problemas.levantar(onde)
    for nome, lido in lidos.items():
        conferir_cobertura(nome, lido, ano, regras, correspondencia)
    return lidos


def conferir_cobertura(nome: str, lido: Lido, ano: int, regras: dict, correspondencia: Correspondencia) -> None:
    """Todo município da origem em todo mês, sem linha repetida, e nenhuma UF que deixou de informar passando por zero."""
    indicador, coleta, problemas = regras["indicadores"][nome], regras["coleta"], _Problemas()
    repete, unicos = indicador["evento"] in coleta["linhas_somadas"], set(coleta["municipio_unico"].values())
    for codigo in sorted(correspondencia.esperados):
        for mes in range(1, 13):
            if not lido.linhas[codigo, mes]:
                problemas("município sem linha", f"{codigo} no mês {mes}")
            elif lido.linhas[codigo, mes] > 1 and not repete and codigo not in unicos:
                problemas("município repetido no mesmo mês", f"{codigo} no mês {mes}")
    problemas.levantar(f"{ONDE} de {ano}, {nome}")
    if regras["eventos"][indicador["evento"]]["conta"] == "vitimas":
        for uf, meses in meses_da_uf_em_branco(lido, correspondencia).items():
            if meses > coleta["maximo_meses_da_uf_em_branco"]:
                raise ErroDeContrato(f"{ONDE} de {ano}, {nome}: {uf} em branco em {meses} meses. A UF pode não ter informado, e o zero da origem seria falso: revise catalogo/sinesp.yaml")
    elif (quantos := sum(lido.meses_sem_dado(c) > 0 for c in correspondencia.esperados)) > coleta["maximo_municipios_com_mes_sem_dado"]:
        raise ErroDeContrato(f"{ONDE} de {ano}, {nome}: {quantos} municípios com mês sem dado, e o catálogo aceita {coleta['maximo_municipios_com_mes_sem_dado']}")


def meses_da_uf_em_branco(lido: Lido, correspondencia: Correspondencia) -> dict[str, int]:
    """{UF: em quantos meses nenhum município dela tem detalhe}."""
    informou, ufs = set(), {uf: codigo for uf, codigo in SIGLAS_UF.items() if any(c[:2] == codigo for c in correspondencia.esperados)}
    for (codigo, mes), linhas in lido.linhas.items():
        if lido.em_branco[codigo, mes] < linhas:
            informou.add((codigo[:2], mes))
    saida = {uf: sum((codigo, mes) not in informou for mes in range(1, 13)) for uf, codigo in ufs.items()}
    return {uf: n for uf, n in saida.items() if n}


def conferir_oficial(nome: str, por_ano: dict[int, int], regras: dict) -> dict:
    """O total do país de cada ano contra o de outra publicação oficial."""
    oficial, limite = regras["indicadores"][nome]["oficial"], regras["coleta"]["desvio_maximo_do_oficial_pct"]
    anos = {}
    for ano, publicado in oficial["brasil"].items():
        desvio = round(100 * (por_ano[ano] - publicado) / publicado, 3)
        if abs(desvio) > limite:
            raise ErroDeContrato(f"{ONDE} de {ano}, {nome}: {por_ano[ano]} no país, {desvio}% do total oficial ({oficial['fonte']}: {publicado}), e o catálogo aceita {limite}%. Meça de novo")
        anos[str(ano)] = {"publicado": publicado, "planilha": por_ano[ano], "desvio_pct": desvio}
    return {"fonte": oficial["fonte"], "anos": anos}


# ---------------------------------------------------------------------------------------------------------------
# Supressão, tabelas e ataque


def em_utc(quando: datetime) -> str:
    """O horário como sinesp.json o grava, em UTC. As duas versões se comparam por ele, como texto. Sem fuso, não se sabe que hora é, e supor o
    da máquina daria outra resposta no runner."""
    if quando.utcoffset() is None:
        raise ErroDeContrato(f"{ONDE}: horário da coleta sem fuso")
    return quando.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def exigir_motores() -> None:
    """Antes de baixar qualquer coisa: sem os dois motores, nada pode ser gravado."""
    try:
        import numpy  # noqa: F401
        import pandas  # noqa: F401
        import scipy.optimize  # noqa: F401
    except ImportError as erro:
        raise ErroDeDeducao(f"{ONDE}: falta {erro.name}. A supressão e os dois motores de dedução precisam de requirements-sih.txt") from None


def ufs_das_celulas(correspondencia: Correspondencia, regras: dict) -> dict[str, str]:
    """{código: UF} dos municípios da origem e da célula sem município de cada UF, menos onde ela é do município único."""
    das = {codigo: uf for uf, codigo in SIGLAS_UF.items()}
    lugares = {c: das[c[:2]] for c in correspondencia.esperados}
    return lugares | {SIGLAS_UF[uf] + "00000": uf for uf in set(lugares.values()) if uf not in regras["coleta"]["municipio_unico"]}


def limite_que_passa(valores, brasil: int, criterio: dict) -> str | None:
    """O limite do catálogo que uma coluna ultrapassa, ou None. Sem arredondar: 5,0003% não cabe em 5%."""
    valores = list(valores)
    ocultas, positivas, visivel = sum(v is None for v in valores), sum(v is None or v > 0 for v in valores), sum(v or 0 for v in valores)
    for limite, parte, todo in (("valor_oculto_pct_max", brasil - visivel, brasil), ("celulas_ocultas_pct_max", ocultas, positivas)):
        if 100 * parte > Fraction(str(criterio[limite])) * todo:
            return limite
    return None


def sem_criterio(regras: dict) -> dict:
    """As regras para a supressão do SIM e do SINASC, que compara percentuais arredondados: ela recusaria o que cabe por pouco, e aceitaria o
    que passa por pouco. Quem decide aqui é exigir_criterio."""
    return regras | {"supressao": regras["supressao"] | {"criterio_publicacao": {"valor_oculto_pct_max": 100, "celulas_ocultas_pct_max": 100}}}


def exigir_criterio(publicado: dict[str, int | None], contagem: dict[str, int], situacao: dict, regras: dict, onde: str) -> None:
    """O critério de publicação do catálogo, sem arredondar. A mensagem traz o percentual arredondado, que é o que sai em sinesp.json."""
    criterio = regras["supressao"]["criterio_publicacao"]
    if limite := limite_que_passa(publicado.values(), sum(contagem.values()), criterio):
        medida = "pct_valor_oculto" if limite == "valor_oculto_pct_max" else "pct_celulas_ocultas"
        raise ErroDeDeducao(f"{onde}: {medida} de {situacao[medida]}, acima de {criterio[limite]} ({limite}) quando medido sem arredondar. O percentual mostrado é arredondado. A tabela não sai com "
                             "tanta coisa oculta")


def suprimir(contagem: dict[str, int], ufs: dict[str, str], regras: dict, onde: str) -> tuple[dict[str, int | None], dict]:
    """A de sim_sinasc.py, com o critério de publicação medido sem arredondar."""
    publicado, situacao = sim_sinasc.suprimir(contagem, ufs, sem_criterio(regras), onde)
    exigir_criterio(publicado, contagem, situacao, regras, onde)
    return publicado, situacao


def tabela_das_vitimas(prontos: dict[str, dict], correspondencia: Correspondencia, regras: dict) -> pa.Table:
    """Uma linha por município, por código, e uma coluna por indicador. Nulo é contagem oculta."""
    codigos, anos = sorted(correspondencia.esperados), regras["coleta"]["anos"]
    colunas = {"codigo": pa.array(codigos, pa.string()), "ano_inicial": pa.array([anos[0]] * len(codigos), pa.int16()), "ano_final": pa.array([anos[-1]] * len(codigos), pa.int16())}
    return pa.table(colunas | {nome: pa.array([pronto[c] for c in codigos], pa.int32()) for nome, pronto in prontos.items()})


def tabela_dos_mandados(nome: str, prontos: dict[int, dict], sem_dado: dict[int, dict[str, int]], correspondencia: Correspondencia) -> pa.Table:
    """Uma linha por município e ano. Nulo com 12 meses sem dado é falta de dado; com menos, é contagem oculta."""
    chaves = [(c, a) for c in sorted(correspondencia.esperados) for a in sorted(prontos)]
    return pa.table({"codigo": pa.array([c for c, _ in chaves], pa.string()), "ano": pa.array([a for _, a in chaves], pa.int16()),
                     nome: pa.array([None if sem_dado[a][c] == 12 else prontos[a][c] for c, a in chaves], pa.int32()),
                     "meses_sem_dado": pa.array([sem_dado[a][c] for c, a in chaves], pa.int8())})


def do_arquivo(tabela: pa.Table, nome: str, ano: int | None = None) -> dict[str, int | None]:
    """{código: valor, ou None se oculto} de uma coluna da tabela pronta: o que quem baixou o arquivo tem. Falta de dado não é oculta."""
    if ano is not None:
        tabela = tabela.filter(pc.and_(pc.equal(tabela["ano"], ano), pc.less(tabela["meses_sem_dado"], 12)))
    return dict(zip(tabela["codigo"].to_pylist(), tabela[nome].to_pylist()))


def atacar(tabela: pa.Table, nome: str, ano: int | None, sem_municipio: dict[str, int | None], contagem: dict[str, int], ufs: dict[str, str], k: int, onde: str) -> dict[str, int]:
    """Os dois motores contra uma coluna da tabela que vai para o disco e as células sem município que vão para sinesp.json, com os totais
    de UF e do Brasil. Nada da supressão entra aqui."""
    a_vista = {c: 0 for c in ufs if c.endswith("00000")} | sem_municipio | do_arquivo(tabela, nome, ano)
    if fora := [c for c in ufs if c not in a_vista and contagem.get(c)]:
        raise ErroDeDeducao(f"{onde}: {len(fora)} município(s) contado(s) e marcado(s) como sem dado")
    return sim_sinasc.atacar(a_vista, {c: contagem.get(c, 0) for c in a_vista}, {c: ufs[c] for c in a_vista}, k, onde)


def _trocar(brutos: dict[str, bytes], saida: Path) -> None:
    """Escreve tudo ao lado e só então troca. O sinesp.json, que é o último, sai primeiro e entra por último: sem ele, a pasta não vale. Se algo
    falha, volta o que havia. Se o processo é morto no meio da troca, o que havia fica em .antes."""
    saida.mkdir(parents=True, exist_ok=True)
    novos, antigos = {n: saida / f"{n}.part" for n in brutos}, {n: saida / f"{n}.antes" for n in brutos}
    guardados, postos = [], []
    try:
        for nome, bruto in brutos.items():
            # Um nome que já existe pode ser link para outro arquivo, e escrever nele escreveria no outro.
            novos[nome].unlink(missing_ok=True)
            with novos[nome].open("xb") as f:
                f.write(bruto)
        for nome in reversed(brutos):
            if os.path.lexists(saida / nome):
                os.replace(saida / nome, antigos[nome])
                guardados.append(nome)
        for nome in brutos:
            os.replace(novos[nome], saida / nome)
            postos.append(nome)
    except BaseException:
        for nome in reversed(postos):
            (saida / nome).unlink()
        for nome in reversed(guardados):
            os.replace(antigos[nome], saida / nome)
        for parcial in novos.values():
            with contextlib.suppress(OSError):
                parcial.unlink()
        raise
    for antigo in antigos.values():
        antigo.unlink(missing_ok=True)


def gravar(tabelas: dict[str, pa.Table], resumo: dict, saida: Path, regras: dict, conferir) -> dict:
    """Os Parquets e sinesp.json com o SHA-256 deles. `conferir` recebe os bytes de cada arquivo antes de a pasta mudar, e levanta se eles não
    puderem sair. Devolve o resumo."""
    limite, brutos = regras["superficie"]["maximo_bytes_por_arquivo"], {}
    for nome, dados in tabelas.items():
        destino = pa.BufferOutputStream()
        # Sem compressão, como os outros arquivos: o host comprime em gzip, e o leitor do navegador dispensa descompressor.
        pq.write_table(dados, destino, compression="NONE")
        brutos[nome] = destino.getvalue().to_pybytes()
    resumo = resumo | {"arquivos": {nome: {"linhas": tabelas[nome].num_rows, "bytes": len(bruto), "sha256": rede.sha256(bruto)} for nome, bruto in brutos.items()}}
    brutos[RESUMO] = (json.dumps(resumo, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
    for nome, bruto in brutos.items():
        if len(bruto) > limite:
            raise ErroDeContrato(f"{ONDE}: {nome} com {len(bruto)} bytes, acima do limite de {limite}")
    conferir(brutos)
    _trocar(brutos, saida)
    return resumo


# ---------------------------------------------------------------------------------------------------------------
# Coleta


def ler_da_origem(regras: dict, correspondencia: Correspondencia, pedir, registrar) -> tuple[dict[int, dict[str, Lido]], dict]:
    """({ano: {indicador: Lido}}, fontes): todos os pedidos e o contrato inteiro, antes de qualquer supressão."""
    coleta, lidos, fontes = regras["coleta"], {}, {}
    conferir_pagina(ibge_ftp.baixar(coleta["pagina"], pedir, ONDE).corpo, regras)
    for ano in coleta["anos"]:
        url = coleta["planilha"].format(ano=ano)
        corpo = ibge_ftp.baixar(url, pedir, ONDE).corpo
        fontes[str(ano)] = {"url": url, "bytes": len(corpo), "gerada_em": abrir(corpo, f"{ONDE} de {ano}"), "sha256": rede.sha256(corpo)}
        lidos[ano] = ler(corpo, ano, regras, correspondencia)
        registrar(f"{ano}: planilha gerada em {fontes[str(ano)]['gerada_em']}, contrato conferido")
    return lidos, fontes


def coletar(municipios: dict[str, tuple[str, str]], saida: Path, regras: dict | None = None, pedir=None, agora: datetime | None = None, registrar=lambda texto: None,
            no_ar: Path | None = None) -> dict:
    """Os dois Parquets e o resumo, numa pasta que só muda quando tudo passou. `no_ar` é a pasta da versão anterior, uma saída desta função:
    com ela, cada coluna também passa pelo ataque às duas versões juntas (sinesp_versoes.py). Sem ela, é a primeira."""
    regras, pedir = regras or carregar_regras(), pedir or rede.pedir
    coletado_em = em_utc(agora or datetime.now(timezone.utc))
    exigir_motores()
    from . import sinesp_versoes as versoes
    correspondencia, anterior = Correspondencia(municipios, regras), None
    if no_ar is not None:
        versoes.conferir_pastas(no_ar, saida)
        anterior = versoes.ler_pasta(no_ar, regras)
        versoes.conferir_comparavel(anterior, correspondencia.esperados, coletado_em)
    lidos, fontes = ler_da_origem(regras, correspondencia, pedir, registrar)
    ufs, anos, k = ufs_das_celulas(correspondencia, regras), regras["coleta"]["anos"], regras["supressao"]["k"]
    nas_vitimas = [n for n, i in regras["indicadores"].items() if i["tabela"] == VITIMAS]
    (mandados,) = (n for n, i in regras["indicadores"].items() if i["tabela"] == MANDADOS)
    periodo = f"{anos[0]}-{anos[-1]}"

    # Uma célula por município e uma por UF, do que veio sem ele: {(indicador, período): contagem}.
    contagens = {(n, periodo): {c: sum(lidos[a][n].contagem[c] for a in anos) for c in ufs} for n in nas_vitimas}
    contagens |= {(mandados, str(a)): {c: lidos[a][mandados].contagem[c] for c in ufs} for a in anos}
    sem_dado = {a: {c: lidos[a][mandados].meses_sem_dado(c) for c in correspondencia.esperados} for a in anos}
    brancos = {n: {str(a): x for a in anos if (x := meses_da_uf_em_branco(lidos[a][n], correspondencia))} for n in nas_vitimas}
    if anterior:
        por_ano = {n: {str(a): sum(lidos[a][n].contagem.values()) for a in anos} for n in regras["indicadores"]}
        versoes.conferir_mesma_origem(anterior, fontes, contagens, por_ano, brancos, sem_dado, regras)
    prontos, detalhes, conjunto = {}, collections.defaultdict(dict), {}
    for (nome, quando), contagem in contagens.items():
        onde = f"{ONDE}, {nome} de {quando}"
        if anterior:
            prontos[nome, quando], situacao, conjunto[nome, quando] = versoes.suprimir(nome, contagem, ufs, regras, anterior.colunas[nome, quando], onde)
        else:
            prontos[nome, quando], situacao = suprimir(contagem, ufs, regras, onde)
        detalhes[nome][quando] = {"brasil": sum(contagem.values()), "sem_municipio": {ufs[c]: prontos[nome, quando][c] for c in sorted(ufs) if c.endswith("00000") and contagem[c]}, "supressao": situacao}
        registrar(f"{nome}, {quando}: {situacao['pct_celulas_ocultas']}% das células e {situacao['pct_valor_oculto']}% do total ocultos")
    # O que cada tabela tem de trazer sai daqui, e não de quem as monta e grava.
    esperadas = versoes.linhas_apuradas(prontos, sem_dado, regras)
    tabelas = {VITIMAS: tabela_das_vitimas({n: prontos[n, periodo] for n in nas_vitimas}, correspondencia, regras),
               MANDADOS: tabela_dos_mandados(mandados, {a: prontos[mandados, str(a)] for a in anos}, sem_dado, correspondencia)}
    for (nome, quando), contagem in contagens.items():
        # A tabela pronta, e não a máscara: é o que quem baixa tem na mão.
        por_codigo = {SIGLAS_UF[uf] + "00000": n for uf, n in detalhes[nome][quando]["sem_municipio"].items()}
        tabela, ano = (tabelas[VITIMAS], None) if nome in nas_vitimas else (tabelas[MANDADOS], int(quando))
        detalhes[nome][quando]["ataque_ao_arquivo_pronto"] = atacar(tabela, nome, ano, por_codigo, contagem, ufs, k, f"{ONDE}, {nome} de {quando}")
    registrar("dedução: zero nos dois motores, contra os arquivos prontos")

    indicadores = {}
    for nome, i in regras["indicadores"].items():
        por_ano = {a: sum(lidos[a][nome].contagem.values()) for a in anos}
        faltam = {str(a): {"o_ano_inteiro": sum(m == 12 for m in sem_dado[a].values()), "parte_do_ano": sum(0 < m < 12 for m in sem_dado[a].values())} for a in anos} if nome == mandados else {}
        indicadores[nome] = {c: i[c] for c in ("tabela", "rotulo", "unidade", "evento", "abrangencia")} | {
            "brasil_por_ano": {str(a): n for a, n in por_ano.items()}, "oficial": conferir_oficial(nome, por_ano, regras), "periodos": detalhes[nome],
            **({"uf_inteira_sem_detalhe_e_total_zero": brancos[nome]} if nome in nas_vitimas else {"municipios_sem_dado": faltam})}
    base, sup = regras["base"], regras["supressao"]
    resumo = {
        "coletado_em": coletado_em, "catalogo": "catalogo/sinesp.yaml", "publicacao": regras["publicacao"],
        "base": {c: base[c] for c in ("id", "nome", "orgao", "licenca")},
        "supressao": {c: sup[c] for c in ("aplica", "k", "regra", "motores", "margens_supostas_conhecidas", "criterio_publicacao")},
        "correspondencia": {"municipios": len(correspondencia.esperados), "pelo_nome": len(correspondencia.esperados) - len(correspondencia.excecoes),
                            "nomes_diferentes": regras["nomes_diferentes"], "fora_da_origem": regras["fora_da_origem"]},
        "tabelas": {nome: {c: t[c] for c in ("arquivo", "conta", "chave", "rotulo")} for nome, t in regras["tabelas"].items()},
        "indicadores": indicadores, "ressalvas": regras["ressalvas"], "fontes": fontes}
    arquivos = {regras["tabelas"][nome]["arquivo"]: t for nome, t in tabelas.items()}
    if anterior:
        resumo["versoes"] = versoes.registro(anterior, conjunto, prontos, sem_dado, ufs, regras)
    apurado = copy.deepcopy(resumo)

    def conferir(brutos: dict[str, bytes]) -> None:
        versoes.conferir_apurado(brutos[RESUMO], apurado)
        versoes.conferir_tabelas(brutos, esperadas, regras)
        if anterior:
            versoes.conferir_pronta(brutos, anterior, contagens, sem_dado, ufs, regras)
    if not anterior:
        registrar("sem versão anterior: a comparação entre versões não foi feita")
        return gravar(arquivos, resumo, Path(saida), regras, conferir)
    resumo = gravar(arquivos, resumo, Path(saida), regras, conferir)
    registrar("dedução entre as duas versões: zero nos dois motores, contra os bytes gravados. O que isso não demonstra está em versoes.nao_demonstrado")
    return resumo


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
    parser = argparse.ArgumentParser(prog="python -m pipeline.sinesp")
    sub = parser.add_subparsers(dest="comando", required=True)
    p = sub.add_parser("coletar", help="precisa de requirements-sih.txt")
    p.add_argument("--municipios", type=Path, required=True, help="ibge.json de `python -m pipeline coletar`: a lista de municípios da DTB")
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--no-ar", type=Path, metavar="PASTA", help="a versão anterior, uma saída deste comando, para o ataque às duas juntas")
    p = sub.add_parser("alcance", help="que rotas oficiais respondem a esta máquina")
    p.add_argument("--saida", type=Path, required=True)
    sub.add_parser("publicacao", help="publicar=false, para $GITHUB_OUTPUT")
    args = parser.parse_args(argv)
    if args.comando == "publicacao":
        try:
            print(f"publicar={'true' if publicar_no_site(carregar_regras()) else 'false'}")
        except ErroDeRegras as erro:
            print(f"::error title={ONDE}, publicação::{erro}", file=sys.stderr)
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
        resumo = coletar(ler_municipios(args.municipios), args.saida, carregar_regras(), registrar=lambda texto: print(texto, flush=True), no_ar=args.no_ar)
    except (ErroDeContrato, ErroDeRegras, ErroDeDeducao, rede.ErroDeRede) as erro:
        print(f"::error title={ONDE}, {type(erro).__name__}::{erro}")
        return 1
    for nome, arquivo in resumo["arquivos"].items():
        print(f"{nome}: {arquivo['linhas']} linhas, {arquivo['bytes']} bytes, em {args.saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
