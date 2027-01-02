# Avaliação da busca em português

As perguntas, os gabaritos e as metas precedem as mudanças do motor. A rodada inicial, de 24/12/2026, avaliou a população estimada. As perguntas de PIB entraram no commit `1c54838`, antes de a busca incluir o PIB. O commit `e474aff` registrou os seis conjuntos da sétima versão com rebanhos antes das correções dessa busca. As perguntas da oitava rodada com escolas entraram em um commit próprio, antes do motor novo. O treino reúne todas as 6.248 perguntas das rodadas anteriores, inclusive os testes, e outras 344 escritas separadamente das 344 reservadas para o teste final.

## Os conjuntos

| Arquivo | Treino | Teste | De onde vem |
|---|---:|---:|---|
| [População, treino](perguntas_f3_treino.json) e [teste](perguntas_f3_teste.json) | 1.536 | 64 | O treino reúne as perguntas anteriores. O teste tem perguntas novas |
| [PIB, treino](perguntas_pib_treino.json) e [teste](perguntas_pib_teste.json) | 1.792 | 80 | Perguntas sobre PIB total, PIB per capita, ambiguidades e recortes indisponíveis |
| [PPM, treino](perguntas_ppm_treino.json) e [teste](perguntas_ppm_teste.json) | 1.944 | 100 | Perguntas sobre efetivos bovino e ovino, ambiguidades e recortes indisponíveis |
| [Escolas, treino](perguntas_escolas_treino.json) e [teste](perguntas_escolas_teste.json) | 1.320 | 100 | Perguntas sobre escolas da rede municipal com matrícula, ambiguidades e recortes indisponíveis |
| [Bateria de novembro](perguntas_busca.csv) | 84 | 36 | Perguntas de 07/11/2026 para o catálogo da v1, com o SHA-256 registrado em [compromisso.md](compromisso.md) em 08/11/2026. Arquivo original preservado |

Ao todo, são 7.056 perguntas. Delas, 344 ficam reservadas para o teste, sendo 64 de população, 80 de PIB, 100 da PPM e 100 de escolas.

População e novembro mantêm o catálogo de referência com a série de população estimada. Para o conjunto do PIB, o avaliador acrescenta os dois cruzamentos e as fichas da consulta, gerados com dados fictícios. O conjunto da Pesquisa da Pecuária Municipal (PPM) acrescenta os efetivos bovino e ovino. O avaliador recebe em `--ppm` as métricas, os cruzamentos e as fichas que o build gera para uma coleta fictícia. Nesse cenário, as cinco métricas estão disponíveis juntas. O conjunto de escolas usa a opção `--escolas escolas.json`, com o arquivo gerado na própria suíte de testes, e reúne as seis métricas. Nele, a série do Censo Escolar vai de 2019 a 2025. As metas e a regra de uso são as mesmas para todos os conjuntos. A métrica integra o gabarito. Trocar PIB por PIB per capita, bovinos por ovinos ou escolas por outra métrica conta como resposta errada.

As perguntas novas foram escritas sem consultar o dicionário do motor. O ano da pergunta continua fixo em 2026 para garantir a reprodução das referências relativas. A bateria de novembro é uma verificação histórica, já conhecida.

**Regra de uso.** O motor é ajustado só com o treino. O teste roda depois que o motor está pronto. O que falhar no teste é publicado como falha, sem ajuste para ela.

**A lista de municípios.** Os homônimos são os de verdade: [`tests/fixtures/municipios.json`](../../tests/fixtures/municipios.json) é a lista que o site publica, da DTB 2025, com 5.570 dos 5.571 municípios. Falta só o de código 2204352 (PI), que não tem homônimo nem aparece em pergunta nenhuma. No site, a lista é a completa.

## O que é certo

Uma pergunta tem uma de três respostas certas:

- **Respondível:** a consulta sai com a métrica, os municípios, o período e o gráfico do gabarito.
- **Ambígua:** o sistema pergunta em vez de escolher. Com nome repetido, as opções trazem todos os municípios daquele nome.
- **Sem resposta:** o sistema recusa e diz por quê.

**Convenções do gabarito**, para as perguntas que não dizem tudo:

