"""O PIB como base isolada: se a coleta dele reprova, o resto do site é publicado, e a execução termina vermelha.

Cada execução passa pela linha de comando na ordem do Publicar (pib coletar --isolar, manter, construir, manifesto, exigir),
com ftp.ibge.gov.br e o site no ar trocados por falsos. Aqui as bases partem todas desligadas, em cópias do catálogo, e os testes ligam
as que usam. Sem rede e sem requirements-sih.txt.
"""
import functools
import json
import re
import shutil
from pathlib import Path

import pytest
import yaml
from conftest import resposta
from test_isoladas import REPROVACAO, SERIE, SiteNoAr, arquivos, coleta_nova, ler
from test_pib import MUNICIPIOS, REGRAS as REGRAS_PEQUENAS, Origem
from test_populacao_por_ano import coleta_com_serie
from test_site_pib import SANTOS, ligar, pib_sintetico, secao_de

from pipeline import __main__ as cli
from pipeline import catalogo, isoladas, manifesto, pib, projeto, rede, site, site_pib

# Cada teste liga só a base de que precisa: todas partem desligadas, qualquer que seja a chave no repositório.
pytestmark = pytest.mark.usefixtures("desligadas")

RAIZ = Path(__file__).resolve().parent.parent
BASE = "ibge_pib_municipios"
DO_PIB = ["dados/pib/pib.json", "dados/pib/pib.parquet"]
# As séries que o build tira do PIB para a página de consulta. Não são arquivos da base, e o manifesto não as registra.
DA_CONSULTA = sorted(f"dados/consulta/{nome}_por_ano.{tipo}" for nome in ("pib", "pib_per_capita") for tipo in ("json", "parquet"))
ORIGEM = "https://ftp.ibge.gov.br/Pib_Municipios/"


def edicao_nova(url, **opcoes):
    """A pasta do IBGE com a edição de 2024 publicada: o catálogo ainda não a conhece."""
    assert url == ORIGEM
    return resposta(b'<a href="2021/">2021/</a><a href="2022_2023/">2022_2023/</a><a href="2024/">2024/</a>')


def fora_do_ar(url, **opcoes):
    raise rede.ErroDeRede(f"{url} não respondeu após 3 tentativas (HTTP 503)")


@pytest.fixture(autouse=True)
def fora_do_ci(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)


@pytest.fixture
def ligado(tmp_path, monkeypatch):
    ligar(tmp_path, monkeypatch, pib, "pib.yaml")


def comando_pib(monkeypatch, pedir, *mais):
    original = pib.coletar
    with monkeypatch.context() as m:
        m.setattr(pib, "coletar", functools.partial(original, pedir=pedir))
        return pib.main(["coletar", *map(str, mais)])


class Publicar:
    """Execuções seguidas do Publicar, cada uma com o site e o manifesto que a anterior deixou."""

    def __init__(self, raiz, monkeypatch, capsys):
        self.raiz, self.monkeypatch, self.capsys, self.anterior, self.numero = raiz, monkeypatch, capsys, None, 0

    def __call__(self, fonte=None, serie=True, trocar=None, com_pib=True):
        """`fonte` é None (a coleta do PIB passa) ou o que o IBGE responde. `trocar` muda o que o site no ar devolve."""
        self.numero += 1
        pasta = self.raiz / str(self.numero)
        coleta_dir, manifesto_dir = pasta / "coleta", pasta / "manifesto"
        coleta_dir.mkdir(parents=True)
        shutil.copytree(self.anterior / "manifesto", manifesto_dir) if self.anterior else manifesto_dir.mkdir()
        coleta = coleta_com_serie()[0] if serie else coleta_nova()
        (coleta_dir / "ibge.json").write_text(json.dumps(coleta, ensure_ascii=False), encoding="utf-8")
        isoladas.registrar(coleta_dir, "coleta", {} if serie else REPROVACAO, coleta["coletado_em"])
        if com_pib and fonte is None:
            pib_sintetico(pasta / "pib")
        elif com_pib:
            assert comando_pib(self.monkeypatch, fonte, "--municipios", coleta_dir / "ibge.json", "--saida", pasta / "pib", "--isolar", coleta_dir) == 0
            assert f"::warning title=Base reprovada: {BASE}::" in self.capsys.readouterr().out and not (pasta / "pib").exists()
        self.no_ar = SiteNoAr(self.anterior / "site" if self.anterior else None, trocar)
        self.monkeypatch.setattr(rede, "pedir", self.no_ar)
        assert cli.main(["manter", "--coleta", str(coleta_dir), "--manifesto", str(manifesto_dir / "publicado.json"), "--destino", str(pasta / "mantidos")]) == 0
        # Como no workflow: --pib vai sempre que o catálogo manda publicar, tenha a coleta passado ou não.
        assert cli.main(["construir", "--coleta", str(coleta_dir), "--saida", str(pasta / "site"), "--execucao", str(self.numero),
                         "--mantidos", str(pasta / "mantidos"), *(["--pib", str(pasta / "pib")] if com_pib else [])]) == 0
        for nome, valor in (("alcance", {"fontes": {}}), ("hospedagem", {"testes": {}}), ("leitor", {"ok": True})):
            (coleta_dir / f"{nome}.json").write_text(json.dumps(valor), encoding="utf-8")
        assert cli.main(["manifesto", "--coleta", str(coleta_dir), "--saida", str(manifesto_dir)]) == 0
        self.capsys.readouterr()
        self.codigo = cli.main(["exigir", "--coleta", str(coleta_dir)])
        self.erros = self.capsys.readouterr().out.strip().splitlines()
        self.site, self.registro = arquivos(pasta / "site"), ler(manifesto_dir / "publicado.json")["bases"]
        self.anterior = pasta
        return self


