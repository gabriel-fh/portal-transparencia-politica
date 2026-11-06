-- Tarefa 11: estado do backfill retomavel por era.
--
-- Numeracao (Ruling 87): `ls sql/` da 025 como maior em disco; proximo livre acima dela: 026. O
-- buraco do 013 NAO e preenchido, porque preencher mudaria a ordem de aplicacao entre banco novo e
-- banco migrado. As migracoes 001 a 025 nao sao editadas.
--
-- DESVIO DECLARADO DO PLANO, e a razao: o plano pede `backfill_estado (era int primary key, etapa
-- text, concluida_em timestamptz)`, e a mesma secao pede que `executar` grave "por era e etapa, e
-- salte o que ja tem `concluida_em`". As duas coisas nao cabem juntas: com `era` como chave primaria
-- existe UMA linha por era, entao so da para saltar a era inteira, e a restricao global da tarefa
-- (fonte indisponivel nao derruba a rodada, grava `erro` e segue) produz exatamente o estado que a
-- chave por era nao sabe representar: era andou inteira, UMA etapa dela falhou, e a retomada tem de
-- tentar aquela etapa de novo sem repetir as outras. Com `era` como chave, a era 2026 que concluiu
-- com o Senado fora do ar ficaria marcada como concluida e a retomada nunca mais tentaria o Senado,
-- que e o oposto do que a tarefa existe para resolver.
-- Logo a chave e `(era, etapa)`. `era` ganha indice proprio para a leitura "o que falta nesta era".
create table backfill_estado (
    era          int  not null,
    etapa        text not null,
    -- Nulo = etapa tentada e NAO concluida (alguma unidade dela falhou), ou nunca tentada. Preenchido
    -- = todas as unidades da etapa gravaram copia valida, e a retomada a salta.
    concluida_em timestamptz,
    -- Quantas unidades (fonte, recurso) a etapa tem e quantas falharam na ultima tentativa. Existe
    -- para o relatorio do `freshness` dizer "a etapa parou com 1 de 9 fontes fora" sem reler `coleta`.
    unidades     int not null default 0,
    falhas       int not null default 0,
    -- `clock_timestamp()` e nao `now()`: `now()` e o instante em que a TRANSACAO comecou, igual para
    -- todas as escritas dela, e uma rodada de backfill escreve esta tabela muitas vezes. Medido no
    -- irmao desta coluna em `freshness`: com `now()`, `ultima_coleta_ok` e `ultimo_erro` saem
    -- identicos e "a fonte esta caindo agora" para de ser detectavel na rodada em que ela caiu.
    tentada_em   timestamptz not null default clock_timestamp(),
    primary key (era, etapa)
);

create index backfill_estado_era_idx on backfill_estado (era);

comment on table backfill_estado is
    'Estado do backfill por (era, etapa). Linha com `concluida_em` preenchido e saltada pela retomada; '
    'linha com `concluida_em` nulo e tentada de novo. A era de valor 0 e a etapa `base`, que nao '
    'pertence a eleicao nenhuma (cadastro das casas e legislaturas, que toda era depois dela precisa).';
comment on column backfill_estado.era is
    'Ano da eleicao do TSE, ou 0 para a etapa `base`, que e anterior a toda era.';
comment on column backfill_estado.etapa is
    'Nome da etapa dentro da era (base, tse, camara_anual). Nao e nome de fonte: uma etapa junta as '
    'unidades (fonte, recurso) que tem de ser coletadas juntas para a etapa fazer sentido.';
comment on column backfill_estado.concluida_em is
    'Instante em que TODAS as unidades da etapa gravaram copia valida. Nulo enquanto alguma falhar: '
    'e o que torna a retomada capaz de tentar so o que falta.';
comment on column backfill_estado.falhas is
    'Unidades que levantaram FonteIndisponivel na ultima tentativa. Cada uma tem linha `coleta` com '
    'status `erro` e uma linha em `freshness`; aqui fica so a contagem, para o resumo.';

-- `freshness` existe desde a 001 e NUNCA foi escrita por ninguem: a Tarefa 11 e a primeira a
-- escrever, e por isso e a primeira que tem de dizer o que cada coluna significa. A tabela nao e
-- alterada (a 001 ja rodou e nao se edita); so recebe os comentarios que definem a semantica que o
-- `db.atualizar_freshness` implementa.
comment on table freshness is
    'Resumo POR FONTE de quando o portal soube e quando falhou. Uma linha por fonte, nao por recurso: '
    'o detalhe por recurso e por dia vive em `coleta`, que e o registro autoritativo. Esta tabela '
    'responde "a fonte esta velha?" e "a fonte esta caindo?" sem varrer `coleta`.';
comment on column freshness.ultima_coleta_ok is
    'Instante da ultima coleta desta fonte que produziu COPIA VALIDA, contando `ok` e `parcial`. '
    '`parcial` entra porque e copia validada com validacao mais fraca (ano do TSE sem piso de linhas '
    'medido), e nao falha: quem precisa separar os dois le `coleta.status`, onde a distincao e exata. '
    'Fonte que so coletou `parcial` ficaria, no outro desenho, indistinguivel de fonte nunca coletada.';
comment on column freshness.ultimo_erro is
    'Instante da ultima falha desta fonte. NAO e limpo por sucesso posterior, de proposito: "quando '
    'esta fonte falhou pela ultima vez" e um fato, e apagar o fato esconderia instabilidade que o '
    'operador precisa ver. Entao: velho = `ultima_coleta_ok` antigo; caindo agora = `ultimo_erro` '
    'maior que `ultima_coleta_ok`.';
comment on column freshness.ultimo_erro_msg is
    'Motivo da falha de `ultimo_erro`, como a `FonteIndisponivel` o descreveu (status HTTP, tipo de '
    'conteudo inesperado, disjuntor aberto). Truncado no tamanho que couber numa tela.';
