"""SINISA: quem respondeu, ausência que não é zero, colunas de contato que não são lidas, contrato e linha de comando. As planilhas são
sintéticas, no formato das reais: nenhum teste usa rede."""
import copy
import importlib.util
import io
import json
import re
import zipfile
from pathlib import Path

import pyarrow.parquet as pq
import pytest
import yaml
from conftest import xlsx_de_teste

from pipeline import rede, sinisa
from pipeline.contrato import ErroDeContrato

RAIZ = Path(__file__).resolve().parent.parent
REGRAS = sinisa.carregar_regras()
MEDICAO = json.loads((RAIZ / "docs" / "medicoes" / "resultados" / "sinisa.json").read_text(encoding="utf-8"))
RO, SP, NORONHA, PI, PE, NOVO = "1100015", "3548500", "2605459", "2202752", "2611507", "5101837"
MUNICIPIOS = {RO: "RO", SP: "SP", NORONHA: "PE", PI: "PI", PE: "PE", NOVO: "MT"}
POPULACAO = {RO: 1000, SP: 400000, NORONHA: 3000, PI: 5000, PE: 7000, NOVO: 4000}
# O que nunca pode sair da planilha: nem em arquivo, nem em mensagem.
PESSOA, EMAIL, FONE = "Fulana de Tal", "fulana.detal@exemplo.org", "(11) 98765-4321"
CONTATO = {"Nome do responsável pelo preenchimento": PESSOA, "E-mail do responsável": EMAIL, "Telefone": FONE,
           "Observações, esclarecimentos ou sugestões": f"falar com {PESSOA} em {EMAIL}"}
MODULOS = ("gestao", "agua", "esgoto", "residuos", "pluviais")
UNIDADES_NA_ORIGEM = {"sim ou não": "(Sim/Não)", "%": "Percentual", "kg/hab.dia": "Kg/hab.dia"}


def valores_padrao(modulo, codigo):
    """O que a planilha sintética traz de quem respondeu, por código de coluna."""
    metricas = REGRAS["modulos"][modulo]["metricas"].values()
    return {m["coluna"]: "Sim" if m["unidade"] == "sim ou não" else 12.5 if m["unidade"] == "%" else 0.7 for m in metricas}


def planilha(tmp_path, modulo, ano, trocas=None, municipios=None, nao_responderam=(), cabecalho=None, extra=None, regras=REGRAS):
    """Uma planilha com o cabeçalho que o catálogo descreve e quatro colunas de contato. `trocas`: {(código do município, coluna): valor}."""
    regra = regras["modulos"][modulo]
    nomes = regra["arquivos"][ano]["cabecalho"] | (cabecalho or {})
    respostas = {v: t for t, v in regra.get("respostas", {}).items()}
    fixas = [nomes["codigo"], "Município", nomes["uf"]] + ([nomes["resposta"]] if respostas else []) + list(CONTATO)
    metricas = list(regra["metricas"].values())
    populacao = [regra["populacao"]] if "populacao" in regra else []
    primeira, vazias = nomes["primeira_linha"], [None] * len(fixas)
    linhas = {1: [None, None, nomes["titulo"]],
              primeira - 3: fixas + ["População"] * len(populacao) + [m.get("nome") or m["nomes"][ano] for m in metricas],
              primeira - 2: vazias + [None] * len(populacao) + [UNIDADES_NA_ORIGEM[m["unidade"]] for m in metricas],
              primeira - 1: vazias + populacao + [m["coluna"] + ("*" if modulo == "gestao" else "") for m in metricas]}
    if municipios is None:
        municipios = [c for c in MUNICIPIOS if c != NOVO or ano >= 2025]
    for n, codigo in enumerate(municipios, start=primeira):
        respondeu = codigo not in nao_responderam
        valores = valores_padrao(modulo, codigo) if respondeu else {m["coluna"]: "null" for m in metricas}
        valores |= {coluna: v for (c, coluna), v in (trocas or {}).items() if c == codigo}
        identificacao = [int(codigo) if modulo in ("agua", "esgoto") else codigo, "Nome da Cidade", valores.pop("UF", MUNICIPIOS.get(codigo, "XX"))]
        resposta = [valores.pop("RESPOSTA", respostas.get(respondeu))] if respostas else []
        linhas[n] = identificacao + resposta + list(CONTATO.values()) + [valores.pop(p, POPULACAO.get(codigo)) for p in populacao] + [valores[m["coluna"]] for m in metricas]
    linhas |= extra or {}
    caminho = xlsx_de_teste(tmp_path / f"{modulo}_{ano}.xlsx", linhas)
    return caminho.read_bytes()


def embrulhar(corpo, membros):
    """O .xlsx dentro dos .zip que o catálogo descreve, com outro arquivo ao lado."""
    for padrao in reversed(membros):
        pacote = io.BytesIO()
        with zipfile.ZipFile(pacote, "w") as z:
            z.writestr("pasta/leia-me.txt", "nada")
            z.writestr("pasta/" + padrao.replace("*", "_x_"), corpo)
        corpo = pacote.getvalue()
    return corpo


def pequenas(planilhas, regras=REGRAS):
    """As regras com os totais oficiais e os casos acima do limite refeitos para o país de seis municípios."""
    regras = copy.deepcopy(regras)
    for modulo, regra in regras["modulos"].items():
        for ano, arquivo in regra["arquivos"].items():
            dentro = planilhas[modulo, ano]
            arquivo["oficial"] = {"municipios": len(dentro), "populacao": sum(POPULACAO.get(c, 0) for c in dentro)}
        for m in regra["metricas"].values():
            m.pop("acima_do_limite", None)
    return regras


