"""SINESP: nome de município e código do IBGE, vítimas e ocorrências que não se misturam, contrato, supressão com os dois motores, ataque ao
arquivo pronto e linha de comando. As planilhas são sintéticas, no formato das reais: nenhum teste usa rede."""
import ast
import copy
import importlib.util
import json
import re
import subprocess
import sys
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from conftest import xlsx_de_teste

from pipeline import rede, sinesp
from pipeline.contrato import ErroDeContrato

RAIZ = Path(__file__).resolve().parent.parent
REAIS = sinesp.carregar_regras()
MEDICAO = json.loads((RAIZ / "docs" / "medicoes" / "resultados" / "sinesp.json").read_text(encoding="utf-8"))
AGORA = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
SANTOS, BORA, SP, CAMPINAS = "3548500", "3507209", "3550308", "3509502"
ASSU, NATAL, NORONHA, RECIFE, DF, NOVO, UBIRATA = "2400208", "2408102", "2605459", "2611606", "5300108", "5101837", "5106240"
MUNICIPIOS = {SANTOS: ("SP", "Santos"), BORA: ("SP", "Borá"), SP: ("SP", "São Paulo"), CAMPINAS: ("SP", "Campinas"), ASSU: ("RN", "Assú"), NATAL: ("RN", "Natal"),
              NORONHA: ("PE", "Fernando de Noronha"), RECIFE: ("PE", "Recife"), DF: ("DF", "Brasília"), NOVO: ("MT", "Boa Esperança do Norte"), UBIRATA: ("MT", "Nova Ubiratã")}
ANOS = (2024, 2025)
HOMICIDIO, TENTATIVA, TRANSITO, RODOVIA, MANDADO = (REAIS["indicadores"][i]["evento"] for i in REAIS["indicadores"])
# O que acontece em janeiro de cada ano. Nos outros meses, zero.
POR_ANO = {SANTOS: 30, BORA: 1, SP: 80, CAMPINAS: 12, ASSU: 9, NATAL: 40, NORONHA: 0, RECIFE: 50, DF: 20, UBIRATA: 7}
CRIADA = "2026-12-17T23:28:35Z"

precisa_dos_motores = pytest.mark.skipif(any(importlib.util.find_spec(m) is None for m in ("numpy", "pandas", "scipy")), reason="precisa de requirements-sih.txt")


# --- A origem de mentira --------------------------------------------------------------------------------------


def linha(ano, mes, uf, municipio, evento, n, abrangencia="Estadual"):
    """Uma linha como a da origem: vítima com os três sexos e total_vitima; ocorrência em total; droga em total_peso."""
    conta = REAIS["eventos"][evento]["conta"]
    numeros = {"feminino": 0, "masculino": n, "nao_informado": 0, "total_vitima": n} if conta == "vitimas" else {sinesp.CONTA[conta]: n}
    return {"uf": uf, "municipio": municipio, "evento": evento, "data_referencia": (date(ano, mes, 1) - date(1899, 12, 30)).days, "abrangencia": abrangencia} | numeros


def linhas(ano):
    """Todos os municípios em todos os meses e nos cinco indicadores, Brasília em duas linhas por mês, e eventos que não entram."""
    saida = []
    for i in REAIS["indicadores"].values():
        for mes in range(1, 13):
            for codigo, n in POR_ANO.items():
                uf, nome = MUNICIPIOS[codigo]
                nome = "AÇU" if codigo == ASSU else nome.upper()
                saida += [linha(ano, mes, uf, nome, i["evento"], n if mes == 1 else 0, i["abrangencia"])] * (2 if codigo == DF else 1)
            saida.append(linha(ano, mes, "RN", "NÃO INFORMADO", i["evento"], 2 if mes == 1 else 0, i["abrangencia"]))
            saida.append(linha(ano, mes, "DF", "NÃO INFORMADO", i["evento"], 3 if mes == 1 else 0, i["abrangencia"]))
    saida += [linha(ano, 1, "SP", "SANTOS", "Feminicídio", 777), linha(ano, 1, "SP", "NÃO INFORMADO", "Estupro", 888), linha(ano, 1, "SP", "NÃO INFORMADO", "Furto de veículo", 999),
              linha(ano, 1, "SP", "NÃO INFORMADO", "Apreensão de Maconha", 12.75), linha(ano, 1, "SP", "SANTOS", MANDADO, 555, "Polícia Federal")]
    return saida


def planilha(pasta, linhas_, colunas=None, criada=CRIADA):
    colunas = colunas or REAIS["coleta"]["colunas"]
    caminho = xlsx_de_teste(pasta / "origem.xlsx", {1: colunas} | {i: [l.get(c) for c in colunas] for i, l in enumerate(linhas_, start=2)})
    if criada:
        with zipfile.ZipFile(caminho, "a") as z:
            z.writestr("docProps/core.xml", f'<cp:coreProperties><dcterms:created xsi:type="dcterms:W3CDTF">{criada}</dcterms:created></cp:coreProperties>')
    corpo = Path(caminho).read_bytes()
    Path(caminho).unlink()
    return corpo


def pequenas():
    """As regras para o país de onze municípios, em dois anos e sem o critério, que é do país inteiro."""
    regras = copy.deepcopy(REAIS)
    regras["coleta"]["anos"] = list(ANOS)
    regras["nomes_diferentes"] = {ASSU: REAIS["nomes_diferentes"][ASSU]}
    regras["supressao"]["criterio_publicacao"] = {"valor_oculto_pct_max": 100, "celulas_ocultas_pct_max": 100}
    for i in regras["indicadores"].values():
        # Brasília vem em duas linhas, e o sem município soma 5.
        i["oficial"]["brasil"] = {a: sum(POR_ANO.values()) + POR_ANO[DF] + 5 for a in ANOS}
    return regras


REGRAS = pequenas()


class Fonte:
    """A página do ministério e uma planilha por ano. `mexer(ano, linhas)` altera as linhas, ou devolve outras."""

    def __init__(self, pasta, mexer=None, anos=(2024, 2025, 2026), **opcoes):
        self.pedidos, self.pagina, self.corpos = [], "".join(f'<a href="x/bancovde-{a}.xlsx/@@download/file">' for a in anos).encode(), {}
        for ano in ANOS:
            todas = [dict(l) for l in linhas(ano)]
            self.corpos[REAIS["coleta"]["planilha"].format(ano=ano)] = planilha(pasta, (mexer and mexer(ano, todas)) or todas, **opcoes)
        self.corpos[REAIS["coleta"]["pagina"]] = self.pagina

    def __call__(self, url, **opcoes):
        self.pedidos.append(url)
        corpo = self.corpos.get(url)
        return rede.Resposta(404, {}, b"", 0.1) if corpo is None else rede.Resposta(200, {"Content-Length": str(len(corpo))}, corpo, 0.1)


