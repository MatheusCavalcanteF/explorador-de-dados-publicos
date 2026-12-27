"""Óbitos e nascidos vivos na página de município, com os arquivos já conferidos de `python -m pipeline.sim_sinasc coletar`. Entram no
site com `--sim-sinasc-local`, num build local que não muda o catálogo, não publica os arquivos e recusa rodar no CI, ou com
`--sim-sinasc`, que publica as páginas e os três arquivos, e só quando catalogo/sim_sinasc.yaml mandar (site.py).

O HTML usa só tabelas puras e semânticas, sem SVG inline e sem JavaScript:
- o município é o de residência, e a seção diz isso antes de qualquer número: não é onde fica o hospital;
- o último ano fechado vem aberto, e a série, recolhida em <details>. O ano preliminar não aparece com número, só em Fonte e método;
- valor nulo sai sempre como "oculto", igual para todos, sem motivo nem intervalo: dizer que uma célula é pequena, ou que só protege
  outra, ajudaria a descobrir as duas. Zero sai como zero;
- município sem linha num ano sai como "sem dado", nunca como zero nem como oculto: a origem ainda não usava o código dele;
- sim_sinasc.json que não corresponde a catalogo/sim_sinasc.yaml, arquivo que falta ou sobra, SHA-256 ou tamanho divergente, contagem
  de 1 a k-1 à vista, valor negativo e total do país que não fecha param o build com ErroSimSinasc. Nenhuma dessas mensagens diz o
  valor nem o município da célula.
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

CATALOGO = Path(__file__).resolve().parent.parent / "catalogo" / "sim_sinasc.yaml"
LEITOR = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
RESUMO = "sim_sinasc.json"
# Como em site.py: o Brasil não tem horário de verão desde 2019.
BRASILIA = timezone(timedelta(hours=-3))
OPENDATASUS = "https://dadosabertos.saude.gov.br/dataset/"
TABNET = "http://tabnet.datasus.gov.br/cgi/deftohtm.exe?"
LICENCAS = {"cc-by": ("Creative Commons Atribuição (CC BY)", "http://www.opendefinition.org/licenses/cc-by")}
OBITOS, NASCIDOS = "obitos", "nascidos_vivos"
# O nome curto da coluna, a página do conjunto no OpenDataSUS e o formulário do TabNet de cada tabela.
TABELAS = {OBITOS: ("Óbitos", "sim", "sim/cnv/obt10br.def"),
           NASCIDOS: ("Nascidos vivos", "sistema-de-informacao-sobre-nascidos-vivos-sinasc", "sinasc/cnv/nvbr.def")}
ZERO_NOS_DOIS = {"intervalos": 0, "programacao_linear": 0}


class ErroSimSinasc(RuntimeError):
    """Os arquivos locais de óbitos e nascidos vivos não servem para montar a página."""


@dataclass
class DadosSimSinasc:
    """As duas tabelas conferidas e indexadas por código de município de 7 dígitos (acesso O(1))."""
    anos: list[int]                                                  # os fechados, do mais antigo para o mais novo
    valores: dict[str, dict[str, dict[int, int | None]]]             # {tabela: {código: {ano: valor, ou None se oculto}}}
    fontes: dict[str, dict[str, dict]]
    coletas: dict[str, set[int]]                                     # {dia em que os arquivos foram baixados: anos}, do mais antigo para o mais novo
    regras: dict
    arquivos: dict[str, dict]                                        # {Parquet: {linhas, bytes, sha256}}, de sim_sinasc.json
    resumo_sha256: str                                               # do próprio sim_sinasc.json


# ---------------------------------------------------------------------------------------------------------------
# Números e datas


def numero(valor: int) -> str:
    return f"{valor:,}".replace(",", ".")


def _megabytes(n: int) -> str:
    return f"{n / 1e6:.1f}".replace(".", ",") + " MB"


def _dia_iso(instante: object) -> str | None:
    """O dia de um instante em UTC, no horário de Brasília, como DD/MM/AAAA, ou None se não for um."""
    try:
        return datetime.strptime(instante, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(BRASILIA).strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return None


def _dia_http(last_modified: object) -> str | None:
    """O dia de um Last-Modified, no horário de Brasília, como DD/MM/AAAA, ou None se não for uma data."""
    try:
        lido = parsedate_to_datetime(last_modified)
        return (lido if lido.tzinfo else lido.replace(tzinfo=timezone.utc)).astimezone(BRASILIA).strftime("%d/%m/%Y")
    except (TypeError, ValueError, OverflowError):
        return None


def _faixas(anos: list[int]) -> str:
    """[2016, 2017, 2018, 2020] é "de 2016 a 2018 e em 2020"."""
    grupos: list[list[int]] = []
    for ano in anos:
        if grupos and ano == grupos[-1][-1] + 1:
            grupos[-1].append(ano)
        else:
            grupos.append([ano])
    partes = [f"em {g[0]}" if len(g) == 1 else f"de {g[0]} a {g[-1]}" for g in grupos]
    return partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " e " + partes[-1]


# ---------------------------------------------------------------------------------------------------------------
# Leitura e validação


def _regras() -> dict:
    try:
        regras = yaml.load(CATALOGO.read_text(encoding="utf-8"), Loader=LEITOR)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as erro:
        raise ErroSimSinasc(f"{CATALOGO}: não foi possível ler as regras ({erro})") from None
    if not isinstance(regras, dict):
        raise ErroSimSinasc(f"{CATALOGO}: regras inválidas")
    return regras


def _exigencia(onde: str):
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroSimSinasc(f"{onde}: {mensagem}")
    return exigir


def _coletado_em(item: dict, resumo: dict) -> object:
    """Quando os arquivos de um ano foram baixados. Na versão publicada antes de cada ano guardar a data, vale a do resumo."""
    return item.get("coletado_em", resumo["coletado_em"])


def _conferir_resumo(resumo: object, regras: dict, onde: Path) -> None:
    """sim_sinasc.json tem tudo o que a página mostra, e é o que catalogo/sim_sinasc.yaml diz hoje."""
    exigir = _exigencia(str(onde))
    exigir(isinstance(resumo, dict), "estrutura inválida")
    base, sup = regras["base"], regras["supressao"]
    esperado = {
        "base": {c: base[c] for c in ("id", "nome", "orgao", "licenca")}, "ressalvas": regras["ressalvas"],
        "supressao": {c: sup[c] for c in ("aplica", "k", "regra", "motores", "margens_supostas_conhecidas", "criterio_publicacao")},
        "tabelas": {nome: {c: t[c] for c in ("sistema", "arquivo", "chave", "rotulo", "unidade", "municipios_novos") if c in t} for nome, t in regras["tabelas"].items()}}
    for campo, valor in esperado.items():
        exigir(campo in resumo, f"falta {campo}")
        exigir(resumo[campo] == valor, f"{campo} diverge de catalogo/sim_sinasc.yaml: rode de novo `python -m pipeline.sim_sinasc coletar`")
    exigir(sup["aplica"] is True and sup["motores"] == list(ZERO_NOS_DOIS), "publicado sem supressão ou sem os dois motores")
    exigir(_dia_iso(resumo.get("coletado_em")), "sem a data da coleta")
    anos, fontes, preliminares = (resumo.get(c) for c in ("anos", "fontes", "preliminares"))
    for campo, valor in (("anos", anos), ("fontes", fontes), ("preliminares", preliminares)):
        exigir(isinstance(valor, dict) and set(valor) == set(regras["tabelas"]) and all(isinstance(v, dict) for v in valor.values()), f"{campo} sem uma das tabelas")
    for nome, t in regras["tabelas"].items():
        fechados = {str(a) for a in t["fechados"]}
        exigir(set(anos[nome]) == fechados, f"{nome}: os anos não são os fechados de catalogo/sim_sinasc.yaml")
        exigir(set(preliminares[nome]) == {str(a) for a in t["preliminares"]}
               and all(isinstance(p, dict) and p.get("situacao") == "preliminar" and p.get("na_tabela") is False for p in preliminares[nome].values()),
               f"{nome}: ano preliminar sem a marca, ou fora do catálogo")
        exigir(set(fontes[nome]) == fechados | set(preliminares[nome]), f"{nome}: fontes de outros anos")
        for ano, item in anos[nome].items():
            aqui, fixado = f"{nome} de {ano}", t["fechados"][int(ano)]
            exigir(isinstance(item, dict) and item.get("situacao") == "fechado" and item.get("ataque_ao_arquivo_pronto") == ZERO_NOS_DOIS, f"{aqui}: não passou no teste de dedução")
            exigir((item.get("brasil"), item.get("residencia_ignorada")) == (fixado["registros"], fixado["residencia_ignorada"]), f"{aqui}: o total do país não é o do catálogo")
            exigir(type(item.get("municipios")) is int and isinstance(item.get("supressao"), dict) and type(item["supressao"].get("celulas_ocultas")) is int, f"{aqui}: sem a cobertura")
            exigir(_dia_iso(_coletado_em(item, resumo)), f"{aqui}: sem a data da coleta")
        for ano, item in fontes[nome].items():
            aqui = f"fontes de {nome}, {ano}"
            # O endereço do ano congelado é o de quando ele foi baixado, e o do catálogo pode ter mudado para os seguintes. A página diz quais
            # vieram do FTP.
            exigir(isinstance(item, dict) and str(item.get("url")).startswith("ftp://" if int(ano) in (t.get("do_ftp") or {}) else "https://"),
                   f"{aqui}: o endereço diverge de catalogo/sim_sinasc.yaml")
            exigir(type(item.get("bytes")) is int and item["bytes"] > 0 and isinstance(item.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", item["sha256"]),
                   f"{aqui}: sem bytes ou SHA-256")
            exigir(_dia_http(item.get("last_modified")), f"{aqui}: sem a data de modificação na origem")
    arquivos = resumo.get("arquivos")
    exigir(isinstance(arquivos, dict) and set(arquivos) == {t["arquivo"] for t in regras["tabelas"].values()}, "arquivos não são os dois do catálogo")
    for nome, meta in arquivos.items():
        exigir(isinstance(meta, dict) and all(type(meta.get(c)) is int for c in ("linhas", "bytes")) and isinstance(meta.get("sha256"), str), f"metadados inválidos para {nome}")


def _ler_parquet(bruto: bytes, nome: str, linhas: int, k: int, onde: str) -> list[tuple[str, int, int | None]]:
    exigir = _exigencia(onde)
    try:
        tabela = pq.read_table(io.BytesIO(bruto))
    except (pa.ArrowException, OSError) as erro:
        raise ErroSimSinasc(f"{onde}: não foi possível ler ({type(erro).__name__})") from None
    # Coluna a mais também para: é por ela que algo de um registro chegaria aqui.
    exigir(tabela.schema.names == ["codigo", "ano", nome], f"colunas {tabela.schema.names}, e não {['codigo', 'ano', nome]}")
    exigir([str(t) for t in tabela.schema.types] == ["string", "int16", "int32"], f"tipos {[str(t) for t in tabela.schema.types]}, e não string, int16 e int32")
    exigir(tabela.num_rows == linhas, f"{tabela.num_rows} linhas, mas {RESUMO} declara {linhas}")
    codigos, anos, valores = (tabela[c].to_pylist() for c in tabela.schema.names)
    exigir(None not in anos and all(isinstance(c, str) and re.fullmatch(r"[0-9]{7}", c) for c in set(codigos)), "município fora de 7 dígitos, ou ano vazio")
    exigir(not any(v is not None and v < 0 for v in valores), "valor negativo")
    exigir(not any(v is not None and 1 <= v < k for v in valores), f"contagem de 1 a {k - 1} à vista: ela deveria estar oculta")
    return list(zip(codigos, anos, valores))


def _indexar(linhas: list[tuple[str, int, int | None]], resumo: dict, tabela: dict, onde: str) -> dict[str, dict[int, int | None]]:
    """{código: {ano: valor}}, depois de conferir a cobertura e o total de cada ano com o resumo."""
    exigir, saida, por_ano = _exigencia(onde), {}, {int(a): [] for a in resumo}
    for codigo, ano, valor in linhas:
        exigir(ano in por_ano, f"linha de {ano}, que não é ano fechado do catálogo")
        exigir(ano not in saida.setdefault(codigo, {}), "linha repetida")
        saida[codigo][ano] = valor
        por_ano[ano].append(valor)
    for ano, valores in por_ano.items():
        item = resumo[str(ano)]
        ocultas, vista, em_municipios = valores.count(None), sum(v or 0 for v in valores), item["brasil"] - item["residencia_ignorada"]
        exigir(len(valores) == item["municipios"] and ocultas == item["supressao"]["celulas_ocultas"], f"{ano}: municípios ou células ocultas diferentes dos de {RESUMO}")
        # Cada oculta tem ao menos uma pessoa. Uma só, ou duas que somem 2, sairiam por subtração.
        exigir(em_municipios == vista if not ocultas else ocultas > 1 and em_municipios - vista > ocultas, f"{ano}: a soma dos municípios não fecha com o total do país")
    for codigo, primeiro in (tabela.get("municipios_novos") or {}).items():
        exigir(not [a for a in saida.get(codigo, {}) if a < primeiro], f"município novo com linha antes de {primeiro}")
    return saida


def carregar(pasta: Path) -> DadosSimSinasc:
    """Lê e valida os arquivos de `python -m pipeline.sim_sinasc coletar`, indexando por município (7 dígitos)."""
    pasta, regras = Path(pasta), _regras()
    caminho, tabelas = pasta / RESUMO, regras["tabelas"]
    if not caminho.is_file():
        raise ErroSimSinasc(f"{pasta}: falta {RESUMO}; rode antes `python -m pipeline.sim_sinasc coletar`")
    try:
        bruto_do_resumo = caminho.read_bytes()
        resumo = json.loads(bruto_do_resumo.decode("utf-8"))
    except (OSError, ValueError) as erro:
        raise ErroSimSinasc(f"{caminho}: JSON inválido ({erro})") from None
    _conferir_resumo(resumo, regras, caminho)
    sobra = sorted({p.relative_to(pasta).as_posix() for p in pasta.rglob("*.parquet")} - set(resumo["arquivos"]))
    if sobra:
        raise ErroSimSinasc(f"{pasta}: arquivos fora de {RESUMO}: {', '.join(sobra)}")
    valores = {}
    for nome, tabela in tabelas.items():
        arquivo, meta = tabela["arquivo"], resumo["arquivos"][tabela["arquivo"]]
        if not (pasta / arquivo).is_file():
            raise ErroSimSinasc(f"{pasta}: falta o arquivo declarado {arquivo}")
        bruto = (pasta / arquivo).read_bytes()
        if len(bruto) != meta["bytes"]:
            raise ErroSimSinasc(f"{pasta}: {arquivo} tem {len(bruto)} bytes, mas {RESUMO} declara {meta['bytes']}")
        if hashlib.sha256(bruto).hexdigest() != meta["sha256"]:
            raise ErroSimSinasc(f"{pasta}: SHA-256 de {arquivo} não confere com {RESUMO}")
        onde = f"{pasta}: {arquivo}"
        valores[nome] = _indexar(_ler_parquet(bruto, nome, meta["linhas"], regras["supressao"]["k"], onde), resumo["anos"][nome], tabela, onde)
    anos = sorted({int(a) for nome in tabelas for a in resumo["anos"][nome]})
    if any({int(a) for a in resumo["anos"][nome]} != set(anos) for nome in tabelas):
        raise ErroSimSinasc(f"{caminho}: as duas tabelas têm anos fechados diferentes")
    coletas: dict[str, set[int]] = {}
    for instante, ano in sorted((_coletado_em(item, resumo), int(a)) for nome in tabelas for a, item in resumo["anos"][nome].items()):
        coletas.setdefault(_dia_iso(instante), set()).add(ano)
    return DadosSimSinasc(anos=anos, valores=valores, fontes=resumo["fontes"], coletas=coletas, regras=regras,
                          arquivos=resumo["arquivos"], resumo_sha256=hashlib.sha256(bruto_do_resumo).hexdigest())


def copiar(pasta: Path, destino: Path, dados: DadosSimSinasc) -> list[str]:
    """Copia para `destino` o sim_sinasc.json e os dois Parquets, e nenhum outro arquivo de `pasta`. `dados` é o que `carregar` leu dela:
    cada um é lido uma vez, conferido com o que foi desenhado, e é essa leitura que vai para o site."""
    pasta, destino = Path(pasta), Path(destino)
    if destino.exists():
        raise ErroSimSinasc(f"{destino}: já existe no site e misturaria duas versões")
    lidos = {nome: (pasta / nome).read_bytes() for nome in (RESUMO, *dados.arquivos)}
    if hashlib.sha256(lidos[RESUMO]).hexdigest() != dados.resumo_sha256:
        raise ErroSimSinasc(f"{pasta / RESUMO}: mudou depois de conferido")
    for nome, meta in dados.arquivos.items():
        if len(lidos[nome]) != meta["bytes"] or hashlib.sha256(lidos[nome]).hexdigest() != meta["sha256"]:
            raise ErroSimSinasc(f"{pasta / nome}: mudou depois de conferido")
    destino.mkdir(parents=True)
    for nome, bruto in lidos.items():
        (destino / nome).write_bytes(bruto)
    return sorted(lidos)


# ---------------------------------------------------------------------------------------------------------------
# A seção


def _td(serie: dict[int, int | None], ano: int) -> str:
    """Um valor, "oculto" ou "sem dado". Todo oculto é igual a todo outro: nada aqui sabe por que ele foi escondido."""
    if ano not in serie:
        return '<td class="situacao">sem dado</td>'
    return '<td class="oculto">oculto</td>' if serie[ano] is None else f"<td>{numero(serie[ano])}</td>"


def _tabela(cabecalho: list[str], linhas: list[str]) -> str:
    ths = "".join(f'<th scope="col">{c}</th>' for c in cabecalho)
    return f'<div class="tabela"><table><thead><tr>{ths}</tr></thead><tbody>\n' + "\n".join(linhas) + "\n</tbody></table></div>"


def _sem_dado(series: dict[str, dict[int, int | None]], anos: list[int], nome: str) -> str:
    """A nota do município que a origem não separava em algum ano. Vazia quando não falta nada."""
    faltam = {t: [a for a in anos if a not in s] for t, s in series.items()}
    if not any(faltam.values()):
        return ""
    # As mesmas faltas nas duas tabelas viram uma frase só.
    frases = ([f"óbitos e nascidos vivos {_faixas(faltam[OBITOS])}"] if faltam[OBITOS] == faltam[NASCIDOS]
              else [f"{TABELAS[t][0].lower()} {_faixas(f)}" for t, f in faltam.items() if f])
    return f'<p class="nota">Sem dado de {nome}: {"; ".join(frases)}. A ausência não é zero: a origem não traz o código deste município nesses anos.</p>'


def secao(municipio: dict, dados: DadosSimSinasc) -> str:
    """Seção de óbitos e nascidos vivos da página de município: o último ano fechado e a série recolhida."""
    nome, ultimo = escape(municipio["nome"], quote=True), dados.anos[-1]
    series = {t: dados.valores[t].get(municipio["codigo"], {}) for t in TABELAS}
    partes = ['<section class="sim-sinasc" aria-labelledby="sim-sinasc">\n<h2 id="sim-sinasc">Óbitos e nascidos vivos</h2>',
              f"<p>Óbitos de quem morava em {nome} e nascidos vivos de mães que moram lá. Conta o município de residência, e não o do hospital, do óbito ou do "
              "parto.</p>"]
    if any(ultimo in s for s in series.values()):
        rotulos = {t: escape(dados.regras["tabelas"][t]["rotulo"], quote=True) for t in TABELAS}
        partes += [f"<h3>Em {ultimo}, o último ano fechado</h3>", _tabela(["Quantidade", str(ultimo)], [f'<tr><th scope="row">{rotulos[t]}</th>{_td(s, ultimo)}</tr>' for t, s in series.items()])]
    com_linha = [a for a in dados.anos if any(a in s for s in series.values())]
    # Os anos em que a origem não separava o município não viram linhas de "sem dado": a nota diz quais são.
    if len(com_linha) > 1:
        linhas = [f'<tr><th scope="row">{a}</th>' + "".join(_td(s, a) for s in series.values()) + "</tr>" for a in reversed(com_linha)]
        partes.append(f'<details class="detalhe"><summary>Ano a ano, {_faixas(com_linha)}</summary>\n{_tabela(["Ano", *(r for r, *_ in TABELAS.values())], linhas)}\n</details>')
    if any(v is None for s in series.values() for v in s.values()):
        k = dados.regras["supressao"]["k"]
        partes.append(f"<p>Oculto não é zero. Contagem de 1 a {k - 1} não é publicada, e outras são ocultadas junto para que ela não saia por subtração. A página não diz "
                      "qual é o caso.</p>")
    partes.append(_sem_dado(series, dados.anos, nome))
    return "\n".join(p for p in partes if p) + "\n</section>"


# ---------------------------------------------------------------------------------------------------------------
# Fonte e método


def ultima_alteracao(dados: DadosSimSinasc) -> str:
    """Data ISO (UTC) da modificação mais recente na origem entre os anos que a página mostra. O preliminar, que muda a cada prévia, não
    conta: nenhum número dele aparece."""
    datas = [parsedate_to_datetime(dados.fontes[nome][str(ano)]["last_modified"]) for nome in TABELAS for ano in dados.anos]
    return max((d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc) for d in datas).strftime("%Y-%m-%dT%H:%M:%SZ")


def _origem(nome: str, dados: DadosSimSinasc) -> str:
    """O arquivo de cada ano da tabela, com o tamanho e a data dele. Sem link: cada um tem um registro por pessoa, e a página do conjunto
    está em Acesso."""
    itens = [f'{ano} ({_megabytes(dados.fontes[nome][str(ano)]["bytes"])}, {_dia_http(dados.fontes[nome][str(ano)]["last_modified"])})' for ano in dados.anos]
    return f"<li>{TABELAS[nome][0]}: {', '.join(itens)}.</li>"


def fonte(dados: DadosSimSinasc, coleta: dict | None = None) -> str:
    """Bloco dos óbitos e nascidos vivos no painel Fonte e método. `coleta` é a do IBGE, das outras seções: as datas mostradas aqui são as de
    sim_sinasc.json, ano a ano, porque o ano publicado fica como está."""
    regras, base, sup = dados.regras, dados.regras["base"], dados.regras["supressao"]
    licenca, endereco = LICENCAS[base["licenca"]["id"]]
    coletas = "; ".join(f"em {dia} ({_faixas(sorted(anos)).replace('em ', 'de ')})" for dia, anos in dados.coletas.items())
    conjuntos = " e ".join(f'<a href="{OPENDATASUS}{c}">{r.lower()}</a>' for r, c, _ in TABELAS.values())
    tabnet = " e ".join(f'<a href="{TABNET}{f}">{r.lower()}</a>' for r, _, f in TABELAS.values())
    preliminares = sorted({a for t in regras["tabelas"].values() for a in t["preliminares"]})
    do_ftp = "".join(f" {TABELAS[n][0]} de {ano}, do FTP do DATASUS: {escape(motivo, quote=True)}" for n, t in regras["tabelas"].items() for ano, motivo in (t.get("do_ftp") or {}).items())
    return f"""<section class="fonte__bloco" aria-labelledby="f-sim-sinasc">
