"""Página de consulta (consulta/): a primeira tela do construtor, e o link de cada página de município para ela.

A página é estática. O estado vem do endereço, depois do "#", e o navegador faz o resto: valida a
especificação no catálogo embutido (web/especificacao.js), junta a cobertura da ficha publicada, lê o Parquet
da série com o leitor (web/leitor.js) e desenha (web/consulta.js). A pergunta em português vira especificação em
web/pergunta.js, também no navegador. Só entra no build com a chave `construtor`
de projeto.yaml, ou com `construir --construtor` no build local.

O catálogo embutido tem só o que vai para o site: base com `publicacao.site: false` fica de fora, com as
métricas, cruzamentos e dimensões dela. Para a página, uma métrica dessas não existe.

PIB, agropecuária, educação e CNES têm catálogos próprios. Entram pelos dados que estão no site, publicados agora ou mantidos da versão
anterior. Sem eles, a página sai sem as métricas dessas bases. O grupo da educação vem pronto de site_escolas.py.
"""
from __future__ import annotations

import json
from collections import Counter
from html import escape
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from . import buscadores, projeto, rede, referencias_pib, site, site_agropecuaria, site_cnes, site_pib, site_tse, tse as pipeline_tse
from .populacao_por_ano import comparavel_desde

CAMINHO = "consulta/"
# Os arquivos de web/ que só a página de consulta usa: com a chave desligada, ficam fora do build.
ARQUIVOS_WEB = ("especificacao.js", "leitor.js", "pergunta.js", "consulta.js", "consulta.css")
SCRIPTS = ("busca.js", "especificacao.js", "leitor.js", "pergunta.js", "consulta.js")
PAR_DA_CONSULTA = ("especificacao.js", "consulta.js")
# A regra do link da página de município. Nunca vai para o site como arquivo: com a chave ligada, o build a
# acrescenta ao fim de estilo.css; com ela desligada, estilo.css sai igual ao de antes da consulta.
ESTILO_DO_LINK = "serie-link.css"

# As séries que o build tira do PIB, uma por métrica: o pib.parquet tem 4,7 MB e oito métricas, e a consulta mostra uma de cada vez.
# Ficam fora de dados/pib/, que só tem os arquivos da base isolada, os que o manifesto registra e `manter` baixa de volta.
PASTA_DAS_SERIES = "dados/consulta"

CAMPOS_DA_BASE = ("nome", "orgao", "licenca", "publicacao", "superficie", "supressao")
CAMPOS_DA_METRICA = ("tema", "etiquetas", "base", "rotulo", "unidade", "formula", "fontes", "cruzamentos", "fonte", "ressalvas")
CAMPOS_DO_CRUZAMENTO = ("id", "base", "mae", "dimensoes", "tempo", "metricas", "arquivo", "anos", "quebras", "notas")


def _no_site(base: dict) -> bool:
    return (base.get("publicacao") or {}).get("site") is not False


def _bases_da_metrica(catalogo: dict, nome: str, vistas: set | None = None) -> list[str]:
    """Como basesDaMetrica, em especificacao.js: a calculada depende das bases de cada parcela."""
    vistas = set() if vistas is None else vistas
    metrica = catalogo["metricas"].get(nome)
    if metrica is None or nome in vistas:
        return []
    vistas.add(nome)
    if metrica.get("formula"):
        return [b for parcela in metrica.get("fontes") or [] for b in _bases_da_metrica(catalogo, parcela, vistas)]
    return [metrica["base"]]


def catalogo_publicado(catalogo: dict) -> dict:
    """O que a validação no navegador precisa, das bases que vão para o site, e nada mais."""
    bases = {b: {k: v for k, v in x.items() if k in CAMPOS_DA_BASE}
             for b, x in catalogo["bases"].items() if _no_site(x)}
    metricas = {nome: {k: v for k, v in m.items() if k in CAMPOS_DA_METRICA}
                for nome, m in catalogo["metricas"].items()
                if all(b in bases for b in _bases_da_metrica(catalogo, nome))}

    def cruzamento(c: dict) -> dict | None:
        if c.get("base") is not None and c["base"] not in bases:
            return None
        medidas = [m for m in c["metricas"] if m in metricas]
        if not medidas:
            return None
        return {k: v for k, v in c.items() if k in CAMPOS_DO_CRUZAMENTO} | {"metricas": medidas}

    cruzamentos = [x for x in map(cruzamento, catalogo.get("cruzamentos") or []) if x]
    da_origem = [x for x in map(cruzamento, catalogo.get("cruzamentos_da_origem") or []) if x]
    usadas = {d for c in cruzamentos + da_origem for d in c["dimensoes"]}
    dimensoes = {d: x for d, x in (catalogo.get("dimensoes") or {}).items()
                 if d in usadas or x.get("base") in bases}
    publicado = {"versao": catalogo["versao"], "temas": catalogo["temas"], "bases": bases, "metricas": metricas,
                 "dimensoes": dimensoes, "cruzamentos": cruzamentos, "cruzamentos_da_origem": da_origem}
    if "capitulo_cid" in dimensoes and "referencias" in catalogo:
        publicado["referencias"] = {"cid10_capitulos": catalogo["referencias"]["cid10_capitulos"]}
    return publicado


