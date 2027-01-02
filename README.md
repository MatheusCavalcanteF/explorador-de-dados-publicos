# Explorador de Dados Públicos

[![CI](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/workflows/ci.yml/badge.svg)](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/workflows/ci.yml)
[![Publicar](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/workflows/publicar.yml/badge.svg)](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/workflows/publicar.yml)

Site estático e gratuito com dados oficiais de cada município brasileiro, em que cada número mostra de onde veio, quando foi coletado e como conferir na fonte.

**Site:** https://matheuscavalcantef.github.io/explorador-de-dados-publicos/

## O problema

Os dados públicos dos municípios existem, mas cada base mora num sistema diferente, com formato, código de município e armadilhas próprios. Para comparar internações, emprego e educação de uma cidade é preciso passar por um FTP, um `.dbc`, um `.7z` de centenas de megabytes, uma planilha com cabeçalho na linha 10 e uma API por município. E um número copiado de um painel raramente diz de que versão do arquivo saiu.

## A solução

Um pipeline em Python que baixa as fontes oficiais, recusa dado fora do contrato e gera um site estático no GitHub Pages, sem servidor, login ou custo de operação. Cada número na tela abre o painel **Fonte e método**: órgão e pesquisa, link exato para o valor na origem (ou os passos para chegar a ele), período de referência, data da coleta, hash SHA-256 do arquivo coletado e ressalvas.

O plano completo, com as medições que decidiram cada escolha, está em [`docs/plano.md`](docs/plano.md).

## O que já está no ar (etapa F1a e primeira tela da F2)

Publicado inicialmente em 08/11/2026 pela execução manual [42442355751](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/42442355751) do workflow `Publicar`, e atualizado em 23/12/2026 pela execução [51402072292](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/51402072292) com a página de consulta e a coleta pelas planilhas `.ods` oficiais do IBGE:

