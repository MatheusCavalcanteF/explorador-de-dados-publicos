"""F4: o que as tabelas 5457 (Produção Agrícola Municipal, PAM) e 3939 (Pesquisa da Pecuária Municipal, PPM) do IBGE trazem de
fato, antes do contrato.

Responde: que rotas oficiais e sem chave existem, até que ano cada uma vai e se responde desta máquina; as variáveis, as
unidades e a data de modificação de cada ano; quantos municípios a tabela tem por ano, contra a DTB; onde há um sinal no
lugar do número (`-`, `..`, `...`, `X`) e onde há zero escrito; se a soma dos municípios dá o total de cada UF e do Brasil, e
por quanto não dá; onde a área colhida passa da plantada, ou uma parte do rebanho passa do total dele; que produtos da PAM
somam a maior parte do valor da produção; e quanto pesam os Parquets.

E confere a API v3 de agregados (servicodados.ibge.gov.br), de onde os valores saem, com três fontes:
- a API da SIDRA (apisidra.ibge.gov.br): 60 municípios sorteados, o Brasil e as UFs, em todos os anos, produtos e variáveis,
  célula a célula, com os sinais. É o mesmo banco por outra porta: confere a leitura, não o dado;
- as planilhas da PAM 2016 que o IBGE publicou em ftp.ibge.gov.br, a última edição que está lá: todos os municípios
  produtores dos produtos escolhidos. São um arquivo à parte, e dizem a unidade de cada produto no cabeçalho;
- o Ipeadata, do Ipea, que republica o rebanho bovino e a quantidade de soja: todos os municípios, de 2013 em diante.

Grava só metadados, contagens e somas de UF ou Brasil. De município, só o código dos que faltam e as células em que a parte
passa do total. Não usa pipeline/agropecuaria.py.

Uso, da raiz do repositório, com a lista de municípios da coleta do IBGE. O que já está em PASTA não é pedido de novo; sem
nada nela, são 106 pedidos e cerca de 28 minutos:
    python docs/medicoes/scripts/medir_agropecuaria.py --municipios build/coleta/ibge.json --trabalho PASTA \\
        --saida docs/medicoes/resultados/agropecuaria_pam_ppm.json
"""
import argparse
import collections
import gzip
import io
import json
import random
import re
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import pyarrow as pa
import pyarrow.parquet as pq

RAIZ = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(RAIZ))
from pipeline import dtb, ibge_ftp, rede  # noqa: E402

V3 = "https://servicodados.ibge.gov.br/api/v3/agregados"
SIDRA = "https://apisidra.ibge.gov.br/values"
FTP = "https://ftp.ibge.gov.br"
PASTA_PAM = FTP + "/Producao_Agricola/Producao_Agricola_Municipal_%5Banual%5D/"
PASTA_PPM = FTP + "/Producao_Pecuaria/Producao_da_Pecuaria_Municipal/"
IPEADATA = "http://www.ipeadata.gov.br/api/odata4"
PLANILHAS_2016 = {t: f"{PASTA_PAM}2016/ods/lavouras_{t}_2016_ods_20190903.zip" for t in ("temporarias", "permanentes")}

ANOS = range(2013, 2026)
SINAIS = ("-", "..", "...", "X")
PPM = {"tabela": 3939, "classe": 79, "variaveis": {"105": "cabecas"}}
PARTES_DO_REBANHO = {"32795": "32794", "32793": "32796"}        # matrizes de suínos e galinhas, e o total de cada uma
PAM = {"tabela": 5457, "classe": 782,
       "variaveis": {"8331": "area_plantada_ha", "216": "area_colhida_ha", "214": "quantidade_t", "215": "valor_mil_reais"}}
RENDIMENTO = "112"
ARREDONDADAS = {"valor_mil_reais"}      # em cada município, para mil reais: a soma pode diferir do total em meio por parcela
# Categorias que são a soma de outras ou parte de outra, e as que têm asterisco no nome (unidade em mil frutos).
CAFE, PARTES_DO_CAFE = "40139", ("40140", "40141")
# Os 16 de maior valor em 2025 entre os que vêm em toneladas e não são parte de outro: a própria medição confere a lista.
PRODUTOS = {"40124": "Soja", "40122": "Milho", "40106": "Cana-de-açúcar", "40139": "Café - Total", "40099": "Algodão herbáceo",
            "40151": "Laranja", "40102": "Arroz", "40119": "Mandioca", "40136": "Banana", "40113": "Fumo", "40138": "Cacau",
            "40126": "Tomate", "40112": "Feijão", "40274": "Uva", "45982": "Açaí", "40127": "Trigo"}
