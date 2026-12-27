"""Releases do repositório: a partição fechada do Censo 2022 e a coleta mensal das finanças públicas (Siconfi).

"Não existe" e "não consegui consultar" são respostas diferentes. A lista de Releases vem da API do GitHub,
e só uma resposta 200 com a lista diz o que existe: a Release que não está nela não existe, e a execução
segue (primeira coleta do Censo). Qualquer outra resposta, ou falha de rede, para com erro: seguir sem a
partição congelada trocaria, sem aviso, o dado publicado pelo da fonte.

O resultado da consulta do Censo fica em `consulta.json`, na pasta de destino.

A Release do Siconfi muda todo mês, e quem lê não pode ver metade de cada versão. `trocar` sobe a nova inteira num rascunho, que ninguém de
fora vê, confere cada arquivo e só então põe uma no lugar da outra. `baixar_todos` exige os arquivos esperados, sem sobra nem falta, e
confere cada um com a lista: Release trocada no meio da leitura é erro, e quem chama lê de novo.

Nada do SIH vai para Releases (decidido em 10/11/2026): a versão no ar do SIH é a superfície publicada com o
site, e a consulta a ela é sih_superficie.consultar.
"""
from __future__ import annotations

import hashlib
import json
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

from . import projeto, rede
from .contrato import ErroDeContrato

API = "https://api.github.com/repos/" + projeto.REPOSITORIO.split("github.com/", 1)[1]
CENSO_TAG, CENSO_ARQUIVO = "ibge-censo-2022", "censo-2022.json"
CONSULTA = "consulta.json"
POR_PAGINA = 100
ENVIO = "https://uploads.github.com/"
TENTATIVAS_DE_ENVIO, ESPERA_ENTRE_ENVIOS_S = 3, 30


class ErroDeRelease(ErroDeContrato):
    """Não deu para saber o que está nas Releases, ou o que está lá não confere."""


def _cabecalhos(token: str | None) -> dict[str, str]:
    return {"Accept": "application/vnd.github+json"} | ({"Authorization": f"Bearer {token}"} if token else {})


