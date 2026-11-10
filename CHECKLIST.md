# Checklist do portal de transparência política

Estado verificado em 2026-11-06, lido do repositório e não de memória.
`main` em `a064e01` com **12 tarefas mergeadas**, **775 testes passando** (1 declaradamente pulado) e 27 migrações.

**O que mudou desde o checklist anterior:** as tarefas 9, 10 e 11 entraram na `main`. A 11 é a que mais muda a sua vida: **agora existe um comando para rodar o projeto.** E ela inverteu uma conclusão que eu tinha te dado como fato (leia "A conclusão que eu te dei errada", abaixo).

---

## O projeto inteiro: 5 sub-projetos

| | Sub-projeto | Entrega | Estado |
|---|---|---|---|
| **A** | Identidade e atividade legislativa | quem é, votou, faltou, propôs, discursou | **em andamento, 12 de 16** |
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
- [x] **8. Pipeline de identidade e fila humana.** Decisão por par, ciclo de vida, invariante exigida em toda escrita. **10 rodadas, 4 revisões.**
- [x] **8b. Fusão de pessoa pelo CPF do TSE.** Não destrutiva, elo sempre conferido, teto de grupo.
- [x] **9. Votações, votos, orientação de bancada e mandato.** Voto só entra com mandato que o cubra na data.
- [x] **10. Eventos, presença e proposições.** A view **não publica taxa de presença**: publica as partes e o maior intervalo sem presença, porque taxa sobre exercício intermitente difama.
- [x] **11. Backfill retomável, freshness e CLI.** Herdou 9 pendências medidas e fechou 19 achados de revisão. **5 rodadas de conserto, 2 revisões independentes.**

### Faltam

- [ ] **12. Portal Next.js.** Busca, perfil, linha do tempo. **É a primeira coisa que você vai poder abrir e olhar.**
- [ ] **13. Filiações, lideranças e comissões.** Herdou 5 pendências medidas.
- [ ] **14. Discursos com busca de texto integral.** `tsvector` em português, índice GIN.
- [ ] **Revisão final do branch inteiro**, no modelo mais capaz.

---

## Agora dá para rodar: os seis comandos

A Tarefa 11 fechou a lacuna que dez tarefas tinham: **nada em `src/` chamava a resolução de identidade nem a fusão.** Era por isso que tantos números apareciam como "não medido".

```bash
python -m portal.cli migrate                      # aplica as 27 migrações
python -m portal.cli collect                      # coleta a base (uma porta por vez)
python -m portal.cli load                         # promove o bruto para o núcleo
python -m portal.cli backfill --era 2018          # uma era do TSE, retomável
python -m portal.cli identity --ano 2026 --fusao  # resolve e funde, nessa ordem
python -m portal.cli freshness                    # o que o portal sabe e o que não sabe
```

O comando que eu mais quero que você rode é o último, e com a bandeira:

```bash
python -m portal.cli freshness --exigir-tudo-ok
```

Saída **0** significa "o portal sabe o que devia saber". Qualquer outra coisa ele nomeia: fonte caindo agora, fonte que nunca produziu cópia válida, recurso quebrado agora (dizendo se foi corpo ruim ou defeito nosso), e lacuna acionável com o comando que a fecha.

**`PORTAL_CPF_PEPPER` precisa estar no ambiente** para a identidade e a fusão rodarem. Sem ele o comando se recusa a rodar às cegas, de propósito. O pepper não está no repositório e não pode ser trocado sem recoletar todas as eras do TSE.

---

## A conclusão que eu te dei errada

Eu te disse que a fusão de pessoas na base real dava **zero** e que a Tarefa 8b "não resolvia o problema do revisor". Era falso, e o erro era meu.

Com seis eras carregadas e 5.205 decisões ativas: **25 `cpf_hash` provados pelos dois sistemas, 25 fundidas, zero recusas, zero grupos grandes**, e a segunda rodada dá 0 e 0 (idempotente). O caminho automático resolve **100% dos casos reais** e não manda nada para revisão humana.

A causa: os senadores em exercício foram eleitos em **2018**, e 2018 era exatamente a era que um limite meu de plausibilidade de data travava, por **uma** linha com `DT_NASCIMENTO = 1193-12-26`. Eu bloqueei a entrada, medi a ausência dela, e concluí que a funcionalidade não servia. **O zero era ausência de entrada, não ausência de caso.**

---

## O que você precisa providenciar, e uma demora

- [ ] **Chave da API do Portal da Transparência** (sub-projeto C). Cadastro gratuito por e-mail em `portaldatransparencia.gov.br/api-de-dados/cadastrar-email`. **Chega por e-mail, então peça com antecedência**: é a única que depende de terceiro responder.
- [ ] **Token do e-Agendas** (sub-projeto D). Login em `eagendas.cgu.gov.br`, aba "Meus tokens". **Aparece uma vez só.**
- [ ] **Cadastro no INLABS** (sub-projeto D), gratuito, para o Diário Oficial em XML.
- [ ] **Tabela de subsídio e cota, curada à mão** (sub-projeto B). Não existe em API. Cada linha citando o ato normativo e a vigência. As fontes divergem 40%: para a cota da Câmara em 2026, uma deu R$ 41.612,55 a R$ 58.474,70 e outra deu R$ 30.788,66 a R$ 45.612,53.

