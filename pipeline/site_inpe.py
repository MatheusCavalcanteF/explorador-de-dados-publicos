"""Desmatamento (PRODES) e focos de queimada na página de município, com os arquivos já conferidos de `python -m pipeline.inpe coletar`.
Entram no site por uma de duas opções de `python -m pipeline construir`:

- `--inpe-local`, num build local: não muda o catálogo, não publica os arquivos e recusa rodar no CI;
- `--inpe`, para publicar: só com `publicacao: {site: true}` em catalogo/inpe.yaml. Também copia para o site o inpe.json, o licenca.txt e
  os dois Parquets (`copiar`), numa pasta só deles, como a CC BY-SA pede.

O HTML usa só tabelas puras e semânticas, sem SVG inline e sem JavaScript, e é curto, porque divide a página com as outras bases:
- à vista, o último ano do PRODES em cada bioma do município e os focos do último ano fechado. Área e foco ficam em tabelas separadas;
- recolhidas, a série do PRODES em cada bioma e a dos focos, por ano e mês;
- período do PRODES com mais de um ano diz quantos anos tem, ao lado do número, que não é dividido;
- área com duas casas. Zero é só o zero da origem: o que arredondaria para ele sai como "menos de 0,01";
- município que a malha do INPE não tem, e município fora de todos os biomas do PRODES, têm uma frase, e nunca zero;
- inpe.json que não corresponde a catalogo/inpe.yaml, aviso da licença trocado, arquivo que falta ou sobra, SHA-256 ou tamanho divergente,
  município, bioma ou ano a mais ou a menos, meses que não somam o ano e soma diferente da declarada param o build com ErroInpe;
- na publicação de uma coleta nova, os municípios dos focos são os da DTB do build, um por um (`conferir_municipios`).
"""
from __future__ import annotations

import collections
import hashlib
import io
import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from html import escape
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from . import dtb, inpe
from .inpe import LICENCA, MESES, RESUMO
from .tse import modificado

# Como em site.py: o Brasil não tem horário de verão desde 2019.
BRASILIA = timezone(timedelta(hours=-3))
SHA256 = re.compile(r"[0-9a-f]{64}")
MEIO_CENTESIMO, MEIA_CASA = Fraction(1, 200), Fraction(1, 2 * 10 ** inpe.CASAS)     # km²: o quanto arredondar muda uma área do resumo e uma do Parquet
ESQUEMAS = {"prodes": {"codigo": pa.string(), "recorte": pa.string(), "ano": pa.int16(), "anos_no_periodo": pa.int8(), "incremento_km2": pa.float64()},
            "focos": {"codigo": pa.string(), "ano": pa.int16(), "focos_ano": pa.int32(), **dict.fromkeys(MESES, pa.int32())}}
NOMES_DOS_MESES = ("Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez")
# A ressalva do catálogo fala da coluna do arquivo. Na página, sem ela.
NA_PAGINA = {"A coluna anos_no_periodo diz quantos anos o número cobre": "A série diz quantos anos o número cobre, quando é mais de um"}


class ErroInpe(RuntimeError):
    """Os arquivos do INPE não servem para montar a página."""


@dataclass
class DadosInpe:
    """O PRODES e os focos conferidos e indexados por código de município de 7 dígitos (acesso O(1))."""
    prodes: dict[str, dict[str, list[tuple[int, int, float]]]]      # {código: {recorte: [(ano final, anos no período, km²)]}}, em ordem de ano
    focos: dict[str, dict[int, tuple[int, ...]] | None]             # {código: {ano: (total, janeiro, ..., dezembro)}}, ou None fora da malha
    coletado_em: str
    focos_modificados: str | None                                   # a modificação mais recente entre os arquivos anuais, em UTC
    sha256: dict[str, str]                                          # {arquivo: SHA-256} dos quatro, como foram lidos aqui
    regras: dict
    aviso_no_site: bool = True                                      # False no build local, que não copia o licenca.txt


# ---------------------------------------------------------------------------------------------------------------
# Números, listas e datas


def numero(valor: int) -> str:
    return f"{valor:,}".replace(",", ".")


