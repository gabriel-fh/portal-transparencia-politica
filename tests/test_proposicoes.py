"""Tarefa 10: proposicoes, autoria e tema.

Fixtures: fatias de dados REAIS de 2025 medidas em 2026-11-05: 53 proposicoes, 64 linhas de autoria (3 de
proposicoes que o arquivo de proposicoes nao traz) e 14 temas. O arquivo real de autoria de 2025 tem 154579
linhas: 139370 Deputado(a), 2131 Senador(a) (47 com id da Camara) e 13078 de autor que nao e pessoa.
"""
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import psycopg
import pytest

from portal import db, raw
from portal.http import Cliente
from portal.pipeline import load
from portal.sources import camara

FIXTURES = Path(__file__).resolve().parent / "fixtures"

PROPOSICOES_NA_FIXTURE = 53
AUTORIAS_NA_FIXTURE = 64
AUTORIAS_DE_PROPOSICAO_AUSENTE = 3
# Duas proposicoes do deputado 178933 (Sergio Souza) e duas do 204472: a fonte os lista como Senador(a) E como
# Deputado(a) na mesma proposicao, o que e a mesma pessoa duas vezes.
AUTORIAS_REPETIDAS = 4
TEMAS_NA_FIXTURE = 14


@pytest.fixture
def banco(conn, sql_dir):
    db.migrate(conn, sql_dir)
    return conn


def _ler(nome: str) -> bytes:
    return (FIXTURES / nome).read_bytes()


def _csv(nome):
    return camara.parse_csv(_ler(nome))


def _gravar(conn, recurso, df):
    return raw.gravar(conn, camara.FONTE, recurso, "http://fixture", df)


@pytest.fixture
def base_deputados(banco, tmp_raw):
    ids = SimpleNamespace()
    ids.deputados = raw.gravar(banco, camara.FONTE, camara.RECURSO, "http://fixture", _csv("camara_deputados_presenca.csv"))
    load.carregar_camara_deputados(banco, ids.deputados)
    return ids


@pytest.fixture
def base_proposicoes(banco, base_deputados):
    ids = base_deputados
    ids.proposicoes = _gravar(banco, camara.recurso_proposicoes(2025), _csv("camara_proposicoes_amostra.csv"))
    load.carregar_proposicoes(banco, ids.proposicoes)
    ids.autores = _gravar(banco, camara.recurso_autores(2025), _csv("camara_autores_amostra.csv"))
    load.carregar_autores(banco, ids.autores)
    ids.temas = _gravar(banco, camara.recurso_temas(2025), _csv("camara_temas_amostra.csv"))
    load.carregar_temas(banco, ids.temas)
    return ids


def _descartados(conn, coleta_id):
    return conn.execute("select descartados from coleta where id = %s", (coleta_id,)).fetchone()[0]


# ------------------------------------------------------------------ o teste do plano, corrigido (Ruling 51)

def test_autoria_liga_proposicao_a_pessoa_resolvida(banco, base_proposicoes):
    """Zero `pessoa_id` nulo ENTRE OS DEPUTADOS. O plano dizia zero no total, e isso e insatisfazivel."""
    deputados = banco.execute("select count(*) from proposicao_autoria where codigo_tipo_autor = '10000'").fetchone()[0]
    assert deputados == 39      # 41 linhas no CSV, 2 delas a repeticao da mesma pessoa; sem isto "zero nulos" seria verdade vazia
    assert banco.execute("select count(*) from proposicao_autoria where codigo_tipo_autor = '10000' and pessoa_id is null"
                         ).fetchone()[0] == 0


