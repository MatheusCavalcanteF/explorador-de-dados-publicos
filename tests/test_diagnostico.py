import hashlib
import io
import json
import socket
import time
from urllib.parse import urlsplit

import pytest

from pipeline import diagnostico

V4, V6 = socket.AF_INET, socket.AF_INET6


class SocketFalso:
    def __init__(self, familia, sockaddr, mss=None):
        self.familia, self.sockaddr, self.mss = familia, sockaddr, mss
        self.fechado = False

    def settimeout(self, tempo):
        pass

    def close(self):
        self.fechado = True


def enderecos(*lista):
    return lambda host, porta: ([(f, (ip, porta)) for f, ip in lista],
                                {"enderecos": [{"endereco": ip, "familia": "IPv6" if f == V6 else "IPv4"} for f, ip in lista]})


def test_dns_sem_resposta_tem_tempo_limite():
    def lento(*args, **kwargs):
        time.sleep(2)
    inicio = time.monotonic()
    with pytest.raises(TimeoutError):
        diagnostico.resolver("x", 443, tempo=0.05, consultar=lento)
    assert time.monotonic() - inicio < 1


def test_dns_tira_enderecos_repetidos():
    respostas = [(V4, 1, 6, "", ("10.0.0.1", 443)), (V4, 1, 6, "", ("10.0.0.1", 443)), (V6, 1, 6, "", ("::1", 443, 0, 0))]
    lista, detalhe = diagnostico.resolver("x", 443, consultar=lambda *a, **k: respostas)
    assert [s[0] for _, s in lista] == ["10.0.0.1", "::1"]
    assert [e["familia"] for e in detalhe["enderecos"]] == ["IPv4", "IPv6"]


def test_conexao_recusada_para_a_fonte_e_testa_no_maximo_dois_por_familia(monkeypatch):
    monkeypatch.setattr(diagnostico, "resolver", enderecos((V4, "10.0.0.1"), (V4, "10.0.0.2"), (V4, "10.0.0.3"), (V6, "::1")))

    def recusar(familia, sockaddr, mss=None):
        raise TimeoutError("timed out")
    monkeypatch.setattr(diagnostico, "_abrir", recusar)
    item = diagnostico.sondar_https({"url": "https://fonte.gov.br/api"})
    assert item["falhou_em"] == "conexao" and "tls" not in item["passos"]
    assert [t["endereco"] for t in item["passos"]["conexao"]["tentativas"]] == ["10.0.0.1", "10.0.0.2", "::1"]
    # Conexão que nem abre não depende de pacote nem de ClientHello: não há repetição.
    assert "repeticoes" not in item


@pytest.fixture
def tls_falha(monkeypatch):
    """Conexão abre, TLS falha com o erro dado, salvo quando o grupo da lista resolve."""
    monkeypatch.setattr(diagnostico, "resolver", enderecos((V4, "10.0.0.1"), (V4, "10.0.0.2")))
    monkeypatch.setattr(diagnostico, "_mss_suportado", lambda: True)
    abertos, grupos = [], []

    def abrir(familia, sockaddr, mss=None):
        abertos.append(SocketFalso(familia, sockaddr, mss))
        return abertos[-1]

    def usar(erro, resolve_com=None):
        def tls(sock, host, grupo=None):
            grupos.append(grupo)
            if grupo is None or grupo != resolve_com:
                raise erro
            return sock, {"versao": "TLSv1.3"}

        def pedir(sock, host, caminho, alvo):
            return io.BytesIO(b"ok"), {"status": 200}
        monkeypatch.setattr(diagnostico, "_abrir", abrir)
        monkeypatch.setattr(diagnostico, "_tls", tls)
        monkeypatch.setattr(diagnostico, "_pedir", pedir)
        return diagnostico.sondar_https({"url": "https://fonte.gov.br/api"})
    usar.abertos, usar.grupos = abertos, grupos
    return usar


def test_tls_parado_repete_no_mesmo_endereco_com_clienthello_pequeno_e_mss_menor(tls_falha):
    item = tls_falha(TimeoutError("The handshake operation timed out"))
    assert item["falhou_em"] == "tls"
    assert {n: r["falhou_em"] for n, r in item["repeticoes"].items()} == {"so_x25519": "tls", "mss_1200": "tls"}
    assert [(s.sockaddr[0], s.mss) for s in tls_falha.abertos] == [
        ("10.0.0.1", None), ("10.0.0.2", None), ("10.0.0.1", None), ("10.0.0.1", diagnostico.MSS_REDUZIDO)]
    assert tls_falha.grupos == [None, "X25519", None]
    assert all(s.fechado for s in tls_falha.abertos)


