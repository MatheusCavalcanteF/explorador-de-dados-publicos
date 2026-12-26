"""F8: o que o SINISA (saneamento, Ministério das Cidades) publica de fato, antes do contrato.

Responde: que edições existem, o que cada módulo entrega, em que formato, com que tamanho e com que licença; se a origem dá como
saber que um arquivo mudou; como cada planilha diz quem respondeu, quem não respondeu, o que não se calcula e o que é zero; que
municípios faltam; onde há valor impossível; e que colunas trazem nome, contato ou texto livre.

E confere as planilhas de onde os números saem com:
- os relatórios em PDF da mesma edição: municípios que responderam e população deles, os dez totais, e alguns percentuais do Brasil;
- outras planilhas da mesma edição: o percentual de atendimento de cada município é refeito com as pessoas atendidas e a população, e o
  de cada estado e do Brasil, com a planilha oficial consolidada.
Os números dos relatórios foram lidos dos PDFs e estão em RELATORIO e PUBLICADO, abaixo.

Com --parquet, confere também cada valor do arquivo que pipeline/sinisa.py gravou. Fora isso, não usa nada dele. Só lê as colunas que têm código de indicador, população, UF ou resposta. Das colunas de nome, CNPJ, link e
texto livre, só o título é lido: nada do conteúdo delas é convertido, gravado ou impresso.

Uso, da raiz do repositório, só com requirements.txt. O que já está em PASTA não é pedido de novo; sem nada nela, são cerca de 180 MB.
PASTA não pode ir para o git:
    python docs/medicoes/scripts/medir_sinisa.py --municipios build/coleta/ibge.json --trabalho PASTA \\
        --saida docs/medicoes/resultados/sinisa.json --parquet build/sinisa/sinisa.parquet
"""
import argparse
import collections
import html
import io
import json
import re
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(RAIZ))
from pipeline import rede, xlsx  # noqa: E402

SINISA = "https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/saneamento/sinisa"
R, E26 = SINISA + "/resultados-sinisa", SINISA + "/resultados-sinisa/2026"
PAGINAS = {"menu": SINISA, "edicao_2024": R, "edicao_2025": R + "/resultados-sinisa-2025", "edicao_2026": E26}
# (ano de referência, módulo): os endereços que a página da edição dá. Só as planilhas.
ARQUIVOS = {
    (2023, "gestao"): R + "/SINISA_GESTAOMUNICIPAL_Informacoes_2023.xlsx",
    (2023, "agua"): SINISA + "/arquivos/SINISA_Resultados_Ref2023.zip",
    (2023, "residuos"): R + "/SINISA_RESIDUOS_Planilhas_2023.rar",
    (2023, "pluviais"): R + "/SINISA_AGUASPLUVIAIS_PLANILHAS_2023_V224042025.rar",
    (2024, "gestao"): R + "/copy_of_SINISA_GESTAO_MUNICIPAL_Informacoes_2024.xlsx",
    (2024, "agua"): R + "/SINISA_Resultados_Ref2024.zip",
    (2024, "esgoto"): R + "/SINISA_ESGOTO_Planilhas_2024.zip",
    (2024, "residuos"): R + "/SINISA_RESIDUOS_planilhas_2024.zip",
    (2024, "pluviais"): R + "/SINISA_AGUASPLUVIAIS_Informacoes_Indicadores_2025.zip",
    (2025, "gestao"): E26 + "/planilha-de-informacoes-gm_2026.zip",
    (2025, "agua"): E26 + "/SINISA_Planilhas_Agua_2025.zip",
    (2025, "esgoto"): E26 + "/SINISA_Planilhas_Esgoto_20252.zip",
    (2025, "residuos"): E26 + "/sinisa_residuos_planilhas_2025.zip",
    (2025, "pluviais"): E26 + "/SINISA_Planilhas_DrenagemAguasPluviais_2025.zip",
}
MODULOS = ("gestao", "agua", "esgoto", "residuos", "pluviais")
ANOS = (2024, 2025)
# A planilha principal de cada módulo e, em água, esgoto e resíduos, a que tem as pessoas atendidas; em água e esgoto, a consolidada por UF.
PRINCIPAL = {"gestao": r"(?i)GESTAO_MUNICIPAL|GM_2026", "agua": r"AGUA_Indicadores_Base", "esgoto": r"ESGOTO_Indicadores_Base",
             "residuos": r"RESIDUOS_Indicadores", "pluviais": r"PLUVIAIS_Indicadores.*xlsx"}
