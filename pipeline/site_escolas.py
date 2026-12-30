"""Escolas com matrícula na rede municipal na página de consulta: a ficha, a métrica e a descrição para os buscadores.

Os valores são os da coluna `escolas` dos Parquets censo_mun_rede que já estão no site, um por ano do Censo Escolar, publicados agora
ou mantidos da versão anterior. Nada é derivado deles: a ficha, em dados/consulta/, aponta para cada arquivo, com o tamanho e o
SHA-256, e diz de onde veio, que municípios ele traz e que anos não têm publicação. A pasta da base isolada só é lida.

A ficha sai só do que está no site e da lista de municípios. A da versão mantida é, por isso, igual à que foi publicada com ela.
"""
from __future__ import annotations

import io
import json
import re
from pathlib import Path

import pyarrow.parquet as pq

from . import buscadores, projeto, rede, referencias_pib, site_educacao
from .site_consulta import PASTA_DAS_SERIES
from .site_educacao import DadosEducacao, ErroEducacao

METRICA = "escolas_municipais"
CRUZAMENTO = "inep_escolas_municipais_ano"
BASE = "inep_censo_escolar"
MUNICIPAL = "municipal"
COLUNA = "escolas"
ROTULO = "Escolas com matrícula na rede municipal"
FICHA = f"{PASTA_DAS_SERIES}/escolas_municipais_por_ano.json"
# As contagens de pessoas do mesmo arquivo não são lidas aqui.
COLUNAS_LIDAS = ["ano", "codigo", "uf", "rede", COLUNA]
CODIGO = re.compile(r"[1-5]\d{6}")
SHA256 = re.compile(r"[a-f0-9]{64}")
# O .zip de cada ano na origem. O de 2025 também saiu com "_" antes da extensão.
ZIP = "https://download.inep.gov.br/dados_abertos/microdados_censo_escolar_"
ANO_COM_SUBLINHADO = 2025
# Os catálogos da educação não declaram licença nenhuma, e a página não supõe uma.
LICENCA = {"@type": "CreativeWork", "name": "Licença não informada no catálogo do projeto"}

NOTA = {"resumo": "Conta escolas, não alunos",
        "ressalva": "Cada escola da rede municipal com pelo menos uma matrícula no Censo Escolar do ano conta uma vez, qualquer que seja o tamanho."}
RESSALVAS = [
    "É o número de estabelecimentos da rede municipal com matrícula no Censo Escolar do ano. Não é número de pessoas nem de matrículas.",
    "Só a rede municipal: as escolas federais, estaduais e privadas do município ficam de fora.",
    "Zero é a rede municipal que está na tabela do ano sem nenhuma escola com matrícula. Rede ou município que não está na tabela não é zero.",
    "Cada ano sai do arquivo daquele ano. O Inep republica anos antigos, e o ano que já foi publicado aqui não muda.",
]


def _enumerar(anos: list[int]) -> str:
    return str(anos[0]) if len(anos) == 1 else f"{', '.join(map(str, anos[:-1]))} e {anos[-1]}"


def _sem_dado(retidos: list[int], lacunas: list[int]) -> dict:
    """Os anos sem número, e por quê. O motivo de o ano ter sido retido fica em educacao.json: ele fala de outras colunas da tabela."""
    textos = []
    if retidos:
        textos.append(f"A tabela por rede do Censo Escolar de {_enumerar(retidos)} não passou no critério de publicação deste site.")
    if lacunas:
        textos.append(f"O Censo Escolar de {_enumerar(lacunas)} não está entre os anos publicados aqui.")
    return {"anos": sorted(retidos + lacunas), "ressalva": " ".join([*textos, "Ano sem publicação não é zero."]) if textos else None}


def _origem(dados: DadosEducacao, ano: int) -> dict:
    """O .zip do Censo Escolar de onde o ano saiu, achado pela base e pelo ano: o nome dele muda de um ano para outro."""
    achadas = [f for f in dados.fontes.values() if isinstance(f, dict) and f.get("base") == BASE and f.get("ano") == ano]
    if len(achadas) != 1:
        raise ErroEducacao(f"{site_educacao.RESUMO}: {len(achadas)} fontes do Censo Escolar de {ano}, esperada 1")
    fonte = achadas[0]
    # As mesmas regras de conferirFichaDasEscolas, em web/consulta.js: o que passa aqui não pode ser recusado lá.
    enderecos = {f"{ZIP}{ano}.zip"} | ({f"{ZIP}{ano}_.zip"} if ano == ANO_COM_SUBLINHADO else set())
    url, sha256, tamanho = fonte.get("url"), fonte.get("sha256"), fonte.get("bytes")
    if not (isinstance(url, str) and url in enderecos and isinstance(sha256, str) and SHA256.fullmatch(sha256)
            and type(tamanho) is int and tamanho > 0):
        raise ErroEducacao(f"{site_educacao.RESUMO}: a fonte do Censo Escolar de {ano} está sem endereço, tamanho ou SHA-256 válidos")
    return fonte