def test_tls_com_reset_repete_so_com_clienthello_pequeno(tls_falha):
    item = tls_falha(ConnectionResetError(104, "Connection reset by peer"), resolve_com="X25519")
    assert item["falhou_em"] == "tls" and list(item["repeticoes"]) == ["so_x25519"]
    assert "falhou_em" not in item["repeticoes"]["so_x25519"]
    assert item["repeticoes"]["so_x25519"]["passos"]["corpo"]["bytes"] == 2
    linha = diagnostico._texto_resultado({**item, "ok": False})
    assert linha.endswith("de novo com só X25519: ok")


class FtpFalso:
    def __init__(self, conteudo, tamanho=None):
        self.conteudo = conteudo
        self.tamanho = len(conteudo) if tamanho is None else tamanho

    def __call__(self, timeout, encoding):
        return self

    def connect(self, host, porta):
        return "220 bem-vindo"

    def login(self):
        return "230 ok"

    def cwd(self, pasta):
        self.pasta = pasta
        return "250 ok"

    def nlst(self):
        return ["RDRR2501.dbc", "RDSP2608.dbc"]

    def size(self, nome):
        return self.tamanho

    def retrbinary(self, comando, receber):
        receber(self.conteudo[:3])
        receber(self.conteudo[3:])

    def close(self):
        pass


@pytest.fixture
def ftp_falso(monkeypatch):
    monkeypatch.setattr(diagnostico, "resolver", enderecos((V4, "10.0.0.9")))
    monkeypatch.setattr(diagnostico, "_abrir", SocketFalso)

    def usar(ftp):
        monkeypatch.setattr(diagnostico.ftplib, "FTP", ftp)
        return diagnostico.sondar_ftp({"url": "ftp://ftp.fonte.gov.br/dados/RDRR2501.dbc"})
    return usar


def test_ftp_baixa_na_memoria_e_guarda_so_tamanho_e_hash(ftp_falso):
    conteudo = b"\x03linha de internacao"
    item = ftp_falso(FtpFalso(conteudo))
    assert "falhou_em" not in item
    assert item["passos"]["listagem"]["itens"] == 2
    assert item["passos"]["download"]["bytes"] == len(conteudo)
    assert item["passos"]["download"]["sha256"] == hashlib.sha256(conteudo).hexdigest()
    assert "linha de internacao" not in json.dumps(item)


def test_ftp_recusa_download_truncado(ftp_falso):
    item = ftp_falso(FtpFalso(b"\x03abc", tamanho=999))
    assert item["falhou_em"] == "download" and "de 999" in item["passos"]["download"]["erro"]


def test_uma_fonte_fora_nao_interrompe_as_outras():
    def sonda(alvo):
        host = urlsplit(alvo["url"]).hostname
        if host == "quebrada":
            raise RuntimeError("defeito na sonda")
        passos = {"dns": {"ok": True, "ms": 3, "enderecos": [{"endereco": "10.0.0.1", "familia": "IPv4"}]}}
        if host == "fora":
            passos["conexao"] = {"ok": False, "ms": 10000, "erro": "_Falha: nenhum de 1 endereços abriu",
                                 "tentativas": [{"endereco": "10.0.0.1", "familia": "IPv4", "ok": False, "ms": 10000,
                                                 "erro": "TimeoutError: timed out"}]}
            return {"url": alvo["url"], "host": host, "passos": passos, "falhou_em": "conexao"}
        return {"url": alvo["url"], "host": host, "passos": passos}
    alvos = [{"nome": "fora", "url": "https://fora/"}, {"nome": "quebrada", "url": "ftp://quebrada/"},
             {"nome": "boa", "url": "https://boa/"}]
    resultado = diagnostico.executar(alvos, {"https": sonda, "ftp": sonda})
    fontes = resultado["fontes"]
    assert list(fontes) == ["fora", "quebrada", "boa"]
    assert fontes["boa"]["ok"] is True
    assert fontes["fora"]["ok"] is False and fontes["fora"]["falhou_em"] == "conexao"
    assert fontes["quebrada"]["falhou_em"] == "diagnostico" and "defeito na sonda" in fontes["quebrada"]["erro"]

    texto = diagnostico.resumo(resultado)
    linhas = {linha.split(" | ")[0]: linha for linha in texto.splitlines() if linha.startswith("| `")}
    assert set(linhas) == {"| `fora`", "| `quebrada`", "| `boa`"}
    assert "IPv4 falhou em 10,0 s" in linhas["| `fora`"] and "**falhou em conexao**" in linhas["| `fora`"]
    assert linhas["| `boa`"].endswith("| ok |")