def area(km2: float) -> str:
    """1234.567 é 1.234,57. Só o zero da origem sai como 0."""
    if km2 == 0:
        return "0"
    if km2 < 0.01:
        return "menos de 0,01"
    return f"{km2:,.2f}".translate(str.maketrans(",.", ".,"))


def _lista(itens: list[str]) -> str:
    return itens[0] if len(itens) == 1 else ", ".join(itens[:-1]) + " e " + itens[-1]


def _barras(iso: str) -> str:
    """2026-10-16 é 16/10/2026."""
    return "/".join(reversed(iso.split("-")))


def _dia(iso: object) -> str | None:
    """O dia de um instante em UTC, no horário de Brasília, ou None se não for uma data."""
    try:
        return datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(BRASILIA).strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return None


def _html(texto: object) -> str:
    return escape(str(texto), quote=True)


# ---------------------------------------------------------------------------------------------------------------
# Leitura e validação


def _exigencia(onde: str):
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroInpe(f"{onde}: {mensagem}")
    return exigir


def _anos_do_recorte(recorte: dict) -> dict[int, int]:
    """{ano final: anos no período} dos períodos que viram linha. O preliminar não vira."""
    return {ano: ano - desde for ano, desde in inpe.periodos(recorte).items() if ano not in recorte.get("preliminares", {})}


def _antes_de_arredondar(km2: float) -> tuple[float, float]:
    """Menor e maior valor em ponto flutuante que a coleta arredonda para a área estadual publicada."""
    def ponta(valor: Fraction) -> float:
        limite = float(valor)
        return limite if round(limite, 2) == km2 else math.nextafter(limite, km2)
    meio = Fraction(str(km2))
    return max(0.0, ponta(meio - MEIO_CENTESIMO)), ponta(meio + MEIO_CENTESIMO)


def _cabem(ufs: list[tuple[float, float]], total: float) -> bool:
    """Repete a ordem da coleta nos dois extremos, inclusive o arredondamento da soma pelo math.fsum."""
    return round(math.fsum(a for a, _ in ufs), 2) <= total <= round(math.fsum(b for _, b in ufs), 2)


def _limites_municipais(soma: float, positivas: int, quantidade: int, tolerancia: float) -> tuple[float, float]:
    """Uma área arredondada para zero só pode aumentar a soma original, nunca reduzi-la."""
    valor, margem = Fraction(str(round(soma, 9))), Fraction(str(tolerancia))
    return max(0.0, float(valor - margem - positivas * MEIA_CASA)), float(valor + margem + quantidade * MEIA_CASA)


