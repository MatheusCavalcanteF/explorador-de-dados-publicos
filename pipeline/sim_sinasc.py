"""Óbitos (SIM) e nascidos vivos (SINASC) por município de residência e ano. Coleta, contrato, supressão, teste de dedução e os
arquivos agregados. Fora do site enquanto o catálogo não mandar publicar.

    python -m pipeline.sim_sinasc coletar --municipios build/coleta/ibge.json --saida build/sim_sinasc [--cache PASTA] [--no-ar PASTA]
                                          [--isolar build/coleta]
        Baixa do OpenDataSUS (e do FTP do DATASUS, onde o catálogo manda) os anos de catalogo/sim_sinasc.yaml, confere tudo, conta por
        município de residência, oculta as contagens pequenas e ataca o resultado com os dois motores. Grava obitos.parquet,
        nascidos_vivos.parquet e sim_sinasc.json. Se algo não passa, nada é gravado. **Precisa de requirements-sih.txt**: a supressão
        usa numpy e pandas, a programação linear usa scipy, e o .dbc do FTP usa datasus-dbc. São 2,2 GB de download. Com --no-ar, a
        pasta de `sim_sinasc_no_ar consultar` ou uma saída deste comando que já foi publicada, os anos fechados dela são copiados, e só os
        outros são baixados.

    python -m pipeline.sim_sinasc consultar [--isolar build/coleta]
        Só pergunta ao DATASUS se os anos fechados e preliminares são os do catálogo, sem baixar arquivo nenhum. É o primeiro passo no
        Publicar: se a origem não responde, os seguintes nem rodam.

    python -m pipeline.sim_sinasc alcance --saida build/medicao/alcance.json
        Um pedido pequeno a cada rota oficial, para saber quais respondem a esta máquina. Nunca termina com erro.

    python -m pipeline.sim_sinasc publicacao
        publicar=true ou publicar=false, por publicacao.site do catálogo. A saída vai para $GITHUB_OUTPUT, e por isso os erros saem em
        stderr. Este, o alcance e a consulta só usam requirements.txt.

As regras estão em catalogo/sim_sinasc.yaml e saíram da medição da fonte real (docs/medicoes/scripts/medir_sim_sinasc.py).

**Registros individuais.** Cada linha da origem é uma pessoa que morreu ou nasceu. Do arquivo só são lidas as colunas do contrato, que
não têm nome, e elas viram contagem na memória. Nenhum registro é gravado em `saida`, no log nem em mensagem de erro: elas dizem o ano e
o que mudou, nunca a linha, a data nem quantos são, quando são menos de k. O texto do erro do leitor de CSV também não passa, porque ele
traz a linha inteira. Com --cache, PASTA guarda os arquivos como vieram: nunca vai para o git, nem para cache ou artefato do Actions, e
o comando recusa a opção junto com --isolar, que é a do Publicar.

**O que --isolar cobre.** Só `ler_da_origem`: os pedidos ao S3 e ao FTP e o contrato do que veio deles. Falha ali vai para reprovadas.json,
e a base segue com a versão que está no site (isoladas.py). Tudo o que vem depois dela, ou antes, para o job sem gravar nada, e o site
anterior continua no ar: motor que falta, regra errada, lista de municípios, versão no ar que não se lê, supressão, os dois motores e
critério de publicação. A fronteira é o lugar da falha, e não o tipo dela, porque ErroDeVersoes, da versão no ar, é um ErroDeContrato, como o
de um .csv sem uma coluna. A exceção é o catálogo que contradiz a versão no ar: `ler_da_origem` o confere antes do primeiro pedido, com
ErroDeRegras, que nunca é falha de fonte.

**Residência, e nunca ocorrência.** O município é o de residência de quem morreu ou da mãe (CODMUNRES). O do óbito ou do parto
(CODMUNOCOR, CODMUNNASC) nem é lido. O código tem 6 dígitos e vira o de 7 pela DTB, como no SIH e no CNES. UF com 0000 é residência
ignorada: conta no total do país e em nenhum município.

**Fechado e preliminar.** O DATASUS diz o que é definitivo pela pasta do FTP, e a coleta reprova se ela não disser o mesmo que o
catálogo. Ano fechado tem o número exato de registros fixado no catálogo, o do TabNet quando ele entra. O preliminar passa pelo mesmo contrato e só
aparece em sim_sinasc.json, com o total do país: um ano pela metade não é total anual, e a cada prévia nova a diferença para a anterior
entregaria contagens pequenas.

**Ano publicado fica congelado.** O DATASUS regrava anos fechados, e quem guardasse duas versões do mesmo ano acharia contagens pequenas por
subtração. Com --no-ar, todo ano fechado que está no ar sai de lá como está: linhas, células ocultas, totais, origem, data da coleta e regras
do cálculo. O arquivo dele nem é pedido, e regra ou lista de municípios nova não o muda. O catálogo precisa continuar dizendo dele o que está
no ar. Ano novo passa por tudo, como numa primeira publicação, e na execução seguinte já é um dos congelados.

**Contrato.** A coleta reprova quando:
- o .zip não abre, está cifrado ou tem outro arquivo dentro; ou o .csv perdeu uma coluna, ou tem linha com outra largura;
- a origem não diz a data de modificação, ou já tem o arquivo de um ano que o catálogo não conhece;
- um ano fechado não tem os doze meses, ou tem outro número de registros ou de residências ignoradas;
- uma residência não é município da DTB nem UF com 0000, uma data não é do ano, ou um óbito é fetal, fora das exceções do catálogo;
- municípios demais ficam sem registro, ou um município novo aparece antes do ano em que a origem passou a usar o código dele.

**Supressão.** Primária (1 a k-1) e complementar, com reforço até os dois motores darem zero, pela montagem de educacao.py sobre
supressao.py, deducao.py e deducao_lp.py. Quem lê conhece o total de cada UF e o do Brasil. Depois, `atacar` recomeça do zero, com a
tabela que vai para o disco e as somas, sem saber de máscara nenhuma. Zero é público, e célula oculta vale ao menos 1.
"""
from __future__ import annotations

import argparse
import collections
import ftplib
import io
import json
import re
import sys
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.csv as pc
import pyarrow.parquet as pq
import yaml

