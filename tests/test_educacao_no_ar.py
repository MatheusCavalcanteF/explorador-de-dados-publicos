"""Publicação da educação (pipeline/educacao_no_ar.py): a chave do catálogo, a versão no ar, `construir --educacao` e os
passos do Publicar. Sem rede: o site no ar é uma pasta.

Não precisa de requirements-sih.txt, a não ser na volta completa, que constrói as tabelas de verdade.
"""
import ast
import copy
import functools
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml
from conftest import catalogo_com_chave, resposta
from test_site import coleta
from test_site_educacao import educacao_sintetica

from pipeline import __main__ as cli
from pipeline import catalogo, educacao_no_ar, projeto, rede, site, site_educacao

# Cada teste liga só a base de que precisa: todas partem desligadas, qualquer que seja a chave no repositório.
pytestmark = pytest.mark.usefixtures("desligadas")

RAIZ = Path(__file__).resolve().parent.parent
REGRAS = educacao_no_ar.carregar_regras()
AGORA = datetime(2026, 12, 24, 12, 30, tzinfo=timezone.utc)
RESUMO = "dados/educacao/educacao.json"
REDE_2024 = "ano=2024/censo_mun_rede.parquet"


def arquivos(pasta):
    return {p.relative_to(pasta).as_posix(): p.read_bytes() for p in sorted(pasta.rglob("*")) if p.is_file()}


def no_ar(pasta, raiz=200, trocas=None):
    """O site no ar em `pasta`, como rede.pedir. `trocas` põe outra resposta, ou um erro, no lugar de um caminho."""
    def pedir(url, **opcoes):
        pedir.pedidos.append((url, opcoes))
        assert url.startswith(projeto.SITE), url
        caminho = url.removeprefix(projeto.SITE).split("?")[0]
        item = (trocas or {}).get(caminho)
        if isinstance(item, Exception):
            raise item
        if item is not None:
            return item
        if not caminho:
            return resposta(b"<html></html>", status=raiz)
        arquivo = pasta / caminho
        return resposta(arquivo.read_bytes()) if arquivo.is_file() else resposta(b"Not Found", status=404)
    pedir.pedidos = []
    return pedir


def editar(pasta, mudar):
    """Altera o educacao.json publicado em `pasta`."""
    caminho = pasta / RESUMO
    resumo = json.loads(caminho.read_text(encoding="utf-8"))
    mudar(resumo)
    caminho.write_text(json.dumps(resumo), encoding="utf-8")


@pytest.fixture
def publicado(tmp_path):
    """Um site com a educação de 2024 e 2025 no ar."""
    pasta = tmp_path / "no-site"
    educacao_sintetica(pasta / "dados" / "educacao", anos=(2024, 2025))
    return pasta


@pytest.fixture
def ligada(tmp_path, monkeypatch):
    """O catálogo da educação com publicacao.site: true, só para o teste."""
    monkeypatch.setattr(educacao_no_ar, "CATALOGO", catalogo_com_chave("educacao.yaml", True, tmp_path))


# --- Regras ---------------------------------------------------------------------------------------------------


def test_o_catalogo_manda_publicar_a_educacao():
    assert REGRAS["publicacao"] == {"site": True} and REGRAS["superficie"] == {"pasta": "dados/educacao"}
    assert educacao_no_ar.publicar_no_site(REGRAS) is True
    # A educação continua fora do catálogo do site.
    assert not [b for b in catalogo.carregar()["bases"] if b.startswith("inep")]


def test_catalogo_desligado_nao_manda_publicar(capsys):
    assert educacao_no_ar.publicar_no_site(educacao_no_ar.carregar_regras()) is False
    assert educacao_no_ar.main(["publicacao"]) == 0
    assert capsys.readouterr().out == "publicar=false\n"


def test_catalogo_ligado_manda_publicar(ligada, capsys):
    assert educacao_no_ar.main(["publicacao"]) == 0
    assert capsys.readouterr().out == "publicar=true\n"


