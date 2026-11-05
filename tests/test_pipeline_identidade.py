"""Pipeline de identidade (Tarefa 8): quem decide que o deputado X e o candidato Y e a mesma pessoa.

Dois tipos de dado, de proposito. A base de fixtures reais (50 deputados da Camara, 400 candidatos do
TSE 2026 de SP e RJ) prova o pipeline ponta a ponta. Os casos montados a mao provam o portao de
seguranca: homonimo de data diferente tem score 1,0 e so a data o impede de virar aceite.
"""
import os
import threading
import time
from datetime import date
from pathlib import Path

import polars as pl
import psycopg
import pytest

from portal import db, raw
from portal.pipeline import identidade, load
from portal.sources import camara, senado, tse

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def banco(conn, sql_dir):
    db.migrate(conn, sql_dir)
    return conn


def _como_no_tse(d: date) -> str:
    return d.strftime("%d/%m/%Y")


@pytest.fixture
def base_camara_e_tse2026(banco, tmp_raw, amostra_camara, zip_amostra):
    """50 deputados reais da Camara contra 400 candidaturas do TSE 2026 (formato real), pelo pipeline.

    As duas amostras reais nao se cruzam (os 50 primeiros deputados em ordem alfabetica, de qualquer UF,
    contra so SP e RJ: medido, zero pares). Entao as 50 primeiras linhas do TSE viram candidatura dos
    50 deputados, por construcao, com o desfecho decidido AQUI e nao pelo resolver:
      tipo 0 a 7 (40 deputados): mesmo nome e mesma data, aceite esperado
      tipo 8     (5):            mesmo nome, mesmo ano, mes diferente: homonimo, fila esperada
      tipo 9     (5):            sem candidatura: sem candidato esperado
    As outras 350 linhas ficam como estao, ruido real de outros candidatos.
    """
    deputados = camara.parse_deputados(amostra_camara)
    cid_dep = raw.gravar(banco, camara.FONTE, camara.RECURSO, camara.URL_DEPUTADOS, deputados)
    load.carregar_camara_deputados(banco, cid_dep)
    df = tse.parse_candidatos(zip_amostra)
    linhas = []
    for i, dep in enumerate(deputados.sort("uri").iter_rows(named=True)):
        tipo = i % 10
        if tipo == 9:
            continue
        nasc = date.fromisoformat(dep["dataNascimento"])
        if tipo == 8:
            nasc = nasc.replace(month=nasc.month % 12 + 1, day=min(nasc.day, 28))
        linhas.append(df.row(i, named=True) | {
            "DS_CARGO": "DEPUTADO FEDERAL", "NM_CANDIDATO": dep["nomeCivil"],
            "DT_NASCIMENTO": _como_no_tse(nasc), "SQ_CANDIDATO": f"9000{i:04d}"})
    montado = pl.concat([pl.DataFrame(linhas, schema=df.schema), df.slice(50)])
    cid_tse = raw.gravar(banco, tse.FONTE, "consulta_cand_2026", "u", montado)
    load.carregar_tse_candidatos(banco, cid_tse)
    return banco


def _coleta(conn, fonte: str = "x") -> int:
    return db.registrar_coleta(conn, fonte, "y", "u", "p", "ok", 0, None)


# O cenario que oito rodadas precisaram: uma pessoa, uma candidatura de mesmo nome, e a data como
# unica variavel. Os dois helpers abaixo existem para que o teste diga o que esta exercitando em vez
# de repetir a montagem.
NOME_PADRAO = "JOSE CARLOS DA SILVA"
NASC_PADRAO = date(1970, 1, 1)


def _pessoa_padrao(conn, id_externo: str = "100", nasc: date = NASC_PADRAO) -> int:
    return _pessoa(conn, NOME_PADRAO, nasc, id_externo)


def _republicar_data(conn, candidatura_id: int, nova_data: date, ano: int, sistema: str):
    """O TSE republica a candidatura com outra data e a rodada reavalia. Devolve o `Resumo`."""
    conn.execute("update candidatura set nascimento = %s where id = %s", (nova_data, candidatura_id))
    return identidade.resolver(conn, sistema, ano)


def _rebaixar(conn, candidatura_id: int, *, nova_data: date, ano: int = 2026, sistema: str = "camara"):
    """A data republicada DIVERGE da do registro: o aceite perde a confirmacao e e rebaixado."""
    return _republicar_data(conn, candidatura_id, nova_data, ano, sistema)


def _reativar(conn, candidatura_id: int, *, data_correta: date = NASC_PADRAO, ano: int = 2026,
              sistema: str = "camara"):
    """O TSE CORRIGE a data e ela volta a confirmar: a decisao `perdida` reativa.

    Mesma mecanica do `_rebaixar`, nome oposto de proposito: usar um pelo outro faz o teste dizer o
    contrario do que exercita, e tres sitios liam como rebaixamento o que era recuperacao.
    """
    return _republicar_data(conn, candidatura_id, data_correta, ano, sistema)


def _pessoa(conn, nome, nasc, id_externo, sistema="camara") -> int:
    cid = _coleta(conn, "camara_teste")
    pid = conn.execute("insert into pessoa (nome_civil, nascimento, coleta_id) values (%s, %s, %s) returning id",
                       (nome, nasc, cid)).fetchone()[0]
    conn.execute("insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, coleta_id) "
                 "values (%s, %s, %s, 1, 'fonte_direta', %s)", (pid, sistema, id_externo, cid))
    return pid


def _candidatura(conn, nome, nasc, sq, *, ano=2026, cargo="DEPUTADO FEDERAL", uf="SP") -> int:
    return conn.execute(
        "insert into candidatura (ano, turno, cargo, uf, sg_ue, sq_candidato, nome_civil, nascimento, coleta_id) "
        "values (%s, 1, %s, %s, %s, %s, %s, %s, %s) returning id",
        (ano, cargo, uf, uf, sq, nome, nasc, _coleta(conn, "tse_teste"))).fetchone()[0]


def _ids_tse(conn):
    return conn.execute("select id_externo, pessoa_id, metodo, revisor, candidatura_id "
                        "from pessoa_identificador where sistema = 'tse' order by id_externo").fetchall()


def _fila(conn):
    return conn.execute("select id, sistema, id_externo, candidatura_id, score, estado from fila_identidade "
                        "order by id").fetchall()


def _decisoes(conn):
    return conn.execute("select sistema, id_externo, candidatura_id, pessoa_id, metodo, estado, revisor "
                        "from identidade_decisao order by id_externo, candidatura_id").fetchall()


# ------------------------------------------------------------------ plano: os quatro testes, corrigidos

def test_todo_registro_cai_em_exatamente_um_balde(base_camara_e_tse2026):
    # Ruling 47: a soma cobre os quatro campos, e o total e o de registros do sistema, nao um literal
    total = base_camara_e_tse2026.execute(
        "select count(*) from pessoa_identificador where sistema = 'camara'").fetchone()[0]
    assert total == 50
    r = identidade.resolver(base_camara_e_tse2026, "camara", 2026)
    assert r.aceites + r.fila + r.rejeicoes + r.sem_candidato + r.ja_decididos == total
    # o desfecho de cada deputado foi decidido na construcao da base, nao pelo resolver (ver a fixture)
    assert (r.aceites, r.fila, r.rejeicoes, r.sem_candidato, r.ja_decididos) == (40, 5, 0, 5, 0)


def test_todo_aceite_tem_data_de_nascimento_igual(base_camara_e_tse2026):
    # Ruling 69: a invariante roda sobre `identidade_decisao`, que tem uma linha por PAR em toda
    # eleicao, e nao sobre `pessoa_identificador`, que so cobre a primeira eleicao de cada pessoa.
    # Hoje a base tem uma eleicao so e as duas consultas empatam; deixam de empatar no dia em que a
    # segunda entrar, e e por isso que a assercao de maior volume nao pode ser a do identificador.
    r = identidade.resolver(base_camara_e_tse2026, "camara", 2026)
    assert r.aceites > 0   # sem aceite a consulta abaixo passaria vazia
    with base_camara_e_tse2026.cursor() as c:
        c.execute("""select count(*), count(*) filter (where p.nascimento is distinct from ca.nascimento)
                     from identidade_decisao d
                     join candidatura ca on ca.id = d.candidatura_id
                     join pessoa p on p.id = d.pessoa_id
                     where d.metodo = 'nome_nascimento' and d.estado = 'ativa'""")
        juntados, divergentes = c.fetchone()
        c.execute("select count(*) from identidade_decisao where metodo = 'nome_nascimento' "
                  "and estado = 'ativa'")
        aceitos = c.fetchone()[0]
    assert divergentes == 0
    # uma decisao ativa por aceite: se o lote gravasse uma linha por pessoa, ou nenhuma, isto quebra
    assert juntados == aceitos == r.aceites


def test_cada_aceite_da_base_grande_deixa_uma_linha_de_decisao(base_camara_e_tse2026):
    """Lacuna medida pelo revisor: nenhum teste asseverava isso na base de 40 aceites.

    Todas as assercoes sobre `identidade_decisao` rodavam em bases de 1 ou 2 linhas, onde um erro de
    lote (uma linha por PESSOA em vez de uma por PAR, ou o `executemany` recebendo so o primeiro
    registro) passaria sem ninguem notar.
    """
    conn = base_camara_e_tse2026
    r = identidade.resolver(conn, "camara", 2026)
    assert r.aceites == 40
    assert conn.execute(
        "select count(*), count(distinct (d.sistema, d.id_externo, d.candidatura_id)), "
        "count(distinct d.pessoa_id), count(distinct d.candidatura_id) from identidade_decisao d "
        "where d.metodo = 'nome_nascimento' and d.estado = 'ativa'").fetchone() == (40, 40, 40, 40)
    # e cada linha e o par que a rodada aceitou: registro certo, data confirmada, as duas coletas
    assert conn.execute(
        "select count(*) from identidade_decisao d "
        "join candidatura c on c.id = d.candidatura_id "
        "join pessoa p on p.id = d.pessoa_id "
        "join pessoa_identificador i on i.sistema = d.sistema and i.id_externo = d.id_externo "
        "where d.estado = 'ativa' and i.pessoa_id = d.pessoa_id and p.nascimento = c.nascimento "
        "and d.coleta_id = c.coleta_id and d.coleta_registro_id = i.coleta_id").fetchone()[0] == 40


def test_decisao_humana_nao_e_sobrescrita(base_camara_e_tse2026):
    # Teste 3 do plano, com o nome e o invariante originais e o CORPO reescrito: ele media
    # `pessoa_identificador`, que desde o Ruling 69 nao e onde o fato mora, e por isso nao caia na
    # mutacao de imutabilidade humana. A linha de decisao inteira e comparada antes e depois, entao
    # metodo, estado, confianca, revisor e os dois instantes entram na assercao.
    conn = base_camara_e_tse2026
    identidade.resolver(conn, "camara", 2026)
    fila_id, id_externo, cand = conn.execute(
        "select id, id_externo, candidatura_id from fila_identidade order by id limit 1").fetchone()
    identidade.aprovar(conn, fila_id=fila_id, candidatura_id=cand, revisor="gabriel")
    linha = ("select pessoa_id, metodo, estado, confianca, score, revisor, revisado_em, estado_em "
             "from identidade_decisao where id_externo = %s and candidatura_id = %s")
    antes = conn.execute(linha, (id_externo, cand)).fetchone()
    assert (antes[1], antes[2], antes[5]) == ("humano", "ativa", "gabriel")
    identidade.resolver(conn, "camara", 2026)   # roda de novo
    assert conn.execute(linha, (id_externo, cand)).fetchone() == antes
    assert conn.execute("select estado, revisor from fila_identidade where id = %s",
                        (fila_id,)).fetchone() == ("aprovado", "gabriel")
    assert conn.execute("select pessoa_id from candidatura where id = %s", (cand,)).fetchone()[0] == antes[0]
    assert conn.execute("select candidatura_id, revisor from pessoa_identificador "
                        "where revisor is not null").fetchall() == [(cand, "gabriel")]


# ------------------------------------------------------------------ o portao da data de nascimento

def test_homonimo_de_data_diferente_nao_vira_aceite_mesmo_com_score_cheio(banco):
    _pessoa_padrao(banco, "100")
    cand = _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 5, 5), "S1")
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.aceites, r.fila) == (0, 1)
    assert _ids_tse(banco) == []
    _, sistema, id_externo, candidatura_id, score, estado = _fila(banco)[0]
    assert (sistema, id_externo, candidatura_id, estado) == ("camara", "100", cand, "pendente")
    # o score sozinho aceitaria (literal de proposito, nao a constante): so a data barra
    assert float(score) >= 0.95


def test_candidatura_sem_data_nao_vira_aceite(banco):
    _pessoa(banco, "MARIA APARECIDA SOUZA", date(1970, 1, 1), "100")
    _candidatura(banco, "MARIA APARECIDA SOUZA", None, "S1")
    r = identidade.resolver(banco, "camara", 2026)
    # sem data na candidatura nao ha chave de bloqueio: o registro nem encontra candidato
    assert (r.aceites, r.fila, r.sem_candidato) == (0, 0, 1)
    assert _ids_tse(banco) == []