def _conferir_resumo(resumo: object, regras: dict, onde: Path) -> None:
    """inpe.json tem tudo o que a página mostra, e é o que catalogo/inpe.yaml diz hoje."""
    exigir = _exigencia(str(onde))
    exigir(isinstance(resumo, dict), "estrutura inválida")
    base = regras["base"]
    esperado = {"base": {c: base[c] for c in ("id", "nome", "orgao", "licenca")}, "supressao": base["supressao"]} | {c: regras[c] for c in ("fora_da_malha", "fora", "ressalvas")}
    for campo, valor in esperado.items():
        exigir(campo in resumo, f"falta {campo}")
        exigir(resumo[campo] == valor, f"{campo} diverge de catalogo/inpe.yaml: rode de novo `python -m pipeline.inpe coletar`")
    exigir(_dia(resumo.get("coletado_em")), "sem a data da coleta")
    exigir(type(resumo.get("municipios")) is int, "sem o número de municípios")

    conjuntos = resumo.get("conjuntos")
    exigir(isinstance(conjuntos, dict) and list(conjuntos) == list(regras["conjuntos"]), "conjuntos não são os de catalogo/inpe.yaml")
    for nome, regra in regras["conjuntos"].items():
        exigir(isinstance(conjuntos[nome], dict) and all(conjuntos[nome].get(c) == regra[c] for c in ("nome", "arquivo", "atribuicao", "declarada_em")),
               f"{nome}: nome, arquivo ou atribuição diverge de catalogo/inpe.yaml")
    siglas = set(inpe.UFS.values())
    prodes, regra = conjuntos["prodes"], regras["conjuntos"]["prodes"]
    exigir(prodes.get("atualizado_em") == regra["atualizado_em"], "prodes: a data de atualização não é a de catalogo/inpe.yaml")
    exigir(isinstance(prodes.get("recortes"), dict) and list(prodes["recortes"]) == list(regra["recortes"]), "prodes: os biomas não são os de catalogo/inpe.yaml")
    for nome, r in regra["recortes"].items():
        item, preliminares, periodos = prodes["recortes"][nome], r.get("preliminares", {}), inpe.periodos(r)
        exigir(isinstance(item, dict) and (item.get("rotulo"), item.get("municipios")) == (r["rotulo"], r["municipios"]), f"prodes, {nome}: rotulo ou municipios diverge de catalogo/inpe.yaml")
        anos = item.get("anos")
        exigir(isinstance(anos, dict) and all(isinstance(a, dict) for a in anos.values())
               and {a: (v.get("anos_no_periodo"), v.get("preliminar")) for a, v in anos.items()} == {str(a): (a - desde, preliminares.get(a)) for a, desde in periodos.items()},
               f"prodes, {nome}: os períodos não são os de catalogo/inpe.yaml")
        exigir(all(isinstance(v.get("ufs_km2"), dict) and type(v.get("total_km2")) in (int, float)
                   and r["totais_km2"][int(a)] - inpe.ARREDONDAMENTO <= v["total_km2"] <= r["totais_km2"][int(a)] + inpe.ARREDONDAMENTO
                   and round(v["total_km2"], 2) == v["total_km2"] for a, v in anos.items()),
               f"prodes, {nome}: os totais não são os de catalogo/inpe.yaml")
        for ano, dados in anos.items():
            ufs = dados["ufs_km2"]
            exigir(ufs.keys() <= siglas and all(type(v) in (int, float) and 0 <= v <= dados["total_km2"] and round(v, 2) == v for v in ufs.values()),
                   f"prodes, {nome}, {ano}: UF ou área estadual inválida")
    focos, regra = conjuntos["focos"], regras["conjuntos"]["focos"]
    exigir(focos.get("satelite") == {c: regra["satelite"][c] for c in ("id", "desde")}, "focos: o satélite de referência não é o de catalogo/inpe.yaml")
    exigir(isinstance(focos.get("anos"), dict) and all(isinstance(a, dict) and isinstance(a.get("ufs"), dict) and isinstance(a.get("fonte"), dict) for a in focos["anos"].values())
           and {a: v.get("focos") for a, v in focos["anos"].items()} == {str(a): n for a, n in regra["totais"].items()}, "focos: os anos ou os totais não são os de catalogo/inpe.yaml")

    for ano, dados in focos["anos"].items():
        ufs = dados["ufs"]
        exigir(ufs.keys() == siglas and all(type(v) is int and v >= 0 for v in ufs.values()), f"focos, {ano}: UFs ou contagens estaduais inválidas")
        exigir(sum(ufs.values()) == dados["focos"], f"focos, {ano}: a soma das UFs não confere com o total nacional")

    arquivos = resumo.get("arquivos")
    exigir(isinstance(arquivos, dict) and list(arquivos) == [c["arquivo"] for c in regras["conjuntos"].values()], "arquivos não são os de catalogo/inpe.yaml")
    for nome, meta in arquivos.items():
        exigir(isinstance(meta, dict) and all(type(meta.get(c)) is int for c in ("linhas", "bytes")) and SHA256.fullmatch(str(meta.get("sha256"))), f"metadados inválidos para {nome}")


def _ler_parquet(bruto: bytes, conjunto: str, chave: list[str], linhas: int, regras: dict, onde: str) -> list[dict]:
    """As linhas de um dos Parquets, com as colunas, os tipos, a licença e a chave sem repetição conferidos."""
    exigir, esquema = _exigencia(onde), ESQUEMAS[conjunto]
    try:
        lida = pq.read_table(io.BytesIO(bruto))
    except (OSError, pa.ArrowException, ValueError) as erro:
        raise ErroInpe(f"{onde}: não foi possível ler ({type(erro).__name__})") from None
    achadas = {c.name: c.type for c in lida.schema}
    exigir(list(achadas) == list(esquema), f"colunas {list(achadas)}, esperadas {list(esquema)}")
    exigir(achadas == esquema, f"tipo trocado em {[c for c in esquema if achadas[c] != esquema[c]]}")
    exigir(lida.schema.metadata == inpe.com_licenca(lida, conjunto, regras).schema.metadata, "a licença e a atribuição nos metadados não são as de catalogo/inpe.yaml")
    exigir(lida.num_rows == linhas and linhas > 0, f"tem {lida.num_rows} linhas, e {RESUMO} declara {linhas}")
    exigir(lida.group_by(chave).aggregate([]).num_rows == linhas, "linha repetida")
    exigir(not any(lida[c].null_count for c in chave), "chave com valor vazio")
    invalidos = [c for c in lida["codigo"].unique().to_pylist() if not inpe.CODIGO.fullmatch(c) or c[:2] not in dtb.UFS]
    exigir(not invalidos, f"código de município inválido ({invalidos[:3]})")
    return lida.to_pylist()


