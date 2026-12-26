"""F10: o que o TSE publica de resultados de eleição por município, antes do contrato.

Responde: que conjuntos existem, com que licença, tamanho e data; se há tabela oficial entre o código de município do TSE e o do IBGE, e se
o nome sozinho daria a mesma correspondência; se o arquivo nacional repete os estaduais; que eleições, turnos e cargos vêm no mesmo
arquivo; que contas fecham em toda zona, e quais parecem fechar e não fecham; onde o arquivo por partido diverge do de detalhe; e que
partidos trocam de número ou de sigla.

E confere o arquivo de detalhe da apuração, de onde os números saem, com outras publicações do próprio TSE:
- o arquivo por seção eleitoral, somado por município, nos três anos;
- o Relatório Resultado da Totalização, em PDF, e o Histórico da totalização. Os números foram lidos deles e estão em OFICIAL, abaixo;
- o conjunto Comparecimento e abstenção de 2024, somado por município e turno. Ele é por perfil do eleitor, e só as quantidades são lidas;
- a lista de eleições suplementares.
Em 2024, o arquivo por candidato mostra se os votos que faltam no arquivo por partido existem em outro lugar. As colunas de nome dele, e de
qualquer outro dado de pessoa, não são lidas.

Com --parquet, confere também cada valor dos arquivos que pipeline/tse.py gravou. Fora isso, não usa nada dele.

Uso, da raiz do repositório, só com requirements.txt. O que já está em PASTA não é pedido de novo; sem nada nela, são cerca de 880 MB.
PASTA não pode ir para o git:
    python docs/medicoes/scripts/medir_tse.py --municipios build/coleta/ibge.json --trabalho PASTA \\
        --saida docs/medicoes/resultados/tse.json --parquet build/tse
"""
import argparse
import collections
import csv
import gzip
import io
import json
import re
import sys
import unicodedata
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.csv as pc
import pyarrow.parquet as pq

RAIZ = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(RAIZ))
from pipeline import rede  # noqa: E402

API = "https://dadosabertos.tse.jus.br/api/3/action/package_show?id="
CDN = "https://cdn.tse.jus.br/estatistica/sead/odsele/"
CONJUNTOS = ("resultados-2022", "resultados-2024", "resultados-2026", "codigos-oficiais-de-uf-e-municipios-segundo-o-tse-e-o-ibge")
ANOS = (2022, 2024, 2026)
ARQUIVOS = {"municipio_tse_ibge": CDN + "municipio_tse_ibge/municipio_tse_ibge.zip",
            "votacao_candidato_munzona_2024": CDN + "votacao_candidato_munzona/votacao_candidato_munzona_2024.zip",
            "perfil_comparecimento_abstencao_2024": CDN + "perfil_comparecimento_abstencao/perfil_comparecimento_abstencao_2024.zip",
            "lista_eleicoes_suplementares_2024": "https://cdn.tse.jus.br/estatistica/sead/eleicoes/eleicoes2024/listaelesuplem/lista_eleicoes_suplementares_2024.zip"}
ARQUIVOS |= {f"{t}_{ano}": f"{CDN}{t}/{t}_{ano}.zip" for ano in ANOS for t in ("detalhe_votacao_munzona", "votacao_partido_munzona", "detalhe_votacao_secao")}
ESPECIAIS = {"2605459": "Fernando de Noronha", "5300108": "Brasília", "5101837": "Boa Esperança do Norte"}
D = {"aptos": "QT_APTOS", "aptos_sem_secao": "QT_ELEITORES_SECOES_NAO_INSTALADAS", "comparecimento": "QT_COMPARECIMENTO", "abstencoes": "QT_ABSTENCOES", "votos": "QT_VOTOS",
     "votos_validos": "QT_TOTAL_VOTOS_VALIDOS", "votos_nominais": "QT_VOTOS_NOMINAIS_VALIDOS", "votos_legenda": "QT_TOTAL_VOTOS_LEG_VALIDOS", "votos_brancos": "QT_VOTOS_BRANCOS",
     "votos_nulos": "QT_TOTAL_VOTOS_NULOS", "votos_anulados": "QT_TOTAL_VOTOS_ANULADOS", "votos_sub_judice": "QT_TOTAL_VOTOS_ANUL_SUBJUD",
     "votos_em_separado": "QT_VOTOS_ANULADOS_APU_SEP"}
