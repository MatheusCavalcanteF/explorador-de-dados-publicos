"""F11: o que o SINESP VDE (Ministério da Justiça e Segurança Pública) publica de fato por município, antes do contrato.

Responde: que planilhas anuais existem, com que tamanho, data e licença; quais eventos têm município e quais só têm UF; o que é vítima,
o que é ocorrência e o que é peso; se UF e nome bastam para achar o código do IBGE, e quais nomes são exceção; o que significa a linha
sem município, a linha repetida e a célula em branco; se os totais por UF são os do Mapa da Segurança Pública e os da PRF; e quanto a
supressão com k=5 esconde em cada evento, por ano, por mês, por sexo e em cinco anos somados, com os dois motores de dedução.

As planilhas já são agregadas por município e mês, sem registro de pessoa, mas quase toda contagem de vítimas é de 1 a 4. O resultado não
traz número de município, e contagem de 1 a 4 de UF ou do país sai como null. Na comparação com o Mapa e com a PRF, se alguma UF difere de
1 a 4, só isso é dito: com o número de UFs iguais ao lado, os totais do país entregariam a diferença. Esses totais não são alvo da regra: o
ministério e a PRF os publicam.

A leitura é própria, por expressão regular no XML, e não a de pipeline/xlsx.py. A supressão e os dois motores são os do pipeline
(supressao.py, deducao.py e deducao_lp.py), pela montagem de educacao.py.

Uso, da raiz do repositório, com requirements-sih.txt e a lista de municípios da coleta do IBGE. O que já está em PASTA não é pedido de
novo; sem nada nela, são 298 MB:
    python docs/medicoes/scripts/medir_sinesp.py --municipios build/coleta/ibge.json --trabalho PASTA \\
        --saida docs/medicoes/resultados/sinesp.json [--conferir build/sinesp]
"""
import argparse
import hashlib
import html
import json
import multiprocessing
import re
import sys
import time
import unicodedata
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

RAIZ = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(RAIZ))
from pipeline import educacao, rede  # noqa: E402

K = 5
CRITERIO = {"valor_oculto_pct_max": 5, "celulas_ocultas_pct_max": 50}
ANOS, JANELA, ANTERIOR = range(2015, 2027), (2021, 2025), (2016, 2020)
BASE = "https://www.gov.br/mj/pt-br/assuntos/sua-seguranca/seguranca-publica/estatistica"
PAGINA = BASE + "/dados-nacionais-1/base-de-dados-e-notas-metodologicas-dos-gestores-estaduais-sinesp-vde-2022-e-2023"
PLANILHA = BASE + "/download/dnsp-base-de-dados/bancovde-{ano}.xlsx/@@download/file"
# 99 não é categoria de nenhum recorte: os meses vão de 1 a 12.
SEM_MUNICIPIO, SEM_CATEGORIA = "NÃO INFORMADO", 99
SEXO = ("feminino", "masculino", "nao_informado")
COLUNAS = ["uf", "municipio", "evento", "data_referencia", "agente", "arma", "faixa_etaria", *SEXO, "total_vitima", "total", "total_peso", "abrangencia"]
ESTADUAL, PRF = "Estadual", "Polícia Rodoviária Federal"
MANDADO, TRANSITO = "Mandado de prisão cumprido", "Morte no trânsito ou em decorrência dele (exceto homicídio doloso)"
# Nome no SINESP que difere do da DTB depois de tirar acento, espaço e pontuação. Foram achados por exclusão e lidos um a um.
NOMES = {("MG", "BARÃO DE MONTE ALTO"): "3105509", ("MT", "SANTO ANTÔNIO DO LEVERGER"): "5107800", ("RN", "ARÊS"): "2401206", ("RN", "AÇU"): "2400208",
         ("RR", "SÃO LUIZ"): "1400605", ("SE", "GRACHO CARDOSO"): "2802601"}

