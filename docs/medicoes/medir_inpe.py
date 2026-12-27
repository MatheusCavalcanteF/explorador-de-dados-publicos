"""F9: o que o INPE publica de desmatamento e de fogo por município, antes do contrato.

Responde, para as três frentes:
- PRODES: se existe número já somado por município, com código do IBGE, em que recortes e períodos; se a soma dos municípios é a da UF; quanto
  a Amazônia Legal se sobrepõe aos biomas; quanto a taxa anual difere do incremento; e se os totais são os das notas técnicas do INPE;
- DETER: o que as camadas públicas trazem, se têm código do IBGE, quantos alertas se repetem e quanto a área deles difere da do PRODES;
- focos: o que há nos arquivos anuais; se o do satélite de referência é o AQUA_M-T; quanto cresce a soma de todos os satélites; se os totais por
  UF e mês são os da página de estatísticas; e que nomes de município não são os da lista do IBGE, com o código que o próprio INPE lhes dá.
E que licença cada programa declara, na página em que declara.

Os números das notas técnicas foram lidos das páginas e dos PDFs do INPE e estão em NOTAS, NOTA_MUNICIPIOS e NOTA_UFS, abaixo.

Com --parquet, confere também cada valor dos arquivos que pipeline/inpe.py gravou. Fora isso, não usa nada dele.

Uso, da raiz do repositório, só com requirements.txt. O que já está em PASTA não é pedido de novo; sem nada nela, são cerca de 1,1 GB.
PASTA não pode ir para o git:
    python docs/medicoes/medir_inpe.py --municipios build/coleta/ibge.json --trabalho PASTA \\
        --saida docs/medicoes/resultados/inpe.json --parquet build/inpe
"""
import argparse
import collections
import csv
import html
import io
import json
import re
import sys
import unicodedata
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.csv as pcsv
import pyarrow.parquet as pq
import yaml

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))
from pipeline import rede  # noqa: E402

TB = "https://terrabrasilis.dpi.inpe.br/"
PRODES = TB + "app/prodes/dashboard/deforestation/files/"
CSV = "https://dataserver-coids.inpe.br/queimadas/queimadas/focos/csv/"
ESTATISTICAS = "https://data.inpe.br/queimadas/estatisticas/"
RECORTES = {"amazon": "amazonia_floresta", "amazon_nf": "amazonia_nao_floresta", "caatinga": "caatinga", "cerrado": "cerrado", "mata_atlantica": "mata_atlantica",
            "pampa": "pampa", "pantanal": "pantanal", "legal_amazon": None}
PRELIMINARES = {("amazonia_floresta", 2026)}
ANOS, ANOS_TODOS, MESES_COM_CODIGO = range(2003, 2026), (2003, 2012, 2024, 2025), ("202601", "202603", "202608", "202609", "202610")
# Anos em que outros satélites viram os municípios em que o de referência nunca viu foco: provam que eles estão na malha do INPE.
ANOS_DA_MALHA = (*ANOS_TODOS, 2014, 2019, 2023)
LICENCAS = {"prodes_e_deter": TB + "citacoes-e-licenca-de-uso/", "focos": TB + "queimadas/portal/pages/secao_informacoes/faq/index.html"}
DETER = {
    "amazonia": ("deter-amz", "deter_amz", "gid,classname,view_date,areauckm,uc,areamunkm,municipality,mun_geocod,uf"),
    "cerrado": ("deter-cerrado-nb", "deter_cerrado", "gid,classname,view_date,areauckm,uc,areamunkm,municipality,uf")}
DESMATAMENTO = {"DESMATAMENTO_CR", "DESMATAMENTO_VEG", "MINERACAO"}
# Títulos das notas técnicas em https://data.inpe.br/biomasbr/notas-tecnicas-documentos/, lidos em 26/12/2026. Em km².
NOTAS = {"amazonia_nao_floresta": {2024: 554.04, 2025: 454.08}, "caatinga": {2023: 3169.61, 2024: 3484.37, 2025: 2289.54}, "cerrado": {2024: 8174.17, 2025: 7235.27, 2026: 5516.69},
         "mata_atlantica": {2023: 765.17, 2024: 475.18, 2025: 402.37}, "pampa": {2023: 654.58, 2024: 523.14, 2025: 305.45}, "pantanal": {2024: 842.44, 2025: 291.21}}
