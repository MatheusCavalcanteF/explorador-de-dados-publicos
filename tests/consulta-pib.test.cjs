// O PIB na página de consulta, sem navegador e sem rede: do link à consulta de modelo e ao CSV, e na tela, com o DOM mínimo de
// tests/dom.cjs. Chamado por tests/test_consulta.py, com o site que tem o PIB no primeiro argumento, o mesmo site sem ele no
// segundo e, no terceiro, o Parquet do PIB em outra coleta: os mesmos municípios e anos, com outros valores.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { subtle } = require('node:crypto').webcrypto;
const E = require('../web/especificacao.js');
const L = require('../web/leitor.js');
const C = require('../web/consulta.js');
const { telaDe } = require('./dom.cjs');

const [site, siteSemPib, outraColeta, siteCompleto] = process.argv.slice(2);
const [SANTOS, HERVAL, BOA, GUAMARE, MOJUI] = ['3548500', '4206504', '5101837', '2404507', '1504752'];
const P = (metrica, codigos, periodo, grafico = 'linha') => `p=m:${metrica};t:n,${codigos};p:${periodo};g:${grafico}`;
const link = (...paineis) => ['v=1', ...paineis].join('&');
const json = (p) => JSON.parse(fs.readFileSync(path.join(site, p), 'utf-8'));
const bytesDe = (p) => { const b = fs.readFileSync(p); return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength); };
const linhasDe = (file) => L.parquetReadObjects({ file });
const catalogo = JSON.parse(/<script type="application\/json" id="catalogo">(.*?)<\/script>/s.exec(fs.readFileSync(path.join(site, 'consulta/index.html'), 'utf-8'))[1]);
// O espaço entre "R$" e o número não quebra a linha: nos textos esperados, vale o espaço comum.
const texto = (x) => x.replace(/ /g, ' ');