# --- Totais oficiais, lidos dos PDFs e copiados ---
UFS = "AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO".split()
MAPA = {"publicacao": "Mapa da Segurança Pública 2026", "url": BASE + "/download/mapa-de-seguranca-publica-2026.pdf", "extracao": "2026-02-25"}
# {evento: {ano: (Brasil, uma contagem por UF, na ordem de UFS)}}. O traço é o do Mapa: a UF não informou.
DO_MAPA = {
    "Homicídio doloso": {
        2024: (35138, "157 1029 1055 217 4207 3178 211 815 903 1912 2766 421 855 1804 955 3209 584 1554 3240 636 418 111 1418 512 355 2377 239"),
        2025: (31448, "158 903 708 186 3662 2927 221 762 756 1814 2317 309 675 1656 900 2873 490 1183 3333 820 414 123 1037 429 288 2257 247")},
    "Tentativa de homicídio": {
        2024: (37359, "263 759 480 338 3150 1274 592 1323 1526 1432 3584 696 1525 1542 757 2067 663 985 4055 555 832 267 2130 1661 699 3784 420"),
        2025: (34199, "284 769 642 248 3266 1273 583 1274 1369 1625 2451 475 1242 1242 736 1763 620 613 3761 630 673 232 1906 1560 680 3843 439")},
    "Feminicídio": {
        2024: (1494, "8 21 29 2 110 41 22 41 54 69 169 35 47 52 26 76 40 109 104 19 15 7 73 51 10 251 13"),
        2025: (1548, "14 29 20 9 102 47 28 34 57 50 176 31 53 63 36 88 37 87 102 21 25 7 79 52 15 268 18")},
    "Tentativa de feminicídio": {
        2024: (3436, "52 68 98 54 250 75 104 60 175 107 248 - 171 215 36 154 85 113 - 68 58 27 236 211 68 638 65"),
        2025: (3813, "49 66 108 60 255 86 133 66 204 150 207 59 241 207 34 150 74 147 0 75 56 31 262 222 63 751 57")},
    "Lesão corporal seguida de morte": {
        2024: (770, "3 6 24 3 99 12 14 11 35 8 29 14 6 38 8 29 10 61 69 71 6 4 35 28 5 138 4"),
        2025: (644, "1 8 14 6 78 22 6 13 29 16 26 7 5 32 9 29 9 48 67 12 2 8 43 23 5 122 4")},
    "Roubo seguido de morte (latrocínio)": {
        2024: (967, "1 4 22 4 75 41 8 39 19 62 56 22 20 67 16 77 19 46 99 23 10 6 31 17 7 170 6"),
        2025: (797, "6 6 17 4 60 25 12 25 19 59 44 5 15 69 20 58 15 44 77 15 4 4 30 18 7 131 8")},
    "Suicídio": {
        2024: (16412, "93 179 130 67 816 767 283 372 762 320 2013 287 339 574 379 611 388 912 858 301 152 79 1516 981 157 2921 155"),
        2025: (16533, "101 193 226 75 819 771 289 359 835 379 1987 240 322 589 359 601 425 726 943 302 159 80 1448 968 178 2995 164")},
    TRANSITO: {
        2024: (26200, "137 457 261 98 1034 1790 242 982 905 998 2251 347 1001 1300 858 1760 240 1026 2255 542 361 51 1373 590 235 4471 635"),
        2025: (25030, "123 333 178 87 792 1851 276 1002 786 1117 2335 208 1045 1206 868 1748 240 761 2357 561 365 93 1262 483 212 4132 609")},
    MANDADO: {
        2024: (278192, "1528 3333 3748 1724 9291 7023 8108 5996 10024 2454 18231 4621 7983 6581 3829 8449 4289 42845 13885 3326 3231 942 8579 14347 1596 80066 2163"),
        2025: (294568, "1969 3689 4427 1605 12394 9339 8449 6746 10085 4858 16971 3991 8919 7046 4811 9339 4852 38787 11990 4077 4175 1357 10754 16335 1851 83434 2318")},
    "Mortes a esclarecer (sem indício de crime)": {
        2024: (13986, "111 652 0 7 687 453 0 280 383 191 0 798 403 165 88 365 0 11 2287 529 404 67 309 0 448 5047 301"),
        2025: (14343, "117 741 4 8 873 383 0 239 520 123 0 345 417 502 63 816 6 22 2924 607 468 95 1057 0 367 3283 363")}}
