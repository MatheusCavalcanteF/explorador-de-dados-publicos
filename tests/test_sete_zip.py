"""Leitor de .7z (pipeline/sete_zip.py): LZMA e LZMA2, cabeçalho comprimido ou não, conferência de tamanho e CRC-32, e recusa do resto.

Os .7z são montados aqui, byte a byte, no formato dos arquivos do Novo CAGED. Só biblioteca padrão."""
import io
import lzma
import random

import pytest
from conftest import montar_7z

from pipeline import sete_zip

TEXTO = ("competênciamov;município\r\n" + "".join(f"2021{m:02d};{n}\r\n" for m in range(1, 13) for n in range(400))).encode("utf-8")
FORMAS = [{}, {"metodo": "lzma"}, {"cabecalho_comprimido": True}, {"metodo": "lzma", "cabecalho_comprimido": True}]


@pytest.mark.parametrize("forma", FORMAS)
def test_le_o_membro_inteiro_em_fluxo(forma):
    m = sete_zip.abrir(montar_7z(TEXTO, "CAGEDMOV202101.txt", **forma))
    assert (m.nome, m.tamanho, m.readable()) == ("CAGEDMOV202101.txt", len(TEXTO), True)
    assert m.read() == TEXTO and m.read() == b"" and m.read(10) == b""
    # Em pedaços de qualquer tamanho, e por um leitor com memória própria, como o do pipeline.
    m, partes = sete_zip.abrir(montar_7z(TEXTO, "x.txt", **forma)), []
    while pedaco := m.read(997):
        partes.append(pedaco)
    assert b"".join(partes) == TEXTO
    assert io.BufferedReader(sete_zip.abrir(montar_7z(TEXTO, "x.txt", **forma)), 1 << 12).readline() == "competênciamov;município\r\n".encode("utf-8")


def test_conteudo_maior_que_um_bloco_de_leitura_e_que_comprime_mal():
    bruto = random.Random(7).randbytes(3 * sete_zip.PEDACO + 5)
    assert sete_zip.abrir(montar_7z(bruto, "x")).read() == bruto


@pytest.mark.parametrize("forma", FORMAS)
def test_arquivo_estragado_ou_cortado_nunca_passa_por_bom_nem_levanta_outra_coisa(forma):
    curto = TEXTO[:600]
    bom, recusados = montar_7z(curto, "x.txt", **forma), 0
    for ruim in [bom[:i] + bytes([bom[i] ^ (1 << b)]) + bom[i + 1:] for i in range(len(bom)) for b in range(8)] + [bom[:i] for i in range(len(bom))]:
        try:
            assert sete_zip.abrir(ruim).read() == curto
        except sete_zip.ErroDe7z as erro:
            recusados += 1
            assert "202101" not in str(erro)
    # Só a versão do formato e os atributos que ninguém lê podem mudar sem efeito.
    assert recusados > 8 * len(bom) - 8 * 8


def test_crc_ou_tamanho_que_nao_confere_so_aparece_no_fim_e_sempre_aparece():
    for errado in ({"crc": 1}, {"tamanho": len(TEXTO) + 1}):
        m = sete_zip.abrir(montar_7z(TEXTO, "x.txt", **errado))
        with pytest.raises(sete_zip.ErroDe7z, match="não tem o tamanho ou o CRC-32"):
            while m.read(1 << 12):
                pass


@pytest.mark.parametrize("bruto, mensagem", [
    (b"", "não é um .7z"), (b"PK\x03\x04" + b"0" * 40, "não é um .7z"),
    (montar_7z(TEXTO, "x", membros=2), "2 membros"), (montar_7z(TEXTO, "x", metodo_7z=b"\x03\x04\x01"), "método 030401"),
    (montar_7z(TEXTO, "x", metodo_7z=b"\x06\xf1\x07\x01"), "método 06f10701"),          # senha
    (montar_7z(TEXTO, "x", propriedades=bytes([40])), "dicionário de 4294967295 bytes"),
    (montar_7z(TEXTO, "x", propriedades=bytes([41])), "método 21"), (montar_7z(TEXTO, ""), "nome do membro"),
])
def test_o_que_tem_outra_forma_e_recusado_com_o_motivo(bruto, mensagem):
    with pytest.raises(sete_zip.ErroDe7z, match=mensagem):
        sete_zip.abrir(bruto).read()


def test_conteudo_que_nao_e_do_metodo_e_erro_de_7z():
    with pytest.raises(sete_zip.ErroDe7z):
        sete_zip.abrir(montar_7z(TEXTO, "x", comprimido=b"\xff" * 300)).read()
    # Sobra depois do fim não muda o que foi lido.
    certo = lzma.compress(TEXTO, lzma.FORMAT_RAW, filters=[{"id": lzma.FILTER_LZMA2, "dict_size": 1 << 18}])
    assert sete_zip.abrir(montar_7z(TEXTO, "x", comprimido=certo + b"\0" * 9)).read() == TEXTO
