"""F6: o que o Siconfi publica de fato nas contas anuais dos municípios (DCA), antes do contrato.

Responde: por qual rota oficial dá para ter o Brasil inteiro; quanto tempo leva e quanto a API falha no ritmo que ela pede; quantos municípios
declararam em cada ano; que somas fecham no centavo, e quanto erra quem soma a lista inteira; onde há valor negativo; quantas declarações são
retificadas; e se os números são os mesmos que o Tesouro usa em outra publicação dele, município a município.

**A conferência** é com a planilha da CAPAG (Capacidade de Pagamento), do Tesouro Transparente. A aba "Datalake" dela traz, para o país todo, a
receita corrente bruta, as três deduções, as mesmas quatro colunas da receita corrente intraorçamentária e a despesa corrente empenhada, como
estavam na declaração no dia do processamento. O indicador de poupança corrente, que o Tesouro calcula com três anos desses valores, é
refeito aqui: ele diz se receita menos dedução é a conta certa.

As somas e a comparação são próprias, e não as de pipeline/siconfi.py. Dele vêm só o acesso à API (ritmo, repetição e cópia local) e os
Parquets, que são conferidos coluna a coluna contra as contas daqui.

Uso, da raiz do repositório, com requirements.txt e a lista de municípios da coleta do IBGE. O que já está em PASTA não é pedido de novo. Um ano
inteiro são cerca de 95 minutos, no limite de um pedido por segundo que a API declara:
    python docs/medicoes/scripts/medir_siconfi.py baixar --municipios build/coleta/ibge.json --trabalho PASTA --anos 2024 2025
    python docs/medicoes/scripts/medir_siconfi.py baixar --municipios build/coleta/ibge.json --trabalho PASTA --anos 2013 ... 2023 --amostra 150
    python docs/medicoes/scripts/medir_siconfi.py baixar --municipios build/coleta/ibge.json --trabalho PASTA --anos 2024 2025 --amostra 400 --tipo extrato
    python -m pipeline.siconfi coletar --municipios build/coleta/ibge.json --saida build/siconfi --cache PASTA
    python docs/medicoes/scripts/medir_siconfi.py baixar --municipios build/coleta/ibge.json --trabalho PASTA --anos 2025 --tipo extrato --codigos 4200200 ...
    python docs/medicoes/scripts/medir_siconfi.py medir --municipios build/coleta/ibge.json --trabalho PASTA --capag PLANILHA.xlsx \\
        --parquets build/siconfi --saida docs/medicoes/resultados/siconfi.json

O quarto comando é para os municípios que diferem da planilha: sem o extrato deles, a medição não sabe se a declaração mudou depois dela. Os
códigos saem em capag.anos do resultado, e `medir` roda de novo depois.
"""
from __future__ import annotations

import argparse
import collections
import gzip
import json
import math
import random
import re
import statistics
import sys
import time
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pyarrow.parquet as pq

RAIZ = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(RAIZ))
from pipeline import rede, siconfi, xlsx  # noqa: E402

SEMENTE = 20261225
COMPLETOS = (2024, 2025)
ANEXOS = {"receitas": "I-C", "despesas": "I-D", "funcoes": "I-E"}
BRUTA, EMPENHADA = "Receitas Brutas Realizadas", "Despesas Empenhadas"
DEDUCOES = ("Deduções - FUNDEB", "Deduções - Transferências Constitucionais", "Outras Deduções da Receita")
ESTAGIOS = {"empenhada": "Despesas Empenhadas", "liquidada": "Despesas Liquidadas", "paga": "Despesas Pagas"}
SEM_INTRA, INTRA, DCA = "Despesas Exceto Intraorçamentárias", "Despesas Intraorçamentárias", "Balanço Anual (DCA)"
NAO_E_REGRA = "intra por natureza = intra por função (não é regra)"
# O que a planilha e a API têm em comum: o começo da chave, que na planilha é cod_conta + coluna + conta.
COMUNS = ("RO1.0.0.0.00.0.0", "RI7.0.0.0.00.0.0", "DO3.0.00.00.00.00Despesas Empenhadas")
# As rotas que foram tentadas, com o que cada uma respondeu em 25/12/2026.
ROTAS = {
    "api": {"url": "https://apidatalake.tesouro.gov.br/docs/siconfi/", "serve": True,
            "achado": "Um município e um ano por consulta: sem id_ente, a resposta vem vazia. A especificação pede no máximo uma requisição por segundo."},
    "finbra": {"url": "https://siconfi.tesouro.gov.br/siconfi/pages/public/consulta_finbra/finbra_list.jsf", "serve": False,
               "achado": "Oferece todos os municípios numa consulta, de 2013 em diante, mas o botão de consultar exige hCaptcha. É uma barreira contra acesso automático, e o projeto não a contorna."},
    "tesouro_transparente": {"url": "https://www.tesourotransparente.gov.br/ckan/dataset/api-dca-entes", "serve": False,
                             "achado": "O conjunto da DCA no catálogo de dados abertos só tem o endereço da API e um PDF de metadados, sem arquivo com os valores."},
    "finbra_ate_2012": {"url": "https://www.tesourotransparente.gov.br/publicacoes/finbra-dados-contabeis-dos-municipios-1989-a-2012", "serve": False,
                        "achado": "O título da publicação vai de 1989 a 2012, antes da DCA."},
    "capag": {"url": "https://www.tesourotransparente.gov.br/ckan/dataset/capag-municipios", "serve": False,
              "achado": "Planilha nacional e aberta, sob ODbL, com só algumas contas da declaração: receita corrente, deduções e despesa corrente empenhada. Serve para conferir, e não para substituir a API."}}


