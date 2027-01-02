"""Site estático: página inicial com busca, uma página por UF e uma por município, e o sitemap.

Tudo funciona sem JavaScript, menos a busca por nome, que só aparece quando o script carrega.
Os links internos são relativos, porque o site mora numa subpasta do GitHub Pages. O endereço
absoluto, usado no link canônico, no Open Graph, no JSON-LD e no sitemap, vem de projeto.yaml.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import unicodedata
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from . import buscadores, isoladas, projeto
from .saidas import saida_segura

WEB = Path(__file__).resolve().parent.parent / "web"
NOME = projeto.NOME
PARQUET = "dados/ibge/populacao.parquet"
MANIFESTO_IBGE = f"{projeto.REPOSITORIO}/blob/main/manifesto/ibge.json"
# O Brasil não tem horário de verão desde 2019; o horário de Brasília é UTC−3 fixo.
BRASILIA = timezone(timedelta(hours=-3))


def numero(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def data(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}"


def _momento(iso: str) -> datetime:
    return datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(BRASILIA)


def data_hora(iso: str) -> str:
    return _momento(iso).strftime("%d/%m/%Y, %H:%M") + " (Brasília)"


def dia(iso: str) -> str:
    """Só a data, no horário de Brasília: 02:36 UTC de 08/11 ainda é 07/11."""
    return _momento(iso).strftime("%d/%m/%Y")


def megabytes(n: int) -> str:
    return f"{n / 1e6:.1f}".replace(".", ",") + " MB"


def ordem(nome: str) -> str:
    sem_acento = unicodedata.normalize("NFD", nome)
    return "".join(c for c in sem_acento if unicodedata.category(c) != "Mn").casefold()


MARCAS = {
    "ok": '<svg class="marca" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 8.5l3 3 7-7" /></svg>',
    "falhou": '<svg class="marca" viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" /></svg>',
    "pendente": '<svg class="marca" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 8h10" /></svg>',
}
SETA = '<svg class="seta" viewBox="0 0 16 16" aria-hidden="true"><path d="M5 3l5 5-5 5" /></svg>'


def rodape(coleta: dict) -> str:
    d = coleta["fontes"]["dtb"]
    return (f"Municípios da Divisão Territorial Brasileira {d['periodo']} do IBGE, com data-base em {data(d['data_base'])}. "
            f"Dados coletados em {data_hora(coleta['coletado_em'])}. Cada número tem a fonte e o método logo abaixo dele.")


def pagina(titulo: str, descricao: str, raiz: str, corpo: str, nota: str, script: bool = False,
           endereco: str | None = None, dados: dict | None = None, outro_script: str | None = None,
           cabeca_extra: str = "") -> str:
    """`endereco` é o caminho da página dentro do site; sem ele, a página não tem link canônico nem Open Graph."""
    cabeca = f'\n<script src="{raiz}busca.js" defer></script>' if script else ""
    if outro_script:
        cabeca += f'\n<script src="{raiz}{outro_script}" defer></script>'
    cabeca += cabeca_extra
    if endereco is not None:
        url = escape(projeto.SITE + endereco)
        cabeca += (f'\n<link rel="canonical" href="{url}">'
                   '\n<meta property="og:type" content="website">'
                   f'\n<meta property="og:site_name" content="{NOME}">'
                   '\n<meta property="og:locale" content="pt_BR">'
                   f'\n<meta property="og:title" content="{escape(titulo)}">'
                   f'\n<meta property="og:description" content="{escape(descricao)}">'
                   f'\n<meta property="og:url" content="{url}">')
    if dados is not None:
        cabeca += "\n" + buscadores.script(dados)
    return f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(titulo)}</title>
<meta name="description" content="{escape(descricao)}">
<meta name="color-scheme" content="light dark">
<link rel="preload" href="{raiz}fontes/overpass-latin-wght-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="{raiz}estilo.css">{cabeca}
</head>
<body>
<a class="pular" href="#conteudo">Pular para o conteúdo</a>
<div class="barra"><a class="marca-site" href="{raiz}">{NOME}</a><a href="{raiz}#estados">Estados</a></div>
{corpo}
<footer class="rodape">
<p>{escape(nota)}</p>
<p><a href="{projeto.REPOSITORIO}">Código aberto</a>, sob licença MIT. <a href="{projeto.REPOSITORIO}/tree/main/manifesto">Manifesto das coletas</a>.</p>
</footer>
</body>
</html>
"""


# Fonte da coleta de cada métrica com link exato conferido; o campo do município tem o nome da métrica.
FONTE_DA_METRICA = {"populacao_estimada": "estimativa", "populacao_censo": "censo"}


def conferencias(links: dict | None, coleta: dict, catalogo: dict) -> dict:
    """Por métrica, a última conferência dos links e se ela vale para o que o site mostra agora.

    A conferência roda depois da publicação, sobre a coleta daquele dia, e a página seguinte pode mostrar
    outro período (a estimativa de um ano novo) ou outro valor (uma revisão). Ela só vale se cada link da
    amostra for o que a página mostra hoje, com o mesmo período, e se o valor conferido for o publicado
    hoje. Se não, fica pendente até a conferência seguinte, com o motivo.
    """
    saida = {}
    for nome, item in ((links or {}).get("metricas") or {}).items():
        if nome not in FONTE_DA_METRICA:
            continue
        fonte_coleta = coleta["fontes"][FONTE_DA_METRICA[nome]]
        periodo = fonte_coleta["periodo"]
        acesso = catalogo["metricas"][nome]["fonte"]["acesso"]
        if acesso["tipo"] == "arquivo":
            alvo = fonte_coleta["url"] if fonte_coleta["url"].endswith(".ods") else acesso["url"].format(periodo=periodo)
            esperada = lambda codigo, _alvo=alvo: _alvo
        else:
            modelo = acesso["url"]
            esperada = lambda codigo, _m=modelo, _p=periodo: _m.format(municipio=codigo, periodo=_p)
        valores = {m["codigo"]: m[nome] for m in coleta["municipios"]}
        amostra = item["amostra"]
        pendente = None
        if any(a.get("url") != esperada(a.get("codigo", "")) for a in amostra):
            pendente = f"foi feita com outro link ou outro período, não com o de {periodo} que esta página mostra"
        elif any("publicado" not in a or a["publicado"] != valores.get(a["codigo"]) for a in amostra):
            pendente = "foi feita com valores diferentes dos que o site mostra hoje"
        saida[nome] = {"quando": data(links["conferido_em"]), "pendente": pendente, "total": len(amostra),
                       "certos": sum(1 for a in amostra if a["ok"]), "tabela": bool(item["tabela"]["ok"]),
                       "tipo": acesso["tipo"], "por_codigo": {a["codigo"]: bool(a["ok"]) for a in amostra}}
    return saida


def _conferencia(conferidas: dict | None, metrica: str, codigo: str) -> str:
    """Resumo da última conferência dos links desta métrica (conferencias), com marca e texto, não só cor."""
    if not conferidas or metrica not in conferidas:
        return f'<p class="estado">{MARCAS["pendente"]}Link ainda sem conferência registrada.</p>'
    item = conferidas[metrica]
    if item["pendente"]:
        texto = f"Conferência pendente: a de {item['quando']} {item['pendente']}."
        return f'<p class="estado">{MARCAS["pendente"]}{escape(texto)}</p>'
    estado = "ok" if item["certos"] == item["total"] and item["tabela"] else "falhou"
    if item.get("tipo") == "arquivo":
        onde, indice = "a planilha oficial", "a pasta oficial"
    else:
        onde, indice = "o link exato", "a tabela"
    texto = (f"Em {item['quando']}, {onde} devolveu o valor publicado em {item['certos']} de {item['total']} "
             f"municípios sorteados, e {indice} {'respondeu' if item['tabela'] else 'não respondeu'}.")
    if codigo in item["por_codigo"]:
        texto += " Este município estava na amostra" + (" e conferiu." if item["por_codigo"][codigo] else ", e o link falhou.")
    return f'<p class="estado estado--{estado}">{MARCAS[estado]}{escape(texto)}</p>'


