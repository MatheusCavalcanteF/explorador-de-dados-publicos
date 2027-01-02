// Página de consulta. O estado vem do endereço, depois do "#". A especificação (especificacao.js) valida cada
// painel no catálogo embutido na página, com a cobertura da ficha publicada ao lado da série; o leitor
// (leitor.js) lê o Parquet; a consulta de modelo escolhe linhas, sem somar nem juntar; e a tela desenha
// número, linha, barras ou tabela, sempre com a tabela equivalente, as ressalvas e a fonte.
// A parte sem tela (Consulta) roda nos testes, no Node e sem rede; a parte com tela, só no navegador.

const Consulta = (() => {
  const E = typeof Especificacao !== 'undefined' ? Especificacao : require('./especificacao.js');

  // Como a métrica chama o que o IBGE publica: a população é estimativa, e o PIB, valor.
  const termo = (metrica) => metrica.termo || 'estimativa';
  // A PPM separa o zero escrito do sinal "-" e de cada motivo para o IBGE não publicar um número.
  const SINAIS = { '-': 'zero_declarado', '..': 'nao_se_aplica', '...': 'indisponivel', X: 'sigilo' };
  const ESTADOS = {
    zero_arredondado: '0 (arredondado)',
    zero_declarado: 'zero declarado (-)',
    nao_se_aplica: 'não se aplica (..)',
    indisponivel: 'indisponível (...)',
    sigilo: 'sigilo (X)',
    ausente: 'fora do levantamento',
    sem_cadastro: 'sem linha no CNES nesta posição',
    sem_eleicao: 'sem eleição no município',
    ausente_tse: 'município fora da coleta do TSE',
    // As das escolas municipais. Zero é um valor da tabela; estas são as razões de não haver número.
    sem_rede_municipal: 'sem rede municipal na tabela do ano',
    municipio_ausente: 'município fora da tabela do ano',
    tabela_retida: 'tabela do ano não publicada neste site',
    lacuna_anual: 'Censo Escolar do ano não está neste site',
  };
  const DO_ANO_INTEIRO = ['tabela_retida', 'lacuna_anual'];
  const situacao = (metrica, s) => ({
    valor: `${termo(metrica)} do ${metrica.base === 'tse_resultados' ? 'TSE' : metrica.base === 'ms_cnes' ? 'CNES' : metrica.base === 'inep_censo_escolar' ? 'Inep' : 'IBGE'}`,
    sem_estimativa: `sem ${termo(metrica)} do IBGE para o município no ano`,
    sem_dado: `sem ${termo(metrica)} do IBGE no ano`,
    fora_da_cobertura: 'ano depois do último coletado',
  })[s] || ESTADOS[s];
  // O que a célula da tabela diz quando não há número. Ausência nunca é zero.
  const naCelula = (metrica, s) => ESTADOS[s] || ({ sem_estimativa: `sem ${termo(metrica)}`, sem_dado: 'sem dado no ano', fora_da_cobertura: 'ainda sem dado' })[s];
  const NOME_DO_GRAFICO = { linha: 'linha', barras: 'barras', tabela: 'tabela', numero: 'número em destaque' };
  const DIVERGENTES = 'A ficha e o arquivo da série vieram de coletas diferentes, o que pode acontecer logo depois de '
    + 'uma publicação, enquanto o navegador guarda uma cópia antiga. Recarregue a página em alguns minutos.';

  const numero = (n) => Number(n).toLocaleString('pt-BR');
  // Dinheiro leva o "R$" em cada número, e não só na legenda; o espaço entre os dois não quebra a linha.
  const emReais = (metrica) => Boolean(metrica) && metrica.unidade === 'R$';
  const cifrao = (valor) => `${valor < 0 ? '\u2212' : ''}R$\u00a0`;
  const formatar = (metrica, valor) => {
    if (!emReais(metrica)) return numero(valor);
    const casas = { minimumFractionDigits: metrica.casas, maximumFractionDigits: metrica.casas };
    return cifrao(valor) + Math.abs(valor).toLocaleString('pt-BR', casas);
  };
  const unidadeDe = (metrica, valor) => metrica.unidade === 'eleitores' && valor === 1 ? 'eleitor' : (['escolas', 'estabelecimentos'].includes(metrica.unidade) && valor === 1 ? metrica.unidade.slice(0, -1) : metrica.unidade || '');
  const comUnidade = (metrica, valor) => (emReais(metrica) ? formatar(metrica, valor) : `${numero(valor)} ${unidadeDe(metrica, valor)}`.trim());
  // "Escolas com matrícula, em escolas" não diz nada: ali a unidade é o que se conta.
  const emUnidade = (metrica) => (['escolas', 'estabelecimentos', 'eleitores'].includes(metrica.unidade) ? `, número de ${metrica.unidade}` : `, em ${metrica.unidade || ''}`);
  const juntar = (lista) => (lista.length > 1 ? `${lista.slice(0, -1).join(', ')} e ${lista[lista.length - 1]}` : lista[0] || '');

  // Anos em trechos contínuos: [2013..2021, 2024..2026] vira "2013 a 2021 e 2024 a 2026".
  const faixas = (anos) => {
    const grupos = [];
    for (const ano of [...anos].sort((a, b) => a - b)) {
      const ultimo = grupos[grupos.length - 1];
      if (ultimo && ano === ultimo[1] + 1) ultimo[1] = ano;
      else grupos.push([ano, ano]);
    }
    return juntar(grupos.map(([de, ate]) => (de === ate ? String(de) : ate === de + 1 ? `${de} e ${ate}` : `${de} a ${ate}`)));
  };

  // Data e hora de Brasília (UTC−3 fixo desde 2019), como nas outras páginas do site.
  const dataHora = (iso) => {
    const d = new Date(Date.parse(iso) - 3 * 3600 * 1000);
    const p = (n) => String(n).padStart(2, '0');
    return `${p(d.getUTCDate())}/${p(d.getUTCMonth() + 1)}/${d.getUTCFullYear()}, ${p(d.getUTCHours())}:${p(d.getUTCMinutes())} (Brasília)`;
  };

  // ---------------------------------------------------------------- catálogo e ficha

  const todos = (catalogo) => [...(catalogo.cruzamentos || []), ...(catalogo.cruzamentos_da_origem || [])];
  const cruzamento = (catalogo, id) => todos(catalogo).find((c) => c.id === id) || null;
  // Por padrão a ficha fica ao lado do arquivo. A PPM usa o Parquet já publicado e tem a ficha em dados/consulta/.
  // As escolas municipais não têm um arquivo só: a ficha aponta para o Parquet de cada ano.
  const porAno = (c) => !c.arquivo && Boolean(c.ficha) && c.rede === 'municipal';
  const comFicha = (catalogo) => (catalogo.cruzamentos_da_origem || []).filter((c) => (c.anos && (c.arquivo || porAno(c)))
    || (c.tempo === 'dia' && c.arquivo && c.ficha));
  const enderecoDaFicha = (arquivo, ficha) => ficha || arquivo.replace(/\.parquet$/, '.json');
  // As métricas que a consulta mostra, na ordem do catálogo: a primeira é o padrão.
  const metricas = (catalogo) => comFicha(catalogo).flatMap((c) => c.metricas);
  const fichaDe = (fichas, id) => (fichas || []).find((f) => f && f.cruzamento === id) || null;
  // A coluna do valor é a que a ficha descreve além de código, ano e trecho comparável.
  const colunaDoValor = (ficha) => Object.keys(ficha.colunas || {}).find((k) => !['codigo', 'ano', 'comparavel_desde', 'rebanho', 'sinal'].includes(k));

  // A mesma abertura de link da tela e dos testes: a cobertura das fichas entra no catálogo, e cada painel é
  // validado. Sem ficha, a validação recusa (não sabe até onde a série vai).
  const abrir = (catalogo, fichas, texto) => E.abrir(E.comCobertura(catalogo, fichas || []), texto);
  const comCobertura = (catalogo, fichas) => E.comCobertura(catalogo, fichas || []);

  // ---------------------------------------------------------------- leitura e consulta de modelo

  const divergentes = () => ({ ok: false, motivo: 'arquivos_divergentes', mensagem: DIVERGENTES, tentarDeNovo: true });
  // Interrompe a leitura da série numa recusa, que segue no erro até a tela.
  const exigir = (r) => { if (!r.ok) throw Object.assign(new Error(r.mensagem), { recusa: r }); };
  const invalido = (oque) => exigir({ ok: false, motivo: 'arquivo_invalido', tentarDeNovo: true,
    mensagem: `O arquivo da série ${oque}. Por isso nenhum valor dele é mostrado.` });

  // Uma linha por município e ano. Na PPM, só há um sinal quando não há número.
  const indexar = (linhas, coluna, rebanho) => {
    const porCodigo = new Map();
    const comValor = new Map();
    const porPrefixo = new Map();
    const sinais = new Map();
    for (const l of linhas) {
      const ano = Number(l.ano);
      const valor = l[coluna] === null || l[coluna] === undefined ? null : Number(l[coluna]);
      if (rebanho) {
        if (l.rebanho !== rebanho || coluna !== 'cabecas' || typeof l.codigo !== 'string' || !/^[1-5]\d{6}$/.test(l.codigo)
          || !Number.isInteger(l.ano) || (l.cabecas === null ? typeof l.sinal !== 'string' || !Object.hasOwn(SINAIS, l.sinal)
            : l.sinal !== null || !Number.isSafeInteger(l.cabecas) || valor < 0)) invalido('traz uma linha inválida da PPM');
        if (!sinais.has(ano)) sinais.set(ano, {});
        const contagem = sinais.get(ano);
        if (l.sinal) contagem[l.sinal] = (contagem[l.sinal] || 0) + 1;
      }
      if (valor !== null && !Number.isFinite(valor)) invalido(`traz um valor que não é número para o município ${l.codigo} em ${ano}`);
      if (!porCodigo.has(l.codigo)) porCodigo.set(l.codigo, new Map());
      if (porCodigo.get(l.codigo).has(ano)) invalido(`repete o município ${l.codigo} em ${ano}`);
      porCodigo.get(l.codigo).set(ano, rebanho
        ? { valor, situacao: SINAIS[l.sinal] || (valor === 0 ? 'zero_arredondado' : 'valor'), comparavel: null }
        : { valor, comparavel: Number(l.comparavel_desde) });
      comValor.set(ano, (comValor.get(ano) || 0) + (valor === null ? 0 : 1));
      if (coluna === 'pib_per_capita_reais' && valor !== null) {
        const chave = `${ano}/${l.codigo.slice(0, 2)}`;
        porPrefixo.set(chave, (porPrefixo.get(chave) || 0) + 1);
      }
    }
    return { porCodigo, comValor, porPrefixo, rebanho, sinais };
  };

  // A PPM não tem a coluna comparavel_desde. Cada município começa um trecho próprio depois de uma lacuna.
  // Sem linha só é ausência se a ficha a declara. Uma linha perdida no caminho recusa o arquivo.
  const conferirRebanho = (indice, ficha, anos, nomes) => {
    const codigos = new Set(indice.porCodigo.keys());
    for (const [i, ano] of anos.entries()) {
      const f = ficha.anos[ano];
      const sinais = indice.sinais.get(ano);
      if ((i && ano !== anos[i - 1] + 1) || !f.sinais || !Array.isArray(f.ausentes) || f.coletado_em !== ficha.coletado_em
        || Object.keys(f.sinais).length !== Object.keys(sinais).length
        || Object.keys(sinais).some((s) => f.sinais[s] !== sinais[s])
        || Object.values(sinais).reduce((n, v) => n + v, 0) !== f.municipios_sem_valor) return divergentes();
      for (const codigo of f.ausentes) {
        if (typeof codigo !== 'string' || !/^[1-5]\d{6}$/.test(codigo) || (nomes && !nomes.has(codigo))
          || indice.porCodigo.get(codigo)?.has(ano)) return divergentes();
        codigos.add(codigo);
      }
    }
    if (nomes && [...nomes.keys()].some((codigo) => !codigos.has(codigo))) return divergentes();
    for (const ano of anos) {
      const f = ficha.anos[ano];
      if (f.municipios_com_valor + f.municipios_sem_valor + f.ausentes.length !== codigos.size
        || new Set(f.ausentes).size !== f.ausentes.length) return divergentes();
    }
    for (const codigo of codigos) {
      const linhas = indice.porCodigo.get(codigo) || new Map();
      indice.porCodigo.set(codigo, linhas);
      let desde = null;
      for (const ano of anos) {
        if (!linhas.has(ano)) linhas.set(ano, { valor: null, situacao: 'ausente', comparavel: null });
        const linha = linhas.get(ano);
        desde = linha.valor === null ? null : desde || ano;
        linha.comparavel = desde;
      }
    }
    return { ok: true };
  };

  // A ficha e o arquivo precisam ser da mesma coleta. Logo depois de uma publicação, o cache pode juntar um velho e
  // um novo, com os mesmos municípios e outros valores: quem os separa é o SHA-256 do Parquet, que a ficha traz.
  // Ficha sem os campos passa, e fica a conferência por contagem: além da cópia velha no cache, é a ficha de uma
  // série mantida no site de uma publicação anterior, e recusá-la tiraria a consulta do ar até a próxima coleta.
  // `subtle` só existe em contexto seguro (https ou localhost). Sem ele, num servidor local por http, resta o tamanho.
  const conferirArquivo = async (bytes, ficha, subtle) => {
    if (ficha.parquet_bytes !== undefined && bytes.byteLength !== ficha.parquet_bytes) return divergentes();
    if (ficha.parquet_sha256 === undefined || !subtle) return { ok: true };
    const resumo = new Uint8Array(await subtle.digest('SHA-256', bytes));
    const sha256 = [...resumo].map((b) => b.toString(16).padStart(2, '0')).join('');
    return sha256 === ficha.parquet_sha256 ? { ok: true } : divergentes();
  };

  // A conferência por contagem: os mesmos anos e, em cada um, o mesmo número de municípios com valor.
  const conferir = (indice, ficha, nomes) => {
    const doArquivo = [...indice.comValor.keys()].sort((a, b) => a - b);
    const daFicha = Object.keys(ficha.anos || {}).map(Number).sort((a, b) => a - b);
    const iguais = doArquivo.length === daFicha.length && doArquivo.every((ano, i) => ano === daFicha[i])
      && daFicha.every((ano) => indice.comValor.get(ano) === ficha.anos[ano].municipios_com_valor);
    if (!iguais) return divergentes();
    return indice.rebanho ? conferirRebanho(indice, ficha, daFicha, nomes) : { ok: true };
  };

  // Uma ficha de antes das referências ou com metadados incompatíveis ainda serve para
  // ler os valores municipais. A população e a cobertura só valem para a edição conferida.
  const referenciasDoPib = (ficha, codigos, anos, nomes, ufs, indice) => {
    const ref = ficha.referencias;
    if (ficha.metrica !== 'pib_per_capita' || ficha.supressao?.aplica !== false || ref?.edicao !== '2022–2023'
      || ref.unidade !== 'R$ por habitante' || typeof ref.metodo !== 'string' || !ref.metodo.trim()
      || typeof ficha.fonte?.valor_exato !== 'string' || !ficha.fonte.valor_exato.includes('/2022_2023/')
      || !/^[a-f0-9]{64}$/.test(ficha.parquet_sha256) || !ufs || !ref.ufs) return null;
    const prefixos = {};
    for (const codigo of codigos) {
      const prefixo = codigo.slice(0, 2);
      const uf = ufs[prefixo];
      if (typeof uf !== 'string' || (nomes?.has(codigo) && nomes.get(codigo).uf !== uf)) return null;
      prefixos[uf] = prefixo;
    }
    const origem = ficha.anos[anos[0]];
    if (!/^[a-f0-9]{64}$/.test(origem?.sha256)) return null;
    const conferidos = {};
    for (const ano of anos) {
      const dados = ref.anos?.[ano];
      const f = ficha.anos[ano];
      if (ano < 2010 || ano > 2023 || !dados?.territorios || f.url !== ficha.fonte.valor_exato || f.sha256 !== origem.sha256
        || f.coletado_em !== ficha.coletado_em || dados.ano_base !== Math.min(ano, 2022)
        || dados.populacao !== (ano < 2022 ? 'estimativa anual' : 'Censo')) return null;
      const territorios = {};
      for (const local of [...Object.keys(prefixos), 'BR']) {
        const prefixo = prefixos[local];
        const quantidade = local === 'BR' ? indice.comValor.get(ano) : indice.porPrefixo.get(`${ano}/${prefixo}`);
        const item = dados.territorios[local];
        if ((prefixo && ref.ufs[prefixo] !== local) || (item?.reais !== undefined && item.municipios !== quantidade)) {
          territorios[local] = { motivo: 'cobertura' };
        } else territorios[local] = item;
      }
      conferidos[ano] = { ...dados, territorios };
    }
    return { ...ref, ufs, anos: conferidos };
  };

  // A consulta de modelo: as linhas do cruzamento, para os municípios e os anos pedidos. Não soma, não junta e
  // não calcula: cada célula é uma linha do arquivo, ou a razão de não haver uma.
  const executar = (indice, consulta, c, ficha, nomes) => {
    if (consulta.tempo !== 'ano' || Object.keys(consulta.filtros).length || consulta.detalhar.length) {
      return { ok: false, motivo: 'sem_modelo', mensagem: 'Esta tela ainda não desenha consultas com filtros ou detalhes.' };
    }
    const codigos = consulta.territorio.municipios;
    if (c.eleicoes && nomes && (nomes.size !== indice.porCodigo.size || [...indice.porCodigo.keys()].some((codigo) =>
      nomes.get(codigo)?.uf !== UFS[codigo.slice(0, 2)]))) {
      return { ok: false, motivo: 'municipios_divergentes', tentarDeNovo: true,
        mensagem: 'A lista de municípios não confere com a ficha do TSE. Tente de novo para atualizar a lista.' };
    }
    const desconhecidos = codigos.filter((codigo) => !indice.porCodigo.has(codigo) || (c.rebanho && nomes && !nomes.has(codigo)));
    if (desconhecidos.length) {
      if (c.eleicoes && desconhecidos.some((codigo) => ficha.fora_da_dtb.includes(codigo))) {
        return { ok: false, motivo: 'municipio_desconhecido', codigos: desconhecidos,
          mensagem: `Código fora da divisão territorial atual: ${juntar(desconhecidos)}. Confira os municípios do link.` };
      }
      const um = desconhecidos.length === 1;
      return { ok: false, motivo: 'municipio_desconhecido', codigos: desconhecidos,
        mensagem: `${um ? 'O código' : 'Os códigos'} ${juntar(desconhecidos)} não ${um ? 'é' : 'são'} de nenhum município `
          + 'da lista do IBGE que o site usa. Confira o link ou escolha o município pelo nome.' };
    }
    const coletados = Object.keys(ficha.anos).map(Number).sort((a, b) => a - b);
    const ultimo = coletados[coletados.length - 1];
    const semDado = (c.anos && c.anos.sem_dado) || [];
    const anos = c.eleicoes ? anosComArquivo(consulta, ficha) : [];
    if (c.eleicoes && !anos.length) return divergentes();
    if (!c.eleicoes) for (let ano = Number(consulta.de); ano <= Number(consulta.ate); ano += 1) anos.push(ano);
    const celulas = {};
    for (const codigo of codigos) {
      const linhas = indice.porCodigo.get(codigo);
      celulas[codigo] = {};
      for (const ano of anos) {
        const linha = linhas.get(ano);
        if (linha) {
          celulas[codigo][ano] = { valor: linha.valor, situacao: linha.situacao || (linha.valor === null ? 'sem_estimativa' : 'valor'), comparavel: linha.comparavel };
        } else if (semDado.includes(ano)) celulas[codigo][ano] = { valor: null, situacao: 'sem_dado', comparavel: null };
        else if (ano > ultimo) celulas[codigo][ano] = { valor: null, situacao: 'fora_da_cobertura', comparavel: null };
        else return divergentes();
      }
    }
    const referencias = referenciasDoPib(ficha, codigos, coletados, nomes, c.ufs, indice);
    return { ok: true, anos, municipios: [...codigos], celulas, coletados: coletados.filter((a) => a >= anos[0] && a <= anos[anos.length - 1]),
      ...(referencias ? { referencias } : {}),
      ...(c.eleicoes ? { eleicoes: true, mantida: c.mantida } : {}),
      ...(c.rebanho ? { rebanho: c.rebanho } : {}) };
  };

  // ---------------------------------------------------------------- escolas municipais, um arquivo por ano

  // Só estas colunas do Parquet são pedidas. As contagens de pessoas do mesmo arquivo não são lidas.
  const COLUNAS_DAS_ESCOLAS = ['ano', 'codigo', 'uf', 'rede', 'escolas'];
  const REDES = ['federal', 'estadual', 'municipal', 'privada'];
  const UFS = { 11: 'RO', 12: 'AC', 13: 'AM', 14: 'RR', 15: 'PA', 16: 'AP', 17: 'TO', 21: 'MA', 22: 'PI', 23: 'CE', 24: 'RN', 25: 'PB',
    26: 'PE', 27: 'AL', 28: 'SE', 29: 'BA', 31: 'MG', 32: 'ES', 33: 'RJ', 35: 'SP', 41: 'PR', 42: 'SC', 43: 'RS', 50: 'MS', 51: 'MT', 52: 'GO', 53: 'DF' };
  const CODIGO = /^[1-5]\d{6}$/;
  const sha256Valido = (s) => typeof s === 'string' && /^[a-f0-9]{64}$/.test(s);
  const contagem = (n) => Number.isSafeInteger(n) && n >= 0;
  const tamanho = (n) => contagem(n) && n > 0;
  const listaDeCodigos = (l) => Array.isArray(l) && l.every((x) => typeof x === 'string' && CODIGO.test(x)) && new Set(l).size === l.length;
  const listaDeAnos = (l) => Array.isArray(l) && l.every((a, i) => Number.isInteger(a) && (!i || a > l[i - 1]));
  // O endereço inteiro do .zip do ano, como em pipeline/site_escolas.py. O de 2025 também saiu com "_" antes da extensão.
  const doInep = (url, ano) => {
    const zip = `https://download.inep.gov.br/dados_abertos/microdados_censo_escolar_${ano}`;
    return url === `${zip}.zip` || (ano === '2025' && url === `${zip}_.zip`);
  };

  // A ficha decide que arquivos são pedidos, e por isso é conferida por inteiro com o catálogo embutido na página.
  // Devolve null, ou o que não confere.
  const conferirFichaDasEscolas = (f, c, nome, metrica) => {
    const igual = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    if (f.metrica !== nome || f.rotulo !== metrica.rotulo || f.unidade !== metrica.unidade || f.coluna !== 'escolas'
      || !igual(f.filtro, { rede: c.rede }) || f.fonte?.orgao !== metrica.fonte.orgao || f.fonte?.pesquisa !== metrica.fonte.pesquisa
      || f.fonte?.tabela !== 'censo_mun_rede') return 'a ficha das escolas não descreve esta série';
    if (!f.anos || typeof f.anos !== 'object' || Array.isArray(f.anos)) return 'a ficha das escolas não traz os anos';
    const anos = Object.keys(f.anos);
    if (!anos.length || !anos.every((a) => /^\d{4}$/.test(a)) || !listaDeAnos(f.nao_publicados) || !listaDeAnos(f.lacunas)
      || !listaDeAnos(f.sem_dado?.anos)) return 'a ficha das escolas não traz os anos';
    const faltam = [...f.nao_publicados, ...f.lacunas].sort((a, b) => a - b);
    if (!listaDeAnos(faltam) || !igual(faltam, f.sem_dado.anos) || !igual(faltam, c.anos.sem_dado || []) || anos.some((a) => faltam.includes(Number(a)))
      || Math.min(...anos.map(Number)) !== c.anos.primeiro
      // A união pode ser a mesma com um ano retido no lugar de uma lacuna, e a razão mostrada seria a errada.
      || !igual(f.nao_publicados, c.anos.nao_publicados || []) || !igual(f.lacunas, c.anos.lacunas || [])
      || !igual(f.sem_dado.ressalva, c.anos.sem_dado_ressalva ?? null)
      || (faltam.length ? typeof f.sem_dado.ressalva !== 'string' || !f.sem_dado.ressalva.trim() : f.sem_dado.ressalva !== null)) {
      return 'a ficha das escolas e esta página são de publicações diferentes';
    }
    const pastas = new Set();
    for (const ano of anos) {
      const i = f.anos[ano];
      const pasta = typeof i?.arquivo === 'string' && /^(dados\/[a-z0-9_-]+)\/ano=(\d{4})\/censo_mun_rede\.parquet$/.exec(i.arquivo);
      if (!pasta || pasta[2] !== ano) return `a ficha das escolas não traz o arquivo de ${ano}`;
      pastas.add(pasta[1]);
      const datas = [i.coletado_em, i.valores_desde].filter((d) => d !== undefined);
      if (!sha256Valido(i.parquet_sha256) || !sha256Valido(i.sha256) || !tamanho(i.parquet_bytes) || !tamanho(i.bytes)
        || !contagem(i.linhas) || !doInep(i.url, ano) || datas.some((d) => typeof d !== 'string' || !Number.isFinite(Date.parse(d)))
        || ![i.municipios_com_valor, i.municipios_sem_valor, i.zeros].every(contagem) || i.zeros > i.municipios_com_valor
        || ![i.sem_rede_municipal, i.ausentes, i.fora_da_dtb].every(listaDeCodigos)
        || !listaDeCodigos([...i.sem_rede_municipal, ...i.ausentes, ...i.fora_da_dtb])
        || i.municipios_sem_valor !== i.sem_rede_municipal.length + i.ausentes.length) return `a ficha das escolas está inválida em ${ano}`;
    }
    return pastas.size === 1 ? null : 'a ficha das escolas aponta para mais de uma pasta';
  };

  // Os anos do período que têm arquivo: só eles são baixados.
  const anosComArquivo = (consulta, ficha) => Object.keys(ficha.anos).map(Number).filter((a) => a >= Number(consulta.de) && a <= Number(consulta.ate))
    .sort((a, b) => a - b);

  const recusaDoAno = (ano, motivo, mensagem) => ({ ok: false, motivo, ano, mensagem: `Censo Escolar de ${ano}: ${mensagem}`, tentarDeNovo: true });
  // Aqui o SHA-256 é obrigatório: são vários arquivos com o mesmo nome, e nada mais separa uma edição da outra.
  const conferirArquivoDoAno = async (bytes, item, ano, subtle) => {
    if (!subtle) {
      return { ok: false, motivo: 'sem_verificacao', ano, mensagem: 'Este navegador não consegue conferir o SHA-256 dos arquivos nesta página, e por isso '
        + 'nenhum valor é mostrado. Abra o site por https.' };
    }
    const r = await conferirArquivo(bytes, item, subtle);
    return r.ok ? r : recusaDoAno(ano, r.motivo, DIVERGENTES);
  };

  // As linhas de um ano, conferidas uma a uma e com o que a ficha conta delas. Devolve código -> escolas da rede municipal.
  const indexarEscolas = (linhas, item, ano) => {
    const falhar = (oque) => exigir(recusaDoAno(ano, 'arquivo_invalido', `o arquivo ${oque}. Por isso nenhum valor dele é mostrado.`));
    const inteiro = (v) => (typeof v === 'bigint' ? Number(v) : v);
    const fora = new Set(item.fora_da_dtb);
    const vistos = new Set();
    const presentes = new Set();
    const valores = new Map();
    for (const l of linhas) {
      const escolas = inteiro(l.escolas);
      if (inteiro(l.ano) !== ano || typeof l.codigo !== 'string' || !CODIGO.test(l.codigo) || UFS[l.codigo.slice(0, 2)] === undefined
        || l.uf !== UFS[l.codigo.slice(0, 2)] || !REDES.includes(l.rede) || !contagem(escolas)) falhar('traz uma linha inválida');
      const chave = `${l.codigo}/${l.rede}`;
      if (vistos.has(chave)) falhar(`repete o município ${l.codigo} na rede ${l.rede}`);
      vistos.add(chave);
      presentes.add(l.codigo);
      if (l.rede === 'municipal' && !fora.has(l.codigo)) valores.set(l.codigo, escolas);
    }
    const semRede = [...presentes].filter((codigo) => !fora.has(codigo) && !valores.has(codigo));
    const declarados = new Set(item.sem_rede_municipal);
    if (linhas.length !== item.linhas || valores.size !== item.municipios_com_valor || [...valores.values()].filter((n) => n === 0).length !== item.zeros
      || semRede.length !== declarados.size || semRede.some((codigo) => !declarados.has(codigo))
      || item.ausentes.some((codigo) => presentes.has(codigo)) || item.fora_da_dtb.some((codigo) => !presentes.has(codigo))) {
      exigir(recusaDoAno(ano, 'arquivos_divergentes', DIVERGENTES));
    }
    return valores;
  };

  // O mesmo modelo das outras séries. `porAnoLido` é ano -> código -> escolas. Todo município da lista do site tem, em cada
  // ano, um valor ou uma razão declarada na ficha; sem nenhum dos dois, a ficha e a lista são de publicações diferentes.
  const executarEscolas = (porAnoLido, consulta, ficha, nomes) => {
    if (consulta.tempo !== 'ano' || Object.keys(consulta.filtros).length || consulta.detalhar.length) {
      return { ok: false, motivo: 'sem_modelo', mensagem: 'Esta tela ainda não desenha consultas com filtros ou detalhes.' };
    }
    const coletados = anosComArquivo(consulta, ficha);
    const estados = new Map();
    for (const ano of coletados) {
      const item = ficha.anos[ano];
      const valores = porAnoLido.get(ano);
      if (!valores) return divergentes();
      const doAno = new Map([...valores].map(([codigo, valor]) => [codigo, { valor, situacao: 'valor', comparavel: null }]));
      for (const codigo of item.sem_rede_municipal) doAno.set(codigo, { valor: null, situacao: 'sem_rede_municipal', comparavel: null });
      for (const codigo of item.ausentes) doAno.set(codigo, { valor: null, situacao: 'municipio_ausente', comparavel: null });
      if (nomes && (doAno.size !== nomes.size || [...doAno.keys()].some((codigo) => !nomes.has(codigo))
        || item.fora_da_dtb.some((codigo) => nomes.has(codigo)))) return divergentes();
      estados.set(ano, doAno);
    }
    const codigos = consulta.territorio.municipios;
    const desconhecidos = codigos.filter((codigo) => (nomes ? !nomes.has(codigo) : coletados.some((ano) => !estados.get(ano).has(codigo))));
    if (desconhecidos.length) {
      const mudaram = desconhecidos.filter((codigo) => Object.values(ficha.anos).some((i) => i.fora_da_dtb.includes(codigo)));
      const outros = desconhecidos.filter((codigo) => !mudaram.includes(codigo));
      const frase = (lista, um, mais) => (lista.length ? [`${lista.length === 1 ? 'O código' : 'Os códigos'} ${juntar(lista)} ${lista.length === 1 ? um : mais}`] : []);
      return { ok: false, motivo: 'municipio_desconhecido', codigos: desconhecidos, mensagem: [
        ...frase(mudaram, 'aparece no Censo Escolar, mas não está na lista atual de municípios do IBGE que o site usa.',
          'aparecem no Censo Escolar, mas não estão na lista atual de municípios do IBGE que o site usa.'),
        ...frase(outros, 'não é de nenhum município da lista do IBGE que o site usa.', 'não são de nenhum município da lista do IBGE que o site usa.'),
        'Confira o link ou escolha o município pelo nome.'].join(' ') };
    }
    const ultimo = Math.max(...Object.keys(ficha.anos).map(Number));
    const anos = [];
    for (let ano = Number(consulta.de); ano <= Number(consulta.ate); ano += 1) anos.push(ano);
    const celulas = {};
    for (const codigo of codigos) {
      celulas[codigo] = {};
      for (const ano of anos) {
        const razao = ficha.nao_publicados.includes(ano) ? 'tabela_retida' : ficha.lacunas.includes(ano) ? 'lacuna_anual' : ano > ultimo ? 'fora_da_cobertura' : null;
        const celula = estados.get(ano)?.get(codigo) || (razao && { valor: null, situacao: razao, comparavel: null });
        if (!celula) return divergentes();
        celulas[codigo][ano] = celula;
      }
    }
    return { ok: true, anos, municipios: [...codigos], celulas, coletados, rede: 'municipal' };
  };

  // As chaves e os totais por eleição são conferidos antes de inserir as ausências declaradas.
  const indexarTse = (linhas, ficha) => {
    const anos = Object.keys(ficha.anos).map(Number);
    for (const l of linhas) {
      if (typeof l.codigo !== 'string' || !CODIGO.test(l.codigo) || !UFS[l.codigo.slice(0, 2)]
        || !anos.includes(l.ano) || !contagem(l.comparecimento)) invalido('traz uma linha inválida do TSE');
    }
    const indice = indexar(linhas, 'comparecimento');
    exigir(conferir(indice, ficha));
    const valores = indice.porCodigo;
    for (const [codigo, serie] of valores) {
      for (const ano of anos) {
        const sem = Object.hasOwn(ficha.anos[ano].sem_eleicao, codigo);
        if (serie.has(ano) === sem) exigir(divergentes());
        if (sem) serie.set(ano, { valor: null, situacao: 'sem_eleicao', comparavel: null });
        else serie.get(ano).comparavel = null;
      }
    }
    for (const codigo of ficha.fora_da_dtb) if (!valores.delete(codigo)) exigir(divergentes());
    for (const codigo of ficha.ausentes) {
      if (valores.has(codigo)) exigir(divergentes());
      valores.set(codigo, new Map(anos.map((a) => [a, { valor: null, situacao: 'ausente_tse', comparavel: null }])));
    }
    return indice;
  };

  // CNES: cada código tem no máximo uma linha. Nenhum ano é inferido da data da cópia.
  const COLUNAS_CNES = ['codigo', 'estabelecimentos'];
  const MANTIDA = 'Versão anterior mantida porque a atualização do CNES falhou.';
  const conferirFichaCnes = (f, c, metrica, base) => {
    const origem = f.fonte;
    const instante = (s) => typeof s === 'string' && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(s)
      && Number.isFinite(Date.parse(s)) && new Date(s).toISOString().replace('.000Z', 'Z') === s;
    if (f.cruzamento !== c.id || f.metrica !== 'estabelecimentos' || f.rotulo !== metrica.rotulo || f.unidade !== metrica.unidade
      || f.arquivo !== c.arquivo || origem?.orgao !== base.orgao || origem?.pesquisa !== base.nome || origem?.tabela !== metrica.fonte.tabela
      || origem?.licenca?.id !== 'cc-by' || origem.licenca.atribuicao !== base.licenca.atribuicao || !sha256Valido(origem.sha256)
      || !instante(f.coletado_em) || !instante(origem.valores_desde)) return 'a ficha não descreve o total do CNES';
    if (f.posicao_em !== c.posicao_em || new Date(Date.parse(origem.valores_desde) - 3 * 3600000).toISOString().slice(0, 10) !== f.posicao_em
      || f.parquet_sha256 !== c.parquet_sha256 || !sha256Valido(f.parquet_sha256)
      || f.parquet_bytes !== c.parquet_bytes || !tamanho(f.parquet_bytes)) return 'a posição da ficha e a desta página divergem. Recarregue a página';
    if (!tamanho(f.linhas) || !contagem(f.zeros) || f.zeros > f.linhas || !listaDeCodigos(f.ausentes)
      || !listaDeCodigos(f.fora_da_dtb)) return 'a cobertura da ficha do CNES é inválida';
    return null;
  };

  const indexarCnes = (linhas, ficha) => {
    const valores = new Map();
    const fora = new Set(ficha.fora_da_dtb);
    let zeros = 0;
    for (const { codigo, estabelecimentos } of linhas) {
      const n = typeof estabelecimentos === 'bigint' ? Number(estabelecimentos) : estabelecimentos;
      if (typeof codigo !== 'string' || !CODIGO.test(codigo) || !UFS[codigo.slice(0, 2)] || !contagem(n)) invalido('traz uma linha inválida no CNES');
      if (valores.has(codigo)) invalido('repete um município no CNES');
      if (n === 0) zeros += 1;
      valores.set(codigo, n);
    }
    if (zeros !== ficha.zeros || valores.size !== ficha.linhas || ficha.fora_da_dtb.some((codigo) => !valores.has(codigo))
      || ficha.ausentes.some((codigo) => valores.has(codigo))) exigir(divergentes());
    for (const codigo of fora) valores.delete(codigo);
    for (const codigo of ficha.ausentes) valores.set(codigo, null);
    return valores;
  };

  const executarCnes = (valores, consulta, ficha, mantida, nomes) => {
    const posicao = ficha.posicao_em;
    if (consulta.tempo !== 'dia' || consulta.de !== posicao || consulta.ate !== posicao || consulta.metrica !== 'estabelecimentos'
      || Object.keys(consulta.filtros).length || consulta.detalhar.length) return divergentes();
    // O índice já passou pelas conferências da ficha. Se a lista do site estiver velha, só ela precisa ser relida.
    if (nomes && (valores.size !== nomes.size || [...valores.keys()].some((codigo) => !nomes.has(codigo)
      || nomes.get(codigo).uf !== UFS[codigo.slice(0, 2)]))) {
      return { ok: false, motivo: 'municipios_divergentes', tentarDeNovo: true,
        mensagem: 'A lista de municípios do site não confere com os códigos ou as UFs do CNES. Tente de novo para atualizar a lista.' };
    }
    const municipios = consulta.territorio.municipios;
    const codigos = municipios.filter((codigo) => !valores.has(codigo));
    if (codigos.length) {
      const mensagem = codigos.map((codigo) => ficha.fora_da_dtb.includes(codigo)
        ? `O código ${codigo} aparece no CNES, mas não está na divisão territorial atual do IBGE. Não há conversão entre municípios.`
        : `O código ${codigo} não corresponde a um município da lista do IBGE.`).join(' ');
      return { ok: false, motivo: 'municipio_desconhecido', codigos, mensagem };
    }
    const celulas = {};
    for (const codigo of municipios) {
      const valor = valores.get(codigo);
      celulas[codigo] = { [posicao]: { valor, situacao: valor === null ? 'sem_cadastro' : 'valor', comparavel: null } };
    }
    // A tabela e as barras usam a lista de períodos como chaves. Aqui a única chave é uma data ISO completa.
    return { ok: true, posicao, mantida, municipios, celulas, anos: [posicao] };
  };

  // A referência vem da mesma ficha que identifica o arquivo municipal. O prefixo do código
  // vincula a UF à edição do PIB mesmo quando a lista de nomes está indisponível.
  const ufDoPib = (modelo, codigo) => modelo.referencias.ufs[codigo.slice(0, 2)];
  const referencia = (modelo, ano, local) => {
    const dados = modelo.referencias.anos[ano];
    if (!dados) return { motivo: 'ano sem PIB' };
    const temValor = modelo.municipios.some((c) => (local === 'BR' || ufDoPib(modelo, c) === local) && modelo.celulas[c][ano].valor !== null);
    if (!temValor) return { motivo: 'sem valor municipal' };
    const item = dados.territorios[local];
    if (!item?.motivo && Number.isSafeInteger(item?.reais) && Number.isSafeInteger(item.municipios) && item.municipios > 0) return { reais: item.reais };
    const motivos = { cobertura: 'cobertura incompleta', denominador: 'população incompatível', arredondamento: 'arredondamento incerto' };
    return { motivo: motivos[item?.motivo] || 'sem referência' };
  };
  const baseDoPib = (modelo) => {
    const ref = modelo.referencias;
    if (!ref) return '';
    const anuais = modelo.coletados.filter((ano) => ref.anos[ano]?.populacao === 'estimativa anual');
    const censo = modelo.coletados.filter((ano) => ref.anos[ano]?.populacao === 'Censo');
    const bases = [anuais.length && `estimativa anual do próprio ano do PIB (${faixas(anuais)})`,
      censo.length && `Censo ${ref.anos[censo[0]].ano_base} para o PIB de ${faixas(censo)}`].filter(Boolean);
    return `População usada pelo IBGE na edição ${ref.edicao} — ${juntar(bases)}.`;
  };

  // A situação de um ano, igual para todos os municípios quando não há linha no arquivo.
  const situacaoDoAno = (modelo, ano) => {
    // Na PPM os trechos variam por município. Nenhuma coluna decide a comparabilidade das demais.
    if ((modelo.rebanho || modelo.rede) && modelo.coletados.includes(ano)) return { tipo: 'linha', comparavel: null };
    const s = modelo.municipios.map((codigo) => modelo.celulas[codigo][ano]);
    const linha = s.find((x) => x.situacao === 'valor' || x.situacao === 'sem_estimativa');
    return linha ? { tipo: 'linha', comparavel: linha.comparavel } : { tipo: s[0].situacao, comparavel: null };
  };

  // Trechos da tabela: anos seguidos com o mesmo "comparável desde", ou sem dado. Só fazem sentido quando o
  // período atravessa uma quebra: valores de trechos diferentes não se comparam.
  const trechos = (modelo) => {
    const saida = [];
    for (const ano of modelo.anos) {
      const s = situacaoDoAno(modelo, ano);
      const chave = s.tipo === 'linha' ? `c${s.comparavel}` : s.tipo;
      const ultimo = saida[saida.length - 1];
      if (ultimo && ultimo.chave === chave) ultimo.anos.push(ano);
      else saida.push({ chave, tipo: s.tipo, comparavel: s.comparavel, anos: [ano] });
    }
    return saida;
  };

  // Pontos de uma série desenhados ligados: anos seguidos, com valor e no mesmo trecho comparável. A linha
  // nunca atravessa uma quebra nem um ano sem dado.
  const segmentos = (pontos) => {
    const saida = [];
    let atual = [];
    for (const p of pontos) {
      const anterior = atual[atual.length - 1];
      if (p.valor === null) {
        if (atual.length) saida.push(atual);
        atual = [];
        continue;
      }
      if (anterior && (p.ano !== anterior.ano + 1 || p.comparavel !== anterior.comparavel)) {
        saida.push(atual);
        atual = [];
      }
      atual.push(p);
    }
    if (atual.length) saida.push(atual);
    return saida;
  };

  // ---------------------------------------------------------------- textos

  const nomeDe = (nomes, codigo) => {
    const m = nomes && nomes.get(codigo);
    return m ? `${m.nome} (${m.uf})` : `município ${codigo}`;
  };
  const listaDeMunicipios = (codigos, nomes, maximo = 3) => {
    const todos = codigos.map((codigo) => nomeDe(nomes, codigo));
    return todos.length > maximo ? `${todos.slice(0, maximo).join(', ')} e mais ${todos.length - maximo}` : juntar(todos);
  };
  const textoDoPeriodo = (periodo) => (periodo.de === periodo.ate ? `em ${periodo.de.length === 10 ? E.data(periodo.de) : periodo.de}` : `de ${periodo.de} a ${periodo.ate}`);
  const rotuloDaMetrica = (catalogo, nome) => (Object.hasOwn(catalogo.metricas, nome) ? catalogo.metricas[nome].rotulo : `"${nome}"`);
  // O rótulo nos títulos e nas descrições. O que é em reais diz isso já ali: "PIB a preços correntes, em R$, de Santos".
  const nomeDaMetrica = (catalogo, nome) => rotuloDaMetrica(catalogo, nome)
    + (emReais(catalogo.metricas[nome]) ? ', em R$,' : catalogo.metricas[nome]?.unidade === 'cabeças' ? ', em cabeças,' : '');
  // No meio de uma frase, a primeira letra fica minúscula, menos numa sigla, como PIB.
  const minuscula = (rotulo) => (/^.\p{Lu}/u.test(rotulo) ? rotulo : rotulo[0].toLowerCase() + rotulo.slice(1));
  const titulo = (catalogo, painel, nomes) => `${nomeDaMetrica(catalogo, painel.metrica)} de `
    + `${listaDeMunicipios(painel.territorio.municipios, nomes)}, ${textoDoPeriodo(painel.periodo)}`;
  const descrever = (catalogo, painel, nomes) => `${titulo(catalogo, painel, nomes)}, em ${NOME_DO_GRAFICO[painel.grafico]}`;

  // O texto de um estado com outros painéis, ou por que ele não vira link: painéis de mais, nenhum, ou endereço
  // longo demais. Nada é cortado para caber: quem chama mantém o estado como estava e mostra a mensagem.
  const comPaineis = (paineis, limite = E.LIMITE_ESTADO) => {
    if (!paineis.length) return { ok: false, motivo: 'sem_paineis', mensagem: 'A consulta precisa de pelo menos um painel.' };
    if (paineis.length > E.LIMITES.paineis) {
      return { ok: false, motivo: 'paineis_demais', mensagem: `Um link leva até ${E.LIMITES.paineis} painéis. Tire um deles para acrescentar outro.` };
    }
    return E.serializar({ v: E.VERSAO, paineis }, limite);
  };
  // O estado com o painel `i` trocado: é o link de uma sugestão, e o de um campo que mudou.
  const estadoCom = (estado, i, painel, limite) => comPaineis(estado.paineis.map((p, j) => (j === i ? painel : p)), limite);
  const estadoComMais = (estado, painel, limite) => comPaineis([...estado.paineis, painel], limite);
  const estadoSem = (estado, i) => comPaineis(estado.paineis.filter((_, j) => j !== i));

  // O painel que entra na consulta. Repete a métrica, o período e o gráfico do último painel com resultado
  // (`comResultado`, um sim ou não por painel), com o município escolhido ou, sem escolha, com os mesmos. Se
  // nenhum painel deu resultado, não há o que repetir: é a série inteira do município escolhido.
  const painelNovo = (catalogo, estado, comResultado, codigo) => {
    const base = estado.paineis[comResultado.lastIndexOf(true)];
    if (!base) return codigo ? painelDaSerie(catalogo, [codigo]) : null;
    return codigo ? { ...base, territorio: { ...base.territorio, municipios: [codigo] } } : base;
  };

  // O painel que ficou diferente de um estado para outro, para a leitura ir até ele quando o endereço muda (uma
  // sugestão, o Voltar). Quando só saíram painéis do fim, é o último que ficou.
  const painelQueMudou = (antes, depois) => {
    const textos = (estado) => (estado ? estado.paineis.map((p) => comPaineis([p]).texto) : []);
    const velhos = textos(antes);
    const i = textos(depois).findIndex((t, k) => t !== velhos[k]);
    return i === -1 ? depois.paineis.length - 1 : i;
  };

  // Códigos do IBGE que estavam num link que não abre: a tela sugere a série deles.
  // Sem lookbehind na expressão: o Safari só o aceita desde a versão 16.4, e o erro pararia o script inteiro.
  const codigosNoTexto = (texto) => [...new Set([...String(texto).matchAll(/(?:^|[^0-9])([1-5][0-9]{6})(?![0-9])/g)].map((m) => m[1]))]
    .slice(0, E.LIMITES.municipios);

  const serieDa = (catalogo, metrica) => comFicha(catalogo).find((c) => c.metricas.includes(metrica)) || null;
  // A série inteira de um ou mais municípios, do primeiro ao último ano coletado. Sem `metrica`, é a da primeira do
  // catálogo, a população: se a ficha dela falta, outra não entra no lugar sem a pessoa pedir.
  const painelDaSerie = (catalogo, codigos, metrica = metricas(catalogo)[0]) => {
    const c = serieDa(catalogo, metrica);
    if (c?.tempo === 'dia' && codigos.length) return { metrica, territorio: { municipios: [...codigos] }, filtros: {}, detalhar: [],
      periodo: { de: c.posicao_em, ate: c.posicao_em }, grafico: 'barras' };
    if (!c?.anos?.coletados || !codigos.length) return null;
    const anos = c.anos.coletados;
    return { metrica, territorio: { municipios: [...codigos] }, filtros: {}, detalhar: [],
      periodo: { de: String(anos[0]), ate: String(anos[anos.length - 1]) }, grafico: c.eleicoes ? 'barras' : 'linha' };
  };

  // O painel com outra métrica. O período fica como está se couber na série dela; se passar das pontas, é cortado nos anos
  // em comum, e `aviso` diz o que mudou. Sem nenhum ano em comum, fica como está, e a validação recusa: a tela não troca o
  // que foi pedido por um ano que ninguém pediu. Tema, papel e filtros do link são da métrica anterior, e saem.
  const trocarMetrica = (catalogo, painel, metrica) => {
    const novo = { ...painel, metrica, tema: undefined, territorio: { municipios: painel.territorio.municipios }, filtros: {}, detalhar: [] };
    const c = serieDa(catalogo, metrica);
    if (c?.eleicoes) {
      const periodo = painel.periodo.de.length === 10 ? painelDaSerie(catalogo, novo.territorio.municipios, metrica).periodo : painel.periodo;
      const barras = novo.grafico === 'linha' || (novo.grafico === 'numero' && periodo.de !== periodo.ate);
      return { painel: { ...novo, periodo, grafico: barras ? 'barras' : novo.grafico },
        aviso: 'O TSE mostra apenas as eleições presidenciais de 2022 e 2026 dentro do período escolhido.' };
    }
    if (c?.tempo === 'dia') {
      const posicao = painelDaSerie(catalogo, novo.territorio.municipios, metrica);
      return { painel: { ...posicao, grafico: novo.grafico === 'linha' ? 'barras' : novo.grafico },
        aviso: `O CNES mostra a posição de ${E.data(c.posicao_em)}, sem série histórica.` };
    }
    const coletados = c?.anos?.coletados || [];
    if (painel.periodo.de.length === 10 && c?.anos) {
      const periodo = { de: String(coletados[0] || c.anos.primeiro), ate: String(coletados.at(-1) || c.anos.primeiro) };
      return { painel: { ...novo, periodo, grafico: novo.grafico === 'numero' && periodo.de !== periodo.ate ? 'linha' : novo.grafico },
        aviso: coletados.length ? `A métrica usa anos. Período selecionado: ${periodo.de} a ${periodo.ate}.` : null };
    }
    if (!coletados.length) return { painel: novo, aviso: null };
    const [primeiro, ultimo] = [String(coletados[0]), String(coletados[coletados.length - 1])];
    const { de, ate } = painel.periodo;
    const periodo = { de: de < primeiro ? primeiro : de, ate: ate > ultimo ? ultimo : ate };
    if (periodo.de > periodo.ate || (periodo.de === de && periodo.ate === ate)) return { painel: novo, aviso: null };
    const anos = (p) => (p.de === p.ate ? p.de : `${p.de} a ${p.ate}`);
    return { painel: { ...novo, periodo }, aviso: `O período mudou de ${anos(painel.periodo)} para ${anos(periodo)}: a série de `
      + `${minuscula(rotuloDaMetrica(catalogo, metrica))} vai de ${primeiro} a ${ultimo}.` };
  };

  // ---------------------------------------------------------------- escala

  const passoRedondo = (bruto) => {
    const potencia = 10 ** Math.floor(Math.log10(bruto));
    return [1, 2, 2.5, 5, 10].map((f) => f * potencia).find((v) => v >= bruto);
  };
  // Marcas redondas. Colunas partem do zero, para baixo também se houver valor negativo; a linha mostra a variação, sem zero.
  const escala = (minimo, maximo, comZero) => {
    let lo = comZero ? Math.min(0, minimo) : minimo;
    let hi = comZero ? Math.max(0, maximo) : maximo;
    if (hi <= lo) {
      const folga = Math.max(1, Math.abs(hi) * 0.02);
      lo = comZero ? 0 : lo - folga;
      hi += folga;
    }
    const passo = Math.max(1, passoRedondo((hi - lo) / 4));
    const inicio = Math.floor(lo / passo) * passo;
    const fim = Math.ceil(hi / passo) * passo;
    const marcas = [];
    for (let v = inicio; v <= fim + passo / 2; v += passo) marcas.push(Math.round(v));
    return { inicio, fim, marcas };
  };
  // Faixa mínima do eixo da linha, relativa ao maior valor do período. Medido em 18/11/2026 na série de
  // 2013 a 2026: dentro de um trecho comparável, a variação de um ano para o seguinte tem mediana de 0,51% e
  // p99 de 3,31% (188 de 50.131 passagens acima de 5%); a série inteira de um município varia, do menor ao
  // maior valor, 9,9% do maior na mediana e 22,7% no p90. Com 20%, a variação anual típica ocupa cerca de
  // 2,5% da altura, uma de 5% (o limite de quebra não declarada do catálogo) ocupa um quarto, e em 9 de cada
  // 10 municípios a série cabe na faixa: aí a mesma variação percentual tem a mesma altura em todos os
  // gráficos. Quando os valores não cabem, o eixo cresce até cobri-los.
  const FAIXA_MINIMA = 0.2;
  const dominioDaLinha = (minimo, maximo) => {
    const faixa = Math.max(maximo - minimo, FAIXA_MINIMA * maximo);
    const lo = Math.max(Math.min(0, minimo), (minimo + maximo) / 2 - faixa / 2);
    return { lo, hi: lo + faixa };
  };

  // Variação percentual em cada trecho contínuo da linha, os mesmos segmentos que o gráfico desenha: anos
  // seguidos, com valor, no mesmo trecho comparável. Nunca através de uma quebra, que muda a base da série,
  // nem de um ano sem estimativa, onde a linha se interrompe. De um valor negativo ou para um, não há porcentagem.
  const variacoes = (pontos) => segmentos(pontos).filter((t) => t.length > 1 && t[0].valor > 0 && t[t.length - 1].valor >= 0
    && t[t.length - 1].situacao !== 'zero_arredondado').map((t) => ({
    de: t[0].ano, ate: t[t.length - 1].ano, pct: (t[t.length - 1].valor / t[0].valor - 1) * 100 }));
  const porcentagem = (pct) => {
    const texto = Math.abs(pct).toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
    return `${texto === '0,0' ? '' : pct > 0 ? '+' : '\u2212'}${texto}%`;
  };
  const textoDasVariacoes = (pontos) => variacoes(pontos).map((v) => `${porcentagem(v.pct)} de ${v.de} a ${v.ate}`).join('; ');

  // Um formato por eixo: em mil a partir de 10 mil, em milhões a partir de 1 milhão, e daí em bilhões e trilhões.
  const formatoDoEixo = (maximo, metrica) => {
    const [, divisor, nome, casas] = [[1e12, 1e12, ' tri', 2], [1e9, 1e9, ' bi', 2], [1e6, 1e6, ' mi', 2], [1e4, 1e3, ' mil', 1]].find(([de]) => maximo >= de) || [0, 1, '', 0];
    const curto = (v) => `${(v / divisor).toLocaleString('pt-BR', { maximumFractionDigits: casas })}${nome}`;
    return (v) => (!v ? '0' : emReais(metrica) ? cifrao(v) + curto(Math.abs(v)) : curto(v));
  };

  // ---------------------------------------------------------------- CSV

  const campo = (valor) => {
    // Só números do modelo seguem como números, inclusive negativos. Aspas de CSV não impedem
    // que a planilha interprete um texto como fórmula, mesmo depois de espaços ou controles.
    if (typeof valor === 'number') return String(valor).replace('.', ',');
    // Alguns importadores de planilha iniciam uma linha até dentro de um campo entre aspas.
    let t = String(valor ?? '').replace(/[\r\n]+/g, ' ');
    if (/^[\s\p{Cc}\p{Cf}]*[=+@＝＋＠－-]/u.test(t)) t = "'" + t;
    return /[";]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t;
  };

  // Formato longo: uma linha por município e ano, com a unidade, a situação, o trecho comparável, a fonte, o link
  // exato, a data da coleta e as notas que valem para a linha. O decimal é com vírgula, porque o separador é ponto e
  // vírgula. As ressalvas completas e os documentos ficam na ficha, cujo endereço vai em todas as linhas.
  const csv = (modelo, contexto) => {
    const { catalogo, painel, nomes, ficha, ressalvas, enderecoFicha } = contexto;
    const metrica = catalogo.metricas[painel.metrica];
    if (modelo.posicao) {
      const cabecalho = ['municipio', 'uf', 'codigo_ibge', 'posicao_em', 'valor', 'unidade', 'situacao', 'metrica', 'fonte', 'licenca',
        'coletado_em', 'origem_alterada_em', 'origem_sha256', 'arquivo_publicado', 'arquivo_publicado_sha256', 'documentacao', 'versao_mantida', 'ressalvas'];
      const linhas = modelo.municipios.map((codigo) => {
        const m = nomes?.get(codigo);
        const c = modelo.celulas[codigo][modelo.posicao];
        return [m?.nome, m?.uf, codigo, modelo.posicao, c.valor, metrica.unidade, situacao(metrica, c.situacao), metrica.rotulo,
          ficha.fonte.licenca.atribuicao, 'CC BY', ficha.coletado_em, ficha.fonte.valores_desde, ficha.fonte.sha256,
          new URL(`../../${ficha.arquivo}`, enderecoFicha).href, ficha.parquet_sha256, enderecoFicha, modelo.mantida ? 'sim' : 'não', metrica.ressalvas.join(' ')];
      });
      return `\uFEFF${[cabecalho, ...linhas].map((l) => l.map(campo).join(';')).join('\r\n')}\r\n`;
    }
    const fonte = `${metrica.fonte.orgao}, ${metrica.fonte.pesquisa}`;
    const notas = (ressalvas || []).filter((r) => ['precos_correntes', 'nota_da_serie', 'nota_do_municipio'].includes(r.tipo));
    const quebras = (ressalvas || []).filter((r) => r.tipo === 'quebra_de_serie').map((r) => r.a_partir_de);
    const linhas = [['municipio', 'uf', 'codigo_ibge', 'ano', 'valor', 'unidade', 'situacao', 'comparavel_desde',
      'metrica', 'fonte', 'valor_exato', 'coletado_em', 'nota', 'quebras_de_serie_no_periodo', 'documentacao']];
    if (modelo.eleicoes) linhas[0].push('data_eleicao', 'cargo', 'turno', 'atribuicao', 'licenca', 'origem_sha256', 'arquivo_publicado',
      'arquivo_publicado_sha256', 'resumo_sha256', 'versao_mantida', 'ressalvas');
    const ref = modelo.referencias;
    if (ref) linhas[0].push('edicao_pib', 'populacao', 'ano_base_populacao', 'uf_referencia', 'uf_calculada_reais_por_habitante',
      'motivo_sem_uf', 'brasil_calculado_reais_por_habitante', 'motivo_sem_brasil');
    if (modelo.rede) linhas[0].push('dependencia_administrativa', 'origem_alterada_em', 'origem_sha256', 'arquivo_publicado', 'arquivo_publicado_sha256', 'ressalvas');
    const semDado = (ressalvas || []).find((r) => r.tipo === 'sem_dado');
    for (const codigo of modelo.municipios) {
      const m = nomes && nomes.get(codigo);
      for (const ano of modelo.anos) {
        const c = modelo.celulas[codigo][ano];
        const coletado = (ficha.anos[ano] || {}).coletado_em || '';
        const exato = ficha.anos[ano] && c.situacao !== 'ausente'
          ? ((metrica.fonte.acesso.tipo === 'arquivo' && ficha.anos[ano] && ficha.anos[ano].url)
            || metrica.fonte.acesso.url.replace('{municipio}', codigo).replace('{periodo}', String(ano))) : '';
        const nota = notas.filter((n) => (!n.municipios || n.municipios.includes(codigo)) && (!n.periodos || n.periodos.includes(String(ano))))
          .map((n) => n.texto).join(' ');
        linhas.push([m ? m.nome : '', m ? m.uf : '', codigo, ano, c.valor, metrica.unidade || '', situacao(metrica, c.situacao),
          c.comparavel || '', metrica.rotulo, fonte, exato, coletado, nota, quebras.join(', '), enderecoFicha]);
        if (ref) {
          const uf = ufDoPib(modelo, codigo);
          const base = ref.anos[ano];
          const valores = [uf, 'BR'].flatMap((local) => {
            const r = base && c.valor === null ? { motivo: 'sem valor municipal' } : referencia(modelo, ano, local);
            return [r.reais, r.motivo];
          });
          linhas[linhas.length - 1].push(base && ref.edicao, base?.populacao, base?.ano_base, base && uf, ...valores);
        }
        if (modelo.eleicoes) {
          const item = ficha.anos[ano];
          linhas.at(-1).push(item.data, ficha.filtro.cargo, ficha.filtro.turno, ficha.fonte.licenca.atribuicao, 'CC BY', item.sha256,
            new URL(`../../${ficha.arquivo}`, enderecoFicha).href, ficha.parquet_sha256, ficha.resumo.sha256, modelo.mantida ? 'sim' : 'não',
            metrica.ressalvas.join(' '));
        }
        if (modelo.rede) {
          const item = ficha.anos[ano];
          // A ficha fica em <raiz>/dados/consulta/, e o endereço do Parquet sai da mesma raiz.
          linhas[linhas.length - 1].push(modelo.rede, item?.valores_desde, item?.sha256, item && new URL(`../../${item.arquivo}`, enderecoFicha).href,
            item?.parquet_sha256, [...(DO_ANO_INTEIRO.includes(c.situacao) && semDado ? [semDado.texto] : []),
              ...(item && !item.coletado_em ? ['A data de coleta deste ano não foi guardada.'] : []), ...(metrica.ressalvas || [])].join(' '));
        }
      }
    }
    return `﻿${linhas.map((l) => l.map(campo).join(';')).join('\r\n')}\r\n`;
  };

  return {
    indexarTse, COLUNAS_CNES, MANTIDA, conferirFichaCnes, indexarCnes, executarCnes,
    porAno, COLUNAS_DAS_ESCOLAS, conferirFichaDasEscolas, anosComArquivo, recusaDoAno, conferirArquivoDoAno, indexarEscolas, executarEscolas,
    DO_ANO_INTEIRO, unidadeDe, emUnidade,
    termo, naCelula, ESTADOS, NOME_DO_GRAFICO, emReais, formatar, comUnidade, minuscula, juntar, faixas, dataHora, cruzamento, comFicha, metricas, serieDa, enderecoDaFicha,
    fichaDe, colunaDoValor, abrir, comCobertura, exigir, indexar, conferirArquivo, conferir, executar, situacaoDoAno, trechos, segmentos,
    nomeDe, listaDeMunicipios, textoDoPeriodo, rotuloDaMetrica, nomeDaMetrica, titulo, descrever, estadoCom, estadoComMais, estadoSem,
    painelNovo, painelQueMudou, codigosNoTexto, ufDoPib, referencia, baseDoPib,
    painelDaSerie, trocarMetrica, escala, formatoDoEixo, csv, FAIXA_MINIMA, dominioDaLinha, variacoes, porcentagem, textoDasVariacoes,
  };
})();

if (typeof module !== 'undefined') module.exports = Consulta;

// ==================================================================== a tela

(() => {
  if (typeof document === 'undefined') return;
  const C = Consulta;
  const E = Especificacao;
  const raiz = document.getElementById('paineis');
  const placa = document.getElementById('entendido');
  const tituloDaPagina = document.getElementById('titulo');
  const lugarDaPergunta = document.getElementById('pergunta');
  const lead = document.getElementById('lead');
  const anuncio = document.getElementById('anuncio');
  const fonteDoCatalogo = document.getElementById('catalogo');
  if (!raiz || !placa || !tituloDaPagina || !lead || !fonteDoCatalogo) return;
  const catalogo = JSON.parse(fonteDoCatalogo.textContent);
  const LEAD = lead.textContent;
  const ROTULO = tituloDaPagina.textContent;
  const SVG = 'http://www.w3.org/2000/svg';
  const RAIZ_DO_SITE = new URL('../', location.href).href;
  // Mesmo com endereços versionados, um cache intermediário pode entregar a especificação anterior.
  const aceitaPosicao = typeof E.data === 'function';
  const VERSOES = 'O navegador carregou versões diferentes da consulta. Recarregue a página para comparar os estabelecimentos de saúde.';

  // ---------------------------------------------------------------- elementos

  const h = (nome, atributos, ...filhos) => {
    const e = document.createElement(nome);
    for (const [k, v] of Object.entries(atributos || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? '' : v);
    }
    for (const f of filhos.flat(Infinity)) if (f !== null && f !== undefined && f !== false) e.append(f);
    return e;
  };
  const s = (nome, atributos, pai, texto) => {
    const e = document.createElementNS(SVG, nome);
    for (const [k, v] of Object.entries(atributos || {})) e.setAttribute(k, v);
    if (texto !== undefined) e.textContent = texto;
    if (pai) pai.appendChild(e);
    return e;
  };
  const icone = (caminho, classe) => {
    const svg = s('svg', { viewBox: '0 0 16 16', 'aria-hidden': 'true', class: classe });
    s('path', { d: caminho }, svg);
    return svg;
  };
  const SETA = () => icone('M5 3l5 5-5 5', 'seta');
  const XIS = () => icone('M4 4l8 8M12 4l-8 8', 'xis');
  const anunciar = (texto, tela = geracao) => {
    if (tela !== geracao) return;
    anuncio.textContent = '';
    setTimeout(() => { if (tela === geracao) anuncio.textContent = texto; }, 30);
  };

  // ---------------------------------------------------------------- dados

  const dados = { fichas: [], falhas: {}, nomes: null, lista: null, series: new Map(), prontas: new Set() };
  const baixarJson = (url, opcoes) => fetch(url, opcoes).then((r) => {
    if (!r.ok) throw new Error(`o servidor respondeu ${r.status}`);
    return r.json();
  });
  let base = null;
  let tentativaLista = 0;
  const usarMunicipios = (lista) => {
    const nomes = new Map(lista.map(([codigo, nome, uf]) => [codigo, { nome, uf }]));
    dados.lista = typeof BuscaMunicipios !== 'undefined' ? BuscaMunicipios.indexar(lista) : null;
    dados.nomes = nomes;
    motorDePerguntas = null;
  };
  // A ficha do CNES só é pedida ao abrir um painel dele. A busca e as séries anuais não esperam por ela.
  let leituraCnes = null;
  const carregarCnes = (c, cache = 'no-cache') => {
    const leitura = {};
    leitura.promessa = (async () => {
      try {
        const f = await baixarJson(`../${c.ficha}`, { cache });
        const problema = C.conferirFichaCnes(f, c, catalogo.metricas[c.metricas[0]], catalogo.bases[c.base]);
        if (problema) throw new Error(problema);
        if (leituraCnes === leitura) dados.fichas.push(f);
      } catch (e) {
        if (leituraCnes === leitura) dados.falhas[c.id] = e.message;
      }
    })().then(() => { leitura.pronta = true; });
    return leitura;
  };
  // As fichas decidem até onde cada série vai: pedidas sem cópia velha (o servidor confirma a atual). A lista
  // de municípios dá os nomes e a busca; sem ela, a tela mostra os códigos.
  const anuais = C.comFicha(catalogo).filter((c) => c.tempo !== 'dia' && !c.eleicoes);
  const carregarBase = () => {
    if (base) return base;
    const tentativa = ++tentativaLista;
    const leitura = Promise.all([
      Promise.all(anuais.map((c) =>
        baixarJson(`../${C.enderecoDaFicha(c.arquivo, c.ficha)}`, { cache: 'no-cache' })
        .then((f) => {
          if (f?.cruzamento !== c.id) throw new Error('a ficha é de outra série');
          if (c.rebanho) {
            const metrica = catalogo.metricas[c.rebanho];
            if (f.arquivo !== c.arquivo || f.metrica !== c.rebanho || f.rotulo !== metrica.rotulo || f.unidade !== metrica.unidade
              || f.fonte?.valor_exato !== metrica.fonte.acesso.url || !/^[a-f0-9]{64}$/.test(f.parquet_sha256)
              || !Number.isSafeInteger(f.parquet_bytes) || f.parquet_bytes <= 0 || !Number.isFinite(Date.parse(f.coletado_em))) {
              throw new Error('a ficha da PPM não confere');
            }
          }
          if (C.porAno(c)) {
            const problema = C.conferirFichaDasEscolas(f, c, c.metricas[0], catalogo.metricas[c.metricas[0]]);
            if (problema) throw new Error(problema);
          }
          return { id: c.id, ficha: f };
        }).catch((e) => ({ id: c.id, falha: e.message })))),
      baixarJson('../dados/municipios.json').catch(() => null),
    ]).then(([fichas, lista]) => {
      if (base !== leitura) return;
      // Esta leitura substitui só as fichas anuais, inclusive quando o CNES terminou de carregar no meio dela.
      dados.fichas = dados.fichas.filter((f) => !anuais.some((c) => c.id === f.cruzamento));
      for (const { id, ficha, falha } of fichas) {
        if (ficha) dados.fichas.push(ficha);
        dados.falhas[id] = falha;
      }
      if (lista && tentativa === tentativaLista) usarMunicipios(lista);
    });
    base = leitura;
    return base;
  };
  // O Parquet da série, pedido com a coleta da ficha no endereço e confirmado com o servidor, como a ficha. Depois de
  // uma recusa ou falha, a nova tentativa baixa tudo de novo, sem olhar a cópia guardada (`reload`).
  let cacheDaSerie = 'no-cache';
  const chaveDaSerie = (c) => c.eleicoes ? `${c.id} ${c.ficha_sha256}` : c.tempo === 'dia' ? `${c.id} ${c.posicao_em} ${c.parquet_sha256}` : c.id;
  // A ficha e o recorte das eleições formam uma versão só. Nenhum dos dois é usado sem o SHA-256.
  const lerTse = async (c, subtle) => {
    if (!subtle) C.exigir({ ok: false, motivo: 'sem_verificacao', tentarDeNovo: true,
      mensagem: 'Este navegador não consegue conferir o SHA-256 dos arquivos do TSE. Abra o site por https.' });
    const baixar = async (arquivo, tamanho, hash) => {
      if (!Number.isSafeInteger(tamanho) || tamanho <= 0 || typeof hash !== 'string' || !/^[a-f0-9]{64}$/.test(hash)) {
        throw new Error('faltam o tamanho ou o SHA-256 do TSE');
      }
      const r = await fetch(`../${arquivo}?versao=${hash}`, { cache: cacheDaSerie });
      if (!r.ok) throw new Error(`o servidor respondeu ${r.status}`);
      const bytes = await r.arrayBuffer();
      C.exigir(await C.conferirArquivo(bytes, { parquet_bytes: tamanho, parquet_sha256: hash }, subtle));
      return bytes;
    };
    const bruto = await baixar(c.ficha, c.ficha_bytes, c.ficha_sha256);
    const ficha = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bruto));
    if (ficha.cruzamento !== c.id || ficha.metrica !== c.metricas[0] || ficha.arquivo !== c.arquivo || ficha.filtro?.turno !== 1
      || ficha.filtro.cargo !== 'presidente' || Object.keys(ficha.anos).join() !== c.anos.coletados.join()
      || ficha.parquet_bytes !== c.parquet_bytes || ficha.parquet_sha256 !== c.parquet_sha256) throw new Error('a ficha do TSE não confere');
    const file = await baixar(c.arquivo, ficha.parquet_bytes, ficha.parquet_sha256);
    return { ficha, indice: C.indexarTse(await Leitor.parquetReadObjects({ file }), ficha) };
  };
  const carregarSerie = (c, ficha) => {
    const chave = chaveDaSerie(c);
    const posicao = c.tempo === 'dia';
    const subtle = typeof crypto === 'undefined' ? undefined : crypto.subtle;
    if (posicao && !subtle) C.exigir({ ok: false, motivo: 'sem_verificacao',
      mensagem: 'Este navegador não consegue conferir o SHA-256 do arquivo do CNES. Abra o site por https.' });
    if (!dados.series.has(chave)) {
      const url = posicao || c.eleicoes ? `../${c.arquivo}?versao=${c.parquet_sha256}` : `../${c.arquivo}?coleta=${encodeURIComponent(ficha.coletado_em || '')}`;
      const promessa = c.eleicoes ? lerTse(c, subtle) : fetch(url, { cache: cacheDaSerie }).then((r) => {
        if (!r.ok) throw new Error(`o servidor respondeu ${r.status}`);
        return r.arrayBuffer();
      }).then(async (file) => {
        C.exigir(await C.conferirArquivo(file, ficha, subtle));
        if (posicao) return C.indexarCnes(await Leitor.parquetReadObjects({ file, columns: C.COLUNAS_CNES }), ficha);
        const indice = C.indexar(await Leitor.parquetReadObjects({ file }), C.colunaDoValor(ficha), c.rebanho);
        C.exigir(C.conferir(indice, ficha, dados.nomes));
        return indice;
      });
      promessa.then(() => dados.prontas.add(chave), () => { dados.series.delete(chave); cacheDaSerie = 'reload'; });
      dados.series.set(chave, promessa);
    }
    return dados.series.get(chave);
  };

  // As escolas: um Parquet por ano, só dos anos pedidos, com poucos pedidos ao mesmo tempo. O ano lido e conferido fica
  // guardado com o que a ficha diz dele, e serve a qualquer painel; se a ficha mudar, a chave muda. O ano que falhou sai
  // daqui, e a nova tentativa baixa só ele de novo.
  const SIMULTANEOS = 3;
  const escolas = { lidos: new Map(), falhou: new Set(), fila: [], ativos: 0 };
  const andar = () => {
    while (escolas.ativos < SIMULTANEOS && escolas.fila.length) {
      const { tarefa, resolver, rejeitar } = escolas.fila.shift();
      escolas.ativos += 1;
      tarefa().then(resolver, rejeitar).then(() => { escolas.ativos -= 1; andar(); });
    }
  };
  const naFila = (tarefa) => new Promise((resolver, rejeitar) => { escolas.fila.push({ tarefa, resolver, rejeitar }); andar(); });
  const chaveDoAno = (ano, item) => `${ano} ${JSON.stringify(item)}`;
  const baixarAno = async (ano, item, cache) => {
    // Sem conferência não há por que baixar.
    const subtle = typeof crypto === 'undefined' ? undefined : crypto.subtle;
    if (!subtle) C.exigir(await C.conferirArquivoDoAno(null, item, ano, subtle));
    let file;
    try {
      const r = await fetch(new URL(`${item.arquivo}?versao=${item.parquet_sha256.slice(0, 16)}`, RAIZ_DO_SITE).href, { cache, redirect: 'error' });
      if (!r.ok) throw new Error(`o servidor respondeu ${r.status}`);
      file = await r.arrayBuffer();
    } catch (e) {
      C.exigir(C.recusaDoAno(ano, 'sem_rede', `não foi possível baixar o arquivo (${e.message}).`));
    }
    C.exigir(await C.conferirArquivoDoAno(file, item, ano, subtle));
    let linhas;
    try {
      linhas = await Leitor.parquetReadObjects({ file, columns: C.COLUNAS_DAS_ESCOLAS });
    } catch (e) {
      C.exigir(C.recusaDoAno(ano, 'arquivo_invalido', `o arquivo não pôde ser lido (${e.message}).`));
    }
    return C.indexarEscolas(linhas, item, ano);
  };
  const carregarAno = (ano, item) => {
    const chave = chaveDoAno(ano, item);
    if (!escolas.lidos.has(chave)) {
      const lido = { pronto: false };
      lido.promessa = naFila(() => baixarAno(ano, item, escolas.falhou.has(chave) ? 'reload' : 'no-cache'));
      lido.promessa.then(() => { lido.pronto = true; escolas.falhou.delete(chave); }, () => { escolas.lidos.delete(chave); escolas.falhou.add(chave); });
      escolas.lidos.set(chave, lido);
    }
    return escolas.lidos.get(chave).promessa;
  };
  // Espera todos os anos pedidos antes de dizer que um falhou: os que deram certo já ficam guardados.
  const carregarAnos = async (consulta, ficha) => {
    const anos = C.anosComArquivo(consulta, ficha);
    const lidos = await Promise.allSettled(anos.map((ano) => carregarAno(ano, ficha.anos[ano])));
    const falha = lidos.find((l) => l.status === 'rejected');
    if (falha) throw falha.reason;
    return new Map(anos.map((ano, k) => [ano, lidos[k].value]));
  };
  const estaPronto = (v) => {
    const c = C.cruzamento(catalogo, v.cruzamento);
    if (!C.porAno(c)) return dados.prontas.has(chaveDaSerie(c));
    const ficha = C.fichaDe(dados.fichas, c.id);
    return C.anosComArquivo(v.consulta, ficha).every((ano) => escolas.lidos.get(chaveDoAno(ano, ficha.anos[ano]))?.pronto);
  };
  const recomecar = () => {
    base = null;
    for (const c of anuais) {
      dados.series.delete(chaveDaSerie(c));
      dados.prontas.delete(chaveDaSerie(c));
    }
    montados = montados.filter((m) => m.posicao || m.eleicoes);
    motorDePerguntas = null;
    atualizar();
  };
  // Uma falha no CNES não exige outra leitura das séries já conferidas nos painéis vizinhos.
  const repetirCnes = (c) => {
    dados.fichas = dados.fichas.filter((item) => item.cruzamento !== c.id);
    delete dados.falhas[c.id];
    leituraCnes = carregarCnes(c, 'reload');
    atualizar();
  };

  // ---------------------------------------------------------------- estado

  let atual = null;   // o estado aberto: { v, paineis }
  let montados = [];  // os painéis na tela: { chave, secao, posicao }
  const href = (texto) => `#${texto}`;

  // Leva a um estado, já em texto. Acrescentar e tirar painel (`nova`) ganham uma entrada no histórico, e o Voltar
  // desfaz; mudar um campo troca a entrada atual, senão cada ano escolhido seria um Voltar a mais.
  const ir = (r, { foco, rolar, aviso, nova, entendi, painel } = {}) => {
    if (nova && href(r.texto) !== location.hash) history.pushState(null, '', href(r.texto));
    else history.replaceState(null, '', href(r.texto));
    const pronto = atualizar({ foco, rolar, entendi, painel });
    const tela = geracao;
    if (aviso) pronto.then(() => anunciar(aviso, tela));
  };
  // A mudança que não cabe num link não acontece: o endereço fica como está, os campos voltam ao que ele diz, e o
  // aviso sai junto de onde a pessoa mexeu (`onde`), não no alto da página.
  const recusar = (r, onde, foco) => {
    montados = [];
    atualizar({ foco }).then(() => {
      const lugar = document.getElementById(onde);
      if (lugar) lugar.append(h('p', { class: 'nota nota--aviso', role: 'alert' }, r.mensagem || 'Esta mudança não cabe num link.'));
    });
  };
  // `entendi` é o que a tela mudou além do que a pessoa pediu, e sai no próprio painel.
  const trocar = (i, painel, foco, aviso, entendi) => {
    const r = C.estadoCom(atual, i, painel);
    if (r.ok) ir(r, { foco, aviso, entendi, painel: i });
    else recusar(r, `p${i}-entendido`, foco);
  };

  // ---------------------------------------------------------------- o que foi entendido

  const anosDaSerie = (c) => {
    const coletados = (c && c.anos && c.anos.coletados) || [];
    if (c?.eleicoes) return coletados;
    if (!coletados.length) return [];
    const anos = [];
    for (let ano = coletados[0]; ano <= coletados[coletados.length - 1]; ano += 1) anos.push(ano);
    return anos;
  };

  const seletorDeAno = (id, rotulo, valor, anos, c, aoMudar) => {
    const anual = /^\d{4}$/.test(valor);
    const opcoes = anual ? [...new Set([...anos, Number(valor)])].sort((a, b) => a - b) : anos;
    const semDado = (c && c.anos && c.anos.sem_dado) || [];
    const select = h('select', { id, onchange: (e) => aoMudar(e.target.value) },
      anual ? null : h('option', { value: valor, selected: true, disabled: true }, valor + ' (escolha um ano)'),
      opcoes.map((ano) => h('option', { value: String(ano), selected: String(ano) === valor },
        String(ano) + (semDado.includes(ano) ? (C.porAno(c) ? ' (sem publicação)' : ' (sem estimativa)') : anos.length && !anos.includes(ano) ? c?.eleicoes ? ' (sem edição)' : ' (fora da série)' : ''))));
    return h('label', { class: 'entendido__ano', for: id }, h('span', { class: 'sr-only' }, 'Período, '), h('span', null, rotulo), select);
  };

  // Busca de município por nome, para acrescentar à consulta. Enter escolhe o primeiro; as setas andam na lista.
  const adicionar = (prefixo, jaTem, aoEscolher, rotulo, ajuda = '') => {
    const id = `${prefixo}-busca`;
    const cheio = jaTem.length >= E.LIMITES.municipios;
    const semLista = !dados.lista;
    const aviso = h('p', { class: 'adicionar__aviso', id: `${id}-aviso`, 'aria-live': 'polite' },
      cheio ? `Até ${E.LIMITES.municipios} municípios por painel.` : semLista ? 'A lista de municípios não carregou. Recarregue a página.' : ajuda);
    const lista = h('ul', { class: 'adicionar__opcoes', id: `${id}-opcoes` });
    const campo = h('input', { id, type: 'search', autocomplete: 'off', spellcheck: 'false', placeholder: 'Ex.: Santos, ou Santos SP',
      'aria-describedby': `${id}-aviso`, disabled: cheio || semLista });
    const botoes = () => [...lista.querySelectorAll('button')];
    const mostrar = () => {
      lista.replaceChildren();
      const achados = C && dados.lista ? BuscaMunicipios.procurar(dados.lista, campo.value) : null;
      if (achados === null) { aviso.textContent = ajuda; return; }
      const livres = achados.filter((m) => !jaTem.includes(m.codigo));
      for (const m of livres.slice(0, 8)) {
        lista.append(h('li', null, h('button', { type: 'button', id: `${id}-${m.codigo}`, 'data-codigo': m.codigo, onclick: () => aoEscolher(m.codigo, id) },
          h('span', null, m.nome), ' ', h('span', { class: 'escudo' }, m.uf))));
      }
      aviso.textContent = livres.length === 0 ? 'Nenhum município com esse nome. Confira a grafia.'
        : livres.length > 8 ? `${livres.length} municípios encontrados. Mostrando os 8 primeiros; digite mais letras.`
          : `${livres.length} ${livres.length === 1 ? 'município encontrado' : 'municípios encontrados'}. Enter escolhe o primeiro.`;
    };
    // A leitura do CNES ou do TSE pode terminar depois de a pessoa ter começado a escrever na tela parcial.
    // Só reaproveita a digitação na mesma atualização, nunca depois de trocar de painel ou de link.
    const anterior = document.getElementById(id);
    campo.geracao = geracao;
    if (anterior?.geracao === geracao && anterior.value && !campo.disabled) {
      campo.value = anterior.value;
      campo.setSelectionRange?.(anterior.selectionStart, anterior.selectionEnd);
      mostrar();
    }
    campo.addEventListener('input', mostrar);
    campo.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        const primeiro = botoes()[0];
        if (primeiro) primeiro.click();
      } else if (e.key === 'ArrowDown' && botoes().length) {
        e.preventDefault();
        botoes()[0].focus();
      }
    });
    lista.addEventListener('keydown', (e) => {
      const b = botoes();
      const i = b.indexOf(document.activeElement);
      if (e.key === 'ArrowDown' && i < b.length - 1) { e.preventDefault(); b[i + 1].focus(); }
      if (e.key === 'ArrowUp') { e.preventDefault(); (i > 0 ? b[i - 1] : campo).focus(); }
      if (e.key === 'Escape') { e.preventDefault(); campo.focus(); }
    });
    return h('div', { class: 'adicionar' }, h('label', { for: id }, rotulo), campo, aviso, lista);
  };

  // A interpretação de um painel, em campos que corrigem a especificação. Mudar um campo troca o endereço.
  const entendido = (i, painel) => {
    const prefixo = `p${i}`;
    const completo = C.comCobertura(catalogo, dados.fichas);
    const coberto = C.serieDa(completo, painel.metrica);
    const posicao = painel.metrica === 'estabelecimentos';
    const anos = anosDaSerie(coberto);
    const codigos = painel.territorio.municipios;
    // O número em destaque é de um município num ano. Com mais anos ele vira linha, e com mais municípios, barras: sem
    // isso, ampliar a consulta pelos campos daria numa recusa.
    const comPeriodo = (de, ate) => ({ ...painel, periodo: { de, ate }, grafico: painel.grafico === 'numero' && de !== ate ? (coberto?.eleicoes ? 'barras' : 'linha') : painel.grafico });
    const comMunicipio = (codigo) => ({ ...painel, territorio: { ...painel.territorio, municipios: [...codigos, codigo] },
      grafico: painel.grafico === 'numero' ? 'barras' : painel.grafico });
    const umaCelula = codigos.length === 1 && painel.periodo.de === painel.periodo.ate;

    const fichas = h('ul', { class: 'municipios-escolhidos' }, codigos.map((codigo) => {
      const m = dados.nomes && dados.nomes.get(codigo);
      return h('li', { class: 'escolhido' },
        m ? h('a', { href: `../municipio/${codigo}/` }, m.nome) : h('span', null, `Código ${codigo}`),
        m ? h('span', { class: 'escudo' }, m.uf) : null,
        codigos.length > 1 ? h('button', { type: 'button', class: 'tirar', id: `${prefixo}-tirar-${codigo}`,
          'aria-label': `Tirar ${C.nomeDe(dados.nomes, codigo)} da consulta`,
          onclick: () => trocar(i, { ...painel, territorio: { ...painel.territorio, municipios: codigos.filter((x) => x !== codigo) } },
            `${prefixo}-busca`, `${C.nomeDe(dados.nomes, codigo)} saiu da consulta.`) }, XIS()) : null);
    }));
    const grafico = h('fieldset', { class: 'entendido__grupo entendido__grafico' }, h('legend', null, 'Gráfico'),
      h('div', { class: 'segmentos' }, E.GRAFICOS.filter((g) => !(posicao || coberto?.eleicoes) || g !== 'linha').map((g) => {
        const id = `${prefixo}-grafico-${g}`;
        const bloqueado = g === 'numero' && !umaCelula && painel.grafico !== 'numero';
        return h('label', { class: 'segmento', for: id },
          h('input', { type: 'radio', name: `${prefixo}-grafico`, id, value: g, checked: painel.grafico === g, disabled: bloqueado,
            'aria-describedby': g === 'numero' ? `${prefixo}-numero-ajuda` : null,
            onchange: () => trocar(i, { ...painel, grafico: g }, id) }),
          h('span', null, g === 'numero' ? 'Número' : C.NOME_DO_GRAFICO[g][0].toUpperCase() + C.NOME_DO_GRAFICO[g].slice(1)));
      })),
      h('p', { class: 'entendido__ajuda', id: `${prefixo}-numero-ajuda` }, posicao ? 'Número em destaque: com um município.' : 'Número em destaque: com um município e um ano.'));

    // A métrica do link que não está no site fica no campo, como está, ao lado das que dá para escolher.
    const nomeNoCampo = (nome) => (Object.hasOwn(catalogo.metricas, nome) ? `${catalogo.metricas[nome].rotulo}${catalogo.metricas[nome].unidade ? C.emUnidade(catalogo.metricas[nome]) : ''}`
      : `"${nome}", que não está publicada no site`);
    // No celular, o campo fechado corta o rótulo inteiro das escolas antes de "municipal". Só o texto da opção é mais curto.
    const nomeNaOpcao = (nome) => {
      if (Object.hasOwn(catalogo.metricas, nome)) {
        if (nome === 'comparecimento_presidente') return 'Comparecimento · Pres., 1º turno';
        if (nome === 'escolas_municipais') return 'Escolas da rede municipal';
        if (nome === 'estabelecimentos') return 'Estabelecimentos de saúde ativos';
      }
      return nomeNoCampo(nome);
    };
    const opcoes = [...new Set([...C.metricas(catalogo), painel.metrica])];
    const escolher = (e) => {
      if (!aceitaPosicao && e.target.value === 'estabelecimentos') {
        e.target.value = painel.metrica;
        recusar({ mensagem: VERSOES }, `${prefixo}-entendido`, `${prefixo}-metrica`);
        return;
      }
      const r = C.trocarMetrica(completo, painel, e.target.value);
      trocar(i, r.painel, `${prefixo}-metrica`, r.aviso, r.aviso);
    };

    return h('form', { class: 'entendido', id: `${prefixo}-entendido`, 'aria-label': `O que foi entendido${atual && atual.paineis.length > 1 ? ` no painel ${i + 1}` : ''}`,
      onsubmit: (e) => e.preventDefault() },
    h('div', { class: 'entendido__grupo' }, C.metricas(catalogo).length > 1
      ? [h('label', { class: 'entendido__rotulo', for: `${prefixo}-metrica` }, 'Métrica'), h('select', { class: 'entendido__metrica', id: `${prefixo}-metrica`, onchange: escolher },
        opcoes.map((nome) => h('option', { value: nome, selected: nome === painel.metrica }, nomeNaOpcao(nome))))]
      : [h('span', { class: 'entendido__rotulo' }, 'Métrica'), h('span', { class: 'entendido__valor' }, nomeNoCampo(painel.metrica))]),
    h('fieldset', { class: 'entendido__grupo' }, h('legend', null, codigos.length > 1 ? 'Municípios' : 'Município'), fichas,
      adicionar(prefixo, codigos, (codigo, foco) => trocar(i, comMunicipio(codigo),
        foco, `${C.nomeDe(dados.nomes, codigo)} entrou na consulta.`), 'Adicionar município')),
    posicao ? h('div', { class: 'entendido__grupo' }, h('span', { class: 'entendido__rotulo' }, 'Posição solicitada'),
      h('span', { class: 'entendido__valor' }, C.textoDoPeriodo(painel.periodo))) :
    h('div', { class: 'entendido__grupo entendido__periodo' }, h('span', { class: 'entendido__rotulo' }, 'Período'),
      seletorDeAno(`${prefixo}-de`, 'de', painel.periodo.de, anos, coberto, (v) => trocar(i,
        comPeriodo(v, Number(v) <= Number(painel.periodo.ate) ? painel.periodo.ate : v), `${prefixo}-de`)),
      seletorDeAno(`${prefixo}-ate`, 'até', painel.periodo.ate, anos, coberto, (v) => trocar(i,
        comPeriodo(Number(v) >= Number(painel.periodo.de) ? painel.periodo.de : v, v), `${prefixo}-ate`))),
    grafico);
  };

  // ---------------------------------------------------------------- pergunta em português

  // Uma pergunta vira um estado, como se a pessoa tivesse preenchido os campos: o resultado diz o que foi entendido, e os
  // campos corrigem. O que não tem resposta, ou tem mais de uma leitura, sai aqui mesmo e não mexe nos painéis abertos.
  let motorDePerguntas = null;
  const responder = (...conteudo) => { document.getElementById('pergunta-resposta').replaceChildren(...conteudo.flat().filter(Boolean)); };
  const perguntar = async (texto) => {
    await carregarBase();
    if (!dados.lista) {
      responder(h('p', null, 'A lista de municípios não carregou, e sem ela não dá para saber de qual município é a pergunta. '), botaoTentar());
      return;
    }
    motorDePerguntas ??= Pergunta.preparar(C.comCobertura(catalogo, dados.fichas), dados.lista);
    const r = motorDePerguntas.interpretar(texto);
    if (r.ok) {
      const estado = E.serializar({ v: E.VERSAO, paineis: [r.painel] });
      if (estado.ok) {
        const havia = atual !== null;
        ir(estado, { nova: true, foco: 'p0-titulo', rolar: 'titulo', entendi: `${r.explicacao} Se não for isso, corrija os campos acima.`,
          aviso: `${r.explicacao}${havia ? ' O botão Voltar do navegador traz a consulta anterior.' : ''}` });
        return;
      }
    }
    const opcoes = (r.opcoes || []).map((o) => ({ texto: o.texto, estado: E.serializar({ v: E.VERSAO, paineis: [o.painel] }) })).filter((o) => o.estado.ok);
    responder(h('p', null, r.mensagem),
      r.tipo === 'sem_resposta' && opcoes.length ? h('p', { class: 'recusa__chamada' }, opcoes.length === 1 ? 'O que dá para ver:' : 'O que dá para ver, se ajudar:') : null,
      opcoes.length ? h('ul', { class: 'sugestoes' }, opcoes.map((o) => h('li', null, h('a', { href: href(o.estado.texto) }, o.texto, SETA())))) : null);
  };
  const EXEMPLOS = ['população de Natal', 'moradores de Santos e Guarujá desde 2019'];
  const montarPergunta = () => {
    if (!lugarDaPergunta || typeof Pergunta === 'undefined') return;
    const descricoes = { populacao_estimada: 'a população estimada', pib: 'o PIB', pib_per_capita: 'o PIB per capita',
      bovinos: 'o efetivo bovino', ovinos: 'o efetivo ovino', escolas_municipais: 'o número de escolas da rede municipal' };
    const assuntos = C.juntar(C.metricas(catalogo).map((id) => descricoes[id]).filter(Boolean));
    const campo = h('input', { id: 'pergunta-texto', type: 'text', maxlength: '200', autocomplete: 'off', enterkeyhint: 'search',
      placeholder: `Ex.: ${EXEMPLOS[0]}`, 'aria-describedby': 'pergunta-ajuda' });
    lugarDaPergunta.replaceChildren(h('form', { class: 'pergunta', 'aria-label': 'Perguntar em português', onsubmit: (e) => { e.preventDefault(); perguntar(campo.value); } },
      h('label', { for: 'pergunta-texto' }, 'Pergunte em português'),
      h('div', { class: 'pergunta__linha' }, campo, h('button', { type: 'submit', class: 'acao acao--forte', id: 'pergunta-enviar' }, 'Perguntar')),
      h('p', { class: 'pergunta__ajuda', id: 'pergunta-ajuda' }, `Responde sobre ${assuntos} dos municípios. Também vale "${EXEMPLOS[1]}".`),
      h('div', { class: 'pergunta__resposta', id: 'pergunta-resposta', role: 'status' })));
  };

  // ---------------------------------------------------------------- desenho

  const MIN_LARGURA = 260;
  const largura = (caixa) => Math.max(MIN_LARGURA, Math.floor(caixa.getBoundingClientRect().width));
  const svgNovo = (W, H) => s('svg', { viewBox: `0 0 ${W} ${H}`, width: W, height: H, 'aria-hidden': 'true', class: 'grafico' });
  const larguraDoTexto = (texto) => texto.length * 6.6;
  const NOME_DA_FAIXA = { sem_dado: 'sem estimativa', fora_da_cobertura: 'ainda sem dado', tabela_retida: 'tabela não publicada', lacuna_anual: 'ano sem publicação' };

  // Linha ou colunas de uma série no tempo. Cada ano é uma faixa da mesma largura, também os que não têm dado:
  // o espaço do tempo fica honesto. A linha se interrompe nas quebras e nos anos sem valor.
  const serie = (caixa, o) => {
    const W = largura(caixa);
    const H = o.altura;
    const colunas = o.tipo === 'colunas';
    const valores = o.pontos.filter((p) => p.valor !== null).map((p) => p.valor);
    let e = C.escala(0, 1, true);
    if (valores.length && colunas) e = C.escala(Math.min(...valores), Math.max(...valores), true);
    else if (valores.length && !(o.metrica.unidade === 'escolas' && valores.every((v) => v === 0))) {
      // Uma série só de zeros fica no eixo de 0 a 1: número de escolas não desce abaixo de zero.
      const d = C.dominioDaLinha(Math.min(...valores), Math.max(...valores));
      e = C.escala(d.lo, d.hi, false);
    }
    const fmt = C.formatoDoEixo(e.fim, o.metrica);
    const esq = 8 + Math.max(...e.marcas.map((m) => larguraDoTexto(fmt(m))));
    const dir = colunas ? 6 : 14;
    const topo = 34;
    const base = H - 26;
    const passo = (W - esq - dir) / o.anos.length;
    // Nas eleições o eixo tem uma coluna por pleito, sem anos intermediários.
    const x = (ano) => esq + ((o.metrica.base === 'tse_resultados' ? o.anos.indexOf(ano) : ano - o.anos[0]) + 0.5) * passo;
    const y = (v) => base - ((base - topo) * (v - e.inicio)) / (e.fim - e.inicio);
    const zero = colunas ? y(0) : base;
    const svg = svgNovo(W, H);
    for (const m of e.marcas) {
      s('line', { class: 'grade', x1: esq, x2: W - dir, y1: y(m), y2: y(m) }, svg);
      s('text', { class: 'eixo', x: esq - 8, y: y(m) + 4, 'text-anchor': 'end' }, svg, fmt(m));
    }
    // Faixas dos anos sem dado, com o nome quando cabe.
    let grupo = null;
    const faixas = [];
    for (const p of o.pontos) {
      const tipo = Object.hasOwn(NOME_DA_FAIXA, p.situacao) ? p.situacao : null;
      if (tipo && grupo && grupo.tipo === tipo) grupo.ate = p.ano;
      else if (tipo) faixas.push(grupo = { tipo, de: p.ano, ate: p.ano });
      else grupo = null;
    }
    for (const f of faixas) {
      const x0 = esq + (f.de - o.anos[0]) * passo;
      const w = (f.ate - f.de + 1) * passo;
      s('rect', { class: 'faixa', x: x0, y: topo - 6, width: w, height: base - topo + 6 }, svg);
      const texto = NOME_DA_FAIXA[f.tipo];
      if (w >= larguraDoTexto(texto) + 8) s('text', { class: 'eixo', x: x0 + w / 2, y: base - 8, 'text-anchor': 'middle' }, svg, texto);
    }
    // Quebras de série: um fio entre o último ano de um trecho e o primeiro do seguinte.
    for (const q of o.quebras) {
      if (q <= o.anos[0] || q > o.anos[o.anos.length - 1]) continue;
      const xq = esq + (q - o.anos[0]) * passo;
      s('line', { class: 'quebra', x1: xq, x2: xq, y1: topo - 20, y2: base }, svg);
      const ancora = xq < esq + 30 ? 'start' : xq > W - dir - 30 ? 'end' : 'middle';
      s('text', { class: 'eixo quebra__rotulo', x: xq, y: topo - 23, 'text-anchor': ancora }, svg, `quebra ${q}`);
    }
    // Anos no eixo: todos, se couberem; senão, um sim e outro não, sempre com o último.
    const cada = Math.ceil(36 / passo);
    o.anos.forEach((ano, k) => {
      const ultimo = k === o.anos.length - 1;
      if ((k % cada === 0 && !(o.anos.length - 1 - k < cada && !ultimo)) || ultimo) {
        s('text', { class: 'eixo', x: x(ano), y: base + 18, 'text-anchor': 'middle' }, svg, String(ano));
      }
    });
    if (colunas) {
      const w = Math.max(2, Math.min(24, passo - 4));
      for (const p of o.pontos) {
        if (p.valor === null) continue;
        if (p.valor < 0) {
          s('path', { class: 'barra', d: `M${x(p.ano) - w / 2},${zero}h${w}V${y(p.valor)}h${-w}z` }, svg);
          continue;
        }
        const alto = Math.max(1, zero - y(p.valor));
        const r = Math.min(4, w / 2, alto);
        const x0 = x(p.ano) - w / 2;
        s('path', { class: 'barra', d: `M${x0},${zero}v${-(alto - r)}q0,${-r} ${r},${-r}h${w - 2 * r}q${r},0 ${r},${r}v${alto - r}z` }, svg);
      }
    } else {
      for (const trecho of C.segmentos(o.pontos)) {
        if (trecho.length > 1) {
          s('path', { class: 'linha', d: trecho.map((p, k) => `${k ? 'L' : 'M'}${x(p.ano).toFixed(1)},${y(p.valor).toFixed(1)}`).join('') }, svg);
        }
      }
      for (const p of o.pontos) if (p.valor !== null) s('circle', { class: 'ponto', cx: x(p.ano), cy: y(p.valor), r: 4 }, svg);
    }
    s('line', { class: 'base', x1: esq, x2: W - dir, y1: zero, y2: zero }, svg);
    // O último valor, escrito na ponta: os outros ficam no eixo, na dica e na tabela.
    const ultimo = [...o.pontos].reverse().find((p) => p.valor !== null);
    if (ultimo) {
      const texto = C.formatar(o.metrica, ultimo.valor);
      const xu = Math.min(x(ultimo.ano) + 6, W - 2);
      const yu = colunas ? y(ultimo.valor) - 8 : y(ultimo.valor) - 10;
      s('text', { class: 'valor', x: xu, y: Math.max(12, yu), 'text-anchor': 'end' }, svg, texto);
    }
    const mira = s('line', { class: 'mira', x1: 0, x2: 0, y1: topo - 6, y2: base, visibility: 'hidden' }, svg);
    caixa.alvos = o.pontos.map((p) => ({ x: x(p.ano), y: p.valor === null ? null : y(p.valor), texto: o.dica(p) }));
    caixa.mira = (k) => {
      if (k === null) { mira.setAttribute('visibility', 'hidden'); return; }
      mira.setAttribute('x1', caixa.alvos[k].x);
      mira.setAttribute('x2', caixa.alvos[k].x);
      mira.setAttribute('visibility', 'visible');
    };
    caixa.eixo = 'x';
    return svg;
  };

  // Barras horizontais, uma por município, num ano só. Partem do zero; o valor fica na ponta. Valor negativo, que só o PIB
  // tem, e em um município, fica só escrito: não há barra para a direita que o represente.
  const barras = (caixa, itens, metrica) => {
    const W = largura(caixa);
    const estreito = W < 520;
    const valores = itens.filter((i) => i.valor !== null).map((i) => i.valor);
    const maximo = Math.max(1, ...valores);
    const esq = estreito ? 0 : Math.min(220, 12 + Math.max(...itens.map((i) => larguraDoTexto(i.rotulo))));
    const folga = Math.max(...[maximo, ...valores].map((v) => larguraDoTexto(C.formatar(metrica, v)))) + 12;
    const linha = estreito ? 44 : 30;
    const H = linha * itens.length + 8;
    const util = W - esq - folga;
    const svg = svgNovo(W, H);
    caixa.alvos = [];
    itens.forEach((item, k) => {
      const y0 = 4 + k * linha;
      const yb = estreito ? y0 + 20 : y0 + 5;
      s('text', { class: 'rotulo', x: estreito ? 0 : esq - 10, y: estreito ? y0 + 13 : y0 + 18, 'text-anchor': estreito ? 'start' : 'end' }, svg, item.rotulo);
      if (item.valor === null) {
        s('text', { class: 'eixo', x: esq, y: yb + 13 }, svg, C.naCelula(metrica, item.situacao));
      } else {
        const w = item.valor < 0 ? 0 : Math.max(1, (util * item.valor) / maximo);
        const r = Math.min(4, w);
        if (w) s('path', { class: 'barra', d: `M${esq},${yb}h${w - r}q${r},0 ${r},${r}v${18 - 2 * r}q0,${r} ${-r},${r}h${-(w - r)}z` }, svg);
        s('text', { class: 'valor', x: esq + w + 6, y: yb + 13 }, svg, C.formatar(metrica, item.valor));
      }
      caixa.alvos.push({ x: esq + 4, y: y0 + linha / 2, altura: linha, texto: item.dica });
    });
    if (!estreito) s('line', { class: 'base', x1: esq + 0.5, x2: esq + 0.5, y1: 2, y2: H - 2 }, svg);
    const mira = s('rect', { class: 'mira', x: 0, width: W, height: linha, fill: 'none', visibility: 'hidden' }, svg);
    caixa.mira = (k) => {
      if (k !== null) mira.setAttribute('y', caixa.alvos[k].y - linha / 2);
      mira.setAttribute('visibility', k === null ? 'hidden' : 'visible');
    };
    caixa.eixo = 'y';
    return svg;
  };

  // Uma só dica e uma só mira ativa, mesmo ao passar de um painel a outro.
  const dica = h('div', { class: 'dica', hidden: true });
  document.body.append(dica);
  let ativa = null;
  let toque = null;
  const esconderDica = () => {
    toque = null;
    if (!ativa) return;
    ativa.mira(null);
    ativa = null;
    dica.hidden = true;
  };
  window.addEventListener('pointerdown', esconderDica, true);
  window.addEventListener('keydown', (e) => { if (e.key === 'Escape') esconderDica(); }, true);
  window.addEventListener('scroll', esconderDica, true);
  window.visualViewport?.addEventListener('scroll', esconderDica);
  window.visualViewport?.addEventListener('resize', esconderDica);

  const mostrarDica = (caixa, k) => {
    if (ativa !== caixa) esconderDica();
    const svg = caixa.querySelector('svg');
    const r = svg.getBoundingClientRect();
    const escala = r.width / svg.viewBox.baseVal.width;
    const alvo = caixa.alvos[k];
    const cx = r.left + alvo.x * escala;
    const cy = r.top + (alvo.y === null ? r.height / 2 : alvo.y * escala);
    const tela = window.visualViewport || { offsetLeft: 0, offsetTop: 0, width: window.innerWidth, height: window.innerHeight };
    const topo = tela.offsetTop + 8;
    const base = tela.offsetTop + tela.height - 8;
    // Home e End podem alcançar uma barra fora da janela. A leitura continua, sem soltar a dica da mira.
    const fora = caixa.eixo === 'y' ? cy < tela.offsetTop || cy > tela.offsetTop + tela.height
      : cx < tela.offsetLeft || cx > tela.offsetLeft + tela.width;
    if (fora || r.bottom <= topo || r.top >= base) { esconderDica(); return; }
    ativa = caixa;
    caixa.mira(k);
    dica.textContent = alvo.texto;
    dica.style.maxWidth = `min(18rem, ${tela.width - 16}px)`;
    dica.hidden = false;
    const x = Math.min(cx + 14, tela.offsetLeft + tela.width - dica.offsetWidth - 8);
    // Nas barras estreitas o nome fica acima do valor. Deixe livre a linha inteira, inclusive na última barra.
    const distancia = alvo.altura ? alvo.altura * escala / 2 + 6 : 14;
    const acima = cy - distancia - dica.offsetHeight;
    const abaixo = cy + distancia;
    const limite = base - dica.offsetHeight;
    const y = acima >= Math.max(topo, r.top) || abaixo > limite ? acima : abaixo;
    dica.style.left = `${Math.max(tela.offsetLeft + 8, x)}px`;
    dica.style.top = `${Math.max(topo, Math.min(y, limite))}px`;
  };
  const interativo = (caixa, rotulo) => {
    const leitura = h('p', { class: 'sr-only', 'aria-live': 'polite' });
    caixa.setAttribute('tabindex', '0');
    caixa.setAttribute('role', 'group');
    caixa.setAttribute('aria-label', `${rotulo} Use as setas para ler os valores; a tabela abaixo tem os mesmos números.`);
    caixa.after(leitura);
    let indice = null;
    const ler = (k) => {
      indice = k;
      mostrarDica(caixa, k);
      leitura.textContent = caixa.alvos[k].texto;
    };
    const proximo = (e) => {
      const svg = caixa.querySelector('svg');
      const r = svg.getBoundingClientRect();
      const escalaX = r.width / svg.viewBox.baseVal.width;
      const pos = caixa.eixo === 'x' ? (e.clientX - r.left) / escalaX : (e.clientY - r.top) / escalaX;
      let melhor = 0;
      caixa.alvos.forEach((a, k) => {
        if (Math.abs((caixa.eixo === 'x' ? a.x : a.y) - pos) < Math.abs((caixa.eixo === 'x' ? caixa.alvos[melhor].x : caixa.alvos[melhor].y) - pos)) melhor = k;
      });
      return melhor;
    };
    // O navegador continua livre para rolar e ampliar. Um segundo dedo cancela o primeiro no pointerdown global.
    const arrastou = (e) => Math.hypot(e.clientX - toque.x, e.clientY - toque.y) > 8;
    caixa.addEventListener('pointerdown', (e) => {
      if (e.pointerType === 'touch' && e.isPrimary) toque = { id: e.pointerId, x: e.clientX, y: e.clientY };
    });
    caixa.addEventListener('pointermove', (e) => {
      if (e.pointerType !== 'touch') mostrarDica(caixa, proximo(e));
      else if (toque && toque.id === e.pointerId && arrastou(e)) toque = null;
    });
    caixa.addEventListener('pointercancel', esconderDica);
    caixa.addEventListener('pointerup', (e) => {
      if (!toque || toque.id !== e.pointerId) return;
      if (!arrastou(e)) ler(proximo(e));
      toque = null;
    });
    caixa.addEventListener('pointerleave', (e) => { if (e.pointerType !== 'touch' && ativa === caixa) esconderDica(); });
    caixa.addEventListener('keydown', (e) => {
      if (!caixa.alvos || !caixa.alvos.length) return;
      const n = caixa.alvos.length;
      const antes = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
      if (antes === undefined && e.key !== 'Home' && e.key !== 'End') return;
      e.preventDefault();
      ler(e.key === 'Home' ? 0 : e.key === 'End' ? n - 1 : indice === null ? (antes > 0 ? 0 : n - 1) : Math.min(n - 1, Math.max(0, indice + antes)));
    });
    caixa.addEventListener('blur', () => { if (ativa === caixa) esconderDica(); indice = null; });
  };

  // Cada caixa guarda como se desenhar: na mudança de largura, desenha de novo.
  const desenhar = (caixa) => {
    const W = largura(caixa);
    if (caixa.dataset.largura === String(W) && caixa.querySelector('svg')) return;
    if (ativa === caixa) esconderDica();
    caixa.dataset.largura = String(W);
    caixa.replaceChildren(caixa.desenho(caixa));
  };
  let espera;
  window.addEventListener('resize', () => {
    esconderDica();
    clearTimeout(espera);
    espera = setTimeout(() => raiz.querySelectorAll('.grafico-consulta').forEach(desenhar), 150);
  });
  const novaCaixa = (desenho, rotulo, extra) => {
    const caixa = h('div', { class: 'grafico-consulta', 'data-titulo': extra || '' });
    caixa.desenho = desenho;
    return { caixa, depois: () => { desenhar(caixa); interativo(caixa, rotulo); } };
  };

  // ---------------------------------------------------------------- resultado

  const unidade = (metrica) => metrica.unidade || '';

  // A legenda também acompanha o PNG. Um espaço na linha não basta para dizer por que não há ponto.
  // A razão que vale para o ano inteiro sai uma vez, sem o nome de cada município.
  const legendaDosSinais = (modelo) => modelo.rebanho || modelo.rede || modelo.eleicoes ? modelo.municipios.flatMap((codigo, k) =>
    Object.entries(C.ESTADOS).flatMap(([situacao, texto]) => {
      const anos = modelo.anos.filter((ano) => modelo.celulas[codigo][ano].situacao === situacao);
      const doAno = C.DO_ANO_INTEIRO.includes(situacao);
      const nome = modelo.municipios.length > 1 && !doAno ? `${C.nomeDe(dados.nomes, codigo)} · ` : '';
      return anos.length && !(doAno && k) ? [`${nome}${C.faixas(anos)}: ${texto}`] : [];
    })) : [];
  const REDE_MUNICIPAL = 'Conta só as escolas que dependem da prefeitura. Não é o total de escolas do município.';
  const anosSemColeta = (modelo, ficha) => (modelo.rede ? modelo.coletados.filter((ano) => !ficha.anos[ano].coletado_em) : []);

  const dicaDoPonto = (metrica, nome, ressalvas) => (p) => {
    const quebra = ressalvas.some((r) => r.tipo === 'quebra_de_serie' && Number(r.a_partir_de) === p.ano);
    const valor = C.ESTADOS[p.situacao] || (p.valor === null ? C.naCelula(metrica, p.situacao) : C.comUnidade(metrica, p.valor));
    return `${valor} · ${nome ? `${nome}, ` : ''}${p.ano}${quebra ? ' · começo de trecho, depois de quebra de série' : ''}`;
  };

  const figura = (painel, modelo, metrica, ressalvas, depois) => {
    const quebras = ressalvas.filter((r) => r.tipo === 'quebra_de_serie').map((r) => Number(r.a_partir_de));
    const nomes = dados.nomes;
    const varios = modelo.municipios.length > 1;
    const umAno = modelo.anos.length === 1;
    const correntes = ressalvas.some((r) => r.tipo === 'precos_correntes');
    const elementos = [];
    if (painel.grafico === 'numero') {
      const codigo = modelo.municipios[0];
      const c = modelo.celulas[codigo][modelo.anos[0]];
      return [h('figure', { class: 'destaque' },
        c.valor === null ? h('p', { class: 'destaque__numero destaque__numero--ausente' }, C.naCelula(metrica, c.situacao))
          : C.emReais(metrica) ? h('p', { class: 'destaque__numero destaque__numero--reais' }, h('data', { value: String(c.valor) }, C.formatar(metrica, c.valor)))
            : h('p', { class: 'destaque__numero' }, h('data', { value: String(c.valor) }, C.formatar(metrica, c.valor)), ' ', h('span', { class: 'destaque__unidade' }, C.unidadeDe(metrica, c.valor))),
        c.valor === null && modelo.rede ? h('p', { class: 'nota' }, `A ausência não é zero: ${c.situacao === 'sem_rede_municipal'
          ? 'a tabela do Inep traz o município neste ano, mas sem nenhuma linha da rede municipal.' : 'o município não está na tabela do Inep neste ano.'}`) : null,
        c.valor === null && !modelo.rebanho && !modelo.rede && !modelo.posicao && !modelo.eleicoes ? h('p', { class: 'nota' }, `A ausência não é zero: o IBGE não publicou ${C.termo(metrica)} para este município neste ano.`) : null)];
    }
    if (painel.grafico === 'tabela') return [];
    const rotuloDoGrafico = painel.grafico === 'linha' && !umAno ? 'Gráfico de linha' : painel.grafico === 'barras' && !umAno ? 'Gráfico de colunas' : 'Gráfico de barras';
    if (umAno) {
      // Num ano só, a comparação é entre municípios: barras, do maior para o menor.
      const itens = modelo.municipios.map((codigo) => {
        const c = modelo.celulas[codigo][modelo.anos[0]];
        const nome = C.nomeDe(nomes, codigo);
        return { rotulo: nome, valor: c.valor, situacao: c.situacao,
          dica: dicaDoPonto(metrica, nome, [])({ ...c, ano: modelo.anos[0] }) };
      }).sort((a, b) => (a.valor === null) - (b.valor === null) || b.valor - a.valor);
      if (painel.grafico === 'linha') {
        elementos.push(h('p', { class: 'nota-grafico' }, 'Com um ano só, a linha seria um ponto por município: as barras mostram os mesmos valores. Escolha um período para ver a linha.'));
      }
      const { caixa, depois: d } = novaCaixa((cx) => barras(cx, itens, metrica), `${rotuloDoGrafico}: ${C.nomeDaMetrica(catalogo, painel.metrica).replace(/,$/, '')}, ${modelo.anos[0]}.`);
      depois.push(d);
      elementos.push(h('figure', { class: 'figura' }, caixa));
      return elementos;
    }
    const tipo = painel.grafico === 'barras' ? 'colunas' : 'linha';
    const pontosDe = (codigo) => modelo.anos.map((ano) => ({ ano, ...modelo.celulas[codigo][ano] }));
    if (!varios) {
      const codigo = modelo.municipios[0];
      const variacao = C.textoDasVariacoes(pontosDe(codigo));
      if (variacao) elementos.push(h('p', { class: 'variacao' }, h('span', { class: 'variacao__rotulo' },
        `Variação em cada trecho contínuo da linha${correntes ? ', com a inflação incluída' : ''}: `), variacao));
      const { caixa, depois: d } = novaCaixa((cx) => serie(cx, { metrica, anos: modelo.anos, pontos: pontosDe(codigo), tipo, quebras, altura: 260,
        dica: dicaDoPonto(metrica, null, ressalvas) }), `${rotuloDoGrafico}: ${C.titulo(catalogo, painel, nomes)}.`);
      depois.push(d);
      caixa.dataset.variacao = variacao;
      elementos.push(h('figure', { class: 'figura' }, caixa));
    } else {
      // Um gráfico por município, cada um na própria escala: um município de 5 mil habitantes ao lado de um
      // de 11 milhões viraria uma reta no chão. A comparação entre eles fica nas barras de um ano e na tabela.
      elementos.push(h('p', { class: 'nota-grafico' }, (tipo === 'linha'
        ? `Um gráfico por município. Cada eixo cobre pelo menos ${Math.round(C.FAIXA_MINIMA * 100)}% do maior valor do município no período, `
          + 'para que uma variação pequena não pareça grande; quando os valores cabem nessa faixa, a mesma variação percentual tem a mesma '
          + 'altura em todos os gráficos. '
        : 'Um gráfico por município, cada um na própria escala, a partir do zero. ')
        + (modelo.eleicoes ? 'Cada coluna representa uma eleição.' : `A porcentagem é medida em cada trecho contínuo, nunca através de uma quebra ou de um ano sem ${C.termo(metrica)}.`)
        + `${correntes ? ' Os valores são correntes: a variação entre anos inclui a inflação.' : ''}`));
      elementos.push(h('div', { class: 'multiplos' }, modelo.municipios.map((codigo) => {
        const nome = C.nomeDe(nomes, codigo);
        const { caixa, depois: d } = novaCaixa((cx) => serie(cx, { metrica, anos: modelo.anos, pontos: pontosDe(codigo), tipo, quebras, altura: 200,
          dica: dicaDoPonto(metrica, nome, ressalvas) }), `${rotuloDoGrafico}: ${C.nomeDaMetrica(catalogo, painel.metrica)} de ${nome}, ${C.textoDoPeriodo(painel.periodo)}.`, nome);
        depois.push(d);
        const variacao = C.textoDasVariacoes(pontosDe(codigo));
        caixa.dataset.variacao = variacao;
        return h('figure', { class: 'multiplo' }, h('figcaption', null, h('span', { class: 'multiplo__titulo' }, nome),
          variacao ? h('span', { class: 'variacao' }, variacao) : null), caixa);
      })));
    }
    // A legenda diz o que cada marca quer dizer, e só o que aparece no gráfico.
    const tem = (situacao) => modelo.municipios.some((codigo) => modelo.anos.some((ano) => modelo.celulas[codigo][ano].situacao === situacao));
    const itens = [];
    if (quebras.length) itens.push(h('span', { class: 'item' }, h('span', { class: 'chave chave--quebra' }), 'Quebra de série: os valores de um lado e do outro não se comparam'));
    if (tem('sem_dado')) itens.push(h('span', { class: 'item' }, h('span', { class: 'chave chave--faixa' }), 'Ano sem estimativa do IBGE'));
    if (tem('fora_da_cobertura')) itens.push(h('span', { class: 'item' }, h('span', { class: 'chave chave--faixa' }), 'Ano ainda sem dado'));
    if (tem('sem_estimativa')) itens.push(h('span', { class: 'item' }, `Sem ${tipo === 'linha' ? 'ponto' : 'coluna'}: sem ${C.termo(metrica)} para o município no ano`));
    if (tipo === 'linha' && !varios) itens.push(h('span', { class: 'item' }, `Eixo com pelo menos ${Math.round(C.FAIXA_MINIMA * 100)}% do maior valor do período`));
    if (itens.length) elementos.push(h('p', { class: 'legenda-consulta' }, itens));
    return elementos;
  };

  const ausenciasMunicipais = (modelo, metrica) => modelo.municipios.flatMap((codigo) => {
    const sem = modelo.anos.filter((ano) => modelo.celulas[codigo][ano].situacao === 'sem_estimativa');
    return sem.length ? [`${C.nomeDe(dados.nomes, codigo)} sem ${C.termo(metrica)}: ${C.faixas(sem)}.`] : [];
  });

  const alcanceDaNota = (r) => C.juntar(r.municipios.map((m) => C.nomeDe(dados.nomes, m)))
    + (r.periodos ? ` em ${C.juntar(r.periodos)}` : '');

  // As ressalvas da validação, junto do resultado: quebras com os documentos, anos sem dado, notas de município.
  // Mais as ausências que os dados mostram: município sem estimativa em algum ano.
  const blocoRessalvas = (i, modelo, ressalvas, metrica) => {
    const itens = ressalvas.map((r) => {
      if (r.tipo === 'quebra_de_serie') {
        return h('li', null, h('strong', null, `Quebra de série em ${r.a_partir_de}. `), r.texto,
          r.documentos ? h('span', { class: 'documentos' }, ' Documentos do IBGE: ',
            r.documentos.map((d, k) => [k ? '; ' : '', h('a', { href: d.url }, d.titulo)]), '.') : null);
      }
      if (r.tipo === 'sem_dado') return h('li', null, h('strong', null, `Sem dado em ${C.juntar(r.periodos)}. `), r.texto || '');
      if (r.tipo === 'fora_da_cobertura') return h('li', null, h('strong', null, 'Depois do último ano coletado. '), r.texto);
      if (r.tipo === 'nota_do_municipio') {
        return h('li', null, h('strong', null, `${alcanceDaNota(r)}. `), r.texto);
      }
      return h('li', null, h('strong', null, r.tipo === 'precos_correntes' ? 'A variação entre anos inclui a inflação. ' : `${r.resumo}. `), r.texto);
    });
    for (const texto of ausenciasMunicipais(modelo, metrica)) {
      itens.push(h('li', null, h('strong', null, texto + ' '),
        'A tabela do IBGE não traz valor para o município nesses anos. A ausência não é zero.'));
    }
    if (modelo.rede) {
      itens.unshift(h('li', null, h('strong', null, 'Só a rede municipal. '), REDE_MUNICIPAL));
      if (modelo.municipios.some((codigo) => modelo.coletados.some((ano) => modelo.celulas[codigo][ano].valor === null))) {
        itens.push(h('li', null, h('strong', null, 'Sem número não é zero. '),
          'O município pode estar na tabela do ano só com outras redes, ou não estar nela. A tabela abaixo diz qual é o caso em cada ano.'));
      }
    }
    if (modelo.eleicoes) {
      if (modelo.mantida) itens.push(h('li', null, 'A atualização do TSE falhou. O site manteve a versão anterior.'));
      itens.push(...metrica.ressalvas.map((t) => h('li', null, t)));
      if (modelo.municipios.some((codigo) => modelo.anos.some((ano) => modelo.celulas[codigo][ano].valor === null))) {
        itens.push(h('li', null, 'A ausência não é zero. A tabela indica onde não houve eleição ou faltou o município na coleta.'));
      }
    }
    if (modelo.posicao) {
      if (modelo.mantida) itens.push(h('li', null, h('strong', null, C.MANTIDA)));
      itens.push(...metrica.ressalvas.map((t) => h('li', null, t)));
      if (modelo.municipios.some((codigo) => modelo.celulas[codigo][modelo.posicao].valor === null)) {
        itens.push(h('li', null, 'Município sem linha no cadastro nesta posição. A ausência não é zero.'));
      }
    }
    if (!itens.length) return null;
    return h('section', { class: 'ressalvas', 'aria-labelledby': `p${i}-ressalvas` },
      h('h3', { id: `p${i}-ressalvas` }, 'Antes de comparar'), h('ul', null, itens));
  };

  // A tabela com os mesmos valores do gráfico: anos nas linhas, municípios nas colunas. Quando o período
  // atravessa uma quebra, cada trecho comparável abre com uma linha que diz de onde até onde ele vai.
  const celulaDaTabela = (metrica, c) => (c.valor === null ? h('td', { class: 'ausente' }, C.naCelula(metrica, c.situacao))
    : h('td', null, h('data', { value: String(c.valor) }, C.ESTADOS[c.situacao] || C.formatar(metrica, c.valor))));
  const tabela = (i, painel, modelo, metrica) => {
    const nomes = dados.nomes;
    const grupos = C.trechos(modelo);
    const comQuebra = new Set(grupos.filter((g) => g.tipo === 'linha').map((g) => g.comparavel)).size > 1;
    const ref = modelo.referencias;
    const locais = ref ? [...new Set(modelo.municipios.map((c) => C.ufDoPib(modelo, c))), 'BR'] : [];
    const rotulo = (local) => `${local === 'BR' ? 'Brasil' : local || 'UF'} (cálculo)`;
    const calculo = (local, ano) => {
      const r = C.referencia(modelo, ano, local);
      return r.motivo ? h('td', { class: 'ausente' }, r.motivo)
        : h('td', null, h('data', { value: String(r.reais) }, C.formatar({ ...metrica, casas: 0 }, r.reais)));
    };
    const colunas = modelo.municipios.length + locais.length + 1;
    const corpo = grupos.map((g, k) => {
      const linhas = g.anos.map((ano) => h('tr', null, h('th', { scope: 'row' }, String(ano)),
        modelo.municipios.map((codigo) => celulaDaTabela(metrica, modelo.celulas[codigo][ano])), locais.map((local) => calculo(local, ano))));
      if (!comQuebra) return linhas;
      const de = g.anos[0];
      const ate = g.anos[g.anos.length - 1];
      const anos = de === ate ? String(de) : `${de} a ${ate}`;
      const texto = g.tipo === 'linha' ? `${k && grupos.slice(0, k).some((x) => x.tipo === 'linha') ? 'Depois da quebra de série: ' : ''}${anos}, comparáveis entre si`
        : g.tipo === 'sem_dado' ? `${anos}: sem estimativa do IBGE` : `${anos}: ainda sem dado`;
      return [h('tr', { class: 'trecho' }, h('th', { scope: 'rowgroup', colspan: String(colunas) }, texto)), ...linhas];
    });
    const id = `p${i}-tabela`;
    const legenda = h('p', { class: 'tabela__titulo', id: `${id}-legenda` },
      `Tabela: ${C.minuscula(metrica.rotulo)}${C.emUnidade(metrica)}, ${C.listaDeMunicipios(modelo.municipios, nomes, 10)}, ${C.textoDoPeriodo(painel.periodo)}`);
    const ano = modelo.anos[0];
    const umAno = modelo.anos.length === 1 && (modelo.municipios.length > 1 || ref || modelo.posicao);
    const cabeca = umAno ? h('tr', null, h('th', { scope: 'col' }, ref ? 'Território' : 'Município'), h('th', { scope: 'col' }, modelo.posicao ? E.data(ano) : String(ano)))
      : h('tr', null, h('th', { scope: 'col' }, 'Ano'), modelo.municipios.map((codigo) => h('th', { scope: 'col' }, C.nomeDe(nomes, codigo))),
        locais.map((local) => h('th', { scope: 'col' }, rotulo(local))));
    const linhas = umAno ? [
      modelo.municipios.map((codigo) => h('tr', null, h('th', { scope: 'row' }, C.nomeDe(nomes, codigo)), celulaDaTabela(metrica, modelo.celulas[codigo][ano]))),
      locais.map((local) => h('tr', null, h('th', { scope: 'row' }, rotulo(local)), calculo(local, ano))),
    ] : corpo;
    const nota = painel.metrica === 'pib_per_capita' ? h('p', { class: 'nota-grafico', id: `${id}-base` },
      ref ? [C.baseDoPib(modelo), ' O IBGE publica o valor municipal por habitante. O site calcula as referências da UF e do Brasil em reais inteiros.']
        : 'A ficha desta edição não permite confirmar a população usada nem calcular referências para a UF e o Brasil.') : null;
    return [legenda, nota, h('div', { class: 'rolagem', role: 'region', 'aria-labelledby': `${id}-legenda`, tabindex: '0' },
      h('table', { class: 'tabela tabela--consulta', id, 'aria-labelledby': `${id}-legenda`, 'aria-describedby': nota ? `${id}-base` : null },
        h('thead', null, cabeca), h('tbody', null, linhas)))].filter(Boolean);
  };

  const datasDaColeta = (modelo, ficha) => {
    if (modelo.posicao || modelo.eleicoes) return C.dataHora(ficha.coletado_em);
    const datas = [...new Set(modelo.coletados.map((ano) => ficha.anos[ano].coletado_em))]
      .filter((d) => Number.isFinite(Date.parse(d))).sort((a, b) => Date.parse(a) - Date.parse(b));
    if (!datas.length) return '';
    return datas.length === 1 ? C.dataHora(datas[0]) : `De ${C.dataHora(datas[0])} a ${C.dataHora(datas[datas.length - 1])}`;
  };

  // A fonte das escolas: o .zip do Inep e o Parquet do site são arquivos diferentes, um de cada por ano.
  const fonteDasEscolas = (modelo, metrica, c, ficha) => {
    const f = metrica.fonte;
    const datas = datasDaColeta(modelo, ficha);
    const semColeta = anosSemColeta(modelo, ficha);
    const comOrigem = modelo.coletados.filter((ano) => ficha.anos[ano].valores_desde);
    const semOrigem = modelo.coletados.filter((ano) => !ficha.anos[ano].valores_desde);
    const linha = (dt, ...dd) => [h('dt', null, dt), h('dd', null, ...dd)];
    const links = (endereco) => modelo.coletados.map((ano, k) => [k ? ', ' : '', h('a', { href: endereco(ficha.anos[ano]) }, String(ano))]);
    const s = ficha.supressao;
    return h('details', { class: 'fonte' },
      h('summary', null, 'Fonte e método', SETA()),
      h('section', { class: 'fonte__bloco' },
        h('dl', { class: 'ficha' },
          linha('Órgão e pesquisa', `${f.orgao}, ${f.pesquisa}.`),
          linha('Acesso', 'Microdados oficiais do Inep em .zip, por ano: ', links((i) => i.url), '.'),
          linha('Período de referência', C.faixas(modelo.coletados)),
          linha('Coleta', [datas && `${datas}.`, semColeta.length && `A data de coleta de ${C.faixas(semColeta)} não foi guardada.`].filter(Boolean).join(' ')),
          linha('Alteração na origem', [comOrigem.length && `${comOrigem.map((ano) => `${ano}: ${C.dataHora(ficha.anos[ano].valores_desde)}`).join('; ')}.`,
            semOrigem.length && `A data do arquivo do Inep de ${C.faixas(semOrigem)} não foi guardada.`].filter(Boolean).join(' ')),
          linha('Arquivos usados', 'Parquet do site, por ano: ', links((i) => new URL(i.arquivo, RAIZ_DO_SITE).href), ', lidos neste navegador, e a ',
            h('a', { href: new URL(c.ficha, RAIZ_DO_SITE).href }, 'ficha da série'), ', com o tamanho e o SHA-256 de cada Parquet e de cada .zip.'),
          linha('Unidade', 'Número de escolas (estabelecimentos), não de alunos nem de matrículas.'),
          linha('Rede', REDE_MUNICIPAL),
          linha('Como a consulta foi feita', 'Cada número é uma linha do arquivo do ano, do município pedido e da rede municipal, sem soma nem cálculo.'),
          (metrica.ressalvas || []).length ? linha('Ressalvas', h('ul', null, metrica.ressalvas.map((r) => h('li', null, r)))) : null,
          linha('Privacidade', s && s.aplica === false ? `Sem supressão: ${s.motivo}` : 'Ver a ficha da série.'),
          linha('Licença', 'Não informada no catálogo do projeto.'))));
  };

  const fonteEMetodo = (modelo, metrica, c, ficha) => {
    if (modelo.posicao) {
      const linha = (dt, ...dd) => [h('dt', null, dt), h('dd', null, ...dd)];
      const base = catalogo.bases[c.base];
      return h('details', { class: 'fonte' }, h('summary', null, 'Fonte e método', SETA()),
        h('section', { class: 'fonte__bloco' }, h('dl', { class: 'ficha' },
          linha('Órgão e cadastro', base.licenca.atribuicao, '. ', h('a', { href: metrica.fonte.tabela }, 'OpenDataSUS')),
          linha('Posição', E.data(modelo.posicao), ' (Brasília)'),
          linha('Coleta', datasDaColeta(modelo, ficha)),
          linha('Como a consulta foi feita', 'Total de estabelecimentos sem motivo de desativação por município, pelo código de sete dígitos do IBGE.'),
          linha('Arquivos usados', h('a', { href: new URL(c.arquivo, RAIZ_DO_SITE).href }, 'Parquet do site'), ' e ',
            h('a', { href: new URL(c.ficha, RAIZ_DO_SITE).href }, 'ficha da posição'), ' com o tamanho e o SHA-256.'),
          linha('Privacidade', base.supressao.motivo),
          linha('Licença', h('a', { href: base.licenca.url }, 'Creative Commons Atribuição (CC BY)'), ', sem versão informada.'))));
    }
    if (modelo.eleicoes) {
      const linha = (dt, ...dd) => [h('dt', null, dt), h('dd', null, ...dd)];
      const { licenca, correspondencia } = ficha.fonte;
      const link = (arquivo, texto) => h('a', { href: new URL(arquivo, RAIZ_DO_SITE).href }, texto);
      return h('details', { class: 'fonte' }, h('summary', null, 'Fonte e método', SETA()),
        h('section', { class: 'fonte__bloco' }, h('dl', { class: 'ficha' },
          linha('Origem', licenca.atribuicao, '. ', ficha.fonte.pesquisa, '.'),
          modelo.anos.map((ano) => {
            const item = ficha.anos[ano];
            return linha(`Eleição de ${item.data}`, link(item.url, 'Detalhe da apuração'), `, gerado em ${item.gerado_em}. `,
              `Última totalização no arquivo de ${ano} em ${E.data(item.ultima_totalizacao)}.`);
          }),
          linha('Códigos', link(correspondencia.url, 'Correspondência entre os códigos do TSE e do IBGE'), `, gerada em ${correspondencia.gerado_em}.`),
          linha('Coleta', datasDaColeta(modelo, ficha)),
          linha('Alterações', licenca.alteracoes, ' ', ficha.alteracao),
          linha('Arquivos usados', link(c.arquivo, 'Parquet do recorte'), ', ', link(c.ficha, 'ficha com tamanhos e SHA-256'),
            ' e ', link(ficha.resumo.arquivo, 'resumo da coleta'), '.'),
          linha('Licença', link(licenca.url, licenca.nome), ' (CC BY).'))));
    }
    if (modelo.rede) return fonteDasEscolas(modelo, metrica, c, ficha);
    const f = metrica.fonte;
    const nomes = dados.nomes;
    const base = catalogo.bases[c.base] || {};
    const datas = datasDaColeta(modelo, ficha);
    const exatos = () => {
      const links = modelo.municipios.flatMap((codigo) => {
        const anos = modelo.coletados.filter((ano) => modelo.celulas[codigo][ano].situacao !== 'ausente');
        if (!anos.length) return [];
        const href = f.acesso.url.replace('{municipio}', codigo).replace('{periodo}', anos.join(','));
        return [h('a', { href }, C.nomeDe(nomes, codigo))];
      });
      return links.length ? ['Valores exatos na API da SIDRA, em JSON: ', links.map((a, k) => [k ? ', ' : '', a]), '. '] : [];
    };
    const ficheiro = new URL(C.enderecoDaFicha(c.arquivo, c.ficha), RAIZ_DO_SITE).href;
    const arquivo = new URL(c.arquivo, RAIZ_DO_SITE).href;
    const licenca = base.licenca ? `${base.licenca.atribuicao}. ${base.licenca.url ? '' : 'Licença não declarada na origem.'}` : '';
    const supressao = ficha.supressao && ficha.supressao.aplica === false ? `Sem supressão: ${ficha.supressao.motivo}` : 'Ver a ficha da série.';
    const linha = (dt, ...dd) => [h('dt', null, dt), h('dd', null, ...dd)];
    const porArquivo = f.acesso.tipo === 'arquivo';
    // Uma planilha por ano, ou uma só com a série inteira: o endereço do catálogo tem o período, ou não.
    const umaSo = porArquivo && !f.acesso.url.includes('{periodo}');
    const acesso = umaSo
      ? ['Planilha oficial do IBGE, com todos os anos: ', h('a', { href: f.acesso.url }, f.acesso.url.split('/').pop()),
        '. ', h('a', { href: f.tabela }, 'Pasta oficial'), ', com todas as edições.']
      : porArquivo
      ? ['Planilhas oficiais do IBGE em .ods, por ano: ',
        modelo.coletados.map((ano, k) => [k ? ', ' : '', h('a', { href: (ficha.anos[ano] && ficha.anos[ano].url) || f.acesso.url.replace('{periodo}', String(ano)) }, String(ano))]),
        '. ', h('a', { href: f.tabela }, 'Pasta oficial'), ', com todas as edições.']
      : [...exatos(), h('a', { href: f.tabela }, 'Tabela completa'), ', para conferir outro município ou ano.'];
    const unidadeColeta = c.rebanho ? 'pela API de agregados do IBGE.' : umaSo ? 'uma planilha oficial do IBGE com todos os anos.'
      : porArquivo ? 'uma planilha oficial do IBGE por ano.' : 'um pedido à SIDRA por ano.';
    return h('details', { class: 'fonte' },
      h('summary', null, 'Fonte e método', SETA()),
      h('section', { class: 'fonte__bloco' },
        h('dl', { class: 'ficha' },
          linha('Órgão e pesquisa', `${f.orgao}, ${f.pesquisa}.`),
          linha('Acesso', ...acesso),
          linha('Período de referência', modelo.coletados.length ? C.faixas(modelo.coletados) : 'nenhum ano coletado no período pedido'),
          linha('Coleta', datas ? `${datas}, ${unidadeColeta}` : '—'),
          linha('Arquivo usado', h('a', { href: arquivo }, c.arquivo.split('/').pop()), ', lido neste navegador, e a ',
            h('a', { href: ficheiro }, 'ficha da série'), c.rebanho ? ', com a cobertura por ano, os sinais, o tamanho e o SHA-256 do Parquet.'
              : `, com o endereço, a data, o tamanho e o SHA-256 ${umaSo ? 'da planilha' : 'do arquivo de cada ano'}.`),
          metrica.unidade_na_origem && metrica.unidade_na_origem !== metrica.unidade
            ? linha('Unidade', `Reais (${metrica.unidade}). Na planilha do IBGE, os valores estão em ${metrica.unidade_na_origem}.`) : null,
          modelo.referencias ? [
            linha('PIB por habitante', 'O IBGE divide o PIB municipal pela população. A consulta exibe o valor publicado em reais por habitante. ', C.baseDoPib(modelo)),
            linha('Referências calculadas', modelo.referencias.metodo),
          ] : linha('Como a consulta foi feita', 'Cada número é uma linha do arquivo, do município e do ano pedidos, sem soma nem cálculo.'),
          (metrica.ressalvas || []).length ? linha('Ressalvas', h('ul', null, metrica.ressalvas.map((r) => h('li', null, r)))) : null,
          linha('Privacidade', supressao),
          linha('Licença', licenca))));
  };

  // A lista é comum a todos os painéis. Só a resposta mais recente da tela atual pode trocá-la.
  const botaoTentar = (c, falha) => {
    const botao = (onclick) => h('button', { type: 'button', class: 'acao', onclick }, 'Tentar de novo');
    if (falha?.motivo !== 'municipios_divergentes') {
      return botao(c?.tempo === 'dia' ? () => repetirCnes(c) : c?.eleicoes ? () => atualizar() : recomecar);
    }
    const aviso = h('span', { role: 'status' });
    return h('span', null, botao(async () => {
      const tela = geracao, tentativa = ++tentativaLista;
      const vigente = () => geracao === tela && tentativa === tentativaLista;
      try {
        const lista = await baixarJson('../dados/municipios.json', { cache: 'reload' });
        if (!vigente()) return;
        usarMunicipios(lista);
      } catch {
        if (vigente()) aviso.textContent = ' Não foi possível atualizar a lista de municípios.';
        return;
      }
      atualizar();
    }), aviso);
  };

  // Recusa, ambiguidade ou falha: mensagem e sugestões no lugar do gráfico, nunca um gráfico vazio.
  const blocoRecusa = (i, titulo, mensagem, sugestoes, extra) => h('div', { class: 'recusa' },
    h('h3', null, titulo),
    h('p', null, mensagem),
    sugestoes && sugestoes.length ? [h('p', { class: 'recusa__chamada' }, sugestoes.length === 1 ? 'Consulta que existe:' : 'Consultas que existem:'),
      h('ul', { class: 'sugestoes' }, sugestoes.map((sg) => h('li', null, h('a', { href: sg.href }, sg.texto, SETA()))))] : null,
    extra || null);

  const sugestoesDe = (i, lista) => lista.map((sg) => {
    const r = C.estadoCom(atual, i, sg.painel);
    return r.ok ? { href: href(r.texto), texto: C.descrever(catalogo, sg.painel, dados.nomes) } : null;
  }).filter(Boolean);

  const exportar = (i, painel, modelo, metrica, ressalvas, c, ficha, secao) => {
    const nome = `${painel.metrica}-${modelo.municipios.join('-')}-${modelo.posicao || `${painel.periodo.de}-${painel.periodo.ate}`}`;
    const contexto = { catalogo, painel, nomes: dados.nomes, ficha, ressalvas,
      enderecoFicha: new URL(C.enderecoDaFicha(c.arquivo, c.ficha), RAIZ_DO_SITE).href };
    return h('div', { class: 'exportar' },
      h('button', { type: 'button', class: 'acao', onclick: () => baixar(`${nome}.csv`, new Blob([C.csv(modelo, contexto)], { type: 'text/csv;charset=utf-8' })) }, 'Baixar CSV'),
      h('button', { type: 'button', class: 'acao', onclick: () => png(secao, painel, modelo, metrica, ressalvas, ficha)
        .then((b) => baixar(`${nome}.png`, b), () => anunciar('Não foi possível gerar o PNG neste navegador. O CSV tem os mesmos valores.')) }, 'Baixar PNG'),
      h('button', { type: 'button', class: 'acao', onclick: () => copiar() }, 'Copiar link'));
  };

  const baixar = (nome, blob) => {
    const a = h('a', { href: URL.createObjectURL(blob), download: nome });
    document.body.append(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
    anunciar(`${nome} baixado.`);
  };
  const copiar = () => {
    const feito = () => anunciar(atual && atual.paineis.length > 1 ? `Link copiado. Quem abrir vê os ${atual.paineis.length} painéis.`
      : 'Link copiado. Quem abrir vê esta mesma consulta.');
    if (navigator.clipboard) navigator.clipboard.writeText(location.href).then(feito, () => anunciar('Não foi possível copiar. O link é o endereço desta página.'));
    else anunciar('Não foi possível copiar. O link é o endereço desta página.');
  };

  // ---------------------------------------------------------------- PNG

  const PROPS = ['fill', 'stroke', 'stroke-width', 'stroke-linecap', 'stroke-linejoin', 'paint-order', 'opacity', 'font-size', 'font-family', 'font-weight', 'visibility'];
  const imagemDoSvg = (svg) => new Promise((resolve, reject) => {
    const clone = svg.cloneNode(true);
    const originais = svg.querySelectorAll('*');
    const copias = clone.querySelectorAll('*');
    originais.forEach((o, k) => {
      const estilo = getComputedStyle(o);
      copias[k].setAttribute('style', PROPS.map((p) => `${p}:${estilo.getPropertyValue(p)}`).join(';'));
    });
    // A mira só orienta a leitura na tela. Retire-a da cópia depois de casar os estilos por posição.
    clone.querySelector('.mira')?.remove();
    const caixa = svg.viewBox.baseVal;
    clone.setAttribute('width', caixa.width * 2);
    clone.setAttribute('height', caixa.height * 2);
    clone.setAttribute('xmlns', SVG);
    const imagem = new Image();
    imagem.onload = () => resolve({ imagem, largura: caixa.width * 2, altura: caixa.height * 2 });
    imagem.onerror = reject;
    imagem.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(new XMLSerializer().serializeToString(clone))}`;
  });

  // O link da imagem reabre só o recorte do botão, mesmo que a consulta mude enquanto o SVG carrega.
  const enderecoDoPainel = ({ metrica, territorio, periodo, grafico }) => {
    const estado = E.serializar({ v: E.VERSAO, paineis: [{ metrica, territorio, periodo, grafico }] });
    C.exigir(estado);
    const pagina = new URL('consulta/', RAIZ_DO_SITE);
    return `${pagina.origin}${pagina.pathname}#${estado.texto}`;
  };

  const png = async (secao, painel, modelo, metrica, ressalvas, ficha) => {
    const endereco = enderecoDoPainel(painel);
    for (const caixa of secao.querySelectorAll('.grafico-consulta')) desenhar(caixa);
    const imagens = await Promise.all([...secao.querySelectorAll('.grafico-consulta')].map(async (caixa) => ({
      titulo: caixa.dataset.titulo, variacao: caixa.dataset.variacao || '', ...(await imagemDoSvg(caixa.querySelector('svg'))) })));
    const estilo = getComputedStyle(document.body);
    const fundo = estilo.backgroundColor;
    const tinta = estilo.color;
    const suave = getComputedStyle(document.documentElement).getPropertyValue('--tinta-suave').trim() || tinta;
    const fonte = (peso, tamanho) => `${peso} ${tamanho}px Overpass, system-ui, sans-serif`;
    const datas = datasDaColeta(modelo, ficha);
    const notas = [
      ...ressalvas.filter((r) => r.tipo === 'precos_correntes').map(() => 'Valores a preços correntes: a variação entre anos inclui a inflação.'),
      ...ressalvas.filter((r) => r.tipo === 'quebra_de_serie').map((r) => `Quebra de série em ${r.a_partir_de}: os valores de antes e de depois não se comparam.`),
      ...ressalvas.filter((r) => r.tipo === 'sem_dado').map((r) => (modelo.rede ? `Sem número publicado neste site em ${C.juntar(r.periodos)}: não é zero.`
        : `Sem ${C.termo(metrica)} do IBGE em ${C.juntar(r.periodos)}.`)),
      ...ressalvas.filter((r) => r.tipo === 'fora_da_cobertura').map((r) => r.texto),
      ...ressalvas.filter((r) => r.tipo === 'nota_do_municipio').map((r) => `Nota: ${alcanceDaNota(r)} (ver a página).`),
      ...ressalvas.filter((r) => r.tipo === 'nota_da_serie').map((r) => `${r.resumo} (ver a página).`),
      ...ausenciasMunicipais(modelo, metrica),
      ...legendaDosSinais(modelo),
      C.baseDoPib(modelo),
      modelo.referencias && 'Este PNG mostra os valores municipais. As referências da UF e do Brasil ficam na página e no CSV.',
      (painel.metrica === 'populacao_estimada' || modelo.rede) && `Unidade: ${unidade(metrica)}.`,
      modelo.rede && REDE_MUNICIPAL,
      ...(modelo.eleicoes ? [`Eleições: ${C.juntar(modelo.anos.map((a) => ficha.anos[a].data))}. Unidade: eleitores.`,
        imagens.length > 1 && 'Um gráfico por município. Cada eixo tem escala própria e começa em zero.',
        ...metrica.ressalvas, ...ressalvas.filter((r) => r.tipo === 'nota_do_municipio').map((r) => r.texto),
        modelo.mantida && 'Versão anterior do TSE mantida após falha de atualização.', `Fonte: ${ficha.fonte.licenca.atribuicao}. CC BY.`]
        : modelo.posicao ? [...metrica.ressalvas, modelo.mantida && C.MANTIDA, `Fonte: ${ficha.fonte.licenca.atribuicao}. CC BY.`]
        : [`Fonte: ${metrica.fonte.orgao}, ${metrica.fonte.pesquisa}.`]),
      datas && `Coleta: ${C.minuscula(datas)}.`,
      anosSemColeta(modelo, ficha).length && `A data de coleta de ${C.faixas(anosSemColeta(modelo, ficha))} não foi guardada.`,
      endereco,
    ].filter(Boolean);
    const tela = document.createElement('canvas');
    const ctx = tela.getContext('2d');
    const margem = 32;
    const titulo = C.titulo(catalogo, painel, dados.nomes);
    // Conteúdo: imagens empilhadas, o número ou a tabela.
    let largura = 0;
    let altura = 0;
    const desenhos = [];
    if (painel.grafico === 'numero') {
      const c = modelo.celulas[modelo.municipios[0]][modelo.anos[0]];
      const texto = c.valor === null ? C.naCelula(metrica, c.situacao) : C.comUnidade(metrica, c.valor);
      ctx.font = fonte(800, 96);
      largura = ctx.measureText(texto).width;
      altura = 120;
      desenhos.push((y) => { ctx.font = fonte(800, 96); ctx.fillStyle = tinta; ctx.fillText(texto, margem, y + 96); });
    } else if (!imagens.length) {
      // A tabela, como texto alinhado.
      const cab = [modelo.posicao ? 'Posição' : 'Ano', ...modelo.municipios.map((codigo) => C.nomeDe(dados.nomes, codigo))];
      const linhas = modelo.anos.map((ano) => [String(ano), ...modelo.municipios.map((codigo) => {
        const c = modelo.celulas[codigo][ano];
        return C.ESTADOS[c.situacao] || (c.valor === null ? C.naCelula(metrica, c.situacao) : C.formatar(metrica, c.valor));
      })]);
      ctx.font = fonte(600, 22);
      const larguras = cab.map((t, k) => Math.max(...[t, ...linhas.map((l) => l[k])].map((x) => ctx.measureText(x).width)) + 36);
      largura = larguras.reduce((a, b) => a + b, 0);
      altura = 40 * (linhas.length + 1);
      desenhos.push((y) => {
        [cab, ...linhas].forEach((l, r) => {
          let x = margem;
          ctx.font = fonte(r ? 500 : 700, 22);
          ctx.fillStyle = r ? tinta : suave;
          l.forEach((t, k) => { ctx.fillText(t, x, y + 30 + 40 * r); x += larguras[k]; });
        });
      });
    } else {
      for (const im of imagens) {
        const topo = altura + (im.titulo ? 40 : 0) + (im.variacao ? 30 : 0);
        largura = Math.max(largura, im.largura);
        desenhos.push((y) => {
          if (im.titulo) { ctx.font = fonte(700, 24); ctx.fillStyle = tinta; ctx.fillText(im.titulo, margem, y + topo - (im.variacao ? 42 : 12)); }
          if (im.variacao) { ctx.font = fonte(400, 20); ctx.fillStyle = suave; ctx.fillText(`Variação: ${im.variacao}`, margem, y + topo - 12); }
          ctx.drawImage(im.imagem, margem, y + topo);
        });
        altura = topo + im.altura + 16;
      }
    }
    ctx.font = fonte(800, 30);
    largura = Math.max(largura, ctx.measureText(titulo).width);
    ctx.font = fonte(400, 20);
    for (const n of [...notas, ...imagens.map((im) => `Variação: ${im.variacao}`)]) largura = Math.max(largura, ctx.measureText(n).width);
    tela.width = Math.ceil(largura) + 2 * margem;
    tela.height = 72 + altura + 24 + 30 * notas.length + margem;
    ctx.fillStyle = fundo;
    ctx.fillRect(0, 0, tela.width, tela.height);
    ctx.fillStyle = tinta;
    ctx.font = fonte(800, 30);
    ctx.fillText(titulo, margem, 50);
    for (const d of desenhos) d(72);
    ctx.font = fonte(400, 20);
    ctx.fillStyle = suave;
    notas.forEach((n, k) => ctx.fillText(n, margem, 72 + altura + 40 + 30 * k));
    return new Promise((resolve) => tela.toBlob(resolve, 'image/png'));
  };

  // ---------------------------------------------------------------- painéis

  const secaoDoPainel = (i, painel, r, varios) => {
    const titulo = C.titulo(catalogo, painel, dados.nomes);
    const cabeca = h('h2', { id: `p${i}-titulo`, class: 'resultado__titulo', tabindex: '-1' }, varios ? `Painel ${i + 1}: ${titulo}` : titulo);
    const secao = h('section', { class: 'resultado', id: `painel-${i + 1}`, 'aria-labelledby': `p${i}-titulo` }, varios
      ? [h('div', { class: 'resultado__cabeca' }, cabeca, h('button', { type: 'button', class: 'acao', id: `p${i}-tirar`,
        'aria-label': `Tirar painel ${i + 1}: ${titulo}`, onclick: () => tirarPainel(i) }, 'Tirar painel')), entendido(i, painel)]
      : cabeca);
    if (r.pendente) {
      secao.append(h('p', { class: 'carregando', role: 'status' }, r.pendente));
      return { secao, depois: [] };
    }
    const v = r.validacao;
    if (!v.ok && v.tipo === 'ambigua') {
      secao.append(blocoRecusa(i, 'Falta escolher uma coisa', v.mensagem,
        sugestoesDe(i, v.opcoes.filter((o) => o.validacao.ok).map((o) => ({ painel: o.painel })))));
      return { secao, depois: [] };
    }
    if (!v.ok) {
      const serie = C.serieDa(catalogo, painel.metrica);
      const falha = dados.falhas[serie?.id];
      const extra = v.motivo === 'cobertura_desconhecida' && falha
        ? h('p', { class: 'nota' }, `A ficha ${serie.tempo === 'dia' ? 'do CNES' : 'da série'} não foi lida: ${falha}. `, botaoTentar(serie)) : null;
      const lista = [...(v.sugestoes || [])];
      if (v.motivo === 'periodo_indisponivel' || v.motivo === 'periodo_sem_dado') {
        const inteira = C.painelDaSerie(C.comCobertura(catalogo, dados.fichas), painel.territorio.municipios, painel.metrica);
        if (inteira && !lista.some((sg) => JSON.stringify(sg.painel.periodo) === JSON.stringify(inteira.periodo))) lista.push({ painel: inteira });
      }
      secao.append(blocoRecusa(i, 'Esta consulta não está publicada', v.mensagem, sugestoesDe(i, lista), extra));
      return { secao, depois: [] };
    }
    if (r.falha) {
      let sugestoes = [];
      if (r.falha.motivo === 'municipio_desconhecido') {
        const restantes = painel.territorio.municipios.filter((codigo) => !r.falha.codigos.includes(codigo));
        const outro = { ...painel, territorio: { ...painel.territorio, municipios: restantes } };
        const val = restantes.length ? E.validar(C.comCobertura(catalogo, dados.fichas), outro) : { ok: false };
        if (val.ok) sugestoes = sugestoesDe(i, [{ painel: val.painel }]);
      }
      const serie = C.serieDa(catalogo, painel.metrica);
      const tituloFalha = serie?.eleicoes ? 'A consulta do TSE não pôde ser lida' : serie?.tempo === 'dia' ? 'A posição do CNES não pôde ser lida' : 'A série não pôde ser lida';
      secao.append(blocoRecusa(i, r.falha.motivo === 'municipio_desconhecido' ? 'Município que não existe na lista' : tituloFalha,
        r.falha.mensagem, sugestoes, r.falha.tentarDeNovo ? botaoTentar(serie, r.falha) : null));
      return { secao, depois: [] };
    }
    const metrica = catalogo.metricas[painel.metrica];
    const depois = [];
    secao.append(...figura(painel, r.modelo, metrica, v.ressalvas, depois));
    const sinais = legendaDosSinais(r.modelo);
    if (sinais.length) {
      const legenda = secao.querySelector('.legenda-consulta');
      const itens = sinais.map((t) => h('span', { class: 'item' }, t));
      if (legenda) legenda.append(...itens);
      else secao.append(h('p', { class: 'legenda-consulta' }, itens));
    }
    const ressalvas = blocoRessalvas(i, r.modelo, v.ressalvas, metrica);
    if (ressalvas) secao.append(ressalvas);
    secao.append(...tabela(i, painel, r.modelo, metrica));
    secao.append(exportar(i, painel, r.modelo, metrica, v.ressalvas, r.cruzamento, r.ficha, secao));
    secao.append(fonteEMetodo(r.modelo, metrica, r.cruzamento, r.ficha));
    return { secao, depois };
  };

  // Tirar um painel leva a leitura ao que ficou no lugar dele ou, se era o último, ao anterior. Com um painel só não
  // há botão de tirar: a consulta nunca fica vazia.
  const tirarPainel = (i) => {
    const r = C.estadoSem(atual, i);
    if (!r.ok) return;
    const restam = atual.paineis.length - 1;
    ir(r, { nova: true, rolar: true, foco: `p${Math.min(i, restam - 1)}-titulo`,
      aviso: `Painel ${i + 1} removido. ${restam === 1 ? 'Ficou um painel.' : `Ficaram ${restam} painéis.`} O botão Voltar do navegador desfaz.` });
  };

  // Acrescentar painel: no fim da página, onde ele entra. Escolher um município na lista já acrescenta; o botão, com
  // o campo em branco, repete a consulta para mudar o período ou o gráfico. Sem nada publicado, não há o que pôr.
  const NOVO = 'novo';
  const TITULO_DO_NOVO = 'Comparar em outro painel';
  const acrescentar = (comResultado) => {
    // Uma ficha que chega depois não pode mudar o painel que a pessoa já começou a repetir.
    const buscaAnterior = document.getElementById('novo-busca');
    if (buscaAnterior?.geracao === geracao && (buscaAnterior.value || document.activeElement?.id?.startsWith('novo-'))) {
      return document.getElementById(NOVO);
    }
    const n = atual.paineis.length;
    const coberto = C.comCobertura(catalogo, dados.fichas);
    const painelCom = (codigo) => C.painelNovo(coberto, atual, comResultado, codigo);
    if (!painelCom(atual.paineis[0].territorio.municipios[0])) return null;
    const secao = (...filhos) => h('section', { class: 'novo', id: NOVO, 'aria-labelledby': `${NOVO}-titulo` },
      h('h2', { id: `${NOVO}-titulo`, class: 'resultado__titulo', tabindex: '-1' }, TITULO_DO_NOVO), filhos);
    if (n >= E.LIMITES.paineis) return secao(h('p', null, `Este link já tem ${n} painéis, o máximo. Tire um deles para acrescentar outro.`));

    const base = painelCom(null);
    const repetido = base && C.listaDeMunicipios(base.territorio.municipios, dados.nomes);
    const por = (codigo) => {
      const r = C.estadoComMais(atual, painelCom(codigo));
      if (!r.ok) { recusar(r, `${NOVO}-form`, `${NOVO}-busca`); return; }
      ir(r, { nova: true, rolar: true, foco: `p${n}-titulo`,
        aviso: `Painel ${n + 1} acrescentado${n + 1 === E.LIMITES.paineis ? ', o último que cabe neste link' : ''}. O botão Voltar do navegador desfaz.` });
    };
    const campo = adicionar(NOVO, [], por, 'Município do painel novo',
      base ? `Em branco, repete ${repetido}.` : 'Escolha um município na lista.');
    const busca = campo.querySelector('input');
    return secao(
      h('p', null, base ? `O painel novo começa com a métrica, o período e o gráfico ${n > 1 ? `do painel ${comResultado.lastIndexOf(true) + 1}` : 'deste painel'}. `
        + `Depois, mude nele o que quiser: ${n > 1 ? 'os outros ficam como estão' : 'este fica como está'}.` : 'O painel novo traz a série inteira do município que você escolher.'),
      h('form', { class: 'entendido', id: `${NOVO}-form`, 'aria-labelledby': `${NOVO}-titulo`, onsubmit: (e) => e.preventDefault() }, campo,
        h('div', { class: 'novo__acao' }, h('button', { type: 'button', class: 'acao acao--forte', id: `${NOVO}-acrescentar`, onclick: () => {
          // Um nome digitado e não escolhido não vira o painel de outro município sem a pessoa ver.
          if (!busca.value.trim() && base) { por(null); return; }
          campo.querySelector('.adicionar__aviso').textContent = base ? `Escolha o município na lista, ou apague o texto para repetir ${repetido}.`
            : 'Escolha um município na lista.';
          busca.focus();
        } }, 'Acrescentar painel'), h('span', { class: 'novo__conta' }, `${n} de ${E.LIMITES.paineis} painéis neste link`))));
  };
  // Na placa, o caminho até lá: cada painel é comprido, e o fim da página fica longe.
  const caminhoParaNovo = () => h('p', { class: 'entendido__novo' }, h('button', { type: 'button', class: 'acao', id: 'ir-para-novo', onclick: () => {
    document.getElementById(NOVO).scrollIntoView({ block: 'center' });
    (document.getElementById(`${NOVO}-busca`) || document.getElementById(`${NOVO}-titulo`)).focus({ preventScroll: true });
  } }, TITULO_DO_NOVO, SETA()));

  const painelInicial = (codigo) => C.painelDaSerie(C.comCobertura(catalogo, dados.fichas), [codigo]);

  // Sem estado no endereço: a placa pede um município, e a coluna diz o que a série tem antes de mostrar.
  const inicio = () => {
    tituloDaPagina.textContent = ROTULO;
    lead.textContent = LEAD;
    const [coberto] = C.comFicha(C.comCobertura(catalogo, dados.fichas));
    if (!coberto || !coberto.anos.coletados) {
      const c = coberto;
      const probe = c ? E.validar(C.comCobertura(catalogo, dados.fichas), { metrica: c.metricas[0], territorio: { municipios: ['1100015'] },
        periodo: { de: String(c.anos.primeiro), ate: String(c.anos.primeiro) }, grafico: 'linha' }) : null;
      placa.replaceChildren();
      const falha = c && dados.falhas[c.id];
      raiz.replaceChildren(blocoRecusa(0, 'A consulta está fora do ar', probe ? probe.mensagem : 'Nenhuma série está publicada.', [],
        h('p', { class: 'nota' }, falha ? `A ficha da série não foi lida: ${falha}. ` : '', botaoTentar())));
      return;
    }
    placa.replaceChildren(h('form', { class: 'entendido', 'aria-label': 'Começar uma consulta', onsubmit: (e) => e.preventDefault() },
      h('div', { class: 'entendido__grupo' }, adicionar('p0', [], (codigo) => {
        const painel = painelInicial(codigo);
        if (painel) ir(E.serializar({ v: E.VERSAO, paineis: [painel] }), { foco: 'p0-busca', aviso: `${C.nomeDe(dados.nomes, codigo)}: série de ${painel.periodo.de} a ${painel.periodo.ate}.` });
      }, lugarDaPergunta && lugarDaPergunta.querySelector('form') ? 'Ou escolha um município' : 'Escolha um município'))));
    const anos = coberto.anos.coletados;
    const quebras = (coberto.quebras || []).map((q) => q.a_partir_de);
    const outras = C.metricas(catalogo).slice(1).map((nome) => C.minuscula(C.rotuloDaMetrica(catalogo, nome)));
    raiz.replaceChildren(h('div', { class: 'inicio' },
      h('p', null, `A série vai de ${anos[0]} a ${anos[anos.length - 1]}, com a estimativa de cada município em cada ano, como o IBGE publica. `
        + `${coberto.anos.sem_dado_ressalva || ''}`),
      quebras.length ? h('p', null, `A série muda de patamar em ${C.juntar(quebras.map(String))}. Quando o período escolhido atravessa uma quebra, `
        + 'a tela avisa junto do gráfico, com os documentos do IBGE que explicam a mudança.') : null,
      outras.length ? h('p', null, `Depois de escolher o município, troque a métrica no campo "Métrica": também há ${C.juntar(outras)}.`) : null,
      h('p', null, 'Tudo o que está na tela fica no endereço da página: o link mostra a mesma consulta a quem o abrir. Dá para baixar em CSV e PNG.')));
  };

  // Link que não abre: a mensagem da leitura e, se havia códigos de município nele, a série deles.
  const linkQuebrado = (lido, texto) => {
    tituloDaPagina.textContent = 'Este link não abre';
    lead.textContent = lido.mensagem;
    inicio();
    tituloDaPagina.textContent = 'Este link não abre';
    lead.textContent = lido.mensagem;
    const codigos = C.codigosNoTexto(texto);
    const painel = codigos.length ? C.painelDaSerie(C.comCobertura(catalogo, dados.fichas), codigos) : null;
    const r = painel ? E.serializar({ v: E.VERSAO, paineis: [painel] }) : null;
    const extra = lido.motivo === 'versao_mais_nova' ? h('p', null, h('button', { type: 'button', class: 'acao', onclick: () => location.reload() }, 'Recarregar a página')) : null;
    raiz.prepend(blocoRecusa(0, 'O que deu para entender', codigos.length
      ? `O link pedia ${codigos.length === 1 ? 'o município' : 'os municípios'} ${C.juntar(codigos.map((codigo) => C.nomeDe(dados.nomes, codigo)))}, mas o resto não pôde ser lido.`
      : 'Nenhum município pôde ser lido do link. Escolha um na placa acima.',
    r && r.ok ? [{ href: href(r.texto), texto: C.descrever(catalogo, painel, dados.nomes) }] : [], extra));
  };

  // ---------------------------------------------------------------- ciclo

  let geracao = 0;
  const restaurarFoco = (id) => {
    const alvo = id && document.getElementById(id);
    if (alvo && document.activeElement !== alvo) alvo.focus({ preventScroll: true });
  };
  // Troca só o que mudou: uma seção que continua não sai da página nem por um instante, e fica com o foco, a rolagem
  // da tabela e a "Fonte e método" como estavam.
  const conciliar = (secoes) => {
    for (const e of [...raiz.children]) if (!secoes.includes(e)) e.remove();
    secoes.forEach((e, k) => { if (raiz.children[k] !== e) raiz.insertBefore(e, raiz.children[k] || null); });
  };

  // `foco` é o id do elemento que recebe o foco; com `rolar`, a página vai até ele, ou ao alto, se é o primeiro painel e
  // `rolar` não é 'titulo'. Quando o endereço muda por fora (`desde` é o estado que estava na tela), os dois vão ao painel
  // que ficou diferente. `entendi` é o que a pergunta em português entendeu, ou o que a tela ajustou: sai no resultado de
  // `painel`, até a próxima mudança.
  const atualizar = async ({ foco: pedido, rolar, desde, entendi, painel: dono = 0 } = {}) => {
    const minha = ++geracao;
    let foco = pedido || (document.activeElement && document.activeElement.id);
    const texto = location.hash.replace(/^#/, '');
    await carregarBase();
    if (minha !== geracao) return;
    esconderDica();
    if (document.getElementById('pergunta-resposta')) responder();
    if (!texto) {
      montados = [];
      atual = null;
      inicio();
      restaurarFoco(foco);
      return;
    }
    if (!aceitaPosicao && /(?:^|[;&])(?:p=)?m:estabelecimentos(?:;|&|$)/.test(texto)) {
      montados = [];
      atual = null;
      tituloDaPagina.textContent = 'Consulta';
      document.title = `Consulta · ${document.title.split(' · ').pop()}`;
      lead.textContent = '';
      placa.replaceChildren();
      raiz.replaceChildren(blocoRecusa(0, 'A consulta precisa ser atualizada', VERSOES, [],
        h('button', { type: 'button', class: 'acao', onclick: () => location.reload() }, 'Recarregar a página')));
      return;
    }
    const aberto = C.abrir(catalogo, dados.fichas, texto);
    if (!aberto.ok) {
      atual = null;
      montados = [];
      linkQuebrado(aberto, texto);
      return;
    }
    atual = aberto.estado;
    if (desde !== undefined) foco = `p${C.painelQueMudou(desde, atual)}-titulo`;
    const varios = atual.paineis.length > 1;
    const chaveDe = (p, i) => JSON.stringify([i, varios, p, p.territorio.municipios.map((codigo) => dados.nomes?.get(codigo))]);
    const posicoes = atual.paineis.map((p) => p.metrica === 'estabelecimentos' && C.serieDa(catalogo, p.metrica));
    const pendentes = aberto.paineis.flatMap((v, i) => {
      if (posicoes[i] && !leituraCnes?.pronta) return [posicoes[i]];
      return v.ok && !estaPronto(v) ? [C.cruzamento(catalogo, v.cruzamento)] : [];
    });
    const faltaLer = pendentes.map(C.porAno);
    if (faltaLer.length) {
      // Os painéis que não mudaram ficam na tela, e o aviso toma o lugar dos outros. Com um painel só, os campos já são os
      // do estado novo: quem trocar a métrica e logo depois o ano não volta para a métrica anterior.
      const aviso = h('p', { class: 'carregando', role: 'status' }, pendentes.every((c) => c.tempo === 'dia') ? 'Conferindo a posição do CNES…'
        : pendentes.some((c) => c.eleicoes || c.tempo === 'dia') ? 'Lendo os dados da consulta neste navegador…'
        : !faltaLer.includes(true) ? 'Lendo a série do IBGE neste navegador…'
        : faltaLer.includes(false) ? 'Lendo as séries do IBGE e do Inep neste navegador…' : 'Lendo os arquivos do Inep, um por ano, neste navegador…');
      const secoes = atual.paineis.map((p, i) => (montados.find((m) => m.chave === chaveDe(p, i)) || { secao: aviso }).secao);
      conciliar([...new Set(secoes)]);
      if (!varios && document.getElementById('p0-entendido')) placa.replaceChildren(entendido(0, atual.paineis[0]));
      restaurarFoco(foco);
    }
    const lerPainel = async (validacao, i) => {
      let v = validacao;
      if (posicoes[i]) {
        const leitura = leituraCnes ??= carregarCnes(posicoes[i]);
        await leitura.promessa;
        if (minha !== geracao) return;
        v = E.validar(C.comCobertura(catalogo, dados.fichas), aberto.estado.paineis[i]);
      }
      if (!v.ok) return { validacao: v };
      const c = C.cruzamento(catalogo, v.cruzamento);
      try {
        const eleicoes = c.eleicoes ? await carregarSerie(c) : null;
        const ficha = eleicoes?.ficha || C.fichaDe(dados.fichas, c.id);
        const modelo = C.porAno(c) ? C.executarEscolas(await carregarAnos(v.consulta, ficha), v.consulta, ficha, dados.nomes)
          : c.tempo === 'dia' ? C.executarCnes(await carregarSerie(c, ficha), v.consulta, ficha, c.mantida, dados.nomes)
          : C.executar(eleicoes?.indice || await carregarSerie(c, ficha), v.consulta, c, ficha, dados.nomes);
        return modelo.ok ? { validacao: v, modelo, cruzamento: c, ficha } : { validacao: v, falha: modelo };
      } catch (e) {
        const arquivo = posicoes[i] ? 'o arquivo do CNES' : c.eleicoes ? 'os arquivos do TSE' : 'a série';
        return { validacao: v, falha: e.recusa || { motivo: 'sem_rede', mensagem: `Não foi possível baixar ou ler ${arquivo}: ${e.message}.`, tentarDeNovo: true } };
      }
    };
    // A leitura sob demanda não deve segurar os painéis prontos num link misto.
    const leituras = aberto.paineis.map(lerPainel);
    const opcoes = { varios, chaveDe, foco, rolar, entendi, dono };
    const focoAoIniciar = document.activeElement;
    const aguardando = aberto.paineis.map((v, i) => {
      const c = pendentes.find((x) => x === posicoes[i] || x.id === v.cruzamento);
      if (c?.eleicoes) return 'Conferindo os arquivos do TSE…';
      if (c?.tempo === 'dia') return 'Conferindo a posição do CNES…';
      // Quem já está em cache não espera por uma série anual que ainda precisa de download.
      return c ? 'Lendo os dados da consulta…' : null;
    });
    // CNES e eleições também são independentes entre si. Uma leitura compartilhada libera de uma vez
    // os painéis que dependem dela, sem esperar pela outra nem reabrir uma consulta que já mudou.
    const resultados = aguardando.map((aviso) => ({ pendente: aviso || 'Lendo os dados da consulta…' }));
    await Promise.all([...new Set(aguardando)].map(async (grupo) => {
      await Promise.all(leituras.map(async (p, i) => {
        if (aguardando[i] === grupo) resultados[i] = await p;
      }));
      if (minha !== geracao) return;
      // Mesmo num painel único, a pessoa pode navegar pelos campos enquanto a ficha é conferida.
      if (opcoes.rolar === false || document.activeElement !== focoAoIniciar) {
        opcoes.foco = document.activeElement?.id;
        opcoes.rolar = false;
      }
      mostrarPaineis(resultados, opcoes);
      opcoes.rolar = false;
    }));
  };

  const mostrarPaineis = (resultados, { varios, chaveDe, foco, rolar, entendi, dono }) => {
    const altura = window.scrollY;
    const novo = acrescentar(resultados.map((r) => Boolean(r.modelo)));
    if (varios) {
      tituloDaPagina.textContent = 'Consulta';
      lead.textContent = `${atual.paineis.length} painéis neste link. Cada um tem a própria interpretação, que você pode corrigir.`;
      placa.replaceChildren(...(novo ? [caminhoParaNovo()] : []));
    } else {
      const { metrica } = atual.paineis[0];
      tituloDaPagina.textContent = C.serieDa(catalogo, metrica) ? C.rotuloDaMetrica(catalogo, metrica) : ROTULO;
      lead.textContent = metrica === 'comparecimento_presidente' ? 'Quantos eleitores compareceram em cada município nas eleições de 2022 e 2026, segundo o TSE.'
        : metrica === 'estabelecimentos' ? 'Por município, na posição do dia da cópia do CNES, sem histórico.' : LEAD;
      placa.replaceChildren(entendido(0, atual.paineis[0]), ...(novo ? [caminhoParaNovo()] : []));
    }
    // Preserve a tentativa em curso se só um painel vizinho terminou a leitura nesta mesma atualização.
    // Em outra atualização, refaça as recusas: as sugestões incluem o estado inteiro do link.
    const antes = montados;
    const aDesenhar = [];
    montados = atual.paineis.map((p, i) => {
      if (antes[i]?.resultado === resultados[i]) return antes[i];
      const chave = resultados[i].modelo ? chaveDe(p, i) : null;
      const igual = chave && antes.find((m) => m.chave === chave);
      if (igual) return igual;
      const { secao, depois } = secaoDoPainel(i, p, resultados[i], varios);
      aDesenhar.push(...depois);
      return { chave, secao, resultado: resultados[i], posicao: resultados[i].modelo?.posicao, eleicoes: resultados[i].modelo?.eleicoes };
    });
    document.querySelectorAll('.nota--aviso').forEach((e) => e.remove());
    document.querySelectorAll('.entendi').forEach((e) => e.remove());
    if (entendi) montados[dono].secao.children[0].after(h('p', { class: 'entendi' }, entendi));
    conciliar([...montados.map((m) => m.secao), ...(novo ? [novo] : [])]);
    for (const d of aDesenhar) d();
    document.title = `${varios ? 'Consulta' : C.titulo(catalogo, atual.paineis[0], dados.nomes)} · ${document.title.split(' · ').pop()}`;
    restaurarFoco(foco);
    const alvo = rolar && (rolar === 'titulo' || foco !== 'p0-titulo') && document.getElementById(foco);
    if (alvo) alvo.scrollIntoView();
    else window.scrollTo(0, rolar ? 0 : altura);
  };

  // O endereço mudou por fora: um link seguido dentro da página (uma sugestão, por exemplo), o Voltar ou o Avançar.
  window.addEventListener('hashchange', () => atualizar({ desde: atual, rolar: true }));
  montarPergunta();
  atualizar();
})();
