"""A publicação do SIM e do SINASC: a versão no ar (pipeline/sim_sinasc_no_ar.py), `construir --sim-sinasc`, os passos
do Publicar e a base isolada. Falha do DATASUS mantém a versão que está no ar, e a execução termina vermelha. Falha de supressão, de dedução
ou da versão no ar para o job antes do site, e também o catálogo que contradiz um ano congelado.

As execuções seguem o próprio publicar.yml, com o executor de test_educacao_isolada.py: os passos são lidos dele, com as condições e os
comandos. A coleta, a supressão, os dois motores, a consulta e o site são os de verdade; só o DATASUS e o site no ar são falsos, com registros
inventados. Aqui as bases partem todas desligadas, em cópias do catálogo, e os testes a ligam numa cópia. Sem rede. Os testes que coletam precisam de
requirements-sih.txt; os outros, só de requirements.txt.
"""
import ast
import copy
import functools
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import test_sim_sinasc as fonte
import yaml
from conftest import resposta
from test_educacao_isolada import DECISOES, FIM, SEMANA_SEGUINTE, Parou, Publicar, passos_do
from test_educacao_no_ar import no_ar
from test_isoladas import SERIE, ler
from test_populacao_por_ano import coleta_com_serie
from test_sim_sinasc import PESSOAIS, SAO_PAULO, arquivos, ate, cifrar, como_em_27_12, precisa_dos_motores, regravada, registros, zipar
from test_site import coleta
from test_site_agropecuaria import agro_sintetica
from test_site_cnes import cnes_sintetico
from test_site_educacao import educacao_sintetica
from test_site_pib import Pagina, ligar, pib_sintetico
from test_site_sim_sinasc import sim_sinasc_sintetico

from pipeline import __main__ as cli
from pipeline import (agropecuaria, catalogo, cnes, educacao_no_ar, isoladas, pib, projeto, rede, sim_sinasc, sim_sinasc_no_ar, site,
                      site_sim_sinasc)
from pipeline.contrato import ErroDeContrato

# Cada teste liga só a base de que precisa: todas partem desligadas, qualquer que seja a chave no repositório.
pytestmark = pytest.mark.usefixtures("desligadas")

RAIZ = Path(__file__).resolve().parent.parent
REGRAS = sim_sinasc.carregar_regras()
BASE, PASTA = "ms_sim_sinasc", "dados/sim_sinasc/"
RESUMO, OBITOS, NASCIDOS = (PASTA + n for n in ("sim_sinasc.json", "obitos.parquet", "nascidos_vivos.parquet"))
OS_TRES = sorted([RESUMO, OBITOS, NASCIDOS])
SANTOS = "municipio/3548500/index.html"
AGORA = datetime(2026, 12, 27, 1, 0, tzinfo=timezone.utc)
UMA_SEMANA_DEPOIS = AGORA + timedelta(days=7)
COLETAR, CONFERIR_ANOS, GRAVAR = sim_sinasc.coletar, sim_sinasc.conferir_anos, sim_sinasc.gravar
CONSULTA, NO_AR, DEPENDENCIAS, COLETA = ("SIM e SINASC: consulta ao DATASUS", "SIM e SINASC: versão no ar (dados/sim_sinasc no site)", "SIM e SINASC: dependências",
                                         "SIM e SINASC: coleta, supressão e ataque conjunto com a versão no ar")
ATE_A_CONSULTA = [*DECISOES, FIM[0], CONSULTA]
LIGADO = [*ATE_A_CONSULTA, NO_AR, DEPENDENCIAS, COLETA, *FIM[1:]]


@pytest.fixture(autouse=True)
def fora_do_ci(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)


@pytest.fixture(scope="module")
def versao(tmp_path_factory):
    """Uma saída de `pipeline.sim_sinasc coletar`, sintética, no formato do catálogo de verdade."""
    return sim_sinasc_sintetico(tmp_path_factory.mktemp("versao") / "sim_sinasc")


@pytest.fixture
def ligada(tmp_path, monkeypatch):
    """O catálogo com publicacao.site: true, só para o teste."""
    ligar(tmp_path, monkeypatch, sim_sinasc, "sim_sinasc.yaml")


@pytest.fixture
def publicada(tmp_path, versao):
    """Um site no ar com a base, e o manifesto que o registra."""
    raiz = tmp_path / "no-site"
    shutil.copytree(versao, raiz / "dados" / "sim_sinasc")
    return raiz


def manifesto_de(raiz, caminho, **mudar):
    """O publicado.json de um site que está em `raiz`."""
    item = {"rotulo": "x", "situacao": "publicada", "coletado_em": "2026-12-20T00:51:00Z", "execucao": "7-1", "reprovada": None,
            "arquivos": {n: {"sha256": rede.sha256(d), "bytes": len(d)} for n, d in arquivos(raiz).items() if n.startswith(PASTA)}} | mudar
    caminho.write_text(json.dumps({"bases": {BASE: item}}), encoding="utf-8")
    return caminho


# --- Regras ---------------------------------------------------------------------------------------------------


def test_ligada_no_repositorio():
    assert REGRAS["publicacao"] == {"site": True} and list(sim_sinasc_no_ar.isolada(REGRAS)) == [BASE]
    assert sim_sinasc.pasta_no_site(REGRAS) + "/" == PASTA and sorted(PASTA + n for n in sim_sinasc_no_ar.ARQUIVOS) == OS_TRES
    # Os nomes fixos são os do catálogo.
    assert set(sim_sinasc_no_ar.PARQUETS) == {t["arquivo"] for t in REGRAS["tabelas"].values()}


def test_desligada_fica_fora_das_bases_isoladas(capsys):
    cat, regras = catalogo.carregar(), sim_sinasc.carregar_regras()
    assert regras["publicacao"] == {"site": False} and sim_sinasc_no_ar.isolada(regras) == {} and isoladas.bases(cat) == cat["isoladas"]
    assert sim_sinasc_no_ar.main(["publicacao"]) == 0 and capsys.readouterr().out == "publicar=false\n"


def test_ligada_manda_publicar_e_entra_nas_isoladas(ligada, capsys):
    assert sim_sinasc_no_ar.main(["publicacao"]) == 0 and capsys.readouterr().out == "publicar=true\n"
    assert set(isoladas.bases(catalogo.carregar())) == {"ibge_pop_ano", BASE}


@pytest.mark.parametrize("texto", ["publicacao: [", "versao: 1\n", "publicacao: { site: sim }"])
def test_regra_mal_escrita_para_e_nao_vira_false(texto, tmp_path, monkeypatch, capsys):
    caminho = tmp_path / "ruim.yaml"
    certo = (RAIZ / "catalogo" / "sim_sinasc.yaml").read_text(encoding="utf-8")
    caminho.write_text(certo.replace("publicacao: { site: true }", texto) if "sim" in texto else texto, encoding="utf-8")
    monkeypatch.setattr(sim_sinasc, "CATALOGO", caminho)
    for comando in (["publicacao"], ["segue", "--coleta", str(tmp_path)]):
        assert sim_sinasc_no_ar.main(comando) == 1
        saida = capsys.readouterr()
        # Nada em stdout, que o workflow grava em $GITHUB_OUTPUT.
        assert saida.out == "" and "::error title=SIM e SINASC no ar::" in saida.err


def test_segue_diz_se_a_base_reprovou_e_precisa_do_registro_da_coleta(ligada, tmp_path, monkeypatch, capsys, desligadas):
    segue = lambda: (sim_sinasc_no_ar.main(["segue", "--coleta", str(tmp_path)]), capsys.readouterr())
    codigo, saida = segue()
    assert codigo == 1 and saida.out == "" and "reprovadas.json não existe" in saida.err
    for reprovadas, esperado in (({}, "true"), ({"ibge_pop_ano": {"erro": "x", "motivo": "y"}}, "true"), ({BASE: {"erro": "x", "motivo": "y"}}, "false")):
        isoladas.registrar(tmp_path, "coleta", reprovadas, "agora")
        codigo, saida = segue()
        assert (codigo, saida.out, saida.err) == (0, f"segue={esperado}\n", "")
    # Desligada, ela não segue, com reprovação ou sem.
    monkeypatch.setattr(sim_sinasc, "CATALOGO", desligadas["sim_sinasc.yaml"])
    isoladas.registrar(tmp_path, "coleta", {}, "agora")
    assert segue()[1].out == "segue=false\n"


def test_so_precisa_do_que_requirements_txt_instala(tmp_path):
    importados = set()
    for no in ast.walk(ast.parse((RAIZ / "pipeline" / "sim_sinasc_no_ar.py").read_text(encoding="utf-8"))):
        if isinstance(no, ast.Import):
            importados |= {a.name.split(".")[0] for a in no.names}
        elif isinstance(no, ast.ImportFrom):
            importados |= {a.name for a in no.names} if no.level else {no.module.split(".")[0]}
    assert importados - set(sys.stdlib_module_names) == {"isoladas", "projeto", "rede", "sim_sinasc", "site_sim_sinasc"}
    # Os comandos que o Publicar roda antes de instalar as dependências, num Python em que elas não existem.
    codigo = f"""
import functools, sys
class Falta:
    def find_spec(self, nome, *resto):
        if nome.split(".")[0] in ("numpy", "pandas", "scipy", "datasus_dbc", "duckdb"):
            raise ModuleNotFoundError(nome, name=nome)
sys.meta_path.insert(0, Falta())
from pipeline import isoladas, rede, sim_sinasc, sim_sinasc_no_ar
nao_ha = lambda url, **o: rede.Resposta(404 if "sim_sinasc" in url else 200, {{}}, b"", 0.1)
sim_sinasc_no_ar.consultar = functools.partial(sim_sinasc_no_ar.consultar, pedir=nao_ha)
isoladas.registrar({str(tmp_path)!r}, "coleta", {{}}, "agora")
sim_sinasc.conferir_anos = lambda *a: None
assert sim_sinasc_no_ar.main(["publicacao"]) == sim_sinasc_no_ar.main(["segue", "--coleta", {str(tmp_path)!r}]) == 0
assert sim_sinasc.main(["consultar"]) == sim_sinasc_no_ar.main(["consultar", "--destino", {str(tmp_path / "no-ar")!r}]) == 0
"""
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", codigo], cwd=RAIZ, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    assert "nenhuma versão; primeira publicação" in r.stdout and "são os do catálogo" in r.stdout