---

## Limites do dado, medidos, que o portal vai ter de dizer ao leitor

- [x] **CPF do TSE em 2026:** 100% das 2.630 candidaturas de SP, zero sentinela. Cruzamento com TCU e CGU funciona.
- [x] **CPF em 2020, 2016 e 2012:** publicado, 99 a 100% nas UF medidas.
- [x] **CPF em 2024: suprimido em 100% das 463.914 linhas.** É a eleição dos vereadores e prefeitos **atuais**. Semáforo acende Cinza.
- [x] **Situação da candidatura em 2026:** `#NE` em 100% das linhas, e é o campo que detecta candidatura indeferida. Também Cinza.
- [x] **Nem a Câmara nem o Senado publicam CPF.** O TSE é o único pivô de identidade.
- [x] **Aceite automático de identidade:** 504 de 648 deputados da legislatura 57 contra o TSE 2026 (77,8%), com **zero** aceites de data divergente.
- [x] **Presença: a fonte lista só quem esteve presente.** Não existe denominador de ausência, e 94 dos 648 deputados da legislatura 57 não aparecem em nenhuma sessão de 2025 (suplentes que não assumiram). A view publica as partes e o maior intervalo sem presença, nunca uma taxa.
- [x] **Rótulo de autoria por posição estava errado em 27% dos casos** (39 de 143 grupos medidos). Agora o rótulo é escolhido por evidência: fica a linha cujo cargo casa com mandato na data, e 574 autorias ficam marcadas como não verificadas. Nome sempre, cargo só quando verificado.
- [x] **Senado, voto fora do exercício:** 9.242 de 13.776 pares (67,1%) eram de senador com termo ativo mas **fora do exercício** na data.
- [x] **Infidelidade partidária:** o nome do bloco vem truncado, e de 5 blocos de 2025 só 2 têm composição publicada. Só entra o partido que o **artefato datado** nomeia.
- [x] **Data de nascimento podre no TSE em quatro naturezas:** fora de faixa (`1193-12-26`), formato trocado, texto que não é data (`00/00/1900`, `2508196`), e campo vazio. A linha é **gravada com a data nula** e o número vai para `coleta.datas_anuladas`: 47 nas seis eras. Uma linha podre não custa mais a era inteira.
- [x] **488 candidaturas sem data de nascimento** (47 por anulação) e **885 pessoas da Câmara sem data**, de 7.970. Candidatura sem data não é indexada, então não casa automaticamente. O `freshness` publica os dois números.

---

## Dívidas registradas, com destino

### Fechadas pela Tarefa 11

- [x] ~~Não existe entrypoint~~. Os seis comandos existem, e as 13 superfícies do `cli` têm teste.
- [x] ~~Quantas fusões a base real produziria: não medido~~. 25, todas automáticas.
- [x] ~~Corpo sem `NR_CPF_CANDIDATO` morre antes de a validação falar~~. A validação fala primeiro.
- [x] ~~`parse_candidatos` pula `*_brasil.csv` sem fallback~~. Usa o agregado quando não há CSV por UF, e usa o agregado também quando o zip é misto e incompleto, conferindo a contagem de UF pelo tipo de ano (geral 28 com ZZ, municipal 26 sem DF, porque o DF não tem municípios).
- [x] ~~A pós-condição da identidade é fail-closed, uma linha ruim bloqueia a rodada~~. `identity --reparar` libera a ligação sem prova e solta o ponteiro, e recusa explicitamente o que é julgamento de mérito.
- [x] ~~`connection abort` na suíte: causa não medida~~. Era o banco `portal_test` compartilhado entre agentes.
- [x] ~~`candidatas` achata grupo em pares~~. Esta dívida era uma afirmação minha falsa: existe teto de grupo e o tamanho é exposto.

### Operação, ainda abertas

- [ ] **A recusa de fusão não é persistida**, só devolvida: o número morre com o processo.
- [ ] **O piso de linhas de 10 das 19 eras do TSE não foi medido** (2008 para trás). Nesses anos a coleta grava `parcial` sem olhar a altura.
- [ ] **O piso das legislaturas 54 para trás não foi medido, e agora é alcançável:** `collect --ano 2015` exige a legislatura 54, e o piso de 480 pode recusá-la como corpo implausível. **Primeira coisa a medir quando alguém coletar um ano de virada antigo.**
- [ ] `resolver` carrega o ano inteiro e **todo** identificador `tse` do banco, independentemente do escopo.
- [ ] Senado dá 503 e `ReadTimeout` intermitentes; `/blocos` deu 504 por 6 minutos seguidos e o disjuntor abre em 5 falhas.
- [ ] Rodada e tela de revisão têm **ordem de lock inversa**: deadlock é possível e o chamador deve repetir. Não medido sob concorrência real.
- [ ] `identity --reparar` não tem lacuna nem portão, embora as duas consultas que o detectariam já existam. O portão responde "o portal sabe o que devia saber"; isto é "o portal publica o que não prova", e é outra pergunta.
- [ ] `load` sozinho não tem `--exigir-tudo-ok`: quem o rodar num cron não pergunta ao portão.
- [ ] `ERAS` para em 1990, e os 12 anos ímpares de 2003 a 2025 ficam fora do eixo das eras (`collect --ano` é a porta).