def coletar(tmp_path, mexer=None, regras=REGRAS, municipios=MUNICIPIOS, nome="saida", **opcoes):
    fonte = Fonte(tmp_path, mexer, **opcoes)
    return sinesp.coletar(municipios, tmp_path / nome, regras, fonte, AGORA)


def ler(tmp_path, mexer=None, regras=REGRAS, municipios=MUNICIPIOS, ano=2025):
    """Só a leitura e o contrato de um ano: não precisa dos motores."""
    todas = [dict(l) for l in linhas(ano)]
    corpo = planilha(tmp_path, (mexer and mexer(todas)) or todas)
    return sinesp.ler(corpo, ano, regras, sinesp.Correspondencia(municipios, regras))


def recusa(tmp_path, mensagem, mexer=None, **opcoes):
    with pytest.raises(ErroDeContrato, match=mensagem) as erro:
        ler(tmp_path, mexer, **opcoes)
    return str(erro.value)


def achar(linhas_, evento=HOMICIDIO, municipio="SANTOS", mes=1):
    dia = (date(2025, mes, 1) - date(1899, 12, 30)).days
    return next(l for l in linhas_ if (l["evento"], l["municipio"], l["data_referencia"]) == (evento, municipio, dia))


def mudar(evento=HOMICIDIO, onde="SANTOS", mes=1, **campos):
    return lambda linhas_: achar(linhas_, evento, onde, mes).update(campos)


def coluna(tmp_path, arquivo, nome, nome_da_pasta="saida", **filtro):
    linhas_ = pq.read_table(tmp_path / nome_da_pasta / f"{arquivo}.parquet").to_pylist()
    return {l["codigo"]: l[nome] for l in linhas_ if all(l[c] == v for c, v in filtro.items())}


# --- Catálogo -------------------------------------------------------------------------------------------------


def test_catalogo_nao_manda_publicar_e_nem_aceita():
    assert REAIS["publicacao"] == {"site": False} and sinesp.publicar_no_site(REAIS) is False
    ligado = copy.deepcopy(REAIS)
    ligado["publicacao"]["site"] = True
    with pytest.raises(sinesp.ErroDeRegras, match="faltam as páginas, o ataque entre versões e a publicação isolada"):
        sinesp.validar(ligado)
    assert "sinesp" not in (RAIZ / "catalogo" / "catalogo.yaml").read_text(encoding="utf-8").lower()


def em(caminho, valor):
    def acao(regras):
        *pais, ultimo = caminho.split("/")
        for p in pais:
            regras = regras[p]
        regras[ultimo] = valor
    return acao


@pytest.mark.parametrize("estragar, mensagem", [
    (em("supressao/aplica", False), "supressao.aplica é true"),
    (em("supressao/k", 4), "supressao.k é um inteiro de 5 para cima"),
    (em("supressao/motores", ["intervalos"]), "os dois precisam dar zero"),
    (em("supressao/motivo_por_celula", True), "o motivo entrega a contagem"),
    (em("supressao/margens_supostas_conhecidas", ["uf"]), "são uf e brasil"),
    (em("supressao/recortes_medidos/por_mes", {"entra": True, "motivo": "x"}), "entra: false e o motivo"),
    (em("indicadores/mandados_cumpridos/tabela", "vitimas"), "ao menos um em cada tabela"),
    (em("indicadores/homicidio_doloso/tabela", "mandados"), "vítimas e ocorrências ficam em tabelas separadas"),
    (em("indicadores/homicidio_doloso/evento", "Estupro"), "um evento que venha por município"),
    (em("indicadores/homicidio_doloso/evento", TENTATIVA), "evento e abrangência repetidos"),
    (em("indicadores/homicidio_doloso/oficial", {"fonte": "x", "brasil": {}}), "o total do país em ao menos um dos anos"),
    (em("eventos/Estupro", {"conta": "pessoas", "lugar": "uf"}), "eventos: conta, uma de"),
    (em("coleta/anos", [2021, 2023]), "coleta.anos seguidos"),
    (em("coleta/ano_aberto", 2027), "ano_aberto logo depois do último"),
    (em("coleta/desvio_maximo_do_oficial_pct", 20), "de 0 a 5"),
    (em("nomes_diferentes", {"2400208": {"sinesp": "ASSU", "ibge": "Assú"}}), "dois nomes que diferem de fato"),
    (em("nomes_diferentes", {2400208: {"sinesp": "AÇU", "ibge": "Assú"}}), "7 dígitos entre aspas"),
    (em("nomes_diferentes", {"2400208": {"sinesp": "AÇU", "ibge": "Assú"}, "2401206": {"sinesp": "ACU", "ibge": "Arez"}}), "o mesmo nome do SINESP em dois municípios"),
    (em("fora_da_origem", {"5101837": ""}), "fora_da_origem"),
    (em("base/licenca", {"id": "x"}), "id e atribuicao"),
    (em("superficie/pasta", "/dados"), "superficie só aceita pasta"),
    (em("ressalvas", []), "ressalvas")])
def test_catalogo_que_se_contradiz_nao_valida(estragar, mensagem):
    regras = copy.deepcopy(REAIS)
    estragar(regras)
    with pytest.raises(sinesp.ErroDeRegras, match=mensagem):
        sinesp.validar(regras)


# --- Do nome ao código do IBGE --------------------------------------------------------------------------------


def test_nome_vira_codigo_sem_acento_e_so_na_mesma_uf():
    c = sinesp.Correspondencia(MUNICIPIOS, REGRAS)
    assert [c.achar(*x) for x in (("SP", "SAO  PAULO"), ("SP", "BORÁ"), ("RN", "AÇU"), ("PE", "FERNANDO DE NORONHA"))] == [SP, BORA, ASSU, NORONHA]
    # O nome certo na UF errada, um pedaço do nome, um erro de letra e o nome da DTB onde há exceção: nada disso é adivinhado.
    assert [c.achar(*x) for x in (("RJ", "SANTOS"), ("SP", "SANTO"), ("SP", "SANTTOS"), ("RN", "ASSÚ"), ("MT", "BOA ESPERANÇA DO NORTE"))] == [None] * 5
    assert c.esperados == set(MUNICIPIOS) - {NOVO}


@pytest.mark.parametrize("municipio, mensagem", [
    ("SANTTOS", "nome que não é da DTB nem de nomes_diferentes: .*SANTTOS, SP"),
    ("BOA ESPERANÇA DO NORTE", "nome que não é da DTB"),
    ("", "nome que não é da DTB"),
    (3548500, "linha sem nome de município"),
    (None, "linha sem nome de município")])
def test_nome_desconhecido_reprova(tmp_path, municipio, mensagem):
    recusa(tmp_path, mensagem, mudar(municipio=municipio))


def test_municipio_que_o_catalogo_diz_que_nao_aparece_reprova_se_aparecer(tmp_path):
    recusa(tmp_path, "município que fora_da_origem diz que não aparece: .*BOA ESPERANÇA DO NORTE, MT", mudar(municipio="BOA ESPERANÇA DO NORTE", uf="MT"))