from . import dtb, isoladas, rede
from .contrato import ErroDeContrato
from .inep import ILEGIVEL
from .pib import PASTA_NO_SITE, _gravar_json, _ler_indice, ler_municipios

CATALOGO = Path(__file__).resolve().parent.parent / "catalogo" / "sim_sinasc.yaml"
LEITOR = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
BASE = "ms_sim_sinasc"
ONDE = "SIM e SINASC"
S3 = "https://s3.sa-east-1.amazonaws.com/ckan.saude.gov.br/"
FTP = "ftp.datasus.gov.br"
RESUMO, INDICE = "sim_sinasc.json", "indice.json"
TABELAS = ("obitos", "nascidos_vivos")
MOTORES = ["intervalos", "programacao_linear"]
UM_KB = {"Range": "bytes=0-1023"}
# Um pedido pequeno a cada rota oficial e sem credencial. A coleta usa o S3 e o FTP; as outras são para comparar o alcance. A API é
# pedida na página dela: a rota de dados devolveria registros individuais.
ROTAS = {
    "s3_obitos": (S3 + "SIM/csv/Mortalidade_Geral_2026_csv.zip", UM_KB),
    "s3_nascidos_vivos": (S3 + "SINASC/csv/SINASC_2026_csv.zip", UM_KB),
    "catalogo": ("https://dadosabertos.saude.gov.br/dataset/sim", None),
    "api": ("https://apidadosabertos.saude.gov.br/v1/", None),
    "tabnet": ("http://tabnet.datasus.gov.br/cgi/deftohtm.exe?sim/cnv/obt10br.def", None),
}
ARQUIVO_FTP = "/dissemin/publicos/SIM/CID10/DORES/DOBR2024.dbc"


class ErroDeRegras(ValueError):
    """catalogo/sim_sinasc.yaml contradiz as próprias regras."""


class ErroDeDeducao(RuntimeError):
    """Os dois motores não deram zero, ou não puderam rodar. Nada é gravado."""


# ---------------------------------------------------------------------------------------------------------------
# Regras


def publicar_no_site(regras: dict) -> bool:
    return regras["publicacao"]["site"]


def pasta_no_site(regras: dict) -> str:
    return regras["superficie"]["pasta"]


def _contagem(valor) -> bool:
    return type(valor) is int and valor >= 0


def validar(regras: dict) -> None:
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroDeRegras(f"catalogo/sim_sinasc.yaml: {mensagem}")

    exigir(isinstance(regras, dict) and regras.get("versao") == 1, "versão 1")
    publicacao, superficie = regras.get("publicacao"), regras.get("superficie")
    exigir(isinstance(publicacao, dict) and set(publicacao) == {"site"} and type(publicacao["site"]) is bool, "publicacao só aceita site, como true ou false")
    exigir(isinstance(superficie, dict) and set(superficie) == {"pasta", "maximo_bytes_por_arquivo"}
           and PASTA_NO_SITE.fullmatch(str(superficie["pasta"])) and type(superficie["maximo_bytes_por_arquivo"]) is int,
           "superficie só aceita pasta, como dados/sim_sinasc, e maximo_bytes_por_arquivo")
    base = regras.get("base") or {}
    exigir(all(base.get(c) for c in ("nome", "orgao", "licenca")) and base.get("id") == BASE, f"base precisa de nome, orgao, licenca e do id {BASE}")

    sup = regras.get("supressao") or {}
    exigir(sup.get("aplica") is True, "supressao.aplica é true: são contagens de pessoas")
    exigir(type(sup.get("k")) is int and sup["k"] >= 5, "supressao.k é um inteiro de 5 para cima")
    exigir(sup.get("motivo_por_celula") is False, "supressao.motivo_por_celula é false: o motivo entrega a contagem")
    exigir(sup.get("motores") == MOTORES, f"supressao.motores é {MOTORES}: os dois precisam dar zero")
    exigir(type(sup.get("reforco_max_rodadas")) is int and sup["reforco_max_rodadas"] >= 0, "supressao.reforco_max_rodadas")
    exigir(sup.get("margens_supostas_conhecidas") == ["uf", "brasil"], "supressao.margens_supostas_conhecidas são uf e brasil")
    criterio = sup.get("criterio_publicacao") or {}
    exigir(all(type(criterio.get(c)) in (int, float) and 0 <= criterio[c] <= 100 for c in ("valor_oculto_pct_max", "celulas_ocultas_pct_max")),
           "supressao.criterio_publicacao com valor_oculto_pct_max e celulas_ocultas_pct_max, de 0 a 100")
    exigir(all(isinstance(r, dict) and r.get("entra") is False and str(r.get("motivo") or "").strip() for r in (sup.get("recortes_medidos") or {"": None}).values()),
           "supressao.recortes_medidos: cada um com entra: false e o motivo")

    coleta = regras.get("coleta") or {}
    exigir(coleta.get("origem") == S3 and coleta.get("ftp") == FTP and coleta.get("separador") == ";", f"coleta: origem {S3}, ftp {FTP} e ;")
    exigir(type(coleta.get("minimo_do_mes_pct")) in (int, float) and 0 < coleta["minimo_do_mes_pct"] < 8, "coleta.minimo_do_mes_pct: menos que um doze avos")
    exigir(_contagem(coleta.get("maximo_municipios_sem_registro")), "coleta.maximo_municipios_sem_registro")
    tabelas = regras.get("tabelas")
    exigir(isinstance(tabelas, dict) and tuple(tabelas) == TABELAS, f"tabelas são {TABELAS}")
    for nome, t in tabelas.items():
        exigir(t.get("arquivo") == f"{nome}.parquet" and t.get("chave") == ["codigo", "ano"] and t.get("rotulo") and t.get("unidade"),
               f"{nome}: arquivo {nome}.parquet, chave, rotulo e unidade")
        origem = t.get("origem") or {}
        exigir(all("{ano}" in str(origem.get(c)) for c in ("arquivo", "membro")), f"{nome}: origem.arquivo e origem.membro com {{ano}}")
        exigir(origem.get("residencia") == "CODMUNRES" and origem.get("data") and origem.get("ocorrencia_nao_lida") not in (None, "CODMUNRES"),
               f"{nome}: a residência é CODMUNRES, e o município de ocorrência não é lido")
        exigir(all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in (origem.get("so_aceita") or {}).values()), f"{nome}: so_aceita, de listas de textos")
        pastas = origem.get("ftp") or {}
        exigir(all(str(pastas.get(c)).startswith("/dissemin/") for c in ("definitivos", "preliminares")) and pastas.get("prefixo"), f"{nome}: origem.ftp com as duas pastas e o prefixo")
        fechados, abertos = t.get("fechados"), t.get("preliminares")
        exigir(isinstance(fechados, dict) and fechados and all(type(a) is int and isinstance(f, dict) and set(f) == {"registros", "residencia_ignorada"}
                                                              and all(map(_contagem, f.values())) for a, f in fechados.items()),
               f"{nome}: fechados, com registros e residencia_ignorada de cada ano")
        # Um ignorado de 1 a k-1 no país seria uma contagem pequena, e o total menos os municípios a entregaria.
        exigir(all(f["residencia_ignorada"] == 0 or f["residencia_ignorada"] >= sup["k"] for f in fechados.values()), f"{nome}: residencia_ignorada de 1 a {sup['k'] - 1}")
        exigir(isinstance(abertos, list) and abertos and [*fechados, *abertos] == list(range(min(fechados), max(abertos) + 1)),
               f"{nome}: anos seguidos, com os preliminares por último")
        exigir(set(t.get("data_sem_zero") or []) <= set(fechados) and set(t.get("do_ftp") or {}) <= set(fechados), f"{nome}: data_sem_zero e do_ftp só com anos fechados")
        exigir(all(str(m or "").strip() for m in (t.get("do_ftp") or {}).values()), f"{nome}: do_ftp com o motivo")
        exigir(all(re.fullmatch(r"[0-9]{7}", str(c)) and isinstance(c, str) and type(a) is int for c, a in (t.get("municipios_novos") or {}).items()),
               f"{nome}: municipios_novos, com o código de 7 dígitos entre aspas e o primeiro ano dele na origem")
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