class Fonte:
    """www.gov.br com o menu, as duas páginas de edição e os dez arquivos."""

    def __init__(self, tmp_path, regras=None, **mudancas):
        """`mudancas`: {módulo: argumentos de planilha} para 2025, ou {módulo_ano: argumentos}."""
        self.pedidos, self.paginas, dentro, self.arquivos = [], {}, {}, {}
        for modulo, regra in REGRAS["modulos"].items():
            for ano, arquivo in regra["arquivos"].items():
                opcoes = mudancas.get(f"{modulo}_{ano}", mudancas.get(modulo, {}) if ano == 2025 else {})
                self.arquivos[arquivo["url"]] = embrulhar(planilha(tmp_path, modulo, ano, **opcoes), arquivo["membros"])
                lista = opcoes.get("municipios") or [c for c in MUNICIPIOS if c != NOVO or ano >= 2025]
                dentro[modulo, ano] = [c for c in lista if c not in opcoes.get("nao_responderam", ())]
        self.regras = regras or pequenas(dentro)
        coleta = REGRAS["coleta"]
        self.paginas[coleta["indice"]] = "".join(f'<a href="{e["pagina"]}">SINISA {e["edicao"]}</a>' for e in coleta["edicoes"].values())
        for ano, e in coleta["edicoes"].items():
            links = "".join(f'<a href="{r["arquivos"][ano]["url"]}">Planilhas</a>' for r in REGRAS["modulos"].values())
            self.paginas[e["pagina"]] = f'<span>Atualizado em</span>\n <span class="value">21/12/2026 15h17</span>{links}'

    def __call__(self, url, **opcoes):
        self.pedidos.append(url)
        corpo = self.paginas[url].encode("utf-8") if url in self.paginas else self.arquivos.get(url)
        if corpo is None:
            return rede.Resposta(404, {}, b"", 0.1)
        return rede.Resposta(200, {"Content-Length": str(len(corpo))}, corpo, 0.1)


def coletar(tmp_path, nome="saida", **mudancas):
    fonte = Fonte(tmp_path, **mudancas)
    return sinisa.coletar(MUNICIPIOS, tmp_path / nome, fonte.regras, fonte)


def linhas(tmp_path, ano=2025, nome="saida"):
    return {l["codigo"]: l for l in pq.read_table(tmp_path / nome / "sinisa.parquet").to_pylist() if l["ano"] == ano}


def recusa(tmp_path, mensagem, **mudancas):
    """A coleta para com a mensagem, sem gravar nada e sem repetir o que estava nas colunas de contato."""
    with pytest.raises(ErroDeContrato, match=mensagem) as erro:
        coletar(tmp_path, **mudancas)
    assert not (tmp_path / "saida").exists()
    sem_contato(str(erro.value))
    return str(erro.value)


def sem_contato(texto):
    for trecho in (PESSOA, EMAIL, FONE, "98765", "exemplo.org", "Nome da Cidade"):
        assert trecho not in texto, trecho


# --- Catálogo ------------------------------------------------------------------------------------------------------


def test_catalogo_nao_manda_publicar_e_nem_aceita():
    assert sinisa.publicar_no_site(REGRAS) is False
    ligado = copy.deepcopy(REGRAS)
    ligado["publicacao"]["site"] = True
    with pytest.raises(sinisa.ErroDeRegras, match="ainda não pode ser true"):
        sinisa.validar(ligado)
    assert "sinisa" not in (RAIZ / "catalogo" / "catalogo.yaml").read_text(encoding="utf-8").lower()


def _em(caminho, valor):
    def estragar(regras):
        *meio, ultimo = caminho.split("/")
        alvo = regras
        for c in meio:
            alvo = alvo[int(c) if c.isdigit() else c]
        alvo[int(ultimo) if ultimo.isdigit() else ultimo] = valor
    return estragar


@pytest.mark.parametrize("estragar, mensagem", [
    (_em("publicacao/pagina", True), "só aceita site"),
    (_em("superficie/pasta", "../fora"), "superficie"),
    (_em("base/supressao/aplica", True), "aplica: false"),
    (_em("base/supressao/motivo", " "), "com o motivo"),
    (_em("base/licenca/atribuicao", ""), "licenca"),
    (_em("coleta/indice", "http://exemplo.org/"), "coleta.indice"),
    (_em("coleta/edicoes/2025/edicao", 2025), "edição do ano seguinte"),
    (_em("municipios_novos", {5101837: {"nome": "x", "desde": 2025}}), "entre aspas"),
    (_em("sem_valor", {"null": "campo_vazio"}), "sem_valor"),
    (_em("modulos/agua/lista", "todos"), "respostas"),
    (_em("modulos/residuos/respostas", {"Sim": True}), "respostas"),
    (_em("modulos/agua/arquivos/2025/url", "https://exemplo.org/a.zip"), "url"),
    (_em("modulos/agua/arquivos/2025/membros", []), "membros"),
    (_em("modulos/agua/arquivos/2025/cabecalho/titulo", "Ano de referência"), "título com o ano"),
    (_em("modulos/agua/arquivos/2025/oficial/municipios", 0), "oficial"),
    (_em("modulos/esgoto/arquivos/2025/oficial/motivo", ""), "motivo"),
    (_em("modulos/agua/metricas/agua_atendimento_total_pct/unidade", "R$"), "unidade"),
    (_em("modulos/agua/metricas/agua_atendimento_total_pct/coluna", "IAG0002"), "coluna repetida"),
    (_em("modulos/agua/metricas/agua_atendimento_total_pct/nome", None), "nome"),
    (_em("modulos/residuos/metricas/residuos_massa_kg_hab_dia/maximo", None), "maximo"),
    (_em("modulos/pluviais/metricas/pluviais_vias_pavimentadas_pct/acima_do_limite", {2025: [2202752]}), "acima_do_limite"),
    (_em("ressalvas", []), "ressalvas"),
])
def test_catalogo_errado_nao_valida(estragar, mensagem):
    regras = copy.deepcopy(REGRAS)
    estragar(regras)
    with pytest.raises(sinisa.ErroDeRegras, match=mensagem):
        sinisa.validar(regras)


