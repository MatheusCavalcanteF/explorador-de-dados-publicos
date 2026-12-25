"""F6: o que o Novo CAGED publica de fato, antes do contrato.

Responde: que competências há no FTP do ministério, com que datas, tamanhos e colunas; com quanto atraso chegam as declarações fora do prazo
(FOR) e as exclusões (EXC); se MOV + FOR - EXC dá o que o ministério divulga, município a município e mês a mês, e quanto erra quem usa só
MOV; se o código de 6 dígitos vira o de 7 da DTB sem sobra; quanto um ano já fechado ainda muda; e quanto a supressão com k=5 esconde nas
admissões e nos desligamentos, no total e em cada recorte, com os dois motores de dedução.

**Os arquivos são registros individuais**, uma admissão ou um desligamento por linha. Nenhum vai para o disco: cada .7z é baixado para a
memória, vira contagem e é descartado. PASTA guarda só as contagens por município, ainda sem supressão, e as planilhas oficiais: também não
pode ir para o git, e deve ser apagada no fim. O que este script grava em SAIDA e mostra são nomes de colunas, contagens nacionais, tamanhos e
quantas células ficam ocultas. Contagem de pessoas de 1 a 4 sai como null, até a nacional, junto com as outras partes do mesmo total.

A leitura e a conta são próprias, e não as de pipeline/caged.py; dele vêm só a listagem do FTP, o ataque ao resultado e a montagem da supressão. O .7z é aberto
por pipeline/sete_zip.py, que confere o CRC-32. Os motores são os do pipeline (supressao.py, deducao.py e deducao_lp.py), pela montagem de
educacao.py.

Uso, da raiz do repositório, com requirements-sih.txt e a lista de municípios da coleta do IBGE. O que já virou contagem em PASTA não é
pedido de novo; sem nada nela, são 3,8 GB e quase uma hora:
    python docs/medicoes/scripts/medir_caged.py --municipios build/coleta/ibge.json --trabalho PASTA \\
        --saida docs/medicoes/resultados/caged.json
"""
import argparse
import collections
import ftplib
import hashlib
import io
import json
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.csv as pc
import pyarrow.parquet as pq

RAIZ = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(RAIZ))
from pipeline import caged, educacao, sete_zip, xlsx  # noqa: E402

K = 5
FTP, PASTA_FTP = "ftp.mtps.gov.br", "/pdet/microdados/NOVO CAGED"
SINAL = {"MOV": 1, "FOR": 1, "EXC": -1}
MEDIDAS = {"admissoes": "1", "desligamentos": "-1"}
FECHADOS, ABERTO = (2021, 2022, 2023, 2024), 2025
SEM_MUNICIPIO, IGNORADO = "999999", 99
COLUNAS = {"competênciamov": "mov", "município": "mun", "saldomovimentação": "saldo", "competênciadec": "dec", "indicadordeforadoprazo": "fora", "seção": "secao",
           "graudeinstrução": "instr", "idade": "idade", "sexo": "sexo"}
GRUPOS = {"base": ["mov", "dec", "mun", "saldo", "fora"], **{c: ["mov", "mun", "saldo", c] for c in ("secao", "sexo", "idade", "instr")}}
# As "Tabelas.xlsx" que a página do Novo CAGED do ministério aponta, uma por divulgação. A 8.1 tem todo município e mês, com ajustes.
OFICIAIS = {202412: "https://drive.google.com/drive/folders/1IUpbZ2yY8P_HVjMNoqrb0ngWLbVGdC8k",
            202512: "https://drive.google.com/drive/folders/1_b-9xO45AYGElQknU143g8l7A1Y203JS",
            202610: "https://drive.google.com/drive/folders/1ieTHVEOEJqB6pxZk-tOyWF60ggUgdveg"}
MESES = "Janeiro Fevereiro Março Abril Maio Junho Julho Agosto Setembro Outubro Novembro Dezembro".split()


