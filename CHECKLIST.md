# Checklist do portal de transparência política

Estado verificado em 2026-11-05, lido do repositório e não de memória.
`main` em `ca57200` com **9 tarefas mergeadas** e 372 testes. Tarefa 9 num branch com **519 testes** e 5 commits ainda fora da `main`, em rodada final de correção.

---

## O projeto inteiro: 5 sub-projetos

| | Sub-projeto | Entrega | Estado |
|---|---|---|---|
| **A** | Identidade e atividade legislativa | quem é, votou, faltou, propôs, discursou | **em andamento** |
| **B** | Dinheiro | cota, benefícios, **quanto custa cada cargo**, patrimônio, doadores | não começou |
| **C** | Antecedentes | TCU, CGU, sanções, cassação, semáforo ficha limpa | não começou |
| **D** | Rede | empresas, contratos, emendas, nomeações, agenda de autoridades | não começou |
| **E** | Portal público | busca, perfil, comparador, metodologia publicada | não começou |

B, C e D dependem de A: sem resolução de identidade nada cruza entre as bases.

---

## Sub-projeto A, tarefa por tarefa

### Prontas e na `main`

- [x] **1. Esqueleto, Postgres e proveniência.** Migrações, `coleta`, `freshness`.
- [x] **2. Cliente HTTP educado.** Disjuntor que conta chamadas desistidas, não tentativas. 404 não conta como fonte doente.
- [x] **3. Camada bruta em Parquet.** Tudo derivado de UTC. `gravar` recusa `status='erro'`.
- [x] **4. Resolução de identidade.** 187 pares verificados à mão, Jaro-Winkler, aceite exige data de nascimento confirmada.
- [x] **5. Schema do núcleo e cadastro da Câmara.** 7.889 deputados de toda a história.
- [x] **6. Candidatos do TSE por era.** `cpf_hash` por HMAC com pepper fora do banco.
- [x] **7. Senado: cadastro, detalhe e mandatos.** Proveniência por campo.
- [x] **8. Pipeline de identidade e fila humana.** Tabela de decisão por par, ciclo de vida, invariante exigida em toda escrita. **10 rodadas, 4 revisões.**
- [x] **8b. Fusão de pessoa pelo CPF do TSE.** Não destrutiva, elo sempre conferido, teto de grupo.

### Em andamento

- [ ] **9. Votações, votos, orientação de bancada e mandato do deputado.** 519 testes, 4 rodadas de correção, revisão única feita. Rodada final rodando, não mergeada.

### Faltam

- [ ] **10. Eventos, presença e proposições.** Separa evento deliberativo de não deliberativo, tira licença do denominador.
- [ ] **11. Backfill retomável, freshness e CLI.** Herdou 9 pendências medidas (lista abaixo).
- [ ] **12. Portal Next.js.** Busca, perfil, linha do tempo. **É a primeira coisa que você vai poder abrir e olhar.**
- [ ] **13. Filiações, lideranças e comissões.** Herdou 4 pendências medidas.
- [ ] **14. Discursos com busca de texto integral.** `tsvector` em português, índice GIN.
- [ ] **Revisão final do branch inteiro**, no modelo mais capaz.

---

## O que você precisa providenciar, e uma demora

- [ ] **Chave da API do Portal da Transparência** (sub-projeto C). Cadastro gratuito por e-mail em `portaldatransparencia.gov.br/api-de-dados/cadastrar-email`. **Chega por e-mail, então peça com antecedência**: é a única que depende de terceiro responder.
- [ ] **Token do e-Agendas** (sub-projeto D). Login em `eagendas.cgu.gov.br`, aba "Meus tokens". **Aparece uma vez só.**
- [ ] **Cadastro no INLABS** (sub-projeto D), gratuito, para o Diário Oficial em XML.
- [ ] **Tabela de subsídio e cota, curada à mão** (sub-projeto B). Não existe em API. Cada linha citando o ato normativo e a vigência. As fontes divergem 40%: para a cota da Câmara em 2026, uma deu R$ 41.612,55 a R$ 58.474,70 e outra deu R$ 30.788,66 a R$ 45.612,53.

---

## Limites do dado, medidos, que o portal vai ter de dizer ao leitor

- [x] **CPF do TSE em 2026:** 100% das 2.630 candidaturas de SP, zero sentinela. Cruzamento com TCU e CGU funciona.
- [x] **CPF em 2020, 2016 e 2012:** publicado, 99 a 100% nas UF medidas. Vereador e prefeito dessas eleições cruzam.
- [x] **CPF em 2024: suprimido em 100% das 463.914 linhas.** É a eleição dos vereadores e prefeitos **atuais**. Semáforo acende Cinza, "não foi possível consultar".
- [x] **Situação da candidatura em 2026:** `#NE` em 100% das linhas, e é o campo que detecta candidatura indeferida. Também Cinza.
- [x] **Nem a Câmara nem o Senado publicam CPF.** O TSE é o único pivô de identidade.
- [x] **Aceite automático de identidade:** 504 de 648 deputados da legislatura 57 contra o TSE 2026 (77,8%), com **zero** aceites de data divergente. 31 na fila humana, 25 rejeitados, 88 sem candidato.
- [x] **Senado, voto fora do exercício:** 9.242 de 13.776 pares (67,1%) eram de senador com termo ativo mas **fora do exercício** na data. É por isso que a janela de exercício existe.
- [x] **Infidelidade partidária:** a Câmara publica orientação por bancada, e **o nome do bloco vem truncado**. De 5 blocos de 2025, só 2 têm composição publicada na API. Só entra o partido que o **artefato datado** nomeia; o resto fica contado e nomeado na tela, com o motivo.
- [x] **Votação "nominal" na Câmara** é "há voto individual com conteúdo", não "total maior que zero": em 2003 há 139 votações com total e sem voto individual.

