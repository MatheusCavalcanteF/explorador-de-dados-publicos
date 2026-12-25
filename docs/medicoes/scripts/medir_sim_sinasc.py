"""F5: o que o SIM (óbitos) e o SINASC (nascidos vivos) publicam de fato, antes do contrato.

Responde: que rotas oficiais e sem credencial existem, com que licença, tamanho e data; que anos o DATASUS dá como definitivos e
quais são preliminares; se o arquivo do OpenDataSUS é o mesmo dado que o TabNet mostra; se o código de residência, de 6 dígitos,
vira o de 7 da DTB sem sobra; quantos registros têm residência ignorada e quantos aconteceram fora do município de residência; e
quanto a supressão com k=5 esconde no total anual e em cada recorte, com os dois motores de dedução.

**Os arquivos são registros individuais**, um óbito ou um nascimento por linha. Nada deles sai de PASTA, que não pode ir para o git
e deve ser apagada no fim. O que este script grava e mostra são nomes de colunas, contagens nacionais, tamanhos, e quantas células
ficam ocultas. Contagem de pessoas de 1 a 4 sai como null, até a nacional, e quantas ocultas são pequenas não é dito: com as
somas, esse número ajudaria a deduzir. Nos recortes, a parte que os dois motores não testam vem dita. A API do OpenDataSUS devolve registros: dela só se guarda quantos vieram.

A leitura é própria, e não a de pipeline/sim_sinasc.py. A supressão e os dois motores são os do pipeline (supressao.py, deducao.py e
deducao_lp.py), pela montagem de educacao.py.

Uso, da raiz do repositório, com requirements-sih.txt e a lista de municípios da coleta do IBGE. O que já está em PASTA não é pedido
de novo; sem nada nela, são 2,3 GB:
    python docs/medicoes/scripts/medir_sim_sinasc.py --municipios build/coleta/ibge.json --trabalho PASTA \\
        --saida docs/medicoes/resultados/sim_sinasc.json
"""
import argparse
import collections
import ftplib
import hashlib
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.csv as pc

RAIZ = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(RAIZ))
from pipeline import educacao, rede  # noqa: E402

K = 5
S3 = "https://s3.sa-east-1.amazonaws.com/ckan.saude.gov.br/"
CATALOGO, API, TABNET = "https://dadosabertos.saude.gov.br/dataset/", "https://apidadosabertos.saude.gov.br", "http://tabnet.datasus.gov.br/cgi"
FTP = "ftp.datasus.gov.br"
FECHADOS, ABERTO = range(2016, 2026), 2026
IGNORADO = 99
SISTEMAS = {
    "sim": {
        "conjunto": "sim", "arquivo": "SIM/csv/Mortalidade_Geral_{ano}_csv.zip", "membro": "Mortalidade_Geral_{ano}.csv", "primeiro_ano": 1979,
        "residencia": "CODMUNRES", "ocorrencia": "CODMUNOCOR", "data": "DTOBITO", "tipo": "TIPOBITO",
        "ftp": {"definitivos": "/dissemin/publicos/SIM/CID10/DORES", "preliminares": "/dissemin/publicos/SIM/PRELIM/DORES", "prefixo": "DOBR"},
        "tabnet": ("sim/cnv/obt10br.def", "obtbr", "Óbitos_p/Residênc"),
        "api": "/vigilancia-e-meio-ambiente/sistema-de-informacao-sobre-mortalidade"},
    "sinasc": {
        "conjunto": "sistema-de-informacao-sobre-nascidos-vivos-sinasc", "arquivo": "SINASC/csv/SINASC_{ano}_csv.zip", "membro": "SINASC_{ano}.csv", "primeiro_ano": 1996,
        "residencia": "CODMUNRES", "ocorrencia": "CODMUNNASC", "data": "DTNASC", "pais": "CODPAISRES",
        "ftp": {"definitivos": "/dissemin/publicos/SINASC/1996_/Dados/DNRES", "preliminares": "/dissemin/publicos/SINASC/PRELIM/DNRES", "prefixo": "DNBR"},
        "tabnet": ("sinasc/cnv/nvbr.def", "nvbr", "Nascim_p/resid.mãe"),
        "api": "/vigilancia-e-meio-ambiente/sistema-de-informacao-sobre-nascidos-vivos"}}


