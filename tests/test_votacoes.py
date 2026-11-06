"""Tarefa 9: votacoes, votos nominais, orientacao de bancada e o mandato dos deputados.

As fixtures sao fatias de dados REAIS medidos em 2026-11-05 (ver tests/fixtures): votos, votacoes e
orientacoes da Camara de 2025, o cadastro dos 120 deputados que votam nelas, a listagem da API por
legislatura e tres votacoes nominais mais uma secreta do Senado.
"""
import json
import socket
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import psycopg
import pytest
from psycopg.rows import dict_row

from portal import db, raw
from portal.http import Cliente, FonteIndisponivel
from portal.pipeline import load
from portal.sources import camara, senado

FIXTURES = Path(__file__).resolve().parent / "fixtures"

# Votos medidos nas fixtures (CSV de 130 linhas): 5 tem `voto` vazio (todos da votacao 2576389-4,
# cujo arquivo inteiro, 421 linhas, vem sem o campo), e 125 sao votos.
VOTOS_NA_FIXTURE = 125
VOTOS_VAZIOS_NA_FIXTURE = 5
VOTACOES_CAMARA_NA_FIXTURE = 11
NOMINAIS_CAMARA_NA_FIXTURE = 2
# Orientacoes: 26 linhas, 4 com orientacao vazia (a bancada nao orientou, e nao e uma orientacao).
ORIENTACOES_NA_FIXTURE = 22

DEPUTADO_PL_CONTRA = 133810      # Marcelo Moraes (PL): votou Nao contra o Sim do PL em 2524984-33
DEPUTADO_PT_FEDERACAO = 141470   # Jose Guimaraes (PT): orientado pela federacao "Fdr PT-PCdoB-PV"
DEPUTADO_PRESIDINDO = 204426     # Carlos Veras (PT): "Artigo 17" em 2524984-33, nao e voto


@pytest.fixture
def banco(conn, sql_dir):
    db.migrate(conn, sql_dir)
    return conn


def _ler(nome: str) -> bytes:
    return (FIXTURES / nome).read_bytes()


def _gravar(conn, fonte, recurso, df, url="http://fixture"):
    return raw.gravar(conn, fonte, recurso, url, df)


@pytest.fixture
def base_votos(banco, tmp_raw):
    """Camara e Senado carregados de ponta a ponta com as fixtures reais.

    Ordem de dependencia: pessoa antes de mandato, mandato antes de exercicio, votacao antes de voto.
    """
    c = banco
    ids = SimpleNamespace()
    # ---- Camara
    ids.deputados = _gravar(c, camara.FONTE, camara.RECURSO, camara.parse_deputados(_ler("camara_deputados_votantes.csv")))
    load.carregar_camara_deputados(c, ids.deputados)
    ids.legislaturas = _gravar(c, camara.FONTE, camara.RECURSO_LEGISLATURAS,
                               camara.parse_csv(_ler("camara_legislaturas.csv")))
    ids.lista_leg57 = _gravar(c, camara.FONTE_API, camara.recurso_deputados_legislatura(57),
                              camara.parse_deputados_legislatura(_ler("camara_deputados_leg57.json")))
    load.carregar_camara_mandatos(c, ids.lista_leg57, ids.legislaturas)
    ids.votacoes = _gravar(c, camara.FONTE, camara.recurso_votacoes(2025), camara.parse_csv(_ler("camara_votacoes_amostra.csv")))
    load.carregar_camara_votacoes(c, ids.votacoes)
    ids.votos = _gravar(c, camara.FONTE, camara.recurso_votos(2025), camara.parse_csv(_ler("camara_votos_amostra.csv")))
    load.carregar_votos(c, ids.votos)
    ids.blocos = []
    for bloco in (589, 590):
        cid = _gravar(c, camara.FONTE_API, camara.recurso_bloco(bloco), camara.parse_bloco(
            _ler(f"camara_bloco_{bloco}.json"), _ler(f"camara_bloco_{bloco}_partidos.json")))
        load.carregar_bloco(c, cid)
        ids.blocos.append(cid)
    ids.orientacoes = _gravar(c, camara.FONTE, camara.recurso_orientacoes(2025),
                              camara.parse_csv(_ler("camara_orientacoes_amostra.csv")))
    load.carregar_orientacoes(c, ids.orientacoes)
    # ---- Senado
    ids.senadores = _gravar(c, senado.FONTE, senado.RECURSO_SENADORES, senado.parse_lista_atual(_ler("senado_lista_atual.json")))
    load.carregar_senado_senadores(c, ids.senadores)
    ids.mandatos_senado = []
    for codigo in ("5672", "6358"):
        cid = _gravar(c, senado.FONTE, f"mandatos_{codigo}", senado.parse_mandatos(_ler(f"senado_mandatos_{codigo}.json")))
        load.carregar_senado_mandatos(c, cid)
        load.carregar_senado_exercicios(c, cid)
        ids.mandatos_senado.append(cid)
    ids.votacoes_senado = _gravar(c, senado.FONTE, "votacoes_20250401_20251231",
                                  senado.parse_votacoes(_ler("senado_votacao_amostra.json")))
    load.carregar_senado_votos(c, ids.votacoes_senado)
    return ids


def _pessoa_camara(conn, id_externo) -> int:
    return conn.execute("select pessoa_id from pessoa_identificador where sistema = 'camara' and id_externo = %s",
                        (str(id_externo),)).fetchone()[0]


def _infidelidade(conn, id_camara):
    pid = _pessoa_camara(conn, id_camara)
    with conn.cursor(row_factory=dict_row) as c:
        c.execute("select * from vw_infidelidade where pessoa_id = %s", (pid,))
        return c.fetchone()


# Mesma pergunta do plano, com tres acrescimos: o voto tem de casar com mandato do CARGO da casa em que
# votou; o senador tem de estar em EXERCICIO (nao so no termo de 8 anos) na data; e o teste que usa esta
# consulta confere antes que existam votos, senao "zero orfaos" seria verdade vazia.
VOTOS_SEM_MANDATO_ATIVO = """
select v.id from voto v join votacao vo on vo.id = v.votacao_id
where not exists (
    select 1 from mandato m
    where m.pessoa_id = v.pessoa_id
      and m.cargo = case vo.casa when 'camara' then 'deputado_federal' else 'senador' end
      and vo.data between m.inicio and coalesce(m.fim, '9999-12-31')
      and (vo.casa = 'camara' or exists (
            select 1 from mandato_exercicio e where e.mandato_id = m.id
              and vo.data between e.inicio and coalesce(e.fim, '9999-12-31'))))
"""


# ------------------------------------------------------------------ os tres testes do plano

def test_voto_exige_mandato_ativo_na_data(banco, base_votos):
    por_casa = dict(banco.execute(
        "select vo.casa, count(*) from voto v join votacao vo on vo.id = v.votacao_id group by 1").fetchall())
    # sem isto a asserção abaixo seria verdade vazia: precisa haver voto das DUAS casas
    assert por_casa["camara"] == VOTOS_NA_FIXTURE and por_casa["senado"] >= 5
    assert banco.execute(VOTOS_SEM_MANDATO_ATIVO).fetchall() == []


def test_voto_atribuido_a_pessoa_sem_mandato_na_data_e_detectado(banco, base_votos):
    """O teste acima so vale se a consulta consegue ENCONTRAR um voto grudado na pessoa errada."""
    # deputada de outra legislatura (sem mandato em 2025) recebe um voto de 2025: o erro de identidade tipico
    velha = banco.execute(
        "insert into pessoa (nome_civil, coleta_id) values ('HOMONIMO DE OUTRA LEGISLATURA', %s) returning id",
        (base_votos.deputados,)).fetchone()[0]
    banco.execute(
        "insert into mandato (pessoa_id, cargo, uf, inicio, fim, coleta_id) values "
        "(%s, 'deputado_federal', 'SP', '2003-02-01', '2007-01-31', %s)", (velha, base_votos.deputados))
    votacao = banco.execute("select id from votacao where casa = 'camara' and nominal limit 1").fetchone()[0]
    banco.execute("insert into voto (votacao_id, pessoa_id, voto, coleta_id) values (%s, %s, 'Sim', %s)",
                  (votacao, velha, base_votos.votos))
    assert len(banco.execute(VOTOS_SEM_MANDATO_ATIVO).fetchall()) == 1


def test_mandato_de_outro_cargo_nao_vale_para_o_voto_da_camara(banco, base_votos):
    """Ex-deputada que hoje e senadora: o voto da Camara dela precisa de mandato de DEPUTADO, nao de qualquer um."""
    pid = _pessoa_camara(banco, DEPUTADO_PL_CONTRA)
    banco.execute("delete from mandato where pessoa_id = %s", (pid,))
    banco.execute("insert into mandato (pessoa_id, cargo, uf, inicio, fim, coleta_id) values "
                  "(%s, 'senador', 'RS', '2019-02-01', '2027-01-31', %s)", (pid, base_votos.deputados))
    assert len(banco.execute(VOTOS_SEM_MANDATO_ATIVO).fetchall()) == 1


def test_senador_fora_do_exercicio_e_detectado_mesmo_dentro_do_termo(banco, base_votos):
    """Este e o custo do termo: o suplente 6358 tem mandato de 2023 a 2031 mas exercicio so em janelas.

    Medido na fixture: 2025-05-21 esta dentro das duas janelas dela; o voto aqui e datado de
    2026-08-15, que esta dentro do TERMO (ate 2031) e FORA do exercicio (a janela de 2024-02-21 a
    2026-07-30 ja fechou e a seguinte so abre em 2026-10-06).
    """
    pid = banco.execute("select pessoa_id from pessoa_identificador where sistema = 'senado' and id_externo = '6358'"
                        ).fetchone()[0]
    votacao = banco.execute(
        "insert into votacao (casa, id_externo, data, nominal, coleta_id) values ('senado', 'sintetica', "
        "'2026-08-15', true, %s) returning id", (base_votos.votacoes_senado,)).fetchone()[0]
    banco.execute("insert into voto (votacao_id, pessoa_id, voto, coleta_id) values (%s, %s, 'Sim', %s)",
                  (votacao, pid, base_votos.votacoes_senado))
    achados = banco.execute(VOTOS_SEM_MANDATO_ATIVO).fetchall()
    assert len(achados) == 1
    # e a janela do TERMO, sozinha, nao pegaria: e o que o plano original escrevia
    so_termo = banco.execute(
        "select count(*) from voto v join votacao vo on vo.id = v.votacao_id join mandato m on m.pessoa_id = v.pessoa_id "
        "where vo.id = %s and vo.data between m.inicio and coalesce(m.fim, '9999-12-31')", (votacao,)).fetchone()[0]
    assert so_termo >= 1


def test_infidelidade_cruza_voto_com_orientacao(banco, base_votos):
    linha = _infidelidade(banco, DEPUTADO_PL_CONTRA)
    assert linha["votos_contra_orientacao"] <= linha["votos_com_orientacao_definida"]
    # exato, nao so a desigualdade do plano (que 0 <= 0 e 5 <= 5 satisfazem): um voto, contra o PL
    assert (linha["votos_com_orientacao_definida"], linha["votos_contra_orientacao"]) == (1, 1)


def test_infidelidade_segue_a_orientacao_da_federacao_do_partido(banco, base_votos):
    """PT nunca orienta sozinho: a orientacao vem de "Fdr PT-PCdoB-PV". Sem isto 90% dos votos ficam sem par."""
    linha = _infidelidade(banco, DEPUTADO_PT_FEDERACAO)
    assert (linha["votos_com_orientacao_definida"], linha["votos_contra_orientacao"]) == (2, 0)


def test_infidelidade_casa_partido_e_bancada_sem_distinguir_caixa(banco, base_votos):
    """A fonte escreve "NOVO" no partido do deputado e "Novo" na bancada (medido: Novo/NOVO, UNIÃO/União, Podemos/PODE)."""
    linha = _infidelidade(banco, 156190)   # Marcel van Hattem (NOVO): votou Não, o Novo orientou Não
    assert (linha["votos_com_orientacao_definida"], linha["votos_contra_orientacao"]) == (1, 0)


def test_infidelidade_ignora_artigo_17_e_orientacao_liberado(banco, base_votos):
    # presidindo a sessao ("Artigo 17") nao e votar: nem conta como voto com orientacao, nem como contra
    assert _infidelidade(banco, DEPUTADO_PRESIDINDO) is None
    # Liberado: o partido nao orientou, entao o voto sai da base. Muda a orientacao do PL para Liberado
    banco.execute("update orientacao set orientacao = 'Liberado' where bancada = 'PL'")
    assert _infidelidade(banco, DEPUTADO_PL_CONTRA) is None


