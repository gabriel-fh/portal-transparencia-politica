"""Tarefa 13: filiacao partidaria, liderancas e composicao de comissoes.

OS CINCO TESTES DO PLANO ESTAO AQUI, FORTALECIDOS, nenhum removido nem enfraquecido (Ruling 130).
O plano os escreveu com assertivas que a tabela VAZIA satisfaz:

1. `test_filiacao_do_senado_tem_periodo_com_inicio`: `count(*) where inicio is null == 0` e verdadeiro
   numa tabela vazia;
2. `test_filiacao_do_deputado_sai_do_historico`: `> 0` passa com UMA linha, inclusive de sorte;
3. `test_trocas_de_partido_conta_distintos_menos_um`: a assertiva `trocas == cardinality - 1` REPETIA
   a implementacao proposta, entao era verdadeira para qualquer dado e qualquer defeito (tautologia);
4. `test_membro_de_comissao_tem_cargo_e_inicio`: `count(*) where ... is null == 0`, vazio passa;
5. `test_orgao_extinto_sem_membros_carrega_sem_erro`: `>= 1` num `left join` passa quando a carga
   gravou ZERO membros, porque ai TODO orgao fica sem membro.

Cada um ganhou um piso LITERAL medido da propria fixture, e o 5 ganhou o id do orgao extinto por
nome. A assertiva original de cada um continua no corpo do teste, acima do piso: fortalecer nao e
mexer no que o plano pediu, e e o piso que mede.

As fixtures sao dados REAIS medidos em 2026-11-06 (tests/fixtures/senado_filiacoes_5672.json,
senado_comissoes_5672.json, camara_historico_204426.json) mais tres casos DECLARADOS que a fonte real
nao oferece junta (a sequencia A, B, A exata do Ruling 129, a re-filiacao A, A e a filiacao unica).
"""
import json
import re
from collections import Counter
from datetime import date
from itertools import permutations
from types import SimpleNamespace

import polars as pl
import pytest

from portal import db, raw
from portal.http import Cliente
from portal.pipeline import backfill, load
from portal.sources import camara, senado
from tests.test_votacoes import FIXTURES, _ler


@pytest.fixture
def banco(conn, sql_dir):
    db.migrate(conn, sql_dir)
    return conn


def _coleta(conn, fonte, recurso, registros=1):
    return db.registrar_coleta(conn, fonte, recurso, "http://fixture", "raw/x", "ok", registros, None)


def _pessoa(conn, nome, sistema, id_externo, coleta):
    pessoa = conn.execute(
        "insert into pessoa (nome_civil, coleta_id) values (%s, %s) returning id",
        (nome, coleta)).fetchone()[0]
    conn.execute(
        "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, "
        "coleta_id) values (%s, %s, %s, 1.0, 'fonte_direta', %s)", (pessoa, sistema, id_externo, coleta))
    return pessoa


def _payload_filiacoes(codigo: str, nome: str, filiacoes) -> bytes:
    """Corpo de `/senador/{codigo}/filiacoes` no formato REAL da fonte (ver a fixture do 5672).

    `filiacoes` e uma lista de (sigla, DataFiliacao, DataDesfiliacao ou None), e a ordem fica como foi
    dada: a fonte real devolve decrescente por `DataFiliacao`, e quem ordena e a view.
    """
    itens = []
    for sigla, inicio, fim in filiacoes:
        item = {"Partido": {"CodigoPartido": str(abs(hash(sigla)) % 1000),
                            "SiglaPartido": sigla, "NomePartido": f"Partido {sigla}"},
                "DataFiliacao": inicio}
        if fim is not None:
            item["DataDesfiliacao"] = fim
        itens.append(item)
    return json.dumps({"FiliacaoParlamentar": {"Parlamentar": {
        "Codigo": codigo, "Nome": nome, "Filiacoes": {"Filiacao": itens}}}}).encode()


def _gravar_filiacoes(conn, codigo, nome, filiacoes):
    """Passa o corpo pelo parse e pelo validador REAIS e grava o Parquet bruto da coleta."""
    df = senado.parse_filiacoes(_payload_filiacoes(codigo, nome, filiacoes))
    senado.validar_filiacoes(df, codigo)
    return raw.gravar(conn, senado.FONTE, senado._recurso_filiacoes(codigo),
                      f"{senado.BASE}/senador/{codigo}/filiacoes", df)


# As tres sequencias do Ruling 129, declaradas, com o numero que cada uma tem de responder.
# `trocas` conta TRANSICOES (pares adjacentes em que o partido muda), nao partidos distintos.
CASOS_DE_TROCA = {
    # nome da fixture: (codigo, sequencia cronologica, trocas, cardinality(partidos))
    "vai_e_volta": ("9001", [("A", "2011-01-01", "2015-01-01"), ("B", "2015-01-01", "2019-01-01"),
                             ("A", "2019-01-01", None)], 2, 3),
    "re_filiacao": ("9002", [("A", "2011-01-01", "2015-01-01"), ("A", "2019-01-01", None)], 0, 2),
    "uma_so": ("9003", [("A", "2011-01-01", None)], 0, 1),
}
# A fixture real: o senador 5672 tem REPUBLICANOS, DEM, UNIAO e REPUBLICANOS DE NOVO (medido em
# 2026-11-06). E o caso "vai e volta" no dado publicado, com 3 transicoes e 4 filiacoes.
FILIACOES_REAIS_5672 = 4
TROCAS_REAIS_5672 = 3
PARTIDOS_DISTINTOS_5672 = 3
# 3 + 2 + 1 das declaradas, mais as 4 reais
FILIACOES_NA_FIXTURE = 10


@pytest.fixture
def base_filiacoes(banco, tmp_raw):
    """As filiacoes do Senado carregadas pela carga real: as tres sequencias do Ruling 129 e o 5672."""
    coleta_cadastro = _coleta(banco, senado.FONTE, senado.RECURSO_SENADORES, 4)
    ids = SimpleNamespace()
    for nome, (codigo, sequencia, _, _) in CASOS_DE_TROCA.items():
        setattr(ids, nome, _pessoa(banco, f"SENADOR {codigo}", "senado", codigo, coleta_cadastro))
        load.carregar_filiacoes(banco, _gravar_filiacoes(banco, codigo, f"SENADOR {codigo}", sequencia))
    ids.real = _pessoa(banco, "ALAN RICK MIRANDA", "senado", "5672", coleta_cadastro)
    df = senado.parse_filiacoes((FIXTURES / "senado_filiacoes_5672.json").read_bytes())
    senado.validar_filiacoes(df, "5672")
    ids.coleta_real = raw.gravar(banco, senado.FONTE, senado._recurso_filiacoes("5672"),
                                f"{senado.BASE}/senador/5672/filiacoes", df)
    load.carregar_filiacoes(banco, ids.coleta_real)
    # `pid` e o nome que o plano usa no teste de trocas: a pessoa que saiu de A para B e VOLTOU para A
    ids.pid = ids.vai_e_volta
    return ids


# O historico do deputado 204426 (real, medido): 6 linhas, 3 delas retrato de legislatura, e PT em
# todas, entao UMA filiacao derivada.
FILIACOES_DO_204426 = 1
LINHAS_DO_HISTORICO_204426 = 6
# O caso declarado da troca com retrato velho no meio: o retrato da legislatura 48 (PCdoB) tem o
# `dataHora` do inicio da legislatura CORRENTE, entao sem o filtro ele cai entre PT e PSB e inventa
# duas trocas. Com o filtro: duas filiacoes, PT e PSB, nessa ordem.
HISTORICO_COM_TROCA = [
    # (idLegislatura, dataHora, siglaPartido, situacao, descricaoStatus)
    (56, "2019-02-01T11:45", "PT", "Exercício", "Entrada - Posse de Eleito Titular"),
    (57, "2023-02-01T12:05", "PT", "Exercício", "Entrada - Posse de Eleito Titular"),
    (57, "2024-03-15T10:00", "PSB", "Exercício", "Alteração de partido"),
    (48, "2023-02-01T00:00", "PCdoB", None, camara.STATUS_RETRATO_DA_LEGISLATURA),
    (57, "2023-02-01T00:00", "PT", None, camara.STATUS_RETRATO_DA_LEGISLATURA),
]
FILIACOES_DA_TROCA = 2
PARTIDOS_DA_TROCA = ["PT", "PSB"]


def _payload_historico(id_deputado: str, linhas) -> bytes:
    """Corpo de `GET /deputados/{id}/historico` no formato REAL (ver a fixture do 204426)."""
    return json.dumps({"dados": [
        {"id": int(id_deputado), "nome": f"DEPUTADO {id_deputado}", "siglaPartido": partido,
         "idLegislatura": legislatura, "dataHora": instante, "situacao": situacao,
         "condicaoEleitoral": None, "descricaoStatus": status}
        for legislatura, instante, partido, situacao, status in linhas]}).encode()


def _gravar_historico(conn, id_deputado, corpo: bytes):
    df = camara.parse_dados(corpo)
    camara.validar_historico(df, id_deputado)
    return raw.gravar(conn, camara.FONTE_API, camara.recurso_historico(id_deputado),
                      camara.URL_HISTORICO.format(id=id_deputado), df)


@pytest.fixture
def base_historico_camara(banco, tmp_raw):
    """O historico de dois deputados COLETADO e nao carregado: a carga e o que o teste exercita."""
    coleta_cadastro = _coleta(banco, camara.FONTE, camara.RECURSO, 2)
    ids = SimpleNamespace()
    ids.com_troca = _pessoa(banco, "DEPUTADO 999001", "camara", "999001", coleta_cadastro)
    ids.coleta_id = _gravar_historico(banco, "999001", _payload_historico("999001", HISTORICO_COM_TROCA))
    ids.real = _pessoa(banco, "CARLOS VERAS", "camara", "204426", coleta_cadastro)
    ids.coleta_real = _gravar_historico(
        banco, "204426", (FIXTURES / "camara_historico_204426.json").read_bytes())
    return ids


# A amostra de `/orgaos`: tres orgaos REAIS do corpo medido em 2026-11-06, um deles (a comissao
# especial 2473, extinta) sem composicao nenhuma nos outros corpos. O nome e o que o teste procura.
ORGAOS_DA_FIXTURE = [
    {"id": 2040, "sigla": "GPARGENTINA", "nome": "Grupo Parlamentar Brasil - Argentina",
     "codTipoOrgao": 2, "tipoOrgao": "Comissão Permanente", "apelido": None,
     "nomePublicacao": "Grupo Parlamentar Brasil - Argentina", "nomeResumido": None},
    {"id": 4, "sigla": "MESA", "nome": "Mesa Diretora da Câmara dos Deputados",
     "codTipoOrgao": 1, "tipoOrgao": "Comissão Diretora", "apelido": "Mesa Diretora",
     "nomePublicacao": "Mesa Diretora", "nomeResumido": None},
    {"id": 2473, "sigla": "PEC00106", "nome": "PEC 106/19 - Comissão Especial Extinta",
     "codTipoOrgao": 3, "tipoOrgao": "Comissão Especial", "apelido": None,
     "nomePublicacao": "PEC 106/19", "nomeResumido": None},
]
ORGAO_EXTINTO = "PEC 106/19 - Comissão Especial Extinta"
# Medido na fixture real do senador 5672: 82 participacoes ('Suplente' em 47, 'Titular' em 35), 41
# comissoes distintas (21 do Congresso e 20 do Senado) e ZERO repeticao da chave inteira.
MEMBROS_DO_5672 = 82
COMISSOES_DO_5672 = 41


