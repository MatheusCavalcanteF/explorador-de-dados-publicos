"""Educação (Censo Escolar e Ideb) na página de município, com os Parquets já suprimidos e validados de
`python -m pipeline.educacao construir`. Entra no site por uma de duas opções de `python -m pipeline construir`:

- `--educacao-local`, num build local: não muda o catálogo, não publica os Parquets e recusa rodar no CI;
- `--educacao`, para publicar: só com `publicacao: {site: true}` em catalogo/educacao.yaml. Também copia para o site o
  educacao.json e os Parquets (`copiar`), que são a versão no ar para a execução seguinte (educacao_no_ar.py). Se o INEP
  falhar, as páginas saem da versão que já está no site (`conferir_mantida`), com a data em que ela foi coletada.

A data da coleta do Censo Escolar é a de cada ano, porque o ano publicado fica congelado (educacao_versoes.py). A do Ideb é a da versão.

O HTML usa só tabelas puras e semânticas, sem SVG inline e sem JavaScript:
- nunca soma redes nem etapas para inventar um total do município: mostra estritamente o que está nos Parquets;
- no Censo Escolar, valor nulo de matrículas ou docentes sai sempre como "oculto", uniforme, sem motivo nem intervalo;
  zero sai como 0; tabela reprovada no ano (`nao_publicados`) sai com nota de "não publicado" e o motivo;
- no Ideb, valor nulo sai sempre como "—" (nunca 0 e nunca "oculto"), e valor numérico com vírgula e 1 casa decimal;
- arquivo que falta, SHA-256 divergente, `publicavel` diferente de true ou contagem de pessoas entre 1 e k-1 para o
  build com ErroEducacao.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import re
from dataclasses import dataclass
from datetime import timezone
from email.utils import parsedate_to_datetime
from html import escape
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import yaml

CATALOGO = Path(__file__).resolve().parent.parent / "catalogo" / "educacao.yaml"
CATALOGO_INEP = Path(__file__).resolve().parent.parent / "catalogo" / "inep.yaml"
LEITOR = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

RESUMO = "educacao.json"
REDE = "censo_mun_rede"
REDE_ETAPA = "censo_mun_rede_etapa"
IDEB = "ideb"
OCULTO = "oculto"
NAO_PUBLICADO = "não publicado"
AUSENTE = "—"

ARQUIVO = re.compile(r"ideb\.parquet|ano=(\d{4})/(censo_mun_rede|censo_mun_rede_etapa)\.parquet")
COLUNAS = {
    REDE: ["ano", "codigo", "uf", "rede", "escolas", "matriculas", "docentes", "turmas"],
    REDE_ETAPA: ["ano", "codigo", "uf", "rede", "etapa", "matriculas"],
    IDEB: ["codigo", "uf", "etapa", "rede", "ano", "ideb"],
}
DE_PESSOAS = {REDE: ("matriculas", "docentes"), REDE_ETAPA: ("matriculas",)}

ROTULO_REDE = {
    "federal": "Federal",
    "estadual": "Estadual",
    "municipal": "Municipal",
    "privada": "Privada",
    "publica": "Pública",
}
ROTULO_ETAPA_CENSO = {
    "infantil": "Infantil",
    "fund_iniciais": "Fund. iniciais",
    "fund_finais": "Fund. finais",
    "medio": "Médio",
    "eja": "EJA",
}
ROTULO_ETAPA_IDEB = {
    "anos_iniciais": "Anos iniciais",
    "anos_finais": "Anos finais",
    "ensino_medio": "Ensino médio",
}


class ErroEducacao(RuntimeError):
    """Os arquivos locais da educação não servem para montar a página."""


@dataclass
class DadosEducacao:
    """Tabelas da educação conferidas e indexadas por código de município de 7 dígitos (acesso O(1))."""
    anos_censo: list[int]
    anos_ideb: list[int]
    redes_censo: list[str]
    etapas_censo: list[str]
    etapas_ideb: list[str]
    redes_ideb: list[str]
    k: int
    criterio: dict
    censo_rede: dict[str, dict[int, dict[str, tuple[int, int | None, int | None, int]]]]
    censo_etapa: dict[str, dict[int, dict[str, dict[str, int | None]]]]
    ideb: dict[str, dict[tuple[str, str], dict[int, float | None]]]
    nao_publicados: dict[int, dict[str, str]]
    fontes: dict[str, dict]
    arquivos: dict[str, dict]
    marcas_ideb: dict[str, dict[str, dict[str, int]]]
    marcas_descricao: dict[str, str]
    regras: dict
    regras_inep: dict
    coletas: dict[str, list[int]]        # {dia em que os arquivos do Censo Escolar foram coletados: anos}, do mais antigo para o mais novo
    coletado_em: str | None = None       # a do Ideb, só na versão mantida, que é de outra execução; sem ele, vale a data desta


def numero(n: int) -> str:
    return f"{int(n):,}".replace(",", ".")


def decimal(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def _megabytes(n: int) -> str:
    return f"{n / 1e6:.1f}".replace(".", ",") + " MB"


def _faixa_anos(anos: list[int]) -> str:
    if not anos:
        return ""
    return str(anos[0]) if len(anos) == 1 else f"{anos[0]}–{anos[-1]}"


def _carregar_yaml(caminho: Path) -> dict:
    try:
        dados = yaml.load(caminho.read_text(encoding="utf-8"), Loader=LEITOR)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as erro:
        raise ErroEducacao(f"{caminho}: não foi possível ler as regras ({erro})") from None
    if not isinstance(dados, dict):
        raise ErroEducacao(f"{caminho}: regras inválidas")
    return dados


def _motivo(valor) -> str:
    if isinstance(valor, dict):
        valor = valor.get("motivo")
    texto = str(valor).strip() if valor is not None else ""
    return texto or "motivo não informado"


def _eh_inteiro(valor) -> bool:
    return type(valor) is int


def _eh_texto(tipo: pa.DataType) -> bool:
    return pa.types.is_string(tipo) or pa.types.is_large_string(tipo)


def _conferir_censo_rede(tabela: pa.Table, ano: int, k: int, redes_validas: set[str], onde: str) -> dict[str, dict[str, tuple[int, int | None, int | None, int]]]:
    if tabela.schema.names != COLUNAS[REDE]:
        raise ErroEducacao(f"{onde}: colunas {tabela.schema.names}, esperadas {COLUNAS[REDE]}")
    for col in ("ano", "codigo", "uf", "rede", "escolas", "turmas"):
        if tabela[col].null_count:
            raise ErroEducacao(f"{onde}: valor nulo em {col}")
    for col in ("codigo", "uf", "rede"):
        if not _eh_texto(tabela.schema.field(col).type):
            raise ErroEducacao(f"{onde}: coluna {col} precisa ser texto")
    for col in ("ano", "escolas", "matriculas", "docentes", "turmas"):
        if not pa.types.is_integer(tabela.schema.field(col).type):
            raise ErroEducacao(f"{onde}: coluna {col} precisa ser inteira")
    d = tabela.to_pydict()
    por_mun: dict[str, dict[str, tuple[int, int | None, int | None, int]]] = {}
    for a, cod, rede, esc, mat, doc, tur in zip(
            d["ano"], d["codigo"], d["rede"], d["escolas"], d["matriculas"], d["docentes"], d["turmas"]):
        if a != ano:
            raise ErroEducacao(f"{onde}: linha de outro ano ({a}, esperado {ano})")
        if rede not in redes_validas:
            raise ErroEducacao(f"{onde}: rede desconhecida ({rede!r})")
        if esc < 0 or tur < 0:
            raise ErroEducacao(f"{onde}: contagem negativa em escolas ou turmas")
        for col, valor in (("matriculas", mat), ("docentes", doc)):
            if valor is None:
                continue
            if valor < 0:
                raise ErroEducacao(f"{onde}: valor negativo em {col}")
            if 1 <= valor < k:
                raise ErroEducacao(f"{onde}: contagem de pessoas em {col} abaixo do limite k={k}")
        redes = por_mun.setdefault(cod, {})
        if rede in redes:
            raise ErroEducacao(f"{onde}: linha repetida de município e rede")
        redes[rede] = (int(esc), None if mat is None else int(mat), None if doc is None else int(doc), int(tur))
    return por_mun


def _conferir_censo_etapa(tabela: pa.Table, ano: int, k: int, redes_validas: set[str], etapas_validas: set[str],
                          onde: str) -> dict[str, dict[str, dict[str, int | None]]]:
    if tabela.schema.names != COLUNAS[REDE_ETAPA]:
        raise ErroEducacao(f"{onde}: colunas {tabela.schema.names}, esperadas {COLUNAS[REDE_ETAPA]}")
    for col in ("ano", "codigo", "uf", "rede", "etapa"):
        if tabela[col].null_count:
            raise ErroEducacao(f"{onde}: valor nulo em {col}")
    for col in ("codigo", "uf", "rede", "etapa"):
        if not _eh_texto(tabela.schema.field(col).type):
            raise ErroEducacao(f"{onde}: coluna {col} precisa ser texto")
    for col in ("ano", "matriculas"):
        if not pa.types.is_integer(tabela.schema.field(col).type):
            raise ErroEducacao(f"{onde}: coluna {col} precisa ser inteira")
    d = tabela.to_pydict()
    por_mun: dict[str, dict[str, dict[str, int | None]]] = {}
    for a, cod, rede, etapa, mat in zip(d["ano"], d["codigo"], d["rede"], d["etapa"], d["matriculas"]):
        if a != ano:
            raise ErroEducacao(f"{onde}: linha de outro ano ({a}, esperado {ano})")
        if rede not in redes_validas:
            raise ErroEducacao(f"{onde}: rede desconhecida ({rede!r})")
        if etapa not in etapas_validas:
            raise ErroEducacao(f"{onde}: etapa desconhecida ({etapa!r})")
        if mat is not None:
            if mat < 0:
                raise ErroEducacao(f"{onde}: valor negativo em matriculas")
            if 1 <= mat < k:
                raise ErroEducacao(f"{onde}: contagem de pessoas em matriculas abaixo do limite k={k}")
        etapas = por_mun.setdefault(cod, {}).setdefault(rede, {})
        if etapa in etapas:
            raise ErroEducacao(f"{onde}: linha repetida de município, rede e etapa")
        etapas[etapa] = None if mat is None else int(mat)
    for redes in por_mun.values():
        for etapas in redes.values():
            if set(etapas) != etapas_validas:
                raise ErroEducacao(f"{onde}: rede sem todas as etapas esperadas")
    return por_mun


def _conferir_ideb(tabela: pa.Table, etapas_validas: set[str], redes_validas: set[str], escala: list,
                   onde: str) -> tuple[dict[str, dict[tuple[str, str], dict[int, float | None]]], list[int]]:
    if tabela.schema.names != COLUNAS[IDEB]:
        raise ErroEducacao(f"{onde}: colunas {tabela.schema.names}, esperadas {COLUNAS[IDEB]}")
    for col in ("codigo", "uf", "etapa", "rede", "ano"):
        if tabela[col].null_count:
            raise ErroEducacao(f"{onde}: valor nulo em {col}")
    for col in ("codigo", "uf", "etapa", "rede"):
        if not _eh_texto(tabela.schema.field(col).type):
            raise ErroEducacao(f"{onde}: coluna {col} precisa ser texto")
    if not pa.types.is_integer(tabela.schema.field("ano").type):
        raise ErroEducacao(f"{onde}: coluna ano precisa ser inteira")
    tipo_ideb = tabela.schema.field("ideb").type
    if not (pa.types.is_floating(tipo_ideb) or pa.types.is_integer(tipo_ideb) or pa.types.is_null(tipo_ideb)):
        raise ErroEducacao(f"{onde}: coluna ideb precisa ser numérica")
    minimo, maximo = float(escala[0]), float(escala[1])
    d = tabela.to_pydict()
    por_mun: dict[str, dict[tuple[str, str], dict[int, float | None]]] = {}
    anos_vistos: set[int] = set()
    for cod, etapa, rede, ano, valor in zip(d["codigo"], d["etapa"], d["rede"], d["ano"], d["ideb"]):
        if etapa not in etapas_validas:
            raise ErroEducacao(f"{onde}: etapa desconhecida ({etapa!r})")
        if rede not in redes_validas:
            raise ErroEducacao(f"{onde}: rede desconhecida ({rede!r})")
        ano_i = int(ano)
        if not (1900 <= ano_i <= 2100):
            raise ErroEducacao(f"{onde}: ano inválido ({ano_i})")
        anos_vistos.add(ano_i)
        if valor is not None:
            v = float(valor)
            if not math.isfinite(v) or not (minimo <= v <= maximo):
                raise ErroEducacao(f"{onde}: valor do Ideb fora da escala [{minimo}, {maximo}]")
        else:
            v = None
        serie = por_mun.setdefault(cod, {}).setdefault((etapa, rede), {})
        if ano_i in serie:
            raise ErroEducacao(f"{onde}: linha repetida de município, etapa, rede e ano")
        serie[ano_i] = v
    return por_mun, sorted(anos_vistos)


def carregar(pasta: Path, coletado_em: str | None = None) -> DadosEducacao:
    """Lê e valida os arquivos de `python -m pipeline.educacao construir`, indexando por município (7 dígitos)."""
    pasta = Path(pasta)
    regras = _carregar_yaml(CATALOGO)
    regras_inep = _carregar_yaml(CATALOGO_INEP)
    k_esperado = regras["supressao"]["k"]
    redes_censo = list(regras["censo"]["redes"].values())
    etapas_censo = list(regras["censo"]["etapas"])
    etapas_ideb = list(regras_inep["bases"]["inep_ideb"]["arquivos"])
    redes_ideb = list(regras["ideb"]["redes"].values())
    escala_ideb = regras_inep["bases"]["inep_ideb"]["escala"]

    caminho_resumo = pasta / RESUMO
    if not caminho_resumo.is_file():
        raise ErroEducacao(f"{pasta}: falta {RESUMO}; rode antes `python -m pipeline.educacao construir`")
    try:
        resumo = json.loads(caminho_resumo.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as erro:
        raise ErroEducacao(f"{caminho_resumo}: JSON inválido ({erro})") from None
    if not isinstance(resumo, dict):
        raise ErroEducacao(f"{caminho_resumo}: estrutura inválida")
    if resumo.get("publicavel") is not True:
        raise ErroEducacao(f"{caminho_resumo}: os dados da educação não estão marcados como publicáveis")

    sup = resumo.get("supressao")
    if not isinstance(sup, dict) or not _eh_inteiro(sup.get("k")) or sup["k"] != k_esperado:
        raise ErroEducacao(f"{caminho_resumo}: supressao.k diverge de catalogo/educacao.yaml (esperado {k_esperado})")
    if sup.get("motores") != regras["supressao"]["motores"]:
        raise ErroEducacao(f"{caminho_resumo}: supressao.motores diverge de catalogo/educacao.yaml")

    anos_bruto = resumo.get("anos")
    if not isinstance(anos_bruto, dict) or not anos_bruto:
        raise ErroEducacao(f"{caminho_resumo}: nenhum ano do Censo Escolar listado")

    anos_censo: list[int] = []
    nao_publicados: dict[int, dict[str, str]] = {}
    instantes: list[tuple[str, int]] = []
    for ano_str, situacao in anos_bruto.items():
        if not isinstance(ano_str, str) or not re.fullmatch(r"\d{4}", ano_str) or not isinstance(situacao, dict):
            raise ErroEducacao(f"{caminho_resumo}: entrada de ano inválida ({ano_str!r})")
        ano = int(ano_str)
        if situacao.get("publicavel") is not True:
            raise ErroEducacao(f"{caminho_resumo}: ano {ano} não é publicável")
        deducao = situacao.get("deducao")
        if deducao is not None:
            if not isinstance(deducao, dict) or not deducao:
                raise ErroEducacao(f"{caminho_resumo}: teste de dedução de {ano} inválido")
            for d in deducao.values():
                if not isinstance(d, dict) or d.get("passou") is not True:
                    raise ErroEducacao(f"{caminho_resumo}: teste de dedução de {ano} não passou")
        fora = situacao.get("nao_publicados")
        if not isinstance(fora, dict):
            raise ErroEducacao(f"{caminho_resumo}: nao_publicados de {ano} inválido")
        fora_limpo: dict[str, str] = {}
        for tid, motivo in fora.items():
            if tid not in (REDE, REDE_ETAPA):
                raise ErroEducacao(f"{caminho_resumo}: tabela desconhecida em nao_publicados de {ano} ({tid!r})")
            if motivo is not None and not isinstance(motivo, (str, dict)):
                raise ErroEducacao(f"{caminho_resumo}: motivo inválido em nao_publicados de {ano} ({tid})")
            fora_limpo[tid] = _motivo(motivo)
        nao_publicados[ano] = fora_limpo
        anos_censo.append(ano)
        # A versão publicada antes de cada ano guardar a data só tem a do manifesto. Sem nenhuma das duas, a página não inventa uma.
        if instante := _data_http_iso(situacao.get("coletado_em", coletado_em)):
            instantes.append((instante, ano))
    anos_censo.sort()
    coletas: dict[str, list[int]] = {}
    for instante, ano in sorted(instantes):
        coletas.setdefault(_dia_iso(instante), []).append(ano)

    declarados = resumo.get("arquivos")
    if not isinstance(declarados, dict) or not declarados:
        raise ErroEducacao(f"{caminho_resumo}: lista de arquivos vazia")

    sobra = sorted({p.relative_to(pasta).as_posix() for p in pasta.rglob("*.parquet")} - set(declarados))
    if sobra:
        raise ErroEducacao(f"{pasta}: arquivos fora de {RESUMO}: {', '.join(sobra)}")

    tabelas_censo: dict[int, dict[str, pa.Table]] = {}
    tabela_ideb: pa.Table | None = None
    for nome, meta in declarados.items():
        casamento = ARQUIVO.fullmatch(nome) if isinstance(nome, str) else None
        if not casamento:
            raise ErroEducacao(f"{caminho_resumo}: arquivo não reconhecido ({nome!r})")
        if not isinstance(meta, dict) or not _eh_inteiro(meta.get("bytes")) or not isinstance(meta.get("sha256"), str):
            raise ErroEducacao(f"{caminho_resumo}: metadados inválidos para {nome}")
        caminho = pasta / nome
        if not caminho.is_file():
            raise ErroEducacao(f"{pasta}: falta o arquivo declarado {nome}")
        bruto = caminho.read_bytes()
        if len(bruto) != meta["bytes"]:
            raise ErroEducacao(f"{pasta}: {nome} tem {len(bruto)} bytes, mas {RESUMO} declara {meta['bytes']}")
        sha = hashlib.sha256(bruto).hexdigest()
        if sha != meta["sha256"]:
            raise ErroEducacao(f"{pasta}: SHA-256 de {nome} não confere com {RESUMO}")
        try:
            tabela = pq.read_table(io.BytesIO(bruto))
        except (OSError, pa.ArrowException, ValueError) as erro:
            raise ErroEducacao(f"{pasta}: não foi possível ler {nome} ({erro})") from None
        if "linhas" in meta and (not _eh_inteiro(meta["linhas"]) or tabela.num_rows != meta["linhas"]):
            raise ErroEducacao(f"{pasta}: {nome} tem {tabela.num_rows} linhas, mas {RESUMO} declara {meta['linhas']}")
        if casamento[1]:
            ano = int(casamento[1])
            if ano not in nao_publicados:
                raise ErroEducacao(f"{pasta}: {nome} pertence a um ano ausente em {RESUMO}")
            tabelas_censo.setdefault(ano, {})[casamento[2]] = tabela
        else:
            tabela_ideb = tabela

    if tabela_ideb is None:
        raise ErroEducacao(f"{caminho_resumo}: falta ideb.parquet em arquivos")

    censo_rede: dict[str, dict[int, dict[str, tuple[int, int | None, int | None, int]]]] = {}
    censo_etapa: dict[str, dict[int, dict[str, dict[str, int | None]]]] = {}
    redes_censo_set, etapas_censo_set = set(redes_censo), set(etapas_censo)
    for ano in anos_censo:
        esperadas = {REDE, REDE_ETAPA} - set(nao_publicados[ano])
        presentes = set(tabelas_censo.get(ano, {}))
        if presentes != esperadas:
            raise ErroEducacao(f"{pasta}: tabelas do ano {ano} ({sorted(presentes)}) divergem do declarado ({sorted(esperadas)})")
        por_mun_rede: dict[str, dict[str, tuple[int, int | None, int | None, int]]] = {}
        if REDE in presentes:
            por_mun_rede = _conferir_censo_rede(tabelas_censo[ano][REDE], ano, k_esperado, redes_censo_set, f"ano={ano}/{REDE}.parquet")
            for cod, redes in por_mun_rede.items():
                censo_rede.setdefault(cod, {})[ano] = redes
        if REDE_ETAPA in presentes:
            por_mun_etapa = _conferir_censo_etapa(
                tabelas_censo[ano][REDE_ETAPA], ano, k_esperado, redes_censo_set, etapas_censo_set, f"ano={ano}/{REDE_ETAPA}.parquet")
            if REDE in presentes:
                chaves_rede = {(cod, r) for cod, rs in por_mun_rede.items() for r in rs}
                chaves_etapa = {(cod, r) for cod, rs in por_mun_etapa.items() for r in rs}
                if chaves_etapa != chaves_rede:
                    raise ErroEducacao(f"{pasta}: chaves de {REDE_ETAPA} divergem de {REDE} em {ano}")
            for cod, redes in por_mun_etapa.items():
                censo_etapa.setdefault(cod, {})[ano] = redes

    ideb_por_mun, anos_ideb_lidos = _conferir_ideb(
        tabela_ideb, set(etapas_ideb), set(redes_ideb), escala_ideb, "ideb.parquet")
    anos_ideb = anos_ideb_lidos or sorted(regras_inep["bases"]["inep_ideb"]["anos"])

    fontes = resumo.get("fontes")
    if not isinstance(fontes, dict):
        raise ErroEducacao(f"{caminho_resumo}: campo fontes inválido")
    marcas_ideb = (resumo.get("ideb") or {}).get("marcas") if isinstance(resumo.get("ideb"), dict) else {}
    if not isinstance(marcas_ideb, dict):
        raise ErroEducacao(f"{caminho_resumo}: campo ideb.marcas inválido")

    return DadosEducacao(
        anos_censo=anos_censo,
        anos_ideb=anos_ideb,
        redes_censo=redes_censo,
        etapas_censo=etapas_censo,
        etapas_ideb=etapas_ideb,
        redes_ideb=redes_ideb,
        k=k_esperado,
        criterio=regras["supressao"]["criterio_publicacao"],
        censo_rede=censo_rede,
        censo_etapa=censo_etapa,
        ideb=ideb_por_mun,
        nao_publicados=nao_publicados,
        fontes=fontes,
        arquivos=declarados,
        marcas_ideb=marcas_ideb,
        marcas_descricao=dict(regras_inep["bases"]["inep_ideb"]["marcas"]),
        regras=regras,
        regras_inep=regras_inep,
        coletas=coletas,
        coletado_em=coletado_em,
    )


def conferir_mantida(pasta: Path) -> None:
    """A versão que está no site, para uma execução em que o INEP falhou: tudo o que `carregar` confere e, como ela é de outra
    execução, se as regras de hoje ainda a descrevem. A página diz o critério, as ressalvas, a unidade e a edição pelo
    catálogo; se ele mudou, diria de uma versão o que vale para outra. Planilha do Ideb que o catálogo não lista mais também
    tira a versão do site. O .zip de um ano do Censo não: o do ano congelado é o de quando ele foi baixado. Nem o ano que só o
    catálogo de hoje tem: a página mostra os da versão."""
    dados = carregar(pasta)
    resumo = json.loads((Path(pasta) / RESUMO).read_text(encoding="utf-8"))
    for campo, valor, de_hoje in (("supressao.criterio_publicacao", resumo["supressao"].get("criterio_publicacao"), dados.criterio),
                                  ("tabelas", resumo.get("tabelas"), dados.regras["tabelas"])):
        if valor != de_hoje:
            raise ErroEducacao(f"{RESUMO}: {campo} diverge de catalogo/educacao.yaml")
    from . import inep
    fora = sorted({nome for nome, f in dados.fontes.items() if f.get("base") == "inep_ideb"} - {item["nome"] for item in inep.esperados(dados.regras_inep)})
    if fora:
        raise ErroEducacao(f"{RESUMO}: catalogo/inep.yaml não lista mais {', '.join(fora)}")


def copiar(pasta: Path, destino: Path, dados: DadosEducacao) -> list[str]:
    """Copia para `destino` o educacao.json e os Parquets que ele lista, e nenhum outro arquivo de `pasta`. `dados` é o que
    `carregar` leu dela: cada arquivo copiado precisa ser o mesmo que foi conferido e desenhado."""
    pasta, destino = Path(pasta), Path(destino)
    resumo = (pasta / RESUMO).read_bytes()
    if json.loads(resumo)["arquivos"] != dados.arquivos:
        raise ErroEducacao(f"{pasta / RESUMO}: mudou depois de conferido")
    if destino.exists():
        raise ErroEducacao(f"{destino}: já existe no site e misturaria duas versões")
    lidos = {RESUMO: resumo}
    for nome, meta in dados.arquivos.items():
        lidos[nome] = (pasta / nome).read_bytes()
        if len(lidos[nome]) != meta["bytes"] or hashlib.sha256(lidos[nome]).hexdigest() != meta["sha256"]:
            raise ErroEducacao(f"{pasta / nome}: mudou depois de conferido")
    for nome, bruto in lidos.items():
        (destino / nome).parent.mkdir(parents=True, exist_ok=True)
        (destino / nome).write_bytes(bruto)
    return sorted(lidos)


def _td_censo(valor: int | None) -> str:
    if valor is None:
        return f'<td class="oculto">{OCULTO}</td>'
    return f"<td>{numero(valor)}</td>"


def _td_ideb(valor: float | None) -> str:
    if valor is None:
        return f"<td>{AUSENTE}</td>"
    return f"<td>{decimal(valor)}</td>"


def _tabela_rede(redes: dict[str, tuple[int, int | None, int | None, int]], ordem_redes: list[str]) -> str:
    linhas = []
    for rede in ordem_redes:
        if rede not in redes:
            continue
        esc, mat, doc, tur = redes[rede]
        rotulo = escape(ROTULO_REDE.get(rede, rede), quote=True)
        linhas.append(f'<tr><th scope="row">{rotulo}</th><td>{numero(esc)}</td>{_td_censo(mat)}{_td_censo(doc)}<td>{numero(tur)}</td></tr>')
    return ('<div class="rolagem"><table class="tabela"><thead><tr>'
            '<th scope="col">Rede</th><th scope="col">Escolas</th><th scope="col">Matrículas</th>'
            '<th scope="col">Docentes</th><th scope="col">Turmas</th>'
            f'</tr></thead><tbody>{"".join(linhas)}</tbody></table></div>')


def _tabela_etapa(redes: dict[str, dict[str, int | None]], ordem_redes: list[str], ordem_etapas: list[str]) -> str:
    cab = "".join(f'<th scope="col">{escape(ROTULO_ETAPA_CENSO.get(e, e), quote=True)}</th>' for e in ordem_etapas)
    linhas = []
    for rede in ordem_redes:
        if rede not in redes:
            continue
        etapas = redes[rede]
        rotulo = escape(ROTULO_REDE.get(rede, rede), quote=True)
        celulas = "".join(_td_censo(etapas[e]) for e in ordem_etapas)
        linhas.append(f'<tr><th scope="row">{rotulo}</th>{celulas}</tr>')
    return (f'<div class="rolagem"><table class="tabela"><thead><tr><th scope="col">Rede</th>{cab}'
            f'</tr></thead><tbody>{"".join(linhas)}</tbody></table></div>')


def _nota_nao_publicado(rotulo: str, ano: int, motivo: str) -> str:
    return (f'<p class="nota"><strong>{escape(rotulo, quote=True)}:</strong> '
            f'{NAO_PUBLICADO} em {ano}, porque {escape(motivo, quote=True)}.</p>')


def _bloco_ano_censo(codigo: str, ano: int, dados: DadosEducacao, nivel_subtitulo: str) -> str:
    fora = dados.nao_publicados.get(ano, {})
    redes = (dados.censo_rede.get(codigo) or {}).get(ano)
    etapas = (dados.censo_etapa.get(codigo) or {}).get(ano)
    rotulos = dados.regras["tabelas"]
    partes = []
    sem_escola_no_ano = False
    if REDE in fora:
        partes.append(_nota_nao_publicado(rotulos[REDE]["rotulo"], ano, fora[REDE]))
    elif redes:
        partes.append(f"<{nivel_subtitulo}>Escolas, matrículas, docentes e turmas por rede</{nivel_subtitulo}>")
        partes.append(_tabela_rede(redes, dados.redes_censo))
    else:
        sem_escola_no_ano = True
        partes.append(f'<p class="nota">Sem escolas registradas no Censo Escolar em {ano}.</p>')
    if REDE_ETAPA in fora:
        partes.append(_nota_nao_publicado(rotulos[REDE_ETAPA]["rotulo"], ano, fora[REDE_ETAPA]))
    elif etapas:
        partes.append(f"<{nivel_subtitulo}>Matrículas por rede e etapa</{nivel_subtitulo}>")
        partes.append(_tabela_etapa(etapas, dados.redes_censo, dados.etapas_censo))
    elif not sem_escola_no_ano and REDE in fora:
        partes.append(f'<p class="nota">Sem escolas registradas no Censo Escolar em {ano}.</p>')
    return "\n".join(partes)


def _bloco_ideb(m: dict, dados: DadosEducacao) -> str:
    series = dados.ideb.get(m["codigo"])
    if not series:
        return (f'<h3>Ideb observado</h3>\n'
                f'<p class="nota">Sem Ideb registrado para {escape(m["nome"], quote=True)} nas edições coletadas.</p>')
    cab_anos = "".join(f'<th scope="col">{ano}</th>' for ano in dados.anos_ideb)
    linhas = []
    for etapa in dados.etapas_ideb:
        for rede in dados.redes_ideb:
            por_ano = series.get((etapa, rede))
            if por_ano is None:
                continue
            r_etapa = escape(ROTULO_ETAPA_IDEB.get(etapa, etapa), quote=True)
            r_rede = escape(ROTULO_REDE.get(rede, rede), quote=True)
            celulas = "".join(_td_ideb(por_ano.get(ano)) for ano in dados.anos_ideb)
            linhas.append(f'<tr><th scope="row">{r_etapa}</th><td class="situacao">{r_rede}</td>{celulas}</tr>')
    tabela = (f'<div class="rolagem"><table class="tabela"><thead><tr>'
              f'<th scope="col">Etapa</th><th scope="col" class="situacao">Rede</th>{cab_anos}'
              f'</tr></thead><tbody>{"".join(linhas)}</tbody></table></div>')
    nota = ('<p class="nota">Traço (—) indica ausência de Ideb divulgado no ano, nunca zero. '
            'A rede pública reúne as redes federal, estadual e municipal.</p>')
    return f"<h3>Ideb observado</h3>\n{tabela}\n{nota}"


def secao(municipio: dict, dados: DadosEducacao) -> str:
    """Seção de Educação da página de município: Censo Escolar (último ano aberto + anteriores recolhidos) e Ideb."""
    codigo = municipio["codigo"]
    nome_esc = escape(municipio["nome"], quote=True)
    faixa_censo = _faixa_anos(dados.anos_censo)
    faixa_ideb = _faixa_anos(dados.anos_ideb)
    intro = (f"<p>Dados do Censo Escolar ({faixa_censo}) e do Ideb observado ({faixa_ideb}) em {nome_esc}. "
             "Cada rede é apresentada separadamente, sem somas agregadas do município.</p>")

    tem_censo = bool(dados.censo_rede.get(codigo) or dados.censo_etapa.get(codigo))
    tem_nao_publicado = any(dados.nao_publicados.get(ano) for ano in dados.anos_censo)
    if not tem_censo and not tem_nao_publicado:
        bloco_censo = ('<h3>Censo Escolar</h3>\n'
                       '<p class="nota">Sem escolas registradas no Censo Escolar nos anos coletados.</p>')
    else:
        ultimo = dados.anos_censo[-1]
        anteriores = dados.anos_censo[:-1]
        partes_censo = [f"<h3>Censo Escolar ({ultimo})</h3>", _bloco_ano_censo(codigo, ultimo, dados, "h4")]
        if anteriores:
            blocos_ant = [f"<h4>{ano}</h4>\n{_bloco_ano_censo(codigo, ano, dados, 'h5')}" for ano in reversed(anteriores)]
            faixa_ant = _faixa_anos(anteriores)
            partes_censo.append(
                f'<details class="detalhe"><summary>Anos anteriores do Censo Escolar ({faixa_ant})</summary>\n'
                + "\n".join(blocos_ant) + "\n</details>")
        bloco_censo = "\n".join(partes_censo)

    bloco_ideb = _bloco_ideb(municipio, dados)
    return (f'<section class="educacao" aria-labelledby="educacao">\n'
            f'<h2 id="educacao">Educação</h2>\n'
            f"{intro}\n{bloco_censo}\n{bloco_ideb}\n"
            f"</section>")


def _dia_iso(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}"


def _data_http_iso(valor: object) -> str | None:
    if not isinstance(valor, str) or not valor.strip():
        return None
    texto = valor.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2}Z)?", texto):
        return texto if "T" in texto else f"{texto}T00:00:00Z"
    try:
        dt = parsedate_to_datetime(texto)
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ultima_alteracao(dados: DadosEducacao, base: str | None = None) -> str | None:
    """Data ISO (UTC) da modificação mais recente na origem entre as fontes da educação."""
    datas = []
    for info in dados.fontes.values():
        if not isinstance(info, dict):
            continue
        if base is not None and info.get("base") != base:
            continue
        iso = _data_http_iso(info.get("last_modified"))
        if iso:
            datas.append(iso)
    return max(datas) if datas else None


def _linha_coleta(sujeito: str, genero: str, ultima: str | None, quando: str, nota: str = "") -> str:
    partes = [f"modificad{genero}s na origem até {_dia_iso(ultima)}"] if ultima else []
    partes += [f"coletad{genero}s {quando}"] if quando else []
    return f"<dt>Coleta</dt><dd>{sujeito} {', '.join(partes)}.{nota}</dd>\n" if partes else ""


def _item_fonte(prefixo: str, nome: str, info: dict) -> str:
    url = info.get("url")
    nome_esc = escape(nome, quote=True)
    link = f'<a href="{escape(url, quote=True)}">{nome_esc}</a>' if isinstance(url, str) and url else nome_esc
    tamanho = f", {_megabytes(info['bytes'])}" if _eh_inteiro(info.get("bytes")) else ""
    sha = info.get("sha256")
    hash_html = f'. SHA-256 <code class="hash">{escape(sha, quote=True)}</code>' if isinstance(sha, str) and sha else ""
    return f"<li>{escape(prefixo, quote=True)}: {link}{tamanho}{hash_html}</li>"


def fonte(dados: DadosEducacao, coleta: dict | None = None) -> str:
    """Blocos do Censo Escolar e do Ideb no painel Fonte e método."""
    bases = dados.regras_inep["bases"]
    base_censo, base_ideb = bases["inep_censo_escolar"], bases["inep_ideb"]
    tabelas = dados.regras["tabelas"]
    criterio = dados.criterio

    fora_itens = []
    for ano in dados.anos_censo:
        for tid in (REDE, REDE_ETAPA):
            motivo = dados.nao_publicados.get(ano, {}).get(tid)
            if motivo:
                rotulo = tabelas[tid]["rotulo"].lower()
                fora_itens.append(f"<li>{ano}, {escape(rotulo, quote=True)}: {escape(motivo, quote=True)}.</li>")
    fora_html = (f"<ul>{''.join(fora_itens)}</ul>" if fora_itens
                 else "Todas as tabelas passaram no critério em todos os anos.")
    criterio_txt = (f" Critério: no máximo {criterio['valor_oculto_pct_max']}% do total oculto e "
                    f"{criterio['celulas_ocultas_pct_max']}% das células positivas ocultas, e zero no teste de dedução.")

    fontes_censo = sorted(
        ((nome, info) for nome, info in dados.fontes.items()
         if isinstance(info, dict) and info.get("base") == "inep_censo_escolar"),
        key=lambda par: (par[1].get("ano", 0), par[0]),
    )
    lista_fontes_censo = "".join(_item_fonte(str(info.get("ano", "")), nome, info) for nome, info in fontes_censo)
    ressalvas_censo = "".join(
        f"<li>{escape(r, quote=True)}</li>"
        for r in [*tabelas[REDE]["ressalvas"], *tabelas[REDE_ETAPA]["ressalvas"]]
    )

    ordem_etapa = {e: i for i, e in enumerate(dados.etapas_ideb)}
    fontes_ideb = sorted(
        ((nome, info) for nome, info in dados.fontes.items()
         if isinstance(info, dict) and info.get("base") == "inep_ideb"),
        key=lambda par: (ordem_etapa.get(par[1].get("etapa", ""), 99), par[0]),
    )
    lista_fontes_ideb = "".join(
        _item_fonte(ROTULO_ETAPA_IDEB.get(info.get("etapa", ""), str(info.get("etapa", ""))), nome, info)
        for nome, info in fontes_ideb
    )

    totais_marcas: dict[str, int] = {}
    for por_ano in dados.marcas_ideb.values():
        if not isinstance(por_ano, dict):
            continue
        for contagem in por_ano.values():
            if not isinstance(contagem, dict):
                continue
            for marca, qtd in contagem.items():
                if marca != "com_valor" and _eh_inteiro(qtd):
                    totais_marcas[marca] = totais_marcas.get(marca, 0) + qtd
    lista_marcas = []
    for marca, descricao in dados.marcas_descricao.items():
        qtd = totais_marcas.get(marca, 0)
        ocorrencias = f" ({numero(qtd)} {'ocorrência' if qtd == 1 else 'ocorrências'})" if qtd else ""
        lista_marcas.append(f"<li><code>{escape(marca, quote=True)}</code>: {escape(descricao, quote=True)}{ocorrencias}.</li>")

    ressalvas_ideb = "".join(f"<li>{escape(r, quote=True)}</li>" for r in tabelas[IDEB]["ressalvas"])
    edicao = base_ideb["edicao"]
    coletado_em = dados.coletado_em or (coleta.get("coletado_em") if isinstance(coleta, dict) else None)
    do_censo = "; ".join(f"em {dia} ({', '.join(map(str, anos))})" for dia, anos in dados.coletas.items())
    coleta_iso = _data_http_iso(coletado_em)
    coleta_censo = _linha_coleta("Arquivos do INEP", "o", ultima_alteracao(dados, "inep_censo_escolar"), do_censo,
                                 " O ano já publicado não é mais atualizado aqui, e o INEP pode mostrar outro número.")
    coleta_ideb = _linha_coleta("Planilhas do INEP", "a", ultima_alteracao(dados, "inep_ideb"), f"em {_dia_iso(coleta_iso)}" if coleta_iso else "")
    bloco_censo = f"""<section class="fonte__bloco" aria-labelledby="f-censo-escolar">
