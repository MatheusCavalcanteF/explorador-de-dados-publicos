"""Eleições na página de município, com os arquivos já conferidos de `python -m pipeline.tse coletar`. Entram no site por uma de duas
opções de `python -m pipeline construir`:

- `--tse-local`, num build local: não muda o catálogo, não publica os arquivos e recusa rodar no CI;
- `--tse`, para publicar: só com `publicacao: {site: true}` em catalogo/tse.yaml. Também copia para o site o tse.json e os quatro
  Parquets (`copiar`).

O HTML usa só tabelas puras e semânticas, sem SVG inline e sem JavaScript, e é curto, porque divide a página com as outras bases:
- à vista, só presidente e prefeito, cada um na eleição mais recente, com uma coluna por turno. Nenhum número junta turnos nem cargos;
- recolhidos, todos os cargos e turnos dos três anos, e os partidos mais votados para quatro cargos, com os outros numa linha só;
- município sem eleição num ano tem o motivo, que é o do catálogo. Eleição refeita depois é avisada: os números são os da original;
- onde o arquivo do TSE por partido está incompleto, a página diz isso e não mostra tabela nenhuma daquele cargo;
- anulados, sub judice, em separado e seções não instaladas só aparecem onde houve algum. A página diz isso;
- tse.json que não corresponde a catalogo/tse.yaml, arquivo que falta ou sobra, SHA-256 ou tamanho divergente, município a mais ou a
  menos, conta que não fecha e soma do país diferente da declarada param o build com ErroTse.
"""
from __future__ import annotations

import collections
import hashlib
import io
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from . import dtb, tse
from .contrato import ErroDeContrato
from .tse import MEDIDAS, PARTIDOS, RESUMO, VOTACAO

# Como em site.py: o Brasil não tem horário de verão desde 2019.
BRASILIA = timezone(timedelta(hours=-3))
PORTAL = "https://dadosabertos.tse.jus.br/dataset/"
CORRESPONDENCIA = PORTAL + "codigos-oficiais-de-uf-e-municipios-segundo-o-tse-e-o-ibge"
SHA256 = re.compile(r"[0-9a-f]{64}")
ESQUEMA_VOTACAO = {"codigo": pa.string(), "ano": pa.int16(), "turno": pa.int8(), "cargo": pa.string(), "votos_por_eleitor": pa.int8(),
                   **dict.fromkeys(MEDIDAS, pa.int32()), "partidos_completos": pa.bool_()}
ESQUEMA_PARTIDOS = {"ano": pa.int16(), "turno": pa.int8(), "cargo": pa.string(), "codigo": pa.string(), "partido": pa.int16(), "sigla": pa.string(),
                    "votos_nominais": pa.int32(), "votos_legenda": pa.int32()}

DESTAQUES = ("presidente", "prefeito")
COM_PARTIDOS = ("presidente", "deputado_federal", "prefeito", "vereador")
PRINCIPAIS = 5
# Medida: o rótulo da linha, nas tabelas à vista, e o da coluna, na recolhida.
SEMPRE = {"aptos": ("Eleitores aptos", "Aptos"), "comparecimento": ("Comparecimento", "Comparecimento"), "abstencoes": ("Abstenções", "Abstenções"),
          "votos_validos": ("Votos válidos", "Válidos"), "votos_brancos": ("Votos brancos", "Brancos"), "votos_nulos": ("Votos nulos", "Nulos")}
SE_HOUVER = {"votos_anulados": ("Votos anulados", "Anulados"), "votos_sub_judice": ("Anulados sub judice", "Sub judice"),
             "votos_em_separado": ("Apurados em separado", "Em separado"), "aptos_sem_secao": ("Aptos de seções não instaladas", "Sem seção")}
# As ressalvas do catálogo falam também das colunas e dos arquivos. Na página, sem eles.
NA_PAGINA = {", e partidos_completos é falso": "", "fica fora da tabela, com o total em tse.json": "fica fora destes números",
             "partido com a votação toda anulada aparece com zero": "partido com a votação toda anulada não entra na lista"}


class ErroTse(RuntimeError):
    """Os arquivos do TSE não servem para montar a página."""


