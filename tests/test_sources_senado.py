import json
import socket
from datetime import date
from pathlib import Path

import polars as pl
import psycopg
import pytest

from portal import db, raw
from portal.http import Cliente, FonteIndisponivel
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
    # contrato de decodificacao sobre os 81: o que o parse devolve e exatamente o que o JSON diz
    itens = json.loads(amostra_lista)["ListaParlamentarEmExercicio"]["Parlamentares"]["Parlamentar"]
    esperado = {i["IdentificacaoParlamentar"]["CodigoParlamentar"]: i["IdentificacaoParlamentar"]["NomeCompletoParlamentar"]
                for i in itens}
    assert len(esperado) == EM_EXERCICIO_MEDIDO
    assert dict(zip(df["CodigoParlamentar"], df["NomeCompletoParlamentar"])) == esperado
    assert any(not n.isascii() for n in esperado.values())  # a fixture de fato tem acentos


def test_parlamentar_unico_vem_como_objeto_e_nao_lista():
    # a conversao XML para JSON do Senado colapsa lista de um item em objeto
    um = {"ListaParlamentarEmExercicio": {"Parlamentares": {"Parlamentar": {
        "IdentificacaoParlamentar": {"CodigoParlamentar": "1", "NomeParlamentar": "A"}}}}}
    assert senado.parse_lista_atual(json.dumps(um).encode()).height == 1


def test_item_sem_identificacao_levanta_valueerror_e_nao_keyerror():
    # o orquestrador separa FonteIndisponivel de corpo defeituoso; KeyError escaparia e derrubaria a rodada
    corpo = {"ListaParlamentarEmExercicio": {"Parlamentares": {"Parlamentar": [{"Mandato": {}}]}}}
    with pytest.raises(ValueError, match="IdentificacaoParlamentar"):
        senado.parse_lista_atual(json.dumps(corpo).encode())


def test_envelope_de_erro_com_status_200_levanta_valueerror():
    erro = json.dumps({"detail": "Recurso de dados indisponivel.", "status": 503}).encode()
    with pytest.raises(ValueError, match="envelope"):
        senado.parse_lista_atual(erro)


def test_validar_recusa_colunas_faltando(amostra_lista):
    df = senado.parse_lista_atual(amostra_lista).drop("NomeCompletoParlamentar")
    with pytest.raises(ValueError, match="NomeCompletoParlamentar"):
        senado.validar_senadores(df)


def test_validar_recusa_captura_truncada(amostra_lista):
    df = senado.parse_lista_atual(amostra_lista).head(69)  # literal: o piso real e 70, nao a constante do modulo
    with pytest.raises(ValueError, match="implausivel"):
        senado.validar_senadores(df)


def test_validar_aceita_composicao_com_vaga_aberta(amostra_lista):
    # o piso e 70, nao 81: uma cadeira vaga ou licenciada sem suplente nao pode derrubar a coleta
    df = senado.parse_lista_atual(amostra_lista).head(70)  # literal, pelo mesmo motivo
    senado.validar_senadores(df)


def test_validar_recusa_codigo_repetido(amostra_lista):
    df = senado.parse_lista_atual(amostra_lista)
    df = pl.concat([df, df.head(1)])
    with pytest.raises(ValueError, match="repetido"):
        senado.validar_senadores(df)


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


def test_coletar_envelope_de_erro_com_status_200_nao_deixa_coleta_ok(banco, tmp_raw, servidor_falso, monkeypatch):
    erro = json.dumps({"detail": "Recurso de dados indisponivel.", "status": 503}).encode()
    servidor_falso.responder("/senador/lista/atual", corpo=erro)
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado") as cliente:
        with pytest.raises(ValueError, match="envelope"):
            senado.coletar_senadores(banco, cliente)
    assert banco.execute("select count(*) from coleta").fetchone()[0] == 0
    assert not (tmp_raw / "senado_api").exists()