# Mortes em sinistros nas rodovias federais, no anuário da própria PRF: por ano, e por UF em 2025.
ANUARIO = {"publicacao": "Anuário Estatístico da PRF 2025", "url": "https://www.gov.br/prf/pt-br/acesso-a-informacao/dados-abertos/diest-arquivos/anuario-2025_final.html",
           "brasil": {2021: 5397, 2022: 5441, 2023: 5627, 2024: 6160, 2025: 6043},
           "ufs_2025": "29 96 26 14 583 171 47 161 308 281 765 150 243 224 142 336 168 593 330 111 102 28 327 434 51 221 102"}


def publicavel(n: int) -> int | None:
    """Contagem de 1 a k-1 não sai, nem com sinal."""
    return None if 1 <= abs(n) < K else int(n)


def normalizar(nome: str) -> str:
    return re.sub("[^A-Z0-9]", "", unicodedata.normalize("NFKD", nome.upper()).encode("ascii", "ignore").decode("ascii"))


# --- Origem e leitura ----------------------------------------------------------------------------------------------


def exigir_ufs(d: pd.DataFrame, onde: str) -> None:
    """Antes de agrupar: o agrupamento descartaria a linha com UF nula sem avisar."""
    if estranhas := set(d["uf"]) - set(UFS):
        raise SystemExit(f"{onde}: UF que não existe: {sorted(estranhas, key=str)}")


def baixar(trabalho: Path, ano: int) -> Path:
    destino = trabalho / f"bancovde-{ano}.xlsx"
    if not destino.exists():
        r = rede.pedir(PLANILHA.format(ano=ano), tempo=600, descomprimir=False)
        if r.status != 200 or r.cabecalho("Content-Length") != str(len(r.corpo)):
            raise SystemExit(f"{ano}: HTTP {r.status}, {len(r.corpo)} bytes de {r.cabecalho('Content-Length')}")
        destino.write_bytes(r.corpo)
    return destino


CELULA = re.compile(rb'<c r="([A-Z])\d+"[^>]*?(?:/>|>(?:<is><t[^>]*>(.*?)</t></is>|<v>(.*?)</v>)?</c>)', re.S)


def ler(caminho: Path) -> tuple[dict, pd.DataFrame]:
    """(ficha do arquivo, as linhas). Texto fica texto, número vira float, e célula ausente, nulo."""
    linhas, resto, textos = [], b"", {}
    with zipfile.ZipFile(caminho) as z:
        folhas = [m for m in z.infolist() if m.filename.startswith("xl/worksheets/")]
        nomes = re.findall(r'<sheet name="([^"]+)"', z.read("xl/workbook.xml").decode())
        gerada = re.search(r"<dcterms:created[^>]*>([^<]+)<", z.read("docProps/core.xml").decode())[1]
        with z.open(folhas[0]) as f:
            while bloco := f.read(1 << 24):
                *prontas, resto = (resto + bloco).split(b"</row>")
                for linha in prontas:
                    valores = [None] * len(COLUNAS)
                    for coluna, texto, numero in CELULA.findall(linha):
                        if texto:
                            if texto not in textos:
                                textos[texto] = html.unescape(texto.decode("utf-8"))
                            valores[coluna[0] - 65] = textos[texto]
                        elif numero:
                            valores[coluna[0] - 65] = float(numero)
                    linhas.append(valores)
    if linhas[0] != COLUNAS:
        raise SystemExit(f"{caminho.name}: o cabeçalho é {linhas[0]}")
    ficha = {"bytes": caminho.stat().st_size, "sha256": hashlib.sha256(caminho.read_bytes()).hexdigest(), "gerada_em": gerada, "abas": nomes,
             "bytes_da_folha": folhas[0].file_size, "linhas": len(linhas) - 1}
    return ficha, pd.DataFrame(linhas[1:], columns=COLUNAS)


