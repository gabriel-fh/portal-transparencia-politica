import json
import socket
from datetime import date
from pathlib import Path

import polars as pl
import psycopg
import pytest

from portal import db, raw
from portal.http import Cliente
from portal.pipeline import load
from portal.sources import senado

FIXTURES = Path(__file__).resolve().parent / "fixtures"
# Contagem MEDIDA em /senador/lista/atual em 2026-11-05: 70 titulares e 11 suplentes em exercicio.
# Nao e "81 cadeiras": a lista traz quem esta em exercicio, e muda com licencas e vagas. Se a
# fixture for regravada e a contagem mudar, atualize esta constante e a data, nunca apare a fixture.
EM_EXERCICIO_MEDIDO = 81


@pytest.fixture
def banco(conn, sql_dir):
    """Banco de teste com todas as migracoes aplicadas."""
    db.migrate(conn, sql_dir)
    return conn


@pytest.fixture
def amostra_lista() -> bytes:
    return (FIXTURES / "senado_lista_atual.json").read_bytes()


@pytest.fixture
def amostra_mandatos() -> bytes:
    return (FIXTURES / "senado_mandatos_5672.json").read_bytes()


@pytest.fixture
def amostra_mandatos_suplente() -> bytes:
    """Resposta real de 6358: suplente com dois itens em Mandato, o primeiro um fantasma sem codigo."""
    return (FIXTURES / "senado_mandatos_6358.json").read_bytes()


def _gravar_lista(conn, amostra_lista, df=None):
    df = senado.parse_lista_atual(amostra_lista) if df is None else df
    return raw.gravar(conn, senado.FONTE, senado.RECURSO_SENADORES, senado.BASE + "/senador/lista/atual", df)


def _gravar_mandatos(conn, payload, codigo="5672", df=None):
    df = senado.parse_mandatos(payload) if df is None else df
    return raw.gravar(conn, senado.FONTE, f"mandatos_{codigo}", f"{senado.BASE}/senador/{codigo}/mandatos", df)


# ---------------------------------------------------------------- lista atual: parse e validacao

def test_desembrulha_o_envelope(amostra_lista):
    df = senado.parse_lista_atual(amostra_lista)
    assert {"CodigoParlamentar", "NomeCompletoParlamentar", "NomeParlamentar", "SexoParlamentar",
            "UfParlamentar", "SiglaPartidoParlamentar"} <= set(df.columns)
    assert df.height == EM_EXERCICIO_MEDIDO
    # um registro por parlamentar: nenhum codigo repetido
    assert df["CodigoParlamentar"].n_unique() == EM_EXERCICIO_MEDIDO
    assert df.filter(pl.col("CodigoParlamentar") == "5672")["NomeParlamentar"].to_list() == ["Alan Rick"]


def test_a_lista_atual_nao_traz_data_de_nascimento(amostra_lista):
    # medido em 2026-11-05: DataNascimento vive em /senador/{codigo} (DadosBasicosParlamentar),
    # nao na lista. O texto do plano supunha o contrario; este teste trava a medicao.
    df = senado.parse_lista_atual(amostra_lista)
    assert "DataNascimento" not in df.columns
    assert not any(c.startswith("DadosBasicos") for c in df.columns)


def test_nao_existe_cpf_no_senado(amostra_lista):
    df = senado.parse_lista_atual(amostra_lista)
    assert not any("CPF" in c.upper() for c in df.columns)


def test_acentos_preservados(amostra_lista):
    df = senado.parse_lista_atual(amostra_lista)
    assert any("ã" in n or "é" in n or "ç" in n for n in df["NomeCompletoParlamentar"].to_list())


def test_parlamentar_unico_vem_como_objeto_e_nao_lista():
    # a conversao XML para JSON do Senado colapsa lista de um item em objeto
    um = {"ListaParlamentarEmExercicio": {"Parlamentares": {"Parlamentar": {
        "IdentificacaoParlamentar": {"CodigoParlamentar": "1", "NomeParlamentar": "A"}}}}}
    assert senado.parse_lista_atual(json.dumps(um).encode()).height == 1


