-- Fixture do portal: pequena, feita a mao, e TODA SINTETICA.
--
-- Ruling 119: o gate do Playwright nao pode depender do `portal_med11` nem de rede. Este arquivo
-- semeia, num banco criado na hora e migrado por `python -m portal.cli migrate`, exatamente os
-- casos que os testes afirmam. Nada aqui e dado real:
--
--   * nenhuma pessoa existe. Os nomes foram inventados para esta fixture;
--   * nenhum CPF real, nem o hash de um. `cpf_hash` aqui e uma constante de 32 bytes escrita a mao
--     (`\x51...`), nao o HMAC de digito nenhum: o pepper vive fora do banco e nao e usado aqui;
--   * as URLs de `coleta` sao as dos arquivos publicos de verdade, porque e o que o portal
--     renderiza e o teste confere que comeca com http. Nenhuma e baixada durante o teste.
--
-- CADA CASO ESTA DECLARADO, e os que vieram do dado medido dizem o numero que os gerou. A forma 7
-- do padrao de despacho (fixture real e insuficiente ao mesmo tempo) e o motivo de a fixture ser
-- sintetica e declarada em vez de um recorte do banco de medicao: o recorte nao tem os casos que
-- esta tela precisa provar (nenhuma vereadora, nenhuma decisao `perdida` nem `recusada`, nenhum par
-- bloqueado por identificador humano; medido em 2026-11-06 no portal_med11).

-- ---------------------------------------------------------------------------------------------
-- COLETAS. Uma por (fonte, recurso, dia). O portal liga cada fato a linha que o trouxe.
-- ---------------------------------------------------------------------------------------------
insert into coleta (id, fonte, recurso, url, dt_coleta, dt_fato, caminho_raw, status, registros, descartados, datas_anuladas) values
 (1, 'camara_arquivos', 'deputados',            'https://dadosabertos.camara.leg.br/arquivos/deputados/csv/deputados.csv',                      '2026-11-05 09:00:00+00', '2026-11-05', 'raw/camara_arquivos/deputados/dt=2026-11-05', 'ok', 7, 0, 0),
 (2, 'camara_arquivos', 'votacoes_2026',        'https://dadosabertos.camara.leg.br/arquivos/votacoes/csv/votacoes-2026.csv',                   '2026-11-05 09:01:00+00', '2026-11-05', 'raw/camara_arquivos/votacoes_2026/dt=2026-11-05', 'ok', 4, 0, 0),
 (3, 'camara_arquivos', 'votacoes_votos_2026',  'https://dadosabertos.camara.leg.br/arquivos/votacoesVotos/csv/votacoesVotos-2026.csv',         '2026-11-05 09:02:00+00', '2026-11-05', 'raw/camara_arquivos/votacoes_votos_2026/dt=2026-11-05', 'ok', 5, 0, 0),
 (4, 'camara_arquivos', 'votacoes_orient_2026', 'https://dadosabertos.camara.leg.br/arquivos/votacoesOrientacoes/csv/votacoesOrientacoes-2026.csv', '2026-11-05 09:03:00+00', '2026-11-05', 'raw/camara_arquivos/votacoes_orient_2026/dt=2026-11-05', 'ok', 3, 0, 0),
 (5, 'camara_arquivos', 'eventos_2026',         'https://dadosabertos.camara.leg.br/arquivos/eventos/csv/eventos-2026.csv',                     '2026-11-05 09:04:00+00', '2026-11-05', 'raw/camara_arquivos/eventos_2026/dt=2026-11-05', 'ok', 6, 0, 0),
 (6, 'camara_arquivos', 'presenca_2026',        'https://dadosabertos.camara.leg.br/arquivos/eventosPresencaDeputados/csv/eventosPresencaDeputados-2026.csv', '2026-11-05 09:05:00+00', '2026-11-05', 'raw/camara_arquivos/presenca_2026/dt=2026-11-05', 'ok', 8, 0, 0),
 (7, 'camara_arquivos', 'proposicoes_2026',     'https://dadosabertos.camara.leg.br/arquivos/proposicoes/csv/proposicoes-2026.csv',             '2026-11-05 09:06:00+00', '2026-11-05', 'raw/camara_arquivos/proposicoes_2026/dt=2026-11-05', 'ok', 2, 0, 0),
 (8, 'camara_arquivos', 'autores_2026',         'https://dadosabertos.camara.leg.br/arquivos/proposicoesAutores/csv/proposicoesAutores-2026.csv', '2026-11-05 09:07:00+00', '2026-11-05', 'raw/camara_arquivos/autores_2026/dt=2026-11-05', 'ok', 3, 0, 0),
 (9, 'senado_api',      'senadores_atual',      'https://legis.senado.leg.br/dadosabertos/senador/lista/atual',                                 '2026-11-05 08:30:00+00', '2026-11-05', 'raw/senado_api/senadores_atual/dt=2026-11-05', 'ok', 2, 0, 0),
 (10, 'tse_cdn',        'consulta_cand_2022',   'https://cdn.tse.jus.br/estatistica/sead/odsele/consulta_cand/consulta_cand_2022.zip',           '2026-11-04 22:10:00+00', '2026-11-04', 'raw/tse_cdn/consulta_cand_2022/dt=2026-11-04', 'ok', 6, 0, 0),
 -- 2024 e a eleicao municipal: o TSE suprimiu o CPF em 100% das 463.914 linhas (medido na Tarefa 8),
 -- entao as candidaturas desta coleta entram sem `cpf_hash` e nao cruzam com antecedente nenhum.
 (11, 'tse_cdn',        'consulta_cand_2024',   'https://cdn.tse.jus.br/estatistica/sead/odsele/consulta_cand/consulta_cand_2024.zip',           '2026-11-04 22:20:00+00', '2026-11-04', 'raw/tse_cdn/consulta_cand_2024/dt=2026-11-04', 'parcial', 2, 0, 0),
 -- 2026 traz `situacao_cand` com a sentinela `#NE` em 100% das linhas, que a carga anula: e o campo
 -- que detectaria candidatura indeferida, e ele nao existe nesta era.
 (12, 'tse_cdn',        'consulta_cand_2026',   'https://cdn.tse.jus.br/estatistica/sead/odsele/consulta_cand/consulta_cand_2026.zip',           '2026-11-04 22:30:00+00', '2026-11-04', 'raw/tse_cdn/consulta_cand_2026/dt=2026-11-04', 'ok', 3, 0, 1);

