# Comparação de eleições com o país e a votação fictícios de test_site_tse.
import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest
import test_site_tse
from conftest import catalogo_com_chave
from test_consulta import coleta_da_consulta, embutido, rodar_no_node
from test_site import jsonld, ler
from test_site_cnes import cnes_sintetico
from test_site_tse import DF, NORONHA, NOVO, SANTOS, tse_sintetico

from pipeline import buscadores, cnes, projeto, rede, site, site_consulta, site_tse, tse

pytestmark = pytest.mark.usefixtures("desligadas")
NOME = "comparecimento_presidente"
FICHA = f"dados/consulta/{NOME}.json"
ARQUIVO = f"dados/consulta/{NOME}.parquet"


@pytest.fixture(scope="module")
def publicado(tmp_path_factory, desligadas):
    raiz = tmp_path_factory.mktemp("consulta-tse")
    dados, cat = coleta_da_consulta(*[{"codigo": codigo, "nome": nome, "uf": uf, "uf_nome": estado,
                                      "populacao_estimada": 3200, "populacao_censo": 2800}
                                     for codigo, nome, uf, estado in [(DF, "Capital", "DF", "Distrito Federal"),
                                                                     (NORONHA, "Vila do Mar", "PE", "Pernambuco")]])

    def modificar(resumo):
        resumo["anos"]["2026"]["fontes"]["detalhe"]["last_modified"] = "Fri, 15 Jan 2027 02:30:00 GMT"
        resumo["anos"]["2024"]["fontes"]["partidos"]["last_modified"] = "Sat, 16 Jan 2027 02:30:00 GMT"

    casos = test_site_tse.casos

    def diferenciar(ano, detalhe, partidos):
        casos(ano, detalhe, partidos)
        # O mesmo município tem totais distintos por eleição, cargo e turno.
        for i, linha in enumerate(detalhe):
            if linha["CD_CARGO"] == test_site_tse.REGRAS["cargos"]["presidente"]["codigo"] and linha["NR_TURNO"] == 1:
                for coluna in ("QT_APTOS", "QT_COMPARECIMENTO", "QT_VOTOS", "QT_VOTOS_BRANCOS"):
                    linha[coluna] += ano - 2021 + i

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(test_site_tse, "casos", diferenciar)
        origem = tse_sintetico(raiz, modificar, ligado=True)
        mp.setattr(tse, "CATALOGO", raiz / "tse.yaml")
        mp.setattr(cnes, "CATALOGO", catalogo_com_chave("cnes.yaml", True, raiz))
        site.construir(dados, cat, raiz / "site", construtor=True, tse=origem, cnes=cnes_sintetico(raiz / "cnes"))
    return raiz / "site", origem


def test_ficha_origens_e_hashes(publicado):
    saida, origem = publicado
    ficha = json.loads(ler(saida, FICHA))
    resumo = json.loads(ler(origem, "tse.json"))
    c, = [c for c in embutido(saida)["cruzamentos_da_origem"] if c["base"] == tse.BASE]
    assert c["metricas"] == [NOME] and not c["mantida"]
    for campo, caminho in [("ficha", FICHA), ("parquet", ARQUIVO)]:
        bruto = (saida / caminho).read_bytes()
        assert c[campo + "_bytes"] == len(bruto) and c[campo + "_sha256"] == rede.sha256(bruto)
    assert ficha["parquet_sha256"] == c["parquet_sha256"] and ficha["parquet_bytes"] == c["parquet_bytes"]
    assert ficha["resumo"]["sha256"] == rede.sha256((origem / "tse.json").read_bytes())
    assert ficha["votacao"]["sha256"] == resumo["arquivos"]["votacao.parquet"]["sha256"]
    assert ficha["fonte"]["correspondencia"] == resumo["correspondencia"]["fonte"]
    assert ficha["fonte"]["licenca"] == resumo["base"]["licenca"]
    assert ficha["coletado_em"] == resumo["coletado_em"]
    assert set(ficha["anos"]) == {"2022", "2026"} and NOVO in ficha["anos"]["2022"]["sem_eleicao"]
    assert ficha["ausentes"] == ["5107925"] and "3550308" in ficha["fora_da_dtb"]
    for ano, item in ficha["anos"].items():
        assert item["data"] == resumo["anos"][ano]["turnos"]["1"]["data"]
        assert item.items() >= resumo["anos"][ano]["fontes"]["detalhe"].items()
    assert f"v=1&amp;p=m:{NOME};t:n,{SANTOS};p:2022,2026;g:barras" in ler(saida, f"municipio/{SANTOS}/index.html")
    assert NOME not in ler(saida, "municipio/5107925/index.html")
    assert pq.read_schema(saida / ARQUIVO).names == ["codigo", "ano", "comparecimento"]