def test_nome_ambiguo_ou_excecao_que_nao_vale_mais_reprova():
    with pytest.raises(ErroDeContrato, match="dois municípios com o mesmo nome na mesma UF: 1 .*SANTOS, SP"):
        sinesp.Correspondencia(MUNICIPIOS | {"3599999": ("SP", "SANTOS")}, REGRAS)
    # A exceção não pode apontar para um nome que é de outro município.
    with pytest.raises(ErroDeContrato, match="dois municípios com o mesmo nome na mesma UF"):
        sinesp.Correspondencia(MUNICIPIOS | {"2499999": ("RN", "Açu")}, REGRAS)
    with pytest.raises(ErroDeContrato, match="nomes_diferentes não tem mais o nome da DTB"):
        sinesp.Correspondencia(MUNICIPIOS | {ASSU: ("RN", "Açu")}, REGRAS)
    with pytest.raises(ErroDeContrato, match=f"código do catálogo fora da DTB: 1 .*{NOVO}"):
        sinesp.Correspondencia({c: m for c, m in MUNICIPIOS.items() if c != NOVO}, REGRAS)


def test_nome_da_dtb_onde_a_origem_escrevia_outro_reprova(tmp_path):
    def corrigir(linhas_):
        for l in linhas_:
            l["municipio"] = "ASSÚ" if l["municipio"] == "AÇU" else l["municipio"]
    recusa(tmp_path, "nome que não é da DTB nem de nomes_diferentes.*ASSÚ, RN", corrigir)


@precisa_dos_motores
def test_cada_municipio_da_origem_tem_linha_e_o_que_ela_nao_traz_nao_tem(tmp_path):
    resumo = coletar(tmp_path)
    codigos = coluna(tmp_path, "vitimas", "homicidio_doloso")
    assert set(codigos) == set(MUNICIPIOS) - {NOVO} == set(coluna(tmp_path, "mandados", "mandados_cumpridos", ano=2025))
    assert codigos[NORONHA] == 0 and pq.read_table(tmp_path / "saida" / "vitimas.parquet").schema.field("codigo").type == pa.string()
    assert resumo["correspondencia"]["municipios"] == 10 and resumo["correspondencia"]["pelo_nome"] == 9 and NOVO in resumo["correspondencia"]["fora_da_origem"]


# --- Vítimas e ocorrências ------------------------------------------------------------------------------------


@pytest.mark.parametrize("mexer, mensagem", [
    (mudar(total=30), "número fora de total_vitima, onde o evento conta vitimas"),
    (mudar(total_vitima=None, total=30), "número fora de total_vitima"),
    (mudar(MANDADO, total_vitima=30), "número fora de total, onde o evento conta ocorrencias"),
    (mudar(MANDADO, feminino=1), "número fora de total, onde o evento conta ocorrencias"),
    (mudar(MANDADO, total_peso=1.5), "número fora de total, onde"),
    (mudar(total_vitima=None), "vítimas sem total"),
    (mudar(total_vitima=-1), "total_vitima que não é contagem"),
    (mudar(total_vitima=30.5), "total_vitima que não é contagem"),
    (mudar(total_vitima="30"), "total_vitima que não é contagem"),
    (mudar(total_vitima=True, masculino=1), "total_vitima que não é contagem"),
    (mudar(MANDADO, total=-3), "total que não é contagem"),
    (mudar(masculino="x"), "sexo que não é contagem"),
    (mudar(masculino=29), "sexos que não somam o total"),
    (mudar(masculino=31, feminino=None, nao_informado=None), "sexos que não somam o total"),
    (mudar(feminino=None, masculino=None, nao_informado=None), "vítimas sem nenhum dos campos de sexo"),
    (mudar(faixa_etaria="Maior de Idade"), "agente, arma ou faixa etária em evento que não tinha")])
def test_numero_na_coluna_errada_ou_que_nao_e_contagem_reprova_sem_dizer_qual(tmp_path, mexer, mensagem):
    texto = recusa(tmp_path, mensagem, mexer)
    # A mensagem aponta a linha, e nunca a contagem.
    assert "linha " in texto and "SANTOS, SP" in texto and not re.search(r"\b(29|30|31|30\.5)\b", texto)


def test_sexo_incompleto_vale_enquanto_nao_passa_do_total(tmp_path):
    lidos = ler(tmp_path, mudar(masculino=29, feminino=None))
    assert lidos["homicidio_doloso"].contagem[SANTOS] == 30


@precisa_dos_motores
def test_vitimas_e_mandados_ficam_em_arquivos_separados_e_nenhum_evento_se_soma(tmp_path):
    coletar(tmp_path)
    vitimas, mandados = (pq.read_table(tmp_path / "saida" / f"{n}.parquet") for n in ("vitimas", "mandados"))
    assert vitimas.column_names == ["codigo", "ano_inicial", "ano_final", "homicidio_doloso", "tentativa_homicidio", "morte_transito", "morte_transito_rodovia_federal"]
    assert mandados.column_names == ["codigo", "ano", "mandados_cumpridos", "meses_sem_dado"]
    # Santos: 30 por ano em cada um. Nem o feminicídio, nem o mandado da Polícia Federal, nem a soma do estado com a rodovia federal aparecem.
    assert {coluna(tmp_path, "vitimas", c)[SANTOS] for c in vitimas.column_names[3:]} == {60} and coluna(tmp_path, "mandados", "mandados_cumpridos", ano=2025)[SANTOS] == 30
    assert set(vitimas["ano_inicial"].to_pylist()) == {2024} and set(vitimas["ano_final"].to_pylist()) == {2025}


@pytest.mark.parametrize("mexer, mensagem", [
    (lambda l: achar(l).update(evento="Homicídio"), "evento ou abrangência que o catálogo não conhece"),
    (mudar(abrangencia="Municipal"), "evento ou abrangência que o catálogo não conhece"),
    (mudar(uf="XX"), "UF que não existe"),
    (mudar(data_referencia=45300), "data que não é o primeiro dia de um mês de 2025"),
    (mudar(data_referencia=45292), "data que não é o primeiro dia de um mês de 2025"),
    (mudar("Estupro", "NÃO INFORMADO", municipio="SANTOS"), "evento que só vinha por UF com nome de município")])
def test_linha_que_o_catalogo_nao_descreve_reprova(tmp_path, mexer, mensagem):
    recusa(tmp_path, mensagem, mexer)


# --- Cobertura ------------------------------------------------------------------------------------------------


def test_municipio_que_falta_num_mes_ou_se_repete_reprova(tmp_path):
    recusa(tmp_path, f"homicidio_doloso .*município sem linha: 1 .*{SANTOS} no mês 7", lambda l: l.remove(achar(l, mes=7)))
    recusa(tmp_path, f"município repetido no mesmo mês: 1 .*{SANTOS} no mês 1", lambda l: l.append(dict(achar(l))))