@pytest.fixture
def base_comissoes(banco, tmp_raw):
    """Orgaos da Camara (com um extinto, sem composicao) e as comissoes reais do senador 5672."""
    ids = SimpleNamespace()
    df_orgaos = camara.parse_dados(json.dumps({"dados": ORGAOS_DA_FIXTURE}).encode())
    camara.validar_orgaos(df_orgaos, minimo_linhas=len(ORGAOS_DA_FIXTURE))
    ids.coleta_orgaos = raw.gravar(banco, camara.FONTE_API, camara.RECURSO_ORGAOS,
                                   camara.URL_ORGAOS, df_orgaos)
    load.carregar_orgaos(banco, ids.coleta_orgaos)

    coleta_cadastro = _coleta(banco, senado.FONTE, senado.RECURSO_SENADORES, 1)
    ids.senador = _pessoa(banco, "ALAN RICK MIRANDA", "senado", "5672", coleta_cadastro)
    df = senado.parse_comissoes((FIXTURES / "senado_comissoes_5672.json").read_bytes())
    senado.validar_comissoes(df, "5672")
    ids.coleta_comissoes = raw.gravar(banco, senado.FONTE, senado._recurso_comissoes("5672"),
                                      f"{senado.BASE}/senador/5672/comissoes", df)
    ids.membros = load.carregar_comissoes(banco, ids.coleta_comissoes)
    ids.orgao_extinto = banco.execute(
        "select id from orgao where nome = %s", (ORGAO_EXTINTO,)).fetchone()[0]
    return ids


# ------------------------------------------------------------------ os cinco testes do plano

def test_filiacao_do_senado_tem_periodo_com_inicio(banco, base_filiacoes):
    """Do plano, com piso: `inicio` nulo e zero E a tabela tem as 10 filiacoes da fixture.

    Sem o piso, a assertiva do plano e verdadeira numa tabela VAZIA, que e o estado em que esta
    tabela viveu desde a migracao 004 (Ruling 131).
    """
    with banco.cursor() as c:
        c.execute("select count(*) from filiacao where inicio is null")
        assert c.fetchone()[0] == 0
        c.execute("select count(*) from filiacao")
        assert c.fetchone()[0] == FILIACOES_NA_FIXTURE
        # o corpo REAL do 5672, isolado: quatro filiacoes, nenhuma sem inicio
        c.execute("select count(*) from filiacao where pessoa_id = %s", (base_filiacoes.real,))
        assert c.fetchone()[0] == FILIACOES_REAIS_5672


def test_filiacao_do_deputado_sai_do_historico(banco, base_historico_camara):
    """Do plano, com piso e com a ORDEM dos partidos: `> 0` passava com uma linha de sorte.

    A sequencia esperada e tambem o que prova que o retrato de legislatura ficou fora: com ele
    dentro, o PCdoB da legislatura 48 (datado no inicio da legislatura CORRENTE) cairia entre PT e
    PSB e a lista teria tres partidos.
    """
    load.carregar_filiacoes(banco, base_historico_camara.coleta_id)
    with banco.cursor() as c:
        c.execute("""select count(*) from filiacao f
                     join pessoa_identificador pi on pi.pessoa_id = f.pessoa_id
                     where pi.sistema = 'camara'""")
        assert c.fetchone()[0] > 0
        c.execute("""select count(*) from filiacao f
                     join pessoa_identificador pi on pi.pessoa_id = f.pessoa_id
                     where pi.sistema = 'camara'""")
        assert c.fetchone()[0] == FILIACOES_DA_TROCA
        c.execute("select partido, inicio, fim from filiacao where pessoa_id = %s order by inicio",
                  (base_historico_camara.com_troca,))
        linhas = c.fetchall()
    assert [p for p, _, _ in linhas] == PARTIDOS_DA_TROCA
    # `fim` da primeira e o instante em que a segunda comeca, nao o dia anterior
    assert str(linhas[0][2]) == "2024-03-15" and str(linhas[1][1]) == "2024-03-15"
    assert linhas[1][2] is None


@pytest.mark.parametrize("caso", sorted(CASOS_DE_TROCA))
def test_trocas_de_partido_conta_distintos_menos_um(banco, base_filiacoes, caso):
    """Do plano, com o NUMERO LITERAL em vez da aritmetica da implementacao (Ruling 129).

    A assertiva do plano (`trocas == cardinality(partidos) - 1`) repetia a definicao proposta no
    Step 3, entao era verdadeira para qualquer dado e sobrevivia a qualquer mutante que mantivesse a
    aritmetica. Aqui cada sequencia declara o seu proprio par de numeros, e o caso "vai e volta"
    (A, B, A) separa as duas definicoes: transicoes da 2, partidos distintos menos um daria 1.
    """
    _, _, trocas_esperadas, cardinalidade_esperada = CASOS_DE_TROCA[caso]
    with banco.cursor() as c:
        c.execute("select trocas, cardinality(partidos) from vw_trocas_partido where pessoa_id = %s",
                  (getattr(base_filiacoes, caso),))
        trocas, n = c.fetchone()
    assert (trocas, n) == (trocas_esperadas, cardinalidade_esperada)


def test_membro_de_comissao_tem_cargo_e_inicio(banco, base_comissoes):
    """Do plano, com piso: `cargo` e `inicio` nulos sao zero E a tabela tem as 82 participacoes."""
    with banco.cursor() as c:
        c.execute("select count(*) from orgao_membro where cargo is null or inicio is null")
        assert c.fetchone()[0] == 0
        c.execute("select count(*) from orgao_membro")
        assert c.fetchone()[0] == MEMBROS_DO_5672
        c.execute("select count(distinct orgao_id) from orgao_membro")
        assert c.fetchone()[0] == COMISSOES_DO_5672


def test_orgao_extinto_sem_membros_carrega_sem_erro(banco, base_comissoes):
    """Do plano, com o ID DO ORGAO EXTINTO em vez do agregado (Ruling 130).

    `>= 1` num `left join` passa quando a carga gravou ZERO membros, porque ai todo orgao fica sem
    membro: o teste que devia provar que a comissao extinta carrega bem passava tambem quando nada
    carregava. Aqui o orgao e nomeado, e a prova e que ELE nao tem membro e que os outros tem.
    """
    with banco.cursor() as c:
        c.execute("""select count(*) from orgao o
                     left join orgao_membro m on m.orgao_id = o.id where m.orgao_id is null""")
        assert c.fetchone()[0] >= 1
        c.execute("select count(*) from orgao_membro where orgao_id = %s", (base_comissoes.orgao_extinto,))
        assert c.fetchone()[0] == 0
        # e nao e "nada carregou": as comissoes do senador tem membro, e o extinto nao esta entre elas
        c.execute("select count(*) from orgao_membro")
        assert c.fetchone()[0] == MEMBROS_DO_5672
        c.execute("select tipo, sistema, casa from orgao where id = %s", (base_comissoes.orgao_extinto,))
        assert c.fetchone() == ("Comissão Especial", "camara", None)


# ------------------------------------------------------------------ a view, alem dos tres casos

def test_trocas_de_partido_usa_a_sequencia_e_nao_o_conjunto(banco, base_filiacoes):
    """O dado REAL do 5672: 4 filiacoes, 3 transicoes e 3 partidos distintos.

    E a medicao que derruba a definicao do plano: `cardinality(array_agg(distinct partido)) - 1`
    responderia 2, porque REPUBLICANOS aparece duas vezes.
    """
    with banco.cursor() as c:
        c.execute("select trocas, partidos from vw_trocas_partido where pessoa_id = %s",
                  (base_filiacoes.real,))
        trocas, partidos = c.fetchone()
    assert len(partidos) == FILIACOES_REAIS_5672
    assert len(set(partidos)) == PARTIDOS_DISTINTOS_5672
    assert trocas == TROCAS_REAIS_5672
    # a sequencia e CRONOLOGICA, e e isso que faz o retorno aparecer no fim
    assert partidos == ["REPUBLICANOS", "DEM", "UNIÃO", "REPUBLICANOS"]


def test_pessoa_sem_filiacao_nao_aparece_na_view(banco, base_filiacoes):
    """A view agrega `filiacao`: quem nao tem linha nenhuma nao e uma pessoa com zero trocas."""
    coleta = _coleta(banco, senado.FONTE, senado.RECURSO_SENADORES, 1)
    sem_nada = _pessoa(banco, "SENADOR SEM FILIACAO", "senado", "9009", coleta)
    with banco.cursor() as c:
        c.execute("select count(*) from vw_trocas_partido where pessoa_id = %s", (sem_nada,))
        assert c.fetchone()[0] == 0


# ------------------------------------------------------------------ a derivacao do historico

def test_historico_real_sem_troca_de_partido_da_uma_filiacao(banco, base_historico_camara):
    """O corpo real do 204426: 6 linhas, 3 retratos, PT em todas, uma filiacao aberta."""
    assert load.carregar_filiacoes(banco, base_historico_camara.coleta_real) == FILIACOES_DO_204426
    with banco.cursor() as c:
        c.execute("select partido, inicio, fim from filiacao where pessoa_id = %s",
                  (base_historico_camara.real,))
        assert c.fetchall() == [("PT", __import__("datetime").date(2019, 2, 1), None)]
        c.execute("select registros, descartados from coleta where id = %s",
                  (base_historico_camara.coleta_real,))
        # 6 linhas do corpo, 1 linha propria no nucleo: as outras 5 contam como consolidadas
        assert c.fetchone() == (LINHAS_DO_HISTORICO_204426, LINHAS_DO_HISTORICO_204426 - 1)


def test_retrato_de_legislatura_nao_vira_troca_de_partido(banco, base_historico_camara):
    """A medicao central da carga: o retrato traz o `dataHora` da legislatura CORRENTE, nao da sua.

    Medido em 2026-11-06 nos 648 deputados da legislatura 57: as 1801 linhas de retrato (legislaturas
    48 a 58) tem todas `dataHora` 2023-02-01T00:00. Com elas dentro, 202 deputados ficavam com dois
    partidos no mesmo instante e 195 pareciam ter voltado a um partido anterior; sem elas, zero e 19.
    """
    load.carregar_filiacoes(banco, base_historico_camara.coleta_id)
    with banco.cursor() as c:
        c.execute("select trocas, partidos from vw_trocas_partido where pessoa_id = %s",
                  (base_historico_camara.com_troca,))
        trocas, partidos = c.fetchone()
    assert (trocas, partidos) == (1, PARTIDOS_DA_TROCA)
    assert "PCdoB" not in partidos      # o retrato da legislatura 48, que o `dataHora` datou em 2023


def test_retrato_com_os_dois_sinais_discordando_falha_alto(banco, tmp_raw):
    """`descricaoStatus` de retrato e `situacao` nula concordam em 1801 de 1801 linhas medidas.

    Se a fonte renomear o status, filtrar por um sinal so deixaria o retrato voltar para dentro e as
    trocas inventadas voltariam com ele, em silencio. A carga recusa em vez de adivinhar.
    """
    coleta_cadastro = _coleta(banco, camara.FONTE, camara.RECURSO, 1)
    _pessoa(banco, "DEPUTADO 999002", "camara", "999002", coleta_cadastro)
    linhas = [
        (57, "2023-02-01T12:05", "PT", "Exercício", "Entrada - Posse de Eleito Titular"),
        # retrato com `situacao` preenchida: os dois sinais discordam
        (48, "2023-02-01T00:00", "PCdoB", "Exercício", camara.STATUS_RETRATO_DA_LEGISLATURA),
    ]
    coleta = _gravar_historico(banco, "999002", _payload_historico("999002", linhas))
    with pytest.raises(ValueError, match="dois sinais do retrato"):
        load.carregar_filiacoes(banco, coleta)


def test_filiacao_de_coleta_que_nao_publica_filiacao_e_recusada(banco, tmp_raw, base_comissoes):
    """`carregar_filiacoes` aceita DOIS recursos; qualquer outro e `LookupError`, nao carga vazia."""
    with pytest.raises(LookupError, match="nem as filiacoes de um senador"):
        load.carregar_filiacoes(banco, base_comissoes.coleta_comissoes)


def test_filiacao_de_deputado_sem_pessoa_falha_alto(banco, tmp_raw):
    """Filiacao de id sem pessoa nunca vira linha orfa nem e pulada em silencio."""
    coleta = _gravar_historico(banco, "999003", _payload_historico("999003", HISTORICO_COM_TROCA))
    with pytest.raises(ValueError, match="filiacao de deputado sem pessoa carregada"):
        load.carregar_filiacoes(banco, coleta)


def test_recarregar_a_mesma_filiacao_e_idempotente(banco, base_filiacoes):
    """Mesma fonte, mesmo corpo: o upsert atualiza em vez de duplicar (a chave da 004 nao tem `fim`)."""
    antes = banco.execute("select count(*) from filiacao").fetchone()[0]
    load.carregar_filiacoes(banco, base_filiacoes.coleta_real)
    assert banco.execute("select count(*) from filiacao").fetchone()[0] == antes


