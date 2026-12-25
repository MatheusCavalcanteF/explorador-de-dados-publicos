"""Emprego formal (Novo CAGED) por município: admissões, desligamentos e saldo. Coleta, contrato, supressão, teste de dedução e os arquivos
agregados. Fora do site: o catálogo ainda não aceita publicar.

    python -m pipeline.caged coletar --municipios build/coleta/ibge.json --saida build/caged [--cache PASTA]
        Baixa do FTP do Ministério do Trabalho e Emprego as competências de catalogo/caged.yaml, confere tudo, soma MOV + FOR - EXC por
        município, oculta as contagens pequenas e ataca o resultado com os dois motores. Grava um Parquet por tabela e caged.json. Se algo
        não passa, nada é gravado. **Precisa de requirements-sih.txt**: a supressão usa numpy e pandas, e a programação linear, scipy. São
        3,5 GB de download, com um arquivo por conexão na memória.

    python -m pipeline.caged alcance --saida build/medicao/alcance.json
        Se o FTP responde a esta máquina, a última competência e o tamanho dos arquivos dela, sem baixar nenhum. Nunca termina com erro.

    python -m pipeline.caged publicacao
        publicar=true ou publicar=false, por publicacao.site do catálogo. A saída vai para $GITHUB_OUTPUT, e por isso os erros saem em
        stderr. Este e o alcance só usam requirements.txt.

As regras estão em catalogo/caged.yaml e saíram da medição da fonte real (docs/medicoes/scripts/medir_caged.py).

**Registros individuais.** Cada linha da origem é a admissão ou o desligamento de uma pessoa, com idade, salário e ocupação. Do arquivo só
são lidas as colunas do contrato, e elas viram contagem na memória, bloco a bloco. Nenhum registro é gravado em `saida`, no log nem em
mensagem de erro: elas dizem o arquivo e o que mudou, nunca a linha, o valor lido nem quantos são, quando são menos de k. O texto do erro do
leitor de CSV também não passa, porque ele traz a linha inteira. Com --cache, PASTA guarda os .7z como vieram: nunca vai para o git, nem para
cache ou artefato do Actions, e a opção é recusada em execução de CI.

**MOV + FOR - EXC.** MOV traz as declarações no prazo; FOR, as de fora do prazo, com até 12 meses de atraso; e EXC, as canceladas, sem limite
de atraso. Cada linha conta 1: admissão quando saldomovimentação é 1, e desligamento quando é -1. A excluída sai da medida em que tinha
entrado. O mês é o da movimentação, e não o da declaração.

**O corte.** Um ano é contado só com os arquivos até dezembro do ano seguinte, quando o prazo do FOR acaba. O EXC continua tirando registros
de anos antigos, quase sempre de 1 a 4 por município: sem o corte, cada coleta nova mudaria a tabela, e a diferença entre duas versões
entregaria essas contagens. Com ele, o ano fechado é o da divulgação oficial de dezembro do ano seguinte, e não muda mais.

**Fechado e preliminar.** Ano fechado tem os totais do país fixados no catálogo. O preliminar passa pelo mesmo contrato e só aparece em
caged.json, com o total do país por mês.

**Contrato.** A coleta reprova quando:
- falta uma competência ou um dos três arquivos dela, ou há competência de um ano que o catálogo não conhece, ou um ano preliminar já fechou;
- o .7z não abre ou tem outro arquivo dentro; ou o .txt mudou de colunas, ou tem linha com outra largura;
- a competência da movimentação, da declaração ou da exclusão não cabe no arquivo, ou o atraso do FOR passa de 12 meses;
- o município não é da DTB nem 999999, ou o saldo não é 1 nem -1;
- num ano fechado, a conta dá negativa em algum município e mês, ou o total do país não é o do catálogo.

**Supressão.** Cada medida tem a sua máscara: admissões e desligamentos são ocultados em separado. O saldo não é contagem de pessoas, e sim
a diferença das duas: ele só sai quando as duas saem, porque com ele e uma delas a outra sairia por subtração. Primária (1 a k-1),
complementar e reforço, até os dois motores darem zero, pela montagem de educacao.py. O ano oculto num município esconde os meses dele. Depois,
`atacar` recomeça do zero, com as duas tabelas que vão para o disco, juntas, as duas medidas, o saldo e as somas, sem saber de máscara
nenhuma. Zero é público, e célula oculta vale ao menos 1.
"""
from __future__ import annotations

import argparse
import collections
import ftplib
import io
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as csv
import pyarrow.parquet as pq
import yaml

from . import rede, sete_zip
from .contrato import ErroDeContrato
from .pib import PASTA_NO_SITE, _gravar_json, _ler_indice, ler_municipios

CATALOGO = Path(__file__).resolve().parent.parent / "catalogo" / "caged.yaml"
LEITOR = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
BASE = "mte_novo_caged"
ONDE = "Novo CAGED"
FTP = "ftp.mtps.gov.br"
PASTA = "/pdet/microdados/NOVO CAGED"
RESUMO, INDICE = "caged.json", "indice.json"
MOTORES = ["intervalos", "programacao_linear"]
TIPOS = {"MOV": 1, "FOR": 1, "EXC": -1}
MEDIDAS = {"admissoes": "1", "desligamentos": "-1"}
ROTULOS = {"admissoes": "admissões", "desligamentos": "desligamentos"}
IGNORADO = "999999"
ANUAL, MENSAL = "municipio_ano", "municipio_mes"
COLUNAS = {"mov": "competênciamov", "municipio": "município", "saldo": "saldomovimentação", "dec": "competênciadec", "fora": "indicadordeforadoprazo"}
EXCLUSAO = "competênciaexc"


class ErroDeRegras(ValueError):
    """catalogo/caged.yaml contradiz as próprias regras."""


class ErroDeDeducao(RuntimeError):
    """Os dois motores não deram zero, ou não puderam rodar. Nada é gravado."""


# ---------------------------------------------------------------------------------------------------------------
# Regras


def publicar_no_site(regras: dict) -> bool:
    return regras["publicacao"]["site"]


def corte(ano: int) -> int:
    """A última competência de declaração que conta para um ano: o FOR aceita atraso de até 12 meses."""
    return (ano + 1) * 100 + 12


