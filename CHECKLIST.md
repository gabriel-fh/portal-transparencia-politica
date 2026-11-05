# Checklist do portal de transparência política

Estado verificado em 2026-11-05, lido do repositório e não de memória.
`main` com 317 testes passando, 8 tarefas mergeadas, 14 migrações.

---

## O projeto inteiro: 5 sub-projetos

| | Sub-projeto | Entrega | Estado |
|---|---|---|---|
| **A** | Identidade e atividade legislativa | quem é, votou, faltou, propôs, discursou | **em andamento** |
| **B** | Dinheiro | cota, benefícios, **quanto custa cada cargo**, patrimônio, doadores | não começou |
| **C** | Antecedentes | TCU, CGU, sanções, cassação, semáforo ficha limpa | não começou |
| **D** | Rede | empresas, contratos, emendas, nomeações, agenda de autoridades | não começou |
| **E** | Portal público | busca, perfil, comparador, metodologia publicada | não começou |

B, C e D dependem de A, porque sem resolução de identidade nada cruza entre as bases.

---

## Sub-projeto A, tarefa por tarefa

### Prontas e na `main`

- [x] **1. Esqueleto, Postgres e proveniência.** Migrações, tabela `coleta`, `freshness`.
- [x] **2. Cliente HTTP educado.** Disjuntor que conta chamadas desistidas e não tentativas, User-Agent com contato, 404 não conta como fonte doente.
- [x] **3. Camada bruta em Parquet.** Tudo derivado de UTC, uma coleta por dia por recurso, `gravar` recusa `status='erro'`.
- [x] **4. Resolução de identidade.** 187 pares verificados à mão, Jaro-Winkler, bloqueio por nome e nascimento, aceite exige data confirmada.
- [x] **5. Schema do núcleo e cadastro da Câmara.** 7.889 deputados de toda a história carregados.
- [x] **6. Candidatos do TSE por era.** `cpf_hash` por HMAC com pepper fora do banco, validação parcial para anos sem piso medido.
- [x] **7. Senado: cadastro e mandatos.** Detalhe por senador para obter nascimento, proveniência por campo.
- [x] **8. Pipeline de identidade e fila humana.** Tabela de decisão por par, ciclo de vida (ativa, perdida, recusada), invariante exigida em toda escrita. **10 rodadas de correção, 4 revisões.**

### Em andamento

- [ ] **8b. Fusão de pessoa pelo CPF do TSE.** Implementada (349 testes), **revisão única rodando**, não mergeada. Resolve o mesmo humano virar duas linhas `pessoa` como deputado e como senador.

### Faltam

- [ ] **9. Votações, votos e orientação de bancada.** Mais o `mandato` dos deputados, que nenhuma tarefa carregava. View de infidelidade partidária.
- [ ] **10. Eventos, presença e proposições.** Separa evento deliberativo de não deliberativo, tira licença do denominador.
- [ ] **11. Backfill retomável, freshness e CLI.** Ordem das eras, retomada idempotente, fonte fora do ar não derruba a rodada.
- [ ] **12. Portal Next.js.** Busca, perfil, linha do tempo. **É a primeira coisa que você vai poder abrir e olhar.**
- [ ] **13. Filiações, lideranças e comissões.** Trocas de partido saem do histórico da Câmara.
- [ ] **14. Discursos com busca de texto integral.** `tsvector` em português, índice GIN.
- [ ] **Revisão final do branch inteiro**, no modelo mais capaz.

---

## O que você precisa providenciar, e uma demora

- [ ] **Chave da API do Portal da Transparência** (sub-projeto C). Cadastro gratuito por e-mail em `portaldatransparencia.gov.br/api-de-dados/cadastrar-email`. A chave chega por e-mail, então **peça com antecedência**: é a única que depende de terceiro responder.
- [ ] **Token do e-Agendas** (sub-projeto D). Exige login em `eagendas.cgu.gov.br`, aba "Meus tokens". **O token aparece uma vez só.**
- [ ] **Cadastro no INLABS** (sub-projeto D), gratuito, para baixar o Diário Oficial em XML.
- [ ] **Tabela de subsídio e cota, curada à mão** (sub-projeto B). Não existe em API. Cada linha citando o ato normativo e a vigência. As fontes secundárias divergem muito: para a cota da Câmara em 2026, uma deu R$ 41.612,55 a R$ 58.474,70 e outra deu R$ 30.788,66 a R$ 45.612,53, uma diferença de 40% no número que o portal vai publicar como "quanto custa".