def test_jsonld_e_sitemap_so_pelas_fontes_usadas(publicado):
    saida, _ = publicado
    dados = jsonld(ler(saida, "consulta/index.html"))
    buscadores.validar(dados, projeto.SITE + "consulta/")
    partes = [p for p in dados["hasPart"] if p["creator"]["name"] == "Tribunal Superior Eleitoral"]
    assert [p["temporalCoverage"] for p in partes] == ["2022", "2026"]
    for p in partes:
        assert p["temporalCoverage"] in p["isBasedOn"] and p["license"].endswith("/cc-by")
        assert p["distribution"]["contentUrl"].endswith(p["temporalCoverage"] + ".zip")
    assert {projeto.SITE + n for n in (FICHA, ARQUIVO)} <= {d["contentUrl"] for d in dados["distribution"]}
    assert dados["dateModified"] == "2027-01-15T02:30:00Z"
    assert ler(saida, "sitemap.xml").count("<lastmod>2027-01-15T02:30:00Z</lastmod>") == 1


def test_sem_construtor_local_ausente_e_desligada(tmp_path, publicado, monkeypatch):
    dados, cat = coleta_da_consulta()
    origem = publicado[1]
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    site.construir(dados, cat, tmp_path / "desligada", construtor=True)
    monkeypatch.setattr(tse, "CATALOGO", origem.parent / "tse.yaml")
    site.construir(dados, cat, tmp_path / "sem", construtor=False, tse=origem)
    site.construir(dados, cat, tmp_path / "local", construtor=True, tse_local=origem)
    site.construir(dados, cat, tmp_path / "ausente", construtor=True)
    for nome in ("sem", "desligada", "local", "ausente"):
        pasta = tmp_path / nome
        assert not (pasta / FICHA).exists() and not (pasta / ARQUIVO).exists()
        assert NOME not in ler(pasta, f"municipio/{SANTOS}/index.html")
        if nome != "sem":
            assert NOME not in embutido(pasta)["metricas"]


@pytest.mark.parametrize("arquivo", ["votacao.parquet", "tse.json", None])
def test_divergencia_ou_linha_perdida_para_o_build(tmp_path, publicado, monkeypatch, arquivo):
    origem = publicado[1]
    monkeypatch.setattr(tse, "CATALOGO", origem.parent / "tse.yaml")
    dados = site_tse.carregar(origem)
    destino = tmp_path / "dados/tse"
    site_tse.copiar(origem, destino, dados)
    if arquivo:
        alvo = destino / arquivo
        alvo.write_bytes(b"X" * alvo.stat().st_size)
    else:
        del dados.votacao[SANTOS][2022, 1, "presidente"]
    with pytest.raises(site_tse.ErroTse, match="diverge|inválido"):
        site_consulta.gravar_tse(dados, [], tmp_path, "dados/tse", "publicado")
    assert not (tmp_path / FICHA).exists()


def test_tela_e_leitor_real(publicado):
    rodar_no_node(Path(__file__).with_name("consulta-tse.test.cjs"), publicado[0])
