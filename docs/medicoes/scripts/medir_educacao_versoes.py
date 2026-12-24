"""F1c: quanto custa proteger um ano do Censo Escolar que o INEP republica com poucas escolas corrigidas.

Não existe uma versão antiga guardada do arquivo de 2024, então a republicação é simulada sobre o real: escolas sorteadas
(semente fixa, todas com a mesma chance) mudam de 1 a 4, para mais ou para menos. De cada dez, seis mudam uma das cinco
etapas, duas mudam as matrículas fora das etapas (metade ganha de 1 a 4 onde não havia, metade perde as de 1 a 4 que
tinha) e duas mudam os docentes. O .zip alterado passa pelo contrato e pelo pipeline inteiro, contra a versão no ar.

Para cada sorteio: quantas diferenças de 1 a 4 sairiam se a versão nova fosse protegida sozinha; as células ocultas e a
parcela do total oculta, antes e depois da proteção conjunta; as rodadas de reforço; o que cada motor revelou no fim; se
passa no critério de publicação; o tempo. E uma conferência que não usa o código do pipeline: toda soma por município, UF
ou Brasil, por rede ou não, por etapa, grupo ou nenhuma, que dê para montar com células visíveis nas duas versões.

Só saem contagens de células do Brasil inteiro, percentuais e tempos: nada por município, rede ou escola. Sem rede.

Uso, da raiz do repositório:
    python docs/medicoes/scripts/medir_educacao_versoes.py --cache build/inep-cache --municipios build/coleta/ibge.json \\
        --no-ar build/educacao --trabalho PASTA --saida docs/medicoes/resultados/educacao_versoes_f1c.json
"""
import argparse
import hashlib
import json
import shutil
import sys
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from pipeline import educacao, educacao_versoes, inep  # noqa: E402

ANO = 2024
REGRAS, INEP = educacao.carregar_regras(), inep.carregar_regras()
REGRA = INEP["bases"]["inep_censo_escolar"]
CENSO, K = REGRAS["censo"], REGRAS["supressao"]["k"]
MEDIDAS = ((educacao.REDE, "matriculas"), (educacao.REDE, "docentes"), (educacao.REDE_ETAPA, "matriculas"))


def membro(z: zipfile.ZipFile, modelo: str) -> zipfile.ZipInfo:
    return next(m for m in z.infolist() if inep._nome_interno(m.filename) == modelo.format(ano=ANO).lower())


def republicar(origem: Path, destino: Path, escolas: int, semente: int) -> None:
    """O .zip com as escolas sorteadas mudadas e o MD5 refeito. Não diz quais são."""
    rng = np.random.default_rng([ANO, escolas, semente])
    with zipfile.ZipFile(origem) as z:
        info_csv, info_md5 = membro(z, REGRA["csv"]), membro(z, REGRA["md5"])
        linhas = z.read(info_csv).split(b"\n")
    cabecalho = linhas[0].decode(REGRA["codificacao"]).strip().split(REGRA["separador"])
    onde = {c: cabecalho.index(c) for c in [*CENSO["etapas"].values(), CENSO["total"], CENSO["docentes"]]}
    sep = REGRA["separador"].encode()

    def campos(i: int) -> list[bytes]:
        return linhas[i].split(sep)

    def valor(c: list[bytes], coluna: str) -> int:
        return int(c[onde[coluna]] or 0)

    def fora(c: list[bytes]) -> int:
        return valor(c, CENSO["total"]) - sum(valor(c, x) for x in CENSO["etapas"].values())

    def somar(c: list[bytes], coluna: str, delta: int) -> None:
        c[onde[coluna]] = str(valor(c, coluna) + delta).encode()

    tipos = ["etapa"] * round(escolas * 0.6) + ["ganha_fora", "perde_fora"] * round(escolas * 0.1)
    tipos += ["docentes"] * (escolas - len(tipos))
    sorteio, usadas = iter(rng.permutation(np.arange(1, len(linhas)))), set()
    pendentes = {t: tipos.count(t) for t in ("perde_fora", "ganha_fora", "docentes", "etapa")}
    for i in sorteio:
        if not any(pendentes.values()):
            break
        c = campos(i)
        # Só linhas simples, sem separador dentro de um texto, e escolas com matrícula.
        if len(c) != len(cabecalho) or not valor(c, CENSO["total"]):
            continue
        delta = int(rng.integers(1, K)) * int(rng.choice([-1, 1]))
        if pendentes["perde_fora"] and 1 <= fora(c) < K:
            tipo = "perde_fora"
            somar(c, CENSO["total"], -fora(c))
        elif pendentes["etapa"]:
            tipo = "etapa"
            cabem = [x for x in CENSO["etapas"].values() if valor(c, x) and valor(c, x) + delta >= 0]
            if not cabem:
                continue
            somar(c, str(rng.choice(cabem)), delta)
            somar(c, CENSO["total"], delta)
        elif pendentes["ganha_fora"] and fora(c) == 0:
            tipo = "ganha_fora"
            somar(c, CENSO["total"], abs(delta))
        elif pendentes["docentes"] and valor(c, CENSO["docentes"]) + delta >= 1:
            tipo = "docentes"
            somar(c, CENSO["docentes"], delta)
        else:
            continue
        pendentes[tipo] -= 1
        usadas.add(i)
        linhas[i] = sep.join(c)
    if any(pendentes.values()) or len(usadas) != escolas:
        raise SystemExit(f"não houve escolas para o sorteio: {pendentes}")
    csv = b"\n".join(linhas)
    nome = inep._nome_interno(info_csv.filename)
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        z.writestr(info_csv.filename, csv)
        z.writestr(info_md5.filename, f"{hashlib.md5(csv).hexdigest()}  {nome}\n")