@pytest.mark.parametrize("mudar, mensagem", [
    (lambda r: r.pop("publicacao"), "publicacao só aceita site"),
    (lambda r: r.update(publicacao=True), "publicacao só aceita site"),
    (lambda r: r["publicacao"].update(site="true"), "publicacao só aceita site"),
    (lambda r: r["publicacao"].update(site=1), "publicacao só aceita site"),
    (lambda r: r["publicacao"].update(releases=False), "publicacao só aceita site"),
    (lambda r: r.pop("superficie"), "superficie só aceita pasta"),
    (lambda r: r["superficie"].update(pasta="dados/../.."), "superficie só aceita pasta"),
    (lambda r: r["superficie"].update(pasta="/dados/educacao"), "superficie só aceita pasta"),
    (lambda r: r["superficie"].update(pasta="dados/educacao/"), "superficie só aceita pasta"),
    (lambda r: r["superficie"].update(arquivo="x"), "superficie só aceita pasta"),
])
def test_regra_de_publicacao_mal_escrita_para_e_nao_vira_false(mudar, mensagem, tmp_path, monkeypatch, capsys):
    regras = copy.deepcopy(REGRAS)
    mudar(regras)
    with pytest.raises(educacao_no_ar.ErroNoAr, match=mensagem):
        educacao_no_ar.publicar_no_site(regras)
    caminho = tmp_path / "educacao.yaml"
    caminho.write_text(yaml.safe_dump(regras, allow_unicode=True), encoding="utf-8")
    monkeypatch.setattr(educacao_no_ar, "CATALOGO", caminho)
    # Nada em stdout, que o workflow grava em $GITHUB_OUTPUT: o erro sai em stderr, e o passo falha.
    assert educacao_no_ar.main(["publicacao"]) == 1
    saida = capsys.readouterr()
    assert saida.out == "" and "::error title=Educação no ar::" in saida.err and mensagem in saida.err


def test_so_precisa_do_que_requirements_txt_instala():
    importados = set()
    for no in ast.walk(ast.parse((RAIZ / "pipeline" / "educacao_no_ar.py").read_text(encoding="utf-8"))):
        if isinstance(no, ast.Import):
            importados |= {a.name.split(".")[0] for a in no.names}
        elif isinstance(no, ast.ImportFrom):
            importados |= {a.name for a in no.names} if no.level else {no.module.split(".")[0]}
    # inep e site_educacao, que usa o pyarrow, só na conferência da cópia mantida; nada de numpy.
    assert importados - set(sys.stdlib_module_names) == {"yaml", "inep", "isoladas", "projeto", "rede", "site_educacao"}


# --- Consulta ao site -----------------------------------------------------------------------------------------


def test_primeira_publicacao_e_404_com_o_site_respondendo(tmp_path):
    destino, pedir = tmp_path / "no-ar", no_ar(tmp_path / "vazio")
    estado = educacao_no_ar.consultar(destino, REGRAS, pedir, agora=AGORA)
    assert estado == {"existe": False, "consultado_em": "2026-12-24T12:30:00Z", "motivo": "primeira publicação"}
    assert json.loads((destino / "estado.json").read_text(encoding="utf-8")) == estado and set(arquivos(destino)) == {"estado.json"}
    assert [url for url, _ in pedir.pedidos] == [f"{projeto.SITE}{c}?consulta=20261224T123000" for c in (RESUMO, "")]
    assert educacao_no_ar.pasta_no_ar(destino) is None


@pytest.mark.parametrize("trocas, raiz, mensagem", [
    # 404 no arquivo e o site também fora: não dá para dizer que a versão não existe.
    ({}, 503, "HTTP 404 em .*educacao.json, e o site respondeu HTTP 503"),
    ({}, 404, "e o site respondeu HTTP 404"),
    ({"": rede.ErroDeRede("a raiz não respondeu")}, 200, "a raiz não respondeu"),
    ({RESUMO: rede.ErroDeRede("sem conexão")}, 200, "sem conexão"),
    ({RESUMO: rede.Resposta(500, {}, b"", 0.1)}, 200, "HTTP 500"),
    ({RESUMO: rede.Resposta(403, {}, b"", 0.1)}, 200, "HTTP 403"),
])
def test_falha_ao_consultar_para_e_nao_parece_primeira_publicacao(trocas, raiz, mensagem, tmp_path, publicado):
    destino = tmp_path / "no-ar"
    educacao_no_ar.consultar(destino, REGRAS, no_ar(publicado))          # uma consulta anterior, que deu certo
    with pytest.raises(educacao_no_ar.ErroNoAr, match=f"Não consegui consultar a versão no ar da educação: .*{mensagem}"):
        educacao_no_ar.consultar(destino, REGRAS, no_ar(tmp_path / "vazio", raiz, trocas))
    # Nem a consulta anterior fica: ela passaria por versão no ar.
    assert sorted(p.name for p in tmp_path.iterdir()) == ["no-site"]
    with pytest.raises(educacao_no_ar.ErroNoAr, match="Rode antes"):
        educacao_no_ar.pasta_no_ar(destino)