def test_resumo_escapa_barra_vertical_do_erro():
    resultado = {"conferido_em": "2026-11-07T00:00:00Z", "fontes": {},
                 "ambiente": {"sistema": "Linux", "python": "3.14", "openssl": "OpenSSL 3", "github_actions": True}}
    resultado["fontes"]["x"] = {"url": "https://x/", "host": "x", "ok": False, "falhou_em": "diagnostico",
                                "erro": "a | b", "passos": {}, "ms_total": 5}
    linha = next(linha for linha in diagnostico.resumo(resultado).splitlines() if linha.startswith("| `x`"))
    assert "a \\| b" in linha and linha.count(" | ") == 6


def test_inep_uma_vez_faz_um_pedido_so_no_primeiro_ipv4_sem_repeticao(monkeypatch):
    monkeypatch.setattr(diagnostico, "resolver", enderecos((V6, "::1"), (V4, "10.0.0.1"), (V4, "10.0.0.2")))
    abertos, pedidos = [], []

    def abrir(familia, sockaddr, mss=None):
        abertos.append(SocketFalso(familia, sockaddr, mss))
        return abertos[-1]

    def tls(sock, host, grupo=None):
        raise ConnectionResetError(104, "Connection reset by peer")
    monkeypatch.setattr(diagnostico, "_abrir", abrir)
    monkeypatch.setattr(diagnostico, "_tls", tls)
    item = diagnostico.inep_uma_vez()["fontes"]["inep"]
    assert item["falhou_em"] == "tls" and "repeticoes" not in item and item["ok"] is False
    assert [s.sockaddr[0] for s in abertos] == ["10.0.0.1"] and abertos[0].fechado

    abertos.clear()

    def pedir(sock, host, caminho, alvo):
        pedidos.append((caminho, alvo.get("cabecalhos")))
        return io.BytesIO(b"PK\x03\x04"), {"status": 206, "content_range": "bytes 0-1023/999"}
    monkeypatch.setattr(diagnostico, "_tls", lambda sock, host, grupo=None: (sock, {"versao": "TLSv1.3"}))
    monkeypatch.setattr(diagnostico, "_pedir", pedir)
    item = diagnostico.inep_uma_vez()["fontes"]["inep"]
    assert item["ok"] is True and len(abertos) == 1
    assert pedidos == [("/dados_abertos/microdados_censo_escolar_2024.zip", {"Range": "bytes=0-1023"})]


def test_fontes_do_roteiro_sao_informativas_e_tem_tabela_propria():
    from pipeline import alcance
    roteiro = [a for a in diagnostico.ALVOS if a.get("grupo") == "roteiro"]
    nomes = {a["nome"] for a in roteiro}
    assert {"ibge_sidra_pam", "ibge_sidra_ppm", "saude_api", "saude_arquivos", "mds_vis_data", "sinisa", "sinesp",
            "inpe_terrabrasilis", "inpe_focos", "tse_cdn"} <= nomes
    assert len({a["nome"] for a in diagnostico.ALVOS}) == len(diagnostico.ALVOS)
    # Nada do roteiro entra no alcance obrigatório do Publicar, e nada pede chave.
    assert not nomes & set(alcance.ALVOS)
    assert all(a["url"].startswith("https://") and "portaldatransparencia" not in a["url"] for a in roteiro)

    def sonda(alvo):
        return {"url": alvo["url"], "host": "x", "passos": {}}
    resultado = diagnostico.executar([diagnostico.ALVOS[0], roteiro[0]], {"https": sonda, "ftp": sonda})
    assert resultado["fontes"][roteiro[0]["nome"]]["grupo"] == "roteiro"
    texto = diagnostico.resumo(resultado)
    assert "**Fontes do plano**" in texto and "**Fontes do roteiro depois da v1" in texto
    assert texto.index(f"`{diagnostico.ALVOS[0]['nome']}`") < texto.index("**Fontes do roteiro") < texto.index(f"`{roteiro[0]['nome']}`")