TODOS = "N1[all]|N3[all]|N6[all]"


class Fonte:
    """Pedidos com cópia local: o corpo como veio e, ao lado, URL, status, segundos, bytes, Last-Modified e SHA-256."""

    def __init__(self, trabalho: Path):
        self.trabalho, self.fichas = trabalho, {}

    def __call__(self, nome: str, url: str) -> bytes:
        arquivo, ficha = self.trabalho / nome, self.trabalho / (nome + ".meta.json")
        if not ficha.exists():
            # Com o pedido de gzip, a v3 manda oito vezes menos bytes; sem ele, manda o JSON inteiro.
            r = rede.pedir(url, cabecalhos={"Accept-Encoding": "gzip"}, tempo=300, descomprimir=False)
            if r.status != 200:
                raise SystemExit(f"HTTP {r.status} em {url}")
            self.trabalho.mkdir(parents=True, exist_ok=True)
            arquivo.write_bytes(r.corpo)
            ficha.write_text(json.dumps({"url": url, "segundos": round(r.segundos, 2), "bytes_na_rede": len(r.corpo),
                                         "last_modified": r.cabecalho("Last-Modified")}), encoding="utf-8")
            print(nome, len(r.corpo), round(r.segundos, 1), flush=True)
            time.sleep(0.5)
        corpo = arquivo.read_bytes()
        corpo = gzip.decompress(corpo) if corpo[:2] == b"\x1f\x8b" else corpo
        self.fichas[nome] = json.loads(ficha.read_text(encoding="utf-8")) | {"bytes": len(corpo), "sha256": rede.sha256(corpo)}
        return corpo


def url_v3(t: dict, periodos: str, variaveis: str, categorias: str, locais: str = TODOS) -> str:
    q = lambda s: quote(s, safe=",")
    return f"{V3}/{t['tabela']}/periodos/{q(periodos)}/variaveis/{q(variaveis)}?localidades={q(locais)}&classificacao={q(str(t['classe']) + '[' + categorias + ']')}"


def celulas(corpo: bytes):
    """(variável, unidade, categoria, nome da categoria, nível, local, ano, texto do valor)"""
    for v in json.loads(corpo):
        for r in v["resultados"]:
            ((categoria, nome),) = r["classificacoes"][0]["categoria"].items()
            for s in r["series"]:
                for ano, texto in s["serie"].items():
                    yield v["id"], v["unidade"], categoria, nome, s["localidade"]["nivel"]["id"], s["localidade"]["id"], int(ano), texto


def numero(texto: str) -> int | None:
    return int(texto) if re.fullmatch(r"\d+", texto) else None


def alcance() -> dict:
    """Se cada rota responde desta máquina, com um pedido pequeno, e até que ano as duas pastas do FTP vão."""
    saida = {}
    for nome, url in {
        "servicodados_v3": f"{V3}/3939/periodos/2025/variaveis/105?localidades=N6%5B3548500%5D&classificacao=79%5B2670%5D",
        "apisidra": f"{SIDRA}/t/3939/n6/3548500/v/105/p/2025/c79/2670",
        "ftp_pam": PASTA_PAM, "ftp_ppm": PASTA_PPM,
        "ipeadata": f"{IPEADATA}/Metadados('QUANTBOVINOS')",
    }.items():
        try:
            r = rede.pedir(url, tentativas=1, tempo=60)
            saida[nome] = {"url": url, "status": r.status, "segundos": round(r.segundos, 2), "servidor": r.cabecalho("Server")}
            if nome.startswith("ftp"):
                saida[nome]["ultimo_ano"] = max(re.findall(r'href="(\d{4})/?"', r.corpo.decode("latin-1")))
                saida[nome]["avisos"] = re.findall(r'href="([^"]+\.(?:pdf|txt))"', r.corpo.decode("latin-1"))
        except rede.ErroDeRede as e:
            saida[nome] = {"url": url, "erro": str(e)}
    return saida


