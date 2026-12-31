// CNES no site de teste. A tela, o leitor de Parquet e os arquivos são os do build sintético.
const assert = require('node:assert/strict');
const { resolveObjectURL } = require('node:buffer');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { telaDe } = require('./dom.cjs');
const C = require('../web/consulta.js');
const E = require('../web/especificacao.js');

const [site, grande, esperado] = process.argv.slice(2);
const tela = telaDe(site);
const ler = (p) => fs.readFileSync(path.join(site, p));
const FICHA = 'dados/consulta/estabelecimentos.json';
const ficha = JSON.parse(ler(FICHA));
const cat = JSON.parse(/id="catalogo">(.*?)<\/script>/s.exec(ler('consulta/index.html'))[1]);
const cruzamento = (catalogo) => C.serieDa(catalogo, 'estabelecimentos');
const DIA = '2026-12-23';
const [SANTOS, ZERO, SEM, FORA] = ['3548500', '3117207', '5107925', '5300108'];
const posicao = (codigos = SANTOS, data = DIA, grafico = 'barras') => `p=m:estabelecimentos;t:n,${codigos};p:${data};g:${grafico}`;
const anual = 'p=m:populacao_estimada;t:n,3548500;p:2025;g:tabela';
const link = (...paineis) => ['v=1', ...paineis].join('&');
const botao = (t, nome) => t.documento.querySelectorAll('button').find((b) => b.textContent === nome);
const conferir = (f) => C.conferirFichaCnes(f, cruzamento(cat), cat.metricas.estabelecimentos, cat.bases.ms_cnes);

async function integridade() {
  assert.deepEqual(C.COLUNAS_CNES, ['codigo', 'estabelecimentos']);
  assert.equal(conferir(ficha), null);
  for (const troca of [{ posicao_em: '2026-12-24' }, { linhas: -1 }, { zeros: '0' }, { parquet_sha256: 'a'.repeat(64) },
    { parquet_bytes: 34 }, { fonte: { ...ficha.fonte, valores_desde: '2026-12-24T03:00:00Z' } }, { coluna: 'caps', metrica: 'caps' },
    { coletado_em: '2026-11-31T03:00:00Z' }, { ausentes: [SEM, SEM] }]) assert.ok(conferir({ ...ficha, ...troca }));
  const fichas = [JSON.parse(ler('dados/ibge/populacao_por_ano.json')), ficha];
  for (const data of ['2025-02-29', '2027-13-01', '2027-01-00', '2027-00-00']) {
    const alterado = structuredClone(cat);
    cruzamento(alterado).posicao_em = data;
    const r = C.abrir(alterado, [fichas[0], { ...ficha, posicao_em: data }], link(anual, posicao(SANTOS, data)));
    assert.ok(r.paineis[0].ok && !r.paineis[1].ok);
  }
  for (const pedido of [posicao(SANTOS, '2026'), posicao(SANTOS, '2026-12-22,2026-12-23'), posicao(SANTOS, DIA, 'linha'),
    posicao().replace(';g:', ';d:tipo;g:'), posicao().replace(';g:', ';f:sus=sim;g:'), posicao().replace('t:n', 't:h')]) {
    const r = C.abrir(cat, fichas, link(anual, pedido));
    assert.ok(r.paineis[0].ok && !r.paineis[1].ok);
  }
  const indexar = (linhas) => C.indexarCnes(linhas, { linhas: linhas.length, zeros: 0, ausentes: [], fora_da_dtb: [] });
  const linha = { codigo: SANTOS, estabelecimentos: 1 };
  assert.throws(() => indexar([linha, linha]), /repete/);
  for (const v of [null, undefined, '2', -1, 2.3, NaN, 2 ** 53, false]) {
    assert.throws(() => indexar([{ ...linha, estabelecimentos: v }]), /inválida/);
  }
  for (const codigo of [3548500, '123456', 'XX00000', '9900000']) assert.throws(() => indexar([{ ...linha, codigo }]), /inválida/);

  const leitor = vm.runInThisContext(ler('leitor.js').toString() + '\nLeitor');
  const bytes = fs.readFileSync(grande);
  const file = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
  const linhas = await leitor.parquetReadObjects({ file, columns: C.COLUNAS_CNES });
  const esperados = Object.entries(JSON.parse(fs.readFileSync(esperado)));
  const zeros = esperados.filter(([, n]) => n === 0).length;
  const indice = C.indexarCnes(linhas, { linhas: 5571, zeros, ausentes: [], fora_da_dtb: [] });
  assert.equal(indice.size, 5571);
  assert.equal(esperados.length, 5571);
  for (const [codigo, n] of esperados) assert.equal(indice.get(codigo), n);
}

