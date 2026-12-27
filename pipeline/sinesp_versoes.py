"""Ataque conjunto do SINESP: a versão anterior e a candidata, vistas por quem guardou as duas.

Os estados revisam qualquer ano, e o ministério grava as planilhas de novo a cada mês. Se um município passa de 160 para 162 vítimas, quem
tem as duas versões acha as 2 por subtração, ainda que cada versão passe sozinha no teste de dedução. `python -m pipeline.sinesp coletar
--no-ar PASTA` põe esta etapa entre a supressão e a gravação.

**O que é de sim_sinasc_versoes.py.** Cada coluna, num período, é um problema à parte: um número por lugar, o total de cada UF e o do Brasil.
É o mesmo do SIM e do SINASC, e a herança das ocultas, os dois motores sobre as duas versões, com e sem os totais das UFs, e o reforço são
os de lá. Nenhuma conta liga uma coluna a outra: os quatro indicadores de vítimas não se somam, e os mandados de um ano não entram em outro.

**O que é daqui:**
- **a célula sem município** de cada UF, que só sai em sinesp.json e entra no ataque como um lugar a mais. No Distrito Federal ela não
  existe: é de Brasília;
- **os meses sem dado** dos mandados. Nula com 12 é falta de dado: contribui com zero para os totais, e não é oculta nem zero. Com menos, o
  número vale para os meses informados, e a diferença entre versões é protegida do mesmo jeito, porque ela é a contagem dos meses que chegaram;
- **o período fixo.** Outro período, outra lista de municípios ou outro indicador não se compara: a candidata é recusada, e nada é reduzido
  ao que as duas têm em comum;
- **a conferência do que vai para o disco.** A mesma leitura que abre a versão anterior abre os bytes da candidata, e o ataque recomeça deles.
  O sinesp.json dela também tem de dizer o que a coleta apurou, campo por campo, e as tabelas, linha por linha. Isso vale já na primeira.

**A versão anterior** é lida só do que ela publicou, sinesp.json e os dois Parquets, uma vez, e nunca é alterada. A pasta e os três arquivos
são identificados e abertos antes do primeiro byte (pasta_presa.py). Link, junction ou fila no lugar deles, e arquivo trocado antes de ser
aberto, param a leitura; o que for trocado depois não entra nela. Nenhum arquivo acima do teto do catálogo é aberto, e os Parquets só são
lidos se o tamanho deles é o que sinesp.json declara. Campo a mais ou a menos, número com outro tipo ou que não é finito, e resultado que não
é zero param a leitura. O que o catálogo pode ter mudado desde então, como a licença, um rótulo ou o critério, só precisa ser válido.

O total de uma UF dela não está nos arquivos, e o ataque conjunto não precisa dele. Com todas as planilhas geradas de novo, nada diz que um
lugar ficou igual; então o que se sabe de uma versão não aperta a outra, e uma diferença só sai com certeza quando os dois lados dela saem.
Conhecer o total antigo da UF só ajudaria com as ocultas de antes, e a versão anterior já passou no teste com ele conhecido.

**Planilha com o mesmo SHA-256**, que é público, é prova de que o ano não mudou. Se é a de todos os anos do período, tudo ficou igual, e a
herança garante que a candidata não mostra nada que a anterior escondia. Se é a de só uma parte dos anos das vítimas, a mudança de cada
município cabe nos outros anos, e o total da UF neles, também público, a limita. O ataque não conhece esses totais, e a candidata é recusada.

**O que isto não demonstra** está em `versoes.nao_demonstrado`, no catálogo, e vai para sinesp.json ao lado do resultado. A função
`margem_publica` diz em que UFs o total público já é o número do único lugar com registro.

**Quando não dá.** Risco que o reforço não fecha, motor que falha ou não conclui, versão anterior incoerente ou que não se compara, e ocultação
acima do critério levantam erro, e nada é gravado. As mensagens dizem a coluna e quantas células, nunca a contagem, nem por que uma célula sumiu.
"""
from __future__ import annotations

import contextlib
import io
import itertools
import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from . import rede, sim_sinasc_versoes, sinesp
from .educacao_versoes import ErroDeVersoes
from .pasta_presa import PastaPresa
from .sim_sinasc import ErroDeDeducao
from .sim_sinasc_versoes import AnoNoAr
from .sinesp import MANDADOS, ONDE, RESUMO, SIGLAS_UF, VITIMAS

CHAVES = {"coletado_em", "catalogo", "publicacao", "base", "supressao", "correspondencia", "tabelas", "indicadores", "ressalvas", "fontes", "arquivos"}
UFS = {codigo: uf for uf, codigo in SIGLAS_UF.items()}
ZERO = dict.fromkeys(sinesp.MOTORES, 0)
SHA256 = re.compile("[0-9a-f]{64}")
# Um Parquet pequeno pode repetir uma linha milhões de vezes. O país tem 5.571 municípios, e uma contagem cabe em 32 bits.
MAX_MUNICIPIOS, MAX_CONTAGEM = 10_000, 2**31 - 1
COBERTURA = ("passaram_a_ter_dado", "deixaram_de_ter_dado", "outros_meses")