ATENDIDOS = {"agua": r"AGUA_Info.*T.{1,3}cnica.*Base", "esgoto": r"ESGOTO_Info.*T.{1,3}cnica.*Base", "residuos": r"Cobertura"}
POR_UF = {"agua": r"AGUA_Indicadores_UF", "esgoto": r"ESGOTO_Indicadores_UF"}
METRICAS = {"gestao": "OGM1001 OGM1101 OGM1201 OGM1301 OGM3001 OGM3004 OGM3201 OGM3301", "agua": "IAG0001 IAG0002 IAG0003 IAG2013",
            "esgoto": "IES0001 IES0002 IES0003 IES0007", "residuos": "IRS0001 IRS0002 IRS0003 IRS0005 IRS1004 IRS3002 IRS3010",
            "pluviais": "IAP0001 IAP0002 IGR0001"}
# Medidas para mostrar por que ficaram fora do catálogo.
FORA_DO_CATALOGO = {"agua": "IAG1003 IAG2006 IAG2015 IFA1001", "esgoto": "IES2003 IES2004", "residuos": "IFR1006 IRS3009", "pluviais": "IGR0002 IFD0008"}
# indicador: (pessoas atendidas, população)
CONTAS = {"agua": {"IAG0001": (("GTA0001", "GTA0002"), "DFE0001"), "IAG0002": (("GTA0001",), "DFE0002"), "IAG0003": (("GTA0002",), "DFE0003")},
          "esgoto": {"IES0001": (("GTE0001", "GTE0002"), "DFE0001"), "IES0002": (("GTE0001",), "DFE0002"), "IES0003": (("GTE0002",), "DFE0003")},
          "residuos": {"IRS0001": (("GTR0201",), "DFE0001"), "IRS0002": (("GTR0202",), "DFE0002")}}
USADAS = {c for lista in (*METRICAS.values(), *FORA_DO_CATALOGO.values()) for c in lista.split()} | {"DFE0001"} | {
    c for contas in CONTAS.values() for partes, denominador in contas.values() for c in (*partes, denominador)}
MAX_CABECALHO = 25
# Municípios que responderam e a população total deles, como estão no capítulo "Abrangência" de cada relatório.
RELATORIO = {
    2024: {"gestao": (4707, 194746443), "agua": (5144, 206818783), "esgoto": (2749, 173640502), "residuos": (4854, 201110435), "pluviais": (4845, 197796894)},
    2025: {"gestao": (4716, 192200126), "agua": (5272, 208918641), "esgoto": (2866, 176462929), "residuos": (4863, 201122022), "pluviais": (4802, 198311407)},
}
# Números do Brasil escritos nos relatórios da edição de 2026, com uma casa.
PUBLICADO = {"IAG0001": 84.5, "IAG0002": 93.1, "IES0001": 61.4, "IES0002": 68.1, "IRS0001": 93.6, "IRS0002": 98.5, "OGM3001": 2779}
PDFS = {2024: {"gestao": "007_RELATORIO_SINISA_GESTAO_MUNICIPAL_2025_defeso.pdf", "agua": "008_RELATORIO_SINISA_ABASTECIMENTO_AGUA_2025_defeso.pdf",
               "esgoto": "009_RELATORIO_SINISA_ESGOTAMENTO_SANITARIO_2025_defeso.pdf", "residuos": "010_RELATORIO_SINISA_RESIDUOS_SOLIDOS_2025_defeso.pdf",
               "pluviais": "011_RELATORIO_SINISA_AGUAS_PLUVIAIS_2025_defeso.pdf"},
        2025: {"gestao": "2026/relatorio_gm_2026_final.pdf", "agua": "2026/relatorio_agua_2026_final.pdf", "esgoto": "2026/relatorio_esgoto_2026_final.pdf",
               "residuos": "2026/relatorio_rsu_2026_final.pdf", "pluviais": "2026/relatorio_dren_2026_final.pdf"}}