def _indexar_prodes(linhas: list[dict], resumo: dict, regras: dict, onde: str) -> dict:
    """{código: {recorte: [(ano, anos no período, km²)]}}, na ordem dos biomas do catálogo, com a cobertura, a soma de cada UF e a do país conferidas."""
    exigir, recortes = _exigencia(onde), regras["conjuntos"]["prodes"]["recortes"]
    anos = {nome: _anos_do_recorte(r) for nome, r in recortes.items()}
    lidas, somas, positivas = collections.defaultdict(list), collections.defaultdict(float), collections.Counter()
    for l in linhas:
        codigo, recorte, ano, no_periodo, km2 = l["codigo"], l["recorte"], l["ano"], l["anos_no_periodo"], l["incremento_km2"]
        exigir(ano in anos.get(recorte, {}), f"bioma ou ano que catalogo/inpe.yaml não traz ({codigo}, {recorte}, {ano})")
        exigir(no_periodo == anos[recorte][ano], f"anos no período diferente do catálogo ({codigo}, {recorte}, {ano})")
        exigir(km2 is not None and math.isfinite(km2) and km2 >= 0, f"área que não é número positivo ({codigo}, {recorte}, {ano})")
        lidas[codigo, recorte].append((ano, no_periodo, km2))
        chave = recorte, ano, dtb.UFS[codigo[:2]][0]
        somas[chave] += km2
        if km2 > 0:
            positivas[chave] += 1
    por_recorte = collections.Counter(recorte for _, recorte in lidas)
    por_uf = collections.Counter((recorte, dtb.UFS[codigo[:2]][0]) for codigo, recorte in lidas)
    for nome, r in recortes.items():
        exigir(por_recorte[nome] == r["municipios"], f"{nome}: {por_recorte[nome]} municípios, e catalogo/inpe.yaml traz {r['municipios']}")
        do_bioma = {uf for recorte, uf in por_uf if recorte == nome}
        for ano, declarado in resumo["conjuntos"]["prodes"]["recortes"][nome]["anos"].items():
            ano, total = int(ano), declarado["total_km2"]
            ufs = {uf: _antes_de_arredondar(v) for uf, v in declarado["ufs_km2"].items()}
            exigir(ufs.keys() <= do_bioma, f"prodes, {nome}, {ano}: UF sem município no bioma ({sorted(ufs.keys() - do_bioma)[:3]})")
            exigir(_cabem(list(ufs.values()), total), f"prodes, {nome}, {ano}: a soma das UFs não confere com o total nacional")
            if ano not in anos[nome]:                      # o preliminar não tem linha de município
                continue
            # O contrato da coleta, ao contrário: que área cada UF podia ter na origem, dadas a declarada e a soma dos municípios dela. A UF que o
            # resumo não traz não tinha área nenhuma.
            fora = []
            for uf in sorted(do_bioma):
                chave = nome, ano, uf
                piso, teto = _limites_municipais(somas[chave], positivas[chave], por_uf[nome, uf], r["tolerancia_km2"])
                menor, maior = ufs.get(uf, (0.0, 0.0))
                menor, maior = max(menor, piso), min(maior, teto)
                if menor > maior:
                    fora.append(uf)
                ufs[uf] = menor, maior
            exigir(not fora, f"{nome}, {ano}: a soma dos municípios não é a que {RESUMO} declara em {fora[:3]}")
            exigir(_cabem(list(ufs.values()), total), f"{nome}, {ano}: a soma dos municípios não confere com o total nacional")
    saida: dict[str, dict] = {}
    for (codigo, recorte), periodos in sorted(lidas.items(), key=lambda par: list(recortes).index(par[0][1])):
        exigir(len(periodos) == len(anos[recorte]), f"falta um período do PRODES ({codigo}, {recorte})")
        saida.setdefault(codigo, {})[recorte] = sorted(periodos)
    fora = sorted(set(saida) & set(regras["fora_da_malha"]))
    exigir(not fora, f"área em município que o catálogo diz estar fora da malha do INPE ({fora})")
    return saida


