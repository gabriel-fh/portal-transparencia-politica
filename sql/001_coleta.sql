-- Proveniencia: toda tabela de fato aponta para coleta(id) via coleta_id NOT NULL.
create table if not exists schema_migracao (
    nome        text primary key,
    aplicada_em timestamptz not null default now()
);

create table coleta (
    id          bigserial primary key,
    fonte       text not null,                         -- 'camara_api' | 'senado_adm' | 'tse_cdn' | ...
    recurso     text not null,                         -- endpoint ou nome do arquivo
    url         text not null,
    dt_coleta   timestamptz not null default now(),
    dt_fato     date,                                  -- quando a fonte diz que o dado vale
    caminho_raw text not null,                         -- particao Parquet correspondente
    status      text not null check (status in ('ok', 'parcial', 'erro')),
    registros   int
);

create table freshness (
    fonte            text primary key,
    ultima_coleta_ok timestamptz,
    ultimo_erro      timestamptz,
    ultimo_erro_msg  text
);