def test_pessoa_sem_data_nao_vira_aceite_e_o_candidato_vai_para_a_fila(banco):
    _pessoa(banco, "MARIA APARECIDA SOUZA", None, "100")
    _candidatura(banco, "MARIA APARECIDA SOUZA", date(1970, 1, 1), "S1")
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.aceites, r.fila) == (0, 1)
    assert _ids_tse(banco) == []
    assert float(_fila(banco)[0][4]) >= 0.95


def test_controle_positivo_data_igual_aceita_e_grava_a_proveniencia(banco):
    pid = _pessoa_padrao(banco, "100")
    cand = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.aceites, r.fila, r.rejeicoes, r.sem_candidato) == (1, 0, 0, 0)
    assert _ids_tse(banco) == [("2026:1:SP:S1", pid, "nome_nascimento", None, cand)]
    assert banco.execute("select pessoa_id from candidatura where id = %s", (cand,)).fetchone()[0] == pid
    assert _fila(banco) == []
    confianca, coleta = banco.execute("select confianca, coleta_id from pessoa_identificador "
                                      "where sistema = 'tse'").fetchone()
    assert float(confianca) >= 0.95
    assert coleta == banco.execute("select coleta_id from candidatura where id = %s", (cand,)).fetchone()[0]


def test_candidatura_de_outro_cargo_ou_outro_ano_nao_e_candidata(banco):
    _pessoa_padrao(banco, "100")
    _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1", cargo="DEPUTADO ESTADUAL")
    _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S2", ano=2022)
    _candidatura(banco, "ABCD EFGH", date(1999, 9, 9), "S3")   # o cargo existe no ano, mas nao e este nome
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.aceites, r.fila, r.sem_candidato) == (0, 0, 1)


def test_dois_deputados_identicos_nao_levam_a_mesma_candidatura(banco):
    # duplicata na base: o mesmo nome e a mesma data em dois registros. A candidatura e uma so.
    _pessoa_padrao(banco, "100")
    _pessoa_padrao(banco, "101")
    _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.aceites, r.fila) == (1, 1)
    assert len(_ids_tse(banco)) == 1


def test_rejeicao_nao_grava_nada(banco):
    _pessoa(banco, "ZZZZ QQQQ", date(1970, 1, 1), "100")
    _candidatura(banco, "ABCD EFGH", date(1970, 1, 1), "S1")   # mesma data, nome sem relacao
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.aceites, r.fila, r.rejeicoes, r.sem_candidato) == (0, 0, 1, 0)
    assert _ids_tse(banco) == [] and _fila(banco) == []


# ------------------------------------------------------------------ Senado (Ruling 55)

def _carregar_senadores(conn, com_detalhe: bool):
    lista = (FIXTURES / "senado_lista_atual.json").read_bytes()
    load.carregar_senado_senadores(conn, raw.gravar(
        conn, senado.FONTE, senado.RECURSO_SENADORES, senado.BASE + "/senador/lista/atual",
        senado.parse_lista_atual(lista)))
    if com_detalhe:
        detalhe = (FIXTURES / "senado_detalhe_5672.json").read_bytes()
        load.carregar_senado_detalhe(conn, raw.gravar(
            conn, senado.FONTE, "detalhe_5672", senado.BASE + "/senador/5672", senado.parse_detalhe(detalhe)))


def test_senado_aceita_quando_a_pessoa_tem_nascimento(banco, tmp_raw):
    _carregar_senadores(banco, com_detalhe=True)
    assert banco.execute("select nascimento from pessoa p join pessoa_identificador i on i.pessoa_id = p.id "
                         "where i.sistema = 'senado' and i.id_externo = '5672'").fetchone()[0] == date(1976, 10, 23)
    cand = _candidatura(banco, "ALAN RICK MIRANDA", date(1976, 10, 23), "S5672", cargo="SENADOR", uf="AC")
    r = identidade.resolver(banco, "senado", 2026)
    assert (r.aceites, r.fila, r.rejeicoes, r.sem_candidato) == (1, 0, 0, 80)
    linha = _ids_tse(banco)
    assert len(linha) == 1 and linha[0][2:] == ("nome_nascimento", None, cand)


def test_senado_sem_nascimento_na_pessoa_vai_para_a_fila_e_nao_vira_aceite(banco, tmp_raw):
    # o mesmo senador, a mesma candidatura, so que a coleta do detalhe nao aconteceu: o portao tem de
    # fechar. Este teste e o anterior separam "portao armado" de "portao sempre fechado".
    _carregar_senadores(banco, com_detalhe=False)
    _candidatura(banco, "ALAN RICK MIRANDA", date(1976, 10, 23), "S5672", cargo="SENADOR", uf="AC")
    r = identidade.resolver(banco, "senado", 2026)
    assert (r.aceites, r.fila, r.rejeicoes, r.sem_candidato) == (0, 1, 0, 80)
    assert _ids_tse(banco) == []
    assert float(_fila(banco)[0][4]) >= 0.95


# ------------------------------------------------------------------ revisao humana

def _homonimo_na_fila(conn):
    """Pessoa 100 com um candidato homonimo de data divergente (vai para a fila). Devolve (pid, cand, fila_id)."""
    pid = _pessoa_padrao(conn, "100")
    cand = _candidatura(conn, "JOSE CARLOS DA SILVA", date(1970, 5, 5), "S1")
    identidade.resolver(conn, "camara", 2026)
    (fila_id,) = conn.execute("select id from fila_identidade").fetchone()
    return pid, cand, fila_id


def test_aprovar_grava_o_identificador_humano_e_a_candidatura(banco):
    pid, cand, fila_id = _homonimo_na_fila(banco)
    identidade.aprovar(banco, fila_id=fila_id, candidatura_id=cand, revisor="gabriel")
    assert _ids_tse(banco) == [("2026:1:SP:S1", pid, "humano", "gabriel", cand)]
    assert banco.execute("select pessoa_id from candidatura where id = %s", (cand,)).fetchone()[0] == pid
    estado, revisor, revisado = banco.execute(
        "select estado, revisor, revisado_em is not null from fila_identidade").fetchone()
    assert (estado, revisor, revisado) == ("aprovado", "gabriel", True)


def test_rodada_do_algoritmo_nao_rebaixa_nem_troca_decisao_humana(banco):
    """Imutabilidade da DECISAO humana, por par, contra o caminho de rebaixamento do Ruling 70.

    Escrito antes de estreitar a imutabilidade de registro para par (P-A da rodada 4): a protecao
    estava apoiada no salto do registro inteiro e nenhum teste falhava se uma decisao humana fosse
    rebaixada. Aqui o par humano fica exatamente na situacao que o rebaixamento persegue (decisao
    `ativa` desta eleicao, nao reconfirmada por esta rodada, com a candidatura republicada com outra
    data) e a rodada tem de passar ao lado dele: nem `perdida`, nem metodo, revisor ou pessoa
    trocados, nem identificador reescrito, nem o par decidido de volta na fila.
    """
    pid, cand, fila_id = _homonimo_na_fila(banco)
    identidade.aprovar(banco, fila_id=fila_id, candidatura_id=cand, revisor="gabriel")
    decisao_humana = _decisoes(banco)
    assert decisao_humana == [("camara", "100", cand, pid, "humano", "ativa", "gabriel")]
    identificador_humano = _ids_tse(banco)
    assert identificador_humano == [("2026:1:SP:S1", pid, "humano", "gabriel", cand)]
    # o TSE republica a candidatura com outra data (mesmo ano, entao o par continua no bloqueio):
    # fosse a decisao algoritmica, esta rodada a rebaixaria para `perdida`
    _rebaixar(banco, cand, nova_data=date(1970, 9, 9))
    identidade.resolver(banco, "camara", 2026)
    assert _decisoes(banco) == decisao_humana
    assert _ids_tse(banco) == identificador_humano
    assert float(banco.execute("select confianca from identidade_decisao").fetchone()[0]) == 1.0
    assert banco.execute("select pessoa_id from candidatura where id = %s", (cand,)).fetchone()[0] == pid
    assert [(f[3], f[5]) for f in _fila(banco)] == [(cand, "aprovado")]


def test_par_decidido_por_humano_nao_volta_a_ser_proposto_sem_o_item_de_fila(banco):
    """A imutabilidade por par apoia-se na DECISAO, e nao so no item de fila.

    O item e artefato operacional e pode desaparecer (UI futura, operador com SQL na mao, limpeza de
    fila). A decisao humana e o fato (Ruling 69), e e ela que tem de manter o par fora do bloqueio:
    sem isso, a mesma pessoa volta para a tela do revisor com o par que ele ja decidiu.
    """
    pid, cand, fila_id = _homonimo_na_fila(banco)
    identidade.aprovar(banco, fila_id=fila_id, candidatura_id=cand, revisor="gabriel")
    banco.execute("delete from fila_identidade where id = %s", (fila_id,))
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.ja_decididos, r.aceites, r.fila, r.itens_de_fila) == (1, 0, 0, 0)
    assert _fila(banco) == []
    assert _decisoes(banco) == [("camara", "100", cand, pid, "humano", "ativa", "gabriel")]


def test_aprovar_outra_candidatura_que_a_do_item_e_recusado(banco):
    # Ruling 71: o item da fila JA e o par; um id errado por um numa lista velha de UI nao publica nada
    _, c1, fila_id = _homonimo_na_fila(banco)
    c2 = _candidatura(banco, "JOSE C DA SILVA", date(1975, 3, 3), "S2")
    with pytest.raises(ValueError, match="nao e a do item"):
        identidade.aprovar(banco, fila_id=fila_id, candidatura_id=c2, revisor="gabriel")
    assert _ids_tse(banco) == []
    assert banco.execute("select estado, candidatura_id from fila_identidade").fetchone() == ("pendente", c1)
    assert banco.execute("select count(*) from identidade_decisao").fetchone()[0] == 0


def test_decisao_humana_vence_um_aceite_que_o_algoritmo_faria_depois(banco):
    # o humano aprovou o homonimo C1 (erro de digitacao da data no TSE). Depois aparece C2, que o
    # algoritmo aceitaria sozinho (data igual). A decisao humana nao pode ser tocada nem concorrida.
    pid, c1, fila_id = _homonimo_na_fila(banco)
    identidade.aprovar(banco, fila_id=fila_id, candidatura_id=c1, revisor="gabriel")
    c2 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S2")
    r = identidade.resolver(banco, "camara", 2026)
    # Ruling 79: o balde e do par mais recente, e o par de C2 foi para a fila (`casar` rebaixa o
    # aceite porque ha decisao humana em outro candidato do mesmo bloqueio)
    assert (r.aceites, r.fila, r.ja_decididos) == (0, 1, 0)
    assert _ids_tse(banco) == [("2026:1:SP:S1", pid, "humano", "gabriel", c1)]
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c2,)).fetchone()[0] is None


def test_aceite_do_algoritmo_nao_toma_a_candidatura_que_um_humano_deu_a_outra_pessoa(banco):
    # Q foi aprovada por humano para S1. O algoritmo, rodando para P (identica e de data igual a S1),
    # nao pode sobrescrever a linha de Q nem lhe tomar a candidatura: P vai para a fila.
    q, c1, fila_id = _homonimo_na_fila(banco)
    identidade.aprovar(banco, fila_id=fila_id, candidatura_id=c1, revisor="gabriel")
    banco.execute("update candidatura set nascimento = %s where id = %s", (date(1990, 9, 9), c1))
    _pessoa_padrao(banco, "200", nasc=date(1990, 9, 9))
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.aceites, r.fila, r.ja_decididos) == (0, 1, 1)
    assert _ids_tse(banco) == [("2026:1:SP:S1", q, "humano", "gabriel", c1)]
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c1,)).fetchone()[0] == q


def test_reprovar_fecha_o_par_e_ele_nao_volta_para_a_fila(banco):
    _, cand, fila_id = _homonimo_na_fila(banco)
    identidade.reprovar(banco, fila_id=fila_id, revisor="gabriel")
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.fila, r.aceites) == (0, 0)
    # sem candidato por decisao humana: balde proprio, nao "sem candidato"
    assert (r.reprovados, r.sem_candidato) == (1, 0)
    assert [(f[3], f[5]) for f in _fila(banco)] == [(cand, "reprovado")]
    assert _ids_tse(banco) == []
    assert banco.execute("select revisor from fila_identidade").fetchone()[0] == "gabriel"