-- COLETA SEM CARGA: copia valida mais nova que tudo o que o nucleo referencia desta fonte. E o
-- caso que a divida da `freshness` existe para expor: `ultima_coleta_ok` anda, as tabelas de fato
-- continuam apontando para a coleta anterior, e quem le a tela conclui que o numero e do dia da
-- coleta. Nenhuma linha de fato aponta para esta: e esse o ponto.
insert into coleta (id, fonte, recurso, url, dt_coleta, dt_fato, caminho_raw, status, registros, descartados, datas_anuladas) values
 (14, 'camara_arquivos', 'deputados', 'https://dadosabertos.camara.leg.br/arquivos/deputados/csv/deputados.csv', '2026-11-06 07:00:00+00', '2026-11-06', 'raw/camara_arquivos/deputados/dt=2026-11-06', 'ok', 7, 0, 0);

-- Recurso QUEBRADO AGORA: a linha de erro sem copia valida mais nova da mesma chave. O rodape a
-- mostra com a classe, que e o que separa fonte fora do ar de defeito nosso (Ruling 115).
insert into coleta (id, fonte, recurso, url, dt_coleta, dt_fato, caminho_raw, status, registros, erro_classe, erro_msg) values
 (13, 'tse_cdn', 'consulta_cand_2018', 'https://cdn.tse.jus.br/estatistica/sead/odsele/consulta_cand/consulta_cand_2018.zip', '2026-11-06 01:15:00+00', null, null, 'erro', null,
  'FonteIndisponivel', 'fonte fora do ar: HTTP 503 em cdn.tse.jus.br apos 3 tentativas');

-- A coleta que SO `bloco_partido` referencia: no banco de medicao e assim que as coletas de
-- `bloco_589` e `bloco_590` aparecem, e e o caso que a uniao incompleta da 029 escondia.
insert into coleta (id, fonte, recurso, url, dt_coleta, dt_fato, caminho_raw, status, registros, descartados, datas_anuladas) values
 (15, 'camara_api', 'bloco_589', 'https://dadosabertos.camara.leg.br/api/v2/blocos/589', '2026-11-05 08:00:00+00', '2026-11-05', 'raw/camara_api/bloco_589/dt=2026-11-05', 'ok', 3, 0, 0);

select setval('coleta_id_seq', 15, true);

-- Resumo por fonte. `tse_cdn` esta CAINDO AGORA (ultimo erro depois da ultima copia valida), e o
-- erro nao e limpo por sucesso posterior, de proposito (migracao 026).
insert into freshness (fonte, ultima_coleta_ok, ultimo_erro, ultimo_erro_msg) values
 -- camara_arquivos coletou de novo em 06/11 07:00 e a carga nao rodou: o nucleo ainda usa a copia
 -- de 05/11 09:07, e o rodape tem de dizer isso em vez de deixar o leitor supor
 ('camara_arquivos', '2026-11-06 07:00:00+00', null, null),
 ('camara_api',      '2026-11-05 08:00:00+00', null, null),
 ('senado_api',      '2026-11-05 08:30:00+00', null, null),
 ('tse_cdn',         '2026-11-04 22:30:00+00', '2026-11-06 01:15:00+00', 'fonte fora do ar: HTTP 503 em cdn.tse.jus.br apos 3 tentativas');

