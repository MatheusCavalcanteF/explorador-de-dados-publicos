"""A Release mensal das finanças públicas (Siconfi), a publicação delas no site e elas como base isolada: se a Release não serve, o resto do
site é publicado, elas ficam com a versão que está no ar, e a execução termina vermelha.

As execuções seguem o próprio publicar.yml, com o executor de test_educacao_isolada.py. O GitHub e o site no ar são falsos; o GitHub daqui
segue o que a documentação da API diz: rascunho só aparece para quem tem o token, e duas Releases publicadas não dividem uma tag. As sete
bases partem desligadas, em cópias do catálogo. Sem rede e sem requirements-sih.txt.
"""
import copy
import functools
import json
import re
import shutil
import types
import urllib.parse
from pathlib import Path

import pytest
import yaml
from conftest import catalogo_com_chave, resposta
from test_educacao_isolada import DECISOES, FIM, SEMANA_SEGUINTE, WORKFLOWS, Publicar, passos_do
from test_isoladas import REPROVACAO, SERIE, SiteNoAr, arquivos, ler
from test_populacao_por_ano import coleta_com_serie
from test_site import coleta
from test_site_pib import Pagina, ligar
from test_site_siconfi import mudar_resumo, siconfi_sintetico

from pipeline import __main__ as cli
from pipeline import catalogo, educacao_no_ar, isoladas, pib, projeto, rede, release, siconfi, site, site_siconfi

pytestmark = pytest.mark.usefixtures("desligadas")

RAIZ = Path(__file__).resolve().parent.parent
BASE, PASTA, TAG, TOKEN = "stn_siconfi_dca", "dados/siconfi/", "siconfi-atual", "segredo"
NOMES = sorted(["siconfi.json", "licenca.txt", *(f"{t}_{a}.parquet" for t in ("receitas", "despesas", "funcoes") for a in (2024, 2025))])
OS_OITO = sorted(PASTA + n for n in NOMES)
REGRAS = siconfi.carregar_regras()
SANTOS = "municipio/3548500/index.html"
BAIXAR = siconfi.baixar
DECIDE, PASSO = "O catálogo manda publicar as finanças públicas?", "Siconfi: Release mensal"
LIGADO = [*DECISOES[:DECISOES.index(DECIDE) + 1], PASSO, *DECISOES[DECISOES.index(DECIDE) + 1:], *FIM]
LISTA = f"{release.API}/releases"
DOWNLOAD = f"{projeto.REPOSITORIO}/releases/download/"
sem_espera = lambda segundos: None


# --- O GitHub de mentira --------------------------------------------------------------------------------------


class GitHub:
    """As rotas de Releases que o projeto usa. `antes(metodo, url)` roda antes de cada pedido e pode levantar ou devolver outra resposta.
    `historico` guarda, depois de cada pedido, os arquivos da Release publicada na tag, ou None."""

    def __init__(self, publicados=None):
        self.releases, self.proximo, self.pedidos, self.historico = [], 1, [], []
        self.antes = lambda metodo, url: None
        if publicados is not None:
            self.publicar(publicados)

    def publicar(self, conteudo, tag=TAG, rascunho=False):
        nova = {"id": self.proximo, "tag_name": tag, "draft": rascunho, "body": "", "name": "", "arquivos": dict(conteudo)}
        self.proximo += 1
        self.releases.append(nova)
        return nova

    def no_ar(self, tag=TAG):
        return next((r for r in self.releases if r["tag_name"] == tag and not r["draft"]), None)

    def _json(self, r):
        onde = f"untagged-{r['id']}" if r["draft"] else r["tag_name"]
        return {c: r[c] for c in ("id", "tag_name", "draft", "name", "body")} | {
            "url": f"{LISTA}/{r['id']}", "html_url": f"{projeto.REPOSITORIO}/releases/tag/{onde}",
            "upload_url": f"https://uploads.github.com/repos/x/releases/{r['id']}/assets{{?name,label}}",
            "assets": [{"name": n, "size": len(c), "state": "uploaded", "digest": f"sha256:{rede.sha256(c)}", "browser_download_url": f"{DOWNLOAD}{onde}/{n}"} for n, c in r["arquivos"].items()]}

    def __call__(self, url, metodo="GET", cabecalhos=None, tentativas=3, descomprimir=True, corpo=None):
        self.pedidos.append((metodo, url))
        trocada = self.antes(metodo, url)
        saida = trocada if trocada is not None else self._responder(url, metodo, cabecalhos or {}, corpo)
        self.historico.append(dict(r["arquivos"]) if (r := self.no_ar()) else None)
        return saida

    def _responder(self, url, metodo, cabecalhos, corpo):
        token = cabecalhos.get("Authorization") == f"Bearer {TOKEN}"
        if url.startswith(DOWNLOAD):
            assert "Authorization" not in cabecalhos, "o token não pode ir para o endereço de download"
            tag, nome = url.removeprefix(DOWNLOAD).split("/")
            r = self.no_ar(tag)
            return resposta(r["arquivos"][nome]) if r and nome in r["arquivos"] else resposta(b"Not Found", status=404)
        if url.startswith(LISTA + "?"):
            return resposta([self._json(r) for r in self.releases if token or not r["draft"]])
        assert token, f"{metodo} {url} sem token"
        if url == LISTA and metodo == "POST":
            pedido = json.loads(corpo)
            r = self.publicar({}, pedido["tag_name"], pedido["draft"])
            r |= {"body": pedido["body"], "name": pedido["name"]}
            return resposta(self._json(r), status=201)
        numero = int(re.search(r"/releases/(\d+)", url)[1])
        r = next((r for r in self.releases if r["id"] == numero), None)
        if r is None:
            return resposta({"message": "Not Found"}, status=404)
        if url.startswith("https://uploads.github.com/"):
            nome = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["name"][0]
            if nome in r["arquivos"]:
                return resposta({"message": "already_exists"}, status=422)
            r["arquivos"][nome] = corpo
            return resposta(self._json(r)["assets"][-1], status=201)
        if metodo == "GET":
            return resposta(self._json(r))
        if metodo == "DELETE":
            self.releases.remove(r)
            return resposta(b"", status=204)
        assert metodo == "PATCH"
        pedido = json.loads(corpo)
        if not pedido["draft"] and (outra := self.no_ar(pedido["tag_name"])) and outra is not r:
            return resposta({"message": "Validation Failed: tag_name already_exists"}, status=422)
        self.ultimo_patch = pedido
        r |= {"tag_name": pedido["tag_name"], "draft": pedido["draft"]}
        return resposta(self._json(r))


def conteudo(pasta):
    return arquivos(pasta)


def fora_do_ar(metodo, url):
    raise rede.ErroDeRede(f"{url} não respondeu após 3 tentativas (HTTP 503)")


@pytest.fixture(autouse=True)
def ambiente(monkeypatch):
    for nome in ("GITHUB_ACTIONS", "CI", "GITHUB_RUN_ID"):
        monkeypatch.delenv(nome, raising=False)
    monkeypatch.setenv("GH_TOKEN", TOKEN)


@pytest.fixture(scope="module")
def versao(tmp_path_factory):
    """Coletada antes de tudo o que as páginas usam: publicá-la não muda a data de nenhuma."""
    return siconfi_sintetico(tmp_path_factory.mktemp("versao") / "siconfi", "2026-10-03T02:30:00Z")


