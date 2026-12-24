"""F1c: o que a pasta oficial do PIB dos Municípios (ftp.ibge.gov.br/Pib_Municipios/) traz de fato, antes do contrato.

Responde: qual é a edição mais recente e que arquivos ela tem; as colunas, pelo cabeçalho, e a unidade de cada uma; os
anos e os municípios, contra a DTB; onde falta valor; quais valores são negativos ou zero; quanto as parcelas diferem dos
totais (a tolerância do contrato sai daqui); e se o PIB em R$ 1.000 dividido pelo per capita em R$ devolve uma população
inteira e plausível, que é o teste da unidade.

E confere a planilha com quatro fontes que não são ela:
- as Contas Regionais 2023, que publicam o PIB de cada UF: a soma dos municípios precisa dar o mesmo;
- a tabela 5938 da SIDRA, a ferramenta oficial, em todos os municípios, anos e variáveis que ela tem (não tem o per capita);
- o .txt da mesma edição, linha a linha;
- a edição anterior (2021), para ver o que o IBGE revisa.

Grava só metadados, contagens e somas por ano. Nenhum valor por município, a não ser o código dos que faltam em cada ano e o
dos que têm PIB negativo. Não usa pipeline/pib.py: foi escrito antes dele.

Uso, da raiz do repositório, com a lista de municípios da coleta do IBGE. O que já está em PASTA não é pedido de novo:
    python docs/medicoes/scripts/medir_pib.py --municipios build/coleta/ibge.json --trabalho PASTA \\
        --saida docs/medicoes/resultados/pib_municipios.json
"""
import argparse
import collections
import io
import json
import re
import sys
import time
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(RAIZ))
from pipeline import dtb, ibge_ftp, rede, xlsx  # noqa: E402

ORIGEM = "https://ftp.ibge.gov.br/Pib_Municipios/"
ARQUIVOS = {
    "xlsx": ORIGEM + "2022_2023/base/base_de_dados_2010_2023_xlsx.zip",
    "txt": ORIGEM + "2022_2023/base/base_de_dados_2010_2023_txt.zip",
    "edicao_anterior_txt": ORIGEM + "2021/base/base_de_dados_2010_2021_txt.zip",
    "contas_regionais": "https://ftp.ibge.gov.br/Contas_Regionais/2023/ods/Especiais_2010_2023_ods.zip",
}
SIDRA = "https://apisidra.ibge.gov.br/values/t/5938/n6/all/v/37,498,513,517,525,543,6575/p/{ano}"
# Trecho do nome da coluna no cabeçalho (sem quebras de linha), variável da SIDRA e posição no .txt, do layout em PDF que
# vem no mesmo .zip.
COLUNAS = {
    "vab_agropecuaria": ("Valor adicionado bruto da Agropecuária", "513", 821),
    "vab_industria": ("Valor adicionado bruto da Indústria", "517", 840),
    "vab_servicos": ("Valor adicionado bruto dos Serviços", "6575", 859),
    "vab_administracao": ("Valor adicionado bruto da Administração", "525", 878),
    "vab_total": ("Valor adicionado bruto total", "498", 897),
    "impostos": ("Impostos, líquidos de subsídios", "543", 916),
    "pib": ("Produto Interno Bruto,", "37", 935),
    "pib_per_capita": ("Produto Interno Bruto per capita", None, 954),
}
PARCELAS = ("vab_agropecuaria", "vab_industria", "vab_servicos", "vab_administracao")


def baixar(url: str, trabalho: Path, nome: str | None = None) -> tuple[bytes, dict]:
    arquivo = trabalho / (nome or url.split(".gov.br/")[1].replace("/", "__"))
    ficha = arquivo.with_name(arquivo.name + ".meta.json")
    if not ficha.exists():
        r = rede.pedir(url, tempo=300)
        if r.status != 200:
            raise SystemExit(f"HTTP {r.status} em {url}")
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        arquivo.write_bytes(r.corpo)
        ficha.write_text(json.dumps({"url": url, "bytes": len(r.corpo), "last_modified": r.cabecalho("Last-Modified"),
                                     "sha256": rede.sha256(r.corpo)}), encoding="utf-8")
        time.sleep(1)
    return arquivo.read_bytes(), json.loads(ficha.read_text(encoding="utf-8"))


