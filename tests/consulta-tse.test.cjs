// Votação, ficha e recorte do mesmo build sintético.
const assert = require('node:assert/strict');
const { resolveObjectURL } = require('node:buffer');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { telaDe } = require('./dom.cjs');
const C = require('../web/consulta.js');
const E = require('../web/especificacao.js');

const site = process.argv[2];
const tela = telaDe(site);
const ler = (p) => fs.readFileSync(path.join(site, p));
const FICHA = 'dados/consulta/comparecimento_presidente.json';
const ficha = JSON.parse(ler(FICHA));
const cat = JSON.parse(/id="catalogo">(.*?)<\/script>/s.exec(ler('consulta/index.html'))[1]);
const serie = (catalogo) => C.serieDa(catalogo, ficha.metrica);
const [SANTOS, NOVO, AUSENTE, FORA] = ['3548500', '5101837', '5107925', '3550308'];
const pleito = (municipios = SANTOS, periodo = '2022,2026', grafico = 'barras') =>
  `p=m:comparecimento_presidente;t:n,${municipios};p:${periodo};g:${grafico}`;
const anual = 'p=m:populacao_estimada;t:n,3548500;p:2019,2021;g:linha';
const link = (...paineis) => ['v=1', ...paineis].join('&');
const botao = (t, nome) => t.documento.querySelectorAll('button').find((b) => b.textContent === nome);
const lerLinhas = async (nome) => {
  const leitor = vm.runInThisContext(ler('leitor.js').toString() + '\nLeitor');
  const b = ler(nome);
  return leitor.parquetReadObjects({ file: b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength) });
};

async function conferir() {
  const votacao = await lerLinhas('dados/tse/votacao.parquet');
  const linhas = await lerLinhas(ficha.arquivo);
  const originais = votacao.filter((l) => [2022, 2026].includes(l.ano) && l.cargo === 'presidente' && l.turno === 1)
    .map(({ codigo, ano, comparecimento }) => ({ codigo, ano, comparecimento }));
  assert.deepEqual(linhas, originais);
  assert.equal(linhas.length, 17);
  const indice = C.indexarTse(linhas, ficha);
  for (const l of linhas.filter((x) => !ficha.fora_da_dtb.includes(x.codigo))) {
    assert.equal(indice.porCodigo.get(l.codigo).get(l.ano).valor, l.comparecimento);
  }
  assert.ok(indice.porCodigo.has('5300108') && indice.porCodigo.has('2605459'));
  assert.ok(!indice.porCodigo.has(FORA));
  const trocar = (troca) => C.indexarTse([{ ...linhas[0], ...troca }, ...linhas.slice(1)], ficha);
  for (const comparecimento of [null, undefined, '1', NaN, false, -1, 1.5, 2 ** 53]) assert.throws(() => trocar({ comparecimento }), /inválida/);
  for (const codigo of [3548500, '123456', '9900000', '123456x']) assert.throws(() => trocar({ codigo }), /inválida/);
  for (const ano of [2024, '2022', 2027]) assert.throws(() => trocar({ ano }), /inválida/);
  assert.throws(() => C.indexarTse([...linhas, linhas[0]], ficha), /repete/);
  assert.throws(() => C.indexarTse(linhas.slice(1), ficha), /diferentes/);
  const zero = C.indexarTse(linhas.map((l) => l.codigo === SANTOS ? { ...l, comparecimento: 0 } : l), ficha);
  for (const [periodo, esperado] of [['2022,2026', [2022, 2026]], ['2020,2029', [2022, 2026]], ['2022,2025', [2022]], ['2024,2028', [2026]]]) {
    const pedido = link(pleito([SANTOS, NOVO, AUSENTE], periodo));
    const v = C.abrir(cat, [], pedido).paineis[0];
    assert.ok(v.ok);
    assert.equal(E.serializar(E.ler(pedido).estado).texto, pedido);
    const m = C.executar(zero, v.consulta, serie(cat), ficha);
    assert.deepEqual(m.anos, esperado);
    assert.equal(v.ressalvas.some((r) => r.texto.includes('limites municipais')), esperado.length === 2);
    for (const ano of esperado) {
      assert.equal(m.celulas[SANTOS][ano].valor, 0);
      assert.equal(m.celulas[NOVO][ano].situacao, ano === 2022 ? 'sem_eleicao' : 'valor');
      assert.equal(m.celulas[AUSENTE][ano].situacao, 'ausente_tse');
    }
  }
}

