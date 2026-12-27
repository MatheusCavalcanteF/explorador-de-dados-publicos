"""A pasta que ninguém troca no meio da leitura (pipeline/pasta_presa.py). Só usa pastas temporárias, e não precisa de administrador: no Windows
os atalhos são junctions; nos outros sistemas, links simbólicos."""
import os
import subprocess
from pathlib import Path

import pytest

from pipeline import pasta_presa
from pipeline.pasta_presa import PastaPresa

WINDOWS = os.name == "nt"
CONTEUDO, FALSO = {"a": b"primeiro", "b": b"segundo"}, {"a": b"FALSO-FA", "b": b"FALSO-F"}


def atalho(nome: Path, alvo: Path) -> Path:
    if WINDOWS:
        subprocess.run(["cmd", "/c", "mklink", "/J", str(nome), str(alvo)], check=True, capture_output=True)
    else:
        nome.symlink_to(alvo, target_is_directory=True)
    return nome


def desfazer(nome: Path) -> None:
    os.rmdir(nome) if WINDOWS else nome.unlink()


def criar(pasta: Path, conteudo: dict[str, bytes]) -> Path:
    pasta.mkdir(parents=True)
    for nome, bruto in conteudo.items():
        (pasta / nome).write_bytes(bruto)
    return pasta


@pytest.fixture
def pasta(tmp_path):
    return criar(tmp_path / "pasta", CONTEUDO)


@pytest.fixture(autouse=True)
def descritores(monkeypatch):
    """Tudo o que o módulo abriu. Passe ou falhe a leitura, nada continua aberto."""
    vistos, original = [], pasta_presa._abrir

    def abrir(*a, **k):
        vistos.append(original(*a, **k))
        return vistos[-1]
    monkeypatch.setattr(pasta_presa, "_abrir", abrir)
    yield vistos
    for descritor in vistos:
        with pytest.raises(OSError):
            os.fstat(descritor)


@pytest.fixture
def lidos(monkeypatch):
    """Quantos bytes cada leitura trouxe."""
    quantos, original = [], os.read

    def ler(descritor, n):
        bruto = original(descritor, n)
        quantos.append(len(bruto))
        return bruto
    monkeypatch.setattr(os, "read", ler)
    return quantos


def ler_tudo(caminho, entre=lambda etapa: None):
    """As quatro etapas de quem usa o módulo, com `entre` chamada depois de cada uma das três primeiras."""
    with PastaPresa(caminho) as presa:
        entre("presa")
        nomes = sorted(presa.nomes())
        for nome in nomes:
            presa.identificar(nome)
        entre("identificada")
        for nome in nomes:
            presa.abrir(nome)
        entre("aberta")
        return {nome: presa.ler(nome) for nome in nomes}


def na_etapa(qual, fazer):
    """Só na etapa pedida, e diz se o sistema barrou."""
    barradas = []

    def entre(etapa):
        if etapa == qual:
            try:
                fazer()
            except PermissionError:
                barradas.append(etapa)
    return entre, barradas


def test_le_o_que_esta_na_pasta_e_fecha_tudo(pasta, descritores):
    assert ler_tudo(pasta) == CONTEUDO and len(descritores) == 3
    # No Windows, um handle esquecido impediria isto.
    pasta.rename(pasta.with_name("outra"))


def test_pasta_que_e_link_ou_nao_e_pasta_e_recusada(tmp_path, pasta, lidos):
    with pytest.raises(FileNotFoundError):
        ler_tudo(tmp_path / "nao-existe")
    for caminho in (atalho(tmp_path / "atalho", pasta), pasta / "a"):
        with pytest.raises(OSError):
            ler_tudo(caminho)
    assert lidos == []