def test_filiacao_da_camara_nao_reescreve_o_fim_que_o_senado_publica(banco, base_filiacoes, tmp_raw):
    """Ruling 139: data EXPLICITA vence data INFERIDA, e a Camara infere o fim do evento seguinte.

    A mesma pessoa com identificador nas duas casas (o estado DEPOIS de uma fusao) recebe a mesma
    filiacao das duas fontes. A chave da 004 nao tem `fim`, entao as duas linhas nao cabem, e quem
    fica e a do Senado, que PUBLICA `DataDesfiliacao`.
    """
    pessoa = base_filiacoes.vai_e_volta
    coleta_cadastro = _coleta(banco, camara.FONTE, camara.RECURSO, 1)
    banco.execute(
        "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, "
        "coleta_id) values (%s, 'camara', '999004', 1.0, 'fonte_direta', %s)", (pessoa, coleta_cadastro))
    # o historico diz que a filiacao em A comecada em 2011-01-01 terminou em outra data
    linhas = [(57, "2011-01-01T00:00", "A", "Exercício", "Entrada - Posse de Eleito Titular"),
              (57, "2016-06-01T00:00", "C", "Exercício", "Alteração de partido")]
    coleta = _gravar_historico(banco, "999004", _payload_historico("999004", linhas))
    load.carregar_filiacoes(banco, coleta)
    with banco.cursor() as c:
        c.execute("select fim from filiacao where pessoa_id = %s and partido = 'A' and inicio = %s",
                  (pessoa, "2011-01-01"))
        # o `fim` do Senado (2015-01-01) sobrevive; o da Camara (2016-06-01) nao o reescreve
        assert str(c.fetchone()[0]) == "2015-01-01"
        c.execute("select count(*) from filiacao where pessoa_id = %s and partido = 'C'", (pessoa,))
        assert c.fetchone()[0] == 1      # o que NAO conflita entra normalmente


# Os dados das duas fontes para a MESMA filiacao, declarados: o Senado publica o fim em 2019-03-10 e
# a Camara o infere em 2019-03-11, porque o evento de entrada no proximo partido e o dia seguinte. E
# a forma exata dos 5 casos medidos em 2026-11-06 (a data da Camara sempre um dia depois).
PARTIDO_EM_CONFLITO = "ZZ"
INICIO_EM_CONFLITO = "2015-02-01"
FIM_DO_SENADO = "2019-03-10"
FIM_INFERIDO_DA_CAMARA = "2019-03-11"


def _filiacao_das_duas_fontes(banco, codigo, id_camara, nome):
    """A mesma pessoa com identificador nas duas casas, e o corpo de cada fonte, sem carregar nada."""
    coleta_cadastro = _coleta(banco, senado.FONTE, senado.RECURSO_SENADORES, 1)
    pessoa = _pessoa(banco, nome, "senado", codigo, coleta_cadastro)
    banco.execute(
        "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, "
        "coleta_id) values (%s, 'camara', %s, 1.0, 'fonte_direta', %s)",
        (pessoa, id_camara, coleta_cadastro))
    do_senado = _gravar_filiacoes(banco, codigo, nome,
                                  [(PARTIDO_EM_CONFLITO, INICIO_EM_CONFLITO, FIM_DO_SENADO)])
    da_camara = _gravar_historico(banco, id_camara, _payload_historico(id_camara, [
        (57, f"{INICIO_EM_CONFLITO}T00:00", PARTIDO_EM_CONFLITO, "Exercício",
         "Entrada - Posse de Eleito Titular"),
        (57, f"{FIM_INFERIDO_DA_CAMARA}T00:00", "YY", "Exercício", "Alteração de partido"),
    ]))
    return pessoa, do_senado, da_camara


def test_o_fim_publicado_nao_depende_da_ordem_de_chegada(banco, tmp_raw):
    """Ruling 139, e e a assertiva que a precedencia existe para sustentar.

    Duas pessoas com o MESMO conflito e as DUAS ordens de carga. Antes desta rodada, quem ficava era
    a primeira a chegar, entao as duas pessoas publicavam `fim` DIFERENTE a partir do mesmo dado, e
    qual delas era qual dependia de qual carga rodou antes. Agora as duas publicam o fim do SENADO.

    A assertiva afirma QUAL data ficou, nao quantas linhas existem: contar linhas nao distingue
    precedencia nenhuma, porque a chave da 004 so deixa uma linha de qualquer jeito.
    """
    primeiro_senado, senado_a, camara_a = _filiacao_das_duas_fontes(
        banco, "9101", "999101", "PARLAMENTAR DO SENADO PRIMEIRO")
    primeiro_camara, senado_b, camara_b = _filiacao_das_duas_fontes(
        banco, "9102", "999102", "PARLAMENTAR DA CAMARA PRIMEIRO")

    load.carregar_filiacoes(banco, senado_a)        # Senado antes, Camara depois
    load.carregar_filiacoes(banco, camara_a)
    load.carregar_filiacoes(banco, camara_b)        # Camara antes, Senado depois
    load.carregar_filiacoes(banco, senado_b)

    with banco.cursor() as c:
        c.execute("select f.pessoa_id, f.fim, co.fonte from filiacao f "
                  "join coleta co on co.id = f.coleta_id "
                  "where f.partido = %s and f.inicio = %s order by f.pessoa_id",
                  (PARTIDO_EM_CONFLITO, INICIO_EM_CONFLITO))
        linhas = c.fetchall()
    # a MESMA data nas duas ordens, e a proveniencia acompanha o valor publicado
    assert [(p, str(fim), fonte) for p, fim, fonte in linhas] == [
        (primeiro_senado, FIM_DO_SENADO, senado.FONTE),
        (primeiro_camara, FIM_DO_SENADO, senado.FONTE),
    ]
    with banco.cursor() as c:
        # a perdedora que estava CHEGANDO entra em `descartados` (o caso que ORDEM_DE_CARGA produz)
        c.execute("select registros, descartados from coleta where id = %s", (camara_a,))
        registros, descartados = c.fetchone()
    assert (registros, descartados) == (2, 1)


ROTULO_DE_QUEM_VENCE = "esta coleta VENCE e reescreve o fim"
ROTULO_DE_QUEM_PERDE = "a linha que ja estava VENCE e esta coleta nao a reescreve"


def _colisao_carregada(banco, codigo, id_camara, nome, senado_antes):
    """Carrega a MESMA filiacao das duas fontes na ordem pedida; devolve (pessoa, log da 2a carga).

    O corpo e o de `_filiacao_das_duas_fontes`: chave `(pessoa, ZZ, 2015-02-01)` nas duas fontes com
    `fim` diferente, o do Senado publicado (2019-03-10) e o da Camara inferido do evento seguinte
    (2019-03-11). So a SEGUNDA carga ve as duas linhas, entao e a dela que o log fala.
    """
    pessoa, do_senado, da_camara = _filiacao_das_duas_fontes(banco, codigo, id_camara, nome)
    primeira, segunda = (do_senado, da_camara) if senado_antes else (da_camara, do_senado)
    load.carregar_filiacoes(banco, primeira)
    return pessoa, segunda


def _fim_da_colisao(banco, pessoa):
    with banco.cursor() as c:
        c.execute("select fim from filiacao where pessoa_id = %s and partido = %s and inicio = %s",
                  (pessoa, PARTIDO_EM_CONFLITO, INICIO_EM_CONFLITO))
        linhas = c.fetchall()
    assert len(linhas) == 1, f"a chave da 004 deixou {len(linhas)} linhas"
    return str(linhas[0][0])


def test_o_rotulo_de_quem_VENCE_a_colisao_bate_com_o_fim_que_ficou(banco, tmp_raw, caplog):
    """Ruling 151: o rotulo que o operador le E o `fim` que ficou na tabela, na MESMA assertiva.

    A decisao sobre a chave colidente esta escrita DUAS vezes, em duas linguagens: o `where` do
    `FILIACAO_UPSERT` decide em SQL se a linha gravada e reescrita, e a comparacao em Python decide
    qual dos dois rotulos o operador le sobre o mesmo fato. Duas copias do mesmo predicado divergem,
    e nenhum teste alcancava os rotulos: um mutante que invertesse so a comparacao em Python nao era
    observavel, entao o aviso podia passar a dizer o contrario do que a tabela guarda sem a suite
    notar.

    As duas metades sao necessarias e cada uma pega um lado:

    - o ROTULO pega a divergencia do lado do Python (inverter a comparacao de la troca o rotulo e
      este teste reprova);
    - o `fim` QUE FICOU pega a do lado do SQL (inverter o `where` do upsert deixa o rotulo igual e
      muda a tabela, e este teste reprova).

    Afirmar so o rotulo mediria a frase e nao a verdade dela, que e o mesmo defeito do teste de
    `trocas` que o plano trouxe: repetir a implementacao e passar sempre.

    Esta direcao e a Camara ANTES: a derivada ja esta gravada e o Senado chega para reescrever o
    `fim`, porque ele PUBLICA `DataDesfiliacao` e a Camara o deduz.
    """
    pessoa, segunda = _colisao_carregada(
        banco, "9104", "999104", "PARLAMENTAR DO ROTULO QUE VENCE", senado_antes=False)
    with caplog.at_level("WARNING"):
        load.carregar_filiacoes(banco, segunda)
    assert ROTULO_DE_QUEM_VENCE in caplog.text
    assert ROTULO_DE_QUEM_PERDE not in caplog.text
    # e o estado bate com o rotulo: quem escreveu foi esta coleta, a do Senado
    assert _fim_da_colisao(banco, pessoa) == FIM_DO_SENADO


def test_o_rotulo_de_quem_PERDE_a_colisao_bate_com_o_fim_que_ficou(banco, tmp_raw, caplog):
    """A outra direcao do Ruling 151, e o rotulo tem de ser o OUTRO com o mesmo `fim` no fim.

    Senado ANTES: a linha publicada ja esta gravada e a derivada da Camara chega perdendo, entao o
    operador le "a linha que ja estava VENCE" e a tabela conserva o `fim` do Senado. O `fim` final e
    o MESMO das duas direcoes, e e isso que o Ruling 139 existe para garantir: a ordem de chegada nao
    decide o que o portal publica. O que muda entre as direcoes e o rotulo, e e por isso que os dois
    testes existem em vez de um.
    """
    pessoa, segunda = _colisao_carregada(
        banco, "9105", "999105", "PARLAMENTAR DO ROTULO QUE PERDE", senado_antes=True)
    with caplog.at_level("WARNING"):
        load.carregar_filiacoes(banco, segunda)
    assert ROTULO_DE_QUEM_PERDE in caplog.text
    assert ROTULO_DE_QUEM_VENCE not in caplog.text
    # o `fim` publicado pelo Senado ficou, apesar de a Camara ter sido a ultima a chegar
    assert _fim_da_colisao(banco, pessoa) == FIM_DO_SENADO


def test_precedencia_da_filiacao_cobre_as_duas_fontes_que_escrevem_nela(banco, base_filiacoes):
    """Fonte de filiacao sem precedencia declarada perderia de todas as outras em silencio.

    A pos-condicao recusa a linha, nomeando a fonte: e o mesmo tratamento que o projeto da a
    vocabulario fechado, e sem ela o `else 0` do `case` decidiria por omissao.
    """
    assert set(load.PRECEDENCIA_DA_FILIACAO) == {senado.FONTE, camara.FONTE_API}
    # uma linha de filiacao de uma terceira fonte, como uma carga futura a escreveria
    coleta = _coleta(banco, "tse_cdn", "consulta_cand_2026", 1)
    banco.execute("insert into filiacao (pessoa_id, partido, inicio, coleta_id) "
                  "values (%s, 'XX', '2020-01-01', %s)", (base_filiacoes.uma_so, coleta))
    with pytest.raises(ValueError, match="sem precedencia declarada"):
        load._exigir_fonte_de_filiacao_conhecida(banco)
    # e pelo CAMINHO REAL: a proxima carga de filiacao recusa e desfaz o que ela mesma gravaria
    antes = banco.execute("select count(*) from filiacao").fetchone()[0]
    with pytest.raises(ValueError, match="sem precedencia declarada"):
        load.carregar_filiacoes(banco, base_filiacoes.coleta_real)
    assert banco.execute("select count(*) from filiacao").fetchone()[0] == antes


