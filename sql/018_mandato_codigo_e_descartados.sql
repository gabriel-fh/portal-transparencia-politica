-- Rodada de correcao 1 da Tarefa 9 (Rulings 95 e 96).
--
-- 1) `mandato.codigo_mandato`: o senador 6295 tem DOIS mandatos de Titular com o mesmo inicio, a mesma UF
--    e as mesmas duas legislaturas (medido em 2026-11-05: CodigoMandato 582 e 592, so o codigo e as janelas
--    de exercicio diferem). A chave natural (pessoa_id, cargo, inicio) nao guarda os dois, e escolher um
--    por adivinhacao descartaria o exercicio do outro: o 582 tem as janelas de 2020 e o 592 as de 2020 em
--    diante, as duas do mesmo senador. A chave passa a incluir o codigo que a PROPRIA fonte da ao mandato.
--    Camara nao tem esse codigo: fica nulo, e `nulls not distinct` mantem a unicidade de (pessoa, cargo,
--    inicio) para ela, que e o que valia antes.
alter table mandato add column codigo_mandato text;
alter table mandato drop constraint mandato_pessoa_id_cargo_inicio_key;
alter table mandato add constraint mandato_chave_natural_key
    unique nulls not distinct (pessoa_id, cargo, inicio, codigo_mandato);

-- 2) `coleta.descartados`: quantas linhas do corpo a CARGA deixou de gravar de proposito (voto de campo
--    vazio, orientacao vazia, ausencia do Senado). Nulo ate a carga rodar. Linha de log nao sobrevive ao
--    processo; dado descartado com numero e dado conhecido.
alter table coleta add column descartados int;
comment on column coleta.descartados is
    'Linhas do corpo que a carga descartou de proposito (campo vazio, ausencia); nulo ate a carga rodar. '
    'registros e o que a coleta guardou, descartados e o que a carga nao promoveu ao nucleo';