def test_versao_no_ar_baixada_e_conferida(tmp_path, publicado):
    destino, pedir = tmp_path / "no-ar", no_ar(publicado)
    estado = educacao_no_ar.consultar(destino, REGRAS, pedir, agora=AGORA)
    no_site, baixados = arquivos(publicado / "dados" / "educacao"), arquivos(destino)
    assert baixados.pop("estado.json") and baixados == no_site and len(no_site) == 6
    assert estado == {"existe": True, "consultado_em": "2026-12-24T12:30:00Z", "anos": [2024, 2025],
                      "arquivos": {n: {"bytes": len(d), "sha256": hashlib.sha256(d).hexdigest()} for n, d in no_site.items()}}
    assert json.loads((destino / "estado.json").read_text(encoding="utf-8")) == estado
    # Todo pedido leva a marca, contra cópia velha do cache do host, e nenhum corpo é alterado antes da conferência.
    assert len(pedir.pedidos) == 6 and all(u.endswith("?consulta=20261224T123000") and o == {"descomprimir": False} for u, o in pedir.pedidos)
    assert educacao_no_ar.pasta_no_ar(destino) == destino
    assert site_educacao.carregar(destino).anos_censo == [2024, 2025]


def registrar_no_manifesto(caminho, site, coletado_em="2026-12-27T06:39:35Z", **mais):
    """O manifesto/publicado.json de quem publicou a educação que está em `site`."""
    publicados = {n: {"sha256": hashlib.sha256(d).hexdigest(), "bytes": len(d)} for n, d in arquivos(site).items() if n.startswith("dados/educacao/")}
    item = {"rotulo": "Educação", "situacao": "publicada", "coletado_em": coletado_em, "execucao": "7", "arquivos": publicados, "reprovada": None} | mais
    caminho.write_text(json.dumps({"bases": {educacao_no_ar.BASE: item}}), encoding="utf-8")
    return caminho


def test_data_da_coleta_vem_do_manifesto(tmp_path, publicado):
    manifesto = registrar_no_manifesto(tmp_path / "publicado.json", publicado)
    estado = educacao_no_ar.consultar(tmp_path / "no-ar", REGRAS, no_ar(publicado), manifesto=manifesto)
    assert estado["coletado_em"] == "2026-12-27T06:39:35Z" and json.loads((tmp_path / "no-ar" / "estado.json").read_text(encoding="utf-8")) == estado


@pytest.mark.parametrize("mudar", [
    lambda r: r["anos"]["2024"].update(coletado_em="2020-01-01T00:00:00Z"),                                 # só o resumo
    lambda r: (r["anos"].pop("2024"), [r["arquivos"].pop(n) for n in list(r["arquivos"]) if "2024" in n]),   # a de antes de 2024 entrar
])
def test_versao_no_site_que_nao_e_a_do_manifesto_para(mudar, tmp_path, publicado):
    """Confere com ela mesma, e não é a que o manifesto registra: a coleta deixou de fora anos que ela pode não ter."""
    manifesto = registrar_no_manifesto(tmp_path / "publicado.json", publicado)
    editar(publicado, mudar)
    with pytest.raises(educacao_no_ar.ErroNoAr, match=r"não é a que publicado.json registra \(execução 7, coleta de 2026-12-27T06:39:35Z\)"):
        educacao_no_ar.consultar(tmp_path / "no-ar", REGRAS, no_ar(publicado), manifesto=manifesto)
    assert not (tmp_path / "no-ar").exists()


def test_anos_publicados_sao_os_que_tem_tabela_no_manifesto(tmp_path, publicado):
    manifesto = registrar_no_manifesto(tmp_path / "publicado.json", publicado)
    assert educacao_no_ar.anos_publicados(manifesto) == [2024, 2025]
    # A base que saiu do site continua publicada: quem guardou os anos dela não os perde.
    fora = json.loads(manifesto.read_text(encoding="utf-8"))["bases"][educacao_no_ar.BASE]
    registrar_no_manifesto(manifesto, publicado, situacao="fora", arquivos=None, ultima_publicada=fora)
    assert educacao_no_ar.anos_publicados(manifesto) == [2024, 2025]
    manifesto.write_text('{"bases": {}}', encoding="utf-8")
    assert educacao_no_ar.anos_publicados(manifesto) == []
    # Sem o manifesto não dá para saber, e isso não é "nenhum".
    with pytest.raises(educacao_no_ar.ErroNoAr, match="não deu para saber se a educação já foi publicada"):
        educacao_no_ar.anos_publicados(tmp_path / "nao-existe.json")


def test_consulta_seguinte_troca_a_anterior_inteira(tmp_path, publicado):
    destino = tmp_path / "no-ar"
    educacao_no_ar.consultar(destino, REGRAS, no_ar(publicado))
    outro = tmp_path / "outro-site"
    educacao_sintetica(outro / "dados" / "educacao", anos=(2025,))
    assert educacao_no_ar.consultar(destino, REGRAS, no_ar(outro))["anos"] == [2025]
    assert not (destino / "ano=2024").exists() and set(arquivos(destino)) == {"estado.json", *arquivos(outro / "dados" / "educacao")}
    # Sem versão no ar, também não sobra nada da anterior.
    assert educacao_no_ar.consultar(destino, REGRAS, no_ar(tmp_path / "vazio"))["existe"] is False
    assert set(arquivos(destino)) == {"estado.json"}


