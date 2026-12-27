"""Finanças públicas na página de município, com os arquivos já conferidos de `python -m pipeline.siconfi coletar`. Entram no site de duas
formas: `--siconfi` publica a seção e os oito arquivos (`copiar`), e só se catalogo/siconfi.yaml mandar; `--siconfi-local` é um build local que
não muda o catálogo, não publica os arquivos e recusa rodar no CI.

O HTML usa só tabelas puras e semânticas, sem SVG inline e sem JavaScript:
- antes de qualquer número, a seção diz que são valores declarados pela prefeitura, correntes e sem correção pela inflação;
- a seção inteira é de um ano só, o último com dado do município. Se não é o último da coleta, um aviso diz qual falta e por quê;
- todo valor sai com os centavos, como a declaração o traz. Negativo e receita zerada pelas próprias deduções também, com um aviso;
- empenhada, liquidada e paga são colunas da mesma despesa, e nenhum número junta duas;
- conta em zero vira nome numa frase, e não linha. Município, ano ou tabela sem dado sai com o motivo, e nunca como zero;
- siconfi.json que não corresponde a catalogo/siconfi.yaml, arquivo que falta ou sobra, licença ausente, SHA-256 ou tamanho divergente,
  soma que não fecha e situação que contradiz os valores param o build com ErroSiconfi.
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
from html import escape
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import yaml

CATALOGO = Path(__file__).resolve().parent.parent / "catalogo" / "siconfi.yaml"
LEITOR = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
RESUMO, LICENCA = "siconfi.json", "licenca.txt"
# Como em site.py: o Brasil não tem horário de verão desde 2019.
BRASILIA = timezone(timedelta(hours=-3))
MENOS = "−"
RECEITAS, DESPESAS, FUNCOES = "receitas", "despesas", "funcoes"
COM_DADO, SEM_DECLARACAO, ENTREGUE_SEM_DADO, SEM_ANEXO, SEM_PREFEITURA, ANTES_DE_EXISTIR = (
    "com_dado", "sem_declaracao", "entregue_e_ausente_na_api", "declaracao_sem_o_anexo", "sem_prefeitura", "antes_de_existir")
SITUACOES = {COM_DADO, SEM_DECLARACAO, ENTREGUE_SEM_DADO, SEM_ANEXO, SEM_PREFEITURA, ANTES_DE_EXISTIR}
PRINCIPAIS = 5                                                       # quantas funções ficam à vista; a tabela inteira é recolhida
# As partes da comparação entre os anos, pela despesa empenhada: (tabela, coluna).
COMPARADAS = ((DESPESAS, "pessoal"), (DESPESAS, "investimentos"), (FUNCOES, "saude"), (FUNCOES, "educacao"))
# A ressalva do catálogo fala do arquivo da coleta; na página, quem mostra o caso é o aviso.
NA_PAGINA = {"O número sai como veio, e siconfi.json lista esses municípios.": "O número sai como veio, com um aviso na página do município."}


class ErroSiconfi(RuntimeError):
    """Os arquivos locais do Siconfi não servem para montar a página."""


@dataclass
class DadosSiconfi:
    """As três tabelas conferidas, por ano e por código de município de 7 dígitos (acesso O(1)). Valores em centavos inteiros."""
    anos: list[int]
    colunas: dict[str, dict[str, int]]                               # {tabela: {coluna, sem _reais: posição}}
    valores: dict[tuple[str, int], dict[str, tuple[int, ...]]]       # {(tabela, ano): {código: valores}}, só de quem tem dado
    situacoes: dict[tuple[str, int], dict[str, str]]                 # {(tabela, ano): {código: situação}}, de todos
    coletas: dict[int, str]                                          # o dia em que a coleta de cada ano terminou, DD/MM/AAAA
    regras: dict
    coletado_em: str                                                 # o instante em que a coleta inteira terminou, em UTC
    sha256: dict[str, str]                                           # {arquivo: SHA-256} dos oito, como foram lidos aqui

    def ler(self, tabela: str, ano: int, codigo: str) -> dict[str, int] | None:
        """{coluna, sem _reais: centavos}, ou None se o município não tem esta tabela no ano."""
        linha = self.valores[tabela, ano].get(codigo)
        return None if linha is None else dict(zip(self.colunas[tabela], linha))


# ---------------------------------------------------------------------------------------------------------------
# Números, listas e datas


def reais(centavos: int) -> str:
    """-1234567 é −12.345,67."""
    inteiro, resto = divmod(abs(centavos), 100)
    return f"{MENOS if centavos < 0 else ''}{inteiro:,}".replace(",", ".") + f",{resto:02d}"


def _lista(itens: list[str]) -> str:
    return itens[0] if len(itens) == 1 else ", ".join(itens[:-1]) + " e " + itens[-1]


def dia(iso: object) -> str | None:
    """O dia de um instante em UTC, no horário de Brasília, como DD/MM/AAAA, ou None se não for uma data."""
    try:
        return datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(BRASILIA).strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return None


def _nome(uma: dict) -> str:
    """O nome da única coluna de `total`, `intra` ou `bruta`."""
    return next(iter(uma))


# ---------------------------------------------------------------------------------------------------------------
# Leitura e validação


def _exigencia(onde: str):
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroSiconfi(f"{onde}: {mensagem}")
    return exigir


def _regras() -> dict:
    try:
        regras = yaml.load(CATALOGO.read_text(encoding="utf-8"), Loader=LEITOR)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as erro:
        raise ErroSiconfi(f"{CATALOGO}: não foi possível ler as regras ({erro})") from None
    if not isinstance(regras, dict):
        raise ErroSiconfi(f"{CATALOGO}: regras inválidas")
    return regras


def colunas_de(tabela: str, regras: dict) -> list[str]:
    """As colunas de valor de uma tabela, na ordem do arquivo, sem o `_reais` do fim."""
    t = regras["tabelas"][tabela]
    if tabela == RECEITAS:
        return [_nome(t["total"]), *t["partes"], _nome(t["bruta"]), *t["deducoes"], _nome(t["intra"])]
    return [f"{n}_{e}" for n in (_nome(t["total"]), *t["partes"], _nome(t["intra"])) for e in regras["estagios"]]


def _conferir_resumo(resumo: object, regras: dict, onde: Path) -> None:
    """siconfi.json tem tudo o que a página mostra, e é o que catalogo/siconfi.yaml diz hoje."""
    exigir = _exigencia(str(onde))
    exigir(isinstance(resumo, dict), "estrutura inválida")
    base, tabelas = regras["base"], regras["tabelas"]
    rotulos = lambda t: ({_nome(t[c]): t[c][_nome(t[c])] for c in ("total", "bruta", "intra") if c in t}
                         | {n: p["rotulo"] for n, p in {**t["partes"], **t.get("deducoes", {})}.items()})
    esperado = {"base": {c: base[c] for c in ("id", "nome", "orgao", "licenca")}, "supressao": base["supressao"], "unidade": "R$ correntes", "estagios": regras["estagios"],
                "tabelas": {n: {"rotulo": t["rotulo"], "chave": ["codigo", "ano"], "colunas": rotulos(t)} for n, t in tabelas.items()}, "ressalvas": regras["ressalvas"]}
    for campo, valor in esperado.items():
        exigir(campo in resumo, f"falta {campo}")
        exigir(resumo[campo] == valor, f"{campo} diverge de catalogo/siconfi.yaml: rode de novo `python -m pipeline.siconfi coletar`")
    exigir(base["licenca"]["id"] == "ODbL-1.0" and base["licenca"]["compartilha_igual"] is True, "a licença não é a ODbL-1.0")
    fonte = resumo.get("fonte")
    exigir(isinstance(fonte, dict) and (fonte.get("api"), fonte.get("anexos")) == (regras["coleta"]["api"], regras["coleta"]["anexos"]), "fonte diverge de catalogo/siconfi.yaml")
    exigir(isinstance(resumo.get("situacoes"), dict) and set(resumo["situacoes"]) == SITUACOES, "situacoes não são as que a página sabe explicar")
    anos = resumo.get("anos")
    exigir(isinstance(anos, dict) and list(anos) == [str(a) for a in regras["anos"]], f"os anos não são {regras['anos']}, os de catalogo/siconfi.yaml")
    for ano, item in anos.items():
        exigir(isinstance(item, dict) and dia(item.get("coletado_de")) and dia(item.get("coletado_ate")), f"{ano}: sem a data da coleta")
        exigir(isinstance(item.get("tabelas"), dict) and set(item["tabelas"]) == set(tabelas), f"{ano}: sem uma das tabelas")
        exigir(isinstance(item.get("receita_total_zero_ou_negativa"), list), f"{ano}: sem a lista de receita zero ou negativa")
        for nome, t in item["tabelas"].items():
            exigir(isinstance(t, dict) and type(t.get("municipios_com_dado")) is int and all(isinstance(t.get(c), dict) for c in ("situacoes", "sem_dado", "brasil")),
                   f"{ano}: {nome} sem a cobertura")
    exigir(resumo.get("coletado_em") == max(item["coletado_ate"] for item in anos.values()), "coletado_em não é o fim da última coleta")
    arquivos = resumo.get("arquivos")
    exigir(isinstance(arquivos, dict) and set(arquivos) == {t["arquivo"].format(ano=a) for t in tabelas.values() for a in anos}, "arquivos não são os do catálogo")
    for nome, meta in arquivos.items():
        exigir(isinstance(meta, dict) and all(type(meta.get(c)) is int for c in ("linhas", "bytes")) and isinstance(meta.get("sha256"), str), f"metadados inválidos para {nome}")


def _conferir_licenca(pasta: Path, regras: dict) -> bytes:
    """O aviso da licença, depois de conferido."""
    exigir, base = _exigencia(f"{pasta}: {LICENCA}"), regras["base"]
    exigir((pasta / LICENCA).is_file(), "falta o aviso da licença, que acompanha os arquivos")
    try:
        bruto = (pasta / LICENCA).read_bytes()
        texto = bruto.decode("utf-8")
    except (OSError, UnicodeDecodeError) as erro:
        raise ErroSiconfi(f"{pasta}: {LICENCA}: não foi possível ler ({erro})") from None
    for campo, valor in {"nome da base": base["nome"], **{c: base["licenca"][c] for c in ("atribuicao", "nome", "url", "declarada_em")}}.items():
        exigir(valor in texto, f"sem {campo} de catalogo/siconfi.yaml")
    return bruto


def _centavos(valor: float, onde: str, exigir) -> int:
    exigir(math.isfinite(valor), f"valor que não é número ({onde})")
    centavos = round(valor * 100)
    exigir(centavos / 100 == valor, f"valor com fração de centavo ({onde})")
    return centavos


def _ler_parquet(bruto: bytes, tabela: str, ano: int, linhas: int, regras: dict, onde: str) -> tuple[dict[str, str], dict[str, tuple[int, ...]]]:
    """(situação de cada município, valores em centavos de quem tem dado), com as colunas, os tipos e os códigos conferidos."""
    exigir, licenca = _exigencia(onde), regras["base"]["licenca"]
    try:
        lida = pq.read_table(io.BytesIO(bruto))
    except (OSError, pa.ArrowException, ValueError) as erro:
        raise ErroSiconfi(f"{onde}: não foi possível ler ({type(erro).__name__})") from None
    nomes = [f"{c}_reais" for c in colunas_de(tabela, regras)]
    exigir(lida.schema.names == ["codigo", "ano", "situacao", *nomes], "as colunas não são as de catalogo/siconfi.yaml")
    tipos = [str(t) for t in lida.schema.types]
    exigir(tipos == ["string", "int16", "string"] + ["double"] * len(nomes), f"tipos {tipos[:3]} e {sorted(set(tipos[3:]))}, e não string, int16, string e double")
    dentro = {c.decode(): v.decode("utf-8") for c, v in (lida.schema.metadata or {}).items()}
    exigir({c: dentro.get(c) for c in ("licenca", "licenca_url", "atribuicao")} == {"licenca": licenca["id"], "licenca_url": licenca["url"], "atribuicao": licenca["atribuicao"]},
           "sem a licença e a atribuição nos metadados")
    exigir(lida.num_rows == linhas, f"{lida.num_rows} linhas, mas {RESUMO} declara {linhas}")
    codigos, dos_anos, situacoes = (lida[c].to_pylist() for c in ("codigo", "ano", "situacao"))
    exigir(all(isinstance(c, str) and re.fullmatch(r"[0-9]{7}", c) for c in codigos), "código de município fora de 7 dígitos")
    exigir(len(set(codigos)) == len(codigos), "município repetido")
    exigir(set(dos_anos) == {ano}, f"linha que não é de {ano}")
    exigir(set(situacoes) <= SITUACOES, f"situação desconhecida ({sorted(set(map(str, situacoes)) - SITUACOES)})")
    valores = {}
    for codigo, situacao, linha in zip(codigos, situacoes, zip(*(lida[n].to_pylist() for n in nomes))):
        nulos = linha.count(None)
        exigir(nulos == (0 if situacao == COM_DADO else len(linha)), f"situação {situacao} que os valores contradizem ({codigo})")
        if not nulos:
            valores[codigo] = tuple(_centavos(v, codigo, exigir) for v in linha)
    return dict(zip(codigos, situacoes)), valores


def _conferir_somas(tabela: str, valores: dict[str, tuple[int, ...]], posicao: dict[str, int], regras: dict, onde: str) -> None:
    """As partes somam o total em cada município. Na receita, a bruta menos as deduções também dá o total."""
    exigir, t = _exigencia(onde), regras["tabelas"][tabela]
    total, intra = _nome(t["total"]), _nome(t["intra"])
    if tabela == RECEITAS:
        contas = [(total, list(t["partes"]), []), (total, [_nome(t["bruta"])], list(t["deducoes"]))]
    else:
        contas = [(f"{total}_{e}", [f"{n}_{e}" for n in (*t["partes"], intra)], []) for e in regras["estagios"]]
    por_posicao = [(posicao[c], [posicao[n] for n in mais], [posicao[n] for n in menos]) for c, mais, menos in contas]
    for codigo, linha in valores.items():
        for alvo, mais, menos in por_posicao:
            exigir(linha[alvo] == sum(linha[i] for i in mais) - sum(linha[i] for i in menos), f"as partes não somam o total ({codigo})")


def _conferir_cobertura(tabela: str, ano: int, situacoes: dict[str, str], valores: dict[str, tuple[int, ...]], posicao: dict[str, int], item: dict, regras: dict, onde: str) -> None:
    """Quem tem dado, quem não tem e por quê, e a soma do país: os três são os que siconfi.json declara."""
    exigir, declarado = _exigencia(onde), item["tabelas"][tabela]
    fixas = {c: SEM_PREFEITURA for c in regras["sem_prefeitura"]} | {c: ANTES_DE_EXISTIR for c, desde in regras["municipios_novos"].items() if ano < desde}
    exigir({c: s for c, s in situacoes.items() if s in (SEM_PREFEITURA, ANTES_DE_EXISTIR)} == {c: s for c, s in fixas.items() if c in situacoes},
           "município sem prefeitura, ou antes de existir, diferente dos de catalogo/siconfi.yaml")
    sem_dado: dict[str, list[str]] = {}
    for codigo in sorted(situacoes):
        if situacoes[codigo] != COM_DADO:
            sem_dado.setdefault(situacoes[codigo], []).append(codigo)
    exigir(declarado["municipios_com_dado"] == len(valores) and declarado["situacoes"] == dict(collections.Counter(situacoes.values())) and declarado["sem_dado"] == sem_dado,
           f"as situações não são as que {RESUMO} declara")
    somas = {f"{c}_reais": sum(l[i] for l in valores.values()) / 100 for c, i in posicao.items()}
    exigir(somas == declarado["brasil"], f"a soma dos municípios não é o total do país que {RESUMO} declara")
    if tabela == RECEITAS:
        total = posicao[_nome(regras["tabelas"][tabela]["total"])]
        exigir(sorted(c for c, l in valores.items() if l[total] <= 0) == item["receita_total_zero_ou_negativa"], f"receita zero ou negativa em municípios que {RESUMO} não lista")


def _conferir_entre_tabelas(dados: DadosSiconfi, onde: Path) -> None:
    """Os mesmos municípios em todos os arquivos; em cada ano, a mesma despesa total por natureza e por função."""
    exigir, municipios = _exigencia(str(onde)), set(dados.situacoes[RECEITAS, dados.anos[0]])
    exigir(all(set(s) == municipios for s in dados.situacoes.values()), "os arquivos não trazem os mesmos municípios")
    total = _nome(dados.regras["tabelas"][DESPESAS]["total"])
    for ano in dados.anos:
        for codigo in municipios:
            do_ano = {dados.situacoes[t, ano][codigo] for t in dados.colunas}
            # Só o anexo que falta é de uma tabela. As outras ausências são da declaração inteira.
            exigir(len(do_ano) == 1 or do_ano == {COM_DADO, SEM_ANEXO}, f"{ano}: situações que não combinam entre as tabelas ({codigo})")
        natureza, funcao = dados.valores[DESPESAS, ano], dados.valores[FUNCOES, ano]
        for estagio in dados.regras["estagios"]:
            a, b = (dados.colunas[t][f"{total}_{estagio}"] for t in (DESPESAS, FUNCOES))
            diferentes = [c for c in natureza if c in funcao and natureza[c][a] != funcao[c][b]]
            exigir(not diferentes, f"{ano}: despesa {estagio} por natureza diferente da por função ({diferentes[:3]})")


def carregar(pasta: Path) -> DadosSiconfi:
    """Lê e valida os arquivos de `python -m pipeline.siconfi coletar`, indexando por ano e município (7 dígitos)."""
    pasta, regras = Path(pasta), _regras()
    caminho = pasta / RESUMO
    if not caminho.is_file():
        raise ErroSiconfi(f"{pasta}: falta {RESUMO}; rode antes `python -m pipeline.siconfi coletar`")
    try:
        lido = caminho.read_bytes()
        resumo = json.loads(lido.decode("utf-8"))
    except (OSError, ValueError) as erro:
        raise ErroSiconfi(f"{caminho}: JSON inválido ({erro})") from None
    _conferir_resumo(resumo, regras, caminho)
    sha256 = {RESUMO: hashlib.sha256(lido).hexdigest(), LICENCA: hashlib.sha256(_conferir_licenca(pasta, regras)).hexdigest()}
    sobra = sorted({p.relative_to(pasta).as_posix() for p in pasta.rglob("*.parquet")} - set(resumo["arquivos"]))
    if sobra:
        raise ErroSiconfi(f"{pasta}: arquivos fora de {RESUMO}: {', '.join(sobra)}")
    dados = DadosSiconfi(anos=list(regras["anos"]), colunas={t: {c: i for i, c in enumerate(colunas_de(t, regras))} for t in regras["tabelas"]}, valores={}, situacoes={},
                         coletas={int(a): dia(item["coletado_ate"]) for a, item in resumo["anos"].items()}, regras=regras, coletado_em=resumo["coletado_em"], sha256=sha256)
    for ano in dados.anos:
        for tabela, t in regras["tabelas"].items():
            arquivo = t["arquivo"].format(ano=ano)
            meta, onde = resumo["arquivos"][arquivo], f"{pasta}: {arquivo}"
            if not (pasta / arquivo).is_file():
                raise ErroSiconfi(f"{pasta}: falta o arquivo declarado {arquivo}")
            bruto = (pasta / arquivo).read_bytes()
            if len(bruto) != meta["bytes"]:
                raise ErroSiconfi(f"{pasta}: {arquivo} tem {len(bruto)} bytes, mas {RESUMO} declara {meta['bytes']}")
            if hashlib.sha256(bruto).hexdigest() != meta["sha256"]:
                raise ErroSiconfi(f"{pasta}: SHA-256 de {arquivo} não confere com {RESUMO}")
            sha256[arquivo] = meta["sha256"]
            situacoes, valores = _ler_parquet(bruto, tabela, ano, meta["linhas"], regras, onde)
            _conferir_somas(tabela, valores, dados.colunas[tabela], regras, onde)
            _conferir_cobertura(tabela, ano, situacoes, valores, dados.colunas[tabela], resumo["anos"][str(ano)], regras, onde)
            dados.situacoes[tabela, ano], dados.valores[tabela, ano] = situacoes, valores
    _conferir_entre_tabelas(dados, pasta)
    return dados


def copiar(pasta: Path, destino: Path, dados: DadosSiconfi) -> list[str]:
    """Copia para `destino` o siconfi.json, o licenca.txt e os Parquets, e nenhum outro arquivo de `pasta`. `dados` é o que `carregar` leu dela:
    os oito precisam ser os mesmos que foram conferidos e desenhados."""
    pasta, destino = Path(pasta), Path(destino)
    if destino.exists():
        raise ErroSiconfi(f"{destino}: já existe no site e misturaria duas versões")
    lidos = {nome: (pasta / nome).read_bytes() for nome in dados.sha256}
    for nome, bruto in lidos.items():
        if hashlib.sha256(bruto).hexdigest() != dados.sha256[nome]:
            raise ErroSiconfi(f"{pasta / nome}: mudou depois de conferido")
    destino.mkdir(parents=True)
    for nome, bruto in lidos.items():
        (destino / nome).write_bytes(bruto)
    return sorted(lidos)


def ultima_alteracao(dados: DadosSiconfi) -> str:
    """Data ISO (UTC) da coleta. A API não diz quando cada declaração mudou, e a página mostra o dia em que ela foi lida."""
    return dados.coletado_em


# ---------------------------------------------------------------------------------------------------------------
# A seção


def _tabela(cabecalho: list[str], linhas: list[str]) -> str:
    colunas = "".join(f'<th scope="col">{c}</th>' for c in cabecalho)
    return f'<div class="rolagem"><table class="tabela"><thead><tr>{colunas}</tr></thead><tbody>\n' + "\n".join(linhas) + "\n</tbody></table></div>"


def _tr(rotulo: str, valores: list[int | None], total: bool = False) -> str:
    celulas = "".join('<td class="situacao">sem dado</td>' if v is None else f"<td>{reais(v)}</td>" for v in valores)
    abre = '<tr class="total">' if total else "<tr>"
    return f'{abre}<th scope="row">{escape(rotulo, quote=True)}</th>{celulas}</tr>'


def _nota(texto: str) -> str:
    return f'<p class="nota">{texto}</p>'


def _em_zero(rotulos: list[str]) -> str:
    return f"<p>Em zero, ou fora da declaração: {escape('; '.join(rotulos), quote=True)}.</p>" if rotulos else ""


def _recolhido(titulo: str, *partes: str) -> str:
    return f'<details class="detalhe"><summary>{titulo}</summary>\n' + "\n".join(p for p in partes if p) + "\n</details>"


def _aviso_da_receita(l: dict[str, int], ano: int, regras: dict) -> str:
    """O aviso de receita total em zero ou abaixo dele. Vazio quando ela é positiva."""
    t = regras["tabelas"][RECEITAS]
    if l[_nome(t["total"])] > 0:
        return ""
    bruta, deducoes = l[_nome(t["bruta"])], sum(l[d] for d in t["deducoes"])
    if bruta > 0:
        porque = (f"as deduções declaradas, de R$ {reais(deducoes)}, {'são iguais à' if deducoes == bruta else 'passam da'} receita bruta, de R$ {reais(bruta)}. "
                  "É um erro evidente da declaração, e não o que o município arrecadou")
    elif deducoes > 0:
        porque = f"a declaração traz deduções de R$ {reais(deducoes)} e receita bruta de R$ {reais(bruta)}. É um erro evidente da declaração, e não o que o município arrecadou"
    else:
        porque = f"a própria receita bruta declarada é de R$ {reais(bruta)}"
    return _nota(f"A receita total de {ano} está como veio, em R$ {reais(l[_nome(t['total'])])}: {porque}.")


def _aviso_dos_estagios(l: dict[str, int], ano: int, regras: dict) -> str:
    """O aviso de estágio maior que o anterior no total da despesa. Vazio quando a ordem é a esperada."""
    total, estagios = _nome(regras["tabelas"][DESPESAS]["total"]), list(regras["estagios"])
    fora = [f"a despesa {depois} é maior que a {antes}" for antes, depois in zip(estagios, estagios[1:]) if l[f"{total}_{depois}"] > l[f"{total}_{antes}"]]
    return _nota(f"Na declaração de {ano}, {_lista(fora)}, o que não deveria acontecer. Os números estão como vieram.") if fora else ""


def _receita(l: dict[str, int], ano: int, regras: dict) -> str:
    t = regras["tabelas"][RECEITAS]
    total, bruta, intra = (_nome(t[c]) for c in ("total", "bruta", "intra"))
    linhas = [_tr(t["total"][total], [l[total]], total=True), _tr(t["bruta"][bruta], [l[bruta]])]
    linhas += [_tr(d["rotulo"], [l[n]]) for n, d in t["deducoes"].items() if l[n]]
    linhas.append(_tr(t["intra"][intra], [l[intra]]))
    por_origem = [_tr(p["rotulo"], [l[n]]) for n, p in t["partes"].items() if l[n]] + [_tr("Receita total", [l[total]], total=True)]
    return "\n".join(p for p in (
        f"<h3>Receita realizada em {ano}</h3>", _aviso_da_receita(l, ano, regras), _tabela(["Receita", "Em R$"], linhas), _em_zero([d["rotulo"] for n, d in t["deducoes"].items() if not l[n]]),
        "<p>A receita total é a bruta menos as deduções. A intraorçamentária é o que um órgão do município paga a outro: somada, contaria o mesmo dinheiro duas vezes.</p>",
        _recolhido("Receita por origem, já sem as deduções", _tabela(["Origem", "Em R$"], por_origem), _em_zero([p["rotulo"] for n, p in t["partes"].items() if not l[n]]))) if p)


def _por_estagio(l: dict[str, int], tabela: str, regras: dict) -> tuple[list[str], str]:
    """(linhas com o total, as partes com algum valor e a intraorçamentária; a frase das partes em zero)."""
    t, tres = regras["tabelas"][tabela], lambda nome: [l[f"{nome}_{e}"] for e in regras["estagios"]]
    total, intra = _nome(t["total"]), _nome(t["intra"])
    linhas = [_tr(t["total"][total], tres(total), total=True)] + [_tr(p["rotulo"], tres(n)) for n, p in t["partes"].items() if any(tres(n))]
    return linhas + [_tr(t["intra"][intra], tres(intra))], _em_zero([p["rotulo"] for n, p in t["partes"].items() if not any(tres(n))])


def _natureza(l: dict[str, int], ano: int, regras: dict) -> str:
    linhas, em_zero = _por_estagio(l, DESPESAS, regras)
    return "\n".join(p for p in (
        f"<h3>Despesa por natureza em {ano}</h3>", "<p>Empenhada é a reservada, liquidada é a que teve a entrega reconhecida, e paga é a que saiu do caixa. "
        "São estágios da mesma despesa: as colunas não se somam.</p>",
        _aviso_dos_estagios(l, ano, regras), _tabela(["Despesa, em R$", *(e.capitalize() for e in regras["estagios"])], linhas), em_zero) if p)


def _funcao(l: dict[str, int], ano: int, regras: dict) -> str:
    partes, primeiro = regras["tabelas"][FUNCOES]["partes"], next(iter(regras["estagios"]))
    # Empate fica na ordem do catálogo, que é a do código da função.
    maiores = sorted((n for n in partes if l[f"{n}_{primeiro}"] > 0), key=lambda n: -l[f"{n}_{primeiro}"])[:PRINCIPAIS]
    linhas, em_zero = _por_estagio(l, FUNCOES, regras)
    aberta = _tabela(["Maiores funções", f"{primeiro.capitalize()}, em R$"], [_tr(partes[n]["rotulo"], [l[f"{n}_{primeiro}"]]) for n in maiores]) if maiores else ""
    return "\n".join(p for p in (
        f"<h3>Despesa por função em {ano}</h3>", aberta, "<p>Função é a área do gasto. Os valores de saúde e de educação não são o mínimo que a Constituição exige: esse tem regras próprias de apuração.</p>",
        _recolhido("Todas as funções, em cada estágio", _tabela(["Função, em R$", *(e.capitalize() for e in regras["estagios"])], linhas), em_zero)) if p)


def _comparacao(por_ano: dict[int, dict[str, dict[str, int] | None]], mostrado: int, regras: dict) -> str:
    """Os anos lado a lado, recolhidos. Tabela que falta num deles sai como "sem dado"."""
    anos, tabelas, primeiro = sorted(por_ano), regras["tabelas"], next(iter(regras["estagios"]))
    receita, bruta, despesa = _nome(tabelas[RECEITAS]["total"]), _nome(tabelas[RECEITAS]["bruta"]), _nome(tabelas[DESPESAS]["total"])
    ler = lambda tabela, coluna: [l[coluna] if (l := por_ano[a][tabela]) else None for a in anos]
    linhas = [_tr("Receita total", ler(RECEITAS, receita), total=True), _tr("Receita bruta", ler(RECEITAS, bruta))]
    linhas += [_tr(f"Despesa total {e}", ler(DESPESAS, f"{despesa}_{e}"), total=e == primeiro) for e in regras["estagios"]]
    linhas += [_tr(f"{tabelas[t]['partes'][n]['rotulo']}, {primeiro}", ler(t, f"{n}_{primeiro}")) for t, n in COMPARADAS]
    avisos = []
    for ano in anos:
        # Os do ano mostrado já estão acima, ao lado dos números dele.
        if ano != mostrado:
            avisos += [aviso(por_ano[ano][t], ano, regras) for t, aviso in ((RECEITAS, _aviso_da_receita), (DESPESAS, _aviso_dos_estagios)) if por_ano[ano][t]]
            avisos += [_sem_anexo(t, ano) for t in tabelas if not por_ano[ano][t]]
    return _recolhido(f"Comparar {_lista([str(a) for a in anos])}", *avisos, _tabela(["Em R$", *map(str, anos)], linhas),
                      "<p>Valores correntes: parte da diferença entre os anos é inflação.</p>")


def _sem_anexo(tabela: str, ano: int) -> str:
    o_que = {RECEITAS: "a receita", DESPESAS: "a despesa por natureza", FUNCOES: "a despesa por função"}[tabela]
    return _nota(f"A declaração de {ano} não traz o anexo com {o_que}. A ausência não é zero.")


def _por_que_falta(situacoes: dict[int, str], nome: str, coletas: dict[int, str]) -> str:
    """Por que não há dado nos anos de `situacoes`. Anos com o mesmo motivo e o mesmo dia de coleta viram uma frase só."""
    grupos: dict[tuple[str, str], list[str]] = {}
    for ano, situacao in situacoes.items():
        grupos.setdefault((situacao, coletas[ano]), []).append(str(ano))
    frases = []
    for (situacao, dia), anos in grupos.items():
        varios = len(anos) > 1
        declaracao = f"as declarações de {_lista(anos)}" if varios else f"a declaração de {anos[0]}"
        frases.append({
            SEM_DECLARACAO: f"Em {dia}, dia da coleta, a API do Tesouro não tinha {declaracao}, e o extrato de entregas também não.",
            ENTREGUE_SEM_DADO: f"O extrato de entregas do Tesouro lista {declaracao}, mas em {dia}, dia da coleta, a API não tinha os valores.",
            SEM_ANEXO: f"{declaracao[0].upper()}{declaracao[1:]} {'não trazem' if varios else 'não traz'} os anexos de receita e de despesa.",
            SEM_PREFEITURA: f"{nome} está na lista de municípios do IBGE, mas não tem prefeitura e não presta contas como município.",
            ANTES_DE_EXISTIR: f"Em {_lista(anos)}, {nome} ainda não tinha contas próprias."}[situacao])
    return " ".join(dict.fromkeys(frases))


def secao(municipio: dict, dados: DadosSiconfi) -> str:
    """Seção de finanças públicas da página de município: receita, despesa por natureza e despesa por função do último ano com dado."""
    codigo, nome, regras = municipio["codigo"], escape(municipio["nome"], quote=True), dados.regras
    abre, fecha = '<section class="siconfi" aria-labelledby="siconfi">\n<h2 id="siconfi">Finanças públicas</h2>\n', "\n</section>"
    if codigo not in dados.situacoes[RECEITAS, dados.anos[-1]]:
        return abre + _nota(f"A coleta do Siconfi não traz {nome}. A ausência não é zero.") + fecha
    por_ano = {a: lidas for a in dados.anos if any((lidas := {t: dados.ler(t, a, codigo) for t in dados.colunas}).values())}
    faltam = {a: dados.situacoes[RECEITAS, a][codigo] for a in dados.anos if a not in por_ano}
    porque = _por_que_falta(faltam, nome, dados.coletas) + " A ausência não é zero." if faltam else ""
    if not por_ano:
        return abre + _nota(porque) + fecha
    ano, mais_de_um_ente = max(por_ano), codigo in regras["entes"]
    quem = "o governo do Distrito Federal" if mais_de_um_ente else f"a prefeitura de {nome}"
    partes = [f"<p>O que {quem} declarou ao Tesouro Nacional nas contas de {ano}. São valores correntes, em reais, sem correção pela inflação.</p>"]
    if mais_de_um_ente:
        partes.append(_nota("O Distrito Federal declara junto o que nos outros lugares é do estado e do município. Não compare estes valores com os das prefeituras."))
    if faltam:
        partes.append(_nota(porque + (f" Os números abaixo são de {ano}." if max(faltam) > ano else "")))
    do_ano = por_ano[ano]
    for tabela, montar in ((RECEITAS, _receita), (DESPESAS, _natureza), (FUNCOES, _funcao)):
        partes.append(montar(do_ano[tabela], ano, regras) if do_ano[tabela] else _sem_anexo(tabela, ano))
    total = _nome(regras["tabelas"][RECEITAS]["total"])
    # A receita total negativa já tem o aviso dela.
    if any(v < 0 for l in do_ano.values() if l for c, v in l.items() if c != total):
        partes.append(_nota("Valor negativo está como veio: é estorno, desconto ou erro de quem declarou."))
    if len(por_ano) > 1:
        partes.append(_comparacao(por_ano, ano, regras))
    return abre + "\n".join(partes) + fecha


# ---------------------------------------------------------------------------------------------------------------
# Fonte e método


def _na_pagina(ressalva: str) -> str:
    for frase, trocada in NA_PAGINA.items():
        ressalva = ressalva.replace(frase, trocada)
    return ressalva


def fonte(municipio: dict, dados: DadosSiconfi) -> str:
    """Bloco do Siconfi no painel Fonte e método, com o endereço da declaração do próprio município em cada ano com dado."""
    regras, codigo, sim = dados.regras, municipio["codigo"], lambda texto: escape(str(texto), quote=True)
    base, coleta = regras["base"], regras["coleta"]
    licenca = base["licenca"]
    com_dado = [a for a in dados.anos if any(codigo in dados.valores[t, a] for t in dados.colunas)]
    links = [f'<a href="{sim(coleta["api"])}/dca?an_exercicio={a}&amp;id_ente={sim(regras["entes"].get(codigo, codigo))}">{a}</a>' for a in com_dado]
    exato = f"Declaração exata deste município, na API do Tesouro, em JSON: {_lista(links)}. " if links else ""
    anexos = "; ".join(f"{rotulo}, {sim(coleta['anexos'][t])}" for t, rotulo in ((RECEITAS, "receita"), (DESPESAS, "despesa por natureza"), (FUNCOES, "despesa por função")))
    # Os anos coletados no mesmo dia viram uma frase só.
    dias: dict[str, list[str]] = {}
    for ano, dia in dados.coletas.items():
        dias.setdefault(dia, []).append(str(ano))
    quando = "; ".join(f"contas de {_lista(anos)} em {dia}" for dia, anos in dias.items())
    ressalvas = "".join(f"<li>{sim(_na_pagina(r))}</li>" for r in regras["ressalvas"])
    return f"""<section class="fonte__bloco" aria-labelledby="f-siconfi">
<h3 id="f-siconfi">Finanças públicas (Siconfi)</h3>
<dl class="ficha">
<dt>Órgão e pesquisa</dt><dd>{sim(base['orgao'])}. {sim(base['nome'])} (DCA).</dd>
<dt>Acesso</dt><dd>{exato}<a href="{sim(licenca['declarada_em'])}">Conjunto de dados</a> no Tesouro Transparente. Anexos usados: {anexos}.</dd>
<dt>Período de referência</dt><dd>Contas anuais de {_lista([str(a) for a in dados.anos])}.</dd>
<dt>Coleta</dt><dd>Uma consulta por município e ano: {quando}. O número é o da versão da declaração que estava na API nesse dia.</dd>
<dt>Licença</dt><dd><a href="{sim(licenca['url'])}">{sim(licenca['nome'])}</a> (<code>{sim(licenca['id'])}</code>). Atribuição: {sim(licenca['atribuicao'])} Compartilhamento igual: quem adaptar a base e distribuir precisa usar a mesma licença.</dd>
<dt>Supressão</dt><dd>Não se aplica. {sim(base['supressao']['motivo'])}</dd>
<dt>Ressalvas</dt><dd><ul>{ressalvas}</ul></dd>
</dl>
</section>"""
