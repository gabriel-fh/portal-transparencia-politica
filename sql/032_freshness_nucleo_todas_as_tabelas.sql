-- Tarefa 12, rodada de conserto 2 (Ruling 125): a uniao da `vw_freshness_nucleo` passa a ser TODA
-- tabela que referencia `coleta`, sem excecao, e a regra fica escrita.
--
-- Numeracao (Ruling 87): `ls sql/` da 031 como maior em disco; proximo livre acima dela: 032. O
-- buraco do 013 continua vazio, e as migracoes 001 a 031 nao sao editadas (a 029 criou a view e a
-- 031 corrigiu o comentario dela; as duas ja rodaram, entao a definicao nova vive aqui, por
-- `create or replace`, que preserva dependencia, dono e permissao).
--
-- O DEFEITO, medido no clone do banco de medicao em 2026-11-06. A uniao da 029 listava 15 tabelas
-- e o schema tem 21 com coluna que aponta para `coleta` (22 colunas, contando
-- `pessoa.nascimento_coleta_id`). As seis de fora eram `bancada_bloco`, `bancada_bloco_membro`,
-- `bloco_partido`, `fila_identidade`, `identidade_decisao` e `pessoa_fusao`, e a diferenca APARECE
-- no dado real:
--
--   fonte        coletas pela conta completa   pela view da 029
--   camara_api                             5                  3
--
-- As coletas 6 e 7 (`camara_api/bloco_589` e `bloco_590`) sao referenciadas SO por `bloco_partido`.
-- O gate nao via a diferenca porque a fixture nao tinha linha de `bloco_partido`: forma 4 do padrao
-- (piso calibrado na fixture) dentro do teste escrito contra a forma 4. A fixture passou a ter o
-- caso na mesma rodada.
--
-- POR QUE TODAS, e nao um subconjunto julgado. Tres das seis sustentam o que a tela publica em toda
-- linha de voto (`bancada_bloco`, `bancada_bloco_membro` e `bloco_partido` alimentam
-- `vw_voto_orientacao`, logo a orientacao que o leitor ve), e outras duas sao publicadas
-- diretamente (`identidade_decisao` nas atribuicoes retiradas, `pessoa_fusao` na linha que diz
-- quantos registros a pagina reune). Sobra `fila_identidade`, que a tela nao mostra; incluir mesmo
-- assim e deliberado, e a razao e a regra: **a lista e "toda tabela que referencia coleta"**, nao
-- "as que eu julguei relevantes hoje". Lista por julgamento envelhece em silencio, e lista por
-- regra tem alarme: o gate deriva a mesma lista do `information_schema` e compara, entao tabela
-- de fato nova reprova o teste ate entrar aqui.
--
-- Efeito medido no dado real: `copia_no_nucleo` NAO muda em nenhuma das quatro fontes (as coletas
-- que faltavam sao mais velhas que a mais nova de cada fonte); muda `coletas_no_nucleo` de
-- `camara_api`, de 3 para 5. A data na tela continua a mesma; o que estava errado era a contagem.
--
-- O COMENTARIO DA 031 FICA SUBSTITUIDO PELO DE BAIXO, e tinha de ser: ele afirmava que o gate
-- compara a view com uma lista derivada do schema e que "tabela de fato nova entra sozinha na
-- conferencia", o que era verdade pela metade. Entrava na conferencia e nao na view, e ja havia
-- seis fora quando a frase foi escrita. A 031 nao e editada; `comment on` e substituivel, e e
-- assim que a correcao chega sem tocar em migracao aplicada.

create or replace view vw_freshness_nucleo as
with usada as (
    -- pessoa entra duas vezes: a coluna do cadastro e a da proveniencia do grupo de nascimento
    -- (migracao 007), que pode vir de outra coleta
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
    -- as seis que a 029 nao listava
    union select distinct coleta_id from bancada_bloco
    union select distinct coleta_id from bancada_bloco_membro
    union select distinct coleta_id from bloco_partido
    union select distinct coleta_id from fila_identidade
    union select distinct coleta_id from identidade_decisao
    union select distinct coleta_id from pessoa_fusao
)
select c.fonte,
       max(c.dt_coleta) as copia_no_nucleo,
       count(*)         as coletas_no_nucleo
from usada u join coleta c on c.id = u.coleta_id
group by c.fonte;

comment on view vw_freshness_nucleo is
    'De quando e a copia que o NUCLEO esta usando, por fonte: a coleta mais nova entre as que '
    'alguma tabela do nucleo referencia. Diferente de freshness.ultima_coleta_ok, que e a ultima '
    'COLETA: coleta nova sem carga faz as duas divergirem, e o leitor do portal nao tem como notar '
    'sozinho. `coletas_no_nucleo` conta COLETAS distintas referenciadas daquela fonte, nao tabelas. '
    'A REGRA DA UNIAO E "toda tabela que referencia coleta", sem excecao e sem julgamento de '
    'relevancia: 21 tabelas, 22 colunas (pessoa entra com coleta_id e com nascimento_coleta_id). '
    'Lista por julgamento envelhece em silencio; lista por regra tem alarme, e o alarme e o gate do '
    'portal (web/tests/frescor.spec.ts), que deriva a MESMA lista do information_schema e compara '
    'fonte a fonte: tabela nova com coleta_id reprova o teste ate ser acrescentada aqui. A 029 '
    'listava 15 e divergia no dado real (camara_api dava 3 contra 5: as coletas de bloco_589 e '
    'bloco_590 so sao referenciadas por bloco_partido). Fonte ausente aqui e fonte coletada e nunca '
    'carregada.';
