"""Estimativas de População e Censo 2022 pelas planilhas oficiais em ftp.ibge.gov.br.

A API da SIDRA (apisidra.ibge.gov.br) passou a responder HTTP 403 via Cloudflare nos runners do
GitHub Actions em 20/12/2026 (Azure) e 23/12/2026 (AWS). As planilhas oficiais em .ods no servidor
direto do IBGE (ftp.ibge.gov.br) respondem HTTP 200 no runner e trazem os mesmos valores por município:
conferido em 23/12/2026 nos 12 anos de 2013 a 2026 (SHA-256 idêntico em 11 anos, e em 2024 a planilha
POP2024_20241230.ods já inclui Boa Esperança do Norte e ajusta os quatro municípios vizinhos de MT) e
no Censo 2022 (SHA-256 idêntico à partição fechada da Release).

A leitura do .ods usa só a biblioteca padrão (zipfile e xml.etree.ElementTree), como pipeline/dtb.py.
Qualquer mudança de nome, cabeçalho, soma ou valor fora do formato para o pipeline com ErroDeContrato.
"""
from __future__ import annotations

import functools
import io
import re
import xml.etree.ElementTree as ET
import zipfile

from . import dtb, rede
from .contrato import ErroDeContrato

RAIZ_ESTIMATIVAS = "https://ftp.ibge.gov.br/Estimativas_de_Populacao/"
PASTA_ESTIMATIVA = "Estimativas_{ano}/"
PASTA_CENSO_2022 = (
    "https://ftp.ibge.gov.br/Censos/Censo_Demografico_2022/"
    "Populacao_e_domicilios_Primeiros_resultados/Resultados_da_2a_apuracao_20231027/"
)
URL_CENSO_2022 = PASTA_CENSO_2022 + "CD2022_Populacao_Coletada_Imputada_e_Total_Municipio_e_UF_20231222.ods"
PASTAS_A_PROCURAR = 3
MAX_XML = 200_000_000
MAX_COLUNAS = 50

# Em estimativa_TCU_2015_20170614.ods, a folha "UF´s e GR" registra 204.450.649 no Brasil, enquanto
# a soma dos 5.570 municípios da folha "Municípios" é 204.450.049 (idêntica à tabela 6579 da SIDRA).
# Qualquer outro ano — ou qualquer diferença distinta em 2015 — reprova no contrato.
DIFERENCA_CONHECIDA_TOTAL_BRASIL = {2015: -600}

_TABELA = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
_TEXTO = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
_CELULAS = (f"{{{_TABELA}}}table-cell", f"{{{_TABELA}}}covered-table-cell")


class _Ilegivel(Exception):
    """A planilha .ods não pôde ser aberta ou analisada."""


def baixar(url: str, pedir, onde: str) -> rede.Resposta:
    resposta = pedir(url)
    if resposta.status != 200:
        raise ErroDeContrato(f"{onde}: HTTP {resposta.status} em {url}")
    esperado = None if resposta.cabecalho("Content-Encoding") else resposta.cabecalho("Content-Length")
    if esperado is not None and esperado != str(len(resposta.corpo)):
        raise ErroDeContrato(f"{onde}: {len(resposta.corpo)} bytes recebidos de {esperado} em {url}")
    return resposta