def codigos_da_dtb(caminho: Path) -> dict[str, str]:
    return {m["codigo"]: m["uf"] for m in json.loads(caminho.read_text(encoding="utf-8"))["municipios"]}


def sorteados(codigos, quantos: int | None = None) -> list[str]:
    """Os mesmos municípios em qualquer execução. Sem `quantos`, todos, em ordem sorteada: o tempo medido não depende da UF."""
    lista = sorted(codigos)
    random.Random(SEMENTE).shuffle(lista)
    return lista[:quantos]


def baixar(args) -> None:
    api = siconfi.Api(siconfi.carregar_regras(), args.trabalho)
    codigos, inicio = args.codigos or sorteados(codigos_da_dtb(args.municipios), args.amostra), time.monotonic()

    def um(ano: int, codigo: str) -> bool:
        try:
            api.itens(args.tipo, ano, codigo)
        except (rede.ErroDeRede, siconfi.ErroDeContrato):
            return False                       # fica em indice.jsonl, e a próxima execução tenta de novo
        return True
    for ano in args.anos:
        with ThreadPoolExecutor(3) as executor:
            certos = 0
            for i, certo in enumerate(executor.map(lambda c, a=ano: um(a, c), codigos), 1):
                certos += certo
                if i % 1000 == 0 or i == len(codigos):
                    print(f"{args.tipo} {ano}: {certos} de {i} em {time.monotonic() - inicio:.0f} s", flush=True)


# --- Leitura do que foi baixado ------------------------------------------------------------------------------------


def respostas(trabalho: Path, tipo: str, ano: int):
    for arquivo in sorted((trabalho / f"{tipo}_{ano}").glob("*.json.gz")):
        yield arquivo.name[:7], json.loads(gzip.decompress(arquivo.read_bytes()))["items"]


def centavos(valor) -> int:
    return round(valor * 100)


def por_coluna(itens: list[dict], anexo: str, chave: str) -> dict[str, dict[str, int]]:
    saida = collections.defaultdict(dict)
    for i in itens:
        if i["anexo"].endswith(anexo):
            saida[i["coluna"]][i[chave]] = centavos(i["valor"])
    return saida


def contas_de(itens: list[dict]) -> tuple[dict, dict, dict]:
    return por_coluna(itens, "I-C", "cod_conta"), por_coluna(itens, "I-D", "cod_conta"), por_coluna(itens, "I-E", "conta")


def somar(contas: dict[str, int], padrao: str) -> int:
    return sum(v for c, v in contas.items() if re.fullmatch(padrao, c))


def quantis(valores: list, casas: int = 0) -> dict:
    v = sorted(valores)
    if not v:
        return {}
    arredondar = lambda x: round(x, casas) if casas else int(x)
    em = lambda p: arredondar(v[min(len(v) - 1, int(p * len(v)))])
    return {"minimo": em(0), "mediana": em(0.5), "p95": em(0.95), "p99": em(0.99), "maximo": arredondar(v[-1])}


# --- API -----------------------------------------------------------------------------------------------------------