def test_coletar_lista_vazia_nao_deixa_coleta_ok(banco, tmp_raw, servidor_falso, monkeypatch):
    # envelope bem formado com lista vazia: o parse devolve DataFrame sem colunas, entao quem recusa e o
    # check de colunas faltando (o piso de 70 e exercitado pelo teste de corpo truncado, com 5 itens)
    erro = json.dumps({"ListaParlamentarEmExercicio": {"Parlamentares": {"Parlamentar": []}}}).encode()
    servidor_falso.responder("/senador/lista/atual", corpo=erro)
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado") as cliente:
        with pytest.raises(ValueError, match="faltam colunas"):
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
        with pytest.raises(ValueError, match="nenhum mandato"):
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
    with pytest.raises(RuntimeError, match="rede bloqueada"):
        socket.socket()  # a fixture esta mesmo ativa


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


# ---------------------------------------------------------------- camada bruta e copia inteira (Ruling 54)

def test_mandatos_bruto_preserva_exercicios_como_json(amostra_mandatos_suplente):
    df = senado.parse_mandatos(amostra_mandatos_suplente)
    exercicios = json.loads(df["Exercicios"][0])["Exercicio"]
    # 6358 serviu em tres exercicios: e isso que apertaria a janela de 8 anos na Tarefa 9
    assert [e["DataInicio"] for e in exercicios] == ["2026-10-06", "2024-02-21", "2023-02-02"]
    assert json.loads(df["Titular"][0])["CodigoParlamentar"] == "4605"
    assert json.loads(df["Partidos"][0])["Partido"][0]["Sigla"] == "PSB"
    # escalares continuam como texto simples, nao como JSON
    assert df["UfParlamentar"][0] == "MA"


def test_mandatos_campo_novo_da_fonte_passa_para_o_bruto_e_nao_derruba(amostra_mandatos):
    d = json.loads(amostra_mandatos)
    d["MandatoParlamentar"]["Parlamentar"]["Mandatos"]["Mandato"][0]["CampoNovoDaFonte"] = "x"
    df = senado.parse_mandatos(json.dumps(d).encode())
    assert df["CampoNovoDaFonte"].to_list() == ["x"]
    senado.validar_mandatos(df, "5672")


def _mandatos_sem(amostra_mandatos, *campos, legislatura=None):
    """Payload real de 5672 com campos removidos do Mandato (ou de uma das legislaturas)."""
    d = json.loads(amostra_mandatos)
    m = d["MandatoParlamentar"]["Parlamentar"]["Mandatos"]["Mandato"][0]
    for c in campos:
        (m[legislatura] if legislatura else m).pop(c)
    return json.dumps(d).encode()


def test_validar_mandatos_exige_so_o_subconjunto_da_carga(amostra_mandatos):
    # sem Exercicios, Partidos e Suplentes o corpo continua valido: a carga nao os le
    payload = _mandatos_sem(amostra_mandatos, "Exercicios", "Partidos", "Suplentes")
    senado.validar_mandatos(senado.parse_mandatos(payload), "5672")


@pytest.mark.parametrize("campo,legislatura", [
    ("DataInicio", "PrimeiraLegislaturaDoMandato"),
    ("NumeroLegislatura", "PrimeiraLegislaturaDoMandato"),
    ("DataFim", "SegundaLegislaturaDoMandato"),
])
def test_validar_mandatos_recusa_payload_sem_campo_que_a_carga_le(amostra_mandatos, campo, legislatura):
    # o parse nao injeta coluna que a fonte nao mandou; o check de presenca tem de poder falhar
    payload = _mandatos_sem(amostra_mandatos, campo, legislatura=legislatura)
    with pytest.raises(ValueError, match=campo):
        senado.validar_mandatos(senado.parse_mandatos(payload), "5672")


