// Testes da busca em português (web/pergunta.js) no Node, sem rede. São casos escritos para o motor, um por regra; os
// conjuntos de avaliação ficam em docs/avaliacao e rodam em ferramentas/avaliar_perguntas.mjs. Chamado por
// tests/test_pergunta.py, com o catálogo publicado, a ficha da população e as séries sintéticas do PIB, da PPM e das escolas.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const E = require('../web/especificacao.js');
const B = require('../web/busca.js');
const P = require('../web/pergunta.js');

const json = (caminho) => JSON.parse(fs.readFileSync(caminho, 'utf-8'));
const [catalogo, ficha, pib, ppm, escolas] = process.argv.slice(2).map(json);
const municipios = B.indexar(json(path.join(__dirname, 'fixtures/municipios.json')));
const NOMES = new Map(municipios.map((m) => [m.codigo, `${m.nome} ${m.uf}`]));
const motor = P.preparar(E.comCobertura(catalogo, [ficha]), municipios, { anoCorrente: 2026 });
const nomes = (painel) => painel.territorio.municipios.map((c) => NOMES.get(c)).join(', ');
const resumo = (p) => `${nomes(p)} | ${p.periodo.de}-${p.periodo.ate} | ${p.grafico}`;

// ---------------------------------------------------------------- respostas

const RESPOSTAS = {
  // Nome e UF, nas formas em que se escreve.
  'pop. Santos': 'Santos SP | 2026-2026 | numero',
  'População de Porto Alegre – RS': 'Porto Alegre RS | 2026-2026 | numero',
  'População de Santos/SP, São Vicente/SP e Guarujá/SP em 2021': 'Santos SP, São Vicente SP, Guarujá SP | 2021-2021 | barras',
  'Qual é a população de Uruguaiana (Rio Grande do Sul)?': 'Uruguaiana RS | 2026-2026 | numero',
  'qual a populacao da cidade de santos no estado de sao paulo': 'Santos SP | 2026-2026 | numero',
  'quantos habitantes a cidade de Goiás tem': 'Goiás GO | 2026-2026 | numero',
  'população de BH e Floripa': 'Belo Horizonte MG, Florianópolis SC | 2026-2026 | barras',
  'população de São João del-Rei em 2020': 'São João del Rei MG | 2020-2020 | numero',
  'populacao olho dagua das cunhas ma': 'Olho d\'Água das Cunhãs MA | 2026-2026 | numero',
  'população de Alta Floresta do Oeste': 'Alta Floresta D\'Oeste RO | 2026-2026 | numero',
  'população de santos dumont': 'Santos Dumont MG | 2026-2026 | numero',
  // Nome que também é palavra comum.
  'população de Contagem e Betim em 2020': 'Contagem MG, Betim MG | 2020-2020 | barras',
  'me dá a população de Feliz RS': 'Feliz RS | 2026-2026 | numero',
  'habitantes de Saúde BA em 2019': 'Saúde BA | 2019-2019 | numero',
  // Grafia.
  'população de Sorocba em 2020': 'Sorocaba SP | 2020-2020 | numero',
  'população de São José dos Campso': 'São José dos Campos SP | 2026-2026 | numero',
  'populaçao de Agua Bbranca AL': 'Água Branca AL | 2026-2026 | numero',
  // Tempo.
  'população santos 2015-2020': 'Santos SP | 2015-2020 | linha',
  'população de Recife antes de 2018': 'Recife PE | 2013-2017 | linha',
  'há 10 anos quantos habitantes tinha Natal': 'Natal RN | 2016-2016 | numero',
  'populacao lages sc de 2018 pra ca': 'Lages SC | 2018-2026 | linha',
  'quantos moradores Santos SP tinha em 2020 e quantos tem hoje': 'Santos SP | 2020-2026 | linha',
  'população de Santos em 2020, 2021 e 2024': 'Santos SP | 2020-2024 | linha',
  'população de Santos de 2021 a 2024': 'Santos SP | 2021-2024 | linha',
  'a população de Santos está diminuindo?': 'Santos SP | 2013-2026 | linha',
  'Lages: quantos habitantes por ano?': 'Lages SC | 2013-2026 | linha',
  // Período relativo: conta do fim que a pergunta diz, e do último ano da série quando ela não diz.
  'população de Santos nos últimos 5 anos': 'Santos SP | 2022-2026 | linha',
  'população de Santos nos últimos 5 anos até hoje': 'Santos SP | 2022-2026 | linha',
  'população de Santos nos últimos 5 anos, desde 2022': 'Santos SP | 2022-2026 | linha',
  'população de Santos na última década': 'Santos SP | 2017-2026 | linha',
  'população de Santos nos últimos 5 anos até 2020': 'Santos SP | 2016-2020 | linha',
  'população de Santos nos últimos cinco anos, até o ano de 2020': 'Santos SP | 2016-2020 | linha',
  'até 2020, nos últimos 5 anos, população de Santos': 'Santos SP | 2016-2020 | linha',
  'população de Santos nos últimos 5 anos antes de 2020': 'Santos SP | 2015-2019 | linha',
  'população de Santos nos últimos 5 anos até o ano passado': 'Santos SP | 2021-2025 | linha',
  'população de Santos nos últimos 4 anos até 2024': 'Santos SP | 2021-2024 | linha',
  'população de Santos até 2020': 'Santos SP | 2013-2020 | linha',
  'população de Recife há um ano': 'Recife PE | 2025-2025 | numero',
  'população de Recife há 1 ano': 'Recife PE | 2025-2025 | numero',
  'população de Recife um ano atrás': 'Recife PE | 2025-2025 | numero',
  // "Há" e "faz" que não são data.
  'quantas pessoas há em Santos': 'Santos SP | 2026-2026 | numero',
  'quantas pessoas há em Santos em 2020': 'Santos SP | 2020-2020 | numero',
  'faz um ano a ano da população de Santos': 'Santos SP | 2013-2026 | linha',
  // Gráfico. A tabela acompanha todos.
  'população em barras de Santos': 'Santos SP | 2026-2026 | barras',
  'faz uma tabela da população de Santos': 'Santos SP | 2026-2026 | tabela',
  'tabela e gráfico de barras da população de Lages de 2015 a 2020': 'Lages SC | 2015-2020 | barras',
  // Comparação.
  'Qual cidade é mais populosa: Londrina ou Maringá?': 'Londrina PR, Maringá PR | 2026-2026 | barras',
  'Santos tem mais habitantes que Guarujá?': 'Santos SP, Guarujá SP | 2026-2026 | barras',
  'compare a população de Santos com a de Guarujá': 'Santos SP, Guarujá SP | 2026-2026 | barras',
};
// Os exemplos que a página mostra.
const daPagina = /const EXEMPLOS = \[(.*)\];/.exec(fs.readFileSync(path.join(__dirname, '../web/consulta.js'), 'utf-8'))[1].split(',').map((x) => x.trim().slice(1, -1));
assert.deepEqual(daPagina.map((p) => resumo(motor.interpretar(p).painel)), ['Natal RN | 2026-2026 | numero', 'Santos SP, Guarujá SP | 2019-2026 | linha']);
for (const [pergunta, esperado] of Object.entries(RESPOSTAS)) {
  const r = motor.interpretar(pergunta);
  assert.equal(r.ok ? resumo(r.painel) : `${r.tipo}/${r.motivo}`, esperado, pergunta);
  // Só sai especificação que a validação aceita, e que cabe num link que abre igual.
  const texto = E.serializar({ v: 1, paineis: [r.painel] });
  assert.ok(texto.ok, pergunta);
  assert.deepEqual(E.abrir(E.comCobertura(catalogo, [ficha]), texto.texto).paineis[0].painel, r.painel, pergunta);
  assert.match(r.explicacao, /^Entendi: população estimada de .*\.$/);
}
assert.match(motor.interpretar('população de Sorocba').explicacao, /Sorocaba \(SP\), que você escreveu "Sorocba", em 2026, o ano mais recente, porque a pergunta não diz outro\.$/);
assert.doesNotMatch(motor.interpretar('população de Santos em 2026').explicacao, /mais recente/);

// ---------------------------------------------------------------- perguntas de volta

const DUVIDAS = {
  'população de Santos, São Vicente e Guarujá em 2024': ['homonimo', ['Santos SP, São Vicente RN, Guarujá SP | 2024-2024 | barras', 'Santos SP, São Vicente SP, Guarujá SP | 2024-2024 | barras']],
  'população de Presidente Kennedy': ['homonimo', ['Presidente Kennedy TO | 2026-2026 | numero', 'Presidente Kennedy ES | 2026-2026 | numero']],
  'compare a população de santos, são paulo e campinas': ['municipio_ou_estado', ['Santos SP, Campinas SP | 2026-2026 | barras', 'Santos SP, Campinas SP, São Paulo SP | 2026-2026 | barras']],
  'população de Cachoeiro': ['grafia', ['Cachoeira BA | 2026-2026 | numero', 'Cachoeiro de Itapemirim ES | 2026-2026 | numero']],
  'população de Paris': ['grafia', ['Patis MG | 2026-2026 | numero', 'Parisi SP | 2026-2026 | numero']],
  'população de São Paulo em 2020': ['municipio_ou_estado', ['São Paulo SP | 2020-2020 | numero']],
  'população de São José': ['homonimo', ['São José SC | 2026-2026 | numero']],
  'população de Sorocab': ['grafia', ['Sorocaba SP | 2026-2026 | numero']],
  'população de Luanda': ['grafia', ['Loanda PR | 2026-2026 | numero']],
  'Evolução de Santos': ['falta_metrica', ['Santos SP | 2013-2026 | linha']],
  'quanto cresceu a população de Santos em 2020': ['periodo_vago', ['Santos SP | 2019-2020 | linha', 'Santos SP | 2020-2026 | linha']],
  'população de Santos nos últimos anos': ['periodo_vago', ['Santos SP | 2013-2026 | linha']],
  'população de Santos nos últimos 5 anos até 2020 até 2021': ['periodo_vago', []],
  'população de Santos nos últimos 2 anos até 2021 até 2020': ['periodo_vago', []],
  'população de Santos nos últimos 5 anos desde 2015': ['periodo_vago', []],
  'linha e barras da população de Lages de 2015 a 2020': ['grafico', ['Lages SC | 2015-2020 | linha', 'Lages SC | 2015-2020 | barras']],
  'população em barras': ['falta_municipio', []],
};
for (const [pergunta, [motivo, opcoes]] of Object.entries(DUVIDAS)) {
  const r = motor.interpretar(pergunta);
  assert.deepEqual([r.ok, r.tipo, r.motivo, (r.opcoes || []).map((o) => resumo(o.painel))], [false, 'ambigua', motivo, opcoes], pergunta);
}

// ---------------------------------------------------------------- recusas

// Nada daqui pode virar população. Em várias, toda palavra solta é conhecida: o que muda o pedido é a frase.
const RECUSAS = {
  tema_nao_publicado: ['quantas pessoas morrem em Santos', 'quantas pessoas trabalham em Santos', 'número de eleitores de Santos', 'população carcerária de Bauru',
    'população alfabetizada de Santos', 'quantas pessoas vivem em Santos e trabalham em Cubatão', 'Santos tem quantos habitantes? e quantas escolas?', 'habitantes por km2 em Santos',
    'população de gatos em Santos', 'intenações dos moradores de Santos', 'área de Santos', 'quantos moradores de Santos votaram em 2024'],
  recorte_nao_suportado: ['população de Minas Gerais', 'quantos habitantes tem Rio Grande do Sul', 'população do Distrito Federal', 'população de Santos por bairro', 'população de Santos em março de 2020',
    'população em março de 2020', 'população de Santos em 2020 e do Guarujá em 2021', 'diferença de população entre Santos e Guarujá', 'quantos brasileiros moram em Santos',
    'população de todos os municípios menos Santos', 'a população de Santos vai cair?', 'população de Santos segundo o censo', 'gráfico de pizza da população de Santos',
    'qual a maior cidade de SP em população', 'população de Santos exceto crianças'],
  ano_fora_da_serie: ['população de Santos no ano 2000', 'população de Santos de 2010 a 2020', 'população de Santos de 2020 a 2030', 'população de Santos nos últimos 20 anos',
    'população de Santos na década de 90', 'há 30 anos quantos habitantes tinha Santos', 'população de Santos nos últimos 5 anos até 2015'],
  ano_sem_estimativa: ['população de Belém em 2023', 'população de Santos de 2022 a 2023', 'população de Santos nos últimos 2 anos até 2023'],
  municipio_desconhecido: ['população de Santos RJ', 'população de Embu', 'população de Lisboa em 2020', 'população de Atenas'],
  fora_do_escopo: ['quantos turistas visitam Santos', 'quando Santos foi fundada', 'melhor cidade para morar em Santos'],
  nao_entendida: ['', '   ', 'oi', 'asdfgh', 'quanto é 2+2', '<script>alert(1)</script>', 'não quero a população de Santos', 'população flutuante de Santos', 'população de Santos FC',
    'quantas pessoas foram a Santos em 2020', 'quantas pessoas de Santos moram em Campinas', 'pessoas de Santos que moram em Campinas', 'quantos moradores de Campinas são de Santos', 'população de Santos mais Guarujá',
    'população de Londrina menos Maringá', 'quanta gente passa por Santos', 'quantas pessoas vivem sozinhas em Santos', 'quantas pessoas com mais de 60 anos vivem em Santos',
    'Santos tem mais de 100 mil habitantes?', 'população de Santos em 20', 'população de Santos nos últimos 0 anos', 'população de Santos há 0 anos', `população de Santos ${'a'.repeat(300)}`],
};
for (const [motivo, perguntas] of Object.entries(RECUSAS)) {
  for (const pergunta of perguntas) {
    const r = motor.interpretar(pergunta);
    assert.deepEqual([r.ok, r.tipo, r.motivo], [false, 'sem_resposta', motivo], pergunta.slice(0, 80));
    assert.ok(r.mensagem.length > 20, pergunta);
    // O que se oferece no lugar também passa pela validação, e fala do município que a pergunta citou.
    for (const o of r.opcoes) assert.equal(E.validar(E.comCobertura(catalogo, [ficha]), o.painel).ok, true, pergunta);
  }
}
assert.match(motor.interpretar('número de eleitores de Santos').mensagem, /^O tema Eleições ainda não está na consulta \(li "eleitores"\)\. População estimada por município, de 2013 a 2026/);
assert.deepEqual(motor.interpretar('população de Santos de 2010 a 2020').opcoes.map((o) => resumo(o.painel)), ['Santos SP | 2013-2020 | linha', 'Santos SP | 2013-2026 | linha']);
assert.match(motor.interpretar('população de Atenas').mensagem, /^Não achei "Atenas" na lista de municípios do IBGE/);

// O período relativo dá o mesmo que o intervalo escrito por extenso: painel, link, motivo e opções, com ou sem estimativa no meio.
for (let fim = 2013; fim <= 2027; fim += 1) for (const n of [2, 3, 5, 10]) {
  const [relativo, explicito] = [`nos últimos ${n} anos até ${fim}`, `de ${fim - n + 1} a ${fim}`].map((q) => motor.interpretar(`população de Santos ${q}`));
  assert.deepEqual(relativo, explicito, `${n} anos até ${fim}`);
  if (relativo.ok) assert.equal(...[relativo, explicito].map((r) => E.serializar({ v: 1, paineis: [r.painel] }).texto));
}

// ---------------------------------------------------------------- todos os municípios

// Com a UF, em qualquer escrita, a resposta é o próprio município. Sem ela, ou é ele, ou a tela pergunta e ele está entre
// as opções. Nunca outro.
const iguais = new Map();
for (const m of municipios) iguais.set(m.chave, [...(iguais.get(m.chave) || []), m]);
for (const m of municipios) {
  for (const pergunta of [`população de ${m.nome} ${m.uf}`, `habitantes em ${m.nome} (${m.uf}) em 2020`, `${m.chave} ${m.uf.toLowerCase()} populacao 2019`]) {
    const r = motor.interpretar(pergunta);
    assert.deepEqual(r.ok && r.painel.territorio.municipios, [m.codigo], pergunta);
  }
  const r = motor.interpretar(`população de ${m.nome}`);
  if (r.ok) assert.deepEqual([r.painel.territorio.municipios, iguais.get(m.chave).length], [[m.codigo], 1], m.nome);
  else {
    assert.equal(r.tipo, 'ambigua', `${m.nome}: ${r.motivo}`);
    assert.ok(r.opcoes.some((o) => o.painel.territorio.municipios[0] === m.codigo), m.nome);
  }
}

// ---------------------------------------------------------------- sem cobertura, sem lista, outro ano

assert.equal(P.preparar(catalogo, municipios).interpretar('população de Santos').motivo, 'indisponivel');
assert.equal(P.preparar(E.comCobertura(catalogo, [ficha]), []).interpretar('população de Santos').ok, false);
const em2027 = P.preparar(E.comCobertura(catalogo, [ficha]), municipios, { anoCorrente: 2027 });
assert.equal(resumo(em2027.interpretar('população de Santos no ano passado').painel), 'Santos SP | 2026-2026 | numero');
assert.equal(em2027.interpretar('população de Santos este ano').motivo, 'ano_fora_da_serie');

// ---------------------------------------------------------------- as três séries na mesma consulta

// Como na página, o PIB só entra quando o site publica as séries. O catálogo sem elas não ganha a resposta.
assert.equal(motor.interpretar('PIB de Santos').motivo, 'tema_nao_publicado');
const publicado = { ...catalogo, bases: { ...catalogo.bases, ...pib.bases }, metricas: { ...catalogo.metricas, ...pib.metricas },
  cruzamentos_da_origem: [...catalogo.cruzamentos_da_origem, ...pib.cruzamentos_da_origem] };