NOVO, NORONHA = "5101837", "2605459"
RESPONDEU = ("Sim", "Participante")
CODIGO_DE_COLUNA = re.compile(r"([A-Z]{3}\d{4})\*?")
IBGE = re.compile(r"(?i)c[oó]d(igo)?[ _](do )?ibge")
CADASTRO = re.compile(r"(?i)\bnome\b|\bcnpj\b|\bcpf\b|telefone|celular|e-?mail|contato|\blink\b|observaç|esclareciment|\bsigla\b|respons[aá]vel (pel[ao] )?(preench|inform)")
CONTATO = re.compile(r"(?i)telefone|celular|e-?mail|\bcontato|\bcpf\b|respons[aá]vel (pel[ao] )?(preench|inform)")


class Fonte:
    """Pedidos com cópia local: o corpo como veio e, ao lado, URL, status, segundos, bytes e os cabeçalhos que diriam se ele mudou."""

    def __init__(self, trabalho: Path):
        self.trabalho, self.fichas = trabalho, {}
        trabalho.mkdir(parents=True, exist_ok=True)

    def __call__(self, nome: str, url: str) -> bytes:
        arquivo, ficha = self.trabalho / nome, self.trabalho / (nome + ".meta.json")
        if not ficha.exists():
            r = rede.pedir(url, tempo=300, descomprimir=False)
            arquivo.write_bytes(r.corpo)
            ficha.write_text(json.dumps({"url": url, "status": r.status, "segundos": round(r.segundos, 2), "bytes": len(r.corpo), "tipo": r.cabecalho("Content-Type"),
                                         "last_modified": r.cabecalho("Last-Modified"), "etag": r.cabecalho("ETag"), "sha256": rede.sha256(r.corpo)}), encoding="utf-8")
            print(nome, r.status, len(r.corpo), round(r.segundos, 1), flush=True)
            time.sleep(1)
        self.fichas[nome] = json.loads(ficha.read_text(encoding="utf-8"))
        return arquivo.read_bytes()


# --- Planilhas ----------------------------------------------------------------------------------------------------


def planilhas(corpo: bytes) -> dict[str, bytes]:
    """{nome: .xlsx} de um .zip, inclusive dos .zip dentro dele."""
    saida = {}
    with zipfile.ZipFile(io.BytesIO(corpo)) as z:
        for m in z.infolist():
            nome = m.filename.replace("\\", "/").rsplit("/", 1)[-1]
            if nome.endswith(".xlsx"):
                saida[nome] = z.read(m)
            elif nome.endswith(".zip"):
                saida |= planilhas(z.read(m))
    return saida