OUTRAS = ["QT_VOTOS_CONCORRENTES", "QT_VOTOS_NOMINAIS_ANULADOS", "QT_VOTOS_LEGENDA_ANULADOS", "QT_VOTOS_NOMINAIS_ANUL_SUBJUD", "QT_VOTOS_LEGENDA_ANUL_SUBJUD"]
CHAVE = ["CD_TIPO_ELEICAO", "CD_ELEICAO", "NR_TURNO", "CD_CARGO", "SG_UF", "CD_MUNICIPIO"]
CARGOS = {1: "presidente", 3: "governador", 5: "senador", 6: "deputado_federal", 7: "deputado_estadual", 8: "deputado_distrital", 11: "prefeito", 13: "vereador"}
# (ano, turno, cargo, lugar): os números de outra publicação do TSE. `partidos`: votos válidos por número de partido. Sem lugar, é o Brasil com o exterior.
OFICIAL = [
    {"fonte": "Historico_Totalizacao_Presidente_BR_1T_2022.csv, última linha", "ano": 2022, "turno": 1, "cargo": 1, "aptos": 156454011, "comparecimento": 123682372,
     "votos_validos": 118229719, "partidos": {13: 57259504, 12: 3599287, 14: 81129}},
    {"fonte": "Historico_Totalizacao_Presidente_BR_2T_2022.csv, última linha", "ano": 2022, "turno": 2, "cargo": 1, "aptos": 156454011, "comparecimento": 124252796,
     "votos_validos": 118552353, "votos_brancos": 1769678, "partidos": {13: 60345999, 22: 58206354}},
    {"fonte": "619_AC_RIO-BRANCO_2024_T1.pdf, de 25/11/2024", "ano": 2024, "turno": 1, "cargo": 11, "municipio": "1200401", "aptos": 271518, "comparecimento": 205664,
     "abstencoes": 65854, "votos_validos": 198095, "votos_brancos": 2782, "votos_nulos": 4787, "votos_anulados": 0, "votos_sub_judice": 0},
    {"fonte": "619_AC_RIO-BRANCO_2024_T1.pdf, de 25/11/2024", "ano": 2024, "turno": 1, "cargo": 13, "municipio": "1200401", "aptos": 271518, "comparecimento": 205664,
     "abstencoes": 65854, "votos_validos": 197727, "votos_nominais": 191631, "votos_legenda": 6096, "votos_brancos": 4137, "votos_nulos": 3714, "votos_anulados": 86,
     "votos_sub_judice": 0},
    {"fonte": "6257_BR_BRASIL_2026_T1_PRESIDENTE.pdf, de 07/10/2026", "ano": 2026, "turno": 1, "cargo": 1, "aptos": 158745502, "aptos_sem_secao": 423, "comparecimento": 125275835,
     "abstencoes": 33469244, "votos_validos": 119300788, "votos_brancos": 2300798, "votos_nulos": 3674249, "votos_anulados": 0, "votos_sub_judice": 0,
     "partidos": {22: 56104503, 13: 53879538, 70: 3448569, 14: 2675887, 55: 2605148, 30: 326488, 80: 122911, 16: 43103, 27: 40043, 21: 22693, 35: 16881, 29: 15024}},
    {"fonte": "6258_BR_BRASIL_2026_T2_PRESIDENTE.pdf, de 25/10/2026", "ano": 2026, "turno": 2, "cargo": 1, "aptos": 158745502, "aptos_sem_secao": 423, "comparecimento": 128236074,
     "abstencoes": 30509005, "votos_validos": 124082273, "votos_brancos": 1430496, "votos_nulos": 2723305, "votos_anulados": 0, "votos_sub_judice": 0},
    {"fonte": "6259_DF_DISTRITO-FEDERAL_2026_T1.pdf, de 15/10/2026", "ano": 2026, "turno": 1, "cargo": 3, "municipio": "5300108", "aptos": 2243988, "comparecimento": 1817921,
     "abstencoes": 426067, "votos": 1817921, "votos_validos": 1651394, "votos_brancos": 74774, "votos_nulos": 89910, "votos_anulados": 0, "votos_sub_judice": 1843},
    {"fonte": "6259_DF_DISTRITO-FEDERAL_2026_T1.pdf, de 15/10/2026", "ano": 2026, "turno": 1, "cargo": 5, "municipio": "5300108", "aptos": 2243988, "comparecimento": 1817921,
     "votos": 3635842, "votos_validos": 3226319, "votos_brancos": 200921, "votos_nulos": 204364, "votos_anulados": 0, "votos_sub_judice": 4238},
]


class Fonte:
    """Pedidos com cópia local: o corpo como veio e, ao lado, URL, status, bytes, data e SHA-256."""

    def __init__(self, trabalho: Path):
        self.trabalho, self.fichas = trabalho, {}
        trabalho.mkdir(parents=True, exist_ok=True)

    def __call__(self, nome: str, url: str) -> bytes:
        arquivo, ficha = self.trabalho / nome, self.trabalho / (nome + ".meta.json")
        if not ficha.exists():
            r = rede.pedir(url, tempo=300, descomprimir=False)
            if r.status != 200:
                raise SystemExit(f"HTTP {r.status} em {url}")
            arquivo.write_bytes(r.corpo)
            ficha.write_text(json.dumps({"url": url, "bytes": len(r.corpo), "segundos": round(r.segundos, 2), "last_modified": r.cabecalho("Last-Modified"),
                                         "sha256": rede.sha256(r.corpo)}), encoding="utf-8")
            print(nome, len(r.corpo), round(r.segundos, 1), flush=True)
        self.fichas[nome] = json.loads(ficha.read_text(encoding="utf-8"))
        return arquivo.read_bytes()


