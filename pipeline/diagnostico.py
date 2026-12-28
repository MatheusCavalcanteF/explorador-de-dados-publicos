"""Diagnóstico de alcance: cada fonte do plano, passo a passo e com tempo curto.

Separa DNS, conexão, TLS (ou boas-vindas do FTP) e resposta, para dizer em que passo a fonte
deixa de responder. Roda igual no runner e numa máquina local, para comparar os dois.
Uma fonte que falha não interrompe as outras. Todo corpo recebido fica só na memória:
só saem tamanho e hash e, nas páginas públicas do MDS, a classificação do HTML.

As fontes do grupo "roteiro" são as das fases depois da v1, do levantamento de 07/11/2026.
São informativas: nenhuma etapa depende delas, e o Publicar não as testa.
"""
from __future__ import annotations

import ftplib
import hashlib
import http.client
import os
import platform
import posixpath
import re
import socket
import ssl
import threading
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlsplit

from . import alcance, dtb, inep_cliente, rede

TEMPO_DNS = 10
TEMPO_CONEXAO = 10
TEMPO_RESPOSTA = 20
TEMPO_CORPO = 60
ENDERECOS_POR_FAMILIA = 2
# Quando a conexão abre e um passo seguinte para, a fonte é testada de novo no mesmo endereço,
# mudando uma coisa por vez. Segmento menor separa pacote grande perdido no caminho (MTU) de
# bloqueio na origem. Só X25519 tira a chave híbrida que o OpenSSL 3.5 oferece por padrão:
# medido com o OpenSSL 3.5.9, o ClientHello cai de 1.521 para 517 bytes e cabe num segmento.
MSS_REDUZIDO = 1200
GRUPO_CLASSICO = "X25519"
ROTULOS = {"so_x25519": "só X25519", f"mss_{MSS_REDUZIDO}": f"MSS {MSS_REDUZIDO}"}

# A API de serviços do IBGE saiu da coleta (a lista vem da DTB, e o período, da SIDRA), mas continua
# aqui para saber quando ela volta a aceitar o runner.
URL_LOCALIDADES = "https://servicodados.ibge.gov.br/api/v1/localidades/municipios"
URL_PERIODOS = "https://servicodados.ibge.gov.br/api/v3/agregados/6579/periodos"

ALVOS = [
    {"nome": "ibge_localidades", "url": URL_LOCALIDADES},
    {"nome": "ibge_agregados", "url": URL_PERIODOS},
    {"nome": "ibge_sidra", "url": "https://apisidra.ibge.gov.br/values/t/6579/n6/3548500/v/9324/p/last%201"},
    {"nome": "ibge_ftp", "url": "ftp://ftp.ibge.gov.br/Estimativas_de_Populacao/"},
    {"nome": "ibge_ftp_https", "url": "https://ftp.ibge.gov.br/Estimativas_de_Populacao/"},
    # Divisão Territorial Brasileira: de onde a coleta tira a lista oficial de municípios.
    {"nome": "ibge_geoftp_https", "url": f"{dtb.RAIZ}2025/DTB_2025.zip", "cabecalhos": {"Range": "bytes=0-1023"}},
    {"nome": "datasus_ftp", "url": f"ftp://ftp.datasus.gov.br{alcance.SIH_PASTA}/{alcance.SIH_ARQUIVO}"},
    # Fora do alcance obrigatório do Publicar até a F1c; este diagnóstico manual usa o cliente da F1c.
    {"nome": "inep", "url": alcance.INEP_URL, "cabecalhos": {"Range": "bytes=0-1023"}, "sonda": "inep"},
    {"nome": "pdet_ftp", "url": f"ftp://ftp.mtps.gov.br{alcance.CAGED_PASTA}/"},
    {"nome": "siconfi", "url": alcance.SICONFI_URL},
    # Controle: se nem o GitHub responde, o problema é do ambiente, não da fonte.
    {"nome": "controle_github", "url": "https://api.github.com/zen"},
]