def test_envelope_de_erro_com_status_200_levanta_valueerror():
    erro = json.dumps({"detail": "Recurso de dados indisponivel.", "status": 503}).encode()
    with pytest.raises(ValueError, match="envelope"):
        senado.parse_lista_atual(erro)


def test_validar_recusa_colunas_faltando(amostra_lista):
    df = senado.parse_lista_atual(amostra_lista).drop("NomeCompletoParlamentar")
    with pytest.raises(ValueError, match="NomeCompletoParlamentar"):
        senado.validar_senadores(df)


def test_validar_recusa_captura_truncada(amostra_lista):
    df = senado.parse_lista_atual(amostra_lista).head(senado.MINIMO_SENADORES_PRODUCAO - 1)
    with pytest.raises(ValueError, match="implausivel"):
        senado.validar_senadores(df)


def test_validar_aceita_composicao_com_vaga_aberta(amostra_lista):
    # o piso e 70, nao 81: uma cadeira vaga ou licenciada sem suplente nao pode derrubar a coleta
    df = senado.parse_lista_atual(amostra_lista).head(senado.MINIMO_SENADORES_PRODUCAO)
    senado.validar_senadores(df)


def test_validar_recusa_codigo_repetido(amostra_lista):
    df = senado.parse_lista_atual(amostra_lista)
    df = pl.concat([df, df.head(1)])
    with pytest.raises(ValueError, match="repetido"):
        senado.validar_senadores(df)


def test_piso_de_producao_nao_e_calibrado_na_fixture():
    # o piso vem da fonte (composicao minima plausivel do Senado), nao do tamanho da amostra
    assert senado.MINIMO_SENADORES_PRODUCAO == 70
    assert senado.MINIMO_SENADORES_PRODUCAO < EM_EXERCICIO_MEDIDO


# ---------------------------------------------------------------- lista atual: coleta

def test_pede_json_explicitamente(banco, tmp_raw, servidor_falso, amostra_lista, monkeypatch):
    servidor_falso.responder("/senador/lista/atual", corpo=amostra_lista)
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado") as cliente:
        senado.coletar_senadores(banco, cliente)
    assert servidor_falso.ultimo_accept == "application/json"


def test_coletar_senadores_baixa_grava_e_registra(banco, tmp_raw, servidor_falso, amostra_lista, monkeypatch):
    servidor_falso.responder("/senador/lista/atual", corpo=amostra_lista)
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado") as cliente:
        cid = senado.coletar_senadores(banco, cliente)
    linha = banco.execute(
        "select fonte, recurso, status, registros, url from coleta where id = %s", (cid,)
    ).fetchone()
    assert linha == ("senado_api", "senadores_em_exercicio", "ok", EM_EXERCICIO_MEDIDO,
                     servidor_falso.url("/senador/lista/atual"))
    assert raw.ler("senado_api", "senadores_em_exercicio").height == EM_EXERCICIO_MEDIDO
    assert servidor_falso.chamadas("/senador/lista/atual") == 1


def test_coletar_envelope_de_erro_nao_deixa_coleta_ok(banco, tmp_raw, servidor_falso, monkeypatch):
    # corpo JSON de erro com status 200 faz parse, mas nao e a lista: nao pode virar `ok`
    erro = json.dumps({"ListaParlamentarEmExercicio": {"Parlamentares": {"Parlamentar": []}}}).encode()
    servidor_falso.responder("/senador/lista/atual", corpo=erro)
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado") as cliente:
        with pytest.raises(ValueError):
            senado.coletar_senadores(banco, cliente)
    assert banco.execute("select count(*) from coleta").fetchone()[0] == 0
    assert not (tmp_raw / "senado_api").exists()


def test_coletar_corpo_truncado_nao_deixa_coleta_ok(banco, tmp_raw, servidor_falso, amostra_lista, monkeypatch):
    d = json.loads(amostra_lista)
    d["ListaParlamentarEmExercicio"]["Parlamentares"]["Parlamentar"] = (
        d["ListaParlamentarEmExercicio"]["Parlamentares"]["Parlamentar"][:5])
    servidor_falso.responder("/senador/lista/atual", corpo=json.dumps(d).encode())
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado") as cliente:
        with pytest.raises(ValueError, match="implausivel"):
            senado.coletar_senadores(banco, cliente)
    assert banco.execute("select count(*) from coleta").fetchone()[0] == 0