def publicaveis(contagem: dict) -> dict:
    """As partes de um total que está à vista. Se uma é de 1 a k-1, nenhuma sai: o total menos as outras a entregaria."""
    contagem = {c: int(n) for c, n in contagem.items()}
    return contagem if all(n == 0 or n >= K for n in contagem.values()) else dict.fromkeys(contagem)


# --- Origem: do .7z na memória para contagens ----------------------------------------------------------------------


def listar() -> list[tuple[str, int]]:
    """Os (tipo, competência) que há no FTP."""
    ftp, saida = caged.Mte(), []
    for ano in sorted(n for n in ftp.listar(PASTA_FTP) if re.fullmatch(r"20\d\d", n)):
        for comp in sorted(n for n in ftp.listar(f"{PASTA_FTP}/{ano}") if re.fullmatch(r"20\d{4}", n)):
            nomes = ftp.listar(f"{PASTA_FTP}/{ano}/{comp}")
            saida += [(m[1], int(m[2])) for n in nomes if (m := re.fullmatch(r"CAGED(MOV|FOR|EXC)(\d{6})\.7z", n)) and m[2] == comp]
    return saida


def reduzir(tipo: str, comp: int, trabalho: Path) -> None:
    ficha = trabalho / f"{tipo}{comp}.json"
    if ficha.exists():
        return
    caminho = f"{PASTA_FTP}/{comp // 100}/{comp}/CAGED{tipo}{comp}.7z"
    for tentativa in range(5):
        try:
            with ftplib.FTP(FTP, timeout=180, encoding="latin-1") as f:
                f.login()
                f.voidcmd("TYPE I")
                corpo = io.BytesIO()
                f.retrbinary(f"RETR {caminho}", corpo.write, 1 << 18)
                quando, tamanho = f.sendcmd(f"MDTM {caminho}").split()[-1], f.size(caminho)
            if corpo.tell() == tamanho:
                break
        except ftplib.all_errors:
            pass
        time.sleep(5 * (tentativa + 1))
    else:
        raise SystemExit(f"{tipo}{comp}: o FTP não entregou o arquivo")
    corpo = corpo.getvalue()
    membro = sete_zip.abrir(corpo)
    fluxo = io.BufferedReader(membro, 1 << 20)
    cabecalho = fluxo.readline().decode("utf-8").strip("\r\n").split(";")
    colunas = COLUNAS | ({"competênciaexc": "exc"} if tipo == "EXC" else {})
    grupos = GRUPOS | {"base": GRUPOS["base"] + (["exc"] if tipo == "EXC" else [])}
    partes, registros = collections.defaultdict(list), 0
    for lote in pc.open_csv(fluxo, pc.ReadOptions(block_size=1 << 23, column_names=cabecalho), pc.ParseOptions(delimiter=";"),
                            pc.ConvertOptions(include_columns=list(colunas), column_types=dict.fromkeys(colunas, pa.string()), strings_can_be_null=False)):
        tabela = pa.table(lote.columns, names=list(colunas.values()))
        registros += tabela.num_rows
        for g, chaves in grupos.items():
            partes[g].append(tabela.group_by(chaves).aggregate([([], "count_all")]))
    for g, chaves in grupos.items():
        junta = pa.concat_tables(partes[g]).group_by(chaves).aggregate([("count_all", "sum")]).rename_columns([*chaves, "n"])
        pq.write_table(junta, trabalho / f"{tipo}{comp}_{g}.parquet", compression="zstd")
    ficha.write_text(json.dumps({"tipo": tipo, "comp": comp, "bytes": len(corpo), "mdtm": quando, "sha256": hashlib.sha256(corpo).hexdigest(), "membro": membro.nome,
                                 "aberto": membro.tamanho, "linhas": registros, "colunas": cabecalho}, ensure_ascii=False), encoding="utf-8")
    print(tipo, comp, registros, flush=True)