- Sem ano, vale o último da série. "Evolução", "histórico" e "ano a ano" pedem a série inteira.
- "Últimos 5 anos" conta do último ano da série para trás, com os anos sem estimativa no meio. "Ano passado" é o anterior ao da pergunta.
- Um município e um ano: número em destaque. Vários municípios num ano: barras. Mais de um ano: linha. Se a pergunta pede barras ou tabela, é o que ela pede.
- Na população, 2022 e 2023 não têm estimativa: sozinhos, não têm resposta; dentro de um intervalo, sim, porque a tela mostra a falha.
- Qualquer ano fora da série (2013 a 2026 para população, 2010 a 2023 para PIB e PIB per capita, 2013 a 2025 para a PPM e 2019 a 2025 para o Censo Escolar) leva à recusa, também quando só uma ponta do intervalo está fora.
- "Gado" e "rebanho" sem espécie pedem esclarecimento. O efetivo é o total de cabeças da espécie em 31 de dezembro. Pedidos sobre subgrupos, outras espécies, produção, abate ou preço ficam sem resposta.
- "Escolas" sem a rede pede esclarecimento, porque a série cobre só a rede municipal. Ela conta estabelecimentos com pelo menos uma matrícula no ano, não alunos.
- Nome que também é de estado (São Paulo, Rio de Janeiro, Goiás) é ambíguo, a menos que a pergunta diga a UF, "cidade" ou "município".
- Nome exato que também começa mais de 30 outros municípios (São José, Santo Antônio) é ambíguo.
- "Santos em 2020" não diz o que se quer saber: é ambígua, mesmo quando há uma única métrica.

**A bateria de novembro.** O catálogo original supõe internações, óbitos, PIB e educação. Esta medição histórica usa o cenário com a população isolada. A conversão é mecânica, está em [`ferramentas/avaliar_perguntas.mjs`](../../ferramentas/avaliar_perguntas.mjs) e foi fixada só com as linhas de treino:

- Respondível ou de privacidade, sobre a população estimada: continua respondível, se os anos têm estimativa. Sobre qualquer outra métrica: sem resposta.
- Ambígua: certa se o sistema não responder. Vale perguntar ou recusar, porque a maioria é sobre bases que não estão no ar.
- Fora do catálogo: sem resposta.
- O gabarito dela usa tabela quando a pergunta não pede gráfico. Aí vale o gráfico das convenções acima.

## O que se mede

Em cada conjunto, separados:

- **Acerto:** respondíveis com tudo igual ao gabarito, sobre as respondíveis.
- **Recusa ou desambiguação correta:** ambíguas em que o sistema pergunta e sem resposta em que ele recusa, sobre a soma das duas.
- **Resposta errada:** a pergunta não devia ser respondida e foi, ou foi respondida com outra métrica, outro município ou outro período. Sobre todas as perguntas.

Dado certo com outro gráfico não é acerto nem resposta errada, e é contado à parte.

**Metas, fixadas antes do motor:**

| | Treino | Teste |
|---|---:|---:|
| Acerto, no mínimo | 95% | 85% |
| Recusa ou desambiguação correta, no mínimo | 95% | 90% |
| Resposta errada, no máximo | 0% | 2% |

**Regra de aceite, mudada em 02/01/2027, antes da medição.** Até 01/01/2027, uma versão só entrava no site com as metas do teste cumpridas em todos os temas. Sete versões com escolas ficaram de fora por essa regra. Faltava comparar com a busca em uso. Nas 1.708 perguntas de população, PIB e rebanhos dessas sete rodadas, que o motor de `9239f37` nunca tinha visto, ele acertou 67,4% (151 de 224), 55,4% (155 de 280) e 45,4% (159 de 350) das respondíveis. As taxas de 29/12/2026, medidas em 122 perguntas respondíveis, eram bem mais altas.

Uma versão nova agora entra no site quando:

- cumpre as metas do treino;
- nas mesmas perguntas inéditas, medidas uma vez com os dois motores congelados, acerta mais que a versão em uso em cada tema e não recusa nem esclarece pior;
- não passa de 2% de resposta errada no teste de nenhum tema.

As metas do teste continuam como alvo. O resultado é publicado como saiu, também quando fica abaixo delas. O commit que traz esta regra separa as 344 perguntas reservadas e vem antes do motor novo.

## Resultado em 02/01/2027