const coberto = E.comCobertura(publicado, [ficha, ...Object.values(pib.fichas)]);
const comPib = P.preparar(coberto, municipios, { anoCorrente: 2026 });
const conferirLink = (painel, cat = coberto) => {
  const estado = E.serializar({ v: 1, paineis: [painel] });
  assert.ok(estado.ok);
  assert.deepEqual(E.abrir(cat, estado.texto).paineis[0].painel, painel);
};
for (const [pergunta, metrica, esperado] of [
  ['PIB a preços correntes de Correntes', 'pib', 'Correntes PE | 2023-2023 | numero'],
  ['PIB per capita de Rio Real em 2022', 'pib_per_capita', 'Rio Real BA | 2022-2022 | numero'],
  ['produto interno bruto por habitante de Contagem', 'pib_per_capita', 'Contagem MG | 2023-2023 | numero'],
  ['PIB atual de Araras em reais', 'pib', 'Araras SP | 2023-2023 | numero'],
  ['PIB de Natal nos últimos 5 anos até hoje', 'pib', 'Natal RN | 2019-2023 | linha'],
  ['PIB de Natal nos últimos 5 anos até 2018', 'pib', 'Natal RN | 2014-2018 | linha'],
  ['PIB de Recife até 5 anos atrás', 'pib', 'Recife PE | 2010-2021 | linha'],
  ['PIB de Recife até o último ano disponível', 'pib', 'Recife PE | 2010-2023 | linha'],
  ['PIB em reais de Recife em 2019', 'pib', 'Recife PE | 2019-2019 | numero'],
  ['PIB de Campinas até hoje', 'pib', 'Campinas SP | 2010-2023 | linha'],
  ['PIB de Aracaju SE em 2021', 'pib', 'Aracaju SE | 2021-2021 | numero'],
  ['em quanto ficou o PIB de Aracaju em 2021?', 'pib', 'Aracaju SE | 2021-2021 | numero'],
  ['quanto deu o PIB per capita de Recife em 2020?', 'pib_per_capita', 'Recife PE | 2020-2020 | numero'],
  ['qual o último PIB de Campinas?', 'pib', 'Campinas SP | 2023-2023 | numero'],
  ['PIB de Belém no Pará', 'pib', 'Belém PA | 2023-2023 | numero'],
  ['PIB de Natal de 2020 até 2020', 'pib', 'Natal RN | 2020-2020 | numero'],
  ['PIB de Natal depois de 2019 e antes de 2021', 'pib', 'Natal RN | 2020-2020 | numero'],
  ['PIB de Santos e Campinas nos últimos 5 anos até 2020', 'pib', 'Santos SP, Campinas SP | 2016-2020 | linha'],
  ['PIB de Natal e Recife desde 2010', 'pib', 'Natal RN, Recife PE | 2010-2023 | linha'],
  ['PIB de Natal e Recife por habitante', 'pib_per_capita', 'Natal RN, Recife PE | 2023-2023 | barras'],
]) {
  const r = comPib.interpretar(pergunta);
  assert.deepEqual(r.ok && [r.painel.metrica, resumo(r.painel)], [metrica, esperado], pergunta);
  assert.match(r.explicacao, /^Entendi: PIB/);
  conferirLink(r.painel);
}
assert.equal(comPib.interpretar('PIB de Fortaleza e, para Blumenau, o valor por habitante em 2017').motivo, 'varias_metricas');
for (const pergunta of Object.keys(RESPOSTAS)) assert.deepEqual(comPib.interpretar(pergunta), motor.interpretar(pergunta), pergunta);
for (const [pergunta, motivo, opcoes] of [
  ['PIB de Santos e também o per capita de Campinas em 2015', 'varias_metricas', []],
  ['PIB per capita e também o total de Campinas em 2015', 'varias_metricas', [['pib_per_capita', '2015'], ['pib', '2015']]],
  ['PIB de Fortaleza comparado com o per capita de Blumenau em 2017', 'varias_metricas', []],
  ['Compare o PIB per capita com o total de São José dos Campos em 2021', 'varias_metricas', [['pib_per_capita', '2021'], ['pib', '2021']]],
  ['PIB de Guarujá e população de Guarulhos em 2020', 'varias_metricas', []],
  ['PIB de Santos em 2023 e população em 2026', 'varias_metricas', []],
  ['PIB de Santos em 2020 e o per capita em 2021', 'varias_metricas', []],
  ['economia de Natal', 'falta_metrica', [['pib', '2023'], ['pib_per_capita', '2023']]],
  ['PIB e população de Natal', 'varias_metricas', [['pib', '2023'], ['populacao_estimada', '2026']]],
  ['população e PIB por habitante de Natal em 2020', 'varias_metricas', [['pib_per_capita', '2020'], ['populacao_estimada', '2020']]],
  ['PIB total e o per capita de Natal', 'varias_metricas', [['pib', '2023'], ['pib_per_capita', '2023']]],
  ['PIB total versus per capita de Natal', 'varias_metricas', [['pib', '2023'], ['pib_per_capita', '2023']]],
  ['PIB total ou per capita de Natal', 'varias_metricas', [['pib', '2023'], ['pib_per_capita', '2023']]],
  ['PIB per capita de São Paulo', 'municipio_ou_estado', [['pib_per_capita', '2023']]],
]) {
  const r = comPib.interpretar(pergunta);
  assert.deepEqual([r.tipo, r.motivo], ['ambigua', motivo], pergunta);
  assert.deepEqual(r.opcoes.map(({ painel }) => [painel.metrica, painel.periodo.ate]), opcoes, pergunta);
  for (const o of r.opcoes) conferirLink(o.painel);
}
for (const [pergunta, motivo, texto] of [
  ['renda per capita em Natal', 'nao_e_pib', /não mede a renda/],
  ['salário dos moradores de Natal', 'nao_e_pib', /salário/],
  ['riqueza das pessoas de Natal', 'nao_e_pib', /riqueza/],
  ['PIB de Natal por setor', 'recorte_nao_suportado', /setor/],
  ['PIB real de Natal', 'recorte_nao_suportado', /inflação/],
  ['PIB de Belém e do Pará', 'recorte_nao_suportado', /município/],
  ['PIB de Santos nos últimos 5 anos e de Campinas até 2020', 'recorte_nao_suportado', /período/],
  ['PIB de Santos nos últimos 5 anos e de Campinas em 2019', 'recorte_nao_suportado', /período/],
  ['PIB de Santos nos últimos 5 anos e PIB de Campinas até 2020', 'recorte_nao_suportado', /período/],
  ['PIB de SE', 'recorte_nao_suportado', /município/],
  ['Compare o PIB de SE com o de Aracaju em 2021', 'recorte_nao_suportado', /município/],
  ['pib de recife x se em 2018', 'recorte_nao_suportado', /município/],
  ['pib de recife e se em 2018', 'recorte_nao_suportado', /município/],
  ['pib de se e de recife em 2018', 'recorte_nao_suportado', /município/],
  ['PIB de Araras até 2015 e até 2021', 'recorte_nao_suportado', /intervalo/],
  ['PIB de Araras somente nos anos 2018, 2021', 'recorte_nao_suportado', /intervalo/],
  ['PIB de Araras nos últimos três anos ou até 2018', 'recorte_nao_suportado', /intervalo/],
  ['PIB de Araras em 2018 e em 2021 apenas', 'recorte_nao_suportado', /intervalo/],
  ['PIB de Araras em 2014 em reais do último ano', 'recorte_nao_suportado', /inflação/],
  ['PIB de Araras de 2014 em valores do último ano disponível', 'recorte_nao_suportado', /inflação/],
  ['PIB de Araras em 2015 em reais já atualizados', 'recorte_nao_suportado', /inflação/],
  ['PIB de Araras em 2014 em reais atualizados', 'recorte_nao_suportado', /inflação/],
  ['PIB de Araras em 2014 a preços de hoje', 'recorte_nao_suportado', /inflação/],
  ['PIB de Maceió em reais constantes de 2021', 'recorte_nao_suportado', /inflação/],
  ['PIB de Blumenau em 2018 em reais do ano 2022', 'recorte_nao_suportado', /inflação/],
  ['PIB de SE e de Recife em 2018', 'recorte_nao_suportado', /município/],
  ['PIB de Recife em 2010 em reais de 2023', 'recorte_nao_suportado', /inflação/],
  ['PIB per capita de Recife em 2015 em valores de 2022', 'recorte_nao_suportado', /inflação/],
  ['PIB de Campinas em preços de 2020', 'recorte_nao_suportado', /inflação/],
  ['PIB do Ceará e de Cascavel', 'recorte_nao_suportado', /município/],
  ['PIB do estado do Rio de Janeiro', 'recorte_nao_suportado', /município/],
  ['maior PIB entre Natal e Recife', 'recorte_nao_suportado', /ranking/],
  ['PIB de Natal em 2009', 'ano_fora_da_serie', /2010 a 2023/],
  ['PIB de Natal desde 2024', 'ano_fora_da_serie', /2010 a 2023/],
  ['PIB de Natal no ano passado', 'ano_fora_da_serie', /2010 a 2023/],
  ['PIB de Natal de 2012 a 2013 e de 2018 a 2019', 'recorte_nao_suportado', /intervalo/],
  ['PIB de Natal de 2012 a 2013 de 2018 a 2019', 'recorte_nao_suportado', /intervalo/],
  ['PIB de Natal nos últimos 2 anos e nos últimos 5 anos', 'recorte_nao_suportado', /intervalo/],
  ['PIB de Santos desde 2018 até 2015', 'recorte_nao_suportado', /intervalo/],
  ['PIB de Natal antes de 2013 ou depois de 2019', 'recorte_nao_suportado', /intervalo/],
  ['qualidade de vida e PIB das cidades de Santos e Campinas', 'fora_do_escopo', /não tem resposta/],
  ['PIB fictício de Natal', 'nao_entendida', /fictício/],
]) {
  const r = comPib.interpretar(pergunta);
  assert.deepEqual([r.tipo, r.motivo], ['sem_resposta', motivo], pergunta);
  assert.match(r.mensagem, texto);
  for (const o of r.opcoes) conferirLink(o.painel);
}
// Moeda estrangeira não é município nem outra métrica, em qualquer posição.
for (const pergunta of [
  'Em dólares, qual o PIB per capita de Paracatu em 2016?', 'Qual o PIB per capita de Paracatu em dólares em 2016?',
  'Dólares: PIB de Santos e Campinas em 2016', 'Em dólar americano, qual o PIB de Paracatu em 2016?', 'PIB de Paracatu em euros',
  'PIB em libras de Natal em 2016', 'PIB de Natal em reais e em dólares', 'PIB de Moeda em dólares', 'PIB de Paracatu em 2016 em €',
]) {
  const r = comPib.interpretar(pergunta);
  assert.deepEqual([r.tipo, r.motivo], ['sem_resposta', 'recorte_nao_suportado'], pergunta);
  assert.match(r.mensagem, /em reais.*outra moeda/, pergunta);
  for (const o of r.opcoes) conferirLink(o.painel);
}
for (const [pergunta, metrica, esperado] of [
  ['Em reais, qual o PIB per capita de Paracatu em 2016?', 'pib_per_capita', 'Paracatu MG | 2016-2016 | numero'],
  ['Compare em reais o PIB de Santos e Campinas em 2016', 'pib', 'Santos SP, Campinas SP | 2016-2016 | barras'],
  ['PIB de Moeda em 2016', 'pib', 'Moeda MG | 2016-2016 | numero'],
  ['PIB de Porto Real em 2016', 'pib', 'Porto Real RJ | 2016-2016 | numero'],
  ['PIB de Colares em 2016', 'pib', 'Colares PA | 2016-2016 | numero'],
]) {
  const r = comPib.interpretar(pergunta);
  assert.deepEqual(r.ok && [r.painel.metrica, resumo(r.painel)], [metrica, esperado], pergunta);
}
// Uma ficha faltando não troca a métrica nem impede a outra. O último ano é o da ficha, sem constante no motor.
const curta = { ...pib.fichas.pib, anos: { 2010: {}, 2011: {} } };
const parcial = P.preparar(E.comCobertura(publicado, [curta]), municipios);
assert.equal(parcial.interpretar('PIB de Natal').painel.periodo.ate, '2011');
assert.equal(parcial.interpretar('PIB por habitante de Natal').motivo, 'indisponivel');
assert.equal(parcial.interpretar('população de Natal').motivo, 'indisponivel');

// ---------------------------------------------------------------- PPM e as outras séries publicadas

const completo = { ...publicado, bases: { ...publicado.bases, ...ppm.bases }, metricas: { ...publicado.metricas, ...ppm.metricas },
  cruzamentos_da_origem: [...publicado.cruzamentos_da_origem, ...ppm.cruzamentos_da_origem] };
const fichas = [ficha, ...Object.values(pib.fichas), ...Object.values(ppm.fichas)];
const cinco = E.comCobertura(completo, fichas);
const busca = P.preparar(cinco, municipios, { anoCorrente: 2026 });
const contagem = busca.interpretar('quantos rebanhos em Santos em 2020?');
assert.equal(contagem.tipo, 'sem_resposta');
assert.match(contagem.mensagem, /contagem de rebanhos/);
assert.deepEqual(contagem.opcoes, []);
for (const pergunta of ['ovinos em Guamaré com registro', 'bovinos para rodeio em 2020',
  'ovinos em Bagé com marcação em 2020', 'quantos bovinos com marcação em 2021?',
  'bovinos de Taubaté, em liberdade, em 2024',
  'quantos ovinos Santa Inês existem na Bahia?', 'quantos bovinos Tabapuã existem?',
  'quantos ovinos Santa Inês na Bahia?',
  'quantos ovinos Morada Nova no Ceará?', 'quantos ovinos Morada Nova em 2020?',
  'ovinos no sertão em 2020', 'ovinos na mata e no sertão em 2020']) {
  const r = busca.interpretar(pergunta);
  assert.equal(r.tipo, 'ambigua', pergunta);
  assert.deepEqual(r.opcoes, []);
  assert.match(r.mensagem, /UF/);
}
for (const [pergunta, metrica, esperado] of [
  ['bovinos de Gado Bravo em 31/12/2017', 'bovinos', 'Gado Bravo PB | 2017-2017 | numero'],
  ['plantel de ovinos de Santos desde 31/12/2020', 'ovinos', 'Santos SP | 2020-2025 | linha'],
  ['ovinos em Santa Inês BA em 2020', 'ovinos', 'Santa Inês BA | 2020-2020 | numero'],
  ['ovinos em Morada Nova no Ceará em 2020', 'ovinos', 'Morada Nova CE | 2020-2020 | numero'],
  ['ovinos Morada Nova CE em 2020', 'ovinos', 'Morada Nova CE | 2020-2020 | numero'],
  ['quantos bovinos Santos tinha até 2020?', 'bovinos', 'Santos SP | 2013-2020 | linha'],
  ['quantos bovinos tem a cidade de Fazenda Nova em 2020?', 'bovinos', 'Fazenda Nova GO | 2020-2020 | numero'],
  ['como evoluiu o rebanho de bovinos de Santos nos dois últimos anos?', 'bovinos', 'Santos SP | 2024-2025 | linha'],
  ['comparar o efetivo de ovinos nos dois municípios de Santos e Campinas em 2020', 'ovinos', 'Santos SP, Campinas SP | 2020-2020 | barras'],
  ['qual o tamanho do plantel bovino de Santos?', 'bovinos', 'Santos SP | 2025-2025 | numero'],
  ['bovinos de Santos nos últimos três anos desde 2023', 'bovinos', 'Santos SP | 2023-2025 | linha'],
  ['contagem de bovinos de Santos nos três anos anteriores a 2021', 'bovinos', 'Santos SP | 2018-2020 | linha'],
  ['qtd. de cab. de ovinos em Santos nos três anos até 2020', 'ovinos', 'Santos SP | 2018-2020 | linha'],
  ['quantos bovinos Santos tinha no último triênio?', 'bovinos', 'Santos SP | 2023-2025 | linha'],
  ['série anual de ovinos em Santos', 'ovinos', 'Santos SP | 2013-2025 | linha'],
  ['tabelar o efetivo bovino de Santos em 2021', 'bovinos', 'Santos SP | 2021-2021 | tabela'],
  ['ovinos de Santos no último levantamento', 'ovinos', 'Santos SP | 2025-2025 | numero'],
  ['com quantas cabeças de bovinos Santos encerrou 2020?', 'bovinos', 'Santos SP | 2020-2020 | numero'],
  ['ovinos em Santos em 31 de dezembro de cada ano desde 2020', 'ovinos', 'Santos SP | 2020-2025 | linha'],
  ['bovinos em Santos em 31/12 de cada ano', 'bovinos', 'Santos SP | 2013-2025 | linha'],
  ['compare os rebanhos bovinos de Santos e Campinas em 2020', 'bovinos', 'Santos SP, Campinas SP | 2020-2020 | barras'],
  ['quantas cabeças formavam o rebanho ovino em Santos em 2020?', 'ovinos', 'Santos SP | 2020-2020 | numero'],
  ['como ficou a população de Santos em 2021?', 'populacao_estimada', 'Santos SP | 2021-2021 | numero'],
  ['ovinos de Taubaté até o ano passado (2025)', 'ovinos', 'Taubaté SP | 2013-2025 | linha'],
  ['ovinos de Taubaté até o ano passado (em 2025)', 'ovinos', 'Taubaté SP | 2013-2025 | linha'],
  ['ovinos de Taubaté desde 2019 (2019)', 'ovinos', 'Taubaté SP | 2019-2025 | linha'],
  ['bovinos em Taubaté com Marcação PB em 2021', 'bovinos', 'Taubaté SP, Marcação PB | 2021-2021 | barras'],
  ['como fechou o efetivo bovino de Marcação PB em 2021?', 'bovinos', 'Marcação PB | 2021-2021 | numero'],
  ['em quanto fechou o efetivo bovino de Marcação PB em 2021?', 'bovinos', 'Marcação PB | 2021-2021 | numero'],
  ['qual o último efetivo bovino disponível em Santos?', 'bovinos', 'Santos SP | 2025-2025 | numero'],
  ['quantas cabeças de ovinos foram contadas em Santos em 2020?', 'ovinos', 'Santos SP | 2020-2020 | numero'],
  ['lista os ovinos de Taubaté em 2021 em tabela', 'ovinos', 'Taubaté SP | 2021-2021 | tabela'],
  ['população bovina de Santos em 2020', 'bovinos', 'Santos SP | 2020-2020 | numero'],
  ['efetivo dos rebanhos bovinos de Santos em 2020', 'bovinos', 'Santos SP | 2020-2020 | numero'],
  ['quantos ovinos há em Santos em 2020?', 'ovinos', 'Santos SP | 2020-2020 | numero'],
  ['quantos bovinos ha em Santos?', 'bovinos', 'Santos SP | 2025-2025 | numero'],
  ['ovinos em Santos há dois anos', 'ovinos', 'Santos SP | 2024-2024 | numero'],
  ['qtd. de ovinos em Santos nos três últimos anos até 2020', 'ovinos', 'Santos SP | 2018-2020 | linha'],
  ['qtde de bovinos em Santos entre 2018 e 2020', 'bovinos', 'Santos SP | 2018-2020 | linha'],
  ['ovinos pelo IBGE em Santos em 2020', 'ovinos', 'Santos SP | 2020-2020 | numero'],
  ['compare os bovinos em Santos e Campinas em 2020', 'bovinos', 'Santos SP, Campinas SP | 2020-2020 | barras'],
  ['total de bovinos por município em Santos e Campinas em 2020', 'bovinos', 'Santos SP, Campinas SP | 2020-2020 | barras'],
  ['compare o total de bovinos em Santos e Campinas em 2020', 'bovinos', 'Santos SP, Campinas SP | 2020-2020 | barras'],
  ['qual é o tamanho do rebanho ovino em Santos em 2020?', 'ovinos', 'Santos SP | 2020-2020 | numero'],
  ['qual era o tamanho em cabeças do rebanho ovino em Santos em 2020?', 'ovinos', 'Santos SP | 2020-2020 | numero'],
  ['tamanho da população bovina em Santos em 2020', 'bovinos', 'Santos SP | 2020-2020 | numero'],
  ['quantos animais da espécie bovina havia em Santos em 2020?', 'bovinos', 'Santos SP | 2020-2020 | numero'],
  ['efetivo ovino de Santos em 2020 segundo a Pesquisa da Pecuária Municipal', 'ovinos', 'Santos SP | 2020-2020 | numero'],
  ['pesquisa do efetivo de bovinos de Santos em 2020', 'bovinos', 'Santos SP | 2020-2020 | numero'],
  ['bovinos de Guamaré RN e Registro SP em 2020', 'bovinos', 'Guamaré RN, Registro SP | 2020-2020 | barras'],
  ['ovinos no município de Rodeio em 2020', 'ovinos', 'Rodeio SC | 2020-2020 | numero'],
  ['ovinos por município e ano em Santos em 2020', 'ovinos', 'Santos SP | 2020-2020 | numero'],
  ['bovinos por município e ano em Santos e Guarujá', 'bovinos', 'Santos SP, Guarujá SP | 2013-2025 | linha'],
  ['bovinos por ano e município em Santos e Guarujá', 'bovinos', 'Santos SP, Guarujá SP | 2013-2025 | linha'],
  ['ovinos de Santos de 2018-2022', 'ovinos', 'Santos SP | 2018-2022 | linha'],
  ['população ovina de Santos em 2020', 'ovinos', 'Santos SP | 2020-2020 | numero'],
  ['cabeças ovinas de Santos em 2020', 'ovinos', 'Santos SP | 2020-2020 | numero'],
  ['cabeças de bovinos de Bezerros em 2020', 'bovinos', 'Bezerros PE | 2020-2020 | numero'],
  ['efetivo de Carneiros AL em 2020 de ovinos', 'ovinos', 'Carneiros AL | 2020-2020 | numero'],
  ['cria uma tabela de bovinos de Santos em 2020', 'bovinos', 'Santos SP | 2020-2020 | tabela'],
  ['por favor cria uma tabela de ovinos de Santos em 2020', 'ovinos', 'Santos SP | 2020-2020 | tabela'],
  ['quantos ovinos no fim do ano passado em Bezerros PE?', 'ovinos', 'Bezerros PE | 2025-2025 | numero'],
  ['gado ovino de Cordeiros em 2018', 'ovinos', 'Cordeiros BA | 2018-2018 | numero'],
  ['rebanho bovino de Touros RN e Carneiros AL até 2017', 'bovinos', 'Touros RN, Carneiros AL | 2013-2017 | linha'],
  ['bovinos de Pará de Minas nos últimos 3 anos até o fim de 2021', 'bovinos', 'Pará de Minas MG | 2019-2021 | linha'],
  ['ovinos de Santos nos últimos 3 anos até 31 de dezembro do ano de 2023', 'ovinos', 'Santos SP | 2021-2023 | linha'],
  ['ovinos de Santos nos últimos 2 anos até 31/12 do ano retrasado', 'ovinos', 'Santos SP | 2023-2024 | linha'],
  ['bovinos de Santos até 31 de dezembro do ano de 2021', 'bovinos', 'Santos SP | 2013-2021 | linha'],
  ['ovinos de Natal no último dia de 2020', 'ovinos', 'Natal RN | 2020-2020 | numero'],
  ['população de Gado Bravo em 2018', 'populacao_estimada', 'Gado Bravo PB | 2018-2018 | numero'],
  ['população de Guamaré e Touros em 2021', 'populacao_estimada', 'Guamaré RN, Touros RN | 2021-2021 | barras'],
  ['PIB de Santos e Bezerros', 'pib', 'Santos SP, Bezerros PE | 2023-2023 | barras'],
  ['PIB de Santos e Carneiros em 2022', 'pib', 'Santos SP, Carneiros AL | 2022-2022 | barras'],
  ['PIB de Bezerros em 2022', 'pib', 'Bezerros PE | 2022-2022 | numero'],
]) {
  const r = busca.interpretar(pergunta);
  assert.deepEqual(r.ok && [r.painel.metrica, resumo(r.painel)], [metrica, esperado], pergunta);
  if (metrica.endsWith('vinos')) assert.match(r.explicacao, /cabeças em 31 de dezembro/);
  conferirLink(r.painel, cinco);
}
for (const m of municipios) {
  for (const especie of ['bovinos', 'ovinos']) {
    const pergunta = `${especie} de ${m.nome} ${m.uf}`;
    const r = busca.interpretar(pergunta);
    assert.deepEqual(r.ok && [r.painel.metrica, r.painel.territorio.municipios], [especie, [m.codigo]], pergunta);
  }
}
for (const [pergunta, motivo, opcoes] of [
  ['tabela do gado de Santos e Recife desde 2021', 'falta_metrica', ['bovinos', 'ovinos']],
  ['rebanho de Recife em 2019', 'falta_metrica', ['bovinos', 'ovinos']],
  ['plantel de Recife em 2019', 'falta_metrica', ['bovinos', 'ovinos']],
  ['quantas cabeças de gado e de ovinos em Santos em 2020', 'falta_metrica', []],
  ['compare o gado de Santos com os ovinos de Campinas em 2020', 'falta_metrica', []],
  ['gado de Santos vs ovinos de Campinas em 2021', 'falta_metrica', []],
  ['compare ovinos com gado em Santos', 'falta_metrica', []],
  ['gado em Santos, ovinos em Campinas em 2021', 'falta_metrica', []],
  ['quantos ovinos havia em Santos, quantas cabeças de gado em Campinas?', 'falta_metrica', []],
  ['compare os ovinos de Santos e o plantel de Campinas em 2020', 'falta_metrica', []],
  ['compare os ovinos de Santos e o rebanho de Campinas em 2020', 'falta_metrica', []],
  ['compare o gado e os ovinos dos municípios de Santos e Campinas em 2020', 'falta_metrica', []],
  ['compare o gado das cidades de Santos e Recife com os ovinos de Campinas em 2020', 'falta_metrica', []],
  ['bovinos de Santos no último triênio desde 2025', 'periodo_vago', []],
  ['bovinos de Santos nos últimos três anos desde 31/12/2025', 'periodo_vago', []],
  ['ovinos de Santos nos três anos anteriores a 2021 desde 2020', 'periodo_vago', []],
  ['ovinos de Santos nos últimos três anos, de 2025 para cá', 'periodo_vago', []],
  ['ovinos de Santos nos últimos três anos, de 2025 em diante', 'periodo_vago', []],
  ['bovinos e ovinos de Recife em 2021', 'varias_metricas', ['bovinos', 'ovinos']],
  ['PIB per capita e total de ovinos de Recife em 2021', 'varias_metricas', ['pib_per_capita', 'ovinos']],
  ['população, bovinos em Recife', 'varias_metricas', ['bovinos', 'populacao_estimada']],
  ['bovinos e população de Gado Bravo PB em 2021', 'varias_metricas', ['bovinos', 'populacao_estimada']],
  ['ovinos de São Paulo', 'municipio_ou_estado', ['ovinos']],
  ['efetivo bovino de Palmas', 'homonimo', ['bovinos', 'bovinos']],
  ['Santos em 2020', 'falta_metrica', ['populacao_estimada', 'pib', 'pib_per_capita', 'bovinos', 'ovinos']],
]) {
  const r = busca.interpretar(pergunta);
  assert.deepEqual([r.tipo, r.motivo, r.opcoes.map((o) => o.painel.metrica)], ['ambigua', motivo, opcoes], pergunta);
  for (const o of r.opcoes) {
    conferirLink(o.painel, cinco);
    if (pergunta.startsWith('tabela')) assert.equal(resumo(o.painel), 'Santos SP, Recife PE | 2021-2025 | tabela');
  }
}
for (const pergunta of [
  'quantos bovinos por rebanho em Santos em 2021?', 'quantidade de ovinos por rebanho em Santos',
  'quantos bovinos tem cada rebanho em Santos em 2020?', 'ovinos de cada rebanho em Santos',
  'ovinos por ha em Guamaré em 2018', 'bovinos de Guamaré por ha', 'ovinos /ha em Santos em 2020',
  'quantos bovinos há em um ha em Santos em 2020?', 'quantos ovinos havia em dois ha em Santos em 2020?',
  'ovinos (ha) em Santos em 2020', 'bovinos [ha] em Santos em 2020', 'ovinos x ha em Santos em 2020',
  'ovinos em Santos no ano passado (2020)', 'ovinos em Santos em 2020 (ano retrasado)',
  'ovinos de Taubaté até o ano passado (2020)', 'ovinos de Taubaté até 31/12 do ano passado (2020)',
  'ovinos de Taubaté desde 2019 (2020)',
  'ovinos de Taubaté até o ano passado (em 2023)', 'população e bovinos de Taubaté até o ano passado (2020)',
  'ovinos de Taubaté até o ano passado no ano de 2020',
  'bovinos sobre o total do rebanho de Santos em 2020', 'quantos ovinos para cada dois animais em Santos em 2020?',
  'o rebanho bovino de Santos tinha 2020 cabeças?', 'Santos tem 2020 ovinos?',
  'ovinos com um só ano em Santos em 2020', 'ovinos/total do rebanho em Santos em 2020',
  'ovinos de três anos em Santos em 2020', 'ovinos de Santos desde 30/12/2020',
  'quantos rebanhos bovinos há em Santos e Campinas em 2020?',
  'nº de rebanhos bovinos em Santos e Campinas em 2020', 'N° de rebanhos de ovinos em Santos e Campinas em 2020',
  'liste os rebanhos bovinos de Santos e Campinas', 'quais são os rebanhos de ovinos de Santos e Campinas?',
  'relação de rebanhos bovinos de Santos e Campinas', 'lista dos rebanhos de ovinos em Santos e Campinas em 2020',
  'o rebanho de Santos era de 2020 cabeças de bovinos?',
  'quantos ovinos havia em apenas um plantel de Piracicaba em 2019?',
  'quantos bovinos tem cada plantel de Santos em 2020?', 'número de plantéis de ovinos em Santos em 2020',
  'o número de bovinos de Piracicaba foi exatamente 2021?', 'o total de ovinos de Piracicaba em 31/12 era 2019?',
  'quantos ovinos tinha apenas esse plantel de Corumbá em 2021?',
  'quantas cabeças havia no rebanho de bovinos dele em Corumbá em 2019?',
  'em Corumbá, em 2020, o número de ovinos era de até 2022?',
  'o número de bovinos em Santos chegou até 2022?',
  'o número de bovinos em Santos estava em até 2022?',
  'quantos bovinos havia no plantel número dois de Santos em 2020?', 'ovinos no rebanho nº um de Santos em 2021',
  'quantos bovinos havia no plantel A de Santos em 2020?', 'o total de bovinos em Santos era de dois em 2020?',
  'quantos bovinos havia no plantel X de Santos em 2020?',
  'o rebanho de ovinos de Santos tinha só dois em 2020?', 'quantos bovinos há numa fazenda nova?',
  'quantos ovinos tem uma fazenda nova?', 'quantos bovinos há em um campo verde?',
  'quantos ovinos existem numa fazenda nova em Goiás?',
  'o total de ovinos em Santos era entre 2019 e 2021?', 'o total de bovinos em Santos estava entre 2019 e 2021?',
  'os ovinos de Santos eram 2020?', 'o efetivo bovino de Santos era mais ou menos 2020?',
  'o rebanho de bovinos de Santos era de uns 2020?', 'Santos tinha apenas dois ovinos em 2020?',
  'plantel de bezerros e bovinos em Santos', 'plantel de bezerros (bovinos)',
  'quantos ovinos havia no plantel de carneiros em 2020?', 'existem 2021 no rebanho de ovinos em Santos?',
  'o rebanho de bovinos de Santos é de 2020?', 'o efetivo de ovinos em Santos chegou a cerca de 2018?',
  'Taubaté tinha 2020 cab. de bovinos?', 'O rebanho ovino de Taubaté era de até 2020 cabeças?',
  'o rebanho de ovinos de Santos fechou em 2020 cabeças?', 'o rebanho de ovinos de Santos somava de 2019 a 2020 cabeças?',
  'ovinos de Taubaté nos três anos anteriores a 2020 inclusive',
  'o total de cabeças de bovinos de Santos somava 2019 em 31/12?',
  'o rebanho bovino de Santos fechou com 2020 em 31/12?',
  'o número de cabeças de ovinos de Santos em 31/12 era de 2020?',
  'bovinos em relação ao total do rebanho de Santos em 2020', 'quantos bovinos havia para pesquisa em Santos em 2020?',
  'bovinos de pesquisa em Santos em 2020', 'ovinos da pesquisa em Santos em 2020',
  'ovinos em Santos em 2018 e em 2020', 'quantos bovinos há num rebanho em Santos em 2020?',
  'quantos bovinos em um só rebanho em Santos em 2020?', 'quantos bovinos num só rebanho em Santos em 2020?',
  'quantos ovinos de pelo em Santos em 2020', 'número de ovinos com pelo em Santos em 2020',
  'quantos bovinos há no total nas duas cidades Santos e Campinas em 2020?',
  'qual o total de ovinos dos dois municípios Santos e Campinas em 2020',
  'total de cabeças bovinas dos dois municípios Santos e Campinas em 2020',
  'bovinos em Santos / bovinos em Campinas em 2020',
  'número de bovinos de Santos / número de bovinos de Campinas em 2020',
  'quantidade de bovinos de Santos / quantidade de bovinos de Campinas em 2020',
  'quantos bovinos a mais Campinas tinha do que Santos em 2020', 'quantos ovinos a menos em Santos entre 2018 e 2020',
  'ovinos por município e rebanho em Guamaré em 2018', 'ovinos (cabeças/ha) de Santos',
  'ovinos por ano e por efetivo em Santos', 'ovinos por granja em 2020', 'bovinos por estância em 2020',
  'bovinos por município e registro em SP em 2020', 'ovinos por rodeio em 2020',
  'tamanho dos bovinos em Santos', 'tamanho dos animais da espécie ovina em Santos',
  'tamanho médio do rebanho ovino de Santos', 'peso dos animais da espécie ovina em Santos',
  'quantos bovinos existem em cada um dos rebanhos de Santos em 2020?', 'quantos são os rebanhos ovinos em Santos?',
  'quantas cabeças de bovinos existem em um rebanho de Santos em 2020?',
  'ovinos de Santos do ano de 2022 ao ano de 2018', 'ovinos de Santos de 2022-2018',
  'número de rebanhos ovinos de Santos em 2020', 'quantos rebanhos de bovinos existiam em Santos em 2020?',
  'efetivo de carneiros e ovinos em Santos', 'em Santos, quantas cabeças de cordeiros havia no rebanho ovino em 2020?',
  'Em Santos, quantas cabeças de bezerros há no rebanho bovino?',
  'bovinos de cria de Santos', 'ovinos com cria em Santos em 2020', 'bovinos com crias em Natal',
  'população de bovinas de Santos', 'população de ovinas em Natal em 2020', 'população de ovina em Recife',
  'população bovinas de Recife', 'população da bovina em Santos', 'cabeças de ovinas em Santos',
  'ovinos de Santos em %', 'bovinos em @ de Natal', 'gado em Santos + Recife', 'bovinos de Recife de 2022 a 2018',
  'quantas bovinas em Bagé', 'lã de ovinos em Pelotas', 'gado de corte de Natal', 'quantas ovelhas havia em Natal?', 'ovinos com até um ano em Bagé',
  'bovinos de um a dois anos de Natal', 'quantos bezerros no rebanho de Santos?', 'ovinos e carneiros em Santos',
  'ovinos de Santos por propriedade', 'vacas ordenhadas em Natal', 'bovinos e caprinos em Natal', 'gado leiteiro de Campinas',
  'ovinos de Santos em janeiro', 'ovinos de Santos em 30 de dezembro de 2020', 'ovinos de Natal no ano corrente',
  'ovinos de Natal em 2020 e de Recife em 2021', 'efetivo de bovinos de Natal em 2014 ou em 2020',
  'bovinos de SE e de Aracaju', 'rebanho bovino de Recife x se', 'bovinos de Cascavel e do Ceará',
  'ovinos da região Nordeste', 'bovinos do sul de São Paulo', 'gado do estado do Rio de Janeiro',
  'bovinos de Santos e do Pará', 'bovinos de Santos por habitante', 'quantos bovinos fictícios em Santos?',
]) assert.equal(busca.interpretar(pergunta).tipo, 'sem_resposta', pergunta);
for (const especie of ['bovinos', 'ovinos']) {
  for (const pedido of ['valor', 'preço', 'produção', 'abate']) {
    const r = busca.interpretar(`${pedido} de ${especie} em Santos`);
    assert.equal(r.tipo, 'sem_resposta');
    assert.match(r.mensagem, /efetivo.*cabeças/);
  }
  assert.equal(comPib.interpretar(`${especie} de Santos`).tipo, 'sem_resposta');
}
// Uma ficha mais curta muda só sua própria opção. Se faltar, não substitua a espécie pedida pela que sobrou.
const menor = { ...ppm.fichas.ovinos, anos: { 2016: {}, 2017: {}, 2018: {} } };
const encurtada = P.preparar(E.comCobertura(completo, [menor, ppm.fichas.bovinos]), municipios, { anoCorrente: 2026 });
assert.deepEqual(encurtada.interpretar('gado em Natal nos últimos 2 anos').opcoes.map((o) => resumo(o.painel)),
  ['Natal RN | 2024-2025 | linha', 'Natal RN | 2017-2018 | linha']);
