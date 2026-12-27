[Índice do plano](../plano.md)

## Privacidade e supressão

O site publica só agregados. Contagens de 1 a 4 não são publicadas, e toda célula oculta aparece do mesmo jeito, sem motivo nem intervalo; zero é mostrado como zero. A regra fica explicada no painel "Fonte e método".

**A regra tem quatro camadas, e cada uma existe porque a anterior deixou passar algo medido:**

1. **Por métrica.** A célula fica oculta quando as AIHs **ou** as internações estão entre 1 e 4. Decidir só pelas AIHs deixava 2.225 células visíveis com 1 a 4 internações nas 14 tabelas publicáveis, e 720 no fluxo por ano. As AIHs não são publicadas: a diferença entre as duas medidas seria outra contagem pequena.
2. **Complementar, por tabela.** Oculta também o menor valor visível em cada linha marginal que permitiria deduzir: uma só célula oculta com margem visível, ou ocultas somando menos que 5. Isso vale inclusive para o município somado dentro da UF.
3. **Por família, entre tabelas.** Uma célula oculta na tabela-mãe esconde todas as filhas da mesma chave, e a única filha de uma mãe visível não serve de complementar, porque seu valor já é público. Um trimestre herda a ocultação de qualquer mês dele. Faixas etárias precisam ser aninhadas: as de 5 grupos cabem nas de 12, para não permitir subtração.
4. **Teste de dedução.** Age como quem tenta deduzir: parte do que é visível e usa as margens publicadas em cadeia. **Sem família, 113 contagens de 1 a 4 eram dedutíveis; com família e só as margens declaradas, zero.** Se todas as margens fossem publicadas (UF x categoria, por exemplo), sobrariam 157 em hospital x mês x caráter, por isso elas não são publicadas.

**Critério para publicar um cruzamento:** no máximo 5% das internações e 50% das células ocultas, e zero no teste de dedução com as margens declaradas. Tabelas de cauda longa, como fluxo entre municípios, podem passar com recorte (os maiores valores e "demais").

### Teste de dedução da F1b

Medido em 08/11/2026, com as 27 UFs, nos seis anos da alta de 2021 a 2026 (2026 até julho), na versão dos arquivos de 16/10/2026. Scripts no pipeline: `deducao.py`, `sih_deducao.py`, `supressao.py`.

**O ataque ficou mais forte que o da Etapa 0.** Em vez de usar só as margens declaradas, ele parte de tudo o que é publicado (os 14 cruzamentos e as margens de UF e do Brasil) e de toda soma que se pode montar com isso: trimestre por faixa etária, UF por sexo, município por trimestre, e assim por diante, 82 tabelas por ano, das quais 64 ninguém publica. Cada célula ganha um intervalo do que pode valer, e o ataque aperta os intervalos pelas somas, em cadeia, até nada mudar. Uma contagem é revelada quando o intervalo vira um ponto entre 1 e 4. O teste confere que o valor verdadeiro nunca sai do intervalo.

**O motivo da célula oculta, se publicado, entrega quase tudo.** Com o motivo público, a pequena entre 0 e 4 (0 porque a regra também oculta pelas AIHs) e a complementar fora de 1 a 4, a supressão da Etapa 0 deixou 4.365 contagens reveladas em 2025, quase todas em residência x trimestre x capítulo e residência x mês x faixa etária, e 10.078 estreitadas a dois valores possíveis. O reforço descrito abaixo baixou para cerca de 365 e empacou, depois de 10 rodadas e 1,6 ponto percentual a mais de células ocultas. Sem o motivo, quem lê só sabe que a célula está oculta, e a mesma supressão revelou 1. **Decidido em 08/11/2026: o motivo por célula não é publicado**, e toda célula oculta aparece do mesmo jeito, sem texto que diga o intervalo dela. A regra continua explicada no painel "Fonte e método". Está em `supressao.motivo_por_celula: false` no catálogo.

**Reforço guiado pelo teste.** Quando o ataque revela algo, as células ocultas que ficaram exatas e as que compõem uma soma revelada estão expostas, e cada margem que contém uma delas perde a menor célula visível. Uma soma não publicada costuma sair de um total menos as vizinhas exatas, como o trimestre de um município: o total da UF no trimestre, que sai das margens mensais publicadas, menos os trimestres dos outros municípios. Nesse caso o reforço oculta um retângulo: um mês do mesmo trimestre e um de outro trimestre num município vizinho, para que as quatro somas deixem de ser exatas. Repete até o teste dar zero.

**A complementar protege só as margens conhecidas.** Antes, ela tratava como conhecida toda soma de uma coluna, inclusive as que só saem da própria tabela, como eletivo mais outros num hospital e mês. Agora protege as publicadas e as que dá para calcular a partir de outra tabela publicada, e o teste com o reforço cobre o resto. Nos três anos medidos dos dois jeitos (2021, 2025, 2026), os dois passam no teste, e as margens conhecidas ocultam de 10% a 12% menos células. É `supressao.margens_complementar: conhecidas`.

| Ano da alta | Internações | Reveladas antes do reforço | Rodadas | Teste depois do reforço |
|---|---:|---:|---:|---|
| 2021 | 11.559.233 | 106 | 1 | zero |
| 2022 | 12.363.273 | 96 | 1 | zero |
| 2023 | 13.229.794 | 113 | 1 | zero |
| 2024 | 14.029.372 | 82 | 1 | zero |
| 2025 | 14.546.743 | 0 | 0 | zero |
| 2026, até julho | 7.899.844 | 0 | 0 | zero |

Refeito em 08/11/2026 com as regras decididas, numa execução local do pipeline sobre a mesma versão dos arquivos ([`sih_local_f1b.json`](../medicoes/resultados/sih_local_f1b.json)). O teste vê o que a tela mostra: sem motivo, com os meses preliminares em múltiplo de 5 e, em cada ano, só os cruzamentos que passaram no critério. Com os valores exatos, 2025 revelava 55 e 2026, 1.100, em 3 rodadas; arredondados, nenhum dos dois precisa de reforço. Em 2021, 108 viraram 106 porque dois cruzamentos saíram do ano.

Óbitos, com máscara própria no total anual por município, deram zero em todos os anos, sem reforço.

**O que passa do critério de publicação.** Decidido em 08/11/2026: o cruzamento que reprova não é publicado naquele ano, a página diz por quê, e o que depende dele (filha ou trimestre) sai junto. O critério está em `supressao.criterio_publicacao`, e a supressão e o teste são refeitos sem o que saiu. **Num ano aberto, o que é publicado fica fixo** da primeira publicação daquele ano até ele fechar, sem refazer o critério a cada mês (decidido em 08/11/2026, `versoes.situacao_fixa_no_ano_aberto`): sem isso, o trimestre por capítulo de 2026 apareceria e sumiria de uma versão para a outra. A única exceção é o teste de dedução revelar algo com um cruzamento, que sempre o tira. Na execução de 08/11/2026: em 2021, saem residência x mês x urgência (6,7% das internações ocultas) e hospital x mês x caráter (5,1%); em 2026, residência x trimestre x capítulo (7,6% das internações e 50,5% das células). De 2022 a 2025, todos passam.

**Trimestre só com os três meses na base.** O trimestre que ainda não terminou fica fora do arquivo. A supressão o trata como publicado, porque o ano menos os trimestres completos o devolve, e ele nunca serve de complementar. Mesmo sem o terceiro trimestre, que em 2026 só tinha julho, residência x trimestre x capítulo reprova: 7,6% das internações e 50,5% das células, contra 7,9% e 52,9% com ele.

**Os dois de sexo de 2026 passaram.** Antes, residência x mês x sexo ocultava 6,3% das internações, e residência x ano x faixa x sexo, 5,1%; agora, 4,77% e 0,83%. A categoria não foi retirada, porque o total de outra tabela a devolveria por subtração. A mudança veio do arredondamento: com o teste vendo os preliminares em múltiplo de 5, 2026 não precisa mais de rodada de reforço, e eram as rodadas que ocultavam masculino ou feminino nas linhas com o sexo 4. Mês x sexo ficou perto do limite e pode reprovar numa versão seguinte.

### SIH, Brasil, 2025

A coluna "Internações ocultas" mede internações, não AIHs. Percentuais com todas as margens consideradas na complementar.