def medir_api(trabalho: Path) -> dict:
    linhas = [json.loads(l) for l in (trabalho / "indice.jsonl").read_text(encoding="utf-8").splitlines()]
    dca = [l for l in linhas if l["tipo"] == "dca"]
    cheias = [l for l in dca if l["status"] == 200 and l["itens"]]
    saida = {"pedidos": len(linhas), "por_status": dict(collections.Counter(str(l["status"]) for l in linhas)),
             "falhas": dict(collections.Counter(re.sub(r"https?://\S+", "URL", l["erro"])[:90] for l in linhas if "erro" in l)),
             "maior_numero_de_tentativas": max(l["tentativa"] for l in linhas),
             "itens_por_declaracao": quantis([l["itens"] for l in cheias]), "bytes_por_declaracao": quantis([l["bytes"] for l in cheias]),
             "segundos_com_dado": quantis([l["segundos"] for l in cheias], 2),
             "segundos_vazia": quantis([l["segundos"] for l in dca if l["status"] == 200 and not l["itens"]], 2), "ano_inteiro": {}}
    for ano in COMPLETOS:
        do_ano = [l for l in dca if l["ano"] == ano]
        quando = sorted(datetime.strptime(l["quando"], "%Y-%m-%dT%H:%M:%SZ") for l in do_ano)
        # Uma execução interrompida deixa um buraco entre dois pedidos: ele não é tempo de trabalho.
        passos = [p for a, b in zip(quando, quando[1:]) if (p := (b - a).total_seconds()) < 120]
        saida["ano_inteiro"][str(ano)] = {"pedidos": len(do_ano), "minutos": round(sum(passos) / 60, 1), "segundos_entre_pedidos": round(statistics.mean(passos), 3),
                                          "gigabytes": round(sum(l.get("bytes", 0) for l in do_ano) / 1e9, 2)}
    return saida


# --- Cobertura -----------------------------------------------------------------------------------------------------


def wilson(certos: int, total: int) -> list[float]:
    """Intervalo de 95% de uma proporção medida em amostra, em %."""
    z, p = 1.96, certos / total
    centro, raio, base = p + z * z / (2 * total), z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)), 1 + z * z / total
    return [round(100 * (centro - raio) / base, 1), round(100 * (centro + raio) / base, 1)]


def medir_cobertura(trabalho: Path, ufs: dict[str, str]) -> dict:
    saida = {"completa": {}, "amostra": {}}
    for ano in COMPLETOS:
        com, sem, incompletas = [], [], []
        for codigo, itens in respostas(trabalho, "dca", ano):
            anexos = {i["anexo"][-3:] for i in itens}
            (com if {"I-C", "I-D", "I-E"} <= anexos else incompletas if itens else sem).append(codigo)
        entregue = {c: any(i["entregavel"] == DCA for i in itens) for c, itens in respostas(trabalho, "extrato", ano)}
        saida["completa"][str(ano)] = {
            "consultados": len(com) + len(sem) + len(incompletas), "com_os_tres_anexos": len(com), "sem_algum_dos_tres": incompletas,
            "sem_declaracao": len(sem), "sem_declaracao_por_uf": dict(collections.Counter(ufs[c] for c in sem).most_common()), "sem_declaracao_codigos": sem,
            "sem_declaracao_conferidos_no_extrato": sum(c in entregue for c in sem), "extrato_diz_entregue_e_a_api_nao_tem": [c for c in sem if entregue.get(c)]}
    for pasta in sorted(trabalho.glob("dca_*")):
        if (ano := int(pasta.name[4:])) in COMPLETOS:
            continue
        lidas = dict(respostas(trabalho, "dca", ano))
        com = sum(bool(i) for i in lidas.values())
        saida["amostra"][str(ano)] = {
            "sorteados": len(lidas), "com_declaracao": com, "pct": round(100 * com / len(lidas), 1), "intervalo_95_pct": wilson(com, len(lidas)),
            # Em 2013, parte dos municípios entregou o quadro antigo (QDCC), com outro nome de anexo.
            "com_anexo_sem_o_prefixo_dca": sum(any(not x["anexo"].startswith("DCA-") for x in i) for i in lidas.values())}
    return saida


# --- Contas --------------------------------------------------------------------------------------------------------