-- ---------------------------------------------------------------------------------------------
-- PESSOAS. Nomes inventados. `pessoa.cpf_hash` fica nulo porque nenhum carregador a preenche
-- (medido na Tarefa 8b: a coluna `cpf` do CSV da Camara vem vazia e o Senado nao publica CPF).
-- ---------------------------------------------------------------------------------------------
insert into pessoa (id, nome_civil, nome_urna, nascimento, uf_nascimento, municipio_nasc, sexo, coleta_id, fundida_em) values
 -- 1: a deputada federal do teste 1 e do teste 3. Absorveu a linha 2 (o cadastro do Senado).
 (1, 'ANDRADINA FERREIRA DE SOUSA LIMA', 'ANDRADINA LIMA', '1971-04-12', 'MS', 'CAMPO GRANDE', 'F', 1, null),
 -- 2: a MESMA pessoa no cadastro do Senado, absorvida pela 1. A linha FICA (a fusao nao apaga).
 (2, 'ANDRADINA F. DE SOUSA LIMA', null, '1971-04-12', 'MS', 'CAMPO GRANDE', 'F', 9, 1),
 -- 3: a vereadora do teste 2. A Camara nao publica presenca de vereador, e nenhuma outra fonte
 --    deste portal publica: o cargo nao tem fonte de presenca, que e diferente de ter zero.
 (3, 'CARMEN DOLORES PINHEIRO MACHADO', 'CARMEN MACHADO', '1980-09-30', 'PR', 'LONDRINA', 'F', 11, null),
 -- 4: suplente que NAO assumiu. Caso medido: 94 dos 648 deputados da legislatura 57 nao aparecem em
 --    nenhuma sessao de 2025. Tem mandato e zero presenca, e a tela nao pode dizer "faltou a todas".
 (4, 'DIOGENES BARROS SAMPAIO', 'DIOGENES SAMPAIO', '1965-01-08', 'BA', 'FEIRA DE SANTANA', 'M', 1, null),
 -- 5 e 6: o MESMO ser humano em dois cadastros, com o mesmo cpf_hash provado por decisao ativa nos
 --    dois lados, e que NUNCA se unifica: o identificador `tse` da 6 e humano, e soltar o ponteiro
 --    dele desfaria decisao humana. Avisar o revisor disso e requisito desta tarefa (fusao.py,
 --    assimetria 1). Nao ha caso assim no portal_med11 (as 5.205 decisoes sao todas algoritmicas).
 (5, 'ELISA MARTINS QUEIROGA', 'ELISA QUEIROGA', '1978-06-22', 'PE', 'CARUARU', 'F', 1, null),
 (6, 'ELISA M. QUEIROGA', null, '1978-06-22', 'PE', 'CARUARU', 'F', 9, null),
 -- 7: o caso que PROIBE o percentual. Duas presencas em duas sessoes SEGUIDAS: estrutura perfeita,
 --    taxa aparente de 100%, e nao diz nada sobre a pessoa. Medido em 2025: 15 de 554 pessoas com
 --    menos de 10 presencas, e o pior caso 2 presencas em 98 sessoes.
 (7, 'FLORISBELA TEIXEIRA DO AMARAL', 'FLORISBELA AMARAL', null, null, null, 'F', 1, null);

-- 101 a 155: CINQUENTA E CINCO pessoas sinteticas com o mesmo sobrenome, e elas existem por um
-- motivo so: a busca corta em 50 e tem de DIZER que cortou. Sem passar do corte, o teste do corte
-- so poderia existir com um limite de mentira, medido em condicao que a producao nunca vive.
-- Medido no banco de medicao: `SILVA` casa 509 pessoas nao fundidas e a tela mostrava 50, em
-- ordem alfabetica, sem uma palavra sobre o corte, logo abaixo de "7945 pessoas no portal".
insert into pessoa (id, nome_civil, nome_urna, sexo, coleta_id)
select 100 + n,
       'PESSOA SINTETICA ' || lpad(n::text, 2, '0') || ' DA SILVA',
       'SINTETICA ' || lpad(n::text, 2, '0'),
       case when n % 2 = 0 then 'F' else 'M' end,
       1
from generate_series(1, 55) as n;

select setval('pessoa_id_seq', 155, true);

-- Grafia alternativa que a busca encontra. A da pessoa 2 (absorvida) existe de proposito: busca que
-- nao filtra `fundida_em` devolve a mesma pessoa duas vezes.
insert into pessoa_alias (pessoa_id, alias, coleta_id) values
 (1, 'ANDRADINA SOUSA LIMA', 1),
 (2, 'ANDRADINA LIMA (SENADO)', 9);

insert into filiacao (pessoa_id, partido, inicio, fim, coleta_id) values
 (1, 'PP', '2017-08-01', null, 1);

-- ---------------------------------------------------------------------------------------------
-- MANDATOS.
-- ---------------------------------------------------------------------------------------------
insert into mandato (id, pessoa_id, cargo, uf, municipio, partido, legislatura, inicio, fim, condicao, coleta_id, codigo_mandato) values
 (1, 1, 'deputado_federal', 'MS', null, 'PP', 56, '2019-02-01', '2023-01-31', 'titular', 1, null),
 (2, 1, 'deputado_federal', 'MS', null, 'PP', 57, '2023-02-01', '2027-01-31', 'titular', 1, null),
 -- veio da linha 2 (Senado) na fusao: e o fato do outro sistema que passa a aparecer nesta pagina
 (3, 1, 'senador',          'MS', null, null, 57, '2023-02-01', '2031-01-31', 'titular', 9, '812'),
 (4, 3, 'vereador',         'PR', 'LONDRINA', 'PSB', null, '2025-01-01', '2028-12-31', 'titular', 11, null),
 (5, 4, 'deputado_federal', 'BA', null, 'PL', 57, '2023-02-01', '2027-01-31', 'suplente', 1, null),
 (6, 5, 'deputado_federal', 'PE', null, 'PSD', 57, '2023-02-01', '2027-01-31', 'titular', 1, null),
 (7, 6, 'senador',          'PE', null, null, 57, '2023-02-01', '2031-01-31', 'titular', 9, '813'),
 (8, 7, 'deputado_federal', 'GO', null, 'MDB', 57, '2026-02-01', '2027-01-31', 'suplente', 1, null);

