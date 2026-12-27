"""Dados sintéticos no formato das fontes do IBGE (DTB e SIDRA). Nenhum teste usa rede: o socket é bloqueado."""
import functools
import importlib
import importlib.util
import io
import json
import lzma
import os
import re
import socket
import struct
import zipfile
import zlib
from pathlib import Path
from xml.sax.saxutils import escape

import pytest

from pipeline import rede

# Os testes do SIH e das tabelas da educação precisam de requirements-sih.txt. O Publicar instala só requirements.txt e
# não roda nenhum dos dois, então neles esses módulos ficam de fora. O CI define EXIGIR_SIH=1: lá, faltar dependência é erro,
# para que nenhum teste do SIH seja pulado sem aviso.
_SIH = ("numpy", "pandas", "duckdb", "dbfread", "hypothesis", "scipy")
_FALTAM = [m for m in _SIH if importlib.util.find_spec(m) is None]
if _FALTAM and os.environ.get("EXIGIR_SIH") == "1":
    raise RuntimeError(f"EXIGIR_SIH=1, mas faltam {_FALTAM}: instale requirements-sih.txt")
collect_ignore = (["test_dbf_reader.py", "test_deducao.py", "test_educacao.py", "test_educacao_versoes.py",
                   "test_medicoes.py", "test_sih_coleta.py", "test_sih_superficie.py", "test_sih_tabelas.py", "test_sih_trava.py",
                   "test_sih_versoes.py", "test_site_sih.py"]
                  if _FALTAM else [])

# Códigos reais das 27 UFs; os municípios são inventados.
UFS = {11: "RO", 12: "AC", 13: "AM", 14: "RR", 15: "PA", 16: "AP", 17: "TO", 21: "MA", 22: "PI", 23: "CE",
       24: "RN", 25: "PB", 26: "PE", 27: "AL", 28: "SE", 29: "BA", 31: "MG", 32: "ES", 33: "RJ", 35: "SP",
       41: "PR", 42: "SC", 43: "RS", 50: "MS", 51: "MT", 52: "GO", 53: "DF"}


@pytest.fixture(autouse=True)
def sem_rede(monkeypatch):
    def recusar(*args, **kwargs):
        raise AssertionError("Teste tentou usar a rede")
    monkeypatch.setattr(socket.socket, "connect", recusar)
    monkeypatch.setattr(socket, "create_connection", recusar)


# --- A chave de publicação das bases com catálogo próprio ------------------------------------------------------

MARCA_DE_TABELA = re.compile(r"<(/?)(table|thead|tbody|tfoot|tr|td|th)\b[^>]*>")


def com_fechos(html):
    """O HTML de uma página com os `</td>`, `</th>` e `</tr>` que site.sem_fechos tirou, pelas regras do padrão: é o que o navegador monta.
    Fechamento que falte em outro lugar é erro."""
    from pipeline import site
    saida, pilha, fim = [], [], 0

    def fechar(*marcas):
        if pilha and pilha[-1] in marcas:
            saida.append(f"</{pilha.pop()}>")
    for m in MARCA_DE_TABELA.finditer(html):
        saida.append(html[fim:m.start()])
        fecha, marca = bool(m[1]), m[2]
        if marca in ("td", "th") and not fecha:
            fechar("td", "th")
        elif marca == "tr" and not fecha:
            fechar("td", "th")
            fechar("tr")
        elif marca == "tr":
            fechar("td", "th")
        elif marca in ("thead", "tbody", "tfoot") and fecha:
            fechar("td", "th")
            fechar("tr")
        if fecha:
            assert pilha and pilha.pop() == marca, (marca, m.start())
        else:
            pilha.append(marca)
        saida.append(m[0])
        fim = m.end()
    assert not pilha, pilha
    inteiro = "".join(saida) + html[fim:]
    assert site.sem_fechos(inteiro) == html, "a página não é a de site.sem_fechos"
    return inteiro