# Taxa anual da Amazônia Legal: consolidada em 2024 e 2025, estimada em 2026.
TAXAS = {2024: 6518, 2025: 5731, 2026: 3335}
# Tabela 1 da nota do Pantanal de 2025, e a da Mata Atlântica de 2024. No PDF do Pantanal, as linhas da coluna de área estão fora de
# ordem, e por isso só se confere o conjunto dos valores; os dois do texto têm município.
NOTA_MUNICIPIOS = {"valores": [166.01, 38.00, 16.15, 14.94, 12.66, 12.44, 8.55, 7.03, 6.84, 4.25, 1.72, 1.47, 0.78, 0.36, 0.02], "com_nome": {"5003207": 166.01, "5006903": 38.00}}
NOTA_UFS = {"AL": 4.99, "BA": 108.12, "ES": 8.74, "GO": 0.72, "MS": 7.08, "MG": 240.01, "PB": 1.58, "PR": 15.60, "PE": 12.42, "RJ": 7.04, "RN": 0.62, "RS": 19.57, "SC": 36.56, "SP": 7.54,
            "SE": 4.59}


def norm(nome: str) -> str:
    return re.sub("[^A-Z0-9]", "", unicodedata.normalize("NFKD", nome.upper()).encode("ascii", "ignore").decode("ascii"))


class Origem:
    """Os arquivos da fonte, guardados em PASTA, com tamanho, data e SHA-256."""

    def __init__(self, pasta: Path):
        self.pasta, self.fontes = pasta, {}
        pasta.mkdir(parents=True, exist_ok=True)

    def baixar(self, url: str, nome: str) -> bytes:
        destino, ficha = self.pasta / nome, self.pasta / (nome + ".ficha.json")
        if not ficha.exists():
            r = rede.pedir(url, tempo=300, descomprimir=False)
            if r.status != 200:
                raise SystemExit(f"HTTP {r.status} em {url}")
            destino.write_bytes(r.corpo)
            ficha.write_text(json.dumps({"url": url, "bytes": len(r.corpo), "sha256": rede.sha256(r.corpo), "last_modified": r.cabecalho("Last-Modified"),
                                         "etag": r.cabecalho("ETag") is not None, "segundos": round(r.segundos, 1)}), encoding="utf-8")
            print(f"{nome}: {len(r.corpo)} bytes em {r.segundos:.1f} s", flush=True)
        self.fontes[nome] = json.loads(ficha.read_text(encoding="utf-8"))
        return destino.read_bytes()


# --- Licença ----------------------------------------------------------------------------------------------------


def licencas(o: Origem) -> dict:
    saida = {}
    for nome, url in LICENCAS.items():
        pagina = o.baixar(url, f"licenca_{nome}.html").decode("utf-8", "replace")
        texto = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<(script|style).*?</\1>", "", pagina, flags=re.S))))
        achado = re.search(r"O trabalho.{0,400}?CompartilhaIgual 4\.0 Internacional|Os dados produzidos e disponibilizados pelo Programa Queimadas.*?fins comerciais\.", texto)
        saida[nome] = {"pagina": url, "aponta_para": sorted(set(re.findall(r'href="(https?://creativecommons\.org/[^"]+)"', pagina))), "texto": achado[0] if achado else None}
    return saida


# --- PRODES -----------------------------------------------------------------------------------------------------


def ler_prodes(o: Origem, arquivo: str) -> tuple[dict, dict, dict]:
    """({gid: (código, nome, UF por extenso)}, {gid: UF por extenso}, {(início, fim): {lista: {gid: km²}}})."""
    lugares = {l["gid"]: l["loinames"] for l in json.loads(o.baixar(f"{PRODES}config/loinames/prodes_{arquivo}.json", f"lugares_{arquivo}.json"))["lois"]}
    dados = json.loads(o.baixar(f"{PRODES}data/prodes_{arquivo}.json", f"areas_{arquivo}.json"))
    assert dados["clazz"] == "deforestation"
    areas = {}
    for p in dados["periods"]:
        listas = areas[p["startDate"]["year"], p["endDate"]["year"]] = collections.defaultdict(dict)
        for f in p["features"]:
            assert f["loiname"] not in listas[f["loi"]] and [a["type"] for a in f["areas"]] == [1]
            listas[f["loi"]][f["loiname"]] = f["areas"][0]["area"]
    return {l["gid"]: (str(l["codibge"]), *(l["loiname"].rpartition("_")[::2])) for l in lugares[2]}, {l["gid"]: l["loiname"] for l in lugares[1]}, areas


