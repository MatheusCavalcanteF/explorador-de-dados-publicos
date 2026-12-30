// As escolas municipais na consulta: a ficha, um Parquet por ano e a tela. Tudo sintético, em memória e sem rede: no lugar do
// leitor de Parquet, um que lê as mesmas linhas em JSON. Com a pasta de um site construído no argumento, abre também os
// Parquets de verdade dele, com o leitor da página.
const assert = require('node:assert/strict');
const { resolveObjectURL } = require('node:buffer');
const { createHash, webcrypto } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { abrir, telaDe } = require('./dom.cjs');
const C = require('../web/consulta.js');

const [SANTOS, HERVAL, BOA, FORA] = ['3548500', '4206504', '5101837', '3599999'];
const MUNICIPIOS = [[SANTOS, 'Santos', 'SP'], [HERVAL, 'Herval d\'Oeste', 'SC'], [BOA, 'Boa Esperança do Norte', 'MT']];
const NOMES = new Map(MUNICIPIOS.map(([codigo, nome, uf]) => [codigo, { nome, uf }]));
const FICHA = 'dados/consulta/escolas_municipais_por_ano.json';
const PUBLICADOS = [2017, 2018, 2019, 2022, 2023];
const RETIDOS = [2021, 2024];
const LACUNAS = [2020];
const SEM_DADO = [2020, 2021, 2024];
const RESSALVA = 'Ano sem publicação não é zero.';
const MATRICULAS = 987654321;
const sha256 = (b) => createHash('sha256').update(b).digest('hex');
const copia = (v) => JSON.parse(JSON.stringify(v));

const linha = (ano, codigo, uf, rede, escolas) => ({ ano, codigo, uf, rede, escolas, matriculas: MATRICULAS });
// Santos tem número; Herval, zero; Boa Esperança está fora da tabela, menos em 2019, só com a rede estadual.
const linhasDe = (ano) => [linha(ano, SANTOS, 'SP', 'municipal', ano === 2018 ? 1 : 80), linha(ano, SANTOS, 'SP', 'estadual', 9),
  linha(ano, HERVAL, 'SC', 'municipal', 0), linha(ano, FORA, 'SP', 'municipal', 4),
  ...(ano === 2019 ? [linha(ano, BOA, 'MT', 'estadual', 2)] : [])];
const arquivoDe = (ano) => `dados/educacao/ano=${ano}/censo_mun_rede.parquet`;
const ARQUIVOS = new Map(PUBLICADOS.map((ano) => [arquivoDe(ano), Buffer.from(JSON.stringify(linhasDe(ano)))]));

const metrica = { tema: 'educacao', etiquetas: [], base: 'inep_censo_escolar', rotulo: 'Escolas com matrícula na rede municipal', genero: 'f', termo: 'número',
  unidade: 'escolas', fonte: { orgao: 'Inep', pesquisa: 'Censo Escolar', acesso: { tipo: 'arquivo' } }, ressalvas: ['Não é número de pessoas.'] };
const NOTA = { resumo: 'Conta escolas, não alunos', ressalva: 'Cada escola conta uma vez.' };
const serie = { id: 'inep_escolas_municipais_ano', base: 'inep_censo_escolar', dimensoes: ['municipio'], tempo: 'ano', metricas: ['escolas_municipais'],
  ficha: FICHA, rede: 'municipal', quebras: [], notas: [NOTA],
  anos: { primeiro: 2017, sem_dado: SEM_DADO, nao_publicados: RETIDOS, lacunas: LACUNAS, sem_dado_ressalva: RESSALVA } };
const catalogo = { bases: { inep_censo_escolar: { nome: 'Censo Escolar', orgao: 'Inep', publicacao: { site: true } } },
  metricas: { escolas_municipais: metrica }, dimensoes: { municipio: {} }, cruzamentos: [], cruzamentos_da_origem: [serie] };
