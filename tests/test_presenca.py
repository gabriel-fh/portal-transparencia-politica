"""Tarefa 10: eventos e presenca de deputado.

As fixtures sao fatias de dados REAIS medidos em 2026-11-05: 50 eventos de 2025, 1134 linhas de presenca (dos
120 deputados que votam nas fixtures da Tarefa 9, de 3 ex-deputados que a fonte lista como presentes, e de 2
eventos que o arquivo de eventos nao traz) e o cadastro desses deputados.

A fonte lista SO os presentes. Por isso nao ha teste de "faltou": nao existe denominador na fonte (ver a view).
"""
import socket
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest
from psycopg.rows import dict_row

from portal import db, raw
from portal.http import Cliente, FonteIndisponivel
from portal.pipeline import load
from portal.sources import camara

FIXTURES = Path(__file__).resolve().parent / "fixtures"

# Medido nas fixtures (a conta e refeita no teste por outro caminho, polars sobre o CSV).
EVENTOS_NA_FIXTURE = 50
PRESENCAS_NA_FIXTURE = 1134
PRESENCAS_SEM_EVENTO = 2            # evento que eventos-2025.csv nao traz
PRESENCAS_DE_CONVIDADO = 10         # Mauro Benevides, Zenaide Maia e Luciana Genro: sem mandato em 2025
CONVIDADOS = ("73588", "178949", "74397")
# Presenca em evento cancelado: a fonte as lista (116 linhas em 2025 inteiro) e a view nao as conta
PRESENCAS_EM_EVENTO_CANCELADO = 18


@pytest.fixture
def banco(conn, sql_dir):
    db.migrate(conn, sql_dir)
    return conn


def _ler(nome: str) -> bytes:
    return (FIXTURES / nome).read_bytes()


def _gravar(conn, fonte, recurso, df):
    return raw.gravar(conn, fonte, recurso, "http://fixture", df)


@pytest.fixture
def base_deputados(banco, tmp_raw):
    """Pessoas e mandatos da legislatura 57, sem nenhum evento."""
    ids = SimpleNamespace()
    ids.deputados = _gravar(banco, camara.FONTE, camara.RECURSO, camara.parse_deputados(_ler("camara_deputados_presenca.csv")))
    load.carregar_camara_deputados(banco, ids.deputados)
    ids.legislaturas = _gravar(banco, camara.FONTE, camara.RECURSO_LEGISLATURAS, camara.parse_csv(_ler("camara_legislaturas.csv")))
    ids.lista_leg57 = _gravar(banco, camara.FONTE_API, camara.recurso_deputados_legislatura(57),
                              camara.parse_deputados_legislatura(_ler("camara_deputados_leg57.json")))
    load.carregar_camara_mandatos(banco, ids.lista_leg57, ids.legislaturas)
    return ids


@pytest.fixture
def base_eventos(banco, base_deputados):
    ids = base_deputados
    ids.eventos = _gravar(banco, camara.FONTE, camara.recurso_eventos(2025), camara.parse_csv(_ler("camara_eventos_amostra.csv")))
    load.carregar_eventos(banco, ids.eventos)
    ids.presenca = _gravar(banco, camara.FONTE, camara.recurso_presenca(2025), camara.parse_csv(_ler("camara_presenca_amostra.csv")))
    return ids


@pytest.fixture
def base_presenca(banco, base_eventos):
    load.carregar_presenca(banco, base_eventos.presenca)
    return base_eventos


def _pessoa(conn, id_camara) -> int:
    return conn.execute("select pessoa_id from pessoa_identificador where sistema = 'camara' and id_externo = %s",
                        (str(id_camara),)).fetchone()[0]


def _descartados(conn, coleta_id):
    return conn.execute("select descartados from coleta where id = %s", (coleta_id,)).fetchone()[0]


def _csv(nome):
    return camara.parse_csv(_ler(nome))


# ------------------------------------------------------------------ o teste do plano, adaptado

def test_separa_deliberativo_de_nao_deliberativo(banco, base_presenca):
    """O plano pedia `deliberativos_total`; sem denominador na fonte, a view traz a presenca registrada."""
    pessoa = _pessoa(banco, 160512)   # 13 presencas deliberativas e 3 nao deliberativas: assimetrico de proposito
    with banco.cursor(row_factory=dict_row) as c:
        c.execute("select * from vw_presenca where pessoa_id = %s", (pessoa,))
        v = c.fetchone()
    assert v["deliberativos_presente"] > 0 and v["outros_presente"] > 0
    assert v["deliberativos_presente"] + v["outros_presente"] == v["eventos_presente"]
    assert (v["deliberativos_presente"], v["outros_presente"]) == (13, 3)


DELIBERATIVOS = ["Sessão Deliberativa", "Reunião Deliberativa", "Audiência Pública e Deliberação"]


