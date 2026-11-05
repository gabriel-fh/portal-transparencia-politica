import socket
from datetime import date

import polars as pl
import psycopg
import pytest

from portal import db, raw
from portal.http import Cliente
from portal.pipeline import load
from portal.sources import camara


@pytest.fixture
def banco(conn, sql_dir):
    """Banco de teste com todas as migracoes aplicadas."""
    db.migrate(conn, sql_dir)
    return conn


def _gravar_amostra(conn, amostra_camara):
    return raw.gravar(conn, "camara_arquivos", "deputados", camara.URL_DEPUTADOS,
                      camara.parse_deputados(amostra_camara))


def test_parse_da_amostra_real(amostra_camara):
    df = camara.parse_deputados(amostra_camara)
    assert {"nome", "nomeCivil", "dataNascimento", "ufNascimento"} <= set(df.columns)
    assert df.height == 50


def test_parse_remove_bom_e_mantem_tudo_como_texto(amostra_camara):
    df = camara.parse_deputados(amostra_camara)
    # sem utf-8-sig a primeira coluna viria como "﻿uri"
    assert df.columns[0] == "uri"
    assert set(df.schema.values()) == {pl.String}
    # acentos preservados (decodificacao correta)
    assert "Cuiabá" in df["municipioNascimento"].to_list()


def test_coluna_cpf_vem_vazia_e_isso_e_esperado(amostra_camara):
    # medido em 2026-11-04: 0 de 7889 registros tem cpf preenchido
    df = camara.parse_deputados(amostra_camara)
    assert df["cpf"].str.strip_chars().eq("").all()


def test_coletar_deputados_baixa_grava_e_registra(banco, tmp_raw, servidor_falso, amostra_camara, monkeypatch):
    # a Camara serve este CSV como application/octet-stream (medido em 2026-11-04)
    servidor_falso.responder("/deputados.csv", tipo="application/octet-stream", corpo=amostra_camara)
    monkeypatch.setattr(camara, "URL_DEPUTADOS", servidor_falso.url("/deputados.csv"))
    with Cliente("camara_arquivos") as cliente:
        cid = camara.coletar_deputados(banco, cliente, minimo_linhas=50)  # amostra de 50 linhas
    linha = banco.execute(
        "select fonte, recurso, status, registros, url from coleta where id = %s", (cid,)
    ).fetchone()
    assert linha == ("camara_arquivos", "deputados", "ok", 50, servidor_falso.url("/deputados.csv"))
    assert raw.ler("camara_arquivos", "deputados").height == 50
    assert servidor_falso.chamadas("/deputados.csv") == 1


def test_carregar_nao_faz_chamada_de_rede(banco, tmp_raw, amostra_camara, bloquear_rede):
    cid = _gravar_amostra(banco, amostra_camara)
    assert load.carregar_camara_deputados(banco, cid) == 50


def test_bloquear_rede_realmente_bloqueia(bloquear_rede):
    # garante que o teste acima prova algo: com a fixture ativa, abrir socket falha
    with pytest.raises(RuntimeError, match="rede bloqueada"):
        socket.socket()
    with pytest.raises(RuntimeError, match="rede bloqueada"):
        socket.create_connection(("127.0.0.1", 9))


def test_todo_registro_tem_coleta_id(banco, tmp_raw, amostra_camara):
    # uma coleta anterior consome o primeiro id: o id da carga nao pode ser "1" por acaso
    db.registrar_coleta(banco, "outra_fonte", "outro", "u", "p", "ok", 0, None)
    cid = _gravar_amostra(banco, amostra_camara)
    outra = db.registrar_coleta(banco, "camara_arquivos", "outro_recurso", "u", "p", "ok", 0, None)
    assert len({cid, outra}) == 2 and cid != 1
    load.carregar_camara_deputados(banco, cid)
    for tabela in ("pessoa", "pessoa_identificador"):
        total = banco.execute(f"select count(*) from {tabela}").fetchone()[0]
        da_coleta = banco.execute(f"select count(*) from {tabela} where coleta_id = %s", (cid,)).fetchone()[0]
        assert total == 50, tabela  # sem isto, "nenhuma linha errada" seria verdade com zero linhas
        assert da_coleta == total, tabela