def test_reprovar_grava_decisao_recusada_e_a_recusa_sobrevive_a_perda_do_item(banco):
    """Ruling 82: recusa e decisao, e a mais importante delas.

    Medido: `reprovar` escrevia so o estado do item, e o proprio desenho autoriza apagar item. Sem a
    linha de decisao, apagado o item e corrigida a data no TSE, a rodada seguinte dava
    `Resumo(aceites=1)` e PUBLICAVA o par que um humano havia recusado explicitamente.
    """
    pid = _pessoa_padrao(banco, "100")
    cand = _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 5, 5), "S1")
    identidade.resolver(banco, "camara", 2026)
    (fila_id,) = banco.execute("select id from fila_identidade").fetchone()
    identidade.reprovar(banco, fila_id=fila_id, revisor="gabriel")
    decisao = banco.execute(
        "select pessoa_id, metodo, estado, confianca, score, revisor, revisado_em is not null, "
        "estado_em is not null, coleta_id, coleta_registro_id from identidade_decisao").fetchone()
    assert decisao[:3] == (pid, "humano", "recusada")
    assert float(decisao[3]) == 0.0   # confianca 0 e o que o humano afirmou: nao sao a mesma pessoa
    assert float(decisao[4]) >= 0.95 and decisao[5:8] == ("gabriel", True, True)
    assert decisao[8] == banco.execute("select coleta_id from candidatura where id = %s",
                                       (cand,)).fetchone()[0]
    assert decisao[9] == banco.execute("select coleta_id from pessoa_identificador where sistema = 'camara'"
                                       ).fetchone()[0]
    # o item e artefato operacional: apagado ele, e com a data corrigida, a recusa tem de valer
    banco.execute("delete from fila_identidade where id = %s", (fila_id,))
    r = _reativar(banco, cand)
    assert (r.aceites, r.fila, r.itens_de_fila) == (0, 0, 0)
    assert banco.execute("select pessoa_id from candidatura where id = %s", (cand,)).fetchone()[0] is None
    assert banco.execute("select estado, revisor from identidade_decisao").fetchone() == ("recusada", "gabriel")
    assert _ids_tse(banco) == [] and _fila(banco) == []


def test_par_recusado_e_imutavel_para_o_algoritmo(banco):
    # `recusada` e imutavel como `humano/ativa`: nem reproposto, nem reavaliado, nem sobrescrito
    _pessoa_padrao(banco, "100")
    cand = _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 5, 5), "S1")
    identidade.resolver(banco, "camara", 2026)
    (fila_id,) = banco.execute("select id from fila_identidade").fetchone()
    identidade.reprovar(banco, fila_id=fila_id, revisor="gabriel")
    banco.execute("delete from fila_identidade where id = %s", (fila_id,))
    antes = _decisoes(banco)
    for _ in range(3):
        r = identidade.resolver(banco, "camara", 2026)
        assert (r.aceites, r.fila, r.rejeicoes, r.itens_de_fila) == (0, 0, 0, 0)
        assert _decisoes(banco) == antes
        assert _fila(banco) == []
    # sem par porque o humano recusou: o balde proprio, mesmo sem o item que o dizia
    assert (r.reprovados, r.sem_candidato, r.ja_decididos) == (1, 0, 0)


def test_decisao_so_vale_para_item_pendente_e_existente(banco):
    _, cand, fila_id = _homonimo_na_fila(banco)
    identidade.aprovar(banco, fila_id=fila_id, candidatura_id=cand, revisor="gabriel")
    with pytest.raises(ValueError, match="pendente"):
        identidade.reprovar(banco, fila_id=fila_id, revisor="outro")
    with pytest.raises(ValueError, match="pendente"):
        identidade.aprovar(banco, fila_id=fila_id, candidatura_id=cand, revisor="outro")
    with pytest.raises(LookupError):
        identidade.aprovar(banco, fila_id=fila_id + 999, candidatura_id=cand, revisor="gabriel")
    assert banco.execute("select revisor from fila_identidade").fetchone()[0] == "gabriel"


def test_revisor_vazio_e_recusado(banco):
    _, cand, fila_id = _homonimo_na_fila(banco)
    for revisor in ("", "   "):
        with pytest.raises(ValueError, match="revisor"):
            identidade.aprovar(banco, fila_id=fila_id, candidatura_id=cand, revisor=revisor)
        with pytest.raises(ValueError, match="revisor"):
            identidade.reprovar(banco, fila_id=fila_id, revisor=revisor)
    assert banco.execute("select estado from fila_identidade").fetchone()[0] == "pendente"


def test_aprovar_candidatura_de_outra_pessoa_e_recusado(banco):
    _, c1, fila_id = _homonimo_na_fila(banco)
    outra = _pessoa(banco, "OUTRA PESSOA QUALQUER", date(1960, 1, 1), "300")
    banco.execute("update candidatura set pessoa_id = %s where id = %s", (outra, c1))
    with pytest.raises(ValueError, match="outra pessoa"):
        identidade.aprovar(banco, fila_id=fila_id, candidatura_id=c1, revisor="gabriel")
    assert _ids_tse(banco) == []
    assert banco.execute("select estado from fila_identidade").fetchone()[0] == "pendente"


def test_revisado_em_e_um_instante_independente_do_fuso_da_sessao(banco):
    _, cand, fila_id = _homonimo_na_fila(banco)
    banco.execute("set local time zone 'Pacific/Kiritimati'")   # UTC+14, longe de UTC
    identidade.aprovar(banco, fila_id=fila_id, candidatura_id=cand, revisor="gabriel")
    banco.execute("set local time zone 'UTC'")
    dentro = banco.execute("select revisado_em between now() - interval '1 minute' and now() "
                           "from fila_identidade").fetchone()[0]
    assert dentro is True


# ------------------------------------------------------------------ escopo, segunda rodada, aceite antigo

def test_escopo_restringe_registros_escritas_e_resumo(base_camara_e_tse2026):
    conn = base_camara_e_tse2026
    ids = [r[0] for r in conn.execute(
        "select id_externo from pessoa_identificador where sistema = 'camara' order by id_externo")]
    # escopo de 10 registros quaisquer: o resumo soma 10 e so eles sao escritos
    r = identidade.resolver(conn, "camara", 2026, escopo=ids[:10])
    assert r.aceites + r.fila + r.rejeicoes + r.sem_candidato + r.ja_decididos == 10
    assert len(_ids_tse(conn)) == r.aceites
    assert {f[2] for f in _fila(conn)} <= set(ids[:10])
    # o padrao e todos: a mesma base, sem escopo, soma 50 e nao desfaz o que o escopo escreveu
    todos = identidade.resolver(conn, "camara", 2026)
    assert todos.aceites + todos.fila + todos.rejeicoes + todos.sem_candidato + todos.ja_decididos == 50
    assert (todos.aceites, todos.fila, todos.sem_candidato) == (40, 5, 5)


def test_taxa_de_aceite_depende_do_escopo(banco):
    _pessoa_padrao(banco, "100")
    _pessoa(banco, "MARIA APARECIDA SOUZA", date(1980, 2, 2), "200")   # nunca disputou
    _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    assert identidade.resolver(banco, "camara", 2026, escopo=["100"]).aceites == 1
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.aceites, r.sem_candidato) == (1, 1)   # 50% no universo, 100% no recorte


def test_soma_dos_baldes_fecha_na_segunda_rodada_com_decisao_humana(base_camara_e_tse2026):
    conn = base_camara_e_tse2026
    identidade.resolver(conn, "camara", 2026)
    fila_id, cand = conn.execute("select id, candidatura_id from fila_identidade order by id limit 1").fetchone()
    identidade.aprovar(conn, fila_id=fila_id, candidatura_id=cand, revisor="gabriel")
    r2 = identidade.resolver(conn, "camara", 2026)
    assert r2.ja_decididos == 1
    assert r2.aceites + r2.fila + r2.rejeicoes + r2.sem_candidato + r2.ja_decididos == 50
    assert (r2.aceites, r2.fila, r2.sem_candidato) == (40, 4, 5)


def test_aceite_que_perdeu_a_data_e_rebaixado_libera_a_ligacao_e_nao_reatribui(banco):
    # Ruling 70 mais Ruling 78. P foi aceita em C1. O TSE republica C1 com outra data (mesmo ano) e
    # aparece Q, identica a P, com a data nova. P perde a confirmacao: decisao e identificador viram
    # `perdida`, o par volta para a fila, e a LIGACAO E LIBERADA, porque foi a evidencia que morreu
    # (era a evidencia que a sustentava). Q nao toma a candidatura em silencio: vai para a fila, e
    # quem a barra depois da liberacao e a DECISAO `perdida` de P para aquela candidatura (Ruling 81;
    # `dono_da_chave`, o identificador da chave, nao existe mais, e nunca cobriu segunda eleicao).
    p = _pessoa_padrao(banco, "100")
    c1 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    assert identidade.resolver(banco, "camara", 2026).aceites == 1
    banco.execute("update candidatura set nascimento = %s where id = %s", (date(1970, 6, 6), c1))
    _pessoa_padrao(banco, "101", nasc=date(1970, 6, 6))
    r = identidade.resolver(banco, "camara", 2026)
    assert r.aceites == 0 and r.fila == 2   # P: data agora diverge; Q: candidatura ja e de P
    assert banco.execute("select estado, metodo from identidade_decisao where id_externo = '100'").fetchone() == ("perdida", "nome_nascimento")
    assert _ids_tse(banco) == [("2026:1:SP:S1", p, "nome_nascimento_perdida", None, c1)]
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c1,)).fetchone()[0] is None
    assert sorted(f[2] for f in _fila(banco)) == ["100", "101"]
    # e a auditoria de aceites ativos nao enxerga nenhum com data divergente
    assert _aceites_ativos_divergentes(banco) == 0
    # terceira rodada: a vaga esta livre, e Q ainda NAO toma a candidatura (a decisao de P a barra)
    r3 = identidade.resolver(banco, "camara", 2026)
    assert (r3.aceites, r3.fila) == (0, 2)
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c1,)).fetchone()[0] is None


def test_aceite_de_segunda_eleicao_que_perdeu_a_data_nao_passa_para_outra_pessoa(banco):
    """Ruling 81: a guarda de candidatura ocupada e a DECISAO, nao o identificador.

    O recorte que escondeu o defeito: o teste da primeira eleicao passava porque o identificador 'tse'
    da chave era de P. Da SEGUNDA eleicao em diante nao ha identificador novo (uma pessoa, um
    identificador 'tse'), entao nao havia nada para a guarda de entao barrar (ela lia o identificador
    da chave, pelo `dono_da_chave` que o Ruling 81 apagou), e o Ruling 78 tinha tirado
    a outra guarda, a ligacao. Medido em tres rodadas, uma conexao, sem concorrencia: a candidatura
    passava de um ser humano para outro em silencio, com as duas consultas de auditoria do modulo
    verdes. Para um deputado reeleito, este e o caso COMUM.
    """
    p = _pessoa_padrao(banco, "100")
    c22 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "A1", ano=2022)
    c26 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "B1", ano=2026)
    assert identidade.resolver(banco, "camara", 2022).aceites == 1
    assert identidade.resolver(banco, "camara", 2026).aceites == 1
    assert _ids_tse(banco) == [("2022:1:SP:A1", p, "nome_nascimento", None, c22)]   # nenhum de 2026
    banco.execute("update candidatura set nascimento = %s where id = %s", (date(1970, 6, 6), c26))
    q = _pessoa_padrao(banco, "200", nasc=date(1970, 6, 6))
    r2 = identidade.resolver(banco, "camara", 2026)
    assert (r2.aceites, r2.fila) == (0, 2)
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c26,)).fetchone()[0] is None
    # terceira rodada: a vaga esta livre e Q casa exato. Quem barra e a decisao `perdida` de P
    r3 = identidade.resolver(banco, "camara", 2026)
    assert (r3.aceites, r3.fila) == (0, 2)
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c26,)).fetchone()[0] is None
    assert _ids_tse(banco) == [("2022:1:SP:A1", p, "nome_nascimento", None, c22)]
    assert sorted(banco.execute(
        "select d.id_externo, d.estado from identidade_decisao d where d.candidatura_id = %s",
        (c26,)).fetchall()) == [("100", "perdida")]
    assert "ja atribuida a outra pessoa" in banco.execute(
        "select motivo from fila_identidade where id_externo = '200'").fetchone()[0]
    assert q != p and identidade.ligacoes_sem_decisao_ativa(banco) == []


def test_item_do_par_rebaixado_de_segunda_eleicao_continua_aprovavel(banco):
    # achado 2 do revisor: depois da tomada silenciosa, o item do par original ficava sem saida
    # (`aprovar` dava "ja pertence a outra pessoa"). Sem a tomada, o caminho humano segue aberto
    p = _pessoa_padrao(banco, "100")
    _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "A1", ano=2022)
    c26 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "B1", ano=2026)
    identidade.resolver(banco, "camara", 2022)
    identidade.resolver(banco, "camara", 2026)
    banco.execute("update candidatura set nascimento = %s where id = %s", (date(1970, 6, 6), c26))
    _pessoa_padrao(banco, "200", nasc=date(1970, 6, 6))
    identidade.resolver(banco, "camara", 2026)
    identidade.resolver(banco, "camara", 2026)
    item = banco.execute("select id from fila_identidade where id_externo = '100' "
                         "and candidatura_id = %s", (c26,)).fetchone()[0]
    identidade.aprovar(banco, fila_id=item, candidatura_id=c26, revisor="gabriel")
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c26,)).fetchone()[0] == p
    assert banco.execute("select metodo, estado, revisor from identidade_decisao "
                         "where id_externo = '100' and candidatura_id = %s",
                         (c26,)).fetchone() == ("humano", "ativa", "gabriel")
    assert identidade.ligacoes_sem_decisao_ativa(banco) == []


