"""Uma pasta aberta de um jeito que ninguém troca no meio da leitura. Só biblioteca padrão.

Um caminho é só um nome: entre conferir e ler, ele pode passar a levar a outro lugar. Aqui a pasta é aberta uma vez, cada arquivo é
identificado e aberto a partir dela, e só depois se lê, dos descritores já abertos:

    with PastaPresa(caminho) as presa:
        presa.nomes()              # o que há nela
        presa.identificar(nome)    # o tamanho, sem abrir. Recusa link, junction, fila e o que mais não for arquivo comum
        presa.abrir(nome)          # recusa se não é mais o arquivo identificado
        presa.ler(nome)            # os bytes, e recusa se não são do tamanho identificado

Toda recusa é um OSError, e na saída do `with` tudo é fechado.

**Como a pasta fica presa.** Fora do Windows, tudo parte do descritor dela (dir_fd), sem seguir link no último nome e sem esperar por uma
fila. No Windows não há dir_fd: o CreateFileW abre o próprio link, em vez do destino, e segura a pasta e os arquivos sem permitir que outro
os renomeie, apague ou, no caso dos arquivos, escreva neles. Os nomes partem do caminho real da pasta aberta, que não passa por link.

**O que fica de fora.** O que está acima da pasta pode ser link: quem escolhe o caminho é quem roda o comando, e o que vale é a pasta a que
ele leva na hora de abrir. Fora do Windows, quem escrever por cima do mesmo arquivo, sem mudar o tamanho, durante a leitura, não é notado
aqui. No Windows, pasta com arquivos só na nuvem ou deduplicados pode ser recusada, porque eles também são pontos de nova análise, e um disco
sem caminho com letra não serve.
"""
from __future__ import annotations

import os
import stat
from pathlib import Path

WINDOWS = os.name == "nt"

if WINDOWS:
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _nucleo = ctypes.WinDLL("kernel32", use_last_error=True)
    _nucleo.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    _nucleo.CreateFileW.restype = wintypes.HANDLE
    _nucleo.CloseHandle.argtypes = [wintypes.HANDLE]
    _nucleo.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
    _nucleo.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    GENERIC_READ, OPEN_EXISTING, INVALIDO = 0x80000000, 3, wintypes.HANDLE(-1).value
    FILE_SHARE_READ, FILE_SHARE_WRITE = 1, 2                 # FILE_SHARE_DELETE fica de fora: é ele que deixaria renomear e apagar
    FILE_FLAG_BACKUP_SEMANTICS, FILE_FLAG_OPEN_REPARSE_POINT = 0x02000000, 0x00200000

    def _abrir(caminho: str, raiz: int | None = None, pasta: bool = False) -> int:
        # Numa pasta, FILE_SHARE_WRITE só deixa que outros programas continuem com ela aberta.
        handle = _nucleo.CreateFileW(caminho, GENERIC_READ, FILE_SHARE_READ | (FILE_SHARE_WRITE if pasta else 0), None, OPEN_EXISTING,
                                     FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, None)
        if handle == INVALIDO:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_NOINHERIT)
        except OSError:
            _nucleo.CloseHandle(handle)
            raise

    def _caminho_real(raiz: int) -> str:
        nome = ctypes.create_unicode_buffer(32_768)
        if not 0 < _nucleo.GetFinalPathNameByHandleW(msvcrt.get_osfhandle(raiz), nome, len(nome), 0) < len(nome):
            raise ctypes.WinError(ctypes.get_last_error())
        return nome.value
else:
    def _abrir(caminho: str, raiz: int | None = None, pasta: bool = False) -> int:
        return os.open(caminho, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC | (os.O_DIRECTORY if pasta else 0), dir_fd=raiz)


def _exigir_comum(ficha: os.stat_result, pasta: bool = False) -> os.stat_result:
    """No Windows, todo link é um ponto de nova análise: o simbólico, a junction e os que os programas inventam."""
    comum = stat.S_ISDIR(ficha.st_mode) if pasta else stat.S_ISREG(ficha.st_mode)
    if not comum or getattr(ficha, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise OSError("não é uma pasta comum" if pasta else "não é um arquivo comum")
    return ficha


class PastaPresa:
    def __init__(self, caminho: Path):
        self._fichas: dict[str, os.stat_result] = {}
        self._abertos: dict[str, int] = {}
        self._raiz = _abrir(str(caminho), pasta=True)
        try:
            _exigir_comum(os.fstat(self._raiz), pasta=True)
            self._real = _caminho_real(self._raiz) if WINDOWS else None
        except BaseException:
            os.close(self._raiz)
            raise

    def __enter__(self) -> PastaPresa:
        return self

    def __exit__(self, *_) -> None:
        for descritor in (*self._abertos.values(), self._raiz):
            os.close(descritor)
        self._abertos = {}

    def _de(self, nome: str) -> tuple[str, int | None]:
        """Como chegar a um nome da pasta: pelo caminho real dela, ou pelo descritor."""
        return (f"{self._real}\\{nome}", None) if WINDOWS else (nome, self._raiz)

    def nomes(self) -> set[str]:
        return set(os.listdir(self._real if WINDOWS else self._raiz))

    def identificar(self, nome: str) -> int:
        caminho, raiz = self._de(nome)
        self._fichas[nome] = _exigir_comum(os.stat(caminho, dir_fd=raiz, follow_symlinks=False))
        return self._fichas[nome].st_size

    def abrir(self, nome: str) -> None:
        self._abertos[nome] = _abrir(*self._de(nome))
        ficha, aberta = self._fichas[nome], _exigir_comum(os.fstat(self._abertos[nome]))
        if not os.path.samestat(aberta, ficha) or aberta.st_size != ficha.st_size:
            raise OSError("não é o arquivo identificado")

    def ler(self, nome: str) -> bytes:
        """Pede um byte além do tamanho identificado, e nunca mais do que isso: se ele vier, o arquivo cresceu."""
        partes, falta = [], self._fichas[nome].st_size + 1
        while falta and (parte := os.read(self._abertos[nome], falta)):
            partes.append(parte)
            falta -= len(parte)
        if falta != 1:
            raise OSError("não tem mais o tamanho identificado")
        return b"".join(partes)