def validar(regras: dict) -> None:
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroDeRegras(f"catalogo/caged.yaml: {mensagem}")

    exigir(isinstance(regras, dict) and regras.get("versao") == 1, "versão 1")
    publicacao, superficie = regras.get("publicacao"), regras.get("superficie")
    exigir(isinstance(publicacao, dict) and set(publicacao) == {"site"} and type(publicacao["site"]) is bool, "publicacao só aceita site, como true ou false")
    exigir(publicacao["site"] is False, "publicacao.site ainda não pode ser true: faltam as páginas e a comparação com a versão no ar")
    exigir(isinstance(superficie, dict) and set(superficie) == {"pasta", "maximo_bytes_por_arquivo"}
           and PASTA_NO_SITE.fullmatch(str(superficie["pasta"])) and type(superficie["maximo_bytes_por_arquivo"]) is int,
           "superficie só aceita pasta, como dados/caged, e maximo_bytes_por_arquivo")
    base = regras.get("base") or {}
    exigir(all(base.get(c) for c in ("nome", "orgao", "licenca")) and base.get("id") == BASE, f"base precisa de nome, orgao, licenca e do id {BASE}")

    sup = regras.get("supressao") or {}
    exigir(sup.get("aplica") is True, "supressao.aplica é true: são contagens de pessoas")
    exigir(type(sup.get("k")) is int and sup["k"] >= 5, "supressao.k é um inteiro de 5 para cima")
    exigir(sup.get("motivo_por_celula") is False, "supressao.motivo_por_celula é false: o motivo entrega a contagem")
    exigir(sup.get("mascara") == "por_medida", "supressao.mascara é por_medida")
    exigir(sup.get("saldo") == "so_com_as_duas_medidas", "supressao.saldo é so_com_as_duas_medidas: com ele e uma medida, a outra sai por subtração")
    exigir(sup.get("motores") == MOTORES, f"supressao.motores é {MOTORES}: os dois precisam dar zero")
    exigir(type(sup.get("reforco_max_rodadas")) is int and sup["reforco_max_rodadas"] >= 0, "supressao.reforco_max_rodadas")
    exigir(sup.get("margens_supostas_conhecidas") == ["uf", "brasil"], "supressao.margens_supostas_conhecidas são uf e brasil")
    criterio = sup.get("criterio_publicacao") or {}
    exigir(all(type(criterio.get(c)) in (int, float) and 0 <= criterio[c] <= 100 for c in ("valor_oculto_pct_max", "celulas_ocultas_pct_max")),
           "supressao.criterio_publicacao com valor_oculto_pct_max e celulas_ocultas_pct_max, de 0 a 100")
    exigir(all(isinstance(r, dict) and r.get("entra") is False and str(r.get("motivo") or "").strip() for r in (sup.get("recortes_medidos") or {"": None}).values()),
           "supressao.recortes_medidos: cada um com entra: false e o motivo")

    coleta = regras.get("coleta") or {}
    exigir(coleta.get("ftp") == FTP and coleta.get("pasta") == PASTA and coleta.get("separador") == ";", f"coleta: ftp {FTP}, pasta {PASTA} e ;")
    exigir(coleta.get("atraso_maximo_do_for") == 12, "coleta.atraso_maximo_do_for é 12: é dele que sai o corte de cada ano")
    exigir(type(coleta.get("conexoes")) is int and 1 <= coleta["conexoes"] <= 6, "coleta.conexoes, de 1 a 6")
    exigir(type(coleta.get("maximo_municipios_sem_registro")) is int and coleta["maximo_municipios_sem_registro"] >= 0, "coleta.maximo_municipios_sem_registro")
    colunas = coleta.get("colunas") or {}
    exigir(set(colunas) == set(TIPOS) and all(isinstance(c, list) and len(set(c)) == len(c) and {*COLUNAS.values()} <= set(c) for c in colunas.values())
           and EXCLUSAO in colunas["EXC"], "coleta.colunas: o cabeçalho de MOV, FOR e EXC, com as colunas do contrato")

    fechados, abertos = regras.get("fechados"), regras.get("preliminares")
    total = lambda t: isinstance(t, dict) and set(t) == set(MEDIDAS) and all(type(n) is int for n in t.values())
    exigir(isinstance(fechados, dict) and fechados and all(type(a) is int and isinstance(f, dict) and set(f) == {"brasil", "municipio_ignorado"} and all(map(total, f.values()))
                                                          for a, f in fechados.items()), "fechados, com brasil e municipio_ignorado de cada ano, em admissoes e desligamentos")
    # O país menos os municípios dá os ignorados: de 1 a k-1, seriam uma contagem pequena.
    exigir(all(n == 0 or n >= sup["k"] for f in fechados.values() for t in f.values() for n in t.values()), f"fechados: total de 1 a {sup['k'] - 1}")
    exigir(isinstance(abertos, list) and abertos and [*fechados, *abertos] == list(range(min(fechados), max(abertos) + 1)), "anos seguidos, com os preliminares por último")
    exigir(all(isinstance(c, str) and re.fullmatch(r"[0-9]{7}", c) and type(a) is int for c, a in (regras.get("municipios_novos") or {}).items()),
           "municipios_novos, com o código de 7 dígitos entre aspas e o primeiro ano dele na origem")

    tabelas = regras.get("tabelas")
    exigir(isinstance(tabelas, dict) and list(tabelas) == [ANUAL, MENSAL], f"tabelas são {ANUAL} e {MENSAL}")
    for nome, chave in ((ANUAL, ["codigo", "ano"]), (MENSAL, ["codigo", "ano", "mes"])):
        t = tabelas[nome]
        exigir(t.get("arquivo") == f"{nome}.parquet" and t.get("chave") == chave and t.get("rotulo"), f"{nome}: arquivo {nome}.parquet, chave {chave} e rotulo")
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