def uf_diferente(mun: dict, M: dict, com_uf: bool) -> int:
    """Municípios cuja UF, no fim do nome do lugar, não é a da DTB. Nome sem a UF conta como diferente. Com
    `com_uf` falso, não há o que comparar: é o caso da Amazônia Legal, que não a escreve em nenhum nome."""
    return sum(not n or uf != M[c]["uf_nome"] for c, n, uf in mun.values()) if com_uf else 0


def maior_diferenca(nota: dict[str, float], arquivo: dict[str, float]) -> float:
    """A maior diferença entre a nota e o arquivo. UF que só está em um dos dois difere pelo valor inteiro."""
    return max(abs(nota.get(u, 0.0) - arquivo.get(u, 0.0)) for u in {*nota, *arquivo})


def prodes(o: Origem, M: dict) -> tuple[dict, dict]:
    data = json.loads(o.baixar(PRODES + "last_update_date.json", "last_update_date.json"))["last_date"]
    recortes, valores, codigos_de = {}, {}, {}
    for arquivo, nome in RECORTES.items():
        mun, ufs, areas = ler_prodes(o, arquivo)
        codigos = codigos_de[nome] = {c for c, _, _ in mun.values()}
        anos, pior = {}, 0.0
        for (inicio, fim), listas in sorted(areas.items(), key=lambda par: par[0][1]):
            por_uf = collections.Counter()
            for gid, km2 in listas[2].items():
                por_uf[M[mun[gid][0]]["uf_nome"]] += km2
            diferenca = max(abs(por_uf[ufs[g]] - listas[1].get(g, 0)) for g in ufs)
            anos[str(fim)] = {"desde": inicio, "total_km2": round(sum(listas[1].values()), 3), "soma_dos_municipios_km2": round(sum(listas[2].values()), 3),
                              "maior_diferenca_numa_uf_km2": round(diferenca, 4), "municipios_com_area": len(listas[2])}
            if inicio != 1500:
                pior = max(pior, diferenca)
                valores |= {(mun[g][0], nome, fim): (fim - inicio, listas[2].get(g, 0.0)) for g in mun}
        recortes[nome or "amazonia_legal"] = {
            "arquivo": f"prodes_{arquivo}.json", "municipios": len(mun), "codigos_fora_da_dtb": sorted(codigos - set(M)), "codigos_repetidos": len(mun) - len(codigos),
            "uf_diferente_da_dtb": uf_diferente(mun, M, com_uf=nome is not None), "ufs": len(ufs),
            "periodos_de_mais_de_um_ano": [f"{i} a {f}" for i, f in sorted(areas, key=lambda p: p[1]) if i != 1500 and f - i > 1],
            "maior_diferenca_numa_uf_depois_do_mapa_inicial_km2": round(pior, 4), "anos": anos}
    total = {n: {int(a): v["total_km2"] for a, v in r["anos"].items()} for n, r in recortes.items()}
    por_municipio = collections.Counter(c for n, cs in codigos_de.items() if n and n != "amazonia_nao_floresta" for c in cs)
    uniao = set(por_municipio)

    # A taxa da Amazônia Legal só existe por UF. Ela e o incremento são contas diferentes.
    _, ufs_legal, legal = ler_prodes(o, "legal_amazon")
    taxas = {p["endDate"]["year"]: {ufs_legal[f["loiname"]]: f["areas"][0]["area"] for f in p["features"]} for p in json.loads(o.baixar(PRODES + "rates2026.json", "rates2026.json"))["periods"]}
    comparada = {str(a): {"taxa_km2": sum(taxas[a].values()), "incremento_km2": total["amazonia_legal"][a], "taxa_na_nota_tecnica_km2": TAXAS.get(a)} for a in range(2008, 2027)}

    notas = {n: {str(a): {"nota_km2": v, "arquivo_km2": total[n][a], "diferenca_km2": round(total[n][a] - v, 3)} for a, v in anos.items()} for n, anos in NOTAS.items()}
    pantanal = {c: round(v, 2) for (c, n, a), (_, v) in valores.items() if n == "pantanal" and a == 2025 and v}
    so_nota, so_arquivo = (sorted(NOTA_MUNICIPIOS["valores"], reverse=True), sorted(pantanal.values(), reverse=True))
    mata, ufs_mata, areas_mata = ler_prodes(o, "mata_atlantica")
    mata_2024 = {ufs_mata[g]: v for g, v in areas_mata[2023, 2024][1].items()}
    sigla = {m["uf_nome"]: m["uf"] for m in M.values()}
    return {
        "atualizado_em": data, "recortes": recortes,
        "cobertura": {"municipios_em_algum_bioma": len(uniao), "em_nenhum": {c: M[c]["nome"] for c in sorted(set(M) - uniao)}, "em_quantos_biomas": dict(sorted(collections.Counter(por_municipio.values()).items())),
                      "da_amazonia_legal_fora_de_amazonia_cerrado_e_pantanal": len(codigos_de[None] - codigos_de["amazonia_floresta"] - codigos_de["cerrado"] - codigos_de["pantanal"])},
        "amazonia_legal_taxa_contra_incremento": comparada, "notas_tecnicas": notas,
        "nota_do_pantanal_2025": {"municipios_na_nota": len(so_nota), "no_arquivo": len(so_arquivo), "maior_diferenca_km2": round(max(abs(a - b) for a, b in zip(so_nota, so_arquivo)), 2),
                                  "conferidos_pelo_nome": {c: pantanal[c] == v for c, v in NOTA_MUNICIPIOS["com_nome"].items()}},
        "nota_da_mata_atlantica_2024": {"ufs_na_nota": len(NOTA_UFS), "maior_diferenca_km2": round(maior_diferenca(NOTA_UFS, {sigla[u]: v for u, v in mata_2024.items()}), 3)},
        "camada_de_poligonos": poligonos(o, total)}, valores