def somas_a_vista(tabelas: dict) -> dict[tuple, pd.Series]:
    """Cada soma que se monta só com células visíveis: {agrupamento: soma por chave, nula onde falta parcela}. A matrícula
    fora das etapas entra como categoria onde o total e as cinco etapas aparecem. Rede sem linha não conta: vale zero."""
    chave = ["codigo", "uf", "rede"]
    redes, etapas = (tabelas[t].to_pandas() for t in (educacao.REDE, educacao.REDE_ETAPA))
    por_rede = etapas.groupby(chave)["matriculas"].agg(lambda s: s.sum() if s.notna().all() else np.nan)
    fora = redes.set_index(chave)["matriculas"] - por_rede
    categorias = pd.concat([etapas.assign(grupo="etapas")[[*chave, "etapa", "grupo", "matriculas"]],
                            fora.rename("matriculas").reset_index().assign(etapa="fora", grupo="fora")])
    saida = {}
    for lugar in ("codigo", "uf", None):
        for rede in ("rede", None):
            for nome, df, coluna, categoria in (("docentes", redes, "docentes", None), ("matriculas", redes, "matriculas", None),
                                                ("matriculas", categorias, "matriculas", "etapa"), ("matriculas", categorias, "matriculas", "grupo")):
                grupo = [c for c in (lugar, rede, categoria) if c]
                df = df.assign(todos=0)
                g = df.groupby(grupo or ["todos"])[coluna]
                saida[nome, *grupo] = g.sum().where(g.count() == g.size())
    return saida


def diferencas_a_vista(antes: dict, depois: dict) -> int:
    """Quantas dessas somas mudaram de 1 a k-1 entre as duas versões."""
    total = 0
    for grupo, a in somas_a_vista(antes).items():
        b = somas_a_vista_depois(depois)[grupo]
        chaves = a.index.union(b.index)
        # Fora do índice a célula vale zero; dentro dele e nula, está oculta.
        a2, b2 = (s.reindex(chaves).where(chaves.isin(s.index), 0.0) for s in (a, b))
        total += int((b2 - a2).abs().between(1, K - 1).sum())
    return total


_DEPOIS = {}


def somas_a_vista_depois(tabelas: dict) -> dict:
    if id(tabelas) not in _DEPOIS:
        _DEPOIS.clear()
        _DEPOIS[id(tabelas)] = somas_a_vista(tabelas)
    return _DEPOIS[id(tabelas)]


def resumir(situacao: dict) -> dict:
    return {f"{t}.{m}": {c: situacao["tabelas"][t]["metricas"][m][c] for c in ("celulas_ocultas", "pct_celulas_ocultas", "pct_valor_oculto")}
            for t, m in MEDIDAS}


