"""Pipeline de identidade (Tarefa 8): quem decide que o deputado X e o candidato Y e a mesma pessoa.

Dois tipos de dado, de proposito. A base de fixtures reais (50 deputados da Camara, 400 candidatos do
TSE 2026 de SP e RJ) prova o pipeline ponta a ponta. Os casos montados a mao provam o portao de
seguranca: homonimo de data diferente tem score 1,0 e so a data o impede de virar aceite.
"""
import os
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


def _coleta(conn) -> int:
    return db.registrar_coleta(conn, "x", "y", "u", "p", "ok", 0, None)


def _pessoa(conn, nome, nasc, id_externo, sistema="camara") -> int:
    cid = _coleta(conn)
    pid = conn.execute("insert into pessoa (nome_civil, nascimento, coleta_id) values (%s, %s, %s) returning id",
                       (nome, nasc, cid)).fetchone()[0]
    conn.execute("insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, coleta_id) "
                 "values (%s, %s, %s, 1, 'fonte_direta', %s)", (pid, sistema, id_externo, cid))
    return pid


def _candidatura(conn, nome, nasc, sq, *, ano=2026, cargo="DEPUTADO FEDERAL", uf="SP") -> int:
    return conn.execute(
        "insert into candidatura (ano, turno, cargo, uf, sg_ue, sq_candidato, nome_civil, nascimento, coleta_id) "
        "values (%s, 1, %s, %s, %s, %s, %s, %s, %s) returning id",
        (ano, cargo, uf, uf, sq, nome, nasc, _coleta(conn))).fetchone()[0]


def _ids_tse(conn):
    return conn.execute("select id_externo, pessoa_id, metodo, revisor, candidatura_id "
                        "from pessoa_identificador where sistema = 'tse' order by id_externo").fetchall()


def _fila(conn):
    return conn.execute("select id, sistema, id_externo, candidatura_id, score, estado from fila_identidade "
                        "order by id").fetchall()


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
    assert r.aceites / total >= 0.70


def test_todo_aceite_tem_data_de_nascimento_igual(base_camara_e_tse2026):
    r = identidade.resolver(base_camara_e_tse2026, "camara", 2026)
    assert r.aceites > 0   # sem aceite a consulta abaixo passaria vazia
    with base_camara_e_tse2026.cursor() as c:
        c.execute("""select count(*), count(*) filter (where p.nascimento is distinct from ca.nascimento)
                     from pessoa_identificador pi
                     join candidatura ca on ca.id = pi.candidatura_id
                     join pessoa p on p.id = pi.pessoa_id
                     where pi.metodo = 'nome_nascimento'""")
        juntados, divergentes = c.fetchone()
        c.execute("select count(*) from pessoa_identificador where metodo = 'nome_nascimento'")
        aceitos = c.fetchone()[0]
    assert divergentes == 0
    # o join tem de alcancar todos os aceites: sem candidatura_id gravada ele passaria vazio
    assert juntados == aceitos == r.aceites


def test_decisao_humana_nao_e_sobrescrita(base_camara_e_tse2026):
    conn = base_camara_e_tse2026
    identidade.resolver(conn, "camara", 2026)
    fila_id, id_externo, cand = conn.execute(
        "select id, id_externo, candidatura_id from fila_identidade order by id limit 1").fetchone()
    identidade.aprovar(conn, fila_id=fila_id, candidatura_id=cand, revisor="gabriel")
    identidade.resolver(conn, "camara", 2026)   # roda de novo
    with conn.cursor() as c:
        c.execute("select candidatura_id, revisor from pessoa_identificador where revisor is not null")
        assert c.fetchall() == [(cand, "gabriel")]
        c.execute("select estado, revisor from fila_identidade where id = %s", (fila_id,))
        assert c.fetchone() == ("aprovado", "gabriel")


def test_uma_pessoa_nao_tem_dois_identificadores_do_mesmo_sistema(base_camara_e_tse2026):
    identidade.resolver(base_camara_e_tse2026, "camara", 2026)
    with base_camara_e_tse2026.cursor() as c:
        c.execute("""select count(*) from (select pessoa_id, sistema from pessoa_identificador
                     group by 1,2 having count(*) > 1) x""")
        assert c.fetchone()[0] == 0


