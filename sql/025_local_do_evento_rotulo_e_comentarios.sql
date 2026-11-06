-- Tarefa 10, rodada de correcao 3 (Rulings 103 a 106 e os achados de codigo da revisao).
--
-- Numeracao: a 024 e a maior em disco; proximo livre: 025. As migracoes 022 a 024 nao sao editadas.
--
-- 1) `evento` guarda o LOCAL. A premissa que define o denominador do Plenario ("Sessao Deliberativa e Plenario") era
--    medida em 3 anos e nao era conferivel no banco. Medido em 2001 a 2026: 4105 de 4105 Sessoes Deliberativas sao no
--    Plenario, 2964 com `localCamara.nome` = 'Plenario da Camara dos Deputados' e 1141 com `localExterno` = 'Plenario'
--    (e `localCamara.nome` vazio). A view agora FILTRA por local, entao uma Sessao Deliberativa fora do Plenario nao
--    entra no denominador em silencio.
-- 2) `proposicao_autoria.rotulo_verificado` (Ruling 104).
-- 3) `vw_presenca_plenario` sem a clausula de mandato cobrindo a janela (Ruling 103) e com `ano` e `sessoes_no_ano`
--    (Ruling 106). Grao: (pessoa, ano civil).
-- 4) `comment on` nos objetos da 022, que nao tinha nenhum.
--
-- Eventos carregados antes desta migracao ficam com local nulo e SAIRIAM do denominador: recarregue `carregar_eventos`.

alter table evento
    add column local_nome   text,
    add column local_predio text,
    add column local_sala   text,
    add column local_andar  text,
    add column local_externo text;

-- Verdadeiro quando o tipo do autor (Deputado(a) ou Senador(a)) casa com mandato da PESSOA na data de apresentacao da
-- proposicao; falso quando a pessoa existe e nao casa; nulo quando o autor nao e pessoa.
alter table proposicao_autoria add column rotulo_verificado boolean;

drop view vw_presenca_plenario;

create view vw_presenca_plenario as
with sessao as (
    -- Sessao Deliberativa NO PLENARIO, nao cancelada, com lista de presenca. `ordem` numera as sessoes no tempo,
    -- dentro do ano civil.
    select e.id, e.data, extract(year from e.data)::int as ano,
           row_number() over (partition by extract(year from e.data) order by e.data_hora, e.id) as ordem
    from evento e
    where e.casa = 'camara' and e.tipo = 'Sessão Deliberativa' and not e.cancelado
      and (e.local_nome = 'Plenário da Câmara dos Deputados' or e.local_externo = 'Plenário')
      and exists (select 1 from presenca p where p.evento_id = e.id)
), marca as (
    select p.pessoa_id, s.ano, s.data, s.ordem,
           lag(s.ordem) over (partition by p.pessoa_id, s.ano order by s.ordem) as ordem_anterior
    from presenca p join sessao s on s.id = p.evento_id
), registro as (
    select pessoa_id, ano, min(data) as primeira, max(data) as ultima,
           min(ordem) as ordem_primeira, max(ordem) as ordem_ultima, count(*) as presencas,
           coalesce(max(ordem - ordem_anterior - 1), 0) as maior_intervalo_sem_presenca
    from marca group by pessoa_id, ano
), total as (
    select ano, count(*) as n from sessao group by ano
)
select r.pessoa_id, r.ano, r.presencas,
       (select count(*) from sessao s where s.ano = r.ano and s.ordem between r.ordem_primeira and r.ordem_ultima) as sessoes_no_periodo,
       t.n as sessoes_no_ano,
       r.primeira, r.ultima, r.maior_intervalo_sem_presenca
from registro r join total t on t.ano = r.ano;