---

## Dívidas registradas, com destino

### Bloqueiam o backfill pré-2010 (antes da Tarefa 11)
- [ ] Corpo sem `NR_CPF_CANDIDATO` morre com `ColumnNotFoundError` antes de a validação falar.
- [ ] `parse_candidatos` pula `*_brasil.csv` sem fallback: ano cujo zip traga só o agregado levanta erro num corpo completo.

### Identidade (antes ou durante a Tarefa 11)
- [ ] Candidato **sem data de nascimento nunca é indexado**, enquanto registro sem data é resgatado. 11,2% dos registros da Câmara não têm data. Perde aceite em silêncio.
- [ ] O revisor humano não vê o segundo candidato quando a ambiguidade dispara, e a spec prometia UF e partido como desempate que o `Registro` não carrega.
- [ ] Validar o dígito verificador do CPF em `proteger_cpf`. **Custo:** o Parquet não guarda o CPF original, de propósito, então exige recoletar todas as eras.

### Operação, da Tarefa 11
- [ ] A pós-condição da identidade é fail-closed: **uma linha ruim bloqueia a rodada inteira**, sem reparo automático.
- [ ] `resolver` carrega o ano inteiro e **todo** identificador `tse` do banco, independentemente do escopo.
- [ ] Senado dá 503 e `ReadTimeout` intermitentes; `/blocos` deu 504 por 6 minutos seguidos e o disjuntor abre em 5 falhas. Precisa de `Cliente` por id ou mais paciência.
- [ ] Rodada e tela de revisão têm **ordem de lock inversa**: deadlock é possível e o chamador deve repetir.
- [ ] `connection abort` numa rodada concorrente da suíte: **causa não medida**.
- [ ] A recusa de fusão **não é persistida**, só devolvida: o número morre com o processo.
- [ ] `candidatas` achata grupo em pares, então um hash compartilhado por 30 pessoas parece 29 pares comuns.
- [ ] **Não existe entrypoint:** nada em `src/` chama `fusao.*` nem `identidade.resolver`. Medir exige escrever a chamada.
- [ ] Quantas fusões a base real de 2026 produziria: **não medido**. É o número que diz se a Tarefa 8b resolve o problema do revisor ou só o torna possível.

### Apresentação, da Tarefa 12
- [ ] **Atribuição retirada não pode desaparecer em silêncio.** Quem leu a candidatura ali ontem precisa saber que foi retirada, não que nunca existiu. O desenho tem três estados por dentro e publica dois.
- [ ] Mostrar "em revisão desde <data>" com a coluna de instante do rebaixamento.
- [ ] Toda consulta que ler `filiacao` ou `pessoa_alias` por `pessoa_id` precisa filtrar `fundida_em`.
- [ ] Identificador `tse` **humano** na absorvida bloqueia a fusão para sempre: **os pares mais revisados são os que não se unificam**, e nada avisa o revisor.

### Tarefa 13
- [ ] O exercício real da Câmara (do `historico`) fecha duas lacunas: a pós-condição do voto não pega troca dentro da mesma UF e do mesmo termo, e o teste de mandato da Câmara é só por termo.
- [ ] Decidir se `fim` entra na chave única de `filiacao`, com dado real na mão.
- [ ] `condicao` do mandato da Câmara (titular ou suplente) vem do `historico`.
- [ ] Se orientação por liderança levantar a cobertura da infidelidade, é lá que se mede.

### Menores, não urgentes
- [ ] ~25 itens cosméticos no ledger: linha longa, import desagrupado, docstring desatualizada.

---

## Números do processo

| | |
|---|---|
| Tarefas mergeadas | 9 de 16 |
| Testes na `main` | 372; a Tarefa 9 leva para 519 |
| Migrações | 20 (com o buraco do `013`, documentado) |
| Decisões registradas no ledger | **101 rulings**, cada uma com o custo se estiver errada |
| Linhas de ledger | 3.322 |
| Rodadas de correção da Tarefa 8 | 10, com 4 revisões independentes |
| Rodadas de correção da Tarefa 9 | 4, com 1 revisão (uma por tarefa, sua decisão) |
| Defeitos graves que vieram de decisões minhas | 4 na Tarefa 8, mais 1 que sobreviveu por um rótulo meu que envelheceu |
| Erros meus de medição, nomeados e registrados | **10** |
| Vezes que um implementador me corrigiu com medição e estava certo | 5 |