def poligonos(o: Origem, total: dict) -> dict:
    """A camada de polígonos do Pantanal, somada por ano, contra o arquivo do painel. Ela não tem município."""
    # O servidor responde erro quando se pede só parte das colunas desta camada: ela vem inteira, com a geometria, que não é usada.
    csv.field_size_limit(1 << 28)
    soma, quantos, colunas = collections.Counter(), 0, []
    for l in csv.DictReader(io.StringIO(o.baixar(wfs("prodes-pantanal-nb", "yearly_deforestation"), "poligonos_pantanal.csv").decode("utf-8"))):
        soma[int(float(l["year"]))] += float(l["area_km"])
        quantos, colunas = quantos + 1, list(l)
    comuns = sorted(set(soma) & set(total["pantanal"]))
    return {"camada": "prodes-pantanal-nb:yearly_deforestation", "poligonos": quantos, "colunas": colunas, "anos_comparados": len(comuns),
            "maior_diferenca_km2": round(max(abs(soma[a] - total["pantanal"][a]) for a in comuns), 3),
            "maior_diferenca_pct": round(max(abs(soma[a] / total["pantanal"][a] - 1) for a in comuns) * 100, 2)}


# --- DETER ------------------------------------------------------------------------------------------------------


def wfs(espaco: str, camada: str, colunas: str | None = None) -> str:
    return f"{TB}geoserver/{espaco}/ows?service=WFS&version=2.0.0&request=GetFeature&typeNames={espaco}:{camada}&outputFormat=csv" + (f"&propertyName={colunas}" if colunas else "")