def test_pasta_que_nao_e_de_uma_consulta_nao_e_apagada(tmp_path, publicado):
    alheia = educacao_sintetica(tmp_path / "educacao", anos=(2024,))      # uma saída de `educacao construir`
    antes, pedir = arquivos(alheia), no_ar(publicado)
    with pytest.raises(educacao_no_ar.ErroNoAr, match="não é de uma consulta"):
        educacao_no_ar.consultar(alheia, REGRAS, pedir)
    assert arquivos(alheia) == antes and pedir.pedidos == []


def declarar(nome):
    """O mesmo Parquet declarado com outro nome."""
    return lambda pasta: editar(pasta, lambda r: r["arquivos"].update({nome: r["arquivos"][REDE_2024]}))


@pytest.mark.parametrize("estragar, mensagem", [
    (lambda p: (p / "dados/educacao" / REDE_2024).write_bytes((p / "dados/educacao" / REDE_2024).read_bytes()[:-1] + b"x"),
     "censo_mun_rede.parquet: não confere com o SHA-256"),
    (lambda p: (p / "dados/educacao" / REDE_2024).write_bytes(b"curto"), "censo_mun_rede.parquet: tem 5 bytes, e educacao.json declara"),
    (lambda p: editar(p, lambda r: r["arquivos"][REDE_2024].update(bytes=1)), "e educacao.json declara 1$"),
    (lambda p: (p / "dados/educacao/ideb.parquet").unlink(), "HTTP 404 em .*ideb.parquet"),
    (lambda p: (p / RESUMO).write_text("<html>manutenção</html>", encoding="utf-8"), "não é um JSON válido"),
    (lambda p: (p / RESUMO).write_bytes(b"\xff\xfe"), "não é um JSON válido"),
    (lambda p: (p / RESUMO).write_text("[]", encoding="utf-8"), "não é o resumo de uma versão publicável"),
    (lambda p: editar(p, lambda r: r.update(publicavel=False)), "não é o resumo de uma versão publicável"),
    (lambda p: editar(p, lambda r: r.update(anos={})), "sem a lista de anos"),
    (lambda p: editar(p, lambda r: r.update(arquivos={})), "sem a lista de arquivos"),
    (lambda p: editar(p, lambda r: r["anos"].pop("2024")), "de um ano que não está na lista de anos"),
    (lambda p: editar(p, lambda r: r["arquivos"][REDE_2024].pop("sha256")), "sem o tamanho ou o SHA-256"),
    (lambda p: editar(p, lambda r: r["arquivos"][REDE_2024].update(bytes="10")), "sem o tamanho ou o SHA-256"),
    *[(declarar(nome), "arquivo fora de ano=AAAA") for nome in (
        "../fora.parquet", "ano=2024/../../fora.parquet", "ano=2024\\..\\fora.parquet", "/fora.parquet", "C:/fora.parquet",
        "ano=2024/x/y.parquet", "ano=24/x.parquet", "ano=2024/x.json", "estado.json", "outro.parquet", "ideb.parquet\n")],
])
def test_versao_no_ar_que_nao_confere_nao_deixa_nada(estragar, mensagem, tmp_path, publicado):
    estragar(publicado)
    pedir = no_ar(publicado)
    with pytest.raises(educacao_no_ar.ErroNoAr, match=mensagem):
        educacao_no_ar.consultar(tmp_path / "no-ar", REGRAS, pedir)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["no-site"]
    assert not any(".." in url for url, _ in pedir.pedidos)


def test_linha_de_comando_da_consulta(tmp_path, publicado, monkeypatch, capsys):
    destino, consultar = str(tmp_path / "no-ar"), educacao_no_ar.consultar

    def comando(pedir):
        monkeypatch.setattr(educacao_no_ar, "consultar", functools.partial(consultar, pedir=pedir))
        return educacao_no_ar.main(["consultar", "--destino", destino])

    assert comando(no_ar(publicado)) == 0
    assert "Educação no ar: 6 arquivos, anos 2024, 2025" in capsys.readouterr().out
    assert comando(no_ar(tmp_path / "vazio")) == 0
    assert "nenhuma versão; primeira publicação" in capsys.readouterr().out
    assert comando(no_ar(tmp_path / "vazio", raiz=503)) == 1
    assert "::error title=Educação no ar::Não consegui consultar" in capsys.readouterr().err and not Path(destino).exists()


# --- A pasta que `construir --no-ar` recebe -------------------------------------------------------------------


