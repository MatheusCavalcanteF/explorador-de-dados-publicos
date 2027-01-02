"""A busca em português é JavaScript: os testes e a avaliação dela rodam no Node, sem navegador e sem rede, com o catálogo que o
site publica e a lista real de municípios.

As taxas publicadas no README saem daqui: docs/medicoes/resultados/busca_portugues_f3.json é o que o avaliador dá para este
web/pergunta.js, e o CI falha se um dos dois mudar sem o outro. GRAVAR_AVALIACAO=1 grava o arquivo de novo.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import unicodedata
from collections import Counter
from pathlib import Path

import pytest

from pipeline import catalogo, site_agropecuaria, site_consulta, site_educacao, site_escolas, site_pib
from test_site import coleta
from test_site_agropecuaria import agro_sintetica
from test_site_educacao import educacao_sintetica
from test_site_pib import pib_sintetico

RAIZ = Path(__file__).resolve().parent.parent
ANOS = [*range(2013, 2022), 2024, 2025, 2026]
AVALIACAO = RAIZ / "docs/avaliacao"
RESULTADO = RAIZ / "docs/medicoes/resultados/busca_portugues_f3.json"
EM_USO = RAIZ / "docs/medicoes/resultados/busca_portugues_em_uso.json"  # a versão anterior, nas mesmas perguntas de teste
# Fixadas em docs/avaliacao/README.md antes de existir motor.
METAS = {"treino": {"acerto_pct": 95, "recusa_ou_desambiguacao_correta_pct": 95, "resposta_errada_pct": 0},
         "teste": {"acerto_pct": 85, "recusa_ou_desambiguacao_correta_pct": 90, "resposta_errada_pct": 2}}


@pytest.fixture(scope="module")
def insumos(tmp_path_factory):
    """Catálogo, ficha da população e séries sintéticas do PIB, da PPM e das escolas municipais no formato da página."""
    pasta = tmp_path_factory.mktemp("pergunta")
    (pasta / "catalogo.json").write_text(json.dumps(site_consulta.catalogo_publicado(catalogo.carregar()), ensure_ascii=False), encoding="utf-8")
    (pasta / "ficha.json").write_text(json.dumps({"cruzamento": "ibge_pop_ano", "anos": {str(a): {} for a in ANOS}}), encoding="utf-8")
    dados = site_pib.carregar(pib_sintetico(pasta / "origem"))
    pib = site_consulta.gravar_pib(dados, [{"codigo": codigo} for codigo in dados.municipios], pasta)
    (pasta / "pib.json").write_text(json.dumps(pib, ensure_ascii=False), encoding="utf-8")
    agro = site_agropecuaria.carregar(agro_sintetica(pasta / "agro"))
    ppm = site_consulta.gravar_ppm(agro, [{"codigo": codigo} for codigo in agro.pesquisas["ppm"].presentes], pasta)
    (pasta / "ppm.json").write_text(json.dumps(ppm, ensure_ascii=False), encoding="utf-8")
    educacao = site_educacao.carregar(educacao_sintetica(pasta / "dados/educacao", anos=tuple(range(2019, 2026))))
    escolas = site_escolas.gravar(educacao, coleta()["municipios"], pasta, "dados/educacao")
    (pasta / "escolas.json").write_text(json.dumps(escolas, ensure_ascii=False), encoding="utf-8")
    return pasta


def node(*argumentos):
    executavel = shutil.which("node")
    if executavel is None:
        if os.environ.get("CI") or os.environ.get("EXIGIR_SIH") == "1":
            pytest.fail("Node não encontrado: a busca em português não foi testada")
        pytest.skip("Node não instalado nesta máquina")
    # As regras passam por todos os municípios: cerca de meio minuto, e mais numa máquina ocupada. O prazo só pega travamento.
    r = subprocess.run([executavel, *map(str, argumentos)], capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert r.returncode == 0, r.stderr + r.stdout
    return r.stdout


def test_o_avaliador_nao_aceita_uma_metrica_no_lugar_de_outra():
    node("--input-type=module", "-e", """
        import assert from 'node:assert/strict';
        import { pontuar } from './ferramentas/avaliar_perguntas.mjs';
        const esperado = { metrica: 'pib', municipios: ['3548500'], de: '2020', ate: '2020', grafico: 'numero' };
        const q = { categoria: 'respondivel', esperado };
        const painel = { metrica: 'pib', territorio: { municipios: esperado.municipios }, grafico: 'numero',
          periodo: { de: '2020', ate: '2020' } };
        assert.equal(pontuar(q, { ok: true, painel }), 'acerto');
        for (const metrica of ['pib_per_capita', 'populacao_estimada']) {
          assert.equal(pontuar(q, { ok: true, painel: { ...painel, metrica } }), 'resposta_errada');
        }
        for (const [especie, outra] of [['bovinos', 'ovinos'], ['ovinos', 'bovinos']]) {
          const pergunta = { ...q, esperado: { ...esperado, metrica: especie } };
          assert.equal(pontuar(pergunta, { ok: true, painel: { ...painel, metrica: especie } }), 'acerto');
          assert.equal(pontuar(pergunta, { ok: true, painel: { ...painel, metrica: outra } }), 'resposta_errada');
        }
        const escolas = { ...q, esperado: { ...esperado, metrica: 'escolas_municipais' } };
        const painelDasEscolas = { ...painel, metrica: 'escolas_municipais' };
        assert.equal(pontuar(escolas, { ok: true, painel: painelDasEscolas }), 'acerto');
        for (const metrica of ['populacao_estimada', 'pib', 'pib_per_capita', 'bovinos', 'ovinos']) {
          assert.equal(pontuar(escolas, { ok: true, painel: { ...painel, metrica } }), 'resposta_errada');
          const outra = { ...q, esperado: { ...esperado, metrica } };
          assert.equal(pontuar(outra, { ok: true, painel: painelDasEscolas }), 'resposta_errada');
        }
    """)


def test_regras_da_busca_e_todos_os_municipios(insumos):
    node(RAIZ / "tests/pergunta.test.cjs", insumos / "catalogo.json", insumos / "ficha.json", insumos / "pib.json", insumos / "ppm.json",
         insumos / "escolas.json")


@pytest.fixture(scope="module")
def medicao(insumos):
    saida = insumos / "resultado.json"
    node(RAIZ / "ferramentas/avaliar_perguntas.mjs", "--catalogo", insumos / "catalogo.json", "--ficha", insumos / "ficha.json",
         "--pib", insumos / "pib.json", "--ppm", insumos / "ppm.json", "--escolas", insumos / "escolas.json",
         "--com-teste", "--saida", saida)
    if os.environ.get("GRAVAR_AVALIACAO") == "1":
        shutil.copyfile(saida, RESULTADO)
    return json.loads(saida.read_text(encoding="utf-8"))


def test_o_resultado_publicado_e_o_que_o_motor_de_hoje_da(medicao):
    assert json.loads(RESULTADO.read_text(encoding="utf-8")) == medicao, "a busca mudou: meça de novo e atualize o README"
    assert medicao["motor"]["sha256"] == hashlib.sha256((RAIZ / "web/pergunta.js").read_bytes()).hexdigest()


def test_as_metas_e_a_regra_de_aceite_fixadas_antes_da_medicao_continuam_valendo(medicao):
    texto = (AVALIACAO / "README.md").read_text(encoding="utf-8")
    linhas = {"acerto_pct": "Acerto, no mínimo", "recusa_ou_desambiguacao_correta_pct": "Recusa ou desambiguação correta, no mínimo", "resposta_errada_pct": "Resposta errada, no máximo"}
    for medida, linha in linhas.items():
        assert f"| {linha} | {METAS['treino'][medida]}% | {METAS['teste'][medida]}% |" in texto
    temas = {"f3", "pib", "ppm", "escolas"}
    assert set(medicao["conjuntos"]) == temas | {"bateria_de_novembro"}
    for nome, conjunto in medicao["conjuntos"].items():
        for parte, m in conjunto.items():
            meta = METAS[parte]
            assert m["resposta_errada_pct"] <= meta["resposta_errada_pct"], (nome, parte, m["falhas"])
            if parte == "teste" and nome in temas:
                continue  # As metas do teste são o alvo. O aceite é a comparação abaixo.
            assert m["acerto_pct"] >= meta["acerto_pct"], (nome, parte, m["falhas"])
            assert m["recusa_ou_desambiguacao_correta_pct"] >= meta["recusa_ou_desambiguacao_correta_pct"], (nome, parte, m["falhas"])
    em_uso = json.loads(EM_USO.read_text(encoding="utf-8"))
    assert em_uso["motor"]["sha256"] != medicao["motor"]["sha256"]
    for nome in temas:
        arquivo = f"{nome}_teste"
        perguntas = hashlib.sha256((AVALIACAO / f"perguntas_{arquivo}.json").read_bytes()).hexdigest()
        assert em_uso["perguntas_sha256"][arquivo] == medicao["perguntas_sha256"][arquivo] == perguntas, "as duas versões precisam das mesmas perguntas"
        antes, agora = em_uso["conjuntos"][nome]["teste"], medicao["conjuntos"][nome]["teste"]
        assert agora["acertos"] > antes["acertos"], (nome, antes["acertos"], agora["acertos"])
        assert agora["recusas_ou_desambiguacoes_corretas"] >= antes["recusas_ou_desambiguacoes_corretas"], (nome, agora["falhas"])


def test_os_conjuntos_sao_os_que_foram_registrados(medicao):
    """A bateria de novembro com o hash do compromisso; no treino e no teste novos, perguntas diferentes e todas as categorias."""
    declarado = re.search(r"\| SHA-256 \| `([0-9a-f]{64})` \|", (AVALIACAO / "compromisso.md").read_text(encoding="utf-8"))[1]
    assert hashlib.sha256((AVALIACAO / "perguntas_busca.csv").read_bytes()).hexdigest() == declarado
    assert {p: m["perguntas"] for p, m in medicao["conjuntos"]["bateria_de_novembro"].items()} == {"treino": 84, "teste": 36}
    totais = {"f3_treino": (768, 280, 488), "f3_teste": (32, 12, 20), "pib_treino": (890, 351, 551), "pib_teste": (40, 16, 24),
              "ppm_treino": (972, 429, 543), "ppm_teste": (50, 22, 28), "escolas_treino": (660, 289, 371), "escolas_teste": (50, 22, 28)}
    por_metrica = {"pib_treino": {"pib": 446, "pib_per_capita": 444}, "pib_teste": {"pib": 20, "pib_per_capita": 20},
                   "ppm_treino": {"bovinos": 486, "ovinos": 486}, "ppm_teste": {"bovinos": 25, "ovinos": 25},
                   "escolas_treino": {"escolas_municipais": 660}, "escolas_teste": {"escolas_municipais": 50}}
    partes = {p: json.loads((AVALIACAO / f"perguntas_{p}.json").read_text(encoding="utf-8"))["perguntas"] for p in totais}
    textos = [q["pergunta"].casefold() for lista in partes.values() for q in lista]
    assert len(textos) == len(set(textos)) == 6936
    for parte, lista in partes.items():
        assert tuple(sum(q["categoria"] == c for q in lista) for c in ("respondivel", "ambigua", "sem_resposta")) == totais[parte]
        nome, divisao = parte.split("_")
        assert medicao["conjuntos"][nome][divisao]["perguntas"] == len(lista)
        if parte in por_metrica:
            assert Counter(q["esperado"]["metrica"] for q in lista if q["categoria"] == "respondivel") == por_metrica[parte]
    # Os códigos do gabarito são de municípios que existem, e as opções das ambíguas, todos os de nome igual.
    municipios = json.loads((RAIZ / "tests/fixtures/municipios.json").read_text(encoding="utf-8"))
    # A busca ignora acentuação e apóstrofos, inclusive ao reunir homônimos.
    def chave(nome):
        texto = "".join(c for c in unicodedata.normalize("NFD", nome.lower()) if not unicodedata.combining(c))
        return re.sub("[^a-z0-9]+", " ", re.sub("['’`´]", "", texto)).strip()

    nomes = {codigo: chave(nome) for codigo, nome, _ in municipios}
    assert len(nomes) == len(municipios) == 5570
    for q in (q for lista in partes.values() for q in lista):
        assert set(q["esperado"].get("municipios", [])) <= set(nomes)
        if opcoes := q["esperado"].get("opcoes"):
            assert sorted(c for c, n in nomes.items() if n == nomes[opcoes[0]]) == opcoes


def test_o_readme_publica_as_taxas_medidas(medicao):
    leiame = (RAIZ / "README.md").read_text(encoding="utf-8")
    for nome, rotulo in (("f3", "População"), ("pib", "PIB e PIB per capita"), ("ppm", "Bovinos e ovinos"),
                         ("escolas", "Escolas municipais"), ("bateria_de_novembro", "Bateria registrada em novembro")):
        for parte, m in medicao["conjuntos"][nome].items():
            certas = m["recusas_ou_desambiguacoes_corretas"]
            outras = m["ambiguas"] + m["sem_resposta"]
            pct = lambda x: f"{x:.1f}".replace(".", ",").removesuffix(",0") + "%"
            linha = (f"| {rotulo}, {parte} | {m['perguntas']} | {pct(m['acerto_pct'])} ({m['acertos']} de {m['respondiveis']}) | "
                     f"{pct(m['recusa_ou_desambiguacao_correta_pct'])} ({certas} de {outras}) | {pct(m['resposta_errada_pct'])} ({m['respostas_erradas']} de {m['perguntas']}) |")
            assert linha in leiame, linha
    kb = f"{medicao['motor']['bytes'] / 1000:.1f}".replace(".", ",") + " KB"
    assert kb in leiame