# --- Consulta ao site -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("manifesto", [None, '{"bases": {}}', '{"bases": {"ms_sim_sinasc": {"situacao": "fora", "ultima_publicada": null}}}'])
def test_primeira_publicacao_e_404_com_o_site_respondendo_e_nada_no_manifesto(manifesto, tmp_path):
    destino, pedir, registro = tmp_path / "no-ar", no_ar(tmp_path / "vazio"), None
    if manifesto:
        registro = tmp_path / "publicado.json"
        registro.write_text(manifesto, encoding="utf-8")
    estado = sim_sinasc_no_ar.consultar(destino, REGRAS, pedir, agora=AGORA, manifesto=registro)
    assert estado == {"existe": False, "consultado_em": "2026-12-27T01:00:00Z", "motivo": "primeira publicação"}
    assert set(arquivos(destino)) == {"estado.json"} and ler(destino / "estado.json") == estado and sim_sinasc_no_ar.pasta_no_ar(destino) is None
    assert [u for u, _ in pedir.pedidos] == [f"{projeto.SITE}{c}?consulta=20261227T010000" for c in (RESUMO, "")]


@pytest.mark.parametrize("trocas, raiz, mensagem", [
    ({}, 503, "HTTP 404 em .*sim_sinasc.json, e o site respondeu HTTP 503"),
    ({}, 404, "e o site respondeu HTTP 404"),
    ({"": rede.ErroDeRede("a raiz não respondeu")}, 200, "a raiz não respondeu"),
    ({RESUMO: rede.ErroDeRede("sem conexão")}, 200, "sem conexão"),
    ({RESUMO: rede.Resposta(500, {}, b"", 0.1)}, 200, "HTTP 500"),
    ({RESUMO: rede.Resposta(403, {}, b"", 0.1)}, 200, "HTTP 403"),
])
def test_falha_ao_consultar_para_e_nao_parece_primeira_publicacao(trocas, raiz, mensagem, tmp_path, publicada):
    destino = tmp_path / "no-ar"
    sim_sinasc_no_ar.consultar(destino, REGRAS, no_ar(publicada))        # uma consulta anterior, que deu certo
    with pytest.raises(sim_sinasc_no_ar.ErroNoAr, match=f"Não consegui consultar a versão no ar do SIM e do SINASC: .*{mensagem}") as erro:
        sim_sinasc_no_ar.consultar(destino, REGRAS, no_ar(tmp_path / "vazio", raiz, trocas))
    # Nem a consulta anterior fica: ela passaria por versão no ar. E o erro nunca é o de uma fonte, que se isola.
    assert sorted(p.name for p in tmp_path.iterdir()) == ["no-site"] and not isinstance(erro.value, isoladas.FALHAS_DE_FONTE)
    with pytest.raises(sim_sinasc_no_ar.ErroNoAr, match="Rode antes"):
        sim_sinasc_no_ar.pasta_no_ar(destino)


def test_versao_no_ar_baixada_e_conferida_com_o_manifesto(tmp_path, publicada):
    destino, pedir = tmp_path / "no-ar", no_ar(publicada)
    estado = sim_sinasc_no_ar.consultar(destino, REGRAS, pedir, agora=AGORA, manifesto=manifesto_de(publicada, tmp_path / "publicado.json"))
    no_site, baixados = arquivos(publicada / PASTA), arquivos(destino)
    assert baixados.pop("estado.json") and baixados == no_site and len(no_site) == 3
    assert estado == {"existe": True, "consultado_em": "2026-12-27T01:00:00Z",
                      "arquivos": {n: {"bytes": len(d), "sha256": rede.sha256(d)} for n, d in no_site.items()}} == ler(destino / "estado.json")
    # Todo pedido leva a marca, contra cópia velha do cache do host, e nenhum corpo é alterado antes da conferência.
    assert sorted(u for u, _ in pedir.pedidos) == [f"{projeto.SITE}{n}?consulta=20261227T010000" for n in OS_TRES]
    assert all(o == {"descomprimir": False} for _, o in pedir.pedidos) and sim_sinasc_no_ar.pasta_no_ar(destino) == destino
    # A seguinte troca a pasta inteira, e sem versão no ar nada sobra desta.
    assert sim_sinasc_no_ar.consultar(destino, REGRAS, no_ar(tmp_path / "vazio"))["existe"] is False and set(arquivos(destino)) == {"estado.json"}


def editar(raiz, mudar):
    resumo = ler(raiz / RESUMO)
    mudar(resumo)
    (raiz / RESUMO).write_text(json.dumps(resumo), encoding="utf-8")


@pytest.mark.parametrize("estragar, mensagem", [
    (lambda p: (p / OBITOS).write_bytes((p / OBITOS).read_bytes()[:-1] + b"x"), "obitos.parquet: não confere com o SHA-256 de sim_sinasc.json"),
    (lambda p: (p / NASCIDOS).write_bytes(b"curto"), "nascidos_vivos.parquet: tem 5 bytes, e sim_sinasc.json declara"),
    (lambda p: (p / OBITOS).unlink(), "HTTP 404 em .*obitos.parquet"),
    (lambda p: (p / RESUMO).write_text("<html>manutenção</html>", encoding="utf-8"), "não é um JSON válido"),
    (lambda p: (p / RESUMO).write_bytes(b"\xff\xfe"), "não é um JSON válido"),
    (lambda p: (p / RESUMO).write_text("[]", encoding="utf-8"), "não é o resumo de uma versão do SIM e do SINASC"),
    (lambda p: editar(p, lambda r: r["base"].update(id="ms_cnes")), "não é o resumo de uma versão do SIM e do SINASC"),
    (lambda p: editar(p, lambda r: r.pop("arquivos")), "a lista de arquivos não é"),
    (lambda p: editar(p, lambda r: r["arquivos"].pop("obitos.parquet")), "a lista de arquivos não é"),
    # Um arquivo a mais, qualquer que seja o nome, nunca é pedido nem gravado.
    *((lambda p, n=nome: editar(p, lambda r: r["arquivos"].update({n: r["arquivos"]["obitos.parquet"]})), "a lista de arquivos não é")
      for nome in ("registros.parquet", "../fora.parquet", "..\\fora.parquet", "/fora.parquet", "C:/fora.parquet", "obitos.parquet\n", "estado.json")),
    (lambda p: editar(p, lambda r: r["arquivos"]["obitos.parquet"].pop("sha256")), "obitos.parquet sem o tamanho ou o SHA-256"),
    (lambda p: editar(p, lambda r: r["arquivos"]["obitos.parquet"].update(bytes="10")), "obitos.parquet sem o tamanho ou o SHA-256"),
    (lambda p: editar(p, lambda r: r["arquivos"]["obitos.parquet"].update(sha256="x" * 64)), "obitos.parquet sem o tamanho ou o SHA-256"),
])
def test_versao_no_ar_que_nao_confere_nao_deixa_nada(estragar, mensagem, tmp_path, publicada):
    estragar(publicada)
    pedir = no_ar(publicada)
    with pytest.raises(sim_sinasc_no_ar.ErroNoAr, match=mensagem):
        sim_sinasc_no_ar.consultar(tmp_path / "no-ar", REGRAS, pedir)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["no-site"]
    assert {u.split("?")[0].removeprefix(projeto.SITE) for u, _ in pedir.pedidos} <= set(OS_TRES)


def test_disco_que_falha_no_meio_nao_deixa_pasta_pela_metade(tmp_path, publicada, monkeypatch):
    original, vezes = Path.write_bytes, []

    def cheio(self, dados):
        vezes.append(self)
        if len(vezes) == 3:
            raise OSError("disco cheio")
        return original(self, dados)
    monkeypatch.setattr(Path, "write_bytes", cheio)
    with pytest.raises(OSError, match="disco cheio"):
        sim_sinasc_no_ar.consultar(tmp_path / "no-ar", REGRAS, no_ar(publicada))
    assert len(vezes) == 3 and sorted(p.name for p in tmp_path.iterdir()) == ["no-site"]


def test_pasta_que_nao_e_de_uma_consulta_nao_e_apagada(tmp_path, publicada, versao):
    alheia, pedir = shutil.copytree(versao, tmp_path / "sim_sinasc"), no_ar(publicada)
    with pytest.raises(sim_sinasc_no_ar.ErroNoAr, match="não é de uma consulta"):
        sim_sinasc_no_ar.consultar(alheia, REGRAS, pedir)
    assert arquivos(alheia) == arquivos(versao) and pedir.pedidos == []


@pytest.mark.parametrize("situacao", [{}, {"situacao": "mantida"}, {"situacao": "fora", "arquivos": None}])
def test_base_ja_publicada_que_sumiu_do_site_nao_volta_como_primeira(situacao, tmp_path, publicada):
    registro = manifesto_de(publicada, tmp_path / "publicado.json")
    if situacao.get("situacao") == "fora":
        antes = ler(registro)["bases"][BASE]
        situacao = situacao | {"ultima_publicada": {c: antes[c] for c in ("coletado_em", "execucao", "arquivos")}}
    manifesto_de(publicada, registro, **situacao)
    with pytest.raises(sim_sinasc_no_ar.ErroNoAr, match=r"respondeu 404, mas publicado.json registra .* já foi ao ar \(execução 7-1, coleta de 2026-12-20T00:51:00Z\). Não é a primeira"):
        sim_sinasc_no_ar.consultar(tmp_path / "no-ar", REGRAS, no_ar(tmp_path / "vazio"), manifesto=registro)
    assert not (tmp_path / "no-ar").exists()