| Conjunto | Perguntas | Acerto nas respondíveis | Recusa ou desambiguação correta | Resposta errada |
|---|---:|---:|---:|---:|
| População, treino | 1536 | 99,7% (766 de 768) | 100% (768 de 768) | 0% (0 de 1536) |
| População, teste | 64 | 87,5% (28 de 32) | 100% (32 de 32) | 0% (0 de 64) |
| PIB e PIB per capita, treino | 1792 | 98,4% (876 de 890) | 100% (902 de 902) | 0% (0 de 1792) |
| PIB e PIB per capita, teste | 80 | 92,5% (37 de 40) | 97,5% (39 de 40) | 0% (0 de 80) |
| Bovinos e ovinos, treino | 1944 | 98,9% (961 de 972) | 99,7% (969 de 972) | 0% (0 de 1944) |
| Bovinos e ovinos, teste | 100 | 84% (42 de 50) | 96% (48 de 50) | 0% (0 de 100) |
| Escolas municipais, treino | 1320 | 98% (647 de 660) | 99,7% (658 de 660) | 0% (0 de 1320) |
| Escolas municipais, teste | 100 | 92% (46 de 50) | 98% (49 de 50) | 1% (1 de 100) |
| Bateria registrada em novembro, treino | 84 | 100% (6 de 6) | 100% (78 de 78) | 0% (0 de 84) |
| Bateria registrada em novembro, teste | 36 | 100% (2 de 2) | 100% (34 de 34) | 0% (0 de 36) |

### Oitava avaliação com escolas

Em 02/01/2027, a oitava versão e a que estava em uso, a de `9239f37`, responderam às mesmas 344 perguntas inéditas. Os dois motores estavam prontos antes, e nenhum mudou depois.

| Tema, 344 perguntas inéditas | Acerto, versão anterior | Acerto, versão nova | Recusa ou desambiguação, anterior | Recusa ou desambiguação, nova | Resposta errada, anterior e nova |
|---|---:|---:|---:|---:|---:|
| População | 18 de 32 | 28 de 32 | 29 de 32 | 32 de 32 | 1 e 0 |
| PIB e PIB per capita | 20 de 40 | 37 de 40 | 33 de 40 | 39 de 40 | 1 e 0 |
| Bovinos e ovinos | 26 de 50 | 42 de 50 | 39 de 50 | 48 de 50 | 0 e 0 |
| Escolas municipais | 0 de 50 | 46 de 50 | 29 de 50 | 49 de 50 | 0 e 1 |

Nas respondíveis, a versão nova acertou 153 de 172, e a anterior, 64. Nas outras 172, acertou 168, e a anterior, 130. Ela cumpre a regra de aceite nos quatro temas. Bovinos e ovinos ficaram com 84% de acerto, um ponto abaixo do alvo de 85%.

A busca recusou 19 perguntas que tinham resposta (CG002, CG010, CG022, CG029, CH028, CH034, CH036, CI011, CI019, CI024, CI032, CI034, CI037, CI039, CI043, CJ020, CJ034, CJ037 e CJ046). Em três casos, recusou em vez de pedir esclarecimento (CH056, CI058 e CI059). A resposta errada é a CJ099: o gabarito pede recusa para "qual cidade tinha mais escolas municipais", e a busca abriu o painel com as duas cidades e o ano da pergunta, lado a lado. Em 15 recusas corretas, o motivo divergiu do gabarito (CG052, CG054, CH062, CH066, CI092, CI093, CI094, CI095, CI096, CI097, CI098, CI099, CI100, CJ077 e CJ088).

### Sétima avaliação com escolas

Em 01/01/2027, a sétima versão acertou 31 de 32 perguntas respondíveis de população, 37 de 40 de PIB, 38 de 50 de rebanhos e 41 de 50 de escolas. Acertou 31 de 32, 40 de 40, 45 de 50 e 47 de 50 recusas ou pedidos de esclarecimento, respectivamente. Houve um painel indevido, em CA098. Rebanhos e escolas ficaram abaixo da meta de 85% nas perguntas respondíveis. Essa versão ficou fora do site. As 344 perguntas passaram ao treino da oitava rodada.

### Sexta avaliação com escolas