@dataclass
class DadosTse:
    """As eleições conferidas e indexadas por código de município de 7 dígitos (acesso O(1)). A chave é sempre (ano, turno, cargo)."""
    votacao: dict[str, dict[tuple[int, int, str], dict[str, int]]]
    partidos: dict[str, dict[tuple[int, int, str], list[tuple[str, int]]]]    # só dos cargos e anos que a página mostra, já em ordem de votos
    incompletos: dict[str, list[tuple[int, int, str]]]                        # o arquivo por partido não traz todos os votos
    suplementares: dict[str, list[tuple[int, str, str]]]                      # (ano da original, cargo, data da suplementar)
    fontes: dict[str, dict[str, dict]]                                        # {"correspondencia" ou ano: {arquivo: fonte}}
    totalizacoes: dict[int, str]
    coletado_em: str
    arquivos: dict[str, dict]
    resumo_sha256: str                                                        # do tse.json que foi conferido
    regras: dict


# ---------------------------------------------------------------------------------------------------------------
# Números, listas e datas


def numero(valor: int) -> str:
    return f"{valor:,}".replace(",", ".")


def _lista(itens: list[str]) -> str:
    return itens[0] if len(itens) == 1 else ", ".join(itens[:-1]) + " e " + itens[-1]


def _barras(iso: str) -> str:
    """2026-12-18 é 18/12/2026."""
    return "/".join(reversed(iso.split("-")))


def _data(valor: object, formato: str) -> datetime | None:
    try:
        return datetime.strptime(valor, formato)
    except (TypeError, ValueError):
        return None


def _html(texto: object) -> str:
    return escape(str(texto), quote=True)


# ---------------------------------------------------------------------------------------------------------------
# O que cada eleição tem, pelo catálogo


def _cargos(eleicao: dict, turno: int) -> list[str]:
    return [c for lista in eleicao["turnos"].get(turno, {}).get("codigos", {}).values() for c in lista]


def _mais_recente(cargo: str, regras: dict) -> int:
    return max(ano for ano, e in regras["eleicoes"].items() if cargo in _cargos(e, 1))


# ---------------------------------------------------------------------------------------------------------------
# Leitura e validação


def _exigencia(onde: str):
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroTse(f"{onde}: {mensagem}")
    return exigir


def _conferir_fonte(item: object, url: str, onde: str, exigir) -> None:
    exigir(isinstance(item, dict) and item.get("url") == url, f"{onde}: o endereço diverge de catalogo/tse.yaml")
    exigir(type(item.get("bytes")) is int and item["bytes"] > 0 and SHA256.fullmatch(str(item.get("sha256"))), f"{onde}: sem bytes ou SHA-256")
    exigir(tse.modificado(item.get("last_modified")) and tse.instante(item.get("gerado_em")), f"{onde}: sem a data de modificação ou a de geração")