class Contagens:
    """As contagens de todos os arquivos, por grupo, com a competência do arquivo em `arq` e o sinal em `n`."""

    def __init__(self, trabalho: Path, codigos: dict[str, int]):
        self.trabalho, self.codigos = trabalho, codigos
        self.fichas = sorted((json.loads(p.read_text(encoding="utf-8")) for p in trabalho.glob("[MFE]*[0-9].json")), key=lambda f: (int(f["comp"]), f["tipo"]))
        self.ultima = max(int(f["comp"]) for f in self.fichas)
        self.base = self.ler("base")

    def ler(self, grupo: str, ano: int | None = None) -> pd.DataFrame:
        partes = []
        for f in self.fichas:
            if ano and not ano * 100 < int(f["comp"]) <= caged.corte(ano):
                continue
            d = pd.read_parquet(self.trabalho / f"{f['tipo']}{f['comp']}_{grupo}.parquet")
            d["tipo"], d["arq"], d["n"] = f["tipo"], int(f["comp"]), d["n"].astype(np.int64)
            partes.append(d[d["mov"].str[:4] == str(ano)] if ano else d)
        d = pd.concat(partes, ignore_index=True)
        d["conta"], d["mes"] = d["n"] * d["tipo"].map(SINAL), d["mov"].astype(int)
        return d

    def tabela(self, ate: int, so_mov: bool = False) -> pd.DataFrame:
        """MOV + FOR - EXC por município (6 dígitos) e mês, com os arquivos até `ate`."""
        d = self.base[(self.base["arq"] <= ate) & ((self.base["tipo"] == "MOV") | (not so_mov))]
        t = d.groupby(["mun", "mes", "saldo"])["conta"].sum().unstack(fill_value=0)
        return t.rename(columns={v: m for m, v in MEDIDAS.items()})[list(MEDIDAS)]


def medir_origem(c: Contagens) -> dict:
    cabecalhos = {t: {tuple(f["colunas"]) for f in c.fichas if f["tipo"] == t} for t in SINAL}
    if any(len(v) != 1 for v in cabecalhos.values()):
        raise SystemExit("o cabeçalho muda entre as competências")
    saida = {"url": f"ftp://{FTP}{PASTA_FTP}", "competencias": [min(int(f["comp"]) for f in c.fichas), c.ultima], "colunas": {t: list(*v) for t, v in cabecalhos.items()},
             "por_tipo": {}, "arquivos": {}}
    for t in SINAL:
        fs = [f for f in c.fichas if f["tipo"] == t]
        saida["por_tipo"][t] = {"arquivos": len(fs), "primeira_competencia": min(int(f["comp"]) for f in fs), "bytes": sum(f["bytes"] for f in fs), "bytes_abertos": sum(f["aberto"] for f in fs),
                                "maior_bytes": max(f["bytes"] for f in fs), "registros": sum(f["linhas"] for f in fs)}
    for f in c.fichas:
        m = f["mdtm"]
        saida["arquivos"][f"{f['tipo']}{f['comp']}"] = {"bytes": f["bytes"], "bytes_abertos": f["aberto"], "modificado_em": f"{m[:4]}-{m[4:6]}-{m[6:8]}", **publicaveis({"registros": f["linhas"]}),
                                                       "sha256": f["sha256"]}
    return saida


