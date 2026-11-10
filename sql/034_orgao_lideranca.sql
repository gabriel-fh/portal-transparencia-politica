-- Tarefa 13: filiacao partidaria, liderancas e composicao de comissoes.
--
-- NUMERACAO (Ruling 128). O plano mandava criar `009_orgao_lideranca.sql`, e
-- `009_identidade_decisao.sql` ja existe e ja foi aplicada em todo banco deste projeto. Um segundo
-- arquivo comecando em `009` ordenaria por nome entre a 009 e a 010, entao num banco NOVO ele
-- aplicaria ANTES da 017, que e onde moram `votacao`, `voto` e `orgao` como coluna de texto. As
-- migracoes no disco sao 001 a 012 e 014 a 033; o proximo livre acima do maior e 034. A 013 continua
-- um buraco de proposito e NAO se preenche (Ruling 90, citado na 015): preenche-la mudaria a ordem
-- de aplicacao de um banco novo em relacao a todo banco que ja existe.

-- ---------------------------------------------------------------------------------------------
-- 1. A soma de verificacao das migracoes (Ruling 134)
--
-- O QUE ESTE SILENCIO CUSTOU, medido nesta sessao: a 004 foi aplicada em 2026-11-05 01:34:07 UTC, o
-- commit 966371f editou esse arquivo nove minutos depois, e `migrate` passou a morrer com
-- `UndefinedObject: constraint "candidatura_ano_turno_sq_candidato_key" does not exist` sem dizer
-- uma palavra sobre a causa. O banco `portal` teve de ser derrubado e recriado para destravar.
--
-- A coluna guarda a soma do TEXTO do arquivo com as quebras de linha normalizadas para `\n`, nunca
-- dos bytes crus: `core.autocrlf=true` nesta arvore, entao os bytes no disco nao sao os bytes no git
-- e variam por checkout. Somar os bytes crus faria todo checkout em outra plataforma acusar alarme
-- falso. A normalizacao mora em `db._soma_da_migracao`, que e a UNICA definicao.
--
-- As linhas que ja existem nao tem soma, e recusar todas quebraria todo banco que existe: a primeira
-- rodada depois desta migracao PREENCHE a soma das ja aplicadas a partir do arquivo de hoje. Essa
-- confianca e retroativa e nao prova nada sobre o passado; e o preco de chegar tarde, e esta escrito
-- aqui para quem ler o banco saber que a soma de uma migracao antiga afirma "igual ao arquivo de
-- quando a 034 rodou", nao "igual ao arquivo de quando ela foi aplicada".
alter table schema_migracao add column soma text;

comment on column schema_migracao.soma is
    'sha256 (hex) do texto da migracao com as quebras de linha normalizadas para \n. Preenchida por '
    'db.migrate; quando uma migracao JA APLICADA diverge do arquivo no disco, `migrate` RECUSA rodar '
    'e nomeia o arquivo, porque a regra violada e "nunca edite migracao que ja rodou". Nula so em '
    'linha anterior a 034 cuja migracao sumiu do disco. A soma das demais linhas antigas foi '
    'preenchida RETROATIVAMENTE na primeira rodada depois da 034, a partir do arquivo daquele dia: '
    'ela nao prova que o arquivo nao mudou antes disso.';

