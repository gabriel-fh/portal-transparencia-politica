-- Tarefa 12, rodada de conserto 1 (Ruling 121): a RAZAO de nao haver orientacao passa a ser dado,
-- e nao uma bandeira que a tela recalcula.
--
-- Numeracao (Ruling 87): `ls sql/` da 029 como maior em disco; proximo livre acima dela: 030. O
-- buraco do 013 continua vazio, e as migracoes 001 a 029 nao sao editadas.
--
-- O DEFEITO QUE ESTA MIGRACAO EXISTE PARA FECHAR, medido em 2026-11-06 no banco de medicao:
-- a Tarefa 12 publicou "O partido nao orientou nesta votacao" em **2.906 linhas de voto, de 613
-- pessoas nomeadas**, e nessas linhas a frase e FALSA nas duas metades. O portal decidia o estado
-- por `exists (select 1 from orientacao where votacao_id = ...)`, em TypeScript, e
-- `vw_voto_orientacao` deixa de produzir linha por CINCO razoes diferentes:
--
--   1. `o.orientacao <> 'Liberado'`: a bancada ORIENTOU, e orientou LIBERAR o voto. 2.751 votos;
--   2. `v.voto <> 'Artigo 17'`: a pessoa presidiu a sessao e nao votou. 716 votos, dos quais 155
--      tem orientacao da propria bancada (153 nao liberadas e 2 liberadas);
--   3. `vo.casa = 'camara'`: o Senado nao tem orientacao de bancada publicada (0 votos do Senado no
--      banco de medicao hoje, entao este caso nao foi visto acontecer, so lido na view da 021);
--   4. `v.partido is not null`: a fonte nao publica o partido do voto (0 casos hoje, e a coluna e
--      anulavel, entao o estado e possivel);
--   5. nenhuma linha de `orientacao` na votacao: a lacuna e NOSSA. 196.754 votos.
--
-- Duas definicoes do mesmo predicado, uma em SQL e outra em TypeScript, divergem, e divergiram.
-- Entao o predicado passa a existir UMA vez, aqui, e a tela so escolhe a frase.
--
-- A 021 NAO E EDITADA (ela ja rodou). `vw_voto_orientacao` e REDEFINIDA por `create or replace`,
-- que e o mesmo idioma que a 019, a 020 e a 021 usaram: as colunas ficam identicas, em nome, tipo e
-- ordem, entao `vw_infidelidade` e as outras tres leitoras continuam validas sem recriacao.

-- ---------------------------------------------------------------------------------------------
-- A BASE: todo casamento entre um voto e uma bancada que orientou naquela votacao, sem filtrar
-- nada que seja interpretacao. E a unica copia do predicado de casamento que o banco tem.
-- ---------------------------------------------------------------------------------------------
create view vw_voto_bancada as
with orient as (
    select o.votacao_id, o.bancada, o.orientacao, coalesce(a.sigla, upper(o.bancada)) as chave
    from orientacao o left join partido_apelido a on a.nome = upper(o.bancada)
)
select v.id as voto_id, v.pessoa_id, v.voto, v.partido, o.bancada, o.orientacao,
       -- a mais especifica vence: partido proprio, depois federacao, depois bloco
       case when o.chave = upper(v.partido) then 1
            when o.bancada like 'Fdr %' then 2 else 3 end as precedencia,
       case when o.chave = upper(v.partido) then 'partido'
            when o.bancada like 'Fdr %' then 'federacao' else 'bloco' end as origem,
       -- `aplicavel` e a UNICA definicao de "esta orientacao vale como comparacao para este voto".
       -- `Liberado` e orientacao de verdade (a bancada liberou), mas nao ha o que comparar; e quem
       -- vota `Artigo 17` esta presidindo a sessao e nao votou.
       (o.orientacao <> 'Liberado' and v.voto <> 'Artigo 17') as aplicavel
from voto v
join votacao vo on vo.id = v.votacao_id and vo.casa = 'camara'
join orient o on o.votacao_id = v.votacao_id
where v.partido is not null
  and (o.chave = upper(v.partido)
       or (o.bancada like 'Fdr %'
           and upper(v.partido) = any (string_to_array(upper(substr(o.bancada, 5)), '-')))
       or exists (select 1 from bancada_bloco_membro m
                  where m.bancada = o.bancada and upper(m.sigla) = upper(v.partido)));