| Cruzamento | Linhas | Células ocultas | Internações ocultas | Parquet | Situação |
|---|---:|---:|---:|---:|---|
| Residência x ano | 5.570 | 0,0% | 0,00% | 0,06 MB | Publicar |
| Hospital x ano | 3.145 | 0,1% | 0,00% | 0,04 MB | Publicar |
| Residência x mês | 66.828 | 0,7% | 0,02% | 0,55 MB | Publicar |
| Hospital x mês | 36.862 | 4,0% | 0,05% | 0,31 MB | Publicar |
| Residência x mês x sexo | 133.505 | 6,5% | 0,39% | 0,97 MB | Publicar |
| Residência x ano x capítulo CID | 106.957 | 16,3% | 0,37% | 0,77 MB | Publicar |
| Residência x ano x cor/raça | 22.483 | 25,7% | 0,72% | 0,17 MB | Publicar |
| Residência x ano x faixa etária (12) x sexo | 131.936 | 16,0% | 0,85% | 0,89 MB | Publicar |
| Hospital x ano x especialidade | 10.984 | 11,0% | 0,70% | 0,10 MB | Publicar |
| Hospital x trimestre x capítulo CID | 171.984 | 35,4% | 1,50% | 0,98 MB | Publicar |
| Residência x mês x urgência ou não | 133.018 | 13,4% | 1,60% | 0,92 MB | Publicar |
| Residência x mês x faixa etária (5) | 326.761 | 23,6% | 2,05% | 1,88 MB | Publicar |
| Residência x trimestre x capítulo CID | 380.845 | 38,5% | 2,95% | 1,93 MB | Publicar |
| Hospital x mês x caráter | 58.540 | 13,9% | 4,53% | 0,45 MB | Publicar, sem margem anual por caráter |
| Fluxo residência → hospital x ano | 117.068 | 61,1% | 2,75% | 0,62 MB | Com recorte |
| Hospital x mês x especialidade | 116.828 | 26,3% | 2,55% | 0,75 MB | Fora da v1: 37 valores dedutíveis pelo total anual |
| Hospital x mês x capítulo CID | 429.330 | 44,6% | 3,23% | 2,02 MB | Fora da v1: redundante com o trimestre, e soma com ele permite subtrair |
| Estabelecimento x mês | 55.870 | 5,8% | 1,07% | 0,48 MB | Fora da v1 |
| Estabelecimento x ano x capítulo CID | 70.323 | 24,7% | 4,06% | 0,53 MB | Fora da v1 |
| Residência x mês x capítulo CID | 942.679 | 54,1% | 7,75% | 3,61 MB | **Não** |
| Residência x mês x caráter (3 grupos) | 142.840 | 23,3% | 8,06% | 0,91 MB | **Não** |
| Fluxo residência → hospital x mês | 524.048 | 67,0% | 9,50% | 1,90 MB | **Não** |
| Residência x ano x procedimento | 1.217.371 | 71,5% | 10,55% | 4,31 MB | **Não** |
| Residência x ano x categoria CID (3 dígitos) | 1.485.310 | 73,1% | 13,24% | 5,09 MB | **Não** |
| Residência x ano x capítulo x faixa (5) x sexo | 678.619 | 68,5% | 21,87% | 2,08 MB | **Não** |
| Residência x mês x categoria CID | 4.612.115 | 88,8% | 44,09% | 12,16 MB | **Não** |
| Residência x mês x capítulo x faixa (5) x sexo | 3.296.997 | 92,3% | 54,42% | 5,44 MB | **Não** |

As 15 tabelas publicáveis somam **10,64 MB por ano** nestes arquivos nacionais com zstd; com os totais anuais de óbitos, 10,7 MB. No formato escolhido, por UF e sem compressão, são 22,9 MB, ou 11,9 MB em transferência com gzip. **Na F1b, com cada cruzamento levando só as métricas do catálogo** (dias e valor nas tabelas de município por ano e por mês; nas outras, só internações), são de 6,9 a 7,3 MB por ano completo, 3,8 a 3,9 MB com gzip, e o maior arquivo, residência x mês de MG, tem 170 KB ([`particoes_f1b.json`](../medicoes/resultados/particoes_f1b.json)). Com dias e valor em todas as tabelas, como na Etapa 0, seriam 20 a 22 MB. Juntar categorias raras ajuda muito: "caráter" com 3 grupos oculta 8,06%, porque a complementar acaba caindo em células grandes; com "urgência ou não", 1,60%.

**A média nacional esconde as cidades pequenas.** O critério acima olha o país inteiro. Por faixa de população (células ocultas / internações ocultas):

| Cruzamento | Até 5 mil (1.286) | 5 a 20 mil (2.530) | 20 a 100 mil (1.417) | 100 a 500 mil (289) | Mais de 500 mil (49) |
|---|---:|---:|---:|---:|---:|
| Residência x mês | 2,8% / 0,61% | 0,2% / 0,02% | 0% / 0% | 0% / 0% | 0% / 0% |
| Residência x mês x sexo | 22,4% / 10,56% | 2,9% / 0,74% | 0,1% / 0,02% | 0% / 0% | 0% / 0% |
| Residência x ano x capítulo CID | 31,5% / 4,67% | 16,6% / 1,08% | 6,6% / 0,22% | 1,6% / 0,04% | 2,4% / 0,03% |
| Residência x mês x urgência ou não | 36,8% / 24,09% | 10,5% / 5,56% | 0,9% / 0,39% | 0% / 0% | 0% / 0% |
| Residência x ano x faixa etária (12) x sexo | 41,4% / 15,59% | 14,6% / 2,79% | 0,4% / 0,04% | 0% / 0% | 0% / 0% |
| Residência x mês x faixa etária (5) | 60,4% / 33,58% | 21,7% / 6,89% | 1,8% / 0,37% | 0,1% / 0,01% | 0% / 0% |
| Residência x trimestre x capítulo CID | 65,9% / 31,69% | 43,2% / 9,24% | 20,8% / 1,84% | 7,6% / 0,41% | 3,4% / 0,17% |
| Hospital x trimestre x capítulo CID | 72,6% / 27,01% | 50,1% / 9,65% | 28,7% / 2,26% | 13,1% / 0,46% | 4,8% / 0,20% |

Por isso, cada página começa pelo menor nível de detalhe que funciona naquele município: se metade ou mais dos meses vier oculta, ela abre no ano e oferece o detalhe depois. Sem isso, 68,5% dos municípios, os de até 20 mil habitantes, veriam gráficos cheios de lacunas.

### Óbitos

O caminho anterior, de só trocar 1 a 4 por nulo, não protegia: entre as tabelas por residência, o valor exato era dedutível em 9 casos, e em hospital x ano x especialidade 816 de 3.145 municípios tinham uma única célula nula, que um total publicado revelaria. Foram medidas duas saídas:

| | A: por categoria, com complementar própria | B: só o total anual por município |
|---|---|---|
| Células com óbito oculto | 30,4% a 62,4%, conforme a tabela | 2,6% por residência (144 de 5.570); 11,6% por hospital (364 de 3.145) |
| Óbitos ocultos | 7,1% a 19,5% | 0,07% por residência; 0,15% por hospital |
| Cidades de até 5 mil | 29,7% a 97,5% dos óbitos ocultos | 115 de 1.286 municípios ocultos, por residência |
| Municípios com ao menos metade dos capítulos visível | 11 de 1.284 até 5 mil; 49 de 49 acima de 500 mil | Não se aplica |
| "Sobreviventes" de 1 a 4 deduzíveis | Casos nas tabelas de capítulo, faixa e especialidade | 0 |
| Tamanho | Coluna a mais em cada tabela | 0,05 MB por ano |

**Decisão: opção B na v1.** O total anual responde à pergunta principal em quase todos os municípios, com uma fração do risco. A opção A só serve bem a cidades grandes e multiplica as margens a defender. A taxa de mortalidade segue a mesma máscara do numerador. Por mês, nem o total: 49,2% das células têm de 1 a 4 óbitos e ficariam ocultas antes de qualquer complementar, e só 793 municípios teriam a série inteira.

### Comparação entre versões

A republicação mensal também permite subtrair. Medido em SP, entre setembro e outubro de 2026, por mês da alta: **77 pares visíveis nas duas versões mudaram de 1 a 4 internações por residência (em 56 municípios), e 7 por hospital.** Quem guardar as duas versões descobre essa contagem pequena, ainda que sem detalhe de categoria.

O teste de dedução da F1 inclui essa comparação, sobre o site publicado e a versão candidata, em todos os cruzamentos. **Decidido em 08/11/2026:** os meses preliminares saem arredondados para múltiplo de 5, com o valor exato só quando o mês fecha, o que também combina com a natureza provisória do dado. Cada valor arredondado aparece marcado como preliminar e arredondado no gráfico, na tabela e no CSV, e as taxas usam o valor arredondado (`bases.sih.preliminares` no catálogo).

