from datetime import date

import polars as pl
import pytest

from portal import db, raw


@pytest.fixture(autouse=True)
def _esquema(conn, sql_dir):
    # a fixture `conn` desfaz tudo por rollback, entao o esquema e aplicado a cada teste
    db.migrate(conn, sql_dir)


def test_caminho_particionado_por_data():
    p = raw.caminho("tse_cdn", "consulta_cand_2026", date(2026, 11, 4))
    assert p.as_posix().endswith("raw/tse_cdn/consulta_cand_2026/dt_coleta=2026-11-04")


def test_gravar_registra_coleta_e_ler_devolve_o_mesmo(conn, tmp_raw):
    df = pl.DataFrame({"a": ["x", "y"], "b": ["1", "2"]})
    cid = raw.gravar(conn, "teste", "rec", "https://exemplo/r", df)
    assert cid > 0
    assert raw.ler("teste", "rec").equals(df)
    fonte, recurso, url, status, registros, caminho = conn.execute(
        "select fonte, recurso, url, status, registros, caminho_raw from coleta where id = %s", (cid,)
    ).fetchone()
    assert (fonte, recurso, url, status, registros) == ("teste", "rec", "https://exemplo/r", "ok", 2)
    assert (tmp_raw / "teste" / "rec").as_posix() in caminho


def test_gravar_duas_vezes_no_mesmo_dia_nao_duplica(conn, tmp_raw):
    df = pl.DataFrame({"a": ["x"]})
    raw.gravar(conn, "teste", "rec", "https://exemplo/r", df)
    raw.gravar(conn, "teste", "rec", "https://exemplo/r", df)
    assert raw.ler("teste", "rec").height == 1
    assert len(list(tmp_raw.rglob("*.parquet"))) == 1


def test_ler_sem_data_pega_a_coleta_mais_recente(conn, tmp_raw, congelar_data):
    congelar_data(date(2026, 11, 3)); raw.gravar(conn, "t", "r", "u", pl.DataFrame({"v": ["antigo"]}))
    congelar_data(date(2026, 11, 4)); raw.gravar(conn, "t", "r", "u", pl.DataFrame({"v": ["novo"]}))
    assert raw.ler("t", "r")["v"].to_list() == ["novo"]
    assert raw.ler("t", "r", date(2026, 11, 3))["v"].to_list() == ["antigo"]


def test_tudo_entra_como_texto(conn, tmp_raw):
    df = pl.DataFrame({"n": [1, 2], "d": [date(2026, 1, 1), None]})
    raw.gravar(conn, "t", "tipos", "u", df)
    lido = raw.ler("t", "tipos")
    assert lido.schema == {"n": pl.String, "d": pl.String}
    assert lido["n"].to_list() == ["1", "2"]


def test_falha_na_escrita_nao_registra_coleta(conn, tmp_raw):
    antes = conn.execute("select count(*) from coleta").fetchone()[0]
    with pytest.raises(Exception):
        raw.gravar(conn, "t", "r", "u", pl.DataFrame({"v": [object()]}, strict=False))
    assert conn.execute("select count(*) from coleta").fetchone()[0] == antes


def test_ler_sem_coleta_levanta_erro_claro(tmp_raw):
    with pytest.raises(FileNotFoundError):
        raw.ler("inexistente", "rec")
