"""A busca em português é JavaScript: os testes e a avaliação dela rodam no Node, sem navegador e sem rede, com o catálogo que o
site publica e a lista real de municípios."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from pipeline import catalogo, site_consulta

RAIZ = Path(__file__).resolve().parent.parent
ANOS = [*range(2013, 2022), 2024, 2025, 2026]


@pytest.fixture(scope="module")
def insumos(tmp_path_factory):
    """O catálogo da página de consulta e a cobertura da série, como a ficha publicada a traz."""
    pasta = tmp_path_factory.mktemp("pergunta")
    (pasta / "catalogo.json").write_text(json.dumps(site_consulta.catalogo_publicado(catalogo.carregar()), ensure_ascii=False), encoding="utf-8")
    (pasta / "ficha.json").write_text(json.dumps({"cruzamento": "ibge_pop_ano", "anos": {str(a): {} for a in ANOS}}), encoding="utf-8")
    return pasta


def node(*argumentos):
    executavel = shutil.which("node")
    if executavel is None:
        if os.environ.get("CI") or os.environ.get("EXIGIR_SIH") == "1":
            pytest.fail("Node não encontrado: a busca em português não foi testada")
        pytest.skip("Node não instalado nesta máquina")
    r = subprocess.run([executavel, *map(str, argumentos)], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr + r.stdout
    return r.stdout


def test_regras_da_busca_e_todos_os_municipios(insumos):
    node(RAIZ / "tests/pergunta.test.cjs", insumos / "catalogo.json", insumos / "ficha.json")