@pytest.fixture(scope="module")
def versao_nova(tmp_path_factory):
    """Coletada depois da coleta do IBGE que as páginas usam: é ela que manda na data de cada página."""
    return siconfi_sintetico(tmp_path_factory.mktemp("nova") / "siconfi", "2027-01-15T02:30:00Z", dobrar=True)


@pytest.fixture
def ligada(monkeypatch, tmp_path):
    """O catálogo do Siconfi com publicacao.site: true, só para o teste."""
    (tmp_path / "ligado").mkdir()
    monkeypatch.setattr(siconfi, "CATALOGO", catalogo_com_chave("siconfi.yaml", True, tmp_path / "ligado"))


def blocos(html):
    return re.findall(r'<section class="siconfi".*?</section>|<section class="fonte__bloco" aria-labelledby="f-siconfi">.*?</section>', html, re.S)


# --- A troca da Release ---------------------------------------------------------------------------------------


def publicar_release(pasta, github):
    return siconfi.publicar_release(pasta, token=TOKEN, pedir=github, dormir=sem_espera)


def test_primeira_release_sobe_como_rascunho_e_so_aparece_inteira(versao, monkeypatch):
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    github = GitHub()
    assert publicar_release(versao, github)["html_url"].endswith("/releases/tag/siconfi-atual")
    (unica,) = github.releases
    assert unica["arquivos"] == conteudo(versao) and sorted(unica["arquivos"]) == NOMES and (unica["tag_name"], unica["draft"]) == (TAG, False)
    # Quem lê vê nada, e depois tudo.
    vistos = [h for i, h in enumerate(github.historico) if i == 0 or h != github.historico[i - 1]]
    assert vistos == [None, conteudo(versao)] and github.ultimo_patch["make_latest"] == "false"
    # A nota: data da coleta, cobertura, licença com atribuição e a execução.
    nota, licenca = unica["body"], REGRAS["base"]["licenca"]
    assert "Coletadas em 02/10/2026." in nota and licenca["atribuicao"] in nota and licenca["url"] in nota and "ODbL-1.0" in nota and "/actions/runs/123" in nota
    r = json.loads((versao / "siconfi.json").read_text(encoding="utf-8"))["anos"]["2025"]["tabelas"]["receitas"]
    assert f"Contas de 2025: {r['municipios_com_dado']} municípios com receita" in nota


def test_troca_so_mostra_a_versao_antiga_inteira_ou_a_nova_inteira(versao, versao_nova):
    github = GitHub(conteudo(versao))
    publicar_release(versao_nova, github)
    vistos = [h for i, h in enumerate(github.historico) if i == 0 or h != github.historico[i - 1]]
    # Entre as duas, uma resposta só sem Release nenhuma: a API não deixa duas publicadas dividirem a tag.
    assert vistos == [conteudo(versao), None, conteudo(versao_nova)] and github.historico.count(None) == 1
    assert [r["arquivos"] for r in github.releases] == [conteudo(versao_nova)]
    # Nada é trocado nem apagado arquivo por arquivo, e a antiga só é apagada depois de a nova estar no ar.
    assert not [u for m, u in github.pedidos if "/releases/assets/" in u]
    assert [m for m, _ in github.pedidos if m != "GET"] == ["POST"] * 9 + ["PATCH", "PATCH", "DELETE"]


def test_falha_passageira_no_envio_recomeca_com_outro_rascunho(versao, versao_nova):
    github, vezes = GitHub(conteudo(versao)), []
    def uma_vez(metodo, url):
        if url.endswith("name=receitas_2024.parquet") and not vezes:
            vezes.append(1)
            return resposta({"message": "Bad Gateway"}, status=502)
    github.antes = uma_vez
    publicar_release(versao_nova, github)
    assert [r["arquivos"] for r in github.releases] == [conteudo(versao_nova)]


def cortar(github):
    """O envio devolve 201, e o arquivo guardado não é o enviado."""
    def antes(metodo, url):
        if url.startswith("https://uploads.github.com/"):
            for r in github.releases:
                if r["draft"] and r["arquivos"]:
                    nome = next(iter(r["arquivos"]))
                    r["arquivos"][nome] = r["arquivos"][nome][:-1]
    return antes


@pytest.mark.parametrize("falha, motivo", [
    (lambda g: lambda m, u: fora_do_ar(m, u) if "uploads." in u else None, "não respondeu"),
    (lambda g: lambda m, u: resposta({"message": "Bad Gateway"}, status=502) if u.endswith("name=siconfi.json") else None, "HTTP 502"),
    (cortar, "bytes, e deveria ter"),
    (lambda g: lambda m, u: resposta({"message": "Resource not accessible by integration"}, status=403) if (m, u) == ("POST", LISTA) else None, "HTTP 403.*not accessible"),
    (lambda g: lambda m, u: fora_do_ar(m, u) if u.startswith(LISTA + "?") else None, "Não consegui consultar as Releases"),
    # A API aceita o pedido e não tira a antiga do ar: nada foi trocado.
    (lambda g: lambda m, u: resposta(g._json(g.no_ar())) if m == "PATCH" and u.endswith("/1") else None, "continuou publicada"),
])
def test_falha_antes_da_troca_nao_toca_na_release_publicada(versao, versao_nova, falha, motivo):
    github = GitHub(conteudo(versao))
    github.antes = falha(github)
    with pytest.raises(release.ErroDeRelease, match=motivo):
        publicar_release(versao_nova, github)
    assert [(r["id"], r["draft"], r["arquivos"]) for r in github.releases] == [(1, False, conteudo(versao))]
    assert all(h == conteudo(versao) for h in github.historico)


@pytest.mark.parametrize("aplicou", [False, True], ids=["recusada", "aplicada_sem_resposta"])
def test_falha_na_hora_de_publicar_devolve_a_antiga(versao, versao_nova, aplicou):
    """Também quando a API aplicou a publicação e a resposta se perdeu."""
    github = GitHub(conteudo(versao))
    def antes(metodo, url):
        if metodo == "PATCH" and not url.endswith("/1"):
            if aplicou:
                nova = next(r for r in github.releases if r["id"] != 1)
                nova |= {"draft": False, "tag_name": TAG}
            fora_do_ar(metodo, url)
    github.antes = antes
    with pytest.raises(release.ErroDeRelease, match="A Release anterior voltou a ser publicada"):
        publicar_release(versao_nova, github)
    assert [(r["id"], r["draft"], r["tag_name"], r["arquivos"]) for r in github.releases] == [(1, False, TAG, conteudo(versao))]