def test_pasta_escolhida_a_mao_sem_estado_continua_valendo(tmp_path):
    pasta = educacao_sintetica(tmp_path / "educacao", anos=(2024,))
    assert educacao_no_ar.pasta_no_ar(pasta) == pasta


@pytest.mark.parametrize("estragar, mensagem", [
    (lambda p: [f.unlink() for f in p.rglob("*") if f.is_file()], "não dá para saber se há versão no ar.*Rode antes"),
    (lambda p: (p / "estado.json").write_text("{", encoding="utf-8"), "estado.json: não é um JSON válido"),
    (lambda p: (p / "estado.json").write_text("[]", encoding="utf-8"), "não é o estado de uma consulta"),
    (lambda p: (p / "estado.json").write_text("{}", encoding="utf-8"), "não é o estado de uma consulta"),
    (lambda p: (p / "estado.json").write_text('{"existe": "false"}', encoding="utf-8"), "não é o estado de uma consulta"),
    (lambda p: (p / "estado.json").write_text('{"existe": false}', encoding="utf-8"), "diz que não há versão no ar, mas"),
    (lambda p: (p / "educacao.json").unlink(), "diz que há versão no ar, mas falta educacao.json"),
    (lambda p: (p / "educacao.json").write_text("{}", encoding="utf-8"), "educacao.json: ausente ou diferente"),
    (lambda p: (p / "ideb.parquet").unlink(), "ideb.parquet: ausente ou diferente"),
])
def test_pasta_vazia_ou_corrompida_para(estragar, mensagem, tmp_path, publicado):
    pasta = tmp_path / "no-ar"
    educacao_no_ar.consultar(pasta, REGRAS, no_ar(publicado))
    estragar(pasta)
    with pytest.raises(educacao_no_ar.ErroNoAr, match=mensagem):
        educacao_no_ar.pasta_no_ar(pasta)


# --- `construir --educacao` -----------------------------------------------------------------------------------


@pytest.fixture
def pasta_coleta(tmp_path):
    pasta = tmp_path / "coleta"
    pasta.mkdir()
    (pasta / "ibge.json").write_text(json.dumps(coleta(), ensure_ascii=False), encoding="utf-8")
    return pasta


@pytest.mark.parametrize("ci", [True, False])
def test_educacao_recusada_enquanto_o_catalogo_nao_mandar(ci, tmp_path, pasta_coleta, monkeypatch):
    for variavel in ("GITHUB_ACTIONS", "CI"):
        monkeypatch.setenv(variavel, "true") if ci else monkeypatch.delenv(variavel, raising=False)
    edu, saida = educacao_sintetica(tmp_path / "edu", anos=(2024, 2025)), tmp_path / "site"
    saida.mkdir()
    (saida / "index.html").write_text("site anterior", encoding="utf-8")
    with pytest.raises(site.ErroDePublicacao, match=r"publicacao: \{site: false\}"):
        cli.main(["construir", "--coleta", str(pasta_coleta), "--saida", str(saida), "--educacao", str(edu)])
    assert set(arquivos(saida)) == {"index.html"}


def test_educacao_e_educacao_local_nao_andam_juntas(tmp_path, pasta_coleta, ligada, monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)
    edu = educacao_sintetica(tmp_path / "edu", anos=(2024,))
    with pytest.raises(SystemExit):
        cli.main(["construir", "--coleta", str(pasta_coleta), "--saida", str(tmp_path / "s"), "--educacao", str(edu), "--educacao-local", str(edu)])
    assert "not allowed with argument" in capsys.readouterr().err
    with pytest.raises(site.ErroDePublicacao, match="não andam juntas"):
        site.construir(coleta(), catalogo.carregar(), tmp_path / "s", educacao=edu, educacao_local=edu)
    assert not (tmp_path / "s").exists()


def test_educacao_publicada_leva_as_paginas_e_os_arquivos(tmp_path, pasta_coleta, ligada, monkeypatch):
    edu = educacao_sintetica(tmp_path / "edu", anos=(2024, 2025))
    (edu / "estado.json").write_text("{}", encoding="utf-8")              # o que educacao.json não lista não vai ao site
    sem, com, local = (tmp_path / n for n in ("sem", "com", "local"))
    construir = lambda saida, *mais: cli.main(["construir", "--coleta", str(pasta_coleta), "--saida", str(saida), *mais])
    monkeypatch.setenv("CI", "true")                                      # publicar é justamente o que roda no CI
    assert construir(com, "--educacao", str(edu)) == 0 and construir(sem) == 0
    monkeypatch.delenv("CI")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    assert construir(local, "--educacao-local", str(edu)) == 0
    com, sem, local = arquivos(com), arquivos(sem), arquivos(local)
    esperados = {f"dados/educacao/{n}": d for n, d in arquivos(edu).items() if n != "estado.json"}
    assert {n: d for n, d in com.items() if n.startswith("dados/educacao/")} == esperados and len(esperados) == 6
    # As páginas são as que o build local mostra; o resto do site é o de sempre. Com a chave ligada e sem --educacao, nada muda.
    paginas = {n for n in sem if n.startswith("municipio/")}
    assert all(com[n] == local[n] != sem[n] for n in paginas) and not [n for n in (*sem, *local) if "educacao" in n]
    # A consulta ganha as escolas da rede municipal, com a ficha fora da pasta da base.
    da_consulta = {"consulta/index.html", "dados/consulta/escolas_municipais_por_ano.json"}
    assert {n for n in com if com[n] != sem.get(n)} == paginas | set(esperados) | da_consulta | {"versao.json"}
    assert json.loads(com["versao.json"])["educacao"] == "publicada, com os arquivos em dados/educacao"
    assert json.loads(local["versao.json"])["educacao"] == "build local, fora do catálogo publicado" and b"educacao" not in sem["versao.json"]