def medir_registros(c: Contagens, municipios: dict[str, str]) -> dict:
    d = c.base
    indice = lambda s: s.astype(int) // 100 * 12 + s.astype(int) % 100
    atraso = indice(d["arq"]) - indice(d["mov"])
    por_atraso = {t: d[d["tipo"] == t].groupby(atraso)["n"].sum() for t in SINAL}
    faixas = {"0": (0, 0), "1": (1, 1), "2_a_3": (2, 3), "4_a_6": (4, 6), "7_a_12": (7, 12), "13_a_24": (13, 24), "25_a_36": (25, 36), "37_a_60": (37, 60), "61_ou_mais": (61, 999)}
    novo = next(m[:6] for m in municipios if m == "5101837")
    meses_do_novo = d[(d["mun"] == novo)].groupby("mes")["conta"].sum()
    codigos = set(d["mun"])
    ignorado = d[d["mun"] == SEM_MUNICIPIO].assign(ano=lambda x: x["mes"] // 100).groupby(["ano", "saldo"])["conta"].sum()
    mov, fora, exc = (d[d["tipo"] == t] for t in SINAL)
    return {
        "atraso_em_meses": {t: {"minimo": int(s.index.min()), "maximo": int(s.index.max()),
                                "registros": publicaveis({f: s[(s.index >= a) & (s.index <= b)].sum() for f, (a, b) in faixas.items()})} for t, s in por_atraso.items()},
        "contrato": {
            "saldos": sorted(set(d["saldo"])), "largura_do_municipio": sorted({len(x) for x in codigos}), "fora_da_dtb": sorted(codigos - set(c.codigos)),
            "mov_no_proprio_mes": bool((mov["arq"] == mov["mes"]).all() and (mov["dec"].astype(int) == mov["arq"]).all() and (mov["fora"] == "0").all()),
            "for_declarado_no_mes_do_arquivo": bool((fora["dec"].astype(int) == fora["arq"]).all() and (fora["fora"] == "1").all()),
            "exc_excluido_no_mes_do_arquivo": bool((exc["exc"].astype(int) == exc["arq"]).all()),
            "exc_nunca_antes_da_movimentacao": bool((exc["mes"] <= exc["arq"]).all() and (exc["mes"] <= exc["dec"].astype(int)).all()),
            # Exclusão que cita uma declaração de competência posterior a ela.
            "exc_antes_da_declaracao": publicaveis({"n": exc[exc["dec"].astype(int) > exc["arq"]]["n"].sum()})["n"]},
        "sem_municipio": {str(a): {m: int(n) if n == 0 or n >= K else None for m, v in MEDIDAS.items() for n in [ignorado.get((a, v), 0)]} for a in sorted({a for a, _ in ignorado.index})},
        "boa_esperanca_do_norte": {"codigo": novo, "primeiro_mes": int(meses_do_novo[meses_do_novo > 0].index.min())}}


# --- Conferência com o ministério ----------------------------------------------------------------------------------


def planilha_oficial(edicao: int, trabalho: Path) -> pd.DataFrame:
    """A Tabela 8.1 de uma divulgação: admissões e desligamentos por município e mês, com ajustes."""
    pronto = trabalho / f"oficial_{edicao}.parquet"
    if pronto.exists():
        return pd.read_parquet(pronto)
    pedir = lambda url: urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=300).read()
    pasta = pedir(f"https://drive.google.com/embeddedfolderview?id={OFICIAIS[edicao].rsplit('/', 1)[-1]}").decode("utf-8")
    achado = next(m for m in re.finditer(r'/file/d/([\w-]+)[^>]*>.*?flip-entry-title">([^<]*)<', pasta, re.S) if m[2].lower().endswith(".xlsx") and "abelas" in m[2])
    z = zipfile.ZipFile(io.BytesIO(pedir(f"https://drive.usercontent.google.com/download?id={achado[1]}&export=download&confirm=t")))
    livro, relacoes = ET.fromstring(z.read("xl/workbook.xml")), ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    alvo = next(f.get(f"{xlsx.RELACAO}id") for f in livro.find(f"{xlsx.PRINCIPAL}sheets") if f.get("name") == "Tabela 8.1")
    folha = "xl/" + next(r.get("Target") for r in relacoes if r.get("Id") == alvo).removeprefix("/xl/")
    textos, colunas, linhas, meses = xlsx._textos(z), [], [], None
    with z.open(folha) as f:
        for _, e in ET.iterparse(f):
            if e.tag != f"{xlsx.PRINCIPAL}row":
                continue
            v = {xlsx.coluna(re.match("[A-Z]+", x.get("r"))[0]): xlsx._valor(x, textos) for x in e.findall(f"{xlsx.PRINCIPAL}c")}
            e.clear()
            if meses is None:
                if str(v.get(1) or "").strip() == "UF":
                    meses = {i: m for i, x in v.items() if isinstance(x, str) and (m := re.fullmatch(r"(\w+)/(20\d\d)\**", x.strip()))}
            elif not colunas:
                for i, m in meses.items():
                    # O primeiro mês não tem a coluna de variação, e cada mês começa pelo estoque.
                    bloco = {v[j]: j for j in range(i, i + 4)}
                    colunas.append((int(m[2]) * 100 + MESES.index(m[1]) + 1, bloco["Admissões"], bloco["Desligamentos"]))
            elif isinstance(v.get(2), int) or str(v.get(2) or "").strip().isdigit():
                linhas += [(str(v[2]).strip(), mes, v.get(a) or 0, v.get(d) or 0) for mes, a, d in colunas]
    tabela = pd.DataFrame(linhas, columns=["mun", "mes", *MEDIDAS])
    tabela.to_parquet(pronto)
    return tabela