def um_ano(tarefa: tuple[Path, int]) -> tuple[int, dict, list, pd.DataFrame]:
    """(ano, ficha, eventos do ano, {evento, abrangência, mês, UF, município: soma}), só dos eventos que têm município."""
    trabalho, ano = tarefa
    ficha, d = ler(baixar(trabalho, ano))
    exigir_ufs(d, str(ano))
    datas = {n: date(1899, 12, 30) + timedelta(int(n)) for n in d["data_referencia"].unique()}
    if any(x.year != ano or x.day != 1 for x in datas.values()):
        raise SystemExit(f"{ano}: data que não é o primeiro dia de um mês do ano")
    d["mes"] = d["data_referencia"].map({n: x.month for n, x in datas.items()})
    ficha |= {"ultimo_mes": int(d["mes"].max()), "ufs": d["uf"].nunique()}
    d["com_municipio"] = d["municipio"] != SEM_MUNICIPIO
    eventos = []
    for (evento, abrangencia), g in d.groupby(["evento", "abrangencia"]):
        eventos.append({"evento": evento, "abrangencia": abrangencia, "municipal": bool(g["com_municipio"].mean() > 0.5), "linhas": len(g),
                        "conta": [c for c in ("total_vitima", "total", "total_peso") if g[c].notna().any()],
                        "recortes": [c for c in ("agente", "arma", "faixa_etaria") if g[c].notna().any()]})
    municipais = {(e["evento"], e["abrangencia"]) for e in eventos if e["municipal"]}
    d = d[[p in municipais for p in zip(d["evento"], d["abrangencia"])]].copy()
    d["n"] = d["total_vitima"].fillna(d["total"])
    # Em vítimas, a origem escreve 0 no total e deixa os três sexos vazios. Em ocorrências, o próprio total vem vazio.
    d["branco"] = np.where(d["total_vitima"].notna(), d[list(SEXO)].isna().all(axis=1) & (d["total_vitima"] == 0), d["total"].isna())
    somas = d[list(SEXO)].fillna(0).sum(axis=1)
    completas = d["total_vitima"].notna() & d[list(SEXO)].notna().all(axis=1)
    ficha["contas"] = {"negativas_ou_quebradas": int(((d["n"] < 0) | (d["n"] % 1 != 0) & d["n"].notna()).sum()),
                       "sexo_completo_que_nao_soma_o_total": int((completas & (somas != d["n"])).sum()),
                       "sexo_passa_do_total": int((d["total_vitima"].notna() & (somas > d["n"])).sum())}
    juntas = d.groupby(["evento", "abrangencia", "mes", "uf", "municipio"], as_index=False).agg(
        n=("n", "sum"), com_numero=("n", "count"), feminino=("feminino", "sum"), masculino=("masculino", "sum"), branco=("branco", "all"), linhas=("n", "size"))
    # Sem nenhum número, a soma é nula, e não zero.
    juntas["n"] = juntas["n"].where(juntas.pop("com_numero") > 0)
    juntas.insert(0, "ano", ano)
    return ano, ficha, eventos, juntas


# --- Municípios ----------------------------------------------------------------------------------------------------


def associar(d: pd.DataFrame, municipios: dict[str, tuple[str, str]]) -> dict:
    """Põe `codigo` em `d` e diz como cada par (UF, nome) foi achado. A linha sem município vira a UF com 00000."""
    da_dtb = {}
    for codigo, (uf, nome) in municipios.items():
        da_dtb.setdefault((uf, normalizar(nome)), []).append(codigo)
    pares = {(uf, nome) for uf, nome in zip(d["uf"], d["municipio"]) if nome != SEM_MUNICIPIO}
    pelo_nome = {p: da_dtb[p[0], normalizar(p[1])] for p in pares if (p[0], normalizar(p[1])) in da_dtb}
    codigos = {p: c[0] for p, c in pelo_nome.items()} | {p: NOMES[p] for p in pares - pelo_nome.keys() if p in NOMES}
    da_uf = {uf: c[:2] + "00000" for c, (uf, _) in municipios.items()}
    d["codigo"] = [codigos.get((uf, nome), da_uf[uf] if nome == SEM_MUNICIPIO else None) for uf, nome in zip(d["uf"], d["municipio"])]
    por_ano = d[d["municipio"] != SEM_MUNICIPIO].groupby("ano")["codigo"].nunique()
    return {"na_dtb": len(municipios), "nomes_repetidos_na_mesma_uf_da_dtb": sum(len(c) > 1 for c in da_dtb.values()), "pares_na_origem": len(pares),
            "achados_pelo_nome": len(pelo_nome), "achados_por_excecao": len(codigos) - len(pelo_nome), "sem_codigo": sorted(map(list, pares - codigos.keys())),
            "dois_nomes_no_mesmo_codigo": len(codigos) - len(set(codigos.values())), "excecoes": [
                {"codigo": c, "uf": uf, "nome_sinesp": nome, "nome_ibge": municipios[c][1]} for (uf, nome), c in sorted(NOMES.items(), key=lambda x: x[1]) if (uf, nome) in codigos],
            "da_dtb_fora_da_origem": sorted(set(municipios) - set(codigos.values())), "por_ano": {str(a): int(n) for a, n in por_ano.items()}}