def test_nome_de_coluna_de_contato_nao_entra_no_catalogo():
    """Identificação de quem respondeu, prestador ou contato: nenhuma dessas colunas é pedida."""
    pedidas = [m["coluna"] for r in REGRAS["modulos"].values() for m in r["metricas"].values()]
    assert all(re.fullmatch(r"(OGM|IAG|IES|IRS|IAP|IGR)\d{4}", c) for c in pedidas)     # CAD... é cadastro: nome, sigla e CNPJ
    assert {c for r in REGRAS["modulos"].values() for a in r["arquivos"].values() for c in a["cabecalho"]} == {"primeira_linha", "titulo", "codigo", "uf", "resposta"}


# --- Quem respondeu, e o que é zero -------------------------------------------------------------------------------------


def test_codigo_na_planilha_nao_e_resposta_e_nao_resposta_nao_e_zero(tmp_path):
    resumo = coletar(tmp_path, residuos={"nao_responderam": [NORONHA], "trocas": {(RO, "IRS0005"): 0, (SP, "IRS0003"): None}})
    dados = linhas(tmp_path)
    # Não respondeu: o código está na planilha, e nada vira número.
    assert dados[NORONHA]["residuos_situacao"] == "nao_respondeu"
    assert all(dados[NORONHA][m] is None for m in REGRAS["modulos"]["residuos"]["metricas"])
    # Zero que a origem publica é zero; campo vazio de quem respondeu é nulo, e a situação continua sendo a de quem respondeu.
    assert (dados[RO]["residuos_situacao"], dados[RO]["residuos_coleta_seletiva_pct"]) == ("respondente", 0.0)
    assert (dados[SP]["residuos_situacao"], dados[SP]["residuos_cobertura_rural_pct"]) == ("respondente", None)
    # A resposta é por módulo.
    assert dados[NORONHA]["pluviais_situacao"] == "respondente"
    modulo = resumo["anos"]["2025"]["modulos"]["residuos"]
    assert modulo["situacoes"] == {"respondente": 5, "nao_respondeu": 1, "fora_da_planilha": 0, "antes_de_existir": 0}
    assert modulo["metricas"]["residuos_coleta_seletiva_pct"] == {"com_valor": 5, "zeros": 1, "sem_valor": {}}
    assert modulo["metricas"]["residuos_cobertura_rural_pct"] == {"com_valor": 4, "zeros": 0, "sem_valor": {"em_branco": 1}}


def test_sim_e_nao_ficam_separados_de_quem_nao_respondeu(tmp_path):
    resumo = coletar(tmp_path, gestao={"nao_responderam": [NORONHA], "trocas": {(RO, "OGM3001"): "Não"}})
    dados = linhas(tmp_path)
    assert (dados[RO]["gestao_tem_politica"], dados[SP]["gestao_tem_politica"], dados[NORONHA]["gestao_tem_politica"]) == (False, True, None)
    assert resumo["anos"]["2025"]["modulos"]["gestao"]["metricas"]["gestao_tem_politica"] == {"com_valor": 5, "sim": 4, "nao": 1, "sem_valor": {}}


def test_fora_da_planilha_nao_e_o_mesmo_que_nao_respondeu(tmp_path):
    resumo = coletar(tmp_path, esgoto={"municipios": [SP, PE]})
    dados = linhas(tmp_path)
    assert {c: l["esgoto_situacao"] for c, l in dados.items()} == {SP: "respondente", PE: "respondente"} | dict.fromkeys((RO, NORONHA, PI, NOVO), "fora_da_planilha")
    assert dados[RO]["esgoto_atendimento_total_pct"] is None
    esgoto = resumo["anos"]["2025"]["modulos"]["esgoto"]
    assert esgoto["situacoes"]["fora_da_planilha"] == 4 and esgoto["ufs"]["PE"] == {"municipios": 2, "responderam": 1}


def test_municipio_novo_antes_de_existir(tmp_path):
    coletar(tmp_path)
    antes, depois = linhas(tmp_path, 2024)[NOVO], linhas(tmp_path, 2025)[NOVO]
    assert all(antes[f"{m}_situacao"] == "antes_de_existir" and depois[f"{m}_situacao"] == "respondente" for m in MODULOS)
    assert all(antes[metrica] is None for r in REGRAS["modulos"].values() for metrica in r["metricas"])


def test_municipio_novo_com_linha_antes_de_existir_reprova(tmp_path):
    recusa(tmp_path, "antes de existir", agua_2024={"municipios": [RO, SP, NOVO]})