def _indexar_focos(linhas: list[dict], resumo: dict, regras: dict, onde: str) -> dict:
    """{código: {ano: (total, 12 meses)}}, ou None no município fora da malha, com a cobertura e a soma de cada UF conferidas."""
    exigir, anos, saida, somas = _exigencia(onde), list(regras["conjuntos"]["focos"]["totais"]), {}, collections.Counter()
    for l in linhas:
        codigo, ano = l["codigo"], l["ano"]
        valores = tuple(l[c] for c in ("focos_ano", *MESES))
        exigir(ano in anos, f"ano que catalogo/inpe.yaml não traz ({codigo}, {ano})")
        if codigo in regras["fora_da_malha"]:
            exigir(set(valores) == {None}, f"número em município que o catálogo diz estar fora da malha do INPE ({codigo}, {ano})")
            saida[codigo] = None
            continue
        exigir(None not in valores and min(valores) >= 0, f"focos com valor vazio ou negativo ({codigo}, {ano})")
        exigir(valores[0] == sum(valores[1:]), f"os meses não somam o ano ({codigo}, {ano})")
        saida.setdefault(codigo, {})[ano] = valores
        somas[ano, dtb.UFS[codigo[:2]][0]] += valores[0]
    exigir(len(saida) == resumo["municipios"], f"{len(saida)} municípios, e {RESUMO} declara {resumo['municipios']}")
    exigir(len(linhas) == len(saida) * len(anos), "falta um ano de focos em algum município")
    exigir(set(regras["fora_da_malha"]) <= set(saida), "falta um município de fora_da_malha")
    for ano in anos:
        declarado = resumo["conjuntos"]["focos"]["anos"][str(ano)]["ufs"]
        exigir({uf: n for uf, n in declarado.items() if n} == {uf: n for (a, uf), n in somas.items() if a == ano and n}, f"{ano}: a soma dos municípios não é a que {RESUMO} declara")
    return saida


def carregar(pasta: Path) -> DadosInpe:
    """Lê e valida os arquivos de `python -m pipeline.inpe coletar`, indexando por município (7 dígitos)."""
    pasta, regras = Path(pasta), inpe.carregar_regras()
    caminho = pasta / RESUMO
    if not caminho.is_file():
        raise ErroInpe(f"{pasta}: falta {RESUMO}; rode antes `python -m pipeline.inpe coletar`")
    try:
        lido = caminho.read_bytes()
        resumo = json.loads(lido.decode("utf-8"))
    except (OSError, ValueError) as erro:
        raise ErroInpe(f"{caminho}: JSON inválido ({erro})") from None
    _conferir_resumo(resumo, regras, caminho)
    if not (pasta / LICENCA).is_file():
        raise ErroInpe(f"{pasta}: falta {LICENCA}, o aviso da licença, que acompanha os arquivos")
    aviso = (pasta / LICENCA).read_bytes()
    if aviso != inpe.texto_da_licenca(regras).encode("utf-8"):
        raise ErroInpe(f"{pasta}: {LICENCA} não é o aviso que catalogo/inpe.yaml pede")
    sobra = sorted({p.relative_to(pasta).as_posix() for p in pasta.rglob("*.parquet")} - set(resumo["arquivos"]))
    if sobra:
        raise ErroInpe(f"{pasta}: arquivos fora de {RESUMO}: {', '.join(sobra)}")

    def ler(conjunto: str, chave: list[str]) -> tuple[list[dict], dict, dict, str]:
        nome = regras["conjuntos"][conjunto]["arquivo"]
        meta = resumo["arquivos"][nome]
        if not (pasta / nome).is_file():
            raise ErroInpe(f"{pasta}: falta o arquivo declarado {nome}")
        bruto = (pasta / nome).read_bytes()
        if len(bruto) != meta["bytes"]:
            raise ErroInpe(f"{pasta}: {nome} tem {len(bruto)} bytes, mas {RESUMO} declara {meta['bytes']}")
        if hashlib.sha256(bruto).hexdigest() != meta["sha256"]:
            raise ErroInpe(f"{pasta}: SHA-256 de {nome} não confere com {RESUMO}")
        return _ler_parquet(bruto, conjunto, chave, meta["linhas"], regras, f"{pasta}: {nome}"), resumo, regras, f"{pasta}: {nome}"

    prodes, focos = _indexar_prodes(*ler("prodes", ["codigo", "recorte", "ano"])), _indexar_focos(*ler("focos", ["codigo", "ano"]))
    if fora := sorted(set(prodes) - set(focos)):
        raise ErroInpe(f"{pasta}: município no PRODES que os focos não trazem ({fora[:3]})")
    datas = [d for ano in resumo["conjuntos"]["focos"]["anos"].values() if (d := modificado(ano["fonte"].get("last_modified")))]
    return DadosInpe(prodes=prodes, focos=focos, coletado_em=resumo["coletado_em"], focos_modificados=max(datas).strftime("%Y-%m-%dT%H:%M:%SZ") if datas else None,
                     sha256={RESUMO: hashlib.sha256(lido).hexdigest(), LICENCA: hashlib.sha256(aviso).hexdigest()} | {n: m["sha256"] for n, m in resumo["arquivos"].items()}, regras=regras)


