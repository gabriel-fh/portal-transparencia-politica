-- P-B: uma candidatura tem no maximo UMA decisao ativa, e isso passa a ser do banco.
--
-- Medido com duas conexoes: dois revisores aprovando a mesma candidatura para registros (e pessoas)
-- diferentes publicavam duas decisoes `humano/ativa` para ela, uma afirmando p1 e outra p2, com
-- `candidatura.pessoa_id` apontando so para uma das duas. A decisao da outra pessoa ficava publicada
-- como prova de uma ligacao que o banco atribui a terceiros, e e assim que um portal de transparencia
-- difama alguem: o historico de um ser humano aparece no nome de outro.
--
-- O codigo tambem foi consertado (`aprovar` trava a linha da candidatura antes de checar o dono, e a
-- escrita repete a checagem e confere `rowcount`). Este indice e o que vale quando o codigo errar de
-- novo: nenhum caminho, nem rodada, nem UI futura, nem operador com SQL na mao, consegue publicar
-- duas atribuicoes ativas para a mesma candidatura.
--
-- Parcial em `estado = 'ativa'` de proposito: o Ruling 70 guarda o historico em `perdida`, e uma
-- candidatura pode acumular quantas decisoes perdidas a reavaliacao produzir.
create unique index identidade_decisao_candidatura_ativa_ux
    on identidade_decisao (candidatura_id) where estado = 'ativa';