def _conferir_resumo(resumo: object, regras: dict, onde: Path) -> None:
    """tse.json tem tudo o que a página mostra, e é o que catalogo/tse.yaml diz hoje."""
    exigir = _exigencia(str(onde))
    exigir(isinstance(resumo, dict), "estrutura inválida")
    base, origem = regras["base"], regras["coleta"]["arquivos"]
    esperado = {"base": {c: base[c] for c in ("id", "nome", "orgao", "licenca")}, "supressao": base["supressao"], "cargos": {n: c["rotulo"] for n, c in regras["cargos"].items()},
                "medidas": MEDIDAS, "ressalvas": regras["ressalvas"]}
    for campo, valor in esperado.items():
        exigir(campo in resumo, f"falta {campo}")
        exigir(resumo[campo] == valor, f"{campo} diverge de catalogo/tse.yaml: rode de novo `python -m pipeline.tse coletar`")
    exigir(_data(resumo.get("coletado_em"), "%Y-%m-%dT%H:%M:%SZ"), "sem a data da coleta")
    tabela = resumo.get("correspondencia")
    exigir(isinstance(tabela, dict) and type(tabela.get("municipios")) is int and tabela.get("nomes_diferentes") == regras["nomes_diferentes"],
           "correspondencia diverge de catalogo/tse.yaml")
    _conferir_fonte(tabela.get("fonte"), origem["correspondencia"]["url"], "correspondencia", exigir)

    anos = resumo.get("anos")
    exigir(isinstance(anos, dict) and list(anos) == [str(a) for a in regras["eleicoes"]], f"as eleições não são as de catalogo/tse.yaml, {list(regras['eleicoes'])}")
    for ano, eleicao in regras["eleicoes"].items():
        item = anos[str(ano)]
        exigir(isinstance(item, dict) and all(item.get(c) == eleicao[c] for c in ("rotulo", "sem_eleicao")), f"{ano}: rotulo ou sem_eleicao diverge de catalogo/tse.yaml")
        exigir(_data(item.get("ultima_totalizacao"), "%Y-%m-%d"), f"{ano}: sem a data da última totalização")
        exigir(isinstance(item.get("fontes"), dict) and set(item["fontes"]) == {"detalhe", "partidos"}, f"{ano}: fontes não são detalhe e partidos")
        for nome, fonte_ in item["fontes"].items():
            _conferir_fonte(fonte_, origem[nome]["url"].format(ano=ano), f"{ano}, {nome}", exigir)
        turnos = item.get("turnos")
        exigir(isinstance(turnos, dict) and list(turnos) == [str(t) for t in eleicao["turnos"]], f"{ano}: turnos divergem de catalogo/tse.yaml")
        for turno, t in eleicao["turnos"].items():
            declarado = turnos[str(turno)]
            exigir(isinstance(declarado, dict) and declarado.get("data") == t["data"] and isinstance(declarado.get("cargos"), dict)
                   and list(declarado["cargos"]) == _cargos(eleicao, turno), f"{ano}, turno {turno}: data ou cargos divergem de catalogo/tse.yaml")
            for cargo, c in declarado["cargos"].items():
                exigir(isinstance(c, dict) and type(c.get("municipios")) is int and isinstance(c.get("nos_municipios"), dict) and set(c["nos_municipios"]) == set(MEDIDAS),
                       f"{ano}, turno {turno}, {cargo}: sem os totais do país")
        exigir(isinstance(item.get("partidos"), dict) and all(n.isdigit() and isinstance(s, str) and s for n, s in item["partidos"].items()), f"{ano}: sem a lista de partidos")
        exigir(isinstance(item.get("partidos_incompletos"), list) and all(isinstance(p, dict) and set(p) == {"codigo", "turno", "cargo"} for p in item["partidos_incompletos"])
               and len({p["codigo"] for p in item["partidos_incompletos"]}) <= eleicao["partidos_incompletos"], f"{ano}: partidos_incompletos fora do que catalogo/tse.yaml aceita")
        suplementares = item.get("suplementares_fora_das_tabelas")
        exigir(isinstance(suplementares, list) and all(isinstance(s, dict) and _data(s.get("data"), "%Y-%m-%d") and isinstance(s.get("cargo"), str)
                                                       and isinstance(s.get("municipios"), list) for s in suplementares), f"{ano}: suplementares sem data, cargo ou municípios")

    arquivos, nomes = resumo.get("arquivos"), set(tse.nomes_dos_arquivos(regras)) - {RESUMO}
    exigir(isinstance(arquivos, dict) and set(arquivos) == nomes, f"arquivos não são {sorted(nomes)}")
    for nome, meta in arquivos.items():
        exigir(isinstance(meta, dict) and all(type(meta.get(c)) is int for c in ("linhas", "bytes")) and SHA256.fullmatch(str(meta.get("sha256"))), f"metadados inválidos para {nome}")


def _ler_parquet(bruto: bytes, esquema: dict, chave: list[str], linhas: int, onde: str) -> pa.Table:
    """Um dos Parquets, com as colunas, os tipos, os códigos, os números e a chave sem repetição conferidos."""
    exigir = _exigencia(onde)
    try:
        lida = pq.read_table(io.BytesIO(bruto))
    except (OSError, pa.ArrowException, ValueError) as erro:
        raise ErroTse(f"{onde}: não foi possível ler ({erro})") from None
    # Coluna a mais também para: é por ela que o nome de alguém chegaria aqui.
    achadas = {c.name: c.type for c in lida.schema}
    exigir(list(achadas) == list(esquema), f"colunas {list(achadas)}, esperadas {list(esquema)}")
    exigir(achadas == esquema, f"tipo trocado em {[c for c in esquema if achadas[c] != esquema[c]]}")
    exigir(lida.num_rows == linhas and linhas > 0, f"tem {lida.num_rows} linhas, e {RESUMO} declara {linhas}")
    for coluna, tipo in esquema.items():
        exigir(not lida[coluna].null_count, f"{coluna} com valor vazio")
        exigir(tipo != pa.int32() or pc.min(lida[coluna]).as_py() >= 0, f"{coluna} com número negativo")
    invalidos = [c for c in pc.unique(lida["codigo"]).to_pylist() if not tse.CODIGO_IBGE.fullmatch(c)]
    exigir(not invalidos, f"código de município inválido ({invalidos[:3]})")
    exigir(lida.group_by(chave).aggregate([]).num_rows == linhas, "linha repetida")
    return lida