@functools.lru_cache(maxsize=16)
def _folhas_ods(ods: bytes) -> tuple[tuple[str, tuple[tuple[str, ...], ...]], ...]:
    try:
        with zipfile.ZipFile(io.BytesIO(ods)) as z:
            info = z.getinfo("content.xml")
            if info.file_size > MAX_XML:
                raise _Ilegivel(f"content.xml com {info.file_size} bytes, acima do limite")
            raiz = ET.fromstring(z.read(info))
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as e:
        raise _Ilegivel(f"não é uma planilha .ods legível ({type(e).__name__})") from None
    folhas = []
    for folha in raiz.findall(f".//{{{_TABELA}}}table"):
        nome = folha.get(f"{{{_TABELA}}}name", "")
        linhas = []
        for linha in folha.iter(f"{{{_TABELA}}}table-row"):
            celulas, vazias = [], 0
            for celula in linha:
                if celula.tag not in _CELULAS:
                    continue
                texto = "\n".join(dtb._texto(p) for p in celula.iter(f"{{{_TEXTO}}}p")).strip()
                repetir = int(celula.get(f"{{{_TABELA}}}number-columns-repeated", "1"))
                if not texto:
                    vazias += repetir
                    continue
                celulas.extend([""] * min(vazias, MAX_COLUNAS - len(celulas)))
                vazias = 0
                celulas.extend([texto] * min(repetir, MAX_COLUNAS - len(celulas)))
            if celulas:
                linhas.extend([tuple(celulas)] * min(int(linha.get(f"{{{_TABELA}}}number-rows-repeated", "1")), 2))
        folhas.append((nome, tuple(linhas)))
    if not folhas:
        raise _Ilegivel("planilha sem folha")
    return tuple(folhas)


def folhas_ods(ods: bytes, onde: str) -> list[tuple[str, list[list[str]]]]:
    """Todas as folhas da planilha .ods, como (nome, linhas não vazias)."""
    try:
        brutas = _folhas_ods(ods)
    except _Ilegivel as e:
        raise ErroDeContrato(f"{onde}: {e}") from None
    return [(nome, [list(linha) for linha in linhas]) for nome, linhas in brutas]


def anos_da_listagem(html: bytes, onde: str = "Estimativas de população") -> list[int]:
    """Anos disponíveis em ftp.ibge.gov.br/Estimativas_de_Populacao/ a partir das pastas Estimativas_AAAA/."""
    anos = sorted({
        int(achado.group(1))
        for link in dtb._links(html)
        if (achado := re.fullmatch(r"Estimativas_(\d{4})/", link))
    })
    if not anos:
        raise ErroDeContrato(f"{onde}: a listagem de {RAIZ_ESTIMATIVAS} não tem pastas Estimativas_AAAA/. A estrutura mudou.")
    return anos


def escolher_planilha(ano: int, arquivos: list[str], onde: str = "Estimativas de população") -> str | None:
    """Escolhe deterministicamente a planilha .ods mais recente de Estimativas_{ano}/.

    Entre arquivos com data AAAAMMDD no sufixo (POPAAAA_data, estimativa_TCU_AAAA_data, estimativa_AAAA_TCU_data
    ou estimativa_dou_AAAA_data), vale o de maior data. Sem nenhum datado, vale estimativa_dou_AAAA.ods.
    Empate na maior data ou arquivo .ods fora dos padrões conhecidos para a coleta com ErroDeContrato.
    """
    ods = sorted({a for a in arquivos if a.lower().endswith(".ods")})
    if not ods:
        return None
    padrao_datado = re.compile(
        rf"(?:POP{ano}|estimativa_{ano}_TCU|estimativa_TCU_{ano}|estimativa_dou_{ano})_(\d{{8}})\.ods",
        re.IGNORECASE,
    )
    padrao_dou = re.compile(rf"estimativa_dou_{ano}\.ods", re.IGNORECASE)
    datados: list[tuple[str, str]] = []
    dou: str | None = None
    for nome in ods:
        if achado := padrao_datado.fullmatch(nome):
            datados.append((achado.group(1), nome))
        elif padrao_dou.fullmatch(nome):
            dou = nome
        else:
            raise ErroDeContrato(f"{onde}: planilha {nome!r} fora do padrão esperado em Estimativas_{ano}/")
    if datados:
        maior = max(data for data, _ in datados)
        vencedores = [nome for data, nome in datados if data == maior]
        if len(vencedores) != 1:
            raise ErroDeContrato(f"{onde}: empate na data {maior} em Estimativas_{ano}/: {vencedores}")
        return vencedores[0]
    if dou is not None:
        return dou
    raise ErroDeContrato(f"{onde}: nenhuma planilha .ods reconhecida em Estimativas_{ano}/ entre {ods}")