def test_coletar_aceita_piso_menor_quando_pedido(banco, tmp_raw, servidor_falso, amostra_lista, monkeypatch):
    d = json.loads(amostra_lista)
    d["ListaParlamentarEmExercicio"]["Parlamentares"]["Parlamentar"] = (
        d["ListaParlamentarEmExercicio"]["Parlamentares"]["Parlamentar"][:5])
    servidor_falso.responder("/senador/lista/atual", corpo=json.dumps(d).encode())
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado") as cliente:
        cid = senado.coletar_senadores(banco, cliente, minimo_linhas=5)
    assert banco.execute("select registros from coleta where id = %s", (cid,)).fetchone()[0] == 5


# ---------------------------------------------------------------- lista atual: carga

def test_carga_usa_codigo_parlamentar_como_id_externo(banco, tmp_raw, amostra_lista):
    cid = _gravar_lista(banco, amostra_lista)
    assert load.carregar_senado_senadores(banco, cid) == EM_EXERCICIO_MEDIDO
    assert banco.execute(
        "select count(*) from pessoa_identificador where sistema = 'senado'"
    ).fetchone()[0] == EM_EXERCICIO_MEDIDO
    assert banco.execute(
        "select count(*) from pessoa_identificador where sistema = 'senado' and id_externo = '5672'"
    ).fetchone()[0] == 1


def test_carga_nao_faz_chamada_de_rede(banco, tmp_raw, amostra_lista, bloquear_rede):
    cid = _gravar_lista(banco, amostra_lista)
    assert load.carregar_senado_senadores(banco, cid) == EM_EXERCICIO_MEDIDO
    with pytest.raises(RuntimeError, match="rede bloqueada"):
        socket.socket()  # a fixture esta mesmo ativa


def test_carga_grava_os_campos_da_pessoa(banco, tmp_raw, amostra_lista):
    cid = _gravar_lista(banco, amostra_lista)
    load.carregar_senado_senadores(banco, cid)
    with banco.cursor(row_factory=psycopg.rows.dict_row) as c:
        c.execute(
            "select p.*, i.metodo, i.confianca, i.coleta_id as id_coleta from pessoa p "
            "join pessoa_identificador i on i.pessoa_id = p.id "
            "where i.sistema = 'senado' and i.id_externo = '5672'"
        )
        p = c.fetchone()
    assert p["nome_civil"] == "Alan Rick Miranda"
    assert p["nome_urna"] == "Alan Rick"
    assert p["sexo"] == "M"
    assert p["metodo"] == "fonte_direta" and float(p["confianca"]) == 1.0
    # nascimento e naturalidade nao estao na lista atual; cpf nunca existe no Senado
    assert p["nascimento"] is None and p["uf_nascimento"] is None and p["municipio_nasc"] is None
    assert p["cpf_hash"] is None and p["cpf_4"] is None
    assert p["coleta_id"] == cid and p["id_coleta"] == cid


def test_carga_mapeia_sexo_das_duas_formas(banco, tmp_raw, amostra_lista):
    cid = _gravar_lista(banco, amostra_lista)
    load.carregar_senado_senadores(banco, cid)
    sexos = dict(banco.execute("select sexo, count(*) from pessoa group by sexo").fetchall())
    assert set(sexos) == {"M", "F"}
    assert sum(sexos.values()) == EM_EXERCICIO_MEDIDO


def test_carga_duas_vezes_nao_duplica(banco, tmp_raw, amostra_lista):
    cid = _gravar_lista(banco, amostra_lista)
    assert load.carregar_senado_senadores(banco, cid) == EM_EXERCICIO_MEDIDO
    assert load.carregar_senado_senadores(banco, cid) == 0
    assert banco.execute("select count(*) from pessoa").fetchone()[0] == EM_EXERCICIO_MEDIDO
    assert banco.execute("select count(*) from pessoa_identificador").fetchone()[0] == EM_EXERCICIO_MEDIDO


