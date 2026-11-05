# Portal de transparência política brasileira, especificação do sub-projeto A

Data: 4 de novembro de 2026
Status: aprovado em conversa, aguardando revisão escrita

## 1. Contexto e objetivo

Portal público que reúne, num só lugar, o que as fontes oficiais federais publicam sobre
cada político brasileiro: o que votou, se faltou, o que propôs, quanto custa, que
patrimônio declarou, quem financiou a campanha e que pendências tem em cadastros de
sanção.

O levantamento de fontes que fundamenta esta especificação está em
`CATALOGO-APIS-POLITICOS-BR.md` e `APENDICE-ENDPOINTS.md`, na raiz do repositório. Toda API
citada aqui foi testada ao vivo em 4 de novembro de 2026.

### 1.1 Público e critério de sucesso

Portal web público, aberto, sem login. O leitor é o cidadão comum, não o analista de dados.

Sucesso: uma pessoa digita o nome de um político e, em uma tela, entende a carreira dele,
o comportamento no cargo, o custo que ele representa e se existe registro oficial contra
ele, com link para o documento de origem em cada afirmação.

### 1.2 Cobertura

Decidida com o solicitante: cobertura total, inclusive cargos municipais e estaduais, com
prioridade para quem está em exercício e backfill histórico do mais recente para o mais
antigo.

Isso se traduz em quatro camadas, com profundidade de perfil diferente:

| Camada | Quem | Profundidade |
|---|---|---|
| 1 | Em exercício: 594 parlamentares federais, mais Presidente e vice. Cerca de 596 pessoas | Completa |
| 2 | Eleitos federais desde 1998 | Tudo menos o que só existe para quem está no cargo |
| 3 | Candidatos federais desde 1998 | Candidatura, bens, contas de campanha, sanções |
| 4 | Municipal e estadual, 1933 em diante, backfill do novo para o velho | Candidatura, bens, contas, sanções, e TCU, PNCP e SICONFI quando geriu verba federal |

**Requisito de interface derivado disto**: um vereador não tem voto em plenário federal nem
cota parlamentar. O portal precisa dizer "esta informação não existe para este cargo" em
vez de mostrar campo vazio, que o leitor interpreta como falha do site ou como ausência de
atividade.

### 1.3 Volume medido

Medição feita em 4 de novembro de 2026, por `HEAD` nos arquivos do TSE:

| Tipo de ano | Exemplos | Tamanho de `consulta_cand` |
|---|---|---|
| Eleição geral | 2026, 2022, 2018, 2014 | 3 a 5 MB comprimidos |
| Eleição municipal | 2024, 2020, 2016, 2012 | 64 a 140 MB comprimidos |

Soma de 1998 a 2026, apenas o cadastro de candidatos: 686 MB comprimidos, estimados 4 a 6 GB
em CSV, na ordem de 3,4 milhões de registros de candidatura. Os anos de 1933 a 1996 somam
pouco a isso, porque o eleitorado e o número de cargos digitalizados eram menores.

O conjunto `resultados` do TSE (67 datasets, votação por seção eleitoral) chega a dezenas de
GB e **fica fora do escopo**. Resultado agregado por município atende o portal.

## 2. Decomposição

O pedido original descreve cinco sistemas independentes. Especificar os cinco juntos
produziria um documento que não se implementa. Decomposição:

| | Sub-projeto | Entrega | Depende de |
|---|---|---|---|
| **A** | Identidade e atividade legislativa | Quem é, votou, faltou, propôs, relatou, discursou, e a tabela de identidade | nada |
| **B** | Dinheiro | Cota, benefícios, custo do cargo, patrimônio, doadores de campanha | A |
| **C** | Antecedentes | TCU, CGU, sanções, cassação, candidatura indeferida, semáforo | A |
| **D** | Rede | Empresas, contratos, emendas, nomeações, agenda de autoridades | A, C |
| **E** | Portal público | Busca, perfil, linha do tempo, comparador, metodologia | A |

**Esta especificação cobre apenas A.** Cada um dos outros recebe seu próprio ciclo de
especificação, plano e implementação.

A é a fundação porque contém a resolução de identidade. Sem ela nada cruza entre as bases,
e B, C e D não têm como existir.

## 3. Requisitos

### 3.1 Funcionais

1. Importar o cadastro de deputados da Câmara, todos os 7.889 registros históricos.
2. Importar o cadastro de senadores do Senado, atuais e por legislatura.
3. Importar o cadastro de candidatos do TSE, do ano mais recente para o mais antigo,
   lote por era, de forma retomável.
4. Resolver a identidade entre Câmara, Senado e TSE, produzindo uma pessoa única por ser
   humano, com grau de confiança registrado.