def conferir_municipios(dados: DadosInpe, codigos: list[str]) -> None:
    """Os focos trazem os municípios de `codigos`, a DTB do build, e nenhum outro. Só vale para uma coleta nova, que usa a mesma lista: a versão
    mantida e a pasta de um build local podem ser de outra malha. O PRODES não traz município que os focos não tenham (`carregar`)."""
    if repetidos := sorted(c for c, n in collections.Counter(codigos).items() if n > 1):
        raise ErroInpe(f"INPE: município repetido na DTB deste build ({repetidos[:3]})")
    faltam, sobram = sorted(set(codigos) - set(dados.focos)), sorted(set(dados.focos) - set(codigos))
    if faltam or sobram:
        raise ErroInpe(f"INPE: os municípios dos focos não são os da DTB deste build: faltam {len(faltam)} ({faltam[:3]}) e sobram {len(sobram)} ({sobram[:3]})")


def copiar(pasta: Path, destino: Path, dados: DadosInpe) -> list[str]:
    """Copia para `destino` o inpe.json, o licenca.txt e os dois Parquets, e nenhum outro arquivo de `pasta`. `dados` é o que `carregar` leu
    dela: os quatro precisam ser os mesmos que foram conferidos e desenhados."""
    pasta, destino = Path(pasta), Path(destino)
    if destino.exists():
        raise ErroInpe(f"{destino}: já existe no site e misturaria duas versões")
    lidos = {nome: (pasta / nome).read_bytes() for nome in dados.sha256}
    for nome, bruto in lidos.items():
        if hashlib.sha256(bruto).hexdigest() != dados.sha256[nome]:
            raise ErroInpe(f"{pasta / nome}: mudou depois de conferido")
    destino.mkdir(parents=True)
    for nome, bruto in lidos.items():
        (destino / nome).write_bytes(bruto)
    return sorted(lidos)


def ultima_alteracao(dados: DadosInpe) -> str:
    """Data ISO (UTC) da mudança mais recente na origem: a atualização que o PRODES declara ou o arquivo anual de focos mais novo."""
    return max(f"{dados.regras['conjuntos']['prodes']['atualizado_em']}T00:00:00Z", dados.focos_modificados or "")


# ---------------------------------------------------------------------------------------------------------------
# Seção da página


def _tabela(cabecalho: list[str], corpo: str) -> str:
    colunas = "".join(f'<th scope="col">{c}</th>' for c in cabecalho)
    return f'<div class="rolagem"><table class="tabela"><thead><tr>{colunas}</tr></thead>{corpo}</table></div>'


