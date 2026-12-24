"""Tabelas da educação (F1c): agregação do Censo Escolar e do Ideb, supressão, teste de dedução e partições. Fora do site.

    python -m pipeline.educacao construir --cache PASTA --municipios build/coleta/ibge.json --saida build/educacao [--no-ar PASTA]
        Lê do cache os arquivos que `python -m pipeline.inep coletar` baixou, sem usar a rede. Confere o SHA-256 de
        cada um com o índice do cache e o contrato com pipeline/inep.py. Grava ano=AAAA/censo_mun_rede.parquet,
        ano=AAAA/censo_mun_rede_etapa.parquet, ideb.parquet e educacao.json, com as regras, as fontes, os testes e o
        SHA-256 de cada arquivo. Se um ano não passa no teste de dedução, nada é gravado.

As regras (k, critério, etapas, por que uma métrica não tem supressão) estão em catalogo/educacao.yaml.

**A conta que fecha.** O total da rede (QT_MAT_BAS) não é a soma das cinco etapas: ele também tem a educação
profissional concomitante, a subsequente e a de formação inicial. Medido nos seis anos de 2019 a 2024, em 1,33 milhão
de linhas: a soma nunca passa do total em nenhuma escola, e a diferença, de 1,1 a 1,5 milhão de matrículas por ano, é
de 1 a 4 em 14 a 28 pares de município e rede por ano. Com as duas tabelas visíveis, ela sairia por subtração. Por isso a
diferença entra no sistema como uma sexta categoria, FORA, que é contagem de pessoas como as outras e nunca é
publicada: com ela, a soma das seis é exatamente o total, em todo nível. Escola em que a soma passa do total é
recusada, porque a sexta categoria seria negativa e a conta deixaria de fechar.

**O que quem lê sabe**, além das células visíveis, e o ataque também:
- zero é sempre publicado, então célula oculta vale ao menos 1. O sistema só tem as células positivas;
- onde a rede não tem matrícula FORA: é saber se existe curso técnico ali. Quantas são, quando há, não;
- escola e turma são visíveis, e cada uma tem ao menos uma matrícula: a matrícula oculta da rede não é menor que o
  número de turmas, nem os docentes que o de escolas, onde isso é verdade nos dados;
- as margens de MARGENS (município, UF x rede, UF x etapa, rede x etapa, UF, Brasil), que esta entrega não publica,
  mas uma página pode vir a mostrar. A margem que revelaria algo entra como desconhecida e é contada na situação do
  ano (margens_que_nao_podem_ser_publicadas). Outra soma, como município x etapa, pede refazer o teste.

**Entre versões.** O INEP republica anos antigos. Com `--no-ar PASTA`, a versão já publicada entra no teste junto com a
nova, e o ano que não mudou fica como está. Ver educacao_versoes.py. Sem a opção, nada muda.

**Supressão.** Primária (1 a k-1); a rede oculta esconde as etapas dela; complementar (supressao.complementar) nas somas
que quem lê conhece; e o reforço guiado pelo teste, até os dois motores darem zero: intervalos (deducao.Sistema) e
programação linear (deducao_lp). Zero nunca é escolhido para esconder. Matrículas e docentes são sistemas separados.
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import os
import re
import shutil
import sys
import zipfile
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from . import deducao, deducao_lp, educacao_no_ar, inep, inep_cliente, supressao, xlsx
from .contrato import ErroDeContrato

CATALOGO = Path(__file__).resolve().parent.parent / "catalogo" / "educacao.yaml"
RESUMO = "educacao.json"
REDE, REDE_ETAPA, IDEB = "censo_mun_rede", "censo_mun_rede_etapa", "ideb"
MOTORES = ["intervalos", "programacao_linear"]
ETAPAS = ["infantil", "fund_iniciais", "fund_finais", "medio", "eja"]
FORA = "fora_das_etapas"
AMOSTRAS = 41                 # pontos viáveis, no máximo, para separar as candidatas da programação linear
# As contagens de pessoas de cada tabela: a supressão delas não pode ser desligada no catálogo.
DE_PESSOAS = {(REDE, "matriculas"), (REDE, "docentes"), (REDE_ETAPA, "matriculas")}
METRICAS = {REDE: ["escolas", "matriculas", "docentes", "turmas"], REDE_ETAPA: ["matriculas"], IDEB: ["ideb"]}
CHAVES = {REDE: ["ano", "codigo", "uf", "rede"], REDE_ETAPA: ["ano", "codigo", "uf", "rede", "etapa"],
          IDEB: ["codigo", "uf", "etapa", "rede", "ano"]}

# Uma tabela é um nó: as colunas da chave. Cada família tem níveis, do mais fino ao mais grosso, e acima do último
# está a soma inteira.
No = tuple[str, ...]
NIVEIS = (("codigo", "uf"), ("rede",), ("etapa", "grupo"))
MUN_REDE: No = ("codigo", "rede")
MUN_REDE_ETAPA: No = ("codigo", "rede", "etapa")
MARGENS: dict[str, list[No]] = {
    "matriculas": [("codigo",), ("uf", "rede"), ("uf", "etapa"), ("rede", "etapa"), ("uf",), ("rede",), ("etapa",), ()],
    "docentes": [("codigo",), ("uf", "rede"), ("uf",), ("rede",), ()]}


class ErroDeRegras(ValueError):
    """catalogo/educacao.yaml contradiz as próprias regras."""


class ErroDeDeducao(RuntimeError):
    """O teste de dedução revelou alguma contagem, ou não rodou quando era obrigatório. Nada é gravado."""


class ErroDeSaida(RuntimeError):
    """A pasta de saída tem outra coisa, e não é apagada."""


# ---------------------------------------------------------------------------------------------------------------
# Regras


def validar(regras: dict, regras_inep: dict) -> None:
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroDeRegras(f"catalogo/educacao.yaml: {mensagem}")

    exigir(isinstance(regras, dict) and regras.get("versao") == 1, "versão 1")
    problema = educacao_no_ar.problema_nas_regras(regras)
    exigir(problema is None, problema)
    sup, censo = regras.get("supressao") or {}, regras.get("censo") or {}
    coleta, ideb = regras_inep["bases"]["inep_censo_escolar"], regras_inep["bases"]["inep_ideb"]
    exigir(type(sup.get("k")) is int and sup["k"] >= 2, "supressao.k é um inteiro de 2 para cima")
    exigir(sup.get("motivo_por_celula") is False, "supressao.motivo_por_celula é false: o motivo entrega a contagem")
    exigir(sup.get("motores") == MOTORES, f"supressao.motores é {MOTORES}: os dois precisam dar zero")
    exigir(type(sup.get("reforco_max_rodadas")) is int and sup["reforco_max_rodadas"] >= 0, "supressao.reforco_max_rodadas")
    criterio = sup.get("criterio_publicacao") or {}
    exigir(all(isinstance(criterio.get(c), (int, float)) and 0 <= criterio[c] <= 100
               for c in ("valor_oculto_pct_max", "celulas_ocultas_pct_max")),
           "supressao.criterio_publicacao com valor_oculto_pct_max e celulas_ocultas_pct_max, de 0 a 100")
    versoes = regras.get("versoes") or {}
    exigir(versoes.get("ataque_conjunto_obrigatorio") is True and versoes.get("herdar_ocultas") is True,
           "versoes.ataque_conjunto_obrigatorio e versoes.herdar_ocultas são true: sem eles, duas versões entregam a diferença")
    exigir(set(censo.get("redes") or {}) == set(coleta["dependencia"]["valores"]) and len(set(censo["redes"].values())) == 4,
           "censo.redes dá um nome a cada dependência de inep.yaml")
    # Outra etapa se sobreporia a estas, e a diferença para o total poderia ficar negativa.
    exigir(list(censo.get("etapas") or {}) == ETAPAS, f"censo.etapas são {ETAPAS}, nesta ordem")
    colunas = [*censo["etapas"].values(), censo.get("total"), censo.get("docentes"), censo.get("turmas")]
    exigir(len(set(colunas)) == len(colunas) and set(colunas) <= set(coleta["contagens"]),
           "censo: colunas diferentes entre si e conferidas por inep.yaml")
    exigir(set((regras.get("ideb") or {}).get("redes") or {}) == set(ideb["rede"]["valores"]),
           "ideb.redes dá um nome a cada rede de inep.yaml")
    exigir(set(regras.get("tabelas") or {}) == set(METRICAS), f"tabelas são {sorted(METRICAS)}")
    for tid, tabela in regras["tabelas"].items():
        exigir(tabela.get("rotulo") and tabela.get("base") in regras_inep["bases"] and tabela.get("ressalvas"),
               f"{tid}: rotulo, base e ressalvas")
        exigir(tabela.get("chave") == CHAVES[tid], f"{tid}.chave é {CHAVES[tid]}")
        exigir(list(tabela.get("metricas") or {}) == METRICAS[tid], f"{tid}.metricas são {METRICAS[tid]}")
        for nome, metrica in tabela["metricas"].items():
            regra = metrica.get("supressao") or {}
            exigir(metrica.get("rotulo") and metrica.get("unidade") and type(regra.get("aplica")) is bool,
                   f"{tid}.{nome}: rotulo, unidade e supressao.aplica")
            exigir(regra["aplica"] == ((tid, nome) in DE_PESSOAS), f"{tid}.{nome}: supressao.aplica vale para contagem de pessoas")
            exigir(regra["aplica"] or str(regra.get("motivo") or "").strip(), f"{tid}.{nome}: sem supressão, precisa do motivo")


def carregar_regras(caminho: Path = CATALOGO) -> dict:
    regras = yaml.safe_load(Path(caminho).read_text(encoding="utf-8"))
    validar(regras, inep.carregar_regras())
    return regras


# ---------------------------------------------------------------------------------------------------------------
# Leitura dos arquivos do INEP


@dataclass
class Censo:
    """Um ano do Censo Escolar por município e rede, com os valores verdadeiros: não sai do pipeline."""
    ano: int
    redes: pd.DataFrame          # codigo, uf, rede, escolas, matriculas, docentes, turmas, uma coluna por etapa e FORA
    relacao: dict                # a soma das etapas contra o total, no Brasil
    sem_docente: int             # escolas com matrícula e sem docente informado
    contrato: dict


def _visivel_ou_nulo(valor: int, k: int) -> int | None:
    return None if 1 <= valor < k else valor


def _escolas(caminho: Path, ano: int, regra: dict, contagens: list[str], total: str) -> tuple[pd.DataFrame, str]:
    """(uma linha por escola do cadastro, com município, dependência e `contagens` como estão no arquivo; o nome do CSV
    de onde sai `total`). A coluna `linha` é a linha da escola nesse CSV.

    No esquema v2, as contagens dos outros CSVs entram pelo código da escola, e ficam vazias na que não está neles, como
    a paralisada no esquema v1. O código só serve para juntar e não sai daqui; o nome da escola nem é lido."""
    chave, df, origem = regra["chave"], None, ""
    with zipfile.ZipFile(caminho) as z:
        for item in inep.csvs_do_censo(regra, ano).values():
            colunas = [c for c in contagens if c in item["contagens"]]
            lugar = [regra["municipio"], regra["dependencia"]["coluna"]] if df is None else []
            with z.open(next(m for m in z.infolist() if inep._nome_interno(m.filename) == item["csv"])) as bruto:
                lido = pd.read_csv(bruto, sep=regra["separador"], encoding=regra["codificacao"], dtype=str, keep_default_na=False,
                                   usecols=[chave, *lugar, *colunas])
            if total in colunas:
                origem, lido["linha"] = item["csv"], np.arange(2, len(lido) + 2)
            if df is None:
                df = lido
                continue
            df = df.merge(lido, how="left", on=chave, validate="one_to_one", indicator="achada")
            if int((df.pop("achada") == "both").sum()) != len(lido):
                raise ErroDeContrato(f"{caminho.name}: {item['csv']} tem escola que não está no cadastro")
            df[colunas] = df[colunas].fillna("")
    return df.drop(columns=chave), origem


def ler_censo(caminho: Path, ano: int, regra: dict, municipios: dict[str, str], regras: dict) -> Censo:
    """Confere o contrato do arquivo e soma as escolas por município e rede."""
    contrato = inep.conferir_censo(caminho, ano, regra, municipios)
    censo, k = regras["censo"], regras["supressao"]["k"]
    dependencia = regra["dependencia"]["coluna"]
    contagens = [*censo["etapas"].values(), censo["total"], censo["docentes"], censo["turmas"]]
    df, origem = _escolas(caminho, ano, regra, contagens, censo["total"])
    sem_docente = df[censo["docentes"]].isin(["", "0"])
    df[contagens] = df[contagens].replace("", "0").astype(np.int64)
    if len(df) != contrato["linhas"] or int(df[censo["total"]].sum()) != contrato[f"total_{regra['total'].lower()}"]:
        raise ErroDeContrato(f"{caminho.name}: a soma por rede leu outras linhas que não as conferidas no contrato")
    total = df[censo["total"]]
    fora = total - df[list(censo["etapas"].values())].sum(axis=1)
    if (fora < 0).any():
        linhas = ", ".join(f"linha {int(i)}" for i in df.loc[fora < 0, "linha"][:inep.EXEMPLOS])
        raise ErroDeContrato(f"{caminho.name}: em {origem}, a soma das etapas passa de {censo['total']} em {int((fora < 0).sum())} "
                             f"escola(s) (por exemplo, {linhas})")
    ordem = list(censo["redes"].values())
    escolas = pd.DataFrame({"codigo": df[regra["municipio"]], "rede": df[dependencia].map(censo["redes"]).map(ordem.index),
                            "escolas": (total > 0).astype(np.int64), "matriculas": total, "docentes": df[censo["docentes"]],
                            "turmas": df[censo["turmas"]], **{e: df[c] for e, c in censo["etapas"].items()}, FORA: fora})
    redes = escolas.groupby(["codigo", "rede"], sort=True, as_index=False).sum()
    redes.insert(1, "uf", redes["codigo"].map(municipios))
    redes["rede"] = pd.Categorical.from_codes(redes["rede"], categories=ordem)
    bas, resto = int(total.sum()), int(fora.sum())
    # Uma diferença nacional de 1 a k-1 seria uma contagem pequena, e a soma das etapas a devolveria.
    relacao = {"qt_mat_bas": _visivel_ou_nulo(bas, k), "diferenca": _visivel_ou_nulo(resto, k),
               "soma_etapas": None if _visivel_ou_nulo(resto, k) is None else _visivel_ou_nulo(bas - resto, k),
               "escolas_com_diferenca": int((fora > 0).sum()), "pares_municipio_rede_com_diferenca": int((redes[FORA] > 0).sum()),
               "escolas_com_soma_maior": 0}
    return Censo(ano, redes, relacao, int(((total > 0) & sem_docente).sum()), contrato)


def ler_ideb(caminho: Path, etapa: str, regra: dict, municipios: dict[str, str], regras: dict) -> tuple[list[tuple], dict]:
    """(linhas na ordem da chave da tabela, com o valor ou None; contagem de valores e de marcas por ano)."""
    contrato = inep.conferir_ideb(caminho, etapa, regra, municipios)
    fonte, nome, _ = inep._abrir_ideb(caminho, etapa, regra, caminho.name)
    redes, colunas = regras["ideb"]["redes"], {ano: regra["valor"].format(ano=ano) for ano in regra["anos"]}
    marcas = {str(ano): {"com_valor": 0} for ano in regra["anos"]}
    indice, saida, lidas = None, [], 0
    for _, valores in xlsx.linhas(fonte, nome=nome):
        if indice is None:
            if valores and valores[0] == regra["uf"]:
                indice = {v: i for i, v in enumerate(valores) if isinstance(v, str)}
            continue
        uf = valores[indice[regra["uf"]]] if indice[regra["uf"]] < len(valores) else None
        if not (isinstance(uf, str) and re.fullmatch(r"[A-Z]{2}", uf)):
            continue
        lidas += 1
        codigo, rede = str(valores[indice[regra["municipio"]]]), redes[valores[indice[regra["rede"]["coluna"]]]]
        for ano, coluna in colunas.items():
            valor, contagem = valores[indice[coluna]], marcas[str(ano)]
            if isinstance(valor, str):       # marca de ausência que o contrato já conferiu: nula, nunca zero
                contagem[valor], valor = contagem.get(valor, 0) + 1, None
            else:
                contagem["com_valor"], valor = contagem["com_valor"] + 1, float(valor)
            saida.append((codigo, municipios[codigo], etapa, rede, ano, valor))
    esperadas = {ano: {"com_valor": 0} | c for ano, c in contrato["anos"].items()}
    if lidas != contrato["linhas"] or marcas != esperadas:
        raise ErroDeContrato(f"{caminho.name}: a tabela leu outras linhas que não as conferidas no contrato")
    return saida, {ano: dict(sorted(c.items())) for ano, c in marcas.items()}


# ---------------------------------------------------------------------------------------------------------------
# O sistema de somas


def _nivel(no: No, familia: tuple[str, ...]) -> int:
    return next((i for i, c in enumerate(familia) if c in no), len(familia))


def _acima(no: No, outro: No) -> bool:
    """Se `outro` é uma soma de `no`: o mesmo nível ou um mais grosso em cada família, e não o próprio."""
    return no != outro and all(_nivel(no, f) <= _nivel(outro, f) for f in NIVEIS)


def _nome(no: No) -> str:
    return "+".join(no) or "brasil"


class Cubo:
    """Uma contagem nas chaves mais finas (as folhas) e todas as somas que se pode montar com ela, com e sem publicação.

    Só entram células positivas: zero é público. `grupo[no]` diz a célula do nó em que cada folha cai."""

    def __init__(self, colunas: dict[str, np.ndarray], valor: np.ndarray):
        familias = [f for f in NIVEIS if f[0] in colunas]
        self.folha: No = tuple(f[0] for f in familias)
        opcoes = itertools.product(*[range(len(f) + 1) for f in familias])
        self.nos: list[No] = [tuple(f[i] for f, i in zip(familias, o) if i < len(f)) for o in sorted(opcoes, key=lambda o: (sum(o), o))]
        self.grupo, self.valor, self.primeira = {}, {}, {}
        for no in self.nos:
            chave = np.zeros(valor.size, dtype=np.int64)
            for c in no:
                chave = chave * (int(colunas[c].max(initial=0)) + 1) + colunas[c]
            _, self.primeira[no], self.grupo[no] = np.unique(chave, return_index=True, return_inverse=True)
            self.valor[no] = np.zeros(self.primeira[no].size, dtype=np.int64)
            np.add.at(self.valor[no], self.grupo[no], valor)
        if not np.array_equal(self.grupo[self.folha], np.arange(valor.size)):
            raise ValueError("folhas repetidas ou fora de ordem")
        um_nivel = lambda a, b: sum(_nivel(b, f) - _nivel(a, f) for f in NIVEIS) == 1
        self.arestas = [(a, b, self.linha(a, b)) for a in self.nos for b in self.nos if _acima(a, b) and um_nivel(a, b)]
        self.classe = self._classes()

    def linha(self, no: No, soma: No) -> np.ndarray:
        """Para cada célula de `no`, a célula de `soma` que a contém."""
        return self.grupo[soma][self.primeira[no]]

    def _classes(self) -> dict[No, np.ndarray]:
        """O número da célula, igual para as que são a mesma contagem: a soma de uma parcela só é a própria parcela."""
        inicio = np.cumsum([0, *(self.valor[no].size for no in self.nos)])
        classe = {no: np.arange(i, i + self.valor[no].size) for no, i in zip(self.nos, inicio)}
        mudou = True
        while mudou:
            mudou = False
            for fino, grosso, idx in self.arestas:
                so = np.bincount(idx, minlength=self.valor[grosso].size)[idx] == 1
                menor = np.minimum(classe[fino][so], classe[grosso][idx[so]])
                if (menor != classe[fino][so]).any() or (menor != classe[grosso][idx[so]]).any():
                    classe[fino][so], classe[grosso][idx[so]], mudou = menor, menor, True
        return classe


@dataclass
class Vista:
    """O que quem lê vê de uma medida: as tabelas publicadas, da mais grossa à mais fina, e as margens supostas."""
    cubo: Cubo
    tabelas: list[No]
    margens: list[No]
    k: int
    piso: dict[No, np.ndarray] = field(default_factory=dict)    # o mínimo que quem lê sabe da célula oculta; sem ele, 1
    nunca: dict[No, np.ndarray] = field(default_factory=dict)   # células que ninguém publica: a categoria FORA
    oculta: dict[No, np.ndarray] = field(default_factory=dict)

    def __post_init__(self):
        self.conhecidos = [*self.tabelas, *self.margens]
        for no in self.conhecidos:
            self.nunca.setdefault(no, np.zeros(self.cubo.valor[no].size, dtype=bool))
        self.somas = {no: self._somas(no) for no in self.cubo.nos}
        self.linhas = {tabela: self._linhas(tabela) for tabela in self.tabelas}

    @property
    def visivel(self) -> dict[No, np.ndarray]:
        return {no: ~self.oculta[no] & ~self.nunca[no] for no in self.conhecidos}

    def _somas(self, no: No) -> list[No]:
        """As somas conhecidas logo acima de um nó, sem as que passam por outra conhecida."""
        acima = [s for s in self.conhecidos if _acima(no, s)]
        return [s for s in acima if not any(_acima(o, s) for o in acima)]

    def _linhas(self, tabela: No) -> list[np.ndarray]:
        """As linhas marginais da complementar. Cada célula de uma linha que nunca está em risco fica numa linha só
        dela: a que tem uma parcela FORA de k ou mais, que ninguém conhece, e a soma da própria FORA."""
        saida, valor = [], self.cubo.valor[tabela]
        for soma in self.somas[tabela]:
            g = self.cubo.linha(tabela, soma)
            solta = np.bincount(g, weights=self.nunca[tabela] & (valor >= self.k))[g] > 0
            solta |= self.nunca[soma][g]
            saida.append(np.where(solta, self.cubo.valor[soma].size + np.arange(g.size), g))
        return saida

    def unica(self, no: No, visivel: dict[No, np.ndarray]) -> np.ndarray:
        """Células que são a mesma contagem que uma soma visível: escondê-las só adianta escondendo a soma também."""
        classe, marca = self.cubo.classe, np.zeros(sum(v.size for v in self.cubo.valor.values()), dtype=bool)
        for soma in self.conhecidos:
            if _acima(no, soma):
                marca[classe[soma][visivel[soma]]] = True
        return marca[classe[no]]


def vista_das_matriculas(redes: pd.DataFrame, k: int) -> tuple[Vista, np.ndarray, np.ndarray]:
    """(vista, linha de `redes` de cada célula de município x rede, posição de cada folha em `redes` x categoria)."""
    categorias = [*ETAPAS, FORA]
    valores = redes[categorias].to_numpy(np.int64)
    posicoes = np.flatnonzero(valores.ravel())
    origem, etapa = np.divmod(posicoes, len(categorias))
    fora = etapa == len(ETAPAS)
    cubo = Cubo(_lugares(redes, origem) | {"etapa": etapa, "grupo": fora.astype(np.int64)}, valores.ravel()[posicoes])
    linha = origem[cubo.primeira[MUN_REDE]]
    margens = MARGENS["matriculas"]
    nunca = {no: fora[cubo.primeira[no]] for no in (MUN_REDE_ETAPA, *margens) if "etapa" in no}
    vista = Vista(cubo, [MUN_REDE, MUN_REDE_ETAPA], margens, k, nunca=nunca,
                  piso=_piso(cubo, redes[["escolas", "turmas"]].max(axis=1).to_numpy()[linha]))
    return vista, linha, posicoes


def vista_dos_docentes(redes: pd.DataFrame, k: int) -> tuple[Vista, np.ndarray]:
    valores = redes["docentes"].to_numpy(np.int64)
    linha = np.flatnonzero(valores)
    cubo = Cubo(_lugares(redes, linha), valores[linha])
    return Vista(cubo, [MUN_REDE], MARGENS["docentes"], k, piso=_piso(cubo, redes["escolas"].to_numpy()[linha])), linha


def _lugares(redes: pd.DataFrame, linhas: np.ndarray) -> dict[str, np.ndarray]:
    """Município, UF e rede de cada folha como números, na ordem das linhas de `redes`."""
    codigo, uf = (np.unique(redes[c].to_numpy(str), return_inverse=True)[1] for c in ("codigo", "uf"))
    return {"codigo": codigo[linhas], "uf": uf[linhas], "rede": redes["rede"].cat.codes.to_numpy(np.int64)[linhas]}


def _piso(cubo: Cubo, minimo: np.ndarray) -> dict[No, np.ndarray]:
    """O mínimo da célula oculta de município x rede. Onde o dado contraria a regra, o piso é o próprio valor: o ataque
    fica mais forte que o de quem lê, e o verdadeiro nunca sai do intervalo."""
    return {MUN_REDE: np.minimum(cubo.valor[MUN_REDE], np.maximum(minimo, 1))}


# ---------------------------------------------------------------------------------------------------------------
# Supressão e reforço


def _suprimir(vista: Vista, forcadas: dict[No, np.ndarray]) -> dict[No, np.ndarray]:
    """Primária, igualdade, família e complementar, até nada mudar."""
    cubo, k = vista.cubo, vista.k
    oculta = {no: supressao.pequena(cubo.valor[no], k) | forcadas[no] for no in vista.conhecidos}
    antes = -1
    while (agora := sum(int(m.sum()) for m in oculta.values())) != antes:
        antes = agora
        # A mesma contagem em dois lugares some dos dois.
        marca = np.zeros(sum(v.size for v in cubo.valor.values()), dtype=bool)
        for no, m in oculta.items():
            marca[cubo.classe[no][m]] = True
        for no in oculta:
            oculta[no] = marca[cubo.classe[no]]
        mae = None
        for tabela in vista.tabelas:
            if mae is not None:
                oculta[tabela] |= oculta[mae][cubo.linha(tabela, mae)]
            visivel = {no: ~oculta[no] & ~vista.nunca[no] for no in vista.conhecidos}
            oculta[tabela] = supressao.complementar(oculta[tabela], vista.linhas[tabela], [cubo.valor[tabela]], k,
                                                    vista.unica(tabela, visivel) | vista.nunca[tabela])
            mae = tabela
    return oculta


def _reforcar(vista: Vista, expostas: dict[No, np.ndarray], forcadas: dict[No, np.ndarray]) -> int:
    """O que ocultar a mais depois de um ataque que revelou algo. Altera `forcadas` e devolve quantas são novas.

    Em cada soma conhecida que contém uma célula exposta, a menor célula visível some também. Se não há outra visível,
    a própria soma deixa de ser conhecida. Uma soma que ninguém publica e ficou exata é protegida pelas somas acima
    dela, com uma célula que não é parcela dela.

    Uma célula FORA também sai pelas outras FORA da mesma UF ou rede: o total menos as etapas dá a soma delas, e as
    das redes visíveis por inteiro são conhecidas. Aí, uma dessas redes perde a menor etapa, ou o total."""
    cubo, visivel, folha, novas, feitas = vista.cubo, vista.visivel, vista.tabelas[-1], 0, set()

    def ocultar(no: No, celula: int) -> None:
        nonlocal novas
        forcadas[no][celula], visivel[no][celula] = True, False
        novas += 1
        if no in vista.margens:
            # As células visíveis abaixo devolveriam a margem pela soma: uma delas some junto.
            tabela = next(t for t in vista.tabelas if _acima(t, no))
            abaixo = cubo.linha(tabela, no) == celula
            if visivel[tabela][abaixo].all():
                ocultar(tabela, menor(tabela, np.flatnonzero(abaixo)))

    def menor(no: No, celulas: np.ndarray) -> int:
        sozinha = vista.unica(no, visivel)[celulas]
        return int(celulas[np.lexsort((celulas, cubo.valor[no][celulas], sozinha))[0]])

    def ocultar_outra_fora(candidatas: np.ndarray) -> None:
        """Entre as folhas FORA de redes visíveis por inteiro, tira a exatidão da que custa menos."""
        rede = cubo.linha(folha, MUN_REDE)
        etapas = ~vista.nunca[folha]
        inteira = visivel[MUN_REDE] & (np.bincount(rede, weights=etapas & ~visivel[folha], minlength=cubo.valor[MUN_REDE].size) == 0)
        opcoes = []
        for f in np.flatnonzero(candidatas & vista.nunca[folha] & inteira[rede]):
            partes = np.flatnonzero((rede == rede[f]) & etapas)
            no, celula = (folha, menor(folha, partes)) if partes.size else (MUN_REDE, int(rede[f]))
            opcoes.append((int(cubo.valor[no][celula]), no, celula))
        if opcoes:
            ocultar(*min(opcoes)[1:])

    # A mesma contagem exposta numa tabela e numa soma que ninguém publica é tratada uma vez só, na tabela.
    classes_expostas = {int(cubo.classe[no][c]) for no in vista.conhecidos if no in expostas for c in np.flatnonzero(expostas[no])}
    for no, mascara in expostas.items():
        conhecido = no in vista.conhecidos
        onde = no if conhecido else folha
        for c in np.flatnonzero(mascara):
            if not conhecido and int(cubo.classe[no][c]) in classes_expostas:
                continue
            for soma in vista.somas[no]:
                alvo = int(cubo.linha(no, soma)[c])
                if (no, soma, alvo) in feitas:
                    continue
                feitas.add((no, soma, alvo))
                candidatas = (cubo.linha(onde, soma) == alvo) & visivel[onde]
                if not conhecido:
                    candidatas &= cubo.linha(onde, no) != c
                if vista.nunca[soma][alvo]:
                    if onde == folha:
                        ocultar_outra_fora((cubo.linha(folha, soma) == alvo) & (cubo.linha(folha, no) != c))
                elif candidatas.any():
                    ocultar(onde, menor(onde, np.flatnonzero(candidatas)))
                elif visivel[soma][alvo]:
                    ocultar(soma, alvo)
    if not novas:
        # Nada mais cabe nas somas vizinhas: as mais altas que contêm a célula deixam de ser conhecidas.
        for no, mascara in expostas.items():
            for soma in (s for s in vista.margens if _acima(no, s)):
                for alvo in np.unique(cubo.linha(no, soma)[mascara]):
                    if visivel[soma][alvo]:
                        ocultar(soma, int(alvo))
    if not novas:
        # Último recurso: sobram só as tabelas publicadas, sem margem nenhuma, a não ser a que é uma célula publicada.
        publicada = np.zeros(sum(v.size for v in cubo.valor.values()), dtype=bool)
        for tabela in vista.tabelas:
            publicada[cubo.classe[tabela][visivel[tabela]]] = True
        for soma in vista.margens:
            sobram = visivel[soma] & ~publicada[cubo.classe[soma]]
            forcadas[soma] |= sobram
            novas += int(sobram.sum())
    return novas


# ---------------------------------------------------------------------------------------------------------------
# Teste de dedução, com os dois motores


def _limites(vista: Vista) -> tuple[dict, dict, dict]:
    """O menor e o maior valor de cada célula para quem lê, e a máscara das que ele não sabe. A soma só de células
    visíveis ele calcula, mesmo que ninguém a publique; como cada parcela é de k para cima, ela nunca é pequena."""
    lo, hi, escondida, visivel = {}, {}, {}, vista.visivel
    folhas_ocultas = ~visivel[vista.tabelas[-1]]
    for no in vista.cubo.nos:
        valor = vista.cubo.valor[no]
        ve = np.bincount(vista.cubo.grupo[no], weights=folhas_ocultas, minlength=valor.size) == 0
        if no in visivel:
            ve |= visivel[no]
        lo[no] = np.where(ve, valor, vista.piso.get(no, 1))
        hi[no] = np.where(ve, valor, deducao.INF)
        escondida[no] = ~ve
    return lo, hi, escondida


def _por_intervalos(vista: Vista) -> tuple[int, dict[No, np.ndarray]]:
    """(contagens de 1 a k-1 reveladas, células expostas por nó). Confere que o valor verdadeiro cabe no resultado."""
    s, (lo, hi, escondida) = deducao.Sistema(vista.k), _limites(vista)
    for no in vista.cubo.nos:
        s.no(_nome(no), np.where(escondida[no], deducao.LIVRE, deducao.VISIVEL), vista.cubo.valor[no], no in vista.tabelas,
             lo=lo[no], hi=hi[no])
    for fino, grosso, indice in vista.cubo.arestas:
        s.aresta(_nome(fino), _nome(grosso), indice)
    s.propagar()
    s.conferir_solidez()
    expostas = {}
    for no in vista.cubo.nos:
        celula, valor = s.nos[_nome(no)], vista.cubo.valor[no]
        exata = escondida[no] & (celula.lo == celula.hi)
        # Uma oculta grande que ficou exata deixa de proteger as vizinhas. A que ninguém publica só conta se for pequena.
        protege = vista.oculta[no] & ~vista.nunca[no] if no in vista.oculta else np.zeros(valor.size, dtype=bool)
        expostas[no] = exata & (protege | (valor < vista.k))
    return s.total_pequenas_reveladas(), expostas


def _candidatas(versao: tuple, arestas: list, escondida: dict[str, np.ndarray], k: int) -> list[tuple[str, int]]:
    """As células que alguns pontos viáveis não bastam para dar como seguras: um ponto com ela em k ou mais, ou dois
    pontos com dois inteiros entre eles, mostram que ela não está revelada. É o descarte de deducao_lp, só que diz quais
    células sobram. As sobras não estão reveladas por isso: quem decide é o motor."""
    programa = deducao_lp.Programa([versao], arestas, [])
    onde = [(nome, c) for nome, m in escondida.items() for c in np.flatnonzero(m)]
    indice = np.concatenate([programa.termo(0, nome, np.flatnonzero(m))[0] for nome, m in escondida.items()])
    menor, maior, viva = np.full(indice.size, np.inf), np.full(indice.size, -np.inf), np.ones(indice.size, dtype=bool)
    sorteio, sinais = np.random.default_rng(20261223), np.ones(indice.size)
    for amostra in range(AMOSTRAS):
        # Todas para cima; depois, em pares, uma direção sorteada e a oposta.
        if amostra:
            sinais = -sinais if amostra % 2 == 0 else sorteio.choice([-1.0, 1.0], size=indice.size)
        objetivo = np.bincount(indice[viva], weights=sinais[viva], minlength=programa.livres)
        ponto, _ = programa.resolver(objetivo, maximizar=True, teto=True)
        if ponto is None:
            continue
        menor, maior = np.minimum(menor, ponto[indice]), np.maximum(maior, ponto[indice])
        viva &= (maior < k - deducao_lp.EPS) & (np.floor(maior + deducao_lp.EPS) <= np.ceil(menor - deducao_lp.EPS))
        if not viva.any():
            break
    return [onde[i] for i in np.flatnonzero(viva)]


def _por_programacao_linear(vista: Vista) -> tuple[int, int, dict[No, np.ndarray]]:
    """(reveladas, inconclusivas, células expostas por nó). ImportError quando falta o scipy.

    O motor diz quantas células de cada nó estão reveladas, não quais, e desiste do que passa de LIMITE_INTEIRO células
    por chamada. Quando algo sobra, as candidatas voltam a ele em partes que cabem no limite, e a parte que revela é
    dividida ao meio até a célula."""
    import scipy.optimize  # noqa: F401  # antes de tudo: sem ele, o motor não rodou, e isso nunca é zero

    lo, hi, escondida = ({_nome(no): v for no, v in lados.items()} for lados in _limites(vista))
    arestas = [(_nome(a), _nome(b), i) for a, b, i in vista.cubo.arestas]

    def atacar(mascaras: dict[str, np.ndarray]) -> tuple[int, int]:
        r = deducao_lp.atacar([(lo, hi)], arestas, [], [mascaras], vista.k, [])
        return sum(r["reveladas"][0].values()), r["detalhe"]["inconclusivas"]

    expostas = {_nome(no): np.zeros(vista.cubo.valor[no].size, dtype=bool) for no in vista.cubo.nos}
    reveladas = inconclusivas = 0
    primeira = atacar(escondida) if any(m.any() for m in escondida.values()) else (0, 0)
    if any(primeira):
        candidatas, limite = _candidatas((lo, hi), arestas, escondida, vista.k), deducao_lp.LIMITE_INTEIRO
        partes = [candidatas[i:i + limite] for i in range(0, len(candidatas), limite)]
        while partes:
            parte = partes.pop()
            mascaras = {}
            for nome, c in parte:
                mascaras.setdefault(nome, np.zeros(lo[nome].size, dtype=bool))[c] = True
            achadas, em_aberto = atacar(mascaras)
            if len(parte) > 1 and (achadas or em_aberto):
                partes += [parte[:len(parte) // 2], parte[len(parte) // 2:]]
            elif achadas or em_aberto:
                expostas[parte[0][0]][parte[0][1]] = True
                reveladas, inconclusivas = reveladas + achadas, inconclusivas + em_aberto
    # O que a primeira chamada declarou revelado vale, ainda que a célula não tenha sido localizada depois.
    return max(reveladas, primeira[0]), inconclusivas, {no: expostas[_nome(no)] for no in vista.cubo.nos}


def suprimir_ate_passar(vista: Vista, max_rodadas: int, exigir_lp: bool, rotulo: str) -> dict:
    """Supressão, os dois motores e reforço, até os dois darem zero. Se não chegam a zero, ErroDeDeducao.

    A programação linear só roda quando os intervalos já deram zero: o que eles revelam, ela também revela. Sem o
    scipy e sem `exigir_lp`, o resultado sai sem ela, com `passou` falso."""
    forcadas = {no: np.zeros(vista.cubo.valor[no].size, dtype=bool) for no in vista.conhecidos}
    rodadas, inconclusivas = [], 0
    while True:
        vista.oculta = _suprimir(vista, forcadas)
        por_intervalos, expostas = _por_intervalos(vista)
        ocultas = sum(int((vista.oculta[t] & ~vista.nunca[t]).sum()) for t in vista.tabelas)
        rodada = {"ocultas": ocultas, "intervalos": por_intervalos, "programacao_linear": None}
        rodadas.append(rodada)
        linear = None
        if por_intervalos == 0:
            try:
                linear, inconclusivas, expostas = _por_programacao_linear(vista)
            except ImportError as erro:
                if exigir_lp:
                    raise ErroDeDeducao(f"{rotulo}: o motor por programação linear não pôde rodar: {erro}") from None
                break
            rodada["programacao_linear"] = linear + inconclusivas
            if linear + inconclusivas == 0:
                break
        if len(rodadas) > max_rodadas or not _reforcar(vista, expostas, forcadas):
            raise ErroDeDeducao(f"{rotulo}: o teste de dedução não chegou a zero em {len(rodadas) - 1} rodada(s) de reforço. "
                                f"Reveladas: intervalos {por_intervalos}, programacao_linear "
                                f"{'não rodou' if linear is None else linear}, com {inconclusivas} inconclusiva(s)")
    margens = sum(int((vista.oculta[no] & ~vista.nunca[no]).sum()) for no in vista.margens)
    return {"passou": linear is not None, "motores": {
                "intervalos": {"rodou": True, "reveladas": 0},
                "programacao_linear": {"rodou": False} if linear is None else {"rodou": True, "reveladas": 0, "inconclusivas": 0}},
            "rodadas": rodadas, "margens_que_nao_podem_ser_publicadas": margens}


# ---------------------------------------------------------------------------------------------------------------
# Um ano


@dataclass
class Ano:
    tabelas: dict[str, pa.Table]
    situacao: dict
    vistas: dict[str, Vista]


def _medir(valor: np.ndarray, oculta: np.ndarray) -> dict:
    """Quanto da métrica ficou oculto, sobre as células positivas. Sem o motivo, nem somado."""
    positivas, total = int((valor > 0).sum()), int(valor.sum())
    return {"celulas_positivas": positivas, "celulas_ocultas": int(oculta.sum()),
            "pct_celulas_ocultas": round(100 * int(oculta.sum()) / positivas, 2) if positivas else 0.0,
            "pct_valor_oculto": round(100 * int(valor[oculta].sum()) / total, 3) if total else 0.0}


def _reprovadas(tabelas: dict, criterio: dict) -> dict[str, str]:
    """Por tabela que passa do critério de publicação, o motivo. A filha sai com a mãe."""
    fora = {}
    for tid, tabela in tabelas.items():
        partes = []
        for nome, m in tabela["metricas"].items():
            for pct, limite, o_que in ((m["pct_valor_oculto"], criterio["valor_oculto_pct_max"], "do total oculto"),
                                       (m["pct_celulas_ocultas"], criterio["celulas_ocultas_pct_max"], "das células ocultas")):
                if pct > limite:
                    partes.append(f"{nome}: {str(pct).replace('.', ',')}% {o_que} (limite: {limite}%)")
        if partes:
            fora[tid] = "; ".join(partes)
    if REDE in fora:
        fora.setdefault(REDE_ETAPA, f"depende de {REDE}, que não passou no critério")
    return fora


def _coluna(valor: np.ndarray, oculta: np.ndarray | None = None) -> pa.Array:
    return pa.array(valor, pa.int32(), mask=oculta)


def construir_ano(censo: Censo, regras: dict, exigir_lp: bool = True, aplicar_criterio: bool = True, no_ar=None) -> Ano:
    """As duas tabelas de um ano, suprimidas e testadas, e a situação dele. Só sai daqui o que passou.

    Com `no_ar` (educacao_versoes.AnoNoAr), a versão já publicada do ano, a supressão e o teste valem para quem tem as duas."""
    regra, redes = regras["supressao"], censo.redes
    k, rodadas = regra["k"], regra["reforco_max_rodadas"]
    vista_mat, linha_mat, posicoes = vista_das_matriculas(redes, k)
    vista_doc, linha_doc = vista_dos_docentes(redes, k)
    vistas, relacao, conjunto = {"matriculas": vista_mat, "docentes": vista_doc}, censo.relacao, {}
    if no_ar is None:
        deduzir = {nome: suprimir_ate_passar(v, rodadas, exigir_lp, f"{censo.ano}, {nome}") for nome, v in vistas.items()}
    else:
        from . import educacao_versoes as versoes
        deduzir = {}
        for nome, v in vistas.items():
            deduzir[nome], conjunto[nome] = versoes.suprimir_ate_passar(versoes.alinhar(nome, redes, v, no_ar, k), no_ar, rodadas,
                                                                        exigir_lp, f"{censo.ano}, {nome}")
        relacao = versoes.relacao_publicavel(relacao, vista_mat)
    n, categorias = len(redes), len(ETAPAS) + 1
    oculta = {"matriculas": np.zeros(n, dtype=bool), "docentes": np.zeros(n, dtype=bool)}
    oculta["matriculas"][linha_mat] = vista_mat.oculta[MUN_REDE]
    oculta["docentes"][linha_doc] = vista_doc.oculta[MUN_REDE]
    por_etapa = np.zeros(n * categorias, dtype=bool)
    por_etapa[posicoes] = vista_mat.oculta[MUN_REDE_ETAPA]
    # A última categoria é FORA, que não sai em tabela nenhuma.
    por_etapa = por_etapa.reshape(n, categorias)[:, :-1].ravel()
    valor_etapa = redes[ETAPAS].to_numpy(np.int64).ravel()

    def chaves(repetir: int) -> dict[str, pa.Array]:
        return {"ano": pa.array(np.full(n * repetir, censo.ano), pa.int16()),
                **{c: pa.array(np.repeat(redes[c].to_numpy(object), repetir), pa.string()) for c in ("codigo", "uf", "rede")}}

    tabelas = {
        REDE: pa.table(chaves(1) | {m: _coluna(redes[m].to_numpy(np.int64), oculta.get(m)) for m in METRICAS[REDE]}),
        REDE_ETAPA: pa.table(chaves(len(ETAPAS)) | {"etapa": pa.array(ETAPAS * n, pa.string()), "matriculas": _coluna(valor_etapa, por_etapa)})}
    resumo = {REDE: {"linhas": n, "metricas": {m: _medir(redes[m].to_numpy(np.int64), oculta[m]) for m in ("matriculas", "docentes")}},
              REDE_ETAPA: {"linhas": n * len(ETAPAS), "metricas": {"matriculas": _medir(valor_etapa, por_etapa)}}}
    fora = _reprovadas(resumo, regra["criterio_publicacao"]) if aplicar_criterio else {}
    situacao = {"publicavel": all(d["passou"] for d in deduzir.values()), "municipios": censo.contrato["municipios"],
                "relacao_etapas_total": relacao, "escolas_sem_docente_informado": censo.sem_docente,
                "tabelas": resumo, "nao_publicados": fora, "deducao": deduzir}
    if no_ar is not None:
        situacao["versoes"] = versoes.registro("recalculado", "refeito e testado junto com a versão no ar", conjunto)
    return Ano({t: tabela for t, tabela in tabelas.items() if t not in fora}, situacao, vistas)


# ---------------------------------------------------------------------------------------------------------------
# Partições


def _do_cache(cache: Path, item: dict, indice: dict) -> tuple[Path, dict]:
    """O arquivo do cache, conferido com o índice que a coleta gravou, e a fonte dele para o resumo."""
    caminho, registro = cache / item["nome"], indice.get(item["nome"])
    if registro is None or not caminho.is_file():
        raise ErroDeContrato(f"{item['nome']}: não está no cache {cache}. Rode antes python -m pipeline.inep coletar")
    if inep._sha256(caminho) != registro.get("sha256"):
        raise ErroDeContrato(f"{item['nome']}: não confere com o SHA-256 do índice do cache. Rode a coleta de novo")
    return caminho, {"base": item["base"], **{c: item[c] for c in ("ano", "etapa", "edicao") if c in item},
                     "url": f"https://{inep_cliente.HOST}/{item['caminho']}", "bytes": registro["bytes"],
                     "last_modified": registro["last_modified"], "sha256": registro["sha256"]}


def _gravar_parquet(tabela: pa.Table, pasta: Path, nome: str) -> dict:
    """Sem compressão, como em site.py: o host comprime em gzip, e o leitor do navegador dispensa descompressor."""
    destino = pasta / nome
    destino.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(tabela, destino, compression="NONE")
    return {"linhas": tabela.num_rows, "bytes": destino.stat().st_size, "sha256": inep._sha256(destino)}


def _tabela_do_ideb(linhas: list[tuple]) -> pa.Table:
    tipos = {"codigo": pa.string(), "uf": pa.string(), "etapa": pa.string(), "rede": pa.string(), "ano": pa.int16(), "ideb": pa.float64()}
    colunas = zip(*sorted(linhas, key=lambda l: l[:-1]))
    return pa.table({nome: pa.array(coluna, tipo) for (nome, tipo), coluna in zip(tipos.items(), colunas)})


def ler_municipios(caminho: Path) -> dict[str, str]:
    """Código e UF de cada município da DTB, da coleta do IBGE (ibge.json)."""
    try:
        municipios = {m["codigo"]: m["uf"] for m in json.loads(Path(caminho).read_text(encoding="utf-8"))["municipios"]}
    except (OSError, ValueError, KeyError, TypeError) as erro:
        raise ErroDeContrato(f"{caminho}: não é a lista de municípios da DTB ({type(erro).__name__}: {erro})") from None
    if not municipios:
        raise ErroDeContrato(f"{caminho}: lista de municípios vazia")
    return municipios


def _conferir_saida(saida: Path) -> None:
    if saida.exists() and (not saida.is_dir() or (any(saida.iterdir()) and not (saida / RESUMO).is_file())):
        raise ErroDeSaida(f"{saida} já existe e não é uma versão destas tabelas (falta {RESUMO}): escolha outra pasta")


def _ano_com_versao_no_ar(versao, plano, censo, regras: dict, exigir_lp: bool, ano: int) -> tuple[Ano | None, dict]:
    """(o ano construído, ou None se ficam os arquivos da versão no ar; a situação dele). `censo` lê o arquivo do INEP."""
    from . import educacao_versoes as versoes
    if plano.situacao == "novo":
        feito = construir_ano(censo(), regras, exigir_lp)
        return feito, feito.situacao | {"versoes": versoes.registro("novo", plano.motivo)}
    antes = versao.anos[ano]
    if plano.situacao == "reaproveitado":
        versoes.conferir_ano(antes, regras["supressao"]["k"])
        return None, antes.situacao | {"versoes": versoes.registro("reaproveitado", plano.motivo)}
    lido, motivo = censo(), plano.motivo
    if plano.situacao == "verificar":
        feito = construir_ano(lido, regras, exigir_lp)
        if feito.tabelas.keys() == antes.tabelas.keys() and all(t.equals(antes.tabelas[n]) for n, t in feito.tabelas.items()):
            versoes.conferir_ano(antes, regras["supressao"]["k"])
            return None, antes.situacao | {"versoes": versoes.registro("identico", f"{motivo}. Refeito, saiu igual")}
        motivo += ". Refeito, saiu diferente"
    feito = construir_ano(lido, regras, exigir_lp, no_ar=antes)
    return feito, feito.situacao | {"versoes": feito.situacao["versoes"] | {"motivo": motivo}}


def construir(cache: Path, municipios: dict[str, str], saida: Path, regras: dict | None = None, exigir_lp: bool = False,
              registrar=lambda texto: None, no_ar: Path | None = None) -> dict:
    """Todas as tabelas, numa pasta nova que só toma o lugar da anterior quando tudo passou. Devolve o resumo.

    O resumo não tem data nem tempo de execução: a mesma entrada dá os mesmos bytes. `no_ar` é a pasta da versão já
    publicada, uma saída desta função: cada ano dela é mantido ou passa pelo ataque conjunto (educacao_versoes)."""
    regras, regras_inep, saida = regras or carregar_regras(), inep.carregar_regras(), Path(saida).resolve()
    _conferir_saida(saida)
    versao = calculo = None
    if no_ar is not None:
        from . import educacao_versoes as versoes
        # Lida inteira antes de tudo: a pasta dela pode ser a própria saída.
        versao, calculo = versoes.ler_no_ar(no_ar, regras, regras_inep), versoes.calculo(regras, regras_inep)
    bases, indice = regras_inep["bases"], inep._ler_indice(Path(cache))
    novo, antigo = saida.with_name(f".{saida.name}.novo"), saida.with_name(f".{saida.name}.antigo")
    for pasta in (novo, antigo):
        if pasta.exists():
            shutil.rmtree(pasta)
    fontes, anos, arquivos, marcas, linhas_ideb = {}, {}, {}, {}, []
    try:
        for item in inep.esperados(regras_inep):
            caminho, fontes[item["nome"]] = _do_cache(Path(cache), item, indice)
            if item["base"] == "inep_ideb":
                linhas, marcas[item["etapa"]] = ler_ideb(caminho, item["etapa"], bases["inep_ideb"], municipios, regras)
                linhas_ideb += linhas
                registrar(f"Ideb, {item['etapa']}: {len(linhas)} linhas")
                continue
            numero, ler = item["ano"], partial(ler_censo, caminho, item["ano"], bases["inep_censo_escolar"], municipios, regras)
            if versao is None:
                ano = construir_ano(ler(), regras, exigir_lp)
                situacao = ano.situacao
            else:
                plano = versoes.planejar(versao, numero, fontes[item["nome"]]["sha256"], calculo)
                ano, situacao = _ano_com_versao_no_ar(versao, plano, ler, regras, exigir_lp, numero)
            anos[str(numero)] = situacao
            if ano is None:
                for tid in versao.anos[numero].tabelas:
                    nome = f"ano={numero}/{tid}.parquet"
                    arquivos[nome], dados = versao.arquivos[nome]
                    (novo / nome).parent.mkdir(parents=True, exist_ok=True)
                    (novo / nome).write_bytes(dados)
                registrar(f"{numero}: igual à versão no ar ({situacao['versoes']['situacao']})")
                continue
            for tid, tabela in ano.tabelas.items():
                nome = f"ano={numero}/{tid}.parquet"
                arquivos[nome] = _gravar_parquet(tabela, novo, nome)
            registrar(_linha_do_ano(numero, situacao))
        arquivos["ideb.parquet"] = _gravar_parquet(_tabela_do_ideb(linhas_ideb), novo, "ideb.parquet")
        sup = regras["supressao"]
        resumo = {
            "publicavel": all(a["publicavel"] for a in anos.values()),
            "supressao": {
                "k": sup["k"], "criterio_publicacao": sup["criterio_publicacao"], "motores": sup["motores"],
                "regra": f"Matrículas e docentes de 1 a {sup['k'] - 1} saem nulos, e outras células saem nulas junto, para que "
                         "nenhuma conta com o que ficou visível devolva os primeiros. Zero sai como zero.",
                "margens_supostas_conhecidas": {m: [_nome(no) for no in nos] for m, nos in MARGENS.items()}},
            "tabelas": regras["tabelas"], "anos": anos, "ideb": {"marcas": marcas}, "fontes": fontes, "arquivos": arquivos}
        if versao is not None:
            resumo["versoes"] = {"calculo": calculo, "no_ar": {"educacao_json_sha256": versao.sha256}}
        inep._gravar(novo / RESUMO, resumo)
        if saida.exists():
            saida.rename(antigo)
        try:
            novo.rename(saida)
        except OSError:
            if antigo.exists():
                antigo.rename(saida)
            raise
    finally:
        for pasta in (novo, antigo):
            if pasta.exists():
                shutil.rmtree(pasta)
    return resumo


def _linha_do_ano(ano: int, situacao: dict) -> str:
    partes = [f"{tid}.{nome}: {m['celulas_ocultas']} de {m['celulas_positivas']} células ocultas ({m['pct_celulas_ocultas']}%), "
              f"{m['pct_valor_oculto']}% do total" for tid, t in situacao["tabelas"].items() for nome, m in t["metricas"].items()]
    rodadas = ", ".join(f"{len(d['rodadas']) - 1} em {nome}" for nome, d in situacao["deducao"].items())
    return f"{ano}: " + "; ".join(partes) + f". Rodadas de reforço: {rodadas}"


# ---------------------------------------------------------------------------------------------------------------
# Linha de comando


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.educacao")
    sub = parser.add_subparsers(dest="comando", required=True)
    p = sub.add_parser("construir")
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument("--municipios", type=Path, required=True)
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--exigir-programacao-linear", action="store_true",
                   help="parar se o scipy não estiver instalado; com EXIGIR_SIH=1, já é assim")
    p.add_argument("--no-ar", type=Path, metavar="PASTA",
                   help="a versão já publicada, de `pipeline.educacao_no_ar consultar` ou uma saída deste comando: nenhuma "
                        "diferença de 1 a k-1 pode sair das duas juntas. Se a consulta não achou versão, é a primeira publicação")
    args = parser.parse_args(argv)
    exigir_lp = args.exigir_programacao_linear or os.environ.get("EXIGIR_SIH") == "1"
    try:
        no_ar = None
        if args.no_ar is not None:
            from . import educacao_versoes as versoes
            try:
                no_ar = educacao_no_ar.pasta_no_ar(args.no_ar)
            except educacao_no_ar.ErroNoAr as erro:
                raise versoes.ErroDeVersoes(str(erro)) from None
            if no_ar is None:
                print("Sem versão no ar da educação: primeira publicação")
        resumo = construir(args.cache, ler_municipios(args.municipios), args.saida, exigir_lp=exigir_lp, registrar=print, no_ar=no_ar)
    except (ErroDeContrato, ErroDeRegras, inep.ErroDeRegras, ErroDeDeducao, ErroDeSaida) as e:
        print(f"::error title=Educação, {type(e).__name__}::{e}")
        return 1
    for ano, situacao in resumo["anos"].items():
        for tid, motivo in situacao["nao_publicados"].items():
            print(f"::warning title=Educação::{tid} de {ano} não sai: {motivo}")
    if not resumo["publicavel"]:
        print("::warning title=Educação::A programação linear não rodou (falta o scipy): as tabelas não podem ser publicadas")
    print(f"{len(resumo['arquivos'])} arquivos, {sum(a['bytes'] for a in resumo['arquivos'].values())} bytes, em {args.saida}")
    return 0


if __name__ == "__main__":
    # educacao_versoes importa este módulo pelo nome. Por aqui, os erros que ele levanta são os mesmos que main espera.
    from pipeline.educacao import main as principal
    sys.exit(principal())