@pytest.fixture
def publicar(tmp_path, monkeypatch, capsys):
    return Publicar(tmp_path / "execucoes", monkeypatch, capsys)


def pagina(publicacao, codigo=SANTOS):
    return publicacao.site[f"municipio/{codigo}/index.html"].decode("utf-8")


# --- Desligado: nada muda -------------------------------------------------------------------------------------


def test_com_a_publicacao_desligada_o_pib_nao_e_base_isolada(publicar, tmp_path, monkeypatch, capsys):
    cat = catalogo.carregar()
    assert pib.isolada(pib.carregar_regras()) == {} and isoladas.bases(cat) == cat["isoladas"]
    e = publicar(com_pib=False)
    assert (e.codigo, e.erros, list(e.registro), e.no_ar.pedidos) == (0, [], ["ibge_pop_ano"], [])
    assert not [n for n in e.site if "pib" in n] and "PIB" not in pagina(e) and "pib" not in json.loads(e.site["versao.json"])
    # --isolar não registra o que não pode ser isolado: os passos seguintes não saberiam o que fazer com ele.
    coleta = tmp_path / "coleta"
    coleta.mkdir()
    (coleta / "ibge.json").write_text(json.dumps(coleta_com_serie()[0]), encoding="utf-8")
    assert comando_pib(monkeypatch, fora_do_ar, "--municipios", coleta / "ibge.json", "--saida", tmp_path / "pib", "--isolar", coleta) == 1
    assert "::error title=PIB, ErroDeRegras::--isolar só vale com publicacao: {site: true}" in capsys.readouterr().out
    assert not (coleta / "reprovadas.json").exists()
    isoladas.registrar(coleta, "coleta", {BASE: {"erro": "x", "motivo": "y"}}, "agora")
    with pytest.raises(isoladas.ErroDeIsolamento, match="não estão em isoladas no catálogo"):
        isoladas.ler_reprovadas(coleta, cat)


# --- Ligado ---------------------------------------------------------------------------------------------------


def test_coleta_que_passa_e_publicada_e_vai_para_o_manifesto(ligado, publicar):
    e = publicar()
    item = e.registro[BASE]
    assert (e.codigo, e.erros, e.no_ar.pedidos) == (0, [], [])
    assert (item["rotulo"], item["situacao"], item["execucao"], item["reprovada"]) == ("PIB dos Municípios", "publicada", "1", None)
    assert item["arquivos"] == {n: {"sha256": rede.sha256(e.site[n]), "bytes": len(e.site[n])} for n in DO_PIB}
    assert e.registro["ibge_pop_ano"]["situacao"] == "publicada" and '<h2 id="pib">' in pagina(e)