def tabela_por_ano(cel: dict, t: dict, categorias: dict, municipios: dict) -> dict:
    """Por ano: cobertura contra a DTB, sinais e zeros por variável, e a soma dos municípios contra a UF e o Brasil. Onde há `X`
    entre os municípios, a soma do que se vê fica abaixo do total, e isso não é arredondamento: vai em com_sigilo, à parte.
    cel: {(variável, categoria, nível, local, ano): texto}"""
    saida = {}
    por_ano = collections.defaultdict(dict)
    for (v, c, nivel, local, ano), texto in cel.items():
        por_ano[ano][v, c, nivel, local] = texto
    for ano, valores in sorted(por_ano.items()):
        dela = {l for _, _, n, l in valores if n == "N6"}
        ficha = {"municipios": len(dela), "da_dtb_fora_da_tabela": sorted(set(municipios) - dela), "fora_da_dtb": sorted(dela - set(municipios)),
                 "ufs": len({l for _, _, n, l in valores if n == "N3"})}
        celulas_ = {l: [] for l in dela}
        for (_, _, n, l), texto in valores.items():
            if n == "N6":
                celulas_[l].append(texto)
        ficha["so_com_reticencias"] = sorted(l for l, x in celulas_.items() if set(x) == {"..."})
        ficha["variaveis"] = {}
        for v, nome in t["variaveis"].items():
            sinais, por_categoria, piores = collections.Counter(), {}, {"brasil": (0, None), "uf": (0, None)}
            folga_maxima, com_sigilo, contraditorios = 0.0, 0, []
            for c in categorias:
                municipais = {l: valores[v, c, "N6", l] for l in dela if (v, c, "N6", l) in valores}
                nums = {l: n for l, x in municipais.items() if (n := numero(x)) is not None}
                sinais.update("0" if x == "0" else "numero" if numero(x) is not None else x if x in SINAIS else f"outro: {x}" for x in municipais.values())
                brasil = valores.get((v, c, "N1", "1"))
                por_categoria[c] = {"brasil": brasil, "municipios_com_numero": sum(n > 0 for n in nums.values())}
                if "X" in municipais.values():
                    por_categoria[c]["com_X"] = sum(x == "X" for x in municipais.values())
                em_sigilo = {l[:2] for l, x in municipais.items() if x == "X"}
                somas, contagem = collections.Counter(), collections.Counter()
                for l, n in nums.items():
                    somas[l[:2]] += n
                    contagem[l[:2]] += 1
                pares = [("brasil", "1", sum(nums.values()), len(nums), brasil)]
                pares += [("uf", uf, somas[uf], contagem[uf], valores.get((v, c, "N3", uf))) for uf in dtb.UFS]
                for nivel, local, soma, quantos, oficial in pares:
                    n = numero(oficial or "")
                    sigilo = bool(em_sigilo) if nivel == "brasil" else local in em_sigilo
                    if n is None:
                        # Total com sinal: só com sigilo pode haver número, mesmo zero, nos municípios.
                        if (quantos and not sigilo) or sigilo != (oficial == "X"):
                            contraditorios.append(f"{c}/{local}: total {oficial!r}, {quantos} municípios com número, que somam {soma}")
                        continue
                    if sigilo:
                        com_sigilo += 1
                        if 2 * (soma - n) > (quantos + 1 if nome in ARREDONDADAS else 0):
                            contraditorios.append(f"{c}/{local}: total {n}, e o que se vê soma {soma}")
                        continue
                    if not quantos:
                        contraditorios.append(f"{c}/{local}: total {n}, e nenhum município com número")
                        continue
                    if abs(n - soma) > piores[nivel][0]:
                        piores[nivel] = (abs(n - soma), f"{c}/{local}")
                    if n != soma:
                        # Quanto do arredondamento possível (meio por parcela, mais meio do total) a diferença usa.
                        folga_maxima = max(folga_maxima, abs(n - soma) / (0.5 * (quantos + 1)))
            ficha["variaveis"][nome] = {"celulas": dict(sorted(sinais.items())), "maior_diferenca_brasil": piores["brasil"][0], "maior_diferenca_uf": piores["uf"][0],
                                        "onde": [p[1] for p in piores.values() if p[1]], "da_folga_do_arredondamento": round(folga_maxima, 3),
                                        "somas_com_sigilo": com_sigilo, "totais_que_contradizem_os_municipios": contraditorios, "categorias": por_categoria}
        saida[str(ano)] = ficha
    return saida


