"""Referências da consulta, calculadas exclusivamente com a edição publicada do PIB dos Municípios."""
from __future__ import annotations

from decimal import Decimal

from . import dtb, site_pib

# Cobertura medida na edição 2022–2023 (docs/plano/fontes.md). Mesmo que a DTB e o PIB percam
# os mesmos municípios, a coincidência dos códigos por si só não autoriza uma referência.
MUNICIPIOS = {ano: 5565 if ano <= 2012 else 5570 for ano in range(2010, 2024)}
UFS = {prefixo: sigla for prefixo, (sigla, _) in dtb.UFS.items()}


def _parcelas(linha: dict) -> tuple[int, int, int] | None:
    """PIB em reais e limites inclusivos da população inteira compatível com os dois arredondamentos."""
    mil, pessoa = linha.get(site_pib.PIB), linha.get(site_pib.PER_CAPITA)
    if not mil or not pessoa or (mil < 0) != (pessoa < 0):
        return None
    reais, centavos = Decimal(str(mil)) * 1000, Decimal(str(pessoa)) * 100
    if reais != int(reais) or centavos != int(centavos):
        return None
    # Em meios centavos, as margens são 100 e 1. Dividir os módulos também vale
    # para o PIB negativo. Teto na ponta inferior, piso na superior, sem ponto flutuante.
    total, por_pessoa = abs(int(reais)) * 200, abs(int(centavos)) * 2
    minimo = -((100 - total) // (por_pessoa + 1))
    maximo = (total + 100) // (por_pessoa - 1)
    return (int(reais), minimo, maximo) if 0 < minimo <= maximo else None


def _referencia(parcelas: list[tuple[int, int, int] | None]) -> dict:
    """Propaga as duas margens até o real inteiro. Uma UF ambígua ainda pode compor um Brasil estável."""
    if not parcelas or None in parcelas:
        return {"motivo": "denominador"}
    reais, minimo, maximo = map(sum, zip(*parcelas))
    n = len(parcelas)

    def arredondar(dobro: int, pessoas: int) -> int:
        # Numerador em meios reais. Em empate, arredonda para longe de zero.
        inteiro = (abs(dobro) + pessoas) // (2 * pessoas)
        return -inteiro if dobro < 0 else inteiro

    # Os extremos do numerador incluem R$ 0,50 por parcela. Os quatro cantos
    # cobrem também somas negativas e somas que podem mudar de sinal.
    resultados = {arredondar(2 * reais + erro, pessoas) for erro in (-n, n) for pessoas in (minimo, maximo)}
    return {"reais": resultados.pop(), "municipios": n} if len(resultados) == 1 else {"motivo": "arredondamento"}


def _territorios(dados: site_pib.DadosPib, municipios: list[dict], ano: int) -> dict:
    sem = {codigo for codigo, m in dados.regras["municipios_sem_dado"].items() if ano <= m["ate"]}
    presentes = {c for c, serie in dados.municipios.items() if ano in serie}
    lista = {m["codigo"] for m in municipios}
    incompleto = {"motivo": "cobertura"}
    if (len(presentes) != MUNICIPIOS.get(ano) or {c[:2] for c in presentes} != set(UFS)
            or presentes & sem or len(lista) != len(municipios)
            or any(not m.get("uf") or UFS.get(m["codigo"][:2]) != m["uf"] for m in municipios)):
        return dict.fromkeys([*UFS.values(), "BR"], incompleto)

    # O PIB mantido pode ter sido conferido com outra DTB. Uma diferença local impede a
    # comparação nessa UF e no Brasil, sem descartar uma UF de cobertura comprovada.
    divergentes = {c[:2] for c in presentes ^ (lista - sem)}
    grupos = {uf: [] for uf in UFS.values()}
    for codigo in presentes:
        grupos[UFS[codigo[:2]]].append(_parcelas(dados.municipios[codigo][ano]))
    referencias = {uf: incompleto if prefixo in divergentes else _referencia(grupos[uf]) for prefixo, uf in UFS.items()}
    referencias["BR"] = incompleto if divergentes else _referencia([p for grupo in grupos.values() for p in grupo])
    return referencias


def ficha(dados: site_pib.DadosPib, municipios: list[dict]) -> dict | None:
    """O leitor do PIB já conferiu a URL da edição, as unidades, as quebras e o arquivo no site."""
    regras = dados.regras
    if (regras["coleta"]["edicao"] != "2022_2023" or regras["base"]["supressao"]["aplica"] is not False
            or not set(dados.anos) <= MUNICIPIOS.keys()):
        return None
    return {
        "edicao": "2022–2023", "ufs": UFS, "unidade": "R$ por habitante",
        "metodo": "O site soma o PIB dos municípios de cada território e divide pela população total do mesmo ano de PIB "
                  "e da mesma edição. A planilha não informa o número exato de habitantes. Consideramos todas as populações "
                  "inteiras compatíveis com os arredondamentos do PIB (até R$ 0,50) e do valor por pessoa (até R$ 0,005). "
                  "Só mostramos a referência se a cobertura estiver completa e o resultado arredondado ao real for único.",
        "anos": {str(a): {"populacao": "estimativa anual" if a < 2022 else "Censo", "ano_base": min(a, 2022),
                          "territorios": _territorios(dados, municipios, a)} for a in dados.anos},
    }
