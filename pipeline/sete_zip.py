"""Leitor de .7z só com a biblioteca padrão, para arquivos como os do Novo CAGED: um membro, comprimido com LZMA ou LZMA2.

O módulo lzma do Python descomprime os dois métodos, e o que falta é ler o cabeçalho do .7z, que diz o método, o tamanho e o CRC-32. Os
242 arquivos do Novo CAGED na origem têm essa forma (docs/medicoes/resultados/caged.json), e uma biblioteca de .7z traria outros pacotes
junto, para métodos que eles não usam. O que tem outra forma (vários membros, senha, filtros, outro método) é recusado, em vez de
lido pela metade.

O membro sai em fluxo: o .txt de um mês abre em 450 MB, e nunca fica inteiro na memória. O CRC-32 e o tamanho são conferidos no fim da
leitura, então quem lê só pode usar o que leu depois que ela termina sem erro.

O arquivo vem de fora: nenhum tamanho do cabeçalho é usado antes de caber no que chegou, e tudo o que não fecha vira ErroDe7z, sem trecho
nenhum do conteúdo na mensagem.
"""
from __future__ import annotations

import io
import lzma
import struct
import zlib
from dataclasses import dataclass

ASSINATURA = b"7z\xbc\xaf\x27\x1c"
LZMA1, LZMA2 = b"\x03\x01\x01", b"\x21"
# O cabeçalho dos arquivos do Novo CAGED tem uma centena de bytes.
MAXIMO_DO_CABECALHO = 1 << 20
# O dicionário é memória que o descompressor reserva, e o cabeçalho poderia pedir 4 GB.
MAXIMO_DO_DICIONARIO = 1 << 28
PEDACO = 1 << 18


class ErroDe7z(ValueError):
    """O arquivo não é um .7z íntegro, ou tem uma forma que este leitor não lê."""


@dataclass
class _Fluxo:
    """Um trecho comprimido: onde está, com que método, e o que sai dele."""
    inicio: int
    comprimido: int
    metodo: bytes
    propriedades: bytes
    tamanho: int
    crc: int


class _Bytes:
    """O cabeçalho, lido em ordem. Pedir além do fim é erro, e não um pedaço menor."""

    def __init__(self, dados: bytes):
        self.dados, self.pos = dados, 0

    def ler(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.dados):
            raise ErroDe7z("o cabeçalho do .7z acaba no meio")
        self.pos += n
        return self.dados[self.pos - n:self.pos]

    def byte(self) -> int:
        return self.ler(1)[0]

    def numero(self) -> int:
        """O inteiro de tamanho variável do formato: os bits altos do primeiro byte dizem quantos bytes vêm depois."""
        primeiro, mascara, valor = self.byte(), 0x80, 0
        for i in range(8):
            if not primeiro & mascara:
                return valor | (primeiro & (mascara - 1)) << (8 * i)
            valor |= self.byte() << (8 * i)
            mascara >>= 1
        return valor

    def exigir(self, *esperados: int) -> int:
        if (achado := self.byte()) not in esperados:
            raise ErroDe7z(f"o cabeçalho do .7z tem o campo {achado:#04x} onde só cabia {', '.join(f'{e:#04x}' for e in esperados)}")
        return achado

    def crc(self) -> int:
        """O CRC-32 de um único trecho."""
        self.exigir(0x01)
        return struct.unpack("<I", self.ler(4))[0]


def _um_so(n: int, o_que: str) -> None:
    if n != 1:
        raise ErroDe7z(f"o .7z tem {n} {o_que}, e este leitor só lê 1")


def _fluxo(b: _Bytes) -> _Fluxo:
    """As informações do trecho comprimido (PackInfo, UnpackInfo e SubStreamsInfo), que precisa ser um só."""
    b.exigir(0x06)
    inicio = 32 + b.numero()
    _um_so(b.numero(), "trechos comprimidos")
    b.exigir(0x09)
    comprimido = b.numero()
    if b.exigir(0x00, 0x0A) == 0x0A:
        b.crc()
        b.exigir(0x00)
    b.exigir(0x07)
    b.exigir(0x0B)
    _um_so(b.numero(), "pastas")
    b.exigir(0x00)
    _um_so(b.numero(), "métodos encadeados")
    marca = b.byte()
    if marca & 0xD0:
        raise ErroDe7z("o .7z usa um método com mais de uma entrada ou saída")
    metodo = b.ler(marca & 0x0F)
    propriedades = b.ler(b.numero()) if marca & 0x20 else b""
    b.exigir(0x0C)
    tamanho, crc = b.numero(), None
    if b.exigir(0x00, 0x0A) == 0x0A:
        crc = b.crc()
        b.exigir(0x00)
    if b.exigir(0x00, 0x08) == 0x08:
        campo = b.exigir(0x00, 0x0A, 0x0D)
        if campo == 0x0D:
            _um_so(b.numero(), "membros na pasta")
            campo = b.exigir(0x00, 0x0A)
        if campo == 0x0A:
            crc = b.crc()
            b.exigir(0x00)
        b.exigir(0x00)
    if crc is None:
        raise ErroDe7z("o .7z não traz o CRC-32 do conteúdo")
    return _Fluxo(inicio, comprimido, metodo, propriedades, tamanho, crc)


