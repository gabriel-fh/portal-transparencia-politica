"""Acesso ao Postgres: conexao, migracoes e registro de proveniencia."""
from datetime import date, datetime
from pathlib import Path

import psycopg

from portal.config import Settings


def connect() -> psycopg.Connection:
    return psycopg.connect(Settings().pg_dsn)


def migrate(conn: psycopg.Connection, sql_dir: Path) -> list[str]:
    """Aplica em ordem de nome os .sql ainda nao registrados; devolve os nomes aplicados.

    Cada arquivo roda numa transacao propria junto com o seu registro em schema_migracao.
    """
    with conn.transaction():
        conn.execute(
            "create table if not exists schema_migracao ("
            "nome text primary key, aplicada_em timestamptz not null default now())"
        )
        ja = {linha[0] for linha in conn.execute("select nome from schema_migracao")}
    aplicadas = []
    for arquivo in sorted(sql_dir.glob("*.sql"), key=lambda p: p.name):
        if arquivo.name in ja:
            continue
        with conn.transaction():
            conn.execute(arquivo.read_text(encoding="utf-8"))
            conn.execute("insert into schema_migracao (nome) values (%s)", (arquivo.name,))
        aplicadas.append(arquivo.name)
    return aplicadas


def registrar_coleta(
    conn: psycopg.Connection,
    fonte: str,
    recurso: str,
    url: str,
    caminho_raw: str | None,
    status: str,
    registros: int | None,
    dt_fato: date | None,
    dt_coleta: datetime | None = None,
    erro_classe: str | None = None,
    erro_msg: str | None = None,
) -> int:
    """Registra a coleta e devolve o id (dt_coleta padrao = agora).

    `dt_coleta`, quando dado, deve ser um datetime com fuso (UTC): um naive seria interpretado no
    fuso da sessao e deslocaria o dia da coleta, quebrando a proveniencia.

    Uma linha por (fonte, recurso, dia UTC de dt_coleta): recoletar no mesmo dia atualiza a linha
    existente e devolve o mesmo id, porque a particao Parquet do dia e substituida. Excecao: um
    `status='erro'` nunca rebaixa uma linha `ok` ou `parcial` da mesma chave (a copia boa e a
    proveniencia do dia ficam intactas e o id dela e devolvido); `ok` depois de `erro` promove a linha.

    `erro_classe` e `erro_msg` (Ruling 115) sao o POR QUE da falha, no mesmo lugar que diz QUAL
    recurso falhou. So fazem sentido com `status='erro'`, e a migracao 028 tem o check que recusa o
    contrario. Os dois sao LIMPOS quando a mesma chave volta a ter copia valida, porque motivo de
    falha pendurado em linha `ok` mentiria sobre o estado do recurso; a guarda do Ruling 59 continua
    impedindo o caminho inverso (o `erro` nao sobrescreve a linha boa, entao nao escreve motivo nela).
    """
    if dt_coleta is not None and dt_coleta.tzinfo is None:
        raise ValueError("dt_coleta precisa ter fuso (UTC); datetime sem fuso e ambiguo")
    if status != "erro" and (erro_classe or erro_msg):
        raise ValueError(
            f"coleta com status {status!r} nao carrega motivo de falha: erro_classe e erro_msg sao "
            f"so de status 'erro' (ver o check da migracao 028)")
    with conn.transaction():
        linha = conn.execute(
            "insert into coleta (fonte, recurso, url, caminho_raw, status, registros, dt_fato, dt_coleta, "
            "erro_classe, erro_msg) "
            "values (%s, %s, %s, %s, %s, %s, %s, coalesce(%s, now()), %s, %s) "
            "on conflict (fonte, recurso, ((dt_coleta at time zone 'UTC')::date)) do update set "
            "url = excluded.url, dt_coleta = excluded.dt_coleta, caminho_raw = excluded.caminho_raw, "
            "status = excluded.status, registros = excluded.registros, dt_fato = excluded.dt_fato, "
            "erro_classe = excluded.erro_classe, erro_msg = excluded.erro_msg "
            # um `erro` nunca rebaixa linha `ok` ou `parcial` da mesma chave: a copia boa do dia fica intacta
            "where not (excluded.status = 'erro' and coleta.status in ('ok', 'parcial')) "
            "returning id",
            (fonte, recurso, url, caminho_raw, status, registros, dt_fato, dt_coleta,
             erro_classe, erro_msg),
        ).fetchone()
        if linha is None:  # guarda acionada: devolve o id da linha preservada
            linha = conn.execute(
                "select id from coleta where fonte = %s and recurso = %s "
                "and (dt_coleta at time zone 'UTC')::date = (coalesce(%s, now()) at time zone 'UTC')::date",
                (fonte, recurso, dt_coleta),
            ).fetchone()
    return linha[0]


