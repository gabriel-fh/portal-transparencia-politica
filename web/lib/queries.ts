import { consultar, consultarUm } from "./db";

// Todas as consultas do portal. Tres regras valem para o arquivo inteiro:
//
// 1. TODA consulta por `pessoa_id` filtra `fundida_em`. Pessoa absorvida continua no banco, de
//    proposito (a fusao e nao destrutiva), e leitura por `pessoa_id` que esqueca o filtro mostra a
//    mesma pessoa duas vezes, ou mostra fato numa pagina e nao na outra. Ha 25 pessoas fundidas no
//    banco de medicao. As tabelas que ESTE arquivo le por pessoa sao `pessoa`, `pessoa_alias`,
//    `pessoa_identificador`, `mandato`, `candidatura`, `voto`, `presenca`, `proposicao_autoria` e
//    `identidade_decisao`; `filiacao` NAO esta aqui, porque o portal ainda nao mostra historico de
//    filiacao partidaria em lugar nenhum, e listar a tabela criaria a crenca de que mostra.
// 2. TODO fato traz a `coleta.url` que o prova. Fato sem link para a fonte nao vai para a tela.
// 3. Data vira texto no BANCO, com `at time zone 'UTC'`, e nao em JavaScript: `timestamptz` que
//    passe por `new Date()` carrega o fuso de quem renderiza, e a camada de coleta ja pagou esse
//    erro uma vez (particao local contra instante UTC, 24 horas de diferenca, suite verde).

export type Pessoa = {
  id: number;
  nome_civil: string;
  nome_urna: string | null;
  nascimento: string | null;
  uf_nascimento: string | null;
  municipio_nasc: string | null;
  sexo: string | null;
  fundida_em: number | null;
  nome_da_mantida: string | null;
  fonte_url: string;
  fonte_em: string;
  nascimento_fonte_url: string;
  nascimento_fonte_em: string;
};

export type Resultado = {
  id: number;
  nome_civil: string;
  nome_urna: string | null;
  // `sexo` vem da fonte e existe para o rotulo do cargo concordar com o do perfil: a busca dizia
  // "Deputado federal" na linha de quem o perfil chama de "Deputada federal" (achado 15).
  sexo: string | null;
  cargos: string | null;
  ufs: string | null;
};

export type Fato = {
  tipo: "voto" | "presenca" | "autoria" | "mandato" | "candidatura";
  data: string | null;         // DD/MM/AAAA, nulo quando a fonte nao publica o dia
  ordem_ano: number | null;    // ano do fato sem dia, para ordenar o que vai para o fim
  dados: Record<string, string | number | boolean | null>;
  fonte_url: string;
  fonte_em: string;
};

export type Presenca = {
  ano: number;
  presencas: number;
  sessoes_no_periodo: number;
  sessoes_no_ano: number;
  primeira: string;
  ultima: string;
  maior_intervalo_sem_presenca: number;
  fonte_url: string;
  fonte_em: string;
  copias: number;
};

export type Frescor = {
  fonte: string;
  atualizado_em: string | null;
  ultimo_erro: string | null;
  ultimo_erro_msg: string | null;
  caindo: boolean;
  recursos: number;
  ok: number;
  parcial: number;
  erro: number;
  registros: number;
  nucleo_em: string | null;
  nucleo_coletas: number;
  nucleo_atrasado: boolean;
};

export type RecursoQuebrado = {
  fonte: string;
  recurso: string;
  quando: string;
  erro_classe: string | null;
  erro_msg: string | null;
};

export type AtribuicaoSemEvidencia = {
  estado: "perdida" | "recusada";
  desde: string | null;
  ano: number;
  cargo: string;
  uf: string | null;
  municipio: string | null;
  partido: string | null;
  revisor: string | null;
  fonte_url: string;
  fonte_em: string;
};

export type ParNaoUnificado = {
  outra_pessoa: number;
  outro_nome: string;
  sistema_humano: string | null;
  revisor: string | null;
  revisado_em: string | null;
};

const INSTANTE = (coluna: string) => `to_char(${coluna} at time zone 'UTC', 'DD/MM/YYYY HH24:MI')`;
const DIA = (coluna: string) => `to_char(${coluna}, 'DD/MM/YYYY')`;

// ---------------------------------------------------------------------------------------------
// Busca
// ---------------------------------------------------------------------------------------------

export const LIMITE_DA_BUSCA = 50;

const CASA_O_TERMO = `
      where p.fundida_em is null
        and (p.nome_civil ilike $1 or p.nome_urna ilike $1
             or exists (select 1 from pessoa_alias a where a.pessoa_id = p.id and a.alias ilike $1))`;