def identidades(receitas: dict, despesas: dict, funcoes: dict):
    """(nome, um lado, outro lado) de cada soma que deveria fechar."""
    for c in receitas.values():
        g = lambda k, c=c: c.get(k, 0)
        yield "receita: total = sem intra + intra", g("TotalReceitas"), g("ReceitasExcetoIntraOrcamentarias") + g("ReceitasIntraOrcamentarias")
        yield "receita: sem intra = correntes + capital", g("ReceitasExcetoIntraOrcamentarias"), g("RO1.0.0.0.00.0.0") + g("RO2.0.0.0.00.0.0")
        yield "receita: intra = contas 7 + 8", g("ReceitasIntraOrcamentarias"), g("RI7.0.0.0.00.0.0") + g("RI8.0.0.0.00.0.0")
        for t in ("RO1", "RO2", "RI7", "RI8"):
            yield "receita: categoria = soma das origens", g(f"{t}.0.0.0.00.0.0"), somar(c, rf"{t}\.[1-9]\.0\.0\.00\.0\.0")
        for o in "17":
            yield "receita: 1.1 e 1.7 = soma das espécies", g(f"RO1.{o}.0.0.00.0.0"), somar(c, rf"RO1\.{o}\.[1-9]\.0\.00\.0\.0")
    for coluna in ESTAGIOS.values():
        d, f = despesas.get(coluna, {}), funcoes.get(coluna, {})
        total = d.get("TotalDespesas", 0)
        yield "despesa: total = correntes + capital", total, d.get("DO3.0.00.00.00.00", 0) + d.get("DO4.0.00.00.00.00", 0)
        for t in "34":
            yield "despesa: categoria = soma dos grupos", d.get(f"DO{t}.0.00.00.00.00", 0), somar(d, rf"DO{t}\.[1-9]\.00\.00\.00\.00")
        for grupo in ("3.1", "3.2", "3.3", "4.4", "4.5", "4.6"):
            yield "despesa: grupo = soma das modalidades, com a intra", d.get(f"DO{grupo}.00.00.00.00", 0), somar(d, rf"D[OI]{re.escape(grupo)}\.(?!00)\d\d\.00\.00\.00")
        yield "despesa: total por natureza = total por função", total, f.get(SEM_INTRA, 0) + f.get(INTRA, 0)
        yield "função: sem intra = soma das funções", f.get(SEM_INTRA, 0), somar(f, r"\d\d - .+")
        de_funcao = collections.defaultdict(lambda: [0, 0])
        for conta, valor in f.items():
            if m := re.match(r"(\d\d) - |(\d\d)\.\d|FU(\d\d)", conta):
                de_funcao[m[1] or m[2] or m[3]][0 if m[1] else 1] += valor
        for a, b in de_funcao.values():
            yield "função = soma das subfunções", a, b
        yield NAO_E_REGRA, somar(d, r"DI\d\.\d\.\d\d\.00\.00\.00"), f.get(INTRA, 0)


def tabela_propria(receitas: dict, despesas: dict, funcoes: dict) -> dict[str, dict[str, int]]:
    """As colunas dos três Parquets, por outro caminho: líquida = bruta - deduções, e cada grupo menos a parte intraorçamentária dele."""
    bruta, deducoes = receitas.get(BRUTA, {}), [receitas.get(c, {}) for c in DEDUCOES]
    liquida = lambda *contas: sum(bruta.get(c, 0) - sum(d.get(c, 0) for d in deducoes) for c in contas)
    r = lambda *codigos: liquida(*(f"RO{c}{'.0' * (3 - c.count('.'))}.00.0.0" for c in codigos))
    tudo = "ReceitasExcetoIntraOrcamentarias"
    a = {"receita_total": liquida(tudo), "impostos": r("1.1.1"), "taxas": r("1.1.2", "1.1.3"), "contribuicoes": r("1.2"), "patrimonial": r("1.3"),
         "agropecuaria": r("1.4"), "industrial": r("1.5"), "servicos": r("1.6"), "transferencias_da_uniao": r("1.7.1"), "transferencias_dos_estados": r("1.7.2"),
         "outras_transferencias": r("1.7") - r("1.7.1", "1.7.2"), "outras_correntes": r("1.9"), "operacoes_de_credito": r("2.1"), "alienacao_de_bens": r("2.2"),
         "amortizacao_de_emprestimos": r("2.3"), "transferencias_de_capital": r("2.4"), "outras_de_capital": r("2.9"), "receita_bruta": bruta.get(tudo, 0),
         "deducao_fundeb": deducoes[0].get(tudo, 0), "deducao_transferencias": deducoes[1].get(tudo, 0), "outras_deducoes": deducoes[2].get(tudo, 0),
         "receita_intraorcamentaria": liquida("ReceitasIntraOrcamentarias")}
    b, c = {}, {}
    grupos = {"pessoal": "3.1", "juros": "3.2", "outras_correntes": "3.3", "investimentos": "4.4", "inversoes": "4.5", "amortizacao_da_divida": "4.6"}
    for estagio, coluna in ESTAGIOS.items():
        d, f = despesas.get(coluna, {}), funcoes.get(coluna, {})
        intra = {g: somar(d, rf"DI{re.escape(g)}\.\d\d\.00\.00\.00") for g in grupos.values()}
        b |= {f"despesa_total_{estagio}": d.get("TotalDespesas", 0), f"intraorcamentaria_{estagio}": sum(intra.values())}
        b |= {f"{nome}_{estagio}": d.get(f"DO{g}.00.00.00.00", 0) - intra[g] for nome, g in grupos.items()}
        c |= {f"despesa_total_{estagio}": d.get("TotalDespesas", 0), f"intraorcamentaria_{estagio}": f.get(INTRA, 0)}
        c |= {f"{k[:2]}_{estagio}": v for k, v in f.items() if re.match(r"\d\d - ", k)}
    return {n: {f"{k}_reais": v for k, v in t.items()} for n, t in (("receitas", a), ("despesas", b), ("funcoes", c))}