@dataclass
class Versao:
    """Uma saída de `pipeline.sinesp coletar`, com o que qualquer pessoa lê nela."""
    colunas: dict[tuple[str, str], AnoNoAr]       # {(indicador, período): os lugares, com 00000 no que veio sem município}. Quem não tem dado fica de fora
    tabelas: dict[str, pa.Table]
    meses: dict[int, dict[str, int]]              # {ano: {código: meses sem dado, nos mandados}}
    codigos: set[str]
    fora: set[str]                                # os que a origem não traz, os mesmos do catálogo: não têm linha
    por_ano: dict[str, dict[str, int]]            # {indicador: {ano: total do país}}
    brancos: dict[str, dict[str, dict[str, int]]]  # {indicador de vítimas: {ano: {UF: meses em que nenhum município dela tem detalhe}}}
    fontes: dict[str, dict]                       # {ano: url, bytes, gerada_em e sha256 da planilha}
    coletado_em: str
    comparacao: dict | None                       # o registro da comparação que ela mesma passou; a primeira não tem
    sha256: str                                   # do sinesp.json


# ---------------------------------------------------------------------------------------------------------------
# Leitura e coerência


def periodos(regras: dict) -> dict[str, dict[str, list[int]]]:
    """{indicador: {período: os anos dele}}, como o catálogo manda."""
    anos = regras["coleta"]["anos"]
    return {n: {f"{anos[0]}-{anos[-1]}": anos} if i["tabela"] == VITIMAS else {str(a): [a] for a in anos} for n, i in regras["indicadores"].items()}


def _sem_repetir(pares: list[tuple]) -> dict:
    if len(dict(pares)) != len(pares):
        raise ErroDeVersoes(f"{RESUMO} com chave repetida")
    return dict(pares)


def _finito(texto: str) -> float:
    if not math.isfinite(numero := float(texto)):
        raise ErroDeVersoes(f"{RESUMO} com número que não é finito")
    return numero


def _json(bruto: bytes) -> dict:
    """O sinesp.json, sem chave repetida, NaN nem infinito, nem o que vira infinito ao ler, como 1e999."""
    return json.loads(bruto, object_pairs_hook=_sem_repetir, parse_float=_finito, parse_constant=_finito)