def membro(corpo: bytes, fim: str) -> tuple[zipfile.ZipFile, zipfile.ZipInfo]:
    z = zipfile.ZipFile(io.BytesIO(corpo))
    achados = [m for m in z.infolist() if m.filename.endswith(fim)]
    if len(achados) != 1:
        raise SystemExit(f"esperava um {fim}, achei {len(achados)}")
    return z, achados[0]


def linhas(corpo: bytes, fim: str) -> list[dict]:
    z, m = membro(corpo, fim)
    with z.open(m) as a:
        return list(csv.DictReader(io.TextIOWrapper(a, "latin-1", newline=""), delimiter=";"))


def somar(corpo: bytes, fim: str, por: list[str], valores: list[str]) -> tuple[dict[tuple, dict[str, int]], int]:
    """({chave: {coluna: soma}}, linhas lidas), só com as colunas pedidas, em fluxo."""
    z, m = membro(corpo, fim)
    tipos, partes, total = {c: pa.int64() for c in valores} | {c: pa.string() if c == "SG_UF" else pa.int64() for c in por}, [], 0
    with z.open(m) as a:
        for lote in pc.open_csv(a, read_options=pc.ReadOptions(encoding="latin-1"), parse_options=pc.ParseOptions(delimiter=";"),
                                convert_options=pc.ConvertOptions(include_columns=por + valores, column_types=tipos)):
            total += lote.num_rows
            partes.append(pa.Table.from_batches([lote]).group_by(por).aggregate([(v, "sum") for v in valores]))
    junto = pa.concat_tables(partes).group_by(por).aggregate([(f"{v}_sum", "sum") for v in valores]).to_pylist()
    return {tuple(l[c] for c in por): {v: l[f"{v}_sum_sum"] for v in valores} for l in junto}, total


def normalizar(nome: str) -> str:
    return re.sub("[^A-Z0-9]", "", unicodedata.normalize("NFKD", nome.upper()).encode("ascii", "ignore").decode())


# --- Medidas ------------------------------------------------------------------------------------------------------


def corresponder(tabela: list[dict], dtb: dict[str, dict], detalhes: dict[int, list[dict]]) -> tuple[dict, dict[int, str]]:
    """A tabela oficial contra a DTB, e contra o que se acharia só com UF e nome."""
    por_nome = collections.defaultdict(list)
    for codigo, m in dtb.items():
        por_nome[m["uf"], normalizar(m["nome"])].append(codigo)
    oficial = {l["CD_MUNICIPIO_TSE"]: l["CD_MUNICIPIO_IBGE"] for l in tabela}
    so_nome = {l["CD_MUNICIPIO_TSE"]: por_nome.get((l["SG_UF"], normalizar(l["NM_MUNICIPIO_TSE"])), []) for l in tabela}
    excecoes = [{"ibge": l["CD_MUNICIPIO_IBGE"], "tse": l["CD_MUNICIPIO_TSE"], "uf": l["SG_UF"], "nome_tse": l["NM_MUNICIPIO_TSE"], "nome_ibge": dtb[l["CD_MUNICIPIO_IBGE"]]["nome"]}
                for l in tabela if so_nome[l["CD_MUNICIPIO_TSE"]] != [l["CD_MUNICIPIO_IBGE"]]]
    nomes, nos_arquivos = {l["CD_MUNICIPIO_TSE"]: l["NM_MUNICIPIO_TSE"] for l in tabela}, {}
    for ano, detalhe in detalhes.items():
        vistos = {(l["CD_MUNICIPIO"].zfill(5), l["SG_UF"], l["NM_MUNICIPIO"]) for l in detalhe}
        brasil = {v for v in vistos if v[1] != "ZZ"}
        nos_arquivos[str(ano)] = {
            "codigos_no_brasil": len({v[0] for v in brasil}), "codigos_fora_da_tabela": sorted({v[0] for v in brasil} - set(oficial)),
            "da_tabela_sem_linha": sorted(oficial[c] for c in set(oficial) - {v[0] for v in brasil}),
            "uf_diferente_da_dtb": sum(dtb[oficial[c]]["uf"] != uf for c, uf, _ in brasil if c in oficial),
            "nome_diferente_do_da_tabela": sorted(f"{nome} ({uf}): {nomes[c]}" for c, uf, nome in brasil if normalizar(nome) != normalizar(nomes[c])),
            "nome_que_nao_acha_a_dtb": sum(por_nome.get((uf, normalizar(nome))) != [oficial[c]] for c, uf, nome in brasil),
            "codigos_no_exterior": len({v[0] for v in vistos if v[1] == "ZZ"}), "do_exterior_na_tabela": sum(v[0] in oficial for v in vistos if v[1] == "ZZ")}
    medida = {"municipios_na_dtb": len(dtb), "linhas_na_tabela": len(tabela), "codigos_tse_distintos": len(oficial), "codigos_ibge_distintos": len(set(oficial.values())),
              "ibge_fora_da_dtb": sorted(set(oficial.values()) - set(dtb)), "da_dtb_fora_da_tabela": sorted(set(dtb) - set(oficial.values())),
              "uf_diferente_da_dtb": sum(dtb[l["CD_MUNICIPIO_IBGE"]]["uf"] != l["SG_UF"] for l in tabela), "nomes_repetidos_na_mesma_uf": sum(len(v) > 1 for v in por_nome.values()),
              "so_com_uf_e_nome": {"iguais_a_tabela": len(tabela) - len(excecoes), "sem_municipio": sum(not v for v in so_nome.values()),
                                   "municipio_errado": sum(bool(v) and v != [oficial[c]] for c, v in so_nome.items())},
              "nomes_diferentes": sorted(excecoes, key=lambda e: e["ibge"]),
              "casos_especiais": {nome: next(t for t, i in oficial.items() if i == codigo) for codigo, nome in ESPECIAIS.items()}, "nos_arquivos_de_resultado": nos_arquivos}
    return medida, {int(t): i for t, i in oficial.items()}