/** Os resultados da busca, e QUANTOS ficaram de fora.
 *
 *  A lista cortada em 50 sem dizer nada ensinava o leitor a ler o corte como ausencia do portal,
 *  e a propria tela reforcava a licao ("nao esta no que o portal coletou ate agora"). Medido no
 *  banco de medicao: `SILVA` casa 509 pessoas e a tela mostrava 50, em ordem alfabetica, sem uma
 *  palavra. Para qualquer termo com mais de 50 casamentos a licao passava a ser falsa.
 *
 *  Pede `limite + 1` para saber que ha mais sem pagar um `count` em toda busca, e so conta o total
 *  quando ha mais, que e quando o numero vai para a tela. */
export async function buscar(
  termo: string,
  limite = LIMITE_DA_BUSCA,
): Promise<{ resultados: Resultado[]; total: number; cortou: boolean }> {
  // `fundida_em is null` aqui e o que impede o resultado duplicado: a linha absorvida continua
  // existindo, com nome e alias proprios, e sem o filtro ela aparece como uma segunda pessoa.
  // O alias entra na busca porque e por ele que se acha quem a fonte grafa de outro jeito.
  const linhas = await consultar<Resultado>(
    `select p.id, p.nome_civil, p.nome_urna, p.sexo,
            (select string_agg(distinct m.cargo, ', ' order by m.cargo) from mandato m where m.pessoa_id = p.id) as cargos,
            (select string_agg(distinct m.uf, ', ' order by m.uf) from mandato m where m.pessoa_id = p.id and m.uf is not null) as ufs
       from pessoa p` + CASA_O_TERMO + `
      order by coalesce(p.nome_urna, p.nome_civil)
      limit $2`,
    [`%${termo}%`, limite + 1],
  );
  if (linhas.length <= limite) {
    return { resultados: linhas, total: linhas.length, cortou: false };
  }
  const contagem = await consultarUm<{ n: string }>(
    `select count(*)::text as n from pessoa p` + CASA_O_TERMO, [`%${termo}%`]);
  return { resultados: linhas.slice(0, limite), total: Number(contagem?.n ?? limite), cortou: true };
}

export async function quantasPessoas(): Promise<number> {
  const linha = await consultarUm<{ n: string }>(
    "select count(*)::text as n from pessoa where fundida_em is null");
  return Number(linha?.n ?? 0);
}

// ---------------------------------------------------------------------------------------------
// Perfil
// ---------------------------------------------------------------------------------------------

export async function pessoa(id: number): Promise<Pessoa | null> {
  // A linha absorvida NAO e escondida: quem chega nela por um ponteiro antigo tem de saber para
  // onde os fatos foram, e `nome_da_mantida` e o que permite dizer isso sem segunda consulta.
  // `nascimento_coleta_id` cobre nascimento, uf e municipio juntos; nulo significa "a mesma coleta
  // da pessoa" (migracao 007), e e por isso que o coalesce existe.
  return consultarUm<Pessoa>(
    `select p.id, p.nome_civil, p.nome_urna, ${DIA("p.nascimento")} as nascimento,
            p.uf_nascimento, p.municipio_nasc, p.sexo, p.fundida_em,
            m.nome_civil as nome_da_mantida,
            c.url as fonte_url, ${INSTANTE("c.dt_coleta")} as fonte_em,
            cn.url as nascimento_fonte_url, ${INSTANTE("cn.dt_coleta")} as nascimento_fonte_em
       from pessoa p
       join coleta c on c.id = p.coleta_id
       join coleta cn on cn.id = coalesce(p.nascimento_coleta_id, p.coleta_id)
       left join pessoa m on m.id = p.fundida_em
      where p.id = $1`,
    [id],
  );
}

export async function sistemasDaPessoa(id: number): Promise<{ sistema: string; id_externo: string; metodo: string; revisor: string | null }[]> {
  return consultar(
    `select sistema, id_externo, metodo, revisor from pessoa_identificador
      where pessoa_id = $1 order by sistema`,
    [id],
  );
}

export async function absorvidas(id: number): Promise<{ absorvida: number; nome: string; evidencia: string; em: string }[]> {
  return consultar(
    `select f.absorvida, a.nome_civil as nome, f.evidencia, ${INSTANTE("f.criado_em")} as em
       from pessoa_fusao f join pessoa a on a.id = f.absorvida
      where f.mantida = $1 order by f.criado_em`,
    [id],
  );
}

