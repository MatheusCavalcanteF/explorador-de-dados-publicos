// Testes da busca em português (web/pergunta.js) no Node, sem rede. São casos escritos para o motor, um por regra; os
// conjuntos de avaliação ficam em docs/avaliacao e rodam em ferramentas/avaliar_perguntas.mjs. Chamado por
// tests/test_pergunta.py, com o catálogo publicado, a ficha da população e as séries sintéticas do PIB e da PPM.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const E = require('../web/especificacao.js');
const B = require('../web/busca.js');
const P = require('../web/pergunta.js');

const json = (caminho) => JSON.parse(fs.readFileSync(caminho, 'utf-8'));
const [catalogo, ficha, pib, ppm] = process.argv.slice(2).map(json);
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

// ---------------------------------------------------------------- tema que está na consulta e a busca ainda não lê

// As escolas e os estabelecimentos de saúde só são escolhidos no campo. Dizer que o tema não está na consulta seria falso.
const DIA = '2026-12-26';
const arquivoDoDia = { arquivo: 'dados/cnes/x.parquet', parquet_sha256: 'a'.repeat(64), parquet_bytes: 1, posicao_em: DIA };
const comCampo = { ...completo,
  metricas: { ...completo.metricas, escolas_municipais: { ...catalogo.metricas.populacao_estimada, rotulo: 'Escolas da rede', tema: 'educacao', base: 'escolas' },
    estabelecimentos: { ...catalogo.metricas.populacao_estimada, rotulo: 'Estabelecimentos', tema: 'saude', base: 'cnes' } },
  bases: { ...completo.bases, escolas: catalogo.bases.ibge_estimativa, cnes: catalogo.bases.ibge_estimativa },
  cruzamentos_da_origem: [...completo.cruzamentos_da_origem,
    { id: 'escolas_ano', base: 'escolas', metricas: ['escolas_municipais'], dimensoes: ['municipio'], tempo: 'ano', anos: { primeiro: 2019 }, notas: [], quebras: [] },
    { id: 'cnes_dia', base: 'cnes', metricas: ['estabelecimentos'], dimensoes: ['municipio'], tempo: 'dia', ...arquivoDoDia }] };
const fichasDoCampo = [...fichas, { cruzamento: 'escolas_ano', anos: { 2019: {}, 2020: {}, 2025: {} } }, { cruzamento: 'cnes_dia', ...arquivoDoDia }];
const noCampo = (lista) => P.preparar(E.comCobertura(comCampo, lista), municipios, { anoCorrente: 2027 });
const comOCampo = noCampo(fichasDoCampo);
const lido = (q, m = comOCampo) => { const r = m.interpretar(q); return [r.motivo, r.tema, r.mensagem, r.opcoes.map((o) => `${o.painel.metrica}: ${o.texto}`)]; };
const SO_ESCOLAS = 'Desse tema, a consulta mostra só Escolas da rede, no campo Métrica.';
assert.deepEqual(lido('quantas escolas tem em Santos'), ['tema_nao_publicado', 'educacao', `A busca ainda não lê perguntas de Educação (li "escolas"). ${SO_ESCOLAS}`,
  ['escolas_municipais: Escolas da rede de Santos (SP), de 2019 a 2025, em linha']]);
assert.deepEqual(lido('hospitais em Santos'), ['tema_nao_publicado', 'saude',
  'A busca ainda não lê perguntas de Saúde (li "hospitais"). Desse tema, a consulta mostra só Estabelecimentos, no campo Métrica.',
  ['estabelecimentos: Estabelecimentos de Santos (SP), em 26/12/2026']]);
assert.deepEqual(lido('hospitais em Santos e Guarujá')[3], ['estabelecimentos: Estabelecimentos de Santos (SP) e Guarujá (SP), em 26/12/2026, em barras']);
// Sem município certo, ou sem a ficha da série anual, a mensagem é a mesma e nenhum painel é oferecido. A ficha do CNES só é lida com
// o painel aberto, e a busca oferece o painel sem ela.
assert.deepEqual(lido('quantas escolas existem').slice(2), [`A busca ainda não lê perguntas de Educação (li "escolas"). ${SO_ESCOLAS}`, []]);
assert.deepEqual(lido('quantos hospitais existem')[3], []);
assert.deepEqual(lido('quantas escolas tem em Santos', noCampo(fichas))[3], []);
assert.deepEqual(lido('hospitais em Santos', noCampo(fichas)), lido('hospitais em Santos'));
for (const r of ['quantas escolas tem em Santos', 'hospitais em Santos e Guarujá'].map((q) => comOCampo.interpretar(q))) {
  for (const o of r.opcoes) conferirLink(o.painel, E.comCobertura(comCampo, fichasDoCampo));
}
// O tema que não tem nenhuma métrica, e o catálogo sem as duas, continuam como antes.
assert.match(lido('número de eleitores de Santos')[2], /^O tema Eleições ainda não está na consulta \(li "eleitores"\)\. A busca responde sobre /);
assert.match(comPib.interpretar('quantas escolas tem em Santos').mensagem, /^O tema Educação ainda não está na consulta \(li "escolas"\)/);
const semSerie = { ...comCampo, cruzamentos_da_origem: comCampo.cruzamentos_da_origem.filter((c) => c.id !== 'escolas_ano') };
assert.match(P.preparar(E.comCobertura(semSerie, fichas), municipios).interpretar('quantas escolas tem em Santos').mensagem, /^O tema Educação ainda não está/);