def _serie(catalogo: dict) -> dict | None:
    """O cruzamento da série por município e ano: o que a página de município liga à consulta."""
    return next((c for c in catalogo.get("cruzamentos_da_origem") or []
                 if c.get("anos") and c["tempo"] == "ano" and c["dimensoes"] == ["municipio"]), None)


def estado(metrica: str, codigo: str, de: int, ate: int) -> str:
    """O texto depois do "#", igual ao que serializar() de especificacao.js dá para o mesmo painel.

    Um ano só vira o número em destaque; mais de um, a linha. O teste da página confere a ida e a volta no
    JavaScript, para os dois lados não divergirem.
    """
    periodo, grafico = (str(de), "numero") if de == ate else (f"{de},{ate}", "linha")
    return f"v=1&p=m:{metrica};t:n,{codigo};p:{periodo};g:{grafico}"


def links_da_serie(saida: Path, catalogo: dict) -> dict[str, dict]:
    """Por município, o estado da consulta da série dele, do primeiro ao último ano com valor, lido do Parquet
    que está no site. Sem a série no site (reprovou e saiu), ou município sem nenhum valor: sem link."""
    cruzamento = _serie(catalogo)
    if cruzamento is None or not (Path(saida) / cruzamento["arquivo"]).exists():
        return {}
    tabela = pq.read_table(Path(saida) / cruzamento["arquivo"], columns=["codigo", "ano", "populacao"]).to_pydict()
    anos: dict[str, list[int]] = {}
    for codigo, ano, valor in zip(tabela["codigo"], tabela["ano"], tabela["populacao"]):
        if valor is not None:
            anos.setdefault(codigo, []).append(ano)
    metrica = cruzamento["metricas"][0]
    return {codigo: {"de": min(lista), "ate": max(lista), "estado": estado(metrica, codigo, min(lista), max(lista))}
            for codigo, lista in anos.items()}


def link_do_municipio(serie: dict) -> str:
    """O parágrafo que a página de município ganha. É a única mudança nela."""
    texto = (f"População estimada ano a ano, de {serie['de']} a {serie['ate']}" if serie["de"] != serie["ate"]
             else f"População estimada em {serie['de']}")
    return (f'<p class="serie-link"><a href="../../{CAMINHO}#{escape(serie["estado"])}">{escape(texto)}'
            f'{site.SETA}</a></p>')


def _json_no_html(valor) -> str:
    """JSON dentro de <script>: "</" e "<!--" não podem aparecer como texto, ou o navegador fecha o elemento.
    Todo "<" vai como \\u003c, que o JSON lê como o mesmo caractere."""
    return json.dumps(valor, ensure_ascii=False, separators=(",", ":"), sort_keys=True).replace("<", "\\u003c")


def rodape(coleta: dict) -> str:
    """O rodapé das outras páginas diz que a fonte fica logo abaixo de cada número; aqui ela fica em "Fonte e
    método", abaixo da tabela, com a coleta de cada ano. A data do rodapé é a da lista de municípios."""
    d = coleta["fontes"]["dtb"]
    return (f"Municípios da Divisão Territorial Brasileira {d['periodo']} do IBGE, com data-base em {site.data(d['data_base'])}, "
            f"coletada em {site.data_hora(d['coletado_em'])}. A fonte, o método e a data da coleta de cada consulta "
            f"ficam em “Fonte e método”, abaixo da tabela.")


def ficha_da_serie(saida: Path, catalogo: dict) -> dict | None:
    """A ficha JSON da série que de fato foi ao ar (publicada ou mantida). Sem os dois arquivos no site, None."""
    cruzamento = _serie(catalogo)
    if cruzamento is None:
        return None
    parquet = Path(saida) / cruzamento["arquivo"]
    ficha = parquet.with_suffix(".json")
    if not (parquet.is_file() and ficha.is_file()):
        return None
    return json.loads(ficha.read_text(encoding="utf-8"))