@pytest.mark.parametrize("texto, motivo", [("Não calculado (divisão por zero)", "divisao_por_zero"), ("Não calculado (condições não atendidas)", "condicao_nao_atendida"),
                                           ("Não Calc.- Dados Não Inf.", "campo_vazio"), ("", "em_branco"), (None, "em_branco")])
def test_motivo_de_nao_ter_numero_e_contado_e_nunca_vira_zero(tmp_path, texto, motivo):
    resumo = coletar(tmp_path, agua={"trocas": {(RO, "IAG0001"): texto}})
    assert linhas(tmp_path)[RO]["agua_atendimento_total_pct"] is None
    assert resumo["anos"]["2025"]["modulos"]["agua"]["metricas"]["agua_atendimento_total_pct"] == {"com_valor": 5, "zeros": 0, "sem_valor": {motivo: 1}}


def test_numero_escrito_como_texto_em_portugues(tmp_path):
    """Em 2025, a planilha de águas pluviais traz os números como texto, com espaços, ponto de milhar e vírgula."""
    coletar(tmp_path, pluviais={"trocas": {(RO, "IAP0001"): "      39,75", (SP, "IAP0001"): "       0,00"}})
    dados = linhas(tmp_path)
    assert (dados[RO]["pluviais_vias_pavimentadas_pct"], dados[SP]["pluviais_vias_pavimentadas_pct"]) == (39.75, 0.0)


@pytest.mark.parametrize("texto", ["39.75", "1.23,00", "1e3", "12,5 %", "٣,٠٠", "-,50"])
def test_texto_que_nao_e_numero_reprova(tmp_path, texto):
    assert texto not in recusa(tmp_path, "texto que o catálogo não conhece", pluviais={"trocas": {(RO, "IAP0001"): texto}})


# --- Acima do limite ----------------------------------------------------------------------------------------------------


def com_casos(tmp_path, casos, **mudancas):
    fonte = Fonte(tmp_path, **mudancas)
    fonte.regras["modulos"]["pluviais"]["metricas"]["pluviais_vias_pavimentadas_pct"]["acima_do_limite"] = casos
    return fonte


def test_percentual_acima_de_100_que_o_catalogo_conhece_sai_sem_valor_e_com_motivo(tmp_path):
    fonte = com_casos(tmp_path, {2025: [PI]}, pluviais={"trocas": {(PI, "IAP0001"): "   8.226,85"}})
    resumo = sinisa.coletar(MUNICIPIOS, tmp_path / "saida", fonte.regras, fonte)
    assert linhas(tmp_path)[PI]["pluviais_vias_pavimentadas_pct"] is None and linhas(tmp_path)[PI]["pluviais_situacao"] == "respondente"
    assert resumo["anos"]["2025"]["modulos"]["pluviais"]["metricas"]["pluviais_vias_pavimentadas_pct"] == {
        "com_valor": 5, "zeros": 0, "sem_valor": {"acima_do_limite": 1}, "acima_do_limite": [PI]}


def test_percentual_fora_do_limite_sem_estar_no_catalogo_reprova(tmp_path):
    recusa(tmp_path, "fora de 0 a 100", agua={"trocas": {(RO, "IAG0001"): 100.01}})
    recusa(tmp_path, "fora de 0 a 100", agua={"trocas": {(RO, "IAG0001"): -0.5}})
    recusa(tmp_path, "fora de 0 a 20", residuos={"trocas": {(RO, "IRS1004"): 25}})


def test_caso_do_catalogo_que_sumiu_da_origem_reprova(tmp_path):
    fonte = com_casos(tmp_path, {2025: [PI]})
    with pytest.raises(ErroDeContrato, match="acima_do_limite.*2202752"):
        sinisa.coletar(MUNICIPIOS, tmp_path / "saida", fonte.regras, fonte)


# --- Contato e outros dados de identificação --------------------------------------------------------------------------------


def test_contato_nao_sai_em_arquivo_nenhum(tmp_path, capsys):
    coletar(tmp_path)
    saidas = sorted((tmp_path / "saida").iterdir())
    assert [s.name for s in saidas] == ["sinisa.json", "sinisa.parquet"]
    for saida in saidas:
        sem_contato(saida.read_bytes().decode("latin-1"))
    colunas = pq.read_schema(tmp_path / "saida" / "sinisa.parquet").names
    assert colunas == ["codigo", "ano", *(c for m in MODULOS for c in (f"{m}_situacao", *REGRAS["modulos"][m]["metricas"]))]
    sem_contato("".join(capsys.readouterr()))


def test_celula_de_contato_nem_chega_a_ser_convertida(tmp_path, monkeypatch):
    lidos, original = [], sinisa.xlsx._valor
    monkeypatch.setattr(sinisa.xlsx, "_valor", lambda celula, textos: lidos.append(original(celula, textos)) or lidos[-1])
    coletar(tmp_path)
    assert len(lidos) > 500
    sem_contato(" ".join(map(str, lidos)))


@pytest.mark.parametrize("coluna", ["IAG0001", "UF"])
def test_contato_na_coluna_errada_reprova_sem_ser_repetido(tmp_path, coluna):
    recusa(tmp_path, "linha 13, 1100015", agua={"trocas": {(RO, coluna): f"{PESSOA} {EMAIL}"}})