def test_votacao_nao_nominal_nao_gera_voto(banco, base_votos):
    nao_nominais = banco.execute("select count(*) from votacao where not nominal").fetchone()[0]
    # a fixture tem de ter votacao nao nominal, ou o teste nao prova nada
    assert nao_nominais >= 9
    assert banco.execute(
        "select count(*) from voto v join votacao vo on vo.id = v.votacao_id where not vo.nominal").fetchone()[0] == 0


def test_o_banco_recusa_voto_em_votacao_nao_nominal(banco, base_votos):
    nao_nominal = banco.execute("select id from votacao where not nominal limit 1").fetchone()[0]
    pid = _pessoa_camara(banco, DEPUTADO_PL_CONTRA)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        with banco.transaction():
            banco.execute("insert into voto (votacao_id, pessoa_id, voto, coleta_id) values (%s, %s, 'Sim', %s)",
                          (nao_nominal, pid, base_votos.votos))


def test_votacao_so_vira_nominal_quando_tem_voto_e_o_banco_impede_desfazer(banco, base_votos):
    assert banco.execute("select count(*) from votacao where casa = 'camara' and nominal").fetchone()[0] == NOMINAIS_CAMARA_NA_FIXTURE
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        with banco.transaction():
            banco.execute("update votacao set nominal = false where casa = 'camara' and nominal")


# ------------------------------------------------------------------ carga da Camara

def test_votacao_sem_voto_publicado_fica_nao_nominal(banco, base_votos):
    """2576389-4 tem 421 votos individuais no arquivo, todos com `voto` vazio: nao ha voto a publicar."""
    linha = banco.execute("select nominal from votacao where casa = 'camara' and id_externo = '2576389-4'").fetchone()
    assert linha == (False,)


def test_votos_vazios_sao_contados_e_nao_viram_voto(banco, tmp_raw, base_votos, caplog):
    df = camara.parse_csv(_ler("camara_votos_amostra.csv"))
    cid = _gravar(banco, camara.FONTE, camara.recurso_votos(2031), df)
    with caplog.at_level("WARNING"):
        load.carregar_votos(banco, cid)
    assert f"{VOTOS_VAZIOS_NA_FIXTURE} voto(s) com campo vazio" in caplog.text
    assert banco.execute("select count(*) from voto v join votacao vo on vo.id = v.votacao_id "
                         "where vo.id_externo = '2576389-4'").fetchone()[0] == 0


def test_voto_guarda_partido_e_uf_do_momento_e_a_hora(banco, base_votos):
    linha = banco.execute(
        "select v.voto, v.partido, v.uf, v.data_hora from voto v join votacao vo on vo.id = v.votacao_id "
        "where vo.id_externo = '2524984-33' and v.pessoa_id = %s", (_pessoa_camara(banco, DEPUTADO_PL_CONTRA),)).fetchone()
    assert linha[:3] == ("Não", "PL", "RS")
    assert linha[3].date() == date(2025, 11, 26)


def test_artigo_17_fica_como_voto_da_fonte(banco, base_votos):
    n = banco.execute("select count(*) from voto where voto = 'Artigo 17'").fetchone()[0]
    assert n == 1


def test_carregar_votos_e_idempotente(banco, base_votos):
    antes = banco.execute("select count(*), count(distinct (votacao_id, pessoa_id)) from voto").fetchone()
    assert load.carregar_votos(banco, base_votos.votos) == VOTOS_NA_FIXTURE
    assert banco.execute("select count(*), count(distinct (votacao_id, pessoa_id)) from voto").fetchone() == antes


def test_recarga_com_voto_corrigido_atualiza_o_voto_e_o_partido(banco, tmp_raw, base_votos, congelar_data):
    congelar_data(date(2030, 1, 1))   # outro dia de particao: o recurso e um so por dia
    df = camara.parse_csv(_ler("camara_votos_amostra.csv")).with_columns(
        voto=pl.when(pl.col("deputado_id") == str(DEPUTADO_PL_CONTRA)).then(pl.lit("Sim")).otherwise(pl.col("voto")),
        deputado_siglaPartido=pl.when(pl.col("deputado_id") == str(DEPUTADO_PL_CONTRA)).then(pl.lit("NOVO")).otherwise(
            pl.col("deputado_siglaPartido")))
    cid = _gravar(banco, camara.FONTE, camara.recurso_votos(2025), df)
    assert load.carregar_votos(banco, cid) == VOTOS_NA_FIXTURE
    linha = banco.execute(
        "select v.voto, v.partido, v.coleta_id from voto v join votacao vo on vo.id = v.votacao_id "
        "where vo.id_externo = '2524984-33' and v.pessoa_id = %s", (_pessoa_camara(banco, DEPUTADO_PL_CONTRA),)).fetchone()
    assert linha == ("Sim", "NOVO", cid)
    assert banco.execute("select count(*) from voto").fetchone()[0] == VOTOS_NA_FIXTURE + 5   # 5 do Senado


def test_carregar_votacoes_e_orientacoes_sao_idempotentes(banco, base_votos):
    nv = banco.execute("select count(*) from votacao").fetchone()[0]
    no = banco.execute("select count(*) from orientacao").fetchone()[0]
    assert nv == VOTACOES_CAMARA_NA_FIXTURE + 4 and no == ORIENTACOES_NA_FIXTURE
    load.carregar_camara_votacoes(banco, base_votos.votacoes)
    load.carregar_orientacoes(banco, base_votos.orientacoes)
    assert banco.execute("select count(*) from votacao").fetchone()[0] == nv
    assert banco.execute("select count(*) from orientacao").fetchone()[0] == no
    # recarregar a lista de votacoes NAO rebaixa `nominal` (o banco recusaria: ha voto apontando para ela)
    assert banco.execute("select count(*) from votacao where casa = 'camara' and nominal").fetchone()[0] == NOMINAIS_CAMARA_NA_FIXTURE


def test_votacao_guarda_data_e_hora_de_registro_quando_a_fonte_traz(banco, base_votos):
    nominal = banco.execute("select data, data_hora from votacao where id_externo = '2524984-33'").fetchone()
    assert nominal[0] == date(2025, 11, 26) and nominal[1] is not None
    sem_hora = banco.execute("select count(*) from votacao where casa = 'camara' and data_hora is null").fetchone()[0]
    assert sem_hora == 8   # as 8 votacoes nao nominais da fixture vem sem dataHoraRegistro (medido: 67 em 2025)


def test_orientacao_vazia_nao_e_gravada_e_liberado_e(banco, base_votos):
    assert banco.execute("select count(*) from orientacao where orientacao = ''").fetchone()[0] == 0
    assert banco.execute("select count(*) from orientacao where orientacao = 'Liberado'").fetchone()[0] == 3


def test_carregar_votos_com_deputado_desconhecido_falha_e_nao_grava(banco, tmp_raw, base_votos):
    df = camara.parse_csv(_ler("camara_votos_amostra.csv")).with_columns(
        deputado_id=pl.when(pl.col("deputado_id") == str(DEPUTADO_PL_CONTRA)).then(pl.lit("999999")).otherwise(pl.col("deputado_id")))
    cid = _gravar(banco, camara.FONTE, camara.recurso_votos(2032), df)
    banco.execute("delete from voto")
    with pytest.raises(ValueError, match="999999"):
        load.carregar_votos(banco, cid)
    assert banco.execute("select count(*) from voto").fetchone()[0] == 0


def test_carregar_votos_com_votacao_desconhecida_falha(banco, tmp_raw, base_votos):
    df = camara.parse_csv(_ler("camara_votos_amostra.csv")).with_columns(idVotacao=pl.lit("0-0"))
    cid = _gravar(banco, camara.FONTE, camara.recurso_votos(2033), df)
    with pytest.raises(ValueError, match="0-0"):
        load.carregar_votos(banco, cid)


def test_carregar_votos_com_voto_fora_do_vocabulario_falha(banco, tmp_raw, base_votos):
    df = camara.parse_csv(_ler("camara_votos_amostra.csv")).with_columns(
        voto=pl.when(pl.col("voto") == "Sim").then(pl.lit("Talvez")).otherwise(pl.col("voto")))
    cid = _gravar(banco, camara.FONTE, camara.recurso_votos(2034), df)
    with pytest.raises(ValueError, match="Talvez"):
        load.carregar_votos(banco, cid)


def test_carregar_orientacoes_com_valor_fora_do_vocabulario_falha(banco, tmp_raw, base_votos):
    df = camara.parse_csv(_ler("camara_orientacoes_amostra.csv")).with_columns(
        orientacao=pl.when(pl.col("orientacao") == "Sim").then(pl.lit("Quem sabe")).otherwise(pl.col("orientacao")))
    cid = _gravar(banco, camara.FONTE, camara.recurso_orientacoes(2034), df)
    with pytest.raises(ValueError, match="Quem sabe"):
        load.carregar_orientacoes(banco, cid)


def test_carregar_orientacoes_de_votacao_desconhecida_falha(banco, tmp_raw, base_votos):
    df = camara.parse_csv(_ler("camara_orientacoes_amostra.csv")).with_columns(idVotacao=pl.lit("0-0"))
    cid = _gravar(banco, camara.FONTE, camara.recurso_orientacoes(2035), df)
    with pytest.raises(ValueError, match="0-0"):
        load.carregar_orientacoes(banco, cid)


def test_cargas_recusam_coleta_de_outro_recurso(banco, base_votos):
    with pytest.raises(LookupError):
        load.carregar_votos(banco, base_votos.votacoes)
    with pytest.raises(LookupError):
        load.carregar_camara_votacoes(banco, base_votos.votos)
    with pytest.raises(LookupError):
        load.carregar_orientacoes(banco, base_votos.votos)
    with pytest.raises(LookupError):
        load.carregar_senado_votos(banco, base_votos.votos)
    with pytest.raises(LookupError):
        load.carregar_senado_exercicios(banco, base_votos.votos)


def test_carga_nao_faz_chamada_de_rede(banco, base_votos, bloquear_rede):
    # o teste so prova algo se a rede de fato esta bloqueada
    with pytest.raises(RuntimeError, match="rede bloqueada"):
        socket.socket()
    assert load.carregar_votos(banco, base_votos.votos) == VOTOS_NA_FIXTURE
    load.carregar_camara_votacoes(banco, base_votos.votacoes)
    load.carregar_orientacoes(banco, base_votos.orientacoes)
    load.carregar_camara_mandatos(banco, base_votos.lista_leg57, base_votos.legislaturas)
    load.carregar_senado_votos(banco, base_votos.votacoes_senado)


# ------------------------------------------------------------------ mandato de deputado

def test_mandato_do_deputado_tem_o_termo_da_legislatura(banco, base_votos):
    with banco.cursor(row_factory=dict_row) as c:
        c.execute("select * from mandato where cargo = 'deputado_federal' and pessoa_id = %s",
                  (_pessoa_camara(banco, DEPUTADO_PL_CONTRA),))
        m = c.fetchall()
    assert len(m) == 1
    assert (m[0]["inicio"], m[0]["fim"], m[0]["legislatura"], m[0]["uf"]) == (date(2023, 2, 1), date(2027, 1, 31), 57, "RS")
    assert m[0]["condicao"] is None   # so `/deputados/{id}/historico` traz titular ou suplente (Tarefa 13)
    assert m[0]["partido"] == "PL"
    assert m[0]["coleta_id"] == base_votos.lista_leg57


def test_mandato_do_deputado_uma_linha_por_deputado_apesar_da_listagem_repetir(banco, base_votos):
    """A API lista o deputado uma vez por partido (medido: 882 itens, 648 ids distintos em 2026-11-05)."""
    n = banco.execute("select count(*) from mandato where cargo = 'deputado_federal'").fetchone()[0]
    assert n == 120
    assert raw.ler(camara.FONTE_API, camara.recurso_deputados_legislatura(57)).height == 163


def test_mandato_do_deputado_e_idempotente(banco, base_votos):
    antes = banco.execute("select count(*) from mandato").fetchone()[0]
    load.carregar_camara_mandatos(banco, base_votos.lista_leg57, base_votos.legislaturas)
    assert banco.execute("select count(*) from mandato").fetchone()[0] == antes


def test_mandato_do_deputado_sem_pessoa_carregada_falha_e_nao_grava(banco, tmp_raw, base_votos):
    df = camara.parse_deputados_legislatura(_ler("camara_deputados_leg57.json")).with_columns(
        id=pl.when(pl.col("id") == str(DEPUTADO_PL_CONTRA)).then(pl.lit("999999")).otherwise(pl.col("id")))
    cid = _gravar(banco, camara.FONTE_API, camara.recurso_deputados_legislatura(56), df)
    banco.execute("delete from mandato where cargo = 'deputado_federal'")
    with pytest.raises(ValueError, match="999999"):
        load.carregar_camara_mandatos(banco, cid, base_votos.legislaturas)
    assert banco.execute("select count(*) from mandato where cargo = 'deputado_federal'").fetchone()[0] == 0