def test_rebaixamento_libera_a_vaga_e_a_rodada_seguinte_nao_quebra(banco):
    """Ruling 78: a ligacao vive da evidencia, e sai na mesma transacao em que a evidencia morre.

    Medido na rodada 4, com a constraint de vaga e SEM a liberacao: a rodada seguinte abortava com
    `UniqueViolation`, e o rollback desfazia o proprio rebaixamento, deixando publicado o aceite de
    data divergente. Aqui o mesmo cenario roda inteiro: C1 e rebaixada e liberada, C2 e aceita e
    ligada, a vaga `(pessoa, ano, cargo, turno)` nunca tem duas, e a soma dos baldes fecha.
    """
    p = _pessoa_padrao(banco, "100")
    c1 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    assert identidade.resolver(banco, "camara", 2026).aceites == 1
    # o TSE republica S1 com data de outro ANO (sai do bloqueio) e publica S2, que casa exato
    banco.execute("update candidatura set nascimento = %s where id = %s", (date(1985, 1, 1), c1))
    c2 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S2")
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.aceites, r.fila, r.itens_de_fila) == (1, 0, 1)
    assert dict(banco.execute("select candidatura_id, estado from identidade_decisao").fetchall()) == {
        c1: "perdida", c2: "ativa"}
    assert dict(banco.execute("select id, pessoa_id from candidatura order by id").fetchall()) == {
        c1: None, c2: p}
    assert identidade.ligacoes_sem_decisao_ativa(banco) == []
    # a rodada SEGUINTE e a que abortava com UniqueViolation; agora ela roda e nao muda o estado
    r3 = identidade.resolver(banco, "camara", 2026)
    assert (r3.aceites, r3.fila) == (1, 0)
    assert dict(banco.execute("select id, pessoa_id from candidatura order by id").fetchall()) == {
        c1: None, c2: p}
    assert identidade.ligacoes_sem_decisao_ativa(banco) == []
    # Ruling 80: o item que o rebaixamento abriu continua la na rodada seguinte, com o mesmo id
    assert r3.itens_de_fila == 1
    assert [(f[2], f[3], f[5]) for f in _fila(banco)] == [("100", c1, "pendente")]


def test_item_de_fila_volta_a_ser_aprovavel_depois_do_rebaixamento(banco):
    """Ruling 78: com a vaga liberada, o revisor tem saida.

    Medido na rodada 4: com a constraint e sem a liberacao, `aprovar` recusava com `UniqueViolation`
    e o item ficava `pendente` para sempre, porque nao havia caminho para soltar a ligacao antiga.
    """
    p = _pessoa_padrao(banco, "100")
    c1 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    identidade.resolver(banco, "camara", 2026)
    banco.execute("update candidatura set nascimento = %s where id = %s", (date(1985, 1, 1), c1))
    c2 = _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 6, 6), "S2")   # data diverge: fila
    identidade.resolver(banco, "camara", 2026)
    item = banco.execute("select id from fila_identidade where candidatura_id = %s", (c2,)).fetchone()[0]
    identidade.aprovar(banco, fila_id=item, candidatura_id=c2, revisor="gabriel")
    assert dict(banco.execute("select id, pessoa_id from candidatura order by id").fetchall()) == {
        c1: None, c2: p}
    assert banco.execute("select metodo, revisor from identidade_decisao where candidatura_id = %s",
                         (c2,)).fetchone() == ("humano", "gabriel")
    assert identidade.ligacoes_sem_decisao_ativa(banco) == []


def test_banco_recusa_duas_candidaturas_da_mesma_pessoa_no_mesmo_ano_cargo_e_turno(banco):
    """P-E: a vaga e `(pessoa_id, ano, cargo, turno)`, e o turno nao pode sair da chave.

    A mesma pessoa aparece legitimamente nos turnos 1 e 2 do mesmo cargo, entao a chave sem turno
    recusaria caso certo. O teste cobre as duas pontas, nao so a recusa.
    """
    pid = _pessoa_padrao(banco, "100")
    c1 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "G1", cargo="GOVERNADOR")
    banco.execute("update candidatura set pessoa_id = %s where id = %s", (pid, c1))
    # mesma pessoa, mesmo ano, mesmo cargo, turno 2: legitimo, o banco aceita
    c2 = banco.execute(
        "insert into candidatura (ano, turno, cargo, uf, sg_ue, sq_candidato, nome_civil, nascimento, "
        "pessoa_id, coleta_id) values (2026, 2, 'GOVERNADOR', 'SP', 'SP', 'G1', %s, %s, %s, %s) returning id",
        ("JOSE CARLOS DA SILVA", date(1970, 1, 1), pid, _coleta(banco, "tse_teste"))).fetchone()[0]
    assert c2 != c1
    # mesma pessoa, mesmo ano, mesmo cargo, MESMO turno: uma das duas e de outro ser humano
    outra = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "G2", cargo="GOVERNADOR")
    with pytest.raises(psycopg.errors.UniqueViolation):
        with banco.transaction():
            banco.execute("update candidatura set pessoa_id = %s where id = %s", (pid, outra))
    # e a comparacao do cargo nao escapa por diferenca de caixa ou espaco
    com_espaco = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "G3", cargo=" Governador ")
    with pytest.raises(psycopg.errors.UniqueViolation):
        with banco.transaction():
            banco.execute("update candidatura set pessoa_id = %s where id = %s", (pid, com_espaco))


def test_migracao_011_libera_ligacao_sem_decisao_ativa_antes_de_criar_o_indice(banco, sql_dir):
    """O dado que ja existe pode ter ligacao sem decisao ativa, criada antes do Ruling 78.

    A migracao a libera, senao o indice unico de vaga nao entra. O banco de teste nasce vazio, entao o
    unico jeito de exercitar esse caminho e dropar o indice, plantar o dado antigo a mao e rodar o
    arquivo da migracao de novo.
    """
    pid = _pessoa_padrao(banco, "100")
    c1 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    banco.execute("drop index candidatura_pessoa_vaga_ux")
    banco.execute("update candidatura set pessoa_id = %s where id = %s", (pid, c1))
    assert identidade.ligacoes_sem_decisao_ativa(banco) == [(c1, pid)]
    banco.execute((sql_dir / "011_candidatura_vaga_unica.sql").read_text(encoding="utf-8"))
    assert identidade.ligacoes_sem_decisao_ativa(banco) == []
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c1,)).fetchone()[0] is None
    assert banco.execute("select 1 from pg_indexes where indexname = %s",
                         ("candidatura_pessoa_vaga_ux",)).fetchone() == (1,)


def test_aceite_novo_nao_toma_vaga_ocupada_por_ligacao_de_decisao_humana(banco):
    """A guarda em memoria que impede a constraint de derrubar a rodada.

    A ligacao de decisao humana NAO e liberada (so o rebaixamento libera, e decisao humana nunca e
    rebaixada). Entao, se a candidatura humana sai do bloqueio e outra do mesmo ano, cargo e turno
    casa exato, o aceite automatico tomaria a segunda vaga da mesma pessoa e a rodada inteira
    abortaria no indice. Vira fila, com o motivo nomeando a candidatura que ocupa a vaga.
    """
    pid = _pessoa_padrao(banco, "100")
    c1 = _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 5, 5), "S1")   # data diverge: fila
    identidade.resolver(banco, "camara", 2026)
    (item,) = banco.execute("select id from fila_identidade").fetchone()
    identidade.aprovar(banco, fila_id=item, candidatura_id=c1, revisor="gabriel")
    # o TSE republica S1 com data de outro ano (sai do bloqueio de P) e publica S2, que casa exato
    banco.execute("update candidatura set nascimento = %s where id = %s", (date(1985, 1, 1), c1))
    c2 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S2")
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.aceites, r.fila) == (0, 1)
    assert "vaga" in banco.execute("select motivo from fila_identidade where candidatura_id = %s",
                                   (c2,)).fetchone()[0]
    assert dict(banco.execute("select id, pessoa_id from candidatura order by id").fetchall()) == {
        c1: pid, c2: None}   # a ligacao humana fica, e a da candidatura nova nao entra
    assert identidade.ligacoes_sem_decisao_ativa(banco) == []


def test_aprovar_recusa_segunda_candidatura_da_mesma_vaga(banco):
    # a mesma invariante na ultima barreira: erro de identidade, nao violacao de constraint
    pid = _pessoa_padrao(banco, "100")
    c1 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    assert identidade.resolver(banco, "camara", 2026).aceites == 1   # c1 ligada, evidencia viva
    c2 = _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 6, 6), "S2")
    item = _item_forjado(banco, c2, 1.0)
    with pytest.raises(ValueError, match="vaga"):
        identidade.aprovar(banco, fila_id=item, candidatura_id=c2, revisor="gabriel")
    assert dict(banco.execute("select id, pessoa_id from candidatura order by id").fetchall()) == {
        c1: pid, c2: None}
    assert banco.execute("select estado from fila_identidade where id = %s", (item,)).fetchone()[0] == "pendente"


def test_aceite_perdido_sem_par_ainda_abre_item_na_fila(banco):
    # a data da candidatura muda para outro ANO: o bloqueio nem acha o par. Sem o item de fila o aceite
    # antigo sumiria sem humano ver. O registro conta como fila, nao como sem candidato.
    _pessoa_padrao(banco, "100")
    c1 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    identidade.resolver(banco, "camara", 2026)
    r = _rebaixar(banco, c1, nova_data=date(1985, 1, 1))
    assert (r.aceites, r.fila, r.sem_candidato) == (0, 1, 0)
    (item,) = _fila(banco)
    assert (item[2], item[3], item[5]) == ("100", c1, "pendente")
    assert "perdido" in banco.execute("select motivo from fila_identidade").fetchone()[0]
    assert banco.execute("select estado from identidade_decisao").fetchone()[0] == "perdida"


def test_item_de_par_rebaixado_fica_na_fila_ate_um_humano_decidir(banco):
    """Ruling 80: a fila e a lista de trabalho de quem revisa, nao o que o algoritmo propoe agora.

    Medido antes deste ruling: o item que o rebaixamento abria vivia UMA rodada. Na seguinte a decisao
    ja estava `perdida`, o par nao entrava em `perdidos`, e a poda o apagava, entao o trabalho saia da
    tela sem ninguem ter decidido nada. Aceite rebaixado e caso que precisa de humano: alguem teve uma
    candidatura atribuida, a evidencia morreu, e decidir se continua sendo a mesma pessoa e julgamento.

    SE ESTE TESTE CAIR porque alguem decidiu que a fila e so o que o algoritmo propoe agora, leia o
    Ruling 80 antes de mudar o teste: a politica e a persistencia, e a poda nao pode apagar item de
    par com decisao `perdida`.
    """
    _pessoa_padrao(banco, "100")
    c1 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    identidade.resolver(banco, "camara", 2026)
    r2 = _rebaixar(banco, c1, nova_data=date(1985, 1, 1))
    (item,) = _fila(banco)
    assert (r2.fila, r2.itens_de_fila, item[5]) == (1, 1, "pendente")
    # tres rodadas depois, o item continua la, com o mesmo id e o mesmo motivo
    for _ in range(3):
        r = identidade.resolver(banco, "camara", 2026)
        assert r.itens_de_fila == 1
        assert _fila(banco) == [item]
    assert banco.execute("select estado from identidade_decisao").fetchone()[0] == "perdida"


@pytest.mark.parametrize("decidir, estado_final", [("aprovar", "aprovado"), ("reprovar", "reprovado")])
def test_humano_fecha_o_item_do_par_rebaixado_e_ele_nao_volta(banco, decidir, estado_final):
    # a primeira das duas saidas do Ruling 80: o humano decide, nas duas pontas
    pid = _pessoa(banco, "ANTONIO BORGES NETO", date(1965, 4, 4), "100")
    cand = _candidatura(banco, "ANTONIO BORGES NETO", date(1965, 4, 4), "S1")
    assert identidade.resolver(banco, "camara", 2026).aceites == 1
    _rebaixar(banco, cand, nova_data=date(1965, 9, 9))
    (item,) = banco.execute("select id from fila_identidade").fetchone()
    if decidir == "aprovar":
        identidade.aprovar(banco, fila_id=item, candidatura_id=cand, revisor="gabriel")
    else:
        identidade.reprovar(banco, fila_id=item, revisor="gabriel")
    for _ in range(2):
        r = identidade.resolver(banco, "camara", 2026)
        assert _fila(banco)[0][5] == estado_final   # decidido fica decidido, e a poda nao o toca
        assert r.itens_de_fila == 0                 # e nao ha mais par esperando humano
    # aprovado: a decisao humana e a evidencia viva, e a ligacao e dela; reprovado: ninguem publica
    assert banco.execute("select pessoa_id from candidatura where id = %s", (cand,)).fetchone()[0] == (
        pid if decidir == "aprovar" else None)
    assert identidade.ligacoes_sem_decisao_ativa(banco) == []


def test_aceite_perdido_e_recuperado_quando_a_data_volta(banco):
    # a segunda saida do Ruling 80: a reativacao fecha o item sozinha. Sem ela, o item protegido por
    # `perdida` ficaria na fila para sempre, mesmo com a evidencia de volta
    pid = _pessoa_padrao(banco, "100")
    c1 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    identidade.resolver(banco, "camara", 2026)
    banco.execute("update candidatura set nascimento = %s where id = %s", (date(1970, 6, 6), c1))
    assert identidade.resolver(banco, "camara", 2026).itens_de_fila == 1
    r = _reativar(banco, c1)
    assert (r.aceites, r.fila, r.itens_de_fila) == (1, 0, 0) and _fila(banco) == []
    assert banco.execute("select estado from identidade_decisao").fetchone()[0] == "ativa"
    assert _ids_tse(banco)[0][2] == "nome_nascimento"
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c1,)).fetchone()[0] == pid
    # e nao volta na rodada seguinte
    assert identidade.resolver(banco, "camara", 2026) == r