def test_contato_no_lugar_do_codigo_ou_da_resposta_nao_e_repetido(tmp_path):
    linha = {14: [PESSOA, None, "RO", "Sim"]}
    recusa(tmp_path, "município fora da DTB", residuos={"extra": linha, "municipios": [RO]})
    recusa(tmp_path, "resposta que o catálogo não conhece", residuos={"trocas": {(RO, "RESPOSTA"): PESSOA}})


def test_contato_em_celula_que_diz_ser_numero_nao_e_repetido(tmp_path, monkeypatch):
    """O leitor levanta ValueError com o conteúdo da célula: a mensagem do coletor só leva o tipo do erro."""
    def quebrar(celula, textos):
        raise ValueError(f"could not convert string to float: '{EMAIL}'")
    monkeypatch.setattr(sinisa.xlsx, "_valor", quebrar)
    recusa(tmp_path, "não pôde ser lida")


# --- Contrato ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("mudancas, mensagem", [
    ({"residuos": {"trocas": {(RO, "UF"): "SP"}}}, "UF diferente da DTB"),
    ({"residuos": {"municipios": [RO, RO, SP]}}, "município repetido"),
    ({"residuos": {"municipios": [RO, "9999999"]}}, "município fora da DTB"),
    ({"residuos": {"municipios": [RO, "110001"]}}, "município fora da DTB"),
    ({"residuos": {"municipios": [RO, SP]}}, "município da DTB sem linha"),
    ({"residuos": {"nao_responderam": [RO], "trocas": {(RO, "IRS0001"): 0}}}, "valor em quem não respondeu"),
    ({"residuos": {"nao_responderam": [RO], "trocas": {(RO, "IRS0001"): None}}}, "valor em quem não respondeu"),
    ({"residuos": {"trocas": {(RO, "IRS0001"): "null"}}}, "texto que o catálogo não conhece"),
    ({"gestao": {"trocas": {(RO, "OGM3001"): "Talvez"}}}, "texto que o catálogo não conhece"),
    ({"gestao": {"trocas": {(RO, "OGM3001"): 1}}}, "que não é sim nem não"),
    ({"agua": {"trocas": {(RO, "IAG0001"): 12.345}}}, "mais de 2 casas"),
    ({"agua": {"trocas": {(RO, "IAG0001"): True}}}, "que não é número"),
    ({"agua": {"cabecalho": {"titulo": "Ano de referência 2023"}}}, "título"),
    ({"agua": {"cabecalho": {"codigo": "IBGE"}}}, "coluna 'Codigo do IBGE'"),
    ({"residuos": {"cabecalho": {"resposta": "RESPONDEU EM 2024"}}}, "coluna 'RESPONDEU AO"),
    ({"gestao": {"trocas": {(RO, "DFE0001"): "null"}}}, "população"),
])
def test_planilha_fora_do_contrato_reprova(tmp_path, mudancas, mensagem):
    recusa(tmp_path, mensagem, **mudancas)


def test_nome_ou_unidade_trocada_na_mesma_coluna_reprova(tmp_path):
    for chave, valor, mensagem in (("nome", "Atendimento de outra coisa", "nome da coluna IAG0001"), ("unidade", "kg/hab.dia", "unidade da coluna IAG0001")):
        regras = copy.deepcopy(REGRAS)
        regras["modulos"]["agua"]["metricas"]["agua_atendimento_total_pct"][chave] = valor
        recusa(tmp_path, mensagem, agua={"regras": regras})


def test_coluna_que_sumiu_reprova(tmp_path):
    regras = copy.deepcopy(REGRAS)
    regras["modulos"]["agua"]["metricas"]["agua_atendimento_total_pct"]["coluna"] = "IAG9999"
    recusa(tmp_path, "coluna 'IAG0001'", agua={"regras": regras, "trocas": {(c, "IAG9999"): 1 for c in MUNICIPIOS}})


def test_dado_antes_da_linha_do_catalogo_reprova(tmp_path):
    """Sem isto, o primeiro município seria lido como cabeçalho, e sairia calado como fora da planilha."""
    recusa(tmp_path, "dado antes da linha 13", agua={"extra": {10: [3548500, "Nome da Cidade", "SP"]}})


def test_total_que_nao_e_o_do_relatorio_reprova(tmp_path):
    for chave, mensagem in (("municipios", "municípios que responderam"), ("populacao", "moradores dos municípios que responderam")):
        fonte = Fonte(tmp_path)
        fonte.regras["modulos"]["residuos"]["arquivos"][2025]["oficial"][chave] += 1
        with pytest.raises(ErroDeContrato, match=mensagem):
            sinisa.coletar(MUNICIPIOS, tmp_path / "saida", fonte.regras, fonte)


def test_divergencia_declarada_com_o_relatorio_passa_e_fica_escrita(tmp_path):
    fonte = Fonte(tmp_path)
    oficial = fonte.regras["modulos"]["esgoto"]["arquivos"][2025]["oficial"]
    oficial |= {"na_planilha": dict(oficial), "motivo": "A origem não explica.", "municipios": 7}
    resumo = sinisa.coletar(MUNICIPIOS, tmp_path / "saida", fonte.regras, fonte)
    assert resumo["anos"]["2025"]["modulos"]["esgoto"]["relatorio"] == {"municipios": 7, "populacao": 420000, "diferenca_municipios": 1, "motivo": "A origem não explica."}
    assert resumo["anos"]["2025"]["modulos"]["agua"]["relatorio"] == {"municipios": 6, "populacao": 420000, "diferenca_municipios": 0}


