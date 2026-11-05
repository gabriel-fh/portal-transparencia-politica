-- Ruling 56: proveniencia por campo na pessoa, a unica tabela montada de varias fontes. O nascimento
-- do senador vem do detalhe, nao da lista que criou a pessoa. Nula quando o dado veio da mesma coleta
-- da pessoa (Camara: o CSV traz tudo). O portal le coalesce(nascimento_coleta_id, coleta_id).
alter table pessoa add column nascimento_coleta_id bigint references coleta(id);

-- Ruling 57: o schema precisa saber dizer "nao chegou corpo". Coleta com status 'erro' nao tem
-- Parquet; as demais continuam exigindo o caminho.
alter table coleta alter column caminho_raw drop not null;
alter table coleta add constraint coleta_caminho_conforme_status
    check (status = 'erro' or caminho_raw is not null);
