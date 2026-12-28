// Site sintético de test_consulta.py. Os eventos de toque terminam com pointerleave, mesmo num toque sem arraste.
const assert = require('node:assert/strict');
const { telaDe } = require('./dom.cjs');

async function principal() {
  const abrir = telaDe(process.argv[2]);
  const t = await abrir('v=1&p=m:bovinos;t:n,4206504;p:2013,2025;g:linha'
    + '&p=m:populacao_estimada;t:n,3548500;p:2013,2026;g:barras&p=m:bovinos;t:n,4206504,3548500;p:2017;g:barras');
  const [linha, colunas, barras] = t.documento.querySelectorAll('.grafico-consulta');
  const dica = t.documento.querySelector('.dica');
  const mira = (g) => g.querySelector('.mira');
  const visivel = (g) => mira(g).getAttribute('visibility') === 'visible';
  const fechado = () => assert.ok(dica.hidden && ![linha, colunas, barras].some(visivel));
  const livre = () => assert.fail('não interceptar o gesto nem o Tab');
  const toque = (g, k) => {
    const { x, y } = g.alvos[k];
    const dedo = { pointerType: 'touch', pointerId: 1, isPrimary: true, clientX: x, clientY: y ?? 20, preventDefault: livre };
    for (const tipo of ['pointerdown', 'pointerup', 'pointerleave']) g.disparar(tipo, dedo);
    assert.ok(!dica.hidden && visivel(g));
    assert.equal(dica.textContent, g.alvos[k].texto);
    if (g.eixo === 'x') assert.equal(Number(mira(g).getAttribute('x1')), x);
  };

  toque(linha, 0);
  assert.equal(dica.textContent, '0 (arredondado) · 2013');
  toque(linha, 4);
  assert.equal(dica.textContent, 'sigilo (X) · 2017');
  t.id('p0-titulo').disparar('pointerdown', { pointerType: 'touch', preventDefault: livre });
  fechado();
  toque(colunas, 9);
  assert.equal(dica.textContent, 'sem dado no ano · 2022');
  toque(colunas, 11);
  assert.match(dica.textContent, /2024 · começo de trecho/);
  toque(barras, 1);
  assert.match(dica.textContent, /^sigilo \(X\).*2017$/);
  assert.ok(!visivel(colunas));
  t.documento.body.disparar('keydown', { key: 'Escape' });
  fechado();

  const png = t.id('painel-3').querySelectorAll('.exportar button').find((b) => b.textContent === 'Baixar PNG');
  png.focus();
  barras.disparar('pointermove', { pointerType: 'mouse', clientY: barras.alvos[0].y });
  png.click();
  assert.ok(visivel(barras), 'o PNG não mexe na mira da tela');
  assert.ok(t.documento.svgDoPng.querySelector('.barra') && !mira(t.documento.svgDoPng), 'o PNG leva a barra sem a mira');

  const dedo = { pointerType: 'touch', pointerId: 1, isPrimary: true, clientX: 100, clientY: 20, preventDefault: livre };
  for (const [tipo, dados] of [['pointermove', { clientY: 65 }], ['pointercancel', {}],
    ['pointerdown', { isPrimary: false, pointerId: 2 }], ['scroll', {}]]) {
    linha.disparar('pointerdown', dedo);
    linha.disparar(tipo, { ...dedo, ...dados });
    linha.disparar('pointerup', dedo);
    fechado();
  }

  const leitura = t.id('painel-1').querySelector('figure .sr-only');
  assert.equal(leitura.getAttribute('aria-live'), 'polite');
  assert.equal(linha.getAttribute('tabindex'), '0');
  linha.focus();
  linha.disparar('keydown', { key: 'Tab', preventDefault: livre });
  for (const [key, k] of [['Home', 0], ['ArrowRight', 1], ['ArrowDown', 2], ['End', 12], ['ArrowUp', 11], ['ArrowLeft', 10]]) {
    let tratada = false;
    linha.disparar('keydown', { key, preventDefault() { tratada = true; } });
    assert.ok(tratada && visivel(linha));
    assert.equal(dica.textContent, linha.alvos[k].texto);
    assert.equal(leitura.textContent, dica.textContent);
  }
  t.documento.body.disparar('scroll');
  fechado();
  linha.disparar('keydown', { key: 'Home' });
  colunas.disparar('pointermove', { pointerType: 'mouse', clientX: colunas.alvos[9].x });
  assert.ok(visivel(colunas) && !visivel(linha));
  assert.equal(dica.textContent, 'sem dado no ano · 2022');
  colunas.disparar('pointerleave', { pointerType: 'mouse' });
  fechado();
  toque(barras, 0);
  t.janela.innerWidth = 390;
  barras.getBoundingClientRect = () => ({ width: 364 });
  for (const f of t.janela.ouvintes.resize) f();
  fechado();
  await new Promise((resolve) => setTimeout(resolve, 180));
  const svg = barras.querySelector('svg');
  assert.equal(svg.viewBox.baseVal.width, 364);
  svg.getBoundingClientRect = () => ({ left: 0, top: 0, width: 364, height: 96, bottom: 96 });
  dica.offsetHeight = 54;
  dica.offsetWidth = 288;
  toque(barras, 1);
  assert.ok(parseFloat(dica.style.top) >= 92, 'a dica deixa livre a linha inteira da segunda barra');
  assert.ok(parseFloat(dica.style.left) + dica.offsetWidth <= t.janela.innerWidth);
  t.janela.innerHeight = 390;
  const anuncio = t.id('painel-3').querySelector('figure .sr-only');
  for (const [key, top, k] of [['Home', -48, 0], ['End', 342, 1]]) {
    svg.getBoundingClientRect = () => ({ left: 0, top, width: 364, height: 96, bottom: top + 96 });
    barras.disparar('keydown', { key });
    assert.equal(anuncio.textContent, barras.alvos[k].texto);
    fechado();
    barras.disparar('keydown', { key: k ? 'ArrowUp' : 'ArrowDown' });
    assert.ok(visivel(barras) && !dica.hidden);
  }
  toque(linha, 4);
  await t.mudar('p0-grafico-tabela', 'tabela');
  assert.ok(!linha.isConnected && t.id('painel-1').querySelector('table'));
  fechado();
}

principal().catch((erro) => { console.error(erro); process.exit(1); });