# --- Páginas e arquivos da origem --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("caminho", ["resultados-sinisa/2027", "resultados-sinisa/resultados-sinisa-2027", "resultados-sinisa/2027/"])
def test_edicao_nova_no_menu_reprova(tmp_path, caminho):
    fonte = Fonte(tmp_path)
    indice = REGRAS["coleta"]["indice"]
    fonte.paginas[indice] += f'<a href="{indice}/{caminho}">SINISA 2027</a>'
    with pytest.raises(ErroDeContrato, match="edição mais nova que a de 2026.*2027"):
        sinisa.coletar(MUNICIPIOS, tmp_path / "saida", fonte.regras, fonte)


def test_arquivo_trocado_de_endereco_reprova(tmp_path):
    fonte = Fonte(tmp_path)
    pagina = REGRAS["coleta"]["edicoes"][2025]["pagina"]
    fonte.paginas[pagina] = fonte.paginas[pagina].replace("SINISA_Planilhas_Agua_2025.zip", "SINISA_Planilhas_Agua_2025_v2.zip")
    with pytest.raises(ErroDeContrato, match=r"não aponta mais para .*SINISA_Planilhas_Agua_2025\.zip"):
        sinisa.coletar(MUNICIPIOS, tmp_path / "saida", fonte.regras, fonte)


def test_pagina_sem_data_de_atualizacao_reprova(tmp_path):
    fonte = Fonte(tmp_path)
    pagina = REGRAS["coleta"]["edicoes"][2025]["pagina"]
    fonte.paginas[pagina] = fonte.paginas[pagina].replace("21/12/2026 15h17", "ontem")
    with pytest.raises(ErroDeContrato, match="data de atualização"):
        sinisa.coletar(MUNICIPIOS, tmp_path / "saida", fonte.regras, fonte)


def test_zip_estragado_sem_o_arquivo_ou_com_dois_reprova(tmp_path):
    url = REGRAS["modulos"]["pluviais"]["arquivos"][2024]["url"]
    dois = io.BytesIO()
    with zipfile.ZipFile(dois, "w") as z:
        z.writestr("a/SINISA_AGUASPLUVIAIS_Indicadores_2024.zip", b"x")
        z.writestr("b/SINISA_AGUASPLUVIAIS_Indicadores_2024.zip", b"x")
    for corpo, mensagem in ((b"<html>manutencao</html>", "não abre"), (embrulhar(b"x", ["outro.zip"]), "achei 0"), (dois.getvalue(), "achei 2"),
                            (embrulhar(b"x", ["SINISA_AGUASPLUVIAIS_Indicadores_2024.zip"]), "não abre")):
        fonte = Fonte(tmp_path)
        fonte.arquivos[url] = corpo
        with pytest.raises(ErroDeContrato, match=mensagem):
            sinisa.coletar(MUNICIPIOS, tmp_path / "saida", fonte.regras, fonte)


def test_arquivo_que_nao_veio_inteiro_ou_nao_existe_reprova(tmp_path):
    fonte = Fonte(tmp_path)
    url = REGRAS["modulos"]["gestao"]["arquivos"][2024]["url"]

    def cortada(alvo, **opcoes):
        r = fonte(alvo, **opcoes)
        return rede.Resposta(200, {"Content-Length": str(len(r.corpo) + 1)}, r.corpo, 0.1) if alvo == url else r

    with pytest.raises(ErroDeContrato, match="bytes recebidos de"):
        sinisa.coletar(MUNICIPIOS, tmp_path / "saida", fonte.regras, cortada)
    del fonte.arquivos[url]
    with pytest.raises(ErroDeContrato, match="HTTP 404"):
        sinisa.coletar(MUNICIPIOS, tmp_path / "saida", fonte.regras, fonte)


# --- Saída -------------------------------------------------------------------------------------------------------------------


def test_uma_linha_por_municipio_e_ano_ordenada_e_repetivel(tmp_path):
    resumo = coletar(tmp_path)
    tabela = pq.read_table(tmp_path / "saida" / "sinisa.parquet")
    chaves = list(zip(tabela["codigo"].to_pylist(), tabela["ano"].to_pylist()))
    assert chaves == [(c, a) for c in sorted(MUNICIPIOS) for a in (2024, 2025)]
    bruto = (tmp_path / "saida" / "sinisa.parquet").read_bytes()
    assert resumo["arquivos"] == {"sinisa.parquet": {"linhas": 12, "bytes": len(bruto), "sha256": rede.sha256(bruto)}}
    assert json.loads((tmp_path / "saida" / "sinisa.json").read_text(encoding="utf-8")) == resumo
    coletar(tmp_path, nome="outra")
    assert (tmp_path / "outra" / "sinisa.parquet").read_bytes() == bruto