def test_mandato_do_deputado_em_legislatura_sem_datas_falha(banco, tmp_raw, base_votos):
    df = camara.parse_deputados_legislatura(_ler("camara_deputados_leg57.json")).with_columns(idLegislatura=pl.lit("9999"))
    cid = _gravar(banco, camara.FONTE_API, camara.recurso_deputados_legislatura(9999), df)
    with pytest.raises(ValueError, match="9999"):
        load.carregar_camara_mandatos(banco, cid, base_votos.legislaturas)


def test_mandato_do_deputado_sem_data_de_inicio_falha_alto(banco, tmp_raw, base_votos, congelar_data):
    congelar_data(date(2030, 1, 1))   # outro dia de particao: o recurso de legislaturas e um so por dia
    legs = camara.parse_csv(_ler("camara_legislaturas.csv")).with_columns(
        dataInicio=pl.when(pl.col("idLegislatura") == "57").then(pl.lit("")).otherwise(pl.col("dataInicio")))
    cid = _gravar(banco, camara.FONTE, camara.RECURSO_LEGISLATURAS, legs)
    with pytest.raises(ValueError, match="57"):
        load.carregar_camara_mandatos(banco, base_votos.lista_leg57, cid)


def test_deputado_com_duas_siglas_de_uf_na_listagem_falha(banco, tmp_raw, base_votos):
    df = camara.parse_deputados_legislatura(_ler("camara_deputados_leg57.json"))
    df = pl.concat([df, df.head(1).with_columns(siglaUf=pl.lit("ZZ"))])
    cid = _gravar(banco, camara.FONTE_API, camara.recurso_deputados_legislatura(55), df)
    with pytest.raises(ValueError, match="UF"):
        load.carregar_camara_mandatos(banco, cid, base_votos.legislaturas)


# ------------------------------------------------------------------ Senado

def test_senado_votacao_secreta_nao_gera_voto_e_nao_e_nominal(banco, base_votos):
    linha = banco.execute("select nominal from votacao where casa = 'senado' and id_externo = '6930'").fetchone()
    assert linha == (False,)
    assert banco.execute(
        "select count(*) from voto v join votacao vo on vo.id = v.votacao_id where vo.id_externo = '6930'"
    ).fetchone()[0] == 0


def test_senado_so_voto_de_verdade_vira_voto(banco, base_votos):
    """Sim, Nao, Abstencao e Presidente sao voto. P-NRV, AP, MIS, LS, LP, NCom e NA sao presenca/ausencia."""
    linhas = banco.execute(
        "select vo.id_externo, v.voto from voto v join votacao vo on vo.id = v.votacao_id "
        "where vo.casa = 'senado' order by 1, 2").fetchall()
    assert linhas == [("6926", "Sim"), ("6935", "Não"), ("6935", "Sim"), ("7007", "Sim"), ("7007", "Sim")]


def test_senado_nominal_e_o_que_a_fonte_declara_e_nao_o_que_ha_de_voto(banco, tmp_raw, base_votos):
    """Para o Senado o `nominal` vem de `votacaoSecreta = 'N'`: votacao nominal em que todos faltaram segue nominal."""
    assert banco.execute("select count(*) from votacao where casa = 'senado' and nominal").fetchone()[0] == 3
    itens = json.loads(_ler("senado_votacao_amostra.json"))[:1]
    for v in itens[0]["votos"]:
        v["siglaVotoParlamentar"] = "AP"
    itens[0]["codigoSessaoVotacao"] = 8888
    cid = _gravar(banco, senado.FONTE, "votacoes_20250101_20250304", senado.parse_votacoes(json.dumps(itens).encode()))
    load.carregar_senado_votos(banco, cid)
    assert banco.execute("select nominal from votacao where casa = 'senado' and id_externo = '8888'").fetchone() == (True,)
    assert banco.execute("select count(*) from voto v join votacao vo on vo.id = v.votacao_id where vo.id_externo = '8888'"
                         ).fetchone()[0] == 0


def test_senado_voto_de_senador_sem_pessoa_falha_nomeando_o_codigo_e_o_comando(banco, tmp_raw, base_votos):
    """E a mensagem diz COMO OBTER, o que so passou a ser possivel com a porta do achado 8.

    Quem vota e nao esta na lista em exercicio e o ex-senador do Ruling 95, e ate esta rodada nao
    havia comando nenhum que o trouxesse: a mensagem nomeava o codigo e o operador ficava sem saida.
    Agora ela aponta `collect --senado-legislatura N`, que existe.
    """
    itens = json.loads(_ler("senado_votacao_amostra.json"))
    itens[0]["votos"][0]["codigoParlamentar"] = 99999
    cid = _gravar(banco, senado.FONTE, "votacoes_20250101_20250301", senado.parse_votacoes(json.dumps(itens).encode()))
    with pytest.raises(ValueError, match="99999") as erro:
        load.carregar_senado_votos(banco, cid)
    assert "collect --senado-legislatura" in str(erro.value)


def test_a_instrucao_do_voto_sem_pessoa_destrava_a_carga(banco, tmp_raw, base_votos, monkeypatch):
    """Achado 8, a prova do CAMINHO: a instrucao que a mensagem imprime tem de destravar.

    Ate esta rodada a mensagem nomeava o codigo e NAO havia comando nenhum que trouxesse o
    ex-senador do Ruling 95: `collect --senado-legislatura` nao existia. Aqui o voto e do codigo
    5732, que nao esta na lista em exercicio e esta na legislatura 57 (medido na fonte: a 57 contem
    os 10 codigos que votaram em 2025 e nao estao em exercicio), e a instrucao e rodada EXATAMENTE
    como a mensagem a imprime, pelo `cli`, com o estado antes e depois.
    """
    from portal import cli
    from portal.pipeline import backfill
    itens = json.loads(_ler("senado_votacao_amostra.json"))
    # UF do voto igual a do mandato real do 5732 (MG): a pos-condicao do voto confere a UF, e um
    # voto em UF que o mandato nao cobre e OUTRO defeito, nao o que este teste mede
    itens[0]["votos"][0] |= {"codigoParlamentar": 5732, "siglaUFParlamentar": "MG"}
    cid = _gravar(banco, senado.FONTE, "votacoes_20250401_20251231",
                  senado.parse_votacoes(json.dumps(itens).encode()))

    # ANTES: a carga para, nomeia o codigo e diz os dois comandos, na ordem
    with pytest.raises(ValueError, match="5732") as erro:
        load.carregar_senado_votos(banco, cid)
    assert "collect --senado-legislatura" in str(erro.value)
    assert "collect --dependentes" in str(erro.value)
    assert banco.execute(
        "select count(*) from pessoa_identificador where sistema = 'senado' and id_externo = '5732'"
    ).fetchone() == (0,)

    # a listagem real da legislatura 57, replicada ate passar o piso de producao de 100 linhas (o
    # piso NAO e afrouxado: a amostra tem 5 e quem coleta de verdade recebe 245)
    corpo = json.loads(_ler("senado_lista_legislatura57_amostra.json"))
    lista = corpo["ListaParlamentarLegislatura"]["Parlamentares"]["Parlamentar"]
    extras = []
    for i in range(100):
        copia = json.loads(json.dumps(lista[0]))
        copia["IdentificacaoParlamentar"]["CodigoParlamentar"] = str(90000 + i)
        extras.append(copia)
    corpo["ListaParlamentarLegislatura"]["Parlamentares"]["Parlamentar"] = lista + extras

    class ClienteDaLegislatura:
        def para(self, fonte):
            return self

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def obter(self, url, *, tipo_esperado="application/json", params=None):
            assert url.endswith("/senador/lista/legislatura/57")
            return json.dumps(corpo).encode()

    monkeypatch.setattr(backfill, "Clientes", lambda **_: ClienteDaLegislatura())
    # PRIMEIRO PASSO da instrucao, pelo `cli`: cria a pessoa, e a carga passa a parar na parede
    # SEGUINTE, que e a pos-condicao do mandato. Foi executando o conselho que eu medi isso, e e por
    # isso que a mensagem tem dois passos e nao um.
    assert cli.main(["collect", "--senado-legislatura", "57"], conexao=lambda: banco) == 0
    assert cli.main(["load"], conexao=lambda: banco) == 1
    assert banco.execute(
        "select count(*) from pessoa_identificador where sistema = 'senado' and id_externo = '5732'"
    ).fetchone() == (1,)

    # SEGUNDO PASSO: `collect --dependentes` passa a pedir exatamente o que falta, porque o codigo
    # agora esta no banco. Aqui o registro real e conferido e o corpo e carregado direto: coletar os
    # 186 recursos dependentes de verdade seria medir a rede falsa, nao o caminho.
    pendentes = {u.recurso for e in backfill.unidades_dependentes(banco) for u in e.unidades}
    assert {"mandatos_5732", "detalhe_5732"} <= pendentes
    _gravar(banco, senado.FONTE, "mandatos_5732",
            senado.parse_mandatos(_ler("senado_mandatos_5732.json")))
    assert cli.main(["load"], conexao=lambda: banco) == 0

    # DEPOIS: o voto do ex-senador entrou
    assert banco.execute(
        "select count(*) from voto v join pessoa_identificador i on i.pessoa_id = v.pessoa_id "
        "where i.sistema = 'senado' and i.id_externo = '5732'").fetchone()[0] > 0


def test_senado_voto_fora_do_vocabulario_falha(banco, tmp_raw, base_votos):
    itens = json.loads(_ler("senado_votacao_amostra.json"))
    itens[0]["votos"][0]["siglaVotoParlamentar"] = "XYZ"
    cid = _gravar(banco, senado.FONTE, "votacoes_20250101_20250302", senado.parse_votacoes(json.dumps(itens).encode()))
    with pytest.raises(ValueError, match="XYZ"):
        load.carregar_senado_votos(banco, cid)


def test_senado_votacao_secreta_com_sigla_desconhecida_nao_falha(banco, tmp_raw, base_votos):
    """Em votacao secreta a sigla nao vira voto, entao nao ha vocabulario a conferir."""
    itens = json.loads(_ler("senado_votacao_amostra.json"))
    for item in itens:
        if item["votacaoSecreta"] == "S":
            item["votos"][0]["siglaVotoParlamentar"] = "XYZ"
    cid = _gravar(banco, senado.FONTE, "votacoes_20250101_20250303", senado.parse_votacoes(json.dumps(itens).encode()))
    load.carregar_senado_votos(banco, cid)


def test_senado_carga_e_idempotente(banco, base_votos):
    antes = (banco.execute("select count(*) from votacao").fetchone()[0], banco.execute("select count(*) from voto").fetchone()[0])
    load.carregar_senado_votos(banco, base_votos.votacoes_senado)
    assert (banco.execute("select count(*) from votacao").fetchone()[0], banco.execute("select count(*) from voto").fetchone()[0]) == antes


def test_exercicios_do_senado_vem_do_parquet_bruto(banco, base_votos):
    """6358 e suplente: 3 janelas de exercicio dentro do termo de 8 anos, a ultima aberta."""
    pid = banco.execute("select pessoa_id from pessoa_identificador where sistema = 'senado' and id_externo = '6358'").fetchone()[0]
    linhas = banco.execute(
        "select e.codigo_exercicio, e.inicio, e.fim from mandato_exercicio e join mandato m on m.id = e.mandato_id "
        "where m.pessoa_id = %s order by e.inicio", (pid,)).fetchall()
    assert linhas == [("3038", date(2023, 2, 2), date(2024, 1, 31)), ("3057", date(2024, 2, 21), date(2026, 7, 30)),
                      ("3111", date(2026, 10, 6), None)]


def test_exercicios_sao_idempotentes(banco, base_votos):
    antes = banco.execute("select count(*) from mandato_exercicio").fetchone()[0]
    assert antes == 4
    for cid in base_votos.mandatos_senado:
        load.carregar_senado_exercicios(banco, cid)
    assert banco.execute("select count(*) from mandato_exercicio").fetchone()[0] == antes


def test_exercicio_sem_mandato_carregado_falha(banco, tmp_raw, base_votos):
    banco.execute("delete from mandato_exercicio")
    banco.execute("delete from mandato where cargo = 'senador'")
    with pytest.raises(ValueError, match="5672"):
        load.carregar_senado_exercicios(banco, base_votos.mandatos_senado[0])


# ------------------------------------------------------------------ esquema