# O catálogo escreve as ressalvas sem dizer onde fica cada número na tela; a página de município diz onde.
# Na placa dela, o Censo 2022 vem logo abaixo da estimativa.
NA_PAGINA_DO_MUNICIPIO = {"A contagem mais recente é a do Censo 2022.": "A contagem mais recente é a do Censo 2022, logo abaixo."}


def na_pagina_do_municipio(ressalva: str) -> str:
    for frase, completa in NA_PAGINA_DO_MUNICIPIO.items():
        if ressalva.endswith(frase):
            return ressalva[: -len(frase)] + completa
    return ressalva


def _fonte(metrica: dict, nome: str, fonte: dict, m: dict, links: dict | None, extras: list[str] = ()) -> str:
    f = metrica["fonte"]
    if f["acesso"]["tipo"] == "arquivo":
        url = fonte["url"] if fonte["url"].endswith(".ods") else f["acesso"]["url"].format(periodo=fonte["periodo"])
        arquivo_nome = url.rsplit("/", 1)[-1]
        acesso_html = (f'<a href="{escape(url)}">Planilha oficial ({escape(arquivo_nome)})</a>, em .ods. '
                       f'<a href="{escape(f["tabela"])}">Pasta oficial</a> no IBGE.')
        origem_arquivo = (escape(fonte["url"].rsplit("/", 1)[-1]) if fonte["url"].endswith(".ods")
                          else "Resposta da API para todos os municípios")
    else:
        url = f["acesso"]["url"].format(municipio=m["codigo"], periodo=fonte["periodo"])
        acesso_html = (f'<a href="{escape(url)}">Valor exato deste município</a>, na API da SIDRA, em JSON. '
                       f'<a href="{escape(f["tabela"])}">Tabela completa</a>, para escolher outro município ou período.')
        origem_arquivo = "Resposta da API para todos os municípios"
    if fonte["origem"] == "release":
        coleta = (f"Partição fechada, guardada na Release <a href=\"{projeto.REPOSITORIO}/releases/tag/ibge-censo-2022\">"
                  f"ibge-censo-2022</a>. Coletada da fonte em {escape(data_hora(fonte['coletado_em']))}")
        if fonte.get("conferido_com_a_fonte_em"):
            coleta += f" e conferida de novo em {escape(data_hora(fonte['conferido_com_a_fonte_em']))}, sem mudança"
        coleta += "."
    else:
        coleta = f"{escape(data_hora(fonte['coletado_em']))}."
    ressalvas = "".join(f"<li>{escape(na_pagina_do_municipio(r))}</li>" for r in [*extras, *metrica["ressalvas"]])
    return f"""<section class="fonte__bloco" aria-labelledby="f-{nome}">
<h3 id="f-{nome}">{escape(metrica['rotulo'])}</h3>
<dl class="ficha">
<dt>Órgão e pesquisa</dt><dd>{escape(f['orgao'])}, {escape(f['pesquisa'])}.</dd>
<dt>Acesso</dt><dd>{acesso_html}</dd>
<dt>Período de referência</dt><dd>{escape(fonte['periodo'])}</dd>
<dt>Coleta</dt><dd>{coleta}</dd>
<dt>Arquivo usado</dt><dd>{origem_arquivo}, {escape(megabytes(fonte['bytes']))}. SHA-256 <code class="hash">{escape(fonte['sha256'])}</code></dd>
<dt>Ressalvas</dt><dd><ul>{ressalvas}</ul></dd>
<dt>Conferência do link</dt><dd>{_conferencia(links, nome, m['codigo'])}</dd>
</dl>
</section>"""


def _fonte_dtb(base: dict, fonte: dict) -> str:
    """Bloco da lista de municípios: de onde vêm código, nome e UF."""
    ressalvas = "".join(f"<li>{escape(r)}</li>" for r in base["ressalvas"])
    pasta = fonte["url"].rsplit("/", 2)[0] + "/"
    return f"""<section class="fonte__bloco" aria-labelledby="f-municipio">
<h3 id="f-municipio">Código, nome e UF do município</h3>
<dl class="ficha">
<dt>Órgão e pesquisa</dt><dd>{escape(base['orgao'])}, {escape(base['nome'])} {escape(fonte['periodo'])}.</dd>
<dt>Acesso</dt><dd><a href="{escape(fonte['url'])}">Arquivo da DTB {escape(fonte['periodo'])}</a>, em .zip, com a planilha <code>{escape(fonte['planilha'])}</code>. <a href="{escape(pasta)}">Todas as edições</a>, uma pasta por ano.</dd>
<dt>Data-base</dt><dd>{escape(data(fonte['data_base']))}, como informa a própria planilha</dd>
<dt>Coleta</dt><dd>{escape(data_hora(fonte['coletado_em']))}.</dd>
<dt>Arquivo usado</dt><dd>{escape(fonte['url'].rsplit('/', 1)[1])}, {escape(megabytes(fonte['bytes']))}. SHA-256 <code class="hash">{escape(fonte['sha256'])}</code></dd>
<dt>Ressalvas</dt><dd><ul>{ressalvas}</ul></dd>
</dl>
</section>"""


def _linha(rotulo: str, valor: int | None, classe: str = "") -> str:
    numero_ou_ausencia = (f'<dd><data value="{valor}">{numero(valor)}</data></dd>' if valor
                          else '<dd class="ausente">sem dado</dd>')
    return f'<div class="placa__linha{classe}"><dt>{escape(rotulo)}</dt>{numero_ou_ausencia}</div>'


# Revisões da estimativa: o IBGE muda um valor já publicado para o mesmo período.

def revisoes(estimativa: dict) -> tuple[dict[str, dict], dict | None]:
    """Última revisão que alcançou cada município, e a última sem detalhe por município, que alcança todos."""
    por_codigo, geral = {}, None
    for evento in estimativa.get("revisoes") or []:
        if evento.get("municipios") is None:
            geral = evento
        else:
            for item in evento["municipios"]:
                por_codigo[item["codigo"]] = evento
    return por_codigo, geral


def revisao_do_municipio(codigo: str, por_codigo: dict, geral: dict | None) -> dict | None:
    candidatos = [e for e in (por_codigo.get(codigo), geral) if e]
    return max(candidatos, key=lambda e: e["detectada_em"]) if candidatos else None


def texto_revisao(evento: dict, periodo: str, codigo: str) -> str:
    quando = dia(evento["detectada_em"])
    if evento.get("municipios") is None:
        return (f"Revisado pelo IBGE. A coleta de {quando} encontrou valores diferentes dos que o IBGE informava antes "
                f"para a estimativa de {periodo}, mas não conseguiu identificar quais municípios mudaram. "
                f"Por isso o aviso aparece em todas as páginas.")
    item = next(i for i in evento["municipios"] if i["codigo"] == codigo)
    if item["depois"] is None:
        return (f"Revisado pelo IBGE. Na coleta de {quando}, a origem deixou de trazer este município na estimativa "
                f"de {periodo}, que antes tinha valor. O valor anterior está no manifesto das coletas.")
    if item["antes"] is None:
        return (f"Revisado pelo IBGE. Na coleta de {quando}, a origem passou a trazer este município na estimativa "
                f"de {periodo}, que antes não tinha valor.")
    return (f"Revisado pelo IBGE. A coleta de {quando} encontrou, para a estimativa de {periodo}, um valor diferente "
            f"do que o IBGE informava antes. O valor anterior está no manifesto das coletas.")