# Um endereço por servidor de dados do levantamento, com a rota que respondeu na máquina local.
# Arquivos grandes só têm o primeiro KB pedido; nas APIs, uma linha. Ficam de fora a API do Portal
# da Transparência (pede cadastro e chave) e as páginas que só documentam a fonte.
UM_KB = {"Range": "bytes=0-1023"}
ROTEIRO = [
    # Agropecuária: PAM e PPM, um município e um ano, como no levantamento.
    {"nome": "ibge_sidra_pam", "url": "https://apisidra.ibge.gov.br/values/t/5457/n6/3543402/v/214/p/2024/c782/all?formato=json"},
    {"nome": "ibge_sidra_ppm", "url": "https://apisidra.ibge.gov.br/values/t/3939/n6/3543402/v/105/p/2024/c79/all?formato=json"},
    # Saúde ampliada: API (um estabelecimento do CNES), catálogo e arquivos (SINASC e vacinação ficam no S3).
    {"nome": "saude_api", "url": "https://apidadosabertos.saude.gov.br/cnes/estabelecimentos?limit=1&offset=0"},
    {"nome": "saude_catalogo", "url": "https://dadosabertos.saude.gov.br/dataset/sim"},
    {"nome": "saude_arquivos", "url": "https://s3.sa-east-1.amazonaws.com/ckan.saude.gov.br/SINASC/csv/SINASC_2024_csv.zip",
     "cabecalhos": UM_KB},
    # Assistência social: somente as páginas públicas, sem consultas nem execução de scripts.
    {"nome": "mds_vis_data", "url": "https://visdata.mds.gov.br/vis/data3/data-explorer.php",
     "cabecalhos": {"Accept-Encoding": "identity"}},
    {"nome": "mds_cecad", "url": "https://cecad.mds.gov.br/", "cabecalhos": {"Accept-Encoding": "identity"}},
    # Saneamento e segurança: planilhas no www.gov.br.
    {"nome": "sinisa", "url": "https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/saneamento/sinisa/"
                              "resultados-sinisa/copy_of_SINISA_GESTAO_MUNICIPAL_Informacoes_2024.xlsx", "cabecalhos": UM_KB},
    {"nome": "sinesp", "url": "https://www.gov.br/mj/pt-br/assuntos/sua-seguranca/seguranca-publica/estatistica/download/"
                              "dnsp-base-de-dados/bancovde-2024.xlsx/@@download/file", "cabecalhos": UM_KB},
    # Meio ambiente: PRODES e DETER no geoserver do TerraBrasilis; focos no servidor de dados do INPE.
    {"nome": "inpe_terrabrasilis", "url": "https://terrabrasilis.dpi.inpe.br/geoserver/ows?service=WFS&version=2.0.0"
                                          "&request=GetFeature&typeNames=prodes-legal-amz%3Ayearly_deforestation&count=1"
                                          "&outputFormat=application%2Fjson"},
    {"nome": "inpe_focos", "url": "https://dataserver-coids.inpe.br/queimadas/queimadas/focos/csv/diario/Brasil/"},
    # Eleições: arquivo nacional de votação no CDN e o catálogo do TSE.
    {"nome": "tse_cdn", "url": "https://cdn.tse.jus.br/estatistica/sead/odsele/votacao_candidato_munzona/"
                               "votacao_candidato_munzona_2024.zip", "cabecalhos": UM_KB},
    {"nome": "tse_catalogo", "url": "https://dadosabertos.tse.jus.br/dataset/resultados-2024"},
]
ALVOS += [{**alvo, "grupo": "roteiro"} for alvo in ROTEIRO]
PAGINAS_MDS = {"mds_vis_data", "mds_cecad"}
LIMITE_HTML_MDS = 512 * 1024

# Diagnóstico diário do INEP: um único pedido, sem nova tentativa nem repetição com outro ClientHello.
INEP_UMA_VEZ = {"nome": "inep", "url": alcance.INEP_URL, "cabecalhos": UM_KB}

_FAMILIA = {socket.AF_INET: "IPv4", socket.AF_INET6: "IPv6"}


class _Falha(Exception):
    """Falha com detalhes que valem registro, como o status de uma resposta de erro."""

    def __init__(self, mensagem, **detalhe):
        super().__init__(mensagem)
        self.detalhe = detalhe


class _Interrompido(Exception):
    """Um passo falhou; os seguintes dependem dele e não rodam."""

    def __init__(self, passo):
        super().__init__(passo)
        self.passo = passo


def _ms(inicio: float) -> int:
    return round((time.monotonic() - inicio) * 1000)


def _erro(e: BaseException) -> str:
    return f"{type(e).__name__}: {e}"[:300]


def _passo(passos: dict, nome: str, funcao):
    """Roda um passo, guarda tempo e detalhes e devolve o valor. Se falhar, interrompe a fonte."""
    inicio = time.monotonic()
    try:
        valor, detalhe = funcao()
    except Exception as e:
        passos[nome] = {"ok": False, "ms": _ms(inicio), "erro": _erro(e), **getattr(e, "detalhe", {})}
        raise _Interrompido(nome) from e
    passos[nome] = {"ok": True, "ms": _ms(inicio), **detalhe}
    return valor