def test_autor_institucional_entra_com_pessoa_nula_e_nao_e_descartado(banco, base_proposicoes):
    por_tipo = dict(banco.execute(
        "select tipo_autor, count(*) from proposicao_autoria where pessoa_id is null group by 1").fetchall())
    # a conta esperada vem do CSV, nao do banco: autoria sem id de deputado, de proposicao que existe
    csv_aut = _csv("camara_autores_amostra.csv").filter(
        (pl.col("idDeputadoAutor") == "") & pl.col("idProposicao").is_in(_csv("camara_proposicoes_amostra.csv")["id"].implode()))
    assert por_tipo == dict(csv_aut.group_by("tipoAutor").len().iter_rows())
    assert por_tipo["Órgão do Poder Executivo"] == 6 and por_tipo["COMISSÃO PERMANENTE"] == 4
    # o nome da fonte fica: e o que o portal mostra no lugar de uma pessoa
    assert banco.execute("select count(*) from proposicao_autoria where pessoa_id is null and nome_autor is not null"
                         ).fetchone()[0] == sum(por_tipo.values())


def test_senador_sem_id_da_camara_fica_sem_pessoa_com_o_nome(banco, base_proposicoes):
    linhas = banco.execute(
        "select nome_autor from proposicao_autoria where codigo_tipo_autor = '20000' and pessoa_id is null").fetchall()
    assert len(linhas) == 3 and all(n for (n,) in linhas)


def test_contagens_gravadas(banco, base_proposicoes):
    assert banco.execute("select count(*) from proposicao").fetchone()[0] == PROPOSICOES_NA_FIXTURE
    assert banco.execute("select count(*) from proposicao_autoria").fetchone()[0] == (
        AUTORIAS_NA_FIXTURE - AUTORIAS_DE_PROPOSICAO_AUSENTE - AUTORIAS_REPETIDAS)
    assert banco.execute("select count(*) from proposicao_tema").fetchone()[0] == TEMAS_NA_FIXTURE


def test_descartados_contam_a_proposicao_ausente_e_a_repeticao(banco, base_proposicoes):
    assert _descartados(banco, base_proposicoes.autores) == AUTORIAS_DE_PROPOSICAO_AUSENTE + AUTORIAS_REPETIDAS
    assert _descartados(banco, base_proposicoes.proposicoes) == 0
    assert _descartados(banco, base_proposicoes.temas) == 0


SOUZA = ("178933", ("2528103", "2568964"))      # a fonte: Senador(a) ordem 1 (sem partido e UF), Deputado(a) ordem 2 (MDB, PR)
MEDEIROS = ("204472", ("2575275", "2575277"))   # a fonte: Deputado(a) ordem 1 (PL, MT), Senador(a) ordem 2 (sem partido e UF)


def _linha_de(conn, proposicao, deputado):
    return conn.execute(
        "select a.ordem, a.codigo_tipo_autor, a.partido, a.uf, a.rotulo_verificado from proposicao_autoria a "
        "join proposicao p on p.id = a.proposicao_id join pessoa_identificador i on i.pessoa_id = a.pessoa_id "
        "and i.sistema = 'camara' where p.id_externo = %s and i.id_externo = %s", (proposicao, deputado)).fetchall()


def test_a_mesma_pessoa_na_mesma_proposicao_fica_uma_vez(banco, base_proposicoes):
    bruto = _csv("camara_autores_amostra.csv").filter(pl.col("idDeputadoAutor") == "178933")
    assert bruto.height > bruto["idProposicao"].n_unique()       # o arquivo tem a repeticao
    assert banco.execute(
        "select count(*) from (select proposicao_id, pessoa_id from proposicao_autoria where pessoa_id is not null "
        "group by 1, 2 having count(*) > 1) x").fetchone()[0] == 0


def test_sem_mandato_que_verifique_fica_a_de_menor_ordem_e_marcada_nao_verificada(banco, base_proposicoes):
    """Ruling 104, passo 2: ninguem verifica (a fixture nao carrega o mandato de 178933 nem de 204472)."""
    for deputado, proposicoes in (SOUZA, MEDEIROS):
        for proposicao in proposicoes:
            (ordem, tipo, _, _, verificado), = _linha_de(banco, proposicao, deputado)
            assert ordem == 1 and verificado is False