def test_carga_rejeita_coleta_de_outro_recurso(banco, tmp_raw, amostra_lista):
    cid = raw.gravar(banco, "senado_api", "outro_recurso", "u", senado.parse_lista_atual(amostra_lista))
    with pytest.raises(LookupError):
        load.carregar_senado_senadores(banco, cid)
    with pytest.raises(LookupError):
        load.carregar_senado_senadores(banco, 999_999)


def test_carga_de_sexo_desconhecido_falha_alto_e_nao_grava_nada(banco, tmp_raw, amostra_lista):
    df = senado.parse_lista_atual(amostra_lista).with_columns(
        pl.when(pl.int_range(pl.len()) == 3).then(pl.lit("Nao informado")).otherwise(pl.col("SexoParlamentar"))
        .alias("SexoParlamentar"))
    codigo = df["CodigoParlamentar"][3]
    cid = _gravar_lista(banco, amostra_lista, df)
    with pytest.raises(ValueError, match=codigo):
        load.carregar_senado_senadores(banco, cid)
    assert banco.execute("select count(*) from pessoa").fetchone()[0] == 0


def test_carga_sem_nome_civil_falha_alto_e_nao_grava_nada(banco, tmp_raw, amostra_lista):
    df = senado.parse_lista_atual(amostra_lista).with_columns(
        pl.when(pl.int_range(pl.len()) == 7).then(pl.lit("  ")).otherwise(pl.col("NomeCompletoParlamentar"))
        .alias("NomeCompletoParlamentar"))
    codigo = df["CodigoParlamentar"][7]
    cid = _gravar_lista(banco, amostra_lista, df)
    with pytest.raises(ValueError, match=codigo):
        load.carregar_senado_senadores(banco, cid)
    assert banco.execute("select count(*) from pessoa").fetchone()[0] == 0
    assert banco.execute("select count(*) from pessoa_identificador").fetchone()[0] == 0


def test_carga_nao_mistura_camara_e_senado_com_o_mesmo_id(banco, tmp_raw, amostra_lista):
    # o mesmo id_externo numa outra fonte nao pode fazer o senador ser tratado como ja carregado
    cid0 = db.registrar_coleta(banco, "x", "y", "u", "p", "ok", 0, None)
    pid = banco.execute("insert into pessoa (nome_civil, coleta_id) values ('Outro', %s) returning id",
                        (cid0,)).fetchone()[0]
    banco.execute(
        "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, coleta_id) "
        "values (%s, 'camara', '5672', 1, 'fonte_direta', %s)", (pid, cid0))
    cid = _gravar_lista(banco, amostra_lista)
    assert load.carregar_senado_senadores(banco, cid) == EM_EXERCICIO_MEDIDO


# ---------------------------------------------------------------- mandatos: parse

def test_mandatos_desce_o_envelope_real(amostra_mandatos):
    df = senado.parse_mandatos(amostra_mandatos)
    assert df.height == 1
    linha = df.row(0, named=True)
    assert linha["CodigoParlamentar"] == "5672"
    assert linha["CodigoMandato"] == "596"
    assert linha["UfParlamentar"] == "AC"
    assert linha["NumeroLegislatura"] == "57"
    assert linha["DescricaoParticipacao"] == "Titular"
    # mandato de 8 anos: inicia na primeira legislatura e termina na segunda
    assert linha["DataInicio"] == "2023-02-01"
    assert linha["DataFim"] == "2031-01-31"


def test_mandatos_descarta_item_fantasma_sem_codigo_e_sem_exercicio(amostra_mandatos_suplente):
    # medido em 2026-11-05: 6358 vem com 2 itens; o primeiro nao tem CodigoMandato nem Exercicios
    # e repete o inicio do mandato real, o que colidiria na chave (pessoa, cargo, inicio)
    df = senado.parse_mandatos(amostra_mandatos_suplente)
    assert df["CodigoMandato"].to_list() == ["602"]
    assert df["DescricaoParticipacao"].to_list() == ["1º Suplente"]