-- ---------------------------------------------------------------------------------------------
-- 2. Orgao e composicao
--
-- `orgao` e um colegiado (comissao, mesa, conselho) OU uma unidade de lideranca, e `orgao_membro` e
-- quem ocupa um cargo nele, com periodo. As duas casas publicam as duas coisas em quatro recursos
-- diferentes, e e por isso que a chave e (sistema, id_externo) e nao (casa, id_externo):
--
--   sistema  id_externo              recurso que o produz
--   camara   <id>                    GET /orgaos e orgaosDeputados-L{n}.csv (mesmo namespace da fonte)
--   camara   bancada:<chave>         GET /legislaturas/{n}/lideres (a bancada liderada)
--   senado   comissao:<codigo>       GET /senador/{codigo}/comissoes
--   senado   lideranca:<tipo>:<ref>  GET /composicao/lideranca (a unidade de lideranca)
--
-- `sistema` e QUEM PUBLICA e `casa` e ONDE O ORGAO FUNCIONA, e os dois divergem de verdade: medido em
-- 2026-11-06, 219 dos 292 registros de `/composicao/lideranca` tem `casa = 'CD'`, ou seja o Senado
-- publica a lideranca de partido NA CAMARA. Sem as duas colunas, ou a casa mente ou a fonte some.
--
-- O PREFIXO NO `id_externo` NAO E DECORACAO: a bancada liderada na Camara e identificada pela uri do
-- PARTIDO (.../partidos/36814), que e outro namespace numerico; sem prefixo, o partido 36814 e o
-- orgao 36814 colidiriam na mesma chave e o portal juntaria dois corpos distintos.
--
-- `casa` E `tipo` SAO NULOS QUANDO A FONTE NAO OS PUBLICA, e as duas nulidades foram medidas em
-- 2026-11-06, nao supostas:
--
-- - `tipo`: `GET /orgaos` traz 1659 orgaos com `tipoOrgao` em 21 valores, mas 59 dos 215 orgaos que
--   aparecem em `orgaosDeputados-L57.csv` NAO estao em `/orgaos`, e o CSV nao tem coluna de tipo.
--   Com `not null`, a carga da composicao teria de inventar um tipo para esses 59 ou recusar a
--   participacao de 59 orgaos reais.
-- - `casa`: a API da Camara NAO publica casa nenhuma. Derivar a casa de `tipoOrgao` seria regra
--   inventada aqui, e ela nao e necessaria: 6 dos 21 tipos NOMEIAM o Congresso ('Órgão do Congresso
--   Nacional', 'Comissão Mista', 'Comissão Mista Permanente', 'Comissão Mista Especial', 'Comissão
--   Representativa do CN', 'Comissão Parlamentar Mista de Inquérito'), entao o fato esta em `tipo`,
--   verbatim da fonte. O Senado, ao contrario, publica a casa como campo ('CD', 'SF', 'CN'), e e so
--   dele que esta coluna e preenchida.
create table orgao (
    id         bigserial primary key,
    sistema    text not null check (sistema in ('camara', 'senado')),   -- quem publica
    casa       text check (casa in ('camara', 'senado', 'congresso')),  -- onde funciona; nulo se a fonte nao diz
    id_externo text not null,
    sigla      text,
    nome       text not null,
    tipo       text,               -- vocabulario da fonte ('Comissão Permanente', 'Liderança de Partido...')
    coleta_id  bigint not null references coleta(id),
    unique (sistema, id_externo)
);

comment on table orgao is
    'Colegiado (comissao, mesa, conselho) ou unidade de lideranca das duas casas. `sistema` e quem '
    'publica, `casa` e onde o orgao funciona, e os dois divergem: o Senado publica lideranca de '
    'partido na Camara (219 de 292 registros medidos em 2026-11-06). `casa` e `tipo` sao nulos '
    'quando a fonte do corpo nao os publica: a API da Camara nao traz casa, e 59 dos 215 orgaos de '
    'orgaosDeputados-L57.csv nao estao em GET /orgaos, que e o unico recurso dela com tipo.';

-- A chave INCLUI `fim`, e isso e decisao com medicao, nao gosto. Medido em orgaosDeputados-L57.csv
-- (2026-11-06, 13343 linhas): 16 grupos tem a MESMA (orgao, deputado, cargo, dataInicio) com `fim`
-- diferente, sempre uma linha aberta e uma fechada; com `fim` na chave, zero repeticao. Colapsar os
-- 16 grupos com `do update set fim = ...` seria ESCOLHER qual fim vale, que e o julgamento que o
-- Ruling 92 ja recusou para `filiacao`: as duas linhas ficam, nenhuma e escolhida, e quem audita ve
-- a contradicao da fonte em vez de um valor sorteado pela ordem da carga.
--
-- `nulls not distinct` porque `fim` nulo (mandato em aberto) e o caso COMUM, nao a excecao: 3078 das
-- 13343 linhas medidas. Sem isso, cada recarga inseriria de novo toda linha aberta.
create table orgao_membro (
    id        bigserial primary key,
    orgao_id  bigint not null references orgao(id),
    pessoa_id bigint not null references pessoa(id),
    cargo     text not null,         -- vocabulario da fonte: 'Titular', 'Suplente', 'Presidente', 'Líder'...
    inicio    date not null,
    fim       date,
    coleta_id bigint not null references coleta(id),
    unique nulls not distinct (orgao_id, pessoa_id, cargo, inicio, fim)
);
create index orgao_membro_pessoa_ix on orgao_membro (pessoa_id);
create index orgao_membro_orgao_ix on orgao_membro (orgao_id);

comment on column orgao_membro.fim is
    'Nulo e participacao em aberto (3078 de 13343 linhas medidas em orgaosDeputados-L57.csv). Entra '
    'na chave unica porque a MESMA fonte publica a mesma participacao aberta e fechada em 16 grupos '
    'medidos: as duas linhas ficam (Ruling 92), em vez de a carga escolher qual fim vale.';

-- ---------------------------------------------------------------------------------------------
-- 3. vw_trocas_partido (Ruling 129)
--
-- `trocas` conta TRANSICOES, nao partidos distintos. O plano definia
-- `trocas = cardinality(array_agg(distinct partido)) - 1`, e isso SUBCONTA O RETORNO: quem sai de A
-- para B e depois volta para A trocou duas vezes, e `distinct` ve dois partidos e responde uma
-- troca. Trocar e voltar e movimento comum na politica brasileira e e exatamente o fato que o
-- leitor quer ver. Medido na fonte em 2026-11-06, o senador 5672 (Alan Rick) tem a sequencia
-- REPUBLICANOS, DEM, UNIÃO, REPUBLICANOS: 3 transicoes e 3 partidos distintos, entao a definicao do
-- plano responderia 2.
--
-- `partidos` e a SEQUENCIA cronologica das filiacoes, um elemento por linha de `filiacao`, nao o
-- conjunto: `A, A` (re-filiacao ao mesmo partido depois de um intervalo, que a fonte publica como
-- duas linhas) da `trocas = 0` e `cardinality = 2`.
--
-- A ORDEM TEM DE SER TOTAL, senao `lag` compara pares diferentes a cada execucao: `inicio` sozinho
-- empata, e a chave unica da 004 e (pessoa_id, partido, inicio), entao (inicio, partido) desempata
-- sem sobrar caso. `nulls first` porque filiacao sem inicio (a 004 permite) e a mais antiga que se
-- conhece, nao a mais nova.
create view vw_trocas_partido as
with sequencia as (
    select pessoa_id,
           partido,
           row_number() over (partition by pessoa_id order by inicio nulls first, partido) as ordem,
           lag(partido) over (partition by pessoa_id order by inicio nulls first, partido) as anterior
    from filiacao
)
select pessoa_id,
       count(*) filter (where anterior is not null and anterior is distinct from partido) as trocas,
       array_agg(partido order by ordem) as partidos
from sequencia
group by pessoa_id;

comment on view vw_trocas_partido is
    'Por pessoa: `partidos` e a sequencia cronologica das filiacoes (uma entrada por linha de '
    'filiacao, repeticao inclusa) e `trocas` conta os pares adjacentes em que o partido MUDA. '
    'A, B, A da 2 trocas e 3 partidos; A, A da 0 trocas e 2 partidos. Contar partidos distintos '
    'menos um subcontaria o retorno ao partido anterior, que e o caso que o leitor procura.';

-- ---------------------------------------------------------------------------------------------
-- 4. As duas tabelas novas entram em `vw_freshness_nucleo`
--
-- ACHADO DESTA TAREFA, medido em 2026-11-06. O apendice (Ruling 136) afirmava que a view da Tarefa
-- 12 "lista por REGRA (toda tabela que referencia coleta), nao por julgamento", e que as tabelas
-- novas entrariam nela AUTOMATICAMENTE. Elas nao entram: a regra esta no COMENTARIO e na conferencia
-- (web/tests/frescor.spec.ts deriva a lista do information_schema), mas a uniao da 032 e uma lista
-- ESCRITA A MAO de 21 tabelas. Quem adiciona tabela com `coleta_id` e nao mexe na view publica um
-- frescor que ignora a propria carga nova. Com `orgao` e `orgao_membro` a conta correta passa a ser
-- 23 tabelas e 24 colunas (`pessoa` entra com `coleta_id` e com `nascimento_coleta_id`).
--
-- `create or replace view` preserva dependencia, dono e permissao, e e como a 032 corrigiu a 029: a
-- 029, a 031 e a 032 nao sao editadas.
create or replace view vw_freshness_nucleo as
with usada as (
    -- pessoa entra duas vezes: a coluna do cadastro e a da proveniencia do grupo de nascimento
    -- (migracao 007), que pode vir de outra coleta
    select distinct coleta_id from pessoa
    union select distinct coalesce(nascimento_coleta_id, coleta_id) from pessoa
    union select distinct coleta_id from pessoa_alias
    union select distinct coleta_id from pessoa_identificador
    union select distinct coleta_id from mandato
    union select distinct coleta_id from mandato_exercicio
    union select distinct coleta_id from candidatura
    union select distinct coleta_id from filiacao
    union select distinct coleta_id from votacao
    union select distinct coleta_id from voto
    union select distinct coleta_id from orientacao
    union select distinct coleta_id from evento
    union select distinct coleta_id from presenca
    union select distinct coleta_id from proposicao
    union select distinct coleta_id from proposicao_autoria
    union select distinct coleta_id from proposicao_tema
    -- as seis que a 029 nao listava
    union select distinct coleta_id from bancada_bloco
    union select distinct coleta_id from bancada_bloco_membro
    union select distinct coleta_id from bloco_partido
    union select distinct coleta_id from fila_identidade
    union select distinct coleta_id from identidade_decisao
    union select distinct coleta_id from pessoa_fusao
    -- as duas da Tarefa 13
    union select distinct coleta_id from orgao
    union select distinct coleta_id from orgao_membro
)
select c.fonte,
       max(c.dt_coleta) as copia_no_nucleo,
       count(*)         as coletas_no_nucleo
from usada u join coleta c on c.id = u.coleta_id
group by c.fonte;

comment on view vw_freshness_nucleo is
    'De quando e a copia que o NUCLEO esta usando, por fonte: a coleta mais nova entre as que '
    'alguma tabela do nucleo referencia. Diferente de freshness.ultima_coleta_ok, que e a ultima '
    'COLETA: coleta nova sem carga faz as duas divergirem, e o leitor do portal nao tem como notar '
    'sozinho. `coletas_no_nucleo` conta COLETAS distintas referenciadas daquela fonte, nao tabelas. '
    'A REGRA DA UNIAO E "toda tabela que referencia coleta", sem excecao e sem julgamento de '
    'relevancia: 23 tabelas, 24 colunas (pessoa entra com coleta_id e com nascimento_coleta_id). '
    'A regra NAO se aplica sozinha, e a 034 mediu isso: a uniao e lista escrita a mao, entao tabela '
    'nova com coleta_id precisa ser ACRESCENTADA aqui por quem a cria. O que avisa e o gate do '
    'portal (web/tests/frescor.spec.ts), que deriva a MESMA lista do information_schema e compara '
    'fonte a fonte, e ele so acusa quando a fixture tem linha na tabela esquecida. A 029 listava 15 '
    'e divergia no dado real (camara_api dava 3 contra 5: as coletas de bloco_589 e bloco_590 so '
    'sao referenciadas por bloco_partido). Fonte ausente aqui e fonte coletada e nunca carregada.';
