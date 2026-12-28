"""Lavouras (PAM) e rebanhos (PPM) na página de município, com os arquivos já conferidos de `python -m pipeline.agropecuaria
coletar`. Entram no site por uma de duas opções de `python -m pipeline construir`:

- `--agropecuaria-local`, num build local: não muda o catálogo, não publica os arquivos e recusa rodar no CI;
- `--agropecuaria`, para publicar: só com `publicacao: {site: true}` em catalogo/agropecuaria.yaml. Também copia para o site o
  agropecuaria.json e os Parquets (`copiar`).

O HTML usa só tabelas puras e semânticas, sem SVG inline e sem JavaScript:
- cada lavoura e cada rebanho tem a própria linha, com a unidade no cabeçalho, e nenhum total junta dois deles: toneladas de
  culturas diferentes e cabeças de rebanhos diferentes não se somam;
- matrizes de suínos e galinhas dizem de que rebanho são parte, porque já estão no total dele;
- o que não é número sai por extenso: `-` é "zero", `...` é "sem dado", `..` é "não se aplica" e `X` é "sigilo". O "0" fica
  para o zero escrito na origem, que é um valor arredondado. O traço não é usado: no PIB e no Ideb, na mesma página, ele quer
  dizer que não há dado, e aqui o `-` da origem quer dizer zero;
- o ano mostrado é o último em que o IBGE tem dado do município. Os anos em que ele não tem nada ficam fora da série, numa
  frase que diz quais são;
- município fora da pesquisa, sem dado em ano nenhum ou com zero em tudo tem só o texto que diz isso, sem tabela;
- agropecuaria.json que não corresponde a catalogo/agropecuaria.yaml, arquivo que falta ou sobra, SHA-256 ou tamanho
  divergente e célula vazia sem sinal param o build com ErroAgropecuaria.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import yaml

CATALOGO = Path(__file__).resolve().parent.parent / "catalogo" / "agropecuaria.yaml"
LEITOR = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
RESUMO = "agropecuaria.json"
SIDRA = "https://sidra.ibge.gov.br/tabela/"
# Como em site.py: o Brasil não tem horário de verão desde 2019.
BRASILIA = timezone(timedelta(hours=-3))

ZERO, NAO_SE_APLICA, SEM_DADO, SIGILO = "-", "..", "...", "X"
# O que a página escreve no lugar de cada sinal da origem.
POR_EXTENSO = {ZERO: "zero", NAO_SE_APLICA: "não se aplica", SEM_DADO: "sem dado", SIGILO: "sigilo"}
LEGENDA = (
    (ZERO, "“zero” é o que o IBGE registrou como nenhum"),
    (0, "“0” é um valor pequeno, que o arredondamento levou a zero"),
    (SEM_DADO, "“sem dado” não é zero, é número que o IBGE não tem"),
    (NAO_SE_APLICA, "“não se aplica” é onde não cabe número"),
    (SIGILO, "“sigilo” não é zero, é número que o IBGE omite para não identificar quem informou"),
)
# Com espaço inseparável: "R$ mil" quebrado em duas linhas deixaria "R$" sozinho no cabeçalho.
FIXO = " "
VALOR = "valor_mil_reais"
# As colunas das lavouras, com o valor primeiro: é a ordem das linhas, e no celular as últimas colunas pedem rolagem.
COLUNAS = {VALOR: f"Valor da produção (R${FIXO}mil)", "quantidade_t": "Quantidade (t)", "area_colhida_ha": "Área colhida (ha)",
           "area_plantada_ha": "Área plantada (ha)"}
CABECAS = "cabeças"
# Quantas lavouras têm a série na página. Os rebanhos cabem todos, porque são uma coluna cada um.
LAVOURAS_NA_SERIE = 5
# Só o que muda entre as duas pesquisas no texto.
TEXTOS = {
    "pam": {"titulo": "Lavouras", "nome": "lavouras", "nas": "nas", "das": "das", "pesquisa": "Produção Agrícola Municipal (PAM)"},
    "ppm": {"titulo": "Rebanhos", "nome": "rebanhos", "nas": "nos", "das": "dos", "pesquisa": "Pesquisa da Pecuária Municipal (PPM)"},
}

Celula = int | str                                            # o número, ou o sinal da origem


class ErroAgropecuaria(RuntimeError):
    """Os arquivos locais da agropecuária não servem para montar a página."""


@dataclass
class Pesquisa:
    """A PAM ou a PPM. Em `linhas` só ficam as que têm algo além de `-`: são menos da metade, e as outras saem de `linha`."""
    regra: dict                                               # a tabela em catalogo/agropecuaria.yaml
    anos: list[int]
    modificacoes: dict[int, str]                               # início de cada dia de modificação em Brasília, em UTC
    presentes: dict[str, set[int]]                            # em que anos cada município está na tabela
    linhas: dict[str, dict[tuple[str, int], tuple[Celula, ...]]]
    maiores: dict[str, list[tuple[int, str]]]                 # por município, (ano, parte) em que a parte passa do total

    def linha(self, codigo: str, categoria: str, ano: int) -> tuple[Celula, ...]:
        """As células de uma categoria num ano, na ordem das variáveis. No ano em que a tabela não traz o município, `...`."""
        sinal = ZERO if ano in self.presentes[codigo] else SEM_DADO
        return self.linhas.get(codigo, {}).get((categoria, ano)) or (sinal,) * len(self.regra["variaveis"])


@dataclass
class DadosAgropecuaria:
    pesquisas: dict[str, Pesquisa]
    pedidos: list[dict]
    modificado_em: str                                        # a data mais recente na origem, AAAA-MM-DD
    coletado_em: str
    arquivos: dict[str, dict]
    resumo_sha256: str                                        # do agropecuaria.json que foi conferido
    regras: dict


# ---------------------------------------------------------------------------------------------------------------
# Números, listas e datas


def numero(valor: int) -> str:
    return f"{valor:,}".replace(",", ".")


def _celula(valor: Celula) -> str:
    return f'<td class="oculto">{POR_EXTENSO[valor]}</td>' if valor in POR_EXTENSO else f"<td>{numero(valor)}</td>"


def _tem_valor(linha: tuple[Celula, ...]) -> bool:
    """Se a linha tem o que mostrar: um número, mesmo o zero escrito, ou um valor que existe e está em sigilo."""
    return any(c == SIGILO or isinstance(c, int) for c in linha)


def _faixa(anos: list[int]) -> str:
    return str(anos[0]) if len(anos) == 1 else f"{anos[0]}–{anos[-1]}"


def _periodo(anos: list[int]) -> str:
    """Os anos por extenso, com os intervalos: "de 2013 a 2016 e em 2019"."""
    trechos: list[list[int]] = []
    for ano in anos:
        if trechos and ano == trechos[-1][-1] + 1:
            trechos[-1].append(ano)
        else:
            trechos.append([ano])
    return _lista([f"em {t[0]}" if len(t) == 1 else f"de {t[0]} a {t[-1]}" for t in trechos])


def _lista(itens: list[str]) -> str:
    return itens[0] if len(itens) == 1 else ", ".join(itens[:-1]) + " e " + itens[-1]


def _no_meio(rotulo: str) -> str:
    """O rótulo do catálogo no meio de uma frase, escapado."""
    return escape(rotulo[0].lower() + rotulo[1:], quote=True)


def _data(valor: object, formato: str) -> datetime | None:
    try:
        return datetime.strptime(valor, formato)
    except (TypeError, ValueError):
        return None


def _dia(iso: str) -> str:
    """Só a data, no horário de Brasília, como no resto do site."""
    return _data(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(BRASILIA).strftime("%d/%m/%Y")


# ---------------------------------------------------------------------------------------------------------------
# Leitura e validação


def _regras() -> dict:
    try:
        regras = yaml.load(CATALOGO.read_text(encoding="utf-8"), Loader=LEITOR)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as erro:
        raise ErroAgropecuaria(f"{CATALOGO}: não foi possível ler as regras ({erro})") from None
    if not isinstance(regras, dict):
        raise ErroAgropecuaria(f"{CATALOGO}: regras inválidas")
    return regras


def _conferir_resumo(resumo: object, regras: dict, onde: Path) -> None:
    """agropecuaria.json tem tudo o que a página mostra, e é o que catalogo/agropecuaria.yaml diz hoje."""
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroAgropecuaria(f"{onde}: {mensagem}")

    def igual(lido: object, esperado: dict, prefixo: str = "") -> None:
        for campo, valor in esperado.items():
            exigir(isinstance(lido, dict) and campo in lido, f"falta {prefixo}{campo}")
            exigir(lido[campo] == valor, f"{prefixo}{campo} diverge de catalogo/agropecuaria.yaml: rode de novo `python -m pipeline.agropecuaria coletar`")

    exigir(isinstance(resumo, dict), "estrutura inválida")
    base = regras["base"]
    igual(resumo, {"base": {c: base[c] for c in ("id", "nome", "orgao", "licenca")}, "supressao": base["supressao"],
                   "sinais": regras["sinais"], "ressalvas": regras["ressalvas"]})
    exigir(resumo["supressao"].get("aplica") is False and str(resumo["supressao"].get("motivo") or "").strip(), "supressao sem o motivo")
    exigir(_data(resumo.get("coletado_em"), "%Y-%m-%dT%H:%M:%SZ"), "sem a data da coleta")
    pedidos = resumo.get("pedidos")
    exigir(isinstance(pedidos, list) and pedidos and all(
        isinstance(p, dict) and str(p.get("url")).startswith(regras["coleta"]["origem"] + "/") and type(p.get("bytes")) is int
        and re.fullmatch(r"[0-9a-f]{64}", str(p.get("sha256"))) for p in pedidos), "pedidos sem o endereço, os bytes ou o SHA-256")

    serie = [str(a) for a in range(regras["anos"]["primeiro"], regras["anos"]["ultimo"] + 1)]
    exigir(isinstance(resumo.get("tabelas"), dict) and set(resumo["tabelas"]) == set(regras["tabelas"]), f"tabelas não são {sorted(regras['tabelas'])}")
    for sigla, regra in regras["tabelas"].items():
        lida = resumo["tabelas"][sigla]
        igual(lida, {c: regra[c] for c in ("tabela", "nome", "chave", "classificacao", "variaveis")} | {
            "categorias": {c: {k: r[k] for k in ("id", "nome", "rotulo", "desde", "parte_de") if k in r} for c, r in regra["categorias"].items()}}, f"{sigla}.")
        anos = lida.get("anos")
        exigir(isinstance(anos, dict) and list(anos) == serie, f"{sigla}: anos não são os de catalogo/agropecuaria.yaml ({serie[0]} a {serie[-1]})")
        for ano, ficha in anos.items():
            exigir(isinstance(ficha, dict) and type(ficha.get("municipios")) is int, f"{sigla} {ano} sem a cobertura")
            exigir(_data(ficha.get("modificacao"), "%d/%m/%Y"), f"{sigla} {ano} sem a data de modificação na origem")
            exigir(ficha.get("municipios_sem_dado") == sorted(c for c, m in regra["municipios_sem_dado"].items() if int(ano) <= m.get("ate", int(ano))),
                   f"{sigla} {ano}: municipios_sem_dado diverge de catalogo/agropecuaria.yaml")
            declaradas = [{"categoria": e["categoria"], "municipio": e["municipio"]} for e in regra.get("parte_maior_que_o_total", []) if e["ano"] == int(ano)]
            maiores = ficha.get("partes_maiores_que_o_total")
            exigir(isinstance(maiores, list) and all(m in declaradas for m in maiores),
                   f"{sigla} {ano}: partes_maiores_que_o_total diverge de catalogo/agropecuaria.yaml")
    esperados = {f"{sigla}/{c}.parquet" for sigla, regra in regras["tabelas"].items() for c in regra["categorias"]}
    arquivos = resumo.get("arquivos")
    exigir(isinstance(arquivos, dict) and set(arquivos) == esperados, "arquivos não são um por lavoura e um por rebanho do catálogo")
    for nome, meta in arquivos.items():
        exigir(isinstance(meta, dict) and all(type(meta.get(c)) is int for c in ("linhas", "bytes")) and isinstance(meta.get("sha256"), str),
               f"metadados inválidos para {nome}")


def _ler_parquet(bruto: bytes, regra: dict, categoria: str, linhas: int, onde: str) -> pa.Table:
    """O Parquet de uma categoria, com as colunas, os tipos e a regra dos sinais conferidos: número ou sinal, nunca os dois
    vazios."""
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroAgropecuaria(f"{onde}: {mensagem}")

    try:
        tabela = pq.read_table(io.BytesIO(bruto))
    except (OSError, pa.ArrowException, ValueError) as erro:
        raise ErroAgropecuaria(f"{onde}: não foi possível ler ({erro})") from None
    variaveis, chave = list(regra["variaveis"]), regra["chave"]
    esperadas = [chave, "codigo", "ano", *variaveis, "sinal"]
    exigir(tabela.schema.names == esperadas, f"colunas {tabela.schema.names}, esperadas {esperadas}")
    tipo = lambda coluna: tabela.schema.field(coluna).type
    # O código é texto: como número, perderia zeros à esquerda.
    for coluna in (chave, "codigo", "sinal"):
        exigir(pa.types.is_string(tipo(coluna)) or pa.types.is_large_string(tipo(coluna)), f"a coluna {coluna} precisa ser texto")
    for coluna in ("ano", *variaveis):
        exigir(pa.types.is_integer(tipo(coluna)), f"a coluna {coluna} precisa ser inteira")
    exigir(tabela.num_rows == linhas, f"tem {tabela.num_rows} linhas, e {RESUMO} declara {linhas}")
    exigir(set(tabela[chave].unique().to_pylist()) == {categoria}, f"a coluna {chave} tem outra coisa além de {categoria}")
    sinais = set(tabela["sinal"].unique().to_pylist()) - {None}
    exigir(sinais <= set(POR_EXTENSO), f"sinal desconhecido ({', '.join(sorted(sinais - set(POR_EXTENSO)))})")
    vazia = pc.is_null(tabela[variaveis[0]])
    for v in variaveis:
        exigir(not pc.any(pc.less(tabela[v], 0)).as_py(), f"{v} com número negativo")
        vazia = pc.or_(vazia, pc.is_null(tabela[v]))
    exigir(pc.all(pc.equal(vazia, pc.is_valid(tabela["sinal"]))).as_py(), "célula vazia sem sinal, ou sinal numa linha sem célula vazia")
    return tabela


def _presentes(tabela: pa.Table, anos: dict[str, dict], onde: str) -> dict[str, set[int]]:
    """Em que anos cada município está na tabela, com a cobertura que agropecuaria.json declara."""
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroAgropecuaria(f"{onde}: {mensagem}")

    presentes: dict[str, set[int]] = {}
    por_ano: Counter = Counter()
    for codigo, ano in zip(tabela["codigo"].to_pylist(), tabela["ano"].to_pylist()):
        exigir(isinstance(codigo, str) and re.fullmatch(r"[0-9]{7}", codigo), f"código de município inválido ({codigo!r})")
        exigir(str(ano) in anos, f"ano fora da série ({ano})")
        do_municipio = presentes.setdefault(codigo, set())
        exigir(ano not in do_municipio, f"linha repetida de município e ano ({codigo} em {ano})")
        do_municipio.add(ano)
        por_ano[str(ano)] += 1
    for ano, ficha in anos.items():
        exigir(por_ano[ano] == ficha["municipios"], f"{ano} tem {por_ano[ano]} municípios, e {RESUMO} declara {ficha['municipios']}")
        sobram = [c for c in ficha["municipios_sem_dado"] if int(ano) in presentes.get(c, ())]
        exigir(not sobram, f"{ano} tem linha de {sobram}, que {RESUMO} declara sem dado")
    return presentes


def _guardar(tabela: pa.Table, categoria: str, variaveis: list[str], linhas: dict) -> None:
    """Põe em `linhas` as da categoria que têm algo além de `-`, com o sinal no lugar de cada célula vazia."""
    so_zero = pc.equal(tabela["sinal"], ZERO)
    for v in variaveis:
        so_zero = pc.and_kleene(so_zero, pc.is_null(tabela[v]))
    com_algo = tabela.filter(pc.invert(pc.fill_null(so_zero, False)))
    colunas = [com_algo[v].to_pylist() for v in variaveis]
    for codigo, ano, sinal, *celulas in zip(com_algo["codigo"].to_pylist(), com_algo["ano"].to_pylist(), com_algo["sinal"].to_pylist(), *colunas):
        linhas.setdefault(codigo, {})[categoria, ano] = tuple(sinal if c is None else c for c in celulas)


def _pesquisa(sigla: str, brutos: dict[str, bytes], resumo: dict, regras: dict, pasta: Path) -> Pesquisa:
    regra, anos = regras["tabelas"][sigla], resumo["tabelas"][sigla]["anos"]
    linhas: dict = {}
    primeira = presentes = None
    for categoria in regra["categorias"]:
        nome = f"{sigla}/{categoria}.parquet"
        tabela = _ler_parquet(brutos[nome], regra, categoria, resumo["arquivos"][nome]["linhas"], f"{pasta}: {nome}")
        if primeira is None:
            primeira, presentes = tabela, _presentes(tabela, anos, f"{pasta}: {nome}")
        # A coleta grava as mesmas chaves, na mesma ordem, em todos os arquivos de uma pesquisa.
        elif not (tabela["codigo"].equals(primeira["codigo"]) and tabela["ano"].equals(primeira["ano"])):
            raise ErroAgropecuaria(f"{pasta}: {nome}: municípios e anos diferentes dos outros arquivos de {sigla}")
        _guardar(tabela, categoria, list(regra["variaveis"]), linhas)
    maiores: dict[str, list[tuple[int, str]]] = {}
    for ano, ficha in anos.items():
        for item in ficha["partes_maiores_que_o_total"]:
            maiores.setdefault(item["municipio"], []).append((int(ano), item["categoria"]))
    modificacoes = {int(a): _data(f["modificacao"], "%d/%m/%Y").strftime("%Y-%m-%dT03:00:00Z") for a, f in anos.items()}
    return Pesquisa(regra=regra, anos=list(modificacoes), modificacoes=modificacoes, presentes=presentes, linhas=linhas, maiores=maiores)


def carregar(pasta: Path) -> DadosAgropecuaria:
    """Lê e valida os arquivos de `python -m pipeline.agropecuaria coletar`, indexando por município (7 dígitos)."""
    pasta, regras = Path(pasta), _regras()
    caminho = pasta / RESUMO
    if not caminho.is_file():
        raise ErroAgropecuaria(f"{pasta}: falta {RESUMO}; rode antes `python -m pipeline.agropecuaria coletar`")
    try:
        lido = caminho.read_bytes()
        resumo = json.loads(lido.decode("utf-8"))
    except (OSError, ValueError) as erro:
        raise ErroAgropecuaria(f"{caminho}: JSON inválido ({erro})") from None
    _conferir_resumo(resumo, regras, caminho)
    sobra = sorted({p.relative_to(pasta).as_posix() for p in pasta.rglob("*.parquet")} - set(resumo["arquivos"]))
    if sobra:
        raise ErroAgropecuaria(f"{pasta}: arquivos fora de {RESUMO}: {', '.join(sobra)}")
    brutos = {}
    for nome, meta in resumo["arquivos"].items():
        if not (pasta / nome).is_file():
            raise ErroAgropecuaria(f"{pasta}: falta o arquivo declarado {nome}")
        brutos[nome] = bruto = (pasta / nome).read_bytes()
        if len(bruto) != meta["bytes"]:
            raise ErroAgropecuaria(f"{pasta}: {nome} tem {len(bruto)} bytes, mas {RESUMO} declara {meta['bytes']}")
        if hashlib.sha256(bruto).hexdigest() != meta["sha256"]:
            raise ErroAgropecuaria(f"{pasta}: SHA-256 de {nome} não confere com {RESUMO}")
    modificado = max(_data(f["modificacao"], "%d/%m/%Y") for t in resumo["tabelas"].values() for f in t["anos"].values())
    return DadosAgropecuaria(pesquisas={sigla: _pesquisa(sigla, brutos, resumo, regras, pasta) for sigla in regras["tabelas"]},
                             pedidos=resumo["pedidos"], modificado_em=modificado.strftime("%Y-%m-%d"), coletado_em=resumo["coletado_em"],
                             arquivos=resumo["arquivos"], resumo_sha256=hashlib.sha256(lido).hexdigest(), regras=regras)


def copiar(pasta: Path, destino: Path, dados: DadosAgropecuaria) -> list[str]:
    """Copia para `destino` o agropecuaria.json e os Parquets que ele lista, e nenhum outro arquivo de `pasta`. `dados` é o que
    `carregar` leu dela: os arquivos precisam ser os mesmos que foram conferidos e desenhados."""
    pasta, destino = Path(pasta), Path(destino)
    if destino.exists():
        raise ErroAgropecuaria(f"{destino}: já existe no site e misturaria duas versões")
    lidos = {nome: (pasta / nome).read_bytes() for nome in (RESUMO, *dados.arquivos)}
    if hashlib.sha256(lidos[RESUMO]).hexdigest() != dados.resumo_sha256:
        raise ErroAgropecuaria(f"{pasta / RESUMO}: mudou depois de conferido")
    for nome, meta in dados.arquivos.items():
        if len(lidos[nome]) != meta["bytes"] or hashlib.sha256(lidos[nome]).hexdigest() != meta["sha256"]:
            raise ErroAgropecuaria(f"{pasta / nome}: mudou depois de conferido")
    for nome, bruto in lidos.items():
        (destino / nome).parent.mkdir(parents=True, exist_ok=True)
        (destino / nome).write_bytes(bruto)
    return sorted(lidos)


# ---------------------------------------------------------------------------------------------------------------
# Seção da página


def _tabela(cabecalho: list[str], linhas: list[str]) -> str:
    colunas = "".join(f'<th scope="col">{escape(c, quote=True)}</th>' for c in cabecalho)
    return f'<div class="rolagem"><table class="tabela"><thead><tr>{colunas}</tr></thead><tbody>{"".join(linhas)}</tbody></table></div>'


def _tr(rotulo: str, celulas: tuple[Celula, ...], classe: str = "") -> str:
    return f'<tr{classe}><th scope="row">{escape(rotulo, quote=True)}</th>{"".join(map(_celula, celulas))}</tr>'


def _rotulo(regra: dict, categoria: str) -> str:
    """O nome da categoria, que diz de que rebanho ela é parte: quem lê só uma linha não soma a parte com o total."""
    item = regra["categorias"][categoria]
    total = item.get("parte_de")
    return item["rotulo"] + (f", parte de {regra['categorias'][total]['rotulo'].lower()}" if total else "")


def _legenda(linhas: list[tuple[Celula, ...]]) -> str:
    """Só o que aparece nas linhas: o que não é número, e o zero escrito, que é um."""
    achados = {c for linha in linhas for c in linha if c in POR_EXTENSO or c == 0}
    textos = [texto for sinal, texto in LEGENDA if sinal in achados]
    return f"<p>Nas células, {'; '.join(textos)}.</p>" if textos else ""


def _com_informacao(pesquisa: Pesquisa, codigo: str) -> list[int]:
    """Os anos em que o IBGE tem dado do município em alguma categoria, mesmo que seja zero em todas."""
    return [ano for ano in pesquisa.anos
            if any(set(pesquisa.linha(codigo, c, ano)) - {SEM_DADO, NAO_SE_APLICA} for c in pesquisa.regra["categorias"])]


def _sem_valor(sigla: str, pesquisa: Pesquisa, codigo: str, ano: int) -> str:
    """O que não entrou na tabela do ano, separado pelo motivo: zero, sem dado e não se aplica são três coisas."""
    categorias, por_sinal = pesquisa.regra["categorias"], {}
    for categoria in categorias:
        linha = pesquisa.linha(codigo, categoria, ano)
        # Sem número e sem sigilo, a linha tem um sinal só: a coleta recusa dois diferentes na mesma.
        if not _tem_valor(linha):
            por_sinal.setdefault(linha[0], []).append(_no_meio(categorias[categoria]["rotulo"]))
    texto = TEXTOS[sigla]
    if len(por_sinal.get(ZERO, ())) == len(categorias):
        return f'<p class="nota">Em {ano}, o IBGE registra zero {texto["nas"]} {len(categorias)} {texto["nome"]} desta página.</p>'
    frases = []
    if ZERO in por_sinal:
        frases.append(f"Com zero em {ano}: {_lista(por_sinal[ZERO])}.")
    if SEM_DADO in por_sinal:
        frases.append(f"Sem dado em {ano}, o que não é zero: {_lista(por_sinal[SEM_DADO])}.")
    if NAO_SE_APLICA in por_sinal:
        frases.append(f"Não se aplica em {ano}: {_lista(por_sinal[NAO_SE_APLICA])}.")
    return f"<p>{' '.join(frases)}</p>" if frases else ""


def _valor(linha: tuple[Celula, ...], regra: dict) -> int:
    """O valor da produção para pôr em ordem. Sem número, a lavoura vai depois das que têm."""
    valor = linha[list(regra["variaveis"]).index(VALOR)]
    return valor if isinstance(valor, int) else -1


def _lavouras(pesquisa: Pesquisa, codigo: str, com_informacao: list[int]) -> str:
    regra, categorias, ano = pesquisa.regra, pesquisa.regra["categorias"], com_informacao[-1]
    posicoes = [list(regra["variaveis"]).index(v) for v in COLUNAS]
    tr = lambda rotulo, linha: _tr(rotulo, tuple(linha[i] for i in posicoes))
    do_ano = {c: linha for c in categorias if _tem_valor(linha := pesquisa.linha(codigo, c, ano))}
    partes = []
    if do_ano:
        ordem = sorted(do_ano, key=lambda c: -_valor(do_ano[c], regra))
        partes += [_tabela(["Lavoura", *COLUNAS.values()], [tr(categorias[c]["rotulo"], do_ano[c]) for c in ordem]), _legenda(list(do_ano.values()))]
    partes.append(_sem_valor("pam", pesquisa, codigo, ano))
    # A série começa pelas que o município ainda tem, da maior para a menor, e segue com as que ele deixou de ter.
    ultimos = {c: max(anos) for c in categorias if (anos := [a for a in com_informacao if _tem_valor(pesquisa.linha(codigo, c, a))])}
    ordem = sorted(ultimos, key=lambda c: (-ultimos[c], -_valor(pesquisa.linha(codigo, c, ultimos[c]), regra)))
    if ordem and len(com_informacao) > 1:
        escolhidas = ordem[:LAVOURAS_NA_SERIE]
        corpo, todas = [], []
        for c in escolhidas:
            linhas = {a: pesquisa.linha(codigo, c, a) for a in reversed(com_informacao)}
            todas += linhas.values()
            corpo.append(f"<h4>{escape(categorias[c]['rotulo'], quote=True)}</h4>\n" + _tabela(["Ano", *COLUNAS.values()], [tr(str(a), l) for a, l in linhas.items()]))
        criterio = (f"<p>Das {len(ordem)} lavouras com registro no período, estão aqui as {len(escolhidas)} mais recentes e de maior valor.</p>\n"
                    if len(ordem) > len(escolhidas) else "")
        partes.append(f'<details class="detalhe"><summary>Série das principais lavouras ({_faixa(com_informacao)})</summary>\n{criterio}'
                      + "\n".join([*corpo, _legenda(todas)]).rstrip() + "\n</details>")
    return "\n".join(p for p in partes if p)


def _rebanhos(pesquisa: Pesquisa, codigo: str, com_informacao: list[int]) -> str:
    regra, categorias, ano = pesquisa.regra, pesquisa.regra["categorias"], com_informacao[-1]
    do_ano = {c: linha for c in categorias if _tem_valor(linha := pesquisa.linha(codigo, c, ano))}
    partes = []
    if do_ano:
        # A ordem é a do catálogo, com a parte logo abaixo do total dela: pôr em ordem de tamanho compararia bois com galinhas.
        linhas = [_tr(_rotulo(regra, c), linha, ' class="situacao"' if "parte_de" in categorias[c] else "") for c, linha in do_ano.items()]
        partes += [_tabela(["Rebanho", f"{ano} ({CABECAS})"], linhas), _legenda(list(do_ano.values()))]
        dentro = [f"{_no_meio(categorias[c]['rotulo'])} já estão em {_no_meio(categorias[categorias[c]['parte_de']]['rotulo'])}" for c in do_ano if "parte_de" in categorias[c]]
        if dentro:
            partes.append(f'<p class="nota">Não some a parte com o total: {_lista(dentro)}.</p>')
    partes.append(_sem_valor("ppm", pesquisa, codigo, ano))
    com_valor = [c for c in categorias if any(_tem_valor(pesquisa.linha(codigo, c, a)) for a in com_informacao)]
    if com_valor and len(com_informacao) > 1:
        linhas = {a: tuple(cel for c in com_valor for cel in pesquisa.linha(codigo, c, a)) for a in reversed(com_informacao)}
        tabela = _tabela(["Ano", *(f"{_rotulo(regra, c)} ({CABECAS})" for c in com_valor)], [_tr(str(a), l) for a, l in linhas.items()])
        partes.append(f'<details class="detalhe"><summary>Série dos rebanhos ({_faixa(com_informacao)})</summary>\n'
                      + "\n".join([tabela, _legenda(list(linhas.values()))]).rstrip() + "\n</details>")
    texto = lambda celula: POR_EXTENSO.get(celula) or numero(celula)
    for quando, parte in pesquisa.maiores.get(codigo, []):
        total = categorias[parte]["parte_de"]
        (da_parte,), (do_total,) = pesquisa.linha(codigo, parte, quando), pesquisa.linha(codigo, total, quando)
        partes.append(f'<p class="nota">Em {quando}, o IBGE publica mais {_no_meio(categorias[parte]["rotulo"])} ({texto(da_parte)}) do que '
                      f'{_no_meio(categorias[total]["rotulo"])} ({texto(do_total)}), embora a parte esteja no total. Os números estão como na origem.</p>')
    return "\n".join(p for p in partes if p)


def _bloco(sigla: str, pesquisa: Pesquisa, codigo: str, nome: str) -> str:
    texto, desenhar = TEXTOS[sigla], {"pam": _lavouras, "ppm": _rebanhos}[sigla]
    vazio = lambda frase: f'<h3>{texto["titulo"]}</h3>\n<p class="nota">{frase}</p>'
    if codigo not in pesquisa.presentes:
        return vazio(f"A {texto['pesquisa']}, do IBGE, não traz {nome} {_periodo(pesquisa.anos)}. A ausência não é zero.")
    anos = _com_informacao(pesquisa, codigo)
    faltam = [a for a in pesquisa.anos if a not in anos]
    falta = f"O IBGE não tem dado {texto['das']} {texto['nome']} de {nome} {_periodo(faltam)}. A falta de dado não é zero." if faltam else ""
    if not anos:
        return vazio(falta)
    if all(set(pesquisa.linha(codigo, c, a)) == {ZERO} for c in pesquisa.regra["categorias"] for a in anos):
        zero = f"O IBGE registra zero {texto['nas']} {len(pesquisa.regra['categorias'])} {texto['nome']} desta página, em {nome}, {_periodo(anos)}."
        return vazio(f"{zero} {falta}".rstrip())
    partes = [f'<h3>{texto["titulo"]} em {anos[-1]}</h3>']
    if falta:
        antigo = f" O que está abaixo é de {anos[-1]}, o último ano com informação." if anos[-1] != pesquisa.anos[-1] else ""
        partes.append(f'<p class="nota">{falta}{antigo}</p>')
    return "\n".join([*partes, desenhar(pesquisa, codigo, anos)])


def secao(municipio: dict, dados: DadosAgropecuaria) -> str:
    """Seção da agropecuária da página de município: lavouras e rebanhos do último ano com dado, e as séries recolhidas."""
    nome = escape(municipio["nome"], quote=True)
    blocos = {sigla: _bloco(sigla, pesquisa, municipio["codigo"], nome) for sigla, pesquisa in dados.pesquisas.items()}
    # Sem tabela, não há o que explicar.
    abre = ""
    if any("<table" in b for b in blocos.values()):
        valor = (" O valor da produção está em milhares de reais (R$ mil), a preços correntes, sem correção pela inflação."
                 if "<table" in blocos["pam"] else "")
        abre = (f"<p>Lavouras e rebanhos de {nome}, cada um na sua linha: toneladas de lavouras diferentes não se somam, nem cabeças de "
                f"rebanhos diferentes.{valor}</p>\n")
    return ('<section class="agropecuaria" aria-labelledby="agropecuaria">\n<h2 id="agropecuaria">Agropecuária</h2>\n'
            + abre + "\n".join(blocos.values()) + "\n</section>")


# ---------------------------------------------------------------------------------------------------------------
# Fonte e método


def ultima_alteracao(dados: DadosAgropecuaria) -> str:
    """Data ISO (UTC) da modificação mais recente na origem. O IBGE só diz o dia: vale o começo dele, em Brasília."""
    return f"{dados.modificado_em}T03:00:00Z"


def fonte(dados: DadosAgropecuaria, coleta: dict | None = None) -> str:
    """Bloco da agropecuária no painel Fonte e método. `coleta` é a do IBGE, das outras seções: a data mostrada aqui é a de
    agropecuaria.json, que não é a mesma."""
    base, tabelas = dados.regras["base"], dados.regras["tabelas"]
    # O catálogo marca os sinais com crase.
    texto = lambda t: re.sub(r"`([^`]+)`", r"<code>\1</code>", escape(t, quote=True))
    lista = lambda itens: "<ul>" + "".join(f"<li>{i}</li>" for i in itens) + "</ul>"
    acesso = " e ".join(f'<a href="{SIDRA}{t["tabela"]}">tabela {t["tabela"]}</a> ({TEXTOS[s]["nome"]})' for s, t in tabelas.items())
    ano, mes, dia = dados.modificado_em.split("-")
    megabytes = f"{sum(p['bytes'] for p in dados.pedidos) / 1e6:.1f}".replace(".", ",")
    sinais = [f"<code>{escape(s, quote=True)}</code> sai como “{POR_EXTENSO[s]}”: {texto(dados.regras['sinais'][s])}." for s in POR_EXTENSO]
    sinais.append("“0” é o zero escrito na origem: um valor que o arredondamento levou a zero.")
    return f"""<section class="fonte__bloco" aria-labelledby="f-agropecuaria">
