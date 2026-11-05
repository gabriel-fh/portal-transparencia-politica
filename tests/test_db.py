from portal import db


def test_migrate_aplica_em_ordem_e_é_idempotente(conn, sql_dir):
    primeira = db.migrate(conn, sql_dir)
    # contra o disco, nao contra uma lista a mao: novas migracoes nao exigem editar este teste
    assert primeira == sorted(p.name for p in sql_dir.glob("*.sql"))
    assert db.migrate(conn, sql_dir) == []


def test_registrar_coleta_devolve_id_e_persiste(conn, sql_dir):
    db.migrate(conn, sql_dir)
    cid = db.registrar_coleta(conn, fonte="camara_arquivos", recurso="deputados.csv",
                              url="https://exemplo/x.csv", caminho_raw="raw/a/b",
                              status="ok", registros=7889, dt_fato=None)
    assert isinstance(cid, int)
    with conn.cursor() as c:
        c.execute("select fonte, status, registros from coleta where id = %s", (cid,))
        assert c.fetchone() == ("camara_arquivos", "ok", 7889)


def _coleta(conn, status, caminho, registros, **kw):
    return db.registrar_coleta(conn, fonte="senado_api", recurso="detalhe_5672", url="u" + status,
                               caminho_raw=caminho, status=status, registros=registros, dt_fato=None, **kw)


def test_erro_nunca_rebaixa_coleta_ok_do_mesmo_dia(conn, sql_dir):
    # Ruling 59: coleta boa as 10h, 503 as 15h: a proveniencia do dia nao pode morrer
    db.migrate(conn, sql_dir)
    bom = _coleta(conn, "ok", "raw/x", 81)
    erro = _coleta(conn, "erro", None, 0)
    assert erro == bom
    assert conn.execute("select caminho_raw, status, registros, url from coleta where id = %s", (bom,)).fetchone() == (
        "raw/x", "ok", 81, "uok")
    assert conn.execute("select count(*) from coleta").fetchone()[0] == 1


def test_erro_nunca_rebaixa_coleta_parcial_do_mesmo_dia(conn, sql_dir):
    db.migrate(conn, sql_dir)
    parcial = _coleta(conn, "parcial", "raw/p", 10)
    assert _coleta(conn, "erro", None, 0) == parcial
    assert conn.execute("select status from coleta where id = %s", (parcial,)).fetchone() == ("parcial",)


def test_ok_depois_de_erro_promove_a_mesma_linha(conn, sql_dir):
    db.migrate(conn, sql_dir)
    erro = _coleta(conn, "erro", None, 0)
    bom = _coleta(conn, "ok", "raw/x", 81)
    assert bom == erro
    assert conn.execute("select caminho_raw, status, registros from coleta where id = %s", (bom,)).fetchone() == (
        "raw/x", "ok", 81)


def test_erro_depois_de_erro_atualiza_e_erro_de_outro_dia_e_linha_nova(conn, sql_dir):
    from datetime import UTC, datetime
    db.migrate(conn, sql_dir)
    a = _coleta(conn, "erro", None, 0, dt_coleta=datetime(2026, 11, 1, 10, tzinfo=UTC))
    b = _coleta(conn, "erro", None, 1, dt_coleta=datetime(2026, 11, 1, 15, tzinfo=UTC))
    c = _coleta(conn, "erro", None, 2, dt_coleta=datetime(2026, 11, 2, 1, tzinfo=UTC))
    assert a == b and c != a
    assert conn.execute("select registros from coleta where id = %s", (a,)).fetchone() == (1,)


def test_erro_so_protege_o_dia_utc_da_propria_coleta(conn, sql_dir):
    from datetime import UTC, datetime
    db.migrate(conn, sql_dir)
    bom = _coleta(conn, "ok", "raw/x", 81, dt_coleta=datetime(2026, 11, 1, 23, tzinfo=UTC))
    erro_dia_seguinte = _coleta(conn, "erro", None, 0, dt_coleta=datetime(2026, 11, 2, 1, tzinfo=UTC))
    assert erro_dia_seguinte != bom
    assert conn.execute("select status from coleta where id = %s", (bom,)).fetchone() == ("ok",)


def test_guarda_protege_o_dia_utc_com_a_sessao_em_outro_fuso(conn, sql_dir):
    # M5: com a sessao em UTC, derivar o dia do fuso local passava despercebido. Aqui a sessao esta em
    # Sao Paulo (UTC-3): 01h UTC de 11-02 e 22h de 11-01 local; 03h UTC de 11-02 e 00h de 11-02 local.
    from datetime import UTC, datetime
    db.migrate(conn, sql_dir)
    conn.execute("set local time zone 'America/Sao_Paulo'")
    assert conn.execute("show time zone").fetchone() == ("America/Sao_Paulo",)
    bom = _coleta(conn, "ok", "raw/x", 81, dt_coleta=datetime(2026, 11, 2, 1, tzinfo=UTC))
    erro = _coleta(conn, "erro", None, 0, dt_coleta=datetime(2026, 11, 2, 3, tzinfo=UTC))
    assert erro == bom  # mesmo dia UTC (11-02), embora dias locais diferentes (11-01 e 11-02)
    assert conn.execute("select status, caminho_raw from coleta where id = %s", (bom,)).fetchone() == ("ok", "raw/x")
    # e o inverso: 23h UTC de 11-02 e outro dia UTC que o erro das 01h de 11-03, mesmo sendo o mesmo dia local
    b2 = _coleta(conn, "ok", "raw/y", 5, dt_coleta=datetime(2026, 11, 3, 2, tzinfo=UTC))
    e2 = _coleta(conn, "erro", None, 0, dt_coleta=datetime(2026, 11, 2, 23, tzinfo=UTC))
    assert e2 != b2
    assert conn.execute("select status from coleta where id = %s", (b2,)).fetchone() == ("ok",)