def _ler(caminho: Path, nome: str, dados: DadosEducacao, ano: int, uf_da_dtb: dict[str, str]) -> tuple[dict[tuple[str, str], int], int]:
    """({(código, rede): escolas}, linhas) do arquivo que está no site, conferido com o resumo dele e com o que as páginas mostram."""
    bruto, meta = caminho.read_bytes() if caminho.is_file() else b"", dados.arquivos[nome]
    if (len(bruto), rede.sha256(bruto)) != (meta["bytes"], meta["sha256"]):
        raise ErroEducacao(f"{nome}: o arquivo no site não é o que {site_educacao.RESUMO} descreve")
    colunas = pq.read_table(io.BytesIO(bruto), columns=COLUNAS_LIDAS).to_pydict()
    valores: dict[tuple[str, str], int] = {}
    for ano_da_linha, codigo, uf, rede_, escolas in zip(*(colunas[c] for c in COLUNAS_LIDAS)):
        if ano_da_linha != ano:
            raise ErroEducacao(f"{nome}: linha de outro ano ({ano_da_linha})")
        if not CODIGO.fullmatch(codigo):
            raise ErroEducacao(f"{nome}: código de município inválido ({codigo!r})")
        # Município que mudou, surgiu ou deixou de existir não reprova o ano. A UF, essa, está no próprio código.
        if uf != referencias_pib.UFS.get(codigo[:2]) or uf != uf_da_dtb.get(codigo, uf):
            raise ErroEducacao(f"{nome}: {codigo} com a UF {uf!r}, que não é a dele")
        if rede_ not in dados.redes_censo:
            raise ErroEducacao(f"{nome}: rede desconhecida ({rede_!r})")
        if (codigo, rede_) in valores:
            raise ErroEducacao(f"{nome}: linha repetida de {codigo} na rede {rede_}")
        valores[codigo, rede_] = escolas
    if valores != {(c, r): v[0] for c, anos in dados.censo_rede.items() for r, v in anos.get(ano, {}).items()}:
        raise ErroEducacao(f"{nome}: o número de escolas diverge do que as páginas de município mostram")
    return valores, len(colunas["codigo"])


def _do_ano(dados: DadosEducacao, resumo: dict, ano: int, uf_da_dtb: dict[str, str], saida: Path, pasta: str) -> dict:
    nome = f"ano={ano}/{site_educacao.REDE}.parquet"
    valores, linhas = _ler(saida / pasta / nome, nome, dados, ano, uf_da_dtb)
    fonte, dtb = _origem(dados, ano), set(uf_da_dtb)
    presentes = {codigo for codigo, _ in valores}
    municipal = {codigo: n for (codigo, rede_), n in valores.items() if rede_ == MUNICIPAL and codigo in dtb}
    # Cada data só entra se a versão a guarda. A versão antiga não diz quando coletou cada ano.
    datas = {"coletado_em": site_educacao._data_http_iso(resumo["anos"][str(ano)].get("coletado_em")),
             "valores_desde": site_educacao._data_http_iso(fonte.get("last_modified"))}
    return {
        "arquivo": f"{pasta}/{nome}", "parquet_sha256": dados.arquivos[nome]["sha256"], "parquet_bytes": dados.arquivos[nome]["bytes"],
        "linhas": linhas, "url": fonte["url"], "sha256": fonte["sha256"], "bytes": fonte["bytes"], **{c: d for c, d in datas.items() if d},
        "municipios_com_valor": len(municipal), "municipios_sem_valor": len(dtb) - len(municipal),
        "zeros": sum(n == 0 for n in municipal.values()),
        "sem_rede_municipal": sorted((presentes & dtb) - set(municipal)), "ausentes": sorted(dtb - presentes),
        "fora_da_dtb": sorted(presentes - dtb)}


def _partes(metrica: dict, base: dict, anos: dict[str, dict]) -> list[dict]:
    """Uma parte por ano no JSON-LD: cada ano tem o próprio arquivo na origem, que é o único endereço oficial que o resumo guarda."""
    base = base | {"licenca": {"atribuicao": f"{base['orgao']}, {base['nome']}"}}
    partes = []
    for ano, item in anos.items():
        medida = metrica | {"fonte": metrica["fonte"] | {"tabela": item["url"], "acesso": {"tipo": "arquivo", "url": item["url"]}}}
        partes.append(buscadores.parte_metrica(METRICA, medida, base, {"periodo": ano, "url": item["url"]}) | {"license": LICENCA})
    return partes


