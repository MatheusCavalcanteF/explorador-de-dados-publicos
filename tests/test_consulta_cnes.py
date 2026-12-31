"""Posição do CNES na consulta. Fontes e arquivos sintéticos, inclusive na leitura pelo navegador simulado."""
import hashlib
import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from conftest import catalogo_com_chave, codigos
from test_consulta import coleta_da_consulta, embutido, rodar_no_node
from test_site import jsonld, ler
from test_site_cnes import SEM_ATIVO, cnes_sintetico

from pipeline import buscadores, cnes, projeto, site, site_cnes, site_consulta

pytestmark = pytest.mark.usefixtures("desligadas")
FICHA = "dados/consulta/estabelecimentos.json"
ARQUIVO = "dados/cnes/estabelecimentos.parquet"


@pytest.fixture(scope="module")
def publicado(tmp_path_factory, desligadas):
    pasta = tmp_path_factory.mktemp("consulta-cnes")
    dados, cat = coleta_da_consulta({"codigo": SEM_ATIVO, "nome": "Vila do Campo", "uf": "MG", "uf_nome": "Minas Gerais",
                                    "populacao_estimada": 2300, "populacao_censo": 2200})
    origem = cnes_sintetico(pasta / "cnes")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(cnes, "CATALOGO", catalogo_com_chave("cnes.yaml", True, pasta))
        site.construir(dados, cat, pasta / "site", construtor=True, cnes=origem)
    return pasta / "site", origem


def test_posicao_sem_serie_sem_novo_parquet_e_sem_grupos(publicado):
    pasta, origem = publicado
    ficha = json.loads(ler(pasta, FICHA))
    cat = embutido(pasta)
    c = next(c for c in cat["cruzamentos_da_origem"] if c["base"] == cnes.BASE)
    assert c["metricas"] == ["estabelecimentos"] and c["tempo"] == "dia" and not c["mantida"]
    assert c["posicao_em"] == ficha["posicao_em"] == "2026-12-23"
    assert c["ficha"] == FICHA and c["arquivo"] == ficha["arquivo"] == ARQUIVO
    assert ficha["fonte"]["valores_desde"] == "2026-12-24T02:30:00Z"
    assert ficha["ausentes"] == ["5107925"] and "5300108" in ficha["fora_da_dtb"] and ficha["zeros"] == 1
    assert "anos" not in ficha and "anos" not in c and set(ficha["colunas"]) == {"codigo", "estabelecimentos"}
    assert [p.name for p in (pasta / "dados/consulta").iterdir()] == ["estabelecimentos.json"]
    bruto = (pasta / ARQUIVO).read_bytes()
    assert bruto == (origem / "estabelecimentos.parquet").read_bytes()
    assert c["parquet_sha256"] == ficha["parquet_sha256"] == hashlib.sha256(bruto).hexdigest()
    assert c["parquet_bytes"] == ficha["parquet_bytes"] == len(bruto)
    assert not any(campo in json.dumps(ficha) for campo in ("hospitalares", "unidades_basicas", "pronto_atendimento", "caps"))


def test_credito_licenca_e_distribuicao(publicado):
    pasta, _ = publicado
    dados = jsonld(ler(pasta, "consulta/index.html"))
    buscadores.validar(dados, projeto.SITE + "consulta/")
    parte, = [p for p in dados["hasPart"] if p["name"].startswith("Estabelecimentos de saúde ativos")]
    assert parte["temporalCoverage"] == "2026-12-23" and parte["creator"]["name"] == "Ministério da Saúde"
    assert parte["license"] == site_cnes.LICENCAS["cc-by"][1] and parte["citation"].endswith("(CNES)")
    assert {projeto.SITE + n for n in (FICHA, ARQUIVO)} <= {d["contentUrl"] for d in dados["distribution"]}


def test_sem_construtor_ou_com_base_desligada(tmp_path, publicado, monkeypatch):
    dados, cat = coleta_da_consulta()
    site.construir(dados, cat, tmp_path / "sem", construtor=True)
    assert "estabelecimentos" not in embutido(tmp_path / "sem")["metricas"]
    monkeypatch.setattr(cnes, "CATALOGO", catalogo_com_chave("cnes.yaml", True, tmp_path))
    site.construir(dados, cat, tmp_path / "sem-tela", construtor=False, cnes=publicado[1])
    assert (tmp_path / "sem-tela" / ARQUIVO).is_file()
    assert all(not (tmp_path / nome / FICHA).exists() for nome in ("sem", "sem-tela"))


def test_troca_entre_leitura_e_ficha_reprova(tmp_path, publicado):
    dados = site_cnes.carregar(publicado[1])
    destino = tmp_path / "dados/cnes"
    site_cnes.copiar(publicado[1], destino, dados)
    (destino / "estabelecimentos.parquet").write_bytes(b"x" * dados.arquivos["estabelecimentos.parquet"]["bytes"])
    with pytest.raises(site_cnes.ErroCnes, match="diverge"):
        site_consulta.gravar_cnes(dados, [], tmp_path, "dados/cnes", "publicado")
    assert not (tmp_path / FICHA).exists()


def test_tela_arquivos_e_conferencia_dos_5571_totais(publicado, tmp_path):
    valores = {c: [i % 311, 0, 0, 0, 0] for i, c in enumerate(codigos())}
    tabela = cnes.tabela_de_estabelecimentos(valores, cnes.carregar_regras())
    grande = tmp_path / "grande.parquet"
    pq.write_table(tabela, grande, compression="NONE")
    esperado = tmp_path / "esperado.json"
    esperado.write_text(json.dumps({c: v[0] for c, v in valores.items()}), encoding="utf-8")
    rodar_no_node(Path(__file__).with_name("consulta-cnes.test.cjs"), publicado[0], grande, esperado)