def _tr(rotulo: str, valores: list[str]) -> str:
    return f'<tr><th scope="row">{rotulo}</th>{"".join(f"<td>{v}</td>" for v in valores)}</tr>'


def _nota(texto: str) -> str:
    return f'<p class="nota">{texto}</p>'


def _recolhido(titulo: str, *partes: str) -> str:
    return f'<details class="detalhe"><summary>{titulo}</summary>\n' + "\n".join(p for p in partes if p) + "\n</details>"


def _periodo(ano: int, no_periodo: int) -> str:
    return str(ano) if no_periodo == 1 else f"{ano} ({no_periodo} anos)"


def _prodes(nome: str, dele: dict[str, list[tuple[int, int, float]]], regras: dict) -> str:
    """O último ano de cada bioma, à vista, e a série recolhida."""
    titulo, recortes = "<h3>Desmatamento (PRODES)</h3>", regras["conjuntos"]["prodes"]["recortes"]
    deter = "Os alertas do DETER ficam fora: o que eles apontam volta a ser medido pelo PRODES, e a mesma área contaria duas vezes."
    if not dele:
        return "\n".join((titulo, _nota(f"O PRODES não lista {nome} em nenhum dos biomas que acompanha. Não há área medida aqui, e a ausência não é zero."), f"<p>{deter}</p>"))
    ultimos = "".join(_tr(_html(recortes[r]["rotulo"]), [_periodo(*serie[-1][:2]), area(serie[-1][2])]) for r, serie in dele.items())
    grupos = "".join(f'<tbody><tr><th colspan="2" scope="rowgroup">{_html(recortes[r]["rotulo"])}</th></tr>{"".join(_tr(_periodo(a, n), [area(v)]) for a, n, v in reversed(serie))}</tbody>'
                     for r, serie in dele.items())
    anos = [ano for serie in dele.values() for ano, _, _ in serie]
    varios = any(n > 1 for serie in dele.values() for _, n, _ in serie)
    return "\n".join((
        titulo, _tabela(["Bioma", "Ano", "Área desmatada, em km²"], f"<tbody>{ultimos}</tbody>"),
        f"<p>O ano vai de agosto a julho, e cada linha é só a parte do município naquele bioma. Zero quer dizer que o INPE não mapeou desmatamento ali. {deter}</p>",
        _recolhido(f"Série do PRODES, de {min(anos)} a {max(anos)}",
                   "<p>Entre parênteses, quantos anos o número cobre, quando é mais de um. Ele não foi dividido.</p>" if varios else "", _tabela(["Ano", "Área desmatada, em km²"], grupos))))


def _focos(por_ano: dict[int, tuple[int, ...]], regras: dict) -> str:
    """O total do último ano, à vista, e a série por ano e mês, recolhida."""
    primeiro, ultimo = min(por_ano), max(por_ano)
    corpo = "".join(_tr(str(ano), [numero(n) for n in por_ano[ano]]) for ano in sorted(por_ano, reverse=True))
    return "\n".join((
        f"<h3>Focos de queimada em {ultimo}</h3>", _tabela(["Quantidade", str(ultimo)], f"<tbody>{_tr('Focos do satélite de referência', [numero(por_ano[ultimo][0])])}</tbody>"),
        f"<p>Conta só as detecções do {_html(regras['conjuntos']['focos']['satelite']['id'])}, o satélite que o INPE usa para comparar os anos. Não é o total de todos os satélites nem a área queimada.</p>",
        _recolhido(f"Focos por ano e mês, de {primeiro} a {ultimo}", _tabela(["Ano", "Total", *NOMES_DOS_MESES], f"<tbody>{corpo}</tbody>"))))


def secao(municipio: dict, dados: DadosInpe) -> str:
    """Seção do desmatamento e dos focos de queimada na página de município."""
    codigo, nome, regras = municipio["codigo"], _html(municipio["nome"]), dados.regras
    abre, fecha = '<section class="inpe" aria-labelledby="inpe">\n<h2 id="inpe">Desmatamento e focos de queimada</h2>\n', "\n</section>"
    if codigo in regras["fora_da_malha"]:
        return abre + _nota(f"O INPE ainda não tem números de {nome}. {_html(regras['fora_da_malha'][codigo]['motivo'])} "
                            "O que acontece aqui ainda aparece nos números do território de que ele se separou. A ausência não é zero.") + fecha
    if codigo not in dados.focos:
        return abre + _nota(f"A coleta do INPE não traz {nome}. A ausência não é zero.") + fecha
    return abre + "\n".join(("<p>São duas medidas do INPE, que não se somam: o PRODES mede área desmatada, em km², e cada foco é uma detecção de fogo por satélite.</p>",
                             _prodes(nome, dados.prodes.get(codigo, {}), regras), _focos(dados.focos[codigo], regras))) + fecha