def test_o_rotulo_que_casa_com_mandato_vence_a_posicao(banco, base_proposicoes):
    """Ruling 104, passo 1: com o mandato de deputado carregado, fica a linha Deputado(a) mesmo sendo a de ordem 2."""
    pessoa = banco.execute("select pessoa_id from pessoa_identificador where sistema = 'camara' and id_externo = '178933'").fetchone()[0]
    banco.execute("insert into mandato (pessoa_id, cargo, uf, inicio, fim, coleta_id) values (%s, 'deputado_federal', 'PR', "
                  "'2023-02-01', '2027-01-31', %s)", (pessoa, base_proposicoes.deputados))
    load.carregar_autores(banco, base_proposicoes.autores)       # recarga: a escolha muda, e a linha antiga sai
    for proposicao in SOUZA[1]:
        (ordem, tipo, partido, uf, verificado), = _linha_de(banco, proposicao, "178933")
        assert (ordem, tipo, partido, uf, verificado) == (2, "10000", "MDB", "PR", True)
    # o grupo que a posicao ja acertava continua: Medeiros ainda sem mandato carregado, ordem 1, nao verificado
    (ordem, _, _, _, verificado), = _linha_de(banco, MEDEIROS[1][0], "204472")
    assert (ordem, verificado) == (1, False)


def test_mandato_fora_da_data_de_apresentacao_nao_verifica_o_rotulo(banco, base_proposicoes):
    """O mandato tem de valer NA DATA da proposicao: mandato que acabou antes, ou comecou depois, nao verifica."""
    pessoa = banco.execute("select pessoa_id from pessoa_identificador where sistema = 'camara' and id_externo = '178933'").fetchone()[0]
    for inicio, fim in (("2015-02-01", "2019-01-31"), ("2026-12-01", "2027-01-31")):
        banco.execute("delete from mandato where pessoa_id = %s", (pessoa,))
        banco.execute("insert into mandato (pessoa_id, cargo, uf, inicio, fim, coleta_id) values (%s, 'deputado_federal', 'PR', %s, %s, %s)",
                      (pessoa, inicio, fim, base_proposicoes.deputados))
        load.carregar_autores(banco, base_proposicoes.autores)
        (ordem, _, _, _, verificado), = _linha_de(banco, SOUZA[1][0], "178933")
        assert (ordem, verificado) == (1, False), (inicio, fim)


def test_mandato_de_senador_da_pessoa_verifica_o_rotulo_senador(banco, base_proposicoes):
    """Inverso: se o mandato carregado e de senador, vence a linha Senador(a), mesmo sendo a de ordem 2."""
    pessoa = banco.execute("select pessoa_id from pessoa_identificador where sistema = 'camara' and id_externo = '204472'").fetchone()[0]
    banco.execute("insert into mandato (pessoa_id, cargo, uf, inicio, fim, coleta_id) values (%s, 'senador', 'MT', "
                  "'2019-02-01', '2027-01-31', %s)", (pessoa, base_proposicoes.deputados))
    load.carregar_autores(banco, base_proposicoes.autores)
    (ordem, tipo, _, _, verificado), = _linha_de(banco, MEDEIROS[1][0], "204472")
    assert (ordem, tipo, verificado) == (2, "20000", True)


def test_rotulo_verificado_confere_com_outra_consulta_e_e_nulo_para_quem_nao_e_pessoa(banco, base_proposicoes):
    banco.execute("insert into mandato (pessoa_id, cargo, uf, inicio, fim, coleta_id) select pessoa_id, 'deputado_federal', 'PR', "
                  "'2023-02-01', '2027-01-31', %s from pessoa_identificador where sistema = 'camara' and id_externo = '178933'",
                  (base_proposicoes.deputados,))
    load.carregar_autores(banco, base_proposicoes.autores)
    divergentes = banco.execute(
        "select count(*) from proposicao_autoria a join proposicao p on p.id = a.proposicao_id where a.pessoa_id is not null "
        "and a.rotulo_verificado is distinct from exists (select 1 from mandato m where m.pessoa_id = a.pessoa_id "
        "and m.cargo = (case a.codigo_tipo_autor when '10000' then 'deputado_federal' else 'senador' end) "
        "and daterange(m.inicio, m.fim, '[]') @> p.data_apresentacao)").fetchone()[0]
    assert divergentes == 0
    por_estado = dict(banco.execute("select rotulo_verificado, count(*) from proposicao_autoria group by 1").fetchall())
    assert por_estado[True] > 0 and por_estado[False] > 0       # os tres estados existem de verdade
    assert por_estado[None] == banco.execute("select count(*) from proposicao_autoria where pessoa_id is null").fetchone()[0]