@pytest.mark.parametrize("fonte, motivo", [
    (edicao_nova, "PIB dos Municípios: há edição mais nova que a 2022_2023 do catálogo: ['2024']"),
    (fora_do_ar, f"{ORIGEM} não respondeu após 3 tentativas (HTTP 503)"),
])
def test_falha_da_fonte_mantem_a_versao_que_esta_no_ar(fonte, motivo, ligado, publicar):
    antes = publicar()
    site_antes, registro_antes = antes.site, antes.registro[BASE]
    e = publicar(fonte)
    # Os dois arquivos vêm do site, conferidos com o manifesto, iguais byte a byte, e as páginas são desenhadas com eles.
    assert sorted(u.split("?")[0].removeprefix(projeto.SITE) for u in e.no_ar.pedidos) == DO_PIB
    assert all(e.site[n] == site_antes[n] for n in DO_PIB)
    assert secao_de(pagina(e)) == secao_de(site_antes[f"municipio/{SANTOS}/index.html"].decode("utf-8"))
    assert 'id="f-pib"' in pagina(e) and json.loads(e.site["versao.json"])["pib"] == "mantido como estava no site, com os arquivos em dados/pib"
    assert e.site["sitemap.xml"] == site_antes["sitemap.xml"]
    item = e.registro[BASE]
    assert (item["situacao"], item["arquivos"], item["execucao"], item["coletado_em"]) == ("mantida", registro_antes["arquivos"], "1", registro_antes["coletado_em"])
    assert item["reprovada"]["etapa"] == "coleta" and item["reprovada"]["motivo"].startswith(motivo)
    # O resto não reprova junto, e a execução fica vermelha com uma linha só, que diz o que houve e o que foi ao ar.
    assert e.registro["ibge_pop_ano"]["situacao"] == "publicada" and e.codigo == 1
    assert e.erros == [f"::error::PIB dos Municípios ({BASE}) reprovou na coleta, e o resto do site foi publicado; o site saiu com a versão "
                       f"anterior dela, coletada em 07/11/2026, igual byte a byte à registrada no manifesto. Motivo: {item['reprovada']['motivo']}"]
    # Falhar de novo mantém a mesma versão, a da primeira execução; quando a fonte volta, a nova é publicada.
    assert publicar(fonte).registro[BASE]["execucao"] == "1" and publicar.codigo == 1
    volta = publicar()
    assert (volta.codigo, volta.registro[BASE]["situacao"], volta.registro[BASE]["execucao"]) == (0, "publicada", "4")


def metricas_da_consulta(e):
    embutido = re.search(r'id="catalogo">(.*?)</script>', e.site["consulta/index.html"].decode("utf-8"), re.S)[1]
    return [m for c in json.loads(embutido)["cruzamentos_da_origem"] for m in c["metricas"]]


@pytest.mark.parametrize("com_series", [True, False], ids=["com_a_ficha", "sem_a_ficha"])
def test_pib_mantido_continua_na_consulta_com_a_ficha_dele(com_series, ligado, publicar):
    """Sem a ficha é a primeira execução depois de o PIB entrar na consulta: a versão que está no ar só tem os dois arquivos da base."""
    antes = publicar()
    series, pagina_antes = {n: antes.site[n] for n in DA_CONSULTA}, antes.site["consulta/index.html"]
    if not com_series:
        shutil.rmtree(antes.anterior / "site" / "dados" / "consulta")
    e = publicar(fora_do_ar)
    assert e.registro[BASE]["situacao"] == "mantida" and sorted(e.registro[BASE]["arquivos"]) == DO_PIB
    # Nada além da base é pedido ao site: as séries saem do pib.parquet mantido, iguais às de antes, e a página também.
    assert sorted(u.split("?")[0].removeprefix(projeto.SITE) for u in e.no_ar.pedidos) == DO_PIB
    assert {n: e.site[n] for n in DA_CONSULTA} == series and e.site["consulta/index.html"] == pagina_antes
    ficha = json.loads(e.site["dados/consulta/pib_per_capita_por_ano.json"])
    assert ficha["referencias"]["anos"]["2023"]["ano_base"] == 2022
    assert ficha["anos"]["2023"]["sha256"] == json.loads(e.site["dados/pib/pib.json"])["fonte"]["sha256"]
    assert metricas_da_consulta(e) == ["populacao_estimada", "pib", "pib_per_capita"]


def test_pib_fora_do_site_some_da_consulta_e_a_populacao_fica(ligado, publicar, monkeypatch, desligadas):
    e = publicar(fora_do_ar)
    assert e.registro[BASE]["situacao"] == "fora" and metricas_da_consulta(e) == ["populacao_estimada"] and not set(DA_CONSULTA) & set(e.site)
    assert set(DA_CONSULTA) <= set(publicar().site)
    # Desligado no catálogo depois de publicado: some do mesmo jeito.
    monkeypatch.setattr(pib, "CATALOGO", desligadas["pib.yaml"])
    e = publicar(com_pib=False)
    assert metricas_da_consulta(e) == ["populacao_estimada"] and not [n for n in e.site if "pib" in n] and e.codigo == 0