select setval('mandato_id_seq', 8, true);

insert into mandato_exercicio (id, mandato_id, codigo_exercicio, inicio, fim, causa_afastamento, coleta_id) values
 (1, 3, '2601', '2023-02-01', null, null, 9);
select setval('mandato_exercicio_id_seq', 1, true);

-- ---------------------------------------------------------------------------------------------
-- CANDIDATURAS. `cpf_hash` e constante escrita a mao, nao o hash de CPF nenhum.
-- ---------------------------------------------------------------------------------------------
insert into candidatura (id, pessoa_id, ano, turno, cargo, uf, municipio, partido, coligacao, sq_candidato, situacao_cand, situacao_turno, coleta_id, cpf_hash, sg_ue, nascimento, nome_civil) values
 -- da pessoa 1, com situacao publicada pela fonte (2022 publica APTO/INAPTO)
 (1, 1, 2022, 1, 'DEPUTADO FEDERAL', 'MS', null, 'PP', 'FEDERACAO EXEMPLO', '120000900001', 'APTO', 'ELEITO POR QP', 10, '\x5101010101010101010101010101010101010101010101010101010101010101'::bytea, 'MS', '1971-04-12', 'ANDRADINA FERREIRA DE SOUSA LIMA'),
 -- da pessoa 1 (veio da linha absorvida na fusao), 2026 sem situacao: o campo e `#NE` na fonte
 (2, 1, 2026, 1, 'SENADOR', 'MS', null, 'PP', null, '120000900002', null, 'ELEITO', 12, '\x5101010101010101010101010101010101010101010101010101010101010101'::bytea, 'MS', '1971-04-12', 'ANDRADINA FERREIRA DE SOUSA LIMA'),
 -- da vereadora: 2024 municipal, CPF suprimido em 100% das linhas pela fonte
 (3, 3, 2024, 1, 'VEREADOR', 'PR', 'LONDRINA', 'PSB', null, '160000900003', 'APTO', 'ELEITO POR QP', 11, null, 'LONDRINA', '1980-09-30', 'CARMEN DOLORES PINHEIRO MACHADO'),
 -- ATRIBUICAO RETIRADA: um humano disse que esta candidatura NAO e da pessoa 1. `pessoa_id` fica
 -- nulo (migracao 011), e a unica memoria de que ela ja apareceu na pagina e a decisao `recusada`.
 (4, null, 2018, 1, 'DEPUTADO ESTADUAL', 'MS', null, 'PP', null, '120000900004', 'APTO', 'NAO ELEITO', 10, null, 'MS', null, 'ANDRADINA F S LIMA'),
 -- EM REVISAO: a confirmacao de data deixou de valer numa recarga, a decisao virou `perdida` e o
 -- par voltou para a fila. Tambem some de `candidatura.pessoa_id`, e tambem nao pode sumir da tela.
 (5, null, 2014, 1, 'DEPUTADO ESTADUAL', 'MS', null, 'PMDB', null, '120000900005', 'DEFERIDO', 'SUPLENTE', 10, null, 'MS', '1971-04-12', 'ANDRADINA FERREIRA DE SOUSA LIMA'),
 -- o par que nao se unifica: as duas candidaturas tem o MESMO cpf_hash e decisao ativa cada uma
 (6, 5, 2022, 1, 'DEPUTADO FEDERAL', 'PE', null, 'PSD', null, '200000900006', 'APTO', 'ELEITO POR QP', 10, '\x5202020202020202020202020202020202020202020202020202020202020202'::bytea, 'PE', '1978-06-22', 'ELISA MARTINS QUEIROGA'),
 (7, 6, 2026, 1, 'SENADOR',          'PE', null, 'PSD', null, '200000900007', null,   'ELEITO',       12, '\x5202020202020202020202020202020202020202020202020202020202020202'::bytea, 'PE', '1978-06-22', 'ELISA M. QUEIROGA'),
 -- candidatura SEM data de nascimento: 488 assim no portal_med11. Sem data a identidade nao a
 -- indexa, entao ela nunca casa automaticamente, e a pagina diz isso onde importa.
 (8, 7, 2022, 1, 'DEPUTADO FEDERAL', 'GO', null, 'MDB', null, '090000900008', 'APTO', 'SUPLENTE', 10, null, 'GO', null, 'FLORISBELA TEIXEIRA DO AMARAL'),

 -- 9: candidatura ligada por decisao ATIVA a pessoa 2, que JA FOI FUNDIDA na 1, e com o mesmo
 --    cpf_hash da 1. E o estado que o achado 8 descreve: `identidade` monta o mapa de pessoa a
 --    partir de pessoa_identificador sem filtrar `fundida_em`, e as 25 absorvidas do banco de
 --    medicao RETEM um identificador `tse`, entao uma decisao apontando para absorvida e
 --    permitida pelo schema e produzivel pelo codigo que ja existe. Sem o filtro na consulta, a
 --    pagina da pessoa 1 diria que ha "outro registro com o mesmo CPF que nao esta unificado a
 --    este", que e o contrario do que aconteceu com ele.
 (9, null, 2010, 1, 'DEPUTADO ESTADUAL', 'MS', null, 'PMDB', null, '120000900009', 'DEFERIDO', 'NAO ELEITO', 10, '\x5101010101010101010101010101010101010101010101010101010101010101'::bytea, 'MS', '1971-04-12', 'ANDRADINA F DE SOUSA LIMA');