class Mte:
    """O FTP do ministério: a lista de uma pasta, a ficha de um arquivo e o arquivo inteiro, com nova tentativa. Quem não responde é
    ErroDeRede."""

    def __init__(self, tentativas: int = 3, espera: float = 5.0, dormir=time.sleep):
        self.tentativas, self.espera, self.dormir = tentativas, espera, dormir

    def _tentar(self, o_que: str, acao):
        for tentativa in range(self.tentativas):
            try:
                with ftplib.FTP(FTP, timeout=120, encoding="latin-1") as f:
                    f.login()
                    f.voidcmd("TYPE I")
                    return acao(f)
            except ftplib.all_errors as erro:
                ultimo = f"{type(erro).__name__}: {erro}"
            if tentativa + 1 < self.tentativas:
                self.dormir(self.espera * (tentativa + 1))
        raise rede.ErroDeRede(f"ftp://{FTP}{o_que} não respondeu após {self.tentativas} tentativas ({ultimo})")

    def listar(self, pasta: str) -> list[str]:
        def acao(f):
            # O nome da pasta tem um espaço, e o NLST do servidor o toma por fim do argumento.
            f.cwd(pasta)
            return [n.rsplit("/", 1)[-1] for n in f.nlst()]
        return self._tentar(pasta, acao)

    def ficha(self, caminho: str) -> dict:
        return self._tentar(caminho, lambda f: {"tamanho": f.size(caminho), "modificado_em": f.sendcmd(f"MDTM {caminho}").split()[-1]})

    def baixar(self, caminho: str) -> bytes:
        def acao(f):
            corpo = io.BytesIO()
            f.retrbinary(f"RETR {caminho}", corpo.write, 1 << 18)
            if corpo.tell() != f.size(caminho):
                raise EOFError("arquivo pela metade")
            return corpo.getvalue()
        return self._tentar(caminho, acao)


def nome_do_arquivo(tipo: str, competencia: int) -> str:
    return f"CAGED{tipo}{competencia}"


def caminho_do_arquivo(tipo: str, competencia: int) -> str:
    return f"{PASTA}/{competencia // 100}/{competencia}/{nome_do_arquivo(tipo, competencia)}.7z"


def competencias_na_origem(ftp, desde: int) -> list[int]:
    """As competências publicadas, do ano `desde` em diante, com os três arquivos em cada uma e sem buraco."""
    anos = sorted(int(n) for n in ftp.listar(PASTA) if re.fullmatch(r"20[0-9]{2}", n) and int(n) >= desde)
    achadas = [int(n) for ano in anos for n in sorted(ftp.listar(f"{PASTA}/{ano}")) if re.fullmatch(rf"{ano}(0[1-9]|1[0-2])", n)]
    esperadas = [a * 100 + m for a in range(desde, max(anos, default=desde) + 1) for m in range(1, 13)][:len(achadas)]
    if not achadas or achadas != esperadas:
        falta = next((e for e, a in zip(esperadas, achadas) if e != a), desde * 100 + 1)
        raise ErroDeContrato(f"{ONDE}: a origem não tem a competência {falta}, e as competências precisam ser seguidas desde {desde}01")
    for c in achadas:
        nomes = set(ftp.listar(f"{PASTA}/{c // 100}/{c}"))
        if falta := [t for t in TIPOS if f"{nome_do_arquivo(t, c)}.7z" not in nomes]:
            raise ErroDeContrato(f"{ONDE}: a competência {c} está na origem sem o arquivo de {', '.join(falta)}")
    return achadas


def conferir_competencias(regras: dict, ftp) -> list[int]:
    """As competências a baixar. Os anos fechados já passaram do corte, os preliminares, ainda não, e não há ano que o catálogo não conheça."""
    achadas = competencias_na_origem(ftp, min(regras["fechados"]))
    ultima, medir = achadas[-1], "Meça com docs/medicoes/scripts/medir_caged.py e revise catalogo/caged.yaml."
    if ultima // 100 > max(regras["preliminares"]):
        raise ErroDeContrato(f"{ONDE}: a origem já tem a competência {ultima}, de um ano que o catálogo não conhece. {medir}")
    if ultima < corte(max(regras["fechados"])):
        raise ErroDeContrato(f"{ONDE}: a origem só vai até {ultima}, e {max(regras['fechados'])}, fechado no catálogo, precisa dos arquivos até {corte(max(regras['fechados']))}")
    if ultima >= corte(regras["preliminares"][0]):
        raise ErroDeContrato(f"{ONDE}: {regras['preliminares'][0]} já fechou: a origem tem os arquivos até {ultima}. {medir}")
    return achadas


# As conexões são simultâneas, e o índice é um arquivo só: uma lê ou grava de cada vez.
_INDICE = threading.Lock()


def do_ftp(caminho: str, cache: Path | None, ftp) -> tuple[bytes, dict]:
    """(corpo, fonte) de um arquivo. Com `cache`, usa a cópia se a origem ainda diz o mesmo tamanho e data e o SHA-256 confere."""
    url, identidade, nome = f"ftp://{FTP}{caminho}", ftp.ficha(caminho), caminho.rsplit("/", 1)[-1]
    try:
        quando = datetime.strptime(str(identidade["modificado_em"]), "%Y%m%d%H%M%S")
    except ValueError:
        raise ErroDeContrato(f"{ONDE}: {url} sem data de modificação válida ({identidade['modificado_em']!r})") from None
    corpo = None
    if cache is not None and (cache / nome).is_file():
        with _INDICE:
            guardado = _ler_indice(cache).get(url) or {}
        copia = (cache / nome).read_bytes()
        if {c: guardado.get(c) for c in identidade} == identidade and rede.sha256(copia) == guardado.get("sha256"):
            corpo = copia
    if corpo is None:
        corpo = ftp.baixar(caminho)
        if cache is not None:
            parcial = cache / (nome + ".part")
            parcial.write_bytes(corpo)
            parcial.replace(cache / nome)
            with _INDICE:
                _gravar_json(cache / INDICE, _ler_indice(cache) | {url: identidade | {"sha256": rede.sha256(corpo)}})
    return corpo, {"url": url, "bytes": len(corpo), "modificado_em": quando.strftime("%Y-%m-%dT%H:%M:%SZ"), "sha256": rede.sha256(corpo)}


# ---------------------------------------------------------------------------------------------------------------
# Leitura: só as colunas do contrato, em fluxo, e já como contagem


def _quantos(n: int, k: int) -> str:
    return str(n) if n >= k else f"menos de {k}"


