-- Ruling 34: sg_ue entra na chave natural. Medido em 2012: 91 pares (turno, SQ) repetidos entre
-- candidatos de municipios diferentes; sem a unidade eleitoral a carga fundiria pessoas distintas.
-- Nulo permitido (linhas antigas e testes); NULLS NOT DISTINCT mantem a unicidade nesse caso.
alter table candidatura add column sg_ue text;
alter table candidatura drop constraint candidatura_ano_turno_sq_candidato_key;
alter table candidatura add constraint candidatura_chave_natural
    unique nulls not distinct (ano, turno, sg_ue, sq_candidato);
