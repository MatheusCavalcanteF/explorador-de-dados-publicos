"""Finanças dos municípios (Siconfi, Declaração das Contas Anuais): receita, despesa por natureza e despesa por função. Coleta, contrato, os
arquivos agregados e a Release mensal de onde o site os lê.

A coleta leva mais de três horas, e por isso roda uma vez por mês, em coletar-siconfi.yml, que deixa o resultado na Release siconfi-atual. O
Publicar de toda semana só baixa e confere a Release, e só quando o catálogo manda publicar (publicacao.site).

    python -m pipeline.siconfi coletar --municipios build/coleta/ibge.json --saida build/siconfi [--anos 2025] [--cache PASTA]
        Uma consulta por município e ano à API do Tesouro Nacional, no ritmo que ela pede: uma por segundo, ou cerca de 95 minutos por ano.
        Confere tudo e grava três Parquets por ano, licenca.txt e siconfi.json. Se algo não passa, nada é gravado. Sem --anos, são todos os
        do catálogo. Com --cache, o que já foi baixado não é pedido de novo, e uma coleta interrompida continua de onde parou: apague a pasta
        para ter as retificações mais novas.

    python -m pipeline.siconfi alcance --saida build/medicao/alcance.json
        Se a API responde a esta máquina, com três pedidos. Nunca termina com erro.

    python -m pipeline.siconfi conferir --pasta build/siconfi
        Se a pasta tem exatamente os oito arquivos, e se a página de município os aceita como o catálogo está hoje. Não usa rede.

    python -m pipeline.siconfi publicar-release --pasta build/siconfi
        Confere de novo e troca a Release siconfi-atual pela pasta, de uma vez só (release.trocar). Precisa de GH_TOKEN com escrita.

    python -m pipeline.siconfi baixar --saida build/siconfi [--isolar build/coleta]
        Baixa a Release siconfi-atual e confere tudo antes de gravar: os oito arquivos, sem sobra nem falta, tamanho, SHA-256, esquema, somas,
        licença e o catálogo de hoje. Com --isolar (o Publicar), o que não passa vai para build/coleta/reprovadas.json, e o comando termina
        sem erro: é base isolada (isoladas.py). Regra errada no catálogo continua parando.

    python -m pipeline.siconfi publicacao
        publicar=true ou publicar=false, por publicacao.site do catálogo. A saída vai para $GITHUB_OUTPUT, e por isso os erros saem em stderr.

As regras estão em catalogo/siconfi.yaml e saíram da medição da fonte real (docs/medicoes/scripts/medir_siconfi.py). Só usa o que está em
requirements.txt.

**Sem dupla contagem.** A origem mistura, na mesma lista, totais, subtotais, detalhes e três estágios da mesma despesa. Só entram as contas
de `partes`, que não se sobrepõem. As outras servem para conferir, no centavo, em cada município e em cada coluna da origem:
- receita total = correntes + capital + intraorçamentária, e cada categoria = a soma das origens dela;
- receita sem intraorçamentária = a soma das partes do catálogo, então conta nova na origem não some;
- despesa total = correntes + capital = a soma dos grupos = a soma das modalidades;
- cada função = a soma das subfunções dela, e a soma das funções = a despesa sem intraorçamentária;
- a despesa total por natureza = a despesa total por função, nos três estágios.

**Contrato.** Também reprova: resposta em mais de uma página, de outro ente, ano ou UF; anexo, coluna ou função que o catálogo não conhece;
conta repetida; valor que não é número finito ou tem fração de centavo; e ano com menos municípios que a cobertura mínima.

**Ausência não é zero.** Resposta vazia só vale como falta de declaração depois que o extrato de entregas confirma. O município fica na tabela
com as colunas nulas e o motivo em `situacao`. Valor negativo é da origem e sai como veio, contado em siconfi.json.

**Uma versão por município.** A API só tem a declaração mais recente. Receita e despesa vêm da mesma resposta, então uma retificação no meio da
coleta não mistura duas versões do mesmo município.
"""
from __future__ import annotations

import argparse
import collections
import gzip
import io
import json
import math
import os
import re
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from . import isoladas, projeto, rede, release
from .contrato import ErroDeContrato, sha256_valores
from .inep import _Problemas
from .pib import _gravar_json, ler_municipios

CATALOGO = Path(__file__).resolve().parent.parent / "catalogo" / "siconfi.yaml"
API = "https://apidatalake.tesouro.gov.br/ords/siconfi/tt"
BASE, ONDE = "stn_siconfi_dca", "Siconfi"
PASTA, RESUMO, LICENCA, INDICE = "dados/siconfi", "siconfi.json", "licenca.txt", "indice.jsonl"
TABELAS = ("receitas", "despesas", "funcoes")
COM_DADO, SEM_DECLARACAO, SEM_ANEXO, SEM_PREFEITURA, ANTES_DE_EXISTIR = (
    "com_dado", "sem_declaracao", "declaracao_sem_o_anexo", "sem_prefeitura", "antes_de_existir")
ENTREGUE_SEM_DADO = "entregue_e_ausente_na_api"
TAG = "siconfi-atual"
# Quem lê a Release bem na hora da troca acha a tag vazia ou arquivos da outra versão. Uma segunda leitura, do começo, resolve.
LEITURAS, ESPERA_ENTRE_LEITURAS_S = 2, 20
SITUACOES = {
    COM_DADO: "declaração com os valores desta tabela",
    SEM_DECLARACAO: "a API não tem a declaração, e o extrato de entregas também não",
    ENTREGUE_SEM_DADO: "o extrato diz que a declaração foi entregue, e a API não tem os valores",
    SEM_ANEXO: "há declaração, sem o anexo desta tabela",
    SEM_PREFEITURA: "está na lista de municípios do IBGE, e não presta contas como município",
    ANTES_DE_EXISTIR: "o município ainda não tinha contas próprias"}
CAMPOS = {"exercicio", "instituicao", "cod_ibge", "uf", "anexo", "rotulo", "coluna", "cod_conta", "conta", "valor", "populacao"}
CONTA_DE_RECEITA = re.compile(r"R([OI])([1278])\.(\d)\.(\d)\.(\d)\.(\d\d)\.(\d)\.(\d)")
CONTA_DE_DESPESA = re.compile(r"D([OI])([34])\.(\d)\.(\d\d)\.(\d\d)\.(\d\d)\.(\d\d)")
FUNCAO, SUBFUNCAO, DEMAIS = re.compile(r"(\d\d) - (.+)"), re.compile(r"(\d\d)\.(\d{3}) - .+"), re.compile(r"FU(\d\d) - Demais Subfunções")
SEM_INTRA, INTRA = "Despesas Exceto Intraorçamentárias", "Despesas Intraorçamentárias"


class ErroDeRegras(ValueError):
    """catalogo/siconfi.yaml contradiz as próprias regras."""


# ---------------------------------------------------------------------------------------------------------------
# Regras


