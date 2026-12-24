"""PIB dos Municípios na página de município, com o arquivo já conferido de `python -m pipeline.pib coletar`. Entra no site
por uma de duas opções de `python -m pipeline construir`:

- `--pib-local`, num build local: não muda o catálogo, não publica os arquivos e recusa rodar no CI;
- `--pib`, para publicar: só com `publicacao: {site: true}` em catalogo/pib.yaml. Também copia para o site o pib.json e o
  pib.parquet (`copiar`).

O HTML usa só tabelas puras e semânticas, sem SVG inline e sem JavaScript:
- a unidade está em cada cabeçalho ou ao lado de cada medida: R$ mil no PIB, no valor adicionado e nos impostos, e R$ no per
  capita. O texto por extenso (bilhões, milhões) só aparece no destaque, com a mesma conta;
- R$ mil sai arredondado para inteiro, meio para longe de zero, que é o número que a tabela 5938 da SIDRA mostra; o per
  capita sai com as duas casas da origem;
- valor nulo sai sempre como "—", nunca como zero, e valor negativo sai com o sinal: os dois são da origem;
- município sem PIB na série inteira tem só o texto que diz isso, sem tabela;
- pib.json que não corresponde a catalogo/pib.yaml, arquivo que falta ou sobra, SHA-256 ou tamanho divergente e valor que não
  é número finito param o build com ErroPib.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from email.utils import parsedate_to_datetime
from html import escape
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import yaml

CATALOGO = Path(__file__).resolve().parent.parent / "catalogo" / "pib.yaml"
LEITOR = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
RESUMO, PARQUET = "pib.json", "pib.parquet"
AUSENTE = "—"
MENOS = "\u2212"            # o sinal de menos, que leitor de tela lê; o hífen, muitas vezes, não
SIDRA = "https://sidra.ibge.gov.br/tabela/5938"
# Como em site.py: o Brasil não tem horário de verão desde 2019.
BRASILIA = timezone(timedelta(hours=-3))

PIB, PER_CAPITA = "pib_mil_reais", "pib_per_capita_reais"
IMPOSTOS, VAB = "impostos_mil_reais", "vab_total_mil_reais"
# Na ordem das tabelas: a coluna do arquivo, o nome na composição e o nome curto na série.
COMPONENTES = (
    ("vab_agropecuaria_mil_reais", "Agropecuária", "Agropecuária"),
    ("vab_industria_mil_reais", "Indústria", "Indústria"),
    ("vab_servicos_mil_reais", "Serviços, exceto administração pública", "Serviços"),
    ("vab_administracao_mil_reais", "Administração pública", "Adm. pública"),
    (VAB, "Valor adicionado bruto total", "Valor adicionado total"),
    (IMPOSTOS, "Impostos, líquidos de subsídios", "Impostos líquidos"),
)
PONTUACAO = str.maketrans(",.", ".,")
# Em R$ mil: quantos fazem um trilhão, um bilhão, um milhão.
ESCALAS = ((1_000_000_000, "trilhão", "trilhões"), (1_000_000, "bilhão", "bilhões"), (1_000, "milhão", "milhões"), (1, "mil", "mil"))
# Com espaço inseparável: num cabeçalho estreito, "R$ mil" quebrado em duas linhas deixaria "R$" sozinho ao lado da medida.
FIXO = "\u00a0"
UNIDADE = {"_mil_reais": f"R${FIXO}mil", "_reais": "R$"}


class ErroPib(RuntimeError):
    """Os arquivos locais do PIB não servem para montar a página."""


@dataclass
class DadosPib:
    """O PIB conferido e indexado por código de município de 7 dígitos (acesso O(1))."""
    anos: list[int]
    ano_detalhe: int                                          # o último com valor adicionado e impostos
    municipios: dict[str, dict[int, dict[str, float | None]]]
    fonte: dict
    conferencia: dict
    coletado_em: str
    arquivos: dict[str, dict]
    resumo_sha256: str                                        # do pib.json que foi conferido
    regras: dict


# ---------------------------------------------------------------------------------------------------------------
# Números, unidades e datas


def unidade(metrica: str) -> str:
    """A unidade que o nome da coluna diz. "_mil_reais" também termina em "_reais": vale o primeiro."""
    return next(u for fim, u in UNIDADE.items() if metrica.endswith(fim))


def _brasileiro(valor: float, casas: int) -> str:
    """Ponto de milhar, vírgula decimal, sinal de menos à frente e meio arredondado para longe de zero."""
    exato = Decimal(repr(valor))
    arredondado = exato.quantize(Decimal(1).scaleb(-casas), ROUND_HALF_UP)
    if exato and not arredondado:
        # Valor pequeno não vira zero: aparece com as três casas da origem.
        arredondado = exato.quantize(Decimal("0.001"), ROUND_HALF_UP)
    texto = f"{abs(arredondado):,}".translate(PONTUACAO)
    return (MENOS if arredondado < 0 else "") + texto


def numero(valor: float | None, metrica: str) -> str:
    """O valor como a tabela o mostra, na unidade de `unidade(metrica)`."""
    if valor is None:
        return AUSENTE
    return _brasileiro(valor, 2 if metrica == PER_CAPITA else 0)


def por_extenso(mil_reais: float) -> str:
    """O mesmo valor na maior escala que couber, com duas casas: R$ 30,96 bilhões para 30.961.718,45 (R$ mil). Abaixo de 2,
    o nome fica no singular: R$ 1,07 trilhão."""
    for divisor, singular, plural in ESCALAS:
        if abs(mil_reais) >= divisor:
            break
    valor = (Decimal(repr(mil_reais)) / divisor).quantize(Decimal("0.01"), ROUND_HALF_UP)
    texto = f"{abs(valor):,}".translate(PONTUACAO)
    return f"{MENOS if valor < 0 else ''}R${FIXO}{texto}{FIXO}{singular if abs(valor) < 2 else plural}"


def _megabytes(n: int) -> str:
    return f"{n / 1e6:.1f}".replace(".", ",") + " MB"


def _faixa(anos: list[int]) -> str:
    return str(anos[0]) if len(anos) == 1 else f"{anos[0]}–{anos[-1]}"


def _lista(itens: list) -> str:
    textos = [str(i) for i in itens]
    return textos[0] if len(textos) == 1 else ", ".join(textos[:-1]) + " e " + textos[-1]


def _iso(valor: object) -> str | None:
    """Data HTTP ou ISO em UTC como AAAA-MM-DDTHH:MM:SSZ, ou None se não for uma data."""
    if not isinstance(valor, str):
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", valor):
        try:
            datetime.strptime(valor, "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            return None
        return valor
    try:
        lida = parsedate_to_datetime(valor)
    except (TypeError, ValueError):
        return None
    lida = lida if lida.tzinfo else lida.replace(tzinfo=timezone.utc)
    return lida.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _dia(iso: str) -> str:
    """Só a data, no horário de Brasília, como no resto do site."""
    lida = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return lida.astimezone(BRASILIA).strftime("%d/%m/%Y")


# ---------------------------------------------------------------------------------------------------------------
# Leitura e validação


def _regras() -> dict:
    try:
        regras = yaml.load(CATALOGO.read_text(encoding="utf-8"), Loader=LEITOR)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as erro:
        raise ErroPib(f"{CATALOGO}: não foi possível ler as regras ({erro})") from None
    if not isinstance(regras, dict):
        raise ErroPib(f"{CATALOGO}: regras inválidas")
    return regras


def _conferir_resumo(resumo: object, regras: dict, onde: Path) -> None:
    """pib.json tem tudo o que a página mostra, e é o que catalogo/pib.yaml diz hoje."""
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroPib(f"{onde}: {mensagem}")

    exigir(isinstance(resumo, dict), "estrutura inválida")
    exigir(resumo.get("publicavel") is True, "os dados do PIB não estão marcados como publicáveis")
    base, coleta = regras["base"], regras["coleta"]
    refazer = "rode de novo `python -m pipeline.pib coletar`"
    esperado = {
        "base": {c: base[c] for c in ("id", "nome", "orgao", "licenca")}, "supressao": base["supressao"],
        "metricas": {m: {c: r[c] for c in ("rotulo", "unidade", "coluna")} for m, r in regras["metricas"].items()},
        "sem_dado": regras["sem_dado"], "quebras": regras["quebras"], "ressalvas": regras["ressalvas"]}
    for campo, valor in esperado.items():
        exigir(campo in resumo, f"falta {campo}")
        exigir(resumo[campo] == valor, f"{campo} diverge de catalogo/pib.yaml: {refazer}")
    exigir(resumo["supressao"].get("aplica") is False and str(resumo["supressao"].get("motivo") or "").strip(), "supressao sem o motivo")

    enderecos = {"fonte": f"{coleta['origem']}{coleta['edicao']}/{coleta['arquivo']}", "conferencia": coleta["contas_regionais"]["url"]}
    for campo, url in enderecos.items():
        item = resumo.get(campo)
        exigir(isinstance(item, dict), f"falta {campo}")
        exigir(item.get("url") == url, f"{campo}.url diverge de catalogo/pib.yaml: {refazer}")
        exigir(type(item.get("bytes")) is int and isinstance(item.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", item["sha256"]),
               f"{campo} sem bytes ou SHA-256")
        exigir(_iso(item.get("last_modified")), f"{campo} sem a data de modificação na origem")
    exigir(isinstance(resumo.get("coletado_em"), str) and _iso(resumo["coletado_em"]), "sem a data da coleta")

    serie = [str(a) for a in range(regras["anos"]["primeiro"], regras["anos"]["ultimo"] + 1)]
    anos = resumo.get("anos")
    exigir(isinstance(anos, dict) and list(anos) == serie, f"anos não são os de catalogo/pib.yaml ({serie[0]} a {serie[-1]})")
    for ano, item in anos.items():
        exigir(isinstance(item, dict) and type(item.get("municipios")) is int and isinstance(item.get("municipios_sem_dado"), list),
               f"ano {ano} sem a cobertura")
    arquivos = resumo.get("arquivos")
    exigir(isinstance(arquivos, dict) and set(arquivos) == {PARQUET}, f"arquivos lista só {PARQUET}")
    meta = arquivos[PARQUET]
    exigir(isinstance(meta, dict) and all(type(meta.get(c)) is int for c in ("linhas", "bytes")) and isinstance(meta.get("sha256"), str),
           f"metadados inválidos para {PARQUET}")


def _ler_parquet(bruto: bytes, resumo: dict, regras: dict, onde: str) -> dict[str, dict[int, dict[str, float | None]]]:
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroPib(f"{onde}: {mensagem}")

    try:
        tabela = pq.read_table(io.BytesIO(bruto))
    except (OSError, pa.ArrowException, ValueError) as erro:
        raise ErroPib(f"{onde}: não foi possível ler ({erro})") from None
    metricas = list(regras["metricas"])
    exigir(tabela.schema.names == ["codigo", "ano", *metricas], f"colunas {tabela.schema.names}, esperadas {['codigo', 'ano', *metricas]}")
    tipo = lambda coluna: tabela.schema.field(coluna).type
    # O código é texto: como número, perderia zeros à esquerda.
    exigir(pa.types.is_string(tipo("codigo")) or pa.types.is_large_string(tipo("codigo")), "a coluna codigo precisa ser texto")
    exigir(pa.types.is_integer(tipo("ano")), "a coluna ano precisa ser inteira")
    for metrica in metricas:
        exigir(pa.types.is_floating(tipo(metrica)), f"a coluna {metrica} precisa ser numérica, com decimais")
    exigir(tabela.num_rows == resumo["arquivos"][PARQUET]["linhas"], f"tem {tabela.num_rows} linhas, e {RESUMO} declara {resumo['arquivos'][PARQUET]['linhas']}")
    sem_dado = {(ano, m) for ano in regras["sem_dado"]["anos"] for m in regras["sem_dado"]["metricas"]}
    municipios: dict[str, dict[int, dict[str, float | None]]] = {}
    por_ano: dict[int, int] = {}
    for linha in tabela.to_pylist():
        codigo, ano = linha.pop("codigo"), linha.pop("ano")
        exigir(isinstance(codigo, str) and re.fullmatch(r"[0-9]{7}", codigo), f"código de município inválido ({codigo!r})")
        exigir(str(ano) in resumo["anos"], f"ano fora da série ({ano})")
        serie = municipios.setdefault(codigo, {})
        exigir(ano not in serie, f"linha repetida de município e ano ({codigo} em {ano})")
        for metrica, valor in linha.items():
            if (ano, metrica) in sem_dado:
                exigir(valor is None, f"{metrica} com valor em {ano}, que catalogo/pib.yaml declara sem dado")
            else:
                exigir(valor is not None, f"{metrica} vazia ({codigo} em {ano})")
                exigir(math.isfinite(valor), f"{metrica} que não é número finito ({codigo} em {ano})")
        serie[ano] = linha
        por_ano[ano] = por_ano.get(ano, 0) + 1
    for ano, item in resumo["anos"].items():
        exigir(por_ano.get(int(ano), 0) == item["municipios"], f"{ano} tem {por_ano.get(int(ano), 0)} municípios, e {RESUMO} declara {item['municipios']}")
        presentes = [c for c in item["municipios_sem_dado"] if int(ano) in municipios.get(c, {})]
        exigir(not presentes, f"{ano} tem linha de {presentes}, que {RESUMO} declara sem dado")
    return municipios


def carregar(pasta: Path) -> DadosPib:
    """Lê e valida os arquivos de `python -m pipeline.pib coletar`, indexando por município (7 dígitos)."""
    pasta, regras = Path(pasta), _regras()
    caminho = pasta / RESUMO
    if not caminho.is_file():
        raise ErroPib(f"{pasta}: falta {RESUMO}; rode antes `python -m pipeline.pib coletar`")
    try:
        lido = caminho.read_bytes()
        resumo = json.loads(lido.decode("utf-8"))
    except (OSError, ValueError) as erro:
        raise ErroPib(f"{caminho}: JSON inválido ({erro})") from None
    _conferir_resumo(resumo, regras, caminho)
    sobra = sorted({p.relative_to(pasta).as_posix() for p in pasta.rglob("*.parquet")} - set(resumo["arquivos"]))
    if sobra:
        raise ErroPib(f"{pasta}: arquivos fora de {RESUMO}: {', '.join(sobra)}")
    if not (pasta / PARQUET).is_file():
        raise ErroPib(f"{pasta}: falta o arquivo declarado {PARQUET}")
    bruto, meta = (pasta / PARQUET).read_bytes(), resumo["arquivos"][PARQUET]
    if len(bruto) != meta["bytes"]:
        raise ErroPib(f"{pasta}: {PARQUET} tem {len(bruto)} bytes, mas {RESUMO} declara {meta['bytes']}")
    if hashlib.sha256(bruto).hexdigest() != meta["sha256"]:
        raise ErroPib(f"{pasta}: SHA-256 de {PARQUET} não confere com {RESUMO}")
    anos = [int(a) for a in resumo["anos"]]
    com_detalhe = [a for a in anos if a not in regras["sem_dado"]["anos"]]
    if not com_detalhe:
        raise ErroPib(f"{caminho}: nenhum ano com valor adicionado e impostos")
    return DadosPib(anos=anos, ano_detalhe=com_detalhe[-1], municipios=_ler_parquet(bruto, resumo, regras, f"{pasta}: {PARQUET}"),
                    fonte=resumo["fonte"], conferencia=resumo["conferencia"], coletado_em=resumo["coletado_em"], arquivos=resumo["arquivos"],
                    resumo_sha256=hashlib.sha256(lido).hexdigest(), regras=regras)


def copiar(pasta: Path, destino: Path, dados: DadosPib) -> list[str]:
    """Copia para `destino` o pib.json e o pib.parquet, e nenhum outro arquivo de `pasta`. `dados` é o que `carregar` leu
    dela: os dois precisam ser os mesmos que foram conferidos e desenhados."""
    pasta, destino = Path(pasta), Path(destino)
    if destino.exists():
        raise ErroPib(f"{destino}: já existe no site e misturaria duas versões")
    lidos = {RESUMO: (pasta / RESUMO).read_bytes()} | {nome: (pasta / nome).read_bytes() for nome in dados.arquivos}
    if hashlib.sha256(lidos[RESUMO]).hexdigest() != dados.resumo_sha256:
        raise ErroPib(f"{pasta / RESUMO}: mudou depois de conferido")
    for nome, meta in dados.arquivos.items():
        if len(lidos[nome]) != meta["bytes"] or hashlib.sha256(lidos[nome]).hexdigest() != meta["sha256"]:
            raise ErroPib(f"{pasta / nome}: mudou depois de conferido")
    destino.mkdir(parents=True)
    for nome, bruto in lidos.items():
        (destino / nome).write_bytes(bruto)
    return sorted(lidos)


# ---------------------------------------------------------------------------------------------------------------
# Seção da página


def _th(texto: str, classe: str = "") -> str:
    return f'<th scope="col"{classe}>{escape(texto, quote=True)}</th>'


def _tabela(cabecalho: list[str], linhas: list[str]) -> str:
    return (f'<div class="rolagem"><table class="tabela"><thead><tr>{"".join(cabecalho)}</tr></thead>'
            f'<tbody>{"".join(linhas)}</tbody></table></div>')


def _destaque(linha: dict[str, float | None], ano: int) -> str:
    medidas = ((PIB, "PIB a preços correntes"), (PER_CAPITA, "PIB per capita"))
    tabela = _tabela([_th("Medida"), _th("Unidade", ' class="situacao"'), _th(str(ano))], [
        f'<tr><th scope="row">{rotulo}</th><td class="situacao">{unidade(m)}</td><td>{numero(linha[m], m)}</td></tr>' for m, rotulo in medidas])
    return f"<h3>PIB em {ano}</h3>\n{tabela}\n<p>O PIB de {ano} é de cerca de {por_extenso(linha[PIB])}.</p>"


def _composicao(linha: dict[str, float | None], ano: int, dados: DadosPib) -> str:
    linhas = [f'<tr><th scope="row">{rotulo}</th><td>{numero(linha[m], m)}</td></tr>' for m, rotulo, _ in COMPONENTES]
    linhas.append(f'<tr><th scope="row">PIB (valor adicionado mais impostos)</th><td>{numero(linha[PIB], PIB)}</td></tr>')
    motivo = escape(dados.regras["sem_dado"]["motivo"], quote=True)
    return (f"<h3>Composição do PIB em {ano}</h3>\n{_tabela([_th('Componente'), _th(f'{ano} ({unidade(PIB)})')], linhas)}\n"
            f'<p class="nota">{ano} é o último ano com a composição. {motivo}</p>')


def _serie(serie: dict[int, dict[str, float | None]]) -> str:
    anos = sorted(serie, reverse=True)
    colunas = [(PIB, "PIB"), (PER_CAPITA, "PIB per capita"), *((m, curto) for m, _, curto in COMPONENTES)]
    linhas = [f'<tr><th scope="row">{ano}</th>' + "".join(f"<td>{numero(serie[ano][m], m)}</td>" for m, _ in colunas) + "</tr>" for ano in anos]
    partes = [_tabela([_th("Ano"), *(_th(f"{rotulo} ({unidade(m)})") for m, rotulo in colunas)], linhas)]
    if any(v is None for linha in serie.values() for v in linha.values()):
        partes.append(f"<p>Traço ({AUSENTE}) é valor que o IBGE não divulgou, nunca zero.</p>")
    corpo = "\n".join(partes)
    return f'<details class="detalhe"><summary>Série completa do PIB ({_faixa(anos[::-1])})</summary>\n{corpo}\n</details>'


def _anos_que_faltam(nome: str, serie: dict, anos: list[int]) -> str:
    """A nota do município que não está na série inteira. Vazia quando não falta ano nenhum."""
    faltam = [a for a in anos if a not in serie]
    if not faltam:
        return ""
    primeiro = min(serie)
    if faltam == [a for a in anos if a < primeiro]:
        quando = f"em {faltam[0]}" if len(faltam) == 1 else f"de {faltam[0]} a {faltam[-1]}"
        texto = f"O PIB de {nome} aparece na série do IBGE a partir de {primeiro}. Não há valor {quando}, e a ausência não é zero."
    else:
        texto = f"A série do IBGE não traz o PIB de {nome} em {_lista(faltam)}. A ausência não é zero."
    return f'<p class="nota">{texto}</p>'


def secao(municipio: dict, dados: DadosPib) -> str:
    """Seção do PIB da página de município: o último ano, a composição do último ano que a tem e a série recolhida."""
    nome, serie = escape(municipio["nome"], quote=True), dados.municipios.get(municipio["codigo"])
    abre = '<section class="pib" aria-labelledby="pib">\n<h2 id="pib">PIB municipal</h2>\n'
    if not serie:
        return (f'{abre}<p class="nota">O IBGE não traz o PIB de {nome} na série de {dados.anos[0]} a {dados.anos[-1]}. '
                "A ausência não é zero.</p>\n</section>")
    partes = [f"<p>Produto Interno Bruto de {nome}, a preços correntes, sem correção pela inflação. O PIB, o valor adicionado e os "
              "impostos estão em milhares de reais (R$ mil), e o PIB per capita, em reais (R$).</p>",
              _anos_que_faltam(nome, serie, dados.anos)]
    if (ultimo := dados.anos[-1]) in serie:
        partes.append(_destaque(serie[ultimo], ultimo))
    if dados.ano_detalhe in serie:
        partes.append(_composicao(serie[dados.ano_detalhe], dados.ano_detalhe, dados))
    partes.append(_serie(serie))
    if any(v is not None and v < 0 for linha in serie.values() for v in linha.values()):
        partes.append('<p class="nota">Os valores negativos são os que o IBGE publicou, e não erro de leitura.</p>')
    quebras = sorted(q["a_partir_de"] for q in dados.regras["quebras"] if q["metrica"] == PER_CAPITA and q["a_partir_de"] > min(serie))
    if quebras:
        quando = f"de {_lista(quebras)}: {'nesse ano' if len(quebras) == 1 else 'nesses anos'}"
        partes.append(f'<p class="nota">Não compare o PIB per capita de antes e de depois {quando}, muda a população usada na conta. '
                      "O motivo de cada mudança está em Fonte e método.</p>")
    return abre + "\n".join(p for p in partes if p) + "\n</section>"


# ---------------------------------------------------------------------------------------------------------------
# Fonte e método


def ultima_alteracao(dados: DadosPib) -> str | None:
    """Data ISO (UTC) da modificação mais recente na origem entre as fontes do PIB."""
    datas = [iso for item in (dados.fonte, dados.conferencia) if (iso := _iso(item.get("last_modified")))]
    return max(datas) if datas else None


def _arquivo_de_origem(rotulo: str, item: dict) -> str:
    url = escape(item["url"], quote=True)
    return (f'<li>{escape(rotulo, quote=True)}: <a href="{url}">{escape(item["url"].rsplit("/", 1)[-1], quote=True)}</a>, {_megabytes(item["bytes"])}. '
            f'SHA-256 <code class="hash">{escape(item["sha256"], quote=True)}</code></li>')


def fonte(dados: DadosPib, coleta: dict | None = None) -> str:
    """Bloco do PIB no painel Fonte e método. `coleta` é a do IBGE, das outras seções: a data mostrada aqui é a de pib.json,
    a da coleta do próprio PIB, que não é a mesma."""
    base = dados.regras["base"]
    modificado = ultima_alteracao(dados)
    na_origem = f"modificadas na origem até {_dia(modificado)}, " if modificado else ""
    lista = lambda itens: "<ul>" + "".join(f"<li>{escape(i, quote=True)}</li>" for i in itens) + "</ul>"
    quebras = sorted(dados.regras["quebras"], key=lambda q: q["a_partir_de"])
    edicao = dados.regras["coleta"]["edicao"].replace("_", "–")
    return f"""<section class="fonte__bloco" aria-labelledby="f-pib">
