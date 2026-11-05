-- Ruling 69: identificador e decisao sao fatos diferentes. `pessoa_identificador` diz quem e a pessoa
-- no sistema X (um fato por pessoa, e a chave (sistema, id_externo) o impoe). `identidade_decisao`
-- guarda a evidencia que ligou UM registro a UMA candidatura: um fato por par, em toda eleicao, com
-- metodo, confianca, as duas coletas e quem decidiu. A auditoria "todo aceite automatico tem data
-- confirmada" roda sobre esta tabela, nao sobre o identificador (que so cobre a primeira eleicao).
create table identidade_decisao (
    id                  bigserial primary key,
    sistema             text not null,                -- sistema do registro: 'camara' | 'senado'
    id_externo          text not null,                -- id do registro nesse sistema
    candidatura_id      bigint not null references candidatura(id),
    pessoa_id           bigint not null references pessoa(id),
    metodo              text not null check (metodo in ('nome_nascimento', 'humano')),
    -- 'perdida' (Ruling 70): decisao algoritmica cuja confirmacao de data deixou de valer numa
    -- recarga. A ligacao nao e apagada; o par volta para a fila. Decisao humana nunca vira perdida.
    estado              text not null default 'ativa' check (estado in ('ativa', 'perdida')),
    confianca           numeric(4,3) not null check (confianca between 0 and 1),
    score               numeric(5,4) check (score between 0 and 1),
    revisor             text,
    revisado_em         timestamptz,
    coleta_id           bigint not null references coleta(id),   -- coleta da candidatura (TSE)
    coleta_registro_id  bigint not null references coleta(id),   -- coleta do registro (Camara ou Senado)
    criado_em           timestamptz not null default now(),
    unique (sistema, id_externo, candidatura_id),
    check (metodo <> 'humano' or (revisor is not null and revisado_em is not null))
);
create index identidade_decisao_candidatura_ix on identidade_decisao (candidatura_id);

-- Achado 8: "uma pessoa, um identificador por sistema" passa a ser do banco, nao so do codigo.
-- Parcial: sistemas como tcu e cgu podem ter varios identificadores legitimos por pessoa.
create unique index pessoa_identificador_pessoa_sistema_ux
    on pessoa_identificador (pessoa_id, sistema) where sistema in ('camara', 'senado', 'tse');

comment on column pessoa_identificador.metodo is
    'fonte_direta | cpf_exato | nome_nascimento | nome_nascimento_perdida (data deixou de confirmar, par reaberto na fila) | humano';