5. Importar mandatos, filiações partidárias e cargos de liderança.
6. Importar proposições e autoria.
7. Importar votações, votos nominais e orientação de bancada.
8. Importar eventos e presença, distinguindo evento deliberativo de não deliberativo.
9. Importar discursos e notas taquigráficas, com texto integral indexado para busca.
10. Importar composição de comissões.
11. Registrar a proveniência de todo fato: fonte, URL, data da coleta e data do fato.
12. Expor o frescor de cada fonte, consultável.

### 3.2 Não funcionais

1. **Reprocessável sem rede.** Transformar o dado já coletado não pode exigir nova chamada
   às APIs públicas.
2. **Resiliente a fonte fora do ar.** Uma fonte indisponível marca a fatia como velha e não
   derruba a rodada.
3. **Educado com as fontes.** User-Agent próprio e identificável, respeito a `429`, backoff
   exponencial, limite de concorrência por fonte.
4. **Citável.** Todo número exibido no portal chega, em no máximo dois cliques, ao documento
   oficial que o originou.
5. **Auditável.** Nenhuma nota ou classificação derivada pode ser calculada por regra que
   não esteja publicada no próprio site.

### 3.3 Fora de escopo de A

Dinheiro, sanções, semáforo, rede de empresas, notas por eixo, alertas, API pública,
autenticação de leitor, dados de câmaras municipais e assembleias legislativas (que não
publicam de forma federada).

## 4. Decisões de arquitetura

O solicitante delegou a escolha de stack e de arquitetura. As decisões abaixo são minhas, com
a justificativa, para serem contestadas na revisão.

### 4.1 Camada bruta em Parquet antes do banco

Worker baixa e grava a resposta **crua** em Parquet, particionada por fonte, recurso e data
de coleta. A transformação lê o Parquet, nunca a rede.

Razão: o backfill de 1933 a 2026 vai ser reprocessado muitas vezes, porque cada era nova
revela caso que a regra anterior tratou errado. Sem camada bruta, cada correção obriga a
re-baixar 686 MB do TSE mais os arquivos anuais da Câmara e os 103 endpoints do Senado.

A fragilidade das fontes não é hipótese. Em 4 de novembro de 2026, durante o levantamento:
o INLABS estava em manutenção programada, a API da Câmara devolveu 504 e 405 de forma
intermitente, e o cluster do DataJud recusou consultas com
`es_rejected_execution_exception`. Sem cópia bruta, um reprocessamento no dia errado perde
dado.

Benefício secundário: a cópia bruta **é** a citação de origem exigida pelo requisito 3.2.4.

### 4.2 Postgres 16 como banco único

3,4 milhões de registros de candidatura e algumas dezenas de milhões de linhas de voto e
presença não justificam nada além de Postgres. Busca de texto integral em discurso usa
`tsvector` com a configuração `portuguese`, já embutida.

### 4.3 Sem dbt

As transformações aqui são carga e normalização, em SQL direto. A parte difícil do projeto é
resolução de identidade probabilística, que é Python. dbt adicionaria um framework para a
parte fácil e não ajudaria na difícil.

Caminho de upgrade registrado: se os modelos SQL passarem de trinta, ou se linhagem entre
modelos virar problema de manutenção, reavaliar.

### 4.4 Sem camada de API

Next.js com server components lê o Postgres direto. O portal é somente leitura, e a lógica
de identidade roda em tempo de ingestão, não de consulta. Um serviço HTTP entre o frontend e
o banco seria peça sem função.

FastAPI entra só se API pública virar requisito de produto, o que não foi pedido.

### 4.5 Sem banco de grafo

As consultas de caminho (sócio para empresa para contrato para órgão) são do sub-projeto D.
Nesse volume, CTE recursiva no Postgres resolve. Manter dois bancos em sincronia desde o
primeiro dia é custo operacional sem ganho proporcional. D pode reavaliar se a consulta de
rede realmente travar.

### 4.6 Stack

| Camada | Escolha | Razão |
|---|---|---|
| Ingestão | Python 3.12 ou mais novo, `httpx`, `polars`, `rapidfuzz` | As fontes são CSV Latin-1, zip e Elasticsearch. Verificado em 3.14.3: `polars` 2.1.0 (wheel abi3) e `rapidfuzz` 3.14.6 instalam e leem Latin-1 corretamente |
| Bruto | Parquet em disco, `raw/{fonte}/{recurso}/dt_coleta=YYYY-MM-DD/` | Imutável, particionado, legível por qualquer ferramenta |
| Banco | Postgres 16 | Suficiente, e já traz busca textual em português |
| Transformação | SQL versionado em arquivos, aplicado por runner Python fino | Ver 4.3 |
| Portal | Next.js App Router, server components | Ver 4.4 |

## 5. Modelo de dados

### 5.1 Núcleo