const motor = async () => {
  const series = {};
  const origem = new Map((await linhasDe(bytesDe(path.join(site, 'dados/pib/pib.parquet')))).map((l) => [`${l.codigo} ${l.ano}`, l]));
  for (const c of C.comFicha(catalogo)) {
    const ficha = json(C.enderecoDaFicha(c.arquivo));
    const bytes = bytesDe(path.join(site, c.arquivo));
    const indice = C.indexar(await linhasDe(bytes), C.colunaDoValor(ficha));
    assert.deepEqual([await C.conferirArquivo(bytes, ficha, subtle), C.conferir(indice, ficha)], [{ ok: true }, { ok: true }], c.id);
    series[c.id] = { c, ficha, bytes, indice };
  }
  const fichas = Object.values(series).map((s) => s.ficha);
  const coberto = C.comCobertura(catalogo, fichas);
  const nomes = new Map(json('dados/municipios.json').map(([codigo, nome, uf]) => [codigo, { nome, uf }]));
  const consultar = (estado) => C.abrir(catalogo, fichas, estado).paineis.map((v) => (v.ok
    ? { v, m: C.executar(series[v.cruzamento].indice, v.consulta, series[v.cruzamento].c, series[v.cruzamento].ficha), ...series[v.cruzamento] } : { v }));
  const um = (...painel) => consultar(link(P(...painel)))[0];
  const tipos = (r) => r.v.ressalvas.map((x) => `${x.tipo}${x.a_partir_de ? `:${x.a_partir_de}` : ''}${x.periodos ? `:${x.periodos.join(',')}` : ''}`);
  const { pib, pib_per_capita: perCapita, populacao_estimada: populacao } = catalogo.metricas;

  // ------------------------------------------------ do link aos valores, em reais

  assert.deepEqual(C.metricas(catalogo), ['populacao_estimada', 'pib', 'pib_per_capita']);
  for (const [metrica, coluna, fator] of [['pib', 'pib_mil_reais', 1000], ['pib_per_capita', 'pib_per_capita_reais', 1]]) {
    const r = um(metrica, `${SANTOS},${HERVAL},${BOA},${GUAMARE},${MOJUI}`, '2010,2023', 'tabela');
    for (const codigo of r.m.municipios) {
      for (const ano of r.m.anos) {
        const deLa = origem.get(`${codigo} ${ano}`);
        const daqui = r.m.celulas[codigo][ano];
        assert.deepEqual([daqui.valor, daqui.situacao], deLa ? [fator === 1 ? deLa[coluna] : Math.round(deLa[coluna] * fator), 'valor'] : [null, 'sem_estimativa'], `${metrica} ${codigo} ${ano}`);
      }
    }
    assert.equal(E.serializar(E.ler(link(P(metrica, SANTOS, '2010,2023'))).estado).texto, link(P(metrica, SANTOS, '2010,2023')));
  }
  assert.equal(um('pib', GUAMARE, '2012', 'numero').m.celulas[GUAMARE][2012].valor, -19046434);
  // O PIB não tem quebra, e a linha é uma só; o per capita tem três, onde muda a população da conta.
  const trechos = (r) => C.trechos(r.m).map((t) => [t.anos[0], t.anos[t.anos.length - 1]]);
  assert.deepEqual(trechos(um('pib', SANTOS, '2010,2023')), [[2010, 2023]]);
  assert.deepEqual(trechos(um('pib_per_capita', SANTOS, '2010,2023')), [[2010, 2012], [2013, 2017], [2018, 2021], [2022, 2023]]);

  // ------------------------------------------------ as ressalvas, só quando valem para o que está na tela

  assert.deepEqual(tipos(um('pib', SANTOS, '2010,2023')), ['precos_correntes', 'nota_da_serie:2021,2022,2023']);
  assert.deepEqual(tipos(um('pib', SANTOS, '2010,2020')), ['precos_correntes']);
  assert.deepEqual(tipos(um('pib', `${SANTOS},${HERVAL}`, '2015', 'barras')), [], 'num ano só, a inflação não entra na comparação');
  assert.deepEqual(tipos(um('pib', SANTOS, '2023', 'numero')), ['nota_da_serie:2023']);
  assert.deepEqual(tipos(um('pib_per_capita', SANTOS, '2015', 'numero')), ['nota_da_serie']);
  assert.deepEqual(tipos(um('pib_per_capita', SANTOS, '2017,2018')), ['precos_correntes', 'quebra_de_serie:2018', 'nota_da_serie']);
  assert.deepEqual(tipos(um('pib', GUAMARE, '2012', 'numero')), ['nota_do_municipio:2012']);
  assert.deepEqual(tipos(um('pib', SANTOS, '2012', 'numero')), []);
  assert.match(um('pib', SANTOS, '2010,2023').v.ressalvas[0].texto, /sem correção pela inflação/);

  // ------------------------------------------------ período fora da série de cada métrica

  const recusa = (metrica, periodo, motivo, mensagem, sugerido) => {
    const { v } = um(metrica, SANTOS, periodo);
    assert.deepEqual([v.ok, v.motivo], [false, motivo], `${metrica} ${periodo}`);
    assert.match(v.mensagem, mensagem);
    assert.deepEqual([v.sugestoes[0].painel.metrica, v.sugestoes[0].painel.periodo], [metrica, sugerido]);
  };
  recusa('pib', '2024,2026', 'periodo_indisponivel', /^PIB a preços correntes está publicado de 2010 a 2023\.$/, { de: '2023', ate: '2023' });
  recusa('pib_per_capita', '2005,2012', 'periodo_indisponivel', /^PIB per capita a preços correntes está publicado de 2010 a 2023\.$/, { de: '2010', ate: '2012' });
  recusa('populacao_estimada', '2010,2012', 'periodo_indisponivel', /^População estimada está publicada de 2013 a 2026\.$/, { de: '2013', ate: '2013' });
  recusa('populacao_estimada', '2022', 'periodo_sem_dado', /não tem dado em 2022/, { de: '2024', ate: '2024' });
  // Métrica que não está no site: a população é a primeira sugestão, como antes de haver outra.
  for (const metrica of ['internacoes', 'populacao_censo']) assert.equal(um(metrica, SANTOS, '2024').v.sugestoes[0].painel.metrica, 'populacao_estimada');

  // ------------------------------------------------ trocar de métrica

  const trocar = (de, para, periodo, mais = {}) => {
    const painel = { metrica: de, territorio: { municipios: [SANTOS] }, filtros: {}, detalhar: [], periodo: { de: periodo[0], ate: periodo[1] }, grafico: 'linha', ...mais };
    const r = C.trocarMetrica(coberto, painel, para);
    return { ...r, periodo: [r.painel.periodo.de, r.painel.periodo.ate], v: E.validar(coberto, r.painel) };
  };
  // Com anos em comum, o período fica nos anos da outra série, e a tela diz o que mudou.
  let r = trocar('populacao_estimada', 'pib', ['2013', '2026']);
  assert.deepEqual([r.periodo, r.v.ok, r.painel.metrica], [['2013', '2023'], true, 'pib']);
  assert.equal(r.aviso, 'O período mudou de 2013 a 2026 para 2013 a 2023: a série de PIB a preços correntes vai de 2010 a 2023.');
  r = trocar('pib', 'populacao_estimada', ['2010', '2021']);
  assert.deepEqual([r.periodo, r.v.ok], [['2013', '2021'], true]);
  // Período que cabe não muda, ainda que tenha anos sem estimativa no fim: a tela já os mostra como falha.
  for (const [de, para, periodo] of [['populacao_estimada', 'pib', ['2015', '2020']], ['pib', 'pib_per_capita', ['2010', '2023']], ['pib', 'populacao_estimada', ['2013', '2023']]]) {
    r = trocar(de, para, periodo);
    assert.deepEqual([r.periodo, r.aviso, r.v.ok], [periodo, null, true], `${de} para ${para}`);
  }
  // Sem ano em comum, nada é escolhido pela pessoa: o período fica, e a validação recusa com a mensagem de sempre.
  for (const [de, para, periodo, motivo] of [['populacao_estimada', 'pib', ['2024', '2026'], 'periodo_indisponivel'], ['pib', 'populacao_estimada', ['2010', '2012'], 'periodo_indisponivel'],
    ['pib', 'populacao_estimada', ['2022', '2023'], 'periodo_sem_dado']]) {
    r = trocar(de, para, periodo);
    assert.deepEqual([r.periodo, r.aviso, r.v.motivo], [periodo, null, motivo]);
  }
  // Tema, papel e filtros do link são da métrica que saiu, e com eles a nova seria recusada.
  r = trocar('internacoes', 'pib', ['2015', '2016'], { tema: 'saude', territorio: { papel: 'residencia', municipios: [SANTOS] }, filtros: { sexo: ['F'] } });
  assert.equal(E.serializar({ v: 1, paineis: [r.v.painel] }).texto, link(P('pib', SANTOS, '2015,2016')));
  // Sem a ficha da outra série não há como ajustar: a recusa diz isso.
  assert.equal(C.trocarMetrica(catalogo, r.painel, 'pib').painel.periodo, r.painel.periodo);

  // ------------------------------------------------ unidade e formato

  assert.deepEqual([[pib, 24090173220], [pib, -19046434], [perCapita, 56023.7], [populacao, 429528]].map(([m, v]) => texto(C.formatar(m, v))),
    ['R$ 24.090.173.220', '−R$ 19.046.434', 'R$ 56.023,70', '429.528']);
  assert.deepEqual([[pib, 5], [populacao, 5]].map(([m, v]) => texto(C.comUnidade(m, v))), ['R$ 5', '5 pessoas']);
  const eixo = (m, maximo, v) => texto(C.formatoDoEixo(maximo, m)(v));
  assert.deepEqual([[1.2e12, 1.05e12], [6e10, 5.5e10], [6e10, -2.5e9], [2.5e8, 2e8], [60000, 47500], [9000, 5000], [6e10, 0]].map(([maximo, v]) => eixo(pib, maximo, v)),
    ['R$ 1,05 tri', 'R$ 55 bi', '−R$ 2,5 bi', 'R$ 200 mi', 'R$ 47,5 mil', 'R$ 5.000', '0']);
  // Valor negativo cabe no eixo, e não vira porcentagem.
  assert.ok(C.dominioDaLinha(-19046434, 1.5e9).lo <= -19046434);
  const escala = C.escala(-19046434, 1.5e9, true);
  assert.ok(escala.inicio < -19046434 && escala.marcas.includes(0));
  const g = um('pib', GUAMARE, '2010,2013');
  assert.deepEqual(C.variacoes([2010, 2011, 2012].map((ano) => ({ ano, ...g.m.celulas[GUAMARE][ano] }))), []);

  // ------------------------------------------------ CSV: a unidade em cada linha, e a vírgula decimal

  const csv = (r2) => C.csv(r2.m, { catalogo, painel: r2.v.painel, nomes, ficha: r2.ficha, ressalvas: r2.v.ressalvas, enderecoFicha: 'https://exemplo/ficha.json' })
    .slice(1).trimEnd().split('\r\n').slice(1).map((l) => l.split(';'));
  let linhas = csv(um('pib', `${SANTOS},${MOJUI}`, '2012,2013', 'tabela'));
  assert.deepEqual(linhas.map((l) => l.slice(0, 7)), [
    ['Santos', 'SP', SANTOS, '2012', String(Math.round(origem.get(`${SANTOS} 2012`).pib_mil_reais * 1000)), 'R$', 'valor do IBGE'],
    ['Santos', 'SP', SANTOS, '2013', String(Math.round(origem.get(`${SANTOS} 2013`).pib_mil_reais * 1000)), 'R$', 'valor do IBGE'],
    ['Mojuí dos Campos', 'PA', MOJUI, '2012', '', 'R$', 'sem valor do IBGE para o município no ano'],
    ['Mojuí dos Campos', 'PA', MOJUI, '2013', String(Math.round(origem.get(`${MOJUI} 2013`).pib_mil_reais * 1000)), 'R$', 'valor do IBGE']]);
  assert.ok(linhas.every((l) => l[8] === 'PIB a preços correntes' && /inflação/.test(l[12]) && l[10].endsWith('_xlsx.zip')));
  linhas = csv(um('pib_per_capita', SANTOS, '2010', 'numero'));
  assert.deepEqual([linhas[0][4], linhas[0][5]], [String(origem.get(`${SANTOS} 2010`).pib_per_capita_reais).replace('.', ','), 'R$']);
  assert.match(linhas[0][4], /^\d+,\d+$/);
  assert.deepEqual(linhas[0].slice(15), ['2022–2023', 'estimativa anual', '2010', 'SP', '', 'cobertura incompleta', '', 'cobertura incompleta']);
  const fichaCompleta = JSON.parse(fs.readFileSync(path.join(siteCompleto, 'dados/consulta/pib_per_capita_por_ano.json'), 'utf-8'));
  const rCompleto = um('pib_per_capita', SANTOS, '2021,2023');
  const indiceCompleto = C.indexar(await linhasDe(bytesDe(path.join(siteCompleto, rCompleto.c.arquivo))), C.colunaDoValor(fichaCompleta));
  const completo = C.executar(indiceCompleto, rCompleto.v.consulta, rCompleto.c, fichaCompleta);
  linhas = csv({ ...rCompleto, m: completo, ficha: fichaCompleta });
  assert.deepEqual(linhas.map((l) => l.slice(16, 18)), [['estimativa anual', '2021'], ['Censo', '2022'], ['Censo', '2022']]);
  assert.ok(linhas.every((l) => l[4] === '10000' && l.slice(18).join(';') === 'SP;37000;;28000;'));
  const misto = um('pib_per_capita', `5107925,${BOA}`, '2023', 'tabela');
  const modeloMisto = C.executar(indiceCompleto, misto.v.consulta, misto.c, fichaCompleta);
  linhas = csv({ ...misto, m: modeloMisto, ficha: fichaCompleta });
  assert.deepEqual(linhas.map((l) => l.slice(18)), [['MT', '20000', '', '28000', ''], ['MT', '', 'sem valor municipal', '', 'sem valor municipal']]);
  const alem = um('pib_per_capita', SANTOS, '2023,2024');
  const futuro = C.executar(indiceCompleto, alem.v.consulta, alem.c, fichaCompleta);
  assert.deepEqual(csv({ ...alem, m: futuro, ficha: fichaCompleta })[1].slice(15), ['', '', '', '', '', 'ano sem PIB', '', 'ano sem PIB']);
  assert.equal(C.referencia(futuro, 2024, 'BR').motivo, 'ano sem PIB');
  for (const [mudar, esperados] of [
    [(ref) => { ref.anos[2023].territorios.SP.municipios = 1; }, [undefined, 28000]],
    [(ref) => { ref.anos[2023].territorios.BR.municipios = 1; }, [37000, undefined]],
    [(ref) => { ref.ufs['35'] = 'RJ'; }, [undefined, 28000]],
  ]) {
    const trocada = structuredClone(fichaCompleta);
    mudar(trocada.referencias);
    const m = C.executar(indiceCompleto, rCompleto.v.consulta, rCompleto.c, trocada);
    assert.equal(C.ufDoPib(m, SANTOS), 'SP');
    assert.deepEqual(['SP', 'BR'].map((local) => C.referencia(m, 2023, local).reais), esperados);
  }

  // ------------------------------------------------ Parquet de outra coleta

  const { ficha, bytes } = series.ibge_pib_ano;
  const outro = bytesDe(outraColeta);
  assert.equal(outro.byteLength, bytes.byteLength);
  assert.deepEqual(C.conferir(C.indexar(await linhasDe(outro), 'pib_reais'), ficha), { ok: true }, 'a contagem aprova');
  assert.equal((await C.conferirArquivo(outro, ficha, subtle)).motivo, 'arquivos_divergentes', 'e o SHA-256 recusa');
};