comment on view vw_voto_bancada is
    'Todo casamento entre um voto da Camara e uma bancada que orientou naquela votacao, pela regra '
    'da 021 (sigla, apelido da fonte, federacao pelo prefixo do nome, bloco so pelo partido que a '
    'abreviacao datada nomeia). E a UNICA copia desse predicado no banco: vw_voto_orientacao e '
    'vw_voto_motivo derivam daqui. `aplicavel` separa orientacao que vale como comparacao de '
    '`Liberado` (a bancada orientou liberar) e de `Artigo 17` (a pessoa presidiu e nao votou). '
    'Medido em 2026-11-06: 69.146 casamentos para 69.146 votos, ou seja nenhum voto casa com duas '
    'bancadas hoje, e a precedencia nao chegou a arbitrar.';

-- ---------------------------------------------------------------------------------------------
-- A view da 021, agora derivada da base. MESMAS colunas, MESMA ordem de operacoes (filtra e depois
-- escolhe a mais especifica), MESMO resultado: 66.240 linhas no banco de medicao, antes e depois.
-- ---------------------------------------------------------------------------------------------
create or replace view vw_voto_orientacao as
select distinct on (voto_id) voto_id, pessoa_id, voto, bancada, orientacao, origem
from vw_voto_bancada
where aplicavel
order by voto_id, precedencia;

-- ---------------------------------------------------------------------------------------------
-- O MOTIVO, uma linha por voto, SEMPRE. E o que a tela le para escolher a frase.
-- ---------------------------------------------------------------------------------------------
create view vw_voto_motivo as
select v.id as voto_id, v.pessoa_id, v.votacao_id,
       ap.orientacao, ap.bancada, ap.origem,
       case
         -- a ordem do `case` E a decisao de qual fato domina quando dois valem ao mesmo tempo.
         -- `presidiu` vem antes de `liberado` porque quem presidiu NAO VOTOU: nao ha voto para
         -- comparar com orientacao nenhuma. Sao 2 votos no banco de medicao em que os dois valem.
         when ap.bancada is not null              then 'aplicada'
         when vo.casa <> 'camara'                 then 'casa_sem_orientacao'
         when v.voto = 'Artigo 17'                then 'presidiu'
         when v.partido is null                   then 'voto_sem_partido'
         when qualquer.orientacao = 'Liberado'    then 'liberado'
         when exists (select 1 from orientacao o where o.votacao_id = v.votacao_id)
                                                  then 'bancada_nao_orientou'
         else 'votacao_sem_orientacao'
       end as motivo,
       qualquer.bancada    as bancada_da_pessoa,
       qualquer.orientacao as orientacao_da_bancada
from voto v
join votacao vo on vo.id = v.votacao_id
-- a orientacao que VALE, pela mesma regra da vw_voto_orientacao (filtra por `aplicavel` e so
-- entao escolhe a mais especifica), para as duas nunca divergirem
left join lateral (select vb.bancada, vb.orientacao, vb.origem from vw_voto_bancada vb
                   where vb.voto_id = v.id and vb.aplicavel
                   order by vb.precedencia limit 1) ap on true
-- a bancada da pessoa naquela votacao, orientando o que for, inclusive `Liberado`
left join lateral (select vb.bancada, vb.orientacao from vw_voto_bancada vb
                   where vb.voto_id = v.id
                   order by vb.precedencia limit 1) qualquer on true;

comment on view vw_voto_motivo is
    'Uma linha por voto, SEMPRE, com a orientacao quando ela vale e o MOTIVO quando nao vale. '
    'Existe porque a tela da Tarefa 12 decidia esse motivo por conta propria e publicou, em 2.906 '
    'votos de 613 pessoas nomeadas, "o partido nao orientou" onde o partido ORIENTOU (liberou o '
    'voto) ou onde a pessoa presidiu a sessao. Motivos: aplicada (66.240 votos medidos); liberado '
    '(2.751, a bancada orientou LIBERAR, que e fato sobre o partido e nao ausencia de dado); '
    'presidiu (716, Artigo 17, a pessoa nao votou); bancada_nao_orientou (29.007, outras bancadas '
    'orientaram e nenhuma alcanca esta pessoa); votacao_sem_orientacao (196.754, a lacuna e NOSSA, '
    'o portal nao coletou orientacao desta votacao); casa_sem_orientacao e voto_sem_partido (0 cada '
    'no banco de medicao, nao vistos acontecer, e existem porque o schema os permite). A soma dos '
    'medidos e 295.468, que e o total de votos.';
