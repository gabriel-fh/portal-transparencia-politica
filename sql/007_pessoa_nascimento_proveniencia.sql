-- Ruling 56 e 61: proveniencia do grupo de campos de nascimento na pessoa, a unica tabela montada de
-- varias fontes. nascimento_coleta_id cobre TRES colunas juntas: nascimento, uf_nascimento e
-- municipio_nasc, que vem sempre do mesmo corpo (o detalhe do senador). E gravada quando esse corpo e
-- carregado para a pessoa, nao quando um campo chega preenchido (naturalidade ausente nao a anula).
-- NULO significa "veio da mesma coleta da pessoa" (Camara: o CSV traz tudo). Quem passar a preencher
-- qualquer dessas tres colunas a partir de outra coleta tem de gravar esta coluna junto. O portal le
-- coalesce(nascimento_coleta_id, coleta_id). Modelo ideal, a revisitar: proveniencia por campo.
alter table pessoa add column nascimento_coleta_id bigint references coleta(id);
comment on column pessoa.nascimento_coleta_id is
    'Coleta de onde vieram nascimento, uf_nascimento e municipio_nasc; nulo = a mesma coleta da pessoa (coleta_id)';

-- Ruling 62: o mandato de senador dura 8 anos e atravessa duas legislaturas; a coluna guarda so a de inicio.
comment on column mandato.legislatura is
    'Legislatura de INICIO do mandato. Mandato de 8 anos atravessa duas: filtrar por data (inicio, fim), nunca por legislatura';

-- Ruling 57: o schema precisa saber dizer "nao chegou corpo". Coleta com status 'erro' nao tem
-- Parquet; as demais continuam exigindo o caminho.
alter table coleta alter column caminho_raw drop not null;
alter table coleta add constraint coleta_caminho_conforme_status
    check (status = 'erro' or caminho_raw is not null);
