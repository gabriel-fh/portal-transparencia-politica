-- Ruling 111: data ruim ANULA O CAMPO e a linha e gravada. O numero disso nao cabe em
-- `coleta.descartados`, e por isso esta coluna existe.
--
-- Numeracao (Ruling 87): `ls sql/` da 026 como maior em disco; proximo livre acima dela: 027. O
-- buraco do 013 continua vazio, e as migracoes 001 a 026 nao sao editadas.
--
-- POR QUE NAO REUSAR `descartados`: a 018 define aquela coluna como "linhas do corpo que a carga
-- descartou de proposito... o que a carga nao promoveu ao nucleo". Uma candidatura cuja data foi
-- anulada FOI promovida ao nucleo: ela esta em `candidatura`, publicavel, com `nascimento` nulo.
-- Contar as duas coisas na mesma coluna faria o numero mentir sobre o que aconteceu, e `descartados`
-- e lido como "o que o portal perdeu".
--
-- A inversao que criou esta coluna: antes do Ruling 111 a linha inteira era descartada, e 29
-- candidaturas reais de 1998 desapareciam do portal por causa de um campo (4 em 1994, 13 em 2002, 1
-- em 2018). A candidatura e o FATO que o portal publica (alguem concorreu a um cargo num ano), e
-- isso aconteceu independentemente de a data de nascimento estar podre; a data e EVIDENCIA para
-- casar identidade, nao o fato. O desfecho conservador acontece sozinho: candidatura sem data nao
-- casa automaticamente, porque o portao do aceite exige data confirmada nas duas bases.
alter table coleta add column datas_anuladas int;

comment on column coleta.datas_anuladas is
    'Campos de data que a carga anulou por serem ilegiveis ou implausiveis, COM A LINHA GRAVADA '
    '(Ruling 111). Nulo ate a carga rodar. Nao se confunde com `descartados`, que conta linha que '
    'NAO entrou no nucleo: aqui a linha entrou e so o campo virou nulo. Medido no TSE em 2026-11-06: '
    '1994 4, 1998 29, 2002 13, 2018 1, 2022 e 2026 zero. O efeito de uma data anulada e que a '
    'candidatura nunca e indexada pela identidade, entao este numero e a perda de aceite que ela custa.';