const ficha = { cruzamento: serie.id, metrica: 'escolas_municipais', rotulo: metrica.rotulo, unidade: 'escolas', coluna: 'escolas', filtro: { rede: 'municipal' },
  fonte: { orgao: 'Inep', pesquisa: 'Censo Escolar', tabela: 'censo_mun_rede', atribuicao: 'Inep, Censo Escolar', licenca: null },
  anos: Object.fromEntries(PUBLICADOS.map((ano) => {
    const bytes = ARQUIVOS.get(arquivoDe(ano));
    return [ano, { arquivo: arquivoDe(ano), parquet_sha256: sha256(bytes), parquet_bytes: bytes.length, linhas: linhasDe(ano).length,
      url: `https://download.inep.gov.br/dados_abertos/microdados_censo_escolar_${ano}.zip`, sha256: sha256(`zip ${ano}`), bytes: 25000000,
      // 2017 é de uma versão que não guardou as datas.
      ...(ano === 2017 ? {} : { coletado_em: '2026-12-27T06:39:35Z', valores_desde: '2026-07-08T12:22:27Z' }),
      municipios_com_valor: 2, municipios_sem_valor: 1, zeros: 1, sem_rede_municipal: ano === 2019 ? [BOA] : [], ausentes: ano === 2019 ? [] : [BOA], fora_da_dtb: [FORA] }];
  })),
  sem_dado: { anos: SEM_DADO, ressalva: RESSALVA }, nao_publicados: RETIDOS, lacunas: LACUNAS, quebras: [], notas: [NOTA], ressalvas: metrica.ressalvas,
  supressao: { aplica: false, motivo: 'conta estabelecimentos' } };

const painel = (codigos, periodo, grafico) => `v=1&p=m:escolas_municipais;t:n,${codigos.join(',')};p:${periodo};g:${grafico}`;
const motivoDe = (f) => { try { f(); } catch (e) { return e.recusa?.motivo; } return null; };
const consulta = (codigos, de, ate) => ({ tempo: 'ano', filtros: {}, detalhar: [], territorio: { municipios: codigos }, de: String(de), ate: String(ate) });
const lidos = () => new Map(PUBLICADOS.map((ano) => [ano, C.indexarEscolas(linhasDe(ano), ficha.anos[ano], ano)]));