def test_resumo_traz_fonte_licenca_ressalvas_e_cobertura(tmp_path):
    resumo = coletar(tmp_path, agua={"municipios": [SP]})
    assert resumo["publicacao"] == {"site": False} and resumo["supressao"]["aplica"] is False
    assert resumo["base"]["licenca"] == REGRAS["base"]["licenca"] and resumo["ressalvas"] == REGRAS["ressalvas"]
    ano = resumo["anos"]["2025"]
    assert (ano["edicao"], ano["pagina_atualizada_em"], ano["municipios"]) == (2026, "2026-12-21T18:17:00Z", 6)
    agua = ano["modulos"]["agua"]
    assert agua["fonte"]["url"] == REGRAS["modulos"]["agua"]["arquivos"][2025]["url"] and re.fullmatch("[0-9a-f]{64}", agua["fonte"]["sha256"])
    assert (agua["situacoes"]["respondente"], agua["populacao"], agua["populacao_pct"]) == (1, 400000, 95.24)
    assert agua["ufs"] == {"MT": {"municipios": 1, "responderam": 0}, "PE": {"municipios": 2, "responderam": 0}, "PI": {"municipios": 1, "responderam": 0},
                           "RO": {"municipios": 1, "responderam": 0}, "SP": {"municipios": 1, "responderam": 1}}
    assert resumo["metricas"]["agua_atendimento_total_pct"] == {"modulo": "agua", "rotulo": "População atendida com rede de água", "unidade": "%", "coluna": "IAG0001"}


def test_arquivo_acima_do_limite_reprova_sem_gravar(tmp_path):
    fonte = Fonte(tmp_path)
    fonte.regras["superficie"]["maximo_bytes_por_arquivo"] = 100
    with pytest.raises(ErroDeContrato, match="acima do limite de 100"):
        sinisa.coletar(MUNICIPIOS, tmp_path / "saida", fonte.regras, fonte)
    assert not (tmp_path / "saida").exists()


# --- Linha de comando ---------------------------------------------------------------------------------------------------------


def test_publicacao_diz_false_e_erro_de_regra_vai_para_stderr(tmp_path, monkeypatch, capsys):
    assert sinisa.main(["publicacao"]) == 0
    assert capsys.readouterr().out == "publicar=false\n"
    ruim = tmp_path / "sinisa.yaml"
    ruim.write_text((RAIZ / "catalogo" / "sinisa.yaml").read_text(encoding="utf-8").replace("{ site: false }", "{ site: true }"), encoding="utf-8")
    monkeypatch.setattr(sinisa, "CATALOGO", ruim)
    assert sinisa.main(["publicacao"]) == 1
    saida = capsys.readouterr()
    assert saida.out == "" and "ainda não pode ser true" in saida.err


def test_alcance_nunca_termina_com_erro(tmp_path, monkeypatch, capsys):
    def pedir(url, **opcoes):
        if url.endswith(".zip"):
            assert opcoes["cabecalhos"] == {"Range": "bytes=0-1023"}
            raise rede.ErroDeRede("não respondeu")
        return rede.Resposta(200, {}, b"x", 0.25)
    monkeypatch.setattr(sinisa.rede, "pedir", pedir)
    assert sinisa.main(["alcance", "--saida", str(tmp_path / "medicao" / "alcance.json")]) == 0
    rotas = json.loads((tmp_path / "medicao" / "alcance.json").read_text(encoding="utf-8"))
    assert set(rotas) == {"menu", "edicao", "planilha", "painel"} and rotas["menu"]["status"] == 200 and rotas["planilha"]["erro"] == "não respondeu"


def test_coletar_pela_linha_de_comando(tmp_path, monkeypatch, capsys):
    fonte = Fonte(tmp_path, residuos={"nao_responderam": [NORONHA]})
    monkeypatch.setattr(sinisa.rede, "pedir", fonte)
    monkeypatch.setattr(sinisa, "carregar_regras", lambda: fonte.regras)
    dtb = tmp_path / "ibge.json"
    dtb.write_text(json.dumps({"municipios": [{"codigo": c, "uf": u} for c, u in MUNICIPIOS.items()]}), encoding="utf-8")
    assert sinisa.main(["coletar", "--municipios", str(dtb), "--saida", str(tmp_path / "saida")]) == 0
    saida = capsys.readouterr().out
    assert "2025, residuos: 5 de 6 responderam, 1 não" in saida and "sinisa.parquet: 12 linhas" in saida
    fonte.paginas.clear()
    assert sinisa.main(["coletar", "--municipios", str(dtb), "--saida", str(tmp_path / "saida")]) == 1
    assert "::error title=SINISA, ErroDeContrato::" in capsys.readouterr().out


# --- Medição e workflow --------------------------------------------------------------------------------------------------------


def test_catalogo_e_o_que_a_medicao_achou():
    """Os totais, os casos acima do limite e os textos sem número do catálogo são os do resultado versionado."""
    for modulo, regra in REGRAS["modulos"].items():
        for ano, arquivo in regra["arquivos"].items():
            medido, oficial = MEDICAO["cobertura"][str(ano)][modulo], arquivo["oficial"]
            assert {c: medido["relatorio"][c] for c in ("municipios", "populacao")} == {c: oficial[c] for c in ("municipios", "populacao")}, (modulo, ano)
            na_planilha = oficial.get("na_planilha", oficial)
            assert (medido["responderam"], medido["populacao"]) == (na_planilha["municipios"], na_planilha["populacao"]), (modulo, ano)
        for m in regra["metricas"].values():
            for ano in regra["arquivos"]:
                assert MEDICAO["valores"][str(ano)][m["coluna"]]["acima_do_limite"] == m.get("acima_do_limite", {}).get(ano, []), (m["coluna"], ano)
    escritos = {t for por_coluna in MEDICAO["valores"].values() for v in por_coluna.values() for t in v["sem_numero"]} - {"vazio"}
    assert escritos == set(REGRAS["sem_valor"])


