-- Rodada de correcao 3 da Tarefa 9 (Ruling 99): orientacao por BLOCO, so onde a API publica a composicao.
--
-- bloco_partido: a composicao que a API da Camara publica em /blocos/{id} e /blocos/{id}/partidos, um partido
-- por linha. So entram os blocos de BLOCOS_COM_RECURSO (589 e 590), cada um citando o recurso que o confirma.
create table bloco_partido (
    bloco_id   text not null,
    legislatura int not null,
    bloco_nome text not null,         -- o nome da fonte lista os membros na ordem em que a orientacao os abrevia
    sigla      text not null,
    -- de onde veio o membro: 'partidos' (a lista /blocos/{id}/partidos) ou 'nome' (o campo nome do bloco, quando a
    -- lista vem vazia: medido no 590). Os dois sao campos da fonte; a origem fica para o leitor ver.
    origem     text not null check (origem in ('partidos', 'nome')),
    coleta_id  bigint not null references coleta(id),
    primary key (bloco_id, sigla)
);

-- bancada_bloco: o que a carga de orientacoes concluiu de cada bancada de bloco ("Bl ..."). `bloco_id` nulo
-- significa SEM COMPOSICAO PUBLICADA (nao ha recurso na API) e `motivo` diz por que; nao e erro, e o que fica de
-- fora e aparece em vw_infidelidade_bloco_sem_composicao. `bloco_id` preenchido e uma ligacao conferida: a
-- abreviacao casou com UM so bloco com recurso, e nenhum membro dele tem linha propria na mesma votacao.
create table bancada_bloco (
    bancada   text primary key,
    bloco_id  text,
    motivo    text,
    coleta_id bigint not null references coleta(id),
    check ((bloco_id is null) = (motivo is not null))
);

-- Apelidos de partido que a fonte escreve na bancada (a 019 os tinha inline; fica uma definicao so, porque a
-- guarda da carga de orientacoes e a view precisam concordar).
create view partido_apelido (nome, sigla) as
values ('SOLIDARIED', 'SOLIDARIEDADE'), ('REPUBLICAN', 'REPUBLICANOS'), ('PODEMOS', 'PODE');

-- Base comum: um voto da Camara com a orientacao que se aplica a ele, e de onde ela veio. A orientacao do
-- PROPRIO partido vence a da federacao, e esta vence a do bloco (a mais especifica primeiro).
create view vw_voto_orientacao as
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
           or exists (select 1 from bancada_bloco bb join bloco_partido bp on bp.bloco_id = bb.bloco_id
                      where bb.bancada = o.bancada and upper(bp.sigla) = upper(v.partido)))
)
select distinct on (voto_id) voto_id, pessoa_id, voto, bancada, orientacao,
       case precedencia when 1 then 'partido' when 2 then 'federacao' else 'bloco' end as origem
from casado
order by voto_id, precedencia;

create or replace view vw_infidelidade as
select pessoa_id,
       count(*)                                                          as votos_com_orientacao_definida,
       count(*) filter (where voto <> orientacao and voto <> 'Abstenção') as votos_contra_orientacao,
       count(*) filter (where voto = 'Abstenção')                         as votos_abstencao_com_orientacao
from vw_voto_orientacao
group by pessoa_id;

-- O que ficou de fora por causa de bloco, com nome e motivo: por bancada de bloco sem composicao publicada, em
-- quantas votacoes ela orientou e quantos votos dessas votacoes ficaram SEM nenhuma orientacao aplicada (um
-- LIMITE SUPERIOR do que ela esconderia: sem a composicao nao ha como saber quais desses votos eram do bloco).
create view vw_infidelidade_bloco_sem_composicao as
select bb.bancada, bb.motivo,
       (select count(*) from orientacao o where o.bancada = bb.bancada)                       as votacoes,
       (select count(*) from voto v join votacao vo on vo.id = v.votacao_id and vo.casa = 'camara'
         where v.voto <> 'Artigo 17'
           and v.votacao_id in (select o.votacao_id from orientacao o where o.bancada = bb.bancada)
           and not exists (select 1 from vw_voto_orientacao x where x.voto_id = v.id))        as votos_sem_orientacao_nessas_votacoes
from bancada_bloco bb
where bb.bloco_id is null
order by bb.bancada;