async function paineis() {
  const pedido = posicao([SANTOS, ZERO, SEM]);
  const estado = link(anual, pedido, posicao(SANTOS, DIA, 'numero'));
  const t = await tela(estado);
  assert.equal(t.estado(), estado);
  assert.equal(t.pedidos.filter((p) => p === ficha.arquivo).length, 1);
  assert.equal(t.documento.querySelectorAll('.tabela').length, 3);
  assert.equal(t.id('p2-tabela').querySelector('data').textContent, '8');
  assert.deepEqual(t.id('p1-tabela').querySelectorAll('data').map((d) => d.textContent), ['8', '0']);
  assert.match(t.id('p1-tabela').textContent, /sem linha no CNES/);
  assert.equal(t.id('painel-2').querySelectorAll('.grafico').length, 1);
  assert.ok(!t.tem('p1-de') && !t.tem('p1-ate') && !t.tem('p1-grafico-linha'));
  assert.match(t.id('painel-2').textContent, /23\/12\/2026/);
  assert.match(t.id('painel-2').textContent, /públicos e privados/);
  assert.match(t.id('painel-2').textContent, /Correções do cadastro para o mesmo dia.*O CSV registra a versão/);
  assert.match(t.id('painel-2').textContent, /CC BY/);
  assert.doesNotMatch(t.id('painel-2').textContent, /undefined|NaN|série do IBGE/);
  await t.mudar('p1-metrica', 'populacao_estimada');
  assert.ok(t.tem('p1-de'));
  await t.mudar('p1-metrica', 'estabelecimentos');
  assert.equal(t.estado(), estado);
  const antigo = link(anual, posicao(SANTOS, '2025-02-28'));
  const vencido = await tela(antigo);
  assert.equal(vencido.estado(), antigo);
  assert.ok(vencido.tem('p0-tabela') && !vencido.tem('p1-tabela') && !vencido.pedidos.includes(ficha.arquivo));
  const sugestao = vencido.documento.querySelector('.sugestoes a').getAttribute('href');
  assert.equal(sugestao, '#' + link(anual, posicao()));
  vencido.seguir(sugestao);
  await vencido.assentar();
  assert.ok(vencido.tem('p1-tabela'));
  await vencido.voltar();
  assert.ok(!vencido.tem('p1-tabela') && vencido.estado() === antigo);
  const desligada = await telaDe(site, '', (catalogo) => {
    delete catalogo.metricas.estabelecimentos;
    catalogo.cruzamentos_da_origem = catalogo.cruzamentos_da_origem.filter((c) => c.tempo !== 'dia');
  })(estado);
  assert.ok(desligada.tem('p0-tabela') && !desligada.pedidos.includes(FICHA));
  assert.match(desligada.id('painel-2').textContent, /indisponível ou desligado/);
  const desconhecidos = await tela(link(posicao([FORA, '3599999'])));
  assert.match(desconhecidos.id('painel-1').textContent, /divisão territorial atual/);
  assert.match(desconhecidos.id('painel-1').textContent, /não corresponde a um município/);
  const semNomes = await tela(link(posicao()), (p) => p === 'dados/municipios.json' ? null : p);
  assert.equal(semNomes.id('p0-tabela').querySelector('data').textContent, '8');
}

