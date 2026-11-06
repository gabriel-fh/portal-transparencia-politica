-- Tarefa 12: o frescor passa a ter UMA definicao, porque agora ele tem DOIS leitores.
--
-- Numeracao (Ruling 87): `ls sql/` da 028 como maior em disco; proximo livre acima dela: 029. O
-- buraco do 013 continua vazio, e as migracoes 001 a 028 nao sao editadas.
--
-- POR QUE ESTA MIGRACAO EXISTE. Ate aqui `db.freshness` e `db.falhas_por_recurso` eram as unicas
-- leitoras, e a consulta morava no Python. O portal da Tarefa 12 e um server component em
-- TypeScript que le o Postgres direto, e o rodape dele mostra o mesmo frescor. Copiar o texto da
-- consulta para o TypeScript criaria duas definicoes do mesmo fato, em duas linguagens, que
-- divergem no primeiro conserto que um lado receber e o outro nao. O despacho desta tarefa manda
-- usar o que o `cli freshness` ja le e nao reimplementar a consulta: a unica forma de obedecer a
-- partir de outra linguagem e a definicao viver no banco e os dois a lerem.
--
-- `db.freshness` e `db.falhas_por_recurso` passam a selecionar destas views, com as MESMAS colunas
-- na MESMA ordem, entao as tuplas que elas devolvem nao mudam e nenhum chamador precisa mudar.

-- Identica a consulta que vivia em `db.freshness`, comentario incluido, porque a razao do
-- `full outer join` e o que envelhece quando alguem tentar simplifica-la.
--
-- `full outer join` com coalesce na fonte: ha fonte em `coleta` sem linha de resumo (coletada antes
-- da Tarefa 11 existir) e, no outro sentido, fonte com erro registrado e nenhuma linha `coleta` do
-- dia (a guarda do Ruling 59 preserva a boa e nao grava a de erro). As duas aparecem, e e justamente
-- a segunda que responde "o que o portal NAO sabe".
create view vw_freshness_fonte as
select coalesce(f.fonte, c.fonte) as fonte,
       f.ultima_coleta_ok,
       f.ultimo_erro,
       f.ultimo_erro_msg,
       coalesce(c.recursos, 0)  as recursos,
       coalesce(c.ok, 0)        as ok,
       coalesce(c.parcial, 0)   as parcial,
       coalesce(c.erro, 0)      as erro,
       coalesce(c.registros, 0) as registros
from freshness f
full outer join (
    select fonte,
           count(distinct recurso)                         as recursos,
           count(*) filter (where status = 'ok')           as ok,
           count(*) filter (where status = 'parcial')      as parcial,
           count(*) filter (where status = 'erro')         as erro,
           coalesce(sum(registros), 0)                     as registros
    from coleta group by fonte) c on c.fonte = f.fonte;

comment on view vw_freshness_fonte is
    'O que o portal sabe e o que ele nao sabe, por fonte. Definicao unica, lida pelo `cli freshness` '
    '(db.freshness) e pelo rodape do portal. `recursos` conta recursos distintos, nao linhas de '
    'coleta. Velho = `ultima_coleta_ok` antigo; caindo agora = `ultimo_erro` maior que ela. Ordene '
    'por fonte em quem le: view nao garante ordem.';

-- Identica a `db.FALHAS_POR_RECURSO`, e a razao dela tambem fica junto: "recurso cujo ULTIMO estado
-- e erro" nao e "toda linha de erro". A fonte que caiu em marco e voltou em abril nao e problema de
-- hoje, e lista-la afogaria o que esta quebrado agora.
create view vw_coleta_falha_por_recurso as
select c.fonte, c.recurso, c.dt_coleta, c.erro_classe, c.erro_msg
from coleta c
where c.status = 'erro'
  and not exists (select 1 from coleta b
                  where b.fonte = c.fonte and b.recurso = c.recurso
                    and b.status in ('ok', 'parcial') and b.dt_coleta > c.dt_coleta);

comment on view vw_coleta_falha_por_recurso is
    'Recurso cujo ultimo estado e erro, com a classe da excecao (Ruling 115). Granularidade de '
    'RECURSO, que e a unidade em que o backfill falha; `freshness.ultimo_erro` e por FONTE e guarda '
    'so a ultima. Ordene por dt_coleta desc em quem le: view nao garante ordem.';

-- A DIVIDA QUE ESTA VIEW FECHA: `freshness` diz de quando e a ultima COLETA de cada fonte, e nao de
-- quando e a copia que o NUCLEO esta usando. As duas divergem sempre que a coleta rodou e a carga
-- nao: `coleta` ganha linha nova, `freshness.ultima_coleta_ok` anda, e `voto`, `presenca` e
-- `candidatura` continuam apontando para a coleta anterior. Quem le o portal ve a data da fonte e
-- conclui que o numero na tela e daquele dia, e nao e. Auditar isso exigia SQL a mao.
--
-- Aqui a pergunta e por FONTE: de todas as linhas `coleta` que alguma tabela de fato referencia, a
-- mais nova de cada fonte. `tabelas` diz em quantas tabelas de fato aquela fonte aparece, que e o
-- que separa "a carga nao rodou" (nenhuma) de "rodou e e antiga".
create view vw_freshness_nucleo as
with usada as (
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
)
select c.fonte,
       max(c.dt_coleta) as copia_no_nucleo,
       count(*)         as coletas_no_nucleo
from usada u join coleta c on c.id = u.coleta_id
group by c.fonte;

comment on view vw_freshness_nucleo is
    'De quando e a copia que o NUCLEO esta usando, por fonte: a coleta mais nova entre as que alguma '
    'tabela de fato referencia. Diferente de freshness.ultima_coleta_ok, que e a ultima COLETA: '
    'coleta nova sem carga faz as duas divergirem, e o leitor do portal nao tem como notar sozinho. '
    'Fonte ausente aqui e fonte coletada e nunca carregada.';