class Datasus:
    """O FTP do DATASUS: a lista de uma pasta e um arquivo inteiro, com nova tentativa. Quem não responde é ErroDeRede."""

    def __init__(self, tentativas: int = 3, espera: float = 5.0, dormir=time.sleep):
        self.tentativas, self.espera, self.dormir = tentativas, espera, dormir

    def _tentar(self, o_que: str, acao):
        for tentativa in range(self.tentativas):
            try:
                with ftplib.FTP(FTP, timeout=120) as f:
                    f.login()
                    f.voidcmd("TYPE I")
                    return acao(f)
            except ftplib.all_errors as erro:
                ultimo = f"{type(erro).__name__}: {erro}"
            if tentativa + 1 < self.tentativas:
                self.dormir(self.espera * (tentativa + 1))
        raise rede.ErroDeRede(f"ftp://{FTP}{o_que} não respondeu após {self.tentativas} tentativas ({ultimo})")

    def listar(self, pasta: str) -> list[str]:
        return self._tentar(pasta, lambda f: [n.rsplit("/", 1)[-1] for n in f.nlst(pasta)])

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


def conferir_anos(regras: dict, pedir, ftp) -> None:
    """O DATASUS dá como definitivos os anos fechados do catálogo, e só eles, e não há arquivo de um ano seguinte."""
    for nome, t in regras["tabelas"].items():
        origem, seguinte = t["origem"], max(t["preliminares"]) + 1
        url = S3 + origem["arquivo"].format(ano=seguinte)
        # Arquivo que não existe responde 403 no S3.
        status = pedir(url, metodo="HEAD").status
        if status == 200:
            raise ErroDeContrato(f"{ONDE}: a origem já tem o arquivo de {seguinte} ({url}). Meça com docs/medicoes/scripts/medir_sim_sinasc.py e revise "
                                 "catalogo/sim_sinasc.yaml.")
        if status not in (403, 404):
            raise ErroDeContrato(f"{ONDE}: HTTP {status} em {url}")
        no_ftp = {c: {int(m[1]) for n in ftp.listar(origem["ftp"][c]) if (m := re.fullmatch(origem["ftp"]["prefixo"] + r"(\d{4})\.dbc", n, re.I))}
                  for c in ("definitivos", "preliminares")}
        if falta := sorted(set(t["fechados"]) - no_ftp["definitivos"]):
            raise ErroDeContrato(f"{ONDE}, {nome}: {falta} fechado(s) no catálogo, e fora da pasta de definitivos do DATASUS ({origem['ftp']['definitivos']})")
        if virou := sorted(set(t["preliminares"]) & no_ftp["definitivos"]):
            raise ErroDeContrato(f"{ONDE}, {nome}: {virou} já é definitivo no DATASUS. Confira o arquivo do OpenDataSUS com o TabNet e passe para fechados "
                                 "em catalogo/sim_sinasc.yaml.")


def _data_http(last_modified: object) -> bool:
    try:
        return parsedate_to_datetime(last_modified) is not None
    except (TypeError, ValueError):
        return False


def _do_cache(cache: Path | None, url: str, identidade: dict) -> bytes | None:
    """A cópia guardada, se a origem ainda diz o mesmo dela e o SHA-256 confere."""
    guardado = _ler_indice(cache).get(url) or {}
    arquivo = cache / url.rsplit("/", 1)[-1]
    if None in identidade.values() or {c: guardado.get(c) for c in identidade} != identidade or not arquivo.is_file():
        return None
    corpo = arquivo.read_bytes()
    return corpo if rede.sha256(corpo) == guardado.get("sha256") else None


def _guardar(cache: Path, url: str, identidade: dict, corpo: bytes) -> None:
    arquivo = cache / url.rsplit("/", 1)[-1]
    parcial = arquivo.with_name(arquivo.name + ".part")
    parcial.write_bytes(corpo)
    parcial.replace(arquivo)
    _gravar_json(cache / INDICE, _ler_indice(cache) | {url: identidade | {"sha256": rede.sha256(corpo)}})


