-- Nucleo: pessoa e seus identificadores. Toda tabela de fato carrega coleta_id NOT NULL.
-- CPF nunca e guardado inteiro: so o sha256 (cruzamento) e os 4 ultimos digitos (exibicao).
create table pessoa (
    id             bigserial primary key,
    nome_civil     text not null,
    nome_urna      text,
    nascimento     date,
    uf_nascimento  char(2),
    municipio_nasc text,
    sexo           char(1),
    cpf_hash       bytea,
    cpf_4          char(4),
    coleta_id      bigint not null references coleta(id),
    criado_em      timestamptz not null default now()
);
create index pessoa_cpf_hash_ix on pessoa (cpf_hash) where cpf_hash is not null;

-- Grafias alternativas do nome (urna, civil de outra fonte), usadas na resolucao de identidade.
create table pessoa_alias (
    pessoa_id bigint not null references pessoa(id),
    alias     text not null,
    coleta_id bigint not null references coleta(id),
    primary key (pessoa_id, alias)
);

create table pessoa_identificador (
    pessoa_id   bigint not null references pessoa(id),
    sistema     text not null,                  -- 'camara' | 'senado' | 'tse' | 'tcu' | 'cgu'
    id_externo  text not null,
    confianca   numeric(4,3) not null check (confianca between 0 and 1),
    metodo      text not null,                  -- 'fonte_direta' | 'cpf_exato' | 'nome_nascimento' | 'humano'
    revisor     text,                           -- preenchido quando revisado por pessoa
    revisado_em timestamptz,
    coleta_id   bigint not null references coleta(id),
    primary key (sistema, id_externo)
);
create index pessoa_identificador_pessoa_ix on pessoa_identificador (pessoa_id);
