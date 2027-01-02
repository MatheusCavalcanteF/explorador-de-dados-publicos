// Avalia a busca em português (web/pergunta.js) nos conjuntos de docs/avaliacao/, sem rede e com a lista real de
// municípios. As regras estão em docs/avaliacao/README.md, e foram escritas antes do motor.
//
//   node ferramentas/avaliar_perguntas.mjs --catalogo catalogo.json --ficha populacao_por_ano.json --pib pib.json --ppm ppm.json --escolas escolas.json [--com-teste] [--saida arquivo.json]
//
// O catálogo e a ficha são os que o site publica; tests/test_pergunta.py os monta e chama este arquivo. Sem --com-teste,
// só o treino roda e aparece: o teste não é para ajustar o motor. O resultado publicado, em
// docs/medicoes/resultados/busca_portugues_f3.json, é gravado com GRAVAR_AVALIACAO=1 python -m pytest tests/test_pergunta.py.
//
// A regra de aceite compara a versão nova com a que está em uso, nas mesmas perguntas. Para medir a outra, copie o
// web/pergunta.js dela e o web/especificacao.js para uma pasta e acrescente --motor pasta/pergunta.js --versao commit --so-teste.
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const RAIZ = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
const AVALIACAO = path.join(RAIZ, 'docs/avaliacao');
const ANO_CORRENTE = 2026;
const ANOS = [2013, 2014, 2015, 2016, 2017, 2018, 2019, 2020, 2021, 2024, 2025, 2026];

// ---------------------------------------------------------------- conjuntos

// CSV com aspas dobradas, como o da bateria de novembro.
export const lerCsv = (texto) => {
  const linhas = [[]];
  let campo = '';
  let aspas = false;
  for (let i = 0; i < texto.length; i += 1) {
    const c = texto[i];
    if (aspas) {
      if (c === '"' && texto[i + 1] === '"') { campo += '"'; i += 1; } else if (c === '"') aspas = false; else campo += c;
    } else if (c === '"') aspas = true;
    else if (c === ',' || c === '\n') {
      linhas[linhas.length - 1].push(campo);
      campo = '';
      if (c === '\n') linhas.push([]);
    } else campo += c;
  }
  const [cabeca, ...corpo] = linhas.filter((l) => l.length > 1);
  return corpo.map((l) => Object.fromEntries(cabeca.map((nome, k) => [nome, l[k]])));
};

const REGRAS_DE_PERIODO = {
  ano_calendario_anterior: ANO_CORRENTE - 1, ultimo_ano_fechado: ANO_CORRENTE - 1, ultimo_periodo_disponivel: ANOS[ANOS.length - 1],
};

// A bateria de novembro supõe o catálogo inteiro da v1. O que cada linha pede de um site que só publica a população estimada.
export const daBateria = (linha) => {
  const base = { id: linha.id, pergunta: linha.pergunta, original: linha.categoria };
  if (linha.categoria === 'ambigua') return { ...base, categoria: 'ambigua', esperado: { tipos: ['ambigua', 'sem_resposta'] } };
  if (linha.categoria === 'fora_do_catalogo') return { ...base, categoria: 'sem_resposta', esperado: {} };
  const pedido = JSON.parse(linha.resposta_esperada);
  if (pedido.metrica !== 'populacao_estimada') return { ...base, categoria: 'sem_resposta', esperado: {} };
  const municipios = pedido.filtros.municipio;
  const ano = REGRAS_DE_PERIODO[pedido.periodo.regra];
  const [de, ate] = ano ? [ano, ano] : [Number(pedido.periodo.de), Number(pedido.periodo.ate)];
  const [primeiro, ultimo] = [ANOS[0], ANOS[ANOS.length - 1]];
  if (!(de >= primeiro && ate <= ultimo) || !ANOS.some((a) => a >= de && a <= ate)) return { ...base, categoria: 'sem_resposta', esperado: {} };
  const semPedido = pedido.grafico === 'tabela' && !/tabela/i.test(linha.pergunta);
  const grafico = semPedido ? (de !== ate ? 'linha' : municipios.length === 1 ? 'numero' : 'barras') : pedido.grafico;
  return { ...base, categoria: 'respondivel', esperado: { municipios, de: String(de), ate: String(ate), grafico } };
};