function conferencias() {
  assert.deepEqual(C.metricas(catalogo), ['escolas_municipais']);
  const conferir = (f, c = serie) => C.conferirFichaDasEscolas(f, c, 'escolas_municipais', metrica);
  assert.equal(conferir(ficha), null);
  const mudancas = {
    'outra rede': (f) => { f.filtro.rede = 'estadual'; },
    'outra coluna': (f) => { f.coluna = 'matriculas'; },
    'arquivo de outro ano': (f) => { f.anos[2018].arquivo = f.anos[2019].arquivo; },
    'arquivo fora do site': (f) => { f.anos[2018].arquivo = `https://exemplo.net/${f.anos[2018].arquivo}`; },
    'arquivo que sobe de pasta': (f) => { f.anos[2018].arquivo = 'dados/../ano=2018/censo_mun_rede.parquet'; },
    'pastas misturadas': (f) => { f.anos[2018].arquivo = 'dados/outra/ano=2018/censo_mun_rede.parquet'; },
    'sem SHA-256': (f) => { delete f.anos[2018].parquet_sha256; },
    'origem de outro site': (f) => { f.anos[2018].url = 'https://download.inep.gov.br.exemplo.net/a.zip'; },
    'origem sem https': (f) => { f.anos[2018].url = 'http://download.inep.gov.br/a.zip'; },
    'data inválida': (f) => { f.anos[2018].coletado_em = 'ontem'; },
    'código em duas listas': (f) => { f.anos[2018].sem_rede_municipal = [BOA]; f.anos[2018].municipios_sem_valor = 2; },
    'conta que não fecha': (f) => { f.anos[2018].municipios_sem_valor = 0; },
    'retido que o catálogo não declara': (f) => { f.nao_publicados = [2021]; f.sem_dado.anos = [2020, 2021]; },
    'primeiro ano diferente': (f) => { delete f.anos[2017]; },
    'retidos e lacunas invertidos': (f) => { f.nao_publicados = LACUNAS; f.lacunas = RETIDOS; },
    'outra ressalva': (f) => { f.sem_dado.ressalva = 'Outra razão.'; },
    'sem ressalva': (f) => { f.sem_dado.ressalva = null; },
    'origem de outro ano': (f) => { f.anos[2018].url = f.anos[2019].url; },
    'sublinhado fora de 2025': (f) => { f.anos[2018].url = f.anos[2018].url.replace('.zip', '_.zip'); },
    'origem com parâmetro': (f) => { f.anos[2018].url += '?v=2'; },
    'origem em outra pasta': (f) => { f.anos[2018].url = f.anos[2018].url.replace('dados_abertos/', ''); },
    'arquivo do ano sem https': (f) => { f.anos[2018].url = f.anos[2018].url.replace('https:', 'http:'); },
    'SHA-256 da origem em maiúsculas': (f) => { f.anos[2018].sha256 = 'A'.repeat(64); },
    'SHA-256 da origem curto': (f) => { f.anos[2018].sha256 = 'a'.repeat(63); },
    'SHA-256 da origem numa lista': (f) => { f.anos[2018].sha256 = [f.anos[2018].sha256]; },
    'origem com tamanho zero': (f) => { f.anos[2018].bytes = 0; },
    'origem com tamanho quebrado': (f) => { f.anos[2018].bytes = 1.5; },
    'origem com tamanho em texto': (f) => { f.anos[2018].bytes = '25000000'; },
  };
  for (const [nome, mudar] of Object.entries(mudancas)) {
    const f = copia(ficha);
    mudar(f);
    assert.equal(typeof conferir(f), 'string', nome);
  }
  // Sem lacunas, o catálogo só traz o primeiro ano. O .zip de 2025 vale com e sem o sublinhado.
  const so2025 = (nome) => ({ ...copia(ficha), nao_publicados: [], lacunas: [], sem_dado: { anos: [], ressalva: null },
    anos: { 2025: { ...copia(ficha.anos[2023]), arquivo: arquivoDe(2025), url: `https://download.inep.gov.br/dados_abertos/${nome}` } } });
  const serieDe2025 = { ...serie, anos: { primeiro: 2025 } };
  assert.equal(conferir(so2025('microdados_censo_escolar_2025.zip'), serieDe2025), null);
  assert.equal(conferir(so2025('microdados_censo_escolar_2025_.zip'), serieDe2025), null);
  assert.equal(typeof conferir(so2025('microdados_censo_escolar_2025__.zip'), serieDe2025), 'string');
  assert.equal(typeof conferir(so2025('microdados_censo_escolar_2024.zip'), serieDe2025), 'string');

  const item = ficha.anos[2018];
  const comBigInt = linhasDe(2018).map((l) => ({ ...l, ano: 2018n, escolas: BigInt(l.escolas) }));
  assert.deepEqual([...C.indexarEscolas(comBigInt, item, 2018)], [[SANTOS, 1], [HERVAL, 0]]);
  const linhasRuins = {
    'outro ano': (l) => { l[0].ano = 2019; }, 'UF de outro código': (l) => { l[0].uf = 'RJ'; }, 'rede desconhecida': (l) => { l[1].rede = 'publica'; },
    'número negativo': (l) => { l[0].escolas = -1; }, 'número quebrado': (l) => { l[0].escolas = 1.5; }, nulo: (l) => { l[0].escolas = null; },
    'linha repetida': (l) => { l[1] = { ...l[0] }; },
  };
  for (const [nome, mudar] of Object.entries(linhasRuins)) {
    const l = linhasDe(2018);
    mudar(l);
    assert.equal(motivoDe(() => C.indexarEscolas(l, item, 2018)), 'arquivo_invalido', nome);
  }
  for (const [nome, l] of Object.entries({ 'linha a menos': linhasDe(2018).slice(1), 'zero que virou número': linhasDe(2018).map((x) => ({ ...x, escolas: 3 })),
    'ausente que aparece': [...linhasDe(2018).slice(0, 1), linha(2018, BOA, 'MT', 'privada', 1), ...linhasDe(2018).slice(2)] })) {
    assert.equal(motivoDe(() => C.indexarEscolas(l, item, 2018)), 'arquivos_divergentes', nome);
  }
}