def test_execucao_que_morre_no_meio_da_troca_e_recuperavel(versao, versao_nova):
    """O pior caso: nada publicado, e as duas inteiras como rascunho. A execução seguinte publica e limpa o que sobrou."""
    github = GitHub(conteudo(versao))
    def queda(metodo, url):
        if metodo in ("PATCH", "DELETE") and not (metodo == "PATCH" and url.endswith("/1") and github.no_ar()):
            fora_do_ar(metodo, url)
    github.antes = queda
    with pytest.raises(release.ErroDeRelease, match=r"nenhuma versão ficou publicada.*rascunho"):
        publicar_release(versao_nova, github)
    assert [(r["draft"], r["arquivos"]) for r in github.releases] == [(True, conteudo(versao)), (True, conteudo(versao_nova))]
    github.publicar({}, "v2-em-preparo", rascunho=True)
    github.antes = lambda metodo, url: None
    publicar_release(versao_nova, github)
    # O rascunho de outra coisa não é dele, e fica.
    assert [(r["tag_name"], r["draft"]) for r in github.releases] == [("v2-em-preparo", True), (TAG, False)]
    assert github.no_ar()["arquivos"] == conteudo(versao_nova)


def test_lista_atrasada_nao_faz_apagar_a_release_que_acabou_de_ser_publicada(versao, versao_nova):
    """A lista pode demorar a mostrar o que mudou: nela, a nova ainda é rascunho, e a antiga ainda está publicada."""
    github = GitHub(conteudo(versao))
    def antes(metodo, url):
        if metodo == "GET" and url.startswith(LISTA + "?") and len(github.releases) == 2 and github.no_ar():
            antiga, nova = github.releases
            return resposta([github._json(antiga | {"draft": False}), github._json(nova | {"draft": True, "tag_name": f"{TAG}-rascunho-x"})])
    github.antes = antes
    assert publicar_release(versao_nova, github)["avisos"] == []
    assert [(r["draft"], r["arquivos"]) for r in github.releases] == [(False, conteudo(versao_nova))]


def test_sobra_que_nao_se_apaga_vira_aviso_e_a_nova_fica_no_ar(versao, versao_nova):
    github = GitHub(conteudo(versao))
    github.antes = lambda m, u: resposta({"message": "x"}, status=403) if m == "DELETE" else None
    assert len(publicar_release(versao_nova, github)["avisos"]) == 1 and github.no_ar()["arquivos"] == conteudo(versao_nova)


def test_token_so_vai_para_o_github(versao):
    github = GitHub()
    original = github._json
    github._json = lambda r: original(r) | {"upload_url": "https://exemplo.org/assets{?name,label}"}
    with pytest.raises(release.ErroDeRelease, match="endereço de envio"):
        publicar_release(versao, github)
    assert not [u for _, u in github.pedidos if "exemplo.org" in u]


@pytest.mark.parametrize("estragar, motivo", [
    (lambda p: (p / "licenca.txt").unlink(), "não são os 8.*faltam.*licenca.txt"), (lambda p: (p / "receitas_2024.parquet").unlink(), "faltam.*receitas_2024.parquet"),
    (lambda p: (p / "notas.txt").write_text("x", encoding="utf-8"), "sobram.*notas.txt"),
    (lambda p: (p / "funcoes_2025.parquet").write_bytes((p / "funcoes_2025.parquet").read_bytes()[:-1] + b"x"), "SHA-256 de funcoes_2025.parquet não confere"),
    (lambda p: mudar_resumo(p, lambda r: r["ressalvas"].pop()), "ressalvas diverge de catalogo/siconfi.yaml"),
])
def test_pasta_que_o_site_nao_aceita_nao_chega_a_release(versao, tmp_path, monkeypatch, capsys, estragar, motivo):
    pasta = Path(shutil.copytree(versao, tmp_path / "siconfi"))
    estragar(pasta)
    monkeypatch.setattr(rede, "pedir", lambda *a, **o: pytest.fail("nada podia ser pedido"))
    for comando in ("conferir", "publicar-release"):
        assert siconfi.main([comando, "--pasta", str(pasta)]) == 1
        assert re.search(f"::error title=Siconfi, ErroDeContrato::.*{motivo}", capsys.readouterr().out)


def test_sem_token_nao_ha_troca(versao, monkeypatch, capsys):
    monkeypatch.delenv("GH_TOKEN")
    monkeypatch.setattr(rede, "pedir", lambda *a, **o: pytest.fail("nada podia ser pedido"))
    assert siconfi.main(["conferir", "--pasta", str(versao)]) == 0 and "8 arquivos conferidos" in capsys.readouterr().out
    assert siconfi.main(["publicar-release", "--pasta", str(versao)]) == 1 and "GH_TOKEN" in capsys.readouterr().out


def test_comando_publica_e_diz_onde(versao, monkeypatch, capsys):
    github = GitHub()
    monkeypatch.setattr(rede, "pedir", github)
    assert siconfi.main(["publicar-release", "--pasta", str(versao)]) == 0
    assert "/releases/tag/siconfi-atual" in capsys.readouterr().out and github.no_ar()["arquivos"] == conteudo(versao)


# --- A leitura da Release -------------------------------------------------------------------------------------


def baixar(github, saida):
    return siconfi.baixar(saida, pedir=github, token=TOKEN, dormir=sem_espera)


def test_leitura_traz_os_oito_arquivos_byte_a_byte(versao, tmp_path):
    github = GitHub(conteudo(versao))
    baixar(github, tmp_path / "siconfi")
    assert arquivos(tmp_path / "siconfi") == conteudo(versao) and [p.name for p in tmp_path.iterdir()] == ["siconfi"]
    assert len(github.pedidos) == 9 and {m for m, _ in github.pedidos} == {"GET"}


def trocar_arquivo(nome, mudar):
    def antes(github):
        github.releases[0]["arquivos"][nome] = mudar(github.releases[0]["arquivos"][nome])
    return antes


def so_como_rascunho(github):
    github.releases[0]["draft"] = True


def anunciar(**troca):
    """A lista registra outro tamanho, ou outro SHA-256, no primeiro arquivo."""
    def mudar(github):
        original = github._json
        def _json(r):
            saida = original(r)
            saida["assets"][0] |= troca
            return saida
        github._json = _json
    return mudar


RUINS = {
    "sem_release": (lambda g: g.releases.clear(), "A Release siconfi-atual não existe"),
    "so_rascunho": (so_como_rascunho, "A Release siconfi-atual não existe"),
    "falta_arquivo": (lambda g: g.releases[0]["arquivos"].pop("licenca.txt"), r"faltam \['licenca.txt'\]"),
    "sobra_arquivo": (lambda g: g.releases[0]["arquivos"].update({"receitas_2023.parquet": b"x"}), r"sobram \['receitas_2023.parquet'\]"),
    "tamanho": (anunciar(size=3), "a Release registra 3"),
    "sha256": (anunciar(digest="sha256:" + "0" * 64), "SHA-256 diferente"),
    "parquet_trocado": (trocar_arquivo("funcoes_2025.parquet", lambda b: b[:-1] + b"x"), "SHA-256 de funcoes_2025.parquet não confere com siconfi.json"),
    "licenca_trocada": (trocar_arquivo("licenca.txt", lambda b: b.replace(b"ODbL", b"CC0")), "licenca.txt: sem "),
    "outro_catalogo": (trocar_arquivo("siconfi.json", lambda b: b.replace("pela inflação".encode(), b"pelo IPCA")), "ressalvas diverge de catalogo/siconfi.yaml"),
    "api_recusa": (lambda g: setattr(g, "antes", lambda m, u: resposta({"message": "rate limit"}, status=403)), "Não consegui consultar as Releases: HTTP 403"),
    "api_fora_do_ar": (lambda g: setattr(g, "antes", fora_do_ar), "Não consegui consultar as Releases"),
    "download_falha": (lambda g: setattr(g, "antes", lambda m, u: fora_do_ar(m, u) if u.endswith("/funcoes_2024.parquet") else None), "Não consegui baixar funcoes_2024.parquet"),
}