def publicar_no_site(regras: dict) -> bool:
    return regras["publicacao"]["site"]


def pasta_no_site(regras: dict) -> str:
    return regras["superficie"]["pasta"]


def nomes_dos_arquivos(regras: dict) -> list[str]:
    """siconfi.json, o aviso da licença e os Parquets: tudo o que a coleta grava, e só isso vai para a Release e para o site."""
    return [RESUMO, LICENCA, *(t["arquivo"].format(ano=ano) for ano in regras["anos"] for t in regras["tabelas"].values())]


def isolada(regras: dict) -> dict[str, dict]:
    """O Siconfi como base isolada (isoladas.bases), ou nada, enquanto o catálogo não mandar publicar."""
    if not publicar_no_site(regras):
        return {}
    pasta = pasta_no_site(regras)
    arquivos = [f"{pasta}/{nome}" for nome in nomes_dos_arquivos(regras)]

    def conferir(copia: Path) -> str | None:
        """O que impede a página de ser desenhada com a versão que está no site: em geral, o catálogo que mudou desde ela."""
        from . import site_siconfi
        try:
            site_siconfi.carregar(copia / pasta)
        except site_siconfi.ErroSiconfi as erro:
            return str(erro)
        return None

    def coletado_em(saida: Path) -> str:
        """A coleta é mensal: a data dela não é a da execução que publica."""
        return json.loads((saida / pasta / RESUMO).read_text(encoding="utf-8"))["coletado_em"]

    # Só os nomes da lista viram caminho no disco: o que o manifesto trouxer além deles não é pedido nem gravado.
    return {BASE: {"rotulo": "Finanças públicas", "arquivos": arquivos, "reconhecer": arquivos.__contains__, "conferir": conferir, "coletado_em": coletado_em}}


def _codigo(valor) -> bool:
    return isinstance(valor, str) and re.fullmatch(r"[0-9]{7}", valor) is not None


def _sobrepostas(contas: list[str]) -> list[str]:
    """As contas que estão dentro de outra da lista, ou repetidas: 1.7.1 está dentro de 1.7."""
    return sorted({a for i, a in enumerate(contas) for j, b in enumerate(contas) if i != j and (a == b or a.startswith(b + "."))})


def validar(regras: dict) -> None:
    def exigir(condicao, mensagem: str) -> None:
        if not condicao:
            raise ErroDeRegras(f"catalogo/siconfi.yaml: {mensagem}")

    exigir(isinstance(regras, dict) and regras.get("versao") == 1, "versão 1")
    publicacao, superficie = regras.get("publicacao"), regras.get("superficie")
    exigir(isinstance(publicacao, dict) and set(publicacao) == {"site"} and type(publicacao["site"]) is bool, "publicacao só aceita site, como true ou false")
    exigir(isinstance(superficie, dict) and set(superficie) == {"pasta", "maximo_bytes_por_arquivo"} and superficie["pasta"] == PASTA
           and type(superficie["maximo_bytes_por_arquivo"]) is int, f"superficie só aceita pasta, que é {PASTA} por causa da licença, e maximo_bytes_por_arquivo")

    base = regras.get("base") or {}
    exigir(all(base.get(c) for c in ("nome", "orgao")) and base.get("id") == BASE, f"base precisa de nome, orgao e do id {BASE}")
    licenca = base.get("licenca") or {}
    exigir(licenca.get("id") == "ODbL-1.0" and licenca.get("compartilha_igual") is True, "base.licenca é a ODbL-1.0, com compartilha_igual: true")
    exigir(all(str(licenca.get(c) or "").startswith("https://") for c in ("url", "declarada_em")) and licenca.get("nome")
           and "Tesouro Nacional" in str(licenca.get("atribuicao")), "base.licenca precisa de nome, url, declarada_em e da atribuicao ao Tesouro Nacional")
    supressao = base.get("supressao") or {}
    exigir(supressao.get("aplica") is False and str(supressao.get("motivo") or "").strip(), "base.supressao: aplica é false, com o motivo")

    coleta = regras.get("coleta") or {}
    exigir(coleta.get("api") == API, f"coleta.api é {API}")
    exigir(type(coleta.get("intervalo_segundos")) in (int, float) and coleta["intervalo_segundos"] >= 1,
           "coleta.intervalo_segundos é de 1 para cima: é o limite que a API declara")
    exigir(all(type(coleta.get(c)) is int and coleta[c] >= 1 for c in ("conexoes", "tentativas")), "coleta.conexoes e coleta.tentativas")
    exigir(set(coleta.get("anexos") or {}) == set(TABELAS) and coleta.get("entregavel"), "coleta.anexos e coleta.entregavel")
    anos = regras.get("anos")
    exigir(isinstance(anos, list) and anos and all(type(a) is int for a in anos) and anos == sorted(set(anos)), "anos: lista em ordem, sem repetir")
    # Entre aspas: sem elas, o YAML lê o código como número.
    for nome in ("entes", "sem_prefeitura", "municipios_novos"):
        exigir(isinstance(regras.get(nome), dict) and all(map(_codigo, regras[nome])), f"{nome}: códigos de 7 dígitos entre aspas")
    exigir(type(regras.get("cobertura_minima_pct")) in (int, float) and 0 < regras["cobertura_minima_pct"] <= 100, "cobertura_minima_pct")
    exigir(list(regras.get("estagios") or {}) == ["empenhada", "liquidada", "paga"], "estagios: empenhada, liquidada e paga")

    tabelas = regras.get("tabelas") or {}
    exigir(set(tabelas) == set(TABELAS), f"tabelas são {', '.join(TABELAS)}")
    formatos = {"receitas": r"[12]\.\d(\.\d)?", "despesas": r"[34]\.\d", "funcoes": r"\d\d"}
    for nome, t in tabelas.items():
        exigir(t.get("rotulo") and t.get("arquivo") == f"{nome}_{{ano}}.parquet", f"{nome}: rotulo e arquivo, que é {nome}_{{ano}}.parquet")
        exigir(all(len(t.get(c) or {}) == 1 for c in ("total", "intra")), f"{nome}: um total e uma intra")
        partes = t.get("partes") or {}
        exigir(partes and all(p.get("rotulo") and p.get("contas") and all(re.fullmatch(formatos[nome], str(c)) for c in p["contas"]) for p in partes.values()),
               f"{nome}.partes: rotulo e contas, no formato da origem")
        if repetidas := _sobrepostas([c for p in partes.values() for c in p["contas"]]):
            raise ErroDeRegras(f"catalogo/siconfi.yaml: {nome}.partes contam duas vezes {repetidas}")
        colunas = colunas_de(nome, regras)
        exigir(len(set(colunas)) == len(colunas) and all(re.fullmatch(r"[a-z_]+", c) for c in colunas), f"{nome}: nomes de coluna repetidos ou fora do padrão")
    receitas = tabelas["receitas"]
    exigir(len(receitas.get("bruta") or {}) == 1 and receitas.get("coluna_bruta") and receitas.get("deducoes")
           and all(d.get("rotulo") and d.get("coluna") for d in receitas["deducoes"].values()), "receitas: bruta, coluna_bruta e deducoes")
    exigir(isinstance(regras.get("ressalvas"), list) and regras["ressalvas"], "ressalvas")