def test_resumo_mostra_para_onde_a_fonte_redireciona():
    passos = {"resposta": {"ok": True, "ms": 120, "status": 302, "location": "https://www.gov.br/mds/pt-br/avisos"}}
    assert diagnostico._texto_resposta(passos) == "HTTP 302 para https://www.gov.br/mds/pt-br/avisos em 0,1 s"


def test_diagnostico_manual_pode_deixar_o_inep_de_fora(monkeypatch, tmp_path):
    from pipeline.__main__ import main
    vistos = []

    def executar(alvos):
        vistos.extend(a["nome"] for a in alvos)
        return {"conferido_em": "2026-11-08T00:00:00Z", "fontes": {},
                "ambiente": {"sistema": "Linux", "python": "3.14", "openssl": "OpenSSL 3", "github_actions": True}}
    monkeypatch.setattr(diagnostico, "executar", executar)
    assert main(["diagnostico", "--saida", str(tmp_path), "--pular", "inep"]) == 0
    assert "inep" not in vistos and "datasus_ftp" in vistos and "tse_cdn" in vistos


# --- Sonda do INEP no Alcance usando o cliente da F1c ---------------------------------------------------------

def _alvo_inep():
    return next(a for a in diagnostico.ALVOS if a["nome"] == "inep")


def _cadeia_inep():
    from pipeline import inep_cliente
    return [
        {"assunto": "*.inep.gov.br", "emissor": "RNP ICPEdu GR46 OV TLS CA 2025", "autoassinado": False, "sha256": "f" * 64},
        {"assunto": "RNP ICPEdu GR46 OV TLS CA 2025", "emissor": "GlobalSign Root R46", "autoassinado": False,
         "sha256": inep_cliente.INTERMEDIARIO_SHA256},
        {"assunto": "GlobalSign Root R46", "emissor": "GlobalSign Root R46", "autoassinado": True, "sha256": "a" * 64},
    ]


def test_sondar_inep_usa_cliente_f1c_e_mantem_sonda_sem_intermediario_como_secundaria(monkeypatch):
    from datetime import datetime, timezone
    from pipeline import inep_cliente
    monkeypatch.setattr(diagnostico, "resolver", enderecos((V4, "200.130.24.15")))
    interm = inep_cliente.carregar_intermediario(agora=datetime(2026, 11, 20, tzinfo=timezone.utc))
    chamadas = []

    def pedir(caminho, ctx, intermediario, metodo="HEAD"):
        chamadas.append((caminho, metodo, intermediario.sha256))
        return {"url": f"https://{inep_cliente.HOST}/{caminho}", "status": 200, "bytes": 33829396,
                "last_modified": "Wed, 08 Jul 2026 12:22:27 GMT", "cadeia": _cadeia_inep(),
                "tentativas": [{"passo": "tls", "erro": "reset", "ms": 121, "espera_s": 2}], "s": 2.3}

    def sem_interm(alvo):
        return {"url": alvo["url"], "host": inep_cliente.HOST, "falhou_em": "tls",
                "passos": {"tls": {"ok": False, "ms": 120, "erro": "SSLCertVerificationError: unable to get local issuer certificate"}}}

    resultado = diagnostico.executar(
        [_alvo_inep()],
        {**diagnostico.SONDAS, "inep": lambda a: diagnostico.sondar_inep(
            a, carregar=lambda: interm, contexto=lambda i: object(), pedir=pedir, sem_intermediario=sem_interm)},
    )
    item = resultado["fontes"]["inep"]
    assert item["ok"] is True
    assert chamadas == [("dados_abertos/microdados_censo_escolar_2024.zip", "HEAD", interm.sha256)]
    assert item["passos"]["tls"]["intermediario_versionado_na_cadeia"] is True
    assert item["passos"]["resposta"]["status"] == 200 and item["passos"]["resposta"]["bytes"] == 33829396
    assert item["sem_intermediario"]["ok"] is False and item["sem_intermediario"]["falhou_em"] == "tls"
    linha = next(l for l in diagnostico.resumo(resultado).splitlines() if l.startswith("| `inep`"))
    assert "TLS até GlobalSign Root R46" in linha
    assert "ok (1 tentativa(s) antes); sem intermediário: falhou em tls" in linha


