-- P-E (Ruling 78 no lugar): uma pessoa nao pode ter duas candidaturas do mesmo ano, cargo e TURNO.
-- Uma das duas seria, necessariamente, de outro ser humano, e o portal publicaria o historico de uma
-- pessoa no nome de outra.
--
-- O turno entra na chave de proposito: a mesma pessoa aparece legitimamente nos turnos 1 e 2 do mesmo
-- cargo, entao `(pessoa_id, ano, cargo)` recusaria caso certo. `nulls not distinct` porque `turno` e
-- anulavel (linhas antigas e testes); sem isso, duas candidaturas de turno NULL escapariam. O cargo
-- entra normalizado (`upper(btrim(...))`), que e como o pipeline sempre o compara: o TSE publica
-- "Deputado Federal " e "DEPUTADO FEDERAL" como o mesmo cargo.
--
-- Esta constraint so pode existir depois do Ruling 78, que faz o rebaixamento liberar
-- `candidatura.pessoa_id`. Antes dele a vaga ficava presa por uma ligacao sem evidencia viva, e o
-- indice derrubava a rodada seguinte (medido: `UniqueViolation`, com o rollback desfazendo o proprio
-- rebaixamento e deixando publicado o aceite de data divergente).
--
-- O update abaixo aplica o Ruling 78 ao dado que ja existe: ligacao sem decisao ativa e atribuicao
-- que o portal mostra sem prova, e agora e invariante que nao exista. A proxima rodada reconstroi a
-- ligacao de quem tiver evidencia, com decisao nova. Para ver o que sera liberado antes de migrar:
--   select c.id, c.pessoa_id from candidatura c where c.pessoa_id is not null and not exists
--     (select 1 from identidade_decisao d where d.candidatura_id = c.id
--        and d.pessoa_id = c.pessoa_id and d.estado = 'ativa');
update candidatura set pessoa_id = null
where pessoa_id is not null
  and not exists (
      select 1 from identidade_decisao d
      where d.candidatura_id = candidatura.id and d.pessoa_id = candidatura.pessoa_id
        and d.estado = 'ativa');

-- Se a criacao falhar, sobrou pessoa com DUAS ligacoes de evidencia viva no mesmo ano, cargo e turno
-- (o caminho conhecido e um humano aprovar uma candidatura enquanto outra da mesma vaga tem aceite
-- algoritmico ativo). Falhar alto aqui e o certo: a escolha de qual das duas e a pessoa certa nao e
-- de uma migracao. A consulta de diagnostico:
--   select pessoa_id, ano, upper(btrim(cargo)), turno, count(*), array_agg(id) from candidatura
--     where pessoa_id is not null group by 1,2,3,4 having count(*) > 1;
create unique index candidatura_pessoa_vaga_ux
    on candidatura (pessoa_id, ano, upper(btrim(cargo)), turno) nulls not distinct
    where pessoa_id is not null;