def test_decisao_humana_de_2022_nao_congela_a_reavaliacao_do_par_de_2026(banco):
    """P-A: a imutabilidade humana e do PAR, nao do registro.

    Medido pelo revisor em tres rodadas seguidas: com o salto por registro, um `revisor` em qualquer
    par congelava para sempre a reavaliacao dos outros pares daquele registro. O resultado era aceite
    automatico publicado com data divergente, sem revogacao e sem revisao: a decisao de 2026 ficava
    `nome_nascimento/ativa`, zero item de fila, e a auditoria devolvia 1 divergente, fixo. Exatamente
    o defeito que o Ruling 70 existe para matar.

    Nota de leitura: o `Resumo` deste cenario e o MESMO antes e depois do conserto (o registro soma
    uma vez, no balde humano). Quem distingue os dois e o estado do banco e `itens_de_fila`.
    """
    pid = _pessoa_padrao(banco, "100")
    c22 = _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 3, 3), "A1", ano=2022)   # data diverge: fila
    c26 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "B1", ano=2026)   # data igual: aceite
    identidade.resolver(banco, "camara", 2022)
    assert identidade.resolver(banco, "camara", 2026).aceites == 1
    (fila_22,) = banco.execute("select id from fila_identidade where candidatura_id = %s", (c22,)).fetchone()
    identidade.aprovar(banco, fila_id=fila_22, candidatura_id=c22, revisor="gabriel")
    # o TSE republica a candidatura de 2026 com outra data. O par de 2026 e ALGORITMICO: tem de ser
    # reavaliado, mesmo havendo decisao humana em outro par do mesmo registro
    r = _rebaixar(banco, c26, nova_data=date(1970, 6, 6))
    # Ruling 79: o par de 2026 foi reavaliado e caiu na fila, entao o registro conta em `fila`. Com a
    # prioridade antiga (balde humano na frente) o `Resumo` deste cenario era identico ao do defeito
    assert (r.aceites, r.fila, r.ja_decididos) == (0, 1, 0)
    assert r.aceites + r.fila + r.rejeicoes + r.sem_candidato + r.ja_decididos + r.reprovados == 1
    assert r.itens_de_fila == 1                      # o par rebaixado abriu item, e o `Resumo` o diz
    assert _aceites_ativos_divergentes(banco) == 0    # era 1, fixo, em todas as rodadas
    assert banco.execute("select estado from identidade_decisao where candidatura_id = %s",
                         (c26,)).fetchone()[0] == "perdida"
    assert _ids_tse(banco) == [("2026:1:SP:B1", pid, "nome_nascimento_perdida", None, c26)]
    # e a decisao humana de 2022 continua intocada
    assert banco.execute("select metodo, estado, revisor from identidade_decisao where candidatura_id = %s",
                         (c22,)).fetchone() == ("humano", "ativa", "gabriel")
    assert [(f[2], f[3], f[5]) for f in _fila(banco)] == [("100", c22, "aprovado"), ("100", c26, "pendente")]


def test_rodada_nao_apaga_item_pendente_de_registro_com_decisao_humana_em_outro_par(banco):
    """P-C: a poda da fila so pode alcancar os registros que ESTA rodada avaliou.

    Medido: a lista de fila do registro saltado era vazia por construcao, e a poda apagava o item
    pendente de 2026 que a rodada nem tinha avaliado. O revisor perdia o trabalho da tela e a
    candidatura de 2026 nunca era resolvida.
    """
    _pessoa_padrao(banco, "100")
    c22 = _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 3, 3), "A1", ano=2022)
    c26 = _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 5, 5), "B1", ano=2026)
    identidade.resolver(banco, "camara", 2022)
    identidade.resolver(banco, "camara", 2026)
    itens = {f[3]: f[0] for f in _fila(banco)}
    assert sorted(itens) == sorted([c22, c26])
    (fila_22,) = banco.execute("select id from fila_identidade where candidatura_id = %s", (c22,)).fetchone()
    identidade.aprovar(banco, fila_id=fila_22, candidatura_id=c22, revisor="gabriel")
    identidade.resolver(banco, "camara", 2026)
    # o item de 2026 continua la, com o MESMO id (o revisor pode estar olhando para ele)
    assert [(f[0], f[3], f[5]) for f in _fila(banco)] == [
        (itens[c22], c22, "aprovado"), (itens[c26], c26, "pendente")]


def test_itens_de_fila_conta_o_par_que_o_rebaixamento_abriu(banco):
    """P-D: `fila` e balde de REGISTRO e `itens_de_fila` conta PARES.

    Medido: `Resumo(aceites=1, fila=0)` com um item pendente na fila, porque o registro ganhou aceite
    novo em outro par na mesma rodada em que este foi rebaixado. A soma dos baldes fecha (e por
    registro), mas quem acompanha o `Resumo` nunca sabia que havia par esperando humano.
    """
    _pessoa_padrao(banco, "100")
    c1 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    assert identidade.resolver(banco, "camara", 2026).aceites == 1
    # o TSE republica S1 com data de outro ANO (sai do bloqueio) e publica S2, que casa exato
    banco.execute("update candidatura set nascimento = %s where id = %s", (date(1985, 1, 1), c1))
    c2 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S2")
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.aceites, r.fila, r.rejeicoes, r.sem_candidato) == (1, 0, 0, 0)
    assert r.aceites + r.fila + r.rejeicoes + r.sem_candidato + r.ja_decididos + r.reprovados == 1
    assert r.itens_de_fila == 1
    (item,) = _fila(banco)
    assert (item[2], item[3], item[5]) == ("100", c1, "pendente")
    assert "perdido" in banco.execute("select motivo from fila_identidade").fetchone()[0]
    assert dict(banco.execute("select candidatura_id, estado from identidade_decisao").fetchall()) == {
        c1: "perdida", c2: "ativa"}


def test_itens_de_fila_e_zero_quando_nada_espera_humano(banco):
    # controle negativo do campo novo: sem ele, um `itens_de_fila` fixo em 1 passaria no teste acima
    _pessoa_padrao(banco, "100")
    _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.aceites, r.fila, r.itens_de_fila) == (1, 0, 0)
    _pessoa(banco, "MARIA APARECIDA SOUZA", date(1980, 2, 2), "200")
    _candidatura(banco, "MARIA APARECIDA SOUZA", date(1980, 7, 7), "S2")   # data diverge: fila
    r2 = identidade.resolver(banco, "camara", 2026)
    assert (r2.aceites, r2.fila, r2.itens_de_fila) == (1, 1, 1)


def _aceites_ativos_divergentes(conn) -> int:
    return conn.execute(
        "select count(*) from identidade_decisao d join candidatura ca on ca.id = d.candidatura_id "
        "join pessoa p on p.id = d.pessoa_id where d.metodo = 'nome_nascimento' and d.estado = 'ativa' "
        "and p.nascimento is distinct from ca.nascimento").fetchone()[0]


def test_auditoria_cobre_todas_as_eleicoes_e_nao_so_a_primeira_de_cada_pessoa(banco):
    # Ruling 69. Duas eleicoes, UM identificador, DUAS decisoes. O cenario do revisor: depois o TSE
    # corrige a data de 2026. A consulta antiga (por pessoa_identificador) daria 0 divergentes.
    _pessoa_padrao(banco, "100")
    _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "A1", ano=2022)
    c26 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "B1", ano=2026)
    identidade.resolver(banco, "camara", 2022)
    identidade.resolver(banco, "camara", 2026)
    assert len(_ids_tse(banco)) == 1
    assert banco.execute("select count(*) from identidade_decisao where estado = 'ativa'").fetchone()[0] == 2
    assert _aceites_ativos_divergentes(banco) == 0
    # antes da rodada de reavaliacao, a decisao de 2026 e uma atribuicao errada publicada: a auditoria a ve
    banco.execute("update candidatura set nascimento = %s where id = %s", (date(1970, 6, 6), c26))
    assert _aceites_ativos_divergentes(banco) == 1
    antiga = banco.execute(
        "select count(*) from pessoa_identificador pi join candidatura ca on ca.id = pi.candidatura_id "
        "join pessoa p on p.id = pi.pessoa_id where pi.metodo = 'nome_nascimento' "
        "and p.nascimento is distinct from ca.nascimento").fetchone()[0]
    assert antiga == 0   # o que a consulta por identificador nao enxergava
    identidade.resolver(banco, "camara", 2026)
    assert _aceites_ativos_divergentes(banco) == 0   # a rodada rebaixou
    assert banco.execute("select estado from identidade_decisao d join candidatura c on c.id = d.candidatura_id "
                         "where c.ano = 2026").fetchone()[0] == "perdida"


def test_ligacao_publicada_sem_decisao_ativa_e_invariante(banco):
    """Ruling 78: ligacao sem evidencia viva deixou de ser numero monitorado e passou a ser ZERO.

    Era residuo do Ruling 70 (`candidatura.pessoa_id` sobrevivia ao rebaixamento, e a auditoria de
    divergencia nao via o caso porque filtra `estado = 'ativa'`). Agora o rebaixamento libera a
    ligacao na mesma transacao, entao a consulta e invariante estrutural: zero depois de uma rodada
    limpa, zero depois do rebaixamento, zero depois da recuperacao.
    """
    pid = _pessoa_padrao(banco, "100")
    c1 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    assert identidade.resolver(banco, "camara", 2026).aceites == 1
    assert identidade.ligacoes_sem_decisao_ativa(banco) == []        # rodada limpa
    _rebaixar(banco, c1, nova_data=date(1985, 1, 1))
    assert _aceites_ativos_divergentes(banco) == 0
    assert banco.execute("select estado from identidade_decisao").fetchone()[0] == "perdida"
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c1,)).fetchone()[0] is None
    assert identidade.ligacoes_sem_decisao_ativa(banco) == []        # depois do rebaixamento
    # e a ligacao volta, com prova viva, quando a data volta
    _reativar(banco, c1)
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c1,)).fetchone()[0] == pid
    assert identidade.ligacoes_sem_decisao_ativa(banco) == []


def test_aceite_novo_conta_em_aceites_mesmo_com_decisao_humana_em_outro_par(banco):
    """Ruling 79: a prioridade do balde e do par mais recente, nao da existencia de decisao humana.

    Com a prioridade antiga, cada registro revisado por humano saia de `aceites` para sempre, e o
    piso de 70% derivaria em silencio conforme os humanos revisassem: taxa caindo sem ninguem ter
    errado nada. `ja_decididos` passa a significar registro cujos pares estao todos decididos por
    humano, ou seja registro em que a rodada nao teve o que fazer.
    """
    _pessoa_padrao(banco, "100")
    c22 = _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 3, 3), "A1", ano=2022)   # fila
    c26 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "B1", ano=2026)   # aceite
    _pessoa(banco, "MARIA APARECIDA SOUZA", date(1980, 2, 2), "200")
    so_humano = _candidatura(banco, "MARIA APARECIDA SOUZA", date(1980, 8, 8), "B2", ano=2026)   # fila
    identidade.resolver(banco, "camara", 2022)
    (item22,) = banco.execute("select id from fila_identidade where candidatura_id = %s", (c22,)).fetchone()
    identidade.aprovar(banco, fila_id=item22, candidatura_id=c22, revisor="gabriel")
    identidade.resolver(banco, "camara", 2026)
    (item200,) = banco.execute("select id from fila_identidade where candidatura_id = %s",
                               (so_humano,)).fetchone()
    identidade.aprovar(banco, fila_id=item200, candidatura_id=so_humano, revisor="gabriel")

    r = identidade.resolver(banco, "camara", 2026)
    # 100: decisao humana no par de 2022 E aceite algoritmico em 2026 -> conta em `aceites`
    # 200: unico par e o que o humano aprovou -> a rodada nao teve o que fazer -> `ja_decididos`
    assert (r.aceites, r.fila, r.rejeicoes, r.sem_candidato, r.ja_decididos, r.reprovados) == (
        1, 0, 0, 0, 1, 0)
    assert r.aceites + r.fila + r.rejeicoes + r.sem_candidato + r.ja_decididos + r.reprovados == 2
    assert sorted(banco.execute(
        "select d.id_externo, d.metodo, d.estado from identidade_decisao d order by 1, 2").fetchall()) == [
        ("100", "humano", "ativa"), ("100", "nome_nascimento", "ativa"), ("200", "humano", "ativa")]
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c26,)).fetchone()[0] is not None


def test_base_grande_nao_deixa_ligacao_sem_decisao_ativa(base_camara_e_tse2026):
    identidade.resolver(base_camara_e_tse2026, "camara", 2026)
    assert identidade.ligacoes_sem_decisao_ativa(base_camara_e_tse2026) == []
    assert identidade.decisoes_sem_ligacao(base_camara_e_tse2026) == []