**Medido na F1b, em 08/11/2026** ([`versoes_f1b.json`](../medicoes/resultados/versoes_f1b.json)). Como nada do SIH foi publicado, a versão "publicada" foi montada de dois jeitos, sempre com as 27 UFs e a supressão final (sem motivo por célula, reforço com o limite de rodadas do catálogo; as 16 versões montadas chegaram a zero no teste):
- **Par real:** SP com os arquivos de setembro de 2026 (2509 a 2607, guardados no projeto de origem) contra os de outubro. As outras UFs entram iguais nas duas versões, porque só SP tem as duas guardadas.
- **Pares simulados:** a versão com a última competência L contra a com L−1, para L de 2604 a 2607, tirando as AIHs das competências que ainda não teriam saído. Mede o processamento tardio, que é a maior parte do que muda de um mês para o outro, e deixa de fora as correções de republicação.

Quem guarda as duas versões conhece a diferença onde as duas são exatas e pode deduzir mais pelas mesmas somas, porque a diferença também respeita todas as arestas (`deducao.diferencas`). Diferença exata de 1 a 4, em módulo, conta como revelada.

| Par | Ano | Meses preliminares | Exato: diferenças de 1 a 4 | Em tabelas publicadas | Múltiplo de 5 | Múltiplo de 10 |
|---|---|---:|---:|---:|---:|---:|
| Real, SP setembro x outubro | 2025 | 9 | 62 | 31 | 0 | 0 |
| Real, SP setembro x outubro | 2026 | 8 | 2.193 | 1.342 | 0 | 0 |
| Simulado, 2603 x 2604 | 2025 | 12 | 19.452 | 9.999 | 0 | 0 |
| Simulado, 2603 x 2604 | 2026 | 4 | 126.513 | 109.476 | 0 | 0 |
| Simulado, 2604 x 2605 | 2025 | 12 | 5.830 | 2.837 | 0 | 0 |
| Simulado, 2604 x 2605 | 2026 | 5 | 156.150 | 127.927 | 0 | 0 |
| Simulado, 2605 x 2606 | 2026 | 6 | 184.910 | 149.020 | 0 | 0 |
| Simulado, 2606 x 2607 | 2026 | 7 | 194.045 | 158.632 | 0 | 0 |

Todas as diferenças reveladas vêm direto de duas células exatas; a cadeia não acrescentou nenhuma. As que mais aparecem são residência x ano x faixa x sexo, residência x ano x capítulo e residência x mês x faixa etária: o processamento tardio de uma competência traz poucas AIHs por município e categoria. **Com os valores exatos, toda atualização mensal revela milhares de grupos de 1 a 4 internações.**

**O custo do arredondamento.** Arredonda-se toda célula visível de período que contém mês preliminar: o mês, o trimestre dele e, nas tabelas anuais, o ano aberto inteiro, porque um total anual exato entregaria a soma dos meses arredondados. Ocultas continuam ocultas, e zero continua zero. Com a janela de 12 competências e a defasagem de 5 meses, um mês fica preliminar por 17 meses, então em novembro de 2026 isso alcança 80,4% das células visíveis de 2025 e todas as de 2026.

| | Múltiplo de 5 | Múltiplo de 10 |
|---|---:|---:|
| Erro médio por célula | 1,17 a 1,18 internação | 2,53 a 2,57 internações |
| Células com erro acima de 10% | 19,5% a 23,4% | 37,5% a 42,9% |
| Células com erro acima de 20% | 5,8% a 7,3% | 19,8% a 24,4% |
| Diferenças de 1 a 4 reveladas entre versões | 0 | 0 |
| Contagens reveladas dentro de cada versão | 0 | 0 |

Faixas dos 8 pares acima, sobre as células arredondadas da versão mais nova.

**Transição de fechamento e três versões, com a regra decidida** ([`versoes_transicao_f1b.json`](../medicoes/resultados/versoes_transicao_f1b.json), `medir_versoes_transicao.py`). Quem guarda as versões ataca todas juntas: cada uma como a tela mostra, e as células de período já fechado na mais nova iguais nas duas, porque nenhum arquivo com altas daquele período foi republicado entre elas (`deducao.atacar_juntos`). Em três versões, também d(1,3) = d(1,2) + d(2,3) (`deducao.diferencas_em_sequencia`).

| Versões | O que fecha | Teste de cada uma | Todas juntas | Diferenças de 1 a 4 |
|---|---|---|---:|---:|
| SP, setembro x outubro, 2025 | março de 2025 e o 1º trimestre | 0 e 0 | 0 | 0 |
| SP, setembro x outubro, 2026 | nada | 0 e 0 | 0 | 0 |
| Simuladas, 2605, 2606 e 2607, ano 2025 | janeiro, depois fevereiro de 2025 | 0, 0 e 0 | 0 | 0 nos três pares |
| Simuladas, 2605, 2606 e 2607, ano 2026 | nada | 0, 0 e 0 | 0 | 0 nos três pares |
| Simuladas, 2604 e 2605, ano 2024 | dezembro e o ano inteiro | 0 e 0 | **18 sem herança; 0 com herança** | 0 |

**Quando o ano fecha, as duas versões juntas revelavam 18 contagens.** Com dezembro fechado, as tabelas do ano passam de arredondadas a exatas, a supressão é refeita e escolhe outras complementares. Quem guardou a versão anterior cruza os dois padrões: a célula que estava oculta e agora aparece entrega o que ela protegia, e a que estava exata e agora some não protege nada. Foram 11 em residência x mês x faixa etária e 7 em tabelas de hospital, em cada versão. **Por isso, nas células de período fechado, a versão nova herda o padrão da anterior** (`sih.fixas_da_anterior`): a oculta continua oculta, e a visível e exata não pode virar complementar; a que estava arredondada pode ser ocultada. Com a herança, a versão de 2605 precisou de 3 rodadas de reforço, e o ataque conjunto deu zero. Nos outros grupos, que já davam zero, nada mudou. O comando `sih` recebe a versão publicada antes e só lê dela o que foi publicado: desde 10/11/2026, a superfície (`--no-ar`, pela consulta ao site, ou `--anterior`, um arquivo de superfície ou uma pasta de partições escolhidos à mão). A herança vale, então, só para os cruzamentos que a página mostrou.

