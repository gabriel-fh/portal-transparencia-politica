-- Tarefa 9: votacoes, votos nominais, orientacao de bancada e a janela de exercicio do senador.
--
-- Numeracao: `ls sql/` tinha 001 a 012, 014, 015 e 016 (a 013 e um buraco que NAO se preenche: banco
-- novo e banco existente aplicariam uma migracao nova em ordens diferentes, ver Ruling 90 na 015). O
-- plano mandava criar `006_legislativo.sql`, prefixo ocupado desde a Tarefa 6. Proximo livre acima do
-- maior em disco: 017.

-- Uma votacao das duas casas. `(casa, id_externo)` e a chave da fonte: na Camara `idVotacao`
-- ('2524984-33'), no Senado `codigoSessaoVotacao` (medido: 128 distintos em 128 votacoes de 2025).
create table votacao (
    id         bigserial primary key,
    casa       text not null check (casa in ('camara', 'senado')),
    id_externo text not null,
    data       date not null,              -- dia da votacao; e o que o mandato confere
    data_hora  timestamp,                  -- registro da fonte, HORA LOCAL de Brasilia, sem fuso; nulo se a fonte nao traz
    orgao      text,                       -- Camara: siglaOrgao (PLEN, CCJC...); Senado: sigla do colegiado
    descricao  text,
    aprovacao  boolean,                    -- nulo quando a fonte nao diz (Camara: 107 de 13827 vazios em 2025)
    -- Votacao com VOTO INDIVIDUAL publicado. Camara: a fonte nao traz o campo; e nominal quando o arquivo
    -- de votos tem ao menos um voto com conteudo (carregar_votos liga). Senado: declarado pela fonte
    -- (votacaoSecreta = 'N'). O que a coluna promete e "ha voto individual aqui", e e o banco quem
    -- garante, pela chave estrangeira composta de `voto` abaixo.
    nominal    boolean not null default false,
    coleta_id  bigint not null references coleta(id),
    unique (casa, id_externo),
    unique (id, nominal)
);
create index votacao_data_ix on votacao (data);

-- Voto individual de um parlamentar numa votacao NOMINAL.
--
-- `votacao_nominal` e coluna GERADA constante (mesmo idioma da 016): e o lado referenciador da chave
-- estrangeira composta, que so casa com `votacao(id, nominal)` quando `nominal` e verdadeiro. Medido
-- na migracao: sem ela, nada no banco impedia voto em votacao nao nominal, e o teste do plano
-- (`votacao_nao_nominal_nao_gera_voto`) dependeria so de o carregador se comportar. Com ela, tentar
-- gravar voto de votacao nao nominal, ou rebaixar `nominal` de votacao que ja tem voto, e recusado.
create table voto (
    id              bigserial primary key,
    votacao_id      bigint not null,
    votacao_nominal boolean not null generated always as (true) stored,
    pessoa_id       bigint not null references pessoa(id),
    voto            text not null,         -- vocabulario da fonte: Sim, Não, Abstenção, Obstrução, Artigo 17 (Camara); Presidente (art. 51 RISF) (Senado)
    partido         text,                  -- partido NO MOMENTO do voto (a fonte traz por voto); mandato.partido fica nulo
    uf              char(2),
    data_hora       timestamp,             -- instante do voto, hora local de Brasilia; pode cair em dia posterior ao de `votacao.data`
    coleta_id       bigint not null references coleta(id),
    unique (votacao_id, pessoa_id),
    foreign key (votacao_id, votacao_nominal) references votacao (id, nominal)
);
create index voto_pessoa_ix on voto (pessoa_id);

comment on column voto.votacao_nominal is
    'Constante true, existe so para ser o lado referenciador de voto_votacao_id_votacao_nominal_fkey: o '
    'Postgres nao aceita literal em chave estrangeira. Nao e escrita por ninguem';

-- Orientacao de bancada (Camara). `bancada` e o texto da fonte: sigla de partido ('PL'), federacao
-- ('Fdr PT-PCdoB-PV'), bloco ('Bl ...', truncado em 16 caracteres pela propria fonte), ou lideranca
-- ('Governo', 'Maioria', 'Minoria', 'Oposição'). Orientacao vazia na fonte (a bancada nao orientou) nao e
-- gravada: nao e uma orientacao.
create table orientacao (
    id         bigserial primary key,
    votacao_id bigint not null references votacao(id),
    bancada    text not null,
    orientacao text not null check (orientacao in ('Sim', 'Não', 'Obstrução', 'Liberado')),
    coleta_id  bigint not null references coleta(id),
    unique (votacao_id, bancada)
);

-- Janela de EXERCICIO do senador, dentro do termo de 8 anos que `mandato` guarda. Titular e suplente da
-- mesma cadeira ficam ativos na mesma janela do termo, o que enfraquece qualquer teste que confira o
-- voto so contra `mandato`; o Exercicio da fonte diz quando cada um de fato ocupou a cadeira (medido
-- em 6358: tres janelas dentro de 2023 a 2031, a ultima aberta).
create table mandato_exercicio (
    id                bigserial primary key,
    mandato_id        bigint not null references mandato(id),
    codigo_exercicio  text not null,
    inicio            date not null,
    fim               date,
    causa_afastamento text,                -- SiglaCausaAfastamento da fonte (LCS, RET...), nula na janela aberta
    coleta_id         bigint not null references coleta(id),
    unique (mandato_id, codigo_exercicio)
);

-- Infidelidade: por pessoa, quantos votos tiveram orientacao do proprio partido e em quantos o voto foi
-- contra ela. Casa a orientacao da bancada com o partido DO VOTO: a sigla do partido ou a federacao que
-- o contem ('Fdr PT-PCdoB-PV' orienta PT, PCdoB e PV). Blocos ('Bl ...') ficam de fora: a fonte os
-- trunca em 16 caracteres, e adivinhar os membros seria inventar orientacao. Liderancas ('Governo',
-- 'Maioria', 'Minoria', 'Oposição') tambem: nao sao o partido do deputado.
-- Fora da base, de proposito: `Liberado` (o partido nao orientou) e `Artigo 17` (presidindo a sessao,
-- nao votou). `Obstrução` conta como voto, e e contra uma orientacao de Sim ou Não.
-- `distinct on` porque um voto poderia casar com sigla propria e com federacao ao mesmo tempo (medido:
-- 0 casos em 2025); a sigla propria, mais especifica, vence.
create view vw_infidelidade as
with par as (
    select distinct on (v.id) v.pessoa_id, v.voto, o.orientacao
    from voto v
    join votacao vo on vo.id = v.votacao_id and vo.casa = 'camara'
    join orientacao o on o.votacao_id = v.votacao_id
     and (upper(o.bancada) = upper(v.partido)
          or (o.bancada like 'Fdr %'
              and upper(v.partido) = any (string_to_array(upper(substr(o.bancada, 5)), '-'))))
    where o.orientacao <> 'Liberado' and v.voto <> 'Artigo 17' and v.partido is not null
    order by v.id, (upper(o.bancada) = upper(v.partido)) desc
)
select pessoa_id,
       count(*)                                      as votos_com_orientacao_definida,
       count(*) filter (where voto <> orientacao)    as votos_contra_orientacao
from par
group by pessoa_id;