def do_s3(caminho: str, cache: Path | None, pedir) -> tuple[bytes, dict]:
    """(corpo, fonte) de um arquivo do OpenDataSUS."""
    url, corpo = S3 + caminho, None
    identificar = lambda r: {"tamanho": r.cabecalho("Content-Length"), "last_modified": r.cabecalho("Last-Modified"), "etag": r.cabecalho("ETag")}
    if cache is not None:
        # Recusa não traz ETag: segue para o pedido inteiro, que diz o status.
        identidade = identificar(pedir(url, metodo="HEAD"))
        corpo = _do_cache(cache, url, identidade)
    if corpo is None:
        resposta = pedir(url, tempo=600, descomprimir=False)
        if resposta.status != 200:
            raise ErroDeContrato(f"{ONDE}: HTTP {resposta.status} em {url}")
        corpo, identidade = resposta.corpo, identificar(resposta)
        if cache is not None:
            _guardar(cache, url, identidade, corpo)
    if not _data_http(identidade["last_modified"]):
        raise ErroDeContrato(f"{ONDE}: {url} sem cabeçalho Last-Modified válido ({identidade['last_modified']!r})")
    return corpo, {"url": url, "bytes": len(corpo), "last_modified": identidade["last_modified"], "sha256": rede.sha256(corpo)}


