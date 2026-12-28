// Do arquivo público da PPM à tela, sem rede. O site sintético vem de test_consulta.py.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const C = require('../web/consulta.js');
const L = require('../web/leitor.js');
const { telaDe } = require('./dom.cjs');

const [site, sem] = process.argv.slice(2);
const ler = (p) => fs.readFileSync(path.join(site, p));
const catalogo = JSON.parse(/id="catalogo">(.*?)<\/script>/s.exec(ler('consulta/index.html'))[1]);
const c = C.serieDa(catalogo, 'bovinos');
const ficha = JSON.parse(ler(c.ficha));
const [SANTOS, HERVAL, BOA, AGUAS] = ['3548500', '4206504', '5101837', '3500600'];
const painel = (metrica, municipios, periodo, grafico = 'linha') => `p=m:${metrica};t:n,${municipios};p:${periodo};g:${grafico}`;
const link = (...paineis) => ['v=1', ...paineis].join('&');
const ppm = (...args) => painel('bovinos', ...args);
const rotulos = ['0 (arredondado)', 'zero declarado (-)', 'não se aplica (..)', 'indisponível (...)', 'sigilo (X)'];

async function modelo() {
  const b = ler(c.arquivo);
  const linhas = await L.parquetReadObjects({ file: b.buffer.slice(b.byteOffset, b.byteOffset + b.length) });
  assert.equal(C.colunaDoValor(ficha), 'cabecas');
  const indiceDe = (lista) => C.indexar(lista, C.colunaDoValor(ficha), c.rebanho);
  const indice = indiceDe(linhas);
  assert.ok(C.conferir(indice, ficha).ok);
  const v = C.abrir(catalogo, [ficha], link(ppm([HERVAL, AGUAS, SANTOS, BOA], '2013,2025'))).paineis[0];
  assert.ok(v.ok);
  const m = C.executar(indice, v.consulta, c, ficha);
  const pontos = (codigo) => m.anos.map((ano) => ({ ano, ...m.celulas[codigo][ano] }));
  assert.deepEqual(pontos(HERVAL).slice(0, 5).map((p) => [p.valor, p.situacao]), [
    [0, 'zero_arredondado'], [null, 'zero_declarado'], [null, 'nao_se_aplica'], [null, 'indisponivel'], [null, 'sigilo']]);
  assert.ok(pontos(AGUAS).every((p) => p.valor === null && p.situacao === 'ausente'));
  assert.deepEqual(C.segmentos(pontos(HERVAL)).map((t) => t.map((p) => p.ano)), [[2013], [2018, 2019], [2021, 2022, 2023, 2024, 2025]]);
  assert.equal(C.textoDasVariacoes(pontos(HERVAL).slice(0, 11)), '+20,0% de 2018 a 2019', 'não diz que caiu 100% até o zero arredondado');
  assert.equal(C.textoDasVariacoes(pontos(SANTOS)), '+1.200,0% de 2013 a 2025');
  assert.equal(C.textoDasVariacoes(pontos(BOA)), '');
  assert.equal(m.celulas[BOA][2025].comparavel, 2025);
  const csv = C.csv(m, { catalogo, painel: v.painel, ressalvas: v.ressalvas, ficha, enderecoFicha: c.ficha });
  const registros = csv.trim().split('\r\n').slice(1).map((l) => l.split(';'));
  assert.deepEqual(registros.slice(0, 5).map((l) => l.slice(4, 7)), rotulos.map((r, i) => [i ? '' : '0', 'cabeças', r]));
  assert.ok(registros.every((l) => l[11] === ficha.coletado_em && l[14] === c.ficha));
  assert.match(registros[4][10], /\/3939\/n6\/4206504\/v\/105\/p\/2017\/c79\/2670$/);
  assert.deepEqual(registros[13].slice(4, 8), ['', 'cabeças', 'fora do levantamento', '']);
  assert.equal(registros[13][10], '');

  const linha = linhas.find((l) => l.cabecas > 0);
  for (const troca of [{ codigo: '999' }, { rebanho: 'outro' }, { ano: null }, { cabecas: -1 }, { cabecas: '0' },
    { cabecas: null }, { sinal: '-' }, { cabecas: null, sinal: '?' }]) {
    assert.throws(() => indiceDe([{ ...linha, ...troca }]), /inválida/);
  }
  assert.throws(() => indiceDe([linha, linha]), /repete/);
  assert.ok(!C.conferir(indiceDe(linhas.slice(1)), ficha).ok);
  for (const troca of [{ ano: 2001 }, { sinal: '-' }]) {
    const outras = linhas.map((l) => l.codigo === HERVAL && l.ano === 2017 ? { ...l, ...troca } : l);
    assert.ok(!C.conferir(indiceDe(outras), ficha).ok);
  }
}

