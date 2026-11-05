-- Tarefa 10, rodada de correcao 2 (Ruling 102): a view nao publica taxa, publica as partes e a estrutura do intervalo.
--
-- Numeracao: a 023 e a maior em disco; proximo livre: 024. A 023 nao e editada.
--
-- Medido em 2026-11-05 (2025, legislatura 57): o periodo inferido dos proprios registros e um proxy ruim para a janela
-- de exercicio. Quem tem 2 presencas em 11/03 e 25/11 tem um periodo de 98 sessoes e talvez duas semanas de exercicio.
-- A evidencia sustenta "esteve presente em N sessoes"; nao sustenta "era esperada em M", porque a janela de exercicio
-- (/deputados/{id}/historico, Tarefa 13) ainda nao existe. Entao nao ha taxa nesta view.

drop view vw_presenca_plenario;

create view vw_presenca_plenario as
with sessao as (
    -- Sessao Deliberativa do Plenario, nao cancelada, com lista de presenca; `ordem` numera as sessoes no tempo
    select e.id, e.data, row_number() over (order by e.data_hora, e.id) as ordem
    from evento e
    where e.casa = 'camara' and e.tipo = 'Sessão Deliberativa' and not e.cancelado
      and exists (select 1 from presenca p where p.evento_id = e.id)
), marca as (
    select p.pessoa_id, s.data, s.ordem,
           lag(s.ordem) over (partition by p.pessoa_id order by s.ordem) as ordem_anterior
    from presenca p join sessao s on s.id = p.evento_id
), registro as (
    select pessoa_id,
           min(data) as primeira, max(data) as ultima, min(ordem) as ordem_primeira, max(ordem) as ordem_ultima,
           count(*) as presencas,
           -- sessoes seguidas, entre duas presencas, em que a pessoa nao aparece (0 se nunca faltou entre elas)
           coalesce(max(ordem - ordem_anterior - 1), 0) as maior_intervalo_sem_presenca
    from marca group by pessoa_id
)
select r.pessoa_id, r.presencas,
       (select count(*) from sessao s where s.ordem between r.ordem_primeira and r.ordem_ultima) as sessoes_no_periodo,
       r.primeira, r.ultima, r.maior_intervalo_sem_presenca
from registro r
where exists (select 1 from mandato m
              where m.pessoa_id = r.pessoa_id and m.cargo = 'deputado_federal'
                and r.primeira >= m.inicio and r.ultima <= coalesce(m.fim, '9999-12-31'));

comment on view vw_presenca_plenario is
    'Presenca registrada em Sessao Deliberativa do Plenario: presencas, sessoes_no_periodo (do primeiro ao ultimo '
    'registro da pessoa), primeira, ultima e maior_intervalo_sem_presenca (em SESSOES, entre duas presencas). NAO HA '
    'TAXA: presencas / sessoes_no_periodo nao e publicavel, porque o periodo inferido dos registros nao e a janela de '
    'exercicio (/deputados/{id}/historico, Tarefa 13). REGRA PARA A APRESENTACAO (Tarefa 12): nao renderizar percentual '
    'de linha cuja estrutura de intervalo nao o sustenta; o corte e decisao de la, com esta evidencia na mao. Medido em '
    '2025 (legislatura 57): 554 pessoas com linha, 15 com menos de 10 presencas, 7 com presencas/periodo abaixo de 50%, '
    'e o pior com 2 presencas em 98 sessoes entre 11/03 e 25/11. LIMITE: quem nao tem nenhum registro nao aparece, e o '
    'dado nao distingue "faltou a todas" de "nunca esteve em exercicio". Comissao nao entra: a fonte nao publica os '
    'membros.';