- Uma página para cada um dos **5.571 municípios** da Divisão Territorial Brasileira 2025 do IBGE, com data-base em 31/12/2025, informada no rodapé de cada página. Cada página traz a população estimada de 2026 e a do Censo 2022. Há busca por nome e listas por estado.
- A página de [consulta](https://matheuscavalcantef.github.io/explorador-de-dados-publicos/consulta/) da série de população por município e ano (2013 a 2026, sem 2022 e 2023), lendo o Parquet direto no navegador com comparação entre municípios, em até 12 painéis no mesmo link, aviso das quebras metodológicas (2018 e 2024), tabela e exportação em CSV e PNG.
- No painel **Fonte e método**: link para a planilha `.ods` oficial do IBGE em `ftp.ibge.gov.br` de onde o número saiu, período de referência, data da coleta e SHA-256 do arquivo coletado, além do arquivo da DTB de onde vêm código, nome e UF.
- Para buscadores: [sitemap](https://matheuscavalcantef.github.io/explorador-de-dados-publicos/sitemap.xml) com as 5.599 páginas, link canônico, Open Graph e JSON-LD do tipo `Dataset` em cada uma, com fonte oficial, licença da base, período e município.
- O Censo 2022 ficou guardado como partição fechada na Release [`ibge-censo-2022`](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/releases/tag/ibge-censo-2022). As próximas execuções leem a Release e só a conferem com a fonte; se a fonte mudar, o pipeline para.
- O [manifesto](manifesto/) da execução está no git: arquivos coletados com hash, totais por UF, hash dos valores de cada fonte e o resultado das conferências.

Conferido no site publicado. O CI pediu ao site, em Python e Node, o Parquet da população, a página de Santos e o sitemap: endereço, gzip, `Range`, `HEAD`, sitemap e leitor bateram com o plano, e 30 links exatos sorteados por métrica devolveram o valor publicado. Depois, fora do CI, o sitemap trouxe exatamente as páginas esperadas pela lista de municípios, e o JSON-LD de Santos passou no validador do pipeline com os mesmos valores do Parquet ([`endereco_e_buscadores.json`](docs/medicoes/resultados/endereco_e_buscadores.json)). Em 07/11/2026, ainda no endereço anterior, Chrome 157, Firefox 159 e WebKit 27.2 receberam o Parquet de 225.932 bytes com 116.787 em gzip e o mesmo SHA-256 do build, `Range` voltou `206` com bytes crus, e o leitor em JavaScript leu as 5.571 linhas sem divergência da coleta; esse teste nos navegadores não foi refeito no endereço novo. O build do site tem 5.608 arquivos e 58,1 MB. A página de município tem mediana de 10,1 KB, 3,7 KB deles de JSON-LD; servida em gzip, 3,0 KB numa amostra de 25 páginas.

A publicação semanal foi religada em 07/11/2026, aos domingos às 00:47 UTC. A primeira execução agendada, a [43688982146](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/43688982146), de 15/11/2026, coletou, publicou e conferiu sozinha. Ela começou às 07:13 UTC, 6 h 26 min depois da hora marcada: o horário do agendamento não é garantido, e nada no projeto depende dele.

## No ar desde 26/12/2026

Em 26/12/2026, seis bases foram ligadas no catálogo e entraram no site: educação (Censo Escolar e Ideb), PIB dos Municípios, agropecuária, leitos e estabelecimentos de saúde, óbitos com nascidos vivos, e eleições. A primeira publicação, na [execução 52020404742](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/52020404742), levou 32 min 11 s, do disparo às conferências, sem nenhuma reprovação.

No ensaio local do mesmo dia, com as fontes de verdade, o site ficou com 5.672 arquivos e 426,0 MB, para um limite de 1 GB no GitHub Pages. A página de município tem mediana de 71,4 KB, 17,0 KB com gzip, e a maior tem 78,1 KB, para um limite de 100 KB. Se a fonte de uma base falhar, o resto do site é publicado assim mesmo.

## Dados abertos

Os arquivos que o site usa podem ser baixados e lidos de qualquer lugar. Estes caminhos são estáveis:

| Arquivo | Conteúdo | Colunas |
|---|---|---|
| [`dados/ibge/populacao.parquet`](https://matheuscavalcantef.github.io/explorador-de-dados-publicos/dados/ibge/populacao.parquet) | Um município por linha, com a estimativa mais recente e o Censo 2022 | `codigo`, `nome`, `uf`, `populacao_estimada`, `populacao_censo_2022` |
| [`dados/ibge/populacao_por_ano.parquet`](https://matheuscavalcantef.github.io/explorador-de-dados-publicos/dados/ibge/populacao_por_ano.parquet) | Um município e ano por linha, de 2013 a 2026, sem 2022 e 2023 | `codigo`, `ano`, `populacao`, `comparavel_desde` |
| [`dados/ibge/populacao_por_ano.json`](https://matheuscavalcantef.github.io/explorador-de-dados-publicos/dados/ibge/populacao_por_ano.json) | A ficha da série: SHA-256 e tamanho do Parquet acima, endereço, coleta e SHA-256 do arquivo do IBGE de cada ano, quebras e notas | (JSON) |

```python
import pandas as pd

serie = pd.read_parquet("https://matheuscavalcantef.github.io/explorador-de-dados-publicos/dados/ibge/populacao_por_ano.parquet")
santos = serie[serie["codigo"] == "3548500"]
```

- **Não muda:** o caminho, o formato, e o nome, o tipo e o sentido de cada coluna. Se um dia precisar, a versão nova sai em outro caminho.
- **Pode mudar:** colunas e anos novos, a ordem das linhas e os valores que o IBGE revisar. Leia as colunas pelo nome.
- **Cuidado ao comparar anos:** linhas com `comparavel_desde` diferente estão em lados opostos de uma quebra de série. Valor nulo é ausência de estimativa, nunca zero.
- **Fonte a citar:** IBGE, Estimativas de População e Censo Demográfico 2022.

Mais sete bases têm caminhos estáveis. Seis estão no ar desde 26/12/2026, e as finanças municipais, ligadas em 27/12/2026, entram na próxima publicação. Em cada pasta, a ficha em JSON lista os arquivos Parquet, com o tamanho e o SHA-256 de cada um, a fonte e as ressalvas:

| Base | Ficha | Arquivos | Fonte a citar |
|---|---|---|---|
| Educação | [`dados/educacao/educacao.json`](https://matheuscavalcantef.github.io/explorador-de-dados-publicos/dados/educacao/educacao.json) | Escolas, matrículas, docentes e turmas por rede, matrículas por etapa, um arquivo por ano desde 2019, e o Ideb | INEP, Censo Escolar e Ideb |
| PIB dos Municípios | [`dados/pib/pib.json`](https://matheuscavalcantef.github.io/explorador-de-dados-publicos/dados/pib/pib.json) | PIB, PIB per capita, valor adicionado e impostos, de 2010 a 2023 | IBGE, Produto Interno Bruto dos Municípios |
| Agropecuária | [`dados/agropecuaria/agropecuaria.json`](https://matheuscavalcantef.github.io/explorador-de-dados-publicos/dados/agropecuaria/agropecuaria.json) | Um arquivo por lavoura (16) e um por rebanho (10), de 2013 a 2025 | IBGE, Produção Agrícola Municipal e Pesquisa da Pecuária Municipal |
| Leitos e estabelecimentos de saúde | [`dados/cnes/cnes.json`](https://matheuscavalcantef.github.io/explorador-de-dados-publicos/dados/cnes/cnes.json) | Leitos por município e mês, e estabelecimentos ativos | Ministério da Saúde, CNES |
| Óbitos e nascidos vivos | [`dados/sim_sinasc/sim_sinasc.json`](https://matheuscavalcantef.github.io/explorador-de-dados-publicos/dados/sim_sinasc/sim_sinasc.json) | Total por município de residência e ano, de 2016 a 2025 | Ministério da Saúde, SIM e SINASC |
| Eleições | [`dados/tse/tse.json`](https://matheuscavalcantef.github.io/explorador-de-dados-publicos/dados/tse/tse.json) | Comparecimento e votos por turno e cargo, e votos válidos por partido, em 2022, 2024 e 2026 | Tribunal Superior Eleitoral, Portal de Dados Abertos |
| Finanças municipais | [`dados/siconfi/siconfi.json`](https://matheuscavalcantef.github.io/explorador-de-dados-publicos/dados/siconfi/siconfi.json) | Receita por origem, despesa por natureza e despesa por função, um arquivo por ano, em 2024 e 2025, com o aviso da licença, a ODbL-1.0, em `licenca.txt` | Secretaria do Tesouro Nacional, Siconfi |

Em `dados/consulta/` ficam as séries do PIB e do PIB per capita por município e ano, em reais, com a ficha ao lado. As fichas `bovinos_por_ano.json` e `ovinos_por_ano.json` apontam para os arquivos `bovinos.parquet` e `ovinos.parquet` já disponíveis em `dados/agropecuaria/ppm/`. A nova ficha de ovinos entra na próxima publicação.

No campo **Métrica**, escolha **Efetivo bovino** ou **Efetivo ovino** para comparar o número de cabeças em 31 de dezembro de cada ano. Para ver as duas espécies lado a lado, abra um painel para cada uma. A página distingue o zero arredondado do zero declarado pelo IBGE e explica os sinais da pesquisa na legenda.

Na próxima publicação, o campo **Métrica** ganha a opção **Escolas da rede municipal**. Ela permite comparar, por exemplo, Santos e Campinas de 2019 a 2025, com os dados do Censo Escolar do Inep. A série conta as escolas municipais com pelo menos uma matrícula no ano, não os alunos, e deixa de fora as redes federal, estadual e privada. Município ou ano sem dado aparece com o motivo, nunca como zero. "Fonte e método" traz o arquivo do Inep de cada ano e a data da coleta, quando ela foi guardada.

A ficha `escolas_municipais_por_ano.json`, em `dados/consulta/`, aponta para os arquivos `censo_mun_rede.parquet` de cada ano, já disponíveis em `dados/educacao/`. A [busca em português](#busca-em-português) para esta métrica entra na mesma publicação e abre o mesmo painel. Detalhes e medição: [Escolas municipais na consulta](docs/plano/arquitetura.md#escolas-municipais-na-consulta).

Também para a próxima publicação, **Estabelecimentos de saúde ativos** permite comparar municípios na data da cópia do CNES. O total inclui estabelecimentos públicos e privados e não indica atendimento pelo SUS. Escolha a opção no campo **Métrica**. O link guarda o dia exato e, quando a posição muda, pede uma escolha antes de abrir a nova. Veja [CNES na consulta](docs/plano/arquitetura.md#cnes-na-consulta).

Na próxima publicação, escolha **Comparecimento no 1º turno para presidente** no campo **Métrica** ou abra a comparação pela seção de eleições do município. O TSE informa quantos eleitores compareceram em 2022 e 2026. O total inclui voto em trânsito e difere de votos válidos e de população residente. Veja [Eleições na consulta](docs/plano/arquitetura.md#eleições-na-consulta).

Em educação, óbitos e nascidos vivos, valor nulo também pode ser contagem oculta por privacidade.

Internações do SUS, emprego formal, saneamento, segurança pública e meio ambiente ainda não vão ao site (`publicacao: {site: false}`), e os arquivos deles só entram nesta lista quando forem ligados. Caminhos, colunas, tipos, política completa e disponibilidade: [Dados abertos e caminhos estáveis](docs/plano/arquitetura.md#dados-abertos-e-caminhos-estáveis).

## Busca em português

A página de consulta aceita perguntas sobre a população estimada, o PIB, o PIB per capita, os efetivos bovino e ovino e as escolas da rede municipal, conforme as séries disponíveis. As buscas por rebanhos e por escolas entram na próxima publicação. Experimente "quantos habitantes tinha Campinas em 2020?" ou "PIB de Londrina e Maringá desde 2015". A pergunta gera o mesmo endereço que os campos do painel. A tela mostra a métrica, os municípios e o período para você conferir. Tudo roda no navegador, com dicionário de sinônimos e correspondência aproximada, em `web/pergunta.js` (210,5 KB, ou 60,9 KB com gzip).

"Gado de Santos e Recife desde 2021 em tabela" oferece dois links, um para bovinos e outro para ovinos. Se você disser a espécie, como em "quantos ovinos havia em Bagé em 2020?", a consulta abre o painel direto. O número de cabeças corresponde a 31 de dezembro de cada ano. Por isso, a próxima versão também reconhece expressões como "no fim de 2023" em perguntas sobre rebanhos. A busca recusa pedidos sobre preços, produção, abate ou partes do rebanho, como vacas leiteiras.

"Escolas da rede municipal em Santos de 2023 a 2024" abre o mesmo painel que a opção do campo **Métrica**. O número é de estabelecimentos com matrícula, não de alunos. Se a pergunta não disser a rede, como em "escolas de Santos", a busca pede esclarecimento, porque nem toda escola da cidade é da prefeitura.

"Economia de Santos" oferece as duas medidas de PIB. "PIB de Santos nos últimos 5 anos" usa os cinco últimos anos da série de PIB, de 2019 a 2023. Os valores estão em reais, a preços correntes. A próxima versão corrige o tratamento de pedidos de PIB em moeda estrangeira, que a série não oferece. O PIB per capita divide a produção do município pela população e não informa a renda dos moradores.

Na consulta de PIB per capita, a tabela e o CSV mostram o valor municipal do IBGE e as referências calculadas pelo site para a UF e o Brasil. Na edição 2022–2023, o IBGE usou a estimativa anual até 2021 e a população do Censo 2022 nos dois anos seguintes. O site só mostra a razão entre PIB e população totais quando há cobertura completa e os arredondamentos da planilha levam ao mesmo valor em reais inteiros. Quando falta uma referência, a tabela explica o motivo. O gráfico e o PNG continuam mostrando os valores municipais.

O conjunto de população e a bateria de novembro avaliam a consulta com a população estimada. O conjunto de PIB acrescenta o PIB total e o PIB per capita. O da Pesquisa da Pecuária Municipal (PPM) inclui também os rebanhos, e o de escolas reúne as seis métricas. A avaliação de 02/01/2027 usou 344 perguntas inéditas, sendo 64 de população, 80 de PIB, 100 de rebanhos e 100 de escolas.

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

Das 344 perguntas inéditas, a busca respondeu corretamente a 153 das 172 que tinham resposta. Nas outras 172, recusou ou pediu esclarecimento corretamente em 168. Houve 22 recusas indevidas e uma resposta errada, no teste de escolas. Nas mesmas perguntas, a versão anterior, que não lia escolas, respondeu corretamente a 64. As taxas que ela teve em 29/12/2026 eram mais altas, com outras 244 perguntas: veja a [comparação](docs/avaliacao/README.md#oitava-avaliação-com-escolas).

**Limites conhecidos**
- A cobertura vem da ficha de cada série. Não há estimativa de população em 2022 e 2023. Na edição usada na avaliação, as séries de PIB vão de 2010 a 2023, as de rebanhos, de 2013 a 2025, e a de escolas, de 2019 a 2025.
- Pode recusar perguntas legítimas quando sobra uma palavra fora do dicionário. Para rebanhos e escolas, escreva o nome do município sem abreviar e acrescente a UF se houver dúvida.
- Um erro de digitação que forma o nome de outro município não dá para perceber: "Faro" é uma cidade do Pará, ainda que a pessoa quisesse Farol (PR). A tela mostra o município que entendeu.
- Uma pergunta, um período e até 10 municípios. Não soma, não faz ranking nem calcula diferença.

As perguntas, o gabarito, as metas e a regra de uso estão em [`docs/avaliacao/`](docs/avaliacao/README.md), e o resultado completo, em [`busca_portugues_f3.json`](docs/medicoes/resultados/busca_portugues_f3.json). O CI mede de novo a cada push e falha se o resultado mudar ou passar das metas.

## Como funciona

```mermaid
flowchart LR
    I[("IBGE<br/>DTB no geoftp e .ods no ftp")] -->|"contrato de dados"| C["Coleta<br/>hash e data"]
    R[("Release<br/>Censo 2022")] --> C
    K["Catálogo<br/>fonte, tema, ressalvas"] --> S
    C --> S["Site estático<br/>uma página por município"]
    S --> P[("GitHub Pages")]
    P -->|"gzip, Range, HEAD, leitor, links"| M["Manifesto no git"]
    A[("DATASUS, CAGED,<br/>Siconfi")] -->|"teste de alcance"| M
```

| Parte | Onde | O que faz |
|---|---|---|
| Catálogo | `catalogo/catalogo.yaml` | Temas, bases e métricas, com fonte, tipo de acesso e ressalvas. Validado antes de cada execução |
| Coleta e contrato | `pipeline/dtb.py`, `ibge_ftp.py`, `ibge.py`, `populacao_por_ano.py` | Acha a DTB mais recente no geoftp e as planilhas `.ods` oficiais de população (estimativas e Censo 2022) em `ftp.ibge.gov.br`. Recusa estrutura fora do contrato, ausência tratada como número, município fora da DTB, cobertura baixa e divergência na soma do Brasil. Compara o hash dos valores com a coleta anterior |
| Falha isolada por base | `pipeline/isoladas.py` | Uma base listada em `isoladas` no catálogo, como a população por ano, reprova sozinha: o resto do site é publicado, e ela fica com os arquivos que estão no ar, conferidos pelo SHA-256 do manifesto, ou sai do site se não houver versão anterior. A execução termina vermelha com o motivo. O PIB, a agropecuária, o CNES, as eleições, a educação, os óbitos e nascidos vivos e as finanças municipais seguem a mesma regra, porque o catálogo de cada um manda publicar; na educação e nos óbitos e nascidos vivos, só falha do INEP ou do DATASUS é isolada, e a de supressão, de dedução ou da versão no ar para tudo. Lista de municípios, estimativa e Censo param tudo, porque todas as páginas saem deles |
| Internações do SUS (em preparo) | `pipeline/sih*.py`, `supressao.py`, `deducao.py` | Coleta das 27 UFs no FTP do DATASUS com contrato por linha, tabelas por mês da alta, supressão por família, teste de dedução em cadeia e ataque conjunto com a versão no ar, por intervalos e por programação linear. O público é só o que a página mostra (`sih_superficie.py`); nada vai para Releases. Ainda não vai para o site: o catálogo marca `publicacao: {site: false}`. Precisa de `requirements-sih.txt` |
| Educação, coleta do INEP | `pipeline/inep.py`, `inep_cliente.py`, `xlsx.py`, `catalogo/inep.yaml` | Microdados do Censo Escolar de 2019 a 2025 e Ideb 2025 por município, por HTTPS, com o certificado intermediário da RNP versionado e a verificação até uma raiz do sistema. Tenta de novo depois do reset do primeiro contato, baixa só o arquivo que mudou na origem e para com erro claro se uma coluna, um ano ou um município sair do esperado. O Censo de 2025 vem em CSVs separados, e toda escola de matrícula, docente e turma precisa estar no cadastro, com o mesmo município e a mesma rede |
| Educação, tabelas | `pipeline/educacao.py`, `educacao_versoes.py`, `educacao_no_ar.py`, `catalogo/educacao.yaml` | Escolas, matrículas, docentes e turmas por município e rede, matrículas por etapa e Ideb. Matrículas e docentes de 1 a 4 ficam ocultos, com supressão complementar e teste de dedução pelos dois motores, que deram zero nos sete anos. Ano do Censo Escolar publicado fica congelado (`--no-ar`), ainda que o INEP o republique: com uma versão só de cada ano, nenhuma diferença de 1 a 4 sai por subtração, e o INEP pode mostrar outro número. O Ideb continua sendo atualizado. Ligada em 26/12/2026 em `catalogo/educacao.yaml`, e no ar desde o mesmo dia. Precisa de `requirements-sih.txt` |
| PIB dos Municípios | `pipeline/pib.py`, `site_pib.py`, `catalogo/pib.yaml` | PIB, PIB per capita e valor adicionado por setor, por município, de 2010 a 2023, da planilha oficial em `ftp.ibge.gov.br`. A unidade está no nome de cada coluna (R$ mil no PIB, R$ no per capita) e é conferida nos valores. Recusa coluna que mudou de nome, ausência tratada como número, município que falta sem estar declarado, parcelas que não somam o total e soma de UF diferente da publicada nas Contas Regionais. Ligado em 26/12/2026 em `catalogo/pib.yaml`, e no ar desde o mesmo dia |
| Agropecuária | `pipeline/agropecuaria.py`, `site_agropecuaria.py`, `catalogo/agropecuaria.yaml` | Área, quantidade e valor da produção de 16 lavouras (PAM) e o efetivo de 10 rebanhos (PPM), por município, de 2013 a 2025, da API de agregados do IBGE. Sai um arquivo por produto e um por rebanho, com a unidade no nome da coluna, porque toneladas de culturas diferentes não se somam. Os sinais do IBGE (`-`, `..`, `...` e o sigilo `X`) viram valor nulo com o sinal ao lado, nunca zero. Recusa produto, variável ou unidade diferente do pedido, município que falta sem estar declarado e soma de municípios diferente do total da UF ou do Brasil; com sigilo, a soma do que se vê não pode passar do total. No runner, a coleta levou 118 s, com pico de 374 MB. Ligada em 26/12/2026 em `catalogo/agropecuaria.yaml`, e no ar desde o mesmo dia |
| Leitos e estabelecimentos de saúde | `pipeline/cnes.py`, `site_cnes.py`, `catalogo/cnes.yaml` | Leitos existentes, do SUS e de UTI, e estabelecimentos ativos, por município, dos arquivos do CNES no OpenDataSUS. Leito é estoque: sai dezembro de cada ano fechado e a última competência do ano aberto, e meses nunca se somam. Leitos e leitos do SUS são iguais aos do TabNet nos 5.571 municípios. O cadastro tem nome e contato de quem atende como pessoa física: nada disso é gravado, nem vira recorte. Recusa coluna que mudou, código de município fora da DTB, mês que falta, unidade repetida, parte maior que o total e total do país que salta de um mês para o outro. No runner, a coleta levou 16 s, com pico de 260 MB. Ligado em 26/12/2026 em `catalogo/cnes.yaml`, e no ar desde o mesmo dia |
| Óbitos e nascidos vivos | `pipeline/sim_sinasc.py`, `sim_sinasc_versoes.py`, `sim_sinasc_no_ar.py`, `site_sim_sinasc.py`, `catalogo/sim_sinasc.yaml` | Total por município de residência e ano, de 2016 a 2025, do SIM e do SINASC. A origem tem um registro por pessoa: sem `--cache`, eles só existem na memória da coleta, e nenhum aparece nos arquivos, no log ou em mensagem de erro. Contagem de 1 a 4 fica oculta, com outras junto para que ela não saia por subtração, e dois motores de dedução atacam o arquivo pronto antes de ele ser gravado: de 0 a 10 municípios ocultos por ano, e nada dedutível. Cada ano fechado precisa ter o número exato de registros do TabNet. Foi assim que apareceu que os óbitos de 2024 do OpenDataSUS não são os definitivos; os desse ano vêm do FTP do DATASUS. As 111.333 contagens visíveis são iguais às do TabNet. O ano preliminar fica fora da tabela. Ano publicado fica congelado, ainda que o DATASUS o reveja: com uma versão só de cada ano, nenhuma diferença de 1 a 4 sai por subtração, e o TabNet pode mostrar outro número. No runner, a coleta com a supressão levou 268 s, com pico de 3,8 GB. Ligados em 26/12/2026 em `catalogo/sim_sinasc.yaml`, e no ar desde o mesmo dia |
| Emprego formal (em preparo) | `pipeline/caged.py`, `sete_zip.py`, `catalogo/caged.yaml` | Admissões, desligamentos e saldo por município, por ano e por mês, de 2021 a 2024, do Novo CAGED: declarações no prazo, mais as de fora do prazo, menos as excluídas. Usar só as do prazo erraria até o sinal: em 2020, daria 171 mil empregos a mais, e o país perdeu 189 mil. Os 370.019 valores visíveis de 2023 e de 2024 são iguais aos da planilha do ministério. Contagem de 1 a 4 fica oculta, com máscara própria para admissões e desligamentos, e o saldo só aparece com os dois: sempre à vista, ele entregaria de 8.689 a 10.397 contagens por ano, por subtração. Dois motores de dedução atacam os arquivos prontos, com zero. A origem tem um registro por pessoa contratada ou desligada, que só existe na memória da coleta. No runner, a coleta levou 29 min, com pico de 937 MB: o job de construção do `Publicar` tem 60 min, e as seis bases ligadas somam cerca de 20 num dia comum e 51 no pior caso. Ainda não vai para o site: `catalogo/caged.yaml` marca `publicacao: {site: false}` |
| Finanças municipais | `pipeline/siconfi.py`, `site_siconfi.py`, `catalogo/siconfi.yaml` | Receita por origem, despesa por natureza e despesa por função, por município, em 2024 e 2025, das contas anuais que cada prefeitura declara ao Tesouro Nacional (Siconfi). A origem mistura totais, subtotais e detalhes na mesma lista, e somar tudo daria 7,2 vezes a receita. Só entram contas que não se sobrepõem, e as outras conferem as somas no centavo, em cada município: todas fecharam. Contra a planilha da CAPAG, do próprio Tesouro, 42.117 de 42.168 valores são iguais, e os diferentes são de declarações retificadas depois dela. Têm dados 99,7% dos municípios em 2024 e 99,1% em 2025; os outros ficam nulos, com o motivo, e nunca zero. A API pede uma consulta por segundo, e cada ano leva 93 minutos: no runner, a coleta dos dois anos levou 3 h 7 min, e por isso não cabe no `Publicar` semanal. Ela roda uma vez por mês, em `coletar-siconfi.yml`, e deixa os oito arquivos na Release `siconfi-atual`, trocada de uma vez só; o `Publicar` apenas os baixa e confere. A base derivada sai sob ODbL, em pasta própria. Na página, o valor sai como a prefeitura declarou, com aviso onde as deduções zeram a receita: as 607.812 células com número foram relidas do HTML e são iguais às dos arquivos. A primeira Release saiu em 27/12/2026, na execução [52032633011](https://github.com/MatheusCavalcanteF/explorador-de-dados-publicos/actions/runs/52032633011). Ligadas no mesmo dia em `catalogo/siconfi.yaml`, entram no site no próximo `Publicar` |
| Saneamento (em preparo) | `pipeline/sinisa.py`, `catalogo/sinisa.yaml` | 26 indicadores de água, esgoto, lixo, drenagem e gestão municipal, por município, em 2024 e 2025, das planilhas do SINISA, do Ministério das Cidades. A planilha traz o código até de quem não respondeu: em 2025, 855 municípios em gestão. Por isso cada módulo tem a situação do município ao lado (respondeu, não respondeu, fora da planilha ou ainda não existia), e quem não respondeu fica nulo, nunca zero. A coleta só passa se o número de municípios que responderam e a população deles forem os do relatório oficial da mesma edição; em um dos dez casos os dois diferem, e a diferença está declarada no catálogo. Os 66.933 percentuais de atendimento refeitos a partir de outras planilhas são iguais aos publicados. Nome de prestador, CNPJ e texto livre não são lidos. No runner, a coleta levou 146 s, com pico de 221 MB, e o arquivo tem 0,74 MB. Ainda não vai para o site: `catalogo/sinisa.yaml` marca `publicacao: {site: false}`, e o pipeline não aceita outro valor |
| Eleições | `pipeline/tse.py`, `site_tse.py`, `catalogo/tse.yaml` | Aptos, comparecimento, abstenção, votos válidos, brancos, nulos e anulados, e votos válidos por partido, por município, turno e cargo, nas eleições de 2022, 2024 e 2026, do TSE. O código de município do TSE não é o do IBGE: a coleta usa a tabela oficial entre os dois e a confere com a lista do IBGE por UF e nome, nos 5.571 municípios, com 12 diferenças de grafia ou de nome declaradas uma a uma. Turnos, cargos e eleições suplementares nunca se somam. Em 2026, cada eleitor deu dois votos para senador, e o contrato conhece isso. Somados por município, os arquivos por seção eleitoral dão os mesmos aptos, comparecimento, abstenção, brancos e total de votos. Em 29 municípios de 2024, o arquivo do TSE por partido vem sem os votos nominais: neles, o voto por partido não sai. O arquivo por candidato não é baixado. No runner, a coleta levou 51 s, com pico de 486 MB, e os quatro arquivos somam 6,7 MB. Na página de município, presidente e prefeito ficam à vista, com uma coluna por turno, e os outros cargos e os partidos mais votados, recolhidos. As 851.728 células das 5.571 páginas são iguais às dos arquivos. Ligadas em 26/12/2026 em `catalogo/tse.yaml`, e no ar desde o mesmo dia |
| Segurança pública (em preparo) | `pipeline/sinesp.py`, `sinesp_versoes.py`, `pasta_presa.py`, `catalogo/sinesp.yaml` | Vítimas de homicídio doloso, de tentativa de homicídio e de morte no trânsito por município, somadas de 2021 a 2025, e mandados de prisão cumpridos por ano, do SINESP, do Ministério da Justiça. A planilha não traz código do IBGE: a coleta acha 5.564 municípios pela UF e pelo nome, seis por exceções escritas uma a uma, e para se um nome não for reconhecido. Num ano só, de 59% a 97% dos municípios com alguma vítima teriam o número oculto, conforme o evento; por isso os anos saem somados, e feminicídio, latrocínio, suicídio e outros três ficam de fora. Contagem de 1 a 4 sai nula, com outras que a protegem, e os dois motores de dedução dão zero contra os arquivos prontos. Em 2024, nenhuma UF difere do Mapa da Segurança Pública em 5 ou mais homicídios, e os mandados são iguais em todas. As mortes em rodovia federal de 2024 e 2025 são as do anuário da PRF. No runner, a coleta levou 467 s, com pico de 676 MB. Com a versão anterior em `--no-ar`, a coleta também recusa o que entregaria, por subtração, uma mudança de 1 a 4 entre as duas; isso só foi testado com contagens inventadas. Falta também resolver a licença, que a planilha não declara |
| Meio ambiente (em preparo) | `pipeline/inpe.py`, `pipeline/site_inpe.py`, `catalogo/inpe.yaml` | Desmatamento por município e bioma, em km², do PRODES, e focos de queimada por município e mês, de 2003 a 2025, do Programa Queimadas, os dois do INPE. A soma dos municípios é a da UF, e 14 dos 16 totais de bioma que o INPE divulgou em nota são iguais; os outros dois, do Pampa, diferem em até 1,05 km², e a diferença está declarada. Os focos são só os do satélite de referência: o total de todos os satélites foi de 2,8 para 29,3 vezes o dele, de 2003 a 2024, porque os satélites mudaram. Cada UF e mês é igual à página de estatísticas do INPE. O arquivo de focos não traz código do IBGE: 11 nomes são exceções escritas uma a uma, e a coleta para se um nome não for reconhecido. Os alertas do DETER ficam fora, porque o PRODES mede depois a mesma área. São 2,6 MB em dois arquivos, sob CC BY-SA 4.0. No runner, as oito rotas do INPE responderam, e a coleta levou 68 s, com pico de 496 MB. As páginas de município e a publicação isolada estão prontas, e os 1.803.009 números delas são os dos arquivos. Ainda não vai para o site: `catalogo/inpe.yaml` marca `publicacao: {site: false}` |
| Site | `pipeline/site.py`, `web/` | HTML gerado em Python: as páginas de município funcionam sem JavaScript (com `web/busca.js` para a busca) e `/consulta/` lê o Parquet direto no navegador via `web/leitor.js` e `web/consulta.js`. Imprimir a página de município, ou salvar em PDF, dá um relatório em A4 com as fontes no fim. O build falha se uma página passar de 100 KB ou um arquivo de 25 MiB; com as seis bases ligadas, no ensaio local de 26/12/2026, a mediana é de 71,4 KB, e a maior tem 78,1 KB; com as finanças municipais junto, 83,1 KB e 90,6 KB. Desde 27/12/2026, as páginas de município saem sem os fechamentos de tabela que o HTML dispensa, uns 10 KB a menos na maior: com as sete bases, 73,7 KB e 80,0 KB; com o meio ambiente, ainda desligado, 82,6 KB e 89,4 KB |
| Busca em português | `web/pergunta.js`, `ferramentas/avaliar_perguntas.mjs`, `docs/avaliacao/` | Lê a pergunta, acha município, período e gráfico, e devolve uma especificação validada, as opções de uma pergunta ambígua ou o motivo de não haver resposta. O avaliador mede treino e teste no CI |
| Buscadores | `pipeline/buscadores.py` | Sitemap, link canônico, Open Graph e JSON-LD do schema.org (`Dataset`) em cada página, com fonte oficial, licença da base, período e município. O pipeline valida cada bloco e não publica um inválido |
| Endereços | `projeto.yaml` | Única configuração com o endereço do site e do repositório, e o código de verificação do Google Search Console, quando houver |
| Conferências | `pipeline/alcance.py`, `hospedagem.py`, `links.py`, `ferramentas/leitor/` | Rodam no CI depois da publicação. Falha de alcance ou de hospedagem deixa a execução vermelha; link quebrado só fica marcado |
| Workflows | `.github/workflows/` | `ci.yml` roda os testes a cada push; `publicar.yml` coleta, publica e confere toda semana; `coletar-siconfi.yml` coleta as finanças municipais todo dia 5 e troca a Release `siconfi-atual`; `alcance.yml`, manual, testa cada fonte passo a passo (DNS, conexão, TLS ou FTP, resposta), inclusive as do roteiro depois da v1, numa tabela à parte; `inep.yml` faz um único pedido por dia ao INEP, de 08 a 14/11/2026, e depois se desliga; `sih.yml`, manual, roda o SIH no runner só para medir tempo, disco e tamanho, sem publicar nada; `inep-medicao.yml`, manual, faz o mesmo com a coleta do INEP, mede também o cache e, com uma opção, a construção das tabelas da educação; `pib-medicao.yml`, `agropecuaria-medicao.yml` e `cnes-medicao.yml`, manuais, medem a coleta do PIB, a da agropecuária e a do CNES; `sim-sinasc-medicao.yml`, também manual, a dos óbitos e nascidos vivos, com a supressão e os dois motores; e `caged-medicao.yml`, `siconfi-medicao.yml`, `sinisa-medicao.yml`, `inpe-medicao.yml`, `tse-medicao.yml` e `sinesp-medicao.yml`, manuais, a do emprego formal, a das finanças municipais, a do saneamento, a do meio ambiente, a das eleições e a da segurança pública |

**Fontes que o runner não alcança.** Em 07/11/2026, a API de serviços do IBGE (`servicodados.ibge.gov.br`) e o INEP recusaram conexão do runner do GitHub. Em 23/12/2026, a API da SIDRA (`apisidra.ibge.gov.br`) também passou a responder HTTP 403 (desafio Cloudflare) do runner. A população não depende mais de nenhuma dessas duas APIs: a lista de municípios vem da DTB no `geoftp`, e as estimativas de população e o Censo 2022 vêm das planilhas `.ods` oficiais em `ftp.ibge.gov.br`. A agropecuária depende da primeira, porque as planilhas dela no `ftp.ibge.gov.br` param em 2016 (lavouras) e em 2012 (rebanhos). Essa API recusou o runner com HTTP 403 em 23/12/2026 e, em 24/12/2026, respondeu com a coleta inteira; quando recusa, a coleta reprova e diz isso, e a agropecuária fica com a versão que está no site, se houver uma. No INEP, medido em 20/11/2026, a recusa era o primeiro contato: depois de um tempo sem pedidos, um equipamento na frente do servidor responde à primeira conexão com reset, e a seguinte passa. O servidor também não manda o certificado intermediário, que o Linux não completa sozinho. A coleta do INEP tenta de novo 2 s depois e completa a cadeia com o intermediário versionado: em execuções no runner, os 9 arquivos chegaram com o mesmo SHA-256 da coleta feita numa máquina local. O `alcance.yml` só pede ao INEP quando isso é marcado no disparo.

**Revisões do IBGE.** Se a estimativa de população mudar sem mudar o período, a coleta compara com o Parquet que está no ar. O município revisado ganha a ressalva "revisado pelo IBGE", com a data da coleta que detectou, e o [manifesto](manifesto/ibge.json) guarda o valor antes e depois. A publicação não para; variação acima de 5% gera aviso na execução. Um município que a planilha do IBGE traga e a DTB não tenha para a coleta, com erro que diz o código e o que conferir.

**Nome do repositório.** Até 08/11/2026, o repositório se chamava `explorador-dados-publicos`. O GitHub redireciona os links do repositório, mas não os do site: o endereço antigo do site responde 404. Medições e manifestos anteriores guardam o endereço da época.

## Rodar localmente

```sh
python -m venv .venv
.venv/bin/pip install -r requirements.txt     # no Windows: .venv\Scripts\pip
.venv/bin/python -m pytest                    # testes, sem rede
.venv/bin/python -m pipeline coletar --saida build/coleta
.venv/bin/python -m pipeline construir --coleta build/coleta --saida build/site
```

Em `construir` e `manter`, use uma pasta nova, vazia ou gerada pelo mesmo comando. A nova saída só substitui a anterior depois das conferências. Um arquivo oculto ao lado da pasta (por exemplo, `build/.site.gerado`) registra o inventário local e fica fora do site. Se a pasta for antiga, tiver mudado ou tiver perdido esse arquivo, escolha outro destino para preservar o conteúdo.

As internações do SUS ainda não são publicadas (`publicacao: {site: false}` no catálogo). Para ver as páginas com elas na própria máquina, sem mudar o catálogo, com as 27 UFs (cerca de 6 GB de download):

```sh
.venv/bin/pip install -r requirements-sih.txt
.venv/bin/python -m pipeline sih --coleta build/coleta --trabalho build/sih --saida build/sih-medicao
.venv/bin/python -m pipeline construir --coleta build/coleta --saida build/site-sih --sih-local build/sih/particoes
```

A opção `--sih-local` para com erro no CI.

Para gerar localmente as tabelas da educação (Censo Escolar 2019–2025 e Ideb 2019–2025; cerca de 766 MB de download na primeira coleta, 537 MB deles do Censo de 2025):

```sh
.venv/bin/python -m pipeline.inep consultar --saida build/inep
.venv/bin/python -m pipeline.inep coletar --remoto build/inep/remoto.json --cache build/inep-cache --municipios build/coleta/ibge.json --saida build/inep
.venv/bin/python -m pipeline.educacao construir --cache build/inep-cache --municipios build/coleta/ibge.json --saida build/educacao --exigir-programacao-linear
```

Para gerar localmente o arquivo do PIB dos Municípios (2010–2023; 21 MB de download) e um site com ele nas páginas de município:

```sh
.venv/bin/python -m pipeline.pib coletar --municipios build/coleta/ibge.json --saida build/pib --cache build/pib-cache
.venv/bin/python -m pipeline construir --coleta build/coleta --saida build/site-pib --pib-local build/pib
```

A opção `--pib-local` também para com erro no CI.

Para gerar localmente os arquivos da agropecuária (lavouras e rebanhos, 2013–2025) e um site com ela nas páginas de município:

```sh
.venv/bin/python -m pipeline.agropecuaria coletar --municipios build/coleta/ibge.json --saida build/agropecuaria --cache build/agropecuaria-cache
.venv/bin/python -m pipeline construir --coleta build/coleta --saida build/site-agropecuaria --agropecuaria-local build/agropecuaria
```

A opção `--agropecuaria-local` também para com erro no CI. `--educacao-local`, `--pib-local` e `--agropecuaria-local` podem ser usadas juntas.

Para gerar localmente os arquivos do CNES (leitos e estabelecimentos por município; 70 MB de download) e um site com eles nas páginas de município:

```sh
.venv/bin/python -m pipeline.cnes coletar --municipios build/coleta/ibge.json --saida build/cnes --cache build/cnes-cache
.venv/bin/python -m pipeline construir --coleta build/coleta --saida build/site-cnes --cnes-local build/cnes
```

A opção `--cnes-local` também para com erro no CI, e pode ser usada junto com as outras três. O cache guarda o cadastro como veio, com nome e contato de profissionais. Ele fica em `build/`, que o git ignora.

Para gerar localmente os arquivos de óbitos e nascidos vivos por município de residência (2,2 GB de download e até 3,8 GB de memória) e um site com eles nas páginas de município:

```sh
.venv/bin/pip install -r requirements-sih.txt
.venv/bin/python -m pipeline.sim_sinasc coletar --municipios build/coleta/ibge.json --saida build/sim_sinasc
.venv/bin/python -m pipeline construir --coleta build/coleta --saida build/site-sim-sinasc --sim-sinasc-local build/sim_sinasc
```

A supressão e os motores de dedução precisam de `requirements-sih.txt`; sem ele, o comando para antes de baixar qualquer coisa. Com `--cache PASTA`, os arquivos da origem ficam no disco, com um registro por pessoa: use uma pasta dentro de `build/` e apague no fim. Com `--no-ar PASTA`, uma saída anterior deste comando, os anos fechados dela são copiados como estão, e só os outros são baixados. A opção `--sim-sinasc-local` para com erro no CI, e pode ser usada junto com as outras quatro.

Para gerar localmente os arquivos do emprego formal por município (fora do site; 3,5 GB de download, uns 20 minutos e 1,2 GB de memória):

```sh
.venv/bin/pip install -r requirements-sih.txt
.venv/bin/python -m pipeline.caged coletar --municipios build/coleta/ibge.json --saida build/caged
```

Com `--cache PASTA`, os `.7z` da origem ficam no disco, com um registro por pessoa: use uma pasta dentro de `build/` e apague no fim. A opção é recusada em CI.

Para gerar localmente os arquivos das finanças municipais (cerca de 3 horas para os dois anos, porque a API pede uma consulta por segundo) e um site com eles nas páginas de município:

```sh
.venv/bin/python -m pipeline.siconfi coletar --municipios build/coleta/ibge.json --saida build/siconfi --cache build/siconfi-cache
.venv/bin/python -m pipeline construir --coleta build/coleta --saida build/site-siconfi --siconfi-local build/siconfi
```

Com `--cache`, uma coleta interrompida continua de onde parou. Apague a pasta para receber as retificações mais novas. A opção `--siconfi-local` para com erro no CI, e pode ser usada junto com as outras cinco. Os arquivos não vão para o site montado.

Para não esperar as 3 horas, `python -m pipeline.siconfi baixar --saida build/siconfi` traz os mesmos arquivos da Release `siconfi-atual`, conferidos. A pasta não pode existir: o comando não escreve por cima de uma coleta.

Para gerar localmente o arquivo do saneamento (fora do site; 128 MB de download, que não ficam no disco):

```sh
.venv/bin/python -m pipeline.sinisa coletar --municipios build/coleta/ibge.json --saida build/sinisa
```

Para gerar localmente os arquivos das eleições (66 MB de download, que não ficam no disco) e um site com elas nas páginas de município:

```sh
.venv/bin/python -m pipeline.tse coletar --municipios build/coleta/ibge.json --saida build/tse
.venv/bin/python -m pipeline construir --coleta build/coleta --saida build/site-tse --tse-local build/tse
```

A opção `--tse-local` para com erro no CI, e pode ser usada junto com as outras seis.

Para gerar localmente os arquivos da segurança pública (fora do site; 124 MB de download, que não ficam no disco; precisa de `requirements-sih.txt`):

```sh
.venv/bin/python -m pipeline.sinesp coletar --municipios build/coleta/ibge.json --saida build/sinesp
```

Com uma saída anterior guardada, `--no-ar PASTA` compara as duas versões antes de gravar a nova, em outra pasta.

Para gerar localmente os arquivos do meio ambiente (fora do site; cerca de 150 MB de download, que não ficam no disco):

```sh
.venv/bin/python -m pipeline.inpe coletar --municipios build/coleta/ibge.json --saida build/inpe
.venv/bin/python -m pipeline construir --coleta build/coleta --saida build/site-inpe --inpe-local build/inpe
```

A opção `--inpe-local` para com erro no CI, e pode ser usada junto com as outras sete. Os arquivos não vão para o site montado, nem o aviso da licença: a página traz a atribuição e o link para a licença, sem o link para o aviso.

Os testes bloqueiam o acesso à rede e usam dados sintéticos no formato da DTB, das planilhas do IBGE e dos arquivos do INEP. Para publicar em outro endereço, como um fork, basta mudar `projeto.yaml`.

## Dados e licenças

A população, o PIB e a agropecuária são do IBGE, que não declara licença nos arquivos e pede a citação da fonte. Os leitos, os estabelecimentos, os óbitos e os nascidos vivos são do Ministério da Saúde, sob Creative Commons Atribuição. A educação é do INEP: os arquivos não declaram licença, e o site dele é CC BY-ND 3.0. O site cita a fonte em cada número. O código está sob licença [MIT](LICENSE). A fonte tipográfica Overpass está sob a [SIL Open Font License](web/fontes/OFL.txt).

Os arquivos derivados do Siconfi, na Release `siconfi-atual` e em `dados/siconfi/`, no site, saem sob a [ODbL](https://opendatacommons.org/licenses/odbl/1-0/), como a origem exige: quem adaptar a base e distribuir usa a mesma licença.

Os resultados das eleições são do Tribunal Superior Eleitoral, sob [Creative Commons Atribuição](http://www.opendefinition.org/licenses/cc-by). Os arquivos levam a atribuição e dizem o que mudou: zonas somadas por município e código do IBGE no lugar do código do TSE.

Os arquivos derivados do PRODES e do Programa Queimadas, do INPE, quando forem publicados, saem sob a [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/), como a origem exige: quem adaptar e distribuir cita o INPE, diz o que mudou e usa a mesma licença.

O site publica só dados agregados. Nas etapas com dados de saúde e emprego, contagens abaixo de 5 ficam ocultas, com supressão complementar, como descrito no plano.