async function selecao() {
  for (const periodo of ['2020', '2024', '2023,2025', '2027,2030']) {
    const t = await tela(link(anual, pleito(SANTOS, periodo)));
    assert.match(t.id('painel-2').textContent, /não inclui nenhuma eleição presidencial/);
    assert.ok(t.tem('p0-tabela') && !t.tem('p1-tabela') && !t.pedidos.includes(FICHA));
  }
  const linha = await tela(link(pleito(SANTOS, '2022,2026', 'linha')));
  assert.match(linha.id('painel-1').textContent, /não formam uma série anual/);
  assert.equal(linha.documento.querySelector('.sugestoes a').getAttribute('href'), '#' + link(pleito()));
  const t = await tela(link(anual));
  assert.ok(!t.pedidos.includes(FICHA));
  await t.mudar('p0-metrica', ficha.metrica);
  assert.ok(!t.tem('p0-grafico-linha') && !t.pedidos.includes(ficha.arquivo));
  await t.mudar('p0-de', '2022');
  await t.mudar('p0-ate', '2026');
  assert.equal(t.estado(), link(pleito()));
  assert.ok(t.tem('p0-tabela'));
  const fora = await tela(link(pleito(FORA)));
  assert.match(fora.id('painel-1').textContent, /divisão territorial atual/);
  const misto = link(anual, pleito([SANTOS, NOVO, AUSENTE]), pleito(NOVO, '2022', 'numero'));
  const outro = await tela(misto);
  assert.equal(outro.estado(), misto);
  for (const p of [FICHA, ficha.arquivo]) assert.equal(outro.pedidos.filter((n) => n === p).length, 1);
  assert.equal(outro.documento.querySelectorAll('.tabela').length, 3);
  assert.match(outro.id('p1-tabela').textContent, /sem eleição no município.*fora da coleta do TSE/);
  assert.match(outro.id('painel-2').textContent, /limites municipais/);
  assert.match(outro.id('painel-3').textContent, /sem eleição no município/);
  assert.doesNotMatch(outro.id('painel-3').textContent, /IBGE não publicou|planilha|NaN|undefined|2026Detalhe da apuração/);
  assert.equal(outro.id('painel-2').querySelectorAll('.grafico').length, 3);
  for (const ano of [2022, 2026]) assert.ok(outro.id('painel-2').textContent.includes(ficha.anos[ano].data));
}

async function falhas() {
  const pedido = link(anual, pleito());
  for (const alvo of [FICHA, ficha.arquivo]) {
    const bytes = ler(alvo);
    const trocado = Buffer.from(bytes);
    trocado[trocado.length - 1] ^= 1;
    for (const corrompido of [null, trocado, bytes.subarray(1)]) {
      let falhou = true;
      const t = await tela(pedido, (p) => p === alvo && falhou ? corrompido : p);
      assert.ok(t.tem('p0-tabela') && !t.tem('p1-tabela'));
      if (alvo === FICHA) assert.ok(!t.pedidos.includes(ficha.arquivo));
      const tabela = t.id('p0-tabela');
      falhou = false;
      botao(t, 'Tentar de novo').click();
      await t.assentar();
      assert.equal(t.id('p0-tabela'), tabela);
      assert.ok(t.tem('p1-tabela'));
    }
  }
  for (const k of ['ficha_bytes', 'ficha_sha256', 'parquet_bytes', 'parquet_sha256']) {
    const sem = await telaDe(site, '', (catalogo) => { delete serie(catalogo)[k]; })(pedido);
    assert.ok(sem.tem('p0-tabela') && !sem.tem('p1-tabela') && !sem.pedidos.includes(ficha.arquivo));
  }
  const sem = await tela(pedido, (p) => p, {});
  assert.ok(sem.tem('p0-tabela') && !sem.tem('p1-tabela') && !sem.pedidos.includes(ficha.arquivo));
  assert.match(sem.id('painel-2').textContent, /não consegue conferir o SHA-256/);
  let falhou = true;
  const t = await tela(pedido, (p) => p === 'dados/ibge/populacao_por_ano.parquet' && falhou ? null : p);
  assert.ok(!t.tem('p0-tabela') && t.tem('p1-tabela'));
  const tabela = t.id('p1-tabela');
  falhou = false;
  botao(t, 'Tentar de novo').click();
  await t.assentar();
  assert.ok(t.tem('p0-tabela'));
  assert.equal(t.id('p1-tabela'), tabela);
  assert.equal(t.pedidos.filter((p) => p === FICHA).length, 1);
}

