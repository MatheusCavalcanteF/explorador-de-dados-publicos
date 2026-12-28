// Testes da busca em português (web/pergunta.js) no Node, sem rede. São casos escritos para o motor, um por regra; os
// conjuntos de avaliação ficam em docs/avaliacao e rodam em ferramentas/avaliar_perguntas.mjs. Chamado por
// tests/test_pergunta.py, com o catálogo publicado, a ficha da população e as séries sintéticas do PIB.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const E = require('../web/especificacao.js');
const B = require('../web/busca.js');
const P = require('../web/pergunta.js');

const json = (caminho) => JSON.parse(fs.readFileSync(caminho, 'utf-8'));
const [catalogo, ficha, pib] = process.argv.slice(2).map(json);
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
const conferirLink = (painel) => {
  const estado = E.serializar({ v: 1, paineis: [painel] });
  assert.ok(estado.ok);
  assert.deepEqual(E.abrir(coberto, estado.texto).paineis[0].painel, painel);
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