select setval('candidatura_id_seq', 9, true);

-- ---------------------------------------------------------------------------------------------
-- IDENTIDADE: identificadores e decisoes.
-- ---------------------------------------------------------------------------------------------
insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, revisor, revisado_em, coleta_id, candidatura_id) values
 (1, 'camara', '220001', 1.000, 'fonte_direta', null, null, 1, null),
 (1, 'tse',    '2022:1:MS:120000900001', 0.950, 'nome_nascimento', null, null, 10, 1),
 -- a linha absorvida manteve os identificadores dela: a fusao nao apaga, reaponta o que pode
 (2, 'senado', '5901', 1.000, 'fonte_direta', null, null, 9, null),
 (3, 'tse',    '2024:1:LONDRINA:160000900003', 0.900, 'nome_nascimento', null, null, 11, 3),
 (4, 'camara', '220004', 1.000, 'fonte_direta', null, null, 1, null),
 (5, 'camara', '220005', 1.000, 'fonte_direta', null, null, 1, null),
 (5, 'tse',    '2022:1:PE:200000900006', 0.950, 'nome_nascimento', null, null, 10, 6),
 (6, 'senado', '5902', 1.000, 'fonte_direta', null, null, 9, null),
 -- O identificador que BLOQUEIA a fusao das pessoas 5 e 6 para sempre: ele e humano, e soltar o
 -- ponteiro dele desfaria decisao humana.
 (6, 'tse',    '2026:1:PE:200000900007', 1.000, 'humano', 'revisor.teste', '2026-10-02 14:00:00+00', 12, 7),
 (7, 'camara', '220007', 1.000, 'fonte_direta', null, null, 1, null);

insert into identidade_decisao (id, sistema, id_externo, candidatura_id, pessoa_id, metodo, estado, confianca, score, revisor, revisado_em, coleta_id, coleta_registro_id, criado_em, estado_em) values
 (1, 'camara', '220001', 1, 1, 'nome_nascimento', 'ativa',   0.950, 0.9800, null, null, 10, 1, '2026-10-01 10:00:00+00', '2026-10-01 10:00:00+00'),
 (2, 'senado', '5901',   2, 1, 'nome_nascimento', 'ativa',   0.950, 0.9700, null, null, 12, 9, '2026-11-04 23:00:00+00', '2026-11-04 23:00:00+00'),
 (3, 'tse',    '220003', 3, 3, 'nome_nascimento', 'ativa',   0.900, 0.9100, null, null, 11, 1, '2026-10-01 10:05:00+00', '2026-10-01 10:05:00+00'),
 -- RECUSADA: humano disse que o par esta errado. confianca 0 e exatamente o que ele afirmou.
 (4, 'camara', '220001', 4, 1, 'humano',          'recusada', 0.000, null, 'revisor.teste', '2026-10-20 16:30:00+00', 10, 1, '2026-09-02 09:00:00+00', '2026-10-20 16:30:00+00'),
 -- PERDIDA: a confirmacao de data deixou de valer numa recarga; o par voltou para a fila.
 (5, 'camara', '220001', 5, 1, 'nome_nascimento', 'perdida',  0.950, 0.9600, null, null, 10, 1, '2026-08-11 08:00:00+00', '2026-10-28 03:15:00+00'),
 (6, 'camara', '220005', 6, 5, 'nome_nascimento', 'ativa',    0.950, 0.9500, null, null, 10, 1, '2026-10-01 10:10:00+00', '2026-10-01 10:10:00+00'),
 (7, 'senado', '5902',   7, 6, 'humano',          'ativa',    1.000, null, 'revisor.teste', '2026-10-02 14:00:00+00', 12, 9, '2026-10-02 14:00:00+00', '2026-10-02 14:00:00+00'),
 (8, 'camara', '220007', 8, 7, 'nome_nascimento', 'ativa',    0.950, 0.9400, null, null, 10, 1, '2026-10-01 10:15:00+00', '2026-10-01 10:15:00+00'),

 -- a decisao do caso acima: ativa, apontando para a linha JA ABSORVIDA
 (9, 'senado', '5901',   9, 2, 'nome_nascimento', 'ativa',    0.950, 0.9300, null, null, 10, 9, '2026-11-05 01:00:00+00', '2026-11-05 01:00:00+00');

select setval('identidade_decisao_id_seq', 9, true);