def test_a_view_de_todos_confere_com_o_csv_cru(banco, base_presenca):
    """A mesma conta, por outro caminho (polars sobre o CSV), para TODA pessoa: pega deliberativo e outros trocados."""
    ev = _csv("camara_eventos_amostra.csv").filter(pl.col("situacao") != "Cancelada")
    pr = _csv("camara_presenca_amostra.csv").join(ev, left_on="idEvento", right_on="id").filter(
        ~pl.col("idDeputado").is_in(CONVIDADOS))
    esperado = {r["idDeputado"]: (r["d"], r["o"]) for r in pr.with_columns(
        d=pl.col("descricaoTipo").is_in(DELIBERATIVOS)).group_by("idDeputado").agg(
        pl.col("d").sum().alias("d"), (~pl.col("d")).sum().alias("o")).iter_rows(named=True)}
    obtido = {i: (d, o) for i, d, o in banco.execute(
        "select i.id_externo, v.deliberativos_presente, v.outros_presente from vw_presenca v "
        "join pessoa_identificador i on i.pessoa_id = v.pessoa_id and i.sistema = 'camara'")}
    assert obtido == esperado and len(esperado) > 100
    assert any(d != o for d, o in esperado.values())


def test_a_view_nao_promete_denominador(banco, base_presenca):
    """Sem `_total`: a fonte nao publica quem faltou, e um total inventado viraria "faltou X%" de gente nomeada."""
    colunas = {r[0] for r in banco.execute(
        "select column_name from information_schema.columns where table_name = 'vw_presenca'")}
    assert colunas == {"pessoa_id", "deliberativos_presente", "outros_presente", "eventos_presente"}


def test_a_view_nao_conta_presenca_em_evento_cancelado(banco, base_presenca):
    gravadas_em_cancelado = banco.execute(
        "select count(*) from presenca p join evento e on e.id = p.evento_id where e.cancelado").fetchone()[0]
    assert gravadas_em_cancelado == PRESENCAS_EM_EVENTO_CANCELADO   # sem isto o filtro da view nao teria o que filtrar
    total_view = banco.execute("select sum(eventos_presente) from vw_presenca").fetchone()[0]
    total_gravado = banco.execute("select count(*) from presenca").fetchone()[0]
    assert total_view == total_gravado - gravadas_em_cancelado


# ------------------------------------------------------------------ eventos

def test_eventos_gravados_e_deliberativo_sai_do_tipo(banco, base_deputados):
    n = load.carregar_eventos(banco, _preparar_eventos(banco, base_deputados))
    assert n == EVENTOS_NA_FIXTURE
    por_tipo = dict(banco.execute("select tipo, bool_and(deliberativo) from evento group by 1").fetchall())
    assert por_tipo["Sessão Deliberativa"] is True and por_tipo["Reunião Deliberativa"] is True
    assert por_tipo["Audiência Pública e Deliberação"] is True
    assert por_tipo["Sessão Não Deliberativa Solene"] is False      # "Deliberativa" no nome e NAO deliberativo
    assert por_tipo["Audiência Pública"] is False and por_tipo["Teste do Painel Eletrônico"] is False
    # o tipo e deliberativo ou nao, nunca os dois no mesmo tipo
    assert banco.execute("select count(*) from (select tipo from evento group by 1 having count(distinct deliberativo) > 1) x"
                         ).fetchone()[0] == 0
    cancelados = banco.execute("select count(*) filter (where cancelado), count(*) filter (where situacao = 'Cancelada') "
                               "from evento").fetchone()
    assert cancelados[0] == cancelados[1] > 0


def test_evento_gravado_e_igual_ao_da_fonte_campo_a_campo(banco, base_deputados):
    load.carregar_eventos(banco, _preparar_eventos(banco, base_deputados))
    gravado = {r[0]: r[1:] for r in banco.execute(
        "select id_externo, data::text, to_char(data_hora, 'YYYY-MM-DD\"T\"HH24:MI:SS'), tipo, situacao, descricao from evento")}
    fonte = {r["id"]: (r["dataHoraInicio"][:10], r["dataHoraInicio"], r["descricaoTipo"], r["situacao"], r["descricao"] or None)
             for r in _csv("camara_eventos_amostra.csv").iter_rows(named=True)}
    assert gravado == fonte and len(gravado) == EVENTOS_NA_FIXTURE


def _preparar_eventos(banco, base):
    return _gravar(banco, camara.FONTE, camara.recurso_eventos(2025), _csv("camara_eventos_amostra.csv"))


def test_tipo_de_evento_novo_falha_alto_e_nada_e_gravado(banco, base_deputados):
    df = _csv("camara_eventos_amostra.csv").with_columns(
        descricaoTipo=pl.when(pl.col("id") == pl.col("id").first()).then(pl.lit("Tipo Que Nao Existe"))
        .otherwise(pl.col("descricaoTipo")))
    cid = _gravar(banco, camara.FONTE, camara.recurso_eventos(2025), df)
    with pytest.raises(ValueError, match="tipo de evento fora do vocabulario.*Tipo Que Nao Existe"):
        load.carregar_eventos(banco, cid)
    assert banco.execute("select count(*) from evento").fetchone()[0] == 0