# --- O que cada evento municipal tem -------------------------------------------------------------------------------


def medir_evento(g: pd.DataFrame) -> dict:
    """Um evento, uma abrangência e um ano."""
    com = g[g["municipio"] != SEM_MUNICIPIO]
    ufs = com.groupby(["uf", "mes"]).agg(branco=("branco", "sum"), municipios=("codigo", "size"))
    inteiras = ufs[ufs["branco"] == ufs["municipios"]].groupby("uf").size()
    fora = com[com["uf"] != "DF"]
    anual = com.groupby("codigo").agg(n=("n", "sum"), branco=("branco", "sum"), meses=("mes", "nunique"))
    positivas = anual["n"][anual["n"] > 0]
    pequenas = positivas < K
    return {"brasil": publicavel(g["n"].sum()), "sem_municipio": publicavel(g["n"].sum() - com["n"].sum()), "municipios": len(anual), "ufs_sem_linha": sorted(set(UFS) - set(com["uf"])),
            "municipios_sem_algum_mes": int((anual["meses"] < g["mes"].max()).sum()), "linhas_repetidas_fora_do_df": int((fora["linhas"] > 1).sum()),
            "meses_da_uf_inteira_em_branco": {uf: int(n) for uf, n in inteiras.items()}, "municipios_com_mes_em_branco": int((anual["branco"] > 0).sum()),
            "municipios_com_o_ano_em_branco": int((anual["branco"] == anual["meses"]).sum()), "municipios_com_contagem": len(positivas),
            "pct_celulas_de_1_a_4": round(100 * float(pequenas.mean()), 1) if len(positivas) else None,
            "pct_valor_em_celulas_de_1_a_4": round(100 * float(positivas[pequenas].sum() / positivas.sum()), 1) if len(positivas) else None}


def comparar_uf(d: pd.DataFrame, evento: str, abrangencia: str, ano: int, brasil: int, ufs: str | None) -> dict:
    do_evento = d[(d["evento"] == evento) & (d["abrangencia"] == abrangencia) & (d["ano"] == ano)]
    exigir_ufs(do_evento, f"{evento}, {ano}")
    nossos = do_evento.groupby("uf")["n"].sum()
    sem_linha = sorted(set(UFS) - set(nossos.index))
    nossos = nossos.reindex(UFS, fill_value=0)
    saida = {"publicado": brasil, "planilha": int(nossos.sum())}
    if ufs is None:
        return saida
    deles = {uf: None if n == "-" else int(n) for uf, n in zip(UFS, ufs.split(), strict=True)}
    if sum(n or 0 for n in deles.values()) != brasil:
        raise SystemExit(f"{evento}, {ano}: as UFs copiadas não somam o Brasil")
    diferencas = {uf: int(nossos[uf]) - (n or 0) for uf, n in deles.items() if int(nossos[uf]) != (n or 0)}
    grandes = {uf: n for uf, n in diferencas.items() if abs(n) >= K}
    alguma_pequena = len(grandes) < len(diferencas)
    # Os totais do país menos as diferenças grandes dão a soma das pequenas. Sem o número de UFs, não se sabe se ela é a de uma só. Se só uma
    # UF sobra fora da lista das grandes e das sem linha, ela é a da pequena: a lista também não sai.
    if alguma_pequena and len(set(UFS) - set(grandes) - set(sem_linha)) <= 1:
        grandes = None
    return saida | {"ufs_iguais": None if alguma_pequena else len(UFS) - len(diferencas), "alguma_uf_com_diferenca_de_1_a_4": alguma_pequena, "diferencas_de_5_ou_mais": grandes,
                    "ufs_que_nao_informaram": [uf for uf, n in deles.items() if n is None], "ufs_sem_linha": sem_linha}