def test_sondar_inep_sinaliza_quando_servidor_manda_cadeia_completa_sem_intermediario(monkeypatch):
    from datetime import datetime, timezone
    from pipeline import inep_cliente
    monkeypatch.setattr(diagnostico, "resolver", enderecos((V4, "200.130.24.15")))
    interm = inep_cliente.carregar_intermediario(agora=datetime(2026, 11, 20, tzinfo=timezone.utc))

    def pedir(caminho, ctx, intermediario, metodo="HEAD"):
        return {"url": f"https://{inep_cliente.HOST}/{caminho}", "status": 200, "bytes": 100,
                "last_modified": "Wed, 08 Jul 2026 12:22:27 GMT", "cadeia": _cadeia_inep(),
                "tentativas": [], "s": 0.2}

    def sem_interm(alvo):
        return {"url": alvo["url"], "host": inep_cliente.HOST, "passos": {"tls": {"ok": True, "ms": 90, "versao": "TLSv1.2"}}}

    resultado = diagnostico.executar(
        [_alvo_inep()],
        {**diagnostico.SONDAS, "inep": lambda a: diagnostico.sondar_inep(
            a, carregar=lambda: interm, contexto=lambda i: object(), pedir=pedir, sem_intermediario=sem_interm)},
    )
    item = resultado["fontes"]["inep"]
    assert item["ok"] is True and item["sem_intermediario"] == {"ok": True, "versao": "TLSv1.2"}
    assert "ok; sem intermediário: ok (cadeia completa no servidor)" in diagnostico._texto_resultado(item)


def test_sondar_inep_falha_em_certificado_rede_ou_404_e_nao_roda_secundaria_sem_dns(monkeypatch):
    from datetime import datetime, timezone
    from pipeline import inep_cliente, rede
    interm = inep_cliente.carregar_intermediario(agora=datetime(2026, 11, 20, tzinfo=timezone.utc))
    chamou_secundaria = []

    def sec(alvo):
        chamou_secundaria.append(1)
        return {"url": alvo["url"], "host": inep_cliente.HOST, "falhou_em": "tls", "passos": {}}

    # Falha de DNS não gasta tempo na sonda secundária.
    monkeypatch.setattr(diagnostico, "resolver", lambda host, porta: (_ for _ in ()).throw(TimeoutError("dns")))
    item = diagnostico.sondar_inep(_alvo_inep(), carregar=lambda: interm, contexto=lambda i: object(),
                                   pedir=lambda *a, **k: pytest.fail("pediu"), sem_intermediario=sec)
    assert item["falhou_em"] == "dns" and "sem_intermediario" not in item and chamou_secundaria == []

    # Erro de certificado falha em tls.
    monkeypatch.setattr(diagnostico, "resolver", enderecos((V4, "200.130.24.15")))
    item = diagnostico.sondar_inep(
        _alvo_inep(), carregar=lambda: interm, contexto=lambda i: object(),
        pedir=lambda *a, **k: (_ for _ in ()).throw(inep_cliente.ErroDeCertificado("intermediário mudou")),
        sem_intermediario=sec,
    )
    assert item["falhou_em"] == "tls" and "intermediário mudou" in item["passos"]["tls"]["erro"]
    assert item["sem_intermediario"]["ok"] is False

    # Erro de rede ou 404 falham em resposta.
    item_rede = diagnostico.sondar_inep(
        _alvo_inep(), carregar=lambda: interm, contexto=lambda i: object(),
        pedir=lambda *a, **k: (_ for _ in ()).throw(rede.ErroDeRede("3 tentativas")),
        sem_intermediario=sec,
    )
    assert item_rede["falhou_em"] == "resposta" and "3 tentativas" in item_rede["passos"]["resposta"]["erro"]

    item_404 = diagnostico.sondar_inep(
        _alvo_inep(), carregar=lambda: interm, contexto=lambda i: object(),
        pedir=lambda *a, **k: {"url": "x", "status": 404, "cadeia": _cadeia_inep(), "tentativas": [], "s": 0.1},
        sem_intermediario=sec,
    )
    assert item_404["falhou_em"] == "resposta" and item_404["passos"]["resposta"]["erro"] == "HTTP 404"

    # Cadeia sem raiz autoassinada também falha em tls.
    item_sem_raiz = diagnostico.sondar_inep(
        _alvo_inep(), carregar=lambda: interm, contexto=lambda i: object(),
        pedir=lambda *a, **k: {"url": "x", "status": 200, "cadeia": _cadeia_inep()[:2], "tentativas": [], "s": 0.1},
        sem_intermediario=sec,
    )
    assert item_sem_raiz["falhou_em"] == "tls" and "raiz autoassinada" in item_sem_raiz["passos"]["tls"]["erro"]
