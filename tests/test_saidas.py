"""As saídas da construção e da manutenção nunca são as entradas. Só pastas temporárias."""
import json
from pathlib import Path

import pytest

from pipeline import __main__ as cli, catalogo, isoladas, saidas, site
from test_site import coleta


@pytest.fixture(params=["construir", "manter"])
def fluxo(tmp_path, request):
    origem = tmp_path / "entrada" / "coleta"
    origem.mkdir(parents=True)
    (origem / "ibge.json").write_text(json.dumps(coleta()), encoding="utf8")
    isoladas.registrar(origem, "coleta", {}, "agora")
    manifesto = tmp_path / "publicado.json"
    comando = request.param

    def rodar(destino, direto=False):
        if direto:
            cat = catalogo.carregar()
            if comando == "manter":
                return isoladas.manter(origem, cat, manifesto, destino)
            return site.construir(coleta(), cat, destino)
        opcoes = ["--destino", str(destino), "--manifesto", str(manifesto)] if comando == "manter" else ["--saida", str(destino)]
        return cli.main([comando, "--coleta", str(origem), *opcoes])
    return comando, origem, rodar


def arvore(pasta):
    return {p.relative_to(pasta): p.read_bytes() if p.is_file() else None for p in pasta.rglob("*")}


@pytest.mark.parametrize("direto", [False, True])
def test_recusa_antes_de_tocar_na_coleta_ou_em_arquivos_alheios(fluxo, tmp_path, direto):
    _, origem, rodar = fluxo
    outra = tmp_path / "outra"
    outra.mkdir()
    (outra / "index.html").write_text("alheio")
    (outra / "sentinela").write_text("preservar")
    antes = arvore(tmp_path)
    for destino in (outra, origem, origem.parent, origem / ".." / origem.name, origem / "ibge.json"):
        with pytest.raises(saidas.DestinoInvalido):
            rodar(destino, direto)
        assert arvore(tmp_path) == antes


def test_reexecucao_e_arquivo_adicionado_depois(fluxo, tmp_path):
    _, _, rodar = fluxo
    destino = tmp_path / "saida"
    destino.mkdir()
    assert rodar(destino) == 0
    assert rodar(destino) == 0
    assert (tmp_path / ".saida.gerado").is_file()
    assert not list(destino.rglob("*.gerado"))
    (destino / "sentinela").write_text("novo")
    antes = arvore(tmp_path)
    with pytest.raises(saidas.DestinoInvalido):
        rodar(destino)
    assert arvore(tmp_path) == antes


@pytest.mark.parametrize("falha", ["geracao", "troca", "marca"])
def test_erro_preserva_saida_anterior(fluxo, tmp_path, monkeypatch, falha):
    comando, _, rodar = fluxo
    destino = tmp_path / "saida"
    rodar(destino)
    antes = arvore(tmp_path)

    def falhar(*args, **kwargs):
        raise OSError("interrompido")

    if falha == "geracao":
        if comando == "manter":
            monkeypatch.setattr(isoladas, "_gravar", falhar)
        else:
            monkeypatch.setattr(site, "conferir_limites", falhar)
    elif falha == "troca":
        renomear = Path.rename

        def trocar(pasta, alvo):
            if pasta.name == "nova" and alvo == destino:
                falhar()
            return renomear(pasta, alvo)
        monkeypatch.setattr(Path, "rename", trocar)
    else:
        monkeypatch.setattr(Path, "replace", falhar)
    with pytest.raises(OSError, match="interrompido"):
        rodar(destino)
    assert arvore(tmp_path) == antes


def test_nao_confunde_saidas_dos_dois_comandos(tmp_path):
    destino = tmp_path / "saida"
    cat = catalogo.carregar()
    isoladas.registrar(tmp_path, "coleta", {}, "agora")
    isoladas.manter(tmp_path, cat, tmp_path / "publicado.json", destino)
    antes = arvore(tmp_path)
    with pytest.raises(saidas.DestinoInvalido):
        site.construir(coleta(), cat, destino)
    assert arvore(tmp_path) == antes


def test_destino_gerenciado_nao_pode_englobar_entrada(tmp_path):
    destino = tmp_path / "saida"
    cat = catalogo.carregar()
    site.construir(coleta(), cat, destino)
    antes = arvore(tmp_path)
    with pytest.raises(saidas.DestinoInvalido, match="entrada"):
        site.construir(coleta(), cat, destino, mantidos=destino / "dados")
    assert arvore(tmp_path) == antes


def test_nao_substitui_raiz_do_projeto_nem_atalho(tmp_path, monkeypatch):
    raiz = tmp_path / "projeto"
    raiz.mkdir()
    monkeypatch.setattr(saidas, "RAIZ", raiz)
    with pytest.raises(saidas.DestinoInvalido):
        saidas.conferir(raiz, [])
    atalho = tmp_path / "atalho"
    try:
        atalho.symlink_to(raiz, target_is_directory=True)
    except OSError:
        monkeypatch.setattr(Path, "is_symlink", lambda p: p == atalho)
    with pytest.raises(saidas.DestinoInvalido):
        saidas.conferir(atalho, [])