def test_validar_mandatos_aceita_dois_mandatos_com_o_mesmo_inicio_e_codigos_diferentes():
    """Ruling 96. Resposta REAL do 6295: dois Titulares (582 e 592), mesmo inicio, UF e legislaturas."""
    df = senado.parse_mandatos((FIXTURES / "senado_mandatos_6295.json").read_bytes())
    assert sorted(df["CodigoMandato"].to_list()) == ["582", "592"]
    assert df["DataInicio"].n_unique() == 1
    senado.validar_mandatos(df, "6295")


def test_validar_mandatos_recusa_o_mesmo_codigo_de_mandato_duas_vezes(amostra_mandatos):
    # o que e defeito e o MESMO CodigoMandato repetido: erro nomeando senador, data e mandato
    d = json.loads(amostra_mandatos)
    lista = d["MandatoParlamentar"]["Parlamentar"]["Mandatos"]["Mandato"]
    lista.append(dict(lista[0]))
    df = senado.parse_mandatos(json.dumps(d).encode())
    with pytest.raises(ValueError, match=r"5672.*2023-02-01.*596"):
        senado.validar_mandatos(df, "5672")


def test_coletar_mandatos_do_6295_deixa_a_coleta_ok_com_os_dois_mandatos(banco, tmp_raw, servidor_falso, monkeypatch):
    servidor_falso.responder("/senador/6295/mandatos", corpo=(FIXTURES / "senado_mandatos_6295.json").read_bytes())
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado") as cliente:
        cid = senado.coletar_mandatos(banco, cliente, "6295")
    assert banco.execute("select status, registros from coleta where id = %s", (cid,)).fetchone() == ("ok", 2)


def test_carga_de_mandatos_aceita_parquet_com_colunas_extras(banco, tmp_raw, amostra_mandatos):
    d = json.loads(amostra_mandatos)
    d["MandatoParlamentar"]["Parlamentar"]["Mandatos"]["Mandato"][0]["CampoNovoDaFonte"] = "x"
    _pessoa_senado(banco, "5672")
    cid = _gravar_mandatos(banco, json.dumps(d).encode())
    assert load.carregar_senado_mandatos(banco, cid) == 1


def test_lista_bruta_preserva_blocos_aninhados_como_json(amostra_lista):
    df = senado.parse_lista_atual(amostra_lista)
    linha = df.filter(pl.col("CodigoParlamentar") == "5672").row(0, named=True)
    assert json.loads(linha["Telefones"])["Telefone"][0]["NumeroTelefone"] == "33036333"
    assert json.loads(linha["Mandato"])["CodigoMandato"] == "596"
    assert json.loads(linha["Bloco"])["CodigoBloco"] == "346"


# ---------------------------------------------------------------- detalhe: parse e validacao (Ruling 53)

@pytest.fixture
def amostra_detalhe() -> bytes:
    return (FIXTURES / "senado_detalhe_5672.json").read_bytes()


@pytest.fixture
def amostra_detalhe_sem_naturalidade() -> bytes:
    """Resposta real de 6336: DadosBasicosParlamentar sem Naturalidade nem UfNaturalidade (8 de 81)."""
    return (FIXTURES / "senado_detalhe_6336.json").read_bytes()


def test_detalhe_desce_o_envelope_real(amostra_detalhe):
    df = senado.parse_detalhe(amostra_detalhe)
    assert df.height == 1
    linha = df.row(0, named=True)
    assert linha["CodigoParlamentar"] == "5672"
    assert linha["NomeCompletoParlamentar"] == "Alan Rick Miranda"
    assert linha["DataNascimento"] == "1976-10-23"
    assert linha["UfNaturalidade"] == "AC"
    assert linha["Naturalidade"] == "Rio Branco"
    assert json.loads(linha["Telefones"])["Telefone"][0]["NumeroTelefone"] == "33036333"
    assert not any("CPF" in c.upper() for c in df.columns)