def sem_indice(html):
    """A página de município sem o que site.com_indice acrescenta: o índice por assunto e o que torna o título de cada seção focável."""
    html = re.sub(r'<nav class="assuntos".*?</nav>\n', "", html, flags=re.S)
    return re.sub(r'(<h2 id="[\w-]+") tabindex="-1">', r"\1>", html)


CATALOGOS = Path(__file__).resolve().parent.parent / "catalogo"
# O módulo em que o pipeline lê a chave de cada uma.
COM_CHAVE = {"educacao.yaml": "educacao_no_ar", "pib.yaml": "pib", "agropecuaria.yaml": "agropecuaria", "cnes.yaml": "cnes",
             "sim_sinasc.yaml": "sim_sinasc", "tse.yaml": "tse", "siconfi.yaml": "siconfi", "inpe.yaml": "inpe"}


def catalogo_com_chave(nome, ligada, pasta):
    """Uma cópia de catalogo/`nome` em `pasta`, com publicacao.site como `ligada` manda e o resto igual, esteja a base ligada ou
    não no repositório."""
    texto, quantas = re.subn(r"^publicacao: \{ site: (?:true|false) \}$", f"publicacao: {{ site: {'true' if ligada else 'false'} }}",
                             (CATALOGOS / nome).read_text(encoding="utf-8"), flags=re.M)
    assert quantas == 1, nome
    caminho = Path(pasta) / f"{'ligado' if ligada else 'desligado'}-{nome}"
    caminho.write_text(texto, encoding="utf-8", newline="\n")
    return caminho


@pytest.fixture(scope="module")
def desligadas(tmp_path_factory):
    """As bases com catálogo próprio desligadas em cópias do catálogo, até o fim do módulo de teste. Quem precisa de uma ligada a liga por cima.
    Devolve {nome do catálogo: caminho da cópia}."""
    pasta = tmp_path_factory.mktemp("desligadas")
    caminhos = {nome: catalogo_com_chave(nome, False, pasta) for nome in COM_CHAVE}
    with pytest.MonkeyPatch.context() as mp:
        for nome, modulo in COM_CHAVE.items():
            mp.setattr(importlib.import_module(f"pipeline.{modulo}"), "CATALOGO", caminhos[nome])
        yield caminhos


@functools.lru_cache(maxsize=4)
def _codigos(n):
    ufs = list(UFS)
    return tuple(f"{ufs[i % 27]}{(i // 27) * 10:05d}" for i in range(n))


def codigos(n=5571):
    """n códigos de 7 dígitos, distribuídos pelas 27 UFs, com prefixo de 6 dígitos único. Cada chamada ganha uma lista nova."""
    return list(_codigos(n))


NOMES_UF = {"RO": "Rondônia", "AC": "Acre", "AM": "Amazonas", "RR": "Roraima", "PA": "Pará", "AP": "Amapá",
            "TO": "Tocantins", "MA": "Maranhão", "PI": "Piauí", "CE": "Ceará", "RN": "Rio Grande do Norte",
            "PB": "Paraíba", "PE": "Pernambuco", "AL": "Alagoas", "SE": "Sergipe", "BA": "Bahia",
            "MG": "Minas Gerais", "ES": "Espírito Santo", "RJ": "Rio de Janeiro", "SP": "São Paulo",
            "PR": "Paraná", "SC": "Santa Catarina", "RS": "Rio Grande do Sul", "MS": "Mato Grosso do Sul",
            "MT": "Mato Grosso", "GO": "Goiás", "DF": "Distrito Federal"}
CABECALHO_DTB = ["UF", "Nome_UF", "Região Geográfica Intermediária", "Nome Região Geográfica Intermediária",
                 "Região Geográfica Imediata", "Nome Região Geográfica Imediata", "Município",
                 "Código Município Completo", "Nome_Município"]