def test_mandatos_item_sem_codigo_mas_com_exercicio_falha_alto():
    # so o fantasma medido e descartado; um mandato que exerceu e perdeu o codigo e corpo defeituoso
    corpo = {"MandatoParlamentar": {"Parlamentar": {"Codigo": "9", "Nome": "X", "Mandatos": {"Mandato": {
        "UfParlamentar": "SP", "DescricaoParticipacao": "Titular",
        "PrimeiraLegislaturaDoMandato": {"NumeroLegislatura": "57", "DataInicio": "2023-02-01", "DataFim": "2027-01-31"},
        "Exercicios": {"Exercicio": [{"CodigoExercicio": "1", "DataInicio": "2023-02-01"}]}}}}}}
    with pytest.raises(ValueError, match="CodigoMandato"):
        senado.parse_mandatos(json.dumps(corpo).encode())


def test_mandatos_unico_vem_como_objeto_e_so_com_primeira_legislatura():
    corpo = {"MandatoParlamentar": {"Parlamentar": {"Codigo": "9", "Nome": "X", "Mandatos": {"Mandato": {
        "CodigoMandato": "1", "UfParlamentar": "SP", "DescricaoParticipacao": "Titular",
        "PrimeiraLegislaturaDoMandato": {"NumeroLegislatura": "57", "DataInicio": "2023-02-01", "DataFim": "2027-01-31"},
        "Exercicios": {"Exercicio": {"CodigoExercicio": "1", "DataInicio": "2023-02-01"}}}}}}}
    df = senado.parse_mandatos(json.dumps(corpo).encode())
    assert df.row(0, named=True)["DataFim"] == "2027-01-31"


def test_mandatos_envelope_de_erro_levanta_valueerror():
    erro = json.dumps({"detail": "Recurso de dados indisponivel.", "status": 503}).encode()
    with pytest.raises(ValueError, match="envelope"):
        senado.parse_mandatos(erro)


# ---------------------------------------------------------------- mandatos: coleta

def test_coletar_mandatos_baixa_grava_e_registra(banco, tmp_raw, servidor_falso, amostra_mandatos, monkeypatch):
    servidor_falso.responder("/senador/5672/mandatos", corpo=amostra_mandatos)
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado") as cliente:
        cid = senado.coletar_mandatos(banco, cliente, "5672")
    linha = banco.execute(
        "select fonte, recurso, status, registros, url from coleta where id = %s", (cid,)
    ).fetchone()
    assert linha == ("senado_api", "mandatos_5672", "ok", 1, servidor_falso.url("/senador/5672/mandatos"))
    assert servidor_falso.ultimo_accept == "application/json"
    assert servidor_falso.chamadas("/senador/5672/mandatos") == 1


def test_coletar_mandatos_recusa_corpo_de_outro_senador(banco, tmp_raw, servidor_falso, amostra_mandatos, monkeypatch):
    # a resposta de 5672 servida no caminho de 6358: copia que nao e a pedida nao pode ficar `ok`
    servidor_falso.responder("/senador/6358/mandatos", corpo=amostra_mandatos)
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado") as cliente:
        with pytest.raises(ValueError, match="6358"):
            senado.coletar_mandatos(banco, cliente, "6358")
    assert banco.execute("select count(*) from coleta").fetchone()[0] == 0


def test_coletar_mandatos_sem_nenhum_mandato_nao_deixa_coleta_ok(banco, tmp_raw, servidor_falso, monkeypatch):
    vazio = {"MandatoParlamentar": {"Parlamentar": {"Codigo": "5672", "Nome": "X", "Mandatos": {"Mandato": []}}}}
    servidor_falso.responder("/senador/5672/mandatos", corpo=json.dumps(vazio).encode())
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado") as cliente:
        with pytest.raises(ValueError):
            senado.coletar_mandatos(banco, cliente, "5672")
    assert banco.execute("select count(*) from coleta").fetchone()[0] == 0