async function pendente(alvo, primeiro, segundo) {
  let liberar;
  const bloqueada = new Promise((resolve) => { liberar = resolve; });
  const t = await tela('', (p) => p === alvo ? bloqueada : p);
  t.seguir('#' + link(primeiro, segundo, anual));
  for (let k = 0; k < 200 && (!t.tem('p1-tabela') || !t.tem('p2-tabela')); k += 1) await new Promise((r) => setTimeout(r, 5));
  assert.ok(!t.tem('p0-tabela') && t.tem('p1-tabela') && t.tem('p2-tabela'));
  const tabela = t.id('p1-tabela');
  const busca = t.id('p0-busca');
  busca.focus();
  busca.value = 'Boa';
  busca.disparar('input');
  busca.disparar('keydown', { key: 'ArrowDown' });
  const opcao = () => t.id('p0-busca-opcoes').querySelector('button');
  assert.equal(t.documento.activeElement, opcao());
  assert.equal(opcao().getAttribute('data-codigo'), NOVO);
  liberar(alvo);
  await t.assentar();
  assert.equal(t.id('p1-tabela'), tabela);
  assert.equal(t.id('p0-busca').value, 'Boa');
  assert.ok(t.tem('p0-tabela'));
  assert.ok(t.documento.activeElement === opcao(), 'a opção de município deve conservar o foco após a leitura');
  t.documento.activeElement.click();
  await t.assentar();
  assert.equal(t.estado(), link(primeiro.replace(SANTOS, [SANTOS, NOVO].join(',')), segundo, anual));
  assert.equal(t.foco(), 'p0-busca');
}

async function escolherEnquantoCarrega(novo) {
  let liberar;
  const bloqueada = new Promise((resolve) => { liberar = resolve; });
  const t = await tela(novo ? '' : link(anual.replace('2021', '2026')), (p) => p === FICHA ? bloqueada : p);
  if (novo) t.seguir('#' + link(anual, pleito()));
  else {
    const seletor = t.id('p0-metrica');
    seletor.focus();
    seletor.value = ficha.metrica;
    seletor.disparar('change');
  }
  for (let k = 0; k < 200 && (!t.pedidos.includes(FICHA) || (novo && !t.tem('p0-tabela'))); k += 1) {
    await new Promise((r) => setTimeout(r, 5));
  }
  assert.ok(t.pedidos.includes(FICHA));
  const id = novo ? 'novo-busca' : 'p0-busca';
  const busca = t.id(id);
  busca.focus();
  busca.value = 'Boa';
  busca.disparar('input');
  busca.disparar('keydown', { key: 'ArrowDown' });
  assert.equal(t.documento.activeElement.getAttribute('data-codigo'), NOVO);
  liberar(FICHA);
  await t.assentar();
  assert.equal(t.documento.activeElement.getAttribute('data-codigo'), NOVO);
  t.documento.activeElement.click();
  await t.assentar();
  if (novo) assert.equal(t.estado(), link(anual, pleito(), anual.replace(SANTOS, NOVO)));
  else assert.ok(t.estado().includes(SANTOS + ',' + NOVO));
}