@pytest.mark.parametrize("fonte", [edicao_nova, fora_do_ar])
def test_falha_na_primeira_publicacao_deixa_o_site_sem_o_pib(fonte, ligado, publicar, tmp_path):
    e = publicar(fonte)
    # O site é, byte a byte, o que sairia sem PIB nenhum.
    site.construir(coleta_com_serie()[0], catalogo.carregar(), tmp_path / "sem", execucao="1")
    assert e.site == arquivos(tmp_path / "sem") and e.no_ar.pedidos == []
    item = e.registro[BASE]
    assert (item["situacao"], item["ultima_publicada"]) == ("fora", None) and "arquivos" not in item
    assert e.codigo == 1 and len(e.erros) == 1
    assert e.erros[0].startswith(f"::error::PIB dos Municípios ({BASE}) reprovou na coleta, e o resto do site foi publicado; o site saiu sem ela, "
                                 "porque o manifesto da última publicação não tem versão desta base no site. Motivo: ")


@pytest.mark.parametrize("trocar, porque", [
    ({DO_PIB[1]: resposta(b"outro")}, "a cópia de dados/pib/pib.parquet no site não confere com o manifesto"),
    ({DO_PIB[0]: resposta(b"Not Found", status=404)}, "o site respondeu HTTP 404 para https://"),
    ({DO_PIB[0]: rede.ErroDeRede("timeout")}, r"o site não respondeu para dados/pib/pib.json \(timeout\)"),
])
def test_copia_que_nao_confere_tira_o_pib_e_nada_mais(trocar, porque, ligado, publicar):
    publicar()
    e = publicar(edicao_nova, trocar=trocar)
    item = e.registro[BASE]
    assert item["situacao"] == "fora" and re.search(porque, item["porque"]) and item["ultima_publicada"]["execucao"] == "1"
    assert not [n for n in e.site if "pib" in n] and 'id="pib"' not in pagina(e) and set(SERIE) <= set(e.site)
    assert not [p for p in (e.anterior / "mantidos").rglob("*") if "pib" in p.name] and e.codigo == 1


def test_catalogo_que_mudou_desde_a_ultima_publicacao_tira_o_pib_sem_parar_o_site(ligado, publicar):
    """O dia em que sair a edição seguinte: o catálogo já foi atualizado, e a coleta nova falha. A versão que está no ar
    confere com o manifesto, mas não é a que o catálogo de hoje descreve, e a página não pode ser desenhada com ela."""
    publicar()
    with pytest.MonkeyPatch.context() as mp:
        regras = yaml.safe_load(site_pib.CATALOGO.read_text(encoding="utf-8"))
        regras["ressalvas"].append("Ressalva da edição nova.")
        novo = publicar.raiz / "catalogo-novo.yaml"
        novo.write_text(yaml.safe_dump(regras, allow_unicode=True, sort_keys=False), encoding="utf-8")
        mp.setattr(site_pib, "CATALOGO", novo)
        e = publicar(fora_do_ar)
    item = e.registro[BASE]
    assert item["situacao"] == "fora" and "não serve para a página de hoje" in item["porque"] and "ressalvas diverge de catalogo/pib.yaml" in item["porque"]
    assert item["ultima_publicada"]["execucao"] == "1" and not [n for n in e.site if "pib" in n]
    assert not [p for p in (e.anterior / "mantidos").rglob("*") if p.is_file() and "pib" in p.name]      # a cópia recusada não fica à mão do build
    assert e.codigo == 1 and e.registro["ibge_pop_ano"]["situacao"] == "publicada"


def test_pib_e_populacao_por_ano_reprovam_cada_um_por_si(ligado, publicar):
    publicar()
    e = publicar(fora_do_ar, serie=False)
    assert {b: i["situacao"] for b, i in e.registro.items()} == {"ibge_pop_ano": "mantida", BASE: "mantida"}
    assert set(SERIE + DO_PIB) <= set(e.site) and len(e.erros) == 2 and [BASE in e.erros[i] for i in (0, 1)] == [True, False]


# --- A coleta ------------------------------------------------------------------------------------------------