def medir(args: tuple) -> dict:
    origem, municipios, pasta_no_ar, trabalho, escolas, semente = args
    municipios = educacao.ler_municipios(municipios)
    no_ar = educacao_versoes.ler_no_ar(pasta_no_ar, REGRAS, INEP).anos[ANO]
    arquivo = Path(trabalho) / f"{escolas}-{semente}" / Path(origem).name
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    republicar(Path(origem), arquivo, escolas, semente)
    censo = educacao.ler_censo(arquivo, ANO, REGRA, municipios, REGRAS)
    shutil.rmtree(arquivo.parent)

    t0 = time.perf_counter()
    sozinha = educacao.construir_ano(censo, REGRAS, aplicar_criterio=False)
    t1 = time.perf_counter()
    # As mesmas tabelas, protegidas como se não houvesse outra versão, atacadas com a do ar.
    sairiam = {m: educacao_versoes._por_intervalos(educacao_versoes.alinhar(m, censo.redes, sozinha.vistas[m], no_ar, K)).diferencas
               for m in ("matriculas", "docentes")}
    a_vista = diferencas_a_vista(no_ar.tabelas, sozinha.tabelas)
    t2 = time.perf_counter()
    junta = educacao.construir_ano(censo, REGRAS, aplicar_criterio=False, no_ar=no_ar)
    t3 = time.perf_counter()
    antes, depois, conjunto = resumir(sozinha.situacao), resumir(junta.situacao), junta.situacao["versoes"]["conjunto"]
    return {"escolas_alteradas": escolas, "semente": semente,
            "sem_a_protecao": {"diferencas_de_1_a_4_reveladas": sairiam, "somas_a_vista_que_mudam_de_1_a_4": a_vista},
            "com_a_protecao": {"somas_a_vista_que_mudam_de_1_a_4": diferencas_a_vista(no_ar.tabelas, junta.tabelas),
                               "motores": {m: c["motores"] for m, c in conjunto.items()},
                               "rodadas_de_reforco": {m: c["rodadas_de_reforco"] for m, c in conjunto.items()},
                               "rodadas": {m: d["rodadas"] for m, d in junta.situacao["deducao"].items()},
                               "margens_que_nao_podem_ser_publicadas": {m: d["margens_que_nao_podem_ser_publicadas"]
                                                                        for m, d in junta.situacao["deducao"].items()}},
            "ocultas_sozinha": antes, "ocultas_com_a_versao_no_ar": depois,
            "celulas_ocultas_a_mais": {c: depois[c]["celulas_ocultas"] - antes[c]["celulas_ocultas"] for c in depois},
            "reprovadas_no_criterio": educacao._reprovadas(junta.situacao["tabelas"], REGRAS["supressao"]["criterio_publicacao"]),
            "segundos": {"sozinha": round(t1 - t0, 1), "com_a_versao_no_ar": round(t3 - t2, 1)}}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    for nome in ("--cache", "--municipios", "--no-ar", "--trabalho", "--saida"):
        p.add_argument(nome, type=Path, required=True)
    p.add_argument("--escolas", default="10,50,200")
    p.add_argument("--sementes", type=int, default=5)
    p.add_argument("--processos", type=int, default=3)
    a = p.parse_args()
    origem = a.cache / REGRA["arquivo"].format(ano=ANO).rsplit("/", 1)[-1]
    versao, sha = educacao_versoes.ler_no_ar(a.no_ar, REGRAS, INEP), inep._sha256(origem)
    if versao.origens[ANO] != sha:
        raise SystemExit("a versão no ar não saiu do arquivo que está no cache")
    pedidos = [(origem, a.municipios, a.no_ar, a.trabalho, n, s) for n in map(int, a.escolas.split(",")) for s in range(1, a.sementes + 1)]
    with ProcessPoolExecutor(a.processos) as executor:
        sorteios = []
        for r in executor.map(medir, pedidos):
            sorteios.append(r)
            print(r["escolas_alteradas"], r["semente"], r["celulas_ocultas_a_mais"], r["segundos"], flush=True)
    inep._gravar(a.saida, {
        "o_que_e": f"Republicação simulada do Censo Escolar de {ANO}, atacada junto com a versão no ar",
        "fonte": {"arquivo": origem.name, "sha256": sha}, "calculo": educacao_versoes.calculo(REGRAS, INEP), "k": K,
        "criterio_publicacao": REGRAS["supressao"]["criterio_publicacao"],
        "versao_no_ar": {f"{t}.{m}": {c: v for c, v in versao.anos[ANO].situacao["tabelas"][t]["metricas"][m].items() if c != "celulas_positivas"}
                         for t, m in MEDIDAS},
        "simultaneas": a.processos, "sorteios": sorteios})


if __name__ == "__main__":
    main()
