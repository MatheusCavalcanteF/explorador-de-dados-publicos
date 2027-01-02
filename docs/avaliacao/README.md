# Avaliação da busca em português

As perguntas, os gabaritos e as metas precedem as mudanças do motor. A rodada inicial, de 24/12/2026, avaliou a população estimada. As perguntas de PIB entraram no commit `1c54838`, antes de a busca incluir o PIB. O commit `e474aff` registrou os seis conjuntos atuais antes das correções da busca de rebanhos. As 244 perguntas de teste da sexta versão com rebanhos passaram integralmente ao treino.

## Os conjuntos

| Arquivo | Treino | Teste | De onde vem |
|---|---:|---:|---|
| [População, treino](perguntas_f3_treino.json) e [teste](perguntas_f3_teste.json) | 704 | 64 | O treino reúne as perguntas anteriores. O teste tem perguntas novas |
| [PIB, treino](perguntas_pib_treino.json) e [teste](perguntas_pib_teste.json) | 752 | 80 | Perguntas sobre PIB total, PIB per capita, ambiguidades e recortes indisponíveis |
| [PPM, treino](perguntas_ppm_treino.json) e [teste](perguntas_ppm_teste.json) | 644 | 100 | Perguntas sobre efetivos bovino e ovino, ambiguidades e recortes indisponíveis |
| [Bateria de novembro](perguntas_busca.csv) | 84 | 36 | Perguntas de 07/11/2026 para o catálogo da v1, com o SHA-256 registrado em [compromisso.md](compromisso.md) em 08/11/2026. Arquivo original preservado |

População e novembro mantêm o catálogo de referência com a série de população estimada. Para o conjunto do PIB, o avaliador acrescenta os dois cruzamentos e as fichas da consulta, gerados com dados fictícios. O conjunto da Pesquisa da Pecuária Municipal (PPM) acrescenta os efetivos bovino e ovino. O avaliador recebe em `--ppm` as métricas, os cruzamentos e as fichas que o build gera para uma coleta fictícia. Nesse cenário, as cinco métricas estão disponíveis juntas. A métrica integra o gabarito. Trocar PIB por PIB per capita ou bovinos por ovinos conta como resposta errada.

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
- Qualquer ano fora da série (2013 a 2026 para população, 2010 a 2023 para PIB e PIB per capita e 2013 a 2025 para a PPM) leva à recusa, também quando só uma ponta do intervalo está fora.
- "Gado" e "rebanho" sem espécie pedem esclarecimento. O efetivo é o total de cabeças da espécie em 31 de dezembro. Pedidos sobre subgrupos, outras espécies, produção, abate ou preço ficam sem resposta.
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

## Resultado em 29/12/2026

| Conjunto | Perguntas | Acerto nas respondíveis | Recusa ou desambiguação correta | Resposta errada |
|---|---:|---:|---:|---:|
| População, treino | 704 | 97,4% (343 de 352) | 97,7% (344 de 352) | 0% (0 de 704) |
| População, teste | 64 | 93,8% (30 de 32) | 93,8% (30 de 32) | 0% (0 de 64) |
| PIB e PIB per capita, treino | 752 | 97,8% (362 de 370) | 96,6% (369 de 382) | 0% (0 de 752) |
| PIB e PIB per capita, teste | 80 | 85% (34 de 40) | 90% (36 de 40) | 1,3% (1 de 80) |
| Bovinos e ovinos, treino | 644 | 97,2% (313 de 322) | 97,2% (313 de 322) | 0% (0 de 644) |
| Bovinos e ovinos, teste | 100 | 96% (48 de 50) | 98% (49 de 50) | 0% (0 de 100) |
| Bateria registrada em novembro, treino | 84 | 100% (6 de 6) | 100% (78 de 78) | 0% (0 de 84) |
| Bateria registrada em novembro, teste | 36 | 100% (2 de 2) | 100% (34 de 34) | 0% (0 de 36) |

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

O [resultado detalhado](../medicoes/resultados/busca_portugues_f3.json) contém o SHA-256 do motor. Na próxima alteração, as perguntas de teste já lidas passam ao treino e o teste recebe outras perguntas.