<h3 id="f-agropecuaria">Lavouras e rebanhos (IBGE)</h3>
<dl class="ficha">
<dt>Órgão e pesquisa</dt><dd>{escape(base['orgao'], quote=True)}. {escape(base['nome'], quote=True)}.</dd>
<dt>Acesso</dt><dd>Na SIDRA, {acesso}, para conferir cada número.</dd>
<dt>Período de referência</dt><dd>{_faixa(dados.pesquisas['pam'].anos)}</dd>
<dt>Cobertura</dt><dd>As {len(tabelas['pam']['categorias'])} lavouras de maior valor no país, entre as medidas em toneladas, e os {len(tabelas['ppm']['categorias'])} rebanhos da pesquisa. Uma lavoura que não está na lista pode existir no município.</dd>
<dt>Unidades</dt><dd>Área em hectares (ha), quantidade em toneladas (t), valor da produção em R$ mil, arredondado pelo IBGE em cada município, e rebanhos em cabeças.</dd>
<dt>Sinais do IBGE</dt><dd>{lista(sinais)}</dd>
<dt>Coleta</dt><dd>{len(dados.pedidos)} respostas da API de agregados do IBGE ({megabytes} MB), modificadas na origem até {dia}/{mes}/{ano} e coletadas em {_dia(dados.coletado_em)}. A coleta guarda o endereço e o SHA-256 de cada uma.</dd>
<dt>Supressão</dt><dd>Não se aplica. {texto(base['supressao']['motivo'])}</dd>
<dt>Ressalvas</dt><dd>{lista(map(texto, dados.regras['ressalvas']))}</dd>
</dl>
</section>"""