def linhas_dtb(lista=None, data_base="31/12/2025", cabecalho=CABECALHO_DTB):
    """Linhas no formato da planilha de municípios da DTB: título, data-base, cabeçalho e um município por linha."""
    linhas = [["TÍTULO : BET - BANCO DE ESTRUTURAS TERRITORIAIS"], ["RELATÓRIO DE DIVISÃO TERRITORIAL BRASILEIRA"],
              ["UF: 99 - BRASIL"]]
    if data_base:
        linhas.append([f"DATA BASE: {data_base}"])
    linhas.append(list(cabecalho))
    for codigo in lista or codigos():
        uf = codigo[:2]
        valores = {"UF": uf, "Nome_UF": NOMES_UF[UFS[int(uf)]], "Região Geográfica Intermediária": uf + "01",
                   "Nome Região Geográfica Intermediária": "Intermediária", "Região Geográfica Imediata": uf + "0001",
                   "Nome Região Geográfica Imediata": "Imediata", "Município": codigo[2:],
                   "Código Município Completo": codigo, "Nome_Município": f"Município {codigo}"}
        linhas.append([valores.get(c, "") for c in cabecalho])
    return linhas


def _celula_ods(texto):
    if texto == "":
        return "<table:table-cell/>"
    # Dois espaços seguidos viram <text:s/> no ODS, como o LibreOffice grava.
    corpo = escape(texto).replace("  ", ' <text:s/>')
    return f'<table:table-cell office:value-type="string"><text:p>{corpo}</text:p></table:table-cell>'


def ods_folhas(folhas):
    """Planilha .ods mínima com várias folhas: `folhas` é [(nome, linhas), ...]."""
    tabelas = []
    for nome, linhas in folhas:
        corpo = "".join("<table:table-row>" + "".join(_celula_ods(c) for c in linha)
                        + '<table:table-cell table:number-columns-repeated="16365"/></table:table-row>' for linha in linhas)
        tabelas.append(f'<table:table table:name="{escape(nome)}">{corpo}'
                       '<table:table-row table:number-rows-repeated="1042997"><table:table-cell table:number-columns-repeated="16384"/>'
                       '</table:table-row></table:table>')
    xml = ('<?xml version="1.0" encoding="UTF-8"?><office:document-content '
           'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
           'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
           'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"><office:body><office:spreadsheet>'
           + "".join(tabelas) + "</office:spreadsheet></office:body></office:document-content>")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
        z.writestr("content.xml", xml)
    return buffer.getvalue()


def ods(linhas):
    """Planilha .ods mínima: um zip com content.xml, células repetidas no fim de cada linha e linhas vazias no fim."""
    return ods_folhas([("DTB_Municípios", linhas)])


def _fmt_milhar(valor):
    return f"{valor:,}".replace(",", ".") if isinstance(valor, int) else str(valor)


def ods_estimativa(ano, valores, total_brasil=None, notas=()):
    """Planilha .ods no formato oficial de ftp.ibge.gov.br/Estimativas_de_Populacao/Estimativas_AAAA/."""
    total = sum(v for v in valores.values() if isinstance(v, int)) if total_brasil is None else total_brasil
    folha_br = [
        [f"ESTIMATIVAS DA POPULAÇÃO RESIDENTE NO BRASIL E UNIDADES DA FEDERAÇÃO COM DATA DE REFERÊNCIA EM 1º DE JULHO DE {ano}"],
        ["BRASIL E UNIDADES DA FEDERAÇÃO", "POPULAÇÃO ESTIMADA"],
        ["Brasil", _fmt_milhar(total)],
    ]
    folha_mun = [
        [f"ESTIMATIVAS DA POPULAÇÃO RESIDENTE NOS MUNICÍPIOS BRASILEIROS COM DATA DE REFERÊNCIA EM 1º DE JULHO DE {ano}"],
        ["UF", "COD. UF", "COD. MUNIC", "NOME DO MUNICÍPIO", "POPULAÇÃO ESTIMADA"],
    ]
    for codigo, valor in valores.items():
        uf_c, mun_c = codigo[:2], codigo[2:]
        sigla = UFS.get(int(uf_c), "XX") if uf_c.isdigit() else "XX"
        folha_mun.append([sigla, uf_c, mun_c, f"Município {codigo}", _fmt_milhar(valor)])
    for nota in notas:
        folha_mun.append([nota])
    return ods_folhas([("BRASIL_E_UFs", folha_br), ("Municípios", folha_mun)])