def test_detalhe_sem_naturalidade_e_aceito_e_o_bruto_nao_inventa_coluna(amostra_detalhe_sem_naturalidade):
    # medido: 8 dos 81 senadores vem sem Naturalidade/UfNaturalidade; o bruto e copia exata da fonte
    df = senado.parse_detalhe(amostra_detalhe_sem_naturalidade)
    assert df["DataNascimento"].to_list() == ["1968-06-03"]
    assert "UfNaturalidade" not in df.columns and "Naturalidade" not in df.columns
    senado.validar_detalhe(df, "6336")


def _detalhe_sem_data(amostra_detalhe, renomear_para=None):
    """Payload real de 5672 cuja DataNascimento sumiu (ou foi renomeada pela fonte)."""
    d = json.loads(amostra_detalhe)
    basicos = d["DetalheParlamentar"]["Parlamentar"]["DadosBasicosParlamentar"]
    valor = basicos.pop("DataNascimento")
    if renomear_para:
        basicos[renomear_para] = valor
    return json.dumps(d).encode()


@pytest.mark.parametrize("renomear_para", [None, "DataDeNascimento"])
def test_validar_detalhe_recusa_payload_sem_data_de_nascimento(amostra_detalhe, renomear_para):
    # medido 81 de 81 com DataNascimento: ausente (ou renomeada) e corpo defeituoso, nunca `ok`
    df = senado.parse_detalhe(_detalhe_sem_data(amostra_detalhe, renomear_para))
    assert "DataNascimento" not in df.columns  # o parse nao a injeta
    with pytest.raises(ValueError, match="DataNascimento"):
        senado.validar_detalhe(df, "5672")


def test_validar_detalhe_recusa_data_de_nascimento_vazia(amostra_detalhe):
    d = json.loads(amostra_detalhe)
    d["DetalheParlamentar"]["Parlamentar"]["DadosBasicosParlamentar"]["DataNascimento"] = " "
    with pytest.raises(ValueError, match="DataNascimento"):
        senado.validar_detalhe(senado.parse_detalhe(json.dumps(d).encode()), "5672")


def test_coletar_detalhe_com_campo_renomeado_nao_deixa_coleta_ok(banco, tmp_raw, servidor_falso, amostra_detalhe,
                                                                 monkeypatch):
    servidor_falso.responder("/senador/5672", corpo=_detalhe_sem_data(amostra_detalhe, "DataDeNascimento"))
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado") as cliente:
        with pytest.raises(ValueError, match="DataNascimento"):
            senado.coletar_detalhe(banco, cliente, "5672")
    assert banco.execute("select count(*) from coleta").fetchone()[0] == 0


def test_detalhe_envelope_de_erro_levanta_valueerror():
    erro = json.dumps({"detail": "Recurso de dados indisponivel.", "status": 503}).encode()
    with pytest.raises(ValueError, match="envelope"):
        senado.parse_detalhe(erro)


def test_validar_detalhe_recusa_corpo_de_outro_parlamentar(amostra_detalhe):
    df = senado.parse_detalhe(amostra_detalhe)
    senado.validar_detalhe(df, "5672")
    with pytest.raises(ValueError, match="6358"):
        senado.validar_detalhe(df, "6358")


# ---------------------------------------------------------------- detalhe: coleta

def test_coletar_detalhe_grava_com_a_url_do_detalhe(banco, tmp_raw, servidor_falso, amostra_detalhe, monkeypatch):
    servidor_falso.responder("/senador/5672", corpo=amostra_detalhe)
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado") as cliente:
        cid = senado.coletar_detalhe(banco, cliente, "5672")
    linha = banco.execute(
        "select fonte, recurso, status, registros, url from coleta where id = %s", (cid,)
    ).fetchone()
    # a url e a do detalhe: e a fonte da data de nascimento, a lista nao tem esse dado
    assert linha == ("senado_api", "detalhe_5672", "ok", 1, servidor_falso.url("/senador/5672"))
    assert servidor_falso.ultimo_accept == "application/json"
    assert raw.ler("senado_api", "detalhe_5672").height == 1