assert.equal(encurtada.interpretar('ovinos de Natal no ano passado').motivo, 'ano_fora_da_serie');
assert.equal(encurtada.interpretar('ovinos de Natal até 2017').painel.periodo.de, '2016');
const ate2021 = { ...ppm.fichas.ovinos, anos: { 2019: {}, 2020: {}, 2021: {} } };
const outraEdicao = P.preparar(E.comCobertura(completo, [ate2021]), municipios, { anoCorrente: 2026 });
assert.deepEqual(outraEdicao.interpretar('ovinos de Santos nos últimos 2 anos até 31 de dezembro do ano de 2020').painel.periodo,
  { de: '2019', ate: '2020' });
const semBovinos = P.preparar(E.comCobertura(completo, [menor]), municipios);
assert.equal(semBovinos.interpretar('bovinos em Natal').motivo, 'indisponivel');
const escolha = semBovinos.interpretar('gado em Natal');
assert.deepEqual([escolha.tipo, escolha.opcoes.map((o) => o.painel.metrica)], ['ambigua', ['ovinos']]);

// ---------------------------------------------------------------- escolas da rede municipal

const POPULACAO_ESTIMADA = 'populacao_estimada';
const MUNICIPAIS = 'escolas_municipais';
const comEscolas = { ...completo, bases: { ...completo.bases, ...escolas.bases }, metricas: { ...completo.metricas, ...escolas.metricas },
  cruzamentos_da_origem: [...completo.cruzamentos_da_origem, ...escolas.cruzamentos_da_origem] };
const seis = E.comCobertura(comEscolas, [...fichas, ...Object.values(escolas.fichas)]);
const todas = P.preparar(seis, municipios, { anoCorrente: 2026 });
const opcoesDe = (r) => (r.opcoes || []).map((o) => o.painel);

const DAS_ESCOLAS = {
  'quantas escolas municipais tem Santos?': 'Santos SP | 2025-2025 | numero',
  'escolas municipais de Santos em 2021': 'Santos SP | 2021-2021 | numero',
  'escolas da prefeitura de Campinas em 2020': 'Campinas SP | 2020-2020 | numero',
  'quantas escolas da rede municipal há em Recife?': 'Recife PE | 2025-2025 | numero',
  'número de escolas da rede municipal de Recife em 2022': 'Recife PE | 2022-2022 | numero',
  // Período, com os dois extremos da série.
  'escolas municipais de Santos em 2019': 'Santos SP | 2019-2019 | numero',
  'escolas municipais de Santos em 2025': 'Santos SP | 2025-2025 | numero',
  'escolas municipais de Santos de 2019 a 2025': 'Santos SP | 2019-2025 | linha',
  'escolas da prefeitura de Natal entre 2020 e 2023': 'Natal RN | 2020-2023 | linha',
  'escolas municipais de Recife desde 2021': 'Recife PE | 2021-2025 | linha',
  'escolas da rede municipal de Natal até 2022': 'Natal RN | 2019-2022 | linha',
  // Tempo relativo: sem fim escrito, conta do último ano da ficha.
  'escolas municipais de Natal nos últimos 3 anos': 'Natal RN | 2023-2025 | linha',
  'escolas da prefeitura de Natal nos últimos três anos até 2022': 'Natal RN | 2020-2022 | linha',
  'escolas municipais de Natal no ano passado': 'Natal RN | 2025-2025 | numero',
  'escolas da rede municipal de Natal há dois anos': 'Natal RN | 2024-2024 | numero',
  // Mais de um município.
  'compare as escolas municipais de Santos e Guarujá': 'Santos SP, Guarujá SP | 2025-2025 | barras',
  'escolas da rede municipal de Santos e Campinas em 2023': 'Santos SP, Campinas SP | 2023-2023 | barras',
  'escolas municipais de Santos e Campinas desde 2021': 'Santos SP, Campinas SP | 2021-2025 | linha',
  // A UF separa os homônimos.
  'escolas municipais de Palmas TO': 'Palmas TO | 2025-2025 | numero',
  'escolas da prefeitura de Palmas PR em 2023': 'Palmas PR | 2023-2023 | numero',
  'escolas da rede municipal de Presidente Kennedy (ES)': 'Presidente Kennedy ES | 2025-2025 | numero',
  'escolas municipais de Belém no Pará em 2021': 'Belém PA | 2021-2021 | numero',
};
for (const [pergunta, esperado] of Object.entries(DAS_ESCOLAS)) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual(r.ok && [r.painel.metrica, resumo(r.painel)], [MUNICIPAIS, esperado], pergunta);
  conferirLink(r.painel, seis);
}
for (let fim = 2021; fim <= 2025; fim += 1) for (const n of [2, 3]) {
  const [relativo, explicito] = [`nos últimos ${n} anos até ${fim}`, `de ${fim - n + 1} a ${fim}`].map((q) => todas.interpretar(`escolas municipais de Santos ${q}`));
  assert.ok(relativo.ok && explicito.ok, `${n} anos até ${fim}`);
  assert.deepEqual(relativo.painel, explicito.painel, `${n} anos até ${fim}`);
}
for (const m of municipios) {
  const pergunta = `escolas municipais de ${m.nome} ${m.uf}`;
  const r = todas.interpretar(pergunta);
  assert.deepEqual(r.ok && [r.painel.metrica, r.painel.territorio.municipios], [MUNICIPAIS, [m.codigo]], pergunta);
}

// Homônimo sem UF: a tela pergunta, e as opções guardam a métrica e o ano.
for (const [pergunta, opcoes] of [
  ['escolas municipais de Palmas em 2022', ['Palmas PR | 2022-2022 | numero', 'Palmas TO | 2022-2022 | numero']],
  ['escolas da prefeitura de Presidente Kennedy', ['Presidente Kennedy ES | 2025-2025 | numero', 'Presidente Kennedy TO | 2025-2025 | numero']],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.ok, r.tipo, opcoesDe(r).map(resumo).sort()], [false, 'ambigua', opcoes], pergunta);
  for (const painel of opcoesDe(r)) {
    assert.equal(painel.metrica, MUNICIPAIS, pergunta);
    conferirLink(painel, seis);
  }
}

// "Pública" inclui a estadual e a federal, e "do município" pode ser só o lugar: a tela pergunta antes de abrir.
for (const [pergunta, municipio] of [
  ['quantas escolas públicas tem Santos?', 'Santos SP'],
  ['escolas públicas de Natal em 2022', 'Natal RN'],
  ['escolas do município de Santos', 'Santos SP'],
  ['número de escolas do município de Recife em 2021', 'Recife PE'],
  ['escolas públicas do município de Campinas desde 2020', 'Campinas SP'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.ok, r.tipo], [false, 'ambigua'], pergunta);
  for (const painel of opcoesDe(r)) {
    assert.deepEqual([painel.metrica, nomes(painel)], [MUNICIPAIS, municipio], pergunta);
    conferirLink(painel, seis);
  }
}

// O número da rede municipal não responde nada disto.
for (const pergunta of [
  // Outras redes.
  'escolas estaduais de Santos', 'escolas federais de Natal em 2022', 'escolas particulares de Campinas', 'escolas privadas de Recife em 2021',
  'escolas da rede estadual de Santos desde 2020', 'escolas municipais e estaduais de Santos', 'compare as escolas municipais e privadas de Santos em 2023',
  'escolas não municipais de Santos',
  // Todas as escolas.
  'todas as escolas de Santos', 'total de escolas de Santos em 2023', 'quantas escolas existem ao todo em Natal?',
  'escolas públicas e privadas de Natal em 2022',
  // Recortes.
  'escolas municipais de Santos por bairro', 'escolas municipais rurais de Santos', 'escolas municipais de ensino médio de Santos',
  'escolas municipais de Santos com internet', 'escolas municipais de tempo integral em Recife', 'creches municipais de Santos em 2022',
  'escolas municipais por habitante em Santos', 'percentual de escolas municipais em Santos', 'escolas municipais de Santos em março de 2022',
  'escolas municipais do estado do Ceará', 'escolas municipais do Brasil em 2023', 'qual cidade tem mais escolas municipais?',
  // Pessoas, matrículas e resultados.
  'alunos das escolas municipais de Santos', 'quantos alunos tem a rede municipal de Natal em 2023?', 'matrículas na rede municipal de Natal em 2023',
  'matrículas nas escolas da prefeitura de Recife', 'estudantes das escolas municipais de Campinas em 2021', 'alunos por escola municipal em Santos',
  'professores das escolas municipais de Santos', 'Ideb das escolas municipais de Santos em 2023',
  // Fora da série, ou com outra métrica.
  'escolas municipais de Santos em 2018', 'escolas municipais de Santos em 2026', 'escolas municipais de Santos de 2015 a 2020',
  'escolas municipais e população de Santos em 2021', 'PIB e escolas municipais de Natal em 2021',
]) {
  const r = todas.interpretar(pergunta);
  assert.equal(r.ok, false, pergunta);
  for (const painel of opcoesDe(r)) conferirLink(painel, seis);
}

