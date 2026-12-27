"""A educação no site publicado: se o catálogo manda publicar, a versão que está no ar e o que ela é como base isolada.

    python -m pipeline.educacao_no_ar publicacao
        publicar=true ou publicar=false, por publicacao.site de catalogo/educacao.yaml. A saída vai para $GITHUB_OUTPUT, e
        por isso os erros saem em stderr.

    python -m pipeline.educacao_no_ar segue --coleta build/coleta
        segue=true ou segue=false, também para $GITHUB_OUTPUT: false se a consulta ou a coleta do INEP reprovou nesta execução
        (reprovadas.json). Os passos seguintes da educação são pulados, e ela fica com a versão que está no site.

    python -m pipeline.educacao_no_ar consultar --destino build/educacao-no-ar [--manifesto manifesto/publicado.json]
        Baixa do site o educacao.json e os Parquets que ele lista, confere o tamanho e o SHA-256 de cada um e grava tudo em
        PASTA, com estado.json. É a pasta que `python -m pipeline.educacao construir --no-ar` recebe.

"Não existe" e "não consegui consultar" são diferentes. Só um 404 em educacao.json com o site respondendo é a primeira
publicação, e só se o manifesto não registrar versão nenhuma. Qualquer outra falha para com erro, inclusive a versão no site que não é
a do manifesto: os anos publicados são copiados da que foi baixada (educacao_versoes), a coleta deixou de fora os que o manifesto
registra, e coletá-los de novo daria uma segunda versão deles a quem guardou a primeira. Uma consulta que falha não deixa pasta
nenhuma, nem a de antes: o que há em PASTA é sempre de uma consulta que terminou.

Só precisa de requirements.txt: o Publicar roda os três comandos antes de instalar as dependências da educação.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

from . import isoladas, projeto, rede

CATALOGO = Path(__file__).resolve().parent.parent / "catalogo" / "educacao.yaml"
BASE = "inep_educacao"                                      # o id da base, em reprovadas.json e no manifesto
RESUMO = "educacao.json"
ESTADO = "estado.json"
PASTA = re.compile(r"dados/[a-z0-9_-]+")
# Os únicos nomes que viram caminho no disco: nada de "..", barra invertida, letra de unidade ou outra pasta.
PARQUET = re.compile(r"ideb\.parquet|ano=([0-9]{4})/[a-z0-9_]+\.parquet")
SHA256 = re.compile(r"[0-9a-f]{64}")


class ErroNoAr(RuntimeError):
    """A versão no ar não pôde ser consultada ou conferida, ou as regras de publicação estão erradas."""


# ---------------------------------------------------------------------------------------------------------------
# Regras


def problema_nas_regras(regras) -> str | None:
    """O que há de errado em `publicacao` e `superficie`, ou None. educacao.validar usa a mesma conferência."""
    publicacao, superficie = (regras.get(c) if isinstance(regras, dict) else None for c in ("publicacao", "superficie"))
    if not isinstance(publicacao, dict) or set(publicacao) != {"site"} or type(publicacao["site"]) is not bool:
        return "publicacao só aceita site, como true ou false"
    if not isinstance(superficie, dict) or set(superficie) != {"pasta"} or not PASTA.fullmatch(str(superficie["pasta"])):
        return "superficie só aceita pasta, como dados/educacao"
    return None


def _exigir_regras(regras) -> dict:
    if problema := problema_nas_regras(regras):
        raise ErroNoAr(f"catalogo/educacao.yaml: {problema}")
    return regras


def carregar_regras(caminho: Path | None = None) -> dict:
    """catalogo/educacao.yaml, com só estas duas chaves conferidas: o resto é de educacao.validar, que precisa do numpy."""
    caminho = Path(caminho or CATALOGO)
    try:
        regras = yaml.safe_load(caminho.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as erro:
        raise ErroNoAr(f"{caminho}: não foi possível ler as regras ({erro})") from None
    return _exigir_regras(regras)


def publicar_no_site(regras: dict) -> bool:
    return _exigir_regras(regras)["publicacao"]["site"]


def pasta_no_site(regras: dict) -> str:
    return _exigir_regras(regras)["superficie"]["pasta"]


# ---------------------------------------------------------------------------------------------------------------
# Base isolada


def arquivos_da_versao(raiz: Path, pasta: str) -> list[str]:
    """Os arquivos da educação em `raiz`, uma pasta com a estrutura do site: educacao.json e os Parquets que ele lista, ou nenhum,
    se ela não está lá. ErroNoAr se há na pasta dela arquivo a mais ou a menos."""
    base = Path(raiz) / pasta
    no_disco = {p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file()} if base.is_dir() else set()
    if not no_disco:
        return []
    if RESUMO not in no_disco:
        raise ErroNoAr(f"{base}: há arquivos da educação, mas falta {RESUMO}")
    nomes = [RESUMO, *_declarados((base / RESUMO).read_bytes(), f"{base / RESUMO}")[1]]
    if no_disco != set(nomes):
        raise ErroNoAr(f"{base}: os arquivos não são os que {RESUMO} lista (a mais: {sorted(no_disco - set(nomes))}; faltam: "
                       f"{sorted(set(nomes) - no_disco)})")
    return [f"{pasta}/{nome}" for nome in nomes]


def isolada(regras: dict) -> dict[str, dict]:
    """A educação como base isolada (isoladas.bases), ou nada, enquanto o catálogo não mandar publicar."""
    if not publicar_no_site(regras):
        return {}
    pasta = pasta_no_site(regras)

    def reconhecer(caminho: str) -> bool:
        nome = caminho.removeprefix(f"{pasta}/")
        return nome != caminho and (nome == RESUMO or PARQUET.fullmatch(nome) is not None)

    def conferir(copia: Path) -> str | None:
        """O que impede a página de ser desenhada com a versão que está no site: arquivo que falta ou que as regras de hoje já
        não descrevem. Se um ano publicado saiu do catálogo, a base não sai do site: ErroDeRegras para o job, como na coleta."""
        from . import inep, site_educacao
        try:
            inep.conferir_congelados(inep.carregar_regras(), _anos_dos_arquivos(arquivos_da_versao(copia, pasta)))
            site_educacao.conferir_mantida(copia / pasta)
        except (ErroNoAr, site_educacao.ErroEducacao) as erro:
            return str(erro)
        return None

    return {BASE: {"rotulo": "Educação", "listar": lambda raiz: arquivos_da_versao(raiz, pasta), "reconhecer": reconhecer,
                   "conferir": conferir}}


# ---------------------------------------------------------------------------------------------------------------
# Consulta ao site


def _declarados(bruto: bytes, onde: str) -> tuple[list[int], dict[str, dict]]:
    """(anos, {Parquet: {bytes, sha256}}) de um educacao.json publicado. O resto dele, educacao_versoes.ler_no_ar confere."""
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroNoAr(f"{onde}: {mensagem}")

    try:
        resumo = json.loads(bruto.decode("utf-8"))
    except ValueError as erro:
        raise ErroNoAr(f"{onde}: não é um JSON válido ({erro})") from None
    exigir(isinstance(resumo, dict) and resumo.get("publicavel") is True, "não é o resumo de uma versão publicável")
    anos, arquivos = resumo.get("anos"), resumo.get("arquivos")
    exigir(isinstance(anos, dict) and anos and all(re.fullmatch("[0-9]{4}", a) for a in anos), "sem a lista de anos")
    exigir(isinstance(arquivos, dict) and arquivos, "sem a lista de arquivos")
    for nome, item in arquivos.items():
        partes = PARQUET.fullmatch(nome)
        exigir(partes, f"arquivo fora de ano=AAAA/*.parquet e de ideb.parquet: {nome!r}")
        exigir(partes[1] is None or partes[1] in anos, f"{nome} é de um ano que não está na lista de anos")
        exigir(isinstance(item, dict) and type(item.get("bytes")) is int and item["bytes"] > 0
               and isinstance(item.get("sha256"), str) and SHA256.fullmatch(item["sha256"]), f"{nome} sem o tamanho ou o SHA-256")
    return sorted(map(int, anos)), {nome: {c: item[c] for c in ("bytes", "sha256")} for nome, item in arquivos.items()}


def _descartar(destino: Path, novo: Path) -> None:
    """Apaga a consulta anterior, antes de qualquer pedido. Pasta que não é de uma consulta não é apagada."""
    if destino.exists():
        if not destino.is_dir() or (any(destino.iterdir()) and not (destino / ESTADO).is_file()):
            raise ErroNoAr(f"{destino} já existe e não é de uma consulta (falta {ESTADO}): escolha outra pasta")
        shutil.rmtree(destino)
    if novo.exists():
        shutil.rmtree(novo)


def _anos_dos_arquivos(caminhos) -> list[int]:
    """Os anos do Censo Escolar com alguma tabela entre `caminhos`, os do site: são os publicados."""
    return sorted({int(ano) for caminho in caminhos for ano in re.findall(r"/ano=([0-9]{4})/", caminho)})


def anos_publicados(manifesto: Path) -> list[int]:
    """Os anos do Censo Escolar que já foram ao ar e estão congelados, pelo manifesto/publicado.json, sem pedir nada à rede."""
    return _anos_dos_arquivos((_registrada(manifesto) or {}).get("arquivos") or {})


def _registrada(manifesto: Path) -> dict | None:
    """A última versão da educação que foi ao ar, pelo manifesto/publicado.json, ainda que já tenha saído do site."""
    try:
        return isoladas.ja_publicada(json.loads(Path(manifesto).read_text(encoding="utf-8"))["bases"].get(BASE))
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as erro:
        raise ErroNoAr(f"{manifesto}: não deu para saber se a educação já foi publicada ({type(erro).__name__}: {erro})") from None


def consultar(destino: Path, regras: dict, pedir=rede.pedir, site: str | None = None, agora: datetime | None = None,
              manifesto: Path | None = None) -> dict:
    """Baixa a versão no ar para `destino` e devolve o que gravou em estado.json. ErroNoAr se não der para saber qual é, ou se ela
    não é a que o `manifesto` registra, inclusive por não haver nenhuma no site. A data da coleta vem dele: a versão publicada até
    27/12/2026 não a diz."""
    destino, instante = Path(destino).resolve(), agora or datetime.now(timezone.utc)
    site, pasta = (site or projeto.SITE).rstrip("/") + "/", pasta_no_site(regras)
    base = f"{site}{pasta}/"
    # A marca evita uma cópia velha do cache do host, que misturaria duas versões.
    marca = f"?consulta={instante:%Y%m%dT%H%M%S}"
    novo = destino.with_name(f".{destino.name}.novo")
    _descartar(destino, novo)
    registrada = _registrada(manifesto) if manifesto is not None else None
    da_registrada = f"(execução {registrada['execucao']}, coleta de {registrada['coletado_em']})" if registrada else ""

    def baixar(url: str, **opcoes) -> rede.Resposta:
        try:
            return pedir(url + marca, **opcoes)
        except rede.ErroDeRede as erro:
            raise ErroNoAr(f"Não consegui consultar a versão no ar da educação: {erro}") from None

    def gravar(nome: str, dados: bytes) -> None:
        (novo / nome).parent.mkdir(parents=True, exist_ok=True)
        (novo / nome).write_bytes(dados)

    estado = {"existe": False, "consultado_em": instante.strftime("%Y-%m-%dT%H:%M:%SZ")}
    try:
        resumo = baixar(base + RESUMO, descomprimir=False)
        if resumo.status == 404:
            raiz = baixar(site)
            if raiz.status != 200:
                raise ErroNoAr(f"Não consegui consultar a versão no ar da educação: HTTP 404 em {base + RESUMO}, e o site respondeu "
                               f"HTTP {raiz.status}")
            if registrada:
                raise ErroNoAr(
                    f"{base + RESUMO} respondeu 404, mas {Path(manifesto).name} registra uma versão da educação que já foi ao ar {da_registrada}. "
                    "Não é a primeira publicação: os anos daquela versão estão congelados, e só podem ser copiados dos arquivos dela. "
                    "Enquanto isso não se resolve, publicacao: {site: false} em catalogo/educacao.yaml deixa o resto do site sair")
            estado["motivo"] = "primeira publicação"
        elif resumo.status != 200:
            raise ErroNoAr(f"Não consegui consultar a versão no ar da educação: HTTP {resumo.status} em {base + RESUMO}")
        else:
            anos, arquivos = _declarados(resumo.corpo, base + RESUMO)
            gravar(RESUMO, resumo.corpo)
            for nome, item in arquivos.items():
                resposta = baixar(base + nome, descomprimir=False)
                if resposta.status != 200:
                    raise ErroNoAr(f"Não consegui consultar a versão no ar da educação: HTTP {resposta.status} em {base + nome}")
                if len(resposta.corpo) != item["bytes"]:
                    raise ErroNoAr(f"{base + nome}: tem {len(resposta.corpo)} bytes, e {RESUMO} declara {item['bytes']}")
                if rede.sha256(resposta.corpo) != item["sha256"]:
                    raise ErroNoAr(f"{base + nome}: não confere com o SHA-256 de {RESUMO}")
                gravar(nome, resposta.corpo)
            do_resumo = {"bytes": len(resumo.corpo), "sha256": rede.sha256(resumo.corpo)}
            estado |= {"existe": True, "anos": anos, "arquivos": {RESUMO: do_resumo, **arquivos}}
            if registrada:
                if registrada["arquivos"] != {f"{pasta}/{nome}": item for nome, item in estado["arquivos"].items()}:
                    raise ErroNoAr(
                        f"{base}: a versão que está no site não é a que {Path(manifesto).name} registra {da_registrada}. Os anos publicados são "
                        "copiados dela, e não dá para saber qual das duas vale. Se a execução anterior publicou e parou antes de gravar o "
                        "manifesto, rode de novo os jobs dela que falharam")
                estado["coletado_em"] = registrada["coletado_em"]
        gravar(ESTADO, (json.dumps(estado, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
        novo.rename(destino)
    finally:
        if novo.exists():
            shutil.rmtree(novo)
    return estado


def pasta_no_ar(pasta: Path) -> Path | None:
    """A pasta com a versão no ar, ou None na primeira publicação.

    Aceita a pasta de `consultar`, conferida de novo com o estado.json dela, e uma saída de `pipeline.educacao construir`
    escolhida à mão, que não tem estado.json. Sem nenhum dos dois, para: não dá para saber se há versão no ar."""
    pasta = Path(pasta)
    caminho, resumo = pasta / ESTADO, pasta / RESUMO
    if not caminho.exists():
        if resumo.is_file():
            return pasta
        raise ErroNoAr(f"{pasta}: sem {ESTADO} nem {RESUMO}, não dá para saber se há versão no ar da educação. Rode antes "
                       "`python -m pipeline.educacao_no_ar consultar`")
    try:
        estado = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError) as erro:
        raise ErroNoAr(f"{caminho}: não é um JSON válido ({erro})") from None
    if not isinstance(estado, dict) or type(estado.get("existe")) is not bool or not isinstance(estado.get("arquivos", {}), dict):
        raise ErroNoAr(f"{caminho}: não é o estado de uma consulta")
    if not estado["existe"]:
        if resumo.exists():
            raise ErroNoAr(f"{pasta}: {ESTADO} diz que não há versão no ar, mas {RESUMO} está na pasta")
        return None
    if not resumo.is_file():
        raise ErroNoAr(f"{pasta}: {ESTADO} diz que há versão no ar, mas falta {RESUMO}")
    for nome, item in estado.get("arquivos", {}).items():
        arquivo = pasta / nome
        if not arquivo.is_file() or rede.sha256(arquivo.read_bytes()) != (item or {}).get("sha256"):
            raise ErroNoAr(f"{arquivo}: ausente ou diferente do que a consulta baixou")
    return pasta


# ---------------------------------------------------------------------------------------------------------------
# Linha de comando


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.educacao_no_ar")
    sub = parser.add_subparsers(dest="comando", required=True)
    sub.add_parser("publicacao")
    sub.add_parser("segue").add_argument("--coleta", type=Path, required=True)
    p = sub.add_parser("consultar")
    p.add_argument("--destino", type=Path, required=True)
    p.add_argument("--manifesto", type=Path,
                   help="manifesto/publicado.json: se ele registra a educação, um 404 não é a primeira publicação, e a versão no site precisa ser a dele")
    args = parser.parse_args(argv)
    try:
        regras = carregar_regras()
        if args.comando == "publicacao":
            print(f"publicar={'true' if publicar_no_site(regras) else 'false'}")
        elif args.comando == "segue":
            print(f"segue={'true' if publicar_no_site(regras) and not isoladas.reprovou(BASE, args.coleta) else 'false'}")
        else:
            estado = consultar(args.destino, regras, manifesto=args.manifesto)
            print("Educação no ar: " + (f"{len(estado['arquivos'])} arquivos, anos {', '.join(map(str, estado['anos']))}"
                                        if estado["existe"] else f"nenhuma versão; {estado['motivo']}"))
    except (ErroNoAr, isoladas.ErroDeIsolamento) as erro:
        print(f"::error title=Educação no ar::{erro}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