@pytest.mark.parametrize("tabela", ["votacao", "voto", "orientacao", "mandato_exercicio", "mandato"])
def test_tabela_de_fato_exige_coleta_id(banco, tabela):
    linha = banco.execute(
        "select is_nullable, (select count(*) from pg_constraint c where c.contype = 'f' and c.conrelid = %s::regclass "
        "and c.confrelid = 'coleta'::regclass) from information_schema.columns "
        "where table_name = %s and column_name = 'coleta_id'", (tabela, tabela)).fetchone()
    assert linha == ("NO", 1)


# ------------------------------------------------------------------ coleta da Camara

def _csv_para_servidor(servidor, caminho, nome):
    servidor.responder(caminho, tipo="application/octet-stream", corpo=_ler(nome))


def test_coletar_votos_baixa_valida_grava_e_registra(banco, tmp_raw, servidor_falso, monkeypatch):
    _csv_para_servidor(servidor_falso, "/votos-2025.csv", "camara_votos_amostra.csv")
    monkeypatch.setattr(camara, "URL_VOTOS", servidor_falso.url("/votos-{ano}.csv"))
    with Cliente("camara_arquivos") as cliente:
        cid = camara.coletar_votos(banco, cliente, 2025, minimo_linhas=130)
    linha = banco.execute("select fonte, recurso, status, registros, url from coleta where id = %s", (cid,)).fetchone()
    assert linha == (camara.FONTE, "votos_2025", "ok", 130, servidor_falso.url("/votos-2025.csv"))
    assert raw.ler(camara.FONTE, "votos_2025").height == 130


def test_coletar_orientacoes_e_votacoes_registram_o_recurso_do_ano(banco, tmp_raw, servidor_falso, monkeypatch):
    _csv_para_servidor(servidor_falso, "/orient-2025.csv", "camara_orientacoes_amostra.csv")
    _csv_para_servidor(servidor_falso, "/votacoes-2025.csv", "camara_votacoes_amostra.csv")
    monkeypatch.setattr(camara, "URL_ORIENTACOES", servidor_falso.url("/orient-{ano}.csv"))
    monkeypatch.setattr(camara, "URL_VOTACOES", servidor_falso.url("/votacoes-{ano}.csv"))
    with Cliente("camara_arquivos") as cliente:
        a = camara.coletar_orientacoes(banco, cliente, 2025, minimo_linhas=26)
        b = camara.coletar_votacoes(banco, cliente, 2025, minimo_linhas=11)
    recursos = dict(banco.execute("select id, recurso from coleta where id = any(%s)", ([a, b],)).fetchall())
    assert recursos == {a: "orientacoes_2025", b: "votacoes_2025"}


def test_coletar_votos_recusa_corpo_que_nao_e_o_arquivo_de_votos(banco, tmp_raw, servidor_falso, monkeypatch):
    # o CSV de votacoes servido no lugar do de votos: faltam colunas, e nada pode virar `ok`
    _csv_para_servidor(servidor_falso, "/votos-2025.csv", "camara_votacoes_amostra.csv")
    monkeypatch.setattr(camara, "URL_VOTOS", servidor_falso.url("/votos-{ano}.csv"))
    with Cliente("camara_arquivos") as cliente, pytest.raises(ValueError, match="faltam colunas"):
        camara.coletar_votos(banco, cliente, 2025, minimo_linhas=1)
    assert banco.execute("select count(*) from coleta where recurso = 'votos_2025'").fetchone()[0] == 0


def test_coletar_votos_recusa_volume_implausivel_no_piso_de_producao(banco, tmp_raw, servidor_falso, monkeypatch):
    _csv_para_servidor(servidor_falso, "/votos-2025.csv", "camara_votos_amostra.csv")
    monkeypatch.setattr(camara, "URL_VOTOS", servidor_falso.url("/votos-{ano}.csv"))
    with Cliente("camara_arquivos") as cliente, pytest.raises(ValueError, match="implausivel"):
        camara.coletar_votos(banco, cliente, 2025)   # piso padrao: a amostra de 130 linhas nao passa
    assert banco.execute("select count(*) from coleta where recurso = 'votos_2025'").fetchone()[0] == 0


def test_coletar_votos_recusa_deputado_repetido_na_mesma_votacao(banco, tmp_raw, servidor_falso, monkeypatch):
    df = camara.parse_csv(_ler("camara_votos_amostra.csv"))
    corpo = pl.concat([df, df.head(1)])
    servidor_falso.responder("/votos-2025.csv", tipo="application/octet-stream",
                             corpo=_csv_bytes(corpo))
    monkeypatch.setattr(camara, "URL_VOTOS", servidor_falso.url("/votos-{ano}.csv"))
    with Cliente("camara_arquivos") as cliente, pytest.raises(ValueError, match="repetido"):
        camara.coletar_votos(banco, cliente, 2025, minimo_linhas=1)


def _csv_bytes(df: pl.DataFrame) -> bytes:
    import io
    buf = io.StringIO()
    df.write_csv(buf, separator=";", quote_style="always")
    return b"\xef\xbb\xbf" + buf.getvalue().encode()


@pytest.mark.parametrize("ano", [2002, 1999, 3000, 2025.5, "2025"])
def test_coletar_votos_recusa_ano_fora_do_que_a_fonte_publica_sem_chamar_a_rede(banco, tmp_raw, servidor_falso, monkeypatch, ano):
    monkeypatch.setattr(camara, "URL_VOTOS", servidor_falso.url("/votos-{ano}.csv"))
    with Cliente("camara_arquivos") as cliente, pytest.raises(ValueError, match="ano"):
        camara.coletar_votos(banco, cliente, ano)
    assert servidor_falso.chamadas("/votos-2002.csv") == 0 and servidor_falso.chamadas("/votos-1999.csv") == 0


def test_ano_corrente_vem_do_relogio_utc_de_raw_e_nao_da_data_local(banco, tmp_raw, servidor_falso, monkeypatch):
    """Com o relogio de `raw` em 2025-12-31 23:00 UTC, 2026 ainda nao existe; a data local da maquina (2026) diria que sim."""
    from datetime import UTC, datetime
    monkeypatch.setattr(raw, "agora", lambda: datetime(2025, 12, 31, 23, 0, tzinfo=UTC))
    monkeypatch.setattr(camara, "URL_VOTOS", servidor_falso.url("/votos-{ano}.csv"))
    with Cliente("camara_arquivos") as cliente, pytest.raises(ValueError, match="ano"):
        camara.coletar_votos(banco, cliente, 2026)
    assert servidor_falso.chamadas("/votos-2026.csv") == 0


def test_coletar_votos_propaga_fonte_indisponivel_sem_gravar(banco, tmp_raw, servidor_falso, monkeypatch):
    servidor_falso.responder("/votos-2025.csv", status=404, tipo="text/html", corpo=b"<html>nao existe</html>")
    monkeypatch.setattr(camara, "URL_VOTOS", servidor_falso.url("/votos-{ano}.csv"))
    with Cliente("camara_arquivos") as cliente, pytest.raises(FonteIndisponivel):
        camara.coletar_votos(banco, cliente, 2025)
    assert banco.execute("select count(*) from coleta where recurso = 'votos_2025'").fetchone()[0] == 0


def test_coletar_legislaturas(banco, tmp_raw, servidor_falso, monkeypatch):
    _csv_para_servidor(servidor_falso, "/legislaturas.csv", "camara_legislaturas.csv")
    monkeypatch.setattr(camara, "URL_LEGISLATURAS", servidor_falso.url("/legislaturas.csv"))
    with Cliente("camara_arquivos") as cliente:
        cid = camara.coletar_legislaturas(banco, cliente)
    assert banco.execute("select recurso, registros from coleta where id = %s", (cid,)).fetchone() == ("legislaturas", 58)


def test_coletar_legislaturas_recusa_corpo_sem_as_datas(banco, tmp_raw, servidor_falso, monkeypatch):
    _csv_para_servidor(servidor_falso, "/legislaturas.csv", "camara_votos_amostra.csv")
    monkeypatch.setattr(camara, "URL_LEGISLATURAS", servidor_falso.url("/legislaturas.csv"))
    with Cliente("camara_arquivos") as cliente, pytest.raises(ValueError, match="faltam colunas"):
        camara.coletar_legislaturas(banco, cliente)


def _pagina(itens, proxima=None):
    links = [{"rel": "self", "href": "x"}] + ([{"rel": "next", "href": proxima}] if proxima else [])
    return json.dumps({"dados": itens, "links": links}).encode()


def test_coletar_deputados_da_legislatura_segue_a_paginacao(banco, tmp_raw, servidor_falso, monkeypatch):
    itens = json.loads(_ler("camara_deputados_leg57.json"))["dados"]
    servidor_falso.responder("/deputados", corpo=_pagina(itens[:100], servidor_falso.url("/deputados2")))
    servidor_falso.responder("/deputados2", corpo=_pagina(itens[100:]))
    monkeypatch.setattr(camara, "URL_DEPUTADOS_API", servidor_falso.url("/deputados"))
    with Cliente("camara_api") as cliente:
        cid = camara.coletar_deputados_legislatura(banco, cliente, 57, minimo_linhas=163)
    assert banco.execute("select fonte, recurso, registros from coleta where id = %s", (cid,)).fetchone() == (
        "camara_api", "deputados_legislatura_57", 163)
    assert servidor_falso.chamadas("/deputados") == 1 and servidor_falso.chamadas("/deputados2") == 1


def test_paginacao_recusa_proxima_pagina_em_outro_servidor(banco, tmp_raw, servidor_falso, monkeypatch):
    itens = json.loads(_ler("camara_deputados_leg57.json"))["dados"]
    servidor_falso.responder("/deputados", corpo=_pagina(itens[:100], "http://outro-servidor.invalid/deputados2"))
    monkeypatch.setattr(camara, "URL_DEPUTADOS_API", servidor_falso.url("/deputados"))
    with Cliente("camara_api") as cliente, pytest.raises(ValueError, match="outro servidor"):
        camara.coletar_deputados_legislatura(banco, cliente, 57, minimo_linhas=1)
    assert banco.execute("select count(*) from coleta where fonte = 'camara_api'").fetchone()[0] == 0


def test_paginacao_recusa_ciclo(banco, tmp_raw, servidor_falso, monkeypatch):
    itens = json.loads(_ler("camara_deputados_leg57.json"))["dados"]
    servidor_falso.responder("/deputados", corpo=_pagina(itens[:100], servidor_falso.url("/deputados")))
    monkeypatch.setattr(camara, "URL_DEPUTADOS_API", servidor_falso.url("/deputados"))
    with Cliente("camara_api") as cliente, pytest.raises(ValueError, match="ciclo"):
        camara.coletar_deputados_legislatura(banco, cliente, 57, minimo_linhas=1)
    # pego na PRIMEIRA repeticao: sem esta contagem, o teto de paginas tambem levantaria e o teste passaria
    assert servidor_falso.chamadas("/deputados") == 1


def test_deputados_da_legislatura_recusam_envelope_sem_dados_e_volume_implausivel(banco, tmp_raw, servidor_falso, monkeypatch):
    monkeypatch.setattr(camara, "URL_DEPUTADOS_API", servidor_falso.url("/deputados"))
    servidor_falso.responder("/deputados", corpo=b'{"erro": "x"}')
    with Cliente("camara_api") as cliente, pytest.raises(ValueError, match="envelope"):
        camara.coletar_deputados_legislatura(banco, cliente, 57)
    itens = json.loads(_ler("camara_deputados_leg57.json"))["dados"]
    servidor_falso.responder("/deputados", corpo=_pagina(itens))
    with Cliente("camara_api") as cliente, pytest.raises(ValueError, match="implausivel"):
        camara.coletar_deputados_legislatura(banco, cliente, 57)   # 163 linhas < piso de 480
    assert banco.execute("select count(*) from coleta where fonte = 'camara_api'").fetchone()[0] == 0


# ------------------------------------------------------------------ coleta do Senado

class _Espiao(Cliente):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.pedidos = []

    def obter(self, url, *, tipo_esperado="application/json", params=None):
        self.pedidos.append((url, params))
        return super().obter(url, tipo_esperado=tipo_esperado, params=params)


def test_senado_coletar_votacoes_pede_o_intervalo_no_endpoint_atual(banco, tmp_raw, servidor_falso, monkeypatch):
    servidor_falso.responder("/votacao", corpo=_ler("senado_votacao_amostra.json"))
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with _Espiao("senado_api") as cliente:
        cid = senado.coletar_votacoes(banco, cliente, date(2025, 4, 1), date(2025, 12, 31))
    assert cliente.pedidos == [(servidor_falso.url("/votacao"), {"dataInicio": "2025-04-01", "dataFim": "2025-12-31"})]
    assert banco.execute("select fonte, recurso, registros, status from coleta where id = %s", (cid,)).fetchone() == (
        "senado_api", "votacoes_20250401_20251231", 4, "ok")
    assert "/senador/" not in cliente.pedidos[0][0]   # nunca o endpoint DEPRECATED