def cabecalho(planilha: bytes) -> tuple[int, list[list[str]]]:
    """(primeira linha com dado, as linhas acima dela), ou (0, []) se o cabeçalho não foi localizado.

    Toda planilha tem uma linha com o código das colunas, e nenhum dado vem antes dela. Depois dela ainda pode vir a dos nomes: só para
    achar o primeiro município, as três primeiras colunas são lidas, menos as que já se sabe que têm nome ou contato."""
    titulos, codigos = [], 0
    for numero, valores in xlsx.linhas(io.BytesIO(planilha)):
        if numero > MAX_CABECALHO:
            break
        titulos.append([" ".join(str(v).split()) if v is not None else "" for v in valores])
        if sum(bool(CODIGO_DE_COLUNA.fullmatch(c)) for c in titulos[-1]) >= 3:
            codigos = numero
            break
    if not codigos:
        return 0, []
    olhar = {0, 1, 2} - {i for linha in titulos for i, c in enumerate(linha) if CADASTRO.search(c)}
    primeira = next((n for n, valores in xlsx.linhas(io.BytesIO(planilha), colunas=lambda n: olhar if codigos < n <= MAX_CABECALHO else set())
                     if any(re.fullmatch(r"\d{7}", str(v)) for v in valores)), codigos + 1)
    for numero, valores in xlsx.linhas(io.BytesIO(planilha), colunas=lambda n: None if codigos < n < primeira else set()):
        if numero >= primeira:
            break
        if numero > codigos:
            titulos.append([" ".join(str(v).split()) if v is not None else "" for v in valores])
    return primeira, titulos


def ler(planilha: bytes) -> dict:
    """{linhas: {município: {código: valor}}, ...}. Só código, UF, resposta e as colunas de USADAS: link, conselho e consórcio também têm
    código de coluna, e ficam de fora."""
    primeira, titulos = cabecalho(planilha)
    posicao = {}
    for linha in titulos:
        for i, texto in enumerate(linha):
            if m := CODIGO_DE_COLUNA.fullmatch(texto):
                if m[1] in USADAS:
                    posicao.setdefault(m[1], i)
            elif re.match(r"(?i)respondeu ao m|município participante", texto):
                posicao["resposta"] = i
            elif texto == "UF":
                posicao["UF"] = i
            elif IBGE.fullmatch(texto):
                posicao["codigo"] = i
    pedidas, linhas = set(posicao.values()), {}
    for numero, valores in xlsx.linhas(io.BytesIO(planilha), colunas=lambda n: pedidas if n >= primeira else set()):
        if numero >= primeira and posicao["codigo"] < len(valores) and valores[posicao["codigo"]] is not None:
            linhas[str(valores[posicao["codigo"]])] = {c: valores[i] if i < len(valores) else None for c, i in posicao.items()}
    datas = [t for linha in titulos for t in linha if re.match(r"(Data de (publicação|retificação|Geração)|Gerado em)", t)]
    return {"primeira_linha": primeira, "datas": datas, "titulos": titulos, "linhas": linhas}


def por_uf(planilha: bytes) -> dict[str, dict[str, float]]:
    """{nome do lugar: {indicador: valor}} da planilha consolidada, que não tem município."""
    linhas, codigos = {}, None
    for _, valores in xlsx.linhas(io.BytesIO(planilha)):
        if codigos is None:
            codigos = valores if sum(bool(CODIGO_DE_COLUNA.fullmatch(str(v))) for v in valores) > 10 else None
        elif valores and valores[0]:
            linhas[valores[0]] = dict(zip(codigos, valores))
    return linhas


def numero(valor) -> float | None:
    if isinstance(valor, bool) or valor is None:
        return None
    if isinstance(valor, (int, float)):
        return valor
    texto = valor.strip()
    return float(texto.replace(".", "").replace(",", ".")) if re.fullmatch(r"-?\d[\d.]*,\d+", texto) else None


def responderam(lido: dict) -> list[str]:
    return [c for c, l in lido["linhas"].items() if "resposta" not in l or l["resposta"] in RESPONDEU]


# --- Medidas ------------------------------------------------------------------------------------------------------