def publicavel(n: int) -> int | None:
    """Contagem de pessoas de 1 a k-1 não sai, nem a do país."""
    return None if 1 <= n < K else n


def publicaveis(contagem: dict[str, int]) -> dict[str, int | None]:
    """As partes de um total que está à vista. Se uma é de 1 a k-1, nenhuma sai: o total menos as outras a entregaria."""
    return dict(sorted(contagem.items())) if all(publicavel(n) is not None for n in contagem.values()) else dict.fromkeys(sorted(contagem))


def publicavel_de(n: int, total: int) -> int | None:
    """`n` de um total que está à vista: também não sai quando o resto é de 1 a k-1."""
    return publicaveis({"n": n, "resto": total - n})["n"]


def sha256(caminho: Path) -> str:
    with open(caminho, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


# --- Rotas, metadados e o que é definitivo -------------------------------------------------------------------------


def do_s3(trabalho: Path, caminho: str) -> dict:
    """Baixa para PASTA, uma vez, e devolve a ficha do arquivo."""
    nome = caminho.rsplit("/", 1)[-1]
    destino, ficha = trabalho / nome, trabalho / (nome + ".meta.json")
    if not ficha.exists() or not destino.exists():
        inicio, parcial = time.monotonic(), trabalho / (nome + ".part")
        with urllib.request.urlopen(urllib.request.Request(S3 + caminho, headers={"User-Agent": rede.AGENTE}), timeout=300) as r, open(parcial, "wb") as f:
            while bloco := r.read(1 << 20):
                f.write(bloco)
            dados = {"url": S3 + caminho, "bytes": int(r.headers["Content-Length"]), "last_modified": r.headers["Last-Modified"]}
        if parcial.stat().st_size != dados["bytes"]:
            raise SystemExit(f"{nome}: vieram {parcial.stat().st_size} bytes de {dados['bytes']}")
        parcial.replace(destino)
        ficha.write_text(json.dumps(dados | {"segundos": round(time.monotonic() - inicio, 2), "sha256": sha256(destino)}), encoding="utf-8")
        print(nome, dados["bytes"], flush=True)
    return {c: v for c, v in json.loads(ficha.read_text(encoding="utf-8")).items() if c in ("url", "bytes", "last_modified", "sha256")}


def metadados(conjunto: str) -> dict:
    """Licença, datas e o nome de cada recurso, do JSON embutido na página do catálogo. É no nome que aparece "prévia"."""
    pagina = rede.pedir(CATALOGO + conjunto, tempo=120).corpo.decode("utf-8")
    d = json.loads(re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', pagina, re.S)[1])["props"]["pageProps"]
    csvs = [r for r in d["resources"] if r["format"] == "CSV"]
    ano = lambda r: int(re.findall(r"(?:19|20)\d\d", r["url"])[-1])
    return {"url": CATALOGO + conjunto, **{c: d[c] for c in ("title", "license_id", "license_title", "license_url", "version", "metadata_modified")},
            "formatos": dict(collections.Counter(r["format"] for r in d["resources"])), "anos_em_csv": [min(map(ano, csvs)), max(map(ano, csvs))],
            "chamados_de_previa": sorted(r["name"] for r in csvs if "prévia" in r["name"].lower() or "prelim" in r["name"].lower())}


def no_s3(sistema: dict) -> dict:
    """Tamanho e data de cada ano, e se o seguinte já existe. Arquivo que não existe responde 403."""
    saida = {}
    for ano in (*FECHADOS, ABERTO, ABERTO + 1):
        r = rede.pedir(S3 + sistema["arquivo"].format(ano=ano), metodo="HEAD", descomprimir=False)
        saida[str(ano)] = {"status": r.status} | ({"bytes": int(r.cabecalho("Content-Length")), "last_modified": r.cabecalho("Last-Modified")} if r.status == 200 else {})
    return saida


def no_ftp(sistema: dict) -> dict:
    """Os arquivos nacionais em cada pasta do FTP: a pasta diz o que o DATASUS dá como definitivo."""
    saida, regra = {}, sistema["ftp"]
    ftp = ftplib.FTP(FTP, timeout=120)
    ftp.login()
    try:
        for situacao in ("definitivos", "preliminares"):
            linhas = []
            ftp.retrlines(f"LIST {regra[situacao]}", linhas.append)
            achados = [re.match(r"(\d\d)-(\d\d)-(\d\d)\s+\S+\s+(\d+)\s+" + regra["prefixo"] + r"(\d{4})\.dbc$", l, re.I) for l in linhas]
            saida[situacao] = {"pasta": f"ftp://{FTP}{regra[situacao]}",
                               "anos": {m[5]: {"bytes": int(m[4]), "data": f"20{m[3]}-{m[1]}-{m[2]}"} for m in achados if m and int(m[5]) >= min(FECHADOS)}}
    finally:
        ftp.close()
    return saida


def da_api(sistema: dict) -> dict:
    """Quantos registros a API devolve num pedido de 1.000, e nada do que veio neles."""
    try:
        r = rede.pedir(f"{API}{sistema['api']}?limit=1000&offset=0", tempo=120, tentativas=1)
        corpo = json.loads(r.corpo)
        ((_, linhas),) = corpo.items()
        return {"status": r.status, "limite_pedido": 1000, "registros": len(linhas)}
    except (rede.ErroDeRede, ValueError) as erro:
        return {"erro": type(erro).__name__}


# --- Os arquivos --------------------------------------------------------------------------------------------------


def ler(trabalho: Path, sistema: dict, ano: int, colunas: list[str]) -> tuple[dict, pa.Table]:
    """(ficha do .csv, só as colunas pedidas, com o nome em maiúsculas)."""
    caminho = trabalho / sistema["arquivo"].format(ano=ano).rsplit("/", 1)[-1]
    with zipfile.ZipFile(caminho) as z:
        (membro,) = z.infolist()
        with z.open(membro) as f:
            cabecalho = f.readline()
        nomes = [c.strip('"') for c in cabecalho.decode("latin-1").strip("\r\n").split(";")]
        achar = {n.upper(): n for n in nomes}
        pedidas = [achar[c] for c in colunas if c in achar]
        with z.open(membro) as f:
            tabela = pc.read_csv(f, pc.ReadOptions(block_size=1 << 24), pc.ParseOptions(delimiter=";"),
                                 pc.ConvertOptions(include_columns=pedidas, column_types=dict.fromkeys(pedidas, pa.string()), strings_can_be_null=False))
    ficha = {"membro": membro.filename, "gravado_em": "%04d-%02d-%02d" % membro.date_time[:3], "bytes_do_csv": membro.file_size, "colunas": len(nomes),
             "nomes_em_maiusculas": nomes[1:] == [n.upper() for n in nomes[1:]], "com_aspas": cabecalho.startswith(b'"')}
    return ficha, tabela.rename_columns([c.upper() for c in tabela.column_names])


def contar(tabela: pa.Table, coluna: str) -> dict[str, int]:
    return {x["values"]: x["counts"] for x in tabela[coluna].value_counts().to_pylist()}


def medir_ano(tabela: pa.Table, sistema: dict, ano: int, de6: dict[str, str]) -> tuple[dict, dict[str, int]]:
    residencia, ocorrencia, datas = (contar(tabela, sistema[c]) for c in ("residencia", "ocorrencia", "data"))
    na_dtb = {c: n for c, n in residencia.items() if c in de6}
    ignorada = {c: n for c, n in residencia.items() if c not in de6 and re.fullmatch(r"\d\d0000", c)}
    # Cada registro está numa destas partes, e o total deles aparece.
    partes = {"em_municipio_da_dtb": sum(na_dtb.values()), "ignorada": sum(ignorada.values()), "vazia": residencia.get("", 0)}
    partes = publicaveis(partes | {"outro_codigo": tabela.num_rows - sum(partes.values())})
    meses, fora_do_ano, sem_zero = collections.Counter(), 0, 0
    for texto, n in datas.items():
        sem_zero += n if len(texto) == 7 else 0
        try:
            data = datetime.strptime(texto.zfill(8), "%d%m%Y")
        except ValueError:
            data = None
        if data is None or data.year != ano:
            fora_do_ano += n
        else:
            meses[data.month] += n
    # Os meses e as datas que não são do ano também somam o total.
    por_data = publicaveis({"fora_do_ano": fora_do_ano} | {f"{m:02d}": meses[m] for m in range(1, max(meses, default=0) + 1)})
    outro = pa.compute.not_equal(tabela[sistema["residencia"]], tabela[sistema["ocorrencia"]])
    ficha = {
        "registros": tabela.num_rows,
        "residencia": {"larguras": sorted({len(c) for c in residencia}), "municipios": len(na_dtb), "em_municipio_da_dtb": partes["em_municipio_da_dtb"],
                       "ignorada": partes["ignorada"], "ufs_com_ignorada": len(ignorada), "vazia": partes["vazia"], "outro_codigo": partes["outro_codigo"],
                       "municipios_sem_registro": sorted(de6[c] for c in de6 if c not in residencia)},
        "fora_do_municipio_de_residencia": publicavel_de(int(pa.compute.sum(outro).as_py()), tabela.num_rows),
        "ocorrencia_fora_da_dtb": publicavel_de(sum(n for c, n in ocorrencia.items() if c not in de6), tabela.num_rows),
        "datas": {"sem_o_zero_da_esquerda": publicavel_de(sem_zero, tabela.num_rows), "invalidas_ou_de_outro_ano": por_data.pop("fora_do_ano"), "por_mes": list(por_data.values())},
        "sexo_ignorado": publicavel_de(sum(n for v, n in contar(tabela, "SEXO").items() if v not in ("1", "2")), tabela.num_rows)}
    if "tipo" in sistema:
        ficha["tipo_de_obito"] = publicaveis(contar(tabela, sistema["tipo"]))
    if "pais" in sistema:
        ficha["pais_de_residencia"] = publicaveis({v or "sem_informacao": n for v, n in contar(tabela, sistema["pais"]).items()})
    return ficha, na_dtb


def do_ftp(trabalho: Path, sistema: dict, ano: int, de6: dict[str, str]) -> tuple[dict, dict[str, int]]:
    """O arquivo definitivo do FTP num ano, contado por município de residência."""
    import datasus_dbc

    from pipeline.dbf_reader import read_dbf_bytes
    regra = sistema["ftp"]
    nome, pasta = f"{regra['prefixo']}{ano}.dbc", regra["definitivos"]
    destino, ficha = trabalho / nome, trabalho / (nome + ".meta.json")
    if not ficha.exists() or not destino.exists():
        ftp = ftplib.FTP(FTP, timeout=300)
        ftp.login()
        with open(destino, "wb") as f:
            ftp.retrbinary(f"RETR {pasta}/{nome}", f.write, 1 << 18)
        quando = ftp.sendcmd(f"MDTM {pasta}/{nome}").split()[-1]
        ftp.close()
        ficha.write_text(json.dumps({"url": f"ftp://{FTP}{pasta}/{nome}", "bytes": destino.stat().st_size, "modificado_em": quando, "sha256": sha256(destino)}), encoding="utf-8")
    df = read_dbf_bytes(datasus_dbc.decompress_bytes(destino.read_bytes()), nome, columns=[sistema["residencia"]])
    contagem = {c: int(n) for c, n in df[sistema["residencia"]].value_counts().items()}
    na_dtb = {c: n for c, n in contagem.items() if c in de6}
    dados, em_municipio = json.loads(ficha.read_text(encoding="utf-8")), sum(na_dtb.values())
    partes = publicaveis({"em_municipio_da_dtb": em_municipio, "fora": len(df) - em_municipio})
    return {c: dados[c] for c in ("url", "bytes", "modificado_em", "sha256")} | {"registros": len(df), "em_municipio_da_dtb": partes["em_municipio_da_dtb"]}, na_dtb


# --- Conferência com o TabNet --------------------------------------------------------------------------------------


def tabnet(sistema: dict, ano: int) -> tuple[dict[str, int], int]:
    """({código de 6 dígitos: total por residência}, residência ignorada) de um ano no TabNet."""
    formulario, prefixo, medida = sistema["tabnet"]
    pagina = rede.pedir(f"{TABNET}/deftohtm.exe?{formulario}", tempo=120).corpo.decode("latin-1")
    pares = [("Linha", "Município"), ("Coluna", "--Não-Ativa--"), ("Incremento", medida), ("Arquivos", f"{prefixo}{ano % 100:02d}.dbf")]
    pares += [(n, "TODAS_AS_CATEGORIAS__") for n in re.findall(r'<select[^>]*name=["\']?([^"\' >]+)', pagina, re.I)
              if n not in ("Linha", "Coluna", "Incremento", "Arquivos") and not n.startswith("listahidden")]
    dados = urllib.parse.urlencode([*pares, ("formato", "prn"), ("mostre", "Mostra")], encoding="latin-1").encode()
    pedido = urllib.request.Request(f"{TABNET}/tabcgi.exe?{formulario}", data=dados, headers={"User-Agent": rede.AGENTE, "Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(pedido, timeout=300) as r:
        texto = html.unescape(re.sub(r"<[^>]+>", "\n", r.read().decode("latin-1")))
    linhas = {n: 0 if v == "-" else int(v.replace(".", "")) for n, v in re.findall(r'"([^"]*)";([\d.]+|-)', texto)}
    total = linhas.pop("Total")
    municipios = {n[:6]: v for n, v in linhas.items() if n[:6].isdigit()}
    ignorada = sum(v for n, v in linhas.items() if not n[:6].isdigit())
    if sum(municipios.values()) + ignorada != total:
        raise SystemExit(f"TabNet, {prefixo}{ano}: as linhas não somam o total")
    time.sleep(1.5)
    return municipios, ignorada


def comparar(nossos: dict[str, int], deles: dict[str, int], ignorada: int, em_municipio: int | None = None) -> dict:
    """`em_municipio` é o nosso total em municípios como já saiu no bloco do ano. Se lá ele é null, os do TabNet também somem:
    com todos os municípios iguais, eles são o nosso."""
    dele = publicaveis({"em_municipio": sum(deles.values()), "ignorada": ignorada})
    if em_municipio is None:
        dele = dict.fromkeys(dele)
    lugares = {c for c in {*nossos, *deles} if nossos.get(c) or deles.get(c)}
    diferencas = [abs(nossos.get(c, 0) - deles.get(c, 0)) for c in lugares]
    return {"tabnet_em_municipio": dele["em_municipio"], "tabnet_ignorada": dele["ignorada"], "arquivo_em_municipio": em_municipio,
            "municipios": len(lugares), "municipios_iguais": sum(d == 0 for d in diferencas)}


def com_o_ftp(comparado: dict, do_dbc: dict, iguais: int) -> dict:
    """Junta o arquivo do FTP à comparação. Se o total dele é null, os do TabNet somem, porque podem ser iguais a ele."""
    if do_dbc["em_municipio_da_dtb"] is None:
        comparado = comparado | dict.fromkeys(("tabnet_em_municipio", "tabnet_ignorada"))
    return comparado | {"arquivo_do_ftp": do_dbc | {"municipios_iguais": iguais}}


# --- Supressão ----------------------------------------------------------------------------------------------------


def faixa_etaria(idade: str) -> int | None:
    """Menos de 1, 1 a 14, 15 a 29, 30 a 59, 60 ou mais. O primeiro dígito é a unidade: até 3, minutos, horas, dias ou meses."""
    if not re.fullmatch(r"[0-5]\d\d", idade) or idade == "000":
        return None
    if idade[0] < "4":
        return 0
    anos = int(idade[1:]) + (100 if idade[0] == "5" else 0)
    return next(i for i, limite in enumerate((1, 15, 30, 60, 1000)) if anos < limite)


def idade_da_mae(idade: str) -> int | None:
    """Menos de 20, 20 a 34, 35 ou mais."""
    return None if not idade.isdigit() or not 8 <= int(idade) <= 65 else 0 if int(idade) < 20 else 1 if int(idade) < 35 else 2


def capitulo(causa: str) -> int | None:
    if not re.match(r"[A-Z]\d\d", causa):
        return None
    letra, numero = causa[0], int(causa[1:3])
    partidas = {"D": 2 if numero < 50 else 3, "H": 7 if numero < 60 else 8}
    simples = dict(zip("ABCEFGIJKLMNOPQRSTVWXYZU", (1, 1, 2, 4, 5, 6, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 19, 20, 20, 20, 20, 21, 22)))
    return partidas.get(letra, simples.get(letra))


sexo = {"1": 0, "2": 1}.get
RECORTES = {"sim": {"sexo": ("SEXO", sexo), "faixa_etaria": ("IDADE", faixa_etaria), "capitulo_da_cid": ("CAUSABAS", capitulo)},
            "sinasc": {"sexo": ("SEXO", sexo), "idade_da_mae": ("IDADEMAE", idade_da_mae)}}
# Os que rodam em segundos vão em todos os anos fechados. No capítulo da CID, a programação linear não terminou um ano em 15 minutos:
# dele sai só a primeira passagem da supressão, que é o mínimo a esconder.
TODOS_OS_ANOS, SO_PRIMEIRA_PASSAGEM = ("sexo", "idade_da_mae"), ("capitulo_da_cid",)


def montar(contagem: dict[tuple[int, int], int], uf: np.ndarray, com_categoria: bool):
    """O sistema de somas que quem lê conhece: município, UF e Brasil e, com recorte, a categoria em cada um. A categoria ignorada
    entra nas somas e nunca é publicada: sem ela, o total menos as conhecidas a entregaria."""
    chaves = sorted(contagem)
    municipio, categoria = (np.array([c[i] for c in chaves], np.int64) for i in (0, 1))
    valor = np.array([contagem[c] for c in chaves], np.int64)
    lugares = {"codigo": municipio, "uf": uf[municipio]}
    if not com_categoria:
        return educacao.Vista(educacao.Cubo(lugares, valor), [("codigo",)], [("uf",), ()], K)
    cubo = educacao.Cubo(lugares | {"rede": categoria}, valor)
    nunca = {no: categoria[cubo.primeira[no]] == IGNORADO for no in (("codigo", "rede"), ("uf", "rede"), ("rede",))}
    return educacao.Vista(cubo, [("codigo",), ("codigo", "rede")], [("uf", "rede"), ("uf",), ("rede",), ()], K, nunca=nunca)


def por_categoria(tabela: pa.Table, coluna: str, categoria, residencia: str, indice: dict[str, int]) -> dict[tuple[int, int], int]:
    contagem = collections.Counter()
    for g in tabela.group_by([residencia, coluna]).aggregate([([], "count_all")]).to_pylist():
        if g[residencia] in indice:
            c = categoria(g[coluna])
            contagem[indice[g[residencia]], IGNORADO if c is None else c] += g["count_all"]
    return contagem


def medir_supressao(contagem: dict[tuple[int, int], int], uf: np.ndarray, recorte: str | None = None, motores: bool = True) -> dict:
    vista, inicio, rodadas = montar(contagem, uf, recorte is not None), time.monotonic(), None
    if motores:
        # Levanta ErroDeDeducao se os dois motores não chegam a zero.
        situacao = educacao.suprimir_ate_passar(vista, 40, True, recorte or "total")
        rodadas = {"reforcos": len(situacao["rodadas"]) - 1, "reveladas_no_fim": {m: d["reveladas"] for m, d in situacao["motores"].items()},
                   "margens_que_teriam_de_sumir": situacao["margens_que_nao_podem_ser_publicadas"]}
    else:
        vista.oculta = educacao._suprimir(vista, {no: np.zeros(vista.cubo.valor[no].size, dtype=bool) for no in vista.conhecidos})
    saida = {}
    for no, nome in zip(vista.tabelas, ("municipio", "municipio_e_categoria")):
        valor, conta = vista.cubo.valor[no], ~vista.nunca[no]
        oculta = vista.oculta[no] & conta
        municipios = np.unique(vista.cubo.grupo[("codigo",)][vista.cubo.primeira[no]][oculta]).size
        saida[nome] = {"celulas": int(conta.sum()), "ocultas": int(oculta.sum()), "pct_celulas_ocultas": round(100 * float(oculta.sum()) / int(conta.sum()), 2),
                       "pct_valor_oculto": round(100 * float(valor[oculta].sum()) / int(valor.sum()), 3), "municipios_com_oculta": municipios}
    return saida | {"motores": rodadas, "segundos": round(time.monotonic() - inicio, 1)}


# --- Tudo ---------------------------------------------------------------------------------------------------------


def medir(chave: str, sistema: dict, trabalho: Path, municipios: dict[str, str]) -> dict:
    codigos = sorted(municipios)
    de6, indice = {c[:6]: c for c in codigos}, {c[:6]: i for i, c in enumerate(codigos)}
    if len(de6) != len(codigos):
        raise SystemExit("dois municípios com os mesmos 6 primeiros dígitos")
    ufs = sorted(set(municipios.values()))
    uf = np.array([ufs.index(municipios[c]) for c in codigos], np.int64)
    saida = {"catalogo": metadados(sistema["conjunto"]), "s3": no_s3(sistema), "ftp": no_ftp(sistema), "api": da_api(sistema), "anos": {}, "tabnet": {},
             "supressao": {"total": {}, **{r: {} for r in RECORTES[chave]}}}
    colunas = [sistema[c] for c in ("residencia", "ocorrencia", "data", "tipo", "pais") if c in sistema] + [c for c, _ in RECORTES[chave].values()]
    for ano in (*FECHADOS, ABERTO):
        fonte = do_s3(trabalho, sistema["arquivo"].format(ano=ano))
        ficha, tabela = ler(trabalho, sistema, ano, colunas)
        medido, nossos = medir_ano(tabela, sistema, ano, de6)
        saida["anos"][str(ano)] = {"situacao": "fechado" if ano in FECHADOS else "preliminar"} | fonte | ficha | medido
        deles, ignorada = tabnet(sistema, ano)
        saida["tabnet"][str(ano)] = comparar(nossos, deles, ignorada, medido["residencia"]["em_municipio_da_dtb"])
        diverge = saida["tabnet"][str(ano)]["municipios_iguais"] != saida["tabnet"][str(ano)]["municipios"]
        if diverge:
            # O OpenDataSUS diverge: o arquivo do FTP é o que o TabNet usa? Se for, o total da série sai dele.
            do_dbc, nossos = do_ftp(trabalho, sistema, ano, de6)
            saida["tabnet"][str(ano)] = com_o_ftp(saida["tabnet"][str(ano)], do_dbc, comparar(nossos, deles, ignorada)["municipios_iguais"])
        print(chave, ano, saida["tabnet"][str(ano)]["municipios_iguais"], "de", saida["tabnet"][str(ano)]["municipios"], "iguais ao TabNet", flush=True)
        if ano not in FECHADOS:
            continue
        sup = saida["supressao"]
        sup["total"][str(ano)] = medir_supressao({(indice[c], 0): n for c, n in nossos.items()}, uf)
        for recorte, (coluna, categoria) in RECORTES[chave].items():
            if not diverge and (recorte in TODOS_OS_ANOS or ano == max(FECHADOS)):
                sup[recorte][str(ano)] = medir_supressao(por_categoria(tabela, coluna, categoria, sistema["residencia"], indice), uf, recorte,
                                                         recorte not in SO_PRIMEIRA_PASSAGEM)
                print("  ", recorte, sup[recorte][str(ano)]["municipio_e_categoria"], flush=True)
    return saida


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--municipios", type=Path, required=True)
    parser.add_argument("--trabalho", type=Path, required=True, help="guarda registros individuais: nunca no git, e apague no fim")
    parser.add_argument("--saida", type=Path, required=True)
    args = parser.parse_args()
    args.trabalho.mkdir(parents=True, exist_ok=True)
    municipios = {m["codigo"]: m["uf"] for m in json.loads(args.municipios.read_text(encoding="utf-8"))["municipios"]}
    saida = {"medido_em": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "k": K, "municipios_da_dtb": len(municipios),
             **{chave: medir(chave, sistema, args.trabalho, municipios) for chave, sistema in SISTEMAS.items()}}
    args.saida.write_text(json.dumps(saida, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(args.saida, args.saida.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