def resolver(host: str, porta: int, tempo: float = TEMPO_DNS, consultar=socket.getaddrinfo):
    """getaddrinfo não aceita tempo limite, então a consulta roda numa thread que pode ser abandonada."""
    saida = {}

    def consulta():
        try:
            saida["enderecos"] = consultar(host, porta, type=socket.SOCK_STREAM)
        except Exception as e:
            saida["erro"] = e
    linha = threading.Thread(target=consulta, daemon=True)
    linha.start()
    linha.join(tempo)
    if linha.is_alive():
        raise TimeoutError(f"DNS sem resposta em {tempo} s")
    if "erro" in saida:
        raise saida["erro"]
    vistos, enderecos = set(), []
    for familia, _, _, _, sockaddr in saida["enderecos"]:
        if sockaddr[0] not in vistos:
            vistos.add(sockaddr[0])
            enderecos.append((familia, sockaddr))
    if not enderecos:
        raise _Falha("DNS sem endereços")
    return enderecos, {"enderecos": [{"endereco": s[0], "familia": _FAMILIA.get(f, str(f))} for f, s in enderecos]}


def _mss_suportado() -> bool:
    """O Linux aceita TCP_MAXSEG antes de conectar; o Windows recusa."""
    if not hasattr(socket, "TCP_MAXSEG"):
        return False
    with socket.socket() as sock:
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG, MSS_REDUZIDO)
        except OSError:
            return False
    return True


def _abrir(familia, sockaddr, mss=None) -> socket.socket:
    sock = socket.socket(familia, socket.SOCK_STREAM)
    try:
        if mss:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG, mss)
        sock.settimeout(TEMPO_CONEXAO)
        sock.connect(sockaddr)
    except BaseException:
        sock.close()
        raise
    return sock


def _conectar(enderecos, mss=None):
    """Tenta até dois endereços por família e fica com o primeiro que abrir, na ordem do DNS."""
    tentativas, escolhido, por_familia = [], None, {}
    for familia, sockaddr in enderecos:
        if por_familia.get(familia, 0) >= ENDERECOS_POR_FAMILIA:
            continue
        por_familia[familia] = por_familia.get(familia, 0) + 1
        tentativa = {"endereco": sockaddr[0], "familia": _FAMILIA.get(familia, str(familia))}
        inicio = time.monotonic()
        try:
            sock = _abrir(familia, sockaddr, mss)
        except OSError as e:
            tentativas.append({**tentativa, "ok": False, "ms": _ms(inicio), "erro": _erro(e)})
            continue
        tentativas.append({**tentativa, "ok": True, "ms": _ms(inicio)})
        if escolhido is None:
            escolhido = (sock, familia, sockaddr)
        else:
            sock.close()
    if escolhido is None:
        primeira = tentativas[0]["erro"] if tentativas else "sem endereço"
        raise _Falha(f"nenhum de {len(tentativas)} endereços abriu ({primeira})", tentativas=tentativas)
    return escolhido, {"endereco": escolhido[2][0], "tentativas": tentativas}


def _tls(sock: socket.socket, host: str, grupo: str | None = None):
    sock.settimeout(TEMPO_CONEXAO)
    contexto = ssl.create_default_context()
    if grupo:
        contexto.set_ecdh_curve(grupo)
    try:
        seguro = contexto.wrap_socket(sock, server_hostname=host)
    except BaseException:
        sock.close()
        raise
    return seguro, {"versao": seguro.version()}


def _pedir(sock, host: str, caminho: str, alvo: dict):
    conexao = http.client.HTTPSConnection(host, timeout=TEMPO_RESPOSTA)
    conexao.sock = sock
    sock.settimeout(TEMPO_RESPOSTA)
    conexao.request(alvo.get("metodo", "GET"), caminho,
                    headers={"User-Agent": rede.AGENTE, "Accept-Encoding": "gzip", **alvo.get("cabecalhos", {})})
    try:
        resposta = conexao.getresponse()
    except http.client.HTTPException:
        if alvo.get("nome") in PAGINAS_MDS:
            # A primeira linha de uma resposta inválida pode ser parte do próprio HTML.
            raise _Falha("resposta HTTP inválida") from None
        raise
    detalhe = {"status": resposta.status, "content_encoding": resposta.getheader("Content-Encoding"),
               "content_type": resposta.getheader("Content-Type")}
    # Não seguir redirecionamentos. No MDS, omitir também o destino e seus parâmetros.
    for chave, cabecalho in (("content_range", "Content-Range"), ("last_modified", "Last-Modified"), ("location", "Location")):
        if chave == "location" and alvo.get("nome") in PAGINAS_MDS:
            continue
        if resposta.getheader(cabecalho):
            detalhe[chave] = resposta.getheader(cabecalho)[:300]
    if resposta.status >= 400:
        raise _Falha(f"HTTP {resposta.status}", **detalhe)
    return resposta, detalhe