def _indexar_votacao(tabela: pa.Table, resumo: dict, regras: dict, onde: str) -> tuple[dict, set]:
    """({código: {(ano, turno, cargo): medidas}}, {(código, ano, turno, cargo) sem o voto por partido}), com a cobertura, as contas de cada
    linha e os totais do país conferidos."""
    exigir, votacao, incompletos = _exigencia(onde), {}, set()
    somas = collections.defaultdict(lambda: dict.fromkeys(MEDIDAS, 0))
    for l in tabela.to_pylist():
        codigo, ano, turno, cargo, por_eleitor, completos = (l.pop(c) for c in ("codigo", "ano", "turno", "cargo", "votos_por_eleitor", "partidos_completos"))
        eleicao, lugar = regras["eleicoes"].get(ano), f"{codigo}, {cargo}, turno {turno} de {ano}"
        exigir(eleicao and cargo in _cargos(eleicao, turno), f"eleição, turno ou cargo que catalogo/tse.yaml não traz ({lugar})")
        exigir(por_eleitor == eleicao["votos_por_eleitor"].get(cargo, 1), f"votos por eleitor diferente do catálogo ({lugar})")
        exigir(l["aptos"] == l["comparecimento"] + l["abstencoes"] + l["aptos_sem_secao"], f"os aptos não fecham ({lugar})")
        exigir(l["votos"] == l["comparecimento"] * por_eleitor == sum(l[m] for m in ("votos_validos", "votos_brancos", "votos_nulos", "votos_anulados", "votos_sub_judice", "votos_em_separado")),
               f"os votos não fecham ({lugar})")
        exigir(l["votos_validos"] == l["votos_nominais"] + l["votos_legenda"], f"os votos válidos não fecham ({lugar})")
        votacao.setdefault(codigo, {})[ano, turno, cargo] = l
        if not completos:
            incompletos.add((codigo, ano, turno, cargo))
        soma = somas[ano, turno, cargo]
        for medida, n in l.items():
            soma[medida] += n
    exigir(len(votacao) == resumo["correspondencia"]["municipios"], f"{len(votacao)} municípios, e {RESUMO} declara {resumo['correspondencia']['municipios']}")
    exigir(all(c[:2] in dtb.UFS for c in votacao), "código de município de UF que não existe")
    municipios = {c: (dtb.UFS[c[:2]][0], "") for c in votacao}
    for ano in regras["eleicoes"]:
        try:
            tse._conferir_presenca({(turno, cargo, codigo) for codigo, dele in votacao.items() for a, turno, cargo in dele if a == ano}, ano, regras, municipios)
        except ErroDeContrato as erro:
            raise ErroTse(f"{onde}: {erro}") from None
        for turno, t in resumo["anos"][str(ano)]["turnos"].items():
            for cargo, c in t["cargos"].items():
                exigir(somas[ano, int(turno), cargo] == c["nos_municipios"], f"a soma dos municípios não é o total do país que {RESUMO} declara ({cargo}, turno {turno} de {ano})")
                exigir(sum((ano, int(turno), cargo) in dele for dele in votacao.values()) == c["municipios"], f"número de municípios diferente do que {RESUMO} declara ({cargo}, turno {turno} de {ano})")
    declarados = {(p["codigo"], ano, p["turno"], p["cargo"]) for ano in regras["eleicoes"] for p in resumo["anos"][str(ano)]["partidos_incompletos"]}
    exigir(incompletos == declarados, f"os municípios sem o voto por partido não são os que {RESUMO} declara")
    return votacao, incompletos


