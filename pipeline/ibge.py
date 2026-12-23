"""Coleta e contrato do IBGE: lista de municípios (DTB), população estimada e Censo 2022.

A lista vem da DTB no geoftp; a população estimada e a conferência do Censo 2022 vêm das planilhas
oficiais .ods em ftp.ibge.gov.br (a API de serviços do IBGE recusou o runner em 07/11/2026 e a API da
SIDRA passou a devolver HTTP 403 via Cloudflare em 20 e 23/12/2026). A mudança é detectada pelo hash
dos valores, comparado com a coleta anterior registrada no manifesto.

O contrato recusa resposta fora do formato, valor não numérico, município desconhecido
e cobertura baixa. O Censo 2022 é partição fechada: depois da primeira coleta, vem da
Release do repositório e só é conferido com a fonte.

A estimativa pode ser revisada pelo IBGE no mesmo período. Quando o hash muda sem mudar o
período, a coleta compara com o Parquet já publicado no site e registra, por município, o valor
antes e depois. A revisão não bloqueia a publicação: a página ganha a ressalva.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from . import dtb, ibge_ftp, rede
from .contrato import ErroDeContrato, sha256_valores

URL_SIDRA = "https://apisidra.ibge.gov.br/values/t/{tabela}/n6/all/v/{variavel}/p/{periodo}"
# "last 1" pede o período mais recente à própria SIDRA.
ESTIMATIVA = {"tabela": 6579, "variavel": 9324, "periodo": "last%201"}
CENSO = {"tabela": 4714, "variavel": 93, "periodo": "2022"}
# Um município novo pode entrar na lista antes de ter estimativa; mais do que isso é falha da fonte.
MAX_AUSENTES = 10

__all__ = ["ErroDeContrato", "avisos_de_revisao", "coletar", "comparar", "conferir_cobertura", "ler_sidra", "ler_sidra_com_ausencia", "revisar"]


def _json(corpo: bytes, onde: str):
    try:
        return json.loads(corpo)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise ErroDeContrato(f"{onde}: resposta não é JSON ({e})") from None


def ler_sidra(corpo: bytes, variavel: int, onde: str) -> tuple[str, dict[str, int]]:
    """Devolve (período, valores por código). As colunas são achadas pelo cabeçalho, não pela posição."""
    periodo, valores, _ = ler_sidra_com_ausencia(corpo, variavel, onde, ())
    return periodo, valores


def ler_sidra_com_ausencia(corpo: bytes, variavel: int, onde: str,
                           ausencia: tuple[str, ...]) -> tuple[str, dict[str, int], list[str]]:
    """Como ler_sidra, mas os sinais de `ausencia` são aceitos como "sem dado": o código vai para a lista de
    ausentes, sem valor. Nunca vira zero. Qualquer outro sinal continua recusado."""
    dados = _json(corpo, onde)
    if not isinstance(dados, list) or len(dados) < 2 or not isinstance(dados[0], dict):
        raise ErroDeContrato(f"{onde}: resposta sem cabeçalho ou sem linhas")
    cabecalho, *linhas = dados
    colunas = {}
    for chave, rotulo in cabecalho.items():
        if re.fullmatch(r"D\dC", chave):
            for nome, prefixo in (("municipio", "Município"), ("variavel", "Variável"), ("periodo", "Ano")):
                if str(rotulo).startswith(prefixo):
                    colunas[nome] = chave
    if set(colunas) != {"municipio", "variavel", "periodo"} or cabecalho.get("V") != "Valor":
        raise ErroDeContrato(f"{onde}: cabeçalho inesperado {sorted(cabecalho)}")
    valores, periodos, ausentes = {}, set(), []
    for linha in linhas:
        codigo, valor = str(linha.get(colunas["municipio"])), str(linha.get("V"))
        if linha.get("NC") != "6" or linha.get(colunas["variavel"]) != str(variavel):
            raise ErroDeContrato(f"{onde}: linha de outro nível ou variável no código {codigo}")
        if not dtb.CODIGO.fullmatch(codigo) or codigo in valores or codigo in ausentes:
            raise ErroDeContrato(f"{onde}: código {codigo} inválido ou repetido")
        periodos.add(str(linha.get(colunas["periodo"])))
        if valor in ausencia:
            ausentes.append(codigo)
            continue
        # Na SIDRA, "-", "..." e "X" são sinais de ausência ou sigilo, não números.
        if not valor.isdigit() or int(valor) <= 0:
            raise ErroDeContrato(f"{onde}: valor {valor!r} não é contagem positiva no código {codigo}")
        valores[codigo] = int(valor)
    if len(periodos) != 1:
        raise ErroDeContrato(f"{onde}: esperava um só período, veio {sorted(periodos)}")
    periodo = periodos.pop()
    if not re.fullmatch(r"\d{4}", periodo):
        raise ErroDeContrato(f"{onde}: período {periodo!r} não é um ano")
    return periodo, valores, sorted(ausentes)


def conferir_cobertura(codigos: set[str], valores: dict[str, int], onde: str, lista: str = "DTB",
                       consequencia: str = "Nada foi publicado, e o site anterior continua no ar. ") -> list[str]:
    """`consequencia` diz o que a falha faz com o site; a série por ano, base isolada, não para o site."""
    desconhecidos = sorted(set(valores) - codigos)
    if desconhecidos:
        # Decisão do projeto: parar, em vez de publicar um número sem município na lista oficial.
        raise ErroDeContrato(
            f"{onde}: {len(desconhecidos)} município(s) na origem fora da lista da {lista}: {desconhecidos[:5]}. "
            f"{consequencia}Um município novo só entra quando a DTB seguinte "
            f"o incluir; confira o código na origem e a pasta de edições da DTB no geoftp.")
    ausentes = sorted(codigos - set(valores))
    if len(ausentes) > MAX_AUSENTES:
        raise ErroDeContrato(f"{onde}: {len(ausentes)} municípios sem valor, mais que o limite de {MAX_AUSENTES}")
    return ausentes


def comparar(anterior: dict | None, chave: str, periodo: str, hash_valores: str) -> str:
    """Compara com a coleta anterior do manifesto: sem_coleta_anterior, igual, periodo_novo ou valores_mudaram."""
    antes = (anterior or {}).get(chave) or {}
    if not antes.get("sha256_valores"):
        return "sem_coleta_anterior"
    if str(antes.get("periodo")) != periodo:
        return "periodo_novo"
    return "igual" if antes["sha256_valores"] == hash_valores else "valores_mudaram"


def revisar(antes: dict, novos: dict[str, int], coletado_em: str, publicados) -> dict:
    """Revisão no mesmo período: quais municípios mudaram, com o valor antes e depois.

    `publicados` devolve a estimativa do Parquet que está no site. Ela só serve se tiver o mesmo hash
    da coleta anterior do manifesto; se não tiver, ou se o site não responder, a revisão fica
    registrada sem o detalhe por município, e o motivo vai junto.
    """
    evento = {"detectada_em": coletado_em, "sha256_valores_antes": antes["sha256_valores"],
              "sha256_valores_depois": sha256_valores(novos), "municipios": None, "sem_detalhe_porque": None}
    try:
        velhos = publicados() if publicados else None
    except Exception as e:
        evento["sem_detalhe_porque"] = f"o site anterior não respondeu ({type(e).__name__}: {str(e)[:200]})"
        return evento
    if velhos is None:
        evento["sem_detalhe_porque"] = "sem leitura do site anterior nesta execução"
    elif sha256_valores(velhos) != antes["sha256_valores"]:
        evento["sem_detalhe_porque"] = "o Parquet publicado não tem o hash da coleta anterior do manifesto"
    else:
        mudaram = sorted(c for c in set(velhos) | set(novos) if velhos.get(c) != novos.get(c))
        evento["municipios"] = [
            {"codigo": c, "antes": velhos.get(c), "depois": novos.get(c),
             "variacao_pct": round((novos[c] - velhos[c]) / velhos[c] * 100, 2) if c in velhos and c in novos else None}
            for c in mudaram]
    return evento


def avisos_de_revisao(evento: dict, limite_pct: float, nomes: dict[str, str]) -> list[str]:
    """Linhas de aviso para o workflow: variação acima do limite, município que entrou ou saiu, ou revisão sem detalhe."""
    if evento["municipios"] is None:
        return [f"A estimativa mudou desde a coleta anterior, sem o detalhe por município: {evento['sem_detalhe_porque']}. "
                f"Todas as páginas recebem a ressalva de revisão."]
    linhas = []
    for item in evento["municipios"]:
        quem = f"{nomes.get(item['codigo'], '?')} ({item['codigo']})"
        antes, depois = item["antes"], item["depois"]
        if antes is None or depois is None:
            linhas.append(f"{quem}: {antes} para {depois}, município que entrou ou saiu da estimativa")
            continue
        # O limite compara a variação exata: a do manifesto é arredondada e esconderia 5,001% como 5,0.
        variacao = (depois - antes) / antes * 100
        if abs(variacao) > limite_pct:
            linhas.append(f"{quem}: {antes} para {depois} ({variacao:+.3f}%), acima do limite de {limite_pct}%")
    return linhas


def _historico(fonte: dict, antes: dict) -> None:
    """Desde quando os valores atuais existem, para o lastmod do sitemap e o dateModified do JSON-LD."""
    igual = fonte["em_relacao_a_coleta_anterior"] == "igual"
    fonte["valores_desde"] = (antes.get("valores_desde") or antes["coletado_em"]) if igual else fonte["coletado_em"]


def baixar(url: str, pedir, onde: str) -> rede.Resposta:
    resposta = pedir(url)
    if resposta.status != 200:
        raise ErroDeContrato(f"{onde}: HTTP {resposta.status} em {url}")
    return resposta


def origem(url: str, resposta: rede.Resposta, coletado_em: str) -> dict:
    return {"url": url, "coletado_em": coletado_em, "bytes": len(resposta.corpo), "sha256": rede.sha256(resposta.corpo)}


def _censo(codigos, pedir, release: Path | None, coletado_em: str, lista: str) -> tuple[dict, dict | None]:
    """Devolve (fonte, arquivo novo para a Release ou None se a Release já existe)."""
    url = ibge_ftp.URL_CENSO_2022
    try:
        resposta = ibge_ftp.baixar(url, pedir, "Censo 2022")
        valores = ibge_ftp.ler_censo_2022(resposta.corpo, "Censo 2022")
    except rede.ErroDeRede:
        if release is None:
            raise
        resposta = valores = None
    if release is not None:
        bruto = release.read_bytes()
        guardado = json.loads(bruto)
        hash_guardado = sha256_valores(guardado["valores"])
        if guardado.get("sha256_valores") not in (None, hash_guardado):
            raise ErroDeContrato("Censo 2022: os valores da Release não conferem com o hash gravado nela. "
                                 "A Release não foi usada; confira o arquivo antes de publicar.")
        if valores is not None and sha256_valores(valores) != hash_guardado:
            mudaram = sorted(c for c in set(valores) | set(guardado["valores"])
                             if valores.get(c) != guardado["valores"].get(c))
            raise ErroDeContrato(f"Censo 2022: a partição fechada mudou na origem em {len(mudaram)} municípios "
                                 f"(ex.: {mudaram[:3]}). A Release não foi substituída; decida antes de publicar.")
        fonte = guardado | {"origem": "release", "sha256_valores": hash_guardado, "sha256_release": rede.sha256(bruto),
                            "conferido_com_a_fonte_em": coletado_em if valores is not None else None}
        fonte["ausentes"] = conferir_cobertura(codigos, fonte["valores"], "Censo 2022", lista)
        return fonte, None
    novo = {"base": "ibge_censo_2022", "periodo": CENSO["periodo"], **origem(url, resposta, coletado_em),
            "sha256_valores": sha256_valores(valores), "valores": valores}
    fonte = {**novo, "origem": "fonte", "ausentes": conferir_cobertura(codigos, valores, "Censo 2022", lista)}
    return fonte, novo


def coletar(saida: Path, release_censo: Path | None = None, anterior: dict | None = None,
            pedir=rede.pedir, agora=None, publicados=None, serie: dict | None = None,
            anterior_da_serie: dict | None = None) -> dict:
    """`anterior` são as fontes do manifesto da última coleta, para dizer o que mudou desde ela.
    `publicados` lê a estimativa do site no ar; só é chamado quando a estimativa mudou no mesmo período.
    `serie` é a regra da população por ano (populacao_por_ano.regra); sem ela, a série não é coletada.
    `anterior_da_serie` é o que o manifesto da última coleta guardou sobre ela.

    A série é uma base isolada (pipeline/isoladas.py): se ela reprovar no contrato, ou o FTP do IBGE
    não responder para ela, a coleta segue sem ela, e o motivo vai para reprovadas.json. Lista, estimativa
    e Censo não: se um deles falhar, a coleta para."""
    coletado_em = (agora or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    fonte_dtb, municipios = dtb.coletar(pedir, coletado_em)
    codigos = {m["codigo"] for m in municipios}
    lista = f"DTB {fonte_dtb['periodo']}"

    periodo, url_est = ibge_ftp.achar_mais_recente(pedir, "Estimativa de população")
    est = ibge_ftp.baixar(url_est, pedir, "Estimativa de população")
    total_br, estimativa = ibge_ftp.ler_estimativa(est.corpo, periodo, "Estimativa de população")
    ibge_ftp.conferir_soma_brasil(estimativa, total_br, int(periodo), "Estimativa de população")
    fontes = {
        "dtb": fonte_dtb,
        "estimativa": origem(url_est, est, coletado_em) | {
            "base": "ibge_estimativa", "periodo": periodo, "sha256_valores": sha256_valores(estimativa),
            "origem": "fonte", "ausentes": conferir_cobertura(codigos, estimativa, "Estimativa de população", lista)},
    }
    censo, novo = _censo(codigos, pedir, release_censo, coletado_em, lista)
    valores_censo = censo.pop("valores")
    fontes["censo"] = censo
    for chave, fonte in fontes.items():
        fonte["em_relacao_a_coleta_anterior"] = comparar(anterior, chave, fonte["periodo"], fonte["sha256_valores"])
        _historico(fonte, (anterior or {}).get(chave) or {})
    # Revisões valem dentro do período: um período novo começa sem nenhuma.
    est_fonte, est_antes = fontes["estimativa"], (anterior or {}).get("estimativa") or {}
    if est_fonte["em_relacao_a_coleta_anterior"] in ("igual", "valores_mudaram"):
        est_fonte["periodo_desde"] = est_antes.get("periodo_desde") or est_antes["coletado_em"]
        est_fonte["revisoes"] = list(est_antes.get("revisoes") or [])
    else:
        est_fonte["periodo_desde"], est_fonte["revisoes"] = coletado_em, []
    if est_fonte["em_relacao_a_coleta_anterior"] == "valores_mudaram":
        est_fonte["revisoes"].append(revisar(est_antes, estimativa, coletado_em, publicados))
    for m in municipios:
        m["populacao_estimada"] = estimativa.get(m["codigo"])
        m["populacao_censo"] = valores_censo.get(m["codigo"])
    resultado = {"coletado_em": coletado_em, "fontes": fontes, "municipios": municipios}
    saida.mkdir(parents=True, exist_ok=True)
    if serie is not None:
        # Fora de `fontes`: as páginas de hoje não mostram a série, e a data de alteração delas não muda com ela.
        from . import isoladas, populacao_por_ano
        coletada, reprovacao = isoladas.tentar(lambda: populacao_por_ano.coletar(
            serie, codigos, lista, periodo, estimativa, anterior_da_serie, pedir, coletado_em))
        if coletada is not None:
            resultado["populacao_por_ano"] = coletada
        isoladas.registrar(saida, "coleta", {populacao_por_ano.CRUZAMENTO: reprovacao} if reprovacao else {},
                           coletado_em)
    (saida / "ibge.json").write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding="utf-8")
    if novo is not None:
        (saida / "censo-2022.json").write_text(json.dumps(novo, ensure_ascii=False, indent=1), encoding="utf-8")
    return resultado
