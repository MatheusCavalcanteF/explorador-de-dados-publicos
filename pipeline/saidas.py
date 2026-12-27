"""Troca de saídas locais de construir e manter. O comprovante fica ao lado da pasta, fora do site."""
from __future__ import annotations

import hashlib
import os
import shutil
import stat
import tempfile
from functools import wraps
from inspect import signature
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


class DestinoInvalido(ValueError):
    """A pasta não pode ser usada como saída desta operação."""


def _link(caminho: Path) -> bool:
    return caminho.is_symlink() or (hasattr(caminho, "is_junction") and caminho.is_junction())


def conferir(destino: Path, entradas) -> Path:
    """Uma entrada não pode desaparecer na troca, inclusive se vier escrita por outro caminho."""
    pasta = Path(destino).resolve()
    if _link(Path(destino)) or not pasta.name or RAIZ.is_relative_to(pasta) or Path.cwd().resolve().is_relative_to(pasta):
        raise DestinoInvalido(f"Destino protegido ou link: {destino}")
    if pasta.is_relative_to(RAIZ / "web"):
        raise DestinoInvalido("O destino não pode ficar dentro dos arquivos de origem do site")
    marca = _marca(pasta)
    for entrada in entradas:
        if entrada is not None:
            origem = Path(entrada).resolve()
            if origem.is_relative_to(pasta) or origem == marca:
                raise DestinoInvalido(f"O destino {destino} inclui uma entrada da geração")
    return pasta


def _marca(pasta: Path) -> Path:
    return pasta.with_name(f".{pasta.name}.gerado")


def _inventario(pasta: Path, tipo: str) -> str:
    """Confere os nomes, tamanhos e datas de modificação, sem abrir arquivos ou seguir links."""
    soma = hashlib.sha256()

    def visitar(atual: Path):
        for filho in sorted(atual.iterdir()):
            ficha = filho.lstat()
            if _link(filho) or not (stat.S_ISREG(ficha.st_mode) or stat.S_ISDIR(ficha.st_mode)):
                raise DestinoInvalido(f"Entrada não gerenciada em {pasta}")
            nome = filho.relative_to(pasta).as_posix()
            soma.update(os.fsencode(f"{nome}\0{ficha.st_mode}:{ficha.st_size}:{ficha.st_mtime_ns}\0"))
            if stat.S_ISDIR(ficha.st_mode):
                visitar(filho)

    visitar(pasta)
    return f"{tipo} {soma.hexdigest()}\n"


def _exigir_saida(pasta: Path, tipo: str) -> None:
    marca = _marca(pasta)
    if _link(marca) or (marca.exists() and (not marca.is_file() or marca.stat().st_size > 100)):
        raise DestinoInvalido(f"Comprovante de saída inválido: {marca}")
    if marca.exists():
        if pasta.is_dir() and marca.read_bytes() == _inventario(pasta, tipo).encode():
            return
    elif not pasta.exists() or (pasta.is_dir() and not any(pasta.iterdir())):
        return
    raise DestinoInvalido(f"Destino ocupado ou alterado: {pasta}. Escolha uma pasta nova ou vazia.")


def saida_segura(tipo: str, parametro: str):
    """Constrói e valida numa pasta irmã. O restante dos parâmetros de caminho são entradas."""
    def decorar(funcao):
        assinatura = signature(funcao)

        @wraps(funcao)
        def gerar(*args, **kwargs):
            chamada = assinatura.bind(*args, **kwargs)
            valores = chamada.arguments
            entradas = [valor for nome, valor in valores.items()
                        if nome != parametro and "Path" in str(assinatura.parameters[nome].annotation)]
            pasta = conferir(valores[parametro], entradas)
            # Antes da rede em manter. Em construir, os contratos das bases são conferidos primeiro.
            if tipo == "mantidos":
                _exigir_saida(pasta, tipo)
            pasta.parent.mkdir(parents=True, exist_ok=True)
            trabalho = Path(tempfile.mkdtemp(dir=pasta.parent, prefix=".geracao-"))
            nova, reserva, marca = trabalho / "nova", trabalho / "anterior", trabalho / "marca"
            try:
                valores[parametro] = nova
                resultado = funcao(*chamada.args, **chamada.kwargs)
                marca.write_bytes(_inventario(nova, tipo).encode())
                _exigir_saida(pasta, tipo)
                if pasta.exists():
                    pasta.rename(reserva)
                try:
                    nova.rename(pasta)
                    try:
                        marca.replace(_marca(pasta))
                    except OSError:
                        pasta.rename(nova)
                        raise
                except OSError:
                    if reserva.exists():
                        reserva.rename(pasta)
                    raise
                if reserva.exists():
                    shutil.rmtree(reserva)
                return resultado
            finally:
                # Se também falhar a restauração, a cópia anterior fica disponível para recuperação.
                if not reserva.exists():
                    shutil.rmtree(trabalho, ignore_errors=True)

        return gerar
    return decorar