def test_tabela_de_tipos_e_a_referencia_da_fonte():
    """40 nomes distintos medidos em /referencias/eventos/codTipoEvento, 5 deliberativos."""
    assert len(camara.TIPOS_DE_EVENTO) == 40
    assert sorted(t for t, d in camara.TIPOS_DE_EVENTO.items() if d) == sorted([
        "Sessão Deliberativa", "Reunião Deliberativa", "Audiência Pública e Deliberação",
        "Tomada de Depoimento e Deliberação", "Tom. Depoimento, Aud. Pública e Delib."])


def test_carregar_eventos_e_idempotente(banco, base_deputados):
    cid = _preparar_eventos(banco, base_deputados)
    load.carregar_eventos(banco, cid)
    load.carregar_eventos(banco, cid)
    assert banco.execute("select count(*) from evento").fetchone()[0] == EVENTOS_NA_FIXTURE
    assert _descartados(banco, cid) == 0


# ------------------------------------------------------------------ presenca

def test_presenca_gravada_conta_e_descartados(banco, base_eventos):
    n = load.carregar_presenca(banco, base_eventos.presenca)
    descartadas = PRESENCAS_SEM_EVENTO + PRESENCAS_DE_CONVIDADO
    assert n == PRESENCAS_NA_FIXTURE - descartadas
    assert banco.execute("select count(*) from presenca").fetchone()[0] == n
    assert _descartados(banco, base_eventos.presenca) == descartadas


def test_ex_deputado_convidado_nao_vira_presenca_de_deputado(banco, base_presenca):
    for id_camara in CONVIDADOS:
        assert banco.execute("select count(*) from presenca where pessoa_id = %s", (_pessoa(banco, id_camara),)
                             ).fetchone()[0] == 0
    # e eles estao no arquivo: sem isto o teste nao provaria nada
    assert _csv("camara_presenca_amostra.csv").filter(pl.col("idDeputado").is_in(CONVIDADOS)).height == PRESENCAS_DE_CONVIDADO


def test_presenca_em_evento_que_o_arquivo_de_eventos_nao_traz_e_descartada(banco, base_presenca):
    orfas = _csv("camara_presenca_amostra.csv").filter(
        ~pl.col("idEvento").is_in(_csv("camara_eventos_amostra.csv")["id"].implode()))
    assert orfas.height == PRESENCAS_SEM_EVENTO
    # nenhum evento foi inventado para abrigar a presenca
    assert banco.execute("select count(*) from evento where id_externo = any(%s)", (orfas["idEvento"].to_list(),)).fetchone()[0] == 0


def test_todo_deputado_gravado_tem_mandato_na_data_do_evento(banco, base_presenca):
    """A mesma pergunta da pos-condicao, escrita de novo aqui, e depois de haver linhas (senao seria verdade vazia)."""
    assert banco.execute("select count(*) from presenca").fetchone()[0] > 1000
    assert banco.execute(
        "select count(*) from presenca pr join evento e on e.id = pr.evento_id where not exists ("
        "select 1 from mandato m where m.pessoa_id = pr.pessoa_id and m.cargo = 'deputado_federal' "
        "and e.data between m.inicio and coalesce(m.fim, '9999-12-31'))").fetchone()[0] == 0


def test_pos_condicao_pega_presenca_sem_mandato_que_o_filtro_deixou_passar(banco, base_eventos, monkeypatch):
    """Desarma o filtro do insert: sem a pos-condicao, os 10 convidados seriam gravados em silencio."""
    monkeypatch.setattr(load, "PRESENCA_COM_MANDATO", "true")
    with pytest.raises(ValueError, match=r"10 presenca\(s\) gravada\(s\) sem mandato de deputado federal"):
        load.carregar_presenca(banco, base_eventos.presenca)
    assert banco.execute("select count(*) from presenca").fetchone()[0] == 0
    assert _descartados(banco, base_eventos.presenca) is None      # a transacao inteira foi desfeita


def test_pos_condicao_nomeia_a_pessoa_e_o_evento(banco, base_eventos, monkeypatch):
    monkeypatch.setattr(load, "PRESENCA_COM_MANDATO", "true")
    with pytest.raises(ValueError) as erro:
        load.carregar_presenca(banco, base_eventos.presenca)
    assert f"pessoa {_pessoa(banco, '73588')}" in str(erro.value) and "em 2025-" in str(erro.value)


def test_evento_em_data_sem_legislatura_carregada_falha_alto(banco, base_eventos):
    """Sem a legislatura, "sem mandato" nao diz se e convidado: descartar apagaria deputado de verdade."""
    banco.execute("delete from mandato")
    with pytest.raises(ValueError, match="nenhuma legislatura carregada cobre"):
        load.carregar_presenca(banco, base_eventos.presenca)
    assert banco.execute("select count(*) from presenca").fetchone()[0] == 0


def test_legislatura_que_nao_cobre_a_data_falha_alto_mesmo_com_mandatos_carregados(banco, base_eventos):
    """O que conta e cobrir a DATA do evento: mandatos que acabaram antes nao servem de cobertura."""
    banco.execute("update mandato set fim = '2024-12-31'")
    with pytest.raises(ValueError, match="nenhuma legislatura carregada cobre"):
        load.carregar_presenca(banco, base_eventos.presenca)


