-- Rodada de correcao 4 da Tarefa 9 (Ruling 100): a orientacao de bloco so vale para o partido que o artefato
-- DATADO nomeia.
--
-- `/blocos/{id}/partidos` atesta a composicao de HOJE, e a orientacao e de uma data: aplicar a composicao de hoje a
-- um voto de 2025 pode atribuir a um deputado nomeado a posicao de um bloco em que o partido dele so entrou depois
-- (ou nunca esteve). O arquivo de orientacoes do ano e datado, e o prefixo de um partido no nome da bancada
-- ("Bl UniPpPsd..." atesta UNIAO, PP e PSD em 2025) e a unica evidencia de pertencimento na data. Os membros que a
-- abreviacao nao nomeia (a "..." esconde o resto) ficam sem evidencia e saem da atribuicao.
create table bancada_bloco_membro (
    bancada   text not null references bancada_bloco(bancada),
    sigla     text not null,           -- o partido que o prefixo nomeia, como esta em bloco_partido
    bloco_id  text not null,
    coleta_id bigint not null references coleta(id),
    primary key (bancada, sigla)
);

create or replace view vw_voto_orientacao as
with orient as (
    select o.votacao_id, o.bancada, o.orientacao, coalesce(a.sigla, upper(o.bancada)) as chave
    from orientacao o left join partido_apelido a on a.nome = upper(o.bancada)
), casado as (
    select v.id as voto_id, v.pessoa_id, v.voto, o.bancada, o.orientacao,
           case when o.chave = upper(v.partido) then 1
                when o.bancada like 'Fdr %' then 2 else 3 end as precedencia
    from voto v
    join votacao vo on vo.id = v.votacao_id and vo.casa = 'camara'
    join orient o on o.votacao_id = v.votacao_id
    where o.orientacao <> 'Liberado' and v.voto <> 'Artigo 17' and v.partido is not null
      and (o.chave = upper(v.partido)
           or (o.bancada like 'Fdr %'
               and upper(v.partido) = any (string_to_array(upper(substr(o.bancada, 5)), '-')))
           or exists (select 1 from bancada_bloco_membro m
                      where m.bancada = o.bancada and upper(m.sigla) = upper(v.partido)))
)
select distinct on (voto_id) voto_id, pessoa_id, voto, bancada, orientacao,
       case precedencia when 1 then 'partido' when 2 then 'federacao' else 'bloco' end as origem
from casado
order by voto_id, precedencia;

-- O que a composicao de hoje listaria e a abreviacao do ano nao nomeia: por bancada e partido, quantos votos de
-- deputados desse partido, nas votacoes em que a bancada orientou, ficaram sem nenhuma orientacao aplicada. O
-- leitor ve o numero e a razao.
create view vw_infidelidade_bloco_sem_evidencia_datada as
select bb.bancada, bp.sigla,
       'composicao publicada hoje em /blocos, sem evidencia de pertencimento na data' as motivo,
       count(*) as votos
from bancada_bloco bb
join bloco_partido bp on bp.bloco_id = bb.bloco_id
join orientacao o on o.bancada = bb.bancada
join voto v on v.votacao_id = o.votacao_id and upper(v.partido) = upper(bp.sigla) and v.voto <> 'Artigo 17'
where bb.bloco_id is not null
  and not exists (select 1 from bancada_bloco_membro m where m.bancada = bb.bancada and m.sigla = bp.sigla)
  and not exists (select 1 from vw_voto_orientacao x where x.voto_id = v.id)
group by bb.bancada, bp.sigla
order by bb.bancada, bp.sigla;