def _indexar_partidos(tabela: pa.Table, ano: int, votacao: dict, incompletos: set, siglas: dict[str, str], mostrar: list[str], onde: str) -> dict:
    """{código: {(ano, turno, cargo): [(sigla, votos)]}} dos cargos de `mostrar`. A soma dos partidos é a dos votos válidos em todo município,
    turno e cargo; onde o arquivo do TSE está incompleto, não há linha nenhuma."""
    exigir, saida = _exigencia(onde), {}
    exigir(pc.unique(tabela["ano"]).to_pylist() == [ano], f"linha de ano diferente de {ano}")
    pares = tabela.group_by(["partido", "sigla"]).aggregate([]).to_pylist()
    exigir(len({p["partido"] for p in pares}) == len(pares) and all(siglas.get(str(p["partido"])) == p["sigla"] for p in pares), f"partido ou sigla que {RESUMO} não traz")
    grupos = tabela.group_by(["codigo", "turno", "cargo"]).aggregate([("votos_nominais", "sum"), ("votos_legenda", "sum")])
    somas = dict(zip(zip(*(grupos[c].to_pylist() for c in ("codigo", "turno", "cargo"))), zip(grupos["votos_nominais_sum"].to_pylist(), grupos["votos_legenda_sum"].to_pylist())))
    for codigo, dele in votacao.items():
        for (a, turno, cargo), l in dele.items():
            if a == ano:
                achado, incompleto = somas.pop((codigo, turno, cargo), None), (codigo, ano, turno, cargo) in incompletos
                exigir(achado is None if incompleto else (achado or (0, 0)) == (l["votos_nominais"], l["votos_legenda"]),
                       f"votos por partido {'onde o arquivo do TSE está incompleto' if incompleto else 'que não somam os válidos'} ({codigo}, {cargo}, turno {turno})")
                # Sem voto válido, a origem pode trazer os partidos com zero ou não trazer linha nenhuma. Nos dois casos o cargo aparece, com lista vazia.
                if cargo in mostrar and not incompleto:
                    saida.setdefault(codigo, {})[ano, turno, cargo] = []
    exigir(not somas, f"partido onde não houve votação ({sorted(somas)[:3]})")
    dos_cargos = tabela.filter(pc.is_in(tabela["cargo"], value_set=pa.array(mostrar, pa.string())))
    for codigo, turno, cargo, sigla, nominais, legenda in zip(*(dos_cargos[c].to_pylist() for c in ("codigo", "turno", "cargo", "sigla", "votos_nominais", "votos_legenda"))):
        # Partido com a votação toda anulada vem com zero, e não entra na lista dos mais votados.
        if nominais + legenda:
            saida[codigo][ano, turno, cargo].append((sigla, nominais + legenda))
    for dele in saida.values():
        for lista in dele.values():
            lista.sort(key=lambda p: (-p[1], p[0]))
    return saida


def carregar(pasta: Path) -> DadosTse:
    """Lê e valida os arquivos de `python -m pipeline.tse coletar`, indexando por município (7 dígitos)."""
    pasta, regras = Path(pasta), tse.carregar_regras()
    caminho = pasta / RESUMO
    if not caminho.is_file():
        raise ErroTse(f"{pasta}: falta {RESUMO}; rode antes `python -m pipeline.tse coletar`")
    try:
        lido = caminho.read_bytes()
        resumo = json.loads(lido.decode("utf-8"))
    except (OSError, ValueError) as erro:
        raise ErroTse(f"{caminho}: JSON inválido ({erro})") from None
    _conferir_resumo(resumo, regras, caminho)
    sobra = sorted({p.relative_to(pasta).as_posix() for p in pasta.rglob("*.parquet")} - set(resumo["arquivos"]))
    if sobra:
        raise ErroTse(f"{pasta}: arquivos fora de {RESUMO}: {', '.join(sobra)}")

    def ler(nome: str, esquema: dict, chave: list[str]) -> pa.Table:
        meta = resumo["arquivos"][nome]
        if not (pasta / nome).is_file():
            raise ErroTse(f"{pasta}: falta o arquivo declarado {nome}")
        bruto = (pasta / nome).read_bytes()
        if len(bruto) != meta["bytes"]:
            raise ErroTse(f"{pasta}: {nome} tem {len(bruto)} bytes, mas {RESUMO} declara {meta['bytes']}")
        if hashlib.sha256(bruto).hexdigest() != meta["sha256"]:
            raise ErroTse(f"{pasta}: SHA-256 de {nome} não confere com {RESUMO}")
        return _ler_parquet(bruto, esquema, chave, meta["linhas"], f"{pasta}: {nome}")

    votacao, incompletos = _indexar_votacao(ler(VOTACAO, ESQUEMA_VOTACAO, ["codigo", "ano", "turno", "cargo"]), resumo, regras, f"{pasta}: {VOTACAO}")
    partidos: dict[str, dict] = {}
    for ano in regras["eleicoes"]:
        nome, mostrar = PARTIDOS.format(ano=ano), [c for c in COM_PARTIDOS if _mais_recente(c, regras) == ano]
        do_ano = _indexar_partidos(ler(nome, ESQUEMA_PARTIDOS, ["codigo", "turno", "cargo", "partido"]), ano, votacao, incompletos, resumo["anos"][str(ano)]["partidos"], mostrar,
                                   f"{pasta}: {nome}")
        for codigo, dele in do_ano.items():
            partidos.setdefault(codigo, {}).update(dele)
    por_codigo, suplementares = {}, {}
    for codigo, *chave in sorted(incompletos):
        por_codigo.setdefault(codigo, []).append(tuple(chave))
    for ano in regras["eleicoes"]:
        for s in resumo["anos"][str(ano)]["suplementares_fora_das_tabelas"]:
            # A coleta aceita suplementar de cargo que o catálogo não tem, com o código da origem. A página não teria número dele para explicar.
            for codigo in s["municipios"] if s["cargo"] in regras["cargos"] else ():
                suplementares.setdefault(codigo, []).append((ano, s["cargo"], s["data"]))
    return DadosTse(votacao=votacao, partidos=partidos, incompletos=por_codigo, suplementares=suplementares,
                    fontes={"correspondencia": {"tabela": resumo["correspondencia"]["fonte"]}} | {ano: item["fontes"] for ano, item in resumo["anos"].items()},
                    totalizacoes={int(ano): item["ultima_totalizacao"] for ano, item in resumo["anos"].items()}, coletado_em=resumo["coletado_em"],
                    arquivos=resumo["arquivos"], resumo_sha256=hashlib.sha256(lido).hexdigest(), regras=regras)