insert into fila_identidade (id, sistema, id_externo, candidatura_id, score, motivo, estado, coleta_id) values
 (1, 'camara', '220001', 5, 0.9600, 'data de nascimento deixou de confirmar na recarga de 2026-10-28', 'pendente', 10);
select setval('fila_identidade_id_seq', 1, true);

-- A fusao que ja aconteceu: a linha 2 foi absorvida pela 1. `movidos` e o registro por tabela.
insert into pessoa_fusao (id, mantida, absorvida, evidencia, movidos, coleta_id, criado_em) values
 (1, 1, 2, 'cpf_hash',
  '{"mandato": 1, "candidatura": 1, "identidade_decisao": 1, "voto": 0, "presenca": 0,
    "proposicao_autoria": 0, "filiacao": 0, "pessoa_alias": 0, "pessoa_identificador": 0,
    "identificadores_da_absorvida": [["senado", "5901"]]}'::jsonb,
  12, '2026-11-04 23:05:00+00');
select setval('pessoa_fusao_id_seq', 1, true);

-- ---------------------------------------------------------------------------------------------
-- VOTACOES, VOTOS E ORIENTACOES.
-- As sete votacoes cobrem os cinco motivos que `vw_voto_motivo` (migracao 030) produz com o dado
-- que existe, e a razao de serem cinco esta medida: sem orientacao aplicada ha CINCO mundos, e
-- confundi-los publica afirmacao falsa sobre o partido de uma pessoa nomeada. A rodada anterior
-- publicou "o partido nao orientou" em 2.906 votos de 613 pessoas nomeadas por confundir dois.
--   1 e 2: orientacao do proprio partido, alinhado e contra (motivo `aplicada`);
--   4: orientacao herdada da federacao, com voto de abstencao, que a vw_infidelidade mantem fora
--      de "contra" e a tela tambem nao rotula (motivo `aplicada`);
--   3: a votacao NAO TEM orientacao nenhuma no portal (motivo `votacao_sem_orientacao`; medido:
--      196.754 dos 295.468 votos do banco de medicao, porque so 302 das 885 votacoes nominais tem
--      orientacao coletada, e so de 2018 e 2026);
--   5: a votacao TEM orientacao, de outras bancadas, e nenhuma alcanca esta pessoa (motivo
--      `bancada_nao_orientou`; 29.007 votos medidos);
--   6: a bancada DELA orientou `Liberado` (motivo `liberado`; 2.751 votos medidos). Era o pior
--      caso: a tela dizia que o partido nao orientou, e ele orientou LIBERAR o voto;
--   7: a pessoa presidiu e nao votou, `Artigo 17` (motivo `presidiu`; 716 votos medidos), e a
--      bancada dela orientou de verdade naquela votacao, que e o cruzamento que o caso exige;
--   8: a bancada que orientou `Liberado` e um BLOCO, e nao o partido dela (medido: 1.340 dos 2.751
--      votos de `liberado` sao de bloco e 59 de federacao, ou seja 1.399 de 270 pessoas nomeadas).
--      A tela tem de dizer "do bloco", e nao apresentar `Bl UniPpPsd...` como a bancada dela;
--   9: SINTETICA E DECLARADA COMO TAL. A pessoa presidiu (`Artigo 17`) E a bancada dela orientou
--      `Liberado` na mesma votacao, que e o cruzamento em que os dois motivos valem. A ordem do
--      `case` da view manda `presidiu` ganhar, e essa decisao e deliberada: sem este caso, trocar
--      a ordem nao quebrava teste nenhum (o mutante sobrevivia com 46 passed). No dado real sao 2
--      votos; aqui e 1, feito a mao.
-- Os outros dois motivos da view (`casa_sem_orientacao` e `voto_sem_partido`) NAO estao aqui nem
-- no banco de medicao: nao ha voto do Senado nem voto sem partido em lugar nenhum hoje.
-- ---------------------------------------------------------------------------------------------
insert into votacao (id, casa, id_externo, data, data_hora, orgao, descricao, aprovacao, nominal, coleta_id) values
 (1, 'camara', '2600001-45', '2026-03-10', '2026-03-10 19:40:00', 'PLEN', 'PL 1234/2025: aprovacao do texto base', true,  true, 2),
 (2, 'camara', '2600002-12', '2026-04-15', '2026-04-15 20:05:00', 'PLEN', 'PL 4321/2026: destaque do partido X',    false, true, 2),
 (3, 'camara', '2600003-07', '2026-05-20', '2026-05-20 18:12:00', 'PLEN', 'MPV 1100/2026: requerimento de urgencia', true,  true, 2),
 (4, 'camara', '2600004-33', '2026-06-02', '2026-06-02 21:30:00', 'PLEN', 'PEC 10/2026: segundo turno',              true,  true, 2),
 (5, 'camara', '2600005-19', '2026-06-10', '2026-06-10 17:05:00', 'PLEN', 'PLP 7/2026: votacao do substitutivo',     true,  true, 2),
 (6, 'camara', '2600006-21', '2026-06-17', '2026-06-17 16:40:00', 'PLEN', 'PL 99/2026: votacao em turno unico',      true,  true, 2),
 (7, 'camara', '2600007-08', '2026-06-24', '2026-06-24 15:20:00', 'PLEN', 'PEC 3/2026: primeiro turno',              true,  true, 2),
 (8, 'camara', '2600008-44', '2026-07-01', '2026-07-01 18:10:00', 'PLEN', 'PDL 12/2026: votacao unica',              true,  true, 2),
 (9, 'camara', '2600009-57', '2026-07-08', '2026-07-08 19:25:00', 'PLEN', 'MPV 1200/2026: texto base',               true,  true, 2);

