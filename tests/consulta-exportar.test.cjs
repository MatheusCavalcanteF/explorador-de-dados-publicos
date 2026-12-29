// Os mesmos botões e arquivos do site sintético. No lugar dos pixels, guardamos os textos desenhados.
const assert = require('node:assert/strict');
const { resolveObjectURL } = require('node:buffer');
const fs = require('node:fs');
const path = require('node:path');
const { telaDe } = require('./dom.cjs');

const [site, pib, completo] = process.argv.slice(2);
const pagina = 'https://exemplo.org/site/consulta/';
const parametros = '?pergunta=ignorar';
const pop = 'p=m:populacao_estimada;t:n,3548500;p:2021,2024;g:linha';
const ppm = (nome) => `p=m:${nome};t:n,4206504,3500600;p:2013,2017;g:tabela`;
const link = (...paineis) => ['v=1', ...paineis].join('&');
const botao = (t, i, nome) => t.id(`painel-${i}`).querySelectorAll('.exportar button').find((b) => b.textContent === nome);

function exportador(t) {
  const criar = t.documento.createElement;
  const imagens = [];
  const arquivos = [];
  t.contexto.Image = class { set src(url) { imagens.push(this); } };
  t.documento.createElement = (nome) => {
    if (nome !== 'canvas') return criar(nome);
    const textos = [];
    const ctx = { fillRect() {}, drawImage() {}, measureText: () => ({ width: 100 }), fillText: (s) => textos.push(s) };
    return { getContext: () => ctx, toBlob: (pronto, type) => pronto(new Blob([textos.join('\n')], { type })) };
  };
  t.documento.body.addEventListener('click', ({ target }) => {
    if (target.getAttribute('download')) arquivos.push(resolveObjectURL(target.getAttribute('href')));
  });
  return async (i, durante) => {
    botao(t, i, 'Baixar CSV').click();
    botao(t, i, 'Baixar PNG').click();
    if (durante) {
      assert.ok(imagens.length);
      await durante();
    }
    for (const imagem of imagens.splice(0)) imagem.onload();
    await t.assentar();
    const [csv, png] = arquivos.splice(0);
    assert.equal(csv.type, 'text/csv;charset=utf-8');
    assert.equal(png.type, 'image/png');
    return { png: (await png.text()).replaceAll('\u00a0', ' '), csv: await csv.text() };
  };
}

function trocarFicha(pasta, arquivo, mudar) {
  const ficha = JSON.parse(fs.readFileSync(path.join(pasta, arquivo), 'utf-8'));
  mudar(ficha);
  return (p) => p === arquivo ? Buffer.from(JSON.stringify(ficha)) : p;
}

async function recortes() {
  const abrir = telaDe(site, parametros);
  const datas = trocarFicha(site, 'dados/ibge/populacao_por_ano.json', (f) => {
    f.anos[2021].coletado_em = '2026-05-02T12:00:00Z';
    f.anos[2024].coletado_em = '2026-05-01T13:00:00Z';
  });
  const estado = link(pop.replace(';t:', ';k:populacao;t:'), ppm('bovinos'), ppm('ovinos'));
  const t = await abrir(estado, datas);
  t.id('pergunta-texto').value = 'não exportar';
  let copia;
  t.contexto.navigator.clipboard = { writeText: async (url) => { copia = url; } };
  botao(t, 2, 'Copiar link').click();
  assert.equal(copia, pagina + parametros + '#' + estado);
  const baixar = exportador(t);
  const rebanhos = [];
  for (const [i, nome, rotulo, categoria] of [[2, 'bovinos', 'Efetivo bovino', 2670], [3, 'ovinos', 'Efetivo ovino', 2677]]) {
    const arquivos = await baixar(i);
    const { png, csv } = arquivos;
    assert.ok(png.includes(rotulo) && csv.includes(`;${rotulo};`));
    assert.ok(csv.includes(`/3939/n6/4206504/v/105/p/2017/c79/${categoria};`));
    assert.ok(csv.includes(`/dados/consulta/${nome}_por_ano.json`));
    for (const sinal of ['0 (arredondado)', 'zero declarado (-)', 'não se aplica (..)', 'indisponível (...)', 'sigilo (X)', 'fora do levantamento']) {
      assert.ok(png.includes(sinal) && csv.includes(sinal));
    }
    assert.match(csv, /;4206504;2017;;cabeças;sigilo \(X\);/);
    assert.match(csv, /;3500600;2017;;cabeças;fora do levantamento;/);
    rebanhos.push([ppm(nome), arquivos]);
  }
  const populacao = await baixar(1, () => t.mudar('p0-ate', '2026'));
  assert.ok(t.estado().includes('2021,2026'));
  for (const [painel, arquivos] of [[pop, populacao], ...rebanhos]) {
    const url = new URL(arquivos.png.split('\n').at(-1));
    assert.equal(url.href, pagina + '#' + link(painel));
    const reaberto = await telaDe(site)(url.hash.slice(1), datas);
    assert.deepEqual(await exportador(reaberto)(1), arquivos);
    assert.doesNotMatch(arquivos.png + arquivos.csv, /ignorar|não exportar/);
  }
  assert.match(populacao.png, /Unidade: pessoas\./);
  assert.match(populacao.png, /Coleta: de 01\/05\/2026, 10:00 \(Brasília\) a 02\/05\/2026, 09:00 \(Brasília\)/);
  assert.match(populacao.png, /Quebra de série em 2024/);
  assert.match(populacao.png, /Sem estimativa do IBGE em 2022 e 2023/);
  assert.match(populacao.csv, /;3548500;2022;;pessoas;sem estimativa do IBGE no ano;/);
  assert.equal(populacao.csv.trimEnd().split('\r\n').length, 5);
}