def do_ftp(caminho: str, cache: Path | None, ftp) -> tuple[bytes, dict]:
    """(corpo, fonte) de um arquivo do FTP do DATASUS, que diz a data em MDTM, e não em Last-Modified."""
    url, identidade = f"ftp://{FTP}{caminho}", ftp.ficha(caminho)
    if not re.fullmatch(r"[0-9]{14}", str(identidade["modificado_em"])):
        raise ErroDeContrato(f"{ONDE}: {url} sem data de modificação válida ({identidade['modificado_em']!r})")
    corpo = None if cache is None else _do_cache(cache, url, identidade)
    if corpo is None:
        corpo = ftp.baixar(caminho)
        if cache is not None:
            _guardar(cache, url, identidade, corpo)
    quando = datetime.strptime(identidade["modificado_em"], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
    return corpo, {"url": url, "bytes": len(corpo), "last_modified": quando.strftime("%a, %d %b %Y %H:%M:%S GMT"), "sha256": rede.sha256(corpo)}


# ---------------------------------------------------------------------------------------------------------------
# Leitura: só as colunas do contrato, e já como contagem


def _colunas(origem: dict) -> list[str]:
    return [origem["residencia"], origem["data"], *(origem.get("so_aceita") or {})]


def _valores(coluna) -> dict[str, int]:
    return {x["values"]: x["counts"] for x in coluna.value_counts().to_pylist()}


def ler_zip(zip_: bytes, ano: int, origem: dict, separador: str, onde: str) -> dict[str, dict[str, int]]:
    """{coluna do contrato: {valor: quantos}} do .csv dentro do .zip.

    Nenhum erro leva o texto do leitor: o do pyarrow traz a linha inteira do arquivo, que é o registro de uma pessoa."""
    membro, colunas, larguras = origem["membro"].format(ano=ano), _colunas(origem), []

    def linha_torta(linha) -> str:
        larguras.append((linha.actual_columns, linha.expected_columns))
        return "error"
    try:
        with zipfile.ZipFile(io.BytesIO(zip_)) as z:
            nomes = [m.filename for m in z.infolist()]
            if nomes != [membro]:
                raise ErroDeContrato(f"{onde}: esperava só {membro} no .zip, achei {nomes[:5]}")
            if (metodo := z.getinfo(membro).compress_type) not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise ErroDeContrato(f"{onde}: {membro} está no .zip com o método de compressão {metodo}, que não é o da origem")
            with z.open(membro) as f:
                cabecalho = [c.strip().strip('"') for c in f.readline(1 << 16).decode("latin-1").split(separador)]
            # Uns anos trazem o cabeçalho em maiúsculas, e outros, em minúsculas.
            achar = collections.defaultdict(list)
            for c in cabecalho:
                achar[c.upper()].append(c)
            if faltam := [c for c in colunas if len(achar[c]) != 1]:
                raise ErroDeContrato(f"{onde}: o .csv não tem, ou tem mais de uma vez, {faltam}, em {len(cabecalho)} colunas")
            nomes = {c: achar[c][0] for c in colunas}
            with z.open(membro) as f:
                tabela = pc.read_csv(f, pc.ReadOptions(block_size=1 << 24), pc.ParseOptions(delimiter=separador, invalid_row_handler=linha_torta),
                                     pc.ConvertOptions(include_columns=list(nomes.values()), column_types=dict.fromkeys(nomes.values(), pa.string()), strings_can_be_null=False))
    except ErroDeContrato:
        raise
    except pa.ArrowException:
        motivo = f"linha com {larguras[0][0]} colunas, e o cabeçalho, com {larguras[0][1]}" if larguras else "texto ou aspas que o leitor não entende"
        raise ErroDeContrato(f"{onde}: o .csv tem {motivo}") from None
    except (*ILEGIVEL, ValueError, RuntimeError) as erro:
        raise ErroDeContrato(f"{onde}: o arquivo da origem não abre ({type(erro).__name__})") from None
    return {c: _valores(tabela[n]) for c, n in nomes.items()}


def ler_dbc(dbc: bytes, nome: str, origem: dict, onde: str) -> dict[str, dict[str, int]]:
    """O mesmo de ler_zip, para um .dbc do FTP. Só com requirements-sih.txt."""
    import datasus_dbc

    from .dbf_reader import read_dbf_bytes
    colunas = _colunas(origem)
    try:
        aberto = datasus_dbc.decompress_bytes(dbc)
    except BaseException as erro:
        # O descompressor, em Rust, entra em pânico com alguns cabeçalhos estragados, e o pânico não é Exception: pararia o comando como
        # se fosse defeito daqui, e é arquivo ruim da origem.
        if not isinstance(erro, ValueError) and type(erro).__name__ != "PanicException":
            raise
        raise ErroDeContrato(f"{onde}: o .dbc não abre ({type(erro).__name__})") from None
    try:
        df = read_dbf_bytes(aberto, nome, columns=colunas)
    except (KeyError, ValueError) as erro:
        raise ErroDeContrato(f"{onde}: o .dbc não abre ou não tem {colunas} ({type(erro).__name__})") from None
    return {c: {str(v): int(n) for v, n in df[c].astype("string").fillna("").value_counts().items()} for c in colunas}


# ---------------------------------------------------------------------------------------------------------------
# Contrato de um ano


@dataclass
class Ano:
    """Um ano contado por município de residência, com os valores verdadeiros: não sai do pipeline."""
    contagem: dict[str, int]          # {código de 7 dígitos: quantos}, com zero onde não há registro
    registros: int
    ignorada: int
    ultimo_mes: int


def _quantos(n: int, k: int) -> str:
    return str(n) if n >= k else f"menos de {k}"


def conferir_ano(lido: dict[str, dict[str, int]], ano: int, tabela: dict, regras: dict, municipios: dict[str, str], de6: dict[str, str], onde: str) -> Ano:
    origem, k = tabela["origem"], regras["supressao"]["k"]
    residencia, datas = lido[origem["residencia"]], lido[origem["data"]]
    registros, fechado = sum(residencia.values()), tabela["fechados"].get(ano)
    if not registros:
        raise ErroDeContrato(f"{onde}: arquivo sem nenhum registro")
    ufs = {codigo_uf + "0000" for codigo_uf in dtb.UFS}
    # Só o que tem 6 dígitos aparece na mensagem. Qualquer outra coisa pode ser um pedaço de registro: sem o zero da esquerda, uma data tem 7.
    if estranhos := sorted(c if re.fullmatch(r"[0-9]{6}", c) else "vazia ou fora de 6 dígitos" for c in residencia if c not in de6 and c not in ufs):
        raise ErroDeContrato(f"{onde}: residência que não é município da DTB nem UF com 0000: {list(dict.fromkeys(estranhos))[:5]}")
    for coluna, aceitos in (origem.get("so_aceita") or {}).items():
        if fora := sum(n for v, n in lido[coluna].items() if v not in aceitos):
            raise ErroDeContrato(f"{onde}: {coluna} fora de {aceitos} em {_quantos(fora, k)} registro(s)")

    meses, ruins, sem_zero = collections.Counter(), 0, 0
    for texto, n in datas.items():
        if re.fullmatch(r"[1-9][0-9]{6}", texto):
            # O dia de 1 a 9 perdeu o zero: sobra uma data só, porque o mês e o ano têm sempre 6 dígitos.
            sem_zero, texto = sem_zero + n, "0" + texto
        try:
            meses[datetime.strptime(texto, "%d%m%Y").month if re.fullmatch(rf"[0-9]{{4}}{ano}", texto) else 0] += n
        except ValueError:
            ruins += n
    ruins += meses.pop(0, 0)
    if ruins:
        raise ErroDeContrato(f"{onde}: {origem['data']} que não é uma data de {ano} em {_quantos(ruins, k)} registro(s)")
    if sem_zero and ano not in (tabela.get("data_sem_zero") or []):
        raise ErroDeContrato(f"{onde}: {origem['data']} sem o zero da esquerda em {_quantos(sem_zero, k)} registro(s), e o catálogo não prevê isso neste ano")
    if sorted(meses) != list(range(1, len(meses) + 1)):
        raise ErroDeContrato(f"{onde}: faltam meses no meio do ano; há {sorted(meses)}")

    ignorada = sum(residencia.get(c, 0) for c in ufs)
    novos = {c: primeiro for c, primeiro in (tabela.get("municipios_novos") or {}).items() if ano < primeiro}
    if antes := sorted(c for c in novos if residencia.get(c[:6])):
        raise ErroDeContrato(f"{onde}: {antes} só devia aparecer a partir de {novos[antes[0]]}: revise municipios_novos em catalogo/sim_sinasc.yaml")
    contagem = {c: residencia.get(c[:6], 0) for c in sorted(municipios) if c not in novos}
    if fechado:
        if (registros, ignorada) != (fechado["registros"], fechado["residencia_ignorada"]):
            # Os dois números do catálogo são do país. Os do arquivo, também.
            raise ErroDeContrato(f"{onde}: {registros} registros, {_quantos(ignorada, k)} com residência ignorada, e o catálogo, conferido com o TabNet, tem "
                                 f"{fechado['registros']} e {fechado['residencia_ignorada']}. A origem trocou o arquivo: meça de novo antes de aceitar")
        if len(meses) != 12 or min(meses.values()) * 100 < regras["coleta"]["minimo_do_mes_pct"] * registros:
            raise ErroDeContrato(f"{onde}: ano fechado com {len(meses)} meses, ou com mês abaixo de {regras['coleta']['minimo_do_mes_pct']}% do ano")
        sem_registro = [c for c, n in contagem.items() if not n]
        if len(sem_registro) > regras["coleta"]["maximo_municipios_sem_registro"]:
            raise ErroDeContrato(f"{onde}: {len(sem_registro)} municípios sem nenhum registro, como {sem_registro[:3]}")
    return Ano(contagem, registros, ignorada, max(meses))


# ---------------------------------------------------------------------------------------------------------------
# Supressão e ataque


def exigir_motores() -> None:
    """Antes de baixar qualquer coisa: sem os dois motores, nada pode ser gravado."""
    try:
        import datasus_dbc  # noqa: F401
        import numpy  # noqa: F401
        import pandas  # noqa: F401
        import scipy.optimize  # noqa: F401
    except ImportError as erro:
        raise ErroDeDeducao(f"{ONDE}: falta {erro.name}. A supressão e os dois motores de dedução precisam de requirements-sih.txt") from None


def montar_vista(contagem: dict[str, int], ufs: dict[str, str], k: int):
    """(o que quem lê vê de um ano, com os totais de UF e do Brasil conhecidos; o código de cada célula). Zero é público, e não entra."""
    import numpy as np

    from . import educacao
    codigos, siglas = sorted(c for c, n in contagem.items() if n), sorted(set(ufs.values()))
    cubo = educacao.Cubo({"codigo": np.arange(len(codigos)), "uf": np.array([siglas.index(ufs[c]) for c in codigos], dtype=np.int64)},
                         np.array([contagem[c] for c in codigos], dtype=np.int64))
    return educacao.Vista(cubo, [("codigo",)], [("uf",), ()], k), codigos


def publicado(vista, codigos: list[str], contagem: dict[str, int], regras: dict, onde: str) -> tuple[dict[str, int | None], dict]:
    """({código: valor, ou None se oculto}, quanto ficou oculto). ErroDeDeducao se passa do critério de publicação."""
    from . import educacao
    oculta, criterio = vista.oculta[("codigo",)], regras["supressao"]["criterio_publicacao"]
    medida = educacao._medir(vista.cubo.valor[("codigo",)], oculta)
    for pct, limite in (("pct_valor_oculto", "valor_oculto_pct_max"), ("pct_celulas_ocultas", "celulas_ocultas_pct_max")):
        if medida[pct] > criterio[limite]:
            raise ErroDeDeducao(f"{onde}: {pct} de {medida[pct]}, acima de {criterio[limite]}: a tabela não sai com tanta coisa oculta")
    ocultos = {c for c, o in zip(codigos, oculta) if o}
    return {c: None if c in ocultos else n for c, n in contagem.items()}, medida


def suprimir(contagem: dict[str, int], ufs: dict[str, str], regras: dict, onde: str) -> tuple[dict[str, int | None], dict]:
    """({código: valor, ou None se oculto}, situação). Primária, complementar e reforço, até os dois motores darem zero."""
    from . import educacao
    vista, codigos = montar_vista(contagem, ufs, regras["supressao"]["k"])
    try:
        deducao = educacao.suprimir_ate_passar(vista, regras["supressao"]["reforco_max_rodadas"], True, onde)
    except educacao.ErroDeDeducao as erro:
        raise ErroDeDeducao(str(erro)) from None
    pronto, medida = publicado(vista, codigos, contagem, regras, onde)
    return pronto, medida | {"motores": deducao["motores"], "rodadas_de_reforco": len(deducao["rodadas"]) - 1}


def atacar(publicado: dict[str, int | None], contagem: dict[str, int], ufs: dict[str, str], k: int, onde: str) -> dict[str, int]:
    """Os dois motores contra o que vai para o disco: cada valor visível, os nulos e os totais verdadeiros de UF e do Brasil. Nada da
    supressão entra aqui. Devolve quantas ocultas ficaram exatas em cada motor, e levanta se alguma ficou, ou se uma pequena está à
    vista. `contagem` só dá as somas e a prova de que o ataque não errou."""
    import numpy as np

    from . import deducao, deducao_lp
    codigos, siglas = sorted(publicado), sorted(set(ufs.values()))
    if visiveis := [c for c in codigos if publicado[c] is not None and (publicado[c] != contagem[c] or 1 <= publicado[c] < k)]:
        raise ErroDeDeducao(f"{onde}: {len(visiveis)} célula(s) à vista com contagem de 1 a {k - 1}, ou com valor que não é o contado")
    indice = np.array([siglas.index(ufs[c]) for c in codigos], dtype=np.int64)
    verdade = np.array([contagem[c] for c in codigos], dtype=np.int64)
    oculta = np.array([publicado[c] is None for c in codigos])
    por_uf = np.bincount(indice, weights=verdade, minlength=len(siglas)).astype(np.int64)
    valores = {"municipio": verdade, "uf": por_uf, "brasil": np.array([verdade.sum()])}
    lo = {"municipio": np.where(oculta, 1, verdade), "uf": por_uf, "brasil": valores["brasil"]}
    hi = {"municipio": np.where(oculta, deducao.INF, verdade), "uf": por_uf, "brasil": valores["brasil"]}
    arestas = [("municipio", "uf", indice), ("uf", "brasil", np.zeros(len(siglas), dtype=np.int64))]
    sistema = deducao.Sistema(k)
    for no in valores:
        estado = np.where(oculta, deducao.LIVRE, deducao.VISIVEL) if no == "municipio" else np.zeros(valores[no].size)
        sistema.no(no, estado, valores[no], True, lo=lo[no], hi=hi[no])
    for aresta in arestas:
        sistema.aresta(*aresta)
    sistema.propagar()
    sistema.conferir_solidez()
    # Aqui conta qualquer oculta que fique exata, e não só a pequena: a complementar que aparece deixa de proteger a vizinha. Fora a grande
    # sozinha na UF, como Brasília: ela é o próprio total da UF, que se supõe conhecido, e só some por causa de outra versão.
    municipio = sistema.nos["municipio"]
    sozinha = np.bincount(indice, weights=verdade > 0, minlength=len(siglas))[indice] == 1
    exatas = int((oculta & (municipio.lo == municipio.hi) & ~(sozinha & (verdade >= k))).sum())
    # O motor linear desiste do que passa de LIMITE_INTEIRO células por chamada: as ocultas vão em partes que cabem nele.
    linear, alvos, limite = 0, np.flatnonzero(oculta), deducao_lp.LIMITE_INTEIRO
    for parte in (alvos[i:i + limite] for i in range(0, alvos.size, limite)):
        mascara = np.zeros(oculta.size, dtype=bool)
        mascara[parte] = True
        achado = deducao_lp.atacar([(lo, hi)], arestas, [], [{"municipio": mascara}], k, [])
        linear += sum(achado["reveladas"][0].values()) + achado["detalhe"]["inconclusivas"]
    resultado = {"intervalos": exatas, "programacao_linear": linear}
    if any(resultado.values()):
        raise ErroDeDeducao(f"{onde}: o ataque ao arquivo pronto deduziu célula oculta ({resultado})")
    return resultado


# ---------------------------------------------------------------------------------------------------------------
# Arquivos


def tabela_final(nome: str, anos: dict[int, dict[str, int | None]]) -> pa.Table:
    """Uma linha por ano e município, por ano e código. Nulo é contagem oculta; município sem código na origem naquele ano não tem linha."""
    linhas = [(codigo, ano, valor) for ano, valores in sorted(anos.items()) for codigo, valor in sorted(valores.items())]
    return pa.table({"codigo": pa.array([l[0] for l in linhas], pa.string()), "ano": pa.array([l[1] for l in linhas], pa.int16()),
                     nome: pa.array([l[2] for l in linhas], pa.int32())})


def gravar(tabelas: dict[str, pa.Table], resumo: dict, saida: Path, regras: dict) -> dict:
    """Os Parquets e, por último, sim_sinasc.json com o SHA-256 de cada um: sem ele, a pasta não vale. A pasta só muda depois que todos
    os arquivos cabem no limite. Devolve o resumo."""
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


def _da_fonte(isolar: Path | None, etapa: str, ler):
    """O que `ler` trouxe do DATASUS. Com `isolar`, falha da fonte vai para o reprovadas.json dessa pasta, e volta None. Só entra aqui o que
    fala com a origem ou confere o que veio dela: nada de supressão, de dedução nem da versão no ar."""
    if isolar is None:
        return ler()
    lido, reprovacao = isoladas.tentar(ler)
    isoladas.registrar(isolar, etapa, {BASE: reprovacao}, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), juntar=True)
    if reprovacao:
        print(f"::warning title=Base reprovada: {BASE}::{reprovacao['motivo']} O Publicar segue sem ela; o passo que mantém as bases reprovadas "
              "tenta manter a versão que está no site, e a execução termina vermelha.")
    return lido