select setval('votacao_id_seq', 9, true);

insert into orientacao (id, votacao_id, bancada, orientacao, coleta_id) values
 (1, 1, 'PP',                  'Sim', 4),
 (2, 2, 'PP',                  'Sim', 4),
 -- a votacao 3 nao tem NENHUMA linha aqui: o portal nao sabe o que bancada nenhuma orientou nela
 (3, 4, 'Fdr PP-REPUBLICANOS', 'Não', 4),
 (4, 1, 'Governo',             'Não', 4),
 -- a votacao 5 tem orientacao, e nenhuma delas alcanca o PP desta pessoa
 (5, 5, 'Governo',             'Sim', 4),
 (6, 5, 'PT',                  'Sim', 4),
 -- a votacao 6: a bancada DELA orientou, e orientou LIBERAR. A migracao 021 tira `Liberado` da
 -- comparacao, e a tela da rodada anterior lia essa ausencia como "o partido nao orientou".
 (7, 6, 'PP',                  'Liberado', 4),
 -- a votacao 7: a bancada dela orientou de verdade, e ela presidiu a sessao (Artigo 17)
 (8, 7, 'PP',                  'Sim', 4),
 -- a votacao 8: quem orienta e o BLOCO que cobre o PP dela, e o nome vem truncado pela fonte
 (9, 8, 'Bl UniPpPsd...',      'Liberado', 4),
 -- a votacao 9: a bancada DELA orientou Liberado E ela presidiu. Os dois motivos valem, e a ordem
 -- do `case` manda `presidiu` ganhar, porque quem presidiu nao votou.
 (10, 9, 'PP',                 'Liberado', 4);

select setval('orientacao_id_seq', 10, true);

insert into voto (id, votacao_id, pessoa_id, voto, partido, uf, data_hora, coleta_id) values
 (1, 1, 1, 'Sim',       'PP',  'MS', '2026-03-10 19:41:10', 3),
 (2, 2, 1, 'Não',       'PP',  'MS', '2026-04-15 20:06:30', 3),
 (3, 3, 1, 'Sim',       'PP',  'MS', '2026-05-20 18:13:00', 3),
 (4, 4, 1, 'Abstenção', 'PP',  'MS', '2026-06-02 21:31:45', 3),
 (5, 1, 5, 'Não',       'PSD', 'PE', '2026-03-10 19:41:20', 3),
 (6, 5, 1, 'Não',       'PP',  'MS', '2026-06-10 17:06:20', 3),
 (7, 6, 1, 'Sim',       'PP',  'MS', '2026-06-17 16:41:05', 3),
 -- `Artigo 17`: a fonte usa este texto no lugar do voto de quem preside a sessao
 (8, 7, 1, 'Artigo 17', 'PP',  'MS', '2026-06-24 15:21:30', 3),
 (9, 8, 1, 'Sim',       'PP',  'MS', '2026-07-01 18:11:40', 3),
 (10, 9, 1, 'Artigo 17','PP',  'MS', '2026-07-08 19:26:15', 3);

select setval('voto_id_seq', 10, true);

-- O BLOCO, e a composicao DATADA que a 021 exige: a orientacao de bloco so vale para o partido que
-- a abreviacao do nome nomeia. Sem estas tres tabelas a votacao 8 cairia em `bancada_nao_orientou`,
-- e nao em `liberado` de bloco, que e o caso que ela existe para cobrir.
--
-- `bloco_partido` usa COLETA PROPRIA (a 15, de `camara_api`), e isso tambem e deliberado: ela e uma
-- das seis tabelas que a uniao da `vw_freshness_nucleo` nao listava ate a migracao 032, e no banco
-- de medicao as coletas de `bloco_589` e `bloco_590` sao referenciadas SO por ela. Sem uma coleta
-- exclusiva aqui, o gate nao media o que o dado real mede, e o teste do frescor passava verde
-- enquanto falharia no dado real.
insert into bloco_partido (bloco_id, legislatura, bloco_nome, sigla, origem, coleta_id) values
 ('589', 57, 'Bl UniPpPsd...', 'UNIAO', 'partidos', 15),
 ('589', 57, 'Bl UniPpPsd...', 'PP',    'partidos', 15),
 ('589', 57, 'Bl UniPpPsd...', 'PSD',   'partidos', 15);

insert into bancada_bloco (bancada, bloco_id, motivo, coleta_id) values
 ('Bl UniPpPsd...', '589', null, 4);

insert into bancada_bloco_membro (bancada, sigla, bloco_id, coleta_id) values
 ('Bl UniPpPsd...', 'PP', '589', 4);