def _todas(pedir, token: str | None) -> list[dict]:
    """Todas as Releases, na ordem da API. Rascunho só vem para quem pode escrever no repositório."""
    cabecalhos, saida = _cabecalhos(token), []
    for pagina in range(1, 51):
        url = f"{API}/releases?per_page={POR_PAGINA}&page={pagina}"
        try:
            r = pedir(url, cabecalhos=cabecalhos)
        except rede.ErroDeRede as erro:
            raise ErroDeRelease(f"Não consegui consultar as Releases: {erro}") from None
        if r.status != 200:
            raise ErroDeRelease(f"Não consegui consultar as Releases: HTTP {r.status} em {url}")
        try:
            lista = json.loads(r.corpo.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            lista = None
        if not isinstance(lista, list) or not all(isinstance(x, dict) and isinstance(x.get("tag_name"), str) for x in lista):
            raise ErroDeRelease(f"Não consegui consultar as Releases: resposta fora do formato em {url}")
        saida += lista
        if len(lista) < POR_PAGINA:
            return saida
    raise ErroDeRelease("Não consegui consultar as Releases: mais páginas do que o esperado")


def listar(pedir=rede.pedir, token: str | None = None) -> dict[str, dict]:
    """Todas as Releases publicadas, por tag. Rascunho não conta: ninguém de fora o vê."""
    return {item["tag_name"]: item for item in _todas(pedir, token) if not item.get("draft")}


def baixar(release: dict, nome: str, pedir=rede.pedir) -> bytes:
    """Um arquivo de uma Release que existe. Faltar o arquivo, ou vir com outro tamanho ou hash, é erro."""
    tag = release["tag_name"]
    arquivo = next((a for a in release.get("assets") or [] if a.get("name") == nome), None)
    if arquivo is None or not arquivo.get("browser_download_url"):
        raise ErroDeRelease(f"A Release {tag} existe, mas não tem o arquivo {nome}")
    try:
        # Sem o token: o endereço de download redireciona para outro domínio, que não deve recebê-lo.
        r = pedir(arquivo["browser_download_url"], descomprimir=False)
    except rede.ErroDeRede as erro:
        raise ErroDeRelease(f"Não consegui baixar {nome} da Release {tag}: {erro}") from None
    if r.status != 200:
        raise ErroDeRelease(f"Não consegui baixar {nome} da Release {tag}: HTTP {r.status}")
    if "size" in arquivo and len(r.corpo) != arquivo["size"]:
        raise ErroDeRelease(f"{nome} da Release {tag}: {len(r.corpo)} bytes, e a Release registra {arquivo['size']}")
    digest = arquivo.get("digest") or ""
    if digest.startswith("sha256:") and hashlib.sha256(r.corpo).hexdigest() != digest[7:]:
        raise ErroDeRelease(f"{nome} da Release {tag}: SHA-256 diferente do que a Release registra")
    return r.corpo


def consultar(destino: Path, pedir=rede.pedir, token: str | None = None, agora=None) -> dict:
    """Lista as Releases uma vez, baixa o Censo se a Release existir e grava o resultado da consulta.

    `censo-2022.json` vai para `destino`, se a Release existir. A consulta só é gravada no fim: se algo falhar
    no caminho, a etapa seguinte não encontra `consulta.json` e para também.
    """
    destino.mkdir(parents=True, exist_ok=True)
    (destino / CONSULTA).unlink(missing_ok=True)
    releases = listar(pedir, token)
    censo = CENSO_TAG in releases
    if censo:
        (destino / CENSO_ARQUIVO).write_bytes(baixar(releases[CENSO_TAG], CENSO_ARQUIVO, pedir))
    else:
        (destino / CENSO_ARQUIVO).unlink(missing_ok=True)
    consulta = {"consultado_em": (agora or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "releases": sorted(releases), "censo": censo}
    (destino / CONSULTA).write_text(json.dumps(consulta, ensure_ascii=False, indent=1), encoding="utf-8")
    return consulta


# ---------------------------------------------------------------------------------------------------------------
# Release com vários arquivos, que muda


def _conferir_nomes(release: dict, nomes: list[str]) -> None:
    achados = sorted(str(a.get("name")) for a in release.get("assets") or [])
    if achados != sorted(nomes):
        raise ErroDeRelease(f"A Release {release['tag_name']} não tem exatamente os {len(nomes)} arquivos esperados: faltam {sorted(set(nomes) - set(achados))}, "
                            f"sobram {sorted(set(achados) - set(nomes))}")


def baixar_todos(tag: str, nomes: list[str], pedir=rede.pedir, token: str | None = None) -> dict[str, bytes]:
    """{nome: conteúdo} de uma Release publicada, que precisa ter exatamente `nomes`."""
    achada = listar(pedir, token).get(tag)
    if achada is None:
        raise ErroDeRelease(f"A Release {tag} não existe")
    _conferir_nomes(achada, nomes)
    return {nome: baixar(achada, nome, pedir) for nome in nomes}


def _api(pedir, metodo: str, url: str, token: str, certo: int, corpo: bytes | None = None, tipo: str = "application/json", **opcoes) -> dict:
    """Um pedido com o token. Resposta diferente de `certo` é erro, com o motivo que a API deu."""
    cabecalhos = _cabecalhos(token) | ({"Content-Type": tipo} if corpo is not None else {})
    try:
        r = pedir(url, metodo=metodo, cabecalhos=cabecalhos, corpo=corpo, **opcoes)
    except rede.ErroDeRede as erro:
        raise ErroDeRelease(f"GitHub, {metodo}: {erro}") from None
    try:
        lido = json.loads(r.corpo.decode("utf-8")) if r.corpo else {}
    except (ValueError, UnicodeDecodeError):
        lido = None
    if r.status != certo:
        raise ErroDeRelease(f"GitHub, {metodo} {url}: HTTP {r.status} ({(lido or {}).get('message') if isinstance(lido, dict | None) else lido})")
    if not isinstance(lido, dict):
        raise ErroDeRelease(f"GitHub, {metodo} {url}: resposta fora do formato")
    return lido


def _apagar(pedir, token: str, numero: int) -> str | None:
    """Apaga uma Release, ou diz por que não deu."""
    try:
        _api(pedir, "DELETE", f"{API}/releases/{numero}", token, 204)
    except ErroDeRelease as erro:
        return str(erro)
    return None


def _marcar(pedir, token: str, numero: int, tag: str, rascunho: bool) -> dict:
    """Publica uma Release na tag, ou a tira do ar sem apagar. A resposta precisa dizer que foi isso que aconteceu."""
    # Release de dados não é a versão mais recente do projeto: não toma o lugar de "Latest".
    pedido = {"tag_name": tag, "draft": rascunho} | ({} if rascunho else {"make_latest": "false"})
    feita = _api(pedir, "PATCH", f"{API}/releases/{numero}", token, 200, json.dumps(pedido).encode("utf-8"))
    if (feita.get("tag_name"), feita.get("draft")) != (tag, rascunho):
        raise ErroDeRelease(f"GitHub: a Release {numero} continuou {'publicada' if rascunho else 'como rascunho'} depois do pedido")
    return feita


def _enviar(pedir, token: str, tag: str, titulo: str, notas: str, arquivos: dict[str, bytes]) -> dict:
    """Um rascunho com todos os arquivos, relido e conferido. Se algo falha, ele é apagado."""
    # Uma tentativa só em cada POST: repetido, ele criaria outro rascunho ou acharia o arquivo pela metade. Quem repete é `trocar`, do zero.
    pedido = {"tag_name": tag, "name": titulo, "body": notas, "draft": True}
    rascunho = _api(pedir, "POST", f"{API}/releases", token, 201, json.dumps(pedido, ensure_ascii=False).encode("utf-8"), tentativas=1)
    try:
        endereco = str(rascunho.get("upload_url")).split("{")[0]
        if not endereco.startswith(ENVIO):
            raise ErroDeRelease(f"GitHub: o endereço de envio não é de {ENVIO}")
        for nome, corpo in arquivos.items():
            _api(pedir, "POST", f"{endereco}?name={urllib.parse.quote(nome)}", token, 201, corpo, "application/octet-stream", tentativas=1)
        # Pelo número, e não pela lista, que pode demorar a mostrar o que acabou de mudar.
        lido = _api(pedir, "GET", f"{API}/releases/{rascunho['id']}", token, 200)
        _conferir_nomes(lido, list(arquivos))
        for anexo in lido["assets"]:
            corpo = arquivos[anexo["name"]]
            if anexo.get("state") != "uploaded" or anexo.get("size") != len(corpo):
                raise ErroDeRelease(f"{anexo['name']} subiu com {anexo.get('size')} bytes, e deveria ter {len(corpo)}")
            if anexo.get("digest") and anexo["digest"] != f"sha256:{hashlib.sha256(corpo).hexdigest()}":
                raise ErroDeRelease(f"{anexo['name']} subiu com outro SHA-256")
    except ErroDeRelease:
        _apagar(pedir, token, rascunho["id"])
        raise
    return lido


def trocar(tag: str, titulo: str, notas: str, arquivos: dict[str, bytes], token: str, pedir=rede.pedir, agora=None, dormir=time.sleep) -> dict:
    """Põe `arquivos` na Release `tag`, sem que ninguém leia metade de cada versão. Devolve a Release, com `avisos` do que sobrou.

    A nova sobe inteira num rascunho com outra tag. Só depois de conferida a antiga vira rascunho e ela é publicada: são dois pedidos seguidos,
    porque duas Releases publicadas não dividem uma tag, e entre eles a tag fica sem Release. Quem ler nesse instante vê uma ausência, e não
    uma mistura. A antiga só é apagada com a nova no ar. Se a publicação falha, a nova é apagada e a antiga volta."""
    anterior = listar(pedir, token).get(tag)
    prefixo = f"{tag}-rascunho-"
    provisoria = prefixo + (agora or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    for tentativa in range(1, TENTATIVAS_DE_ENVIO + 1):
        try:
            nova = _enviar(pedir, token, provisoria, titulo, notas, arquivos)
            break
        except ErroDeRelease:
            if tentativa == TENTATIVAS_DE_ENVIO:
                raise
            dormir(ESPERA_ENTRE_ENVIOS_S)
    try:
        if anterior is not None:
            _marcar(pedir, token, anterior["id"], tag, rascunho=True)
        publicada = _marcar(pedir, token, nova["id"], tag, rascunho=False)
    except ErroDeRelease as erro:
        # A publicação pode ter valido sem a resposta chegar: a nova sai antes, para liberar a tag.
        _apagar(pedir, token, nova["id"])
        if anterior is None:
            raise
        try:
            _marcar(pedir, token, anterior["id"], tag, rascunho=False)
        except ErroDeRelease as outro:
            raise ErroDeRelease(f"{erro}. E a anterior não voltou ({outro}): pode ser que nenhuma versão ficou publicada. Ela está inteira como rascunho, no número "
                                f"{anterior['id']}, e a próxima coleta que passar publica de novo") from None
        raise ErroDeRelease(f"{erro}. A Release anterior voltou a ser publicada") from None
    # A antiga e o que uma execução interrompida tenha deixado. Rascunho de outra coisa não é daqui. A nova fica de fora pelo número: a lista
    # pode ainda mostrá-la como rascunho.
    sobras, avisos = {anterior["id"]} if anterior is not None else set(), []
    try:
        sobras |= {r["id"] for r in _todas(pedir, token) if r.get("draft") and (r["tag_name"] == tag or r["tag_name"].startswith(prefixo))}
    except ErroDeRelease as erro:
        avisos.append(str(erro))
    avisos += [aviso for numero in sorted(sobras - {nova["id"]}) if (aviso := _apagar(pedir, token, numero))]
    return publicada | {"avisos": avisos}