TAMANHO_DO_ERRO = 500   # cabe numa tela; a mensagem inteira fica no log de quem rodou


def atualizar_freshness(
    conn: psycopg.Connection,
    fonte: str,
    *,
    status: str,
    erro: str | None = None,
    instante: datetime | None = None,
) -> None:
    """Atualiza o resumo por fonte em `freshness` (a tabela existe desde a Tarefa 1 e ninguem escrevia).

    `status` e o mesmo vocabulario de `coleta.status`:
    - 'ok' e 'parcial' movem `ultima_coleta_ok`, porque as duas significam que copia valida chegou
      (ver o `comment on` da coluna, na migracao 026: a distincao exata vive em `coleta.status`, e
      fonte que so produz `parcial` nao pode ficar indistinguivel de fonte nunca coletada);
    - 'erro' move `ultimo_erro` e `ultimo_erro_msg`, e NAO toca `ultima_coleta_ok`.

    Nenhum dos dois lados apaga o outro: o sucesso de hoje nao apaga a falha de ontem. "Velho" se le
    em `ultima_coleta_ok`; "caindo agora" se le em `ultimo_erro > ultima_coleta_ok`. Limpar o erro no
    sucesso esconderia instabilidade medida das fontes (o Senado da 503 e ReadTimeout intermitentes, e
    uma rodada que termina verde depois de tres quedas tem de deixar as tres visiveis).

    `instante` sem fuso levanta, pela mesma razao de `registrar_coleta`: um naive seria interpretado no
    fuso da sessao e deslocaria o dia.

    O relogio e `clock_timestamp()`, NAO `now()`, e isso e load-bearing. `now()` devolve o instante em
    que a TRANSACAO comecou, igual para todas as escritas dela. Medido: com as duas escritas na mesma
    transacao, `ultima_coleta_ok` e `ultimo_erro` saem identicos, a comparacao
    `ultimo_erro > ultima_coleta_ok` da falso, e "a fonte esta caindo agora" para de ser detectavel
    exatamente na rodada em que a fonte caiu. Uma rodada de backfill escreve as duas colunas muitas
    vezes, entao o relogio tem de andar dentro dela.
    """
    if status not in ("ok", "parcial", "erro"):
        raise ValueError(f"status {status!r} fora do vocabulario de coleta.status ('ok', 'parcial', 'erro')")
    if status == "erro" and not (erro or "").strip():
        raise ValueError("freshness com status='erro' exige a mensagem: erro sem motivo nao e diagnostico")
    if instante is not None and instante.tzinfo is None:
        raise ValueError("instante precisa ter fuso (UTC); datetime sem fuso e ambiguo")
    if status == "erro":
        conn.execute(
            "insert into freshness (fonte, ultimo_erro, ultimo_erro_msg) "
            "values (%s, coalesce(%s, clock_timestamp()), %s) "
            "on conflict (fonte) do update set ultimo_erro = excluded.ultimo_erro, "
            "ultimo_erro_msg = excluded.ultimo_erro_msg",
            (fonte, instante, (erro or "").strip()[:TAMANHO_DO_ERRO]),
        )
        return
    conn.execute(
        "insert into freshness (fonte, ultima_coleta_ok) values (%s, coalesce(%s, clock_timestamp())) "
        "on conflict (fonte) do update set ultima_coleta_ok = excluded.ultima_coleta_ok",
        (fonte, instante),
    )


