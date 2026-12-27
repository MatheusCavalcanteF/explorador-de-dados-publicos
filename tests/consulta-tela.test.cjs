// A tela de web/consulta.js com vários painéis: acrescentar, tirar, os limites do link, o foco e o histórico. Roda no
// Node com o DOM mínimo de tests/dom.cjs, com os scripts e os arquivos do site construído, sem navegador e sem rede.
// Chamado por tests/test_consulta.py, com a pasta do site no primeiro argumento e, no segundo, o Parquet da série em
// outra coleta: os mesmos municípios e anos, com outros valores.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const E = require('../web/especificacao.js');
const { abrir } = require('./dom.cjs');

const [site, outraColeta] = process.argv.slice(2);
const pagina = fs.readFileSync(path.join(site, 'consulta/index.html'), 'utf-8');
const doHtml = (padrao) => padrao.exec(pagina)[1];
const FIXOS = [['h1', 'titulo', doHtml(/<h1[^>]*id="titulo">(.*?)<\/h1>/)], ['p', 'lead', doHtml(/<p[^>]*id="lead">(.*?)<\/p>/)], ['div', 'pergunta'], ['div', 'entendido'],
  ['main', 'paineis'], ['p', 'anuncio'], ['script', 'catalogo', doHtml(/<script type="application\/json" id="catalogo">(.*?)<\/script>/s)]];
const SCRIPTS = [...pagina.matchAll(/<script src="\.\.\/([\w.]+)" defer>/g)].map((m) => fs.readFileSync(path.join(site, m[1]), 'utf-8'));
const [SANTOS, HERVAL, BOA, SORRISO] = ['3548500', '4206504', '5101837', '5107925'];
const P = (codigos, periodo = '2013,2026', grafico = 'linha') => `p=m:populacao_estimada;t:n,${codigos};p:${periodo};g:${grafico}`;
const link = (...paineis) => ['v=1', ...paineis].join('&');

const ate = async (condicao, oque) => {
  for (let k = 0; k < 400; k += 1) {
    if (condicao()) return;
    await new Promise((r) => setTimeout(r, 5));
  }
  throw new Error(`não aconteceu: ${oque}`);
};

// `buscar` troca o caminho pedido por outro, por null (não existe) ou pelos bytes que o navegador recebe.
const abrirTela = async (estado, buscar = (p) => p, cripto = undefined) => {
  const t = abrir({ fixos: FIXOS, scripts: SCRIPTS, estado, cripto, buscar: (caminho, cache) => {
    const achado = buscar(caminho, cache);
    if (Buffer.isBuffer(achado)) return achado;
    const alvo = path.join(site, achado || 'nao-existe');
    return fs.existsSync(alvo) ? fs.readFileSync(alvo) : null;
  } });
  const id = (nome) => t.documento.getElementById(nome);
  const tela = {
    ...t,
    id,
    tem: (nome) => Boolean(id(nome)),
    estado: () => t.lugar.hash.slice(1),
    foco: () => t.documento.activeElement.id,
    paineis: () => t.documento.querySelectorAll('.resultado').map((e) => e.querySelector('h2').textContent),
    avisos: () => t.documento.querySelectorAll('.nota--aviso'),
    // A tela se refaz depois de promessas já resolvidas: basta deixar a fila andar.
    assentar: async () => { await new Promise((r) => setTimeout(r, 5)); await ate(() => !t.documento.querySelector('.carregando'), 'fim da leitura da série'); },
    clicar: async (nome) => { assert.ok(id(nome), `não há #${nome}`); id(nome).click(); await tela.assentar(); },
    escolher: async (campo, texto) => {
      id(campo).focus();
      id(campo).value = texto;
      id(campo).disparar('input');
      id(campo).disparar('keydown', { key: 'Enter' });
      await tela.assentar();
    },
    perguntar: async (texto) => { id('pergunta-texto').focus(); id('pergunta-texto').value = texto; id('pergunta-enviar').disparar('submit'); await tela.assentar(); },
    resposta: () => id('pergunta-resposta'),
    mudar: async (campo, valor) => { id(campo).focus(); id(campo).value = valor; id(campo).disparar('change'); await tela.assentar(); },
    voltar: async () => { t.historico.back(); await tela.assentar(); },
    avancar: async () => { t.historico.forward(); await tela.assentar(); },
    dito: async (texto) => ate(() => id('anuncio').textContent === texto, `anúncio "${texto}", e não "${id('anuncio').textContent}"`),
  };
  await ate(() => t.documento.querySelector('.resultado') || t.documento.querySelector('.inicio') || t.documento.querySelector('.recusa'), 'primeira tela');
  await tela.assentar();
  return tela;
};