def deter(o: Origem, M: dict, medido: dict) -> dict:
    nomes, saida = {(m["uf"], norm(m["nome"])) for m in M.values()}, {}
    for bioma, (espaco, camada, colunas) in DETER.items():
        linhas = list(csv.DictReader(io.StringIO(o.baixar(wfs(espaco, camada, colunas), f"deter_{bioma}.csv").decode("utf-8"))))
        tem_codigo, por_ano, gids = "mun_geocod" in linhas[0], collections.Counter(), collections.Counter(l["gid"] for l in linhas)
        for l in linhas:
            if l["classname"] in DESMATAMENTO:
                por_ano[int(l["view_date"][:4]) + (l["view_date"][5:7] >= "08")] += float(l["areamunkm"] or 0)
        incremento = medido["recortes"]["amazonia_floresta" if bioma == "amazonia" else "cerrado"]["anos"]
        dias = sorted(l["view_date"] for l in linhas)
        segundos = o.fontes[f"deter_{bioma}.csv"]["segundos"]
        saida[bioma] = {
            "camada": f"{espaco}:{camada}", "linhas": len(linhas), "de": dias[0], "ate": dias[-1], "tem_codigo_do_ibge": tem_codigo, "segundos_do_pedido": segundos,
            "codigos_fora_da_dtb": len({l["mun_geocod"] for l in linhas} - set(M)) if tem_codigo else None,
            "nomes_fora_da_dtb": sorted({f"{l['municipality']}, {l['uf']}" for l in linhas if (l["uf"], norm(l["municipality"])) not in nomes}),
            "alertas_em_mais_de_uma_linha": sum(n > 1 for n in gids.values()), "classes": dict(collections.Counter(l["classname"] for l in linhas).most_common()),
            "alerta_de_desmatamento_contra_prodes_km2": {str(a): {"deter": round(v, 1), "prodes": incremento[str(a)]["total_km2"]} for a, v in sorted(por_ano.items())
                                                         if str(a) in incremento and incremento[str(a)]["desde"] == a - 1}}
    return saida


# --- Focos ------------------------------------------------------------------------------------------------------


def abrir(zip_: bytes, colunas: list[str]):
    z = zipfile.ZipFile(io.BytesIO(zip_))
    (membro,) = z.infolist()
    with z.open(membro) as f:
        cabecalho = f.readline().decode("utf-8").strip().split(",")
    return membro, cabecalho, pcsv.open_csv(z.open(membro), read_options=pcsv.ReadOptions(block_size=1 << 24),
                                            convert_options=pcsv.ConvertOptions(include_columns=colunas, column_types=dict.fromkeys(colunas, "string")))


def chaves(lote) -> list[tuple]:
    return list(zip(*(lote[c].to_pylist() for c in ("data_pas", "estado", "municipio"))))


