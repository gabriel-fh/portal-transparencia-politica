from datetime import UTC, date, datetime, timedelta
from pathlib import Path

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
    assert Path(caminho).is_file()
    assert Path(caminho).parent.parent == tmp_raw / "teste" / "rec"


@pytest.mark.parametrize("status", ["ok", "parcial"])
def test_gravar_repassa_o_status_para_a_coleta(conn, tmp_raw, status):
    cid = raw.gravar(conn, "teste", "rec_status", "u", pl.DataFrame({"a": ["x"]}), status=status)
    assert conn.execute("select status from coleta where id = %s", (cid,)).fetchone() == (status,)


def test_gravar_sem_status_registra_ok(conn, tmp_raw):
    cid = raw.gravar(conn, "teste", "rec_padrao", "u", pl.DataFrame({"a": ["x"]}))
    assert conn.execute("select status from coleta where id = %s", (cid,)).fetchone() == ("ok",)


def test_gravar_duas_vezes_no_mesmo_dia_nao_duplica(conn, tmp_raw):
    df = pl.DataFrame({"a": ["x"]})
    raw.gravar(conn, "teste", "rec", "https://exemplo/r", df)
    raw.gravar(conn, "teste", "rec", "https://exemplo/r", df)
    assert raw.ler("teste", "rec").height == 1
    assert len(list(tmp_raw.rglob("*.parquet"))) == 1


def test_recoletar_no_mesmo_dia_mantem_uma_linha_e_o_mesmo_id(conn, tmp_raw):
    primeiro = raw.gravar(conn, "teste", "rec", "https://exemplo/antiga", pl.DataFrame({"a": ["x"]}))
    segundo = raw.gravar(
        conn, "teste", "rec", "https://exemplo/nova", pl.DataFrame({"a": ["x", "y", "z"]}), date(2026, 1, 2)
    )
    assert segundo == primeiro
    linhas = conn.execute(
        "select url, registros, dt_fato from coleta where fonte = 'teste' and recurso = 'rec'"
    ).fetchall()
    assert linhas == [("https://exemplo/nova", 3, date(2026, 1, 2))]
    assert raw.ler("teste", "rec")["a"].to_list() == ["x", "y", "z"]


def test_coletas_de_dias_diferentes_tem_linhas_e_ids_diferentes(conn, tmp_raw, congelar_data):
    congelar_data(date(2026, 11, 3)); a = raw.gravar(conn, "t", "r", "u", pl.DataFrame({"v": ["1"]}))
    congelar_data(date(2026, 11, 4)); b = raw.gravar(conn, "t", "r", "u", pl.DataFrame({"v": ["2"]}))
    assert a != b
    dias = conn.execute(
        "select (dt_coleta at time zone 'UTC')::date from coleta where fonte = 't' order by 1"
    ).fetchall()
    assert dias == [(date(2026, 11, 3),), (date(2026, 11, 4),)]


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
    assert not list(tmp_raw.rglob("*.parquet*"))  # nem Parquet nem temporario sobra


def test_ler_sem_coleta_levanta_erro_claro(tmp_raw):
    with pytest.raises(FileNotFoundError):
        raw.ler("inexistente", "rec")


def test_dt_coleta_e_o_instante_real_e_o_dia_utc_bate_com_a_particao(conn, tmp_raw):
    antes = datetime.now(UTC)
    cid = raw.gravar(conn, "t", "inst", "u", pl.DataFrame({"v": ["1"]}))
    depois = datetime.now(UTC)
    gravado, dia_utc = conn.execute(
        "select dt_coleta, (dt_coleta at time zone 'UTC')::date from coleta where id = %s", (cid,)
    ).fetchone()
    # metade 1: o instante e o real (sem deslocar o dia), e nao apenas o dia que bate
    assert antes - timedelta(seconds=1) <= gravado <= depois + timedelta(seconds=1)
    # metade 2: o dia UTC do instante e o da particao em disco
    particao = next((tmp_raw / "t" / "inst").glob("dt_coleta=*")).name
    assert particao == f"dt_coleta={dia_utc.isoformat()}"


def test_particao_e_dia_utc_com_relogio_congelado_em_outro_dia_local(conn, tmp_raw, monkeypatch):
    # 02:00Z do dia 5 e 23:00 do dia 4 em Brasilia: o dia local difere do UTC, em qualquer hora/maquina
    instante = datetime(2026, 11, 5, 2, 0, tzinfo=UTC)
    monkeypatch.setattr(raw, "agora", lambda: instante)
    cid = raw.gravar(conn, "t", "utc", "u", pl.DataFrame({"v": ["1"]}))
    gravado, dia_utc = conn.execute(
        "select dt_coleta, (dt_coleta at time zone 'UTC')::date from coleta where id = %s", (cid,)
    ).fetchone()
    assert gravado == instante
    assert dia_utc == date(2026, 11, 5)
    assert [p.name for p in (tmp_raw / "t" / "utc").iterdir()] == ["dt_coleta=2026-11-05"]