# ------------------------------------------------------------------ o portao da data de nascimento

def test_homonimo_de_data_diferente_nao_vira_aceite_mesmo_com_score_cheio(banco):
    _pessoa(banco, "JOSE CARLOS DA SILVA", date(1970, 1, 1), "100")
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
    pid = _pessoa(banco, "JOSE CARLOS DA SILVA", date(1970, 1, 1), "100")
    cand = _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 1, 1), "S1")
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.aceites, r.fila, r.rejeicoes, r.sem_candidato) == (1, 0, 0, 0)
    assert _ids_tse(banco) == [("2026:S1", pid, "nome_nascimento", None, cand)]
    assert banco.execute("select pessoa_id from candidatura where id = %s", (cand,)).fetchone()[0] == pid
    assert _fila(banco) == []
    confianca, coleta = banco.execute("select confianca, coleta_id from pessoa_identificador "
                                      "where sistema = 'tse'").fetchone()
    assert float(confianca) >= 0.95
    assert coleta == banco.execute("select coleta_id from candidatura where id = %s", (cand,)).fetchone()[0]


def test_candidatura_de_outro_cargo_ou_outro_ano_nao_e_candidata(banco):
    _pessoa(banco, "JOSE CARLOS DA SILVA", date(1970, 1, 1), "100")
    _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 1, 1), "S1", cargo="DEPUTADO ESTADUAL")
    _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 1, 1), "S2", ano=2022)
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.aceites, r.fila, r.sem_candidato) == (0, 0, 1)


def test_dois_deputados_identicos_nao_levam_a_mesma_candidatura(banco):
    # duplicata na base: o mesmo nome e a mesma data em dois registros. A candidatura e uma so.
    _pessoa(banco, "JOSE CARLOS DA SILVA", date(1970, 1, 1), "100")
    _pessoa(banco, "JOSE CARLOS DA SILVA", date(1970, 1, 1), "101")
    _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 1, 1), "S1")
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
    pid = _pessoa(conn, "JOSE CARLOS DA SILVA", date(1970, 1, 1), "100")
    cand = _candidatura(conn, "JOSE CARLOS DA SILVA", date(1970, 5, 5), "S1")
    identidade.resolver(conn, "camara", 2026)
    (fila_id,) = conn.execute("select id from fila_identidade").fetchone()
    return pid, cand, fila_id


def test_aprovar_grava_o_identificador_humano_e_a_candidatura(banco):
    pid, cand, fila_id = _homonimo_na_fila(banco)
    identidade.aprovar(banco, fila_id=fila_id, candidatura_id=cand, revisor="gabriel")
    assert _ids_tse(banco) == [("2026:S1", pid, "humano", "gabriel", cand)]
    assert banco.execute("select pessoa_id from candidatura where id = %s", (cand,)).fetchone()[0] == pid
    estado, revisor, revisado = banco.execute(
        "select estado, revisor, revisado_em is not null from fila_identidade").fetchone()
    assert (estado, revisor, revisado) == ("aprovado", "gabriel", True)


def test_humano_pode_escolher_outra_candidatura_que_a_proposta(banco):
    pid, c1, fila_id = _homonimo_na_fila(banco)
    c2 = _candidatura(banco, "JOSE C DA SILVA", date(1975, 3, 3), "S2")
    identidade.aprovar(banco, fila_id=fila_id, candidatura_id=c2, revisor="gabriel")
    assert _ids_tse(banco) == [("2026:S2", pid, "humano", "gabriel", c2)]
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c1,)).fetchone()[0] is None
    assert banco.execute("select candidatura_id from fila_identidade").fetchone()[0] == c2


def test_decisao_humana_vence_um_aceite_que_o_algoritmo_faria_depois(banco):
    # o humano aprovou o homonimo C1 (erro de digitacao da data no TSE). Depois aparece C2, que o
    # algoritmo aceitaria sozinho (data igual). A decisao humana nao pode ser tocada nem concorrida.
    pid, c1, fila_id = _homonimo_na_fila(banco)
    identidade.aprovar(banco, fila_id=fila_id, candidatura_id=c1, revisor="gabriel")
    c2 = _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 1, 1), "S2")
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.aceites, r.ja_decididos) == (0, 1)
    assert _ids_tse(banco) == [("2026:S1", pid, "humano", "gabriel", c1)]
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c2,)).fetchone()[0] is None