function modelo() {
  const r = C.executarEscolas(lidos(), consulta([SANTOS, HERVAL, BOA], 2017, 2024), ficha, NOMES);
  assert.equal(r.ok, true);
  const de = (codigo) => r.anos.map((ano) => r.celulas[codigo][ano].valor ?? r.celulas[codigo][ano].situacao);
  assert.deepEqual(de(SANTOS), [80, 1, 80, 'lacuna_anual', 'tabela_retida', 80, 80, 'tabela_retida']);
  assert.deepEqual(de(HERVAL), [0, 0, 0, 'lacuna_anual', 'tabela_retida', 0, 0, 'tabela_retida']);
  assert.deepEqual(de(BOA), ['municipio_ausente', 'municipio_ausente', 'sem_rede_municipal', 'lacuna_anual', 'tabela_retida', 'municipio_ausente', 'municipio_ausente', 'tabela_retida']);
  assert.deepEqual(r.coletados, PUBLICADOS);

  const fora = C.executarEscolas(lidos(), consulta([SANTOS, FORA], 2018, 2018), ficha, NOMES);
  assert.deepEqual([fora.ok, fora.motivo, fora.codigos], [false, 'municipio_desconhecido', [FORA]]);
  assert.match(fora.mensagem, /3599999 aparece no Censo Escolar, mas não está na lista atual/);
  const inexistente = C.executarEscolas(lidos(), consulta(['3500000'], 2018, 2018), ficha, null);
  assert.match(inexistente.mensagem, /3500000 não é de nenhum município/);
  // A lista de municípios de outra publicação não completa nem esconde ninguém.
  const maior = new Map([...NOMES, ['3500105', { nome: 'Adamantina', uf: 'SP' }]]);
  assert.equal(C.executarEscolas(lidos(), consulta([SANTOS], 2018, 2018), ficha, maior).motivo, 'arquivos_divergentes');

  // O ano retido depois do último publicado tem uma razão só, e não é "ainda por coletar".
  const aberto = C.abrir(catalogo, [ficha], painel([SANTOS], '2023,2024', 'linha'));
  assert.deepEqual(aberto.paineis[0].ressalvas.map((x) => x.tipo), ['sem_dado', 'nota_da_serie']);
  const antes = C.abrir(catalogo, [ficha], painel([SANTOS], '2010,2012', 'linha')).paineis[0];
  assert.match(antes.mensagem, /^Escolas com matrícula na rede municipal: a série vai de 2017 a 2023\./);

  const v = aberto.paineis[0];
  const m = C.executarEscolas(lidos(), consulta([SANTOS], 2017, 2021), ficha, NOMES);
  const csv = C.csv(m, { catalogo, painel: v.painel, nomes: NOMES, ficha, ressalvas: v.ressalvas, enderecoFicha: `https://exemplo.org/site/${FICHA}` });
  const [cabeca, ...linhas] = csv.trimEnd().split('\r\n').map((l) => l.split(';'));
  const col = (l, nome) => l[cabeca.findIndex((x) => x.replace('﻿', '') === nome)];
  assert.equal(linhas.length, 5);
  assert.deepEqual(['valor', 'unidade', 'situacao', 'dependencia_administrativa', 'coletado_em'].map((n) => col(linhas[1], n)),
    ['1', 'escolas', 'número do Inep', 'municipal', '2026-12-27T06:39:35Z']);
  assert.equal(col(linhas[1], 'arquivo_publicado'), `https://exemplo.org/site/${arquivoDe(2018)}`);
  assert.equal(col(linhas[1], 'valor_exato'), ficha.anos[2018].url);
  assert.deepEqual([col(linhas[1], 'arquivo_publicado_sha256'), col(linhas[1], 'origem_sha256')], [ficha.anos[2018].parquet_sha256, ficha.anos[2018].sha256]);
  assert.equal(col(linhas[0], 'coletado_em'), '');
  assert.match(col(linhas[0], 'ressalvas'), /A data de coleta deste ano não foi guardada/);
  assert.deepEqual([col(linhas[3], 'valor'), col(linhas[3], 'situacao'), col(linhas[3], 'valor_exato')], ['', 'Censo Escolar do ano não está neste site', '']);
  assert.match(col(linhas[4], 'ressalvas'), /não é zero/);
  assert.doesNotMatch(csv, /IBGE/);
}

