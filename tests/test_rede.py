import gzip
import http.client
import io
import urllib.error

import pytest

from pipeline import rede


class Aberta(io.BytesIO):
    def __init__(self, corpo, status=200, cabecalhos=None):
        super().__init__(corpo)
        self.status = status
        self.headers = cabecalhos or {}


def roteiro(monkeypatch, passos):
    chamadas = []

    def urlopen(pedido, timeout):
        chamadas.append(pedido.full_url)
        passo = passos.pop(0)
        if isinstance(passo, Exception):
            raise passo
        return passo
    monkeypatch.setattr(rede.urllib.request, "urlopen", urlopen)
    return chamadas


def test_tenta_de_novo_em_falha_de_rede(monkeypatch):
    chamadas = roteiro(monkeypatch, [urllib.error.URLError("reset"), Aberta(b"ok")])
    assert rede.pedir("https://x", dormir=lambda s: None).corpo == b"ok"
    assert len(chamadas) == 2


def test_4xx_volta_sem_repetir(monkeypatch):
    erro = urllib.error.HTTPError("https://x", 404, "Not Found", {}, io.BytesIO(b"nada"))
    chamadas = roteiro(monkeypatch, [erro])
    assert rede.pedir("https://x", dormir=lambda s: None).status == 404
    assert len(chamadas) == 1


def test_5xx_esgota_as_tentativas(monkeypatch):
    erros = [urllib.error.HTTPError("https://x", 503, "Busy", {}, io.BytesIO(b"")) for _ in range(3)]
    roteiro(monkeypatch, erros)
    with pytest.raises(rede.ErroDeRede, match="HTTP 503"):
        rede.pedir("https://x", dormir=lambda s: None)


def test_descomprime_gzip_so_quando_pedido(monkeypatch):
    comprimido = gzip.compress(b'{"a": 1}')
    roteiro(monkeypatch, [Aberta(comprimido, cabecalhos={"Content-Encoding": "gzip"}),
                          Aberta(comprimido, cabecalhos={"Content-Encoding": "gzip"})])
    assert rede.pedir("https://x").corpo == b'{"a": 1}'
    assert rede.pedir("https://x", descomprimir=False).corpo == comprimido


class Cortada(Aberta):
    """A conexão cai no meio do corpo: o servidor prometeu mais do que mandou."""

    def read(self, *args):
        raise http.client.IncompleteRead(b"0123456789", 990)


INTEIRO = gzip.compress(b'[{"id": 1}]' * 50)


@pytest.mark.parametrize("corpo, erro", [
    (INTEIRO[:-12], "EOFError"), (INTEIRO[:10] + b"\xff" * 40, "error"), (b"<html>manutencao</html>", "BadGzipFile"),
])
def test_gzip_que_nao_abre_e_falha_de_rede_e_tenta_de_novo(monkeypatch, corpo, erro):
    estragada = lambda: Aberta(corpo, cabecalhos={"Content-Encoding": "gzip"})
    chamadas = roteiro(monkeypatch, [estragada(), Aberta(INTEIRO, cabecalhos={"Content-Encoding": "gzip"})])
    assert rede.pedir("https://x", dormir=lambda s: None).corpo == b'[{"id": 1}]' * 50 and len(chamadas) == 2
    roteiro(monkeypatch, [estragada() for _ in range(3)])
    with pytest.raises(rede.ErroDeRede, match=rf"não respondeu após 3 tentativas \({erro}: "):
        rede.pedir("https://x", dormir=lambda s: None)
    # Quem pede o corpo como veio não depende de ele abrir.
    roteiro(monkeypatch, [estragada()])
    assert rede.pedir("https://x", descomprimir=False).corpo == corpo


def test_corpo_cortado_e_falha_de_rede_e_tenta_de_novo(monkeypatch):
    # IncompleteRead não é OSError: sem tratamento próprio, passaria por erro do programa e pararia quem isola falha de fonte.
    chamadas = roteiro(monkeypatch, [Cortada(b""), Aberta(b"inteiro")])
    assert rede.pedir("https://x", dormir=lambda s: None).corpo == b"inteiro" and len(chamadas) == 2
    roteiro(monkeypatch, [Cortada(b"") for _ in range(3)])
    with pytest.raises(rede.ErroDeRede, match="IncompleteRead"):
        rede.pedir("https://x", dormir=lambda s: None)


def test_corpo_e_metodo_vao_no_pedido(monkeypatch):
    pedidos = []
    def abrir(pedido, timeout):
        pedidos.append((pedido.get_method(), pedido.data, pedido.get_header("Content-type")))
        return Aberta(b"{}")
    monkeypatch.setattr(rede.urllib.request, "urlopen", abrir)
    rede.pedir("https://x", metodo="PATCH", corpo=b'{"draft": false}', cabecalhos={"Content-Type": "application/json"})
    rede.pedir("https://x")
    assert pedidos == [("PATCH", b'{"draft": false}', "application/json"), ("GET", None, None)]