### Identidade

- [ ] O revisor humano não vê o segundo candidato quando a ambiguidade dispara, e a spec prometia UF e partido como desempate que o `Registro` não carrega.
- [ ] Validar o dígito verificador do CPF. **Custo:** o Parquet não guarda o CPF original, de propósito, então exige recoletar todas as eras.

### Apresentação, da Tarefa 12

- [ ] **Atribuição retirada não pode desaparecer em silêncio.** Quem leu a candidatura ali ontem precisa saber que foi retirada, não que nunca existiu.
- [ ] **Não renderizar percentual de presença** cuja estrutura de intervalo não o sustenta: 2 presenças em 2 sessões seguidas dá 100% aparente. Os números medidos estão no comentário da view.
- [ ] Mostrar "em revisão desde <data>" com a coluna de instante do rebaixamento.
- [ ] Toda consulta que ler `filiacao` ou `pessoa_alias` por `pessoa_id` precisa filtrar `fundida_em`.
- [ ] Identificador `tse` **humano** na absorvida bloqueia a fusão para sempre: **os pares mais revisados são os que não se unificam**, e nada avisa o revisor.
- [ ] A `freshness` não mostra de que dia é a cópia que o núcleo está usando: auditar isso ainda exige SQL.

### Tarefa 13

- [ ] O exercício real da Câmara (do `historico`) fecha duas lacunas: a pós-condição do voto não pega troca dentro da mesma UF e do mesmo termo, e o teste de mandato da Câmara é só por termo.
- [ ] **A guarda de mandato vira conservadora quando a 13 chegar:** hoje ela confere cobertura por mandato, e todo mandato da Câmara cobre o termo inteiro. Com `condicao` e exercício real, ela passa a precisar conferir por dia.
- [ ] Decidir se `fim` entra na chave única de `filiacao`, com dado real na mão.
- [ ] `condicao` do mandato da Câmara (titular ou suplente) vem do `historico`.
- [ ] Se orientação por liderança levantar a cobertura da infidelidade, é lá que se mede.

### Estetica e visual, decidido em 2026-11-10

A ordem e do Gabriel: **usabilidade primeiro, melhoria visual depois.** Nada desta secao bloqueia
leitura, e e por isso que ela vem depois.

- [ ] **Foto de cada politico, quando a fonte publicar.** O Senado publica: o campo
  `UrlFotoParlamentar` vem no proprio payload do parlamentar, medido em 2026-11-10
  (`http://www.senado.leg.br/senadores/img/fotos-oficiais/senador5672.jpg`). **Nenhuma camada deste
  projeto coleta nem guarda esse campo hoje:** `grep -i foto` em `src`, `sql` e `web` nao devolve
  uma linha. O lado da Camara ficou **nao verificado**, e isto e medicao e nao fato sobre a API: ela
  devolveu 503 em quatro tentativas, nas duas rotas, no dia da medicao.
  A decisao a tomar antes de por na tela nao e de codigo: o portal **aponta** para a imagem no
  servidor da casa, com link direto, ou **copia** a imagem para a camada bruta como qualquer outro
  fato, com `coleta_id` e hora da copia? Apontar vaza o leitor para o `senado.leg.br` e quebra em
  silencio quando eles mudarem o caminho. Copiar e o que a regra do projeto manda, porque e o que
  torna a imagem citavel, e custa armazenamento e uma leitura da licenca de uso da imagem oficial.
- [ ] **O visual por inteiro.** A tela hoje e HTML quase sem estilo.

### Menores, nao urgentes

- [ ] ~25 itens cosméticos no ledger: linha longa, import desagrupado, docstring desatualizada.

---

## Números do processo

| | |
|---|---|
| Tarefas mergeadas | **14 de 15** (a 14 esta em branch, commitada e sem revisao) |
| Testes na `main` | **831**, mais 1 pulado que exige a camada bruta real |
| Migrações | **35** na `main` (com o buraco do `013`, documentado), 36 no branch da 14 |
| Decisões registradas no ledger | **154 rulings** distintas, até a 156, cada uma com o custo se estiver errada |
| Linhas de ledger | **5.442** |
| Rodadas de correção da Tarefa 8 | 10, com 4 revisões independentes |
| Rodadas de correção da Tarefa 11 | 5 mais adjudicação, com 2 revisões |
| Achados de revisão fechados na Tarefa 11 | **19** (13 na primeira revisão, 6 na re-revisão) |
| Formas de cobertura falsa catalogadas | **10**, cada uma com o caso real que a gerou |
| Defeitos graves que vieram de decisões minhas | 4 na Tarefa 8, mais 1 que sobreviveu por um rótulo meu que envelheceu |
| Erros meus de medição, nomeados e registrados | **22** |
| Vezes que medição de implementador ou revisor me corrigiu | **15**, e nas 15 eu estava errado |