def test_autoria_sem_mandato_na_data_e_aceita_e_marcada_nao_verificada(banco, base_proposicoes):
    """Item 9: a AUSENCIA de pos-condicao de mandato na autoria e deliberada, e o teste a defende.

    A fixture tem Deputado(a) sem mandato carregado na data (Medeiros e Souza): a carga os aceitou e os marcou. Quem
    acrescentar a guarda por analogia com a presenca quebra este teste, e quebraria a carga real (396 de 139397 em 2025).
    """
    sem_mandato = banco.execute(
        "select count(*) from proposicao_autoria a join proposicao p on p.id = a.proposicao_id where a.codigo_tipo_autor = '10000' "
        "and not exists (select 1 from mandato m where m.pessoa_id = a.pessoa_id and m.cargo = 'deputado_federal' "
        "and p.data_apresentacao between m.inicio and coalesce(m.fim, '9999-12-31'))").fetchone()[0]
    assert sem_mandato > 0
    assert banco.execute("select count(*) from proposicao_autoria where codigo_tipo_autor = '10000' and not rotulo_verificado"
                         ).fetchone()[0] == sem_mandato


def test_autores_sem_proposicoes_carregadas_levanta_dizendo_qual_carga_vem_antes(banco, base_deputados):
    """Ruling 105."""
    cid = _gravar(banco, camara.recurso_autores(2025), _csv("camara_autores_amostra.csv"))
    with pytest.raises(ValueError, match=r"nada foi gravado e 64 autoria.s. .*carregar_proposicoes"):
        load.carregar_autores(banco, cid)
    assert banco.execute("select count(*) from proposicao_autoria").fetchone()[0] == 0
    assert _descartados(banco, cid) is None


def test_temas_sem_proposicoes_carregadas_levanta(banco, base_deputados):
    cid = _gravar(banco, camara.recurso_temas(2025), _csv("camara_temas_amostra.csv"))
    with pytest.raises(ValueError, match=r"nada foi gravado e 14 tema.s. .*carregar_proposicoes"):
        load.carregar_temas(banco, cid)


def test_arquivo_vazio_de_autores_nao_levanta(banco, base_deputados):
    """So vira erro o que tem a assinatura (zero gravadas COM descarte por pai ausente); arquivo vazio nao tem."""
    vazio = _csv("camara_autores_amostra.csv").head(0)
    assert load.carregar_autores(banco, _gravar(banco, camara.recurso_autores(2025), vazio)) == 0


def test_ano_zero_da_fonte_vira_nulo(banco, base_proposicoes):
    zeros = _csv("camara_proposicoes_amostra.csv").filter(pl.col("ano") == "0").height
    assert zeros == 13
    assert banco.execute("select count(*) from proposicao where ano is null").fetchone()[0] == zeros
    assert banco.execute("select count(*) from proposicao where ano = 0").fetchone()[0] == 0


def test_carregar_e_idempotente(banco, base_proposicoes):
    antes = [banco.execute(f"select count(*) from {t}").fetchone()[0] for t in ("proposicao", "proposicao_autoria", "proposicao_tema")]
    load.carregar_proposicoes(banco, base_proposicoes.proposicoes)
    load.carregar_autores(banco, base_proposicoes.autores)
    load.carregar_temas(banco, base_proposicoes.temas)
    assert [banco.execute(f"select count(*) from {t}").fetchone()[0] for t in ("proposicao", "proposicao_autoria", "proposicao_tema")] == antes