@pytest.mark.parametrize("mudar", [
    lambda a: a[OBITOS].update(sha256="0" * 64), lambda a: a[RESUMO].update(sha256="0" * 64), lambda a: a[NASCIDOS].update(bytes=1), lambda a: a.pop(NASCIDOS),
    lambda a: a.update({PASTA + "outro.parquet": {"sha256": "0" * 64, "bytes": 1}})])
def test_versao_no_site_que_nao_e_a_do_manifesto_para(mudar, tmp_path, publicada):
    """Confere com ela mesma, e não é a que o manifesto registra: os anos congelados seriam os de outra versão."""
    registro = manifesto_de(publicada, tmp_path / "publicado.json")
    dados = ler(registro)
    mudar(dados["bases"][BASE]["arquivos"])
    registro.write_text(json.dumps(dados), encoding="utf-8")
    with pytest.raises(sim_sinasc_no_ar.ErroNoAr, match="não é a que publicado.json registra .*execução 7-1"):
        sim_sinasc_no_ar.consultar(tmp_path / "no-ar", REGRAS, no_ar(publicada), manifesto=registro)
    assert not (tmp_path / "no-ar").exists()


@pytest.mark.parametrize("conteudo", [None, "{", '{"outra": 1}', "[]"])
def test_manifesto_que_nao_se_le_para_antes_de_pedir_qualquer_coisa(conteudo, tmp_path):
    registro, pedir = tmp_path / "publicado.json", no_ar(tmp_path / "vazio")
    if conteudo is not None:
        registro.write_text(conteudo, encoding="utf-8")
    with pytest.raises(sim_sinasc_no_ar.ErroNoAr, match="não deu para saber se o SIM e o SINASC já foram publicados"):
        sim_sinasc_no_ar.consultar(tmp_path / "no-ar", REGRAS, pedir, manifesto=registro)
    assert not (tmp_path / "no-ar").exists() and pedir.pedidos == []


def test_linha_de_comando_da_consulta(tmp_path, publicada, monkeypatch, capsys):
    destino, consultar = str(tmp_path / "no-ar"), sim_sinasc_no_ar.consultar

    def comando(pedir):
        monkeypatch.setattr(sim_sinasc_no_ar, "consultar", functools.partial(consultar, pedir=pedir))
        return sim_sinasc_no_ar.main(["consultar", "--destino", destino])
    assert comando(no_ar(publicada)) == 0 and "SIM e SINASC no ar: 3 arquivos" in capsys.readouterr().out
    assert comando(no_ar(tmp_path / "vazio")) == 0 and "nenhuma versão; primeira publicação" in capsys.readouterr().out
    assert comando(no_ar(tmp_path / "vazio", raiz=503)) == 1
    assert "::error title=SIM e SINASC no ar::Não consegui consultar" in capsys.readouterr().err and not Path(destino).exists()


@pytest.mark.parametrize("estragar, mensagem", [
    (lambda p: [f.unlink() for f in p.rglob("*") if f.is_file()], "não dá para saber se há versão no ar.*Rode antes"),
    (lambda p: (p / "estado.json").write_text("{", encoding="utf-8"), "estado.json: não é um JSON válido"),
    (lambda p: (p / "estado.json").write_text("[]", encoding="utf-8"), "não é o estado de uma consulta"),
    (lambda p: (p / "estado.json").write_text('{"existe": "false"}', encoding="utf-8"), "não é o estado de uma consulta"),
    (lambda p: (p / "estado.json").write_text('{"existe": true, "arquivos": {}}', encoding="utf-8"), "não é o estado de uma consulta"),
    # Uma versão na pasta com o estado de primeira publicação coletaria de novo os anos congelados.
    (lambda p: (p / "estado.json").write_text('{"existe": false}', encoding="utf-8"), "diz que não há versão no ar, e a pasta não corresponde"),
    (lambda p: (p / "sim_sinasc.json").unlink(), r"faltam: \['sim_sinasc.json'\]"),
    (lambda p: (p / "obitos.parquet").write_bytes(b"x"), "obitos.parquet: diferente do que a consulta baixou"),
    (lambda p: (p / "extra.txt").write_text("x", encoding="utf-8"), r"a mais: \['extra.txt'\]"),
])
def test_pasta_da_consulta_estragada_para(estragar, mensagem, tmp_path, publicada, versao):
    pasta = tmp_path / "no-ar"
    sim_sinasc_no_ar.consultar(pasta, REGRAS, no_ar(publicada))
    estragar(pasta)
    with pytest.raises(sim_sinasc_no_ar.ErroNoAr, match=mensagem):
        sim_sinasc_no_ar.pasta_no_ar(pasta)
    # A pasta escolhida à mão, sem estado, continua valendo: sim_sinasc_versoes.ler_no_ar a confere inteira.
    assert sim_sinasc_no_ar.pasta_no_ar(versao) == versao


# --- A base isolada e a cópia para o site ---------------------------------------------------------------------


@pytest.mark.parametrize("estragar, mensagem", [
    (lambda p: (p / OBITOS).unlink(), r"faltam: \['obitos.parquet'\]"),
    (lambda p: (p / RESUMO).unlink(), r"faltam: \['sim_sinasc.json'\]"),
    (lambda p: (p / PASTA / "Mortalidade_Geral_2025_csv.zip").write_bytes(b"x"), r"a mais: \['Mortalidade_Geral_2025_csv.zip'\]"),
    (lambda p: ((p / PASTA / "ano").mkdir(), (p / PASTA / "ano" / "obitos.parquet").write_bytes(b"x")), r"a mais: \['ano/obitos.parquet'\]"),
    (lambda p: (p / OBITOS).write_bytes((p / OBITOS).read_bytes() + b"x"), "obitos.parquet: tem .* bytes, e sim_sinasc.json declara"),
    (lambda p: (p / OBITOS).write_bytes((p / OBITOS).read_bytes()[:-1] + b"x"), "obitos.parquet: não confere com o SHA-256"),
])
def test_so_os_tres_arquivos_conferidos_vao_para_o_manifesto(estragar, mensagem, tmp_path, publicada):
    assert sorted(sim_sinasc_no_ar.arquivos_da_versao(publicada, "dados/sim_sinasc")) == OS_TRES
    assert sim_sinasc_no_ar.arquivos_da_versao(tmp_path / "vazia", "dados/sim_sinasc") == []
    estragar(publicada)
    with pytest.raises(sim_sinasc_no_ar.ErroNoAr, match=mensagem):
        sim_sinasc_no_ar.arquivos_da_versao(publicada, "dados/sim_sinasc")


@pytest.mark.parametrize("caminho", [
    "dados/sim_sinasc/../../index.html", "dados/sim_sinasc\\obitos.parquet", "/dados/sim_sinasc/obitos.parquet", "dados/sim_sinasc//obitos.parquet",
    "dados/sim_sinasc/obitos.parquet\n", "dados/sim_sinasc/OBITOS.parquet", "dados/sim_sinasc/estado.json", "dados/sim_sinasc/registros.parquet",
    "dados/ibge/populacao.parquet", "obitos.parquet", "dados/sim_sinasc/", ""])
def test_caminho_fora_dos_tres_nao_e_reconhecido(caminho, ligada):
    reconhecer = isoladas.bases(catalogo.carregar())[BASE]["reconhecer"]
    assert not reconhecer(caminho) and all(map(reconhecer, OS_TRES))


def test_copia_so_os_tres_arquivos_que_foram_conferidos(tmp_path, versao):
    origem, destino = shutil.copytree(versao, tmp_path / "v"), tmp_path / "site" / "dados" / "sim_sinasc"
    # O que uma coleta local com --cache dentro da própria pasta deixaria: não pode ir junto.
    (origem / "cache").mkdir()
    (origem / "cache" / "Mortalidade_Geral_2025_csv.zip").write_bytes(";".join(PESSOAIS).encode())
    dados = site_sim_sinasc.carregar(origem)
    assert site_sim_sinasc.copiar(origem, destino, dados) == sorted(sim_sinasc_no_ar.ARQUIVOS) and arquivos(destino) == arquivos(versao)
    with pytest.raises(site_sim_sinasc.ErroSimSinasc, match="misturaria duas versões"):
        site_sim_sinasc.copiar(origem, destino, dados)


@pytest.mark.parametrize("nome, estragar", [
    ("obitos.parquet", lambda b: b[:-1] + b"x"), ("nascidos_vivos.parquet", lambda b: b + b"x"), ("obitos.parquet", lambda b: b""),
    ("sim_sinasc.json", lambda b: b.replace(b"2026-12-25T01:30:00Z", b"2026-12-26T01:30:00Z")), ("sim_sinasc.json", lambda b: b + b"\n")])
def test_arquivo_que_muda_depois_de_carregar_nao_e_copiado(tmp_path, versao, nome, estragar):
    origem = shutil.copytree(versao, tmp_path / "v")
    dados, antes = site_sim_sinasc.carregar(origem), (origem / nome).read_bytes()
    (origem / nome).write_bytes(estragar(antes))
    assert (origem / nome).read_bytes() != antes
    with pytest.raises(site_sim_sinasc.ErroSimSinasc, match=f"{nome}: mudou depois de conferido"):
        site_sim_sinasc.copiar(origem, tmp_path / "destino", dados)
    assert not (tmp_path / "destino").exists()


# --- `construir --sim-sinasc` -----------------------------------------------------------------------------------


@pytest.mark.parametrize("ci", [True, False])
def test_recusada_enquanto_o_catalogo_nao_mandar(ci, tmp_path, monkeypatch, versao):
    if ci:
        monkeypatch.setenv("CI", "true")
    saida, pasta = tmp_path / "site", tmp_path / "coleta"
    for p in (saida, pasta):
        p.mkdir()
    (saida / "index.html").write_text("site anterior", encoding="utf-8")
    (pasta / "ibge.json").write_text(json.dumps(coleta(), ensure_ascii=False), encoding="utf-8")
    with pytest.raises(site.ErroDePublicacao, match=r"--sim-sinasc publica os óbitos e nascidos vivos, e catalogo/sim_sinasc.yaml tem publicacao: \{site: false\}"):
        cli.main(["construir", "--coleta", str(pasta), "--saida", str(saida), "--sim-sinasc", str(versao)])
    assert list(arquivos(saida)) == ["index.html"]