// Só 2022 publicado, com anos retidos antes e depois dele. O retido tem uma razão; o de fora da série, não.
function retencao() {
  const retidos = [2021, 2023, 2024];
  const anos = { primeiro: 2022, sem_dado: retidos, nao_publicados: retidos, lacunas: [], sem_dado_ressalva: RESSALVA };
  const cat = { ...catalogo, cruzamentos_da_origem: [{ ...serie, anos }] };
  const f = { ...ficha, anos: { 2022: ficha.anos[2022] }, nao_publicados: retidos, lacunas: [], sem_dado: { anos: retidos, ressalva: RESSALVA } };
  assert.equal(C.conferirFichaDasEscolas(f, cat.cruzamentos_da_origem[0], 'escolas_municipais', metrica), null);
  const pedir = (periodo) => C.abrir(cat, [f], painel([SANTOS], periodo, 'tabela')).paineis[0];
  const R = 'Escolas com matrícula na rede municipal:';
  for (const [periodo, motivo, mensagem] of [
    ['2024', 'periodo_sem_dado', `${R} sem dado em 2024. ${RESSALVA}`],
    ['2023,2024', 'periodo_sem_dado', `${R} sem dado em 2023 e 2024. ${RESSALVA}`],
    ['2021', 'periodo_sem_dado', `${R} sem dado em 2021. ${RESSALVA}`],
    ['2024,2099', 'periodo_sem_dado', `${R} sem dado em 2024. ${RESSALVA} A série vai de 2022 a 2022.`],
    ['1900,2021', 'periodo_sem_dado', `${R} sem dado em 2021. ${RESSALVA} A série vai de 2022 a 2022.`],
    ['2020', 'periodo_indisponivel', `${R} a série vai de 2022 a 2022.`],
    ['2025', 'periodo_indisponivel', `${R} a série vai de 2022 a 2022.`],
    ['2020,2022', 'periodo_indisponivel', `${R} a série vai de 2022 a 2022.`],
  ]) {
    const r = pedir(periodo);
    assert.deepEqual([r.ok, r.motivo, r.mensagem], [false, motivo, mensagem], periodo);
    assert.deepEqual(r.sugestoes[0].painel.periodo, { de: '2022', ate: '2022' }, periodo);
  }
  // A janela que começa num ano retido e chega a um publicado vale, e o retido sai com a razão dele.
  const v = pedir('2021,2024');
  assert.equal(v.ok, true);
  assert.deepEqual(v.ressalvas.find((x) => x.tipo === 'sem_dado'), { tipo: 'sem_dado', periodos: ['2021', '2023', '2024'], texto: RESSALVA });
  assert.ok(!v.ressalvas.some((x) => x.tipo === 'fora_da_cobertura'));
  const m = C.executarEscolas(new Map([[2022, lidos().get(2022)]]), v.consulta, f, NOMES);
  assert.deepEqual(m.anos.map((ano) => m.celulas[SANTOS][ano].valor ?? m.celulas[SANTOS][ano].situacao), ['tabela_retida', 80, 'tabela_retida', 'tabela_retida']);
}

const web = (nome) => fs.readFileSync(path.join(__dirname, '../web', nome), 'utf-8');
const SCRIPTS = [web('especificacao.js'), web('consulta.js')];