def gravar(dados: DadosEducacao, municipios: list[dict], saida: Path, pasta: str) -> dict | None:
    """Grava a ficha e devolve o que a página de consulta acrescenta: a base, a métrica, o cruzamento, a ficha e o JSON-LD.

    `pasta` é a da educação no site, já com os arquivos publicados ou mantidos. Sem nenhum ano com a tabela por rede, devolve None, e a
    consulta sai sem a métrica."""
    saida = Path(saida)
    resumo = json.loads((saida / pasta / site_educacao.RESUMO).read_text(encoding="utf-8"))
    if resumo["arquivos"] != dados.arquivos:
        raise ErroEducacao(f"{pasta}/{site_educacao.RESUMO}: a versão no site não é a que as páginas mostram")
    # O ano consta em `anos` mesmo quando a tabela por rede dele não foi publicada.
    retidos = [a for a in dados.anos_censo if site_educacao.REDE in dados.nao_publicados[a]]
    publicados = [a for a in dados.anos_censo if a not in retidos]
    if not publicados:
        return None
    lacunas = sorted(set(range(dados.anos_censo[0], dados.anos_censo[-1] + 1)) - set(dados.anos_censo))
    sem_dado = _sem_dado(retidos, lacunas)
    uf_da_dtb = {m["codigo"]: m["uf"] for m in municipios}
    anos = {str(ano): _do_ano(dados, resumo, ano, uf_da_dtb, saida, pasta) for ano in publicados}

    do_inep = dados.regras_inep["bases"][BASE]
    supressao = dados.regras["tabelas"][site_educacao.REDE]["metricas"][COLUNA]["supressao"]
    base = {"nome": do_inep["nome"], "orgao": do_inep["orgao"], "publicacao": {"site": True}, "supressao": supressao}
    metrica = {"tema": "educacao", "etiquetas": [], "base": BASE, "rotulo": ROTULO, "genero": "f", "termo": "número", "unidade": "escolas",
               "fonte": {"orgao": base["orgao"], "pesquisa": base["nome"], "acesso": {"tipo": "arquivo"}}, "ressalvas": RESSALVAS}
    # Sem `arquivo`: a série não tem um Parquet só. Os endereços estão na ficha, um por ano.
    cruzamento = {"id": CRUZAMENTO, "base": BASE, "dimensoes": ["municipio"], "tempo": "ano", "metricas": [METRICA], "ficha": FICHA,
                  "rede": MUNICIPAL, "quebras": [], "notas": [NOTA],
                  # As duas listas vão separadas, para a página recusar a ficha que troca uma pela outra.
                  "anos": {"primeiro": publicados[0]} | ({"sem_dado": sem_dado["anos"], "nao_publicados": retidos, "lacunas": lacunas,
                                                          "sem_dado_ressalva": sem_dado["ressalva"]} if sem_dado["anos"] else {})}
    ficha = {
        "cruzamento": CRUZAMENTO, "metrica": METRICA, "rotulo": ROTULO, "unidade": "escolas", "coluna": COLUNA, "filtro": {"rede": MUNICIPAL},
        "colunas": {COLUNA: "Escolas com matrícula no ano. Zero é zero; sem linha, ver sem_rede_municipal e ausentes em cada ano",
                    "ano": "Ano do Censo Escolar", "codigo": "Código do município no IBGE, com 7 dígitos", "uf": "Sigla da UF",
                    "rede": "Rede da escola. Esta série usa só a municipal"},
        "fonte": {"orgao": base["orgao"], "pesquisa": base["nome"], "tabela": site_educacao.REDE,
                  "atribuicao": f"{base['orgao']}, {base['nome']}", "licenca": None},
        "anos": anos, "sem_dado": sem_dado, "nao_publicados": retidos, "lacunas": lacunas, "quebras": [], "notas": [NOTA],
        "ressalvas": RESSALVAS, "supressao": supressao}
    destino = saida / FICHA
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(ficha, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    distribuicao = [{"@type": "DataDownload", "contentUrl": projeto.SITE + caminho, "encodingFormat": formato} for caminho, formato in (
        (FICHA, "application/json"), *((item["arquivo"], "application/vnd.apache.parquet") for item in anos.values()))]
    return {"bases": {BASE: base}, "metricas": {METRICA: metrica}, "cruzamentos_da_origem": [cruzamento], "fichas": {METRICA: ficha},
            "partes": _partes(metrica, base, anos), "distribuicao": distribuicao}