def alteracao_municipio(fontes: dict, evento: dict | None, educacao=None, pib=None, agropecuaria=None, cnes=None, sim_sinasc=None, tse=None,
                        siconfi=None, inpe=None) -> str:
    """Data da última mudança nos valores que a página do município mostra. `educacao`, `pib`, `agropecuaria`, `cnes`,
    `sim_sinasc`, `tse`, `siconfi` e `inpe` são os dados publicados; os de um build local não entram, para o sitemap não mudar."""
    est = fontes["estimativa"]
    datas = [buscadores.desde(fontes["dtb"]), buscadores.desde(fontes["censo"]),
             est.get("periodo_desde") or buscadores.desde(est)]
    if evento:
        datas.append(evento["detectada_em"])
    if educacao is not None:
        from . import site_educacao
        if alt_edu := site_educacao.ultima_alteracao(educacao):
            datas.append(alt_edu)
    if pib is not None:
        from . import site_pib
        if alt_pib := site_pib.ultima_alteracao(pib):
            datas.append(alt_pib)
    if agropecuaria is not None:
        from . import site_agropecuaria
        datas.append(site_agropecuaria.ultima_alteracao(agropecuaria))
    if cnes is not None:
        from . import site_cnes
        datas.append(site_cnes.ultima_alteracao(cnes))
    if sim_sinasc is not None:
        from . import site_sim_sinasc
        datas.append(site_sim_sinasc.ultima_alteracao(sim_sinasc))
    if tse is not None:
        from . import site_tse
        datas.append(site_tse.ultima_alteracao(tse))
    if siconfi is not None:
        from . import site_siconfi
        datas.append(site_siconfi.ultima_alteracao(siconfi))
    if inpe is not None:
        from . import site_inpe
        datas.append(site_inpe.ultima_alteracao(inpe))
    return max(datas)


def _dados_municipio(m: dict, coleta: dict, catalogo: dict, alterado_em: str) -> dict:
    fontes, metricas, bases = coleta["fontes"], catalogo["metricas"], catalogo["bases"]
    partes = [buscadores.parte_dtb(bases["ibge_dtb"], fontes["dtb"], m)]
    mostra = []
    for chave, fonte, texto in (("populacao_estimada", fontes["estimativa"], f"população estimada pelo IBGE para {fontes['estimativa']['periodo']}"),
                                ("populacao_censo", fontes["censo"], "população do Censo 2022")):
        if m[chave]:
            metrica = metricas[chave]
            partes.append(buscadores.parte_metrica(chave, metrica, bases[metrica["base"]], fonte, m))
            mostra.append(texto)
    onde = f"{m['nome']} ({m['uf']})"
    nome = f"População de {onde}" if mostra else f"{onde} na Divisão Territorial Brasileira"
    descricao = (f"Dados oficiais de {m['nome']} ({m['uf_nome']}), código IBGE {m['codigo']}"
                 + (": " + " e ".join(mostra) if mostra else ", na lista de municípios do IBGE")
                 + ", com fonte, período de referência e data da coleta de cada número.")
    return buscadores.dataset(nome, descricao, f"municipio/{m['codigo']}/", alterado_em, buscadores.lugar_municipio(m),
                              partes, [m["nome"], m["uf_nome"], "população", "IBGE", "município", "dados públicos"])


# O HTML dispensa o fechamento de célula e de linha de tabela quando o que vem depois já as encerra.
_FIM_DE_CELULA = re.compile(r"</t[dh]>\s*(?=<t[dh]\b|</tr>)")
_FIM_DE_LINHA = re.compile(r"</tr>\s*(?=<tr\b|</t(?:head|body|foot)>)")


def sem_fechos(html: str) -> str:
    """O mesmo documento sem os `</td>`, `</th>` e `</tr>` que o padrão do HTML declara opcionais, e sem o espaço entre linhas e células, que
    não aparece. O navegador monta as mesmas tabelas. São cerca de 10 KB por página de município, que tem mais de mil células."""
    return _FIM_DE_LINHA.sub("", _FIM_DE_CELULA.sub("", html))


# Cada assunto da página de município é uma seção com um só título deste nível, e é ele que tem a âncora.
_TITULO_DE_SECAO = re.compile(r'<h2 id="([\w-]+)">(.*?)</h2>')


def com_indice(secoes: str) -> str:
    """As seções da página de município com o índice por assunto na frente, montado a partir delas: base fora da página não deixa link.
    O título de cada uma passa a receber o foco do link, sem entrar na ordem do Tab. Com uma seção só, ou nenhuma, nada muda."""
    titulos = _TITULO_DE_SECAO.findall(secoes)
    if len(titulos) < 2:
        return secoes
    itens = "".join(f'<li><a href="#{ancora}">{titulo}</a></li>' for ancora, titulo in titulos)
    return (f'\n<nav class="assuntos" aria-label="Assuntos desta página"><ul>{itens}</ul></nav>'
            + _TITULO_DE_SECAO.sub(r'<h2 id="\1" tabindex="-1">\2</h2>', secoes))