async function falhas() {
  const estado = link(anual, posicao());
  const arquivo = ler(ficha.arquivo);
  const trocado = Buffer.from(arquivo);
  trocado[0] ^= 1;
  for (const [alvo, dados] of [[FICHA, null], [FICHA, Buffer.from(JSON.stringify({ ...ficha, posicao_em: '2026-12-24' }))],
    [ficha.arquivo, null], [ficha.arquivo, arquivo.subarray(1)], [ficha.arquivo, trocado]]) {
    let falhou = true;
    const t = await tela(estado, (p) => {
      if (p === alvo && falhou) return dados;
      if (!falhou && p !== FICHA && p !== ficha.arquivo) return null;
      return p;
    });
    assert.ok(t.tem('p0-tabela') && !t.tem('p1-tabela'));
    if (alvo === FICHA) assert.ok(!t.pedidos.includes(ficha.arquivo));
    const vizinho = t.id('p0-tabela');
    falhou = false;
    botao(t, 'Tentar de novo').click();
    await t.assentar();
    assert.equal(t.id('p0-tabela'), vizinho);
    assert.ok(t.tem('p1-tabela'));
  }
  const semHash = await tela(link(posicao()), (p) => p, {});
  assert.match(semHash.id('painel-1').textContent, /não consegue conferir o SHA-256/);
  assert.ok(!semHash.pedidos.includes(ficha.arquivo));
}

async function recuperarSerieAnual() {
  // A série falhou, mas a posição foi conferida. A rede troca de disponibilidade antes da nova tentativa.
  for (const alvo of ['dados/ibge/populacao_por_ano.json', 'dados/ibge/populacao_por_ano.parquet']) {
    let repetir = false;
    const cnes = (p) => p === FICHA || p === ficha.arquivo;
    const t = await tela(link(anual, posicao()), (p) => (repetir ? cnes(p) : p === alvo) ? null : p);
    assert.ok(!t.tem('p0-tabela') && t.tem('p1-tabela'));
    const tabela = t.id('p1-tabela');
    const secao = t.id('painel-2');
    const antes = t.pedidos.length;
    repetir = true;
    botao(t, 'Tentar de novo').click();
    await t.assentar();
    assert.ok(t.tem('p0-tabela'));
    assert.deepEqual(t.pedidos.slice(antes).filter(cnes), []);
    assert.equal(t.id('p1-tabela'), tabela);
    assert.equal(t.id('painel-2'), secao);
    assert.ok(!t.documento.retirados.includes(secao));
  }
}

const esperar = async (condicao) => {
  for (let i = 0; i < 300; i += 1) {
    if (condicao()) return;
    await new Promise((r) => setTimeout(r, 5));
  }
  assert.fail('A consulta ficou esperando o CNES.');
};

async function sobDemanda() {
  const inicio = await tela('');
  assert.ok(!inicio.pedidos.includes(FICHA));
  await inicio.perguntar('quantos habitantes tinha Santos em 2020?');
  assert.ok(inicio.tem('p0-tabela') && !inicio.pedidos.includes(FICHA));
  for (const alvo of [FICHA, ficha.arquivo]) {
    let liberar;
    const pendente = new Promise((resolver) => { liberar = resolver; });
    const t = await tela(link(anual), (p) => p === alvo ? pendente : p);
    assert.ok(!t.pedidos.includes(FICHA));
    // O primeiro painel depende do CNES. O segundo deve aparecer mesmo com o primeiro ainda parado na rede.
    t.seguir('#' + link(posicao(), anual, posicao(ZERO)));
    await esperar(() => t.tem('p1-tabela') && t.pedidos.includes(alvo));
    const tabela = t.id('p1-tabela');
    assert.match(t.id('painel-1').textContent, /Conferindo a posição do CNES/);
    assert.ok(!t.tem('p0-tabela') && !t.tem('p2-tabela'));
    assert.equal(t.pedidos.filter((p) => p === FICHA).length, 1);
    if (alvo === FICHA) {
      // Uma pergunta aceita substitui os painéis. A ficha atrasada não reabre o estado anterior.
      await t.perguntar('quantos habitantes tinha Santos em 2020?');
      assert.match(t.estado(), /populacao_estimada.*p:2020/);
      liberar(alvo);
      await t.assentar();
      assert.equal(t.paineis().length, 1);
      assert.ok(!t.pedidos.includes(ficha.arquivo));
    } else {
      liberar(alvo);
      await t.assentar();
      assert.equal(t.id('p1-tabela'), tabela);
      assert.ok(t.tem('p0-tabela') && t.tem('p2-tabela'));
    }
  }
}