def test_so_mandato_de_deputado_conta_como_legislatura_carregada(banco, base_eventos):
    banco.execute("update mandato set cargo = 'senador'")
    with pytest.raises(ValueError, match="nenhuma legislatura carregada cobre"):
        load.carregar_presenca(banco, base_eventos.presenca)


@pytest.mark.parametrize("coluna", ["idEvento", "idDeputado"])
def test_presenca_sem_id_falha_alto_e_nao_vira_descarte(banco, base_deputados, coluna):
    """Linha sem idEvento viraria "evento ausente" e sumiria em silencio: tem de falhar antes."""
    load.carregar_eventos(banco, _preparar_eventos(banco, base_deputados))
    df = _csv("camara_presenca_amostra.csv").head(3).with_columns(pl.lit("").alias(coluna))
    cid = _gravar(banco, camara.FONTE, camara.recurso_presenca(2025), df)
    with pytest.raises(ValueError, match="presenca sem idEvento ou sem idDeputado"):
        load.carregar_presenca(banco, cid)


def test_deputado_sem_pessoa_carregada_falha_alto(banco, base_deputados):
    cid_ev = _preparar_eventos(banco, base_deputados)
    load.carregar_eventos(banco, cid_ev)
    df = _csv("camara_presenca_amostra.csv")
    ev = df.filter(pl.col("idEvento").is_in(_csv("camara_eventos_amostra.csv")["id"].implode())).head(1)
    df = pl.concat([ev, ev.with_columns(idDeputado=pl.lit("999999999"))])
    cid = _gravar(banco, camara.FONTE, camara.recurso_presenca(2025), df)
    with pytest.raises(ValueError, match=r"presenca de deputado sem pessoa carregada \(camara: 999999999"):
        load.carregar_presenca(banco, cid)


def test_carregar_presenca_e_idempotente(banco, base_presenca):
    antes = banco.execute("select count(*) from presenca").fetchone()[0]
    n = load.carregar_presenca(banco, base_presenca.presenca)
    assert banco.execute("select count(*) from presenca").fetchone()[0] == antes
    # a recarga devolve as mesmas gravadas e os mesmos descartados: o que ja existe e ATUALIZADO, nao ignorado
    assert n == antes and _descartados(banco, base_presenca.presenca) == PRESENCAS_SEM_EVENTO + PRESENCAS_DE_CONVIDADO


def _presencas_de(conn, id_camara) -> int:
    return conn.execute("select count(*) from presenca where pessoa_id = %s", (_pessoa(conn, id_camara),)).fetchone()[0]


def test_mandato_encerrado_antes_do_evento_nao_da_presenca(banco, base_eventos):
    """O mandato tem de valer NA DATA do evento: quem so teve mandato antes e convidado, como os tres do arquivo."""
    banco.execute("update mandato set fim = '2025-01-31' where pessoa_id = %s", (_pessoa(banco, 160518),))
    n = load.carregar_presenca(banco, base_eventos.presenca)
    assert _presencas_de(banco, 160518) == 0
    assert _presencas_de(banco, 160598) > 0
    perdidas = _csv("camara_presenca_amostra.csv").filter(pl.col("idDeputado") == "160518").height
    assert perdidas == 18 and n == PRESENCAS_NA_FIXTURE - PRESENCAS_SEM_EVENTO - PRESENCAS_DE_CONVIDADO - perdidas


def test_mandato_que_so_comeca_depois_do_evento_nao_da_presenca(banco, base_eventos):
    banco.execute("update mandato set inicio = '2025-12-31' where pessoa_id = %s", (_pessoa(banco, 160518),))
    load.carregar_presenca(banco, base_eventos.presenca)
    assert _presencas_de(banco, 160518) == 0


def test_mandato_de_senador_nao_da_presenca_de_deputado(banco, base_eventos):
    banco.execute("update mandato set cargo = 'senador' where pessoa_id = %s", (_pessoa(banco, 160518),))
    load.carregar_presenca(banco, base_eventos.presenca)
    assert _presencas_de(banco, 160518) == 0


def test_evento_nao_carregado_nao_deixa_presenca_passar(banco, base_deputados):
    cid = _gravar(banco, camara.FONTE, camara.recurso_presenca(2025), _csv("camara_presenca_amostra.csv"))
    load.carregar_presenca(banco, cid)       # nenhum evento carregado: tudo e "sem evento", nada e gravado
    assert banco.execute("select count(*) from presenca").fetchone()[0] == 0
    assert _descartados(banco, cid) == PRESENCAS_NA_FIXTURE


def test_o_banco_recusa_presenca_repetida(banco, base_presenca):
    linha = banco.execute("select evento_id, pessoa_id, coleta_id from presenca limit 1").fetchone()
    import psycopg
    with pytest.raises(psycopg.errors.UniqueViolation):
        with banco.transaction():
            banco.execute("insert into presenca (evento_id, pessoa_id, coleta_id) values (%s, %s, %s)", linha)