O DDL abaixo é conceitual, para discussão do modelo. A ordem de criação real põe
`coleta` (seção 5.3) antes de tudo, porque as demais tabelas a referenciam.

```sql
pessoa (
  id              bigserial primary key,
  nome_civil      text not null,
  nome_urna       text,
  nascimento      date,
  uf_nascimento   char(2),
  municipio_nasc  text,
  sexo            char(1),
  cpf_hash        bytea,          -- sha256 do CPF, para cruzamento
  cpf_4           char(4),        -- ultimos 4 digitos, para exibicao
  criado_em       timestamptz not null default now()
)

pessoa_identificador (
  pessoa_id       bigint not null references pessoa(id),
  sistema         text not null,  -- 'camara' | 'senado' | 'tse' | 'tcu' | 'cgu'
  id_externo      text not null,
  confianca       numeric(4,3) not null,
  metodo          text not null,  -- 'cpf_exato' | 'nome_nascimento' | 'humano'
  revisor         text,           -- preenchido quando revisado por pessoa
  revisado_em     timestamptz,
  coleta_id       bigint not null references coleta(id),
  primary key (sistema, id_externo)
)

mandato (
  id              bigserial primary key,
  pessoa_id       bigint not null references pessoa(id),
  cargo           text not null,  -- 'deputado_federal' | 'senador' | 'presidente' | ...
  uf              char(2),
  municipio       text,
  partido         text,
  legislatura     int,
  inicio          date not null,
  fim             date,
  condicao        text,           -- 'titular' | 'suplente' | 'substituto'
  coleta_id       bigint not null references coleta(id),
  unique nulls not distinct (pessoa_id, cargo, inicio)
)

candidatura (
  id              bigserial primary key,
  pessoa_id       bigint references pessoa(id),   -- nulo ate resolver identidade
  ano             int not null,
  turno           int,
  cargo           text not null,
  uf              char(2),
  municipio       text,
  partido         text,
  coligacao       text,
  sq_candidato    text not null,
  situacao_cand   text,    -- deferido | indeferido | inelegivel | ...
  situacao_turno  text,    -- eleito | nao eleito | suplente | ...
  coleta_id       bigint not null references coleta(id),
  unique nulls not distinct (ano, turno, sg_ue, sq_candidato)
)

filiacao (
  pessoa_id       bigint not null references pessoa(id),
  partido         text not null,
  inicio          date,
  fim             date,
  coleta_id       bigint not null references coleta(id),
  unique nulls not distinct (pessoa_id, partido, inicio)
)
```

### 5.2 Atividade legislativa

```sql
orgao (id, sistema, id_externo, sigla, nome, tipo, inicio, fim, coleta_id)
orgao_membro (orgao_id, pessoa_id, cargo, inicio, fim, coleta_id)

proposicao (
  id, sistema, id_externo, sigla, numero, ano, ementa,
  data_apresentacao, situacao, urn_lexml, coleta_id
)
proposicao_tema (proposicao_id, tema)
proposicao_autoria (proposicao_id, pessoa_id, ordem, proponente bool, coleta_id)
proposicao_tramitacao (proposicao_id, seq, data, orgao_id, descricao, coleta_id)

votacao (
  id, sistema, id_externo, data_hora, orgao_id, proposicao_id,
  objeto text, resultado text, nominal bool, coleta_id
)
voto (votacao_id, pessoa_id, voto text, coleta_id)
orientacao (votacao_id, bancada text, orientacao text, coleta_id)

evento (
  id, sistema, id_externo, data_hora, tipo, orgao_id,
  deliberativo bool, situacao, coleta_id
)
presenca (evento_id, pessoa_id, presente bool, justificativa text, coleta_id)

discurso (
  id, sistema, id_externo, pessoa_id, data, sumario,
  texto text, texto_tsv tsvector, url_texto, url_video, coleta_id
)
```

### 5.3 Proveniência

```sql
coleta (
  id          bigserial primary key,
  fonte       text not null,       -- 'camara_api' | 'senado_adm' | 'tse_cdn' | ...
  recurso     text not null,       -- endpoint ou nome do arquivo
  url         text not null,
  dt_coleta   timestamptz not null,
  dt_fato     date,                -- quando a fonte diz que o dado vale
  caminho_raw text not null,       -- particao Parquet correspondente
  status      text not null,       -- 'ok' | 'parcial' | 'erro'
  registros   int
)

freshness (
  fonte             text primary key,
  ultima_coleta_ok  timestamptz,
  ultimo_erro       timestamptz,
  ultimo_erro_msg   text
)
```

**Regra de integridade**: toda tabela de fato tem `coleta_id` com `NOT NULL` e chave
estrangeira. Nenhum fato entra no banco sem apontar de onde veio e quando.

### 5.4 Tratamento do CPF

O CPF é a chave que liga TSE, TCU e CGU. Decisão:

- Armazenar `sha256(cpf)` em `cpf_hash`, usado para todo cruzamento.
- Armazenar os quatro últimos dígitos em `cpf_4`, para a interface.
- **Nunca** armazenar nem exibir o CPF completo.

Isso preserva a capacidade de cruzamento e reduz o dano de um vazamento do banco.

## 6. Resolução de identidade

Esta é a parte difícil e a de maior risco. Nem a Câmara nem o Senado expõem CPF. Verificado
em 4 de novembro de 2026: o arquivo `deputados.csv` da Câmara **tem** a coluna `cpf`, e ela
está vazia em todos os 7.889 registros, inclusive nos 648 da legislatura 57. A ficha do
senador não tem campo de CPF. O TSE expõe `NR_CPF_CANDIDATO`.

Portanto o TSE é o pivô, e o casamento é probabilístico. Com uma ressalva medida em
04/11/2026: **o TSE nem sempre publica o CPF.** A divulgação municipal de 2024 traz `-4` em
100% das 463.914 linhas, e foi a eleição que elegeu os vereadores e prefeitos em exercício.
Onde o CPF não existe, a identidade roda sobre nome e data de nascimento, e os vínculos que
dependem de CPF (TCU, CGU, PEP, QSA da Receita) ficam indisponíveis para aquela pessoa, a
menos que ela apareça em outro ano com CPF publicado. Daí o estado Cinza do semáforo na
seção 11.2.

### 6.1 Algoritmo

**Bloqueio.** Para cada registro de Câmara ou Senado, o conjunto de candidatos do TSE a
comparar é a união de dois índices:

1. **Data de nascimento exata.** Chave: `DT_NASCIMENTO`.
2. **Nome e ano.** Chave: `(primeiro token do nome civil, último token, ano de nascimento)`,
   com o ano replicado em mais ou menos um.

Decisão revisada: a versão anterior desta seção previa metaphone adaptado ao português. Foi
substituída por tokens de nome mais ano, por dois motivos. O primeiro é que não existe
biblioteca de metaphone português mantida de forma confiável, e a dependência seria frágil.
O segundo é que o bloqueio por tokens **sem** o ano de nascimento se mostrou frouxo demais
para nome brasileiro comum: num teste com dados reais, produziu o par falso
`JOAO ALBERTO FRAGA SILVA` contra `JOAO ANTONIO DA SILVA`. Exigir o ano junto elimina esse
ruído.

A tolerância de um ano no ano de nascimento existe porque as bases divergem em data com
frequência suficiente para importar, e o índice 1 cobre o caso de mudança de nome, em que os
tokens não casam mas a data sim.

**Pontuação.** Soma ponderada:

`score = JaroWinkler(nome_a, nome_b)`, e quando a data de nascimento é exatamente igual,
`score = min(1, score * 0,75 + 0,25)`.

Normalização do nome antes de comparar: NFKD, remoção de acento, maiúsculas, tudo que não é
letra ou espaço vira espaço, espaços colapsados.

A fórmula é deliberadamente simples. A versão anterior desta seção propunha soma ponderada
com cinco sinais (nome, data, UF de nascimento, UF da eleição e partido). A medição mostrou
que ela não é necessária: nome mais data já separa os casos, e cada sinal extra é mais uma
coisa a calibrar sem ganho demonstrado. UF e partido ficam disponíveis como critério de
desempate **na fila de revisão humana**, exibidos ao revisor, não no score automático.

**Decisão.**

| Score | Ação |
|---|---|
| maior ou igual a 0,95 **e data de nascimento confirmada** | aceite automático |
| maior ou igual a 0,95 **sem** data confirmada | fila de revisão humana |
| entre 0,70 e 0,95 | fila de revisão humana |
| menor que 0,70 | rejeição automática |

**Camada 1, os cerca de 596 em exercício: revisão humana de 100%, obrigatória**,
independente do score. São poucos, são os mais consultados, e são os que mais aparecem em
acusação.

### 6.1.1 Medição com dados reais

Medido em 4 de novembro de 2026, casando os 648 deputados da legislatura 57 que têm data de
nascimento em `deputados.csv` contra os 7.803 candidatos a deputado federal de 2026 (o 15.606 que constava era o dobro, pela soma do CSV agregado BRASIL; reconferido em 2026-11-05):