def maiores_que_o_total(cel: dict, pares: list[tuple]) -> list[dict]:
    """Onde o primeiro de cada par, ((variável, categoria), (variável, categoria)), passa do segundo, no mesmo lugar e ano. `-`
    é zero, e os outros sinais não dizem quanto é."""
    quanto = lambda texto: 0 if texto == "-" else numero(texto)
    achados, todo_de = [], dict(pares)
    for (v, c, nivel, local, ano), texto in cel.items():
        if todo := todo_de.get((v, c)):
            total = cel[*todo, nivel, local, ano]
            if None not in (a := quanto(texto), b := quanto(total)) and a > b:
                achados.append({"variavel": v, "categoria": c, "ano": ano, "lugar": local, "parte": texto, "total": total})
    return sorted(achados, key=lambda x: (x["ano"], x["categoria"], x["lugar"]))


def linhas_mistas(cel: dict, variaveis: dict) -> dict:
    """Que combinações de número e sinal cada linha (produto, município, ano) da PAM tem, na ordem das variáveis."""
    linhas = collections.defaultdict(dict)
    for (v, c, nivel, local, ano), texto in cel.items():
        if nivel == "N6" and v in variaveis:
            linhas[c, local, ano][v] = "0" if texto == "0" else "n" if numero(texto) is not None else texto
    conta = collections.Counter(" ".join(l[v] for v in variaveis) for l in linhas.values())
    return {"ordem": list(variaveis.values()), "n": "número maior que zero", "combinacoes": dict(conta.most_common())}


def tamanhos(cel: dict, t: dict, categorias, colunas_de_valor: list[str]) -> dict:
    """Bytes do Parquet sem compressão, o formato do site, e com o gzip do host: um arquivo só, um só sem as linhas que têm
    apenas `-`, e um por categoria. Uma linha por categoria, ano e município."""
    ordem = {c: i for i, c in enumerate(categorias)}
    linhas = collections.defaultdict(dict)
    for (v, c, nivel, local, ano), texto in cel.items():
        if nivel == "N6" and c in ordem and t["variaveis"].get(v) in colunas_de_valor:
            linhas[ordem[c], ano, local][t["variaveis"][v]] = texto
    chaves = sorted(linhas)

    def gravar(k: list) -> dict:
        dados = {"categoria": pa.array([str(x[0]) for x in k]), "codigo": pa.array([x[2] for x in k]), "ano": pa.array([x[1] for x in k], pa.int16())}
        for coluna in colunas_de_valor:
            dados[coluna] = pa.array([numero(linhas[x][coluna]) for x in k], pa.int32())
        dados["sinal"] = pa.array([next((s for s in linhas[x].values() if numero(s) is None), None) for x in k], pa.string())
        corpo = io.BytesIO()
        pq.write_table(pa.table(dados), corpo, compression="NONE")
        return {"linhas": len(k), "bytes": len(corpo.getvalue()), "gzip": len(gzip.compress(corpo.getvalue(), 6))}

    partes = [gravar([x for x in chaves if x[0] == i]) for i in ordem.values()]
    return {"um_arquivo": gravar(chaves), "um_arquivo_sem_as_linhas_so_de_traco": gravar([x for x in chaves if set(linhas[x].values()) != {"-"}]),
            "um_por_categoria": {"arquivos": len(partes)} | {c: sum(p[c] for p in partes) for c in ("linhas", "bytes", "gzip")}
            | {"maior_bytes": max(p["bytes"] for p in partes), "maior_gzip": max(p["gzip"] for p in partes)}}


def conferir_sidra(fonte: Fonte, cel: dict, t: dict, categorias, amostra: list[str]) -> dict:
    conta, exemplos = collections.Counter(), []
    lugares = {"n1/all/n3/all": "brasil_ufs", f"n6/{','.join(amostra)}": "amostra"}
    for lugar, rotulo in lugares.items():
        corpo = fonte(f"sidra_{t['tabela']}_{rotulo}.json", f"{SIDRA}/t/{t['tabela']}/{lugar}/v/{','.join(t['variaveis'])}/p/{ANOS[0]}-{ANOS[-1]}/c{t['classe']}/{','.join(categorias)}")
        for linha in json.loads(corpo)[1:]:
            chave = (linha["D2C"], linha["D4C"], {"1": "N1", "3": "N3", "6": "N6"}[linha["NC"]], linha["D1C"], int(linha["D3C"]))
            nosso = cel.get(chave)
            igual = nosso == linha["V"]
            conta[rotulo + ("_iguais" if igual else "_diferentes")] += 1
            conta[rotulo + "_sinais_conferidos"] += igual and numero(nosso) is None
            if not igual and len(exemplos) < 10:
                exemplos.append(f"{chave}: v3 {nosso!r}, sidra {linha['V']!r}")
    return dict(sorted(conta.items())) | {"exemplos": exemplos}


