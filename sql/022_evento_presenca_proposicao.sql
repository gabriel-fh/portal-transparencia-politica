-- Tarefa 10: eventos, presenca de deputado em evento, proposicoes e autoria.
--
-- Numeracao: `ls sql/` tinha 001 a 012 e 014 a 021 (a 013 e um buraco que NAO se preenche, ver a 015). O plano
-- mandava editar `006_legislativo.sql` ou criar `007_presenca_proposicao.sql`, os dois ocupados e o primeiro
-- ja aplicado (migracao aplicada nunca se edita). Proximo livre acima do maior em disco: 022.

-- Um evento da Camara (sessao, reuniao de comissao, audiencia...). `(casa, id_externo)` e a chave da fonte.
-- `deliberativo` sai do TIPO do evento (`descricaoTipo`), por uma tabela fechada em `camara.TIPOS_DE_EVENTO`
-- (a referencia `/referencias/eventos/codTipoEvento` so traz o nome do tipo, nao diz quais deliberam). Quer
-- dizer "o tipo admite deliberacao", e nao "houve votacao".
create table evento (
    id          bigserial primary key,
    casa        text not null check (casa in ('camara', 'senado')),
    id_externo  text not null,
    data        date not null,              -- dia do evento, hora local de Brasilia
    data_hora   timestamp not null,         -- dataHoraInicio da fonte, sem fuso
    tipo        text not null,              -- descricaoTipo da fonte
    situacao    text not null,              -- Encerrada, Encerrada (Final), Cancelada, Suspensa...
    descricao   text,
    deliberativo boolean not null,
    -- Evento cancelado nao aconteceu. A fonte ainda lista presenca em alguns (116 linhas em 2025), e a view
    -- nao as conta.
    cancelado   boolean generated always as (situacao = 'Cancelada') stored,
    coleta_id   bigint not null references coleta(id),
    unique (casa, id_externo)
);
create index evento_data_ix on evento (data);

-- Presenca REGISTRADA de um deputado num evento. A fonte (`eventosPresencaDeputados`) lista so quem
-- compareceu: nao existe linha de ausencia, e portanto nao existe "faltou" nesta tabela. Pessoa sem mandato
-- de deputado na data do evento (ex-deputado convidado, homenageado) nao entra: `carregar_presenca` a conta em
-- `coleta.descartados` e confere, dentro da transacao, que toda linha gravada tem mandato ativo na data.
create table presenca (
    id        bigserial primary key,
    evento_id bigint not null references evento(id),
    pessoa_id bigint not null references pessoa(id),
    coleta_id bigint not null references coleta(id),
    unique (evento_id, pessoa_id)
);
create index presenca_pessoa_ix on presenca (pessoa_id);

create table proposicao (
    id              bigserial primary key,
    casa            text not null check (casa in ('camara', 'senado')),
    id_externo      text not null,
    sigla_tipo      text not null,
    numero          int,
    ano             int,                    -- a fonte grava 0 em emenda e similares: sentinela, vira NULL
    ementa          text,
    data_apresentacao date not null,
    coleta_id       bigint not null references coleta(id),
    unique (casa, id_externo)
);
create index proposicao_data_ix on proposicao (data_apresentacao);

-- Autoria. Um AUTOR NEM SEMPRE E PESSOA: a fonte traz Poder Executivo, comissao, o Senado, bancada, partido.
-- Esses entram com `pessoa_id` NULO, com o nome e o tipo que a fonte da (Ruling 51: descartar a linha
-- apagaria a autoria de toda proposicao do Executivo). A chave e `(proposicao_id, ordem)`: `ordemAssinatura`
-- e unico por proposicao em todos os anos medidos (2003 a 2026).
--
-- Quem e deputado (`codigo_tipo_autor` 10000) TEM de resolver para pessoa, e o banco recusa o contrario.
-- Senador (20000) NAO tem identificador da Camara na maioria das linhas (2084 de 2131 em 2025): fica com
-- `pessoa_id` nulo e o nome da fonte em `nome_autor`; ligar por nome seria inventar identidade.
create table proposicao_autoria (
    id                bigserial primary key,
    proposicao_id     bigint not null references proposicao(id),
    ordem             int not null,
    pessoa_id         bigint references pessoa(id),
    codigo_tipo_autor text not null,        -- codTipoAutor: 10000 Deputado(a), 20000 Senador(a), 30000 Poder Executivo...
    tipo_autor        text not null,
    nome_autor        text not null,
    partido           text,
    uf                text,
    proponente        boolean not null,
    coleta_id         bigint not null references coleta(id),
    unique (proposicao_id, ordem),
    check (codigo_tipo_autor <> '10000' or pessoa_id is not null)
);
-- A fonte lista a mesma pessoa duas vezes na mesma proposicao (a mesma pessoa como Senador(a) e Deputado(a):
-- 54 grupos em 2025, 89 em 2026). Uma pessoa autora uma vez: a carga consolida, e o banco impede o contrario.
create unique index proposicao_autoria_pessoa_ux on proposicao_autoria (proposicao_id, pessoa_id)
    where pessoa_id is not null;
create index proposicao_autoria_pessoa_ix on proposicao_autoria (pessoa_id) where pessoa_id is not null;

create table proposicao_tema (
    id            bigserial primary key,
    proposicao_id bigint not null references proposicao(id),
    codigo_tema   int not null,
    tema          text not null,
    relevancia    int not null,
    coleta_id     bigint not null references coleta(id),
    -- `relevancia` na chave: medido em 2006, a fonte lista o mesmo tema duas vezes na proposicao 312721 com
    -- relevancia 0 e 2 (1 caso em 24 anos). Escolher uma seria julgamento, entao as duas linhas ficam.
    unique (proposicao_id, codigo_tema, relevancia)
);

-- Presenca REGISTRADA por pessoa, separada por tipo de evento. Deliberadamente SEM denominador.
--
-- O plano pedia `eventos_total`, `deliberativos_total` e a licenca fora do denominador. Medido em 2026-11-05,
-- a fonte nao permite isso sem inventar:
--   1. `eventosPresencaDeputados` lista so presentes (5 colunas, nenhuma de ausencia): a falta e inferida.
--   2. Evento de comissao tem membros, e a fonte nao publica quem e membro: o denominador de uma pessoa em
--      reuniao de comissao e desconhecido. So a sessao deliberativa do Plenario espera todos os deputados.
--   3. Quem esta em exercicio numa data vem de `/deputados/{id}/historico` (Tarefa 13). `mandato` guarda o
--      TERMO: 94 dos 648 deputados da legislatura 57 nao aparecem em nenhuma sessao deliberativa de 2025
--      (suplentes que nao assumiram), e um denominador por termo publicaria "faltou 100%" deles.
--   4. A licenca de deputado vive no mesmo `historico`. A do senador existe (`/senador/{codigo}/licencas`),
--      mas o Senado nao tem fonte de evento e presenca nesta tarefa.
-- Entao a view diz so o que a fonte diz: em quantos eventos nao cancelados cada pessoa REGISTROU presenca.
create view vw_presenca as
select p.pessoa_id,
       count(*) filter (where e.deliberativo)     as deliberativos_presente,
       count(*) filter (where not e.deliberativo) as outros_presente,
       count(*)                                   as eventos_presente
from presenca p
join evento e on e.id = p.evento_id
where not e.cancelado
group by p.pessoa_id;