@pytest.mark.parametrize("inicio, fim", [(date(2025, 1, 1), date(2027, 1, 2)), (date(2025, 5, 2), date(2025, 5, 1))])
def test_senado_coletar_votacoes_recusa_intervalo_invalido_sem_chamar_a_rede(banco, tmp_raw, servidor_falso, monkeypatch, inicio, fim):
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado_api") as cliente, pytest.raises(ValueError, match="intervalo"):
        senado.coletar_votacoes(banco, cliente, inicio, fim)
    assert servidor_falso.chamadas("/votacao") == 0


def test_senado_coletar_votacoes_aceita_um_ano_de_calendario_e_recusa_um_dia_a_mais(banco, tmp_raw, servidor_falso, monkeypatch):
    """Medido: 2025-01-01 a 2026-01-01 deu 200 e a 2026-01-02 deu 400; 2024-01-01 a 2025-01-01 (366 dias) deu 200."""
    servidor_falso.responder("/votacao", corpo=_ler("senado_votacao_amostra.json"))
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado_api") as cliente:
        senado.coletar_votacoes(banco, cliente, date(2025, 1, 1), date(2026, 1, 1))
        senado.coletar_votacoes(banco, cliente, date(2024, 1, 1), date(2025, 1, 1))
        with pytest.raises(ValueError, match="intervalo"):
            senado.coletar_votacoes(banco, cliente, date(2025, 1, 1), date(2026, 1, 2))


def test_senado_coletar_votacoes_recusa_json_de_erro_e_lista_vazia(banco, tmp_raw, servidor_falso, monkeypatch):
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    for corpo in (b'{"detail": "Invalid request content.", "status": 400}', b"[]"):
        servidor_falso.responder("/votacao", corpo=corpo)
        with Cliente("senado_api") as cliente, pytest.raises(ValueError):
            senado.coletar_votacoes(banco, cliente, date(2025, 4, 1), date(2025, 12, 31))
    assert banco.execute("select count(*) from coleta where fonte = 'senado_api' and recurso like 'votacoes_%'").fetchone()[0] == 0


def test_senado_janela_de_recesso_so_e_aceita_quando_pedida_e_carrega_zero_linhas(banco, tmp_raw, servidor_falso, monkeypatch):
    """Medido: janela sem votacao devolve `[]` com 200 (2025-07-20 a 2025-07-30). Aceitar so com minimo_linhas=0."""
    servidor_falso.responder("/votacao", corpo=b"[]")
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado_api") as cliente:
        with pytest.raises(ValueError, match="implausivel"):
            senado.coletar_votacoes(banco, cliente, date(2025, 7, 20), date(2025, 7, 30))
        cid = senado.coletar_votacoes(banco, cliente, date(2025, 7, 20), date(2025, 7, 30), minimo_linhas=0)
    assert banco.execute("select registros, status from coleta where id = %s", (cid,)).fetchone() == (0, "ok")
    assert load.carregar_senado_votos(banco, cid) == 0


def test_senado_coletar_votacoes_recusa_item_sem_as_colunas_da_carga(banco, tmp_raw, servidor_falso, monkeypatch):
    itens = json.loads(_ler("senado_votacao_amostra.json"))
    for item in itens:
        del item["codigoSessaoVotacao"]
    servidor_falso.responder("/votacao", corpo=json.dumps(itens).encode())
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado_api") as cliente, pytest.raises(ValueError, match="faltam colunas"):
        senado.coletar_votacoes(banco, cliente, date(2025, 4, 1), date(2025, 12, 31))


def test_senado_votacoes_guarda_votos_e_informe_como_json_no_bruto(tmp_raw):
    df = senado.parse_votacoes(_ler("senado_votacao_amostra.json"))
    assert df.height == 4 and set(df.schema.values()) == {pl.String}
    votos = json.loads(df.filter(pl.col("codigoSessaoVotacao") == "7007")["votos"][0])
    assert [v["codigoParlamentar"] for v in votos] == [5672, 6358]
    assert "Plenário" in df["informeLegislativo"][0]


def test_senado_votacao_sem_lista_de_votos_e_aceita_como_secreta_ou_vazia(tmp_raw):
    """`votos` ausente ou nulo vira lista vazia, nao quebra o parse."""
    itens = json.loads(_ler("senado_votacao_amostra.json"))
    itens[3]["votos"] = None
    df = senado.parse_votacoes(json.dumps(itens).encode())
    assert df.height == 4


# ------------------------------------------------------------------ Rodada de correcao 1

def test_mandato_do_deputado_guarda_o_partido_mais_recente_da_listagem(banco, base_votos):
    """A listagem repete o deputado por partido em ordem cronologica; o ultimo item e o partido de agora.

    Medido: dos 177 deputados da legislatura 57 que trocaram e votaram em 2026, o ULTIMO item da listagem e o
    partido do ultimo voto em 175 e o primeiro em 4. Adail Filho (220714) aparece REPUBLICANOS e depois MDB.
    """
    itens = json.loads(_ler("camara_deputados_leg57.json"))["dados"]
    assert [i["siglaPartido"] for i in itens if i["id"] == 220714] == ["REPUBLICANOS", "MDB"]
    assert banco.execute("select partido from mandato where pessoa_id = %s", (_pessoa_camara(banco, 220714),)).fetchone() == ("MDB",)


def test_recarga_do_mandato_nao_apaga_a_condicao_nem_duplica(banco, base_votos):
    pid = _pessoa_camara(banco, DEPUTADO_PL_CONTRA)
    banco.execute("update mandato set condicao = 'titular' where pessoa_id = %s", (pid,))
    load.carregar_camara_mandatos(banco, base_votos.lista_leg57, base_votos.legislaturas)
    assert banco.execute("select condicao, count(*) over () from mandato where pessoa_id = %s", (pid,)).fetchone() == ("titular", 1)


def _descartados(banco, cid):
    return banco.execute("select descartados from coleta where id = %s", (cid,)).fetchone()[0]


def test_contagem_de_descartados_fica_na_coleta_e_nao_so_no_log(banco, base_votos):
    # 5 votos de campo vazio (votacao 2576389-4) e 4 orientacoes vazias, medidos na fixture
    assert _descartados(banco, base_votos.votos) == VOTOS_VAZIOS_NA_FIXTURE
    assert _descartados(banco, base_votos.orientacoes) == 4
    # Senado: P-NRV e AP na 6926 e LP na 6935, em votacao nominal. A secreta (6930) nao conta: e presenca por desenho
    assert _descartados(banco, base_votos.votacoes_senado) == 3
    # toda carga escreve: zero e "nada descartado", e so NULL e "nenhuma carga rodou"
    assert _descartados(banco, base_votos.votacoes) == 0
    # a listagem repete o deputado por partido: 163 linhas viram 120 mandatos, as 43 consolidadas contam
    assert _descartados(banco, base_votos.lista_leg57) == 43
    assert _descartados(banco, base_votos.deputados) == 0
    assert _descartados(banco, base_votos.senadores) == 0
    assert [_descartados(banco, c) for c in base_votos.mandatos_senado] == [0, 0]


def test_so_a_coleta_sem_carga_tem_descartados_nulo(banco, base_votos):
    """Das 10 coletas da base, a unica sem carga e a de legislaturas (so lida pela carga de mandato)."""
    nulos = banco.execute("select recurso from coleta where descartados is null order by 1").fetchall()
    assert nulos == [("legislaturas",)]


def test_descartados_acompanha_a_recarga(banco, base_votos):
    banco.execute("update coleta set descartados = 0 where id = %s", (base_votos.votos,))
    load.carregar_votos(banco, base_votos.votos)
    assert _descartados(banco, base_votos.votos) == VOTOS_VAZIOS_NA_FIXTURE


def test_senado_6295_dois_mandatos_com_o_mesmo_inicio_carregam_os_dois_e_os_exercicios(banco, tmp_raw, base_votos):
    """Ruling 96, ponta a ponta com a resposta real: antes a coleta era recusada inteira."""
    # 6295 esta na lista em exercicio da fixture, entao ja tem pessoa
    pid = banco.execute("select pessoa_id from pessoa_identificador where sistema = 'senado' and id_externo = '6295'").fetchone()[0]
    cid = _gravar(banco, senado.FONTE, "mandatos_6295", senado.parse_mandatos(_ler("senado_mandatos_6295.json")))
    assert load.carregar_senado_mandatos(banco, cid) == 2
    assert load.carregar_senado_exercicios(banco, cid) == 12
    linhas = banco.execute(
        "select m.codigo_mandato, count(e.id) from mandato m left join mandato_exercicio e on e.mandato_id = m.id "
        "where m.pessoa_id = %s group by 1 order by 1", (pid,)).fetchall()
    assert linhas == [("582", 1), ("592", 11)]
    # recarga: nenhuma linha nova
    assert load.carregar_senado_mandatos(banco, cid) == 2
    assert load.carregar_senado_exercicios(banco, cid) == 12
    assert banco.execute("select count(*) from mandato where pessoa_id = %s", (pid,)).fetchone()[0] == 2


def test_mandato_antigo_sem_codigo_recebe_o_codigo_em_vez_de_duplicar(banco, base_votos):
    """Linha carregada antes da migracao 018 tem codigo nulo: a recarga a completa, nao cria a segunda."""
    banco.execute("update mandato set codigo_mandato = null where cargo = 'senador'")
    antes = banco.execute("select count(*) from mandato where cargo = 'senador'").fetchone()[0]
    for cid in base_votos.mandatos_senado:
        load.carregar_senado_mandatos(banco, cid)
    assert banco.execute("select count(*) from mandato where cargo = 'senador'").fetchone()[0] == antes
    assert banco.execute("select count(*) from mandato where cargo = 'senador' and codigo_mandato is null").fetchone()[0] == 0


def test_a_chave_de_mandato_ainda_recusa_a_mesma_vaga_da_camara(banco, base_votos):
    """Camara nao tem codigo de mandato: nulo, e `nulls not distinct` mantem a unicidade de antes."""
    pid = _pessoa_camara(banco, DEPUTADO_PL_CONTRA)
    with pytest.raises(psycopg.errors.UniqueViolation):
        with banco.transaction():
            banco.execute("insert into mandato (pessoa_id, cargo, inicio, coleta_id) values (%s, 'deputado_federal', '2023-02-01', %s)",
                          (pid, base_votos.deputados))


# ------------------------------------------------------------------ ex-senador (Ruling 95)

def test_coletar_senadores_da_legislatura_grava_o_bruto_e_registra(banco, tmp_raw, servidor_falso, monkeypatch):
    servidor_falso.responder("/senador/lista/legislatura/57", corpo=_ler("senado_lista_legislatura57_amostra.json"))
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    with Cliente("senado_api") as cliente:
        cid = senado.coletar_senadores_legislatura(banco, cliente, 57, minimo_linhas=5)
    assert banco.execute("select fonte, recurso, registros, status from coleta where id = %s", (cid,)).fetchone() == (
        "senado_api", "senadores_legislatura_57", 5, "ok")
    assert json.loads(raw.ler("senado_api", "senadores_legislatura_57").filter(pl.col("CodigoParlamentar") == "5732")["Mandatos"][0])


def test_senadores_da_legislatura_recusam_volume_envelope_colunas_e_repeticao(banco, tmp_raw, servidor_falso, monkeypatch):
    monkeypatch.setattr(senado, "BASE", servidor_falso.url(""))
    caminho = "/senador/lista/legislatura/57"
    with Cliente("senado_api") as cliente:
        servidor_falso.responder(caminho, corpo=_ler("senado_lista_legislatura57_amostra.json"))
        with pytest.raises(ValueError, match="implausivel"):
            senado.coletar_senadores_legislatura(banco, cliente, 57)   # 5 linhas < piso de 100
        servidor_falso.responder(caminho, corpo=b'{"detail": "x", "status": 400}')
        with pytest.raises(ValueError, match="envelope"):
            senado.coletar_senadores_legislatura(banco, cliente, 57)
        d = json.loads(_ler("senado_lista_legislatura57_amostra.json"))
        for item in d["ListaParlamentarLegislatura"]["Parlamentares"]["Parlamentar"]:
            del item["IdentificacaoParlamentar"]["NomeCompletoParlamentar"]
        servidor_falso.responder(caminho, corpo=json.dumps(d).encode())
        with pytest.raises(ValueError, match="faltam colunas"):
            senado.coletar_senadores_legislatura(banco, cliente, 57, minimo_linhas=1)
        d = json.loads(_ler("senado_lista_legislatura57_amostra.json"))
        lista = d["ListaParlamentarLegislatura"]["Parlamentares"]["Parlamentar"]
        corpo = {"ListaParlamentarLegislatura": {"Parlamentares": {"Parlamentar": lista + lista[:1]}}}
        servidor_falso.responder(caminho, corpo=json.dumps(corpo).encode())
        with pytest.raises(ValueError, match="repetido"):
            senado.coletar_senadores_legislatura(banco, cliente, 57, minimo_linhas=1)
        with pytest.raises(ValueError, match="legislatura invalida"):
            senado.coletar_senadores_legislatura(banco, cliente, 0)
    assert banco.execute("select count(*) from coleta where recurso like 'senadores_legislatura_%'").fetchone()[0] == 0