def test_coletar_detalhe_de_outro_parlamentar_nao_deixa_coleta_ok(banco, tmp_raw, servidor_falso, amostra_detalhe, monkeypatch):
    servidor_falso.responder("/senador/6358", corpo=amostra_detalhe)
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado") as cliente:
        with pytest.raises(ValueError, match="6358"):
            senado.coletar_detalhe(banco, cliente, "6358")
    assert banco.execute("select count(*) from coleta").fetchone()[0] == 0


def test_fonte_fora_do_ar_propaga_e_nao_grava_coleta(banco, tmp_raw, servidor_falso, monkeypatch):
    # Ruling 57: todo coletor propaga; gravar `erro` e freshness sao do orquestrador (Tarefa 11)
    servidor_falso.responder("/senador/6358", status=503, tipo="application/problem+json",
                             corpo=b'{"detail":"Recurso de dados indisponivel.","status":503}')
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado", tentativas=1, espera_base=0) as cliente:
        with pytest.raises(FonteIndisponivel):
            senado.coletar_detalhe(banco, cliente, "6358")
    assert banco.execute("select count(*) from coleta").fetchone()[0] == 0
    assert not (tmp_raw / "senado_api").exists()


def test_os_tres_coletores_do_senado_propagam_fonte_fora_do_ar(banco, tmp_raw, servidor_falso, monkeypatch):
    # um contrato so no modulo: nenhum coletor engole FonteIndisponivel
    for caminho in ("/senador/lista/atual", "/senador/5672/mandatos", "/senador/5672"):
        servidor_falso.responder(caminho, status=503, tipo="application/problem+json", corpo=b"{}")
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado", tentativas=1, espera_base=0, falhas_para_abrir=99) as cliente:
        for chamada in (lambda: senado.coletar_senadores(banco, cliente),
                        lambda: senado.coletar_mandatos(banco, cliente, "5672"),
                        lambda: senado.coletar_detalhe(banco, cliente, "5672")):
            with pytest.raises(FonteIndisponivel):
                chamada()
    assert banco.execute("select count(*) from coleta").fetchone()[0] == 0


def test_coleta_erro_sem_corpo_tem_caminho_nulo_e_ok_sem_caminho_e_recusada(banco):
    # Ruling 57: o schema sabe dizer "nao chegou corpo", mas so para `erro`
    db.registrar_coleta(banco, "senado_api", "detalhe_1", "u", None, "erro", 0, None)
    with pytest.raises(psycopg.errors.CheckViolation):
        with banco.transaction():
            db.registrar_coleta(banco, "senado_api", "detalhe_2", "u", None, "ok", 0, None)
    with pytest.raises(psycopg.errors.CheckViolation):
        with banco.transaction():
            db.registrar_coleta(banco, "senado_api", "detalhe_3", "u", None, "parcial", 0, None)


def test_carga_de_coleta_erro_falha_claro_e_nao_le_parquet(banco, tmp_raw):
    cid = db.registrar_coleta(banco, "senado_api", "detalhe_6358", "u", None, "erro", 0, None)
    with pytest.raises(LookupError, match="status 'erro'"):
        load.carregar_senado_detalhe(banco, cid)


