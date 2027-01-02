[Índice do plano](../plano.md)

## CI e histórico

Os dados não entram no git, e o que está publicado não serve de base para recalcular: as tabelas já estão suprimidas, e somar por cima de célula oculta dá errado. Guardar agregados sem supressão em lugar público também não pode.

**De onde vem cada período:**

| Período | Origem | Por quê |
|---|---|---|
| **Anos abertos:** contêm meses que ainda podem mudar | Recalculados a cada execução, das fontes | O FTP republica as últimas 12 competências, mas a partição é por ano, então cada ano aberto exige todas as suas competências. Hoje são 20 competências; no pior caso, 28. Estimativa: 540 arquivos e ~1,9 GB hoje, 756 arquivos e ~2,6 GB no pior caso, e de 8 a 11 min de download, a partir de 312 arquivos e 880 MB em 223 s, medidos fora do CI |
| **Partições fechadas:** anos que não mudam mais | Censo: arquivo já conferido, guardado em **Release** do próprio repositório. SIH: nada em Release (decidido em 10/11/2026); o que foi publicado de um ano fechado está na superfície no ar, publicada com o site | Só têm dado que já é público no site. Releases: sem limite declarado de total ou banda; cada arquivo abaixo de 2 GiB, até 1.000 por release. Desde 12/11/2026, o ano fechado do SIH é copiado da superfície no ar enquanto as regras e o algoritmo de supressão forem os dela; ver [Superfície pública do SIH](#superfície-pública-do-sih) |
| **Reconstrução:** regra mudou (novo cruzamento, mais anos com detalhe, valor de k) | Todos os anos voltam das fontes, na própria execução: o hash das regras deixa de bater com o da versão no ar | Medido em 12/11/2026, de 2021 em diante: 1.809 arquivos, 5,65 GB, 38 min de coleta (54 min em outra execução do mesmo dia) e de 49 a 61 min no total, com 0,8 GB de disco. Cabe no limite de 6 h por job; ver [Mudança de regra no runner](#mudança-de-regra-no-runner). Subir o k depois de publicar não é mudança suportada: o pipeline bloqueia |

**Quando um mês fecha.** O mês M do SIH fecha quando todas as competências que podem conter altas dele saíram da janela republicada: `M + 5 ≤ última competência − 12`. Em novembro de 2026, com a última competência em 2608, estão fechados os meses até 2503. O ano vira partição fechada quando dezembro fecha. No CAGED, o prazo das declarações acaba em 12 meses, mas as exclusões não têm limite: o ano fecha com a competência de dezembro do ano seguinte, e o que vier depois não conta (ver [Novo CAGED, por município](privacidade-e-supressao.md#novo-caged-por-município)). A defasagem de 5 meses foi medida só nas competências de 2025; se uma competência congelada mudar de tamanho, o pipeline avisa em vez de ignorar.

**A supressão é por partição.** Cada ano é suprimido sozinho, sem margem que atravesse anos. Assim, uma partição fechada nunca precisa ser recalculada, e não há total de vários anos publicado. Cada ano fica numa pasta (`ano=AAAA/<cruzamento>/uf=XX.parquet`) com um `situacao.json`: o que foi publicado, o que não foi e por quê, os testes e cada arquivo com tamanho e SHA-256. A pasta do ano é trocada inteira, de uma vez, e quem lê confere cada arquivo com a lista: arquivo listado que falta para tudo, e linha que falta dentro de um arquivo é zero. **Só existe pasta de ano que passou em todos os testes:** o que reprova no teste de dedução, em internações ou em óbitos, ou no ataque conjunto com a versão no ar, não é gravado, a pasta que uma execução anterior tenha deixado para ele é apagada, e o comando termina com erro. Antes, a partição era gravada mesmo com o teste reprovado, só com a marca na situação. As partições ficam no runner: nenhum Parquet do SIH vai para o site nem para Releases (decidido em 10/11/2026; ver [Superfície pública do SIH](#superfície-pública-do-sih)). As margens de UF e do Brasil, que entre 10/11/2026 e essa decisão iam para `margens/` dentro da partição, saíram dela: a página não as mostra, e a supressão continua a protegê-las como se fossem publicadas.

**Se a fonte sumir.** A superfície no ar continua no site, e o Censo, na Release. Só a reconstrução fica impossível para o período perdido.

**O que a documentação oficial confirma** (lida em 07/11/2026):

| Item | O que diz | Consequência |
|---|---|---|
| Cache do Actions | Entrada sem acesso há mais de 7 dias é removida (padrão; configurável até 90 dias em repositório público). 10 GB por repositório | Um job mensal encontraria o cache vazio no padrão. **Não é fonte de dados:** nem "cópia em cache" do INEP, nem histórico. Desde 20/11/2026, a coleta do INEP usa o cache só para não baixar de novo o arquivo que não mudou: a consulta ao INEP roda sempre, e cada cópia é conferida pelo SHA-256; ver [INEP no runner](#inep-no-runner) |
| Agendamentos | Em repositório público, são desativados após 60 dias sem atividade. A documentação não define "atividade" nem diz se commit do próprio workflow conta | O job grava o manifesto no git todo mês, e a página mostra a idade dos dados. **Se o commit do workflow conta não foi verificado** |
| Atrasos | O agendamento pode atrasar, e na carga alta execuções podem ser descartadas, sobretudo na virada da hora | Execução semanal em minuto quebrado, idempotente, com disparo manual disponível |
| Artefatos | Retenção de 1 a 90 dias em repositório público; download exige acesso de leitura | Nada sem supressão vira artefato, nem aparece em log |
| Runner público | 4 CPUs, 16 GB de RAM, 14 GB de disco, 6 h por job. Relida em 08/11/2026: os mesmos números; Releases com até 1.000 arquivos de menos de 2 GiB, sem limite de total nem de banda. Relida em 12/11/2026: os mesmos 4 CPUs, 16 GB e 14 GB, e "Each job in a workflow can run for up to 6 hours of execution time. If a job reaches this limit, the job is terminated and fails" | Executado na F1b; ver [SIH no runner](#sih-no-runner) |

**Releases: não achar é diferente de não conseguir consultar.** O `Publicar` pede a lista de Releases uma vez, pela API do GitHub (`python -m pipeline releases`). O que não está na lista não existe, e a execução segue: primeira coleta do Censo. Qualquer outra resposta, falha de rede, arquivo que falta numa Release que existe, ou tamanho e SHA-256 diferentes dos que a Release registra param o job antes da coleta, e o site anterior continua no ar. Antes, uma falha da consulta era lida como Release inexistente, e a coleta seguia sem a partição congelada do Censo. O resultado fica em `consulta.json`. Além do Censo, só as finanças municipais usam Releases, com uma regra própria: a falha delas é isolada (ver [Release mensal do Siconfi](#release-mensal-do-siconfi)).

### Falha isolada por base

**Decidido em 16/11/2026: uma base que reprova no contrato não para o site inteiro.** O mecanismo é um só, em `pipeline/isoladas.py`, e as bases que ele cobre estão no catálogo, em `isoladas`, com todos os arquivos que cada uma põe no site. Hoje é a população por município e ano; o SIH entra quando for ao site, com o arquivo da superfície. O PIB, a agropecuária, o CNES, o TSE, a educação e o SIM com o SINASC, que têm catálogo próprio, entram na lista quando `catalogo/pib.yaml`, `catalogo/agropecuaria.yaml`, `catalogo/cnes.yaml`, `catalogo/tse.yaml`, `catalogo/educacao.yaml` e `catalogo/sim_sinasc.yaml` mandam publicar. Os seis mandam desde 26/12/2026 (ver [As seis bases no `Publicar`](#as-seis-bases-no-publicar)). O Siconfi segue o mesmo caminho por `catalogo/siconfi.yaml`, ligado em 27/12/2026 (ver [Release mensal do Siconfi](#release-mensal-do-siconfi)).

- **A coleta segue sem a base.** Contrato reprovado (`ErroDeContrato`) ou fonte sem resposta (`ErroDeRede`) na série tiram só a série da coleta, e o motivo vai para `build/coleta/reprovadas.json`, que a coleta grava mesmo vazio e começa do zero a cada execução. Qualquer outro erro sobe e para o job.
- **A base que reprovou fica com o que está no ar** (`python -m pipeline manter`, logo antes do site). Cada arquivo dela é baixado do site, com uma marca de consulta no endereço, e o SHA-256 e o tamanho são conferidos com `manifesto/publicado.json`, o registro da última publicação. Batendo todos, eles entram no site novo como estão, byte a byte, e o manifesto continua com o registro da série que descreve esses arquivos: é com ele que a coleta seguinte compara.
- **Sem versão anterior, a base sai do site.** É o caso de 22/11/2026, primeira coleta da série no runner: o manifesto ainda não tem `publicado.json`, e o site não tem a série. Cópia que não confere com o manifesto, `404` ou site sem resposta também tiram a base, com o motivo; nada é gravado de uma cópia que não passou, nem a outra metade da base.
- **As séries do PIB na consulta não são arquivos da base** (27/12/2026). O build as tira do `pib.parquet` que foi ao site, publicado ou mantido, e as grava em `dados/consulta/`. O manifesto não as registra, e `manter` não as pede: a versão mantida que ainda não as tinha ganha as dela (ver [PIB na consulta](arquitetura.md#pib-na-consulta)).
- **O resto do site é construído e publicado normalmente**, e o build grava em `build/coleta/publicado.json` o que foi ao ar de cada base (publicada, mantida ou fora), com o SHA-256 de cada arquivo. O manifesto o guarda no git. Uma base que saiu do site guarda a última versão publicada, para quem vier depois saber que ela já esteve no ar.
- **A execução termina vermelha**, no último passo do `Publicar`, o mesmo das falhas de alcance, hospedagem e leitor, com uma linha que diz o que reprovou, por quê e o que foi ao ar no lugar.

**O que continua parando tudo** é o que indica problema do próprio build: a falha dos testes sem rede, o site acima do limite de tamanho, um erro de programação, ou um estado que o mecanismo não espera (`ErroDeIsolamento`), como base reprovada que o catálogo não lista, base que não reprovou e não foi construída, ou arquivo mantido que muda entre a conferência e o build. A lista de municípios, a estimativa e o Censo também param tudo: todas as páginas saem deles, e a série também (a cobertura confere com a DTB, e o último ano, com a estimativa). A falha de um deles deixa o site inteiro como está, que é a mesma regra aplicada a todos os arquivos de uma vez.

**O que o mecanismo não cobre ainda.** No `Publicar`, o passo do SIH ainda termina com erro quando um ano reprova; ele só roda com `publicacao.site: true`, e a superfície ainda não vai ao site. Quando for, o passo grava a reprovação em `reprovadas.json`, juntando à da coleta.

**Decidido em 18/11/2026, para cada base:**

- **Lista de municípios, estimativa e Censo:** continuam parando tudo, como no parágrafo acima.
- **SIH: uma vez publicado, nunca é tratado como primeira publicação.** A consulta à versão no ar lê o `publicado.json`. Se ele diz que o SIH já foi ao ar e a cópia do site não confere ou não responde, só o SIH bloqueia, e o resto do site publica. Hoje, um `404` com o site respondendo é lido como primeira publicação, sem o ataque conjunto com a versão que esteve no ar; com a regra, isso só vale quando o manifesto não registra publicação anterior do SIH. Fica para o passo que leva o SIH ao site; não foi implementado agora.
- **Série de população:** cópia que não confere com o manifesto sai do site, e o job fica vermelho, como já faz o mecanismo de 16/11/2026.

**Educação, em 24/12/2026** (ligada em 26/12/2026):

- **Só o INEP é isolado.** INEP que não responde, certificado que não fecha e arquivo que não passa no contrato, na consulta ou na coleta (`--isolar`), vão para `reprovadas.json` com o id `inep_educacao`. O `Publicar` pula os passos seguintes dela, inclusive o que guarda o cache, que ficaria pela metade com a chave de um inteiro.
- **Privacidade nunca é.** Supressão, teste de dedução, consulta à versão no ar, ano congelado que saiu do catálogo e regra errada param tudo, e o site anterior continua no ar. `ErroDeVersoes`, da versão no ar, é um `ErroDeContrato`: por isso o isolamento fica em volta dos pedidos ao INEP, e não de um comando inteiro.
- **Ano publicado do Censo Escolar fica congelado,** por decisão de 27/12/2026 (ver [Educação](privacidade-e-supressao.md#educação-brasil-2024)). A consulta e a coleta deixam de fora os anos que têm arquivo em `manifesto/publicado.json` (`--manifesto`), e as tabelas copiam esses anos da versão no ar. O manifesto diz quais são sem nenhum pedido, e por isso a ordem dos passos não mudou: a versão no ar continua sendo baixada depois da coleta. A execução semanal pede ao INEP só as três planilhas do Ideb e o ano que entrar, e o cache guarda só isso.
- **A versão no ar precisa ser a do manifesto,** como no SIM e no SINASC. A coleta tirou dele a lista dos anos que ficam de fora, e é dele que vem a data dos anos publicados até 27/12/2026, que o `educacao.json` daquela versão não diz. Se uma execução publicar o site e cair antes de gravar o manifesto, a seguinte para aqui: rodar de novo os jobs que falharam na anterior o grava.
- **A lista de arquivos é a da versão.** São o `educacao.json` e os Parquets que ele lista, e mudam com os anos e com as tabelas que passam no critério. `manter` baixa os que o manifesto registra, confere o SHA-256 de cada um e lê a cópia inteira como a página faria. A versão mantida é a mesma, byte a byte, e as páginas dizem a data em que ela foi coletada.
- **A cópia que o catálogo de hoje não descreve sai do site:** outro `k`, critério, ressalva ou unidade, ou planilha do Ideb que o catálogo não lista mais. Um ano novo no catálogo não a tira: a página mostra os anos que ela tem. Ano congelado que o catálogo perdeu também não: aí o job para. Vale conferir se o INEP responde antes de mandar uma mudança que a tiraria, porque os anos congelados só existem nela.
- **Uma vez publicada, nunca mais é a primeira publicação.** É a regra decidida para o SIH em 18/11/2026. Os anos congelados só existem nos arquivos da versão que saiu, e coletar tudo de novo daria uma segunda versão deles: um `404` com registro no `publicado.json` para o job até alguém os devolver. O registro fica mesmo se a educação for desligada. A diferença para o SIH: aqui a trava para o `Publicar` inteiro, e o resto do site volta a sair com `publicacao: {site: false}`.

**Agropecuária, em 25/12/2026** (ligada em 26/12/2026):

- **Só a fonte é isolada.** API que não responde ou recusa o runner, resposta que não passa no contrato e ano que o catálogo ainda não tem vão para `reprovadas.json` com o id `ibge_agropecuaria` (`--isolar`). Regra errada no catálogo, lista de municípios ruim e erro de programação param tudo. Não há supressão nem ataque conjunto: é agregado oficial, e voltar depois de uma falha é só publicar de novo.
- **São 27 arquivos:** o `agropecuaria.json` e os 26 Parquets do catálogo, em `dados/agropecuaria/`. `manter` só pede ao site o que está nessa lista: um caminho a mais no manifesto tira a base, sem nenhum pedido.
- **A versão mantida é a mesma, byte a byte**, e as páginas dizem a data em que ela foi coletada. A que o catálogo de hoje não descreve mais, por um produto, um ano ou uma ressalva que mudou, sai do site.
- **Duas falhas da fonte escapavam do isolamento** e foram corrigidas antes de ligar: resposta em gzip que não abre, que agora é falha de rede, com nova tentativa; e data de modificação ausente ou em outro formato, que a coleta aceitava e só quebrava na construção do site.
- **A coleta tem prazo de 30 min, dentro dos 60 do job.** A coleta da agropecuária levou de 118 s a 1.087 s no runner. Com mais de 30 min, ela reprova como falha da fonte (ver [As seis bases no `Publicar`](#as-seis-bases-no-publicar)).

**CNES, em 25/12/2026** (ligado em 26/12/2026):

- **Só a fonte é isolada.** S3 que não responde ou recusa o runner, arquivo que não passa no contrato e arquivo de leitos de um ano que o catálogo ainda não tem vão para `reprovadas.json` com o id `ms_cnes` (`--isolar`). Regra errada no catálogo, lista de municípios ruim e erro de programação param tudo. Não há supressão nem ataque conjunto: a contagem é de leitos e de estabelecimentos.
- **São três arquivos:** `cnes.json`, `leitos.parquet` e `estabelecimentos.parquet`, em `dados/cnes/`. `manter` só pede ao site o que está nessa lista, e a cópia para o site só leva os três, com o SHA-256 que as páginas usaram, mesmo que haja outro arquivo na pasta.
- **O cadastro de origem não fica no disco do runner.** Ele tem nome e contato de quem atende como pessoa física. No `Publicar`, a coleta roda sem `--cache`, e o motivo de uma reprovação, que é público, diz a linha e o município, e nunca o nome.
- **Quando sair o arquivo de leitos de 2027, a coleta reprova de propósito** até o catálogo ser revisado. O de 2026 foi criado em 29/01/2026. Até lá, o site fica com a versão que está no ar, e cada execução termina vermelha. Depois da revisão, a versão antiga não serve mais para a página: se a coleta falhar justo nessa hora, o CNES sai do site até uma coleta passar.
- **Uma falha da fonte escapava do isolamento** e foi corrigida antes de ligar: `.zip` estragado de um jeito que o leitor não chama de `.zip` ruim, como o que perdeu o começo ou o marcado como cifrado, pararia o `Publicar` inteiro. O teste troca cada bit de um `.zip` pequeno e o corta em cada ponto.
- **A data das páginas anda a cada publicação.** O cadastro é refeito todo dia, e a data dele é a que a página mostra: ligado, o CNES muda o `lastmod` das 5.571 páginas de município em cada execução que passa.

**TSE, em 26/12/2026** (ligado no mesmo dia):

- **Só a fonte é isolada.** CDN que não responde ou recusa o runner e arquivo que não passa no contrato vão para `reprovadas.json` com o id `tse_resultados` (`--isolar`). Regra errada no catálogo, lista de municípios ruim e erro de programação param tudo. Não há supressão nem ataque conjunto: são totais oficiais de apuração.
- **São cinco arquivos:** `tse.json`, `votacao.parquet`, `partidos_2022.parquet`, `partidos_2024.parquet` e `partidos_2026.parquet`, em `dados/tse/`. `manter` só pede ao site o que está nessa lista, e a cópia para o site só leva os cinco, com o SHA-256 que as páginas usaram, mesmo que haja outro arquivo na pasta.
- **Uma nova totalização pode reprovar a coleta de propósito.** Se os aptos, o comparecimento ou os votos válidos do cargo conferido deixarem de ser os do catálogo, o site fica com a versão que está no ar, e cada execução termina vermelha até alguém conferir e revisar o catálogo. Revisão que mude ressalva ou eleição tira a versão antiga da página se a coleta falhar justo nessa hora.
- **Três falhas da fonte escapavam do isolamento** e foram corrigidas antes de ligar: `.zip` que perdeu o começo; data de modificação ou de geração ausente, que a coleta aceitava e só quebrava na construção do site; e partido sem sigla. O teste troca cada bit de um `.zip` pequeno e o corta em cada ponto.
- **A data das páginas anda a cada publicação,** como no CNES. O TSE gera os arquivos de novo quase todo dia, mesmo sem mudar voto nenhum, e a página mostra quando cada um foi gerado.

**INPE, em 27/12/2026** (pronto e desligado):

- **Só a fonte é isolada.** Servidor que não responde ou recusa o runner, página que deixa de declarar a CC BY-SA 4.0 e arquivo que não passa no contrato vão para `reprovadas.json` com o id `inpe_meio_ambiente` (`--isolar`). Regra errada no catálogo, lista de municípios ruim e erro de programação param tudo. Não há supressão nem ataque conjunto: são áreas e detecções por satélite.
- **São quatro arquivos:** `inpe.json`, `licenca.txt`, `prodes.parquet` e `focos_satelite_referencia.parquet`, numa pasta só deles. `manter` só pede ao site o que está nessa lista, e a cópia para o site só leva os quatro, com o SHA-256 que as páginas usaram. A coordenada dos focos só existe na memória da coleta.
- **Duas mudanças da origem reprovam de propósito:** o PRODES com outra data de atualização, porque o INPE revê também os anos antigos, e um ano novo de focos na listagem. Até o catálogo ser revisado, o site fica com a versão que está no ar, e cada execução termina vermelha. Depois da revisão, a versão antiga não serve mais para a página: se a coleta falhar justo nessa hora, o INPE sai do site até uma coleta passar.
- **O que a página confere antes de publicar.** No PRODES, a soma das UFs e a dos municípios precisam ser o total nacional, com a folga só do arredondamento e da tolerância de cada UF. Numa coleta nova, os municípios dos focos precisam ser os da DTB do build, código por código. A versão mantida pode ser de uma malha anterior.
- **A data da coleta é a do INPE,** e não a do IBGE. O manifesto a guarda em UTC, e o aviso de base reprovada mostra o dia de Brasília, como a página.
- **A data das páginas quase não anda.** Ela é a da atualização do PRODES ou a do arquivo anual de focos mais novo. A página de estatísticas, que muda todo dia, só serve de conferência e não conta.
- **Ensaiado numa máquina local, em 27/12/2026,** com a coleta de verdade e o catálogo ligado só numa cópia, junto com as outras sete: 5.684 arquivos e 501,0 MB, para um limite de 1 GB. Construir levou 43 s. Na execução seguinte, com a conexão ao INPE recusada, os quatro arquivos vieram da versão anterior, e o site saiu igual, fora o `versao.json`.
- **Ainda não visto no GitHub:** a coleta dentro do `Publicar`. Medida à parte, ela levou 68 s (ver [INPE no runner](#inpe-no-runner)).

### As seis bases no Publicar

**Ligadas em 26/12/2026:** educação, PIB, agropecuária, CNES, SIM com SINASC e eleições, com `publicacao: {site: true}` no catálogo de cada uma. O Siconfi foi ligado em 27/12/2026 e entra na próxima publicação (ver [Release mensal do Siconfi](#release-mensal-do-siconfi)). SIH, Novo CAGED, SINISA, SINESP e INPE continuam desligados, e o do INPE é o único deles com a publicação pronta.

**No ar desde 26/12/2026.** A primeira publicação com as seis foi a execução [52020404742](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/52020404742), disparada à mão no commit `150430d`: 32 min 11 s do disparo ao fim, nenhuma base reprovada, e o manifesto no commit `dc3ccd9`. Uma execução só, com os tempos que o GitHub registra em cada passo:

| Etapa | Previsto num dia comum | Medido |
|---|---:|---:|
| Testes sem rede | 230 a 310 s | 119 s |
| Coleta do IBGE (municípios e população) | | 35 s |
| Alcance das outras fontes | | 13 s |
| PIB | | 16 s |
| Agropecuária | 118 s | **905 s** |
| CNES | | 15 s |
| TSE | | 56 s |
| PIB, CNES e TSE somados | 84 s | 87 s |
| Educação: consulta e coleta, com o cache do INEP | 54 s | 12 s + 44 s |
| Educação: tabelas, supressão e motores | 220 s | 213 s |
| SIM e SINASC: coleta, supressão e motores | 268 s | 349 s |
| Dependências dos motores e construção do site | cerca de 1 min 30 s | 15 s + 21 s |
| Empacotar e enviar o artefato do Pages | não medido | 9 s |
| **Job `construir`** | **cerca de 20 min** | **31 min 0 s** |
| Job `publicar` (o deploy, 25 s) | | 29 s |
| Job `conferir` | | 21 s |

- **Com o limite antigo, de 30 min, esta execução teria sido cancelada.** Dos 60, sobraram 29.
- **A agropecuária levou metade do job.** Foram 905 s, contra 118 s dois dias antes, também no runner. A coleta local do mesmo dia levou 894 s, o que aponta para a API do IBGE. O prazo dela é de 1.200 s, e sobraram 295. Se passar disso, ela reprova sozinha e fica com a versão que está no ar.
- **O tamanho do site não pesou no deploy:** 25 s, para um limite de 10 min do Pages.
- **Ainda não rodou no runner** a execução em que a educação e o SIM com o SINASC copiam da versão no ar os anos publicados.

**O job `construir` passou de 30 para 60 minutos.** A conta foi feita antes da primeira publicação, somando medições à parte no runner:

| Etapa | Dia comum | Pior caso somado |
|---|---:|---:|
| Testes sem rede, medidos no CI em 26/12/2026 | 230 a 310 s | 310 s |
| Lista de municípios, população, alcance e o resto do job de antes, medido em 23/12/2026 | 73 s | 73 s |
| PIB, CNES e TSE | 84 s | 84 s |
| Agropecuária | 118 s | 20 min, o prazo da coleta na época |
| Educação: consulta e coleta, na primeira publicação | 54 s, com o cache do INEP | 14 min, com o cache vazio |
| Educação: tabelas, supressão e motores, na primeira publicação | 220 s | 220 s |
| SIM e SINASC, com a supressão e os motores, na primeira publicação | 268 s | 268 s |
| Dependências dos motores e construção do site | cerca de 1 min 30 s | cerca de 1 min 30 s |
| **Soma** | **cerca de 20 min** | **cerca de 51 min** |

- **A agropecuária tem prazo.** Em 26/12/2026, com a API do IBGE lenta, a coleta levou 894 s numa máquina local, contra 118 s no runner dois dias antes. Servidor lento não é falha, então nada o isolava: se ele fosse mais lento, o job estouraria o limite, e nenhuma base seria publicada. Desde então, a coleta com `--isolar` que passa do prazo (`PRAZO_S`, em `pipeline/agropecuaria.py`) é falha da fonte: a agropecuária fica com a versão que está no ar, e o resto segue.
- **O prazo dela passou de 20 para 30 min em 02/01/2027.** Nas três publicações de 26 e 27/12/2026, a coleta levou 905 s, 1.087 s e 720 s no runner: faltaram 113 s para a segunda reprovar por lentidão. Com 30 min, o pior caso fica em cerca de 47 min: 362 s de testes, 73 s da parte comum, 84 s de PIB, CNES e TSE, 30 min da agropecuária, 48 s da educação, 334 s do SIM e SINASC e uns 90 s das dependências e do site. A conta vale enquanto a educação não tiver ano novo para baixar.
- **Com 30 minutos, o pior caso não cabia.** Com 60, sobram uns 9. É a conta da primeira publicação: depois dela, na educação e no SIM com o SINASC, ano publicado não é baixado nem refeito. Se o limite estourar, o job é cancelado, e o site inteiro fica como está.
- **O cache pode estar vazio numa execução comum.** O GitHub apaga a entrada que passa de 7 dias sem uso, e o `Publicar` roda uma vez por semana, com atraso que varia. Uma execução que comece mais tarde que a anterior pode não achar o cache.
- **Memória e disco cabem.** O maior pico é o do SIM e SINASC, 3,8 GB, num runner de 16 GB. As etapas rodam uma de cada vez.

**Na primeira publicação,** `manifesto/publicado.json` só registrava a população por ano. As duas bases com supressão perguntam ao site pela versão no ar. O `404` com o site respondendo e sem registro no manifesto é a primeira publicação, e a coleta segue com todos os anos, porque não há versão anterior. Conferido em 26/12/2026 contra o site de verdade, com o manifesto de hoje: as duas consultas responderam "primeira publicação". Se uma fonte falhar justo nessa execução, a base dela fica fora, sem registro, e a seguinte ainda é a primeira. `tests/test_seis_bases_ligadas.py` roda os passos do próprio `publicar.yml` com as seis ligadas: a primeira publicação, a seguinte, cada fonte fora do ar e todas de uma vez.

**Tamanho, no ensaio local com as fontes de verdade:** 5.672 arquivos e 426,0 MB, para um limite de 1 GB no GitHub Pages. As páginas de município são quase tudo, e os arquivos de dados somam 27,4 MB. A mediana da página é de 71,4 KB (17,0 KB com gzip), e a maior tem 78,1 KB. Construir o site levou 42 s, e a sequência inteira, sem os testes, 26 min 42 s, com o cache do INEP vazio e a API do IBGE lenta. As medidas anteriores da página, base a base, usavam a educação até 2024: com 2025, a maior ganha 1,6 KB.

**As conferências depois do deploy não mudam.** Endereço, gzip, `Range`, `HEAD`, a página de Santos, o sitemap, o leitor e os links oficiais continuam sobre a população e uma página, que agora é maior. Nada confere no ar os Parquets das seis bases logo depois do deploy: na execução seguinte, os da educação e os do SIM com SINASC são baixados e conferidos com o SHA-256, e os das outras, só se a fonte falhar.

### Release mensal do Siconfi

**Ligada em 27/12/2026, e ainda fora do site.** A primeira Release `siconfi-atual` saiu nesse dia, na execução [52032633011](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/52032633011) do `Coletar Siconfi`, que passou em 3 h 8 min 35 s (ver [Siconfi no runner](#siconfi-no-runner)). `catalogo/siconfi.yaml` está com `publicacao: {site: true}`, e as finanças entram no site no próximo `Publicar`. **Ainda não visto no GitHub:** a leitura da Release dentro do `Publicar`, e a troca de uma Release antiga por uma nova, porque esta foi a primeira.

**A coleta sai do `Publicar`.** São 3 h 6 min 44 s, porque a API do Tesouro pede uma consulta por segundo. `coletar-siconfi.yml` roda todo dia 5, às 03:23 UTC, e à mão, com limite de 300 min. Os passos são: testes do Siconfi, lista de municípios pela DTB, coleta com o contrato, conferência dos arquivos como a página os lê e, só no fim, a troca da Release `siconfi-atual`. Falha em qualquer passo deixa a Release como estava. A nota dela diz o dia da coleta, quantos municípios têm dado em cada ano e a licença, com a atribuição.

**A troca não mostra metade de cada versão** (`trocar`, em `pipeline/release.py`):

1. A versão nova sobe inteira num rascunho, que só quem escreve no repositório vê. Cada arquivo é conferido pelo tamanho e pelo SHA-256 que o GitHub devolve. Se um envio falha, o rascunho é apagado, e tudo recomeça, até três vezes.
2. A Release antiga vira rascunho, e a nova é publicada na mesma tag. São dois pedidos seguidos, porque duas Releases publicadas não dividem uma tag. Entre eles, a tag fica sem Release: quem ler nesse instante vê uma ausência, e não uma mistura.
3. A antiga só é apagada com a nova no ar. Se a publicação falha, a nova é apagada e a antiga volta. Se nem isso der, as duas ficam inteiras como rascunho, e a execução seguinte publica e limpa o que sobrou.

O `gh release upload --clobber` não serve aqui: ele apaga e sobe um arquivo por vez. E a troca depende de as Releases do repositório poderem ser apagadas: com "immutable releases" ligado, o GitHub não deixa reusar a tag.

**No `Publicar`, a leitura é isolada.** Com o catálogo ligado, um passo pede a lista de Releases e baixa os oito arquivos: `siconfi.json`, `licenca.txt` e seis Parquets, uns 9 MB. Eles só vão para `build/siconfi` depois de tudo conferido: a lista exata, o tamanho e o SHA-256 da Release, o SHA-256 do `siconfi.json`, o esquema, as somas no centavo, a licença no `licenca.txt` e dentro de cada Parquet, e o catálogo de hoje. No ensaio local, com os arquivos de verdade e sem contar a rede, isso levou 1,4 s.

- **O que não passa é falha da fonte:** API ou download que falha, Release que não existe, arquivo a mais ou a menos, conteúdo que não confere ou catálogo que mudou desde a coleta. Uma segunda leitura, 20 s depois, cobre a troca que acontece no meio. Se ela também falha, o motivo vai para `reprovadas.json` com o id `stn_siconfi_dca`, o site fica com a versão que está no ar, e a execução termina vermelha.
- **Regra errada no catálogo e erro de programação continuam parando tudo.** Não há supressão nem ataque conjunto: são contas públicas, sem registro de pessoa.
- **Município que entra na lista do IBGE depois da coleta não reprova a base.** A página dele diz que a coleta do Siconfi não o traz, e a coleta do mês seguinte resolve. Reprovar não ajudaria: a versão que está no ar também não o teria.
- **A data é a da coleta mensal.** As páginas, o `lastmod` do sitemap e o `coletado_em` do manifesto usam o dia em que o Siconfi foi lido, e não o da execução semanal.
- **Mudar ano, tabela, ressalva ou licença no catálogo invalida a Release e a versão que está no ar.** Dispare o `Coletar Siconfi` logo depois: até ele terminar, uma execução do `Publicar` tira as finanças do site.
- **O job que lê não escreve.** O `construir` continua só com `contents: read`; a escrita é do workflow mensal, e o token só vai para `api.github.com` e `uploads.github.com`.

**Ensaio com as sete bases, em 26/12/2026,** com os 56 arquivos das seis que estão no ar, baixados do site e conferidos com o manifesto, e a coleta local do Siconfi passando por uma Release simulada: 5.680 arquivos e 500,7 MB, para 427,3 MB sem ele. A página mediana tem 83,1 KB (20,1 KB com gzip), e a maior, 90,6 KB, para um limite de 100 KB. Os oito arquivos chegaram ao site iguais, byte a byte. Construir levou 40 s. Com o Siconfi desligado, os 5.672 arquivos são os mesmos, byte a byte, que o código anterior gera.

**Como foi ligada, em 27/12/2026:**

1. O `Coletar Siconfi` rodou na `main`, à mão, e publicou a Release com os oito arquivos.
2. A Release foi conferida sem baixar os Parquets de novo. O runner os leu e aprovou antes da troca (`conferir`). O tamanho e o SHA-256 que o GitHub dá para cada um são os do `siconfi.json`, e o `siconfi.json` e o `licenca.txt` da Release batem com o catálogo já ligado. A leitura completa (`baixar`), com a Release de verdade, fica para o próximo `Publicar`.
3. A chave mudou em `catalogo/siconfi.yaml`, e os caminhos e as colunas entraram em [Dados abertos](arquitetura.md#dados-abertos-e-caminhos-estáveis) e no README. `tests/test_seis_bases_ligadas.py` roda os passos do `publicar.yml` com o catálogo do repositório e as sete bases, inclusive as finanças entrando com as outras seis já no ar, com a Release e sem ela. O modo desligado continua testado, em cópias do catálogo.

O `siconfi.json` desta Release diz `publicacao: {site: false}`, porque a coleta rodou antes de a chave mudar. O campo registra o catálogo do dia da coleta e não entra na conferência: a Release serve, e um teste cobre o caso.

### O que é isolado no SIM e no SINASC

Em 25/12/2026, e ligada em 26/12/2026. A coleta lê registros de pessoas e o resultado tem supressão, então a linha entre falha da fonte e falha de privacidade está no código (`pipeline/sim_sinasc.py`), e não só na lista de erros:

| O que falha | O que acontece |
|---|---|
| S3 ou FTP fora do ar ou recusando o runner; `.zip` ou `.dbc` corrompido, truncado ou cifrado; coluna que mudou; mês que falta; ano que o DATASUS promoveu, acrescentou ou tirou dos definitivos; ano que entra com outro total de registros | **Isolado.** O motivo vai para `reprovadas.json` com o id `ms_sim_sinasc`, a base fica com a versão que está no ar, e a execução termina vermelha |
| Consulta ou conferência da versão no ar (`ErroNoAr`) | **Para o job** antes do site, e o site anterior continua no ar |
| Catálogo que contradiz um ano congelado: ele saiu de `fechados`, ou o total é outro | **Para o job**, do mesmo jeito, também com o DATASUS fora do ar |
| Supressão, os dois motores, critério de publicação, `scipy` que falta | **Para o job**, do mesmo jeito |
| Regra errada no catálogo, lista de municípios ruim, arquivo acima do limite, erro de programação | **Para o job**, do mesmo jeito |

- **A linha é um lugar, e não um tipo de erro.** `--isolar` só envolve `ler_da_origem`, que faz todos os pedidos e o contrato de todos os arquivos antes de a supressão começar. `ErroDeVersoes`, da versão no ar, é um `ErroDeContrato`, e um filtro por tipo o trataria como falha da fonte. O catálogo que contradiz um ano congelado é conferido ali, antes do primeiro pedido, e para o job porque `ErroDeRegras` nunca é falha da fonte. Os testes levantam cada tipo de erro em cada etapa depois da leitura, e o job para em todas.
- **O comando recusa duas combinações.** `--isolar` sem `--no-ar`, que coletaria de novo os anos já publicados, e `--isolar` com `--cache`, que deixaria registros de pessoas no disco do runner. O cache do Actions, que o INEP usa, não existe para esta base.
- **A versão no ar precisa ser a do manifesto.** `python -m pipeline.sim_sinasc_no_ar consultar` baixa os três arquivos de `dados/sim_sinasc/`, confere tamanho e SHA-256 com o `sim_sinasc.json` e com o `publicado.json`, e só grava a pasta quando tudo bate. Um `404` só é a primeira publicação se o manifesto não registrar versão nenhuma. Se uma execução publicar o site e cair antes de gravar o manifesto, a seguinte para aqui: rodar de novo os jobs que falharam na anterior grava o manifesto.
- **Uma consulta curta vem antes.** Ela pergunta ao S3 e ao FTP que anos existem, sem baixar arquivo. Se falhar, `segue=false` pula a versão no ar, as dependências e a coleta.
- **Ano publicado fica congelado,** por decisão de 27/12/2026 (ver [Óbitos e nascidos vivos, entre versões](privacidade-e-supressao.md#óbitos-e-nascidos-vivos-entre-versões)). Todo ano fechado que está no ar é copiado de lá, e o arquivo dele não é pedido ao DATASUS: uma revisão não reprova nada, e a página continua com o número antigo. Se alguém puser o número revisto no catálogo, o job para, porque a página diria uma coisa, e o catálogo, outra. A saída é voltar o número.
- **A execução semanal baixa só o preliminar,** e o ano que entrar. Pelos tamanhos medidos em 25/12/2026, são 121 MB, no lugar de 2,2 GB. O tempo dela no runner ainda não foi medido.
- **Os anos congelados só existem nos três arquivos publicados.** Se a base sai do site, ela não volta sozinha: o `404`, com a versão registrada no manifesto, para o job até alguém devolver os arquivos ou usar `publicacao: {site: false}`. Coletar tudo de novo daria uma segunda versão dos mesmos anos.
- **Mexer no catálogo com o DATASUS fora do ar ainda pode tirar a base do site,** quando a versão que está lá já não é a que ele descreve: uma ressalva nova ou o ano que entra em `fechados`. É a mesma trava da educação. Vale conferir se o DATASUS responde antes de mandar uma mudança dessas.
- **Uma falha da fonte escapava do isolamento** e foi corrigida antes de ligar: o descompressor de `.dbc` entra em pânico com alguns cabeçalhos estragados, e esse erro, que não é uma exceção comum do Python, pararia o `Publicar` inteiro.

### Superfície pública do SIH

**Decidido em 10/11/2026: a superfície pública do SIH é só o que o site mostra**, nas páginas de município e no CSV que sai delas. Nada de Release com as partições em Parquet, nem Parquet do SIH no site: as partições ficam no runner. Está em `bases.sih.superficie` e em `publicacao: {site: false}` no catálogo, que recusa a chave `releases`.

**O que a página mostra, por ano** (`sih_superficie.py`): moradores por ano (internações e óbitos), hospitais do município por ano (internações), moradores por mês (internações) e, nos dois anos mais novos publicados, moradores por capítulo da CID e por faixa etária e sexo (internações). **O que foi publicado continua publicado** (decidido em 11/11/2026): quando um ano sai dos dois mais novos, o detalhe que a versão no ar mostrava dele sai do padrão da página, mas continua na superfície, no seletor de ano e no ataque conjunto, com o ano aberto ou fechado. A situação do ano o lista em `detalhe_mantido`. Dias de permanência, valor pago, óbitos por hospital, as margens de UF e do Brasil e os outros nove cruzamentos não aparecem. A supressão e o teste de dedução de cada versão continuam a tratar os 14 cruzamentos e as margens como publicados, do lado seguro.

**A página sai da superfície.** A superfície de cada ano é montada das mesmas tabelas que vão para a partição (`sih.tabelas_publicaveis`), e a página é desenhada a partir dela (`site_sih.carregar`). Um teste desenha as páginas das partições e as do arquivo da superfície e confere que são idênticas. A mesma conferência célula a célula vale na montagem e na leitura: chave inteira e única, valor nulo só na célula oculta, arredondado só em múltiplo de 5.

**A versão no ar é um arquivo com exatamente essa superfície**, publicado com o site em `dados/sih/superficie.parquet`: uma linha por célula da tela e, nos metadados, a situação de cada ano (o que foi publicado, o que não foi e por quê, os testes, os meses preliminares e o múltiplo do arredondamento, que o painel "Fonte e método" já mostra) o SHA-256 do conteúdo e com que regras a versão foi calculada (`calculo`). É dele que `--no-ar`, a herança do padrão e o ataque conjunto leem. O pipeline o grava em `trabalho/superficie.parquet` só quando todos os anos passam; um ano reprovado apaga o que houver ali.

**Consulta à versão no ar** (`python -m pipeline no-ar`, no `Publicar`, só quando o catálogo mandar publicar o SIH). Pede o arquivo ao site, com uma marca de consulta no endereço para não receber cópia velha de cache. Resposta 200: o arquivo é conferido inteiro, e um ano que não poderia ter ido ao ar, linha de cruzamento que a situação não declara ou conteúdo que não bate com o próprio SHA-256 param. 404 com a página inicial do site respondendo: não há versão no ar, e é a primeira publicação. Qualquer outra resposta, ou falha de rede, para o job, e o site anterior continua no ar. O resultado fica em `consulta.json`, e o SIH só aceita a falta de versão no ar com ele presente. **O passo que leva a superfície e as páginas do SIH ao site ainda não existe**: nada vai enquanto o catálogo disser `site: false`.

**Anos fechados copiados da versão no ar** (`sih_reaproveitamento.py`, implementado em 12/11/2026, como decidido em 11/11/2026). O `calculo` da superfície tem o SHA-256 de tudo o que o pipeline do SIH lê do catálogo (a base, as dimensões e os cruzamentos dela, as margens publicadas e as referências, inclusive o texto) e o número do algoritmo de supressão (`supressao.ALGORITMO_DE_SUPRESSAO`). Se os dois baterem com os da execução, o ano que já estava fechado na versão no ar e continua fechado é copiado dela como está: as competências dele não são baixadas, e ele não passa de novo pela supressão nem pelo ataque conjunto. Fica sem partição no runner, porque a versão no ar só tem a superfície. Se algum dos dois mudar, todos os anos são recalculados das fontes, com a herança do padrão da versão no ar, e o ataque conjunto decide. Com as regras iguais, o ano ainda é recalculado quando o FTP regravou um arquivo dele depois da versão dos arquivos com que foi calculado (com aviso no log), quando a página mostraria dele outros cruzamentos, e quando a execução tem só parte das UFs; `--sem-reaproveitar` recalcula tudo. Antes de copiar, o ano é conferido na versão no ar: não pode ter célula preliminar ou arredondada nem contagem visível de 1 a 4, e tem de fechar com as próprias somas, sem nada revelado pelo motor por intervalos. Se não passar, a execução para antes de baixar qualquer arquivo. Um arquivo forjado com somas coerentes e o `calculo` certo passaria nessas conferências: o que o impede é a versão no ar vir só do próprio site, com o SHA-256 conferido. O número do algoritmo é mudado à mão, e um teste guarda a impressão do código que decide as células (a árvore sintática dos módulos, sem comentários): se o código muda e o número não, o teste falha e pede a decisão. Testado com AIHs inventadas; com os dados reais, ver [SIH no runner](#sih-no-runner).

**O hash das regras continua cobrindo todo o catálogo do SIH** (decidido em 12/11/2026). Entra nele também o que não muda nenhuma célula, como o nome da base e o texto das ressalvas: uma correção de texto ali faz a execução seguinte recalcular todos os anos das fontes, de 49 a 61 minutos, contra 31 com reaproveitamento ([Mudança de regra no runner](#mudança-de-regra-no-runner)). O custo é só tempo de runner gratuito. Tirar campos do hash traria o risco contrário: um campo excluído por engano deixaria um ano fechado ser reaproveitado com a regra velha, sem aviso. A decisão é reaberta se as edições de texto ficarem frequentes, e então com uma lista de exclusão e um teste de que os campos excluídos não chegam ao código que decide as células.

**INEP e IBGE.** O Censo 2022 do IBGE é partição fechada na Release. No INEP, a coleta só baixa o arquivo cujo tamanho ou `Last-Modified` mudou e confere o MD5 que vem no `.zip`; nada do INEP vai para Release antes da supressão (decidido em 20/11/2026). Na DTB e na SIDRA, a mudança é detectada pelo hash dos valores (código, nome e UF; valor por município), comparado com o da coleta anterior gravada no manifesto. A data de modificação da SIDRA saiu do contrato, porque vem do `servicodados`, que não aceita o runner. Se essas fontes estiverem fora do ar, o site mantém o que tem e marca a coleta como atrasada.

**Revisão da estimativa pelo IBGE.** Decidido em 08/11/2026: não bloqueia. Quando o hash da estimativa muda sem mudar o período, a coleta lê o Parquet que está no ar e só o usa se ele tiver o hash da coleta anterior do manifesto. Os municípios que mudaram ganham na página a ressalva "Revisado pelo IBGE", com a data da coleta que detectou, e o manifesto guarda o valor antes e depois de cada um, por código. Variação acima de 5%, ou município que entrou ou saiu da estimativa, vira aviso na execução do `Publicar`; o limite é regra do catálogo. Se o site anterior não responder, ou não bater com o manifesto, a revisão fica registrada sem o detalhe por município, com o motivo, e a ressalva aparece em todas as páginas. As revisões valem dentro do período: a estimativa de um ano novo começa sem nenhuma. O caminho foi testado com dados sintéticos; nenhuma revisão real aconteceu até 08/11/2026. Só uma falha estrutural do SIH impede a atualização, e nesse caso o site anterior continua no ar.

**Manifesto no git.** Um JSON por base com versão, tamanho e data de cada arquivo de origem, totais por UF e competência, e a lista de meses em revisão, com o valor anterior. A comparação de versões lê as tabelas já publicadas no site, então nada sem supressão precisa ser guardado. É o único dado que entra no git, e seu histórico mostra o que mudou.

**Conferência de links.** Uma tarefa agendada do CI, separada dos testes, abre os links oficiais do catálogo e uma amostra dos links exatos, e marca no manifesto os que falharem, com status e data. Um link exato também precisa devolver o valor publicado. Os testes continuam sem rede. Link quebrado não impede a publicação: o painel avisa que o link falhou na última conferência. A conferência é da coleta daquele dia, então o selo só vale se cada link conferido for o que a página mostra hoje, com o mesmo período, e se o valor conferido for o publicado hoje. Se não for (a estimativa de um ano novo, uma revisão do IBGE), o painel diz que a conferência está pendente, com o motivo, até a seguinte.

### SIH no runner

Medido em 08/11/2026 com o workflow manual `SIH (medição)`, que roda o pipeline inteiro (coleta, contrato, tabelas por ano da alta, supressão, teste de dedução com reforço e partições por UF) e só guarda a medição. Nada vai para o site nem para as Releases, e o artefato não tem dado: os `.dbc`, o Parquet mínimo e as partições somem com o runner. Medições em `sih_runner_*.json`.

| Execução | Arquivos | Baixado | Coleta (download e conversão) | Total | Pico de memória | Disco no fim |
|---|---:|---:|---:|---:|---:|---:|
| RR, 2021 a 2026 (42459740987) | 67 | 16,9 MB | 43 s | 62 s | 0,30 GB | 3,8 MB |
| SP, 2021 a 2026 (42459747506) | 67 | 1,18 GB | 409 s | 7 min 20 s | 1,25 GB | 171 MB |
| **Brasil, 2021 a 2026 (42460657525)** | **1.809** | **5,65 GB** | **39 min 26 s** | **41 min 43 s** | **4,7 GB** | **859 MB** |

**O gargalo é o FTP.** Com 4 conexões, cada arquivo de SP (20 MB) levou cerca de 24 s para baixar e 2,7 s para converter. Pelas duas execuções, a coleta custa 0,56 s por arquivo mais 0,31 s por MB. A projeção para as 27 UFs de 2021 a 2026, 1.809 arquivos e 5,65 GB, feita antes de rodar o Brasil, foi de 46 min de coleta e cerca de 1 h no total; a execução levou 39 min 26 s de coleta e 41 min 43 s no total. Montar, suprimir, testar e gravar cada ano levou de 20 a 24 s. A execução semanal, que só refaz os anos abertos (hoje 513 arquivos e 1,78 GB, das competências 2501 a 2607), ficaria em torno de 14 min de coleta, pela mesma conta. As duas cabem nas 6 h por job.

**Disco.** O `.dbc` é apagado depois de convertido, e o Parquet mínimo das 27 UFs, de 2021 a 2026, tem 737 MB, medido localmente. O volume de trabalho do runner tinha 94 GB livres nas duas execuções; a documentação garante 14 GB.

**O teste de dedução numa UF sozinha não vale.** Em RR e SP sozinhos, ele não chega a zero: sem os arquivos das outras UFs, os moradores de fora internados ali viram margens de UF minúsculas. A medição que vale para o teste é a do Brasil. **No Brasil, o teste deu zero nos seis anos**, com as mesmas contagens, rodada a rodada, da execução local: a supressão sai igual em duas máquinas diferentes.

**As partições medidas no runner ainda levavam dias e valor em todas as tabelas** (121,6 MB, igual ao medido localmente nesse formato). Corrigido depois, cada cruzamento leva só as métricas do catálogo: 41,1 MB, medido localmente.

**Ciclo de três versões, com e sem reaproveitamento, em 12/11/2026** (execução 43147627212 de `SIH (medição)`, com `ciclo`; [`sih_runner_ciclo.json`](../medicoes/resultados/sih_runner_ciclo.json), reduzido por `reduzir_sih_runner_ciclo.py`). O workflow continua só com disparo manual, sem agendamento, e o artefato só tem tempos e contagens. As três fases rodaram no mesmo job, sobre a mesma versão do FTP (última competência 2609, completa 2607, fechado até abril de 2025): **a**, a primeira publicação; **b**, a seguinte, com a superfície de a como versão no ar e os anos fechados copiados dela; **c**, a mesma sem reaproveitar, com os `.dbc` de a, sem download.

| Fase | O que calculou | Coleta | Ataque conjunto, programação linear, internações | Total | Memória: máquina / maior processo | Disco usado |
|---|---|---:|---|---:|---:|---:|
| a. Primeira publicação | 2021 a 2026 | 1.809 arquivos, 5,65 GB, 53 min 59 s | não roda: não há versão anterior | 56 min 17 s | 5,2 GB / 4,8 GB | 6,5 GB, com os `.dbc` guardados para c |
| b. Seguinte, com reaproveitamento | 2025 e 2026; 2021 a 2024 copiados de a | 513 arquivos, 1,78 GB, 16 min 29 s | 2025: 554 s; 2026: 247 s | 30 min 34 s | 5,1 GB / 4,8 GB | 0,25 GB |
| c. Seguinte, sem reaproveitar | 2021 a 2026 | 1.809 arquivos convertidos, sem download, 10 min 47 s | 2025: 570 s; 2026: 247 s; 2021 a 2024: 0,1 a 0,4 s | 27 min 6 s | 5,0 GB / 5,0 GB | 0,79 GB |

Os dois motores deram zero em todos os anos atacados, em internações e em óbitos, sem célula inconclusiva. O de intervalos levou até 0,4 s por ano; a programação linear em óbitos, até 0,1 s. Em 2025, o problema tem o mesmo tamanho da medição local de 11/11/2026 (475.102 igualdades e 935.048 células conferidas), e o runner levou 554 e 570 s, contra 742 s nesta máquina.

**Cabe, com folga.** A execução semanal com reaproveitamento é a fase b: 31 minutos, 16 deles na coleta e 13 no ataque conjunto de 2025 e 2026. Depois de uma mudança de regra, todos os anos voltam das fontes: medido depois, de 49 a 61 minutos, no lugar dos cerca de 70 estimados pela soma da coleta de a e do cálculo de c; ver [Mudança de regra no runner](#mudança-de-regra-no-runner). O reaproveitamento poupa sobretudo a coleta, 513 arquivos em vez de 1.809; nos anos fechados, a programação linear já levava menos de meio segundo. A memória ficou em um terço dos 16 GB.

**O que a medição não cobre.** As três fases usaram a mesma versão do FTP, então o ataque comparou versões montadas dos mesmos arquivos; a medição local de 11/11/2026, com versões de meses diferentes, deu um problema do mesmo tamanho em 2025. A fase c recalcula com as mesmas regras, e por isso os anos fechados saem iguais nas duas versões: depois de uma mudança de regra de verdade eles mudam, e o tempo da programação linear neles só foi medido na execução seguinte, abaixo. A coleta levou 54 minutos, contra 39 em 08/11/2026: a velocidade do FTP varia.

### Mudança de regra no runner

**Medido em 12/11/2026** (execução 43163359488 de `SIH (medição)`, com `regras`, no commit 9e721e7; [`sih_runner_regra.json`](../medicoes/resultados/sih_runner_regra.json), reduzido por `reduzir_sih_runner_ciclo.py`). O job rodou quatro versões seguidas, em 3 h 23 min: **a**, a primeira publicação, com as regras do catálogo; depois **d1**, **d2** e **d3**, cada uma a versão seguinte depois de uma mudança de regra, com a superfície de a como versão no ar. A regra é mudada só no catálogo do checkout do runner, e o versionado não muda. Em cada fase d o hash das regras deixa de bater com o da versão no ar, nenhum ano é reaproveitado, e os 1.809 arquivos (5,65 GB) são baixados de novo do FTP. A versão do FTP é a do ciclo: última competência 2609, completa 2607, fechado até abril de 2025.

| Fase | Regra mudada | Coleta | Total | Memória: máquina / maior processo | Disco usado | Resultado |
|---|---|---:|---:|---:|---:|---|
| a. Primeira publicação | nenhuma: k = 5 | 37 min 38 s | 39 min 43 s | 5,3 GiB / 4,6 GiB | 0,79 GB | Os 6 anos passam; não há ataque conjunto |
| **d1** | k de 5 para 6 | 37 min 40 s | **60 min 57 s** | 5,3 GiB / 4,7 GiB | 0,75 GB | **Reprovada:** 2021 a 2024 no teste de dedução, 2025 no ataque conjunto; só 2026 passa. Nenhuma superfície gravada, comando com erro |
| d2 | capítulo e faixa etária x sexo nos 6 anos (`anos_recentes` de 2 para 6) | 37 min 46 s | 53 min 27 s | 5,5 GiB / 5,0 GiB | 0,79 GB | Os 6 anos passam |
| d3 | k de 5 para 4 | 37 min 35 s | 48 min 47 s | 5,5 GiB / 4,8 GiB | 0,79 GB | Os 6 anos passam |

Tempo de cada ano depois da coleta (tabelas, supressão com reforço, teste de dedução, ataque conjunto e gravação), e, dentro dele, o da programação linear em internações:

| Ano | a | d1: k = 6 | d2: detalhe nos 6 anos | d3: k = 4 |
|---|---:|---|---|---|
| 2021 | 25 s | 91 s; reprova no teste de dedução, com 97 contagens; o ataque conjunto não roda | 30 s; programação linear 3,5 s | 20 s; 0,4 s |
| 2022 | 20 s | 56 s; reprova, com 100 | 24 s; 2,8 s | 24 s; 0,1 s |
| 2023 | 21 s | 55 s; reprova, com 50 | 25 s; 2,5 s | 21 s; 0,1 s |
| 2024 | 21 s | 58 s; reprova, com 60 | 25 s; 2,4 s | 27 s; 0,1 s |
| 2025 | 19 s | 768 s; programação linear 712 s; reprova no ataque conjunto, com 39 contagens em cada motor | 579 s; 559 s | 418 s; 397 s |
| 2026 | 15 s | 365 s; 352 s; passa | 253 s; 240 s | 159 s; 145 s |

**Os dois motores em cada mudança.** Em internações, os dois deram zero em todos os anos atacados da d2 e da d3 e em 2026 da d1; em 2025 da d1, cada um revelou 39 contagens, todas na candidata e em residência x mês. Em óbitos, zero nos dois motores em todas as fases, em até 0,1 s. Nenhuma célula inconclusiva. O motor por intervalos levou até 0,6 s por ano. Nos anos fechados, o problema da programação linear tem 473 mil igualdades na d2, em que a candidata mostra o detalhe que a versão no ar não mostrava, e 57 mil na d3.

**O orçamento de tempo é o da fase mais lenta, mesmo reprovada: 61 minutos.** O job tem de caber nas 6 h também quando falha, e reprovar não encurta a execução: na d1, cada ano fechado gasta as 16 rodadas do reforço (de 43 a 81 s de supressão, contra 7 a 13 s na fase a), e o ataque conjunto de 2025 e 2026 roda do mesmo jeito. A estimativa anterior, de cerca de 70 minutos, somava uma coleta de 54 minutos; aqui a coleta levou 38. Com a coleta mais lenta já medida, a d1 daria cerca de 77 minutos (estimativa: 23 de cálculo mais 54 de coleta). A memória chegou a 5,5 GiB dos 15,6 GiB da máquina.

**Subir o k depois de publicar não é mudança suportada.** As contagens iguais ao k antigo já foram publicadas: com k = 5, a versão no ar mostra as células que valem 5, e com k = 6 elas passam a ser contagem pequena. Ocultá-las na versão nova não desfaz a publicação, e o pipeline bloqueia, como foi medido na d1: cinco dos seis anos reprovam, nenhuma superfície é gravada e o comando termina com erro. Em 2025, as 39 contagens do ataque conjunto estão em janeiro a abril, já fechados, em células que a versão no ar mostra e a candidata deixou de publicar. Só podem valer 5: de 1 a 4 a versão no ar já ocultava, e o ataque não revelou nenhuma célula dela. A mensagem do pipeline diz 78 porque soma os dois motores. Há mais um motivo, lido no código e não medido: o ataque conjunto lê a versão no ar com o k da candidata (`sih_versoes._visivel`), e uma célula preliminar que ela mostra como 5 entra como "de 6 a 7", embora com k = 5 pudesse valer 5. Baixar o k (d3) e mostrar mais anos com detalhe (d2) passaram. Mudar esse comportamento é decisão do dono do projeto; o pipeline não foi alterado.

**Por que 2021 a 2024 reprovaram no próprio teste de dedução, e não só no ataque conjunto.** Num ano fechado, a candidata herda o padrão da versão no ar nos cruzamentos que a página mostrou, que nesses anos são residência x ano, hospital x ano e residência x mês: a célula que estava visível e exata fica travada, e nem a complementar nem o reforço podem ocultá-la ([Comparação entre versões](privacidade-e-supressao.md#comparação-entre-versões)). Com k = 6, a regra primária oculta as células que valem 5, que a versão no ar mostrava. Protegê-las exigiria ocultar outra célula da mesma linha, e todas estão travadas: os outros meses do município e o total do ano. O teste faz a conta de quem lê, o ano menos os outros meses, e acha a célula. A medição mostra isso rodada a rodada: as reveladas caem na primeira rodada do reforço (de 217 para 97 em 2021, de 196 para 100 em 2022, de 165 para 50 em 2023 e de 132 para 60 em 2024) e ficam iguais até a 16ª, o limite do catálogo, enquanto as células ocultas continuam subindo (de 425.611 para 426.903 em 2021): o reforço oculta o que não está travado, e isso não protege nada. Das 307 reveladas nos quatro anos, 231 estão em residência x mês. Em 2025 o caminho é outro porque o ano está aberto: com a situação fixa, o teste tira do ano o cruzamento que revela (residência x mês e os que dependem dele), a candidata passa no próprio teste sem rodada de reforço, e é o ataque conjunto que acha as 39.

O mecanismo está reproduzido em teste, com AIHs inventadas (`test_subir_o_k_no_ano_fechado_deixa_sem_protecao_a_contagem_igual_ao_k_antigo`): um município com 5 internações em janeiro e 30 em cada outro mês. Com k = 6 e a herança, janeiro fica oculto, os outros onze meses ficam travados, o intervalo de janeiro fecha em 5 e o reforço para no limite de rodadas sem tirar a revelada. Sem versão no ar, o mesmo ano passa com k = 6: a causa é a herança, não o k sozinho.

**Pode acontecer numa execução mensal, sem mudança de regra?** Pela mesma causa, só se um valor de período fechado mudar. Com as mesmas regras e os mesmos valores, a herança repete a versão no ar célula por célula, e ela já passou: na fase c do ciclo, os seis anos recalculados deram zero, e um teste confere que o padrão sai idêntico em todos os cruzamentos (`test_mesma_regra_no_ano_fechado_herda_e_repete_a_versao_no_ar`). Na execução normal, o ano fechado nem é recalculado: é copiado da versão no ar (fase b). O caso que sobra é o DATASUS regravar uma competência já fechada. O ano é então recalculado, com aviso, e qualquer valor visível que mude para o ataque conjunto, porque as versões não fecham entre si. Se a mudança criar uma contagem de 1 a 4 onde a versão no ar mostrava o valor, o ano reprova antes, no próprio teste, do mesmo jeito que na d1 (`test_valor_de_periodo_fechado_que_vira_contagem_pequena_reprova_sem_mudanca_de_regra`, com janeiro indo de 5 para 3 e k = 5). Desde 2021 nenhum mês fechado foi regravado, em nenhuma UF; antes de 2021 houve regravações em lote (medido pela listagem do FTP; está no fim de [Motor por programação linear](privacidade-e-supressao.md#motor-por-programação-linear)). Nos dois casos o efeito é bloqueio, com o site anterior no ar, e não existe saída automática dele.

**O que esta medição não cobre.** As quatro fases usaram a mesma versão do FTP, como no ciclo. A virada de um mês para o outro com duas versões diferentes do FTP ainda não rodou no runner, e o fechamento de um ano foi medido uma vez, simulado, em 2024: passou, com 3 rodadas de reforço ([Comparação entre versões](privacidade-e-supressao.md#comparação-entre-versões)). Cada mudança de regra foi medida sozinha, não combinada com outra.

### INEP no runner

Medido em 20/11/2026, numa máquina local e em duas execuções do workflow `Alcance das fontes`: a [44777247301](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/44777247301), com a opção `inep_tls` (variações de TLS, sequência de pedidos, hosts vizinhos, rotas https e http, download completo só para o hash e captura dos cabeçalhos TCP), num runner do Azure; e a [44780896235](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/44780896235), com a opção `inep` (6 pedidos, sem download), num runner da AWS. Scripts `diagnosticar_inep.py`, `inep_openssl_curl.sh` e `reduzir_inep.py`; resultado em [`inep_tls_e_rotas.json`](../medicoes/resultados/inep_tls_e_rotas.json). Nenhum arquivo do INEP foi gravado: o download passou pelo SHA-256 e foi descartado.

**O runner alcança o INEP.** A recusa dos 7 dias do `INEP diário` não era bloqueio do runner nem incompatibilidade de TLS. É o primeiro contato: depois de um tempo sem pedidos, a primeira conexão TLS a um servidor do INEP é atendida por outro equipamento, que aceita o TCP, lê o ClientHello e responde com reset. A conexão seguinte chega ao servidor e fecha normalmente. O teste diário fazia um pedido por dia, sem nova tentativa, e por isso caiu sempre no primeiro contato. A máquina local passa pelo mesmo reset, o que explica o "primeiro pedido com reset" registrado em [Riscos](escopo-e-riscos.md#riscos).

| Teste | Máquina local | Runner |
|---|---|---|
| Primeira conexão TLS da rodada | Reset, 486 ms depois do início do handshake | Reset, 121 ms depois (um RTT, que era de 122 ms). Na segunda execução, também reset; a repetição imediata chegou ao servidor e só parou na verificação do certificado |
| Conexões seguintes: TLS 1.2, uma cifra só, sem SNI, SNI de outro host, só X25519 | Todas fecham, em TLS 1.2 com ECDHE-RSA-AES128-GCM-SHA256 | Todas fecham, igual |
| Só TLS 1.3 | Alerta 40 (`handshake_failure`): o servidor não tem TLS 1.3 | Igual |
| Cifras aceitas em TLS 1.2, uma por conexão, entre as do OpenSSL 3.5.9 | 3 de 155: ECDHE-RSA-AES128-GCM-SHA256, ECDHE-RSA-AES256-GCM-SHA384 e ECDHE-RSA-CHACHA20-POLY1305. Outras 62 recebem alerta do servidor, e 90 este OpenSSL não oferece | Não enumeradas |
| ClientHello padrão repetido com pausas de 0, 1, 2, 5, 10, 30 e 60 s | 7 de 7 fecham. Pausas maiores, de um a dois minutos pelos horários registrados, levaram reset 3 vezes | 6 de 7: depois de 60 s parado, reset de novo |
| Primeiro contato com os outros hosts do INEP na porta 443 (`www`, `inepdata` e `ideb`, na mesma faixa 200.130.24.0/24) | `ideb` com reset; `www` e `inepdata` sem resposta em 15 s | Reset nos 3 |
| Porta 80 | Responde, e serve os arquivos | Igual |
| Verificação do certificado | Passa: o Windows completa a cadeia | Falha no Python e no curl: `unable to get local issuer certificate` |

**Quem manda o reset.** No runner, a captura dos cabeçalhos de 57 conexões com a faixa do INEP mostra dois remetentes. Nas 5 que terminaram em reset, o SYN-ACK e o reset chegaram com TTL de 46 a 48, ou seja, saíram com TTL 64. Nas 51 que funcionaram, o SYN-ACK e os dados chegaram com TTL de 232 a 238, ou seja, saíram com 255. A última ficou sem fim na captura, que parou antes. São pilhas de rede diferentes: o primeiro contato é atendido por um equipamento na frente do servidor, não pelo servidor. O reset sai entre 120 e 121 ms depois do ClientHello. O que é esse equipamento e quanto tempo ele lembra uma origem não está documentado: no runner, a janela ficou entre 30 e 60 s; na máquina local, passou de 60 s.

**Cadeia incompleta.** O servidor manda só o certificado `*.inep.gov.br` (válido de 21/09/2026 a 08/04/2027), sem o intermediário `RNP ICPEdu GR46 OV TLS CA 2025`. O Windows completa a cadeia sozinho; o Python e o curl do Linux não. O intermediário está publicado pela GlobalSign no endereço do campo AIA do próprio certificado. Mesmo com o reset resolvido, um download por HTTPS com verificação falha no runner até a cadeia ser completada.

**IPv4 e IPv6.** `download.inep.gov.br` é um CNAME de `public.inep.gov.br`, que só tem endereço IPv4 (200.130.24.15). Não há AAAA, conferido em dois resolvedores daqui e no runner, pelo `getaddrinfo` e pelo `dig`. Não existe rota IPv6 para testar.

**Os arquivos são os mesmos.** Os 6 arquivos foram baixados inteiros por https e por http, na máquina local e no runner, e os 4 SHA-256 de cada um são iguais. No runner, os 12 downloads fecharam na primeira tentativa, porque o passo anterior tinha acabado de falar com o servidor, e levaram de 5 s a 226 s, cerca de 1 MB/s.

| Arquivo | Tamanho | Last-Modified |
|---|---:|---|
| `dados_abertos/microdados_censo_escolar_2024.zip` | 33.829.396 bytes | 08/07/2026 |
| `dados_abertos/sinopses_estatisticas/sinopse_estatistica_censo_escolar_2024.zip` | 145.089.739 bytes | 14/07/2026 |
| `dados_abertos/sinopses_estatisticas/sinopse_estatistica_censo_escolar_2025.zip` | 232.142.480 bytes | 30/07/2026 |
| `ideb/resultados/divulgacao_anos_iniciais_municipios_2023.xlsx` | 11.249.038 bytes | 13/08/2024 |
| `ideb/resultados/divulgacao_anos_finais_municipios_2023.xlsx` | 10.731.967 bytes | 13/08/2024 |
| `ideb/resultados/divulgacao_ensino_medio_municipios_2023.xlsx` | 3.362.082 bytes | 13/08/2024 |

Os do microdados e do Ideb são os mesmos da coleta de 07/11/2026 em `fontes.json`, que não tinha as sinopses. A sinopse de 2025 já está publicada; os microdados de 2025 continuam respondendo 404.

**Outras origens oficiais.** Nenhuma guarda cópia própria dos arquivos: todas levam ao `download.inep.gov.br`. Fonte não oficial ficou de fora, como pede o projeto.

| Origem | O que tem | Runner alcança | Licença declarada |
|---|---|---|---|
| `http://download.inep.gov.br` (porta 80) | Os mesmos arquivos, com os mesmos bytes | Sim | A do INEP |
| Páginas do INEP no `www.gov.br` (microdados, sinopses e resultados do Ideb) | Só links: o HTML das duas primeiras cita o `download.inep.gov.br` 31 e 40 vezes. No HTML da do Ideb não há link de planilha, e ela manda para o painel `ideb.inep.gov.br`, na faixa do INEP | Sim | CC BY-ND 3.0 (Atribuição-SemDerivações) |
| `dados.gov.br`: os 3 conjuntos do INEP (microdados do Censo Escolar, Ideb e sinopses), lidos no navegador | Cada recurso aponta para a página do INEP no `www.gov.br` | A página, sim. A API pública responde 401 a pedido sem credencial | "Creative Commons Attribution", diferente da página do INEP |
| MEC no `dados.gov.br`: Ideb por município, da antiga Plataforma de Gestão de Indicadores (`api.pgi.gov.br`) | Série que não é atualizada desde 12/2014; não é o mesmo dado | Não respondeu em 30 s, nem daqui | ODbL |
| `dadosabertos.mec.gov.br` | Não conferido: responde 403 com o desafio do Cloudflare, daqui e do runner | Não | - |

**O que não se explica.** Em 07/11/2026, duas das três execuções do diagnóstico tiveram a conexão TCP recusada, e não reset no TLS. Isso não se repetiu em 20/11, e a causa não foi achada. A medição de 20/11 são duas execuções num dia; o comportamento do equipamento pode mudar sem aviso. A porta 80 não foi testada como primeiro contato: em todas as medições, ela veio depois de um contato na 443.

**Rotas para a F1c.** Decidido em 20/11/2026: rota 1. Nada do INEP vai para Release antes da supressão.

| Opção | A favor | Contra |
|---|---|---|
| **1. HTTPS no runner**, com nova tentativa poucos segundos depois do reset e a cadeia completada pelo intermediário da RNP (guardado no repositório, ou baixado do AIA e conferido) | Origem oficial, com TLS. Nas 2 execuções, a nova tentativa passou; os bytes são os mesmos | Depende de um comportamento não documentado do equipamento (janela de 30 a 60 s no runner). O intermediário muda quando o certificado for renovado, e a falha precisa ser clara. As recusas de TCP de 07/11 não têm explicação |
| **2. HTTP na porta 80, no runner** | Sem problema de cadeia. Mesmos bytes nas duas máquinas | Sem autenticação: um arquivo trocado no caminho passaria. O MD5 de dentro do `.zip` viaja no mesmo canal e só pega corrupção. O INEP pode passar a redirecionar para HTTPS (o `www.inep.gov.br` já redireciona). É o mesmo risco dos FTPs do DATASUS e do PDET |
| **3. Coleta anual feita aqui**, publicada como partição fechada na Release, como o Censo 2022 | Não depende do runner alcançar o INEP. O Censo Escolar é anual, e o Ideb, bienal | Passo manual, fora do CI. A máquina local também leva o reset do primeiro contato e tem antivírus no caminho (para este host, o certificado visto é o da RNP, sem interceptação). Uma republicação do INEP, como a de 08/07/2026, depende de alguém notar |
| **4. Combinação:** o runner tenta a 1 (ou a 2) e, se falhar, mantém a partição da Release | Junta a coleta automática com o que o plano já prevê para o Censo na Release | Duas rotas para manter e testar |

**A rota 1, implementada em 20/11/2026.** Só a coleta: sem tabelas, supressão nem site. O `Publicar` não mudou, e nada dele lê o que entrou aqui.

- **Cliente** (`pipeline/inep_cliente.py`). O intermediário `RNP ICPEdu GR46 OV TLS CA 2025` está versionado em `pipeline/certificados/`, baixado do endereço do campo AIA do certificado do servidor. Antes de qualquer pedido, o arquivo é conferido: um certificado só, o SHA-256 do DER e a validade (até 19/11/2030). Ele entra na loja só para montar a cadeia. Desde a 3.13, o Python aceita por padrão cadeia parcial (`VERIFY_X509_PARTIAL_CHAIN`), e com isso a verificação pararia no intermediário; o cliente desliga essa opção, e a cadeia precisa terminar numa raiz autoassinada do sistema. Certificado recusado para na hora, sem nova tentativa, com a explicação do caso: arquivo trocado no repositório, vencido ou ausente, intermediário renovado no servidor (código 20 do OpenSSL), raiz que falta no sistema (código 2) ou nome de outro host. Os casos foram testados com certificados de fixture num handshake em memória, e uma mutação que volta a aceitar cadeia parcial reprova os testes.
- **Nova tentativa:** até 3 por pedido, com espera de 2 s e depois de 10 s. Na medição acima, a repetição imediata chegou ao servidor, pausas de 0 a 30 s passaram e a de 60 s levou reset no runner: 2 s fica dentro do que passou e longe dos 30 s, e as três tentativas cabem em 12 s de espera. Uma recusa que se repete esgota as tentativas e para com erro, com o passo, o erro e o tempo de cada uma.
- **Coleta** (`pipeline/inep.py`, regras em `catalogo/inep.yaml`, fora de `catalogo.yaml` até a educação ir ao site). Os microdados do Censo Escolar de 2019 a 2024 (os de 2025 respondem 404) e as três planilhas do Ideb da edição 2023, que trazem a série de cada município de 2005 a 2023; as edições 2019 e 2021 respondem 404 na mesma pasta. São 9 arquivos, 195,9 MB. Os microdados de 2019 a 2021 foram republicados em 08/03/2023, já com uma linha por escola. A consulta faz HEAD de cada arquivo e grava caminho, tamanho e `Last-Modified`, que formam a chave do cache do Actions. Uma cópia do cache só é usada com tamanho e `Last-Modified` iguais aos da origem e SHA-256 igual ao do índice do cache e ao do manifesto anterior. O manifesto (`manifesto/inep.json`, gravado a partir da execução 44789302447) tem SHA-256, tamanho e `Last-Modified` de cada arquivo e as contagens do contrato.
- **Contrato.** Colunas pelo nome no cabeçalho, MD5 declarado no `.zip`, o ano em todas as linhas, municípios na DTB (no Ideb, também na UF da DTB), dependência e rede conhecidas, contagens inteiras, uma linha por escola e por município e rede, Ideb de 0 a 10 ou com uma das marcas documentadas (`-`, `ND`, `ND*`, `ND***`, todas tratadas como ausência, nunca zero) e a edição pela última coluna. Qualquer desvio para, com a contagem e alguns exemplos (linha, coluna, código do município), sem outros valores da linha. Nos arquivos reais: 5.570 municípios em cada ano do Censo (a DTB 2025 tem 5.571; Boa Esperança do Norte, 5101837, não tem escola em nenhum dos seis anos), 47.088.922 matrículas em 2024, o total já conferido com o INEP, e 5.567, 5.568 e 5.559 municípios no Ideb dos anos iniciais, dos finais e do ensino médio.

**Medido no runner em 20/11/2026** (workflow `INEP (medição)`, só disparo manual; [`inep_runner_coleta.json`](../medicoes/resultados/inep_runner_coleta.json), reduzido por `reduzir_inep_medicao.py`). Duas execuções seguidas, num runner do Azure com Ubuntu 26.04, Python 3.14.10 e OpenSSL 3.5.5:

| Execução | Cache | Consulta (9 HEAD) | Coleta | Baixado | Memória: processo / máquina | Do primeiro passo ao resumo |
|---|---|---:|---|---:|---:|---:|
| [44788399385](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/44788399385), primeira | Vazio; 196 MB gravados em 2 s | 9,6 s | 272 s: de 29 a 39 s por arquivo de 26 a 34 MB (de 0,8 a 0,9 MB/s) e de 1,7 a 5,4 s de contrato por arquivo | 9 arquivos, 195,9 MB | 60 MB / 1,17 GB | 5 min 8 s |
| [44789302447](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/44789302447), logo depois | Acerto exato da chave, restaurado em 3 s | 9,9 s | 34 s, só o contrato | Nada | 58 MB / 1,14 GB | 1 min 16 s |

- **A cadeia fecha no Linux:** `*.inep.gov.br`, o intermediário versionado e a GlobalSign Root R46 da loja do sistema, nas duas execuções.
- **O primeiro contato levou reset nas duas**, no HEAD do primeiro arquivo, e a nova tentativa, 2 s depois, passou; os outros 8 HEAD de cada execução e os 9 downloads da primeira fecharam na primeira tentativa. O tempo registrado, 969 e 982 ms, conta desde antes do DNS.
- **Os 9 SHA-256 são iguais nas duas execuções e na coleta feita numa máquina local** no mesmo dia, e os 4 arquivos que já tinham sido baixados no diagnóstico acima têm o mesmo hash.
- **Execução leve do `Alcance das fontes`**, com a opção `inep`, no mesmo dia ([44789582772](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/44789582772), a segunda do dia, depois da 44780896235): o primeiro contato levou reset 136 ms depois do início do TLS, e a repetição chegou ao servidor e parou na verificação do certificado, como os 4 pedidos do curl. O diagnóstico do `Alcance` não usa o intermediário versionado, e por isso o INEP continua aparecendo como falha nele.
- **Na máquina local**, o primeiro HEAD não levou reset: ficou parado no TLS até o limite de 15 s, e a segunda tentativa passou. É outra forma do primeiro contato, que custa 15 s em vez de menos de 1 s.

**O que a medição não cobre.** O manifesto entrou no git depois das duas execuções, então a comparação com a coleta anterior (`igual`, `mudou`) só foi testada com arquivos montados nos testes. Um arquivo novo na origem, a cópia estragada no cache e o índice estragado também só foram testados assim. O cache expira depois de 7 dias sem acesso, e a coleta seguinte a isso baixa tudo de novo; não foi medido. A renovação do certificado do INEP foi testada só com certificados de fixture. As duas execuções leves do `Alcance` são do mesmo dia. O cache guarda os arquivos públicos do INEP como ele os publica, e workflows deste repositório, inclusive de pull request, conseguem restaurá-lo; nada calculado aqui vai para ele.

**Atualização de 23/12/2026 (`Alcance das fontes` [51387259083](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/51387259083), runner da AWS com Python 3.14.11 e OpenSSL 3.5.5, já usando `inep_cliente` na sonda do INEP):**
- **INEP:** o primeiro contato continuou levando reset (`Connection reset by peer`), e a nova tentativa passou em 4,4 s até `GlobalSign Root R46`. Na sonda secundária sem o intermediário versionado (`sem_intermediario`), a verificação também passou (`ok`), confirmada pelos três pedidos seguintes do `curl` que devolveram `HTTP 206` sem intermediário extra: o servidor do INEP passou a enviar a cadeia completa, mas o reset no primeiro contato continua exigindo o retry de `inep_cliente`.
- **SIDRA do IBGE bloqueada no runner (HTTP 403 via Cloudflare) e troca para `ftp.ibge.gov.br`:** `apisidra.ibge.gov.br` e `servicodados.ibge.gov.br` (resolvendo para `104.18.2.213` e `104.18.3.213`) responderam `HTTP 403` em Python e no `curl` no runner da AWS, repetindo a falha do `Publicar` no runner do Azure em 20/12/2026 ([50587149109](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/50587149109)), enquanto respondem `HTTP 200` de máquina local no Brasil. Já `ftp.ibge.gov.br` (`191.235.100.86`, planilhas de Estimativas de População) e `geoftp.ibge.gov.br` (`191.233.136.86`, DTB) responderam `HTTP 200`/`206` no runner. Conferidas em 23/12/2026 contra `manifesto/ibge.json`: as planilhas `.ods` mais recentes de 2013 a 2026 no FTP têm SHA-256 idêntico à SIDRA em 11 de 12 anos (incluindo 2026), e em 2024 (`POP2024_20241230.ods`) já trazem Boa Esperança do Norte e os 4 municípios vizinhos de MT corrigidos com a mesma soma do Brasil; em `estimativa_TCU_2015_20170614.ods`, a folha `UF´s e GR` tem +600 pessoas sobre a soma dos 5.570 municípios (que bate 100% com a SIDRA), exceção registrada no contrato. A planilha oficial do Censo 2022 no FTP (`CD2022_Populacao_Coletada_Imputada_e_Total_Municipio_e_UF_20231222.ods`) também bate 100% o SHA-256 da Release `ibge-censo-2022`. A coleta do IBGE (`pipeline/ibge_ftp.py`, `ibge.py`, `populacao_por_ano.py`) e a conferência de links (`pipeline/links.py`) passaram a ler diretamente de `ftp.ibge.gov.br`.
- **Arquivos de 2025 do INEP nas páginas oficiais:** ambos já estão publicados, mas mudaram de nome e formato em relação aos anos anteriores — por isso os caminhos antigos respondiam 404. Os microdados do Censo Escolar 2025 saíram em 31/07/2026 como `dados_abertos/microdados_censo_escolar_2025_.zip` (537.217.189 bytes, contra 33,8 MB em 2024), em esquema v2 dividido em seis CSVs (`Tabela_Escola`, `Tabela_Matricula`, `Tabela_Docente`, `Tabela_Turma`, `Tabela_Gestor_Escolar`, `Tabela_Curso_Tecnico`), sem o arquivo único `microdados_ed_basica_2025.csv`. O Ideb 2025 saiu em 05/08/2026 na aba `2005-2025` de `ideb/resultados` em três `.zip` (`divulgacao_{anos_iniciais,anos_finais,ensino_medio}_municipios_2025.zip`, de 8,5 a 25,3 MB), cada um com `.xlsx`, `.ods` e arquivo de MD5 (no ensino médio, cabeçalho na linha 10, `VL_OBSERVADO_2025` e mesmas notas de rodapé).

**Censo Escolar 2025 na coleta e nas tabelas, em 24/12/2026.** `catalogo/inep.yaml` tem os dois esquemas: o de um CSV, de 2019 a 2024, e o de 2025, com o cadastro (`Tabela_Escola`) e as tabelas de matrícula, docente e turma. Conferido no arquivo real, numa máquina local:

- **Contrato:** os quatro CSVs batem com o MD5 declarado, e toda escola dos outros três está no cadastro, com o mesmo município e a mesma dependência. São 214.192 escolas no cadastro, 178.766 em matrícula, 178.772 em docente e 178.772 em turma. Das 35.426 fora de matrícula, 6 têm docentes e turmas, e entram com eles. O contrato leva cerca de 10 s.
- **Cobertura:** 46.018.380 matrículas em 5.571 municípios. Boa Esperança do Norte (5101837) aparece pela primeira vez.
- **Equivalência:** a escola que falta num CSV vale o mesmo que a contagem vazia do formato anterior. Com os mesmos dados, os dois formatos dão as mesmas tabelas nos testes, e as 13 partições de 2019 a 2024 e do Ideb saíram iguais, byte a byte, às de antes da mudança.

**Medido no runner em 24/12/2026, com o Censo Escolar 2025** (`INEP (medição)` [51499781295](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/51499781295), runner da AWS, Python 3.14.11 e OpenSSL 3.5.5). O job passou em 9 min 48 s, 580 s deles do primeiro passo ao resumo, sem nenhum aviso:

- **Cache:** 9 dos 10 arquivos vieram do cache anterior (`inep-v1-765d7ed8...`, 228,7 MB), achado pelo prefixo da chave, e só `microdados_censo_escolar_2025_.zip` foi baixado. O cache novo, `inep-v1-ce09713a...`, ficou com 765.951.931 bytes (766 MB).
- **Download de 2025:** 537.217.189 bytes em 493,8 s (1,1 MB/s), na primeira tentativa. O reset do primeiro contato apareceu só na consulta, no HEAD do primeiro arquivo, e a nova tentativa passou.
- **Contrato de 2025:** 6,61 s para os quatro CSVs e os MD5.
- **Consulta e coleta:** a consulta levou 7,7 s, com pico de 31 MB; a coleta, 532,2 s, com pico de 156 MB. O pico da máquina inteira foi de 1,37 GB.

**Tabelas da educação no runner, em 24/12/2026** (`INEP (medição)` [51594527907](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/51594527907), com `construir_tabelas`, no commit `6bca8dc`; runner do Azure, Python 3.14.11). A opção instala `requirements-sih.txt` e constrói as tabelas dos sete anos do Censo Escolar e do Ideb com os dois motores, como na primeira publicação. Do primeiro passo ao resumo, 411 s, sem nenhum aviso:

| Etapa | Tempo | Pico de memória do processo |
|---|---:|---:|
| Consulta (10 HEAD) | 10,3 s | 31 MB |
| Coleta, com os 10 arquivos no cache (765.951.931 bytes, nada baixado): só o SHA-256 e o contrato | 44,4 s | 155 MB |
| Tabelas, supressão e teste de dedução | 220,3 s | 421 MB |

- **Resultado publicável:** os sete anos passaram nos dois motores, sem tabela reprovada no critério. São 15 arquivos, 3.652.374 bytes.
- **Memória:** o pico da máquina inteira foi de 1.710 MB.
- **A educação sozinha cabia no limite de 30 minutos que o `Publicar` tinha.** Com os arquivos no cache, a educação acrescenta cerca de 5 minutos (consulta, coleta, dependências e tabelas) a um job que hoje leva de 1 a 2. Com só o arquivo de 2025 por baixar, como na execução 51499781295, a coleta leva 532 s, e a educação, cerca de 13 minutos.
- **O pior caso é uma conta, não uma medição.** Com o cache vazio, os 228,7 MB dos outros nove arquivos somam uns 5 minutos na menor velocidade já vista (0,8 MB/s). A coleta iria a 14 minutos, a educação a 18, e o job inteiro a cerca de 22, contando 4 para o resto.
- **O que essa conta não cobre:** ano republicado passa pelo ataque conjunto com a versão no ar, de 48 a 95 s por ano numa máquina local. Um ou dois anos cabem. Os sete de uma vez, que é o caso de uma mudança de regra, levariam até 11 minutos, e só cabem com o cache.

**Educação no `Publicar`, ligada em 26/12/2026.** Os passos estão em `publicar.yml`, no mesmo desenho dos do SIH: consulta ao INEP, cache, coleta, versão no ar (`pipeline/educacao_no_ar.py`), tabelas com `--no-ar` e site com `--educacao`. Com `publicacao: {site: false}` em `catalogo/educacao.yaml`, todos são pulados, e `construir --educacao` é recusado. Ligada, o site também publica `dados/educacao/`, com o `educacao.json` e os Parquets, que a execução seguinte baixa, confere pelo SHA-256 e de onde copia os anos já publicados. **Não medido:** a sequência dentro do `Publicar` com os anos copiados; a consulta, a coleta e as tabelas de todos os anos foram medidas à parte, acima.

### PIB no runner

Medido em 24/12/2026 com o workflow `PIB (medição)`, só disparo manual, no commit `7e5daaf` ([51553817348](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/51553817348)). O job passou em 1 min 31 s, e 62 s deles são a coleta da lista de municípios.

| Item | Medido |
|---|---|
| Máquina | `ubuntu-latest`: Linux 7.0.0-1024-azure, glibc 2.43, Python 3.14.11 |
| Coleta e contrato | 17 s, com pico de memória de 248 MB |
| Planilha do PIB | 20.696.280 bytes, `Last-Modified` de 23/12/2025 12:57:00 GMT, SHA-256 `8d75f54a02a99f3bb1147fcc89d0a3017b5f836b20ca8cc431773df5f0b94950` |
| Contas Regionais | 470.338 bytes, `Last-Modified` de 17/11/2025 13:00:01 GMT, SHA-256 `8cf36207c435cf2d22d7fed7bf27694dc0bfe3255b561eae327cafc2c9f71c65` |
| `pib.parquet` | 77.965 linhas, 4.661.201 bytes, SHA-256 `90f2014325d5c5b0f1bee31163e61ffdfcdd6030921d5ddf64084d68844239a3` |

- **`ftp.ibge.gov.br` responde ao runner**, e os dois arquivos têm o mesmo SHA-256 da coleta local.
- **O SHA-256 do `pib.parquet` muda com a versão do pyarrow**, que ele grava no próprio arquivo. A coleta local usou a 26.0.0, e o runner, a 26.0.1: trocando só esse texto no arquivo local, o SHA-256 fica igual ao do runner.

### Agropecuária no runner

Medido em 24/12/2026 com o workflow `Agropecuária (medição)`, só de disparo manual, no commit `14a4795` ([51696405528](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/51696405528)). O job passou em 3 min 15 s, e 56 s deles são a coleta da lista de municípios.

| Item | Medido |
|---|---|
| Máquina | `ubuntu-latest`: Linux 7.0.0-1024-azure, glibc 2.43, Python 3.14.11 |
| API de agregados, em `servicodados.ibge.gov.br` (a rota da coleta) | HTTP 200 em 0,45 s |
| API da SIDRA, em `apisidra.ibge.gov.br` | HTTP 200 em 0,66 s |
| `ftp.ibge.gov.br` | HTTP 200 em 1,03 s |
| Ipeadata | HTTP 200 em 1,66 s |
| Coleta e contrato | 118 s, com pico de memória de 374 MB |
| Pedidos de valores | 65, com 651.647.058 bytes de JSON |
| Parquets | 26, com 1.881.152 linhas e 10.715.176 bytes; o maior, o do milho, tem 818.485 |

- **A API de agregados responde ao runner, e a coleta inteira passa no contrato.** As 65 respostas têm o mesmo SHA-256 das de uma coleta local de 25/12/2026. Os 26 Parquets também são os mesmos, fora a versão do pyarrow gravada em cada um (26.0.1 no runner e 26.0.0 aqui): trocando só esse texto no arquivo local, o SHA-256 fica igual.
- **É uma execução, e o mesmo servidor recusou o runner na véspera.** O que se sabe de cada data:

| Quando | `servicodados.ibge.gov.br` | `apisidra.ibge.gov.br` |
|---|---|---|
| 07/11/2026, 3 execuções | Não aceitou conexão TCP | Respondeu |
| 20/11/2026, 2 execuções | Respondeu | Sem registro |
| 20/12/2026, `Publicar` ([50587149109](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/50587149109)) | Não foi pedido | HTTP 403, e a coleta parou |
| 23/12/2026, `Alcance das fontes` ([51387259083](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/51387259083)) | HTTP 403 | HTTP 403 |
| 24/12/2026, `Agropecuária (medição)` ([51696405528](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/51696405528)) | Respondeu, com a coleta inteira | Respondeu |

- **Não há outra rota oficial para os anos recentes.** `ftp.ibge.gov.br` responde ao runner, mas as planilhas param em 2016 na PAM e em 2012 na PPM. A API de agregados e a da SIDRA leem o mesmo banco, recusaram o runner no mesmo dia e voltaram no mesmo dia. O motivo da recusa não foi achado.
- **O que o workflow mede:** primeiro, se cada rota responde (API de agregados, API da SIDRA, FTP e Ipeadata), o que sai no resumo mesmo se a coleta falhar; depois, o tempo, a memória, o tamanho e o SHA-256 de cada Parquet. O artefato tem só o alcance e o `agropecuaria.json`, e nada vai para o site nem para Release.
- **Se a API recusar o runner, a coleta para com o motivo**, e não tenta contornar o bloqueio. Por isso a publicação dela é isolada, como a do PIB: uma recusa mantém no site a versão que já está no ar (ver [Falha isolada por base](#falha-isolada-por-base)). Coletar uma vez por ano numa máquina local e guardar o resultado numa Release, como no Censo 2022, fica de reserva, sem implementação, para o caso de a recusa virar regra.
- **O tempo depende da origem.** Na madrugada de 25/12/2026, a mesma coleta levou cerca de 10 min numa máquina local, contra 92 e 157 s na véspera.

Coleta numa máquina local, em 24/12/2026, sem cache. Nos 60 municípios sorteados da medição, as 57.720 células dos Parquets são iguais às da SIDRA:

| Item | Medido |
|---|---|
| Coleta e contrato | 157 s, com pico de memória de 366 MB; uma segunda coleta do zero levou 92 s |
| Com `--cache` e nada novo na origem | 26 s, com os Parquets iguais byte a byte; o cache ocupa 67 MB |
| Pedidos de valores | 65 (52 da PAM e 13 da PPM), com 651.647.058 bytes de JSON depois de descomprimidos |
| PAM | 16 Parquets, 1.157.312 linhas, 7.209.728 bytes; o maior, o do milho, tem 818.485 |
| PPM | 10 Parquets, 723.840 linhas, 3.505.448 bytes; o maior, o dos bovinos, tem 466.318 |

### CNES no runner

Medido em 25/12/2026 com o workflow `CNES (medição)`, só de disparo manual, no commit `694f664` ([51742650730](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/51742650730)). O job passou em 1 min 1 s, e 26 s deles são a coleta da lista de municípios.

| Item | Medido |
|---|---|
| Máquina | `ubuntu-latest`: Linux 7.0.0-1024-azure, glibc 2.43, Python 3.14.11 |
| Arquivos do OpenDataSUS no S3 (a rota da coleta) | HTTP 206 em 0,48 s (leitos) e 0,42 s (cadastro), pedindo só o primeiro KB |
| Página do catálogo, em `dadosabertos.saude.gov.br` | Conexão recusada (Errno 111) |
| API, em `apidadosabertos.saude.gov.br` | Conexão recusada (Errno 111) |
| TabNet | HTTP 200 em 1,89 s |
| `ftp.datasus.gov.br` | Responde em 0,93 s, com o tamanho de um `.dbc` de 2.325 bytes |
| Coleta e contrato | 16 s, com pico de memória de 260 MB |
| Leitos de 2025 | 6.490.527 bytes, `Last-Modified` de 29/01/2026 16:49:55 GMT, SHA-256 `88d64426b9363862d30579966e66604be37e98d645e5ea85c4740c25c3999468` |
| Leitos de 2026 | 6.014.715 bytes, `Last-Modified` de 21/12/2026 02:32:06 GMT, SHA-256 `f9b68dd9adf0287a725fadb0401cc12950a5665dac2abe682581f2355fa8925d` |
| Cadastro de estabelecimentos | 57.378.825 bytes, `Last-Modified` de 25/12/2026 06:50:36 GMT, SHA-256 `eb13843277435ed71e11e005a365e075ed69d97f9bab3b7b38d9c52f566143e6` |
| `leitos.parquet` | 11.142 linhas, 139.277 bytes, SHA-256 `11d8a4040764d10b6e21c7ff5d2cfe580b939fa412ac51846e61f2dfa4703fd0` |
| `estabelecimentos.parquet` | 5.571 linhas, 96.453 bytes, SHA-256 `7f59146ca62c7174704755ac74d4322d9102fa111ab65deab3fb0afc1cebc512` |

- **O S3 responde ao runner, e a coleta inteira passa no contrato.** Uma coleta local do mesmo dia recebeu os três arquivos com o mesmo SHA-256. Os dois Parquets também são os mesmos, fora a versão do pyarrow gravada em cada um (26.0.1 no runner e 26.0.0 aqui).
- **A API e a página do catálogo recusam a conexão do runner.** O pipeline não usa nenhuma das duas: a API devolve 1 linha por pedido, e a licença e as datas do catálogo foram lidas numa máquina local, na medição de [`cnes.json`](../medicoes/resultados/cnes.json).
- **Os totais do país:** 522.386 leitos em dezembro de 2025, 352.906 deles do SUS, em 7.203 unidades de 3.550 municípios; e 524.794 em novembro de 2026, 355.051 do SUS, em 7.248 unidades de 3.566. Os meses não se somam.
- **O cadastro muda de um dia para o outro.** Eram 506.329 ativos na cópia de 24/12/2026 e 506.473 na de 25/12, com 141.320 desativados. Conceição das Pedras (MG) continuava sem nenhum.

### SIM e SINASC no runner

Medido em 25/12/2026 com o workflow `SIM e SINASC (medição)`, só de disparo manual, no commit `0449abc` ([51780882674](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/51780882674)). O job passou em 5 min 6 s, e 268 s deles são a coleta, a supressão e os dois motores.

| Item | Medido |
|---|---|
| Máquina | `ubuntu-latest`: Linux 7.0.0-1024-azure, glibc 2.43, Python 3.14.11 |
| Arquivos do OpenDataSUS no S3 (a rota da coleta) | HTTP 206 em 0,46 s (óbitos) e 0,44 s (nascidos vivos), pedindo só o primeiro KB |
| `ftp.datasus.gov.br` (a rota do SIM de 2024) | Responde em 1,02 s, com o tamanho do `.dbc`: 137.713.772 bytes |
| Página do catálogo, em `dadosabertos.saude.gov.br` | Conexão recusada (Errno 111) |
| API, em `apidadosabertos.saude.gov.br` | Conexão recusada (Errno 111) |
| TabNet | HTTP 200 em 1,9 s |
| Coleta, contrato, supressão e motores | 268 s, com pico de memória de 3.823 MB |
| Dedução, em 20 pares de tabela e ano | Zero nos intervalos e zero na programação linear, em todos |
| Municípios ocultos por ano | De 2 a 10 nos óbitos e de 0 a 4 nos nascidos vivos: até 0,004% do total do país |
| 2026, preliminar e fora da tabela | 912.010 óbitos e 1.504.579 nascidos vivos no país, até agosto |
| `obitos.parquet` | 55.700 linhas, 244.656 bytes, SHA-256 `e1e7286328131485e5afa311c8035da4445ad77b5c0dda6f09ee8276682df8fe` |
| `nascidos_vivos.parquet` | 55.701 linhas, 251.263 bytes, SHA-256 `f3abb136b33760ce3a25cafddac56848a9a101937d8c388cb32e165de111d73f` |

- **O S3 e o FTP respondem ao runner, e a coleta inteira passa no contrato.** Os 22 arquivos da origem têm o mesmo SHA-256 dos de uma coleta local do mesmo dia, e as contagens por ano são as mesmas. Os Parquets têm o mesmo tamanho e outro SHA-256, porque cada um grava a versão do pyarrow (26.0.1 no runner e 26.0.0 aqui).
- **A API e a página do catálogo recusam a conexão do runner,** como no CNES. O pipeline não usa nenhuma das duas.
- **Cabe no job de publicação.** Esta coleta leva 4 min e meio do `construir`, e é a que mais usa memória: 3,8 GB. É a conta de uma primeira publicação: depois dela, os anos publicados são copiados da versão no ar.
- **Nenhum registro individual saiu de lá.** O artefato tem só o alcance e o `sim_sinasc.json`, com totais do país e SHA-256.

**SIM e SINASC no `Publicar`, ligados em 26/12/2026.** Os passos estão em `publicar.yml`, depois dos da educação: decisão, consulta ao DATASUS, versão no ar, dependências, se o SIH e a educação não as instalaram, coleta, que copia os anos publicados e protege o que entra, e site com `--sim-sinasc`. O nome do passo da coleta ainda fala em ataque conjunto, que não roda mais ali desde 27/12/2026. Com `publicacao: {site: false}` em `catalogo/sim_sinasc.yaml`, só a decisão roda, sem nenhum pedido de rede, e `construir --sim-sinasc` é recusado (ver [O que é isolado no SIM e no SINASC](#o-que-é-isolado-no-sim-e-no-sinasc)). **Não medido:** a sequência dentro do `Publicar`.

### TSE no runner

Medido em 26/12/2026 com o workflow `TSE (medição)`, só de disparo manual, no commit `dbd641e` ([51970927631](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/51970927631)). O job passou em 2 min 3 s, e 51 s deles são a coleta e o contrato.

| Item | Medido |
|---|---|
| Arquivos em `cdn.tse.jus.br` (a rota da coleta) | HTTP 206 em 0,22 s (códigos de município), 0,07 s (detalhe) e 1,05 s (partidos), pedindo só o primeiro KB |
| Página do catálogo, em `dadosabertos.tse.jus.br` | HTTP 200 em 0,27 s |
| Coleta e contrato | 51 s, com pico de memória de 486 MB |
| Correspondência | 5.571 municípios, 12 com nome diferente nos dois órgãos |
| Voto por partido incompleto | 29 municípios em 2024, nenhum em 2022 e em 2026 |
| `votacao.parquet` | 81.214 linhas, 2.153.638 bytes, SHA-256 `345f7ef991e410de3e473725ae5b9201f84964bdec3c90cb85bc9959aa3f5836` |
| `partidos_2022.parquet` | 482.933 linhas, 2.133.442 bytes, SHA-256 `0d162e8a9db016e76a0c1993c017a96b72d0c663e69aa4191ec3a4c8350b7c1f` |
| `partidos_2024.parquet` | 64.567 linhas, 440.589 bytes, SHA-256 `119d863832243bec89322c3c9b1ff212034958819c4116651d55fb1a06e13e61` |
| `partidos_2026.parquet` | 434.338 linhas, 1.937.786 bytes, SHA-256 `cffbea1ab99b8b27f85954e6523e194a1cc27a2947e86c2a8f666f47cd430e8d` |

- **O CDN responde ao runner, e a coleta inteira passa no contrato.** As linhas dos quatro Parquets são as mesmas de uma coleta local do mesmo dia. O tamanho é igual e o SHA-256 não, porque cada um grava a versão do pyarrow (26.0.1 no runner e 26.0.0 aqui).
- **Cabe no job de publicação.** Esta coleta leva menos de um minuto do `construir`.

**TSE no `Publicar`, ligado em 26/12/2026.** São dois passos em `publicar.yml`, depois dos do CNES, a decisão e a coleta com `--isolar`, e o site com `--tse`. Com `publicacao: {site: false}` em `catalogo/tse.yaml`, só a decisão roda, sem nenhum pedido de rede, e `construir --tse` é recusado. **Não medido:** a sequência dentro do `Publicar`.

### Novo CAGED no runner

Medido em 25/12/2026 com o workflow `Novo CAGED (medição)`, só de disparo manual, no commit `37099d5` ([51862631120](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/51862631120)). O job passou em 30 min 27 s, e 29 min 2 s (1.742 s) deles são a coleta, a supressão e os dois motores. Uma execução só.

| Item | Medido |
|---|---|
| Máquina | `ubuntu-latest`: Linux 7.0.0-1024-azure, glibc 2.43, Python 3.14.11 |
| FTP do ministério (`ftp.mtps.gov.br`) | Responde em 8,34 s; última competência 202610, com os arquivos modificados em 30/11/2026: `MOV` com 48.303.420 bytes, `FOR` com 1.996.265 e `EXC` com 20.674 |
| Coleta, supressão e motores | 1.742 s, com pico de memória de 937 MB |
| Origem | 210 arquivos, 3.460.740.290 bytes |
| Registros lidos, até 202610 | `MOV` 268.033.879, `FOR` 7.443.259 e `EXC` 618.236 |
| 2021 | 20.950.053 admissões, 18.173.320 desligamentos, saldo 2.776.733 |
| 2022 | 22.728.893 admissões, 20.715.632 desligamentos, saldo 2.013.261 |
| 2023 | 23.301.488 admissões, 21.847.364 desligamentos, saldo 1.454.124 |
| 2024 | 25.607.493 admissões, 23.929.918 desligamentos, saldo 1.677.575 |
| Dedução, nos quatro anos | Zero por subtração e zero nos dois motores, com as duas tabelas juntas |
| Células ocultas, por ano e município | De 0,84% a 1,46% nas admissões, de 1,11% a 2,12% nos desligamentos e de 1,47% a 2,59% no saldo |
| Células ocultas, por mês e município | De 13,83% a 15,76% nas admissões, de 14,08% a 18,2% nos desligamentos e de 19,81% a 23,66% no saldo |
| 2025 e 2026, preliminares e fora das tabelas | 12 meses e 10 meses, com arquivos até 202610 |
| `municipio_ano.parquet` | 22.280 linhas, 260.898 bytes, SHA-256 `5b19167f06175345fbf1079e3d871acc5cd761cb32695e59fd7baf19f780baad` |
| `municipio_mes.parquet` | 267.360 linhas, 1.418.780 bytes, SHA-256 `ee9d6b0c7dd1579e43d9b2c075058f0aad1dee0fb9df604c49efed8933dee7aa` |

- **O FTP responde ao runner, e a coleta inteira passa no contrato.** Os 210 arquivos da origem têm o mesmo SHA-256 dos de uma coleta local do mesmo dia, e os totais do país e a supressão são os mesmos. Os dois Parquets têm as mesmas linhas e o mesmo tamanho, e outro SHA-256, porque cada um grava a versão do pyarrow (26.0.1 no runner e 26.0.0 aqui).
- **No runner, leva mais tempo e usa menos memória que na máquina local.** A coleta local levou 22 min, com outra medição rodando junto, e teve pico de 1,2 GB. Por causa dessa outra medição, os tempos não se comparam com rigor.
- **Não cabe no `construir` do `Publicar`.** Ele tem 60 min, e as seis bases ligadas já somam cerca de 20 num dia comum e 51 no pior caso. Esta coleta leva mais 29 min 2 s. Ligar o Novo CAGED pede outro limite ou um job à parte: uma decisão que fica para quando ele for ligado.
- **Nenhum registro individual saiu de lá.** O artefato tem só o alcance, o `caged.json` e os dois Parquets, que são agregados.

### Siconfi no runner

Medido em 26/12/2026 com o workflow `Siconfi (medição)`, só de disparo manual, no commit `63cd8ef` ([51893317599](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/51893317599)). O job passou em 3 h 7 min 26 s, e 3 h 6 min 44 s (11.204 s) deles são a coleta e o contrato. Uma execução só. Foi a única destas quatro num runner da AWS: o kernel é `7.0.0-1021-aws`, e não `azure`.

| Item | Medido |
|---|---|
| Máquina | `ubuntu-latest`: Linux 7.0.0-1021-aws, glibc 2.43, Python 3.14.11 |
| API do Tesouro (`apidatalake.tesouro.gov.br`) | 3 de 3 declarações de 2025 responderam, com HTTP 200: 1.063.733 bytes em 1,46 s, 663.770 em 1,19 s e 202.319 em 0,67 s |
| Coleta e contrato | 11.204 s, com pico de memória de 361 MB |
| Pedidos | 11.201, pelo contador do coletor |
| 2024 | 5.569 consultas, em 5.570 s (92,8 min); 1.851.006.393 bytes lidos |
| 2025 | 5.570 consultas, em 5.571 s (92,9 min); 1.792.562.249 bytes lidos |
| 2024, com dado | 5.551 municípios na receita (99,68%) e 5.553 na despesa (99,71%); receita total de R$ 1.333,0 bilhões e despesa empenhada de R$ 1.404,3 bilhões |
| 2025, com dado | 5.521 municípios na receita (99,12%) e 5.522 na despesa; receita total de R$ 1.437,2 bilhões e despesa empenhada de R$ 1.461,9 bilhões |
| `receitas_2024.parquet` | 5.571 linhas, 754.466 bytes, SHA-256 `f54ec7f92d59696b84a71e9396984329dde0f0c0009b86bcb324ff9caa84fb64` |
| `despesas_2024.parquet` | 5.571 linhas, 968.912 bytes, SHA-256 `ae98b1867986f4d6f43f4f9f368a557f8a9df800849bfc8ed9983865e4e2cdd9` |
| `funcoes_2024.parquet` | 5.571 linhas, 2.771.689 bytes, SHA-256 `e73ff31a55ddf1a2ec7e07fb83b49e23f24bc23a4130bd18777ae6c2f836c14f` |
| `receitas_2025.parquet` | 5.571 linhas, 745.692 bytes, SHA-256 `9a890464497633f37717887d432a5df0e4f3ad4021f3100bb4519546e226f97a` |
| `despesas_2025.parquet` | 5.571 linhas, 924.177 bytes, SHA-256 `4ddf061e6b176e7d7fe12f2a96255eac3f6184c06dddd9d4b5161ac88c00dfcf` |
| `funcoes_2025.parquet` | 5.571 linhas, 2.782.965 bytes, SHA-256 `06aa7be1ae7765372678846950dc4f37bd3f0594b92acd916238db1f727235d6` |

- **A API responde ao runner, e a coleta inteira passa no contrato.** Os bytes lidos e o SHA-256 dos valores de cada tabela e ano são os da coleta local do mesmo dia, que também levou 93 min por ano. Os seis Parquets têm as mesmas linhas e o mesmo tamanho, e outro SHA-256, porque cada um grava a versão do pyarrow (26.0.1 no runner e 26.0.0 aqui).
- **O ritmo de uma consulta por segundo se confirma no runner:** 92,8 e 92,9 min por ano, contra os 93 previstos.
- **Não cabe no `Publicar`.** São 3 h 6 min 44 s, para um `construir` de 60 min. Cabe no limite de 6 h do runner e no de 300 min do próprio workflow. Por isso a coleta é mensal e fica fora dele (ver [Release mensal do Siconfi](#release-mensal-do-siconfi)).
- **Os 11.201 pedidos são 62 a mais que as 11.139 consultas** (5.569 de 2024 e 5.570 de 2025). São as confirmações no extrato de entregas, uma para cada município sem declaração: 15 em 2024 e 47 em 2025.
- **Nada de pessoa saiu de lá.** O artefato tem o alcance, o `siconfi.json`, os Parquets e o aviso da licença, a ODbL.

**A primeira coleta mensal, em 27/12/2026.** O `Coletar Siconfi` rodou no commit `79b3756` ([52032633011](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/52032633011)), disparado à mão, e publicou a Release `siconfi-atual`. Foram 3 h 8 min 35 s do disparo ao fim, e 3 h 8 min 25 s de job. Uma execução só:

| Item | Medido |
|---|---|
| Testes do Siconfi, sem rede | 49 s |
| Lista de municípios | 24 s |
| Coleta e contrato | 3 h 6 min 44 s, com 11.201 pedidos: 5.569 consultas em 5.569 s (2024) e 5.570 em 5.571 s (2025) |
| Conferência dos arquivos, como a página os lê | 2 s |
| Troca da Release | 14 s |
| 2024, com dado | 5.551 municípios na receita e 5.553 na despesa; receita total de R$ 1.333,0 bilhões e despesa empenhada de R$ 1.404,3 bilhões |
| 2025, com dado | 5.521 municípios na receita e 5.522 na despesa; receita total de R$ 1.437,2 bilhões e despesa empenhada de R$ 1.461,9 bilhões |
| `receitas_2024.parquet` | 5.571 linhas, 754.538 bytes, SHA-256 `f7bf831c4f70bd6c67867968b0c9372b8d9dd866c3445cbddffa04194c3f3e9e` |
| `despesas_2024.parquet` | 5.571 linhas, 968.990 bytes, SHA-256 `3f9b3d7e5639f973b7a32d42cc54aeafc2df01bad389bb0b2de18a96f920fd83` |
| `funcoes_2024.parquet` | 5.571 linhas, 2.771.965 bytes, SHA-256 `9c8bf5866778e1c0f7582bb6d60dd8400194875ea2df93755435027454dd06c7` |
| `receitas_2025.parquet` | 5.571 linhas, 745.764 bytes, SHA-256 `38e9659ebfac9a79e73161ffe6c5bd1b34a2ca146e1365a973913f61310392d1` |
| `despesas_2025.parquet` | 5.571 linhas, 924.255 bytes, SHA-256 `d6e1fd102b178b20916da95f578a703465e7b7fee9f096cfb8d34ddacf6f30e9` |
| `funcoes_2025.parquet` | 5.571 linhas, 2.783.241 bytes, SHA-256 `004695b0cdf7095cea6a389dc35d377eaafdd349720c75b632d94f1667c16d65` |
| `siconfi.json` | 32.760 bytes, SHA-256 `1b7448f984ef5d42a942c89cf47aec966a23896e459aab9d0c872d546711a325` |
| `licenca.txt` | 652 bytes, SHA-256 `eb46858a591164fbbc92ca34c68c18e15417a6668746e122728a0fead89c9ea7` |

- **Os valores são os da coleta local de 26/12/2026.** Os bytes lidos da API, a cobertura, os totais e o SHA-256 dos valores de cada tabela e ano são iguais: nenhuma declaração mudou entre as duas. Por isso as medidas de página do ensaio com as sete bases continuam valendo.
- **Os Parquets têm de 72 a 276 bytes a mais que os da medição anterior,** com as mesmas linhas. O pyarrow passou de 26.0.1 para 27.0.0 entre as duas; não foi verificado se a diferença é só essa.
- **O pico de memória não foi medido aqui.** Este workflow não o mede; os 361 MB de cima são da medição anterior, com o mesmo comando.

### SINISA no runner

Medido em 26/12/2026 com o workflow `SINISA (medição)`, só de disparo manual, no commit `62ca271` ([51904830229](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/51904830229)). O job passou em 3 min 7 s, e 146 s deles são a coleta e o contrato. Uma execução só.

| Item | Medido |
|---|---|
| Máquina | `ubuntu-latest`: Linux 7.0.0-1024-azure, glibc 2.43, Python 3.14.11 |
| Menu do SINISA, em `www.gov.br` | HTTP 200 em 1,54 s |
| Página da edição de 2026 | HTTP 200 em 1,2 s |
| Planilha da gestão municipal | HTTP 206 em 0,41 s, pedindo só o primeiro KB |
| Painel de indicadores, em `indicadores-sinisa-2025.cidades.gov.br` | HTTP 403 em 0,9 s |
| Coleta e contrato | 146 s, com pico de memória de 221 MB |
| Dez planilhas, 2024 e 2025 | 127.685.740 bytes |
| Responderam, em 2024 e em 2025 | Gestão municipal 4.707 e 4.716; água 5.144 e 5.272; esgoto 2.749 e 2.856; limpeza urbana 4.854 e 4.863; drenagem 4.845 e 4.802 |
| Não responderam, em 2024 e em 2025 | Gestão municipal 863 e 855; limpeza urbana 716 e 708; drenagem 725 e 769 |
| Fora da planilha, em 2024 e em 2025 | Água 426 e 299; esgoto 2.821 e 2.715 |
| `sinisa.parquet` | 11.142 linhas, 735.339 bytes, SHA-256 `889a338f950ae3c0f8adb3e9541288dba620357f706e7b2a0e3bb5d40eeaf1dc` |

- **O `www.gov.br` responde ao runner, e a coleta inteira passa no contrato,** inclusive a conferência com os relatórios oficiais da mesma edição. Os números por módulo e ano e o conteúdo do Parquet são os de uma coleta local do mesmo dia. O tamanho é igual e o SHA-256 não, porque cada um grava a versão do pyarrow (26.0.1 no runner e 26.0.0 aqui).
- **O painel recusa o runner com HTTP 403.** A coleta não usa o painel: só o menu, a página da edição e as planilhas. O endereço está na lista do alcance e fica fora do contrato.
- **No runner, leva mais tempo e usa mais memória que na máquina local,** que levou 35 s, 24 deles de rede, com pico de 156 MB. Não foi medido quanto dos 146 s é rede.
- **Cabe no `Publicar`.** O `construir` tem 60 min, e as seis bases ligadas somam cerca de 20 num dia comum e 51 no pior caso; esta coleta leva menos de 3.
- **O artefato tem só o alcance, o `sinisa.json` e o Parquet.** As planilhas, com nome de prestador e texto livre, não estão nele.

### SINESP no runner

Medido em 26/12/2026 com o workflow `SINESP (medição)`, só de disparo manual, no commit `68d86b6` ([51987939566](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/51987939566)). O job passou em 9 min 30 s, e 467 s deles são a coleta, a supressão e os dois motores. Uma execução só.

| Item | Medido |
|---|---|
| Máquina | `ubuntu-latest`: Linux 7.0.0-1024-azure, glibc 2.43, Python 3.14.11 |
| Página das planilhas, em `www.gov.br` | HTTP 200 em 1,64 s |
| Planilha de 2025 | HTTP 206 em 0,41 s, pedindo só o primeiro KB |
| Mapa da Segurança Pública, em PDF | HTTP 206 em 0,41 s, pedindo só o primeiro KB |
| Coleta, supressão e motores | 467 s, com pico de memória de 676 MB |
| Cinco planilhas, de 2021 a 2025 | 124.115.042 bytes, todas geradas em 17/12/2026 |
| Correspondência | 5.570 municípios: 5.564 pelo nome da DTB e 6 por exceção |
| Dedução, nos quatro indicadores de vítimas e nos mandados | Zero nos intervalos e zero na programação linear, em todos |
| Homicídio doloso, 2021 a 2025 | 181.930 no país; 33,08% das células e 2,074% do total ocultos |
| Tentativa de homicídio | 178.667 no país; 28,74% das células e 1,94% do total ocultos |
| Morte no trânsito | 122.559 no país; 29,12% das células e 2,877% do total ocultos |
| Morte em rodovia federal | 28.637 no país; 24,17% das células e 3,576% do total ocultos |
| Mandados cumpridos, por ano | De 210.183 (2021) a 294.560 (2025) no país; de 25,89% a 31,76% das células e de 0,878% a 1,201% do total ocultos |
| `vitimas.parquet` | 5.570 linhas, 96.323 bytes, SHA-256 `152cdfb197906d1684c8348f91145e5bb6892b239c6c71cfa176327c6b4a0fb2` |
| `mandados.parquet` | 27.850 linhas, 149.096 bytes, SHA-256 `7d1536be38b350ebd3a6a450a795995aba0f12424805416f020d9c9fe8e4818d` |

Contra o Mapa da Segurança Pública e a PRF, o país fica assim (o primeiro número é o desta coleta, o segundo é o oficial):

| Indicador e ano | Coleta | Oficial | Diferença |
|---|---|---|---|
| Homicídio doloso, 2024 | 35.136 | 35.138 | −0,006% |
| Homicídio doloso, 2025 | 31.601 | 31.448 | 0,487% |
| Tentativa de homicídio, 2024 | 36.974 | 37.359 | −1,031% |
| Tentativa de homicídio, 2025 | 33.881 | 34.199 | −0,93% |
| Morte no trânsito, 2024 | 26.219 | 26.200 | 0,073% |
| Morte no trânsito, 2025 | 25.074 | 25.030 | 0,176% |
| Morte em rodovia federal, 2021 a 2025 | 5.398; 5.440; 5.596; 6.160; 6.043 | 5.397; 5.441; 5.627; 6.160; 6.043 | 0,019%; −0,018%; −0,551%; 0%; 0% |
| Mandados cumpridos, 2024 | 278.192 | 278.192 | 0% |
| Mandados cumpridos, 2025 | 294.560 | 294.568 | −0,003% |

- **O `www.gov.br` responde ao runner, e a coleta inteira passa no contrato,** com todas as diferenças abaixo do limite de 2%. As cinco planilhas têm o mesmo SHA-256 das de uma coleta local do mesmo dia, e as contagens e a supressão são as mesmas. Os dois Parquets têm as mesmas linhas e o mesmo tamanho, e outro SHA-256, porque cada um grava a versão do pyarrow (26.0.1 no runner e 26.0.0 aqui).
- **No runner, leva mais tempo e usa mais memória que na máquina local,** que levou 392 s, com pico de 577 MB.
- **Cabe no `Publicar`, com pouca folga.** O `construir` tem 60 min, e as seis bases ligadas somam cerca de 20 num dia comum e 51 no pior caso; esta coleta leva 7 min 47 s. Os 69 s da lista de municípios e os 17 s das dependências dos motores ficam fora desse tempo.
- **Não cobre o ataque entre versões.** Ele é de 27/12/2026, um dia depois desta medição, e nunca rodou no runner. A virada de um mês para o outro, com duas versões reais, também não. O tempo dele soma ao desta coleta (ver [Vítimas e mandados, entre versões](privacidade-e-supressao.md#vítimas-e-mandados-entre-versões)).
- **Nenhum registro de ocorrência saiu de lá.** O artefato tem o alcance, o `sinesp.json` e os dois Parquets.

### INPE no runner

Medido em 26/12/2026 com o workflow `INPE (medição)`, só de disparo manual, no commit `74e3e35` ([52034776161](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/52034776161)). O job passou em 1 min 53 s, e 68 s deles são a coleta e o contrato. Uma execução só.

| Item | Medido |
|---|---|
| Máquina | `ubuntu-latest`: Linux 7.0.0-1024-azure, glibc 2.43, Python 3.14.11 |
| Data do PRODES, em `terrabrasilis.dpi.inpe.br` | HTTP 200 em 0,63 s |
| Áreas do PRODES no Pantanal, no mesmo servidor | HTTP 200 em 0,75 s |
| Página de citações e licença do TerraBrasilis | HTTP 200 em 1,22 s |
| Listagem dos focos anuais, em `dataserver-coids.inpe.br` | HTTP 200 em 0,98 s |
| Arquivo de focos de 2025, no mesmo servidor | HTTP 206 em 0,39 s, pedindo só o primeiro KB |
| Satélite de referência, em `data.inpe.br` | HTTP 200 em 0,54 s |
| Página de estatísticas dos focos, no mesmo servidor | HTTP 206 em 0,61 s, pedindo só o primeiro KB |
| Perguntas frequentes do Programa Queimadas, com a licença | HTTP 200 em 0,88 s |
| Coleta e contrato | 68 s, com pico de memória de 496 MB |
| PRODES | Atualizado na origem em 16/10/2026; sete recortes, 9.900.646 bytes em 14 arquivos |
| Municípios por recorte do PRODES | Amazônia 559, na floresta e na vegetação não florestal; Caatinga 1.209; Cerrado 1.433; Mata Atlântica 3.083; Pampa 230; Pantanal 22 |
| Focos, de 2003 a 2025 | 5.244.366 do satélite de referência (`AQUA_M-T`); 135.110.289 bytes em 23 arquivos |
| Focos em 2024 e em 2025 | 278.299, em 4.502 municípios, e 136.393, em 4.287 |
| `prodes.parquet` | 124.914 linhas, 1.201.526 bytes, SHA-256 `4d37100320f5221dbeee5da7537be7432d698262012df5dd3929c069fef84d65` |
| `focos_satelite_referencia.parquet` | 128.133 linhas, 1.396.805 bytes, SHA-256 `6da3b3e85fe524a9a28c1262cb05f34129ee8ef684dd5dffadf8b06accf9c255` |

- **As oito rotas respondem ao runner, e a coleta inteira passa no contrato,** inclusive a leitura das duas páginas que declaram a licença. Os 38 arquivos da origem têm o mesmo SHA-256 dos da medição local do mesmo dia, e os dois Parquets, as mesmas linhas e o mesmo tamanho. Numa coleta local de 27/12/2026, os dois saíram com o mesmo SHA-256 da tabela.
- **No runner, leva mais tempo e usa um pouco mais de memória que na máquina local,** que levou de 15 a 18 s, com pico de 473 MB. Não foi medido quanto dos 68 s é rede.
- **Cabe no `Publicar`.** O `construir` tem 60 min, e as seis bases no ar levaram 31 na primeira publicação; esta coleta leva pouco mais de um.
- **O artefato tem só o alcance, o `inpe.json`, os dois Parquets e o aviso da licença, a CC BY-SA 4.0.** Os arquivos da origem, com a coordenada de cada foco, não estão nele.

### Trava de queda

Medido entre as versões de setembro e outubro de 2026, só em SP, porque é a única UF com as duas versões guardadas. Queda de 30% ou mais, com pelo menos 100 internações:

| Eixo e visão | Pares município-período | Mudaram | Acionaram a trava | Alarmes falsos |
|---|---:|---:|---:|---:|
| Competência, por hospital | 3.555 | 21 | 3 | 0 |
| Competência, por residência | 14.989 | 100 | 3 | 0 |
| Mês da alta, por hospital | 4.014 | 36 | 4 | 0 |
| Mês da alta, por residência | 16.676 | 141 | 4 | 0 |

Todos os acionamentos são de Santo André. "Alarme falso" aqui é queda em que o valor novo condiz com a mediana das competências 2501 a 2508, que não mudaram: não houve nenhum, porque por competência o valor novo ficou de 64% a 72% abaixo dela. Por competência, baixar a base para 20 internações ou subir o limite para 50% não muda a contagem. É uma única republicação, em um único estado: o limite precisa ser reavaliado com mais versões.

Comparar com a própria história, em vez de comparar versões, seria pior: 36 pares que nem mudaram estão abaixo de 70% da mediana.

**A trava age em dois níveis, no eixo publicado.** O município é comparado por mês da alta, que é o que a página mostra; a competência serve para achar a causa. Nos 4 acionamentos por mês da alta, o valor novo também fica abaixo de 70% da mediana.
- **Município e mês: marca, não bloqueia.** O site publica o valor novo, que é o do arquivo oficial mais recente, marcado como "em revisão", com o valor da versão anterior ao lado e fora de variações e comparações. O TabNet já mostra a mesma versão, conferido em Santo André por competência; por mês da alta, ele não tem como confirmar. A marca sai sozinha quando uma versão seguinte volta para dentro do limite. O valor antigo nunca substitui o novo: misturar versões quebra as margens, e o antigo também pode estar errado, como em Paulínia.
- **Publicação inteira: só em falha estrutural.** Queda de 5% ou mais no total de uma UF e competência (a maior medida foi −0,88%), ou arquivo que reprove o contrato. Nesses casos o site anterior continua no ar e um alerta é aberto.

Barrar a publicação inteira por causa de um município teria parado 5.570 páginas por 6 estabelecimentos de uma cidade, e por tempo indeterminado.

**No pipeline, em 08/11/2026** (`sih_trava.py`, [`trava_f1b.json`](../medicoes/resultados/trava_f1b.json)). Sobre as tabelas já suprimidas, no mesmo par de versões de SP e com as 27 UFs: por mês da alta, 4 acionamentos por residência e 4 por hospital, todos de Santo André, de 2604 a 2607, e nenhum em outro município. Entre os pares visíveis nas duas versões, mudaram 2 por residência e 1 por hospital em 2025, e 139 e 18 em 2026. A maior queda de uma UF numa competência foi de 0,88%, abaixo dos 5% da falha estrutural. A trava parte das células visíveis na versão anterior. Se a célula some da tabela nova, que só tem chaves com alguma AIH, conta como queda para zero; se fica oculta, não é comparada, porque não há valor publicado. A medição foi refeita com essa regra, com o mesmo resultado.
