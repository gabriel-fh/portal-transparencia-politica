-- Vinculos da pessoa com cargos, eleicoes e partidos.
create table mandato (
    id          bigserial primary key,
    pessoa_id   bigint not null references pessoa(id),
    cargo       text not null,                  -- 'deputado_federal' | 'senador' | 'presidente' | ...
    uf          char(2),
    municipio   text,
    partido     text,
    legislatura int,
    inicio      date not null,
    fim         date,
    condicao    text,                           -- 'titular' | 'suplente' | 'substituto'
    coleta_id   bigint not null references coleta(id),
    -- chave natural para cargas idempotentes. NULLS NOT DISTINCT e defensivo: hoje inicio e NOT NULL,
    -- entao nenhum NULL pode ocorrer; vale se essa coluna um dia passar a aceitar nulo
    unique nulls not distinct (pessoa_id, cargo, inicio)
);
create index mandato_pessoa_ix on mandato (pessoa_id);

create table candidatura (
    id             bigserial primary key,
    pessoa_id      bigint references pessoa(id),   -- nulo ate a resolucao de identidade (Task 8)
    ano            int not null,
    turno          int,
    cargo          text not null,
    uf             char(2),
    municipio      text,
    partido        text,
    coligacao      text,
    sq_candidato   text not null,
    situacao_cand  text,                           -- deferido | indeferido | inelegivel | ...
    situacao_turno text,                           -- eleito | nao eleito | suplente | ...
    coleta_id      bigint not null references coleta(id),
    -- o mesmo SQ aparece nos dois turnos de governador e presidente (medido no TSE 2026)
    unique nulls not distinct (ano, turno, sq_candidato)
);
create index candidatura_pessoa_ix on candidatura (pessoa_id) where pessoa_id is not null;

create table filiacao (
    pessoa_id bigint not null references pessoa(id),
    partido   text not null,
    inicio    date,
    fim       date,
    coleta_id bigint not null references coleta(id),
    unique nulls not distinct (pessoa_id, partido, inicio)
);
create index filiacao_pessoa_ix on filiacao (pessoa_id);