def ler_7z(corpo: bytes, tipo: str, competencia: int, regras: dict, onde: str) -> pa.Table:
    """O arquivo já contado por todas as colunas do contrato: mov, municipio, saldo, dec, fora e n, e exc no EXC.

    Nenhum erro leva o texto do leitor: o do pyarrow traz a linha inteira do arquivo, que é o registro de uma pessoa."""
    esperado, larguras, partes = regras["coleta"]["colunas"][tipo], [], []
    colunas = COLUNAS | ({"exc": EXCLUSAO} if tipo == "EXC" else {})

    def linha_torta(linha) -> str:
        larguras.append((linha.actual_columns, linha.expected_columns))
        return "error"
    try:
        membro = sete_zip.abrir(corpo)
        if membro.nome != f"{nome_do_arquivo(tipo, competencia)}.txt":
            raise ErroDeContrato(f"{onde}: esperava só {nome_do_arquivo(tipo, competencia)}.txt no .7z")
        fluxo = io.BufferedReader(membro, 1 << 20)
        cabecalho = fluxo.readline(1 << 16).decode("utf-8").rstrip("\r\n").split(regras["coleta"]["separador"])
        if cabecalho != esperado:
            # Só os nomes do catálogo aparecem: num arquivo sem cabeçalho, a primeira linha é um registro.
            falta = [c for c in esperado if c not in cabecalho]
            raise ErroDeContrato(f"{onde}: o .txt tem {len(cabecalho)} colunas, e o contrato, {len(esperado)}" + (f"; faltam {falta[:5]}" if falta else ", noutra ordem ou com nome novo"))
        leitor = csv.open_csv(fluxo, csv.ReadOptions(block_size=1 << 23, column_names=esperado),
                              csv.ParseOptions(delimiter=regras["coleta"]["separador"], invalid_row_handler=linha_torta),
                              csv.ConvertOptions(include_columns=list(colunas.values()), column_types=dict.fromkeys(colunas.values(), pa.string()), strings_can_be_null=False))
        for lote in leitor:
            contado = pa.table(lote.columns, names=list(colunas)).group_by(list(colunas)).aggregate([([], "count_all")])
            partes.append(contado.rename_columns([*colunas, "n"]))
    except ErroDeContrato:
        raise
    except sete_zip.ErroDe7z as erro:
        raise ErroDeContrato(f"{onde}: {erro}") from None
    except pa.ArrowException:
        motivo = f"linha com {larguras[0][0]} colunas, e o cabeçalho, com {larguras[0][1]}" if larguras else "texto ou aspas que o leitor não entende, ou nenhuma linha"
        raise ErroDeContrato(f"{onde}: o .txt tem {motivo}") from None
    except UnicodeDecodeError:
        raise ErroDeContrato(f"{onde}: o cabeçalho do .txt não é UTF-8") from None
    if not any(p.num_rows for p in partes):
        raise ErroDeContrato(f"{onde}: arquivo sem nenhum registro")
    return pa.concat_tables(partes).group_by(list(colunas)).aggregate([("n", "sum")]).rename_columns([*colunas, "n"])


