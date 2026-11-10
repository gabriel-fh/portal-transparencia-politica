import psycopg
import pytest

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


# ------------------------------------------------------------------ a soma das migracoes (Ruling 134)
#
# BANCO PROPRIO E COMMIT DE VERDADE, e isso e load-bearing. A fixture `conn` desfaz tudo por rollback,
# entao nela a "segunda rodada de migrate" enxergaria o `schema_migracao` da mesma transacao e o teste
# passaria com qualquer desenho, inclusive com a soma nunca persistida. O que esta tarefa quer provar e
# o que o operador encontra NO DIA SEGUINTE: outro processo, outra conexao, o estado commitado.
#
# A copia do `sql/` real (e nao um par de migracoes de brinquedo) e deliberada: a coluna da soma nasce
# na propria 034, entao so com o diretorio real o teste prova que a guarda fica ARMADA depois dela.

@pytest.fixture
def sql_copiado(sql_dir, tmp_path):
    """Copia byte a byte do `sql/` real, para o teste poder editar uma migracao sem tocar no repositorio."""
    destino = tmp_path / "sql"
    destino.mkdir()
    for arquivo in sql_dir.glob("*.sql"):
        (destino / arquivo.name).write_bytes(arquivo.read_bytes())
    return destino


def _migrar(dsn, sql_dir):
    """Uma rodada de `migrate` numa conexao propria, commitada: a proxima rodada le o que esta no banco."""
    with psycopg.connect(dsn, autocommit=True) as c:
        return db.migrate(c, sql_dir)


def _reescrever(arquivo, texto):
    arquivo.write_bytes(texto.encode("utf-8"))


def test_migracao_intacta_roda_e_grava_a_soma_de_todas(dsn_concorrencia, sql_copiado):
    aplicadas = _migrar(dsn_concorrencia, sql_copiado)
    arquivos = sorted(p.name for p in sql_copiado.glob("*.sql"))
    assert aplicadas == arquivos
    assert _migrar(dsn_concorrencia, sql_copiado) == []   # a guarda nao atrapalha a rodada limpa
    with psycopg.connect(dsn_concorrencia) as c:
        somas = dict(c.execute("select nome, soma from schema_migracao").fetchall())
    assert sorted(somas) == arquivos
    assert [n for n, s in somas.items() if s is None] == []
    # a soma e a do arquivo que rodou, conferida por fora da funcao que a grava
    esperada = db._soma_da_migracao((sql_copiado / "034_orgao_lideranca.sql").read_text(encoding="utf-8"))
    assert somas["034_orgao_lideranca.sql"] == esperada


def test_migracao_editada_depois_de_aplicada_e_recusada_pelo_nome(dsn_concorrencia, sql_copiado):
    _migrar(dsn_concorrencia, sql_copiado)
    alvo = sql_copiado / "014_candidatura_ano_cargo.sql"
    _reescrever(alvo, alvo.read_text(encoding="utf-8") + "\n-- editada depois de aplicada\n")
    with pytest.raises(db.MigracaoEditada) as erro:
        _migrar(dsn_concorrencia, sql_copiado)
    assert "014_candidatura_ano_cargo.sql" in str(erro.value)
    assert "nunca edite migracao que ja rodou" in str(erro.value)
    # e so a editada e nomeada: acusar as 33 intactas junto apagaria a informacao util
    assert "033_voto_motivo_origem_da_bancada.sql" not in str(erro.value)


def test_so_a_quebra_de_linha_mudar_nao_acusa_migracao_editada(dsn_concorrencia, sql_copiado):
    """A armadilha do CRLF: `core.autocrlf=true`, entao os bytes variam por checkout e por plataforma."""
    alvo = sql_copiado / "014_candidatura_ano_cargo.sql"
    _reescrever(alvo, alvo.read_text(encoding="utf-8").replace("\r\n", "\n"))
    _migrar(dsn_concorrencia, sql_copiado)
    com_lf = alvo.read_bytes()
    _reescrever(alvo, com_lf.decode("utf-8").replace("\n", "\r\n"))
    assert alvo.read_bytes() != com_lf     # os bytes mudaram de verdade
    assert _migrar(dsn_concorrencia, sql_copiado) == []    # e a soma nao mudou


def test_linha_anterior_a_034_sem_soma_e_preenchida_em_vez_de_recusada(dsn_concorrencia, sql_copiado):
    """Todo banco que existe tem linhas sem soma: recusa-las seria quebrar todos de uma vez."""
    _migrar(dsn_concorrencia, sql_copiado)
    with psycopg.connect(dsn_concorrencia, autocommit=True) as c:
        c.execute("update schema_migracao set soma = null")
    assert _migrar(dsn_concorrencia, sql_copiado) == []
    with psycopg.connect(dsn_concorrencia) as c:
        assert c.execute("select count(*) from schema_migracao where soma is null").fetchone() == (0,)
