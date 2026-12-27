"""A educação como base isolada: se o INEP falha, o resto do site é publicado, ela fica com a versão que está no ar, e a execução
termina vermelha. Supressão, teste de dedução e comparação com a versão no ar nunca são isolados.

As execuções seguem o próprio publicar.yml: os passos são lidos dele, com as condições e os comandos, e rodam em sequência, com o
INEP, o site no ar e o cache do Actions trocados por falsos. Só a construção das tabelas é de mentira, porque precisa do numpy.
Aqui as bases partem todas desligadas, em cópias do catálogo, e os testes a ligam numa cópia. Sem rede e sem requirements-sih.txt.
"""
import ast
import functools
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from test_educacao_no_ar import arquivos, no_ar
from test_inep import CADEIA, HOJE, Inep, censo_v2_zip, censo_zip, escola, ideb_zip
from test_isoladas import SERIE, ler
from test_populacao_por_ano import coleta_com_serie
from test_site_educacao import _secao_educacao, educacao_sintetica

from pipeline import __main__ as cli
from pipeline import (agropecuaria, catalogo, cnes, educacao_no_ar, inep, inep_cliente, inpe, isoladas, pib, rede, siconfi, sim_sinasc, sim_sinasc_no_ar,
                      site, site_educacao, tse)

# Cada teste liga só a base de que precisa: todas partem desligadas, qualquer que seja a chave no repositório.
pytestmark = pytest.mark.usefixtures("desligadas")

RAIZ = Path(__file__).resolve().parent.parent
WORKFLOWS = RAIZ / ".github" / "workflows"
BASE, PASTA = "inep_educacao", "dados/educacao/"
SANTOS = "municipio/3548500/index.html"
ANOS = tuple(range(2019, 2026))
# Em 2021 uma das tabelas não passa no critério: a lista de arquivos é a da versão, e não uma fixa.
FORA_EM_2021 = {2021: {"censo_mun_rede_etapa": "valor oculto de 6%, acima de 5%"}}
DA_EDUCACAO = sorted(f"{PASTA}{n}" for n in ("educacao.json", "ideb.parquet", *(f"ano={a}/censo_mun_rede.parquet" for a in ANOS),
                                             *(f"ano={a}/censo_mun_rede_etapa.parquet" for a in ANOS if a != 2021)))
DE_2023 = "dados_abertos/microdados_censo_escolar_2023.zip"
DO_IDEB = "ideb/resultados/divulgacao_anos_finais_municipios_2025.zip"
SEMANA_SEGUINTE = {"coletado_em": "2026-12-20T00:51:00Z"}
CONSULTAR_SIM_SINASC = sim_sinasc_no_ar.consultar


# --- O INEP, as tabelas e o Publicar de mentira ----------------------------------------------------------------


class InepDoSite(Inep):
    """O INEP de test_inep, com escolas dos municípios do site de teste. `falhar` recebe (método, caminho) e pode levantar."""

    def __init__(self, pasta):
        pasta.mkdir()
        self.conteudo, self.last_modified, self.pedidos, self.ausentes = {}, {}, [], set()
        self.falhar = lambda metodo, caminho: None
        for item in inep.esperados(inep.carregar_regras()):
            destino = pasta / item["nome"]
            if item["base"] == "inep_ideb":
                ideb_zip(destino, item["etapa"], item["edicao"], [["SP", 3548500, "Santos", "Municipal", 4.1, 4.5, 4.6, 5.0, 5.2, 4.7]])
            else:
                linhas = [escola(item["ano"], "35000001", "3548500"), escola(item["ano"], "42000001", "4206504", "2")]
                censo_v2_zip(destino, item["ano"], linhas) if item["ano"] == 2025 else censo_zip(destino, item["ano"], linhas)
            self.conteudo[item["caminho"]], self.last_modified[item["caminho"]] = destino.read_bytes(), "Wed, 08 Jul 2026 12:22:27 GMT"

    def __call__(self, caminho, ctx, intermediario, metodo="HEAD", **opcoes):
        self.falhar(metodo, caminho)
        return super().__call__(caminho, ctx, intermediario, metodo=metodo, **opcoes)


