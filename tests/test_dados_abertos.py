"""Os caminhos estáveis dos dados abertos: o que o build grava é o que a documentação promete, e o que já foi prometido não
muda de nome, de tipo nem de lugar. Coluna nova é permitida, desde que entre na documentação."""
import json
import re
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from pipeline import projeto, site
from test_populacao_por_ano import coleta_com_serie

RAIZ = Path(__file__).resolve().parent.parent
# O contrato com quem lê os arquivos fora do site. Só cresce: tirar ou mudar uma linha daqui quebra quem já usa o caminho, e a
# versão nova tem de sair em outro.
CONTRATO = {
    "dados/ibge/populacao.parquet": {"codigo": "string", "nome": "string", "uf": "string", "populacao_estimada": "int32", "populacao_censo_2022": "int32"},
    "dados/ibge/populacao_por_ano.parquet": {"codigo": "string", "ano": "int16", "populacao": "int32", "comparavel_desde": "int16"},
}
FICHA = "dados/ibge/populacao_por_ano.json"
CAMPOS_DA_FICHA = {"cruzamento", "metrica", "rotulo", "unidade", "arquivo", "colunas", "fonte", "coletado_em", "anos", "sem_dado", "quebras", "notas", "supressao"}
CHAVES = {"dados/ibge/populacao.parquet": ["codigo"], "dados/ibge/populacao_por_ano.parquet": ["codigo", "ano"]}
# Alimenta a busca do site. Não é prometido a ninguém.
INTERNOS = {"dados/municipios.json"}


@pytest.fixture(scope="module")
def publicado(tmp_path_factory):
    """O site como o catálogo de hoje manda publicar."""
    saida = tmp_path_factory.mktemp("dados-abertos") / "site"
    coleta, cat = coleta_com_serie()
    site.construir(coleta, cat, saida, execucao="1")
    return saida


@pytest.fixture(scope="module")
def secao():
    texto = (RAIZ / "docs/plano/arquitetura.md").read_text(encoding="utf-8")
    return re.search(r"### Dados abertos e caminhos estáveis\n(.*?)\n### ", texto, re.S)[1]


def esquema(pasta, caminho):
    return {c.name: str(c.type) for c in pq.read_schema(pasta / caminho)}


def test_o_que_foi_prometido_continua_no_lugar_com_o_mesmo_tipo(publicado):
    for caminho, colunas in CONTRATO.items():
        assert colunas.items() <= esquema(publicado, caminho).items(), caminho
        tabela = pq.read_table(publicado / caminho)
        assert tabela.group_by(CHAVES[caminho]).aggregate([]).num_rows == tabela.num_rows, f"{caminho}: chave repetida"
    ficha = json.loads((publicado / FICHA).read_text(encoding="utf-8"))
    assert CAMPOS_DA_FICHA <= set(ficha) and set(ficha["colunas"]) == set(esquema(publicado, "dados/ibge/populacao_por_ano.parquet"))


def test_ausencia_e_nula_e_nunca_zero(publicado):
    for caminho, coluna in (("dados/ibge/populacao.parquet", "populacao_censo_2022"), ("dados/ibge/populacao_por_ano.parquet", "populacao")):
        valores = pq.read_table(publicado / caminho)[coluna].to_pylist()
        assert None in valores and 0 not in valores, caminho


def test_a_documentacao_descreve_exatamente_as_colunas_gravadas(publicado, secao):
    for caminho in CONTRATO:
        nome = caminho.rsplit("/", 1)[1]
        tabela = re.search(rf"\*\*`{re.escape(nome)}`\*\*\n\n(.*?)\n\n", secao, re.S)[1]
        assert dict(re.findall(r"^\| `(\w+)` \| (\w+) \|", tabela, re.M)) == esquema(publicado, caminho), nome
    campos = re.search(r"\*\*`populacao_por_ano\.json`\*\*: (.*)", secao)[1]
    ficha = json.loads((publicado / FICHA).read_text(encoding="utf-8"))
    assert set(re.findall(r"`(\w+)`", campos)) == set(ficha)


def test_a_lista_de_caminhos_e_a_dos_arquivos_que_estao_no_ar(publicado, secao):
    """Base desligada não está na lista; a que for ligada reprova este teste até entrar nela."""
    no_ar = {p.relative_to(publicado).as_posix() for p in (publicado / "dados").rglob("*") if p.is_file()} - INTERNOS
    assert no_ar == {*CONTRATO, FICHA}
    assert set(re.findall(r"^\| `(dados/[^`]+)` \|", secao, re.M)) == no_ar
    leiame = (RAIZ / "README.md").read_text(encoding="utf-8")
    assert dict(re.findall(r"^\| \[`(dados/[^`]+)`\]\((\S+)\) \|", leiame, re.M)) == {c: projeto.SITE + c for c in no_ar}
    for texto in (secao, leiame):
        assert "publicacao: {site: false}" in texto
    for desligada in ("dados/sih", "dados/educacao", "dados/pib", "dados/agropecuaria", "dados/cnes", "dados/sim_sinasc", "dados/tse"):
        assert desligada not in secao
    # As colunas do README são as mesmas, na mesma ordem.
    for caminho in CONTRATO:
        linha = next(l for l in leiame.splitlines() if l.startswith(f"| [`{caminho}`]"))
        assert re.findall(r"`(\w+)`", linha.rsplit("|", 2)[1]) == list(esquema(publicado, caminho)), caminho
