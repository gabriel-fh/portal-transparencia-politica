-- Ruling 82: recusa humana e DECISAO, e nao so estado de item de fila.
--
-- `reprovar` escrevia apenas `fila_identidade.estado = 'reprovado'`. Mas o proprio desenho (Ruling
-- 69) diz que o item e artefato operacional, que pode ser apagado, e que a decisao e o fato: a
-- aprovacao sobrevivia a perda do item e a recusa nao, porque nao havia onde ela sobreviver. Medido:
-- apagado o item, a rodada seguinte aceitava e PUBLICAVA o par que um humano havia recusado.
--
-- `recusada` tambem e o estado que faltava para distinguir "rebaixada esperando revisao" (`perdida`)
-- de "rebaixada e recusada por humano". Linha `recusada` tem `metodo = 'humano'`, `confianca = 0` (e
-- exatamente o que o humano afirmou: estas duas NAO sao a mesma pessoa) e `revisor`/`revisado_em`
-- preenchidos, como qualquer decisao humana.
alter table identidade_decisao drop constraint identidade_decisao_estado_check;
alter table identidade_decisao add constraint identidade_decisao_estado_check
    check (estado in ('ativa', 'perdida', 'recusada'));

comment on column identidade_decisao.estado is
    'ativa (evidencia viva) | perdida (rebaixada pela reavaliacao, esperando humano) | '
    'recusada (humano disse que o par esta errado; nunca mais proposto)';

-- Instante em que o `estado` atual passou a valer. Nenhuma coluna existente serve: `criado_em` e a
-- insercao da linha e `revisado_em` so existe em decisao humana, entao nao havia como dizer "em
-- revisao desde <data>" sem usar o `criado_em` do item de fila, que e o artefato que o desenho
-- autoriza apagar. A Tarefa 12 precisa disso para mostrar ligacao nao confirmada com data.
--
-- Anulavel de proposito: as linhas escritas antes desta coluna nao tem instante de transicao
-- conhecido, e a migracao NAO inventa um (`criado_em` nao serve: uma decisao pode ter ido de `ativa`
-- para `perdida` e voltado). NULL quer dizer "antes desta coluna existir".
alter table identidade_decisao add column estado_em timestamptz;
