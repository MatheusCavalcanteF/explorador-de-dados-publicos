"""F5: o que o Cadastro Nacional de Estabelecimentos de Saúde (CNES) publica de fato, em estabelecimentos e leitos, antes do
contrato.

Responde: que rotas oficiais e sem credencial existem, o que cada uma entrega e com que licença; as colunas, a codificação e a
data de cada arquivo; que competências (meses) existem e se um mês já publicado muda; se o código de município, de 6 dígitos,
vira o de 7 da DTB sem sobra; que municípios ficam sem leito ou sem estabelecimento; o que o cadastro tem de pessoa física; e
quanto daria errado somar os meses.

E confere os arquivos do OpenDataSUS, de onde os números saem, com duas fontes do próprio Ministério da Saúde:
- os arquivos mensais do CNES no FTP do DATASUS (LT, de leitos, e ST, de estabelecimentos), estabelecimento a estabelecimento;
- o TabNet, a ferramenta oficial de consulta, município a município.

Os arquivos de leitos de 2007 a 2024 não têm código de município, só o nome. Dois deles são lidos para saber quanto o nome
resolve.

Grava só metadados, contagens nacionais e o código ou o nome dos municípios que faltam. O cadastro tem nome, telefone e e-mail
de profissionais que atendem como pessoa física: nada disso sai de PASTA, que não pode ir para o git. Não usa
pipeline/cnes.py.

Uso, da raiz do repositório, com requirements-sih.txt (os .dbc do FTP) e a lista de municípios da coleta do IBGE. O que já está
em PASTA não é pedido de novo; sem nada nela, são cerca de 130 MB:
    python docs/medicoes/scripts/medir_cnes.py --municipios build/coleta/ibge.json --trabalho PASTA \\
        --saida docs/medicoes/resultados/cnes.json
"""
import argparse
import collections
import csv
import ftplib
import html
import io
import json
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(RAIZ))
from pipeline import rede  # noqa: E402

S3 = "https://s3.sa-east-1.amazonaws.com/ckan.saude.gov.br/"
CATALOGO = "https://dadosabertos.saude.gov.br/dataset/"
API = "https://apidadosabertos.saude.gov.br"
TABNET = "http://tabnet.datasus.gov.br/cgi"
FTP, PASTA_FTP = "ftp.datasus.gov.br", "/dissemin/publicos/CNES/200508_/Dados"
CONJUNTOS = ("cnes-cadastro-nacional-de-estabelecimentos-de-saude", "hospitais-e-leitos")
CADASTRO = "CNES/cnes_estabelecimentos_csv.zip"
# De 2025 em diante, .zip com o código do município. Antes, .csv só com o nome.
COM_CODIGO, SO_NOME = (2025, 2026), range(2007, 2025)
LIDOS_PELO_NOME = (2007, 2024)
CONFERIDAS = {"202512": "2512", "202611": "2611"}               # competência: sufixo no FTP e no TabNet
HOSPITALARES = {"05": "HOSPITAL GERAL", "07": "HOSPITAL ESPECIALIZADO", "15": "UNIDADE MISTA", "20": "PRONTO SOCORRO GERAL",
                "21": "PRONTO SOCORRO ESPECIALIZADO"}
NUMEROS = ("LEITOS_EXISTENTES", "LEITOS_SUS", "UTI_TOTAL_EXIST", "UTI_TOTAL_SUS")
UTI = ("ADULTO", "PEDIATRICO", "NEONATAL", "QUEIMADO", "CORONARIANA")
GRUPOS = {"unidades_basicas": ("01", "02"), "hospitalares": tuple(HOSPITALARES), "pronto_atendimento": ("73",), "caps": ("70",)}
csv.field_size_limit(10_000_000)