def medir_contas(trabalho: Path, ano: int) -> tuple[dict, dict]:
    """(o que se mediu nas contas de um ano, {município: as colunas dos Parquets, por conta própria}). Anexo que não veio não vira tabela."""
    quantas, falhas, contador = collections.Counter(), collections.defaultdict(list), collections.Counter()
    ingenua, certa, negativos, com_negativo = collections.Counter(), collections.Counter(), collections.Counter(), collections.defaultdict(set)
    proprias, por_pessoa, funcoes_vistas, sem_receita, longe = {}, [], set(), [], []
    for codigo, itens in respostas(trabalho, "dca", ano):
        uteis = [i for i in itens if i["anexo"][-3:] == "I-C" or i["anexo"][-3:] in ("I-D", "I-E") and i["coluna"] in ESTAGIOS.values()]
        if not uteis:
            continue
        contador["contas_repetidas"] += len(uteis) - len({(i["anexo"], i["coluna"], i["cod_conta"], i["conta"]) for i in uteis})
        for i in uteis:
            anexo, valor = i["anexo"][-3:], i["valor"]
            contador["valores_lidos"] += 1
            contador["zeros_escritos"] += valor == 0
            contador["fracoes_de_centavo"] += abs(valor * 100 - round(valor * 100)) > max(1e-6, abs(valor) * 1e-12)
            if valor < 0:
                negativos[f"{anexo}, {i['coluna']}"] += 1
                com_negativo[f"{anexo}, {i['coluna']}"].add(codigo)
            if i["coluna"] in (BRUTA, EMPENHADA):
                ingenua[anexo] += centavos(valor)
        receitas, despesas, funcoes = contas_de(itens)
        for nome, a, b in identidades(receitas, despesas, funcoes):
            quantas[nome] += 1
            if a != b:
                falhas[nome].append((codigo, a - b))
        total = {e: despesas.get(c, {}).get("TotalDespesas", 0) for e, c in ESTAGIOS.items()}
        certa["I-C"] += receitas.get(BRUTA, {}).get("TotalReceitas", 0)
        certa["I-D"] += total["empenhada"]
        certa["I-E"] += total["empenhada"]
        contador["liquidada_maior_que_empenhada"] += total["liquidada"] > total["empenhada"]
        contador["paga_maior_que_liquidada"] += total["paga"] > total["liquidada"]
        funcoes_vistas |= {k for c in ESTAGIOS.values() for k in funcoes.get(c, {}) if re.match(r"\d\d - ", k)}
        vieram = {i["anexo"][-3:] for i in uteis}
        proprias[codigo] = {n: t for n, t in tabela_propria(receitas, despesas, funcoes).items() if ANEXOS[n] in vieram}
        if "receitas" not in proprias[codigo]:
            continue
        receita = proprias[codigo]["receitas"]["receita_total_reais"]
        if receita <= 0:
            sem_receita.append(codigo)
        elif "despesas" in proprias[codigo] and not receita / 2 <= total["empenhada"] <= receita * 2:
            longe.append(codigo)
        if itens[0]["populacao"]:
            por_pessoa.append((round(receita / 100 / itens[0]["populacao"], 2), codigo))
    por_pessoa.sort()
    return {
        "municipios": len(proprias)} | dict(contador) | {"funcoes": len(funcoes_vistas),
        "identidades": {n: {"conferidas": q, "que_nao_fecham": len(falhas[n]), "municipios": len({c for c, _ in falhas[n]}),
                            "maior_diferenca_reais": max((abs(d) / 100 for _, d in falhas[n]), default=0)} for n, q in sorted(quantas.items())},
        "soma_de_todas_as_linhas": {a: {"total_certo_bilhoes": round(certa[a] / 1e11, 1), "somando_tudo_bilhoes": round(ingenua[a] / 1e11, 1),
                                        "vezes": round(ingenua[a] / certa[a], 2)} for a in ("I-C", "I-D", "I-E")},
        "negativos": {o: {"valores": n, "municipios": len(com_negativo[o])} for o, n in sorted(negativos.items())},
        "receita_total_zero_ou_negativa": sem_receita, "despesa_menor_que_a_metade_ou_maior_que_o_dobro_da_receita": longe,
        "receita_total_por_pessoa": quantis([v for v, _ in por_pessoa], 2) | {"menores": por_pessoa[:5], "maiores": por_pessoa[-5:]},
    }, proprias


