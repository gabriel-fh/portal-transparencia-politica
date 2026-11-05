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