def ods_censo_2022(valores, total_brasil=None):
    """Planilha .ods no formato oficial do Censo Demográfico 2022 (Primeiros Resultados, 2ª apuração)."""
    total = sum(v for v in valores.values() if isinstance(v, int)) if total_brasil is None else total_brasil
    folha_mun = [
        ["", "Censo Demográfico 2022: População e Domicílios - Primeiros Resultados"],
        ["", "UF", "COD. UF", "COD. MUNIC", "NOME DO MUNICÍPIO", "POP. COLETADA", "POP. IMPUTADA", "POP. TOTAL"],
    ]
    for codigo, valor in valores.items():
        uf_c, mun_c = codigo[:2], codigo[2:]
        sigla = UFS.get(int(uf_c), "XX") if uf_c.isdigit() else "XX"
        folha_mun.append(["", sigla, uf_c, mun_c, f"Município {codigo}", _fmt_milhar(valor), "0", _fmt_milhar(valor)])
    folha_uf = [
        ["", "Primeiros Resultados de População do Censo Demográfico 2022"],
        ["", "UF", "COD. UF", "POP. COLETADA", "POP. IMPUTADA", "POP. TOTAL"],
        ["", "Brasil", "-", _fmt_milhar(total), "0", _fmt_milhar(total)],
    ]
    return ods_folhas([("Municípios", folha_mun), ("Unidados_da_Federação", folha_uf)])


def dtb_zip(linhas=None, membro="RELATORIO_DTB_BRASIL_2025_MUNICIPIOS.ods", extras=("RELATORIO_DTB_BRASIL_2025_DISTRITOS.ods",)):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr(membro, linhas if isinstance(linhas, bytes) else ods(linhas or linhas_dtb()))
        for nome in extras:
            z.writestr(nome, ods([["outra planilha"]]))
    return buffer.getvalue()


def indice(nomes):
    """Listagem de pasta como a do geoftp (Apache "Index of"), com os links de ordenação e o da pasta acima."""
    itens = "".join(f'<tr><td><a href="{n}">{n}</a></td><td>2026-03-26 18:38</td></tr>' for n in nomes)
    return ('<html><body><a href="https://www.ibge.gov.br/">IBGE</a><table><tr><th><a href="?C=N;O=D">Name</a></th></tr>'
            '<tr><td><a href="/organizacao_do_territorio/estrutura_territorial/">Parent Directory</a></td></tr>'
            f'{itens}</table></body></html>').encode("latin-1")


@functools.lru_cache(maxsize=8)
def _dtb_zip_de(lista):
    """O mesmo .zip para a mesma lista: gerar a planilha com 5.571 linhas é o que mais pesa nos testes."""
    return dtb_zip(linhas_dtb(list(lista) if lista else None))


@pytest.fixture(scope="session")
def dtb_lida():
    """A DTB padrão montada e lida de ponta a ponta (zip, planilha, contrato) uma vez por sessão de testes.
    Quem usa só lê: (nome da planilha, data-base, municípios)."""
    from pipeline import dtb
    return dtb.ler(_dtb_zip_de(None), "DTB teste")


def fonte_dtb(lista=None, pastas=None, corpo=None):
    """Respostas do geoftp: raiz com as pastas de ano e o .zip da mais recente."""
    from pipeline import dtb
    pastas = pastas or {"2024": ["DTB_2024.zip"], "2025": ["DTB_2025.zip"]}
    respostas = {dtb.RAIZ: resposta(indice(["1940/", *[f"{a}/" for a in pastas]]))}
    for ano, arquivos in pastas.items():
        respostas[f"{dtb.RAIZ}{ano}/"] = resposta(indice(arquivos))
        for arquivo in arquivos:
            respostas[f"{dtb.RAIZ}{ano}/{arquivo}"] = resposta(corpo or _dtb_zip_de(tuple(lista) if lista else None),
                                                               cabecalhos={"Last-Modified": "Thu, 26 Mar 2026 21:07:36 GMT"})
    return respostas