def test_ex_senador_que_votou_passa_a_carregar_depois_da_lista_da_legislatura(banco, tmp_raw, base_votos, congelar_data):
    """Antes: `carregar_senado_votos` falhava alto nomeando o codigo. Depois: cadastra e carrega."""
    congelar_data(date(2030, 1, 1))
    itens = json.loads(_ler("senado_votacao_amostra.json"))[:1]
    voto = dict(itens[0]["votos"][0], codigoParlamentar=5732, nomeParlamentar="Rodrigo Pacheco", siglaVotoParlamentar="Sim",
                siglaUFParlamentar="MG")
    itens[0]["votos"].append(voto)
    itens[0]["codigoSessaoVotacao"] = 9999
    cid = _gravar(banco, senado.FONTE, "votacoes_20250101_20250305", senado.parse_votacoes(json.dumps(itens).encode()))
    with pytest.raises(ValueError, match="5732"):
        load.carregar_senado_votos(banco, cid)
    lista = _gravar(banco, senado.FONTE, senado.recurso_senadores_legislatura(57),
                    senado.parse_lista_legislatura(_ler("senado_lista_legislatura57_amostra.json")))
    pessoas_antes = banco.execute("select count(*) from pessoa").fetchone()[0]
    assert load.carregar_senado_senadores(banco, lista) == 2     # 5732 e 453; os outros tres ja existiam
    assert banco.execute("select count(*) from pessoa").fetchone()[0] == pessoas_antes + 2
    # cadastrado, mas sem mandato: a pos-condicao do Ruling 97 recusa o voto e nada fica gravado
    with pytest.raises(ValueError, match="sem mandato de senador"):
        load.carregar_senado_votos(banco, cid)
    assert banco.execute("select count(*) from votacao where id_externo = '9999'").fetchone()[0] == 0
    cm = _gravar(banco, senado.FONTE, "mandatos_5732", senado.parse_mandatos(_ler("senado_mandatos_5732.json")))
    load.carregar_senado_mandatos(banco, cm)
    load.carregar_senado_exercicios(banco, cm)
    assert load.carregar_senado_votos(banco, cid) == 3
    nome = banco.execute("select p.nome_civil from pessoa p join pessoa_identificador i on i.pessoa_id = p.id "
                         "where i.sistema = 'senado' and i.id_externo = '5732'").fetchone()[0]
    assert nome.startswith("Rodrigo") and "Pacheco" in nome
    # idempotente: de novo nao cria ninguem
    assert load.carregar_senado_senadores(banco, lista) == 0


def test_lista_da_legislatura_nao_duplica_quem_a_lista_em_exercicio_ja_cadastrou(banco, base_votos, tmp_raw, congelar_data):
    congelar_data(date(2030, 1, 1))
    pid = banco.execute("select pessoa_id from pessoa_identificador where sistema = 'senado' and id_externo = '5672'").fetchone()[0]
    lista = _gravar(banco, senado.FONTE, senado.recurso_senadores_legislatura(57),
                    senado.parse_lista_legislatura(_ler("senado_lista_legislatura57_amostra.json")))
    load.carregar_senado_senadores(banco, lista)
    assert banco.execute("select count(*) from pessoa_identificador where sistema = 'senado' and id_externo = '5672'").fetchone()[0] == 1
    assert banco.execute("select pessoa_id from pessoa_identificador where sistema = 'senado' and id_externo = '5672'").fetchone()[0] == pid


def test_recarga_atualiza_o_partido_do_mandato(banco, tmp_raw, base_votos, congelar_data):
    congelar_data(date(2030, 1, 1))
    df = camara.parse_deputados_legislatura(_ler("camara_deputados_leg57.json")).with_columns(
        siglaPartido=pl.when(pl.col("id") == str(DEPUTADO_PL_CONTRA)).then(pl.lit("NOVO")).otherwise(pl.col("siglaPartido")))
    cid = _gravar(banco, camara.FONTE_API, camara.recurso_deputados_legislatura(57), df)
    load.carregar_camara_mandatos(banco, cid, base_votos.legislaturas)
    pid = _pessoa_camara(banco, DEPUTADO_PL_CONTRA)
    assert banco.execute("select partido, coleta_id from mandato where pessoa_id = %s", (pid,)).fetchone() == ("NOVO", cid)


# ------------------------------------------------------------------ Rodada de correcao 2

# Os seis pisos e o MENOR valor real medido em 2026-11-05 para cada um. Os numeros entram como DADO, nao
# derivados da constante que o teste confere (senao seria tautologia): piso entre 40% e 100% do minimo
# medido (exclusive o topo). O limite de baixo pega piso calibrado na fixture (fixture mais um); o de cima
# pega piso que recusaria toda coleta real (900000).
PISOS_E_MINIMO_MEDIDO = [
    ("MINIMO_VOTOS_PRODUCAO", camara, 12_380),               # menor ano de 2003 a 2026: 2003
    ("MINIMO_ORIENTACOES_PRODUCAO", camara, 396),            # 2003
    ("MINIMO_VOTACOES_PRODUCAO", camara, 1_493),             # 2020
    ("MINIMO_DEPUTADOS_LEGISLATURA_PRODUCAO", camara, 882),  # legislaturas 56 (1073) e 57 (882), as unicas medidas
    ("MINIMO_LEGISLATURAS_PRODUCAO", camara, 58),            # legislaturas.csv
    ("MINIMO_SENADORES_LEGISLATURA_PRODUCAO", senado, 245),  # legislaturas 56 e 57, 245 nas duas
]


@pytest.mark.parametrize("nome, modulo, medido", PISOS_E_MINIMO_MEDIDO)
def test_piso_de_producao_fica_entre_40_por_cento_e_o_minimo_medido(nome, modulo, medido):
    piso = getattr(modulo, nome)
    assert 0.4 * medido <= piso < medido, f"{nome}={piso} fora de [{0.4 * medido:.0f}, {medido})"


def test_nenhum_piso_e_alcancado_pela_fixture_que_o_exercita():
    """Se a fixture alcancasse o piso, ele poderia ter sido calibrado nela (forma 4)."""
    assert camara.parse_csv(_ler("camara_votos_amostra.csv")).height < camara.MINIMO_VOTOS_PRODUCAO
    assert camara.parse_csv(_ler("camara_orientacoes_amostra.csv")).height < camara.MINIMO_ORIENTACOES_PRODUCAO
    assert camara.parse_csv(_ler("camara_votacoes_amostra.csv")).height < camara.MINIMO_VOTACOES_PRODUCAO


# ---- pos-condicao do voto (Ruling 97)

def test_carregar_votos_recusa_voto_de_deputado_sem_mandato_na_data_e_nao_grava(banco, tmp_raw, base_votos, congelar_data):
    congelar_data(date(2030, 1, 1))
    pid = _pessoa_camara(banco, DEPUTADO_PL_CONTRA)
    banco.execute("delete from voto")
    banco.execute("update votacao set nominal = false")
    banco.execute("delete from mandato where pessoa_id = %s", (pid,))
    cid = _gravar(banco, camara.FONTE, camara.recurso_votos(2025), camara.parse_csv(_ler("camara_votos_amostra.csv")))
    with pytest.raises(ValueError, match=r"sem mandato de deputado_federal.*pessoa " + str(pid)):
        load.carregar_votos(banco, cid)
    assert banco.execute("select count(*) from voto").fetchone()[0] == 0
    assert banco.execute("select count(*) from votacao where nominal").fetchone()[0] == 0   # a transacao inteira foi desfeita


def test_carregar_votos_recusa_voto_cuja_uf_nao_e_a_do_mandato(banco, tmp_raw, base_votos, congelar_data):
    """Troca entre estados: a pessoa tem mandato ativo, mas na UF errada. E o que o teste so pelo termo nao via."""
    congelar_data(date(2030, 1, 1))
    pid = _pessoa_camara(banco, DEPUTADO_PL_CONTRA)
    banco.execute("delete from voto")
    banco.execute("update votacao set nominal = false")
    banco.execute("update mandato set uf = 'AC' where pessoa_id = %s", (pid,))   # o voto diz RS
    cid = _gravar(banco, camara.FONTE, camara.recurso_votos(2025), camara.parse_csv(_ler("camara_votos_amostra.csv")))
    with pytest.raises(ValueError, match=r"uf do voto RS, uf dos mandatos \['AC'\]"):
        load.carregar_votos(banco, cid)
    assert banco.execute("select count(*) from voto").fetchone()[0] == 0


def test_a_pos_condicao_so_olha_as_linhas_da_propria_transacao(banco, tmp_raw, base_votos, congelar_data):
    """Voto antigo ja orfao (carregado antes) nao derruba a carga de outra coleta que nao o toca."""
    congelar_data(date(2030, 1, 1))
    pid = _pessoa_camara(banco, 156190)    # Marcel van Hattem (NOVO): so vota em 2524984-33
    banco.execute("delete from mandato where pessoa_id = %s", (pid,))     # agora o voto dele ja gravado e orfao
    df = camara.parse_csv(_ler("camara_votos_amostra.csv")).filter(pl.col("deputado_id") != "156190")
    cid = _gravar(banco, camara.FONTE, camara.recurso_votos(2025), df)
    assert load.carregar_votos(banco, cid) == df.filter(pl.col("voto") != "").height


def test_carregar_senado_votos_recusa_senador_fora_do_exercicio_na_data(banco, tmp_raw, base_votos, congelar_data):
    """6358 e suplente: em 2026-08-15 o termo vale e o exercicio nao (a janela de 2024-02-21 a 2026-07-30 fechou)."""
    congelar_data(date(2030, 1, 1))
    itens = json.loads(_ler("senado_votacao_amostra.json"))[:1]
    itens[0]["dataSessao"] = "2026-08-15"
    itens[0]["codigoSessaoVotacao"] = 9998
    cid = _gravar(banco, senado.FONTE, "votacoes_20260801_20260831", senado.parse_votacoes(json.dumps(itens).encode()))
    with pytest.raises(ValueError, match="e em exercicio"):
        load.carregar_senado_votos(banco, cid)
    assert banco.execute("select count(*) from votacao where id_externo = '9998'").fetchone()[0] == 0


def test_carregar_senado_votos_recusa_voto_com_uf_diferente_da_do_mandato(banco, tmp_raw, base_votos, congelar_data):
    congelar_data(date(2030, 1, 1))
    itens = json.loads(_ler("senado_votacao_amostra.json"))[:1]
    itens[0]["votos"][0]["siglaUFParlamentar"] = "SP"      # 5672 e do AC
    itens[0]["codigoSessaoVotacao"] = 9997
    cid = _gravar(banco, senado.FONTE, "votacoes_20250101_20250306", senado.parse_votacoes(json.dumps(itens).encode()))
    with pytest.raises(ValueError, match="uf do voto SP"):
        load.carregar_senado_votos(banco, cid)


# ---- infidelidade v2

def _define_orientacao(banco, id_votacao, bancada, orientacao):
    vid = banco.execute("select id from votacao where casa = 'camara' and id_externo = %s", (id_votacao,)).fetchone()[0]
    banco.execute("insert into orientacao (votacao_id, bancada, orientacao, coleta_id) values (%s, %s, %s, %s) "
                  "on conflict (votacao_id, bancada) do update set orientacao = excluded.orientacao",
                  (vid, bancada, orientacao, 1))


