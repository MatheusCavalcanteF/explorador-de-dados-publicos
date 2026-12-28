// Busca em português: uma pergunta vira a especificação de um painel, ou o motivo de não virar. Só dicionário e
// correspondência aproximada, sem tela e sem rede; quem baixa a lista de municípios e desenha é consulta.js.
//
// A regra que evita resposta errada: toda palavra da pergunta precisa ser entendida. Uma palavra que sobra para tudo,
// mesmo com município, ano e "população" reconhecidos, porque pode mudar o que foi pedido. Os dicionários de assuntos
// que não estão no site servem para dizer por que não há resposta, não para decidir se há.
const Pergunta = (() => {
  const E = typeof Especificacao !== 'undefined' ? Especificacao : require('./especificacao.js');

  const MAXIMO = 200;          // caracteres
  const PREFIXO_COMUM = 30;    // nome que começa mais municípios do que isto, como São José, não basta sozinho
  const POP = 'populacao_estimada';
  const PIB = ['pib', 'pib_per_capita'];

  // ---------------------------------------------------------------- dicionários, sem acento
  // Uma palavra vale também no plural com "s". Uma expressão usa "_" no lugar do espaço.

  const lista = (texto) => texto.trim().split(/\s+/);
  const POPULACAO = lista(`populacao populacoes pop populacional populacionais populoso populosa habitante hab habitam habitava
    habitavam morador moradores moradora mora moram morava moravam morando vive vivem vivia viviam vivendo reside residem
    residia residiam residente gente pessoa`);
  // Assuntos que o site ainda não responde, pelo id do tema no catálogo.
  const TEMAS = {
    economia: lista(`pib produto_interno_bruto valor_adicionado per_capita renda riqueza economia economico economica industria
      industrial comercio empresa negocio inflacao preco exportacao importacao investimento imovel aluguel`),
    educacao: lista(`ideb escola escolar escolares matricula matriculado aluno estudante estudam professor professores professora
      docente creche ensino educacao educacional enem saeb alfabetizacao alfabetizado analfabeto analfabetismo escolaridade
      universidade faculdade turma eja`),
    saude: lista(`saude internacao internacoes internado internada internaram hospital hospitais hospitalar hospitalares
      hospitalizacao hospitalizacoes sus obito morte morto morreu morreram morre morrem mortalidade doenca dengue covid coronavirus gripe
      cancer vacina vacinacao vacinado leito medico enfermeiro ubs paciente cirurgia nascimento nascido nasceu nasceram bebe
      natalidade fecundidade expectativa_de_vida cid`),
    seguranca: lista(`seguranca homicidio crime criminalidade criminoso violencia violento violenta roubo furto assalto
      assassinato latrocinio estupro feminicidio policia preso presidio carceraria trafico perigoso perigosa`),
    eleicoes: lista(`eleicao eleicoes eleitor eleitores eleitoral eleitorado voto votou votaram votacao candidato candidata prefeito
      prefeita vereador vereadores partido urna governador presidente deputado`),
    trabalho: lista(`emprego empregado empregada desemprego desempregado desempregada caged trabalho trabalhador trabalhadores trabalha
      trabalham salario vaga demissao demissoes contratacao contratacoes carteira_assinada rais ocupacao`),
    financas_publicas: lista(`orcamento siconfi receita despesa arrecadacao arrecadou arrecada gasta gastam gastou gasto gastos prefeitura
      imposto iptu iss icms divida fpm verba repasse licitacao financas`),
    agropecuaria: lista(`agropecuaria agricultura agricola agro pecuaria soja milho cafe cana arroz feijao algodao trigo safra colheita
      plantacao lavoura rebanho gado bovino boi vaca leite suino porco galinha ave ovo hectare fazenda producao`),
    assistencia_social: lista(`bolsa_familia cadunico cadastro_unico bpc pobreza pobre miseria assistencia beneficio beneficiario
      auxilio vulneravel vulneraveis`),
    saneamento: lista('saneamento esgoto agua_tratada agua_encanada agua lixo reciclagem residuo'),
    meio_ambiente: lista('desmatamento desmatado queimada incendio poluicao emissao emissoes bioma foco_de_calor'),
    outros: lista(`idh idhm veiculo carro moto frota transito onibus transporte energia internet celular habitacao moradia favela
      casa apartamento area altitude km2 quilometro tamanho gato cachorro cao caes animal animais`),
  };
  // Pedidos sobre a própria população que os dados do site não atendem.
  const RECORTES = {
    ranking: lista('ranking rank top maiores menores maior menor posicao colocacao primeiro primeira mais_populosas mais_populosos'),
    territorio: lista(`brasil brasileiro brasileira pais nacional estado estadual uf regiao regioes regional nordeste sudeste
      centro_oeste norte sul leste oeste metropolitana metropole interior litoral mundo capital capitais cidades municipios
      microrregiao microrregioes mesorregiao`),
    dentro: lista('bairro distrito zona vila centro comunidade povoado aldeia rua subprefeitura'),
    perfil: lista(`sexo genero homem homens mulher mulheres masculino masculina feminino feminina menino menina idade etaria faixa idoso idosa
      velho crianca jovem jovens adolescente adulto negro negra preto preta pardo parda branco branca raca cor etnia indigena
      quilombola urbana urbano rural rurais religiao catolico evangelico estrangeiro imigrante migrante deficiencia solteiro casado
      familia domicilio residencia`),
    conta: lista(`soma somar somada somado somando media mediana percentual porcentagem porcento por_cento proporcao densidade
      demografica demografico taxa indice diferenca dobro metade`),
    futuro: lista(`previsao previsoes prever preve previsto prevista projecao projecoes futuro futura vai vao tera terao sera serao proximo
      ano_que_vem amanha daqui`),
    mes: lista(`mes meses mensal mensais trimestre trimestral semestre semana dia diario janeiro fevereiro marco abril maio junho julho agosto
      setembro outubro novembro dezembro`),
    censo: lista('censo censitario censitaria recenseamento recenseado contagem'),
    grafico: lista('pizza mapa dispersao radar rosca'),
  };
  // Opinião, conversa e o que não é dado de município.
  const FORA = lista(`previsao_do_tempo melhor melhores pior piores vale_a_pena bom_para boa_para bonita bonito_de feliz custo_de_vida qualidade_de_vida
    turismo turistico turistica praia hotel hoteis restaurante passeio visitar viajar viagem clima chuva temperatura distancia fica_longe onde
    como_chegar cep ddd telefone cpf rg endereco nome_de quem_e quem_sao quem_foi feriado aniversario fundacao fundada time futebol
    jogo noticia receita_de piada porque por_que motivo significado gentilico dono famoso quem_mora historia_da_cidade`);
  const EVOLUCAO = lista(`evolucao evoluiu evoluindo evoluir serie historico historica historia tendencia trajetoria curva variacao variou variar mudou
    mudanca ano_a_ano por_ano a_cada_ano cada_ano todos_os_anos ao_longo_dos_anos ao_longo_do_tempo com_o_tempo com_os_anos no_tempo
    linha_do_tempo ano_apos_ano`);
  const CRESCIMENTO = lista(`cresceu cresceram crescendo crescer crescimento aumentou aumentaram aumentando aumento
    aumentar diminuiu diminuindo diminuir diminuicao caiu cairam caindo queda encolheu encolhendo ganhou perdeu`);
  const GRAFICOS = { barras: lista('barra coluna'), tabela: lista('tabela tabelado'), linha: lista('linha') };
  // Palavras que não mudam o pedido.
  const LIGACAO = new Set(lista(`a as o os um uma uns umas de do da dos das em no na nos nas num numa ao aos e ou com contra x vs versus entre
    para pra pro por pelo pela que qual quais quanto quanta quantos quantas quao qnto qnts qts qtos qtas quant n nro num numero numeros quantidade
    tem tinha tinham teve tiveram ter tenha ha havia houve existe existem existia existiam era eram foi sao ser esta estava possui possuia
    me mim nos eu voce vc se isso esse essa este dele dela deles la ai entao tambem ja so apenas somente a_mais a_menos mais_ou_menos cada ambos ambas dois duas
    cidade municipio localidade local
    oi ola bom_dia boa_tarde boa_noite por_favor pf pfv pfvr favor obrigado obrigada valeu gentileza ei opa
    quero queria gostaria preciso precisava posso pode poderia consegue sabe saber descobrir conhecer entender ver veja vendo olhar
    mostre mostrar mostrando exiba exibir traga trazer faca fazer gere gerar monte montar crie criar ponha coloque diga dizer informe informar passe mande
    lista_de da_pra consulta consultar buscar procuro procurar pesquisa pesquisar pergunta comparar compare comparando comparacao comparativo relacao
    comparado comparada grafico visualizar visualizacao formato forma desenhe plote
    dado informacao informacoes valor valores total totais estimativa estimado estimada estimava estimou estimam oficial oficiais publicado publicada
    ibge segundo conforme acordo sobre respeito referente aproximadamente aproximado cerca exatamente exato exata ano anos periodo intervalo`));
  // "Me mostra", "faz um gráfico". Logo depois de "gente" ou "pessoas" é outra coisa: "quanta gente passa por Santos".
  const PEDIDO = new Set(lista('mostra exibe traz faz gera monta cria poe coloca diz informa passa manda busca procura compara desenha plota'));
  const LIGA = new Set(lista('e ou x vs versus com contra que comparado comparada relacao'));
  const SEM_MUNICIPIO = lista('minha_cidade meu_municipio nossa_cidade aqui nesta_cidade nessa_cidade esta_cidade neste_municipio onde_moro onde_eu_moro la_em_casa');
  const PERIODO_VAGO = lista(`recentemente recente ultimos_anos naquele_ano nesse_ano daquele_ano aquele_ano naquela_epoca na_epoca periodo_anterior
    ano_anterior antigamente antes ultimamente alguns_anos uns_anos tempos_atras outrora`);
  const NUMEROS = { um: 1, uma: 1, dois: 2, duas: 2, tres: 3, quatro: 4, cinco: 5, seis: 6, sete: 7, oito: 8, nove: 9, dez: 10, doze: 12, quinze: 15, vinte: 20 };

  const UFS = { AC: 'acre', AL: 'alagoas', AM: 'amazonas', AP: 'amapa', BA: 'bahia', CE: 'ceara', DF: 'distrito federal', ES: 'espirito santo',
    GO: 'goias', MA: 'maranhao', MG: 'minas gerais', MS: 'mato grosso do sul', MT: 'mato grosso', PA: 'para', PB: 'paraiba', PE: 'pernambuco',
    PI: 'piaui', PR: 'parana', RJ: 'rio de janeiro', RN: 'rio grande do norte', RO: 'rondonia', RR: 'roraima', RS: 'rio grande do sul',
    SC: 'santa catarina', SE: 'sergipe', SP: 'sao paulo', TO: 'tocantins' };
  const UF_PELO_NOME = new Map([...Object.entries(UFS).map(([uf, nome]) => [nome, uf]), ['minas', 'MG']]);
  const SIGLA_QUE_E_PALAVRA = new Set(['se', 'to', 'pa', 'ma', 'al', 'am', 'es', 'ce', 'go', 'ba', 'pi', 'ro', 'ap', 'ac']);
  // Apelidos sem outro sentido possível.
  const APELIDOS = { bh: '3106200', floripa: '4205407', poa: '4314902', sampa: '3550308', bsb: '5300108' };

  // ---------------------------------------------------------------- texto

  const semAcento = (texto) => texto.normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase();
  const chaveDoNome = (nome) => semAcento(nome).replace(/['’`´]/g, '').replace(/[^a-z0-9]+/g, ' ').trim();

  const separar = (texto) => {
    const palavras = [];
    let antes = '';
    for (const [trecho] of texto.replace(/['’`´]/g, '').replace(/[ºª°]/g, ' ').matchAll(/[\p{L}\p{N}]+|[^\s\p{L}\p{N}]/gu)) {
      if (/[\p{L}\p{N}]/u.test(trecho)) {
        palavras.push({ escrita: trecho, t: semAcento(trecho), antes });
        antes = '';
      } else antes += trecho;
    }
    return palavras;
  };

  // Uma letra trocada, a mais, a menos, ou duas vizinhas invertidas.
  const quaseIgual = (a, b) => {
    if (a === b || Math.abs(a.length - b.length) > 1) return a === b;
    let i = 0;
    while (i < a.length && i < b.length && a[i] === b[i]) i += 1;
    let [fa, fb] = [a.length, b.length];
    while (fa > i && fb > i && a[fa - 1] === b[fb - 1]) { fa -= 1; fb -= 1; }
    const [ra, rb] = [a.slice(i, fa), b.slice(i, fb)];
    return (ra.length <= 1 && rb.length <= 1) || (ra.length === 2 && rb.length === 2 && ra[0] === rb[1] && ra[1] === rb[0]);
  };

  // Todas as palavras dos dicionários, por classe. A ordem é a de quem vence quando a mesma palavra está em duas.
  const CLASSES = new Map();
  const expressoes = [];
  const registrar = (classe, detalhe, palavras) => {
    for (const p of palavras) {
      if (p.includes('_')) expressoes.push({ partes: p.split('_'), classe, detalhe });
      else for (const forma of classe === 'ligacao' ? [p] : [p, `${p}s`]) if (!CLASSES.has(forma)) CLASSES.set(forma, { classe, detalhe });
    }
  };
  for (const [tema, palavras] of Object.entries(TEMAS)) registrar('tema', tema, palavras);
  for (const [tipo, palavras] of Object.entries(RECORTES)) registrar('recorte', tipo, palavras);
  registrar('fora', null, FORA);
  registrar('populacao', null, POPULACAO);
  registrar('evolucao', null, EVOLUCAO);
  registrar('crescimento', null, CRESCIMENTO);
  for (const [grafico, palavras] of Object.entries(GRAFICOS)) registrar('grafico', grafico, palavras);
  registrar('sem_municipio', null, SEM_MUNICIPIO);
  registrar('vago', null, PERIODO_VAGO);
  registrar('ligacao', null, [...LIGACAO, ...PEDIDO]);
  // "Mais" e "menos" só ao lado do que se compara: "Santos mais Guarujá" é uma soma.
  registrar('populacao', null, POPULACAO.flatMap((p) => ['mais', 'menos'].flatMap((q) => [`${q}_${p}`, `${q}_${p}s`])));
  expressoes.sort((a, b) => b.partes.length - a.partes.length);
  // As que valem também com uma letra errada. As de ligação, só as compridas, como "estimada": "Atenas" não é "apenas",
  // e sumiria da pergunta.
  const LONGAS = [...CLASSES.keys()].filter((p) => p.length >= (CLASSES.get(p).classe === 'ligacao' ? 8 : 7));

  // ---------------------------------------------------------------- textos para a tela

  const juntar = (itens) => (itens.length > 1 ? `${itens.slice(0, -1).join(', ')} e ${itens[itens.length - 1]}` : itens[0] || '');
  const nome = (m) => `${m.nome} (${m.uf})`;
  const NOME_DO_GRAFICO = { linha: 'em linha', barras: 'em barras', tabela: 'em tabela', numero: '' };

  // ---------------------------------------------------------------- o motor

  // `catalogo` é o publicado, com a cobertura da ficha (Especificacao.comCobertura); `municipios`, a lista de
  // BuscaMunicipios.indexar. Os índices são montados uma vez, e cada pergunta só lê deles.
  const preparar = (catalogo, municipios, { anoCorrente = new Date().getFullYear() } = {}) => {
    const series = (catalogo.cruzamentos_da_origem || []).filter((c) => c.anos && c.arquivo);
    const publicada = (id) => catalogo.metricas[id] && series.find((c) => c.metricas.includes(id));
    const temPib = PIB.some(publicada);
    const porCodigo = new Map(municipios.map((m) => [m.codigo, m]));
    const porNome = new Map();
    const guardar = (chave, m) => { if (!porNome.has(chave)) porNome.set(chave, []); if (!porNome.get(chave).includes(m)) porNome.get(chave).push(m); };
    for (const m of municipios) {
      guardar(chaveDoNome(m.nome), m);
      // "D'Oeste" também se escreve "do Oeste", "d Oeste" e "da Água".
      if (/['’]/.test(m.nome)) for (const d of ['d', 'do', 'da', 'de']) guardar(chaveDoNome(m.nome.replace(/d['’]/i, `${d} `)), m);
    }
    for (const [apelido, codigo] of Object.entries(APELIDOS)) if (porCodigo.has(codigo)) guardar(apelido, porCodigo.get(codigo));
    const nomes = [...porNome.keys()];
    const maisLongo = Math.max(1, ...nomes.map((n) => n.split(' ').length));
    // Quantos municípios têm um nome mais comprido que começa por este.
    const comecados = (chave) => nomes.reduce((soma, n) => soma + (n.startsWith(`${chave} `) ? porNome.get(n).length : 0), 0);

    const sugerir = (painel) => {
      const { metrica, territorio, periodo: { de, ate }, grafico } = painel;
      const texto = `${catalogo.metricas[metrica].rotulo} de ${juntar(territorio.municipios.map((c) => nome(porCodigo.get(c))))}, `
        + `${de === ate ? `em ${de}` : `de ${de} a ${ate}`}${NOME_DO_GRAFICO[grafico] ? `, ${NOME_DO_GRAFICO[grafico]}` : ''}`;
      return { texto, painel };
    };

    const semRepetir = (opcoes) => opcoes.filter((o, i) => o && !opcoes.slice(0, i).some((x) => x && x.texto === o.texto));
    const recusa = (motivo, mensagem, opcoes = [], extra = {}) => ({ ok: false, tipo: 'sem_resposta', motivo, mensagem, opcoes: semRepetir(opcoes), ...extra });
    const duvida = (motivo, mensagem, opcoes = []) => ({ ok: false, tipo: 'ambigua', motivo, mensagem, opcoes: semRepetir(opcoes) });

    // ------------------------------------------------ leitura da pergunta

    const ler = (texto) => {
      const palavras = separar(texto);
      const uso = palavras.map(() => null);
      const t = (i) => (palavras[i] ? palavras[i].t : '');
      const marcar = (i, k, classe, detalhe) => { for (let j = i; j < i + k; j += 1) uso[j] = { classe, detalhe }; };
      const trecho = (i, k) => palavras.slice(i, i + k).map((p) => p.t).join(' ');
      const escrito = (i, k) => palavras.slice(i, i + k).map((p, j) => (j && p.antes === '-' ? `-${p.escrita}` : `${j ? ' ' : ''}${p.escrita}`)).join('');
      const maiorEm = (mapa, i, maximo) => {
        for (let k = Math.min(maximo, palavras.length - i); k > 0; k -= 1) if (mapa.has(trecho(i, k))) return k;
        return 0;
      };

      // A UF escrita depois do nome: "Santos SP", "Santos (SP)", "Cascavel no Paraná", "Belém do Pará".
      const ufDepois = (i, candidatos) => {
        let p = i;
        while (p < i + 4 && ['em', 'no', 'na', 'do', 'da', 'de', 'estado'].includes(t(p))) p += 1;
        const palavra = palavras[p];
        if (!palavra) return null;
        const tem = (uf) => candidatos.some((m) => m.uf === uf);
        const sigla = palavra.t.toUpperCase();
        if (Object.hasOwn(UFS, sigla)) {
          if (tem(sigla)) return { uf: sigla, fim: p + 1 };
          // "Santos RJ" não existe, e é melhor dizer do que ignorar a sigla. "Santos se" pode não ser Sergipe.
          return SIGLA_QUE_E_PALAVRA.has(palavra.t) && palavra.escrita !== sigla ? null : { uf: sigla, fim: p + 1, errada: true };
        }
        const k = maiorEm(UF_PELO_NOME, p, 4);
        if (!k) return null;
        // "para 2020" não é o Pará: sem acento, só depois de "do" ou "no".
        if (trecho(p, k) === 'para' && p === i && !/á/i.test(palavra.escrita)) return null;
        const uf = UF_PELO_NOME.get(trecho(p, k));
        // "Santos, São Paulo" pode ser a UF ou outro município da lista.
        return tem(uf) ? { uf, fim: p + k, talvezMunicipio: p === i && porNome.has(trecho(p, k)) ? trecho(p, k) : null } : null;
      };

      const lugares = [];
      const estados = [];
      const comecaPorCidade = (i) => /^(cidade|municipio)( d[eoa])?$/.test(trecho(Math.max(0, i - 2), Math.min(2, i))) || ['cidade', 'municipio'].includes(t(i - 1));
      // Nome que também é palavra comum, como Contagem (MG), Saúde (BA) e Barras (PI): sem a UF nem "cidade de", só logo
      // depois de "população de", ou numa lista de municípios. "Em barras" é o gráfico, e "em março", o mês.
      const comoMunicipio = (i, chave, anteriores) => {
        const { classe, detalhe } = CLASSES.get(chave);
        if (['de', 'do', 'da', 'em'].includes(t(i + 1)) || /ç/i.test(palavras[i].escrita)) return false;
        const soDepoisDeDe = classe === 'grafico' || detalhe === 'mes';
        const depoisDaMetrica = (t(i - 1) === 'de' || (t(i - 1) === 'em' && !soDepoisDeDe)) && (
          (CLASSES.get(t(i - 2)) || {}).classe === 'populacao'
          || (temPib && /^(pib|bruto|capita|economia)$/.test(t(i - 2))));
        const ultimo = anteriores[anteriores.length - 1];
        const naLista = classe === 'recorte' && detalhe !== 'mes' && ultimo
          && (ultimo.i + ultimo.k === i ? palavras[i].antes.includes(',') : ultimo.i + ultimo.k === i - 1 && ['e', 'x', 'ou', 'vs', 'com'].includes(t(i - 1)));
        return Boolean(depoisDaMetrica || naLista);
      };
      for (let i = 0; i < palavras.length;) {
        const k = maiorEm(porNome, i, maisLongo);
        const kUf = maiorEm(UF_PELO_NOME, i, 4);
        const paraSolto = kUf === 1 && t(i) === 'para' && !/á/i.test(palavras[i].escrita) && !['do', 'no'].includes(t(i - 1));
        if (kUf > k && !paraSolto && trecho(i, kUf) !== 'minas') {
          estados.push({ uf: UF_PELO_NOME.get(trecho(i, kUf)), i, k: kUf });
          marcar(i, kUf, 'estado');
          i += kUf;
          continue;
        }
        if (!k) { i += 1; continue; }
        const chave = trecho(i, k);
        // "Preços correntes" não cita Correntes (PE).
        if (chave === 'correntes' && ['precos', 'valores'].includes(t(i - 1))) { i += 1; continue; }
        const candidatos = porNome.get(chave);
        const uf = ufDepois(i + k, candidatos);
        const explicito = comecaPorCidade(i);
        if (k === 1 && CLASSES.has(chave) && !(uf && !uf.errada) && !explicito && !comoMunicipio(i, chave, lugares)) { i += 1; continue; }
        lugares.push({ i, k: uf ? uf.fim - i : k, chave, escrito: escrito(i, k), uf, explicito,
          candidatos: uf && !uf.errada ? candidatos.filter((m) => m.uf === uf.uf) : candidatos });
        marcar(i, uf ? uf.fim - i : k, 'municipio');
        i = uf ? uf.fim : i + k;
      }

      // ---- tempo
      const livre = () => palavras.map((p, i) => (uso[i] ? '#' : p.t)).join(' ');
      const localizar = (expressao, aoAchar) => {
        const linha = livre();
        for (const m of [...linha.matchAll(new RegExp(`(^| )(?:${expressao})(?= |$)`, 'g'))]) {
          const inicio = m.index + m[1].length;
          const i = linha.slice(0, inicio).split(' ').length - 1;
          const k = m[0].trim().split(' ').length;
          aoAchar(m.slice(2), i, k);
        }
      };
      const casar = (expressao, aoAchar) => localizar(expressao, (grupos, i, k) => {
        marcar(i, k, 'tempo');
        aoAchar(grupos, i, k);
      });
      const tempo = { pontos: [], aberto: null, n: null };
      // `fim`: o ano veio com "até" ou "antes de", e é dele que "últimos 5 anos" conta.
      const ponto = (ano, i, fim = false) => tempo.pontos.push({ ano, i, fim });
      const N = `(0?[1-9]|[1-9]\\d|${Object.keys(NUMEROS).join('|')})`;
      const valor = (x) => NUMEROS[x] || Number(x);
      const duracao = (n, i) => {
        tempo.indiceDuracao = i;
        if (tempo.n && tempo.n !== n) tempo.varias = true;
        tempo.n = n;
      };
      casar(`(?:n?[oa]s |d[oa]s )?ultim[oa]s ${N} anos`, ([x], i) => duracao(valor(x), i));
      casar(`(?:na |da )?ultima decada`, (_, i) => duracao(10, i));
      casar('(?:n?as? |d?as? )?decadas? de (\\d{2}|\\d{4})|(?:n?os )?anos (\\d0)', ([a, b], i) => {
        const x = Number(a || b);
        const comeco = x > 99 ? x : x < 30 ? 2000 + x : 1900 + x;
        ponto(comeco, i);
        ponto(comeco + 9, i);
      });
      // "Faz um ano a ano" pede a série, não o ano passado.
      casar(`(?:ha|faz) ${N} anos?(?: atras)?(?! a(?:pos)? ano)`, ([x], i) => ponto(anoCorrente - valor(x), i));
      casar(`${N} anos? atras`, ([x], i) => ponto(anoCorrente - valor(x), i));
      casar('(?:n?o )?ano passado|(?:n?o )?ultimo ano (?:fechado|completo|encerrado)', (_, i) => ponto(anoCorrente - 1, i));
      casar('(?:n?o )?ano retrasado', (_, i) => ponto(anoCorrente - 2, i));
      casar('n?este ano|(?:n?o )?ano (?:atual|corrente)', (_, i) => ponto(anoCorrente, i));
      casar('hoje(?: em dia)?|agora|atual|atuais|atualmente|atualizad[oa]s?|no momento|(?:o |a )?mais recentes?'
        + '|ultim[oa] (?:ano|dado|estimativa|numero|periodo|valor)(?: (?:disponivel|publicad[oa]|divulgad[oa]|da serie))?', (_, i) => ponto(null, i));
      const ANO = '(1[5-9]\\d\\d|2[01]\\d\\d)';
      casar(`(?:de |do ano de )?${ANO} em diante|(?:de )?${ANO} p(?:a)?ra ca`, ([a, b], i) => { ponto(Number(a || b), i); tempo.aberto = 'fim'; });
      casar(`desde (?:o ano (?:de )?|de )?${ANO}|a partir (?:do ano )?de ${ANO}`, ([a, b], i) => { ponto(Number(a || b), i); tempo.aberto = 'fim'; });
      casar(`(?:depois de|apos) ${ANO}`, ([a], i) => { ponto(Number(a) + 1, i); tempo.aberto = 'fim'; });
      casar(`antes de ${ANO}`, ([a], i) => { ponto(Number(a) - 1, i, true); tempo.aberto = 'comeco'; });
      casar(`ate (?:o ano (?:de )?)?${ANO}`, ([a], i) => { ponto(Number(a), i, true); tempo.aberto = 'comeco'; });
      casar(ANO, ([a], i) => ponto(Number(a), i));
      // "de 2018 até hoje", "do começo ao fim": o "até" que sobrou ao lado de uma data.
      casar('ate(?: o| a)?', (_, i, k) => {
        for (const p of tempo.pontos) if (p.i === i + k) {
          p.fim = true;
          tempo.aberto = 'comeco';
        }
      });

      // ---- palavras e expressões dos dicionários
      const classes = {};
      const anotar = (i, k, classe, detalhe) => { marcar(i, k, classe, detalhe); (classes[classe] ||= []).push({ i, k, detalhe, escrito: escrito(i, k) }); };
      if (t(0) === 'como' && /^(esta|evoluiu|variou|mudou|cresceu)$/.test(t(1))) anotar(0, 1, 'ligacao');
      if (t(0) === 'quem' && /^(tem|tinha) (mais|menos)$/.test(trecho(1, 2))) anotar(0, 1, 'ligacao');
      // Só o catálogo com as séries do PIB ganha este vocabulário. "Por habitante" junto de PIB
      // é parte da métrica, não um segundo pedido sobre população.
      if (temPib) {
        const porPessoa = 'per capita|por (?:habitante|pessoa|morador)';
        localizar(`(?:pib|p i b|produto interno bruto)(?: municipal)?(?: (${porPessoa}))?`,
          ([por], i, k) => anotar(i, k, 'pib', por ? 'pib_per_capita' : 'pib'));
        localizar('economia', (_, i, k) => anotar(i, k, 'economia'));
        if (classes.pib || classes.economia) {
          palavras.forEach((p, i) => {
            if (!uso[i] && Object.hasOwn(UFS, p.t.toUpperCase())) anotar(i, 1, 'recorte', 'territorio');
          });
          localizar('mais alto|mais baixo|mais rico|mais rica', (_, i, k) => anotar(i, k, 'recorte', 'ranking'));
        }
        if (classes.pib) {
          const primeira = classes.pib[0].i;
          localizar(porPessoa, (_, i, k) => {
            // "PIB de Recife por habitante" e "PIB total e per capita".
            // Em "PIB de Natal e Recife por habitante" a ligação une as cidades.
            const antes = lugares.filter((x) => x.i < i);
            const ultima = antes.at(-1);
            const emLista = antes.length > 1 && ultima.i + ultima.k === i && t(i) === 'por'
              && palavras.slice(antes[0].i, ultima.i).every((p, j) => uso[antes[0].i + j]?.classe === 'municipio' || LIGA.has(p.t));
            const de = emLista ? ultima.i : Math.min(i, primeira);
            const entre = palavras.slice(de, Math.max(i, primeira));
            const separado = entre.some((p) => LIGA.has(p.t) || p.t === 'ao') || palavras.some((p) => p.t === 'total');
            if (classes.pib.length === 1 && !separado) classes.pib[0].detalhe = 'pib_per_capita';
            anotar(i, k, 'pib', 'pib_per_capita');
          });
          localizar('total', (_, i, k) => {
            if (!/^(populacao|habitantes|moradores)$/.test(t(i - 1))) anotar(i, k, 'pib', 'pib');
          });
          // Em "reais atualizados", o adjetivo especifica a moeda, não a data da série.
          localizar('reais|precos|valores|moeda', (_, i, k) => {
            if (palavras.slice(i + 1).some((p) => /^(?:atuais|atual|atualizad[oa]s?|constantes?)$/.test(p.t))) anotar(i, k, 'recorte', 'inflacao');
          });
          // Em "reais de 2020", o ano indica a base da correção monetária.
          localizar('(?:reais|valores|precos|moeda) (?:do ano(?: de)?|de|dos?|das?|deste|desse|daquele)', (_, i, k) => {
            if (uso[i + k]?.classe === 'tempo') anotar(i, k, 'recorte', 'inflacao');
          });
          localizar('precos correntes|valores correntes|nominal|em reais', (_, i, k) => anotar(i, k, 'ligacao'));
          localizar('inflacao|deflacionad[oa]s?|corrigid[oa]s?|precos constantes|valores constantes|real', (_, i, k) => anotar(i, k, 'recorte', 'inflacao'));
          localizar('setor|setores|setorial|atividade economica|atividades economicas|industria|agricultura|agropecuaria|servicos|comercio|valor adicionado',
            (_, i, k) => anotar(i, k, 'recorte', 'setor'));
        }
      }
      for (const x of expressoes) {
        for (let i = 0; i + x.partes.length <= palavras.length; i += 1) {
          if (x.partes.every((p, j) => !uso[i + j] && t(i + j) === p)) anotar(i, x.partes.length, x.classe, x.detalhe);
        }
      }
      palavras.forEach((p, i) => {
        const c = !uso[i] && CLASSES.get(p.t);
        if (c && !(PEDIDO.has(p.t) && uso[i - 1] && uso[i - 1].classe === 'populacao')) anotar(i, 1, c.classe, c.detalhe);
      });

      // ---- grafia: o que sobrou pode ser uma palavra ou um município com uma letra errada
      const sobrou = () => palavras.map((_, i) => i).filter((i) => !uso[i]);
      for (const i of sobrou()) {
        if (uso[i]) continue;
        let achado = null;
        // A janela mais comprida primeiro, com a palavra que sobrou e as vizinhas que não são tempo nem "população".
        for (let k = Math.min(maisLongo, palavras.length); k > 0 && !achado; k -= 1) {
          for (let de = Math.max(0, i - k + 1); de <= i && de + k <= palavras.length && !achado; de += 1) {
            const usos = uso.slice(de, de + k);
            if (usos.some((u) => u && ['tempo', 'populacao', 'pib', 'economia'].includes(u.classe))) continue;
            const janela = trecho(de, k);
            if (janela.length < 4 || /\d/.test(janela)) continue;
            const parecidos = nomes.filter((n) => quaseIgual(janela, n) && n.split(' ').length === k);
            // "Cachoeiro" está a uma letra de Cachoeira (BA), mas também é o começo de Cachoeiro de Itapemirim (ES).
            const maiores = parecidos.length ? nomes.filter((n) => n.startsWith(`${janela} `)) : [];
            if (parecidos.length) achado = { de, k, janela, parecidos: [...parecidos, ...maiores] };
          }
        }
        const palavra = t(i).length >= 5 && !/\d/.test(t(i)) ? LONGAS.find((p) => quaseIgual(t(i), p)) : null;
        if (palavra && !(achado && achado.k > 1)) {
          const c = CLASSES.get(palavra);
          // Perto de uma palavra e de um município ao mesmo tempo: não dá para saber.
          if (!achado || c.classe === 'tema' || c.classe === 'recorte') { anotar(i, 1, c.classe, c.detalhe); continue; }
        }
        if (!achado || (palavra && achado.k === 1)) continue;
        // O que estava dentro do nome não era outra coisa: nem outro município, nem a UF, nem a palavra "norte".
        const dentro = (x) => x.i < achado.de + achado.k && x.i + x.k > achado.de;
        for (const grupo of [lugares, estados, ...Object.values(classes)]) for (let j = grupo.length - 1; j >= 0; j -= 1) if (dentro(grupo[j])) grupo.splice(j, 1);
        for (const classe of Object.keys(classes)) if (!classes[classe].length) delete classes[classe];
        const todos = [...new Set(achado.parecidos.flatMap((n) => porNome.get(n)))];
        const uf = ufDepois(achado.de + achado.k, todos);
        const fim = uf ? uf.fim : achado.de + achado.k;
        const escolhido = achado.parecidos.length === 1 ? achado.parecidos[0] : null;
        // Uma letra a mais ou a menos no fim, ou um nome curto, pode ser outro lugar: Paris não é Parisi (SP), nem Luanda é
        // Loanda (PR). A tela pergunta.
        const seguro = escolhido && escolhido.length >= 7 && !escolhido.startsWith(achado.janela) && !achado.janela.startsWith(escolhido);
        lugares.push({ i: achado.de, k: fim - achado.de, chave: escolhido, escrito: escrito(achado.de, achado.k), uf, explicito: comecaPorCidade(achado.de),
          candidatos: uf && !uf.errada ? todos.filter((m) => m.uf === uf.uf) : todos, grafia: true, seguro: Boolean(seguro || (uf && !uf.errada)) });
        marcar(achado.de, fim - achado.de, 'municipio');
      }
      lugares.sort((a, b) => a.i - b.i);
      return { palavras, uso, t, lugares, estados, tempo, classes, sobrou: sobrou(), escrito };
    };

    // ------------------------------------------------ decisão

    const periodo = (l, primeiro, ultimo) => {
      const { aberto, n } = l.tempo;
      // "Hoje" é a última publicação de cada série; "este ano" é o ano da pergunta.
      const pontos = l.tempo.pontos.map((p) => ({ ...p, ano: p.ano ?? ultimo }));
      const evolucao = Boolean(l.classes.evolucao);
      const crescimento = Boolean(l.classes.crescimento);
      const anos = pontos.map((p) => p.ano);
      if (n) {
        const ate = (pontos.find((p) => p.fim) || { ano: ultimo }).ano;
        const de = ate - n + 1;
        // "Últimos 5 anos até 2020 até 2021": um ano que não é ponta do intervalo pede outro período.
        if (pontos.some((p) => p.ano !== ate && (p.fim || p.ano !== de))) return { de: primeiro, ate: ultimo, conflito: true };
        return { de, ate, dito: true, umAnoSo: n === 1 && (evolucao || crescimento) };
      }
      if (!anos.length) return evolucao || crescimento ? { de: primeiro, ate: ultimo } : { de: ultimo, ate: ultimo };
      const [menor, maior] = [Math.min(...anos), Math.max(...anos)];
      if (anos.length === 1 && aberto === 'fim') return { de: menor, ate: ultimo, dito: true };
      if (anos.length === 1 && aberto === 'comeco') return { de: primeiro, ate: maior, dito: true };
      return { de: menor, ate: maior, dito: true, umAnoSo: menor === maior && (evolucao || crescimento) };
    };

    const TEXTO_DO_RECORTE = {
      inflacao: 'O PIB e o PIB per capita estão a preços correntes, sem correção pela inflação.',
      setor: 'A consulta mostra o PIB do município, sem divisão por setor de atividade.',
      ranking: 'A consulta não faz ranking nem procura o maior ou o menor. Ela compara os municípios que você disser, até 10 de uma vez.',
      territorio: 'A consulta é por município. Estado, região e o Brasil inteiro ainda não estão nela.',
      dentro: 'O menor recorte da consulta é o município: não há dado por bairro nem por distrito.',
      perfil: 'A estimativa é do total de moradores. Ela não separa por sexo, idade, cor nem área urbana e rural.',
      conta: 'A consulta mostra os números como o IBGE publica, sem soma, média, densidade nem porcentagem.',
      futuro: 'A consulta mostra apenas dados que o IBGE já publicou, sem previsões.',
      mes: 'A estimativa de população é uma por ano: não há dado por mês nem por dia.',
      censo: 'O Censo 2022 está na página de cada município. Para a população, a busca mostra as estimativas anuais.',
      grafico: 'Os gráficos da consulta são linha e barras, sempre com a tabela.',
    };

    const exemplo = 'Escreva o município e o que quer saber, como "população de Santos em 2020".';
    const interpretar = (texto) => {
      const limpo = String(texto || '').trim();
      if (!limpo) return recusa('nao_entendida', exemplo);
      if (limpo.length > MAXIMO) return recusa('nao_entendida', `A pergunta passou de ${MAXIMO} caracteres. ${exemplo}`);
      const l = ler(limpo);
      const c = l.classes;
      const pedidas = [...new Set((c.pib || []).map((x) => x.detalhe))];
      if (c.populacao) pedidas.push(POP);
      if (c.economia && !c.pib) pedidas.push(...PIB);

      const anos = l.tempo.pontos.map((p) => p.i);
      const metricas = [...(c.pib || []), ...(c.populacao || [])];
      if (l.tempo.n) anos.push(l.tempo.indiceDuracao);
      const periodosDistintos = metricas.some((m) => m.i > Math.min(...anos) && m.i < Math.max(...anos));
      const entreCidades = l.lugares.length > 1 && l.lugares.some((x) => x.i > Math.min(...anos) && x.i < Math.max(...anos));
      if (c.pib && (entreCidades || (periodosDistintos && c.pib.length > 1 && pedidas.length === 1))) {
        return recusa('recorte_nao_suportado', 'Uma consulta tem um período só para todos os municípios. Pergunte um de cada vez.');
      }
      const cidades = l.lugares.map((x) => x.i);
      if (pedidas.length > 1 && metricas.some((m) => m.i > Math.min(...cidades) && m.i < Math.max(...cidades))) {
        return duvida('varias_metricas', 'Peça cada métrica com seu município em um painel separado.');
      }
      if (pedidas.length > 1 && periodosDistintos) {
        return duvida('varias_metricas', 'Cada painel usa uma métrica e um período. Pergunte por uma métrica de cada vez.');
      }
      if (pedidas.length === 1) return decidir(l, pedidas[0]);

      // A mesma pergunta pode dar períodos diferentes. Cada opção passa pela validação com a sua ficha.
      const candidatas = pedidas.length ? pedidas : [POP, ...PIB.filter(publicada)];
      const respostas = candidatas.map((id) => decidir(l, id));
      const validas = respostas.filter((r) => r.tipo !== 'sem_resposta');
      if (!validas.length) return respostas[0];
      const opcoes = validas.flatMap((r) => r.ok ? [sugerir(r.painel)] : r.opcoes);
      if (!opcoes.length) return validas[0];
      const varias = c.populacao || c.pib;
      const faltou = respostas.flatMap((r, i) => r.tipo === 'sem_resposta' ? [catalogo.metricas[candidatas[i]]?.rotulo] : []).filter(Boolean);
      const aviso = faltou.length ? ` Sem dados disponíveis para esta consulta em ${juntar(faltou)}.` : '';
      const rotulos = candidatas.map((id) => catalogo.metricas[id]?.rotulo).filter(Boolean);
      const locais = juntar(l.lugares.map((x) => x.escrito));
      if (!temPib) return duvida('falta_metrica', `O que você quer saber de ${locais}? A busca responde sobre população:`, opcoes);
      const pedido = varias ? 'Cada painel mostra uma métrica. Qual você quer ver?' : `O que você quer saber de ${locais}?`;
      return duvida(varias ? 'varias_metricas' : 'falta_metrica', `${pedido} As métricas são ${juntar(rotulos)}.${aviso}`, opcoes);
    };

    const decidir = (l, id) => {
      const c = l.classes;
      const metrica = catalogo.metricas[id];
      const coletados = publicada(id)?.anos.coletados;
      if (!coletados?.length) return recusa('indisponivel', 'Não foi possível saber quais anos estão publicados. Recarregue a página em alguns minutos.');
      const [primeiro, ultimo] = [coletados[0], coletados[coletados.length - 1]];
      const painelDe = (codigos, tempo, pedido) => {
        const grafico = pedido || (tempo.de !== tempo.ate ? 'linha' : codigos.length === 1 ? 'numero' : 'barras');
        return { metrica: id, territorio: { municipios: codigos }, filtros: {}, detalhar: [], periodo: { de: String(tempo.de), ate: String(tempo.ate) }, grafico };
      };
      const opcao = (codigos, tempo, pedido) => {
        const v = E.validar(catalogo, painelDe(codigos, tempo, pedido));
        return v.ok ? sugerir(v.painel) : null;
      };
      const serie = { de: primeiro, ate: ultimo };
      const certo = (lugar) => lugar.candidatos.length === 1 && !(lugar.uf && lugar.uf.errada) && (!lugar.grafia || lugar.seguro);
      const codigosCertos = [...new Set(l.lugares.filter(certo).map((x) => x.candidatos[0].codigo))].slice(0, E.LIMITES.municipios);
      // O que dá para ver no lugar do que foi pedido: a série dos municípios que a pergunta cita sem dúvida.
      const noLugar = codigosCertos.length ? [opcao(codigosCertos, serie)] : [];
      const nada = temPib ? 'A busca responde sobre população estimada, PIB e PIB per capita por município.'
        : `${metrica.rotulo} por município, de ${primeiro} a ${ultimo}, é o que a busca responde hoje.`;

      if (temPib && c.tema?.some((x) => /^(renda|salario|riqueza)s?$/.test(l.t(x.i)))) {
        return recusa('nao_e_pib', 'O PIB per capita é o PIB dividido pela população. Ele não mede a renda, o salário nem a riqueza das pessoas.');
      }
      if (c.tema) {
        const tema = c.tema[0].detalhe;
        const nomeDoTema = (catalogo.temas || {})[tema];
        if (temPib && tema === 'economia') return recusa('tema_nao_publicado',
          `Não há dados sobre "${c.tema[0].escrito}" na consulta. As métricas de economia são PIB e PIB per capita a preços correntes.`, [], { tema });
        return recusa('tema_nao_publicado', `${nomeDoTema ? `O tema ${nomeDoTema} ainda não está na consulta` : 'Esse dado não está no site'} (li "${c.tema[0].escrito}"). ${nada}`, noLugar, { tema });
      }
      // Na população, "qual é maior" com dois municípios pede comparação. Para PIB, a busca não indica o maior.
      const varios = l.lugares.length > 1;
      const recortes = (c.recorte || []).filter((x) => !(varios && ((!c.pib && !c.economia && x.detalhe === 'ranking') || ['cidades', 'municipios'].includes(l.t(x.i)))));
      if (c.fora && !((c.pib || c.economia) && recortes.length)) {
        return recusa('fora_do_escopo', `Essa pergunta não tem resposta nos dados do site (li "${c.fora[0].escrito}"). ${nada}`, noLugar);
      }
      const estadoSolto = l.estados.filter((e) => !l.lugares.some((x) => {
        if (x.candidatos.length < 2 || !x.candidatos.some((m) => m.uf === e.uf)) return false;
        const entre = l.palavras.slice(Math.min(e.i + e.k, x.i + x.k), Math.max(e.i, x.i));
        return id === POP || !entre.some((p) => LIGA.has(p.t));
      }));
      if (recortes.length || estadoSolto.length) {
        const tipo = recortes.length ? recortes[0].detalhe : 'territorio';
        const li = recortes.length ? recortes[0].escrito : l.escrito(estadoSolto[0].i, estadoSolto[0].k);
        const sobrePib = { mes: 'A série do PIB é anual.', perfil: 'O PIB do município não separa grupos da população.' };
        const mensagem = (id !== POP && sobrePib[tipo]) || TEXTO_DO_RECORTE[tipo];
        return recusa('recorte_nao_suportado', `${mensagem} (Li "${li}".)`, noLugar);
      }

      // ---- palavras que sobraram
      if (l.sobrou.length) {
        const i = l.sobrou[0];
        let k = 1;
        while (l.sobrou.includes(i + k)) k += 1;
        const escrito = l.escrito(i, k);
        const comLugar = l.lugares.length > 0;
        const parecidos = municipios.length && !comLugar && /[a-z]{3}/.test(l.t(i)) ? nomes.filter((n) => n.startsWith(l.palavras.slice(i, i + k).map((p) => p.t).join(' '))).flatMap((n) => porNome.get(n)).slice(0, 8) : [];
        const tempo = periodo(l, primeiro, ultimo);
        if (!comLugar && !/\d/.test(escrito) && (c.populacao || c.pib || ['de', 'em', 'do', 'da'].includes(l.t(i - 1)))) {
          return recusa('municipio_desconhecido', `Não achei "${escrito}" na lista de municípios do IBGE. Confira a grafia, ou escolha pelo nome no campo de município.`,
            tempo.de >= primeiro && tempo.ate <= ultimo ? parecidos.map((m) => opcao([m.codigo], tempo, null)) : []);
        }
        return recusa('nao_entendida', `Não entendi "${escrito}", e isso pode mudar a resposta. ${exemplo}`, noLugar);
      }

      // ---- quando
      // Não preencha o espaço entre dois intervalos de PIB, como "2010 a 2011 e 2020 a 2021".
      const pontos = l.tempo.pontos;
      const fim = pontos.find((p) => p.fim);
      const inicio = pontos.find((p) => !p.fim);
      const invertido = fim && inicio && (fim.ano ?? ultimo) < (inicio.ano ?? ultimo);
      const datas = pontos.map((p) => p.i);
      if (l.tempo.n) datas.push(l.tempo.indiceDuracao);
      const entreDatas = l.palavras.slice(Math.min(...datas), Math.max(...datas));
      const alternativos = entreDatas.some((p) => p.t === 'ou');
      const isolados = pontos.length === 2 && l.palavras.some((p) => ['apenas', 'somente', 'so'].includes(p.t))
        && !fim && !entreDatas.some((p) => p.t === 'a');
      const mesmaPonta = pontos.length > 1 && (pontos.every((p) => p.fim) || pontos.every((p) => ['desde', 'depois', 'apos', 'a'].includes(l.t(p.i))));
      if (id !== POP && (l.tempo.varias || pontos.length > 2 || invertido || alternativos || isolados || mesmaPonta)) {
        return recusa('recorte_nao_suportado', 'A consulta mostra um intervalo contínuo por painel. Pergunte por um período de cada vez.');
      }
      const vago = c.vago && !l.tempo.pontos.length && !l.tempo.n;
      const quando = vago ? serie : periodo(l, primeiro, ultimo);
      if (c.vago && !vago) return duvida('periodo_vago', `Não entendi o período: li "${c.vago[0].escrito}" junto com um ano. Diga só o ano ou o intervalo.`);
      if (quando.conflito) return duvida('periodo_vago', `Não entendi o período: "últimos ${l.tempo.n} anos" não combina com outro ano da pergunta. Diga só o ano ou o intervalo.`);
      if (!vago && (quando.de < primeiro || quando.ate > ultimo || quando.de > quando.ate)) {
        const [de, ate] = [Math.max(quando.de, primeiro), Math.min(quando.ate, ultimo)];
        return recusa('ano_fora_da_serie', `A série vai de ${primeiro} a ${ultimo}. ${quando.de === quando.ate ? `Não há ${metrica.termo || 'estimativa'} de ${quando.de} no site.` : 'O período pedido passa dela.'}`,
          codigosCertos.length ? [de <= ate && quando.de !== quando.ate ? opcao(codigosCertos, { de, ate }) : null, opcao(codigosCertos, serie)] : []);
      }
      // Dois municípios, cada um com o seu ano: uma consulta tem um período só.
      const [primeiroAno, ultimoAno] = [Math.min(...l.tempo.pontos.map((p) => p.i)), Math.max(...l.tempo.pontos.map((p) => p.i))];
      if (l.tempo.pontos.length > 1 && l.lugares.some((x) => x.i > primeiroAno && x.i < ultimoAno)) {
        return recusa('recorte_nao_suportado', 'Uma consulta tem um período só para todos os municípios. Pergunte um de cada vez e compare em outro painel.', noLugar);
      }

      // "Pessoas de Santos que moram em Campinas" não é comparar as duas: entre um município e outro precisa haver vírgula,
      // "e", "ou", "com" ou parecido, e nenhum "moram".
      const soltos = l.lugares.findIndex((x, k) => {
        if (!k) return false;
        const antes = l.lugares[k - 1];
        const meio = l.palavras.slice(antes.i + antes.k, x.i + 1);
        const ligados = meio.slice(0, -1).some((p) => LIGA.has(p.t)) || meio.some((p) => /[,;/&:+-]/.test(p.antes));
        return !ligados || meio.some((p) => /^(mora|vive|viv|resid|habitam|habitav)/.test(p.t) && !p.t.startsWith('morador'));
      });
      if (soltos > 0) {
        const [a, b] = [l.lugares[soltos - 1].escrito, l.lugares[soltos].escrito];
        return recusa('nao_entendida', `Não entendi a relação entre ${a} e ${b}. Para comparar, escreva "${id === POP ? 'população' : metrica.rotulo} de ${a} e ${b}".`, noLugar);
      }

      // ---- onde
      if (!l.lugares.length) {
        if (!c.populacao && !c.pib && !c.economia && !l.tempo.pontos.length && !c.evolucao && !c.crescimento && !c.sem_municipio) return recusa('nao_entendida', `Não entendi o que você quer saber. ${exemplo}`);
        return duvida('falta_municipio', `De qual município? ${exemplo}`);
      }
      const errada = l.lugares.find((x) => x.uf && x.uf.errada);
      if (errada) {
        return recusa('municipio_desconhecido', `Não há ${errada.escrito} em ${errada.uf.uf}. ${errada.candidatos.length === 1 ? 'Há este:' : 'Há estes:'}`,
          l.lugares.length === 1 ? errada.candidatos.map((m) => opcao([m.codigo], quando)) : []);
      }
      // A tabela acompanha todo gráfico: "tabela e barras" é barras.
      const graficos = [...new Set((c.grafico || []).map((g) => g.detalhe))].filter((g, _, todos) => g !== 'tabela' || todos.length === 1);
      const pedido = graficos[0] || null;
      // De cada lugar, os municípios possíveis e por que há mais de um.
      const lugares = l.lugares.map((x) => {
        let candidatos = x.candidatos;
        const doEstado = candidatos.length > 1 && l.estados.length === 1 ? candidatos.filter((m) => m.uf === l.estados[0].uf) : [];
        if (doEstado.length === 1) candidatos = doEstado;
        const estadoTambem = !x.uf && !x.explicito && x.chave && UF_PELO_NOME.has(x.chave);
        const comum = !x.uf && !doEstado.length && !x.explicito && x.chave && comecados(x.chave) > PREFIXO_COMUM;
        return { ...x, candidatos, porque: estadoTambem ? 'municipio_ou_estado' : candidatos.length > 1 ? (x.grafia && !x.chave ? 'grafia' : 'homonimo') : comum ? 'homonimo' : x.grafia && !x.seguro ? 'grafia' : null, comum };
      });
      // "Santos, São Paulo e Campinas": o São Paulo do meio é a UF de Santos ou mais um município?
      const entreVirgulas = lugares.find((x) => x.uf && x.uf.talvezMunicipio && lugares.length > 1);

      // Toda combinação dos municípios possíveis, sem repetir e até um tamanho que caiba na tela.
      let combinacoes = [[]];
      for (const x of lugares) {
        combinacoes = combinacoes.flatMap((comb) => x.candidatos.map((m) => (comb.includes(m.codigo) ? comb : [...comb, m.codigo]))).slice(0, 12);
      }
      if (entreVirgulas) {
        const outros = porNome.get(entreVirgulas.uf.talvezMunicipio);
        combinacoes = [...combinacoes, ...combinacoes.map((comb) => [...comb, outros[0].codigo])];
      }
      if (combinacoes[0].length > E.LIMITES.municipios) return recusa('recorte_nao_suportado', `A consulta compara até ${E.LIMITES.municipios} municípios por painel.`);

      // O ano sem estimativa vem antes de perguntar qual município: nenhum deles teria resposta.
      const v = E.validar(catalogo, painelDe(combinacoes[0], quando, pedido));
      if (!v.ok) {
        const motivo = { periodo_sem_dado: 'ano_sem_estimativa', periodo_indisponivel: 'ano_fora_da_serie' }[v.motivo] || 'indisponivel';
        return recusa(motivo, v.mensagem, codigosCertos.length ? [opcao(codigosCertos, serie)] : []);
      }
      const opcoes = combinacoes.map((comb) => opcao(comb, quando, pedido));
      const incertos = lugares.filter((x) => x.porque);

      if (vago) return duvida('periodo_vago', `Qual período? Li "${c.vago[0].escrito}". A série vai de ${primeiro} a ${ultimo}:`, opcoes);
      if (entreVirgulas) return duvida('municipio_ou_estado', `${UF_PELO_NOME.has(entreVirgulas.uf.talvezMunicipio) ? 'O nome depois da vírgula' : 'O segundo nome'} é a UF ou mais um município?`, opcoes);
      if (graficos.length > 1) return duvida('grafico', 'Um painel tem um gráfico só. Qual deles?', combinacoes.length === 1 ? graficos.map((g) => opcao(combinacoes[0], quando, g)) : opcoes);
      if (incertos.length) {
        const x = incertos[0];
        const n = x.candidatos.length;
        const mensagem = {
          municipio_ou_estado: `${x.escrito} é nome de estado e de município, e a consulta só tem municípios. ${n === 1 ? 'É este?' : 'É um destes?'}`,
          grafia: `Não achei "${x.escrito}" na lista do IBGE. ${n === 1 ? 'É este?' : 'É um destes?'}`,
          homonimo: x.comum ? `Muitos municípios começam com ${x.escrito}. Se não for ${n === 1 ? 'este' : 'um destes'}, escreva o nome completo:`
            : `Há ${n} municípios chamados ${x.candidatos[0].nome}. Qual deles?`,
        }[x.porque];
        return duvida(x.porque, mensagem, opcoes);
      }
      // "Quanto cresceu em 2020" precisa de dois anos, e a pergunta só deu um.
      if (quando.umAnoSo) {
        return duvida('periodo_vago', `Para ver a mudança, a consulta precisa de mais de um ano, e a pergunta só diz ${quando.de}.`,
          [quando.de > primeiro ? opcao(combinacoes[0], { de: quando.de - 1, ate: quando.de }) : null, quando.de < ultimo ? opcao(combinacoes[0], { de: quando.de, ate: ultimo }) : null]);
      }

      const lidos = lugares.map((x) => (x.grafia ? `${nome(x.candidatos[0])}, que você escreveu "${x.escrito}"` : nome(x.candidatos[0])));
      const semAno = !quando.dito && quando.de === quando.ate;
      return { ok: true, painel: v.painel,
        explicacao: `Entendi: ${id === POP ? metrica.rotulo.toLowerCase() : metrica.rotulo} de ${juntar(lidos)}, ${quando.de === quando.ate ? `em ${quando.de}` : `de ${quando.de} a ${quando.ate}`}${semAno ? ', o ano mais recente, porque a pergunta não diz outro' : ''}.` };
    };
    return { interpretar };
  };

  return { preparar };
})();

if (typeof module !== 'undefined') module.exports = Pergunta;