comment on view vw_presenca_plenario is
    'Presenca registrada em Sessao Deliberativa do PLENARIO (filtrada por local), por pessoa e ano civil: presencas, '
    'sessoes_no_periodo (do primeiro ao ultimo registro da pessoa no ano), sessoes_no_ano (todas as Sessoes '
    'Deliberativas do Plenario do ano, nao canceladas e com lista), primeira, ultima e maior_intervalo_sem_presenca '
    '(em SESSOES, entre duas presencas). NAO HA TAXA: presencas / sessoes_no_periodo nao e publicavel, porque o periodo '
    'inferido dos registros nao e a janela de exercicio (/deputados/{id}/historico, Tarefa 13). REGRA PARA A '
    'APRESENTACAO (Tarefa 12): percentual sobre o PERIODO nao significa nada sem mostrar o periodo contra o ano; a '
    'linha deve ser lida nas duas direcoes ("2 presencas, periodo de 2 sessoes, de 129 no ano" nao e 100%, e "2 '
    'presencas em 98 sessoes" nao e 98% de falta); nao renderizar percentual de linha cuja estrutura de intervalo nao o '
    'sustenta, e o corte e decisao de la. Medido em 2025 (legislatura 57): 554 pessoas com linha, 15 com menos de 10 '
    'presencas, 7 com presencas/periodo abaixo de 50%, e o pior com 2 presencas em 98 sessoes entre 11/03 e 25/11. '
    'QUEM NAO TEM LINHA: os suplentes que nao assumiram (94 de 648 em 2025) nao aparecem porque a view so tem linha de '
    'quem REGISTROU presenca, e nao por clausula de mandato (a clausula da 023 foi removida: apagava reeleito cuja '
    'presenca atravessa duas legislaturas, e a carga ja garante mandato por linha). Para quem nao tem nenhum registro, '
    'o dado nao distingue "faltou a todas" de "nunca esteve em exercicio". Comissao nao entra: a fonte nao publica os '
    'membros.';

-- ---- comentarios da 022 (a 022 nao tinha nenhum)
comment on table evento is
    'Evento da Camara (sessao, reuniao de comissao, audiencia). `deliberativo` = o TIPO admite deliberacao (tabela '
    'fechada camara.TIPOS_DE_EVENTO), nao que houve votacao. Cancelado nao aconteceu, mas a fonte ainda lista presenca '
    'em alguns.';
comment on column evento.local_nome is 'localCamara.nome da fonte; vazio quando o local e externo (ver local_externo).';
comment on column evento.local_externo is 'localExterno da fonte; as Sessoes Deliberativas antigas trazem "Plenario" aqui.';
comment on table presenca is
    'Presenca REGISTRADA de deputado em evento. A fonte lista SO os presentes: nao existe "faltou" nesta tabela, e nao '
    'existir linha nao quer dizer ausencia (24% dos eventos de 2025 nao tem lista). Pessoa sem mandato de deputado na '
    'data (ex-deputado convidado) nao e gravada e conta em coleta.descartados.';
comment on view vw_presenca is
    'Presenca registrada por pessoa em todos os tipos de evento nao cancelado. So o numerador: sem denominador, porque a '
    'fonte lista so presentes. Ver vw_presenca_plenario e vw_presenca_cobertura.';
comment on table proposicao is
    'Proposicao da Camara. `ano` 0 da fonte (emenda e similares) vira NULL.';
comment on table proposicao_autoria is
    'Autoria. Autor NEM SEMPRE E PESSOA: Poder Executivo, comissao, bancada, partido entram com pessoa_id nulo e o nome '
    'da fonte. O portal mostra o NOME sempre e o CARGO (codigo_tipo_autor) so quando rotulo_verificado e verdadeiro.';
comment on column proposicao_autoria.codigo_tipo_autor is
    'Rotulo da FONTE. Nao garante cargo: o tipo Deputado(a) (10000) nao garante mandato de deputado na data (396 de '
    '139397 autorias de 2025 sao de pessoa sem mandato de deputado na data de apresentacao; o caso tipico e senador '
    'ex-deputado com o id antigo). So vale como cargo quando rotulo_verificado e verdadeiro.';
comment on column proposicao_autoria.rotulo_verificado is
    'Verdadeiro: o tipo (Deputado(a) ou Senador(a)) casa com mandato da pessoa na data de apresentacao. Falso: a pessoa '
    'existe e o tipo nao casa com mandato carregado (nao quer dizer rotulo errado: o mandato pode nao estar carregado). '
    'Nulo: o autor nao e pessoa. Quando a fonte lista a mesma pessoa duas vezes na proposicao, fica a linha de rotulo '
    'verificado; se nenhuma verifica, a de menor ordem de assinatura.';
comment on column proposicao_autoria.pessoa_id is
    'Nulo quando o autor nao e pessoa, e para a maioria dos Senador(a) (a fonte nao da id do Senado). Deputado(a) tem '
    'sempre pessoa (check).';
comment on table proposicao_tema is
    'Tema da proposicao. `relevancia` esta na chave: a fonte lista o mesmo tema com duas relevancias (2006, 1 caso).';