# ---------------------------------------------------------------------------------------------------------------
# Fonte e método


def _na_pagina(ressalva: str) -> str:
    for frase, trocada in NA_PAGINA.items():
        ressalva = ressalva.replace(frase, trocada)
    return ressalva


def fonte(municipio: dict, dados: DadosInpe) -> str:
    """Bloco do INPE no painel Fonte e método, com o arquivo da origem de cada bioma do próprio município."""
    regras, base = dados.regras, dados.regras["base"]
    prodes, focos, licenca = regras["conjuntos"]["prodes"], regras["conjuntos"]["focos"], base["licenca"]
    dele = dados.prodes.get(municipio["codigo"], {})
    recortes = {r: prodes["recortes"][r] for r in dele}
    links = [f'<a href="{_html(prodes["raiz"])}/data/{_html(r["arquivo"])}.json">{_html(r["rotulo"])}</a>' for r in recortes.values()]
    do_prodes = f"PRODES, nos arquivos do painel do TerraBrasilis, já somados por município: {'; '.join(links)}. " if links else ""
    ate = f"PRODES, em anos de agosto a julho: {'; '.join(f'{_html(recortes[r]['rotulo'])}, até {serie[-1][0]}' for r, serie in dele.items())}. " if dele else ""
    anos, satelite = list(focos["totais"]), focos["satelite"]
    fora = [regras["fora"]["deter"], f"Focos de todos os satélites. {regras['fora']['focos_de_todos_os_satelites']}", *(m for r in recortes.values() for m in r.get("preliminares", {}).values())]
    aviso = f' <a href="../../{_html(inpe.pasta_no_site(regras))}/{LICENCA}">Aviso completo</a>.' if dados.aviso_no_site else ""
    lista = lambda itens: "<ul>" + "".join(f"<li>{_html(i)}</li>" for i in itens) + "</ul>"
    ressalvas = [*map(_na_pagina, regras["ressalvas"]), "Nesta página, as áreas estão arredondadas para duas casas decimais."]
    return f"""<section class="fonte__bloco" aria-labelledby="f-inpe">
<h3 id="f-inpe">Desmatamento e focos de queimada (INPE)</h3>
<dl class="ficha">
<dt>Órgão e pesquisa</dt><dd>{_html(base['orgao'])}. {_html(prodes['nome'])}. {_html(focos['nome'])}.</dd>
<dt>Acesso</dt><dd>{do_prodes}Focos, nos <a href="{_html(focos['listagem'])}">arquivos anuais do satélite de referência</a>.</dd>
<dt>Período de referência</dt><dd>{ate}Focos: de {anos[0]} a {anos[-1]}.</dd>
<dt>Atualização do PRODES</dt><dd>{_barras(prodes['atualizado_em'])}, como informa o INPE.</dd>
<dt>Satélite de referência</dt><dd>{_html(satelite['id'])}, desde {_barras(satelite['desde'])}.</dd>
<dt>Coleta</dt><dd>Arquivos baixados em {_dia(dados.coletado_em)}.</dd>
<dt>Licença</dt><dd><a href="{_html(licenca['url'])}">{_html(licenca['nome'])}</a> (CC BY-SA 4.0). {_html(prodes['atribuicao'])} {_html(focos['atribuicao'])} {_html(licenca['alteracoes'])} Quem adaptar e distribuir precisa usar a mesma licença.{aviso}</dd>
<dt>Supressão</dt><dd>Não se aplica. {_html(base['supressao']['motivo'])}</dd>
<dt>O que fica fora</dt><dd>{lista(fora)}</dd>
<dt>Ressalvas</dt><dd>{lista(ressalvas)}</dd>
</dl>
</section>"""