def test_coletar_mandatos_com_envelope_de_erro_nao_deixa_coleta_ok(banco, tmp_raw, servidor_falso, monkeypatch):
    erro = json.dumps({"detail": "Recurso de dados indisponivel.", "status": 503}).encode()
    servidor_falso.responder("/senador/5672/mandatos", corpo=erro)
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado") as cliente:
        with pytest.raises(ValueError):
            senado.coletar_mandatos(banco, cliente, "5672")
    assert banco.execute("select count(*) from coleta").fetchone()[0] == 0


# ---------------------------------------------------------------- mandatos: carga

def _pessoa_senado(conn, codigo, coleta_id=None):
    """Insere pessoa + identificador 'senado' sem passar pela carga da lista (isola a carga de mandatos)."""
    cid = coleta_id or db.registrar_coleta(conn, "x", "y", "u", "p", "ok", 0, None)
    pid = conn.execute("insert into pessoa (nome_civil, coleta_id) values ('Fulano', %s) returning id",
                       (cid,)).fetchone()[0]
    conn.execute(
        "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, coleta_id) "
        "values (%s, 'senado', %s, 1, 'fonte_direta', %s)", (pid, codigo, cid))
    return pid


def test_carga_de_mandatos_grava_os_campos(banco, tmp_raw, amostra_mandatos):
    pid = _pessoa_senado(banco, "5672")
    cid = _gravar_mandatos(banco, amostra_mandatos)
    assert load.carregar_senado_mandatos(banco, cid) == 1
    with banco.cursor(row_factory=psycopg.rows.dict_row) as c:
        c.execute("select * from mandato")
        linhas = c.fetchall()
    assert len(linhas) == 1
    m = linhas[0]
    assert m["pessoa_id"] == pid
    assert m["cargo"] == "senador"
    assert m["uf"] == "AC"
    assert m["legislatura"] == 57
    assert m["inicio"] == date(2023, 2, 1)
    assert m["fim"] == date(2031, 1, 31)
    assert m["condicao"] == "titular"
    assert m["coleta_id"] == cid


def test_carga_de_mandatos_mapeia_suplente(banco, tmp_raw, amostra_mandatos_suplente):
    _pessoa_senado(banco, "6358")
    cid = _gravar_mandatos(banco, amostra_mandatos_suplente, "6358")
    assert load.carregar_senado_mandatos(banco, cid) == 1  # o fantasma nao virou linha
    assert banco.execute("select condicao, inicio from mandato").fetchone() == ("suplente", date(2023, 2, 1))


def test_carga_de_mandatos_duas_vezes_nao_duplica(banco, tmp_raw, amostra_mandatos):
    # unico exercicio da chave unique nulls not distinct (pessoa_id, cargo, inicio) do projeto
    _pessoa_senado(banco, "5672")
    cid = _gravar_mandatos(banco, amostra_mandatos)
    load.carregar_senado_mandatos(banco, cid)
    load.carregar_senado_mandatos(banco, cid)
    assert banco.execute("select count(*) from mandato").fetchone()[0] == 1


def test_recarga_atualiza_o_mandato_existente(banco, tmp_raw, amostra_mandatos, congelar_data):
    _pessoa_senado(banco, "5672")
    congelar_data(date(2026, 11, 1))
    cid1 = _gravar_mandatos(banco, amostra_mandatos)
    load.carregar_senado_mandatos(banco, cid1)
    # a fonte passa a trazer um fim antecipado (renuncia): mesma chave, dado novo
    df = senado.parse_mandatos(amostra_mandatos).with_columns(pl.lit("2025-06-30").alias("DataFim"))
    congelar_data(date(2026, 11, 2))
    cid2 = _gravar_mandatos(banco, amostra_mandatos, df=df)
    load.carregar_senado_mandatos(banco, cid2)
    assert banco.execute("select count(*), min(fim), min(coleta_id) from mandato").fetchone() == (
        1, date(2025, 6, 30), cid2)