class Fonte:
    """Pedidos com cópia local: o corpo como veio e, ao lado, URL, status, segundos, bytes e cabeçalhos."""

    def __init__(self, trabalho: Path):
        self.trabalho, self.fichas = trabalho, {}
        trabalho.mkdir(parents=True, exist_ok=True)

    def __call__(self, nome: str, url: str, metodo: str = "GET", cabecalhos: dict | None = None, dados: bytes | None = None, pausa: float = 1.2) -> bytes:
        arquivo, ficha = self.trabalho / nome, self.trabalho / (nome + ".meta.json")
        if not ficha.exists():
            if dados is None:
                r = rede.pedir(url, metodo=metodo, cabecalhos=cabecalhos, tempo=300, descomprimir=False)
            else:
                pedido = urllib.request.Request(url, data=dados, headers={"User-Agent": rede.AGENTE, "Content-Type": "application/x-www-form-urlencoded"})
                inicio = time.monotonic()
                with urllib.request.urlopen(pedido, timeout=300) as aberta:
                    r = rede.Resposta(aberta.status, dict(aberta.headers.items()), aberta.read(), time.monotonic() - inicio)
            arquivo.write_bytes(r.corpo)
            ficha.write_text(json.dumps({"url": url, "status": r.status, "segundos": round(r.segundos, 2), "bytes": int(r.cabecalho("Content-Length") or len(r.corpo)),
                                         "last_modified": r.cabecalho("Last-Modified"), "sha256": rede.sha256(r.corpo) if metodo == "GET" else None}), encoding="utf-8")
            print(nome, r.status, len(r.corpo), round(r.segundos, 1), flush=True)
            time.sleep(pausa)
        self.fichas[nome] = json.loads(ficha.read_text(encoding="utf-8"))
        return arquivo.read_bytes()

    def ficha(self, nome: str, *campos: str) -> dict:
        return {c: self.fichas[nome][c] for c in campos or ("url", "status", "bytes", "last_modified", "sha256")}


# --- Rotas e metadados -------------------------------------------------------------------------------------------