// `vw_presenca_plenario` publica as PARTES (presencas, sessoes_no_periodo, sessoes_no_ano,
// primeira, ultima, maior_intervalo_sem_presenca) e nenhuma taxa, porque a fonte lista so quem
// esteve presente e nao existe denominador de ausencia. A tela nao calcula taxa nenhuma a partir
// delas: o comentario da view proibe, e o caso que proibe e 2 presencas em 2 sessoes seguidas.
//
// A `coleta` da linha nao vem da view (ela agrega muitas): vem das presencas daquele ano, que sao
// de uma coleta so (o arquivo da fonte e anual; medido no banco de medicao, maximo de 1 coleta por
// pessoa e ano). `copias` conta quantas sao, para a linha nao prometer uma quando forem duas.
export async function presencaPorAno(id: number): Promise<Presenca[]> {
  return consultar<Presenca>(
    `select v.ano, v.presencas, v.sessoes_no_periodo, v.sessoes_no_ano,
            ${DIA("v.primeira")} as primeira, ${DIA("v.ultima")} as ultima,
            v.maior_intervalo_sem_presenca,
            f.url as fonte_url, ${INSTANTE("f.dt_coleta")} as fonte_em, f.copias
       from vw_presenca_plenario v
       join lateral (
            select c.url, c.dt_coleta, count(*) over () as copias
              from presenca p
              join evento e on e.id = p.evento_id
              join coleta c on c.id = p.coleta_id
             where p.pessoa_id = v.pessoa_id and extract(year from e.data) = v.ano
             group by c.id, c.url, c.dt_coleta
             order by c.dt_coleta desc limit 1) f on true
      where v.pessoa_id = $1
      order by v.ano desc`,
    [id],
  );
}

export async function cargosDaPessoa(id: number): Promise<{ cargo: string; n: number }[]> {
  return consultar(
    `select cargo, count(*)::int as n from mandato where pessoa_id = $1 group by cargo order by cargo`,
    [id],
  );
}

// A linha do tempo, em UMA consulta, porque e ela que define a ordem: data decrescente e DATA
// DESCONHECIDA AO FINAL. Candidatura e o caso de data desconhecida: a fonte publica o ano, e nao o
// dia, e inventar "primeiro domingo de outubro" seria publicar numero que a fonte nao da.
const LINHA_DO_TEMPO = `
  select 'voto' as tipo, vt.data as quando, null::int as ordem_ano,
         jsonb_build_object(
           'voto', v.voto, 'partido', v.partido, 'uf', v.uf, 'casa', vt.casa,
           'descricao', vt.descricao, 'orgao', vt.orgao, 'aprovacao', vt.aprovacao,
           'orientacao', m.orientacao, 'bancada', m.bancada, 'origem', m.origem,
           -- O MOTIVO VEM DO BANCO, e a tela so escolhe a frase. A versao anterior decidia aqui,
           -- por um exists sobre a tabela orientacao, e publicou "o partido nao orientou" em
           -- 2.906 votos de 613 pessoas nomeadas onde o partido TINHA orientado (liberou o voto)
           -- ou onde a pessoa presidiu a sessao: a view deixa de produzir linha por cinco razoes
           -- diferentes, e so uma delas e a que a frase afirmava. Recalcular o predicado em
           -- TypeScript garantia que as duas definicoes divergissem, e elas divergiram.
           'motivo', m.motivo,
           'bancada_da_pessoa', m.bancada_da_pessoa,
           'orientacao_da_bancada', m.orientacao_da_bancada,
           -- partido, federacao ou bloco: sem isto a frase do motivo liberado chamava de bancada
           -- da pessoa um nome de BLOCO truncado pela fonte, em 1.399 votos de 270 pessoas
           'origem_da_pessoa', m.origem_da_pessoa) as dados,
         c.url as fonte_url, c.dt_coleta as fonte_em
    from voto v
    join votacao vt on vt.id = v.votacao_id
    join coleta c on c.id = v.coleta_id
    -- vw_voto_motivo (migracao 030) tem UMA linha por voto, sempre: voto nenhum some da linha do
    -- tempo, e a coluna da orientacao nunca fica vazia (vazio o leitor le como falha nossa).
    join vw_voto_motivo m on m.voto_id = v.id
   where v.pessoa_id = $1
  union all
  select 'presenca', e.data, null,
         jsonb_build_object('tipo_evento', e.tipo, 'descricao', e.descricao,
                            'deliberativo', e.deliberativo,
                            'local', coalesce(nullif(e.local_nome, ''), nullif(e.local_externo, ''))),
         c.url, c.dt_coleta
    from presenca p
    join evento e on e.id = p.evento_id
    join coleta c on c.id = p.coleta_id
   where p.pessoa_id = $1
  union all
  select 'autoria', pr.data_apresentacao, null,
         jsonb_build_object('sigla_tipo', pr.sigla_tipo, 'numero', pr.numero, 'ano', pr.ano,
                            'ementa', pr.ementa, 'tipo_autor', a.tipo_autor,
                            'rotulo_verificado', a.rotulo_verificado, 'proponente', a.proponente,
                            'ordem', a.ordem),
         c.url, c.dt_coleta
    from proposicao_autoria a
    join proposicao pr on pr.id = a.proposicao_id
    join coleta c on c.id = a.coleta_id
   where a.pessoa_id = $1
  union all
  select 'mandato', m.inicio, null,
         jsonb_build_object('cargo', m.cargo, 'uf', m.uf, 'municipio', m.municipio,
                            'partido', m.partido, 'condicao', m.condicao,
                            'legislatura', m.legislatura, 'fim', ${DIA("m.fim")},
                            'exercicios', (select count(*) from mandato_exercicio x where x.mandato_id = m.id)),
         c.url, c.dt_coleta
    from mandato m
    join coleta c on c.id = m.coleta_id
   where m.pessoa_id = $1
  union all
  select 'candidatura', null::date, k.ano,
         jsonb_build_object('ano', k.ano, 'turno', k.turno, 'cargo', k.cargo, 'uf', k.uf,
                            'municipio', k.municipio, 'partido', k.partido,
                            'coligacao', k.coligacao, 'situacao_cand', k.situacao_cand,
                            'situacao_turno', k.situacao_turno,
                            'tem_cpf', (k.cpf_hash is not null),
                            -- O ESCOPO DA FRASE SAI DAQUI, e nao de um palpite da tela. A lacuna
                            -- de CPF e POR LINHA: em 1998 a fonte publicou CPF em 14.630 de
                            -- 15.092 linhas, e a tela dizia "a fonte nao publicou o CPF nesta
                            -- eleicao" na pagina de uma pessoa nomeada daquele ano. So quando o
                            -- ano inteiro esta sem CPF a frase forte e verdadeira, e o unico ano
                            -- assim entre os seis medidos e 1994 (12.035 de 12.035 sem CPF).
                            'ano_sem_cpf',
                            not exists (select 1 from candidatura kz
                                         where kz.ano = k.ano and kz.cpf_hash is not null),
                            'tem_nascimento', (k.nascimento is not null)),
         c.url, c.dt_coleta
    from candidatura k
    join coleta c on c.id = k.coleta_id
   where k.pessoa_id = $1`;