@pytest.mark.parametrize("apelido, partido", [("Solidaried", "SOLIDARIEDADE"), ("Republican", "REPUBLICANOS"), ("Podemos", "PODE")])
def test_infidelidade_casa_o_apelido_que_a_fonte_da_ao_partido(banco, base_votos, apelido, partido):
    """Medido: a fonte escreve "Solidaried", "Republican" e "Podemos" na bancada, e o voto guarda a sigla."""
    linha = banco.execute(
        "select v.pessoa_id, vo.id_externo, v.voto from voto v join votacao vo on vo.id = v.votacao_id "
        "where v.partido = %s and vo.casa = 'camara' and v.voto in ('Sim', 'Não') order by v.id limit 1", (partido,)).fetchone()
    assert linha, f"a fixture nao tem voto de deputado de {partido}"
    pessoa, votacao, voto = linha
    banco.execute("delete from orientacao where votacao_id = (select id from votacao where id_externo = %s and casa = 'camara') "
                  "and upper(bancada) = any(%s)", (votacao, [partido, apelido.upper()]))
    _define_orientacao(banco, votacao, apelido, "Não" if voto == "Sim" else "Sim")    # orientacao CONTRA o voto
    resultado = _infidelidade_pessoa(banco, pessoa)
    assert (resultado["votos_com_orientacao_definida"], resultado["votos_contra_orientacao"]) == (1, 1)


def _infidelidade_pessoa(conn, pessoa_id):
    with conn.cursor(row_factory=dict_row) as c:
        c.execute("select * from vw_infidelidade where pessoa_id = %s", (pessoa_id,))
        return c.fetchone()


def test_abstencao_nao_e_voto_contra_e_e_exposta_separada(banco, base_votos):
    """Julgamento de quem le: a view conta a abstencao a parte, e `contra` fica so com o voto contrario."""
    pid = _pessoa_camara(banco, DEPUTADO_PL_CONTRA)       # votou Não contra o Sim do PL
    assert _infidelidade_pessoa(banco, pid)["votos_contra_orientacao"] == 1
    banco.execute("update voto set voto = 'Abstenção' where pessoa_id = %s", (pid,))
    linha = _infidelidade_pessoa(banco, pid)
    assert (linha["votos_com_orientacao_definida"], linha["votos_contra_orientacao"],
            linha["votos_abstencao_com_orientacao"]) == (1, 0, 1)
    banco.execute("update voto set voto = 'Obstrução' where pessoa_id = %s", (pid,))      # Obstrucao segue contando como voto
    assert _infidelidade_pessoa(banco, pid)["votos_contra_orientacao"] == 1


def test_cobertura_da_infidelidade_esta_no_banco(banco, base_votos):
    linha = banco.execute("select votos_validos, votos_com_orientacao_definida from vw_infidelidade_cobertura").fetchone()
    assert linha[0] == VOTOS_NA_FIXTURE - 1       # 125 votos menos o unico Artigo 17
    esperado = banco.execute("select sum(votos_com_orientacao_definida) from vw_infidelidade").fetchone()[0]
    assert linha[1] == esperado and 0 < linha[1] < linha[0]


# ---- mandato: codigo estavel, preenchimento retroativo

def test_preenchimento_retroativo_recusa_o_caso_ambiguo_em_vez_de_abandonar_a_linha(banco, tmp_raw, base_votos):
    """Banco anterior a 018: linha do 6295 sem codigo; a coleta real traz DOIS mandatos no mesmo inicio."""
    pid = banco.execute("select pessoa_id from pessoa_identificador where sistema = 'senado' and id_externo = '6295'").fetchone()[0]
    banco.execute("insert into mandato (pessoa_id, cargo, uf, inicio, coleta_id) values (%s, 'senador', 'MT', '2019-02-01', %s)",
                  (pid, base_votos.senadores))
    cid = _gravar(banco, senado.FONTE, "mandatos_6295", senado.parse_mandatos(_ler("senado_mandatos_6295.json")))
    with pytest.raises(ValueError, match=r"senador 6295 inicio 2019-02-01 codigos \['582', '592'\]"):
        load.carregar_senado_mandatos(banco, cid)
    assert banco.execute("select count(*) from mandato where pessoa_id = %s", (pid,)).fetchone()[0] == 1   # nada foi gravado


def test_codigo_de_mandato_renumerado_pela_fonte_insere_linha_nova_e_deixa_a_antiga(banco, tmp_raw, base_votos, congelar_data):
    """CUSTO CONHECIDO da 018: a idempotencia agora depende de o CodigoMandato ser ESTAVEL na fonte.

    Antes a chave era (pessoa, cargo, inicio) e troca de codigo era inofensiva. Agora codigo renumerado
    insere uma linha nova e a antiga fica, porque nenhuma carga apaga. Este teste so FIXA o comportamento
    medido, para ninguem supor que a recarga "corrige" o codigo: nao foi medido se a fonte renumera.
    """
    congelar_data(date(2030, 1, 1))
    d = json.loads(_ler("senado_mandatos_5672.json"))
    d["MandatoParlamentar"]["Parlamentar"]["Mandatos"]["Mandato"][0]["CodigoMandato"] = "9596"
    cid = _gravar(banco, senado.FONTE, "mandatos_5672", senado.parse_mandatos(json.dumps(d).encode()))
    load.carregar_senado_mandatos(banco, cid)
    pid = banco.execute("select pessoa_id from pessoa_identificador where sistema = 'senado' and id_externo = '5672'").fetchone()[0]
    assert banco.execute("select codigo_mandato from mandato where pessoa_id = %s order by 1", (pid,)).fetchall() == [("596",), ("9596",)]


def test_toda_funcao_de_carga_escreve_descartados():
    """Garantia de inventario: `base_votos` so exercita parte das cargas (TSE e detalhe do Senado ficam de fora).

    A conferencia segue UM nivel de indirecao desde a Tarefa 13, que trouxe quatro cargas de
    composicao delegando o upsert (e o `_registrar_descartados`) a `load._gravar_composicao`. Olhar so
    o corpo da propria funcao acusaria as quatro, que de fato escrevem a coluna; aceitar qualquer
    delegacao deixaria passar quem delega a helper que NAO escreve. Entao o texto procurado e o da
    funcao mais o das helpers privadas do modulo que ela chama, e a promessa continua a mesma.
    """
    import inspect
    cargas = [n for n in dir(load) if n.startswith("carregar_") and callable(getattr(load, n))]
    assert len(cargas) >= 23     # 17 antes da Tarefa 13, que acrescentou seis
    helpers = {n: inspect.getsource(getattr(load, n)) for n in dir(load)
               if n.startswith("_") and callable(getattr(load, n)) and not n.startswith("__")}
    sem = []
    for nome in cargas:
        fonte = inspect.getsource(getattr(load, nome))
        alcancado = fonte + "".join(texto for helper, texto in helpers.items() if helper + "(" in fonte)
        if "descartados" not in alcancado:
            sem.append(nome)
    assert sem == []


# ------------------------------------------------------------------ Rodada de correcao 3 (Ruling 99)

BLOCO_589 = "UNIÃO, PP, PSD, REPUBLICANOS, MDB, Federação PSDB CIDADANIA, PODE"
BLOCO_590 = "AVANTE, SOLIDARIEDADE, PRD"
# As nove bancadas de bloco MEDIDAS (2019, 2023 a 2026) e com qual dos dois blocos com recurso cada uma casa.
BANCADAS_E_BLOCO = [
    ("Bl UniPpPsd...", "589"), ("Bl AvanSolidPrd...", "590"),
    ("Bl PlFdrPtUniPp...", None), ("Bl PlFdrPTUniPp...", None), ("Bl PlUniPpPsd...", None),
    ("Bl MdbPsdRepPode", None), ("Bl MdbPsdRepPodePsc", None), ("Bl UniPpFdrPsdbCid...", None), ("Bloco Parlamentar", None),
]


@pytest.mark.parametrize("bancada, esperado", BANCADAS_E_BLOCO)
def test_abreviacao_casa_com_no_maximo_um_dos_blocos_com_recurso(bancada, esperado):
    casam = [b for b, nome in (("589", BLOCO_589), ("590", BLOCO_590)) if camara.abreviacao_casa_com_bloco(bancada, nome)]
    assert casam == ([esperado] if esperado else [])


def test_so_as_duas_bancadas_com_recurso_estao_fora_da_tabela_de_sem_composicao():
    sem = set(camara.BANCADAS_DE_BLOCO_SEM_COMPOSICAO)
    assert sem == {b for b, bloco in BANCADAS_E_BLOCO if bloco is None}


def test_parse_do_bloco_589_usa_a_lista_de_partidos_e_confere_com_o_nome():
    df = camara.parse_bloco(_ler("camara_bloco_589.json"), _ler("camara_bloco_589_partidos.json"))
    assert set(df["origem"]) == {"partidos"} and df.height == 8
    assert set(df["sigla"]) == {"UNIÃO", "PP", "PSD", "REPUBLICANOS", "MDB", "PSDB", "CIDADANIA", "PODE"}
    camara.validar_bloco(df, 589)


def test_parse_do_bloco_590_cai_para_o_nome_porque_a_lista_vem_vazia():
    """Medido: /blocos/590/partidos devolve `dados: []` de forma estavel; so o nome traz os membros."""
    assert json.loads(_ler("camara_bloco_590_partidos.json"))["dados"] == []
    df = camara.parse_bloco(_ler("camara_bloco_590.json"), _ler("camara_bloco_590_partidos.json"))
    assert set(df["origem"]) == {"nome"} and set(df["sigla"]) == {"AVANTE", "SOLIDARIEDADE", "PRD"}
    camara.validar_bloco(df, 590)


def test_bloco_cujo_nome_e_lista_divergem_e_recusado():
    partidos = json.loads(_ler("camara_bloco_589_partidos.json"))
    partidos["dados"] = partidos["dados"][:-1]
    with pytest.raises(ValueError, match="divergem"):
        camara.parse_bloco(_ler("camara_bloco_589.json"), json.dumps(partidos).encode())


def test_bloco_com_menos_de_dois_partidos_ou_de_outro_id_e_recusado():
    um = {"dados": {"id": "589", "nome": "PP", "idLegislatura": "57", "federacao": False}}
    df = camara.parse_bloco(json.dumps(um).encode(), b'{"dados": []}')
    with pytest.raises(ValueError, match="implausivel"):
        camara.validar_bloco(df, 589)
    df = camara.parse_bloco(_ler("camara_bloco_590.json"), _ler("camara_bloco_590_partidos.json"))
    with pytest.raises(ValueError, match="nao e o bloco 589"):
        camara.validar_bloco(df, 589)
    with pytest.raises(ValueError, match="envelope"):
        camara.parse_bloco(b'{"x": 1}', b'{"dados": []}')


def test_coletar_bloco_grava_o_bruto_e_so_aceita_id_curado(banco, tmp_raw, servidor_falso, monkeypatch):
    servidor_falso.responder("/blocos/589", corpo=_ler("camara_bloco_589.json"))
    servidor_falso.responder("/blocos/589/partidos", corpo=_ler("camara_bloco_589_partidos.json"))
    monkeypatch.setattr(camara, "URL_BLOCOS", servidor_falso.url("/blocos"))
    with Cliente("camara_api") as cliente:
        cid = camara.coletar_bloco(banco, cliente, 589)
        with pytest.raises(ValueError, match="BLOCOS_COM_RECURSO"):
            camara.coletar_bloco(banco, cliente, 591)
    assert banco.execute("select fonte, recurso, registros, status from coleta where id = %s", (cid,)).fetchone() == (
        "camara_api", "bloco_589", 8, "ok")
    assert servidor_falso.chamadas("/blocos/591") == 0
    assert set(camara.BLOCOS_COM_RECURSO) == {589, 590}


def test_orientacao_de_bloco_so_se_aplica_ao_membro_com_recurso(banco, base_votos):
    assert banco.execute("select bancada, bloco_id, motivo from bancada_bloco").fetchall() == [("Bl UniPpPsd...", "589", None)]
    origens = dict(banco.execute("select origem, count(*) from vw_voto_orientacao group by 1").fetchall())
    assert origens["bloco"] == 9
    # Ruling 100: so os partidos que "Bl UniPpPsd..." NOMEIA (UNIÃO, PP, PSD) recebem a orientacao do bloco
    nomeados = {r[0] for r in banco.execute("select sigla from bancada_bloco_membro where bancada = 'Bl UniPpPsd...'")}
    assert nomeados == {"UNIÃO", "PP", "PSD"}
    partidos = {r[0] for r in banco.execute(
        "select v.partido from vw_voto_orientacao o join voto v on v.id = o.voto_id where o.origem = 'bloco'")}
    assert partidos == nomeados
    assert banco.execute("select count(*) from vw_voto_orientacao where origem = 'bloco' and voto <> orientacao").fetchone()[0] == 2