def conferir_parquets(pasta: Path, ano: int, proprias: dict, ufs: dict[str, str]) -> dict:
    """Cada valor dos Parquets do pipeline contra a conta daqui."""
    partes = siconfi.carregar_regras()["tabelas"]["funcoes"]["partes"]
    numero = {f"{n}_{e}_reais": f"{p['contas'][0]}_{e}_reais" for n, p in partes.items() for e in ESTAGIOS}
    saida = {}
    for tabela in ("receitas", "despesas", "funcoes"):
        caminho, contagem = pasta / f"{tabela}_{ano}.parquet", collections.Counter()
        linhas = pq.read_table(caminho).to_pylist()
        for linha in linhas:
            minha = proprias.get(linha["codigo"], {}).get(tabela)
            for coluna in (c for c in linha if c.endswith("_reais")):
                valor = linha[coluna]
                if minha is None or valor is None:
                    contagem["nulos_dos_dois_lados" if minha is None and valor is None else "diferentes"] += 1
                else:
                    contagem["iguais" if centavos(valor) == minha.get(numero.get(coluna, coluna) if tabela == "funcoes" else coluna, 0) else "diferentes"] += 1
        saida[tabela] = {"linhas": len(linhas), "codigos_iguais_aos_da_dtb": [l["codigo"] for l in linhas] == sorted(ufs), "bytes": caminho.stat().st_size,
                         **{c: contagem[c] for c in ("iguais", "diferentes", "nulos_dos_dois_lados")}}
    return saida


# --- CAPAG ---------------------------------------------------------------------------------------------------------


def folha(z: zipfile.ZipFile, textos: list[str], nome: str, cabecalho: int | None):
    """As linhas de uma folha, como {cabeçalho: valor}, ou {letra da coluna: valor} sem cabeçalho. O leitor do pipeline só abre a primeira."""
    p = xlsx.PRINCIPAL
    destino = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    alvo = next(destino[f.get(xlsx.RELACAO + "id")] for f in ET.fromstring(z.read("xl/workbook.xml")).find(p + "sheets") if f.get("name") == nome)
    nomes = {}
    with z.open("xl/" + alvo.removeprefix("/xl/")) as aberto:
        for _, linha in ET.iterparse(aberto, events=("end",)):
            if linha.tag != p + "row":
                continue
            celulas, numero = {re.match("[A-Z]+", c.get("r"))[0]: xlsx._valor(c, textos) for c in linha.findall(p + "c")}, int(linha.get("r"))
            linha.clear()
            if cabecalho is None:
                yield celulas
            elif numero == cabecalho:
                nomes = celulas
            elif numero > cabecalho:
                # A folha pode repetir um cabeçalho mais à direita: vale o primeiro.
                saida = {}
                for letra, valor in celulas.items():
                    if nomes.get(letra) is not None:
                        saida.setdefault(nomes[letra], valor)
                yield saida


def ler_capag(caminho: Path) -> dict:
    codigo = "Código Município Completo"
    with zipfile.ZipFile(caminho) as z:
        textos = xlsx._textos(z)
        dados = {str(l["ID_ENTE"]): l for l in folha(z, textos, "Datalake", 1) if l.get("ID_ENTE")}
        previa = {str(l[codigo]): l for l in folha(z, textos, "Prévia da CAPAG", 3) if l.get(codigo)}
        indicador = {str(l[codigo]): l for l in folha(z, textos, "CAPAG Ano Base 2025", 4) if l.get(codigo)}
        # O rótulo "Data de atualização" e, na célula ao lado, o dia, no número do Excel.
        dia = next((v[i + 1] for l in folha(z, textos, "Ranking", None) for v in [list(l.values())] for i, x in enumerate(v) if x == "Data de atualização"), None)
    return {"dados": dados, "previa": previa, "indicador": indicador, "processada_em": (datetime(1899, 12, 30) + timedelta(days=dia)).strftime("%Y-%m-%d")}