def tabelas(pasta, mudar=lambda resumo: None, **opcoes):
    """Uma saída de `pipeline.educacao construir`, completa: as partições de test_site_educacao, com o que o catálogo diz delas."""
    educacao_sintetica(pasta, **{"anos": ANOS, "nao_publicados": FORA_EM_2021, "coletado_em": "2026-11-07T23:23:20Z"} | opcoes)
    resumo = ler(pasta / "educacao.json")
    resumo["tabelas"] = yaml.safe_load(site_educacao.CATALOGO.read_text(encoding="utf-8"))["tabelas"]
    resumo["fontes"] = {n.replace("2025.zip", "2025_.zip") if n.startswith("micro") else n: f for n, f in resumo["fontes"].items()}
    # Mais nova que as fontes do IBGE: é a educação que manda na data de cada página no sitemap.
    resumo["fontes"]["divulgacao_ensino_medio_municipios_2025.zip"]["last_modified"] = "Tue, 10 Nov 2026 12:00:00 GMT"
    mudar(resumo)
    (pasta / "educacao.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return pasta


class Parou(Exception):
    """Um passo do job terminou com erro: nada é publicado."""


def passos_do(job):
    return yaml.safe_load((WORKFLOWS / "publicar.yml").read_text(encoding="utf-8"))["jobs"][job]["steps"]


class Publicar:
    """Execuções seguidas do Publicar, cada uma com o site, o manifesto e o cache que as anteriores deixaram."""

    def __init__(self, raiz, monkeypatch, capsys):
        self.raiz, self.mp, self.capsys = raiz, monkeypatch, capsys
        self.numero, self.no_ar_dir, self.manifesto_dir, self.cache = 0, raiz / "vazio", None, {}
        self.no_ar_dir.mkdir(parents=True)
        self.inep = InepDoSite(raiz / "inep")
        intermediario = inep_cliente.carregar_intermediario(agora=HOJE)
        monkeypatch.setattr(inep_cliente, "carregar_intermediario", lambda: intermediario)
        monkeypatch.setattr(inep_cliente, "pedir", self.inep)
        self.consultar = educacao_no_ar.consultar

    # Um passo ---------------------------------------------------------------------------------------------------

    def _vale(self, condicao):
        """As condições que o job usa: comparações de saídas de passos, ligadas por &&. A saída de um passo pulado é vazia."""
        def uma(texto):
            passo, saida, sinal, valor = re.fullmatch(r"steps\.([\w-]+)\.outputs\.([\w-]+) (==|!=) '(\w*)'", texto).groups()
            return (self.saidas.get(passo, {}).get(saida, "") == valor) == (sinal == "==")
        return all(uma(t.strip()) for t in condicao.split("&&"))

    def _expressao(self, texto):
        return re.sub(r"\$\{\{ steps\.([\w-]+)\.outputs\.([\w-]+) \}\}", lambda m: self.saidas.get(m[1], {}).get(m[2], ""), texto)

    def _comando(self, linha, passo):
        """`python -m modulo argumentos [>> "$GITHUB_OUTPUT"]`, no próprio processo."""
        partes = shlex.split(linha.replace("$HOME", str(self.pasta / "casa").replace("\\", "/")))
        saida = partes[-2:] == [">>", "$GITHUB_OUTPUT"]
        assert partes[:2] == ["python", "-m"], linha
        modulos = {"pipeline": cli.main, "pipeline.inep": inep.main, "pipeline.pib": pib.main, "pipeline.agropecuaria": agropecuaria.main, "pipeline.cnes": cnes.main,
                   "pipeline.educacao_no_ar": educacao_no_ar.main, "pipeline.educacao": self._construir_tabelas,
                   "pipeline.sim_sinasc": sim_sinasc.main, "pipeline.sim_sinasc_no_ar": sim_sinasc_no_ar.main, "pipeline.tse": tse.main,
                   "pipeline.siconfi": siconfi.main, "pipeline.inpe": inpe.main}
        self.capsys.readouterr()
        codigo = modulos[partes[2]](partes[3:-2] if saida else partes[3:])
        texto = self.capsys.readouterr()
        self.log += texto.out + texto.err
        if codigo:
            raise Parou(f"{passo['name']}: {texto.out}{texto.err}")
        if saida:
            self.saidas.setdefault(passo["id"], {}).update(l.split("=", 1) for l in texto.out.splitlines())

    def _construir_tabelas(self, argumentos):
        assert argumentos == ["construir", "--cache", str(self.pasta / "casa").replace("\\", "/") + "/inep-cache", "--municipios", "build/coleta/ibge.json",
                              "--saida", "build/educacao", "--no-ar", "build/educacao-no-ar", "--exigir-programacao-linear"]
        # A coleta deixou no cache o que o catálogo espera, menos os anos que o manifesto diz que já foram ao ar.
        registro = ler(Path("manifesto/publicado.json"))["bases"].get(BASE) or {}
        publicados = " ".join(registro.get("arquivos") or (registro.get("ultima_publicada") or {}).get("arquivos") or [])
        esperados = {i["nome"] for i in inep.esperados(inep.carregar_regras()) if f"/ano={i.get('ano')}/" not in publicados}
        assert set(ler(Path(argumentos[2]) / "indice.json")) == {p.name for p in Path(argumentos[2]).iterdir()} - {"indice.json"} == esperados
        self.versao_anterior = educacao_no_ar.pasta_no_ar(Path("build/educacao-no-ar"))
        codigo = self.construir(Path("build/educacao"))
        return codigo if isinstance(codigo, int) else 0

    def _cache(self, passo):
        chave, pasta = self._expressao(passo["with"]["key"]), self.pasta / "casa" / "inep-cache"
        if "/save@" in passo["uses"]:
            self.cache[chave] = arquivos(pasta)
            return
        achada = chave if chave in self.cache else next((c for c in self.cache if c.startswith(passo["with"]["restore-keys"])), None)
        for nome, dados in (self.cache[achada] if achada else {}).items():
            pasta.mkdir(parents=True, exist_ok=True)
            (pasta / nome).write_bytes(dados)
        self.saidas[passo["id"]] = {"cache-hit": "true" if achada == chave else ""}

    # Uma execução -----------------------------------------------------------------------------------------------

    def __call__(self, falhar=None, construir=None, trocas=None, coleta=None):
        """`falhar` é o que o INEP faz de errado, `construir`, o que o passo das tabelas grava, e `trocas`, o que o site no ar
        responde no lugar de um arquivo."""
        self.numero += 1
        self.pasta, self.saidas, self.log, self.rodaram, self.versao_anterior = self.raiz / str(self.numero), {}, "", [], None
        (self.pasta / "build" / "coleta").mkdir(parents=True)
        shutil.copytree(self.manifesto_dir, self.pasta / "manifesto") if self.manifesto_dir else (self.pasta / "manifesto").mkdir()
        if not self.manifesto_dir:
            (self.pasta / "manifesto" / "publicado.json").write_text('{"bases": {}}', encoding="utf-8")
        self.mp.chdir(self.pasta)
        dados = coleta_com_serie()[0] | (coleta or {})
        Path("build/coleta/ibge.json").write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
        isoladas.registrar(Path("build/coleta"), "coleta", {}, dados["coletado_em"])
        self.inep.falhar, self.construir = falhar or (lambda metodo, caminho: None), construir or tabelas
        self.inep.pedidos.clear()
        self.site_no_ar = no_ar(self.no_ar_dir, trocas=trocas)
        self.mp.setattr(rede, "pedir", self.site_no_ar)
        self.mp.setattr(educacao_no_ar, "consultar", functools.partial(self.consultar, pedir=self.site_no_ar))
        self.mp.setattr(sim_sinasc_no_ar, "consultar", functools.partial(CONSULTAR_SIM_SINASC, pedir=self.site_no_ar))
        passos = passos_do("construir")
        primeiro = next(i for i, p in enumerate(passos) if p.get("id") == "pib")
        for passo in passos[primeiro:next(i for i, p in enumerate(passos) if "upload-pages" in p.get("uses", ""))]:
            if "if" in passo and not self._vale(passo["if"]):
                continue
            self.rodaram.append(passo["name"])
            run = passo.get("run", "").replace("\\\n", " ")
            if "actions/cache/" in passo.get("uses", ""):
                self._cache(passo)
            elif "sha256sum" in run:
                self.saidas[passo["id"]] = {"chave": f"inep-v1-{rede.sha256(Path('build/inep/remoto.json').read_bytes())}"}
            elif passo["name"] == "Site":
                linha = next(l for l in run.splitlines() if "pipeline construir" in l).replace('"$EXECUCAO"', str(self.numero))
                for nome in ("educacao", "pib", "agropecuaria", "cnes", "sim_sinasc", "tse", "siconfi", "inpe"):
                    ligada = self._expressao(passo["env"][f"PUBLICAR_{nome.upper()}"]) == "true"
                    linha = linha.replace(f'"${{{nome}[@]}}"', f"--{nome.replace('_', '-')} build/{nome}" if ligada else "")
                self._comando(linha, passo)
            elif not run.startswith("pip install"):
                for linha in ([" ".join(run.split())] if "\npython" not in run else run.strip().splitlines()):
                    self._comando(linha, passo)
        for nome, valor in (("alcance", {"fontes": {}}), ("hospedagem", {"testes": {}}), ("leitor", {"ok": True})):
            Path(f"build/coleta/{nome}.json").write_text(json.dumps(valor), encoding="utf-8")
        assert cli.main(["manifesto", "--coleta", "build/coleta", "--saida", "manifesto"]) == 0
        self.capsys.readouterr()
        self.codigo = cli.main(["exigir", "--coleta", "build/coleta"])
        self.erros = self.capsys.readouterr().out.strip().splitlines()
        self.site, self.registro = arquivos(self.pasta / "build" / "site"), ler(self.pasta / "manifesto" / "publicado.json")["bases"]
        self.no_ar_dir, self.manifesto_dir = self.pasta / "build" / "site", self.pasta / "manifesto"
        return self

    def pagina(self, caminho=SANTOS):
        return self.site[caminho].decode("utf-8")

    def reprovadas(self):
        return ler(self.pasta / "build" / "coleta" / "reprovadas.json")

    def da_educacao(self):
        return {n: d for n, d in self.site.items() if n.startswith(PASTA)}


@pytest.fixture(autouse=True)
def fora_do_ci(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)


@pytest.fixture
def publicar(tmp_path, monkeypatch, capsys):
    return Publicar(tmp_path / "execucoes", monkeypatch, capsys)


def copia_do_catalogo(tmp_path, nome, mudar):
    regras = yaml.safe_load((RAIZ / "catalogo" / nome).read_text(encoding="utf-8"))
    mudar(regras)
    caminho = tmp_path / f"copia-{len(list(tmp_path.iterdir()))}-{nome}"
    caminho.write_text(yaml.safe_dump(regras, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return caminho


@pytest.fixture
def ligada(tmp_path, monkeypatch):
    """O catálogo da educação com publicacao.site: true, só para o teste."""
    monkeypatch.setattr(educacao_no_ar, "CATALOGO", copia_do_catalogo(tmp_path, "educacao.yaml", lambda r: r["publicacao"].update(site=True)))


def fonte_da_educacao(html):
    return re.search(r'<section class="fonte__bloco" aria-labelledby="f-censo-escolar">.*?</section>\n<section.*?</section>', html, re.S)[0]


# --- As falhas da fonte ----------------------------------------------------------------------------------------


def sem_resposta(metodo, caminho):
    raise rede.ErroDeRede(f"https://download.inep.gov.br/{caminho} não respondeu após 3 tentativas, com esperas de 2, 10 s (tls: reset em 121 ms)")


def cai_no_download(metodo, caminho):
    if metodo == "GET" and caminho == DO_IDEB:
        sem_resposta(metodo, caminho)


def certificado(metodo, caminho):
    raise inep_cliente.ErroDeCertificado("a cadeia do INEP não fecha: o servidor passou a usar outro intermediário")


class Alterar:
    """Falha de contrato de verdade: o INEP passa a servir outro conteúdo, ou nenhum, num dos arquivos."""

    def __init__(self, acao):
        self.acao = acao

    def __call__(self, publicar, tmp_path):
        publicar.inep.last_modified = dict(publicar.inep.last_modified)
        self.acao(publicar.inep, tmp_path)


def some_da_origem(origem, tmp_path):
    origem.ausentes = {DO_IDEB}


def planilha_estragada(origem, tmp_path):
    origem.mudar(DO_IDEB, b"<html>em manutencao</html>")


def outro_ano_dentro(origem, tmp_path):
    origem.mudar(DE_2023, censo_zip(tmp_path / "errado.zip", 2023, [escola(2022, "1", "3548500")]).read_bytes())


DECISOES = ["O catálogo manda publicar o PIB?", "O catálogo manda publicar a agropecuária?", "O catálogo manda publicar o CNES?",
            "O catálogo manda publicar as eleições?", "O catálogo manda publicar as finanças públicas?", "O catálogo manda publicar o desmatamento e os focos?",
            "O catálogo manda publicar a educação?"]
CONSULTA = [*DECISOES, "Educação: consulta ao INEP"]
COLETA = [*CONSULTA, "Educação: chave do cache do INEP", "Educação: cache do INEP", "Educação: coleta do INEP e contrato"]
FIM = ["O catálogo manda publicar o SIM e o SINASC?", "Versão no ar das bases reprovadas", "Site"]
FALHAS = [
    (sem_resposta, "ErroDeRede", "consulta ao INEP", "https://download.inep.gov.br/ideb/resultados/divulgacao_anos_iniciais_municipios_2025.zip não respondeu"),
    (cai_no_download, "ErroDeRede", "coleta do INEP", f"https://download.inep.gov.br/{DO_IDEB} não respondeu"),
    (certificado, "ErroDeCertificado", "consulta ao INEP", "a cadeia do INEP não fecha"),
    (Alterar(some_da_origem), "ErroDeContrato", "consulta ao INEP", "1 arquivo(s) que catalogo/inep.yaml espera respondem 404"),
    (Alterar(planilha_estragada), "ErroDeContrato", "coleta do INEP", "divulgacao_anos_finais_municipios_2025.zip: não é um .zip"),
]


def rodar_com(publicar, falha, tmp_path, **opcoes):
    """Uma execução com a falha. Quando ela já baixou tudo antes, o cache não a esconde: a origem mudou."""
    if isinstance(falha, Alterar):
        falha(publicar, tmp_path)
        return publicar(**opcoes)
    if falha is cai_no_download:
        publicar.cache.clear()
    return publicar(falhar=falha, **opcoes)


# --- Desligada: nada muda --------------------------------------------------------------------------------------


def test_com_a_publicacao_desligada_nada_da_educacao_roda_nem_e_registrado(publicar, tmp_path, capsys):
    cat = catalogo.carregar()
    assert educacao_no_ar.isolada(educacao_no_ar.carregar_regras()) == {} and isoladas.bases(cat) == cat["isoladas"]
    e = publicar(falhar=sem_resposta)
    assert e.rodaram == [*DECISOES, *FIM] and e.saidas["educacao"] == {"publicar": "false"}
    assert (e.codigo, e.erros, list(e.registro), e.inep.pedidos, e.site_no_ar.pedidos) == (0, [], ["ibge_pop_ano"], [], [])
    # O site é, byte a byte, o que sai sem o mecanismo.
    site.construir(coleta_com_serie()[0], cat, tmp_path / "direto", execucao="1")
    assert e.site == arquivos(tmp_path / "direto") and not [n for n in e.site if "educacao" in n] and "Educação" not in e.pagina()
    # --isolar não registra o que não pode ser isolado, e uma reprovação da educação não é aceita pelos passos seguintes.
    coleta = tmp_path / "coleta"
    assert inep.main(["consultar", "--saida", str(tmp_path / "inep"), "--isolar", str(coleta)]) == 1
    assert "::error title=INEP, ErroDeRegras::--isolar só vale com publicacao: {site: true}" in capsys.readouterr().out
    assert not coleta.exists() and e.inep.pedidos == []
    isoladas.registrar(coleta, "coleta", {BASE: {"erro": "x", "motivo": "y"}}, "agora")
    with pytest.raises(isoladas.ErroDeIsolamento, match="não estão em isoladas no catálogo"):
        isoladas.ler_reprovadas(coleta, cat)
    # Desligada, ela não segue, com reprovação ou sem.
    for reprovadas in ({BASE: {"erro": "x", "motivo": "y"}}, {}):
        isoladas.registrar(coleta, "coleta", reprovadas, "agora")
        assert educacao_no_ar.main(["segue", "--coleta", str(coleta)]) == 0 and capsys.readouterr().out.splitlines() == ["segue=false"]


# --- Ligada ----------------------------------------------------------------------------------------------------


def test_publicacao_normal_registra_todos_os_arquivos_com_sha256(ligada, publicar):
    e = publicar()
    assert (e.codigo, e.erros, e.reprovadas(), e.versao_anterior) == (0, [], {}, None)
    item = e.registro[BASE]
    assert (item["rotulo"], item["situacao"], item["execucao"], item["reprovada"]) == ("Educação", "publicada", "1", None)
    assert sorted(item["arquivos"]) == sorted(e.da_educacao()) == DA_EDUCACAO and len(DA_EDUCACAO) == 15
    assert item["arquivos"] == {n: {"sha256": rede.sha256(d), "bytes": len(d)} for n, d in e.da_educacao().items()}
    assert '<h2 id="educacao">' in e.pagina() and e.registro["ibge_pop_ano"]["situacao"] == "publicada"
    # A seguinte recebe esta como versão no ar, só pergunta pelo Ideb, não baixa nada do INEP e pode ter outra lista de arquivos.
    e = publicar(construir=lambda pasta: tabelas(pasta, nao_publicados={}))
    assert e.versao_anterior is not None and [m for m, c in e.inep.pedidos if c.startswith("ideb/")] == ["HEAD"] * 3 == [m for m, _ in e.inep.pedidos]
    assert e.registro[BASE]["execucao"] == "2" and len(e.registro[BASE]["arquivos"]) == 16
    # O cache passa a ser só o do Ideb: é guardado uma vez, com a chave nova, e daí em diante vale.
    assert "Educação: guardar o cache do INEP" in e.rodaram and sorted(map(len, e.cache.values())) == [4, 11]
    assert "Educação: guardar o cache do INEP" not in publicar().rodaram


def todos_os_anos_mudam(origem, tmp_path):
    """Um some, outro vem com outro ano dentro, outro nem é um .zip, e os demais são regravados."""
    outro_ano_dentro(origem, tmp_path)
    dos_anos = sorted(c for c in origem.conteudo if c.startswith("dados_abertos/") and c != DE_2023)
    origem.ausentes = {dos_anos[0]}
    for caminho in dos_anos[1:]:
        origem.mudar(caminho, b"nao e um zip")


@pytest.mark.parametrize("guardado", [True, False], ids=["com_cache", "sem_cache"])
def test_o_que_o_inep_faz_com_um_ano_publicado_nao_reprova_nada(guardado, ligada, publicar, tmp_path):
    publicar()
    if not guardado:
        publicar.cache.clear()
    e = rodar_com(publicar, Alterar(todos_os_anos_mudam), tmp_path)
    assert (e.codigo, e.erros, e.reprovadas(), e.registro[BASE]["situacao"]) == (0, [], {}, "publicada")
    assert all(c.startswith("ideb/") for _, c in e.inep.pedidos)


def test_so_o_ano_novo_e_pedido_e_ele_ainda_pode_reprovar(ligada, publicar, tmp_path):
    ate_2024 = lambda pasta: tabelas(pasta, anos=ANOS[:-1])
    publicar(construir=ate_2024)
    publicar.cache.clear()
    e = publicar()
    do_censo = [(m, c) for m, c in e.inep.pedidos if not c.startswith("ideb/")]
    assert do_censo == [(m, "dados_abertos/microdados_censo_escolar_2025_.zip") for m in ("HEAD", "GET")] and e.codigo == 0
    # De novo a versão até 2024, e o arquivo de 2025 fora do contrato: a base fica com a que está no ar.
    publicar.numero, publicar.no_ar_dir, publicar.manifesto_dir = 10, publicar.raiz / "1/build/site", publicar.raiz / "1/manifesto"
    publicar.inep.mudar("dados_abertos/microdados_censo_escolar_2025_.zip", b"nao e um zip")
    e = publicar()
    assert e.registro[BASE]["situacao"] == "mantida" and e.reprovadas()[BASE]["motivo"].startswith("microdados_censo_escolar_2025_.zip")


def test_inep_fora_do_ar_na_primeira_execucao_com_a_versao_de_hoje_mantem_a_base(ligada, publicar):
    """A que está no ar em 27/12/2026 não diz quando cada ano foi coletado. Ela não sai do site por isso, e a data é a do manifesto."""
    publicar(construir=lambda pasta: tabelas(pasta, coletado_em=None))
    antes = publicar.da_educacao()
    e = publicar(falhar=sem_resposta, coleta=SEMANA_SEGUINTE)
    assert e.registro[BASE]["situacao"] == "mantida" and e.da_educacao() == antes
    fonte = fonte_da_educacao(e.pagina())
    assert "coletados em 07/11/2026 (2019, 2020, 2021, 2022, 2023, 2024, 2025). O ano já publicado não é mais atualizado aqui" in fonte
    assert "20/12/2026" not in fonte


@pytest.mark.parametrize("falhar", [None, sem_resposta], ids=["inep_responde", "inep_fora_do_ar"])
def test_ano_publicado_que_saiu_do_catalogo_para_o_job(falhar, ligada, publicar, tmp_path, monkeypatch):
    """Com o INEP respondendo ou não: tirar a base do site por isso deixaria os anos congelados sem de onde sair."""
    publicar()
    certo, copia = inep.carregar_regras, copia_do_catalogo(tmp_path, "inep.yaml", lambda r: r["bases"]["inep_censo_escolar"]["anos"].remove(2019))
    monkeypatch.setattr(inep, "carregar_regras", lambda: certo(copia))
    no_ar_antes = publicar.no_ar_dir
    with pytest.raises(Parou, match="ErroDeRegras::catalogo/inep.yaml: 2019 já foi ao ar e saiu de inep_censo_escolar.anos"):
        publicar(falhar=falhar)
    assert publicar.inep.pedidos == [] and publicar.reprovadas() == {} and not (publicar.pasta / "build" / "site").exists()
    # A conferência da cópia mantida também para, em vez de tirar a base do site.
    with pytest.raises(inep.ErroDeRegras, match="devolva o ano à lista"):
        isoladas.bases(catalogo.carregar())[BASE]["conferir"](no_ar_antes)


@pytest.mark.parametrize("falha, erro, etapa, motivo", FALHAS)
def test_falha_do_inep_mantem_a_versao_que_esta_no_ar(falha, erro, etapa, motivo, ligada, publicar, tmp_path):
    antes = publicar()
    site_antes, registro_antes, cache_antes = antes.site, antes.registro[BASE], dict(antes.cache)
    e = rodar_com(publicar, falha, tmp_path, coleta=SEMANA_SEGUINTE)
    # Nada da educação roda depois da falha: nem a versão no ar, nem as tabelas. E o cache pela metade não é guardado.
    assert e.rodaram == [*(CONSULTA if etapa == "consulta ao INEP" else COLETA), *FIM]
    assert e.cache == ({} if falha is cai_no_download else cache_antes)
    assert (e.reprovadas()[BASE]["erro"], e.reprovadas()[BASE]["etapa"]) == (erro, etapa) and e.reprovadas()[BASE]["motivo"].startswith(motivo)
    assert f"::warning title=Base reprovada: {BASE}::{motivo}" in e.log
    # Os arquivos vêm do site, um pedido para cada um do manifesto, e vão para o novo iguais byte a byte.
    assert sorted(u.split("?manter=")[0].split(PASTA)[1] for u, _ in e.site_no_ar.pedidos) == [n.removeprefix(PASTA) for n in DA_EDUCACAO]
    assert e.da_educacao() == {n: d for n, d in site_antes.items() if n.startswith(PASTA)} and len(e.da_educacao()) == 15
    # As páginas são desenhadas com eles. A data da coleta é a da versão, e não a desta execução.
    pagina_antes = site_antes[SANTOS].decode("utf-8")
    assert _secao_educacao(e.pagina()) == _secao_educacao(pagina_antes) and fonte_da_educacao(e.pagina()) == fonte_da_educacao(pagina_antes)
    assert "coletados em 07/11/2026" in fonte_da_educacao(e.pagina()) and "20/12/2026" not in fonte_da_educacao(e.pagina())
    assert json.loads(e.site["versao.json"])["educacao"] == "mantida como estava no site, com os arquivos em dados/educacao"
    assert e.site["sitemap.xml"] == site_antes["sitemap.xml"] and b"<lastmod>2026-11-10" in e.site["sitemap.xml"]
    item = e.registro[BASE]
    assert (item["situacao"], item["arquivos"], item["execucao"], item["coletado_em"]) == ("mantida", registro_antes["arquivos"], "1", registro_antes["coletado_em"])
    # O resto não reprova junto, e a execução fica vermelha com uma linha só, que diz o que houve e o que foi ao ar.
    assert e.registro["ibge_pop_ano"]["situacao"] == "publicada" and e.registro["ibge_pop_ano"]["execucao"] == "2" and e.codigo == 1
    assert e.erros == [f"::error::Educação ({BASE}) reprovou na {etapa}, e o resto do site foi publicado; o site saiu com a versão anterior "
                       f"dela, coletada em 07/11/2026, igual byte a byte à registrada no manifesto. Motivo: {item['reprovada']['motivo']}"]


def test_falha_que_se_repete_mantem_a_mesma_versao_e_a_volta_e_comparada_com_ela(ligada, publicar):
    primeira = publicar().da_educacao()
    for _ in range(2):
        assert publicar(falhar=sem_resposta).registro[BASE]["execucao"] == "1" and publicar.codigo == 1
    e = publicar()
    # Os anos da volta saem da versão que nunca saiu do ar.
    assert (e.codigo, e.registro[BASE]["situacao"], e.registro[BASE]["execucao"]) == (0, "publicada", "4")
    assert {n: d for n, d in arquivos(e.versao_anterior if e.versao_anterior.is_absolute() else e.pasta / e.versao_anterior).items()
            if n != "estado.json"} == {n.removeprefix(PASTA): d for n, d in primeira.items()}


def test_cadeia_que_nao_termina_em_raiz_tambem_e_falha_da_fonte(ligada, publicar, monkeypatch):
    monkeypatch.setattr(inep_cliente, "pedir", lambda *a, **o: publicar.inep(*a, **o) | {"cadeia": CADEIA[:2]})
    e = publicar()
    assert e.reprovadas()[BASE]["erro"] == "ErroDeCertificado" and "que não é raiz" in e.reprovadas()[BASE]["motivo"]
    assert e.registro[BASE]["situacao"] == "fora" and e.codigo == 1


@pytest.mark.parametrize("falha", [sem_resposta, Alterar(outro_ano_dentro)])
def test_falha_na_primeira_publicacao_deixa_o_site_sem_a_educacao(falha, ligada, publicar, tmp_path):
    e = rodar_com(publicar, falha, tmp_path)
    # O site é, byte a byte, o que sairia sem educação nenhuma, e nada é pedido ao que está no ar.
    site.construir(coleta_com_serie()[0], catalogo.carregar(), tmp_path / "sem", execucao="1")
    assert e.site == arquivos(tmp_path / "sem") and e.site_no_ar.pedidos == [] and set(SERIE) <= set(e.site)
    item = e.registro[BASE]
    assert (item["situacao"], item["ultima_publicada"]) == ("fora", None) and "arquivos" not in item and e.cache == {}
    assert e.codigo == 1 and len(e.erros) == 1 and e.erros[0].startswith(
        f"::error::Educação ({BASE}) reprovou na {item['reprovada']['etapa']}, e o resto do site foi publicado; o site saiu sem ela, porque o "
        "manifesto da última publicação não tem versão desta base no site. Motivo: ")


@pytest.mark.parametrize("trocas, porque", [
    ({f"{PASTA}ano=2024/censo_mun_rede.parquet": b"outro"}, "a cópia de dados/educacao/ano=2024/censo_mun_rede.parquet no site não confere com o manifesto"),
    ({f"{PASTA}ideb.parquet": 404}, "o site respondeu HTTP 404 para https://.*ideb.parquet"),
    ({f"{PASTA}educacao.json": rede.ErroDeRede("timeout")}, r"o site não respondeu para dados/educacao/educacao.json \(timeout\)"),
])
def test_copia_que_nao_confere_tira_a_educacao_e_nada_mais(trocas, porque, ligada, publicar):
    from conftest import resposta
    publicar()
    respostas = {n: v if isinstance(v, Exception) else resposta(b"Not Found", status=v) if isinstance(v, int) else resposta(v) for n, v in trocas.items()}
    e = publicar(falhar=sem_resposta, trocas=respostas)
    item = e.registro[BASE]
    assert item["situacao"] == "fora" and re.search(porque, item["porque"]) and item["ultima_publicada"]["execucao"] == "1"
    assert not e.da_educacao() and 'id="educacao"' not in e.pagina() and set(SERIE) <= set(e.site) and e.codigo == 1
    assert not arquivos(e.pasta / "build" / "mantidos").keys() - {"mantidas.json"}


@pytest.mark.parametrize("nome, mudar, porque", [
    ("educacao.yaml", lambda r: r["supressao"].update(k=10), "supressao.k diverge"),
    ("educacao.yaml", lambda r: r["supressao"]["criterio_publicacao"].update(valor_oculto_pct_max=3), "supressao.criterio_publicacao diverge"),
    ("educacao.yaml", lambda r: r["tabelas"]["ideb"]["ressalvas"].append("Outra."), "tabelas diverge de catalogo/educacao.yaml"),
    ("inep.yaml", lambda r: r["bases"]["inep_ideb"].update(edicao=2027, anos=[2019, 2021, 2023, 2025, 2027]),
     "catalogo/inep.yaml não lista mais divulgacao_anos_finais_municipios_2025.zip, "),
])
def test_versao_que_o_catalogo_de_hoje_nao_descreve_sai_do_site_sem_parar_o_resto(nome, mudar, porque, ligada, publicar, tmp_path, monkeypatch):
    publicar()
    monkeypatch.setattr(site_educacao, "CATALOGO" if nome == "educacao.yaml" else "CATALOGO_INEP", copia_do_catalogo(tmp_path, nome, mudar))
    e = publicar(falhar=sem_resposta)
    item = e.registro[BASE]
    assert item["situacao"] == "fora" and "não serve para a página de hoje" in item["porque"] and porque in item["porque"]
    assert not e.da_educacao() and not arquivos(e.pasta / "build" / "mantidos").keys() - {"mantidas.json"}
    assert e.codigo == 1 and "o site saiu sem ela" in e.erros[0] and e.registro["ibge_pop_ano"]["situacao"] == "publicada"


def test_ano_que_o_catalogo_ganhou_nao_tira_do_site_a_versao_de_antes(ligada, publicar, tmp_path, monkeypatch):
    """O dia em que o INEP publica um ano novo, com o servidor caindo: as páginas mostram os anos da versão que está no ar."""
    def com_2026(regras):
        censo = regras["bases"]["inep_censo_escolar"]
        censo["anos"].append(2026)
        censo["v2"]["anos"].append(2026)
    publicar()
    monkeypatch.setattr(site_educacao, "CATALOGO_INEP", copia_do_catalogo(tmp_path, "inep.yaml", com_2026))
    e = publicar(falhar=sem_resposta)
    assert e.registro[BASE]["situacao"] == "mantida" and "Censo Escolar (2019–2025)" in e.pagina()


@pytest.mark.parametrize("mudar, porque", [
    (lambda a: a.update({"dados/ibge/populacao.parquet": a[f"{PASTA}ideb.parquet"]}), "não são os que ela põe no site hoje"),
    (lambda a: a.update({f"{PASTA}../x.parquet": a[f"{PASTA}ideb.parquet"]}), "não são os que ela põe no site hoje"),
    (lambda a: a.pop(f"{PASTA}ano=2019/censo_mun_rede.parquet"), "faltam: ['ano=2019/censo_mun_rede.parquet']"),
    (lambda a: a.pop(f"{PASTA}educacao.json"), "falta educacao.json"),
])
def test_manifesto_com_outra_lista_de_arquivos_tira_a_educacao(mudar, porque, ligada, publicar):
    publicar()
    caminho = publicar.manifesto_dir / "publicado.json"
    registro = ler(caminho)
    mudar(registro["bases"][BASE]["arquivos"])
    caminho.write_text(json.dumps(registro), encoding="utf-8")
    e = publicar(falhar=sem_resposta)
    assert e.registro[BASE]["situacao"] == "fora" and porque in e.registro[BASE]["porque"] and not e.da_educacao()


# --- Uma vez publicada, nunca mais é a primeira ------------------------------------------------------------------


def test_educacao_que_saiu_do_site_nao_volta_como_primeira_publicacao(ligada, publicar, tmp_path, monkeypatch, desligadas):
    """Os anos congelados só existem nos arquivos da versão que saiu: coletá-los de novo daria uma segunda versão, e o job para."""
    from conftest import resposta
    publicar()
    publicar(falhar=sem_resposta, trocas={f"{PASTA}ideb.parquet": resposta(b"outro")})
    assert publicar.registro[BASE]["situacao"] == "fora"
    # Continua fora numa segunda falha, com a lembrança da versão que foi ao ar.
    assert publicar(falhar=sem_resposta).registro[BASE]["ultima_publicada"]["execucao"] == "1"
    para = r"versão no ar .*respondeu 404, mas publicado.json registra uma versão da educação que já foi ao ar \(execução 1, .*Não é a primeira"
    with pytest.raises(Parou, match="(?s)" + para):
        publicar()
    assert publicar.reprovadas() == {} and not (publicar.pasta / "build" / "site").exists() and not Path("build/educacao-no-ar").exists()
    # Desligar deixa o resto do site sair e não apaga a lembrança: ligada de novo, continua parando.
    ligado = educacao_no_ar.CATALOGO
    monkeypatch.setattr(educacao_no_ar, "CATALOGO", desligadas["educacao.yaml"])
    for _ in range(2):
        e = publicar()
        assert (e.codigo, e.erros) == (0, []) and not e.da_educacao()
        assert (e.registro[BASE]["situacao"], e.registro[BASE]["porque"]) == ("fora", "o catálogo não a publica mais")
        assert e.registro[BASE]["ultima_publicada"]["execucao"] == "1" and e.registro[BASE]["reprovada"] is None
    monkeypatch.setattr(educacao_no_ar, "CATALOGO", ligado)
    with pytest.raises(Parou, match="(?s)" + para):
        publicar()


def test_desligar_a_educacao_publicada_guarda_que_ela_ja_foi_ao_ar(ligada, publicar, monkeypatch, desligadas):
    arquivos_da_primeira = publicar().registro[BASE]["arquivos"]
    monkeypatch.setattr(educacao_no_ar, "CATALOGO", desligadas["educacao.yaml"])
    item = publicar().registro[BASE]
    assert item["situacao"] == "fora" and item["ultima_publicada"]["arquivos"] == arquivos_da_primeira


@pytest.mark.parametrize("conteudo", [None, "{", '{"outra": 1}', "[]"])
def test_manifesto_que_nao_se_le_nao_vira_primeira_publicacao(conteudo, tmp_path):
    manifesto = tmp_path / "publicado.json"
    if conteudo is not None:
        manifesto.write_text(conteudo, encoding="utf-8")
    vazio = tmp_path / "vazio"
    vazio.mkdir()
    with pytest.raises(educacao_no_ar.ErroNoAr, match="não deu para saber se a educação já foi publicada"):
        educacao_no_ar.consultar(tmp_path / "saida", educacao_no_ar.carregar_regras(), no_ar(vazio), manifesto=manifesto)
    assert not (tmp_path / "saida").exists()


# --- O que nunca é isolado --------------------------------------------------------------------------------------


@pytest.mark.parametrize("mensagem", ["ErroDeDeducao::2024: o teste de dedução não chegou a zero em 15 rodada(s) de reforço",
                                      "ErroDeVersoes::Versão no ar da educação, 2024: já revela 1 contagem",
                                      "ErroDeRegras::catalogo/educacao.yaml: versão 1"])
def test_falha_na_construcao_das_tabelas_para_tudo(mensagem, ligada, publicar):
    antes = publicar().pasta
    with pytest.raises(Parou, match="Educação: tabelas, com a versão no ar"):
        publicar(construir=lambda pasta: print(f"::error title=Educação, {mensagem}") or 1)
    # Nenhuma reprovação registrada, nem os passos seguintes: o site de antes continua no ar, inteiro.
    assert publicar.reprovadas() == {} and publicar.rodaram[-1] == "Educação: tabelas, com a versão no ar"
    assert not (publicar.pasta / "build" / "site").exists() and publicar.no_ar_dir == antes / "build" / "site"


def test_versao_no_ar_que_nao_se_consegue_consultar_para_tudo(ligada, publicar):
    publicar()
    with pytest.raises(Parou, match="Não consegui consultar a versão no ar da educação"):
        publicar(trocas={f"{PASTA}educacao.json": rede.ErroDeRede("timeout")})
    assert publicar.reprovadas() == {} and not (publicar.pasta / "build" / "site").exists()


def test_so_a_coleta_do_inep_usa_o_isolamento():
    """ErroDeVersoes, da versão no ar, é um ErroDeContrato: se passasse por isoladas.tentar, contaria como falha da fonte.
    Os módulos da supressão, do teste de dedução e da versão no ar não chamam nada do isolamento que registre reprovação."""
    chamam = {}
    for modulo in sorted((RAIZ / "pipeline").glob("*.py")):
        nomes = {no.func.attr for no in ast.walk(ast.parse(modulo.read_text(encoding="utf-8")))
                 if isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute) and isinstance(no.func.value, ast.Name) and no.func.value.id == "isoladas"}
        if nomes & {"tentar", "registrar"}:
            chamam[modulo.stem] = nomes & {"tentar", "registrar"}
    assert not {m for m in chamam if m.startswith(("educacao", "deducao", "supressao", "site"))} and "inep" in chamam
    assert "--isolar" not in (RAIZ / "pipeline" / "educacao.py").read_text(encoding="utf-8")
    assert isoladas.FALHAS_DE_FONTE == (inep.ErroDeContrato, rede.ErroDeRede)


@pytest.fixture
def coletar(ligada, publicar, tmp_path, capsys):
    """Os comandos do INEP com --isolar, um a um, com o que o build lhes passa."""
    coleta, saida = tmp_path / "coleta", tmp_path / "inep"
    coleta.mkdir()
    (coleta / "ibge.json").write_text(json.dumps(coleta_com_serie()[0]), encoding="utf-8")
    isoladas.registrar(coleta, "coleta", {"ibge_pop_ano": {"erro": "ErroDeRede", "motivo": "x"}}, "antes")

    def rodar(comando):
        mais = [] if comando == "consultar" else ["--remoto", str(saida / "remoto.json"), "--cache", str(tmp_path / "cache"),
                                                   "--municipios", str(coleta / "ibge.json")]
        codigo = inep.main([comando, "--saida", str(saida), "--isolar", str(coleta), *mais])
        return codigo, capsys.readouterr().out
    rodar.coleta, rodar.saida, rodar.inep = coleta, saida, publicar.inep
    return rodar


def test_erro_que_nao_e_da_fonte_para_e_nao_e_registrado(coletar, monkeypatch, tmp_path):
    antes, certo = (coletar.coleta / "reprovadas.json").read_bytes(), inep.carregar_regras
    # Regras que se contradizem.
    monkeypatch.setattr(inep, "carregar_regras", lambda: certo(copia_do_catalogo(tmp_path, "inep.yaml", lambda r: r.update(versao=2))))
    codigo, texto = coletar("consultar")
    assert codigo == 1 and "::error title=INEP, ErroDeRegras::" in texto
    monkeypatch.setattr(inep, "carregar_regras", certo)
    # O intermediário versionado, que é um arquivo do repositório, ainda que o erro seja de certificado.
    with monkeypatch.context() as m:
        m.setattr(inep_cliente, "carregar_intermediario", functools.partial(_levantar, inep_cliente.ErroDeCertificado("não é o intermediário conferido")))
        codigo, texto = coletar("consultar")
        assert codigo == 1 and "::error title=INEP, ErroDeCertificado::" in texto
    assert coletar("consultar")[0] == 0
    # A consulta de outro catálogo e a lista de municípios vazia são do build, ainda que o erro seja de contrato.
    remoto, ibge = (coletar.saida / "remoto.json").read_text(encoding="utf-8"), (coletar.coleta / "ibge.json").read_text(encoding="utf-8")
    (coletar.saida / "remoto.json").write_text('{"host": "outro", "arquivos": {}}', encoding="utf-8")
    codigo, texto = coletar("coletar")
    assert codigo == 1 and "remoto.json não corresponde a catalogo/inep.yaml" in texto
    (coletar.saida / "remoto.json").write_text(remoto, encoding="utf-8")
    (coletar.coleta / "ibge.json").write_text('{"municipios": []}', encoding="utf-8")
    codigo, texto = coletar("coletar")
    assert codigo == 1 and "lista de municípios vazia" in texto
    (coletar.coleta / "ibge.json").write_text(ibge, encoding="utf-8")
    # Erro do programa e, se um dia forem chamados dali, os da supressão, da versão no ar e do site, que são RuntimeError.
    with monkeypatch.context() as m:
        for erro in (KeyError("chave"), RuntimeError("o teste de dedução não chegou a zero"), educacao_no_ar.ErroNoAr("x"),
                     isoladas.ErroDeIsolamento("x"), site_educacao.ErroEducacao("x"), ValueError("x"), OSError("disco cheio")):
            m.setattr(inep, "coletar", functools.partial(_levantar, erro))
            if isinstance(erro, educacao_no_ar.ErroNoAr):
                assert coletar("coletar")[0] == 1
                continue
            with pytest.raises(type(erro)):
                coletar("coletar")
        m.setattr(educacao_no_ar, "CATALOGO", copia_do_catalogo(tmp_path, "educacao.yaml", lambda r: r["publicacao"].update(site="sim")))
        assert coletar("coletar") == (1, "::error title=INEP, ErroNoAr::catalogo/educacao.yaml: publicacao só aceita site, como true ou false\n")
    assert (coletar.coleta / "reprovadas.json").read_bytes() == antes


def _levantar(erro, *args, **opcoes):
    raise erro


def test_reprovacao_junta_com_as_outras_e_sai_quando_a_coleta_passa(coletar):
    assert coletar("consultar")[0] == 0 and (coletar.saida / "remoto.json").exists()
    coletar.inep.falhar = sem_resposta
    assert coletar("consultar")[0] == 0
    reprovadas = ler(coletar.coleta / "reprovadas.json")
    assert list(reprovadas) == ["ibge_pop_ano", BASE] and reprovadas["ibge_pop_ano"]["em"] == "antes"
    # A consulta que falha não deixa a de antes para a coleta usar.
    assert not (coletar.saida / "remoto.json").exists()
    with pytest.raises(FileNotFoundError):
        coletar("coletar")
    coletar.inep.falhar = lambda metodo, caminho: None
    assert coletar("consultar")[0] == 0 and coletar("coletar")[0] == 0
    assert list(ler(coletar.coleta / "reprovadas.json")) == ["ibge_pop_ano"] and (coletar.saida / "inep.json").exists()


def test_segue_precisa_do_registro_da_coleta(ligada, tmp_path, capsys):
    """Sem reprovadas.json não dá para saber se a coleta passou: nada em stdout, que vai para $GITHUB_OUTPUT, e o passo falha."""
    assert educacao_no_ar.main(["segue", "--coleta", str(tmp_path)]) == 1
    saida = capsys.readouterr()
    assert saida.out == "" and "reprovadas.json não existe" in saida.err
    isoladas.registrar(tmp_path, "coleta", {}, "agora")
    assert educacao_no_ar.main(["segue", "--coleta", str(tmp_path)]) == 0 and capsys.readouterr().out == "segue=true\n"


def test_build_que_esquece_a_educacao_ou_muda_os_arquivos_para(ligada, publicar, tmp_path):
    publicar()
    e = publicar(falhar=sem_resposta)
    coleta, mantidos, cat = coleta_com_serie()[0], e.pasta / "build" / "mantidos", catalogo.carregar()
    reprovadas = isoladas.ler_reprovadas(e.pasta / "build" / "coleta", cat)
    alvo = mantidos / PASTA / "ideb.parquet"
    alvo.write_bytes(alvo.read_bytes() + b" ")
    with pytest.raises(isoladas.ErroDeIsolamento, match="dados/educacao/ideb.parquet mudou entre a conferência com o manifesto e o build"):
        site.construir(coleta, cat, tmp_path / "s1", reprovadas=reprovadas, mantidos=mantidos, educacao=tmp_path / "nao-existe")
    assert not (tmp_path / "s1").exists()
    # Não reprovou, e o build não recebeu --educacao: ela não some em silêncio.
    limpos = tmp_path / "limpos"
    isoladas.registrar(tmp_path, "coleta", {}, "agora")
    isoladas.manter(tmp_path, cat, tmp_path / "nao-existe.json", limpos, pedir=None)
    with pytest.raises(isoladas.ErroDeIsolamento, match=f"{BASE} não reprovou, e o build não gravou os arquivos dela"):
        site.construir(coleta, cat, tmp_path / "s2", mantidos=limpos)
    # Arquivo na pasta dela que o educacao.json não lista: não vai para o manifesto sem que se saiba o que é.
    versao = tabelas(tmp_path / "raiz" / PASTA)
    listar = isoladas.bases(cat)[BASE]["listar"]
    assert sorted(listar(tmp_path / "raiz")) == DA_EDUCACAO and listar(tmp_path / "vazia") == []
    (versao / "extra.txt").write_text("x", encoding="utf-8")
    with pytest.raises(educacao_no_ar.ErroNoAr, match=r"a mais: \['extra.txt'\]"):
        listar(tmp_path / "raiz")


# --- Workflows -------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def medicao():
    return yaml.safe_load((WORKFLOWS / "inep-medicao.yml").read_text(encoding="utf-8"))


def test_medicao_das_tabelas_e_opcional_e_so_sobe_o_resumo(medicao):
    entradas = medicao[True]["workflow_dispatch"]["inputs"]                 # o YAML lê a chave "on" como true
    assert list(medicao[True]) == ["workflow_dispatch"] and list(entradas) == ["sem_cache", "construir_tabelas"]
    assert all((e["type"], e["default"]) == ("boolean", False) for e in entradas.values())
    (job,) = medicao["jobs"].values()
    assert medicao["permissions"] == {"contents": "read"} and "permissions" not in job and job["timeout-minutes"] == 60
    # Sem a opção, os passos são os de antes: só os das tabelas dependem dela.
    passos = {p.get("name"): p for p in job["steps"]}
    com_opcao = [n for n, p in passos.items() if "construir_tabelas" in str(p.get("if", ""))]
    assert com_opcao == ["Educação: dependências", "Educação: tabelas"] and all(passos[n]["if"] == "${{ inputs.construir_tabelas }}" for n in com_opcao)
    assert passos["Educação: dependências"]["run"] == "pip install -r requirements-sih.txt"
    assert [n for n, p in passos.items() if "requirements-sih" in p.get("run", "")] == ["Educação: dependências"]
    comando = " ".join(passos["Educação: tabelas"]["run"].replace("\\\n", " ").split())
    assert ('python -m pipeline.educacao construir --cache "$HOME/inep-cache" --municipios build/coleta/ibge.json --saida build/educacao '
            "--exigir-programacao-linear cp build/educacao/educacao.json build/inep-medicao/educacao.json") in comando
    assert "/usr/bin/time -v -o build/inep-medicao/tabelas_time.txt" in comando
    # A pasta do artefato só recebe o educacao.json: nenhum Parquet, e nenhuma cópia de pasta.
    (artefato,) = [p for p in job["steps"] if "upload-artifact" in p.get("uses", "")]
    assert artefato["with"]["path"] == "build/inep-medicao"
    copias = [" ".join(l.split()) for p in job["steps"] for l in p.get("run", "").splitlines() if re.match(r"\s*(cp|mv|rsync|ln) ", l)]
    assert copias == ["cp build/inep/remoto.json build/inep/consulta.json build/inep-medicao/", "cp build/inep/inep.json build/inep-medicao/",
                      "cp build/educacao/educacao.json build/inep-medicao/educacao.json"]
    comandos = "\n".join(p.get("run", "") for p in job["steps"])
    assert ".parquet" not in comandos and "--saida build/inep-medicao" not in comandos and "continue-on-error" not in json.dumps(job)
    for proibido in ("deploy-pages", "upload-pages", "git push", "gh release", "--isolar", "secrets."):
        assert proibido not in json.dumps(medicao), proibido


@pytest.mark.parametrize("opcao, com_tabelas", [("false", False), ("true", True), ("true", False)])
def test_resumo_da_medicao_traz_as_tabelas_so_com_a_opcao(opcao, com_tabelas, medicao, tmp_path):
    (passo,) = [p for p in medicao["jobs"]["medir"]["steps"] if p.get("name") == "Resumo"]
    script = passo["run"].split("<<'PY'\n")[1].rsplit("PY", 1)[0]
    pasta = tmp_path / "build" / "inep-medicao"
    pasta.mkdir(parents=True)
    (pasta / "inicio.txt").write_text("0", encoding="utf-8")
    (pasta / "coleta_time.txt").write_text("\tElapsed (wall clock) time (h:mm:ss or m:ss): 0:34.10\n\tMaximum resident set size (kbytes): 60000\n", encoding="utf-8")
    if com_tabelas:
        (pasta / "educacao.json").write_text(json.dumps({"publicavel": True, "arquivos": {"a": {"bytes": 10}, "b": {"bytes": 5}}}), encoding="utf-8")
        (pasta / "tabelas_time.txt").write_text("\tElapsed (wall clock) time (h:mm:ss or m:ss): 1:02:03\n\tMaximum resident set size (kbytes): 2048000\n", encoding="utf-8")
    ambiente = os.environ | {"TABELAS": opcao, "SEM_CACHE": "false", "CHAVE": "c", "ACERTO": "", "CHAVE_ACHADA": "",
                             "GITHUB_STEP_SUMMARY": str(tmp_path / "resumo.md"), "PYTHONUTF8": "1"}
    subprocess.run([sys.executable, "-"], input=script.encode("utf-8"), cwd=tmp_path, env=ambiente, check=True, capture_output=True)
    resumo, texto = ler(pasta / "resumo.json"), (tmp_path / "resumo.md").read_text(encoding="utf-8")
    assert resumo["coleta"]["s"] == 34.1 and ("| tabelas |" in texto) == ("tabelas" in resumo) == (opcao == "true")
    if com_tabelas:
        assert resumo["tabelas"] == {"s": 3723.0, "pico_rss_mb": 2000, "publicavel": True, "arquivos": 2, "bytes": 15}
    elif opcao == "true":
        assert resumo["tabelas"] == {"s": None, "pico_rss_mb": None, "publicavel": None, "arquivos": 0, "bytes": 0}


def test_no_publicar_so_a_consulta_e_a_coleta_sao_isoladas():
    passos = [p for p in passos_do("construir") if "--isolar" in p.get("run", "")]
    assert [p["name"] for p in passos] == ["PIB: coleta e contrato", "Agropecuária: coleta e contrato", "CNES: coleta e contrato",
                                           "TSE: coleta e contrato", "Siconfi: Release mensal", "INPE: coleta e contrato", "Educação: consulta ao INEP",
                                           "Educação: coleta do INEP e contrato",
                                           "SIM e SINASC: consulta ao DATASUS", "SIM e SINASC: coleta, supressão e ataque conjunto com a versão no ar"]
    assert all("--isolar build/coleta" in p["run"] and "continue-on-error" not in p for p in passos)
    # Nas duas da educação, o que decide os passos seguintes é lido logo depois, no mesmo passo.
    assert all(p["run"].strip().splitlines()[-1] == 'python -m pipeline.educacao_no_ar segue --coleta build/coleta >> "$GITHUB_OUTPUT"' for p in passos if p["name"].startswith("Educação"))
