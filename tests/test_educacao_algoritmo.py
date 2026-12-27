"""O número do algoritmo da educação acompanha o código que decide as células publicadas. Sem rede e sem numpy.

Cada ano publicado registra o número com que foi calculado (educacao_versoes.ALGORITMO_DA_EDUCACAO). Ele fica congelado, e um
número novo só vale para o ano que entra. Se o código mudar e o número não, dois anos calculados de jeitos diferentes diriam que
são do mesmo. Este teste guarda, para cada número, a impressão do código, sem docstrings nem comentários, como
test_sih_algoritmo faz com o SIH. Se falhar:
- se alguma célula de um ano que entra, ou o veredito de algum teste de dedução, pode mudar, suba o número e registre a impressão;
- se não pode (refatoração sem efeito no resultado), troque só a impressão do número atual.

supressao.py, deducao.py e deducao_lp.py têm o próprio número (ALGORITMO_DE_SUPRESSAO), que também é registrado.
"""
import ast
import hashlib
from pathlib import Path

from test_sih_algoritmo import _nomes, _sem_docstrings

PIPELINE = Path(__file__).resolve().parents[1] / "pipeline"
MODULOS = ("educacao", "educacao_versoes")
# Só escrevem, leem a linha de comando ou tratam do Ideb, que não tem supressão: não decidem célula do Censo.
FORA = {"main", "_linha_do_ano", "_conferir_saida", "ler_ideb", "_tabela_do_ideb", "ALGORITMO_DA_EDUCACAO"}
IMPRESSOES = {1: "99b9fe614438f19fc1df967813c910161cb30db7bdd9f31dab2602e8d82613f5",
              2: "8eba55e12c4e2fb4b1764cd518b8abe21209cef687cff66326eef3313c07951a"}   # esquema v2 do Censo Escolar


def impressao(pasta: Path = PIPELINE) -> str:
    partes = []
    for modulo in MODULOS:
        arvore = _sem_docstrings(ast.parse((pasta / f"{modulo}.py").read_text(encoding="utf-8")))
        partes += [ast.dump(no) for no in arvore.body if not _nomes(no) & FORA]
    return hashlib.sha256("\n".join(partes).encode("utf-8")).hexdigest()


def _numero() -> int:
    """educacao_versoes.ALGORITMO_DA_EDUCACAO, lido do código-fonte."""
    for no in ast.parse((PIPELINE / "educacao_versoes.py").read_text(encoding="utf-8")).body:
        if isinstance(no, ast.Assign) and "ALGORITMO_DA_EDUCACAO" in _nomes(no):
            return ast.literal_eval(no.value)
    raise AssertionError("educacao_versoes.py sem ALGORITMO_DA_EDUCACAO")


def test_algoritmo_da_educacao_acompanha_o_codigo():
    numero, atual = _numero(), impressao()
    assert IMPRESSOES.get(numero) == atual, (
        f"O código que decide as células da educação mudou, e o algoritmo continua no número {numero}. Se alguma célula "
        "publicada ou o veredito de algum teste pode mudar, suba educacao_versoes.ALGORITMO_DA_EDUCACAO e registre esta "
        f"impressão para o número novo; se não, troque a do número atual: {atual}")


def test_comentario_nao_muda_a_impressao_e_codigo_muda(tmp_path):
    for modulo in MODULOS:
        (tmp_path / f"{modulo}.py").write_text("# comentário novo\n" + (PIPELINE / f"{modulo}.py").read_text(encoding="utf-8"), encoding="utf-8")
    assert impressao(tmp_path) == impressao()
    alvo = tmp_path / "educacao_versoes.py"
    texto = alvo.read_text(encoding="utf-8")
    assert texto.count("OCULTA = -1") == 1
    alvo.write_text(texto.replace("OCULTA = -1", "OCULTA = -2"), encoding="utf-8")
    assert impressao(tmp_path) != impressao()