async function tela() {
  const abrir = telaDe(site);
  const pop = painel('populacao_estimada', SANTOS, '2013,2026');
  const pib = painel('pib', SANTOS, '2010,2023');
  const bovinos = ppm(HERVAL, '2013,2025');
  const juntos = link(pop, bovinos, pib);
  let t = await abrir(juntos);
  assert.deepEqual((await abrir(t.estado())).paineis(), t.paineis());
  assert.doesNotMatch(t.id('pergunta-ajuda').textContent, /bovino|rebanho/i);
  const painelPpm = t.id('painel-2');
  assert.match(painelPpm.querySelector('h2').textContent, /Efetivo bovino, em cabeças/);
  assert.match(painelPpm.querySelector('.fonte').textContent, /Pesquisa da Pecuária Municipal.*Licença não declarada na origem/);
  assert.match(painelPpm.querySelector('.ressalvas').textContent, /último dia do ano/);
  assert.deepEqual(painelPpm.querySelectorAll('td').slice(0, 5).map((td) => td.textContent), rotulos);
  for (const r of rotulos) assert.ok(painelPpm.querySelector('.legenda-consulta').textContent.includes(r));
  assert.equal(painelPpm.querySelectorAll('.linha').length, 2);
  assert.equal(painelPpm.querySelectorAll('.quebra').length, 0);
  const grafico = painelPpm.querySelector('.grafico-consulta');
  assert.ok(grafico.alvos.slice(0, 5).every((a, i) => a.texto.includes(rotulos[i])));
  await t.mudar('p0-metrica', 'bovinos');
  assert.equal(t.estado(), link(ppm(SANTOS, '2013,2025'), bovinos, pib));
  assert.match(t.id('painel-1').querySelector('.entendi').textContent, /2013 a 2026 para 2013 a 2025/);
  assert.equal(t.pedidos.filter((p) => p === c.arquivo).length, 1);
  await t.mudar('p0-metrica', 'pib');
  assert.equal(t.estado(), link(painel('pib', SANTOS, '2013,2023'), bovinos, pib));
  await t.mudar('p2-metrica', 'bovinos');
  assert.match(t.id('painel-3').querySelector('.entendi').textContent, /2010 a 2023 para 2013 a 2023/);
  for (const [de, para, periodo] of [['bovinos', 'pib', '2024,2025'], ['bovinos', 'populacao_estimada', '2022,2023'],
    ['populacao_estimada', 'bovinos', '2026'], ['pib', 'bovinos', '2010,2012']]) {
    t = await abrir(link(painel(de, SANTOS, periodo)));
    await t.mudar('p0-metrica', para);
    assert.equal(t.estado(), link(painel(para, SANTOS, periodo)));
    assert.ok(t.documento.querySelector('.recusa') && !t.documento.querySelector('table'));
  }
  for (const par of [[SANTOS, BOA], [BOA, SANTOS]]) {
    t = await abrir(link(ppm(par, '2013,2025')));
    const graficos = t.documento.querySelectorAll('.multiplo');
    assert.deepEqual(graficos.map((g) => g.querySelectorAll('.ponto').length), par.map((m) => m === BOA ? 1 : 13));
    assert.deepEqual(graficos.map((g) => g.querySelectorAll('.linha').length), par.map((m) => m === BOA ? 0 : 1));
    assert.equal(t.documento.querySelectorAll('.trecho').length, 0);
    assert.equal(t.documento.querySelectorAll('.variacao').length, 1);
    assert.equal(t.documento.querySelectorAll('.ausente').length, 12);
  }
  t = await abrir(link(ppm(HERVAL, '2014', 'numero')));
  assert.equal(t.documento.querySelector('.destaque__numero').textContent, rotulos[1]);
  assert.doesNotMatch(t.id('painel-1').textContent, /ausência não é zero/);
  t = await abrir(link(ppm([HERVAL, AGUAS, SANTOS], '2017', 'barras')));
  assert.deepEqual(t.documento.querySelectorAll('.ausente').map((e) => e.textContent), [rotulos[4], 'fora do levantamento']);
  assert.equal(t.documento.querySelectorAll('.barra').length, 1);
  const acessos = () => t.documento.querySelector('.fonte').querySelectorAll('a').map((a) => a.getAttribute('href'));
  assert.deepEqual(acessos().filter((a) => a.includes('/n6/')).map((a) => a.split('/n6/')[1].split('/')[0]), [HERVAL, SANTOS]);
  t = await abrir(link(ppm(AGUAS, '2017', 'numero')));
  assert.doesNotMatch(t.documento.querySelector('.fonte').textContent, /Valores exatos/);
  assert.ok(!acessos().some((a) => a.includes('/n6/')) && acessos().includes('https://sidra.ibge.gov.br/tabela/3939'));
  for (const [arquivo, substituto] of [[c.arquivo, null], [c.ficha, null], [c.arquivo, Buffer.alloc(ler(c.arquivo).length)],
    [c.ficha, Buffer.from(JSON.stringify({ ...ficha, parquet_sha256: undefined }))],
    [c.ficha, Buffer.from(JSON.stringify({ ...ficha, arquivo: '../outro.parquet' }))]]) {
    t = await abrir(juntos, (p) => p === arquivo ? substituto : p);
    assert.ok(t.id('painel-1').querySelector('table') && t.id('painel-3').querySelector('table'));
    assert.ok(t.id('painel-2').querySelector('.recusa') && !t.id('painel-2').querySelector('table'));
  }
  t = await telaDe(sem)(link(bovinos));
  assert.match(t.documento.querySelector('.recusa').textContent, /não existe no catálogo/);
  assert.ok(!t.pedidos.some((p) => p.includes('bovinos')));
}

modelo().then(tela).catch((erro) => {
  console.error(erro);
  process.exit(1);
});