def test_resultado_da_medicao_nao_tem_contato():
    texto = json.dumps(MEDICAO, ensure_ascii=False)
    assert not re.search(r"[\w.]+@[\w.]+\.\w+", texto) and not re.search(r"\(\d{2}\)\s?\d{4,5}-\d{4}", texto) and not re.search(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", texto)


def _medir():
    spec = importlib.util.spec_from_file_location("medir_sinisa", RAIZ / "docs" / "medicoes" / "scripts" / "medir_sinisa.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _convertidas(medir, monkeypatch):
    lidos, original = [], medir.xlsx._valor
    monkeypatch.setattr(medir.xlsx, "_valor", lambda celula, textos: lidos.append(original(celula, textos)) or lidos[-1])
    return lidos


def test_medicao_ve_o_titulo_de_contato_em_planilha_sem_codigo_de_municipio(tmp_path, monkeypatch):
    """As consolidadas por estado e por prestador não têm código do IBGE: o cabeçalho delas acaba na linha dos códigos de coluna."""
    medir = _medir()
    planilha = xlsx_de_teste(tmp_path / "p.xlsx", {1: ["Título"], 5: ["Nome do Prestador", "E-mail", "a", "b", "c"], 6: ["CAD0005", "CAD0099", "IAG0001", "IAG0002", "IAG0003"],
                                                   7: [PESSOA, EMAIL, 1, 2, 3]}).read_bytes()
    lidos = _convertidas(medir, monkeypatch)
    primeira, titulos = medir.cabecalho(planilha)
    assert primeira == 7 and medir.identificacao(titulos) == ["E-mail", "Nome do Prestador"] and medir.colunas_de_contato(titulos) == ["E-mail"]
    sem_contato(" ".join(map(str, lidos)))
    # Sem nenhuma das duas marcas, a planilha é apontada, e não contada como limpa.
    assert medir.cabecalho(xlsx_de_teste(tmp_path / "q.xlsx", {1: ["Título"]}).read_bytes()) == (0, [])


def test_medicao_ve_contato_em_titulo_longo():
    medir = _medir()
    titulo = "Telefone de quem responde pelo serviço no município. " + "No caso de empresa terceirizada, informar o do próprio município. " * 3
    assert len(titulo) > 200 and medir.colunas_de_contato([[titulo]]) == [titulo] and medir.identificacao([[titulo]]) == [titulo]


def test_medicao_so_converte_as_colunas_que_usa(tmp_path, monkeypatch):
    """O link do plano e o nome do conselho têm código de coluna, como os indicadores."""
    medir = _medir()
    planilha = xlsx_de_teste(tmp_path / "g.xlsx", {1: ["Código IBGE", "UF", "Link", "Conselho", "Lei"], 2: [None, None, "OGM3010", "OGM3202", "OGM3001*"],
                                                   3: [RO, "RO", f"http://exemplo.org/{EMAIL}", PESSOA, "Sim"]}).read_bytes()
    lidos = _convertidas(medir, monkeypatch)
    assert medir.ler(planilha)["linhas"] == {RO: {"codigo": RO, "UF": "RO", "OGM3001": "Sim"}}
    sem_contato(" ".join(map(str, lidos)))


def test_medicao_achou_o_cabecalho_de_toda_planilha():
    assert MEDICAO["cabecalhos"] == {"planilhas": 85, "nao_localizados": []}
    assert MEDICAO["colunas_de_telefone_email_cpf_ou_responsavel_pelo_preenchimento"] == []


def test_medicao_no_runner_e_manual_so_le_e_nao_guarda_planilha():
    texto = (RAIZ / ".github" / "workflows" / "sinisa-medicao.yml").read_text(encoding="utf-8")
    w = yaml.safe_load(texto)
    assert w[True] == {"workflow_dispatch": None}                     # o YAML lê a chave "on" como true
    assert w["permissions"] == {"contents": "read"} and w["concurrency"] == {"group": "sinisa-medicao", "cancel-in-progress": False}
    (job,) = w["jobs"].values()
    assert job["runs-on"] == "ubuntu-latest" and "permissions" not in job and job["timeout-minutes"] <= 20
    comandos = "\n".join(p.get("run", "") for p in job["steps"])
    onde = [comandos.index(c) for c in ("pip install -r requirements.txt", "pipeline.sinisa alcance --saida build/medicao/alcance.json", "pipeline coletar --saida build/coleta",
                                        "pipeline.sinisa coletar --municipios build/coleta/ibge.json --saida build/sinisa\n")]
    assert onde == sorted(onde) and "/usr/bin/time -v" in comandos and "requirements-sih" not in texto
    for proibido in ("schedule:", "deploy-pages", "upload-pages", "git push", "gh release", "secrets.", "github.token", "continue-on-error", "${{", "actions/cache", "matrix",
                     ".xlsx", ".zip", "curl"):
        assert proibido not in texto, proibido
    (artefato,) = [p for p in job["steps"] if "upload-artifact" in p.get("uses", "")]
    assert artefato["if"] == "always()"
    assert artefato["with"]["path"].split() == ["build/medicao/alcance.json", "build/sinisa/sinisa.json", "build/sinisa/sinisa.parquet"]


def test_fora_a_medicao_nenhum_workflow_coleta_o_sinisa():
    for caminho in (RAIZ / ".github" / "workflows").glob("*.yml"):
        if caminho.name != "sinisa-medicao.yml":
            texto = caminho.read_text(encoding="utf-8")
            assert "pipeline.sinisa" not in texto and "build/sinisa" not in texto, caminho.name