def listar(url: str) -> list[tuple[str, str]]:
    """(nome, data e tamanho como o servidor mostra) de uma pasta."""
    html = rede.pedir(url).corpo.decode("latin-1")
    achados = re.findall(r'<a href="([^"?/:][^":]*)">[^<]*</a>(.*?)</tr>', html, re.S)
    return [(nome, re.sub(r"(<[^>]+>|&nbsp;|\s)+", " ", resto).strip()) for nome, resto in achados]


def do_zip(dados: bytes, extensao: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(dados)) as z:
        (membro,) = [m for m in z.infolist() if m.filename.lower().endswith(extensao)]
        return z.read(membro)


def folhas_e_notas(planilha: bytes) -> tuple[list[str], list[str]]:
    with zipfile.ZipFile(io.BytesIO(planilha)) as z:
        livro = ET.fromstring(z.read("xl/workbook.xml"))
        nomes = [f.get("name") for f in livro.find(f"{xlsx.PRINCIPAL}sheets")]
        textos, notas = xlsx._textos(z), []
        for linha in ET.fromstring(z.read("xl/worksheets/sheet2.xml")).iter(f"{xlsx.PRINCIPAL}row"):
            valores = [xlsx._valor(c, textos) for c in linha.findall(f"{xlsx.PRINCIPAL}c")]
            if texto := " ".join(" ".join(str(v).split()) for v in valores if v is not None):
                notas.append(texto)
    return nomes, notas


def ler_txt(dados: bytes) -> dict[tuple[int, str], dict]:
    """O .txt, de largura fixa e sem cabeçalho, pelas posições do layout."""
    saida = {}
    for linha in do_zip(dados, ".txt").decode("latin-1").splitlines():
        numero = lambda p: float(t) if (t := linha[p - 1:p + 17].strip()) else None
        saida[int(linha[:4]), linha[46:53]] = {c: numero(p) for c, (_, _, p) in COLUNAS.items()}
    return saida