export async function linhaDoTempo(id: number, limite: number, salto: number): Promise<Fato[]> {
  return consultar<Fato>(
    `with f as (${LINHA_DO_TEMPO})
     select tipo, ${DIA("quando")} as data, ordem_ano, dados,
            fonte_url, ${INSTANTE("fonte_em")} as fonte_em
       from f
      order by quando desc nulls last, ordem_ano desc nulls last, tipo
      limit $2 offset $3`,
    [id, limite, salto],
  );
}

export async function quantosFatos(id: number): Promise<{ total: number; porTipo: Record<string, number> }> {
  const linhas = await consultar<{ tipo: string; n: string }>(
    `with f as (${LINHA_DO_TEMPO}) select tipo, count(*)::text as n from f group by tipo`, [id]);
  const porTipo: Record<string, number> = {};
  let total = 0;
  for (const l of linhas) {
    porTipo[l.tipo] = Number(l.n);
    total += Number(l.n);
  }
  return { total, porTipo };
}

// A DIVIDA: atribuicao retirada nao pode desaparecer em silencio. O desenho tem tres estados por
// dentro (`ativa`, `perdida`, `recusada`) e publicava dois. Quando a decisao deixa de ser `ativa`,
// a migracao 011 libera `candidatura.pessoa_id`, entao a candidatura some das consultas por pessoa
// e some da pagina sem deixar marca: quem a leu ali ontem conclui que ela nunca existiu. Esta
// consulta le `identidade_decisao`, que GUARDA o pessoa_id, e e por isso que ela existe.
export async function atribuicoesSemEvidencia(id: number): Promise<AtribuicaoSemEvidencia[]> {
  return consultar<AtribuicaoSemEvidencia>(
    `select d.estado, ${INSTANTE("d.estado_em")} as desde, k.ano, k.cargo, k.uf, k.municipio,
            k.partido, d.revisor, c.url as fonte_url, ${INSTANTE("c.dt_coleta")} as fonte_em
       from identidade_decisao d
       join candidatura k on k.id = d.candidatura_id
       join coleta c on c.id = k.coleta_id
      where d.pessoa_id = $1 and d.estado <> 'ativa'
      order by d.estado_em desc nulls last, k.ano desc`,
    [id],
  );
}