def test_decisoes_sem_ligacao_e_o_outro_ramo_da_invariante(banco):
    """O ramo que nenhuma consulta achava: decisao `ativa` cuja ligacao nao e da mesma pessoa.

    A pos-condicao do Ruling 84 confere as linhas de UMA transacao e aborta; estas duas consultas
    respondem "o banco esta consistente agora?", que e o que um operador precisa depois de um aborto
    que nao converge, ou depois de alguem escrever na tabela por fora do modulo.
    """
    pid = _pessoa_padrao(banco)
    cand = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    assert identidade.resolver(banco, "camara", 2026).aceites == 1
    assert identidade.decisoes_sem_ligacao(banco) == []
    # alguem solta a ligacao por fora do modulo: a decisao ativa fica sem a ligacao que ela afirma
    banco.execute("update candidatura set pessoa_id = null where id = %s", (cand,))
    assert identidade.decisoes_sem_ligacao(banco) == [(cand, pid, None)]
    assert identidade.ligacoes_sem_decisao_ativa(banco) == []   # o ramo irmao nao ve este caso
    # e a ligacao na pessoa ERRADA tambem aparece, com as duas pessoas na resposta
    outra = _pessoa_padrao(banco, "999", nasc=date(1955, 5, 5))
    banco.execute("update candidatura set pessoa_id = %s where id = %s", (outra, cand))
    assert identidade.decisoes_sem_ligacao(banco) == [(cand, pid, outra)]


def test_decisao_guarda_as_duas_coletas(banco):
    pid = _pessoa_padrao(banco, "100")
    cand = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    identidade.resolver(banco, "camara", 2026)
    d = banco.execute("select pessoa_id, candidatura_id, metodo, estado, coleta_id, coleta_registro_id "
                      "from identidade_decisao").fetchone()
    coleta_cand = banco.execute("select coleta_id from candidatura where id = %s", (cand,)).fetchone()[0]
    coleta_pessoa = banco.execute("select coleta_id from pessoa where id = %s", (pid,)).fetchone()[0]
    assert coleta_cand != coleta_pessoa   # fontes diferentes: o teste distingue os dois lados
    assert d == (pid, cand, "nome_nascimento", "ativa", coleta_cand, coleta_pessoa)


def test_aceite_com_score_entre_095_e_1_grava_a_confianca_arredondada(banco):
    # a faixa onde o falso positivo nasce (nome quase igual com data igual) e onde `>= 0.95` e
    # satisfeito pelo 1,0 degenerado. Medido: pontuar("ANA PAULA MENDES", "ANA PAULA MENDEZ", d, d) = 0,98125
    _pessoa(banco, "ANA PAULA MENDES", date(1980, 3, 3), "100")
    _candidatura(banco, "ANA PAULA MENDEZ", date(1980, 3, 3), "S1")
    r = identidade.resolver(banco, "camara", 2026)
    assert r.aceites == 1
    score, confianca = banco.execute("select score, confianca from identidade_decisao").fetchone()
    assert 0.95 < float(score) < 1.0
    assert float(score) == pytest.approx(0.98125, abs=1e-4)
    assert float(confianca) == 0.981   # round(0.98125, 3), literal medido
    assert float(banco.execute("select confianca from pessoa_identificador where sistema = 'tse'").fetchone()[0]) == 0.981


# ------------------------------------------------------------------ aprovar: ultima barreira

def test_aprovar_nao_reescreve_o_identificador_de_outra_eleicao(banco):
    # achado 4: a pessoa tem 2022:A1 aceito; o humano aprova um item de 2026. O identificador fica,
    # a proveniencia de 2022 nao some, e a decisao de 2026 entra em identidade_decisao.
    pid = _pessoa_padrao(banco, "100")
    c22 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "A1", ano=2022)
    identidade.resolver(banco, "camara", 2022)
    c26 = _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 5, 5), "B1", ano=2026)
    identidade.resolver(banco, "camara", 2026)
    (fila_id,) = banco.execute("select id from fila_identidade").fetchone()
    identidade.aprovar(banco, fila_id=fila_id, candidatura_id=c26, revisor="gabriel")
    assert _ids_tse(banco) == [("2022:1:SP:A1", pid, "nome_nascimento", None, c22)]
    assert banco.execute("select count(*) from identidade_decisao").fetchone()[0] == 2
    assert banco.execute("select metodo, revisor from identidade_decisao where candidatura_id = %s",
                         (c26,)).fetchone() == ("humano", "gabriel")
    assert banco.execute("select candidatura_id, estado from fila_identidade").fetchone() == (c26, "aprovado")
    score = banco.execute("select score from identidade_decisao where candidatura_id = %s", (c26,)).fetchone()[0]
    assert float(score) >= 0.95   # o score do item, nao um valor inventado


def test_aprovar_recusa_candidatura_de_outro_cargo(banco):
    _pessoa_padrao(banco, "100")
    prefeito = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "Z9", ano=2024, cargo="PREFEITO", uf="MG")
    fila_id = banco.execute(
        "insert into fila_identidade (sistema, id_externo, candidatura_id, score, motivo, coleta_id) "
        "select 'camara', '100', id, 1, 'x', coleta_id from candidatura where id = %s returning id",
        (prefeito,)).fetchone()[0]
    with pytest.raises(ValueError, match="PREFEITO"):
        identidade.aprovar(banco, fila_id=fila_id, candidatura_id=prefeito, revisor="gabriel")
    assert _ids_tse(banco) == []


def _item_forjado(conn, candidatura_id: int, score: float, id_externo: str = "100") -> int:
    """Insere item de fila a mao, como faria uma UI futura ou um operador com SQL na mao."""
    return conn.execute(
        "insert into fila_identidade (sistema, id_externo, candidatura_id, score, motivo, coleta_id) "
        "select 'camara', %s, id, %s, 'inserido a mao', coleta_id from candidatura where id = %s returning id",
        (id_externo, score, candidatura_id)).fetchone()[0]


def test_aprovar_recusa_item_com_score_que_o_algoritmo_nunca_proporia(banco):
    """P-F: `aprovar` publicava qualquer item cujo cargo batesse, inclusive forjado.

    Medido pelo revisor: item inserido a mao com candidatura de 2018/AM, nome totalmente diferente e
    score 0,1, aprovado e publicado. Hoje so `resolver` escreve item, entao e risco de UI futura ou de
    operador, mas `aprovar` e a ultima barreira do sistema.
    """
    _pessoa_padrao(banco, "100")
    forjada = _candidatura(banco, "MARIA DAS NEVES ALVES", date(1955, 7, 7), "Z1", ano=2018, uf="AM")
    fila_id = _item_forjado(banco, forjada, 0.1)
    with pytest.raises(ValueError, match="score"):
        identidade.aprovar(banco, fila_id=fila_id, candidatura_id=forjada, revisor="gabriel")
    assert _ids_tse(banco) == []
    assert banco.execute("select count(*) from identidade_decisao").fetchone()[0] == 0
    assert banco.execute("select pessoa_id from candidatura where id = %s", (forjada,)).fetchone()[0] is None
    assert banco.execute("select estado from fila_identidade").fetchone()[0] == "pendente"


def test_piso_de_score_do_aprovar_e_o_da_rejeicao_e_nao_ha_teto(banco):
    # literais de proposito (0.6999 e 0.70), nao a constante: a assercao tem de quebrar se o piso mudar
    pid = _pessoa_padrao(banco, "100")
    c1 = _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 5, 5), "S1")
    abaixo = _item_forjado(banco, c1, 0.6999)
    with pytest.raises(ValueError, match="score"):
        identidade.aprovar(banco, fila_id=abaixo, candidatura_id=c1, revisor="gabriel")
    banco.execute("update fila_identidade set score = 0.70 where id = %s", (abaixo,))
    identidade.aprovar(banco, fila_id=abaixo, candidatura_id=c1, revisor="gabriel")
    assert banco.execute("select metodo, revisor from identidade_decisao").fetchone() == ("humano", "gabriel")
    # sem teto: score 1,0 sem data confirmada e o caso que o portao da data produz, e e aprovavel
    pid2 = _pessoa(banco, "MARIA APARECIDA SOUZA", date(1980, 2, 2), "200")
    c2 = _candidatura(banco, "MARIA APARECIDA SOUZA", date(1980, 8, 8), "S2")
    identidade.resolver(banco, "camara", 2026)
    item_1_0 = banco.execute("select id, score from fila_identidade where candidatura_id = %s", (c2,)).fetchone()
    assert float(item_1_0[1]) == 1.0
    identidade.aprovar(banco, fila_id=item_1_0[0], candidatura_id=c2, revisor="gabriel")
    assert dict(banco.execute("select pessoa_id, candidatura_id from identidade_decisao "
                              "where metodo = 'humano'").fetchall()) == {pid: c1, pid2: c2}


def test_pos_condicao_pega_transicao_desarmada_e_desfaz_a_transacao(banco, monkeypatch):
    """Ruling 84: a invariante e EXIGIDA em toda escrita, e este teste e o que prova que ela pega.

    Desarma de proposito a transicao que libera a ligacao (o defeito do Ruling 78 de um lado e o do 82
    do outro) e assevera que a pos-condicao levanta e desfaz a transacao inteira. Com ela no lugar, os
    quatro graves desta tarefa teriam falhado alto no momento em que entraram, em vez de virar achado
    de revisao tres rodadas depois.
    """
    pid = _pessoa_padrao(banco)
    c1 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    assert identidade.resolver(banco, "camara", 2026).aceites == 1
    antes = (_decisoes(banco), _fila(banco), _ids_tse(banco))
    monkeypatch.setattr(identidade, "LIBERAR_LIGACAO_REBAIXADA",
                        "update candidatura set pessoa_id = pessoa_id where id = %s and pessoa_id = %s")
    with pytest.raises(identidade.InvarianteViolada, match="ligacao publicada sem decisao ativa"):
        _rebaixar(banco, c1, nova_data=date(1985, 1, 1))
    # nada parcial ficou: nem a decisao rebaixada, nem o item de fila novo, nem o identificador
    assert (_decisoes(banco), _fila(banco), _ids_tse(banco)) == antes
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c1,)).fetchone()[0] == pid


def test_pos_condicao_nomeia_as_linhas_ofensoras(banco):
    # a mensagem e o que um humano vai ler as 3 da manha: tem de dizer qual candidatura e quais pessoas
    pid = _pessoa_padrao(banco)
    cand = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    banco.execute("update candidatura set pessoa_id = %s where id = %s", (pid, cand))
    with pytest.raises(identidade.InvarianteViolada) as erro:
        identidade._exigir_invariante(banco, [cand])
    assert f"candidatura {cand}" in str(erro.value) and f"pessoa da ligacao {pid}" in str(erro.value)
    # e nao reclama do que nao foi tocado
    identidade._exigir_invariante(banco, [])


def test_reprovar_libera_a_ligacao_e_rebaixa_o_identificador_do_par_recusado(banco):
    """Ruling 85, espelho do 78: recusa humana tambem mata a evidencia, entao a ligacao sai.

    Medido pelo revisor nos dois lados (`f747d37` dava `[]`, `6152c46` dava `[(1,1)]`): o estado
    publicado passava a ser candidatura ligada a pessoa Q com a unica decisao do registro sendo um
    humano dizendo que Q NAO e esse candidato. Pior que o problema original.

    O caminho exige item forjado, porque par com aceite vivo nao tem item `pendente`; e o unico jeito
    de um humano recusar um par cuja ligacao esta viva, e foi o que o Ruling 82 abriu.
    """
    pid = _pessoa_padrao(banco)
    cand = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    assert identidade.resolver(banco, "camara", 2026).aceites == 1   # decisao ativa e ligacao vivas
    assert banco.execute("select pessoa_id from candidatura where id = %s", (cand,)).fetchone()[0] == pid
    forjado = _item_forjado(banco, cand, 1.0)
    identidade.reprovar(banco, fila_id=forjado, revisor="gabriel")
    assert banco.execute("select pessoa_id from candidatura where id = %s", (cand,)).fetchone()[0] is None
    assert banco.execute("select estado, metodo, revisor from identidade_decisao").fetchone() == (
        "recusada", "humano", "gabriel")
    assert _ids_tse(banco) == [("2026:1:SP:S1", pid, "nome_nascimento_perdida", None, cand)]
    assert identidade.ligacoes_sem_decisao_ativa(banco) == []


def test_humano_toma_candidatura_cuja_evidencia_da_outra_pessoa_morreu(banco):
    """Ruling 86: um humano nunca tem menos autoridade que o algoritmo.

    Medido: depois de a evidencia de P morrer, se a data nova confere o ALGORITMO toma a candidatura;
    se nao confere, o revisor que tentava aprovar levava `ValueError: identificador tse ... ja pertence
    a outra pessoa` e o item dele ficava pendente para sempre, sem saida. Identificador `perdida`
    significa que a evidencia daquela atribuicao morreu, e quem tem evidencia nova pode reatribuir.
    """
    p = _pessoa_padrao(banco, "100")
    c1 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    assert identidade.resolver(banco, "camara", 2026).aceites == 1
    assert _ids_tse(banco) == [("2026:1:SP:S1", p, "nome_nascimento", None, c1)]
    _rebaixar(banco, c1, nova_data=date(1985, 1, 1))   # a evidencia de P morre
    # Q tem a data nova com um dia de diferenca: o algoritmo NAO aceita, e o par vai para humano
    q = _pessoa_padrao(banco, "200", nasc=date(1985, 1, 2))
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.aceites, r.fila) == (0, 1)
    item = banco.execute("select id from fila_identidade where id_externo = '200'").fetchone()[0]
    identidade.aprovar(banco, fila_id=item, candidatura_id=c1, revisor="gabriel")
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c1,)).fetchone()[0] == q
    assert banco.execute("select pessoa_id, estado from identidade_decisao where id_externo = '200'"
                         ).fetchone() == (q, "ativa")
    assert banco.execute("select estado from identidade_decisao where id_externo = '100'"
                         ).fetchone()[0] == "perdida"
    # o identificador de P nao aponta mais para candidatura que nao e dele
    assert _ids_tse(banco) == [("2026:1:SP:S1", p, "nome_nascimento_perdida", None, None)]
    assert identidade.ligacoes_sem_decisao_ativa(banco) == []


