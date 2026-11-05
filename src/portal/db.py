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
) -> int:
    """Registra a coleta e devolve o id (dt_coleta padrao = agora).

    `dt_coleta`, quando dado, deve ser um datetime com fuso (UTC): um naive seria interpretado no
    fuso da sessao e deslocaria o dia da coleta, quebrando a proveniencia.

    Uma linha por (fonte, recurso, dia UTC de dt_coleta): recoletar no mesmo dia atualiza a linha
    existente e devolve o mesmo id, porque a particao Parquet do dia e substituida. Excecao: um
    `status='erro'` nunca rebaixa uma linha `ok` ou `parcial` da mesma chave (a copia boa e a
    proveniencia do dia ficam intactas e o id dela e devolvido); `ok` depois de `erro` promove a linha.
    """
    if dt_coleta is not None and dt_coleta.tzinfo is None:
        raise ValueError("dt_coleta precisa ter fuso (UTC); datetime sem fuso e ambiguo")
    with conn.transaction():
        linha = conn.execute(
            "insert into coleta (fonte, recurso, url, caminho_raw, status, registros, dt_fato, dt_coleta) "
            "values (%s, %s, %s, %s, %s, %s, %s, coalesce(%s, now())) "
            "on conflict (fonte, recurso, ((dt_coleta at time zone 'UTC')::date)) do update set "
            "url = excluded.url, dt_coleta = excluded.dt_coleta, caminho_raw = excluded.caminho_raw, "
            "status = excluded.status, registros = excluded.registros, dt_fato = excluded.dt_fato "
            # um `erro` nunca rebaixa linha `ok` ou `parcial` da mesma chave: a copia boa do dia fica intacta
            "where not (excluded.status = 'erro' and coleta.status in ('ok', 'parcial')) "
            "returning id",
            (fonte, recurso, url, caminho_raw, status, registros, dt_fato, dt_coleta),
        ).fetchone()
        if linha is None:  # guarda acionada: devolve o id da linha preservada
            linha = conn.execute(
                "select id from coleta where fonte = %s and recurso = %s "
                "and (dt_coleta at time zone 'UTC')::date = (coalesce(%s, now()) at time zone 'UTC')::date",
                (fonte, recurso, dt_coleta),
            ).fetchone()
    return linha[0]