@pytest.mark.parametrize("estragar, motivo", RUINS.values(), ids=RUINS)
def test_release_que_nao_serve_e_falha_de_contrato_e_nao_deixa_arquivo(versao, tmp_path, estragar, motivo):
    github = GitHub(conteudo(versao))
    estragar(github)
    with pytest.raises(isoladas.ErroDeContrato, match=motivo):
        baixar(github, tmp_path / "siconfi")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("quando", [2, 5, 9])
def test_release_trocada_no_meio_da_leitura_e_lida_de_novo_inteira(versao, versao_nova, tmp_path, quando):
    """Entre a lista e o último download, a coleta do mês publica a versão nova: nunca saem arquivos das duas."""
    github = GitHub(conteudo(versao))
    def antes(metodo, url):
        if len(github.pedidos) == quando:
            github.releases.clear()
            github.publicar(conteudo(versao_nova))
    github.antes = antes
    baixar(github, tmp_path / "siconfi")
    assert arquivos(tmp_path / "siconfi") == conteudo(versao_nova)


def test_leitura_no_instante_sem_release_tenta_de_novo(versao, tmp_path):
    github, esperas = GitHub(), []
    def dormir(segundos):
        esperas.append(segundos)
        github.publicar(conteudo(versao))
    siconfi.baixar(tmp_path / "siconfi", pedir=github, token=TOKEN, dormir=dormir)
    assert len(esperas) == 1 and arquivos(tmp_path / "siconfi") == conteudo(versao)


def test_pasta_que_ja_existe_nao_e_sobrescrita(versao, tmp_path, monkeypatch, capsys):
    """Uma coleta local leva três horas: baixar por cima dela a apagaria."""
    monkeypatch.setattr(rede, "pedir", lambda *a, **o: pytest.fail("nada podia ser pedido"))
    pasta = Path(shutil.copytree(versao, tmp_path / "siconfi"))
    with pytest.raises(SystemExit):
        siconfi.main(["baixar", "--saida", str(pasta)])
    assert "já existe" in capsys.readouterr().err and arquivos(pasta) == conteudo(versao)


def test_siconfi_json_estragado_nunca_escapa_do_isolamento(versao, tmp_path):
    """Qualquer campo que falte ou venha com outro tipo é ErroSiconfi, ou não faz diferença: outro erro pararia o Publicar inteiro."""
    pasta = Path(shutil.copytree(versao, tmp_path / "siconfi"))
    certo = json.loads((pasta / "siconfi.json").read_text(encoding="utf-8"))
    def caminhos(valor, ate=()):
        if ate:
            yield ate
        for chave, dentro in valor.items() if isinstance(valor, dict) else ():
            yield from caminhos(dentro, (*ate, chave))
    # O resto é comparado inteiro com o catálogo.
    alvos = [c for c in caminhos(certo) if c[0] in ("coletado_em", "arquivos", "fonte", "situacoes") or (c[0] == "anos" and c[1:2] != ("2024",) and len(c) <= 5)]
    assert len(alvos) > 40
    for caminho in alvos:
        for troca in ("tirar", None, "x", [1], {"a": []}, 7):
            r = copy.deepcopy(certo)
            alvo = functools.reduce(lambda d, c: d[c], caminho[:-1], r)
            if troca == "tirar":
                del alvo[caminho[-1]]
            else:
                alvo[caminho[-1]] = troca
            (pasta / "siconfi.json").write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
            try:
                dados = site_siconfi.carregar(pasta)
            except site_siconfi.ErroSiconfi:
                continue
            site_siconfi.ultima_alteracao(dados)


# --- Desligada: nada muda -------------------------------------------------------------------------------------


class Execucoes(Publicar):
    """O Publicar inteiro, do passo que consulta os catálogos até o site, com `github` no lugar da API. O INEP é de enfeite."""

    def __init__(self, raiz, monkeypatch, capsys, versao):
        self.raiz, self.mp, self.capsys, self.versao = raiz, monkeypatch, capsys, versao
        self.numero, self.no_ar_dir, self.manifesto_dir, self.cache = 0, raiz / "vazio", None, {}
        self.no_ar_dir.mkdir(parents=True)
        self.inep, self.consultar = types.SimpleNamespace(falhar=None, pedidos=[]), educacao_no_ar.consultar

    def __call__(self, estragar=None, **opcoes):
        self.github = GitHub(conteudo(self.versao))
        if estragar:
            estragar(self.github)
        self.mp.setattr(siconfi, "baixar", functools.partial(BAIXAR, pedir=self.github, dormir=sem_espera))
        return super().__call__(**opcoes)

    def do_siconfi(self):
        return {n: d for n, d in self.site.items() if n.startswith(PASTA)}

    def pedidos_ao_site(self):
        return sorted(u.split("?manter=")[0].removeprefix(projeto.SITE) for u, _ in self.site_no_ar.pedidos)


@pytest.fixture
def publicar(tmp_path, monkeypatch, capsys, versao):
    return Execucoes(tmp_path / "execucoes", monkeypatch, capsys, versao)


def sem_ele(execucao):
    return not execucao.do_siconfi() and not blocos(execucao.pagina()) and "siconfi" not in json.loads(execucao.site["versao.json"])


def test_ligada_no_repositorio_e_a_chave_a_desliga():
    """Ligada em 27/12/2026, com a primeira Release já publicada. Sem Release, o Publicar terminaria vermelho toda semana."""
    assert REGRAS["publicacao"] == {"site": True} and list(siconfi.isolada(REGRAS)) == [BASE] and REGRAS["base"]["id"] == siconfi.BASE == BASE
    assert siconfi.isolada(REGRAS | {"publicacao": {"site": False}}) == {}
    assert sorted(f"{siconfi.pasta_no_site(REGRAS)}/{n}" for n in siconfi.nomes_dos_arquivos(REGRAS)) == OS_OITO


def test_ligada_entra_nas_isoladas_com_os_oito_arquivos(ligada, capsys):
    assert siconfi.main(["publicacao"]) == 0 and capsys.readouterr().out == "publicar=true\n"
    cat = catalogo.carregar()
    regra = isoladas.bases(cat)[BASE]
    assert set(isoladas.bases(cat)) == {*cat["isoladas"], BASE}
    assert sorted(regra["arquivos"]) == OS_OITO and all(map(regra["reconhecer"], OS_OITO)) and regra["rotulo"] == "Finanças públicas"


def test_desligada_o_publicar_nao_pede_nada_e_o_site_sai_igual(publicar, tmp_path):
    e = publicar(lambda g: setattr(g, "antes", lambda m, u: pytest.fail(f"pedido ao GitHub com a publicação desligada: {u}")))
    assert e.rodaram == [*DECISOES, *FIM] and e.saidas["siconfi"] == {"publicar": "false"} and e.github.pedidos == []
    assert (e.codigo, e.erros, list(e.registro), e.site_no_ar.pedidos, e.reprovadas()) == (0, [], ["ibge_pop_ano"], [], {})
    # Byte a byte, o que sai sem passo nenhum do Publicar.
    site.construir(coleta_com_serie()[0], catalogo.carregar(), tmp_path / "direto", execucao="1")
    assert e.site == arquivos(tmp_path / "direto") and sem_ele(e)