def sidra(valores, variavel, periodo, ordem=("municipio", "variavel", "periodo")):
    nomes = {"municipio": "Município", "variavel": "Variável", "periodo": "Ano"}
    cabecalho = {"NC": "Nível Territorial (Código)", "NN": "Nível Territorial", "MC": "Unidade de Medida (Código)",
                 "MN": "Unidade de Medida", "V": "Valor"}
    for i, nome in enumerate(ordem, 1):
        cabecalho[f"D{i}C"] = f"{nomes[nome]} (Código)"
        cabecalho[f"D{i}N"] = nomes[nome]
    linhas = [cabecalho]
    for codigo, valor in valores.items():
        dados = {"municipio": codigo, "variavel": str(variavel), "periodo": periodo}
        linha = {"NC": "6", "NN": "Município", "MC": "45", "MN": "Pessoas", "V": str(valor)}
        for i, nome in enumerate(ordem, 1):
            linha[f"D{i}C"] = dados[nome]
            linha[f"D{i}N"] = dados[nome]
        linhas.append(linha)
    return linhas


def resposta(valor, status=200, cabecalhos=None):
    corpo = valor if isinstance(valor, bytes) else json.dumps(valor, ensure_ascii=False).encode()
    return rede.Resposta(status, cabecalhos or {}, corpo, 0.01)


def site_falso(endereco_da_superficie, arquivo=None, raiz=200):
    """O site no ar: a superfície do SIH em `endereco_da_superficie` (404 sem `arquivo`) e a página inicial, com
    qualquer marca de consulta no fim do endereço. Outro endereço é falha de rede. Registra os pedidos."""
    from pipeline import projeto

    def pedir(url, **opcoes):
        pedir.pedidos.append((url, opcoes))
        base = url.split("?")[0]
        if base == endereco_da_superficie:
            return resposta(arquivo.read_bytes()) if arquivo is not None else resposta(b"Not Found", status=404)
        if base == projeto.SITE and raiz is not None:
            return resposta(b"<html></html>", status=raiz)
        raise rede.ErroDeRede(f"{url} fora do ar no teste")
    pedir.pedidos = []
    return pedir


class FonteFalsa:
    """Substitui rede.pedir: responde por URL e registra o que foi pedido."""

    def __init__(self, respostas):
        self.respostas = respostas
        self.pedidos = []

    def __call__(self, url, **kwargs):
        self.pedidos.append((url, kwargs))
        item = self.respostas.get(url)
        if item is None:
            raise rede.ErroDeRede(f"{url} fora do ar no teste")
        return item(url, kwargs) if callable(item) else item


# --- INEP: .xlsx e .zip dos microdados, no formato das fontes -------------------------------------------------

LIVRO_XLSX = ('<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
              'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
              '<sheets><sheet name="Plan1" sheetId="1" r:id="rId7"/><sheet name="Outra" sheetId="2" r:id="rId8"/></sheets></workbook>')


def coluna_xlsx(i: int) -> str:
    """0, 25, 26, ... para A, Z, AA, ..."""
    letras, i = "", i + 1
    while i:
        i, resto = divmod(i - 1, 26)
        letras = chr(65 + resto) + letras
    return letras


def _celula_xlsx(referencia: str, valor) -> str:
    if valor is None:
        return ""
    if isinstance(valor, bool):
        return f'<c r="{referencia}" t="b"><v>{int(valor)}</v></c>'
    if isinstance(valor, (int, float)):
        return f'<c r="{referencia}"><v>{valor}</v></c>'
    return f'<c r="{referencia}" t="inlineStr"><is><t>{escape(valor)}</t></is></c>'