def conferir_congelados(regras: dict, congelados: dict) -> None:
    """O catálogo diz de cada ano publicado, {(tabela, ano): a ficha dele em sim_sinasc.json}, o que está no ar. Se não diz, quem está errado é
    ele: ErroDeRegras."""
    for (nome, ano), item in congelados.items():
        fixado, no_ar = regras["tabelas"][nome]["fechados"].get(ano), (item["brasil"], item["residencia_ignorada"])
        onde = f"catalogo/sim_sinasc.yaml, {nome}: {ano} está no ar"
        if fixado is None:
            raise ErroDeRegras(f"{onde} e saiu de fechados. Ano publicado não sai do site nem volta a ser preliminar: devolva o ano a fechados")
        if (fixado["registros"], fixado["residencia_ignorada"]) != no_ar:
            raise ErroDeRegras(f"{onde} com {no_ar[0]} registros e {no_ar[1]} de residência ignorada, e o catálogo diz {fixado['registros']} e "
                               f"{fixado['residencia_ignorada']}. Ano publicado não muda, ainda que o DATASUS o tenha revisto: volte o número do catálogo")


def ler_da_origem(municipios: dict[str, str], de6: dict[str, str], regras: dict, cache: Path | None, pedir, ftp, registrar, congelados: dict) -> tuple[dict, dict, dict]:
    """({tabela: {ano fechado: Ano}}, fontes, preliminares): todos os pedidos ao DATASUS e o contrato inteiro, antes de qualquer supressão. Os
    `congelados`, os de conferir_congelados, não são pedidos. Os registros viram contagem arquivo a arquivo e não saem da memória."""
    conferir_congelados(regras, congelados)
    conferir_anos(regras, pedir, ftp)
    k, contados, fontes, preliminares = regras["supressao"]["k"], {}, {}, {}
    for nome, t in regras["tabelas"].items():
        origem, contados[nome], fontes[nome], preliminares[nome] = t["origem"], {}, {}, {}
        for ano in [*t["fechados"], *t["preliminares"]]:
            if (nome, ano) in congelados:
                continue
            onde = f"{ONDE}: {t['sistema']} de {ano}"
            if ano in (t.get("do_ftp") or {}):
                arquivo = f"{origem['ftp']['prefixo']}{ano}.dbc"
                corpo, fontes[nome][str(ano)] = do_ftp(f"{origem['ftp']['definitivos']}/{arquivo}", cache, ftp)
                lido = ler_dbc(corpo, arquivo, origem, onde)
            else:
                corpo, fontes[nome][str(ano)] = do_s3(origem["arquivo"].format(ano=ano), cache, pedir)
                lido = ler_zip(corpo, ano, origem, regras["coleta"]["separador"], onde)
            del corpo
            conferido = conferir_ano(lido, ano, t, regras, municipios, de6, onde)
            if ano in t["fechados"]:
                contados[nome][ano] = conferido
                continue
            preliminares[nome][str(ano)] = {"situacao": "preliminar", "na_tabela": False, "ultimo_mes_com_registro": conferido.ultimo_mes,
                                            "brasil": conferido.registros if conferido.registros >= k else None}
            registrar(f"{nome} de {ano}, preliminar: {_quantos(conferido.registros, k)} registros até o mês {conferido.ultimo_mes}, fora da tabela")
    return contados, fontes, preliminares