def _contar(prazo: float):
    """Recebe blocos e guarda só tamanho e hash, com prazo para o total."""
    limite, resumo, estado = time.monotonic() + prazo, hashlib.sha256(), {"bytes": 0}

    def receber(bloco: bytes):
        estado["bytes"] += len(bloco)
        resumo.update(bloco)
        if time.monotonic() > limite:
            raise TimeoutError(f"incompleto após {prazo} s, com {estado['bytes']} bytes")
    return receber, lambda: {"bytes": estado["bytes"], "sha256": resumo.hexdigest()}


def _corpo(resposta):
    receber, total = _contar(TEMPO_CORPO)
    while bloco := resposta.read(65536):
        receber(bloco)
    return None, total()


def _refresh_com_destino(valor):
    # O destino depois da pausa pode vir com ou sem o prefixo "url=".
    return bool(re.match(r"\s*\d+(?:\.\d*)?\s*[;,]\s*\S", valor or ""))


class _PaginaMDS(HTMLParser):
    """Indícios estáticos nas páginas públicas. Não interpreta scripts nem carrega recursos."""

    SEM_FECHAMENTO = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
                      "param", "source", "track", "wbr"}

    def __init__(self):
        super().__init__()
        self.textos, self.filtros = [], []
        self.ocultos = []
        self.controle = None
        self.abertos = set()
        self.raiz = self.script_externo = self.redireciona = self.tem_texto = False
        self.modulo_externo = self.div_com_id = self.div_vazio = False

    def handle_starttag(self, tag, attrs):
        self.div_com_id = False
        if self.ocultos:
            if tag == self.ocultos[-1]:
                self.ocultos.append(tag)
            return
        a = dict(attrs)
        if tag in self.SEM_FECHAMENTO:
            if tag == "meta" and (a.get("http-equiv") or "").lower() == "refresh":
                self.redireciona |= _refresh_com_destino(a.get("content"))
            return
        menu = re.search(r"\b(?:menu|navbar|navigation)\b", f"{a.get('id')} {a.get('class')} {a.get('role')}", re.I)
        oculto = re.search(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\b", a.get("style") or "", re.I)
        if (tag in ("nav", "menu", "footer", "noscript", "template", "style") or menu or oculto
                or "hidden" in a or a.get("aria-hidden") == "true"):
            self.ocultos.append(tag)
        elif tag in ("html", "body", "title", "script", "select"):
            self.abertos.add(tag)
            if tag == "script" and a.get("src"):
                self.script_externo = True
                self.modulo_externo |= (a.get("type") or "").lower() == "module"
        elif tag in ("option", "label", "button"):
            self.controle = tag
        elif tag == "app-root" or a.get("id") in ("root", "app", "__next"):
            self.raiz = True
        elif tag == "div" and "body" in self.abertos and (a.get("id") or "").strip():
            self.div_com_id = True

    def handle_endtag(self, tag):
        self.div_vazio |= tag == "div" and self.div_com_id
        self.div_com_id = False
        if self.ocultos:
            if tag == self.ocultos[-1]:
                self.ocultos.pop()
            return
        self.abertos.discard(tag)
        if tag == self.controle or (tag == "select" and self.controle == "option"):
            self.controle = None

    def handle_data(self, data):
        if self.ocultos or not data.strip():
            return
        if "script" in self.abertos:
            self.redireciona |= bool(re.match(
                r"\s*(?:/\*.*?\*/\s*)*+(?:(?:window|document|top|self)\.)?location\s*"
                r"(?:\.href\s*=(?!=)|=(?!=)|\.(?:replace|assign)\s*\()", data, re.S))
        else:
            self.textos.append(data)
            self.tem_texto |= "title" not in self.abertos
            if self.controle and "title" not in self.abertos:
                self.filtros.append(data)

    def classificar(self, nome):
        if self.abertos or self.ocultos or self.controle:
            return "inconclusiva"
        if self.redireciona:
            return "redirecionamento"
        texto = " ".join(" ".join(self.textos).lower().split())
        if re.search(r"manuten[cç][aã]o|indispon[ií]vel|fora do ar", texto):
            return "manutenção"
        filtros = " ".join(" ".join(self.filtros).lower().split())
        if nome == "mds_vis_data" and "cadastro único" in filtros and "bolsa família" in filtros:
            return "página de catálogo"
        carregador_cecad = nome == "mds_cecad" and self.div_vazio and self.modulo_externo
        if not self.tem_texto and (carregador_cecad or (self.raiz and self.script_externo)):
            return "carregador JavaScript"
        return "inconclusiva"


def _corpo_mds(resposta, nome):
    # Um byte a mais distingue uma página que cabe exatamente no limite de uma amostra.
    receber, total = _contar(TEMPO_CORPO)
    html = bytearray()
    try:
        while len(html) <= LIMITE_HTML_MDS:
            bloco = resposta.read(min(65536, LIMITE_HTML_MDS + 1 - len(html)))
            if not bloco:
                break
            receber(bloco)
            html.extend(bloco)
    except TimeoutError:
        raise TimeoutError("tempo esgotado na leitura da página") from None
    except Exception as e:
        raise _Falha(f"leitura da página interrompida ({type(e).__name__})") from None
    tamanho = resposta.getheader("Content-Length")
    if len(html) > LIMITE_HTML_MDS or (tamanho is not None and tamanho.strip() != str(len(html))):
        return None, {"bytes": len(html), "parcial": True, "pagina_mds": "inconclusiva"}
    detalhe = {**total(), "pagina_mds": "inconclusiva"}
    tipo = (resposta.getheader("Content-Type") or "").partition(";")[0].strip().lower()
    codificacao = (resposta.getheader("Content-Encoding") or "identity").lower()
    if resposta.status == 200 and tipo == "text/html" and codificacao == "identity":
        pagina = _PaginaMDS()
        try:
            pagina.feed(html.decode("utf-8-sig"))
            pagina.close()
        except (AssertionError, ValueError):
            # Marcação ou codificação inesperada. A mensagem de erro pode conter trechos da página.
            return None, detalhe
        detalhe["pagina_mds"] = pagina.classificar(nome)
    return None, detalhe


def _https(enderecos, host, caminho, alvo, passos, mss=None, grupo=None):
    sock = None
    try:
        sock, _, _ = _passo(passos, "conexao", lambda: _conectar(enderecos, mss))
        sock = _passo(passos, "tls", lambda: _tls(sock, host, grupo))
        resposta = _passo(passos, "resposta", lambda: _pedir(sock, host, caminho, alvo))
        if alvo.get("nome") in PAGINAS_MDS:
            if resposta.status in (301, 302, 303, 307, 308) or _refresh_com_destino(resposta.getheader("Refresh")):
                passos["resposta"]["pagina_mds"] = "redirecionamento"
            else:
                _passo(passos, "corpo", lambda: _corpo_mds(resposta, alvo["nome"]))
        else:
            _passo(passos, "corpo", lambda: _corpo(resposta))
    finally:
        if sock is not None:
            sock.close()


def sondar_https(alvo: dict, unico: bool = False) -> dict:
    """`unico`: uma só conexão, no primeiro endereço do DNS, e nenhuma repetição se falhar."""
    partes = urlsplit(alvo["url"])
    host, porta = partes.hostname, partes.port or 443
    caminho = partes.path + (f"?{partes.query}" if partes.query else "")
    item = {"url": alvo["url"], "host": host, "passos": {}}
    try:
        enderecos = _passo(item["passos"], "dns", lambda: resolver(host, porta))
        # Num pedido único, IPv4 primeiro: o runner não tem rota IPv6, e uma tentativa perdida ali gastaria o pedido do dia.
        primeiro = [next((e for e in enderecos if e[0] == socket.AF_INET), enderecos[0])]
        _https(primeiro if unico else enderecos, host, caminho, alvo, item["passos"])
    except _Interrompido as e:
        item["falhou_em"] = e.passo
        if unico:
            return item
        variacoes = []
        if e.passo == "tls":
            variacoes.append(("so_x25519", {"grupo": GRUPO_CLASSICO}))
        if e.passo in ("tls", "resposta", "corpo") and isinstance(e.__cause__, TimeoutError) and _mss_suportado():
            variacoes.append((f"mss_{MSS_REDUZIDO}", {"mss": MSS_REDUZIDO}))
        if variacoes:
            usado = [(f, s) for f, s in enderecos if s[0] == item["passos"]["conexao"]["endereco"]]
            for nome, ajuste in variacoes:
                repeticao = item.setdefault("repeticoes", {})[nome] = {**ajuste, "passos": {}}
                try:
                    _https(usado, host, caminho, alvo, repeticao["passos"], **ajuste)
                except _Interrompido as e2:
                    repeticao["falhou_em"] = e2.passo
    return item


def _baixar_ftp(ftp: ftplib.FTP, arquivo: str):
    tamanho = ftp.size(arquivo)
    receber, total = _contar(TEMPO_CORPO)
    ftp.retrbinary(f"RETR {arquivo}", receber)
    if total()["bytes"] != tamanho:
        raise _Falha(f"{total()['bytes']} bytes de {tamanho}", **total())
    return None, total()


def sondar_ftp(alvo: dict) -> dict:
    """Pasta terminada em / só é listada; caminho de arquivo também é baixado."""
    partes = urlsplit(alvo["url"])
    host = partes.hostname
    pasta, arquivo = posixpath.split(partes.path)
    item = {"url": alvo["url"], "host": host, "passos": {}}
    passos = item["passos"]
    ftp = ftplib.FTP(timeout=TEMPO_RESPOSTA, encoding="latin-1")
    try:
        enderecos = _passo(passos, "dns", lambda: resolver(host, 21))
        sock, _, sockaddr = _passo(passos, "conexao", lambda: _conectar(enderecos))
        sock.close()
        _passo(passos, "boas_vindas", lambda: (None, {"texto": ftp.connect(sockaddr[0], 21)[:120]}))
        _passo(passos, "login", lambda: (None, {"texto": ftp.login()[:120]}))
        _passo(passos, "pasta", lambda: (None, {"texto": ftp.cwd(pasta)[:120]}))
        _passo(passos, "listagem", lambda: (None, {"itens": len(ftp.nlst())}))
        if arquivo:
            _passo(passos, "download", lambda: _baixar_ftp(ftp, arquivo))
    except _Interrompido as e:
        item["falhou_em"] = e.passo
    finally:
        ftp.close()
    return item


def _preparar_inep(carregar, contexto):
    intermediario = carregar()
    ctx = contexto(intermediario)
    return (intermediario, ctx), {"intermediario": intermediario.resumo()}


def sondar_inep(alvo: dict, carregar=inep_cliente.carregar_intermediario, contexto=inep_cliente.contexto,
                pedir=inep_cliente.pedir, sem_intermediario=None) -> dict:
    """Sonda o INEP pelo cliente da F1c (intermediário da RNP e novas tentativas depois do reset).

    A sonda sem o intermediário roda como dado secundário, para detectar se o servidor passou a
    mandar a cadeia completa, sem derrubar o resultado principal.
    """
    partes = urlsplit(alvo["url"])
    host, porta = partes.hostname, partes.port or 443
    caminho = partes.path.lstrip("/") + (f"?{partes.query}" if partes.query else "")
    item = {"url": alvo["url"], "host": host, "passos": {}}
    try:
        _passo(item["passos"], "dns", lambda: resolver(host, porta))
        intermediario, ctx = _passo(item["passos"], "certificado", lambda: _preparar_inep(carregar, contexto))
        inicio = time.monotonic()
        try:
            resposta = pedir(caminho, ctx, intermediario, metodo="HEAD")
        except inep_cliente.ErroDeCertificado as e:
            item["passos"]["tls"] = {"ok": False, "ms": _ms(inicio), "erro": _erro(e)}
            raise _Interrompido("tls") from e
        except Exception as e:
            item["passos"]["resposta"] = {"ok": False, "ms": _ms(inicio), "erro": _erro(e)}
            raise _Interrompido("resposta") from e
        ms_pedido = _ms(inicio)
        verificada = resposta.get("cadeia") or []
        if not verificada or not verificada[-1].get("autoassinado"):
            erro_raiz = inep_cliente.ErroDeCertificado("a cadeia verificada não termina numa raiz autoassinada")
            item["passos"]["tls"] = {"ok": False, "ms": ms_pedido, "erro": _erro(erro_raiz)}
            raise _Interrompido("tls") from erro_raiz
        item["passos"]["tls"] = {
            "ok": True,
            "ms": ms_pedido,
            "versao": f"TLS até {verificada[-1]['assunto']}",
            "cadeia": [c["assunto"] for c in verificada],
            "intermediario_versionado_na_cadeia": intermediario.sha256 in {c["sha256"] for c in verificada},
            "tentativas_anteriores": resposta.get("tentativas") or [],
        }
        detalhe_resp = {"ok": resposta["status"] == 200, "ms": ms_pedido, "status": resposta["status"]}
        if resposta.get("bytes") is not None:
            detalhe_resp["bytes"] = resposta["bytes"]
        if resposta.get("last_modified"):
            detalhe_resp["last_modified"] = resposta["last_modified"]
        if resposta["status"] != 200:
            detalhe_resp["erro"] = f"HTTP {resposta['status']}"
            item["passos"]["resposta"] = detalhe_resp
            raise _Interrompido("resposta")
        item["passos"]["resposta"] = detalhe_resp
    except _Interrompido as e:
        item["falhou_em"] = e.passo

    if item["passos"].get("dns", {}).get("ok"):
        sonda_padrao = sem_intermediario or (lambda a: sondar_https(a, unico=True))
        try:
            secundaria = sonda_padrao(alvo)
        except Exception as e:
            item["sem_intermediario"] = {"ok": False, "falhou_em": "diagnostico", "erro": _erro(e)}
        else:
            ok_sec = "falhou_em" not in secundaria
            resumo_sec = {"ok": ok_sec}
            if ok_sec:
                resumo_sec["versao"] = (secundaria.get("passos", {}).get("tls") or {}).get("versao")
            else:
                passo_sec = secundaria["falhou_em"]
                resumo_sec["falhou_em"] = passo_sec
                resumo_sec["erro"] = (secundaria.get("erro")
                                      or (secundaria.get("passos", {}).get(passo_sec) or {}).get("erro", ""))
            item["sem_intermediario"] = resumo_sec
    return item


SONDAS = {"https": sondar_https, "ftp": sondar_ftp, "inep": sondar_inep}


def _ambiente() -> dict:
    return {"sistema": platform.platform(), "python": platform.python_version(), "openssl": ssl.OPENSSL_VERSION,
            "github_actions": os.environ.get("GITHUB_ACTIONS") == "true"}


def executar(alvos=ALVOS, sondas=SONDAS, agora=None) -> dict:
    """Cada fonte é testada sozinha; nem um defeito do próprio diagnóstico esconde as outras."""
    resultado = {"conferido_em": (agora or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 "ambiente": _ambiente(), "fontes": {}}
    for alvo in alvos:
        inicio = time.monotonic()
        try:
            chave = alvo.get("sonda") or urlsplit(alvo["url"]).scheme
            item = sondas[chave](alvo)
        except Exception as e:
            item = {"url": alvo["url"], "passos": {}, "falhou_em": "diagnostico", "erro": _erro(e)}
        item["ok"] = "falhou_em" not in item
        item["ms_total"] = _ms(inicio)
        if alvo.get("grupo"):
            item["grupo"] = alvo["grupo"]
        resultado["fontes"][alvo["nome"]] = item
    return resultado


def inep_uma_vez(agora=None) -> dict:
    """O teste da hipótese de bloqueio por excesso de pedidos: um pedido por dia, nada além dele."""
    return executar([INEP_UMA_VEZ], {"https": lambda alvo: sondar_https(alvo, unico=True)}, agora)


# Resumo em Markdown, para o resumo da execução no GitHub e para comparar com a máquina local.

def _s(ms: int) -> str:
    return f"{ms / 1000:.1f} s".replace(".", ",")


def _tamanho(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f} MB".replace(".", ",")
    return f"{n / 1000:.1f} KB".replace(".", ",") if n >= 1000 else f"{n} B"


def _celula(texto: str) -> str:
    return texto.replace("|", "\\|").replace("\n", " ")


def _texto_dns(p: dict) -> str:
    dns = p.get("dns")
    if dns is None:
        return "—"
    if not dns["ok"]:
        return f"falhou em {_s(dns['ms'])}"
    familias = [e["familia"] for e in dns["enderecos"]]
    return f"{_s(dns['ms'])} · " + ", ".join(f"{familias.count(f)} {f}" for f in dict.fromkeys(familias))


def _texto_conexao(p: dict) -> str:
    conexao = p.get("conexao")
    if conexao is None:
        return "—"
    return "; ".join(f"{t['familia']} {'ok' if t['ok'] else 'falhou'} em {_s(t['ms'])}"
                     for t in conexao.get("tentativas", [])) or conexao.get("erro", "—")


def _texto_meio(p: dict) -> str:
    if "tls" in p:
        tls = p["tls"]
        return f"{tls['versao']} em {_s(tls['ms'])}" if tls["ok"] else f"falhou em {_s(tls['ms'])}"
    partes = []
    for nome, rotulo in (("boas_vindas", "boas-vindas"), ("login", "login"), ("listagem", "listagem")):
        if nome in p:
            extra = f" ({p[nome]['itens']} itens)" if p[nome]["ok"] and "itens" in p[nome] else ""
            partes.append(f"{rotulo} {'' if p[nome]['ok'] else 'falhou '}em {_s(p[nome]['ms'])}{extra}")
    return " · ".join(partes) or "—"


def _texto_resposta(p: dict) -> str:
    if "resposta" in p:
        resposta, corpo = p["resposta"], p.get("corpo")
        texto = f"HTTP {resposta['status']}" if "status" in resposta else "sem resposta"
        if resposta.get("location"):
            texto += f" para {resposta['location'][:80]}"
        texto += f" em {_s(resposta['ms'])}"
        if corpo is not None:
            parcial = "leitura parcial de " if corpo.get("parcial") else ""
            texto += f" · {parcial}{_tamanho(corpo['bytes'])} em {_s(corpo['ms'])}" if corpo["ok"] else " · corpo incompleto"
        return texto
    if "download" in p:
        d = p["download"]
        return f"{_tamanho(d['bytes'])} em {_s(d['ms'])}" if d["ok"] else f"download falhou em {_s(d['ms'])}"
    return "—"


def _texto_sucesso(passos: dict) -> str:
    pagina = passos.get("corpo", {}).get("pagina_mds") or passos.get("resposta", {}).get("pagina_mds")
    return f"HTTP alcançado · {pagina} · extração não testada" if pagina else "ok"


def _texto_resultado(item: dict) -> str:
    if item["ok"]:
        texto = _texto_sucesso(item["passos"])
    else:
        passo = item["falhou_em"]
        erro = item.get("erro") or item["passos"].get(passo, {}).get("erro", "")
        texto = f"**falhou em {passo}**: {erro}"
    tentativas = (item.get("passos", {}).get("tls") or {}).get("tentativas_anteriores") or []
    if tentativas:
        texto += f" ({len(tentativas)} tentativa(s) antes)"
    for nome, repeticao in item.get("repeticoes", {}).items():
        estado = f"falhou em {repeticao['falhou_em']}" if "falhou_em" in repeticao else _texto_sucesso(repeticao["passos"])
        texto += f"; de novo com {ROTULOS.get(nome, nome)}: {estado}"
    sec = item.get("sem_intermediario")
    if sec is not None:
        if sec["ok"]:
            texto += "; sem intermediário: ok (cadeia completa no servidor)"
        else:
            texto += f"; sem intermediário: falhou em {sec['falhou_em']}"
    return texto


def resumo(resultado: dict) -> str:
    ambiente = resultado["ambiente"]
    onde = "GitHub Actions" if ambiente["github_actions"] else "máquina local"
    linhas = [f"### Alcance das fontes ({onde})", "",
              f"{resultado['conferido_em']} · {ambiente['sistema']} · Python {ambiente['python']} · {ambiente['openssl']}"]
    grupos = {"plano": "Fontes do plano", "roteiro": "Fontes do roteiro depois da v1 (informativo, nenhuma etapa depende delas)"}
    for grupo, titulo in grupos.items():
        fontes = {n: i for n, i in resultado["fontes"].items() if i.get("grupo", "plano") == grupo}
        if not fontes:
            continue
        linhas += ["", f"**{titulo}**", "", "| Fonte | DNS | Conexão | TLS ou FTP | Resposta | Total | Resultado |",
                   "|---|---|---|---|---|---:|---|"]
        for nome, item in fontes.items():
            p = item["passos"]
            celulas = [f"`{nome}`", _texto_dns(p), _texto_conexao(p), _texto_meio(p), _texto_resposta(p),
                       _s(item["ms_total"]), _texto_resultado(item)]
            linhas.append("| " + " | ".join(_celula(c) for c in celulas) + " |")
    linhas += ["", "Endereços usados:", ""]
    for nome, item in resultado["fontes"].items():
        conexao = item["passos"].get("conexao", {})
        enderecos = [e["endereco"] for e in item["passos"].get("dns", {}).get("enderecos", [])]
        linhas.append(f"- `{nome}` ({item.get('host', '?')}): DNS {', '.join(enderecos) or '—'}; "
                      f"conexão por {conexao.get('endereco', '—')}")
    return "\n".join(linhas) + "\n"