def test_a_precedencia_da_filiacao_tem_exatamente_as_duas_fontes_de_hoje():
    """ALARME DE CONFIGURACAO: a comparacao de precedencia do `delete` e invisivel com DUAS fontes.

    Este teste nao mede comportamento, ele fixa a CONFIGURACAO sob a qual uma medicao desta tarefa
    vale, e o motivo de ele existir e uma coisa que a mutacao mostrou:

    - `APAGAR_FILIACAO_GRAVADA_QUE_PERDE` junta `coleta c` com `c.fonte <> %(fonte)s`, entao toda
      linha gravada que ele alcanca vem de uma das OUTRAS fontes. Com duas fontes no dicionario, "a
      outra fonte" e uma so, com uma precedencia so, e ai `precedencia_da_gravada < a_que_chega` e
      INDISTINGUIVEL de um simples "fonte diferente": trocar a comparacao por `is distinct from` nao
      muda nenhuma linha apagada. Medido na rodada de conserto 3: o mutante que afrouxa a comparacao
      nao era observavel pelo teste nenhum.
    - UMA TERCEIRA FONTE torna a comparacao observavel na hora, porque a mesma carga passa a alcancar
      linhas gravadas de DUAS precedencias diferentes, e a afrouxada apagaria a de precedencia MAIOR,
      que e justamente a que deveria vencer.

    Entao, ao acrescentar uma terceira fonte de filiacao aqui: **a bateria de mutacao do `delete`
    tem de ser refeita**, com o afrouxamento da comparacao de precedencia dentro dela. Sem isso, o
    projeto herda uma medicao que deixou de valer no commit que mexeu neste dicionario.

    `_exigir_fonte_de_filiacao_conhecida` e o outro guarda, e eles sao diferentes: aquele obriga a
    DECLARAR a fonte nova, este obriga a OLHAR para o `delete` ao declara-la.

    O QUE AS DUAS FONTES DE HOJE DIZEM SOBRE A MESMA FILIACAO, medido em 2026-11-06 nas 25 pessoas
    com identificador nas duas casas: 23 chaves `(pessoa, partido, inicio)` aparecem nas DUAS fontes,
    e a reparticao abaixo e do `fim` dessas 23, nao do `inicio` (o `inicio` e o mesmo, senao a chave
    nao colidiria):

      14  a MESMA data nas duas fontes
       5  as duas com data, diferentes, e a da Camara sempre UM DIA depois, porque ela deduz o fim do
          instante do evento seguinte do `/historico`
       4  data so no Senado, com a corrida ainda aberta na Camara
       0  data so na Camara, que e o caso que mandaria PARAR, e ele nao existe no dado medido

    E essa assimetria que a precedencia existe para resolver: o Senado PUBLICA o fim e a Camara o
    DEDUZ, e os 4 nulos estao todos do lado que perde, entao o criterio nunca troca uma data por um
    nulo.
    """
    assert load.PRECEDENCIA_DA_FILIACAO == {senado.FONTE: 2, camara.FONTE_API: 1}


# ------------------------------------------------------------------ orgao e composicao

def test_orgao_do_csv_que_a_api_nao_lista_entra_sem_apagar_o_tipo(banco, base_comissoes, tmp_raw):
    """Medido: 59 dos 215 orgaos de orgaosDeputados-L57.csv nao estao em `GET /orgaos`.

    A carga do CSV insere os ausentes com `tipo` nulo e NAO apaga o tipo dos que `/orgaos` trouxe: sem
    o `coalesce` do upsert, a ordem de carga passaria a decidir o conteudo da coluna.
    """
    coleta_cadastro = _coleta(banco, camara.FONTE, camara.RECURSO, 1)
    _pessoa(banco, "DEPUTADO 999005", "camara", "999005", coleta_cadastro)
    linhas = [
        # o orgao 4 (MESA) ja veio de /orgaos com tipo; o 539158 e um dos 59 que so o CSV tem
        {"uriOrgao": "https://dadosabertos.camara.leg.br/api/v2/orgaos/4", "siglaOrgao": "MESA",
         "nomeOrgao": "Mesa Diretora da Câmara dos Deputados", "nomePublicacaoOrgao": "Mesa Diretora",
         "uriDeputado": "https://dadosabertos.camara.leg.br/api/v2/deputados/999005",
         "nomeDeputado": "DEPUTADO 999005", "siglaPartido": "PT", "siglaUF": "DF",
         "cargo": "1º Vice-Presidente", "dataInicio": "2025-02-01", "dataFim": ""},
        {"uriOrgao": "https://dadosabertos.camara.leg.br/api/v2/orgaos/539158", "siglaOrgao": "CEXTRA",
         "nomeOrgao": "Comissão que so o CSV lista", "nomePublicacaoOrgao": "",
         "uriDeputado": "https://dadosabertos.camara.leg.br/api/v2/deputados/999005",
         "nomeDeputado": "DEPUTADO 999005", "siglaPartido": "PT", "siglaUF": "DF",
         "cargo": "Titular", "dataInicio": "2023-08-23", "dataFim": "2024-11-19"},
    ]
    df = pl.from_dicts(linhas).cast(pl.String)
    camara.validar_orgaos_deputados(df, minimo_linhas=len(linhas))
    coleta = raw.gravar(banco, camara.FONTE, camara.recurso_orgaos_deputados(57),
                        camara.URL_ORGAOS_DEPUTADOS.format(legislatura=57), df)
    assert load.carregar_orgaos_deputados(banco, coleta) == 2
    with banco.cursor() as c:
        c.execute("select tipo from orgao where sistema = 'camara' and id_externo = '4'")
        assert c.fetchone() == ("Comissão Diretora",)       # o tipo de /orgaos sobreviveu
        c.execute("select tipo, nome from orgao where sistema = 'camara' and id_externo = '539158'")
        assert c.fetchone() == (None, "Comissão que so o CSV lista")


def test_a_mesma_participacao_aberta_e_fechada_fica_como_duas_linhas(banco, tmp_raw):
    """Medido: 16 grupos da L57 repetem (orgao, deputado, cargo, dataInicio) com `fim` diferente.

    `fim` entra na chave unica da 034 exatamente por isso: colapsar com `do update set fim` seria
    ESCOLHER qual fim vale, que e o julgamento que o Ruling 92 recusou para `filiacao`.
    """
    coleta_cadastro = _coleta(banco, camara.FONTE, camara.RECURSO, 1)
    _pessoa(banco, "DEPUTADO 999006", "camara", "999006", coleta_cadastro)
    base = {"uriOrgao": "https://dadosabertos.camara.leg.br/api/v2/orgaos/5973", "siglaOrgao": "CPI",
            "nomeOrgao": "Comissao com linha aberta e fechada", "nomePublicacaoOrgao": "CPI",
            "uriDeputado": "https://dadosabertos.camara.leg.br/api/v2/deputados/999006",
            "nomeDeputado": "DEPUTADO 999006", "siglaPartido": "PT", "siglaUF": "DF",
            "cargo": "Suplente", "dataInicio": "2023-08-23"}
    df = pl.from_dicts([base | {"dataFim": ""}, base | {"dataFim": "2024-11-19"}]).cast(pl.String)
    camara.validar_orgaos_deputados(df, minimo_linhas=2)
    coleta = raw.gravar(banco, camara.FONTE, camara.recurso_orgaos_deputados(57),
                        camara.URL_ORGAOS_DEPUTADOS.format(legislatura=57), df)
    assert load.carregar_orgaos_deputados(banco, coleta) == 2
    with banco.cursor() as c:
        c.execute("select fim from orgao_membro order by fim nulls last")
        assert [str(f[0]) if f[0] else None for f in c.fetchall()] == ["2024-11-19", None]


def test_a_participacao_identica_repetida_na_fonte_e_consolidada(banco, base_comissoes):
    """Medido: 3 grupos de `/senador/{codigo}/comissoes` repetem a quintupla INTEIRA.

    Duplicata exata e o mesmo fato duas vezes, e consolidar isso e consolidacao, nao escolha. A
    diferenca entre o corpo e o nucleo aparece em `coleta.descartados`.
    """
    with banco.cursor() as c:
        c.execute("select registros, descartados from coleta where id = %s",
                  (base_comissoes.coleta_comissoes,))
        registros, descartados = c.fetchone()
    assert registros == MEMBROS_DO_5672
    assert descartados == registros - base_comissoes.membros


def test_comissao_do_senado_leva_a_casa_que_a_fonte_publica(banco, base_comissoes):
    """`SiglaCasaComissao` e campo da fonte ('SF' e 'CN' nas 7173 linhas medidas), nao derivacao."""
    with banco.cursor() as c:
        c.execute("select casa, count(*) from orgao where sistema = 'senado' group by casa order by casa")
        por_casa = dict(c.fetchall())
    assert set(por_casa) == {"congresso", "senado"}
    assert sum(por_casa.values()) == COMISSOES_DO_5672
    with banco.cursor() as c:
        c.execute("select count(*) from orgao where sistema = 'senado' and id_externo not like 'comissao:%'")
        assert c.fetchone()[0] == 0


def test_lideranca_procura_a_pessoa_pelo_tratamento_e_nao_pelo_codigo_do_deputado(banco, tmp_raw):
    """Medido: 27 dos 47 registros de SENADOR tambem trazem `codigoDeputado`, que e id antigo.

    Usar a presenca de `codigoDeputado` como gatilho faria a carga procurar o senador Magno Malta
    (codigoDeputado 3540) no cadastro da Camara de hoje, onde ele nao esta, e acusar a fonte de um
    defeito que e de leitura.
    """
    coleta_cadastro = _coleta(banco, senado.FONTE, senado.RECURSO_SENADORES, 2)
    senador = _pessoa(banco, "MAGNO MALTA", "senado", "631", coleta_cadastro)
    deputado = _pessoa(banco, "ANTONIO BRITO", "camara", "160553", coleta_cadastro)
    itens = [
        {"casa": "CN", "codigo": 15585, "codigoDeputado": 3540, "codigoParlamentar": 631,
         "codigoPartidoFiliacao": 523, "dataDesignacao": "2023-04-25",
         "descricaoTipoLideranca": "Vice-líder do Congresso Nacional",
         "descricaoTipoUnidadeLideranca": "Liderança da Minoria no Congresso Nacional",
         "formaTratamentoParlamentar": "Senador", "idTipoUnidadeLideranca": 8,
         "nomeParlamentar": "Magno Malta", "nomePartidoFiliacao": "Partido Liberal",
         "siglaPartidoFiliacao": "PL", "siglaTipoLideranca": "V", "siglaTipoUnidadeLideranca": "I",
         "uf": "ES"},
        {"casa": "CD", "codigo": 15203, "codigoDeputado": 160553, "codigoParlamentar": 5221,
         "codigoPartido": 557, "codigoPartidoFiliacao": 557, "dataDesignacao": "2023-02-01",
         "descricaoTipoLideranca": "Líder da Câmara dos Deputados",
         "descricaoTipoUnidadeLideranca": "Liderança de Partido na Câmara dos Deputados",
         "formaTratamentoParlamentar": "Deputado", "idTipoUnidadeLideranca": 9,
         "nomeParlamentar": "Antonio Brito", "nomePartidoFiliacao": "Partido Social Democrático",
         "siglaPartido": "PSD", "siglaPartidoFiliacao": "PSD", "siglaTipoLideranca": "L",
         "siglaTipoUnidadeLideranca": "P", "uf": "BA"},
    ]
    df = senado.parse_liderancas(json.dumps(itens).encode())
    senado.validar_liderancas(df, minimo_linhas=len(itens))
    coleta = raw.gravar(banco, senado.FONTE, senado.RECURSO_LIDERANCAS,
                        f"{senado.BASE}/composicao/lideranca", df)
    assert load.carregar_liderancas(banco, coleta) == 2
    with banco.cursor() as c:
        c.execute("select m.pessoa_id, o.casa, o.id_externo, m.cargo, m.fim from orgao_membro m "
                  "join orgao o on o.id = m.orgao_id order by o.id_externo")
        linhas = c.fetchall()
    assert linhas == [
        (senador, "congresso", "lideranca:8:", "Vice-líder do Congresso Nacional", None),
        (deputado, "camara", "lideranca:9:557", "Líder da Câmara dos Deputados", None),
    ]