def test_so_a_tentativa_de_homicidio_soma_duas_linhas_do_mes(tmp_path):
    lidos = ler(tmp_path, lambda l: l.append(dict(achar(l, TENTATIVA))))
    assert lidos["tentativa_homicidio"].contagem[SANTOS] == 60 and lidos["homicidio_doloso"].contagem[SANTOS] == 30


def test_brasilia_soma_as_linhas_dela_e_o_que_veio_sem_municipio_no_df(tmp_path):
    lidos = ler(tmp_path)
    assert lidos["homicidio_doloso"].contagem[DF] == 2 * 20 + 3 and "5300000" not in lidos["homicidio_doloso"].contagem
    assert lidos["homicidio_doloso"].contagem["2400000"] == 2


def em_branco(linhas_, evento, uf, meses, nomes=None):
    for l in linhas_:
        if l["evento"] == evento and l["uf"] == uf and (nomes is None or l["municipio"] in nomes) and l["data_referencia"] in {(date(2025, m, 1) - date(1899, 12, 30)).days for m in meses}:
            l.update(dict.fromkeys(("feminino", "masculino", "nao_informado")) | ({"total_vitima": 0} if evento != MANDADO else {"total": None}))


def test_uf_inteira_em_branco_nao_passa_por_zero(tmp_path):
    # Um mês, como Rondônia em 2024, o catálogo aceita. Dois, não.
    lidos = ler(tmp_path, lambda l: em_branco(l, HOMICIDIO, "PE", [5]))
    assert sinesp.meses_da_uf_em_branco(lidos["homicidio_doloso"], sinesp.Correspondencia(MUNICIPIOS, REGRAS)) == {"PE": 1}
    recusa(tmp_path, "homicidio_doloso: PE em branco em 2 meses. A UF pode não ter informado", lambda l: em_branco(l, HOMICIDIO, "PE", [5, 6]))
    # Um município só, com os outros da UF informados, é o zero que a origem escreve.
    assert ler(tmp_path, lambda l: em_branco(l, HOMICIDIO, "PE", range(1, 13), {"FERNANDO DE NORONHA"}))["homicidio_doloso"].contagem[NORONHA] == 0


@precisa_dos_motores
def test_mes_sem_mandado_na_origem_e_marcado_e_o_ano_sem_dado_nao_se_confunde_com_oculto(tmp_path):
    def mexer(ano, l):
        if ano == 2025:
            em_branco(l, MANDADO, "SP", range(1, 13), {"SANTOS"})
            em_branco(l, MANDADO, "SP", [3, 4], {"SÃO PAULO"})
    regras = copy.deepcopy(REGRAS)
    regras["indicadores"]["mandados_cumpridos"]["oficial"]["brasil"] = {2024: REGRAS["indicadores"]["mandados_cumpridos"]["oficial"]["brasil"][2024]}
    resumo = coletar(tmp_path, mexer, regras)
    valores, meses = (coluna(tmp_path, "mandados", c, ano=2025) for c in ("mandados_cumpridos", "meses_sem_dado"))
    assert (valores[SANTOS], meses[SANTOS]) == (None, 12) and (valores[SP], meses[SP]) == (80, 2)
    # Borá é a pequena: nula, e com os doze meses informados.
    assert (valores[BORA], meses[BORA]) == (None, 0) and coluna(tmp_path, "mandados", "meses_sem_dado", ano=2024)[SANTOS] == 0
    assert resumo["indicadores"]["mandados_cumpridos"]["municipios_sem_dado"] == {"2024": {"o_ano_inteiro": 0, "parte_do_ano": 0}, "2025": {"o_ano_inteiro": 1, "parte_do_ano": 1}}
    regras["coleta"]["maximo_municipios_com_mes_sem_dado"] = 1
    with pytest.raises(ErroDeContrato, match="2 municípios com mês sem dado, e o catálogo aceita 1"):
        coletar(tmp_path, mexer, regras)


# --- Supressão e ataque ---------------------------------------------------------------------------------------


@precisa_dos_motores
def test_contagem_pequena_some_com_uma_vizinha_e_o_zero_fica(tmp_path):
    resumo = coletar(tmp_path)
    for indicador in ("homicidio_doloso", "morte_transito_rodovia_federal"):
        v = coluna(tmp_path, "vitimas", indicador)
        # Borá teve 2 em dois anos. Sozinha oculta em São Paulo, sairia do total da UF: a menor vizinha some junto.
        assert v[BORA] is None and v[CAMPINAS] is None and v[SANTOS] == 60 and v[NORONHA] == 0 and v[RECIFE] == 100 and v[DF] == 86
        # No Rio Grande do Norte, a pequena é a que veio sem município, 4 em dois anos: quem some junto é Assú.
        assert v[ASSU] is None and v[NATAL] == 80
        (periodo,) = resumo["indicadores"][indicador]["periodos"].values()
        assert periodo["sem_municipio"] == {"RN": None} and periodo["ataque_ao_arquivo_pronto"] == {"intervalos": 0, "programacao_linear": 0}
        assert periodo["supressao"]["motores"].keys() == {"intervalos", "programacao_linear"}
    # A tabela não diz o motivo de nenhuma nula, e o resumo não repete nenhuma contagem escondida.
    assert '"24"' not in json.dumps(resumo) and "2400000" not in json.dumps(resumo)


VERDADE = {SANTOS: 60, BORA: 2, SP: 160, CAMPINAS: 24, "3500000": 0}
UFS = dict.fromkeys(VERDADE, "SP")


def pronta(**valores):
    v = {SANTOS: 60, BORA: None, SP: 160, CAMPINAS: None} | valores
    return pa.table({"codigo": list(v), "homicidio_doloso": pa.array(list(v.values()), pa.int32())})


@precisa_dos_motores
def test_o_ataque_le_a_tabela_pronta_e_nao_confia_na_supressao():
    atacar = lambda tabela, sem_municipio={}, verdade=VERDADE: sinesp.atacar(tabela, "homicidio_doloso", None, sem_municipio, verdade, UFS, 5, "x")
    assert atacar(pronta()) == {"intervalos": 0, "programacao_linear": 0}
    with pytest.raises(sinesp.ErroDeDeducao, match="à vista com contagem de 1 a 4"):
        atacar(pronta(**{BORA: 2}))
    # Sem a vizinha, a pequena é o total da UF menos as outras.
    with pytest.raises(sinesp.ErroDeDeducao, match="'intervalos': 1, 'programacao_linear': 1"):
        atacar(pronta(**{CAMPINAS: 24}))
    # E o número sem município, se sair em sinesp.json, também entrega.
    com_sem_municipio = VERDADE | {"3500000": 3, CAMPINAS: 24, BORA: 20}
    with pytest.raises(sinesp.ErroDeDeducao, match="à vista com contagem de 1 a 4"):
        atacar(pronta(**{BORA: 20}), {"3500000": 3}, com_sem_municipio)
    with pytest.raises(sinesp.ErroDeDeducao, match="deduziu célula oculta"):
        atacar(pronta(**{BORA: 20, CAMPINAS: 24}), {"3500000": None}, com_sem_municipio)