def test_cobertura_com_bloco_sobe_e_o_que_falta_aparece_com_nome_e_motivo(banco, base_votos):
    votos_validos, com_orientacao = banco.execute("select votos_validos, votos_com_orientacao_definida from vw_infidelidade_cobertura").fetchone()
    assert (votos_validos, com_orientacao) == (124, 82)
    # uma bancada de bloco SEM recurso (medida em 2025) numa votacao nominal: fica de fora, com nome e motivo
    _define_orientacao(banco, "2494565-41", "Bl PlUniPpPsd...", "Sim")
    banco.execute("insert into bancada_bloco (bancada, bloco_id, motivo, coleta_id) values "
                  "('Bl PlUniPpPsd...', null, %s, %s)", (camara.BANCADAS_DE_BLOCO_SEM_COMPOSICAO["Bl PlUniPpPsd..."], base_votos.orientacoes))
    linhas = banco.execute("select bancada, motivo, votacoes, votos_sem_orientacao_nessas_votacoes "
                           "from vw_infidelidade_bloco_sem_composicao").fetchall()
    assert len(linhas) == 1      # so a sem composicao: "Bl UniPpPsd..." tem bloco e NAO aparece aqui
    linha = linhas[0]
    assert linha[0] == "Bl PlUniPpPsd..." and "sem recurso" in linha[1] and linha[2] == 1
    assert linha[3] > 0     # votos da votacao que nenhuma orientacao aplicada alcanca: o limite superior do que o bloco esconde


def test_bancada_de_bloco_nova_sem_recurso_e_fora_da_tabela_falha_alto(banco, tmp_raw, base_votos, congelar_data):
    congelar_data(date(2030, 1, 1))
    df = camara.parse_csv(_ler("camara_orientacoes_amostra.csv")).with_columns(
        siglaBancada=pl.when(pl.col("siglaBancada") == "Bl UniPpPsd...").then(pl.lit("Bl OutraCoisa...")).otherwise(pl.col("siglaBancada")))
    cid = _gravar(banco, camara.FONTE, camara.recurso_orientacoes(2025), df)
    with pytest.raises(ValueError, match="Bl OutraCoisa"):
        load.carregar_orientacoes(banco, cid)


def test_bancada_que_casa_com_dois_blocos_falha_em_vez_de_escolher(banco, tmp_raw, base_votos, congelar_data):
    congelar_data(date(2030, 1, 1))
    banco.execute("insert into bloco_partido (bloco_id, legislatura, bloco_nome, sigla, origem, coleta_id) values "
                  "('999', 57, 'UNIÃO, PP, PSD, MDB', 'MDB', 'nome', %s), ('999', 57, 'UNIÃO, PP, PSD, MDB', 'PP', 'nome', %s)",
                  (base_votos.blocos[0], base_votos.blocos[0]))
    cid = _gravar(banco, camara.FONTE, camara.recurso_orientacoes(2025), camara.parse_csv(_ler("camara_orientacoes_amostra.csv")))
    with pytest.raises(ValueError, match=r"mais de um bloco.*589.*999"):
        load.carregar_orientacoes(banco, cid)


def test_bancada_da_tabela_de_sem_composicao_que_passa_a_casar_com_recurso_falha(banco, tmp_raw, base_votos, congelar_data, monkeypatch):
    congelar_data(date(2030, 1, 1))
    monkeypatch.setitem(camara.BANCADAS_DE_BLOCO_SEM_COMPOSICAO, "Bl UniPpPsd...", "teste")
    cid = _gravar(banco, camara.FONTE, camara.recurso_orientacoes(2025), camara.parse_csv(_ler("camara_orientacoes_amostra.csv")))
    with pytest.raises(ValueError, match="esta em BANCADAS_DE_BLOCO_SEM_COMPOSICAO"):
        load.carregar_orientacoes(banco, cid)


def test_membro_do_bloco_com_linha_propria_na_mesma_votacao_contradiz_a_composicao(banco, tmp_raw, base_votos, congelar_data):
    """A API publica a composicao de HOJE; se o PP tem linha propria na votacao em que o bloco orientou, ele nao estava nele."""
    congelar_data(date(2030, 1, 1))
    df = camara.parse_csv(_ler("camara_orientacoes_amostra.csv"))
    linha = df.filter(pl.col("siglaBancada") == "Bl UniPpPsd...").with_columns(siglaBancada=pl.lit("PP"), orientacao=pl.lit("Não"))
    cid = _gravar(banco, camara.FONTE, camara.recurso_orientacoes(2025), pl.concat([df, linha]))
    with pytest.raises(ValueError, match=r"votacao 2524984-33 bloco Bl UniPpPsd... membro PP"):
        load.carregar_orientacoes(banco, cid)
    assert banco.execute("select count(*) from orientacao where bancada = 'PP' and votacao_id = "
                         "(select id from votacao where id_externo = '2524984-33')").fetchone()[0] == 0


def test_membro_do_bloco_em_federacao_na_mesma_votacao_tambem_contradiz(banco, tmp_raw, base_votos, congelar_data):
    congelar_data(date(2030, 1, 1))
    df = camara.parse_csv(_ler("camara_orientacoes_amostra.csv"))
    linha = df.filter(pl.col("siglaBancada") == "Bl UniPpPsd...").with_columns(siglaBancada=pl.lit("Fdr PP-PSD"))
    cid = _gravar(banco, camara.FONTE, camara.recurso_orientacoes(2025), pl.concat([df, linha]))
    with pytest.raises(ValueError, match="membro PP"):
        load.carregar_orientacoes(banco, cid)


def test_carregar_bloco_e_idempotente_e_registra_a_origem(banco, base_votos):
    assert load.carregar_bloco(banco, base_votos.blocos[1]) == 3
    assert banco.execute("select count(*) from bloco_partido").fetchone()[0] == 11
    assert banco.execute("select origem, count(*) from bloco_partido group by 1 order by 1").fetchall() == [("nome", 3), ("partidos", 8)]
    assert _descartados(banco, base_votos.blocos[0]) == 0


@pytest.mark.parametrize("bancada, casa", [
    ("Bl UniPp...", True),          # truncada: menos membros que o bloco
    ("Bl UniPpPsdRep...", True),
    ("Bl UPpPsd...", False),        # prefixo de uma letra nao identifica o membro
    ("Bl UniPsd...", False),        # pular o PP: o nome e uma sequencia, nao um subconjunto
    ("Bl PpUniPsd...", False),      # fora da ordem do nome
    ("Bl UnxPpPsd...", False),      # nao e prefixo de UNIÃO
    ("Bl UniPpPsdRepMdbFedPsdbCidPodeXyz", False),   # sobra texto depois do ultimo membro
])
def test_o_casamento_da_abreviacao_e_sequencia_de_prefixos_na_ordem_do_nome(bancada, casa):
    assert camara.abreviacao_casa_com_bloco(bancada, BLOCO_589) is casa


def test_a_view_prefere_a_orientacao_do_proprio_partido_a_do_bloco_mesmo_se_as_duas_existirem(banco, base_votos):
    """A guarda da carga impede as duas na mesma votacao; a view nao pode depender so disso (linha inserida por fora)."""
    _define_orientacao(banco, "2524984-33", "PP", "Não")           # direto no banco, sem a carga
    linha = banco.execute(
        "select o.origem, o.orientacao from vw_voto_orientacao o join voto v on v.id = o.voto_id join votacao vo on vo.id = v.votacao_id "
        "where vo.id_externo = '2524984-33' and v.partido = 'PP' order by v.id limit 1").fetchone()
    assert linha == ("partido", "Não")


# ---- Ruling 100: so entra o partido que o artefato datado nomeia

def test_partido_que_so_a_composicao_de_hoje_lista_nao_recebe_a_orientacao_do_bloco(banco, base_votos):
    """REPUBLICANOS, MDB, PSDB, CIDADANIA e PODE estao em /blocos/589 hoje, mas "Bl UniPpPsd..." nao os nomeia."""
    extras = ("REPUBLICANOS", "MDB", "PSDB", "CIDADANIA", "PODE")
    assert banco.execute(
        "select count(*) from vw_voto_orientacao o join voto v on v.id = o.voto_id where o.origem = 'bloco' and v.partido = any(%s)",
        (list(extras),)).fetchone()[0] == 0
    # e o que ficou de fora aparece com numero e razao, nao some
    linhas = dict((s, v) for s, v in banco.execute(
        "select sigla, votos from vw_infidelidade_bloco_sem_evidencia_datada where bancada = 'Bl UniPpPsd...'").fetchall())
    assert linhas == {"CIDADANIA": 3, "MDB": 4, "PODE": 3, "PSDB": 3, "REPUBLICANOS": 4}
    motivo = banco.execute("select distinct motivo from vw_infidelidade_bloco_sem_evidencia_datada").fetchone()[0]
    assert "hoje" in motivo and "sem evidencia de pertencimento na data" in motivo


def test_a_evidencia_e_o_nome_do_arquivo_daquele_ano_nao_a_composicao_do_recurso(banco, tmp_raw, base_votos, congelar_data):
    """Se o nome do ano nomeia so UNIÃO e PP ("Bl UniPp..."), o PSD sai, embora o recurso o liste."""
    congelar_data(date(2030, 1, 1))
    df = camara.parse_csv(_ler("camara_orientacoes_amostra.csv")).with_columns(
        siglaBancada=pl.when(pl.col("siglaBancada") == "Bl UniPpPsd...").then(pl.lit("Bl UniPp...")).otherwise(pl.col("siglaBancada")))
    cid = _gravar(banco, camara.FONTE, camara.recurso_orientacoes(2025), df)
    banco.execute("delete from orientacao")
    load.carregar_orientacoes(banco, cid)
    assert {r[0] for r in banco.execute("select sigla from bancada_bloco_membro where bancada = 'Bl UniPp...'")} == {"UNIÃO", "PP"}
    assert banco.execute("select count(*) from vw_voto_orientacao o join voto v on v.id = o.voto_id "
                         "where o.origem = 'bloco' and v.partido = 'PSD'").fetchone()[0] == 0


def test_o_bloco_590_e_atestado_pelos_tres_prefixos_do_arquivo_e_nao_pela_lista_que_vem_vazia(banco, base_votos):
    # "Bl AvanSolidPrd..." nomeia AVANTE, SOLIDARIEDADE e PRD; o nome da API so confirma
    assert camara.membros_nomeados("Bl AvanSolidPrd...", BLOCO_590) == ["AVANTE", "SOLIDARIEDADE", "PRD"]
    assert camara.membros_nomeados("Bl UniPpPsd...", BLOCO_589) == ["UNIÃO", "PP", "PSD"]
    assert camara.membros_nomeados("Bl UniPp...", BLOCO_589) == ["UNIÃO", "PP"]


def test_leitura_ambigua_da_abreviacao_falha_em_vez_de_escolher():
    # "Abcd" e o ABCD inteiro (1 membro) ou o prefixo "ab" de ABCD mais o prefixo "cd" de CDX (2 membros)
    assert camara._quantidades_de_membros_nomeados("Bl Abcd", "ABCD, CDX") == {1, 2}
    with pytest.raises(ValueError, match=r"quantidades diferentes de membros \(\[1, 2\]\)"):
        camara.membros_nomeados("Bl Abcd", "ABCD, CDX")


def _sem_evidencia(banco):
    return dict(banco.execute("select sigla, votos from vw_infidelidade_bloco_sem_evidencia_datada "
                              "where bancada = 'Bl UniPpPsd...'").fetchall())


def test_a_view_dos_sem_evidencia_nao_lista_partido_nomeado_mesmo_sem_orientacao_aplicada(banco, base_votos):
    """Bloco Liberado: os nomeados ficam sem orientacao, mas tem evidencia de pertencer; nao entram na lista dos sem evidencia."""
    _define_orientacao(banco, "2524984-33", "Bl UniPpPsd...", "Liberado")
    assert set(_sem_evidencia(banco)) == {"CIDADANIA", "MDB", "PODE", "PSDB", "REPUBLICANOS"}


def test_a_view_dos_sem_evidencia_nao_conta_voto_que_ja_tem_orientacao_do_proprio_partido(banco, base_votos):
    _define_orientacao(banco, "2524984-33", "MDB", "Sim")
    assert "MDB" not in _sem_evidencia(banco)


def test_partido_so_da_composicao_de_hoje_com_linha_propria_na_votacao_nao_contradiz_nada(banco, tmp_raw, base_votos, congelar_data):
    """A guarda e sobre quem o artefato datado NOMEIA. O MDB so esta na lista de hoje: linha propria dele nao e contradicao."""
    congelar_data(date(2030, 1, 1))
    df = camara.parse_csv(_ler("camara_orientacoes_amostra.csv"))
    linha = df.filter(pl.col("siglaBancada") == "Bl UniPpPsd...").with_columns(siglaBancada=pl.lit("MDB"), orientacao=pl.lit("Não"))
    cid = _gravar(banco, camara.FONTE, camara.recurso_orientacoes(2025), pl.concat([df, linha]))
    load.carregar_orientacoes(banco, cid)