# Ruling 115: o leitor que a coluna de motivo precisava para nao ser a coluna do achado 10.
#
# "Recurso cujo ULTIMO estado e erro": a linha de `erro` que nao tem copia valida mais nova da mesma
# chave. Nao e "toda linha de erro", e a diferenca importa: a fonte que caiu em marco e voltou em
# abril nao e problema de hoje, e listar a queda de marco afogaria o que esta quebrado agora. Tambem
# nao e `freshness.ultimo_erro`, que e por FONTE: aqui a granularidade e o RECURSO, que e a unidade
# em que o backfill falha (19 eras do TSE sao 19 recursos da mesma fonte).
FALHAS_POR_RECURSO = (
    "select c.fonte, c.recurso, c.dt_coleta, c.erro_classe, c.erro_msg from coleta c "
    "where c.status = 'erro' and not exists ("
    "  select 1 from coleta b where b.fonte = c.fonte and b.recurso = c.recurso "
    "  and b.status in ('ok', 'parcial') and b.dt_coleta > c.dt_coleta) "
    "order by c.dt_coleta desc, c.fonte, c.recurso"
)


def falhas_por_recurso(conn: psycopg.Connection, limite: int | None = None) -> list[tuple]:
    """(fonte, recurso, dt_coleta, erro_classe, erro_msg) de cada recurso cujo ultimo estado e erro.

    E o que responde "o que esta quebrado AGORA, e e corpo ruim ou e bug nosso?" sem abrir traceback
    e sem reler o terminal da rodada. `erro_classe` nulo significa linha de erro gravada antes da
    migracao 028, nao falha sem motivo.
    """
    linhas = conn.execute(FALHAS_POR_RECURSO).fetchall()
    return linhas if limite is None else linhas[:limite]


def freshness(conn: psycopg.Connection) -> list[tuple]:
    """O que o portal sabe e o que ele nao sabe, por fonte, lido do banco.

    Junta `freshness` (o resumo que as rodadas escrevem) com `coleta` (o registro por recurso e por
    dia), porque nenhuma das duas sozinha responde a pergunta: a primeira nao conta recursos e a
    segunda nao sabe quando a fonte falhou sem corpo (a guarda do Ruling 59 preserva a linha boa do
    dia, entao o `erro` do dia pode nao estar em `coleta`).

    Devolve (fonte, ultima_coleta_ok, ultimo_erro, ultimo_erro_msg, recursos, ok, parcial, erro,
    registros), em ordem de fonte. `recursos` conta recursos distintos, nao linhas de coleta.
    """
    return conn.execute(
        # `full outer join` com coalesce na fonte: ha fonte em `coleta` sem linha de resumo (coletada
        # antes desta tarefa existir) e, no outro sentido, fonte com erro registrado e nenhuma linha
        # `coleta` do dia (a guarda do Ruling 59 preserva a boa e nao grava a de erro). As duas
        # aparecem, e e justamente a segunda que responde "o que o portal NAO sabe".
        "select coalesce(f.fonte, c.fonte), f.ultima_coleta_ok, f.ultimo_erro, f.ultimo_erro_msg, "
        "coalesce(c.recursos, 0), coalesce(c.ok, 0), coalesce(c.parcial, 0), coalesce(c.erro, 0), "
        "coalesce(c.registros, 0) "
        "from freshness f full outer join ("
        "  select fonte, count(distinct recurso) as recursos, "
        "         count(*) filter (where status = 'ok') as ok, "
        "         count(*) filter (where status = 'parcial') as parcial, "
        "         count(*) filter (where status = 'erro') as erro, "
        "         coalesce(sum(registros), 0) as registros "
        "  from coleta group by fonte) c on c.fonte = f.fonte "
        "order by coalesce(f.fonte, c.fonte)"
    ).fetchall()
