-- Tarefa 10, rodada de correcao 1 (Ruling 101): o denominador so existe onde a evidencia alcanca.
--
-- Numeracao: `ls sql/` tinha ate a 022; proximo livre acima do maior em disco: 023. A 022 nao e editada.
--
-- Medido em 2026-11-05: 94 dos 648 deputados da legislatura 57 nao aparecem em nenhuma sessao deliberativa de 2025
-- (suplentes que nao assumiram). Um denominador por termo publicaria "faltou 100%" deles, que e difamacao de pessoa
-- nomeada. Entao:
--   1. o denominador existe SO para a Sessao Deliberativa do Plenario (a unica em que a fonte espera todos os
--      deputados: 129 em 2025, mediana de 472 presentes; 333 de 333 em 2023, 2025 e 2026 sao no Plenario). Comissao
--      tem membros e a fonte nao os publica: fica FORA do denominador inteiro;
--   2. so tem linha quem registrou presenca ao menos uma vez nessas sessoes, com mandato de deputado cobrindo o
--      periodo, o que exclui por construcao quem nunca assumiu;
--   3. o limite e dito na propria view (comentario abaixo);
--   4. os eventos sem nenhuma linha de presenca ficam contados em `vw_presenca_cobertura`.
-- O denominador completo, por exercicio real, fica para a Tarefa 13, que carrega `/deputados/{id}/historico`.

-- `vw_presenca` (022) continua como esta: so o numerador, em todos os tipos de evento.

create view vw_presenca_plenario as
with sessao as (
    -- Sessao Deliberativa do Plenario, nao cancelada, e com lista de presenca: sem lista a fonte nao diz quem
    -- compareceu, e contar a sessao no denominador transformaria falta de lista em falta de deputado.
    select e.id, e.data from evento e
    where e.casa = 'camara' and e.tipo = 'Sessão Deliberativa' and not e.cancelado
      and exists (select 1 from presenca p where p.evento_id = e.id)
), registro as (
    select p.pessoa_id, min(s.data) as primeira, max(s.data) as ultima, count(*) as presentes
    from presenca p join sessao s on s.id = p.evento_id
    group by p.pessoa_id
)
select r.pessoa_id,
       r.primeira                                    as primeira_presenca,
       r.ultima                                      as ultima_presenca,
       r.presentes                                   as sessoes_presente,
       d.n                                           as sessoes_no_periodo,
       round(100.0 * r.presentes / d.n, 1)           as percentual_presente
from registro r
cross join lateral (select count(*) as n from sessao s where s.data between r.primeira and r.ultima) d
where exists (select 1 from mandato m
              where m.pessoa_id = r.pessoa_id and m.cargo = 'deputado_federal'
                and r.primeira >= m.inicio and r.ultima <= coalesce(m.fim, '9999-12-31'));

comment on view vw_presenca_plenario is
    'Presenca em Sessao Deliberativa do Plenario, do primeiro ao ultimo registro de presenca da pessoa, so para quem '
    'tem ao menos um registro e mandato de deputado cobrindo o periodo. LIMITE: para quem nao tem nenhum registro, o '
    'dado nao distingue "faltou a todas" de "nunca esteve em exercicio"; por isso essa pessoa nao aparece aqui, e '
    'nenhum percentual deve ser publicado sobre ela. Dentro do periodo, falta pode ser licenca ou suplente: a fonte '
    'nao publica exercicio (vem de /deputados/{id}/historico, Tarefa 13). Comissao nao entra: a fonte nao publica '
    'os membros.';

-- Cobertura: o que a lista de presenca nao cobre, por ano e tipo de evento, com o motivo.
create view vw_presenca_cobertura as
select extract(year from e.data)::int                                                           as ano,
       e.tipo,
       e.deliberativo,
       count(*)                                                                                 as eventos,
       count(*) filter (where e.cancelado)                                                      as cancelados,
       count(*) filter (where not e.cancelado
                          and not exists (select 1 from presenca p where p.evento_id = e.id))   as sem_lista_de_presenca,
       count(*) filter (where not e.cancelado
                          and exists (select 1 from presenca p where p.evento_id = e.id))      as com_lista_de_presenca
from evento e
group by 1, 2, 3;

comment on view vw_presenca_cobertura is
    'Eventos por ano e tipo: cancelados (nao aconteceram), sem lista de presenca (a fonte nao a publicou, ou so ha '
    'ex-deputado convidado, que nao e gravado) e com lista. Evento sem lista nao e evento em que todos faltaram.';
