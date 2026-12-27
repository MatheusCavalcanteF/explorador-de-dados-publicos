"""Linha de comando do pipeline. Cada etapa grava em build/coleta, que o workflow passa adiante.

    python -m pipeline releases   --destino build/release   (partição fechada do Censo; falha ao consultar para)
    python -m pipeline no-ar      --destino build/no-ar     (versão no ar do SIH, a superfície no site; idem)
    python -m pipeline coletar    --saida build/coleta [--censo-release arquivo] [--anterior manifesto/ibge.json]
                                  (lista de municípios, estimativa mais recente, Censo 2022 e população por ano)
    python -m pipeline alcance    --saida build/coleta
    python -m pipeline diagnostico --saida build/diagnostico [--resumo arquivo.md] [--pular inep ...]
    python -m pipeline inep       --saida build/inep [--resumo arquivo.md]
    python -m pipeline manter     --coleta build/coleta --manifesto manifesto/publicado.json --destino build/mantidos
                                  (das bases isoladas que reprovaram, a versão no site, conferida com o manifesto; o PIB, a
                                  agropecuária, o CNES, o TSE, o Siconfi, o INPE, a educação e o SIM com o SINASC só entram nelas quando
                                  o catálogo de cada um manda publicar)
    python -m pipeline construir  --coleta build/coleta --saida build/site [--links manifesto/links.json] [--execucao ID]
                                  [--mantidos build/mantidos]  (grava build/coleta/publicado.json)
                                  [--sih-local PASTA]  (só local: SIH nas páginas sem mudar o catálogo; para no CI)
                                  [--educacao PASTA]  (publica a educação: só com publicacao.site: true em catalogo/educacao.yaml)
                                  [--educacao-local PASTA]  (só local: educação nas páginas sem mudar o catálogo; para no CI)
                                  [--pib PASTA]  (publica o PIB: só com publicacao.site: true em catalogo/pib.yaml)
                                  [--pib-local PASTA]  (só local: PIB nas páginas sem mudar o catálogo; para no CI)
                                  [--agropecuaria PASTA]  (publica a agropecuária: só com publicacao.site: true em
                                  catalogo/agropecuaria.yaml)
                                  [--agropecuaria-local PASTA]  (só local: lavouras e rebanhos nas páginas; para no CI)
                                  [--cnes PASTA]  (publica o CNES: só com publicacao.site: true em catalogo/cnes.yaml)
                                  [--cnes-local PASTA]  (só local: leitos e estabelecimentos de saúde nas páginas; para no CI)
                                  [--sim-sinasc PASTA]  (publica óbitos e nascidos vivos: só com publicacao.site: true em
                                  catalogo/sim_sinasc.yaml)
                                  [--sim-sinasc-local PASTA]  (só local: óbitos e nascidos vivos nas páginas; para no CI)
                                  [--siconfi PASTA]  (publica as finanças públicas: só com publicacao.site: true em catalogo/siconfi.yaml)
                                  [--siconfi-local PASTA]  (só local: finanças públicas nas páginas; para no CI)
                                  [--tse PASTA]  (publica as eleições: só com publicacao.site: true em catalogo/tse.yaml)
                                  [--tse-local PASTA]  (só local: eleições nas páginas; para no CI)
                                  [--inpe PASTA]  (publica o desmatamento e os focos de queimada: só com publicacao.site: true em
                                  catalogo/inpe.yaml)
                                  [--inpe-local PASTA]  (só local: desmatamento e focos de queimada nas páginas; para no CI)
                                  [--construtor]  (só local: página de consulta sem mudar projeto.yaml; para no CI)
    python -m pipeline hospedagem --coleta build/coleta --site build/site --url URL --execucao ID
    python -m pipeline links      --coleta build/coleta
    python -m pipeline manifesto  --coleta build/coleta --saida manifesto
    python -m pipeline exigir     --coleta build/coleta
    python -m pipeline sih        --coleta build/coleta --trabalho build/sih --saida build/sih-medicao
                                  [--ufs RR SP] [--anos 2025 2026] [--processos 4] [--origem-local pasta]
                                  [--anterior superficie.parquet|particoes | --no-ar build/no-ar] [--sem-reaproveitar]
                                  (herda o padrão dos períodos fechados e roda o ataque conjunto com ela; com as
                                  mesmas regras, copia dela os anos fechados, a menos que --sem-reaproveitar)
    python -m pipeline publicacao --base sih   (publicar=true ou false, pelo catálogo)

O SIH precisa de requirements-sih.txt e só é importado no próprio comando: o Publicar não depende dele. A educação tem os
próprios comandos: pipeline.inep, pipeline.educacao e pipeline.educacao_no_ar. O PIB, a agropecuária, o CNES, o TSE, o Siconfi e o INPE também:
pipeline.pib, pipeline.agropecuaria, pipeline.cnes, pipeline.tse, pipeline.siconfi e pipeline.inpe. E o SIM com o SINASC: pipeline.sim_sinasc e pipeline.sim_sinasc_no_ar.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import (alcance, catalogo, diagnostico, hospedagem, ibge, isoladas, links, manifesto, populacao_por_ano, projeto,
               rede, release, saidas, site)


def _estimativa_no_site():
    """O Parquet que está no ar, para achar os municípios revisados. Só é pedido quando a estimativa mudou."""
    url = f"{projeto.SITE}{site.PARQUET}?coleta={datetime.now(timezone.utc):%Y%m%dT%H%M%S}"
    resposta = rede.pedir(url)
    if resposta.status != 200:
        raise rede.ErroDeRede(f"HTTP {resposta.status} em {url}")
    return site.estimativa_publicada(resposta.corpo)


def _diagnostico(resultado: dict, saida: Path, nome: str, resumo: Path | None) -> None:
    _gravar(saida / f"{nome}.json", resultado)
    texto = diagnostico.resumo(resultado)
    (saida / "resumo.md").write_text(texto, encoding="utf-8")
    if resumo:
        # No GitHub é o $GITHUB_STEP_SUMMARY, que outros passos também escrevem.
        with resumo.open("a", encoding="utf-8") as arquivo:
            arquivo.write(texto)
    for chave, item in resultado["fontes"].items():
        print(f"{chave}: {'ok' if item['ok'] else 'FALHOU em ' + item['falhou_em']} ({item['ms_total']} ms)")


def _ler(caminho: Path):
    return json.loads(caminho.read_text(encoding="utf-8"))


def _gravar(caminho: Path, valor) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(valor, ensure_ascii=False, indent=1), encoding="utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline")
    sub = parser.add_subparsers(dest="comando", required=True)
    sub.add_parser("releases").add_argument("--destino", type=Path, required=True)
    sub.add_parser("no-ar").add_argument("--destino", type=Path, required=True)
    sub.add_parser("publicacao").add_argument("--base", required=True)
    p = sub.add_parser("coletar")
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--censo-release", type=Path)
    # Manifesto da coleta anterior: a mudança é detectada pelo hash dos valores, comparado com ele.
    p.add_argument("--anterior", type=Path)
    sub.add_parser("alcance").add_argument("--saida", type=Path, required=True)
    p = sub.add_parser("diagnostico")
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--resumo", type=Path)
    p.add_argument("--pular", nargs="*", default=[], choices=[a["nome"] for a in diagnostico.ALVOS])
    p = sub.add_parser("inep")
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--resumo", type=Path)
    p = sub.add_parser("manter")
    p.add_argument("--coleta", type=Path, required=True)
    p.add_argument("--manifesto", type=Path, required=True)
    p.add_argument("--destino", type=Path, required=True)
    p = sub.add_parser("construir")
    p.add_argument("--coleta", type=Path, required=True)
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--links", type=Path)
    p.add_argument("--execucao", default="local")
    # A pasta de `manter`. Com ela, toda base isolada precisa ter sido construída ou ter passado por `manter`.
    p.add_argument("--mantidos", type=Path)
    # Partições de uma execução local do SIH (trabalho/particoes). Só para conferir no navegador: não muda o
    # catálogo, que segue com publicacao.site: false, e para com erro no CI.
    p.add_argument("--sih-local", type=Path)
    # Tabelas da educação (build/educacao), de uma forma ou de outra. --educacao publica, e só se catalogo/educacao.yaml
    # mandar. --educacao-local é só para conferir no navegador: não muda o catálogo e para com erro no CI.
    origem = p.add_mutually_exclusive_group()
    origem.add_argument("--educacao", type=Path)
    origem.add_argument("--educacao-local", type=Path)
    # Saída de `python -m pipeline.pib coletar` (build/pib), com a mesma diferença: --pib publica, e só se catalogo/pib.yaml
    # mandar; --pib-local é só para conferir no navegador.
    origem = p.add_mutually_exclusive_group()
    origem.add_argument("--pib", type=Path)
    origem.add_argument("--pib-local", type=Path)
    # Saída de `python -m pipeline.agropecuaria coletar` (build/agropecuaria), também de duas formas: --agropecuaria publica, e só
    # se catalogo/agropecuaria.yaml mandar; --agropecuaria-local é só para conferir no navegador.
    origem = p.add_mutually_exclusive_group()
    origem.add_argument("--agropecuaria", type=Path)
    origem.add_argument("--agropecuaria-local", type=Path)
    # Saída de `python -m pipeline.cnes coletar` (build/cnes), também de duas formas: --cnes publica, e só se catalogo/cnes.yaml
    # mandar; --cnes-local é só para conferir no navegador.
    origem = p.add_mutually_exclusive_group()
    origem.add_argument("--cnes", type=Path)
    origem.add_argument("--cnes-local", type=Path)
    # Saída de `python -m pipeline.sim_sinasc coletar` (build/sim_sinasc), também de duas formas: --sim-sinasc publica, e só se
    # catalogo/sim_sinasc.yaml mandar; --sim-sinasc-local é só para conferir no navegador.
    origem = p.add_mutually_exclusive_group()
    origem.add_argument("--sim-sinasc", type=Path)
    origem.add_argument("--sim-sinasc-local", type=Path)
    # A Release de `python -m pipeline.siconfi baixar`, ou a saída de `coletar` (build/siconfi), também de duas formas: --siconfi publica, e
    # só se catalogo/siconfi.yaml mandar; --siconfi-local é só para conferir no navegador.
    origem = p.add_mutually_exclusive_group()
    origem.add_argument("--siconfi", type=Path)
    origem.add_argument("--siconfi-local", type=Path)
    # Saída de `python -m pipeline.tse coletar` (build/tse), também de duas formas: --tse publica, e só se catalogo/tse.yaml mandar;
    # --tse-local é só para conferir no navegador.
    origem = p.add_mutually_exclusive_group()
    origem.add_argument("--tse", type=Path)
    origem.add_argument("--tse-local", type=Path)
    # Saída de `python -m pipeline.inpe coletar` (build/inpe), também de duas formas: --inpe publica, e só se catalogo/inpe.yaml mandar;
    # --inpe-local é só para conferir no navegador.
    origem = p.add_mutually_exclusive_group()
    origem.add_argument("--inpe", type=Path)
    origem.add_argument("--inpe-local", type=Path)
    # Página de consulta e link das páginas de município, com a chave de projeto.yaml desligada. Só local.
    p.add_argument("--construtor", action="store_true")
    p = sub.add_parser("hospedagem")
    p.add_argument("--coleta", type=Path, required=True)
    p.add_argument("--site", type=Path, required=True)
    p.add_argument("--url", required=True)
    p.add_argument("--execucao", required=True)
    sub.add_parser("links").add_argument("--coleta", type=Path, required=True)
    p = sub.add_parser("manifesto")
    p.add_argument("--coleta", type=Path, required=True)
    p.add_argument("--saida", type=Path, required=True)
    sub.add_parser("exigir").add_argument("--coleta", type=Path, required=True)
    p = sub.add_parser("sih")
    p.add_argument("--coleta", type=Path, required=True)
    p.add_argument("--trabalho", type=Path, required=True)
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--ufs", nargs="*")
    p.add_argument("--anos", nargs="*", type=int)
    p.add_argument("--processos", type=int, default=4)
    # Pasta com os .dbc já baixados, para medir sem baixar de novo (a de outra execução com --manter-dbc).
    p.add_argument("--origem-local", type=Path)
    p.add_argument("--manter-dbc", action="store_true")
    p.add_argument("--sem-deducao", action="store_true")
    # A versão publicada antes, como o site a mostrou (a superfície): nos períodos fechados, a nova herda o
    # padrão de células ocultas, e cada ano passa pelo ataque conjunto com ela. --anterior é um arquivo de
    # superfície ou uma pasta de partições escolhidos à mão, para uso local; --no-ar é a pasta de `no-ar`, com
    # a consulta ao site: sem versão no ar, é a primeira publicação.
    origem = p.add_mutually_exclusive_group()
    origem.add_argument("--anterior", type=Path)
    origem.add_argument("--no-ar", type=Path)
    # Recalcula das fontes também os anos fechados que poderiam ser copiados da versão anterior (sih_reaproveitamento).
    p.add_argument("--sem-reaproveitar", action="store_true")
    # Uma linha no log a cada etapa do motor por programação linear: tempo e quantas candidatas sobram, sem valores.
    p.add_argument("--progresso-lp", action="store_true")
    args = parser.parse_args(argv)

    cat = catalogo.carregar()
    if args.comando == "releases":
        consulta = release.consultar(args.destino, token=os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN"))
        print(f"Releases: {len(consulta['releases'])} publicadas. Censo 2022: "
              f"{'baixado da Release' if consulta['censo'] else 'ainda sem Release; a coleta vai à fonte'}")
    elif args.comando == "no-ar":
        from . import sih_superficie
        consulta = sih_superficie.consultar(args.destino, cat)
        print(f"SIH no ar: {'anos ' + ', '.join(map(str, consulta['anos'])) if consulta['existe'] else 'nenhuma versão; primeira publicação'}")
    elif args.comando == "publicacao":
        regra = cat["bases"][args.base].get("publicacao") or {}
        # Para o $GITHUB_OUTPUT: os passos do SIH no Publicar só rodam quando o catálogo manda publicar.
        print(f"publicar={'true' if regra.get('site') else 'false'}")
    elif args.comando == "coletar":
        censo = args.censo_release if args.censo_release and args.censo_release.exists() else None
        manifesto_anterior = _ler(args.anterior) if args.anterior and args.anterior.exists() else None
        anterior = manifesto_anterior["fontes"] if manifesto_anterior else None
        resultado = ibge.coletar(args.saida, censo, anterior, publicados=_estimativa_no_site,
                                 serie=populacao_por_ano.regra(cat),
                                 anterior_da_serie=(manifesto_anterior or {}).get("populacao_por_ano"))
        fontes = resultado["fontes"]
        print(f"IBGE: {len(resultado['municipios'])} municípios da DTB {fontes['dtb']['periodo']} "
              f"(data-base {fontes['dtb']['data_base']}); estimativa {fontes['estimativa']['periodo']}; "
              f"Censo 2022 da {fontes['censo']['origem']}")
        for nome, fonte in fontes.items():
            print(f"{nome}: em relação à coleta anterior, {fonte['em_relacao_a_coleta_anterior']}")
        serie = resultado.get("populacao_por_ano")
        if serie is not None:
            print(f"População por ano: {len(serie['anos'])} anos, de {min(serie['anos'])} a {max(serie['anos'])}, "
                  f"uma planilha oficial do IBGE por ano")
            # Um ano já coletado que muda é revisão do IBGE: fica no manifesto, com a data, e vira aviso aqui.
            for ano, item in serie["anos"].items():
                if item["em_relacao_a_coleta_anterior"] == "valores_mudaram":
                    print(f"::warning title=População por ano revisada pelo IBGE::Os valores de {ano} mudaram desde a "
                          f"coleta anterior; o manifesto registra a data")
        # A base isolada que reprova não para a coleta: o aviso sai aqui, e a execução fica vermelha no fim.
        for base, item in isoladas.ler_reprovadas(args.saida, cat, exigir=True).items():
            print(f"::warning title=Base reprovada: {base}::{item['motivo']} A coleta segue sem ela; o passo seguinte "
                  f"tenta manter a versão que está no site, e a execução termina vermelha.")
        # Revisão não bloqueia: aparece como aviso no workflow, além da ressalva na página.
        limite = cat["bases"]["ibge_estimativa"]["revisao"]["aviso_variacao_pct"]
        nomes = {m["codigo"]: m["nome"] for m in resultado["municipios"]}
        for evento in fontes["estimativa"]["revisoes"]:
            if evento["detectada_em"] != resultado["coletado_em"]:
                continue
            if evento["municipios"] is not None:
                print(f"Revisão do IBGE: {len(evento['municipios'])} municípios mudaram na estimativa "
                      f"{fontes['estimativa']['periodo']}; antes e depois vão para o manifesto")
            for linha in ibge.avisos_de_revisao(evento, limite, nomes):
                print(f"::warning title=Revisão da estimativa do IBGE::{linha}")
    elif args.comando == "alcance":
        resultado = alcance.executar()
        _gravar(args.saida / "alcance.json", resultado)
        for nome, item in resultado["fontes"].items():
            print(f"{nome}: {'ok' if item['ok'] else 'FALHOU ' + item['erro']}")
    elif args.comando == "diagnostico":
        alvos = [a for a in diagnostico.ALVOS if a["nome"] not in args.pular]
        _diagnostico(diagnostico.executar(alvos), args.saida, "diagnostico", args.resumo)
    elif args.comando == "inep":
        _diagnostico(diagnostico.inep_uma_vez(), args.saida, "inep", args.resumo)
    elif args.comando == "manter":
        resultado = isoladas.manter(args.coleta, cat, args.manifesto, args.destino)
        if not resultado:
            print("Bases isoladas: nenhuma reprovou; nada foi pedido ao site")
        for base, item in resultado.items():
            texto = ("versão do site mantida, conferida com o manifesto" if item["situacao"] == "mantida"
                     else f"sai do site: {item['porque']}")
            print(f"::warning title=Base reprovada: {base}::{texto}")
    elif args.comando == "construir":
        saidas.conferir(args.saida, [args.coleta, args.links])
        anteriores = _ler(args.links) if args.links and args.links.exists() else None
        coleta = _ler(args.coleta / "ibge.json")
        if args.construtor:
            site.exigir_build_local("--construtor")
        versao = site.construir(coleta, cat, args.saida, anteriores, args.execucao, sih_local=args.sih_local,
                                reprovadas=isoladas.ler_reprovadas(args.coleta, cat), mantidos=args.mantidos,
                                construtor=True if args.construtor else None, educacao_local=args.educacao_local,
                                educacao=args.educacao, pib_local=args.pib_local, pib=args.pib,
                                agropecuaria_local=args.agropecuaria_local, agropecuaria=args.agropecuaria,
                                cnes_local=args.cnes_local, cnes=args.cnes, sim_sinasc_local=args.sim_sinasc_local,
                                sim_sinasc=args.sim_sinasc, siconfi_local=args.siconfi_local, siconfi=args.siconfi,
                                tse_local=args.tse_local, tse=args.tse, inpe_local=args.inpe_local, inpe=args.inpe)
        tamanho = versao["tamanho"]
        print(f"Site: {versao['municipios']} páginas de município em {args.saida}. Maior página: "
              f"{tamanho['maior_pagina']}, {tamanho['maior_pagina_bytes']} bytes, limite {tamanho['limite_pagina_bytes']}")
        # O que foi ao ar de cada base isolada: vai com a coleta para o job seguinte, e de lá para o manifesto.
        _gravar(args.coleta / isoladas.PUBLICADO, {"execucao": args.execucao, "coletado_em": coleta["coletado_em"],
                                                   "bases": versao["isoladas"]})
        for base, item in versao["isoladas"].items():
            print(f"{base}: {item['situacao']}" + (f" ({item['porque']})" if item["situacao"] == "fora" else ""))
    elif args.comando == "hospedagem":
        resultado = hospedagem.conferir(args.url, args.site, args.execucao)
        _gravar(args.coleta / "hospedagem.json", resultado)
        for nome, item in resultado["testes"].items():
            print(f"{nome}: {item.get('status', '-')} {item.get('content_encoding') or '-'} bate={item['bate_com_o_plano']}")
    elif args.comando == "links":
        resultado = links.conferir(_ler(args.coleta / "ibge.json"), cat)
        _gravar(args.coleta / "links.json", resultado)
        print(f"Links quebrados: {resultado['quebrados']}")
    elif args.comando == "manifesto":
        print("Manifesto:", ", ".join(manifesto.gravar(args.coleta, args.saida)))
    elif args.comando == "sih":
        from . import sih, sih_superficie
        if args.progresso_lp:
            # Só aqui: sih_versoes precisa do numpy, e o Publicar roda este comando sem as dependências do SIH.
            from . import sih_versoes
            # As linhas de cada candidata seriam milhares; ficam as de cada etapa.
            sih_versoes.REGISTRAR = lambda linha: None if "nas versões em" in linha else print(f"LP: {linha}", flush=True)
        if args.no_ar:
            anterior = sih_superficie.versao_no_ar(args.no_ar, cat)
        else:
            anterior = sih_superficie.carregar(args.anterior, cat) if args.anterior else None
        medicao = sih.executar(_ler(args.coleta / "ibge.json"), cat, args.trabalho, args.saida, args.ufs, args.anos,
                               args.processos, args.origem_local, args.manter_dbc, not args.sem_deducao,
                               anterior=anterior, no_ar_consultada=bool(args.no_ar), reaproveitar=not args.sem_reaproveitar)
        print(f"SIH: {medicao['etapas']['total_s']} s no total; medição em {args.saida / 'medicao.json'}")
        plano = medicao.get("reaproveitamento") or {}
        for aviso in plano.get("avisos", []):
            print(f"::warning title=SIH, ano fechado regravado::{aviso}")
        if plano:
            print(f"SIH: anos copiados da versão no ar: {plano['reaproveitados'] or 'nenhum'}"
                  + (f" ({plano['motivo']})" if plano.get("motivo") else ""))
        # Um ano reprovado deixa a execução vermelha: nada dele foi gravado, e a versão não pode ser publicada.
        for ano, motivo in medicao["reprovados"].items():
            print(f"::error title=SIH {ano} sem partição::{motivo}")
        if medicao["reprovados"]:
            return 1
    elif args.comando == "exigir":
        problemas = manifesto.falhas(args.coleta)
        for problema in problemas:
            print(f"::error::{problema}")
        return 1 if problemas else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