def metadados(fonte: Fonte) -> dict:
    """Licença, frequência e datas que o catálogo do OpenDataSUS declara, do JSON embutido na página de cada conjunto."""
    saida = {}
    for nome in CONJUNTOS:
        pagina = fonte(f"{nome}.html", CATALOGO + nome).decode("utf-8")
        d = json.loads(re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', pagina, re.S)[1])["props"]["pageProps"]
        saida[nome] = {c: d[c] for c in ("title", "license_id", "license_title", "license_url", "version", "metadata_created", "metadata_modified")} | {
            "url": CATALOGO + nome, "extras": {e["key"]: e["value"] for e in d["extras"]}, "formatos": dict(collections.Counter(r["format"] for r in d["resources"])),
            "csv": [{"nome": r["name"], "url": r["url"], "criado": r["created"], "modificado": r["last_modified"]} for r in d["resources"] if r["format"] == "CSV"]}
    return saida


def api(fonte: Fonte) -> dict:
    """Quantas linhas a API devolve por pedido, contra o limite que ela documenta, e que competências ela tem."""
    saida = {}
    for rota, limite in (("/assistencia-a-saude/cnes-leitos?nu_comp=202512", 1000), ("/assistencia-a-saude/cnes-leitos?nu_comp=202611", 1000),
                         ("/assistencia-a-saude/cnes-estabelecimentos?nu_comp=202512", 1000), ("/assistencia-a-saude/cnes-estabelecimentos?nu_comp=202611", 1000),
                         ("/cnes/estabelecimentos?status=1", 1000)):
        nome = "api_" + re.sub(r"\W+", "_", rota).strip("_") + ".json"
        ((_, linhas),) = json.loads(fonte(nome, f"{API}{rota}&limit={limite}&offset=0")).items()
        saida[rota] = {"limite_pedido": limite, "linhas_recebidas": len(linhas), "segundos": fonte.fichas[nome]["segundos"],
                       "colunas": list(linhas[0]) if linhas else []}
    tipos = json.loads(fonte("api_tipounidades.json", f"{API}/cnes/tipounidades"))["tipos_unidade"]
    saida["tipos_de_unidade"] = {f"{t['codigo_tipo_unidade']:02d}": t["descricao_tipo_unidade"] for t in sorted(tipos, key=lambda t: t["codigo_tipo_unidade"])}
    return saida


def cabecalhos_antigos(fonte: Fonte) -> dict:
    """Tamanho, data e colunas dos arquivos de leitos de 2007 a 2024, só com o começo de cada um."""
    saida = {}
    for ano in SO_NOME:
        nome, url = f"leitos_{ano}", f"{S3}Leitos_SUS/Leitos_{ano}.csv"
        fonte(nome + ".head", url, metodo="HEAD", pausa=0.3)
        colunas = next(csv.reader(io.StringIO(fonte(nome + ".inicio", url, cabecalhos={"Range": "bytes=0-1500"}, pausa=0.3).decode("latin-1"))))
        saida[str(ano)] = fonte.ficha(nome + ".head", "bytes", "last_modified") | {"colunas": len(colunas), "com_codigo_do_municipio": any("IBGE" in c for c in colunas)}
    for ano in (COM_CODIGO[-1] + 1,):
        fonte(f"leitos_{ano}.head", f"{S3}Leitos_SUS/Leitos_csv_{ano}.zip", metodo="HEAD", pausa=0.3)
        saida[f"{ano}, que ainda não existe"] = fonte.ficha(f"leitos_{ano}.head", "status")
    return saida


# --- Os arquivos --------------------------------------------------------------------------------------------------


def abrir(zip_: bytes) -> tuple[dict, list[str], list[dict]]:
    """(ficha do .csv dentro do .zip, colunas, linhas)."""
    with zipfile.ZipFile(io.BytesIO(zip_)) as z:
        (membro,) = z.infolist()
        bruto = z.read(membro)
    try:
        texto, codificacao = bruto.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        texto, codificacao = bruto.decode("latin-1"), "latin-1"
    leitor = csv.reader(io.StringIO(texto, newline=""), delimiter=";")
    colunas = next(leitor)
    linhas = list(leitor)
    ficha = {"membro": membro.filename, "gravado_em": "%04d-%02d-%02dT%02d:%02d:%02d" % membro.date_time, "bytes_do_csv": len(bruto), "codificacao": codificacao,
             "separador": ";", "colunas": colunas, "linhas": len(linhas), "linhas_com_outra_largura": sum(len(l) != len(colunas) for l in linhas)}
    return ficha, colunas, [dict(zip(colunas, l)) for l in linhas]


def ler_leitos(fonte: Fonte) -> tuple[dict, list[dict]]:
    fichas, linhas = {}, []
    for ano in COM_CODIGO:
        nome = f"Leitos_csv_{ano}.zip"
        ficha, _, do_ano = abrir(fonte(nome, f"{S3}Leitos_SUS/{nome}"))
        fichas[str(ano)] = fonte.ficha(nome) | ficha
        linhas += do_ano
    for l in linhas:
        l |= {c: int(l[c]) for c in l if c.startswith(("LEITOS_", "UTI_"))}
    return fichas, linhas


def codigos(linhas: list[dict], de6: dict, coluna: str = "CO_IBGE") -> dict:
    """O código de 6 dígitos contra a DTB."""
    achados = collections.Counter(l[coluna] for l in linhas)
    return {"larguras": dict(collections.Counter(len(c) for c in achados)), "distintos": len(achados), "fora_da_dtb": {c: n for c, n in sorted(achados.items()) if c not in de6},
            "do_distrito_federal": sorted(c for c in achados if c.startswith("53"))}


def medir_leitos(linhas: list[dict], de6: dict, ufs: dict) -> dict:
    competencias = {}
    por_mes = collections.defaultdict(list)
    for l in linhas:
        por_mes[l["COMP"]].append(l)
    anterior = None
    for comp, do_mes in sorted(por_mes.items()):
        soma = {c: sum(l[c] for l in do_mes) for c in NUMEROS}
        competencias[comp] = {"unidades": len(do_mes), "cnes_repetidos": len(do_mes) - len({l["CNES"] for l in do_mes}), "municipios": len({l["CO_IBGE"] for l in do_mes}),
                              "ufs": len({l["UF"] for l in do_mes})} | soma | {
            "variacao_dos_leitos_pct": None if anterior is None else round((soma["LEITOS_EXISTENTES"] / anterior - 1) * 100, 2)}
        anterior = soma["LEITOS_EXISTENTES"]
    fechado = [c for c in competencias if c.startswith(str(COM_CODIGO[0]))]
    ultima = max(competencias)
    da_ultima = {l["CO_IBGE"] for l in por_mes[ultima]}
    por_municipio = collections.Counter()
    for l in por_mes[ultima]:
        por_municipio[l["CO_IBGE"]] += l["LEITOS_EXISTENTES"]
    return {
        "competencias": competencias,
        "somar_os_meses": {"soma_dos_12_meses_de_2025": sum(competencias[c]["LEITOS_EXISTENTES"] for c in fechado), "dezembro_de_2025": competencias[max(fechado)]["LEITOS_EXISTENTES"]},
        "regras": {
            "sus_maior_que_existentes": sum(l["LEITOS_SUS"] > l["LEITOS_EXISTENTES"] for l in linhas),
            "uti_maior_que_existentes": sum(l["UTI_TOTAL_EXIST"] > l["LEITOS_EXISTENTES"] for l in linhas),
            "uti_sus_maior_que_uti": sum(l["UTI_TOTAL_SUS"] > l["UTI_TOTAL_EXIST"] for l in linhas),
            "uti_sus_maior_que_sus": sum(l["UTI_TOTAL_SUS"] > l["LEITOS_SUS"] for l in linhas),
            "partes_da_uti_que_nao_dao_o_total": sum(sum(l[f"UTI_{p}_{s}"] for p in UTI) != l[f"UTI_TOTAL_{s}"] for l in linhas for s in ("EXIST", "SUS")),
            "unidades_sem_leito": sum(l["LEITOS_EXISTENTES"] < 1 for l in linhas), "negativos": sum(l[c] < 0 for l in linhas for c in NUMEROS),
            "com_motivo_de_desativacao": sum(l["MOTIVO_DESABILITACAO"] != "" for l in linhas)},
        "tipos": {t: {"nomes": sorted({l["DS_TIPO_UNIDADE"] for l in linhas if l["CO_TIPO_UNIDADE"] == t}), "linhas": n}
                  for t, n in sorted(collections.Counter(l["CO_TIPO_UNIDADE"] for l in linhas).items())},
        "natureza_de_pessoa_fisica": sum(l["NATUREZA_JURIDICA"].startswith("4") for l in linhas),
        "codigos": codigos(linhas, de6) | {"uf_diferente_da_sigla": sum(l["UF"] != ufs.get(l["CO_IBGE"]) for l in linhas)},
        "ultima": {"competencia": ultima, "municipios_sem_leito": len(set(de6) - da_ultima), "municipios_de_1_a_4_leitos": sum(n < 5 for n in por_municipio.values()),
                   "municipios_com_uma_unidade": sum(n == 1 for n in collections.Counter(l["CO_IBGE"] for l in por_mes[ultima]).values()),
                   "boa_esperanca_do_norte": sum(l["CO_IBGE"] == "510183" for l in linhas)}}


def medir_cadastro(linhas: list[dict], leitos: list[dict], de6: dict, nomes: dict) -> dict:
    ativos = [l for l in linhas if l["CO_MOTIVO_DESAB"] == ""]
    fora = collections.Counter(l["CO_IBGE"] for l in ativos if l["CO_IBGE"] not in de6)
    por_municipio = collections.Counter(l["CO_IBGE"] for l in ativos)
    tipo = lambda l: l["TP_UNIDADE"].zfill(2) if l["TP_UNIDADE"] else ""
    pessoa = [l for l in ativos if l["CO_NATUREZA_JUR"].startswith("4")]
    pf_por_municipio = collections.Counter(l["CO_IBGE"] for l in pessoa)
    ultima = max(l["COMP"] for l in leitos)
    ativos_cnes = {l["CO_CNES"].zfill(7) for l in ativos}
    com_leito = [l["CNES"] for l in leitos if l["COMP"] == ultima]
    return {
        "registros": len(linhas), "cnes_repetidos": len(linhas) - len({l["CO_CNES"].zfill(7) for l in linhas}), "larguras_do_cnes": dict(collections.Counter(len(l["CO_CNES"]) for l in linhas)),
        "ativos": len(ativos), "motivos_de_desativacao": dict(collections.Counter(l["CO_MOTIVO_DESAB"] or "sem motivo (ativo)" for l in linhas).most_common()),
        "codigos": codigos(linhas, de6) | {"ativos_fora_da_dtb": dict(fora), "uf_diferente_do_codigo": sum(l["CO_UF"] != l["CO_IBGE"][:2] for l in linhas)},
        "municipios": {"com_ativo": len(por_municipio), "sem_ativo": [f"{de6[c]} {nomes[c]}" for c in sorted(set(de6) - set(por_municipio))], "menor": min(por_municipio.values()),
                       "maior": max(por_municipio.values()), "de_1_a_4": sum(n < 5 for n in por_municipio.values()), "boa_esperanca_do_norte": por_municipio["510183"],
                       "brasilia": por_municipio["530010"]},
        "tipos_dos_ativos": dict(sorted(collections.Counter(tipo(l) for l in ativos).items())),
        "grupos": {g: {"tipos": list(ts), "ativos": sum(tipo(l) in ts for l in ativos), "municipios": len({l["CO_IBGE"] for l in ativos if tipo(l) in ts}),
                       "pessoa_fisica": sum(tipo(l) in ts for l in pessoa)} for g, ts in GRUPOS.items()},
        "pessoa_fisica": {"ativos": len(pessoa), "naturezas": dict(collections.Counter(l["CO_NATUREZA_JUR"] for l in pessoa)), "por_tipo": dict(collections.Counter(tipo(l) for l in pessoa).most_common()),
                          "municipios_com_um": sum(n == 1 for n in pf_por_municipio.values()), "municipios_de_1_a_4": sum(n < 5 for n in pf_por_municipio.values()),
                          "colunas_que_identificam": ["NO_RAZAO_SOCIAL", "NO_FANTASIA", "NU_TELEFONE", "NO_EMAIL", "NO_LOGRADOURO", "NU_ENDERECO", "NU_LATITUDE", "NU_LONGITUDE"],
                          "coluna_de_cpf": any("CPF" in c for c in linhas[0])},
        "unidades_com_leito": {"competencia": ultima, "na_lista_de_leitos": len(com_leito), "ativas_no_cadastro": sum(c in ativos_cnes for c in com_leito)}}


def pelo_nome(fonte: Fonte, municipios: list[dict]) -> dict:
    """Quanto o nome do município, sem código, resolve nos arquivos antigos: UF e nome iguais, sem acento e sem caixa."""
    chato = lambda t: re.sub(r"[^A-Z]", "", unicodedata.normalize("NFD", t.upper()).encode("ascii", "ignore").decode())
    dtb = {(m["uf"], chato(m["nome"])) for m in municipios}
    saida = {}
    for ano in LIDOS_PELO_NOME:
        bruto = fonte(f"Leitos_{ano}.csv", f"{S3}Leitos_SUS/Leitos_{ano}.csv")
        try:
            texto = bruto.decode("utf-8")
        except UnicodeDecodeError:
            texto = bruto.decode("latin-1")
        pares = {(l["UF"], l["MUNICIPIO"]) for l in csv.DictReader(io.StringIO(texto, newline=""))}
        sem = sorted(f"{nome}/{uf}" for uf, nome in pares if (uf, chato(nome)) not in dtb)
        saida[str(ano)] = {"municipios_no_arquivo": len(pares), "achados_pelo_nome": len(pares) - len(sem), "sem_par": sem}
    return saida


# --- Conferência com o FTP e o TabNet ------------------------------------------------------------------------------


def ftp_do_mes(trabalho: Path, tipo: str, mes: str) -> tuple[list, dict]:
    """(tabelas das 27 UFs, ficha) de um mês do CNES no FTP do DATASUS."""
    import datasus_dbc

    from pipeline.dbf_reader import read_dbf_bytes
    pasta = trabalho / f"{tipo}{mes}"
    if not (pasta / "datas.json").exists():
        pasta.mkdir(exist_ok=True)
        with ftplib.FTP(FTP, timeout=120) as f:
            f.login()
            f.cwd(f"{PASTA_FTP}/{tipo}")
            nomes = sorted(n for n in f.nlst() if n[4:8] == mes and n.lower().endswith(".dbc"))
            datas = {n: f.sendcmd(f"MDTM {n}")[4:] for n in nomes}
            for n in nomes:
                with open(pasta / n, "wb") as destino:
                    f.retrbinary(f"RETR {n}", destino.write)
        (pasta / "datas.json").write_text(json.dumps(datas), encoding="utf-8")
    datas = json.loads((pasta / "datas.json").read_text(encoding="utf-8"))
    arquivos = sorted(pasta.glob("*.dbc"))
    return ([read_dbf_bytes(datasus_dbc.decompress_bytes(a.read_bytes()), a.name) for a in arquivos],
            {"arquivos": len(arquivos), "bytes": sum(a.stat().st_size for a in arquivos), "gravados_em": sorted({_dia(d) for d in datas.values()})})


def _dia(mdtm: str) -> str:
    return f"{mdtm[:4]}-{mdtm[4:6]}-{mdtm[6:8]}"


def datas_no_ftp(trabalho: Path) -> dict:
    """Quando cada mês de leitos de São Paulo foi gravado no FTP pela última vez: se um mês antigo muda, a data dele anda."""
    guardado = trabalho / "datas_no_ftp.json"
    if not guardado.exists():
        with ftplib.FTP(FTP, timeout=120) as f:
            f.login()
            f.cwd(f"{PASTA_FTP}/LT")
            nomes = sorted(n for n in f.nlst() if re.fullmatch(r"LTSP2[56]\d\d\.dbc", n, re.I))
            guardado.write_text(json.dumps({"20" + n[4:8]: _dia(f.sendcmd(f"MDTM {n}")[4:]) for n in nomes}), encoding="utf-8")
    return json.loads(guardado.read_text(encoding="utf-8"))


def conferir_ftp(trabalho: Path, leitos: list[dict], cadastro: list[dict], de6: dict) -> dict:
    saida = {}
    for comp, mes in CONFERIDAS.items():
        tabelas, ficha = ftp_do_mes(trabalho, "LT", mes)
        deles, onde, tipos = collections.defaultdict(lambda: [0, 0]), {}, {}
        for t in tabelas:
            for cnes, mun, tipo, existe, sus in zip(t["CNES"], t["CODUFMUN"], t["TP_UNID"], t["QT_EXIST"], t["QT_SUS"]):
                c = str(cnes).zfill(7)
                deles[c][0] += int(existe)
                deles[c][1] += int(sus)
                onde[c], tipos[c] = str(mun), str(tipo).zfill(2)
        nossos = {l["CNES"]: l for l in leitos if l["COMP"] == comp}
        so_la = [c for c in deles if c not in nossos and deles[c][0]]
        saida[f"leitos_{comp}"] = ficha | {
            "unidades_no_opendatasus": len(nossos), "com_os_mesmos_leitos": sum(deles.get(c) == [l["LEITOS_EXISTENTES"], l["LEITOS_SUS"]] for c, l in nossos.items()),
            "no_mesmo_municipio": sum(onde.get(c) == l["CO_IBGE"] for c, l in nossos.items()), "leitos_no_ftp": sum(v[0] for v in deles.values()),
            "unidades_so_no_ftp": len(so_la), "leitos_so_no_ftp": sum(deles[c][0] for c in so_la), "tipos_so_no_ftp": dict(collections.Counter(tipos[c] for c in so_la).most_common()),
            "hospitalares_so_no_ftp": sum(tipos[c] in HOSPITALARES for c in so_la)}
    tabelas, ficha = ftp_do_mes(trabalho, "ST", max(CONFERIDAS.values()))
    st = {str(c).zfill(7): (str(m), str(t).zfill(2)) for tab in tabelas for c, m, t in zip(tab["CNES"], tab["CODUFMUN"], tab["TP_UNID"])}
    situacao = {l["CO_CNES"].zfill(7): l for l in cadastro}
    ativos = {c for c, l in situacao.items() if l["CO_MOTIVO_DESAB"] == ""}
    comuns = ativos & set(st)
    saida[f"estabelecimentos_{max(CONFERIDAS)}"] = ficha | {
        "no_ftp": len(st), "municipios_no_ftp": len({m for m, _ in st.values()}), "codigos_fora_da_dtb": sorted({m for m, _ in st.values()} - set(de6)), "ativos_no_cadastro": len(ativos),
        "nos_dois": len(comuns), "no_mesmo_municipio": sum(st[c][0] == situacao[c]["CO_IBGE"] for c in comuns), "so_no_cadastro": len(ativos - set(st)), "so_no_ftp": len(set(st) - ativos),
        "so_no_ftp_e_desativados_no_cadastro": sum(c in situacao for c in set(st) - ativos)}
    # Município que existe na lista do IBGE há pouco tempo: o CNES já usava o código dele no fim do ano fechado?
    tabelas, _ = ftp_do_mes(trabalho, "ST", min(CONFERIDAS.values()))
    saida[f"boa_esperanca_do_norte_{min(CONFERIDAS)}"] = sum(int((t["CODUFMUN"].astype(str) == "510183").sum()) for t in tabelas)
    return saida | {"leitos_de_sp_gravados_em": datas_no_ftp(trabalho)}


def tabnet(fonte: Fonte, formulario: str, arquivo: str, medida: str, tipos: tuple = ()) -> dict[str, int]:
    """{código de 6 dígitos: valor} de uma consulta ao TabNet, com uma linha por município."""
    pagina = fonte(f"tabnet_{formulario}.html", f"{TABNET}/deftohtm.exe?cnes/cnv/{formulario}.def", pausa=1.5).decode("latin-1")
    pares = [("Linha", "Município"), ("Coluna", "--Não-Ativa--"), ("Incremento", medida), ("Arquivos", arquivo)]
    for nome, corpo in re.findall(r'<select[^>]*name=["\']?([^"\' >]+)[^>]*>(.*?)</select>', pagina, re.I | re.S):
        if nome in ("Linha", "Coluna", "Incremento", "Arquivos") or nome.startswith("listahidden"):
            continue
        if nome == "STipo_de_Estabelecimento" and tipos:
            opcoes = {html.unescape(t).strip(): v for v, t in re.findall(r'<option[^>]*value=["\']?([^"\'>]+)["\']?[^>]*>\s*([^<\r\n]*)', corpo, re.I)}
            pares += [(nome, opcoes[t]) for t in tipos]
        else:
            pares.append((nome, "TODAS_AS_CATEGORIAS__"))
    dados = urllib.parse.urlencode([*pares, ("formato", "prn"), ("mostre", "Mostra")], encoding="latin-1").encode()
    resposta = fonte(f"tabnet_{arquivo}_{medida}.html", f"{TABNET}/tabcgi.exe?cnes/cnv/{formulario}.def", dados=dados, pausa=1.5).decode("latin-1")
    texto = html.unescape(re.sub(r"<[^>]+>", "\n", resposta))
    valores = {c: 0 if v == "-" else int(v.replace(".", "")) for c, v in re.findall(r'"(\d{6}) [^"]*";([\d.]+|-)', texto)}
    total = int(re.search(r'"Total";([\d.]+)', texto)[1].replace(".", ""))
    if sum(valores.values()) != total:
        raise SystemExit(f"TabNet, {arquivo}: os municípios somam {sum(valores.values())}, e o total é {total}")
    return valores


def conferir_tabnet(fonte: Fonte, leitos: list[dict], cadastro: list[dict]) -> dict:
    saida = {}
    for comp, mes in CONFERIDAS.items():
        for medida, coluna in (("Quantidade_existente", "LEITOS_EXISTENTES"), ("Quantidade_SUS", "LEITOS_SUS")):
            # O TabNet separa leitos de internação e complementares (UTI, cuidados intermediários); o arquivo traz os dois juntos.
            internacao = tabnet(fonte, "leiintbr", f"ltbr{mes}.dbf", medida, tuple(HOSPITALARES.values()))
            complementares = tabnet(fonte, "leiutibr", f"lubr{mes}.dbf", medida, tuple(HOSPITALARES.values()))
            deles = collections.Counter(internacao) + collections.Counter(complementares)
            nossos = collections.Counter()
            for l in leitos:
                if l["COMP"] == comp:
                    nossos[l["CO_IBGE"]] += l[coluna]
            lugares = set(deles) | {c for c, n in nossos.items() if n}
            saida[f"{coluna.lower()}_{comp}"] = {"tabnet_internacao": sum(internacao.values()), "tabnet_complementares": sum(complementares.values()), "opendatasus": sum(nossos.values()),
                                                 "municipios": len(lugares), "municipios_iguais": sum(deles[c] == nossos[c] for c in lugares)}
    ultimo = max(CONFERIDAS.values())
    deles = tabnet(fonte, "estabbr", f"stbr{ultimo}.dbf", "Quantidade")
    nossos = collections.Counter(l["CO_IBGE"] for l in cadastro if l["CO_MOTIVO_DESAB"] == "")
    diferencas = [abs(deles.get(c, 0) - nossos[c]) for c in set(deles) | set(nossos)]
    saida[f"estabelecimentos_{max(CONFERIDAS)}"] = {
        "tabnet": sum(deles.values()), "cadastro": sum(nossos.values()), "municipios": len(diferencas), "municipios_iguais": sum(d == 0 for d in diferencas),
        "maior_diferenca": max(diferencas), "observacao": "O TabNet é a competência; o cadastro, a cópia do dia. A diferença esperada é o que mudou entre os dois."}
    return saida


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--municipios", type=Path, required=True)
    p.add_argument("--trabalho", type=Path, required=True)
    p.add_argument("--saida", type=Path, required=True)
    args = p.parse_args()
    municipios = json.loads(args.municipios.read_text(encoding="utf-8"))["municipios"]
    de6, nomes = {m["codigo"][:6]: m["codigo"] for m in municipios}, {m["codigo"][:6]: f"{m['nome']}/{m['uf']}" for m in municipios}
    if len(de6) != len(municipios):
        raise SystemExit("há municípios com os 6 primeiros dígitos iguais")
    fonte = Fonte(args.trabalho)
    fichas, leitos = ler_leitos(fonte)
    ficha_cadastro, colunas, cadastro = abrir(fonte("cnes_estabelecimentos_csv.zip", S3 + CADASTRO))
    resultado = {
        "medido_em": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "municipios_da_dtb": len(municipios),
        "catalogo_opendatasus": metadados(fonte), "api": api(fonte), "leitos_de_2007_a_2024": cabecalhos_antigos(fonte),
        "arquivos_de_leitos": fichas, "leitos": medir_leitos(leitos, de6, {m["codigo"][:6]: m["uf"] for m in municipios}),
        "arquivo_do_cadastro": fonte.ficha("cnes_estabelecimentos_csv.zip") | ficha_cadastro, "cadastro": medir_cadastro(cadastro, leitos, de6, nomes),
        "pelo_nome": pelo_nome(fonte, municipios), "ftp_datasus": conferir_ftp(args.trabalho, leitos, cadastro, de6), "tabnet": conferir_tabnet(fonte, leitos, cadastro)}
    args.saida.write_text(json.dumps(resultado, ensure_ascii=False, indent=1, allow_nan=False) + "\n", encoding="utf-8", newline="\n")
    print(args.saida, args.saida.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