def cobertura(lido: dict, populacao: dict[str, dict], municipios: dict[str, str], oficial: tuple[int, int] | None) -> dict:
    sim, linhas = responderam(lido), lido["linhas"]
    saida = {"linhas": len(linhas), "responderam": len(sim), "nao_responderam": len(linhas) - len(sim), "municipios_da_dtb_fora": len(set(municipios) - set(linhas)),
             "fora_da_dtb": len(set(linhas) - set(municipios)), "uf_diferente": sum(l["UF"] != municipios.get(c) for c, l in linhas.items()),
             "situacao_na_origem": dict(collections.Counter(str(l["resposta"]) for l in linhas.values() if "resposta" in l)),
             "por_uf": dict(sorted(collections.Counter(municipios[c] for c in sim).items())),
             "boa_esperanca_do_norte": "fora" if NOVO not in linhas else "responde" if NOVO in sim else "não responde",
             "fernando_de_noronha": "fora" if NORONHA not in linhas else "responde" if NORONHA in sim else "não responde"}
    if oficial:
        saida["populacao"] = sum(populacao[c]["DFE0001"] for c in sim)
        saida["relatorio"] = {"municipios": oficial[0], "populacao": oficial[1], "igual": (len(sim), saida["populacao"]) == oficial}
    return saida