def test_arquivos_da_educacao_passam_pelo_limite_do_site(tmp_path, ligada):
    cat = copy.deepcopy(catalogo.carregar())
    cat["limites"]["arquivo_mib"] = 0.0001
    with pytest.raises(site.ErroDeLimite, match="dados/educacao/ano=2024/censo_mun_rede.parquet"):
        site.construir(coleta(), cat, tmp_path / "site", educacao=educacao_sintetica(tmp_path / "edu", anos=(2024,)))


def test_arquivo_que_muda_entre_a_conferencia_e_a_copia_para(tmp_path):
    for nome, corpo in ((REDE_2024, b"outro"), ("educacao.json", b'{"arquivos": {}}')):
        edu = educacao_sintetica(tmp_path / nome.split("/")[-1], anos=(2024,))
        dados = site_educacao.carregar(edu)
        (edu / nome).write_bytes(corpo)
        with pytest.raises(site_educacao.ErroEducacao, match="mudou depois de conferido"):
            site_educacao.copiar(edu, tmp_path / "destino", dados)
        assert not (tmp_path / "destino").exists()
    (tmp_path / "destino").mkdir()
    edu = educacao_sintetica(tmp_path / "edu", anos=(2024,))
    with pytest.raises(site_educacao.ErroEducacao, match="misturaria duas versões"):
        site_educacao.copiar(edu, tmp_path / "destino", site_educacao.carregar(edu))


def test_o_site_publicado_e_a_versao_no_ar_da_execucao_seguinte(tmp_path, ligada):
    edu = educacao_sintetica(tmp_path / "edu", anos=(2024, 2025))
    site.construir(coleta(), catalogo.carregar(), tmp_path / "site", execucao="1", educacao=edu)
    baixada = tmp_path / "no-ar"
    assert educacao_no_ar.consultar(baixada, REGRAS, no_ar(tmp_path / "site"))["anos"] == [2024, 2025]
    assert educacao_no_ar.pasta_no_ar(baixada) == baixada
    assert {n: d for n, d in arquivos(baixada).items() if n != "estado.json"} == arquivos(edu)