// Um painel recusado (dimensões que não existem), com o recheio que leva o estado a exatamente `total` caracteres.
const recheio = (total, resto) => {
  const alvo = total - resto.length - 1;
  for (let n = 1; n < 145; n += 1) {
    for (let fim = 1; fim <= 16; fim += 1) {
      const valores = Array.from({ length: n }, (_, k) => `V${String(k).padStart(3, '0')}xxxxxxxx`).concat('Z'.repeat(fim));
      const filtros = [];
      for (let k = 0; k < valores.length; k += E.LIMITES.valores) filtros.push(`f:d${String.fromCharCode(97 + filtros.length)}=${valores.slice(k, k + E.LIMITES.valores).join(',')}`);
      const painel = `p=m:populacao_estimada;t:n,${SANTOS};${filtros.join(';')};p:2026;g:tabela`;
      if (painel.length === alvo) return painel;
    }
  }
  throw new Error('sem recheio');
};

const principal = async () => {
  // ------------------------------------------------ acrescentar: outro município, com o contexto do painel
  let t = await abrirTela(link(P(SANTOS, '2013,2026', 'barras')));
  assert.equal(t.paineis().length, 1);
  assert.ok(!t.tem('p0-tirar'), 'um painel só não se tira');
  assert.match(t.id('novo').textContent, /a métrica, o período e o gráfico deste painel\. Depois, mude nele o que quiser: este fica como está\./);
  assert.match(t.id('novo').textContent, /Em branco, repete Santos \(SP\)\..*1 de 12 painéis neste link/);
  await t.clicar('ir-para-novo');
  assert.equal(t.foco(), 'novo-busca', 'o botão da placa leva ao campo');
  await t.escolher('novo-busca', 'Herval');
  assert.equal(t.estado(), link(P(SANTOS, '2013,2026', 'barras'), P(HERVAL, '2013,2026', 'barras')));
  assert.equal(t.paineis().length, 2);
  assert.match(t.paineis()[1], /^Painel 2: População estimada de Herval d'Oeste/);
  assert.equal(t.foco(), 'p1-titulo');
  assert.equal(t.documento.rolagens.at(-1), 'p1-titulo');
  await t.dito('Painel 2 acrescentado. O botão Voltar do navegador desfaz.');
  assert.equal(t.id('titulo').textContent, 'Consulta');

  // O botão, com o campo em branco, repete o último painel; com um nome digitado e não escolhido, pede a escolha.
  t.id('novo-busca').value = 'Boa';
  await t.clicar('novo-acrescentar');
  assert.equal(t.paineis().length, 2);
  assert.match(t.id('novo-busca-aviso').textContent, /^Escolha o município na lista, ou apague o texto para repetir Herval/);
  assert.equal(t.foco(), 'novo-busca');
  t.id('novo-busca').value = '';
  const primeiro = t.id('painel-1');
  await t.clicar('novo-acrescentar');
  assert.equal(t.estado(), link(P(SANTOS, '2013,2026', 'barras'), ...Array(2).fill(P(HERVAL, '2013,2026', 'barras'))));

  // ------------------------------------------------ cada painel por si
  // Editar um não refaz os outros: a seção do painel 1 é o mesmo elemento, e não saiu da página.
  t.documento.retirados.length = 0;
  await t.mudar('p2-de', '2024');
  await t.mudar('p2-grafico-tabela', 'tabela');
  assert.equal(t.estado(), link(P(SANTOS, '2013,2026', 'barras'), P(HERVAL, '2013,2026', 'barras'), P(HERVAL, '2024,2026', 'tabela')));
  assert.ok(t.id('painel-1') === primeiro, 'o painel 1 não é refeito');
  assert.ok(!t.documento.retirados.includes(primeiro), 'nem sai da página');
  assert.equal(t.foco(), 'p2-grafico-tabela');
  for (const n of [1, 2, 3]) {
    const s = t.id(`painel-${n}`);
    assert.ok(s.querySelector('form') && s.querySelector('table') && s.querySelector('.fonte') && s.querySelector('.exportar'), `painel ${n} completo`);
  }

  // ------------------------------------------------ voltar e avançar
  // Mudar campo não enche o histórico: o Voltar desfaz o acréscimo, com o painel como estava ao entrar.
  assert.equal(t.historico.length, 3);
  const comTres = t.estado();
  await t.voltar();
  assert.equal(t.estado(), link(P(SANTOS, '2013,2026', 'barras'), P(HERVAL, '2013,2026', 'barras')));
  assert.deepEqual([t.paineis().length, t.foco()], [2, 'p1-titulo']);
  await t.avancar();
  assert.deepEqual([t.estado(), t.paineis().length, t.foco()], [comTres, 3, 'p2-titulo']);

  // ------------------------------------------------ tirar
  await t.clicar('p1-tirar');
  assert.equal(t.estado(), link(P(SANTOS, '2013,2026', 'barras'), P(HERVAL, '2024,2026', 'tabela')));
  assert.equal(t.foco(), 'p1-titulo', 'o foco vai ao painel que tomou o lugar');
  assert.match(t.paineis()[1], /^Painel 2: .*de 2024 a 2026$/);
  await t.dito('Painel 2 removido. Ficaram 2 painéis. O botão Voltar do navegador desfaz.');
  assert.match(t.id('p0-tirar').getAttribute('aria-label'), /^Tirar painel 1: População estimada de Santos/);
  await t.clicar('p1-tirar');
  assert.deepEqual([t.estado(), t.foco()], [link(P(SANTOS, '2013,2026', 'barras')), 'p0-titulo']);
  await t.dito('Painel 2 removido. Ficou um painel. O botão Voltar do navegador desfaz.');
  assert.ok(!t.tem('p0-tirar'));
  assert.equal(t.id('titulo').textContent, 'População estimada');
  assert.ok(t.id('entendido').querySelector('#p0-entendido'), 'com um painel, a interpretação volta para a placa');
  await t.voltar();
  await t.voltar();
  assert.deepEqual([t.estado(), t.paineis().length, t.foco()], [comTres, 3, 'p1-titulo']);
  // Tirar o último dos três leva ao anterior.
  await t.clicar('p2-tirar');
  assert.equal(t.foco(), 'p1-titulo');

  // ------------------------------------------------ 12 painéis
  t = await abrirTela(link(...Array(11).fill(P(SANTOS, '2026', 'numero'))));
  await t.clicar('novo-acrescentar');
  assert.equal(t.paineis().length, E.LIMITES.paineis);
  await t.dito('Painel 12 acrescentado, o último que cabe neste link. O botão Voltar do navegador desfaz.');
  assert.ok(!t.tem('novo-acrescentar'));
  assert.match(t.id('novo').textContent, /Este link já tem 12 painéis, o máximo\. Tire um deles para acrescentar outro\./);
  await t.clicar('ir-para-novo');
  assert.equal(t.foco(), 'novo-titulo');
  await t.clicar('p0-tirar');
  assert.ok(t.id('novo-acrescentar'), 'com 11, cabe de novo');

  // ------------------------------------------------ 1.800 caracteres
  const um = link(P(SANTOS, '2026', 'numero'));
  const cheio = `${um}&${recheio(1790, um)}`;
  t = await abrirTela(cheio);
  assert.equal(t.paineis().length, 2);
  await t.clicar('novo-acrescentar');
  assert.deepEqual([t.estado(), t.paineis().length, t.historico.length], [cheio, 2, 1], 'nada muda');
  assert.equal(t.avisos().length, 1);
  assert.equal(t.avisos()[0].pai.id, 'novo-form');
  assert.equal(t.avisos()[0].getAttribute('role'), 'alert');
  assert.match(t.avisos()[0].textContent, /não cabe num link: o endereço teria 1841 caracteres, e o limite é 1800\. Tire um painel/);
  assert.equal(t.foco(), 'novo-busca');
  // O aviso sai na mudança seguinte que couber.
  await t.mudar('p0-de', '2025');
  assert.equal(t.avisos().length, 0);
  // Editar além do limite: o aviso é no próprio painel, e os campos voltam ao que o link diz.
  const dois = link(P(SANTOS, '2025,2026', 'barras'));
  const justo = `${dois}&${recheio(1797, dois)}`;
  t = await abrirTela(justo);
  await t.escolher('p0-busca', 'Herval');
  assert.equal(t.estado(), justo);
  assert.equal(t.avisos()[0].pai.id, 'p0-entendido');
  assert.equal(t.id('p0-entendido').querySelectorAll('.escolhido').length, 1);
  assert.deepEqual([t.foco(), t.id('p0-busca').value], ['p0-busca', '']);
  // Uma mudança em outro painel, que cabe, tira o aviso deste, que não é refeito.
  await t.mudar('p1-grafico-linha', 'linha');
  assert.equal(t.avisos().length, 0);
  // Um campo mudado no navegador e recusado não fica mostrando o que o link não tem.
  const cinco = link(P(SANTOS, '2026', 'barras'));
  t = await abrirTela(`${cinco}&${recheio(1798, cinco)}`);
  await t.mudar('p0-de', '2020');
  assert.equal(t.avisos().length, 1);
  assert.equal(t.id('p0-de').value, '2026');

  // ------------------------------------------------ painéis recusados
  // A base é o último painel com resultado, e a sugestão da recusa leva o estado de agora dos outros painéis.
  t = await abrirTela(link(P(SANTOS), P(HERVAL, '2010')));
  assert.match(t.id('novo').textContent, /o gráfico do painel 1\./);
  await t.mudar('p0-grafico-tabela', 'tabela');
  const sugestao = t.id('painel-2').querySelector('.sugestoes a').getAttribute('href');
  assert.ok(sugestao.startsWith(`#${link(P(SANTOS, '2013,2026', 'tabela'))}&`), sugestao);
  t.seguir(sugestao);
  await t.assentar();
  assert.deepEqual([t.foco(), t.documento.rolagens.at(-1)], ['p1-titulo', 'p1-titulo'], 'a leitura vai ao painel que mudou');
  // Nenhum painel com resultado: não há o que repetir, e o município escolhido entra com a série inteira.
  t = await abrirTela(link(P(SANTOS, '2010')));
  await t.clicar('novo-acrescentar');
  assert.equal(t.paineis().length, 1);
  assert.equal(t.id('novo-busca-aviso').textContent, 'Escolha um município na lista.');
  await t.escolher('novo-busca', 'Boa Esperança do Norte');
  assert.equal(t.estado(), link(P(SANTOS, '2010'), P(BOA)));

  // ------------------------------------------------ onde não há painel a comparar
  for (const [estado, buscar] of [['', undefined], ['v=1&p=lixo', undefined], [link(P(SANTOS)), (p) => (p.endsWith('.json') && p.includes('ibge') ? null : p)]]) {
    t = await abrirTela(estado, buscar);
    assert.deepEqual([t.tem('novo'), t.tem('ir-para-novo')], [false, false], estado);
  }
  // ------------------------------------------------ pergunta em português
  // Do início: a resposta abre o estado, com o que foi entendido no resultado e nos campos.
  t = await abrirTela('');
  assert.ok(!t.tem('novo'));
  assert.equal(t.documento.querySelector('label').textContent, 'Pergunte em português');
  assert.match(t.id('entendido').textContent, /Ou escolha um município/);
  await t.perguntar('quantos habitantes tinha Santos em 2020?');
  assert.equal(t.estado(), link(P(SANTOS, '2020', 'numero')));
  assert.deepEqual([t.foco(), t.documento.rolagens.at(-1)], ['p0-titulo', 'p0-titulo'], 'a leitura vai ao resultado');
  assert.equal(t.documento.querySelector('.entendi').textContent,
    'Entendi: população estimada de Santos (SP), em 2020. Se não for isso, corrija os campos acima.');
  await t.dito('Entendi: população estimada de Santos (SP), em 2020.');
  assert.equal(t.id('p0-de').value, '2020');
  assert.equal(t.resposta().textContent, '');
  assert.equal(t.id('pergunta-texto').value, 'quantos habitantes tinha Santos em 2020?', 'a pergunta fica no campo');
  await t.perguntar('quantos habitantes tinha Santos em 2020?');
  assert.equal(t.documento.querySelectorAll('.entendi').length, 1, 'perguntar de novo não repete o "Entendi"');
  // Corrigir um campo tira o "Entendi", que já não descreve a tela.
  await t.mudar('p0-ate', '2021');
  assert.equal(t.documento.querySelectorAll('.entendi').length, 0);
  assert.equal(t.estado(), link(P(SANTOS, '2020,2021')), 'com mais de um ano, o número em destaque vira linha');
  // Outra pergunta entra por cima, e o Voltar traz a consulta anterior.
  await t.perguntar('Santos e Sorriso desde 2019, população em tabela');
  assert.equal(t.estado(), link(P(`${SANTOS},${SORRISO}`, '2019,2026', 'tabela')));
  await t.dito("Entendi: população estimada de Santos (SP) e Sorriso (MT), de 2019 a 2026. O botão Voltar do navegador traz a consulta anterior.");
  await t.voltar();
  assert.equal(t.estado(), link(P(SANTOS, '2020,2021')));
  await t.perguntar('população de Santos');
  await t.escolher('p0-busca', 'Sorriso');
  assert.equal(t.estado(), link(P(`${SANTOS},${SORRISO}`, '2026', 'barras')), 'e com mais de um município, barras');

  // Sem resposta: a tela diz por quê e o que dá para ver, e os painéis abertos ficam como estavam.
  const abertos = link(P(SANTOS, '2013,2026', 'barras'), P(HERVAL, '2025', 'numero'));
  t = await abrirTela(abertos);
  const antes = [t.id('painel-1'), t.id('painel-2')];
  for (const [pergunta, diz] of [['PIB de Santos em 2021', /^O tema Economia ainda não está na consulta \(li "PIB"\)/], ['população de Santos em 2022', /não tem dado em 2022/],
    ['população de Santos em 1991', /^A série vai de 2013 a 2026\. Não há estimativa de 1991/], ['população de Gotham', /^Não achei "Gotham" na lista/], ['', /^Escreva o município/]]) {
    await t.perguntar(pergunta);
    assert.match(t.resposta().textContent, diz, pergunta);
    assert.equal(t.resposta().getAttribute('role'), 'status');
    assert.deepEqual([t.estado(), t.historico.length, t.foco()], [abertos, 1, 'pergunta-texto'], pergunta);
    assert.ok(t.id('painel-1') === antes[0] && t.id('painel-2') === antes[1], pergunta);
  }
  await t.perguntar('PIB de Santos em 2021');
  assert.match(t.resposta().textContent, /O que dá para ver:População estimada de Santos \(SP\), de 2013 a 2026, em linha/);
  // Ambígua: as opções são links para o estado de cada uma.
  await t.perguntar('Santos em 2020');
  assert.match(t.resposta().textContent, /^O que você quer saber de Santos\?/);
  assert.equal(t.estado(), abertos);
  const [escolha] = t.resposta().querySelectorAll('a');
  assert.equal(escolha.getAttribute('href'), `#${link(P(SANTOS, '2020', 'numero'))}`);
  t.seguir(escolha.getAttribute('href'));
  await t.assentar();
  assert.deepEqual([t.estado(), t.resposta().textContent, t.foco()], [link(P(SANTOS, '2020', 'numero')), '', 'p0-titulo']);
  await t.voltar();
  assert.deepEqual([t.estado(), t.paineis().length], [abertos, 2]);
  // Os exemplos que a tela mostra têm resposta com a lista completa: tests/pergunta.test.cjs confere.

  // Sem a ficha ou sem a lista de municípios, a pergunta diz o que faltou.
  t = await abrirTela('', (p) => (p.endsWith('.json') && p.includes('ibge') ? null : p));
  await t.perguntar('população de Santos');
  assert.match(t.resposta().textContent, /^Não foi possível saber quais anos estão publicados/);
  t = await abrirTela('', (p) => (p === 'dados/municipios.json' ? null : p));
  await t.perguntar('população de Santos');
  assert.match(t.resposta().textContent, /^A lista de municípios não carregou/);

  // O primeiro município, do início, continua abrindo a série inteira.
  t = await abrirTela('');
  await t.escolher('p0-busca', 'Santos');
  assert.deepEqual([t.estado(), t.foco()], [link(P(SANTOS)), 'p0-busca']);

  // ------------------------------------------------ ficha nova com Parquet de outra coleta
  const SERIE = 'dados/ibge/populacao_por_ano';
  const velho = fs.readFileSync(outraColeta);
  const divergiu = (tela) => {
    assert.match(tela.id('paineis').textContent, /A ficha e o arquivo da série vieram de coletas diferentes/);
    assert.equal(tela.documento.querySelectorAll('table').length, 0, 'nenhum valor na tela');
  };
  const abriu = (tela) => {
    assert.doesNotMatch(tela.id('paineis').textContent, /coletas diferentes/);
    assert.match(tela.documento.querySelector('table').textContent, /429\.528/);
  };
  const tentar = async (tela) => {
    tela.documento.querySelectorAll('button').find((b) => b.textContent === 'Tentar de novo').click();
    await tela.assentar();
  };
  const santos = link(P(SANTOS));

  // A cópia velha responde a todo pedido que aceite cópia, mesmo confirmada: só a nova tentativa, sem cópia, a troca.
  t = await abrirTela(santos, (p, cache) => (p === `${SERIE}.parquet` && cache !== 'reload' ? velho : p));
  divergiu(t);
  await tentar(t);
  abriu(t);
  assert.equal(t.pedidos.filter((p) => p === `${SERIE}.parquet`).length, 2);
  // Enquanto o servidor ainda entrega o velho, a nova tentativa recusa de novo.
  t = await abrirTela(santos, (p) => (p === `${SERIE}.parquet` ? velho : p));
  divergiu(t);
  await tentar(t);
  divergiu(t);
  // Recarregar a página, como a mensagem sugere, confirma o arquivo com o servidor em vez de usar a cópia.
  abriu(await abrirTela(santos, (p, cache) => (p === `${SERIE}.parquet` && cache === 'default' ? velho : p)));

  // Ficha sem o SHA-256 (cópia do dia da troca, ou série mantida da publicação anterior): vale a contagem.
  const semHash = (muda = () => {}) => {
    const f = JSON.parse(fs.readFileSync(path.join(site, `${SERIE}.json`), 'utf-8'));
    delete f.parquet_sha256;
    delete f.parquet_bytes;
    muda(f);
    return (p) => (p === `${SERIE}.json` ? Buffer.from(JSON.stringify(f)) : p);
  };
  abriu(await abrirTela(santos, semHash()));
  divergiu(await abrirTela(santos, semHash((f) => { f.anos['2025'].municipios_com_valor -= 1; })));
  // Endereço http que não é localhost: sem crypto.subtle, a consulta abre, com o tamanho e a contagem conferidos.
  abriu(await abrirTela(santos, undefined, {}));
};

principal().catch((erro) => {
  console.error(erro);
  process.exit(1);
});