def test_recusa_humana_nao_barra_outra_pessoa_de_tomar_a_candidatura(banco):
    """A decisao de deixar `recusada` FORA da guarda de `ocupada`, que nao tinha teste.

    Medido pelo revisor: incluir `recusada` na guarda sobrevivia a suite inteira (309 passed), e era a
    unica decisao do modulo sem teste que a defendesse. Quem "consertasse" isso ganharia suite verde e
    a propriedade desapareceria sem sinal.

    A propriedade: recusa e o humano dizendo "estas duas NAO sao a mesma pessoa", logo nao e razao para
    barrar OUTRA pessoa de tomar aquela candidatura. Com `recusada` na guarda, a candidatura ficaria
    presa para sempre, justamente no caso em que um humano ja disse qual era o erro.

    E ESTE e o cenario que prova duas escritas do identificador perdedor, as duas sem item forjado
    depois daqui: o upsert de identificador NAO pode atualizar a linha de outra pessoa (era mutante
    sobrevivente, rotulado como inalcancavel por uma razao que o Ruling 82 derrubou), e o ponteiro do
    perdedor TEM de ser limpo pela rodada, como `aprovar` ja fazia (Ruling 89). O gemeo humano deste
    teste e `test_humano_toma_candidatura_cuja_evidencia_da_outra_pessoa_morreu`.
    """
    p = _pessoa_padrao(banco, "100")
    cand = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    identidade.resolver(banco, "camara", 2026)
    forjado = _item_forjado(banco, cand, 1.0)
    identidade.reprovar(banco, fila_id=forjado, revisor="gabriel")   # P nao e este candidato
    assert banco.execute("select estado from identidade_decisao where id_externo = '100'"
                         ).fetchone()[0] == "recusada"
    # Q casa exato com a MESMA candidatura: a recusa de P nao pode barrar o aceite de Q
    q = _pessoa(banco, NOME_PADRAO, NASC_PADRAO, "200")
    r = identidade.resolver(banco, "camara", 2026)
    assert r.aceites == 1
    assert banco.execute("select pessoa_id from candidatura where id = %s", (cand,)).fetchone()[0] == q
    assert banco.execute("select pessoa_id, estado from identidade_decisao where id_externo = '200'"
                         ).fetchone() == (q, "ativa")
    # o identificador de P continua sendo de P, com a evidencia morta, e NAO aponta mais para a
    # candidatura que agora e de Q: nem atribuicao viva no nome errado, nem ponteiro orfao
    assert _ids_tse(banco) == [("2026:1:SP:S1", p, "nome_nascimento_perdida", None, None)]
    assert identidade.ligacoes_sem_decisao_ativa(banco) == []
    assert identidade.decisoes_sem_ligacao(banco) == []


def test_humano_nao_toma_candidatura_cujo_identificador_de_outra_pessoa_e_humano(banco):
    """O lado NAO redundante do Ruling 86: identificador humano de outra pessoa barra.

    Medido: mutar a guarda inteira para nunca barrar SOBREVIVE quando a evidencia esta viva, porque
    ali a checagem de dono da candidatura ja barra (com o Ruling 84, decisao `ativa` implica ligacao).
    O caso que so esta guarda cobre e este: a decisao de P para a candidatura esta morta, a ligacao
    esta livre, e o identificador de P para aquela chave e HUMANO. Dois humanos em desacordo e caso de
    humano, nao de tomada automatica, e o `revisor is null` impede limpar o ponteiro de P.

    O revisor nao fica sem saida: ele pode reprovar o item, registrando que Q nao e esse candidato.
    """
    p = _pessoa_padrao(banco, "100")
    c1 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    identidade.resolver(banco, "camara", 2026)
    item_p = _item_forjado(banco, c1, 1.0)
    identidade.aprovar(banco, fila_id=item_p, candidatura_id=c1, revisor="gabriel")
    assert _ids_tse(banco) == [("2026:1:SP:S1", p, "humano", "gabriel", c1)]
    # o mesmo revisor se corrige: o par vira `recusada`, a ligacao sai, e o identificador humano fica
    banco.execute("delete from fila_identidade where id = %s", (item_p,))
    item_volta = _item_forjado(banco, c1, 1.0)
    identidade.reprovar(banco, fila_id=item_volta, revisor="gabriel")
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c1,)).fetchone()[0] is None
    assert _ids_tse(banco)[0][2:4] == ("humano", "gabriel")
    # agora Q tenta tomar a mesma candidatura: a ligacao esta livre, mas o identificador de P e humano
    _pessoa_padrao(banco, "200", nasc=date(1970, 1, 2))
    identidade.resolver(banco, "camara", 2026)
    item_q = banco.execute("select id from fila_identidade where id_externo = '200' "
                           "and estado = 'pendente'").fetchone()[0]
    with pytest.raises(ValueError, match="identificador humano"):
        identidade.aprovar(banco, fila_id=item_q, candidatura_id=c1, revisor="outro")
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c1,)).fetchone()[0] is None
    assert _ids_tse(banco) == [("2026:1:SP:S1", p, "humano", "gabriel", c1)]
    # e a saida existe: reprovar o item de Q registra que Q nao e esse candidato
    identidade.reprovar(banco, fila_id=item_q, revisor="outro")
    assert banco.execute("select estado from fila_identidade where id = %s", (item_q,)).fetchone()[0] == "reprovado"
    assert identidade.ligacoes_sem_decisao_ativa(banco) == []


def test_humano_nao_toma_candidatura_com_evidencia_viva_de_outra_pessoa(banco):
    # o outro lado do Ruling 86: evidencia VIVA continua barrando, e o erro nomeia a outra pessoa
    p = _pessoa_padrao(banco, "100")
    c1 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    assert identidade.resolver(banco, "camara", 2026).aceites == 1
    q = _pessoa_padrao(banco, "200", nasc=date(1970, 1, 2))
    identidade.resolver(banco, "camara", 2026)
    item = banco.execute("select id from fila_identidade where id_externo = '200'").fetchone()[0]
    with pytest.raises(ValueError, match="outra pessoa"):
        identidade.aprovar(banco, fila_id=item, candidatura_id=c1, revisor="gabriel")
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c1,)).fetchone()[0] == p
    assert banco.execute("select count(*) from identidade_decisao where pessoa_id = %s", (q,)).fetchone()[0] == 0
    assert banco.execute("select estado from fila_identidade where id = %s", (item,)).fetchone()[0] == "pendente"


def test_decisao_de_outro_revisor_nao_e_sobrescrita_por_item_forjado(banco):
    """Ruling 83: decisao humana nao e sobrescrita, nem pelo caminho do operador.

    Nao e alcancavel pelo pipeline (item de par decidido nunca fica `pendente`, e `resolver` nao o
    recria, porque `decididos` o exclui de `casar`): exige apagar o item e inserir um forjado. A
    clausula existe porque "nao alcancavel hoje" ja deixou de ser verdade duas vezes nesta tarefa, nas
    duas por causa de um conserto: o P-B foi aberto pelo Ruling 71 e a reatribuicao silenciosa pelo
    Ruling 78. E a propriedade mais defendida do projeto.
    """
    pid = _pessoa_padrao(banco, "100")
    cand = _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 5, 5), "S1")
    identidade.resolver(banco, "camara", 2026)
    (item,) = banco.execute("select id from fila_identidade").fetchone()
    identidade.aprovar(banco, fila_id=item, candidatura_id=cand, revisor="gabriel")
    antes = _decisoes(banco)
    assert antes == [("camara", "100", cand, pid, "humano", "ativa", "gabriel")]
    # o operador apaga o item decidido e insere um forjado, `pendente`, para o MESMO par
    banco.execute("delete from fila_identidade where id = %s", (item,))
    forjado = _item_forjado(banco, cand, 1.0)
    for acao in (lambda: identidade.aprovar(banco, fila_id=forjado, candidatura_id=cand, revisor="outro"),
                 lambda: identidade.reprovar(banco, fila_id=forjado, revisor="outro")):
        with pytest.raises(ValueError, match="outro revisor"):
            acao()
        assert _decisoes(banco) == antes   # nem o veredito, nem o revisor, nem a pessoa
        assert banco.execute("select estado, revisor from fila_identidade where id = %s",
                             (forjado,)).fetchone() == ("pendente", None)
        assert banco.execute("select pessoa_id from candidatura where id = %s", (cand,)).fetchone()[0] == pid
    # e o MESMO revisor continua podendo corrigir a propria decisao: a clausula nao o barra
    identidade.aprovar(banco, fila_id=forjado, candidatura_id=cand, revisor="gabriel")
    assert banco.execute("select metodo, estado, revisor from identidade_decisao").fetchone() == (
        "humano", "ativa", "gabriel")
    assert banco.execute("select estado from fila_identidade where id = %s", (forjado,)).fetchone()[0] == "aprovado"


def test_aprovar_registro_que_sumiu_falha_claro(banco):
    _, cand, fila_id = _homonimo_na_fila(banco)
    banco.execute("delete from pessoa_identificador where sistema = 'camara'")
    with pytest.raises(LookupError, match="registro"):
        identidade.aprovar(banco, fila_id=fila_id, candidatura_id=cand, revisor="gabriel")


# ------------------------------------------------------------------ dois revisores ao mesmo tempo

def _esperar_lock(dsn, limite=10.0) -> bool:
    """True quando alguem no banco esta esperando um lock (o segundo revisor parado na candidatura).

    Sem esta espera o teste seria uma corrida de verdade: se a segunda thread rodasse inteira depois
    do commit da primeira, ela leria o dono novo, falharia pelo caminho certo, e o teste passaria com
    o bug no lugar. A espera garante que a leitura de dono do segundo revisor acontece ANTES do
    commit do primeiro, que e a unica ordem em que a escrita se perde.
    """
    with psycopg.connect(dsn) as espiao:
        fim = time.monotonic() + limite
        while time.monotonic() < fim:
            espiao.rollback()   # a consulta anterior nao pode congelar o instantaneo
            # `pg_stat_activity`, e nao `pg_locks`: quem espera a linha espera o lock de
            # `transactionid` do outro, e nesse lock a coluna `database` vem zerada
            esperando = espiao.execute(
                "select count(*) from pg_stat_activity where datname = current_database() "
                "and wait_event_type = 'Lock' and pid <> pg_backend_pid()"
            ).fetchone()[0]
            if esperando:
                return True
            time.sleep(0.02)
    return False