-- ---------------------------------------------------------------------------------------------
-- EVENTOS E PRESENCA.
-- Cinco Sessoes Deliberativas no Plenario de 2026, todas com lista, mais uma cancelada e uma
-- reuniao de comissao: as duas ultimas ficam FORA do denominador da view, e por motivos
-- diferentes (evento cancelado nao aconteceu; comissao tem membros que a fonte nao publica).
-- ---------------------------------------------------------------------------------------------
insert into evento (id, casa, id_externo, data, data_hora, tipo, situacao, descricao, deliberativo, coleta_id, local_nome, local_externo) values
 (1, 'camara', '770001', '2026-02-10', '2026-02-10 14:00:00', 'Sessão Deliberativa', 'Encerrada',         'Sessao Deliberativa Ordinaria', true,  5, 'Plenário da Câmara dos Deputados', null),
 (2, 'camara', '770002', '2026-03-10', '2026-03-10 14:00:00', 'Sessão Deliberativa', 'Encerrada',         'Sessao Deliberativa Ordinaria', true,  5, 'Plenário da Câmara dos Deputados', null),
 (3, 'camara', '770003', '2026-04-15', '2026-04-15 14:00:00', 'Sessão Deliberativa', 'Encerrada',         'Sessao Deliberativa Ordinaria', true,  5, 'Plenário da Câmara dos Deputados', null),
 (4, 'camara', '770004', '2026-05-20', '2026-05-20 14:00:00', 'Sessão Deliberativa', 'Encerrada (Final)', 'Sessao Deliberativa Extraordinaria', true, 5, 'Plenário da Câmara dos Deputados', null),
 (5, 'camara', '770005', '2026-06-02', '2026-06-02 14:00:00', 'Sessão Deliberativa', 'Encerrada',         'Sessao Deliberativa Ordinaria', true,  5, 'Plenário da Câmara dos Deputados', null),
 (6, 'camara', '770006', '2026-06-09', '2026-06-09 14:00:00', 'Sessão Deliberativa', 'Cancelada',         'Sessao cancelada',              true,  5, 'Plenário da Câmara dos Deputados', null),
 (7, 'camara', '770007', '2026-03-18', '2026-03-18 09:30:00', 'Reunião Técnica',     'Encerrada',         'Comissao de Agricultura',       false, 5, 'Anexo II', null);

select setval('evento_id_seq', 7, true);

insert into presenca (id, evento_id, pessoa_id, coleta_id) values
 (1, 1, 1, 6), (2, 2, 1, 6), (3, 3, 1, 6), (4, 4, 1, 6),   -- 4 presencas em 5 sessoes, com um vao
 (5, 7, 1, 6),                                              -- comissao: numerador sim, denominador nao
 -- a pessoa 7 tem DUAS presencas em DUAS sessoes seguidas: 100% aparente que nao diz nada
 (6, 4, 7, 6), (7, 5, 7, 6),
 (8, 2, 5, 6);

select setval('presenca_id_seq', 8, true);

-- ---------------------------------------------------------------------------------------------
-- PROPOSICOES E AUTORIA.
-- Uma autoria com `rotulo_verificado` verdadeiro (o cargo aparece) e uma com falso (so o nome). O
-- rotulo escolhido por posicao estava errado em 27% dos casos medidos (39 de 143 grupos).
-- ---------------------------------------------------------------------------------------------
insert into proposicao (id, casa, id_externo, sigla_tipo, numero, ano, ementa, data_apresentacao, coleta_id) values
 (1, 'camara', '2490001', 'PL',  1234, 2026, 'Altera a Lei de Diretrizes e Bases para incluir educacao financeira no ensino medio.', '2026-02-18', 7),
 (2, 'camara', '2490002', 'REQ',   55, 2026, 'Requer audiencia publica sobre o custo do credito rural.',                             '2026-04-02', 7);

select setval('proposicao_id_seq', 2, true);

insert into proposicao_autoria (id, proposicao_id, ordem, pessoa_id, codigo_tipo_autor, tipo_autor, nome_autor, partido, uf, proponente, coleta_id, rotulo_verificado) values
 -- verificada: o tipo Deputado(a) casa com mandato da pessoa na data de apresentacao
 (1, 1, 1, 1, '10000', 'Deputado(a)', 'ANDRADINA LIMA', 'PP', 'MS', true, 8, true),
 -- NAO verificada: a fonte lista a mesma pessoa como Senador(a) numa data em que o mandato
 -- carregado nao confirma o cargo. O nome aparece; o cargo, nao.
 (2, 2, 1, 1, '20000', 'Senador(a)',  'ANDRADINA LIMA', null, 'MS', true, 8, false),
 -- autor que NAO e pessoa: entra com pessoa_id nulo (Ruling 51), e nao aparece em perfil nenhum
 (3, 2, 2, null, '30000', 'Poder Executivo', 'Poder Executivo', null, null, false, 8, null);

select setval('proposicao_autoria_id_seq', 3, true);

insert into proposicao_tema (id, proposicao_id, codigo_tema, tema, relevancia, coleta_id) values
 (1, 1, 46, 'Educação', 1, 7);
select setval('proposicao_tema_id_seq', 1, true);