# --- Supressão -----------------------------------------------------------------------------------------------------


def montar(contagem: dict[tuple[str, int], int], com_categoria: bool):
    """O que quem lê sabe: o total de cada UF e do Brasil e, com recorte, o de cada categoria neles. A linha sem município é uma célula como
    as outras, porque o total da UF menos os municípios a entregaria. A categoria sem informação entra nas somas e nunca é publicada."""
    chaves = sorted(contagem)
    codigos = sorted({c for c, _ in chaves})
    ufs = sorted({c[:2] for c in codigos})
    onde, da_uf = {c: i for i, c in enumerate(codigos)}, {u: i for i, u in enumerate(ufs)}
    lugares = {"codigo": np.array([onde[c] for c, _ in chaves], np.int64), "uf": np.array([da_uf[c[:2]] for c, _ in chaves], np.int64)}
    valor, categoria = np.array([contagem[c] for c in chaves], np.int64), np.array([x for _, x in chaves], np.int64)
    if not com_categoria:
        return educacao.Vista(educacao.Cubo(lugares, valor), [("codigo",)], [("uf",), ()], K)
    cubo = educacao.Cubo(lugares | {"rede": categoria}, valor)
    nunca = {no: categoria[cubo.primeira[no]] == SEM_CATEGORIA for no in (("codigo", "rede"), ("uf", "rede"), ("rede",))}
    return educacao.Vista(cubo, [("codigo",), ("codigo", "rede")], [("uf", "rede"), ("uf",), ("rede",), ()], K, nunca=nunca)


def medir_supressao(contagem: dict[tuple[str, int], int], recorte: bool, motores: bool) -> dict:
    vista, inicio, rodou, erro = montar(contagem, recorte), time.monotonic(), None, None
    if motores:
        try:
            s = educacao.suprimir_ate_passar(vista, 20, True, "medição")
            rodou = {m: x["reveladas"] for m, x in s["motores"].items()} | {"rodadas_de_reforco": len(s["rodadas"]) - 1, "totais_que_teriam_de_sumir": s["margens_que_nao_podem_ser_publicadas"]}
        except educacao.ErroDeDeducao:
            erro = "os dois motores não chegam a zero em 20 rodadas de reforço"
    else:
        vista.oculta = educacao._suprimir(vista, {no: np.zeros(vista.cubo.valor[no].size, dtype=bool) for no in vista.conhecidos})
    no = vista.tabelas[-1]
    conta = ~vista.nunca[no]
    oculta, valor = vista.oculta[no] & conta, vista.cubo.valor[no]
    saida = {"celulas": int(conta.sum()), "ocultas": int(oculta.sum()), "pct_celulas_ocultas": round(100 * float(oculta.sum()) / int(conta.sum()), 2),
             "pct_valor_oculto": round(100 * float(valor[oculta].sum()) / int(valor.sum()), 3), "motores": rodou}
    motivos = [m for m, sim in ((erro, erro), ("valor oculto", saida["pct_valor_oculto"] > CRITERIO["valor_oculto_pct_max"]),
                                ("células ocultas", saida["pct_celulas_ocultas"] > CRITERIO["celulas_ocultas_pct_max"]),
                                ("total de UF ou do Brasil, que é público, teria de sumir", rodou and rodou["totais_que_teriam_de_sumir"])) if sim]
    return saida | {"passa": bool(rodou) and not motivos, "reprova_por": motivos, "segundos": round(time.monotonic() - inicio, 1)}


def tarefa_de_supressao(t: tuple) -> tuple:
    nome, contagem, recorte, motores = t
    return nome, medir_supressao(contagem, recorte, motores)


def contar(g: pd.DataFrame, categoria: str | None = None) -> dict[tuple[str, int], int]:
    """{(código, categoria): contagem}. No Distrito Federal, a linha sem município é de Brasília, o único que ele tem."""
    codigo = g["codigo"].replace("5300000", "5300108")
    if categoria is None:
        partes = {0: g["n"]}
    elif categoria == "mes":
        partes = {m: g["n"].where(g["mes"] == m, 0) for m in sorted(g["mes"].unique())}
    else:
        partes = {0: g["feminino"], 1: g["masculino"], SEM_CATEGORIA: g["n"] - g["feminino"] - g["masculino"]}
    return {(c, x): int(n) for x, serie in partes.items() for c, n in serie.groupby(codigo).sum().items() if n}