def test_a_carga_nao_faz_chamada_de_rede(banco, base_eventos, bloquear_rede):
    with pytest.raises(RuntimeError, match="rede bloqueada"):
        socket.socket()          # a fixture esta ativa: sem isto o teste abaixo passaria sem exercitar nada
    load.carregar_presenca(banco, base_eventos.presenca)
    assert banco.execute("select count(*) from presenca").fetchone()[0] > 0


@pytest.mark.parametrize("carga", [load.carregar_eventos, load.carregar_presenca])
def test_carga_recusa_coleta_de_outro_recurso(banco, base_deputados, carga):
    cid = _gravar(banco, camara.FONTE, camara.recurso_votos(2025), _csv("camara_votos_amostra.csv"))
    with pytest.raises(LookupError):
        carga(banco, cid)


# ------------------------------------------------------------------ coleta e validacao

@pytest.mark.parametrize("coletar,url_modelo,recurso", [
    (camara.coletar_eventos, "URL_EVENTOS", camara.recurso_eventos),
    (camara.coletar_presenca, "URL_PRESENCA", camara.recurso_presenca),
])
def test_coletar_grava_o_bruto_e_a_coleta(banco, tmp_raw, servidor_falso, monkeypatch, coletar, url_modelo, recurso):
    nome = {"URL_EVENTOS": "camara_eventos_amostra.csv", "URL_PRESENCA": "camara_presenca_amostra.csv"}[url_modelo]
    servidor_falso.responder("/x-2025.csv", tipo=camara.TIPO_CSV, corpo=_ler(nome))
    monkeypatch.setattr(camara, url_modelo, servidor_falso.url("/x-{ano}.csv"))
    with Cliente("camara_arquivos") as cliente:
        cid = coletar(banco, cliente, 2025, minimo_linhas=10)
    assert banco.execute("select recurso, status from coleta where id = %s", (cid,)).fetchone() == (recurso(2025), "ok")


def test_coletar_presenca_recusa_volume_implausivel_no_piso_de_producao(banco, tmp_raw, servidor_falso, monkeypatch):
    servidor_falso.responder("/x-2025.csv", tipo=camara.TIPO_CSV, corpo=_ler("camara_presenca_amostra.csv"))
    monkeypatch.setattr(camara, "URL_PRESENCA", servidor_falso.url("/x-{ano}.csv"))
    with Cliente("camara_arquivos") as cliente, pytest.raises(ValueError, match="implausivel"):
        camara.coletar_presenca(banco, cliente, 2025)    # piso padrao: 1134 linhas nao passam
    assert banco.execute("select count(*) from coleta where recurso = 'presenca_2025'").fetchone()[0] == 0


def test_validar_presenca_recusa_coluna_faltando_e_repeticao():
    df = _csv("camara_presenca_amostra.csv")
    with pytest.raises(ValueError, match="faltam colunas"):
        camara.validar_presenca(df.drop("idDeputado"), minimo_linhas=10)
    with pytest.raises(ValueError, match="repetido"):
        camara.validar_presenca(pl.concat([df, df.head(1)]), minimo_linhas=10)


def test_validar_eventos_recusa_id_repetido():
    df = _csv("camara_eventos_amostra.csv")
    with pytest.raises(ValueError, match="repetido"):
        camara.validar_eventos(pl.concat([df, df.head(1)]), minimo_linhas=10)


# Os cinco pisos e o MENOR valor real medido de 2003 a 2026 (2026-11-05). Os numeros entram como DADO, nao
# derivados da constante que o teste confere: piso entre 40% e 100% (exclusive) do menor medido. O limite de
# baixo pega piso calibrado na fixture (fixture mais um); o de cima, piso que recusaria toda coleta real.
PISOS_MEDIDOS = [
    ("MINIMO_EVENTOS_PRODUCAO", 693),        # 2020
    ("MINIMO_PRESENCA_PRODUCAO", 63752),     # 2026, em curso
    ("MINIMO_AUTORES_PRODUCAO", 21269),      # 2014
    ("MINIMO_PROPOSICOES_PRODUCAO", 17401),  # 2014
    ("MINIMO_TEMAS_PRODUCAO", 4093),         # 2014
]


@pytest.mark.parametrize("nome,medido", PISOS_MEDIDOS)
def test_piso_de_producao_fica_entre_40_por_cento_e_o_minimo_medido(nome, medido):
    piso = getattr(camara, nome)
    assert 0.4 * medido <= piso < medido, f"{nome}={piso} fora de [{0.4 * medido:.0f}, {medido})"


def test_nenhum_piso_e_alcancado_pela_fixture_que_o_exercita():
    tamanho = {"MINIMO_EVENTOS_PRODUCAO": "camara_eventos_amostra.csv", "MINIMO_PRESENCA_PRODUCAO": "camara_presenca_amostra.csv",
               "MINIMO_AUTORES_PRODUCAO": "camara_autores_amostra.csv", "MINIMO_PROPOSICOES_PRODUCAO": "camara_proposicoes_amostra.csv",
               "MINIMO_TEMAS_PRODUCAO": "camara_temas_amostra.csv"}
    for nome, arquivo in tamanho.items():
        assert getattr(camara, nome) > _csv(arquivo).height, nome


