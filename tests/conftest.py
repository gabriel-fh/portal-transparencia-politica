"""Fixtures compartilhadas.

Convencao de linhas: `conn` usa o cursor padrao do psycopg (tuplas), entao `fetchone()[0]`
funciona. Quem quiser acessar por nome de coluna abre o proprio cursor:
`conn.cursor(row_factory=psycopg.rows.dict_row)`.
"""
import os
from pathlib import Path

import psycopg
import pytest
from psycopg import conninfo, sql

DSN_ADMIN = os.environ.get("PORTAL_PG_DSN", "postgresql://portal:portal@localhost:5432/portal")
BANCO_TESTE = "portal_test"


@pytest.fixture(scope="session")
def dsn_teste():
    """Recria o banco de teste uma vez por sessao."""
    with psycopg.connect(DSN_ADMIN, autocommit=True) as admin:
        admin.execute(
            sql.SQL("drop database if exists {} with (force)").format(sql.Identifier(BANCO_TESTE))
        )
        admin.execute(sql.SQL("create database {}").format(sql.Identifier(BANCO_TESTE)))
    return conninfo.make_conninfo(DSN_ADMIN, dbname=BANCO_TESTE)


@pytest.fixture
def conn(dsn_teste):
    """Conexao ao banco de teste; tudo (inclusive DDL) e desfeito por rollback ao fim."""
    with psycopg.connect(dsn_teste) as c:
        c.execute("select 1")  # abre a transacao externa: transaction() vira savepoint
        yield c
        c.rollback()


@pytest.fixture
def sql_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "sql"