# ------------------------------------------------------------------ o gravado e o da fonte

def test_proposicao_gravada_e_igual_a_da_fonte_campo_a_campo(banco, base_proposicoes):
    gravado = {r[0]: r[1:] for r in banco.execute(
        "select id_externo, sigla_tipo, numero, ano, ementa, data_apresentacao::text from proposicao")}
    fonte = {r["id"]: (r["siglaTipo"], int(r["numero"]), (int(r["ano"]) or None), r["ementa"] or None, r["dataApresentacao"][:10])
             for r in _csv("camara_proposicoes_amostra.csv").iter_rows(named=True)}
    assert gravado == fonte and len(gravado) == PROPOSICOES_NA_FIXTURE


def test_autoria_gravada_e_igual_a_da_fonte_campo_a_campo(banco, base_proposicoes):
    """Linha a linha pela chave (proposicao, ordem), nas linhas que a carga nao consolida."""
    gravado = {(r[0], r[1]): r[2:] for r in banco.execute(
        "select p.id_externo, a.ordem, a.codigo_tipo_autor, a.tipo_autor, a.nome_autor, a.partido, a.uf, a.proponente, "
        "(select i.id_externo from pessoa_identificador i where i.pessoa_id = a.pessoa_id and i.sistema = 'camara') "
        "from proposicao_autoria a join proposicao p on p.id = a.proposicao_id")}
    fonte = {(r["idProposicao"], int(r["ordemAssinatura"])): (
        r["codTipoAutor"], r["tipoAutor"], r["nomeAutor"], r["siglaPartidoAutor"] or None, r["siglaUFAutor"] or None,
        r["proponente"] == "1", r["idDeputadoAutor"] or None) for r in _csv("camara_autores_amostra.csv").iter_rows(named=True)}
    assert gravado and all(fonte[k] == v for k, v in gravado.items())
    assert any(v[3] and v[4] for v in gravado.values())      # tem partido e UF de verdade para conferir
    assert any(v[5] for v in gravado.values()) and not all(v[5] for v in gravado.values())     # proponente 0 e 1


def test_tema_gravado_e_igual_ao_da_fonte(banco, base_proposicoes):
    gravado = sorted(banco.execute(
        "select p.id_externo, t.codigo_tema, t.tema, t.relevancia from proposicao_tema t join proposicao p on p.id = t.proposicao_id"))
    fonte = sorted((r["uriProposicao"].rsplit("/", 1)[1], int(r["codTema"]), r["tema"], int(r["relevancia"]))
                   for r in _csv("camara_temas_amostra.csv").iter_rows(named=True))
    assert gravado == fonte and len(gravado) == TEMAS_NA_FIXTURE


# ------------------------------------------------------------------ o que o banco garante

def test_o_banco_recusa_deputado_sem_pessoa(banco, base_proposicoes):
    prop = banco.execute("select id from proposicao limit 1").fetchone()[0]
    with pytest.raises(psycopg.errors.CheckViolation), banco.transaction():
        banco.execute(
            "insert into proposicao_autoria (proposicao_id, ordem, codigo_tipo_autor, tipo_autor, nome_autor, proponente, coleta_id) "
            "values (%s, 9999, '10000', 'Deputado(a)', 'X', true, %s)", (prop, base_proposicoes.autores))


def test_o_banco_recusa_a_mesma_pessoa_duas_vezes_na_mesma_proposicao(banco, base_proposicoes):
    prop, pessoa = banco.execute("select proposicao_id, pessoa_id from proposicao_autoria where pessoa_id is not null limit 1").fetchone()
    with pytest.raises(psycopg.errors.UniqueViolation), banco.transaction():
        banco.execute(
            "insert into proposicao_autoria (proposicao_id, ordem, pessoa_id, codigo_tipo_autor, tipo_autor, nome_autor, proponente, coleta_id) "
            "values (%s, 9999, %s, '10000', 'Deputado(a)', 'X', true, %s)", (prop, pessoa, base_proposicoes.autores))