# ------------------------------------------------------------------ Rodada de correcao 1: Ruling 101

def _gravado_no_csv():
    """O que a carga grava, refeito em polars: presenca de quem nao e convidado, em evento que o arquivo traz."""
    ev = _csv("camara_eventos_amostra.csv")
    pr = _csv("camara_presenca_amostra.csv").join(ev, left_on="idEvento", right_on="id").filter(
        ~pl.col("idDeputado").is_in(CONVIDADOS))
    return ev, pr


def _plenario_esperado():
    """(presencas, sessoes_no_periodo, primeira, ultima, maior_intervalo_sem_presenca), refeito sobre o CSV cru."""
    ev, pr = _gravado_no_csv()
    sessoes = pr.filter((pl.col("descricaoTipo") == "Sessão Deliberativa") & (pl.col("situacao") != "Cancelada"))
    linha = sorted({(r["dataHoraInicio"], int(r["idEvento"])) for r in sessoes.iter_rows(named=True)})
    ordem = {evento: k for k, (_, evento) in enumerate(linha)}
    esperado = {}
    for dep, grupo in sessoes.group_by("idDeputado"):
        marcas = sorted((ordem[int(r["idEvento"])], r["dataHoraInicio"][:10]) for r in grupo.iter_rows(named=True))
        os_ = [o for o, _ in marcas]
        esperado[dep[0]] = (len(os_), os_[-1] - os_[0] + 1, marcas[0][1], marcas[-1][1],
                            max([b - a - 1 for a, b in zip(os_, os_[1:])] or [0]))
    return esperado


def test_plenario_so_conta_sessao_deliberativa_e_confere_com_o_csv(banco, base_presenca):
    obtido = {i: (n, d, str(a), str(b), g) for i, n, d, a, b, g in banco.execute(
        "select i.id_externo, v.presencas, v.sessoes_no_periodo, v.primeira, v.ultima, v.maior_intervalo_sem_presenca "
        "from vw_presenca_plenario v join pessoa_identificador i on i.pessoa_id = v.pessoa_id and i.sistema = 'camara'")}
    esperado = _plenario_esperado()
    assert obtido == esperado and len(esperado) > 80
    # o intervalo tem de ter o que medir: ha quem tenha faltado sessoes no meio e quem nunca tenha
    assert any(v[4] > 0 for v in esperado.values()) and any(v[4] == 0 for v in esperado.values())
    # comissao ficou de fora: ha quem tenha presenca em comissao a mais do que em Plenario
    total = dict(banco.execute(
        "select i.id_externo, v.eventos_presente from vw_presenca v "
        "join pessoa_identificador i on i.pessoa_id = v.pessoa_id and i.sistema = 'camara'").fetchall())
    assert any(total[i] > obtido[i][0] for i in obtido)


def test_a_view_do_plenario_nao_tem_taxa(banco, base_presenca):
    """Ruling 102: nenhuma coluna que seja presencas / sessoes_no_periodo, nem com outro nome."""
    colunas = {r[0] for r in banco.execute(
        "select column_name from information_schema.columns where table_name = 'vw_presenca_plenario'")}
    assert colunas == {"pessoa_id", "presencas", "sessoes_no_periodo", "primeira", "ultima", "maior_intervalo_sem_presenca"}
    for pessoa, presencas, no_periodo in banco.execute(
            "select pessoa_id, presencas, sessoes_no_periodo from vw_presenca_plenario").fetchall():
        assert presencas <= no_periodo      # as partes, nao uma medida


def test_o_intervalo_conta_sessoes_e_nao_dias(banco, base_presenca):
    """Duas sessoes no mesmo dia seguidas: o intervalo e contado em sessoes. Pessoa sintetica presente na 1a e na 4a."""
    pessoa = banco.execute("insert into pessoa (nome_civil, coleta_id) values ('SINTETICA', %s) returning id",
                           (_ultima_coleta(banco),)).fetchone()[0]
    banco.execute("insert into mandato (pessoa_id, cargo, inicio, coleta_id) values (%s, 'deputado_federal', '2023-02-01', %s)",
                  (pessoa, _ultima_coleta(banco)))
    sessoes = [r[0] for r in banco.execute(
        "select e.id from evento e where e.tipo = 'Sessão Deliberativa' and not e.cancelado "
        "and exists (select 1 from presenca p where p.evento_id = e.id) order by e.data_hora, e.id limit 6")]
    for k in (0, 3):
        banco.execute("insert into presenca (evento_id, pessoa_id, coleta_id) values (%s, %s, %s)",
                      (sessoes[k], pessoa, _ultima_coleta(banco)))
    assert banco.execute("select presencas, sessoes_no_periodo, maior_intervalo_sem_presenca from vw_presenca_plenario "
                         "where pessoa_id = %s", (pessoa,)).fetchone() == (2, 4, 2)