def achar_planilha(ano: int, pedir, onde: str = "Estimativas de população") -> str:
    """URL completa da planilha .ods oficial mais recente do ano."""
    pasta = RAIZ_ESTIMATIVAS + PASTA_ESTIMATIVA.format(ano=ano)
    arquivos = dtb._links(baixar(pasta, pedir, f"{onde}, {ano}").corpo)
    nome = escolher_planilha(ano, arquivos, f"{onde}, {ano}")
    if nome is None:
        raise ErroDeContrato(f"{onde}, {ano}: nenhuma planilha .ods em {pasta}")
    return pasta + nome


def achar_mais_recente(pedir, onde: str = "Estimativas de população") -> tuple[str, str]:
    """(ano mais recente com planilha .ods, URL completa da planilha)."""
    anos = sorted(anos_da_listagem(baixar(RAIZ_ESTIMATIVAS, pedir, onde).corpo, onde), reverse=True)
    vazias = []
    for ano in anos[:PASTAS_A_PROCURAR]:
        pasta = RAIZ_ESTIMATIVAS + PASTA_ESTIMATIVA.format(ano=ano)
        arquivos = dtb._links(baixar(pasta, pedir, onde).corpo)
        nome = escolher_planilha(ano, arquivos, onde)
        if nome is not None:
            return str(ano), pasta + nome
        vazias.append(str(ano))
    raise ErroDeContrato(f"{onde}: nenhuma planilha .ods nas pastas mais recentes {vazias} de {RAIZ_ESTIMATIVAS}")


def _numero_populacao(texto: str, onde: str) -> int:
    """Inteiro positivo; aceita separador de milhar (ponto ou espaço) e nota de rodapé entre parênteses, como '1.234 (1)'."""
    sem_nota = re.sub(r"\(\d+\)", "", str(texto)).strip()
    limpo = re.sub(r"[.\s]", "", sem_nota)
    if not (limpo.isascii() and limpo.isdigit()) or int(limpo) <= 0:
        raise ErroDeContrato(f"{onde}: valor {texto!r} não é contagem positiva")
    return int(limpo)


def _total_brasil(linhas: list[list[str]], onde: str) -> int:
    for linha in linhas[:15]:
        nao_vazias = [c for c in linha if c]
        if len(nao_vazias) >= 2 and nao_vazias[0].strip().lower() == "brasil":
            return _numero_populacao(nao_vazias[-1], f"{onde}, total do Brasil")
    raise ErroDeContrato(f"{onde}: linha 'Brasil' não encontrada na folha de totais")


def _cabecalho_municipios(linhas: list[list[str]], coluna_valor: str, onde: str) -> tuple[int, dict[str, int]]:
    for i, linha in enumerate(linhas[:15]):
        maiusculas = [c.strip().upper() for c in linha]
        if "UF" in maiusculas and any("COD" in c and "UF" in c for c in maiusculas) and any("COD" in c and "MUNIC" in c for c in maiusculas):
            i_sigla = maiusculas.index("UF")
            i_uf = next(k for k, c in enumerate(maiusculas) if "COD" in c and "UF" in c)
            i_mun = next(k for k, c in enumerate(maiusculas) if "COD" in c and "MUNIC" in c)
            i_val = next((k for k, c in enumerate(maiusculas) if coluna_valor in c), None)
            if i_val is None:
                raise ErroDeContrato(f"{onde}: coluna com {coluna_valor!r} não encontrada no cabeçalho {linha}")
            return i, {"sigla": i_sigla, "uf": i_uf, "mun": i_mun, "valor": i_val}
    raise ErroDeContrato(f"{onde}: cabeçalho de municípios não encontrado nas primeiras 15 linhas")


