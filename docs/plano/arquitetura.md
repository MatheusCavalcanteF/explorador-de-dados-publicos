[Índice do plano](../plano.md)

## Arquitetura

```mermaid
flowchart LR
    F[("Fontes oficiais<br/>FTP, HTTPS, APIs")] -->|"janela aberta"| P["Pipeline em Python<br/>GitHub Actions"]
    P -->|"contrato de dados<br/>comparação de versões"| A["Agregados<br/>supressão por família<br/>teste de dedução"]
    C["Catálogo<br/>métricas, cruzamentos, regras"] --> A
    R[("Release<br/>Censo 2022")] --> A
    V[("Versão no ar do SIH<br/>a superfície publicada")] -->|"herança e ataque conjunto"| A
    A --> J["JSON por município"]
    A --> Q["Parquet por tema, UF e ano<br/>(do SIH, só a superfície)"]
    A --> X["Manifesto no git<br/>versões das fontes"]
    J --> S[("GitHub Pages")]
    Q --> S
    C --> S
    S --> M["Página do município"]
    S -->|"leitor em JavaScript"| D["Construtor de dashboards"]
    S --> B["Busca em português"]
    B -->|"especificação validada"| D
```

**Pipeline.** Idempotente, com a mesma disciplina do projeto de origem: `.part` até conferir o tamanho, versão da fonte nos metadados, contrato que recusa dado errado. A supressão só é determinística com linhas em ordem fixa, porque os empates são resolvidos pela posição: medido em duas rodadas, as máscaras das 27 tabelas saíram idênticas. O site só é trocado se tudo passar; se algo falhar, a versão anterior continua no ar. Nada sem supressão sai do runner.