def test_dois_revisores_na_mesma_candidatura_nao_publicam_estados_contraditorios(dsn_concorrencia, sql_dir):
    """P-B: `aprovar` perdia escrita e dois revisores publicavam estados contraditorios.

    Medido pelo revisor com duas conexoes e uma thread, mesma candidatura e dois registros distintos:
    o segundo revisor fica preso no lock da linha da candidatura e, quando o primeiro faz commit,
    PROSSEGUE SEM ERRO, porque a checagem de dono leu a versao antiga em READ COMMITTED. Estado
    final: `candidatura.pessoa_id = p2`, duas decisoes `humano/ativa` para a mesma candidatura (uma
    afirmando p1, outra p2) e identificador apontando p2. A decisao de p1 fica publicada como prova
    de uma ligacao que o banco atribui a outra pessoa.

    O caminho foi aberto pelo conserto do Ruling 71: p1 precisa ter identificador de OUTRA eleicao,
    porque e nesse ramo que `aprovar` nao escreve identificador nenhum. Antes desse ramo, a chave
    primaria `(sistema, id_externo)` serializava os dois revisores por acidente.
    """
    with psycopg.connect(dsn_concorrencia, autocommit=True) as preparo:
        db.migrate(preparo, sql_dir)
        p1 = _pessoa_padrao(preparo, "100")
        _candidatura(preparo, NOME_PADRAO, NASC_PADRAO, "A1", ano=2022)
        assert identidade.resolver(preparo, "camara", 2022).aceites == 1   # p1 ganha o id de 2022
        p2 = _pessoa_padrao(preparo, "200")
        cand = _candidatura(preparo, "JOSE CARLOS DA SILVA", date(1970, 5, 5), "S1")   # data diverge
        r = identidade.resolver(preparo, "camara", 2026)
        assert (r.aceites, r.fila) == (0, 2)
        itens = dict(preparo.execute("select f.id_externo, f.id from fila_identidade f "
                                     "join candidatura c on c.id = f.candidatura_id "
                                     "where c.ano = 2026").fetchall())
    assert sorted(itens) == ["100", "200"]

    erro: dict[str, BaseException] = {}
    com_a = psycopg.connect(dsn_concorrencia)
    com_b = psycopg.connect(dsn_concorrencia)
    try:
        com_a.execute("select 1")   # transacao externa: o `aprovar` de A grava e NAO commita ainda
        identidade.aprovar(com_a, fila_id=itens["100"], candidatura_id=cand, revisor="r1")

        def segundo_revisor():
            try:
                identidade.aprovar(com_b, fila_id=itens["200"], candidatura_id=cand, revisor="r2")
                com_b.commit()
            except BaseException as e:   # noqa: BLE001 - o teste quer saber se houve erro, e qual
                erro["b"] = e
                com_b.rollback()

        thread = threading.Thread(target=segundo_revisor)
        thread.start()
        assert _esperar_lock(dsn_concorrencia), "o segundo revisor nao ficou preso no lock da candidatura"
        com_a.commit()
        thread.join(timeout=20)
        assert not thread.is_alive()
    finally:
        com_a.close()
        com_b.close()

    with psycopg.connect(dsn_concorrencia) as conferencia:
        decisoes = conferencia.execute(
            "select pessoa_id, metodo, estado from identidade_decisao where candidatura_id = %s "
            "order by pessoa_id", (cand,)).fetchall()
        dono = conferencia.execute("select pessoa_id from candidatura where id = %s", (cand,)).fetchone()[0]
        identificadores = conferencia.execute(
            "select id_externo, pessoa_id, revisor from pessoa_identificador where sistema = 'tse' "
            "order by id_externo").fetchall()
        estados = dict(conferencia.execute(
            "select f.id_externo, f.estado from fila_identidade f join candidatura c on c.id = f.candidatura_id "
            "where c.ano = 2026").fetchall())
    assert "b" in erro, f"o segundo revisor prosseguiu sem erro; decisoes publicadas: {decisoes}"
    # erro de identidade, nomeando a candidatura: quem esta na tela de revisao precisa entender o que
    # houve. Violacao de constraint do banco tambem barraria a publicacao, mas chegaria ao revisor
    # como erro de integridade, e o codigo tem de barrar antes disso
    assert isinstance(erro["b"], ValueError), f"o segundo revisor falhou por {type(erro['b']).__name__}"
    assert str(cand) in str(erro["b"])
    assert decisoes == [(p1, "humano", "ativa")]           # UMA decisao ativa, e e a de quem venceu
    assert dono == p1                                      # a escrita do primeiro revisor nao se perdeu
    assert identificadores == [("2022:1:SP:A1", p1, None)]  # p2 nunca publicou identificador
    assert estados == {"100": "aprovado", "200": "pendente"}
    assert p2 not in [d[0] for d in decisoes]


# ------------------------------------------------------------------ escopo, poda e validacao

def test_escopo_nao_apaga_a_fila_de_quem_esta_fora_dele(base_camara_e_tse2026):
    # Ruling 68: a fila e populada por uma rodada COMPLETA, depois roda-se um escopo pequeno
    conn = base_camara_e_tse2026
    identidade.resolver(conn, "camara", 2026)
    antes = _fila(conn)
    assert len(antes) == 5
    dentro = antes[0][2]
    r = identidade.resolver(conn, "camara", 2026, escopo=[dentro])
    assert r.aceites + r.fila + r.rejeicoes + r.sem_candidato + r.ja_decididos + r.reprovados == 1
    assert _fila(conn) == antes   # os 5 itens, com os mesmos ids


def test_escopo_invalido_falha_alto(banco):
    _pessoa_padrao(banco, "100")
    _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    for ruim in ([100], ["nao-existe"], []):
        with pytest.raises(ValueError, match="escopo"):
            identidade.resolver(banco, "camara", 2026, escopo=ruim)
    assert _ids_tse(banco) == []   # nada foi escrito


def test_escopo_parcial_resolve_os_que_casam_e_reporta_os_que_nao(banco):
    # Ruling 76: nem aborta a rodada nem cala a discordancia entre quem chamou e o banco
    _pessoa_padrao(banco, "100")
    _pessoa(banco, "MARIA APARECIDA SOUZA", date(1980, 2, 2), "200")
    _pessoa(banco, "PEDRO ALVES LIMA", date(1990, 3, 3), "300")   # fora do escopo
    _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1")
    _candidatura(banco, "MARIA APARECIDA SOUZA", date(1980, 2, 2), "S2")
    _candidatura(banco, "PEDRO ALVES LIMA", date(1990, 3, 3), "S3")
    r = identidade.resolver(banco, "camara", 2026, escopo=["100", "200", "999"])
    assert (r.aceites, r.escopo_nao_casado) == (2, 1)
    assert r.aceites + r.fila + r.rejeicoes + r.sem_candidato + r.ja_decididos + r.reprovados == 2
    assert [i[1] for i in _ids_tse(banco)] != [] and len(_ids_tse(banco)) == 2   # o 300 nao foi tocado
    assert identidade.resolver(banco, "camara", 2026).escopo_nao_casado == 0


def test_cargo_e_comparado_sem_diferenca_de_caixa_e_ausencia_total_falha_alto(banco):
    _pessoa_padrao(banco, "100")
    _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "S1", cargo="Deputado Federal ")
    assert identidade.resolver(banco, "camara", 2026).aceites == 1
    with pytest.raises(ValueError, match="nenhuma candidatura"):
        identidade.resolver(banco, "senado", 2026)   # ha candidatura em 2026, mas nenhuma de SENADOR
    with pytest.raises(ValueError, match="nenhuma candidatura"):
        identidade.resolver(banco, "camara", 2024)


def test_identificador_distingue_turno_e_unidade_eleitoral(banco):
    # achado 10: o SQ colide entre unidades eleitorais (91 pares medidos em 2012)
    _pessoa_padrao(banco, "100")
    _pessoa(banco, "MARIA APARECIDA SOUZA", date(1980, 2, 2), "200")
    _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "777", uf="SP")
    _candidatura(banco, "MARIA APARECIDA SOUZA", date(1980, 2, 2), "777", uf="RJ")   # mesmo SQ, outra UE
    assert identidade.resolver(banco, "camara", 2026).aceites == 2
    assert [i[0] for i in _ids_tse(banco)] == ["2026:1:RJ:777", "2026:1:SP:777"]


def test_indice_do_banco_impede_dois_identificadores_do_mesmo_sistema_por_pessoa(banco):
    # Absorveu `test_uma_pessoa_nao_tem_dois_identificadores_do_mesmo_sistema` (teste 4 do plano),
    # apagado nesta rodada: ele fazia `group by having count(*) > 1` sobre o que o indice da 009 torna
    # impossivel, entao nao podia falhar, e este cobre as duas pontas do indice (recusa e permissao).
    pid = _pessoa_padrao(banco, "100")
    cid = _coleta(banco)
    ins = ("insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, coleta_id) "
           "values (%s, %s, %s, 1, 'humano', %s)")
    with pytest.raises(psycopg.errors.UniqueViolation):   # a pessoa ja tem o seu 'camara'
        with banco.transaction():
            banco.execute(ins, (pid, "camara", "b", cid))
    banco.execute(ins, (pid, "tse", "a", cid))
    with pytest.raises(psycopg.errors.UniqueViolation):
        with banco.transaction():
            banco.execute(ins, (pid, "tse", "b", cid))
    banco.execute(ins, (pid, "tcu", "x", cid))   # fora dos tres sistemas, varios sao legitimos
    banco.execute(ins, (pid, "tcu", "y", cid))


# ------------------------------------------------------------------ idempotencia e fronteiras

def test_rodar_duas_vezes_nao_duplica_nem_muda_nada(base_camara_e_tse2026):
    conn = base_camara_e_tse2026
    r1 = identidade.resolver(conn, "camara", 2026)
    estado1 = (_ids_tse(conn), _fila(conn))
    r2 = identidade.resolver(conn, "camara", 2026)
    assert r1 == r2
    assert (_ids_tse(conn), _fila(conn)) == estado1


def test_fila_pendente_e_atualizada_no_lugar_e_nao_acumula(banco):
    _, c1, fila_id = _homonimo_na_fila(banco)
    antes = _fila(banco)
    # o TSE republica o nome sem o "DA": mesmo primeiro e ultimo nome, score diferente, ainda na fila
    banco.execute("update candidatura set nome_civil = 'JOSE CARLOS SILVA' where id = %s", (c1,))
    identidade.resolver(banco, "camara", 2026)
    identidade.resolver(banco, "camara", 2026)
    depois = _fila(banco)
    assert len(depois) == 1 and depois[0][0] == fila_id and depois[0][5] == "pendente"
    assert depois[0][4] != antes[0][4]   # o score novo foi gravado, no mesmo item (o revisor pode estar nele)


def test_candidato_que_passa_a_aceite_sai_da_fila_pendente(banco):
    pid, cand, _ = _homonimo_na_fila(banco)
    banco.execute("update candidatura set nascimento = %s where id = %s", (date(1970, 1, 1), cand))   # TSE corrigiu
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.aceites, r.fila) == (1, 0)
    assert _fila(banco) == []
    assert _ids_tse(banco)[0][1:3] == (pid, "nome_nascimento")


def test_pessoa_com_duas_eleicoes_mantem_um_unico_identificador_tse(banco):
    pid = _pessoa_padrao(banco, "100")
    c22 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "A1", ano=2022)
    c26 = _candidatura(banco, NOME_PADRAO, NASC_PADRAO, "B1", ano=2026)
    assert identidade.resolver(banco, "camara", 2022).aceites == 1
    assert identidade.resolver(banco, "camara", 2026).aceites == 1
    assert len(_ids_tse(banco)) == 1   # a chave (sistema, id_externo) faria uma linha por eleicao
    assert dict(banco.execute("select id, pessoa_id from candidatura").fetchall()) == {c22: pid, c26: pid}


def test_resolver_nao_faz_chamada_de_rede(base_camara_e_tse2026, bloquear_rede):
    identidade.resolver(base_camara_e_tse2026, "camara", 2026)


def test_sistema_desconhecido_falha_alto(banco):
    with pytest.raises(ValueError, match="sistema"):
        identidade.resolver(banco, "tcu", 2026)


# ------------------------------------------------------------------ fonte real (piso de aceite)

RAW_REAL = os.environ.get("PORTAL_RAW_REAL")


@pytest.mark.skipif(not RAW_REAL, reason=(
    "NAO VERIFICADO: o piso de 70% de aceite (77,8% medido em 2026-11-05, 504 de 648 deputados da legislatura 57 contra o "
    "TSE 2026 real) e o numero principal da Tarefa 8 e so e checado com a camada bruta real. Para verificar: "
    "PORTAL_RAW_REAL=<pasta raw/ com camara_arquivos/deputados e tse_cdn/consulta_cand_2026 coletados> "
    "pytest tests/test_pipeline_identidade.py -k piso_de_aceite -rs"))
def test_piso_de_aceite_na_fonte_real(banco, tmp_path):
    """648 deputados da legislatura 57 contra os candidatos reais do TSE 2026: o piso de 70% e medido
    na fonte, nao na fixture (a fixture so tem SP e RJ e nao tem como alcancar o piso)."""
    def ultimo(fonte, recurso):
        return sorted(Path(RAW_REAL, fonte, recurso).glob("dt_coleta=*/dados.parquet"))[-1]

    deputados = pl.read_parquet(ultimo(camara.FONTE, camara.RECURSO))
    leg57 = deputados.filter((pl.col("idLegislaturaInicial").cast(pl.Int32) <= 57)
                             & (pl.col("idLegislaturaFinal").cast(pl.Int32) >= 57))
    recorte = tmp_path / "deputados57.parquet"
    leg57.write_parquet(recorte)
    cid = db.registrar_coleta(banco, camara.FONTE, camara.RECURSO, "u", recorte.as_posix(), "ok", leg57.height, None)
    load.carregar_camara_deputados(banco, cid)
    cid_tse = db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2026", "u",
                                  ultimo(tse.FONTE, "consulta_cand_2026").as_posix(), "ok", 1, None)
    load.carregar_tse_candidatos(banco, cid_tse)
    escopo = [uri.rsplit("/", 1)[1] for uri in leg57["uri"]]
    r = identidade.resolver(banco, "camara", 2026, escopo=escopo)
    total = leg57.height
    assert total == 648
    assert r.aceites + r.fila + r.rejeicoes + r.sem_candidato + r.ja_decididos == total
    assert r.aceites / total >= 0.70, f"aceite caiu para {r.aceites / total:.1%}, medido foi 77,8% em 2026-11-05"
    # a invariante sobre `identidade_decisao` (Ruling 69), e nao sobre `pessoa_identificador`: a
    # consulta antiga nao enxerga a segunda eleicao de cada pessoa, e nem exercitava a tabela nova
    assert _aceites_ativos_divergentes(banco) == 0
    ativas = banco.execute("select count(*) from identidade_decisao where metodo = 'nome_nascimento' "
                           "and estado = 'ativa'").fetchone()[0]
    assert ativas == r.aceites, f"{r.aceites} aceites e {ativas} decisoes ativas: uma por par"
