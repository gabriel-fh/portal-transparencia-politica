-- Elo de identidade da candidatura: o TSE e a unica fonte que publica CPF. So o sha256 e os 4 ultimos
-- digitos sao guardados (o CPF inteiro nunca entra, nem na camada bruta). Colunas nulas quando o TSE
-- nao publica o CPF (anos municipais recentes vem com sentinela, medido em 2024).
alter table candidatura
    add column cpf_hash bytea,
    add column cpf_4    char(4);
create index candidatura_cpf_hash_ix on candidatura (cpf_hash) where cpf_hash is not null;