| Métrica | Resultado |
|---|---|
| CPF preenchido no TSE | 100% das 2.630 candidaturas de SP em 2026, nos 7 cargos, zero sentinela (reconferido em 2026-11-05 lendo só `consulta_cand_2026_SP.csv`). Os 1.132 que esta linha citava eram só os de deputado federal em SP, não o total do estado: o percentual estava certo e o denominador, errado |
| Candidatos por deputado dentro do bloqueio | 2,66 em média |
| Aceite automático, score maior ou igual a 0,95 | 504 de 648, ou 77,8% (reconferido em 2026-11-05; a primeira medição, de 2026-11-04, deu 503) |
| Destes, com data de nascimento exatamente igual | 504, ou 100% |
| Aceites automáticos **sem** confirmação de data | 0 |
| Fila de revisão humana, mais rejeição por score baixo | 31 na fila (4,8%) e 25 rejeitados (3,9%), 8,7% juntos |
| Sem nenhum candidato no bloqueio | 88, ou 13,6% |

Leitura dos resultados:

- Nenhum aceite ocorreu sem a data de nascimento bater exatamente. **Correção posterior:
  isso era propriedade deste recorte de dados, não garantia do algoritmo.** O recorte de
  2026 não continha nenhum par de nome civil idêntico com datas diferentes. Dois homônimos
  perfeitos pontuam 1,0 e seriam aceitos automaticamente, que é o cenário de difamação que
  o processo existe para impedir. Por isso a confirmação de data passou a ser condição
  obrigatória do aceite automático, e não apenas um sinal de pontuação.
- Os 13,6% sem candidato são o comportamento esperado, não falha: são deputados que não
  disputaram deputado federal em 2026, porque concorreram a outro cargo, não se
  recandidataram, ou são suplentes que nunca constaram como candidatos naquele ano. Eles
  casam nas eras anteriores, e é por isso que a ordem de backfill da seção 7.1 percorre
  2026, 2022, 2018 e assim por diante.
- A fila humana de 4,8% em 648 registros são 31 decisões, trabalho de algumas horas. Confirma
  que a revisão de 100% da camada 1 é viável. O número 57 que esta linha trazia somava fila e
  rejeição; os rejeitados (25) não vão para a fila, porque o score abaixo de 0,70 já os descarta.

Camadas 2 a 4: automático, com auditoria por amostragem aleatória de pelo menos 1% por era,
registrada.

### 6.2 Regra que não se quebra

**Decisão humana nunca é sobrescrita por rodada posterior do algoritmo.** Quando
`pessoa_identificador.revisor` está preenchido, o par é imutável para o algoritmo.

Razão: homônimo em política brasileira é comum. Um falso positivo aqui atribui condenação,
gasto ou voto à pessoa errada. Esta regra é a única coisa que impede o portal de difamar
alguém por erro de casamento.

### 6.3 Caso especial, mesmo CPF em registros divergentes

Quando dois registros do TSE trazem o mesmo CPF com nomes muito diferentes (mudança de nome
por casamento, por exemplo), unificar na mesma `pessoa` e manter os dois nomes, um em
`nome_civil` e outro em `nome_urna`, com os demais em tabela de alias.

## 7. Fluxo de ingestão

```
APIs e arquivos  ->  raw (Parquet, imutavel)  ->  stage (tipado)  ->  core (secao 5)
```

### 7.1 Ordem de backfill

Do mais recente para o mais antigo, como pedido.

1. **Camada 1**: Câmara e Senado, situação atual. Legislatura 57. Resolução de identidade com
   revisão humana completa.
2. **Eleições gerais, do novo para o velho**: 2026, 2022, 2018, 2014, 2010, 2006, 2002, 1998.
   São os arquivos pequenos, de 3 a 5 MB.
3. **Eleições municipais, do novo para o velho**: 2024, 2020, 2016, 2012, 2008, 2004, 2000.
   São os grandes, de 64 a 140 MB.
4. **Histórico profundo**: 1996 para trás, até 1933.

Cada era é um lote retomável, com estado persistido. Interromper e retomar não reprocessa o
que já entrou.

### 7.2 Atualização corrente

| Fonte | Frequência | Modo |
|---|---|---|
| Câmara, votações e eventos | diária | incremental por data |
| Câmara, arquivos anuais | semanal | substituição da era corrente |
| Senado, processos e votações | diária | incremental por data |
| Senado, API administrativa | semanal | substituição |
| TSE | em período eleitoral, diária; fora dele, mensal | por ano |

## 8. Erro e frescor

1. Backoff exponencial, com teto, por fonte. Limite de concorrência por fonte.
2. Fonte fora do ar **não falha a rodada**. Grava `coleta.status = 'erro'`, atualiza
   `freshness.ultimo_erro`, e a rodada segue com as outras fontes.
3. Disjuntor por fonte: após 5 falhas consecutivas, para de tentar naquela rodada e registra
   em `freshness`. O valor é configurável por fonte.
4. `429` é respeitado, com espera pelo `Retry-After` quando presente.
5. User-Agent próprio e identificável em todo cliente HTTP, com meio de contato. Isto não é
   só boa prática: o WAF do Portal da Transparência rejeita o User-Agent padrão do `curl`
   com 403, e aceita um identificado. Verificado nos dois sentidos em 4 de novembro de 2026.
