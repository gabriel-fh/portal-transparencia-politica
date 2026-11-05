-- Rodada de correcao 2 da Tarefa 9.
--
-- 1) `coleta.descartados`: o comentario da 018 dizia "nulo ate a carga rodar", e so 3 das 10 cargas
--    escreviam a coluna. Agora toda carga escreve, com 0 quando nada foi descartado, e "descartado" inclui
--    a consolidacao (a listagem de deputados repete o deputado por partido). A 018 nao e editada.
comment on column coleta.descartados is
    'Linhas do corpo que a carga NAO transformou em linha propria no nucleo, por descarte (campo vazio, '
    'ausencia do Senado) ou por consolidacao (deputado repetido por partido na listagem). Toda carga escreve, '
    'com 0 quando nada foi descartado; NULL so significa que nenhuma carga rodou nesta coleta. registros e '
    'o que a coleta guardou';

-- 2) vw_infidelidade, versao 2.
--    a) APELIDOS DE PARTIDO. A fonte trunca ou apelida o nome do partido na bancada: medido em 2019, 2023,
--       2025 e 2026, "Solidaried" (SOLIDARIEDADE, 87 linhas em 2025), "Republican" (REPUBLICANOS) e
--       "Podemos" (PODE, que e o que voto.partido guarda). A 017 so ignorava a caixa e descartava os tres
--       sem aviso. A tabela e fechada e vem da medicao; apelido novo da fonte NAO casa, e aparece em
--       vw_infidelidade_cobertura como voto sem orientacao, e nao como voto contra.
--    b) ABSTENCAO fica FORA de "contra" e e exposta a parte. Se abstencao e infidelidade e julgamento de
--       quem le, nao desta view: `votos_contra_orientacao` conta so o voto diferente da orientacao que nao
--       seja abstencao, e `votos_abstencao_com_orientacao` conta as abstencoes em voto com orientacao.
--       `votos_com_orientacao_definida` continua sendo todos eles (contra mais abstencao mais alinhados).
--       `Obstrução` continua contando como voto: e posicao ativa, e contra uma orientacao de Sim ou Não.
--    A composicao dos BLOCOS ("Bl ...") continua fora: ver o relatorio (nao ha chave que ligue a bancada
--    ao bloco da API, e a fonte nomeia o mesmo bloco de jeitos diferentes por ano).
create or replace view vw_infidelidade as
with apelido (nome, sigla) as (
    values ('SOLIDARIED', 'SOLIDARIEDADE'), ('REPUBLICAN', 'REPUBLICANOS'), ('PODEMOS', 'PODE')
), orient as (
    select o.votacao_id, o.bancada, o.orientacao, coalesce(a.sigla, upper(o.bancada)) as chave
    from orientacao o left join apelido a on a.nome = upper(o.bancada)
), par as (
    select distinct on (v.id) v.pessoa_id, v.voto, o.orientacao
    from voto v
    join votacao vo on vo.id = v.votacao_id and vo.casa = 'camara'
    join orient o on o.votacao_id = v.votacao_id
     and (o.chave = upper(v.partido)
          or (o.bancada like 'Fdr %'
              and upper(v.partido) = any (string_to_array(upper(substr(o.bancada, 5)), '-'))))
    where o.orientacao <> 'Liberado' and v.voto <> 'Artigo 17' and v.partido is not null
    order by v.id, (o.chave = upper(v.partido)) desc
)
select pessoa_id,
       count(*)                                                          as votos_com_orientacao_definida,
       count(*) filter (where voto <> orientacao and voto <> 'Abstenção') as votos_contra_orientacao,
       count(*) filter (where voto = 'Abstenção')                         as votos_abstencao_com_orientacao
from par
group by pessoa_id;

-- 3) O denominador, no banco e nao so numa nota: de todos os votos da Camara que tem voto de verdade, quantos
--    a vw_infidelidade consegue avaliar. Quem publicar "infidelidade de X%" publica junto esta cobertura.
create view vw_infidelidade_cobertura as
select (select count(*) from voto v join votacao vo on vo.id = v.votacao_id and vo.casa = 'camara'
        where v.voto <> 'Artigo 17')                                           as votos_validos,
       (select coalesce(sum(votos_com_orientacao_definida), 0) from vw_infidelidade) as votos_com_orientacao_definida;