def test_nascimento_aponta_para_a_coleta_do_detalhe_e_o_deputado_fica_nulo(
        banco, tmp_raw, amostra_lista, amostra_detalhe, amostra_camara):
    from portal.sources import camara
    cid_dep = raw.gravar(banco, "camara_arquivos", "deputados", camara.URL_DEPUTADOS,
                         camara.parse_deputados(amostra_camara))
    load.carregar_camara_deputados(banco, cid_dep)
    cid_lista = _gravar_lista(banco, amostra_lista)
    load.carregar_senado_senadores(banco, cid_lista)
    cid_det = _gravar_detalhe(banco, amostra_detalhe)
    load.carregar_senado_detalhe(banco, cid_det)
    # senador: coleta_id segue sendo a da lista (de onde vem o nome); o nascimento vem do detalhe
    linha = banco.execute(
        "select p.coleta_id, p.nascimento_coleta_id, c.url from pessoa p "
        "join pessoa_identificador i on i.pessoa_id = p.id and i.sistema = 'senado' and i.id_externo = '5672' "
        "join coleta c on c.id = coalesce(p.nascimento_coleta_id, p.coleta_id)").fetchone()
    assert linha == (cid_lista, cid_det, senado.BASE + "/senador/5672")
    # os outros senadores nao foram tocados; deputados nunca tem a coluna preenchida
    assert banco.execute("select count(*) from pessoa where nascimento_coleta_id is not null").fetchone()[0] == 1
    assert banco.execute(
        "select count(*) from pessoa p join pessoa_identificador i on i.pessoa_id = p.id and i.sistema = 'camara' "
        "where p.nascimento_coleta_id is not null").fetchone()[0] == 0
    assert banco.execute("select count(*) from pessoa_identificador where sistema = 'camara'").fetchone()[0] == 50


def test_validar_senadores_exige_so_o_subconjunto_da_carga(amostra_lista):
    # campo novo e colunas aninhadas a menos nao derrubam a coleta (Ruling 54)
    df = senado.parse_lista_atual(amostra_lista).drop("Telefones", "Bloco", "Mandato", "EmailParlamentar")
    senado.validar_senadores(df.with_columns(pl.lit("x").alias("CampoNovoDaFonte")))


# ---------------------------------------------------------------- detalhe: carga

def _gravar_detalhe(conn, payload, codigo="5672", df=None):
    df = senado.parse_detalhe(payload) if df is None else df
    return raw.gravar(conn, senado.FONTE, f"detalhe_{codigo}", f"{senado.BASE}/senador/{codigo}", df)


def test_carga_do_detalhe_preenche_a_pessoa_da_lista(banco, tmp_raw, amostra_lista, amostra_detalhe):
    load.carregar_senado_senadores(banco, _gravar_lista(banco, amostra_lista))
    antes = banco.execute("select count(*) from pessoa").fetchone()[0]
    cid = _gravar_detalhe(banco, amostra_detalhe)
    assert load.carregar_senado_detalhe(banco, cid) == 1
    assert banco.execute(
        "select p.nome_civil, p.nascimento, p.uf_nascimento, p.municipio_nasc from pessoa p "
        "join pessoa_identificador i on i.pessoa_id = p.id where i.sistema = 'senado' and i.id_externo = '5672'"
    ).fetchone() == ("Alan Rick Miranda", date(1976, 10, 23), "AC", "Rio Branco")
    # so o senador 5672 foi tocado, e nenhuma pessoa nova nasceu
    assert banco.execute("select count(*) from pessoa where nascimento is not null").fetchone()[0] == 1
    assert banco.execute("select count(*) from pessoa").fetchone()[0] == antes


def test_carga_do_detalhe_e_idempotente(banco, tmp_raw, amostra_lista, amostra_detalhe):
    load.carregar_senado_senadores(banco, _gravar_lista(banco, amostra_lista))
    cid = _gravar_detalhe(banco, amostra_detalhe)
    load.carregar_senado_detalhe(banco, cid)
    load.carregar_senado_detalhe(banco, cid)
    assert banco.execute("select count(*) from pessoa").fetchone()[0] == EM_EXERCICIO_MEDIDO
    assert banco.execute("select count(*) from pessoa where nascimento = '1976-10-23'").fetchone()[0] == 1


def test_carga_do_detalhe_sem_naturalidade_nao_apaga_valor_existente(banco, tmp_raw, amostra_lista,
                                                                     amostra_detalhe_sem_naturalidade):
    load.carregar_senado_senadores(banco, _gravar_lista(banco, amostra_lista))
    banco.execute(
        "update pessoa set uf_nascimento = 'SP', municipio_nasc = 'Santos' from pessoa_identificador i "
        "where i.pessoa_id = pessoa.id and i.sistema = 'senado' and i.id_externo = '6336'")
    cid = _gravar_detalhe(banco, amostra_detalhe_sem_naturalidade, "6336")
    load.carregar_senado_detalhe(banco, cid)
    assert banco.execute(
        "select p.nascimento, p.uf_nascimento, p.municipio_nasc from pessoa p "
        "join pessoa_identificador i on i.pessoa_id = p.id "
        "where i.sistema = 'senado' and i.id_externo = '6336'").fetchone() == (date(1968, 6, 3), "SP", "Santos")