def test_sessao_sem_lista_de_presenca_nao_entra_no_denominador(banco, base_presenca):
    sem_lista = banco.execute(
        "select count(*) from evento e where e.tipo = 'Sessão Deliberativa' and not e.cancelado "
        "and not exists (select 1 from presenca p where p.evento_id = e.id)").fetchone()[0]
    assert sem_lista == 1       # a fixture tem uma sessao deliberativa sem nenhuma presenca
    por_pessoa = banco.execute("select max(sessoes_no_periodo) from vw_presenca_plenario").fetchone()[0]
    com_lista = banco.execute(
        "select count(*) from evento e where e.tipo = 'Sessão Deliberativa' and not e.cancelado "
        "and exists (select 1 from presenca p where p.evento_id = e.id)").fetchone()[0]
    assert por_pessoa <= com_lista


def test_quem_nunca_registrou_presenca_no_plenario_nao_aparece_no_plenario(banco, base_presenca):
    """O grupo que seria difamado: tem mandato, nenhuma presenca em Plenario, e nao pode aparecer."""
    ev, pr = _gravado_no_csv()
    com_plenario = set(pr.filter((pl.col("descricaoTipo") == "Sessão Deliberativa")
                                 & (pl.col("situacao") != "Cancelada"))["idDeputado"].to_list())
    so_comissao = set(pr["idDeputado"].to_list()) - com_plenario
    assert so_comissao                       # ha quem so tenha presenca em comissao: sem isto o teste nao prova nada
    com_mandato = {i for (i,) in banco.execute(
        "select i.id_externo from mandato m join pessoa_identificador i on i.pessoa_id = m.pessoa_id and i.sistema = 'camara'")}
    sem_nenhuma = com_mandato - set(pr["idDeputado"].to_list())
    assert sem_nenhuma | so_comissao
    na_view = {i for (i,) in banco.execute(
        "select i.id_externo from vw_presenca_plenario v join pessoa_identificador i on i.pessoa_id = v.pessoa_id and i.sistema = 'camara'")}
    assert not (na_view & (sem_nenhuma | so_comissao))
    assert len(na_view) < len(com_mandato)


def test_mandato_que_nao_cobre_o_periodo_tira_a_pessoa_do_plenario(banco, base_presenca):
    pessoa = _pessoa(banco, 160518)
    assert banco.execute("select count(*) from vw_presenca_plenario where pessoa_id = %s", (pessoa,)).fetchone()[0] == 1
    ultima = banco.execute("select ultima from vw_presenca_plenario where pessoa_id = %s", (pessoa,)).fetchone()[0]
    # o mandato acaba um dia ANTES da ultima presenca: nao cobre o periodo, e a pessoa sai
    banco.execute("update mandato set fim = %s::date - 1 where pessoa_id = %s", (ultima, pessoa))
    assert banco.execute("select count(*) from vw_presenca_plenario where pessoa_id = %s", (pessoa,)).fetchone()[0] == 0


def test_a_view_do_plenario_diz_o_limite_nas_palavras_do_ruling(banco, base_presenca):
    texto = banco.execute("select obj_description('vw_presenca_plenario'::regclass, 'pg_class')").fetchone()[0]
    assert 'nao distingue "faltou a todas" de "nunca esteve em exercicio"' in texto
    assert "Tarefa 13" in texto and "Comissao nao entra" in texto


def test_cobertura_conta_o_que_a_lista_de_presenca_nao_cobre(banco, base_presenca):
    ev, pr = _gravado_no_csv()
    com_lista = set(pr["idEvento"].to_list())
    esperado = {}
    for r in ev.iter_rows(named=True):
        k = (int(r["dataHoraInicio"][:4]), r["descricaoTipo"])
        e = esperado.setdefault(k, [0, 0, 0, 0])
        e[0] += 1
        if r["situacao"] == "Cancelada":
            e[1] += 1
        elif r["id"] in com_lista:
            e[3] += 1
        else:
            e[2] += 1
    obtido = {(a, t): [e, c, s, l] for a, t, e, c, s, l in banco.execute(
        "select ano, tipo, eventos, cancelados, sem_lista_de_presenca, com_lista_de_presenca from vw_presenca_cobertura")}
    assert obtido == esperado
    assert sum(v[0] for v in obtido.values()) == EVENTOS_NA_FIXTURE
    assert obtido[(2025, "Sessão Não Deliberativa Solene")][2] == 3      # a sessao solene nao tem lista
    assert sum(v[2] for v in obtido.values()) > 0 and sum(v[1] for v in obtido.values()) > 0


def _inserir_evento(conn, id_externo, data, situacao, tipo="Sessão Deliberativa"):
    return conn.execute(
        "insert into evento (casa, id_externo, data, data_hora, tipo, situacao, deliberativo, coleta_id) "
        "values ('camara', %s, %s, %s::date + time '10:00', %s, %s, true, %s) returning id",
        (id_externo, data, data, tipo, situacao, _ultima_coleta(conn))).fetchone()[0]


def _ultima_coleta(conn):
    return conn.execute("select max(id) from coleta").fetchone()[0]


def _plenario(conn, pessoa):
    return conn.execute("select presencas, sessoes_no_periodo from vw_presenca_plenario where pessoa_id = %s",
                        (pessoa,)).fetchone()


