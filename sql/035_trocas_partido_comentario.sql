-- Tarefa 13, rodada de conserto 2: o comentario de `vw_trocas_partido` passa a dizer o que a view
-- de fato conta, e o que pode inflar o numero.
--
-- NUMERACAO: a `034` NAO se edita, porque e ela que cria a regra "nunca edite migracao que ja
-- rodou" (`schema_migracao.soma`). Toda mudanca que caberia nela depois de ela existir vira arquivo
-- novo. `ls sql/` da 034 como maior em disco; proximo livre: 035. A 013 continua um buraco.
--
-- Isto e SO comentario: `comment on view` nao recria a view, nao mexe em dependencia e nao toca
-- nenhuma linha. A definicao da `034` fica como esta.
--
-- POR QUE O COMENTARIO ANTIGO PRECISAVA DE CONSERTO. Ele prometia "a sequencia cronologica das
-- filiacoes da pessoa", e o leitor acredita. A view agrega LINHAS de `filiacao`, e duas fontes
-- descrevendo a MESMA filiacao produzem duas linhas: `cardinality(partidos)` infla e `trocas` pode
-- inflar com ela. Medido em 2026-11-06, antes do conserto da carga: 16 pares de filiacao com periodo
-- sobreposto em 11 pessoas vivas, e o senador 5672 publicando `trocas = 4` onde a fonte diz 3.
--
-- A carga passou a resolver isso (Ruling 142: a fonte que PUBLICA o periodo vence a que o DEDUZ,
-- casando por periodo sobreposto ou mesmo `inicio`), e depois do conserto o 5672 da 3. O que a carga
-- NAO resolve, e por isso esta aqui, e a sigla: as duas fontes nomeiam o mesmo partido de formas
-- diferentes, e duas linhas de periodos DISJUNTOS com siglas diferentes do mesmo partido continuam
-- sendo duas filiacoes para a view. Pares medidos: PRB e REPUBLICANOS, PR e PL, SDD/SD e
-- SOLIDARIEDADE, PMDB e MDB, S.PART. e S/Partido, PFL e DEM. A tabela de equivalencia pede data
-- de corte por partido, e decisao de produto e nao e desta tarefa; o que e desta tarefa e dizer
-- que resolver os seis pares e PRE-CONDICAO para por essa contagem numa tela.
--
-- RODADA DE CONSERTO 3: este arquivo foi EDITADO depois de commitado, e a regra que ele proprio
-- cita permite isso neste caso exato, porque nenhum banco duravel o tinha aplicado. Medido antes
-- de editar, nos 33 bancos da instancia: `portal` tem 28 migracoes e nao tem a 034 nem a 035, e
-- as duas unicas bases com a 035 aplicada eram clones de medicao desta sessao. Depois da 035
-- entrar em qualquer base duravel, esta mesma regra transforma qualquer mudanca aqui em 036.

comment on view vw_trocas_partido is
    'Por pessoa: `partidos` e a sequencia das LINHAS de `filiacao` em ordem cronologica (uma entrada '
    'por linha, repeticao inclusa) e `trocas` conta os pares adjacentes em que o partido MUDA. '
    'A, B, A da 2 trocas e 3 partidos; A, A da 0 trocas e 2 partidos. Contar partidos distintos '
    'menos um subcontaria o retorno ao partido anterior, que e o caso que o leitor procura. '
    'O QUE PODE INFLAR O NUMERO, e o leitor precisa saber: a view conta LINHAS, nao filiacoes do '
    'mundo. Duas fontes descrevendo a mesma filiacao com `inicio` diferente dariam duas linhas, e a '
    'carga resolve isso por precedencia desde a rodada de conserto 2 (Ruling 142: periodo sobreposto '
    'ou mesmo inicio, a fonte que publica vence a que deduz). O que a carga NAO resolve e a SIGLA: '
    '`partido` e vocabulario verbatim de cada fonte, e duas linhas de periodos DISJUNTOS com duas '
    'siglas do mesmo partido contam como duas filiacoes aqui, inflando `cardinality(partidos)` e '
    'podendo inflar `trocas`. ISTO E PRE-CONDICAO, NAO NOTA DE RODAPE: antes de publicar esta '
    'contagem numa tela, resolva os seis pares de sigla medidos em 2026-11-06, porque sem eles a '
    'tela mostra troca que nao houve sobre pessoa NOMEADA. Os seis: PRB e REPUBLICANOS; PR e PL; '
    'SDD/SD e SOLIDARIEDADE; PMDB e MDB; S.PART. e S/Partido; PFL e DEM. O portal nao mostra '
    'filiacao hoje (Ruling 141), e e so por isso que declarar basta. A tabela de equivalencia '
    'pede data de corte por partido, e decisao de produto, declarada na Tarefa 13.';

comment on column filiacao.inicio is
    'Data em que a filiacao comeca, e o que ela SIGNIFICA depende da fonte da coleta. De '
    'senado_api/filiacoes_* e o `DataFiliacao` PUBLICADO. De camara_api/historico_* e INFERIDO: e o '
    'instante do primeiro evento de mandato da corrida de partido, nao a data em que a pessoa se '
    'filiou. Medido em 2026-11-06, nas 25 pessoas com identificador nas duas casas: os dois batem em '
    '23 pares e discordam em 14, por 1 a 102 dias. A precedencia da carga (Ruling 142) resolve a '
    'discordancia; este comentario existe para quem consultar a coluna sem passar pela carga.';

comment on column filiacao.fim is
    'Data em que a filiacao termina. NULO e AUSENCIA de informacao, nao "ainda no partido" (Ruling '
    '141): de senado_api e a filiacao sem `DataDesfiliacao`, e de camara_api/historico_* e a ultima '
    'corrida de partido, que fica aberta porque nao ha evento seguinte, inclusive para quem saiu da '
    'Camara anos atras. Quem puser filiacao na tela nao pode ler nulo como vinculo vigente.';