def test_o_banco_aceita_dois_autores_sem_pessoa_na_mesma_proposicao(banco, base_proposicoes):
    """O indice unico por pessoa e parcial: autor institucional nao colide com outro institucional."""
    prop = banco.execute("select id from proposicao limit 1").fetchone()[0]
    for ordem in (9998, 9999):
        banco.execute(
            "insert into proposicao_autoria (proposicao_id, ordem, codigo_tipo_autor, tipo_autor, nome_autor, proponente, coleta_id) "
            "values (%s, %s, '30000', 'Órgão do Poder Executivo', 'Poder Executivo', false, %s)", (prop, ordem, base_proposicoes.autores))


# ------------------------------------------------------------------ falhas altas

def test_deputado_autor_sem_pessoa_carregada_falha_alto(banco, base_deputados):
    load.carregar_proposicoes(banco, _gravar(banco, camara.recurso_proposicoes(2025), _csv("camara_proposicoes_amostra.csv")))
    df = _csv("camara_autores_amostra.csv")
    um = df.filter(pl.col("idDeputadoAutor") != "").head(1).with_columns(idDeputadoAutor=pl.lit("999999999"))
    cid = _gravar(banco, camara.recurso_autores(2025), um)
    with pytest.raises(ValueError, match=r"autoria de deputado sem pessoa carregada \(camara: 999999999"):
        load.carregar_autores(banco, cid)


def test_deputado_sem_idDeputadoAutor_falha_alto(banco, base_deputados):
    load.carregar_proposicoes(banco, _gravar(banco, camara.recurso_proposicoes(2025), _csv("camara_proposicoes_amostra.csv")))
    df = _csv("camara_autores_amostra.csv").filter(pl.col("codTipoAutor") == "10000").head(1).with_columns(idDeputadoAutor=pl.lit(""))
    cid = _gravar(banco, camara.recurso_autores(2025), df)
    with pytest.raises(ValueError, match="Deputado.a. sem idDeputadoAutor"):
        load.carregar_autores(banco, cid)
    assert banco.execute("select count(*) from proposicao_autoria").fetchone()[0] == 0


def test_proponente_fora_do_vocabulario_falha_alto(banco, base_deputados):
    load.carregar_proposicoes(banco, _gravar(banco, camara.recurso_proposicoes(2025), _csv("camara_proposicoes_amostra.csv")))
    df = _csv("camara_autores_amostra.csv").head(2).with_columns(proponente=pl.lit("talvez"))
    with pytest.raises(ValueError, match="proponente fora do vocabulario"):
        load.carregar_autores(banco, _gravar(banco, camara.recurso_autores(2025), df))


def test_data_de_apresentacao_em_formato_novo_falha_alto(banco, base_deputados):
    df = _csv("camara_proposicoes_amostra.csv").with_columns(dataApresentacao=pl.lit("05/03/2025"))
    with pytest.raises(Exception, match="(?i)conversion|strptime|date|time"):
        load.carregar_proposicoes(banco, _gravar(banco, camara.recurso_proposicoes(2025), df))
    assert banco.execute("select count(*) from proposicao").fetchone()[0] == 0


def test_tema_de_proposicao_ausente_e_descartado_e_contado(banco, base_proposicoes):
    df = _csv("camara_temas_amostra.csv")
    fantasma = df.head(1).with_columns(uriProposicao=pl.lit("https://dadosabertos.camara.leg.br/api/v2/proposicoes/1"))
    cid = _gravar(banco, camara.recurso_temas(2025), pl.concat([df, fantasma]))
    assert load.carregar_temas(banco, cid) == TEMAS_NA_FIXTURE
    assert _descartados(banco, cid) == 1