def contas_da_planilha(linha: dict, ano: int) -> dict[str, int]:
    """{chave: centavos} de um ano da aba "Datalake", só as contas que a API também tem. Célula vazia, só com formatação, vale o mesmo que
    célula que não está lá: a planilha usa os dois jeitos para conta que a declaração não traz."""
    return {k[4:]: centavos(v) for k, v in linha.items() if k.startswith(str(ano)) and k[4:].startswith(COMUNS) and v is not None}


def conferir_capag(trabalho: Path, ano: int, capag: dict) -> dict:
    diferentes, municipios, contagem, presenca, so_na_planilha = [], set(), collections.Counter(), collections.Counter(), []
    entregas = {c: max((i["data_status"] for i in itens if i["entregavel"] == DCA), default="")[:10] for c, itens in respostas(trabalho, "extrato", ano)}
    for codigo, itens in respostas(trabalho, "dca", ano):
        if ano in COMPLETOS:
            possui = capag["previa"].get(codigo, {}).get(f"Possui DCA {ano}?", "fora da lista")
            presenca[f"API {'com' if itens else 'sem'}, planilha: {possui}"] += 1
            if itens and possui == "Não":
                contagem["entregues_depois"] += entregas.get(codigo, "") >= capag["processada_em"]
            elif not itens and possui == "Sim":
                so_na_planilha.append(codigo)
        minha = {i["cod_conta"] + i["coluna"] + i["conta"]: centavos(i["valor"]) for i in itens if i["anexo"][-3:] in ("I-C", "I-D")}
        dela = contas_da_planilha(capag["dados"].get(codigo, {}), ano)
        if not minha or not dela:
            continue
        contagem["municipios_comparados"] += 1
        for chave in {k for k in minha if k.startswith(COMUNS)} | set(dela):
            a, b = minha.get(chave, 0), dela.get(chave, 0)
            contagem["valores_iguais" if a == b else "valores_diferentes"] += 1
            if a != b:
                diferentes.append(abs(a - b))
                municipios.add(codigo)
    return {c: contagem[c] for c in ("municipios_comparados", "valores_iguais", "valores_diferentes")} | {
        "municipios_que_diferem": sorted(municipios), "deles_com_entrega_conhecida": sum(bool(entregas.get(c)) for c in municipios),
        "deles_mudados_no_dia_da_planilha_ou_depois": sum(entregas.get(c, "") >= capag["processada_em"] for c in municipios),
        "maior_diferenca_reais": max(diferentes, default=0) / 100, "presenca": dict(presenca), "entregues_no_dia_da_planilha_ou_depois": contagem["entregues_depois"],
        "so_na_planilha": so_na_planilha}


def refazer_poupanca(trabalho: Path, capag: dict) -> dict:
    """O indicador 2 da CAPAG refeito: despesa corrente empenhada sobre receita corrente menos deduções, com a intraorçamentária, em três anos com
    pesos 0,2, 0,3 e 0,5. 2024 e 2025 saem da API; 2023, baixado só em amostra, sai da planilha."""
    pesos, anos = {2023: 0.2, 2024: 0.3, 2025: 0.5}, collections.defaultdict(dict)
    for ano in COMPLETOS:
        for codigo, itens in respostas(trabalho, "dca", ano):
            receitas, despesas, _ = contas_de(itens)
            soma = lambda coluna: sum(receitas.get(coluna, {}).get(c, 0) for c in ("RO1.0.0.0.00.0.0", "RI7.0.0.0.00.0.0"))
            if soma(BRUTA):
                anos[codigo][ano] = (despesas.get(EMPENHADA, {}).get("DO3.0.00.00.00.00", 0), soma(BRUTA) - sum(map(soma, DEDUCOES)))
    for codigo, linha in capag["dados"].items():
        de_2023 = contas_da_planilha(linha, 2023)
        if receita := sum(v if BRUTA in k else -v for k, v in de_2023.items() if k[0] == "R"):
            anos[codigo][2023] = (sum(v for k, v in de_2023.items() if k[0] == "D"), receita)
    iguais, diferentes = 0, []
    for codigo, linha in capag["previa"].items():
        oficial = linha.get("Indicador 2")
        if linha.get("Origem da Nota Final") != "CAPAG Ano Base 2025" or not isinstance(oficial, (int, float)) or set(anos.get(codigo, {})) != set(pesos):
            continue
        meu = sum(p * anos[codigo][a][0] / anos[codigo][a][1] for a, p in pesos.items())
        if abs(meu - oficial) < 1e-9:
            iguais += 1
        else:
            diferentes.append(codigo)
    return {"municipios": iguais + len(diferentes), "iguais": iguais, "diferentes": len(diferentes),
            "diferentes_com_deducao_negativa": sum(capag["previa"][c].get("Dedução Negativa") == "Sim" for c in diferentes), "codigos_diferentes": sorted(diferentes)[:80]}