@precisa_dos_motores
def test_municipio_marcado_sem_dado_com_contagem_no_total_reprova_o_ataque():
    tabela = pa.table({"codigo": [SANTOS, SP], "ano": [2025, 2025], "mandados_cumpridos": pa.array([None, 160], pa.int32()), "meses_sem_dado": [12, 0]})
    assert sinesp.do_arquivo(tabela, "mandados_cumpridos", 2025) == {SP: 160}
    with pytest.raises(sinesp.ErroDeDeducao, match="marcado.s. como sem dado"):
        sinesp.atacar(tabela, "mandados_cumpridos", 2025, {}, {SANTOS: 3, SP: 160}, {SANTOS: "SP", SP: "SP"}, 5, "x")


@precisa_dos_motores
def test_deducao_que_nao_chega_a_zero_ou_esconde_demais_nao_grava_nada(tmp_path, monkeypatch):
    from pipeline import educacao
    (tmp_path / "saida").mkdir()
    (tmp_path / "saida" / "sinesp.json").write_text("versão anterior", encoding="utf-8")
    apertado = copy.deepcopy(REGRAS)
    apertado["supressao"]["criterio_publicacao"] = REAIS["supressao"]["criterio_publicacao"]
    with pytest.raises(sinesp.ErroDeDeducao, match="homicidio_doloso de 2024-2025: pct_valor_oculto de .*, acima de 5"):
        coletar(tmp_path, regras=apertado)

    def nao_chega(*a):
        raise educacao.ErroDeDeducao("o teste de dedução não chegou a zero")
    monkeypatch.setattr(educacao, "suprimir_ate_passar", nao_chega)
    with pytest.raises(sinesp.ErroDeDeducao, match="não chegou a zero"):
        coletar(tmp_path)
    assert [p.name for p in (tmp_path / "saida").iterdir()] == ["sinesp.json"] and (tmp_path / "saida" / "sinesp.json").read_text(encoding="utf-8") == "versão anterior"


@pytest.mark.parametrize("falta", ["scipy.optimize", "numpy", "pandas"])
def test_sem_um_dos_motores_para_antes_de_pedir_qualquer_coisa(tmp_path, monkeypatch, falta):
    monkeypatch.setitem(sys.modules, falta, None)
    fonte = Fonte(tmp_path)
    with pytest.raises(sinesp.ErroDeDeducao, match="precisam de requirements-sih.txt"):
        sinesp.coletar(MUNICIPIOS, tmp_path / "saida", REGRAS, fonte)
    assert fonte.pedidos == [] and not (tmp_path / "saida").exists()


# --- Origem ---------------------------------------------------------------------------------------------------


@precisa_dos_motores
def test_total_do_pais_longe_do_oficial_reprova(tmp_path):
    def dobrar(ano, l):
        for x in l:
            if x["evento"] == RODOVIA and x["municipio"] == "SÃO PAULO" and x["total_vitima"]:
                x.update(total_vitima=160, masculino=160)
    with pytest.raises(ErroDeContrato, match="morte_transito_rodovia_federal: .*Anuário Estatístico da PRF 2025.*aceita 2%"):
        coletar(tmp_path, dobrar)
    assert not (tmp_path / "saida").exists()


def test_pagina_com_ano_novo_ou_sem_uma_planilha_para_antes_de_baixar(tmp_path):
    with pytest.raises(ErroDeContrato, match="há planilha de 2027, e 2026 já fechou.*sem deslizar o período"):
        sinesp.conferir_pagina(Fonte(tmp_path, anos=(2024, 2025, 2026, 2027)).pagina, REGRAS)
    with pytest.raises(ErroDeContrato, match=r"não aponta mais para a planilha de \[2024\]"):
        sinesp.conferir_pagina(Fonte(tmp_path, anos=(2025, 2026)).pagina, REGRAS)


@precisa_dos_motores
def test_planilha_ausente_estragada_ou_sem_data_reprova(tmp_path):
    fonte = Fonte(tmp_path)
    url = REAIS["coleta"]["planilha"].format(ano=2025)
    inteira = fonte.corpos[url]
    for corpo, mensagem in ((None, "HTTP 404"), (b"<html>manutencao</html>", "a planilha não abre"), (inteira[:-300], "a planilha não abre"),
                            (planilha(tmp_path, linhas(2025), criada=None), "a planilha não abre"), (planilha(tmp_path, linhas(2025), criada="ontem"), "sem a data em que foi gerada")):
        fonte.corpos[url] = corpo
        with pytest.raises(ErroDeContrato, match=mensagem):
            sinesp.coletar(MUNICIPIOS, tmp_path / "saida", REGRAS, fonte)
    assert not (tmp_path / "saida").exists()


@pytest.mark.parametrize("criada, lida", [(CRIADA, CRIADA), ("2026-12-17T23:28:35.123Z", CRIADA), ("2026-12-17T20:28:35-03:00", CRIADA),
                                          ("2026-12-17T23:28:35", None), ("2026-13-45T00:00:00Z", None), (" ", None)])
def test_data_da_planilha_aceita_fracao_e_fuso_e_sai_em_utc(tmp_path, criada, lida):
    corpo = planilha(tmp_path, [], criada=criada)
    if lida:
        assert sinesp.abrir(corpo, "x") == lida
    else:
        with pytest.raises(ErroDeContrato, match="sem a data em que foi gerada"):
            sinesp.abrir(corpo, "x")


def test_cabecalho_trocado_reprova(tmp_path):
    colunas, c = REAIS["coleta"]["colunas"], sinesp.Correspondencia(MUNICIPIOS, REGRAS)
    for trocadas in (colunas[:-1], [*colunas, "codigo_ibge"], [colunas[1], colunas[0], *colunas[2:]], ["UF", *colunas[1:]]):
        with pytest.raises(ErroDeContrato, match="o cabeçalho mudou"):
            sinesp.ler(planilha(tmp_path, linhas(2025), trocadas), 2025, REGRAS, c)


# --- Arquivos -------------------------------------------------------------------------------------------------


@precisa_dos_motores
def test_arquivos_repetiveis_sem_compressao_e_descritos(tmp_path):
    resumo = coletar(tmp_path)
    ao_contrario = coletar(tmp_path, lambda ano, l: l[::-1], nome="outra")
    assert resumo["arquivos"] == ao_contrario["arquivos"] and set(resumo["arquivos"]) == {"vitimas.parquet", "mandados.parquet"}
    for nome, item in resumo["arquivos"].items():
        corpo = (tmp_path / "saida" / nome).read_bytes()
        assert item["bytes"] == len(corpo) and item["sha256"] == rede.sha256(corpo)
        assert pq.ParquetFile(tmp_path / "saida" / nome).metadata.row_group(0).column(0).compression == "UNCOMPRESSED"
    gravado = json.loads((tmp_path / "saida" / "sinesp.json").read_text(encoding="utf-8"))
    assert gravado == json.loads(json.dumps(resumo)) and gravado["publicacao"] == {"site": False} and gravado["coletado_em"] == "2026-12-26T12:00:00Z"
    assert gravado["base"]["licenca"]["id"] == "nao-declarada-na-planilha" and gravado["supressao"]["k"] == 5 and len(gravado["ressalvas"]) == len(REAIS["ressalvas"])
    assert gravado["fontes"]["2025"]["gerada_em"] == CRIADA and set(gravado["fontes"]) == {"2024", "2025"}
    assert gravado["indicadores"]["mandados_cumpridos"]["oficial"]["anos"]["2025"]["desvio_pct"] == 0