async function edicaoEmCache() {
  let liberar;
  const bloqueada = new Promise((resolve) => { liberar = resolve; });
  const arquivo = 'dados/ibge/populacao_por_ano.parquet';
  const t = await tela(link(pleito()), (p) => p === arquivo ? bloqueada : p);
  t.seguir('#' + link(pleito(), anual));
  for (let k = 0; k < 200 && !t.tem('p1-busca'); k += 1) await new Promise((r) => setTimeout(r, 5));
  assert.ok(t.tem('p0-tabela') && t.tem('p1-busca') && !t.tem('p1-tabela'));
  t.id('p0-ate').value = '2022';
  t.id('p0-ate').disparar('change');
  await new Promise((r) => setTimeout(r, 10));
  assert.ok(t.tem('p0-tabela') && !t.tem('p1-tabela'));
  assert.doesNotMatch(t.id('p0-tabela').textContent, /2026/);
  liberar(arquivo);
  await t.assentar();
  assert.ok(t.tem('p1-tabela'));
  assert.equal(t.pedidos.filter((p) => p === ficha.arquivo).length, 1);
}

async function listaAtrasada(navegar) {
  let liberar, pedidos = 0;
  const bloqueada = new Promise((resolve) => { liberar = resolve; });
  const lista = 'dados/municipios.json';
  const incompleta = Buffer.from(JSON.stringify(JSON.parse(ler(lista)).slice(1)));
  const t = await tela(link(pleito()), (p) => p !== lista ? p : [incompleta, bloqueada, p][pedidos++]);
  const tentar = botao(t, 'Tentar de novo');
  tentar.click();
  if (navegar) t.seguir('#' + link(anual));
  else tentar.click();
  for (let k = 0; k < 200 && !t.tem('p0-tabela'); k += 1) await new Promise((r) => setTimeout(r, 5));
  const tabela = t.id('p0-tabela');
  assert.ok(tabela);
  t.id('p0-busca').value = 'Boa';
  t.id('p0-busca').disparar('input');
  liberar(incompleta);
  await t.assentar();
  assert.equal(t.id('p0-busca').value, 'Boa');
  assert.equal(t.id('p0-tabela'), tabela);
}

async function listaCompartilhada(posicao, primeiro) {
  let liberar, pedidos = 0;
  const bloqueada = new Promise((resolve) => { liberar = resolve; });
  const lista = 'dados/municipios.json';
  const errada = Buffer.from(JSON.stringify(JSON.parse(ler(lista)).map(([c, nome, uf]) => [c, nome, c === SANTOS ? 'RJ' : uf])));
  const t = await tela(link(posicao, pleito(SANTOS, '2022,2026', 'tabela')), (p) => p !== lista ? p : [errada, bloqueada, p][pedidos++]);
  const repetir = (i) => t.id('painel-' + i).querySelectorAll('button').find((b) => b.textContent === 'Tentar de novo').click();
  repetir(primeiro);
  await new Promise((r) => setTimeout(r, 5));
  repetir(3 - primeiro);
  for (let k = 0; k < 200 && !t.tem('p' + (2 - primeiro) + '-tabela'); k += 1) await new Promise((r) => setTimeout(r, 5));
  liberar(errada);
  await t.assentar();
  assert.equal(pedidos, 3);
  for (const i of [0, 1]) assert.match(t.id('p' + i + '-tabela').textContent, /Santos \(SP\)/);
  await t.mudar('p1-ate', '2022');
  assert.match(t.id('p1-tabela').textContent, /Santos \(SP\)/);
}

async function avisoAtrasado() {
  let liberar;
  const bloqueada = new Promise((resolve) => { liberar = resolve; });
  const t = await tela(link(anual.replace('2021', '2026')), (p) => p === FICHA ? bloqueada : p);
  t.id('p0-metrica').value = ficha.metrica;
  t.id('p0-metrica').disparar('change');
  for (let k = 0; k < 200 && !t.pedidos.includes(FICHA); k += 1) await new Promise((r) => setTimeout(r, 5));
  assert.ok(t.pedidos.includes(FICHA));
  await t.mudar('p0-metrica', 'populacao_estimada');
  liberar(FICHA);
  await new Promise((r) => setTimeout(r, 60));
  assert.doesNotMatch(t.id('anuncio').textContent, /TSE/);
}