def valores(lido: dict, coluna: str) -> dict:
    sim = set(responderam(lido))
    celulas = {c: lido["linhas"][c][coluna] for c in sim}
    numeros = sorted(n for v in celulas.values() if (n := numero(v)) is not None)
    textos = collections.Counter("vazio" if v in (None, "") else v.strip() for v in celulas.values() if numero(v) is None)
    saida = {"com_numero": len(numeros), "zeros": numeros.count(0), "negativos": sum(n < 0 for n in numeros), "acima_de_100": sum(n > 100 for n in numeros)}
    if numeros:
        saida |= {"minimo": numeros[0], "mediana": numeros[len(numeros) // 2], "maximo": numeros[-1],
                  "numero_como_texto": sum(isinstance(v, str) for v in celulas.values() if numero(v) is not None)}
    percentual = not coluna.startswith(("IRS1", "OGM"))
    return saida | {"acima_do_limite": sorted(c for c, v in celulas.items() if percentual and (numero(v) or 0) > 100),
                    "respostas": {t: n for t, n in textos.items() if t in ("Sim", "Não")}, "sem_numero": {t: n for t, n in sorted(textos.items()) if t not in ("Sim", "Não")},
                    "em_quem_nao_respondeu": dict(collections.Counter(str(l[coluna]) for c, l in lido["linhas"].items() if c not in sim))}


def refazer(modulo: str, indicadores: dict, atendidos: dict) -> dict:
    """O percentual oficial de cada município contra pessoas atendidas / população, e por que os vazios são vazios."""
    saida = {}
    for indicador, (partes, denominador) in CONTAS[modulo].items():
        iguais, diferentes, vazios = 0, [], collections.Counter()
        for codigo in responderam(indicadores):
            oficial, linha = numero(indicadores["linhas"][codigo][indicador]), atendidos["linhas"][codigo]
            pessoas, moradores = [numero(linha[p]) for p in partes], numero(linha[denominador])
            if oficial is None:
                vazios["atendidos_nao_informados" if None in pessoas else "populacao_zero" if not moradores else "atendidos_acima_da_populacao" if sum(pessoas) > moradores
                       else "outro_motivo"] += 1
            elif None in pessoas or not moradores or abs(sum(pessoas) / moradores * 100 - oficial) > 0.0051:
                diferentes.append(codigo)
            else:
                iguais += 1
        saida[indicador] = {"iguais": iguais, "diferentes": len(diferentes), "sem_valor_na_origem": dict(sorted(vazios.items()))}
    return saida


def refazer_ufs(modulo: str, indicadores: dict, atendidos: dict, oficiais: dict, municipios: dict[str, str], nomes: dict[str, str]) -> dict:
    """O percentual oficial das 27 UFs e do Brasil contra a soma dos municípios: só os que têm indicador, e todos os da planilha de atendidos."""
    saida = {}
    for indicador, (partes, denominador) in list(CONTAS[modulo].items())[:2]:
        for quem, codigos in (("so_com_indicador", indicadores["linhas"]), ("todos_da_planilha_de_atendidos", atendidos["linhas"])):
            somas = collections.defaultdict(lambda: [0, 0])
            for codigo in codigos:
                linha = atendidos["linhas"][codigo]
                for lugar in (nomes[municipios[codigo]], "Brasil"):
                    somas[lugar][0] += sum(numero(linha[p]) or 0 for p in partes)
                    somas[lugar][1] += numero(linha[denominador]) or 0
            diferencas = {lugar: abs(a / b * 100 - numero(oficiais[lugar][indicador])) for lugar, (a, b) in somas.items()}
            saida.setdefault(indicador, {})[quem] = {"lugares": len(diferencas), "iguais": sum(d <= 0.0051 for d in diferencas.values()),
                                                     "brasil": round(somas["Brasil"][0] / somas["Brasil"][1] * 100, 2), "brasil_oficial": numero(oficiais["Brasil"][indicador]),
                                                     "maior_diferenca_pontos": round(max(diferencas.values()), 2)}
    return saida


def brasil(atendidos: dict, indicador: str, partes: tuple, denominador: str) -> float:
    linhas = [atendidos["linhas"][c] for c in responderam(atendidos)]
    return round(sum(numero(l[p]) or 0 for l in linhas for p in partes) / sum(numero(l[denominador]) for l in linhas) * 100, 1)


def ausencias(agua: dict, esgoto: dict, atendidos_esgoto: dict, gestao: dict) -> dict:
    """O que gestão municipal diz de quem não está nas planilhas de água e de esgoto: a ausência não tem um motivo só."""
    def cruzar(codigos, coluna):
        contagem = collections.Counter({"Sim": "diz_ter_rede", "Não": "diz_nao_ter_rede"}.get(gestao["linhas"][c][coluna], "nao_respondeu_gestao") for c in codigos)
        return dict(sorted(contagem.items()))
    todos, com_indicador, com_ficha = set(gestao["linhas"]), set(esgoto["linhas"]), set(atendidos_esgoto["linhas"])
    return {"agua": {"na_planilha": cruzar(agua["linhas"], "OGM1001"), "fora": cruzar(todos - set(agua["linhas"]), "OGM1001")},
            "esgoto": {"na_planilha": cruzar(com_indicador, "OGM1101"), "fora": cruzar(todos - com_indicador, "OGM1101"),
                       "fora_mas_com_ficha_de_prestador": len(com_ficha - com_indicador), "sem_nada": len(todos - com_ficha)}}


def conferir_parquet(caminho: Path, lidos: dict[tuple[int, str], dict], municipios: dict[str, str]) -> dict:
    """O sinisa.parquet de pipeline/sinisa.py contra as planilhas lidas aqui: cada situação e cada valor, com nulo onde não há número."""
    import pyarrow.parquet as pq
    import yaml
    regras = yaml.safe_load((RAIZ / "catalogo" / "sinisa.yaml").read_text(encoding="utf-8"))["modulos"]
    linhas = pq.read_table(caminho).to_pylist()
    contagem = collections.Counter()
    for linha in linhas:
        for modulo, regra in regras.items():
            lido = lidos[linha["ano"], modulo]
            origem = lido["linhas"].get(linha["codigo"])
            existe = linha["codigo"] != NOVO or linha["ano"] >= 2025
            respondeu = origem is not None and ("resposta" not in origem or origem["resposta"] in RESPONDEU)
            esperada = "antes_de_existir" if not existe else "fora_da_planilha" if origem is None else "respondente" if respondeu else "nao_respondeu"
            contagem["situacoes_iguais" if linha[f"{modulo}_situacao"] == esperada else "situacoes_diferentes"] += 1
            for metrica, r in regra["metricas"].items():
                bruto = origem[r["coluna"]] if respondeu else None
                valor = {"Sim": True, "Não": False}.get(bruto) if r["unidade"] == "sim ou não" else numero(bruto)
                if linha["codigo"] in r.get("acima_do_limite", {}).get(linha["ano"], []):
                    valor = None
                igual = linha[metrica] is valor if valor is None or isinstance(valor, bool) else linha[metrica] == valor
                contagem[("valores" if valor is not None else "nulos") + ("_iguais" if igual else "_diferentes")] += 1
    return {"linhas": len(linhas), "municipios": len({l["codigo"] for l in linhas} & set(municipios))} | dict(sorted(contagem.items()))


def identificacao(titulos: list[list[str]]) -> list[str]:
    return sorted({t for linha in titulos for t in linha if CADASTRO.search(t)})


def colunas_de_contato(titulos: list[list[str]]) -> list[str]:
    return sorted({t for linha in titulos for t in linha if CONTATO.search(t)})


# --- Tudo ---------------------------------------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--municipios", type=Path, required=True)
    parser.add_argument("--trabalho", type=Path, required=True)
    parser.add_argument("--saida", type=Path, required=True)
    parser.add_argument("--parquet", type=Path, help="sinisa.parquet de `python -m pipeline.sinisa coletar`, para conferir valor a valor")
    args = parser.parse_args()
    dtb = json.loads(args.municipios.read_text(encoding="utf-8"))["municipios"]
    municipios = {m["codigo"]: m["uf"] for m in dtb}
    from pipeline import dtb as tabela_dtb
    nomes = dict(tabela_dtb.UFS.values())
    fonte, resultado = Fonte(args.trabalho), {"medido_em": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}

    paginas = {nome: fonte(f"pagina_{nome}.html", url).decode("utf-8", "replace") for nome, url in PAGINAS.items()}
    resultado["paginas"] = {}
    for nome, texto in paginas.items():
        links = {html.unescape(h) for h in re.findall(r'href="([^"]+)"', texto)}
        limpo = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", texto)).split())
        atualizada = re.search(r"Atualizado em (\d{2}/\d{2}/\d{4} \d{2}h\d{2})", limpo)
        licenca = re.search(r"Todo o conteúdo deste site está publicado sob a licença .{0,90}?Adaptada", limpo)
        resultado["paginas"][nome] = {"url": PAGINAS[nome], "atualizada_em": atualizada and atualizada[1], "licenca_no_rodape": licenca and licenca[0],
                                      "planilhas_que_aponta": sorted(u.rsplit("/", 1)[-1] for u in links if "sinisa" in u.lower() and u.endswith((".xlsx", ".zip", ".rar")))}

    corpos, resultado["arquivos"], resultado["identificacao"] = {}, {}, {}
    contato, cabecalhos = set(), {"planilhas": 0, "nao_localizados": []}
    for (ano, modulo), url in ARQUIVOS.items():
        nome = f"{ano}_{modulo}.{url.rsplit('.', 1)[-1]}"
        corpo, ficha = fonte(nome, url), fonte.fichas[nome]
        resultado["arquivos"].setdefault(str(ano), {})[modulo] = {c: ficha[c] for c in ("url", "bytes", "tipo", "last_modified", "etag", "sha256")}
        if nome.endswith(".rar"):
            resultado["arquivos"][str(ano)][modulo]["observacao"] = "formato .rar, que a biblioteca padrão não abre: não foi lido"
            continue
        corpos[ano, modulo] = {url.rsplit("/", 1)[-1]: corpo} if nome.endswith(".xlsx") else planilhas(corpo)
        resultado["arquivos"][str(ano)][modulo]["planilhas"] = len(corpos[ano, modulo])
        colunas = set()
        for arquivo, planilha in corpos[ano, modulo].items():
            primeira, titulos = cabecalho(planilha)
            cabecalhos["planilhas"] += 1
            if not primeira:
                cabecalhos["nao_localizados"].append(f"{ano}, {modulo}: {arquivo}")
            colunas |= set(identificacao(titulos))
            contato |= set(colunas_de_contato(titulos))
        resultado["identificacao"].setdefault(str(ano), {})[modulo] = sorted(colunas)
    resultado["colunas_de_telefone_email_cpf_ou_responsavel_pelo_preenchimento"] = sorted(contato)
    resultado["cabecalhos"] = cabecalhos

    def achar(ano, modulo, padrao):
        achadas = [p for n, p in corpos[ano, modulo].items() if re.search(padrao, n)]
        if len(achadas) != 1:
            raise SystemExit(f"{modulo} em {ano}: esperava uma planilha {padrao}, achei {len(achadas)}")
        return ler(achadas[0])

    for chave in ("cobertura", "planilhas", "valores", "fora_do_catalogo", "refeito_por_municipio", "refeito_por_uf", "ausencias"):
        resultado[chave] = {}
    todos = {}
    for ano in ANOS:
        lidos = {m: achar(ano, m, PRINCIPAL[m]) for m in MODULOS}
        atendidos = {m: achar(ano, m, p) for m, p in ATENDIDOS.items()}
        populacao, a = lidos["gestao"]["linhas"], str(ano)
        todos |= {(ano, m): l for m, l in lidos.items()}
        resultado["cobertura"][a] = {m: cobertura(l, populacao, municipios, RELATORIO[ano][m]) for m, l in lidos.items()}
        resultado["planilhas"][a] = {m: {"primeira_linha": l["primeira_linha"], "datas_no_cabecalho": l["datas"]} for m, l in lidos.items()}
        resultado["valores"][a] = {c: valores(lidos[m], c) for m, lista in METRICAS.items() for c in lista.split()}
        resultado["fora_do_catalogo"][a] = {c: {k: v for k, v in valores(lidos[m], c).items() if k not in ("acima_do_limite", "respostas", "em_quem_nao_respondeu")}
                                            for m, lista in FORA_DO_CATALOGO.items() for c in lista.split()}
        resultado["refeito_por_municipio"][a] = {m: refazer(m, lidos[m], atendidos[m]) for m in CONTAS}
        resultado["refeito_por_uf"][a] = {m: refazer_ufs(m, lidos[m], atendidos[m], por_uf(next(p for n, p in corpos[ano, m].items() if re.search(padrao, n))), municipios, nomes)
                                          for m, padrao in POR_UF.items()}
        resultado["ausencias"][a] = ausencias(lidos["agua"], lidos["esgoto"], atendidos["esgoto"], lidos["gestao"])
        if ano == 2025:
            refeitos = {c: brasil(atendidos[m], c, *CONTAS[m][c]) for m, c in (("agua", "IAG0001"), ("agua", "IAG0002"), ("esgoto", "IES0001"), ("esgoto", "IES0002"),
                                                                             ("residuos", "IRS0001"), ("residuos", "IRS0002"))}
            refeitos["OGM3001"] = resultado["valores"][a]["OGM3001"]["respostas"]["Sim"]
            resultado["percentuais_do_relatorio_2025"] = {c: {"relatorio": PUBLICADO[c], "refeito": v} for c, v in refeitos.items()}
        print(ano, "lido", flush=True)
    if args.parquet:
        resultado["parquet_contra_as_planilhas"] = conferir_parquet(args.parquet, todos, municipios)
    gestao_2023 = ler(next(iter(corpos[2023, "gestao"].values())))
    resultado["cobertura"]["2023"] = {"gestao": cobertura(gestao_2023, {}, municipios, None),
                                      "agua": cobertura(ler(next(p for n, p in corpos[2023, "agua"].items() if re.search(PRINCIPAL["agua"], n))), {}, municipios, None)}

    resultado["licenca"] = {"nas_planilhas": "nenhuma", "no_rodape_do_site": resultado["paginas"]["edicao_2026"]["licenca_no_rodape"],
                            "nos_relatorios": "Todos os direitos reservados. É permitida a reprodução de dados e de informações contidos nesta publicação, desde que citada a fonte.",
                            "relatorios": {str(ano): {m: f"{R}/{n}" for m, n in lista.items()} for ano, lista in PDFS.items()}}
    args.saida.write_text(json.dumps(resultado, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print("gravado", args.saida, args.saida.stat().st_size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