def nacional_e_estaduais(corpo: bytes) -> dict:
    """O arquivo _BRASIL contra todos os outros .csv do mesmo .zip, linha a linha."""
    z = zipfile.ZipFile(io.BytesIO(corpo))
    nacional, outros, nomes = collections.Counter(), collections.Counter(), []
    for m in z.infolist():
        if m.filename.endswith(".csv"):
            with z.open(m) as a:
                a.readline()
                (nacional if m.filename.endswith("_BRASIL.csv") else outros).update(hash(l) for l in a)
            nomes.append(m.filename.rsplit("_", 1)[-1][:-4])
    return {"csv_no_zip": len(nomes), "tem_br": "BR" in nomes, "linhas_no_nacional": sum(nacional.values()), "linhas_nos_outros": sum(outros.values()),
            "mesmas_linhas": nacional == outros, "linhas_repetidas_no_nacional": sum(n > 1 for n in nacional.values())}


def contas(detalhe: list[dict]) -> dict:
    """Em quantas linhas cada conta não fecha. As três últimas parecem valer, e não valem sempre."""
    q = lambda l, c: int(l[D.get(c, c)])  # noqa: E731
    regras = {
        "aptos = comparecimento + abstenções + eleitores de seções não instaladas": lambda l: q(l, "aptos") == q(l, "comparecimento") + q(l, "abstencoes") + q(l, "aptos_sem_secao"),
        "votos = concorrentes + em separado + brancos + nulos": lambda l: q(l, "votos") == q(l, "QT_VOTOS_CONCORRENTES") + q(l, "votos_em_separado") + q(l, "votos_brancos") + q(l, "votos_nulos"),
        "concorrentes = válidos + anulados + sub judice": lambda l: q(l, "QT_VOTOS_CONCORRENTES") == q(l, "votos_validos") + q(l, "votos_anulados") + q(l, "votos_sub_judice"),
        "válidos = nominais + legenda": lambda l: q(l, "votos_validos") == q(l, "votos_nominais") + q(l, "votos_legenda"),
        "aptos = comparecimento + abstenções": lambda l: q(l, "aptos") == q(l, "comparecimento") + q(l, "abstencoes"),
        "votos = comparecimento": lambda l: q(l, "votos") == q(l, "comparecimento"),
        "anulados e sub judice = nominais + legenda de cada um": lambda l: q(l, "votos_anulados") == q(l, "QT_VOTOS_NOMINAIS_ANULADOS") + q(l, "QT_VOTOS_LEGENDA_ANULADOS")
        and q(l, "votos_sub_judice") == q(l, "QT_VOTOS_NOMINAIS_ANUL_SUBJUD") + q(l, "QT_VOTOS_LEGENDA_ANUL_SUBJUD"),
    }
    falhas = {nome: collections.Counter(f"{CARGOS[int(l['CD_CARGO'])]}{', no exterior' if l['SG_UF'] == 'ZZ' else ''}" for l in detalhe if not fecha(l)) for nome, fecha in regras.items()}
    return {nome: {"nao_fecham": sum(f.values()), "onde": dict(sorted(f.items()))} for nome, f in falhas.items()}