def test_carregar_grava_os_campos_da_pessoa(banco, tmp_raw, amostra_camara):
    cid = _gravar_amostra(banco, amostra_camara)
    load.carregar_camara_deputados(banco, cid)
    with banco.cursor(row_factory=psycopg.rows.dict_row) as c:
        c.execute(
            "select p.*, i.id_externo, i.metodo, i.confianca, i.sistema from pessoa p "
            "join pessoa_identificador i on i.pessoa_id = p.id where i.id_externo = '220593'"
        )
        p = c.fetchone()
    assert p["nome_civil"] == "ABILIO JACQUES BRUNINI MOUMER"
    assert p["nome_urna"] == "Abilio Brunini"
    assert p["nascimento"] == date(1984, 1, 31)
    assert p["uf_nascimento"] == "MT"
    assert p["municipio_nasc"] == "Cuiabá"
    assert p["sexo"] == "M"
    assert p["sistema"] == "camara"
    assert p["metodo"] == "fonte_direta"
    assert float(p["confianca"]) == 1.0
    # a fonte nao traz CPF: nada de hash nem de ultimos digitos inventados
    assert p["cpf_hash"] is None and p["cpf_4"] is None


def test_data_ou_uf_ausente_vira_nulo_e_nao_texto_vazio(banco, tmp_raw, amostra_camara):
    # as 50 primeiras linhas reais tem todas data e UF; a fonte completa deixa 11,2% sem data
    # (medido em 2026-11-04). Esvazia algumas linhas da amostra para o caso existir de fato.
    df = camara.parse_deputados(amostra_camara)
    df = df.with_columns(
        pl.when(pl.int_range(pl.len()) < 5).then(pl.lit("")).otherwise(pl.col("dataNascimento")).alias("dataNascimento"),
        pl.when(pl.int_range(pl.len()) < 3).then(pl.lit("")).otherwise(pl.col("ufNascimento")).alias("ufNascimento"),
    )
    sem_data, sem_uf = 5, 3
    assert df.filter(pl.col("dataNascimento") == "").height == sem_data
    assert df.filter(pl.col("ufNascimento") == "").height == sem_uf
    cid = raw.gravar(banco, "camara_arquivos", "deputados", camara.URL_DEPUTADOS, df)
    load.carregar_camara_deputados(banco, cid)
    assert banco.execute("select count(*) from pessoa where nascimento is null").fetchone()[0] == sem_data
    assert banco.execute("select count(*) from pessoa where uf_nascimento is null").fetchone()[0] == sem_uf
    assert banco.execute("select count(*) from pessoa where uf_nascimento = ''").fetchone()[0] == 0


def test_carregar_duas_vezes_nao_duplica(banco, tmp_raw, amostra_camara):
    cid = _gravar_amostra(banco, amostra_camara)
    assert load.carregar_camara_deputados(banco, cid) == 50
    assert load.carregar_camara_deputados(banco, cid) == 0
    assert banco.execute("select count(*) from pessoa").fetchone()[0] == 50
    assert banco.execute("select count(*) from pessoa_identificador").fetchone()[0] == 50


def test_carregar_le_a_coleta_pedida_e_nao_a_mais_recente(banco, tmp_raw, amostra_camara, congelar_data):
    df = camara.parse_deputados(amostra_camara)
    congelar_data(date(2026, 11, 1))
    antiga = raw.gravar(banco, "camara_arquivos", "deputados", camara.URL_DEPUTADOS, df)
    congelar_data(date(2026, 11, 2))
    raw.gravar(banco, "camara_arquivos", "deputados", camara.URL_DEPUTADOS, df.head(10))
    assert load.carregar_camara_deputados(banco, antiga) == 50


def test_coleta_inexistente_falha_alto(banco, tmp_raw):
    with pytest.raises(LookupError):
        load.carregar_camara_deputados(banco, 999_999)