def _atraso(arquivo: int, movimentacao: int) -> int:
    return (arquivo // 100 - movimentacao // 100) * 12 + arquivo % 100 - movimentacao % 100


def conferir_arquivo(lido: pa.Table, tipo: str, competencia: int, regras: dict, de6: dict[str, str], onde: str) -> int:
    """O contrato de cada registro, sobre as contagens. Devolve quantos registros há."""
    k, atraso, linhas = regras["supressao"]["k"], regras["coleta"]["atraso_maximo_do_for"], lido.to_pylist()

    def exigir(ruim, o_que: str) -> None:
        if fora := sum(l["n"] for l in linhas if ruim(l)):
            raise ErroDeContrato(f"{onde}: {o_que} em {_quantos(fora, k)} registro(s)")
    aaaamm = lambda texto: re.fullmatch(r"20[0-9]{2}(0[1-9]|1[0-2])", texto) is not None
    exigir(lambda l: not aaaamm(l["mov"]) or not aaaamm(l["dec"]), "competência que não é um mês")
    exigir(lambda l: l["saldo"] not in MEDIDAS.values(), "saldomovimentação que não é 1 nem -1")
    exigir(lambda l: l["municipio"] != IGNORADO and l["municipio"] not in de6, f"município que não é da DTB nem {IGNORADO}")
    exigir(lambda l: int(l["mov"]) < 202001, "movimentação anterior a janeiro de 2020, quando o Novo CAGED começa,")
    meses = lambda l: _atraso(competencia, int(l["mov"]))
    if tipo == "MOV":
        exigir(lambda l: meses(l) != 0 or int(l["dec"]) != competencia or l["fora"] != "0", "declaração no prazo com outra competência, ou marcada como fora do prazo,")
    elif tipo == "FOR":
        exigir(lambda l: int(l["dec"]) != competencia or l["fora"] != "1", "declaração fora do prazo com outra competência, ou sem a marca de fora do prazo,")
        exigir(lambda l: not 1 <= meses(l) <= atraso, f"declaração fora do prazo com atraso que não é de 1 a {atraso} meses")
    else:
        exigir(lambda l: l["exc"] != str(competencia), "exclusão com outra competência")
        # A declaração pode ter competência posterior à da exclusão: a origem tem três assim, de 2021. Ela não entra na conta.
        exigir(lambda l: int(l["mov"]) > min(competencia, int(l["dec"])), "exclusão de uma movimentação posterior a ela, ou declarada antes de acontecer,")
    return sum(l["n"] for l in linhas)


# ---------------------------------------------------------------------------------------------------------------
# MOV + FOR - EXC


@dataclass
class Contado:
    """Um ano, com os valores verdadeiros: não sai do pipeline. As contagens são {tabela: {medida: matriz}}, com uma linha por município de
    `codigos` e uma coluna por mês, ou uma só, no total do ano."""
    codigos: list[str]
    contagem: dict[str, dict]
    ignorado: dict[str, int]
    meses: dict[int, dict[str, int]]    # {AAAAMM: total do país, com os ignorados}

    def brasil(self) -> dict[str, int]:
        return {m: sum(t[m] for t in self.meses.values()) for m in MEDIDAS}


def reconciliar(ano: int, lidos: dict[tuple[str, int], pa.Table], regras: dict, municipios: dict[str, str]) -> Contado:
    """MOV + FOR - EXC de um ano, com os arquivos até o corte dele."""
    import numpy as np
    onde = f"{ONDE} de {ano}"
    novos = {c: primeiro for c, primeiro in (regras.get("municipios_novos") or {}).items() if ano < primeiro}
    codigos = sorted(c for c in municipios if c not in novos)
    # A última linha é a do município ignorado.
    linha = {c[:6]: i for i, c in enumerate([*codigos, IGNORADO])}
    medida, antes_da_hora = {v: m for m, v in MEDIDAS.items()}, set()
    conta = {m: np.zeros((len(linha), 12), dtype=np.int64) for m in MEDIDAS}
    for (tipo, competencia), lido in lidos.items():
        if not ano * 100 < competencia <= corte(ano):
            continue
        for l in lido.filter(pc.starts_with(lido["mov"], str(ano))).to_pylist():
            if l["municipio"] not in linha:
                antes_da_hora.add(l["municipio"])
                continue
            conta[medida[l["saldo"]]][linha[l["municipio"]], int(l["mov"][4:]) - 1] += TIPOS[tipo] * l["n"]
    if antes_da_hora:
        raise ErroDeContrato(f"{onde}: {sorted(c for c in novos if c[:6] in antes_da_hora)} só devia aparecer depois: revise municipios_novos em catalogo/caged.yaml")
    return Contado(codigos, {ANUAL: {m: v[:-1].sum(axis=1, keepdims=True) for m, v in conta.items()}, MENSAL: {m: v[:-1] for m, v in conta.items()}},
                   {m: int(v[-1].sum()) for m, v in conta.items()}, {ano * 100 + i + 1: {m: int(v[:, i].sum()) for m, v in conta.items()} for i in range(12)})


def conferir_fechado(ano: int, contado: Contado, regras: dict) -> None:
    onde, esperado, brasil = f"{ONDE} de {ano}", regras["fechados"][ano], contado.brasil()
    if (brasil, contado.ignorado) != (esperado["brasil"], esperado["municipio_ignorado"]):
        # Os números do catálogo são do país. Os do arquivo, também.
        k = regras["supressao"]["k"]
        texto = lambda t: " e ".join(f"{_quantos(n, k)} {ROTULOS[m]}" for m, n in t.items())
        raise ErroDeContrato(f"{onde}: {texto(brasil)} no país, {texto(contado.ignorado)} sem município, e o catálogo, conferido com o ministério, tem "
                             f"{texto(esperado['brasil'])}, {texto(esperado['municipio_ignorado'])}. A origem trocou os arquivos: meça de novo antes de aceitar")
    for m, valores in contado.contagem[MENSAL].items():
        if ruins := int((valores < 0).any(axis=1).sum()):
            raise ErroDeContrato(f"{onde}: o EXC tira mais {ROTULOS[m]} do que o MOV e o FOR põem em {ruins} município(s). Os arquivos não são da mesma versão")
    if vazios := [mes for mes, t in contado.meses.items() if not all(t.values())]:
        raise ErroDeContrato(f"{onde}: ano fechado sem nenhuma movimentação em {vazios}")
    sem = [c for c, *n in zip(contado.codigos, *(contado.contagem[ANUAL][m][:, 0] for m in MEDIDAS)) if not any(n)]
    if len(sem) > regras["coleta"]["maximo_municipios_sem_registro"]:
        raise ErroDeContrato(f"{onde}: {len(sem)} municípios sem nenhuma movimentação, como {sem[:3]}")


# ---------------------------------------------------------------------------------------------------------------
# Supressão e ataque


def exigir_motores() -> None:
    """Antes de baixar qualquer coisa: sem os dois motores, nada pode ser gravado."""
    try:
        import numpy  # noqa: F401
        import pandas  # noqa: F401
        import scipy.optimize  # noqa: F401
    except ImportError as erro:
        raise ErroDeDeducao(f"{ONDE}: falta {erro.name}. A supressão e os dois motores de dedução precisam de requirements-sih.txt") from None


def montar_vista(valores, uf, k: int):
    """(o que quem lê vê de uma medida: o ano e os meses de cada município, com os totais da UF e do Brasil conhecidos, no ano e em cada mês;
    a posição de cada célula em `valores`). Zero é público, e não entra. "rede" é o nome que educacao.Cubo dá à dimensão livre: aqui, o mês."""
    import numpy as np

    from . import educacao
    posicoes = np.flatnonzero(valores)
    linha, coluna = np.divmod(posicoes, valores.shape[1])
    cubo = educacao.Cubo({"codigo": linha, "uf": uf[linha], "rede": coluna}, valores.ravel()[posicoes])
    return educacao.Vista(cubo, [("codigo",), ("codigo", "rede")], [("uf", "rede"), ("uf",), ("rede",), ()], k), posicoes


def suprimir_medida(mensal, uf, regras: dict, onde: str) -> tuple[dict, int]:
    """({tabela: máscara das ocultas}, rodadas de reforço) de uma medida. Primária, complementar e reforço, até os dois motores darem zero."""
    import numpy as np

    from . import educacao
    vista, posicoes = montar_vista(mensal, uf, regras["supressao"]["k"])
    try:
        deducao = educacao.suprimir_ate_passar(vista, regras["supressao"]["reforco_max_rodadas"], True, onde)
    except educacao.ErroDeDeducao as erro:
        raise ErroDeDeducao(str(erro)) from None
    # O reforço pode desistir de uma soma de UF ou do Brasil. Aqui não vale: o ministério divulga todas.
    if perdidas := deducao["margens_que_nao_podem_ser_publicadas"]:
        raise ErroDeDeducao(f"{onde}: só passaria se {perdidas} total(is) de UF ou do Brasil fossem desconhecidos, e eles são públicos")
    ocultas = {ANUAL: np.zeros((len(mensal), 1), dtype=bool), MENSAL: np.zeros(mensal.shape, dtype=bool)}
    ocultas[ANUAL][np.unique(posicoes // mensal.shape[1]), 0] = vista.oculta[("codigo",)]
    ocultas[MENSAL].ravel()[posicoes] = vista.oculta[("codigo", "rede")]
    return ocultas, len(deducao["rodadas"]) - 1


def suprimir(contado: Contado, municipios: dict[str, str], regras: dict, onde: str) -> tuple[dict, dict]:
    """({tabela: {medida: matriz mascarada, com o saldo}}, situação). ErroDeDeducao se uma tabela passa do critério de publicação."""
    import numpy as np

    from . import educacao
    siglas = sorted(set(municipios.values()))
    uf = np.array([siglas.index(municipios[c]) for c in contado.codigos], dtype=np.int64)
    ocultas, rodadas = {}, {}
    for m in MEDIDAS:
        ocultas[m], rodadas[m] = suprimir_medida(contado.contagem[MENSAL][m], uf, regras, f"{onde}, {m}")
    publicado, situacao, criterio = {}, {}, regras["supressao"]["criterio_publicacao"]
    for nome, valores in contado.contagem.items():
        situacao[nome] = {}
        for m in MEDIDAS:
            situacao[nome][m] = medida = educacao._medir(valores[m], ocultas[m][nome])
            for pct, limite in (("pct_valor_oculto", "valor_oculto_pct_max"), ("pct_celulas_ocultas", "celulas_ocultas_pct_max")):
                if medida[pct] > criterio[limite]:
                    raise ErroDeDeducao(f"{onde}, {nome}, {m}: {pct} de {medida[pct]}, acima de {criterio[limite]}: a tabela não sai com tanta coisa oculta")
        sem_saldo = np.logical_or.reduce([ocultas[m][nome] for m in MEDIDAS])
        situacao[nome]["saldo"] = {"celulas": int(sem_saldo.size), "celulas_ocultas": int(sem_saldo.sum()), "pct_celulas_ocultas": round(100 * float(sem_saldo.mean()), 2)}
        publicado[nome] = {m: np.ma.array(valores[m], mask=ocultas[m][nome]) for m in MEDIDAS}
        publicado[nome]["saldo"] = np.ma.array(valores["admissoes"] - valores["desligamentos"], mask=sem_saldo)
    return publicado, {"tabelas": situacao, "rodadas_de_reforco": rodadas}


def do_arquivo(tabela: pa.Table, ano: int, linhas: int) -> dict:
    """As colunas de um ano numa tabela pronta, como matrizes de `linhas` municípios: o que quem baixou o arquivo tem."""
    import numpy as np
    do_ano = tabela.filter(pc.equal(tabela["ano"], ano))
    return {m: np.ma.array(do_ano[m].fill_null(0).to_numpy().astype(np.int64), mask=do_ano[m].is_null().to_numpy()).reshape(linhas, -1) for m in (*MEDIDAS, "saldo")}


def deduzir(publicado: dict, contado: Contado, municipios: dict[str, str], k: int) -> dict[str, int]:
    """O ataque: as duas tabelas de um ano, juntas, com cada valor visível, os nulos e os totais verdadeiros de UF e do Brasil. Nada da
    supressão entra aqui. `contado` só dá as somas e a prova de que o ataque não errou.

    Primeiro, a conta de cada célula: com o saldo e uma das medidas à vista, a outra sai por subtração. Depois, os dois motores. Onde só o
    saldo aparece, ele amarra as duas medidas ocultas, e entra no sistema como a soma que é: a maior é a menor mais o saldo, sem o sinal.
    Devolve quantas células cada passo achou: as contagens pequenas, ou erradas, à vista; as ocultas que o saldo entrega; e as ocultas
    pequenas que cada motor deixa exatas. Os motores só rodam quando os dois primeiros dão zero."""
    import numpy as np

    from . import deducao, deducao_lp, educacao
    siglas = sorted(set(municipios.values()))
    uf = np.array([siglas.index(municipios[c]) for c in contado.codigos], dtype=np.int64)
    ver = lambda nome, m: ~np.ma.getmaskarray(publicado[nome][m])
    achado, amarradas = {"a_vista": 0, "por_subtracao": 0, "intervalos": 0, "programacao_linear": 0}, []
    for nome, verdade in contado.contagem.items():
        a, d = (verdade[m] for m in MEDIDAS)
        for m, certo in (("admissoes", a), ("desligamentos", d), ("saldo", a - d)):
            errada = np.ma.getdata(publicado[nome][m]) != certo
            achado["a_vista"] += int((ver(nome, m) & (errada | ((m != "saldo") & (certo >= 1) & (certo < k)))).sum())
        va, vd, vs = (ver(nome, m) for m in (*MEDIDAS, "saldo"))
        achado["por_subtracao"] += int((vs & (va != vd)).sum())
        amarradas += [(nome, int(c)) for c in np.flatnonzero(vs & ~va & ~vd)]
    if any(achado.values()):
        return achado

    # Os nós: cada tabela tem as admissões, os desligamentos e, no fim, o saldo sem sinal de cada célula amarrada, das duas tabelas: assim a
    # soma dos meses no ano continua fechando.
    saldo = np.array([abs(int((contado.contagem[n]["admissoes"] - contado.contagem[n]["desligamentos"]).ravel()[c])) for n, c in amarradas], dtype=np.int64)
    lo, hi, verdadeiro, escondida, arestas = {}, {}, {}, {}, []

    def no(nome: str, valor, oculta, conhecido: bool = True) -> None:
        verdadeiro[nome], escondida[nome] = valor, oculta
        lo[nome] = np.where(oculta, 1 if conhecido else 0, valor)
        hi[nome] = np.where(oculta, deducao.INF, valor)
    juntar = lambda partes: np.concatenate([np.asarray(p).ravel() for p in partes])
    n_ano, extras = 2 * len(contado.codigos), np.arange(saldo.size)
    for nome, verdade in contado.contagem.items():
        largura = verdade["admissoes"].shape[1]
        no(nome, juntar([*(verdade[m] for m in MEDIDAS), saldo]), juntar([*(~ver(nome, m) for m in MEDIDAS), np.zeros(saldo.size, dtype=bool)]))
        municipio, coluna = np.divmod(np.arange(len(contado.codigos) * largura), largura)
        margem, por_medida = uf[municipio] * largura + coluna, len(siglas) * largura
        # O resto recebe os saldos, que não são de UF nenhuma.
        indice = juntar([margem, por_medida + margem, np.full(saldo.size, 2 * por_medida)])
        somas = np.bincount(indice, weights=verdadeiro[nome], minlength=2 * por_medida + bool(saldo.size)).astype(np.int64)
        no(f"uf:{nome}", somas, np.zeros(somas.size, dtype=bool))
        arestas.append((nome, f"uf:{nome}", indice))
        if nome != ANUAL:
            arestas.append((nome, ANUAL, juntar([municipio, len(contado.codigos) + municipio, n_ano + extras])))
        minhas = [(i, c) for i, (n, c) in enumerate(amarradas) if n == nome]
        if minhas:
            # Dois jeitos de somar o mesmo nó: a medida maior, e a menor mais o saldo. O que sobra cai no mesmo lugar nos dois, e a soma é igual.
            tamanho, sobra = verdadeiro[nome].size, len(minhas)
            maior, menor_e_saldo = np.full(tamanho, sobra, dtype=np.int64), np.full(tamanho, sobra, dtype=np.int64)
            for j, (i, c) in enumerate(minhas):
                do_a, do_d = c, municipio.size + c
                cresce = verdade["admissoes"].ravel()[c] >= verdade["desligamentos"].ravel()[c]
                maior[do_a if cresce else do_d] = menor_e_saldo[do_d if cresce else do_a] = menor_e_saldo[2 * municipio.size + i] = j
            pares = np.bincount(maior, weights=verdadeiro[nome], minlength=sobra + 1).astype(np.int64)
            no(f"par:{nome}", pares, np.ones(sobra + 1, dtype=bool), conhecido=False)
            arestas += [(nome, f"par:{nome}", maior), (nome, f"par:{nome}", menor_e_saldo)]

    sistema = deducao.Sistema(k)
    for nome in lo:
        sistema.no(nome, np.where(escondida[nome], deducao.LIVRE, deducao.VISIVEL), verdadeiro[nome], nome in contado.contagem, lo=lo[nome], hi=hi[nome])
    for aresta in arestas:
        sistema.aresta(*aresta)
    sistema.propagar()
    sistema.conferir_solidez()
    # Só as tabelas publicadas são alvo: os nós de apoio repetem as células delas.
    alvos = {nome: escondida[nome] for nome in contado.contagem}
    achado["intervalos"] = sum(int((m & (sistema.nos[nome].lo == sistema.nos[nome].hi) & (verdadeiro[nome] < k)).sum()) for nome, m in alvos.items())

    def linear(mascaras: dict) -> int:
        r = deducao_lp.atacar([(lo, hi)], arestas, [], [mascaras], k, [])
        return sum(r["reveladas"][0].values()) + r["detalhe"]["inconclusivas"]
    achadas = linear(alvos) if any(m.any() for m in alvos.values()) else 0
    if achadas and not achado["intervalos"]:
        # O motor desiste do que passa de LIMITE_INTEIRO células por chamada: as que sobram voltam a ele em partes que cabem nele.
        candidatas, limite, achadas = educacao._candidatas((lo, hi), arestas, alvos, k), deducao_lp.LIMITE_INTEIRO, 0
        for i in range(0, len(candidatas), limite):
            mascaras = {}
            for nome, c in candidatas[i:i + limite]:
                mascaras.setdefault(nome, np.zeros(lo[nome].size, dtype=bool))[c] = True
            achadas += linear(mascaras)
    return achado | {"programacao_linear": achadas}


def atacar(publicado: dict, contado: Contado, municipios: dict[str, str], k: int, onde: str) -> dict[str, int]:
    """`deduzir` contra o que vai para o disco. Levanta se qualquer passo achou uma célula."""
    achado = deduzir(publicado, contado, municipios, k)
    if any(achado.values()):
        raise ErroDeDeducao(f"{onde}: o ataque ao arquivo pronto achou contagem de 1 a {k - 1}, ou célula que não confere ({achado})")
    return achado


# ---------------------------------------------------------------------------------------------------------------
# Arquivos


def tabela_final(nome: str, anos: dict[int, tuple[list[str], dict]]) -> pa.Table:
    """Uma linha por ano, município e, na mensal, mês, nessa ordem. Nulo é contagem oculta, e zero é zero."""
    partes, meses = [], list(range(1, 13)) if nome == MENSAL else [None]
    for ano, (codigos, medidas) in sorted(anos.items()):
        colunas = {"codigo": pa.array([c for c in codigos for _ in meses], pa.string()), "ano": pa.array([ano] * (len(codigos) * len(meses)), pa.int16())}
        if nome == MENSAL:
            colunas["mes"] = pa.array(meses * len(codigos), pa.int8())
        for m in (*MEDIDAS, "saldo"):
            # Debaixo do nulo vai zero, e não a contagem escondida.
            colunas[m] = pa.array(medidas[m].filled(0).ravel(), pa.int32(), mask=medidas[m].mask.ravel())
        partes.append(pa.table(colunas))
    return pa.concat_tables(partes).combine_chunks()


def gravar(tabelas: dict[str, pa.Table], resumo: dict, saida: Path, regras: dict) -> dict:
    """Os Parquets e, por último, caged.json com o SHA-256 de cada um: sem ele, a pasta não vale. A pasta só muda depois que todos os
    arquivos cabem no limite. Devolve o resumo."""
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


def ler_da_origem(regras: dict, de6: dict[str, str], cache: Path | None, ftp, registrar) -> tuple[dict, dict, dict]:
    """({(tipo, competência): contagens}, {nome: fonte}, {tipo: registros}): todos os pedidos ao ministério e o contrato de cada arquivo,
    antes de qualquer conta. Os registros viram contagem arquivo a arquivo e não saem da memória."""
    competencias = conferir_competencias(regras, ftp)
    itens = [(t, c) for c in competencias for t in TIPOS]

    def um(item: tuple[str, int]):
        onde = f"{ONDE}: {nome_do_arquivo(*item)}"
        corpo, fonte = do_ftp(caminho_do_arquivo(*item), cache, ftp)
        lido = ler_7z(corpo, *item, regras, onde)
        return lido, fonte, conferir_arquivo(lido, *item, regras, de6, onde)
    lidos, fontes, registros = {}, {}, collections.Counter()
    executor = ThreadPoolExecutor(regras["coleta"]["conexoes"])
    try:
        for item, (lido, fonte, n) in zip(itens, executor.map(um, itens)):
            lidos[item], fontes[nome_do_arquivo(*item)] = lido, fonte | {"registros": n if n >= regras["supressao"]["k"] else None}
            registros[item[0]] += n
            if item[0] == "EXC" and item[1] % 100 == 12 or item == itens[-1]:
                registrar(f"lidos os arquivos até {item[1]}: " + ", ".join(f"{registros[t]} registros de {t}" for t in TIPOS))
    finally:
        # Na primeira falha, os que ainda não começaram são descartados: não adianta baixar o resto.
        executor.shutdown(wait=True, cancel_futures=True)
    return lidos, fontes, dict(registros)


def coletar(municipios: dict[str, str], saida: Path, cache: Path | None = None, regras: dict | None = None, ftp=None,
            agora: datetime | None = None, registrar=lambda texto: None) -> dict:
    """Os Parquets e o resumo, numa pasta que só muda quando tudo passou."""
    regras, ftp = regras or carregar_regras(), ftp or Mte()
    coletado_em = (agora or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    exigir_motores()
    de6, sup, base = correspondencia(municipios), regras["supressao"], regras["base"]
    if cache is not None:
        cache = Path(cache)
        cache.mkdir(parents=True, exist_ok=True)
    lidos, fontes, registros = ler_da_origem(regras, de6, cache, ftp, registrar)
    ultima, contados = max(c for _, c in lidos), {}
    for ano in regras["fechados"]:
        contados[ano] = reconciliar(ano, lidos, regras, municipios)
        conferir_fechado(ano, contados[ano], regras)
    preliminares, visivel = {}, lambda n: n if n >= sup["k"] else None
    for ano in regras["preliminares"]:
        meses = {mes: t for mes, t in reconciliar(ano, lidos, regras, municipios).meses.items() if mes <= ultima}
        preliminares[str(ano)] = {"situacao": "preliminar", "na_tabela": False, "arquivos_ate": ultima, "meses": {
            str(mes): {m: visivel(n) for m, n in t.items()} | {"saldo": t["admissoes"] - t["desligamentos"] if all(visivel(n) for n in t.values()) else None}
            for mes, t in meses.items()}}
    del lidos
    prontos, anos = {}, {}
    for ano, contado in contados.items():
        onde = f"{ONDE} de {ano}"
        prontos[ano], situacao = suprimir(contado, municipios, regras, onde)
        brasil = contado.brasil()
        anos[str(ano)] = {"situacao": "fechado", "arquivos_ate": corte(ano), "brasil": brasil | {"saldo": brasil["admissoes"] - brasil["desligamentos"]},
                          "municipio_ignorado": contado.ignorado, "municipios": len(contado.codigos), "supressao": situacao}
        registrar(f"{ano}: {brasil['admissoes']} admissões, {brasil['desligamentos']} desligamentos; ocultos por tabela: "
                  + ", ".join(f"{nome} {s['admissoes']['pct_celulas_ocultas']}% e {s['desligamentos']['pct_celulas_ocultas']}%" for nome, s in situacao["tabelas"].items()))
    tabelas = {nome: tabela_final(nome, {ano: (contados[ano].codigos, p[nome]) for ano, p in prontos.items()}) for nome in regras["tabelas"]}
    for ano, contado in contados.items():
        # As tabelas prontas, e não as máscaras: é o que quem baixa tem na mão.
        lidas = {nome: do_arquivo(t, ano, len(contado.codigos)) for nome, t in tabelas.items()}
        anos[str(ano)]["ataque_ao_arquivo_pronto"] = atacar(lidas, contado, municipios, sup["k"], f"{ONDE} de {ano}")
        registrar(f"{ano}: dedução: zero por subtração e nos dois motores, com as duas tabelas juntas")
    resumo = {
        "coletado_em": coletado_em, "catalogo": "catalogo/caged.yaml", "publicacao": regras["publicacao"],
        "base": {c: base[c] for c in ("id", "nome", "orgao", "licenca")},
        "supressao": {c: sup[c] for c in ("aplica", "k", "regra", "mascara", "saldo", "motores", "margens_supostas_conhecidas", "criterio_publicacao")},
        "ressalvas": regras["ressalvas"],
        "tabelas": {nome: {c: t[c] for c in ("arquivo", "chave", "rotulo")} for nome, t in regras["tabelas"].items()},
        "municipios_novos": regras.get("municipios_novos") or {},
        "registros_lidos": registros, "anos": anos, "preliminares": preliminares, "fontes": fontes}
    return gravar({regras["tabelas"][nome]["arquivo"]: t for nome, t in tabelas.items()}, resumo, Path(saida), regras)


# ---------------------------------------------------------------------------------------------------------------
# Alcance


def alcance(ftp=None) -> dict:
    """Se o FTP responde, a última competência e o tamanho dos três arquivos dela. Nenhum arquivo é baixado."""
    ftp, inicio, saida = ftp or Mte(tentativas=1), time.monotonic(), {"url": f"ftp://{FTP}{PASTA}"}
    try:
        ano = max(n for n in ftp.listar(PASTA) if re.fullmatch(r"20[0-9]{2}", n))
        ultima = max(int(n) for n in ftp.listar(f"{PASTA}/{ano}") if re.fullmatch(r"20[0-9]{4}", n))
        saida |= {"ultima_competencia": ultima, "arquivos": {t: ftp.ficha(caminho_do_arquivo(t, ultima)) for t in TIPOS}}
    except (rede.ErroDeRede, ValueError) as erro:
        saida["erro"] = str(erro) if isinstance(erro, rede.ErroDeRede) else "o FTP respondeu sem nenhuma competência"
    return saida | {"segundos": round(time.monotonic() - inicio, 2)}


# ---------------------------------------------------------------------------------------------------------------
# Linha de comando


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.caged")
    sub = parser.add_subparsers(dest="comando", required=True)
    p = sub.add_parser("coletar", help="precisa de requirements-sih.txt")
    p.add_argument("--municipios", type=Path, required=True, help="ibge.json de `python -m pipeline coletar`: a lista de municípios da DTB")
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--cache", type=Path, metavar="PASTA",
                   help="guarda os .7z da origem, com registros individuais: nunca no git, e apague no fim. Recusada em CI")
    p = sub.add_parser("alcance", help="se o FTP do Novo CAGED responde a esta máquina")
    p.add_argument("--saida", type=Path, required=True)
    sub.add_parser("publicacao", help="publicar=true ou false, para $GITHUB_OUTPUT")
    args = parser.parse_args(argv)
    if args.comando == "publicacao":
        try:
            print(f"publicar={'true' if publicar_no_site(carregar_regras()) else 'false'}")
        except ErroDeRegras as erro:
            print(f"::error title={ONDE}, publicação::{erro}", file=sys.stderr)
            return 1
        return 0
    if args.comando == "alcance":
        achado = alcance()
        args.saida.parent.mkdir(parents=True, exist_ok=True)
        _gravar_json(args.saida, achado)
        print(f"{achado['url']}: " + (achado["erro"] if "erro" in achado else f"última competência {achado['ultima_competencia']}") + f", em {achado['segundos']} s")
        return 0
    try:
        regras = carregar_regras()
        if args.cache is not None and (os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS")):
            raise ErroDeRegras("--cache não vale em CI: os arquivos da origem têm um registro por pessoa e não ficam no disco do runner")
        resumo = coletar(ler_municipios(args.municipios), args.saida, args.cache, regras, registrar=lambda texto: print(texto, flush=True))
    except (ErroDeContrato, ErroDeRegras, ErroDeDeducao, rede.ErroDeRede) as erro:
        print(f"::error title={ONDE}, {type(erro).__name__}::{erro}")
        return 1
    for nome, arquivo in resumo["arquivos"].items():
        print(f"{nome}: {arquivo['linhas']} linhas, {arquivo['bytes']} bytes, em {args.saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