def eleicoes(detalhe: list[dict]) -> dict:
    ordinarias, suplementares = {}, collections.defaultdict(set)
    for l in detalhe:
        if l["CD_TIPO_ELEICAO"] == "2":
            e = ordinarias.setdefault((int(l["NR_TURNO"]), int(l["CD_CARGO"])), {"eleicao": l["CD_ELEICAO"], "data": l["DT_ELEICAO"], "zonas": 0, "lugares": set(), "ufs": set(), "somas": collections.Counter()})
            e["zonas"] += 1
            e["lugares"].add(l["CD_MUNICIPIO"])
            e["ufs"].add(l["SG_UF"])
            e["somas"].update({m: int(l[c]) for m, c in D.items()})
        else:
            suplementares[l["CD_ELEICAO"], l["CD_CARGO"]].add(l["CD_MUNICIPIO"])
    return {"tipos": dict(collections.Counter(l["NM_TIPO_ELEICAO"] for l in detalhe)), "voto_em_transito": dict(collections.Counter(l["ST_VOTO_EM_TRANSITO"] for l in detalhe)),
            "sinais_no_lugar_de_numero": sum(v in ("-1", "-3") or v.startswith("#N") for l in detalhe for v in l.values()),
            "ultima_totalizacao": max("-".join(reversed(l["DT_ULTIMA_TOTALIZACAO"].split("/"))) for l in detalhe),
            "zonas_totalizadas_no_mes_em_que_o_arquivo_foi_gerado": sum(l["DT_ULTIMA_TOTALIZACAO"][3:] == l["DT_GERACAO"][3:] for l in detalhe),
            "ordinarias": [{"turno": t, "cargo": CARGOS[c], "eleicao": e["eleicao"], "data": e["data"], "zonas": e["zonas"], "lugares": len(e["lugares"]), "ufs": len(e["ufs"]),
                            "com_o_exterior": dict(e["somas"])} for (t, c), e in sorted(ordinarias.items())],
            "suplementares": {"eleicoes": len(suplementares), "municipios": len(set().union(*suplementares.values())) if suplementares else 0}}


def na_tabela(falta: dict) -> bool:
    """Só eleição ordinária e município brasileiro entram nos Parquets."""
    return not falta["suplementar"] and not falta["municipio"].startswith("ZZ")


def partido_contra_detalhe(ano: int, corpo: bytes, detalhe: list[dict], codigos: dict[int, str]) -> dict:
    """Zona a zona, os votos válidos por partido contra os do detalhe, e os partidos do ano."""
    usar = ["QT_VOTOS_NOMINAIS_VALIDOS", "QT_TOTAL_VOTOS_LEG_VALIDOS"]
    todas = usar + ["QT_VOTOS_LEGENDA_VALIDOS", "QT_VOTOS_NOM_CONVR_LEG_VALIDOS", "QT_VOTOS_LEGENDA_ANUL_SUBJUD", "QT_VOTOS_NOMINAIS_ANUL_SUBJUD", "QT_VOTOS_LEGENDA_ANULADOS", "QT_VOTOS_NOMINAIS_ANULADOS"]
    z, m = membro(corpo, "_BRASIL.csv")
    somas, chaves, siglas, total = collections.defaultdict(collections.Counter), collections.Counter(), collections.defaultdict(set), 0
    with z.open(m) as a:
        for l in csv.DictReader(io.TextIOWrapper(a, "latin-1", newline=""), delimiter=";"):
            chave = (l["CD_ELEICAO"], l["CD_CARGO"], int(l["CD_MUNICIPIO"]), l["NR_ZONA"])
            for c in todas:
                somas[chave][c] += int(l[c])
            chaves[chave + (l["NR_PARTIDO"],)] += 1
            total += 1
            if l["CD_TIPO_ELEICAO"] == "2":
                siglas[int(l["NR_PARTIDO"])].add(l["SG_PARTIDO"])
    menos, mais, concorrentes, convertidos = [], [], 0, 0
    for l in detalhe:
        chave = (l["CD_ELEICAO"], l["CD_CARGO"], int(l["CD_MUNICIPIO"]), l["NR_ZONA"])
        s = somas[chave]
        diferencas = [int(l[c]) - s[c] for c in usar]
        if any(d > 0 for d in diferencas):
            menos.append({"municipio": codigos[chave[2]], "turno": int(l["NR_TURNO"]), "cargo": CARGOS[int(chave[1])], "zona": int(chave[3]), "suplementar": l["CD_TIPO_ELEICAO"] != "2", "validos_no_detalhe": int(l["QT_TOTAL_VOTOS_VALIDOS"]),
                          "validos_por_partido": sum(s[c] for c in usar)})
        if any(d < 0 for d in diferencas):
            mais.append(chave)
        concorrentes += int(l["QT_VOTOS_CONCORRENTES"]) != sum(s[c] for c in todas if c != "QT_TOTAL_VOTOS_LEG_VALIDOS")
        convertidos += s["QT_VOTOS_NOM_CONVR_LEG_VALIDOS"]
    menos.sort(key=lambda x: (x["municipio"], x["turno"], x["cargo"], x["zona"]))
    return {"linhas": total, "zona_e_partido_em_mais_de_uma_linha": sum(n > 1 for n in chaves.values()), "votos_nominais_convertidos_em_legenda": convertidos,
            "zonas_com_validos_a_menos": len(menos), "municipios_com_validos_a_menos": len({x["municipio"] for x in menos if na_tabela(x)}), "zonas_com_validos_a_mais": len(mais),
            "zonas_em_que_o_total_de_concorrentes_difere": concorrentes, "a_menos": menos, "siglas": {str(n): sorted(s) for n, s in sorted(siglas.items())}}