// `servir` recebe o caminho e o modo de cache e devolve os bytes; sem ela, os arquivos sintéticos como são.
const pagina = async (estado, { servir = (p) => ARQUIVOS.get(p), cripto } = {}) => {
  const pedidos = [];
  const colunas = new Set();
  const t = abrir({ estado, cripto,
    fixos: [['h1', 'titulo', 'Consulta'], ['p', 'lead', 'Lead'], ['div', 'pergunta'], ['div', 'entendido'], ['main', 'paineis'], ['p', 'anuncio'], ['script', 'catalogo', JSON.stringify(catalogo)]],
    scripts: ['var Leitor = { parquetReadObjects: (o) => lerDoTeste(o) };', ...SCRIPTS].map((s, k) => (k ? s : `var lerDoTeste = () => { throw new Error('sem leitor'); }; ${s}`)),
    buscar: async (caminho, cache) => {
      if (caminho === FICHA) return Buffer.from(JSON.stringify(ficha));
      if (caminho === 'dados/municipios.json') return Buffer.from(JSON.stringify(MUNICIPIOS));
      pedidos.push([Number(/ano=(\d{4})/.exec(caminho)[1]), cache]);
      return servir(caminho, cache);
    } });
  t.contexto.lerDoTeste = async ({ file, columns }) => {
    colunas.add([...columns].join());
    return JSON.parse(Buffer.from(file).toString('utf-8')).map((l) => Object.fromEntries(columns.map((c) => [c, l[c]])));
  };
  const assentar = async () => {
    for (let k = 0; k < 400; k += 1) {
      await new Promise((r) => setTimeout(r, 5));
      if (k && t.documento.querySelector('.resultado') && !t.documento.querySelector('.carregando')) return;
    }
    throw new Error('a tela não terminou');
  };
  await assentar();
  return { ...t, pedidos, colunas, assentar, texto: () => t.documento.getElementById('paineis').textContent,
    botao: (nome) => t.documento.querySelectorAll('button').find((b) => b.textContent === nome) };
};

async function tela() {
  let ativos = 0;
  let maximo = 0;
  const servir = async (p) => {
    maximo = Math.max(maximo, ativos += 1);
    await new Promise((r) => setTimeout(r, 10));
    ativos -= 1;
    return ARQUIVOS.get(p);
  };
  const t = await pagina(painel([SANTOS, BOA], '2017,2024', 'linha'), { servir });
  assert.deepEqual(t.pedidos.map(([ano]) => ano).sort(), PUBLICADOS);
  assert.equal(maximo, 3);
  assert.deepEqual([...t.colunas], ['ano,codigo,uf,rede,escolas']);
  const texto = t.texto();
  for (const trecho of ['2021 e 2024: tabela do ano não publicada neste site', '2020: Censo Escolar do ano não está neste site',
    'Boa Esperança do Norte (MT) · 2019: sem rede municipal na tabela do ano', 'Só a rede municipal.', 'Sem número não é zero.',
    'A data de coleta de 2017 não foi guardada.', 'Não informada no catálogo do projeto.']) assert.ok(texto.includes(trecho), trecho);
  assert.doesNotMatch(texto, /IBGE|\.ods|987654321|undefined|NaN/);
  const links = t.documento.querySelectorAll('.fonte a').map((a) => a.getAttribute('href'));
  assert.ok(links.includes(ficha.anos[2018].url) && links.includes(`https://exemplo.org/site/${arquivoDe(2018)}`));

  // Outro recorte dos mesmos anos não baixa nada.
  t.seguir(`#${painel([SANTOS], '2018', 'numero')}`);
  await t.assentar();
  assert.equal(t.pedidos.length, PUBLICADOS.length);
  assert.equal(t.documento.querySelector('.destaque__numero').textContent, '1 escola');

  // Só zeros: é número, e o eixo não desce abaixo de zero.
  const zeros = await pagina(painel([HERVAL], '2022,2023', 'linha'));
  assert.deepEqual(zeros.pedidos.map(([ano]) => ano), [2022, 2023]);
  assert.deepEqual(zeros.documento.querySelectorAll('.tabela data').map((d) => d.textContent), ['0', '0']);
  assert.ok(!zeros.documento.querySelectorAll('.eixo').some((e) => /^[-−]/.test(e.textContent)));

  const ausente = await pagina(painel([BOA], '2019', 'numero'));
  assert.match(ausente.documento.querySelector('.destaque').textContent, /sem nenhuma linha da rede municipal/);
}

