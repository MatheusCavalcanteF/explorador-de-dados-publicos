"""Ataque conjunto do SIM e do SINASC: a versão no ar e a candidata, vistas por quem guardou as duas.

O DATASUS regrava anos fechados. Se um município passa de 57 para 59 óbitos, quem tem as duas versões acha essas 2 pessoas por
subtração, ainda que cada versão passe sozinha no teste de dedução. `python -m pipeline.sim_sinasc coletar --no-ar PASTA` põe esta
etapa entre a supressão e a gravação. O molde é educacao_versoes.py, de onde vêm os dois motores sobre as duas versões; o que muda é o
que se supõe de quem lê.

**A versão no ar** é lida só do que ela publicou: os dois Parquets e o sim_sinasc.json, conferidos pelo SHA-256. Nada dos arquivos
antigos do DATASUS entra. Para quem lê, uma célula dela é:
- visível: o valor exato; nula: ao menos 1, porque zero é sempre publicado; município sem linha: zero no código dele;
- o total de uma UF: exato quando todas as parcelas são. O do Brasil está em sim_sinasc.json.

**O que quem lê sabe.** O ataque roda duas vezes, com os dois motores em cada uma:
1. com o total de cada UF e o do Brasil da candidata conhecidos, como no teste de uma versão só (o TabNet os mostra). Nenhuma contagem
   nem diferença de 1 a k-1 pode sair em município nenhum. O município sozinho na UF é o próprio total dela, e fica para a outra;
2. só com o que está nos arquivos daqui, em que o total da UF não sai. Também a diferença de 1 a k-1 no total de uma UF não pode sair da
   subtração, e ela sairia sempre que os municípios dela aparecessem todos nas duas versões.
O total do Brasil e o dos ignorados ficam fora dos alvos: estão em catalogo/sim_sinasc.yaml, que é público, e são o contrato de cada
ano fechado.

**Um ano** da versão no ar (`planejar`) pode ser:
- reaproveitado: o mesmo SHA-256 do arquivo do DATASUS, as mesmas regras (`calculo`) e os mesmos municípios. As linhas são as dela;
- recalculado: alguma dessas coisas mudou, e o ano só sai se passar no ataque conjunto;
- novo: a versão no ar não tem o ano.

**A proteção** só mexe na candidata. Começam ocultas as células que já estavam ocultas no ar e as que mudaram de 1 a k-1. A supressão
normal completa o resto, e os motores atacam até darem zero. No fim, o ataque recomeça da tabela que vai para o disco. O que a versão no
ar já revela sozinha não tem conserto: a coleta para com erro.

O critério de publicação é medido depois disso, e uma republicação grande não passa: as duas versões oficiais do SIM de 2024 diferem de 1
a 4 óbitos em 1.111 municípios, que têm 35,8% dos óbitos (docs/medicoes/resultados/sim_sinasc_versoes.json). Não cobre: quem guarda três
versões ou mais, porque cada uma só é comparada com a anterior; a herança das ocultas reduz esse risco, mas não o elimina.
"""
from __future__ import annotations

import hashlib
import io
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from . import deducao, educacao, educacao_versoes, sim_sinasc, supressao
from .educacao_versoes import ErroDeVersoes, Juntas

# Versão do código que decide as células. Um ano só é reaproveitado de uma versão no ar com o mesmo número. Suba quando uma mudança puder
# mudar uma célula publicada ou o veredito de um teste: test_sim_sinasc_versoes.py confere.
ALGORITMO_DO_SIM_SINASC = 1
MUNICIPIO, UF, BRASIL = ("codigo",), ("uf",), ()


# ---------------------------------------------------------------------------------------------------------------
# A versão no ar


@dataclass
class AnoNoAr:
    """Um ano de uma tabela, como a versão no ar o publicou."""
    valores: dict[str, int | None]        # {código: valor, ou None se oculto}
    em_municipios: int                    # o total do Brasil sem os de residência ignorada
    origem_sha256: str
    item: dict                            # o ano em sim_sinasc.json


@dataclass
class VersaoNoAr:
    anos: dict[tuple[str, int], AnoNoAr]
    calculo: dict | None                  # as regras com que foi calculada
    sha256: str                           # do sim_sinasc.json