def candidatos_2024(corpo: bytes, detalhe: list[dict], a_menos: list[dict], codigos: dict[int, str]) -> dict:
    """Os votos nominais que faltam por partido faltam também por candidato? Só chaves e quantidades: nenhuma coluna de pessoa é lida."""
    por = ["CD_ELEICAO", "CD_CARGO", "CD_MUNICIPIO", "NR_ZONA"]
    somas, total = somar(corpo, "_BRASIL.csv", por, ["QT_VOTOS_NOMINAIS", "QT_VOTOS_NOMINAIS_VALIDOS"])
    faltam = {(x["municipio"], x["turno"], x["cargo"], x["zona"]) for x in a_menos}
    diferentes = {(codigos[int(l["CD_MUNICIPIO"])], int(l["NR_TURNO"]), CARGOS[int(l["CD_CARGO"])], int(l["NR_ZONA"])) for l in detalhe
                  if somas.get(tuple(int(l[c]) for c in por), {}).get("QT_VOTOS_NOMINAIS_VALIDOS", 0) != int(l["QT_VOTOS_NOMINAIS_VALIDOS"])}
    return {"linhas": total, "zonas_com_nominais_validos_diferentes_do_detalhe": len(diferentes), "sao_as_mesmas_que_faltam_por_partido": diferentes == faltam}


def secoes_contra_detalhe(corpo: bytes, detalhe: list[dict]) -> dict:
    """O arquivo por seção, somado por eleição, cargo e município, contra o de detalhe."""
    votos = ["QT_VOTOS_NOMINAIS", "QT_VOTOS_LEGENDA", "QT_VOTOS_BRANCOS", "QT_VOTOS_NULOS", "QT_VOTOS_ANULADOS_APU_SEP"]
    secoes, total = somar(corpo, "_BRASIL.csv", CHAVE, ["QT_APTOS", "QT_COMPARECIMENTO", "QT_ABSTENCOES", *votos])
    zonas = collections.defaultdict(collections.Counter)
    for l in detalhe:
        zonas[tuple(l[c] if c == "SG_UF" else int(l[c]) for c in CHAVE)].update({c: int(l[c]) for c in ("QT_APTOS", "QT_COMPARECIMENTO", "QT_ABSTENCOES", "QT_VOTOS_BRANCOS", "QT_VOTOS")})
    comuns = secoes.keys() & zonas.keys()
    diferentes = {c: sum(secoes[k][c] != zonas[k][c] for k in comuns) for c in ("QT_APTOS", "QT_COMPARECIMENTO", "QT_ABSTENCOES", "QT_VOTOS_BRANCOS")}
    diferentes["QT_VOTOS"] = sum(sum(secoes[k][c] for c in votos) != zonas[k]["QT_VOTOS"] for k in comuns)
    return {"linhas_por_secao": total, "eleicao_cargo_e_municipio_comparados": len(comuns), "diferentes": diferentes,
            "so_no_arquivo_por_secao": [dict(zip(CHAVE, k)) for k in sorted(secoes.keys() - zonas.keys())], "so_no_detalhe": len(zonas.keys() - secoes.keys())}


def perfil_contra_detalhe(corpo: bytes, detalhe: list[dict]) -> dict:
    """O conjunto por perfil do eleitor, somado por turno e município, contra o detalhe de prefeito."""
    colunas = {"QT_APTOS": "QT_APTOS", "QT_COMPARECIMENTO": "QT_COMPARECIMENTO", "QT_ABSTENCAO": "QT_ABSTENCOES"}
    perfil, total = somar(corpo, "_BRASIL.csv", ["NR_TURNO", "CD_MUNICIPIO"], list(colunas))
    zonas = collections.defaultdict(collections.Counter)
    for l in detalhe:
        if (l["CD_TIPO_ELEICAO"], l["CD_CARGO"]) == ("2", "11"):
            zonas[int(l["NR_TURNO"]), int(l["CD_MUNICIPIO"])].update({p: int(l[d]) for p, d in colunas.items()})
    return {"linhas": total, "turno_e_municipio_comparados": len(perfil), "mesmos_municipios": perfil.keys() == zonas.keys(),
            "diferentes": {c: sum(perfil[k][c] != zonas[k][c] for k in perfil) for c in colunas},
            "maior_diferenca": {c: max(abs(perfil[k][c] - zonas[k][c]) for k in perfil) for c in colunas},
            "aptos": {str(t): sum(v["QT_APTOS"] for k, v in perfil.items() if k[0] == t) for t in (1, 2)}}