def test_volta_completa_com_as_tabelas_de_verdade(tmp_path, ligada, capsys):
    """Primeira publicação, no formato da que está no ar hoje, republicação de 2025 e do Ideb e a versão seguinte: o Censo não muda."""
    for modulo in ("numpy", "pandas", "scipy"):
        pytest.importorskip(modulo)
    import test_educacao as te
    import test_educacao_versoes as tv

    (tmp_path / "inep").mkdir()
    cache, ibge = te.montar_cache(tmp_path / "inep"), tmp_path / "ibge.json"
    ibge.write_text(json.dumps({"municipios": [{"codigo": c, "uf": u} for c, u in te.MUNICIPIOS.items()]}), encoding="utf-8")
    baixada, manifesto = tmp_path / "no-ar", tmp_path / "publicado.json"
    manifesto.write_text('{"bases": {}}', encoding="utf-8")

    def publicar(numero, cache):
        """Uma execução do Publicar: consulta, tabelas e site. O site que estava no ar é o da execução anterior."""
        educacao_no_ar.consultar(baixada, REGRAS, no_ar(tmp_path / f"site-{numero - 1}"), manifesto=manifesto)
        tabelas = tmp_path / f"educacao-{numero}"
        assert tv.rodar(cache, ibge, tabelas, "--no-ar", str(baixada), "--exigir-programacao-linear") == 0, capsys.readouterr().out
        site.construir(coleta(), catalogo.carregar(), tmp_path / f"site-{numero}", execucao=str(numero), educacao=tabelas)
        return tv.resumo_de(tabelas), arquivos(tmp_path / f"site-{numero}" / "dados" / "educacao")

    anos = [str(a) for a in range(2019, 2026)]
    resumo, primeira = publicar(1, cache)
    assert "Sem versão no ar da educação: primeira publicação" in capsys.readouterr().out
    assert resumo["publicavel"] is True and "versoes" not in resumo and list(resumo["anos"]) == anos
    tv.editar(tmp_path / "site-1" / "dados" / "educacao", tv.para_o_formato_de_hoje)
    registrar_no_manifesto(manifesto, tmp_path / "site-1")

    escolas = tv.revisar(tv.escolas_de(2025), (te.C, te.EST, {"medio": 3}), (te.F, te.PRIV, {"fora": 2, "infantil": 6}), (te.D, te.MUN, {"doc": -2}))
    cache = tv.trocar_ideb(tv.outro_cache(cache, tmp_path / "inep-2", escolas, 2025), 5.3)
    resumo, segunda = publicar(2, cache)
    registrar_no_manifesto(manifesto, tmp_path / "site-2", coletado_em="2027-01-03T06:00:00Z")
    assert {n for n in primeira if primeira[n] != segunda[n]} == {"educacao.json", "ideb.parquet"}
    assert {s["coletado_em"] for s in resumo["anos"].values()} == {"2026-12-27T06:39:35Z"}

    resumo, terceira = publicar(3, cache)
    assert {n for n in segunda if segunda[n] != terceira[n]} == {"educacao.json"}
    # A procedência é a da primeira, ainda que o manifesto já tenha a data da segunda.
    assert resumo["anos"] == json.loads(segunda["educacao.json"])["anos"]
    assert {(s["coletado_em"], s["calculo"]["regras_sha256"]) for s in resumo["anos"].values()} == {("2026-12-27T06:39:35Z", "de antes")}
    assert site_educacao.carregar(tmp_path / "educacao-3").coletas == {"27/12/2026": list(range(2019, 2026))}

    # Sem a consulta, ou com ela pela metade, o comando para sem gravar nada.
    (baixada / "educacao.json").unlink()
    for pasta, mensagem in ((baixada, "falta educacao.json"), (tmp_path / "nunca-consultada", "Rode antes")):
        assert tv.rodar(cache, ibge, tmp_path / "educacao-4", "--no-ar", str(pasta)) == 1
        texto = capsys.readouterr().out
        assert "ErroDeVersoes" in texto and mensagem in texto and not (tmp_path / "educacao-4").exists()


# --- O Publicar -----------------------------------------------------------------------------------------------

LIGADA = "steps.educacao.outputs.publicar == 'true'"
CONSULTOU, COLETOU = "steps.inep-consulta.outputs.segue == 'true'", "steps.inep-coleta.outputs.segue == 'true'"


@pytest.fixture(scope="module")
def passos():
    texto = (RAIZ / ".github" / "workflows" / "publicar.yml").read_text(encoding="utf-8")
    return yaml.safe_load(texto)["jobs"]["construir"]["steps"]


def posicao(passos, trecho):
    achados = [i for i, p in enumerate(passos) if trecho in p.get("run", "") + p.get("uses", "")]
    assert len(achados) == 1, (trecho, achados)
    return achados[0]


def test_passos_da_educacao_na_ordem_e_so_quando_o_catalogo_manda(passos):
    decide = posicao(passos, "pipeline.educacao_no_ar publicacao")
    assert passos[decide]["id"] == "educacao" and passos[decide]["run"].endswith('publicacao >> "$GITHUB_OUTPUT"')
    assert "if" not in passos[decide] and "continue-on-error" not in passos[decide]
    ordem = [posicao(passos, t) for t in ("pipeline coletar", "pipeline sih ", "pipeline.educacao_no_ar publicacao", "pipeline.inep consultar",
                                          "sha256sum build/inep/remoto.json", "actions/cache/restore@", "pipeline.inep coletar", "actions/cache/save@",
                                          "pipeline.educacao_no_ar consultar")]
    dependencias = next(i for i, p in enumerate(passos) if "requirements-sih" in p.get("run", "") and p["name"].startswith("Educação"))
    ordem += [dependencias, posicao(passos, "pipeline.educacao construir"), posicao(passos, "pipeline manter"), posicao(passos, "pipeline construir")]
    assert ordem == sorted(ordem)
    # Tudo entre a decisão dela e a do SIM e do SINASC é da educação, com a condição, e nenhuma falha é engolida.
    da_educacao = passos[decide + 1:posicao(passos, "pipeline.sim_sinasc_no_ar publicacao")]
    assert len(da_educacao) == 8
    # A consulta depende da decisão, e cada passo seguinte, de a consulta e a coleta não terem reprovado: a condição de um passo
    # pulado é vazia, então desligar a educação pula todos. O cache só é guardado com a coleta inteira.
    condicoes = [LIGADA, CONSULTOU, CONSULTOU, CONSULTOU, f"{COLETOU} && steps.inep-cache.outputs.cache-hit != 'true'", COLETOU,
                 f"{COLETOU} && steps.sih.outputs.publicar != 'true'", COLETOU]
    assert [p["if"] for p in da_educacao] == condicoes
    for passo in da_educacao:
        assert "continue-on-error" not in passo
    # Fora deles, só a decisão, o site e as dependências do SIM e do SINASC, que são as mesmas, falam de educação ou do INEP.
    for passo in passos:
        if re.search(r"educacao|inep", json.dumps(passo)) and passo not in da_educacao:
            assert passo is passos[decide] or passo["name"] in ("Site", "SIM e SINASC: dependências"), passo.get("name")