def candidatos(d: pd.DataFrame) -> list[tuple]:
    """Cada evento por ano, em cinco anos somados e, no último ano, por mês. O sexo, só em cinco anos e onde o total passaria. Por mês,
    os motores só rodam se a primeira passagem, que é o mínimo a esconder, já não passar do critério."""
    saida = []
    for (evento, abrangencia), g in d.groupby(["evento", "abrangencia"]):
        if abrangencia == "Polícia Federal":
            continue
        nome, janela = f"{evento} | {abrangencia}", g[g["ano"].between(*JANELA)]
        saida += [((nome, "por_ano", str(a)), contar(janela[janela["ano"] == a]), False, True) for a in range(JANELA[0], JANELA[1] + 1)]
        saida += [((nome, "cinco_anos", "-".join(map(str, j))), contar(g[g["ano"].between(*j)]), False, True) for j in (ANTERIOR, JANELA)]
        ultimo = contar(janela[janela["ano"] == JANELA[1]], "mes")
        minimo = medir_supressao(ultimo, True, False)
        saida.append(((nome, "por_mes", str(JANELA[1])), ultimo, True, not minimo["reprova_por"]))
        if evento != MANDADO:
            saida.append(((nome, "cinco_anos_por_sexo", "-".join(map(str, JANELA))), contar(janela, "sexo"), True, True))
    return saida


# --- O resultado do pipeline contra esta leitura -------------------------------------------------------------------


def conferir(pasta: Path, d: pd.DataFrame, colunas: dict[str, tuple[str, str]]) -> dict:
    """Cada célula à vista dos Parquets é igual à soma feita aqui, e nenhuma é de 1 a 4. Onde a origem não tem número em mês nenhum, a célula é
    nula, e não zero, e os meses sem dado são os contados aqui."""
    saida, janela = {}, d[d["ano"].between(*JANELA)]
    for arquivo, chave in (("vitimas.parquet", ["codigo"]), ("mandados.parquet", ["codigo", "ano"])):
        t = pq.read_table(pasta / arquivo).to_pandas()
        for coluna in (c for c in t.columns if c in colunas):
            evento, abrangencia = colunas[coluna]
            g = janela[(janela["evento"] == evento) & (janela["abrangencia"] == abrangencia)]
            g = g.assign(codigo=g["codigo"].replace("5300000", "5300108"))
            lugar = pd.MultiIndex.from_frame(t[chave]) if len(chave) > 1 else pd.Index(t["codigo"])
            certo = g.groupby(chave)["n"].sum(min_count=1).reindex(lugar).to_numpy(dtype=float)
            visiveis, nossos = t[t[coluna].notna()], certo[t[coluna].notna().to_numpy()]
            saida[coluna] = {"linhas": len(t), "chaves_unicas": not t.duplicated(chave).any(), "a_vista": len(visiveis), "iguais": int((nossos == visiveis[coluna].to_numpy()).sum()),
                             "de_1_a_4_a_vista": int(visiveis[coluna].between(1, K - 1).sum()), "nulas": int(t[coluna].isna().sum()),
                             "sem_dado_na_origem": int(np.isnan(certo).sum()), "sem_dado_e_nulas": int((np.isnan(certo) & t[coluna].isna().to_numpy()).sum())}
            if "meses_sem_dado" in t:
                meses = g[g["municipio"] != SEM_MUNICIPIO].groupby(chave)["branco"].sum().reindex(lugar).to_numpy()
                saida[coluna]["meses_sem_dado_iguais"] = int((meses == t["meses_sem_dado"].to_numpy()).sum())
    return saida


COLUNAS_DO_PIPELINE = {"homicidio_doloso": ("Homicídio doloso", ESTADUAL), "tentativa_homicidio": ("Tentativa de homicídio", ESTADUAL), "morte_transito": (TRANSITO, ESTADUAL),
                       "morte_transito_rodovia_federal": ("Mortes no trânsito", PRF), "mandados_cumpridos": (MANDADO, ESTADUAL)}