def test_lideranca_com_tratamento_novo_falha_na_coleta(banco):
    """Vocabulario FECHADO: sigla nova nao pode virar lideranca pendurada na pessoa de outra casa."""
    itens = [{"casa": "SF", "codigo": 1, "codigoParlamentar": 631, "codigoPartidoFiliacao": 1,
              "dataDesignacao": "2023-04-25", "descricaoTipoLideranca": "Líder",
              "descricaoTipoUnidadeLideranca": "Liderança de Partido no Senado Federal",
              "formaTratamentoParlamentar": "Vereador", "idTipoUnidadeLideranca": 1,
              "nomeParlamentar": "X", "nomePartidoFiliacao": "P", "siglaPartidoFiliacao": "P",
              "siglaTipoLideranca": "L", "siglaTipoUnidadeLideranca": "P", "uf": "ES"}]
    df = senado.parse_liderancas(json.dumps(itens).encode())
    with pytest.raises(ValueError, match="tratamento"):
        senado.validar_liderancas(df, minimo_linhas=1)


def test_bancada_sem_uri_entra_pelo_nome(banco, tmp_raw):
    """Medido: 'Governo na CD' (1 de 100) nao tem uri, e o nome e a unica chave estavel dela."""
    coleta_cadastro = _coleta(banco, camara.FONTE, camara.RECURSO, 1)
    deputado = _pessoa(banco, "DEPUTADO 74554", "camara", "74554", coleta_cadastro)
    itens = [
        {"parlamentar": {"id": 74554, "nome": "X", "siglaPartido": "PR", "siglaUf": "BA",
                         "idLegislatura": 56, "uri": "u", "uriPartido": "p", "email": None,
                         "urlFoto": "f"},
         "titulo": "Líder",
         "bancada": {"tipo": "Partido Político", "nome": "PR",
                     "uri": "https://dadosabertos.camara.leg.br/api/v2/partidos/36814"},
         "dataInicio": "2019-02-01", "dataFim": "2019-03-20"},
        {"parlamentar": {"id": 74554, "nome": "X", "siglaPartido": "PR", "siglaUf": "BA",
                         "idLegislatura": 56, "uri": "u", "uriPartido": "p", "email": None,
                         "urlFoto": "f"},
         "titulo": "Representante",
         "bancada": {"tipo": "Governo na CD", "nome": "Governo na CD", "uri": None},
         "dataInicio": "2019-02-01", "dataFim": "2019-12-31"},
    ]
    df = camara.parse_dados(json.dumps({"dados": itens}).encode())
    camara.validar_lideres(df, 56, minimo_linhas=len(itens))
    coleta = raw.gravar(banco, camara.FONTE_API, camara.recurso_lideres(56),
                        camara.URL_LIDERES.format(legislatura=56), df)
    assert load.carregar_lideres(banco, coleta) == 2
    with banco.cursor() as c:
        c.execute("select id_externo, tipo, sigla from orgao order by id_externo")
        assert c.fetchall() == [
            ("bancada:nome:Governo na CD", "Governo na CD", "Governo na CD"),
            ("bancada:partidos/36814", "Partido Político", "PR"),
        ]
        c.execute("select count(*) from orgao_membro where pessoa_id = %s", (deputado,))
        assert c.fetchone()[0] == 2


def test_a_amostra_real_de_lideres_carrega(banco, tmp_raw):
    """A primeira pagina REAL de `/legislaturas/56/lideres` (100 itens), a unica que a fonte entregou."""
    corpo = (FIXTURES / "camara_lideres_L56_amostra.json").read_bytes()
    df = camara.parse_dados(corpo)
    camara.validar_lideres(df, 56, minimo_linhas=100)
    coleta_cadastro = _coleta(banco, camara.FONTE, camara.RECURSO, 1)
    for id_externo in sorted(set(df["parlamentar.id"].to_list())):
        _pessoa(banco, f"DEPUTADO {id_externo}", "camara", id_externo, coleta_cadastro)
    coleta = raw.gravar(banco, camara.FONTE_API, camara.recurso_lideres(56),
                        camara.URL_LIDERES.format(legislatura=56), df)
    assert load.carregar_lideres(banco, coleta) == 100
    with banco.cursor() as c:
        c.execute("select count(*) from orgao where id_externo like 'bancada:%'")
        # 29 bancadas com uri (de /partidos e de /blocos) e a 'Governo na CD', que nao tem uri
        assert c.fetchone()[0] == 30
        c.execute("select count(distinct cargo) from orgao_membro")
        assert c.fetchone()[0] == 4         # Líder, Vice-Líder, 1º Vice-Líder, Representante
        # as duas uri de namespace diferente provam por que o prefixo precisa dos DOIS segmentos
        c.execute("select count(*) from orgao where id_externo like 'bancada:blocos/%'")
        bloco = c.fetchone()[0]
        c.execute("select count(*) from orgao where id_externo like 'bancada:partidos/%'")
        assert (bloco, c.fetchone()[0]) == (2, 27)


# ------------------------------------------------------------------ os coletores

def _servir(servidor, caminho, corpo: bytes, tipo="application/json"):
    servidor.responder(caminho, tipo=tipo, corpo=corpo)


def test_coletar_orgaos_percorre_as_paginas(banco, tmp_raw, servidor_falso, monkeypatch):
    """`GET /orgaos` e paginado (17 paginas de 100 medidas), e o apendice orcou UMA requisicao."""
    primeira = {"dados": ORGAOS_DA_FIXTURE[:2],
                "links": [{"rel": "next", "href": servidor_falso.url("/orgaos2")}]}
    segunda = {"dados": ORGAOS_DA_FIXTURE[2:], "links": [{"rel": "self", "href": "x"}]}
    _servir(servidor_falso, "/orgaos", json.dumps(primeira).encode())
    _servir(servidor_falso, "/orgaos2", json.dumps(segunda).encode())
    monkeypatch.setattr(camara, "URL_ORGAOS", servidor_falso.url("/orgaos"))
    with Cliente("camara_api") as cliente:
        cid = camara.coletar_orgaos(banco, cliente, minimo_linhas=3)
    assert banco.execute("select recurso, registros from coleta where id = %s", (cid,)).fetchone() == (
        camara.RECURSO_ORGAOS, 3)
    assert servidor_falso.chamadas("/orgaos2") == 1


def test_coletar_lideres_recusa_legislatura_nao_medida(banco, tmp_raw):
    """Ruling 135: legislatura fora das medidas recusa ANTES da rede, dizendo como incluir."""
    with Cliente("camara_api") as cliente, pytest.raises(ValueError, match="nao esta entre as medidas"):
        camara.coletar_lideres(banco, cliente, 55)
    with pytest.raises(ValueError, match="MINIMO_ORGAOS_DEPUTADOS_PRODUCAO"):
        camara.coletar_orgaos_deputados(banco, None, 54)
    assert banco.execute("select count(*) from coleta").fetchone()[0] == 0


def test_coletar_historico_recusa_corpo_de_outro_deputado(banco, tmp_raw, servidor_falso, monkeypatch):
    corpo = (FIXTURES / "camara_historico_204426.json").read_bytes()
    _servir(servidor_falso, "/dep/204426/historico", corpo)
    # o MESMO corpo servido no caminho de outro deputado: e o 404 que a fonte nao da
    _servir(servidor_falso, "/dep/999/historico", corpo)
    monkeypatch.setattr(camara, "URL_HISTORICO", servidor_falso.url("/dep/{id}/historico"))
    with Cliente("camara_api") as cliente:
        cid = camara.coletar_historico(banco, cliente, "204426")
        assert banco.execute("select registros from coleta where id = %s", (cid,)).fetchone() == (6,)
        with pytest.raises(ValueError, match="nao e do deputado 999"):
            camara.coletar_historico(banco, cliente, "999")
    # e nada do corpo errado virou copia valida
    assert banco.execute("select count(*) from coleta where recurso = 'historico_999'").fetchone()[0] == 0


def test_coletar_filiacoes_e_comissoes_gravam_o_recurso_do_senador(banco, tmp_raw, servidor_falso,
                                                                   monkeypatch):
    _servir(servidor_falso, "/senador/5672/filiacoes",
            (FIXTURES / "senado_filiacoes_5672.json").read_bytes())
    _servir(servidor_falso, "/senador/5672/comissoes",
            (FIXTURES / "senado_comissoes_5672.json").read_bytes())
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado_api") as cliente:
        a = senado.coletar_filiacoes(banco, cliente, "5672")
        b = senado.coletar_comissoes(banco, cliente, "5672")
    recursos = dict(banco.execute("select id, recurso from coleta where id = any(%s)", ([a, b],)).fetchall())
    assert recursos == {a: "filiacoes_5672", b: "comissoes_5672"}
    assert raw.ler(senado.FONTE, "filiacoes_5672").height == FILIACOES_REAIS_5672
    assert raw.ler(senado.FONTE, "comissoes_5672").height == MEMBROS_DO_5672


def test_coletar_filiacoes_recusa_corpo_vazio(banco, tmp_raw, servidor_falso, monkeypatch):
    """Piso 1: corpo vazio e indistinguivel de captura truncada, e 81 de 81 senadores tem filiacao."""
    vazio = json.dumps({"FiliacaoParlamentar": {"Parlamentar": {"Codigo": "5672", "Nome": "X"}}}).encode()
    _servir(servidor_falso, "/senador/5672/filiacoes", vazio)
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado_api") as cliente, pytest.raises(ValueError, match="implausivel"):
        senado.coletar_filiacoes(banco, cliente, "5672")
    assert banco.execute("select count(*) from coleta").fetchone()[0] == 0


# ------------------------------------------------------------------ frescor (Ruling 136)

COLUNAS_QUE_APONTAM_PARA_COLETA = (
    "select c.table_name, c.column_name from information_schema.columns c "
    "join information_schema.tables t on t.table_schema = c.table_schema "
    "and t.table_name = c.table_name "
    "where c.table_schema = current_schema() and t.table_type = 'BASE TABLE' "
    "and c.column_name in ('coleta_id', 'nascimento_coleta_id') "
    "order by c.table_name, c.column_name"
)

# As tabelas que a view DE FATO le, lidas do `pg_depend` da regra dela. Nao e o texto da definicao
# (que casaria um nome dentro de um comentario) e nao e copia da uniao: e a dependencia que o
# Postgres registrou quando a view foi criada.
TABELAS_QUE_A_VIEW_LE = (
    "select distinct origem.relname from pg_depend d "
    "join pg_rewrite r on r.oid = d.objid "
    "join pg_class v on v.oid = r.ev_class "
    "join pg_class origem on origem.oid = d.refobjid "
    "where v.relname = %s and d.classid = 'pg_rewrite'::regclass "
    "and origem.relkind = 'r' and origem.relname <> %s"
)


def test_as_tabelas_novas_entram_na_vw_freshness_nucleo(banco, base_comissoes):
    """Ruling 136 dizia que tabela nova entra na view AUTOMATICAMENTE. Nao entra, e este teste mede.

    A regra "toda tabela que referencia coleta" esta no comentario da view e no gate do portal, mas a
    uniao e lista escrita a mao: `orgao` e `orgao_membro` precisaram ser acrescentadas na 034.

    A SENTINELA E A COMPARACAO DE CONJUNTOS, e isso e o conserto do Ruling 143. A revisao mostrou que
    o literal `24/23` sozinho nao protege nada: quem acrescenta tabela ve a contagem falhar, atualiza
    o literal, deixa a tabela FORA da view e a suite passa inteira, porque `da_view == esperado` e
    derivado das LINHAS e tabela nova sem linha na fixture nao muda nenhum dos dois lados. O conjunto
    do `pg_depend` nao depende de linha nenhuma: tabela com `coleta_id` fora da view reprova com a
    fixture vazia.
    """
    colunas = banco.execute(COLUNAS_QUE_APONTAM_PARA_COLETA).fetchall()
    do_catalogo = {t for t, _ in colunas}
    lidas_pela_view = {linha[0] for linha in banco.execute(
        TABELAS_QUE_A_VIEW_LE, ("vw_freshness_nucleo", "coleta"))}
    # A SENTINELA: toda tabela que aponta para `coleta` e lida pela view, sem depender de dado
    assert do_catalogo - lidas_pela_view == set()
    assert {"orgao", "orgao_membro"} <= lidas_pela_view
    # o literal fica como assertiva SECUNDARIA: ele diz que a consulta do catalogo ainda acha o que
    # procura, e sem ele a comparacao de conjuntos viraria tautologia se a consulta parasse de achar
    assert (len(colunas), len(do_catalogo)) == (24, 23)
    referenciadas = set()
    for tabela, coluna in colunas:
        referenciadas |= {linha[0] for linha in banco.execute(
            f"select distinct {coluna} from {tabela} where {coluna} is not null")}
    esperado = dict(banco.execute(
        "select fonte, count(*) from coleta where id = any(%s) group by fonte",
        (sorted(referenciadas),)).fetchall())
    da_view = dict(banco.execute("select fonte, coletas_no_nucleo from vw_freshness_nucleo").fetchall())
    assert da_view == esperado
    # a fixture tem de ter as duas fontes, senao a comparacao nao distingue nada
    assert set(esperado) == {"camara_api", "senado_api"}
    # e a coleta dos orgaos so e referenciada por `orgao`: sem a tabela na uniao, a conta divergiria
    so_em_orgao = banco.execute(
        "select count(*) from orgao where coleta_id = %s", (base_comissoes.coleta_orgaos,)).fetchone()[0]
    assert so_em_orgao == len(ORGAOS_DA_FIXTURE)