def test_comandos_e_cache_da_educacao_no_publicar(passos):
    comando = lambda trecho: " ".join(passos[posicao(passos, trecho)]["run"].replace("\\\n", " ").split())
    segue = ' python -m pipeline.educacao_no_ar segue --coleta build/coleta >> "$GITHUB_OUTPUT"'
    # A mesma lista de anos publicados nos dois, tirada do manifesto: a versão no ar só é baixada depois.
    assert comando("pipeline.inep consultar") == (
        "python -m pipeline.inep consultar --saida build/inep --isolar build/coleta --manifesto manifesto/publicado.json" + segue)
    assert comando("pipeline.inep coletar") == (
        'python -m pipeline.inep coletar --remoto build/inep/remoto.json --cache "$HOME/inep-cache" '
        "--municipios build/coleta/ibge.json --saida build/inep --anterior manifesto/inep.json --isolar build/coleta "
        "--manifesto manifesto/publicado.json" + segue)
    assert comando("pipeline.educacao_no_ar consultar") == (
        "python -m pipeline.educacao_no_ar consultar --destino build/educacao-no-ar --manifesto manifesto/publicado.json")
    assert comando("pipeline.educacao construir") == (
        'python -m pipeline.educacao construir --cache "$HOME/inep-cache" --municipios build/coleta/ibge.json '
        "--saida build/educacao --no-ar build/educacao-no-ar --exigir-programacao-linear")
    # O mesmo cache do INEP (medição): caminho, chave e prefixo.
    restaurar, guardar = (passos[posicao(passos, f"actions/cache/{a}@")] for a in ("restore", "save"))
    assert restaurar["id"] == "inep-cache" and restaurar["with"] == guardar["with"] | {"restore-keys": "inep-v1-"}
    assert guardar["with"] == {"path": "~/inep-cache", "key": "${{ steps.inep-chave.outputs.chave }}"}
    medicao = yaml.safe_load((RAIZ / ".github" / "workflows" / "inep-medicao.yml").read_text(encoding="utf-8"))["jobs"]["medir"]["steps"]
    da_medicao = next(p for p in medicao if "actions/cache/restore@" in p.get("uses", ""))
    assert (da_medicao["uses"], da_medicao["with"]["path"], da_medicao["with"]["restore-keys"]) == (
        restaurar["uses"], restaurar["with"]["path"], restaurar["with"]["restore-keys"])
    chave = '"chave=inep-v1-$(sha256sum build/inep/remoto.json | cut -c1-64)"'
    assert chave in passos[posicao(passos, "sha256sum")]["run"] and any(chave in p.get("run", "") for p in medicao)


def test_site_recebe_a_educacao_so_com_a_decisao(passos):
    passo = passos[posicao(passos, "pipeline construir")]
    assert "if" not in passo and passo["env"]["PUBLICAR_EDUCACAO"] == "${{ steps.educacao.outputs.publicar }}" and "${{" not in passo["run"]
    linhas = passo["run"].splitlines()
    assert linhas[:2] == ["educacao=()", 'if [ "$PUBLICAR_EDUCACAO" = "true" ]; then educacao=(--educacao build/educacao); fi']
    (comando,) = [l for l in linhas if "pipeline construir" in l]
    assert '--mantidos build/mantidos "${educacao[@]}"' in comando and passo["run"].count("--educacao") == 1


def test_nada_da_educacao_vira_artefato_nem_release_e_nenhum_workflow_usa_a_opcao_local():
    for workflow in (RAIZ / ".github" / "workflows").glob("*.yml"):
        texto = workflow.read_text(encoding="utf-8")
        assert "--educacao-local" not in texto, workflow.name
        for job in yaml.safe_load(texto)["jobs"].values():
            for passo in job["steps"]:
                if "upload-artifact" in passo.get("uses", "") or "gh release" in passo.get("run", ""):
                    assert "educacao" not in json.dumps(passo), (workflow.name, passo.get("name"))
