-- Tarefa 13, rodada de conserto 7 (Ruling 154): o comentario da `vw_trocas_partido` passa a dizer o
-- que a medicao mostra, porque a palavra "DISJUNTOS" da 035 afirmava cobertura que a carga nao tem.
--
-- Numeracao (Ruling 87): `ls sql/` da 035 como maior em disco; proximo livre acima dela: 036. O
-- buraco do 013 continua vazio, e nem a 034 nem a 035 sao editadas. Esta migracao e SO
-- `comment on view`: nao recria a view, nao mexe em dependencia, nao toca nenhuma linha e nao e
-- mudanca de schema. O precedente e explicito nesta arvore: a 032 substituiu o comentario da 031
-- dizendo por extenso que "`comment on` e substituivel, e e assim que a correcao chega sem tocar em
-- migracao aplicada".
--
-- O DEFEITO. A 035 diz que o que a carga nao resolve sao "duas linhas de periodos DISJUNTOS com duas
-- siglas do mesmo partido", e promete que resolver seis pares de sigla basta antes de publicar a
-- contagem numa tela. As duas metades da frase sao estreitas:
--
--   1. os casos que sobram NAO sao disjuntos, eles SE SOBREPOEM, e a leitura natural da frase e que
--      a sobreposicao de siglas diferentes ja foi resolvida pelo Ruling 142. Ela nao foi: o ramo 1
--      da regra exige partido igual e o ramo 2 exige `inicio` igual, e estes casos falham nos dois;
--   2. a maioria deles nao e sigla. Tabela de equivalencia de sigla resolve 6 dos 18 pares; os
--      outros 12 sao partido diferente de verdade, e para esses nao ha normalizacao que sirva.
--
-- A MEDICAO, de 2026-11-09, na base recarregada com as 754 coletas de filiacao (673 de
-- `/historico` e 81 de `filiacoes`), contando pares de filiacao de FONTES diferentes, partidos
-- diferentes e periodos que se sobrepoem, em pessoas nao fundidas:
--
--   18 pares em 10 pessoas   depois do conserto do Ruling 142
--   43 pares em 18 pessoas   antes dele, na mesma base
--
-- ou seja a regra REDUZIU a sobreposicao e nao a criou, e e por isso que isto e declaracao e nao
-- defeito aberto. Os 18 se repartem em tres grupos, e a reparticao e o que a 035 nao tinha:
--
--    6 pares  o MESMO partido sob duas siglas, dos seis que a 035 ja declara: tabela de
--             equivalencia de sigla resolve
--   12 pares  em 6 pessoas, partido DIFERENTE de verdade, em oito combinacoes: PFL/AVANTE,
--             PMDB/PSC, PPB/S-Partido, PR/S-Partido, PTB/PDT, S.PART./PSC, SD/MDB e SD/PL. Tabela
--             de equivalencia NAO resolve: sao as duas fontes discordando do FATO, e a saida delas
--             e o Ruling 92 (trabalho humano), nao normalizacao
--    7 pares  dos 18 (3 deles entre os 12) tem um lado com `fim` NULO. Pelo Ruling 141 `fim` nulo e
--             AUSENCIA de informacao e nao afirmacao de vinculo vigente, entao a corrida que o
--             `/historico` deixou aberta sobrepoe tudo o que vem depois dela por falta de dado:
--             parte desta sobreposicao e ARTEFATO de fim desconhecido, nao filiacao dupla de fato
--
-- O comentario da 035 fica substituido pelo de baixo, que leva as tres classes e mantem a
-- pre-condicao do achado B3 com a parte que faltava.

comment on view vw_trocas_partido is
    'Por pessoa: `partidos` e a sequencia das LINHAS de `filiacao` em ordem cronologica (uma entrada '
    'por linha, repeticao inclusa) e `trocas` conta os pares adjacentes em que o partido MUDA. '
    'A, B, A da 2 trocas e 3 partidos; A, A da 0 trocas e 2 partidos. Contar partidos distintos '
    'menos um subcontaria o retorno ao partido anterior, que e o caso que o leitor procura. '
    'O QUE PODE INFLAR O NUMERO, e o leitor precisa saber: a view conta LINHAS, nao filiacoes do '
    'mundo. Duas fontes descrevendo a mesma filiacao com `inicio` diferente dariam duas linhas, e a '
    'carga resolve isso por precedencia desde a rodada de conserto 2 (Ruling 142: periodo sobreposto '
    'do mesmo partido, ou mesmo inicio, e a fonte que publica vence a que deduz). '
    'O QUE A CARGA NAO RESOLVE, medido em 2026-11-09 na base recarregada: 18 pares de filiacao '
    'SIMULTANEA em 10 pessoas nao fundidas, de siglas diferentes e periodos que SE SOBREPOEM (eram '
    '43 pares em 18 pessoas antes do Ruling 142, entao a regra reduziu e nao criou). Eles se '
    'repartem em tres classes, e a classe muda a saida: (a) 6 pares sao o MESMO partido sob duas '
    'siglas, e tabela de equivalencia resolve, porque `partido` e vocabulario verbatim de cada fonte '
    '(os seis: PRB e REPUBLICANOS; PR e PL; SDD/SD e SOLIDARIEDADE; PMDB e MDB; S.PART. e S/Partido; '
    'PFL e DEM); (b) 12 pares, em 6 pessoas, sao partido DIFERENTE de verdade, em oito combinacoes '
    '(PFL/AVANTE, PMDB/PSC, PPB/S-Partido, PR/S-Partido, PTB/PDT, S.PART./PSC, SD/MDB, SD/PL), e '
    'para esses nao ha normalizacao que sirva: sao as duas fontes discordando do FATO, e a saida e o '
    'Ruling 92, trabalho humano; (c) 7 dos 18 tem um lado com `fim` NULO, que pelo Ruling 141 e '
    'AUSENCIA de informacao e nao vinculo vigente, entao a corrida deixada aberta sobrepoe o que vem '
    'depois por falta de dado, e parte desta sobreposicao e ARTEFATO e nao filiacao dupla. '
    'ISTO E PRE-CONDICAO, NAO NOTA DE RODAPE: antes de publicar esta contagem numa tela, resolva as '
    'tres classes, cada uma pelo seu caminho, porque sem isso a tela mostra troca que nao houve e '
    'duas filiacoes vigentes no mesmo dia sobre pessoa NOMEADA. O portal nao mostra filiacao hoje '
    '(Ruling 141), e e so por isso que declarar basta. A tabela de equivalencia de sigla pede data '
    'de corte por partido, e decisao de produto, declarada na Tarefa 13.';