def test_publicar_e_conferir_nao_andam_juntas(tmp_path, ligada, versao, capsys):
    with pytest.raises(SystemExit):
        cli.main(["construir", "--coleta", "c", "--saida", str(tmp_path / "s"), "--sim-sinasc", str(versao), "--sim-sinasc-local", str(versao)])
    assert "not allowed with argument" in capsys.readouterr().err
    with pytest.raises(site.ErroDePublicacao, match="--sim-sinasc e --sim-sinasc-local não andam juntas"):
        site.construir(coleta(), catalogo.carregar(), tmp_path / "s", sim_sinasc=versao, sim_sinasc_local=versao)
    assert not (tmp_path / "s").exists()


def test_publicada_leva_a_secao_os_tres_arquivos_e_a_data_da_origem(ligada, tmp_path, monkeypatch, versao):
    cat = catalogo.carregar()
    montar = lambda nome, **opcoes: (site.construir(coleta(), cat, tmp_path / nome, **opcoes), arquivos(tmp_path / nome))
    (_, sem), (_, local) = montar("sem"), montar("local", sim_sinasc_local=versao)
    monkeypatch.setenv("CI", "true")                                      # publicar é justamente o que roda no CI
    resultado, com = montar("com", sim_sinasc=versao)
    assert {n: d for n, d in com.items() if n.startswith(PASTA)} == {PASTA + n: d for n, d in arquivos(versao).items()}
    item = resultado["isoladas"][BASE]
    assert (item["rotulo"], item["situacao"], item["reprovada"]) == ("Óbitos e nascidos vivos", "publicada", None)
    assert item["arquivos"] == {n: {"sha256": rede.sha256(com[n]), "bytes": len(com[n])} for n in OS_TRES}
    assert json.loads(com["versao.json"])["sim_sinasc"] == "publicados, com os arquivos em dados/sim_sinasc"
    # Sem a data da origem, mais velha que a do IBGE aqui, as páginas são as do build local, e o resto do site é o de sempre.
    paginas = {n for n in sem if n.startswith("municipio/")}
    assert all(com[n] == local[n] != sem[n] for n in paginas) and {n for n in com if com[n] != sem.get(n)} == paginas | {*OS_TRES, "versao.json"}


def test_revisao_na_origem_muda_o_sitemap_so_quando_publicada_e_a_previa_nao_conta(ligada, tmp_path):
    def modificada(resumo):
        resumo["fontes"]["obitos"]["2022"]["last_modified"] = "Fri, 15 Jan 2027 02:30:00 GMT"
        resumo["fontes"]["obitos"]["2026"]["last_modified"] = "Mon, 15 Feb 2027 02:30:00 GMT"
    nova, cat, data = sim_sinasc_sintetico(tmp_path / "nova", modificada), catalogo.carregar(), b"<lastmod>2027-01-15T02:30:00Z</lastmod>"
    assert site_sim_sinasc.ultima_alteracao(site_sim_sinasc.carregar(nova)) == "2027-01-15T02:30:00Z"
    site.construir(coleta(), cat, tmp_path / "local", sim_sinasc_local=nova)
    site.construir(coleta(), cat, tmp_path / "com", sim_sinasc=nova)
    assert data not in (tmp_path / "local" / "sitemap.xml").read_bytes()
    assert (tmp_path / "com" / "sitemap.xml").read_bytes().count(data) == len(coleta()["municipios"]) == 3


def test_as_cinco_bases_publicadas_juntas_cabem_na_pagina_e_os_arquivos_no_limite(ligada, tmp_path, monkeypatch, versao):
    for modulo, nome in ((pib, "pib.yaml"), (agropecuaria, "agropecuaria.yaml"), (educacao_no_ar, "educacao.yaml"), (cnes, "cnes.yaml")):
        ligar(tmp_path, monkeypatch, modulo, nome)
    cat = copy.deepcopy(catalogo.carregar())
    resultado = site.construir(coleta(), cat, tmp_path / "s", sim_sinasc=versao, cnes=cnes_sintetico(tmp_path / "cnes"), pib=pib_sintetico(tmp_path / "pib"),
                               agropecuaria=agro_sintetica(tmp_path / "agro"), educacao=educacao_sintetica(tmp_path / "edu", anos=(2024, 2025)))
    assert {b: i["situacao"] for b, i in resultado["isoladas"].items()} == dict.fromkeys(("ibge_pib_municipios", "ibge_agropecuaria", "ms_cnes", "inep_educacao", BASE), "publicada")
    assert resultado["tamanho"]["maior_pagina_bytes"] < 100_000
    Pagina((tmp_path / "s" / SANTOS).read_text(encoding="utf-8"))
    cat["limites"]["arquivo_mib"] = 0.0001
    with pytest.raises(site.ErroDeLimite, match="dados/sim_sinasc/sim_sinasc.json"):
        site.construir(coleta(), cat, tmp_path / "s2", sim_sinasc=versao)


# --- --isolar: o que o comando recusa ---------------------------------------------------------------------------


@pytest.fixture
def comando(tmp_path, monkeypatch, capsys):
    """Os comandos do Publicar, com a pasta da coleta do IBGE, e sem deixar nenhum pedido sair."""
    pasta = tmp_path / "coleta"
    pasta.mkdir()
    (pasta / "ibge.json").write_text(json.dumps({"municipios": [{"codigo": c, "uf": u} for c, u in fonte.MUNICIPIOS.items()]}), encoding="utf-8")
    isoladas.registrar(pasta, "coleta", {"ibge_pop_ano": {"erro": "ErroDeRede", "motivo": "x"}}, "antes")
    monkeypatch.setattr(sim_sinasc, "exigir_motores", lambda: pytest.fail("a coleta começou"))
    monkeypatch.setattr(sim_sinasc, "conferir_anos", lambda *a: pytest.fail("pedido ao DATASUS"))

    def rodar(nome, *mais):
        argumentos = ["--municipios", str(pasta / "ibge.json"), "--saida", str(tmp_path / "saida")] if nome == "coletar" else []
        return sim_sinasc.main([nome, *argumentos, "--isolar", str(pasta), *mais]), capsys.readouterr().out
    antes = (pasta / "reprovadas.json").read_bytes()
    yield rodar
    # Nenhuma recusa daqui vira reprovação: o job para.
    assert (pasta / "reprovadas.json").read_bytes() == antes and not (tmp_path / "saida").exists()


@pytest.mark.parametrize("nome", ["consultar", "coletar"])
def test_isolar_e_recusado_com_a_publicacao_desligada(nome, comando, tmp_path):
    codigo, texto = comando(nome)
    assert codigo == 1 and "::error title=SIM e SINASC, ErroDeRegras::--isolar só vale com publicacao: {site: true}" in texto
    # E uma reprovação da base não é aceita pelos passos seguintes.
    isoladas.registrar(tmp_path, "coleta", {BASE: {"erro": "x", "motivo": "y"}}, "agora")
    with pytest.raises(isoladas.ErroDeIsolamento, match="não estão em isoladas no catálogo"):
        isoladas.ler_reprovadas(tmp_path, catalogo.carregar())


def test_isolar_pede_a_versao_no_ar_e_recusa_guardar_os_registros(ligada, comando, tmp_path, versao):
    codigo, texto = comando("coletar")
    assert codigo == 1 and "ErroDeRegras::--isolar pede --no-ar" in texto
    codigo, texto = comando("coletar", "--no-ar", str(versao), "--cache", str(tmp_path / "cache"))
    assert codigo == 1 and "ErroDeRegras::--isolar não aceita --cache" in texto and not (tmp_path / "cache").exists()
    codigo, texto = comando("coletar", "--no-ar", str(tmp_path / "nunca-consultada"))
    assert codigo == 1 and "::error title=SIM e SINASC, ErroNoAr::" in texto and "Rode antes" in texto


# --- As execuções ---------------------------------------------------------------------------------------------


class Origem(fonte.Origem):
    """O S3 de test_sim_sinasc, com uma falha por cima. `falhar` recebe (método, caminho) e pode levantar ou devolver outra resposta."""

    def __init__(self, falhar=lambda metodo, caminho: None, **opcoes):
        super().__init__(**opcoes)
        self.falhar = falhar

    def __call__(self, url, metodo="GET", **opcoes):
        return self.falhar(metodo, url.removeprefix(sim_sinasc.S3)) or super().__call__(url, metodo, **opcoes)


class FtpForaDoAr(fonte.Ftp):
    def listar(self, pasta):
        raise rede.ErroDeRede(f"ftp://{sim_sinasc.FTP}{pasta} não respondeu após 3 tentativas (TimeoutError)")


class FtpQueCai(fonte.Ftp):
    def baixar(self, caminho):
        raise rede.ErroDeRede(f"ftp://{sim_sinasc.FTP}{caminho} não respondeu após 3 tentativas (EOFError: arquivo pela metade)")


def proibido(*a, **o):
    raise AssertionError("pedido ao DATASUS com a publicação desligada")