@pytest.fixture
def pequeno(tmp_path, monkeypatch):
    """O comando com as regras pequenas de test_pib, ligadas, e a pasta da coleta do IBGE."""
    caminho, coleta = tmp_path / "pib.yaml", tmp_path / "coleta"
    caminho.write_text(yaml.safe_dump(REGRAS_PEQUENAS | {"publicacao": {"site": True}}, allow_unicode=True, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr(pib, "CATALOGO", caminho)
    coleta.mkdir()
    (coleta / "ibge.json").write_text(json.dumps({"municipios": [{"codigo": c, "uf": u} for c, u in MUNICIPIOS.items()]}), encoding="utf-8")
    isoladas.registrar(coleta, "coleta", REPROVACAO, "antes")
    return functools.partial(comando_pib, monkeypatch), coleta, ["--municipios", coleta / "ibge.json", "--saida", tmp_path / "pib", "--isolar", coleta]


def test_reprovacao_junta_com_as_outras_e_sai_quando_a_coleta_passa(pequeno, tmp_path):
    comando, coleta, argumentos = pequeno
    assert comando(fora_do_ar, *argumentos) == 0
    reprovadas = ler(coleta / "reprovadas.json")
    assert list(reprovadas) == ["ibge_pop_ano", BASE] and reprovadas["ibge_pop_ano"]["em"] == "antes"
    assert reprovadas[BASE]["erro"] == "ErroDeRede" and reprovadas[BASE]["etapa"] == "coleta"
    # A coleta que passa tira a reprovação que uma rodada anterior deixou, e só a dela.
    assert comando(Origem(tmp_path), *argumentos) == 0
    assert list(ler(coleta / "reprovadas.json")) == ["ibge_pop_ano"] and (tmp_path / "pib" / "pib.json").exists()


def test_planilha_estragada_tambem_e_isolada(pequeno, tmp_path):
    comando, coleta, argumentos = pequeno
    origem = Origem(tmp_path)
    origem.conteudo[origem.base] = b"<html>manutencao</html>"
    assert comando(origem, *argumentos) == 0
    assert ler(coleta / "reprovadas.json")[BASE]["erro"] == "ErroDeContrato" and not (tmp_path / "pib").exists()


def test_o_que_nao_e_falha_da_fonte_continua_parando(pequeno, tmp_path, monkeypatch, capsys):
    comando, coleta, argumentos = pequeno
    antes = (coleta / "reprovadas.json").read_bytes()
    # Regra do catálogo.
    certo = pib.CATALOGO.read_text(encoding="utf-8")
    pib.CATALOGO.write_text(certo.replace("versao: 1", "versao: 2"), encoding="utf-8")
    assert comando(fora_do_ar, *argumentos) == 1 and "::error title=PIB, ErroDeRegras::" in capsys.readouterr().out
    with pytest.raises(pib.ErroDeRegras):
        isoladas.bases(catalogo.carregar())
    pib.CATALOGO.write_text(certo, encoding="utf-8")
    # A lista de municípios, que é da coleta do IBGE, ainda que o erro seja de contrato.
    (coleta / "ibge.json").write_text("{", encoding="utf-8")
    assert comando(fora_do_ar, *argumentos) == 1 and "não é a lista de municípios da DTB" in capsys.readouterr().out
    # Erro do programa.
    (coleta / "ibge.json").write_text(json.dumps({"municipios": [{"codigo": "3548500", "uf": "SP"}]}), encoding="utf-8")
    monkeypatch.setattr(pib, "conferir_edicao", lambda *a: {}["chave"])
    with pytest.raises(KeyError):
        comando(Origem(tmp_path), *argumentos)
    assert (coleta / "reprovadas.json").read_bytes() == antes


# --- Estados que o build não espera ---------------------------------------------------------------------------


def test_build_que_esquece_o_pib_ou_muda_a_copia_para(ligado, publicar, tmp_path):
    publicar()
    e = publicar(edicao_nova)
    coleta, mantidos, cat = coleta_com_serie()[0], e.anterior / "mantidos", catalogo.carregar()
    reprovadas = isoladas.ler_reprovadas(e.anterior / "coleta", cat)
    # Reprovou, e --pib não veio: as páginas ainda saem da versão mantida, e não diferentes dos arquivos.
    site.construir(coleta, cat, tmp_path / "s0", execucao="2", reprovadas=reprovadas, mantidos=mantidos)
    assert arquivos(tmp_path / "s0") == e.site
    # O arquivo mantido mudou entre a conferência e o build.
    (mantidos / DO_PIB[0]).write_bytes((mantidos / DO_PIB[0]).read_bytes() + b" ")
    with pytest.raises(isoladas.ErroDeIsolamento, match="dados/pib/pib.json mudou entre a conferência com o manifesto e o build"):
        site.construir(coleta, cat, tmp_path / "s1", reprovadas=reprovadas, mantidos=mantidos, pib=tmp_path / "pib")
    assert not (tmp_path / "s1").exists()
    # Não reprovou, e o build não recebeu --pib: a base não some em silêncio.
    limpos = tmp_path / "limpos"
    isoladas.registrar(tmp_path, "coleta", {}, "agora")
    isoladas.manter(tmp_path, cat, tmp_path / "nao-existe.json", limpos, pedir=SiteNoAr(None))
    with pytest.raises(isoladas.ErroDeIsolamento, match=f"{BASE} não reprovou, e o build não gravou os arquivos dela"):
        site.construir(coleta, cat, tmp_path / "s2", mantidos=limpos)


def test_build_local_com_o_pib_reprovado_sai_sem_ele(ligado, tmp_path):
    reprovada = {BASE: {"erro": "ErroDeRede", "motivo": "x", "etapa": "coleta", "em": "agora"}}
    versao = site.construir(coleta_com_serie()[0], catalogo.carregar(), tmp_path / "s", reprovadas=reprovada, pib=tmp_path / "nao-existe")
    assert versao["isoladas"][BASE]["situacao"] == "fora" and "build local" in versao["isoladas"][BASE]["porque"] and "pib" not in versao


def test_exigir_so_fala_do_pib_quando_ele_reprovou(tmp_path):
    for nome, valor in (("alcance", {"fontes": {}}), ("hospedagem", {"testes": {}}), ("leitor", {"ok": True})):
        (tmp_path / f"{nome}.json").write_text(json.dumps(valor), encoding="utf-8")
    registro = {"rotulo": "PIB dos Municípios", "situacao": "publicada", "arquivos": {}, "reprovada": None}
    (tmp_path / "publicado.json").write_text(json.dumps({"bases": {BASE: registro}}), encoding="utf-8")
    assert manifesto.falhas(tmp_path) == []


# --- Workflows ------------------------------------------------------------------------------------------------


def test_medicao_do_pib_e_manual_so_le_e_so_sobe_o_resumo():
    texto = (RAIZ / ".github" / "workflows" / "pib-medicao.yml").read_text(encoding="utf-8")
    w = yaml.safe_load(texto)
    assert w[True] == {"workflow_dispatch": None}                     # o YAML lê a chave "on" como true
    assert w["permissions"] == {"contents": "read"} and w["concurrency"] == {"group": "pib-medicao", "cancel-in-progress": False}
    (job,) = w["jobs"].values()
    assert job["timeout-minutes"] == 15 and job["runs-on"] == "ubuntu-latest" and "permissions" not in job
    comandos = "\n".join(p.get("run", "") for p in job["steps"])
    assert "pip install -r requirements.txt" in comandos and "requirements-sih" not in texto
    assert "python -m pipeline coletar --saida build/coleta --anterior manifesto/ibge.json" in comandos
    assert "python -m pipeline.pib coletar --municipios build/coleta/ibge.json --saida build/pib\n" in comandos
    # Não publica, não escreve no repositório, não usa segredo, e uma coleta reprovada deixa a execução vermelha.
    for proibido in ("deploy-pages", "upload-pages", "git push", "gh release", "secrets.", "github.token", "continue-on-error", "--isolar build", "${{"):
        assert proibido not in texto, proibido
    (artefato,) = [p for p in job["steps"] if "upload-artifact" in p.get("uses", "")]
    assert artefato["with"] == {"name": "pib-medicao", "path": "build/pib/pib.json", "if-no-files-found": "error", "retention-days": 30}


def test_publicar_isola_a_coleta_do_pib_antes_de_manter():
    passos = yaml.safe_load((RAIZ / ".github" / "workflows" / "publicar.yml").read_text(encoding="utf-8"))["jobs"]["construir"]["steps"]
    comandos = [p.get("run", "") for p in passos]
    onde = lambda trecho: next(i for i, c in enumerate(comandos) if trecho in c)
    assert onde("pipeline coletar") < onde("pipeline.pib coletar") < onde("pipeline manter") < onde("pipeline construir")
    # A pasta de --isolar é a que manter e construir leem.
    assert comandos[onde("pipeline.pib coletar")].endswith("--isolar build/coleta")
    assert all("--coleta build/coleta" in comandos[onde(c)] for c in ("pipeline manter", "pipeline construir"))