export const conjuntos = (partes = ['treino', 'teste']) => {
  const json = (nome) => JSON.parse(fs.readFileSync(path.join(AVALIACAO, nome), 'utf-8')).perguntas;
  const conjunto = (nome) => Object.fromEntries(partes.map((parte) => [parte, json('perguntas_' + nome + '_' + parte + '.json')]));
  const bateria = lerCsv(fs.readFileSync(path.join(AVALIACAO, 'perguntas_busca.csv'), 'utf-8'));
  return {
    f3: conjunto('f3'),
    pib: conjunto('pib'),
    ppm: conjunto('ppm'),
    escolas: conjunto('escolas'),
    bateria_de_novembro: Object.fromEntries(partes.map((parte) => [parte, bateria.filter((l) => l.conjunto === parte).map(daBateria)])),
  };
};

// ---------------------------------------------------------------- pontuação

const iguais = (a, b) => a.length === b.length && [...a].sort().join() === [...b].sort().join();

// O que aconteceu com uma pergunta. `r` é o que web/pergunta.js devolveu.
export const pontuar = (q, r) => {
  const e = q.esperado;
  if (q.categoria === 'respondivel') {
    if (!r.ok) return 'nao_respondida';
    const p = r.painel;
    const mesmoDado = p.metrica === (e.metrica || 'populacao_estimada') && iguais(p.territorio.municipios, e.municipios) && p.periodo.de === e.de && p.periodo.ate === e.ate
      && !Object.keys(p.filtros || {}).length && !(p.detalhar || []).length;
    if (!mesmoDado) return 'resposta_errada';
    return p.grafico === e.grafico ? 'acerto' : 'outro_grafico';
  }
  if (r.ok) return 'resposta_errada';
  if (!(e.tipos || [q.categoria]).includes(r.tipo)) return q.categoria === 'ambigua' ? 'recusou_em_vez_de_perguntar' : 'perguntou_em_vez_de_recusar';
  const oferecidos = new Set((r.opcoes || []).flatMap((o) => o.painel.territorio.municipios));
  if (e.opcoes && !e.opcoes.every((codigo) => oferecidos.has(codigo))) return 'opcoes_incompletas';
  return 'acerto';
};

const motivoCerto = (q, r) => !q.esperado.motivo || [q.esperado.motivo].flat().includes(r.motivo);
const taxa = (n, total) => (total ? Math.round((n / total) * 1000) / 10 : null);

export const medir = (perguntas, responder) => {
  const linhas = perguntas.map((q) => { const r = responder(q.pergunta); return { q, r, veredito: pontuar(q, r) }; });
  const da = (...categorias) => linhas.filter((l) => categorias.includes(l.q.categoria));
  const acertos = (lista) => lista.filter((l) => l.veredito === 'acerto').length;
  const [respondiveis, outras] = [da('respondivel'), da('ambigua', 'sem_resposta')];
  const erradas = linhas.filter((l) => l.veredito === 'resposta_errada').length;
  return {
    perguntas: linhas.length,
    respondiveis: respondiveis.length,
    acertos: acertos(respondiveis),
    acerto_pct: taxa(acertos(respondiveis), respondiveis.length),
    ambiguas: da('ambigua').length,
    sem_resposta: da('sem_resposta').length,
    recusas_ou_desambiguacoes_corretas: acertos(outras),
    recusa_ou_desambiguacao_correta_pct: taxa(acertos(outras), outras.length),
    respostas_erradas: erradas,
    resposta_errada_pct: taxa(erradas, linhas.length),
    outro_grafico: linhas.filter((l) => l.veredito === 'outro_grafico').length,
    motivo_diferente_do_gabarito: outras.filter((l) => l.veredito === 'acerto' && !motivoCerto(l.q, l.r)).map((l) => l.q.id),
    falhas: linhas.filter((l) => l.veredito !== 'acerto').map((l) => ({ id: l.q.id, pergunta: l.q.pergunta, veredito: l.veredito,
      resposta: l.r.ok ? { metrica: l.r.painel.metrica, municipios: l.r.painel.territorio.municipios, periodo: l.r.painel.periodo, grafico: l.r.painel.grafico } : { tipo: l.r.tipo, motivo: l.r.motivo } })),
  };
};

// ---------------------------------------------------------------- linha de comando