def pagina_municipio(m: dict, coleta: dict, catalogo: dict, links: dict | None,
                     revisao: dict | None = None, alterado_em: str | None = None, sih: dict | None = None,
                     serie: dict | None = None, educacao=None, pib=None, agropecuaria=None, cnes=None, sim_sinasc=None,
                     siconfi=None, tse=None, inpe=None, comparar_tse=False) -> str:
    """`links` é o resultado de conferencias(), já comparado com o que a página mostra. `sih` são os dados do
    build local com --sih-local (site_sih.carregar); sem eles, a página não tem SIH. `serie` é o link para a
    consulta da série do município (site_consulta.links_da_serie); sem ele, a página fica como era. `educacao` são os
    dados de --educacao ou de --educacao-local (site_educacao.carregar); sem eles, a página não tem educação. `pib` são
    os de --pib ou de --pib-local (site_pib.carregar); sem eles, a página não tem PIB. `agropecuaria` são os de
    --agropecuaria ou de --agropecuaria-local (site_agropecuaria.carregar); sem eles, a página não tem agropecuária. `cnes` são
    os de --cnes ou de --cnes-local (site_cnes.carregar); sem eles, a página não tem leitos nem estabelecimentos de saúde.
    `sim_sinasc` são os de --sim-sinasc ou de --sim-sinasc-local (site_sim_sinasc.carregar); sem eles, a página não tem óbitos nem
    nascidos vivos. `siconfi` são os de --siconfi ou de --siconfi-local (site_siconfi.carregar); sem eles, a página não tem finanças públicas.
    `tse` são os de --tse ou de --tse-local (site_tse.carregar); sem eles, a página não tem eleições. `inpe` são os de --inpe ou de
    --inpe-local (site_inpe.carregar); sem eles, a página não tem desmatamento nem focos de queimada."""
    fontes, metricas = coleta["fontes"], catalogo["metricas"]
    est, censo = fontes["estimativa"], fontes["censo"]
    linhas = [_linha(f"Estimativa {est['periodo']}", m["populacao_estimada"], " placa__linha--principal"),
              _linha("Censo 2022", m["populacao_censo"])]
    faltam = [nome for nome, valor in ((f"A estimativa de {est['periodo']}", m["populacao_estimada"]),
                                       ("O Censo 2022", m["populacao_censo"])) if not valor]
    avisos = "".join(f'<p class="nota">{escape(f)} não traz dado para este município. A ausência não é zero.</p>'
                     for f in faltam)
    extras = []
    # Vale também quando o valor saiu da estimativa: a página passa a mostrar "sem dado" e precisa dizer por quê.
    if revisao:
        avisos += (f'<p class="nota">{escape(texto_revisao(revisao, est["periodo"], m["codigo"]))} '
                   f'<a href="{MANIFESTO_IBGE}">Ver no manifesto</a>.</p>')
        extras.append(f"Revisado pelo IBGE: a mudança foi detectada na coleta de {dia(revisao['detectada_em'])}.")
    secao_sih = fonte_sih = secao_educacao = fonte_educacao = secao_pib = fonte_pib = secao_agro = fonte_agro = ""
    secao_cnes = fonte_cnes = secao_vitais = fonte_vitais = secao_siconfi = fonte_siconfi = secao_tse = fonte_tse = ""
    secao_inpe = fonte_inpe = ""
    if serie is not None:
        from . import site_consulta
        avisos += site_consulta.link_do_municipio(serie)
    if sih is not None:
        from . import site_sih
        secao_sih, fonte_sih = "\n" + site_sih.secao(m, sih, coleta), "\n" + site_sih.fonte(sih, coleta)
    if cnes is not None:
        from . import site_cnes
        secao_cnes, fonte_cnes = "\n" + site_cnes.secao(m, cnes), "\n" + site_cnes.fonte(cnes, coleta)
    if sim_sinasc is not None:
        from . import site_sim_sinasc
        secao_vitais, fonte_vitais = "\n" + site_sim_sinasc.secao(m, sim_sinasc), "\n" + site_sim_sinasc.fonte(sim_sinasc, coleta)
    if educacao is not None:
        from . import site_educacao
        secao_educacao, fonte_educacao = "\n" + site_educacao.secao(m, educacao), "\n" + site_educacao.fonte(educacao, coleta)
    if pib is not None:
        from . import site_pib
        secao_pib, fonte_pib = "\n" + site_pib.secao(m, pib), "\n" + site_pib.fonte(pib, coleta)
    if agropecuaria is not None:
        from . import site_agropecuaria
        secao_agro, fonte_agro = "\n" + site_agropecuaria.secao(m, agropecuaria), "\n" + site_agropecuaria.fonte(agropecuaria, coleta)
    if siconfi is not None:
        from . import site_siconfi
        secao_siconfi, fonte_siconfi = "\n" + site_siconfi.secao(m, siconfi), "\n" + site_siconfi.fonte(m, siconfi)
    if tse is not None:
        from . import site_tse
        secao_tse, fonte_tse = "\n" + site_tse.secao(m, tse, comparar_tse), "\n" + site_tse.fonte(tse)
    if inpe is not None:
        from . import site_inpe
        secao_inpe, fonte_inpe = "\n" + site_inpe.secao(m, inpe), "\n" + site_inpe.fonte(m, inpe)
    secoes = com_indice(f"{secao_sih}{secao_cnes}{secao_vitais}{secao_educacao}{secao_pib}{secao_agro}{secao_inpe}{secao_siconfi}{secao_tse}")
    corpo = f"""<header class="placa" id="conteudo">
<div class="placa__face">
<nav class="trilha" aria-label="Trilha"><a href="../../">Brasil</a> <span aria-hidden="true">/</span> <a href="../../uf/{m['uf'].lower()}/">{escape(m['uf_nome'])}</a></nav>
<h1 class="placa__nome">{escape(m['nome'])}</h1>
<p class="placa__sub"><span class="escudo" title="{escape(m['uf_nome'])}">{escape(m['uf'])}</span> Código IBGE {m['codigo']}</p>
<h2 class="placa__titulo">População, em pessoas</h2>
<dl class="placa__dados">
{''.join(linhas)}
</dl>
</div>
</header>
<main class="coluna">
{avisos}{secoes}
<details class="fonte">
<summary>Fonte e método{SETA}</summary>
{_fonte(metricas['populacao_estimada'], 'populacao_estimada', est, m, links, extras)}
{_fonte(metricas['populacao_censo'], 'populacao_censo', censo, m, links)}{fonte_sih}{fonte_cnes}{fonte_vitais}{fonte_educacao}{fonte_pib}{fonte_agro}{fonte_inpe}{fonte_siconfi}{fonte_tse}
{_fonte_dtb(catalogo['bases']['ibge_dtb'], fontes['dtb'])}
</details>
</main>"""
    descricao = f"{m['nome']} ({m['uf']}): população estimada pelo IBGE e Censo 2022, com fonte e método."
    alterado_em = alterado_em or alteracao_municipio(fontes, revisao, educacao)
    return pagina(f"{m['nome']} ({m['uf']}) · {NOME}", descricao, "../../", sem_fechos(corpo), rodape(coleta),
                  endereco=f"municipio/{m['codigo']}/", dados=_dados_municipio(m, coleta, catalogo, alterado_em),
                  outro_script="sih.js" if sih is not None else None)


def pagina_uf(uf: str, uf_nome: str, municipios: list[dict], coleta: dict, catalogo: dict) -> str:
    itens = "\n".join(f'<li><a href="../../municipio/{m["codigo"]}/">{escape(m["nome"])}</a></li>'
                      for m in sorted(municipios, key=lambda m: ordem(m["nome"])))
    corpo = f"""<header class="placa" id="conteudo">
<div class="placa__face">
<nav class="trilha" aria-label="Trilha"><a href="../../">Brasil</a></nav>
<h1 class="placa__nome">{escape(uf_nome)}</h1>
<p class="placa__sub"><span class="escudo">{escape(uf)}</span> {numero(len(municipios))} municípios</p>
</div>
</header>
<main class="coluna">
<ul class="municipios">
{itens}
</ul>
</main>"""
    base, dtb = catalogo["bases"]["ibge_dtb"], coleta["fontes"]["dtb"]
    endereco = f"uf/{uf.lower()}/"
    dados = buscadores.dataset(
        f"Municípios de {uf_nome}",
        f"Lista dos {numero(len(municipios))} municípios de {uf_nome} ({uf}) na Divisão Territorial Brasileira "
        f"{dtb['periodo']} do IBGE, com data-base em {data(dtb['data_base'])}, com o código IBGE e a página de cada um.",
        endereco, buscadores.desde(dtb), buscadores.lugar_uf(municipios[0]["codigo"][:2], uf_nome),
        [buscadores.parte_dtb(base, dtb, uf_nome=uf_nome)], [uf_nome, "municípios", "IBGE", "dados públicos"])
    return pagina(f"{uf_nome} · {NOME}", f"Os {len(municipios)} municípios de {uf_nome}, com dados do IBGE.", "../../",
                  corpo, rodape(coleta), endereco=endereco, dados=dados)


