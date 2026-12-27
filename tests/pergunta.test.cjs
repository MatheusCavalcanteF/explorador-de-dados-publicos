// Testes da busca em português (web/pergunta.js) no Node, sem rede. São casos escritos para o motor, um por regra; os
// conjuntos de avaliação ficam em docs/avaliacao e rodam em ferramentas/avaliar_perguntas.mjs. Chamado por
// tests/test_pergunta.py, com o catálogo publicado e a ficha da série.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const E = require('../web/especificacao.js');
const B = require('../web/busca.js');
const P = require('../web/pergunta.js');

const json = (caminho) => JSON.parse(fs.readFileSync(caminho, 'utf-8'));
const [catalogo, ficha] = process.argv.slice(2).map(json);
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