6. O portal exibe o frescor por fonte, por exemplo "Senado atualizado em 04/11 às 19:03".
   Dado velho visível é melhor que dado velho disfarçado de atual.

## 9. Testes

| Tipo | O que verifica |
|---|---|
| Contrato por fonte | Resposta-amostra guardada em disco; o parser precisa continuar lidando com ela. Pega mudança de schema, que é risco real: a própria spec do Senado já marca dezenas de endpoints como DEPRECATED por causa da migração de "Matéria" para "Processo" |
| Resolução de identidade | Conjunto de ouro com pelo menos 100 pares verificados à mão, incluindo armadilhas de homônimo conhecidas. Mede precisão e revocação a cada mudança de peso |
| Invariantes do banco | Nenhum fato sem `coleta_id`. Nenhum `voto` de pessoa sem `mandato` ativo na data da votação. Nenhuma `pessoa` com dois `pessoa_identificador` do mesmo sistema |
| Retomada | Interromper um lote no meio e retomar produz o mesmo resultado que rodar inteiro |
| Idempotência | Rodar a mesma coleta duas vezes não duplica fato |

Desenvolvimento orientado a teste nas partes de lógica: resolução de identidade,
normalização de nome, cálculo de presença. Carga de dado bruto é verificada por teste de
contrato e invariante, não por teste unitário de cada campo.

## 10. Funcionalidades derivadas das APIs

Lista do que as fontes verificadas permitem construir, com o sub-projeto onde cada uma cai.
Nenhuma destas muda a arquitetura; todas são consulta sobre o modelo da seção 5 e os dos
sub-projetos seguintes.

### Em A

| Funcionalidade | Fontes | Observação |
|---|---|---|
| **Linha do tempo unificada** | tudo de A | Tela central. Evento com data, tipo, fonte e link |
| **Busca de texto integral no que o político falou** | Câmara `/deputados/{id}/discursos`; Senado `/taquigrafia/notas/sessao/{id}`, `/discurso/texto-integral/{cod}` | `tsvector` em português. Busca por palavra dentro do discurso, não só no sumário |
| **Ranking de infidelidade partidária** | `voto` cruzado com `orientacao` | Percentual de votos contra a orientação da própria liderança. Dado disponível para os dois. Mede comportamento, não opinião |
| **Presença por tipo de evento** | `eventosPresencaDeputados-{ano}.csv`, campo `evento.deliberativo`; Senado `/senador/{cod}/licencas` | Faltar sessão deliberativa é diferente de faltar audiência pública. Agregar os dois num só número distorce |
| **Autoria que virou norma** | `proposicao.urn_lexml` casado com LexML | Mede produção efetiva, não volume de protocolo. Um deputado com 300 requerimentos e zero lei aprovada aparece como o que é |
| **Histórico de candidaturas e derrotas** | TSE `historico_candidatura` | Carreira completa, inclusive as eleições que perdeu |
| **Trajetória partidária** | `filiacao`, Senado `/filiacoes`, Câmara `/deputados/{id}/historico` | Quantas vezes trocou de partido e quando |
| **Cargos de liderança e Mesa** | Câmara `/partidos/{id}/lideres`, `/legislaturas/{id}/mesa`; Senado `/composicao/lideranca`, `/mesaSF` | Poder institucional real, que ementa não mostra |
| **Participação em CPI** | Senado `/comissao/cpi/{comissao}/requerimentos` | Quem pediu o que dentro de uma CPI |
| **Voto em derrubada de veto** | Senado `/materia/vetos/{ano}`, `/plenario/resultado/veto/{cod}` | Votação de alto significado político, frequentemente ignorada |
| **Frentes e grupos** | Câmara `/frentes/{id}/membros`, `/grupos/{id}/membros` | Alinhamento temático e relação com outros países |
| **Comparador** | tudo de A | Dois ou mais políticos lado a lado nos mesmos eixos |

### Em B

| Funcionalidade | Fontes |
|---|---|
| **Quanto custa este parlamentar** | Senado `/senadores/{cod}/recursos-utilizados` entrega pronto: cota por categoria, gastos fora da cota, benefícios usados e quantitativo de pessoal. Na Câmara é calculado de CEAP mais contagem em `funcionarios.csv` mais a tabela de parâmetros |
| **Fornecedor compartilhado** | CEAP da Câmara mais `/senadores/despesas_ceaps/{ano}`, agregando por `cpfCnpj`. Um mesmo CNPJ atendendo muitos parlamentares é padrão que merece ser visto |
| **Gasto com impulsionamento em mídia social** | Categoria que aparece em `recursos-utilizados` do Senado. Dinheiro público promovendo post |
| **Evolução patrimonial** | TSE `bem_candidato` de cada ano, deflacionado pelo IPCA, série do Banco Central |
| **Financiadores de campanha** | TSE `prestacao-de-contas-eleitorais` |
| **Auxílio-moradia e imóvel funcional** | Senado `/senadores/auxilio-moradia-imoveis-funcionais`; Executivo via CGU `/permissionarios` |
| **Suprimento de fundos** | Senado `/supridos/{ano}/transacoes`, transação a transação |