def focos(o: Origem, M: dict) -> tuple[dict, dict]:
    listagem = o.baixar(CSV + "anual/Brasil_sat_ref/", "focos_listagem.html").decode("utf-8")
    config = yaml.safe_load(o.baixar(ESTATISTICAS + "config-sa/satelite.yaml", "satelite.yaml"))
    oficiais = {p: json.loads(o.baixar(f"{ESTATISTICAS}media/estatistica/{p}/paises/brasil.json", f"estatisticas_{p}.json")) for p in ("aqua_m-t", "noaa-20")}
    oficial, por_ano = collections.Counter(), {p: collections.Counter() for p in oficiais}
    for pasta, j in oficiais.items():
        for r in j["historico_mensal"]:
            por_ano[pasta][r["ano"]] += r["total_focos"]
            if pasta == "aqua_m-t":
                for mes, n in r["meses"].items():
                    oficial[r["ano"], int(mes), norm(r["estado"]["nome_estado"])] += n or 0

    # O código que o próprio INPE dá a cada nome, nos arquivos mensais.
    do_inpe = collections.defaultdict(set)
    colunas = ["estado", "municipio", "municipio_id"]
    for mes in MESES_COM_CODIGO:
        t = pcsv.read_csv(io.BytesIO(o.baixar(f"{CSV}mensal/Brasil/focos_mensal_br_{mes}.csv", f"mensal_{mes}.csv")),
                          convert_options=pcsv.ConvertOptions(include_columns=colunas, column_types=dict.fromkeys(colunas, "string")))
        for g in t.group_by(colunas).aggregate([]).to_pylist():
            do_inpe[norm(g["estado"]), norm(g["municipio"])].add(g["municipio_id"])

    sigla, codigos = {norm(m["uf_nome"]): m["uf"] for m in M.values()}, {(m["uf"], norm(m["nome"])): c for c, m in M.items()}
    valores, nomes, trocados, anos, cabecalhos = {}, {}, set(), {}, set()
    for ano in ANOS:
        membro, cabecalho, lotes = abrir(o.baixar(f"{CSV}anual/Brasil_sat_ref/focos_br_ref_{ano}.zip", f"ref_{ano}.zip"), ["foco_id", "data_pas", "estado", "municipio"])
        cabecalhos.add(tuple(cabecalho))
        ids, uf_mes, linhas = set(), collections.Counter(), collections.Counter()
        for lote in lotes:
            ids.update(lote["foco_id"].to_pylist())
            linhas.update(chaves(lote))
        for (quando, estado, municipio), n in linhas.items():
            assert quando[:4] == str(ano)
            mes, chave = int(quando[5:7]), (norm(estado), norm(municipio))
            uf_mes[ano, mes, chave[0]] += n
            codigo = codigos.get((sigla[chave[0]], chave[1]))
            if codigo is None:
                (codigo,) = do_inpe[chave]
                nomes.setdefault(codigo, {"inpe": municipio, "ibge": M[codigo]["nome"], "uf": M[codigo]["uf"], "focos": 0})["focos"] += n
            elif do_inpe.get(chave, {codigo}) != {codigo}:
                trocados.add(codigo)
            valores[codigo, ano, mes] = valores.get((codigo, ano, mes), 0) + n
        total = sum(linhas.values())
        anos[str(ano)] = {"focos": total, "oficial": por_ano["aqua_m-t"][ano], "ufs_e_meses_diferentes": sum(uf_mes[k] != oficial[k] for k in set(uf_mes) | {k for k in oficial if k[0] == ano}),
                          "id_repetido": total - len(ids), "municipios_com_foco": len({c for c, a, _ in valores if a == ano}), "bytes_aberto": membro.file_size}
        if ano in ANOS_TODOS:
            anos[str(ano)]["todos_os_satelites"] = todos(o, ano, linhas, total)

    com_foco = {c for c, _, _ in valores}
    sem_foco = {(norm(M[c]["uf_nome"]), norm(M[c]["nome"])): c for c in set(M) - com_foco}
    na_malha = set()
    for ano in ANOS_DA_MALHA:
        t = pa.Table.from_batches(list(abrir(o.baixar(todos_sats(ano), f"todos_{ano}.zip"), ["estado", "municipio"])[2]))
        na_malha |= {sem_foco.get((norm(g["estado"]), norm(g["municipio"]))) for g in t.group_by(["estado", "municipio"]).aggregate([]).to_pylist()} - {None}
    return {
        "arquivos_na_listagem": sorted(set(re.findall(r'href="(focos_br_ref_\d{4}\.zip)"', listagem))), "colunas_do_arquivo_anual": [list(c) for c in cabecalhos],
        "satelite_de_referencia": {"pasta_em_uso": config["pasta_do_satelite"], "faixas": oficiais["aqua_m-t"]["meta"]["faixas_de_satelite"], "troca_preparada": config["troca_de_satelite"],
                                   "noaa_20": oficiais["noaa-20"]["meta"]["faixas_de_satelite"],
                                   "focos_por_ano_nos_dois": {str(a): {"aqua_m-t": por_ano["aqua_m-t"][a], "noaa-20": por_ano["noaa-20"][a]} for a in range(2019, 2026)}},
        "anos": anos,
        "correspondencia": {"municipios_com_foco_em_algum_ano": len(com_foco), "sem_nenhum": {c: M[c]["nome"] for c in sorted(set(M) - com_foco)}, "desses_vistos_por_outro_satelite": len(na_malha), "nunca_vistos": sorted(set(M) - com_foco - na_malha),
                            "nomes_com_codigo_do_inpe": len(do_inpe),
                            "nome_igual_ao_da_dtb_com_outro_codigo_no_inpe": sorted(trocados), "nomes_diferentes": dict(sorted(nomes.items()))}}, valores


def todos_sats(ano: int) -> str:
    return f"{CSV}anual/Brasil_todos_sats/focos_br_todos-sats_{ano}.zip"