def conferir_planilhas_2016(fonte: Fonte, cel: dict, nomes: dict) -> dict:
    """As tabelas 18 e 20 da PAM 2016: cada município produtor com "Nome - UF", área colhida, quantidade e valor. O nome sai da
    própria v3, então município com grafia diferente nas duas aparece em `sem_par`, com o nome."""
    arquivos = {}
    for tipo, tabela in (("temporarias", "Tab18_"), ("permanentes", "Tab20_")):
        with zipfile.ZipFile(io.BytesIO(fonte(f"pam2016_{tipo}.zip", PLANILHAS_2016[tipo]))) as z:
            arquivos |= {m.split(tabela)[1].removesuffix(".ods"): z.read(m) for m in z.namelist() if tabela in m}
    planilha = {"40124": "Soja", "40122": "Milho", "40106": "Cana-de-acucar", "40139": "Cafe - Total", "40099": "Algodao herbaceo", "40151": "Laranja",
                "40102": "Arroz", "40119": "Mandioca", "40136": "Banana", "40113": "Fumo", "40138": "Cacau", "40126": "Tomate", "40112": "Feijao",
                "40274": "Uva", "40127": "Trigo"}
    codigo = {n: c for c, n in nomes.items()}
    saida = {"arquivos": {t: u for t, u in PLANILHAS_2016.items()}, "sem_tabela": sorted(PRODUTOS[c] for c in PRODUTOS if c not in planilha), "produtos": {}}
    cabecalho = lambda corpo: next(l for l in ibge_ftp.folhas_ods(corpo, "PAM 2016")[0][1] if l[0].startswith("Brasil\n"))
    limpar = lambda s: " ".join(s.split())
    saida["unidade_do_abacaxi"] = [limpar(c) for c in cabecalho(arquivos["Abacaxi"])[1:4]]
    saida["unidade_do_coco"] = [limpar(c) for c in cabecalho(arquivos["Coco-da-baia"])[1:4]]
    for c, nome in planilha.items():
        folha = ibge_ftp.folhas_ods(arquivos[nome], nome)[0][1]
        topo = [limpar(x) for x in cabecalho(arquivos[nome])]
        onde = {"216": topo.index(next(x for x in topo if x.startswith("Área"))), "214": topo.index("Quantidade produzida (t)"), "215": topo.index("Valor (1 000 R$)")}
        conta, sem_par, vistos = collections.Counter(), [], set()
        for linha in folha:
            if not re.search(r" - [A-Z]{2}$", linha[0]) or len(linha) <= max(onde.values()):
                continue
            local = codigo.get(linha[0])
            if local is None:
                sem_par.append(linha[0])
                continue
            vistos.add(local)
            for v, i in onde.items():
                texto = re.sub(r"\s", "", linha[i])
                conta["iguais" if cel.get((v, c, "N6", local, 2016)) == texto else "diferentes"] += 1
        com_producao = {l for (v, k, n, l, a), x in cel.items() if (v, k, n, a) == ("214", c, "N6", 2016) and (numero(x) or 0) > 0}
        saida["produtos"][PRODUTOS[c]] = {"municipios": len(vistos), **conta, "sem_par_pelo_nome": sorted(sem_par), "produtores_so_na_v3": len(com_producao - vistos - {codigo.get(s) for s in sem_par})}
    return saida


