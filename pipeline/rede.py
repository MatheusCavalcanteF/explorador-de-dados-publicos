"""Pedidos HTTP com tempo limite, novas tentativas e identificação do projeto. Os testes injetam um substituto."""
from __future__ import annotations

import gzip
import hashlib
import http.client
import time
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass

from . import projeto

AGENTE = f"{projeto.NOME_CURTO} (+{projeto.REPOSITORIO})"


class ErroDeRede(RuntimeError):
    """A fonte não respondeu depois de todas as tentativas."""


@dataclass
class Resposta:
    status: int
    cabecalhos: dict
    corpo: bytes
    segundos: float

    def cabecalho(self, nome: str) -> str | None:
        alvo = nome.lower()
        return next((v for k, v in self.cabecalhos.items() if k.lower() == alvo), None)


def sha256(dados: bytes) -> str:
    return hashlib.sha256(dados).hexdigest()


def pedir(url: str, metodo: str = "GET", cabecalhos: dict | None = None, tentativas: int = 3,
          espera: float = 5.0, tempo: float = 60, descomprimir: bool = True, dormir=time.sleep,
          corpo: bytes | None = None) -> Resposta:
    """`corpo` é o que o pedido envia, em POST e PATCH. Repete em falha de rede e em 5xx; 4xx volta como resposta, para quem chamou decidir. Conexão que cai no meio do corpo
    (IncompleteRead, que não é OSError) também é falha de rede, e resposta em gzip que não abre, também."""
    ultimo = None
    for tentativa in range(tentativas):
        pedido = urllib.request.Request(url, data=corpo, method=metodo, headers={"User-Agent": AGENTE, **(cabecalhos or {})})
        inicio = time.monotonic()
        try:
            with urllib.request.urlopen(pedido, timeout=tempo) as r:
                lido = r.read()
                resposta = Resposta(r.status, dict(r.headers.items()), lido, time.monotonic() - inicio)
            # A API de serviços do IBGE responde em gzip mesmo sem pedir.
            if descomprimir and (resposta.cabecalho("Content-Encoding") == "gzip" or lido[:2] == b"\x1f\x8b"):
                resposta.corpo = gzip.decompress(lido)
            return resposta
        except urllib.error.HTTPError as e:
            resposta = Resposta(e.code, dict(e.headers.items()), e.read(), time.monotonic() - inicio)
            if e.code < 500:
                return resposta
            ultimo = f"HTTP {e.code}"
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError, http.client.HTTPException, EOFError, zlib.error) as e:
            ultimo = f"{type(e).__name__}: {getattr(e, 'reason', e)}"
        if tentativa + 1 < tentativas:
            dormir(espera * (tentativa + 1))
    raise ErroDeRede(f"{url} não respondeu após {tentativas} tentativas ({ultimo})")