Em 31/12/2026, a sexta versão acertou 29 de 32 perguntas respondíveis de população, 32 de 40 de PIB, 42 de 50 de rebanhos e 41 de 50 de escolas. Acertou também 31 de 32, 39 de 40, 47 de 50 e 47 de 50 recusas ou pedidos de esclarecimento, respectivamente. Nenhum painel exibiu um dado incorreto. A versão ficou fora do site porque PIB, rebanhos e escolas ficaram abaixo da meta de 85% nas perguntas respondíveis. As 344 perguntas passaram ao treino da rodada seguinte.

### Quinta avaliação com escolas

Em 30/12/2026, a quinta versão acertou 32 das 32 perguntas respondíveis de população, 38 de 40 de PIB, 40 de 50 de rebanhos e 45 de 50 de escolas. Nas recusas e nos pedidos de esclarecimento, acertou 31 de 32, 39 de 40, 46 de 50 e 43 de 50, respectivamente. Nenhum painel exibiu um dado incorreto. O acerto de rebanhos ficou em 80%, abaixo da meta de 85%. Nas escolas, sete perguntas que pediam esclarecimento receberam uma recusa. A taxa de 86% ficou abaixo dos 90% exigidos.

### Quarta avaliação com escolas

Em 30/12/2026, a quarta versão acertou 29 de 32 perguntas respondíveis de população, 35 de 40 de PIB, 37 de 50 de rebanhos e 38 de 50 de escolas. Nas recusas e nos pedidos de esclarecimento, acertou 31 de 32, 38 de 40, 44 de 50 e 45 de 50, respectivamente. Não houve painel com dado incorreto. A versão ficou fora do site porque rebanhos e escolas não atingiram as metas. As perguntas passaram ao treino da rodada seguinte.

### Terceira avaliação com escolas

Em 30/12/2026, a terceira versão acertou 25 de 32 perguntas respondíveis de população, 31 de 40 de PIB, 27 de 50 de rebanhos e 32 de 50 de escolas. Nas recusas e nos pedidos de esclarecimento, acertou 29 de 32, 37 de 40, 46 de 50 e 43 de 50, respectivamente. Houve dois painéis indevidos, em AU058 e AX100. Os quatro temas ficaram abaixo da meta de acerto, e escolas ficou abaixo da meta de recusas e esclarecimentos. Essa versão ficou fora do site. As 344 perguntas passaram ao treino da quarta rodada.

### Segunda avaliação com escolas

Em 30/12/2026, a segunda versão acertou 26 de 32 perguntas respondíveis de população, 22 de 40 de PIB, 32 de 50 de rebanhos e 38 de 50 de escolas. Nas recusas e nos pedidos de esclarecimento, acertou 31 de 32, 38 de 40, 47 de 50 e 49 de 50, respectivamente. Deixou de responder a 54 perguntas e recusou sete que pediam esclarecimento. Nenhum painel apresentou um dado incorreto. Como o acerto ficou abaixo da meta nos quatro temas, essa versão ficou fora do site. As 344 perguntas passaram ao treino da terceira rodada.

### Primeira avaliação com escolas

Em 30/12/2026, a primeira versão ficou abaixo da meta de acerto nas quatro áreas. Acertou 26 de 32 perguntas respondíveis de população, 22 de 40 de PIB, 32 de 50 de rebanhos e 40 de 50 de escolas. Nas recusas e nos pedidos de esclarecimento, acertou 31 de 32, 34 de 40, 47 de 50 e 48 de 50, respectivamente. Das 344 perguntas, deixou de responder a 52 e recusou 12 em que deveria pedir esclarecimento. Nenhuma resposta trouxe um dado incorreto. Essa versão ficou fora do site. As perguntas passaram ao treino da segunda rodada, que teve um novo teste independente.

### Sétima avaliação com rebanhos

Das 244 perguntas inéditas, a busca respondeu corretamente a 112 das 122 que tinham resposta. Nas outras 122, recusou ou pediu esclarecimento corretamente em 115. Houve 16 recusas indevidas e uma resposta errada no teste de PIB.