def test_link_no_lugar_de_arquivo_e_recusado_sem_ser_aberto(tmp_path, pasta, descritores, lidos):
    fora = criar(tmp_path / "fora", FALSO)
    (pasta / "a").unlink()
    atalho(pasta / "a", fora)
    with pytest.raises(OSError):
        ler_tudo(pasta)
    desfazer(pasta / "a")
    try:
        (pasta / "a").symlink_to(fora / "a")
    except OSError:
        assert WINDOWS            # link simbólico de arquivo pede administrador ou o modo de desenvolvedor. A junction, acima, não
    else:
        with pytest.raises(OSError):
            ler_tudo(pasta)
    assert lidos == [] and len(descritores) <= 2          # só a pasta


@pytest.mark.skipif(WINDOWS, reason="o Windows não tem fila com nome de arquivo")
@pytest.mark.parametrize("etapa", [None, "identificada"])
def test_fila_e_recusada_sem_esperar_quem_escreva(pasta, lidos, etapa):
    def trocar():
        (pasta / "a").unlink()
        os.mkfifo(pasta / "a")
    if etapa is None:
        trocar()
    with pytest.raises(OSError):
        ler_tudo(pasta, na_etapa(etapa, trocar)[0])
    assert lidos == []


@pytest.mark.parametrize("como", ["outro arquivo", "cresceu", "link", "sumiu"])
def test_arquivo_trocado_depois_de_identificado_nao_e_lido(tmp_path, pasta, lidos, como):
    fora = criar(tmp_path / "fora", FALSO)

    def trocar():
        if como == "outro arquivo":
            os.replace(fora / "a", pasta / "a")
        elif como == "cresceu":
            (pasta / "a").write_bytes(CONTEUDO["a"] + b" ")
        else:
            (pasta / "a").unlink()
            if como == "link":
                atalho(pasta / "a", fora)
    entre, barradas = na_etapa("identificada", trocar)
    with pytest.raises(OSError):
        ler_tudo(pasta, entre)
    assert lidos == [] and barradas == []


@pytest.mark.parametrize("como", ["outro arquivo", "cresceu", "sumiu"])
def test_arquivo_trocado_depois_de_aberto_nao_entra_na_leitura(tmp_path, pasta, lidos, como):
    """No Windows, o sistema barra a troca. Nos outros, o descritor continua no arquivo de antes, e o que cresceu é recusado."""
    fora = criar(tmp_path / "fora", FALSO)

    def trocar():
        if como == "outro arquivo":
            os.replace(fora / "a", pasta / "a")
        elif como == "cresceu":
            with (pasta / "a").open("ab") as f:
                f.write(b"mais" * 100)
        else:
            (pasta / "a").unlink()
    entre, barradas = na_etapa("aberta", trocar)
    if como == "cresceu" and not WINDOWS:
        with pytest.raises(OSError):
            ler_tudo(pasta, entre)
        assert sum(lidos) == len(CONTEUDO["a"]) + 1
    else:
        assert ler_tudo(pasta, entre) == CONTEUDO
    assert bool(barradas) is WINDOWS


@pytest.mark.parametrize("etapa", ["presa", "identificada", "aberta"])
def test_pasta_trocada_no_meio_nao_entra_na_leitura(tmp_path, pasta, etapa):
    def trocar():
        pasta.rename(tmp_path / "levada")
        criar(pasta, FALSO)
    entre, barradas = na_etapa(etapa, trocar)
    assert ler_tudo(pasta, entre) == CONTEUDO and bool(barradas) is WINDOWS


@pytest.mark.parametrize("etapa", ["presa", "identificada", "aberta"])
def test_link_acima_da_pasta_que_muda_de_destino_nao_muda_a_leitura(tmp_path, etapa):
    """O que está acima da pasta pode ser link, e o destino dele pode mudar: a leitura continua na pasta que foi aberta."""
    um, dois = criar(tmp_path / "um" / "pasta", CONTEUDO).parent, criar(tmp_path / "dois" / "pasta", FALSO).parent
    acima = atalho(tmp_path / "acima", um)

    def trocar():
        desfazer(acima)
        atalho(acima, dois)
    entre, barradas = na_etapa(etapa, trocar)
    assert ler_tudo(acima / "pasta", entre) == CONTEUDO and barradas == []
    assert ler_tudo(acima / "pasta") == FALSO
