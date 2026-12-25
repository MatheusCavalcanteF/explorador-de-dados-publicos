"""F5: quanto custa esconder o que duas versões do SIM entregam por subtração, e que republicação cabe no critério de publicação.

Dois casos, com o próprio pipeline (sim_sinasc_versoes.py) e os dois motores:
- **real:** as duas versões oficiais dos óbitos de 2024. O OpenDataSUS ainda tem a de 21/10/2025, e o FTP do DATASUS, a definitiva, de
  23/12/2025. A primeira faz o papel da versão no ar, e a segunda, o da candidata;
- **simulado:** sobre os óbitos definitivos de 2024, registros a mais, sorteados na proporção dos óbitos de cada município, com semente
  fixa. São três sorteios de cada tamanho.

Para cada caso: quantas diferenças de 1 a 4 sairiam sem a comparação, com cada versão protegida só por si; quantos municípios e quanto dos
óbitos ficam ocultos com ela; se isso cabe no critério de catalogo/sim_sinasc.yaml; e o tempo.

Os arquivos da origem têm um registro por pessoa. Eles são lidos na memória, e nada deles é gravado: só contagens nacionais saem daqui.
Contagem de pessoas ou de municípios que mudaram de 1 a 4 em 1 a 4 lugares sai como null.

Uso, da raiz do repositório, com requirements-sih.txt e a lista de municípios da coleta do IBGE (230 MB de download):
    python docs/medicoes/scripts/medir_sim_sinasc_versoes.py --municipios build/coleta/ibge.json \\
        --saida docs/medicoes/resultados/sim_sinasc_versoes.json
"""
import argparse
import copy
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(RAIZ))
from pipeline import rede, sim_sinasc, sim_sinasc_versoes as versoes  # noqa: E402

ANO, TAMANHOS, SEMENTES = 2024, (1, 10, 50, 200, 1000, 5000), (1, 2, 3)


def ler(municipios: dict[str, str], regras: dict) -> tuple[dict[str, int], dict[str, int], dict]:
    """(contagem por município no arquivo do OpenDataSUS, a mesma no do FTP, as fontes)."""
    de6, origem = sim_sinasc.correspondencia(municipios), regras["tabelas"]["obitos"]["origem"]
    contar = lambda lido: {c: lido[origem["residencia"]].get(c6, 0) for c6, c in de6.items()}
    corpo, s3 = sim_sinasc.do_s3(origem["arquivo"].format(ano=ANO), None, rede.pedir)
    antes = contar(sim_sinasc.ler_zip(corpo, ANO, origem, regras["coleta"]["separador"], "OpenDataSUS"))
    nome = f"{origem['ftp']['prefixo']}{ANO}.dbc"
    corpo, ftp = sim_sinasc.do_ftp(f"{origem['ftp']['definitivos']}/{nome}", None, sim_sinasc.Datasus())
    return antes, contar(sim_sinasc.ler_dbc(corpo, nome, origem, "FTP")), {"no_ar": s3, "candidata": ftp}


def publicavel(n: int) -> int | None:
    return None if 1 <= n < 5 else n


def no_ar(contagem: dict[str, int], municipios: dict[str, str], regras: dict) -> versoes.AnoNoAr:
    """A contagem como uma primeira publicação a mostraria."""
    valores, _ = sim_sinasc.suprimir(contagem, municipios, regras, "no ar")
    return versoes.AnoNoAr(valores, sum(contagem.values()), "0" * 64, {})


def comparar(antes: versoes.AnoNoAr, contagem: dict[str, int], municipios: dict[str, str], regras: dict) -> dict:
    k, criterio = regras["supressao"]["k"], regras["supressao"]["criterio_publicacao"]
    # Sem a comparação, cada versão só protegida por si: o que sai por subtração.
    sozinha, situacao = sim_sinasc.suprimir(contagem, municipios, regras, "candidata")
    pequenas = sum(1 <= abs(v - antes.valores[c]) < k for c, v in sozinha.items() if v is not None and antes.valores[c] is not None)
    # O critério fica de fora daqui, para medir quanto seria preciso esconder.
    abertas = copy.deepcopy(regras)
    abertas["supressao"]["criterio_publicacao"] = {"valor_oculto_pct_max": 100, "celulas_ocultas_pct_max": 100}
    inicio = time.monotonic()
    publicado, medida, conjunto = versoes.suprimir("obitos", contagem, municipios, abertas, antes, "candidata")
    sim_sinasc.atacar(publicado, contagem, municipios, k, "candidata")
    return {"diferencas_que_sairiam_sem_a_comparacao": publicavel(pequenas), "ocultos_sem_a_comparacao": situacao["celulas_ocultas"],
            "ocultos_com_a_comparacao": medida["celulas_ocultas"], "pct_celulas_ocultas": medida["pct_celulas_ocultas"], "pct_valor_oculto": medida["pct_valor_oculto"],
            "cabe_no_criterio": medida["pct_valor_oculto"] <= criterio["valor_oculto_pct_max"] and medida["pct_celulas_ocultas"] <= criterio["celulas_ocultas_pct_max"],
            **conjunto, "segundos": round(time.monotonic() - inicio, 1)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--municipios", type=Path, required=True)
    parser.add_argument("--saida", type=Path, required=True)
    args = parser.parse_args()
    regras, municipios = sim_sinasc.carregar_regras(), sim_sinasc.ler_municipios(args.municipios)
    antiga, definitiva, fontes = ler(municipios, regras)
    mudou = [definitiva[c] - antiga[c] for c in municipios]
    saida = {"medido_em": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "criterio_publicacao": regras["supressao"]["criterio_publicacao"], "fontes": fontes,
             "real": {"registros_a_mais": sum(mudou), "municipios_que_mudaram": sum(d != 0 for d in mudou), "de_1_a_4": sum(1 <= abs(d) < 5 for d in mudou),
                      "pct_dos_obitos_nos_que_mudaram_de_1_a_4": round(100 * sum(definitiva[c] for c, d in zip(municipios, mudou) if 1 <= abs(d) < 5) / sum(definitiva.values()), 2)}
             | comparar(no_ar(antiga, municipios, regras), definitiva, municipios, regras), "simulado": []}
    print("real", saida["real"], flush=True)
    codigos, publicada = sorted(municipios), no_ar(definitiva, municipios, regras)
    peso = np.array([definitiva[c] for c in codigos], dtype=float)
    for tamanho in TAMANHOS:
        for semente in SEMENTES:
            a_mais = np.random.default_rng([semente, tamanho]).multinomial(tamanho, peso / peso.sum())
            contagem = {c: definitiva[c] + int(n) for c, n in zip(codigos, a_mais)}
            saida["simulado"].append({"registros_a_mais": tamanho, "sorteio": semente} | comparar(publicada, contagem, municipios, regras))
            print(saida["simulado"][-1], flush=True)
    args.saida.write_text(json.dumps(saida, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
