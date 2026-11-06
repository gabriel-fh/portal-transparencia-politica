-- Tarefa 12, rodada de conserto 1 (achado 4 da revisao): o comentario da `vw_freshness_nucleo`
-- descrevia uma coluna que a view nao tem.
--
-- Numeracao (Ruling 87): `ls sql/` da 030 como maior em disco; proximo livre acima dela: 031. A
-- 029 NAO e editada (ela ja rodou); `comment on` e substituivel, entao a correcao vive aqui.
--
-- O comentario da 029 dizia: "`tabelas` diz em quantas tabelas de fato aquela fonte aparece". A
-- view publica `coletas_no_nucleo`, que conta COLETAS distintas, e nao tabelas. Comentario que
-- afirma o que o objeto nao faz e a forma 9 do padrao (o rotulo envelhece pior que o codigo), e
-- esta tarefa ja foi reprovada uma vez por acreditar num rotulo em vez de medir.

comment on view vw_freshness_nucleo is
    'De quando e a copia que o NUCLEO esta usando, por fonte: a coleta mais nova entre as que '
    'alguma tabela de fato referencia. Diferente de freshness.ultima_coleta_ok, que e a ultima '
    'COLETA: coleta nova sem carga faz as duas divergirem, e o leitor do portal nao tem como notar '
    'sozinho. `coletas_no_nucleo` conta COLETAS distintas que o nucleo referencia daquela fonte '
    '(nao tabelas: a 029 dizia "tabelas" e estava errada). Fonte ausente aqui e fonte coletada e '
    'nunca carregada. QUEM MUDAR A LISTA DE TABELAS da uniao: o gate do portal compara esta view '
    'com uma implementacao independente que deriva a lista do proprio schema '
    '(information_schema, toda coluna coleta_id), entao tabela de fato nova entra sozinha na '
    'conferencia e tabela removida da uniao reprova o teste.';