def _ler_municipios(linhas: list[list[str]], inicio: int, pos: dict[str, int], onde: str) -> dict[str, int]:
    valores: dict[str, int] = {}
    estado = "antes"
    for numero, linha in enumerate(linhas[inicio + 1:], start=inicio + 2):
        sigla = linha[pos["sigla"]].strip() if pos["sigla"] < len(linha) else ""
        if not re.fullmatch(r"[A-Z]{2}", sigla):
            if estado == "dados":
                estado = "notas"
            continue
        if estado == "notas":
            raise ErroDeContrato(f"{onde}: linha de dados depois das notas (linha {numero})")
        estado = "dados"
        uf_c = linha[pos["uf"]].strip() if pos["uf"] < len(linha) else ""
        mun_c = linha[pos["mun"]].strip() if pos["mun"] < len(linha) else ""
        bruto = linha[pos["valor"]].strip() if pos["valor"] < len(linha) else ""
        if uf_c not in dtb.UFS or dtb.UFS[uf_c][0] != sigla:
            raise ErroDeContrato(f"{onde}: UF {sigla!r} não confere com o código {uf_c!r} na linha {numero}")
        if not (mun_c.isascii() and mun_c.isdigit() and 1 <= len(mun_c) <= 5):
            raise ErroDeContrato(f"{onde}: código de município {mun_c!r} inválido na linha {numero}")
        codigo = uf_c + mun_c.zfill(5)
        if codigo in valores:
            raise ErroDeContrato(f"{onde}: código {codigo} repetido na linha {numero}")
        valores[codigo] = _numero_populacao(bruto, f"{onde}, código {codigo}")
    if not valores:
        raise ErroDeContrato(f"{onde}: folha de municípios sem linhas de dados")
    return valores


def conferir_soma_brasil(valores: dict[str, int], total_brasil: int, ano: int, onde: str) -> int:
    """Confere a soma dos municípios contra o total do Brasil na própria planilha, respeitando a exceção documentada de 2015."""
    soma = sum(valores.values())
    esperado = DIFERENCA_CONHECIDA_TOTAL_BRASIL.get(ano, 0)
    if soma - total_brasil != esperado:
        raise ErroDeContrato(f"{onde}: a soma dos municípios ({soma}) difere do total do Brasil da própria planilha ({total_brasil}).")
    return soma


def ler_estimativa(ods: bytes, ano: str, onde: str = "Estimativa de população") -> tuple[int, dict[str, int]]:
    """Devolve (total do Brasil na folha 1, população por código de 7 dígitos na folha 2)."""
    if not re.fullmatch(r"\d{4}", ano):
        raise ErroDeContrato(f"{onde}: período {ano!r} não é um ano")
    folhas = folhas_ods(ods, onde)
    if len(folhas) < 2:
        raise ErroDeContrato(f"{onde}: esperava ao menos duas folhas (Brasil/UFs e Municípios), achei {len(folhas)}")
    linhas_brasil, linhas_mun = folhas[0][1], folhas[1][1]
    titulo_br = " ".join(" ".join(l) for l in linhas_brasil[:5])
    titulo_mun = " ".join(" ".join(l) for l in linhas_mun[:5])
    if ano not in titulo_br or ano not in titulo_mun:
        raise ErroDeContrato(f"{onde}: o título da planilha não corresponde ao ano {ano}")
    total_br = _total_brasil(linhas_brasil, onde)
    inicio, pos = _cabecalho_municipios(linhas_mun, "POPULA", onde)
    valores = _ler_municipios(linhas_mun, inicio, pos, onde)
    return total_br, valores


def ler_censo_2022(ods: bytes, onde: str = "Censo 2022") -> dict[str, int]:
    """Lê a planilha oficial do Censo Demográfico 2022 (Primeiros Resultados, 2ª apuração) no FTP do IBGE."""
    folhas = folhas_ods(ods, onde)
    linhas_mun = folhas[0][1]
    titulo = " ".join(" ".join(l) for l in linhas_mun[:5])
    if "2022" not in titulo:
        raise ErroDeContrato(f"{onde}: o título da planilha não corresponde ao Censo 2022")
    inicio, pos = _cabecalho_municipios(linhas_mun, "TOTAL", onde)
    valores = _ler_municipios(linhas_mun, inicio, pos, onde)
    if len(folhas) >= 2:
        total_br = _total_brasil(folhas[1][1], onde)
        soma = sum(valores.values())
        if soma != total_br:
            raise ErroDeContrato(f"{onde}: a soma dos municípios ({soma}) difere do total do Brasil da planilha ({total_br}).")
    return valores