async function digitacao() {
  for (const alvo of [FICHA, ficha.arquivo]) {
    let liberar;
    const pendente = new Promise((resolver) => { liberar = resolver; });
    const t = await tela('', (p) => p === alvo ? pendente : p);
    t.seguir('#' + link(anual, posicao()));
    await esperar(() => t.tem('p0-tabela') && t.tem('p1-busca') && t.pedidos.includes(alvo));
    const campos = [['p1-busca', 'Vila do'], ['novo-busca', 'Sant']];
    for (const [id, texto] of campos) {
      const campo = t.id(id);
      campo.focus();
      campo.value = texto;
      campo.disparar('input');
      assert.ok(t.id(id + '-opcoes').querySelector('button'));
    }
    liberar(alvo);
    await t.assentar();
    assert.ok(t.tem('p1-tabela'));
    for (const [id, texto] of campos) {
      assert.equal(t.id(id).value, texto);
      assert.ok(t.id(id + '-opcoes').querySelector('button'));
    }
    assert.equal(t.foco(), 'novo-busca');
    t.id('p1-busca').disparar('keydown', { key: 'Enter' });
    await t.assentar();
    assert.match(t.estado(), /estabelecimentos;t:n,3548500,3117207/);
    assert.equal(t.id('p1-busca').value, '');
  }
}

async function versoesDiferentes() {
  // A especificação anterior à posição do dia não exporta data. Uma troca de métrica não pode
  // deixar os valores de população sob o nome de outra métrica.
  const antigo = telaDe(site, '', null, (nome, codigo) => nome === 'especificacao.js'
    ? codigo + '\ndelete Especificacao.data;' : codigo);
  const t = await antigo(link(anual));
  await t.mudar('p0-metrica', 'estabelecimentos');
  assert.equal(t.estado(), link(anual));
  assert.equal(t.id('p0-metrica').value, 'populacao_estimada');
  assert.match(t.avisos()[0].textContent, /versões diferentes.*Recarregue/);
  assert.ok(t.tem('p0-tabela') && !t.pedidos.includes(FICHA));
  t.seguir('#' + link(anual, posicao()));
  await t.assentar();
  assert.ok(!t.tem('p0-tabela') && !t.tem('p0-metrica') && !t.pedidos.includes(FICHA));
  assert.match(t.id('paineis').textContent, /versões diferentes/);
  assert.ok(botao(t, 'Recarregar a página'));
  await t.voltar();
  assert.equal(t.id('p0-metrica').value, 'populacao_estimada');
}