def carregar_regras(caminho: Path | None = None) -> dict:
    caminho = Path(caminho or CATALOGO)
    try:
        regras = yaml.safe_load(caminho.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as erro:
        raise ErroDeRegras(f"{caminho}: não foi possível ler as regras ({erro})") from None
    validar(regras)
    return regras


def _nome(uma: dict) -> str:
    """O nome da única coluna de `total`, `intra` ou `bruta`."""
    return next(iter(uma))


def colunas_de(tabela: str, regras: dict) -> list[str]:
    """As colunas de valor de uma tabela, na ordem do arquivo. A unidade está no fim do nome."""
    t = regras["tabelas"][tabela]
    if tabela == "receitas":
        nomes = [_nome(t["total"]), *t["partes"], _nome(t["bruta"]), *t["deducoes"], _nome(t["intra"])]
    else:
        nomes = [f"{n}_{estagio}" for n in (_nome(t["total"]), *t["partes"], _nome(t["intra"])) for estagio in regras["estagios"]]
    return [f"{n}_reais" for n in nomes]


# ---------------------------------------------------------------------------------------------------------------
# Origem


class Ritmo:
    """No máximo um pedido iniciado a cada `intervalo` segundos, somando todas as conexões."""

    def __init__(self, intervalo: float, relogio=time.monotonic, dormir=time.sleep):
        self.intervalo, self.relogio, self.dormir = intervalo, relogio, dormir
        self.trava, self.proximo = threading.Lock(), -math.inf

    def __call__(self) -> None:
        with self.trava:
            espera = self.proximo - self.relogio()
            if espera > 0:
                self.dormir(espera)
            self.proximo = self.relogio() + self.intervalo


def _agora() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Api:
    """As consultas ao Siconfi, no ritmo do catálogo. Com `cache`, cada resposta fica em PASTA/dca_{ano}/{código}.json.gz, e cada tentativa
    vira uma linha de indice.jsonl: hora, tamanho, SHA-256 e segundos, ou o erro. Cópia que não bate com o índice é pedida de novo."""

    def __init__(self, regras: dict, cache: Path | None = None, pedir=rede.pedir, dormir=time.sleep, relogio=time.monotonic):
        self.coleta, self.entes, self.pedir, self.dormir = regras["coleta"], regras["entes"], pedir, dormir
        self.ritmo, self.trava, self.cache, self.guardados, self.pedidos = Ritmo(self.coleta["intervalo_segundos"], relogio, dormir), threading.Lock(), cache, {}, 0
        if cache is not None:
            cache.mkdir(parents=True, exist_ok=True)
            self.guardados = _ler_indice(cache / INDICE)

    def endereco(self, tipo: str, ano: int, codigo: str) -> str:
        consulta = {"dca": f"dca?an_exercicio={ano}", "extrato": f"extrato_entregas?an_referencia={ano}"}[tipo]
        return f"{self.coleta['api']}/{consulta}&id_ente={self.entes.get(codigo, codigo)}"

    def _registrar(self, linha: dict) -> None:
        with self.trava:
            self.pedidos += 1
            if self.cache is not None:
                with (self.cache / INDICE).open("a", encoding="utf-8", newline="\n") as arquivo:
                    arquivo.write(json.dumps(linha, ensure_ascii=False) + "\n")

    def itens(self, tipo: str, ano: int, codigo: str) -> tuple[list[dict], dict]:
        """(itens, {quando, bytes}) de uma consulta. A resposta precisa vir inteira numa página só."""
        url, arquivo = self.endereco(tipo, ano, codigo), None
        if self.cache is not None:
            arquivo = self.cache / f"{tipo}_{ano}" / f"{codigo}.json.gz"
            if (guardado := self.guardados.get((tipo, ano, codigo))) and (corpo := _descomprimir(arquivo)) and rede.sha256(corpo) == guardado["sha256"]:
                return _ler_resposta(corpo, url), {"quando": guardado["quando"], "bytes": len(corpo)}
        falhas = []
        for tentativa in range(1, self.coleta["tentativas"] + 1):
            self.ritmo()
            quando, inicio = _agora(), time.monotonic()
            linha = {"tipo": tipo, "ano": ano, "codigo": codigo, "tentativa": tentativa, "quando": quando}
            itens = None
            try:
                # Uma tentativa por vez: a repetição passa pelo ritmo, como qualquer pedido.
                resposta = self.pedir(url, tentativas=1)
                if resposta.status == 200:
                    itens = _ler_resposta(resposta.corpo, url)
                    linha |= {"status": 200, "bytes": len(resposta.corpo), "itens": len(itens), "sha256": rede.sha256(resposta.corpo)}
                else:
                    linha |= {"status": resposta.status, "erro": f"HTTP {resposta.status}"}
            except rede.ErroDeRede as erro:
                linha |= {"status": 0, "erro": str(erro)[:200]}
            self._registrar(linha | {"segundos": round(time.monotonic() - inicio, 3)})
            if itens is not None:
                if arquivo is not None:
                    arquivo.parent.mkdir(exist_ok=True)
                    parcial = arquivo.with_suffix(".part")
                    parcial.write_bytes(gzip.compress(resposta.corpo, 6, mtime=0))
                    parcial.replace(arquivo)
                return itens, {"quando": quando, "bytes": linha["bytes"]}
            # 429 é a API pedindo menos; os outros 4xx não mudam com repetição.
            if 400 <= linha["status"] < 500 and linha["status"] not in (408, 429):
                raise ErroDeContrato(f"{ONDE}: HTTP {linha['status']} em {url}")
            falhas.append(linha["erro"])
            if tentativa < self.coleta["tentativas"]:
                self.dormir(10 * tentativa)
        raise rede.ErroDeRede(f"{url} não respondeu após {len(falhas)} tentativas ({falhas[-1]})")


def _descomprimir(arquivo: Path) -> bytes | None:
    try:
        return gzip.decompress(arquivo.read_bytes())
    except (OSError, EOFError, ValueError):
        return None


def _ler_indice(caminho: Path) -> dict[tuple, dict]:
    """O último pedido certo de cada consulta. Linha cortada no meio, de uma coleta interrompida, é ignorada."""
    saida = {}
    try:
        linhas = caminho.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return {}
    for linha in linhas:
        try:
            item = json.loads(linha)
            if item["status"] == 200:
                saida[item["tipo"], item["ano"], item["codigo"]] = {"quando": item["quando"], "sha256": item["sha256"]}
        except (ValueError, KeyError, TypeError):
            continue
    return saida


def _ler_resposta(corpo: bytes, url: str) -> list[dict]:
    try:
        resposta = json.loads(corpo)
        itens, mais, quantos = resposta["items"], resposta["hasMore"], resposta["count"]
    except (ValueError, KeyError, TypeError) as erro:
        raise ErroDeContrato(f"{ONDE}: resposta fora do formato em {url} ({type(erro).__name__}: {erro})") from None
    if mais is not False or not isinstance(itens, list) or quantos != len(itens):
        raise ErroDeContrato(f"{ONDE}: resposta em mais de uma página, ou com contagem errada, em {url} ({quantos} itens). As páginas podem ser de "
                             "versões diferentes da mesma declaração.")
    return itens


# ---------------------------------------------------------------------------------------------------------------
# Contrato de uma declaração


def _centavos(valor) -> int | None:
    """Reais em centavos inteiros, para somar e comparar sem erro de ponto flutuante. None se não é um valor em reais e centavos."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not math.isfinite(valor):
        return None
    centavos = round(valor * 100)
    # A folga é a do próprio ponto flutuante, que em bilhões já passa de um milionésimo.
    return centavos if abs(valor * 100 - centavos) <= max(1e-6, abs(valor) * 1e-12) else None


def separar(itens: list[dict], ano: int, codigo: str, uf: str, regras: dict, problemas: _Problemas) -> dict[str, dict[str, dict[str, int]]]:
    """{tabela: {coluna da origem: {conta: centavos}}} dos três anexos. Os outros anexos são ignorados."""
    de_anexo = {anexo: tabela for tabela, anexo in regras["coleta"]["anexos"].items()}
    receitas, estagios = regras["tabelas"]["receitas"], set(regras["estagios"].values())
    colunas = {"receitas": {receitas["coluna_bruta"], *(d["coluna"] for d in receitas["deducoes"].values())}, "despesas": estagios, "funcoes": estagios}
    ente, onde, saida = int(regras["entes"].get(codigo, codigo)), f"{codigo} em {ano}", {}
    for item in itens:
        if not isinstance(item, dict) or set(item) != CAMPOS:
            problemas("item com campos diferentes dos esperados", onde)
            continue
        if (item["cod_ibge"], item["exercicio"]) != (ente, ano):
            problemas("declaração de outro ente ou de outro ano", f"{onde}: {item['cod_ibge']!r}, {item['exercicio']!r}")
            continue
        if item["uf"] != uf:
            problemas("UF diferente da DTB", f"{onde}: {item['uf']!r}")
        anexo = str(item["anexo"])
        if (tabela := de_anexo.get(anexo)) is None:
            # O detalhe das outras partes da declaração não interessa, mas o prefixo mudou em 2014 e pode mudar de novo.
            if not anexo.startswith("DCA-Anexo I-"):
                problemas("anexo fora do padrão da DCA", f"{onde}: {anexo[:40]!r}")
            continue
        coluna = item["coluna"]
        if coluna not in colunas[tabela]:
            if tabela == "receitas" or not str(coluna).startswith("Inscrição de Restos a Pagar "):
                problemas(f"coluna desconhecida em {tabela}", f"{onde}: {str(coluna)[:60]!r}")
            continue
        conta = item["conta"] if tabela == "funcoes" else item["cod_conta"]
        if tabela == "funcoes" and item["cod_conta"] != "TotalDespesas":
            problemas("cod_conta do Anexo I-E que não é TotalDespesas", f"{onde}: {str(item['cod_conta'])[:40]!r}")
        if (centavos := _centavos(item["valor"])) is None:
            problemas("valor que não é número em reais e centavos", f"{onde}, {str(conta)[:40]}: {str(item['valor'])[:20]!r}")
            continue
        contas = saida.setdefault(tabela, {}).setdefault(coluna, {})
        if conta in contas:
            problemas(f"conta repetida em {tabela}", f"{onde}: {str(conta)[:40]}")
            continue
        contas[conta] = centavos
    return saida


def _comparar(nome: str, total: int, soma: int, onde: str, problemas: _Problemas) -> None:
    if total != soma:
        problemas(nome, f"{onde}: {total / 100:.2f} contra {soma / 100:.2f}")


def ler_receitas(contas: dict[str, int], partes: dict[str, list[str]], onde: str, problemas: _Problemas) -> dict[str, int]:
    """{parte, "total" (sem intra) e "intra": centavos} de uma coluna do Anexo I-C, depois das conferências."""
    totais, niveis = {}, {}
    for conta, valor in contas.items():
        if conta in ("TotalReceitas", "ReceitasExcetoIntraOrcamentarias", "ReceitasIntraOrcamentarias"):
            totais[conta] = valor
        elif not (achado := CONTA_DE_RECEITA.fullmatch(conta)) or (achado[1] == "I") != (achado[2] in "78"):
            problemas("conta de receita fora do padrão", f"{onde}: {str(conta)[:40]}")
        elif set(achado.group(5, 6, 7, 8)) <= {"0", "00"}:
            # Só os três primeiros níveis: categoria (1), origem (1.7) e espécie (1.7.1).
            niveis[".".join(achado.group(2, 3, 4)).removesuffix(".0").removesuffix(".0")] = valor
    um = {c: v for c, v in niveis.items() if len(c) == 1}
    for acima in sorted({c[0] for c in niveis}):
        _comparar("categoria de receita diferente da soma das origens", um.get(acima, 0), sum(v for c, v in niveis.items() if len(c) == 3 and c[0] == acima), onde, problemas)
    sem_intra, intra = sum(v for c, v in um.items() if c in "12"), sum(v for c, v in um.items() if c in "78")
    _comparar("receita total diferente das partes com e sem intraorçamentária", totais.get("TotalReceitas", 0), sem_intra + intra, onde, problemas)
    _comparar("receita sem intraorçamentária diferente de correntes mais capital", totais.get("ReceitasExcetoIntraOrcamentarias", 0), sem_intra, onde, problemas)
    _comparar("receita intraorçamentária diferente das contas 7 e 8", totais.get("ReceitasIntraOrcamentarias", 0), intra, onde, problemas)
    saida = {nome: sum(niveis.get(c, 0) for c in lista) for nome, lista in partes.items()}
    # Origem que o catálogo não tem apareceria aqui: a soma das partes não daria o total.
    _comparar("receita sem intraorçamentária diferente da soma das partes do catálogo", sem_intra, sum(saida.values()), onde, problemas)
    return saida | {"total": sem_intra, "intra": intra}


def ler_despesas(contas: dict[str, int], partes: dict[str, list[str]], onde: str, problemas: _Problemas) -> dict[str, int]:
    """{parte (sem intra), "total" e "intra": centavos} de um estágio do Anexo I-D."""
    categorias, grupos, modalidades, intra = {}, {}, collections.Counter(), 0
    for conta, valor in contas.items():
        if conta == "TotalDespesas":
            continue
        if not (achado := CONTA_DE_DESPESA.fullmatch(conta)):
            problemas("conta de despesa fora do padrão", f"{onde}: {str(conta)[:40]}")
            continue
        tipo, categoria, grupo, modalidade, *resto = achado.groups()
        if set(resto) != {"00"}:
            continue
        if modalidade != "00":
            if tipo == "I":
                intra += valor
            else:
                modalidades[f"{categoria}.{grupo}"] += valor
            modalidades[f"{categoria}.{grupo}", "todas"] += valor
        elif grupo != "0":
            grupos[f"{categoria}.{grupo}"] = valor
        else:
            categorias[categoria] = valor
    total = contas.get("TotalDespesas", 0)
    _comparar("despesa total diferente de correntes mais capital", total, sum(categorias.values()), onde, problemas)
    for categoria in sorted({*categorias, *(g[0] for g in grupos)}):
        _comparar("categoria de despesa diferente da soma dos grupos", categorias.get(categoria, 0), sum(v for g, v in grupos.items() if g[0] == categoria), onde, problemas)
    for grupo in sorted({*grupos, *(c[0] for c in modalidades if isinstance(c, tuple))}):
        _comparar("grupo de despesa diferente da soma das modalidades", grupos.get(grupo, 0), modalidades[grupo, "todas"], onde, problemas)
    saida = {nome: sum(modalidades[c] for c in lista) for nome, lista in partes.items()}
    _comparar("despesa total diferente da soma das partes do catálogo", total, sum(saida.values()) + intra, onde, problemas)
    return saida | {"total": total, "intra": intra}


def ler_funcoes(contas: dict[str, int], partes: dict[str, dict], onde: str, problemas: _Problemas) -> dict[str, int]:
    """{função, "total" e "intra": centavos} de um estágio do Anexo I-E."""
    nomes = {p["contas"][0]: p["rotulo"] for p in partes.values()}
    funcoes, subfuncoes = {}, collections.Counter()
    for conta, valor in contas.items():
        if conta in (SEM_INTRA, INTRA):
            continue
        if achado := FUNCAO.fullmatch(conta):
            if nomes.get(achado[1]) != achado[2]:
                problemas("função que o catálogo não tem", f"{onde}: {conta[:40]!r}")
            funcoes[achado[1]] = valor
        elif achado := SUBFUNCAO.fullmatch(conta) or DEMAIS.fullmatch(conta):
            subfuncoes[achado[1]] += valor
        else:
            problemas("conta de função fora do padrão", f"{onde}: {str(conta)[:40]!r}")
    for funcao in sorted({*funcoes, *subfuncoes}):
        _comparar("função diferente da soma das subfunções", funcoes.get(funcao, 0), subfuncoes[funcao], onde, problemas)
    sem_intra, intra = contas.get(SEM_INTRA, 0), contas.get(INTRA, 0)
    _comparar("despesa sem intraorçamentária diferente da soma das funções", sem_intra, sum(funcoes.values()), onde, problemas)
    return {nome: funcoes.get(p["contas"][0], 0) for nome, p in partes.items()} | {"total": sem_intra + intra, "intra": intra}


def ler_declaracao(itens: list[dict], ano: int, codigo: str, uf: str, regras: dict, problemas: _Problemas) -> dict[str, dict[str, int]]:
    """{tabela: {coluna do arquivo: centavos}}, só das tabelas cujo anexo veio na declaração."""
    anexos, tabelas, saida = separar(itens, ano, codigo, uf, regras, problemas), regras["tabelas"], {}
    if "receitas" in anexos:
        t, onde = tabelas["receitas"], f"{codigo} em {ano}"
        partes = {n: p["contas"] for n, p in t["partes"].items()}
        ler = lambda coluna: ler_receitas(anexos["receitas"].get(coluna, {}), partes, f"{onde}, {coluna}", problemas)
        bruta, deducoes = ler(t["coluna_bruta"]), {n: ler(d["coluna"]) for n, d in t["deducoes"].items()}
        liquida = {c: bruta[c] - sum(d[c] for d in deducoes.values()) for c in bruta}
        saida["receitas"] = {f"{n}_reais": v for n, v in ({_nome(t["total"]): liquida["total"]} | {n: liquida[n] for n in partes}
                             | {_nome(t["bruta"]): bruta["total"]} | {n: d["total"] for n, d in deducoes.items()} | {_nome(t["intra"]): liquida["intra"]}).items()}
    totais = {}
    for tabela, ler in (("despesas", lambda c, o: ler_despesas(c, {n: p["contas"] for n, p in tabelas["despesas"]["partes"].items()}, o, problemas)),
                        ("funcoes", lambda c, o: ler_funcoes(c, tabelas["funcoes"]["partes"], o, problemas))):
        if tabela not in anexos:
            continue
        t, saida[tabela] = tabelas[tabela], {}
        for estagio, coluna in regras["estagios"].items():
            lido = ler(anexos[tabela].get(coluna, {}), f"{codigo} em {ano}, {tabela}, {estagio}")
            totais[tabela, estagio] = lido["total"]
            saida[tabela] |= {f"{n}_{estagio}_reais": v for n, v in
                              ({_nome(t["total"]): lido["total"]} | {n: lido[n] for n in t["partes"]} | {_nome(t["intra"]): lido["intra"]}).items()}
    if "despesas" in anexos and "funcoes" in anexos:
        for estagio in regras["estagios"]:
            _comparar("despesa total por natureza diferente da despesa total por função", totais["despesas", estagio], totais["funcoes", estagio],
                      f"{codigo} em {ano}, {estagio}", problemas)
    return saida


# ---------------------------------------------------------------------------------------------------------------
# Um ano


def coletar_ano(ano: int, municipios: dict[str, str], regras: dict, api: Api, registrar) -> tuple[dict, dict]:
    """({tabela: {município: valores}}, resumo do ano)."""
    onde, codigos = f"{ONDE} de {ano}", sorted(municipios)
    fixas = {c: SEM_PREFEITURA for c in regras["sem_prefeitura"]} | {c: ANTES_DE_EXISTIR for c, desde in regras["municipios_novos"].items() if ano < desde}
    if faltam := sorted({*regras["sem_prefeitura"], *regras["municipios_novos"], *regras["entes"]} - set(municipios)):
        raise ErroDeContrato(f"{onde}: o catálogo cita município que não está na DTB: {faltam}")
    pedidos, inicio, problemas = [c for c in codigos if c not in fixas], time.monotonic(), _Problemas()
    valores, situacao = {t: {} for t in TABELAS}, {t: dict(fixas) for t in TABELAS}
    quandos, bytes_lidos, ausentes = [], 0, []

    def um(codigo: str):
        """O pedido e a leitura, na conexão que baixou: o JSON inteiro, de até 1 MB, é descartado ali mesmo."""
        itens, fonte = api.itens("dca", ano, codigo)
        meus = _Problemas()
        return fonte, bool(itens), ler_declaracao(itens, ano, codigo, municipios[codigo], regras, meus), meus

    executor = ThreadPoolExecutor(regras["coleta"]["conexoes"])
    try:
        for i, (codigo, (fonte, veio, lida, meus)) in enumerate(zip(pedidos, executor.map(um, pedidos)), 1):
            quandos.append(fonte["quando"])
            bytes_lidos += fonte["bytes"]
            for tipo, n in meus.contagem.items():
                problemas.contagem[tipo] += n
                problemas.exemplos[tipo] = (problemas.exemplos[tipo] + meus.exemplos[tipo])[:3]
            if not veio:
                ausentes.append(codigo)
            for tabela in TABELAS:
                if tabela in lida:
                    valores[tabela][codigo] = lida[tabela]
                situacao[tabela][codigo] = COM_DADO if tabela in lida else SEM_ANEXO
            if i % 500 == 0 or i == len(pedidos):
                registrar(f"{ano}: {i} de {len(pedidos)} municípios, em {time.monotonic() - inicio:.0f} s")
        problemas.levantar(onde)
        # A API responde igual, com zero item, a município sem declaração e a código que não existe. Quem confirma é o extrato.
        for codigo, (itens, _) in zip(ausentes, executor.map(lambda c: api.itens("extrato", ano, c), ausentes)):
            entregue = any(i.get("entregavel") == regras["coleta"]["entregavel"] for i in itens)
            for tabela in TABELAS:
                situacao[tabela][codigo] = ENTREGUE_SEM_DADO if entregue else SEM_DECLARACAO
    finally:
        # Na primeira falha, os pedidos que ainda não começaram são descartados.
        executor.shutdown(wait=True, cancel_futures=True)
    for tabela in TABELAS:
        pct = 100 * len(valores[tabela]) / len(pedidos)
        if pct < regras["cobertura_minima_pct"]:
            raise ErroDeContrato(f"{onde}: só {len(valores[tabela])} de {len(pedidos)} municípios têm {tabela} ({pct:.1f}%), e o mínimo é {regras['cobertura_minima_pct']}%")
    return valores, resumir(ano, valores, situacao, pedidos, regras) | {
        "coletado_de": min(quandos), "coletado_ate": max(quandos), "bytes_lidos": bytes_lidos, "situacao_por_municipio": situacao}


def resumir(ano: int, valores: dict, situacao: dict, pedidos: list[str], regras: dict) -> dict:
    """Cobertura, somas do Brasil, valores negativos e estágios fora de ordem. O que chama a atenção é contado, e não corrigido."""
    tabelas = {}
    for tabela in TABELAS:
        linhas, colunas = valores[tabela], colunas_de(tabela, regras)
        tabelas[tabela] = {
            "municipios_com_dado": len(linhas), "pct_dos_que_tem_prefeitura": round(100 * len(linhas) / len(pedidos), 2),
            "situacoes": dict(sorted(collections.Counter(situacao[tabela].values()).items())),
            "sem_dado": {s: sorted(c for c, v in situacao[tabela].items() if v == s) for s in sorted(set(situacao[tabela].values()) - {COM_DADO})},
            "negativos": {c: n for c in colunas if (n := sum(l[c] < 0 for l in linhas.values()))},
            "brasil": {c: sum(l[c] for l in linhas.values()) / 100 for c in colunas},
            # Muda quando qualquer valor de qualquer município muda, e não quando a API muda a formatação.
            "sha256_valores": sha256_valores({c: list(linhas[c].values()) for c in sorted(linhas)})}
    total, receita = (_nome(regras["tabelas"][t]["total"]) for t in ("despesas", "receitas"))
    ler = lambda l, estagio: l[f"{total}_{estagio}_reais"]
    despesas = valores["despesas"]
    # Nenhuma prefeitura tem receita zero: quando dá isso, ela lançou como dedução a receita inteira, ou mais. Zero não aparece em `negativos`.
    return {
        "tabelas": tabelas,
        "receita_total_zero_ou_negativa": sorted(c for c, l in valores["receitas"].items() if l[f"{receita}_reais"] <= 0),
        "estagios_fora_de_ordem": {
            "liquidada_maior_que_empenhada": sorted(c for c, l in despesas.items() if ler(l, "liquidada") > ler(l, "empenhada")),
            "paga_maior_que_liquidada": sorted(c for c, l in despesas.items() if ler(l, "paga") > ler(l, "liquidada"))}}


# ---------------------------------------------------------------------------------------------------------------
# Arquivos


def tabela_final(tabela: str, ano: int, valores: dict[str, dict[str, int]], situacao: dict[str, str], codigos: list[str], regras: dict) -> pa.Table:
    """Uma linha por município da DTB, na ordem do código. Sem dado, as colunas de valor são nulas."""
    colunas = {"codigo": pa.array(codigos, pa.string()), "ano": pa.array([ano] * len(codigos), pa.int16()),
               "situacao": pa.array([situacao[c] for c in codigos], pa.string())}
    for coluna in colunas_de(tabela, regras):
        colunas[coluna] = pa.array([valores[c][coluna] / 100 if c in valores else None for c in codigos], pa.float64())
    licenca = regras["base"]["licenca"]
    return pa.table(colunas).replace_schema_metadata({"licenca": licenca["id"], "licenca_url": licenca["url"], "atribuicao": licenca["atribuicao"]})


def _parquet(tabela: pa.Table) -> bytes:
    """Sem compressão, como os outros arquivos do site: o host comprime em gzip, e o leitor do navegador dispensa descompressor. O dicionário
    entra só onde poupa: colunas quase todas em zero, como a função Relações Exteriores."""
    repetidas = [n for n in tabela.column_names if n != "codigo" and len(tabela[n].unique()) * 2 < tabela.num_rows]
    corpo = io.BytesIO()
    pq.write_table(tabela, corpo, compression="NONE", use_dictionary=repetidas)
    return corpo.getvalue()


def texto_da_licenca(regras: dict) -> str:
    base = regras["base"]
    licenca = base["licenca"]
    return (f"{base['nome']}\n\n{licenca['atribuicao']}\n\nOs arquivos desta pasta são uma base derivada, com totais por município calculados a partir da original.\n"
            f"Eles também estão sob a {licenca['nome']}: você pode copiar, adaptar e distribuir, desde que\nmantenha esta atribuição e distribua a base adaptada pela mesma licença.\n\n"
            f"Texto da licença: {licenca['url']}\nOnde a origem declara a licença: {licenca['declarada_em']}\n")


def gravar(tabelas: dict[str, pa.Table], resumo: dict, saida: Path, regras: dict) -> dict:
    """Os Parquets, licenca.txt e, por último, siconfi.json com o SHA-256 de cada um: sem ele, a pasta não vale. A pasta só muda depois que
    todos os arquivos cabem no limite. Devolve o resumo."""
    limite, brutos, arquivos = regras["superficie"]["maximo_bytes_por_arquivo"], {}, {}
    for nome, dados in tabelas.items():
        brutos[nome] = bruto = _parquet(dados)
        if len(bruto) > limite:
            raise ErroDeContrato(f"{ONDE}: {nome} tem {len(bruto)} bytes, e o limite para o que o celular baixa inteiro é {limite}")
        arquivos[nome] = {"linhas": dados.num_rows, "bytes": len(bruto), "sha256": rede.sha256(bruto)}
    brutos[LICENCA] = texto_da_licenca(regras).encode("utf-8")
    saida.mkdir(parents=True, exist_ok=True)
    (saida / RESUMO).unlink(missing_ok=True)
    for nome, bruto in brutos.items():
        (saida / nome).write_bytes(bruto)
    resumo = resumo | {"arquivos": arquivos}
    _gravar_json(saida / RESUMO, resumo)
    return resumo


def coletar(municipios: dict[str, str], saida: Path, anos: list[int] | None = None, cache: Path | None = None, regras: dict | None = None,
            pedir=rede.pedir, registrar=lambda texto: None, **relogio) -> dict:
    regras = regras or carregar_regras()
    anos = sorted(set(anos or regras["anos"]))
    if fora := [a for a in anos if a not in regras["anos"]]:
        raise ErroDeRegras(f"{fora} não está em anos de catalogo/siconfi.yaml: um ano só entra depois de medido com docs/medicoes/scripts/medir_siconfi.py")
    api, codigos, tabelas, resumos = Api(regras, Path(cache) if cache else None, pedir, **relogio), sorted(municipios), {}, {}
    for ano in anos:
        valores, resumo = coletar_ano(ano, municipios, regras, api, registrar)
        situacao = resumo.pop("situacao_por_municipio")
        for nome, t in regras["tabelas"].items():
            tabelas[t["arquivo"].format(ano=ano)] = tabela_final(nome, ano, valores[nome], situacao[nome], codigos, regras)
        resumos[str(ano)] = resumo
    base, coleta = regras["base"], regras["coleta"]
    rotulos = lambda t: ({_nome(t[c]): t[c][_nome(t[c])] for c in ("total", "bruta", "intra") if c in t}
                         | {n: p["rotulo"] for n, p in {**t["partes"], **t.get("deducoes", {})}.items()})
    resumo = {
        "coletado_em": max(r["coletado_ate"] for r in resumos.values()), "catalogo": "catalogo/siconfi.yaml", "publicacao": regras["publicacao"],
        "base": {c: base[c] for c in ("id", "nome", "orgao", "licenca")}, "supressao": base["supressao"],
        "fonte": {"api": coleta["api"], "consulta": "dca?an_exercicio={ano}&id_ente={codigo}", "anexos": coleta["anexos"], "pedidos_nesta_execucao": api.pedidos},
        "unidade": "R$ correntes", "estagios": regras["estagios"], "situacoes": SITUACOES,
        "tabelas": {n: {"rotulo": t["rotulo"], "chave": ["codigo", "ano"], "colunas": rotulos(t)} for n, t in regras["tabelas"].items()},
        "ressalvas": regras["ressalvas"], "anos": resumos}
    return gravar(tabelas, resumo, Path(saida), regras)


# ---------------------------------------------------------------------------------------------------------------
# Release mensal


def _aceita(pasta: Path):
    """Os dados da pasta, se a página de município os aceita. O que ela recusa é erro de contrato, que o Publicar isola."""
    from . import site_siconfi
    try:
        return site_siconfi.carregar(pasta)
    except site_siconfi.ErroSiconfi as erro:
        raise ErroDeContrato(str(erro)) from None


def conferir(pasta: Path, regras: dict | None = None) -> dict[str, bytes]:
    """{nome: conteúdo} dos arquivos de uma coleta que pode ir para a Release: exatamente os do catálogo, e a página os aceita."""
    pasta, nomes = Path(pasta), nomes_dos_arquivos(regras or carregar_regras())
    achados = {p.relative_to(pasta).as_posix() for p in pasta.rglob("*") if p.is_file()}
    if achados != set(nomes):
        raise ErroDeContrato(f"{ONDE}: os arquivos de {pasta} não são os {len(nomes)} do catálogo: faltam {sorted(set(nomes) - achados)}, sobram {sorted(achados - set(nomes))}")
    _aceita(pasta)
    return {nome: (pasta / nome).read_bytes() for nome in nomes}


def notas_da_release(resumo: dict, execucao: str | None = None) -> str:
    """A nota da Release: o que é, quando foi coletado, quantos municípios têm dado e a licença, com a atribuição que ela pede."""
    from . import site_siconfi
    base, licenca = resumo["base"], resumo["base"]["licenca"]
    numero = lambda n: f"{n:,}".replace(",", ".")
    linhas = []
    for ano, item in resumo["anos"].items():
        com = {t: numero(item["tabelas"][t]["municipios_com_dado"]) for t in TABELAS}
        de, ate = site_siconfi.dia(item["coletado_de"]), site_siconfi.dia(item["coletado_ate"])
        linhas.append(f"- Contas de {ano}: {com['receitas']} municípios com receita, {com['despesas']} com despesa por natureza e {com['funcoes']} com despesa por função. "
                      + (f"Coletadas em {ate}." if de == ate else f"Coletadas de {de} a {ate}."))
    return "\n".join([
        f"{base['nome']}: receita e despesa que cada prefeitura declarou ao Tesouro Nacional, uma linha por município.", "", *linhas, "",
        f"**Licença:** [{licenca['nome']}]({licenca['url']}) (`{licenca['id']}`). {licenca['atribuicao']} Quem adaptar a base e distribuir precisa usar a mesma licença. O aviso está em `{LICENCA}`.", "",
        f"Esta Release é trocada inteira a cada coleta mensal. `{RESUMO}` tem o SHA-256 de cada Parquet, os municípios sem dado, com o motivo, e as ressalvas."
        + (f" Coleta feita em {projeto.REPOSITORIO}/actions/runs/{execucao}." if execucao else "")]) + "\n"


def publicar_release(pasta: Path, token: str | None = None, pedir=None, **opcoes) -> dict:
    """Troca a Release siconfi-atual pela coleta de `pasta`. Nada é pedido ao GitHub antes de a pasta inteira passar na conferência."""
    regras = carregar_regras()
    arquivos = conferir(pasta, regras)
    if not (token := token or os.environ.get("GH_TOKEN")):
        raise release.ErroDeRelease("Para trocar a Release, GH_TOKEN precisa ter um token com escrita no repositório")
    notas = notas_da_release(json.loads(arquivos[RESUMO]), os.environ.get("GITHUB_RUN_ID"))
    return release.trocar(TAG, "Finanças dos municípios (Siconfi): coleta mais recente", notas, arquivos, token, pedir or rede.pedir, **opcoes)


def baixar(saida: Path, regras: dict | None = None, pedir=None, token: str | None = None, dormir=time.sleep) -> dict:
    """A Release siconfi-atual em `saida`, que não pode existir. Só é gravada depois de tudo conferido. Devolve o siconfi.json."""
    saida, nomes = Path(saida), nomes_dos_arquivos(regras or carregar_regras())
    for leitura in range(1, LEITURAS + 1):
        try:
            arquivos = release.baixar_todos(TAG, nomes, pedir or rede.pedir, token or os.environ.get("GH_TOKEN"))
            break
        except release.ErroDeRelease:
            if leitura == LEITURAS:
                raise
            dormir(ESPERA_ENTRE_LEITURAS_S)
    saida.parent.mkdir(parents=True, exist_ok=True)
    # Ao lado do destino: com a pasta pela metade ou recusada, o destino nem chega a existir.
    with tempfile.TemporaryDirectory(dir=saida.parent, prefix=f".{saida.name}-") as provisoria:
        pasta = Path(provisoria) / saida.name
        pasta.mkdir()
        for nome, corpo in arquivos.items():
            (pasta / nome).write_bytes(corpo)
        _aceita(pasta)
        pasta.rename(saida)
    return json.loads(arquivos[RESUMO])


# ---------------------------------------------------------------------------------------------------------------
# Alcance


def alcance(regras: dict, pedir=rede.pedir, dormir=time.sleep) -> dict:
    """Se a API responde, e em quanto tempo, com três declarações de tamanhos diferentes."""
    saida, segundos = {"url": f"{API}/dca", "pedidos": []}, []
    ritmo, ano = Ritmo(regras["coleta"]["intervalo_segundos"], dormir=dormir), regras["anos"][-1]
    for codigo in ("3550308", "3548500", "5101837"):
        ritmo()
        inicio, item = time.monotonic(), {"codigo": codigo, "ano": ano}
        try:
            resposta = pedir(f"{API}/dca?an_exercicio={ano}&id_ente={codigo}", tentativas=1)
            item |= {"status": resposta.status, "bytes": len(resposta.corpo)}
            if resposta.status == 200:
                item["itens"] = len(_ler_resposta(resposta.corpo, codigo))
        except (rede.ErroDeRede, ErroDeContrato) as erro:
            item["erro"] = str(erro)
        item["segundos"] = round(time.monotonic() - inicio, 2)
        saida["pedidos"].append(item)
        if item.get("itens"):
            segundos.append(item["segundos"])
    return saida | {"responderam": len(segundos)}


# ---------------------------------------------------------------------------------------------------------------
# Linha de comando


def _baixar(saida: Path, isolar: Path | None, regras: dict) -> int:
    if isolar is None:
        resumo = baixar(saida, regras)
    elif not isolada(regras):
        raise ErroDeRegras("--isolar só vale com publicacao: {site: true} em catalogo/siconfi.yaml: sem isso o Siconfi não vai ao site, e não há o que isolar")
    else:
        resumo, reprovacao = isoladas.tentar(lambda: baixar(saida, regras))
        isoladas.registrar(isolar, "leitura da Release", {BASE: reprovacao}, _agora(), juntar=True)
        if reprovacao:
            print(f"::warning title=Base reprovada: {BASE}::{reprovacao['motivo']} O Publicar segue sem ela; o passo seguinte tenta "
                  "manter a versão que está no site, e a execução termina vermelha.")
            return 0
    print(f"Release {TAG}: {len(resumo['arquivos']) + 2} arquivos conferidos, da coleta de {resumo['coletado_em']}, em {saida}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.siconfi")
    sub = parser.add_subparsers(dest="comando", required=True)
    p = sub.add_parser("coletar", help="uma consulta por município e ano, uma por segundo")
    p.add_argument("--municipios", type=Path, required=True, help="ibge.json de `python -m pipeline coletar`: a lista de municípios da DTB")
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--anos", type=int, nargs="+", help="só estes anos do catálogo")
    p.add_argument("--cache", type=Path, metavar="PASTA", help="guarda cada resposta e continua uma coleta interrompida; apague para ver retificações")
    p = sub.add_parser("alcance", help="se a API do Siconfi responde a esta máquina")
    p.add_argument("--saida", type=Path, required=True)
    p = sub.add_parser("conferir", help="se a pasta tem os oito arquivos e a página de município os aceita")
    p.add_argument("--pasta", type=Path, required=True)
    p = sub.add_parser("publicar-release", help=f"troca a Release {TAG} pela coleta da pasta")
    p.add_argument("--pasta", type=Path, required=True)
    p = sub.add_parser("baixar", help=f"baixa e confere a Release {TAG}")
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--isolar", type=Path, metavar="PASTA",
                   help="a pasta da coleta do IBGE: Release que não serve vai para reprovadas.json dela, e o comando termina sem erro")
    sub.add_parser("publicacao", help="publicar=true ou false, para $GITHUB_OUTPUT")
    args = parser.parse_args(argv)
    if args.comando == "baixar" and args.saida.exists():
        # Uma coleta local leva três horas: baixar por cima dela a apagaria.
        parser.error(f"{args.saida} já existe: escolha outra pasta ou apague esta")
    if args.comando == "publicacao":
        try:
            print(f"publicar={'true' if publicar_no_site(carregar_regras()) else 'false'}")
        except ErroDeRegras as erro:
            print(f"::error title={ONDE}, publicação::{erro}", file=sys.stderr)
            return 1
        return 0
    try:
        regras = carregar_regras()
        if args.comando == "alcance":
            achado = alcance(regras)
            args.saida.parent.mkdir(parents=True, exist_ok=True)
            _gravar_json(args.saida, achado)
            print(f"{achado['url']}: {achado['responderam']} de {len(achado['pedidos'])} declarações, em " + ", ".join(f"{i['segundos']} s" for i in achado["pedidos"]))
            return 0
        if args.comando == "conferir":
            print(f"{args.pasta}: {len(conferir(args.pasta, regras))} arquivos conferidos")
            return 0
        if args.comando == "publicar-release":
            feita = publicar_release(args.pasta)
            print(f"Release {TAG}: {feita.get('html_url')}")
            for aviso in feita["avisos"]:
                print(f"::warning title={ONDE}, sobra na lista de Releases::{aviso}")
            return 0
        if args.comando == "baixar":
            return _baixar(args.saida, args.isolar, regras)
        resumo = coletar(ler_municipios(args.municipios), args.saida, args.anos, args.cache, regras, registrar=lambda texto: print(texto, flush=True))
    except (ErroDeContrato, ErroDeRegras, rede.ErroDeRede) as erro:
        print(f"::error title={ONDE}, {type(erro).__name__}::{erro}")
        return 1
    for ano, item in resumo["anos"].items():
        t = item["tabelas"]
        print(f"{ano}: {t['receitas']['municipios_com_dado']} municípios com receita e {t['despesas']['municipios_com_dado']} com despesa; receita total de R$ "
              f"{t['receitas']['brasil']['receita_total_reais'] / 1e9:.1f} bilhões e despesa empenhada de R$ {t['despesas']['brasil']['despesa_total_empenhada_reais'] / 1e9:.1f} bilhões")
    for nome, arquivo in resumo["arquivos"].items():
        print(f"{nome}: {arquivo['linhas']} linhas, {arquivo['bytes']} bytes, em {args.saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
