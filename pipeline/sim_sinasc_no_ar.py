"""Os óbitos (SIM) e nascidos vivos (SINASC) no site publicado: se o catálogo manda publicar, a versão que está no ar e o que eles são
como base isolada. O molde é educacao_no_ar.py.

    python -m pipeline.sim_sinasc_no_ar publicacao
        publicar=true ou publicar=false, por publicacao.site de catalogo/sim_sinasc.yaml. A saída vai para $GITHUB_OUTPUT, e por isso os
        erros saem em stderr.

    python -m pipeline.sim_sinasc_no_ar segue --coleta build/coleta
        segue=true ou segue=false, também para $GITHUB_OUTPUT: false se a consulta ao DATASUS reprovou nesta execução (reprovadas.json).
        Os passos seguintes são pulados, e a base fica com a versão que está no site.

    python -m pipeline.sim_sinasc_no_ar consultar --destino build/sim-sinasc-no-ar [--manifesto manifesto/publicado.json]
        Baixa do site os três arquivos da base, confere o tamanho e o SHA-256 de cada um com o sim_sinasc.json e com o manifesto, e grava
        tudo em PASTA, com estado.json. É a pasta que `python -m pipeline.sim_sinasc coletar --no-ar` recebe.

"Não existe" e "não consegui consultar" são diferentes. Só um 404 em sim_sinasc.json com o site respondendo é a primeira publicação, e só
se o manifesto não registrar versão nenhuma. Qualquer outra falha para com ErroNoAr, inclusive a versão no site que não é a do manifesto:
os anos publicados são copiados da que foi baixada (sim_sinasc_versoes), e coletá-los de novo daria uma segunda versão deles a quem guardou a
primeira. ErroNoAr nunca é falha de fonte, e --isolar não o alcança. Uma consulta que falha não deixa pasta nenhuma, nem a de antes.

Os três arquivos têm nome fixo, e nenhum tem registro de pessoa: só contagens já suprimidas. Só precisa de requirements.txt.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import isoladas, projeto, rede, sim_sinasc

RESUMO, ESTADO = sim_sinasc.RESUMO, "estado.json"
PARQUETS = tuple(f"{nome}.parquet" for nome in sim_sinasc.TABELAS)
# Os únicos nomes que são pedidos ao site, viram caminho no disco ou entram no manifesto.
ARQUIVOS = (RESUMO, *PARQUETS)
SHA256 = re.compile(r"[0-9a-f]{64}")


class ErroNoAr(RuntimeError):
    """A versão no ar não pôde ser consultada ou conferida. Para o job: os anos publicados saem dela."""


def _medida(dados: bytes) -> dict:
    return {"bytes": len(dados), "sha256": rede.sha256(dados)}


def _declarados(bruto: bytes, onde: str) -> dict[str, dict]:
    """{Parquet: {bytes, sha256}} de um sim_sinasc.json publicado. O resto dele, sim_sinasc_versoes.ler_no_ar confere."""
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroNoAr(f"{onde}: {mensagem}")

    try:
        resumo = json.loads(bruto.decode("utf-8"))
    except ValueError as erro:
        raise ErroNoAr(f"{onde}: não é um JSON válido ({type(erro).__name__})") from None
    base = resumo.get("base") if isinstance(resumo, dict) else None
    exigir(isinstance(base, dict) and base.get("id") == sim_sinasc.BASE, "não é o resumo de uma versão do SIM e do SINASC")
    arquivos = resumo.get("arquivos")
    exigir(isinstance(arquivos, dict) and set(arquivos) == set(PARQUETS), f"a lista de arquivos não é {list(PARQUETS)}")
    for nome, item in arquivos.items():
        exigir(isinstance(item, dict) and type(item.get("bytes")) is int and item["bytes"] > 0
               and isinstance(item.get("sha256"), str) and SHA256.fullmatch(item["sha256"]), f"{nome} sem o tamanho ou o SHA-256")
    return {nome: {c: arquivos[nome][c] for c in ("bytes", "sha256")} for nome in PARQUETS}


def _conferir(nome: str, dados: bytes, declarado: dict, onde: str) -> None:
    if len(dados) != declarado["bytes"]:
        raise ErroNoAr(f"{onde}: tem {len(dados)} bytes, e {RESUMO} declara {declarado['bytes']}")
    if rede.sha256(dados) != declarado["sha256"]:
        raise ErroNoAr(f"{onde}: não confere com o SHA-256 de {RESUMO}")


# ---------------------------------------------------------------------------------------------------------------
# Base isolada


def arquivos_da_versao(raiz: Path, pasta: str) -> list[str]:
    """Os três arquivos da base em `raiz`, uma pasta com a estrutura do site, ou nenhum, se ela não está lá. ErroNoAr se há na pasta dela
    arquivo a mais ou a menos, ou um Parquet que não é o que sim_sinasc.json descreve: o manifesto não registra o que não confere."""
    base = Path(raiz) / pasta
    no_disco = {p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file()} if base.is_dir() else set()
    if not no_disco:
        return []
    if no_disco != set(ARQUIVOS):
        raise ErroNoAr(f"{base}: os arquivos não são os três da base (a mais: {sorted(no_disco - set(ARQUIVOS))}; faltam: "
                       f"{sorted(set(ARQUIVOS) - no_disco)})")
    for nome, declarado in _declarados((base / RESUMO).read_bytes(), str(base / RESUMO)).items():
        _conferir(nome, (base / nome).read_bytes(), declarado, str(base / nome))
    return [f"{pasta}/{nome}" for nome in ARQUIVOS]


def isolada(regras: dict) -> dict[str, dict]:
    """O SIM e o SINASC como base isolada (isoladas.bases), ou nada, enquanto o catálogo não mandar publicar."""
    if not sim_sinasc.publicar_no_site(regras):
        return {}
    pasta = sim_sinasc.pasta_no_site(regras)

    def conferir(copia: Path) -> str | None:
        """O que impede a página de ser desenhada com a versão que está no site: arquivo que falta ou que o catálogo de hoje já não
        descreve. Se o catálogo contradiz um ano congelado, a base não sai do site: ErroDeRegras para o job, como na coleta."""
        from . import site_sim_sinasc
        try:
            arquivos_da_versao(copia, pasta)
            anos = json.loads((copia / pasta / RESUMO).read_text(encoding="utf-8"))["anos"]
            sim_sinasc.conferir_congelados(regras, {(nome, int(ano)): item for nome, itens in anos.items() for ano, item in itens.items()})
            site_sim_sinasc.carregar(copia / pasta)
        except (ErroNoAr, site_sim_sinasc.ErroSimSinasc) as erro:
            return str(erro)
        return None

    return {sim_sinasc.BASE: {"rotulo": "Óbitos e nascidos vivos", "listar": lambda raiz: arquivos_da_versao(raiz, pasta),
                              "reconhecer": [f"{pasta}/{nome}" for nome in ARQUIVOS].__contains__, "conferir": conferir}}


# ---------------------------------------------------------------------------------------------------------------
# Consulta ao site


def _descartar(destino: Path, novo: Path) -> None:
    """Apaga a consulta anterior, antes de qualquer pedido. Pasta que não é de uma consulta não é apagada."""
    if destino.exists():
        if not destino.is_dir() or (any(destino.iterdir()) and not (destino / ESTADO).is_file()):
            raise ErroNoAr(f"{destino} já existe e não é de uma consulta (falta {ESTADO}): escolha outra pasta")
        shutil.rmtree(destino)
    if novo.exists():
        shutil.rmtree(novo)


def _registrada(manifesto: Path) -> dict | None:
    """A última versão que foi ao ar, pelo manifesto/publicado.json, ainda que já tenha saído do site."""
    try:
        return isoladas.ja_publicada(json.loads(Path(manifesto).read_text(encoding="utf-8"))["bases"].get(sim_sinasc.BASE))
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as erro:
        raise ErroNoAr(f"{manifesto}: não deu para saber se o SIM e o SINASC já foram publicados ({type(erro).__name__}: {erro})") from None


def consultar(destino: Path, regras: dict, pedir=rede.pedir, site: str | None = None, agora: datetime | None = None,
              manifesto: Path | None = None) -> dict:
    """Baixa a versão no ar para `destino` e devolve o que gravou em estado.json. ErroNoAr se não der para saber qual é, se ela não é a que
    o `manifesto` registra, ou se não há nenhuma no site e ele registra que já houve."""
    destino, instante = Path(destino).resolve(), agora or datetime.now(timezone.utc)
    site, pasta = (site or projeto.SITE).rstrip("/") + "/", sim_sinasc.pasta_no_site(regras)
    base = f"{site}{pasta}/"
    # A marca evita uma cópia velha do cache do host, que misturaria duas versões.
    marca = f"?consulta={instante:%Y%m%dT%H%M%S}"
    novo = destino.with_name(f".{destino.name}.novo")
    _descartar(destino, novo)
    registrada = _registrada(manifesto) if manifesto is not None else None
    da_registrada = registrada and f"(execução {registrada['execucao']}, coleta de {registrada['coletado_em']})"

    def baixar(url: str) -> rede.Resposta:
        try:
            return pedir(url + marca, descomprimir=False)
        except rede.ErroDeRede as erro:
            # Nunca como ErroDeRede: esse é o da fonte, que se isola.
            raise ErroNoAr(f"Não consegui consultar a versão no ar do SIM e do SINASC: {erro}") from None

    estado, baixados = {"existe": False, "consultado_em": instante.strftime("%Y-%m-%dT%H:%M:%SZ")}, {}
    resumo = baixar(base + RESUMO)
    if resumo.status == 404:
        if (raiz := baixar(site)).status != 200:
            raise ErroNoAr(f"Não consegui consultar a versão no ar do SIM e do SINASC: HTTP 404 em {base + RESUMO}, e o site respondeu HTTP {raiz.status}")
        if registrada:
            raise ErroNoAr(
                f"{base + RESUMO} respondeu 404, mas {Path(manifesto).name} registra uma versão do SIM e do SINASC que já foi ao ar {da_registrada}. "
                "Não é a primeira publicação: os anos daquela versão estão congelados, e só podem ser copiados dos arquivos dela. "
                "Enquanto isso não se resolve, publicacao: {site: false} em catalogo/sim_sinasc.yaml deixa o resto do site sair")
        estado["motivo"] = "primeira publicação"
    elif resumo.status != 200:
        raise ErroNoAr(f"Não consegui consultar a versão no ar do SIM e do SINASC: HTTP {resumo.status} em {base + RESUMO}")
    else:
        baixados[RESUMO] = resumo.corpo
        for nome, declarado in _declarados(resumo.corpo, base + RESUMO).items():
            resposta = baixar(base + nome)
            if resposta.status != 200:
                raise ErroNoAr(f"Não consegui consultar a versão no ar do SIM e do SINASC: HTTP {resposta.status} em {base + nome}")
            _conferir(nome, resposta.corpo, declarado, base + nome)
            baixados[nome] = resposta.corpo
        estado |= {"existe": True, "arquivos": {nome: _medida(dados) for nome, dados in baixados.items()}}
        if registrada and registrada["arquivos"] != {f"{pasta}/{nome}": item for nome, item in estado["arquivos"].items()}:
            raise ErroNoAr(
                f"{base}: a versão que está no site não é a que {Path(manifesto).name} registra {da_registrada}. Os anos "
                "publicados são copiados dela, e não dá para saber qual das duas vale. Se a execução anterior publicou e parou antes de gravar o manifesto, rode "
                "de novo os jobs dela que falharam")
    # Só depois de tudo conferido, e de uma vez: a pasta com o nome certo é sempre de uma consulta que terminou.
    try:
        novo.mkdir(parents=True)
        for nome, dados in baixados.items():
            (novo / nome).write_bytes(dados)
        (novo / ESTADO).write_text(json.dumps(estado, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        novo.rename(destino)
    finally:
        if novo.exists():
            shutil.rmtree(novo)
    return estado


def pasta_no_ar(pasta: Path) -> Path | None:
    """A pasta com a versão no ar, ou None na primeira publicação.

    Aceita a pasta de `consultar`, conferida de novo com o estado.json dela, e uma saída de `pipeline.sim_sinasc coletar` escolhida à mão,
    que não tem estado.json. Sem nenhum dos dois, para: não dá para saber se há versão no ar."""
    pasta = Path(pasta)
    caminho, no_disco = pasta / ESTADO, {p.relative_to(pasta).as_posix() for p in pasta.rglob("*") if p.is_file()}
    if ESTADO not in no_disco:
        if RESUMO in no_disco:
            return pasta
        raise ErroNoAr(f"{pasta}: sem {ESTADO} nem {RESUMO}, não dá para saber se há versão no ar do SIM e do SINASC. Rode antes "
                       "`python -m pipeline.sim_sinasc_no_ar consultar`")
    try:
        estado = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError) as erro:
        raise ErroNoAr(f"{caminho}: não é um JSON válido ({erro})") from None
    existe = estado.get("existe") if isinstance(estado, dict) else None
    if type(existe) is not bool or (existe and not (isinstance(estado.get("arquivos"), dict) and set(estado["arquivos"]) == set(ARQUIVOS))):
        raise ErroNoAr(f"{caminho}: não é o estado de uma consulta")
    esperados = {ESTADO, *(ARQUIVOS if existe else ())}
    if no_disco != esperados:
        raise ErroNoAr(f"{pasta}: {ESTADO} diz que {'há' if existe else 'não há'} versão no ar, e a pasta não corresponde (a mais: "
                       f"{sorted(no_disco - esperados)}; faltam: {sorted(esperados - no_disco)})")
    for nome, item in (estado["arquivos"] if existe else {}).items():
        if _medida((pasta / nome).read_bytes()) != item:
            raise ErroNoAr(f"{pasta / nome}: diferente do que a consulta baixou")
    return pasta if existe else None


# ---------------------------------------------------------------------------------------------------------------
# Linha de comando


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.sim_sinasc_no_ar")
    sub = parser.add_subparsers(dest="comando", required=True)
    sub.add_parser("publicacao")
    sub.add_parser("segue").add_argument("--coleta", type=Path, required=True)
    p = sub.add_parser("consultar")
    p.add_argument("--destino", type=Path, required=True)
    p.add_argument("--manifesto", type=Path, help="manifesto/publicado.json: a versão no site precisa ser a que ele registra, e, se ele registra "
                                                  "alguma, um 404 não é a primeira publicação")
    args = parser.parse_args(argv)
    try:
        regras = sim_sinasc.carregar_regras()
        if args.comando == "publicacao":
            print(f"publicar={'true' if sim_sinasc.publicar_no_site(regras) else 'false'}")
        elif args.comando == "segue":
            segue = sim_sinasc.publicar_no_site(regras) and not isoladas.reprovou(sim_sinasc.BASE, args.coleta)
            print(f"segue={'true' if segue else 'false'}")
        else:
            estado = consultar(args.destino, regras, manifesto=args.manifesto)
            print("SIM e SINASC no ar: " + (f"{len(estado['arquivos'])} arquivos" if estado["existe"] else f"nenhuma versão; {estado['motivo']}"))
    except (ErroNoAr, sim_sinasc.ErroDeRegras, isoladas.ErroDeIsolamento) as erro:
        print(f"::error title=SIM e SINASC no ar::{erro}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
