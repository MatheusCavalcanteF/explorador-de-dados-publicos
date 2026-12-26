# Medições

Scripts e resultados por trás dos números de [`docs/plano.md`](../plano.md), coletados entre 06 e 08/11/2026. Não fazem parte do site nem do pipeline. Foram escritos para responder a perguntas pontuais, então cada um recebe caminhos pela linha de comando e não há um comando único que rode tudo.

## Dependências

Python: `duckdb`, `numpy`, `pandas`, `pyarrow`, `datasus-dbc`, `py7zr`, `openpyxl`, `pypdf`. Os scripts que leem `.dbc` também precisam de `dbf_reader.py`, do projeto [Dados-Hospitalares-SUS](https://github.com/MatheusCavalcanteF/datasus-etl-baixada-santista).

Node: `@duckdb/duckdb-wasm@1.33.1-dev57.0`, `playwright-core@1.65.0`, `hyparquet@1.32.0`, `hyparquet-compressors@1.1.3`, `esbuild@0.25.11`.

## Scripts

| Arquivo | Responde a |
|---|---|
| `scripts/suprimir.py` | Supressão primária, complementar e dedução em cadeia, usada pelos demais |
| `scripts/probe_sih_ftp.py`, `probe_sih_extra.py` | O que existe no FTP do SIH, datas de republicação, cópia local x FTP |
| `scripts/baixar_rd_brasil.py` | Coleta do SIH de 2025 nas 26 UFs fora SP, só com as colunas usadas |
| `scripts/medir_sih.py` | Tamanho, supressão por métrica e por família, e dedução entre tabelas. O argumento `sem-familia` mede sem a família |
| `scripts/rodar_sih_duas_vezes.sh`, `comparar_rodadas.py` | Se duas rodadas produzem as mesmas máscaras |
| `scripts/medir_obitos.py` | Óbitos: por categoria ou só no total anual |
| `scripts/medir_educacao.py` | Censo Escolar e IDEB: supressão e tamanho |
| `scripts/medir_educacao_versoes.py` | F1c: republicações simuladas do Censo Escolar 2024 contra a versão no ar (`--no-ar`), medindo diferenças reveladas sem proteção, células ocultas adicionais, critério de publicação e zero nos dois motores |
| `scripts/medir_pib.py` | F1c: o que a pasta oficial do PIB dos Municípios traz (edição, colunas, unidades, anos, municípios que faltam, vazios, negativos e a tolerância das somas), e a planilha conferida com a SIDRA, as Contas Regionais, o `.txt` da mesma edição e a edição anterior. Roda da raiz do repositório |
| `scripts/medir_cnes.py` | F5: o que o Cadastro Nacional de Estabelecimentos de Saúde publica em leitos e estabelecimentos (rotas, licença, colunas, competências, código de município de 6 dígitos, pessoa física no cadastro), com os números conferidos com os arquivos mensais do FTP do DATASUS e com o TabNet. Roda da raiz do repositório e precisa de `requirements-sih.txt`, para abrir os `.dbc`. A pasta de trabalho fica com nomes e contatos: nunca vai para o git |
| `scripts/medir_sim_sinasc.py` | F5: o que o SIM (óbitos) e o SINASC (nascidos vivos) publicam (rotas, licença, anos definitivos e preliminares, colunas, código de residência de 6 dígitos, residência ignorada, ocorrência em outro município), cada ano conferido com o TabNet, município a município, e quanto a supressão com k=5 esconde no total anual e em quatro recortes, com os dois motores de dedução. Roda da raiz do repositório e precisa de `requirements-sih.txt`. A pasta de trabalho fica com um registro por pessoa: nunca vai para o git, e deve ser apagada no fim |
| `scripts/medir_caged.py` | F6: o que o Novo CAGED publica (competências, datas, tamanhos, colunas, atraso das declarações fora do prazo e das exclusões, código de município), `MOV` + `FOR` − `EXC` conferido com a planilha do ministério em três edições, município a município e mês a mês, o erro de usar só `MOV`, quanto um ano fechado ainda muda, e quanto a supressão esconde no total e em cinco recortes, com os dois motores e três jeitos de mostrar o saldo. Roda da raiz do repositório, precisa de `requirements-sih.txt` e baixa 3,8 GB. Cada `.7z` tem registros individuais e só existe na memória; a pasta de trabalho guarda contagens sem supressão: nunca no git, e apague no fim |
| `scripts/medir_siconfi.py` | F6: o que o Siconfi publica nas contas anuais dos municípios (rotas, licença, ritmo e falhas da API, cobertura de 2024 e de 2025 inteiros e de 2013 a 2023 por amostra de 150), que somas fecham no centavo e quanto erra quem soma a lista inteira, onde há valor negativo ou receita zerada, quantas declarações são retificadas, os Parquets conferidos valor a valor por outra conta, e a comparação com a planilha da CAPAG, do próprio Tesouro, município a município. Roda da raiz do repositório, só com `requirements.txt`. Cada ano inteiro leva cerca de 93 minutos, no ritmo que a API pede, e a pasta de trabalho guarda as respostas, para não pedir duas vezes |
| `scripts/medir_sinisa.py` | F8: o que o SINISA publica de saneamento nos cinco módulos (edições, formatos, licença, falta de data e de ETag nos arquivos), como cada planilha marca quem respondeu, quem não respondeu, o que não se calcula e o que é zero, e que colunas trazem nome, CNPJ ou texto livre. Confere os totais com os dez relatórios oficiais em PDF, refaz o percentual de cada município e de cada estado a partir de outras planilhas da mesma edição e, com `--parquet`, compara o arquivo do pipeline valor a valor. Roda da raiz do repositório, só com `requirements.txt`, e baixa 180 MB. Das colunas de identificação, só lê o título. A pasta de trabalho guarda as planilhas: nunca vai para o git |
| `scripts/medir_tse.py` | F10: o que o TSE publica de resultados por município em 2022, 2024 e 2026 (licença, tamanhos, datas), se há tabela oficial entre o código dele e o do IBGE e quanto se acharia só pelo nome, se o arquivo nacional repete os estaduais, que contas fecham em cada zona, onde o arquivo por partido diverge do de detalhe e que números de partido mudam de sigla. Confere o detalhe com o arquivo por seção eleitoral, com o conjunto de comparecimento e abstenção, com os relatórios de totalização e com a lista de suplementares e, com `--parquet`, compara os arquivos do pipeline valor a valor. Roda da raiz do repositório, só com `requirements.txt`, e baixa 880 MB. Do arquivo por candidato, só lê códigos e quantidades. A pasta de trabalho guarda os arquivos da origem: nunca vai para o git |
| `scripts/medir_sinesp.py` | F11: o que o SINESP VDE publica de segurança pública por município, de 2015 a 2026 (planilhas, tamanhos, data em que foram geradas, licença), que eventos têm município e quais só têm UF, o que é vítima, ocorrência e peso, quanto UF e nome acham na lista do IBGE e quais são as exceções, o que significa a linha repetida, a sem município e a célula em branco. Confere os totais por UF com o Mapa da Segurança Pública 2026 e com o anuário da PRF, mede quanto a supressão com k=5 esconde em cada evento, por mês, por ano, em cinco anos e por sexo, com os dois motores de dedução, e, com `--conferir`, compara os Parquets do pipeline com uma leitura própria. Roda da raiz do repositório, precisa de `requirements-sih.txt` e baixa 298 MB. A pasta de trabalho guarda contagens de 1 a 4 por município: nunca no git |
| `scripts/medir_sim_sinasc_versoes.py` | F5: quanto custa esconder o que duas versões dos óbitos entregam por subtração, com o próprio pipeline e os dois motores: as duas versões oficiais de 2024 e republicações simuladas de 1 a 5.000 registros, contra o critério de publicação. Roda da raiz do repositório e precisa de `requirements-sih.txt`. Lê os registros na memória e não os grava |
| `scripts/medir_agropecuaria.py` | F4: o que as tabelas 5457 (PAM) e 3939 (PPM) do IBGE trazem (variáveis, unidades, anos, municípios que faltam, sinais no lugar do número, somas contra a UF e o Brasil, peso dos Parquets) e que rotas oficiais respondem, com os valores conferidos com a API da SIDRA, as planilhas da PAM 2016 e o Ipeadata. Roda da raiz do repositório |
| `scripts/medir_trava.py` | Trava de queda entre as versões de setembro e outubro de 2026, em SP, e subtração entre versões |
| `scripts/qualidade_sih.py` | Maturação por UF, qualidade dos códigos |
| `scripts/conferir_tabnet.py`, `conferir_tabnet2.py` | Comparação com o TabNet por competência; a segunda usa as 27 UFs na visão de residência e mede o que se perde lendo só o arquivo de SP |
| `scripts/conferir_tabnet_alta.py` | O eixo "Ano/mês atendimento" do TabNet: compara com a data de alta e a de internação |
| `scripts/conferir_tabnet_versao.py` | Se o TabNet já mostra a versão de outubro em Santo André, e o que diz a nota técnica |
| `scripts/particoes.py`, `tamanho_sem_compressao.py` | Tamanho por UF e formatos de compressão |
| `scripts/rg2000.py` | Arquivo com grupos de 2 mil linhas, para o teste de grupos |
| `scripts/gerar_json_municipios.py` | Estimativa do JSON por município com o conteúdo da v1 e 36 meses |
| `scripts/baixar_caged.py`, `medir_caged_2025.py` | Etapa 0: coleta do CAGED de 2025 e supressão por métrica. `medir_caged.py`, da F6, mede de novo com os três arquivos. Os cruzamentos usam só `MOV`; o saldo com `FOR` e `EXC` é só o total nacional |
| `scripts/conferir_fontes.py` | O que as fontes informam sobre si mesmas: listagens dos FTPs, datas do INEP e da SIDRA, listas de municípios e respostas do Siconfi |
| `scripts/conferir_hosts.py` | Tamanho do motor no pacote e no CDN, e `Range` no Cloudflare Pages fora do navegador |
| `scripts/conferir_caged_oficial.py` | Admissões, desligamentos e saldo de 2025 contra a divulgação do ministério |
| `scripts/medir_inep.py`, `medir_inep2.py` | Primeira leitura do Censo Escolar e do IDEB, conferência de MD5 |
| `scripts/medir_siconfi_amostra.py` | Etapa 0: cobertura do Siconfi em 60 municípios sorteados, a 1 consulta por segundo. `medir_siconfi.py`, da F6, mede de novo com todos |
| `scripts/testar_inep_conexao.py` | Taxa de falha de conexão no INEP e em outras fontes |
| `scripts/diagnosticar_inep.py`, `scripts/inep_openssl_curl.sh` | F1c, 20/11/2026: em que passo a conexão com o INEP cai e por quê. Cada variação de TLS numa conexão nova (1.2, 1.3, uma cifra, sem SNI, SNI de outro host, só X25519, com verificação), o ClientHello padrão repetido com pausas crescentes, outros hosts do INEP e controles, HEAD e primeiro KB de cada arquivo por https e http, as páginas oficiais e os catálogos, e o download completo só para o hash (os blocos passam pelo SHA-256 e são descartados). Rodam iguais numa máquina local e no runner (workflow `Alcance das fontes`, opção `inep_tls`). Com `ENUMERAR_CIFRAS=1`, o script do openssl testa cada cifra de TLS 1.2, uma por conexão; isso só rodou na máquina local |
| `scripts/reduzir_inep.py` | Junta as duas máquinas e uma segunda execução do workflow (opção `inep`), compara os hashes e resume a captura de cabeçalhos do runner por conexão (TTL do SYN-ACK e do reset) |
| `scripts/reduzir_inep_medicao.py` | F1c, rota 1: reduz os artefatos do workflow `INEP (medição)` (tempos de cada passo pela API, tentativas da consulta, download, contrato e cache de cada arquivo, memória, a cadeia verificada e os SHA-256) e, com `--alcance`, o INEP de execuções leves do `Alcance das fontes`. Compara os SHA-256 entre as execuções e com os de uma coleta local |
| `scripts/limitar_cpu.py` | Teto de CPU por Job Object do Windows |
| `scripts/conferir_endereco.py` | Depois da renomeação do repositório: o endereço antigo do site dá 404 e o novo responde; o sitemap publicado tem exatamente as páginas esperadas; o JSON-LD de Santos passa no validador do pipeline e bate com o Parquet; peso servido de 25 páginas. Roda da raiz do repositório |
| `scripts/conferir_tabnet_f1b.py` | F1b: o Parquet mínimo do pipeline contra o TabNet, em dois municípios por região, por competência e por data de internação. Valores de 1 a 4 não são gravados |
| `scripts/medir_versoes_f1b.py` | F1b: dedução entre duas versões publicadas (o par real de SP e pares simulados de processamento tardio, nas 27 UFs) e o efeito de arredondar os meses preliminares |
| `scripts/medir_trava_f1b.py` | F1b: a trava de queda do pipeline no par real de SP, por mês da alta, e o total por UF e competência |
| `scripts/medir_versoes_transicao.py` | F1b, com a regra decidida: versões atacadas juntas, na transição em que um mês ou o ano fecha e em três versões seguidas, com e sem a herança do padrão dos períodos fechados |
| `scripts/simular_ciclo_sih.py` | F1b: o ciclo de publicação pelo próprio pipeline, nas 27 UFs: primeira publicação, Release baixada e conferida, versão seguinte com a versão no ar, e versões com um ano reprovado (sem a herança, sem o reforço), conferindo que só o ano aprovado tem partição. Registro de 10/11/2026, antes da superfície: não roda com o pipeline atual |
| `scripts/medir_motor_lp.py` | F1b, com a superfície: duas versões do pipeline nas 27 UFs (a segunda com a superfície da primeira como versão no ar) e o tempo dos dois motores do ataque conjunto numa versão sozinha e nas duas juntas |
| `scripts/reduzir_sih_runner_ciclo.py` | F1b: reduz o artefato do workflow `SIH (medição)` com `ciclo` (três versões no runner, com e sem reaproveitamento dos anos fechados) ou com `regras` (a versão seguinte depois de uma mudança de regra) ao que o plano cita |
| `scripts/regra_na_medicao.py` | F1b: muda regras de `bases.sih` numa cópia do catálogo, para o workflow `SIH (medição)` medir a versão seguinte depois de uma mudança de regra. O catálogo versionado não muda, e `publicacao` não pode ser mudada |
| `scripts/medir_mudanca_tardia.py` | F1b: quanto um mês ainda muda depois de 6, 9 e 12 meses, por UF, depois do fechamento (listagem do FTP) e depois do próprio mês (processamento tardio e o par real de SP) |
| `scripts/medir_populacao_serie.py` | População por município e ano na SIDRA (tabela 6579): que anos a tabela tem, quantos municípios têm número em cada um, os sinais de ausência, se a soma dos municípios bate com o total do Brasil e quanto cada município muda de um ano para o seguinte. Roda da raiz do repositório |
| `scripts/conferir_populacao_serie.py` | A série coletada pelo pipeline contra a SIDRA pedida por município e contra as planilhas de estimativas do FTP do IBGE. Roda da raiz do repositório |
| `scripts/conferir_quebra_2018.py` | A causa da mudança de patamar da população estimada entre 2017 e 2018 em documentos do IBGE: as notas das estimativas de 2017 e 2018 publicadas no Diário Oficial e o esclarecimento da Diretoria de Pesquisas de 2021, lidos inteiros com `pypdf`, e quantas UFs e municípios caem de 2017 para 2018 na SIDRA. Roda da raiz do repositório |
| `scripts/resumo.py`, `resumo_carga.py` | Tabelas-resumo dos agregados e do carregamento |
| `scripts/derivar_numeros.py` | Números do plano que são contas sobre outros resultados, com origem e cálculo |
| `scripts/verificar_resultados.py` | Caminhos da máquina em `docs/` e contagens abaixo de 5 por município nos resultados. O que é próprio da máquina vem por `--termo-local`, nunca fica no código: `verificar_resultados.py <resultados> <municipios.json> --texto docs --termo-local <usuário>` |

## Carregamento no navegador

Preparação, numa cópia de `carregamento/` fora do repositório. Os bundles saem idênticos aos medidos só com o `package.json` entregue, que fixa as versões e `"type": "module"`:

```sh
npm install
mkdir -p site/duckdb
cp node_modules/@duckdb/duckdb-wasm/dist/duckdb-eh.wasm node_modules/@duckdb/duckdb-wasm/dist/duckdb-browser-eh.worker.js site/duckdb/
for par in entrada:app entrada_teste_real:app_teste entrada_hyp:hyp entrada_hyp_leve:hyp_leve entrada_hyp_meta:hyp_meta; do
  npx esbuild "${par%%:*}.js" --bundle --format=esm --target=es2020 --minify --outfile="site/${par##*:}.js"
done
node servidor.mjs site 8931
```

`teste_real3.mjs` e `teste_real4.mjs` usam `site/app_teste.js`, gerado de `entrada_teste_real.js`: é a entrada do motor mais o registro de arquivo por URL. Esses dois, `range_real.mjs` e `calibra2.mjs` não precisam de dados locais.

`testar_site_publicado.mjs` só usa `playwright-core` e `hyparquet`, e lê o `ibge.json` e o `site/dados/ibge/populacao.parquet` do artefato `coleta` da execução do `Publicar` que gerou o site em teste.

Os testes de tempo e de igualdade precisam dos dados no site. A partir dos Parquet de `medir_sih.py`, `particoes.py` e `tamanho_sem_compressao.py` gravam em `site/dados/`, e `rg2000.py` gera o arquivo com grupos de 2 mil linhas. `gerar_json_municipios.py` grava em `site/json/`. Os argumentos estão no início de cada script. Fora o `app_teste.js`, os bundles desta preparação são idênticos aos usados nas medições; a pasta limpa não refez a bateria de tempos, que continua em `carga.json`.

| Arquivo | Responde a |
|---|---|
| `carregamento/range_real.mjs` | `Range` em Chrome, Firefox e WebKit reais, contra GitHub Pages e Cloudflare Pages |
| `carregamento/teste_real3.mjs`, `teste_real4.mjs` | DuckDB-WASM contra Parquet em host real, com o tráfego do worker |
| `carregamento/testar_leitor.mjs` | Se o leitor em JavaScript devolve o mesmo que o motor, linha a linha, nos três navegadores |
| `carregamento/testar_formato.mjs` | O mesmo, com o leitor leve e o Parquet sem compressão, em tabelas inteiras |
| `carregamento/testar_host_real.mjs` | Leitor no GitHub Pages real, na mesma origem do arquivo |
| `carregamento/testar_site_publicado.mjs` | O site deste projeto, depois de publicado: página, gzip, `Range`, `HEAD` e leitor, nos três navegadores, comparados com o build e a coleta |
| `carregamento/calibra2.mjs` | Se a limitação de CPU alcança a thread principal e o worker, pelas ferramentas do navegador e por Job Object |
| `carregamento/servidor.mjs` | Servidor local que reproduz o comportamento medido no GitHub Pages e limita a banda |
| `carregamento/medir_carga.mjs` | A bateria de tempos e bytes |
| `carregamento/medir_cache.mjs` | Por que a visita repetida baixava o motor de novo: contexto, tipo de navegação, status HTTP e limite de tamanho |
| `carregamento/medir_repeticao.mjs` | Visita repetida com perfil em disco, revalidação e tamanho do grupo de linhas |

## Resultados

`resultados/` traz os números agregados de cada medição, em JSON. Nenhum arquivo traz linha por pessoa ou internação, nem caminho local, e os valores por município citados têm pelo menos 100 internações. Html, binários e Parquet ficam de fora.

| Arquivo | Conteúdo |
|---|---|
| `sih_agregados.json`, `sih_sem_familia.json` | Cada cruzamento, com e sem a supressão por família, e o teste de dedução |
| `obitos_opcoes.json` | As duas opções de óbitos |
| `caged_agregados.json`, `educacao.json` | Cruzamentos do CAGED e da educação |
| `trava_versoes.json` | Pares acionados, alarmes falsos e subtração entre versões |
| `sih_regras.json` | Maturação por UF, qualidade dos códigos, revisão entre versões |
| `conferencia_tabnet_resumo.json` | Placar da comparação com o TabNet por competência, e as diferenças da capital |
| `conferencia_tabnet_alta.json` | Eixo "atendimento" x data de alta e de internação: quantos meses batem e os totais de cada comparação, sem valores por mês |
| `conferencia_tabnet_versao.json` | Santo André no TabNet por competência, e o trecho da nota técnica |
| `conferencia_caged_oficial.json` | Admissões, desligamentos e saldo de 2025 contra a apresentação do ministério, e a divergência do sumário executivo |
| `particoes.json`, `json_municipios.json` | Tamanhos por UF, formatos e estimativa do JSON |
| `carga.json`, `carga_repeticao.json`, `cache_causa.json` | Tempos, bytes, status HTTP e causa do cenário de cache |
| `leitor_x_motor.json`, `formato_x_motor.json`, `leitor_host_real.json` | Igualdade entre leitor e motor, nos dois formatos, e leitor em host real |
| `siconfi_amostra.json`, `conexao_fontes.json` | Cobertura do Siconfi e falhas de conexão |
| `rd_brasil_coleta.json`, `caged_coleta.json` | Arquivos baixados, com tamanho |
| `sih_perda_so_uf.json` | O que se perde na visão de residência ao ler só o arquivo de SP, com população, período e cálculo |
| `fontes.json`, `hosts.json` | Saída de `conferir_fontes.py` e `conferir_hosts.py` |
| `calibracao_cpu.json` | Quanto cada forma de limitar a CPU desacelera a thread principal e o worker |
| `site_publicado_navegadores.json` | Saída de `testar_site_publicado.mjs` sobre a execução 42439217829 do `Publicar`, com os cabeçalhos de cada pedido |
| `endereco_e_buscadores.json` | Saída de `conferir_endereco.py` sobre a execução 42442355751 do `Publicar`, a primeira no endereço novo |
| `alcance_roteiro_local.json` | `diagnostico.executar(diagnostico.ROTEIRO)` numa máquina local, em 08/11/2026: as rotas das fontes do roteiro depois da v1, só com tamanho e hash de cada corpo |
| `inep_runner_coleta.json` | Saída de `reduzir_inep_medicao.py`, de 20/11/2026: as execuções 44788399385 (cache vazio) e 44789302447 (seguinte, com acerto do cache) do `INEP (medição)` e a execução leve 44789582772 do `Alcance das fontes`. Só tempos, tentativas, memória, tamanhos, SHA-256 e contagens do contrato (linhas, municípios, total nacional de matrículas) |
| `educacao_f1c.json` | Saída de `python -m pipeline.educacao construir`, de 23/12/2026, com os 9 arquivos do INEP: por ano, a soma das etapas contra o total, o que ficou oculto, o teste de dedução com os dois motores e o SHA-256 de cada fonte e de cada partição |
| `educacao_versoes_f1c.json` | Saída de `medir_educacao_versoes.py`, de 23/12/2026: 9 republicações simuladas do Censo 2024 (10, 50 e 200 escolas alteradas em 1 a 4 × 3 sementes), com diferenças reveladas sem proteção, células ocultas adicionais, critério de publicação, tempos e zero nos dois motores |
| `pib_municipios.json` | Saída de `medir_pib.py`, de 24/12/2026: a edição 2022–2023 e os arquivos lidos, com SHA-256; o cabeçalho e as notas da planilha; por ano, contagens por coluna, soma do Brasil, população implícita e a diferença para as Contas Regionais; as comparações com a SIDRA e com a edição de 2021. Sem valor por município |
| `cnes.json` | Saída de `medir_cnes.py`, de 25/12/2026: as rotas e o que cada uma entrega; os metadados do OpenDataSUS; as 23 competências de leitos com código de município; o cadastro de 24/12/2026, com a contagem por tipo e por situação; quantos registros são de pessoa física, só no total do país; e as comparações com o FTP do DATASUS e com o TabNet. De município, só o código ou o nome dos que faltam |
| `sim_sinasc.json` | Saída de `medir_sim_sinasc.py`, de 25/12/2026: por sistema, os metadados do OpenDataSUS, o que há no S3 e em cada pasta do FTP; por ano, de 2016 a 2026, o SHA-256 do arquivo, os registros do país, as residências ignoradas, os meses e os municípios sem registro; a comparação com o TabNet; e, por ano fechado, quantas células a supressão esconde no total e nos recortes, com o resultado dos dois motores. Nenhum registro individual; de município, só o código dos que não têm nenhum. Contagem de pessoas de 1 a 4 sai nula, e quantas ocultas são pequenas não é dito |
| `caged.json` | Saída de `medir_caged.py`, de 25/12/2026: por arquivo do FTP, tamanho, data, registros e SHA-256; as colunas; o atraso de `FOR` e `EXC`; a comparação com três edições da planilha do ministério e os totais do país por ano; só `MOV` contra os três arquivos; cada ano no corte dele; e, por ano, o que a supressão esconde no total e nos recortes, com o resultado dos dois motores. Nenhum registro individual; de município, só o código dos que não têm nenhuma movimentação. Contagem de pessoas de 1 a 4 sai nula |
| `siconfi.json` | Saída de `medir_siconfi.py`, de 26/12/2026: as rotas e o que cada uma entrega; 13.720 pedidos à API, com tempos e tamanhos; por ano, quem declarou e quem não, as somas conferidas, os valores negativos e as receitas zeradas; os Parquets contra a conta independente; a comparação com a planilha da CAPAG de 31/08/2026, com o SHA-256 dela; e as retificações em 400 municípios sorteados. São contas públicas, sem dado de pessoa. De município, só o código e, nos dez extremos de cada ano, a receita por habitante |
| `sinisa.json` | Saída de `medir_sinisa.py`, de 26/12/2026: as páginas das três edições e os 14 arquivos, com SHA-256; por ano e módulo, quem respondeu, por UF, e a diferença para o relatório oficial; por indicador, zeros, extremos, o que vem no lugar do número e quem passa de 100%; os percentuais refeitos por município e por estado; o que a gestão municipal diz de quem não está em água e esgoto; os títulos das colunas de identificação; e a comparação com o Parquet. De município, só o código dos dois com mais de 100% das vias pavimentadas |
| `tse.json` | Saída de `medir_tse.py`, de 26/12/2026: os metadados dos quatro conjuntos; a tabela de códigos contra a DTB, com os 12 nomes diferentes; por ano, as eleições, turnos e cargos com os totais do país, as contas que fecham e as que não fecham, as zonas em que faltam votos por partido, as comparações com as outras publicações e com os Parquets; as siglas por número de partido; e o SHA-256 de cada arquivo. Nenhum nome de candidato. De município, só o código dos que têm votos por partido a menos |
| `sinesp.json` | Saída de `medir_sinesp.py`, de 26/12/2026: a página e as doze planilhas, com SHA-256; os 31 eventos e o que cada um conta; a correspondência com a lista do IBGE, com as seis exceções; por evento e ano, o total do país, o que veio sem município e o que veio em branco; a comparação por UF com o Mapa e com a PRF; quanto cada recorte esconde e se passa; e os Parquets contra a segunda leitura. Nenhum número de município. Contagem de 1 a 4 de UF ou do país sai nula, e da diferença desse tamanho numa UF só se diz que existe |
| `sim_sinasc_versoes.json` | Saída de `medir_sim_sinasc_versoes.py`, de 25/12/2026: no caso real e em 18 simulados, quantas diferenças de 1 a 4 sairiam sem a comparação, quantos municípios e quanto dos óbitos ficam ocultos com ela, se cabe no critério, o resultado dos dois motores e o tempo. Só contagens do país |
| `agropecuaria_pam_ppm.json` | Saída de `medir_agropecuaria.py`, de 24/12/2026: as rotas oficiais e até que ano cada uma vai; as variáveis, unidades e datas de modificação; por ano, os municípios que faltam, a contagem de sinais e a diferença das somas; a escolha dos produtos pelo valor de 2025; o tamanho dos Parquets; e as comparações com as outras três fontes. De município, só o código dos que faltam e as quatro células em que a parte passa do total do rebanho |
| `inep_tls_e_rotas.json` | Saída de `reduzir_inep.py`, de 20/11/2026: por máquina, cada variação de TLS, a sequência, os hosts vizinhos, as rotas https e http de cada arquivo e as páginas oficiais; os hashes do download completo nas duas máquinas; as tabelas do openssl e do curl (na local, também as cifras); a segunda execução (44780896235), com o diagnóstico do pipeline para o INEP; e, no runner, o resumo da captura por conexão. Sem corpo de resposta, sem IP interno do runner e sem dado dos microdados |
| `conferencia_tabnet_f1b.json` | Saída de `conferir_tabnet_f1b.py`: 160 comparações por competência e 20 por data de internação, nas 5 regiões. O bloco por competência foi regravado em colunas e linhas, com nome e região num mapa por código, sem mudar os valores; diferenças de 1 a 4 entre as fontes saem sem os dois valores |
| `conferencia_tabnet_f1b_capital.json` | O que foi testado para achar a diferença da capital de SP, sem atributos das AIHs envolvidas |
| `versoes_f1b.json` | Saída de `medir_versoes_f1b.py`: diferenças exatas de 1 a 4 entre versões, por política, e o erro do arredondamento |
| `trava_f1b.json` | Saída de `medir_trava_f1b.py` |
| `versoes_transicao_f1b.json` | Saída de `medir_versoes_transicao.py`: teste de cada versão, das versões juntas e diferenças de 1 a 4 por par; os grupos sem herança em `sem_heranca` |
| `ciclo_publicacao_f1b.json` | Saída de `simular_ciclo_sih.py`: por cenário e ano, o teste, o ataque conjunto por tabela, se a partição foi gravada e se confere com a situação |
| `motor_lp_f1b.json` | Saída de `medir_motor_lp.py`: por versão, tempos, tamanho da superfície e o ataque conjunto do pipeline; por medida, o tamanho do problema e, por motor, tempo, contagens reveladas e o trabalho da programação linear. Só contagens e tempos |
| `mudanca_tardia_f1b.json` | Saída de `medir_mudanca_tardia.py`. Percentuais com uma casa; resto ou variação de 1 a 4 sai nulo |
| `sih_local_f1b.json` | Resumo da execução local do pipeline com as regras decididas (teste por ano, critério, o que não foi publicado e por quê) e o peso das páginas do build local com o SIH |
| `particoes_f1b.json` | Tamanho das partições do SIH por ano, com só as métricas do catálogo em cada cruzamento e com dias e valor em todos |
| `sih_runner_*.json` | Medições do workflow `SIH (medição)` no runner, reduzidas ao que o plano cita: tempos, disco, memória, tamanho das partições e, por ano, o teste de dedução (no Brasil, também a supressão por cruzamento) |
| `sih_runner_ciclo.json` | Saída de `reduzir_sih_runner_ciclo.py` sobre o artefato do mesmo workflow com `ciclo`: por fase (primeira publicação, a seguinte com e sem reaproveitamento), tempo, memória, disco, coleta, o plano de reaproveitamento e, por ano, as rodadas do teste de dedução e o ataque conjunto de cada motor e medida |
| `sih_runner_regra.json` | Saída do mesmo script sobre o artefato do workflow com `regras` (execução 43163359488): a primeira publicação e três versões seguintes, cada uma depois de uma mudança de regra feita só na medição (k de 5 para 6, detalhe nos seis anos, k de 5 para 4). Por fase, tempo, memória, disco e coleta; por ano, as contagens reveladas e as células ocultas de cada rodada do teste de dedução, a tabela em que ficaram as reveladas, o que foi herdado da versão no ar e o ataque conjunto de cada motor. Só contagens de células e tempos |
| `populacao_serie.json` | Saída de `medir_populacao_serie.py`, de 15/11/2026: por ano, linhas, municípios com número, sinais de ausência, soma dos municípios e total do Brasil; por passagem entre anos, quantos municípios mudam mais de 1%, 2%, 5%, 10% e 20% ao ano e quantos caem. Sem valor por município |
| `quebra_2018.json` | Saída de `conferir_quebra_2018.py`, de 16/11/2026: para cada documento, URL, tamanho, SHA-256 e se cada trecho citado está no texto (todos estão); os totais das 27 UFs em 2017 e 2018, que o IBGE publica; 9 UFs e 2.934 dos 5.570 municípios com estimativa menor em 2018. Sem valor por município |
| `conferencia_populacao_serie.json` | Saída de `conferir_populacao_serie.py`, de 15/11/2026: 30 municípios sorteados com semente fixa, com todos os anos, e as planilhas de 2018, 2021, 2024 e 2025, com todos os municípios. Só contagens e os códigos dos municípios que diferem |
| `derivados.json` | Somas e percentuais citados no plano, com origem e cálculo |
| `range_hosts.json`, `motor_host_real.json`, `motor_host_real_consultas.json` | `Range` nos 3 navegadores, e o motor em host real, com e sem leitura parcial |

## Levantamento do roteiro

[`roteiro/`](roteiro/README.md) traz o catálogo das fontes do roteiro depois da v1, consultadas em 07/11/2026 numa máquina local, com a data, o método, o que ficou de fora e os hashes dos originais.

## Limites destas medições

- Nenhum deploy próprio foi feito: a leitura em host real usou arquivos públicos de terceiros, e os tempos usam um servidor local que imita o GitHub Pages.
- "Celular" é emulação em desktop: viewport, banda e CPU limitadas. Não houve teste em aparelho físico nem em Safari no iOS.
- O antivírus desta máquina altera o tráfego do Chrome, injetando script e cabeçalho de segurança nas páginas. Ele não foi desligado, e parte dos resultados passa por ele.
- O teste de dedução da Etapa 0 cobre o SIH de um ano, com as margens declaradas. O da F1b, no pipeline, cobre os seis anos e todas as somas que se pode montar com o publicado, mas também não prova ausência de dedução: aperta intervalos soma a soma e não resolve o sistema inteiro de uma vez. Não cobre CAGED. A educação tem o próprio teste, com os dois motores, em `pipeline/educacao.py`.
- A trava de queda foi medida em uma única republicação, só em SP, na Etapa 0 e de novo pelo pipeline na F1b. Os pares simulados da F1b medem só o processamento tardio, sem as correções de republicação.
- A estimativa de JSON gera dois dos três anos a partir de um ano medido.
- `medir_inep.py` e `medir_inep2.py` são a primeira leitura, com dados que `medir_educacao.py` refez.
- Em `siconfi_amostra.json`, da Etapa 0, a amostra tem 60 municípios. `siconfi.json`, da F6, tem 2024 e 2025 inteiros, mas de 2013 a 2023 só 150 municípios por ano, sem conferir as somas. A comparação com a CAPAG cobre receita corrente, deduções e despesa corrente empenhada; as outras contas, a despesa por função e os outros estágios só foram conferidos entre si, dentro da declaração. A coleta não rodou no runner.
- Em `sinisa.json`, os totais dos relatórios foram lidos dos PDFs e copiados para o script. Foram refeitos os percentuais de população atendida com água, esgoto e coleta de lixo, e contada a política municipal. Perdas de água, tratamento de esgoto, coleta seletiva, massa coletada, disposição final, recuperação, coleta de lixo na área rural, drenagem e as outras sete respostas de gestão não foram conferidas por fora: o Parquet é igual à planilha, e é só isso que se sabe. O painel do ministério não foi consultado. De 2023, só gestão e água foram abertas, e só para contar quem respondeu: resíduos e águas pluviais estão em `.rar`, e a página do esgoto não foi baixada. Das planilhas, o script só abre a primeira aba, e não abre o `.7z` das águas pluviais de 2025. A coleta não rodou no runner.
- Em `tse.json`, os totais do Histórico da totalização e dos relatórios em PDF foram lidos deles e copiados para o script: presidente nos dois turnos de 2022 e de 2026, Distrito Federal em 2026 e Rio Branco em 2024. Os relatórios dos outros lugares não foram abertos. O arquivo por seção não separa válidos de anulados, e por isso essa divisão só foi conferida nesses relatórios e entre os arquivos de detalhe e por partido. Os votos por partido que faltam em 2024 podem existir no arquivo de votação por seção, que não foi baixado. Os arquivos da origem são gerados de novo quase todo dia: os SHA-256 são os da coleta. A coleta não rodou no runner.
- Em `sinesp.json`, os totais do Mapa da Segurança Pública e do anuário da PRF foram lidos dos PDFs e copiados para o script. O Mapa é uma extração de fevereiro de 2026 do mesmo sistema: ele confirma a leitura e a soma, e não o que os estados registraram. Só há Mapa com 2024 e 2025: de 2021 a 2023, os indicadores do estado não têm outra publicação para comparar aqui, e a PRF cobre os cinco anos só no total do país. Nenhum município foi conferido por fora: os Parquets são iguais a uma segunda leitura da mesma planilha, e é só isso que se sabe deles. Por mês, os dois motores não rodaram, porque a primeira passagem da supressão já passa do critério. O painel do ministério não foi consultado. A coleta não rodou no runner.
- Nenhum número por mês da alta foi conferido em ferramenta oficial. O eixo "atendimento" do TabNet é a data de internação. O TabWin tem o eixo da alta (`tabwin_eixo_saida.json`), mas não foi rodado.
- Em `caged_agregados.json`, da Etapa 0, tamanhos e supressão dos cruzamentos do CAGED são só de `MOV`. `caged.json`, da F6, tem os três arquivos, a conferência por município e o total por ano e mês, mas não refaz os cruzamentos por mês. As planilhas do ministério estão guardadas só de julho de 2024 em diante: o corte de 2021 e o de 2022 não têm edição para comparar. Os desligamentos por seção da CNAE não terminaram em 20 minutos e ficaram sem medida. `educacao.json` traz a supressão de turmas, medida antes de turmas ficarem fora da regra.
- Em `leitor_x_motor.json`, o bloco `host_real` traz uma leitura parcial entre origens que falhou, com `Failed to fetch`. A chamada de leitura foi alcançada: o pedido com `Range` saiu e ficou sem resposta (`GET null`), mas a causa não foi investigada, e o antivírus desta máquina está nesse caminho. No site, leitor e dados ficam na mesma origem, caso que `leitor_host_real.json` mostra funcionando.
- `verificar_resultados.py` não detecta contagem pequena que só apareça por subtração. A verificação disso foi uma varredura pontual nos resumos, que achou dois casos, já corrigidos nos scripts: em `sih_regras.json`, categorias com menos de 5 são somadas à menor seguinte (`cod_idade` traz `5 + 0`), e `conferencia_tabnet_alta.json` não lista mais valores por mês. Ela não prova que não haja outro caso.
- Em `carga.json`, o leitor leve é a versão que devolvia só a contagem; a versão atual de `entrada_hyp_leve.js` também devolve as linhas, para o teste de igualdade.