async function notaSemAnos() {
  const texto = 'Nota válida em toda a série municipal.';
  const abrir = telaDe(site, '', (catalogo) => {
    const serie = catalogo.cruzamentos_da_origem.find((c) => c.id === 'ibge_pop_ano');
    serie.notas = [{ municipios: ['3548500'], ressalva: texto }];
  });
  const t = await abrir(link('p=m:populacao_estimada;t:n,3548500,4206504;p:2024,2025;g:tabela'));
  assert.ok(t.id('painel-1').textContent.includes('Santos (SP). ' + texto));
  const { png, csv } = await exportador(t)(1);
  assert.ok(png.includes('Nota: Santos (SP) (ver a página).'));
  const linhas = csv.trimEnd().split('\r\n').slice(1);
  assert.equal(linhas.length, 4);
  for (const linha of linhas) assert.equal(linha.includes(texto), linha.includes(';3548500;'));
}

async function valores() {
  const total = 'p=m:pib;t:n,2404507,5101837;p:2012;g:barras';
  const t = await telaDe(pib)(link(total));
  const { png, csv } = await exportador(t)(1);
  assert.ok(png.endsWith(pagina + '#' + link(total)));
  assert.match(png, /Boa Esperança do Norte \(MT\) sem valor: 2012/);
  assert.match(t.documento.svgDoPng.textContent.replaceAll('\u00a0', ' '), /−R\$ 19\.046\.434/);
  assert.match(csv, /;2404507;2012;-19046434;R\$;/);
  assert.match(csv, /;5101837;2012;;R\$;sem valor do IBGE para o município no ano/);

  const abrir = telaDe(completo);
  const individual = link('p=m:pib_per_capita;t:n,3548500;p:2023;g:numero');
  const atual = await exportador(await abrir(individual))(1);
  assert.match(atual.png, /R\$ 10\.000,00/);
  assert.match(atual.png, /Censo 2022 para o PIB de 2023/);
  assert.match(atual.png, /valores municipais\. As referências da UF e do Brasil ficam na página e no CSV/);
  assert.doesNotMatch(atual.png, /37\.000|28\.000/);
  assert.match(atual.csv, /;Censo;2022;SP;37000;;28000;/);
  const antiga = trocarFicha(completo, 'dados/consulta/pib_per_capita_por_ano.json', (f) => { delete f.referencias; });
  const sem = await exportador(await abrir(individual, antiga))(1);
  assert.match(sem.png, /R\$ 10\.000,00/);
  assert.doesNotMatch(sem.png + sem.csv, /Censo|uf_referencia|referências da UF/);
  const futuro = await exportador(await abrir(individual.replace('2023;g:numero', '2023,2024;g:tabela')))(1);
  assert.match(futuro.png, /Sem dado em 2024: o último ano coletado da fonte é 2023/);
  assert.match(futuro.csv, /;3548500;2024;;R\$;ano depois do último coletado;/);
}

recortes().then(notaSemAnos).then(valores).catch((erro) => {
  console.error(erro);
  process.exit(1);
});