def comparar(nossos: pd.DataFrame, oficial: pd.DataFrame) -> dict:
    j = oficial.set_index(["mun", "mes"]).join(nossos, how="outer", rsuffix="_nosso").fillna(0).astype(np.int64).reset_index()
    fora = (j["admissoes"] != j["admissoes_nosso"]) | (j["desligamentos"] != j["desligamentos_nosso"])
    por_mes = j[fora].groupby("mes").size()
    grandes = [int(m) for m, n in por_mes.items() if n > 100]
    anos = j.assign(ano=j["mes"] // 100).groupby("ano")[[*MEDIDAS, *(f"{m}_nosso" for m in MEDIDAS)]].sum()
    return {"municipios_e_meses": len(j), "iguais": int((~fora).sum()), "meses_que_divergem_em_massa": {str(m): int(por_mes[m]) for m in grandes},
            "divergentes_nos_outros_meses": int(por_mes.sum() - por_mes[grandes].sum()),
            "pais_por_ano": {str(a): {"ministerio": {m: int(l[m]) for m in MEDIDAS}, "calculado": {m: int(l[f"{m}_nosso"]) for m in MEDIDAS}} for a, l in anos.iterrows()}}


def medir_oficial(c: Contagens, trabalho: Path) -> dict:
    planilhas = {e: planilha_oficial(e, trabalho) for e in OFICIAIS}
    saida = {str(e): {"pasta": OFICIAIS[e]} | comparar(c.tabela(e), p) for e, p in planilhas.items()}
    # O que mudou de uma edição para a outra em meses que já tinham passado do prazo do FOR na mais antiga.
    a, b = (planilhas[e].set_index(["mun", "mes"]) for e in (202512, 202610))
    a = a[a.index.get_level_values(1) <= 202412]
    dif = (b.reindex(a.index) - a).to_numpy().ravel()
    saida["mudanca_depois_de_12_meses"] = {
        "edicoes": [202512, 202610], "meses": [int(a.index.get_level_values(1).min()), 202412], "celulas": int(dif.size), "mudaram": int((dif != 0).sum()),
        "mudaram_de_1_a_4": int(((dif != 0) & (abs(dif) < K)).sum()), "para_menos": int((dif < 0).sum())}
    return saida


def medir_reconciliacao(c: Contagens) -> dict:
    """Só MOV contra os três arquivos, no país, com tudo o que há; e cada ano no corte dele contra o que os arquivos de hoje dão."""
    todos, so_mov, saida = c.tabela(c.ultima), c.tabela(c.ultima, so_mov=True), {}
    do_ano = lambda t, ano: t[t.index.get_level_values(1) // 100 == ano]
    for ano in sorted({m // 100 for m in todos.index.get_level_values(1)}):
        certo, errado = ({m: int(do_ano(t, ano)[m].sum()) for m in MEDIDAS} for t in (todos, so_mov))
        for t in (certo, errado):
            t["saldo"] = t["admissoes"] - t["desligamentos"]
        saida[str(ano)] = {"mov_for_exc": certo, "so_mov": errado, "erro_so_mov_pct": {m: round(100 * (errado[m] - certo[m]) / abs(certo[m]), 2) for m in certo}}
        if caged.corte(ano) <= c.ultima:
            t = do_ano(c.tabela(caged.corte(ano)), ano)
            com_movimento = set(t[(t > 0).any(axis=1)].index.get_level_values(0))
            dif = (do_ano(todos, ano).reindex(t.index, fill_value=0) - t).to_numpy().ravel()
            ign = t[t.index.get_level_values(0) == SEM_MUNICIPIO].sum()
            saida[str(ano)]["no_corte"] = {
                "arquivos_ate": caged.corte(ano), "brasil": {m: int(t[m].sum()) for m in MEDIDAS}, "municipio_ignorado": publicaveis({m: ign[m] for m in MEDIDAS}),
                "municipios_sem_movimentacao": sorted(c.codigos_7[m] for m in c.codigos if m not in com_movimento), "contagens_negativas": int((t < 0).sum().sum()),
                "mudaram_depois_do_corte": int((dif != 0).sum()), "de_1_a_4": int(((dif != 0) & (abs(dif) < K)).sum())}
    return saida


# --- Supressão ----------------------------------------------------------------------------------------------------


def _faixa(idade: str) -> int:
    """Até 17, 18 a 24, 25 a 29, 30 a 39, 40 a 49, 50 a 64 e 65 ou mais, as do ministério."""
    return sum(int(idade) >= i for i in (18, 25, 30, 40, 50, 65)) if idade.isdigit() and 10 <= int(idade) <= 110 else IGNORADO


SETOR = {**dict.fromkeys("BCDE", 1), "A": 0, "F": 2, "G": 3, **dict.fromkeys("HIJKLMNOPQRSTU", 4)}
RECORTES = {"sexo": ("sexo", {"1": 0, "3": 1}.get), "escolaridade": ("instr", {**dict.fromkeys("1234", 0), "5": 1, "6": 1, "7": 2, "8": 2, **dict.fromkeys(("9", "10", "11", "80"), 3)}.get),
            "setor": ("secao", SETOR.get), "faixa_etaria": ("idade", _faixa), "secao_da_cnae": ("secao", lambda s: ord(s) - 65 if s in SETOR else None)}
# Só o último ano fechado, e só as admissões: nos desligamentos, a programação linear não terminou em 20 minutos.
SO_UM = ("secao_da_cnae",)


def tabela_por_municipio(d: pd.DataFrame, coluna, largura: int, c: Contagens, medida: str) -> np.ndarray:
    d = d[(d["mun"] != SEM_MUNICIPIO) & (d["saldo"] == MEDIDAS[medida])]
    saida = np.zeros((len(c.codigos), largura), dtype=np.int64)
    np.add.at(saida, (d["mun"].map(c.codigos).to_numpy(), coluna[d.index].to_numpy()), d["conta"].to_numpy())
    return saida


def quanto(valor: np.ndarray, oculta: np.ndarray, conta: np.ndarray) -> dict:
    m = educacao._medir(valor[conta], oculta[conta])
    return {"celulas": m["celulas_positivas"], "ocultas": m["celulas_ocultas"], "pct_celulas_ocultas": m["pct_celulas_ocultas"], "pct_valor_oculto": m["pct_valor_oculto"]}


def esconder(vista: educacao.Vista, onde: str) -> dict:
    inicio, situacao = time.monotonic(), educacao.suprimir_ate_passar(vista, 40, True, onde)
    saida = {nome: quanto(vista.cubo.valor[no], vista.oculta[no], ~vista.nunca[no]) for no, nome in zip(vista.tabelas, ("municipio", "municipio_e_coluna"))}
    return saida | {"reforcos": len(situacao["rodadas"]) - 1, "reveladas_no_fim": {m: d["reveladas"] for m, d in situacao["motores"].items()},
                    "totais_publicos_que_teriam_de_sumir": situacao["margens_que_nao_podem_ser_publicadas"], "segundos": round(time.monotonic() - inicio, 1)}


def medir_total(c: Contagens, ano: int, municipios: dict[str, str]) -> dict:
    """Ano e mês juntos, em cada medida, e o que cada jeito de mostrar o saldo entregaria."""
    d = c.ler("base", ano)
    if (d.groupby(["mun", "mes", "saldo"])["conta"].sum() < 0).any():
        return {"reprovado": "o EXC tira mais do que o MOV e o FOR põem em algum município"}
    codigos, siglas = sorted(c.codigos_7.values()), sorted(set(municipios.values()))
    uf = np.array([siglas.index(municipios[m]) for m in codigos], dtype=np.int64)
    mensal = {m: tabela_por_municipio(d, d["mes"] % 100 - 1, 12, c, m) for m in MEDIDAS}
    contado = caged.Contado(codigos, {caged.ANUAL: {m: v.sum(axis=1, keepdims=True) for m, v in mensal.items()}, caged.MENSAL: mensal}, {}, {})
    saida, ocultas = {"medidas": {}}, {}
    for m in MEDIDAS:
        vista, posicoes = caged.montar_vista(mensal[m], uf, K)
        saida["medidas"][m] = esconder(vista, f"{ano}, {m}")
        ocultas[m] = {caged.ANUAL: np.zeros((len(codigos), 1), bool), caged.MENSAL: np.zeros((len(codigos), 12), bool)}
        ocultas[m][caged.ANUAL][np.unique(posicoes // 12), 0] = vista.oculta[("codigo",)]
        ocultas[m][caged.MENSAL].ravel()[posicoes] = vista.oculta[("codigo", "rede")]
    a, b = (ocultas[m] for m in MEDIDAS)

    def publicar(saldo_a_vista, juntas: bool = False) -> dict:
        pub = {}
        for t, v in contado.contagem.items():
            mascara = {m: (a[t] | b[t]) if juntas else ocultas[m][t] for m in MEDIDAS}
            pub[t] = {m: np.ma.array(v[m], mask=mascara[m]) for m in MEDIDAS}
            pub[t]["saldo"] = np.ma.array(v["admissoes"] - v["desligamentos"], mask=~saldo_a_vista(a[t], b[t]))
        return pub
    deduzir = lambda pub: caged.deduzir(pub, contado, municipios, K)
    t = caged.MENSAL
    saida["saldo"] = {
        "celulas_mensais": int(a[t].size), "pct_com_saldo_oculto": round(100 * float((a[t] | b[t]).mean()), 2),
        "so_com_as_duas_medidas": deduzir(publicar(lambda x, y: ~x & ~y)),
        "sempre_a_vista": deduzir(publicar(lambda x, y: np.ones_like(x))),
        "a_vista_tambem_com_as_duas_ocultas": deduzir(publicar(lambda x, y: x == y))}
    # Uma máscara só: onde uma medida é oculta, a outra também.
    saida["mascara_unica"] = {m: quanto(mensal[m], (a[t] | b[t]) & (mensal[m] > 0), np.ones_like(a[t])) for m in MEDIDAS}
    return saida


def medir_recorte(c: Contagens, ano: int, recorte: str, uf: np.ndarray) -> dict:
    """O ano dividido por uma coluna. A categoria não identificada entra nas somas e nunca é publicada: sem ela, o total menos as conhecidas a
    entregaria."""
    coluna, categoria = RECORTES[recorte]
    d = c.ler(coluna, ano)
    mapa = {v: IGNORADO if (i := categoria(v)) is None else i for v in set(d[coluna])}
    numeros, saida = d[coluna].map(mapa), {}
    saida["nao_identificados"] = publicaveis({"n": d[(numeros == IGNORADO) & (d["mun"] != SEM_MUNICIPIO)]["conta"].sum()})["n"]
    for m in list(MEDIDAS)[:1] if recorte in SO_UM else MEDIDAS:
        valores = tabela_por_municipio(d, numeros, IGNORADO + 1, c, m)
        posicoes = np.flatnonzero(valores)
        linha, categoria_da_folha = np.divmod(posicoes, IGNORADO + 1)
        cubo = educacao.Cubo({"codigo": linha, "uf": uf[linha], "rede": categoria_da_folha}, valores.ravel()[posicoes])
        nunca = {no: categoria_da_folha[cubo.primeira[no]] == IGNORADO for no in (("codigo", "rede"), ("uf", "rede"), ("rede",))}
        vista = educacao.Vista(cubo, [("codigo",), ("codigo", "rede")], [("uf", "rede"), ("uf",), ("rede",), ()], K, nunca=nunca)
        saida[m] = esconder(vista, f"{ano}, {recorte}, {m}")
    return saida


def guardado(caminho: Path, medir) -> dict:
    """O bloco que já foi medido em PASTA, ou o de agora: a supressão inteira leva quase uma hora."""
    if not caminho.exists():
        caminho.write_text(json.dumps(medir(), ensure_ascii=False), encoding="utf-8")
        print(caminho.stem, flush=True)
    return json.loads(caminho.read_text(encoding="utf-8"))


# --- Tudo ---------------------------------------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--municipios", type=Path, required=True)
    parser.add_argument("--trabalho", type=Path, required=True, help="guarda contagens sem supressão: nunca no git, e apague no fim")
    parser.add_argument("--saida", type=Path, required=True)
    args = parser.parse_args()
    args.trabalho.mkdir(parents=True, exist_ok=True)
    municipios = {m["codigo"]: m["uf"] for m in json.loads(args.municipios.read_text(encoding="utf-8"))["municipios"]}
    with ThreadPoolExecutor(4) as executor:
        list(executor.map(lambda item: reduzir(*item, args.trabalho), listar()))
    c = Contagens(args.trabalho, {m[:6]: i for i, m in enumerate(sorted(municipios))})
    c.codigos_7 = {m[:6]: m for m in municipios}
    siglas = sorted(set(municipios.values()))
    uf = np.array([siglas.index(municipios[m]) for m in sorted(municipios)], dtype=np.int64)
    saida = {"medido_em": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "k": K, "municipios_da_dtb": len(municipios), "origem": medir_origem(c), "registros": medir_registros(c, municipios),
             "oficial": medir_oficial(c, args.trabalho), "reconciliacao": medir_reconciliacao(c)}
    print("conferido com o ministério", flush=True)
    sup = saida["supressao"] = {"total": {}, **{r: {} for r in RECORTES}}
    for ano in (2020, *FECHADOS, ABERTO):
        situacao = "fora" if ano == 2020 else "fechado" if ano in FECHADOS else "preliminar"
        sup["total"][str(ano)] = {"situacao": situacao} | guardado(args.trabalho / f"supressao_total_{ano}.json", lambda: medir_total(c, ano, municipios))
    for recorte in RECORTES:
        for ano in FECHADOS[-1:] if recorte in SO_UM else FECHADOS:
            sup[recorte][str(ano)] = guardado(args.trabalho / f"supressao_{recorte}_{ano}.json", lambda: medir_recorte(c, ano, recorte, uf))
    args.saida.write_text(json.dumps(saida, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(args.saida, args.saida.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