**Três caminhos de leitura:**
1. **Página de município:** HTML estático + um JSON. Estimativa para a v1: mediana de 20,6 KB (4,2 KB com gzip).
2. **Construtor:** Parquet por tema, UF e ano, lido por um leitor em JavaScript. Baixa o arquivo inteiro, o que funciona em qualquer host.
3. **Busca:** dicionário de sinônimos e correspondência aproximada, tudo no navegador. Só gera uma especificação, validada no catálogo. A consulta sai de um modelo fixo, e nenhuma consulta livre é gerada. Feita em 24/12/2026; ver [Busca em português](#busca-em-português).

**Especificação.** Pergunta, gráfico e dashboard usam o mesmo objeto, que também vai para a URL:

```json
{
  "v": 1,
  "paineis": [{
    "tema": "saude",
    "metrica": "internacoes",
    "territorio": { "papel": "residencia", "municipios": ["3548500"] },
    "filtros": { "capitulo_cid": ["10"] },
    "detalhar": [],
    "periodo": { "de": "2025-T1", "ate": "2025-T4" },
    "grafico": "linha"
  }]
}
```

Implementada em 12/11/2026 e ligada à primeira página em 18/11/2026: está em [`web/especificacao.js`](../../web/especificacao.js), usada pela [página de consulta](#página-de-consulta). Até ali ficou em `consulta/`, fora de `web/`, porque o build publica tudo o que está lá (decidido em 12/11/2026).

- **Versão desde a primeira.** `v` vem antes de tudo. Uma pergunta ou um gráfico é um estado de um painel; um dashboard, de até 12.
- **O município tem papel.** `territorio.papel` é `residencia` ou `hospital`, com até 10 municípios por painel. Sem o papel, a resposta da validação é a pergunta, com as duas opções já validadas; não há padrão. A exceção é a métrica que não distingue os dois, como a população: nela o painel vai sem papel, e um painel com papel é recusado, com o mesmo pedido sem ele como sugestão.
- **Filtrar e detalhar.** `filtros` escolhe valores de uma dimensão; `detalhar` mostra todos. As duas listas, mais o município e o tempo, formam o grão. O formato do período determina o tempo. Aceita ano (`2025`), trimestre (`2025-T1`), mês (`2025-03`) ou a posição do [CNES](#cnes-na-consulta) em um dia (`2026-12-26`).
- **Sem texto livre** (decidido em 12/11/2026). Todo campo é identificador do catálogo, código do IBGE ou período, e campo desconhecido invalida o estado. Os títulos saem da própria especificação: um link não consegue exibir uma frase de quem o montou.
- **Gráfico:** `linha`, `barras`, `tabela` ou `numero`, o valor único em destaque. O `numero` só vale quando o painel resolve para uma célula: um município, um período, nada detalhado e um valor em cada filtro. Fora disso é recusado, com a mesma consulta em tabela como sugestão.
- **Mapa fica para depois da v1** (decidido em 12/11/2026): a superfície não tem margens de UF nem do Brasil, e um mapa pede o país ou o estado inteiro de uma vez.

A validação liga cada painel a **um cruzamento pré-calculado, no grão exato**. O navegador nunca soma células de uma tabela suprimida para chegar a outro grão: somar por cima de células ocultas daria um total errado e silencioso. Internações só por sexo, por exemplo, é recusada, embora a tabela de faixa de idade e sexo exista. Vale o que está publicado: a base precisa ir para o site (`publicacao.site`), e, quando ela declara uma superfície, o cruzamento e a medida precisam estar nela. Se o cruzamento pedido não existe, a resposta é uma recusa com o motivo e até três sugestões, cada uma conferida pela mesma validação antes de sair. O que a validação aceita são os parâmetros de uma consulta de modelo (cruzamento, municípios, filtros, período), nunca um número.

**A consulta oferece seis métricas por município e ano. São a população estimada, o PIB a preços correntes, o PIB per capita, os [efetivos bovino e ovino](#efetivos-bovino-e-ovino-na-consulta) e as [escolas da rede municipal](#escolas-municipais-na-consulta), que entram na próxima publicação.** A sétima métrica é o [total de estabelecimentos de saúde ativos](#cnes-na-consulta) no dia da cópia do cadastro. As duas do PIB entram pela página de consulta, só enquanto ele está no site (ver [PIB na consulta](#pib-na-consulta)). Com o catálogo de 15/11/2026, a única que validava era a população; o SIH segue com `publicacao.site: false`, e tudo dele é recusado, com a população como sugestão. A população já vem agregada do IBGE e fica numa lista à parte do catálogo, `cruzamentos_da_origem`, que a supressão e o teste de dedução não percorrem. O cruzamento declara os anos que tem e onde a série quebra, e a validação usa os dois: período antes de 2013, ou só com 2022 e 2023, é recusado, com o período mais próximo que tem dado como sugestão. Uma consulta aceita devolve, além dos parâmetros, as **ressalvas** do pedido, sem número: cada quebra de série que o período atravessa (2018 e 2024, a segunda pela troca do Censo 2010 pelo de 2022), os anos sem estimativa dentro dele e a nota de um município num ano. A tela mostra essas ressalvas junto do gráfico, não só em "Fonte e método". O último ano não fica no catálogo, porque é o que a SIDRA tiver: vem da coleta, pela ficha `.json` da série, que `comCobertura` junta ao catálogo antes de validar. Um período que começa depois do último ano coletado é recusado, com esse ano como sugestão; um que só termina depois dele vale, com a ressalva dos anos sem dado. Sem a ficha, ou com uma ficha que contradiz o catálogo, a consulta é recusada: a validação não supõe até onde a série vai. Com o SIH ligado numa cópia do catálogo, passam as cinco tabelas da superfície, só nas medidas que ela mostra. O próprio exemplo acima seria recusado, porque capítulo por trimestre não está na superfície, com a sugestão do mesmo capítulo por ano.

**Na URL.** O estado vai depois do `#`, que não chega ao servidor, num texto legível e sempre igual para o mesmo estado:

```
v=1&p=m:internacoes;k:saude;t:r,3548500;f:capitulo_cid=10;p:2025-T1,2025-T4;g:linha
```

O limite é de 1.800 caracteres para o estado, que com 200 de endereço dá um link de até 2.000. Medido em 12/11/2026, com 12 painéis: 579 caracteres com 1 município em cada; 1.239 com 5 municípios e 3 capítulos; 1.443 com 10 municípios; e 2.559 no pior painel que o formato aceita (10 municípios, sexo e as 13 faixas de idade), do qual cabem 8. Acima do limite não sai link nenhum, nem truncado: a serialização devolve o tamanho e o limite, para a tela bloquear o painel novo (decidido em 12/11/2026). Link maior que o limite também não é lido.

Link que não abre vira mensagem, não gráfico vazio. Versão antiga sem conversão, versão mais nova que a do site aberto e texto ilegível têm cada um a sua. Painel cujo cruzamento saiu do catálogo ou da superfície volta como recusa, com as sugestões, e os outros painéis do mesmo link continuam.

### Página de consulta

A primeira tela do construtor, feita em 18/11/2026, em `consulta/` (endereço decidido em 18/11/2026). **Ligada em 23/12/2026** com `construtor: true` em `projeto.yaml` (até então ficava `false`, com `construir --construtor` só para build local). Enquanto a chave ficou desligada, um teste comparava o build sem consulta com o gabarito SHA-256 da versão anterior (`746c0f4`), garantindo que o site saía igual byte a byte; o gabarito saiu no commit que ligou a chave (como decidido em 20/11/2026), e os testes continuam conferindo que `construtor=False` omite a consulta e que `construtor=True` acrescenta só `consulta/` (com JSON-LD do tipo `Dataset` e entrada no `sitemap.xml`), os scripts e o link de série.

- **O caminho.** O estado vem do endereço. A página leva o catálogo embutido, só com as bases que vão para o site (decidido em 18/11/2026): sem o SIH, um link que pede internações recebe "a métrica não existe no catálogo", com a população como sugestão. A ficha `populacao_por_ano.json` é pedida sem cópia velha e dá a cobertura à validação; sem ela, a tela recusa com a mensagem da validação. O Parquet vem com a data da coleta da ficha no endereço, precisa ter o SHA-256 que a ficha traz (sem `crypto.subtle`, num servidor local por http, confere o tamanho e a contagem; com uma ficha anterior a esse campo, só a contagem) e é lido por [`web/leitor.js`](../../web/leitor.js), o hyparquet 1.32.0 que o CI usa para conferir o site, empacotado por [`ferramentas/empacotar`](../../ferramentas/empacotar/empacotar.mjs). Um teste trava as duas versões juntas (decidido em 20/11/2026): o PR do Dependabot que leva só `ferramentas/leitor` a 1.33.0 reprova até as duas pastas subirem e o `web/leitor.js` ser gerado de novo. A consulta de modelo escolhe as linhas dos municípios e anos pedidos, sem somar nem calcular.
- **Vários painéis, em 24/12/2026.** No fim da página, "Comparar em outro painel" acrescenta um painel. Ele começa com a métrica, o período e o gráfico do último que deu resultado e com o município escolhido na busca; com o campo em branco, repete a consulta. Se nenhum painel deu resultado, entra a série inteira do município escolhido. Com dois ou mais, cada um tem o botão de tirar, e um só nunca se tira.
  - **Limites:** 12 painéis e 1.800 caracteres, os da especificação. A mudança que não cabe não acontece, seja acrescentar ou editar: o endereço fica como estava, os campos voltam ao que ele diz, e o motivo aparece junto de onde a pessoa mexeu. Com a população, os 12 painéis cabem sempre, mesmo com 10 municípios em cada um.
  - **Histórico:** acrescentar e tirar ganham uma entrada, e o Voltar desfaz; mudar um campo troca a entrada atual. No Voltar, no Avançar ou numa sugestão, o foco vai ao painel que mudou.
  - **Independência:** editar um painel não refaz os outros, que ficam com a "Fonte e método" aberta e a rolagem da tabela como estavam.
  - **Testes:** a tela roda no CI com um DOM mínimo ([`tests/dom.cjs`](../../tests/dom.cjs)), sem navegador. Foi conferida no Chrome, em 1.280 e 390 px, claro e escuro, só com o teclado também. No Safari do iOS e em aparelho físico, não.
- **O que a tela mostra.** A placa traz o que foi entendido, em campos que corrigem a consulta: municípios (busca por nome, até 10), período e gráfico. Abaixo: número, linha, colunas ou barras, sempre com a tabela equivalente; as ressalvas da validação junto do gráfico (as quebras de 2018 e 2024, com os documentos do IBGE, os anos sem estimativa e a nota de município), mais a ausência de estimativa de um município num ano, que nunca vira zero; CSV, PNG e cópia do link; e "Fonte e método", com o link exato da SIDRA de cada município. A linha não atravessa quebra nem ano sem dado. Com mais de um município e vários anos, é um gráfico por município. Nenhuma linha exagera variação pequena (decidido em 20/11/2026): o eixo cobre pelo menos 20% do maior valor do município no período, e a variação percentual de cada trecho contínuo da linha aparece sobre o gráfico, nunca medida através de uma quebra ou de um ano sem estimativa. Os 20% saem da série de 2013 a 2026: dentro de um trecho, a variação de um ano para o seguinte tem mediana de 0,51% e p99 de 3,31% (188 de 50.131 passagens passam de 5%), e a série inteira de um município varia 9,9% do maior valor na mediana e 22,7% no p90. Assim, a variação anual típica ocupa cerca de 2,5% da altura, uma de 5%, o limite de quebra não declarada do catálogo, ocupa um quarto, e em 9 de cada 10 municípios a série cabe na faixa, com a mesma variação percentual na mesma altura em todos os gráficos. Nas quebras, a mudança de 2017 para 2018 tem mediana de 1,43%, e a de 2021 para 2024, de 6,15% (p90 de 19,4%). As colunas partem do zero.
- **Leitura dos gráficos.** Toque ou passe o ponteiro sobre o ano, mesmo numa lacuna, ou sobre a linha do município nas barras. A marca e a dica mostram a mesma posição. Pelo teclado, Tab leva ao gráfico, as setas percorrem os valores e Home e End vão ao primeiro e ao último. O leitor de tela anuncia o valor ou o motivo da ausência. A dica fecha com Esc, ao tocar fora, rolar, redimensionar a janela ou trocar o gráfico. Arrastar e ampliar com dois dedos continuam a cargo do navegador.
- **Recusas.** Período fora da série, só com anos sem estimativa, número com mais de uma célula, papel de residência ou hospital, métrica fora do site, código fora da lista do IBGE, ficha ausente, ficha e Parquet de coletas diferentes (o que o cache pode juntar logo depois de uma publicação), Parquet com município e ano repetidos ou valor que não é número, e link ilegível, antigo, mais novo ou grande demais: cada um vira mensagem com sugestões que validam, nunca um gráfico vazio. Um link ilegível que ainda tenha códigos de município sugere a série deles.
- **Exportação por painel.** O CSV e o PNG usam a seleção do painel no momento do clique. O endereço no rodapé da imagem reabre a métrica, os municípios, o período e o gráfico, sem parâmetros da página. Se os anos vierem de várias coletas, o rodapé indica o intervalo entre elas. “Copiar link” mantém o endereço da consulta inteira.
- **CSV em planilhas.** Use UTF-8, separador ponto e vírgula e importe `codigo_ibge` como texto para preservar os zeros. O arquivo mantém uma linha por município e ano. Quebras de linha dentro dos textos viram espaços porque alguns importadores separam registros mesmo entre aspas. Aspas internas são duplicadas. Textos que a planilha pode ler como fórmulas recebem um apóstrofo inicial. Valores numéricos, inclusive negativos, mantêm o sinal e usam vírgula decimal.
- **Métrica.** Com mais de uma no site, a placa de cada painel tem o campo para escolher. A população é a primeira e o padrão: um link antigo abre igual, e um painel começa por ela. Ver [PIB na consulta](#pib-na-consulta).
- **Página de município.** Ganha só um link para a série dela, do primeiro ao último ano com valor no Parquet que foi ao ar. Se a série reprova e sai do site, o link não aparece.
- **Página inicial.** Tem o link "Comparar municípios" para a consulta, sem nada montado, enquanto a chave `construtor` de `projeto.yaml` está ligada.
- **Medido no build local de 18/11/2026**, com a coleta real do mesmo dia: página de 8,0 KB; JavaScript da consulta com 49,0 KB em gzip -9 (leitor 19,3, especificação 9,5, tela 20,3), mais 3,0 KB de CSS; a série com 389 KB, ou 241 KB em gzip -9. O gzip do host não foi medido para estes arquivos. No Chrome 157, em 390 e 1280 px, nos dois temas, nenhuma das 12 situações testadas rola na horizontal. Uma amostra de 8 valores mostrados e 1 ausência bateu com os links exatos da SIDRA. Não foi testado em celular de verdade nem em outro navegador.

### PIB na consulta

Feito em 27/12/2026. A pessoa escolhe a métrica no painel, entre a população estimada, o PIB a preços correntes e o PIB per capita, de 2010 a 2023. Painéis de métricas diferentes convivem no mesmo link, e cada um leva a sua (`m:pib`, `m:pib_per_capita`).

- **Um arquivo por métrica, tirado do PIB que está no site.** O `pib.parquet` tem 4,7 MB (2,7 MB com gzip), já perto do limite de 5 MB para o que o celular baixa inteiro, e a consulta mostraria uma das oito métricas dele. A edição seguinte passaria do limite se trouxer a composição de 2022 em diante. O build grava, em `dados/consulta/`, uma série para cada métrica: 0,74 MB (cerca de 0,40 MB com gzip) no PIB e 0,76 MB (cerca de 0,36 MB) no per capita. As duas juntas num arquivo teriam 1,37 MB, e quem vê uma só baixaria as duas. O tamanho sem compressão é o do formato, com 5.571 municípios e 14 anos; o de gzip foi medido com valores inventados, que no `pib.parquet` dão 2,8 MB, contra os 2,7 MB de verdade.
- **A ficha segue o contrato da população,** com o SHA-256 e o tamanho do Parquet, conferidos no navegador antes da leitura. Por isso o leitor, a conferência, as quebras e os trechos são os mesmos, sem caso novo para o PIB.
- **Em reais, e não em R$ mil.** A planilha traz o PIB em R$ mil com três casas; a série traz R$ inteiros, sem perder nada. Todo número leva "R$" ao lado, na tabela, na dica e no gráfico, e o eixo diz "R$ 55 bi". O CSV tem a unidade em cada linha. Em R$ mil, "30 mi" no eixo seria lido como mil vezes menos. "Fonte e método" diz que na planilha a unidade é outra.
- **Valores correntes.** Com mais de um ano na tela, "com a inflação incluída" sai junto da porcentagem, e a ressalva, abaixo do gráfico. Num ano só, não: aí a comparação é entre municípios.
- **As outras ressalvas aparecem quando valem.** A revisão da série, com 2021, 2022 ou 2023 na tela; a diferença entre PIB per capita e renda, no per capita; o PIB negativo de Guamaré, em 2012; e o município sem valor, nos anos dele. O per capita tem três quebras, em 2013, 2018 e 2022, porque muda a população da conta; o PIB não tem nenhuma. Os textos são os de `catalogo/pib.yaml`, e a lista inteira fica em "Fonte e método".
- **Trocar de métrica.** O período fica como está se couber na outra série, mesmo com anos sem estimativa dentro dele. Se passar das pontas, é cortado nos anos em comum, e o painel diz de quanto para quanto mudou: 2013 a 2026 vira 2013 a 2023. Sem ano em comum, nada é ajustado, e a tela recusa com a mensagem de período fora da série e as sugestões. Levar 2024 a 2026 para 2023 responderia a uma pergunta que ninguém fez.
- **PIB que falha.** Ele é base isolada, e as séries saem do `pib.parquet` que foi ao site, publicado agora ou mantido da versão anterior. A versão mantida que ainda não tinha séries, na primeira execução depois desta mudança, ganha as dela, com a data da coleta dela. PIB desligado, ou reprovado sem versão no ar, some do campo, e o link dele recebe a recusa de métrica ausente, com a população como sugestão. No navegador, ficha ou Parquet do PIB que não carrega ou não confere derruba só o painel dele.
- **`dados/consulta/` fica fora da base isolada.** O manifesto registra e `manter` baixa só o `pib.json` e o `pib.parquet`. Se as séries estivessem na lista da base, a primeira falha da fonte depois desta mudança tiraria o PIB do site, porque o manifesto anterior não as tem.
- **Se faltar a população,** a tela do início diz que a consulta está fora do ar, em vez de abrir o PIB no lugar dela sem ninguém pedir. Os links do PIB continuam abrindo.
- **Medido em 27/12/2026, com dados sintéticos:** o JavaScript da consulta passa de 226,2 KB para 235,1 KB (de 72,0 KB para 74,8 KB em gzip -9, somando os arquivos), e a página, de 11,7 KB para 19,9 KB (de 3,8 KB para 4,8 KB). Sem o PIB no site, a página sai igual, byte a byte, e 81 links de população montam a mesma tela de antes, no DOM mínimo dos testes. Falta conferir no navegador e em celular.

### Efetivos bovino e ovino na consulta

O campo **Métrica** oferece o efetivo bovino (`m:bovinos`, categoria 2670) e o ovino (`m:ovinos`, categoria 2677). A PPM do IBGE registra o número de cabeças no último dia do ano na tabela 3939, variável 105, classificação 79.

- Para cada espécie, a consulta lê o mesmo Parquet da página do município. Gera só uma ficha em `dados/consulta/`, fora dos 27 arquivos da agropecuária no manifesto. Usa as datas anuais de modificação da PPM e a versão publicada ou mantida. Sem ela, ou no ensaio local, as duas métricas ficam fora do catálogo e dos links de dados da consulta.
- Antes de mostrar a série, o navegador confere tamanho, SHA-256 quando disponível, rebanho, código, ano, número ou sinal e cobertura. A ficha separa por ano os municípios da DTB ausentes da pesquisa dos presentes sem número. A SIDRA recebe links apenas para os anos em que a tabela inclui aquele município.
- O número `0` é arredondado. O sinal `-` significa zero declarado, `..` não se aplica, `...` indisponível e `X` sigilo. Os sinais mantêm o valor nulo. A legenda, a tabela, o CSV e o PNG distinguem os quatro sinais, o número arredondado e o município fora do levantamento.
- A linha e a variação recomeçam após cada lacuna do próprio município, sem usar as quebras da população ou do PIB. Boa Esperança do Norte tem `...` até 2024 e número só em 2025. Isso não corta a série do município ao lado. Um zero arredondado na ponta do trecho não gera porcentagem.

No ensaio com dados fictícios de população, PIB e bovinos, incluir os ovinos levou o HTML de 23.440 a 26.072 bytes. A nova ficha ocupou 6.244 bytes. Com gzip -9, o acréscimo total foi de 1.763 bytes, dos quais 83 no HTML, 48 em `consulta.js` e 1.632 na ficha. O navegador só baixa o Parquet de cada espécie ao abrir um painel dela.

### Escolas municipais na consulta

Feita em 29/12/2026, entra no site na próxima publicação. No campo **Métrica**, a opção "Escolas da rede municipal" (`m:escolas_municipais`) abre a série "Escolas com matrícula na rede municipal", do Censo Escolar do Inep. O título, a tabela e as exportações usam o nome completo. Exemplo de estado, com Santos de 2019 a 2025:

```
v=1&p=m:escolas_municipais;t:n,3548500;p:2019,2025;g:linha
```

- **O que conta.** Estabelecimentos da rede municipal com pelo menos uma matrícula no ano. Não é número de alunos nem de matrículas, e as redes federal, estadual e privada ficam de fora.
- **Uma ficha, um Parquet por ano.** O build grava só `escolas_municipais_por_ano.json` em `dados/consulta/`, fora da base isolada da educação. A ficha aponta para os `censo_mun_rede.parquet` já publicados, ou mantidos da versão anterior, sem copiar nem derivar valores. Sem a educação no site, ou no ensaio local, a métrica não aparece.
- **Leitura.** O navegador baixa só os anos do período, até três ao mesmo tempo, e confere o tamanho e o SHA-256 antes de ler. O ano conferido serve aos outros painéis enquanto a página estiver aberta. Se um ano falhar, o painel não mostra valores, e "Tentar de novo" baixa só o que falhou.
- **Ausência não é zero.** Zero é a rede municipal que está na tabela sem nenhuma escola com matrícula. A tela distingue o município sem rede municipal na tabela, o município fora da tabela, o ano retido pelo critério de publicação e o ano que não está no site.
- **Fonte e datas.** Na ficha, cada ano traz o endereço e o SHA-256 do arquivo do Inep, com as datas da coleta e da última modificação na origem quando a versão as guardou. A tela avisa quando falta a da coleta. O ano já publicado fica congelado, mesmo que o Inep o republique.
- **Busca em português.** Entra na próxima publicação, junto com a métrica. Uma pergunta como "Escolas da rede municipal em Santos de 2023 a 2024" abre o mesmo painel que o campo **Métrica** (ver [Busca em português](#busca-em-português)).

**Medição anterior à implementação, em 29/12/2026,** no Chrome local de um computador de mesa, com três rodadas e dados fictícios: 5.570 códigos, 27 UFs e até quatro redes. As medianas abaixo são da primeira leitura, sem cópia guardada. Incluem o manifesto e a conferência do hash, mas não o desenho da tela.

| Período | HTTP com gzip | Tempo até a leitura |
|---|---:|---:|
| 1 ano | 138.180 bytes | 27,8 ms |
| 5 anos | 689.620 bytes | 75,9 ms |

Repetir a leitura na mesma página não gerou tráfego, porque as promessas ficam guardadas. Nos cinco anos, as 27.850 posições conferidas não tiveram divergência, com 1.063 zeros e 865 ausências, e o arquivo com hash adulterado foi recusado. Esses números não preveem o tempo nem o tráfego do site publicado ou de um celular.

### CNES na consulta

Em 30/12/2026, a comparação de **Estabelecimentos de saúde ativos** ficou pronta para a próxima publicação. O total do Ministério da Saúde inclui estabelecimentos públicos e privados sem motivo de desativação no CNES. Não informa quantos atendem pelo SUS. A consulta oferece o campo **Métrica** e links diretos. A busca em português ainda não cobre o CNES.

O exemplo compara dois municípios em barras na posição de 26/12/2026.

```
v=1&p=m:estabelecimentos;t:n,3548500,4206504;p:2026-12-26;g:barras
```

- **Data exata.** O período de uma posição é um dia ISO, obtido da última alteração do arquivo de origem no horário de Brasília. O site não guarda série. Aceita barras, tabela e, para um único município, número em destaque. Quando o dia do link sai do site, o painel mostra a data disponível e oferece um novo link. Os demais painéis continuam válidos.
- **Correções no mesmo dia.** O link fixa a data e aceita correções do cadastro para essa mesma data. Guarde o CSV para preservar os valores consultados e identificar a versão pelos hashes da origem e do Parquet. Reempacotar o Parquet pode mudar seu hash sem mudar a posição.
- **Leitura.** A ficha fica fora da pasta da base e aponta para o Parquet já publicado ou mantido. A página e a ficha devem concordar sobre o dia, o caminho, o tamanho e o SHA-256. O navegador confere todos os bytes antes de ler apenas `codigo` e `estabelecimentos`. Os painéis da mesma edição compartilham uma leitura. A consulta avisa quando a versão anterior foi mantida e omite a métrica se a base não estiver publicada.
- **Cobertura.** Zero é um total informado. Um município da lista atual sem linha no cadastro fica sem número. Um código do CNES fora da lista atual recebe aviso específico, sem conversão territorial. Um código desconhecido é recusado. A tela e os arquivos de exportação dão o crédito ao Ministério da Saúde e ao CNES, sob CC BY sem versão declarada.
- **Conferência.** Em teste local, o leitor da página recuperou exatamente os 5.571 totais fictícios gerados para um Parquet com o esquema da coleta. Isso confere o funcionamento do leitor, sem medir a qualidade dos dados da origem.

A página pede `especificacao.js` e `consulta.js` com a mesma versão no endereço. O build calcula essa versão pelos primeiros 16 caracteres do SHA-256 dos dois scripts, separados por um byte nulo. Quando um dos dois muda, ambos os endereços mudam. Se o navegador ainda receber uma especificação sem suporte à posição do dia, a troca de métrica mantém a seleção anterior e avisa para recarregar. Um link com o CNES nessa situação pede a atualização da página antes de mostrar valores.

No ensaio local com 5.571 códigos fictícios idênticos na DTB e no CNES, o Parquet de 80.318 bytes foi reutilizado. A ficha ocupou 2.190 bytes, ou 1.044 com gzip. O HTML da consulta passou de 11.700 a 15.714 bytes. Sem o CNES, os dois endereços versionados levam o HTML a 11.738 bytes. Os cinco arquivos JavaScript passaram de 93.923 a 98.347 bytes com `gzip -9n`. A ficha e o Parquet do CNES só são pedidos ao abrir o painel da posição. Enquanto a leitura estiver pendente, a busca e os painéis anuais continuam disponíveis. Se a lista municipal divergir da cobertura do cadastro ou se a UF não corresponder ao prefixo do código, "Tentar de novo" atualiza só a lista e reaproveita o Parquet conferido. No Chrome, uma nova tentativa após falha da ficha, da transferência ou do hash do CNES preservou o painel anual ao lado, sem reler seu Parquet. No teste com falha da ficha ou do Parquet da população, a nova tentativa preservou a tabela do CNES sem pedir seus arquivos novamente.

### Eleições na consulta

O campo **Métrica** e o link na seção de eleições do município abrem a comparação de comparecimento presidencial. Este exemplo seleciona dois municípios e as duas eleições disponíveis.

```
v=1&p=m:comparecimento_presidente;t:n,3548500,5101837;p:2022,2026;g:barras
```

O indicador reproduz `comparecimento` de `dados/tse/votacao.parquet`, por código IBGE de sete dígitos e ano, somente para `cargo=presidente` e `turno=1`. A tela conserva os limites do intervalo escolhido e mostra as eleições contidas nele. Se nenhuma estiver disponível, o painel indica os anos possíveis. Há barras, tabela e número para um município e um ano. Os pleitos são eventos separados, sem interpolação. A busca em português não cobre eleições.

- O Tribunal Superior Eleitoral (TSE), Portal de Dados Abertos, publica os resultados sob CC BY sem versão declarada. O recorte mantém a contagem por município da coleta, sem somar cargos nem turnos. Votos em trânsito entram, votos no exterior e eleições suplementares ficam de fora. Comparecimento difere de votos válidos e de população residente. O TSE pode retotalizar os resultados. O link acompanha correções futuras e o CSV identifica a versão consultada.
- Zero é uma contagem. Boa Esperança do Norte (5101837) não tinha eleição própria em 2022. Ao comparar os dois pleitos, uma nota avisa sobre a mudança de limites nos quatro municípios de origem. A consulta distingue ausência na coleta de ausência de eleição. Códigos fora da divisão territorial atual não são convertidos. Uma chave ausente sem explicação interrompe a leitura.
- Com o construtor ligado, o build gera `dados/consulta/comparecimento_presidente.parquet` e a ficha `comparecimento_presidente.json` a partir da votação validada, publicada ou mantida. A base isolada continua com cinco arquivos. A opção local não habilita o indicador. A ficha registra as datas das eleições e da coleta, o detalhe da apuração de cada eleição, a tabela de correspondência de códigos, o resumo da coleta e os hashes dos arquivos. O sitemap considera a última alteração das origens usadas, sem incluir votação por partido ou eleições municipais.
- Os painéis compartilham uma leitura sob demanda. O navegador confere o tamanho e o SHA-256 da ficha e do Parquet contra o catálogo embutido na página antes de usar cada arquivo. A falta de verificação impede a exibição. No ensaio prévio com 81.214 linhas fictícias em 5.571 municípios e dicionários nas três colunas, a votação ocupou 2.713.634 bytes e o recorte de 11.141 linhas, 143.559 bytes. Com gzip, os tamanhos foram 2.197.802 e 79.935 bytes. O leitor da página em Node, com SHA-256, passou de 34,2 para 3,0 ms na mediana de sete leituras após aquecimento, com chaves e valores idênticos. Na implementação final, os dicionários ficam apenas no código e no ano. Em outro ensaio local, com 77.993 linhas fictícias de votação, os 11.141 totais coincidiram um a um e o recorte mediu 126.401 bytes, ou 49.218 com gzip. Ambos os ensaios são simulações.

### Busca em português

Feita em 24/12/2026, em [`web/pergunta.js`](../../web/pergunta.js), sem dependência nem pedido de rede além da lista de municípios e da ficha que a página de consulta já lê. O campo fica na placa, acima dos que ela preenche, no início e com painéis abertos.

- **O caminho.** Pergunta, leitura, especificação, validação ([`web/especificacao.js`](../../web/especificacao.js)) e endereço. O resultado traz o que foi entendido, inclusive o nome que a pessoa escreveu com erro e o ano que ela não disse, e os campos da consulta corrigem. Responder ganha uma entrada no histórico, e o Voltar traz a consulta anterior.
- **Toda palavra conta.** O motor marca municípios, UF, tempo, métrica, gráfico e palavras que não mudam o pedido. Se sobra uma, ele não responde, mesmo com município, ano e "população" reconhecidos: em "população flutuante de Santos", é "flutuante" que decide. Os dicionários dos outros 11 temas do catálogo e dos recortes que não existem (ranking, sexo, idade, bairro, mês, previsão) servem para dizer o motivo, não para decidir se há resposta.
- **Municípios.** Vale o nome mais comprido que casa. Com nome repetido, sai uma opção para cada UF: são 240 nomes, de 521 municípios. Nome que também é de estado, como São Paulo, e nome que começa mais de 30 outros, como São José, também viram pergunta. "Contagem" e "Saúde" são palavra ou município conforme o lugar na frase.
- **Grafia.** Na população e no PIB, a busca admite uma letra trocada, a mais, a menos ou invertida. Só é aceita sozinha em nome de 7 letras ou mais e com um candidato só. Se o que foi escrito é o começo de outro nome, ou se falta ou sobra só a última letra, a tela pergunta: Paris não vira Parisi (SP).
- **Dois municípios** só são comparados se houver vírgula, "e", "ou", "com" ou parecido entre eles. "Quantas pessoas de Santos moram em Campinas" é outra pergunta.
- **Sem resposta ou ambígua,** a mensagem e as opções saem junto do campo, e os painéis abertos ficam como estavam. Cada opção é um link para um estado que a validação já aceitou.
- **Métricas.** Com as fichas do PIB, a busca reconhece também o PIB total e o PIB per capita. Cada período parte dos anos publicados para aquela métrica. "Economia de Santos" oferece as duas opções. Renda e salário não são medidas da produção municipal. A série está em reais, e a próxima publicação corrige o tratamento de pedidos em moeda estrangeira. Sem as séries de PIB no catálogo, as outras métricas continuam disponíveis.
- **Rebanhos.** A busca identifica os municípios antes de procurar a espécie. "Gado Bravo" é município da Paraíba. "Gado de Santos" oferece os efetivos bovino e ovino. Cada opção conserva os municípios e o gráfico pedido e calcula o período pela própria ficha. Se a ficha faltar, a busca não substitui a espécie por outra. Quando reconhece o pedido de rebanho, a busca deixa de corrigir palavras por aproximação para evitar que uma restrição do pedido vire nome de município. Na próxima publicação, passa a reconhecer também o ano em expressões como "no fim de 2023".
- **Escolas.** Na próxima publicação, a busca passa a atender também às escolas da rede municipal com matrícula. A pergunta precisa dizer a rede. "Escolas de Santos" leva a um pedido de esclarecimento, para não atribuir à prefeitura todas as escolas da cidade. O resultado conta estabelecimentos, não alunos. Os anos aceitos vêm da ficha da série. A busca exige o nome exato do município nas perguntas sobre escolas para evitar confundir um recorte com um nome de grafia parecida.
- **Custo em 02/01/2027.** 210,5 KB, ou 60,9 KB com gzip. Eram 75,1 KB e 23,9 KB antes das escolas e das novas formas de perguntar. Em 24/12/2026, com a primeira versão no Chrome de mesa, preparar os índices dos 5.571 municípios levou 11,5 ms, e uma pergunta com erro de grafia, 1,4 ms. Tempo da versão atual em celular ainda sem medição.
- **Testes.** Além dos conjuntos de avaliação, o CI verifica ambas as espécies em todos os municípios da lista com UF. Para a população, pergunta por cada município de quatro formas: com a UF, a resposta é ele; sem ela, é ele ou uma pergunta que o traz entre as opções.

### Dados abertos e caminhos estáveis

Os arquivos que o site lê são públicos e podem ser usados fora dele. Estes caminhos são estáveis, a partir de `https://matheuscavalcantef.github.io/explorador-de-dados-publicos/`. Os de `dados/ibge/` estão no ar desde novembro de 2026, e os da educação, do PIB, da agropecuária, do CNES, do SIM com o SINASC e das eleições, desde 26/12/2026. Os de `dados/siconfi/`, das finanças municipais, foram ligados em 27/12/2026 e entram na próxima publicação, como os de `dados/consulta/`: até lá, respondem 404.

| Caminho | Conteúdo | Uma linha por |
|---|---|---|
| `dados/ibge/populacao.parquet` | Estimativa de população mais recente e Censo 2022 | Município |
| `dados/ibge/populacao_por_ano.parquet` | Série das estimativas, de 2013 em diante | Município e ano |
| `dados/ibge/populacao_por_ano.json` | Ficha da série: fonte, coleta de cada ano, quebras e notas | (não é tabela) |
| `dados/educacao/educacao.json` | Ficha da educação: Censo Escolar e Ideb, do INEP | (não é tabela) |
| `dados/educacao/ano=AAAA/censo_mun_rede.parquet` | Escolas, matrículas, docentes e turmas, um arquivo por ano, de 2019 em diante | Município e rede |
| `dados/educacao/ano=AAAA/censo_mun_rede_etapa.parquet` | Matrículas por etapa de ensino, um arquivo por ano, de 2019 em diante | Município, rede e etapa |
| `dados/educacao/ideb.parquet` | Ideb, nos anos ímpares de 2019 em diante | Município, etapa, rede e ano |
| `dados/pib/pib.json` | Ficha do PIB dos Municípios, do IBGE | (não é tabela) |
| `dados/pib/pib.parquet` | PIB, PIB per capita, valor adicionado e impostos, de 2010 em diante | Município e ano |
| `dados/consulta/pib_por_ano.parquet` | PIB em reais, de 2010 em diante: a série que a página de consulta lê | Município e ano |
| `dados/consulta/pib_por_ano.json` | Ficha da série do PIB | (não é tabela) |
| `dados/consulta/pib_per_capita_por_ano.parquet` | PIB per capita, de 2010 em diante: a série que a página de consulta lê | Município e ano |
| `dados/consulta/pib_per_capita_por_ano.json` | Ficha da série do PIB per capita | (não é tabela) |
| `dados/consulta/bovinos_por_ano.json` | Ficha do efetivo bovino, com o caminho do Parquet, os sinais e a cobertura da PPM por ano | (não é tabela) |
| `dados/consulta/ovinos_por_ano.json` | Ficha do efetivo ovino, com o caminho do Parquet, os sinais e a cobertura da PPM por ano | (não é tabela) |
| `dados/consulta/escolas_municipais_por_ano.json` | Ficha das escolas da rede municipal, com o caminho do `censo_mun_rede.parquet` de cada ano e a cobertura | (não é tabela) |
| `dados/consulta/estabelecimentos.json` | Ficha do total de estabelecimentos de saúde ativos na posição do dia da cópia do CNES | (não é tabela) |
| `dados/consulta/comparecimento_presidente.parquet` | Eleitores que compareceram no 1º turno para presidente em 2022 e 2026 | Município e eleição |
| `dados/consulta/comparecimento_presidente.json` | Ficha do recorte presidencial, com cobertura, origem e identificação dos arquivos | (não é tabela) |
| `dados/agropecuaria/agropecuaria.json` | Ficha das lavouras (PAM) e dos rebanhos (PPM), do IBGE | (não é tabela) |
| `dados/agropecuaria/pam/PRODUTO.parquet` | Área, quantidade e valor da produção, um arquivo por lavoura, de 2013 em diante | Município e ano |
| `dados/agropecuaria/ppm/REBANHO.parquet` | Efetivo, um arquivo por rebanho, de 2013 em diante | Município e ano |
| `dados/cnes/cnes.json` | Ficha dos leitos e estabelecimentos de saúde, do Ministério da Saúde | (não é tabela) |
| `dados/cnes/leitos.parquet` | Leitos existentes, do SUS e de UTI, em dezembro de cada ano fechado e no último mês do ano aberto | Município e competência |
| `dados/cnes/estabelecimentos.parquet` | Estabelecimentos de saúde ativos no dia da cópia do cadastro | Município |
| `dados/sim_sinasc/sim_sinasc.json` | Ficha dos óbitos (SIM) e dos nascidos vivos (SINASC), do Ministério da Saúde | (não é tabela) |
| `dados/sim_sinasc/obitos.parquet` | Óbitos por município de residência, de 2016 em diante | Município e ano |
| `dados/sim_sinasc/nascidos_vivos.parquet` | Nascidos vivos por município de residência da mãe, de 2016 em diante | Município e ano |
| `dados/tse/tse.json` | Ficha das eleições de 2022, 2024 e 2026, do TSE | (não é tabela) |
| `dados/tse/votacao.parquet` | Aptos, comparecimento e votos | Município, eleição, turno e cargo |
| `dados/tse/partidos_2022.parquet` | Votos válidos por partido nas eleições gerais de 2022 | Município, turno, cargo e partido |
| `dados/tse/partidos_2024.parquet` | Votos válidos por partido nas eleições municipais de 2024 | Município, turno, cargo e partido |
| `dados/tse/partidos_2026.parquet` | Votos válidos por partido nas eleições gerais de 2026 | Município, turno, cargo e partido |
| `dados/siconfi/siconfi.json` | Ficha das finanças municipais (Siconfi, contas anuais), do Tesouro Nacional | (não é tabela) |
| `dados/siconfi/licenca.txt` | Aviso da ODbL-1.0, com a atribuição, que vale para os arquivos desta pasta | (não é tabela) |
| `dados/siconfi/receitas_2024.parquet` | Receita realizada em 2024, por origem | Município |
| `dados/siconfi/despesas_2024.parquet` | Despesa de 2024 por natureza, nos três estágios | Município |
| `dados/siconfi/funcoes_2024.parquet` | Despesa de 2024 por função de governo, nos três estágios | Município |
| `dados/siconfi/receitas_2025.parquet` | Receita realizada em 2025, por origem | Município |
| `dados/siconfi/despesas_2025.parquet` | Despesa de 2025 por natureza, nos três estágios | Município |
| `dados/siconfi/funcoes_2025.parquet` | Despesa de 2025 por função de governo, nos três estágios | Município |

`AAAA` é o ano, com quatro dígitos.

- `PRODUTO`: `soja`, `milho`, `cana`, `cafe`, `algodao`, `laranja`, `arroz`, `mandioca`, `banana`, `fumo`, `cacau`, `tomate`, `feijao`, `uva`, `acai`, `trigo`.
- `REBANHO`: `bovinos`, `bubalinos`, `equinos`, `suinos`, `suinos_matrizes`, `caprinos`, `ovinos`, `galinaceos`, `galinhas`, `codornas`.
- `ESTAGIO`, nas colunas de despesa das finanças municipais: `empenhada`, `liquidada`, `paga`. São três momentos da mesma despesa e não se somam.

**`populacao.parquet`**

| Coluna | Tipo | O que é |
|---|---|---|
| `codigo` | string | Código do município no IBGE, com 7 dígitos |
| `nome` | string | Nome do município na DTB |
| `uf` | string | Sigla da UF |
| `populacao_estimada` | int32 | População residente estimada, em pessoas, na estimativa mais recente. O ano dela muda e não está no arquivo: fica em [`manifesto/ibge.json`](../../manifesto/ibge.json), em `fontes.estimativa.periodo` |
| `populacao_censo_2022` | int32 | População residente no Censo 2022, em pessoas. Nula em Boa Esperança do Norte (5101837), instalado depois dele |

**`populacao_por_ano.parquet`**

| Coluna | Tipo | O que é |
|---|---|---|
| `codigo` | string | Código do município no IBGE, com 7 dígitos |
| `ano` | int16 | Ano de referência da estimativa |
| `populacao` | int32 | População residente estimada, em pessoas |
| `comparavel_desde` | int16 | Primeiro ano do trecho da série em que a linha está. Linhas com valores diferentes nesta coluna não se comparam |

**`populacao_por_ano.json`**: `cruzamento`, `metrica`, `rotulo`, `unidade`, `arquivo`, `parquet_sha256` e `parquet_bytes` (o SHA-256 e o tamanho do Parquet ao lado), `colunas`, `fonte`, `coletado_em`, `anos` (de cada ano, o endereço do arquivo do IBGE, a coleta, o SHA-256 e quantos municípios têm valor), `sem_dado`, `quebras` (com os documentos do IBGE), `notas` e `supressao`.

**`escolas_municipais_por_ano.json`**: `cruzamento`, `metrica`, `rotulo`, `unidade`, `coluna` e `filtro` (a coluna lida e a rede escolhida), `colunas`, `fonte`, `anos`, `sem_dado`, `nao_publicados` (anos com a tabela retida), `lacunas` (anos que não estão no site), `quebras`, `notas`, `ressalvas` e `supressao`.

**Cada ano da ficha das escolas**: `arquivo`, `parquet_sha256` e `parquet_bytes` (o Parquet publicado), `linhas`, `url`, `sha256` e `bytes` (o arquivo do Inep), `coletado_em` e `valores_desde` (só quando a versão guarda essas datas), `municipios_com_valor`, `municipios_sem_valor`, `zeros`, `sem_rede_municipal`, `ausentes` e `fora_da_dtb` (códigos do Censo Escolar fora da lista atual de municípios).

**`censo_mun_rede.parquet`**

| Coluna | Tipo | O que é |
|---|---|---|
| `ano` | int16 | Ano do Censo Escolar |
| `codigo` | string | Código do município no IBGE, com 7 dígitos |
| `uf` | string | Sigla da UF |
| `rede` | string | `federal`, `estadual`, `municipal` ou `privada`. Rede sem escola no cadastro do município não tem linha |
| `escolas` | int32 | Escolas com matrícula |
| `matriculas` | int32 | Matrículas na educação básica. Nula é contagem oculta |
| `docentes` | int32 | Docentes, somados por escola: quem leciona em duas conta duas vezes. Nula é contagem oculta |
| `turmas` | int32 | Turmas |

**`censo_mun_rede_etapa.parquet`**

| Coluna | Tipo | O que é |
|---|---|---|
| `ano` | int16 | Ano do Censo Escolar |
| `codigo` | string | Código do município no IBGE, com 7 dígitos |
| `uf` | string | Sigla da UF |
| `rede` | string | Como em `censo_mun_rede.parquet` |
| `etapa` | string | `infantil`, `fund_iniciais`, `fund_finais`, `medio` ou `eja`. Não se sobrepõem, e a soma delas pode ficar abaixo do total da rede |
| `matriculas` | int32 | Matrículas na etapa. Nula é contagem oculta |

**`ideb.parquet`**

| Coluna | Tipo | O que é |
|---|---|---|
| `codigo` | string | Código do município no IBGE, com 7 dígitos |
| `uf` | string | Sigla da UF |
| `etapa` | string | `anos_iniciais`, `anos_finais` ou `ensino_medio` |
| `rede` | string | `federal`, `estadual`, `municipal` ou `publica`, que reúne as três |
| `ano` | int16 | Ano da edição |
| `ideb` | double | Ideb observado, de 0 a 10. Nulo é município e rede sem Ideb divulgado |

**`pib.parquet`**

| Coluna | Tipo | O que é |
|---|---|---|
| `codigo` | string | Código do município no IBGE, com 7 dígitos |
| `ano` | int16 | Ano de referência |
| `pib_mil_reais` | double | PIB a preços correntes, em R$ mil |
| `pib_per_capita_reais` | double | PIB per capita a preços correntes, em R$. As quebras da população usada estão em `pib.json` |
| `vab_agropecuaria_mil_reais` | double | Valor adicionado bruto da agropecuária, em R$ mil. Esta coluna e as seguintes são nulas em 2022 e 2023, que o IBGE divulgou só com o PIB e o per capita |
| `vab_industria_mil_reais` | double | Valor adicionado bruto da indústria, em R$ mil |
| `vab_servicos_mil_reais` | double | Valor adicionado bruto dos serviços, exceto administração pública, em R$ mil |
| `vab_administracao_mil_reais` | double | Valor adicionado bruto da administração, defesa, educação e saúde públicas e seguridade social, em R$ mil |
| `vab_total_mil_reais` | double | Valor adicionado bruto total, em R$ mil |
| `impostos_mil_reais` | double | Impostos sobre produtos, líquidos de subsídios, em R$ mil |

**`pib_por_ano.parquet`**

| Coluna | Tipo | O que é |
|---|---|---|
| `codigo` | string | Código do município no IBGE, com 7 dígitos |
| `ano` | int16 | Ano de referência |
| `pib_reais` | int64 | PIB a preços correntes, em R$. É o `pib_mil_reais` de `pib.parquet` vezes mil. Nulo é município sem valor no ano |
| `comparavel_desde` | int16 | Como em `populacao_por_ano.parquet`. O PIB não tem quebra, e o ano é sempre o primeiro |

**`pib_per_capita_por_ano.parquet`**

| Coluna | Tipo | O que é |
|---|---|---|
| `codigo` | string | Código do município no IBGE, com 7 dígitos |
| `ano` | int16 | Ano de referência |
| `pib_per_capita_reais` | double | PIB per capita a preços correntes, em R$. Nulo é município sem valor no ano |
| `comparavel_desde` | int16 | Primeiro ano do trecho da série em que a linha está. Linhas com valores diferentes nesta coluna não se comparam: muda a população usada na conta |

**`pib_por_ano.json`** e **`pib_per_capita_por_ano.json`** têm os mesmos campos de `populacao_por_ano.json`, mais `ressalvas`. Só `pib_per_capita_por_ano.json` inclui também `referencias`. A planilha do IBGE é uma só, e o endereço, o tamanho e o SHA-256 dela se repetem em cada ano.

**Referências do PIB per capita.** Em `pib_per_capita_por_ano.json`, o campo `referencias` identifica edição, método, unidade e UFs. Cada ano informa o tipo e o ano-base da população e, por UF e Brasil, o valor calculado em reais por habitante e a quantidade de municípios, ou o motivo da ausência. O build usa só a edição do PIB que foi ao site, inclusive quando uma coleta reprova e a anterior é mantida. Na edição 2022–2023 a população vem da estimativa do próprio ano até 2021 e do Censo 2022 para os dois últimos anos. Permanecem as quebras de 2013, 2018 e 2022.

`pipeline/referencias_pib.py` exige as 27 UFs e os [totais municipais da edição](fontes.md), 5.565 até 2012 e 5.570 a partir de 2013. Compara os códigos de cada UF aos da DTB, descontadas as ausências declaradas em `catalogo/pib.yaml`. Se o conjunto mudou em uma UF, a comparação fica indisponível ali e no Brasil. A verificação cobre os códigos e as siglas, sem reconstituir fronteiras históricas.

Para cada município, o cálculo considera o PIB com margem de R$ 0,50 e o PIB por pessoa com margem de R$ 0,005. A divisão dos extremos em módulo delimita todas as populações inteiras positivas compatíveis. A planilha não informa a contagem exata. O site soma os limites da população e os do PIB de cada território, preservando o sinal do PIB. Só divulga a referência se os quatro quocientes dos extremos derem o mesmo valor arredondado ao real, com empates para longe de zero. Com R$ 10 milhões para mil pessoas e R$ 360 milhões para nove mil pessoas, o resultado é R$ 37 mil por habitante. A média simples dos dois valores municipais daria R$ 25 mil.

O navegador confere a edição, a origem, o ano-base e as contagens por território no índice da série. Uma ficha antiga sem o bloco de referências preserva os valores municipais. A tabela e as colunas finais do CSV distinguem valores do IBGE, cálculos e motivos de ausência. No CSV, uma linha municipal sem valor também fica sem referência. O PNG mantém o recorte municipal e indica a base da população.

**`PRODUTO.parquet`**

| Coluna | Tipo | O que é |
|---|---|---|
| `produto` | string | A lavoura, igual ao nome do arquivo |
| `codigo` | string | Código do município no IBGE, com 7 dígitos |
| `ano` | int16 | Ano de referência |
| `area_plantada_ha` | int32 | Área plantada ou destinada à colheita, em hectares |
| `area_colhida_ha` | int32 | Área colhida, em hectares |
| `quantidade_t` | int32 | Quantidade produzida, em toneladas. Não se soma entre lavouras |
| `valor_mil_reais` | int32 | Valor da produção a preços correntes, em R$ mil |
| `sinal` | string | Por que a linha não tem número, como o IBGE escreve: `-` é zero, `..` não se aplica, `...` não disponível e `X` é sigilo. Nulo quando há número |

**`REBANHO.parquet`**

| Coluna | Tipo | O que é |
|---|---|---|
| `rebanho` | string | O rebanho, igual ao nome do arquivo. `suinos_matrizes` é parte de `suinos`, e `galinhas`, de `galinaceos` |
| `codigo` | string | Código do município no IBGE, com 7 dígitos |
| `ano` | int16 | Ano de referência |
| `cabecas` | int32 | Efetivo no último dia do ano, em cabeças |
| `sinal` | string | Como em `PRODUTO.parquet` |

**`leitos.parquet`**

| Coluna | Tipo | O que é |
|---|---|---|
| `codigo` | string | Código do município no IBGE, com 7 dígitos |
| `competencia` | int32 | Ano e mês, como `202512`. Leito é estoque: competências não se somam |
| `unidades_com_leito` | int32 | Hospitais, unidades mistas e prontos-socorros com leito |
| `leitos_existentes` | int32 | Leitos existentes nessas unidades |
| `leitos_sus` | int32 | Parte dos existentes que atende o SUS |
| `leitos_uti` | int32 | Parte dos existentes que é de UTI |
| `leitos_uti_sus` | int32 | Parte dos de UTI que atende o SUS |

**`estabelecimentos.json`**: `cruzamento`, `metrica`, `rotulo`, `unidade`, `arquivo`, `posicao_em`, `parquet_sha256`, `parquet_bytes`, `coletado_em`, `colunas` (as duas lidas na consulta), `fonte`, `linhas`, `zeros`, `ausentes` (códigos da DTB sem linha), `fora_da_dtb` (códigos do CNES fora da DTB atual), `ressalvas` e `supressao`.

**`estabelecimentos.parquet`**

| Coluna | Tipo | O que é |
|---|---|---|
| `codigo` | string | Código do município no IBGE, com 7 dígitos |
| `estabelecimentos` | int32 | Estabelecimentos de saúde ativos, de todos os tipos, públicos e privados. As colunas seguintes são partes deste total. A data da cópia está em `cnes.json` |
| `unidades_basicas` | int32 | Postos e centros de saúde |
| `hospitalares` | int32 | Hospitais, unidades mistas e prontos-socorros |
| `pronto_atendimento` | int32 | Unidades de pronto atendimento |
| `caps` | int32 | Centros de atenção psicossocial |

**`obitos.parquet`**

| Coluna | Tipo | O que é |
|---|---|---|
| `codigo` | string | Código, com 7 dígitos, do município onde morava quem morreu |
| `ano` | int16 | Ano do óbito. Só anos que o DATASUS dá como definitivos |
| `obitos` | int32 | Óbitos de residentes, sem os fetais. Nula é contagem oculta |

**`nascidos_vivos.parquet`**

| Coluna | Tipo | O que é |
|---|---|---|
| `codigo` | string | Código, com 7 dígitos, do município onde mora a mãe |
| `ano` | int16 | Ano do nascimento. Só anos que o DATASUS dá como definitivos |
| `nascidos_vivos` | int32 | Nascidos vivos de mães residentes. Nula é contagem oculta |

**`comparecimento_presidente.parquet`**

| Coluna | Tipo | O que é |
|---|---|---|
| `codigo` | string | Código do município no IBGE, com 7 dígitos |
| `ano` | int16 | Ano da eleição presidencial, 2022 ou 2026 |
| `comparecimento` | int32 | Eleitores que compareceram no primeiro turno. O zero é explícito. Não há linha onde não houve eleição |

**`comparecimento_presidente.json`** inclui `cruzamento`, `metrica`, `rotulo`, `unidade`, `arquivo`, `parquet_bytes`, `parquet_sha256`, `coletado_em`, `colunas`, `filtro`, `anos`, `fonte`, `resumo`, `votacao`, `alteracao`, `ausentes`, `fora_da_dtb`, `ressalvas` e `supressao`.

Em `anos`, cada eleição identifica o arquivo de detalhe da apuração e os códigos sem eleição em `sem_eleicao`. Já `ausentes` lista os municípios da DTB atual que faltam na coleta inteira, e `fora_da_dtb` identifica códigos do TSE que saíram da divisão atual. A [comparação de eleições](#eleições-na-consulta) usa a votação publicada ou mantida. Sem ela, o recorte e a ficha ficam indisponíveis.

**`votacao.parquet`**

| Coluna | Tipo | O que é |
|---|---|---|
| `codigo` | string | Código do município no IBGE, com 7 dígitos |
| `ano` | int16 | Ano da eleição |
| `turno` | int8 | Turno, 1 ou 2. Turnos não se somam |
| `cargo` | string | `presidente`, `governador`, `senador`, `deputado_federal`, `deputado_estadual`, `deputado_distrital`, `prefeito` ou `vereador`. Cargos não se somam |
| `votos_por_eleitor` | int8 | Quantos votos cada eleitor deu para o cargo: 2 para senador em 2026, e 1 nos outros |
| `aptos` | int32 | Eleitores aptos a votar |
| `aptos_sem_secao` | int32 | Aptos de seções que não foram instaladas |
| `comparecimento` | int32 | Eleitores que votaram |
| `abstencoes` | int32 | Eleitores que faltaram |
| `votos` | int32 | Total de votos, que é o comparecimento vezes `votos_por_eleitor` |
| `votos_validos` | int32 | Votos nominais e de legenda válidos |
| `votos_nominais` | int32 | Votos válidos dados a candidato |
| `votos_legenda` | int32 | Votos válidos dados à legenda |
| `votos_brancos` | int32 | Votos em branco |
| `votos_nulos` | int32 | Votos nulos |
| `votos_anulados` | int32 | Votos anulados pela Justiça Eleitoral |
| `votos_sub_judice` | int32 | Votos anulados que ainda dependem de recurso |
| `votos_em_separado` | int32 | Votos apurados em separado |
| `partidos_completos` | bool | Falso onde o arquivo do TSE por partido está incompleto. Ali, o arquivo de partidos do ano não tem linha do cargo |

**`partidos_AAAA.parquet`**

| Coluna | Tipo | O que é |
|---|---|---|
| `ano` | int16 | Ano da eleição |
| `turno` | int8 | Turno, 1 ou 2 |
| `cargo` | string | Como em `votacao.parquet` |
| `codigo` | string | Código do município no IBGE, com 7 dígitos |
| `partido` | int16 | Número do partido. O número muda de dono entre eleições: compare pela sigla |
| `sigla` | string | Sigla do partido naquela eleição |
| `votos_nominais` | int32 | Votos válidos dados a candidatos do partido |
| `votos_legenda` | int32 | Votos válidos dados à legenda |

**`receitas_AAAA.parquet`**

| Coluna | Tipo | O que é |
|---|---|---|
| `codigo` | string | Código do município no IBGE, com 7 dígitos |
| `ano` | int16 | Ano das contas |
| `situacao` | string | `com_dado`, `sem_declaracao`, `entregue_e_ausente_na_api`, `declaracao_sem_o_anexo`, `sem_prefeitura` ou `antes_de_existir`. Só a primeira tem valor: nas outras, todas as colunas em reais são nulas, e o motivo de cada uma está em `siconfi.json` |
| `receita_total_reais` | double | Receita total, sem as deduções e sem a intraorçamentária, em R$ correntes, como todas as seguintes |
| `impostos_reais` | double | Impostos |
| `taxas_reais` | double | Taxas e contribuição de melhoria |
| `contribuicoes_reais` | double | Contribuições, como a da iluminação pública e a da previdência dos servidores |
| `patrimonial_reais` | double | Receita patrimonial, como rendimentos e concessões |
| `agropecuaria_reais` | double | Receita agropecuária |
| `industrial_reais` | double | Receita industrial |
| `servicos_reais` | double | Receita de serviços |
| `transferencias_da_uniao_reais` | double | Transferências correntes da União |
| `transferencias_dos_estados_reais` | double | Transferências correntes dos estados |
| `outras_transferencias_reais` | double | Outras transferências correntes, inclusive as do Fundeb |
| `outras_correntes_reais` | double | Outras receitas correntes |
| `operacoes_de_credito_reais` | double | Operações de crédito |
| `alienacao_de_bens_reais` | double | Venda de bens |
| `amortizacao_de_emprestimos_reais` | double | Recebimento de empréstimos concedidos |
| `transferencias_de_capital_reais` | double | Transferências de capital |
| `outras_de_capital_reais` | double | Outras receitas de capital |
| `receita_bruta_reais` | double | Receita bruta, sem a intraorçamentária. Menos as três deduções seguintes, é a receita total |
| `deducao_fundeb_reais` | double | Dedução para o Fundeb |
| `deducao_transferencias_reais` | double | Dedução por transferências constitucionais |
| `outras_deducoes_reais` | double | Outras deduções, como restituições e descontos |
| `receita_intraorcamentaria_reais` | double | Receita intraorçamentária, já sem as deduções, fora do total |

**`despesas_AAAA.parquet`**

| Coluna | Tipo | O que é |
|---|---|---|
| `codigo` | string | Código do município no IBGE, com 7 dígitos |
| `ano` | int16 | Ano das contas |
| `situacao` | string | Como em `receitas_AAAA.parquet` |
| `despesa_total_ESTAGIO_reais` | double | Despesa total, com a intraorçamentária, em R$ correntes, como todas as seguintes |
| `pessoal_ESTAGIO_reais` | double | Pessoal e encargos sociais |
| `juros_ESTAGIO_reais` | double | Juros e encargos da dívida |
| `outras_correntes_ESTAGIO_reais` | double | Outras despesas correntes, como serviços e material |
| `investimentos_ESTAGIO_reais` | double | Investimentos |
| `inversoes_ESTAGIO_reais` | double | Inversões financeiras |
| `amortizacao_da_divida_ESTAGIO_reais` | double | Amortização da dívida |
| `intraorcamentaria_ESTAGIO_reais` | double | Despesa intraorçamentária, como a contribuição patronal para a previdência própria |

**`funcoes_AAAA.parquet`**

| Coluna | Tipo | O que é |
|---|---|---|
| `codigo` | string | Código do município no IBGE, com 7 dígitos |
| `ano` | int16 | Ano das contas |
| `situacao` | string | Como em `receitas_AAAA.parquet` |
| `despesa_total_ESTAGIO_reais` | double | Despesa total, com a intraorçamentária, em R$ correntes, como todas as seguintes |
| `legislativa_ESTAGIO_reais` | double | Legislativa |
| `judiciaria_ESTAGIO_reais` | double | Judiciária |
| `essencial_a_justica_ESTAGIO_reais` | double | Essencial à Justiça |
| `administracao_ESTAGIO_reais` | double | Administração |
| `defesa_nacional_ESTAGIO_reais` | double | Defesa Nacional |
| `seguranca_publica_ESTAGIO_reais` | double | Segurança Pública |
| `relacoes_exteriores_ESTAGIO_reais` | double | Relações Exteriores |
| `assistencia_social_ESTAGIO_reais` | double | Assistência Social |
| `previdencia_social_ESTAGIO_reais` | double | Previdência Social |
| `saude_ESTAGIO_reais` | double | Saúde |
| `trabalho_ESTAGIO_reais` | double | Trabalho |
| `educacao_ESTAGIO_reais` | double | Educação |
| `cultura_ESTAGIO_reais` | double | Cultura |
| `direitos_da_cidadania_ESTAGIO_reais` | double | Direitos da Cidadania |
| `urbanismo_ESTAGIO_reais` | double | Urbanismo |
| `habitacao_ESTAGIO_reais` | double | Habitação |
| `saneamento_ESTAGIO_reais` | double | Saneamento |
| `gestao_ambiental_ESTAGIO_reais` | double | Gestão Ambiental |
| `ciencia_e_tecnologia_ESTAGIO_reais` | double | Ciência e Tecnologia |
| `agricultura_ESTAGIO_reais` | double | Agricultura |
| `organizacao_agraria_ESTAGIO_reais` | double | Organização Agrária |
| `industria_ESTAGIO_reais` | double | Indústria |
| `comercio_e_servicos_ESTAGIO_reais` | double | Comércio e Serviços |
| `comunicacoes_ESTAGIO_reais` | double | Comunicações |
| `energia_ESTAGIO_reais` | double | Energia |
| `transporte_ESTAGIO_reais` | double | Transporte |
| `desporto_e_lazer_ESTAGIO_reais` | double | Desporto e Lazer |
| `encargos_especiais_ESTAGIO_reais` | double | Encargos Especiais |
| `intraorcamentaria_ESTAGIO_reais` | double | Despesa intraorçamentária, que a origem não divide por função neste anexo |

**As fichas das sete bases** (`educacao.json`, `pib.json`, `agropecuaria.json`, `cnes.json`, `sim_sinasc.json`, `tse.json` e `siconfi.json`) dizem de onde veio cada número, as ressalvas e a supressão. Nelas, é estável o campo `arquivos`: para cada Parquet da base, com o caminho a partir da pasta dela, `linhas`, `bytes` e `sha256`. É por ele que se descobre que anos e tabelas existem. Os outros campos descrevem a coleta e podem mudar.

**A licença de `dados/siconfi/` é a [ODbL-1.0](https://opendatacommons.org/licenses/odbl/1-0/),** como a da origem, e só vale para essa pasta: quem adaptar a base e distribuir cita a fonte e usa a mesma licença. O aviso está em `licenca.txt`, em `siconfi.json` e nos metadados de cada Parquet.

**O que não muda:**
- O caminho, o formato (Parquet, JSON ou texto) e a chave de cada linha.
- O nome, o tipo, a unidade e o sentido de cada coluna e de cada campo listado acima. Uma mudança assim sai em caminho novo, nunca neste.
- Ausência é nula, nunca zero.
- Contagem oculta pela [regra de privacidade](privacidade-e-supressao.md#onde-a-regra-se-aplica) também é nula, em educação, óbitos e nascidos vivos. O arquivo não diz quais são de 1 a 4 e quais só as protegem.

**O que pode mudar sem aviso:**
- **Colunas e campos novos.** Leia pelo nome, não pela posição.
- **Linhas e arquivos novos**, com o ano ou a eleição que a origem publicar, ou um município novo na DTB. Nos leitos, a competência do ano aberto é trocada pela mais recente.
- **Valores**, quando a origem revisa um número ou uma prefeitura retifica a declaração. No Censo Escolar e nos óbitos e nascidos vivos, não: o ano publicado fica como está, ainda que a origem o reveja, para que a diferença entre duas versões não entregue uma contagem de 1 a 4.
- **Uma tabela do Censo Escolar pode faltar num ano**, se não passar no critério de publicação. O motivo fica em `educacao.json`.
- **A ordem das linhas e a compressão.** Hoje o arquivo não é comprimido por dentro, e o host manda em gzip.

**Disponibilidade.** Os arquivos são refeitos toda semana, menos os das finanças municipais, que vêm de uma [coleta mensal](ci-e-historico.md#release-mensal-do-siconfi). A série por ano e as sete bases são [isoladas](ci-e-historico.md#falha-isolada-por-base): se a fonte de uma falhar, ficam os arquivos anteriores dela; se eles também não puderem ser conferidos, ela sai do site, e os caminhos dela respondem 404 até uma publicação seguinte. Os arquivos de `dados/consulta/` acompanham a publicação de suas bases, como PIB, agropecuária, educação, CNES e eleições. O SHA-256 de cada arquivo está em [`manifesto/publicado.json`](../../manifesto/publicado.json), e o das séries de `dados/consulta/`, na ficha de cada uma. O host aceita pedidos de outros sites (`Access-Control-Allow-Origin: *`) e guarda cópia por 10 minutos, conferido em 24/12/2026.

**Só entra nesta lista o que o catálogo manda publicar.** SIH, emprego formal, saneamento, segurança pública e meio ambiente estão com `publicacao: {site: false}`: os caminhos previstos para eles não existem no site e não são contrato. Cada um entra aqui quando for ligado, com as colunas dele. `dados/municipios.json` alimenta a busca do site e pode mudar. Um teste ([`tests/test_dados_abertos.py`](../../tests/test_dados_abertos.py)) compara estas tabelas com os arquivos que o build grava.

### Por que leitor em JavaScript, e não motor

Com cruzamentos pré-calculados, a tela só precisa filtrar um arquivo por município e desenhar. Não há junção livre nem agregação nova, porque somar sobre células ocultas é justamente o que não pode acontecer.

**Formato: Parquet sem compressão, com o gzip do host, e leitor sem descompressor.** Medido com a maior tabela testada (residência x trimestre x capítulo, SP):

| | Sem compressão + leitor leve | zstd + leitor com descompressor |
|---|---:|---:|
| Código do leitor, com gzip | 18,6 KB | 94,7 KB |
| Arquivo em transferência, com gzip | 268,6 KB | 259,9 KB |
| Primeira carga: código + arquivo | 287 KB | 355 KB |
| Tempo em 4G lento, CPU 4x | 2,2 s | 2,6 s |
| Pico de memória | 87 a 90 MB | 91 a 95 MB |
| Publicado por ano (15 tabelas, por UF) | 22,9 MB | 11,6 MB |
| Maior arquivo por UF e ano | 488 KB (280 KB com gzip) | 279 KB |
| Igual ao motor | 12 de 12 tabelas inteiras, nos 3 navegadores | 72 de 72 comparações, mais 24 em Firefox e 24 em WebKit |

O preço é ocupar o dobro no site, o que cabe no orçamento. O risco é depender do gzip do host: o GitHub Pages comprimiu `.parquet` nos arquivos testados, e o site deste projeto confirmou em 07/11/2026: o `populacao.parquet` sem compressão, de 225.932 bytes, saiu com 116.787 em gzip nos três navegadores e no teste do CI. Se deixar de comprimir, o formato é um parâmetro do build, e basta voltar ao zstd.

**O motor (DuckDB-WASM) fica fora da v1.** Só volta se uma função concreta provar que precisa dele, por exemplo análise em várias tabelas que o leitor não consiga fazer em tempo razoável. Nesse caso: carregamento sob demanda, só naquela função, vindo do jsDelivr (6,2 a 7,1 MB com brotli, conforme a CDN que atende) em vez do site, porque o arquivo de 35,9 MB passa do limite de 25 MiB por arquivo. O teste de aceitação é o mesmo: dados iguais aos do leitor e tempo medido em 4G lento.

### Hospedagem: GitHub Pages

Limites confirmados na documentação oficial em 07/11/2026: site publicado de até 1 GB, 100 GB por mês de banda (limite flexível), deploy com timeout de 10 minutos, e proibição de uso como hospedagem de negócio. O Cloudflare Pages tem 25 MiB por arquivo e 20.000 arquivos no plano gratuito, sem limite de banda declarado na página.

O que decidiu foi o comportamento medido em navegador real:

| Teste com `Range` | GitHub Pages | Cloudflare Pages |
|---|---|---|
| Chrome 157, Firefox 159, WebKit 27.2 | `206`, bytes crus, tamanho real em `Content-Range` | `200`, arquivo inteiro |
| Amostras | 2 arquivos e 1 Parquet (leitor e motor) nos 3 navegadores | 1 arquivo nos 3 navegadores, mais 3 arquivos `.js` testados fora do navegador, de 4 sites |
| `HEAD` | Devolve o tamanho **comprimido** | Sem `Content-Length` |

O Cloudflare não documenta isso de forma oficial na página de limites; um relato no repositório das ferramentas dele descreve o mesmo. Como o leitor padrão baixa o arquivo inteiro, a escolha não depende mais de `Range`, e outro host continua possível. **Confirmado no deploy próprio em 07/11/2026**, com o Parquet do IBGE, em Chrome 157, Firefox 159 e WebKit 27.2: `206` com bytes crus e `Content-Range` sobre o tamanho real (225.932), também no rodapé do arquivo; `HEAD` com o tamanho do gzip (116.787); e o leitor leu as 5.571 linhas sem divergência da coleta. Fora do navegador há uma diferença: pedindo `Range` com `Accept-Encoding: gzip`, o teste do CI, em Python, recebeu `206` com uma fatia do gzip e `Content-Range` sobre o tamanho comprimido. O Firefox manda `Range` com `gzip, deflate, br, zstd` e recebe bytes crus; o WebKit manda `identity`. Os cabeçalhos de cada pedido estão em [`site_publicado_navegadores.json`](../medicoes/resultados/site_publicado_navegadores.json).

**Cloudflare na frente do GitHub Pages não deve ser usado com `Range`:** em `shell.duckdb.org`, que tem essa montagem, a leitura parcial falha com `No magic bytes found`, porque o tamanho informado é o do gzip em cache.

As medições de 07/11/2026 no site próprio foram feitas no endereço anterior à renomeação, descrita a seguir. O Parquet não mudou de conteúdo, e o CI refez gzip, `Range`, `HEAD` e leitor no endereço novo em 08/11/2026, com o mesmo resultado; nos navegadores, o teste não foi refeito.

### Endereço e buscadores

**Endereço.** O repositório passou de `explorador-dados-publicos` para `explorador-de-dados-publicos` em 08/11/2026, e o site agora mora em https://matheuscavalcantef.github.io/explorador-de-dados-publicos/. O GitHub redireciona os links do repositório, mas não os do site de projeto. Medido às 03:23 UTC, depois da execução 42442355751 do `Publicar`: no endereço antigo, a página inicial, a de Santos e o sitemap responderam `404`, com a página padrão do GitHub; no novo, as três responderam `200`, e um caminho inexistente devolveu a página 404 do próprio site ([`endereco_e_buscadores.json`](../medicoes/resultados/endereco_e_buscadores.json)). Medições e manifestos anteriores guardam o endereço da época.

O endereço do site e o do repositório ficam só em `projeto.yaml`. Link canônico, Open Graph, JSON-LD, sitemap, links do rodapé, a página 404 e a identificação dos pedidos às fontes saem dali, e um teste falha se o endereço aparecer escrito em outro arquivo do pipeline, do site ou dos workflows. A conferência de hospedagem também falha se o deploy publicar em outro endereço.

**O que cada página leva:**
- Link canônico e Open Graph (`og:title`, `og:description`, `og:url`, `og:site_name`, `og:locale`), sem imagem.
- JSON-LD do schema.org, do tipo `Dataset`. A página de município descreve o próprio município (nome, UF e código IBGE em `spatialCoverage`) e tem uma parte por fonte: a DTB, a estimativa e o Censo, cada uma com órgão, citação, licença da base, período de referência, a tabela oficial em `isBasedOn` e o link exato do valor em `distribution`. Município sem dado numa fonte não ganha a parte dela. As páginas de UF e a inicial seguem o mesmo modelo; a inicial também aponta para o Parquet e a lista de municípios.
- A licença sai do catálogo. Nas três bases do IBGE, que não declaram licença, o JSON-LD diz "Licença não declarada na origem", em vez de inventar uma. O catálogo recusa base sem licença, e licença declarada sem endereço.
- O pipeline valida cada bloco antes de gravar (descrição de 50 a 5.000 caracteres, como pede o Google; licença, órgão, fonte oficial, período ISO 8601, link canônico) e não publica um inválido. Nomes com `<`, `>` ou `&` saem escapados dentro do `<script>`.
- A página 404 fica sem link canônico e sem JSON-LD. O host já responde `404`, então `meta robots` não é necessária, e nenhuma página usa.

**Sitemap.** Gerado pelo pipeline em `sitemap.xml`, com as 5.599 páginas: a inicial, as 27 UFs e os 5.571 municípios. O `lastmod` é a data em que a coleta viu pela primeira vez os valores que a página mostra, não a data da execução: toda página é refeita a cada semana, com a data da coleta no rodapé, mas só muda de fato quando um valor muda. Para isso, o manifesto passou a guardar, por fonte, `valores_desde`, e na estimativa também `periodo_desde`. Um município revisado pelo IBGE ganha a data da revisão; os outros, não. Na primeira execução com o registro, todas as páginas ficaram com 08/11/2026, 02:36 UTC, a coleta mais antiga do manifesto. No site publicado, o sitemap tem exatamente as páginas esperadas pela lista de municípios, e o JSON-LD de Santos passou no validador com os mesmos valores do Parquet.

**robots.txt.** O GitHub Pages serve um site de projeto numa subpasta do domínio `matheuscavalcantef.github.io`, e os buscadores só leem `robots.txt` na raiz do domínio, que pertence a um site de usuário, outro repositório. Por isso não há `robots.txt`; o sitemap é enviado direto no Search Console. Decidido em 08/11/2026: o repositório do site de usuário não será criado só para isso, porque o endereço antigo ficou um dia no ar e não foi indexado.

**Google Search Console.** O suporte ao arquivo de verificação está pronto: com o código em `google_search_console`, no `projeto.yaml`, o pipeline grava `google<código>.html` na raiz do site, com o conteúdo que o Google pede. Hoje não há código nem arquivo. A propriedade a cadastrar é a do prefixo de URL do site, e não a do domínio inteiro.

**Peso.** Com o JSON-LD, o site passou de 31,9 MB para 58,1 MB (5.608 arquivos, no build local de 08/11/2026). A página de município foi de 5,6 KB para 10,1 KB de mediana, 3,7 KB deles de JSON-LD. Servida em gzip, a mediana de 25 páginas sorteadas pelo hash do código foi de 3,0 KB; antes, 2,1 KB, noutra amostra de 25. O sitemap tem 817 KB, ou 22,8 KB em gzip.

### Carregamento

**Peso em transferência:** leitor sem descompressor, 18,6 KB com gzip; leitor com descompressor, 94,7 KB; motor, 8,4 MB (8,1 MB do `.wasm` e 241 KB de JavaScript, com 35,9 MB brutos no `.wasm`).

**Dados iguais.** O leitor com zstd devolveu exatamente o mesmo que o motor em 72 de 72 comparações (4 tabelas, 6 municípios, 3 modos), inclusive os 146.671 valores ocultos de uma tabela inteira, e os 24 casos repetidos em Firefox e WebKit também bateram. O leitor leve, no formato escolhido, bateu em 4 tabelas inteiras de SP nos 3 navegadores. No GitHub Pages real, leu um Parquet público inteiro (231.083 linhas) e, por `Range`, o rodapé e as primeiras 1.000 linhas, com o mesmo resultado nos três navegadores.

**O motor não usa `Range` por padrão.** Sem configuração, baixa o arquivo inteiro. Com `forceFullHTTPReads: false`, o GitHub Pages direto entregou **17.934 bytes em vez de 800.249** para a mesma contagem. É mais um motivo para não depender dele.

**Tempos medidos.** Mediana de 3 execuções, sem cache salvo nas linhas de volta. Os arquivos são de residência x trimestre x capítulo, a maior tabela testada.

**Limite da emulação:** nada disso rodou em celular ou no site real. É Chrome em desktop com tela de celular (390 × 844), um servidor local que imita o comportamento medido no GitHub Pages, banda limitada no servidor, e CPU limitada por Job Object do Windows. A limitação de CPU das ferramentas do navegador não alcança workers: a 4x, a thread principal ficou 4,5 vezes mais lenta e o worker não mudou; com Job Object, os dois ficam 3,9 vezes mais lentos a 4x, e 5,9 vezes a 6x. O teto é pessimista quando motor e tela trabalham juntos, porque um celular real tem mais de um núcleo. O antivírus da máquina altera o tráfego do Chrome e não foi desligado. Cada pico de memória inclui cerca de 80 MB da página vazia.

| Cenário | Transferido | Desktop, sem limite | 4G bom (9 Mbps), CPU 4x | 4G lento (1,6 Mbps), CPU 4x | 4G lento, CPU 6x | Pico de memória |
|---|---:|---:|---:|---:|---:|---:|
| JSON do município (Bertioga) | 5,5 KB | 0,15 s | 0,09 s | 0,20 s | 0,20 s | 85 a 88 MB |
| JSON do município (São Paulo) | 7,8 KB | 0,06 s | 0,09 s | 0,21 s | 0,21 s | 86 a 91 MB |
| **Leitor leve + arquivo da UF sem compressão (padrão)** | 287 KB | 0,10 s | 0,56 s | **2,2 s** | **2,2 s** | 87 a 90 MB |
| Leitor com zstd + arquivo da UF | 355 KB | 0,08 s | 0,61 s | 2,6 s | 2,6 s | 91 a 95 MB |
| Leitor com zstd, outra cidade no mesmo arquivo | 0 | 0,02 s | 0,03 s | 0,03 s | 0,03 s | 103 a 108 MB |
| Leitor com zstd + leitura parcial, arquivo do Brasil | 430 KB | 0,10 s | 0,77 s | 3,3 s | 3,4 s | 99 MB |
| Leitor com zstd + ranking nacional (arquivo de 0,77 MB) | 864 KB | 0,22 s | 1,6 s | 6,5 s | 7,6 s | 145 a 147 MB |
| Motor, primeira carga, sem consulta | 8,4 MB (3 arquivos, `200`) | 0,6 s | 11,5 s | **54,9 s** | **56,2 s** | 248 a 323 MB |
| Motor, consulta com `Range`, arquivo do Brasil | 108 KB | 0,55 s | 1,6 s | 2,7 s | 3,3 s | 290 a 323 MB |
| Motor, outra cidade, arquivo do Brasil | 98 KB | 0,02 s | 0,41 s | 1,2 s | 1,3 s | 290 a 323 MB |
| Motor, consulta, arquivo da UF inteiro | 260 KB | 0,57 s | 1,7 s | 3,2 s | 3,8 s | 293 a 323 MB |
| Motor, volta com cache válido | 0, sem pedidos | não medido | 2,6 s | 3,2 s | 4,4 s | não medido |
| Motor, volta revalidando o cache | 0 (3 arquivos, `304`) | não medido | 3,3 s | 3,3 s | 5,1 s | não medido |

As linhas de consulta do motor somam-se à primeira carga dele. O que isso decide:

- **A página de município não precisa de nada além do JSON.** Os dados chegam em 0,2 s no 4G lento. O número considera só os dados: o JavaScript e os gráficos do site ainda entram na conta.
- **Para o construtor, o leitor resolve.** Em 4G lento, 2,2 s e cerca de 90 MB, contra cerca de 58 s (primeira carga + consulta) e cerca de 295 MB do motor. Mesmo o pior caso medido, um ranking lendo o país inteiro, leva 6,5 s.
- **O gargalo do motor é a rede.** CPU 4x e 6x quase empatam na primeira carga.
- **`Range` não compensa a dependência.** Para o motor, lendo o arquivo do Brasil, poupa 0,5 s em relação a baixar o da UF inteiro; para o leitor, leva mais tempo que o arquivo da UF. Grupos de linhas menores também não ajudam: de 50 mil para 2 mil linhas, o arquivo cresce 27%, e a primeira consulta sobe de 108 KB para 176 KB.

**O cenário de volta foi refeito.** A primeira versão deste teste mostrava 53 s e 8,1 MB na visita repetida. Era defeito do teste, medido assim: no contexto anônimo que o Playwright usa por padrão, o `.wasm` volta com `200` em recarga, em navegação nova e em aba nova, porque esse cache em memória guardou arquivos de até 4 MB e não guardou os de 8 MB ou mais. Com perfil em disco, são 0 bytes nos 4 tipos de navegação, inclusive com o navegador reaberto. O efeito é real para quem usa janela anônima, que baixaria o motor inteiro a cada navegação; o arquivo de dados do leitor fica abaixo desse limite.