@pytest.fixture
def escrita_quebrada(monkeypatch):
    """Faz `write_parquet` gravar bytes parciais no arquivo e falhar, ja com o temporario existindo."""
    def quebrar(self, arquivo, *args, **kwargs):
        Path(arquivo).write_bytes(b"PAR1 pela metade")
        raise OSError("disco cheio")

    monkeypatch.setattr(pl.DataFrame, "write_parquet", quebrar)


def test_falha_durante_a_escrita_nao_deixa_rastro_nem_linha(conn, tmp_raw, escrita_quebrada):
    antes = conn.execute("select count(*) from coleta").fetchone()[0]
    with pytest.raises(OSError):
        raw.gravar(conn, "t", "meio", "u", pl.DataFrame({"v": ["1"]}))
    assert conn.execute("select count(*) from coleta").fetchone()[0] == antes
    assert not [p for p in tmp_raw.rglob("*") if p.is_file()]  # nem dados.parquet nem temporario


def test_falha_na_recoleta_preserva_o_parquet_anterior(conn, tmp_raw, monkeypatch):
    raw.gravar(conn, "t", "bom", "u", pl.DataFrame({"v": ["bom"]}))
    arquivo = next(tmp_raw.rglob("dados.parquet"))
    bytes_antes = arquivo.read_bytes()
    linha_antes = conn.execute("select id, url, registros from coleta where recurso = 'bom'").fetchall()

    def quebrar(self, destino, *args, **kwargs):
        Path(destino).write_bytes(b"PAR1 pela metade")
        raise OSError("disco cheio")

    with monkeypatch.context() as m:
        m.setattr(pl.DataFrame, "write_parquet", quebrar)
        with pytest.raises(OSError):
            raw.gravar(conn, "t", "bom", "outra", pl.DataFrame({"v": ["novo", "novo2"]}))

    assert arquivo.read_bytes() == bytes_antes
    assert raw.ler("t", "bom")["v"].to_list() == ["bom"]
    assert sorted(p.name for p in arquivo.parent.iterdir()) == ["dados.parquet"]
    assert conn.execute("select id, url, registros from coleta where recurso = 'bom'").fetchall() == linha_antes


def test_registrar_coleta_rejeita_datetime_sem_fuso(conn):
    with pytest.raises(ValueError, match="fuso"):
        db.registrar_coleta(conn, "t", "r", "u", "c", "ok", 1, None, datetime(2026, 11, 4, 12, 0))


def test_gravar_recusa_status_erro_e_nao_toca_o_parquet_do_dia(conn, tmp_raw):
    # Ruling 63: `erro` = nenhum corpo chegou; gravar um DataFrame contradiz isso e sobrescreveria,
    # no disco, a copia boa que a guarda do banco preservou na linha `ok`
    bom = pl.DataFrame({"a": ["bom1", "bom2"]})
    cid = raw.gravar(conn, "teste", "rec_erro", "u", bom)
    arquivo = Path(conn.execute("select caminho_raw from coleta where id = %s", (cid,)).fetchone()[0])
    bytes_antes = arquivo.read_bytes()
    with pytest.raises(ValueError, match="erro"):
        raw.gravar(conn, "teste", "rec_erro", "u", pl.DataFrame({"a": ["lixo"]}), status="erro")
    assert arquivo.read_bytes() == bytes_antes
    assert pl.read_parquet(arquivo)["a"].to_list() == ["bom1", "bom2"]
    assert conn.execute("select id, status, registros from coleta").fetchall() == [(cid, "ok", 2)]
    assert len(list(tmp_raw.rglob("*.tmp"))) == 0


def test_gravar_status_erro_sem_copia_previa_tambem_levanta_e_nao_cria_arquivo(conn, tmp_raw):
    with pytest.raises(ValueError, match="erro"):
        raw.gravar(conn, "teste", "rec_novo", "u", pl.DataFrame({"a": ["x"]}), status="erro")
    assert not tmp_raw.exists() or not list(tmp_raw.rglob("*.parquet"))
    assert conn.execute("select count(*) from coleta").fetchone()[0] == 0