const tela = async () => {
  const abrirTela = telaDe(site);
  const POP = P('populacao_estimada', SANTOS, '2013,2026');
  const conteudo = (t, seletor) => t.documento.querySelectorAll(seletor).map((e) => texto(e.textContent));

  // ------------------------------------------------ escolher a métrica no painel
  let t = await abrirTela(link(POP));
  const opcoes = (id) => t.id(id).querySelectorAll('option').map((o) => [o.getAttribute('value'), o.textContent]);
  assert.deepEqual(opcoes('p0-metrica'), [['populacao_estimada', 'População estimada, em pessoas'], ['pib', 'PIB a preços correntes, em R$'],
    ['pib_per_capita', 'PIB per capita a preços correntes, em R$']]);
  assert.equal(t.id('p0-metrica').value, 'populacao_estimada');
  await t.mudar('p0-metrica', 'pib');
  assert.equal(t.estado(), link(P('pib', SANTOS, '2013,2023')));
  assert.deepEqual([t.historico.length, t.foco(), t.id('p0-metrica').value], [1, 'p0-metrica', 'pib']);
  assert.equal(t.id('titulo').textContent, 'PIB a preços correntes');
  assert.match(t.documento.title, /^PIB a preços correntes, em R\$, de Santos \(SP\), de 2013 a 2023 · /);
  assert.deepEqual(conteudo(t, '.entendi'), ['O período mudou de 2013 a 2026 para 2013 a 2023: a série de PIB a preços correntes vai de 2010 a 2023.']);
  await t.dito('O período mudou de 2013 a 2026 para 2013 a 2023: a série de PIB a preços correntes vai de 2010 a 2023.');

  // ------------------------------------------------ a unidade em todo lugar, e a inflação ao lado da variação
  assert.match(texto(t.id('p0-tabela-legenda').textContent), /^Tabela: PIB a preços correntes, em R\$, Santos \(SP\), de 2013 a 2023$/);
  const celulas = conteudo(t, 'td');
  assert.ok(celulas.length === 11 && celulas.every((c) => /^R\$ \d{2}\.\d{3}\.\d{3}\.\d{3}$/.test(c)), celulas[0]);
  assert.ok(conteudo(t, 'text').some((x) => /^R\$ \d+(,\d+)? bi$/.test(x)), 'o eixo em bilhões de reais');
  assert.match(t.documento.querySelector('.grafico-consulta').getAttribute('aria-label'), /^Gráfico de linha: PIB a preços correntes, em R\$, de Santos/);
  assert.match(conteudo(t, '.variacao')[0], /^Variação em cada trecho contínuo da linha, com a inflação incluída: \+76,9% de 2013 a 2023$/);
  assert.match(conteudo(t, '.ressalvas')[0], /A variação entre anos inclui a inflação\. Valores a preços correntes.*O IBGE revisa a série\. Os dados de 2022 e 2023/);
  assert.match(conteudo(t, '.fonte')[0], /Planilha oficial do IBGE, com todos os anos: base_de_dados_2010_2023_xlsx\.zip.*Na planilha do IBGE, os valores estão em R\$ mil/s);
  assert.doesNotMatch(conteudo(t, '#paineis')[0], /estimativa/, 'o PIB não é estimativa de população');
  await t.mudar('p0-metrica', 'pib_per_capita');
  assert.deepEqual([t.estado(), conteudo(t, '.entendi')], [link(P('pib_per_capita', SANTOS, '2013,2023')), []]);
  assert.match(conteudo(t, '.ressalvas')[0], /Quebra de série em 2018\..*Quebra de série em 2022\..*O PIB per capita não é a renda dos moradores\./);
  assert.ok(conteudo(t, 'td').filter((_, i) => i % 3 === 0).every((c) => /^R\$ \d{2,3}\.\d{3},\d{2}$/.test(c)));
  assert.deepEqual(conteudo(t, 'td.ausente'), Array(22).fill('cobertura incompleta'));
  assert.doesNotMatch(conteudo(t, '.fonte')[0], /R\$ mil/);
  await t.mudar('p0-metrica', 'populacao_estimada');
  assert.equal(t.estado(), link(P('populacao_estimada', SANTOS, '2013,2023')));
  assert.equal(t.id('titulo').textContent, 'População estimada');

  const abrirCompleto = telaDe(siteCompleto);
  const estado = link(P('pib_per_capita', SANTOS, '2023', 'numero'));
  t = await abrirCompleto(estado);
  assert.equal(t.estado(), estado);
  assert.match(t.documento.title, /^PIB per capita a preços correntes, em R\$, de Santos \(SP\), em 2023/);
  assert.deepEqual(conteudo(t, '.destaque__numero'), ['R$ 10.000,00']);
  assert.deepEqual(conteudo(t, 'td'), ['R$ 10.000,00', 'R$ 37.000', 'R$ 28.000']);
  assert.equal(t.id('p0-tabela').getAttribute('aria-describedby'), 'p0-tabela-base');
  assert.match(t.id('p0-tabela-base').textContent, /Censo 2022 para o PIB de 2023/);
  assert.match(conteudo(t, '.fonte')[0], /O IBGE divide o PIB municipal.*A planilha não informa o número exato de habitantes/);
  t = await abrirCompleto(link(P('pib_per_capita', `${SANTOS},3500600,${HERVAL}`, '2021,2023', 'tabela')));
  assert.match(t.id('p0-tabela-base').textContent, /estimativa anual.*2021.*Censo 2022 para o PIB de 2022 e 2023/);
  assert.deepEqual(conteudo(t, 'thead th').slice(-3), ['SP (cálculo)', 'SC (cálculo)', 'Brasil (cálculo)']);
  assert.equal(t.documento.querySelector('tr.trecho th').getAttribute('colspan'), '7');
  t = await abrirCompleto(link(P('pib_per_capita', BOA, '2023', 'numero')));
  assert.deepEqual(conteudo(t, 'td'), ['sem valor', 'sem valor municipal', 'sem valor municipal']);
  const arquivoFicha = 'dados/consulta/pib_per_capita_por_ano.json';
  for (const mudar of [
    (f) => { delete f.referencias; },
    (f) => { delete f.referencias.ufs; },
    (f) => { f.referencias.edicao = '2024'; },
    (f) => { f.referencias.anos[2023].ano_base = 2023; },
    (f) => { f.anos[2023].sha256 = 'f'.repeat(64); },
    (f) => { f.supressao.aplica = true; },
    (f) => { f.fonte.valor_exato = 123; },
  ]) {
    const ficha = JSON.parse(fs.readFileSync(path.join(siteCompleto, arquivoFicha), 'utf-8'));
    mudar(ficha);
    t = await abrirCompleto(estado, (p) => (p === arquivoFicha ? Buffer.from(JSON.stringify(ficha)) : p));
    assert.deepEqual(conteudo(t, 'td'), ['R$ 10.000,00']);
    assert.match(t.id('p0-tabela-base').textContent, /não permite confirmar/);
  }
  const invalida = JSON.parse(fs.readFileSync(path.join(siteCompleto, arquivoFicha), 'utf-8'));
  invalida.referencias.anos[2023].territorios.SP.reais = '37000';
  delete invalida.referencias.anos[2023].territorios.BR;
  t = await abrirCompleto(estado, (p) => (p === arquivoFicha ? Buffer.from(JSON.stringify(invalida)) : p));
  assert.deepEqual(conteudo(t, 'td'), ['R$ 10.000,00', 'sem referência', 'sem referência']);

  // Um número, barras com quem não tem valor e com o negativo, e vários municípios.
  t = await abrirTela(link(P('pib', SANTOS, '2010', 'numero')));
  assert.deepEqual(conteudo(t, '.destaque__numero'), ['R$ 24.090.173.220']);
  assert.equal(t.documento.querySelectorAll('.ressalvas').length, 0);
  t = await abrirTela(link(P('pib', `${GUAMARE},${SANTOS},${BOA}`, '2012', 'barras')));
  assert.deepEqual(conteudo(t, '.rotulo'), ['Santos (SP)', 'Guamaré (RN)', 'Boa Esperança do Norte (MT)'], 'do maior para o menor, e quem não tem valor no fim');
  assert.equal(t.documento.querySelectorAll('.barra').length, 1, 'valor negativo não ganha barra para a direita');
  assert.ok(conteudo(t, '.valor').includes('−R$ 19.046.434'));
  assert.match(conteudo(t, '.ressalvas')[0], /Guamaré \(RN\) em 2012\. O PIB.*podem ser negativos.*Boa Esperança do Norte \(MT\) sem valor: 2012\./);
  t = await abrirTela(link(P('pib', `${SANTOS},${MOJUI}`, '2010,2023')));
  assert.match(conteudo(t, '.nota-grafico')[0], /nunca através de uma quebra ou de um ano sem valor\./);
  assert.match(conteudo(t, '.nota-grafico')[0], /Os valores são correntes: a variação entre anos inclui a inflação\.$/);
  assert.match(conteudo(t, '.ressalvas')[0], /Mojuí dos Campos \(PA\) sem valor: 2010 a 2012\..*A ausência não é zero\./);
  assert.ok(conteudo(t, '.ausente').every((c) => c === 'sem valor'));
  t = await abrirTela(link(P('pib', GUAMARE, '2010,2023', 'barras')));
  assert.equal(t.documento.querySelectorAll('.barra').length, 14);

  // ------------------------------------------------ período que a outra métrica não tem: a recusa, no lugar do gráfico
  t = await abrirTela(link(P('populacao_estimada', SANTOS, '2024,2026')));
  await t.mudar('p0-metrica', 'pib');
  assert.equal(t.estado(), link(P('pib', SANTOS, '2024,2026')));
  assert.match(conteudo(t, '.recusa')[0], /PIB a preços correntes está publicado de 2010 a 2023\..*de 2010 a 2023, em linha/);

  // ------------------------------------------------ duas métricas no mesmo link
  t = await abrirTela(link(POP));
  await t.clicar('novo-acrescentar');
  const populacao = t.id('painel-1');
  t.documento.retirados.length = 0;
  await t.mudar('p1-metrica', 'pib');
  assert.equal(t.estado(), link(POP, P('pib', SANTOS, '2013,2023')));
  assert.ok(t.id('painel-1') === populacao && !t.documento.retirados.includes(populacao), 'o painel da população não é refeito, nem sai da página enquanto o PIB é baixado');
  assert.deepEqual(t.paineis(), ['Painel 1: População estimada de Santos (SP), de 2013 a 2026', 'Painel 2: PIB a preços correntes, em R$, de Santos (SP), de 2013 a 2023']);
  assert.ok(t.id('painel-2').querySelector('.entendi') && !populacao.querySelector('.entendi'), 'o ajuste é dito no painel que mudou');
  assert.match(texto(t.id('painel-2').querySelector('table').textContent), /R\$/);
  assert.doesNotMatch(texto(populacao.querySelector('table').textContent), /R\$/);
  // O painel novo repete o último, com a métrica dele, e o mesmo link abre de novo igual.
  await t.escolher('novo-busca', 'Herval');
  assert.equal(t.estado(), link(POP, P('pib', SANTOS, '2013,2023'), P('pib', HERVAL, '2013,2023')));
  assert.deepEqual((await abrirTela(t.estado())).paineis(), t.paineis());

  // ------------------------------------------------ enquanto a série é baixada
  // Os campos já são os da métrica nova: mudar o ano nessa hora não volta para a anterior.
  let soltar;
  const espera = new Promise((r) => { soltar = r; });
  t = await abrirTela(link(POP), async (p) => { if (p === 'dados/consulta/pib_por_ano.parquet') await espera; return p; });
  const mudar = (id, valor) => { t.id(id).focus(); t.id(id).value = valor; t.id(id).disparar('change'); return new Promise((r) => setTimeout(r, 20)); };
  await mudar('p0-metrica', 'pib');
  assert.deepEqual([t.documento.querySelectorAll('.carregando').length, t.documento.querySelectorAll('.resultado').length, t.foco()], [1, 0, 'p0-metrica']);
  await mudar('p0-de', '2020');
  soltar();
  await t.assentar();
  assert.equal(t.estado(), link(P('pib', SANTOS, '2020,2023')));
  assert.equal(t.documento.querySelectorAll('.resultado').length, 1);

  // ------------------------------------------------ o PIB que falha não leva a população junto
  const dois = link(POP, P('pib', SANTOS, '2013,2023'));
  const certo = (tela2) => assert.match(tela2.id('painel-1').querySelector('table').textContent, /429\.528/);
  const velho = fs.readFileSync(outraColeta);
  for (const [buscar, diz] of [
    [(p) => (p === 'dados/consulta/pib_por_ano.json' ? null : p), /não foi possível saber quais anos estão publicados.*A ficha da série não foi lida: o servidor respondeu 404/],
    [(p) => (p === 'dados/consulta/pib_por_ano.json' ? Buffer.from('<html>') : p), /não foi possível saber quais anos estão publicados/],
    [(p) => (p === 'dados/consulta/pib_por_ano.parquet' ? null : p), /Não foi possível baixar ou ler a série/],
    [(p) => (p === 'dados/consulta/pib_por_ano.parquet' ? velho : p), /vieram de coletas diferentes/]]) {
    t = await abrirTela(dois, buscar);
    certo(t);
    assert.match(conteudo(t, '#painel-2')[0], diz);
    assert.equal(t.id('painel-2').querySelectorAll('table').length, 0, 'nenhum valor do PIB na tela');
    // A população sozinha, e uma edição nela, também seguem.
    await t.mudar('p0-de', '2020');
    assert.match(t.id('painel-1').querySelector('table').textContent, /429\.528/);
  }
  // E a população que falta não troca o padrão: a tela diz o que houve, em vez de abrir o PIB no lugar dela. O link do PIB abre.
  const semPopulacao = (p) => (p === 'dados/ibge/populacao_por_ano.json' ? null : p);
  t = await abrirTela('', semPopulacao);
  assert.match(conteudo(t, '#paineis')[0], /A consulta está fora do ar/);
  t = await abrirTela(link(P('pib', SANTOS, '2013,2023')), semPopulacao);
  assert.equal(conteudo(t, 'td').length, 11);

  // ------------------------------------------------ o início e a busca em português
  t = await abrirTela('');
  assert.match(conteudo(t, '.inicio')[0], /troque a métrica.*PIB a preços correntes e PIB per capita a preços correntes/);
  await t.escolher('p0-busca', 'Santos');
  assert.equal(t.estado(), link(POP), 'a população continua sendo o padrão');
  await t.perguntar('PIB de Santos');
  assert.equal(t.estado(), link(P('pib', SANTOS, '2023', 'numero')));
  assert.equal(t.id('p0-metrica').value, 'pib');
  assert.match(t.id('pergunta-ajuda').textContent, /PIB e o PIB per capita/);
  await t.perguntar('PIB per capita de Santos nos últimos 5 anos');
  const atual = link(P('pib_per_capita', SANTOS, '2019,2023'));
  assert.equal(t.estado(), atual);
  assert.equal(t.id('p0-metrica').value, 'pib_per_capita');
  const painel = t.id('painel-1');
  await t.perguntar('economia de Santos em 2020');
  const linksPib = t.resposta().querySelectorAll('a');
  assert.deepEqual(Array.from(linksPib, (a) => a.getAttribute('href')), ['pib', 'pib_per_capita'].map((m) => `#${link(P(m, SANTOS, '2020', 'numero'))}`));
  assert.equal(t.estado(), atual);
  assert.ok(t.id('painel-1') === painel);
  await t.perguntar('escolas de Santos');
  assert.match(t.resposta().textContent, /^O tema Educação ainda não está na consulta/);

  // ------------------------------------------------ sem o PIB no site
  const abrirSem = telaDe(siteSemPib);
  t = await abrirSem(link(P('pib', SANTOS, '2010,2023')));
  assert.match(conteudo(t, '.recusa')[0], /A métrica "pib" não existe no catálogo\..*População estimada de Santos \(SP\), de 2013 a 2021, em linha/);
  assert.match(t.id('p0-entendido').textContent, /"pib", que não está publicada no site/);
  t = await abrirSem(link(POP, P('pib', SANTOS, '2013,2023')));
  certo(t);
  assert.ok(!t.tem('p0-metrica'), 'com uma métrica só não há o que escolher');
  await t.perguntar('PIB de Santos');
  assert.match(t.resposta().textContent, /^O tema Economia ainda não está na consulta \(li "PIB"\)/);
  assert.doesNotMatch(t.id('pergunta-ajuda').textContent, /PIB/);
  assert.ok(!t.pedidos.some((p) => p.includes('pib')));
  // Com outras métricas no site, a que falta aparece no campo como está no link, e dá para trocar.
  t = await abrirTela(link(P('internacoes', SANTOS, '2015,2016')));
  assert.equal(t.id('p0-metrica').value, 'internacoes');
  await t.mudar('p0-metrica', 'pib');
  assert.equal(t.estado(), link(P('pib', SANTOS, '2015,2016')));
};

motor().then(tela).catch((erro) => {
  console.error(erro);
  process.exit(1);
});
