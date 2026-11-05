-- Tarefa 8b: fusao de pessoa pelo cpf_hash do TSE. O mesmo ser humano como deputado e como senador
-- virava DUAS linhas `pessoa`, com o historico partido em dois, e o teste de unicidade de
-- identificador passava limpo justamente porque eram pessoas distintas. Fere a promessa central do
-- portal, que e historico unificado.
--
-- Numeracao: `ls sql/` tinha 001 a 012 e 014, e a 013 e um buraco (ficou RESERVADA num plano para
-- esta tarefa e a 014 passou na frente). Ruling 90: o prefixo e o proximo livre ACIMA do maior em
-- disco, logo 015 e nao 013. Preencher o buraco faria uma migracao nova rodar ANTES da 014 em banco
-- novo e DEPOIS dela em banco existente (`migrate` aplica em ordem de nome e salta o que
-- `schema_migracao` ja registra), e as duas ordens divergiriam para sempre.
--
-- A FUSAO NAO APAGA A LINHA ABSORVIDA. Ela ganha `fundida_em` e um registro em `pessoa_fusao` com a
-- contagem do que moveu. A linha fica por tres razoes: todo ponteiro externo para ela continua
-- valido; o que havia nela continua auditavel; e desfazer uma fusao errada e uma correcao de dado,
-- nao uma arqueologia.
alter table pessoa add column fundida_em bigint references pessoa(id);
comment on column pessoa.fundida_em is
    'Pessoa que absorveu esta linha (Tarefa 8b); nula no caso normal. Linha com fundida_em nao e '
    'apagada: os fatos dela foram reatribuidos e o que moveu esta em pessoa_fusao';

-- Sem cadeia: se A absorveu B, B nao pode absorver C. `fusao.executar` recusa manter pessoa que ja
-- tem `fundida_em`, e este indice parcial e o que vale quando o codigo errar: so quem NAO foi
-- fundida pode ser `mantida`. Uma cadeia obrigaria todo consumidor a seguir o ponteiro em recursao.
create index pessoa_fundida_em_ix on pessoa (fundida_em) where fundida_em is not null;
alter table pessoa add constraint pessoa_fundida_em_nao_e_ela_mesma check (fundida_em is distinct from id);

-- O registro da operacao destrutiva. `movidos` guarda a contagem por tabela de fato (e os
-- identificadores que a absorvida tinha), que e o que permite conferir depois se alguma tabela foi
-- esquecida: um total sozinho nao pega tabela faltando.
create table pessoa_fusao (
    id        bigserial primary key,
    mantida   bigint not null references pessoa(id),
    absorvida bigint not null references pessoa(id),
    evidencia text   not null,                       -- 'cpf_hash' | texto do humano que decidiu
    movidos   jsonb  not null,
    coleta_id bigint not null references coleta(id), -- a coleta do TSE que trouxe o cpf_hash do elo
    criado_em timestamptz not null default now(),
    -- uma pessoa e absorvida UMA vez so: a segunda fusao da mesma linha reatribuiria fato que nao
    -- esta mais nela e gravaria contagem zero como se tivesse feito algo
    unique (absorvida),
    check (mantida <> absorvida)
);
create index pessoa_fusao_mantida_ix on pessoa_fusao (mantida);