---

## Limites do dado, medidos, que o portal vai ter de dizer ao leitor

- [x] **CPF do TSE em 2026:** 100% das 2.630 candidaturas de SP, zero sentinela. Cruzamento com TCU e CGU funciona.
- [x] **CPF em 2020, 2016 e 2012:** publicado, 99 a 100% nas UF medidas. Vereador e prefeito dessas eleições cruzam.
- [x] **CPF em 2024: suprimido em 100% das 463.914 linhas.** É a eleição dos vereadores e prefeitos **atuais**. Para eles o semáforo acende Cinza, "não foi possível consultar", e não Verde.
- [x] **Situação da candidatura em 2026:** `#NE` em 100% das linhas, e é o campo que detecta candidatura indeferida. Também Cinza.
- [x] **Nem a Câmara nem o Senado publicam CPF.** O TSE é o único pivô de identidade, e é por isso que a Tarefa 8 existe.
- [x] **Taxa de aceite automático medida:** 504 de 648 deputados da legislatura 57 contra o TSE 2026, ou 77,8%, com zero aceites de data divergente. 31 vão para fila humana, 25 rejeitados, 88 sem candidato.

---

## Dívidas registradas, com destino

### Bloqueiam o backfill pré-2010 (resolver antes da Tarefa 11)
- [ ] Corpo sem `NR_CPF_CANDIDATO` morre com `ColumnNotFoundError` antes de a validação falar.
- [ ] `parse_candidatos` pula `*_brasil.csv` sem fallback, então ano cujo zip traga só o agregado levanta erro num corpo completo.

### Buracos de cobertura na identidade (resolver antes ou durante a Tarefa 11)
- [ ] Candidato **sem data de nascimento nunca é indexado**, enquanto registro sem data é resgatado. 11,2% dos registros da Câmara não têm data. Perde aceite em silêncio.
- [ ] O revisor humano não vê o segundo candidato quando a ambiguidade dispara, e a spec prometia UF e partido como desempate que o `Registro` não carrega.

### Operação, da Tarefa 11
- [ ] A pós-condição é fail-closed: **uma linha ruim bloqueia a rodada inteira** e não existe caminho de reparo automático.
- [ ] `resolver` carrega o ano inteiro e **todo** identificador `tse` do banco independentemente do escopo. Rodada de 10 registros paga a tabela histórica.
- [ ] Nenhum índice servia `where ano = %s and upper(btrim(cargo)) = %s` (corrigido na migração 014, mas o carregamento em memória continua).
- [ ] Senado dá 503 e `ReadTimeout` intermitentes: o orquestrador tem de capturar por fonte, gravar `erro` e seguir.
- [ ] Rodada e tela de revisão têm **ordem de lock inversa**: deadlock é possível e o chamador deve repetir.
- [ ] Quantas fusões a base real de 2026 produziria: **não medido.** É o número que diz se a Tarefa 8b resolve o problema do revisor ou só o torna possível.

### Apresentação, da Tarefa 12
- [ ] **Atribuição retirada não pode desaparecer em silêncio.** Quem leu a candidatura ali ontem precisa saber que ela foi retirada, não que nunca existiu. O desenho tem três estados por dentro (confirmada, em dúvida, recusada) e publica dois.
- [ ] Mostrar o estado "em revisão desde <data>" usando a coluna de instante do rebaixamento.
- [ ] Toda consulta que ler `filiacao` ou `pessoa_alias` por `pessoa_id` precisa filtrar `fundida_em`.

### Menores, não urgentes
- [ ] ~25 itens cosméticos no ledger: linha longa, import desagrupado, teste redundante, docstring desatualizada.

---

## Números do processo, para calibrar expectativa

| | |
|---|---|
| Tarefas mergeadas | 8 de 16 (14 do plano original mais a 8b, mais revisão final) |
| Testes na `main` | 317, mais 32 na 8b ainda não mergeada |
| Migrações | 14 |
| Decisões registradas no ledger | 90 rulings, com o custo de cada uma se estiver errada |
| Linhas de ledger | ~2.800 |
| Rodadas de correção da Tarefa 8 | 10, com 4 revisões independentes |
| Defeitos graves que vieram de decisões minhas | 4, mais 1 que sobreviveu por um rótulo meu que envelheceu |
| Erros meus de medição, nomeados e registrados | 7 |