async function listaDesatualizada() {
  const lista = 'dados/municipios.json';
  const incompleta = Buffer.from(JSON.stringify(JSON.parse(ler(lista)).filter(([codigo]) => codigo === SANTOS)));
  const pedidos = [];
  const t = await tela(link(anual, posicao(ZERO)), (p, cache) => {
    if (p !== lista) return p;
    pedidos.push(cache);
    if (pedidos.length === 1) return incompleta;
    return pedidos.length === 2 ? null : p;
  });
  assert.match(t.id('painel-2').textContent, /lista de municípios do site não confere/);
  const vizinho = t.id('p0-tabela');
  const antes = t.pedidos.length;
  botao(t, 'Tentar de novo').click();
  await t.assentar();
  assert.match(t.id('painel-2').textContent, /Não foi possível atualizar a lista/);
  assert.ok(!t.tem('p1-tabela'));
  botao(t, 'Tentar de novo').click();
  await t.assentar();
  assert.deepEqual(pedidos.slice(1), ['reload', 'reload']);
  assert.deepEqual(t.pedidos.slice(antes), [lista, lista]);
  assert.equal(t.id('p0-tabela'), vizinho);
  assert.equal(t.id('p1-tabela').querySelector('data').textContent, '0');
  assert.match(t.id('p1-tabela').textContent, /Vila do Campo/);
  await t.perguntar('população de Vila do Campo em 2020');
  assert.match(t.estado(), /populacao_estimada;t:n,3117207;p:2020/);

  const trocada = JSON.parse(ler(lista)).map(([codigo, nome, uf]) => [codigo, nome, codigo === SANTOS ? 'MG' : uf]);
  const uf = await tela(link(posicao()), (p, cache) => p === lista && cache !== 'reload' ? Buffer.from(JSON.stringify(trocada)) : p);
  assert.match(uf.id('painel-1').textContent, /códigos ou as UFs/);
  assert.ok(!uf.tem('p0-tabela') && !botao(uf, 'Baixar CSV'));
  botao(uf, 'Tentar de novo').click();
  await uf.assentar();
  assert.match(uf.id('p0-tabela').textContent, /Santos \(SP\)/);
  assert.equal(uf.pedidos.filter((p) => p === ficha.arquivo).length, 1);
}

async function exportar() {
  const estado = link(posicao([SANTOS, ZERO, SEM], DIA, 'tabela'));
  assert.equal(E.serializar(E.ler(estado).estado).texto, estado);
  const t = await telaDe(site, '', (catalogo) => { cruzamento(catalogo).mantida = true; })(estado);
  assert.match(t.id('painel-1').textContent, /Versão anterior mantida/);
  const arquivos = [];
  const criar = t.documento.createElement;
  t.documento.createElement = (nome) => {
    if (nome !== 'canvas') return criar(nome);
    const textos = [];
    const ctx = { fillRect() {}, drawImage() {}, measureText: () => ({ width: 100 }), fillText: (s) => textos.push(s) };
    return { getContext: () => ctx, toBlob: (pronto, type) => pronto(new Blob([textos.join('\n')], { type })) };
  };
  t.documento.body.addEventListener('click', ({ target }) => {
    if (target.getAttribute('download')) arquivos.push(resolveObjectURL(target.getAttribute('href')));
  });
  botao(t, 'Baixar CSV').click();
  botao(t, 'Baixar PNG').click();
  for (let k = 0; k < 100 && arquivos.length < 2; k += 1) await new Promise((r) => setTimeout(r, 5));
  const [csv, png] = await Promise.all(arquivos.map((a) => a.text()));
  assert.match(csv, /codigo_ibge;posicao_em;valor/);
  assert.match(csv, /3117207;2026-12-23;0;estabelecimentos/);
  assert.match(csv, /5107925;2026-12-23;;estabelecimentos;sem linha/);
  assert.ok(csv.includes(ficha.parquet_sha256) && csv.includes(';sim;'));
  assert.ok(png.includes(estado) && png.includes(C.MANTIDA));
  for (const texto of [csv, png]) {
    for (const trecho of [DIA, 'Ministério da Saúde', 'CNES', 'CC BY', 'públicos e privados', 'SUS', 'sem histórico']) assert.ok(texto.includes(trecho), trecho);
    assert.doesNotMatch(texto, /undefined|NaN|;ano;|\nAno\n/);
  }
}

(async () => {
  await integridade();
  await paineis();
  await falhas();
  await recuperarSerieAnual();
  await sobDemanda();
  await digitacao();
  await versoesDiferentes();
  await listaDesatualizada();
  await exportar();
})().catch((erro) => { console.error(erro); process.exit(1); });