async function falhas() {
  let caiu = true;
  const t = await pagina(painel([SANTOS], '2017,2019', 'tabela'), { servir: (p) => (p === arquivoDe(2018) && caiu ? null : ARQUIVOS.get(p)) });
  assert.match(t.texto(), /Censo Escolar de 2018: não foi possível baixar o arquivo \(o servidor respondeu 404\)/);
  assert.equal(t.documento.querySelectorAll('.tabela').length, 0);
  assert.equal(t.pedidos.length, 3);
  caiu = false;
  t.botao('Tentar de novo').click();
  await t.assentar();
  assert.deepEqual(t.pedidos.slice(3), [[2018, 'reload']]);
  assert.deepEqual(t.documento.querySelectorAll('.tabela data').map((d) => d.textContent), ['80', '1', '80']);

  // O mesmo tamanho com outro conteúdo: só o SHA-256 separa.
  const trocado = Buffer.from(ARQUIVOS.get(arquivoDe(2019)).toString().replace('"escolas":80', '"escolas":81'));
  assert.equal(trocado.length, ficha.anos[2019].parquet_bytes);
  const outro = await pagina(painel([SANTOS], '2018,2019', 'tabela'), { servir: (p) => (p === arquivoDe(2019) ? trocado : ARQUIVOS.get(p)) });
  assert.match(outro.texto(), /Censo Escolar de 2019: A ficha e o arquivo da série vieram de coletas diferentes/);
  assert.equal(outro.documento.querySelectorAll('.tabela').length, 0);

  const semSubtle = await pagina(painel([SANTOS], '2018,2019', 'tabela'), { cripto: {} });
  assert.match(semSubtle.texto(), /não consegue conferir o SHA-256/);
  assert.deepEqual(semSubtle.pedidos, []);
  assert.equal((await C.conferirArquivoDoAno(new ArrayBuffer(1), ficha.anos[2018], 2018, webcrypto.subtle)).motivo, 'arquivos_divergentes');
}

async function imagem() {
  const t = await pagina(painel([SANTOS, BOA], '2017,2021', 'tabela'));
  const criar = t.documento.createElement;
  const arquivos = [];
  t.documento.createElement = (nome) => {
    if (nome !== 'canvas') return criar(nome);
    const textos = [];
    const ctx = { fillRect() {}, drawImage() {}, measureText: () => ({ width: 100 }), fillText: (s) => textos.push(s) };
    return { getContext: () => ctx, toBlob: (pronto, type) => pronto(new Blob([textos.join('\n')], { type })) };
  };
  t.documento.body.addEventListener('click', ({ target }) => {
    if (target.getAttribute('download')) arquivos.push(resolveObjectURL(target.getAttribute('href')));
  });
  t.botao('Baixar PNG').click();
  for (let k = 0; k < 100 && !arquivos.length; k += 1) await new Promise((r) => setTimeout(r, 5));
  const png = await arquivos[0].text();
  for (const trecho of ['Unidade: escolas.', 'Conta só as escolas que dependem da prefeitura.', 'Fonte: Inep, Censo Escolar.', 'Sem número publicado neste site em 2020 e 2021: não é zero.',
    'A data de coleta de 2017 não foi guardada.', 'sem rede municipal na tabela do ano', 'município fora da tabela do ano']) assert.ok(png.includes(trecho), trecho);
  assert.doesNotMatch(png, /IBGE|undefined/);
}

// Os Parquets de um site construído: Santos tem 80 escolas municipais em 2023 e em 2024.
async function construido(site) {
  const t = await telaDe(site)(painel([SANTOS], '2023,2024', 'tabela'));
  assert.deepEqual(t.documento.querySelectorAll('.tabela data').map((d) => d.textContent), ['80', '80']);
  // O texto curto fica só na opção do campo. O título do painel continua com o rótulo inteiro.
  const opcao = t.documento.querySelectorAll('.entendido__metrica option').find((o) => o.getAttribute('value') === 'escolas_municipais');
  assert.equal(opcao.textContent, 'Escolas da rede municipal');
  assert.match(t.paineis()[0], /^Escolas com matrícula na rede municipal/);
}

(async () => {
  conferencias();
  modelo();
  retencao();
  await tela();
  await falhas();
  await imagem();
  if (process.argv[2]) await construido(process.argv[2]);
})().catch((erro) => {
  console.error(erro);
  process.exit(1);
});
