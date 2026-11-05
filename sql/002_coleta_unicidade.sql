-- Uma linha de coleta por (fonte, recurso, dia): a particao Parquet do dia e substituida a cada
-- recoleta, entao a linha precisa ser 1:1 com o arquivo, senao a mais antiga teria proveniencia falsa.
-- Indice unico (nao constraint) porque a chave e uma expressao. O dia e em UTC: `::date` direto
-- sobre timestamptz depende do fuso da sessao e nao e imutavel.
create unique index coleta_fonte_recurso_dia_uq
    on coleta (fonte, recurso, ((dt_coleta at time zone 'UTC')::date));