def coletar(municipios: dict[str, str], saida: Path, cache: Path | None = None, regras: dict | None = None, pedir=rede.pedir, ftp=None,
            agora: datetime | None = None, registrar=lambda texto: None, no_ar: Path | None = None, isolar: Path | None = None) -> dict | None:
    """Os dois Parquets e o resumo, numa pasta que só muda quando tudo passou. `no_ar` é a pasta da versão já publicada, uma saída desta
    função: os anos fechados dela são copiados como estão. Com `isolar`, a pasta da coleta do IBGE, falha do DATASUS é registrada nela, e a
    função devolve None sem gravar nada em `saida`."""
    regras, ftp = regras or carregar_regras(), ftp or Datasus()
    coletado_em = (agora or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    exigir_motores()
    from . import sim_sinasc_versoes as versoes
    # Lida inteira antes de tudo: a pasta dela pode ser a própria saída.
    anterior, calculo = None if no_ar is None else versoes.ler_no_ar(no_ar, regras), versoes.calculo(regras)
    congelados = {chave: antes.item for chave, antes in anterior.anos.items()} if anterior else {}
    de6, sup, base = correspondencia(municipios), regras["supressao"], regras["base"]
    if cache is not None:
        cache = Path(cache)
        cache.mkdir(parents=True, exist_ok=True)
    lido = _da_fonte(isolar, "coleta", lambda: ler_da_origem(municipios, de6, regras, cache, pedir, ftp, registrar, congelados))
    if lido is None:
        return None
    # Daqui em diante o DATASUS já respondeu, e nada é isolado: qualquer erro sobe e para o job antes do site.
    contados, fontes, preliminares = lido
    tabelas, anos = {}, {}
    for nome, t in regras["tabelas"].items():
        prontos, anos[nome] = {}, {}
        for ano in t["fechados"]:
            if item := congelados.get((nome, ano)):
                prontos[ano], anos[nome][str(ano)], fontes[nome][str(ano)] = anterior.anos[nome, ano].valores, item, anterior.fontes[nome][str(ano)]
                registrar(f"{nome} de {ano}: congelado, como está no ar desde a coleta de {item['coletado_em']}")
                continue
            onde, conferido = f"{ONDE}: {t['sistema']} de {ano}", contados[nome][ano]
            prontos[ano], situacao = suprimir(conferido.contagem, municipios, regras, onde)
            ataque = atacar(prontos[ano], conferido.contagem, municipios, sup["k"], onde)
            anos[nome][str(ano)] = {
                "situacao": "fechado", "brasil": conferido.registros, "residencia_ignorada": conferido.ignorada, "municipios": len(prontos[ano]),
                "municipios_com_zero": sorted(c for c, n in prontos[ano].items() if n == 0), "supressao": situacao, "ataque_ao_arquivo_pronto": ataque,
                "coletado_em": coletado_em, "calculo": calculo}
            registrar(f"{nome} de {ano}: {conferido.registros} registros, {situacao['celulas_ocultas']} de {len(prontos[ano])} municípios ocultos, "
                      f"{situacao['pct_valor_oculto']}% do total; dedução: zero nos dois motores")
        tabelas[t["arquivo"]] = tabela_final(nome, prontos)
    resumo = {
        "coletado_em": coletado_em, "catalogo": "catalogo/sim_sinasc.yaml", "publicacao": regras["publicacao"],
        "base": {c: base[c] for c in ("id", "nome", "orgao", "licenca")},
        "supressao": {c: sup[c] for c in ("aplica", "k", "regra", "motores", "margens_supostas_conhecidas", "criterio_publicacao")},
        "ressalvas": regras["ressalvas"],
        "tabelas": {nome: {c: t[c] for c in ("sistema", "arquivo", "chave", "rotulo", "unidade", "municipios_novos") if c in t} for nome, t in regras["tabelas"].items()},
        "anos": anos, "preliminares": preliminares, "fontes": fontes,
        "versoes": {"calculo": calculo} | ({"no_ar": {"sim_sinasc_json_sha256": anterior.sha256}} if anterior else {})}
    return gravar(tabelas, resumo, Path(saida), regras)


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
    """Status e tempo de cada rota. O corpo da resposta não é guardado nem mostrado."""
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
    except ftplib.all_errors as erro:
        saida["ftp"] = {"url": endereco, "erro": f"{type(erro).__name__}: {erro}"}
    return saida


# ---------------------------------------------------------------------------------------------------------------
# Linha de comando


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.sim_sinasc")
    sub = parser.add_subparsers(dest="comando", required=True)
    p = sub.add_parser("coletar", help="precisa de requirements-sih.txt")
    p.add_argument("--municipios", type=Path, required=True, help="ibge.json de `python -m pipeline coletar`: a lista de municípios da DTB")
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--cache", type=Path, metavar="PASTA", help="guarda os arquivos da origem, com registros individuais: nunca no git, e apague no fim")
    p.add_argument("--no-ar", type=Path, metavar="PASTA",
                   help="a versão já publicada, de `pipeline.sim_sinasc_no_ar consultar` ou uma saída deste comando: os anos fechados dela são copiados "
                        "como estão, sem baixar o arquivo deles. Se a consulta não achou versão, é a primeira publicação")
    p.add_argument("--isolar", type=Path, metavar="PASTA",
                   help="a pasta da coleta do IBGE: falha do DATASUS vai para reprovadas.json dela, e o comando termina sem erro. Exige --no-ar e recusa --cache")
    p = sub.add_parser("consultar", help="se os anos do DATASUS ainda são os do catálogo, sem baixar os arquivos")
    p.add_argument("--isolar", type=Path, metavar="PASTA", help="como em coletar")
    p = sub.add_parser("alcance", help="que rotas oficiais respondem a esta máquina")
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
        rotas = alcance()
        args.saida.parent.mkdir(parents=True, exist_ok=True)
        _gravar_json(args.saida, rotas)
        for nome, rota in rotas.items():
            print(f"{nome}: " + (rota["erro"] if "erro" in rota else (f"HTTP {rota['status']}" if "status" in rota else f"{rota['bytes']} bytes") + f" em {rota['segundos']} s"))
        return 0
    from . import sim_sinasc_no_ar
    try:
        regras = carregar_regras()
        if args.isolar is not None and not publicar_no_site(regras):
            raise ErroDeRegras("--isolar só vale com publicacao: {site: true} em catalogo/sim_sinasc.yaml: sem isso a base não vai ao site, e não há o que "
                               "isolar")
        if args.comando == "consultar":
            if _da_fonte(args.isolar, "consulta ao DATASUS", lambda: conferir_anos(regras, rede.pedir, Datasus()) or True):
                print("DATASUS: os anos fechados e preliminares são os do catálogo")
            return 0
        if args.isolar is not None and args.no_ar is None:
            raise ErroDeRegras("--isolar pede --no-ar: os anos já publicados saem da versão que está no ar")
        if args.isolar is not None and args.cache is not None:
            raise ErroDeRegras("--isolar não aceita --cache: os arquivos da origem têm um registro por pessoa e não ficam no disco do Publicar")
        no_ar = None if args.no_ar is None else sim_sinasc_no_ar.pasta_no_ar(args.no_ar)
        if args.no_ar is not None and no_ar is None:
            print("Sem versão no ar do SIM e do SINASC: primeira publicação")
        resumo = coletar(ler_municipios(args.municipios), args.saida, args.cache, regras, registrar=print, no_ar=no_ar, isolar=args.isolar)
        if resumo is None:
            return 0
    except (ErroDeContrato, ErroDeRegras, ErroDeDeducao, rede.ErroDeRede, sim_sinasc_no_ar.ErroNoAr) as erro:
        print(f"::error title={ONDE}, {type(erro).__name__}::{erro}")
        return 1
    for nome, arquivo in resumo["arquivos"].items():
        print(f"{nome}: {arquivo['linhas']} linhas, {arquivo['bytes']} bytes, em {args.saida}")
    return 0


if __name__ == "__main__":
    # sim_sinasc_versoes importa este módulo pelo nome. Por aqui, os erros que ele levanta são os mesmos que main espera.
    from pipeline.sim_sinasc import main as principal
    sys.exit(principal())