def _dados_brasil(coleta: dict, catalogo: dict) -> dict:
    fontes, metricas, bases = coleta["fontes"], catalogo["metricas"], catalogo["bases"]
    partes = [buscadores.parte_dtb(bases["ibge_dtb"], fontes["dtb"])]
    for chave, fonte in (("populacao_estimada", fontes["estimativa"]), ("populacao_censo", fontes["censo"])):
        partes.append(buscadores.parte_metrica(chave, metricas[chave], bases[metricas[chave]["base"]], fonte))
    n, dtb = len(coleta["municipios"]), fontes["dtb"]
    descricao = (f"Lista dos {numero(n)} municípios do Brasil na Divisão Territorial Brasileira {dtb['periodo']} do IBGE, "
                 f"com a população estimada para {fontes['estimativa']['periodo']} e a do Censo 2022, em Parquet e JSON, "
                 f"com fonte, período de referência e data da coleta de cada número.")
    distribuicao = [
        {"@type": "DataDownload", "contentUrl": projeto.SITE + PARQUET, "encodingFormat": "application/vnd.apache.parquet"},
        {"@type": "DataDownload", "contentUrl": projeto.SITE + "dados/municipios.json", "encodingFormat": "application/json"}]
    alterado_em = max(buscadores.desde(f) for f in fontes.values())
    return buscadores.dataset("Municípios do Brasil: lista e população", descricao, "", alterado_em, buscadores.BRASIL,
                              partes, ["municípios", "população", "IBGE", "Brasil", "dados públicos"], distribuicao)


def pagina_inicial(coleta: dict, catalogo: dict) -> str:
    municipios = coleta["municipios"]
    por_uf: dict[str, list[dict]] = {}
    for m in municipios:
        por_uf.setdefault(m["uf"], []).append(m)
    estados = "\n".join(
        f'<li><a href="uf/{uf.lower()}/"><span class="escudo">{uf}</span> <span class="estados__nome">{escape(lista[0]["uf_nome"])}</span>'
        f' <span class="estados__total">{numero(len(lista))}</span></a></li>'
        for uf, lista in sorted(por_uf.items(), key=lambda par: ordem(par[1][0]["uf_nome"])))
    # Só há consulta para abrir com a chave construtor de projeto.yaml ligada, que é a do site publicado.
    consulta = '\n<p class="placa__lead"><a href="consulta/">Comparar municípios</a></p>' if projeto.CONSTRUTOR else ""
    corpo = f"""<header class="placa placa--inicio" id="conteudo">
<div class="placa__face">
<h1 class="placa__nome">{NOME}</h1>
<p class="placa__lead">Dados oficiais dos {numero(len(municipios))} municípios do Brasil. Cada número diz de onde veio, quando foi coletado e como conferir na fonte.</p>{consulta}
<form class="busca" role="search" hidden>
<label for="busca">Buscar município pelo nome</label>
<input id="busca" type="search" autocomplete="off" spellcheck="false" placeholder="Ex.: Santos, ou Santos SP" aria-describedby="busca-aviso">
</form>
</div>
</header>
<main class="coluna">
<p id="busca-aviso" class="aviso" aria-live="polite"></p>
<ul id="resultados" class="resultados"></ul>
<h2 id="estados">Municípios por estado</h2>
<ul class="estados">
{estados}
</ul>
</main>"""
    return pagina(NOME, "Dados públicos oficiais de cada município brasileiro, com fonte e método em cada número.", "",
                  corpo, rodape(coleta), script=True, endereco="", dados=_dados_brasil(coleta, catalogo))


def pagina_404(nota: str) -> str:
    # O GitHub Pages serve este arquivo em qualquer pasta, então os caminhos são absolutos a partir do site.
    # Sem link canônico nem JSON-LD: o host responde 404, e a página não é para indexar.
    raiz = projeto.CAMINHO_DO_SITE
    corpo = f"""<header class="placa" id="conteudo"><div class="placa__face">
<h1 class="placa__nome">Página não encontrada</h1>
<p class="placa__lead">O endereço não existe. Os municípios estão na <a href="{raiz}">página inicial</a>, pela busca ou pela lista de estados.</p>
</div></header>"""
    return pagina(f"Página não encontrada · {NOME}", "Página não encontrada.", raiz, corpo, nota)


def parquet(municipios: list[dict], destino: Path) -> None:
    """Sem compressão: o host comprime em gzip, e o leitor do navegador dispensa descompressor."""
    tabela = pa.table({
        "codigo": pa.array([m["codigo"] for m in municipios], pa.string()),
        "nome": pa.array([m["nome"] for m in municipios], pa.string()),
        "uf": pa.array([m["uf"] for m in municipios], pa.string()),
        "populacao_estimada": pa.array([m["populacao_estimada"] for m in municipios], pa.int32()),
        "populacao_censo_2022": pa.array([m["populacao_censo"] for m in municipios], pa.int32()),
    })
    destino.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(tabela, destino, compression="NONE")


