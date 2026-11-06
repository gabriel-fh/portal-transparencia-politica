-- Ruling 115: a falha de uma coleta ganha casa duravel POR RECURSO, e um leitor na mesma rodada.
--
-- Numeracao (Ruling 87): `ls sql/` da 027 como maior em disco; proximo livre acima dela: 028. O
-- buraco do 013 continua vazio, e as migracoes 001 a 027 nao sao editadas.
--
-- POR QUE ESTA COLUNA EXISTE, e por que ela nao e a coluna que o achado 10 condena. O Ruling 112
-- aboliu a lista de classes de `except` na fronteira de resiliencia: ela captura `Exception`, porque
-- enumerar classes de biblioteca de terceiros e aposta que se perde a cada versao nova (medido em
-- polars 2.1.0: nenhuma excecao do polars e `ValueError`, nem `zipfile.BadZipFile`). O que torna a
-- captura larga SEGURA e o operador poder distinguir corpo ruim de defeito nosso SEM abrir
-- traceback, e para isso a classe da excecao tem de sobreviver ao processo.
--
-- Antes desta migracao ela nao sobrevivia direito: a classe e a mensagem iam para
-- `freshness.ultimo_erro_msg`, que e POR FONTE e guarda so a ULTIMA. Medido no desenho: numa rodada
-- de 19 eras do TSE sobrevive UMA mensagem de `tse_cdn`, e as outras dezoito existem apenas na saida
-- do terminal, que rola. A linha `coleta` com `status='erro'` ja dizia QUAL recurso falhou, por
-- (fonte, recurso, dia); o que faltava era POR QUE, no mesmo lugar.
--
-- O achado 10 desta revisao condena coluna justificada por um leitor que NAO EXISTE (`unidades`,
-- `falhas` e `tentada_em` da 026 prometiam o relatorio do `freshness` e nunca foram lidas). Entao o
-- leitor desta entra na mesma rodada: `db.falhas_por_recurso` le estas duas colunas e
-- `cli freshness` as imprime, uma linha por recurso cujo ultimo estado e erro. Coluna com leitor nao
-- e a coluna do achado 10; coluna sem leitor e.
--
-- `freshness.ultimo_erro_msg` FICA como esta, e nao e duplicacao: ela responde "a fonte esta caindo
-- agora?", que e por fonte e por instante, e esta responde "o que este recurso tem?", que e por
-- recurso. As duas perguntas sao diferentes e as duas aparecem na mesma tela.
alter table coleta add column erro_classe text;
alter table coleta add column erro_msg    text;

-- A invariante: so linha de erro carrega motivo. Uma coleta `ok` com motivo de falha seria a
-- contradicao que a 007 ja impede no outro eixo (`caminho_raw` nulo exige status `erro`). Linha de
-- erro antiga continua valida com os dois nulos, porque nada os preenchia antes desta migracao, e e
-- por isso que o check admite nulo nos dois lados.
alter table coleta add constraint coleta_erro_conforme_status
    check (status = 'erro' or (erro_classe is null and erro_msg is null));

comment on column coleta.erro_classe is
    'Nome da CLASSE da excecao que fez esta coleta falhar (`FonteIndisponivel`, `BadZipFile`, '
    '`ShapeError`, `InvalidOperationError`). E o campo que separa as duas naturezas sem traceback: '
    '`FonteIndisponivel` e condicao esperada e sai com codigo 0 na rodada (Ruling 112); qualquer '
    'outra classe e corpo que chegou inteiro e nao presta, ou defeito nosso, e reprova a rodada. '
    'Nulo em linha que nao e `erro`, e em linha de `erro` anterior a esta migracao.';
comment on column coleta.erro_msg is
    'Mensagem da falha desta coleta, com o rotulo da natureza na frente (fonte fora do ar, corpo '
    'recusado pela validacao, corpo ilegivel ou defeito de codigo). Diferente de '
    '`freshness.ultimo_erro_msg`, que e POR FONTE e guarda so a ultima: esta e por (fonte, recurso, '
    'dia) e sobrevive a rodada de 19 eras em que uma fonte falha dezoito vezes.';