@precisa_dos_motores
def test_arquivo_acima_do_limite_reprova_sem_gravar(tmp_path):
    regras = copy.deepcopy(REGRAS)
    regras["superficie"]["maximo_bytes_por_arquivo"] = 100
    with pytest.raises(ErroDeContrato, match="acima do limite de 100"):
        coletar(tmp_path, regras=regras)
    assert not (tmp_path / "saida").exists()


# --- Linha de comando e dependências --------------------------------------------------------------------------


def test_publicacao_diz_false_e_erro_de_regra_vai_para_stderr(tmp_path, monkeypatch, capsys):
    assert sinesp.main(["publicacao"]) == 0
    assert capsys.readouterr().out == "publicar=false\n"
    ruim = tmp_path / "sinesp.yaml"
    ruim.write_text((RAIZ / "catalogo" / "sinesp.yaml").read_text(encoding="utf-8").replace("{ site: false }", "{ site: true }"), encoding="utf-8")
    monkeypatch.setattr(sinesp, "CATALOGO", ruim)
    assert sinesp.main(["publicacao"]) == 1
    saida = capsys.readouterr()
    assert saida.out == "" and "ainda não pode ser true" in saida.err


def test_alcance_nunca_termina_com_erro(tmp_path, monkeypatch):
    def pedir(url, **opcoes):
        if "bancovde" in url:
            assert opcoes["cabecalhos"] == {"Range": "bytes=0-1023"}
            raise rede.ErroDeRede("não respondeu")
        return rede.Resposta(200, {}, b"x", 0.25)
    monkeypatch.setattr(sinesp.rede, "pedir", pedir)
    assert sinesp.main(["alcance", "--saida", str(tmp_path / "medicao" / "alcance.json")]) == 0
    rotas = json.loads((tmp_path / "medicao" / "alcance.json").read_text(encoding="utf-8"))
    assert set(rotas) == {"pagina", "planilha", "mapa"} and rotas["pagina"]["status"] == 200 and rotas["planilha"]["erro"] == "não respondeu"
    assert sinesp.ROTAS["pagina"][0] == REAIS["coleta"]["pagina"] and sinesp.ROTAS["planilha"][0] == REAIS["coleta"]["planilha"].format(ano=2025)


@precisa_dos_motores
def test_coletar_pela_linha_de_comando(tmp_path, monkeypatch, capsys):
    fonte = Fonte(tmp_path)
    monkeypatch.setattr(sinesp.rede, "pedir", fonte)
    monkeypatch.setattr(sinesp, "carregar_regras", lambda: REGRAS)
    dtb = tmp_path / "ibge.json"
    dtb.write_text(json.dumps({"municipios": [{"codigo": c, "uf": uf, "nome": nome} for c, (uf, nome) in MUNICIPIOS.items()]}), encoding="utf-8")
    comando = ["coletar", "--municipios", str(dtb), "--saida", str(tmp_path / "saida")]
    assert sinesp.main(comando) == 0
    saida = capsys.readouterr().out
    assert "dedução: zero nos dois motores" in saida and "vitimas.parquet: 10 linhas" in saida and "mandados.parquet: 20 linhas" in saida
    fonte.corpos.clear()
    assert sinesp.main(comando) == 1
    assert "::error title=SINESP, ErroDeContrato::" in capsys.readouterr().out


def test_no_topo_so_o_que_esta_em_requirements():
    modulo, importados = ast.parse((RAIZ / "pipeline" / "sinesp.py").read_text(encoding="utf-8")), set()
    for no in modulo.body:
        if isinstance(no, ast.Import):
            importados |= {a.name.split(".")[0] for a in no.names}
        elif isinstance(no, ast.ImportFrom) and not no.level:
            importados.add(no.module.split(".")[0])
        elif isinstance(no, ast.ImportFrom):
            assert {no.module, *(a.name for a in no.names)}.isdisjoint({"dbf_reader", "supressao", "deducao", "deducao_lp", "educacao"})
    assert importados - set(sys.stdlib_module_names) == {"pyarrow", "yaml"}


def test_alcance_e_publicacao_rodam_sem_as_dependencias_do_sih(tmp_path):
    codigo = f"""
import sys
class Falta:
    def find_spec(self, nome, *resto):
        if nome.split(".")[0] in ("numpy", "pandas", "scipy", "datasus_dbc", "duckdb"):
            raise ModuleNotFoundError(nome, name=nome)
sys.meta_path.insert(0, Falta())
from pipeline import rede, sinesp
sinesp.rede.pedir = lambda url, **o: rede.Resposta(200, {{}}, b"", 0.1)
assert sinesp.main(["publicacao"]) == 0 and sinesp.main(["alcance", "--saida", {str(tmp_path / "a.json")!r}]) == 0
assert sinesp.main(["coletar", "--municipios", {str(tmp_path / "ibge.json")!r}, "--saida", {str(tmp_path / "s")!r}]) == 1
"""
    (tmp_path / "ibge.json").write_text(json.dumps({"municipios": [{"codigo": SANTOS, "uf": "SP", "nome": "Santos"}]}), encoding="utf-8")
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", codigo], cwd=RAIZ, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    assert "publicar=false" in r.stdout and "ErroDeDeducao::SINESP: falta" in r.stdout and "requirements-sih.txt" in r.stdout and not (tmp_path / "s").exists()


# --- Medição e workflow ---------------------------------------------------------------------------------------


def test_correspondencia_medida_cobre_a_dtb_sem_ambiguidade():
    m = MEDICAO["municipios"]
    assert m["na_dtb"] == 5571 and m["pares_na_origem"] == 5570 and m["achados_pelo_nome"] + m["achados_por_excecao"] == 5570 and set(m["por_ano"].values()) == {5570} and len(m["por_ano"]) == 12
    assert m["sem_codigo"] == [] and m["dois_nomes_no_mesmo_codigo"] == m["nomes_repetidos_na_mesma_uf_da_dtb"] == 0
    assert m["da_dtb_fora_da_origem"] == sorted(REAIS["fora_da_origem"]) == [NOVO]
    assert {e["codigo"]: {"sinesp": e["nome_sinesp"], "ibge": e["nome_ibge"]} for e in m["excecoes"]} == REAIS["nomes_diferentes"]