def decimal(x) -> Decimal:
    return Decimal(repr(x))


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--municipios", type=Path, required=True)
    p.add_argument("--trabalho", type=Path, required=True)
    p.add_argument("--saida", type=Path, required=True)
    args = p.parse_args()
    dtb_ = {m["codigo"]: m["uf"] for m in json.loads(args.municipios.read_text(encoding="utf-8"))["municipios"]}
    brutos, arquivos = {}, {}
    for nome, url in ARQUIVOS.items():
        brutos[nome], arquivos[nome] = baixar(url, args.trabalho)

    # --- A pasta e a planilha
    pastas = [n for n, _ in listar(ORIGEM)]
    edicao = max((n for n in pastas if re.fullmatch(r"\d{4}(_\d{4})?/", n)), key=lambda n: n[-5:-1])
    planilha = do_zip(brutos["xlsx"], ".xlsx")
    folhas, notas = folhas_e_notas(planilha)
    inicio, cabecalho, onde, dados = time.monotonic(), None, {}, {}
    for numero, valores in xlsx.linhas(io.BytesIO(planilha), nome="base .xlsx"):
        if cabecalho is None:
            linha_do_cabecalho, cabecalho = numero, [" ".join(str(v).split()) for v in valores]
            for coluna, (trecho, _, _) in COLUNAS.items():
                (onde[coluna],) = [i for i, c in enumerate(cabecalho) if c.startswith(trecho)]
            i_ano, i_codigo, i_uf = (cabecalho.index(c) for c in ("Ano", "Código do Município", "Sigla da Unidade da Federação"))
            continue
        chave = (valores[i_ano], str(valores[i_codigo]))
        if chave in dados:
            raise SystemExit(f"chave repetida: {chave}")
        dados[chave] = {c: valores[i] if i < len(valores) else None for c, i in onde.items()} | {"uf": valores[i_uf]}
    leitura_s = round(time.monotonic() - inicio, 1)
    anos = sorted({a for a, _ in dados})

    # --- Ano a ano
    regionais = {l[0]: l[1:] for l in ibge_ftp.folhas_ods(do_zip_ods(brutos["contas_regionais"], "tab01.ods"), "Contas Regionais")[0][1] if len(l) > 10}
    anos_regionais = regionais.pop("")
    populacao = json.loads((RAIZ / "docs/medicoes/resultados/populacao_serie.json").read_text(encoding="utf-8"))["por_ano"]
    por_ano, diferencas = {}, {"vab_total - parcelas": collections.Counter(), "pib - (vab_total + impostos)": collections.Counter()}
    casas = {c: 0 for c in COLUNAS}
    for ano in anos:
        linhas = {c: v for (a, c), v in dados.items() if a == ano}
        colunas = {}
        for coluna in COLUNAS:
            valores = [v[coluna] for v in linhas.values()]
            numeros = [v for v in valores if isinstance(v, (int, float)) and not isinstance(v, bool)]
            casas[coluna] = max([casas[coluna], *(-decimal(v).as_tuple().exponent for v in numeros if v != int(v))])
            colunas[coluna] = {"com_numero": len(numeros), "vazias": sum(v is None for v in valores),
                               "outra_coisa": len(valores) - len(numeros) - sum(v is None for v in valores),
                               "negativos": sum(v < 0 for v in numeros), "zeros": sum(v == 0 for v in numeros)}
            if coluna != "pib_per_capita" and numeros:
                colunas[coluna]["soma_mil_reais"] = f"{sum(map(decimal, numeros)):.3f}"
        for v in linhas.values():
            if v["vab_total"] is not None:
                diferencas["vab_total - parcelas"][f"{abs(decimal(v['vab_total']) - sum(decimal(v[c]) for c in PARCELAS)):.3f}"] += 1
                diferencas["pib - (vab_total + impostos)"][f"{abs(decimal(v['pib']) - decimal(v['vab_total']) - decimal(v['impostos'])):.3f}"] += 1
        # R$ 1.000 x 1.000 / (R$ por pessoa) = pessoas. A folga é a do arredondamento do PIB (0,0005) e do per capita (0,005).
        pessoas = {c: (v["pib"] * 1000 / v["pib_per_capita"], (0.5 + abs(v["pib"] * 1000 / v["pib_per_capita"]) * 0.005) / abs(v["pib_per_capita"]))
                   for c, v in linhas.items()}
        por_uf = collections.defaultdict(Decimal)
        for v in linhas.values():
            por_uf[v["uf"]] += decimal(v["pib"]) / 1000
        k = anos_regionais.index(str(ano))
        oficial = lambda nome: int(re.sub(r"\s", "", regionais[nome][k]))
        nomes = {sigla: nome for sigla, nome in dtb.UFS.values()}
        por_ano[str(ano)] = {
            "municipios": len(linhas), "da_dtb_sem_linha": sorted(set(dtb_) - set(linhas)), "fora_da_dtb": sorted(set(linhas) - set(dtb_)),
            "uf_diferente_da_dtb": sum(dtb_.get(c) != v["uf"] for c, v in linhas.items()), "pib_negativo": sorted(c for c, v in linhas.items() if v["pib"] < 0),
            "colunas": colunas,
            "populacao_implicita": {
                "soma": round(sum(p for p, _ in pessoas.values())), "menor_municipio": round(min(p for p, _ in pessoas.values())),
                "maior_municipio": round(max(p for p, _ in pessoas.values())),
                "fora_de_um_inteiro_alem_do_arredondamento": sum(abs(p - round(p)) > folga * 1.001 for p, folga in pessoas.values()),
                "soma_das_estimativas_do_ibge": (populacao.get(str(ano)) or {}).get("soma_dos_municipios")},
            "contas_regionais_milhoes": {
                "brasil": oficial("Brasil"), "soma_dos_municipios": str(round(sum(por_uf.values()), 3)),
                "maior_diferenca_por_uf": str(max(abs(por_uf[s] - oficial(n)) for s, n in nomes.items())), "ufs": len(por_uf)}}

    # --- SIDRA, .txt e edição anterior
    sidra = {}
    for ano in anos:
        corpo, _ = baixar(SIDRA.format(ano=ano), args.trabalho, f"sidra_5938_{ano}.json")
        por_variavel = {v: c for c, (_, v, _) in COLUNAS.items() if v}
        contagem = collections.defaultdict(collections.Counter)
        for linha in json.loads(corpo)[1:]:
            coluna, valor = por_variavel[linha["D2C"]], linha["V"]
            nosso = (dados.get((ano, linha["D1C"])) or {}).get(coluna)
            if not re.fullmatch(r"-?\d+", valor):
                contagem[coluna]["sem_dado_nos_dois" if nosso is None else "so_na_planilha"] += 1
            elif nosso is None:
                contagem[coluna]["so_na_sidra"] += 1
            else:
                contagem[coluna]["iguais" if abs(nosso - int(valor)) <= 0.5 else "diferentes"] += 1
        sidra[str(ano)] = {c: dict(sorted(n.items())) for c, n in sorted(contagem.items())}
    valores = lambda v: {c: v[c] for c in COLUNAS}
    txt, anterior = ler_txt(brutos["txt"]), ler_txt(brutos["edicao_anterior_txt"])
    revisao = {}
    for ano in sorted({a for a, _ in anterior}):
        antes = {c: v for (a, c), v in anterior.items() if a == ano}
        revisao[str(ano)] = {"municipios": len(antes), "pib_diferente": sum(v["pib"] != dados[ano, c]["pib"] for c, v in antes.items()),
                             "per_capita_diferente": sum(v["pib_per_capita"] != dados[ano, c]["pib_per_capita"] for c, v in antes.items())}

    resultado = {
        "medido_em": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "origem": ORIGEM, "pastas": pastas, "edicao_mais_recente": edicao,
        "arquivos_da_edicao": {sub: dict(listar(ORIGEM + edicao + sub)) for sub, _ in listar(ORIGEM + edicao)},
        "arquivos_lidos": arquivos,
        "planilha": {"bytes": len(planilha), "folhas": folhas, "linha_do_cabecalho": linha_do_cabecalho, "colunas": len(cabecalho),
                     "cabecalho": cabecalho, "colunas_repetidas": len(cabecalho) - len(set(cabecalho)), "linhas_de_dados": len(dados),
                     "leitura_s": leitura_s, "notas": notas},
        "municipios_da_dtb": len(dtb_), "anos": [anos[0], anos[-1]], "casas_decimais": casas,
        "diferencas_das_somas_mil_reais": {n: dict(sorted(c.items())) for n, c in diferencas.items()},
        "por_ano": por_ano,
        "sidra_5938": {"url": SIDRA, "criterio": "a SIDRA arredonda para R$ 1.000 inteiros; iguais são os que diferem até 0,5", "por_ano": sidra},
        "txt_da_mesma_edicao": {"linhas": len(txt), "linhas_iguais_as_da_planilha": sum(txt[k] == valores(v) for k, v in dados.items() if k in txt)},
        "edicao_anterior_2021": revisao,
    }
    args.saida.write_text(json.dumps(resultado, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({k: v for k, v in resultado.items() if k not in ("por_ano", "sidra_5938", "planilha", "arquivos_lidos", "pastas")}, ensure_ascii=False, indent=1))


def do_zip_ods(dados: bytes, nome: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(dados)) as z:
        return z.read(nome)


if __name__ == "__main__":
    main()