def conferir_ipeadata(fonte: Fonte, cel: dict, serie: str, variavel: str, categoria: str) -> dict:
    deles = {}
    for x in json.loads(fonte(f"ipea_{serie}.json", f"{IPEADATA}/ValoresSerie(SERCODIGO='{serie}')"))["value"]:
        if x["NIVNOME"] == "Municípios" and int(x["VALDATA"][:4]) in ANOS and x["VALVALOR"] is not None:
            deles[int(x["VALDATA"][:4]), x["TERCODIGO"]] = x["VALVALOR"]
    por_ano = {}
    for ano in ANOS:
        nossos = {l: numero(x) for (v, c, n, l, a), x in cel.items() if (v, c, n, a) == (variavel, categoria, "N6", ano)}
        conta = collections.Counter({"iguais": 0, "diferentes": 0})
        for l in {l for l, n in nossos.items() if n} | {l for a, l in deles if a == ano}:
            nosso, dele = nossos.get(l), deles.get((ano, l))
            conta["so_na_v3" if dele is None else "so_no_ipeadata" if nosso is None else "iguais" if nosso == dele else "diferentes"] += 1
        por_ano[str(ano)] = dict(conta)
    return por_ano


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--municipios", type=Path, required=True)
    p.add_argument("--trabalho", type=Path, required=True)
    p.add_argument("--saida", type=Path, required=True)
    args = p.parse_args()
    municipios = {m["codigo"]: m["uf"] for m in json.loads(args.municipios.read_text(encoding="utf-8"))["municipios"]}
    fonte = Fonte(args.trabalho)

    # --- Metadados
    tabelas = {}
    for sigla, t in (("pam", PAM), ("ppm", PPM)):
        meta = json.loads(fonte(f"{sigla}_metadados.json", f"{V3}/{t['tabela']}/metadados"))
        periodos = json.loads(fonte(f"{sigla}_periodos.json", f"{V3}/{t['tabela']}/periodos"))
        (classe,) = meta["classificacoes"]
        tabelas[sigla] = {"tabela": meta["id"], "nome": meta["nome"], "pesquisa": meta["pesquisa"], "periodos": [periodos[0]["id"], periodos[-1]["id"]],
                          "modificacao": {x["id"]: x["modificacao"] for x in periodos if int(x["id"]) in ANOS},
                          "variaveis": {str(v["id"]): {"nome": v["nome"], "unidade": v["unidade"]} for v in meta["variaveis"]},
                          "classificacao": {"id": classe["id"], "nome": classe["nome"]}, "categorias": {str(c["id"]): c["nome"] for c in classe["categorias"]}}

    # --- PPM: todas as categorias, um ano por pedido. PAM: 2025 inteiro, 3 produtos por pedido, e os 16 em todos os anos, 4 por pedido
    ppm, pam, pam_2025, unidades, nomes = {}, {}, {}, collections.defaultdict(set), {}
    for ano in ANOS:
        for v, u, c, _, n, l, a, x in celulas(fonte(f"ppm_{ano}.json", url_v3(PPM, str(ano), "105", "all"))):
            ppm[v, c, n, l, a] = x
            unidades["ppm", v].add(u)
    todas = list(tabelas["pam"]["categorias"])
    for i in range(0, len(todas), 3):
        corpo = fonte(f"pam_2025_{i:02d}.json", url_v3(PAM, "2025", "|".join([*PAM["variaveis"], RENDIMENTO]), ",".join(todas[i:i + 3])))
        for v, u, c, _, n, l, a, x in celulas(corpo):
            pam_2025[v, c, n, l, a] = x
            unidades["pam_2025", v].add(u)
    produtos = list(PRODUTOS)
    for ano in ANOS:
        for i in range(0, len(produtos), 4):
            corpo = fonte(f"pam_{ano}_escolhidos_{i:02d}.json", url_v3(PAM, str(ano), "|".join(PAM["variaveis"]), ",".join(produtos[i:i + 4])))
            for bloco in json.loads(corpo):
                for s in bloco["resultados"][0]["series"]:
                    if s["localidade"]["nivel"]["id"] == "N6":
                        nomes[s["localidade"]["id"]] = s["localidade"]["nome"]
            for v, u, c, _, n, l, a, x in celulas(corpo):
                pam[v, c, n, l, a] = x
                unidades["pam", v].add(u)

    # --- Que produtos: o valor da produção de 2025
    valor = {c: numero(pam_2025["215", c, "N1", "1", 2025]) or 0 for c in todas}
    total = valor["0"]
    nome = tabelas["pam"]["categorias"]
    candidatos = sorted((c for c in todas if c != "0" and c not in PARTES_DO_CAFE and "*" not in nome[c]), key=lambda c: -valor[c])
    if set(candidatos[:len(PRODUTOS)]) != set(PRODUTOS):
        raise SystemExit(f"os {len(PRODUTOS)} de maior valor não são os escolhidos: {[nome[c] for c in candidatos[:len(PRODUTOS)]]}")
    partes = sum(valor[c] for c in PARTES_DO_CAFE)
    produz = lambda c: sum((numero(x) or 0) > 0 for (v, k, n, _, _), x in pam_2025.items() if (v, k, n) == ("214", c, "N6"))
    ranking = [{"id": c, "nome": nome[c], "valor_mil_reais": valor[c], "pct_do_total": round(100 * valor[c] / total, 2), "municipios_com_producao": produz(c)} for c in candidatos[:20]]

    # --- Rendimento = quantidade / área colhida, com a folga do arredondamento, em 2025
    rendimento = {}
    for rotulo, cats in (("em_toneladas", produtos), ("com_asterisco", [c for c in todas if "*" in nome[c]])):
        conta = collections.Counter()
        for (v, c, n, l, a), x in pam_2025.items():
            if v == RENDIMENTO and c in cats and numero(x) is not None:
                area, q = (numero(pam_2025[k, c, n, l, a]) for k in ("216", "214"))
                conta["fecha" if area and q is not None and abs(q * 1000 / area - int(x)) <= 0.5 * 1000 / area * (1 + q / area) + 0.5 else "nao_fecha"] += 1
        rendimento[rotulo] = dict(conta)

    amostra = sorted(random.Random(5457).sample(sorted({l for _, _, n, l, _ in pam if n == "N6"}), 60))
    escolhidas = ["area_plantada_ha", "area_colhida_ha", "quantidade_t", "valor_mil_reais"]
    resultado = {
        "medido_em": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "alcance_desta_maquina": alcance(), "tabelas": tabelas, "municipios_da_dtb": len(municipios),
        "unidades_na_resposta": {" ".join(k): sorted(map(str, u)) for k, u in sorted(unidades.items())},
        "produtos": {"total_do_valor_2025": total, "cafe_total_menos_arabica_e_canephora": valor[CAFE] - partes, "com_asterisco": {c: nome[c] for c in todas if "*" in nome[c]},
                     "escolhidos": len(PRODUTOS), "escolhidos_pct_do_valor": round(100 * sum(valor[c] for c in PRODUTOS) / total, 2), "ranking_20": ranking},
        "pam_2025_todos_os_produtos": tabela_por_ano(pam_2025, PAM, {c: nome[c] for c in todas}, municipios),
        "rendimento_2025": rendimento,
        "ppm": tabela_por_ano(ppm, PPM, tabelas["ppm"]["categorias"], municipios),
        "pam": tabela_por_ano(pam, PAM, PRODUTOS, municipios),
        "maiores_que_o_total": {"ppm": maiores_que_o_total(ppm, [(("105", p), ("105", t)) for p, t in PARTES_DO_REBANHO.items()]),
                                "pam_colhida_acima_da_plantada": maiores_que_o_total(pam, [(("216", c), ("8331", c)) for c in produtos])},
        "linhas_da_pam": linhas_mistas(pam, PAM["variaveis"]),
        "parquet": {"ppm": tamanhos(ppm, PPM, tabelas["ppm"]["categorias"], ["cabecas"]),
                    "pam_4_variaveis": tamanhos(pam, PAM, PRODUTOS, escolhidas), "pam_sem_area_plantada": tamanhos(pam, PAM, PRODUTOS, escolhidas[1:])},
        "sidra": {"municipios_sorteados": len(amostra), "ppm": conferir_sidra(fonte, ppm, PPM, list(tabelas["ppm"]["categorias"]), amostra),
                  "pam": conferir_sidra(fonte, pam, PAM, produtos, amostra)},
        "planilhas_pam_2016": conferir_planilhas_2016(fonte, pam, nomes),
        "ipeadata": {"bovinos": conferir_ipeadata(fonte, ppm, "QUANTBOVINOS", "105", "2670"), "soja_quantidade": conferir_ipeadata(fonte, pam, "QUANTPRODSOJA", "214", "40124")},
    }
    v3 = [f for n, f in fonte.fichas.items() if n.startswith(("pam_20", "ppm_20"))]
    resultado["pedidos_v3"] = {"pedidos": len(v3), "segundos": round(sum(f["segundos"] for f in v3), 1), "mais_lento_s": max(f["segundos"] for f in v3),
                               "bytes_na_rede": sum(f["bytes_na_rede"] for f in v3), "bytes": sum(f["bytes"] for f in v3)}
    resultado["arquivos"] = {n: f for n, f in fonte.fichas.items() if not n.startswith(("pam_20", "ppm_20"))}
    args.saida.write_text(json.dumps(resultado, ensure_ascii=False, indent=1, allow_nan=False) + "\n", encoding="utf-8", newline="\n")
    print(args.saida, args.saida.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