def test_mesmo_tema_com_duas_relevancias_ficam_as_duas(banco, base_proposicoes):
    """Medido em 2006 (proposicao 312721): a fonte lista o mesmo tema com relevancia 0 e 2. Escolher e julgamento."""
    df = _csv("camara_temas_amostra.csv")
    outra = df.head(1).with_columns(relevancia=pl.lit("2"))
    assert df["relevancia"][0] != "2"
    cid = _gravar(banco, camara.recurso_temas(2025), pl.concat([df, outra]))
    camara.validar_temas(pl.concat([df, outra]), minimo_linhas=1)       # a coleta de 2006 nao pode ser recusada
    assert load.carregar_temas(banco, cid) == TEMAS_NA_FIXTURE + 1


def test_a_carga_nao_faz_chamada_de_rede(banco, base_deputados, bloquear_rede):
    import socket
    with pytest.raises(RuntimeError, match="rede bloqueada"):
        socket.socket()
    cid = _gravar(banco, camara.recurso_proposicoes(2025), _csv("camara_proposicoes_amostra.csv"))
    assert load.carregar_proposicoes(banco, cid) == PROPOSICOES_NA_FIXTURE


@pytest.mark.parametrize("carga", [load.carregar_proposicoes, load.carregar_autores, load.carregar_temas])
def test_carga_recusa_coleta_de_outro_recurso(banco, base_deputados, carga):
    cid = _gravar(banco, camara.recurso_votos(2025), _csv("camara_votos_amostra.csv"))
    with pytest.raises(LookupError):
        carga(banco, cid)


# ------------------------------------------------------------------ coleta e validacao

@pytest.mark.parametrize("coletar,url,nome,recurso", [
    (camara.coletar_proposicoes, "URL_PROPOSICOES", "camara_proposicoes_amostra.csv", camara.recurso_proposicoes),
    (camara.coletar_autores, "URL_AUTORES", "camara_autores_amostra.csv", camara.recurso_autores),
    (camara.coletar_temas, "URL_TEMAS", "camara_temas_amostra.csv", camara.recurso_temas),
])
def test_coletar_grava_o_bruto_e_a_coleta(banco, tmp_raw, servidor_falso, monkeypatch, coletar, url, nome, recurso):
    servidor_falso.responder("/x-2025.csv", tipo=camara.TIPO_CSV, corpo=_ler(nome))
    monkeypatch.setattr(camara, url, servidor_falso.url("/x-{ano}.csv"))
    with Cliente("camara_arquivos") as cliente:
        cid = coletar(banco, cliente, 2025, minimo_linhas=10)
    assert banco.execute("select recurso, status from coleta where id = %s", (cid,)).fetchone() == (recurso(2025), "ok")


def test_validar_autores_recusa_ordem_repetida_na_mesma_proposicao():
    df = _csv("camara_autores_amostra.csv")
    with pytest.raises(ValueError, match="repetido"):
        camara.validar_autores(pl.concat([df, df.head(1)]), minimo_linhas=10)
    with pytest.raises(ValueError, match="faltam colunas"):
        camara.validar_autores(df.drop("nomeAutor"), minimo_linhas=10)


def test_validar_autores_aceita_o_mesmo_deputado_com_ordens_diferentes():
    """A fonte repete a pessoa (54 grupos em 2025): a validacao nao pode recusar o arquivo real."""
    df = _csv("camara_autores_amostra.csv")
    camara.validar_autores(df, minimo_linhas=10)


def test_validar_proposicoes_e_temas_recusam_corpo_errado():
    with pytest.raises(ValueError, match="faltam colunas"):
        camara.validar_proposicoes(_csv("camara_temas_amostra.csv"), minimo_linhas=1)
    with pytest.raises(ValueError, match="faltam colunas"):
        camara.validar_temas(_csv("camara_proposicoes_amostra.csv"), minimo_linhas=1)
    with pytest.raises(ValueError, match="implausivel"):
        camara.validar_autores(_csv("camara_autores_amostra.csv"))