<h3 id="f-censo-escolar">Censo Escolar (INEP)</h3>
<dl class="ficha">
<dt>Órgão e pesquisa</dt><dd>{escape(base_censo['orgao'], quote=True)}, {escape(base_censo['nome'], quote=True)}.</dd>
<dt>Período de referência</dt><dd>{escape(_faixa_anos(dados.anos_censo), quote=True)}</dd>
{coleta_censo}<dt>Privacidade</dt><dd>Contagens de 1 a {dados.k - 1} de matrículas e docentes não são publicadas, e outras células são ocultadas junto para que nenhuma possa ser descoberta por subtração, numa tabela ou entre tabelas. Toda célula oculta aparece do mesmo jeito, como {OCULTO}, sem dizer por que foi ocultada nem quanto pode valer. Zero aparece como zero. Escolas e turmas contam estabelecimentos e turmas, não pessoas.</dd>
<dt>Não publicado</dt><dd>{fora_html}{escape(criterio_txt, quote=True)}</dd>
<dt>Arquivos de origem</dt><dd>{f"<ul>{lista_fontes_censo}</ul>" if lista_fontes_censo else "Não informados."}</dd>
<dt>Ressalvas</dt><dd><ul>{ressalvas_censo}</ul></dd>
</dl>
</section>"""
    bloco_ideb = f"""<section class="fonte__bloco" aria-labelledby="f-ideb">
<h3 id="f-ideb">Ideb (INEP)</h3>
<dl class="ficha">
<dt>Órgão e pesquisa</dt><dd>{escape(base_ideb['orgao'], quote=True)}, {escape(base_ideb['nome'], quote=True)} (edição {edicao}).</dd>
<dt>Período de referência</dt><dd>{escape(', '.join(str(a) for a in dados.anos_ideb), quote=True)}</dd>
{coleta_ideb}<dt>Supressão</dt><dd>{escape(tabelas[IDEB]['metricas']['ideb']['supressao']['motivo'], quote=True)}</dd>
<dt>Marcas de ausência</dt><dd>Todas as marcas oficiais de ausência das planilhas do INEP aparecem como {AUSENTE}, nunca como zero:<ul>{"".join(lista_marcas)}</ul></dd>
<dt>Arquivos de origem</dt><dd>{f"<ul>{lista_fontes_ideb}</ul>" if lista_fontes_ideb else "Não informados."}</dd>
<dt>Ressalvas</dt><dd><ul>{ressalvas_ideb}</ul></dd>
</dl>
</section>"""
    return f"{bloco_censo}\n{bloco_ideb}"