def test_carga_do_detalhe_sem_pessoa_falha_alto(banco, tmp_raw, amostra_detalhe):
    cid = _gravar_detalhe(banco, amostra_detalhe)
    with pytest.raises(ValueError, match="5672"):
        load.carregar_senado_detalhe(banco, cid)
    assert banco.execute("select count(*) from pessoa").fetchone()[0] == 0


def test_carga_do_detalhe_so_atualiza_a_pessoa_do_sistema_senado(banco, tmp_raw, amostra_lista, amostra_detalhe):
    load.carregar_senado_senadores(banco, _gravar_lista(banco, amostra_lista))
    cid0 = db.registrar_coleta(banco, "x", "y", "u", "p", "ok", 0, None)
    outro = banco.execute("insert into pessoa (nome_civil, coleta_id) values ('Deputado', %s) returning id",
                          (cid0,)).fetchone()[0]
    banco.execute(
        "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, coleta_id) "
        "values (%s, 'camara', '5672', 1, 'fonte_direta', %s)", (outro, cid0))
    load.carregar_senado_detalhe(banco, _gravar_detalhe(banco, amostra_detalhe))
    assert banco.execute("select nascimento from pessoa where id = %s", (outro,)).fetchone() == (None,)


def test_carga_do_detalhe_nao_faz_chamada_de_rede(banco, tmp_raw, amostra_lista, amostra_detalhe, bloquear_rede):
    load.carregar_senado_senadores(banco, _gravar_lista(banco, amostra_lista))
    assert load.carregar_senado_detalhe(banco, _gravar_detalhe(banco, amostra_detalhe)) == 1
    with pytest.raises(RuntimeError, match="rede bloqueada"):
        socket.socket()  # a fixture esta mesmo ativa


def test_carga_do_detalhe_rejeita_coleta_de_outro_recurso(banco, tmp_raw, amostra_lista):
    cid = _gravar_lista(banco, amostra_lista)
    with pytest.raises(LookupError):
        load.carregar_senado_detalhe(banco, cid)
    with pytest.raises(LookupError):
        load.carregar_senado_detalhe(banco, 999_999)


def test_carga_do_detalhe_sem_data_falha_alto_e_nao_grava_nada(banco, tmp_raw, amostra_lista, amostra_detalhe):
    load.carregar_senado_senadores(banco, _gravar_lista(banco, amostra_lista))
    vazio = senado.parse_detalhe(amostra_detalhe).with_columns(pl.lit("").alias("DataNascimento"))
    cid = _gravar_detalhe(banco, amostra_detalhe, df=vazio)
    with pytest.raises(ValueError, match="5672"):
        load.carregar_senado_detalhe(banco, cid)
    assert banco.execute("select count(*) from pessoa where nascimento is not null").fetchone()[0] == 0
    assert banco.execute("select count(*) from pessoa where nascimento_coleta_id is not null").fetchone()[0] == 0