def medir_pagina() -> dict:
    corpo = rede.pedir(PAGINA, tempo=120).corpo.decode("utf-8", "replace")
    licenca = re.search(r"Creative Commons[^<]*", corpo)
    return {"url": PAGINA, "planilhas": sorted({int(a) for a in re.findall(r"bancovde-(\d{4})\.xlsx", corpo)}), "rodape_do_site": licenca and licenca[0].strip(),
            "nota_sobre_linhas_repetidas": "os valores devem ser somados" in html.unescape(corpo)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--municipios", type=Path, required=True)
    parser.add_argument("--trabalho", type=Path, required=True)
    parser.add_argument("--saida", type=Path, required=True)
    parser.add_argument("--conferir", type=Path, metavar="PASTA", help="a saída de `python -m pipeline.sinesp coletar`")
    parser.add_argument("--processos", type=int, default=4)
    args = parser.parse_args()
    args.trabalho.mkdir(parents=True, exist_ok=True)
    municipios = {m["codigo"]: (m["uf"], m["nome"]) for m in json.loads(args.municipios.read_text(encoding="utf-8"))["municipios"]}
    pagina, fichas, eventos, partes = medir_pagina(), {}, {}, []
    with multiprocessing.Pool(args.processos) as pool:
        for ano, ficha, do_ano, juntas in pool.imap(um_ano, [(args.trabalho, a) for a in ANOS]):
            fichas[str(ano)] = {"url": PLANILHA.format(ano=ano)} | ficha
            partes.append(juntas)
            for e in do_ano:
                visto = eventos.setdefault(f"{e['evento']} | {e['abrangencia']}", {"municipal": e["municipal"], "conta": e["conta"], "recortes": e["recortes"], "anos": []})
                visto["anos"].append(ano)
                if visto["municipal"] != e["municipal"] or visto["conta"] != e["conta"]:
                    visto.setdefault("mudou_em", []).append(ano)
            print(ano, ficha["linhas"], "linhas", flush=True)
        d = pd.concat(partes, ignore_index=True)
        associacao = associar(d, municipios)
        por_ano = {f"{e} | {a}": {str(ano): medir_evento(x) for ano, x in g.groupby("ano")} for (e, a), g in d.groupby(["evento", "abrangencia"])}
        oficial = {"mapa": MAPA | {"eventos": {e: {str(a): comparar_uf(d, e, ESTADUAL, a, *v) for a, v in x.items()} for e, x in DO_MAPA.items()}},
                   "prf": {c: ANUARIO[c] for c in ("publicacao", "url")} | {"anos": {
                       str(a): comparar_uf(d, "Mortes no trânsito", PRF, a, n, ANUARIO["ufs_2025"] if a == 2025 else None) for a, n in ANUARIO["brasil"].items()}}}
        supressao = {}
        for (nome, forma, quando), medida in pool.imap_unordered(tarefa_de_supressao, candidatos(d)):
            supressao.setdefault(nome, {}).setdefault(forma, {})[quando] = medida
            print(nome, forma, quando, medida["pct_celulas_ocultas"], medida["pct_valor_oculto"], medida["passa"], flush=True)
    formas = ("por_mes", "por_ano", "cinco_anos", "cinco_anos_por_sexo")
    saida = {"medido_em": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "k": K, "criterio": CRITERIO, "pagina": pagina,
             "licenca_do_mapa": "Todos os direitos reservados. É permitida a reprodução total ou parcial desta obra, desde que seja citada a fonte e não seja para venda ou qualquer fim comercial.",
             "planilhas": fichas, "eventos": dict(sorted(eventos.items())), "municipios": associacao, "por_ano": por_ano, "oficial": oficial,
             "supressao": {n: {f: dict(sorted(supressao[n][f].items())) for f in formas if f in supressao[n]} for n in sorted(supressao)}}
    if args.conferir:
        saida["parquets_contra_esta_leitura"] = conferir(args.conferir, d, COLUNAS_DO_PIPELINE)
    args.saida.write_text(json.dumps(saida, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(args.saida, args.saida.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