// fusao.py, assimetria 1, e o modulo diz que avisar e requisito desta tarefa: identificador `tse`
// HUMANO na linha absorvida bloqueia a fusao para sempre, porque soltar o ponteiro dele desfaria
// decisao humana, e nada avisava o revisor de que a decisao dele e o que esta bloqueando. O efeito
// medido tem sinal perverso: quanto mais revisado o par, menos ele se unifica.
//
// A consulta nao reimplementa a fusao: ela afirma so o que le, que e "estas duas linhas provam o
// mesmo cpf_hash por decisao ATIVA e nenhuma foi fundida", e, quando ha identificador humano nos
// dois lados do mesmo sistema, nomeia quem decidiu. A regra de quando fundir continua em fusao.py.
export async function paresNaoUnificados(id: number): Promise<ParNaoUnificado[]> {
  return consultar<ParNaoUnificado>(
    `with meus as (
        select distinct k.cpf_hash
          from identidade_decisao d join candidatura k on k.id = d.candidatura_id
         where d.pessoa_id = $1 and d.estado = 'ativa' and k.cpf_hash is not null),
      outros as (
        select distinct d.pessoa_id
          from identidade_decisao d join candidatura k on k.id = d.candidatura_id
          join meus on meus.cpf_hash = k.cpf_hash
         where d.estado = 'ativa' and d.pessoa_id <> $1)
     select distinct on (o.pessoa_id)
            o.pessoa_id as outra_pessoa, p.nome_civil as outro_nome,
            i.sistema as sistema_humano, i.revisor, ${INSTANTE("i.revisado_em")} as revisado_em
       from outros o
       join pessoa p on p.id = o.pessoa_id and p.fundida_em is null
       left join pessoa_identificador i
              on i.pessoa_id = o.pessoa_id and i.revisor is not null
             and exists (select 1 from pessoa_identificador meu
                          where meu.pessoa_id = $1 and meu.sistema = i.sistema)
      order by o.pessoa_id, i.revisado_em desc nulls last`,
    [id],
  );
}

// ---------------------------------------------------------------------------------------------
// Rodape: o frescor. A consulta NAO e reimplementada aqui: `vw_freshness_fonte` e
// `vw_coleta_falha_por_recurso` (migracao 029) sao as mesmas que `db.freshness` e
// `db.falhas_por_recurso` leem, e e por isso que elas viraram view.
// ---------------------------------------------------------------------------------------------

export async function frescor(): Promise<Frescor[]> {
  return consultar<Frescor>(
    `select f.fonte, ${INSTANTE("f.ultima_coleta_ok")} as atualizado_em,
            ${INSTANTE("f.ultimo_erro")} as ultimo_erro, f.ultimo_erro_msg,
            -- "caindo agora" e o ultimo erro ser mais novo que a ultima copia valida, e nao "tem
            -- erro": o erro nao e limpo por sucesso posterior, de proposito (migracao 026).
            (f.ultimo_erro is not null
             and (f.ultima_coleta_ok is null or f.ultimo_erro > f.ultima_coleta_ok)) as caindo,
            f.recursos, f.ok, f.parcial, f.erro, f.registros,
            ${INSTANTE("n.copia_no_nucleo")} as nucleo_em,
            coalesce(n.coletas_no_nucleo, 0) as nucleo_coletas,
            -- A COMPARACAO E DE INSTANTE, NO BANCO, e nao de texto na tela. As duas datas sao
            -- formatadas ate o MINUTO, entao comparar os textos faz uma coleta mais nova que a
            -- carga por menos de um minuto ler como igual, e o alerta nao acende. A fixture tem
            -- coletas a um minuto uma da outra, ou seja o cenario nao e hipotetico.
            (n.copia_no_nucleo is not null and f.ultima_coleta_ok is not null
             and n.copia_no_nucleo < f.ultima_coleta_ok) as nucleo_atrasado
       from vw_freshness_fonte f
       left join vw_freshness_nucleo n on n.fonte = f.fonte
      order by f.fonte`,
  );
}

export async function recursosQuebrados(limite = 10): Promise<RecursoQuebrado[]> {
  return consultar<RecursoQuebrado>(
    `select fonte, recurso, ${INSTANTE("dt_coleta")} as quando, erro_classe, erro_msg
       from vw_coleta_falha_por_recurso
      order by dt_coleta desc, fonte, recurso limit $1`,
    [limite],
  );
}