# --- Retificação ---------------------------------------------------------------------------------------------------


def medir_retificacao(trabalho: Path, sorteio: set[str]) -> dict:
    saida = {}
    for ano in COMPLETOS:
        entregas = [[i for i in itens if i["entregavel"] == DCA] for codigo, itens in respostas(trabalho, "extrato", ano) if codigo in sorteio]
        entregas = [e for e in entregas if e]
        if not entregas:
            continue
        datas = sorted(max(i["data_status"] for i in e)[:10] for e in entregas)
        saida[str(ano)] = {"sorteados_com_entrega": len(entregas), "linhas_por_municipio": dict(collections.Counter(str(len(e)) for e in entregas)),
                           "situacao": dict(collections.Counter(e[0]["status_relatorio"] for e in entregas)),
                           "ultima_mudanca": {"primeira": datas[0], "mediana": statistics.median_low(datas), "ultima": datas[-1]},
                           "mudaram_depois_de_30_de_abril": sum(d > f"{ano + 1}-04-30" for d in datas), "mudaram_nos_90_dias_antes_da_medicao": sum(d >= "2026-09-26" for d in datas)}
    return saida


def medir(args) -> None:
    ufs, capag = codigos_da_dtb(args.municipios), ler_capag(args.capag)
    resultado = {"medido_em": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "rotas": ROTAS,
                 "licenca": {"id": "odc-odbl", "nome": "Open Data Commons Open Database License (ODbL)",
                             "onde": "metadados dos conjuntos api-dca-entes, api-extrato-entes, api-tabela-entes e capag-municipios, no Tesouro Transparente"},
                 "api": medir_api(args.trabalho), "cobertura": medir_cobertura(args.trabalho, ufs), "contas": {}, "parquets": {}}
    for ano in COMPLETOS:
        resultado["contas"][str(ano)], proprias = medir_contas(args.trabalho, ano)
        resultado["parquets"][str(ano)] = conferir_parquets(args.parquets, ano, proprias, ufs)
    resultado["capag"] = {
        "planilha": args.capag.name, "bytes": args.capag.stat().st_size, "sha256": rede.sha256(args.capag.read_bytes()), "processada_em": capag["processada_em"],
        "marcados_com_deducao_negativa": sum(l.get("Dedução Negativa") == "Sim" for l in capag["previa"].values()),
        "anos": {str(a): conferir_capag(args.trabalho, a, capag) for a in range(2021, 2026)}, "poupanca_corrente_refeita": refazer_poupanca(args.trabalho, capag)}
    resultado["retificacao"] = medir_retificacao(args.trabalho, set(sorteados(ufs, 400)))
    args.saida.write_text(json.dumps(resultado, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{args.saida}: {args.saida.stat().st_size} bytes")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="comando", required=True)
    p = sub.add_parser("baixar")
    p.add_argument("--municipios", type=Path, required=True)
    p.add_argument("--trabalho", type=Path, required=True)
    p.add_argument("--anos", type=int, nargs="+", required=True)
    p.add_argument("--amostra", type=int)
    p.add_argument("--codigos", nargs="+", metavar="CODIGO", help="só estes municípios, em vez do sorteio")
    p.add_argument("--tipo", choices=("dca", "extrato"), default="dca")
    p = sub.add_parser("medir")
    for nome in ("--municipios", "--trabalho", "--capag", "--parquets", "--saida"):
        p.add_argument(nome, type=Path, required=True)
    args = parser.parse_args(argv)
    {"baixar": baixar, "medir": medir}[args.comando](args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