def test_carga_de_mandatos_sem_pessoa_falha_alto_e_nao_grava_nada(banco, tmp_raw, amostra_mandatos):
    # sem pessoa carregada, nada de linha orfa e nada de pular em silencio
    cid = _gravar_mandatos(banco, amostra_mandatos)
    with pytest.raises(ValueError, match="5672"):
        load.carregar_senado_mandatos(banco, cid)
    assert banco.execute("select count(*) from mandato").fetchone()[0] == 0


def test_carga_de_mandatos_ignora_identificador_de_outro_sistema(banco, tmp_raw, amostra_mandatos):
    # id 5672 no sistema 'camara' nao e o senador 5672
    cid0 = db.registrar_coleta(banco, "x", "y", "u", "p", "ok", 0, None)
    pid = banco.execute("insert into pessoa (nome_civil, coleta_id) values ('Outro', %s) returning id",
                        (cid0,)).fetchone()[0]
    banco.execute(
        "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, coleta_id) "
        "values (%s, 'camara', '5672', 1, 'fonte_direta', %s)", (pid, cid0))
    cid = _gravar_mandatos(banco, amostra_mandatos)
    with pytest.raises(ValueError, match="5672"):
        load.carregar_senado_mandatos(banco, cid)


def test_carga_de_mandatos_sem_data_de_inicio_falha_alto(banco, tmp_raw, amostra_mandatos):
    _pessoa_senado(banco, "5672")
    df = senado.parse_mandatos(amostra_mandatos).with_columns(pl.lit("").alias("DataInicio"))
    cid = _gravar_mandatos(banco, amostra_mandatos, df=df)
    with pytest.raises(ValueError, match="596"):
        load.carregar_senado_mandatos(banco, cid)
    assert banco.execute("select count(*) from mandato").fetchone()[0] == 0


def test_carga_de_mandatos_participacao_desconhecida_falha_alto(banco, tmp_raw, amostra_mandatos):
    _pessoa_senado(banco, "5672")
    df = senado.parse_mandatos(amostra_mandatos).with_columns(pl.lit("Honorario").alias("DescricaoParticipacao"))
    cid = _gravar_mandatos(banco, amostra_mandatos, df=df)
    with pytest.raises(ValueError, match="596"):
        load.carregar_senado_mandatos(banco, cid)
    assert banco.execute("select count(*) from mandato").fetchone()[0] == 0


def test_carga_de_mandatos_nao_faz_chamada_de_rede(banco, tmp_raw, amostra_mandatos, bloquear_rede):
    _pessoa_senado(banco, "5672")
    cid = _gravar_mandatos(banco, amostra_mandatos)
    assert load.carregar_senado_mandatos(banco, cid) == 1


def test_carga_de_mandatos_rejeita_coleta_de_outro_recurso(banco, tmp_raw, amostra_lista):
    cid = _gravar_lista(banco, amostra_lista)
    with pytest.raises(LookupError):
        load.carregar_senado_mandatos(banco, cid)
    with pytest.raises(LookupError):
        load.carregar_senado_mandatos(banco, 999_999)


def test_carga_de_senadores_rejeita_coleta_de_mandatos(banco, tmp_raw, amostra_mandatos):
    cid = _gravar_mandatos(banco, amostra_mandatos)
    with pytest.raises(LookupError):
        load.carregar_senado_senadores(banco, cid)


def test_mandato_so_vai_para_a_pessoa_do_sistema_senado_quando_o_id_colide(banco, tmp_raw, amostra_mandatos):
    # deputado da Camara com o mesmo id_externo '5672': o mandato de senador nao pode ir para ele
    cid0 = db.registrar_coleta(banco, "x", "y", "u", "p", "ok", 0, None)
    outro = banco.execute("insert into pessoa (nome_civil, coleta_id) values ('Deputado', %s) returning id",
                          (cid0,)).fetchone()[0]
    banco.execute(
        "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, coleta_id) "
        "values (%s, 'camara', '5672', 1, 'fonte_direta', %s)", (outro, cid0))
    senador = _pessoa_senado(banco, "5672")
    cid = _gravar_mandatos(banco, amostra_mandatos)
    assert load.carregar_senado_mandatos(banco, cid) == 1
    assert banco.execute("select pessoa_id from mandato").fetchall() == [(senador,)]
