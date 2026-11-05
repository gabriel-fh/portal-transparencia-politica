-- Tarefa 8: resolucao de identidade. Tres necessidades do pipeline que o schema nao cobria.
--
-- 1. Data de nascimento e nome na candidatura. O aceite automatico exige data de nascimento
--    confirmada nas duas bases (Ruling 15): sem esta coluna o portao nunca fecha positivo. O TSE
--    publica DT_NASCIMENTO e NM_CANDIDATO; a camada bruta ja os guarda. `nome_civil` e o nome que o
--    identity compara com o da Camara e do Senado.
alter table candidatura
    add column nascimento date,
    add column nome_civil text;

-- 2. Proveniencia da decisao: a candidatura que provou (ou o humano que escolheu) o casamento. Nulo
--    para identificador de fonte direta, que nao vem de candidatura nenhuma. A chave primaria
--    continua (sistema, id_externo): uma pessoa tem no maximo UM identificador 'tse', o da primeira
--    candidatura resolvida; as demais eleicoes ligam so por candidatura.pessoa_id.
alter table pessoa_identificador add column candidatura_id bigint references candidatura(id);
create index pessoa_identificador_candidatura_ix on pessoa_identificador (candidatura_id)
    where candidatura_id is not null;

-- 3. Fila de revisao humana. Um item e o par (registro do sistema, candidatura proposta). Decisao
--    humana (estado aprovado ou reprovado) e imutavel para o algoritmo: nenhuma rodada a altera.
create table fila_identidade (
    id             bigserial primary key,
    sistema        text not null,                    -- 'camara' | 'senado'
    id_externo     text not null,                    -- id do registro no sistema
    candidatura_id bigint not null references candidatura(id),
    score          numeric(5,4) not null check (score between 0 and 1),
    motivo         text not null,
    estado         text not null default 'pendente' check (estado in ('pendente', 'aprovado', 'reprovado')),
    revisor        text,
    revisado_em    timestamptz,
    coleta_id      bigint not null references coleta(id),
    criado_em      timestamptz not null default now(),
    unique (sistema, id_externo, candidatura_id),
    -- estado decidido sem quem decidiu nem quando nao e decisao
    check (estado = 'pendente' or (revisor is not null and revisado_em is not null))
);
create index fila_identidade_pendente_ix on fila_identidade (sistema) where estado = 'pendente';
