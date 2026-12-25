"""Leitos e estabelecimentos de saúde na página de município, com os arquivos já conferidos de `python -m pipeline.cnes coletar`.
Entram no site por uma de duas opções de `python -m pipeline construir`:

- `--cnes-local`, num build local: não muda o catálogo, não publica os arquivos e recusa rodar no CI;
- `--cnes`, para publicar: só com `publicacao: {site: true}` em catalogo/cnes.yaml. Também copia para o site o cnes.json e os
  dois Parquets (`copiar`).

O HTML usa só tabelas puras e semânticas, sem SVG inline e sem JavaScript:
- leito é estoque: cada competência é uma coluna, com o mês por extenso, e nenhum número junta duas;
- leitos do SUS e de UTI são partes dos existentes, e a linha de cada um diz isso, para ninguém somar;
- os estabelecimentos são a posição de um dia, com a data no título. O total inclui consultórios, clínicas e farmácias, e os
  quatro grupos são partes dele. Não há recorte de consultório nem de pessoa física: a coleta não os grava;
- município sem leito em competência nenhuma, ou sem estabelecimento ativo, tem só o texto que diz isso, sem tabela. Com leito
  numa competência e zero na outra, a tabela mostra as duas, e um aviso diz em qual não havia;
- zero que se repete em todas as colunas vira frase: leitos de UTI, e grupo de estabelecimento que o município não tem;
- cnes.json que não corresponde a catalogo/cnes.yaml, arquivo que falta ou sobra, SHA-256 ou tamanho divergente, parte maior
  que o total e soma do país diferente da declarada param o build com ErroCnes.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import escape
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import yaml

CATALOGO = Path(__file__).resolve().parent.parent / "catalogo" / "cnes.yaml"
LEITOR = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
RESUMO = "cnes.json"
# Como em site.py: o Brasil não tem horário de verão desde 2019.
BRASILIA = timezone(timedelta(hours=-3))
MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro")
OPENDATASUS = "https://dadosabertos.saude.gov.br/dataset/"
TABNET = "http://tabnet.datasus.gov.br/cgi/deftohtm.exe?cnes/cnv/"
LICENCAS = {"cc-by": ("Creative Commons Atribuição (CC BY)", "http://www.opendefinition.org/licenses/cc-by")}

UNIDADES, LEITOS, SUS, UTI, UTI_SUS = "unidades_com_leito", "leitos_existentes", "leitos_sus", "leitos_uti", "leitos_uti_sus"
TOTAL, HOSPITALARES = "estabelecimentos", "hospitalares"
# As linhas da tabela de leitos: o rótulo e o que ela é das de cima. O navegador não quebra rótulo de linha: a quebra é a que faz
# as duas competências caberem na tela do celular.
LINHAS_DE_LEITOS = {
    LEITOS: ("Leitos existentes", ""),
    SUS: ("Leitos que atendem o SUS", "parte dos existentes"),
    UTI: ("Leitos de UTI", "parte dos existentes"),
    UTI_SUS: ("Leitos de UTI que<br>atendem o SUS", "parte dos dois acima"),
    UNIDADES: ("Unidades com leito", "hospitais e outras"),
}
# Os grupos de estabelecimento: o rótulo do catálogo, com a mesma quebra, e o nome no meio de uma frase.
GRUPOS = {
    "unidades_basicas": ("Postos e centros de saúde", "postos e centros de saúde"),
    HOSPITALARES: ("Hospitais, unidades mistas<br>e prontos-socorros", "hospitais, unidades mistas e prontos-socorros"),
    "pronto_atendimento": ("Unidades de pronto<br>atendimento", "unidades de pronto atendimento"),
    "caps": ("Centros de atenção<br>psicossocial (CAPS)", "centros de atenção psicossocial (CAPS)"),
}


class ErroCnes(RuntimeError):
    """Os arquivos locais do CNES não servem para montar a página."""


@dataclass
class DadosCnes:
    """O CNES conferido e indexado por código de município de 7 dígitos (acesso O(1))."""
    competencias: list[int]                                   # AAAAMM, da mais antiga para a mais nova
    leitos: dict[str, dict[int, dict[str, int]]]
    estabelecimentos: dict[str, dict[str, int]]
    posicao_em: str                                           # o dia da cópia do cadastro, AAAA-MM-DD
    fontes: dict[str, dict]
    coletado_em: str
    arquivos: dict[str, dict]
    resumo_sha256: str                                        # do cnes.json que foi conferido
    regras: dict


# ---------------------------------------------------------------------------------------------------------------
# Números, listas e datas


def numero(valor: int) -> str:
    return f"{valor:,}".replace(",", ".")


def por_extenso(competencia: int) -> str:
    """202611 é "novembro de 2026"."""
    return f"{MESES[competencia % 100 - 1]} de {competencia // 100}"


def _lista(itens: list[str], ligacao: str = " e ") -> str:
    return itens[0] if len(itens) == 1 else ", ".join(itens[:-1]) + ligacao + itens[-1]


def _megabytes(n: int) -> str:
    return f"{n / 1e6:.1f}".replace(".", ",") + " MB"


def _barras(iso: str) -> str:
    """2026-12-25 é 25/12/2026."""
    return "/".join(reversed(iso.split("-")))


def _data(valor: object, formato: str) -> datetime | None:
    try:
        return datetime.strptime(valor, formato)
    except (TypeError, ValueError):
        return None


def _instante(last_modified: object) -> datetime | None:
    """Um Last-Modified em UTC, ou None se não for uma data."""
    try:
        lido = parsedate_to_datetime(last_modified)
        return (lido if lido.tzinfo else lido.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def _dia_http(last_modified: object) -> str | None:
    """O dia de um Last-Modified, no horário de Brasília, como AAAA-MM-DD, ou None se não for uma data."""
    instante = _instante(last_modified)
    return instante and instante.astimezone(BRASILIA).strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------------------------------------------
# Leitura e validação


def _regras() -> dict:
    try:
        regras = yaml.load(CATALOGO.read_text(encoding="utf-8"), Loader=LEITOR)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as erro:
        raise ErroCnes(f"{CATALOGO}: não foi possível ler as regras ({erro})") from None
    if not isinstance(regras, dict):
        raise ErroCnes(f"{CATALOGO}: regras inválidas")
    return regras


def _exigencia(onde: str):
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroCnes(f"{onde}: {mensagem}")
    return exigir


def _conferir_resumo(resumo: object, regras: dict, onde: Path) -> None:
    """cnes.json tem tudo o que a página mostra, e é o que catalogo/cnes.yaml diz hoje."""
    exigir = _exigencia(str(onde))
    exigir(isinstance(resumo, dict), "estrutura inválida")
    base, coleta, tabelas, estoque = regras["base"], regras["coleta"], regras["tabelas"], regras["estoque"]
    descrever = lambda t: {"chave": t["chave"], "metricas": {m: {c: r[c] for c in ("rotulo", "unidade", "tipos", "parte_de") if c in r} for m, r in t["metricas"].items()}}
    esperado = {"base": {c: base[c] for c in ("id", "nome", "orgao", "licenca")}, "supressao": base["supressao"], "estoque": estoque["regra"], "tipos": regras["tipos"],
                "tabelas": {nome: descrever(t) for nome, t in tabelas.items()}, "ressalvas": regras["ressalvas"]}
    for campo, valor in esperado.items():
        exigir(campo in resumo, f"falta {campo}")
        exigir(resumo[campo] == valor, f"{campo} diverge de catalogo/cnes.yaml: rode de novo `python -m pipeline.cnes coletar`")
    exigir(resumo["supressao"].get("aplica") is False and str(resumo["supressao"].get("motivo") or "").strip(), "supressao sem o motivo")
    exigir(_data(resumo.get("coletado_em"), "%Y-%m-%dT%H:%M:%SZ"), "sem a data da coleta")

    fechados, aberto = estoque["leitos"]["fechados"], estoque["leitos"]["aberto"]
    enderecos = {f"leitos_{ano}": coleta["origem"] + coleta["leitos"]["arquivo"].format(ano=ano) for ano in [*fechados, aberto["ano"]]}
    enderecos[TOTAL] = coleta["origem"] + coleta["estabelecimentos"]["arquivo"]
    fontes = resumo.get("fontes")
    exigir(isinstance(fontes, dict) and set(fontes) == set(enderecos), f"fontes não são {sorted(enderecos)}")
    for nome, url in enderecos.items():
        item = fontes[nome]
        exigir(isinstance(item, dict) and item.get("url") == url, f"fontes.{nome}: o endereço diverge de catalogo/cnes.yaml")
        exigir(type(item.get("bytes")) is int and item["bytes"] > 0 and isinstance(item.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", item["sha256"]),
               f"fontes.{nome} sem bytes ou SHA-256")
        exigir(_dia_http(item.get("last_modified")), f"fontes.{nome} sem a data de modificação na origem")

    # Dos anos fechados, dezembro; do aberto, uma só, que não é anterior à do catálogo. Mais de uma do mesmo ano viraria soma.
    leitos = resumo.get("leitos")
    competencias = leitos.get("competencias") if isinstance(leitos, dict) else None
    exigir(isinstance(competencias, dict) and all(re.fullmatch(r"[0-9]{4}(0[1-9]|1[0-2])", c) for c in competencias), "leitos sem as competências")
    lidas = [int(c) for c in competencias]
    exigir(lidas[:-1] == sorted(fechados.values()) and lidas[-1] // 100 == aberto["ano"] and lidas[-1] >= aberto["minima"],
           f"as competências {lidas} não são dezembro de cada ano fechado e uma do ano aberto, como em catalogo/cnes.yaml")
    exigir(leitos.get("tipos") == tabelas["leitos"]["tipos"], "leitos.tipos diverge de catalogo/cnes.yaml")
    for competencia, item in competencias.items():
        exigir(isinstance(item, dict) and all(type(item.get(c)) is int for c in ("municipios_com_leito", "municipios_sem_leito")), f"competência {competencia} sem a cobertura")
        _conferir_brasil(item.get("brasil"), tabelas["leitos"]["metricas"], f"leitos de {competencia}", exigir)
    cadastro = resumo.get(TOTAL)
    exigir(isinstance(cadastro, dict) and _data(cadastro.get("posicao_em"), "%Y-%m-%d"), "estabelecimentos sem a data da posição")
    exigir(cadastro["posicao_em"] == _dia_http(fontes[TOTAL]["last_modified"]), "a data da posição dos estabelecimentos não é a do arquivo de origem")
    exigir(type(cadastro.get("ativos")) is int and isinstance(cadastro.get("municipios_sem_ativo"), list), "estabelecimentos sem a cobertura")
    _conferir_brasil(cadastro.get("brasil"), tabelas[TOTAL]["metricas"], TOTAL, exigir)

    arquivos = resumo.get("arquivos")
    exigir(isinstance(arquivos, dict) and set(arquivos) == {t["arquivo"] for t in tabelas.values()}, "arquivos não são os dois do catálogo")
    for nome, meta in arquivos.items():
        exigir(isinstance(meta, dict) and all(type(meta.get(c)) is int for c in ("linhas", "bytes")) and isinstance(meta.get("sha256"), str), f"metadados inválidos para {nome}")


def _conferir_brasil(brasil: object, metricas: dict, onde: str, exigir) -> None:
    exigir(isinstance(brasil, dict) and set(brasil) == set(metricas) and all(type(v) is int for v in brasil.values()), f"{onde}: sem o total do país em cada métrica")


def _ler_parquet(bruto: bytes, tabela: dict, linhas: int, onde: str) -> list[dict]:
    """As linhas de um dos Parquets, com as colunas, os tipos, os códigos e os números conferidos."""
    exigir = _exigencia(onde)
    try:
        lida = pq.read_table(io.BytesIO(bruto))
    except (OSError, pa.ArrowException, ValueError) as erro:
        raise ErroCnes(f"{onde}: não foi possível ler ({erro})") from None
    # Coluna a mais também para: é por ela que nome ou contato de alguém chegaria aqui.
    esperadas = [*tabela["chave"], *tabela["metricas"]]
    exigir(lida.schema.names == esperadas, f"colunas {lida.schema.names}, esperadas {esperadas}")
    for coluna in esperadas:
        tipo = lida.schema.field(coluna).type
        if coluna == "codigo":
            # Texto: como número, perderia zeros à esquerda.
            exigir(pa.types.is_string(tipo) or pa.types.is_large_string(tipo), "a coluna codigo precisa ser texto")
        else:
            exigir(pa.types.is_integer(tipo), f"a coluna {coluna} precisa ser inteira")
        exigir(not lida[coluna].null_count, f"{coluna} com valor vazio")
    exigir(lida.num_rows == linhas, f"tem {lida.num_rows} linhas, e {RESUMO} declara {linhas}")
    partes = [(m, r["parte_de"]) for m, r in tabela["metricas"].items() if r.get("parte_de")] + tabela.get("nao_passa_de", [])
    vistas, saida = set(), lida.to_pylist()
    for l in saida:
        chave = tuple(l[c] for c in tabela["chave"])
        exigir(re.fullmatch(r"[0-9]{7}", l["codigo"]), f"código de município inválido ({l['codigo']!r})")
        exigir(chave not in vistas, f"linha repetida ({chave})")
        vistas.add(chave)
        for metrica in tabela["metricas"]:
            exigir(l[metrica] >= 0, f"{metrica} com número negativo ({chave})")
        for parte, todo in partes:
            exigir(l[parte] <= l[todo], f"{parte} maior que {todo} ({chave})")
    return saida


def _indexar_leitos(linhas: list[dict], resumo: dict, metricas: dict, onde: str) -> dict[str, dict[int, dict[str, int]]]:
    exigir, leitos = _exigencia(onde), {}
    for l in linhas:
        codigo, competencia = l.pop("codigo"), l.pop("competencia")
        exigir(str(competencia) in resumo["leitos"]["competencias"], f"competência que {RESUMO} não declara ({competencia})")
        exigir(bool(l[UNIDADES]) == bool(l[LEITOS]), f"unidade sem leito, ou leito sem unidade ({codigo} em {competencia})")
        # Cada unidade da lista tem ao menos um leito.
        exigir(l[UNIDADES] <= l[LEITOS], f"mais unidades que leitos ({codigo} em {competencia})")
        leitos.setdefault(codigo, {})[competencia] = l
    faltam = sorted(c for c, do_municipio in leitos.items() if len(do_municipio) != len(resumo["leitos"]["competencias"]))
    exigir(not faltam, f"{len(faltam)} municípios sem alguma das competências, como {faltam[:3]}")
    for texto, item in resumo["leitos"]["competencias"].items():
        do_mes = [d[int(texto)] for d in leitos.values()]
        exigir({m: sum(l[m] for l in do_mes) for m in metricas} == item["brasil"], f"a soma dos municípios em {texto} não é o total que {RESUMO} declara")
        com = sum(bool(l[LEITOS]) for l in do_mes)
        exigir((com, len(do_mes) - com) == (item["municipios_com_leito"], item["municipios_sem_leito"]), f"a cobertura de {texto} não é a que {RESUMO} declara")
    return leitos


def _indexar_estabelecimentos(linhas: list[dict], resumo: dict, metricas: dict, codigos: set[str], onde: str) -> dict[str, dict[str, int]]:
    exigir, cadastro = _exigencia(onde), resumo[TOTAL]
    for l in linhas:
        exigir(sum(l[g] for g in metricas if g != TOTAL) <= l[TOTAL], f"os grupos somam mais que o total ({l['codigo']})")
    valores = {l.pop("codigo"): l for l in linhas}
    exigir(set(valores) == codigos, "os municípios não são os mesmos do arquivo de leitos")
    exigir({m: sum(l[m] for l in valores.values()) for m in metricas} == cadastro["brasil"] and cadastro["brasil"][TOTAL] == cadastro["ativos"],
           f"a soma dos municípios não é o total que {RESUMO} declara")
    exigir(sorted(c for c, l in valores.items() if not l[TOTAL]) == cadastro["municipios_sem_ativo"], f"os municípios sem nenhum ativo não são os que {RESUMO} declara")
    return valores


def carregar(pasta: Path) -> DadosCnes:
    """Lê e valida os arquivos de `python -m pipeline.cnes coletar`, indexando por município (7 dígitos)."""
    pasta, regras = Path(pasta), _regras()
    caminho, tabelas = pasta / RESUMO, regras["tabelas"]
    if not caminho.is_file():
        raise ErroCnes(f"{pasta}: falta {RESUMO}; rode antes `python -m pipeline.cnes coletar`")
    try:
        lido = caminho.read_bytes()
        resumo = json.loads(lido.decode("utf-8"))
    except (OSError, ValueError) as erro:
        raise ErroCnes(f"{caminho}: JSON inválido ({erro})") from None
    _conferir_resumo(resumo, regras, caminho)
    sobra = sorted({p.relative_to(pasta).as_posix() for p in pasta.rglob("*.parquet")} - set(resumo["arquivos"]))
    if sobra:
        raise ErroCnes(f"{pasta}: arquivos fora de {RESUMO}: {', '.join(sobra)}")
    lidas = {}
    for nome, tabela in tabelas.items():
        arquivo, meta = tabela["arquivo"], resumo["arquivos"][tabela["arquivo"]]
        if not (pasta / arquivo).is_file():
            raise ErroCnes(f"{pasta}: falta o arquivo declarado {arquivo}")
        bruto = (pasta / arquivo).read_bytes()
        if len(bruto) != meta["bytes"]:
            raise ErroCnes(f"{pasta}: {arquivo} tem {len(bruto)} bytes, mas {RESUMO} declara {meta['bytes']}")
        if hashlib.sha256(bruto).hexdigest() != meta["sha256"]:
            raise ErroCnes(f"{pasta}: SHA-256 de {arquivo} não confere com {RESUMO}")
        lidas[nome] = _ler_parquet(bruto, tabela, meta["linhas"], f"{pasta}: {arquivo}")
    leitos = _indexar_leitos(lidas["leitos"], resumo, tabelas["leitos"]["metricas"], f"{pasta}: {tabelas['leitos']['arquivo']}")
    ativos = _indexar_estabelecimentos(lidas[TOTAL], resumo, tabelas[TOTAL]["metricas"], set(leitos), f"{pasta}: {tabelas[TOTAL]['arquivo']}")
    return DadosCnes(competencias=[int(c) for c in resumo["leitos"]["competencias"]], leitos=leitos, estabelecimentos=ativos,
                     posicao_em=resumo[TOTAL]["posicao_em"], fontes=resumo["fontes"], coletado_em=resumo["coletado_em"], arquivos=resumo["arquivos"],
                     resumo_sha256=hashlib.sha256(lido).hexdigest(), regras=regras)


def copiar(pasta: Path, destino: Path, dados: DadosCnes) -> list[str]:
    """Copia para `destino` o cnes.json e os dois Parquets, e nenhum outro arquivo de `pasta`. `dados` é o que `carregar` leu
    dela: os três precisam ser os mesmos que foram conferidos e desenhados."""
    pasta, destino = Path(pasta), Path(destino)
    if destino.exists():
        raise ErroCnes(f"{destino}: já existe no site e misturaria duas versões")
    lidos = {nome: (pasta / nome).read_bytes() for nome in (RESUMO, *dados.arquivos)}
    if hashlib.sha256(lidos[RESUMO]).hexdigest() != dados.resumo_sha256:
        raise ErroCnes(f"{pasta / RESUMO}: mudou depois de conferido")
    for nome, meta in dados.arquivos.items():
        if len(lidos[nome]) != meta["bytes"] or hashlib.sha256(lidos[nome]).hexdigest() != meta["sha256"]:
            raise ErroCnes(f"{pasta / nome}: mudou depois de conferido")
    destino.mkdir(parents=True)
    for nome, bruto in lidos.items():
        (destino / nome).write_bytes(bruto)
    return sorted(lidos)


# ---------------------------------------------------------------------------------------------------------------
# Seção da página


def _tabela(cabecalho: list[str], linhas: list[str]) -> str:
    colunas = "".join(f'<th scope="col">{c}</th>' for c in cabecalho)
    return f'<div class="rolagem"><table class="tabela"><thead><tr>{colunas}</tr></thead><tbody>{"".join(linhas)}</tbody></table></div>'


def _tr(rotulo: str, valores: list[int]) -> str:
    return f'<tr><th scope="row">{rotulo}</th>{"".join(f"<td>{numero(v)}</td>" for v in valores)}</tr>'


def _leitos(do_municipio: dict[int, dict[str, int]], competencias: list[int], nome: str) -> str:
    quando = {c: por_extenso(c) for c in competencias}
    sem = [c for c in competencias if not do_municipio[c][LEITOS]]
    if len(sem) == len(competencias):
        return (f'<h3>Leitos</h3>\n<p class="nota">Em {_lista(list(quando.values()), " e em ")}, nenhum hospital, unidade mista ou pronto-socorro de {nome} tinha leito '
                "cadastrado no CNES.</p>\n<p>Hospital-dia, clínicas e CAPS também podem ter leito, e esta lista não os cobre.</p>")
    linhas = {m: [do_municipio[c][m] for c in competencias] for m in LINHAS_DE_LEITOS}
    sem_uti = not any(linhas[UTI])
    corpo = []
    for metrica, (rotulo, parte) in LINHAS_DE_LEITOS.items():
        if sem_uti and metrica in (UTI, UTI_SUS):
            continue
        corpo.append(_tr(rotulo + (f'<br><span class="situacao">{parte}</span>' if parte else ""), linhas[metrica]))
    partes = [f"<h3>Leitos em {_lista(list(quando.values()))}</h3>",
              "<p>Leito é estoque: cada coluna é a quantidade cadastrada naquele mês, e os meses não se somam. Leito cadastrado não quer dizer leito livre nem ocupado.</p>",
              _tabela(["Quantidade", *quando.values()], corpo)]
    if sem:
        partes.append(f'<p class="nota">Em {_lista([quando[c] for c in sem])}, o CNES não listava nenhuma unidade com leito em {nome}.</p>')
    partes.append(f"<p>Nenhum leito de UTI cadastrado em {_lista(list(quando.values()), ' nem em ')}.</p>" if sem_uti else "")
    return "\n".join(p for p in partes if p)


def _estabelecimentos(ativos: dict[str, int], ultima: dict[str, int], dados: DadosCnes, nome: str) -> str:
    dia = _barras(dados.posicao_em)
    if not ativos[TOTAL]:
        return (f'<h3>Estabelecimentos de saúde</h3>\n<p class="nota">Em {dia}, o cadastro não tinha nenhum estabelecimento ativo em {nome}.</p>\n'
                "<p>O cadastro desativa e reativa registros de um dia para o outro: o zero pode ser passageiro.</p>")
    tem = [g for g in GRUPOS if ativos[g]]
    linhas = [_tr("Total de ativos", [ativos[TOTAL]])] + [_tr(GRUPOS[g][0], [ativos[g]]) for g in tem]
    outros = "consultórios, clínicas, farmácias, laboratórios e serviços de gestão, públicos e privados."
    if tem:
        texto = f"{'Os grupos são partes' if len(tem) > 1 else 'O grupo é parte'} do total, que inclui também {outros} O total não é"
    else:
        texto = f"O total inclui {outros} Não é"
    partes = [f"<h3>Estabelecimentos de saúde ativos em {dia}</h3>", _tabela(["Estabelecimentos", dia], linhas), f"<p>{texto} o número de lugares que atendem pelo SUS.</p>"]
    if falta := [GRUPOS[g][1] for g in GRUPOS if g not in tem]:
        partes.append(f"<p>Nenhum ativo {'deste tipo' if len(falta) == 1 else 'destes tipos'}: {'; '.join(falta)}.</p>")
    # Os leitos e o cadastro são de datas diferentes: sem isto, as duas tabelas pareceriam se contradizer.
    mes = por_extenso(dados.competencias[-1])
    if ativos[HOSPITALARES] and not ultima[LEITOS]:
        partes.append(f'<p class="nota">Unidade hospitalar ativa pode não ter leito cadastrado: a lista de leitos é de {mes}, e o cadastro, de {dia}.</p>')
    elif ultima[LEITOS] and not ativos[HOSPITALARES]:
        partes.append(f'<p class="nota">A lista de leitos é de {mes}, e o cadastro, de {dia}: entre as duas datas, a unidade com leito saiu dos hospitais ativos.</p>')
    return "\n".join(partes)


def secao(municipio: dict, dados: DadosCnes) -> str:
    """Seção do CNES na página de município: os leitos de cada competência e os estabelecimentos ativos no dia da cópia."""
    nome, leitos = escape(municipio["nome"], quote=True), dados.leitos.get(municipio["codigo"])
    abre = '<section class="cnes" aria-labelledby="cnes">\n<h2 id="cnes">Leitos e estabelecimentos de saúde</h2>\n'
    if leitos is None:
        return f'{abre}<p class="nota">A coleta do CNES não traz {nome}. A ausência não é zero.</p>\n</section>'
    blocos = [_leitos(leitos, dados.competencias, nome), _estabelecimentos(dados.estabelecimentos[municipio["codigo"]], leitos[dados.competencias[-1]], dados, nome)]
    return abre + "\n".join(blocos) + "\n</section>"


# ---------------------------------------------------------------------------------------------------------------
# Fonte e método


def ultima_alteracao(dados: DadosCnes) -> str:
    """Data ISO (UTC) da modificação mais recente na origem, entre os arquivos de leitos e o cadastro."""
    return max(_instante(item["last_modified"]).strftime("%Y-%m-%dT%H:%M:%SZ") for item in dados.fontes.values())


def _arquivo(rotulo: str, item: dict) -> str:
    url = escape(item["url"], quote=True)
    return (f'<li>{escape(rotulo, quote=True)}: <a href="{url}">{escape(item["url"].rsplit("/", 1)[-1], quote=True)}</a>, {_megabytes(item["bytes"])}, de '
            f'{_barras(_dia_http(item["last_modified"]))}. SHA-256 <code class="hash">{escape(item["sha256"], quote=True)}</code></li>')


def fonte(dados: DadosCnes, coleta: dict | None = None) -> str:
    """Bloco do CNES no painel Fonte e método. `coleta` é a do IBGE, das outras seções: a data mostrada aqui é a de cnes.json."""
    base, tipos = dados.regras["base"], dados.regras["tipos"]
    lista = lambda itens: "<ul>" + "".join(f"<li>{escape(i, quote=True)}</li>" for i in itens) + "</ul>"
    licenca, endereco = LICENCAS[base["licenca"]["id"]]
    coletado = _data(dados.coletado_em, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(BRASILIA).strftime("%d/%m/%Y")
    arquivos = "".join(_arquivo("Cadastro de estabelecimentos" if nome == TOTAL else f"Leitos de {nome.removeprefix('leitos_')}", item) for nome, item in dados.fontes.items())
    cobre = _lista([tipos[t].lower() for t in dados.regras["tabelas"]["leitos"]["tipos"]])
    return f"""<section class="fonte__bloco" aria-labelledby="f-cnes">