**Decidido em 08/11/2026:** a herança é regra (`versoes.herdar_padrao_fechado`), e o ataque conjunto com a versão no ar é obrigatório antes de toda publicação (`versoes.ataque_conjunto_obrigatorio`). Se ele não rodar, se revelar alguma contagem, ou se a versão no ar não puder ser lida ou não bater com a situação dela, nada é publicado e o site anterior fica no ar. A leitura e a conferência da versão anterior param o pipeline. A herança supõe o mesmo k nas duas versões: subir o k depois de publicar deixa sem proteção as contagens iguais ao k antigo, que já foram mostradas, e o pipeline bloqueia; ver [Mudança de regra no runner](ci-e-historico.md#mudança-de-regra-no-runner).

**O ataque conjunto é uma etapa do pipeline** (`sih_versoes.py`), entre a supressão do ano e a gravação da partição. Tem duas metades, para que o motor possa ser trocado. A primeira descreve o problema sem dizer como resolvê-lo: as células de cada tabela alinhadas nas mesmas chaves, o intervalo que cada versão deixa ver em cada uma, as somas que ligam as tabelas e as células que valem o mesmo nas duas versões, porque o período já tinha fechado. As duas versões entram só com a superfície: a versão no ar, lida do arquivo publicado com o site; a candidata, montada das mesmas tabelas que vão para a página. Os nós que ninguém publica (UF, Brasil, trimestre, faixa de 5 grupos, e assim por diante) entram como incógnitas ligadas pelas somas. A segunda metade é o motor, que recebe esse problema e devolve quantas contagens de 1 a 4 ficam exatas em cada versão e quantas diferenças exatas de 1 a 4 aparecem entre elas. **São dois motores, e os dois precisam dar zero** (decidido em 10/11/2026, `versoes.motores`): o de intervalos, o mesmo da medição, e um por programação linear; ver [Motor por programação linear](#motor-por-programação-linear). Motor que não roda, por falta da dependência ou porque não termina, conta contra a publicação. A etapa roda em internações e em óbitos, em cada ano que a versão no ar tem. Se revelar algo, se a versão no ar não puder ser lida, ou se as duas versões não fecharem entre si, o ano não vira partição e o comando termina com erro.

**Ciclo simulado no build local, em 10/11/2026** ([`ciclo_publicacao_f1b.json`](../medicoes/resultados/ciclo_publicacao_f1b.json), `simular_ciclo_sih.py`), com as 27 UFs e os anos de 2021 a 2026, pelo próprio pipeline. Foi feito antes da decisão sobre a superfície, com a versão no ar em Release e o ataque sobre as partições e as margens, um ataque com mais tabelas que o de hoje:

| Cenário | O que acontece | Teste de cada ano | Ataque conjunto | Partições gravadas |
|---|---|---|---|---|
| Primeira publicação, última competência 2604 | Nenhuma versão no ar | zero nos 6 anos | não se aplica | 6 de 6 |
| Release | Cada ano empacotado, baixado pela consulta e conferido | | | 2.241 arquivos conferidos por SHA-256, 41,0 MB |
| Versão seguinte, 2605, com a versão no ar | Dezembro de 2024 fecha; herança do padrão | zero nos 6 anos | zero nos 6 anos, em internações e óbitos | 6 de 6 |
| A mesma, sem a herança | O fechamento de 2024 cruza dois padrões | zero nos 6 anos | **2024: 18 contagens reveladas em cada versão**; zero nos outros 5 | 5 de 6: 2024 fica sem partição |
| Primeira publicação sem o reforço, anos 2021 e 2025 | O teste de 2021 revela 106 contagens | 2021 reprova; 2025 zero | não se aplica | 1 de 2: 2021 fica sem partição |
| Versão no ar com um byte trocado | A leitura para | | | nenhuma |

Em cada cenário, o script confere a pasta: há pasta do ano se, e só se, ele passou em tudo, e cada pasta bate com a situação dela, arquivo por arquivo. As 18 contagens de 2024 sem herança são as mesmas da medição de 08/11/2026, agora achadas pela etapa do pipeline a partir das partições publicadas, e não dos dados sem supressão. Com a versão no ar, o ataque conjunto leva de 12 a 33 s por ano, e a versão inteira, 362 s, contra 193 s da primeira. Um ano reprovado basta para a versão inteira não ser publicável: os outros anos ficam na pasta de trabalho, e o comando sai com erro.

**O que o ataque conjunto supõe, e não foi medido.** As células de período fechado na candidata valem o mesmo nas duas versões. Isso vale entre duas listagens seguidas do FTP. Se uma publicação pular um mês, a competência que saiu da janela nesse intervalo ainda pode ter mudado depois da versão no ar; nesse caso a suposição é mais forte que a realidade, e o efeito possível é a etapa parar com "as versões não fecham entre si", não deixar passar.

### Motor por programação linear

**Por que um segundo motor.** O motor por intervalos aperta uma soma de cada vez, em cadeia, e não alcança o que só sai de várias somas ao mesmo tempo. O caso que a auditoria independente de 08/11/2026 usou: quatro células ocultas, as três partições delas em pares (cada par soma 6) e o total 12, tudo visível. Só há uma solução, as quatro valem 3, mas cada soma sozinha deixa cada célula entre 0 e 6. O motor por intervalos revela 0; o por programação linear, 4. O caso é teste do pipeline (`test_quatro_contagens_de_3_so_a_programacao_linear_acha`). **Decidido em 10/11/2026: os dois rodam no ataque conjunto, e os dois precisam dar zero** (`versoes.motores`).

**Como funciona** (`deducao_lp.py`). O mesmo Problema do motor por intervalos vira um programa linear: cada célula de cada versão é uma variável no intervalo que a tela deixa ver (o valor exato, a meia base do arredondado, de 0 ao infinito na oculta e na soma que ninguém publica), cada aresta é uma igualdade, e a célula que vale o mesmo nas duas versões é uma variável só. Uma contagem está revelada quando o mínimo e o máximo, arredondados para dentro, coincidem num inteiro de 1 a 4; uma diferença entre versões, quando fica exata entre 1 e 4 em módulo. É a regra da auditoria independente. Resolver o mínimo e o máximo de cada célula levaria dias no Brasil inteiro, então o motor descarta antes, com poucos pontos viáveis, o que já se mostra não revelado: um ponto com a célula em 0, em 5 ou mais, ou dois pontos com ela em inteiros diferentes. As versões só se ligam pelas células comuns: cada ponto sai de uma versão resolvida sozinha e da outra com as comuns presas no valor da primeira, e por isso é viável no conjunto. Os objetivos empurram as candidatas para baixo, para cima e, em pares, para uma direção sorteada e para a oposta (semente fixa). O que sobra é conferido célula a célula, do mais barato ao mais caro, e só um conjunto que contém o verdadeiro declara revelação. Célula que nem a versão inteira decide, além de um limite, ou resolução que não termina, conta como inconclusiva, e inconclusiva conta contra a publicação. Antes de responder, o motor confere que o valor verdadeiro da candidata, que o pipeline tem, cabe no Problema; se não couber, ele para. HiGHS pelo `scipy` 1.18.1, em `requirements-sih.txt`, o do workflow do SIH e dos testes, não o do site.

**Limite.** A relaxação é contínua: quando o intervalo contínuo não fixa um inteiro, o motor não conclui nada, ainda que só uma solução inteira exista. A auditoria independente tem o mesmo limite.

**Medido em 11/11/2026** ([`motor_lp_f1b.json`](../medicoes/resultados/motor_lp_f1b.json), `medir_motor_lp.py`), nas 27 UFs, ano da alta de 2025, com os 459 arquivos do FTP das competências 2501 a 2605 baixados em 10/11/2026. Duas versões do próprio pipeline: A com a última competência 2607, sem versão no ar; B com 2608 e a superfície de A como versão no ar (março de 2025 fecha entre elas). Nesta máquina (Ryzen 7 5700X3D, 32 GB), cada resolução do HiGHS num núcleo:

| Ataque, internações, 2025 | Variáveis livres | Igualdades | Células conferidas | Intervalos | Programação linear | Revelado |
|---|---:|---:|---:|---:|---:|---:|
| Uma versão (a superfície de B) | 484.478 | 237.551 | 216.966 | 0,4 s | 68 s | 0 nos dois |
| Duas versões juntas (o ataque conjunto de B, no pipeline) | 963.201 | 475.102 | 935.048, com as diferenças | 1,2 s | 742 s | 0 nos dois |

Em óbitos, que a página só mostra no total anual por residência, os dois motores levam menos de 0,1 s. A versão B inteira levou 766 s, 746 deles no ataque conjunto. As superfícies de A e B têm 530.447 e 536.629 bytes (314.881 células, num ano com o detalhe).

**O que isso diz e o que não diz.** 2025 é o caso pesado: quase todas as células estão arredondadas, então quase todas são variáveis. Os anos fechados têm quase tudo exato e devem ser bem mais leves, e 2026, aberto, deve pesar como 2025. Medido no runner em 12/11/2026 ([SIH no runner](ci-e-historico.md#sih-no-runner)): 2025 em 554 e 570 s, 2026 em 247 s, e os anos fechados em até 0,4 s, quando as duas versões são iguais neles. O primeiro caminho, que resolvia o programa inteiro a cada ponto, levava cerca de 200 s por resolução com as duas versões e deixava 41 mil candidatas depois de dois pontos; foi abandonado.

Nas simuladas de 2026, residência x trimestre x capítulo passa no critério com a última competência 2606 e reprova com 2605 e 2607. Publicado assim, ele apareceria e sumiria de um mês para o outro. O ataque conjunto conta com isso e deu zero.

**Quanto um mês ainda muda depois de 6, 9 e 12 meses.** Só medição, sem mudar regra ([`mudanca_tardia_f1b.json`](../medicoes/resultados/mudanca_tardia_f1b.json), `medir_mudanca_tardia.py`). São duas leituras, com dados diferentes:
- **Depois do fechamento.** Fechado, um mês só muda se o DATASUS regravar uma competência que já saiu da janela. Pela data de modificação na listagem do FTP, nas 27 UFs, nenhum mês de 2021 em diante mudou depois de fechar: em cada UF, 45 meses estão fechados há 6 meses ou mais, 42 há 9 e 39 há 12, e em nenhum uma competência com altas dele foi regravada. Em SP, a última cópia na janela das competências 2501 a 2508, guardada no projeto de origem, é idêntica byte a byte à de hoje. Antes de 2021 houve regravações em lote (a mais recente, AC de setembro de 2009, em 22/05/2024), então o aviso para competência congelada que muda continua necessário.
- **Depois do próprio mês.** O processamento tardio acaba no 5º mês em todas as UFs, como garante o contrato: depois de 6, 9 e 12 meses, nada mais chega. No próprio mês da alta já estão de 20,0% (RR) a 82,8% (PE) das internações dele; três meses depois, de 98,0% (AL) a 100%. Depois do 5º mês, só a correção numa republicação muda o mês, e só SP tem duas versões guardadas: de setembro para outubro de 2026, o mês com 6 meses de idade (fevereiro de 2026) mudou em 13 municípios de residência, 8 deles por 1 a 4 internações, e o total subiu 424; os de 9 e 12 meses (novembro e agosto de 2025) não mudaram. Nas outras UFs, a correção depois do 5º mês só pode ser medida guardando versões.

### Novo CAGED, Brasil, 2025

**Base desta tabela: só o arquivo `MOV` de 2025.** Linhas, tamanhos e supressão dos cruzamentos não incluem `FOR` nem `EXC`, e a conferência com os ajustes, descrita em [Novo CAGED](fontes.md#fontes), é só do total nacional. Com os três arquivos, esses números podem mudar, e a F6 precisa medi-los de novo.

O problema é o mesmo, e maior. A regra anterior decidia só pelo total de movimentos e deixava de 7.390 a 225.434 células visíveis com admissões ou desligamentos de 1 a 4, conforme a tabela. Com a regra por métrica e a família:

| Cruzamento | Linhas | Células ocultas | Movimentos ocultos | Parquet | Situação |
|---|---:|---:|---:|---:|---|
| Município x mês | 65.721 | 19,0% | 0,19% | 0,30 MB | Publicar |
| Município x ano x seção de atividade | 70.903 | 38,0% | 0,31% | 0,31 MB | Publicar |
| Município x mês x sexo | 127.354 | 39,2% | 1,14% | 0,42 MB | Publicar |
| Município x ano x subclasse de atividade | 588.508 | 58,1% | 3,34% | 1,90 MB | Com recorte |
| Município x mês x faixa etária | 303.271 | 59,3% | 3,15% | 0,74 MB | Com recorte |
| Município x mês x grande grupo de ocupação | 441.539 | 59,9% | 2,75% | 1,01 MB | Com recorte |
| Município x mês x seção de atividade | 578.672 | 64,0% | 3,60% | 1,35 MB | Com recorte |
| Município x mês x instrução | 456.746 | 66,0% | 3,15% | 0,97 MB | Com recorte |
| Município x ano x ocupação | 994.623 | 72,8% | 5,18% | 2,56 MB | **Não** |
| Município x mês x divisão de atividade | 1.194.336 | 70,8% | 7,15% | 2,50 MB | **Não** |
| Município x ano x seção x sexo x faixa | 441.455 | 78,4% | 9,13% | 0,85 MB | **Não** |
| Município x mês x seção x sexo | 932.445 | 78,8% | 11,38% | 1,58 MB | **Não** |

A F6 mediu de novo, com os três arquivos, máscara por medida e o teste de dedução: é a seção seguinte, e vale no lugar desta tabela. Os cruzamentos por mês, que aqui aparecem como "Publicar", não foram refeitos.

### Novo CAGED, por município

Medido em 25/12/2026 com `MOV` + `FOR` − `EXC` e os dois motores ([`caged.json`](../medicoes/resultados/caged.json), `medir_caged.py`). Regras em `catalogo/caged.yaml`; a supressão e o ataque são os de `pipeline/caged.py`, pela montagem da educação. Quem lê conhece o total de cada UF e o do Brasil, no ano e em cada mês, porque o ministério os divulga.

**O saldo é a armadilha.** `saldo = admissões − desligamentos`: com ele e uma das medidas à vista, a outra sai por subtração. Células de município por ano e por mês, em cada política:

| Ano | Saldo sempre à vista: contagens que saem por subtração | Saldo à vista também onde as duas estão ocultas: deduzidas por intervalos | Saldo só com as duas à vista (a regra) |
|---|---:|---:|---:|
| 2021 | 10.397 | 690 | 0 |
| 2022 | 9.610 | 598 | 0 |
| 2023 | 9.079 | 677 | 0 |
| 2024 | 8.689 | 491 | 0 |

A do meio parece inofensiva, porque nenhuma das duas medidas está à vista. Mas o saldo amarra uma à outra, e o que as somas de uma estreitam passa para a outra. Por isso o ataque não supõe a regra: ele lê o arquivo pronto, faz a subtração onde ela cabe e, onde só o saldo aparece, põe a igualdade no sistema dos dois motores, com o ano e os meses, admissões e desligamentos, tudo junto.

**Máscara por medida.** Admissões e desligamentos são ocultados em separado. Uma máscara só, escondendo as duas onde uma é oculta, esconderia de 1,2 a 1,4 vez mais meses. O que fica oculto, sobre as células positivas, e a parte da medida que elas somam:

| Ano | Admissões, por ano | Desligamentos, por ano | Admissões, por mês | Desligamentos, por mês | Meses sem saldo |
|---|---:|---:|---:|---:|---:|
| 2021 | 1,35% | 2,12% | 15,76% / 0,119% | 18,20% / 0,152% | 23,66% |
| 2022 | 1,31% | 1,42% | 14,75% / 0,105% | 15,86% / 0,120% | 21,68% |
| 2023 | 1,46% | 1,53% | 14,66% / 0,102% | 15,06% / 0,110% | 20,87% |
| 2024 | 0,84% | 1,11% | 13,83% / 0,088% | 14,08% / 0,095% | 19,81% |
| 2025, preliminar, fora da tabela | 0,65% | 0,97% | 12,89% / 0,081% | 13,49% / 0,087% | 18,86% |

Os dois motores dão zero em todos, na supressão e de novo contra os arquivos prontos, sem supor desconhecido nenhum total público. Em 2024, 3.680 dos 5.570 municípios têm o saldo dos doze meses à vista, e 156, o de nenhum.

**Recortes: nenhum entra.** No total anual de cada município dividido por uma coluna. "Sem a informação" são os registros do país com município e sem a categoria:

| Recorte | Sem a informação, por ano | Células ocultas | Valor oculto | Totais públicos que teriam de ser supostos desconhecidos | Situação |
|---|---:|---:|---:|---:|---|
| Sexo | 0, 0, 151 e 238 | 6,2% a 8,8% | 0,03% a 13,1% | 0 em 2021 e 2022; 11 a 16 depois | **Não**: reprova em 2023 e 2024 |
| Escolaridade (4) | 32, 12, 156 e 239 | 15,8% a 18,9% | 0,10% a 4,6% | 0 a 24 | **Não**: reprova nos quatro |
| Setor (5) | 0, 81, 226 e 346 | 16,4% a 20,3% | 0,31% a 1,0% | 0 em 2021; 9 a 17 depois | **Não**: reprova em 2022, 2023 e 2024 |
| Faixa etária (7) | 1.295, 10.212, 916 e 431 | 21,4% a 25,1% | 0,35% a 1,9% | 0 a 22 | **Não**: reprova nos quatro |
| Seção da CNAE (21), só admissões de 2024 | 346 | 29,5% | 0,21% | 25 | **Não** |

É o problema do sexo ignorado nos óbitos. O registro sem a informação aparece de um em um, e o total do município menos as categorias conhecidas o entregaria. Quanto mais raro ele é, mais difícil é escondê-lo: em 2021 e 2022, sem nenhum, o sexo passa. O critério de valor e o de células não pegam a maioria desses casos: quem reprova é a exigência de que os totais de UF e do Brasil continuem supostos conhecidos. Juntar o "não identificado" a outra categoria faria a conta fechar, mas publicaria um número que a origem não diz.

**Fechado e preliminar.** O `FOR` acaba em 12 meses, mas o `EXC` não: dos valores de 2020 a 2024 na planilha do ministério, 8.271 mudaram entre dezembro de 2025 e outubro de 2026, 7.618 deles por 1 a 4. Com o ano sempre atualizado, quem guardasse duas versões veria essas diferenças. Com o corte em dezembro do ano seguinte, o ano fechado não tem segunda versão enquanto a origem não regravar os arquivos. Se ela regravar e o total do país mudar, a coleta para.

**Não coberto:** se o ministério regravar arquivos e alguém aceitar os totais novos no catálogo, as duas versões podem ser comparadas, e esse ataque ainda não existe para o CAGED. Uma troca que mude municípios e mantenha o total do país também não seria notada. As planilhas do ministério mostram as contagens pequenas abertamente: a regra protege o que este site expõe.

### Educação, Brasil, 2024

| Tabela | Linhas | Células ocultas | Valor oculto | Parquet |
|---|---:|---:|---:|---:|
| Município x rede x etapa: matrículas | 45.072 | 4,7% | 2,11% | 0,14 MB |
| Município x rede: matrículas | 14.951 | 0,2% | 0,02% | 0,10 MB (as 3 medidas) |
| Município x rede: docentes | 14.951 | 3,1% | 0,45% | |

Esta tabela é da Etapa 0, que tratava a soma das etapas como o total da rede e protegia também município x etapa e UF x rede x etapa. O pipeline (`pipeline/educacao.py`, regras em `catalogo/educacao.yaml`) parte do que os arquivos mostram:

- **O total da rede não é a soma das cinco etapas.** `QT_MAT_BAS` também conta a educação profissional concomitante, a subsequente e a de formação inicial. Nos seis anos, em 1,33 milhão de linhas, a soma não passa do total em nenhuma escola, e a diferença é de 1,10 a 1,47 milhão de matrículas por ano. **Em 14 a 28 pares de município e rede por ano, ela é de 1 a 4:** com as duas tabelas visíveis, sairia por subtração.
- **A diferença entra na supressão e no teste como uma sexta categoria**, com a mesma regra das etapas, e nunca é publicada. Com ela, as seis somam exatamente o total em todo nível. Uma escola em que a soma passe do total é recusada pelo contrato.
- **O ataque usa o que a tabela mostra ao lado.** Zero é sempre publicado, então a oculta vale ao menos 1; e toda escola com matrícula tem turma, então a matrícula oculta da rede não é menor que o número de turmas, nem os docentes que o de escolas, onde isso vale nos dados.
- **Margens supostas conhecidas:** município, UF x rede, UF x etapa, rede x etapa, UF e Brasil. Esta entrega não as publica. Outra soma, como município x etapa, precisa passar pelo teste antes de ir para uma tela.

Medido em 23/12/2026, com os arquivos do INEP dessa data ([`educacao_f1c.json`](../medicoes/resultados/educacao_f1c.json)). Células ocultas sobre as positivas, e a parcela do total que elas somam; os dois motores deram zero em todos os anos, sem abrir mão de nenhuma margem:

| Ano | Rede: matrículas | Rede: docentes | Rede x etapa: matrículas | Rodadas de reforço (matrículas / docentes) |
|---|---:|---:|---:|---:|
| 2019 | 0,40% / 0,114% | 3,66% / 0,504% | 1,89% / 0,195% | 4 / 0 |
| 2020 | 0,45% / 0,039% | 3,84% / 0,528% | 1,85% / 0,122% | 2 / 0 |
| 2021 | 0,40% / 0,047% | 3,65% / 0,596% | 1,83% / 0,134% | 3 / 0 |
| 2022 | 0,25% / 0,058% | 3,31% / 0,522% | 1,82% / 0,175% | 4 / 1 |
| 2023 | 0,55% / 0,125% | 2,99% / 0,437% | 2,04% / 0,283% | 2 / 2 |
| 2024 | 0,29% / 0,027% | 3,09% / 0,453% | 1,59% / 0,172% | 3 / 0 |

**A programação linear fez diferença com dados reais:** em cinco dos seis anos (todos menos 2019), ela revelou contagens que os intervalos já davam como seguras, e o reforço as cobriu.

**Comparação entre versões: ano do Censo Escolar que já foi ao ar fica congelado, decidido em 27/12/2026.** O INEP republica anos antigos (o de 2024 mudou em 08/07/2026), e quem guardar duas versões do mesmo ano pode subtrair uma da outra. Até então, a versão nova era comparada com a que estava no ar, e só com ela: quem guardasse três ainda acharia mudança de 1 a 4 entre a primeira e a última. Com uma versão só de cada ano, não há o que subtrair. É a mesma política do SIM e do SINASC (ver [Óbitos e nascidos vivos, entre versões](#óbitos-e-nascidos-vivos-entre-versões)).

`python -m pipeline.educacao construir --no-ar PASTA` copia da versão no ar todo ano do Censo que ela tem:

- **Sai tudo igual:** os Parquets, byte a byte, as células ocultas, o resultado dos motores, os totais do Brasil e a origem (endereço, tamanho, SHA-256 e data do arquivo). Ano publicado com uma tabela só continua assim. Cada ano diz também quando foi coletado e com que regras, em `coletado_em` e `calculo`, no `educacao.json`.
- **O `.zip` dele não é pedido ao INEP nem lido.** Arquivo republicado, retirado ou fora do contrato não reprova nada, e regra ou algoritmo novo não muda ano publicado. Outro k ou outros motores param a construção: os anos antigos não podem ficar ao lado de anos protegidos de outro jeito.
- **Ano novo entra como numa primeira publicação,** com o contrato, a supressão, os dois motores e o critério, e na execução seguinte já está congelado. Um ano em que nenhuma tabela passou no critério não foi publicado, e volta a ser tentado.
- **Ano publicado não sai do catálogo.** Se ele sair de `inep_censo_escolar.anos`, em `catalogo/inep.yaml`, o job para e diz o que desfazer.
- **O Ideb não é congelado.** É um índice por município e etapa, e não contagem de pessoas: é lido e gravado a cada execução.

**O limite.** A cópia que está no ar passa a ser a referência dos anos publicados, e não mais o INEP. Um ano congelado com erro continua com erro, e quem compara com o INEP pode ver diferença: a página diz isso ao lado da data em que os arquivos de cada ano foram coletados. E os anos congelados só existem nos arquivos publicados. Se a educação sair do site, o manifesto registra que ela existiu, e a publicação seguinte para, em vez de coletar tudo de novo e dar uma segunda versão dos mesmos anos (ver [Falha isolada por base](ci-e-historico.md#falha-isolada-por-base)).

**O ataque conjunto que existia antes,** em `pipeline/educacao_versoes.py`, já não roda no `Publicar`. Os dois motores dele são os do SINESP, e `medir_educacao_versoes.py` o mede inteiro: a versão nova herda as células ocultas no ar, esconde as diferenças diretas de 1 a 4 e é reforçada até os dois motores darem zero contagem e zero diferença de 1 a 4, inclusive nas somas fora das etapas e nos totais nacionais do resumo. O critério de publicação é medido depois do reforço.

Medido em 23/12/2026 sobre republicações simuladas do Censo Escolar 2024 (3 sorteios independentes por porte, alterando de 1 a 4 matrículas/docentes por escola, [`educacao_versoes_f1c.json`](../medicoes/resultados/educacao_versoes_f1c.json)). Nos 9 sorteios, o reforço zerou em 1 rodada (48 a 95 s) nos dois motores e na conferência independente de somas à vista:

| Escolas alteradas (3 sorteios) | Diferenças de 1 a 4 sem proteção (somas à vista) | Rede: matrículas (% valor oculto) | Rede: docentes (% valor oculto) | Rede x etapa: matrículas (% valor oculto) | Critério (≤ 5% do valor) |
|---|---:|---:|---:|---:|---|
| 10 | 61 a 65 | 0,53% a 2,48% | 0,50% a 1,81% | 0,67% a 2,48% | Passa nos 3 |
| 50 | 273 a 296 | 1,83% a 4,62% | 0,68% a 1,43% | 2,80% a 4,67% | Passa nos 3 |
| 200 | 858 a 936 | 8,22% a 11,01% | 4,50% a 5,54% | 9,36% a 12,33% | Reprova nos 3 |

Quando uma republicação corrige centenas de escolas (atingindo redes de grandes cidades em 1 a 4), ocultar a rede inteira estoura o limite de 5% do total, e o ano sairia do site. **O que a comparação não cobre:** três versões ou mais mantidas juntas (cada rodada compara com a imediatamente anterior; a herança das células ocultas reduz, mas não elimina, esse risco).

### Óbitos e nascidos vivos, entre versões

**Decidido em 27/12/2026: ano fechado que já foi ao ar fica congelado.** O DATASUS regrava anos fechados, e cada município do SIM e do SINASC tem um número só por ano: quem guarda duas versões subtrai uma da outra. Até então, a candidata era comparada com a versão no ar, e só com ela. Num município com 100, 110 e 101 óbitos em três versões seguidas, cada comparação vê uma mudança grande, de 10 e de 9, e quem guardou a primeira e a última acha a de 1. Com uma versão só de cada ano, não há o que subtrair, por mais execuções que alguém guarde.

`python -m pipeline.sim_sinasc coletar --no-ar PASTA` copia da versão no ar todo ano fechado que ela tem, em cada uma das duas tabelas:

- **Sai tudo igual:** as linhas, as células ocultas, o total do país, a residência ignorada, o resultado dos motores e a origem (endereço, tamanho, SHA-256 e data do arquivo). Cada ano diz também quando foi coletado e com que regras, em `coletado_em` e `calculo`, no `sim_sinasc.json`.
- **O arquivo dele no DATASUS nem é pedido.** Revisão da origem, regra, algoritmo ou lista de municípios nova não muda ano publicado. Outro k ou outros motores param a coleta: os anos antigos não podem ficar ao lado de anos protegidos de outro jeito.
- **Ano novo entra como numa primeira publicação,** com o contrato, a supressão e os dois motores, e na execução seguinte já está congelado.
- **O catálogo não pode contradizer o que está no ar.** Se um ano publicado sai de `fechados`, ou se alguém troca o total dele, o job para e diz o que desfazer.

**O limite.** A cópia que está no ar passa a ser a referência dos anos publicados, e não mais o DATASUS:

- **Um ano congelado com erro continua com erro,** seja do DATASUS, seja nosso. Ele só muda por decisão de quem mantém o projeto, e não há comando para isso: publicar um segundo número devolve a conta a quem guardou o primeiro.
- **Quem compara com o TabNet pode ver diferença,** porque lá o ano revisto muda. A página diz isso ao lado da data em que os arquivos de cada ano foram baixados.
- **Os anos congelados só existem nos três arquivos publicados.** Se eles saírem do site, coletar de novo daria uma segunda versão: o job para até alguém os devolver (ver [O que é isolado no SIM e no SINASC](ci-e-historico.md#o-que-é-isolado-no-sim-e-no-sinasc)).

**O ataque conjunto que existia antes,** em `pipeline/sim_sinasc_versoes.py`, já não roda nestas tabelas. Quem o usa é o SINESP (ver [Vítimas e mandados, entre versões](#vítimas-e-mandados-entre-versões)). O molde é o da educação:

- **Herança.** O que já estava oculto continua oculto. O que mudou de 1 a 4 começa oculto.
- **Os dois motores, sobre as duas versões.** Uma vez com o total de cada UF e do Brasil conhecidos: nenhuma contagem nem diferença de 1 a 4 pode sair em município nenhum. E outra só com o que está nos nossos arquivos: nem a mudança de 1 a 4 no total de uma UF pode sair da soma dos municípios dela. No fim, o ataque recomeça da tabela que vai para o disco.
- **O total do Brasil não é alvo,** nem o dos óbitos e nascimentos com residência ignorada, que estão no catálogo, público.

**Comparar também custava caro.** Medido em 25/12/2026 ([`sim_sinasc_versoes.json`](../medicoes/resultados/sim_sinasc_versoes.json), `medir_sim_sinasc_versoes.py`). O caso real são as duas versões oficiais dos óbitos de 2024, a do OpenDataSUS, de outubro de 2025, e a definitiva do FTP. Os simulados somam registros à definitiva, sorteados na proporção dos óbitos de cada município, em três sorteios de cada tamanho:

| Republicação | Diferenças de 1 a 4 sem a comparação | Municípios ocultos com ela | Óbitos ocultos | Critério (≤ 5% do valor) |
|---|---:|---:|---:|---|
| **Real, 4.635 óbitos a mais em municípios** | 1.111 | 1.113 | 35,8% | **Reprova** |
| 1 registro a mais | menos de 5 | 4 | 0,02% a 0,85% | Passa nos 3 |
| 10 | 10 | 15 a 16 | 1,3% a 10,1% | Passa em 1 de 3 |
| 50 | 47 a 48 | 53 a 59 | 14,5% a 18,6% | Reprova nos 3 |
| 200 | 150 a 155 | 156 a 161 | 19,8% a 23,3% | Reprova nos 3 |
| 1.000 | 541 a 576 | 544 a 581 | 27,3% a 30,8% | Reprova nos 3 |
| 5.000 | 1.661 a 1.662 | 1.663 a 1.664 | 31,6% a 32,0% | Reprova nos 3 |

Em todos, os dois motores deram zero no fim, em até 147 s por ano. **O preço está no valor escondido, e não no número de municípios:** a cidade de São Paulo sozinha tem 5,7% dos óbitos, e basta ela mudar de 1 a 4 para o ano passar do limite. Na prática, um ano que o DATASUS regravasse não passaria no critério, e a base inteira ficaria parada por causa dele.

**O que a comparação não cobre:** três versões ou mais guardadas juntas, como na educação. E, numa correção mínima, a dúvida é pequena: se o país muda em 1 registro, sobram os dois municípios que a versão nova escondeu, e quem lê sabe que foi num deles, sem saber em qual.

### Vítimas e mandados, por município

Medido em 26/12/2026 no SINESP VDE ([`sinesp.json`](../medicoes/resultados/sinesp.json), `medir_sinesp.py`), com os dois motores e os totais de cada UF e do Brasil supostos conhecidos, porque o Mapa da Segurança Pública os mostra. A tabela traz células ocultas, sobre os municípios com alguma contagem, e a parte do total que elas somam. Os limites são 50% e 5%:

| Evento | Por ano, de 2021 a 2025 | Cinco anos somados | Cinco anos, por sexo | Situação |
|---|---:|---:|---:|---|
| Mandado de prisão cumprido | 25,9% a 31,8% / 0,9% a 1,2% | 14,1% / 0,1% | A origem não traz | Entra, por ano |
| Homicídio doloso | 60,4% a 65,2% / 11,2% a 14,0% | 33,1% / 2,1% | 73,3% / 30,1% | Entra, em cinco anos |
| Tentativa de homicídio | 58,6% a 60,6% / 11,9% a 13,3% | 28,7% / 1,9% | 69,4% / 22,3% | Entra, em cinco anos |
| Morte no trânsito, do estado | 63,8% a 65,7% / 19,0% a 20,4% | 29,1% / 2,9% | 70,9% / 29,0% | Entra, em cinco anos |
| Morte em rodovia federal, da PRF | 67,1% a 71,7% / 32,9% a 37,3% | 24,2% / 3,6% | 71,1% / 44,2% | Entra, em cinco anos |
| Suicídio | 77,7% a 78,7% / 29,2% a 31,3% | 43,8% / 6,6% | 78,5% / 34,4% | **Não**: passa do valor |
| Morte a esclarecer | 72,1% a 77,4% / 16,8% a 21,6% | 52,4% / 5,5% | 81,8% / 25,3% | **Não** |
| Tentativa de feminicídio | 88,3% a 90,8% / 50,0% a 55,0% | 75,9% / 25,1% | 79,0% / 41,1% | **Não** |
| Feminicídio | 95,8% a 97,0% / 74,7% a 81,5% | 86,8% / 47,8% | 88,2% / 59,6% | **Não** |
| Latrocínio | 94,6% a 96,1% / 68,2% a 75,2% | 86,8% / 42,6% | 95,2% / 75,8% | **Não** |
| Lesão corporal seguida de morte | 96,0% a 97,1% / 73,1% a 79,1% | 90,0% / 50,0% | 95,8% / 78,3% | **Não** |

- **Por mês, nada passa.** Em 2025, a primeira passagem da supressão, que é o mínimo a esconder, já tira de 66,8% das células, nos mandados, a 99,7%, no latrocínio. Os motores não rodaram nesses casos.
- **Dar zero nos motores não basta.** Em 17 das 50 combinações de evento e ano com vítimas, eles só chegam a zero supondo desconhecido o total de alguma UF, e ele é público. Por sexo, isso acontece nos dez eventos. O pipeline não aceita essa saída: o ataque ao arquivo pronto recomeça com todos os totais conhecidos.
- **A linha sem município é uma célula.** Roraima e Rio Grande do Norte informam algumas mortes sem dizer onde. O total da UF menos os municípios daria esse número: ele recebe a mesma regra, e sai em `sinesp.json`, nulo quando é de 1 a 4. No Distrito Federal, só pode ser de Brasília, e soma com ela. Sem isso, umas poucas mortes no trânsito sem município esconderiam o total de Brasília.
- **O período não anda.** Dois períodos que se sobrepõem entregam, por subtração, a diferença entre o ano que entra e o que sai.
- **Falta de dado não é oculta.** Nos mandados, `meses_sem_dado` diz quantos meses a origem deixou vazios. Com 12, o nulo é falta de dado, e o ataque confere que nenhuma contagem ficou debaixo dele.

A planilha do ministério mostra as contagens pequenas abertamente: a regra protege o que este site expõe. A comparação entre versões é a seção seguinte.

### Vítimas e mandados, entre versões

Os estados revisam qualquer ano, e o ministério gera as doze planilhas de novo a cada mês. Quem guardasse duas versões nossas veria mudanças de 1 a 4 por subtração, ainda que cada uma passasse sozinha no teste. Com `python -m pipeline.sinesp coletar --no-ar PASTA` (`pipeline/sinesp_versoes.py`, 27/12/2026), a candidata é comparada com a versão anterior, lida só dos três arquivos que ela publicou.

**Só há testes com contagens inventadas.** Nenhum par de versões reais foi medido: não se sabe quantas revisões de um mês para o outro cabem no critério de 5% do valor e 50% das células, nem se alguma cabe.

Cada coluna, num período, é o mesmo problema do SIM e do SINASC: um número por lugar, com o total de cada UF e o do Brasil. A herança das ocultas, os dois motores, com e sem os totais das UFs, e o reforço são os de lá, sem mudança. Nada liga uma coluna a outra, e por isso as quatro de vítimas e os cinco anos de mandados são atacados em separado. Se uma não passa, a candidata inteira é recusada. O que é próprio daqui:

- **Sem município.** A célula de cada UF entra no ataque como um lugar a mais, com o valor que `sinesp.json` mostra. UF que não aparece lá teve zero. No Distrito Federal ela não existe, porque é de Brasília.
- **Falta de dado.** Nos mandados, nula com 12 meses sem dado contribui com zero para os totais, e não conta como oculta nem como zero. Com menos meses, a mudança entre versões pode ser só o mês que chegou, e é protegida do mesmo jeito. `cobertura_dos_mandados` diz em quantos municípios isso mudou.
- **O que não se compara é recusado.** Outro período, outra lista de municípios, outro indicador, outro k, código repetido, tipo trocado, resumo que não fecha com as tabelas ou SHA-256 diferente param antes do primeiro pedido ao ministério. Nada é reduzido ao que as duas versões têm em comum. Quando 2026 fechar, alguém vai ter de decidir como os mandados ganham um ano sem mexer no período das vítimas.
- **Planilha igual em só parte dos anos também é recusada.** O SHA-256 de cada planilha é público e, quando não muda, prova que o ano não mudou. A mudança de um município nas vítimas fica então presa aos outros anos, e o total da UF neles a limita: um lugar que tinha zero e aparece nulo, numa UF com uma vítima no ano que mudou, tem 1. O ataque não conhece os totais por ano. O ministério costuma gerar todas de novo a cada mês, e então isso não acontece.
- **A saída é relida.** Os bytes que iriam para o disco passam pela mesma leitura da versão anterior, pelo critério e pelos ataques, à candidata sozinha e às duas juntas. O `sinesp.json` também tem de dizer o que a coleta apurou, das planilhas de origem aos totais de cada ano, e cada linha dos dois Parquets é comparada com a supressão e com os meses sem dado, porque um valor ou uma nula no município errado mantém todas as somas. Isso vale já na primeira, e não roda os motores de novo. Os meses sem dado de cada município e o registro da comparação são conferidos de novo. Só depois a pasta muda, e, se a gravação falha no meio, volta o que havia nela. A da versão anterior não pode ser a da saída, e um link que aponte para ela não a altera.
- **O critério não arredonda.** 50.000 vítimas ocultas em 999.999 são 5,000005%, e não cabem em 5%. Vale na primeira publicação, na comparação e na releitura da saída. O SIM e o SINASC continuam comparando o percentual arredondado.
- **A versão anterior é conferida campo a campo.** Arquivo acima do teto do catálogo não é aberto. Campo a mais ou a menos, número de outro tipo ou que não é finito, desvio do total oficial que não fecha e resultado que não é exatamente zero a recusam. Se ela cita a mesma publicação oficial do catálogo, os anos e os números têm de ser os mesmos; se diz sair da mesma planilha da candidata, também o tamanho, a data, o total do país no ano e as UFs sem detalhe. Licença, rótulos, ressalvas e critério podem ser de um catálogo mais antigo, e só precisam ser válidos. Isso mostra que os arquivos são coerentes entre si, e não quem os gerou: não há assinatura.
- **Os municípios cabem nos anos da UF.** Em vítimas, o ano em que uma UF não tem detalhe em mês nenhum vale zero para os municípios dela. O que eles mostram nos cinco anos é então dos outros anos, e as UFs na mesma situação não podem, juntas, passar do total do país nesses anos. O que veio sem município fica de fora, e Brasília também, porque recebe essas linhas. O total de cada UF não está nos arquivos, e nenhum é suposto.
- **A pasta da versão anterior fica presa durante a leitura** (`pipeline/pasta_presa.py`). Ela e os três arquivos são identificados e abertos antes do primeiro byte. Link, junction ou fila no lugar deles é recusado, e o que for trocado depois não entra na leitura. O que está acima da pasta pode ser link: vale a pasta a que ele leva na hora de abrir. No Linux, uma escrita por cima do mesmo arquivo, sem mudar o tamanho, só aparece nos Parquets, pelo SHA-256. No Windows, uma pasta com arquivos só na nuvem pode ser recusada.
- **O horário da coleta é gravado e comparado em UTC.** Com outro fuso, é convertido antes; sem fuso, a coleta para antes do primeiro pedido.
- **Falha não é zero.** Motor que quebra, não conclui ou acha algo que não localiza recusa a candidata. As mensagens dizem a coluna e quantas células, nunca a contagem nem o motivo.

**O que fica demonstrado, com duas versões.** Com os totais de UF e do Brasil conhecidos, nenhuma contagem e nenhuma mudança de 1 a 4 num município, ou no que veio sem município, sai com certeza das somas, fora os casos de margem pública abaixo. Só com os nossos arquivos, também não sai a mudança de 1 a 4 no total de uma UF. O total que a UF tinha na versão anterior não está nos arquivos, e não faz falta: com todas as planilhas geradas de novo, nada diz que um lugar ficou igual, então o que se sabe de uma versão não aperta a outra, e uma mudança só fica exata quando os dois lados dela ficam. Um teste confere isso por enumeração, em países de nove lugares, com os totais das UFs conhecidos nas duas. O limite da programação linear, que é contínua, não pesa aqui: as somas são encaixadas (lugar, UF, Brasil), e os extremos delas são inteiros.

**Onde a margem pública já entrega a resposta:**
- **Os totais de UF e do Brasil.** O Mapa da Segurança Pública os mostra, e `sinesp.json` traz o do Brasil. A mudança neles é pública, mesmo de 1 a 4.
- **UF em que um lugar só tem registro, como o Distrito Federal.** O total da UF é o número dele. Brasília some dos nossos arquivos quando muda de 1 a 4, mas isso não a protege de quem tem o total. `margem_publica_ja_entrega` lista essas UFs em cada coluna, tenham mudado ou não.
- **O total do país em cada ano das vítimas.** O município só sai nos cinco anos somados. Quando poucos mudam, o do país sugere em que ano foi.

**O que duas versões não demonstram:**
- **Três ou mais.** Um município com 70, depois 80, depois 72 passa nos dois pares vizinhos, e a primeira versão com a terceira entrega 2. É um dos testes.
- **O provável.** O ataque acha o que é certo. Uma célula que aparecia e ficou nula indica que algo mudou por perto. Se o total da UF mudou em 2 e só duas células novas sumiram, quem lê tem poucas hipóteses, e menos ainda se conhecer a regra que escolhe as nulas.
- **O que as somas não dizem.** Notícia, boletim estadual ou a própria planilha do ministério ficam fora da conta.

Esses limites estão em `versoes.nao_demonstrado`, no catálogo, e saem em `sinesp.json` ao lado do resultado. Sem `--no-ar`, a coleta é a de antes e diz que a comparação não foi feita.

**Tempo: pela projeção, ainda não cabe num workflow.** O total das nove colunas não foi medido.
- **Medido**, nesta máquina, num país inventado de 5.570 municípios, com contagens sorteadas: de 3 a 4 min por ano dos mandados, e 8 min numa coluna das vítimas, que têm mais células ocultas. Os 8 min são só da supressão com o ataque às duas versões. A conferência da saída, que vem depois, não foi medida nas vítimas.
- **Projetado** a partir disso: cinco anos de mandados e quatro colunas de vítimas dariam de 47 a 52 min, sem essa conferência e sem a coleta. O job de medição de hoje tem 45.

Antes de ir para o runner, a comparação precisa ser encurtada.

### Onde a regra se aplica

- **Aplica:** internações, óbitos, emprego, matrículas, docentes, vítimas de crime e de trânsito e mandados de prisão cumpridos.
- **Não aplica:** contas públicas, índices (IDEB), população e contagem de estabelecimentos. PIB e turmas também ficam fora: não são contagem de pessoas.
- **Quem não aplica diz por quê.** No catálogo, `supressao.aplica: false` só valida com o motivo escrito. A população por município e ano é publicada sem supressão porque é um agregado oficial que o IBGE já publica por município, e o projeto não a cruza com outra dimensão. Ela fica em `cruzamentos_da_origem`, fora dos cruzamentos que a supressão e o teste de dedução percorrem.

Os microdados de origem são públicos, e o TabNet mostra contagens pequenas abertamente. A regra protege o que este site expõe e cruza, e é escolha deste projeto: em cidades pequenas, o site vai mostrar menos detalhe que o TabNet.