def test_schema_do_nucleo(banco):
    # toda tabela de fato carrega coleta_id NOT NULL
    for tabela in ("pessoa", "pessoa_alias", "pessoa_identificador", "mandato", "candidatura", "filiacao"):
        nulavel = banco.execute(
            "select is_nullable from information_schema.columns "
            "where table_name = %s and column_name = 'coleta_id'", (tabela,)
        ).fetchone()
        assert nulavel == ("NO",), tabela
    # CPF so como hash e ultimos 4 digitos, nunca inteiro
    colunas = {r[0] for r in banco.execute(
        "select column_name from information_schema.columns where table_name = 'pessoa'")}
    assert {"cpf_hash", "cpf_4"} <= colunas and "cpf" not in colunas
    # candidatura.pessoa_id fica nulavel ate a resolucao de identidade
    assert banco.execute(
        "select is_nullable from information_schema.columns "
        "where table_name = 'candidatura' and column_name = 'pessoa_id'").fetchone() == ("YES",)


def test_candidatura_tem_chave_natural_ano_e_sq_candidato(banco):
    cid = db.registrar_coleta(banco, "x", "y", "u", "p", "ok", 0, None)
    sql = "insert into candidatura (ano, cargo, sq_candidato, coleta_id) values (2022, 'x', '1', %s)"
    banco.execute(sql, (cid,))
    with pytest.raises(psycopg.errors.UniqueViolation):
        with banco.transaction():
            banco.execute(sql, (cid,))


def test_nome_civil_ausente_falha_alto_e_nao_grava_nada(banco, tmp_raw, amostra_camara):
    # sem fallback para o nome de urna: o identity compara nome_civil com nomes civis do TSE
    df = camara.parse_deputados(amostra_camara)
    id_alvo = df["uri"][7].rsplit("/", 1)[1]
    df = df.with_columns(
        pl.when(pl.int_range(pl.len()) == 7).then(pl.lit("  ")).otherwise(pl.col("nomeCivil")).alias("nomeCivil")
    )
    cid = raw.gravar(banco, "camara_arquivos", "deputados", camara.URL_DEPUTADOS, df)
    with pytest.raises(ValueError, match=id_alvo):
        load.carregar_camara_deputados(banco, cid)
    assert banco.execute("select count(*) from pessoa").fetchone()[0] == 0
    assert banco.execute("select count(*) from pessoa_identificador").fetchone()[0] == 0


def test_coletar_corpo_de_erro_como_octet_stream_nao_deixa_coleta_ok(
        banco, tmp_raw, servidor_falso, monkeypatch):
    # octet-stream e tipo guarda-chuva: pagina de erro de CDN passa pelo content-type
    servidor_falso.responder("/deputados.csv", tipo="application/octet-stream",
                             corpo=b"<html><body>Service Unavailable</body></html>")
    monkeypatch.setattr(camara, "URL_DEPUTADOS", servidor_falso.url("/deputados.csv"))
    with Cliente("camara_arquivos") as cliente:
        with pytest.raises(ValueError):
            camara.coletar_deputados(banco, cliente)
    assert banco.execute("select count(*) from coleta where status = 'ok'").fetchone()[0] == 0
    assert banco.execute("select count(*) from coleta").fetchone()[0] == 0
    assert not (tmp_raw / "camara_arquivos").exists()


def test_coletar_corpo_truncado_nao_deixa_coleta_ok(banco, tmp_raw, servidor_falso, amostra_camara, monkeypatch):
    # cabecalho certo, mas so 3 linhas: captura truncada, nao um cadastro plausivel
    truncado = b"\n".join(amostra_camara.splitlines()[:4])
    servidor_falso.responder("/deputados.csv", tipo="application/octet-stream", corpo=truncado)
    monkeypatch.setattr(camara, "URL_DEPUTADOS", servidor_falso.url("/deputados.csv"))
    with Cliente("camara_arquivos") as cliente:
        with pytest.raises(ValueError, match="linhas"):
            camara.coletar_deputados(banco, cliente, minimo_linhas=50)
    assert banco.execute("select count(*) from coleta").fetchone()[0] == 0


def test_candidatura_chave_natural_inclui_turno(banco):
    cid = db.registrar_coleta(banco, "x", "y", "u", "p", "ok", 0, None)
    ins = "insert into candidatura (ano, turno, cargo, sq_candidato, coleta_id) values (2026, %s, 'GOVERNADOR', '9', %s)"
    banco.execute(ins, (1, cid))
    banco.execute(ins, (2, cid))  # mesmo SQ no segundo turno: legitimo (medido no TSE 2026)
    with pytest.raises(psycopg.errors.UniqueViolation):
        with banco.transaction():
            banco.execute(ins, (2, cid))
    # turno nulo tambem nao pode duplicar
    ins_nulo = "insert into candidatura (ano, cargo, sq_candidato, coleta_id) values (2026, 'X', '8', %s)"
    banco.execute(ins_nulo, (cid,))
    with pytest.raises(psycopg.errors.UniqueViolation):
        with banco.transaction():
            banco.execute(ins_nulo, (cid,))