<h3 id="f-sim-sinasc">Óbitos e nascidos vivos (SIM e SINASC)</h3>
<dl class="ficha">
<dt>Órgão e pesquisa</dt><dd>{escape(base['orgao'], quote=True)}. {escape(base['nome'], quote=True)}.</dd>
<dt>Acesso</dt><dd>No OpenDataSUS, {conjuntos}. Para conferir no TabNet, escolha a linha Município e o conteúdo por residência: {tabnet}.</dd>
<dt>Período de referência</dt><dd>Anos que o DATASUS dá como definitivos, {_faixas(dados.anos)}. O dado preliminar, {_faixas(preliminares)}, está incompleto e não entra.</dd>
<dt>Coleta</dt><dd>Arquivos baixados {coletas}. O ano já publicado não é mais atualizado aqui, e o TabNet pode mostrar outro número.</dd>
<dt>Arquivos de origem</dt><dd><ul>{''.join(_origem(n, dados) for n in TABELAS)}</ul>{do_ftp}</dd>
<dt>Licença</dt><dd><a href="{endereco}">{licenca}</a>, sem a versão, como declara o OpenDataSUS. Atribuição: {escape(base['licenca']['atribuicao'], quote=True)}.</dd>
<dt>Privacidade</dt><dd>Contagem de 1 a {sup['k'] - 1} não é publicada, e outras são ocultadas junto para que nenhuma conta com os totais da UF e do Brasil a devolva. Dois motores de dedução, um por intervalos e outro por programação linear, atacam o resultado, e nada é gravado se um deles descobre alguma coisa. Toda célula oculta aparece do mesmo jeito, sem dizer por que foi ocultada nem quanto pode valer. Zero aparece como zero.</dd>
<dt>Ressalvas</dt><dd><ul>{''.join(f"<li>{escape(r, quote=True)}</li>" for r in regras['ressalvas'])}</ul></dd>
</dl>
</section>"""