def copiar(pasta: Path, destino: Path, dados: DadosTse) -> list[str]:
    """Copia para `destino` o tse.json e os quatro Parquets, e nenhum outro arquivo de `pasta`. `dados` é o que `carregar` leu dela: os cinco
    precisam ser os mesmos que foram conferidos e desenhados."""
    pasta, destino = Path(pasta), Path(destino)
    if destino.exists():
        raise ErroTse(f"{destino}: já existe no site e misturaria duas versões")
    lidos = {nome: (pasta / nome).read_bytes() for nome in (RESUMO, *dados.arquivos)}
    if hashlib.sha256(lidos[RESUMO]).hexdigest() != dados.resumo_sha256:
        raise ErroTse(f"{pasta / RESUMO}: mudou depois de conferido")
    for nome, meta in dados.arquivos.items():
        if len(lidos[nome]) != meta["bytes"] or hashlib.sha256(lidos[nome]).hexdigest() != meta["sha256"]:
            raise ErroTse(f"{pasta / nome}: mudou depois de conferido")
    destino.mkdir(parents=True)
    for nome, bruto in lidos.items():
        (destino / nome).write_bytes(bruto)
    return sorted(lidos)


# ---------------------------------------------------------------------------------------------------------------
# Seção da página


def _tabela(cabecalho: list[str], corpo: str) -> str:
    colunas = "".join(f'<th scope="col">{c}</th>' for c in cabecalho)
    return f'<div class="rolagem"><table class="tabela"><thead><tr>{colunas}</tr></thead>{corpo}</table></div>'


def _tr(rotulo: str, valores: list[int]) -> str:
    return f'<tr><th scope="row">{rotulo}</th>{"".join(f"<td>{numero(v)}</td>" for v in valores)}</tr>'


def _grupo(titulo: str, colunas: int, linhas: list[str]) -> str:
    return f'<tbody><tr><th colspan="{colunas}" scope="rowgroup">{titulo}</th></tr>{"".join(linhas)}</tbody>'


def _nota(texto: str) -> str:
    return f'<p class="nota">{texto}</p>'


def _recolhido(titulo: str, *partes: str) -> str:
    return f'<details class="detalhe"><summary>{titulo}</summary>\n' + "\n".join(p for p in partes if p) + "\n</details>"


def _eleicao(ano: int, regras: dict) -> str:
    """"eleições gerais de 2026", para o meio de uma frase."""
    rotulo = regras["eleicoes"][ano]["rotulo"]
    return _html(rotulo[0].lower() + rotulo[1:])


def _medidas(linhas: list[dict[str, int]]) -> dict[str, tuple[str, str]]:
    return SEMPRE | {m: r for m, r in SE_HOUVER.items() if any(l[m] for l in linhas)}


def _destaque(cargo: str, codigo: str, dele: dict, regras: dict) -> str:
    """O cargo na eleição mais recente dele, com uma coluna por turno que houve no município."""
    ano = _mais_recente(cargo, regras)
    eleicao, rotulo = regras["eleicoes"][ano], regras["cargos"][cargo]["rotulo"]
    titulo = f"<h3>{_html(rotulo)}, {_eleicao(ano, regras)}</h3>"
    turnos = [t for t in eleicao["turnos"] if (ano, t, cargo) in dele]
    if not turnos:
        return titulo + "\n" + _nota(f"Não houve votação para {_html(rotulo.lower())} aqui em {ano}. {_html(eleicao['sem_eleicao'].get(codigo, ''))}".rstrip())
    linhas = [dele[ano, t, cargo] for t in turnos]
    corpo = "".join(_tr(r, [l[m] for l in linhas]) for m, (r, _) in _medidas(linhas).items())
    so_um = len(turnos) == 1 and cargo in _cargos(eleicao, 2)
    return "\n".join(p for p in (titulo, _tabela(["Quantidade", *(f"{t}º turno, {eleicao['turnos'][t]['data']}" for t in turnos)], f"<tbody>{corpo}</tbody>"),
                                 f"<p>Não houve segundo turno para {_html(rotulo.lower())}.</p>" if so_um else "") if p)