def contra_oficiais(detalhes: dict[int, list[dict]], por_partido: dict, codigos: dict[int, str]) -> list[dict]:
    saida = []
    for o in OFICIAL:
        lugar, somas = o.get("municipio"), collections.Counter()
        for l in detalhes[o["ano"]]:
            if (l["CD_TIPO_ELEICAO"], int(l["NR_TURNO"]), int(l["CD_CARGO"])) == ("2", o["turno"], o["cargo"]) and lugar in (None, codigos.get(int(l["CD_MUNICIPIO"]))):
                somas.update({m: int(l[c]) for m, c in D.items()})
        publicado = {m: o[m] for m in D if m in o}
        item = {"fonte": o["fonte"], "ano": o["ano"], "turno": o["turno"], "cargo": CARGOS[o["cargo"]], "municipio": lugar, "publicado": publicado,
                "iguais": sum(somas[m] == v for m, v in publicado.items()), "diferentes": {m: somas[m] for m, v in publicado.items() if somas[m] != v}}
        if "partidos" in o:
            achados = {p: por_partido[o["ano"]].get((o["turno"], o["cargo"], p), 0) for p in o["partidos"]}
            item["partidos"] = {"conferidos": len(achados), "iguais": sum(achados[p] == v for p, v in o["partidos"].items())}
        saida.append(item)
    return saida


def conferir_parquet(pasta: Path, ano: int, detalhe: list[dict], corpo_partidos: bytes, a_menos: list[dict], codigos: dict[int, str]) -> dict:
    """Cada número dos Parquets contra uma soma feita aqui, e as linhas que sobram ou faltam."""
    somas = collections.defaultdict(collections.Counter)
    for l in detalhe:
        if l["CD_TIPO_ELEICAO"] == "2" and l["SG_UF"] != "ZZ":
            somas[codigos[int(l["CD_MUNICIPIO"])], int(l["NR_TURNO"]), CARGOS[int(l["CD_CARGO"])]].update({m: int(l[c]) for m, c in D.items()})
    publicadas = [l for l in pq.read_table(pasta / "votacao.parquet").to_pylist() if l["ano"] == ano]
    chaves = {(l["codigo"], l["turno"], l["cargo"]) for l in publicadas}
    contagem = collections.Counter("iguais" if l[m] == somas[l["codigo"], l["turno"], l["cargo"]][m] else "diferentes" for l in publicadas for m in D)
    incompletos = {(x["municipio"], x["turno"], x["cargo"]) for x in a_menos if na_tabela(x)}
    marcados = {(l["codigo"], l["turno"], l["cargo"]) for l in publicadas if not l["partidos_completos"]}
    usar = ["QT_VOTOS_NOMINAIS_VALIDOS", "QT_TOTAL_VOTOS_LEG_VALIDOS"]
    esperado, _ = somar(corpo_partidos, "_BRASIL.csv", [*CHAVE, "NR_PARTIDO"], usar)
    esperado = {(codigos[k[5]], k[2], CARGOS[k[3]], k[6]): (v[usar[0]], v[usar[1]]) for k, v in esperado.items() if k[0] == 2 and k[4] != "ZZ"}
    esperado = {k: v for k, v in esperado.items() if k[:3] not in incompletos}
    por_partido = pq.read_table(pasta / f"partidos_{ano}.parquet").to_pylist()
    achado = {(l["codigo"], l["turno"], l["cargo"], l["partido"]): (l["votos_nominais"], l["votos_legenda"]) for l in por_partido}
    return {"votacao": {"linhas": len(publicadas), "linhas_unicas": len(chaves) == len(publicadas), "mesmas_chaves": chaves == set(somas), "valores_iguais": contagem["iguais"],
                        "valores_diferentes": contagem["diferentes"], "marca_de_partidos_incompletos_certa": marcados == incompletos},
            "partidos": {"linhas": len(por_partido), "linhas_unicas": len(achado) == len(por_partido), "mesmas_chaves": achado.keys() == esperado.keys(), "valores_iguais": 2 * sum(achado[k] == esperado.get(k) for k in achado),
                         "linhas_diferentes": sum(achado[k] != esperado.get(k) for k in achado)}}