const principal = () => {
  const args = process.argv.slice(2);
  const opcao = (nome) => (args.includes(nome) ? args[args.indexOf(nome) + 1] : null);
  const json = (caminho) => JSON.parse(fs.readFileSync(caminho, 'utf-8'));
  const require = createRequire(import.meta.url);
  const arquivoDoMotor = opcao('--motor') ? path.resolve(opcao('--motor')) : path.join(RAIZ, 'web/pergunta.js');
  const Pergunta = require(arquivoDoMotor);
  const Busca = require('../web/busca.js');
  const Especificacao = require('../web/especificacao.js');
  const catalogo = json(opcao('--catalogo'));
  const ficha = json(opcao('--ficha'));
  const pib = json(opcao('--pib'));
  const ppm = json(opcao('--ppm'));
  const escolas = json(opcao('--escolas'));
  const municipios = Busca.indexar(json(path.join(RAIZ, 'tests/fixtures/municipios.json')));
  const preparar = (...grupos) => {
    const c = { ...catalogo, bases: { ...catalogo.bases }, metricas: { ...catalogo.metricas },
      cruzamentos_da_origem: [...catalogo.cruzamentos_da_origem] };
    const fichas = [ficha];
    for (const grupo of grupos) {
      Object.assign(c.bases, grupo.bases);
      Object.assign(c.metricas, grupo.metricas);
      c.cruzamentos_da_origem.push(...grupo.cruzamentos_da_origem);
      fichas.push(...Object.values(grupo.fichas));
    }
    return Pergunta.preparar(Especificacao.comCobertura(c, fichas), municipios, { anoCorrente: ANO_CORRENTE });
  };
  // Cada bateria mantém seu catálogo de referência. A PPM mede cinco métricas juntas, e a das escolas, as seis.
  const populacao = preparar();
  const motores = { f3: populacao, bateria_de_novembro: populacao, pib: preparar(pib), ppm: preparar(pib, ppm),
    escolas: preparar(pib, ppm, escolas) };
  const partes = args.includes('--so-teste') ? ['teste'] : args.includes('--com-teste') ? ['treino', 'teste'] : ['treino'];
  const resultado = Object.fromEntries(Object.entries(conjuntos(partes)).map(([nome, c]) => [nome,
    Object.fromEntries(partes.map((parte) => [parte, medir(c[parte], motores[nome].interpretar)]))]));
  const saida = opcao('--saida');
  if (saida) {
    const sha256 = (bytes) => crypto.createHash('sha256').update(bytes).digest('hex');
    const motorLido = fs.readFileSync(arquivoDoMotor);
    const motorMedido = { arquivo: 'web/pergunta.js', ...(opcao('--versao') && { versao: opcao('--versao') }), bytes: motorLido.length, sha256: sha256(motorLido) };
    const perguntas = Object.fromEntries(Object.keys(resultado).filter((nome) => nome !== 'bateria_de_novembro').flatMap((nome) => partes.map((parte) =>
      [`${nome}_${parte}`, sha256(fs.readFileSync(path.join(AVALIACAO, `perguntas_${nome}_${parte}.json`)))])));
    fs.writeFileSync(saida, `${JSON.stringify({ motor: motorMedido, regras: 'docs/avaliacao/README.md', perguntas_sha256: perguntas, conjuntos: resultado }, null, 1)}\n`);
  }
  for (const [nome, c] of Object.entries(resultado)) {
    for (const [parte, m] of Object.entries(c)) {
      console.log(`${nome}, ${parte}: acerto ${m.acertos}/${m.respondiveis} (${m.acerto_pct}%), recusa ou desambiguação ${m.recusas_ou_desambiguacoes_corretas}/${m.ambiguas + m.sem_resposta} `
        + `(${m.recusa_ou_desambiguacao_correta_pct}%), resposta errada ${m.respostas_erradas}/${m.perguntas} (${m.resposta_errada_pct}%), outro gráfico ${m.outro_grafico}`);
      for (const f of m.falhas) console.log(`  ${f.id} ${f.veredito}: ${f.pergunta} -> ${JSON.stringify(f.resposta)}`);
      if (m.motivo_diferente_do_gabarito.length) console.log(`  motivo diferente do gabarito: ${m.motivo_diferente_do_gabarito.join(', ')}`);
    }
  }
};

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) principal();