<h3 id="f-cnes">Leitos e estabelecimentos de saúde (CNES)</h3>
<dl class="ficha">
<dt>Órgão e pesquisa</dt><dd>{escape(base['orgao'], quote=True)}. {escape(base['nome'], quote=True)} (CNES).</dd>
<dt>Acesso</dt><dd>No OpenDataSUS, <a href="{OPENDATASUS}hospitais-e-leitos">Hospitais e Leitos</a> e <a href="{OPENDATASUS}cnes-cadastro-nacional-de-estabelecimentos-de-saude">cadastro de estabelecimentos</a>. Para conferir os leitos no TabNet, some os <a href="{TABNET}leiintbr.def">de internação</a> e os <a href="{TABNET}leiutibr.def">complementares</a>, nos tipos de estabelecimento abaixo.</dd>
<dt>Período de referência</dt><dd>Leitos: {_lista([por_extenso(c) for c in dados.competencias])}. Estabelecimentos: {_barras(dados.posicao_em)}. {escape(dados.regras['estoque']['regra'], quote=True)}</dd>
<dt>Tipos com leito na lista</dt><dd>{escape(cobre, quote=True)}.</dd>
<dt>Coleta</dt><dd>Arquivos baixados em {coletado}.</dd>
<dt>Arquivos de origem</dt><dd><ul>{arquivos}</ul></dd>
<dt>Licença</dt><dd><a href="{endereco}">{licenca}</a>, sem a versão, como declara o OpenDataSUS. Atribuição: {escape(base['licenca']['atribuicao'], quote=True)}.</dd>
<dt>Supressão</dt><dd>Não se aplica. {escape(base['supressao']['motivo'], quote=True)}</dd>
<dt>Ressalvas</dt><dd>{lista(dados.regras['ressalvas'])}</dd>
</dl>
</section>"""