def _igual(a, b) -> bool:
    """Igualdade que não confunde 0 com False, nem com 0.0."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return set(a) == set(b) and all(_igual(v, b[c]) for c, v in a.items())
    if isinstance(a, list):
        return len(a) == len(b) and all(map(_igual, a, b))
    return a == b


def _tem(valor, *chaves: str) -> bool:
    return isinstance(valor, dict) and set(valor) == set(chaves)


def _inteiro(valor, minimo: int = 0, maximo: int = MAX_CONTAGEM) -> bool:
    return type(valor) is int and minimo <= valor <= maximo


def _textos(valores) -> bool:
    return bool(valores) and all(map(sinesp._texto, valores))


def _sha256(valor) -> bool:
    return isinstance(valor, str) and SHA256.fullmatch(valor) is not None


def _data(valor) -> bool:
    try:
        return datetime.strptime(valor, "%Y-%m-%dT%H:%M:%SZ").strftime("%Y-%m-%dT%H:%M:%SZ") == valor
    except (TypeError, ValueError):
        return False


def _exigir_em(onde: str):
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroDeVersoes(f"{onde}: {mensagem}")
    return exigir


def _conferir_tamanhos(tamanhos: dict[str, int], regras: dict, exigir) -> None:
    teto = regras["superficie"]["maximo_bytes_por_arquivo"]
    for arquivo, tamanho in tamanhos.items():
        exigir(tamanho <= teto, f"{arquivo} acima do limite de {teto} bytes")


def ler_pasta(pasta: Path, regras: dict) -> Versao:
    """A versão anterior, inteira na memória, depois de conferida. ErroDeVersoes se falta ou sobra arquivo, ou se algo nela não fecha. Só são
    abertos os três arquivos que ela publicou, e nenhum quando há outra coisa na pasta."""
    onde, esperados = f"Versão anterior do {ONDE}, {pasta}", {RESUMO, *(t["arquivo"] for t in regras["tabelas"].values())}
    exigir, sem_resumo = _exigir_em(onde), f"sem {RESUMO}, não dá para saber o que a versão anterior mostrou"
    try:
        presa = PastaPresa(pasta)
    except FileNotFoundError:
        raise ErroDeVersoes(f"{onde}: {sem_resumo}") from None
    except OSError:
        raise ErroDeVersoes(f"{onde}: é um link, ou não é uma pasta que se possa abrir") from None
    with presa:
        nao_sao = f"os arquivos não são só {', '.join(sorted(esperados))}, ou algum é um link"
        try:
            nomes = presa.nomes()
            exigir(RESUMO in nomes, sem_resumo)
            exigir(nomes == esperados, nao_sao)
            tamanhos = {nome: presa.identificar(nome) for nome in sorted(nomes)}
        except OSError:
            raise ErroDeVersoes(f"{onde}: {nao_sao}") from None
        _conferir_tamanhos(tamanhos, regras, exigir)

        def firme(acao, nome: str):
            try:
                return acao(nome)
            except OSError:
                raise ErroDeVersoes(f"{onde}: {nome} mudou durante a leitura, ou está em uso") from None
        for nome in tamanhos:
            firme(presa.abrir, nome)
        return _conferida(tamanhos, lambda nome: firme(presa.ler, nome), regras, onde)


def ler(brutos: dict[str, bytes], regras: dict, onde: str) -> Versao:
    """Os três arquivos de uma versão, conferidos entre si e com o catálogo. Serve à anterior e à candidata pronta para o disco."""
    return _conferida({nome: len(bruto) for nome, bruto in brutos.items()}, brutos.__getitem__, regras, onde)


def _conferida(tamanhos: dict[str, int], bytes_de, regras: dict, onde: str) -> Versao:
    """`bytes_de(nome)` só é chamado depois de o tamanho do arquivo ser conferido."""
    try:
        return _ler(tamanhos, bytes_de, regras, _exigir_em(onde))
    except ErroDeVersoes as erro:
        raise ErroDeVersoes(str(erro) if str(erro).startswith(onde) else f"{onde}: {erro}") from None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError, RecursionError, pa.ArrowException) as erro:
        raise ErroDeVersoes(f"{onde}: não é uma saída de pipeline.sinesp ({type(erro).__name__})") from None


def _ler(tamanhos: dict[str, int], bytes_de, regras: dict, exigir) -> Versao:
    sup, anos, nomes = regras["supressao"], regras["coleta"]["anos"], {t["arquivo"]: n for n, t in regras["tabelas"].items()}
    teto = regras["superficie"]["maximo_bytes_por_arquivo"]
    exigir(set(tamanhos) == {RESUMO, *nomes}, f"os arquivos não são {RESUMO}, {' e '.join(nomes)}")
    _conferir_tamanhos(tamanhos, regras, exigir)
    do_resumo = bytes_de(RESUMO)
    resumo = _json(do_resumo)
    exigir(isinstance(resumo, dict), "não é uma saída de pipeline.sinesp")
    exigir(set(resumo) - {"versoes"} == CHAVES and isinstance(resumo.get("versoes", {}), dict), f"as chaves de {RESUMO} não são as que a comparação conhece")
    exigir(resumo["base"]["id"] == sinesp.BASE, f"não é uma versão do {ONDE}")
    _conferir_metadados(resumo, regras, exigir)

    exigir(_tem(resumo["arquivos"], *nomes), f"os arquivos não são {RESUMO}, {' e '.join(nomes)}")
    for arquivo in nomes:
        meta = resumo["arquivos"][arquivo]
        exigir(_tem(meta, "linhas", "bytes", "sha256") and _inteiro(meta["linhas"]) and _igual(meta["bytes"], tamanhos[arquivo]) and _sha256(meta["sha256"]),
               f"{arquivo}: não confere com o SHA-256 ou o tamanho de {RESUMO}")
    tabelas = {}
    for arquivo, nome in nomes.items():
        meta, bruto = resumo["arquivos"][arquivo], bytes_de(arquivo)
        exigir(meta["bytes"] == len(bruto) and meta["sha256"] == rede.sha256(bruto), f"{arquivo}: não confere com o SHA-256 ou o tamanho de {RESUMO}")
        # O rodapé diz quantas linhas e quantos bytes a leitura abriria.
        parquet = pq.ParquetFile(io.BytesIO(bruto))
        exigir(parquet.metadata.num_rows == meta["linhas"] <= MAX_MUNICIPIOS * (1 if nome == VITIMAS else len(anos))
               and sum(parquet.metadata.row_group(i).total_byte_size for i in range(parquet.metadata.num_row_groups)) <= teto, f"{arquivo}: não confere com o SHA-256 ou as linhas de {RESUMO}, ou tem linhas demais")
        tabelas[nome] = parquet.read()
        _conferir_tabela(nome, tabelas[nome], regras, exigir)

    codigos, fora = set(tabelas[VITIMAS]["codigo"].to_pylist()), resumo["correspondencia"]["fora_da_origem"]
    exigir(codigos == set(tabelas[MANDADOS]["codigo"].to_pylist()), "as duas tabelas não têm os mesmos municípios")
    exigir(_correspondencia_fecha(resumo["correspondencia"], codigos, regras), "correspondencia não descreve os municípios das tabelas, ou os que ficam fora não são os do catálogo")
    meses = {a: {} for a in anos}
    for codigo, ano, sem in zip(*(tabelas[MANDADOS][c].to_pylist() for c in ("codigo", "ano", "meses_sem_dado"))):
        meses[ano][codigo] = sem
    colunas = {}
    for nome, quandos in periodos(regras).items():
        item, mandados = resumo["indicadores"][nome], regras["indicadores"][nome]["tabela"] == MANDADOS
        _conferir_oficial(nome, item, regras, exigir)
        if mandados:
            contados = {str(a): {"o_ano_inteiro": sum(m == 12 for m in x.values()), "parte_do_ano": sum(0 < m < 12 for m in x.values())} for a, x in meses.items()}
            exigir(_igual(item["municipios_sem_dado"], contados), f"{nome}: os meses sem dado da tabela não são os de {RESUMO}")
        else:
            branco, das = item["uf_inteira_sem_detalhe_e_total_zero"], {UFS[c[:2]] for c in codigos}
            exigir(isinstance(branco, dict) and set(branco) <= {str(a) for a in anos} and all(isinstance(x, dict) and x and set(x) <= das and all(_inteiro(m, 1, 12) for m in x.values()) for x in branco.values()),
                   f"{nome}: uf_inteira_sem_detalhe_e_total_zero com ano, UF ou número de meses que não cabe")
            exigir(_cabe_nos_anos(sinesp.do_arquivo(tabelas[VITIMAS], nome), branco, item["brasil_por_ano"], set(regras["coleta"]["municipio_unico"])),
                   f"{nome}: os municípios mostram mais vítimas do que cabe nos anos em que a UF deles tem detalhe")
        for quando, do_periodo in quandos.items():
            a_vista = sinesp.do_arquivo(tabelas[MANDADOS if mandados else VITIMAS], nome, do_periodo[0] if mandados else None)
            por_ano = [item["brasil_por_ano"][str(a)] for a in do_periodo]
            colunas[nome, quando] = _coluna(a_vista, codigos, item["periodos"][quando], por_ano, regras, f"{nome} de {quando}", exigir)
            exigir(not passa_do_criterio(colunas[nome, quando], resumo["supressao"]["criterio_publicacao"]), f"{nome} de {quando}: passa do critério que ela mesma declara")
    comparacao = resumo.get("versoes")
    exigir(comparacao is None or _registro_fecha(comparacao, colunas, meses, resumo["coletado_em"], regras), "o registro da comparação dela não fecha com os arquivos, ou não deu zero")
    return Versao(colunas, tabelas, meses, codigos, set(fora), {n: i["brasil_por_ano"] for n, i in resumo["indicadores"].items()},
                  {n: i["uf_inteira_sem_detalhe_e_total_zero"] for n, i in resumo["indicadores"].items() if i["tabela"] == VITIMAS}, resumo["fontes"], resumo["coletado_em"], comparacao, rede.sha256(do_resumo))


def _conferir_metadados(resumo: dict, regras: dict, exigir) -> None:
    """O que sinesp.json diz da versão, antes de qualquer Parquet ser aberto. O que decide se as duas se comparam é o do catálogo de agora. O
    texto e o critério podem ser de um catálogo mais antigo, e só precisam ser válidos."""
    sup, dela, base, fontes = regras["supressao"], resumo["supressao"], resumo["base"], resumo["fontes"]
    exigir(_igual(resumo["publicacao"], regras["publicacao"]), "publicacao não é a do catálogo")
    exigir(resumo["catalogo"] == "catalogo/sinesp.yaml", "catalogo não é o do SINESP")
    exigir(_tem(base, "id", "nome", "orgao", "licenca") and _textos([base["nome"], base["orgao"]]) and isinstance(base["licenca"], dict)
           and {"id", "atribuicao"} <= set(base["licenca"]) and _textos(base["licenca"].values()), "base sem nome, orgao ou licenca")
    exigir(isinstance(resumo["ressalvas"], list) and _textos(resumo["ressalvas"]), "ressalvas não é uma lista de textos")

    exigir(_tem(dela, "aplica", "k", "regra", "motores", "margens_supostas_conhecidas", "criterio_publicacao") and _textos([dela["regra"]]) and _inteiro(dela["k"], 1, 100),
           "supressao com outros campos, ou com regra ou k que não cabe")
    exigir(dela["aplica"] is True and dela["k"] == sup["k"], f"foi calculada com k = {dela['k']}, e as regras de agora têm k = {sup['k']}. Versões com k diferente não se comparam")
    exigir(all(_igual(dela[c], sup[c]) for c in ("motores", "margens_supostas_conhecidas")), "os motores ou os totais supostos conhecidos não são os do catálogo")
    criterio = dela["criterio_publicacao"]
    exigir(_tem(criterio, "valor_oculto_pct_max", "celulas_ocultas_pct_max") and all(type(v) in (int, float) and 0 <= v <= 100 for v in criterio.values()),
           "o critério de publicação dela não são dois limites de 0 a 100")

    exigir(_data(resumo["coletado_em"]), "coletado_em não é uma data")
    do_ano = {VITIMAS: "uf_inteira_sem_detalhe_e_total_zero", MANDADOS: "municipios_sem_dado"}
    for parte, campos in (("tabelas", ("arquivo", "conta", "chave")), ("indicadores", ("tabela", "unidade", "evento", "abrangencia"))):
        exigir(set(resumo[parte].keys()) == set(regras[parte]) and all(
            _tem(x, *campos, "rotulo", *(("brasil_por_ano", "oficial", "periodos", do_ano[regras[parte][n]["tabela"]]) if parte == "indicadores" else ()))
            and all(_igual(x[c], regras[parte][n][c]) for c in campos) and _textos([x["rotulo"]]) for n, x in resumo[parte].items()), "as tabelas ou indicadores não são os do catálogo")

    for nome, quandos in periodos(regras).items():
        item = resumo["indicadores"][nome]
        exigir(_tem(item["periodos"], *quandos) and _tem(item["brasil_por_ano"], *map(str, regras["coleta"]["anos"])), f"{nome}: o período não é o do catálogo, que é fixo")
    exigir(_tem(fontes, *map(str, regras["coleta"]["anos"])) and all(
        _tem(f, "url", "bytes", "gerada_em", "sha256") and _sha256(f["sha256"]) and _inteiro(f["bytes"], 1, sinesp.MAX_ARQUIVO) and _data(f["gerada_em"])
        and isinstance(f["url"], str) and re.fullmatch(rf"{re.escape(sinesp.ESTATISTICA)}/[\w./@-]*{ano}[\w./@-]*", f["url"]) for ano, f in fontes.items()),
        "fontes sem o endereço, o tamanho, a data ou o SHA-256 da planilha de cada ano")


def _correspondencia_fecha(c: dict, codigos: set[str], regras: dict) -> bool:
    if not _tem(c, "municipios", "pelo_nome", "nomes_diferentes", "fora_da_origem"):
        return False
    nomes, fora = c["nomes_diferentes"], c["fora_da_origem"]
    return (_igual(c["municipios"], len(codigos)) and isinstance(nomes, dict) and set(nomes) <= codigos and all(_tem(n, "sinesp", "ibge") and _textos(n.values()) for n in nomes.values())
            and _igual(c["pelo_nome"], len(codigos) - len(nomes)) and _tem(fora, *regras["fora_da_origem"]) and all(map(sinesp._texto, fora.values())) and not set(fora) & codigos)


def _conferir_oficial(nome: str, item: dict, regras: dict, exigir) -> None:
    """O total do país de cada ano e a conferência com a outra publicação, com o desvio refeito. A mesma publicação tem os mesmos anos e os
    mesmos números: se o catálogo passar a usar outros, o texto da fonte também precisa mudar."""
    por_ano, oficial, de_agora = item["brasil_por_ano"], item["oficial"], regras["indicadores"][nome]["oficial"]
    exigir(all(map(_inteiro, por_ano.values())), f"{nome}: o total do Brasil não fecha, porque o de algum ano não é contagem")
    onde = f"{nome}: a conferência oficial"
    exigir(_tem(oficial, "fonte", "anos") and _textos([oficial["fonte"]]) and isinstance(oficial["anos"], dict) and oficial["anos"] and set(oficial["anos"]) <= set(por_ano), f"{onde} está sem fonte ou sem os anos")
    for ano, x in oficial["anos"].items():
        exigir(_tem(x, "publicado", "planilha", "desvio_pct") and _inteiro(x["publicado"], 1), f"{onde} não traz o número publicado")
        exigir(_igual(x["planilha"], por_ano[ano]), f"{nome}: o total do Brasil não fecha com o da conferência")
        exigir(_igual(x["desvio_pct"], round(100 * (x["planilha"] - x["publicado"]) / x["publicado"], 3)) and abs(x["desvio_pct"]) <= sinesp.MAX_DESVIO_PCT, f"{onde} tem desvio errado ou grande demais")
    if oficial["fonte"] == de_agora["fonte"]:
        exigir({a: x["publicado"] for a, x in oficial["anos"].items()} == {str(a): n for a, n in de_agora["brasil"].items()}, f"{onde} não traz os anos e os números que o catálogo dá para a mesma fonte")


def _cabe_nos_anos(valores: dict[str, int | None], branco: dict[str, dict[str, int]], brasil: dict[str, int], de_fora: set[str]) -> bool:
    """Se há como dividir pelos anos o que os municípios mostram no período. No ano em que a UF não tem detalhe em mês nenhum, os municípios
    dela somam zero, e o que eles mostram é dos outros. Em qualquer conjunto de anos, então, as UFs que só têm detalhe neles não passam do
    total do país neles. Esse total está em sinesp.json; o de cada UF não está, e não é suposto. Oculta vale ao menos 1.

    O que veio sem município não entra: ele não depende de detalhe. Nem Brasília, em `de_fora`, porque ele soma nela."""
    por_anos = Counter()
    for codigo, valor in valores.items():
        if (uf := UFS[codigo[:2]]) not in de_fora:
            por_anos[frozenset(a for a in brasil if branco.get(a, {}).get(uf) != 12)] += 1 if valor is None else valor
    return all(sum(n for com_detalhe, n in por_anos.items() if com_detalhe <= set(anos)) <= sum(brasil[a] for a in anos)
               for quantos in range(len(brasil) + 1) for anos in itertools.combinations(brasil, quantos))


def _registro_fecha(r: dict, colunas: dict[tuple[str, str], AnoNoAr], meses: dict[int, dict[str, int]], coletado_em: str, regras: dict) -> bool:
    """Se o bloco `versoes` de um sinesp.json tem tudo o que `registro` grava, com zero em cada ataque. O que dá para refazer dos arquivos é refeito."""
    if set(r) != {"no_ar", "ataque_conjunto", "margem_publica_ja_entrega", "cobertura_dos_mandados", "nao_demonstrado"}:
        return False
    quais, cobertura, limites = periodos(regras), r["cobertura_dos_mandados"], r["nao_demonstrado"]
    return (set(r["no_ar"]) == {"coletado_em", "sinesp_json_sha256"} and _sha256(r["no_ar"]["sinesp_json_sha256"]) and _data(r["no_ar"]["coletado_em"]) and r["no_ar"]["coletado_em"] <= coletado_em
            and _igual(r["ataque_conjunto"], {n: {q: ZERO for q in quandos} for n, quandos in quais.items()})
            and r["margem_publica_ja_entrega"] == {n: {q: margem_publica(colunas[n, q].valores, {c: UFS[c[:2]] for c in colunas[n, q].valores}) for q in quandos} for n, quandos in quais.items()}
            and _tem(cobertura, *map(str, meses)) and all(_cobertura_cabe(cobertura[str(a)], do_ano) for a, do_ano in meses.items())
            and isinstance(limites, list) and _textos(limites))


def _cobertura_cabe(x: dict, meses: dict[str, int]) -> bool:
    """Só deixou de ter dado quem agora está sem o ano inteiro. Quem passou a ter, ou mudou de meses, está entre os outros."""
    sem_o_ano = sum(m == 12 for m in meses.values())
    return (_tem(x, *COBERTURA) and all(map(_inteiro, x.values())) and x["deixaram_de_ter_dado"] <= sem_o_ano
            and x["passaram_a_ter_dado"] + x["outros_meses"] <= len(meses) - sem_o_ano)


def _conferir_tabela(nome: str, tabela: pa.Table, regras: dict, exigir) -> None:
    """Colunas, tipos, nulos, chaves e período de um Parquet, e o que uma contagem à vista pode ser."""
    anos, k = regras["coleta"]["anos"], regras["supressao"]["k"]
    medidas = [n for n, i in regras["indicadores"].items() if i["tabela"] == nome]
    contagens = [(n, pa.int32()) for n in medidas]
    esperado = pa.schema([("codigo", pa.string()), ("ano_inicial", pa.int16()), ("ano_final", pa.int16()), *contagens] if nome == VITIMAS
                         else [("codigo", pa.string()), ("ano", pa.int16()), *contagens, ("meses_sem_dado", pa.int8())])
    exigir(tabela.schema.equals(esperado), f"{nome} com outras colunas ou outros tipos")
    exigir(tabela.num_rows, f"{nome} sem nenhuma linha")
    exigir(not any(tabela[c].null_count for c in tabela.schema.names if c not in medidas), f"{nome} com nulo onde não cabe")
    codigos = tabela["codigo"].to_pylist()
    exigir(all(sinesp.CODIGO.fullmatch(c) and c[:2] in UFS and not c.endswith("00000") for c in codigos), f"{nome} com código de município que não existe")
    if nome == VITIMAS:
        exigir(set(tabela["ano_inicial"].to_pylist()) == {anos[0]} and set(tabela["ano_final"].to_pylist()) == {anos[-1]}, f"{nome}: o período não é o do catálogo, que é fixo")
        exigir(len(set(codigos)) == len(codigos), f"{nome} com linha repetida")
    else:
        chaves, meses = list(zip(codigos, tabela["ano"].to_pylist())), tabela["meses_sem_dado"].to_pylist()
        exigir({a for _, a in chaves} == set(anos), f"{nome}: o período não é o do catálogo, que é fixo")
        exigir(len(set(chaves)) == len(chaves), f"{nome} com linha repetida")
        exigir(set(chaves) == set(itertools.product(codigos, anos)), f"{nome} sem município em algum ano")
        exigir(all(0 <= m <= 12 and (m < 12 or v is None) for m, v in zip(meses, tabela[medidas[0]].to_pylist())), f"{nome} com meses sem dado que não cabem num ano, ou com número num ano sem dado")
    valores = [v for n in medidas for v in tabela[n].to_pylist() if v is not None]
    exigir(min(valores, default=0) >= 0, f"{nome} com valor negativo")
    exigir(not any(1 <= v < k for v in valores), f"{nome} mostra contagem de 1 a {k - 1}")


def _coluna(a_vista: dict[str, int | None], codigos: set[str], item: dict, por_ano: list, regras: dict, onde: str, exigir) -> AnoNoAr:
    """Uma coluna num período: os municípios da tabela, o que veio sem município, de sinesp.json, e os totais refeitos a partir deles."""
    k, declarada, zerado = regras["supressao"]["k"], item["supressao"], {"rodou": True, "reveladas": 0}
    exigir(_tem(item, "brasil", "sem_municipio", "supressao", "ataque_ao_arquivo_pronto"), f"{onde}: os campos do período não são os que a comparação conhece")
    com_a_celula = {UFS[c[:2]] for c in codigos} - set(regras["coleta"]["municipio_unico"])
    sem_municipio = item["sem_municipio"]
    exigir(set(sem_municipio) <= com_a_celula and all(v is None or _inteiro(v, 1) for v in sem_municipio.values()), f"{onde}: sem_municipio com UF ou valor que não cabe")
    exigir(not any(v is not None and v < k for v in sem_municipio.values()), f"{onde}: sem_municipio mostra contagem de 1 a {k - 1}")
    exigir(_igual(item["ataque_ao_arquivo_pronto"], ZERO) and _igual(declarada["motores"], {"intervalos": zerado, "programacao_linear": zerado | {"inconclusivas": 0}}), f"{onde}: não passou no teste de dedução")
    # UF que não está em sem_municipio não teve nada sem município, e isso é público.
    valores = a_vista | {SIGLAS_UF[uf] + "00000": sem_municipio.get(uf, 0) for uf in com_a_celula}
    brasil, visivel, ocultas = item["brasil"], sum(v or 0 for v in valores.values()), sum(v is None for v in valores.values())
    exigir(all(map(_inteiro, (brasil, *por_ano))) and brasil == sum(por_ano), f"{onde}: o total do Brasil não fecha com o de cada ano")
    exigir(brasil == visivel if not ocultas else brasil >= visivel + ocultas, f"{onde}: o total do Brasil não fecha com a tabela")
    positivas = sum(v is None or v > 0 for v in valores.values())
    medida = {"celulas_positivas": positivas, "celulas_ocultas": ocultas, "pct_celulas_ocultas": round(100 * ocultas / positivas, 2) if positivas else 0.0,
              "pct_valor_oculto": round(100 * (brasil - visivel) / brasil, 3) if brasil else 0.0}
    exigir(_tem(declarada, *medida, "motores", "rodadas_de_reforco") and _igual({c: declarada[c] for c in medida}, medida) and _inteiro(declarada["rodadas_de_reforco"]), f"{onde}: a supressão declarada não é a dos arquivos")
    return AnoNoAr(valores, brasil, "", {})


# ---------------------------------------------------------------------------------------------------------------
# O que se compara


def conferir_pastas(no_ar: Path, saida: Path) -> None:
    """A versão anterior não muda: a saída não pode ser a pasta dela, nem ficar dentro ou em volta."""
    a, b = Path(no_ar).resolve(), Path(saida).resolve()
    if a == b or a in b.parents or b in a.parents:
        raise ErroDeVersoes(f"{ONDE}: a versão anterior é imutável, e a pasta dela não pode ser a pasta da saída, nem uma dentro da outra")


def conferir_comparavel(anterior: Versao, esperados: set[str], coletado_em: str) -> None:
    """Os mesmos municípios nas duas, e a anterior primeiro. Comparar só os que as duas têm deixaria de fora justamente o que mudou."""
    if anterior.codigos != esperados:
        raise ErroDeVersoes(f"{ONDE}: as duas versões não têm os mesmos municípios. A candidata tem {len(esperados - anterior.codigos)} a mais e {len(anterior.codigos - esperados)} a menos")
    if anterior.coletado_em > coletado_em:
        raise ErroDeVersoes(f"{ONDE}: a versão anterior foi coletada depois da candidata: as pastas podem estar trocadas")


def conferir_mesma_origem(anterior: Versao, fontes: dict, contagens: dict, por_ano: dict[str, dict[str, int]], brancos: dict[str, dict], sem_dado: dict[int, dict[str, int]],
                          regras: dict) -> None:
    """O que o SHA-256 de cada planilha, que é público, diz do período. A que não mudou tem o mesmo tamanho, a mesma data, os mesmos totais
    do país e as mesmas UFs sem detalhe. Nenhuma mudou: os números e os meses sem dado têm de ser os mesmos. Só parte mudou: a mudança de
    cada município fica presa aos anos que mudaram, o ataque não conta com isso, e a candidata não passa."""
    iguais = {a for a in regras["coleta"]["anos"] if anterior.fontes[str(a)]["sha256"] == fontes[str(a)]["sha256"]}
    for ano in map(str, sorted(iguais)):
        if (any(anterior.fontes[ano][c] != fontes[ano][c] for c in ("bytes", "gerada_em")) or any(anterior.por_ano[n][ano] != totais[ano] for n, totais in por_ano.items())
                or any(anterior.brancos[n].get(ano) != x.get(ano) for n, x in brancos.items())):
            raise ErroDeVersoes(f"{ONDE} de {ano}: a versão anterior diz sair da mesma planilha, e o tamanho, a data, o total do país ou as UFs sem detalhe não são os mesmos")
    for nome, quandos in periodos(regras).items():
        for quando, anos in quandos.items():
            onde, antes, contagem = f"{ONDE}, {nome} de {quando}", anterior.colunas[nome, quando], contagens[nome, quando]
            if not iguais & set(anos):
                continue
            if not iguais >= set(anos):
                raise ErroDeVersoes(f"{onde}: só parte das planilhas mudou desde a versão anterior, e com os totais públicos de cada ano isso limita a mudança de cada município. O "
                                    "ataque às duas versões não cobre esse caso: espere o ministério gerar todas de novo")
            meses_iguais = regras["indicadores"][nome]["tabela"] == VITIMAS or anterior.meses[anos[0]] == sem_dado[anos[0]]
            if not meses_iguais or antes.em_municipios != sum(contagem.values()) or any(contagem[c] != v if v is not None else not contagem[c] for c, v in antes.valores.items()):
                raise ErroDeVersoes(f"{onde}: a versão anterior diz sair da mesma planilha, e os números ou os meses sem dado não são os mesmos")


def margem_publica(valores: dict[str, int | None], ufs: dict[str, str]) -> list[str]:
    """As UFs em que um lugar só tem registro. O total da UF, que é público, é o número dele: ocultá-lo aqui não protege nem a contagem nem a
    mudança. Zero e oculta se veem no arquivo, e por isso a lista não diz nada que ele já não diga."""
    return sorted(uf for uf, n in Counter(ufs[c] for c, v in valores.items() if v is None or v).items() if n == 1)


def registro(anterior: Versao, ataques: dict, valores: dict, meses: dict[int, dict[str, int]], ufs: dict[str, str], regras: dict) -> dict:
    """O que sinesp.json diz da comparação: com que versão, o resultado e o que ele não demonstra. Nada sobre que célula mudou, nem quanto."""
    cobertura = {}
    for ano, de_agora in meses.items():
        pares = [(anterior.meses[ano][c], m) for c, m in de_agora.items()]
        cobertura[str(ano)] = dict(zip(COBERTURA, (sum(a == 12 > b for a, b in pares), sum(b == 12 > a for a, b in pares), sum(a != b and 12 not in (a, b) for a, b in pares))))
    quais = periodos(regras)
    return {"no_ar": {"coletado_em": anterior.coletado_em, "sinesp_json_sha256": anterior.sha256},
            "ataque_conjunto": {n: {q: ataques[n, q] for q in quandos} for n, quandos in quais.items()},
            "margem_publica_ja_entrega": {n: {q: margem_publica(valores[n, q], ufs) for q in quandos} for n, quandos in quais.items()},
            "cobertura_dos_mandados": cobertura, "nao_demonstrado": regras["versoes"]["nao_demonstrado"]}


# ---------------------------------------------------------------------------------------------------------------
# A proteção e o ataque


@contextlib.contextmanager
def _motores(onde: str):
    """Motor que não termina não é motor que não achou nada. A mensagem dele fica de fora: não se sabe o que ela traz."""
    try:
        yield
    except (ErroDeVersoes, ErroDeDeducao):
        raise
    except Exception as erro:
        raise ErroDeDeducao(f"{onde}: um dos motores não terminou ({type(erro).__name__}), e sem os dois a candidata não passa") from None


def suprimir(nome: str, contagem: dict[str, int], ufs: dict[str, str], regras: dict, antes: AnoNoAr, onde: str) -> tuple[dict[str, int | None], dict, dict[str, int]]:
    """({lugar: valor, ou None se oculto}, situação, quantas cada motor revelou nas duas versões juntas, que é sempre zero)."""
    with _motores(onde):
        publicado, situacao, conjunto = sim_sinasc_versoes.suprimir(nome, contagem, ufs, sinesp.sem_criterio(regras), antes, onde)
    sinesp.exigir_criterio(publicado, contagem, situacao, regras, onde)
    return publicado, situacao, conjunto["ataque_ao_arquivo_pronto"]


def atacar(nome: str, publicado: dict[str, int | None], contagem: dict[str, int], ufs: dict[str, str], antes: AnoNoAr, k: int, onde: str) -> dict[str, int]:
    """As duas versões juntas, com a candidata como ela vai ser lida. Levanta ErroDeDeducao se uma contagem ou diferença de 1 a k-1 sai, ou se
    uma oculta de antes voltou a aparecer."""
    with _motores(onde):
        return sim_sinasc_versoes.atacar(nome, publicado, contagem, ufs, antes, k, onde)


def passa_do_criterio(coluna: AnoNoAr, criterio: dict) -> bool:
    """Se a coluna esconde mais do que o critério aceita, sem arredondar."""
    return sinesp.limite_que_passa(coluna.valores.values(), coluna.em_municipios, criterio) is not None


def conferir_apurado(bruto: bytes, apurado: dict) -> None:
    """O sinesp.json que vai para o disco diz o que a coleta apurou: a fonte, os totais e o resto. `arquivos` se confere com os bytes deles."""
    lido, esperado = _json(bruto), json.loads(json.dumps(apurado))
    if diferentes := [c for c, v in esperado.items() if c not in lido or not _igual(lido[c], v)]:
        raise ErroDeVersoes(f"{ONDE}, a candidata serializada: {RESUMO} não diz o que a coleta apurou em {', '.join(diferentes)}")


def linhas_apuradas(prontos: dict[tuple[str, str], dict[str, int | None]], sem_dado: dict[int, dict[str, int]], regras: dict) -> dict[str, list[dict]]:
    """{tabela: as linhas que ela tem de trazer, na ordem}, direto da supressão e dos meses sem dado."""
    anos, codigos, quais = regras["coleta"]["anos"], sorted(sem_dado[regras["coleta"]["anos"][0]]), periodos(regras)
    das = {t: [n for n in quais if regras["indicadores"][n]["tabela"] == t] for t in (VITIMAS, MANDADOS)}
    return {VITIMAS: [{"codigo": c, "ano_inicial": anos[0], "ano_final": anos[-1]} | {n: prontos[n, q][c] for n in das[VITIMAS] for q in quais[n]} for c in codigos],
            MANDADOS: [{"codigo": c, "ano": a, "meses_sem_dado": sem_dado[a][c]} | {n: prontos[n, str(a)][c] if sem_dado[a][c] < 12 else None for n in das[MANDADOS]} for c in codigos for a in anos]}


def conferir_tabelas(brutos: dict[str, bytes], esperadas: dict[str, list[dict]], regras: dict) -> None:
    """Cada linha dos Parquets que vão para o disco é a que a coleta apurou. Um valor, uma nula ou um mês no município errado mantém as somas,
    e o ataque não teria por que notar. Passa também pela leitura que a coleta seguinte fará, e não roda motor nenhum."""
    onde = f"{ONDE}, a saída serializada"
    lida = ler(brutos, regras, onde)
    for nome, linhas in esperadas.items():
        if lida.tabelas[nome].to_pylist() != linhas:
            raise ErroDeVersoes(f"{onde}: as linhas de {nome} não são as que a coleta apurou")


def conferir_pronta(brutos: dict[str, bytes], anterior: Versao, contagens: dict[tuple[str, str], dict[str, int]], sem_dado: dict[int, dict[str, int]], ufs: dict[str, str], regras: dict) -> None:
    """Tudo de novo, a partir dos bytes que vão para o disco: a coerência entre os arquivos, os meses sem dado de cada município, o critério, o
    ataque à candidata sozinha, o ataque às duas versões e o que o registro diz deles. `contagens` só dá os totais das UFs e a prova de que o
    ataque não errou."""
    pronta, sup, ataques = ler(brutos, regras, f"{ONDE}, a candidata serializada"), regras["supressao"], {}
    conferir_comparavel(anterior, pronta.codigos, pronta.coletado_em)
    if pronta.meses != sem_dado:
        raise ErroDeVersoes(f"{ONDE}, a candidata serializada: os meses sem dado de algum município não são os da coleta")
    for (nome, quando), coluna in pronta.colunas.items():
        onde, contagem = f"{ONDE}, {nome} de {quando}, na saída serializada", contagens[nome, quando]
        if passa_do_criterio(coluna, sup["criterio_publicacao"]):
            raise ErroDeDeducao(f"{onde}: passa do critério de publicação")
        tabela, ano = (VITIMAS, None) if regras["indicadores"][nome]["tabela"] == VITIMAS else (MANDADOS, int(quando))
        with _motores(onde):
            sinesp.atacar(pronta.tabelas[tabela], nome, ano, {c: v for c, v in coluna.valores.items() if c.endswith("00000")}, contagem, ufs, sup["k"], onde)
        ataques[nome, quando] = atacar(nome, coluna.valores, contagem, ufs, anterior.colunas[nome, quando], sup["k"], onde)
    if pronta.comparacao != registro(anterior, ataques, {onde: c.valores for onde, c in pronta.colunas.items()}, pronta.meses, ufs, regras):
        raise ErroDeVersoes(f"{ONDE}, a candidata serializada: o registro da comparação não é o que os ataques deram")