# --- Tudo ---------------------------------------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--municipios", type=Path, required=True)
    parser.add_argument("--trabalho", type=Path, required=True)
    parser.add_argument("--saida", type=Path, required=True)
    parser.add_argument("--parquet", type=Path, help="pasta de `python -m pipeline.tse coletar`, para conferir valor a valor")
    args = parser.parse_args()
    dtb = {m["codigo"]: m for m in json.loads(args.municipios.read_text(encoding="utf-8"))["municipios"]}
    fonte, resultado = Fonte(args.trabalho), {"medido_em": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "conjuntos": {}}
    for conjunto in CONJUNTOS:
        r = json.loads(fonte(f"{conjunto}.json", API + conjunto))["result"]
        aviso = re.search(r"o quantitativo de [\d.]+ registros[^.]*?aptos\..*?total de [\d.]+ eleitoras e eleitores", " ".join((r.get("notes") or "").split()))
        resultado["conjuntos"][conjunto] = {"licenca": r["license_id"], "licenca_nome": r["license_title"], "licenca_url": r.get("license_url"), "metadado_de": r["metadata_modified"],
                                            "aviso_sobre_aptos": aviso and aviso[0]}
    corpo = lambda nome: fonte(f"{nome}.zip", ARQUIVOS[nome])  # noqa: E731
    for nome in ARQUIVOS:
        corpo(nome)
    detalhes = {ano: linhas(corpo(f"detalhe_votacao_munzona_{ano}"), "_BRASIL.csv") for ano in ANOS}
    tabela = linhas(corpo("municipio_tse_ibge"), "municipio_tse_ibge.csv")
    resultado["correspondencia"], codigos = corresponder(tabela, dtb, detalhes)
    for l in (l for d in detalhes.values() for l in d if l["SG_UF"] == "ZZ"):
        codigos.setdefault(int(l["CD_MUNICIPIO"]), f"ZZ{l['CD_MUNICIPIO']}")
    print("correspondência", flush=True)

    resultado["anos"], por_partido = {}, {}
    for ano in ANOS:
        detalhe, partidos = detalhes[ano], corpo(f"votacao_partido_munzona_{ano}")
        por_partido[ano] = {k[1:]: v["QT_VOTOS_NOMINAIS_VALIDOS"] for k, v in somar(partidos, "_BRASIL.csv", ["CD_TIPO_ELEICAO", "NR_TURNO", "CD_CARGO", "NR_PARTIDO"],
                                                                                 ["QT_VOTOS_NOMINAIS_VALIDOS"])[0].items() if k[0] == 2}
        item = resultado["anos"][str(ano)] = {
            "nacional_contra_os_outros_csv": {"detalhe": nacional_e_estaduais(corpo(f"detalhe_votacao_munzona_{ano}")), "partidos": nacional_e_estaduais(partidos)},
            "eleicoes": eleicoes(detalhe), "contas": {"linhas": len(detalhe)} | contas(detalhe), "por_partido": partido_contra_detalhe(ano, partidos, detalhe, codigos),
            "por_secao": secoes_contra_detalhe(corpo(f"detalhe_votacao_secao_{ano}"), detalhe)}
        aptos = collections.defaultdict(collections.Counter)
        for l in detalhe:
            if l["CD_TIPO_ELEICAO"] == "2" and l["NR_TURNO"] == "1" and l["SG_UF"] != "ZZ":
                aptos[l["CD_MUNICIPIO"]][int(l["CD_CARGO"])] += int(l["QT_APTOS"])
        if ano == 2024:
            item["por_candidato"] = candidatos_2024(corpo("votacao_candidato_munzona_2024"), detalhe, item["por_partido"]["a_menos"], codigos)
            lista = {(l["CD_ELEICAO"], l["CD_CARGO"], int(l["CD_MUNICIPIO"])) for l in linhas(corpo("lista_eleicoes_suplementares_2024"), "_2024.csv")}
            no_arquivo = {(l["CD_ELEICAO"], l["CD_CARGO"], int(l["CD_MUNICIPIO"])) for l in detalhe if l["CD_TIPO_ELEICAO"] == "1"}
            item["suplementares_contra_a_lista_oficial"] = {"na_lista": len(lista), "no_arquivo": len(no_arquivo), "so_na_lista": len(lista - no_arquivo), "so_no_arquivo": len(no_arquivo - lista)}
            item["comparecimento_e_abstencao"] = perfil_contra_detalhe(corpo("perfil_comparecimento_abstencao_2024"), detalhe)
            segundo = {l["CD_MUNICIPIO"] for l in detalhe if l["CD_TIPO_ELEICAO"] == "2" and l["NR_TURNO"] == "2"}
            item["segundo_turno_para_prefeito"] = {"municipios": len(segundo), "menor_numero_de_aptos": min(aptos[m][11] for m in segundo),
                                                   "municipios_com_mais_de_200_mil_aptos": sum(a[11] > 200_000 for a in aptos.values())}
        else:
            item["aptos_para_presidente_contra_governador"] = {"municipios_com_mais": sum(a[1] > a[3] for a in aptos.values()), "municipios_com_menos": sum(a[1] < a[3] for a in aptos.values()),
                                                               "eleitores_a_mais": sum(a[1] - a[3] for a in aptos.values())}
        if args.parquet:
            item["parquet"] = conferir_parquet(args.parquet, ano, detalhe, partidos, item["por_partido"]["a_menos"], codigos)
        print(ano, "medido", flush=True)
    resultado["contra_outras_publicacoes"] = contra_oficiais(detalhes, por_partido, codigos)
    siglas = {ano: resultado["anos"][str(ano)]["por_partido"]["siglas"] for ano in ANOS}
    resultado["numeros_de_partido_que_mudam_de_sigla"] = {n: {str(ano): siglas[ano][n][0] for ano in ANOS if n in siglas[ano]} for n in sorted(set().union(*siglas.values()), key=int)
                                                          if len({siglas[ano][n][0] for ano in ANOS if n in siglas[ano]}) > 1}
    if args.parquet:
        resultado["tamanhos"] = {p.name: {"bytes": p.stat().st_size, "gzip_9": len(gzip.compress(p.read_bytes(), 9, mtime=0))} for p in sorted(args.parquet.glob("*.parquet"))}
    resultado["arquivos"] = {nome: ficha for nome, ficha in fonte.fichas.items() if nome.endswith(".zip")}
    args.saida.write_text(json.dumps(resultado, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print("gravado", args.saida, args.saida.stat().st_size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