### Em C

| Funcionalidade | Fontes |
|---|---|
| **Semáforo factual** | Definido na seção 11.2 |
| **Remuneração em cargo no Executivo** | CGU `/servidores/remuneracao`, por CPF |
| **Pessoa Exposta Politicamente** | CGU `/api-de-dados/peps` |

### Em D

| Funcionalidade | Fontes |
|---|---|
| **Rede de empresas** | QSA do dump CNPJ da Receita, a partir do `cpf_hash` |
| **Contratos das empresas ligadas** | CGU `/contratos/cpf-cnpj`, Compras `modulo-fornecedor`, PNCP |
| **Para onde foi a emenda** | CGU `/api-de-dados/emendas`, Transferegov módulo Transferências Especiais |
| **Quem ele nomeou** | Câmara `funcionarios.csv` por `uriLotacao`; DOU via INLABS para nomeação e exoneração |
| **Coincidência de sobrenome em gabinete** | `funcionarios.csv`. **Rotular como "coincidência de sobrenome", nunca como "parente"**: sobrenome igual não é prova de parentesco, e afirmar que é seria falso |
| **Agenda e lobby registrado** | e-Agendas da CGU, com quem a autoridade se reuniu e com que objetivo |
| **Quem pede auditoria ao TCU** | TCU `scn/pedidos_congresso`, que traz o parlamentar autor da solicitação |

## 11. Proveniência, metodologia e limites

### 11.1 Quatro campos obrigatórios

Todo fato exibido carrega: **fonte** com URL do documento original, **data da coleta**,
**data do fato** e, quando o fato é acusação ou condenação, **status jurídico**: em
tramitação, decisão de primeira instância, decisão de órgão colegiado, transitado em
julgado.

O quarto campo é o que separa um portal de transparência de uma máquina de difamação. A Lei
Complementar 64/1990, com as mudanças da Lei Complementar 135/2010, exige na maioria das
hipóteses condenação por órgão colegiado ou trânsito em julgado. A API do TCU entrega
`data_transito_julgado` exatamente por isso.

### 11.2 Semáforo, em C

Decidido com o solicitante: combinação de semáforo factual com notas por eixo, e
metodologia documentada no próprio site.

O semáforo só acende com fonte oficial e status jurídico definido:

| Sinal | Critério | Fonte |
|---|---|---|
| Vermelho | Contas julgadas irregulares, transitadas, dentro do prazo de oito anos | TCU `responsaveis-fins-eleitorais` |
| Vermelho | Inabilitado ou inidôneo com `data_final` futura | TCU `responsaveis-inabilitados`, `responsaveis-inidoneos` |
| Vermelho | Candidatura indeferida, ou mandato cassado | TSE `consulta_cand`, `motivo_cassacao`. **`situacao_cand` nula significa não publicado, nunca deferida**: em 2026 o TSE traz `#NE` em 100% das linhas, então o critério acende Cinza e não Verde |
| Vermelho | Expulso da administração federal | CGU `ceaf` |
| Vermelho | Sócio de empresa em CEIS ou CNEP | CGU mais QSA da Receita |
| Amarelo | Contas irregulares sem trânsito em julgado | TCU `responsaveis-contas-irregulares` |
| Amarelo | Sanção já expirada | mesmas bases, `data_final` no passado |
| Verde | Nenhum registro | todas as acima |
| Cinza | **Não foi possível consultar**: o dado que o critério exige não foi publicado pela fonte, então a pergunta nunca foi feita | ausência de CPF; `situacao_cand` nula |

O quarto estado não é detalhe de interface: sem CPF não houve consulta, e pintar isso de
verde afirmaria ausência de condenação sem nunca ter perguntado.

**O verde não diz "ficha limpa".** Diz "nenhum registro nas bases X, Y e Z em DD/MM/AAAA".
Ausência nessas bases não é prova de ficha limpa, e afirmar que é seria falso e
processável. Não existe API de ficha limpa em nenhum órgão federal, e as hipóteses de
inelegibilidade moram em fontes diferentes, algumas sem API nenhuma, como o cadastro de
improbidade do CNJ.

### 11.3 Notas por eixo

Cada eixo recebe nota própria, e o **leitor move os pesos** para chegar na nota geral dele.
O portal não publica nota única de autoria própria.

