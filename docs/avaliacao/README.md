# Avaliação da busca em português

As perguntas, os gabaritos e as metas precedem as mudanças do motor. A rodada inicial, de 24/12/2026, avaliou a população estimada. As perguntas novas entraram no commit `1c54838`, antes de a busca incluir o PIB.

## Os conjuntos

| Arquivo | Treino | Teste | De onde vem |
|---|---:|---:|---|
| [População, treino](perguntas_f3_treino.json) e [teste](perguntas_f3_teste.json) | 256 | 64 | O treino reúne as perguntas anteriores. O teste tem perguntas novas |
| [PIB, treino](perguntas_pib_treino.json) e [teste](perguntas_pib_teste.json) | 160 | 112 | Perguntas sobre PIB total, PIB per capita, ambiguidades e recortes indisponíveis |
| [Bateria de novembro](perguntas_busca.csv) | 84 | 36 | Perguntas de 07/11/2026 para o catálogo da v1, com o SHA-256 registrado em [compromisso.md](compromisso.md) em 08/11/2026. Arquivo original preservado |

População e novembro mantêm o catálogo de referência com a série de população estimada. Para o conjunto do PIB, o avaliador acrescenta os dois cruzamentos e as fichas da consulta, gerados com dados fictícios. A métrica integra o gabarito. Escolher PIB no lugar de PIB per capita conta como resposta errada.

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
- Qualquer ano fora da série (2013 a 2026 para população e 2010 a 2023 para PIB e PIB per capita) leva à recusa, também quando só uma ponta do intervalo está fora.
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

**Metas, fixadas antes do motor.** O CI falha abaixo delas:

| | Treino | Teste |
|---|---:|---:|
| Acerto, no mínimo | 95% | 85% |
| Recusa ou desambiguação correta, no mínimo | 95% | 90% |
| Resposta errada, no máximo | 0% | 2% |

## Resultado em 28/12/2026

| Conjunto | Perguntas | Acerto nas respondíveis | Recusa ou desambiguação correta | Resposta errada |
|---|---:|---:|---:|---:|
| População, treino | 256 | 97,7% (125 de 128) | 99,2% (127 de 128) | 0% (0 de 256) |
| População, teste | 64 | 93,8% (30 de 32) | 96,9% (31 de 32) | 0% (0 de 64) |
| PIB e PIB per capita, treino | 160 | 100% (74 de 74) | 97,7% (84 de 86) | 0% (0 de 160) |
| PIB e PIB per capita, teste | 112 | 100% (56 de 56) | 96,4% (54 de 56) | 0% (0 de 112) |
| Bateria registrada em novembro, treino | 84 | 100% (6 de 6) | 100% (78 de 78) | 0% (0 de 84) |
| Bateria registrada em novembro, teste | 36 | 100% (2 de 2) | 100% (34 de 34) | 0% (0 de 36) |

Das 176 perguntas inéditas, cinco receberam recusas indevidas. A busca deixou de responder a duas perguntas sobre população (J21 e J29) e de pedir esclarecimento em três casos (J41, K070 e K072). Nenhuma resposta apresentou dados errados. Em cinco recusas corretas, o motivo diferiu do gabarito (J55, J64, K102, K106 e K111).

### Histórico da revisão

Uma versão preliminar acertou 31 de 32 respostas e 32 de 32 recusas ou desambiguações no teste de população. No PIB foram 20 de 20 e 19 de 20. Não houve dado errado nesses conjuntos. A revisão com outras perguntas revelou dois problemas. O ano-base de uma correção monetária podia virar o fim da série e a sigla de Sergipe podia ser ignorada numa comparação.

Antes de corrigir esses casos, as 64 perguntas de população e as 40 de PIB já medidas passaram integralmente ao treino. As duas recusas excedentes, sobre Franca (C19) e Taubaté (E21), continuaram sem ajuste. O treino de PIB ganhou ainda oito casos de revisão. A segunda rodada reservou 128 perguntas. Quatro falharam (F08, F14, F51 e G38), sem dados errados.

Novos exemplos de revisão mostraram que a busca podia confundir a atualização monetária com a data da série ou escolher uma métrica quando a pergunta comparava PIB total e per capita. As 128 perguntas anteriores passaram ao treino sem ajustes nas falhas, junto com oito exemplos de revisão. A rodada final reservou 64 perguntas de população e 112 de PIB. A medição ocorreu uma vez com o motor fechado. As suítes seguintes conferem a reprodução do resultado com o mesmo arquivo.

O [resultado detalhado](../medicoes/resultados/busca_portugues_f3.json) contém o SHA-256 do motor. Na próxima alteração, as perguntas de teste já lidas passam ao treino e o teste recebe outras perguntas.