// Uma escola, os nomes delas, a série escolar, a estrutura, o turno, o bairro, a fonte e a quantidade não são a contagem.
for (const pergunta of [
  'Quantos anos tem a Escola Municipal Santos Dumont?', 'História da Escola Municipal Santos Dumont',
  'Qual o número do Inep da Escola Municipal Santos Dumont?', 'Quais séries tem a Escola Municipal Getúlio Vargas?',
  'Quais séries têm as escolas municipais de Santos?', 'escolas municipais de Santos por série', 'Quantos anos têm as escolas municipais de Santos?',
  'escolas municipais de Santos com matrícula na primeira série', 'relação das escolas municipais de Santos', 'relação de escolas da prefeitura de Recife',
  'Em Recife, quantas escolas municipais ficam em Boa Viagem?', 'Em Recife, quantas escolas municipais com matrícula existem em Boa Viagem?',
  'escolas municipais de Santos por localidade', 'Quantas escolas municipais há em cada localidade de Santos?',
  'Em Santos, quantas escolas municipais têm luz?', 'Em Santos, quantas escolas municipais têm quadra?',
  'Quantas escolas municipais de Santos funcionam em um só período?',
  'Santos já teve 2020 escolas municipais?', 'Santos tem cerca de 2020 escolas municipais?', 'As escolas municipais de Santos são cerca de 2020?',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);
for (const pergunta of ['Segundo informações da prefeitura de Santos, quantas escolas existem na cidade?',
  'Quantas escolas existem em Santos, segundo a secretaria municipal de educação?', 'Quantas escolas existem em Santos, segundo a prefeitura?']) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.tipo, r.motivo], ['ambigua', 'falta_metrica'], pergunta);
}
// Dois nomes separados só por vírgula podem ser um bairro e a cidade.
for (const pergunta of ['escolas municipais em Boa Viagem, Recife', 'escolas municipais de Santos, Guarujá']) {
  assert.equal(todas.interpretar(pergunta).tipo, 'ambigua', pergunta);
}
// O painel mostraria só uma parte do pedido, ou outra coisa: nem abre, nem oferece um número no lugar.
for (const pergunta of [
  // O ano do máximo ou do mínimo, e o maior número já observado.
  'Em que ano Santos teve mais escolas municipais?', 'Em que ano Recife teve menos escolas municipais?',
  'Em que ano Santos e Campinas tiveram mais escolas municipais?', 'Qual foi o ano com menos escolas municipais em Santos e Campinas?',
  'Qual o maior número de escolas municipais que Santos e Campinas já tiveram?', 'Qual foi o menor número de escolas municipais de Santos e Campinas?',
  'Quando Santos e Campinas tiveram mais escolas municipais?',
  // O ano escolar.
  'Quantas escolas municipais de Santos têm segundo ano?', 'Quantas escolas municipais de Natal têm o segundo ano?',
  'Quantas escolas municipais com segundo ano existem em Recife?', 'Quantas escolas municipais de Santos e Campinas têm primeiro ano?',
  'Quantas escolas municipais de Santos têm 5º ano?', 'Quantas escolas municipais de Santos e Campinas têm 1º ano?',
  'Quantas escolas municipais de Santos e Campinas vão do sexto ao nono ano?',
  // O total ou outra rede, junto da municipal.
  'Quantas escolas existem ao todo em Santos e quantas são da prefeitura?', 'Quantas escolas tem Santos e quantas delas são municipais?',
  'Quantas escolas municipais tem Santos e quantas existem ao todo?', 'Quantas escolas Santos tem, e da prefeitura, quantas?',
  'Quantas escolas não são municipais em Santos?', 'Quantas escolas Santos tem fora da rede municipal?',
  'Quantas escolas da União e da prefeitura há em Santos?', 'Quantas escolas municipais e da União há em Santos?',
  // O estado e a cidade.
  'No Ceará, quantas escolas municipais existem e quantas ficam em Fortaleza?', 'No Ceará, quantas escolas municipais há? E em Fortaleza?',
  'Em Pernambuco, fora Recife, quantas escolas municipais existem?',
  // Uma procura entre todos os municípios.
  'Quais cidades têm mais escolas municipais que Santos e Campinas?', 'Quantos municípios têm mais escolas municipais que Santos e Campinas?',
  'Que cidade supera Santos e Campinas em escolas municipais?', 'Qual a posição de Santos e Campinas no ranking de escolas municipais?',
  // Os nomes.
  'Quais são as unidades escolares municipais de Santos?', 'Quais são todas as escolas municipais de Santos?', 'Liste todas as escolas municipais de Santos',
  // Uma palavra parecida com o nome de um município.
  'Quantas escolas municipais de madeira existem?', 'Quantas escolas municipais de madeira existem em Santos?',
]) {
  const r = todas.interpretar(pergunta);
  assert.equal(r.ok, false, pergunta);
  assert.ok(opcoesDe(r).every((painel) => nomes(painel) === 'Santos SP'), pergunta);
}
// "Primeiro ano da série" é um ano, e não a série inteira nem o ano escolar. A mensagem diz quais há.
for (const pergunta of ['Compare as escolas municipais de Santos e Campinas no primeiro ano da série',
  'Compare as escolas municipais de Santos e Campinas nos dois primeiros anos da série', 'Escolas municipais de Santos no segundo ano da série',
  'Compare as escolas municipais de Santos e Campinas do primeiro ao último ano da série']) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.ok, r.tipo, r.motivo], [false, 'ambigua', 'periodo_vago'], pergunta);
  assert.match(r.mensagem, /de 2019 a 2025/, pergunta);
}
// Os pedidos claros parecidos com esses continuam abrindo.
for (const [pergunta, esperado] of Object.entries({
  'De todas as escolas de Santos, quantas são municipais?': 'Santos SP | 2025-2025 | numero',
  'De quantas escolas é formada a rede municipal de Santos?': 'Santos SP | 2025-2025 | numero',
  'No Ceará, quantas escolas municipais tem Fortaleza?': 'Fortaleza CE | 2025-2025 | numero',
  'Em Fortaleza, no Ceará, quantas escolas municipais existem?': 'Fortaleza CE | 2025-2025 | numero',
  'Quem tem mais escolas municipais, Santos ou Campinas?': 'Santos SP, Campinas SP | 2025-2025 | barras',
  'Qual tem o maior número de escolas municipais, Santos ou Campinas?': 'Santos SP, Campinas SP | 2025-2025 | barras',
  'escolas municipais de União PI': 'União PI | 2025-2025 | numero',
  'em 2020 escolas municipais de Santos': 'Santos SP | 2020-2020 | numero',
  'Segundo a prefeitura, quantas escolas municipais tem Santos?': 'Santos SP | 2025-2025 | numero',
  'escolas da secretaria municipal de educação de Santos em 2022': 'Santos SP | 2022-2022 | numero',
  'série histórica das escolas municipais de Santos': 'Santos SP | 2019-2025 | linha',
  'compare as escolas municipais de Santos, Guarujá': 'Santos SP, Guarujá SP | 2025-2025 | barras',
  'escolas municipais de Santos SP, Guarujá SP': 'Santos SP, Guarujá SP | 2025-2025 | barras',
  'escolas municipais de Santos, Guarujá e Campinas': 'Santos SP, Guarujá SP, Campinas SP | 2025-2025 | barras',
  'Santos tinha mais escolas municipais do que Guarujá em 2021?': 'Santos SP, Guarujá SP | 2021-2021 | barras',
  'Quantas escolas municipais tem Santos e quantas tem Guarujá?': 'Santos SP, Guarujá SP | 2025-2025 | barras',
  'Quantas escolas municipais Natal tinha um ano depois de 2020?': 'Natal RN | 2021-2021 | numero',
  'Quantas escolas municipais Natal tinha um ano antes de 2023?': 'Natal RN | 2022-2022 | numero',
  'escolas municipais de Natal nos dois anos até 2023': 'Natal RN | 2022-2023 | linha',
  'escolas municipais de Natal nos dois anos antes de 2023': 'Natal RN | 2021-2022 | linha',
  'escolas municipais de Natal nos dois anos depois de 2020': 'Natal RN | 2021-2022 | linha',
  'escolas municipais de Natal depois de 2020': 'Natal RN | 2021-2025 | linha',
  'escolas municipais de Natal antes de 2023': 'Natal RN | 2019-2022 | linha',
})) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual(r.ok && [r.painel.metrica, resumo(r.painel)], [MUNICIPAIS, esperado], pergunta);
}

// A prefeitura como fonte, destino ou quem sabe a informação não diz a rede das escolas: a tela pergunta.
for (const pergunta of [
  'Segundo a secretaria de educação da prefeitura de Santos, quantas escolas existem na cidade?',
  'Quantas escolas existem em Santos, segundo informa a prefeitura?', 'Conforme informa a prefeitura de Natal, quantas escolas existem na cidade?',
  'Conforme informa a prefeitura, Santos tem quantas escolas?', 'Segundo estimativa da prefeitura, quantas escolas existem em Santos?',
  'Quantas escolas existem em Santos, segundo pesquisa da prefeitura?', 'Número de escolas em Santos publicado pela prefeitura',
  'Preciso informar à prefeitura quantas escolas existem em Santos', 'Pela prefeitura, quantas escolas existem em Santos?',
  'A prefeitura sabe quantas escolas tem Santos?', 'Qual o total municipal de escolas em Santos?', 'Informações municipais: quantas escolas tem Santos?',
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.ok, r.tipo, r.motivo], [false, 'ambigua', 'falta_metrica'], pergunta);
}
// A comparação sem o outro ano ou a outra cidade: a tela pergunta com o que comparar.
for (const pergunta of ['Santos tem mais escolas municipais do que em 2020?', 'Santos tem menos escolas municipais que em 2019?',
  'Santos tem mais escolas municipais do que tinha em 2020?', 'Quantas escolas municipais a mais Santos tem em relação a 2020?',
  'Santos tem mais escolas municipais?']) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.ok, r.tipo, r.motivo], [false, 'ambigua', 'periodo_vago'], pergunta);
}
for (const pergunta of [
  // A posição entre todos os municípios.
  'Santos é a cidade com mais escolas municipais?', 'Santos é o município que tem mais escolas municipais?', 'Santos é a que tem menos escolas municipais?',
  // O total de todas as redes.
  'Compare as escolas municipais com o total em Santos', 'Quantas escolas municipais há em relação ao total em Santos?',
  'Quantas escolas municipais existem em Santos e quantas são públicas?',
  // Os nomes, com o período ou a cidade no meio.
  'Quais são hoje as escolas municipais de Santos?', 'Quais eram em 2020 as escolas municipais de Santos?', 'Quais são, em Santos, as escolas municipais?',
  'Quais são, no município de Santos, as escolas municipais?', 'Que escolas municipais existem em Santos?', 'Que escolas da prefeitura existem em Recife?',
  'Quero ver todas as escolas municipais de Santos',
  // O funcionamento, o passado, a origem dos alunos e o lugar.
  'As escolas municipais de Santos funcionam hoje?', 'Quantas escolas já foram municipais em Santos?', 'Escolas municipais com alunos de Guarujá',
  'Escolas municipais de Santos por local',
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.ok, r.tipo, r.motivo], [false, 'sem_resposta', 'recorte_nao_suportado'], pergunta);
}
// O vínculo claro com a prefeitura e a comparação completa continuam abrindo.
for (const [pergunta, esperado] of Object.entries({
  'Quantas escolas a prefeitura de Santos mantém?': 'Santos SP | 2025-2025 | numero',
  'Quantas escolas tem a prefeitura de Santos?': 'Santos SP | 2025-2025 | numero',
  'Em 2022, a prefeitura de Santos mantinha quantas escolas?': 'Santos SP | 2022-2022 | numero',
  'Quantas escolas eram mantidas pela prefeitura em Santos em 2021?': 'Santos SP | 2021-2021 | numero',
  'De todas as escolas de Santos, quantas são da prefeitura?': 'Santos SP | 2025-2025 | numero',
  'Qual prefeitura mantinha menos escolas em 2024: a de Santos ou a de Campinas?': 'Santos SP, Campinas SP | 2024-2024 | barras',
  'Entre 2019 e 2022, a prefeitura de Santos passou a ter menos escolas?': 'Santos SP | 2019-2022 | linha',
  'Quantas escolas municipais tem Santos, segundo pesquisa da prefeitura?': null,
  'Santos tem mais escolas municipais hoje do que em 2020?': 'Santos SP | 2020-2025 | linha',
  'Tabela com o total de escolas municipais de Santos em 2023': 'Santos SP | 2023-2023 | tabela',
})) {
  const r = todas.interpretar(pergunta);
  // Com a rede escrita, a fonte não muda a métrica. A tela pode não entender a palavra que a apresenta.
  if (esperado === null) assert.ok(!r.ok || r.painel.metrica === MUNICIPAIS, pergunta);
  else assert.deepEqual(r.ok && [r.painel.metrica, resumo(r.painel)], [MUNICIPAIS, esperado], pergunta);
}

// O último ano é o da ficha.
const escolasAte2023 = { ...escolas.fichas[MUNICIPAIS],
  anos: Object.fromEntries(Object.entries(escolas.fichas[MUNICIPAIS].anos).filter(([ano]) => Number(ano) <= 2023)) };
const edicaoAnterior = P.preparar(E.comCobertura(comEscolas, [...fichas, escolasAte2023]), municipios, { anoCorrente: 2026 });
assert.equal(resumo(edicaoAnterior.interpretar('escolas municipais de Natal').painel), 'Natal RN | 2023-2023 | numero');
assert.equal(resumo(edicaoAnterior.interpretar('escolas da prefeitura de Natal nos últimos 2 anos').painel), 'Natal RN | 2022-2023 | linha');
assert.equal(edicaoAnterior.interpretar('escolas municipais de Natal em 2025').ok, false);

// Sem a métrica no catálogo, ou sem a ficha dela, nada abre nem é oferecido, e as outras séries continuam.
const semFicha = P.preparar(E.comCobertura(comEscolas, fichas), municipios, { anoCorrente: 2026 });
for (const outro of [busca, semFicha]) {
  for (const pergunta of Object.keys(DAS_ESCOLAS)) {
    const r = outro.interpretar(pergunta);
    assert.equal(r.ok, false, pergunta);
    assert.ok(opcoesDe(r).every((painel) => painel.metrica !== MUNICIPAIS), pergunta);
  }
}

// As escolas não mudam o que as outras métricas respondem, perguntam ou recusam.
for (const outro of [todas, semFicha]) {
  for (const pergunta of Object.keys(RESPOSTAS)) assert.deepEqual(outro.interpretar(pergunta), motor.interpretar(pergunta), pergunta);
  for (const pergunta of ['PIB de Natal', 'PIB de Santos e Campinas nos últimos 5 anos até 2020', 'PIB per capita de Rio Real em 2022',
    'PIB de Aracaju SE em 2021', 'bovinos de Santos nos últimos três anos desde 2023', 'ovinos em Morada Nova no Ceará em 2020']) {
    const r = outro.interpretar(pergunta);
    assert.equal(r.ok, true, pergunta);
    assert.deepEqual(r, busca.interpretar(pergunta), pergunta);
  }
}
for (const [pergunta, [motivo, opcoes]] of Object.entries(DUVIDAS)) {
  if (motivo === 'falta_metrica') continue; // Sem métrica escrita, cada série publicada é uma opção a mais.
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.tipo, r.motivo, opcoesDe(r).map(resumo)], ['ambigua', motivo, opcoes], pergunta);
}
for (const pergunta of Object.values(RECUSAS).flat()) assert.equal(todas.interpretar(pergunta).ok, false, pergunta.slice(0, 80));