class Execucoes(Publicar):
    """O Publicar inteiro, do passo que consulta os catálogos até o manifesto, com o DATASUS falso. A educação fica desligada, e por isso o
    INEP é de enfeite."""

    def __init__(self, raiz, monkeypatch, capsys):
        self.raiz, self.mp, self.capsys = raiz, monkeypatch, capsys
        self.numero, self.no_ar_dir, self.manifesto_dir, self.cache = 0, raiz / "vazio", None, {}
        self.no_ar_dir.mkdir(parents=True)
        self.inep, self.consultar, self.agora = types.SimpleNamespace(falhar=None, pedidos=[]), educacao_no_ar.consultar, AGORA

    def __call__(self, origem=None, ftp=None, **opcoes):
        origem, ftp = origem or Origem(), ftp or fonte.Ftp()
        self.mp.setattr(sim_sinasc, "conferir_anos", lambda regras, pedir, _: CONFERIR_ANOS(regras, origem, ftp))
        self.mp.setattr(sim_sinasc, "coletar", functools.partial(COLETAR, pedir=origem, ftp=ftp, agora=self.agora))
        # Os municípios da origem falsa são doze, e a coleta do IBGE do teste tem três.
        self.mp.setattr(sim_sinasc, "ler_municipios", lambda caminho: fonte.MUNICIPIOS)
        return super().__call__(**opcoes)

    def da_base(self):
        return {n: d for n, d in self.site.items() if n.startswith(PASTA)}

    def pedidos_ao_site(self, marca):
        return sorted(u.split(f"?{marca}=")[0].removeprefix(projeto.SITE) for u, _ in self.site_no_ar.pedidos if f"?{marca}=" in u)

    def parou_sem_site(self, antes):
        """O job parou: nada reprovado, nenhum site construído, e o de antes continua no ar."""
        assert self.reprovadas() == {} and not (self.pasta / "build" / "site").exists() and self.no_ar_dir == antes
        assert not (self.pasta / "build" / "sim_sinasc").exists() and FIM[1] not in self.rodaram