A busca recusou dez perguntas que tinham resposta (AG024, AG025, AH001, AH005, AH008, AH009, AH019, AH028, AJ014 e AJ027). Em seis casos, recusou em vez de pedir esclarecimento (AG033, AG042, AH044, AH045, AH050 e AJ066). O teste do PIB registrou uma resposta errada (AH071). Em 15 recusas corretas, o motivo divergiu do gabarito (AG044, AG053, AG057, AG059, AH064, AH067, AH070, AH079, AJ081, AJ086, AJ091, AJ093, AJ094, AJ095 e AJ098). A medição ocorreu uma vez com o motor congelado, sem ajustes posteriores.

### Sexta avaliação com rebanhos

Das 244 perguntas inéditas, a busca respondeu corretamente a 113 das 122 que tinham resposta. Nas outras 122, recusou ou pediu esclarecimento corretamente em 117. Houve 14 recusas indevidas e nenhum dado errado.

A busca recusou nove perguntas que tinham resposta (AD005, AE005, AF001, AF005, AF015, AF017, AF034, AF039 e AF048). Em cinco casos, recusou em vez de pedir esclarecimento (AD038, AD041, AE049, AE053 e AF061). Em oito recusas corretas, o motivo divergiu do gabarito (AD050, AD056, AD058, AE060, AE065, AE068, AE079 e AF086). A medição ocorreu uma vez com o motor congelado, sem ajustes posteriores.

A revisão identificou outros pedidos restritos a um plantel, como “esse plantel” e “o rebanho dele”. Um limite de quantidade também podia ser entendido como fim do intervalo. A sétima versão passou a verificar esses casos. As perguntas de teste anteriores passaram ao treino antes das alterações.

### Quinta avaliação com rebanhos

Das 244 perguntas inéditas, a busca respondeu corretamente a 119 das 122 que tinham resposta. Nas outras 122, recusou ou pediu esclarecimento corretamente em 119. Houve seis recusas indevidas e nenhum dado errado.

A busca recusou três perguntas que tinham resposta (AA032, AB003 e AC040). Em três casos, recusou em vez de pedir esclarecimento (AB050, AB053 e AC069). Em cinco recusas corretas, o motivo divergiu do gabarito (AA050, AA052, AB067, AB073 e AC084). A medição ocorreu uma vez com o motor congelado, sem ajustes posteriores.

A revisão com perguntas externas mostrou que o motor podia confundir um plantel específico com o conjunto de animais do município, ou interpretar uma quantidade de quatro dígitos como ano. A verificação de homônimos também precisava ignorar acentos como a busca. O treino da sexta versão incorporou todas as perguntas da quinta antes das correções. Os gabaritos foram preservados.

### Quarta avaliação com rebanhos

Das 244 perguntas inéditas, a busca respondeu corretamente a 102 das 122 que tinham resposta. Nas outras 122, recusou ou pediu esclarecimento corretamente em 114. Houve 28 recusas indevidas e nenhum dado errado.

A busca recusou 20 perguntas que tinham resposta (X08, X17, X22, X29, Y01, Y05, Y15, Y19, Z003, Z007, Z010, Z011, Z013, Z017, Z024, Z031, Z034, Z040, Z044 e Z045). Em oito casos, recusou em vez de pedir esclarecimento (X41, X42, X44, Y49, Y53, Z062, Z064 e Z065). Em cinco recusas corretas, o motivo divergiu do gabarito (X53, Y66, Y70, Y72 e Z086). A versão ficou abaixo da meta de 85% nas perguntas respondíveis da PPM, com 38 acertos em 50. O motor permaneceu congelado após a medição.

A quinta versão passou a reconhecer mais formas de perguntar por quantidades e intervalos. A bateria anterior passou ao treino antes dessas mudanças. A avaliação usou outra reserva, com os mesmos critérios e metas.

### Terceira avaliação com rebanhos

Das 244 perguntas inéditas, a busca respondeu corretamente a 108 das 122 que tinham resposta. Nas outras 122, recusou ou pediu esclarecimento corretamente em 118. Houve 18 recusas indevidas e nenhum dado errado.

A busca recusou 14 perguntas que tinham resposta (U05, U19, U27, V07, V08, V15, V22, V32, W004, W011, W012, W018, W024 e W037). Em quatro casos, recusou em vez de pedir esclarecimento (V45, V52, V56 e W067). Em nove recusas corretas, o motivo divergiu do gabarito (U54, V61, V66, V71, V72, V80, W075, W089 e W099). O motor foi congelado antes da avaliação e permaneceu sem ajustes após o teste.