// O ano no começo da frase é o fim do período relativo: ou a resposta termina nele, ou a tela pergunta.
for (const [outro, assunto, metrica] of [[busca, 'dos bovinos', 'bovinos'], [todas, 'dos bovinos', 'bovinos'], [todas, 'das escolas municipais', MUNICIPAIS]]) {
  const pergunta = `No fim de 2023, como foi a evolução ${assunto} nos últimos três anos em Bauru?`;
  const r = outro.interpretar(pergunta);
  if (r.ok) assert.deepEqual([r.painel.metrica, nomes(r.painel), r.painel.periodo], [metrica, 'Bauru SP', { de: '2021', ate: '2023' }], pergunta);
  else assert.equal(r.tipo, 'ambigua', pergunta);
  assert.ok(opcoesDe(r).every(({ periodo }) => !(periodo.de === '2023' && periodo.ate === '2025')), pergunta);
}
for (const [pergunta, metrica, de, ate] of [
  ['No fim de 2023, como foi a evolução das escolas municipais nos últimos três anos em Bauru?', MUNICIPAIS, '2021', '2023'],
  ['evolução das escolas municipais de Bauru nos últimos três anos até o fim de 2023', MUNICIPAIS, '2021', '2023'],
  ['escolas municipais de Bauru nos últimos três anos, terminando em 2023', MUNICIPAIS, '2021', '2023'],
  ['No fim do ano passado, como foi a evolução das escolas municipais nos últimos três anos em Bauru?', MUNICIPAIS, '2023', '2025'],
  ['No fim de 2022, como foi a evolução do PIB nos últimos três anos em Bauru?', 'pib', '2020', '2022'],
  ['No final de 2021, como foi a evolução da população nos últimos três anos em Bauru?', 'populacao_estimada', '2019', '2021'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual(r.ok && [r.painel.metrica, nomes(r.painel), r.painel.periodo], [metrica, 'Bauru SP', { de, ate }], pergunta);
}
// Data, parte do ano, começo e segundo período não viram o fim da duração.
for (const pergunta of [
  'Em 31/12/2023, como foi a evolução das escolas municipais nos últimos três anos em Bauru?',
  'No fim do primeiro semestre de 2023, como foi a evolução das escolas municipais nos últimos três anos em Bauru?',
  'Desde o fim de 2023, como foi a evolução das escolas municipais nos últimos três anos em Bauru?',
  'No fim de 2023 e nos últimos três anos, evolução das escolas municipais em Bauru',
  'população de Santos no fim de 2021 e de Campinas nos últimos três anos',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);
// Um ano solto igual ao primeiro da janela recente não vira o começo dela: a tela pergunta.
for (const pergunta of [
  'Em 2023, como foi a evolução das escolas municipais nos últimos três anos em Bauru?',
  'No ano de 2023, como foi a evolução das escolas municipais nos últimos três anos em Bauru?',
  'Em 2023, como foi a evolução dos bovinos nos últimos três anos em Bauru?',
  'Em 2021, como foi a evolução do PIB nos últimos três anos em Bauru?',
  'Em 2024, como foi a evolução da população nos últimos três anos em Bauru?',
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.ok, r.tipo, r.motivo, opcoesDe(r)], [false, 'ambigua', 'periodo_vago', []], pergunta);
}
// O começo, o fim e o intervalo escritos continuam valendo.
for (const [pergunta, de, ate] of [
  ['Desde 2023, como foi a evolução das escolas municipais nos últimos três anos em Bauru?', '2023', '2025'],
  ['A partir de 2023, como foi a evolução das escolas municipais nos últimos três anos em Bauru?', '2023', '2025'],
  ['Até 2023, como foi a evolução das escolas municipais nos últimos três anos em Bauru?', '2021', '2023'],
  ['escolas municipais de Bauru nos últimos três anos, de 2023 a 2025', '2023', '2025'],
  ['Em 2023, quantas escolas municipais tinha Bauru?', '2023', '2023'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual(r.ok && [r.painel.metrica, nomes(r.painel), r.painel.periodo], [MUNICIPAIS, 'Bauru SP', { de, ate }], pergunta);
}
// ---------------------------------------------------------------- formas de pedir comuns a todos os temas

for (const [pergunta, metrica, esperado] of [
  // "Como" no meio da frase, o tamanho e os dados.
  ['Como era a população de Bauru em 2018?', POPULACAO_ESTIMADA, 'Bauru SP | 2018-2018 | numero'],
  ['Me conta como a população de Natal mudou de 2015 a 2019', POPULACAO_ESTIMADA, 'Natal RN | 2015-2019 | linha'],
  ['Quero os dados da população de Campinas em 2021', POPULACAO_ESTIMADA, 'Campinas SP | 2021-2021 | numero'],
  ['Qual o tamanho da população de Recife em 2016?', POPULACAO_ESTIMADA, 'Recife PE | 2016-2016 | numero'],
  // Período.
  ['população de Santos partindo de 2014 e indo até 2017', POPULACAO_ESTIMADA, 'Santos SP | 2014-2017 | linha'],
  ['PIB de Recife nos 3 anos encerrados em 2019', 'pib', 'Recife PE | 2017-2019 | linha'],
  ['PIB de Natal nos 4 últimos anos', 'pib', 'Natal RN | 2020-2023 | linha'],
  ['Quantos bovinos havia em Bauru em cada um dos últimos 3 anos?', 'bovinos', 'Bauru SP | 2023-2025 | linha'],
  ['Bovinos de Bauru em 2021 e 2022', 'bovinos', 'Bauru SP | 2021-2022 | linha'],
  ['Lá em 2016, Santos tinha quantos ovinos?', 'ovinos', 'Santos SP | 2016-2016 | numero'],
  // PIB.
  ['Dá para organizar em tabela o PIB de Natal de 2015 a 2018?', 'pib', 'Natal RN | 2015-2018 | tabela'],
  ['Quanto valia o PIB de Bauru em 2012?', 'pib', 'Bauru SP | 2012-2012 | numero'],
  ['Quanto somou o PIB de Natal em 2014?', 'pib', 'Natal RN | 2014-2014 | numero'],
  ['PIB por cabeça de Natal em 2015', 'pib_per_capita', 'Natal RN | 2015-2015 | numero'],
  ['Compare em tabela o PIB de Santos e Campinas em 2019', 'pib', 'Santos SP, Campinas SP | 2019-2019 | tabela'],
  ['Compare o PIB per capita de Contagem e Betim de 2018 a 2020', 'pib_per_capita', 'Contagem MG, Betim MG | 2018-2020 | linha'],
  // Fora do PIB, a escolha entre as cidades escritas abre o painel com todas.
  ['Quem tem mais habitantes, Santos ou Recife?', POPULACAO_ESTIMADA, 'Santos SP, Recife PE | 2026-2026 | barras'],
  ['Tem mais gente em Santos ou em Guarujá?', POPULACAO_ESTIMADA, 'Santos SP, Guarujá SP | 2026-2026 | barras'],
  ['Quanto cresceu a população de Santos e Recife de 2015 a 2020?', POPULACAO_ESTIMADA, 'Santos SP, Recife PE | 2015-2020 | linha'],
  ['Tem como listar em tabela os rebanhos bovinos de Santos e Campinas em 2023?', 'bovinos', 'Santos SP, Campinas SP | 2023-2023 | tabela'],
  ['Natal ou Recife: qual tem mais bovinos?', 'bovinos', 'Natal RN, Recife PE | 2025-2025 | barras'],
  ['Total de ovinos em Santos e Recife em 2022', 'ovinos', 'Santos SP, Recife PE | 2022-2022 | barras'],
  ['Como se comparam os rebanhos ovinos de Natal e Recife em 2018?', 'ovinos', 'Natal RN, Recife PE | 2018-2018 | barras'],
  ['Recife ou Natal: quem tinha menos escolas municipais em 2022?', MUNICIPAIS, 'Recife PE, Natal RN | 2022-2022 | barras'],
  ['Estabelecimentos municipais de ensino em Campinas em 2023', MUNICIPAIS, 'Campinas SP | 2023-2023 | numero'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual(r.ok && [r.painel.metrica, resumo(r.painel)], [metrica, esperado], pergunta);
  conferirLink(r.painel, seis);
}
// Falta só um dado: a tela pergunta, em vez de dizer que não entendeu.
for (const [pergunta, motivo] of [
  ['Como anda a economia de Bauru?', 'falta_metrica'], ['efetivo pecuário de Natal em 2019', 'falta_metrica'],
  ['Natal tem mais ovinos ou bovinos?', 'varias_metricas'],
  ['população daquela cidade em 2019', 'falta_municipio'], ['Quantos bovinos existem no município onde moro?', 'falta_municipio'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.ok, r.tipo, r.motivo], [false, 'ambigua', motivo], pergunta);
}
// Frases vizinhas dessas que pedem outra coisa: previsão, procura entre todas, soma, parte do rebanho, correção ou anos soltos.
for (const pergunta of [
  'Como vai ser a população de Natal?', 'População de Santos daqui a cinco anos', 'população mais nova de Santos',
  'Qual a cidade mais populosa de Pernambuco?', 'Quais cidades têm PIB maior que Natal e Recife?', 'PIB maior que o de Natal ou Recife',
  'Quanto somou o PIB de Natal e Recife em 2020?', 'PIB de Natal em reais deste ano',
  'total de bovinos em Natal e Recife juntos', 'Bovinos registrados em Natal', 'bovinos de Natal em 2017 e 2019',
  'lã de ovinos em Santos em 2016', 'estabelecimentos municipais de ensino médio em Campinas',
  // O maior ou o menor PIB, também entre as cidades escritas.
  'Betim e Contagem: qual tem o PIB per capita mais alto em 2020?', 'O PIB de Santos foi menor que o de Campinas em 2019?',
  'Quem tem o menor PIB per capita, Natal ou Recife?', 'Entre Santos e Campinas, qual teve o maior PIB em 2020?',
  'Quem tem mais PIB, Santos ou Campinas?', 'Santos e Campinas: qual liderava em PIB em 2017?', 'O PIB de Santos supera o de Campinas?',
  // Todas as cidades, com as escritas só de referência.
  'Quais cidades têm mais população que Santos e Recife?', 'Cidades com mais habitantes que Santos e Recife', 'Quem tem mais população que Santos?',
  'Quais cidades têm mais bovinos que Santos e Recife?', 'Qual a posição de Santos e Recife no ranking de população?',
  // Contas.
  'Santos tem quantas escolas municipais a mais que Guarujá em 2022?', 'Quantos habitantes a mais Santos tem que Guarujá?',
  'Quantos habitantes Santos tem a mais hoje do que em 2015?', 'Quanto a população de Santos é maior que a de Guarujá?',
  'Qual a diferença entre Santos e Campinas na quantidade de escolas municipais em 2020?', 'Diferença de escolas municipais em Santos entre 2020 e 2023',
  'Diferença entre Santos e Recife no número de ovinos em 2019', 'Diferença entre o PIB de Santos e o de Campinas em 2020',
  'População de Santos em % da de Recife', 'Percentual do PIB de Santos em relação a Campinas', 'Subtraia a população de Guarujá da de Santos',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);

// ---------------------------------------------------------------- período, comparação e recorte que o painel perderia

for (const [pergunta, metrica, esperado] of [
  // "N anos antes" é um ano só. "Nos N anos antes" é um intervalo.
  ['População de Natal um ano antes de 2020', POPULACAO_ESTIMADA, 'Natal RN | 2019-2019 | numero'],
  ['População de Recife no ano anterior a 2019', POPULACAO_ESTIMADA, 'Recife PE | 2018-2018 | numero'],
  ['População de Natal nos dois anos antes de 2020', POPULACAO_ESTIMADA, 'Natal RN | 2018-2019 | linha'],
  ['População de Natal nos dois anos até 2020', POPULACAO_ESTIMADA, 'Natal RN | 2019-2020 | linha'],
  ['População de Natal dois anos depois de 2018', POPULACAO_ESTIMADA, 'Natal RN | 2020-2020 | numero'],
  ['População de Natal antes de 2020', POPULACAO_ESTIMADA, 'Natal RN | 2013-2019 | linha'],
  ['PIB de Natal um ano antes de 2020', 'pib', 'Natal RN | 2019-2019 | numero'],
  ['PIB de Natal dois anos depois de 2015', 'pib', 'Natal RN | 2017-2017 | numero'],
  ['PIB per capita de Recife nos três anos até 2020', 'pib_per_capita', 'Recife PE | 2018-2020 | linha'],
  ['PIB de Natal depois de 2015', 'pib', 'Natal RN | 2016-2023 | linha'],
  // Com os dois anos, ou as duas cidades, a comparação está completa.
  ['Santos tem mais habitantes hoje do que em 2015?', POPULACAO_ESTIMADA, 'Santos SP | 2015-2026 | linha'],
  ['Santos tem mais habitantes hoje do que o ano passado?', POPULACAO_ESTIMADA, 'Santos SP | 2025-2026 | linha'],
  ['Compare o PIB de Santos em 2015 com 2020', 'pib', 'Santos SP | 2015-2020 | linha'],
  ['Compare a população de Santos com a de Guarujá em 2015', POPULACAO_ESTIMADA, 'Santos SP, Guarujá SP | 2015-2015 | barras'],
  ['Compare o PIB de Santos com o de Campinas em 2015', 'pib', 'Santos SP, Campinas SP | 2015-2015 | barras'],
  ['Compare os bovinos de Santos com os de Campinas em 2020', 'bovinos', 'Santos SP, Campinas SP | 2020-2020 | barras'],
  ['Compare as escolas municipais de Santos com Campinas em 2020', MUNICIPAIS, 'Santos SP, Campinas SP | 2020-2020 | barras'],
  ['Santos e Guarujá: qual a cidade com mais habitantes em 2020?', POPULACAO_ESTIMADA, 'Santos SP, Guarujá SP | 2020-2020 | barras'],
  // Palavras que também aparecem nos pedidos recusados abaixo.
  ['Quantos habitantes há em Santos e em Guarujá?', POPULACAO_ESTIMADA, 'Santos SP, Guarujá SP | 2026-2026 | barras'],
  ['Em 2020 há quantos habitantes em Santos?', POPULACAO_ESTIMADA, 'Santos SP | 2020-2020 | numero'],
  ['Qual o valor atual do PIB de Santos?', 'pib', 'Santos SP | 2023-2023 | numero'],
  ['Você poderia informar a população de Santos em 2020?', POPULACAO_ESTIMADA, 'Santos SP | 2020-2020 | numero'],
  ['A prefeitura de Santos registra quantas escolas municipais na cidade?', MUNICIPAIS, 'Santos SP | 2025-2025 | numero'],
  ['No fim de 2023, evolução dos bovinos nos últimos três anos em Bauru', 'bovinos', 'Bauru SP | 2021-2023 | linha'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual(r.ok && [r.painel.metrica, resumo(r.painel)], [metrica, esperado], pergunta);
  conferirLink(r.painel, seis);
}
// A comparação só com um ano, a ponta da série e dois períodos: a tela pergunta.
for (const pergunta of [
  'Santos tem mais habitantes do que em 2015?', 'Santos e Guarujá têm mais habitantes do que em 2015?', 'Santos tem mais habitantes?',
  'Compare a população de Santos com 2015', 'Compare a população de Santos com hoje', 'População de Santos em relação a 2015',
  'Compare o PIB de Santos com 2015', 'Compare o PIB de Santos com o de 2015', 'Compare os bovinos de Santos com 2015',
  'Compare as escolas municipais de Santos com 2020', 'Compare as escolas municipais de Santos com as de 2020',
  'População de Santos e Recife no primeiro ano da série', 'População de Santos e Recife no primeiro ano',
  'PIB de Santos e Recife no primeiro e no último ano da série', 'Bovinos de Santos no primeiro ano da série',
  'No fim de 2023 e nos últimos três anos, evolução dos bovinos em Bauru', 'No fim de 2023 e nos últimos três anos, evolução dos ovinos em Bauru',
  'Nos últimos três anos e no fim de 2023, evolução dos bovinos em Bauru',
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.ok, r.tipo, r.motivo], [false, 'ambigua', 'periodo_vago'], pergunta);
}
for (const pergunta of [
  // O ano do máximo.
  'Em que ano Santos teve mais habitantes?', 'Em que ano Santos e Guarujá tiveram mais habitantes?', 'Em que ano a população de Santos e Guarujá foi maior?',
  'Em que ano o PIB de Santos foi maior?', 'Em que ano Santos teve mais bovinos?',
  // Divisão do município, área e soma.
  'População de Santos por localidade', 'Quantos moradores há em cada localidade de Santos?', 'População das localidades de Santos', 'PIB de Santos por localidade',
  'Quantos habitantes por ha tem Santos?', 'População de Santos (hab/ha)', 'PIB por ha de Santos em 2020', 'Escolas municipais por ha em Santos',
  'População de Santos + Guarujá', 'PIB de Santos + Campinas em 2020', 'Quantos habitantes têm Santos e Guarujá no total?',
  // Correção monetária.
  'PIB de Santos em 2015 em valor atualizado', 'PIB de Santos de 2015 em valor de hoje', 'PIB de Santos em 2015, valor atualizado', 'PIB de Santos em 2015 atualizado',
  'Valor atual do PIB de Santos de 2015',
  // A posição entre todas as cidades.
  'Santos é a cidade com mais habitantes?', 'Santos é o município que tem mais moradores?', 'Santos é a mais populosa?', 'Santos é a cidade com mais bovinos?',
  // O número é a quantidade.
  'Santos tem 2020 habitantes?', 'Santos tem cerca de 2020 habitantes?', 'A população de Santos é 2020?', 'A população de Santos era de 2020 pessoas?',
  'O número de escolas municipais de Santos é 2020?',
  // Períodos separados, conta e hipótese.
  'População de Santos antes de 2015 ou depois de 2020', 'População de Santos nos últimos 2 anos e nos últimos 5 anos',
  'Quanto Santos tem a mais de habitantes hoje do que em 2015?', 'Quantos habitantes Santos poderia ter?',
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.ok, r.tipo, r.motivo], [false, 'sem_resposta', 'recorte_nao_suportado'], pergunta);
}
for (const pergunta of ['Bovinos em Natal um ano antes de 2020', 'Bovinos em Natal dois anos depois de 2015', 'Compare os bovinos de Santos com os de 2015']) {
  assert.equal(todas.interpretar(pergunta).ok, false, pergunta);
}
// Um período ou outro: o painel não escolhe nem junta os dois.
for (const pergunta of [
  'População de Santos em 2015 ou 2021', 'População de Santos em 2015 ou em 2021', 'Em 2016 ou 2019, qual era a população de Recife?',
  'População de Santos hoje ou em 2015', 'População de Santos nos últimos 3 anos ou em 2015', 'PIB de Natal em 2015 ou 2018',
  'Escolas municipais de Santos em 2020 ou 2022',
  'População de Santos dois ou três anos antes de 2020', 'População de Santos 2 ou 3 anos antes de 2020', 'População de Natal um ou dois anos depois de 2016',
  'População de Santos um ano ou dois antes de 2020', 'População de Santos três anos antes de 2020 ou dois', 'População de Santos há um ou dois anos',
  'População de Santos nos últimos três anos ou dois', 'População de Santos nos últimos 2 ou 3 anos', 'PIB de Natal dois ou três anos antes de 2020',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);
for (const pergunta of ['População de Santos em 2015 ou 2021', 'População de Santos um ou dois anos antes de 2020']) {
  assert.equal(todas.interpretar(pergunta).motivo, 'recorte_nao_suportado', pergunta);
}
// "Ou" entre municípios, anos ligados por "e", intervalos e durações únicas continuam valendo.
for (const [pergunta, esperado] of [
  ['População de Santos ou Campinas em 2015', 'Santos SP, Campinas SP | 2015-2015 | barras'],
  ['População de Santos ou Campinas de 2015 a 2020', 'Santos SP, Campinas SP | 2015-2020 | linha'],
  ['População de Santos em 2015 e 2021', 'Santos SP | 2015-2021 | linha'],
  ['População de Santos de 2015 a 2021', 'Santos SP | 2015-2021 | linha'],
  ['População de Santos de 2015 até 2021', 'Santos SP | 2015-2021 | linha'],
  ['População de Santos três anos antes de 2020', 'Santos SP | 2017-2017 | numero'],
  ['População de Santos nos últimos 3 anos até 2020', 'Santos SP | 2018-2020 | linha'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual(r.ok && resumo(r.painel), esperado, pergunta);
}
// Quem registra pode ser só a fonte: falta a rede.
assert.equal(todas.interpretar('A prefeitura de Santos registra quantas escolas na cidade?').motivo, 'falta_metrica');

// A rede municipal ao lado da pública, a quantidade por extenso e o intervalo com saltos ou sem datas.
for (const pergunta of [
  'Compare as escolas municipais com as públicas em Santos', 'Compare as escolas municipais com as públicas em Santos em 2022',
  'Escolas municipais vs públicas em Santos', 'Escolas municipais em relação às públicas em Santos',
  'Compare as escolas municipais/públicas de Santos', 'Quantas escolas públicas / municipais há em Santos?',
  'Escolas da rede municipal/rede pública em Santos', 'Escolas públicas/da prefeitura de Santos',
  'Compare as escolas públicas às municipais de Santos', 'São duas as escolas municipais de Santos?',
  'Compare as escolas mantidas pela prefeitura de Santos com as públicas',
  'Compare as escolas que a prefeitura mantém em Santos com as públicas',
  'Compare as escolas públicas às da prefeitura de Santos', 'São apenas duas as escolas municipais de Santos?',
  'Compare as escolas públicas com as mantidas pela prefeitura em Santos',
  'Compare as escolas públicas às mantidas pela prefeitura em Santos',
  'Compare as escolas públicas às que a prefeitura mantém em Santos',
  'Compare as escolas municipais de Santos às públicas', 'Compare as escolas municipais em 2022 às públicas em Santos',
  'Compare as escolas que a prefeitura mantém às públicas em Santos',
  'Escolas municipais de Santos de dois em dois anos até 2025',
  'Quantas escolas da rede municipal e da rede pública tem Santos?', 'Escolas municipais e públicas de Santos',
  'Compare as escolas públicas com as municipais em Santos', 'Escolas públicas vs municipais em Santos',
  'Quantas escolas da rede pública e da rede municipal tem Santos?', 'Em relação às públicas, quantas escolas municipais tem Santos?',
  'Santos tem duas escolas municipais?', 'Santos tem apenas duas escolas municipais?', 'As escolas municipais de Santos são duas?',
  'Escolas municipais de Santos de 2019 a 2025 a cada dois anos', 'Escolas municipais de Santos de 2019 a 2025 de dois em dois anos',
  'População de Santos em dois anos', 'População de Santos a cada dois anos', 'PIB de Santos em dois anos',
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.ok, r.tipo, r.motivo], [false, 'sem_resposta', 'recorte_nao_suportado'], pergunta);
}
for (const pergunta of ['Quantas escolas municipais em quilombo existem?', 'Escolas municipais de quilombo']) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.ok, r.tipo, r.motivo], [false, 'ambigua', 'homonimo'], pergunta);
}
// Uma rede só, o município com a UF e o período claro continuam abrindo.
for (const [pergunta, metrica, esperado] of [
  ['Escolas públicas municipais de Santos em 2022', MUNICIPAIS, 'Santos SP | 2022-2022 | numero'],
  ['Escolas públicas municipais de Santos/SP em 2022', MUNICIPAIS, 'Santos SP | 2022-2022 | numero'],
  ['Quantas escolas públicas pertencem à rede municipal de Santos em 2022?', MUNICIPAIS, 'Santos SP | 2022-2022 | numero'],
  ['Tabela com o número de escolas públicas mantidas pela prefeitura de Santos', MUNICIPAIS, 'Santos SP | 2025-2025 | tabela'],
  ['Faça uma tabela com as escolas públicas na rede municipal de Santos de 2019 a 2025', MUNICIPAIS, 'Santos SP | 2019-2025 | tabela'],
  ['Escolas municipais públicas de Santos em 2022', MUNICIPAIS, 'Santos SP | 2022-2022 | numero'],
  ['Escolas da rede pública municipal de Santos em 2022', MUNICIPAIS, 'Santos SP | 2022-2022 | numero'],
  ['Compare as escolas públicas municipais de Santos e Campinas em 2022', MUNICIPAIS, 'Santos SP, Campinas SP | 2022-2022 | barras'],
  ['Quantas escolas municipais existem em Quilombo SC?', MUNICIPAIS, 'Quilombo SC | 2025-2025 | numero'],
  ['Escolas municipais de Santos nos últimos dois anos', MUNICIPAIS, 'Santos SP | 2024-2025 | linha'],
  ['População de Santos nos últimos dois anos', POPULACAO_ESTIMADA, 'Santos SP | 2025-2026 | linha'],
  ['População de Santos em dois anos, 2020 e 2021', POPULACAO_ESTIMADA, 'Santos SP | 2020-2021 | linha'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual(r.ok && [r.painel.metrica, resumo(r.painel)], [metrica, esperado], pergunta);
}

// Navegadores mais antigos não carregam um arquivo com lookbehind.
assert.doesNotMatch(fs.readFileSync(path.join(__dirname, '../web/pergunta.js'), 'utf-8'), /\(\?<[!=]/);

// "Dados" sem a métrica: a tela pergunta qual, e guarda o município e o ano.
const semMetrica = todas.interpretar('Me mostra os dados de Quatis em 2022');
assert.deepEqual([semMetrica.tipo, semMetrica.motivo], ['ambigua', 'falta_metrica']);
assert.ok(opcoesDe(semMetrica).some((painel) => painel.metrica === MUNICIPAIS));
for (const painel of opcoesDe(semMetrica)) assert.equal(resumo(painel), 'Quatis RJ | 2022-2022 | numero');
assert.equal(todas.interpretar('dados fictícios de Quatis em 2022').tipo, 'sem_resposta');

// As datas extremas dependem da série publicada para cada métrica.
for (const [pergunta, metrica, esperado] of [
  ['Do início da série até 2017, população de Natal', POPULACAO_ESTIMADA, 'Natal RN | 2013-2017 | linha'],
  ['Como foi mudando o PIB de Recife ao longo de toda a série?', 'pib', 'Recife PE | 2010-2023 | linha'],
  ['Até 2021, população de Santos e Recife nos últimos três anos', POPULACAO_ESTIMADA, 'Santos SP, Recife PE | 2019-2021 | linha'],
  ['População de Santos nos últimos três anos e de Recife nos últimos três anos', POPULACAO_ESTIMADA, 'Santos SP, Recife PE | 2024-2026 | linha'],
  ['Me vê numa tabela o PIB por pessoa de Santos abrangendo 2012 a 2016', 'pib_per_capita', 'Santos SP | 2012-2016 | tabela'],
  ['Quanto do PIB caberia a cada pessoa de Recife em 2021?', 'pib_per_capita', 'Recife PE | 2021-2021 | numero'],
  ['PIB de Recife nos três anos mais recentes até 2021', 'pib', 'Recife PE | 2019-2021 | linha'],
  ['Bovinos de Santos em 2013, no início da série', 'bovinos', 'Santos SP | 2013-2013 | numero'],
  ['Ovinos em Santos no intervalo de 2018 a 2021', 'ovinos', 'Santos SP | 2018-2021 | linha'],
  ['Em Natal nos últimos cinco anos, quantos bovinos em cada um?', 'bovinos', 'Natal RN | 2021-2025 | linha'],
  ['Por gentileza, quantas cabeças ovinas há em Santos?', 'ovinos', 'Santos SP | 2025-2025 | numero'],
  ['Tabela de ovinos em Santos começando em 2020 e parando em 2022', 'ovinos', 'Santos SP | 2020-2022 | tabela'],
  ['Entre Santos e Recife, onde há mais bovinos em 2024?', 'bovinos', 'Santos SP, Recife PE | 2024-2024 | barras'],
  ['Bovinos de Santos em comparação com os de Recife', 'bovinos', 'Santos SP, Recife PE | 2025-2025 | barras'],
  ['Até 2022, partindo do início da série, escolas municipais de Recife', MUNICIPAIS, 'Recife PE | 2019-2022 | linha'],
  ['Trace uma linha com as escolas municipais de Santos de 2021 até o final da série', MUNICIPAIS, 'Santos SP | 2021-2025 | linha'],
  ['Mudou alguma coisa no total de escolas municipais de Campinas de 2020 para 2022?', MUNICIPAIS, 'Campinas SP | 2020-2022 | linha'],
  ['Qual era o tamanho da rede municipal de Santos em número de escolas?', MUNICIPAIS, 'Santos SP | 2025-2025 | numero'],
  ['A prefeitura de Santos é responsável por quantas escolas em 2024?', MUNICIPAIS, 'Santos SP | 2024-2024 | numero'],
  ['Santos e Campinas, quantas escolas cada prefeitura mantém?', MUNICIPAIS, 'Santos SP, Campinas SP | 2025-2025 | barras'],
  ['Qual cidade tem mais escola municipal em 2021, Santos ou Recife?', MUNICIPAIS, 'Santos SP, Recife PE | 2021-2021 | barras'],
  ['Entre Santos e Natal, onde havia menos escolas municipais no ano passado?', MUNICIPAIS, 'Santos SP, Natal RN | 2025-2025 | barras'],
  ['Sou de Santos/SP. Quantas escolas municipais tem aqui?', MUNICIPAIS, 'Santos SP | 2025-2025 | numero'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual(r.ok && [r.painel.metrica, resumo(r.painel)], [metrica, esperado], pergunta);
}
assert.equal(todas.interpretar('Estabelecimentos da rede municipal com matrícula em 2021').motivo, 'falta_municipio');
assert.equal(todas.interpretar('Escolas municipais de Natal em 2021, no fim da série').motivo, 'periodo_vago');
for (const pergunta of [
  'Ordene Santos e Natal por escolas municipais', 'Quantas escolas municipais a mais tem Santos que Recife?',
  'Qual a diferença de ovinos entre Santos e Recife?', 'Entre Santos e Recife, onde havia mais PIB em 2021?',
  'A prefeitura de Santos era responsável por quantas escolas estaduais?', 'Qual o tamanho das escolas da rede municipal de Natal?',
  'Segundo a prefeitura de Santos, quantas escolas há?', 'Sou de Santos/RJ. Quantas escolas municipais tem aqui?',
  'Onde há menos escolas municipais em Recife?', 'Qual cidade tem mais escola municipal do que Recife ou Natal?',
  'Quantos bovinos de três anos mais recentes há em Santos?', 'Entre Recife e Santos, onde há mais bovinos por hectare?',
  'Bovinos de Santos em 2015, no início da série', 'PIB de Natal nos três anos mais recentes até 2020 ou até 2022',
  'Escolas municipais de Santos até 2022 e de 2024 até o fim da série', 'Escolas municipais de Natal de 2016 até o fim da série',
  'Escolas municipais de Recife em toda a série histórica ou nos três anos mais recentes',
  'PIB de Recife em toda a série ou de 2020 a 2021', 'Bovinos de Santos em 2020 ou ao longo de toda a série',
  'Escolas municipais de Santos nos três anos mais recentes e de Recife nos três anos mais recentes até 2021',
  'População de Santos nos últimos três anos e de Recife até 2021',
  'Qual era a população até 2021 em Santos e nos últimos três anos em Recife?',
  'População nos últimos três anos em Santos e até 2021 em Recife',
  'Até 2021, qual era a população de Santos? E a de Recife nos últimos três anos?',
  'Escolas municipais de Recife em toda a série histórica e nos três anos mais recentes',
  'PIB de Santos de 2020 a 2021 e toda a série',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);
assert.equal(todas.interpretar('Escolas municipais de Santos até 2022 ou do começo da série').motivo, 'periodo_vago');

// Quantidade por ano, término explícito e comparação sem classificação.
for (const [pergunta, metrica, esperado] of [
  ['Compare a população de Recife, Santos e Natal', POPULACAO_ESTIMADA, 'Recife PE, Santos SP, Natal RN | 2026-2026 | barras'],
  ['Quem tem mais escolas municipais, Recife ou Natal?', MUNICIPAIS, 'Recife PE, Natal RN | 2025-2025 | barras'],
  ['Quantas escolas municipais de Recife tinham matrícula no ano letivo de 2022?', MUNICIPAIS, 'Recife PE | 2022-2022 | numero'],
  ['Quantas escolas de Natal faziam parte da rede municipal em 2024?', MUNICIPAIS, 'Natal RN | 2024-2024 | numero'],
  ['Quantas escolas a prefeitura de Santos tinha na rede própria em 2021?', MUNICIPAIS, 'Santos SP | 2021-2021 | numero'],
  ['Tabela com o total anual de escolas municipais de Santos nos cinco anos que terminam em 2024', MUNICIPAIS, 'Santos SP | 2020-2024 | tabela'],
  ['População anual de Santos no período de quatro anos encerrado em 2021', POPULACAO_ESTIMADA, 'Santos SP | 2018-2021 | linha'],
  ['Trace as linhas da população de Santos e Campinas em um mesmo gráfico de 2016 a 2019', POPULACAO_ESTIMADA, 'Santos SP, Campinas SP | 2016-2019 | linha'],
  ['O PIB por pessoa de Recife ficou em quanto em 2019?', 'pib_per_capita', 'Recife PE | 2019-2019 | numero'],
  ['Liste numa tabela o PIB de Natal no triênio de 2018 a 2020', 'pib', 'Natal RN | 2018-2020 | tabela'],
  ['PIB de Recife nos três anos até 2020, contando o próprio 2020', 'pib', 'Recife PE | 2018-2020 | linha'],
  ['Bovinos de Santos nos quatro anos até 2021, incluindo esse ano', 'bovinos', 'Santos SP | 2018-2021 | linha'],
  ['Quantos ovinos havia em Santos em cada um dos três anos até 2019, inclusive?', 'ovinos', 'Santos SP | 2017-2019 | linha'],
  ['Compare o tamanho dos rebanhos bovinos de Natal e Santos em 2020', 'bovinos', 'Natal RN, Santos SP | 2020-2020 | barras'],
  ['Quero os totais anuais de ovinos de Santos no biênio de 2020 até 2021', 'ovinos', 'Santos SP | 2020-2021 | linha'],
  ['Quantos bovinos havia em Recife desde 2018, uma barra por ano?', 'bovinos', 'Recife PE | 2018-2025 | barras'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual(r.ok && [r.painel.metrica, resumo(r.painel)], [metrica, esperado], pergunta);
}

// Quantificar a diferença ou ordenar os municípios exige mais do que comparar os valores.
for (const pergunta of [
  'Quantos moradores a população de Recife ganhou de 2018 até 2022?',
  'Em quantos reais o PIB de Natal subiu de 2019 a 2021?',
  'Em quantas escolas municipais aumentou a rede municipal de Santos de 2019 a 2023?',
  'Quantas cabeças de bovinos Recife perdeu de 2018 a 2020?',
  'Entre Recife, Natal e Santos, quem tinha mais habitantes?',
  'Qual dos municípios tem mais bovinos, Campinas, Santos ou Recife?',
  'Qual tinha menos escolas da prefeitura em 2021, Recife, Natal ou Santos?',
  'Qual a cidade mais populosa entre Santos, Natal e Recife?',
  'Quem teve menor PIB, Recife ou Natal?',
  'Qual foi o aumento no número de habitantes de Santos de 2015 a 2020?',
]) assert.equal(todas.interpretar(pergunta).motivo, 'recorte_nao_suportado', pergunta);

// Períodos contraditórios ou incompletos, outras métricas e filtros indisponíveis.
for (const pergunta of [
  'PIB de Santos no triênio de 2016 a 2020',
  'População de Recife nos três anos até 2019 contando 2018',
  'Ovinos de dois anos até 2022 em Santos',
  'Ovinos de Santos no período de três anos encerrado em',
  'Escolas municipais de Santos nos últimos quatro anos até',
  'PIB de Recife entre 2015 e',
  'PIB de Natal de 2020 a',
  'População anual de Santos de 2013 até',
  'Quantas escolas municipais de Santos tinham matrícula em tempo integral?',
  'Quantas escolas municipais de Santos não tinham matrícula em 2022?',
  'Quantas escolas municipais de Santos tinham matrícula de alunos de Recife?',
  'Quantas escolas municipais de Natal tinham matrículas entre 10 e 30?',
  'Quantas escolas da prefeitura de Recife tinham alunos matriculados em bairros rurais?',
  'Quantas escolas tinham matrícula na rede estadual em Santos?',
  'Qual o total anual de bovinos de corte de Natal?',
  'Como ficou o tamanho dos bovinos de Santos e Natal?',
  'Liste numa tabela o PIB corrigido de Santos no triênio de 2015 a 2017',
  'Quero o total anual de escolas municipais de Santos e Campinas juntas',
  'Qual o total anual de escolas municipais de Santos e Recife no total?',
  'Quantas escolas municipais de Santos tinham alunos matriculados em Campinas?',
  'Quantas escolas municipais tiveram matrícula só em 2021 em Recife?',
  'Quantas escolas municipais de Recife tinham matrícula em 2020 e 2023?',
  'Quantas escolas municipais tiveram matrícula em 2022 e não em 2023 em Recife?',
  'Quantos habitantes aumentou a população entre 2020 e 2022 em Natal?',
  'Qual o aumento em habitantes da população de Natal de 2018 a 2021?',
  'PIB anual de Recife nos últimos três anos até 2020 contando 2020 e 2021',
  'Liste numa tabela o total de rebanhos de ovinos em Santos e Campinas',
  'População de Campinas nos últimos três anos até 2023 ou 2024',
  'Quais municípios tinham mais escolas municipais que Santos e Recife?',
  'Quantas escolas de Santos tinham matrícula na rede municipal de Recife?',
  'População em um mesmo gráfico de Santos e Campinas de 2020 a 2022, por bairro',
  'Uma barra por ano com bovinos de Recife e Natal somados desde 2018',
  'Quantas escolas municipais tiveram matrículas em 2022 de alunos com deficiência em Recife?',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);

// Se a rede, a métrica ou o município ficarem em aberto, peça esclarecimento.
for (const [pergunta, motivo] of [
  ['Quantas escolas tinham matrícula em Campinas em 2022?', 'falta_metrica'],
  ['Quais dados vocês têm de Santos em 2020?', 'falta_metrica'],
  ['Quantos bovinos havia por aqui nos dois últimos anos?', 'falta_municipio'],
  ['Na mesma tabela, mostre o PIB e a população de Santos em 2021', 'varias_metricas'],
  ['Qual o número de escolas municipais e de bovinos em Recife em 2021?', 'varias_metricas'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.tipo, r.motivo], ['ambigua', motivo], pergunta);
}

// A finalidade e o formato não mudam a métrica, a unidade nem a rede.
for (const [pergunta, metrica, esperado] of [
  ['Para uma apresentação, quero a população de Recife nos quatro anos de 2017 a 2020', POPULACAO_ESTIMADA, 'Recife PE | 2017-2020 | linha'],
  ['Estou pesquisando Santos. Quais foram as estimativas anuais de habitantes de 2014 a 2016?', POPULACAO_ESTIMADA, 'Santos SP | 2014-2016 | linha'],
  ['Em tabela, os três últimos valores anuais do PIB por pessoa de Natal', 'pib_per_capita', 'Natal RN | 2021-2023 | tabela'],
  ['Quero comparar os PIBs de Santos e Recife no biênio 2019 e 2020', 'pib', 'Santos SP, Recife PE | 2019-2020 | linha'],
  ['PIB de Natal e Recife por morador', 'pib_per_capita', 'Natal RN, Recife PE | 2023-2023 | barras'],
  ['Pra um trabalho de geografia, faça barras anuais do efetivo de bovinos em Recife nos três anos que vão até 2021', 'bovinos', 'Recife PE | 2019-2021 | barras'],
  ['Qual o último registro de ovinos em Natal?', 'ovinos', 'Natal RN | 2025-2025 | numero'],
  ['Como está Recife em relação a Natal em número de bovinos?', 'bovinos', 'Recife PE, Natal RN | 2025-2025 | barras'],
  ['Queria uma tabelinha dos ovinos de Santos nos três anos que terminam em 2020, contando o próprio ano de 2020', 'ovinos', 'Santos SP | 2018-2020 | tabela'],
  ['Preciso confirmar por quantas escolas a prefeitura de Natal respondia em 2023', MUNICIPAIS, 'Natal RN | 2023-2023 | numero'],
  ['Liste em tabela quantas escolas da prefeitura havia em Recife em 2020, 2021 e 2022', MUNICIPAIS, 'Recife PE | 2020-2022 | tabela'],
  ['Tabela com uma linha por cidade e o número de escolas municipais de Natal e Santos em 2024', MUNICIPAIS, 'Natal RN, Santos SP | 2024-2024 | tabela'],
  ['Quantos estabelecimentos de ensino de dependência municipal tinham matrícula em Natal em 2022?', MUNICIPAIS, 'Natal RN | 2022-2022 | numero'],
  ['Com quantas escolas a prefeitura de Natal contava em 2022?', MUNICIPAIS, 'Natal RN | 2022-2022 | numero'],
  ['Quantas escolas estavam sob a gestão da prefeitura de Recife em 2024?', MUNICIPAIS, 'Recife PE | 2024-2024 | numero'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual(r.ok && [r.painel.metrica, resumo(r.painel)], [metrica, esperado], pergunta);
}

for (const pergunta of [
  'Quero tanto o PIB de Natal quanto o valor por morador',
  'Quanto foi o produto interno bruto de Recife em 2018 tanto no total como por habitante?',
  'Para Santos, o valor do PIB, o valor por pessoa',
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.tipo, r.motivo], ['ambigua', 'varias_metricas'], pergunta);
  assert.deepEqual(opcoesDe(r).map((p) => p.metrica).sort(), ['pib', 'pib_per_capita'], pergunta);
}

for (const [pergunta, motivo] of [
  ['Pode juntar o PIB e o número de escolas municipais de Natal em 2021?', 'varias_metricas'],
  ['Quantas escolas públicas atendiam alunos em Natal?', 'falta_metrica'],
  ['Qual o último registro de bovinos em Água Branca?', 'homonimo'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.tipo, r.motivo], ['ambigua', motivo], pergunta);
}

for (const pergunta of [
  'Para um trabalho de geografia, compare o PIB de Santos e Natal em dólares',
  'Quem teve o maior dos PIBs de Santos e Natal?',
  'Para um seminário, qual a diferença entre os PIBs de Recife e Natal?',
  'Ovinos em Natal nos três anos que terminam em 2020, contando o próprio ano de 2021',
  'Bovinos de Natal nos dois anos de 2017 a 2020',
  'Quero os três totais anuais de ovinos de Natal em 2021',
  'Preciso confirmar o número de ovinas de Natal no último levantamento',
  'Como está Recife em relação a Natal em número de bovinos por hectare?',
  'Qual o estoque de bovinos de Santos em dezembro de 2020?',
  'Preciso confirmar o número de escolas da prefeitura de Santos com biblioteca',
  'Quantos estabelecimentos de ensino de dependência municipal não tinham matrícula em Natal?',
  'Quantas escolas municipais tiveram matrícula em 2021, 2022 e 2023 em Santos?',
  'PIB de Recife e Santos em 2018 e 2021, respectivamente',
  'População de Recife, Santos e Bauru em 2019, 2020 e 2021, respectivamente',
  'Quantas escolas municipais de Santos tiveram matrícula tanto em 2020 quanto em 2023?',
  'Quantas escolas municipais de Santos tinham alunos matriculados em todos os anos?',
  'Quantas escolas municipais de Santos tiveram matrícula nos últimos três anos?',
  'Quantas escolas municipais de Santos com matrícula em todos os anos?',
  'Quantas escolas municipais de Santos com matrícula tanto em 2020 quanto em 2023?',
  'Quantas escolas municipais de Santos com matrícula tanto em 2020 quanto no ano passado?',
  'Quantas escolas municipais havia em Santos em 2020, 2022 e 2023?',
  'Liste em tabela as escolas municipais de Recife',
  'Pra um trabalho sobre Recife, quantas escolas públicas e municipais havia em 2021?',
  'Com quantas escolas estaduais a prefeitura de Recife contava em 2023?',
  'Quantas escolas da prefeitura de Natal em 2020 sob gestão experimental?',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);

// A quantidade de barras pertence ao gráfico. A preposição de lugar ou a UF preserva o topônimo.
for (const [pergunta, metrica, esperado] of [
  ['Faça um gráfico de duas barras, uma para cada ano, com os bovinos de Santos em 2020 e 2021', 'bovinos', 'Santos SP | 2020-2021 | barras'],
  ['Faça duas barras, uma para cada ano, com os bovinos de Santos em 2020 e 2021', 'bovinos', 'Santos SP | 2020-2021 | barras'],
  ['Gráfico de Duas Barras, Recife e Natal, população em 2021', POPULACAO_ESTIMADA, 'Duas Barras RJ, Recife PE, Natal RN | 2021-2021 | barras'],
  ['Faça duas barras com a população de Recife em 2020 e 2021', POPULACAO_ESTIMADA, 'Recife PE | 2020-2021 | barras'],
  ['Faça um gráfico de duas barras com os habitantes de Natal em 2018 e 2019', POPULACAO_ESTIMADA, 'Natal RN | 2018-2019 | barras'],
  ['Mostre em três barras o PIB de Natal de 2018 a 2020', 'pib', 'Natal RN | 2018-2020 | barras'],
  ['População de Duas Barras em 2021', POPULACAO_ESTIMADA, 'Duas Barras RJ | 2021-2021 | numero'],
  ['PIB em Duas Barras/RJ e Três Barras/SC em 2020', 'pib', 'Duas Barras RJ, Três Barras SC | 2020-2020 | barras'],
  ['Trace duas linhas com as respectivas populações de Recife e Natal de 2016 a 2018', POPULACAO_ESTIMADA, 'Recife PE, Natal RN | 2016-2018 | linha'],
  ['Para uma reportagem sobre Recife, quero em tabela o valor por morador do PIB no triênio que terminou em 2019', 'pib_per_capita', 'Recife PE | 2017-2019 | tabela'],
  ['Quais as estimativas disponíveis de habitantes de Natal entre 2015 e 2017?', POPULACAO_ESTIMADA, 'Natal RN | 2015-2017 | linha'],
  ['No fechamento de 2021, quantos ovinos havia em Bauru ao todo?', 'ovinos', 'Bauru SP | 2021-2021 | numero'],
  ['Santos e Recife tinham quantos bovinos cada uma?', 'bovinos', 'Santos SP, Recife PE | 2025-2025 | barras'],
  ['Quais os registros anuais de ovinos de Recife nos quatro anos que terminaram em 2021?', 'ovinos', 'Recife PE | 2018-2021 | linha'],
  ['Em Bauru, qual o total de bovinos registrado em 31 de dezembro de 2019?', 'bovinos', 'Bauru SP | 2019-2019 | numero'],
  ['Quero uma curva da evolução dos ovinos em Bauru de 2018 até o último levantamento', 'ovinos', 'Bauru SP | 2018-2025 | linha'],
  ['De 2020 a 2022, quantas escolas da prefeitura de Recife tiveram alunos matriculados em cada ano?', MUNICIPAIS, 'Recife PE | 2020-2022 | linha'],
  ['Em Natal, a prefeitura respondia por quantas escolas em 2022?', MUNICIPAIS, 'Natal RN | 2022-2022 | numero'],
  ['Quantas escolas municipais de Natal registraram pelo menos uma matrícula em 2022?', MUNICIPAIS, 'Natal RN | 2022-2022 | numero'],
  ['Compare as redes municipais de Santos e Recife em número de escolas no biênio encerrado em 2022', MUNICIPAIS, 'Santos SP, Recife PE | 2021-2022 | linha'],
  ['Uma tabela com uma coluna de escolas municipais para cada cidade, Bauru e Santos, de 2022 a 2024', MUNICIPAIS, 'Bauru SP, Santos SP | 2022-2024 | tabela'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual(r.ok && [r.painel.metrica, resumo(r.painel)], [metrica, esperado], pergunta);
}

for (const [pergunta, motivo] of [
  ['Quais os dados de educação de Bauru em 2021?', 'falta_metrica'],
  ['Quero os números de habitantes e da educação municipal de Natal', 'varias_metricas'],
  ['Como faço para ver quantas escolas a prefeitura daqui tinha em 2022?', 'falta_municipio'],
  ['Ano a ano, quantas escolas de Recife tinham alunos matriculados?', 'falta_metrica'],
  ['Quais foram o PIB e o PIB por pessoa de Natal em 2018?', 'varias_metricas'],
  ['Liste os totais de bovinos e de ovinos de Bauru, um de cada espécie', 'varias_metricas'],
  ['Faça três barras com os habitantes de Santos em 2019 e 2020', 'grafico'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.tipo, r.motivo], ['ambigua', motivo], pergunta);
}

// O formato e a finalidade não autorizam ignorar unidades, recortes ou períodos.
for (const pergunta of [
  'Mostre em duas barras o PIB de Natal em dólares de 2018 a 2019',
  'Faça duas barras com o valor por pessoa do PIB de Recife corrigido pela inflação em 2018 e 2019',
  'Qual município teve o maior PIB no triênio encerrado em 2022, Santos ou Recife?',
  'Para uma reportagem, liste os nomes das escolas municipais de Recife em tabela',
  'Para uma matéria sobre Natal, qual o número de escolas municipais e estaduais em 2022?',
  'Ano a ano quantas escolas municipais de Recife tinham alunos matriculados no ensino médio?',
  'Quantas escolas da prefeitura de Natal registraram pelo menos duas matrículas em 2020?',
  'Quantas escolas municipais de Bauru tiveram matrícula em todos os anos do triênio encerrado em 2022?',
  'Compare as redes municipais de Recife e Natal em número de escolas rurais em 2020',
  'Qual é a diferença no número de escolas municipais de Bauru e Recife em 2021?',
  'Quais os registros anuais de ovinas de Bauru no triênio encerrado em 2020?',
  'Quantos bovinos registrados havia em Natal ao todo?',
  'Quero uma curva de ovinos por hectare de Bauru até o último levantamento',
  'Quantos bovinos de dois anos havia em Santos no triênio encerrado em 2021?',
  'Bovinos de Santos no fechamento de 2021 e ovinos de Recife em 2022',
  'Quais os totais anuais de bovinos de Natal nos quatro anos que terminaram em',
  'Qual foi o total de ovinos de Natal no triênio encerrado em 2021 ou em 2022?',
  'Mostre o total de bovinos de Natal e Recife juntos em 2021',
  'Quais as estimativas disponíveis de população rural de Recife no biênio encerrado em 2019?',
  'Para uma reportagem sobre Recife, qual o PIB de Natal em 2021?',
  'Qual o número de bovinos do rebanho registrado em Recife?',
  'Qual o número de bovinos do plantel registrado em Recife?',
  'Quantas escolas municipais de Recife tiveram pelo menos uma matrícula na série inteira?',
  'PIB de Natal no biênio encerrado em 2020 e na série inteira',
  'Trace duas linhas com as populações de BH e Belo Horizonte de 2016 a 2018',
  'Tabela com duas linhas com os bovinos de Natal e Recife de 2020 a 2022',
  'Tabela com duas linhas com o PIB de Natal de 2018 a 2020',
  'Tabela com duas colunas de população de Natal de 2018 a 2020',
  'Trace duas linhas e uma tabela com o PIB de Natal de 2018 a 2020',
  'Quantas escolas municipais de Recife com pelo menos uma matrícula por ano em todos os anos de 2020 a 2022?',
  'Faça uma tabela e um gráfico de duas linhas com o PIB de Natal de 2018 a 2020',
  'Em tabela, mostre a população de Bauru e de Duas Barras/SP em 2020',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);

// A UF pode qualificar o município. Ligada por "e", pede outro território.
for (const pergunta of [
  'População de Cascavel e do Ceará em 2020',
  'População de Rio Branco e também do Acre em 2020',
  'População de Rio Branco & do Acre em 2020',
  'População do Ceará e de Cascavel em 2020',
]) {
  for (const busca of [motor, todas]) assert.equal(busca.interpretar(pergunta).motivo, 'recorte_nao_suportado', pergunta);
}

for (const [pergunta, metrica, esperado] of [
  ['População de Cascavel no Ceará em 2020', POPULACAO_ESTIMADA, 'Cascavel CE | 2020-2020 | numero'],
  ['População de Rio Branco/AC em 2020', POPULACAO_ESTIMADA, 'Rio Branco AC | 2020-2020 | numero'],
  ['Bota lado a lado a população municipal de Recife e Natal em 2021', POPULACAO_ESTIMADA, 'Recife PE, Natal RN | 2021-2021 | barras'],
  ['Quero os quatro anos de PIB de Natal que terminam em 2020', 'pib', 'Natal RN | 2017-2020 | linha'],
  ['PIB de Recife dividido pelo número de habitantes em 2022', 'pib_per_capita', 'Recife PE | 2022-2022 | numero'],
  ['Bovinos em Natal, posição de 31 de dezembro de 2018', 'bovinos', 'Natal RN | 2018-2018 | numero'],
  ['Qual o efetivo ovino registrado em Recife em 31/12/2020?', 'ovinos', 'Recife PE | 2020-2020 | numero'],
  ['Trace duas linhas, uma pra Natal e outra pra Santos, com os totais anuais de ovinos desde 2018', 'ovinos', 'Natal RN, Santos SP | 2018-2025 | linha'],
  ['Qual o efetivo bovino de Natal em cada um dos quatro anos de 2018 a 2021?', 'bovinos', 'Natal RN | 2018-2021 | linha'],
  ['A prefeitura de Recife manteve quantas escolas em 2021?', MUNICIPAIS, 'Recife PE | 2021-2021 | numero'],
  ['Contagem anual de escolas municipais em Natal no biênio 2020–2021', MUNICIPAIS, 'Natal RN | 2020-2021 | linha'],
  ['Quantas escolas faziam parte da rede municipal de Natal em 2021?', MUNICIPAIS, 'Natal RN | 2021-2021 | numero'],
  ['Série completa de escolas municipais com matrícula em Recife', MUNICIPAIS, 'Recife PE | 2019-2025 | linha'],
  ['Quantas escolas municipais de Natal tinham pelo menos um aluno matriculado em 2023?', MUNICIPAIS, 'Natal RN | 2023-2023 | numero'],
  ['Série de três anos encerrada em 2022 de escolas municipais em Santos', MUNICIPAIS, 'Santos SP | 2020-2022 | linha'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual(r.ok && [r.painel.metrica, resumo(r.painel)], [metrica, esperado], pergunta);
}

for (const [pergunta, motivo] of [
  ['Como se comparam as economias de Santos e Recife?', 'falta_metrica'],
  ['Qual o número de escolas que a nossa prefeitura manteve em 2022?', 'falta_municipio'],
  ['Pode puxar a série de ovinos daqui?', 'falta_municipio'],
  ['Quantas escolas fazem parte da rede municipal de Cascavel?', 'homonimo'],
  ['Totais de bovinos e de ovinos de Natal em 2020, cada espécie numa coluna', 'varias_metricas'],
  ['Preciso da estimativa de população de 2020 para um trabalho da escola', 'falta_municipio'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.tipo, r.motivo], ['ambigua', motivo], pergunta);
}

for (const pergunta of [
  'PIB de Rio Branco dividido pelo número de habitantes do Acre em 2021',
  'Natal tem na faixa de 2019 a 2021 habitantes?',
  'Há em Santos na faixa de 2019 a 2021 escolas municipais?',
  'A prefeitura manteve em Santos 2021 escolas municipais?',
  'Bovinos de Natal para 2019 e para 2023',
  'Escolas municipais de Natal na última atualização de 2020',
  'PIB de Natal na última atualização em 2021',
  'Quantas escolas municipais com matrícula em Recife durante toda a série?',
  'População de Natal na faixa de 2019 a 2021 habitantes',
  'Santos teve na faixa de 2019 a 2021 escolas municipais?',
  'Manteve a prefeitura de Santos 2021 escolas municipais?',
  'Escolas municipais de Natal no último ano com dados de 2021',
  'Série completa de escolas municipais com matrícula na série inteira em Santos?',
  'Bovinos de Natal para 2019, para 2023',
  'Existem 2021 habitantes em Santos?',
  'Há entre 2019 e 2021 escolas municipais em Santos?',
  'A prefeitura de Santos manteve entre 2019 e 2021 escolas municipais?',
  'Escolas municipais de Natal na última atualização do ano de 2021',
  'Escolas municipais de Natal em 2021, na última atualização',
  'População de Santos em 2018, 2020 e 2021',
  'População de Santos de 2018 a 2019 e de 2024 a 2025',
  'População de Recife de 2018 a 2019 e 2024',
  'PIB de Natal em 2021, dois anos antes de 2022',
  'PIB por habitante de Natal em 2021 (há seis anos)',
  'Escolas municipais de Natal no ano passado (2020)',
  'População de Recife em 2020 (ano passado)',
  'População de Recife de 2019 até 2021, apenas em 2020',
  'Há em Bauru 2021 habitantes?',
  'Existiam em Santos/SP entre 2019 e 2020 escolas municipais?',
  'População de um a dois anos em Santos em 2021',
  'Bota lado a lado a população rural de Recife e Natal em 2021',
  'PIB de Natal dividido pelo número de habitantes de Recife',
  'Qual o efetivo bovino registrado em Natal em 30 de dezembro de 2021?',
  'Quantos bovinos registrados em Santos em 2021?',
  'Qual o efetivo de bovinos de três anos de Natal no levantamento de 2021?',
  'Qual o efetivo bovino de Natal em cada um dos quatro anos de 2018 a 2020?',
  'Bovinos de Natal no biênio 2019–2022',
  'Contagem anual de escolas municipais rurais de Natal',
  'Escolas municipais de Santos com matrícula na série inteira',
  'Quantas escolas municipais de Natal tinham pelo menos dois alunos matriculados em 2023?',
  'Quantas escolas faziam parte da rede estadual de Natal em 2021?',
  'Quantas escolas municipais de Recife tinham alunos matriculados em todos os anos da série completa?',
  'Qual o efetivo bovino experimental de Recife no levantamento municipal de 2020?',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);

// Voz, finalidade e referência ao dado preservam o objeto, o ano e a rede.
for (const [pergunta, metrica, esperado] of [
  ['Quantos moradores foram estimados para Santos em 2017?', POPULACAO_ESTIMADA, 'Santos SP | 2017-2017 | numero'],
  ['Tenho interesse na estimativa de população da cidade paranaense de Cascavel em 2021', POPULACAO_ESTIMADA, 'Cascavel PR | 2021-2021 | numero'],
  ['Qual a população de Cascavel, a cearense, em 2018?', POPULACAO_ESTIMADA, 'Cascavel CE | 2018-2018 | numero'],
  ['Habitantes de Cidade Gaúcha/PR', POPULACAO_ESTIMADA, 'Cidade Gaúcha PR | 2026-2026 | numero'],
  ['Qual a população de Duas Barras/RJ, usando os dados mais recentes?', POPULACAO_ESTIMADA, 'Duas Barras RJ | 2026-2026 | numero'],
  ['Tem como traçar uma linha com a população de Recife do primeiro ao último ano da série?', POPULACAO_ESTIMADA, 'Recife PE | 2013-2026 | linha'],
  ['Qual o valor do PIB por pessoa de Bauru apurado em 2021?', 'pib_per_capita', 'Bauru SP | 2021-2021 | numero'],
  ['Quais valores de PIB foram divulgados para Natal desde 2021?', 'pib', 'Natal RN | 2021-2023 | linha'],
  ['PIB de Santos e Recife, os últimos valores divulgados', 'pib', 'Santos SP, Recife PE | 2023-2023 | barras'],
  ['Olhando o período de três anos encerrado em 2020, como evoluiu o PIB de Natal?', 'pib', 'Natal RN | 2018-2020 | linha'],
  ['Dados de ovinos em Natal relativos ao ano de 2017', 'ovinos', 'Natal RN | 2017-2017 | numero'],
  ['Quantos animais integravam o plantel ovino de Santos em 2021?', 'ovinos', 'Santos SP | 2021-2021 | numero'],
  ['Santos ganhava de Recife em ovinos em 2019?', 'ovinos', 'Santos SP, Recife PE | 2019-2019 | barras'],
  ['Quantos ovinos havia em Recife a cada fim de ano de 2016 até 2018?', 'ovinos', 'Recife PE | 2016-2018 | linha'],
  ['Para montar um gráfico na faculdade, mostre em tabela os bovinos de Natal em 2018', 'bovinos', 'Natal RN | 2018-2018 | tabela'],
  ['Dados de escolas da prefeitura em Natal referentes a 2022', MUNICIPAIS, 'Natal RN | 2022-2022 | numero'],
  ['Quantos estabelecimentos de ensino integravam a rede municipal de Recife em 2020?', MUNICIPAIS, 'Recife PE | 2020-2020 | numero'],
  ['Pode exibir em duas barras o número de escolas da prefeitura de Natal em 2022 e 2023?', MUNICIPAIS, 'Natal RN | 2022-2023 | barras'],
  ['Quantas escolas municipais de Recife tinham alunos matriculados na última contagem?', MUNICIPAIS, 'Recife PE | 2025-2025 | numero'],
  ['Como evoluíram as redes das prefeituras de Bauru e Santos em número de escolas?', MUNICIPAIS, 'Bauru SP, Santos SP | 2019-2025 | linha'],
  ['Escolas municipais com matrícula, série completa de Natal', MUNICIPAIS, 'Natal RN | 2019-2025 | linha'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual(r.ok && [r.painel.metrica, resumo(r.painel)], [metrica, esperado], pergunta);
  conferirLink(r.painel, seis);
}

// A mesma janela em todas as métricas. A data de encerramento é inclusiva.
for (const objeto of ['População', 'PIB', 'PIB por morador', 'Bovinos', 'Ovinos', 'Escolas municipais']) {
  const base = `${objeto} de Natal`;
  const referencia = todas.interpretar(`${base} de 2019 a 2021`);
  assert.ok(referencia.ok, base);
  for (const periodo of ['para o triênio que termina em 2021', 'para três anos seguidos, sendo 2021 o último',
    'nos três anos consecutivos até 2021', 'para três anos, com 2021 como último ano', 'nos três anos terminados em 2021']) {
    const pergunta = `${base} ${periodo}`;
    assert.deepEqual(todas.interpretar(pergunta), referencia, pergunta);
  }
}

for (const [pergunta, motivo] of [
  ['Dados da rede municipal de Recife em 2021', 'falta_metrica'],
  ['Dados de escolas de Natal segundo a prefeitura em 2020', 'falta_metrica'],
  ['Economicamente, quem está na frente, Recife ou Natal?', 'falta_metrica'],
  ['Mostre o PIB junto com a população de Natal em 2017', 'varias_metricas'],
  ['Preciso preencher uma linha de 2020 com o total de escolas municipais', 'falta_municipio'],
  ['Qual o último total divulgado de ovinos?', 'falta_municipio'],
  ['Na última contagem, quantos ovinos havia em Natal em 2020?', 'periodo_vago'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.tipo, r.motivo], ['ambigua', motivo], pergunta);
}

for (const pergunta of [
  'População da cidade paranaense de Cascavel/CE',
  'Qual o PIB do município gaúcho de Recife?',
  'Qual a população do interior paulista?',
  'O número de escolas municipais estava em 2021 em Recife?',
  'Santos ganha de Natal em PIB por pessoa?',
  'Em quantos habitantes Santos ganha de Natal em população?',
  'Dados de escolas municipais particulares de Natal referentes a 2022',
  'Dados de escolas municipais de Recife referentes ao ano de 2018',
  'Dados de escolas municipais de Recife referentes à zona rural',
  'Dados de ovinos de Natal relativos a 2017 por propriedade',
  'População de Recife para três anos consecutivos, sendo 2024 o último',
  'População de Santos nos últimos três anos seguidos até 2023',
  'Escolas municipais de Natal para o triênio encerrado em 2020',
  'Quantos bovinos de três anos, com 2021 como último ano, em Recife?',
  'PIB de Natal de 2020 a 2018',
  'PIB de Recife para três anos seguidos, sendo 2019 o último, até 2020',
  'Quantos animais de corte integravam o rebanho bovino de Natal em 2019?',
  'Quais escolas integravam a rede municipal de Recife em 2020?',
  'Quantas escolas integravam a rede estadual de Natal em 2020?',
  'Escolas da prefeitura de Recife com matrícula na série inteira',
  'Escolas municipais de Natal com matrícula, série completa por bairro',
  'Pode exibir em duas barras o número de escolas da prefeitura de Natal em 2023?',
  'Para incluir no relatório municipal experimental, quantas escolas municipais havia em Bauru?',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);

// A unidade da pergunta e o objeto do verbo determinam a métrica.
for (const [pergunta, metrica, esperado] of [
  ['Tem aí os dados de número de habitantes em Canoas (RS) referentes a 2019?', POPULACAO_ESTIMADA, 'Canoas RS | 2019-2019 | numero'],
  ['Quantos moradores se estima que vivam em Natal?', POPULACAO_ESTIMADA, 'Natal RN | 2026-2026 | numero'],
  ['Como Bauru se compara a Natal em número de habitantes?', POPULACAO_ESTIMADA, 'Bauru SP, Natal RN | 2026-2026 | barras'],
  ['Me arrume em tabela a evolução demográfica de Santos em número de moradores', POPULACAO_ESTIMADA, 'Santos SP | 2013-2026 | tabela'],
  ['Anote em tabela todos os valores anuais disponíveis do PIB por morador de Recife', 'pib_per_capita', 'Recife PE | 2010-2023 | tabela'],
  ['Qual a produção econômica de Natal medida pelo PIB em 2021?', 'pib', 'Natal RN | 2021-2021 | numero'],
  ['Uma tabela com a trajetória completa do PIB de Santos me ajudaria', 'pib', 'Santos SP | 2010-2023 | tabela'],
  ['O efetivo bovino de Bauru ao encerrar 2022, nos últimos três anos', 'bovinos', 'Bauru SP | 2020-2022 | linha'],
  ['Quantos ovinos constavam no levantamento de 2021 em Natal?', 'ovinos', 'Natal RN | 2021-2021 | numero'],
  ['Organiza por ano em uma tabela os bovinos de Recife desde o primeiro registro disponível', 'bovinos', 'Recife PE | 2013-2025 | tabela'],
  ['Histórico de bovinos em Natal com uma barra por ano', 'bovinos', 'Natal RN | 2013-2025 | barras'],
  ['Num só gráfico, a evolução dos rebanhos bovinos de Natal e Santos', 'bovinos', 'Natal RN, Santos SP | 2013-2025 | linha'],
  ['Com quantas cabeças de gado bovino Bauru fechou 2020?', 'bovinos', 'Bauru SP | 2020-2020 | numero'],
  ['Quanto soma o efetivo ovino de Santos?', 'ovinos', 'Santos SP | 2025-2025 | numero'],
  ['Que tamanho tinha a criação de bovinos em Recife em cabeças no final de 2022?', 'bovinos', 'Recife PE | 2022-2022 | numero'],
  ['A prefeitura de Santos administrou quantas escolas em 2020?', MUNICIPAIS, 'Santos SP | 2020-2020 | numero'],
  ['Quantas escolas a prefeitura de Recife geria em 2021?', MUNICIPAIS, 'Recife PE | 2021-2021 | numero'],
  ['Em quantas escolas da prefeitura de Natal havia pelo menos um estudante matriculado em 2021?', MUNICIPAIS, 'Natal RN | 2021-2021 | numero'],
  ['Quantas escolas de Natal com matrícula em 2021, considerando só a rede municipal?', MUNICIPAIS, 'Natal RN | 2021-2021 | numero'],
  ['Tabela do total de escolas municipais, uma linha para Recife e outra para Natal', MUNICIPAIS, 'Recife PE, Natal RN | 2025-2025 | tabela'],
  ['Totais de escolas municipais em Natal em 2021 e 2022 separados por ano', MUNICIPAIS, 'Natal RN | 2021-2022 | linha'],
  ['Ano a ano, quantas escolas municipais de Santos tinham alunos matriculados?', MUNICIPAIS, 'Santos SP | 2019-2025 | linha'],
  ['Quantas escolas municipais de Recife com pelo menos um aluno matriculado em cada ano?', MUNICIPAIS, 'Recife PE | 2019-2025 | linha'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual(r.ok && [r.painel.metrica, resumo(r.painel)], [metrica, esperado], pergunta);
  conferirLink(r.painel, seis);
}

for (const [pergunta, motivo] of [
  ['PIB por morador de Santos junto com o número de habitantes em 2020', 'varias_metricas'],
  ['Quero comparar dois municípios pelo número de escolas municipais no ano passado', 'falta_municipio'],
  ['Com quantas cabeças de gado Natal fechou 2022?', 'falta_metrica'],
  ['Quais dados de educação vocês têm de Natal em 2023?', 'falta_metrica'],
  ['Quero dados sobre a economia de Recife', 'falta_metrica'],
  ['Mostre a trajetória completa do PIB de Natal de 2019 até 2022', 'periodo_vago'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual([r.tipo, r.motivo], ['ambigua', motivo], pergunta);
}

// A série conta as escolas com matrícula em cada ano, sem identificar quais se repetem.
for (const filtro of [
  'com pelo menos uma aluna matriculada em 2021', 'com alunas matriculadas em 2021',
  'com uma estudante matriculada em 2021', 'com pelo menos um aluno matriculado em todos os anos de 2019 a 2023',
  'com matrícula em cada um dos anos de 2019 a 2023', 'com matrícula durante todo o período de 2019 a 2023',
  'com alunos em ambos os anos de 2020 e 2021', 'funcionam hoje', 'funcionam atualmente', 'em funcionamento agora',
]) {
  const pergunta = `Quantas escolas municipais de Natal ${filtro}?`;
  assert.equal(todas.interpretar(pergunta).motivo, 'recorte_nao_suportado', pergunta);
}
for (const pergunta of [
  'Quais escolas a prefeitura de Santos administrava em 2021?',
  'A prefeitura de Recife administrava quantas escolas estaduais em 2020?',
  'Quantos alunos a prefeitura de Natal administrava nas escolas municipais?',
  'Em quantas escolas da prefeitura de Recife havia pelo menos dois alunos matriculados em 2021?',
  'Quantas escolas com matrícula em 2021 em Bauru, considerando todas as redes?',
  'Totais de escolas municipais de Natal em 2019 e 2023 separados por ano',
  'Dados de número de habitantes rurais de Canoas em 2019',
  'Organiza por ano a diferença de bovinos entre Santos e Recife',
  'Quanto soma o rebanho bovino de Natal e Santos?',
  'Quanto soma o efetivo ovino de Natal nos últimos três anos?',
  'Num só gráfico, quantos rebanhos bovinos tinham Natal e Recife?',
  'Bovinos registrados em Natal ao encerrar 2022',
  'Quantos ovinos de três anos constavam no levantamento de 2022 em Natal?',
  'Quem teve o maior PIB por habitante, Natal ou Recife?',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);

// Um nome de gráfico pode coincidir com o de um município. Datas de contexto não ampliam a série.
for (const pergunta of [
  'Compare as escolas municipais de Natal e Recife, em duas barras',
  'Mostre o número de escolas municipais de Natal em 2020 e 2021, em duas barras',
  'População de Natal, Recife e Santos em três barras',
  'PIB de Natal divulgado em 2021 referente a 2019',
  'Qual o PIB publicado no ano de 2022 de Natal referente a 2020?',
  'Para o relatório de 2020, em 2019 quantas escolas municipais havia em Natal?',
  'Para a apresentação de 2021, quantos ovinos havia em Natal em 2020?',
  'População de Natal com dois anos em 2020?',
  'Quantos moradores de Recife com 7 anos em 2021?',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);

// Publicação e referência podem ter anos diferentes.
for (const pergunta of [
  'Mostre as últimas cinco estimativas anuais da população de Santos',
  'População de Santos nos últimos 5 dados anuais até 2024',
  'População de Santos em 2018 e 2021 somente',
  'PIB de Santos de 2019 publicado pelo IBGE em 2021',
  'População de Santos de 2019 publicada pelo IBGE em 2021',
  'PIB de Santos divulgado pelo IBGE em 2021',
  'Efetivo bovino de Santos publicado pelo IBGE no ano de 2021',
  'População de Santos publicada pelo IBGE no último ano',
  'Quantas escolas de Santos que eram municipais em 2019 são municipais hoje?',
  'Quantas escolas de Santos com matrícula em 2019 eram municipais em 2021?',
  'Quantas escolas municipais de Santos com matrícula em 2019 e também com matrícula em 2021?',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);

for (const simbolo of ['₿', '₹', '€', '$', '£', '₩', '¥', '₽']) {
  for (const medida of ['PIB', 'PIB por habitante']) {
    const pedido = `${medida} de Santos em ${simbolo}`;
    assert.equal(todas.interpretar(pedido).motivo, 'recorte_nao_suportado', pedido);
  }
}

for (const pergunta of [
  'População de Santos de 2018 publicada pelo IBGE neste ano',
  'População de Santos de 2018 publicada pelo IBGE no ano 2021',
  'PIB de Santos publicado há cinco anos',
  'População de Santos nos três últimos anos disponíveis até 2024',
  'População de Santos nos últimos 5 anos com estimativa',
  'Quantas escolas municipais de Santos que já existiam em 2019 existem hoje?',
  'Quantas escolas de Santos que tinham alunos em 2019 são municipais hoje?',
  'População de Santos desde 2019 e desde 2021',
  'População de Santos até 2020 e até 2021',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);

for (const pergunta of [
  'Quantas escolas municipais de Santos funcionam desde 2019?',
  'PIB de Santos nos dois anos entre 2019 e 2021',
  'População de Natal nos 2 anos entre 2019 e 2021',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);

for (const pergunta of [
  'PIB de Santos publicado para 2019 pelo IBGE em 2021',
  'Quantas escolas municipais de Santos que já existiam em 2019 hoje existem?',
  'Quantas escolas municipais de Santos existem há 3 anos?',
  'População de Santos nos últimos quatro anos com dados até 2024',
  'PIB de Santos nos dois anos de 2019 e 2021',
  'PIB de Santos nos dois anos entre 2019 e o ano de 2021',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);

for (const pergunta of [
  'Quantas escolas municipais existem em Santos há três anos?',
  'Quantas escolas municipais de Santos em 2021 são as de 2019?',
  'Quantas escolas municipais eram as mesmas em Santos em 2021 e 2022?',
  'PIB de Santos em 2021 publicado pelo IBGE para 2019',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);

for (const pergunta of [
  'Quantas escolas de Santos fazem parte da rede municipal há três anos?',
  'Quantas escolas de Santos pertencem à prefeitura há 3 anos?',
  'Quantas escolas de Santos eram municipais em 2019 e são hoje?',
  'Quantas escolas integram a rede municipal de Santos desde 2019?',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);

assert.deepEqual(todas.interpretar('Quantas escolas municipais existem em Santos, por favor?').painel.periodo,
  { de: '2025', ate: '2025' });
assert.deepEqual(todas.interpretar('Quantas escolas de Santos são municipais por ano?').painel.periodo,
  { de: '2019', ate: '2025' });

// Comparação direta, período de referência e unidade de cada linha da tabela.
for (const [pergunta, metrica, esperado] of [
  ['Qual foi o contingente populacional estimado para Natal em 2021?', POPULACAO_ESTIMADA, 'Natal RN | 2021-2021 | numero'],
  ['Como variou a população de Santos ao longo da série?', POPULACAO_ESTIMADA, 'Santos SP | 2013-2026 | linha'],
  ['A quanto correspondeu o PIB municipal de Recife por morador em 2022?', 'pib_per_capita', 'Recife PE | 2022-2022 | numero'],
  ['Para um trabalho sobre Natal, falta o PIB de 2015', 'pib', 'Natal RN | 2015-2015 | numero'],
  ['A quantidade de bovinos de Recife é maior que a de Natal?', 'bovinos', 'Recife PE, Natal RN | 2025-2025 | barras'],
  ['Qual foi o efetivo bovino de Natal no primeiro ano da série, 2013?', 'bovinos', 'Natal RN | 2013-2013 | numero'],
  ['Reúna numa tabela o total de bovinos de Recife e Santos em 2022, uma cidade por linha', 'bovinos', 'Recife PE, Santos SP | 2022-2022 | tabela'],
  ['Quantos bovinos de Natal em cada um dos dois anos mais recentes?', 'bovinos', 'Natal RN | 2024-2025 | linha'],
  ['Use uma barra por ano para mostrar ovinos em Natal de 2020 a 2023', 'ovinos', 'Natal RN | 2020-2023 | barras'],
  ['Quero os dados da pecuária ovina em cabeças em Santos em 2020', 'ovinos', 'Santos SP | 2020-2020 | numero'],
  ['Mostre uma tabela com uma linha por ano e o total de escolas municipais de Natal', MUNICIPAIS, 'Natal RN | 2019-2025 | tabela'],
  ['Compare as séries de escolas municipais de Santos e Recife de 2020 até o fim de 2023', MUNICIPAIS, 'Santos SP, Recife PE | 2020-2023 | linha'],
  ['Escolas municipais de Santos nos três anos terminando em 2023', MUNICIPAIS, 'Santos SP | 2021-2023 | linha'],
  ['Em quantas escolas da prefeitura de Natal houve matrículas em 2022?', MUNICIPAIS, 'Natal RN | 2022-2022 | numero'],
  ['Quantas escolas municipais tinham alunos em Natal em 2022?', MUNICIPAIS, 'Natal RN | 2022-2022 | numero'],
  ['Para cada ano desde 2022, quantas escolas municipais de Natal tiveram pelo menos uma matrícula?', MUNICIPAIS, 'Natal RN | 2022-2025 | linha'],
  ['Em 2020, quantas escolas faziam parte das respectivas redes municipais em Santos e Natal?', MUNICIPAIS, 'Santos SP, Natal RN | 2020-2020 | barras'],
  ['Quero duas barras para as escolas municipais de Natal, uma de 2022 e outra de 2023', MUNICIPAIS, 'Natal RN | 2022-2023 | barras'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual(r.ok && [r.painel.metrica, resumo(r.painel)], [metrica, esperado], pergunta);
}
for (const [pergunta, motivo] of [
  ['Entre Santos e Natal, quem teve o maior plantel de ovinos?', 'recorte_nao_suportado'],
  ['Qual das duas tinha o menor efetivo bovino, Natal ou Recife?', 'recorte_nao_suportado'],
  ['Em Natal, quantos ovinos havia no primeiro ano da série, 2014?', 'periodo_vago'],
  ['Quantas cabeças de bovinos constavam no fechamento de 31/12/2020?', 'falta_municipio'],
  ['Tivemos quantas escolas da prefeitura em 2021?', 'falta_municipio'],
  ['Qual a quantidade de ovinos e bovinos de Santos em 2019, separados por espécie?', 'varias_metricas'],
]) assert.equal(todas.interpretar(pergunta).motivo, motivo, pergunta);
for (const pergunta of [
  'Qual foi o contingente populacional rural de Recife em 2020?',
  'A quanto correspondeu o PIB industrial de Natal em 2019?',
  'Reúna numa tabela o total de ovinos de Natal por fazenda, uma cidade por linha',
  'Use barras para mostrar a pecuária bovina de corte em cabeças em Natal',
  'Qual o efetivo de ovinos de Natal em 31/10/2020?',
  'Quantas escolas municipais tinham alunos de Campinas em 2020?',
  'Quantas escolas municipais tinham alunos em Campinas em todos os anos?',
  'Em quantas escolas da rede estadual de Recife houve matrículas em 2021?',
  'Em quantas escolas municipais de Recife houve matrículas experimentais em 2021?',
  'Compare as séries de escolas municipais de Santos e Natal por etapa de ensino desde 2020',
  'Quero duas barras para as escolas municipais de Natal, uma de 2019 e outra de 2023',
  'Quero uma linha por ano em tabela com as escolas municipais de Santos até o fim de 2021 ou 2022',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);

// A referência explícita a um grupo pede classificação. A comparação direta continua disponível.
for (const pergunta of [
  'Qual destes municípios tinha menos moradores em 2019, Recife ou Natal?',
  'Qual dessas cidades tem mais escolas municipais, Natal ou Santos?',
]) assert.equal(todas.interpretar(pergunta).motivo, 'recorte_nao_suportado', pergunta);

for (const [pergunta, metrica, esperado] of [
  ['Recife tinha mais habitantes que Natal em 2019?', POPULACAO_ESTIMADA, 'Recife PE, Natal RN | 2019-2019 | barras'],
  ['A população de Santos em 2020 ficou em quanto?', POPULACAO_ESTIMADA, 'Santos SP | 2020-2020 | numero'],
  ['Que valor atingiu o PIB de Recife em 2022?', 'pib', 'Recife PE | 2022-2022 | numero'],
  ['Para completar o boletim da turma, quero os ovinos de Recife em 2021', 'ovinos', 'Recife PE | 2021-2021 | numero'],
  ['A gente consegue ver o histórico de bovinos de Recife?', 'bovinos', 'Recife PE | 2013-2025 | linha'],
  ['Quero uma linha da tabela para cada ano do efetivo ovino de Santos desde 2022', 'ovinos', 'Santos SP | 2022-2025 | tabela'],
  ['Tabela de bovinos com uma coluna para Santos e outra para Natal em 2021', 'bovinos', 'Santos SP, Natal RN | 2021-2021 | tabela'],
  ['Na data de referência de 31 de dezembro de 2021, quantos bovinos foram contabilizados em Recife?', 'bovinos', 'Recife PE | 2021-2021 | numero'],
  ['Número de escolas vinculadas à administração municipal de Recife em 2021', MUNICIPAIS, 'Recife PE | 2021-2021 | numero'],
  ['Em 2022 havia matrícula em quantas escolas da rede municipal de Natal?', MUNICIPAIS, 'Natal RN | 2022-2022 | numero'],
  ['Há dois anos, quantas escolas municipais de Recife tinham alunos?', MUNICIPAIS, 'Recife PE | 2024-2024 | numero'],
  ['Puxa pra mim um gráfico de linha com as escolas da prefeitura de Natal desde 2020', MUNICIPAIS, 'Natal RN | 2020-2025 | linha'],
  ['Escolas municipais de Recife em 2020 e no ano seguinte', MUNICIPAIS, 'Recife PE | 2020-2021 | linha'],
  ['Em Santos, quantas escolas com matrícula estão na rede municipal?', MUNICIPAIS, 'Santos SP | 2025-2025 | numero'],
]) {
  const r = todas.interpretar(pergunta);
  assert.deepEqual(r.ok && [r.painel.metrica, resumo(r.painel)], [metrica, esperado], pergunta);
}

for (const condicao of [
  'têm alunos há dois anos', 'possuem estudantes faz três anos', 'possuem alunos matriculados há 3 anos',
  'tiveram estudantes apenas em 2020', 'registraram ao menos um aluno matriculado somente em 2021',
  'tinham alunos só do município em 2021', 'tinham alunos apenas da cidade em 2021',
  'tinham estudantes matriculados da cidade em 2022',
]) {
  const pergunta = `Quantas escolas municipais de Recife ${condicao}?`;
  assert.equal(todas.interpretar(pergunta).motivo, 'recorte_nao_suportado', pergunta);
}

for (const pergunta of [
  'Para atualizar o boletim de 2021, qual foi o PIB de Santos?',
  'Para completar o relatório, qual o PIB industrial de Recife em 2022?',
  'Puxa uma tabela de escolas municipais rurais de Natal',
  'A gente consegue ver a série de bovinos de Recife por fazenda?',
  'Quero uma linha da tabela para cada ano com os ovinos de corte de Natal',
  'Na data de referência de 31 de julho de 2021, quantos bovinos foram contabilizados em Recife?',
  'Quero os bovinos de Santos para uma pesquisa em laboratório',
  'Quantas escolas vinculadas à administração estadual havia em Santos?',
  'Em 2021 havia matrícula em quantas escolas municipais do turno noturno de Natal?',
  'Quero o efetivo ovino de Recife para os cinco anos que vão de 2018 a 2021',
  'População de Santos em 2020 e no ano seguinte e em 2024',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);

for (const pergunta of [
  'A quanto corresponde o PIB de Recife em 2022 ÷ o de 2021?',
  'Contingente populacional de Natal > 2020?',
  'População de Santos + Campinas em 2019',
  'PIB de Santos em 2019 × 2020',
  'População de Recife ≥ 2020',
  'Escolas municipais de Natal ≤ 2021',
  'Efetivo ovino de Bauru ≠ 2021',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);

for (const [a, b] of [[2020, 2022], [2020, 2023], [2022, 2025], [2023, 2025]]) {
  const pedido = `Quero duas barras para a população de Natal, uma de ${a} e outra de ${b}`;
  assert.equal(todas.interpretar(pedido).ok, false, pedido);
}
assert.deepEqual(todas.interpretar('Quero duas barras para a população de Natal, uma de 2021 e outra de 2024').painel.periodo,
  { de: '2021', ate: '2024' });

const barrasDeNatal = todas.interpretar('Duas barras com a população de Natal em 2019 e 2020').painel;
assert.deepEqual(barrasDeNatal.territorio.municipios, ['2408102']);
assert.equal(barrasDeNatal.grafico, 'barras');
assert.deepEqual(todas.interpretar('Duas Barras e Natal, população em 2020').painel.territorio.municipios,
  ['3301603', '2408102']);

for (const separador of [' versus ', ', ', ' x ', ' e ', ' vs. ']) {
  const pedido = 'Quero duas barras para a população de Natal em 2020' + separador + '2022';
  assert.equal(todas.interpretar(pedido).ok, false, pedido);
}
assert.equal(todas.interpretar('Compare a população entre Recife e Natal em 2020 e 2022').ok, false);
assert.deepEqual(todas.interpretar('População de Natal entre 2020 e 2022').painel.periodo,
  { de: '2020', ate: '2022' });
assert.equal(todas.interpretar('Duas barras para a população de Natal tanto em 2020 como em 2022').ok, false);

for (const pergunta of [
  'Quantas escolas a prefeitura de Recife mantém há três anos?',
  'Quantas escolas a prefeitura de Recife administra faz três anos?',
  'Quantas escolas a prefeitura de Recife gere desde 2020?',
  'Quantas escolas estão sob gestão da prefeitura em Recife há 3 anos?',
  'Escolas mantidas pela prefeitura de Recife há dois anos',
  'Número de bovinos em Natal quando começou 2021',
  'Efetivo ovino de Natal antes do término de 2021',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);

assert.deepEqual(todas.interpretar('Há três anos, quantas escolas a prefeitura de Recife mantinha?').painel.periodo,
  { de: '2023', ate: '2023' });
for (const quando of ['ao término de 2021', 'quando acabou o ano de 2021', 'quando terminou 2021']) {
  assert.deepEqual(todas.interpretar('Número de bovinos em Natal ' + quando).painel.periodo, { de: '2021', ate: '2021' });
}

for (const pergunta of [
  'Em 2022, qual PIB foi divulgado para Recife?',
  'Em 2022, qual foi o efetivo bovino publicado para Natal?',
  'Quantas escolas municipais de Recife em atividade faz três anos?',
  'Quantas escolas municipais de Recife com matrículas registradas só em 2021?',
  'Quantas escolas municipais de Recife com matrícula ativa somente em 2021?',
]) assert.equal(todas.interpretar(pergunta).ok, false, pergunta);

// ---------------------------------------------------------------- tema que está na consulta e a busca não lê inteiro

// Os estabelecimentos de saúde e o comparecimento eleitoral só são escolhidos no campo. Dizer que o tema não está na consulta seria falso.
const DIA = '2026-12-26';
const arquivoDoDia = { arquivo: 'dados/cnes/x.parquet', parquet_sha256: 'a'.repeat(64), parquet_bytes: 1, posicao_em: DIA };
const soCampo = (rotulo, tema, base) => ({ ...catalogo.metricas.populacao_estimada, rotulo, tema, base });
const comCampo = { ...comEscolas,
  metricas: { ...comEscolas.metricas, estabelecimentos: soCampo('Estabelecimentos', 'saude', 'cnes'),
    comparecimento_presidente: soCampo('Comparecimento', 'eleicoes', 'tse') },
  bases: { ...comEscolas.bases, cnes: catalogo.bases.ibge_estimativa, tse: catalogo.bases.ibge_estimativa },
  cruzamentos_da_origem: [...comEscolas.cruzamentos_da_origem,
    { id: 'cnes_dia', base: 'cnes', metricas: ['estabelecimentos'], dimensoes: ['municipio'], tempo: 'dia', ...arquivoDoDia },
    { id: 'tse_turno', base: 'tse', metricas: ['comparecimento_presidente'], dimensoes: ['municipio'], tempo: 'ano',
      anos: { primeiro: 2022, coletados: [2022, 2026] }, eleicoes: true, notas: [] }] };
const fichasDasSeis = [...fichas, ...Object.values(escolas.fichas)];
const fichasDoCampo = [...fichasDasSeis, { cruzamento: 'cnes_dia', ...arquivoDoDia }];
const noCampo = (lista, c = comCampo) => P.preparar(E.comCobertura(c, lista), municipios, { anoCorrente: 2027 });
const comOCampo = noCampo(fichasDoCampo);
const lido = (q, m = comOCampo) => { const r = m.interpretar(q); return [r.motivo, r.tema, r.mensagem, r.opcoes.map((o) => `${o.painel.metrica}: ${o.texto}`)]; };
assert.deepEqual(lido('hospitais em Santos'), ['tema_nao_publicado', 'saude',
  'A busca ainda não lê perguntas de Saúde (li "hospitais"). Desse tema, a consulta mostra só Estabelecimentos, no campo Métrica.',
  ['estabelecimentos: Estabelecimentos de Santos (SP), em 26/12/2026']]);
assert.deepEqual(lido('hospitais em Santos e Guarujá')[3], ['estabelecimentos: Estabelecimentos de Santos (SP) e Guarujá (SP), em 26/12/2026, em barras']);
// Duas eleições não formam uma linha: o painel oferecido é o de barras, com um município ou com vários.
assert.deepEqual(lido('número de eleitores de Santos'), ['tema_nao_publicado', 'eleicoes',
  'A busca ainda não lê perguntas de Eleições (li "eleitores"). Desse tema, a consulta mostra só Comparecimento, no campo Métrica.',
  ['comparecimento_presidente: Comparecimento de Santos (SP), de 2022 a 2026, em barras']]);
assert.deepEqual(lido('eleitores de Santos e Guarujá')[3], ['comparecimento_presidente: Comparecimento de Santos (SP) e Guarujá (SP), de 2022 a 2026, em barras']);
// Sem município certo, nenhum painel é oferecido. A ficha do CNES só é lida com o painel aberto, e a busca oferece o painel sem ela.
assert.deepEqual(lido('quantos hospitais existem')[3], []);
assert.deepEqual(lido('quantos eleitores existem')[3], []);
assert.deepEqual(lido('hospitais em Santos', noCampo(fichasDasSeis)), lido('hospitais em Santos'));
// A busca lê as escolas da rede municipal. De um tema que ela lê, a resposta diz o que falta, e não que o tema está fora.
const ROTULO_DAS_ESCOLAS = escolas.metricas.escolas_municipais.rotulo;
assert.deepEqual(lido('matrículas em Santos'), ['tema_nao_publicado', 'educacao',
  `Não há dados sobre "matrículas" na consulta. Do tema Educação, ela mostra só ${ROTULO_DAS_ESCOLAS}.`,
  [`escolas_municipais: ${ROTULO_DAS_ESCOLAS} de Santos (SP), de 2019 a 2025, em linha`]]);
assert.equal(comOCampo.interpretar('escolas municipais de Santos em 2023').ok, true);
// O limite é das escolas, não da consulta inteira, e um tema que está no campo não pode ser dado como ausente.
assert.equal(comOCampo.interpretar('escolas e hospitais em Santos').mensagem,
  'Pergunte sobre um tema de cada vez. Sobre escolas, a consulta só tem quantas da rede municipal tiveram matrícula no ano, pelo Censo Escolar. (Li "hospitais".)');
assert.match(comOCampo.interpretar('alunos das escolas municipais de Santos').mensagem, /^Esse dado não está na consulta\. Sobre escolas, a consulta só tem /);
// Sem a ficha das escolas, a busca não as lê, e a mensagem volta a apontar o campo, sem painel.
assert.match(lido('matrículas em Santos', noCampo(fichas))[2], /^A busca ainda não lê perguntas de Educação \(li "matrículas"\)\. Desse tema, a consulta mostra só /);
assert.deepEqual(lido('matrículas em Santos', noCampo(fichas))[3], []);
for (const r of ['matrículas em Santos', 'hospitais em Santos e Guarujá', 'eleitores de Santos'].map((q) => comOCampo.interpretar(q))) {
  assert.ok(r.opcoes.length);
  for (const o of r.opcoes) conferirLink(o.painel, E.comCobertura(comCampo, fichasDoCampo));
}
// O tema que não tem nenhuma métrica continua fora da consulta.
assert.match(todas.interpretar('número de eleitores de Santos').mensagem, /^O tema Eleições ainda não está na consulta \(li "eleitores"\)\. A busca responde sobre /);
assert.match(comPib.interpretar('matrículas em Santos').mensagem, /^O tema Educação ainda não está na consulta \(li "matrículas"\)/);