def populacao_por_ano(coleta: dict, catalogo: dict, saida: Path) -> list[str]:
    """A série da população por município e ano, quando a coleta a traz: o Parquet e, ao lado, um JSON com a
    fonte e a data de coleta de cada ano, as quebras e o motivo de não haver supressão.

    Uma linha por município e ano coletado. Município sem estimativa no ano fica com a população nula, nunca
    zero. `comparavel_desde` é o primeiro ano do trecho da série em que a linha está: valores com anos
    diferentes nessa coluna não se comparam, e quem lê só o arquivo vê a quebra em cada linha.
    """
    serie = coleta.get("populacao_por_ano")
    if not serie:
        return []
    cruzamento = next(c for c in catalogo["cruzamentos_da_origem"] if c["id"] == serie["cruzamento"])
    metrica_id = cruzamento["metricas"][0]
    metrica, base = catalogo["metricas"][metrica_id], catalogo["bases"][cruzamento["base"]]
    anos = sorted(serie["anos"], key=int)
    codigos = sorted(m["codigo"] for m in coleta["municipios"])
    linhas = [(codigo, int(ano), serie["valores"][ano].get(codigo), serie["anos"][ano]["comparavel_desde"])
              for codigo in codigos for ano in anos]
    tabela = pa.table({
        "codigo": pa.array([l[0] for l in linhas], pa.string()),
        "ano": pa.array([l[1] for l in linhas], pa.int16()),
        "populacao": pa.array([l[2] for l in linhas], pa.int32()),
        "comparavel_desde": pa.array([l[3] for l in linhas], pa.int16()),
    })
    destino = saida / cruzamento["arquivo"]
    destino.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(tabela, destino, compression="NONE")
    gravado = destino.read_bytes()
    fonte = metrica["fonte"]
    descricao = {
        "cruzamento": cruzamento["id"], "metrica": metrica_id, "rotulo": metrica["rotulo"], "unidade": metrica["unidade"],
        "arquivo": destino.name,
        # Do Parquet ao lado, para a consulta não juntar arquivos de coletas diferentes (web/consulta.js). O sha256 de cada ano é o do IBGE.
        "parquet_sha256": hashlib.sha256(gravado).hexdigest(), "parquet_bytes": len(gravado),
        "colunas": {
            "codigo": "Código do município no IBGE, com 7 dígitos",
            "ano": "Ano de referência da estimativa",
            "populacao": "População residente estimada, em pessoas. Nulo é município sem estimativa no ano, nunca zero",
            "comparavel_desde": "Primeiro ano do trecho da série em que a linha está. Valores com anos diferentes nesta "
                                "coluna não são comparáveis entre si: ver quebras"},
        "fonte": {"orgao": fonte["orgao"], "pesquisa": fonte["pesquisa"], "tabela": fonte["tabela"],
                  "valor_exato": fonte["acesso"]["url"], "atribuicao": base["licenca"]["atribuicao"],
                  "licenca": base["licenca"]["id"]},
        "coletado_em": serie["coletado_em"],
        "anos": {ano: {"url": serie["anos"][ano]["url"], "coletado_em": serie["anos"][ano]["coletado_em"],
                       "valores_desde": serie["anos"][ano]["valores_desde"], "sha256": serie["anos"][ano]["sha256"],
                       "bytes": serie["anos"][ano]["bytes"], "municipios_com_valor": serie["anos"][ano]["municipios"],
                       "municipios_sem_valor": len(serie["anos"][ano]["ausentes"]),
                       "comparavel_desde": serie["anos"][ano]["comparavel_desde"]} for ano in anos},
        "sem_dado": {"anos": cruzamento["anos"].get("sem_dado") or [], "ressalva": cruzamento["anos"].get("sem_dado_ressalva")},
        "quebras": [{"a_partir_de": q["a_partir_de"], "ressalva": q["ressalva"]}
                    | ({"documentos": q["documentos"]} if q.get("documentos") else {})
                    for q in cruzamento.get("quebras") or []],
        "notas": [{"anos": n["anos"], "municipios": n["municipios"], "ressalva": n["ressalva"]} for n in cruzamento.get("notas") or []],
        "supressao": {"aplica": False, "motivo": base["supressao"]["motivo"]},
    }
    ficha = destino.with_suffix(".json")
    ficha.write_text(json.dumps(descricao, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return [cruzamento["arquivo"], ficha.relative_to(saida).as_posix()]


def estimativa_publicada(corpo: bytes) -> dict[str, int]:
    """Estimativa por município no Parquet publicado: a coleta seguinte compara com ela para achar revisões."""
    tabela = pq.read_table(io.BytesIO(corpo), columns=["codigo", "populacao_estimada"]).to_pydict()
    return {c: v for c, v in zip(tabela["codigo"], tabela["populacao_estimada"]) if v is not None}


class ErroBuildLocal(RuntimeError):
    """Uma opção só para build local foi usada no CI."""


_REGRAS_BUILD_LOCAL = {
    "--sih-local": "o SIH segue publicacao.site do catálogo",
    "--construtor": "a página de consulta segue a chave construtor de projeto.yaml",
    "--educacao-local": "a educação segue publicacao.site de catalogo/educacao.yaml",
    "--pib-local": "o PIB segue publicacao.site de catalogo/pib.yaml",
    "--agropecuaria-local": "a agropecuária segue publicacao.site de catalogo/agropecuaria.yaml",
    "--cnes-local": "o CNES segue publicacao.site de catalogo/cnes.yaml",
    "--sim-sinasc-local": "os óbitos e nascidos vivos seguem publicacao.site de catalogo/sim_sinasc.yaml",
    "--siconfi-local": "as finanças públicas seguem publicacao.site de catalogo/siconfi.yaml",
    "--tse-local": "as eleições seguem publicacao.site de catalogo/tse.yaml",
    "--inpe-local": "o desmatamento e os focos de queimada seguem publicacao.site de catalogo/inpe.yaml",
}


class ErroDePublicacao(RuntimeError):
    """Pediram para publicar o que o catálogo não manda publicar."""


def exigir_build_local(opcao: str = "--sih-local") -> None:
    """Opções só para conferir no navegador, na máquina de quem desenvolve; no GitHub Actions, ou em qualquer CI,
    elas param para que o site publicado siga apenas o catálogo e projeto.yaml."""
    import os
    if os.environ.get("GITHUB_ACTIONS") or os.environ.get("CI"):
        regra = _REGRAS_BUILD_LOCAL.get(opcao, "o site publicado segue apenas o catálogo")
        raise ErroBuildLocal(f"{opcao} é só para build local: no CI, {regra}")


class ErroDeLimite(ValueError):
    """Um arquivo do site passou do limite do catálogo. O site não é publicado."""


def conferir_limites(saida: Path, limites: dict) -> dict:
    """Confere o tamanho sem compressão de cada página e de cada arquivo, e devolve os maiores.

    O erro lista todos os que passaram, do maior para o menor, com o caminho dentro do site.
    """
    pagina_max = int(limites["pagina_html_kb"] * 1000)
    arquivo_max = int(limites["arquivo_mib"] * 1024 * 1024)
    paginas, acima = [], []
    for caminho in sorted(saida.rglob("*")):
        if not caminho.is_file():
            continue
        tamanho, nome = caminho.stat().st_size, caminho.relative_to(saida).as_posix()
        if caminho.suffix == ".html":
            paginas.append((tamanho, nome))
            if tamanho > pagina_max:
                acima.append(f"{nome}: {numero(tamanho)} bytes, limite de página {numero(pagina_max)}")
        if tamanho > arquivo_max:
            acima.append(f"{nome}: {numero(tamanho)} bytes, limite de arquivo {numero(arquivo_max)}")
    if acima:
        raise ErroDeLimite(f"{len(acima)} arquivo(s) acima do limite do catálogo: " + "; ".join(sorted(acima, reverse=True)))
    paginas.sort(reverse=True)
    return {"paginas": len(paginas), "maior_pagina": paginas[0][1] if paginas else None,
            "maior_pagina_bytes": paginas[0][0] if paginas else 0, "limite_pagina_bytes": pagina_max}


def _resolver_isolada(regras_de, carregar, opcao: str, publica: str, publicar: Path | None, local: Path | None,
                      reprovadas: dict, mantidos: Path | None) -> tuple:
    """(dados para as páginas, situação, pasta no site) de uma das bases com catálogo próprio. A situação é "local",
    "publicado", "mantido" ou None. `regras_de` é o módulo com a chave de publicação, e `carregar`, quem lê e confere a pasta.

    Com a opção de publicar, se a base reprovou na coleta, a pasta dela não é lida: os dados são os da versão que está no
    site, que `manter` baixou e conferiu, ou nenhum, e aí as páginas saem sem ela. Os arquivos que foram mantidos, quem põe no
    site é isoladas.aplicar."""
    reprovou = regras_de.BASE in reprovadas
    if publicar is not None and local is not None:
        raise ErroDePublicacao(f"{opcao} e {opcao}-local não andam juntas: uma publica, a outra é só para conferir")
    if local is not None:
        exigir_build_local(f"{opcao}-local")
        return carregar(local), "local", None
    if publicar is None and not reprovou:
        return None, None, None
    regras = regras_de.carregar_regras()
    if not regras_de.publicar_no_site(regras):
        raise ErroDePublicacao(f"{opcao} publica {publica} tem publicacao: {{site: false}}. "
                               f"Para conferir no navegador, use {opcao}-local")
    pasta = regras_de.pasta_no_site(regras)
    if not reprovou:
        return carregar(publicar), "publicado", pasta
    if registro := isoladas.mantida(regras_de.BASE, mantidos):
        return carregar(Path(mantidos) / pasta, coletado_em=registro["coletado_em"]), "mantido", pasta
    return None, None, None


@saida_segura("site", "saida")
def construir(coleta: dict, catalogo: dict, saida: Path, links: dict | None = None, execucao: str = "local",
              google: str | None = projeto.GOOGLE_SEARCH_CONSOLE, sih_local: Path | None = None,
              reprovadas: dict | None = None, mantidos: Path | None = None, construtor: bool | None = None,
              educacao_local: Path | None = None, educacao: Path | None = None, pib_local: Path | None = None,
              pib: Path | None = None, agropecuaria_local: Path | None = None, agropecuaria: Path | None = None,
              cnes_local: Path | None = None, cnes: Path | None = None, sim_sinasc_local: Path | None = None,
              sim_sinasc: Path | None = None, siconfi_local: Path | None = None, tse_local: Path | None = None,
              tse: Path | None = None, siconfi: Path | None = None, inpe_local: Path | None = None, inpe: Path | None = None) -> dict:
    """O site inteiro. `sih_local`, `educacao_local`, `pib_local`, `agropecuaria_local`, `cnes_local`, `sim_sinasc_local`,
    `siconfi_local`, `tse_local` e `inpe_local` são pastas de execuções locais do SIH, da educação, do PIB, da agropecuária, do CNES, do
    SIM com o SINASC, do Siconfi, do TSE e do INPE, só para conferir no navegador enquanto ficam fora da publicação pelo catálogo: não mudam o catálogo nem o sitemap e param com erro no CI.

    `educacao` é a pasta das tabelas da educação para publicar: as páginas ganham a seção, e o site, os arquivos dela, que
    são a versão no ar da execução seguinte. Só com publicacao.site: true em catalogo/educacao.yaml, no CI ou fora dele. A página de
    consulta ganha a ficha das escolas da rede municipal, que aponta para esses arquivos.
    `pib` é a do PIB para publicar, com a mesma regra em catalogo/pib.yaml: a seção nas páginas e os dois arquivos no site, mais as séries
    que a página de consulta lê, tiradas dele.
    `agropecuaria` é a das lavouras e dos rebanhos, com a regra em catalogo/agropecuaria.yaml: a seção, os 27 arquivos e
    as fichas dos efetivos bovino e ovino para a consulta.
    `cnes` é a dos leitos e dos estabelecimentos de saúde, com a regra em catalogo/cnes.yaml: a seção e os três arquivos.
    `sim_sinasc` é a dos óbitos e nascidos vivos, com a regra em catalogo/sim_sinasc.yaml: a seção e os três arquivos.
    `tse` é a das eleições, com a regra em catalogo/tse.yaml: a seção e os cinco arquivos. A consulta inclui o comparecimento presidencial.
    `siconfi` é a das finanças públicas, com a regra em catalogo/siconfi.yaml: a seção e os oito arquivos, com o aviso da ODbL.
    `inpe` é a do desmatamento e dos focos de queimada, com a regra em catalogo/inpe.yaml: a seção e os quatro arquivos, com o aviso da
    CC BY-SA. As oito são bases isoladas: se uma está em `reprovadas`, as páginas saem da versão mantida, ou sem ela (_resolver_isolada).

    `reprovadas` são as bases isoladas que reprovaram nesta execução, e `mantidos`, a pasta com a versão no
    ar delas (isoladas.manter). O resultado traz, em `isoladas`, o que foi ao ar de cada uma.

    `construtor` liga a página de consulta e o link de cada página de município para a série dela; sem valor,
    vale a chave de projeto.yaml. O link só sai para quem tem valor na série que de fato foi ao ar, e por isso
    a série e as bases isoladas são resolvidas antes das páginas."""
    from . import (agropecuaria as pipeline_agropecuaria, cnes as pipeline_cnes, educacao_no_ar, inpe as pipeline_inpe, pib as pipeline_pib,
                   siconfi as pipeline_siconfi, sim_sinasc as pipeline_sim_sinasc, site_agropecuaria, site_cnes, site_consulta, site_educacao,
                   site_escolas, site_inpe, site_pib, site_siconfi, site_sim_sinasc, site_tse, tse as pipeline_tse)
    construtor = projeto.CONSTRUTOR if construtor is None else construtor
    sih = None
    if sih_local is not None:
        exigir_build_local()
        from . import site_sih
        sih = site_sih.carregar(sih_local, catalogo)
    dados_educacao, situacao_educacao, pasta_educacao = _resolver_isolada(
        educacao_no_ar, site_educacao.carregar, "--educacao", "a educação, e catalogo/educacao.yaml", educacao, educacao_local,
        reprovadas or {}, mantidos)
    dados_pib, situacao_pib, pasta_pib = _resolver_isolada(
        pipeline_pib, lambda pasta, coletado_em=None: site_pib.carregar(pasta), "--pib", "o PIB, e catalogo/pib.yaml", pib, pib_local,
        reprovadas or {}, mantidos)
    dados_agropecuaria, situacao_agropecuaria, pasta_agropecuaria = _resolver_isolada(
        pipeline_agropecuaria, lambda pasta, coletado_em=None: site_agropecuaria.carregar(pasta), "--agropecuaria",
        "a agropecuária, e catalogo/agropecuaria.yaml", agropecuaria, agropecuaria_local, reprovadas or {}, mantidos)
    dados_cnes, situacao_cnes, pasta_cnes = _resolver_isolada(
        pipeline_cnes, lambda pasta, coletado_em=None: site_cnes.carregar(pasta), "--cnes", "o CNES, e catalogo/cnes.yaml", cnes, cnes_local,
        reprovadas or {}, mantidos)
    dados_vitais, situacao_vitais, pasta_vitais = _resolver_isolada(
        pipeline_sim_sinasc, lambda pasta, coletado_em=None: site_sim_sinasc.carregar(pasta), "--sim-sinasc",
        "os óbitos e nascidos vivos, e catalogo/sim_sinasc.yaml", sim_sinasc, sim_sinasc_local, reprovadas or {}, mantidos)
    dados_tse, situacao_tse, pasta_tse = _resolver_isolada(
        pipeline_tse, lambda pasta, coletado_em=None: site_tse.carregar(pasta), "--tse", "as eleições, e catalogo/tse.yaml", tse, tse_local,
        reprovadas or {}, mantidos)
    dados_siconfi, situacao_siconfi, pasta_siconfi = _resolver_isolada(
        pipeline_siconfi, lambda pasta, coletado_em=None: site_siconfi.carregar(pasta), "--siconfi",
        "as finanças públicas, e catalogo/siconfi.yaml", siconfi, siconfi_local, reprovadas or {}, mantidos)
    dados_inpe, situacao_inpe, pasta_inpe = _resolver_isolada(
        pipeline_inpe, lambda pasta, coletado_em=None: site_inpe.carregar(pasta), "--inpe",
        "o desmatamento e os focos de queimada, e catalogo/inpe.yaml", inpe, inpe_local, reprovadas or {}, mantidos)
    if situacao_inpe == "publicado":
        site_inpe.conferir_municipios(dados_inpe, [m["codigo"] for m in coleta["municipios"]])
    elif situacao_inpe == "local":
        dados_inpe = replace(dados_inpe, aviso_no_site=False)
    fora = ([] if sih else ["sih.js"]) + ([] if construtor else list(site_consulta.ARQUIVOS_WEB)) + [site_consulta.ESTILO_DO_LINK]
    shutil.copytree(WEB, saida, ignore=shutil.ignore_patterns(*fora))
    if construtor:
        with open(saida / "estilo.css", "ab") as estilo:
            estilo.write((WEB / site_consulta.ESTILO_DO_LINK).read_bytes())
    municipios, fontes = coleta["municipios"], coleta["fontes"]

    def gravar(caminho: str, texto: str) -> None:
        destino = saida / caminho
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(texto, encoding="utf-8", newline="\n")

    gravar("dados/municipios.json", json.dumps([[m["codigo"], m["nome"], m["uf"]] for m in municipios],
                                               ensure_ascii=False, separators=(",", ":")))
    parquet(municipios, saida / PARQUET)
    populacao_por_ano(coleta, catalogo, saida)
    # Antes das bases isoladas: o registro do que foi ao ar sai dos arquivos que estão no site.
    if situacao_educacao == "publicado":
        site_educacao.copiar(educacao, saida / pasta_educacao, dados_educacao)
    if situacao_pib == "publicado":
        site_pib.copiar(pib, saida / pasta_pib, dados_pib)
    if situacao_agropecuaria == "publicado":
        site_agropecuaria.copiar(agropecuaria, saida / pasta_agropecuaria, dados_agropecuaria)
    if situacao_cnes == "publicado":
        site_cnes.copiar(cnes, saida / pasta_cnes, dados_cnes)
    if situacao_vitais == "publicado":
        site_sim_sinasc.copiar(sim_sinasc, saida / pasta_vitais, dados_vitais)
    if situacao_tse == "publicado":
        site_tse.copiar(tse, saida / pasta_tse, dados_tse)
    if situacao_siconfi == "publicado":
        site_siconfi.copiar(siconfi, saida / pasta_siconfi, dados_siconfi)
    if situacao_inpe == "publicado":
        site_inpe.copiar(inpe, saida / pasta_inpe, dados_inpe)
    # A base que reprovou entra com a versão no ar, conferida, ou fica de fora.
    publicado = isoladas.aplicar(saida, catalogo, coleta["coletado_em"], execucao, reprovadas or {}, mantidos)
    # Do PIB que está no site, publicado agora ou mantido: a versão mantida pode ser de antes de ele entrar na consulta.
    pib_na_consulta = site_consulta.gravar_pib(dados_pib, municipios, saida) if construtor and pasta_pib else None
    ppm_na_consulta = site_consulta.gravar_ppm(dados_agropecuaria, municipios, saida) if construtor and pasta_agropecuaria else None
    escolas_na_consulta = site_escolas.gravar(dados_educacao, municipios, saida, pasta_educacao) if construtor and pasta_educacao else None
    ativos = site_consulta.gravar_cnes(dados_cnes, municipios, saida, pasta_cnes, situacao_cnes) if construtor and pasta_cnes else None
    comparecimento = site_consulta.gravar_tse(dados_tse, municipios, saida, pasta_tse, situacao_tse) if construtor and pasta_tse else None
    series = site_consulta.links_da_serie(saida, catalogo) if construtor else {}
    gravar("index.html", pagina_inicial(coleta, catalogo))
    gravar("404.html", pagina_404(rodape(coleta)))
    enderecos = [("", max(buscadores.desde(f) for f in fontes.values()))]
    por_uf: dict[str, list[dict]] = {}
    por_codigo, geral = revisoes(fontes["estimativa"])
    links = conferencias(links, coleta, catalogo)
    paginas_municipio = []
    for m in municipios:
        por_uf.setdefault(m["uf"], []).append(m)
        # Sem condição sobre o valor atual: uma estimativa retirada também é revisão, e muda o lastmod.
        revisao = revisao_do_municipio(m["codigo"], por_codigo, geral)
        alterado_em = alteracao_municipio(fontes, revisao, dados_educacao if situacao_educacao != "local" else None,
                                          dados_pib if situacao_pib != "local" else None,
                                          dados_agropecuaria if situacao_agropecuaria != "local" else None,
                                          dados_cnes if situacao_cnes != "local" else None,
                                          dados_vitais if situacao_vitais != "local" else None,
                                          dados_tse if situacao_tse != "local" else None,
                                          dados_siconfi if situacao_siconfi != "local" else None,
                                          dados_inpe if situacao_inpe != "local" else None)
        gravar(f"municipio/{m['codigo']}/index.html",
               pagina_municipio(m, coleta, catalogo, links, revisao, alterado_em, sih, series.get(m["codigo"]), dados_educacao,
                                dados_pib, dados_agropecuaria, dados_cnes, dados_vitais, dados_siconfi, dados_tse, dados_inpe, comparar_tse=bool(comparecimento)))
        paginas_municipio.append((f"municipio/{m['codigo']}/", alterado_em))
    for uf, lista in sorted(por_uf.items()):
        gravar(f"uf/{uf.lower()}/index.html", pagina_uf(uf, lista[0]["uf_nome"], lista, coleta, catalogo))
        enderecos.append((f"uf/{uf.lower()}/", buscadores.desde(fontes["dtb"])))
    if construtor:
        ficha = site_consulta.ficha_da_serie(saida, catalogo)
        da_consulta = (coleta, ficha, pib_na_consulta, ppm_na_consulta, escolas_na_consulta, ativos, comparecimento)
        gravar(site_consulta.CAMINHO + "index.html", site_consulta.pagina(catalogo, *da_consulta))
        enderecos.append((site_consulta.CAMINHO, site_consulta.alterado_em(*da_consulta)))
    gravar("sitemap.xml", buscadores.sitemap(enderecos + sorted(paginas_municipio)))
    if google:
        nome, conteudo = buscadores.verificacao_google(google)
        gravar(nome, conteudo)
    versao = {"execucao": execucao, "coletado_em": coleta["coletado_em"], "municipios": len(municipios)}
    if sih is not None:
        versao["sih"] = "build local, fora do catálogo publicado"
    if situacao_inpe is not None:
        versao["inpe"] = {"local": "build local, fora do catálogo publicado",
                          "publicado": f"publicados, com os arquivos em {pasta_inpe}",
                          "mantido": f"mantidos como estavam no site, com os arquivos em {pasta_inpe}"}[situacao_inpe]
    if situacao_siconfi is not None:
        versao["siconfi"] = {"local": "build local, fora do catálogo publicado",
                             "publicado": f"publicadas, com os arquivos em {pasta_siconfi}",
                             "mantido": f"mantidas como estavam no site, com os arquivos em {pasta_siconfi}"}[situacao_siconfi]
    if situacao_tse is not None:
        versao["tse"] = {"local": "build local, fora do catálogo publicado",
                         "publicado": f"publicadas, com os arquivos em {pasta_tse}",
                         "mantido": f"mantidas como estavam no site, com os arquivos em {pasta_tse}"}[situacao_tse]
    if situacao_vitais is not None:
        versao["sim_sinasc"] = {"local": "build local, fora do catálogo publicado",
                                "publicado": f"publicados, com os arquivos em {pasta_vitais}",
                                "mantido": f"mantidos como estavam no site, com os arquivos em {pasta_vitais}"}[situacao_vitais]
    if situacao_cnes is not None:
        versao["cnes"] = {"local": "build local, fora do catálogo publicado",
                          "publicado": f"publicado, com os arquivos em {pasta_cnes}",
                          "mantido": f"mantido como estava no site, com os arquivos em {pasta_cnes}"}[situacao_cnes]
    if situacao_educacao is not None:
        versao["educacao"] = {"local": "build local, fora do catálogo publicado",
                              "publicado": f"publicada, com os arquivos em {pasta_educacao}",
                              "mantido": f"mantida como estava no site, com os arquivos em {pasta_educacao}"}[situacao_educacao]
    if situacao_pib is not None:
        versao["pib"] = {"local": "build local, fora do catálogo publicado",
                         "publicado": f"publicado, com os arquivos em {pasta_pib}",
                         "mantido": f"mantido como estava no site, com os arquivos em {pasta_pib}"}[situacao_pib]
    if situacao_agropecuaria is not None:
        versao["agropecuaria"] = {"local": "build local, fora do catálogo publicado",
                                  "publicado": f"publicada, com os arquivos em {pasta_agropecuaria}",
                                  "mantido": f"mantida como estava no site, com os arquivos em {pasta_agropecuaria}"}[situacao_agropecuaria]
    gravar("versao.json", json.dumps(versao, ensure_ascii=False))
    # Por último, para que nenhum arquivo escape da conferência. Passou do limite, o build falha.
    return versao | {"tamanho": conferir_limites(saida, catalogo["limites"]), "isoladas": publicado}