# ------------------------------------------------------------------ o que a carga da base real achou
#
# Os dois defeitos desta secao NAO sairam de leitura: sairam de rodar a carga inteira num clone do
# `portal_med11`, com os 81 senadores, os 648 deputados e os 1659 orgaos reais (Ruling 131).

def test_comissoes_sem_nenhuma_participacao_encerrada_carregam(banco, tmp_raw):
    """Medido: o senador 5977 tem 9 comissoes e NENHUMA encerrada, entao o corpo nao tem `DataFim`.

    A camada bruta e copia exata, entao a coluna nao existe no Parquet e a carga morria com
    `ColumnNotFoundError`. Com `--continuar`, esse senador ficaria sem comissao nenhuma no portal.
    """
    coleta_cadastro = _coleta(banco, senado.FONTE, senado.RECURSO_SENADORES, 1)
    senador = _pessoa(banco, "SENADOR 5977", "senado", "5977", coleta_cadastro)
    itens = [{"IdentificacaoComissao": {"CodigoComissao": "54", "SiglaComissao": "CAE",
                                        "NomeComissao": "Comissão de Assuntos Econômicos",
                                        "SiglaCasaComissao": "SF"},
              "DescricaoParticipacao": "Titular", "DataInicio": "2023-02-01"}]
    corpo = json.dumps({"MembroComissaoParlamentar": {"Parlamentar": {
        "Codigo": "5977", "Nome": "SENADOR 5977",
        "MembroComissoes": {"Comissao": itens}}}}).encode()
    df = senado.parse_comissoes(corpo)
    assert "DataFim" not in df.columns      # a fonte nao mandou, e o bruto nao inventa
    senado.validar_comissoes(df, "5977")
    coleta = raw.gravar(banco, senado.FONTE, senado._recurso_comissoes("5977"),
                        f"{senado.BASE}/senador/5977/comissoes", df)
    assert load.carregar_comissoes(banco, coleta) == 1
    with banco.cursor() as c:
        c.execute("select cargo, inicio, fim from orgao_membro where pessoa_id = %s", (senador,))
        assert c.fetchall() == [("Titular", __import__("datetime").date(2023, 2, 1), None)]


def test_filiacao_unica_e_aberta_carrega_sem_a_coluna_de_desfiliacao(banco, tmp_raw):
    """Medido: 29 dos 81 senadores tem uma filiacao so, aberta, e o corpo vem sem `DataDesfiliacao`."""
    coleta_cadastro = _coleta(banco, senado.FONTE, senado.RECURSO_SENADORES, 1)
    senador = _pessoa(banco, "SENADOR 475", "senado", "475", coleta_cadastro)
    coleta = _gravar_filiacoes(banco, "475", "SENADOR 475", [("MDB", "1994-10-03", None)])
    assert load.carregar_filiacoes(banco, coleta) == 1
    with banco.cursor() as c:
        c.execute("select partido, fim from filiacao where pessoa_id = %s", (senador,))
        assert c.fetchall() == [("MDB", None)]


def _corpo_de_lideranca(itens):
    return json.dumps(itens).encode()


def _lideranca(codigo_parlamentar, tratamento, codigo_deputado=None, casa="SF", unidade=1):
    item = {"casa": casa, "codigo": 1000 + codigo_parlamentar, "codigoParlamentar": codigo_parlamentar,
            "codigoPartidoFiliacao": 1, "dataDesignacao": "2023-02-01",
            "descricaoTipoLideranca": "Líder", "descricaoTipoUnidadeLideranca": "Liderança de Partido",
            "formaTratamentoParlamentar": tratamento, "idTipoUnidadeLideranca": unidade,
            "nomeParlamentar": f"PARLAMENTAR {codigo_parlamentar}", "nomePartidoFiliacao": "P",
            "siglaPartidoFiliacao": "P", "siglaTipoLideranca": "L", "siglaTipoUnidadeLideranca": "P",
            "uf": "DF", "codigoPartido": 557, "siglaPartido": "PSD"}
    if codigo_deputado is not None:
        item["codigoDeputado"] = codigo_deputado
    return item


def test_lideranca_de_quem_nao_esta_carregado_e_descartada_e_contada(banco, tmp_raw):
    """Medido: 1 das 292 designacoes e da ex-senadora 5979, que nao esta em `/senador/lista/atual`.

    Com a recusa de `_pessoas_por_sistema`, essa UMA linha derrubava `portal load` inteiro e a
    lideranca das outras 291 nao entrava. O descarte e contado em `coleta.descartados` e nomeado no
    log, com o comando que o fecha.
    """
    coleta_cadastro = _coleta(banco, senado.FONTE, senado.RECURSO_SENADORES, 1)
    conhecida = _pessoa(banco, "SENADOR 5672", "senado", "5672", coleta_cadastro)
    itens = [_lideranca(5672, "Senador"), _lideranca(5979, "Senadora", unidade=2)]
    df = senado.parse_liderancas(_corpo_de_lideranca(itens))
    senado.validar_liderancas(df, minimo_linhas=len(itens))
    coleta = raw.gravar(banco, senado.FONTE, senado.RECURSO_LIDERANCAS,
                        f"{senado.BASE}/composicao/lideranca", df)
    assert load.carregar_liderancas(banco, coleta) == 1
    with banco.cursor() as c:
        c.execute("select pessoa_id from orgao_membro")
        assert c.fetchall() == [(conhecida,)]
        c.execute("select registros, descartados from coleta where id = %s", (coleta,))
        assert c.fetchone() == (2, 1)


def test_lideranca_sem_nenhum_parlamentar_carregado_falha_alto(banco, tmp_raw):
    """Ruling 105: zero gravado COM descarte e a assinatura de cadastro ausente, nao de fonte vazia."""
    itens = [_lideranca(5979, "Senadora"), _lideranca(5980, "Senador", unidade=2)]
    df = senado.parse_liderancas(_corpo_de_lideranca(itens))
    coleta = raw.gravar(banco, senado.FONTE, senado.RECURSO_LIDERANCAS,
                        f"{senado.BASE}/composicao/lideranca", df)
    with pytest.raises(ValueError, match="nada foi gravado"):
        load.carregar_liderancas(banco, coleta)
    assert banco.execute("select count(*) from orgao_membro").fetchone()[0] == 0


def test_historico_so_de_retrato_nao_deriva_filiacao_e_nao_derruba_a_carga(banco, tmp_raw, caplog):
    """Medido: o deputado 73771 nao tem NENHUMA linha de evento no `/historico`.

    A primeira versao desta carga levantava, e com isso UM deputado antigo derrubava `portal load`
    inteiro. O corpo e valido (a fonte respondeu o que tem) e so nao ha instante de mudanca: zero
    filiacao, corpo inteiro em `coleta.descartados`, motivo no log.
    """
    coleta_cadastro = _coleta(banco, camara.FONTE, camara.RECURSO, 1)
    pessoa = _pessoa(banco, "DEPUTADO 73771", "camara", "73771", coleta_cadastro)
    linhas = [(50, "2023-02-01T00:00", "PFL", None, camara.STATUS_RETRATO_DA_LEGISLATURA),
              (51, "2023-02-01T00:00", "PFL", None, camara.STATUS_RETRATO_DA_LEGISLATURA)]
    coleta = _gravar_historico(banco, "73771", _payload_historico("73771", linhas))
    with caplog.at_level("WARNING"):
        assert load.carregar_filiacoes(banco, coleta) == 0
    assert "so retrato de legislatura" in caplog.text
    with banco.cursor() as c:
        c.execute("select count(*) from filiacao where pessoa_id = %s", (pessoa,))
        assert c.fetchone()[0] == 0
        c.execute("select registros, descartados from coleta where id = %s", (coleta,))
        assert c.fetchone() == (2, 2)


# ------------------------------------------------------------------ rodada de conserto 1

def test_o_piso_de_producao_dos_lideres_recusa_captura_truncada(banco):
    """O piso saiu de 50 para 1000 quando a fonte voltou e deu 3063 (L57) e 4967 (L56).

    A amostra REAL de uma pagina (100 itens) e exatamente a forma de uma captura truncada: ela passa
    com piso explicito e tem de ser RECUSADA pelo piso de producao. Sem esta assertiva, baixar o piso
    de volta para 50 nao quebraria nada.
    """
    df = camara.parse_dados((FIXTURES / "camara_lideres_L56_amostra.json").read_bytes())
    assert df.height == 100
    camara.validar_lideres(df, 56, minimo_linhas=100)      # com piso explicito, passa
    with pytest.raises(ValueError, match="implausivel"):
        camara.validar_lideres(df, 56)                     # com o piso de producao, nao
    assert camara.MINIMO_LIDERES_PRODUCAO > 100


def test_o_504_do_lideres_chega_ao_operador_com_a_classe(banco, tmp_raw, capsys, monkeypatch):
    """Ruling 138: furo que o operador nao ve nao e furo declarado, e furo escondido.

    A unidade REAL de `lideres_{n}`, rodada pelo caminho real do backfill, contra um cliente que da
    504. A prova e o que o operador le: a linha de `coleta` do RECURSO com a classe
    `FonteIndisponivel`, o recurso nomeado em `freshness`, e a rodada saindo 0 porque fonte fora do
    ar e condicao esperada (Ruling 112).
    """
    from portal import cli
    from portal.http import FonteIndisponivel

    class ClienteQueDa504:
        def para(self, fonte):
            return self

        def obter(self, url, **kwargs):
            raise FonteIndisponivel("camara_api", url, "HTTP 504 (text/plain)")

    etapas = [backfill.Etapa("camara_por_legislatura",
                             [u for u in backfill._unidades_da_legislatura_medida(57)
                              if u.recurso.startswith(camara.RECURSO_LIDERES_PREFIXO)])]
    resumo = backfill.executar(banco, ClienteQueDa504(), eras=[backfill.ERA_DA_BASE],
                               unidades=lambda _: etapas)
    assert (resumo.unidades_com_erro, resumo.erros_de_fonte, resumo.erros_que_nao_sao_da_fonte) == (1, 1, 0)
    with banco.cursor() as c:
        c.execute("select fonte, recurso, status, erro_classe, caminho_raw from coleta")
        assert c.fetchall() == [(camara.FONTE_API, camara.recurso_lideres(57), "erro",
                                 "FonteIndisponivel", None)]
    assert cli.main(["freshness"], conexao=lambda: banco) == 0
    saida = capsys.readouterr().out
    assert "RECURSO QUEBRADO AGORA" in saida
    assert camara.recurso_lideres(57) in saida and "FonteIndisponivel" in saida
    assert "HTTP 504" in saida