def _filtro(f: _Fluxo) -> dict:
    """O método e as propriedades do .7z, como o lzma do Python os recebe."""
    if f.metodo == LZMA2 and len(f.propriedades) == 1 and f.propriedades[0] <= 40:
        p = f.propriedades[0]
        dicionario, filtro = (2 | p & 1) << (p // 2 + 11) if p < 40 else 0xFFFFFFFF, {"id": lzma.FILTER_LZMA2}
    elif f.metodo == LZMA1 and len(f.propriedades) == 5 and f.propriedades[0] < 225:
        p, dicionario = f.propriedades[0], struct.unpack("<I", f.propriedades[1:])[0]
        filtro = {"id": lzma.FILTER_LZMA1, "lc": p % 9, "lp": p // 9 % 5, "pb": p // 45}
    else:
        raise ErroDe7z(f"o .7z usa o método {f.metodo.hex() or 'vazio'}, e este leitor só lê LZMA e LZMA2")
    if dicionario > MAXIMO_DO_DICIONARIO:
        raise ErroDe7z(f"o .7z pede um dicionário de {dicionario} bytes, acima de {MAXIMO_DO_DICIONARIO}")
    return filtro | {"dict_size": max(dicionario, 4096)}


class Membro(io.RawIOBase):
    """O conteúdo, em fluxo. A leitura que chega ao fim confere o tamanho e o CRC-32."""

    def __init__(self, dados: bytes, fluxo: _Fluxo, nome: str = ""):
        if fluxo.inicio + fluxo.comprimido > len(dados):
            raise ErroDe7z("o .7z está cortado: o conteúdo passa do fim do arquivo")
        self.nome, self.tamanho = nome, fluxo.tamanho
        self._dados, self._pos, self._fim, self._crc_certo = memoryview(dados), fluxo.inicio, fluxo.inicio + fluxo.comprimido, fluxo.crc
        self._lidos, self._crc = 0, 0
        try:
            self._descompressor = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[_filtro(fluxo)])
        except (lzma.LZMAError, ValueError) as erro:
            raise erro if isinstance(erro, ErroDe7z) else ErroDe7z("as propriedades do método do .7z não valem") from None

    def readable(self) -> bool:
        return True

    def readinto(self, destino) -> int:
        pedido = min(len(destino), self.tamanho - self._lidos)
        if not len(destino):
            return 0
        pedaco = b""
        while pedido and not pedaco:
            entrada = b""
            if self._descompressor.eof:
                break
            if self._descompressor.needs_input:
                entrada = self._dados[self._pos:min(self._pos + PEDACO, self._fim)]
                self._pos += len(entrada)
                if not len(entrada):
                    break
            try:
                pedaco = self._descompressor.decompress(entrada, pedido)
            except lzma.LZMAError:
                raise ErroDe7z("o conteúdo do .7z está corrompido") from None
        if not pedaco:
            if self._lidos != self.tamanho or self._crc != self._crc_certo:
                raise ErroDe7z("o conteúdo do .7z não tem o tamanho ou o CRC-32 que o cabeçalho diz")
            return 0
        self._lidos, self._crc = self._lidos + len(pedaco), zlib.crc32(pedaco, self._crc)
        destino[:len(pedaco)] = pedaco
        return len(pedaco)


def _nome_do_membro(b: _Bytes) -> str:
    b.exigir(0x05)
    _um_so(b.numero(), "membros")
    nome = None
    while tipo := b.byte():
        campo = _Bytes(b.ler(b.numero()))
        if tipo == 0x11:
            campo.exigir(0x00)
            try:
                nome = campo.dados[1:].decode("utf-16-le").removesuffix("\0")
            except UnicodeDecodeError:
                raise ErroDe7z("o nome do membro do .7z não é texto") from None
        elif tipo == 0x0E:
            raise ErroDe7z("o membro do .7z está vazio")
    if not nome or "\0" in nome:
        raise ErroDe7z("o .7z não diz o nome do membro, ou diz mais de um")
    return nome


def abrir(dados: bytes) -> Membro:
    """O único membro do .7z, com `nome` e `tamanho`, pronto para ler em fluxo."""
    if len(dados) < 32 or dados[:6] != ASSINATURA:
        raise ErroDe7z("o arquivo não é um .7z")
    crc, inicio, tamanho, crc_do_cabecalho = struct.unpack("<IQQI", dados[8:32])
    if zlib.crc32(dados[12:32]) != crc:
        raise ErroDe7z("o início do .7z está corrompido")
    if not 0 < tamanho <= MAXIMO_DO_CABECALHO or 32 + inicio + tamanho > len(dados):
        raise ErroDe7z("o .7z está cortado, ou o cabeçalho dele não tem um tamanho possível")
    cabecalho = dados[32 + inicio:32 + inicio + tamanho]
    if zlib.crc32(cabecalho) != crc_do_cabecalho:
        raise ErroDe7z("o cabeçalho do .7z está corrompido")
    b = _Bytes(cabecalho)
    if b.exigir(0x01, 0x17) == 0x17:
        # O cabeçalho também pode vir comprimido, uma vez só.
        fluxo = _fluxo(b)
        if fluxo.tamanho > MAXIMO_DO_CABECALHO:
            raise ErroDe7z("o cabeçalho do .7z não tem um tamanho possível")
        b = _Bytes(Membro(dados, fluxo).read())
        b.exigir(0x01)
    b.exigir(0x04)
    fluxo = _fluxo(b)
    return Membro(dados, fluxo, _nome_do_membro(b))