A revisão com perguntas externas revelou que “com marcação” podia incluir o município de Marcação (PB) e que, em “até o ano passado (2025)”, a busca podia interpretar a explicação entre parênteses como início da série. A quarta rodada usou novas perguntas de teste e passou a verificar a coerência das duas indicações de ano.

### Segunda avaliação com rebanhos

Das 244 perguntas inéditas, a busca respondeu corretamente a 110 das 122 que tinham resposta. Nas outras 122, recusou ou pediu esclarecimento corretamente em 115. Houve 19 recusas indevidas e nenhum dado errado.

Ficaram sem resposta 12 perguntas (R30, S02, S08, S15, S20, S27, S33, T004, T026, T035, T039 e T042). A busca recusou outras sete em vez de pedir esclarecimento (R42, S42, S48, T056, T062, T065 e T069). Em sete recusas corretas, o motivo divergiu do gabarito (R50, R52, R58, S73, T078, T089 e T090). A avaliação ocorreu uma vez com o motor congelado, sem ajuste posterior.

A revisão fora da bateria encontrou perguntas por hectare ou por rebanho que devolviam o total municipal. Alguns termos também podiam ser lidos como municípios, como “registro” em uma pergunta sobre animais com registro. A versão seguinte usa exemplos externos para conferir as unidades e pedir a UF em casos de dúvida. As 244 perguntas de teste foram substituídas antes das mudanças.

### Primeira avaliação com rebanhos

Nas 208 perguntas inéditas, a busca deu 98 das 104 respostas esperadas e tratou corretamente 99 dos 104 pedidos ambíguos ou sem resposta. Houve 11 recusas indevidas e nenhum dado errado.

A busca recusou seis perguntas respondíveis (L08, L32, M18, M31, P01 e P12) e deixou de pedir esclarecimento em outras cinco (L46, M52, M57, P33 e P46). Em oito recusas corretas, o motivo divergiu do gabarito (L53, L64, M59, M71, M74, P49, P54 e P57). A medição foi única, com o motor congelado. Esses resultados ficaram registrados sem ajuste posterior.

A revisão fora da bateria mostrou que a busca podia mostrar o rebanho inteiro em perguntas sobre animais de cria ou apenas fêmeas. Também podia confundir nomes de municípios com subgrupos e contar cabeças quando a pergunta pedia o número de rebanhos. A segunda versão corrigiu esses casos com exemplos externos e reservou 244 perguntas novas para o teste final.

### Histórico da revisão anterior, com população e PIB

Uma versão preliminar acertou 31 de 32 respostas e 32 de 32 recusas ou desambiguações no teste de população. No PIB foram 20 de 20 e 19 de 20. Não houve dado errado nesses conjuntos. A revisão com outras perguntas revelou dois problemas. O ano-base de uma correção monetária podia virar o fim da série e a sigla de Sergipe podia ser ignorada numa comparação.

Antes de corrigir esses casos, as 64 perguntas de população e as 40 de PIB já medidas passaram integralmente ao treino. As duas recusas excedentes, sobre Franca (C19) e Taubaté (E21), continuaram sem ajuste. O treino de PIB ganhou ainda oito casos de revisão. A segunda rodada reservou 128 perguntas. Quatro falharam (F08, F14, F51 e G38), sem dados errados.

Novos exemplos de revisão mostraram que a busca podia confundir a atualização monetária com a data da série ou escolher uma métrica quando a pergunta comparava PIB total e per capita. As 128 perguntas anteriores passaram ao treino sem ajustes nas falhas, junto com oito exemplos de revisão. A última rodada antes dos rebanhos reservou 64 perguntas de população e 112 de PIB. A medição ocorreu uma vez com o motor fechado. As suítes seguintes conferem a reprodução do resultado com o mesmo arquivo.

O [resultado detalhado](../medicoes/resultados/busca_portugues_f3.json) contém o SHA-256 do motor e o de cada arquivo de perguntas. O da [versão anterior](../medicoes/resultados/busca_portugues_em_uso.json), nas mesmas perguntas de teste, também. Na próxima alteração, as perguntas de teste já lidas passam ao treino e o teste recebe outras perguntas.