# ------------------------------------------------------------------ rodada de conserto 2 (Ruling 142)
#
# A sobreposicao REAL medida em 2026-11-06, do senador 5672: o Senado publica REPUBLICANOS de
# 2015-02-01 a 2017-07-31 e a Camara DERIVA `PRB` com o mesmo `inicio`, e publica UNIÃO desde
# 2022-02-24 enquanto a Camara deriva UNIÃO desde 2022-02-23 e sem fim. As chaves NAO colidem (o
# `inicio` difere, ou o partido), entao o `on conflict` do Ruling 139 nunca as veria.
SOBREPOSICAO_DO_SENADO = [
    ("REPUBLICANOS", "2015-02-01", "2017-07-31"),
    ("DEM", "2017-08-01", "2022-02-23"),
    ("UNIÃO", "2022-02-24", "2025-11-10"),
    ("REPUBLICANOS", "2025-11-12", None),
]
SOBREPOSICAO_DA_CAMARA = [
    # (idLegislatura, dataHora, siglaPartido, situacao, descricaoStatus)
    (57, "2015-02-01T00:00", "PRB", "Exercício", "Entrada - Posse de Eleito Titular"),
    (57, "2017-08-01T00:00", "DEM", "Exercício", "Alteração de partido"),
    (57, "2022-02-23T00:00", "UNIÃO", "Exercício", "Alteração de partido"),
]
# O numero que a fonte publica, e que o Ruling 142 exige in vivo: 3 transicoes.
TROCAS_COM_AS_DUAS_FONTES = 3
PARTIDOS_COM_AS_DUAS_FONTES = ["REPUBLICANOS", "DEM", "UNIÃO", "REPUBLICANOS"]


def _pessoa_das_duas_casas(banco, codigo, id_camara, nome):
    coleta_cadastro = _coleta(banco, senado.FONTE, senado.RECURSO_SENADORES, 1)
    pessoa = _pessoa(banco, nome, "senado", codigo, coleta_cadastro)
    banco.execute(
        "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, "
        "coleta_id) values (%s, 'camara', %s, 1.0, 'fonte_direta', %s)",
        (pessoa, id_camara, coleta_cadastro))
    return pessoa


@pytest.mark.parametrize("senado_antes", [True, False], ids=["senado_antes", "camara_antes"])
def test_a_filiacao_derivada_que_descreve_a_mesma_do_senado_nao_fica(banco, tmp_raw, senado_antes):
    """Ruling 142, o achado G1: o `inicio` da Camara TAMBEM e inferido, e esta na chave unica.

    Com a precedencia so no `on conflict`, as duas linhas entravam (as chaves nao colidem) e a view
    publicava uma troca que nunca houve. A assertiva e o NUMERO da fonte, nas duas ordens de carga.
    """
    pessoa = _pessoa_das_duas_casas(banco, "5672", "204400", "ALAN RICK MIRANDA")
    do_senado = _gravar_filiacoes(banco, "5672", "ALAN RICK MIRANDA", SOBREPOSICAO_DO_SENADO)
    da_camara = _gravar_historico(banco, "204400", _payload_historico("204400", SOBREPOSICAO_DA_CAMARA))
    for coleta in ((do_senado, da_camara) if senado_antes else (da_camara, do_senado)):
        load.carregar_filiacoes(banco, coleta)
    with banco.cursor() as c:
        c.execute("select trocas, partidos from vw_trocas_partido where pessoa_id = %s", (pessoa,))
        trocas, partidos = c.fetchone()
        c.execute("select co.fonte, count(*) from filiacao f join coleta co on co.id = f.coleta_id "
                  "where f.pessoa_id = %s group by 1 order by 1", (pessoa,))
        por_fonte = dict(c.fetchall())
    # o numero que a FONTE publica, nas duas ordens, e nao o da soma das linhas
    assert (trocas, partidos) == (TROCAS_COM_AS_DUAS_FONTES, PARTIDOS_COM_AS_DUAS_FONTES)
    # `PRB` e a UNIÃO derivada sairam; o que sobrou e tudo do Senado
    assert por_fonte == {senado.FONTE: len(SOBREPOSICAO_DO_SENADO)}


def test_re_filiacao_com_intervalo_sobrevive_ao_casamento_por_sobreposicao(banco, tmp_raw):
    """Periodos DISJUNTOS do mesmo partido sao dois fatos, nao duplicata: 64 pares medidos na base.

    E o fato que a Tarefa 13 existe para contar (o Ruling 129 mediu 36 pessoas voltando a um partido
    anterior). Se o casamento por sobreposicao comesse o intervalo, a tarefa perderia o seu numero.
    """
    pessoa = _pessoa_das_duas_casas(banco, "9201", "204401", "SENADOR QUE VOLTOU")
    # o Senado publica A, B, A com INTERVALO, e a Camara deriva a MESMA sequencia com outro inicio
    do_senado = _gravar_filiacoes(banco, "9201", "SENADOR QUE VOLTOU", [
        ("A", "2011-01-01", "2015-01-01"), ("B", "2015-01-02", "2019-01-01"),
        ("A", "2019-01-02", None)])
    da_camara = _gravar_historico(banco, "204401", _payload_historico("204401", [
        (57, "2011-01-03T00:00", "A", "Exercício", "Entrada - Posse de Eleito Titular"),
        (57, "2015-01-05T00:00", "B", "Exercício", "Alteração de partido"),
        (57, "2019-01-05T00:00", "A", "Exercício", "Alteração de partido"),
    ]))
    load.carregar_filiacoes(banco, do_senado)
    load.carregar_filiacoes(banco, da_camara)
    with banco.cursor() as c:
        c.execute("select trocas, partidos from vw_trocas_partido where pessoa_id = %s", (pessoa,))
        assert c.fetchone() == (2, ["A", "B", "A"])
        c.execute("select partido, inicio, fim from filiacao where pessoa_id = %s order by inicio",
                  (pessoa,))
        linhas = [(p, str(i), str(f) if f else None) for p, i, f in c.fetchall()]
    # as TRES do Senado, e o retorno ao A continua la como terceira linha
    assert linhas == [("A", "2011-01-01", "2015-01-01"), ("B", "2015-01-02", "2019-01-01"),
                      ("A", "2019-01-02", None)]


def test_periodo_disjunto_de_fontes_diferentes_nao_e_apagado(banco, tmp_raw):
    """A regra olha SOBREPOSICAO, nao "a outra fonte tem alguma linha desta pessoa".

    Medido: casar por `pessoa_id` sozinho apagaria 41 linhas da Camara e tiraria da pessoa 9028 onze
    anos de PSDB (2012 a 2024) que nenhuma outra linha cobre. Este teste fixa o contrario.
    """
    pessoa = _pessoa_das_duas_casas(banco, "9028", "204402", "SENADOR COM HISTORIA SO NA CAMARA")
    do_senado = _gravar_filiacoes(banco, "9028", "SENADOR COM HISTORIA SO NA CAMARA", [
        ("PL", "2024-03-27", None)])
    da_camara = _gravar_historico(banco, "204402", _payload_historico("204402", [
        (57, "2012-10-16T00:00", "PSDB", "Exercício", "Entrada - Posse de Eleito Titular"),
    ]))
    load.carregar_filiacoes(banco, do_senado)
    assert load.carregar_filiacoes(banco, da_camara) == 1
    with banco.cursor() as c:
        c.execute("select partido, inicio from filiacao where pessoa_id = %s order by inicio", (pessoa,))
        # o PSDB de 2012, que SO a Camara tem, fica: ele nao sobrepoe o PL de 2024
        assert [(p, str(i)) for p, i in c.fetchall()] == [("PSDB", "2012-10-16"), ("PL", "2024-03-27")]


def test_a_filiacao_do_senado_apaga_a_derivada_que_chegou_antes(banco, tmp_raw, caplog):
    """A outra direcao: quando a derivada JA ESTA no banco, ela e apagada, nao mantida.

    E o que faz o resultado nao depender da ordem, e o `test_a_filiacao_derivada...[camara_antes]`
    cobre o mesmo pelo numero da view; aqui a assertiva e sobre a linha e sobre o log.
    """
    pessoa = _pessoa_das_duas_casas(banco, "5673", "204403", "SENADOR DA ORDEM INVERSA")
    da_camara = _gravar_historico(banco, "204403", _payload_historico("204403", [
        (57, "2015-02-01T00:00", "PRB", "Exercício", "Entrada - Posse de Eleito Titular"),
        (57, "2017-08-01T00:00", "DEM", "Exercício", "Alteração de partido"),
    ]))
    load.carregar_filiacoes(banco, da_camara)
    assert banco.execute("select count(*) from filiacao where pessoa_id = %s", (pessoa,)).fetchone()[0] == 2
    do_senado = _gravar_filiacoes(banco, "5673", "SENADOR DA ORDEM INVERSA", [
        ("REPUBLICANOS", "2015-02-01", "2017-07-31")])
    with caplog.at_level("WARNING"):
        load.carregar_filiacoes(banco, do_senado)
    assert "a linha ja gravada FOI apagada" in caplog.text
    with banco.cursor() as c:
        c.execute("select f.partido, co.fonte from filiacao f join coleta co on co.id = f.coleta_id "
                  "where f.pessoa_id = %s order by f.inicio", (pessoa,))
        # o PRB derivado saiu; o DEM derivado, que nao sobrepoe nada do Senado, ficou
        assert c.fetchall() == [("REPUBLICANOS", senado.FONTE), ("DEM", camara.FONTE_API)]


def test_a_ordem_do_aviso_nao_depende_da_ordem_que_o_returning_devolveu():
    """Achado N2: `_ordenado_para_log` nao tinha observador, e trocar por `list(casos)` passava tudo.

    A propriedade e a do Ruling 146, a mesma do `distinct on`: o que o operador le nao pode depender
    de uma escolha do plano de execucao. `delete ... returning` devolve as linhas SEM ordem nenhuma,
    entao duas execucoes da mesma carga poderiam imprimir o mesmo aviso em ordens diferentes, e
    `[:10]` faria pior, porque com mais de dez casos a ordem decide QUAIS dez o operador ve.

    A assertiva e invariancia por permutacao, e isso de proposito nao e uma copia da implementacao:
    qualquer ordenacao estavel por uma chave total satisfaz, e `list(casos)` nao satisfaz. As 24
    permutacoes do corpo abaixo sao exaustivas, entao nao ha sorte envolvida.

    O corpo tem `fim` NULO e `inicio` NULO de proposito: `None` nao compara com `date` em Python, e
    sem o `str` da chave a funcao estouraria com `TypeError` justamente no caso que o Ruling 141
    descreve (fim ausente).
    """
    casos = [
        (9001, "B", date(2015, 2, 1), None,
         "REPUBLICANOS", date(2015, 2, 1), date(2017, 7, 31), senado.FONTE),
        (9001, "A", date(2011, 1, 1), date(2015, 1, 1), "PT", date(2011, 1, 1), None, senado.FONTE),
        (9002, "C", None, date(2019, 1, 1), "PP", date(2018, 1, 1), None, senado.FONTE),
        (9001, "A", date(2015, 2, 1), date(2019, 1, 1), "PSB", date(2016, 1, 1), None, senado.FONTE),
    ]
    assert len({(c[0], str(c[2]), c[1]) for c in casos}) == len(casos), "o corpo tem chave repetida"

    esperado = load._ordenado_para_log(list(casos))
    assert Counter(map(repr, esperado)) == Counter(map(repr, casos)), "a funcao perdeu ou criou linha"
    for permutacao in permutations(casos):
        assert load._ordenado_para_log(list(permutacao)) == esperado, (
            f"a ordem do aviso mudou com a ordem de entrada: {permutacao}")