<h3 id="f-pib">PIB dos Municípios (IBGE)</h3>
<dl class="ficha">
<dt>Órgão e pesquisa</dt><dd>{escape(base['nome'], quote=True)}. {escape(base['orgao'], quote=True)}.</dd>
<dt>Período de referência</dt><dd>{_faixa(dados.anos)}</dd>
<dt>Unidades</dt><dd>PIB, valor adicionado e impostos em R$ mil, arredondados para inteiros, como na <a href="{SIDRA}">tabela 5938 da SIDRA</a>: por isso as parcelas podem diferir do total em 1 ou 2. PIB per capita em R$, com centavos.</dd>
<dt>Coleta</dt><dd>Planilhas do IBGE {na_origem}coletadas em {_dia(_iso(dados.coletado_em))}.</dd>
<dt>Supressão</dt><dd>Não se aplica. {escape(base['supressao']['motivo'], quote=True)}</dd>
<dt>Arquivos de origem</dt><dd><ul>{_arquivo_de_origem(f"PIB dos Municípios, edição {edicao}", dados.fonte)}{_arquivo_de_origem("Contas Regionais, só para conferir a soma dos municípios de cada UF", dados.conferencia)}</ul></dd>
<dt>Quebras metodológicas</dt><dd>{lista(f"{q['a_partir_de']}, per capita: {q['ressalva']}" for q in quebras)}</dd>
<dt>Ressalvas</dt><dd>{lista(dados.regras['ressalvas'])}</dd>
</dl>
</section>"""