@dataclass
class Plano:
    situacao: str                         # reaproveitado, recalculado ou novo
    motivo: str


def calculo(regras: dict) -> dict:
    """As regras que decidem as células, para registrar na versão e comparar com a seguinte. Qualquer mudança conta, inclusive de texto:
    recalcular é sempre seguro. O que é de um ano só (o total fixado, de onde ele vem) fica de fora: muda o arquivo, e não a regra."""
    partes = {"supressao": regras["supressao"], "versoes": regras["versoes"], "coleta": regras["coleta"],
              "tabelas": {nome: {c: t.get(c) for c in ("chave", "origem", "municipios_novos")} for nome, t in regras["tabelas"].items()}}
    texto = json.dumps(partes, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return {"regras_sha256": hashlib.sha256(texto.encode("utf-8")).hexdigest(), "algoritmo_do_sim_sinasc": ALGORITMO_DO_SIM_SINASC,
            "algoritmo_da_educacao": educacao_versoes.ALGORITMO_DA_EDUCACAO, "algoritmo_de_supressao": supressao.ALGORITMO_DE_SUPRESSAO}


def _ler_tabela(nome: str, bruto: bytes, k: int, exigir) -> dict[int, dict[str, int | None]]:
    """{ano: {código: valor}} de um Parquet publicado, depois de conferido."""
    tabela = pq.read_table(io.BytesIO(bruto))
    exigir(tabela.schema.names == ["codigo", "ano", nome] and tabela.schema.types == [pa.string(), pa.int16(), pa.int32()],
           f"{nome} com as colunas {tabela.schema.names}, dos tipos {[str(t) for t in tabela.schema.types]}")
    exigir(not tabela["codigo"].null_count and not tabela["ano"].null_count, f"{nome} com município ou ano nulo")
    codigos, anos, valores = (tabela[c].to_pylist() for c in tabela.schema.names)
    exigir(all(len(c) == 7 and c.isdigit() for c in set(codigos)), f"{nome} com código de município fora de 7 dígitos")
    exigir(not any(v is not None and v < 0 for v in valores), f"{nome} com valor negativo")
    exigir(not any(v is not None and 1 <= v < k for v in valores), f"{nome} mostra contagem de 1 a {k - 1}")
    saida: dict[int, dict[str, int | None]] = {}
    for codigo, ano, valor in zip(codigos, anos, valores):
        exigir(codigo not in saida.setdefault(ano, {}), f"{nome} com linha repetida")
        saida[ano][codigo] = valor
    return saida


def ler_no_ar(pasta: Path, regras: dict) -> VersaoNoAr:
    """Uma saída de `pipeline.sim_sinasc coletar`, inteira na memória, depois de conferida. ErroDeVersoes se faltar arquivo, se algum não
    bater com o SHA-256 declarado ou com o próprio resumo, ou se as regras não permitirem a comparação: outro k, outros motores."""
    pasta, sup = Path(pasta), regras["supressao"]

    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroDeVersoes(f"Versão no ar do SIM e do SINASC, {pasta}: {mensagem}")

    exigir((pasta / sim_sinasc.RESUMO).is_file(), f"sem {sim_sinasc.RESUMO}, não dá para saber o que está no ar")
    try:
        bruto = (pasta / sim_sinasc.RESUMO).read_bytes()
        resumo = json.loads(bruto)
        exigir(resumo["base"]["id"] == sim_sinasc.BASE, "não é uma versão do SIM e do SINASC")
        dela = resumo["supressao"]
        exigir(dela["aplica"] is True and dela["k"] == sup["k"], f"foi calculada com k = {dela['k']}, e as regras de agora têm k = {sup['k']}. O ataque "
               "conjunto não compara versões com k diferente")
        exigir(dela["motores"] == sim_sinasc.MOTORES, f"não passou pelos motores {sim_sinasc.MOTORES}: {dela['motores']}")
        declarados, anos = resumo["arquivos"], {}
        exigir(set(declarados) == {t["arquivo"] for t in regras["tabelas"].values()} and set(resumo["anos"]) == set(regras["tabelas"]),
               f"arquivos {sorted(declarados)}: não são os que o ataque conjunto conhece")
        sobra = sorted({p.relative_to(pasta).as_posix() for p in pasta.rglob("*.parquet")} - set(declarados))
        exigir(not sobra, f"{', '.join(sobra)}: fora da lista de {sim_sinasc.RESUMO}")
        for nome, t in regras["tabelas"].items():
            arquivo, meta = pasta / t["arquivo"], declarados[t["arquivo"]]
            exigir(arquivo.is_file(), f"{t['arquivo']}: falta o arquivo")
            dados = arquivo.read_bytes()
            exigir(len(dados) == meta["bytes"] and hashlib.sha256(dados).hexdigest() == meta["sha256"], f"{t['arquivo']}: não confere com o SHA-256 de {sim_sinasc.RESUMO}")
            lida = _ler_tabela(nome, dados, sup["k"], exigir)
            exigir(set(lida) == {int(a) for a in resumo["anos"][nome]}, f"{nome}: os anos não são os de {sim_sinasc.RESUMO}")
            for ano, valores in sorted(lida.items()):
                item, onde = resumo["anos"][nome][str(ano)], f"{nome} de {ano}"
                ocultas, vista = sum(v is None for v in valores.values()), sum(v or 0 for v in valores.values())
                exigir(item["situacao"] == "fechado" and item["ataque_ao_arquivo_pronto"] == dict.fromkeys(sim_sinasc.MOTORES, 0), f"{onde}: não passou no teste de dedução")
                exigir(item["municipios"] == len(valores) and item["supressao"]["celulas_ocultas"] == ocultas, f"{onde}: linhas ou ocultas diferentes das de {sim_sinasc.RESUMO}")
                em_municipios, origem = item["brasil"] - item["residencia_ignorada"], resumo["fontes"][nome][str(ano)]["sha256"]
                # Cada oculta tem ao menos uma pessoa.
                exigir(em_municipios >= vista + ocultas if ocultas else em_municipios == vista, f"{onde}: o total do Brasil não fecha com a tabela")
                exigir(isinstance(origem, str) and len(origem) == 64, f"{onde}: sem o SHA-256 da origem")
                anos[nome, ano] = AnoNoAr(valores, em_municipios, origem, item)
        return VersaoNoAr(anos, (resumo.get("versoes") or {}).get("calculo"), hashlib.sha256(bruto).hexdigest())
    except ErroDeVersoes:
        raise
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as erro:
        raise ErroDeVersoes(f"Versão no ar do SIM e do SINASC, {pasta}: não é uma saída de pipeline.sim_sinasc ({type(erro).__name__})") from None


def planejar(no_ar: VersaoNoAr, nome: str, ano: int, origem_sha256: str, municipios: set[str], atual: dict) -> Plano:
    """O que fazer com um ano desta execução, dada a versão no ar."""
    antes = no_ar.anos.get((nome, ano))
    if antes is None:
        return Plano("novo", "a versão no ar não tem este ano")
    motivos = []
    if antes.origem_sha256 != origem_sha256:
        motivos.append("o arquivo do DATASUS mudou (SHA-256 diferente)")
    if no_ar.calculo is None:
        motivos.append("a versão no ar não registra as regras com que foi calculada")
    elif no_ar.calculo != atual:
        motivos.append("as regras ou o algoritmo mudaram")
    if set(antes.valores) != municipios:
        motivos.append("a lista de municípios mudou")
    if motivos:
        return Plano("recalculado", " e ".join(motivos))
    return Plano("reaproveitado", "mesmo arquivo do DATASUS e mesmas regras: as linhas são as da versão no ar")


# ---------------------------------------------------------------------------------------------------------------
# As duas versões nas mesmas células


def alinhar(nome: str, contagem: dict[str, int], vista: educacao.Vista, codigos: list[str], ufs: dict[str, str], antes: AnoNoAr, onde: str) -> Juntas:
    """As duas versões na união dos municípios com alguém numa ou na outra. O que uma não tem vale zero nela."""
    onde_no_ar = f"Versão no ar, {onde}"
    if fora := sorted(set(antes.valores) - set(contagem)):
        raise ErroDeVersoes(f"{onde_no_ar}: {len(fora)} município(s) que a candidata não tem, como {fora[:3]}")
    uniao = sorted({*codigos, *(c for c, v in antes.valores.items() if v != 0)})
    siglas = sorted({ufs[c] for c in uniao})
    cubo = educacao.Cubo({"codigo": np.arange(len(uniao)), "uf": np.array([siglas.index(ufs[c]) for c in uniao], dtype=np.int64)},
                         np.array([contagem[c] for c in uniao], dtype=np.int64))
    lidos = [antes.valores.get(c, 0) for c in uniao]
    oculta, valor, por_uf = np.array([v is None for v in lidos]), np.array([v or 0 for v in lidos], dtype=np.int64), cubo.linha(MUNICIPIO, UF)
    n_ufs = cubo.valor[UF].size
    ocultas = np.bincount(por_uf, weights=oculta, minlength=n_ufs)
    # Com o total da UF, que quem lê conhece, a única oculta dela sai por subtração.
    if sozinhas := int(((ocultas == 1) & (np.bincount(por_uf, weights=np.maximum(valor, oculta) > 0, minlength=n_ufs) > 1)).sum()):
        raise ErroDeVersoes(f"{onde_no_ar}: sozinha, já revela a única célula oculta de {sozinhas} UF(s)")
    lo = {MUNICIPIO: np.where(oculta, 1, valor), BRASIL: np.array([antes.em_municipios])}
    hi = {MUNICIPIO: np.where(oculta, deducao.INF, valor), BRASIL: np.array([antes.em_municipios])}
    lo[UF] = np.bincount(por_uf, weights=lo[MUNICIPIO], minlength=n_ufs).astype(np.int64)
    hi[UF] = np.where(ocultas > 0, deducao.INF, lo[UF])
    escondida = {MUNICIPIO: oculta, UF: np.ones(n_ufs, dtype=bool), BRASIL: np.zeros(1, dtype=bool)}
    j = Juntas(nome, vista.k, cubo, np.arange(len(uniao)), np.arange(len(uniao)), lo, hi, escondida, vista=vista)
    folha = np.searchsorted(uniao, codigos)
    for no in cubo.nos:
        j.na_candidata[no] = np.full(cubo.valor[no].size, -1, dtype=np.int64)
        j.na_candidata[no][cubo.grupo[no][folha]] = vista.cubo.grupo[no]
    educacao_versoes._fechar_no_ar(j, onde_no_ar)
    return j


def _inicio(j: Juntas) -> dict[tuple, np.ndarray]:
    """As células que a candidata já começa escondendo: as nulas da versão no ar, que ela não pode passar a mostrar, e as que mudaram de 1
    a k-1 em relação a um valor que a versão no ar entrega."""
    forcadas = {no: np.zeros(j.vista.cubo.valor[no].size, dtype=bool) for no in j.vista.conhecidos}
    mudou = j.exata[MUNICIPIO] & supressao.pequena(np.abs(j.cubo.valor[MUNICIPIO] - j.valor_no_ar[MUNICIPIO]), j.k)
    forcadas[MUNICIPIO] = j.levar(MUNICIPIO, j.escondida[MUNICIPIO] | mudou)
    return forcadas


# ---------------------------------------------------------------------------------------------------------------
# O ataque, com os dois motores


def _atacar(j: Juntas, uf_conhecida: bool, onde: str) -> tuple[dict[str, int], dict[tuple, np.ndarray]]:
    """(quantos alvos cada motor revelou, onde, nas células da candidata), com o total da UF conhecido ou não. ImportError sem o scipy."""
    vista, cubo, guardada = j.vista, j.vista.cubo, j.vista.oculta
    por_uf = cubo.linha(MUNICIPIO, UF)
    sozinho = np.bincount(por_uf, minlength=cubo.valor[UF].size)[por_uf] == 1
    vista.oculta = guardada | {UF: np.full(cubo.valor[UF].size, not uf_conhecida), BRASIL: np.zeros(cubo.valor[BRASIL].size, dtype=bool)}
    try:
        achados = {"intervalos": educacao_versoes._por_intervalos(j), "programacao_linear": educacao_versoes._por_programacao_linear(j)}
    finally:
        vista.oculta = guardada
    quantos, alvos = dict.fromkeys(sim_sinasc.MOTORES, 0), {no: np.zeros(cubo.valor[no].size, dtype=bool) for no in (MUNICIPIO, UF)}
    for motor, achado in achados.items():
        if achado.no_ar:
            raise ErroDeVersoes(f"Versão no ar, {onde}: sozinha, já revela {achado.no_ar} contagem(ns) de 1 a {j.k - 1}")
        if not achado.total:
            continue
        # Os intervalos também marcam a oculta grande que ficou exata, e só contam a pequena.
        contam = {no: m & (cubo.valor[no] < j.k) if motor == "intervalos" else m for no, m in achado.contagens.items()}
        if achado.total > sum(int(m.sum()) for lado in (contam, achado.mudancas) for m in lado.values()):
            raise sim_sinasc.ErroDeDeducao(f"{onde}: há contagem ou diferença revelada entre as versões que não foi localizada ({motor})")
        municipio = achado.contagens[MUNICIPIO] | achado.mudancas[MUNICIPIO]
        # Com a UF conhecida, o total dela e o município sozinho nela já são de quem lê.
        do_ataque = {MUNICIPIO: municipio & ~sozinho, UF: np.zeros_like(alvos[UF])} if uf_conhecida else {MUNICIPIO: municipio, UF: achado.mudancas[UF]}
        quantos[motor] = sum(int(m.sum()) for m in do_ataque.values())
        alvos = {no: alvos[no] | do_ataque[no] for no in alvos}
    return quantos, alvos


def _atacar_dos_dois_jeitos(j: Juntas, onde: str) -> tuple[dict[str, int], dict[tuple, np.ndarray]]:
    com_uf, sem_uf = _atacar(j, True, onde), _atacar(j, False, onde)
    return {m: com_uf[0][m] + sem_uf[0][m] for m in com_uf[0]}, {no: com_uf[1][no] | sem_uf[1][no] for no in com_uf[1]}


def _reforcar(vista: educacao.Vista, alvos: dict[tuple, np.ndarray], forcadas: dict[tuple, np.ndarray]) -> int:
    """O que ocultar a mais depois de um ataque que revelou algo entre as versões. Altera `forcadas` e devolve quantas são novas.

    A oculta que ficou exata ganha companhia na UF. O total da UF deixa de ser exato quando ela tem oculta e outra UF também tem: senão, o
    do Brasil menos o das outras o entrega. A supressão da volta seguinte põe a segunda oculta em cada uma."""
    cubo, visivel, novas = vista.cubo, vista.visivel[MUNICIPIO].copy(), 0
    por_uf = cubo.linha(MUNICIPIO, UF)
    acompanhado = np.bincount(por_uf, minlength=cubo.valor[UF].size)[por_uf] > 1

    def esconder(candidatas: np.ndarray) -> int:
        opcoes = np.flatnonzero(candidatas & visivel)
        if not opcoes.size:
            return 0
        menor = opcoes[np.lexsort((opcoes, cubo.valor[MUNICIPIO][opcoes]))[0]]
        forcadas[MUNICIPIO][menor], visivel[menor] = True, False
        return 1

    for celula in np.flatnonzero(alvos[MUNICIPIO] & visivel):
        forcadas[MUNICIPIO][celula], visivel[celula] = True, False
        novas += 1
    exatas = set(por_uf[np.flatnonzero(alvos[MUNICIPIO] & ~visivel)].tolist())
    for uf in sorted(exatas | set(np.flatnonzero(alvos[UF]).tolist())):
        dentro = por_uf == uf
        sem_oculta = not (dentro & ~visivel).any()
        novas += (esconder(dentro) if uf in exatas or sem_oculta else 0) or esconder(~dentro & acompanhado)
    return novas


def suprimir(nome: str, contagem: dict[str, int], ufs: dict[str, str], regras: dict, antes: AnoNoAr, onde: str) -> tuple[dict[str, int | None], dict, dict]:
    """({código: valor, ou None se oculto}, situação, o do conjunto): a supressão da candidata, os dois motores sobre ela e sobre as duas
    versões, e reforço, até tudo dar zero."""
    sup, onde = regras["supressao"], f"{onde}, com a versão no ar"
    vista, codigos = sim_sinasc.montar_vista(contagem, ufs, sup["k"])
    j = alinhar(nome, contagem, vista, codigos, ufs, antes, onde)
    forcadas, reforcos = _inicio(j), 0
    try:
        while True:
            vista.oculta = educacao._suprimir(vista, forcadas)
            reveladas, expostas = educacao._por_intervalos(vista)
            if not reveladas:
                reveladas, inconclusivas, expostas = educacao._por_programacao_linear(vista)
                reveladas += inconclusivas
            quantos = {}
            if reveladas:
                novas = educacao._reforcar(vista, expostas, forcadas)
            else:
                quantos, alvos = _atacar_dos_dois_jeitos(j, onde)
                if not any(quantos.values()):
                    break
                novas = _reforcar(vista, alvos, forcadas)
            if reforcos >= sup["reforco_max_rodadas"] or not novas:
                raise sim_sinasc.ErroDeDeducao(f"{onde}: o teste de dedução não chegou a zero em {reforcos} rodada(s) de reforço (na candidata: {reveladas}; entre "
                                               f"as versões: {quantos or 'não rodou'})")
            reforcos += 1
    except ImportError as erro:
        raise sim_sinasc.ErroDeDeducao(f"{onde}: um dos motores não pôde rodar: {erro}") from None
    publicado, medida = sim_sinasc.publicado(vista, codigos, contagem, regras, onde)
    situacao = medida | {"motores": {"intervalos": {"rodou": True, "reveladas": 0}, "programacao_linear": {"rodou": True, "reveladas": 0, "inconclusivas": 0}},
                         "rodadas_de_reforco": reforcos}
    return publicado, situacao, {"rodadas_de_reforco": reforcos, "ataque_ao_arquivo_pronto": atacar(nome, publicado, contagem, ufs, antes, sup["k"], onde)}


def atacar(nome: str, publicado: dict[str, int | None], contagem: dict[str, int], ufs: dict[str, str], antes: AnoNoAr, k: int, onde: str) -> dict[str, int]:
    """As duas versões juntas outra vez, com a candidata lida da tabela que vai para o disco, e não das máscaras da supressão. Levanta
    ErroDeDeducao se um motor revela algo, ou se uma célula que era oculta voltou a aparecer com alguém nela."""
    if voltaram := [c for c, v in antes.valores.items() if v is None and contagem[c] and publicado[c] is not None]:
        raise sim_sinasc.ErroDeDeducao(f"{onde}: {len(voltaram)} célula(s) oculta(s) na versão no ar voltaram a aparecer")
    vista, codigos = sim_sinasc.montar_vista(contagem, ufs, k)
    j = alinhar(nome, contagem, vista, codigos, ufs, antes, onde)
    vista.oculta = {no: np.zeros(vista.cubo.valor[no].size, dtype=bool) for no in vista.conhecidos}
    vista.oculta[MUNICIPIO] = np.array([publicado[c] is None for c in codigos])
    quantos, _ = _atacar_dos_dois_jeitos(j, onde)
    if any(quantos.values()):
        raise sim_sinasc.ErroDeDeducao(f"{onde}: o ataque às duas versões prontas deduziu contagem ou diferença ({quantos})")
    return quantos


def reaproveitar(nome: str, contagem: dict[str, int], ufs: dict[str, str], antes: AnoNoAr, k: int, onde: str) -> tuple[dict[str, int | None], dict]:
    """As linhas da versão no ar, depois de conferir que elas são mesmo deste arquivo e não revelam nada sozinhas."""
    vista, codigos = sim_sinasc.montar_vista(contagem, ufs, k)
    alinhar(nome, contagem, vista, codigos, ufs, antes, onde)
    if diferentes := sum(v != contagem[c] if v is not None else not contagem[c] for c, v in antes.valores.items()):
        raise ErroDeVersoes(f"Versão no ar, {onde}: diz sair do mesmo arquivo, e tem {diferentes} município(s) com outro valor")
    return dict(antes.valores), antes.item["supressao"]


def registro(plano: Plano, conjunto: dict | None = None) -> dict:
    """O que o resumo do ano diz da comparação com a versão no ar. Sem conjunto, não há diferença: ou as linhas são as mesmas, ou não há
    versão anterior do ano."""
    return {"situacao": plano.situacao, "motivo": plano.motivo, "conjunto": conjunto}