def test_o_aviso_do_Ruling_142_nomeia_a_fonte_de_CADA_lado_nas_duas_direcoes(banco, tmp_raw, caplog):
    """Achado N3: na direcao que APAGA, o aviso prendia a fonte no lado errado da frase.

    O `returning` dos dois `delete` devolve UMA fonte, a da linha ja GRAVADA, e qual metade da frase
    ela descreve depende da direcao. A frase antiga colava essa fonte sempre na SEGUNDA metade, entao
    no lado que apaga ela dizia "de camara_api" sobre o par que vinha do Senado: fonte errada sobre
    pessoa nomeada, no aviso que existe exatamente para o humano conferir a decisao.

    As duas direcoes aqui dao a MESMA frase, e isso e a propriedade: o mesmo fato, nomeado igual, com
    a Camara (que DEDUZ o fim) de um lado e o Senado (que o PUBLICA) do outro, seja qual for a ordem
    de chegada. O que muda entre as duas e o rotulo, e o teste afirma os dois.
    """
    frase = ("PRB 2015-02-01..2017-08-01 de camara_api "
             "contra REPUBLICANOS 2015-02-01..2017-07-31 de senado_api")

    # 1. direcao que APAGA: a derivada ja esta gravada e o Senado chega
    _pessoa_das_duas_casas(banco, "9108", "999108", "PARLAMENTAR DA FONTE NO AVISO, CAMARA ANTES")
    da_camara = _gravar_historico(banco, "999108", _payload_historico("999108", [
        (57, "2015-02-01T00:00", "PRB", "Exercício", "Entrada - Posse de Eleito Titular"),
        (57, "2017-08-01T00:00", "DEM", "Exercício", "Alteração de partido"),
    ]))
    load.carregar_filiacoes(banco, da_camara)
    do_senado = _gravar_filiacoes(banco, "9108", "PARLAMENTAR DA FONTE NO AVISO, CAMARA ANTES", [
        ("REPUBLICANOS", "2015-02-01", "2017-07-31")])
    with caplog.at_level("WARNING"):
        load.carregar_filiacoes(banco, do_senado)
    assert "a linha ja gravada FOI apagada" in caplog.text
    assert frase in caplog.text, f"a frase do aviso mudou: {caplog.text}"
    caplog.clear()

    # 2. direcao que TIRA DO ESTAGIO: o Senado ja esta gravado e a derivada chega perdendo
    _pessoa_das_duas_casas(banco, "9109", "999109", "PARLAMENTAR DA FONTE NO AVISO, SENADO ANTES")
    outro_senado = _gravar_filiacoes(banco, "9109", "PARLAMENTAR DA FONTE NO AVISO, SENADO ANTES", [
        ("REPUBLICANOS", "2015-02-01", "2017-07-31")])
    load.carregar_filiacoes(banco, outro_senado)
    outra_camara = _gravar_historico(banco, "999109", _payload_historico("999109", [
        (57, "2015-02-01T00:00", "PRB", "Exercício", "Entrada - Posse de Eleito Titular"),
        (57, "2017-08-01T00:00", "DEM", "Exercício", "Alteração de partido"),
    ]))
    with caplog.at_level("WARNING"):
        load.carregar_filiacoes(banco, outra_camara)
    assert "esta coleta NAO grava a sua" in caplog.text
    assert frase in caplog.text, f"a frase do aviso mudou: {caplog.text}"


def test_a_mesma_fonte_com_dois_fim_na_mesma_chave_levanta_nomeando(banco, tmp_raw):
    """Ruling 144: a condicao que o Ruling 132 manda "parar e me dizer" tem de ser DETECTADA.

    Antes disso ela morria com `CardinalityViolation: ON CONFLICT DO UPDATE command cannot affect row
    a second time`, que nao e `ValueError` nem `LookupError`: `portal load` saia com traceback cru.
    Medido: ZERO casos nos 81 senadores e nos 673 deputados, entao a fixture e o unico caminho hoje.
    """
    coleta_cadastro = _coleta(banco, senado.FONTE, senado.RECURSO_SENADORES, 1)
    _pessoa(banco, "SENADOR CONTRADITORIO", "senado", "9999", coleta_cadastro)
    coleta = _gravar_filiacoes(banco, "9999", "SENADOR CONTRADITORIO", [
        ("A", "2011-01-01", "2015-01-01"), ("A", "2011-01-01", "2016-06-01")])
    with pytest.raises(ValueError, match="MESMA fonte") as erro:
        load.carregar_filiacoes(banco, coleta)
    assert "Ruling 92" in str(erro.value) and "2015-01-01" in str(erro.value)
    assert "2016-06-01" in str(erro.value) and "HUMANA" in str(erro.value)
    assert banco.execute("select count(*) from filiacao").fetchone()[0] == 0


def _chaves_do_distinct_on_do_orgao() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Le do proprio `ORGAO_UPSERT` o grupo do `distinct on` e a chave inteira do `order by`.

    Ler do SQL, e nao de uma copia escrita no teste, e o que faz a assertiva SEGUIR a implementacao:
    tirar coluna do `order by` muda a chave que o teste confere, em vez de o teste continuar olhando
    para uma lista que so ele conhece.
    """
    grupo = re.search(r"distinct on \(([^)]+)\)", load.ORGAO_UPSERT)
    ordem = re.search(r"order by ([^)]+)\)", load.ORGAO_UPSERT)
    assert grupo and ordem, "o `distinct on` de ORGAO_UPSERT perdeu o grupo ou o `order by`"
    limpar = lambda bruto: tuple(c.strip().removesuffix(" nulls last").strip()
                                 for c in bruto.split(","))
    return limpar(grupo.group(1)), limpar(ordem.group(1))


def test_a_ordenacao_do_distinct_on_do_orgao_e_TOTAL_no_estagio(banco, tmp_raw, monkeypatch):
    """Achado B2 pelo Ruling 146: a assertiva e PROPRIEDADE da ordenacao, nao o vencedor que saiu.

    A primeira forma deste teste afirmava QUAL nome foi publicado, e por isso era instavel: sem o
    desempate, quem vence o `distinct on` e escolha do plano de execucao, e o mutante que tira o
    desempate MORREU numa rodada e SOBREVIVEU na seguinte sem nada mudar entre as duas. Pela regra do
    Ruling 146 isso conta como SOBREVIVEU, porque gate que as vezes nao dispara nao e gate.

    A propriedade que torna o `distinct on` deterministico e esta: dentro de um grupo, nao existem
    duas linhas do estagio EMPATADAS na chave de ordenacao INTEIRA. Com empate, qualquer uma das duas
    pode vencer e quem decide e o planejador; sem empate, o vencedor e o mesmo em toda execucao, em
    todo plano e em toda versao do Postgres. Nenhuma das assertivas abaixo depende de qual linha
    venceu, entao tirar o desempate reprova SEMPRE, e nao as vezes.

    O estagio conferido e o REAL: as linhas sao capturadas do `_stage_e_copia` que a propria carga
    chama, sem reconstruir a normalizacao aqui.

    A fixture traz o dia em que a fonte publica dois nomes para a mesma chave. Medido em 2026-11-06:
    ZERO grupos ambiguos nos quatro corpos reais (49 bancadas na L56, 36 na L57, 426 comissoes do
    Senado e 215 orgaos do CSV), e regra sem caso nao e medida.
    """
    capturado = []
    original = load._stage_e_copia

    def espiao(conn, tabela, colunas, linhas):
        linhas = list(linhas)
        if tabela == "stage_orgao":
            capturado.extend(linhas)
        return original(conn, tabela, colunas, iter(linhas))

    monkeypatch.setattr(load, "_stage_e_copia", espiao)

    coleta_cadastro = _coleta(banco, camara.FONTE, camara.RECURSO, 1)
    _pessoa(banco, "DEPUTADO 999007", "camara", "999007", coleta_cadastro)
    base = {"uriOrgao": "https://dadosabertos.camara.leg.br/api/v2/orgaos/7777",
            "siglaOrgao": "CPIX", "nomePublicacaoOrgao": "CPIX",
            "uriDeputado": "https://dadosabertos.camara.leg.br/api/v2/deputados/999007",
            "nomeDeputado": "DEPUTADO 999007", "siglaPartido": "PT", "siglaUF": "DF",
            "dataInicio": "2023-08-23", "dataFim": ""}
    nomes = ("Zeta, o nome que a fonte publica depois", "Alfa, o nome que a fonte publica antes")
    linhas = [base | {"nomeOrgao": nomes[0], "cargo": "Titular"},
              base | {"nomeOrgao": nomes[1], "cargo": "Suplente"}]
    df = pl.from_dicts(linhas).cast(pl.String)
    camara.validar_orgaos_deputados(df, minimo_linhas=len(linhas))
    coleta = raw.gravar(banco, camara.FONTE, camara.recurso_orgaos_deputados(57),
                        camara.URL_ORGAOS_DEPUTADOS.format(legislatura=57), df)
    assert load.carregar_orgaos_deputados(banco, coleta) == 2

    grupo, ordem = _chaves_do_distinct_on_do_orgao()
    desconhecidas = set(grupo + ordem) - set(load.COLUNAS_DO_ORGAO)
    assert not desconhecidas, f"coluna fora do estagio no `distinct on`: {sorted(desconhecidas)}"
    assert ordem[:len(grupo)] == grupo, "o `order by` tem de comecar pelo grupo do `distinct on`"
    posicao = {coluna: i for i, coluna in enumerate(load.COLUNAS_DO_ORGAO)}
    chave = lambda linha, colunas: tuple(linha[posicao[c]] for c in colunas)

    # 1. a fixture REPRODUZ o dia ambiguo: duas linhas do estagio no mesmo grupo. Sem esta assertiva
    #    a de baixo passaria por vacuidade, e o mutante do desempate sobreviveria de novo.
    grupos = {}
    for linha in capturado:
        grupos.setdefault(chave(linha, grupo), []).append(linha)
    assert sorted(len(v) for v in grupos.values()) == [2], (
        f"a fixture deixou de produzir um grupo ambiguo: {grupos}")

    # 2. A PROPRIEDADE: a ordenacao e TOTAL, ou seja nenhum par empatado na chave inteira. Com o
    #    `order by` reduzido ao grupo, as duas linhas empatam e esta assertiva falha em toda rodada.
    for linhas_do_grupo in grupos.values():
        chaves = [chave(linha, ordem) for linha in linhas_do_grupo]
        assert len(set(chaves)) == len(chaves), (
            f"duas linhas empatadas na chave de ordenacao {ordem}: {sorted(chaves)}")

    # 3. o grupo colapsou numa linha so, com um dos dois nomes publicados (qual, o teste nao afirma)
    with banco.cursor() as c:
        c.execute("select nome from orgao where sistema = 'camara' and id_externo = '7777'")
        gravadas = c.fetchall()
    assert len(gravadas) == 1 and gravadas[0][0] in nomes


def test_periodos_que_apenas_se_TOCAM_nao_sao_a_mesma_filiacao(banco, tmp_raw):
    """A fronteira do periodo e MEIO ABERTA, `[inicio, fim)`, e esta assertiva e a que fixa isso.

    Medido em 2026-11-06: ZERO pares entre fontes, do mesmo partido, que apenas se tocam (o `fim` de
    um igual ao `inicio` do outro), e 684 pares assim DENTRO de cada fonte, que a regra nem compara.
    Com a fronteira fechada (`<=`), o par que se toca casaria e a linha da Camara seria APAGADA, e
    com ela o periodo que vai do `fim` publicado pelo Senado para frente, que o Senado nao cobre. E a
    mesma perda que o casamento por pessoa sozinho causaria, e por isso a fronteira fica aberta.
    """
    pessoa = _pessoa_das_duas_casas(banco, "9301", "204404", "SENADOR DO PERIODO QUE TOCA")
    do_senado = _gravar_filiacoes(banco, "9301", "SENADOR DO PERIODO QUE TOCA", [
        ("A", "2011-01-01", "2015-01-01")])
    da_camara = _gravar_historico(banco, "204404", _payload_historico("204404", [
        (57, "2015-01-01T00:00", "A", "Exercício", "Entrada - Posse de Eleito Titular"),
        (57, "2019-01-01T00:00", "B", "Exercício", "Alteração de partido"),
    ]))
    load.carregar_filiacoes(banco, do_senado)
    assert load.carregar_filiacoes(banco, da_camara) == 2
    with banco.cursor() as c:
        c.execute("select f.partido, f.inicio, f.fim, co.fonte from filiacao f "
                  "join coleta co on co.id = f.coleta_id where f.pessoa_id = %s "
                  "order by f.inicio, f.partido", (pessoa,))
        linhas = [(p, str(i), str(f) if f else None, fo) for p, i, f, fo in c.fetchall()]
    # as duas de A ficam: a do Senado cobre ate 2015-01-01, e a da Camara cobre dali para frente
    assert linhas == [
        ("A", "2011-01-01", "2015-01-01", senado.FONTE),
        ("A", "2015-01-01", "2019-01-01", camara.FONTE_API),
        ("B", "2019-01-01", None, camara.FONTE_API),
    ]