def _avisos(codigo: str, nome: str, dados: DadosTse) -> list[str]:
    """O que o leitor precisa saber antes de abrir as tabelas: eleição que não houve, eleição refeita e voto por partido incompleto."""
    regras, avisos = dados.regras, []
    cargo_de = lambda c: _html(regras["cargos"][c]["rotulo"].lower())
    mostrados = {_mais_recente(c, regras) for c in DESTAQUES}
    for ano, eleicao in regras["eleicoes"].items():
        # O dos anos à vista já está no lugar da tabela.
        if codigo in eleicao["sem_eleicao"] and ano not in mostrados:
            avisos.append(_nota(f"Sem votação em {ano}. {_html(eleicao['sem_eleicao'][codigo])}"))
    for ano, cargo, data in dados.suplementares.get(codigo, []):
        avisos.append(_nota(f"A eleição para {cargo_de(cargo)} de {ano} foi refeita em {_barras(data)}. Os números daqui são os da original."))
    por_ano: dict[int, list[str]] = {}
    for ano, _, cargo in dados.incompletos.get(codigo, []):
        if cargo_de(cargo) not in por_ano.setdefault(ano, []):
            por_ano[ano].append(cargo_de(cargo))
    for ano, cargos in por_ano.items():
        avisos.append(_nota(f"Voto por partido incompleto: no arquivo do TSE faltam votos de {nome} para {_lista(cargos)} em {ano}, e por isso a divisão por partido "
                            "não aparece. Os votos válidos vêm de outro arquivo e estão inteiros."))
    return avisos


def _historico(dele: dict, regras: dict) -> str:
    medidas, grupos, dobrados = _medidas(list(dele.values())), [], []
    anos = sorted({ano for ano, _, _ in dele}, reverse=True)
    for ano in anos:
        eleicao, linhas = regras["eleicoes"][ano], []
        for turno in eleicao["turnos"]:
            linhas += [_tr(_html(regras["cargos"][c]["rotulo"]) + (f", {turno}º turno" if c in _cargos(eleicao, 2) else ""), [dele[ano, turno, c][m] for m in medidas])
                       for c in regras["cargos"] if (ano, turno, c) in dele]
        grupos.append(_grupo(_html(eleicao["rotulo"]), len(medidas) + 1, linhas))
        dobrados += [f"Em {ano}, cada eleitor deu {'dois' if n == 2 else n} votos para {_html(regras['cargos'][c]['rotulo'].lower())}: a soma dos votos é {'o dobro' if n == 2 else f'{n} vezes'}"
                     f"{' do' if n == 2 else ' o'} comparecimento." for c, n in eleicao["votos_por_eleitor"].items() if (ano, 1, c) in dele]
    return _recolhido(f"Todos os cargos e turnos, {_lista([str(a) for a in reversed(anos)])}",
                      _tabela(["Cargo", *(coluna for _, coluna in medidas.values())], "".join(grupos)), f"<p>{' '.join(dobrados)}</p>" if dobrados else "")


def _mais_votados(dele: dict, regras: dict) -> str:
    """Os partidos mais votados em cada cargo, e os outros numa linha. Cargo sem o voto por partido inteiro não está em `dele`."""
    grupos = []
    for cargo in COM_PARTIDOS:
        ano = _mais_recente(cargo, regras)
        for turno in regras["eleicoes"][ano]["turnos"]:
            if (lista := dele.get((ano, turno, cargo))) is None:
                continue
            linhas, outros = [_tr(_html(sigla), [votos]) for sigla, votos in lista[:PRINCIPAIS]], lista[PRINCIPAIS:]
            if outros:
                linhas.append(_tr("Outro partido" if len(outros) == 1 else f"Outros {len(outros)} partidos", [sum(v for _, v in outros)]))
            qual = f"{turno}º turno de {ano}" if cargo in _cargos(regras["eleicoes"][ano], 2) else str(ano)
            grupos.append(_grupo(f"{_html(regras['cargos'][cargo]['rotulo'])}, {qual}", 2, linhas or ['<tr><td class="situacao" colspan="2">Nenhum voto válido</td></tr>']))
    if not grupos:
        return ""
    return _recolhido("Partidos mais votados", _tabela(["Partido", "Votos válidos"], "".join(grupos)))