def test_sessao_sem_lista_no_meio_do_periodo_nao_entra_no_denominador(banco, base_presenca):
    """Sessao sintetica sem nenhuma presenca, em data DENTRO da janela de todos: a lista ausente nao e falta."""
    pessoa = _pessoa(banco, 160518)
    antes = _plenario(banco, pessoa)
    dia = banco.execute("select primeira + 1 from vw_presenca_plenario where pessoa_id = %s", (pessoa,)).fetchone()[0]
    _inserir_evento(banco, "sintetico-sem-lista", dia, "Encerrada")
    assert _plenario(banco, pessoa) == antes


def test_sessao_plenaria_cancelada_nao_entra_no_denominador_mesmo_com_lista(banco, base_presenca):
    """A fonte lista presenca em evento cancelado (116 linhas em 2025): a sessao cancelada nao aconteceu."""
    pessoa = _pessoa(banco, 160518)
    antes = _plenario(banco, pessoa)
    dia = banco.execute("select primeira + 1 from vw_presenca_plenario where pessoa_id = %s", (pessoa,)).fetchone()[0]
    cancelada = _inserir_evento(banco, "sintetico-cancelada", dia, "Cancelada")
    banco.execute("insert into presenca (evento_id, pessoa_id, coleta_id) values (%s, %s, %s)",
                  (cancelada, _pessoa(banco, 160598), _ultima_coleta(banco)))
    assert _plenario(banco, pessoa) == antes


def test_mandato_de_senador_nao_cobre_o_periodo_do_plenario(banco, base_presenca):
    pessoa = _pessoa(banco, 160518)
    banco.execute("update mandato set cargo = 'senador' where pessoa_id = %s", (pessoa,))
    assert _plenario(banco, pessoa) is None


def test_mandato_que_comeca_depois_da_primeira_presenca_nao_cobre_o_periodo(banco, base_presenca):
    pessoa = _pessoa(banco, 160518)
    primeira = banco.execute("select primeira from vw_presenca_plenario where pessoa_id = %s", (pessoa,)).fetchone()[0]
    banco.execute("update mandato set inicio = %s::date + 1 where pessoa_id = %s", (primeira, pessoa))
    assert _plenario(banco, pessoa) is None


def test_cobertura_separa_cancelado_de_sem_lista(banco, base_presenca):
    antes = banco.execute("select coalesce(sum(cancelados), 0), coalesce(sum(sem_lista_de_presenca), 0) from vw_presenca_cobertura "
                          "where ano = 2025 and tipo = 'Seminário'").fetchone()
    _inserir_evento(banco, "sintetico-seminario-cancelado", "2025-06-02", "Cancelada", "Seminário")
    depois = banco.execute("select coalesce(sum(cancelados), 0), coalesce(sum(sem_lista_de_presenca), 0) from vw_presenca_cobertura "
                           "where ano = 2025 and tipo = 'Seminário'").fetchone()
    assert depois == (antes[0] + 1, antes[1])


def test_a_view_do_plenario_leva_a_regra_de_apresentacao_e_as_medidas(banco, base_presenca):
    """Ruling 102: a regra para a Tarefa 12 e os numeros medidos moram no comentario da view."""
    texto = banco.execute("select obj_description('vw_presenca_plenario'::regclass, 'pg_class')").fetchone()[0]
    for trecho in ("NAO HA TAXA", "REGRA PARA A APRESENTACAO (Tarefa 12)", "nao renderizar percentual",
                   "554 pessoas com linha, 15 com menos de 10 presencas, 7 com presencas/periodo abaixo de 50%",
                   "2 presencas em 98 sessoes entre 11/03 e 25/11", "maior_intervalo_sem_presenca"):
        assert trecho in texto, trecho


def test_a_ordem_das_sessoes_e_a_do_tempo_e_nao_a_da_insercao(banco, base_presenca):
    """Sessoes sinteticas inseridas fora da ordem cronologica: o intervalo tem de seguir o tempo, nao o id."""
    c = _ultima_coleta(banco)
    def pessoa(nome):
        p = banco.execute("insert into pessoa (nome_civil, coleta_id) values (%s, %s) returning id", (nome, c)).fetchone()[0]
        banco.execute("insert into mandato (pessoa_id, cargo, inicio, coleta_id) values (%s, 'deputado_federal', '2023-02-01', %s)", (p, c))
        return p
    a, b = pessoa("SINTETICA A"), pessoa("SINTETICA B")
    s1 = _inserir_evento(banco, "sint-ordem-1", "2024-03-01", "Encerrada")
    s3 = _inserir_evento(banco, "sint-ordem-3", "2024-03-03", "Encerrada")
    s2 = _inserir_evento(banco, "sint-ordem-2", "2024-03-02", "Encerrada")      # inserida por ultimo, no meio do tempo
    for evento, quem in ((s1, a), (s3, a), (s2, b)):
        banco.execute("insert into presenca (evento_id, pessoa_id, coleta_id) values (%s, %s, %s)", (evento, quem, c))
    assert banco.execute("select presencas, sessoes_no_periodo, maior_intervalo_sem_presenca from vw_presenca_plenario "
                         "where pessoa_id = %s", (a,)).fetchone() == (2, 3, 1)