def test_catalogo_descreve_os_eventos_que_a_medicao_achou():
    medidos = {}
    for chave, e in MEDICAO["eventos"].items():
        medidos.setdefault(chave.rsplit(" | ", 1)[0], []).append(e)
    assert set(medidos) == set(REAIS["eventos"])
    for evento, partes in medidos.items():
        regra = REAIS["eventos"][evento]
        assert {c for p in partes for c in p["conta"]} == {sinesp.CONTA[regra["conta"]]}, evento
        assert any(p["municipal"] for p in partes) == (regra["lugar"] == "municipio"), evento
    assert all(f["contas"] == {"negativas_ou_quebradas": 0, "sexo_completo_que_nao_soma_o_total": 0, "sexo_passa_do_total": 0} for f in MEDICAO["planilhas"].values())


def chave_medida(indicador):
    i = REAIS["indicadores"][indicador]
    return f"{i['evento']} | {i['abrangencia']}"


def test_so_entra_na_tabela_o_que_passa_no_criterio_e_nos_dois_motores():
    sup, limites = MEDICAO["supressao"], REAIS["supressao"]["criterio_publicacao"]
    assert MEDICAO["criterio"] == limites and MEDICAO["k"] == REAIS["supressao"]["k"]
    for indicador, i in REAIS["indicadores"].items():
        forma, periodos = ("cinco_anos", ["2021-2025"]) if i["tabela"] == "vitimas" else ("por_ano", [str(a) for a in REAIS["coleta"]["anos"]])
        for p in periodos:
            m = sup[chave_medida(indicador)][forma][p]
            assert m["passa"] and m["motores"]["intervalos"] == m["motores"]["programacao_linear"] == m["motores"]["totais_que_teriam_de_sumir"] == 0
            assert m["pct_celulas_ocultas"] <= limites["celulas_ocultas_pct_max"] and m["pct_valor_oculto"] <= limites["valor_oculto_pct_max"]
    entram = {chave_medida(i) for i in REAIS["indicadores"]}
    for evento, formas in sup.items():
        assert not any(m["passa"] for f in ("por_mes", "cinco_anos_por_sexo") for m in formas.get(f, {}).values()), evento
        assert evento == chave_medida("mandados_cumpridos") or not any(m["passa"] for m in formas["por_ano"].values()), evento
        assert evento in entram or not formas["cinco_anos"]["2021-2025"]["passa"], evento


def test_catalogo_diz_o_que_cada_recorte_medido_esconde():
    texto = {n: r["motivo"] for n, r in REAIS["supressao"]["recortes_medidos"].items()}
    pt = lambda n: f"{n:.1f}".replace(".", ",")
    faixa = lambda medidas, campo: f"{pt(min(m[campo] for m in medidas))}% a {pt(max(m[campo] for m in medidas))}%"
    vitimas = [chave_medida(i) for i in REAIS["indicadores"] if REAIS["indicadores"][i]["tabela"] == "vitimas"]
    for evento in vitimas:
        anos = MEDICAO["supressao"][evento]["por_ano"].values()
        assert faixa(anos, "pct_celulas_ocultas") in texto["vitimas_por_ano"] and faixa(anos, "pct_valor_oculto") in texto["vitimas_por_ano"], evento
    por_sexo = [m for e in vitimas for m in MEDICAO["supressao"][e]["cinco_anos_por_sexo"].values()]
    assert faixa(por_sexo, "pct_celulas_ocultas") in texto["por_sexo"] and faixa(por_sexo, "pct_valor_oculto") in texto["por_sexo"]
    por_mes = [m["2025"] for m in (e["por_mes"] for e in MEDICAO["supressao"].values())]
    for campo in ("pct_celulas_ocultas", "pct_valor_oculto"):
        assert all(f"{pt(f(m[campo] for m in por_mes))}%" in texto["por_mes"] for f in (min, max)), campo
    for recorte, evento in (("suicidio", "Suicídio"), ("mortes_a_esclarecer", "Mortes a esclarecer (sem indício de crime)"), ("feminicidio", "Feminicídio"), ("feminicidio", "Tentativa de feminicídio"),
                            ("latrocinio_e_lesao_seguida_de_morte", "Roubo seguido de morte (latrocínio)"), ("latrocinio_e_lesao_seguida_de_morte", "Lesão corporal seguida de morte")):
        m = MEDICAO["supressao"][f"{evento} | Estadual"]["cinco_anos"]["2021-2025"]
        assert f"{pt(m['pct_celulas_ocultas'])}%" in texto[recorte] and f"{pt(m['pct_valor_oculto'])}%" in texto[recorte], evento


def test_totais_oficiais_do_catalogo_sao_os_da_medicao():
    for indicador, i in REAIS["indicadores"].items():
        medido = MEDICAO["oficial"]["prf"]["anos"] if "PRF" in i["oficial"]["fonte"] else MEDICAO["oficial"]["mapa"]["eventos"][i["evento"]]
        assert {str(a): n for a, n in i["oficial"]["brasil"].items()} == {a: m["publicado"] for a, m in medido.items()}
        assert max(abs(m["planilha"] - m["publicado"]) / m["publicado"] for m in medido.values()) * 100 <= REAIS["coleta"]["desvio_maximo_do_oficial_pct"], indicador


def test_parquets_sao_iguais_a_uma_segunda_leitura_da_origem():
    conferidos = MEDICAO["parquets_contra_esta_leitura"]
    assert set(conferidos) == set(REAIS["indicadores"])
    for m in conferidos.values():
        assert m["iguais"] == m["a_vista"] > 0 and m["a_vista"] + m["nulas"] == m["linhas"] and m["chaves_unicas"] and m["de_1_a_4_a_vista"] == 0
        assert m["sem_dado_e_nulas"] == m["sem_dado_na_origem"] and m.get("meses_sem_dado_iguais", m["linhas"]) == m["linhas"]
    assert conferidos["mandados_cumpridos"]["sem_dado_na_origem"] > 0 and "meses_sem_dado_iguais" in conferidos["mandados_cumpridos"]


def test_medicao_nao_mostra_contagem_pequena():
    for evento in MEDICAO["por_ano"].values():
        assert not any(1 <= (a[c] or 0) <= 4 for a in evento.values() for c in ("brasil", "sem_municipio"))
    for m in [m for e in MEDICAO["oficial"]["mapa"]["eventos"].values() for m in e.values()] + list(MEDICAO["oficial"]["prf"]["anos"].values()):
        assert all(abs(n) >= 5 for n in (m.get("diferencas_de_5_ou_mais") or {}).values())
        # O número de UFs iguais, com os totais do país, entregaria a diferença pequena de uma UF sozinha.
        assert "ufs_iguais" not in m or (m["ufs_iguais"] is None) == m["alguma_uf_com_diferenca_de_1_a_4"]