async function falhaDuranteLeitura() {
  let concluir, falhar;
  const anualPendente = new Promise((resolve) => { concluir = resolve; });
  const listaPendente = new Promise((resolve) => { falhar = resolve; });
  const lista = 'dados/municipios.json';
  const incompleta = Buffer.from(JSON.stringify(JSON.parse(ler(lista)).slice(1)));
  const t = await tela('', (p, cache) => {
    if (p === lista) return cache === 'reload' ? listaPendente : incompleta;
    return p.endsWith('populacao_por_ano.parquet') ? anualPendente : p;
  });
  t.seguir('#' + link(pleito(), anual));
  for (let k = 0; k < 200 && !botao(t, 'Tentar de novo'); k += 1) await new Promise((r) => setTimeout(r, 5));
  const tentar = botao(t, 'Tentar de novo');
  tentar.focus();
  tentar.click();
  concluir('dados/ibge/populacao_por_ano.parquet');
  await t.assentar();
  falhar(null);
  await t.assentar();
  assert.ok(t.tem('p1-tabela'));
  assert.match(t.id('painel-1').textContent, /Não foi possível atualizar a lista/);
  assert.equal(t.documento.activeElement, botao(t, 'Tentar de novo'));
}

async function corrigirPeriodo() {
  for (const [periodo, campo] of [['2026-10', 'de'], ['2026-01-04', 'ate'], ['2026-T1', 'de']]) {
    const t = await tela(link(pleito(SANTOS, periodo)));
    assert.ok(!t.tem('p0-tabela'));
    assert.doesNotMatch(t.documento.body.textContent, /NaN/);
    await t.mudar('p0-' + campo, '2022');
    assert.equal(t.estado(), link(pleito(SANTOS, '2022')));
    assert.ok(t.tem('p0-tabela'));
  }
}

async function exportacao() {
  const pedido = link(pleito([SANTOS, NOVO, AUSENTE], '2022,2026', 'tabela'));
  const t = await telaDe(site, '', (catalogo) => { serie(catalogo).mantida = true; })(pedido);
  const arquivos = [];
  const criar = t.documento.createElement;
  t.documento.createElement = (nome) => {
    if (nome !== 'canvas') return criar(nome);
    const textos = [];
    const ctx = { fillRect() {}, measureText: () => ({ width: 100 }), fillText: (s) => textos.push(s) };
    return { getContext: () => ctx, toBlob: (pronto, type) => pronto(new Blob([textos.join('\n')], { type })) };
  };
  t.documento.body.addEventListener('click', ({ target }) => {
    if (target.getAttribute('download')) arquivos.push(resolveObjectURL(target.getAttribute('href')));
  });
  botao(t, 'Baixar CSV').click();
  botao(t, 'Baixar PNG').click();
  for (let k = 0; k < 100 && arquivos.length < 2; k += 1) await new Promise((r) => setTimeout(r, 5));
  const [csv, png] = await Promise.all(arquivos.map((a) => a.text()));
  assert.ok(csv.includes(ficha.parquet_sha256) && csv.includes(ficha.resumo.sha256) && csv.includes(';sim;'));
  assert.match(csv, /5101837;2022;;eleitores;sem eleição/);
  assert.match(csv, /5107925;2026;;eleitores;município fora/);
  assert.equal(csv.trim().split('\n').length, 7);
  assert.ok(png.includes(pedido) && png.includes('mantida'));
  for (const texto of [csv, png]) {
    for (const trecho of ['Tribunal Superior Eleitoral', 'CC BY', 'eleitores', 'voto em trânsito', 'limites municipais',
      'votos válidos', 'exterior', 'suplementares', 'retotalizar', ficha.anos[2022].data, ficha.anos[2026].data]) assert.ok(texto.includes(trecho), trecho);
    assert.doesNotMatch(texto, /undefined|NaN|do IBGE|planilha/i);
  }
}

(async () => {
  await conferir();
  await selecao();
  await falhas();
  const posicao = 'p=m:estabelecimentos;t:n,3548500;p:2026-12-23;g:barras';
  await pendente(FICHA, pleito(), posicao);
  await pendente('dados/consulta/estabelecimentos.json', posicao, pleito());
  await escolherEnquantoCarrega(true);
  await escolherEnquantoCarrega(false);
  await listaAtrasada(false);
  await listaAtrasada(true);
  await edicaoEmCache();
  await listaCompartilhada(posicao, 1);
  await listaCompartilhada(posicao, 2);
  await avisoAtrasado();
  await falhaDuranteLeitura();
  await corrigirPeriodo();
  await exportacao();
})().catch((e) => { console.error(e); process.exit(1); });