def todos(o: Origem, ano: int, referencia: collections.Counter, total: int) -> dict:
    """Quantos focos cada satélite tem no arquivo de todos, e se as linhas do AQUA_M-T são as do arquivo de referência."""
    satelites, aqua = collections.Counter(), collections.Counter()
    _, _, lotes = abrir(o.baixar(todos_sats(ano), f"todos_{ano}.zip"), ["data_pas", "satelite", "estado", "municipio"])
    for lote in lotes:
        nomes = lote["satelite"].to_pylist()
        satelites.update(nomes)
        aqua.update(c for c, s in zip(chaves(lote), nomes) if s == "AQUA_M-T")
    return {"focos": sum(satelites.values()), "vezes_o_de_referencia": round(sum(satelites.values()) / total, 1), "aqua_m-t_igual_ao_arquivo_de_referencia": aqua == referencia,
            "satelites": dict(satelites.most_common())}


# --- Parquets ---------------------------------------------------------------------------------------------------


def conferir_parquets(pasta: Path, M: dict, do_prodes: dict, dos_focos: dict, fora_da_malha: list[str]) -> dict:
    """`diferentes` conta valor errado, linha que falta, sobra ou se repete e, nos focos, nulo em município que está na malha do INPE ou número em
    um que não está."""
    esperado = {(c, r, a): v for (c, r, a), v in do_prodes.items() if r and (r, a) not in PRELIMINARES}
    lido = pq.read_table(pasta / "prodes.parquet")
    linhas = {(l["codigo"], l["recorte"], l["ano"]): (l["anos_no_periodo"], l["incremento_km2"]) for l in lido.to_pylist()}
    diferentes = sum(k not in linhas or linhas[k][0] != n or abs(linhas[k][1] - v) > 1e-6 for k, (n, v) in esperado.items()) + len(set(linhas) - set(esperado)) + lido.num_rows - len(linhas)
    focos_ = pq.read_table(pasta / "focos_satelite_referencia.parquet")
    chaves_ = collections.Counter(zip(focos_["codigo"].to_pylist(), focos_["ano"].to_pylist()))
    esperadas = {(c, a) for c in M for a in ANOS}
    erros, nulos = len(set(chaves_) ^ esperadas) + focos_.num_rows - len(chaves_), 0
    for l in focos_.to_pylist():
        erros += (l["focos_ano"] is None) != (l["codigo"] in fora_da_malha)
        meses = [l[f"focos_{m:02d}"] for m in range(1, 13)]
        if l["focos_ano"] is None:
            nulos += 1
            erros += any(m is not None for m in meses) or any((l["codigo"], l["ano"], m) in dos_focos for m in range(1, 13))
        else:
            erros += meses != [dos_focos.get((l["codigo"], l["ano"], m), 0) for m in range(1, 13)] or sum(meses) != l["focos_ano"]
    return {"prodes": {"linhas": lido.num_rows, "repetidas": lido.num_rows - len(linhas), "diferentes": diferentes, "bytes": (pasta / "prodes.parquet").stat().st_size},
            "focos": {"linhas": focos_.num_rows, "esperadas": len(esperadas), "nulas": nulos, "diferentes": erros, "soma": sum(v or 0 for v in focos_["focos_ano"].to_pylist()),
                      "soma_da_origem": sum(dos_focos.values()), "bytes": (pasta / "focos_satelite_referencia.parquet").stat().st_size}}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--municipios", type=Path, required=True)
    p.add_argument("--trabalho", type=Path, required=True)
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--parquet", type=Path)
    args = p.parse_args()
    M, o = {m["codigo"]: m for m in json.loads(args.municipios.read_text(encoding="utf-8"))["municipios"]}, Origem(args.trabalho)
    saida = {"medido_em": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "municipios_da_dtb": len(M), "licencas": licencas(o)}
    saida["prodes"], do_prodes = prodes(o, M)
    saida["deter"] = deter(o, M, saida["prodes"])
    saida["focos"], dos_focos = focos(o, M)
    if args.parquet:
        saida["parquets"] = conferir_parquets(args.parquet, M, do_prodes, dos_focos, saida["focos"]["correspondencia"]["nunca_vistos"])
    saida["fontes"] = dict(sorted(o.fontes.items()))
    args.saida.write_text(json.dumps(saida, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(saida.get("parquets", {}), ensure_ascii=False))


if __name__ == "__main__":
    main()