def test_proveniencia_e_setada_mesmo_sem_naturalidade_e_nunca_para_deputado(
        banco, tmp_raw, amostra_lista, amostra_detalhe_sem_naturalidade, amostra_camara):
    from portal.sources import camara
    load.carregar_camara_deputados(banco, raw.gravar(banco, "camara_arquivos", "deputados", camara.URL_DEPUTADOS,
                                                     camara.parse_deputados(amostra_camara)))
    load.carregar_senado_senadores(banco, _gravar_lista(banco, amostra_lista))
    cid = _gravar_detalhe(banco, amostra_detalhe_sem_naturalidade, "6336")
    load.carregar_senado_detalhe(banco, cid)
    # 6336 nao traz Naturalidade nem UfNaturalidade; o corpo foi carregado, entao a coluna aponta para ele
    assert banco.execute(
        "select p.nascimento, p.uf_nascimento, p.municipio_nasc, p.nascimento_coleta_id from pessoa p "
        "join pessoa_identificador i on i.pessoa_id = p.id and i.sistema = 'senado' and i.id_externo = '6336'"
    ).fetchone() == (date(1968, 6, 3), None, None, cid)
    assert banco.execute(
        "select count(*) from pessoa p join pessoa_identificador i on i.pessoa_id = p.id and i.sistema = 'camara' "
        "where p.nascimento_coleta_id is not null").fetchone()[0] == 0


def test_comentarios_do_schema_documentam_a_proveniencia_e_a_legislatura(banco):
    def comentario(tabela, coluna):
        return banco.execute(
            "select col_description((%s)::regclass, (select attnum from pg_attribute "
            "where attrelid = (%s)::regclass and attname = %s))", (tabela, tabela, coluna)).fetchone()[0]
    nasc = comentario("pessoa", "nascimento_coleta_id")
    assert nasc and all(c in nasc for c in ("nascimento", "uf_nascimento", "municipio_nasc"))
    assert "inicio" in comentario("mandato", "legislatura").lower()


def test_sexo_e_condicao_do_senado_moram_em_sources_senado():
    # vocabulario da fonte fica na fonte (como tse.SENTINELAS); o load so consome
    assert senado.SEXO_PARA_SIGLA == {"Masculino": "M", "Feminino": "F"}
    assert [senado.condicao_do_mandato(x) for x in ("Titular", "1º Suplente", "2º Suplente", "Honorario", None)] == [
        "titular", "suplente", "suplente", None, None]


@pytest.mark.parametrize("carregar,fonte,recurso", [
    (lambda c, i: load.carregar_camara_deputados(c, i), "camara_arquivos", "deputados"),
    (lambda c, i: load.carregar_tse_candidatos(c, i), "tse_cdn", "consulta_cand_2022"),
])
def test_cargas_da_camara_e_do_tse_recusam_coleta_erro_com_mensagem_clara(banco, carregar, fonte, recurso):
    # sem o status, o caminho nulo viraria TypeError dentro de pl.read_parquet
    cid = db.registrar_coleta(banco, fonte, recurso, "u", None, "erro", 0, None)
    with pytest.raises(LookupError, match="status 'erro'"):
        carregar(banco, cid)


@pytest.mark.parametrize("campo,valor", [
    ("DataInicio", None), ("DataInicio", " "),
    ("NumeroLegislatura", None), ("NumeroLegislatura", " "),
    ("CodigoMandato", " "),
])
def test_validar_mandatos_recusa_um_mandato_defeituoso_entre_varios(amostra_mandatos, campo, valor):
    # a coluna existe (o primeiro mandato a tem); so o segundo esta defeituoso: valor nulo ou em branco
    # (CodigoMandato nulo nunca chega aqui: o parse o descarta como fantasma ou levanta)
    d = json.loads(amostra_mandatos)
    lista = d["MandatoParlamentar"]["Parlamentar"]["Mandatos"]["Mandato"]
    outro = json.loads(json.dumps(lista[0]))
    outro["CodigoMandato"] = "999"
    if campo == "CodigoMandato":
        outro["CodigoMandato"] = valor
    elif valor is None:
        del outro["PrimeiraLegislaturaDoMandato"][campo]
    else:
        outro["PrimeiraLegislaturaDoMandato"][campo] = valor
    lista.append(outro)
    df = senado.parse_mandatos(json.dumps(d).encode())
    assert campo in df.columns
    with pytest.raises(ValueError, match=f"mandato sem {campo}"):
        senado.validar_mandatos(df, "5672")