def gravar_pib(dados: site_pib.DadosPib, municipios: list[dict], saida: Path) -> dict:
    """Grava em dados/consulta/ a série de cada métrica do PIB que a consulta mostra, com a ficha ao lado, no contrato da população por
    ano: uma linha por município da DTB e ano, nula onde o IBGE não tem valor, e `comparavel_desde` pelas quebras da métrica. Devolve
    a base, as métricas e os cruzamentos para o catálogo embutido, e as fichas.

    Os valores saem em reais. O PIB vem em R$ mil com três casas, e a conta é exata; em R$ mil, um eixo que diz "30 mi", ou uma
    planilha aberta sem olhar a unidade, seriam lidos como mil vezes menos."""
    regras, base, consulta, anos = dados.regras, dados.regras["base"], dados.regras["consulta"], dados.anos
    codigos = sorted(m["codigo"] for m in municipios)
    fonte = {"orgao": "IBGE", "pesquisa": base["nome"], "tabela": regras["coleta"]["origem"],
             "acesso": {"tipo": "arquivo", "url": dados.fonte["url"]}}
    metricas, cruzamentos, fichas = {}, [], {}
    for nome, coluna in consulta["metricas"].items():
        regra, mil, arquivo = regras["metricas"][coluna], coluna.endswith("_mil_reais"), f"{PASTA_DAS_SERIES}/{nome}_por_ano.parquet"
        quebras = [{"a_partir_de": q["a_partir_de"], "ressalva": q["ressalva"]} for q in regras["quebras"] if q["metrica"] == coluna]
        notas = [{c: v for c, v in n.items() if c != "metrica"} for n in consulta["notas"] if n.get("metrica", coluna) == coluna]
        notas += [{"anos": [ano], "municipios": lista, "ressalva": consulta["negativo"]} for ano, lista in regras["pib_negativo"].items()]
        metricas[nome] = {"tema": "economia", "etiquetas": [], "base": base["id"], "rotulo": regra["rotulo"], "genero": "m", "termo": "valor",
                          "unidade": "R$", "unidade_na_origem": regra["unidade"], "casas": regra["casas"] - (3 if mil else 0),
                          "fonte": fonte, "ressalvas": regras["ressalvas"]}
        cruzamentos.append({"id": f"ibge_{nome}_ano", "base": base["id"], "dimensoes": ["municipio"], "tempo": "ano", "metricas": [nome],
                            "arquivo": arquivo, "anos": {"primeiro": anos[0]}, "precos_correntes": consulta["precos_correntes"],
                            "quebras": quebras, "notas": notas})

        valores = [dados.municipios.get(c, {}).get(ano, {}).get(coluna) for c in codigos for ano in anos]
        desde = {ano: comparavel_desde(quebras, ano) or anos[0] for ano in anos}
        destino = Path(saida) / arquivo
        destino.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.table({
            "codigo": pa.array([c for c in codigos for _ in anos], pa.string()),
            "ano": pa.array(anos * len(codigos), pa.int16()),
            f"{nome}_reais": pa.array([v if v is None else round(v * 1000) for v in valores], pa.int64()) if mil else pa.array(valores, pa.float64()),
            "comparavel_desde": pa.array([desde[a] for a in anos] * len(codigos), pa.int16()),
        }), destino, compression="NONE", use_dictionary=["codigo", "ano", "comparavel_desde"])
        bruto = destino.read_bytes()
        com_valor = {ano: sum(v is not None for v in valores[i::len(anos)]) for i, ano in enumerate(anos)}
        # Uma planilha só traz todos os anos: o endereço, o tamanho e o SHA-256 dela se repetem em cada um.
        do_ano = {"url": dados.fonte["url"], "coletado_em": dados.coletado_em, "valores_desde": site_pib.ultima_alteracao(dados),
                  "sha256": dados.fonte["sha256"], "bytes": dados.fonte["bytes"]}
        fichas[nome] = {
            "cruzamento": cruzamentos[-1]["id"], "metrica": nome, "rotulo": regra["rotulo"], "unidade": "R$", "arquivo": destino.name,
            "parquet_sha256": rede.sha256(bruto), "parquet_bytes": len(bruto),
            "colunas": {
                "codigo": "Código do município no IBGE, com 7 dígitos",
                "ano": "Ano de referência",
                f"{nome}_reais": f"{regra['rotulo']}, em R$. Nulo é município sem valor no ano, nunca zero",
                "comparavel_desde": "Primeiro ano do trecho da série em que a linha está. Valores com anos diferentes nesta "
                                    "coluna não são comparáveis entre si: ver quebras"},
            "fonte": {"orgao": fonte["orgao"], "pesquisa": fonte["pesquisa"], "tabela": fonte["tabela"], "valor_exato": dados.fonte["url"],
                      "atribuicao": base["licenca"]["atribuicao"], "licenca": base["licenca"]["id"]},
            "coletado_em": dados.coletado_em,
            "anos": {str(ano): do_ano | {"municipios_com_valor": com_valor[ano], "municipios_sem_valor": len(codigos) - com_valor[ano],
                                         "comparavel_desde": desde[ano]} for ano in anos},
            "sem_dado": {"anos": [], "ressalva": None}, "quebras": quebras, "notas": notas, "ressalvas": regras["ressalvas"],
            "supressao": base["supressao"]}
        if coluna == site_pib.PER_CAPITA:
            cruzamentos[-1]["ufs"] = referencias_pib.UFS
            fichas[nome]["referencias"] = referencias_pib.ficha(dados, municipios)
        destino.with_suffix(".json").write_text(json.dumps(fichas[nome], ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return {"bases": {base["id"]: {c: v for c, v in base.items() if c in CAMPOS_DA_BASE}}, "metricas": metricas,
            "cruzamentos_da_origem": cruzamentos, "fichas": fichas}


def gravar_ppm(dados: site_agropecuaria.DadosAgropecuaria, municipios: list[dict], saida: Path) -> dict:
    """A PPM já publica um Parquet por rebanho. Só as fichas da consulta são novas, fora dos arquivos da base isolada."""
    base = dados.regras["base"]
    dtb = {m["codigo"] for m in municipios}
    metricas, cruzamentos, fichas = {}, [], {}
    for nome in ("bovinos", "ovinos"):
        metricas[nome], cruzamento, fichas[nome] = _gravar_rebanho(dados, nome, dtb, saida)
        cruzamentos.append(cruzamento)
    return {"bases": {base["id"]: {c: v for c, v in base.items() if c in CAMPOS_DA_BASE}}, "metricas": metricas,
            "cruzamentos_da_origem": cruzamentos, "fichas": fichas}


def _gravar_rebanho(dados: site_agropecuaria.DadosAgropecuaria, nome: str, dtb: set[str], saida: Path) -> tuple[dict, dict, dict]:
    """Ausências vêm da diferença entre a DTB e a tabela em cada ano. Pesquisa.linha sozinha daria "..." também
    para quem não está na tabela, e esse sinal é reservado aos municípios que o IBGE trouxe sem número.
    """
    ppm, base = dados.pesquisas["ppm"], dados.regras["base"]
    t, anos = ppm.regra, ppm.anos
    categoria = t["categorias"][nome]
    rotulo, unidade = f"Efetivo {categoria['nome'].lower()}", site_agropecuaria.CABECAS
    parquet = f"ppm/{nome}.parquet"
    meta = dados.arquivos[parquet]
    arquivo = f"{dados.regras['superficie']['pasta']}/{parquet}"
    ficha = f"{PASTA_DAS_SERIES}/{nome}_por_ano.json"
    url = (f"https://apisidra.ibge.gov.br/values/t/{t['tabela']}/n6/{{municipio}}/v/{t['variaveis']['cabecas']['id']}"
           f"/p/{{periodo}}/c{t['classificacao']['id']}/{categoria['id']}")
    fonte = {"orgao": base["orgao"], "pesquisa": site_agropecuaria.TEXTOS["ppm"]["pesquisa"],
             "tabela": f"{site_agropecuaria.SIDRA}{t['tabela']}", "acesso": {"tipo": "sidra", "url": url}}
    ressalvas = [r for r in dados.regras["ressalvas"] if "rebanho" in r]
    metrica = {"tema": "agropecuaria", "etiquetas": [], "base": base["id"], "rotulo": rotulo, "genero": "m", "termo": "valor",
               "unidade": unidade, "fonte": fonte, "ressalvas": ressalvas}
    cruzamento = {"id": f"ibge_{nome}_ano", "base": base["id"], "dimensoes": ["municipio"], "tempo": "ano", "metricas": [nome],
                  "arquivo": arquivo, "ficha": ficha, "rebanho": nome, "anos": {"primeiro": anos[0]}, "quebras": [],
                  "notas": [{"resumo": "Efetivo em 31 de dezembro",
                             "ressalva": next((r for r in ressalvas if "último dia do ano" in r), "O IBGE conta as cabeças no último dia do ano.")}]}
    cobertura = {}
    for ano in anos:
        presentes = {c for c, lista in ppm.presentes.items() if ano in lista}
        sinais = Counter(v for c in presentes if isinstance(v := ppm.linha(c, nome, ano)[0], str))
        cobertura[str(ano)] = {
            "coletado_em": dados.coletado_em, "valores_desde": ppm.modificacoes[ano],
            "municipios_com_valor": len(presentes) - sum(sinais.values()), "municipios_sem_valor": sum(sinais.values()),
            "sinais": dict(sorted(sinais.items())), "ausentes": sorted(dtb - presentes)}
    serie = {
        "cruzamento": cruzamento["id"], "metrica": nome, "rotulo": rotulo, "unidade": unidade, "arquivo": arquivo,
        "parquet_sha256": meta["sha256"], "parquet_bytes": meta["bytes"],
        "colunas": {"rebanho": "Tipo de rebanho", "codigo": "Código do município no IBGE, com 7 dígitos", "ano": "Ano de referência",
                    "cabecas": "Cabeças em 31 de dezembro. O número 0 resulta de arredondamento. Se nulo, ver sinal",
                    "sinal": "Convenção do IBGE quando não há número. Sem linha na tabela, ver ausentes em cada ano"},
        "fonte": {"orgao": fonte["orgao"], "pesquisa": fonte["pesquisa"], "tabela": fonte["tabela"], "valor_exato": url,
                  "atribuicao": base["licenca"]["atribuicao"], "licenca": base["licenca"]["id"]},
        "coletado_em": dados.coletado_em, "anos": cobertura, "sinais": dados.regras["sinais"],
        "sem_dado": {"anos": [], "ressalva": None}, "quebras": [], "notas": cruzamento["notas"],
        "ressalvas": dados.regras["ressalvas"], "supressao": base["supressao"]}
    destino = Path(saida) / ficha
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(serie, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return metrica, cruzamento, serie


def gravar_cnes(dados: site_cnes.DadosCnes, municipios: list[dict], saida: Path, pasta: str, situacao: str) -> dict:
    """Só a ficha da posição. O Parquet, já conferido por site_cnes, continua na pasta da base isolada."""
    nome = site_cnes.TOTAL
    tabela = dados.regras["tabelas"][nome]
    meta = dados.arquivos[tabela["arquivo"]]
    arquivo = f"{pasta}/{tabela['arquivo']}"
    bruto = (saida / arquivo).read_bytes()
    if len(bruto) != meta["bytes"] or rede.sha256(bruto) != meta["sha256"] or rede.sha256((saida / pasta / site_cnes.RESUMO).read_bytes()) != dados.resumo_sha256:
        raise site_cnes.ErroCnes(f"{pasta}: a versão do CNES no site diverge da que as páginas mostram")
    origem = dados.fontes[nome]
    modificado = site_cnes._instante(origem["last_modified"]).strftime("%Y-%m-%dT%H:%M:%SZ")
    # A opção local não chega aqui. A publicação já foi autorizada por _resolver_isolada.
    base = dados.regras["base"] | {"publicacao": {"site": True}}
    licenca = base["licenca"]
    base = base | {"licenca": licenca | {"url": site_cnes.LICENCAS[licenca["id"]][1]}}
    url = site_cnes.OPENDATASUS + "cnes-cadastro-nacional-de-estabelecimentos-de-saude"
    fonte = {"orgao": base["orgao"], "pesquisa": base["nome"], "tabela": url, "acesso": {"tipo": "arquivo", "url": url}}
    ressalvas = ["Posição do dia da cópia do CNES, sem histórico. O cadastro pode desativar ou reativar registros.",
                 "O link guarda a data. Correções do cadastro para o mesmo dia podem alterar os valores. O CSV registra a versão consultada.",
                 "Inclui estabelecimentos públicos e privados, como consultórios, clínicas e farmácias. O total não indica atendimento pelo SUS."]
    medida = tabela["metricas"][nome]
    metrica = medida | {"tema": "saude", "base": base["id"], "termo": "total", "fonte": fonte, "ressalvas": ressalvas}
    caminho = f"dados/consulta/{nome}.json"
    edicao = {"arquivo": arquivo, "posicao_em": dados.posicao_em, "parquet_sha256": meta["sha256"], "parquet_bytes": meta["bytes"]}
    cruzamento = {"id": "estabelecimentos_ativos", "base": base["id"], "dimensoes": ["municipio"], "tempo": "dia",
                  "metricas": [nome], "ficha": caminho, "mantida": situacao == "mantido", **edicao}
    dtb, presentes = {m["codigo"] for m in municipios}, set(dados.estabelecimentos)
    ficha = {"cruzamento": cruzamento["id"], "metrica": nome, **medida, **edicao, "coletado_em": dados.coletado_em,
             "colunas": {"codigo": "Código do município no IBGE, com 7 dígitos", nome: medida["rotulo"]},
             "fonte": fonte | {"licenca": base["licenca"], "valores_desde": modificado, "sha256": origem["sha256"]},
             "linhas": meta["linhas"], "zeros": sum(v[nome] == 0 for v in dados.estabelecimentos.values()),
             "ausentes": sorted(dtb - presentes), "fora_da_dtb": sorted(presentes - dtb),
             "ressalvas": ressalvas, "supressao": base["supressao"]}
    destino = saida / caminho
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(ficha, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    parte = buscadores.parte_metrica(nome, metrica, base, {"periodo": dados.posicao_em, "url": url})
    return {"bases": {base["id"]: base}, "metricas": {nome: metrica}, "cruzamentos_da_origem": [cruzamento],
            "fichas": {nome: ficha}, "partes": [parte], "distribuicao": _downloads(arquivo, caminho)}


COMPARECIMENTO = "comparecimento_presidente"
PRESIDENCIAIS = (2022, 2026)


def link_tse(codigo: str) -> str:
    pedido = f"v=1&p=m:{COMPARECIMENTO};t:n,{codigo};p:{PRESIDENCIAIS[0]},{PRESIDENCIAIS[-1]};g:barras"
    return (f'<p class="serie-link"><a href="../../{CAMINHO}#{escape(pedido)}">'
            f'Comparar o comparecimento no 1º turno para presidente{site.SETA}</a></p>')


def gravar_tse(dados: site_tse.DadosTse, municipios: list[dict], saida: Path, pasta: str, situacao: str) -> dict:
    """Recorte do primeiro turno já validado. Não cria linhas para municípios sem eleição nem para anos intermediários."""
    nome = COMPARECIMENTO
    meta = dados.arquivos[site_tse.VOTACAO]
    votacao, resumo = f"{pasta}/{site_tse.VOTACAO}", f"{pasta}/{site_tse.RESUMO}"
    bruto = (saida / votacao).read_bytes()
    if len(bruto) != meta["bytes"] or rede.sha256(bruto) != meta["sha256"] or rede.sha256((saida / resumo).read_bytes()) != dados.resumo_sha256:
        raise site_tse.ErroTse(f"{pasta}: a versão do TSE no site diverge da que as páginas mostram")

    base = dados.regras["base"] | {"publicacao": {"site": True}}
    fonte = {"orgao": base["orgao"], "pesquisa": base["nome"], "tabela": site_tse.PORTAL + "resultados-{periodo}",
             "acesso": {"tipo": "arquivo", "url": dados.regras["coleta"]["arquivos"]["detalhe"]["url"].replace("{ano}", "{periodo}")}}
    ressalvas = ["O comparecimento inclui o voto em trânsito. Não mede a população residente nem o total de votos válidos.",
                 "Ficam de fora os votos no exterior e as eleições suplementares. O TSE pode retotalizar os resultados após a coleta."]
    medida = {"rotulo": "Comparecimento no 1º turno para presidente", "unidade": "eleitores"}
    metrica = medida | {"tema": "eleicoes", "base": base["id"], "termo": "total", "genero": "m", "fonte": fonte, "ressalvas": ressalvas}
    arquivo, caminho = f"{PASTA_DAS_SERIES}/{nome}.parquet", f"{PASTA_DAS_SERIES}/{nome}.json"
    dtb, presentes = {m["codigo"] for m in municipios}, set(dados.votacao)
    anos, partes = {}, []
    # Municípios de origem segundo a nota territorial em catalogo/catalogo.yaml. Sem inferir transferências eleitorais.
    notas = [{"entre_eleicoes": True, "municipios": ["5106240", "5106307", "5107925", "5108501"],
              "ressalva": "Os limites municipais mudaram entre as eleições com o desmembramento de Boa Esperança do Norte (MT)."}]
    for ano in PRESIDENCIAIS:
        regra = dados.regras["eleicoes"][ano]
        detalhe = dados.fontes[str(ano)]["detalhe"]
        sem = {c: motivo for c, motivo in regra["sem_eleicao"].items() if c in presentes}
        anos[str(ano)] = detalhe | {"data": regra["turnos"][1]["data"], "ultima_totalizacao": dados.totalizacoes[ano],
                                   "municipios_com_valor": len(presentes) - len(sem), "sem_eleicao": sem, "coletado_em": dados.coletado_em}
        notas.extend({"anos": [ano], "municipios": [c], "ressalva": motivo} for c, motivo in sem.items())
        origem = fonte | {"tabela": fonte["tabela"].format(periodo=ano)}
        partes.append(buscadores.parte_metrica(nome, metrica | {"fonte": origem}, base, {"periodo": str(ano), "url": detalhe["url"]}))

    linhas = []
    for codigo, por_eleicao in sorted(dados.votacao.items()):
        for ano in PRESIDENCIAIS:
            linha = por_eleicao.get((ano, 1, "presidente"))
            if linha is None and codigo in anos[str(ano)]["sem_eleicao"]:
                continue
            valor = linha and linha.get("comparecimento")
            if type(valor) is not int or valor < 0 or codigo in anos[str(ano)]["sem_eleicao"]:
                raise site_tse.ErroTse(f"Comparecimento presidencial inválido em {ano} para {codigo}")
            linhas.append((codigo, ano, valor))
    destino = saida / arquivo
    destino.parent.mkdir(parents=True, exist_ok=True)
    esquema = pa.schema([("codigo", pa.string()), ("ano", pa.int16()), ("comparecimento", pa.int32())])
    pq.write_table(pa.Table.from_arrays(list(zip(*linhas)), schema=esquema), destino, compression="NONE", use_dictionary=["codigo", "ano"])
    bruto = destino.read_bytes()
    edicao = {"arquivo": arquivo, "parquet_bytes": len(bruto), "parquet_sha256": rede.sha256(bruto)}
    cruzamento = {"id": "tse_" + nome, "base": base["id"], "dimensoes": ["municipio"], "tempo": "ano", "metricas": [nome],
                  "anos": {"primeiro": PRESIDENCIAIS[0], "coletados": list(PRESIDENCIAIS)}, "eleicoes": True, "notas": notas,
                  "ficha": caminho, "mantida": situacao == "mantido", **edicao}
    tabela = dados.fontes["correspondencia"]["tabela"]
    alterado = max(pipeline_tse.modificado(o["last_modified"]) for o in [tabela, *anos.values()]).strftime("%Y-%m-%dT%H:%M:%SZ")
    ficha = {"cruzamento": cruzamento["id"], "metrica": nome, **medida, **edicao, "coletado_em": dados.coletado_em,
             "colunas": {"codigo": "Código IBGE de 7 dígitos", "ano": "Ano da eleição", "comparecimento": medida["rotulo"]},
             "filtro": {"cargo": "presidente", "turno": 1}, "anos": anos,
             "fonte": fonte | {"licenca": base["licenca"], "valores_desde": alterado, "correspondencia": tabela},
             "resumo": {"arquivo": resumo, "sha256": dados.resumo_sha256}, "votacao": {"arquivo": votacao, **meta},
             "alteracao": "Seleção do comparecimento por município no primeiro turno para presidente em 2022 e 2026, sem somar cargos ou turnos.",
             "ausentes": sorted(dtb - presentes), "fora_da_dtb": sorted(presentes - dtb),
             "ressalvas": ressalvas + dados.regras["ressalvas"], "supressao": base["supressao"]}
    bruto = (json.dumps(ficha, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode()
    (saida / caminho).write_bytes(bruto)
    cruzamento.update(ficha_bytes=len(bruto), ficha_sha256=rede.sha256(bruto))
    return {"bases": {base["id"]: base}, "metricas": {nome: metrica}, "cruzamentos_da_origem": [cruzamento],
            "fichas": {nome: ficha}, "partes": partes, "distribuicao": _downloads(arquivo, caminho)}


def alterado_em(coleta: dict, ficha: dict | None = None, pib: dict | None = None, ppm: dict | None = None, escolas: dict | None = None,
                cnes: dict | None = None, tse: dict | None = None) -> str:
    """Data da última mudança dos dados usados pela página de consulta, para o sitemap e o JSON-LD."""
    fontes = coleta["fontes"]
    datas = [buscadores.desde(fontes["dtb"]), buscadores.desde(fontes["estimativa"])]
    fichas = [ficha] if ficha else []
    for grupo in (pib, ppm):
        if grupo:
            fichas.extend(grupo["fichas"].values())
    for f in fichas:
        datas.extend(buscadores.desde(a) for a in (f.get("anos") or {}).values())
    # O ano do Censo Escolar pode não ter data nenhuma guardada, e aí não conta.
    for f in (escolas["fichas"].values() if escolas else ()):
        datas.extend(buscadores.desde(a) for a in f["anos"].values() if a.keys() & {"valores_desde", "coletado_em"})
    if cnes:
        datas.append(cnes["fichas"][site_cnes.TOTAL]["fonte"]["valores_desde"])
    if tse:
        datas.append(tse["fichas"][COMPARECIMENTO]["fonte"]["valores_desde"])
    return max(datas)


def _downloads(arquivo: str, ficha: str | None = None) -> list[dict]:
    """A série e a ficha, para o JSON-LD."""
    return [{"@type": "DataDownload", "contentUrl": projeto.SITE + caminho, "encodingFormat": formato} for caminho, formato in (
        (arquivo, "application/vnd.apache.parquet"), (ficha or Path(arquivo).with_suffix(".json").as_posix(), "application/json"))]


def _juntar(nomes: list[str]) -> str:
    return nomes[0] if len(nomes) == 1 else f"{', '.join(nomes[:-1])} e {nomes[-1]}"


def _dados_consulta(catalogo: dict, publicado: dict, coleta: dict, ficha: dict | None, pib: dict | None, ppm: dict | None,
                    escolas: dict | None, cnes: dict | None, tse: dict | None, rotulo: str, descricao: str) -> dict:
    fontes, bases, metricas = coleta["fontes"], catalogo["bases"], catalogo["metricas"]
    cruzamento = _serie(publicado)
    metrica_id = cruzamento["metricas"][0] if cruzamento else "populacao_estimada"
    metrica = metricas[metrica_id]
    fonte_est = fontes["estimativa"]
    distribuicao = []
    if cruzamento and ficha and ficha.get("anos"):
        anos = sorted(ficha["anos"], key=int)
        periodo = f"{anos[0]}/{anos[-1]}" if len(anos) > 1 else anos[0]
        fonte_est = fonte_est | {"periodo": periodo}
        distribuicao += _downloads(cruzamento["arquivo"])
    partes = [
        buscadores.parte_dtb(bases["ibge_dtb"], fontes["dtb"]),
        buscadores.parte_metrica(metrica_id, metrica, bases[metrica["base"]], fonte_est),
    ]
    for grupo in (pib, ppm):
        if not grupo:
            continue
        for c in grupo["cruzamentos_da_origem"]:
            nome = c["metricas"][0]
            medida, anos = grupo["metricas"][nome], list(grupo["fichas"][nome]["anos"])
            url = medida["fonte"]["acesso"]["url"].format(municipio="all", periodo=",".join(anos))
            partes.append(buscadores.parte_metrica(nome, medida, grupo["bases"][c["base"]],
                                                   {"periodo": f"{anos[0]}/{anos[-1]}", "url": url}))
            distribuicao += _downloads(c["arquivo"], c.get("ficha"))
    for grupo in (escolas, cnes, tse):
        if grupo:
            partes += grupo["partes"]
            distribuicao += grupo["distribuicao"]
    return buscadores.dataset(
        f"{rotulo} por município" + ("" if cnes else " e ano"), descricao, CAMINHO, alterado_em(coleta, ficha, pib, ppm, escolas, cnes, tse), buscadores.BRASIL, partes,
        ["consulta", "municípios", "população", *(["PIB"] if pib else []), *(ppm["metricas"] if ppm else []),
         *(["escolas", "Censo Escolar", "INEP"] if escolas else []), *(["CNES", "saúde"] if cnes else []),
         *(["TSE", "eleições"] if tse else []), "série histórica", "IBGE", "Brasil", "dados públicos"],
        distribuicao)


def pagina(catalogo: dict, coleta: dict, ficha: dict | None = None, pib: dict | None = None, ppm: dict | None = None,
           escolas: dict | None = None, cnes: dict | None = None, tse: dict | None = None) -> str:
    """A população vem antes das séries isoladas: é o título, e a consulta começa por ela."""
    publicado = catalogo_publicado(catalogo)
    cruzamento = _serie(publicado)
    rotulo = publicado["metricas"][cruzamento["metricas"][0]]["rotulo"] if cruzamento else "Consulta"
    nomes = [rotulo]
    for grupo in (pib, ppm, escolas, cnes, tse):
        if grupo:
            publicado["bases"] |= grupo["bases"]
            publicado["metricas"] |= grupo["metricas"]
            publicado["cruzamentos_da_origem"] += grupo["cruzamentos_da_origem"]
            if grupo is pib or grupo is ppm:
                nomes.extend(m["rotulo"] for m in grupo["metricas"].values())
    do_inep = [m["rotulo"][0].lower() + m["rotulo"][1:] for m in escolas["metricas"].values()] if escolas else []
    rotulos = _juntar(nomes + do_inep + (["estabelecimentos de saúde ativos"] if cnes else [])
                      + (["comparecimento no 1º turno para presidente"] if tse else []))
    # As escolas são do Inep: a descrição não pode atribuí-las ao IBGE.
    quem = f"{_juntar(nomes)} pelo IBGE" + (f" e {_juntar(do_inep)} pelo Inep" if do_inep else "")
    descricao = (f"{quem}, por município e ano, em gráfico e tabela, com fonte, período, data da coleta "
                 "e as ressalvas de cada consulta. O estado fica no endereço, para compartilhar.")
    if cnes:
        dia = site_cnes._barras(cnes["fichas"][site_cnes.TOTAL]["posicao_em"])
        descricao += f" Compare também os estabelecimentos de saúde ativos por município em {dia} (Ministério da Saúde, CNES)."
    if tse:
        descricao += " Compare o total de eleitores que compareceram no primeiro turno para presidente em 2022 e 2026 (TSE)."
    # O formato da posição deve chegar ao navegador junto da tela que o usa. Se um muda, os dois endereços mudam.
    versao = rede.sha256(b"\0".join((site.WEB / nome).read_bytes() for nome in PAR_DA_CONSULTA))[:16]
    cabeca = "".join(f'\n<script src="../{nome}{"?v=" + versao if nome in PAR_DA_CONSULTA else ""}" defer></script>' for nome in SCRIPTS)
    cabeca += '\n<link rel="stylesheet" href="../consulta.css">'
    corpo = f"""<header class="placa placa--consulta" id="conteudo">
<div class="placa__face">
<nav class="trilha" aria-label="Trilha"><a href="../">Brasil</a></nav>
<h1 class="placa__nome" id="titulo">{escape(rotulo)}</h1>
<p class="placa__lead" id="lead">Por município e ano, em gráfico e tabela, com a fonte e as ressalvas de cada número.</p>
<div id="pergunta"></div>
<div id="entendido"></div>
</div>
</header>
<main class="coluna" id="paineis">
<noscript><p class="nota">A consulta monta o gráfico no navegador e precisa de JavaScript. A população estimada de cada município está na página dele, a partir da <a href="../">página inicial</a>.</p></noscript>
</main>
<p class="sr-only" id="anuncio" aria-live="polite"></p>
<script type="application/json" id="catalogo">{_json_no_html(publicado)}</script>"""
    dados = _dados_consulta(catalogo, publicado, coleta, ficha, pib, ppm, escolas, cnes, tse, rotulos, descricao)
    return site.pagina(f"Consulta · {site.NOME}", descricao, "../", corpo, rodape(coleta),
                       endereco=CAMINHO, dados=dados, cabeca_extra=cabeca)