def xlsx_de_teste(caminho, linhas: dict, compartilhadas=(), alvo="worksheets/sheet1.xml", extra_linhas=""):
    """.xlsx mínimo, como o Excel grava: a primeira planilha (rId7) aponta para `alvo`, e há uma segunda que não deve
    ser lida. `linhas`: {número da linha: [valores]}, texto em linha; `compartilhadas`: os <si> de sharedStrings."""
    corpo = "".join(f'<row r="{n}">' + "".join(_celula_xlsx(f"{coluna_xlsx(i)}{n}", v) for i, v in enumerate(valores))
                    + "</row>" for n, valores in linhas.items())
    folha = ('<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
             f"{corpo}{extra_linhas}</sheetData></worksheet>")
    relacoes = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId8" Type="x" Target="worksheets/sheet2.xml"/>'
                f'<Relationship Id="rId7" Type="x" Target="{alvo}"/></Relationships>')
    with zipfile.ZipFile(caminho, "w") as z:
        z.writestr("xl/workbook.xml", LIVRO_XLSX)
        z.writestr("xl/_rels/workbook.xml.rels", relacoes)
        z.writestr("xl/" + alvo.lstrip("/").removeprefix("xl/"), folha)
        z.writestr("xl/worksheets/sheet2.xml", folha.replace("<sheetData>", '<sheetData><row r="1"><c r="A1"><v>99</v></c></row>', 1))
        if compartilhadas:
            z.writestr("xl/sharedStrings.xml", '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                       + "".join(compartilhadas) + "</sst>")
    return caminho


# --- .7z, como os do Novo CAGED -------------------------------------------------------------------------------


def _numero_7z(n):
    """O inteiro de tamanho variável do formato: os bits altos do primeiro byte dizem quantos vêm depois."""
    k = next(k for k in range(9) if k == 8 or n < 1 << 7 * (k + 1))
    return bytes([(0xFF00 >> k) & 0xFF | (n >> 8 * k if k < 8 else 0)]) + n.to_bytes(8, "little")[:k]


def montar_7z(conteudo, nome, metodo="lzma2", cabecalho_comprimido=False, *, membros=1, metodo_7z=None, propriedades=None, comprimido=None, crc=None, tamanho=None):
    """Um .7z com um membro. Os argumentos depois do * trocam o que o cabeçalho diz, para os testes de recusa."""
    dicionario = 1 << 18
    filtro = {"id": lzma.FILTER_LZMA2 if metodo == "lzma2" else lzma.FILTER_LZMA1, "dict_size": dicionario}
    codigo = metodo_7z or (b"\x21" if metodo == "lzma2" else b"\x03\x01\x01")
    props = propriedades or (bytes([12]) if metodo == "lzma2" else struct.pack("<BI", 3 + 9 * 5 * 2, dicionario))     # lc=3, lp=0, pb=2

    def fluxo(posicao, dentro, fora, soma, na_pasta):
        digest = b"\x0a\x01" + struct.pack("<I", soma)
        inicio = b"\x06" + _numero_7z(posicao) + b"\x01\x09" + _numero_7z(dentro) + b"\x00"
        pasta = b"\x07\x0b\x01\x00\x01" + bytes([0x20 | len(codigo)]) + codigo + _numero_7z(len(props)) + props + b"\x0c" + _numero_7z(fora)
        return inicio + pasta + (digest + b"\x00\x00" if na_pasta else b"\x00\x08" + digest + b"\x00\x00")
    corpo = lzma.compress(conteudo, lzma.FORMAT_RAW, filters=[filtro]) if comprimido is None else comprimido
    texto = nome.encode("utf-16-le") + b"\0\0"
    cabecalho = (b"\x01\x04" + fluxo(0, len(corpo), len(conteudo) if tamanho is None else tamanho, zlib.crc32(conteudo) if crc is None else crc, False)
                 + b"\x05" + _numero_7z(membros) + b"\x11" + _numero_7z(1 + len(texto)) + b"\x00" + texto + b"\x00\x00")
    if cabecalho_comprimido:
        pronto = lzma.compress(cabecalho, lzma.FORMAT_RAW, filters=[filtro])
        cabecalho, corpo = b"\x17" + fluxo(len(corpo), len(pronto), len(cabecalho), zlib.crc32(cabecalho), True), corpo + pronto
    inicio = struct.pack("<QQI", len(corpo), len(cabecalho), zlib.crc32(cabecalho))
    return b"7z\xbc\xaf\x27\x1c\x00\x04" + struct.pack("<I", zlib.crc32(inicio)) + inicio + corpo + cabecalho