def _pessoa(banco):
    cid = db.registrar_coleta(banco, "x", "y", "u", "p", "ok", 0, None)
    pid = banco.execute(
        "insert into pessoa (nome_civil, coleta_id) values ('A', %s) returning id", (cid,)).fetchone()[0]
    return pid, cid


def test_mandato_repetido_e_recusado_e_inicio_nulo_nem_entra(banco):
    pid, cid = _pessoa(banco)
    mandato = "insert into mandato (pessoa_id, cargo, inicio, coleta_id) values (%s, 'deputado_federal', %s, %s)"
    banco.execute(mandato, (pid, date(2023, 2, 1), cid))
    with pytest.raises(psycopg.errors.UniqueViolation):
        with banco.transaction():
            banco.execute(mandato, (pid, date(2023, 2, 1), cid))
    banco.execute(mandato, (pid, date(2027, 2, 1), cid))  # inicio diferente e outro mandato
    # mandato.inicio e NOT NULL: o NULL nunca chega a chave (nulls not distinct ali e defensivo)
    with pytest.raises(psycopg.errors.NotNullViolation):
        with banco.transaction():
            banco.execute(mandato, (pid, None, cid))


def test_filiacao_repetida_e_recusada_mesmo_com_inicio_nulo(banco):
    pid, cid = _pessoa(banco)
    filiacao = "insert into filiacao (pessoa_id, partido, inicio, coleta_id) values (%s, 'XYZ', %s, %s)"
    banco.execute(filiacao, (pid, None, cid))
    with pytest.raises(psycopg.errors.UniqueViolation):  # NULLS NOT DISTINCT: NULL conta como igual
        with banco.transaction():
            banco.execute(filiacao, (pid, None, cid))
    banco.execute(filiacao, (pid, date(2020, 1, 1), cid))  # inicio diferente e outro registro


def test_confianca_fora_de_0_a_1_e_recusada(banco):
    cid = db.registrar_coleta(banco, "x", "y", "u", "p", "ok", 0, None)
    pid = banco.execute(
        "insert into pessoa (nome_civil, coleta_id) values ('A', %s) returning id", (cid,)).fetchone()[0]
    ins = "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, coleta_id) "           "values (%s, 'camara', %s, %s, 'humano', %s)"
    banco.execute(ins, (pid, "1", 1, cid))
    banco.execute(ins, (pid, "2", 0, cid))
    for i, valor in enumerate((1.5, -0.1)):
        with pytest.raises(psycopg.errors.CheckViolation):
            with banco.transaction():
                banco.execute(ins, (pid, f"x{i}", valor, cid))


def test_piso_de_producao_rejeita_corpo_de_50_linhas(banco, tmp_raw, servidor_falso, amostra_camara, monkeypatch):
    # 50 linhas e 0,6% dos 7889 reais: com o piso padrao isso e captura truncada, nao cadastro
    df = camara.parse_deputados(amostra_camara)
    assert df.height == 50
    with pytest.raises(ValueError, match="linhas"):
        camara.validar_deputados(df)
    # e o caminho de producao (coletar_deputados sem piso explicito) tambem recusa e nao registra
    servidor_falso.responder("/deputados.csv", tipo="application/octet-stream", corpo=amostra_camara)
    monkeypatch.setattr(camara, "URL_DEPUTADOS", servidor_falso.url("/deputados.csv"))
    with Cliente("camara_arquivos") as cliente:
        with pytest.raises(ValueError, match="linhas"):
            camara.coletar_deputados(banco, cliente)
    assert banco.execute("select count(*) from coleta").fetchone()[0] == 0


def test_piso_de_producao_aceita_cadastro_do_tamanho_real(amostra_camara):
    df = camara.parse_deputados(amostra_camara)
    grande = pl.concat([df] * 158)  # 7900 linhas, perto das 7889 medidas
    camara.validar_deputados(grande)
    assert camara.MINIMO_LINHAS_PRODUCAO == 7000
