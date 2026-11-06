-- Tarefa 12, rodada de conserto 2 (Ruling 126): toda frase que nomeia quem orientou precisa saber
-- se aquilo e partido, federacao ou bloco, entao a view publica a ORIGEM tambem para a bancada que
-- nao teve orientacao aplicada.
--
-- Numeracao (Ruling 87): `ls sql/` da 032 como maior em disco; proximo livre acima dela: 033. As
-- migracoes 001 a 032 nao sao editadas; `vw_voto_motivo` nasceu na 030 e e redefinida aqui por
-- `create or replace` (nenhuma view depende dela: so o portal le).
--
-- O DEFEITO, medido no clone do banco de medicao em 2026-11-06. A 030 publicava `origem` so para a
-- orientacao APLICADA, e a tela, no ramo `liberado`, escrevia "O <bancada> orientou liberar o
-- voto" com o nome cru. Nos 2.751 votos de `liberado`:
--
--   a bancada casada e o proprio partido      1.352
--   a bancada casada e um BLOCO               1.340
--   a bancada casada e uma FEDERACAO             59
--
-- Ou seja **1.399 votos de 270 pessoas nomeadas** (51% do motivo) traziam na tela um nome como
-- `Bl UniPpPsd...`, truncado pela propria fonte em 16 caracteres, apresentado como se fosse a
-- bancada partidaria da pessoa. Quem conhece o PP nao liga o nome ao partido, e o Ruling 100 da
-- Tarefa 9 existe exatamente sobre o que um nome de bloco truncado sustenta.
--
-- E a mesma doenca do achado 1 desta tarefa, um nivel abaixo: o conserto do achado 1 criou uma
-- SEGUNDA rota para a mesma afirmacao (o ramo `aplicada` passava por uma funcao que diz "do bloco
-- X" e "da federacao X", e o ramo `liberado` nao passava), e as duas divergiram. A correcao e a
-- mesma do Ruling 121: uma definicao so, e ela nasce aqui.

create or replace view vw_voto_motivo as
select v.id as voto_id, v.pessoa_id, v.votacao_id,
       ap.orientacao, ap.bancada, ap.origem,
       case
         -- a ordem do `case` E a decisao de qual fato domina quando dois valem ao mesmo tempo.
         -- `presidiu` vem antes de `liberado` porque quem presidiu NAO VOTOU: nao ha voto para
         -- comparar com orientacao nenhuma. Sao 2 votos no banco de medicao em que os dois valem,
         -- e desde a rodada de conserto 2 ha um caso sintetico na fixture do gate defendendo esta
         -- linha, porque decisao registrada sem teste e a forma 9 do padrao.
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
       qualquer.orientacao as orientacao_da_bancada,
       -- A COLUNA QUE ESTA MIGRACAO ACRESCENTA: partido, federacao ou bloco, para a frase de
       -- `liberado` passar pela mesma funcao que a de `aplicada`.
       qualquer.origem     as origem_da_pessoa
from voto v
join votacao vo on vo.id = v.votacao_id
left join lateral (select vb.bancada, vb.orientacao, vb.origem from vw_voto_bancada vb
                   where vb.voto_id = v.id and vb.aplicavel
                   order by vb.precedencia limit 1) ap on true
left join lateral (select vb.bancada, vb.orientacao, vb.origem from vw_voto_bancada vb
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
    'medidos e 295.468, que e o total de votos. `origem_da_pessoa` diz se a bancada casada e '
    'partido, federacao ou bloco, e existe porque metade dos `liberado` (1.399 votos de 270 pessoas '
    'nomeadas) e de bloco ou federacao: sem ela a tela apresentava `Bl UniPpPsd...` como se fosse a '
    'bancada partidaria da pessoa.';