@pytest.fixture
def medir():
    pytest.importorskip("pandas")
    spec = importlib.util.spec_from_file_location("medir_sinesp", RAIZ / "docs" / "medicoes" / "scripts" / "medir_sinesp.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def lidas(linhas_):
    """O que a leitura da medição junta: uma linha por UF, código e mês, com `n` nulo onde a origem não tem número."""
    import pandas as pd
    d = pd.DataFrame([{"uf": uf, "codigo": c, "mes": mes, "n": n} for uf, c, mes, n in linhas_]).assign(evento="E", abrangencia="Estadual", ano=2025, municipio="X")
    return d.assign(n=d["n"].astype(float), branco=d["n"].isna())


@precisa_dos_motores
def test_medicao_por_mes_conta_os_doze_meses(medir):
    contagem = medir.contar(lidas([("SP", c, mes, 100 + mes) for c in (SANTOS, SP) for mes in range(1, 13)]), "mes")
    assert len(contagem) == 24 and medir.medir_supressao(contagem, True, False)["celulas"] == 24
    # Só setembro é pequeno: ele precisa aparecer como oculto.
    contagem[SANTOS, 9] = contagem[SP, 9] = 3
    assert medir.medir_supressao(contagem, True, False)["ocultas"] >= 2


def test_medicao_nao_entrega_a_diferenca_pequena_de_uma_uf(medir):
    def comparar(trocas):
        d = lidas([(uf, "x", 1, trocas.get(uf, 100)) for uf in medir.UFS if trocas.get(uf, 100) is not None])
        return medir.comparar_uf(d, "E", "Estadual", 2025, 2700, " ".join(["100"] * 27))
    assert comparar({})["ufs_iguais"] == 27 and comparar({"SP": 110})["ufs_iguais"] == 26 and not comparar({"SP": 110})["alguma_uf_com_diferenca_de_1_a_4"]
    uma = comparar({"SP": 110, "RJ": 98})
    assert uma["ufs_iguais"] is None and uma["alguma_uf_com_diferenca_de_1_a_4"] and uma["diferencas_de_5_ou_mais"] == {"SP": 10} and "RJ" not in json.dumps(uma)
    # Com 26 diferenças grandes, a UF que falta na lista seria a da pequena.
    todas = comparar(dict.fromkeys(medir.UFS, 110) | {"RJ": 98})
    assert todas["diferencas_de_5_ou_mais"] is None and todas["ufs_iguais"] is None and todas["alguma_uf_com_diferenca_de_1_a_4"] and "RJ" not in json.dumps(todas)
    assert len(comparar(dict.fromkeys(medir.UFS, 110) | {"RJ": 100})["diferencas_de_5_ou_mais"]) == 26
    # A UF sem linha também está dita: com 25 grandes e uma sem linha que o relatório não traz, sobra a mesma UF.
    d = lidas([(uf, "x", 1, 98 if uf == "RJ" else 110) for uf in medir.UFS if uf != "AC"])
    sobra = medir.comparar_uf(d, "E", "Estadual", 2025, 2600, " ".join(["-"] + ["100"] * 26))
    assert sobra["diferencas_de_5_ou_mais"] is None and sobra["ufs_sem_linha"] == sobra["ufs_que_nao_informaram"] == ["AC"] and "RJ" not in json.dumps(sobra)
    for estranha in ("XX", None):
        with pytest.raises(SystemExit, match=f"UF que não existe: .*{estranha or '(None|nan)'}"):
            medir.comparar_uf(lidas([("SP", "x", 1, 5), (estranha, "x", 1, 5)]), "E", "Estadual", 2025, 2700, None)
    # UF sem nenhuma linha não derruba a medição, e fica dita.
    assert comparar({"AC": None})["ufs_sem_linha"] == ["AC"] and comparar({"AC": None})["diferencas_de_5_ou_mais"] == {"AC": -100}


def test_conferencia_dos_parquets_ve_zero_onde_a_origem_nao_tem_dado(medir, tmp_path):
    d = lidas([("SP", SANTOS, mes, None) for mes in range(1, 13)] + [("SP", SP, mes, 10 if mes > 2 else None) for mes in range(1, 13)])

    def conferir(santos, meses=2):
        pq.write_table(pa.table({"codigo": [SANTOS, SP], "ano": [2025, 2025], "mandados": pa.array([santos, 100], pa.int32()), "meses_sem_dado": [12, meses]}), tmp_path / "mandados.parquet")
        pq.write_table(pa.table({"codigo": [SANTOS]}), tmp_path / "vitimas.parquet")
        return medir.conferir(tmp_path, d, {"mandados": ("E", "Estadual")})["mandados"]
    certo, errado = conferir(None), conferir(0)
    assert (certo["iguais"], certo["a_vista"], certo["sem_dado_na_origem"], certo["sem_dado_e_nulas"], certo["meses_sem_dado_iguais"]) == (1, 1, 1, 1, 2)
    assert (errado["iguais"], errado["a_vista"], errado["sem_dado_e_nulas"]) == (1, 2, 0) and conferir(None, meses=0)["meses_sem_dado_iguais"] == 1


def test_medicao_no_runner_e_manual_so_le_e_nao_guarda_a_origem():
    texto = (RAIZ / ".github" / "workflows" / "sinesp-medicao.yml").read_text(encoding="utf-8")
    w = yaml.safe_load(texto)
    assert w[True] == {"workflow_dispatch": None}                     # o YAML lê a chave "on" como true
    assert w["permissions"] == {"contents": "read"} and w["concurrency"] == {"group": "sinesp-medicao", "cancel-in-progress": False}
    (job,) = w["jobs"].values()
    assert job["runs-on"] == "ubuntu-latest" and "permissions" not in job and job["timeout-minutes"] <= 45
    comandos = "\n".join(p.get("run", "") for p in job["steps"])
    onde = [comandos.index(c) for c in ("pip install -r requirements.txt", "pipeline.sinesp alcance --saida build/medicao/alcance.json", "pipeline coletar --saida build/coleta",
                                        "pip install -r requirements-sih.txt", "pipeline.sinesp coletar --municipios build/coleta/ibge.json --saida build/sinesp\n")]
    assert onde == sorted(onde) and "/usr/bin/time -v" in comandos
    for proibido in ("schedule:", "deploy-pages", "upload-pages", "git push", "gh release", "secrets.", "github.token", "continue-on-error", "${{", "actions/cache", "matrix", ".xlsx", "curl", "--cache"):
        assert proibido not in texto, proibido
    (artefato,) = [p for p in job["steps"] if "upload-artifact" in p.get("uses", "")]
    assert artefato["if"] == "always()"
    assert artefato["with"]["path"].split() == ["build/medicao/alcance.json", "build/sinesp/sinesp.json", "build/sinesp/*.parquet"]


def test_fora_a_medicao_nenhum_workflow_coleta_o_sinesp():
    for caminho in (RAIZ / ".github" / "workflows").glob("*.yml"):
        if caminho.name != "sinesp-medicao.yml":
            texto = caminho.read_text(encoding="utf-8")
            assert "pipeline.sinesp" not in texto and "build/sinesp" not in texto, caminho.name
