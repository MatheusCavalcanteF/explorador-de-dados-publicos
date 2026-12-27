# Avaliação da busca em português

As perguntas, o gabarito, a pontuação e as metas foram escritos antes de `web/pergunta.js` existir. O histórico do git mostra a ordem: este arquivo e as perguntas vêm num commit, e o motor, no seguinte.

## Os conjuntos

| Arquivo | Treino | Teste | De onde vem |
|---|---:|---:|---|
| [`perguntas_f3_treino.json`](perguntas_f3_treino.json) e [`perguntas_f3_teste.json`](perguntas_f3_teste.json) | 64 | 64 | Escritas em 24/12/2026, para o que está publicado hoje: a população estimada |
| [`perguntas_busca.csv`](perguntas_busca.csv) | 84 | 36 | Escritas em 07/11/2026, para o catálogo inteiro da v1, com o SHA-256 registrado em [`compromisso.md`](compromisso.md) em 08/11/2026. O arquivo entrou aqui sem mudar um byte |

O teste da bateria de novembro é o mais severo dos dois: as 36 perguntas não foram lidas enquanto o motor era escrito. As 64 do teste novo têm a mesma autoria do motor, ainda que venham antes dele, e por isso valem menos como prova.

**Regra de uso.** O motor é ajustado só com o treino. O teste roda depois que o motor está pronto. O que falhar no teste é publicado como falha, sem ajuste para ela.

**A lista de municípios.** Os homônimos são os de verdade: [`tests/fixtures/municipios.json`](../../tests/fixtures/municipios.json) é a lista que o site publica, da DTB 2025, com 5.570 dos 5.571 municípios. Falta só o de código 2204352 (PI), que não tem homônimo nem aparece em pergunta nenhuma. No site, a lista é a completa.

## O que é certo

Uma pergunta tem uma de três respostas certas:

- **Respondível:** a consulta sai com os municípios, o período e o gráfico do gabarito.
- **Ambígua:** o sistema pergunta em vez de escolher. Com nome repetido, as opções trazem todos os municípios daquele nome.
- **Sem resposta:** o sistema recusa e diz por quê.

**Convenções do gabarito**, para as perguntas que não dizem tudo:

- Sem ano, vale o último da série. "Evolução", "histórico" e "ano a ano" pedem a série inteira.
- "Últimos 5 anos" conta do último ano da série para trás, com os anos sem estimativa no meio. "Ano passado" é o anterior ao da pergunta.
- Um município e um ano: número em destaque. Vários municípios num ano: barras. Mais de um ano: linha. Se a pergunta pede barras ou tabela, é o que ela pede.
- 2022 e 2023 não têm estimativa: sozinhos, não têm resposta; dentro de um intervalo, sim, porque a tela mostra a falha.
- Qualquer ano fora de 2013 a 2026 na pergunta leva à recusa, também quando só uma ponta do intervalo está fora.
- Nome que também é de estado (São Paulo, Rio de Janeiro, Goiás) é ambíguo, a menos que a pergunta diga a UF, "cidade" ou "município".
- Nome exato que também começa mais de 30 outros municípios (São José, Santo Antônio) é ambíguo.
- "Santos em 2020" não diz o que se quer saber: é ambígua, ainda que hoje só haja uma métrica.

**A bateria de novembro lida hoje.** Ela supõe internações, óbitos, PIB e educação no ar, e nenhum deles está. A conversão é mecânica, está em [`ferramentas/avaliar_perguntas.mjs`](../../ferramentas/avaliar_perguntas.mjs) e foi fixada só com as linhas de treino:

- Respondível ou de privacidade, sobre a população estimada: continua respondível, se os anos têm estimativa. Sobre qualquer outra métrica: sem resposta.
- Ambígua: certa se o sistema não responder. Vale perguntar ou recusar, porque a maioria é sobre bases que não estão no ar.
- Fora do catálogo: sem resposta.
- O gabarito dela usa tabela quando a pergunta não pede gráfico. Aí vale o gráfico das convenções acima.

## O que se mede

Em cada conjunto, separados:

- **Acerto:** respondíveis com tudo igual ao gabarito, sobre as respondíveis.
- **Recusa ou desambiguação correta:** ambíguas em que o sistema pergunta e sem resposta em que ele recusa, sobre a soma das duas.
- **Resposta errada:** a pergunta não devia ser respondida e foi, ou foi respondida com outro município ou outro período. Sobre todas as perguntas.

Dado certo com outro gráfico não é acerto nem resposta errada, e é contado à parte.

**Metas, fixadas antes do motor.** O CI falha abaixo delas:

| | Treino | Teste |
|---|---:|---:|
| Acerto, no mínimo | 95% | 85% |
| Recusa ou desambiguação correta, no mínimo | 95% | 90% |
| Resposta errada, no máximo | 0% | 2% |

## Resultado

Medido em 24/12/2026, uma vez, com o motor do commit que veio depois deste arquivo. Medido de novo em 27/12/2026, quando a leitura de períodos relativos ("nos últimos 5 anos até 2020", "há um ano") foi corrigida, com as mesmas taxas e as mesmas falhas. E outra vez no mesmo dia, quando o PIB entrou na consulta e só o texto de algumas recusas mudou, de novo com as mesmas taxas e as mesmas falhas:

| Conjunto | Perguntas | Acerto nas respondíveis | Recusa ou desambiguação correta | Resposta errada |
|---|---:|---:|---:|---:|
| Perguntas de dezembro, treino | 64 | 100% (32 de 32) | 100% (32 de 32) | 0% (0 de 64) |
| Perguntas de dezembro, teste | 64 | 93,8% (30 de 32) | 96,9% (31 de 32) | 0% (0 de 64) |
| Bateria registrada em novembro, treino | 84 | 100% (6 de 6) | 100% (78 de 78) | 0% (0 de 84) |
| Bateria registrada em novembro, teste | 36 | 100% (2 de 2) | 100% (34 de 34) | 0% (0 de 36) |

O detalhe de cada falha e o SHA-256 do motor medido estão em [`busca_portugues_f3.json`](../medicoes/resultados/busca_portugues_f3.json). Quando o motor mudar, as perguntas do teste que já foram lidas passam ao treino, e o teste ganha outras. Na correção de 27/12/2026 essa troca não foi feita: os conjuntos são os mesmos, nenhuma pergunta deles motivou a mudança, e a segunda medição do teste já não vale como a de perguntas nunca vistas.
