-- Ruling 93: o banco passa a IMPEDIR cadeia de `fundida_em`, em vez de so o codigo.
--
-- A 015 afirma, no comentario de `pessoa_fundida_em_ix`, que aquele indice parcial "e o que vale
-- quando o codigo errar: so quem NAO foi fundida pode ser `mantida`". A afirmacao e FALSA e foi
-- medida: indice nao unico nao impoe nada, e `update pessoa set fundida_em = ...` monta a cadeia
-- `3 -> 2 -> 1` sem uma reclamacao. A 015 nao e editada (ela ja rodou, e `migrate` a saltaria em
-- silencio deixando banco novo e banco antigo divergentes): a correcao vive aqui.
--
-- O QUE O POSTGRES 16 ACEITOU E RECUSOU, medido num banco limpo antes de escolher:
--
--   1. chave estrangeira para INDICE UNICO PARCIAL `(id) where fundida_em is null`:
--      RECUSA, "there is no unique constraint matching given keys for referenced table".
--      ARMADILHA: `references pessoa (id)` com o indice parcial no lugar e ACEITO, porque casa com
--      a CHAVE PRIMARIA e nao com o indice parcial. Parece ter funcionado e nao impoe nada: as tres
--      cadeias passaram. E o tipo de coisa que a proxima pessoa vai reintroduzir achando que
--      simplificou a constraint composta abaixo, e o banco nao vai reclamar: a unica forma de ver a
--      diferenca e tentar montar uma cadeia.
--   2. constraint de EXCLUSAO: RECUSA, "data type bigint has no default operator class for access
--      method gist" (precisaria de btree_gist, extensao que o projeto nao usa).
--   3. TRIGGER: funciona, e impede as tres. Nao escolhido: plpgsql proprio para o que o modelo
--      declarativo resolve, e o idioma deste projeto e constraint.
--   4. COLUNA GERADA + unique composto + chave estrangeira composta: funciona, declarativa, e e
--      esta. Impede os TRES casos, medidos um a um:
--        - fundir dentro de quem ja foi fundida (3 -> 2 com 2 ja fundida): RECUSA
--        - fundir quem ja absorveu alguem (1 -> 3 com 2 -> 1 no lugar): RECUSA, pelo lado
--          referenciado, que e o caso que um trigger ingenuo deixaria passar
--        - auto-referencia (2 -> 2): RECUSA
--
-- Nenhuma das duas colunas abaixo e escrita por ninguem: as duas sao GERADAS, entao nao ha valor
-- para alguem preencher errado.
alter table pessoa
    add column nao_fundida boolean generated always as (fundida_em is null) stored,
    add column alvo_vivo   boolean generated always as (true) stored;

comment on column pessoa.nao_fundida is
    'Derivada de fundida_em, existe so para a chave estrangeira pessoa_sem_cadeia poder exigir que o '
    'alvo de uma fusao nao tenha sido fundido. Nao e escrita por ninguem';
comment on column pessoa.alvo_vivo is
    'Constante true, existe so para ser o lado referenciador de pessoa_sem_cadeia: o Postgres nao '
    'aceita literal em chave estrangeira. Nao e escrita por ninguem';

alter table pessoa add constraint pessoa_id_nao_fundida_uq unique (id, nao_fundida);

-- A chave: `fundida_em` so pode apontar para uma linha cujo `nao_fundida` e verdadeiro. Com
-- `fundida_em` nulo (o caso normal) a chave estrangeira nao e exigida, porque MATCH SIMPLE dispensa
-- a verificacao quando qualquer coluna referenciadora e nula.
alter table pessoa add constraint pessoa_sem_cadeia
    foreign key (fundida_em, alvo_vivo) references pessoa (id, nao_fundida);