def usar(regras, tmp_path, monkeypatch, ligado=True):
    """`regras` como catálogo da coleta e das páginas."""
    caminho = tmp_path / f"regras-{len(list(tmp_path.iterdir()))}.yaml"
    caminho.write_text(yaml.safe_dump(regras | {"publicacao": {"site": ligado}}, allow_unicode=True, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr(sim_sinasc, "CATALOGO", caminho)
    monkeypatch.setattr(site_sim_sinasc, "CATALOGO", caminho)


@pytest.fixture
def publicar(tmp_path, monkeypatch, capsys):
    """Com todas as bases desligadas."""
    return Execucoes(tmp_path / "execucoes", monkeypatch, capsys)


@pytest.fixture
def execucoes(tmp_path, monkeypatch, capsys):
    """Ligado, com as regras e os anos da origem falsa."""
    if importlib.util.find_spec("datasus_dbc"):
        import datasus_dbc
        monkeypatch.setattr(datasus_dbc, "decompress_bytes", bytes)
    usar(fonte.REGRAS, tmp_path, monkeypatch)
    return Execucoes(tmp_path / "execucoes", monkeypatch, capsys)


def blocos(html):
    """A seção e o bloco dela em Fonte e método."""
    return re.findall(r'<section class="sim-sinasc".*?</section>|<section class="fonte__bloco" aria-labelledby="f-sim-sinasc">.*?</section>', html, re.S)


def sem_ela(e):
    return not e.da_base() and not blocos(e.pagina()) and "sim_sinasc" not in json.loads(e.site["versao.json"])


def test_desligada_o_publicar_nao_pede_nada_e_o_site_sai_igual(publicar, tmp_path):
    e = publicar(proibido, types.SimpleNamespace(listar=proibido, ficha=proibido, baixar=proibido))
    assert e.rodaram == [*DECISOES, *FIM] and e.saidas["sim-sinasc"] == {"publicar": "false"}
    assert (e.codigo, e.erros, list(e.registro), e.site_no_ar.pedidos, e.reprovadas()) == (0, [], ["ibge_pop_ano"], [], {})
    # Byte a byte, o que sai sem passo nenhum do Publicar.
    site.construir(coleta_com_serie()[0], catalogo.carregar(), tmp_path / "direto", execucao="1")
    assert e.site == arquivos(tmp_path / "direto") and sem_ela(e)


@precisa_dos_motores
def test_primeira_publicacao_e_a_seguinte_com_os_anos_congelados(execucoes):
    e = execucoes()
    assert e.rodaram == LIGADO and (e.codigo, e.erros, e.reprovadas()) == (0, [], {}) and e.pedidos_ao_site("consulta") == ["", RESUMO]
    assert "Sem versão no ar do SIM e do SINASC: primeira publicação" in e.log and sorted(e.da_base()) == OS_TRES
    item, primeira = e.registro[BASE], e.da_base()
    assert (item["situacao"], item["execucao"]) == ("publicada", "1") and item["arquivos"] == {n: {"sha256": rede.sha256(d), "bytes": len(d)} for n, d in primeira.items()}
    assert len(blocos(e.pagina())) == 2 and "Arquivos baixados em 26/12/2026 (de 2022 a 2024)." in e.pagina()
    da_primeira = e.pagina()
    # Na seguinte, o DATASUS regravou os três anos. Os números, as ocultas e a data da coleta deles são os que já estavam no site.
    e.agora = UMA_SEMANA_DEPOIS
    e = execucoes(**regravada(2), coleta=SEMANA_SEGUINTE)
    assert (e.codigo, e.erros) == (0, []) and e.pedidos_ao_site("consulta") == OS_TRES and e.registro[BASE]["execucao"] == "2"
    assert e.log.count(": congelado, como está no ar desde a coleta de 2026-12-27T01:00:00Z") == 6
    antes, resumo = json.loads(primeira[RESUMO]), json.loads(e.da_base()[RESUMO])
    assert {n: e.da_base()[n] for n in (OBITOS, NASCIDOS)} == {n: primeira[n] for n in (OBITOS, NASCIDOS)} and resumo["anos"] == antes["anos"]
    assert resumo["versoes"]["no_ar"] == {"sim_sinasc_json_sha256": rede.sha256(primeira[RESUMO])} and resumo["coletado_em"] == "2027-01-03T01:00:00Z"
    assert blocos(e.pagina()) == blocos(da_primeira)


@precisa_dos_motores
def test_ano_novo_entra_na_segunda_execucao_e_a_pagina_diz_a_data_de_cada_um(execucoes, tmp_path, monkeypatch):
    usar(ate(2023), tmp_path, monkeypatch)
    execucoes(ftp=fonte.Ftp(definitivos=(2022, 2023), preliminares=(2024, 2025)))
    usar(fonte.REGRAS, tmp_path, monkeypatch)
    execucoes.agora = UMA_SEMANA_DEPOIS
    e = execucoes(**regravada(10, (2022, 2023)))
    assert (e.codigo, e.erros) == (0, []) and "Arquivos baixados em 26/12/2026 (de 2022 a 2023); em 02/01/2027 (de 2024)." in e.pagina()
    entrou, execucoes.agora = e.da_base(), UMA_SEMANA_DEPOIS + timedelta(days=7)
    e = execucoes(**regravada(1))
    assert {n: e.da_base()[n] for n in (OBITOS, NASCIDOS)} == {n: entrou[n] for n in (OBITOS, NASCIDOS)}
    assert "Arquivos baixados em 26/12/2026 (de 2022 a 2023); em 02/01/2027 (de 2024)." in e.pagina()


@precisa_dos_motores
def test_fonte_fora_do_ar_na_primeira_execucao_depois_de_27_12_mantem_a_base(execucoes):
    """A versão que está no ar nesse dia não tem a data nem as regras de cada ano. Ela continua servindo para a página, e as execuções
    seguintes copiam os anos dela com a data que ela tem no topo."""
    with execucoes.mp.context() as m:
        m.setattr(sim_sinasc, "gravar", lambda tabelas, resumo, *resto: GRAVAR(tabelas, como_em_27_12(resumo), *resto))
        hoje = execucoes().da_base()
    velho = json.loads(hoje[RESUMO])
    assert set(velho["anos"]["obitos"]["2023"]) & {"coletado_em", "calculo", "versoes"} == {"versoes"}
    execucoes.agora = UMA_SEMANA_DEPOIS
    e = execucoes(Origem(fora_do_ar), coleta=SEMANA_SEGUINTE)
    assert (e.registro[BASE]["situacao"], e.da_base(), e.codigo) == ("mantida", hoje, 1)
    assert len(blocos(e.pagina())) == 2 and "Arquivos baixados em 26/12/2026 (de 2022 a 2024)." in e.pagina()
    # O DATASUS volta, com os anos regravados.
    for _ in range(2):
        e = execucoes(**regravada(3))
        assert (e.registro[BASE]["situacao"], e.codigo) == ("publicada", 0) and "Arquivos baixados em 26/12/2026 (de 2022 a 2024)." in e.pagina()
        assert {n: e.da_base()[n] for n in (OBITOS, NASCIDOS)} == {n: hoje[n] for n in (OBITOS, NASCIDOS)}
        assert {(i["coletado_em"], i["calculo"]["regras_sha256"]) for anos in json.loads(e.da_base()[RESUMO])["anos"].values() for i in anos.values()} == {
            (velho["coletado_em"], velho["versoes"]["calculo"]["regras_sha256"])}


@precisa_dos_motores
def test_nenhum_registro_fica_no_disco_no_log_nem_no_manifesto(execucoes):
    ruim = registros("nascidos_vivos", 2025, 7)
    ruim[0]["DTNASC"] = PESSOAIS[1]
    for origem in (None, Origem(linhas={("nascidos_vivos", 2025): ruim})):
        e = execucoes(origem)
        assert not [n for n in arquivos(e.pasta) if re.search(r"\.(zip|dbc|dbf|csv|part)$|cache", n)]
        juntos = e.log.encode() + b"".join(arquivos(e.pasta).values())
        assert not [p for p in PESSOAIS if p.encode() in juntos]
    assert e.reprovadas()[BASE]["motivo"].startswith("SIM e SINASC: SINASC de 2025: DTNASC que não é uma data de 2025 em menos de 5 registro(s)")


# --- Falha da fonte: isolada ------------------------------------------------------------------------------------

DE_2025, DE_2026 = (f"SIM/csv/Mortalidade_Geral_{a}_csv.zip" for a in (2025, 2026))
BOM = fonte.Origem().arquivos[DE_2025][0]


def fora_do_ar(metodo, caminho):
    raise rede.ErroDeRede(f"{sim_sinasc.S3}{caminho} não respondeu após 3 tentativas (HTTP 503)")


def cai_no_download(metodo, caminho):
    if (metodo, caminho) == ("GET", DE_2025):
        fora_do_ar(metodo, caminho)


def recusa_o_download(metodo, caminho):
    return resposta(b"<Error><Code>AccessDenied</Code></Error>", status=403) if metodo == "GET" else None


def ano_novo(metodo, caminho):
    return resposta(b"") if (metodo, caminho) == ("HEAD", DE_2026) else None


com_corpo = lambda corpo, data=fonte.DATA_S3: Origem(trocar={DE_2025: (corpo, data)})
SEM_COLUNA = zipar(fonte.em_csv(registros("obitos", 2025, 7), fonte.COLUNAS["obitos"]).replace(b"CODMUNRES", b"CODMUNRESI"), "Mortalidade_Geral_2025.csv")
# (origem, FTP, erro, etapa, motivo)
NA_CONSULTA = [
    (lambda: Origem(fora_do_ar), None, "ErroDeRede", "consulta ao DATASUS", f"{sim_sinasc.S3}{DE_2026} não respondeu"),
    (lambda: Origem(ano_novo), None, "ErroDeContrato", "consulta ao DATASUS", "SIM e SINASC: a origem já tem o arquivo de 2026"),
    (None, FtpForaDoAr, "ErroDeRede", "consulta ao DATASUS", "ftp://ftp.datasus.gov.br/dissemin"),
    (None, lambda: fonte.Ftp(definitivos=(2022, 2023, 2024, 2025), preliminares=()), "ErroDeContrato", "consulta ao DATASUS", r"SIM e SINASC, obitos: \[2025\] já é definitivo"),
    (None, lambda: fonte.Ftp(definitivos=(2022, 2023)), "ErroDeContrato", "consulta ao DATASUS", r"SIM e SINASC, obitos: \[2024\] fechado"),
]
NA_COLETA = [
    (lambda: Origem(cai_no_download), None, "ErroDeRede", "coleta", f"{sim_sinasc.S3}{DE_2025} não respondeu"),
    (lambda: Origem(recusa_o_download), None, "ErroDeContrato", "coleta", "SIM e SINASC: HTTP 403 em"),
    (lambda: com_corpo(b"<html>manutencao</html>"), None, "ErroDeContrato", "coleta", r"SIM e SINASC: SIM de 2025: o arquivo da origem não abre \(BadZipFile"),
    (lambda: com_corpo(BOM[:-30]), None, "ErroDeContrato", "coleta", r"SIM e SINASC: SIM de 2025: o arquivo da origem não abre \(BadZipFile"),
    (lambda: com_corpo(BOM[40:]), None, "ErroDeContrato", "coleta", r"SIM e SINASC: SIM de 2025: o arquivo da origem não abre \(ValueError"),
    (lambda: com_corpo(cifrar(BOM)), None, "ErroDeContrato", "coleta", r"SIM e SINASC: SIM de 2025: o arquivo da origem não abre \(RuntimeError"),
    # O contrato reprova dentro do mesmo try que apanha ValueError, e ErroDeContrato é um: a mensagem precisa ser a dele.
    (lambda: com_corpo(SEM_COLUNA), None, "ErroDeContrato", "coleta", "SIM e SINASC: SIM de 2025: o .csv não tem, ou tem mais de uma vez, .'CODMUNRES'"),
    (lambda: com_corpo(BOM, None), None, "ErroDeContrato", "coleta", "SIM e SINASC: .*sem cabeçalho Last-Modified válido"),
]
# As que só um ano fechado que ainda não está no ar pode ter.
NO_ANO_QUE_ENTRA = [
    (None, FtpQueCai, "ErroDeRede", "ftp://ftp.datasus.gov.br/dissemin/publicos/SIM/CID10/DORES/DOBR2024.dbc não respondeu"),
    (None, lambda: fonte.Ftp(corpo=b"<html>"), "ErroDeContrato", "SIM e SINASC: SIM de 2024: o .dbc não abre"),
    (None, lambda: fonte.Ftp(modificado="ontem"), "ErroDeContrato", "SIM e SINASC: ftp://.*sem data de modificação válida"),
    (lambda: Origem(linhas={("obitos", 2023): registros("obitos", 2023, meses=11)}), None, "ErroDeContrato", "SIM e SINASC: SIM de 2023: ano fechado com 11 meses"),
    (lambda: Origem(linhas={("obitos", 2023): registros("obitos", 2023)[:-1]}), None, "ErroDeContrato", "SIM e SINASC: SIM de 2023: .*A origem trocou o arquivo"),
]


@pytest.mark.parametrize("origem, ftp, erro, etapa, motivo", NA_CONSULTA)
def test_falha_na_consulta_pula_o_resto_e_na_primeira_publicacao_o_site_sai_sem_ela(origem, ftp, erro, etapa, motivo, execucoes, tmp_path):
    e = execucoes(origem and origem(), ftp and ftp())
    assert e.rodaram == [*ATE_A_CONSULTA, *FIM[1:]] and e.saidas["sim-sinasc-consulta"] == {"segue": "false"}
    assert (e.reprovadas()[BASE]["erro"], e.reprovadas()[BASE]["etapa"]) == (erro, etapa) and re.match(motivo, e.reprovadas()[BASE]["motivo"])
    # O site é, byte a byte, o que sairia sem a base, e nada é pedido ao que está no ar.
    site.construir(coleta_com_serie()[0], catalogo.carregar(), tmp_path / "sem", execucao="1")
    assert e.site == arquivos(tmp_path / "sem") and e.site_no_ar.pedidos == [] and sem_ela(e)
    assert (e.registro[BASE]["situacao"], e.registro[BASE]["ultima_publicada"], e.registro["ibge_pop_ano"]["situacao"]) == ("fora", None, "publicada")
    assert e.codigo == 1 and len(e.erros) == 1 and "o site saiu sem ela, porque o manifesto da última publicação não tem versão" in e.erros[0]


@pytest.mark.parametrize("origem, ftp, erro, motivo", NO_ANO_QUE_ENTRA)
@precisa_dos_motores
def test_ano_que_entra_e_reprova_tambem_e_isolado(origem, ftp, erro, motivo, execucoes):
    e = execucoes(origem and origem(), ftp and ftp())
    assert e.rodaram == LIGADO and not (e.pasta / "build" / "sim_sinasc").exists() and sem_ela(e)
    assert (e.reprovadas()[BASE]["erro"], e.reprovadas()[BASE]["etapa"]) == (erro, "coleta") and re.match(motivo, e.reprovadas()[BASE]["motivo"])
    assert (e.registro[BASE]["situacao"], e.registro["ibge_pop_ano"]["situacao"], e.codigo) == ("fora", "publicada", 1)


@pytest.mark.parametrize("origem, ftp, erro, etapa, motivo", [*NA_CONSULTA[:1], *NA_CONSULTA[3:4], *NA_COLETA])
@precisa_dos_motores
def test_falha_da_fonte_mantem_a_versao_que_esta_no_ar(origem, ftp, erro, etapa, motivo, execucoes):
    antes = execucoes()
    site_antes, registro_antes = antes.site, antes.registro[BASE]
    e = execucoes(origem and origem(), ftp and ftp(), coleta=SEMANA_SEGUINTE)
    assert e.rodaram == ([*ATE_A_CONSULTA, *FIM[1:]] if etapa != "coleta" else LIGADO) and not (e.pasta / "build" / "sim_sinasc").exists()
    assert (e.reprovadas()[BASE]["erro"], e.reprovadas()[BASE]["etapa"]) == (erro, etapa) and re.match(motivo, e.reprovadas()[BASE]["motivo"])
    assert f"::warning title=Base reprovada: {BASE}::" in e.log
    # Os três arquivos vêm do site, conferidos com o manifesto, e vão para o novo iguais byte a byte. As páginas saem deles.
    assert e.pedidos_ao_site("manter") == OS_TRES and e.da_base() == {n: site_antes[n] for n in OS_TRES}
    assert blocos(e.pagina()) == blocos(site_antes[SANTOS].decode("utf-8")) and len(blocos(e.pagina())) == 2
    assert json.loads(e.site["versao.json"])["sim_sinasc"] == "mantidos como estavam no site, com os arquivos em dados/sim_sinasc"
    item = e.registro[BASE]
    assert (item["situacao"], item["arquivos"], item["execucao"]) == ("mantida", registro_antes["arquivos"], "1") and set(SERIE) <= set(e.site)
    assert e.codigo == 1 and e.erros == [f"::error::Óbitos e nascidos vivos ({BASE}) reprovou na {etapa}, e o resto do site foi publicado; o site saiu com a versão anterior dela, "
                                         f"coletada em 07/11/2026, igual byte a byte à registrada no manifesto. Motivo: {item['reprovada']['motivo']}"]


@precisa_dos_motores
def test_a_volta_depois_da_falha_copia_os_anos_da_versao_que_ficou(execucoes):
    primeira = execucoes().da_base()
    for _ in range(2):
        assert execucoes(Origem(fora_do_ar)).registro[BASE]["execucao"] == "1" and execucoes.codigo == 1
    e = execucoes(**regravada(1))
    assert (e.codigo, e.registro[BASE]["situacao"], e.registro[BASE]["execucao"], e.reprovadas()) == (0, "publicada", "4", {})
    assert json.loads(e.da_base()[RESUMO])["versoes"]["no_ar"] == {"sim_sinasc_json_sha256": rede.sha256(primeira[RESUMO])}
    assert e.da_base()[OBITOS] == primeira[OBITOS] and e.da_base()[NASCIDOS] == primeira[NASCIDOS]


@pytest.mark.parametrize("trocas, porque", [
    ({OBITOS: resposta(b"outro")}, "a cópia de dados/sim_sinasc/obitos.parquet no site não confere com o manifesto"),
    ({RESUMO: rede.ErroDeRede("timeout")}, r"o site não respondeu para dados/sim_sinasc/sim_sinasc.json \(timeout\)")])
@precisa_dos_motores
def test_copia_que_nao_confere_tira_a_base_e_ela_nao_volta_como_primeira(trocas, porque, execucoes, tmp_path, monkeypatch):
    execucoes()
    e = execucoes(Origem(fora_do_ar), trocas=trocas)
    assert e.registro[BASE]["situacao"] == "fora" and re.search(porque, e.registro[BASE]["porque"]) and sem_ela(e) and set(SERIE) <= set(e.site) and e.codigo == 1
    assert set(arquivos(e.pasta / "build" / "mantidos")) == {"mantidas.json"}
    # Mais uma semana sem o DATASUS: ela segue fora, e o manifesto não esquece a versão que saiu.
    e = execucoes(Origem(fora_do_ar))
    assert (e.registro[BASE]["situacao"], e.registro[BASE]["ultima_publicada"]["execucao"]) == ("fora", "1") and sem_ela(e)
    # Os anos congelados só existem nos arquivos dela: o job para, com o DATASUS respondendo.
    antes = execucoes.no_ar_dir
    with pytest.raises(Parou, match="respondeu 404, mas publicado.json registra uma versão do SIM e do SINASC que já foi ao ar"):
        execucoes()
    execucoes.parou_sem_site(antes)
    # Desligar deixa o resto do site sair e não apaga a lembrança: ligada de novo, continua parando.
    usar(fonte.REGRAS, tmp_path, monkeypatch, ligado=False)
    e = execucoes(proibido)
    assert (e.codigo, e.registro[BASE]["situacao"], e.registro[BASE]["ultima_publicada"]["execucao"]) == (0, "fora", "1")
    usar(fonte.REGRAS, tmp_path, monkeypatch)
    with pytest.raises(Parou, match="Não é a primeira publicação"):
        execucoes()


@precisa_dos_motores
def test_versao_que_o_catalogo_de_hoje_nao_descreve_sai_do_site_sem_parar_o_resto(execucoes, tmp_path, monkeypatch):
    execucoes()
    regras = copy.deepcopy(fonte.REGRAS)
    regras["ressalvas"].append("Outra.")
    usar(regras, tmp_path, monkeypatch)
    e = execucoes(Origem(fora_do_ar))
    assert e.registro[BASE]["situacao"] == "fora" and "não serve para a página de hoje" in e.registro[BASE]["porque"] and "ressalvas diverge" in e.registro[BASE]["porque"]
    assert sem_ela(e) and e.registro["ibge_pop_ano"]["situacao"] == "publicada"


@precisa_dos_motores
def test_manifesto_com_outra_lista_ou_copia_que_muda_depois_de_conferida(execucoes, tmp_path):
    execucoes()
    e = execucoes(Origem(fora_do_ar))
    base, mantidos, cat = coleta_com_serie()[0], e.pasta / "build" / "mantidos", catalogo.carregar()
    reprovadas = isoladas.ler_reprovadas(e.pasta / "build" / "coleta", cat)
    # Um arquivo mantido mudou entre a conferência e o build.
    (mantidos / OBITOS).write_bytes(b"x")
    with pytest.raises(isoladas.ErroDeIsolamento, match="dados/sim_sinasc/obitos.parquet mudou entre a conferência com o manifesto e o build"):
        site.construir(base, cat, tmp_path / "s1", reprovadas=reprovadas, mantidos=mantidos, sim_sinasc=tmp_path / "nao-existe")
    assert not (tmp_path / "s1").exists()
    # Não reprovou, e o build não recebeu --sim-sinasc: a base não some em silêncio.
    isoladas.registrar(tmp_path, "coleta", {}, "agora")
    isoladas.manter(tmp_path, cat, tmp_path / "nao-existe.json", tmp_path / "limpos", pedir=proibido)
    with pytest.raises(isoladas.ErroDeIsolamento, match=f"{BASE} não reprovou, e o build não gravou os arquivos dela"):
        site.construir(base, cat, tmp_path / "s2", mantidos=tmp_path / "limpos")
    # Um caminho a mais no manifesto tira a base sem nenhum pedido.
    registro = ler(execucoes.manifesto_dir / "publicado.json")
    registro["bases"][BASE]["arquivos"][PASTA + "../x"] = {"sha256": "0" * 64, "bytes": 1}
    (execucoes.manifesto_dir / "publicado.json").write_text(json.dumps(registro), encoding="utf-8")
    e = execucoes(Origem(fora_do_ar))
    assert e.registro[BASE]["situacao"] == "fora" and "não são os que ela põe no site hoje" in e.registro[BASE]["porque"] and e.site_no_ar.pedidos == []


# --- Privacidade e versão no ar: nunca isoladas -----------------------------------------------------------------


def _levantar(erro, *a, **o):
    raise erro


@precisa_dos_motores
def test_falha_depois_da_origem_para_o_job_qualquer_que_seja_o_erro(execucoes, tmp_path, monkeypatch):
    """A fronteira é o lugar, e não o tipo: ErroDeVersoes é um ErroDeContrato, e mesmo um ErroDeRede levantado dali em diante não se isola."""
    from pipeline import sim_sinasc_versoes as versoes
    assert issubclass(versoes.ErroDeVersoes, ErroDeContrato) and issubclass(versoes.ErroDeVersoes, isoladas.FALHAS_DE_FONTE)
    assert not issubclass(sim_sinasc.ErroDeDeducao, isoladas.FALHAS_DE_FONTE) and not issubclass(sim_sinasc_no_ar.ErroNoAr, isoladas.FALHAS_DE_FONTE)
    # 2024 entra na segunda execução, e passa pela supressão com a versão no ar ao lado.
    usar(ate(2023), tmp_path, monkeypatch)
    execucoes(ftp=fonte.Ftp(definitivos=(2022, 2023), preliminares=(2024, 2025)))
    usar(fonte.REGRAS, tmp_path, monkeypatch)
    antes = execucoes.no_ar_dir
    pontos = [(sim_sinasc, "suprimir"), (versoes, "ler_no_ar"), (sim_sinasc, "atacar"), (sim_sinasc, "tabela_final"), (sim_sinasc, "gravar")]
    erros = [sim_sinasc.ErroDeDeducao("deduziu"), versoes.ErroDeVersoes("já revela"), ErroDeContrato("do contrato"), rede.ErroDeRede("da rede")]
    for i, (modulo, nome) in enumerate(pontos):
        erro = erros[i % len(erros)]
        with execucoes.mp.context() as m:
            m.setattr(modulo, nome, functools.partial(_levantar, erro))
            with pytest.raises(Parou, match=f"{COLETA}(?s:.*){type(erro).__name__}::{erro}"):
                execucoes()
        execucoes.parou_sem_site(antes)
    # Erro de programação também sobe, sem virar reprovação.
    with execucoes.mp.context() as m:
        m.setattr(sim_sinasc, "atacar", functools.partial(_levantar, KeyError("chave")))
        with pytest.raises(KeyError):
            execucoes()
    execucoes.parou_sem_site(antes)


@precisa_dos_motores
def test_supressao_da_primeira_publicacao_e_motor_que_falta_tambem_param(execucoes):
    antes = execucoes.no_ar_dir
    with execucoes.mp.context() as m:
        m.setattr(sim_sinasc, "suprimir", functools.partial(_levantar, sim_sinasc.ErroDeDeducao("não chegou a zero")))
        with pytest.raises(Parou, match="ErroDeDeducao::não chegou a zero"):
            execucoes()
    execucoes.parou_sem_site(antes)
    with execucoes.mp.context() as m:
        m.setitem(sys.modules, "scipy.optimize", None)
        with pytest.raises(Parou, match="ErroDeDeducao::SIM e SINASC: falta scipy.optimize"):
            execucoes()
    execucoes.parou_sem_site(antes)


@precisa_dos_motores
def test_revisao_aceita_no_catalogo_para_o_job_e_o_site_anterior_fica(execucoes, tmp_path, monkeypatch):
    """O DATASUS reviu 2023. Com o número de sempre no catálogo, a revisão nem é vista. Se alguém o troca, o job para, com o DATASUS
    respondendo ou não: tirar a base do site por isso deixaria os anos congelados sem de onde sair."""
    primeira, contagem = execucoes().da_base(), fonte.quantos("obitos", 2023)
    revista = lambda: Origem(linhas={("obitos", 2023): registros("obitos", 2023, contagem=contagem | {SAO_PAULO: contagem[SAO_PAULO] + 2})})
    e = execucoes(revista())
    assert (e.codigo, e.reprovadas(), e.da_base()[OBITOS]) == (0, {}, primeira[OBITOS])
    antes = execucoes.no_ar_dir
    usar(fonte.regras_de_teste(revista()), tmp_path, monkeypatch)
    with pytest.raises(Parou, match=f"{COLETA}(?s:.*)ErroDeRegras::catalogo/sim_sinasc.yaml, obitos: 2023 está no ar com .*volte o número do catálogo"):
        execucoes(revista())
    execucoes.parou_sem_site(antes)
    # 2024 de volta a preliminar reprova já na consulta ao DATASUS, que o dá como definitivo.
    for regras, origem, mensagem in ((fonte.regras_de_teste(revista()), Origem(fora_do_ar), "2023 está no ar com .*volte o número do catálogo"),
                                     (ate(2023), None, "2024 está no ar e saiu de fechados.*devolva o ano a fechados")):
        usar(regras, tmp_path, monkeypatch)
        with pytest.raises(sim_sinasc.ErroDeRegras, match=mensagem):
            execucoes(origem)
        assert not (execucoes.pasta / "build" / "site").exists() and execucoes.no_ar_dir == antes
    # Com o catálogo de volta ao que era, a execução seguinte sai como antes.
    usar(fonte.REGRAS, tmp_path, monkeypatch)
    e = execucoes(revista())
    assert (e.codigo, e.registro[BASE]["situacao"], e.da_base()[OBITOS]) == (0, "publicada", primeira[OBITOS])


@precisa_dos_motores
def test_versao_no_ar_que_nao_se_consegue_consultar_ou_conferir_para_antes_de_coletar(execucoes):
    execucoes()
    antes = execucoes.no_ar_dir
    for trocas, mensagem in (({RESUMO: rede.ErroDeRede("timeout")}, "Não consegui consultar"), ({OBITOS: resposta(b"", status=502)}, "HTTP 502"),
                             ({NASCIDOS: resposta(b"outro")}, "nascidos_vivos.parquet: tem 5 bytes")):
        origem = Origem()
        with pytest.raises(Parou, match=f"versão no ar .dados/sim_sinasc no site.: .*{mensagem}"):
            execucoes(origem, trocas=trocas)
        execucoes.parou_sem_site(antes)
        assert origem.baixados() == [] and not (execucoes.pasta / "build" / "sim-sinasc-no-ar").exists()


def test_so_a_leitura_da_origem_passa_pelo_isolamento():
    """No código: `tentar` só em _da_fonte, que só recebe a leitura da origem e a consulta dos anos, e nenhuma das duas chama a supressão."""
    arvore = ast.parse((RAIZ / "pipeline" / "sim_sinasc.py").read_text(encoding="utf-8"))
    funcoes = {no.name: no for no in arvore.body if isinstance(no, ast.FunctionDef)}
    nomes = lambda no: {n.id for n in ast.walk(no) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(no) if isinstance(n, ast.Attribute)}
    assert [f for f, no in funcoes.items() if "tentar" in nomes(no)] == ["_da_fonte"]
    chamadas = [n for n in ast.walk(arvore) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_da_fonte"]
    recebidas = {n.func.id for c in chamadas for n in ast.walk(c.args[2]) if isinstance(n, ast.Call) and n.func.id in funcoes}
    assert len(chamadas) == 2 and recebidas == {"ler_da_origem", "conferir_anos"}
    alcancadas, fila = set(), ["ler_da_origem", "conferir_anos"]
    while fila:
        if (nome := fila.pop()) not in alcancadas:
            alcancadas.add(nome)
            fila += nomes(funcoes[nome]) & set(funcoes)
    assert {"conferir_congelados", "ler_zip", "ler_dbc", "conferir_ano", "do_s3", "do_ftp"} <= alcancadas
    assert not alcancadas & {"suprimir", "atacar", "publicado", "montar_vista", "gravar", "tabela_final", "exigir_motores", "correspondencia", "coletar"}
    assert not {"versoes", "sim_sinasc_versoes", "sim_sinasc_no_ar"} & set().union(*(nomes(funcoes[f]) for f in alcancadas))
    for modulo in ("sim_sinasc_versoes", "sim_sinasc_no_ar", "site_sim_sinasc"):
        assert not re.search(r"isoladas\.(tentar|registrar)", (RAIZ / "pipeline" / f"{modulo}.py").read_text(encoding="utf-8")), modulo


@precisa_dos_motores
def test_dbc_que_derruba_o_descompressor_e_falha_da_fonte():
    """Com o descompressor de verdade, que entra em pânico com alguns cabeçalhos. O pânico não é Exception, e pararia o Publicar."""
    import datasus_dbc
    origem = REGRAS["tabelas"]["obitos"]["origem"]
    with pytest.raises(BaseException) as erro:
        datasus_dbc.decompress_bytes(bytes(12))
    assert not isinstance(erro.value, Exception)
    for corpo in (bytes(12), b"\x03" + bytes(500), b"", b"<html>manutencao</html>"):
        with pytest.raises(ErroDeContrato, match="SIM de 2024: o .dbc não abre"):
            sim_sinasc.ler_dbc(corpo, "DOBR2024.dbc", origem, "SIM de 2024")


def test_interrupcao_no_descompressor_nao_vira_falha_da_fonte(monkeypatch):
    datasus_dbc = pytest.importorskip("datasus_dbc")
    pytest.importorskip("pandas")
    for erro in (KeyboardInterrupt(), MemoryError()):
        monkeypatch.setattr(datasus_dbc, "decompress_bytes", functools.partial(_levantar, erro))
        with pytest.raises(type(erro)):
            sim_sinasc.ler_dbc(b"x", "x.dbc", REGRAS["tabelas"]["obitos"]["origem"], "x")


# --- publicar.yml ---------------------------------------------------------------------------------------------

DECIDE = 'python -m pipeline.sim_sinasc_no_ar publicacao >> "$GITHUB_OUTPUT"'
SEGUE = "steps.sim-sinasc-consulta.outputs.segue == 'true'"


@pytest.fixture(scope="module")
def passos():
    return passos_do("construir")


def test_passos_na_ordem_com_a_condicao_e_sem_engolir_falha(passos):
    juntar = lambda p: " ".join(p["run"].split())
    nomes = [p.get("name") for p in passos]
    decide = nomes.index(FIM[0])
    assert passos[decide] == {"name": FIM[0], "id": "sim-sinasc", "run": DECIDE}
    # Logo depois da educação, que pode ter instalado as mesmas dependências, e logo antes de quem mantém as bases reprovadas.
    assert nomes[decide - 1] == "Educação: tabelas, com a versão no ar" and nomes[decide + 1:decide + 5] == [CONSULTA, NO_AR, DEPENDENCIAS, COLETA] and nomes[decide + 5:decide + 7] == FIM[1:]
    consulta, no_site, dependencias, coleta_ = da_base = passos[decide + 1:decide + 5]
    assert [p["if"] for p in da_base] == ["steps.sim-sinasc.outputs.publicar == 'true'", SEGUE,
                                          f"{SEGUE} && steps.sih.outputs.publicar != 'true' && steps.inep-coleta.outputs.segue != 'true'", SEGUE]
    assert consulta["id"] == "sim-sinasc-consulta" and consulta["run"].splitlines() == [
        "python -m pipeline.sim_sinasc consultar --isolar build/coleta", 'python -m pipeline.sim_sinasc_no_ar segue --coleta build/coleta >> "$GITHUB_OUTPUT"']
    assert juntar(no_site) == "python -m pipeline.sim_sinasc_no_ar consultar --destino build/sim-sinasc-no-ar --manifesto manifesto/publicado.json"
    assert dependencias["run"] == "pip install -r requirements-sih.txt"
    assert juntar(coleta_) == ("python -m pipeline.sim_sinasc coletar --municipios build/coleta/ibge.json --saida build/sim_sinasc --no-ar build/sim-sinasc-no-ar "
                               "--isolar build/coleta")
    assert not [p for p in da_base if "continue-on-error" in p or "uses" in p]
    # Fora deles e do site, nenhum outro passo, em job nenhum, fala da base.
    for job in ("construir", "publicar", "conferir"):
        for passo in passos_do(job):
            if re.search("sinasc", json.dumps(passo), re.I):
                assert passo in da_base or passo == passos[decide] or passo["name"] == "Site", passo


@pytest.mark.parametrize("sih, educacao, instala", [("", "", True), ("false", "false", True), ("true", "", False), ("", "true", False), ("true", "true", False)])
def test_dependencias_so_uma_vez_e_nunca_com_ela_desligada(sih, educacao, instala, passos):
    vale = Publicar._vale
    (passo,) = [p for p in passos if p.get("name") == DEPENDENCIAS]
    saidas = {"sih": {"publicar": sih}, "inep-coleta": {"segue": educacao}}
    assert vale(types.SimpleNamespace(saidas=saidas | {"sim-sinasc-consulta": {"segue": "true"}}), passo["if"]) is instala
    # Desligada, ou com a consulta reprovada: a saída de um passo pulado é vazia.
    assert not vale(types.SimpleNamespace(saidas=saidas), passo["if"])
    assert not vale(types.SimpleNamespace(saidas=saidas | {"sim-sinasc-consulta": {"segue": "false"}}), passo["if"])


def test_o_site_a_recebe_pela_variavel_e_so_com_a_decisao(passos):
    passo = passos[-1 - next(i for i, p in enumerate(reversed(passos)) if p.get("name") == "Site")]
    assert passo["env"]["PUBLICAR_SIM_SINASC"] == "${{ steps.sim-sinasc.outputs.publicar }}" and "${{" not in passo["run"] and "if" not in passo
    linhas = passo["run"].splitlines()
    assert linhas[8:10] == ["sim_sinasc=()", 'if [ "$PUBLICAR_SIM_SINASC" = "true" ]; then sim_sinasc=(--sim-sinasc build/sim_sinasc); fi']
    (comando,) = [l for l in linhas if l.startswith("python -m pipeline construir ")]
    assert ' "${sim_sinasc[@]}"' in comando and passo["run"].count("--sim-sinasc") == 1


def test_nenhum_registro_pode_ir_para_cache_artefato_ou_release():
    """Cada arquivo da origem tem um registro por pessoa. O único cache de dados do Actions é o do INEP."""
    texto = (RAIZ / ".github" / "workflows" / "publicar.yml").read_text(encoding="utf-8")
    caches = [p for p in passos_do("construir") if "actions/cache" in p.get("uses", "")]
    assert [p["with"]["path"] for p in caches] == ["~/inep-cache"] * 2 and all("inep" in p["with"]["key"] for p in caches)
    assert not [l for l in texto.splitlines() if "pipeline.sim_sinasc " in l and "--cache" in l]
    for workflow in (RAIZ / ".github" / "workflows").glob("*.yml"):
        for job in yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"].values():
            for passo in job["steps"]:
                if "actions/cache" in passo.get("uses", "") or "gh release" in passo.get("run", ""):
                    assert "sinasc" not in json.dumps(passo).lower(), workflow.name
                # A medição sobe só o alcance e o sim_sinasc.json, e tem o próprio teste (test_sim_sinasc.py).
                if "upload-artifact" in passo.get("uses", "") and workflow.name != "sim-sinasc-medicao.yml":
                    assert "sinasc" not in json.dumps(passo).lower(), workflow.name