def test_isolar_e_recusado_com_a_publicacao_desligada(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(rede, "pedir", lambda *a, **o: pytest.fail("nada podia ser pedido"))
    pasta = tmp_path / "coleta"
    assert siconfi.main(["baixar", "--saida", str(tmp_path / "siconfi"), "--isolar", str(pasta)]) == 1
    assert "::error title=Siconfi, ErroDeRegras::--isolar só vale com publicacao: {site: true}" in capsys.readouterr().out and not pasta.exists()
    isoladas.registrar(pasta, "leitura da Release", {BASE: {"erro": "x", "motivo": "y"}}, "agora")
    with pytest.raises(isoladas.ErroDeIsolamento, match="não estão em isoladas no catálogo"):
        isoladas.ler_reprovadas(pasta, catalogo.carregar())


@pytest.mark.parametrize("ci", [True, False])
def test_siconfi_recusado_enquanto_o_catalogo_nao_mandar(ci, tmp_path, monkeypatch, versao):
    if ci:
        monkeypatch.setenv("CI", "true")
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
    saida = tmp_path / "site"
    saida.mkdir()
    (saida / "index.html").write_text("site anterior", encoding="utf-8")
    with pytest.raises(site.ErroDePublicacao, match=r"--siconfi publica as finanças públicas, e catalogo/siconfi.yaml tem publicacao: \{site: false\}"):
        site.construir(coleta(), catalogo.carregar(), saida, siconfi=versao)
    assert list(arquivos(saida)) == ["index.html"]


def test_publicar_e_conferir_nao_andam_juntas(tmp_path, ligada, versao, capsys):
    with pytest.raises(SystemExit):
        cli.main(["construir", "--coleta", "c", "--saida", str(tmp_path / "s"), "--siconfi", str(versao), "--siconfi-local", str(versao)])
    assert "not allowed with argument" in capsys.readouterr().err
    with pytest.raises(site.ErroDePublicacao, match="--siconfi e --siconfi-local não andam juntas"):
        site.construir(coleta(), catalogo.carregar(), tmp_path / "s", siconfi=versao, siconfi_local=versao)


# --- A cópia para o site --------------------------------------------------------------------------------------


def test_copia_so_os_oito_arquivos_conferidos(tmp_path, versao):
    origem, destino = Path(shutil.copytree(versao, tmp_path / "siconfi")), tmp_path / "site" / "dados" / "siconfi"
    (origem / "dca_2025").mkdir()
    (origem / "dca_2025" / "3548500.json.gz").write_bytes(b"resposta da API")
    dados = site_siconfi.carregar(origem)
    assert [PASTA + n for n in site_siconfi.copiar(origem, destino, dados)] == OS_OITO and arquivos(destino) == conteudo(versao)
    with pytest.raises(site_siconfi.ErroSiconfi, match="misturaria duas versões"):
        site_siconfi.copiar(origem, destino, dados)


@pytest.mark.parametrize("nome", NOMES)
def test_arquivo_que_muda_depois_de_carregar_nao_e_copiado(tmp_path, versao, nome):
    origem = Path(shutil.copytree(versao, tmp_path / "siconfi"))
    dados = site_siconfi.carregar(origem)
    (origem / nome).write_bytes((origem / nome).read_bytes() + b"\n")
    with pytest.raises(site_siconfi.ErroSiconfi, match=f"{nome}: mudou depois de conferido"):
        site_siconfi.copiar(origem, tmp_path / "destino", dados)
    assert not (tmp_path / "destino").exists()


# --- Ligada: a publicação -------------------------------------------------------------------------------------


def test_release_que_serve_leva_a_secao_e_os_oito_arquivos(ligada, publicar, versao, tmp_path):
    e = publicar()
    assert e.rodaram == LIGADO and (e.codigo, e.erros, e.site_no_ar.pedidos) == (0, [], [])
    assert e.do_siconfi() == {PASTA + n: d for n, d in conteudo(versao).items()} and sorted(e.do_siconfi()) == OS_OITO
    item = e.registro[BASE]
    assert (item["rotulo"], item["situacao"], item["execucao"], item["reprovada"]) == ("Finanças públicas", "publicada", "1", None)
    # A data do registro é a da coleta mensal, e não a da execução semanal que leu a Release.
    assert item["coletado_em"] == "2026-10-03T02:30:00Z" != e.registro["ibge_pop_ano"]["coletado_em"]
    assert item["arquivos"] == {n: {"sha256": rede.sha256(d), "bytes": len(d)} for n, d in e.do_siconfi().items()}
    assert json.loads(e.site["versao.json"])["siconfi"] == "publicadas, com os arquivos em dados/siconfi"
    # A licença vai junto e só vale para esta pasta.
    aviso = e.site[PASTA + "licenca.txt"].decode("utf-8")
    assert REGRAS["base"]["licenca"]["atribuicao"] in aviso and REGRAS["base"]["licenca"]["url"] in aviso
    assert not [n for n, d in e.site.items() if n.startswith("dados/") and not n.startswith(PASTA) and (b"ODbL" in d or b"Siconfi" in d)]
    # As páginas são as que o build local mostra, e o resto do site é o de sempre.
    cat, base = catalogo.carregar(), coleta_com_serie()[0]
    site.construir(base, cat, tmp_path / "sem", execucao="1")
    site.construir(base, cat, tmp_path / "local", execucao="1", siconfi_local=versao)
    sem, local = arquivos(tmp_path / "sem"), arquivos(tmp_path / "local")
    paginas = {n for n in sem if n.startswith("municipio/")}
    assert len(paginas) == 3 and all(e.site[n] == local[n] != sem[n] for n in paginas) and local.keys() == sem.keys()
    assert {n for n in sem if e.site[n] != sem[n]} == paginas | {"versao.json"} and e.site.keys() - sem.keys() == set(OS_OITO)


def test_release_coletada_antes_de_ligar_a_chave_serve(ligada, publicar, versao, tmp_path):
    """É o caso da primeira Release: siconfi.json registra a chave do dia da coleta, desligada, e isso não reprova a leitura."""
    publicar.versao = Path(shutil.copytree(versao, tmp_path / "antes"))
    mudar_resumo(publicar.versao, lambda r: r.update(publicacao={"site": False}))
    e = publicar()
    assert (e.codigo, e.erros, e.registro[BASE]["situacao"]) == (0, [], "publicada") and len(blocos(e.pagina())) == 2
    assert e.do_siconfi() == {PASTA + n: d for n, d in conteudo(publicar.versao).items()} and json.loads(e.site[PASTA + "siconfi.json"])["publicacao"] == {"site": False}


def test_publicacao_seguinte_le_a_mesma_release_e_sai_igual(ligada, publicar):
    antes = publicar().do_siconfi()
    e = publicar(coleta=SEMANA_SEGUINTE)
    assert (e.codigo, e.erros, e.site_no_ar.pedidos) == (0, [], []) and e.do_siconfi() == antes
    assert (e.registro[BASE]["situacao"], e.registro[BASE]["execucao"], e.registro[BASE]["coletado_em"]) == ("publicada", "2", "2026-10-03T02:30:00Z")


def test_municipio_que_entrou_na_lista_depois_da_coleta_mensal_nao_reprova_a_base(ligada, publicar):
    """A lista do IBGE é de hoje, e a Release, de até um mês atrás. Reprovar tiraria a atualização dos outros municípios, e a versão que está
    no ar também não teria o novo: a página dele diz que a coleta não o traz."""
    base = coleta_com_serie()[0]
    novo = next(m for m in base["municipios"] if m["codigo"] == "3548500") | {"codigo": "3599999", "nome": "Município Novo"}
    e = publicar(coleta={"municipios": [*base["municipios"], novo]})
    assert (e.codigo, e.erros, e.registro[BASE]["situacao"]) == (0, [], "publicada")
    secao, fonte = blocos(e.pagina("municipio/3599999/index.html"))
    assert "A coleta do Siconfi não traz Município Novo. A ausência não é zero." in secao and "<table" not in secao and "Declaração exata" not in fonte
    assert "<table" in blocos(e.pagina())[0]


def test_publicar_e_o_que_roda_no_ci(ligada, tmp_path, monkeypatch, versao):
    monkeypatch.setenv("CI", "true")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    resultado = site.construir(coleta(), catalogo.carregar(), tmp_path / "s", siconfi=versao)
    assert resultado["siconfi"].startswith("publicadas") and resultado["isoladas"][BASE]["situacao"] == "publicada"


def test_coleta_nova_muda_sitemap_e_data_so_quando_publicada(ligada, tmp_path, versao, versao_nova):
    cat = catalogo.carregar()
    montar = lambda nome, **opcoes: (site.construir(coleta(), cat, tmp_path / nome, **opcoes), arquivos(tmp_path / nome))[1]
    sem, local, publicado = montar("sem"), montar("local", siconfi_local=versao_nova), montar("publicado", siconfi=versao_nova)
    data = b"2027-01-15T02:30:00Z"
    assert local["sitemap.xml"] == sem["sitemap.xml"] == montar("antiga", siconfi=versao)["sitemap.xml"]
    # Todas as páginas de município, e só elas.
    assert publicado["sitemap.xml"].count(b"<lastmod>" + data + b"</lastmod>") == len(coleta()["municipios"]) == 3
    assert b'"dateModified":"' + data + b'"' in publicado[SANTOS].replace(b" ", b"")
    # O JSON-LD continua só com o IBGE, como nas outras bases com catálogo próprio.
    json_ld = re.search(rb'<script type="application/ld\+json">.*?</script>', publicado[SANTOS], re.S)[0]
    assert b"Siconfi" not in json_ld and b"Tesouro" not in json_ld


def test_arquivos_passam_pelo_limite_do_site(tmp_path, ligada, versao):
    cat = copy.deepcopy(catalogo.carregar())
    cat["limites"]["arquivo_mib"] = 0.0001
    with pytest.raises(site.ErroDeLimite, match="dados/siconfi/funcoes_2025.parquet"):
        site.construir(coleta(), cat, tmp_path / "site", siconfi=versao)


# --- Ligada: a Release falha ----------------------------------------------------------------------------------


@pytest.mark.parametrize("estragar, motivo", RUINS.values(), ids=RUINS)
def test_release_que_nao_serve_mantem_a_versao_que_esta_no_ar(estragar, motivo, ligada, publicar, versao_nova):
    publicar.versao = versao_nova
    antes = publicar()
    site_antes, registro_antes = antes.site, antes.registro[BASE]
    e = publicar(estragar, coleta=SEMANA_SEGUINTE)
    assert e.rodaram == LIGADO and f"::warning title=Base reprovada: {BASE}::" in e.log
    reprovada = e.reprovadas()[BASE]
    assert reprovada["etapa"] == "leitura da Release" and re.search(motivo, reprovada["motivo"]) and not (e.pasta / "build" / "siconfi").exists()
    # Os oito vêm do site, conferidos com o manifesto, e vão para o novo iguais byte a byte. As páginas saem deles.
    assert e.pedidos_ao_site() == OS_OITO and e.do_siconfi() == {n: site_antes[n] for n in OS_OITO}
    assert blocos(e.pagina()) == blocos(site_antes[SANTOS].decode("utf-8")) and len(blocos(e.pagina())) == 2 and "14/01/2027" in blocos(e.pagina())[1]
    assert e.site["sitemap.xml"].count(b"<lastmod>2027-01-15T02:30:00Z</lastmod>") == 3
    assert json.loads(e.site["versao.json"])["siconfi"] == "mantidas como estavam no site, com os arquivos em dados/siconfi"
    item = e.registro[BASE]
    assert (item["situacao"], item["arquivos"], item["execucao"], item["coletado_em"]) == ("mantida", registro_antes["arquivos"], "1", "2027-01-15T02:30:00Z")
    # O resto não reprova junto, e a execução fica vermelha com uma linha só, com o dia que a página mostra, o de Brasília.
    assert (e.registro["ibge_pop_ano"]["situacao"], e.registro["ibge_pop_ano"]["execucao"], e.codigo) == ("publicada", "2", 1)
    assert e.erros == [f"::error::Finanças públicas ({BASE}) reprovou na leitura da Release, e o resto do site foi publicado; o site saiu com a versão anterior dela, "
                       f"coletada em 14/01/2027, igual byte a byte à registrada no manifesto. Motivo: {reprovada['motivo']}"]
    # A volta publica de novo.
    e = publicar()
    assert (e.codigo, e.registro[BASE]["situacao"], e.registro[BASE]["execucao"], e.reprovadas()) == (0, "publicada", "3", {})


def test_falha_na_primeira_publicacao_deixa_o_site_sem_elas(ligada, publicar, tmp_path):
    """O que aconteceria se o catálogo ligasse antes da primeira Release."""
    e = publicar(lambda g: g.releases.clear())
    site.construir(coleta_com_serie()[0], catalogo.carregar(), tmp_path / "sem", execucao="1")
    assert e.site == arquivos(tmp_path / "sem") and e.site_no_ar.pedidos == [] and sem_ele(e)
    assert (e.registro[BASE]["situacao"], e.registro[BASE]["ultima_publicada"]) == ("fora", None)
    assert e.codigo == 1 and len(e.erros) == 1 and "o site saiu sem ela, porque o manifesto da última publicação não tem versão desta base no site" in e.erros[0]


@pytest.mark.parametrize("trocas, porque", [
    ({PASTA + "licenca.txt": resposta(b"outro")}, "a cópia de dados/siconfi/licenca.txt no site não confere com o manifesto"),
    ({PASTA + "receitas_2024.parquet": resposta(b"Not Found", status=404)}, "o site respondeu HTTP 404 para https://.*receitas_2024.parquet"),
    ({PASTA + "siconfi.json": rede.ErroDeRede("timeout")}, r"o site não respondeu para dados/siconfi/siconfi.json \(timeout\)"),
])
def test_copia_que_nao_confere_o_tira_e_nada_mais(trocas, porque, ligada, publicar):
    publicar()
    e = publicar(lambda g: g.releases.clear(), trocas=trocas)
    item = e.registro[BASE]
    assert item["situacao"] == "fora" and re.search(porque, item["porque"]) and item["ultima_publicada"]["execucao"] == "1"
    assert sem_ele(e) and set(SERIE) <= set(e.site) and e.codigo == 1 and set(arquivos(e.pasta / "build" / "mantidos")) == {"mantidas.json"}


def test_catalogo_que_mudou_desde_a_coleta_reprova_a_release_e_a_versao_no_ar(ligada, publicar, tmp_path, monkeypatch):
    """Mudar uma ressalva invalida as duas até a próxima coleta: a página nunca mostra dado com regra de outra versão."""
    publicar()
    regras = yaml.safe_load(siconfi.CATALOGO.read_text(encoding="utf-8"))
    regras["ressalvas"].append("Ressalva nova.")
    (tmp_path / "novo.yaml").write_text(yaml.safe_dump(regras, allow_unicode=True, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr(siconfi, "CATALOGO", tmp_path / "novo.yaml")
    monkeypatch.setattr(site_siconfi, "CATALOGO", tmp_path / "novo.yaml")
    e = publicar()
    item = e.registro[BASE]
    assert "ressalvas diverge de catalogo/siconfi.yaml" in e.reprovadas()[BASE]["motivo"]
    assert item["situacao"] == "fora" and re.search("não serve para a página de hoje .*ressalvas diverge", item["porque"]) and item["ultima_publicada"]["execucao"] == "1"
    assert sem_ele(e) and e.codigo == 1 and e.registro["ibge_pop_ano"]["situacao"] == "publicada"


@pytest.mark.parametrize("caminho", ["dados/siconfi/../../index.html", "dados/siconfi\\licenca.txt", "/dados/siconfi/licenca.txt", "dados/siconfi/receitas_2023.parquet",
                                     "dados/ibge/populacao.parquet", "siconfi.json", "dados/siconfi/", ""])
def test_caminho_fora_da_lista_nao_e_reconhecido_nem_pedido(caminho, ligada, publicar):
    assert not isoladas.bases(catalogo.carregar())[BASE]["reconhecer"](caminho)
    publicar()
    registro = ler(publicar.manifesto_dir / "publicado.json")
    registro["bases"][BASE]["arquivos"][caminho] = {"sha256": "0" * 64, "bytes": 1}
    (publicar.manifesto_dir / "publicado.json").write_text(json.dumps(registro), encoding="utf-8")
    e = publicar(lambda g: g.releases.clear())
    assert e.registro[BASE]["situacao"] == "fora" and "não são os que ela põe no site hoje" in e.registro[BASE]["porque"] and e.site_no_ar.pedidos == []


@pytest.mark.parametrize("falta", OS_OITO)
def test_manifesto_com_arquivo_a_menos_o_tira(falta, ligada, publicar):
    publicar()
    registro = ler(publicar.manifesto_dir / "publicado.json")
    del registro["bases"][BASE]["arquivos"][falta]
    (publicar.manifesto_dir / "publicado.json").write_text(json.dumps(registro), encoding="utf-8")
    e = publicar(lambda g: g.releases.clear())
    assert e.registro[BASE]["situacao"] == "fora" and falta.removeprefix(PASTA) in e.registro[BASE]["porque"] and sem_ele(e)


def test_pib_e_siconfi_reprovam_cada_um_por_si(ligada, publicar, tmp_path, monkeypatch):
    ligar(tmp_path, monkeypatch, pib, "pib.yaml")
    monkeypatch.setattr(pib, "coletar", functools.partial(pib.coletar, pedir=lambda url, **o: fora_do_ar("GET", url)))
    e = publicar()
    assert {b: i["situacao"] for b, i in e.registro.items()} == {"ibge_pop_ano": "publicada", "ibge_pib_municipios": "fora", BASE: "publicada"}
    e = publicar(lambda g: g.releases.clear())
    assert set(e.reprovadas()) == {"ibge_pib_municipios", BASE} and e.registro[BASE]["situacao"] == "mantida" and len(e.erros) == 2


def test_desligar_depois_de_publicado_o_tira_e_guarda_o_registro(ligada, publicar, monkeypatch, desligadas):
    publicar()
    ligado = siconfi.CATALOGO
    monkeypatch.setattr(siconfi, "CATALOGO", desligadas["siconfi.yaml"])
    e = publicar()
    assert (e.codigo, e.erros, e.github.pedidos) == (0, [], []) and sem_ele(e) and PASSO not in e.rodaram
    assert (e.registro[BASE]["situacao"], e.registro[BASE]["porque"]) == ("fora", "o catálogo não a publica mais")
    monkeypatch.setattr(siconfi, "CATALOGO", ligado)
    assert publicar().registro[BASE]["situacao"] == "publicada"


# --- Só a leitura da Release é isolada ------------------------------------------------------------------------


def test_reprovacao_junta_com_as_outras_e_sai_quando_a_leitura_passa(ligada, versao, tmp_path, monkeypatch, capsys):
    pasta, github = tmp_path / "coleta", GitHub()
    isoladas.registrar(pasta, "coleta", REPROVACAO, "antes")
    monkeypatch.setattr(siconfi, "baixar", functools.partial(BAIXAR, pedir=github, dormir=sem_espera))
    comando = ["baixar", "--saida", str(tmp_path / "siconfi"), "--isolar", str(pasta)]
    assert siconfi.main(comando) == 0 and f"::warning title=Base reprovada: {BASE}::" in capsys.readouterr().out
    assert list(ler(pasta / "reprovadas.json")) == ["ibge_pop_ano", BASE] and ler(pasta / "reprovadas.json")["ibge_pop_ano"]["em"] == "antes"
    github.publicar(conteudo(versao))
    assert siconfi.main(comando) == 0 and "::warning" not in capsys.readouterr().out
    assert list(ler(pasta / "reprovadas.json")) == ["ibge_pop_ano"] and arquivos(tmp_path / "siconfi") == conteudo(versao)


def test_o_que_nao_e_falha_da_release_continua_parando(ligada, tmp_path, monkeypatch, capsys, versao):
    pasta = tmp_path / "coleta"
    comando = ["baixar", "--saida", str(tmp_path / "siconfi"), "--isolar", str(pasta)]
    monkeypatch.setattr(siconfi, "baixar", functools.partial(BAIXAR, pedir=GitHub(conteudo(versao)), dormir=sem_espera))
    certo = siconfi.CATALOGO.read_text(encoding="utf-8")
    siconfi.CATALOGO.write_text(certo.replace("versao: 1", "versao: 2"), encoding="utf-8")
    assert siconfi.main(comando) == 1 and "::error title=Siconfi, ErroDeRegras::" in capsys.readouterr().out
    with pytest.raises(siconfi.ErroDeRegras):
        isoladas.bases(catalogo.carregar())
    siconfi.CATALOGO.write_text(certo, encoding="utf-8")
    # Erro do programa.
    monkeypatch.setattr(site_siconfi, "carregar", lambda *a: {}["chave"])
    with pytest.raises(KeyError):
        siconfi.main(comando)
    assert not pasta.exists() and not (tmp_path / "siconfi").exists()


def test_build_que_o_esquece_ou_muda_a_copia_para(ligada, publicar, tmp_path, versao):
    publicar()
    e = publicar(lambda g: g.releases.clear())
    base, mantidos, cat = coleta_com_serie()[0], e.pasta / "build" / "mantidos", catalogo.carregar()
    reprovadas = isoladas.ler_reprovadas(e.pasta / "build" / "coleta", cat)
    # Reprovou, e --siconfi não veio: as páginas ainda saem da versão mantida.
    site.construir(base, cat, tmp_path / "s0", execucao="2", reprovadas=reprovadas, mantidos=mantidos)
    assert arquivos(tmp_path / "s0") == e.site
    (mantidos / PASTA / "licenca.txt").write_bytes(b"x")
    with pytest.raises(isoladas.ErroDeIsolamento, match="dados/siconfi/licenca.txt mudou entre a conferência com o manifesto e o build"):
        site.construir(base, cat, tmp_path / "s1", reprovadas=reprovadas, mantidos=mantidos, siconfi=versao)
    # Não reprovou, e o build não recebeu --siconfi: a base não some em silêncio.
    isoladas.registrar(tmp_path, "coleta", {}, "agora")
    isoladas.manter(tmp_path, cat, tmp_path / "nao-existe.json", tmp_path / "limpos", pedir=SiteNoAr(None))
    with pytest.raises(isoladas.ErroDeIsolamento, match=f"{BASE} não reprovou, e o build não gravou os arquivos dela"):
        site.construir(base, cat, tmp_path / "s2", mantidos=tmp_path / "limpos")


# --- publicar.yml ---------------------------------------------------------------------------------------------


def posicao(passos, trecho):
    (achado,) = [i for i, p in enumerate(passos) if trecho in p.get("run", "")]
    return achado


def test_o_publicar_so_le_a_release_quando_o_catalogo_manda():
    passos = passos_do("construir")
    decide, le = posicao(passos, "pipeline.siconfi publicacao"), posicao(passos, "pipeline.siconfi baixar")
    assert passos[decide] == {"name": DECIDE, "id": "siconfi", "run": 'python -m pipeline.siconfi publicacao >> "$GITHUB_OUTPUT"'}
    assert passos[le] == {"name": PASSO, "if": "steps.siconfi.outputs.publicar == 'true'", "env": {"GH_TOKEN": "${{ github.token }}"},
                          "run": "python -m pipeline.siconfi baixar --saida build/siconfi --isolar build/coleta"}
    ordem = [posicao(passos, "pipeline coletar"), decide, le, posicao(passos, "pipeline manter"), posicao(passos, "pipeline construir")]
    assert ordem == sorted(ordem)
    texto = (WORKFLOWS / "publicar.yml").read_text(encoding="utf-8")
    # A coleta de três horas nunca entra aqui, e o job que lê a Release não pode escrever nela.
    assert "pipeline.siconfi coletar" not in texto and "publicar-release" not in texto
    w = yaml.safe_load(texto)
    assert w["permissions"] == {"contents": "read"} and "permissions" not in w["jobs"]["construir"]
    for job in ("construir", "publicar", "conferir"):
        for passo in passos_do(job):
            if "siconfi" in json.dumps(passo).lower():
                assert passo in (passos[decide], passos[le]) or passo["name"] == "Site", passo


def test_o_site_o_recebe_pela_variavel_e_so_com_a_decisao():
    passos = passos_do("construir")
    passo = passos[posicao(passos, "pipeline construir")]
    assert passo["env"]["PUBLICAR_SICONFI"] == "${{ steps.siconfi.outputs.publicar }}" and "${{" not in passo["run"] and "if" not in passo
    linhas = passo["run"].splitlines()
    assert linhas[12:14] == ["siconfi=()", 'if [ "$PUBLICAR_SICONFI" = "true" ]; then siconfi=(--siconfi build/siconfi); fi']
    (comando,) = [l for l in linhas if l.startswith("python -m pipeline construir ")]
    assert ' "${siconfi[@]}"' in comando
    assert passo["run"].count("--siconfi") == 1 and "--siconfi-local" not in passo["run"]


# --- coletar-siconfi.yml --------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def coletar_yml():
    return (WORKFLOWS / "coletar-siconfi.yml").read_text(encoding="utf-8")


def test_coleta_mensal_longe_do_publicar_e_com_uma_fila_so(coletar_yml):
    w = yaml.safe_load(coletar_yml)
    assert w[True] == {"schedule": [{"cron": "23 3 5 * *"}], "workflow_dispatch": None}
    assert w["permissions"] == {"contents": "write"} and w["concurrency"] == {"group": "coletar-siconfi", "cancel-in-progress": False}
    (job,) = w["jobs"].values()
    medido = json.loads((RAIZ / "docs" / "medicoes" / "resultados" / "siconfi.json").read_text(encoding="utf-8"))["api"]["ano_inteiro"]
    assert job["timeout-minutes"] == 300 > 1.2 * sum(i["minutos"] for i in medido.values()) and "permissions" not in job


def test_coleta_mensal_confere_antes_de_trocar_a_release(coletar_yml):
    (job,) = yaml.safe_load(coletar_yml)["jobs"].values()
    passos = job["steps"]
    assert [p["uses"].split("@")[0] for p in passos if "uses" in p] == ["actions/checkout", "actions/setup-python", "actions/upload-artifact"]
    assert next(p for p in passos if "setup-python" in p.get("uses", ""))["with"]["python-version"] == "3.14"
    ordem = [posicao(passos, t) for t in ("pip install -r requirements.txt", "python -m pytest tests/test_siconfi.py", "pipeline coletar --saida build/coleta --anterior manifesto/ibge.json",
                                          "pipeline.siconfi coletar --municipios build/coleta/ibge.json --saida build/siconfi", "pipeline.siconfi conferir --pasta build/siconfi",
                                          "pipeline.siconfi publicar-release --pasta build/siconfi")]
    assert ordem == sorted(ordem) and ordem[-1] == len(passos) - 1
    testes = re.findall(r"tests/\S+\.py", passos[ordem[1]]["run"])
    assert "tests/test_siconfi_isolado.py" in testes and "tests/test_site_siconfi.py" in testes and all((RAIZ / t).is_file() for t in testes)
    # Qualquer passo que falhe para o job antes da Release: nenhum segue apesar do erro, e só o último recebe o token.
    assert not [p for p in passos if "continue-on-error" in p or "if" in p]
    assert [p.get("env") for p in passos if "env" in p] == [{"GH_TOKEN": "${{ github.token }}"}] and "env" in passos[-1]
    # A troca é do comando testado aqui, e não de `gh release`, que apaga e sobe arquivo por arquivo.
    for proibido in ("gh release", "--clobber", "git push", "secrets.", "actions/cache", "--cache", "requirements-sih"):
        assert proibido not in coletar_yml, proibido
    # Os mesmos oito arquivos, à mão se só a Release falhar: três horas de pedidos não se perdem.
    (artefato,) = [p for p in passos if "upload-artifact" in p.get("uses", "")]
    assert artefato["with"]["path"] == "build/siconfi" and ordem[4] < passos.index(artefato) < ordem[5]


def test_a_pagina_publicada_e_html_bem_formado(ligada, publicar):
    Pagina(publicar().pagina())