def secao(municipio: dict, dados: DadosTse, comparar=False) -> str:
    """Seção das eleições na página de município."""
    codigo, nome, regras = municipio["codigo"], _html(municipio["nome"]), dados.regras
    abre, dele = '<section class="tse" aria-labelledby="tse">\n<h2 id="tse">Eleições</h2>\n', dados.votacao.get(codigo)
    if dele is None:
        return f"{abre}{_nota(f'A coleta do TSE não traz {nome}. A ausência não é zero.')}\n</section>"
    partes = ["<p>Cada cargo e cada turno é uma votação à parte, com os mesmos eleitores: os números não se somam. Votos anulados e sub judice só aparecem onde houve algum.</p>",
              *(_destaque(c, codigo, dele, regras) for c in DESTAQUES), *_avisos(codigo, nome, dados), _historico(dele, regras), _mais_votados(dados.partidos.get(codigo, {}), regras)]
    if comparar:
        from . import site_consulta
        partes.insert(2, site_consulta.link_tse(codigo))
    return abre + "\n".join(p for p in partes if p) + "\n</section>"


# ---------------------------------------------------------------------------------------------------------------
# Fonte e método


def ultima_alteracao(dados: DadosTse) -> str:
    """Data ISO (UTC) da modificação mais recente na origem, entre os sete arquivos."""
    return max(tse.modificado(f["last_modified"]) for fontes in dados.fontes.values() for f in fontes.values()).strftime("%Y-%m-%dT%H:%M:%SZ")


def _na_pagina(ressalva: str) -> str:
    for frase, trocada in NA_PAGINA.items():
        ressalva = ressalva.replace(frase, trocada)
    return ressalva


def fonte(dados: DadosTse) -> str:
    """Bloco das eleições no painel Fonte e método."""
    base, eleicoes = dados.regras["base"], list(dados.regras["eleicoes"])
    licenca, link = base["licenca"], lambda f, texto: f'<a href="{_html(f["url"])}">{texto}</a>, gerado em {_html(f["gerado_em"].split(" ")[0])}'
    coletado = _data(dados.coletado_em, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(BRASILIA).strftime("%d/%m/%Y")
    conjuntos = _lista([f'<a href="{PORTAL}resultados-{a}">{a}</a>' for a in eleicoes])
    arquivos = "".join(f"<li>{ano}: {link(f['detalhe'], 'detalhe da apuração')}; {link(f['partidos'], 'votação por partido')}.</li>"
                       for ano, f in dados.fontes.items() if ano != "correspondencia")
    totalizacoes = "; ".join(f"{a} em {_barras(dados.totalizacoes[a])}" for a in eleicoes)
    ressalvas = "".join(f"<li>{_html(_na_pagina(r))}</li>" for r in dados.regras["ressalvas"])
    return f"""<section class="fonte__bloco" aria-labelledby="f-tse">
<h3 id="f-tse">Eleições (TSE)</h3>
<dl class="ficha">
<dt>Órgão e pesquisa</dt><dd>{_html(base['orgao'])}. {_html(base['nome'])}.</dd>
<dt>Acesso</dt><dd>Portal de Dados Abertos do TSE, em dadosabertos.tse.jus.br: resultados de {conjuntos}, e a <a href="{CORRESPONDENCIA}">tabela de códigos do TSE e do IBGE</a>.</dd>
<dt>Período de referência</dt><dd>Eleições de {_lista([str(a) for a in eleicoes])}. Última totalização nos arquivos: {totalizacoes}.</dd>
<dt>Coleta</dt><dd>Arquivos baixados em {coletado}.</dd>
<dt>Arquivos de origem</dt><dd><ul>{arquivos}<li>{link(dados.fontes['correspondencia']['tabela'], 'Códigos de município')}.</li></ul></dd>
<dt>Licença</dt><dd><a href="{_html(licenca['url'])}">{_html(licenca['nome'])}</a> (CC BY). Atribuição: {_html(licenca['atribuicao'])}. Alterações: {_html(licenca['alteracoes'])}</dd>
<dt>Supressão</dt><dd>Não se aplica. {_html(base['supressao']['motivo'])}</dd>
<dt>Ressalvas</dt><dd><ul>{ressalvas}</ul></dd>
</dl>
</section>"""