| Eixo | Cálculo | Cargos sem o dado |
|---|---|---|
| Presença | ausências sobre sessões deliberativas | vereador, prefeito, governador: não se aplica |
| Produção | proposições de autoria, e quantas viraram norma | não se aplica fora do Legislativo |
| Fidelidade | voto contra a orientação da própria liderança | não se aplica fora do Legislativo |
| Uso de verba | cota usada sobre teto, concentração em poucos fornecedores | não se aplica fora do Legislativo |
| Patrimônio | variação dos bens declarados entre eleições, descontado o IPCA | todos têm |

"Não se aplica" é exibido como tal, nunca como zero.

### 11.4 Metodologia versionada

Tabela `metodologia_versao`. Toda nota calculada guarda com que versão foi calculada. A
página pública de metodologia é **gerada a partir dessa tabela**, não escrita à mão, para
que o site nunca descreva um critério diferente do que o código aplica.

### 11.5 LGPD

Dado de agente público em função pública é público, e a Lei de Acesso à Informação mais o
artigo 7º, III e o artigo 23 da LGPD sustentam o tratamento para transparência. Três
cuidados concretos:

1. **CPF**: hash para cruzamento, quatro últimos dígitos para exibição. Nunca o número
   completo.
2. **Terceiros**: os dados do político vêm acompanhados de dados de quem não é agente
   público, como fornecedor pessoa física, sócio e participante de reunião. Minimizar o que
   se publica sobre essas pessoas.
3. **Benefícios sociais por CPF**: a API da CGU permite consultar, mas publicar isso sobre
   pessoa comum é tratamento de dado pessoal sem finalidade de transparência sobre agente
   público. Usar apenas o agregado por município.

## 12. Dependências operacionais

| Item | Para quê | Quem providencia |
|---|---|---|
| Chave da API do Portal da Transparência | Sub-projeto C | Cadastro gratuito por e-mail em `portaldatransparencia.gov.br/api-de-dados/cadastrar-email`. A chave chega por e-mail, então pedir com antecedência |
| Token do e-Agendas | Sub-projeto D | Exige login em `eagendas.cgu.gov.br`, aba "Meus tokens". O token aparece uma vez só |
| Cadastro no INLABS | Sub-projeto D | Gratuito, para baixar o DOU em XML |
| Chave pública do DataJud | Opcional | Publicada na wiki do CNJ. Ler em tempo de execução, porque o CNJ troca sem aviso |
| Repositório git com remoto | Todos | Esta especificação está hoje em pasta criada pela sessão. Projeto com backfill de 1933 a 2026 precisa de repositório de verdade |
| Tabela de parâmetros de subsídio e cota | Sub-projeto B | Curada à mão, cada linha citando o ato normativo e a vigência. Não existe em API. Fontes secundárias divergem muito: numa mesma busca, para a cota da Câmara em 2026, uma fonte deu a faixa de R$ 41.612,55 a R$ 58.474,70 e outra deu R$ 30.788,66 a R$ 45.612,53 |

## 13. Critérios de aceitação de A

1. Os 594 parlamentares federais em exercício, mais Presidente e vice, têm `pessoa` única,
   com `pessoa_identificador` para Câmara ou Senado **e** para TSE, todos com
   `revisor` preenchido.
2. O conjunto de ouro de identidade atinge precisão de pelo menos 0,98 e revocação de pelo
   menos 0,95.
3. Para um deputado em exercício, o portal mostra: votos nominais com a orientação da
   liderança ao lado, presença por tipo de evento, proposições de autoria com situação, e
   discursos pesquisáveis por texto.
4. Para um senador em exercício, o equivalente.
5. Todo número na tela chega ao documento oficial de origem em no máximo dois cliques.
6. O portal mostra o frescor de cada fonte.
7. Derrubar a rede no meio de um lote e retomar produz o mesmo banco que rodar sem
   interrupção.
8. Rodar a transformação inteira não faz nenhuma chamada de rede.
9. Para um cargo sem determinado dado, a tela diz que o dado não existe para aquele cargo,
   e não mostra zero nem campo vazio.

## 14. O que esta especificação deliberadamente não resolve

1. **Busca de processo judicial por nome.** Não existe em API federal. O DataJud cobre 65
   tribunais mas não expõe as partes, e o STF não está nele. Fica como decisão de C: raspagem
   com os riscos que isso traz, ou pedido via Lei de Acesso à Informação, que é mais lento
   mas produz dado citável.
2. **Cadastro de improbidade do CNJ.** Sem API. Mesma decisão.
3. **Votação por seção eleitoral.** Dezenas de GB, fora de escopo.
4. **Câmaras municipais e assembleias legislativas.** Não publicam de forma federada. Cada
   uma teria integração própria.
5. **Remuneração individual de parlamentar.** Não existe em API. Só a tabela de parâmetros
   da seção 12 aproxima isso, e ela é valor devido, não valor pago.