def test_aceite_do_algoritmo_nao_toma_a_candidatura_que_um_humano_deu_a_outra_pessoa(banco):
    # Q foi aprovada por humano para S1. O algoritmo, rodando para P (identica e de data igual a S1),
    # nao pode sobrescrever a linha de Q nem lhe tomar a candidatura: P vai para a fila.
    q, c1, fila_id = _homonimo_na_fila(banco)
    identidade.aprovar(banco, fila_id=fila_id, candidatura_id=c1, revisor="gabriel")
    banco.execute("update candidatura set nascimento = %s where id = %s", (date(1990, 9, 9), c1))
    _pessoa(banco, "JOSE CARLOS DA SILVA", date(1990, 9, 9), "200")
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.aceites, r.fila, r.ja_decididos) == (0, 1, 1)
    assert _ids_tse(banco) == [("2026:S1", q, "humano", "gabriel", c1)]
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c1,)).fetchone()[0] == q


def test_reprovar_fecha_o_par_e_ele_nao_volta_para_a_fila(banco):
    _, cand, fila_id = _homonimo_na_fila(banco)
    identidade.reprovar(banco, fila_id=fila_id, revisor="gabriel")
    r = identidade.resolver(banco, "camara", 2026)
    assert (r.fila, r.aceites) == (0, 0)
    assert [(f[3], f[5]) for f in _fila(banco)] == [(cand, "reprovado")]
    assert _ids_tse(banco) == []
    assert banco.execute("select revisor from fila_identidade").fetchone()[0] == "gabriel"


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
    _pessoa(banco, "JOSE CARLOS DA SILVA", date(1970, 1, 1), "100")
    _pessoa(banco, "MARIA APARECIDA SOUZA", date(1980, 2, 2), "200")   # nunca disputou
    _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 1, 1), "S1")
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


def test_aceite_antigo_nao_e_rebaixado_nem_reatribuido_quando_a_fonte_muda(banco):
    # P foi aceita em C1. O TSE republica C1 com outra data e aparece Q, identica a P, com essa data.
    # A candidatura nao pode passar silenciosamente de P para Q, e o aceite de P nao e desfeito.
    p = _pessoa(banco, "JOSE CARLOS DA SILVA", date(1970, 1, 1), "100")
    c1 = _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 1, 1), "S1")
    assert identidade.resolver(banco, "camara", 2026).aceites == 1
    antes = _ids_tse(banco)
    banco.execute("update candidatura set nascimento = %s where id = %s", (date(1970, 6, 6), c1))
    _pessoa(banco, "JOSE CARLOS DA SILVA", date(1970, 6, 6), "101")
    r = identidade.resolver(banco, "camara", 2026)
    assert r.aceites == 0 and r.fila == 2   # P: data agora diverge; Q: candidatura ja e de P
    assert _ids_tse(banco) == antes == [("2026:S1", p, "nome_nascimento", None, c1)]
    assert banco.execute("select pessoa_id from candidatura where id = %s", (c1,)).fetchone()[0] == p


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
    pid = _pessoa(banco, "JOSE CARLOS DA SILVA", date(1970, 1, 1), "100")
    c22 = _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 1, 1), "A1", ano=2022)
    c26 = _candidatura(banco, "JOSE CARLOS DA SILVA", date(1970, 1, 1), "B1", ano=2026)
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
    "NAO VERIFICADO: o piso de 70% de aceite (77,8% medido, 504 de 648 deputados da legislatura 57 contra o "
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
    assert r.aceites / total >= 0.70, f"aceite caiu para {r.aceites / total:.1%}, medido foi 77,6%"
    divergentes = banco.execute(
        "select count(*) from pessoa_identificador pi join candidatura ca on ca.id = pi.candidatura_id "
        "join pessoa p on p.id = pi.pessoa_id where pi.metodo = 'nome_nascimento' "
        "and p.nascimento is distinct from ca.nascimento").fetchone()[0]
    assert divergentes == 0
