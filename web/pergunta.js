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
  const PPM = ['bovinos', 'ovinos'];
  const ESCOLAS = 'escolas_municipais';
  const TERMO_DA_PPM = /^(?:(?:bovin[oa]|ovin[oa]|gado|rebanho|cabeca|efetivo)s?|plantel|planteis|ppm)$/;
  const PARTE_DO_REBANHO = /^(?:boi|vaca|bezerr[oa]|novilh[oa]|touro|garrote|ovelha|carneir[oa]|cordeir[oa]|borreg[oa]|matriz|macho|femea|leiteir[oa]|corte)s?$|^matrizes$/;
  const TERMO_DE_ESCOLA = /^(?:escola|colegio|creche|emei|emef|cmei)s?$/;
  // Palavras a uma letra de "escolas" que são outra coisa.
  const PARECE_ESCOLA = /^(?:escolh|escolt|escora|escala|esmola|escolar)/;
  const GRAFIAS_DE_ESCOLA = ['escolas', 'escola', 'colegios', 'colegio', 'municipais', 'municipal', 'prefeitura', 'estaduais', 'federais', 'privadas', 'particulares'];
  // Municípios cujo nome também descreve uma escola: "escolas municipais com quadra", "escolas modelo".
  const NOME_QUE_QUALIFICA = /^(?:modelo|quadra|luz|registro|recreio|jardim|quilombo|central|reserva|progresso|horizonte|planalto|fronteira)$/;
  // Destes, os que também dizem onde a escola fica: "escolas em quilombo".
  const LUGAR_QUE_QUALIFICA = /^quilombo$/;
  // O que restringe a contagem de escolas ou pede outra. A série só tem o total da rede municipal com matrícula.
  const RECORTE_DE_ESCOLA = [
    // Outras redes, e a municipal pela exclusão.
    'estadua(?:l|is)|federa(?:l|is)|privad[oa]s?|particular(?:es)?|conveniad[oa]s?|filantropic[oa]s?|confessiona(?:l|is)|comunitari[oa]s?',
    '(?:do|pelo) governo(?! municipal)(?: do estado| estadual| federal)?|(?:todas as|outras|demais|qualquer|quaisquer|ambas as|duas) (?:redes?|dependencias)(?: de ensino)?',
    'exceto|tirando|excluindo|descontando|fora as|alem d[aeo]s?|nao municipais|sem (?:contar|incluir|considerar|ser)',
    // Etapas, modalidades e turnos.
    'creches?|pre escolas?|jardim de infancia|infancia|emeis?|emefs?|cmeis?|eja|educacao de jovens e adultos|supletivo',
    'educacao (?:infantil|especial|profissional|integral|inclusiva|indigena|fisica)|ensino (?:infantil|fundamental|medio|tecnico|profissional|integral|especial|noturno|regular|superior)',
    'infantil|infantis|fundamental|anos (?:iniciais|finais)|(?:primeir[oa]|segund[oa]) (?:ciclo|etapa)|tempo (?:integral|parcial)|integra(?:l|is)',
    'aulas?|turnos?|noturn[oa]s?|diurn[oa]s?|matutin[oa]s?|vespertin[oa]s?|(?:a|de|da|pela) (?:noite|tarde|manha)',
    '(?:um|1|dois|2|tres|3)(?: so| unico| mesmo) periodos?|(?:dois|2|tres|3) periodos|unico periodo|(?:um|por) periodo(?!(?: d[eo]| entre)? #)',
    // A série escolar, e não a histórica. A idade das escolas, e não um período.
    'series(?! (?:historicas|anuais|temporais))|(?:qual|que|por|cada|por cada) serie(?! (?:historica|anual|temporal))|serie escolar',
    '(?:primeira|segunda|terceira|quarta|quinta|sexta|setima|oitava|[1-9]a?) serie|quais (?:os )?anos|anos escolares|por ano escolar',
    'quantos anos|antig[oa]s?|historia(?= d[aeo]s? (?:escolas?|colegios?)(?: |$))',
    // Lugar dentro do município, tipo e infraestrutura.
    'localidades?|por (?:cada )?loca(?:l|is)',
    // O passado de cada escola, e não a rede num ano.
    'ja foram(?= (?:municipa(?:l|is)|d[ao] (?:prefeitura|rede|municipio))(?: |$))',
    '(?:zona|area|meio|regiao|perimetro) (?:rural|urban[oa])|rura(?:l|is)|urban[oa]s?|(?:do|no|de) campo|indigenas?|quilombolas?|ribeirinhas?|assentamentos?',
    'militar(?:es)?|civico militar(?:es)?|tecnic[oa]s?|bilingues?|inclusiv[oa]s|especia(?:l|is)|religios[oa]s?|agricolas?|polos?|multisseriadas?',
    'bibliotecas?|laboratorios?|internet|wifi|quadras?|refeitorios?|piscinas?|computador(?:es)?|acessibilidade|acessive(?:l|is)|cozinhas?|energia|esgoto|agua',
    // Porte.
    'porte|tamanho(?! do (?:rebanho|plantel|efetivo) )|grandes?|pequen[oa]s?|capacidade|salas?|lotad[oa]s?|superlotad[oa]s?|(?:maior|menor)(?:es)?(?= (?:escolas?|colegios?) )',
    // O que abriu, fechou ou não tem matrícula.
    'nov[oa]s?|inaugur[a-z]*|constru[a-z]*|entreg[a-z]*|reform[a-z]*|abert[oa]s?|abriu|abriram|abrir|criou|criaram|criad[oa]s?|municipaliz[a-z]*',
    'fech[a-z]*|encerr[a-z]*|desativ[a-z]*|extin[a-z]*|inativ[a-z]*|paralis[a-z]*|vazi[oa]s?|ocios[oa]s?|cadastrad[oa]s?',
    // Uma escola em particular, ou a relação delas.
    'nomes?|quais (?:sao |eram |foram )?(?:as |os )?(?:escolas|colegios)',
    '(?:por(?: cada)?|para cada|pra cada|a cada) (?:mil )?(?:habitantes?|pessoas?|morador(?:es)?|criancas?|km2|bairros?|distritos?|redes?|etapas?|dependencias?)(?: administrativas?)?',
  ];
  // Pedidos sobre escolas que só a frase inteira revela. Cada expressão lê a pergunta com "#" no lugar de um município,
  // "@" no de um estado e "eh" no de "é".
  const PEDIDO_DE_ESCOLA = (() => {
    const frase = (expressao) => new RegExp(` (?:${expressao})(?= )`);
    // A expressão no começo da frase, ou depois de uma palavra que não termina em `proibida`.
    // Sem lookbehind, que navegadores mais antigos não leem.
    const semAntes = (proibida, expressao) => `(?:^| (?![^ ]*(?:${proibida}) )[^ ]+) (?:${expressao})(?= )`;
    const ORDINAL = '(?:primeir|segund|terceir|quart|quint|sext|setim|oitav|non)[oa]s?';
    const LUGAR = '(?:(?:a|o|as|os|em|no|na|de|do|da|cidade|municipio|prefeitura) )*#';
    const ESCOLA = '(?:escolas?|colegios?|unidades?|estabelecimentos?|instituic(?:ao|oes))';
    const PROCURA = '(?:qual|quais|quem|quant[oa]s|que (?:cidades?|municipios?|prefeituras?))';
    // "Mais recente" e "mais ou menos" não comparam.
    const MAIS = '(?:mais(?! (?:recente|atua|nov|ou ))|menos|maior|menor)(?:es)?';
    // A rede municipal e a pública como dois termos da frase, com "escolas" escrita ou subentendida.
    const PUBLICA = 'public[oa]s?';
    const MUNICIPAL = '(?:municipa(?:l|is)|prefeituras?)';
    const NA_MESMA_REDE = '(?:(?:de|d[ao]|ensino|rede) )*';
    const COMPARA = '(?:contra|versus|vs|x|relacao|comparad[oa]s?|frente)';
    const ATE_A_REDE = `(?:(?:as?|os?|aos?|em|d[aeo]s?|n[ao]s?|tambem|total|numero|quantidade|todas|outras|demais|redes?|${ESCOLA}|escolares|(?:mantid|administrad|gerid)[oa]s? pel[ao]|que) )*`;
    return {
      // "Públicas municipais", "municipais da rede pública": uma rede só.
      umaRede: new RegExp(` (?:${PUBLICA} ${NA_MESMA_REDE}(?:municipa(?:l|is)|prefeituras?)|municipa(?:l|is) ${NA_MESMA_REDE}${PUBLICA})(?= )`, 'g'),
      // “Com” só separa redes depois da primeira. “Tabela com escolas públicas da prefeitura” pede uma só.
      comparaRedes: frase(`${COMPARA} ${ATE_A_REDE}(?:${PUBLICA}|${MUNICIPAL})`
        + `|${MUNICIPAL} (?:[^ ]+ )*(?:e|ou|com|que|sobre|mais as) ${ATE_A_REDE}${PUBLICA}`
        + `|${PUBLICA} (?:[^ ]+ )*(?:e|ou|com|do que|sobre|mais as) ${ATE_A_REDE}${MUNICIPAL}`),
      // Em qualquer tema: procurar entre todos os municípios, com os escritos só de referência.
      listaAberta: frase(`${PROCURA} (?:[^#]* )?${MAIS} (?:[^#]* )?que ${LUGAR}|${PROCURA} (?:[^#]* )?(?:super|ultrapass)[a-z]* ${LUGAR}`
        + `|(?:cidades|municipios|prefeituras) (?:com|que [a-z]+) (?:o |a )?${MAIS}|ranking|rank|top|posicao|colocacao`),
      semSujeito: new RegExp(`^[^#]* ${MAIS} (?:[^#]* )?que ${LUGAR}(?= )`),
      // Em qualquer tema: "quantos habitantes a mais", "quanto Santos é maior que Guarujá". "Quanto cresceu" pede a série.
      contaPedida: frase('quant[oa]s? (?:[^ ]+ )*a (?:mais|menos)(?! (?:recente|antig|nov|atua|populos|alt|baix|ric|fort|frac|ou |de \\d))'
        + `|quant[oa]s? (?:[^ ]+ )*${MAIS} (?:[^ ]+ )*que ${LUGAR}|subtra[a-z]+`),
      // "Qual dessas cidades" pede o primeiro lugar de um conjunto. "A tem mais que B" compara duas contagens.
      classificaGrupo: frase('(?:qual|quais|quem) (?:d[aeo]s|dess[ae]s|dest[ae]s) (?:(?:duas|dois) )?(?:cidades|municipios|prefeituras)'),
      classifica: frase(`${MAIS}|lider[a-z]*|supera[a-z]*|ultrapass[a-z]*|primeir[oa]s?`),
      // "No primeiro ano da série", "do primeiro ao último ano", "no primeiro e no último ano".
      pontaDaSerie: frase(`(?:(?:${ORDINAL}|[1-9]o?) ano|${ORDINAL} anos|primeir[oa]s? (?:dados?|levantamentos?|numeros?|registros?)) (?:(?:[a-z]+ )?[dn]a serie|disponive(?:l|is)|publicad[oa]s?)`
        + '|primeir[oa]s? (?:ao?|ate o|e|e n?o) ultim[oa]s?'),
      // Fora das escolas, "primeiro ano" só pode ser o da série.
      primeiroAno: frase('primeir[oa]s? (?:[a-z]+ )?anos?'),
      // "Por localidade" divide o município. "A localidade de Santos" é o próprio.
      porLocalidade: frase('(?:por|cada) (?:cada )?(?:localidade|loca(?:l|is))|localidades'),
      somaDasCidades: frase('no total|ao todo|total geral'),
      // "Quantos habitantes Santos poderia ter". "Poderia mostrar" é só o pedido.
      hipotese: frase('(?:quant[oa]s?|qual|que|#) (?:[^ ]+ )*pode(?:m|ria|riam)? (?:vir a )?(?:ter|haver)'),
      // "Têm segundo ano", "do 6º ao 9º ano". "Dois anos" e "há 1 ano" são tempo.
      anoEscolar: frase(`primeir[oa]s?|${ORDINAL} anos?|[1-9]o anos?|[2-9] ano|(?:com|tem|o|do|no) 1 ano|[1-9]o? (?:e|ou|a|ao) (?:o )?[1-9]o? anos?`),
      // O ano do máximo, ou o maior número já observado.
      extremo: frase('(?:que|qual|quais) (?:(?:e|eh|foi|foram|era|sao|o|a|os) )*(?:anos?|periodos?|epoca|momento|decada)|quando|anos? em que'
        + '|anos? (?:com|de|do|da) (?:o |a )?(?:mais|menos|maior|menor)|maxim[oa]s?|minim[oa]s?|recordes?|pico|auge|apice'
        + '|ja (?:teve|tiveram|houve|cheg[a-z]+|alcanc[a-z]+|ating[a-z]+|registr(?:ou|aram|ad[oa]s?)|observad[oa]s?|vist[oa]s?)'),
      maiorOuMenor: frase('(?:maior|menor)(?:es)?'),
      // "Qual tem o maior número, Santos ou Campinas" escolhe entre as cidades escritas.
      entreAsCidades: frase('quem|ou|compar[a-z]*|diferenca|entre (?:(?:a|o|as|os|cidades?|municipios?|de) )*#'
        + '|qual (?:d[aeo]s?|del[ae]s|cidade|municipio|prefeitura|tem|tinha|teve|possui|possuia|mantem|mantinha|registr[a-z]+)'
        + `|# .*(?:maior|menor) [^#]*que ${LUGAR}`),
      // "Quais cidades têm mais que Santos" procura em todas, mesmo com duas cidades de referência.
      ranking: frase(`${PROCURA} (?:[^#]* )?(?:mais|menos|maior|menor) (?:[^#]* )?que ${LUGAR}|${PROCURA} (?:[^#]* )?(?:supera|ultrapass)[a-z]* ${LUGAR}`
        + '|quant[oa]s (?:(?:outr[oa]s|d[ao]s) )*(?:cidades|municipios|prefeituras)|(?:cidades|municipios|prefeituras) (?:com|que [a-z]+) (?:o |a )?(?:mais|menos|maior|menor)'
        + '|ranking|rank|top|posicao|colocacao|lider[a-z]*|mais populos[oa]s?'),
      // "Santos tem quantas escolas a mais do que Campinas" compara as duas.
      aMaisQue: frase(`# (?:tem|tinha|teve|possui|possuia|mantem|mantinha) quant[oa]s [^#]*a (?:mais|menos) (?:do )?que ${LUGAR}`),
      // Escolher entre as cidades escritas, em qualquer tema: "A ou B", "A tem mais que B", "A e B: quem tem mais".
      escolha: frase(`# ou ${LUGAR}|# [^#]*(?:mais|menos|maior|menor) (?:[^#]* )?que ${LUGAR}`
        + '|(?:quem|qual(?: (?:d[ao]s|del[ae]s|dest[ae]s|dess[ae]s))?(?: (?:dois|duas))?(?: (?:cidade|municipio)s?)?) (?:tem|tinha|teve|possui|possuia|fechou|terminou|encerrou)'),
      // "PIB maior que o de Santos ou Campinas": as cidades são a referência, e falta dizer quem se compara com elas.
      soReferencia: /^[^#]* (?:mais|menos|maior|menor)(?:es)? (?:[^#]* )?que [^#]*#/,
      // "Santos é a cidade com mais escolas", "Santos é a que tem mais".
      superlativo: frase('(?:a|o|cidade|municipio|localidade|prefeitura) (?:com|que(?: [a-z]+)?) (?:o |a )?(?:mais|menos|maior|menor)'
        + '|(?:a|o|localidade)(?: eh)? (?:mais|menos) populos[oa]'),
      comOTotal: frase('(?:compar[a-z]* (?:[^ ]+ )*com|contra|versus|vs|x|relacao|sobre|frente) (?:(?:a|ao|o|com) )*total'
        + `(?! (?:de|das|dos) ${ESCOLA} | d[ae] (?:rede|prefeitura) )`),
      aMais: frase('a (?:mais|menos)(?! recente)'),
      todas: frase(`tod[oa]s [ao]s ${ESCOLA}`),
      funcionam: new RegExp(semAntes('que', 'funciona(?:m|va|vam)?')),
      alunosDaCidade: frase('(?:alunos?|alunas?|estudantes?) (?:matriculad[oa]s? )?d[aeo] (?:(?:cidade|municipio) de )?#'),
      // Entre "quais" e "escolas" cabem a cidade e o período, mas não uma quantidade nem uma escolha entre cidades.
      quaisEscolas: new RegExp(' quais (?:(?!(?:quant|numero|total|totais|dado|valor|evoluc|variac|histor|serie|diferenc|informac|mais |menos |maior|menor)'
        + `|(?:cidade|municipio|prefeitura)s? (?!(?:de )?#))[^ ]+ )*${ESCOLA}(?= )|${semAntes('do', `que ${ESCOLA}`)}`),
      nomes: new RegExp(` quais (?:(?:sao|eram|foram|seriam|as|os|todas|todos) )*(?:${ESCOLA}|municipais|d[ao]s? (?:prefeitura|rede|secretaria))(?= )`
        + `|${semAntes('em|com', `(?:liste|listar|lista|listagem|relacao|relacione|cite|enumere|nomeie) (?:[a-z]+ ){0,3}tod[oa]s [ao]s ${ESCOLA}`)}`),
      outraRede: frase('nao|fora|e (?:(?:o|a|no|ao|em|qual|eh) )*(?:total|todo)(?! d)'),
      totalGeral: frase('ao todo|no total|total geral|no geral|tod[oa]s'),
    };
  })();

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
  const EVOLUCAO = lista(`evolucao evoluiu evoluiram variaram evoluindo evoluir serie historico historica historia tendencia trajetoria curva variacao variou variar mudou
    mudanca ano_a_ano por_ano a_cada_ano cada_ano todos_os_anos ao_longo_dos_anos ao_longo_do_tempo com_o_tempo com_os_anos no_tempo
    linha_do_tempo ano_apos_ano`);
  const CRESCIMENTO = lista(`cresceu cresceram crescendo crescer crescimento aumentou aumentaram aumentando aumento
    aumentar diminuiu diminuindo diminuir diminuicao caiu cairam caindo queda encolheu encolhendo ganhou perdeu
    subiu subiram subindo`);
  const GRAFICOS = { barras: lista('barra coluna'), tabela: lista('tabela tabelado tabelar'), linha: lista('linha') };
  // Palavras que não mudam o pedido.
  const LIGACAO = new Set(lista(`a as o os um uma uns umas de do da dos das em no na nos nas num numa ao aos e ou com contra x vs versus entre
    para pra pro por pelo pela que qual quais quanto quanta quantos quantas quao qnto qnts qts qtos qtas quant n nro num numero numeros quantidade
    durante temos colocar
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
  const PEDE_GRAFICO = /^(?:faz|faca|fazer|quero|queria|mostr(?:a|e|ar)|desenh(?:a|e|ar)|trac(?:a|e|ar)|mont(?:a|e|ar)|ger(?:a|e|ar)|coloc(?:a|ar)|coloque|exib(?:a|e|ir)|ponha|poe)$/;
  const LIGA = new Set(lista('e ou x vs versus com contra que comparado comparada relacao'));
  const SEM_MUNICIPIO = lista('minha_cidade meu_municipio nossa_cidade aqui nesta_cidade nessa_cidade esta_cidade neste_municipio onde_moro onde_eu_moro la_em_casa');
  const PERIODO_VAGO = lista(`recentemente recente ultimos_anos naquele_ano nesse_ano daquele_ano aquele_ano naquela_epoca na_epoca periodo_anterior
    ano_anterior antigamente antes ultimamente alguns_anos uns_anos tempos_atras outrora`);
  const MOEDA_ESTRANGEIRA = 'doll?ar(?:e?s)?(?: american[oa]s?)?|euros?|libras?(?: esterlinas?)?|ienes?|yuans?|bitcoins?|usd|eur|gbp'
    + '|em pesos|pesos? (?:argentin|mexican|chilen|colombian|uruguai)[a-z]*|francos? suicos?';
  const NUMEROS = { um: 1, uma: 1, dois: 2, duas: 2, tres: 3, quatro: 4, cinco: 5, seis: 6, sete: 7, oito: 8, nove: 9, dez: 10,
    onze: 11, doze: 12, treze: 13, quatorze: 14, catorze: 14, quinze: 15, dezesseis: 16, dezessete: 17, dezoito: 18, dezenove: 19, vinte: 20 };
  const QUANTIDADE_ANOS = `(?:\\d{1,2}|${Object.keys(NUMEROS).join('|')})`;
  const SERIE_COMPLETA = / (?:toda a serie|todo o historico|(?:serie|historico|evolucao|trajetoria)(?: historica)? (?:inteir[ao]|tod[ao]|complet[ao])|todos os (?:valores|numeros|dados|totais) anuais disponiveis) /;
  // Estes operadores somem na separação em palavras. Não confunda um limite com um ano.
  const OPERADOR = /[%‰+=<>÷×≤≥≠−∕*]/;
  const FAIXA_ETARIA = new RegExp(` (?:(?:de|entre) ${QUANTIDADE_ANOS} (?:a|ate|e) ${QUANTIDADE_ANOS} anos|com ${QUANTIDADE_ANOS} anos?) `);
  const SALTO_ENTRE_ANOS = new RegExp(` de ${QUANTIDADE_ANOS} em ${QUANTIDADE_ANOS} anos `);
  // "Dois ou três anos", "um ano ou dois", "três anos antes de 2020 ou dois": durações alternativas.
  const DURACAO_OU_OUTRA = (() => {
    const n = QUANTIDADE_ANOS;
    const ou = `ou (?:(?:ate|de|em|ha|faz|n?os|ultimos) ){0,3}${n}`;
    const anos = '(?:ultimos )?anos?';
    return new RegExp(` ${n} (?:${ou} ${anos}|${anos} (?:[a-z0-9]+ ){0,3}${ou}(?= (?:$|(?:anos?|ultimos|antes|depois|apos|atras|anterior(?:es)?|seguintes?|ate|de|da|do|em) )))`);
  })();

  const UFS = { AC: 'acre', AL: 'alagoas', AM: 'amazonas', AP: 'amapa', BA: 'bahia', CE: 'ceara', DF: 'distrito federal', ES: 'espirito santo',
    GO: 'goias', MA: 'maranhao', MG: 'minas gerais', MS: 'mato grosso do sul', MT: 'mato grosso', PA: 'para', PB: 'paraiba', PE: 'pernambuco',
    PI: 'piaui', PR: 'parana', RJ: 'rio de janeiro', RN: 'rio grande do norte', RO: 'rondonia', RR: 'roraima', RS: 'rio grande do sul',
    SC: 'santa catarina', SE: 'sergipe', SP: 'sao paulo', TO: 'tocantins' };
  const UF_PELO_NOME = new Map([...Object.entries(UFS).map(([uf, nome]) => [nome, uf]), ['minas', 'MG']]);
  // Só em construções que qualificam um nome explícito. Isolados, podem ser topônimos ou recortes.
  const UF_PELO_GENTILICO = new Map(Object.entries({
    AC: 'acreano acriano', AL: 'alagoano', AM: 'amazonense', AP: 'amapaense', BA: 'baiano', CE: 'cearense',
    ES: 'capixaba', GO: 'goiano', MA: 'maranhense', MG: 'mineiro', PA: 'paraense', PB: 'paraibano', PE: 'pernambucano',
    PI: 'piauiense', PR: 'paranaense', RJ: 'fluminense', RN: 'potiguar', RO: 'rondoniense', RR: 'roraimense',
    RS: 'gaucho', SC: 'catarinense', SE: 'sergipano', SP: 'paulista', TO: 'tocantinense',
  }).flatMap(([uf, nomes]) => lista(nomes).flatMap((n) => [[n, uf], [n.replace(/o$/, 'a'), uf]])));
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
    // As escolas têm um arquivo por ano, e só valem com a rede declarada e os anos que a ficha trouxe.
    const serieDasEscolas = (c) => c.metricas.includes(ESCOLAS) && c.rede === 'municipal' && Boolean(c.anos.coletados?.length);
    const series = (catalogo.cruzamentos_da_origem || []).filter((c) => c.anos && (c.metricas.includes(ESCOLAS) ? serieDasEscolas(c) : c.arquivo));
    const publicada = (id) => catalogo.metricas[id] && series.find((c) => c.metricas.includes(id));
    const temPib = PIB.some(publicada);
    const temPpm = PPM.some(publicada);
    const temEscolas = Boolean(publicada(ESCOLAS));
    const disponiveis = [POP, ...PIB, ...PPM, ESCOLAS].filter(publicada);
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
        + `${de === ate ? `em ${/^\d{4}-/.test(de) ? E.data(de) : de}` : `de ${de} a ${ate}`}${NOME_DO_GRAFICO[grafico] ? `, ${NOME_DO_GRAFICO[grafico]}` : ''}`;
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

      // "Porto Real do Colégio" é um município, e não pede escolas.
      const sobreEscolas = temEscolas && palavras.some((p, i) => (TERMO_DE_ESCOLA.test(p.t) && !/^(?:real do colegio|trabalho d[aeo] (?:escola|colegio))$/.test(trecho(Math.max(0, i - 2), 3)))
        || (/^(?:unidade|estabelecimento|instituicao|instituicoe)s?$/.test(p.t) && /^(?:municipa(?:l|is) )?(?:escolar(?:es)?|educaciona(?:l|is)|de (?:ensino|educacao))\b/.test(trecho(i + 1, 3)))
        || (p.t === 'estabelecimentos' && trecho(i + 1, 5) === 'da rede municipal com matricula')
        || (p.t.length > 4 && !CLASSES.has(p.t) && !porNome.has(p.t) && !PARECE_ESCOLA.test(p.t) && quaseIgual(p.t, 'escolas')));

      // A UF escrita depois do nome: "Santos SP", "Santos (SP)", "Cascavel no Paraná", "Belém do Pará".
      const ufDepois = (i, candidatos) => {
        // Um aposto, separado por vírgula, pode desfazer a homonímia.
        if (palavras[i]?.antes === ',') {
          const n = trecho(i, 2) === 'no interior' ? 2 : /^(?:a|o)$/.test(t(i)) ? 1 : 0;
          const uf = n && UF_PELO_GENTILICO.get(t(i + n));
          if (uf && (n === 2 || (!porNome.has(t(i + n)) && (!t(i + n + 1) || palavras[i + n + 1].antes === ',')))) {
            return { uf, fim: i + n + 1, errada: !candidatos.some((m) => m.uf === uf) };
          }
        }
        let p = i;
        while (p < i + 4 && (['em', 'no', 'na', 'do', 'da', 'de', 'estado'].includes(t(p)) || (sobreEscolas && t(p) === 'interior'))) p += 1;
        const palavra = palavras[p];
        if (!palavra || palavras.slice(i, p + 1).some((x) => /[&+]/.test(x.antes))) return null;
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
      // "PIB por cabeça" é o per capita.
      const sobreRebanho = temPpm && palavras.some((p, i) => TERMO_DA_PPM.test(p.t) && trecho(i, 2) !== 'gado bravo'
        && !(p.t === 'cabeca' && /^(?:pib|bruto|municipal) por$/.test(trecho(Math.max(0, i - 2), 2))));
      const comecaPorCidade = (i) => /^(cidade|municipio)( d[eoa])?$/.test(trecho(Math.max(0, i - 2), Math.min(2, i))) || ['cidade', 'municipio'].includes(t(i - 1));
      // Nome que também é palavra comum, como Contagem (MG), Saúde (BA) e Barras (PI): sem a UF nem "cidade de", só logo
      // depois de "população de", ou numa lista de municípios. "Em barras" é o gráfico, e "em março", o mês.
      const comoMunicipio = (i, chave, anteriores) => {
        const { classe, detalhe } = CLASSES.get(chave) || {};
        // "Cabeças de bezerros" nomeia o subgrupo. A UF ou "município de" desfaz a dúvida.
        if (sobreRebanho && PARTE_DO_REBANHO.test(chave) && t(i - 1) === 'de'
            && /^(?:(?:cabeca|efetivo|rebanho|gado|populacao)s?|plantel|planteis|cab)$/.test(t(i - 2))) return false;
        // "Contagem tinha quantas escolas municipais?"
        if (sobreEscolas && classe !== 'grafico' && detalhe !== 'mes' && !/ç/i.test(palavras[i].escrita)
            && /^(?:tem|tinha|teve|possui|possuia|mantem|mantinha)$/.test(t(i + 1))) return true;
        // "PIB de Contagem em 2020": fora dos rebanhos e das escolas, só com a inicial maiúscula.
        const antesDoAno = ((sobreRebanho || (classe !== 'grafico' && detalhe !== 'mes' && /^\p{Lu}/u.test(palavras[i].escrita)))
            && t(i + 1) === 'em' && /^\d{4}$/.test(t(i + 2)))
          || (sobreEscolas && ['em', 'de'].includes(t(i + 1)) && /^\d{4}$/.test(t(i + 2)));
        const antesDoFormato = /^(?:em (?:uma )?|numa )(?:tabela|grafico|barras|linhas)\b/.test(trecho(i + 1, 3))
          && /^\p{Lu}/u.test(palavras[i].escrita) && classe === 'fora';
        if ((!antesDoAno && !antesDoFormato && ['de', 'do', 'da', 'em'].includes(t(i + 1))) || /ç/i.test(palavras[i].escrita)) return false;
        const soDepoisDeDe = classe === 'grafico' || detalhe === 'mes';
        const depoisDaMetrica = (t(i - 1) === 'de' || (t(i - 1) === 'em' && !soDepoisDeDe)) && (
          (CLASSES.get(t(i - 2)) || {}).classe === 'populacao'
          || (temPib && /^(pib|bruto|capita|economia)$/.test(t(i - 2)))
          || (sobreEscolas && /^(?:escolas?|colegios?|escolares|municipa(?:l|is)|prefeitura|ensino)$/.test(t(i - 2)))
          || (sobreRebanho && TERMO_DA_PPM.test(t(i - 2))));
        const ultimo = anteriores[anteriores.length - 1];
        const naLista = (classe === 'recorte' || (sobreEscolas && classe === 'fora')) && detalhe !== 'mes' && ultimo
          && (ultimo.i + ultimo.k === i ? palavras[i].antes.includes(',') : (ultimo.i + ultimo.k === i - 1 && ['e', 'x', 'ou', 'vs', 'com'].includes(t(i - 1)))
            || (ultimo.i + ultimo.k === i - 2 && trecho(i - 2, 2) === 'e de'));
        return Boolean(depoisDaMetrica || naLista);
      };
      for (let i = 0; i < palavras.length;) {
        // "Cidade gaúcha" também pode ser o nome inteiro. Exija "de" e outro nome exato.
        const gentilico = /^(?:cidade|municipio)$/.test(t(i)) && t(i + 2) === 'de'
          && maiorEm(porNome, i + 3, maisLongo) && UF_PELO_GENTILICO.get(t(i + 1));
        if (gentilico) {
          marcar(i, 3, 'ligacao');
          i += 3;
        }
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
        // Expressões fixas em que o substantivo não designa o município homônimo.
        if (sobreRebanho && chave === 'registro' && t(i - 1) === 'primeiro' && t(i + 1) === 'disponivel') { i += 1; continue; }
        if (sobreRebanho && chave === 'registro' && /^(?:ultimo|tem|tinha|ha|havia)$/.test(t(i - 1))
            && /^de (?:quant[oa]s |(?:cabecas|gado) de )?(?:bovinos?|ovinos?|cabecas|gado)\b/.test(trecho(i + 1, 4))) { i += 1; continue; }
        // "Própria" qualifica a rede. Propriá (SE) continua sendo o município.
        if (sobreEscolas && /^própria$/i.test(palavras[i].escrita) && (t(i - 1) === 'rede' || t(i + 1) === 'rede')) { i += 1; continue; }
        // "Preços correntes" não cita Correntes (PE).
        if (chave === 'correntes' && ['precos', 'valores'].includes(t(i - 1))) { i += 1; continue; }
        if (sobreRebanho && chave === 'corrente' && t(i - 1) === 'ano') { i += 1; continue; }
        const candidatos = porNome.get(chave);
        let uf = ufDepois(i + k, candidatos);
        if (gentilico) {
          const conflito = uf && uf.uf !== gentilico;
          uf = { uf: gentilico, fim: uf?.fim || i + k, conflito, errada: conflito || !candidatos.some((m) => m.uf === gentilico) };
        }
        const explicito = Boolean(gentilico || comecaPorCidade(i));
        // “Faça duas barras” pede um gráfico. “De Duas Barras” e “Duas Barras/RJ” identificam o município.
        if (!uf && !explicito && k === 2 && Object.hasOwn(NUMEROS, t(i)) && t(i + 1) === 'barras'
            && ((PEDE_GRAFICO.test(t(i - 1)) && /^(?:com|para|pra|de|do|da|dos|das|comparando|mostrando|uma)$/.test(t(i + 2)))
              || (i === 0 && /^(?:com|para|pra) (?:[ao]s? )?(?:populacao|habitantes|pib|produto interno|escolas|estabelecimentos|efetivo|ovinos|bovinos|rebanho|total|numero|quantidade)\b/.test(trecho(i + 2, 4)))
              || (t(i - 2) === 'grafico' && /^(?:de|com|em)$/.test(t(i - 1)) && !/^(?:e|ou|contra|x|versus)$/.test(t(i + 2))
                && !(/[,;]/.test(palavras[i + 2]?.antes || '') && maiorEm(porNome, i + 2, maisLongo)))
              || (t(i - 1) === 'em' && PEDE_GRAFICO.test(t(i - 2)) && /^(?:a|o|as|os)$/.test(t(i + 2))))) {
          i += 2;
          continue;
        }
        // "Bezerros" e "Carneiros" podem ser municípios ou apenas uma parte do rebanho.
        const palavraComum = CLASSES.has(chave) || (sobreRebanho && PARTE_DO_REBANHO.test(chave));
        if (k === 1 && palavraComum && !(uf && !uf.errada) && !explicito && !comoMunicipio(i, chave, lugares)) { i += 1; continue; }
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
      const inicio = (ano, i) => {
        tempo.pontos.push({ ano, i, inicio: true });
        tempo.aberto = 'fim';
      };
      const N = `(0?[1-9]|[1-9]\\d|${Object.keys(NUMEROS).join('|')})`;
      const valor = (x) => NUMEROS[x] || Number(x);
      const duracao = (n, i) => {
        // A mesma duração pode ter fins diferentes para cada município.
        if (tempo.n && tempo.n !== n) tempo.varias = true;
        if (tempo.n && tempo.indiceDuracao !== i) tempo.duracaoRepetida = true;
        tempo.indiceDuracao = i;
        tempo.n = n;
      };
      const ANO = '(1[5-9]\\d\\d|2[01]\\d\\d)';
      // Os anos indicados têm de completar a duração pedida.
      const extensoes = { bienio: 2, trienio: 3, quadrienio: 4, quinquenio: 5, decada: 10 };
      localizar(`(${Object.keys(extensoes).join('|')}) (?:de )?${ANO} (?:(a|ate|e) )?${ANO}`, ([periodo, de, sep, ate], i, k) => {
        if (!sep && !/[-–—]/.test(palavras[i + k - 1].antes)) return;
        if (sep === 'e' && extensoes[periodo] !== 2) { tempo.varias = true; return; }
        if (Number(ate) - Number(de) + 1 === extensoes[periodo]) marcar(i, 1, 'tempo');
        else tempo.varias = true;
      });
      localizar(`(?:nos|naqueles|nesses|nestes|em cada um dos|p(?:a)?ra os) ${N} anos (?:que vao )?de ${ANO} (?:a|ate) ${ANO}`, ([n, de, ate], i, k) => {
        if (Number(ate) - Number(de) + 1 === valor(n)) marcar(i, k - 4, 'tempo');
        else tempo.varias = true;
      });
      // "Três valores anuais" é uma duração somente quando há referência ao fim.
      const anuais = sobreRebanho ? '(?:dados|numeros|totais) anuais' : '(?:valores|dados|numeros|estimativas|totais) anuais';
      const contarDados = (n, i) => {
        duracao(n, i);
        tempo.contaDados = true;
      };
      casar(`(?:ultim[oa]s ${N}|${N} ultim[oa]s) ${anuais}`, ([a, b], i) => contarDados(valor(a || b), i));
      localizar(`${N} ${anuais}`, ([n], i, k) => {
        if (!palavras.slice(i + k).some((p, j) => (p.t === 'ate' || (p.t === 'em' && t(i + k + j - 1) === 'terminando'))
            && /^\d{4}$/.test(t(i + k + j + 1)))) return;
        contarDados(valor(n), i);
        marcar(i, k, 'tempo');
      });
      const termino = '(?:encerrad|terminad|finalizad)[oa]';
      casar(`(?:cobrindo|abrangendo) ${N} anos (?:e )?(?:incluindo|contando) ${ANO} como (?:o )?ultimo ano`, ([n, fim], i, k) => {
        duracao(valor(n), i);
        ponto(Number(fim), i, true);
        tempo.fimNomeado = i + palavras.slice(i, i + k).findIndex((p) => p.t === fim);
      });
      const encerramento = `(?:${termino}s|terminando|acabando|que (?:terminam|terminaram|acabam|acabaram|se encerram|se encerraram)|com (?:termino|fim|final)) em|que vao ate`;
      const fimDoPeriodo = `(?:${termino}|que (?:terminou|termina|acabou|acaba|se encerrou|se encerra)|com (?:fim|final|termino)) em`;
      // A confirmação imediatamente depois do fim não é outra data. Uma repetição divergente fica sem leitura.
      localizar(`(?:ate|${encerramento}) (?:o ano (?:de )?)?${ANO} (inclusive|(?:incluindo|contando) (?:o (?:proprio )?(?:ano de )?)?(?:${ANO}|esse ano|este ano|o proprio ano(?! de )))`,
        ([ano, repeticao, outro], i, k) => {
          if (!outro || ano === outro) {
            const n = repeticao.split(' ').length;
            marcar(i + k - n, n, 'tempo');
          } else tempo.varias = true;
        });
      casar(`(?:no |do |durante o |p(?:a)?ra o )?(${Object.keys(extensoes).join('|')}) ${fimDoPeriodo} ${ANO}`, ([periodo, fim], i) => {
        duracao(extensoes[periodo], i);
        ponto(Number(fim), i, true);
      });
      // "Os três anos de PIB de X que terminam em 2020". A métrica e o lugar continuam sujeitos à leitura normal.
      if (lugares.length === 1) {
        localizar(`(?:n?os|dos) ${N} anos de (?:pib(?: per capita)?|populacao|escolas municipais|bovinos|ovinos) de (?:# )+que (?:terminam|terminaram) em ${ANO}`,
          ([n, ano], i, k) => {
            if (lugares[0].i + lugares[0].k !== i + k - 4) return;
            duracao(valor(n), i);
            marcar(i, 3, 'tempo');
            marcar(i + k - 4, 4, 'tempo');
            ponto(Number(ano), i + k - 4, true);
          });
      }
      // Uma oração que identifica o último ano ancora a janela. Não inferir a ponta de um ano solto.
      // Com a espécie, "de três anos" pode ser idade. Exigir um marcador de período ou de sequência.
      const nosAnos = '(?:n?os|dos|durante os|em cada um dos|p(?:a)?ra os)';
      const sequencia = '(?:consecutivos|seguidos|sucessivos)';
      const ultimoAno = '(?:o )?ultimo(?: ano)?';
      localizar(`(?:ultimos )?${N} anos(?: ${sequencia})? (?:(?:com|tendo|usando) ${ANO} como ${ultimoAno}|sendo ${ANO} ${ultimoAno}|(?:tendo |usando )?(?:como ${ultimoAno}|${ultimoAno} sendo) ${ANO})`,
        ([n, a, b, c], i, k) => {
          if (/^(?:de|cada|ha|faz)$/.test(t(i - 1))) return;
          duracao(valor(n), i);
          ponto(Number(a || b || c), i, true);
          marcar(i, k, 'tempo');
          tempo.fimNomeado = i + palavras.slice(i, i + k).findIndex((p) => p.t === (a || b || c));
        });
      casar(`${nosAnos} (?:ultimos )?${N} anos(?: ${sequencia})? (?:${encerramento}) ${ANO}`
        + `|(?:n?o |do )?(?:periodo|intervalo|serie) de ${N} anos ${fimDoPeriodo} ${ANO}`, ([x, fim, y, ano], i) => {
        duracao(valor(x || y), i);
        ponto(Number(fim || ano), i, true);
      });
      casar(`${nosAnos} ${N} anos(?: ${sequencia})?(?= ate )`, ([x], i) => duracao(valor(x), i));
      casar(`(?:(?:em )?cada um )?(?:n?[oa]s |d[oa]s |ne(?:ss|st)es )?ultim[oa]s ${N} anos(?: disponiveis| ${sequencia})?`, ([x], i) => duracao(valor(x), i));
      casar(`(?:(?:em )?cada um )?(?:n?os |dos )?${N} ultimos anos(?: disponiveis| ${sequencia})?`, ([x], i) => duracao(valor(x), i));
      casar(`(?:(?:em )?cada um )?(?:n?os |dos )${N} anos mais recentes(?: da serie)?`, ([x], i) => duracao(valor(x), i));
      if (sobreRebanho) {
        casar('(?:no |do )?ultimo trienio', (_, i) => duracao(3, i));
        // Exija o contexto temporal. "Animais de três anos" indica idade.
        casar(`nos ${N} anos anteriores a (1[5-9]\\d\\d|2[01]\\d\\d)`, ([x, ano], i) => {
          duracao(valor(x), i);
          ponto(Number(ano) - 1, i, true);
        });
      }
      // Nos rebanhos, "um ano antes de 2020" pode ser a idade dos animais, e continua sem resposta.
      if (sobreEscolas || !sobreRebanho) {
        const ANTES = 'antes de|anterior(?:es)? a';
        const DEPOIS = 'depois de|apos|(?:seguinte|posterior)(?:es|s)? a';
        casar(`(?:em|durante) ${N} anos(?= ate )`, ([x], i) => duracao(valor(x), i));
        // "Nos dois anos antes de 2023" é um intervalo. "Dois anos antes de 2023" é um ano só.
        casar(`n?os ${N} anos (?:(${ANTES})|${DEPOIS}) ${ANO}`, ([x, antes, ano], i) => {
          if (antes) {
            duracao(valor(x), i);
            ponto(Number(ano) - 1, i, true);
          } else {
            ponto(Number(ano) + 1, i);
            ponto(Number(ano) + valor(x), i);
          }
        });
        casar(`(?:${N} anos?|(?:no|do|o) ano) (?:(${ANTES})|${DEPOIS}) ${ANO}`, ([x, antes, ano], i) => {
          const n = x ? valor(x) : 1;
          ponto(Number(ano) + (antes ? -n : n), i);
        });
      }
      casar(`(?:na |da )?ultima decada`,(_, i) => duracao(10, i));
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
      casar('[nd]?este ano|(?:n?o )?ano (?:atual|corrente)', (_, i) => ponto(anoCorrente, i));
      // Preservar a indicação do intervalo antes de ler "último ano" isoladamente.
      const serieInteira = (_, i, k) => {
        marcar(i, k, 'tempo');
        tempo.serieInteira = { i, k };
      };
      localizar('ao longo de todo o periodo (?:pesquisado|disponivel)|todos os registros anuais(?: disponiveis)?', serieInteira);
      if (!sobreEscolas) localizar('do primeiro(?: ano)? (?:ao|ate o) ultimo ano da serie(?: historica)?', serieInteira);
      if (!sobreEscolas) localizar('(?:desde o|a partir do) primeiro (?:dado|registro|levantamento) disponivel', serieInteira);
      // "Últimos valores" só identifica um ano se houver várias cidades e um dado por cidade.
      if (lugares.length > 1 && !tempo.pontos.length && !tempo.n && !sobreRebanho) {
        casar('ultim[oa]s (?:dados|valores|numeros|estimativas|totais) (?:disponiveis|publicad[oa]s|divulgad[oa]s)', (_, i) => ponto(null, i));
      }
      if (sobreEscolas || sobreRebanho) {
        casar('(?:ultima contagem|ultimo total)(?: disponivel| publicad[oa]| divulgad[oa])?', (_, i) => ponto(null, i));
      }
      // "Mais nova" só ao lado do dado: em "população mais nova" é a idade.
      casar('hoje(?: em dia)?|agora|atual|atuais|atualmente|atualizad[oa]s?|no momento|(?:o |a )?mais (?:recentes?|atual|atuais|atualizad[oa]s?)'
        + '|(?:estimativa|dado|numero|valor|levantamento)s? mais nov[oa]s?'
        + '|ultima atualizacao|ultimo ano com dados|ultim[oa] (?:ano|dado|registro|estimativa|numero|periodo|valor)(?: (?:disponivel|publicad[oa]|divulgad[oa]|da serie|que saiu))?', (_, i) => ponto(null, i));
      casar(`(?:de |do ano de )?${ANO} em diante|(?:de )?${ANO} p(?:a)?ra ca`, ([a, b], i) => inicio(Number(a || b), i));
      casar(`desde (?:o ano (?:de )?|de )?${ANO}|a partir (?:do ano )?de ${ANO}`, ([a, b], i) => inicio(Number(a || b), i));
      casar(`(?:depois de|apos) ${ANO}`, ([a], i) => inicio(Number(a) + 1, i));
      casar(`antes de ${ANO}`, ([a], i) => { ponto(Number(a) - 1, i, true); tempo.aberto = 'comeco'; });
      casar(`ate (?:o (?:fim|final) (?:de |do ano de )|o ano (?:de )?)?${ANO}`, ([a], i) => { ponto(Number(a), i, true); tempo.aberto = 'comeco'; });
      casar(ANO, ([a], i) => ponto(Number(a), i));
      if (tempo.pontos.length === 1 && !tempo.aberto && !tempo.n) {
        const [base] = tempo.pontos;
        localizar('e no ano seguinte', (_, i, k) => {
          if (base.i !== i - 1 || !/^\d{4}$/.test(t(base.i))) return;
          marcar(i, k, 'tempo');
          ponto(base.ano + 1, i + 1);
        });
      }
      if (!tempo.pontos.length && !tempo.n) {
        casar('no (?:fim|final) da serie(?: historica)?', (_, i) => ponto(null, i));
        localizar('do primeiro dado (?:ao|ate o) ultimo(?: dado)?', serieInteira);
      }
      // "de 2018 até hoje", "do começo ao fim": o "até" que sobrou ao lado de uma data.
      // "Até 31 de dezembro do ano de 2020" e "até o fim do ano passado" têm a mesma
      // função que "até 2020". A marca de fim precisa ficar no ano, inclusive com duração relativa.
      if (sobreRebanho) {
        localizar('(?:ao (?:encerrar|fechar|terminar)|quando (?:terminou|acabou|se encerrou))(?: o ano(?: de)?)?(?= #)|(?:(?:dia )?31 (?:de dezembro|12)|fim|final|fechamento|encerramento|termino|ultimo dia)(?: (?:do ano(?: de)?|de ano de|do|de))?', (_, i, k) => {
          if (t(i - 1) === 'cada') return;
          const data = tempo.pontos.find((p) => p.i === i + k);
          if (data) { data.i = i; data.encerra = true; }
          else if (t(i + k - 1) !== 'ano' && !['12', 'dezembro'].includes(t(i + k - 1))) return;
          marcar(i, k, 'tempo');
        });
        localizar('posicao de(?= # )', (_, i, k) => {
          if (t(i + k) === '31' && tempo.pontos.some((p) => p.i === i + k && p.encerra)) marcar(i, k, 'tempo');
        });
        localizar('desde(?: o)?|a partir d[eo]', (_, i, k) => {
          const data = tempo.pontos.find((p) => p.i === i + k && !p.fim);
          if (!data) return;
          marcar(i, k, 'tempo');
          data.i = i;
          data.inicio = true;
          tempo.aberto = 'fim';
        });
        // "No fim de 2023, nos últimos três anos": a duração conta de 2023, não do último ano da série.
        // "Desde o fim de 2023" continua sendo o começo.
        if (tempo.n && tempo.pontos.length === 1) {
          const [data] = tempo.pontos;
          localizar('(?:terminando|com (?:fim|final))(?: em| no)?', (_, i, k) => {
            if (data.i !== i + k) return;
            marcar(i, k, 'tempo');
            data.i = i;
            data.encerra = true;
          });
          // "No fim de 2023 e nos últimos três anos" pede dois períodos: sem a marca de fim, a tela pergunta.
          let j = Math.max(data.i, tempo.indiceDuracao) - 1;
          while (/^(?:a|o|no|na|em|evolucao)$/.test(t(j))) j -= 1;
          if (data.encerra && !data.inicio && !LIGA.has(t(j))) data.fim = true;
        }
      } else if (tempo.n && !tempo.varias && tempo.pontos.length === 1 && tempo.pontos[0].ano && !tempo.pontos[0].inicio) {
        // Nos outros temas, só o fim de um ano escrito ao lado dele. Dia, mês e semestre continuam sem resposta.
        // "No fim de 2023 e nos últimos três anos" pede dois períodos.
        const [data] = tempo.pontos;
        localizar('(?:no|ate o) (?:fim|final) (?:do ano(?: de)?|do|de)|(?:terminando|com (?:fim|final)) (?:em|no)', (_, i, k) => {
          if (data.i !== i + k || LIGA.has(t(i - 1)) || LIGA.has(t(tempo.indiceDuracao - 1))) return;
          if (['terminando', 'com'].includes(t(i)) && uso[i - 1]?.classe !== 'tempo') return;
          marcar(i, k, 'tempo');
          data.i = i;
          data.fim = true;
          tempo.contextual = true;
        });
      }
      // "Começando em 2013 e terminando em 2018", "indo de 2019 a 2024".
      if (!tempo.n) localizar('(comecando|iniciando|partindo|terminando|parando|indo)(?: (?:em|de))?', ([verbo], i, k) => {
        const data = tempo.pontos.find((p) => p.i === i + k);
        if (!data) return;
        if (verbo === 'indo') {
          if (tempo.pontos.length === 2) marcar(i, k, 'tempo');
          return;
        }
        const termina = verbo === 'terminando' || verbo === 'parando';
        if (termina ? data.inicio : data.fim) return;
        marcar(i, k, 'tempo');
        data[termina ? 'fim' : 'inicio'] = true;
        tempo.aberto = termina ? 'comeco' : 'fim'; // Só conta quando há um ano só.
      });
      // "Até 2020, partindo do início da série" já tem o fim explícito. No sentido
      // inverso, "de 2020 até o fim da série" deixa o último ano a cargo da ficha.
      if (!tempo.n && tempo.pontos.length === 1) {
        const [data] = tempo.pontos;
        if (!tempo.aberto && data.ano) {
          // A indicação do primeiro ano só confirma uma data escrita. A ficha ainda precisa concordar.
          if (!sobreEscolas) localizar('no primeiro ano da serie(?: historica)?', (_, i, k) => {
            if (data.i !== i + k || !palavras[data.i].antes.includes(',') || Number(t(data.i)) !== data.ano) return;
            marcar(i, k, 'tempo');
            tempo.extremo = 'inicio';
          });
          localizar('(?:logo )?no (inicio|comeco|fim|final) da serie(?: historica)?', ([extremo], i, k) => {
            if (i !== data.i + 1 || !palavras[i].antes.includes(',')) return;
            if (tempo.extremo) tempo.varias = true;
            marcar(i, k, 'tempo');
            tempo.extremo = /^(?:inicio|comeco)$/.test(extremo) ? 'inicio' : 'fim';
          });
        }
        if (data.fim) {
          localizar('(?:partindo |comecando |iniciando )?do (?:inicio|comeco) da serie(?: historica)?', (_, i, k) => {
            if (i + k === data.i || (i > data.i && palavras[i].antes.includes(','))) marcar(i, k, 'tempo');
          });
        } else if (data.ano && (data.inicio || t(data.i - 1) === 'de')) {
          localizar('ate (?:o )?(?:fim|final) da serie(?: historica)?', (_, i, k) => {
            if (Number(t(i - 1)) !== data.ano || uso[i - 1]?.classe !== 'tempo') return;
            marcar(i, k, 'tempo');
            tempo.aberto = 'fim';
          });
        }
      }
      if (sobreRebanho) casar('ate o ultimo levantamento(?: disponivel)?', (_, i) => {
        ponto(null, i, true);
        tempo.aberto = 'comeco';
      });
      casar('ate(?: o| a)?', (_, i, k) => {
        const data = tempo.pontos.find((p) => p.i === i + k);
        if (data) {
          data.fim = true;
          tempo.aberto = 'comeco';
        } else tempo.fimIndefinido = true;
      });

      // ---- palavras e expressões dos dicionários
      const classes = {};
      const anotar = (i, k, classe, detalhe) => { marcar(i, k, classe, detalhe); (classes[classe] ||= []).push({ i, k, detalhe, escrito: escrito(i, k) }); };
      const ligarFrase = (expressao, aceita = () => true) => localizar(expressao, (_, i, k) => { if (aceita(i, k)) anotar(i, k, 'ligacao'); });
      if (tempo.serieInteira) anotar(tempo.serieInteira.i, tempo.serieInteira.k, 'evolucao');
      // A pergunta escolhe entre as cidades escritas, e o painel lado a lado responde. "Cidades com PIB maior que Natal e
      // Recife" procura em todas, e "qual cresceu mais" pede uma conta. No PIB, a busca não escolhe o maior nem o menor.
      const lerFrase = () => ` ${palavras.map((p, i) => {
        if (uso[i]?.classe === 'municipio') return lugares.some((x) => x.i === i) ? '#' : '';
        if (uso[i]?.classe === 'estado') return '@';
        // “Posição de 31 de dezembro” data o efetivo. “Posição no ranking” pede uma classificação.
        if ((p.t === 'posicao' || p.t === 'quando') && uso[i]?.classe === 'tempo') return 'data';
        return p.t === 'e' && /é/i.test(p.escrita) ? 'eh' : p.t;
      }).filter(Boolean).join(' ')} `.replace(/ lider(?:a|ava|ou) (?:em |no )?/, ' tem o maior ');
      const lida = lerFrase();
      const sobrePib = temPib && palavras.some((p, i) => /^pibs?$/.test(p.t) || ['p i b', 'produto interno bruto'].includes(trecho(i, 3)));
      const comparaCidades = !sobrePib && lugares.length === 2 && PEDIDO_DE_ESCOLA.escolha.test(lida)
        && !['ranking', 'extremo', 'soReferencia'].some((x) => PEDIDO_DE_ESCOLA[x].test(lida))
        && !/ (?:cidades|municipios) (?:com|que|onde) /.test(lida)
        && !palavras.some((p) => CRESCIMENTO.includes(p.t) || EVOLUCAO.includes(p.t));
      const umAno = !tempo.n && tempo.pontos.length === 1 && Boolean(tempo.pontos[0].ano);
      const seriePedida = tempo.n || tempo.pontos.length > 1 || tempo.aberto;
      if (!sobrePib && lugares.length === 2 && !seriePedida && !/ (?:quant[oa]s?|qtd|qts|qt[oa]s|qnts) /.test(lida)) {
        const [a, b] = lugares;
        localizar('(?:ganha|ganhava|ganhou) d[aeo](?= #)', (_, i, k) => {
          if (i === a.i + a.k && i + k === b.i && t(b.i + b.k) === 'em') anotar(i, k, 'comparacao');
        });
      }

      // Referência e fonte qualificam o dado, não a métrica. Só leia o complemento já reconhecido.
      const dataEm = (i, k) => uso[i + k]?.classe === 'tempo';
      ligarFrase('(?:referentes?|relativ[oa]s?)(?= ao (?:total|numero) de | a quantidade de )', (i) =>
        palavras.slice(0, i).some((p) => /^(?:dados|numeros|valores|totais)$/.test(p.t)));
      ligarFrase('(?:referentes?|relativ[oa]s?) (?:a|ao ano de|aos anos de)(?= #)', dataEm);
      ligarFrase('(?:olhando|considerando|usando|tomando)(?: so| apenas| somente)?(?: [oa]s?)?(?= #)', dataEm);
      ligarFrase('(?:usando|considerando|conforme|segundo|com base n[oa]s?) (?:[oa]s? )?(?:dados?|numeros?|valores?|estimativas?)(?= #)', dataEm);
      ligarFrase('dados(?= #)', dataEm);
      ligarFrase('dados(?= (?:d[aeo]s?|sobre) (?:as? |os? )?(?:escolas?|colegios?|unidades de ensino|estabelecimentos de ensino|redes? municipa(?:l|is)) )', () => temEscolas);
      ligarFrase('no caso d[aeo](?= #)', (i, k) => uso[i + k]?.classe === 'municipio');
      ligarFrase('(?:estou|to) (?:atras|em busca) d[aeo]s?|tenho interesse (?:em|n[ao]s?)|(?:so )?me falta(?:m)?(?= (?:uma?|[oa]s?) (?:dado|valor|numero|total|quantidade))',
        (i) => !i || /[.?!]/.test(palavras[i].antes));
      ligarFrase('(?:que )?(?:foi|foram|era|eram) (?:divulgad|publicad|estimad|apurad)[oa]s?', (i) =>
        /^(?:pibs?|bruto|capita|dados?|valores?|numeros?|totais|total|estimativas?|habitantes?|pessoas?|morador(?:es)?|populacao|ovinos|bovinos|cabecas|efetivos?)$/.test(t(i - 1)));
      ligarFrase('quantidades(?= de )');
      ligarFrase('que se tem(?= de )', (i) => /^(?:dado|numero|valor|registro|total)$/.test(t(i - 1)));
      ligarFrase('que consta(?:va)? (?:para|pra)(?= #)', (i, k) => uso[i + k]?.classe === 'municipio');
      ligarFrase('se estima(?:va)? que (?:residam|morem|vivam|residissem|morassem|vivessem)', (i) =>
        /^(?:pessoas|habitantes|moradores)$/.test(t(i - 1)));
      if (!sobreEscolas && !sobreRebanho && !sobrePib && / (?:habitantes|moradores|populacao) /.test(lida)) ligarFrase('demografica', (i) => t(i - 1) === 'evolucao');
      if (!sobreEscolas && !sobreRebanho && !sobrePib) ligarFrase('contingente(?= populacional(?: |$))');
      ligarFrase('ficou em quanto|atingiu(?= (?:o |a )?(?:pib|produto interno bruto|populacao|efetivo|total|numero|quantidade) )',
        (i) => t(i) === 'ficou' || (i >= 2 && /^(?:que|qual) valor$/.test(trecho(i - 2, 2))));
      ligarFrase('(?:pode|poderia|consegue) (?:me )?passar|(?:puxa|puxe|bota|bote)(?= (?:pra mim |para mim )?(?:uma? |numa? |em )?(?:tabela|grafico|barras|linhas|serie) )',
        (i) => !i || /^(?:me|favor|gentileza)$/.test(t(i - 1)) || /[,.!?]/.test(palavras[i].antes));
      ligarFrase('a gente (?:quer|queria|consegue|pode)(?= (?:ver|saber|comparar|tracar|consultar|montar|fazer|checar|conferir|uma? (?:tabela|grafico)) )');
      ligarFrase('onde (?:eu )?(?:vejo|posso ver|consigo ver)(?= (?:em|numa?) (?:tabela|grafico) )');
      ligarFrase('algum(?= dado )|mesmo$', (i) => t(i) === 'algum' || /^(?:escolas|colegios|habitantes|moradores|bovinos|ovinos|pib)$/.test(t(i - 1)));
      if (sobrePib) ligarFrase('quanto (?:corresponde|correspondia|correspondeu)(?= (?:o )?(?:pib|produto interno bruto)(?: |$))');

      // "Entre X e Y, onde há mais ...?" pede o mesmo painel que "quem tem mais?".
      if (!sobrePib && lugares.length === 2 && / entre # (?:e|ou) # onde (?:havia|ha|tem|tinha|mora|vive) (?:mais|menos) /.test(lida)
          && !palavras.some((p) => CRESCIMENTO.includes(p.t) || EVOLUCAO.includes(p.t))) {
        ligarFrase('onde(?= (?:havia|ha|tem|tinha|mora|vive) (?:mais|menos) )');
        if (sobreRebanho) ligarFrase('(?:mais|menos)(?= (?:bovinos|ovinos|cabecas)(?: |$))');
      }

      // Formas de pedir uma série ou um valor, comuns a todos os temas.
      // A finalidade precisa terminar antes do pedido ou introduzir um lugar reconhecido.
      // Não consuma um complemento aberto: pode ser um recorte ("para um trabalho rural").
      ligarFrase('(?:para|pra) (?:um |o )?trabalho d[aeo] (?:escola|colegio)$', (i) => i > 0);
      const documento = '(?:trabalho|exercicio|seminario|aula|apresentacao|slide|perfil|ficha(?: municipal)?|relatorio|materia|reportagem|jornal|cartaz|texto|pauta|levantamento|pesquisa|nota|estudo|planilha|anuario|boletim|mural|atividade|edicao|suplemento|caderno)';
      const complemento = '(?: d[ao] (?:escola|colegio|faculdade|turma|associacao|gremio|conselho|jornal)| de (?:geografia|historia|matematica|economia)| sobre a (?:educacao|rede municipal)| d[ao] (?:municipio|cidade)(?= de # ))?';
      localizar('(?:(?:e )?(?:para|pra|pro)(?: (?:fechar|atualizar|ilustrar|completar|preparar|montar)| (?:incluir|colocar|usar) n[ao])?|(?:estou|to) (?:fazendo|conferindo|preparando|fechando|apurando|montando))'
        + ` (?:(?:uma?|[ao]|meu|minha) )?${documento}${complemento}`, (_, i, k) => {
        if (i !== 0) return;
        const fim = i + k;
        if (sobreRebanho && /^(?:pesquisa|estudo)$/.test(t(fim - 1)) && !/^(?:estou|to)$/.test(t(i))
            && !/^(?:fechar|atualizar|ilustrar|completar|preparar|montar)$/.test(t(i + 1)) && t(fim) !== 'sobre') return;
        const referencia = /^(?:de|sobre|em)$/.test(t(fim)) && ['municipio', 'tempo'].includes(uso[fim + 1]?.classe);
        // O município da pauta pode ser diferente do que se pede na pergunta.
        if (referencia && uso[fim + 1].classe === 'municipio' && lugares.length > 1) return;
        if (referencia || /[,.:!?]/.test(palavras[fim]?.antes || '') || /^(?:preciso|quero|queria|gostaria)$/.test(t(fim))) {
          anotar(i, k, 'finalidade');
        }
      });
      // No fim do pedido, a finalidade de uma tabela ou série não restringe os animais.
      // Já "animais para pesquisa" pode limitar a contagem a um grupo específico.
      localizar(`(?:para|pra) (?:uma?|[oa]) ${documento}${complemento}$`, (_, i, k) => {
        if (!i || (sobreRebanho && !/^(?:tabela|tabelinha|grafico|linhas|barras)$/.test(t(i - 1))
            && !(uso[i - 1]?.classe === 'tempo' && / (?:serie|historico|tabela|grafico) /.test(lida)))) return;
        anotar(i, k, 'finalidade');
      });
      ligarFrase('(?:a associacao|o conselho|a turma|o gremio) (?:quer|queria|precisa)(?= (?:ver|saber|comparar|tracar|uma? (?:tabela|grafico)) )', (i) => !i);
      ligarFrase('(?:pra|para) apresentar n[ao] (?:assembleia|reuniao|seminario|aula)$', (i) => i > 0);
      // O formato usado no trabalho não é necessariamente o formato solicitado.
      localizar('(?:pra|para) (?:eu )?(?:fazer|montar|preparar) (?:uma? )?(?:grafico|tabela|trabalho|apresentacao) (?:na escola|no colegio|na faculdade)', (_, i, k) => {
        if (!i && /[,.:!?]/.test(palavras[k]?.antes || '')) anotar(i, k, 'finalidade');
      });
      ligarFrase('(?:preencher|completar) (?:a|uma) (?:coluna|linha) de(?= # com )', (i, k) => dataEm(i, k) && /^(?:preciso|quero|para|pra)$/.test(t(i - 1)));
      ligarFrase(`(?:para|pra) (?:o meu|a minha) ${documento}$`, (i) => i > 0 && !sobreRebanho);
      ligarFrase(`(?:para|pra) (?:conferir|checar) os (?:numeros|dados) d[ao] ${documento}$`, (i) => i > 0 && !sobreRebanho);
      ligarFrase('(?:estou|to) (?:pesquisando|conferindo|buscando|investigando)|(?:preciso|quero|queria|gostaria de) (?:conferir|confirmar|verificar|checar)|consigo(?= (?:ver|consultar|comparar|saber) )'
        + '|quais foram(?= as (?:estimativas|quantidades))|(?:estao|estavam) disponiveis(?= (?:para|em|de|entre) )');
      if (lugares.length > 1) {
        ligarFrase('cada (?:cidade|municipio) em separado|(?:separa|separe|separar) por (?:cidade|municipio)(?= (?:numa|em) tabela )');
        ligarFrase('(?:na comparacao entre|considerando)(?= #)', (i, k) => uso[i + k]?.classe === 'municipio' && i + k === lugares[0].i);
        ligarFrase('separadamente|respectivamente|respectiv[oa]s?(?= (?:numeros?|valores?|redes?|totais|populacoes) )|separad[oa]s? por (?:cidade|municipio)');
        ligarFrase(`(?:comparar|compare|compara) ${N} (?:cidades|municipios)`, (i) => valor(t(i + 1)) === lugares.length);
        if (lugares.length === 2) localizar('como (?:as duas|os dois) se compar(?:am|avam)', (_, i, k) => anotar(i, k, 'comparacao'));
      }
      // A linha ou coluna de uma tabela não pede um segundo gráfico.
      const tabela = / (?:tabela|tabelinha|tabelar) /.test(lida);
      ligarFrase('(?:use|usa|utilize|utiliza)(?= (?:uma? |[oa]s? )?(?:grafico|tabela|barras?|linhas?|colunas?)(?: |$))',
        (i) => !i || /^(?:favor|gentileza)$/.test(t(i - 1)) || /[.!?]/.test(palavras[i].antes));
      ligarFrase('mesma(?= linha do tempo )');
      if (tabela) {
        ligarFrase('(?:reunir|reuna)(?= (?:numa|em uma|em) tabela (?:o |a |os |as )?(?:quantidade|total|numero|dados|valores|efetivo|contagem) )');
        localizar('uma (?:linha|coluna)(?: da tabela)? (?:por |(?:para|pra) cada )(?:cidade|municipio|ano)|um(?:a cidade| municipio) por (?:linha|coluna)', (_, i, k) => {
          if (t(i + k - 1) === 'ano') {
            anotar(i, k - 2, 'grafico', 'tabela');
            anotar(i + k - 2, 2, 'evolucao');
          } else anotar(i, k, 'grafico', 'tabela');
        });
        // O conteúdo da coluna ainda precisa passar pela leitura da métrica e dos recortes.
        if (lugares.length > 1 && / (?:para|pra) cada (?:cidade|municipio) /.test(lida)) {
          localizar('uma (?:linha|coluna)(?= de )', (_, i, k) => anotar(i, k, 'grafico', 'tabela'));
        }
        ligarFrase('ao lado de(?= cada uma? )|copiar (?:para|pra) uma planilha');
      }
      localizar('tabelinha', (_, i, k) => anotar(i, k, 'grafico', 'tabela'));
      ligarFrase('(?:anote|anota|me arrum[ae]|de preferencia)(?= (?:em (?:uma? )?|numa? )?(?:tabela|grafico|barras|linhas?)(?: |$))');
      if (tabela || / grafico /.test(lida)) ligarFrase('me ajudaria$');
      if (!sobreEscolas && tempo.pontos.length === 2 && / tanto em \d{4} como em \d{4} /.test(lida)) {
        ligarFrase('tanto(?= em # como em #)|como(?= em #)', (i) => dataEm(i, 2) && (t(i) === 'tanto' || uso[i - 1]?.classe === 'tempo'));
      }
      ligarFrase('so|unico', (i) => /^(?:num|um)$/.test(t(i - 1)) && t(i + 1) === 'grafico');
      if (seriePedida && (tempo.pontos.length !== 2 || tempo.aberto || / entre \d{4} e \d{4} | \d{4} a \d{4} /.test(lida)
          || tempo.pontos[1].ano === tempo.pontos[0].ano + 1)) ligarFrase('separad[oa]s(?= por ano(?: |$))');
      localizar('por(?= lado a lado )', (_, i, k) => anotar(i, k, 'comparacao'));
      ligarFrase('(?:bota|bote)(?= lado a lado )', (i) => i === 0 || t(i - 1) === 'me');
      ligarFrase('como (?:fica|ficou|ficam|ficaram|ficavam|foi|esta|era|eram(?! (?:os |as )?(?:habitantes|moradores|pessoas)(?: |$))|se comportou|se compar(?:a|am|ava|avam))'
        + '|em quanto ficou|deu quanto|quanto (?:ficou|deu|dava)|(?:estou|to) procurando|lado a lado|acompanhar|me ve(?= (?:numa|uma|em) )'
        + '|(?:traca|trace|tracar|desenhar)(?= (?:(?:n[ou]m?|em um|o) mesmo |uma? |[oa]s? |duas |tres )?(?:linhas?|graficos?|curvas?|barras|evolucao) )|mesmo(?= grafico(?: |$))|mesma(?= tabela(?: |$))'
        + '|quais foram(?= os (?:valores|numeros|totais))');
      ligarFrase('(?:abrangendo|cobrindo)(?: o)?(?: periodo| intervalo)?(?: de)?(?= # )', (i, k) => uso[i + k]?.classe === 'tempo');
      // "Como vai ser" pede previsão.
      ligarFrase('como vai(?= a economia(?: |$))');
      if (!sobreEscolas) ligarFrase('como (?:estava|estavam|anda|andam|andava|andavam)|tamanho(?= da populacao(?: |$))');
      ligarFrase('como (?:vem|vinha|veio)(?= mudando(?: |$))');
      localizar('como tem mudado|mudando|mudou alguma coisa|ao longo (?:da serie(?: historica)?|do historico)|(?:ao longo de )?(?:toda a serie(?: historica)?|todo o historico)|(?:o )?caminho(?= d[ao] (?:pib|populacao|rebanho) )',
        (_, i, k) => anotar(i, k, 'evolucao'));
      localizar('avancou|recuou|foi (?:pra|para) cima ou (?:pra|para) baixo', (_, i, k) => anotar(i, k, 'crescimento'));
      ligarFrase('muito', (i) => CRESCIMENTO.includes(t(i - 1)));
      ligarFrase('chegava a(?= quant[oa]s )');
      // "Como evoluiu o PIB", "ver como a população de Santos mudou".
      localizar('como(?= (?:[oa]s? (?:[^ ]+ )+)?(?:evoluiu|evoluiram|variou|variaram|mudou|cresceu|cresceram|diminuiu|caiu|andou|andaram)(?: |$))', (_, i) => {
        anotar(i, 1, 'ligacao');
        const j = palavras.findIndex((p, n) => n > i && !uso[n] && /^(?:andou|andaram)$/.test(p.t));
        if (j > 0) anotar(j, 1, 'evolucao');
      });
      ligarFrase('(?:tem|teria) como(?= (?:me |nos |eu )?(?:mostrar|ver|saber|dizer|informar|comparar|por|colocar|listar|organizar|montar|fazer|gerar|trazer|consultar)(?: |$))'
        + '|me (?:conta|conte|fala|fale)|solicito|organize|organizar|organiza(?= (?:por ano|em tabela|numa tabela) )|apresente|apresentar'
        + '|prefiro(?= (?:(?:em|uma|um|o|a|de) )*(?:tabela|grafico|barras|colunas|linha)(?: |$))'
        + '|algo(?= (?:de|em|no|na|sobre|para|#)(?: |$))|quanto foram(?= os? )|tanto(?= (?:[^ ]+ )*(?:quanto|como)(?: |$))'
        + '|(?:vem|vinha|veio)(?= (?:subindo|caindo|crescendo|aumentando|diminuindo|encolhendo)(?: |$))');
      ligarFrase('(?:tem|teria) como(?: me)?(?= #)', (i, k) => /^(?:tracar|desenhar)$/.test(t(i + k)));
      // Depois de "tem como", que precisa ler o verbo.
      ligarFrase('(?:liste|lista|listar)(?= (?:ano a ano )?(?:em (?:uma )?|numa )tabela(?: |$))',
        (i, k) => !sobreEscolas || /^(?:ano a ano )?(?:em (?:uma )?|numa )tabela (?:com )?(?:quant[oa]s|o numero|o total|a quantidade)\b/.test(trecho(i + k, 9)));
      ligarFrase('(?:pode|poderia|consegue) (?:me )?puxar|me (?:arruma|arrume)(?= (?:uma? |[ao] )?(?:tabela|grafico|serie|numero) )'
        + '|o que voces tem(?= (?:de|sobre) #)|voces tem(?= (?:[ao] |uma? )?(?:serie|historico|evolucao|dados|numero|total) )|pros(?= anos )');
      ligarFrase('(?:que|quais) (?:dados|numeros|valores|informacoes) voces tem|(?:pode|poderia|consegue) me dar|conferir(?= (?:um |o )?dado )');
      ligarFrase('voces tem', (i) => /^(?:educacao|economia)$/.test(t(i - 1)) && / (?:que|quais) dados /.test(lida));
      ligarFrase('(?:para|pra) (?:uma|a) (?:ficha|apresentacao) (?:de|sobre)(?= # )',
        (i, k) => !i && uso[k]?.classe === 'municipio');
      ligarFrase('em termos de(?= (?:pib|produto interno bruto|efetivo|populacao|habitantes|moradores|numero de escolas)(?: |$))');
      ligarFrase('municipal', (i) => /^(?:populacao|economia)$/.test(t(i - 1)));
      ligarFrase('saiu(?= a estimativa de )|estamos falando', (i) => t(i) === 'saiu' || /^(?:moradores|habitantes|pessoas)$/.test(t(i - 1)));
      ligarFrase('vale(?= (?:pra|para) )', (i) => /^(?:habitantes|moradores|populacao)$/.test(t(i - 1)));
      ligarFrase('na faixa de(?= # a #)', (i) => /^\d{4}$/.test(t(i + 3)) && /^\d{4}$/.test(t(i + 5)));
      if (lugares.length === 2) {
        if (/ como # se compar(?:a|ava) (?:a|com) # /.test(lida)) {
          ligarFrase('como', (i) => i + 1 === lugares[0].i);
          localizar('se compar(?:a|ava) (?:a|com)', (_, i, k) => { if (i + k === lugares[1].i) anotar(i, k, 'comparacao'); });
        }
        ligarFrase('junt[oa]s(?= (?:para|pra) (?:eu )?comparar )');
        if (/ (?:duas (?:curvas|linhas)|uma (?:linha|curva)) /.test(lida)) {
          ligarFrase('outra (?:com|para|pra)(?= [oa] de #)', (i) => t(i - 1) === 'e' && uso[i + 4]?.classe === 'municipio');
        }
        if (/ (?:numa|em uma) linha /.test(lida)) ligarFrase('em outra(?= [oa] de #)', (i) => uso[i + 4]?.classe === 'municipio');
        if (tabela && / uma (?:linha|coluna) (?:para|pra) # e outra (?:para|pra) # /.test(lida)) {
          localizar('uma (?:linha|coluna) (?:para|pra)(?= #)', (_, i, k) => {
            if (i + k === lugares[0].i) anotar(i, k, 'grafico', 'tabela');
          });
        }
        if (/ uma (?:(?:linha|coluna) )?(?:para|pra|de) # e outra (?:para|pra|de) # /.test(lida) && (tabela || / linhas? /.test(lida))) {
          ligarFrase('outra(?= (?:para|pra|de) #(?: |$))', (i, k) => uso[i + k + 1]?.classe === 'municipio');
          localizar('uma(?= (?:para|pra|de) # )', (_, i) => { if (uso[i + 2]?.classe === 'municipio') anotar(i, 1, 'comparacao'); });
        }
      }
      localizar(`${N} (linhas|curvas|barras|colunas)`, ([n, tipo], i, k) => {
        if (/^(?:linhas|colunas)$/.test(tipo) && / (?:tabela|tabelinha|tabelar) /.test(lida)
            && !/ grafico /.test(lida) && !/^(?:trace|tracar|desenhe|desenhar)$/.test(t(i - 1))) {
          anotar(i, k, 'formatoTabela');
          return;
        }
        const linha = tipo === 'linhas' || tipo === 'curvas';
        if (!lugares.length) return;
        anotar(i, k, 'grafico', linha ? 'linha' : 'barras');
        classes.grafico.at(-1).quantidade = valor(n);
      });
      if (seriePedida || / (?:serie|historico|evolucao|trajetoria) /.test(lida)) {
        localizar('uma barra (?:por|(?:pra|para) cada) ano', (_, i, k) => {
          anotar(i, 2, 'grafico', 'barras');
          anotar(i + 2, k - 2, 'evolucao');
        });
      }
      if (classes.grafico?.some((g) => g.detalhe === 'barras') && tempo.pontos.length === 2) {
        localizar('uma de # e outra de #', (_, i) => {
          if (dataEm(i, 2) && dataEm(i, 6)) {
            anotar(i, 2, 'grafico', 'barras');
            anotar(i + 4, 2, 'grafico', 'barras');
          }
        });
        ligarFrase('outra com(?= [oa] de #)', (i) => t(i - 1) === 'e' && uso[i + 4]?.classe === 'tempo');
        ligarFrase('outra (?:pra|para)(?= #)', (i) => t(i - 1) === 'e' && uso[i + 2]?.classe === 'tempo');
      }
      ligarFrase('disponiveis', (i) => /^(?:estimativas|dados|numeros|valores|habitantes|moradores|populacao)$/.test(t(i - 1)));
      ligarFrase('disponivel', (i) => i >= 2 && (trecho(i - 2, 2) === 'cada ano' || /^(?:serie|historico)$/.test(t(i - 1))));
      ligarFrase('ao longo', (i, k) => uso[i + k]?.classe === 'tempo' && tempo.indiceDuracao === i + k);
      ligarFrase('busco(?= (?:o|a|os|as|uma?) )|contava com(?= quant[oa]s )|como (?:eu )?faco (?:pra|para) (?:ver|consultar|saber)(?= quant[oa]s )');
      ligarFrase('aponta(?:va)?(?= quant[oa]s )', (i) => palavras.slice(0, i).some((p) => /^(?:dado|levantamento|registro)$/.test(p.t)));
      ligarFrase('saiu(?= (?:quanto|o (?:total|numero|valor)|a quantidade) )|aquele(?= dado de )|quais foram(?= (?:o |os )?pibs? )');
      if (sobreRebanho || sobreEscolas) {
        ligarFrase('levantamento', (i) => t(i + 1) === 'mais' && uso[i + 1]?.classe === 'tempo');
        ligarFrase('no levantamento(?: municipal)? de(?= #)', (i, k) => uso[i + k]?.classe === 'tempo');
        localizar('contagem anual(?= de )', (_, i, k) => anotar(i, k, 'evolucao'));
        ligarFrase('contagem(?= por ano(?: |$))', (i) => t(i - 1) === 'uma');
        ligarFrase('contagem', (i) => t(i + 1) === 'mais' && uso[i + 1]?.classe === 'tempo' && t(i + 3) === 'de');
      }
      if (classes.finalidade) ligarFrase('falta saber(?= quant[oa]s )|falta(?= (?:o|a) (?:numero|quantidade|total|valor|pib|produto interno bruto|populacao) )|pode me passar');
      localizar('(?:ibge|que) estima',(_, i) => anotar(i + 1, 1, 'ligacao'));
      localizar('(?:valores|dados|numeros|estimativas|totais|quantidades|series|tabelas|barras|colunas|registros|efetivos|estoques) anuais'
        + '|(?:populacao|serie|historico|tabela|total|quantidade|numero|estimativa|pib|efetivo|estoque) anual|(?:historico|serie|evolucao|trajetoria)(?: historica)? (?:complet[oa]|inteir[oa]|tod[oa])', (_, i, k) => anotar(i + k - 1, 1, 'evolucao'));
      if (SERIE_COMPLETA.test(lida)) {
        ligarFrase('todos os(?= (?:valores|numeros|dados|totais) # disponiveis )');
        ligarFrase('disponiveis', (i) => uso[i - 1]?.classe === 'evolucao' && t(i - 1) === 'anuais');
      }
      if (!seriePedida && !tempo.pontos.length && / (?:serie|historico|evolucao|trajetoria) /.test(lida)) ligarFrase('(?:mostra|mostre|exiba) (?:inteir[oa]|complet[oa])$');
      ligarFrase('quantidades', (i) => t(i + 1) === 'anuais' && uso[i + 1]?.classe === 'evolucao');
      ligarFrase('dados(?= (?:# )?(?:de|da|do|dos|sobre) (?:(?:a|o) )?(?:populacao|(?:numero de )?(?:habitantes|moradores)|economia|pib|produto interno bruto)(?: |$))');
      localizar('o que (?:aconteceu|houve) com|(?:desde|a partir d[eo]) (?:o )?(?:inicio|comeco) da serie(?: historica)?|todos os anos disponiveis',
        (_, i, k) => anotar(i, k, 'evolucao'));
      if (comparaCidades) ligarFrase('quem(?= (?:tem|tinha|teve|possui|lider(?:a|ava|ou))(?: |$))|lider(?:a|ava|ou)');
      if (lugares.length > 1) ligarFrase('no mesmo ritmo|[dn]?(?:est|ess)[ae]s(?= (?:(?:dois|duas) )?(?:cidades|municipios)(?: |$))');
      else {
        localizar('(?:cidade|municipio)s? (?:[eao] )*mais populos[oa]s?', (_, i, k) => anotar(i, k, 'recorte', 'ranking'));
        ligarFrase('tudo junto');
      }
      // Um lugar que só quem pergunta conhece. "Daqui a cinco anos" é o futuro.
      if (!lugares.length) {
        ligarFrase('(?:comparar|compare|compara) (?:duas cidades|dois municipios)');
        localizar('daqui(?! (?:a|para|pra|uns|umas|em diante|\\d+)(?: |$))|[dn]?(?:aquel|ess|est)[ae] (?:cidade|municipio)|(?:cidade|municipio) onde (?:eu )?(?:nasci|moro|vivo|cresci)',
          (_, i, k) => anotar(i, k, 'sem_municipio'));
      }
      if (!lugares.length) ligarFrase('mas (?:do municipio|da cidade) mesmo|que voces tem');
      if (lugares.length === 1 && /^ sou de # /.test(lida) && / aqui /.test(lida)) {
        ligarFrase('sou de(?= # )', (i) => i === 0 && lugares[0].i === 2);
      }
      if (lugares.length === 1 && lugares[0].explicito && UF_PELO_NOME.has(lugares[0].chave)
          && lugares[0].candidatos.every((m) => m.uf === UF_PELO_NOME.get(lugares[0].chave))) {
        ligarFrase('aquel[ae] que tem o mesmo nome do estado');
      }
      if (umAno) {
        ligarFrase('[dn]?(?:aquele|esse) (?:mesmo )?ano', (i) => !LIGA.has(t(i - 1)) && !/^(?:reais|precos|valores|moeda)$/.test(t(i - 1)));
        ligarFrase('(?:no )?ano da pandemia', (i, k) => tempo.pontos[0].i === i + k);
        // A referência ao evento nunca fornece a data sozinha.
        ligarFrase('antes da pandemia em', (i, k) => tempo.pontos[0].i === i + k && tempo.pontos[0].ano < 2020 && !tempo.aberto);
      }
      if (temPib) {
        localizar('valor por (?:pessoa|habitante|morador) do (?:pib|produto interno bruto)', (_, i, k) => anotar(i, k, 'pib', 'pib_per_capita'));
        if (sobrePib) {
          if (/ producao economica(?: total)? (?:de # )?(?:medida|expressa) pelo (?:pib|produto interno bruto) /.test(lida)) {
            ligarFrase('producao economica|(?:medida|expressa) pelo(?= (?:pib|produto interno bruto)(?: |$))');
          }
          ligarFrase('aparece(?= no pib )|tamanho(?= do (?:pib|produto interno bruto)(?: |$))');
          ligarFrase('(?:gerad|produzid|divulgad|publicad|apurad)[oa]s?', (i) => /^(?:pibs?|bruto|capita|total)$/.test(t(i - 1))
            || (lugares.length === 1 && uso[i - 1]?.classe === 'municipio'));
          ligarFrase('produziram', (i) => trecho(i + 1, 4) === 'em termos de pib');
          // O divisor explica a métrica do próprio município. Com outro lugar, pode ser um quociente diferente.
          if (lugares.length === 1 && !estados.length) localizar('(?:pib|produto interno bruto) de (?:# )+dividido pelo numero de (?:habitantes|moradores|pessoas)', (_, i, k) => {
            if (lugares[0].i + lugares[0].k !== i + k - 5) return;
            anotar(i, lugares[0].i - i, 'pib', 'pib_per_capita');
            anotar(i + k - 5, 5, 'ligacao');
          });
          if (lugares.length > 1 && !tempo.pontos.length && !tempo.n) ligarFrase('ultimos(?= valores (?:publicados|disponiveis) )');
        }
        ligarFrase('em termos de(?= economia )|indicador(?= da economia )');
        if (!sobrePib && !sobreRebanho && !sobreEscolas) {
          localizar('economicamente(?: falando)?', (_, i, k) => anotar(i, k, 'economia'));
          if (classes.economia && lugares.length === 2) ligarFrase('quem (?:esta|estava|ficou|fica) (?:na frente|a frente)');
        }
        localizar('(?:pib|produto interno bruto)(?: municipal)? (?:cabe|caberia|coube) a cada (?:pessoa|habitante|morador)',
          (_, i, k) => anotar(i, k, 'pib', 'pib_per_capita'));
        localizar('(?:pib|produto interno bruto)(?: municipal)? por cabeca|(?:dividindo o pib|pib dividido) (?:pel[oa]s? (?:moradores|habitantes|pessoas)|pela populacao)',
          (_, i, k) => anotar(i, k, 'pib', 'pib_per_capita'));
      }
      if (['liste', 'lista', 'prefiro'].includes(t(0)) && !uso[0]) anotar(0, 1, 'ligacao');
      if (t(0) === 'como' && !uso[0] && palavras.some((p) => ['evolucao', 'crescimento'].includes(CLASSES.get(p.t)?.classe))) {
        anotar(0, 1, 'ligacao');
      }
      if (t(0) === 'quem' && /^(tem|tinha) (mais|menos)$/.test(trecho(1, 2))) anotar(0, 1, 'ligacao');
      // As escolas vêm antes dos outros temas: o que restringe a contagem é marcado antes da rede e da própria palavra "escolas".
      if (sobreEscolas) {
        const marcarComo = (classe, detalhe, expressao, aceita = () => true) => localizar(expressao, (_, i, k) => {
          if (aceita(i, k)) anotar(i, k, classe, detalhe);
        });
        const recorte = (expressao, aceita) => marcarComo('recorteEscola', null, expressao, aceita);
        const ligar = (expressao, aceita) => marcarComo('ligacao', null, expressao, aceita);
        const varios = lugares.length > 1;
        const ALUNOS = '(?:alunos?|alunas?|estudantes?|matriculas?|matriculad[oa]s?)';
        palavras.forEach((p, i) => {
          if (uso[i] || p.t.length < 5 || CLASSES.has(p.t) || PARECE_ESCOLA.test(p.t) || GRAFIAS_DE_ESCOLA.includes(p.t)) return;
          p.t = GRAFIAS_DE_ESCOLA.find((g) => quaseIgual(p.t, g)) || p.t;
        });
        marcarComo('fora', null, 'como (?:eu )?(?:faco|fazer|posso|consigo|se faz|faz)|matricular(?:em|mos)?|inscrever|inscricao|inscricoes|(?:meus?|minhas?) filh[oa]s?');
        ligar('como (?:anda|andava)(?= (?:a quantidade|o numero|o total) de )|chegou(?= a rede municipal )|estavam(?= com (?:alunos|estudantes) matriculados )');
        ligar('(?:(?:fazem|faziam|fizeram) parte da|(?:compoem|compunham|integravam|integram|formavam|formam) a)(?= rede (?:municipal|(?:de ensino )?da prefeitura)(?: |$))'
          + '|considerando(?= (?:so |apenas |somente )?a rede municipal(?: |$))');
        if (varios) ligar('(?:fazem|faziam|fizeram) parte(?= das (?:# )?redes municipais(?: |$))',
          (i, k) => t(i + k + 1) === 'redes' || t(i + k + 1) === 'respectivas');
        if (!lugares.length && / quantas (?:escolas|unidades de ensino) /.test(lida)) ligar('tivemos');
        // O objeto de “compare as séries de escolas” é temporal. “Quais séries têm” pede etapas de ensino.
        if (varios && seriePedida) marcarComo('evolucao', null, 'series(?= de (?:escolas|colegios) )',
          (i) => /^(?:compare|comparar|compara) as$/.test(trecho(i - 2, 2)));
        ligar('letivo(?= (?:de )?#(?: |$))', (i, k) => t(i - 1) === 'ano' && uso[i + k + Number(t(i + k) === 'de')]?.classe === 'tempo');
        // A rede própria é a da prefeitura somente quando ela é o sujeito.
        if (/ quantas (?:escolas|colegios) a prefeitura (?:de # )?(?:tem|tinha|mantem|mantinha) na (?:rede propria|propria rede) /.test(lida)) {
          ligar('propria', (i) => t(i + 1) === 'rede' || t(i - 1) === 'rede');
        }
        // O tamanho da rede só significa contagem quando a unidade está explícita.
        if (/ em (?:numero|quantidade) de (?:escolas|colegios) /.test(lida)) ligar('tamanho(?= da rede municipal )');
        // "Número do Inep" é o código de uma escola.
        recorte('(?:numeros?|codigos?|cod|n|nro) (?:d[oe] |no )?inep');
        // A fonte não diz a rede: "segundo a prefeitura", "pelos dados da secretaria municipal".
        const ORGAO = '(?:prefeitura(?: municipal)?|secretaria(?: municipal)?(?: d[ea] (?:educacao|ensino))?|(?:governo|administracao|rede) municipal(?: de (?:ensino|educacao))?|inep|mec)';
        const DADOS = '(?:dados?|informacao|informacoes|numeros?|levantamentos?|registros?|fontes?|site|portal)(?: oficia(?:l|is))?';
        ligar(`(?:segundo|conforme|de acordo com|com base em|com base n[ao]s?) (?:[ao]s? )?(?:${DADOS} (?:d[aeo] )?)?${ORGAO}`);
        // "Dados da rede municipal" ainda diz a rede.
        ligar('(?:dados?|informacao|informacoes|levantamentos?|fontes?|site|portal)(?: oficia(?:l|is))? (?:d[aeo] |a )?(?:prefeitura(?: municipal)?|secretaria(?: municipal)?(?: d[ea] (?:educacao|ensino))?|inep|mec)');
        ligar(`${ORGAO}(?= (?:d[aeo] )?(?:# )*(?:diz|informa|informou|afirma|afirmou|declara|declarou|divulga|divulgou)(?: |$))`);
        ligar('censo escolar|inep|contagem(?= d[ea]s? )');
        ligar('aparec(?:em|iam)|consta(?:m|vam)', (i) => /^n[oa] (?:levantamento|censo|dado)\b/.test(trecho(i + 1, 2)));
        if (!tempo.n && !tempo.pontos.some((p) => p.ano)) ligar('ultimo (?:levantamento|censo|#)(?: escolar)?(?: disponivel)?', (i, k) => !uso.slice(i, i + k).some((u) => u && u.classe !== 'ligacao'));
        // "Fechou 2024 com quantas escolas" não fala de escolas fechadas.
        ligar('(?:fechou|encerrou|terminou)(?: o ano(?: de)?)?(?= (?:# )+com )', (i, k) => uso[i + k]?.classe === 'tempo');
        // "Dom Viçoso é bem pequena, né?" comenta a cidade, não o porte das escolas.
        ligar('(?:e|era) (?:(?:bem|muito|tao) )?(?:pequen[oa]|grande)', (i, k) => uso[i - 1]?.classe === 'municipio' && /[,.;:!?]/.test(palavras[i + k]?.antes || ''));
        // Ter matrícula é a própria definição da série. Não ter, ou ter um tanto de alunos, é outro pedido.
        recorte('alunas?|matriculadas?');
        if (/ (?:hoje|agora|atualmente|no momento|desde|ha|faz) /.test(lida)) recorte('funciona(?:m|ndo)?|em (?:funcionamento|atividade)');
        recorte(`(?:sem|zero|nenhuma?)(?: (?:ter|nenhuma?|qualquer|uma?|unic[oa]|so)){0,3} ${ALUNOS}`);
        recorte(`nao (?:tem|ha|havia|tinham?|tiveram|possuem|possuiam|registr[a-z]*|receb[a-z]*)(?: [a-z]+)? ${ALUNOS}`);
        const comMatricula = `${ALUNOS}(?: matriculad[oa]s?| registrad[oa]s?| ativas?)?`;
        recorte(`${comMatricula} (?:so|somente|apenas|exclusivamente)(?= (?:em|n[ao]s?|d[aeo]s?|#)(?: |$))`);
        recorte('(?:alunos?|estudantes?)(?: matriculados?)? d[ao] (?:municipio|cidade)');
        // Em "quantas escolas tinham matrícula", o sujeito contado são as escolas. "Quantas matrículas" fica de fora.
        const contagem = 'quant(?:as (?:escolas|colegios|unidades de ensino)|os estabelecimentos de ensino)';
        const antesDaMatricula = new RegExp(`(?:^| )${contagem}(?: municipais| da (?:rede municipal|prefeitura)| do municipio| de dependencia (?:administrativa )?municipal)?$`);
        // Os totais anuais não identificam as mesmas escolas ao longo dos anos.
        const todosOsAnos = / (?:todos os anos|ambos os anos|nos dois anos) /.test(lida) || SERIE_COMPLETA.test(lida);
        const porAno = / (?:ano a ano|(?:a|em|para|pra) cada ano|por ano) /.test(lida);
        if (!todosOsAnos && (!seriePedida || porAno)) {
          ligar('(?:tem|tinham|tiveram|possuem|possuiam|registraram|registravam|ha|havia|houve) (?:(?:(?:pelo|ao) menos (?:uma|1) )?matriculas?|(?:alunos|estudantes)(?: matriculados)?|(?:pelo|ao) menos (?:um|1) (?:aluno|estudante) matriculado)',
            (i) => {
              const lugar = lugares.find((x) => x.i + x.k === i && /^(?:d[aeo]|em|na|no)$/.test(t(x.i - 1)));
              const fim = lugar ? lugar.i - 1 : i;
              if (/^(?:ha|havia|houve)$/.test(t(i)) && !/(?:^| )em quant[ao]s /.test(trecho(Math.max(0, fim - 9), Math.min(fim, 9)))) return false;
              return antesDaMatricula.test(trecho(Math.max(0, fim - 8), Math.min(fim, 8)));
            });
          ligar('(?:havia|houve|ha) matriculas?(?= em quantas (?:escolas|unidades|instituicoes) )');
        }
        ligar('atend(?:em|iam) alunos', (i) => /^quantas (?:escolas|colegios) public[ao]s$/.test(trecho(Math.max(0, i - 3), 3)));
        ligar(`(?:com|tendo|que (?:tem|tinham?|tiveram|possuem|possuiam|registraram|registravam|receberam)) (?:(?:pelo|ao) menos (?:uma?|1) |alguma? )?${comMatricula}`);
        recorte(`(?:mais de|menos de|ate|acima de|abaixo de|pelo menos|ao menos|no minimo|no maximo|entre|com|poucos|muitos)(?: [a-z0-9#]+){0,4} ${ALUNOS}`,
          (i, k) => !uso.slice(i, i + k).some((u) => u?.classe === 'municipio') && !palavras.slice(i + 1, i + k).some((p) => /^(?:escola|quant)/.test(p.t)));
        marcarComo('tema', 'educacao', 'notas?|abandono|evasao|reprovacao|aprovacao|distorcao|merenda|desempenho|rendimento|frequencia|diretor(?:a|es|as)?|funcionari[oa]s?|servidor(?:es)?');
        // "Lista das escolas" pede os nomes, e não quantas são.
        palavras.forEach((p, i) => {
          if (!/^(?:liste|listar|lista|listagem|relacao)$/.test(p.t) || (p.t === 'relacao' && ['em', 'com'].includes(t(i - 1)))) return;
          if (/^(?:(?:em (?:uma )?|numa )tabela )?(?:(?:nominal|completa|atualizada) )?(?:(?:com )?(?:d?[ao]s|de) )?(?:escola|colegio|unidade|estabelecimento|instituicoe)s\b/.test(trecho(i + 1, 7))) anotar(i, 1, 'recorteEscola');
        });
        // "Nos dois anos", sem dizer quais. Com dois anos escritos, são eles.
        if (tempo.pontos.length !== 2) marcarComo('vago', null, `${N} anos?(?! a(?:pos)? ano)`);
        for (const expressao of RECORTE_DE_ESCOLA) recorte(expressao);

        // ---- a rede e a palavra "escolas"
        // "Escolas da secretaria municipal" diz a rede. A secretaria só citada, não.
        const SECRETARIA = 'secretaria municipal(?: d[ea] (?:educacao|ensino))?';
        marcarComo('redeMunicipal', null, `(?:da|pela) ${SECRETARIA}`,
          (i) => /^(?:(?:escola|colegio|unidade|estabelecimento)s?|escolar(?:es)?|ensino|(?:mantid|administrad|gerid)[oa]s?)$/.test(t(i - 1)));
        ligar(SECRETARIA);
        if (varios) marcarComo('redeMunicipal', null, 'redes(?: de ensino)? das prefeituras', (i) =>
          /^(?:as|das|nas)$/.test(t(i - 1)) && / (?:numero|quantidade|total) de (?:escolas|colegios) /.test(lida));
        if (varios) marcarComo('redeMunicipal', null, 'redes municipais', (i) => /^(?:das|nas)$/.test(t(t(i - 1) === 'respectivas' ? i - 2 : i - 1))
          || (t(i - 1) === 'as' && /^compar/.test(t(i - 2)) && / (?:numero|quantidade|total) de escolas /.test(lida)));
        marcarComo('redeMunicipal', null, 'vinculad[oa]s (?:a|ao) (?:administracao|governo) municipal',
          (i) => /^(?:escolas|colegios|unidades|estabelecimentos)$/.test(t(i - 1)));
        marcarComo('redeMunicipal', null, 'rede (?:publica )?municipal(?: publica)?(?: de (?:ensino|educacao))?|dependencia (?:administrativa )?municipal|ensino (?:publico )?municipal'
          + '|(?:pel[oa]|do) (?:governo|poder publico|administracao) municipal|prefeituras?(?: municipa(?:l|is))?|municipa(?:l|is)');
        ligar('(?:estao|estavam)(?= na # )', (i) => uso[i + 2]?.classe === 'redeMunicipal' && t(i + 2) === 'rede');
        if (varios) ligar('pelas(?: respectivas)?(?= #)', (i, k) =>
          /^(?:administrad|mantid|gerid)[oa]s$/.test(t(i - 1)) && t(i + k) === 'prefeituras' && uso[i + k]?.classe === 'redeMunicipal');
        marcarComo('redeMunicipal', null, 'pelo municipio', (i) => /^(?:mantid|administrad|gerid)[oa]s?$/.test(t(i - 1)));
        const pedeQuantidade = palavras.some((p) => /^(?:quant|qnt|qtd|qts|qtas|numero|total|evolu|histor|serie)|^(?:n|nro|num)$/.test(p.t));
        localizar('escolas?|colegios?|(?:unidades?|estabelecimentos?|instituic(?:ao|oes)) (?:escolar(?:es)?|educaciona(?:l|is)|de (?:ensino|educacao))', (_, i, k) => {
          // "A escola municipal Santos Dumont" é uma escola, e o nome dela pode ser o de um município.
          // "Quantas escola municipal" só esqueceu o plural.
          const contada = /(?:^| )(?:quant\w*|qnt\w*|qtd\w*|qts|qtas|qtos|numero|total|n|nro|num)(?: de)?$/.test(trecho(Math.max(0, i - 2), Math.min(2, i)));
          const determinada = /^(?:a|o|[dn][ao]|pel[ao]|numa?|uma?|(?:d|n)?ess[ae]|(?:d|n)?est[ae]|cada|por)$/.test(t(i - 1));
          let j = i + k;
          while (/^(?:municipal|public[oa])$/.test(t(j))) j += 1;
          const comNome = uso[j]?.classe === 'municipio' && !palavras[j].antes;
          const comparada = comparaCidades && /^(?:mais|menos)$/.test(t(i - 1)) && !comNome && !determinada
            && /^(?:tem|tinha|teve|possui|possuia)$/.test(t(i - 2));
          const umaSo = !t(i).endsWith('s') && !comparada && (!pedeQuantidade || (!contada && (determinada || comNome)));
          anotar(i, k, umaSo ? 'recorteEscola' : 'escolas');
        });
        // A matrícula escolar identifica os estabelecimentos de ensino.
        marcarComo('escolas', null, 'estabelecimentos', (i) => trecho(i + 1, 5) === 'da rede municipal com matricula');
        // "Estabelecimentos municipais de ensino", com a rede no meio.
        localizar('(?:unidades|estabelecimentos|instituicoes) # de (?:ensino|educacao)', (_, i) => {
          if (uso[i + 1].classe !== 'redeMunicipal') return;
          anotar(i, 1, 'escolas');
          anotar(i + 2, 2, 'ligacao');
        });
        // A prefeitura e "municipal" só dizem a rede quando se ligam às escolas: "escolas da prefeitura", "são municipais",
        // "a prefeitura mantém". Em "pesquisa da prefeitura" e "informar à prefeitura", ela é a fonte ou o destino.
        const pausa = (i) => /[,;:.?!]/.test(palavras[i]?.antes || '');
        const lugarOuTempo = (i) => ['municipio', 'estado', 'tempo'].includes(uso[i]?.classe);
        const ENTRE = /^(?:public[oa]s?|existentes?|ativ[oa]s?|matriculas?|matriculad[oa]s?|alunos?|com|que|em|n[ao]s?|d[aeo]s?|sao|era|eram|foram|ser|tem|tinham?|teve|ha|havia|existem?|existiam?|cidade|municipio|interior|ainda|so|apenas|somente|delas|deles)$/;
        const administra = /^(?:administr(?:a|am|ava|avam|ou|aram)|ger(?:e|em|ia|iam|iu|iram))$/;
        const POSSE = /^(?:tem|tinham?|teve|tiveram|ter|possu[a-z]+|mant[a-z]+|contam?|contava|dispoe|dispunha|reun[a-z]+|passou|passaram|ganh[a-z]+|perd[a-z]+|vai|vao|tera|terao)$/;
        const chegaEmEscolas = (de, cruzaPausa = false) => {
          for (let j = de; j >= 0 && (cruzaPausa || !pausa(j + 1)); j -= 1) {
            if (uso[j]?.classe === 'escolas' || /^(?:[ao]s|quant[oa]s|qnt[oa]?s|qt[oa]s|qts)$/.test(t(j))) return true;
            if (!lugarOuTempo(j) && !ENTRE.test(t(j))) return false;
          }
          return false;
        };
        // "A prefeitura de Santos tem quantas escolas", "quantas escolas a prefeitura de Santos mantém".
        // Quem "registra" escolas pode ser só a fonte.
        const sujeito = (i, k) => {
          if (/^(?:d[aeo]s?|pel[ao]s?|n[ao]s?|com|para|pra|por)$/.test(t(i - 1))) return false;
          for (let j = i - 1; j >= 0 && uso[j]?.classe !== 'escolas' && !/^(?:censo|escolar|inep|mec)$/.test(t(j)); j -= 1) {
            if (/^(?:segundo|conforme)$/.test(t(j))) return false;
            if (pausa(j)) break;
          }
          if (t(i - 1) === 'a' && (POSSE.test(t(i - 2)) || /^pertenc/.test(t(i - 2))) && chegaEmEscolas(i - 3)) return true;
          let j = i + k;
          for (; j < palavras.length; j += 1) {
            if (/^é$/i.test(palavras[j].escrita) && t(j + 1) === 'responsavel') break;
            const depoisDePreposicao = /^(?:d[aeo]s?|em|n[ao])$/.test(t(j - 1));
            // "Informa a prefeitura, Santos tem": o sujeito de "tem" é a cidade.
            if (uso[j]?.classe === 'municipio' ? depoisDePreposicao || t(j - 1) === 'e' || uso[j - 1]?.classe === 'municipio' : lugarOuTempo(j)) continue;
            if (/^(?:d[aeo]s?|em|n[ao]|e|ja|so|ainda)$/.test(t(j)) || (!lugares.length && t(j) === 'daqui')
                || (/^(?:cidade|municipio)$/.test(t(j)) && depoisDePreposicao) || (t(j) === 'a' && t(j - 1) === 'e')) continue;
            break;
          }
          const responsabilidade = /^(?:e|era|foi) responsavel por$/.test(trecho(j, 3)) ? 3
            : /^(?:responde|respondia|respondeu) por$/.test(trecho(j, 2)) ? 2 : 0;
          if (responsabilidade && /^quant[oa]s$/.test(t(j + responsabilidade)) && uso[j + responsabilidade + 1]?.classe === 'escolas') {
            anotar(j, responsabilidade, 'ligacao');
            return true;
          }
          if (i >= 4 && /^(?:por|com) quantas (?:escolas|colegios) a$/.test(trecho(i - 4, 4))
              && (t(i - 4) === 'por' ? /^(?:responde|respondia|respondeu)$/ : /^(?:conta|contava|contou)$/).test(t(j))) {
            anotar(j, 1, 'ligacao');
            return true;
          }
          if (administra.test(t(j))) {
            // A prefeitura precisa ser o sujeito e as escolas, o objeto.
            if (!chegaEmEscolas(/^(?:as?|que)$/.test(t(i - 1)) ? i - 2 : i - 1, true)
                && !(/^quant[oa]s$/.test(t(j + 1)) && uso[j + 2]?.classe === 'escolas')) return false;
            anotar(j, 1, 'ligacao');
            return true;
          }
          if (!POSSE.test(t(j))) return false;
          if (!lugares.length && trecho(i - 2, 2) === 'a nossa' && chegaEmEscolas(i - 3)) return true;
          if (varios && t(i - 1) === 'cada' && uso[i - 2]?.classe === 'escolas' && !pausa(i - 1)) return true;
          if (chegaEmEscolas(/^(?:as?|que)$/.test(t(i - 1)) ? i - 2 : i - 1, true)) return true;
          for (j += 1; j < palavras.length; j += 1) {
            if (uso[j]?.classe === 'escolas') return true;
            if (!lugarOuTempo(j) && !POSSE.test(t(j)) && !/^(?:quant[oa]s|qnt[oa]?s|qt[oa]s|qts|mais|menos|a|o|as|os|ou|com|de|em|no|na|total|numero|quantidade)$/.test(t(j))) return false;
          }
          return false;
        };
        const dizARede = ({ i, k }) => {
          const termo = trecho(i, k);
          if (/\b(?:redes?|dependencia|ensino|secretaria|municipio|vinculad[oa]s)\b/.test(termo)) return true;
          const prefeitura = termo.startsWith('prefeitura');
          if (prefeitura && sujeito(i, k)) return true;
          if (prefeitura && varios && trecho(i - 2, 2) === 'de cada' && uso[i - 3]?.classe === 'escolas') return true;
          // "Do governo municipal" já traz a preposição.
          const p = /^(?:pel[oa]|do) /.test(termo) ? i : i - (t(i - 1) === 'respectivas' ? 2 : 1);
          if (/^pel[ao]s?$/.test(t(p))) {
            let j = p - 1;
            while (j > 0 && (lugarOuTempo(j) || t(j) === 'anualmente')) j -= 1;
            return /^(?:mantid|administrad|gerid)[oa]s?$/.test(t(j));
          }
          const comPreposicao = /^d[aeo]s?$/.test(t(p));
          if (prefeitura && !comPreposicao) return uso[p]?.classe === 'escolas' && !pausa(i);
          const j = comPreposicao ? p - 1 : p;
          if (t(j) === 'rede' || (j >= 2 && trecho(j - 2, 3) === 'rede de ensino')) return true;
          if (/^(?:gestao|administracao|responsabilidade)$/.test(t(j))) return t(j - 1) === 'sob' || t(j - 2) === 'sob';
          return !(comPreposicao && pausa(p)) && chegaEmEscolas(j);
        };
        if (classes.redeMunicipal) {
          classes.redeMunicipal = classes.redeMunicipal.filter(dizARede);
          if (!classes.redeMunicipal.length) delete classes.redeMunicipal;
        }
        // "Tem 2019 escolas", "já teve cerca de 2020 escolas": o número é a quantidade, e não o ano. "Em 2020 escolas" é o ano.
        const APROXIMA = '(?:(?:cerca|perto|mais|menos|acima|abaixo|alem|por volta|em torno) de|mais ou menos|pelo menos|ao menos|no (?:minimo|maximo)|quase|uns|umas|exatamente|aproximadamente)';
        const VERBO = '(?:tem|tinham?|teve|tiveram|ter|tera|terao|possu[a-z]+|eram|sao|foram|com|havia|houve|ha|exist[a-z]+|mantem|mantinham?|manteve|mantiveram|registr[a-z]+|reun[a-z]+)';
        const antesDeEscolas = new RegExp(`(?:^| )(?:${APROXIMA}|${VERBO}(?: (?:ja|ate|so|apenas|somente))*|so|apenas|somente|d?[ao]s|(?:total|numero|quantidade) de)$`);
        const semEscolas = new RegExp(`(?:^| )(?:${APROXIMA}${pedeQuantidade ? '' : '|sao|eram'})$`);
        palavras.forEach((p, i) => {
          if (!/^\d{4}$/.test(p.t)) return;
          const contexto = trecho(Math.max(0, i - 4), Math.min(4, i));
          const contaEscolas = uso[i + 1]?.classe === 'escolas' && !palavras[i + 1].antes;
          if ((contaEscolas ? antesDeEscolas : semEscolas).test(contexto)) anotar(i, 1, 'recorteEscola');
        });
        // Por extenso: "tem duas escolas", "duas são municipais", "as escolas são duas".
        const afirmada = new RegExp(`(?:^| )(?:${APROXIMA}|sao|eram?|e|foram|so|apenas|somente)$`);
        palavras.forEach((p, i) => {
          if (uso[i] || !Object.hasOwn(NUMEROS, p.t)) return;
          const seguinte = palavras[i + 1];
          const pausada = !seguinte || Boolean(seguinte.antes);
          const conta = !pausada && (uso[i + 1]?.classe === 'escolas' || /^(?:sao|eram|foram|municipais)$/.test(seguinte.t));
          const encerra = (pausada || /^(?:em|n[ao])$/.test(seguinte.t)) && afirmada.test(trecho(Math.max(0, i - 4), Math.min(4, i)));
          const invertida = seguinte?.t === 'as' && uso[i + 2]?.classe === 'escolas' && /(?:^| )(?:sao|eram|foram)(?: (?:apenas|so|somente))?$/.test(trecho(Math.max(0, i - 2), Math.min(i, 2)));
          if (conta || encerra || invertida) anotar(i, 1, 'recorteEscola');
        });

        // ---- comparações
        const procuraQual = palavras.some((p) => /^(?:qual|quais|quem)$/.test(p.t));
        localizar('mais|menos', (_, i, k) => {
          const depoisDoVerbo = /^(?:tem|tinham?|teve|tiveram|possu[a-z]+|mantem|mantinha|havia|ha)$/.test(t(i - 1)) && uso[i + 1]?.classe !== 'municipio' && !['de', 'ou'].includes(t(i + 1));
          if (uso[i + 1]?.classe !== 'escolas' && !depoisDoVerbo) return;
          // "Qual cidade tem mais que Santos" procura entre todas. Com dois municípios, é comparação.
          anotar(i, k, procuraQual && !varios ? 'recorteEscola' : 'ligacao');
        });
        if (varios) {
          ligar('(?:maior|menor) (?:numero|quantidade|total)|supera(?:va|m|vam)?|superou|ultrapassa(?:va)?|ultrapassou');
          // O painel compara os municípios. Não soma um com o outro.
          recorte('ao todo|no total|junt[oa]s|em conjunto|total geral');
        } else {
          if (!classes.redeMunicipal) recorte('total geral');
          ligar('ao todo|no total|total geral');
        }

        // ---- série e formas de pedir
        marcarComo('evolucao', null, '(?:desde|do|a partir do) (?:o )?(?:inicio|comeco)(?! d[eo] )(?: da serie(?: historica)?)?|o que (?:aconteceu|houve) com|anualmente');
        marcarComo('crescimento', null, '(?:passou|passaram) a ter|ganharam|perderam|reduziu|reduziram|reducao');
        // Com o ano escrito, é ele que diz se há dado. "Vai ter" sozinho pede previsão.
        if (tempo.pontos.some((p) => p.ano)) ligar('(?:vai|vao) (?:ter|haver)|tera|terao|havera');
        marcarComo('sem_municipio', null, 'daqui(?! a )');
        ligar('(?:rede|redes)(?: publica)?(?: de ensino| escolar)?|public[oa]s?|(?:de|da) educacao basica|tod[oa]s? [ao]s?(?= )|em cada uma?');
        ligar('mantid[oa]s?|mantem|mantinham?|manteve|mantiveram|administrad[oa]s?|gerid[oa]s?|pertenc(?:e|em|ia|iam)|formad[oa]|compost[oa]|registr(?:a|ava|ou|avam|aram)');
        ligar('funciona(?:m|va|vam|ndo)?|em (?:funcionamento|atividade)|localizad[oa]s?|fica(?:m|va|vam)?|conta(?:va)? com|contabiliza(?:va)?|reun(?:e|ia)|dispoe de|dispunha de');
        ligar('como(?= (?:evolu|vari|mud|cresc|ca|fic|est|foi|era|and)[a-z]*(?: |$))');
        ligar('ne|resposta|passar|solicito|existentes?|por ai|contagem oficial|(?:(?:estao|estavam) )?sob (?:a )?(?:gestao|responsabilidade|administracao)');
        ligar('mesmo', (i) => /^municipa/.test(t(i - 1)));
        ligar('(?:se (?:eu )?contar|contando)(?= (?:so|somente|apenas) )|se (?:compoe|compunha)(?= a # )');
        if (!lugares.length) ligar('nossa(?= # )', (i) => uso[i + 1]?.classe === 'redeMunicipal');
        ligar('unidades|estabelecimentos', (i) => i >= 2 && trecho(i - 2, 2) === 'numero de'
          && (t(i - 3) === 'em' || (varios && t(i) === 'unidades')) && classes.escolas?.some((x) => x.i < i));
        if (/ com quantas (?:escolas|colegios) a rede municipal /.test(lida)) ligar('contou|contava|conta');
      }
      // O nome do município já foi consumido: "Gado Bravo" não pede uma espécie.
      const duasEspecies = () => new Set((classes.ppm || []).map((x) => x.detalhe)).size > 1;
      if (temPpm) {
        if (sobreRebanho) {
          if (!lugares.length && / onde (?:eu )?(?:moro|vivo) /.test(lida)) {
            // A referência ao rebanho local não identifica o município. Não a use para responder por outra cidade.
            localizar('onde (?:eu )?(?:moro|vivo)', (_, i, k) => anotar(i, k, 'sem_municipio'));
            ligarFrase('(?:o pessoal|a gente) cria(?= (?:bovinos|ovinos) )');
            ligarFrase('tamanho d(?:ess|est)e(?= rebanho )');
          }
          if (lugares.length > 1 && !/ (?:rebanhos|planteis|especies) /.test(lida)) {
            localizar('cada uma?(?= #|$)', (_, i, k) => {
              if (!t(i + k) || dataEm(i, k)) anotar(i, k, 'comparacao');
            });
          }
          if (lugares.length <= 1 && !seriePedida) ligarFrase('ao todo');
          ligarFrase('em materia de(?= (?:criacao de |rebanho |efetivo |plantel )?(?:bovinos?|ovinos?)(?: |$))');
          if (lugares.length === 1 && !seriePedida && / quant[oa]s? (?:bovinos?|ovinos?) /.test(lida)) ligarFrase('somando tudo$');
          if (umAno && !tempo.aberto) {
            ligarFrase('chegou ao', (i, k) => uso[i - 1]?.classe === 'municipio' && tempo.pontos[0].i === i + k
              && /^(?:fim|final)$/.test(t(i + k)) && / com quant[oa]s (?:bovinos|ovinos|cabecas) /.test(lida));
            ligarFrase('fechou|terminou|encerrou', (i) => uso[i - 1]?.classe === 'municipio'
              && tempo.pontos[0].i === i + 1 && / com quantas cabecas /.test(lida));
            localizar('(?:se eu )?voltar a(?= # )', (_, i, k) => { if (tempo.pontos[0].i === i + k) marcar(i, k, 'tempo'); });
            ligarFrase('encontro(?= quant[oa]s )', (i) => i > 0 && uso[i - 1]?.classe === 'tempo');
          }
          ligarFrase('(?:era|e|foi) formado(?= o (?:rebanho|plantel|efetivo) )', (i) => /^(?:animais|cabecas)$/.test(t(i - 1)));
          ligarFrase('(?:foram|eram|sao) (?:contabilizados|contados)', (i) => /^(?:bovinos|ovinos)$/.test(t(i - 1))
            && t(i - 2) === 'quantos');
          ligarFrase('(?:o )?levantamento de(?= #)', (i, k) => dataEm(i, k)
            && t(i + k) === '31' && tempo.pontos.some((p) => p.encerra && p.i === i + k));
          ligarFrase('na data de(?: referencia de)?(?= #)', (i, k) => t(i + k) === '31' && dataEm(i, k));
          ligarFrase('(?:consta(?:m|va|vam)? )?no (?:fechamento|encerramento) de(?= #)', (i, k) =>
            t(i + k) === '31' && tempo.pontos.some((p) => p.encerra && p.i === i + k));
          ligarFrase('no balanco de(?= #)', (i) => t(i + 3) === 'fim' && uso[i + 3]?.classe === 'tempo');
          if (!tempo.pontos.length && !tempo.n) ligarFrase('ultima(?= contagem de )');
          localizar('levantamentos anuais|anual', (_, i, k) => {
            if (k === 2 || /^(?:efetivo|rebanho|plantel) (?:bovino|ovino)$/.test(trecho(i - 2, 2))) anotar(i, k, 'evolucao');
          });
          if (lugares.length > 1) localizar('uma barra (?:pra|para) cada uma?(?= com )', (_, i, k) => {
            anotar(i, 2, 'grafico', 'barras');
            anotar(i + 2, k - 2, 'comparacao');
          });
          ligarFrase('foram(?= quant[oa]s (?:bovinos|ovinos|cabecas)(?: |$))');
          ligarFrase('(?:ficou|estava|esta) em(?= quantas cabecas(?: |$))|(?:esta|estava|ficou)(?= (?:o |a )?(?:efetivo|rebanho|plantel) )', (i, k) =>
            k === 2 || (i >= 2 && trecho(i - 2, 2) === 'quantas cabecas'));
          ligarFrase('(?:estavam|estao) em(?= #)', (i, k) => uso[i + k]?.classe === 'municipio' && /^(?:bovinos|ovinos|cabecas)$/.test(t(i - 1)));
          ligarFrase('(?:consta|constam|constava|constavam) (?:n[oa]|d[ao]) (?:levantamento|pesquisa) de(?= #)', (i, k) =>
            ['tempo', 'municipio'].includes(uso[i + k]?.classe));
          ligarFrase('registr(?:a|ava|ou|am|avam|aram)', (i) => uso[i - 1]?.classe === 'municipio'
            && / (?:quantos (?:bovinos|ovinos)|quantas cabecas) (?:o |a )?# registr/.test(lida));
          ligarFrase('registros', (i) => t(i + 1) === 'anuais' && uso[i + 1]?.classe === 'evolucao');
          ligarFrase('ultimo(?= total(?: |$))', () => !tempo.pontos.length && !tempo.n);
          ligarFrase('saiu (?:algum )?dado de(?= quant[oa]s )');
          ligarFrase('(?:consta|constam) (?:no|do) levantamento de(?= #)', (i, k) => uso[i + k]?.classe === 'tempo');
          localizar('uma (?:para|pra) cada ano', (_, i, k) => {
            if (/^(?:barras|colunas)$/.test(t(i - 1))) {
              anotar(i, k - 2, 'grafico', 'barras');
              anotar(i + k - 2, 2, 'evolucao');
            }
          });
          localizar('(?:em|a) cada (?:fim|final|fechamento) de ano', (_, i, k) => {
            marcar(i, 2, 'tempo');
            anotar(i + 2, k - 2, 'evolucao');
          });
          // Dezembro inteiro é uma consulta mensal. Só o último dia coincide com a data do efetivo.
          ligarFrase('dezembro de', (i) => uso[i + 2]?.classe === 'tempo' && /^\d{4}$/.test(t(i + 2))
            && trecho(i + 3, 5) === 'no ultimo dia do ano');
          ligarFrase('(?:tem|tinha|ha|havia) registro de(?= quant[oa]s )|a gente (?:esta|ta) falando');
        }
        if (sobreRebanho) localizar('(?:(?:dia )?31 (?:de dezembro|12)|(?:ao|no) (?:fim|final)) de cada ano', (_, i, k) => {
          marcar(i, k - 3, 'tempo');
          anotar(i + k - 3, 3, 'evolucao');
        });
        localizar('pesquisa da pecuaria municipal', (_, i, k) => anotar(i, k, 'rebanho'));
        localizar('pecuaria (bovina|ovina) em cabecas', ([tipo], i, k) => {
          if (!palavras.slice(i + 1, i + k).some((p) => p.antes)) anotar(i, k, 'ppm', tipo === 'bovina' ? 'bovinos' : 'ovinos');
        });
        localizar('especie (bovina|ovina)', ([especie], i, k) => {
          if (!palavras[i + 1].antes) anotar(i, k, 'ppm', especie === 'bovina' ? 'bovinos' : 'ovinos');
        });
        localizar('(?:populacao (?:de |do |da )?)?(bovin[oa]|ovin[oa])s?', ([especie], i, k) => {
          // "População bovina" é um efetivo. "População, bovinos" pede duas métricas.
          const j = i + k - 1;
          const separado = palavras.slice(i + 1, j + 1).some((p) => p.antes);
          // Em "população de bovinas" o feminino pode restringir o efetivo a fêmeas.
          const adjetivo = (k === 2 && !separado && t(j) === especie)
            || (k === 1 && !palavras[j].antes && t(j - 1) === (t(j) === especie ? 'cabeca' : 'cabecas'));
          if (especie.endsWith('a') && !adjetivo) anotar(j, 1, 'recorte', 'parte');
          else anotar(separado ? j : i, separado ? 1 : k, 'ppm', especie.startsWith('b') ? 'bovinos' : 'ovinos');
        });
        localizar('(?:por (?:cada )?|cada )(?:cabeca|animal|rebanho|plantel|efetivo)s?', (_, i, k) => anotar(i, k, 'unidadePpm'));
        // Em "tem um rebanho de quantas cabeças", a unidade pedida ainda é a cabeça.
        if (lugares.length === 1 && !duasEspecies()) {
          localizar('um rebanho(?= de quantas cabecas | # de que tamanho(?: |$))', (_, i) => {
            if (lugares[0].i >= i || !/^(?:tem|tinha|teve|com)$/.test(t(i - 1)) || (uso[i + 2] && uso[i + 2].classe !== 'ppm')) return;
            anotar(i, 1, 'ligacao');
            anotar(i + 1, 1, 'rebanho');
            if (uso[i + 2]) anotar(i + 3, 3, 'ligacao');
          });
        }
        // A unidade publicada é a cabeça. Não há contagem de rebanhos.
        localizar(`(?:num|${N})(?: so| unico)? (?:rebanhos?|plantel|planteis)`, (_, i, k) => anotar(i, k, 'unidadePpm'));
        localizar('planteis|(?:no|do|em|de) (?:mesmo|unico|outro|determinado) (?:plantel|rebanho)', (_, i, k) => anotar(i, k, 'unidadePpm'));
        localizar('rebanhos', (_, i) => {
          const emCabecas = /^(?:efetivos?|cabecas?) (?:de|dos|nos)$/.test(trecho(Math.max(0, i - 2), 2));
          // "Rebanhos bovinos de Santos e Campinas" compara os efetivos, e "rebanhos bovino e ovino" cita as duas espécies.
          // "Quantos rebanhos" e "liste os rebanhos" contam grupos. "Listar em tabela" é o formato.
          const pedeGrupos = palavras.some((p, j) => uso[j]?.classe !== 'municipio'
            && !(p.t === 'num' && /^(?:(?:so|mesmo|unico) )?grafico\b/.test(trecho(j + 1, 2)))
            && !(p.t.startsWith('list') && /^(?:em (?:uma )?|numa )tabela\b/.test(trecho(j + 1, 3)))
            && !(t(j - 1) === 'em' && /^numero de (?:animais|cabecas)$/.test(trecho(j, 3)))
            && !(p.t === 'por' && t(j + 1) === 'ano')
            && /^(quant\w*|qtd\w*|qts|qtos|qtas|qnto|qnts|quais|qual|n|num|numeros?|nro|list\w*|relacao|total|contagem|cada|por|existem|existiam|havia|ha)$/.test(p.t));
          const efetivos = !pedeGrupos && (!classes.ppm || lugares.length > 1 || duasEspecies());
          if (!emCabecas && !efetivos) anotar(i, 1, 'unidadePpm');
        });
        localizar('efetivo pecuario|rebanhos?|plantel|gados?|cabecas?|efetivos?|ppm', (_, i, k) => anotar(i, k, 'rebanho'));
        localizar('abates?|abatid[oa]s?|producao|produzid[oa]s?|carne|leite|arrobas?|caprinos?|bufalos?|bubalinos?|suinos?|equinos?|aves?|galinhas?|porcos?',
          (_, i, k) => anotar(i, k, 'foraPpm'));
        palavras.forEach((p, i) => {
          if (!uso[i] && PARTE_DO_REBANHO.test(p.t)) anotar(i, 1, 'recorte', 'parte');
        });
        if (classes.ppm || classes.rebanho) {
          if (duasEspecies()) {
            ligarFrase('separad[oa]s', (i) => /^(?:colunas|linhas)$/.test(t(i - 1)) && t(i - 2) === 'em');
            localizar('separad[oa]s por especie', (_, i, k) => anotar(i, k, 'comparacao'));
            if (/ uma linha (?:para|pra) (?:os )?(?:bovinos|ovinos) /.test(lida)) {
              ligarFrase('outra (?:para|pra)(?: os)?(?= #)', (i, k) => t(i - 1) === 'e' && uso[i + k]?.classe === 'ppm');
            }
          }
          // Não confunda um nome de propriedade com o município homônimo.
          for (const x of lugares) {
            if (!x.explicito && /^(?:uma?|numa?)$/.test(t(x.i - 1))) anotar(x.i - 1, 1, 'recorte', 'parte');
          }
          for (const x of classes.rebanho || []) {
            if (/^(?:plantel|rebanho|gado)$/.test(t(x.i)) && /^(?:n|nro|num|numero|a|x|um|dois)$/.test(t(x.i + 1))) {
              if (t(x.i + 1) !== 'a' || !['partir', 'cada'].includes(t(x.i + 2))) anotar(x.i + 1, 1, 'recorte', 'parte');
            }
          }
          // "Em comparação com o de X" liga dois municípios. "Para uma comparação" pode indicar uma amostra.
          if (lugares.length === 2) {
            const [a, b] = lugares;
            ligarFrase('em comparacao com(?: (?:[oa]s? )?de)?', (i, k) => i === a.i + a.k && i + k === b.i);
            ligarFrase('em relacao a', (i, k) => i === a.i + a.k && i + k === b.i && / como (?:esta|estava|ficou|fica|era) # em relacao a # /.test(lida));
          }
          // "Em cada um" retoma os anos, não divide o rebanho.
          if (tempo.n && lugares.length === 1) {
            localizar('em cada um$', (_, i, k) => {
              if (i > tempo.indiceDuracao && uso[i - 1]?.classe === 'ppm') marcar(i, k, 'tempo');
            });
          }
          // Possessivos e demonstrativos podem restringir o pedido a um único plantel.
          localizar('dele|dela|deles|delas|deste|desta|desse|dessa|esses?|essas?|estes?|estas?', (_, i, k) => {
            // "Está estimado" é o verbo.
            if (!/^(?:municipio|cidade|ano|periodo|dado|estimad[oa])s?$/.test(t(i + k))) anotar(i, k, 'recorte', 'parte');
          });
          localizar('(?:de|da|do|para|pra|pro|em|na|no|com) (?:a |o )?(?:pesquisas?|estudos?|trabalho|comparacao|consulta)', (_, i, k) => anotar(i, k, 'recorte', 'parte'));
          localizar('(?:em )?relacao (?:a|ao|aos|as|com|entre)', (_, i, k) => anotar(i, k, 'recorte', 'conta'));
          localizar('por (?:municipio|cidade) e ano|por ano e (?:municipio|cidade)', (_, i, k) => {
            anotar(i, k, tempo.pontos.length === 1 && !tempo.n && !tempo.aberto ? 'ligacao' : 'evolucao');
          });
          localizar('(?:de|com|sem) pelo', (_, i, k) => anotar(i, k, 'recorte', 'parte'));
          localizar('a (?:mais|menos)', (_, i, k) => anotar(i, k, 'recorte', 'conta'));
          // "Total de bovinos em Santos e Campinas" é o efetivo de cada uma. O painel não calcula um total conjunto.
          if (lugares.length > 1
            && /\b(?:no total|ao todo|total geral|dois|duas|ambos|ambas|juntos|juntas|em conjunto|(?:tres|quatro) (?:cidades|municipios))\b/.test(livre())) {
            localizar('total', (_, i) => anotar(i, 1, 'recorte', 'conta'));
          }
          ligarFrase('criacao de(?= #)', (i, k) => uso[i + k]?.classe === 'ppm');
          if (/ em cabecas /.test(lida)) ligarFrase('que tamanho', (i, k) => /^(?:tem|tinha|teve) a criacao de$/.test(trecho(i + k, 4)));
          ligarFrase('formavam|formam|compunham|compoem|integram|integravam|(?:fazem|faziam|fizeram) parte',
            (i, k) => /^(?:animais|cabecas|que)$/.test(t(i - 1)) && /^(?:do|o) (?:rebanho|plantel)$/.test(trecho(i + k, 2)));
          // "Tamanho do rebanho" pede o efetivo. "Tamanho dos bovinos" não.
          ligarFrase('(?:de )?que tamanho', (i, k) => /^(?:era|e|foi) o (?:rebanho|plantel|efetivo)$/.test(trecho(i + k, 3))
            || (/^(?:tem|tinha|teve)$/.test(t(i - 1)) && / (?:o|um) (?:rebanho|plantel|efetivo) /.test(lida)));
          localizar('tamanho', (_, i) => {
            const j = i + (trecho(i + 1, 2) === 'em cabecas' ? 3 : 1);
            if (/^(do rebanho|dos rebanhos|do plantel|do efetivo|dos efetivos|da populacao)$/.test(trecho(j, 2)) && ['ppm', 'rebanho'].includes(uso[j + 1]?.classe)) {
              anotar(i, 1, 'ligacao');
            }
          });
          // "Cria uma tabela" é pedido. "De cria" e "com cria" restringem o rebanho.
          localizar('crias?', (_, i) => {
            const verbo = t(i) === 'cria' && (i === 0 || ['favor', 'me'].includes(t(i - 1)))
              && /^(?:um |uma |o |a )?(?:grafico|tabela|painel|mapa|lista)\b/.test(trecho(i + 1, 2));
            if (!verbo) anotar(i, 1, 'recorte', 'parte');
          });
          // As datas relativas já foram consumidas. "Até um ano" e "de um a dois anos" indicam idade.
          localizar(`fazendas?|propriedades?|estabelecimentos?|racas?|idades?|${N}(?: so| unico)? anos?`, (_, i, k) => anotar(i, k, 'recorte', 'parte'));
          localizar('valor|valores|precos?|peso|quilos?|kg|custo|rendimento|la', (_, i, k) => {
            if (!/^lá$/i.test(palavras[i].escrita)) anotar(i, k, 'foraPpm'); // "Lá em 2013" não é a lã.
          });
          localizar('municipal|animais|existentes?|estoques?|dados|inclusive|qtde?|quantitativo|cab|contagem de', (_, i, k) => anotar(i, k, 'ligacao'));
          localizar('anualmente|serie anual', (_, i, k) => anotar(i, k, 'evolucao'));
          if (!lugares.length) localizar('por aqui', (_, i, k) => anotar(i, k, 'sem_municipio'));
          if (lugares.length <= 1 && (classes.ppm || classes.rebanho).length === 1) {
            localizar('contava|formavam|compunham|(?:como )?(?:fechou|terminou|encerrou)|somava', (_, i, k) => anotar(i, k, 'ligacao'));
          }
        }
      }
      // Só o catálogo com as séries do PIB ganha este vocabulário. "Por habitante" junto de PIB
      // é parte da métrica, não um segundo pedido sobre população.
      if (temPib) {
        const porPessoa = 'per capita|por (?:habitante|pessoa|morador)';
        localizar(`(?:pibs?|p i b|produto interno bruto)(?: municipa(?:l|is))?(?: (${porPessoa}))?`,
          ([por], i, k) => anotar(i, k, 'pib', por ? 'pib_per_capita' : 'pib'));
        localizar('(?:dados da )?economias?|(?:dados|situacao|numeros|(?:algum )?indicador|indicadores) economic[oa]s?', (_, i, k) => anotar(i, k, 'economia'));
        if (classes.pib || classes.economia) {
          localizar(`${comparaCidades ? '' : 'mais alto|mais baixo|'}mais rico|mais rica`, (_, i, k) => anotar(i, k, 'recorte', 'ranking'));
          localizar('melhorou|piorou|(?:vem |vinha )?(?:melhorando|piorando)', (_, i, k) => anotar(i, k, 'crescimento'));
        }
        if (classes.pib) {
          // Escolher o maior ou o menor PIB não é suportado, nem só entre as cidades escritas.
          localizar('quem|mais (?:alt|baix|fort|frac|elevad)[oa]|lider(?:a|ava|ou)|supera(?:va|m|vam)?|superou|ultrapass(?:a|ava|ou)|(?:mais|menos)(?= #)', (_, i, k) => {
            if (t(i - 1) !== 'ou') anotar(i, k, 'recorte', 'ranking');
          });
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
            // Em "tanto o PIB ... quanto o valor por pessoa", o segundo valor é outro pedido.
            const correlacao = entre.some((p) => /^(?:quanto|como)$/.test(p.t)) && palavras.some((p) => p.t === 'tanto');
            const outroValor = t(i - 1) === 'valor' && (entre.some((p) => /[,;?!+&]/.test(p.antes))
              || palavras.slice(0, primeira).some((p) => p.t === 'valor'));
            const separado = correlacao || outroValor || entre.some((p) => LIGA.has(p.t) || p.t === 'ao') || palavras.some((p) => p.t === 'total');
            if (classes.pib.length === 1 && !separado) classes.pib[0].detalhe = 'pib_per_capita';
            anotar(i, k, 'pib', 'pib_per_capita');
          });
          localizar('total', (_, i, k) => {
            const doRebanho = [i - 1, i + 1, i + 2].some((j) => ['ppm', 'rebanho'].includes(uso[j]?.classe));
            if (!doRebanho && !/^(populacao|habitantes|moradores)$/.test(t(i - 1))) anotar(i, k, 'pib', 'pib');
          });
          // Em "reais atualizados", o adjetivo especifica a moeda, não a data da série.
          localizar('reais|precos|valores|moeda', (_, i, k) => {
            if (t(i + 1) === 'deste' || palavras.slice(i + 1).some((p) => /^(?:atuais|atual|atualizad[oa]s?|constantes?)$/.test(p.t))) anotar(i, k, 'recorte', 'inflacao');
          });
          // Em "reais de 2020", o ano indica a base da correção monetária.
          localizar('(?:reais|valores|precos|moeda) (?:do ano(?: de)?|de|dos?|das?|deste|desse|daquele)', (_, i, k) => {
            if (uso[i + k]?.classe === 'tempo') anotar(i, k, 'recorte', 'inflacao');
          });
          // "Em valor de hoje" corrige o PIB. "Qual o valor atual" e "2015 com o valor atual" só dizem o ano.
          localizar('valor', (_, i, k) => {
            let j = i + 1;
            while (/^(?:ja|de|do)$/.test(t(j))) j += 1;
            if (uso[j]?.classe !== 'tempo') return;
            const outroAno = tempo.pontos.length > 1 && tempo.pontos.some((p) => p.i === j && p.ano === null)
              && !LIGA.has(t(/^[ao]$/.test(t(i - 1)) ? i - 2 : i - 1)) && !palavras.some((p) => /^compar/.test(p.t));
            if (/^(?:em|a|ao|no|pelo)$/.test(t(i - 1)) || outroAno) anotar(i, k, 'recorte', 'inflacao');
          });
          // "PIB de 2015 atualizado".
          palavras.forEach((p, i) => {
            if (/^atualizad[oa]s?$/.test(p.t) && /^\d{4}$/.test(t(t(i - 1) === 'ja' ? i - 2 : i - 1))) anotar(i, 1, 'recorte', 'inflacao');
          });
          localizar('precos correntes|valores correntes|nominal|em reais', (_, i, k) => anotar(i, k, 'ligacao'));
          localizar('inflacao|deflacionad[oa]s?|corrigid[oa]s?|precos constantes|valores constantes|real', (_, i, k) => anotar(i, k, 'recorte', 'inflacao'));
          localizar('setor|setores|setorial|atividade economica|atividades economicas|industria|agricultura|agropecuaria|servicos|comercio|valor adicionado',
            (_, i, k) => anotar(i, k, 'recorte', 'setor'));
          ligarFrase('quantos reais|quanto (?:vale|valia|valeu)|produziu|registrou|registrad[oa]|(?:ficou|ficava) em quanto|(?:chegou|chegava) a quanto');
          if (lugares.length === 1) {
            ligarFrase('fechou|terminou|encerrou');
            if (new Set(classes.pib.map((x) => x.detalhe)).size > 1) ligarFrase('como(?= (?:o valor )?#)', () => palavras.some((p) => p.t === 'tanto'));
          }
        }
      }
      if (classes.ppm || classes.rebanho) {
        localizar('por (?:habitante|pessoa|morador)|per capita', (_, i, k) => anotar(i, k, 'recorte', 'conta'));
      }
      if (classes.pib || classes.economia || classes.ppm || classes.rebanho) {
        // Formas de pedir um valor. Não trate "último" como um ano quando ele qualifica a métrica.
        localizar('(?:em quanto|quanto|como) fechou', (_, i, k) => anotar(i, k, 'ligacao'));
        if (classes.ppm || classes.rebanho) {
          localizar('foram (?:registrad[oa]s|contad[oa]s|contabilizad[oa]s)', (_, i, k) => {
            if (palavras.some((p) => /^quant[oa]s$/.test(p.t))) anotar(i, k, 'ligacao');
          });
          ligarFrase('apurado|registrado', (i) => palavras.slice(0, i).some((p) => /^(?:efetivo|total|numero)$/.test(p.t))
            && (t(i) !== 'registrado' || !/^(?:gado|bovino|ovino|rebanho|plantel)$/.test(t(i - 1))
              || (t(i - 2) === 'efetivo' && uso[i - 1]?.classe === 'ppm')));
          ligarFrase('anual', (i) => t(i - 1) === 'levantamento');
          ligarFrase('contabilizad[oa]s?|registrou(?= quant[oa]s )');
          ligarFrase('consta(?:m|va|vam)?(?: no)?', (i) => trecho(i + 1, 2) === 'no levantamento' && uso[i + 2]?.classe === 'ligacao');
          if (lugares.length === 1 && umAno && !tempo.aberto) ligarFrase('somou(?= quant[oa]s )');
          if (comparaCidades) ligarFrase('reun(?:ia|e)(?= (?:o |a )?(?:maior|menor|mais|menos) )');
        }
        if (!tempo.pontos.length && !tempo.n && !sobreEscolas) ligarFrase('(?:ultimo levantamento|ultima pesquisa)(?: disponivel)?');
        // Com duas cidades ou vários anos, "somou" pode pedir um total que o painel não calcula.
        if (lugares.length < 2 && tempo.pontos.length < 2 && !tempo.n && !tempo.aberto) {
          ligarFrase('quanto somou');
          if (lugares.length && classes.ppm?.length === 1 && !classes.pib && !classes.escolas) {
            ligarFrase('quanto soma', (i, k) => /^o (?:rebanho|efetivo|plantel)$/.test(trecho(i + k, 2))
              && !palavras.some((p) => EVOLUCAO.includes(p.t) || CRESCIMENTO.includes(p.t)) && !/ anos? /.test(lida));
          }
        }
        if (comparaCidades) {
          ligarFrase('maior|menor|quem|onde|mais (?:alt[oa]|baix[oa]|forte|fraca)|fechou|terminou|encerrou');
        }
        if (comparaCidades || duasEspecies()) {
          ligarFrase('mais|menos', (i) => ['pib', 'ppm', 'rebanho'].includes(uso[i + 1]?.classe));
        }
        localizar('ultimo', (_, i) => {
          if (['pib', 'ppm', 'rebanho'].includes(uso[i + 1]?.classe) && !tempo.pontos.length) {
            anotar(i, 1, 'ligacao');
            localizar('disponivel|divulgado|publicado', (_, j) => {
              if (j > i) anotar(j, 1, 'ligacao');
            });
          }
        });
        palavras.forEach((p, i) => {
          if (!uso[i] && Object.hasOwn(UFS, p.t.toUpperCase())) anotar(i, 1, 'recorte', 'territorio');
        });
      }
      const variasMetricas = new Set([...(classes.pib || []), ...(classes.ppm || [])].map((x) => x.detalhe)).size
        + Number(Boolean(classes.escolas)) + Number(palavras.some((p, i) => !uso[i] && CLASSES.get(p.t)?.classe === 'populacao'));
      if (variasMetricas > 1) {
        if (lugares.length < 2) ligarFrase('junt[oa]s|junt[oa] com');
        ligarFrase('junt(?:a|e|ar)|listar em colunas separadas|em paralelo');
        localizar('uma com|outra com|ambos de(?= #)', (_, i, k) => anotar(i, k, 'comparacao'));
        if (duasEspecies()) localizar('uma? de cada especie|cada especie (?:com seu total|numa (?:linha|coluna))|(?:uma|outra) (?:pro|pra|para)(?= (?:de )?(?:#|numero|total) )', (_, i, k) => anotar(i, k, 'comparacao'));
      }
      // Um tema educacional genérico ainda não identifica uma métrica.
      if (temEscolas && !sobreEscolas && !sobrePib && !sobreRebanho
          && (!variasMetricas || / e (?:d?[ae] )?(?:educacao|rede municipal) /.test(lida))) {
        localizar('educacao(?: municipal)?|rede municipal(?: de ensino)?', (_, i, k) => anotar(i, k, 'educacao'));
        if (classes.educacao) ligarFrase('como (?:anda|andam|andava|andavam)');
      }
      // "Dólares" está a uma letra de Colares (PA). Os nomes exatos de municípios já foram lidos.
      localizar(MOEDA_ESTRANGEIRA, (_, i, k) => { if (!comecaPorCidade(i)) anotar(i, k, 'recorte', 'moeda'); });
      // "A cada dois anos" pula anos, e "em dois anos" não diz quais. Com as duas datas escritas, são elas.
      localizar(`(?:((?:a |por )?cada|de ${N} em)|em) ${N} anos(?! (?:consecutivos|seguidos)(?: |$))`, ([passo], i, k) => {
        if (passo || tempo.pontos.length !== 2) anotar(i, k, 'recorte', 'passo');
      });
      for (const x of expressoes) {
        for (let i = 0; i + x.partes.length <= palavras.length; i += 1) {
          if (x.partes.every((p, j) => !uso[i + j] && t(i + j) === p)) anotar(i, x.partes.length, x.classe, x.detalhe);
        }
      }
      palavras.forEach((p, i) => {
        const c = !uso[i] && CLASSES.get(p.t);
        if (c && !(PEDIDO.has(p.t) && uso[i - 1] && uso[i - 1].classe === 'populacao')) anotar(i, 1, c.classe, c.detalhe);
      });
      // "Os dados de Santos" não diz a métrica, e a tela pergunta qual.
      if (!['populacao', 'pib', 'economia', 'ppm', 'rebanho', 'escolas', 'recorteEscola'].some((x) => classes[x])) {
        localizar('dados', (_, i, k) => anotar(i, k, 'ligacao'));
      }

      // ---- grafia: o que sobrou pode ser uma palavra ou um município com uma letra errada
      const sobrou = () => palavras.map((_, i) => i).filter((i) => !uso[i]);
      for (const i of sobrou()) {
        // Uma palavra desconhecida pode restringir o rebanho. Não a substitua por um município de grafia próxima.
        if (uso[i] || classes.ppm || classes.rebanho) continue;
        // Nas escolas também, a não ser onde caberia o nome de um município.
        if (classes.escolas && lugares.length && !/^(?:de|do|da|em|e|x|ou|vs|com|a)$/.test(t(i - 1)) && !palavras[i].antes) continue;
        let achado = null;
        // A janela mais comprida primeiro, com a palavra que sobrou e as vizinhas que não são tempo nem "população".
        for (let k = Math.min(maisLongo, palavras.length); k > 0 && !achado; k -= 1) {
          for (let de = Math.max(0, i - k + 1); de <= i && de + k <= palavras.length && !achado; de += 1) {
            const usos = uso.slice(de, de + k);
            if (usos.some((u) => u && ['tempo', 'populacao', 'pib', 'economia', 'escolas', 'redeMunicipal', 'recorteEscola'].includes(u.classe))) continue;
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
        // "Escolas de madeira" não cita um município de nome parecido. Nas escolas, só vale o nome exato.
        if (classes.escolas || classes.recorteEscola) continue;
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
      return { palavras, uso, t, lugares, estados, tempo, classes, sobrou: sobrou(), escrito, lida: lerFrase() };
    };

    // ------------------------------------------------ decisão

    const periodo = (l, primeiro, ultimo) => {
      const { aberto, n } = l.tempo;
      // "Hoje" é a última publicação de cada série; "este ano" é o ano da pergunta.
      const pontos = l.tempo.pontos.map((p) => ({ ...p, ano: p.ano ?? ultimo }));
      if (l.tempo.extremo && pontos[0].ano !== (l.tempo.extremo === 'inicio' ? primeiro : ultimo)) return { de: primeiro, ate: ultimo, conflito: true };
      const evolucao = Boolean(l.classes.evolucao);
      const crescimento = Boolean(l.classes.crescimento);
      const anos = pontos.map((p) => p.ano);
      if (n) {
        const ate = (pontos.find((p) => p.fim) || { ano: ultimo }).ano;
        const de = ate - n + 1;
        // "Em 2023, nos últimos três anos": o ano solto só é o começo quando a frase diz, com "desde" ou "de 2023 a 2025".
        const comeca = (p) => /(?:^| )(?:desde|a partir)(?: (?:de|do|o|ano))*$/.test(l.palavras.slice(Math.max(0, p.i - 5), p.i).map((x) => x.t).join(' '))
          || pontos.some((q) => q.i > p.i && q.ano === ate && !(l.tempo.indiceDuracao > p.i && l.tempo.indiceDuracao < q.i)
            && l.palavras.slice(p.i + 1, q.i).every((x, k) => l.uso[p.i + 1 + k]?.classe === 'tempo' || /^(?:a|ao|ate|e|o|de|do|em|ano)$/.test(x.t)));
        // "Últimos 5 anos até 2020 até 2021": um ano que não é ponta do intervalo pede outro período.
        if (pontos.some((p) => {
          if (p.fim) return p.ano !== ate;
          if (p.inicio) return p.ano !== de;
          return p.ano !== ate && !(p.ano === de && comeca(p));
        })) return { de: primeiro, ate: ultimo, conflito: true };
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
      moeda: 'O PIB e o PIB per capita estão em reais, a preços correntes. A consulta não converte valores para outra moeda.',
      parte: 'O efetivo é o total da espécie no município. A consulta não separa grupos de animais nem fazendas.',
      setor: 'A consulta mostra o PIB do município, sem divisão por setor de atividade.',
      ranking: 'A consulta não faz ranking nem procura o maior ou o menor. Ela compara os municípios que você disser, até 10 de uma vez.',
      territorio: 'A consulta é por município. Estado, região e o Brasil inteiro ainda não estão nela.',
      dentro: 'O menor recorte da consulta é o município: não há dado por bairro nem por distrito.',
      perfil: 'A estimativa é do total de moradores. Ela não separa por sexo, idade, cor nem área urbana e rural.',
      conta: 'A consulta mostra os números como o IBGE publica, sem soma, média, densidade nem porcentagem.',
      futuro: 'A consulta mostra apenas dados que o IBGE já publicou, sem previsões.',
      passo: 'A consulta mostra todos os anos de um intervalo, sem pular nenhum. Escreva o primeiro e o último ano, como "de 2020 a 2022".',
      mes: 'A estimativa de população é uma por ano: não há dado por mês nem por dia.',
      censo: 'O Censo 2022 está na página de cada município. Para a população, a busca mostra as estimativas anuais.',
      grafico: 'Os gráficos da consulta são linha e barras, sempre com a tabela.',
    };

    // "Por ha", "/ha", "em um ha": o hectare, e não o verbo.
    const hectare = (l, i) => l.t(i) === 'ha' && !['municipio', 'tempo'].includes(l.uso[i]?.classe)
      && (/[/⁄∕]/.test(l.palavras[i].antes) || ['por', 'cada', 'em', 'de', 'num', 'numa', 'x'].includes(l.t(i - 1)) || Object.hasOwn(NUMEROS, l.t(i - 1)));

    // "Mais do que em 2015", "compare com 2015", "em relação a hoje": um lado da comparação é só um ano, e o outro falta.
    const comparaComUmAno = (l) => {
      const { palavras, uso, t, tempo } = l;
      if (tempo.pontos.length + (tempo.n ? 1 : 0) !== 1) return false;
      const compara = palavras.some((p) => /^compar/.test(p.t));
      return palavras.some((p, i) => {
        if (uso[i]?.classe === 'municipio') return false;
        if (p.t === 'que') {
          if (!palavras.slice(0, i).some((x) => /^(?:mais|menos|maior|menor)$/.test(x.t))) return false;
        } else if (/^(?:relacao|comparacao|comparad[oa]s?)$/.test(p.t)) {
          // "Santos e Guarujá comparadas em 2015" já tem os dois lados.
          if (l.lugares.length > 1 && !/^(?:a|ao|aos|com)$/.test(t(i + 1))) return false;
        } else if (!/^(?:contra|x|vs|versus)$/.test(p.t) && !(p.t === 'com' && compara)) return false;
        let j = i + 1;
        while (uso[j]?.classe !== 'tempo' && /^(?:a|ao|aos|o|os|as|com|em|no|na|nos|de|do|da|tinham?|teve|tiveram|havia|existiam|era|eram|foi)$/.test(t(j))) j += 1;
        return uso[j]?.classe === 'tempo';
      });
    };
    const COMPARAR_COM = 'Comparar com o quê? Escreva os dois anos, como "de 2020 a 2024", ou os dois municípios.';

    // "Tem 2020 habitantes", "é de 2020", "cerca de 2020": o número é a quantidade, e não o ano. Os rebanhos têm a própria leitura.
    const anoComoQuantidade = (l) => {
      // Em "há em X 2020 habitantes", o lugar separa o verbo da quantidade.
      const numeroAntesDaUnidade = / (?:na faixa de \d{4} a|entre \d{4} e|#|ha|havia|houve|existem|existiam|tem|tinham?|teve|mantem|mantinham?|manteve|mantiveram|possuia?) \d{4} (?:escolas|colegios|habitantes|moradores|pessoas|residentes) /;
      if (numeroAntesDaUnidade.test(l.lida)) return true;
      const aberta = l.classes.evolucao || l.classes.crescimento || l.palavras.some((p) => /^(?:quant|qnt|qts$|qt[oa]s$|qual$|quais$|como$)/.test(p.t));
      return l.palavras.some((p, i) => {
        if (!/^\d{4}$/.test(p.t)) return false;
        const antes = ` ${l.palavras.slice(Math.max(0, i - 4), i).map((x) => (x.t === 'e' && /é/i.test(x.escrita) ? 'eh' : x.t)).join(' ')}`;
        if (!aberta && / (?:ficou|estava|estavam|esta|estao) em$/.test(antes)) return true;
        if (/ (?:(?:cerca|perto|torno|volta|mais|menos|acima|abaixo) de|exatamente|aproximadamente|quase|uns|umas|pelo menos|mais ou menos)$/.test(antes)) return true;
        if (/^(?:habitantes?|hab|morador(?:es|as?)?|pessoas?|residentes?|reais)$/.test(l.t(i + 1)) && !l.palavras[i + 1].antes && !/ ano de$/.test(antes)
          && / (?:tem|tinham?|teve|tiveram|ter|eh|era|eram|sao|foi|foram|possuia?|ha|havia|houve|com|de|so|apenas|somente)(?: (?:ja|ate|so|apenas|somente|entre))*$/.test(antes)) return true;
        return !aberta && / (?:eh|era|eram|sao|foi|foram|tem|tinha|teve|possuia?)(?: (?:de|ate|so|apenas|somente|entre))*$/.test(antes);
      });
    };

    // O que a frase pede e o painel não mostra, em qualquer tema. Devolve null quando não há nada disso.
    const conferirFrase = (l, limpo) => {
      const { classes: c, lida, tempo, lugares } = l;
      const R = PEDIDO_DE_ESCOLA;
      const recorte = (tipo) => recusa('recorte_nao_suportado', TEXTO_DO_RECORTE[tipo]);
      const varios = lugares.length > 1;
      // Em “de dois em dois anos até 2025”, a leitura do período já consumiu “dois anos até 2025”.
      if (SALTO_ENTRE_ANOS.test(lida)) return recorte('passo');
      if (c.populacao && FAIXA_ETARIA.test(lida)) return recorte('perfil');
      // A data de divulgação ou do documento não marca uma ponta da série.
      const dataDoDocumento = c.finalidade?.some(({ i, k }) => /^(?:de|sobre|em)$/.test(l.t(i + k))
        && l.uso[i + k + 1]?.classe === 'tempo');
      // A fonte pode ficar entre o particípio e a data. “Para 2019” identifica a referência,
      // ao passo que “pelo IBGE em 2019” identifica quando o número saiu.
      const dataDePublicacao = l.palavras.some(({ t }, i) => {
        if (!/^(?:divulgad|publicad)[oa]s?$/.test(t) || l.uso[i]?.classe === 'municipio') return false;
        // Considere também datas relativas e janelas, já reconhecidas na leitura do período.
        const datas = tempo.pontos.map((p) => p.i);
        if (tempo.n) datas.push(tempo.indiceDuracao);
        const posteriores = datas.filter((j) => j > i);
        if (!posteriores.length) {
          // “Em 2021, qual valor foi divulgado?” não identifica o ano de referência.
          // Preserve “último dado publicado” e os períodos com início explícito.
          return tempo.pontos.some((p) => p.ano != null && !p.inicio && !p.fim
            && !/^(?:de|para|desde)$/.test(l.t(p.i - 1)));
        }
        // Uma data antes do particípio também pode ser a de divulgação.
        if (datas.length > 1) return true;
        const [primeira] = posteriores;
        const trecho = l.palavras.slice(i + 1, primeira + 1).map((p) => p.t).join(' ');
        return !/(?:^| )(?:referentes? a|relativ[oa]s? a|para|desde) (?:o ano de )?\d{4}$/.test(trecho)
          && !/(?:^| )para .+ desde(?: |$)/.test(trecho);
      });
      if (dataDoDocumento || dataDePublicacao) {
        return duvida('periodo_vago', 'De que ano são os dados? Informe só o período de referência, sem a data do documento ou da divulgação.');
      }
      // Ao lado de outro município, "em duas barras" também pode indicar o formato.
      if (varios && lugares.some(({ i, k, uf, explicito }) => !uf && !explicito && k === 2
          && Object.hasOwn(NUMEROS, l.t(i)) && l.t(i + 1) === 'barras'
          && /^(?:em|com)$/.test(l.t(i - 1)) && !/^(?:e|ou)$/.test(l.t(i - 2))
          && !lugares.some((outro) => outro.i === i + 2 || (outro.i === i + 3 && /^(?:e|ou)$/.test(l.t(i + 2)))))) {
        return duvida('grafico', 'Você quis indicar um município ou um gráfico de barras? Se for o município, acrescente a UF.');
      }
      if (tempo.pontos.length > 1 && / (?:so|apenas|somente) (?:em|no ano de) \d{4} /.test(lida)) {
        return duvida('periodo_vago', 'Quer ver um intervalo ou apenas um ano?');
      }
      if (tempo.pontos.length > 1 && / (?:ultima atualizacao|ultimo ano com dados|ultima contagem|ultimo total) /.test(lida)) {
        return duvida('periodo_vago', 'Quer a última atualização ou o ano indicado?');
      }
      if ((tempo.n || tempo.pontos.length) && (tempo.serieInteira || SERIE_COMPLETA.test(lida))) {
        return duvida('periodo_vago', 'Quer consultar toda a série ou apenas um período?');
      }
      // Uma das pontas ficou em branco. Não transforme o ano que sobrou em um pedido pontual.
      if (/ \d{4} (?:a|ao|e|ou|para) $/.test(lida) || (tempo.pontos.length < 2 && / entre (?:o ano de )?\d{4} /.test(lida))) {
        return duvida('periodo_vago', 'Qual período? Escreva o primeiro e o último ano.');
      }
      // Uma extremidade da série também pode ser a alternativa a um ano escrito.
      if (tempo.pontos.length && / (?:ou (?:do|no|desde o|ate o) (?:inicio|comeco|fim|final) da serie|(?:inicio|comeco|fim|final) da serie(?: historica)? ou (?:ate |desde |em |de )?\d{4}) /.test(lida)) {
        return duvida('periodo_vago', 'Qual período? Escreva um só ano ou intervalo.');
      }
      // "Quanto cresceu" pede a série. Uma variação quantificada em habitantes, cabeças ou reais pede a diferença.
      const variacao = c.crescimento || / (?:variou|variaram|mudou|mudaram|variacao|mudanca) /.test(lida);
      if (variacao && / qual (?:foi |eh |era )?(?:o |a )?(?:aumento|queda|diminuicao|reducao|variacao|crescimento) /.test(lida)) return recorte('conta');
      if (variacao && / (?:em quanto|quant[oa]s|qt[oa]s|qts|qnts|qnt[oa]s|em (?:habitantes|pessoas|moradores|reais|escolas|cabecas|bovinos|ovinos)) /.test(lida)) {
        return recorte('conta');
      }
      // Só o confronto direto entre duas cidades cabe no painel. Listas maiores podem ser comparadas sem classificação.
      if ((lugares.length > 2 || R.classificaGrupo.test(lida)) && R.classifica.test(lida)) return recorte('ranking');
      // “Mais bovinos” e “maior que” comparam as contagens. “O maior rebanho” pede a classificação.
      if ((c.ppm || c.rebanho) && / (?:maior|menor)(?! (?:do )?que ) /.test(lida)) return recorte('ranking');
      if (OPERADOR.test(limpo) || R.contaPedida.test(lida)) return recorte('conta');
      if (varios && R.somaDasCidades.test(lida)) return recorte('conta');
      if (l.palavras.some((p, i) => hectare(l, i) && !/á/i.test(p.escrita))) return recorte('conta');
      if (R.porLocalidade.test(lida)) return recorte('dentro');
      if (R.hipotese.test(lida)) return recorte('futuro');
      if (R.listaAberta.test(lida) || R.semSujeito.test(lida) || (!varios && R.superlativo.test(lida))) return recorte('ranking');
      const semAposto = tempo.extremo === 'inicio' ? lida.replace(/ no primeiro ano da serie(?: historica)?(?= \d{4} )/, '') : lida;
      if (!tempo.serieInteira && (R.pontaDaSerie.test(semAposto) || R.primeiroAno.test(semAposto))) return duvida('periodo_vago', 'Qual período? Escreva o ano ou o intervalo, como "em 2020" ou "de 2020 a 2021".');
      // "Mais do que o ano passado" cita um ano, e "já tinha em 2015" também. "Em que ano teve mais" procura um.
      const semDatas = lida.replace(/ (?:n?o )?ano (?:passado|retrasado|anterior|atual|corrente|(?:de )?\d{4})(?= )/g, ' data');
      if (R.extremo.test(tempo.pontos.length ? semDatas.replace(/ ja(?= )/g, '') : semDatas)) {
        return recusa('recorte_nao_suportado', 'A consulta não procura o ano do maior nem do menor número. Peça a evolução para ver todos os anos.');
      }
      if (!c.ppm && !c.rebanho && anoComoQuantidade(l)) {
        return recusa('recorte_nao_suportado', 'A consulta não confere uma quantidade. Para indicar o ano, escreva, por exemplo, "em 2020".');
      }
      // "Santos tem mais habitantes?" também não diz com o que se compara.
      const semPar = lugares.length === 1 && tempo.pontos.length < 2 && !tempo.n && !tempo.aberto && !c.evolucao && !c.crescimento && !l.sobrou.length
        && l.palavras.some((p, i) => /^(?:mais|menos)$/.test(p.t) && l.uso[i]?.classe === 'populacao');
      return semPar || comparaComUmAno(l) ? duvida('periodo_vago', COMPARAR_COM) : null;
    };

    // Leia os divisores mesmo quando o dicionário consumiu "ha" como "há" ou "Granja" como município.
    const divisaoDoRebanho = (l) => l.palavras.some((p, i) => {
      if (['municipio', 'tempo', 'sem_municipio', 'comparacao', 'grafico'].includes(l.uso[i]?.classe)) return false;
      if (p.t === 'cada' && !/^(ano|cidade|municipio)$/.test(l.t(i + 1))) return true;
      if (p.t === 'sobre' && /^(o|a|total|rebanho|efetivo|populacao)$/.test(l.t(i + 1))
          && l.uso.slice(0, i).some((x) => x?.classe === 'ppm')) return true;
      if (p.t === 'por') {
        let j = i + 1;
        if (/^lá$/i.test(l.palavras[j]?.escrita) || (/^pôr$/i.test(p.escrita) && /^(?:numa|em)$/.test(l.t(j)))) return false;
        if (/^(?:favor|gentileza)$/.test(l.t(j))) return false;
        for (;;) {
          if (!/^(?:ano|municipio|cidade)s?$/.test(l.t(j))) return true;
          if (l.t(j + 1) !== 'e') return false;
          j += 2;
          if (l.t(j) === 'por') j++;
        }
      }
      if (p.t === 'ha') return hectare(l, i) || /[([]/.test(p.antes) || /^\d+$/.test(l.t(i - 1));
      return /[/⁄∕]/.test(p.antes) && /^(?:cabecas?|animais|animal|rebanhos?|efetivos?)$/.test(p.t);
    });

    // Entre dois municípios de uma lista só cabem estas palavras: "Santos, a cidade de Natal".
    const SO_LUGAR = /^(?:(?:a|o|em|no|na|de|do|da|cidade|municipio|prefeitura)(?: |$))*$/;
    // `meio` vai do fim de um município ao começo do outro. "Em Recife, quantas escolas ficam em Boa Viagem" não compara os dois.
    const comparaEscolas = (meio) => {
      const entre = meio.slice(0, -1).map((p) => p.t).join(' ');
      if (meio.some((p) => /[,;/&:+-]/.test(p.antes)) && SO_LUGAR.test(entre)) return true;
      if (/\b(?:mais|menos|maior|menor)\b.* que\b/.test(entre) || /\b(?:supera|superou|ultrapassa|ultrapassou|comparad[oa]\b|relacao\b)/.test(entre)) return true;
      // "Santos com Natal" liga os dois. "Escolas com matrícula em Natal", não.
      const com = /(?:^| )com(?= |$) ?(.*)$/.exec(entre);
      if (com && SO_LUGAR.test(com[1])) return true;
      const conector = /(?:^| )(?:e|ou|x|vs|versus|contra)(?= |$)(.*)$/.exec(entre);
      return Boolean(conector) && (/ quant/.test(conector[1]) || !/ (?:fica|localizad|funciona|situad)/.test(conector[1]));
    };

    const SO_A_REDE = 'Sobre escolas, a consulta só tem quantas da rede municipal tiveram matrícula no ano, pelo Censo Escolar.';
    // O painel responderia só uma parte destes pedidos, ou outra coisa. Devolve null quando a frase pede a própria contagem.
    const conferirPedidoDeEscolas = (l, limpo) => {
      const { palavras, uso, t, lugares, estados, classes: c } = l;
      const R = PEDIDO_DE_ESCOLA;
      const rede = c.redeMunicipal || [];
      const conjuncao = (i) => t(i) === 'e' && !/é/i.test(palavras[i].escrita);
      const ler = (de, ate) => ` ${palavras.slice(de, ate).map((p, n) => {
        const i = de + n;
        if (uso[i]?.classe === 'municipio') return lugares.some((x) => x.i === i) ? '#' : '';
        if (uso[i]?.classe === 'estado') return estados.some((x) => x.i === i) ? '@' : '';
        // “Compare as públicas às municipais” e “municipais/públicas” separam redes. A barra em cidade/UF não.
        if (/^às?$/i.test(p.escrita) && !/^pertenc/.test(t(i - 1))) return 'versus';
        if (p.antes.includes('/') && /^(?:public[oa]s?|municipa(?:l|is)|redes?|escolas?|d[ao]s?)$/.test(p.t)) return `ou ${p.t}`;
        return p.t === 'e' && !conjuncao(i) ? 'eh' : p.t;
      }).filter(Boolean).join(' ')} `;
      const texto = ler(0, palavras.length);
      const recorte = (mensagem) => recusa('recorte_nao_suportado', mensagem);

      if (R.pontaDaSerie.test(texto)) {
        const anos = publicada(ESCOLAS).anos.coletados;
        return duvida('periodo_vago', `Qual período? A série das escolas vai de ${anos[0]} a ${anos[anos.length - 1]}. Escreva o ano ou o intervalo, como "em ${anos[0]}".`);
      }
      const escolar = l.tempo.serieInteira ? texto.replace(' do primeiro dado ', ' do dado ') : texto;
      // Contar escolas presentes em mais de um ano exigiria identificar cada escola.
      // “Série completa de escolas municipais com matrícula” pede contagens anuais.
      // “Com matrícula em todos os anos” impõe uma condição sobre as mesmas escolas.
      const matricula = / (?:matriculas?|alunos?|estudantes?|matriculados?) /;
      const qualificacao = texto.search(matricula);
      // Repetir uma condição depois da primeira data exige saber quais escolas
      // aparecem nos dois censos. Uma condição só, seguida do intervalo, pede a série.
      const vinculo = / (?:sao|eram|foram|estao|estavam|pertencem|pertenciam|(?:fazem|faziam|fizeram) parte|compoem|compunham|integram|integravam|formam|formavam|existem|existiam|funcionam|funcionavam|tem matriculas?|mantem|mantinham?|manteve|mantiveram|administr(?:a|am|ava|avam|ou|aram)|ger(?:e|em|ia|iam|iu|iram)|(?:mantid|administrad|gerid|vinculad)[oa]s?|sob (?:a )?(?:gestao|responsabilidade|administracao)) /;
      if (l.tempo.pontos.length > 1) {
        const datas = l.tempo.pontos.map(({ i }) => i);
        const primeira = Math.min(...datas);
        const condicao = / (?:matriculas?|matriculad[oa]s?|alunos?|estudantes?|municipa(?:l|is)|prefeitura|exist(?:ia|iam|e|em)|funciona(?:m|va|vam)?) /;
        const identidade = / (?:as mesmas|mesmas escolas|(?:sao|eram|foram|seriam) (?:tambem )?(?:as|aquelas) (?:de|do|da|que|em)) /.test(texto);
        const mudouCondicao = condicao.test(ler(primeira + 1, palavras.length))
          && (condicao.test(ler(0, primeira)) || / escolas? (?:d[aeo] |em )?# de $/.test(ler(0, primeira)));
        const hojeEAntes = vinculo.test(ler(0, primeira)) && vinculo.test(ler(primeira + 1, palavras.length));
        if (identidade || mudouCondicao || hojeEAntes) {
          return recorte(`${SO_A_REDE} Os dados anuais não identificam as mesmas escolas em anos diferentes.`);
        }
      }
      const serieSeparada = palavras.some((p, i) => /[,;:.]/.test(p.antes) && /^(?:matriculas?|matriculados?)$/.test(t(i - 1))
        && / com (?:(?:pelo|ao) menos (?:uma?|1) )?(?:matriculas?|(?:alunos?|estudantes?) matriculados?) $/.test(ler(Math.max(0, i - 6), i))
        && SERIE_COMPLETA.test(ler(i, i + 3)));
      const matriculaNaSerie = SERIE_COMPLETA.test(texto)
        && (qualificacao < 0 || SERIE_COMPLETA.test(texto.slice(qualificacao))) && !serieSeparada;
      // O local pode vir entre o verbo de atividade e a duração.
      // "A cada ano desde" delimita a série. "Têm alunos há dois anos" exige continuidade.
      const verbo = texto.search(vinculo);
      // “Há em Recife” indica existência. “Há três anos” indica duração.
      const duracao = / (?:desde |(?:ha|faz|por) (?:(?:mais de |menos de )?\S+ (?:anos?|meses|dias?)|todo o (?:periodo|intervalo)) )/;
      const semSerie = (i) => texto.slice(i).replace(/ (?:a cada ano|ano a ano|por ano) desde /g, ' ');
      if ((verbo >= 0 && duracao.test(semSerie(verbo))) || (qualificacao >= 0 && duracao.test(semSerie(qualificacao)))) {
        return recorte(`${SO_A_REDE} A consulta não acompanha o tempo de atividade de cada escola.`);
      }
      if (qualificacao >= 0
        && (/ tanto (?:em|no) .+ quanto (?:em|no) /.test(texto)
          || / (?:em todos os anos|em ambos os anos|nos dois anos|em cada um dos (?:[a-z0-9]+ )?anos|(?:durante |por )?todo o (?:periodo|intervalo)) /.test(texto.slice(qualificacao))
          || ((/ (?:todos os anos|ambos os anos|nos dois anos) /.test(texto) || matriculaNaSerie)
            && !/ (?:ano a ano|em cada ano) /.test(texto)))) {
        return recorte(`${SO_A_REDE} Os totais de cada ano não indicam quantas escolas tiveram matrícula em todos eles.`);
      }
      if (R.anoEscolar.test(escolar) || /\d\.?\s*[ºª°]\s*anos?(?![\p{L}])/iu.test(limpo)) return recorte(`${SO_A_REDE} Não separa as escolas por ano escolar.`);
      if (R.extremo.test(texto) || (R.maiorOuMenor.test(texto) && !R.entreAsCidades.test(texto))) {
        return recorte(`${SO_A_REDE} Não procura o maior número, o menor nem o ano em que ele ocorreu. Peça a evolução para ver todos os anos.`);
      }
      if (R.ranking.test(texto) && !R.aMaisQue.test(texto)) return recorte(TEXTO_DO_RECORTE.ranking);
      if (R.superlativo.test(texto) && (lugares.length < 2 || !R.entreAsCidades.test(texto))) return recorte(TEXTO_DO_RECORTE.ranking);
      const pedeNumero = palavras.some((p) => /^(?:quant|qnt|qtd|qts$|qt[oa]s$|numero|total|contagem)/.test(p.t)) || c.evolucao || c.crescimento || c.grafico;
      if (R.nomes.test(texto) || R.quaisEscolas.test(texto) || (R.todas.test(texto) && !pedeNumero && lugares.length < 2)) {
        return recorte(`${SO_A_REDE} Não traz os nomes das escolas.`);
      }
      if (R.funcionam.test(texto) && !pedeNumero) return recorte(`${SO_A_REDE} Não informa o funcionamento de cada escola.`);
      if (R.alunosDaCidade.test(texto)) return recorte(`${SO_A_REDE} Não informa onde os alunos moram.`);

      // ---- "mais do que em 2020", "a mais", "tem mais escolas": falta dizer com o que se compara
      if (l.tempo.pontos.length + (l.tempo.n ? 1 : 0) < 2) {
        const semPar = lugares.length === 1 && !l.tempo.n && !l.tempo.aberto && !c.evolucao && !c.crescimento
          && (R.aMais.test(texto) || palavras.some((p, i) => /^(?:mais|menos)$/.test(p.t) && uso[i + 1]?.classe === 'escolas'));
        if (semPar || comparaComUmAno(l)) return duvida('periodo_vago', COMPARAR_COM);
      }

      // ---- a rede municipal junto do total ou de outra rede
      const outraRede = `${SO_A_REDE} Outras redes e o total do município não estão nela. Pergunte só pelas escolas municipais.`;
      if (R.outraRede.test(texto) || R.comOTotal.test(texto)) return recorte(outraRede);
      // "Compare as municipais com as públicas". "De acordo com a rede municipal" só cita a fonte.
      const redes = texto.replace(R.umaRede, ' municipais').replace(/ acordo com /g, ' segundo ');
      if (/ public[oa]s? /.test(redes) && / (?:municipa(?:l|is)|prefeituras?) /.test(redes) && R.comparaRedes.test(redes)) return recorte(outraRede);
      // "Escolas da União" são as federais. "De União" e "União PI" são o município.
      if (lugares.some((x) => x.chave === 'uniao' && !x.uf && !x.explicito && /^(?:da|pela)$/.test(t(x.i - 1)))) return recorte(outraRede);
      // Onde começa cada quantidade pedida. "Número" e "total" só abrem outra depois de "e".
      const inicios = [];
      palavras.forEach((p, i) => {
        if (uso[i]?.classe === 'municipio') return;
        const antes = ` ${palavras.slice(Math.max(0, i - 4), i).map((x) => x.t).join(' ')} `;
        if (/^(?:quant[oa]s?|qnt[oa]?s?|qts|qt[oa]s)$/.test(p.t)
          || (/^(?:numero|total|quantidade|qtde?)$/.test(p.t) && (!inicios.length || / e (?:qual )?(?:e |era |foi )?(?:o |a )?$/.test(antes)))) inicios.push(i);
      });
      const partes = inicios.map((de, n) => ({ de, ate: inicios[n + 1] ?? palavras.length }));
      const na = (grupo, de, ate) => (grupo || []).some((x) => x.i >= de && x.i < ate);
      // "Quantas escolas tem Santos e quantas delas são municipais?"
      if (partes.some((a) => na(c.escolas, a.de, a.ate) && !na(rede, 0, a.ate) && a.ate < palavras.length && na(rede, a.ate, palavras.length))) return recorte(outraRede);
      if (partes.length > 1 && partes.some((a) => !na(rede, a.de, a.ate) && R.totalGeral.test(ler(a.de, a.ate)))) return recorte(outraRede);
      // "Quantas são municipais e quantas são públicas?"
      if (partes.length > 1 && partes.some((a) => !na(rede, a.de, a.ate) && / public[oa]s? /.test(ler(a.de, a.ate)))) return recorte(outraRede);
      // "Escolas da União e da prefeitura": o "e" soma um grupo de escolas a outro. Entre cidades ou anos, não.
      const depoisDoLugar = (i) => {
        let j = i;
        while (/^(?:a|o|as|os|em|no|na|de|do|da|cidade|municipio)$/.test(t(j)) && !uso[j]?.classe?.match(/^(?:municipio|tempo)$/)) j += 1;
        return j;
      };
      if ((c.escolas || []).some((x) => {
        const seguinte = rede.find((r) => r.i >= x.i + x.k);
        if (!seguinte || na(rede, 0, x.i)) return false;
        for (let i = x.i + x.k; i < seguinte.i; i += 1) {
          if (uso[i]?.classe === 'municipio' || !conjuncao(i) || /^(?:formad|compost)[oa]$/.test(t(i + 1))) continue;
          if (!['municipio', 'tempo'].includes(uso[depoisDoLugar(i + 1)]?.classe)) return true;
        }
        return false;
      })) return recorte(outraRede);

      // ---- o estado e uma cidade dele, cada um com a sua quantidade
      // "No Ceará, quantas escolas municipais tem Fortaleza?" pede uma só.
      const cidade = lugares[0];
      const estado = cidade && estados.find((e) => e.i < cidade.i);
      if (estado) {
        let j = cidade.i - 1;
        while (j > estado.i && /^(?:a|o|em|no|na|de|do|da|cidade|municipio|capital|so|apenas|somente)$/.test(t(j))) j -= 1;
        const outraPergunta = palavras.slice(0, cidade.i + 1).some((p, i) => i > estado.i && /[?!;]/.test(p.antes) && na(c.escolas, 0, i));
        if ((inicios.length > 1 && cidade.i > inicios[1]) || (j > estado.i && conjuncao(j)) || outraPergunta) return recorte(TEXTO_DO_RECORTE.territorio);
      }
      return null;
    };

    // O que se diz de uma pergunta sobre escolas antes de procurar o número. Devolve null quando ela pede só a série publicada.
    const conferirEscolas = (l, limpo) => {
      const c = l.classes;
      const li = (x) => `(Li "${x.escrito}".)`;
      if (c.fora) return recusa('fora_do_escopo', `Essa pergunta não tem resposta nos dados do site. ${SO_A_REDE} ${li(c.fora[0])}`);
      if (c.tema) {
        return recusa('tema_nao_publicado', `${c.tema[0].detalhe === 'educacao' ? 'Esse dado não está na consulta' : 'Pergunte sobre um tema de cada vez'}. ${SO_A_REDE} ${li(c.tema[0])}`, [], { tema: c.tema[0].detalhe });
      }
      if (c.recorteEscola) {
        return recusa('recorte_nao_suportado', `${SO_A_REDE} Não separa outras redes, etapas, localização, tamanho, nem escolas abertas ou fechadas. ${li(c.recorteEscola[0])}`);
      }
      if (OPERADOR.test(limpo)) {
        return recusa('recorte_nao_suportado', `${SO_A_REDE} Não faz somas, porcentagens nem outras contas.`);
      }
      const outroPedido = conferirPedidoDeEscolas(l, limpo);
      if (outroPedido) return outroPedido;
      // "Com quadra" e "escolas modelo" descrevem a escola. Para comparar, aceite "compare Santos com Registro".
      const compara = l.palavras.some((p) => /^compar/.test(p.t))
        || (l.lugares.length > 1 && c.grafico?.some((g) => g.detalhe === 'tabela' && /por (?:cidade|municipio)$/.test(g.escrito)));
      if (l.lugares.some((x) => !x.uf && !x.explicito && !l.palavras[x.i].antes && ((/^(?:com|sem)$/.test(l.t(x.i - 1)) && !compara)
          || (LUGAR_QUE_QUALIFICA.test(x.chave) && /^(?:em|n[ao]|num|d[aeo])$/.test(l.t(x.i - 1)))
          || (NOME_QUE_QUALIFICA.test(x.chave) && (['escolas', 'redeMunicipal'].includes(l.uso[x.i - 1]?.classe)
            || /^(?:com|sem|tem|tinham?|possuem|possuiam)$/.test(l.t(x.i - 1))))))) {
        return duvida('homonimo', 'Você quis indicar um município? Acrescente a UF ao nome. A consulta não separa as escolas por tipo nem por estrutura.');
      }
      return null;
    };

    const exemplo = 'Escreva o município e o que quer saber, como "população de Santos em 2020".';
    const interpretar = (texto) => {
      const limpo = String(texto || '').trim();
      if (!limpo) return recusa('nao_entendida', exemplo);
      if (limpo.length > MAXIMO) return recusa('nao_entendida', `A pergunta passou de ${MAXIMO} caracteres. ${exemplo}`);
      const l = ler(limpo);
      const c = l.classes;
      if (!temPpm && l.palavras.some((p, i) => l.uso[i]?.classe !== 'municipio' && /^(?:(?:bovin[oa]|ovin[oa]|gado|rebanho)s?|plantel|planteis)$/.test(p.t))) {
        return recusa('tema_nao_publicado', 'A consulta de rebanhos não está disponível neste catálogo.', [], { tema: 'agropecuaria' });
      }
      if (c.escolas || c.recorteEscola) {
        const r = conferirEscolas(l, limpo);
        if (r) return r;
      }
      // O painel mostra os valores de cada município. Não calcula a diferença nem procura entre todos.
      if (!c.tema && !c.fora && (c.populacao || c.pib || c.economia || c.ppm || c.rebanho || c.escolas)) {
        const r = conferirFrase(l, limpo);
        if (r) return r;
      }
      // O símbolo não vira palavra, e sumiria da pergunta.
      if ((c.pib || c.economia) && /\p{Sc}/u.test(limpo.replace(/\bR\$/gi, ''))) return recusa('recorte_nao_suportado', TEXTO_DO_RECORTE.moeda);
      const rebanho = c.ppm || c.rebanho;
      if (c.recorte?.some((x) => x.detalhe === 'parte')) return recusa('recorte_nao_suportado', TEXTO_DO_RECORTE.parte);
      if (rebanho && l.palavras.some((p, i) => {
        if (l.uso[i]?.classe === 'municipio') return false;
        const comUnidade = /^(cabecas?|cab|animais|animal|bovinos?|ovinos?)$/.test(l.t(i + 1)) && !l.palavras[i + 1].antes;
        if (Object.hasOwn(NUMEROS, p.t)) {
          if (['tempo', 'grafico', 'finalidade', 'comparacao'].includes(l.uso[i]?.classe)) return false;
          if (/^(?:(?:mesmo|so|unico) grafico|mesma tabela)$/.test(`${l.t(i + 1)} ${l.t(i + 2)}`)) return false;
          if (l.uso[i]?.classe === 'ligacao' && /^(?:apresentacao|ficha)$/.test(l.t(i + 1))) return false;
          if (p.t === 'um' && l.t(i + 1) === 'rebanho' && l.uso[i + 1]?.classe === 'rebanho') return false;
          if (p.t === 'um' && l.t(i + 1) === 'dado' && l.t(i + 2) === 'de') return false;
          if (p.t === 'dois' && l.t(i + 1) === 'numeros' && (c.escolas || c.pib || c.populacao)) return false;
          if (comUnidade) return true;
          return !/^(?:anos?|cidades?|municipios?|grafico|tabela|tabelinha|linha|curva|comparacao|consulta|serie|lista|painel|evolucao|historico|ultimos|ultimas)$/.test(l.t(i + 1));
        }
        if (!/^\d{4}$/.test(p.t)) return false;
        if (comUnidade) return true;
        if (/^p(?:a)?ra$/.test(l.t(i + 1)) && l.t(i + 2) === 'ca') return false;
        // Antes de aceitar quatro dígitos como ano, distinga "em 2021" de
        // "foi exatamente 2021" ou "chegou a cerca de 2021".
        const contexto = l.palavras.slice(Math.max(0, i - 6), i).map((x) => x.t).join(' ');
        if (/\b(?:exatamente|aproximadamente|apenas|so|uns|umas|cerca de|mais de|menos de|mais ou menos|pelo menos|no maximo|total de)$/.test(contexto)) return true;
        if (/\b(?:estava|ficou|fechou|terminou|encerrou) em$/.test(contexto)) return true;
        // “De 2018 até 2021” delimita anos. “Era de até 2021” impõe um teto ao número de animais.
        const perguntaQuantidade = / com um rebanho (?:bovino|ovino) de que tamanho /.test(l.lida)
          || l.palavras.some((x, j) => /^quant[oa]s$/.test(x.t)
          || (x.t === 'com' && /^(?:que|qual)$/.test(l.t(j + 1)) && /^(?:quantidade|numero|total)$/.test(l.t(j + 2))));
        if (perguntaQuantidade && /\b(?:(?:tinha|tem|havia|possuia|possui|existiam) (?:ate|entre)|fechou|terminou|encerrou)$/.test(contexto)) return false;
        if (/\b(?:de|com|em|era|eram|estava|estavam|e|sao|foi|foram|tinha|tem|teve|possui|possuia|somava|contava|havia|existiam|ficou|chegou|passou) (?:ate|entre)$/.test(contexto)) return true;
        if (/\b(?:ano|ano de|anos|em|desde|ate|entre|pra|para|levantamento municipal de|depois de|antes de|partir de|anteriores a|entre \d{4} e)$/.test(contexto)) return false;
        // Um ano solto pode acompanhar a cidade ou a espécie. Depois de um
        // verbo, exija uma indicação temporal em vez de adivinhar a unidade.
        let j = i - 1;
        // "2024 e 2025": o primeiro número já passou por aqui.
        if (l.t(j) === 'e' && /^\d{4}$/.test(l.t(j - 1))) return false;
        if (l.t(j) === 'de' && /^(?:variou|variaram|mudou|mudaram)$/.test(l.t(j - 1))
            && /^(?:a|ate)$/.test(l.t(i + 1)) && /^\d{4}$/.test(l.t(i + 2)) && / como /.test(l.lida)) return false;
        if (l.t(j) === 'de' && l.t(j - 1) === 'acompanhar' && l.tempo.pontos.some((p) => (p.fim && p.i === i + 1)
            || (l.t(i + 1) === 'a' && p.i === i + 2))) return false;
        if (l.t(j) === 'a' && /^(?:referentes?|relativ[oa]s?)$/.test(l.t(j - 1))) return false;
        if (l.tempo.fimNomeado === i) return false;
        if (l.t(j) === 'de' && l.uso[j]?.classe === 'comparacao') return false;
        if (['com', 'de', 'a', 'ao'].includes(l.t(j))) j--;
        if (j < 0 || ['municipio', 'ppm', 'rebanho', 'tempo', 'grafico'].includes(l.uso[j]?.classe)) return false;
        return !/^(?:municipio|cidade|ano|anos|fim|final|dezembro|periodo|intervalo|evolucao|serie|historico|ate|desde|dados?|levantamento)$/.test(l.t(j));
      })) {
        return recusa('recorte_nao_suportado', 'A consulta informa o efetivo publicado. Para indicar o ano, escreva, por exemplo, “em 2020”.');
      }
      if (rebanho && l.palavras.some((p) => p.t === 'inclusive')
          && l.palavras.some((p) => ['antes', 'anteriores', 'depois', 'apos'].includes(p.t))) {
        return recusa('recorte_nao_suportado', 'O período inclui o ano indicado? Escreva o primeiro e o último ano.');
      }
      // A barra entre dois pedidos pode ser uma divisão. Preserve datas e siglas como Santos/SP.
      if (rebanho && l.palavras.some((p, i) => /[/⁄∕]/.test(p.antes)
          && l.uso[i]?.classe !== 'tempo' && !(l.uso[i]?.classe === 'municipio' && Object.hasOwn(UFS, p.t.toUpperCase())))) {
        return recusa('recorte_nao_suportado', TEXTO_DO_RECORTE.conta);
      }
      if (c.unidadePpm || (rebanho && divisaoDoRebanho(l))) return recusa('recorte_nao_suportado',
        'O efetivo conta cabeças por município em 31 de dezembro. Não há divisão por área, animal ou rebanho nem contagem de rebanhos.');
      // Sem preposição, "ovinos Santa Inês" pode identificar uma raça.
      if (c.ppm && l.lugares.some((x) => !x.explicito && (!x.uf || l.t(x.uf.fim - 1) !== x.uf.uf.toLowerCase())
          && l.uso[x.i - 1]?.classe === 'ppm'
          && !l.palavras[x.i].antes && (/^(?:santa ines|tabapua|morada nova)$/.test(x.chave)
            || /^(?:ha|havia|tem|existem|existiam)$/.test(l.t(x.i + x.k))))) {
        return duvida('homonimo', 'Você quis indicar um município? Escreva o nome com a UF. O efetivo não separa raças.');
      }
      // "Com marcação" pode qualificar os animais. Para comparar, aceite "com Marcação PB".
      if (rebanho && l.lugares.some((x) => !x.uf && !x.explicito
          && (/^(marcacao|registro|rodeio|granja|estancia|campanha|reserva|sertao|mata|serra|fronteira|liberdade)$/.test(x.chave)
            || (l.t(x.i - 1) === 'com' && !l.palavras.some((p) => /^(compare|comparar|compara|comparacao)$/.test(p.t)))))) {
        return duvida('homonimo', 'Você quis indicar um município? Acrescente a UF ao nome. A pesquisa não separa os animais por área, registro ou finalidade.');
      }
      if (c.foraPpm) return recusa('fora_do_escopo', 'A consulta mostra o efetivo bovino ou ovino em cabeças em 31 de dezembro. Não informa preços, produção ou abates.');
      if (l.tempo.fimIndefinido) return recusa('recorte_nao_suportado', 'Indique o ano final do período, por exemplo, "até 2020".');
      // A tokenização ignora pontuação, inclusive no fim da pergunta. Estes símbolos mudam a unidade ou pedem uma conta.
      if (rebanho && (OPERADOR.test(limpo) || /[@\p{Sc}]/u.test(limpo))) return recusa('recorte_nao_suportado',
        'A consulta mostra o efetivo em cabeças por município, sem porcentagens, valores monetários ou outras contas.');
      const pedidas = [...new Set([...(c.pib || []), ...(c.ppm || [])].map((x) => x.detalhe))];
      if (c.populacao) pedidas.push(POP);
      if (c.economia && !c.pib) pedidas.push(...PIB);
      if (c.escolas) pedidas.push(ESCOLAS);

      const faltaEspecie = c.rebanho && !c.ppm;
      // Em uma comparação, a espécie de um grupo não identifica o outro.
      const separados = (a, b) => l.palavras.slice(Math.min(a, b) + 1, Math.max(a, b) + 1)
        .some((p) => /[,;:&+]/.test(p.antes) || /^(e|ou|com|contra|x|vs|versus)$/.test(p.t));
      if (c.ppm && !c.recorte?.some((x) => x.detalhe === 'conta')
          && c.rebanho?.some((x) => /^(gado|rebanho|plantel)s?$/.test(l.t(x.i))
          && c.ppm.every((m) => separados(m.i, x.i)))) {
        return duvida('falta_metrica', 'Qual é a espécie do rebanho? Indique uma espécie de cada vez.');
      }
      if (faltaEspecie) pedidas.push(...PPM);
      // Em "até o ano passado (em 2025)", a segunda data explica a primeira.
      // Verifique todas as métricas antes de oferecer opções. "Hoje" depende da ficha.
      if (l.tempo.pontos.length === 2) {
        const [data, detalhe] = [...l.tempo.pontos].sort((a, b) => a.i - b.i);
        const sinais = l.palavras.slice(data.i + 1, detalhe.i + 1).map((p) => p.antes).join('');
        // "Em 2021, dois anos antes de 2023" descreve o mesmo ano duas vezes.
        const deslocamento = /,/.test(l.palavras[detalhe.i].antes)
          && /^(?:\d+|[a-z]+) anos? (?:antes|depois) de /.test(l.palavras.slice(detalhe.i, detalhe.i + 5).map((p) => p.t).join(' '));
        const explica = /[([][^)\]]*$/.test(sinais) || deslocamento;
        const outroInicio = detalhe.inicio;
        if ((explica || (rebanho && data.fim)) && !detalhe.fim && !outroInicio) {
          const diverge = pedidas.some((id) => {
            const ultimo = publicada(id)?.anos.coletados?.at(-1);
            return ultimo != null && (data.ano ?? ultimo) !== (detalhe.ano ?? ultimo);
          });
          if (diverge) return recusa('recorte_nao_suportado', 'As duas datas não coincidem. Escreva só o ano desejado ou indique o início e o fim do intervalo.');
          l.tempo.pontos = [data];
        }
      }
      const anos = l.tempo.pontos.map((p) => p.i);
      const metricas = [...(c.pib || []), ...(c.populacao || []), ...(rebanho || []), ...(c.escolas || [])];
      if (l.tempo.n) anos.push(l.tempo.indiceDuracao);
      const periodosDistintos = metricas.some((m) => m.i > Math.min(...anos) && m.i < Math.max(...anos));
      if (l.lugares.length > 1 && anos.length > 1 && l.lida.includes(' respectivamente ')) {
        return recusa('recorte_nao_suportado', 'O painel usa o mesmo período para todos os municípios. Consulte cada par de município e ano em separado.');
      }
      const entreCidades = l.lugares.length > 1 && l.lugares.some((x) => x.i > Math.min(...anos) && x.i < Math.max(...anos));
      // “Até 2021, população de A e B nos últimos três anos” delimita um período comum.
      const duracaoPorCidade = l.tempo.n && (l.lugares.some((x) => x.i < Math.min(...anos) || x.i > Math.max(...anos))
        || l.palavras.slice(Math.min(...anos) + 1, Math.max(...anos) + 1).some((p) => /[?!.;]/.test(p.antes)));
      if ((c.pib || rebanho || c.escolas || l.tempo.contextual || duracaoPorCidade) && (entreCidades || (periodosDistintos && metricas.length > 1 && pedidas.length === 1))) {
        return recusa('recorte_nao_suportado', 'Uma consulta tem um período só para todos os municípios. Pergunte um de cada vez.');
      }
      const cidades = l.lugares.map((x) => x.i);
      if (pedidas.length > 1 && metricas.some((m) => m.i > Math.min(...cidades) && m.i < Math.max(...cidades))) {
        return duvida('varias_metricas', 'Peça cada métrica com seu município em um painel separado.');
      }
      if (pedidas.length > 1 && periodosDistintos) {
        return duvida('varias_metricas', 'Cada painel usa uma métrica e um período. Pergunte por uma métrica de cada vez.');
      }
      if (pedidas.length > 1 && c.grafico?.some((g) => g.quantidade)) {
        return duvida('varias_metricas', 'Cada gráfico mostra uma métrica. Qual você quer ver?');
      }
      if (c.educacao) {
        if (pedidas.length) return duvida('varias_metricas', 'Qual métrica você quer consultar? Peça uma por vez.');
        const r = decidir(l, ESCOLAS);
        if (!r.ok) return r;
        return duvida('falta_metrica', `Qual dado da educação você quer consultar? ${SO_A_REDE}`, [sugerir(r.painel)]);
      }
      // Sem a rede, "escolas de Santos" pode ser o total do município, que não está publicado. A busca pergunta, e não supõe.
      if (pedidas.length === 1 && c.escolas && (c.redeMunicipal || []).length < c.escolas.length) {
        const r = decidir(l, ESCOLAS);
        if (r.tipo === 'sem_resposta' && (c.recorte || l.sobrou.length || ['ano_fora_da_serie', 'ano_sem_estimativa', 'municipio_desconhecido', 'indisponivel'].includes(r.motivo)
          || l.estados.length)) return r;
        return duvida('falta_metrica', `De qual rede são as escolas? ${SO_A_REDE} Outras redes e o total do município não estão nela.`,
          r.ok ? [sugerir(r.painel)] : r.opcoes);
      }
      if (pedidas.length === 1) return decidir(l, pedidas[0]);

      // A mesma pergunta pode dar períodos diferentes. Cada opção passa pela validação com a sua ficha.
      const candidatas = pedidas.length ? pedidas : disponiveis;
      if (!candidatas.length) return recusa('indisponivel', 'A consulta não tem séries disponíveis.');
      const respostas = candidatas.map((id) => decidir(l, id));
      const validas = respostas.filter((r) => r.tipo !== 'sem_resposta');
      if (!validas.length) return respostas[0];
      const opcoes = validas.flatMap((r) => r.ok ? [sugerir(r.painel)] : r.opcoes);
      if (!opcoes.length) return validas[0];
      const varias = c.populacao || c.pib || c.ppm || c.escolas;
      const faltou = respostas.flatMap((r, i) => r.tipo === 'sem_resposta' ? [catalogo.metricas[candidatas[i]]?.rotulo] : []).filter(Boolean);
      const aviso = faltou.length ? ` Sem dados disponíveis para esta consulta em ${juntar(faltou)}.` : '';
      const rotulos = candidatas.map((id) => catalogo.metricas[id]?.rotulo).filter(Boolean);
      const locais = juntar(l.lugares.map((x) => x.escrito));
      if (faltaEspecie && !varias) return duvida('falta_metrica', `De qual espécie é o rebanho? Escolha o efetivo em 31 de dezembro.${aviso}`, opcoes);
      if (!temPib && !temPpm && !temEscolas) return duvida('falta_metrica', `O que você quer saber de ${locais}? A busca responde sobre população:`, opcoes);
      const pedido = varias ? 'Cada painel mostra uma métrica. Qual você quer ver?' : `O que você quer saber de ${locais}?`;
      return duvida(varias ? 'varias_metricas' : 'falta_metrica', `${pedido} As métricas são ${juntar(rotulos)}.${aviso}`, opcoes);
    };

    const decidir = (l, id) => {
      const c = l.classes;
      const metrica = catalogo.metricas[id];
      const coletados = publicada(id)?.anos.coletados;
      if (!coletados?.length) return recusa('indisponivel', 'Não foi possível saber quais anos estão publicados. Recarregue a página em alguns minutos.');
      const [primeiro, ultimo] = [coletados[0], coletados[coletados.length - 1]];
      const painelDe = (codigos, tempo, pedido, qual = id) => {
        const grafico = pedido || (tempo.de !== tempo.ate ? 'linha' : codigos.length === 1 ? 'numero' : 'barras');
        return { metrica: qual, territorio: { municipios: codigos }, filtros: {}, detalhar: [], periodo: { de: String(tempo.de), ate: String(tempo.ate) }, grafico };
      };
      const opcao = (codigos, tempo, pedido, qual) => {
        const v = E.validar(catalogo, painelDe(codigos, tempo, pedido, qual));
        return v.ok ? sugerir(v.painel) : null;
      };
      const serie = { de: primeiro, ate: ultimo };
      const certo = (lugar) => lugar.candidatos.length === 1 && !(lugar.uf && lugar.uf.errada) && (!lugar.grafia || lugar.seguro);
      const codigosCertos = [...new Set(l.lugares.filter(certo).map((x) => x.candidatos[0].codigo))].slice(0, E.LIMITES.municipios);
      // O que dá para ver no lugar do que foi pedido: a série dos municípios que a pergunta cita sem dúvida.
      const noLugar = codigosCertos.length ? [opcao(codigosCertos, serie)] : [];
      const nada = temPpm || temEscolas ? `A busca responde sobre ${juntar(disponiveis.map((m) => catalogo.metricas[m].rotulo))} por município.`
        : temPib ? 'A busca responde sobre população estimada, PIB e PIB per capita por município.'
        : `${metrica.rotulo} por município, de ${primeiro} a ${ultimo}, é o que a busca responde hoje.`;

      if (temPib && c.tema?.some((x) => /^(renda|salario|riqueza)s?$/.test(l.t(x.i)))) {
        return recusa('nao_e_pib', 'O PIB per capita é o PIB dividido pela população. Ele não mede a renda, o salário nem a riqueza das pessoas.');
      }
      if (c.tema) {
        const tema = c.tema[0].detalhe;
        const nomeDoTema = (catalogo.temas || {})[tema];
        if (temPpm && tema === 'agropecuaria') return recusa('fora_do_escopo',
          `A consulta de agropecuária só traz o efetivo dos rebanhos, sem dados sobre "${c.tema[0].escrito}".`);
        if (temPib && tema === 'economia') return recusa('tema_nao_publicado',
          `Não há dados sobre "${c.tema[0].escrito}" na consulta. As métricas de economia são PIB e PIB per capita a preços correntes.`, [], { tema });
        // A consulta pode ter métrica do tema, lida ou não pela busca. Dizer que o tema não está nela seria falso.
        const serieDoCampo = (m) => (catalogo.cruzamentos_da_origem || []).find((x) => x.metricas.includes(m));
        const doTema = Object.keys(catalogo.metricas).filter((m) => catalogo.metricas[m].tema === tema && serieDoCampo(m));
        if (nomeDoTema && doTema.length) {
          // A página só lê a ficha da posição de um dia quando o painel abre: é lá que ela é conferida.
          const abrir = (m) => {
            const { tempo, posicao_em: dia, anos, eleicoes } = serieDoCampo(m);
            if (tempo === 'dia') return sugerir(painelDe(codigosCertos, { de: dia, ate: dia }, null, m));
            // As eleições não formam uma série anual, e o painel delas recusa a linha.
            return opcao(codigosCertos, { de: anos?.coletados?.[0], ate: anos?.coletados?.at(-1) }, eleicoes ? 'barras' : null, m);
          };
          const mostra = juntar(doTema.map((m) => catalogo.metricas[m].rotulo));
          return recusa('tema_nao_publicado', doTema.every((m) => disponiveis.includes(m))
            ? `Não há dados sobre "${c.tema[0].escrito}" na consulta. Do tema ${nomeDoTema}, ela mostra só ${mostra}.`
            : `A busca ainda não lê perguntas de ${nomeDoTema} (li "${c.tema[0].escrito}"). Desse tema, a consulta mostra só ${mostra}, no campo Métrica.`,
          codigosCertos.length ? doTema.map(abrir) : [], { tema });
        }
        return recusa('tema_nao_publicado', `${nomeDoTema ? `O tema ${nomeDoTema} ainda não está na consulta` : 'Esse dado não está no site'} (li "${c.tema[0].escrito}"). ${nada}`, noLugar, { tema });
      }
      // Na população, "qual é maior" com dois municípios pede comparação. Para PIB, a busca não indica o maior.
      const varios = l.lugares.length > 1;
      const confronto = l.lugares.length === 2 && !c.pib && !c.economia && !c.ppm && !c.rebanho;
      const recortes = (c.recorte || []).filter((x) => !(confronto && x.detalhe === 'ranking')
        && !(varios && ['cidades', 'municipios'].includes(l.t(x.i))));
      if (c.fora && !((c.pib || c.economia) && recortes.length)) {
        return recusa('fora_do_escopo', `Essa pergunta não tem resposta nos dados do site (li "${c.fora[0].escrito}"). ${nada}`, noLugar);
      }
      // "No Amazonas, Manacapuru superava Borba": a UF que abre a pergunta situa os municípios, e todos têm de ser dela.
      const situa = (e) => id === ESCOLAS && l.estados.length === 1 && l.lugares.length > 0 && /^(?:no|na|em)$/.test(l.t(e.i - 1)) && e.i <= 2
        && l.lugares.every((x) => x.i > e.i && x.candidatos.some((m) => m.uf === e.uf))
        && !/^(?:e|ou|x|vs|com|contra)$/.test(l.t(e.i + e.k));
      const estadoSolto = l.estados.filter((e) => !situa(e) && !l.lugares.some((x) => {
        if (x.candidatos.length < 2 || !x.candidatos.some((m) => m.uf === e.uf)) return false;
        const entre = l.palavras.slice(Math.min(e.i + e.k, x.i + x.k), Math.max(e.i, x.i));
        // Uma conjunção pede dois territórios. “Cascavel é do Ceará” só situa a cidade.
        return !entre.some((p) => LIGA.has(p.t) && !/^é$/i.test(p.escrita))
          && ![...entre, l.palavras[Math.max(e.i, x.i)]].some((p) => /[&+]/.test(p.antes));
      }));
      if (recortes.length || estadoSolto.length) {
        const tipo = recortes.length ? recortes[0].detalhe : 'territorio';
        const li = recortes.length ? recortes[0].escrito : l.escrito(estadoSolto[0].i, estadoSolto[0].k);
        const sobrePib = { mes: 'A série do PIB é anual.', perfil: 'O PIB do município não separa grupos da população.' };
        const sobrePpm = { mes: 'A pesquisa registra as cabeças em 31 de dezembro de cada ano.',
          perfil: 'A consulta mostra o rebanho inteiro, sem divisão por sexo ou idade.' };
        const mensagem = (id === ESCOLAS && !['ranking', 'territorio', 'dentro', 'grafico', 'passo'].includes(tipo) && `${SO_A_REDE} É um número por ano.`) || (PPM.includes(id) && sobrePpm[tipo]) || (PIB.includes(id) && sobrePib[tipo]) || TEXTO_DO_RECORTE[tipo];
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
      const pontas = [...pontos].sort((a, b) => a.i - b.i);
      if (pontas.length === 2 && pontas[0].ano > pontas[1].ano && pontas[1].ano != null
          && / \d{4} (?:a|ao|para) \d{4} /.test(l.lida)) {
        return recusa('recorte_nao_suportado', 'O início do intervalo vem depois do fim. Confira os anos.');
      }
      // Não transforme datas isoladas ou uma explicação conflitante ("ano passado (2020)") em série.
      if (PPM.includes(id) && pontas.length === 2 && !fim) {
        const [de, ate] = pontas.map((p) => p.ano ?? ultimo);
        const direcao = entreDatas.some((p) => ['a', 'ao'].includes(p.t))
          || (entreDatas.length === 2 && ['pra', 'para'].includes(entreDatas[1].t) && !['pra', 'para'].includes(l.t(pontas[0].i - 1))) || /[-–—]/.test(l.palavras[pontas[1].i].antes);
        const entre = l.t(pontas[0].i - 1) === 'entre' && entreDatas.some((p) => p.t === 'e');
        // Dois anos seguidos não deixam nenhum no meio: "em 2024 e 2025".
        const seguidos = ate === de + 1 && entreDatas.some((p) => p.t === 'e');
        if (direcao ? de > ate : !entre && !seguidos && de !== ate) {
          return recusa('recorte_nao_suportado', 'Indique um intervalo contínuo, por exemplo, de 2018 a 2020, ou consulte um ano por vez.');
        }
      }
      // Se a pergunta fornece a contagem e as duas pontas, confira o intervalo
      // reconhecido, inclusive quando os anos vêm em orações diferentes.
      const contagem = !l.tempo.n && pontos.length === 2 && l.lida.match(/ ([a-z]+|\d+) anos /);
      if (contagem) {
        const n = NUMEROS[contagem[1]] || Number(contagem[1]);
        const intervalo = Math.abs((pontos[1].ano ?? ultimo) - (pontos[0].ano ?? ultimo)) + 1;
        if (n && n !== intervalo) {
          return duvida('periodo_vago', 'O número de anos não coincide com o intervalo. Quais são o primeiro e o último ano?');
        }
      }
      const isolados = pontos.length === 2 && l.palavras.some((p) => ['apenas', 'somente', 'so'].includes(p.t))
        && !fim && !entreDatas.some((p) => p.t === 'a');
      const mesmaPonta = pontos.length > 1 && (pontos.every((p) => p.fim) || pontos.every((p) => p.inicio));
      // Uma enumeração só representa o intervalo se todos os anos estiverem explícitos, em ordem e sem saltos.
      const listaContinua = !l.tempo.n && pontas.length > 2 && !l.tempo.aberto && pontas.every(({ ano, i }, j) => {
        if (Number(l.t(i)) !== ano) return false;
        if (!j) return true;
        const anterior = pontas[j - 1];
        // Para a população, 2021 e 2024 são consecutivos entre as estimativas disponíveis.
        const seguido = ano === anterior.ano + 1 || (id === POP && ano > anterior.ano
          && !coletados.some((a) => a > anterior.ano && a < ano));
        return seguido && ((i === anterior.i + 1 && l.palavras[i].antes === ',')
          || (i === anterior.i + 2 && l.t(i - 1) === 'e'));
      });
      // "Antes de 2015 ou depois de 2020" termina antes de começar, também na população.
      // "Em 2015 ou 2021" e "dois ou três anos antes de 2020" pedem um período ou outro, em qualquer tema.
      const outroPeriodo = (alternativos && (l.tempo.n || new Set(pontos.map((p) => p.ano ?? ultimo)).size > 1))
        || DURACAO_OU_OUTRA.test(` ${l.palavras.map((p, i) => (l.uso[i]?.classe === 'municipio' ? '#' : p.t)).join(' ')} `);
      if (l.tempo.varias || (l.tempo.duracaoRepetida && pontos.length) || invertido || outroPeriodo
          || (pontos.length > 2 && !listaContinua) || isolados || (mesmaPonta && !l.tempo.n) || (id !== POP && (alternativos || mesmaPonta))) {
        return recusa('recorte_nao_suportado', 'A consulta mostra um intervalo contínuo por painel. Pergunte por um período de cada vez.');
      }
      const vago = c.vago && !l.tempo.pontos.length && !l.tempo.n;
      const quando = vago ? serie : periodo(l, primeiro, ultimo);
      if (c.vago && !vago) return duvida('periodo_vago', `Não entendi o período: li "${c.vago[0].escrito}" junto com um ano. Diga só o ano ou o intervalo.`);
      if (quando.conflito && l.tempo.extremo) return duvida('periodo_vago', `O ano não coincide com a indicação de ${l.tempo.extremo === 'inicio' ? 'início' : 'fim'} da série, que vai de ${primeiro} a ${ultimo}. Qual ano?`);
      if (quando.conflito) return duvida('periodo_vago', `Não entendi o período: "últimos ${l.tempo.n} anos" não combina com outro ano da pergunta. Diga só o ano ou o intervalo.`);
      if (!vago && (quando.de < primeiro || quando.ate > ultimo || quando.de > quando.ate)) {
        const [de, ate] = [Math.max(quando.de, primeiro), Math.min(quando.ate, ultimo)];
        return recusa('ano_fora_da_serie', `A série vai de ${primeiro} a ${ultimo}. ${quando.de === quando.ate ? `Não há ${metrica.termo || 'estimativa'} de ${quando.de} no site.` : 'O período pedido passa dela.'}`,
          codigosCertos.length ? [de <= ate && quando.de !== quando.ate ? opcao(codigosCertos, { de, ate }) : null, opcao(codigosCertos, serie)] : []);
      }
      if (l.tempo.n && (l.tempo.contaDados || / anos (?:consecutivos|seguidos|sucessivos|disponiveis|publicados|com (?:estimativas?|dados?|registros?|valores?|informacoes|numeros?|resultados?)|mais recentes da serie) /.test(l.lida))
          && coletados.filter((ano) => ano >= quando.de && ano <= quando.ate).length < l.tempo.n) {
        return recusa('ano_sem_estimativa', 'O intervalo tem lacunas e não contém todos os dados pedidos.');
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
        const duelo = l.classes.comparacao?.some((c) => c.i === antes.i + antes.k && c.i + c.k === x.i && /^(?:ganh|se$)/.test(l.t(c.i)));
        const ligados = duelo || (id === ESCOLAS ? comparaEscolas(meio)
          : meio.slice(0, -1).some((p) => LIGA.has(p.t)) || meio.some((p) => /[,;/&:+-]/.test(p.antes))
            || (/ compar[a-z]* /.test(l.lida) && /^(?:à|ao)$/i.test(meio[0].escrita) && meio[1]?.t === 'de' && meio.length === 3));
        return !ligados || meio.some((p) => /^(mora|vive|viv|resid|habitam|habitav)/.test(p.t) && !p.t.startsWith('morador'));
      });
      if (soltos > 0) {
        const [a, b] = [l.lugares[soltos - 1].escrito, l.lugares[soltos].escrito];
        return recusa('nao_entendida', `Não entendi a relação entre ${a} e ${b}. Para comparar, escreva "${id === POP ? 'população' : metrica.rotulo} de ${a} e ${b}".`, id === ESCOLAS ? [] : noLugar);
      }
      // "Em Boa Viagem, Recife" pode ser um bairro e a cidade dele, ou duas cidades.
      if (id === ESCOLAS && l.lugares.length === 2 && !l.lugares.every((x) => x.uf)) {
        const [a, b] = l.lugares;
        const meio = l.palavras.slice(a.i + a.k, b.i + 1);
        const tem = (expressao) => l.palavras.some((p) => expressao.test(p.t));
        const pedeComparacao = tem(/^(?:compar|diferenca|amb[oa]s$|cada$|cidades$|municipios$)/) || (tem(/^(?:qual|quais|quem)$/) && tem(/^(?:mais|menos|maior|menor)$/));
        if (!pedeComparacao && SO_LUGAR.test(meio.slice(0, -1).map((p) => p.t).join(' ')) && !meio.some((p) => /[;&]/.test(p.antes))) {
          return duvida('homonimo', `${a.escrito} e ${b.escrito} são dois municípios para comparar? A consulta não separa as escolas por bairro. Escreva "compare" ou diga só um município.`,
            [codigosCertos, ...codigosCertos.map((codigo) => [codigo])].filter((codigos) => codigos.length).map((codigos) => opcao(codigos, quando)));
        }
      }

      // ---- onde
      if (!l.lugares.length) {
        if (!c.populacao && !c.pib && !c.economia && !c.ppm && !c.rebanho && !c.escolas && !l.tempo.pontos.length && !c.evolucao && !c.crescimento && !c.sem_municipio) return recusa('nao_entendida', `Não entendi o que você quer saber. ${exemplo}`);
        return duvida('falta_municipio', `De qual município? ${exemplo}`);
      }
      const errada = l.lugares.find((x) => x.uf && x.uf.errada);
      if (errada) {
        if (errada.uf.conflito) return duvida('homonimo', `A UF e o gentílico não coincidem. Qual é o estado de ${errada.escrito}?`);
        return recusa('municipio_desconhecido', `Não há ${errada.escrito} em ${errada.uf.uf}. ${errada.candidatos.length === 1 ? 'Há este:' : 'Há estes:'}`,
          l.lugares.length === 1 ? errada.candidatos.map((m) => opcao([m.codigo], quando)) : []);
      }
      if (c.formatoTabela) return duvida('grafico', 'Você quer uma tabela ou um gráfico? A tabela tem formato fixo.');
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
      // Em uma enumeração, conferir apenas a quantidade de barras pode trocar um
      // ano sem estimativa por outro, intermediário, que não foi pedido.
      const enumerados = !l.tempo.n && !l.tempo.aberto && pontos.length > 1 && !pontas.some(({ i }, j) => {
        if (!j) return false;
        const anterior = pontas[j - 1].i;
        const antes = l.palavras.slice(Math.max(0, anterior - 5), anterior).map((p) => p.t).join(' ');
        const entre = /(?:^| )entre(?: (?:o|os|ano|anos|de))*$/.test(antes);
        const ligacao = l.palavras.slice(anterior + 1, i).map((p) => p.t).join(' ');
        return (entre && /^e(?: |$)/.test(ligacao)) || /^(?:a|ao|ate)(?: |$)/.test(ligacao)
          || (i === anterior + 1 && /[-–—]/.test(l.palavras[i].antes));
      });
      if (enumerados && pontos.some(({ ano }) => ano != null && !coletados.includes(ano))) {
        return recusa('ano_sem_estimativa', 'Não há dados para pelo menos um dos anos indicados.');
      }
      // Cada linha representa um município. As barras separam também os anos com dados.
      if (c.grafico?.some((g) => g.quantidade && combinacoes.some((comb) => g.quantidade !== comb.length
          * (g.detalhe === 'linha' ? 1 : coletados.filter((ano) => ano >= quando.de && ano <= quando.ate).length)))) {
        return duvida('grafico', 'A quantidade pedida não coincide com os municípios e anos disponíveis. Qual gráfico você quer ver?');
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
        explicacao: `Entendi: ${PIB.includes(id) ? metrica.rotulo : metrica.rotulo.toLowerCase()} de ${juntar(lidos)}, ${quando.de === quando.ate ? `em ${quando.de}` : `de ${quando.de} a ${quando.ate}`}${semAno ? ', o ano mais recente, porque a pergunta não diz outro' : ''}.${PPM.includes(id) ? ' O efetivo é contado em cabeças em 31 de dezembro.' : ''}${id === ESCOLAS ? ' Conta as escolas com pelo menos uma matrícula no Censo Escolar do ano.' : ''}` };
    };
    return { interpretar };
  };

  return { preparar };
})();

if (typeof module !== 'undefined') module.exports = Pergunta;
