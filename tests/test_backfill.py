"""Tarefa 11: backfill retomavel por era, caminho de escrita da `freshness`, ordem de carga e cli.

O que estes testes medem, e o que NAO medem:

- A ORQUESTRACAO (`executar`) e testada com unidades injetadas. Isso e deliberado: as unidades reais
  baixam corpos de producao (o piso do cadastro da Camara e 7000 linhas, o do TSE municipal e 350000),
  e um teste que fabricasse esses corpos mediria o gerador de fixture, nao a retomada. A resiliencia,
  a retomada e o estado por etapa sao propriedades da orquestracao e e la que elas sao medidas.
- O REGISTRO real (`unidades_da_era`) e testado declarativamente: a fonte de cada unidade e a do
  modulo que a coleta, a url e a do modulo, e nenhuma era recebe unidade que a fonte nao publica
  naquele ano. Mais um teste de ponta a ponta que leva o zip real do TSE pela unidade real ate a
  mensagem do validador real, para provar que o registro chama o coletor de verdade.
"""
from datetime import UTC, date, datetime
from pathlib import Path
import io
import socket
import zipfile

import polars as pl
import psycopg
import pytest

from portal import db, raw
from portal.http import FonteIndisponivel
from portal.pipeline import backfill, identidade
from portal.sources import camara, senado, tse

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def banco(conn, sql_dir):
    db.migrate(conn, sql_dir)
    return conn


# ------------------------------------------------------------------------------------------------
# Cliente falso: um provedor por fonte, como o real. `derrubar` poe a fonte fora do ar; `falhar_em`
# derruba a unidade de UMA era (a instabilidade que a retomada existe para atravessar).
# ------------------------------------------------------------------------------------------------
class ClienteFalso:
    def __init__(self):
        self.fontes_fora = set()
        self.era_que_falha = None
        self.chamadas = []

    def para(self, fonte: str) -> "ClienteFalsoDaFonte":
        return ClienteFalsoDaFonte(self, fonte)

    def derrubar(self, fonte: str) -> None:
        self.fontes_fora.add(fonte)

    def levantar(self, fonte: str) -> None:
        self.fontes_fora.discard(fonte)

    def falhar_em(self, era: int) -> None:
        self.era_que_falha = era

    def parar_de_falhar(self) -> None:
        self.era_que_falha = None


class ClienteFalsoDaFonte:
    def __init__(self, dono: ClienteFalso, fonte: str):
        self.dono = dono
        self.fonte = fonte

    def obter(self, url: str, *, tipo_esperado: str = "application/json", params=None) -> bytes:
        self.dono.chamadas.append((self.fonte, url))
        if self.fonte in self.dono.fontes_fora:
            raise FonteIndisponivel(self.fonte, url, "HTTP 503 (application/json)")
        return b'{"ok":true}'


def _unidade_de_teste(fonte: str, recurso: str, era: int):
    """Unidade que exercita o cliente da fonte e grava uma linha `coleta` por si mesma.

    Grava pelo caminho de verdade (`raw.gravar` -> `registrar_coleta`), para que a guarda do
    Ruling 59 e o indice unico por dia estejam no caminho medido.
    """
    url = f"https://exemplo.invalido/{fonte}/{recurso}"

    def coletar(conn, cliente) -> int:
        cliente.obter(url)
        return raw.gravar(conn, fonte, recurso, url, pl.DataFrame({"a": ["1"]}))

    return backfill.Unidade(fonte=fonte, recurso=recurso, url=url, coletar=coletar)


def _unidades_falsas(era: int) -> list[backfill.Etapa]:
    """Duas etapas por era, uma por fonte, para que a falha de uma nao esconda a outra."""
    return [
        backfill.Etapa("tse", [_unidade_de_teste(tse.FONTE, f"consulta_cand_{era}", era)]),
        backfill.Etapa("senado", [_unidade_de_teste(senado.FONTE, f"senadores_{era}", era)]),
    ]


def _unidades_que_falham_na_era(era_ruim: int):
    """Registro em que a unidade do TSE da era pedida levanta `FonteIndisponivel`."""
    def registro(era: int) -> list[backfill.Etapa]:
        etapas = _unidades_falsas(era)
        if era != era_ruim:
            return etapas
        def cai(conn, cliente):
            raise FonteIndisponivel(tse.FONTE, "u", f"HTTP 504 na era {era}")
        ruim = backfill.Unidade(tse.FONTE, f"consulta_cand_{era}", "u", cai)
        return [backfill.Etapa("tse", [ruim]), etapas[1]]
    return registro


def _retrato(conn) -> list[tuple]:
    """O DADO que o backfill produziu, sem id nem instante: e o que duas rodadas devem igualar.

    `freshness` fica FORA, e nao por conveniencia: `ultimo_erro` nao e limpo por sucesso posterior,
    de proposito, entao a rodada que caiu em 2018 e retomou deixa a queda registrada e a rodada
    limpa nao tem o que registrar. As duas NAO podem ter a mesma `freshness`, e e certo que nao
    tenham: a queda e um fato. O que tem de ser igual e o dado (`coleta`) e o estado da retomada
    (`backfill_estado`); ver `test_a_retomada_deixa_a_queda_visivel_na_freshness`.
    """
    coletas = conn.execute(
        "select fonte, recurso, url, status, registros from coleta order by fonte, recurso").fetchall()
    estado = conn.execute(
        "select era, etapa, concluida_em is not null, unidades, falhas "
        "from backfill_estado order by era, etapa").fetchall()
    return [coletas, estado]


def _marcar_carregadas(conn) -> None:
    """Marca toda coleta como ja carregada, que e o que a carga faz ao escrever `descartados`.

    Existe para o teste do PORTAO medir so a dimensao que ele diz medir: coleta com copia valida e
    sem carga e lacuna acionavel por si (achado novo 1) e tem teste proprio.
    """
    conn.execute("update coleta set descartados = 0 where descartados is null")


def _zerar(conn) -> None:
    conn.execute("truncate coleta, backfill_estado, freshness restart identity cascade")


# ------------------------------------------------------------------------------------------------
# ERAS
# ------------------------------------------------------------------------------------------------
def test_ordem_das_eras_comeca_pelo_recente_e_geral_antes_de_municipal():
    assert backfill.ERAS[:4] == [2026, 2022, 2018, 2014]
    assert backfill.ERAS.index(2026) < backfill.ERAS.index(2024)


def test_eras_do_plano_vem_na_ordem_do_plano_e_antes_das_mais_antigas():
    do_plano = [2026, 2022, 2018, 2014, 2010, 2006, 2002, 1998,
                2024, 2020, 2016, 2012, 2008, 2004, 2000]
    assert backfill.ERAS[:len(do_plano)] == do_plano
    assert backfill.ERAS[len(do_plano):] == [1996, 1994, 1992, 1990]


def test_toda_era_e_ano_que_o_tse_admite_e_nenhuma_repete():
    assert len(set(backfill.ERAS)) == len(backfill.ERAS)
    for era in backfill.ERAS:
        tse.minimo_linhas_producao(era)   # levanta ValueError em ano sem eleicao


# ------------------------------------------------------------------------------------------------
# freshness: o caminho de escrita que nunca existiu
# ------------------------------------------------------------------------------------------------
def test_freshness_ok_move_a_coleta_boa_e_nao_inventa_erro(banco):
    db.atualizar_freshness(banco, "camara_api", status="ok")
    linha = banco.execute(
        "select ultima_coleta_ok is not null, ultimo_erro, ultimo_erro_msg from freshness").fetchone()
    assert linha == (True, None, None)


def test_freshness_parcial_tambem_e_copia_valida(banco):
    # ano do TSE sem piso medido grava `parcial`: fonte que so produz `parcial` nao pode ficar
    # indistinguivel de fonte nunca coletada
    db.atualizar_freshness(banco, "tse_cdn", status="parcial")
    assert banco.execute("select ultima_coleta_ok is not null from freshness").fetchone() == (True,)


def test_freshness_erro_nao_move_a_coleta_boa(banco):
    db.atualizar_freshness(banco, "senado_api", status="ok")
    antes = banco.execute("select ultima_coleta_ok from freshness").fetchone()[0]
    db.atualizar_freshness(banco, "senado_api", status="erro", erro="HTTP 503")
    assert banco.execute(
        "select ultima_coleta_ok, ultimo_erro_msg from freshness").fetchone() == (antes, "HTTP 503")


def test_sucesso_posterior_nao_apaga_o_erro(banco):
    # a rodada que termina verde depois de tres quedas tem de deixar as tres visiveis
    db.atualizar_freshness(banco, "senado_api", status="erro", erro="ReadTimeout")
    db.atualizar_freshness(banco, "senado_api", status="ok")
    assert banco.execute(
        "select ultimo_erro is not null, ultimo_erro_msg from freshness").fetchone() == (True, "ReadTimeout")


def test_o_relogio_da_freshness_anda_dentro_da_transacao(banco):
    """`now()` e o instante em que a TRANSACAO comecou, e e igual para todas as escritas dela.

    Com `now()`, as duas escritas abaixo saem com o MESMO instante, `ultimo_erro > ultima_coleta_ok`
    da falso e "a fonte esta caindo agora" deixa de ser detectavel exatamente na rodada em que a
    fonte caiu. Uma rodada de backfill escreve estas colunas muitas vezes na mesma transacao, entao
    o relogio tem de ser `clock_timestamp()`. Este teste foi escrito depois de a falha aparecer.
    """
    db.atualizar_freshness(banco, "senado_api", status="ok")
    db.atualizar_freshness(banco, "senado_api", status="erro", erro="HTTP 503")
    assert banco.execute(
        "select ultimo_erro > ultima_coleta_ok from freshness").fetchone() == (True,)
    db.atualizar_freshness(banco, "senado_api", status="ok")
    assert banco.execute(
        "select ultima_coleta_ok > ultimo_erro from freshness").fetchone() == (True,)


def test_freshness_erro_sem_motivo_levanta(banco):
    with pytest.raises(ValueError, match="exige a mensagem"):
        db.atualizar_freshness(banco, "senado_api", status="erro", erro="   ")


def test_freshness_status_fora_do_vocabulario_levanta(banco):
    with pytest.raises(ValueError, match="fora do vocabulario"):
        db.atualizar_freshness(banco, "senado_api", status="falhou")


def test_freshness_instante_sem_fuso_levanta(banco):
    with pytest.raises(ValueError, match="precisa ter fuso"):
        db.atualizar_freshness(banco, "senado_api", status="ok", instante=datetime(2026, 11, 5, 12))


def test_relatorio_mostra_fonte_que_so_tem_erro_e_nenhuma_coleta(banco):
    """O que o portal NAO sabe: a guarda do Ruling 59 pode nao deixar linha `coleta` do erro."""
    db.atualizar_freshness(banco, "senado_api", status="erro", erro="HTTP 504 por seis minutos")
    db.registrar_coleta(banco, "camara_api", "legislaturas", "u", "raw/x", "ok", 58, None)
    db.atualizar_freshness(banco, "camara_api", status="ok")
    por_fonte = {linha[0]: linha for linha in db.freshness(banco)}
    assert por_fonte["senado_api"][1] is None                   # nunca soube
    assert por_fonte["senado_api"][4:] == (0, 0, 0, 0, 0)       # e nenhuma linha de coleta
    assert por_fonte["camara_api"][4:] == (1, 1, 0, 0, 58)


def test_relatorio_mostra_fonte_coletada_antes_desta_tarefa_existir(banco):
    """Fonte com `coleta` e sem linha de resumo: o `full outer join` nao a esconde."""
    db.registrar_coleta(banco, "tse_cdn", "consulta_cand_2026", "u", "raw/x", "parcial", 21017, None)
    por_fonte = {linha[0]: linha for linha in db.freshness(banco)}
    assert por_fonte["tse_cdn"][1] is None
    assert por_fonte["tse_cdn"][4:] == (1, 0, 1, 0, 21017)


# ------------------------------------------------------------------------------------------------
# Resiliencia: fonte fora do ar nao derruba a rodada
# ------------------------------------------------------------------------------------------------
def test_fonte_fora_do_ar_nao_derruba_a_rodada(banco, tmp_raw):
    cliente = ClienteFalso()
    cliente.derrubar("senado_api")
    r = backfill.executar(banco, cliente, eras=[2026], unidades=_unidades_falsas)
    assert r.eras_concluidas == [2026]
    assert banco.execute(
        "select ultimo_erro is not null from freshness where fonte = 'senado_api'").fetchone() == (True,)
    # e a coleta do erro ficou gravada, com caminho nulo (nenhum corpo chegou)
    assert banco.execute(
        "select status, caminho_raw, registros from coleta where fonte = 'senado_api'").fetchone() == (
        "erro", None, None)
    # a outra fonte da mesma era seguiu
    assert banco.execute(
        "select status from coleta where fonte = 'tse_cdn'").fetchone() == ("ok",)


def test_a_era_inteira_segue_quando_a_fonte_cai_em_todas_as_eras(banco, tmp_raw):
    cliente = ClienteFalso()
    cliente.derrubar("senado_api")
    r = backfill.executar(banco, cliente, eras=[2026, 2022, 2018], unidades=_unidades_falsas)
    assert r.eras_concluidas == [2026, 2022, 2018]
    assert r.unidades_com_erro == 3 and r.unidades_ok == 3
    assert banco.execute("select count(*) from coleta where status = 'erro'").fetchone() == (3,)


def test_erro_da_rodada_nao_rebaixa_a_copia_boa_do_mesmo_dia(banco, tmp_raw):
    """Ruling 59, pelo caminho do backfill: a coleta boa de hoje sobrevive a queda de hoje."""
    cliente = ClienteFalso()
    backfill.executar(banco, cliente, eras=[2026], unidades=_unidades_falsas)
    bom = banco.execute("select id, status from coleta where fonte = 'senado_api'").fetchone()
    assert bom[1] == "ok"
    cliente.derrubar("senado_api")
    # a etapa ja esta concluida: forca a retentativa zerando o estado, nao o dado
    banco.execute("update backfill_estado set concluida_em = null")
    backfill.executar(banco, cliente, eras=[2026], unidades=_unidades_falsas)
    assert banco.execute(
        "select id, status from coleta where fonte = 'senado_api'").fetchone() == (bom[0], "ok")
    # mas a `freshness` registra a queda, que e onde o operador a le
    assert banco.execute(
        "select ultimo_erro is not null from freshness where fonte = 'senado_api'").fetchone() == (True,)


def test_corpo_recusado_pelo_validador_tambem_nao_derruba_a_rodada(banco, tmp_raw):
    """O `ValueError` que o VALIDADOR levanta (piso de linhas, colunas faltando): nao para a rodada.

    O que este teste NAO mede, e a docstring dizia que media: corpo truncado de verdade. Corpo
    truncado nao chega como `ValueError`, chega como `zipfile.BadZipFile`, e um `raise ValueError`
    escrito a mao aqui deixava esse caminho aberto com o teste verde. Quem mede o corpo truncado e
    o layout divergente sao `test_zip_truncado_nao_custa_as_outras_eras` e
    `test_dois_csv_com_layouts_diferentes_nao_derrubam_a_rodada`, pelo coletor real.
    """
    def registro(era):
        def cai(conn, cliente):
            raise ValueError(f"candidatos do TSE {era} implausivel: 400 linhas (minimo 15000)")
        return [backfill.Etapa("tse", [backfill.Unidade(tse.FONTE, f"consulta_cand_{era}", "u", cai)])]

    r = backfill.executar(banco, ClienteFalso(), eras=[2026], unidades=registro)
    assert r.eras_concluidas == [2026] and r.unidades_com_erro == 1
    assert any("implausivel" in f for f in r.falhas)
    assert banco.execute(
        "select ultimo_erro_msg like '%%implausivel%%' from freshness where fonte = 'tse_cdn'"
    ).fetchone() == (True,)


def test_defeito_de_codigo_vira_erro_da_unidade_e_reprova_a_rodada(banco, tmp_raw):
    """O nome diz o que o corpo faz, e o corpo mudou com o Ruling 112.

    Antes do 112 este teste se chamava `test_defeito_de_codigo_para_a_rodada` e media isso: a excecao
    subia. O corpo foi invertido com cuidado e ganhou tres assertivas, e o nome ficou dizendo o
    contrario, no teste que um leitor futuro abre para entender a decisao mais importante do diff.
    """
    def registro(era):
        def cai(conn, cliente):
            raise identidade.InvarianteViolada("atribuicao e evidencia em desacordo")
        return [backfill.Etapa("tse", [backfill.Unidade(tse.FONTE, "x", "u", cai)])]

    # Ruling 112: a fronteira captura `Exception`, entao esta classe NAO sobe mais; ela e registrada
    # como erro daquela unidade, com o nome da classe na mensagem, e a rodada sai NAO ZERO por isso.
    r = backfill.executar(banco, ClienteFalso(), eras=[2026], unidades=registro)
    assert r.unidades_com_erro == 1 and r.erros_de_fonte == 0
    assert r.erros_que_nao_sao_da_fonte == 1
    assert any("InvarianteViolada" in f for f in r.falhas), r.falhas


# ------------------------------------------------------------------------------------------------
# Ruling 112: a fronteira de resiliencia captura `Exception`, e nao uma lista de classes
#
# Medido em polars 2.1.0: NENHUMA excecao do polars e subclasse de `ValueError`
# (`ShapeError`, `InvalidOperationError`, `ComputeError`, `SchemaError` e `ColumnNotFoundError`
# descem direto de `PolarsError(Exception)`), e `zipfile.BadZipFile` tambem nao e. A lista de
# `except` ja foi perdida tres vezes nesta tarefa, e nas tres o custo foi o mesmo: corpo que chegou
# INTEIRO e nao e parseavel escapava da fronteira, sem linha de `coleta` e sem linha de `freshness`.
# ------------------------------------------------------------------------------------------------
def _zip_de(arquivos: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for nome, conteudo in arquivos.items():
            z.writestr(nome, conteudo)
    return buffer.getvalue()


class ClienteDoCorpo:
    """Provedor que entrega um corpo fixo, para o COLETOR REAL do TSE processa-lo de verdade."""

    def __init__(self, corpo: bytes):
        self.corpo = corpo

    def para(self, fonte):
        return self

    def obter(self, url, *, tipo_esperado="application/json", params=None):
        return self.corpo


def _so_o_tse(era):
    return [e for e in backfill.unidades_da_era(era) if e.nome == "tse"]


def test_zip_truncado_nao_custa_as_outras_eras(banco, tmp_raw):
    """HTTP 200 com corpo inutil: `zipfile.BadZipFile`, que NAO e `ValueError`.

    E o caso que esta propria tarefa mediu na fonte real ("a fonte indisponivel de verdade nao
    devolveu 503, devolveu 200 com corpo inutil"), e a licao foi aplicada a UMA classe. Pelo
    registro real e pelo coletor real, para o zip morrer no `zipfile` de verdade.
    """
    r = backfill.executar(banco, ClienteDoCorpo(b"isto nao e um zip"), eras=[2026, 2022],
                          unidades=_so_o_tse)
    # a segunda era RODOU: a primeira nao a custou, que e a restricao central da tarefa
    assert r.eras_concluidas == [2026, 2022]
    assert r.unidades_com_erro == 2 and r.erros_de_fonte == 0
    assert all("BadZipFile" in f for f in r.falhas), r.falhas
    # as duas coisas que o operador nao tinha: a linha de `coleta` e a de `freshness`
    assert banco.execute(
        "select count(*) from coleta where fonte = 'tse_cdn' and status = 'erro' "
        "and caminho_raw is null").fetchone() == (2,)
    assert banco.execute(
        "select ultimo_erro_msg like '%%BadZipFile%%' from freshness where fonte = 'tse_cdn'"
    ).fetchone() == (True,)


def test_a_classe_e_a_mensagem_da_falha_ficam_na_linha_coleta_do_recurso(banco, tmp_raw):
    """Ruling 115: a falha ganha casa duravel POR RECURSO, e nao so por fonte.

    `freshness.ultimo_erro_msg` e por FONTE e guarda a ULTIMA: numa rodada de 19 eras do TSE
    sobreviveria UMA mensagem e as outras dezoito existiriam so na saida do terminal, que rola. E a
    classe da excecao e o que separa corpo ruim de defeito nosso sem abrir traceback, entao ela tem
    de sobreviver ao processo.
    """
    r = backfill.executar(banco, ClienteDoCorpo(b"isto nao e um zip"), eras=[2026, 2022],
                          unidades=_so_o_tse)
    assert r.unidades_com_erro == 2
    linhas = banco.execute(
        "select recurso, erro_classe, erro_msg from coleta where fonte = 'tse_cdn' "
        "order by recurso").fetchall()
    assert [(rec, classe) for rec, classe, _ in linhas] == [
        ("consulta_cand_2022", "BadZipFile"), ("consulta_cand_2026", "BadZipFile")]
    # as DUAS guardam o motivo, e nao so a ultima da fonte
    assert all("corpo ilegivel ou defeito de codigo" in msg for _, _, msg in linhas)
    # e a fonte fora do ar fica com a classe que o codigo de saida usa para sair 0
    cliente = ClienteFalso()
    cliente.derrubar(senado.FONTE)
    backfill.executar(banco, cliente, eras=[2018], unidades=_unidades_falsas)
    assert banco.execute(
        "select erro_classe from coleta where fonte = %s and status = 'erro'",
        (senado.FONTE,)).fetchone() == ("FonteIndisponivel",)


def test_copia_valida_posterior_limpa_o_motivo_da_falha(banco, tmp_raw):
    """Motivo de falha pendurado em linha `ok` mentiria sobre o estado do recurso.

    E o outro lado da guarda do Ruling 59: o `erro` nao rebaixa a linha boa do dia (entao nao escreve
    motivo nela), e o `ok` que promove a linha limpa o motivo que estava la.
    """
    db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2026", "u", None, "erro", None, None,
                        erro_classe="BadZipFile", erro_msg="File is not a zip file")
    assert db.falhas_por_recurso(banco) != []
    db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2026", "u", "raw/x", "ok", 21017, None)
    assert banco.execute(
        "select status, erro_classe, erro_msg from coleta where fonte = 'tse_cdn'"
    ).fetchone() == ("ok", None, None)
    assert db.falhas_por_recurso(banco) == []        # nao esta quebrado agora


def test_falha_superada_em_OUTRO_dia_nao_conta_como_quebrado_agora(banco, tmp_raw):
    """A fonte que caiu em marco e voltou em abril nao e problema de hoje.

    Este teste existe porque a MUTACAO o pediu: o teste do mesmo dia nao defendia o filtro. No mesmo
    dia a linha e SUBSTITUIDA e nao sobra erro nenhum, entao remover o filtro de "sem copia valida
    mais nova" mantinha a suite verde. O caso que separa os dois e o de dias diferentes, em que as
    duas linhas ficam no banco de proposito (a proveniencia por dia e o registro autoritativo) e a
    antiga nao pode afogar o que esta quebrado agora.
    """
    marco = datetime(2026, 3, 1, 12, tzinfo=UTC)
    abril = datetime(2026, 4, 1, 12, tzinfo=UTC)
    db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2026", "u", None, "erro", None, None,
                        dt_coleta=marco, erro_classe="FonteIndisponivel", erro_msg="HTTP 503")
    assert [recurso for _, recurso, *_ in db.falhas_por_recurso(banco)] == ["consulta_cand_2026"]
    db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2026", "u", "raw/x", "ok", 21017, None,
                        dt_coleta=abril)
    assert banco.execute("select count(*) from coleta").fetchone() == (2,)   # as duas linhas ficam
    assert db.falhas_por_recurso(banco) == []
    # e o erro de OUTRO recurso, que nao teve copia nova, continua sendo quebrado agora
    db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2022", "u", None, "erro", None, None,
                        dt_coleta=marco, erro_classe="ShapeError", erro_msg="width 3 contra 2")
    assert [recurso for _, recurso, *_ in db.falhas_por_recurso(banco)] == ["consulta_cand_2022"]


def test_coleta_que_nao_e_erro_recusa_motivo_de_falha(banco, tmp_raw):
    """O check da 028 no lado do Python, com a frase que diz a regra."""
    with pytest.raises(ValueError, match="nao carrega motivo de falha"):
        db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2026", "u", "raw/x", "ok", 1, None,
                            erro_classe="BadZipFile")
    # e no lado do banco, para quem escrever por fora do modulo
    with pytest.raises(psycopg.errors.CheckViolation):
        with banco.transaction():
            banco.execute(
                "insert into coleta (fonte, recurso, url, caminho_raw, status, erro_classe) "
                "values ('x', 'y', 'u', 'raw/x', 'ok', 'BadZipFile')")


def test_freshness_imprime_o_recurso_quebrado_com_a_classe(banco, tmp_raw, capsys):
    """O leitor que a coluna precisava para nao ser a coluna do achado 10.

    Duas falhas da MESMA fonte, de classes diferentes: a tabela por fonte guardaria uma, e esta
    lista guarda as duas, com a classe de cada uma.
    """
    from portal import cli
    db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2026", "u", None, "erro", None, None,
                        erro_classe="FonteIndisponivel", erro_msg="fonte fora do ar: HTTP 503")
    db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2022", "u", None, "erro", None, None,
                        erro_classe="ShapeError", erro_msg="corpo ilegivel: width 3 contra 2")
    db.atualizar_freshness(banco, tse.FONTE, status="erro", erro="a ultima, so ela sobrevive aqui")
    assert cli.main(["freshness"], conexao=lambda: banco) == 0
    saida = capsys.readouterr().out
    assert "RECURSO QUEBRADO AGORA (2)" in saida
    assert "consulta_cand_2026" in saida and "FonteIndisponivel" in saida
    assert "consulta_cand_2022" in saida and "ShapeError" in saida
    # e o relatorio separa as duas naturezas, que e a razao de a classe estar gravada
    assert "1 de 2 e fonte fora do ar" in saida


def test_dois_csv_com_layouts_diferentes_nao_derrubam_a_rodada(banco, tmp_raw):
    """`polars.exceptions.ShapeError`, a classe que a concatenacao estrita do TSE levanta.

    A docstring de `_rodar_unidade` prometia este caso por extenso ("um arquivo com layout diferente
    em 1998 nao pode custar as outras quatorze eras") e `tse.parse_candidatos` o levantava numa
    classe que a fronteira nao capturava: os dois comentarios falavam do mesmo caso e um contradizia
    o outro. Medido antes do conserto: o arquivo com layout diferente custava as outras dezoito eras.
    """
    # o CPF entra como a sentinela do TSE, nao como digito: nenhum arquivo versionado deste
    # repositorio carrega sequencia de 11 digitos, e aqui o corpo morre antes de `proteger_cpf`
    cliente = ClienteDoCorpo(_zip_de({
        "consulta_cand_2026_SP.csv": b"ANO_ELEICAO;NR_CPF_CANDIDATO\n2026;#NULO\n",
        "consulta_cand_2026_RJ.csv": b"ANO_ELEICAO;NR_CPF_CANDIDATO;SG_UF\n2026;#NULO;RJ\n",
    }))
    r = backfill.executar(banco, cliente, eras=[2026], unidades=_so_o_tse)
    assert r.eras_concluidas == [2026] and r.unidades_com_erro == 1
    assert any("ShapeError" in f for f in r.falhas), r.falhas
    assert banco.execute(
        "select status, caminho_raw from coleta where fonte = 'tse_cdn'").fetchone() == ("erro", None)


def test_so_fonte_fora_do_ar_sai_zero_e_qualquer_outra_classe_sai_um(banco, tmp_raw, monkeypatch):
    """Ruling 112, o codigo de saida: "nao falha a rodada" e sobre nao ABORTAR, nao sobre silencio.

    Fonte fora do ar e condicao esperada e a `freshness` ja a publica, entao ela nao reprova a
    rodada. Corpo ruim e defeito nosso reprovam, porque dessas o operador precisa saber sem ler o
    log inteiro. Pelo caminho do operador: `cli.main`, nao a funcao.
    """
    from portal import cli

    def registro_que_levanta(erro):
        def registro(era):
            def cai(conn, cliente):
                raise erro
            return [backfill.Etapa(
                "tse", [backfill.Unidade(tse.FONTE, f"consulta_cand_{era}", "u", cai)])]
        return registro

    argumentos = ["backfill", "--era", "2026", "--sem-base", "--sem-carga"]
    monkeypatch.setattr(backfill, "unidades_da_era",
                        registro_que_levanta(FonteIndisponivel(tse.FONTE, "u", "HTTP 503")))
    assert cli.main(argumentos, conexao=lambda: banco) == 0
    _zerar(banco)
    monkeypatch.setattr(backfill, "unidades_da_era",
                        registro_que_levanta(zipfile.BadZipFile("File is not a zip file")))
    assert cli.main(argumentos, conexao=lambda: banco) == 1


# ------------------------------------------------------------------------------------------------
# Ruling 112 na fronteira da CARGA: `load --continuar` tem de continuar
# ------------------------------------------------------------------------------------------------
def _deputados_no_disco(conn, nascimento: str) -> int:
    """Grava um `deputados.csv` bruto com a data de nascimento no formato pedido."""
    df = pl.DataFrame({
        "uri": ["https://dadosabertos.camara.leg.br/api/v2/deputados/1"],
        "nome": ["ANA"], "nomeCivil": ["ANA DE TESTE"], "dataNascimento": [nascimento],
        "ufNascimento": ["SP"], "municipioNascimento": ["SAO PAULO"], "siglaSexo": ["F"],
    })
    return raw.gravar(conn, camara.FONTE, camara.RECURSO, "u", df)


def _candidatos_no_disco(conn, zip_amostra: bytes) -> int:
    return raw.gravar(conn, tse.FONTE, "consulta_cand_2026", "u",
                      tse.parse_candidatos(zip_amostra), status="parcial")


def test_continuar_segue_apos_formato_novo_de_data_na_fonte(banco, tmp_raw, zip_amostra):
    """A forma MAIS COMUM de corpo ruim: a fonte troca o formato da data.

    `29/09/1957` contra o `to_date("%Y-%m-%d")` estrito levanta `InvalidOperationError`, que nao e
    `ValueError` nem `LookupError`. Medido antes do conserto: escapava do laco, nao entrava em
    `ResumoDeCarga.falhas` e matava a carga INTEIRA, todos os recursos e nao so o ruim, com
    `--continuar` ligado. A licao ja estava escrita no repositorio, em `test_sources_tse.py`.
    """
    _deputados_no_disco(banco, "29/09/1957")
    _candidatos_no_disco(banco, zip_amostra)
    resumo = backfill.carregar_tudo(banco, parar_no_erro=False)
    assert any("InvalidOperationError" in f and "carregar_camara_deputados" in f
               for f in resumo.falhas), resumo.falhas
    # e o OUTRO recurso carregou, que e o que `--continuar` promete no proprio help
    assert resumo.linhas["carregar_tse_candidatos"] == 400
    assert banco.execute("select count(*) from pessoa").fetchone() == (0,)


def test_continuar_segue_apos_particao_bruta_ausente(banco, tmp_raw, zip_amostra):
    """A outra classe medida: `FileNotFoundError` e `OSError`, particao bruta movida ou apagada."""
    db.registrar_coleta(banco, camara.FONTE, camara.RECURSO, "u", "raw/nao/existe", "ok", 1, None)
    _candidatos_no_disco(banco, zip_amostra)
    resumo = backfill.carregar_tudo(banco, parar_no_erro=False)
    assert any("FileNotFoundError" in f for f in resumo.falhas), resumo.falhas
    assert resumo.linhas["carregar_tse_candidatos"] == 400


def test_sem_continuar_a_carga_para_e_a_classe_original_sobe(banco, tmp_raw):
    """`parar_no_erro=True` continua sendo falha alta, e com a classe de origem intacta.

    A captura larga nao pode virar "engole tudo e conta": sem `--continuar` a excecao sobe como veio,
    porque ordem errada e pai ausente tem de doer.
    """
    _deputados_no_disco(banco, "29/09/1957")
    with pytest.raises(pl.exceptions.InvalidOperationError):
        backfill.carregar_tudo(banco)


# ------------------------------------------------------------------------------------------------
# Retomada
# ------------------------------------------------------------------------------------------------
def test_retomada_produz_o_mesmo_banco(banco, tmp_raw):
    cliente = ClienteFalso()
    backfill.executar(banco, cliente, eras=[2026, 2022, 2018],
                      unidades=_unidades_que_falham_na_era(2018))
    backfill.executar(banco, cliente, eras=[2026, 2022, 2018], unidades=_unidades_falsas)
    retomada = _retrato(banco)
    _zerar(banco)
    backfill.executar(banco, cliente, eras=[2026, 2022, 2018], unidades=_unidades_falsas)
    assert _retrato(banco) == retomada


def test_a_retomada_deixa_a_queda_visivel_na_freshness(banco, tmp_raw):
    """O outro lado de `test_retomada_produz_o_mesmo_banco`, e a parte que NAO pode ser igual.

    O plano pede que a retomada produza o mesmo banco. Isso vale para o dado; nao vale, e nao deve
    valer, para `freshness`: a rodada que atravessou uma queda tem de deixar a queda legivel depois
    de convergir, senao um backfill que caiu tres vezes e terminou verde fica indistinguivel de um
    que nunca caiu, e era justamente isso que `freshness` existe para mostrar.
    """
    cliente = ClienteFalso()
    backfill.executar(banco, cliente, eras=[2018], unidades=_unidades_que_falham_na_era(2018))
    backfill.executar(banco, cliente, eras=[2018], unidades=_unidades_falsas)
    assert banco.execute(
        "select status from coleta where fonte = 'tse_cdn'").fetchone() == ("ok",)
    assert banco.execute(
        "select concluida_em is not null, falhas from backfill_estado where etapa = 'tse'"
    ).fetchone() == (True, 0)
    # convergiu, e a queda continua la
    assert banco.execute(
        "select ultima_coleta_ok > ultimo_erro, ultimo_erro_msg like '%%504%%' "
        "from freshness where fonte = 'tse_cdn'").fetchone() == (True, True)


def test_etapa_concluida_e_saltada_e_a_que_falhou_e_tentada_de_novo(banco, tmp_raw):
    """A razao de a chave ser (era, etapa) e nao (era): a era andou, UMA etapa dela caiu."""
    cliente = ClienteFalso()
    primeira = backfill.executar(banco, cliente, eras=[2026],
                                 unidades=_unidades_que_falham_na_era(2026))
    assert banco.execute(
        "select etapa, concluida_em is not null, falhas from backfill_estado "
        "where era = 2026 order by etapa").fetchall() == [("senado", True, 0), ("tse", False, 1)]
    assert primeira.etapas_saltadas == 0

    segunda = backfill.executar(banco, cliente, eras=[2026], unidades=_unidades_falsas)
    assert segunda.etapas_saltadas == 1                      # a do Senado, que ja concluiu
    assert segunda.unidades_ok == 1                          # so a do TSE rodou de novo
    assert banco.execute(
        "select count(*) from backfill_estado where era = 2026 and concluida_em is not null"
    ).fetchone() == (2,)


def test_o_estado_da_retomada_sobrevive_a_queda_do_processo(dsn_concorrencia, sql_dir, tmp_raw):
    """A retomada so e retomada se o estado estiver COMMITADO quando a maquina cair.

    A fixture `conn` nao serve para medir isto: ela desfaz tudo por rollback, entao qualquer desenho
    passaria. Aqui o banco e proprio e commitado, a primeira conexao e DESFEITA SEM COMMIT (que e o
    que uma queda de processo faz), e a segunda tem de encontrar o estado. Com uma transacao unica
    para a rodada inteira, um backfill de 15 eras interrompido perderia o estado de todas elas.

    A conexao e aberta como o `cli` a abre (`autocommit = True`), e por isso: toda escrita do projeto
    ja esta enquadrada no proprio `with conn.transaction()`, e e o autocommit que faz cada um desses
    blocos virar um BEGIN/COMMIT de verdade em vez de savepoint dentro de uma transacao implicita
    que nunca fecha. Foi este teste que mediu a diferenca.
    """
    import psycopg
    cliente = ClienteFalso()
    with psycopg.connect(dsn_concorrencia, autocommit=True) as primeira:
        db.migrate(primeira, sql_dir)
        backfill.executar(primeira, cliente, eras=[2026],
                          unidades=_unidades_que_falham_na_era(2026))
        primeira.rollback()      # a queda: nada do que ficou pendente e commitado
    with psycopg.connect(dsn_concorrencia) as segunda:
        assert segunda.execute(
            "select etapa, concluida_em is not null, falhas from backfill_estado "
            "where era = 2026 order by etapa").fetchall() == [("senado", True, 0), ("tse", False, 1)]
        assert segunda.execute(
            "select count(*) from coleta where status = 'erro'").fetchone() == (1,)
        assert segunda.execute(
            "select ultimo_erro is not null from freshness where fonte = 'tse_cdn'").fetchone() == (True,)


def test_segunda_rodada_sem_nada_a_fazer_nao_chama_a_fonte(banco, tmp_raw):
    cliente = ClienteFalso()
    backfill.executar(banco, cliente, eras=[2026], unidades=_unidades_falsas)
    chamadas = len(cliente.chamadas)
    r = backfill.executar(banco, cliente, eras=[2026], unidades=_unidades_falsas)
    assert len(cliente.chamadas) == chamadas                 # nenhuma rede
    assert r.etapas_saltadas == 2 and r.unidades_ok == 0


def test_refazer_ignora_o_estado_e_recoleta(banco, tmp_raw):
    cliente = ClienteFalso()
    backfill.executar(banco, cliente, eras=[2026], unidades=_unidades_falsas)
    chamadas = len(cliente.chamadas)
    r = backfill.executar(banco, cliente, eras=[2026], unidades=_unidades_falsas, refazer=True)
    assert len(cliente.chamadas) > chamadas
    assert r.etapas_saltadas == 0


# ------------------------------------------------------------------------------------------------
# Ruling 113: a retomada e por UNIDADE, porque o conjunto de unidades de tres etapas nao e fixo
# ------------------------------------------------------------------------------------------------
def test_unidade_nova_em_etapa_concluida_e_coletada_e_as_antigas_nao(banco, tmp_raw):
    """A forma e da CHAVE da etapa, e existe em tres: `senado_por_parlamentar`, `blocos` e
    `camara_legislaturas`.

    O conjunto de `blocos` sai de `camara.BLOCOS_COM_RECURSO` e o de `camara_legislaturas` de
    `LEGISLATURAS_MEDIDAS`. Se uma dessas listas crescer numa tarefa futura, a etapa ja esta marcada
    concluida e o item novo nunca e coletado, EM SILENCIO. Medir a orquestracao com uma etapa que
    cresce cobre as tres de uma vez, que e o nivel em que o defeito mora.
    """
    cliente = ClienteFalso()
    quantas = {"n": 1}

    def registro(era):
        return [backfill.Etapa("etapa_que_cresce", [
            _unidade_de_teste(camara.FONTE_API, f"bloco_{i}", era) for i in range(quantas["n"])])]

    primeira = backfill.executar(banco, cliente, eras=[backfill.ERA_DA_BASE], unidades=registro)
    assert primeira.unidades_ok == 1 and primeira.etapas_saltadas == 0
    quantas["n"] = 3
    segunda = backfill.executar(banco, cliente, eras=[backfill.ERA_DA_BASE], unidades=registro)
    assert segunda.etapas_saltadas == 0            # a etapa concluida NAO foi saltada as cegas
    assert segunda.unidades_ok == 2                # e so as duas novas foram a fonte
    assert [url for _, url in cliente.chamadas[1:]] == [
        "https://exemplo.invalido/camara_api/bloco_1",
        "https://exemplo.invalido/camara_api/bloco_2"]
    # terceira rodada, nada novo: a etapa volta a ser saltada inteira, que e o caso normal
    terceira = backfill.executar(banco, cliente, eras=[backfill.ERA_DA_BASE], unidades=registro)
    assert terceira.etapas_saltadas == 1 and terceira.unidades_ok == 0
    assert len(cliente.chamadas) == 3              # nenhuma chamada nova


def test_as_listas_de_blocos_e_legislaturas_que_crescem_voltam_a_ser_pendentes(banco, tmp_raw, monkeypatch):
    """Os outros dois casos do achado 3, pelo registro REAL `unidades_da_base`.

    Aqui nao existe instrucao impressa para executar, e e por isso que a prova tem esta forma: o
    conjunto de `blocos` vem de `camara.BLOCOS_COM_RECURSO` e o de `camara_legislaturas` de
    `LEGISLATURAS_MEDIDAS`, duas CONSTANTES. O gatilho e mais lento que o do Senado (precisa de uma
    tarefa futura crescer a lista) e o efeito e o mesmo: a etapa esta marcada concluida e o item novo
    nunca e coletado, em silencio. Na base real as duas estao `concluida`.

    O que isto mede: depois de as duas listas crescerem, e `_sem_copia_valida` que devolve so a
    unidade nova, e e por isso que a etapa concluida volta a rodar apenas para ela.
    """
    monkeypatch.setattr(camara, "BLOCOS_COM_RECURSO", {1})
    monkeypatch.setattr(backfill, "LEGISLATURAS_MEDIDAS", (57,))
    etapas = {e.nome: e for e in backfill.unidades_da_base()}
    for nome in ("blocos", "camara_legislaturas"):
        for unidade in etapas[nome].unidades:
            raw.gravar(banco, unidade.fonte, unidade.recurso, unidade.url,
                       pl.DataFrame({"a": ["1"]}))
        assert backfill._sem_copia_valida(banco, etapas[nome].unidades) == []

    monkeypatch.setattr(camara, "BLOCOS_COM_RECURSO", {1, 2})
    monkeypatch.setattr(backfill, "LEGISLATURAS_MEDIDAS", (56, 57))
    crescidas = {e.nome: e for e in backfill.unidades_da_base()}
    assert [u.recurso for u in backfill._sem_copia_valida(banco, crescidas["blocos"].unidades)] == [
        camara.recurso_bloco(2)]
    assert [u.recurso for u in backfill._sem_copia_valida(
        banco, crescidas["camara_legislaturas"].unidades)] == [
        camara.recurso_deputados_legislatura(56)]


def test_unidades_da_etapa_e_o_tamanho_dela_e_nao_o_da_tentativa(banco, tmp_raw):
    """Achado novo 4: o numero PUBLICADO passou a mentir quando a retomada ficou por unidade.

    Medido pelo revisor: etapa que conclui com 2 unidades, uma 3a aparece e falha, e o relatorio
    imprimia "a etapa tem 1 unidade e 1 falhou" numa etapa de TRES, porque `a_rodar` virou um
    subconjunto com o Ruling 113. O comentario da coluna na 026 promete o tamanho da ETAPA, e e o
    tamanho da etapa que `ETAPA DO BACKFILL PARADA` publica. Numero publicado que mente e pior que
    numero nao publicado.

    Este teste existe porque a MUTACAO o pediu: o conserto do numero sobreviveu a suite inteira
    (`n4a`, 112 passed) antes dele.
    """
    cliente = ClienteFalso()
    quantas = {"n": 2}

    def registro(era):
        return [backfill.Etapa("etapa_que_cresce", [
            _unidade_de_teste(camara.FONTE_API, f"bloco_{i}", era) for i in range(quantas["n"])])]

    backfill.executar(banco, cliente, eras=[backfill.ERA_DA_BASE], unidades=registro)
    assert banco.execute(
        "select unidades, falhas, concluida_em is not null from backfill_estado").fetchone() == (
        2, 0, True)
    # a 3a unidade aparece e CAI: a etapa TEM tres, e so a nova rodou
    quantas["n"] = 3
    cliente.derrubar(camara.FONTE_API)
    backfill.executar(banco, cliente, eras=[backfill.ERA_DA_BASE], unidades=registro)
    assert banco.execute(
        "select unidades, falhas, concluida_em is not null from backfill_estado").fetchone() == (
        3, 1, False)
    # e e esse numero que o relatorio imprime
    assert [(u, f) for _, _, u, f, _ in backfill.etapas_paradas(banco)] == [(3, 1)]


def test_unidade_que_falhou_continua_pendente_mesmo_com_a_etapa_marcada_concluida(banco, tmp_raw):
    """Linha de `erro` nao e copia valida: a unidade que caiu segue pendente.

    Importa porque `concluida_em` e marcado por etapa e alguem pode marca-la de fora (ou um caminho
    futuro pode marcar com falha). A pendencia passa a ser propriedade do DADO, nao do estado.
    """
    cliente = ClienteFalso()
    cliente.derrubar(senado.FONTE)
    backfill.executar(banco, cliente, eras=[2026], unidades=_unidades_falsas)
    banco.execute("update backfill_estado set concluida_em = now(), falhas = 0")
    cliente.levantar(senado.FONTE)
    segunda = backfill.executar(banco, cliente, eras=[2026], unidades=_unidades_falsas)
    assert segunda.unidades_ok == 1                # a do Senado, que so tinha linha de `erro`
    assert segunda.etapas_saltadas == 1            # a do TSE, que tinha copia valida
    assert banco.execute(
        "select status from coleta where fonte = %s", (senado.FONTE,)).fetchone() == ("ok",)


class ClienteDoSenado:
    """Responde os quatro recursos por parlamentar do Senado com as amostras REAIS.

    `/senador/{codigo}`, `/mandatos`, `/filiacoes` e `/comissoes`. O codigo da amostra e trocado pelo
    pedido, porque os quatro validadores recusam corpo de outro parlamentar. Entra pelos coletores
    reais, entao o Parquet bruto que a carga le tambem e o real.

    Os dois ultimos entraram na Tarefa 13: `unidades_dependentes` passou a produzir quatro unidades
    por senador, e um cliente que respondesse o detalhe no lugar das filiacoes faria a etapa inteira
    falhar por envelope inesperado.
    """

    DETALHE = (FIXTURES / "senado_detalhe_5672.json").read_bytes()
    MANDATOS = (FIXTURES / "senado_mandatos_5672.json").read_bytes()
    FILIACOES = (FIXTURES / "senado_filiacoes_5672.json").read_bytes()
    COMISSOES = (FIXTURES / "senado_comissoes_5672.json").read_bytes()

    def __init__(self):
        self.pedidas: list[str] = []

    def para(self, fonte):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def obter(self, url, *, tipo_esperado="application/json", params=None):
        self.pedidas.append(url)
        codigo = url.rstrip("/").split("/senador/")[1].split("/")[0]
        por_sufixo = {"/mandatos": self.MANDATOS, "/filiacoes": self.FILIACOES,
                      "/comissoes": self.COMISSOES}
        amostra = next((a for sufixo, a in por_sufixo.items() if url.endswith(sufixo)), self.DETALHE)
        return amostra.replace(b'"5672"', f'"{codigo}"'.encode())


def _senador_no_banco(conn, codigo: str, coleta: int) -> int:
    pessoa = conn.execute(
        "insert into pessoa (nome_civil, coleta_id) values (%s, %s) returning id",
        (f"SENADOR {codigo} DE TESTE", coleta)).fetchone()[0]
    conn.execute(
        "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, "
        "coleta_id) values (%s, 'senado', %s, 1.0, 'fonte_direta', %s)", (pessoa, codigo, coleta))
    return pessoa


def _deputado_no_banco(conn, id_externo: str, coleta: int, legislatura: int = 57) -> int:
    """Deputado com MANDATO na legislatura: e do mandato que sai a etapa `camara_por_deputado`."""
    pessoa = conn.execute(
        "insert into pessoa (nome_civil, coleta_id) values (%s, %s) returning id",
        (f"DEPUTADO {id_externo} DE TESTE", coleta)).fetchone()[0]
    conn.execute(
        "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, "
        "coleta_id) values (%s, 'camara', %s, 1.0, 'fonte_direta', %s)", (pessoa, id_externo, coleta))
    conn.execute(
        "insert into mandato (pessoa_id, cargo, legislatura, inicio, fim, coleta_id) "
        "values (%s, 'deputado_federal', %s, '2023-02-01', '2027-01-31', %s)",
        (pessoa, legislatura, coleta))
    return pessoa


def test_o_conselho_da_lacuna_fecha_a_lacuna_quando_executado(banco, tmp_raw, monkeypatch):
    """Ruling 113, a prova do CAMINHO: instrucao que o codigo imprime tem de destravar.

    Medido na revisao, antes do conserto: a `Lacuna` acusava um senador sem data, mandava rodar
    `portal collect --dependentes && portal load`, e o comando SALTAVA a etapa (`ok = 0,
    saltadas = 1`), com a lacuna intacta. So `--refazer` coletava, isto e o operador tinha de pedir
    "refaz tudo" para obter "faz o que falta". E a forma 10 do padrao, a que nasceu na rodada 1
    desta mesma tarefa.

    Aqui a instrucao e rodada EXATAMENTE como o codigo a imprime, sem `--refazer`, e a lacuna e
    medida antes e depois.
    """
    from portal import cli
    cliente = ClienteDoSenado()
    monkeypatch.setattr(backfill, "Clientes", lambda **_: cliente)
    # a lista de senadores entra como `erro` de proposito: o que este teste exercita e a etapa
    # DEPENDENTE, e um caminho_raw inventado para a lista faria a carga morrer por outro motivo
    coleta = db.registrar_coleta(banco, senado.FONTE, senado.RECURSO_SENADORES, "u",
                                 None, "erro", None, None)
    _senador_no_banco(banco, "5672", coleta)
    assert cli.main(["collect", "--dependentes"], conexao=lambda: banco) == 0
    assert cli.main(["load"], conexao=lambda: banco) == 0
    assert backfill.lacunas(banco) == []
    assert banco.execute(
        "select concluida_em is not null from backfill_estado where etapa = %s",
        ("senado_por_parlamentar",)).fetchone() == (True,)

    # senador NOVO no banco: outra legislatura carregada, recomposicao, suplente que assumiu
    _senador_no_banco(banco, "6336", coleta)
    acusada = [l for l in backfill.lacunas(banco) if l.acionavel]
    assert [l.o_que for l in acusada] == ["1 senador(es) sem data de nascimento"]
    assert acusada[0].como_resolver.startswith("portal collect --dependentes && portal load")

    # a instrucao, rodada como o codigo a imprime
    ja_pedidas = len(cliente.pedidas)
    assert cli.main(["collect", "--dependentes"], conexao=lambda: banco) == 0
    assert cli.main(["load"], conexao=lambda: banco) == 0
    assert backfill.lacunas(banco) == []                          # a lacuna FECHOU
    assert banco.execute(
        "select nascimento is not null from pessoa p join pessoa_identificador i "
        "on i.pessoa_id = p.id where i.id_externo = '6336'").fetchone() == (True,)
    # e so as unidades do senador novo foram a fonte: a retomada e por unidade. Quatro desde a
    # Tarefa 13, que acrescentou filiacoes e comissoes ao mesmo ciclo dependente.
    assert sorted(cliente.pedidas[ja_pedidas:]) == [
        f"{senado.BASE}/senador/6336", f"{senado.BASE}/senador/6336/comissoes",
        f"{senado.BASE}/senador/6336/filiacoes", f"{senado.BASE}/senador/6336/mandatos"]


def test_era_sem_nenhuma_unidade_nao_conta_como_concluida(banco, tmp_raw):
    """Era que a fonte nao publica nao pode ficar marcada como coletada."""
    r = backfill.executar(banco, ClienteFalso(), eras=[1990], unidades=lambda era: [])
    assert r.eras_concluidas == [] and r.eras_sem_unidade == [1990]
    assert banco.execute("select count(*) from backfill_estado").fetchone() == (0,)


def test_eras_padrao_e_a_lista_inteira(banco, tmp_raw):
    vistas = []

    def registro(era):
        vistas.append(era)
        return []

    backfill.executar(banco, ClienteFalso(), unidades=registro)
    assert vistas == backfill.ERAS


# ------------------------------------------------------------------------------------------------
# Registro real de unidades
# ------------------------------------------------------------------------------------------------
def test_toda_unidade_real_declara_a_fonte_do_modulo_que_a_coleta():
    fontes = {camara.FONTE, camara.FONTE_API, senado.FONTE, tse.FONTE}
    for era in backfill.ERAS:
        for etapa in backfill.unidades_da_era(era):
            assert etapa.unidades, f"etapa {etapa.nome} da era {era} sem unidade"
            for unidade in etapa.unidades:
                assert unidade.fonte in fontes, f"{unidade.fonte} nao e fonte de nenhum modulo"
                assert unidade.url.startswith("https://")


def test_a_era_recente_tem_a_unidade_do_tse_com_a_url_do_modulo():
    unidades = [u for etapa in backfill.unidades_da_era(2026) for u in etapa.unidades]
    do_tse = [u for u in unidades if u.fonte == tse.FONTE]
    assert len(do_tse) == 1
    assert do_tse[0].recurso == "consulta_cand_2026"
    assert do_tse[0].url == tse.URL_CAND.format(ano=2026)


def test_unidades_dependentes_saem_do_banco_e_nao_do_registro_fixo(banco):
    """O ciclo coletar -> carregar -> COLETAR: `mandatos_{codigo}` precisa do codigo do parlamentar.

    Medido na base real de 2026: sem estas unidades nenhum dos 81 senadores tem data de nascimento,
    e sem data `identity.casar` nunca devolve ACEITE. Sem aceite do lado do Senado nenhum `cpf_hash`
    e provado por duas pessoas distintas, e a fusao da Tarefa 8b propoe ZERO candidatas, nao porque
    o algoritmo erre, mas porque a entrada nao foi coletada.
    """
    assert backfill.unidades_dependentes(banco) == []       # banco vazio, nada a coletar
    coleta = db.registrar_coleta(banco, senado.FONTE, senado.RECURSO_SENADORES, "u", "raw/x",
                                 "ok", 81, None)
    pessoa = banco.execute(
        "insert into pessoa (nome_civil, coleta_id) values ('ANA DE TESTE', %s) returning id",
        (coleta,)).fetchone()[0]
    banco.execute(
        "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, "
        "coleta_id) values (%s, 'senado', '5672', 1.0, 'fonte_direta', %s)", (pessoa, coleta))
    etapas = backfill.unidades_dependentes(banco)
    # so a etapa do Senado: nao ha mandato de deputado neste banco, e a etapa `camara_por_deputado`
    # sai do `mandato` das legislaturas medidas, nao do cadastro inteiro
    assert [e.nome for e in etapas] == ["senado_por_parlamentar"]
    assert [(u.fonte, u.recurso) for u in etapas[0].unidades] == [
        (senado.FONTE, "mandatos_5672"), (senado.FONTE, "detalhe_5672"),
        (senado.FONTE, "filiacoes_5672"), (senado.FONTE, "comissoes_5672")]
    # e os recursos casam com os passos de carga que os consomem, senao a coleta nao viraria nucleo
    for unidade in etapas[0].unidades:
        assert any(p.casa(unidade.fonte, unidade.recurso) for p in backfill.ORDEM_DE_CARGA)


def test_era_anterior_a_2003_nao_recebe_unidade_anual_da_camara():
    """`camara._exigir_ano` recusa ano fora do que a fonte publica, e recusa com ValueError: a
    unidade nao pode existir, senao toda era antiga grava erro que nao e erro de fonte."""
    for era in (2002, 1998, 2000, 1996, 1994, 1992, 1990):
        for etapa in backfill.unidades_da_era(era):
            assert etapa.nome != "camara_anual", f"era {era} nao devia ter etapa anual da Camara"


def test_ano_sem_eleicao_nao_recebe_unidade_do_tse():
    """`--era 2025` nao pode gravar `erro` do TSE: nao houve eleicao, e a fonte nunca foi chamada.

    Mesma regra da etapa anual da Camara. `coletar_candidatos` recusaria 2025 com ValueError antes da
    rede, e `_rodar_unidade` gravaria isso como erro da fonte; erro que nao e erro de fonte estraga o
    relatorio. O ano anual da Camara CONTINUA existindo em 2025, que e o ano impar legitimo.
    """
    nomes = [etapa.nome for etapa in backfill.unidades_da_era(2025)]
    assert "tse" not in nomes
    assert nomes == ["camara_anual"]            # o eixo anual da Camara nao depende de eleicao
    assert [e.nome for e in backfill.unidades_da_era(1991)] == []


def test_era_de_2003_em_diante_recebe_a_etapa_anual_da_camara():
    nomes = {etapa.nome for etapa in backfill.unidades_da_era(2026)}
    assert "camara_anual" in nomes


def test_a_etapa_base_vem_antes_de_toda_era_e_nao_pertence_a_eleicao_nenhuma():
    assert backfill.ERA_DA_BASE == 0
    # etapas pequenas, nao uma: o 504 de seis minutos do /blocos nao pode forcar a recoleta do
    # cadastro, e o 504 de `/lideres` (que a Tarefa 13 trouxe, e que falha na maioria das tentativas)
    # nao pode forcar a recoleta da listagem das legislaturas
    nomes = [etapa.nome for etapa in backfill.unidades_da_base()]
    assert nomes == ["base", "camara_legislaturas", "camara_por_legislatura", "blocos"]
    fontes = {u.fonte for etapa in backfill.unidades_da_base() for u in etapa.unidades}
    assert fontes == {camara.FONTE, camara.FONTE_API, senado.FONTE}


def test_a_base_tem_as_duas_legislaturas_medidas_e_um_bloco_por_recurso_curado():
    por_etapa = {etapa.nome: etapa.unidades for etapa in backfill.unidades_da_base()}
    assert [u.recurso for u in por_etapa["camara_legislaturas"]] == [
        camara.recurso_deputados_legislatura(n) for n in (56, 57)]
    # uma unidade por bloco: o 504 de um nao leva os outros, e cada um tem a sua linha de erro
    assert len(por_etapa["blocos"]) == len(camara.BLOCOS_COM_RECURSO)


def test_a_unidade_real_do_tse_chama_o_coletor_real(banco, tmp_raw, zip_amostra):
    """Ponta a ponta pela unidade real: o zip de 400 linhas tem de morrer no piso do validador real,
    e nao em cliente nenhum. E o que prova que o registro chama `tse.coletar_candidatos`."""
    class ClienteDoZip:
        fonte = tse.FONTE

        def para(self, fonte):
            return self

        def obter(self, url, *, tipo_esperado="application/json", params=None):
            assert tipo_esperado == tse.TIPO_ZIP
            return zip_amostra

    def so_o_tse(era):
        return [e for e in backfill.unidades_da_era(era) if e.nome == "tse"]

    r = backfill.executar(banco, ClienteDoZip(), eras=[2026], unidades=so_o_tse)
    assert r.unidades_com_erro == 1
    assert any("21017" not in f and "implausivel" in f for f in r.falhas), r.falhas
    assert banco.execute(
        "select status from coleta where fonte = 'tse_cdn'").fetchone() == ("erro",)


# ------------------------------------------------------------------------------------------------
# Carga: ordem, e nenhuma rede
# ------------------------------------------------------------------------------------------------
def test_load_nao_toca_a_rede(banco, tmp_raw, zip_amostra, bloquear_rede):
    with pytest.raises(RuntimeError, match="rede bloqueada"):
        socket.socket()                                   # a fixture esta de fato armada
    df = tse.parse_candidatos(zip_amostra)
    raw.gravar(banco, tse.FONTE, "consulta_cand_2026", "u", df, status="parcial")
    r = backfill.carregar_tudo(banco)
    assert r.linhas["carregar_tse_candidatos"] == 400
    assert banco.execute("select count(*) from candidatura").fetchone() == (400,)


def test_a_ordem_de_carga_respeita_as_dependencias_medidas():
    ordem = [passo.loader.__name__ for passo in backfill.ORDEM_DE_CARGA]
    def antes(a, b):
        return ordem.index(a) < ordem.index(b)
    assert antes("carregar_camara_mandatos", "carregar_votos")
    assert antes("carregar_camara_mandatos", "carregar_presenca")
    assert antes("carregar_eventos", "carregar_presenca")
    assert antes("carregar_proposicoes", "carregar_autores")
    assert antes("carregar_proposicoes", "carregar_temas")
    assert antes("carregar_camara_votacoes", "carregar_votos")
    assert antes("carregar_camara_votacoes", "carregar_orientacoes")
    assert antes("carregar_bloco", "carregar_orientacoes")
    assert antes("carregar_senado_mandatos", "carregar_senado_exercicios")
    assert antes("carregar_senado_senadores", "carregar_senado_mandatos")
    assert antes("carregar_senado_mandatos", "carregar_senado_votos")
    assert antes("carregar_camara_deputados", "carregar_camara_mandatos")


def test_todo_passo_de_carga_casa_com_exatamente_um_recurso_coletado():
    """Nenhum (fonte, recurso) pode casar com dois passos: a carga iria duas vezes no mesmo corpo."""
    amostras = [
        (camara.FONTE, camara.RECURSO), (camara.FONTE, camara.RECURSO_LEGISLATURAS),
        (camara.FONTE, "votos_2026"), (camara.FONTE, "votacoes_2026"),
        (camara.FONTE, "orientacoes_2026"), (camara.FONTE, "eventos_2026"),
        (camara.FONTE, "presenca_2026"), (camara.FONTE, "proposicoes_2026"),
        (camara.FONTE, "autores_2026"), (camara.FONTE, "temas_2026"),
        (camara.FONTE_API, "deputados_legislatura_57"), (camara.FONTE_API, "bloco_1"),
        (senado.FONTE, senado.RECURSO_SENADORES), (senado.FONTE, "senadores_legislatura_57"),
        (senado.FONTE, "mandatos_5672"), (senado.FONTE, "detalhe_5672"),
        (senado.FONTE, "votacoes_2026-01-01_2026-12-31"), (tse.FONTE, "consulta_cand_2026"),
    ]
    for fonte, recurso in amostras:
        casam = [p.loader.__name__ for p in backfill.ORDEM_DE_CARGA if p.casa(fonte, recurso)]
        if (fonte, recurso) in backfill.RECURSOS_SO_DE_COMPANHEIRO:
            # `legislaturas.csv` nao tem passo proprio: `carregar_camara_mandatos` o le JUNTO com a
            # listagem da legislatura, porque a listagem nao traz datas
            esperado = 0
        elif recurso.startswith("mandatos_"):
            # casa com dois passos de proposito: mandato e exercicio saem do mesmo corpo
            esperado = 2
        else:
            esperado = 1
        assert len(casam) == esperado, f"{fonte}/{recurso} casou com {casam}"


def test_o_recurso_de_companheiro_nao_e_recusado_pela_carga(banco, tmp_raw):
    """Recurso sem passo proprio nao pode cair na recusa de "nenhum passo de carga"."""
    db.registrar_coleta(banco, camara.FONTE, camara.RECURSO_LEGISLATURAS, "u", "raw/x", "ok", 58, None)
    assert backfill.carregar_tudo(banco).coletas_carregadas == 0


def test_carga_ignora_coleta_com_status_erro(banco, tmp_raw):
    db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2026", "u", None, "erro", None, None)
    r = backfill.carregar_tudo(banco)
    assert r.coletas_carregadas == 0 and r.linhas == {}


def test_carga_recusa_recurso_que_nenhum_passo_conhece(banco, tmp_raw):
    db.registrar_coleta(banco, "fonte_nova", "coisa", "u", "raw/x", "ok", 1, None)
    with pytest.raises(LookupError, match="nenhum passo de carga"):
        backfill.carregar_tudo(banco)


# ------------------------------------------------------------------------------------------------
# Ruling 110: o corte de legislatura e declaracao no codigo, nao nota de relatorio
# ------------------------------------------------------------------------------------------------
def _legislaturas_no_disco(conn, janelas: list[tuple[int, str, str]]) -> int:
    """Grava um `legislaturas.csv` bruto com as janelas pedidas, como a fonte o publica."""
    df = pl.DataFrame({
        "idLegislatura": [str(n) for n, _, _ in janelas],
        "dataInicio": [i for _, i, _ in janelas],
        "dataFim": [f for _, _, f in janelas],
    })
    return raw.gravar(conn, camara.FONTE, camara.RECURSO_LEGISLATURAS, "u", df)


JANELAS_REAIS = [(55, "2015-02-01", "2019-01-31"), (56, "2019-02-01", "2023-01-31"),
                 (57, "2023-02-01", "2027-01-31")]


def test_legislaturas_que_cobrem_sai_do_arquivo_e_nao_de_aritmetica(banco, tmp_raw):
    _legislaturas_no_disco(banco, JANELAS_REAIS)
    assert backfill.legislaturas_que_cobrem(banco, 2018) == [55]
    assert backfill.legislaturas_que_cobrem(banco, 2026) == [57]
    # ano de virada e coberto por DUAS: a legislatura muda em fevereiro, nao em janeiro
    assert backfill.legislaturas_que_cobrem(banco, 2019) == [55, 56]
    assert backfill.legislaturas_que_cobrem(banco, 2030) == []


def test_sem_o_arquivo_de_legislaturas_nao_inventa_numero(banco, tmp_raw):
    assert backfill.legislaturas_que_cobrem(banco, 2018) == []


def test_carga_recusa_ano_sem_mandato_e_nomeia_a_legislatura_e_o_comando(banco, tmp_raw):
    """O preco medido de nao fazer isso: 45568 votos de 2018 reprovados linha por linha.

    O operador nao precisa saber que 45568 votos falharam; precisa saber que falta a legislatura 55.
    """
    _legislaturas_no_disco(banco, JANELAS_REAIS)
    db.registrar_coleta(banco, camara.FONTE, "votos_2018", "u", "raw/x", "ok", 45568, None)
    with pytest.raises(LookupError) as erro:
        backfill.carregar_tudo(banco)
    mensagem = str(erro.value)
    assert "2018" in mensagem and "55" in mensagem
    assert "collect --legislatura 55" in mensagem        # a mensagem diz COMO obter


def test_com_continuar_o_ano_sem_mandato_sai_da_carga_em_vez_de_reprovar_linha_a_linha(banco, tmp_raw):
    _legislaturas_no_disco(banco, JANELAS_REAIS)
    db.registrar_coleta(banco, camara.FONTE, "presenca_2018", "u", "raw/x", "ok", 1, None)
    resumo = backfill.carregar_tudo(banco, parar_no_erro=False)
    assert resumo.coletas_carregadas == 0
    assert any("legislatura" in f for f in resumo.falhas)
    assert "carregar_presenca" not in resumo.linhas      # nao tentou, e nao reprovou 1515 eventos


def test_ano_com_mandato_carregado_passa_sem_reclamar(banco, tmp_raw):
    _legislaturas_no_disco(banco, JANELAS_REAIS)
    coleta = db.registrar_coleta(banco, camara.FONTE, "votos_2026", "u", "raw/x", "ok", 1, None)
    pessoa = banco.execute(
        "insert into pessoa (nome_civil, coleta_id) values ('ANA DE TESTE', %s) returning id",
        (coleta,)).fetchone()[0]
    banco.execute(
        "insert into mandato (pessoa_id, cargo, legislatura, inicio, fim, coleta_id) "
        "values (%s, 'deputado_federal', 57, '2023-02-01', '2027-01-31', %s)", (pessoa, coleta))
    assert backfill.lacunas_de_mandato(banco, [2026]) == {}


def _mandato_de_deputado(conn, legislatura: int, inicio: str, fim: str, nome="ANA DE TESTE") -> None:
    coleta = conn.execute("select id from coleta order by id limit 1").fetchone()[0]
    pessoa = conn.execute(
        "insert into pessoa (nome_civil, coleta_id) values (%s, %s) returning id",
        (nome, coleta)).fetchone()[0]
    conn.execute(
        "insert into mandato (pessoa_id, cargo, legislatura, inicio, fim, coleta_id) "
        "values (%s, 'deputado_federal', %s, %s, %s, %s)", (pessoa, legislatura, inicio, fim, coleta))


def test_ano_de_virada_precisa_das_duas_legislaturas_que_o_cobrem(banco, tmp_raw):
    """Ruling 114: a guarda passou a exigir cobertura da JANELA de CADA legislatura do ano.

    Isto MUDOU, e mudou para mais forte. Antes, um mandato da 56 (de fevereiro de 2019 em diante)
    fazia 2019 INTEIRO contar como coberto, e janeiro de 2019, que pertence a legislatura 55, ficava
    sem mandato nenhum: um voto de 2019-01-15 caia na pos-condicao linha a linha, que e o beco que o
    Ruling 110 existe para remover. A afirmacao antiga ("fevereiro em diante ja cobre o ano") era a
    crenca fraca, nao uma medicao.

    Custo, medido: as ERAS sao todas PARES e a virada de legislatura e sempre em ano IMPAR (2015,
    2019, 2023, 2027), entao nenhuma era do backfill alcanca este caso. Quem o alcanca e
    `collect --ano 2019`, pelo eixo anual da Camara, e ai a exigencia esta certa.
    """
    _legislaturas_no_disco(banco, JANELAS_REAIS)
    db.registrar_coleta(banco, camara.FONTE, "votos_2019", "u", "raw/x", "ok", 1, None)
    _mandato_de_deputado(banco, 56, "2019-02-01", "2023-01-31")
    # a 56 cobre de fevereiro em diante; janeiro de 2019 e da 55, e ela nao esta carregada
    assert backfill.lacunas_de_mandato(banco, [2019]) == {2019: [55]}
    assert backfill.lacunas_de_mandato(banco, [2018]) == {2018: [55]}
    # com as duas carregadas, o ano de virada fecha
    _mandato_de_deputado(banco, 55, "2015-02-01", "2019-01-31", nome="BIA DE TESTE")
    assert backfill.lacunas_de_mandato(banco, [2019]) == {}
    assert backfill.lacunas_de_mandato(banco, [2018]) == {}


def test_mandato_que_cobre_so_parte_do_ano_nao_satisfaz_a_guarda(banco, tmp_raw):
    """Ruling 114: a guarda pergunta se a JANELA esta coberta, nao se existe mandato tocando o ano.

    A mensagem sempre afirmou "2018 precisa da legislatura [55]", e a guarda antiga so perguntava se
    EXISTE um mandato de deputado tocando um dia do ano: um mandato de tres meses satisfazia o ano
    inteiro, e o operador recebia a falha linha a linha da pos-condicao em vez da frase.

    Nenhum carregador de hoje produz este mandato parcial, e e por isso que ele e plantado a mao:
    `carregar_camara_mandatos` grava o TERMO INTEIRO da legislatura para todo deputado, lido do
    `legislaturas.csv`. E a Tarefa 13, com `condicao` e o exercicio do `/historico`, que o torna
    real.
    """
    _legislaturas_no_disco(banco, JANELAS_REAIS)
    db.registrar_coleta(banco, camara.FONTE, "votos_2018", "u", "raw/x", "ok", 1, None)
    _mandato_de_deputado(banco, 55, "2018-01-01", "2018-03-31", nome="SUPLENTE DE TESTE")
    assert backfill.lacunas_de_mandato(banco, [2018]) == {2018: [55]}
    # o termo inteiro, que e o que a Camara grava hoje, satisfaz
    banco.execute("update mandato set inicio = '2015-02-01', fim = '2019-01-31'")
    assert backfill.lacunas_de_mandato(banco, [2018]) == {}


def test_a_lacuna_nomeia_a_legislatura_mesmo_com_um_mandato_curto_dela_carregado(banco, tmp_raw):
    """Mandato curto de 2016 na legislatura 55 nao faz 2018 contar como coberto.

    A rodada 1 removeu daqui um filtro de "legislatura ja carregada" e registrou que ele MENTIA, com
    este exemplo. Conferido no Ruling 114: a justificativa nao se sustenta com os carregadores de
    hoje, porque o mandato da Camara e sempre o TERMO INTEIRO da legislatura e o unico escritor de
    janela curta e o do Senado, que o filtro de cargo ja exclui. O filtro era INERTE, nao mentiroso;
    remove-lo continua certo porque ele nao ajudava. O que defende o comportamento hoje e a guarda
    por JANELA, e e ela que este teste mede: o mandato plantado nao cobre dia nenhum de 2018.
    """
    _legislaturas_no_disco(banco, [(55, "2015-02-01", "2019-01-31")])
    db.registrar_coleta(banco, camara.FONTE, "votos_2018", "u", "raw/x", "ok", 1, None)
    _mandato_de_deputado(banco, 55, "2016-01-01", "2016-03-31", nome="SUPLENTE DE TESTE")
    assert backfill.lacunas_de_mandato(banco, [2018]) == {2018: [55]}
    with pytest.raises(LookupError, match="legislatura 55"):
        backfill.carregar_tudo(banco)


def test_coletar_a_legislatura_e_carregar_na_mesma_rodada_destrava_o_ano(banco, tmp_raw):
    """Achado 4 (B3): a POSICAO da conferencia de legislatura e propriedade, e nada a defendia.

    E o defeito que a rodada 1 achou rodando o fluxo do operador: conferindo ANTES do laco, a carga
    recusava por falta da legislatura 55 e nunca chegava a carregar os mandatos da legislatura 55
    que o operador acabara de coletar, entao seguir a instrucao da mensagem nao destravava nada. O
    conserto foi mover a checagem para DENTRO do laco, onde os passos de mandato ja rodaram, e
    recolocar a pre-computacao antes do laco sobrevivia a suite inteira com 718 passed.

    Aqui as duas coletas entram na MESMA rodada de `carregar_tudo`, que e exatamente o que a
    instrucao manda fazer: `portal collect --legislatura 55` e `portal load`.
    """
    _legislaturas_no_disco(banco, JANELAS_REAIS)
    raw.gravar(banco, camara.FONTE, camara.RECURSO, "u", pl.DataFrame({
        "uri": ["https://dadosabertos.camara.leg.br/api/v2/deputados/1"],
        "nome": ["ANA"], "nomeCivil": ["ANA DE TESTE"], "dataNascimento": ["1957-09-29"],
        "ufNascimento": ["SP"], "municipioNascimento": ["SAO PAULO"], "siglaSexo": ["F"]}))
    raw.gravar(banco, camara.FONTE_API, camara.recurso_deputados_legislatura(55), "u",
               pl.DataFrame({"id": ["1"], "siglaUf": ["SP"], "siglaPartido": ["P"],
                             "idLegislatura": ["55"]}))
    # `votos_2018` vazio: o que este teste mede e a GUARDA, nao a carga de voto
    raw.gravar(banco, camara.FONTE, "votos_2018", "u", pl.DataFrame({
        "idVotacao": [], "deputado_id": [], "voto": [], "deputado_siglaPartido": [],
        "deputado_siglaUf": [], "dataHoraVoto": []}, schema={
        "idVotacao": pl.String, "deputado_id": pl.String, "voto": pl.String,
        "deputado_siglaPartido": pl.String, "deputado_siglaUf": pl.String,
        "dataHoraVoto": pl.String}))
    # a instrucao do operador, numa rodada so, SEM --continuar: tem de passar
    resumo = backfill.carregar_tudo(banco)
    assert resumo.linhas["carregar_camara_mandatos"] == 1
    assert "carregar_votos" in resumo.linhas          # chegou ao passo, em vez de recusar antes
    assert backfill.lacunas_de_mandato(banco, [2018]) == {}


# ------------------------------------------------------------------------------------------------
# Achado 8: as duas fontes implementadas que o entrypoint nao alcancava
# ------------------------------------------------------------------------------------------------
def test_toda_fonte_implementada_tem_porta_no_entrypoint(banco, tmp_raw, monkeypatch):
    """A medicao do achado 8, virada em teste: coletor sem porta e dado que nunca chega.

    Medido na base real antes do conserto: `votacao` tinha 17549 linhas da Camara e NENHUMA do
    Senado, e `senado_api` tinha zero `votacoes_*` e zero `senadores_legislatura_*`, depois de
    rodarem todas as portas que o `cli` oferecia. `ORDEM_DE_CARGA` ja tinha passo para os dois.

    `camara.coletar_blocos` fica de fora de proposito e e o unico: a base usa a lista curada
    `BLOCOS_COM_RECURSO`, bloco a bloco, para o 504 de um bloco nao levar os outros.

    COMO ELE MEDE, e a primeira versao disto nao media: cada `coletar_*` dos tres modulos de fonte e
    trocado por um gravador, os registros sao montados DEPOIS (a `Unidade` guarda a funcao, entao a
    troca tem de vir antes) e cada unidade e CHAMADA. O que sobra em `coletores - chamados` e a lista
    de coletores sem porta, comparada contra a unica excecao deliberada.

    A primeira versao calculava `coletores` e nunca o comparava; asseverava `votacoes_` num conjunto
    que tem `votacoes_2026` da CAMARA (entao esvaziar a porta do Senado sobrevivia); e fechava com
    `"camara.coletar_blocos" in coletores`, tautologia sobre o conjunto que ela mesma acabara de
    construir. Coletor novo sem porta nenhuma SOBREVIVIA, que e exatamente o caso que o nome promete.
    Um teste declarativo que nao declara nada e pior que a ausencia dele: a Tarefa 12 herdaria a
    confianca sem a guarda.
    """
    import inspect
    chamados = set()
    coletores = set()
    for modulo in (camara, senado, tse):
        nome_do_modulo = modulo.__name__.rsplit(".", 1)[-1]
        for nome, funcao in inspect.getmembers(modulo, inspect.isfunction):
            if not nome.startswith("coletar_") or funcao.__module__ != modulo.__name__:
                continue
            qualificado = f"{nome_do_modulo}.{nome}"
            coletores.add(qualificado)
            monkeypatch.setattr(
                modulo, nome,
                (lambda q: lambda *a, **k: chamados.add(q))(qualificado))
    # `ANUAIS_DA_CAMARA` e CONSTANTE DE MODULO: ela guarda os oito coletores anuais desde o import do
    # `backfill`, antes de qualquer troca, entao trocar o atributo do modulo da fonte nao a alcanca.
    # Sem esta linha os oito aparecem como chamados de verdade e o teste sai para a rede.
    monkeypatch.setattr(backfill, "ANUAIS_DA_CAMARA", tuple(
        (nome, url, recurso, getattr(camara, coletor.__name__))
        for nome, url, recurso, coletor in backfill.ANUAIS_DA_CAMARA))
    # um senador e um deputado no banco, senao o registro dependente vem vazio e os coletores por
    # parlamentar apareceriam como "sem porta" por falta de ENTRADA, nao por falta de porta. O
    # deputado precisa de MANDATO numa legislatura medida: e dele que sai `camara_por_deputado`
    coleta = db.registrar_coleta(banco, senado.FONTE, senado.RECURSO_SENADORES, "u", "raw/x",
                                 "ok", 1, None)
    _senador_no_banco(banco, "5672", coleta)
    _deputado_no_banco(banco, "204426", coleta)
    registros = (
        backfill.unidades_da_base() + backfill.unidades_dependentes(banco)
        + backfill.unidades_de_legislatura([55]) + backfill.unidades_da_era(2026)
        + backfill.unidades_de_votacao_do_senado(date(2025, 1, 1), date(2025, 12, 31))
        + backfill.unidades_de_legislatura_do_senado([57])
    )
    for etapa in registros:
        for unidade in etapa.unidades:
            unidade.coletar(banco, None)
    # 19 antes da Tarefa 13, que acrescentou sete coletores: orgaos, lideres, historico e
    # orgaos_deputados na Camara, filiacoes, comissoes e liderancas no Senado
    assert len(coletores) == 26, coletores        # o conjunto medido, para a conta nao andar sozinha
    assert coletores - chamados == {"camara.coletar_blocos"}


def test_unidade_de_votacao_do_senado_casa_com_o_passo_de_carga(banco):
    etapas = backfill.unidades_de_votacao_do_senado(date(2025, 4, 1), date(2025, 12, 31))
    assert [e.nome for e in etapas] == ["senado_votacoes_20250401_20251231"]
    unidade = etapas[0].unidades[0]
    assert (unidade.fonte, unidade.recurso) == (senado.FONTE, "votacoes_20250401_20251231")
    assert unidade.url.endswith("/votacao")
    assert any(p.casa(unidade.fonte, unidade.recurso) for p in backfill.ORDEM_DE_CARGA)


def test_janela_invalida_do_senado_nao_vira_unidade_nem_erro_de_fonte(banco, tmp_raw):
    """Erro que nao e erro de fonte estraga o relatorio que esta tarefa existe para produzir.

    A regra do limite de 1 ano tem UMA definicao, em `senado.exigir_janela_de_votacao`, e a unidade
    nem chega a existir: ela gravaria `coleta` com `erro` dizendo que a fonte caiu quando a fonte
    nunca foi chamada.
    """
    for inicio, fim in [(date(2025, 5, 2), date(2025, 5, 1)), (date(2025, 1, 1), date(2026, 1, 2))]:
        with pytest.raises(ValueError, match="intervalo"):
            backfill.unidades_de_votacao_do_senado(inicio, fim)
    assert banco.execute("select count(*) from coleta").fetchone() == (0,)


def test_unidade_de_legislatura_do_senado_casa_com_o_passo_de_carga(banco):
    etapas = backfill.unidades_de_legislatura_do_senado([57, 56])
    assert [e.nome for e in etapas] == ["senado_legislatura_56", "senado_legislatura_57"]
    for etapa in etapas:
        unidade = etapa.unidades[0]
        assert unidade.fonte == senado.FONTE
        assert unidade.recurso.startswith(senado.RECURSO_LEGISLATURA_PREFIXO)
        assert any(p.casa(unidade.fonte, unidade.recurso) for p in backfill.ORDEM_DE_CARGA)


def test_cli_collect_senado_votacoes_coleta_a_janela(banco, tmp_raw, monkeypatch):
    from portal import cli
    provedor = ProvedorFalso()
    monkeypatch.setattr(backfill, "Clientes", lambda **_: provedor)
    monkeypatch.setattr(senado, "coletar_votacoes", lambda conn, cliente, inicio, fim: raw.gravar(
        conn, senado.FONTE, senado.recurso_votacoes(inicio, fim), "u", pl.DataFrame({"a": ["1"]})))
    assert cli.main(["collect", "--senado-votacoes", "2025-01-01", "2025-12-31"],
                    conexao=lambda: banco) == 0
    assert banco.execute("select fonte, recurso from coleta").fetchall() == [
        (senado.FONTE, "votacoes_20250101_20251231")]


def test_cli_collect_senado_legislatura_coleta_a_listagem(banco, tmp_raw, monkeypatch):
    from portal import cli
    provedor = ProvedorFalso()
    monkeypatch.setattr(backfill, "Clientes", lambda **_: provedor)
    monkeypatch.setattr(senado, "coletar_senadores_legislatura",
                        lambda conn, cliente, n: raw.gravar(
                            conn, senado.FONTE, senado.recurso_senadores_legislatura(n), "u",
                            pl.DataFrame({"a": ["1"]})))
    assert cli.main(["collect", "--senado-legislatura", "57"], conexao=lambda: banco) == 0
    assert banco.execute("select recurso from coleta").fetchall() == [("senadores_legislatura_57",)]


def test_cli_collect_senado_votacoes_com_janela_invalida_explica_em_vez_de_estourar(banco, capsys):
    from portal import cli
    assert cli.main(["collect", "--senado-votacoes", "2025-01-01", "2026-01-02"],
                    conexao=lambda: banco) == 1
    assert "passa de 1 ano" in capsys.readouterr().err


def test_unidades_de_legislatura_pedem_o_recurso_que_a_carga_consome(banco):
    etapas = backfill.unidades_de_legislatura([55, 54])
    assert [e.nome for e in etapas] == ["camara_legislatura_54", "camara_legislatura_55"]
    for etapa in etapas:
        unidade = etapa.unidades[0]
        assert unidade.fonte == camara.FONTE_API
        assert any(p.casa(unidade.fonte, unidade.recurso) for p in backfill.ORDEM_DE_CARGA)


# ------------------------------------------------------------------------------------------------
# O que o portal NAO sabe: lacunas de etapa, com numero
# ------------------------------------------------------------------------------------------------
def test_lacuna_acusa_senador_sem_data_de_nascimento_com_numero(banco, tmp_raw):
    """Sem `collect --dependentes` os 81 senadores ficam sem data e a fusao propoe zero, em silencio."""
    coleta = db.registrar_coleta(banco, senado.FONTE, senado.RECURSO_SENADORES, "u", "raw/x",
                                 "ok", 81, None)
    for i in range(3):
        pessoa = banco.execute(
            "insert into pessoa (nome_civil, coleta_id) values (%s, %s) returning id",
            (f"SENADOR {i} DE TESTE", coleta)).fetchone()[0]
        banco.execute(
            "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, "
            "coleta_id) values (%s, 'senado', %s, 1.0, 'fonte_direta', %s)",
            (pessoa, str(5000 + i), coleta))
    achadas = backfill.lacunas(banco)
    senadores = [l for l in achadas if "senador(es) sem data de nascimento" in l.o_que]
    assert len(senadores) == 1
    assert senadores[0].quantas == 3 and senadores[0].acionavel is True
    assert "collect --dependentes" in senadores[0].como_resolver


def test_lacuna_da_fonte_nao_e_confundida_com_etapa_esquecida(banco, tmp_raw):
    """Pessoa da Camara sem data e propriedade da fonte: nenhum comando conserta, e ela diz isso."""
    coleta = db.registrar_coleta(banco, camara.FONTE, camara.RECURSO, "u", "raw/x", "ok", 1, None)
    pessoa = banco.execute(
        "insert into pessoa (nome_civil, coleta_id) values ('ANA DE TESTE', %s) returning id",
        (coleta,)).fetchone()[0]
    banco.execute(
        "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, "
        "coleta_id) values (%s, 'camara', '1', 1.0, 'fonte_direta', %s)", (pessoa, coleta))
    da_camara = [l for l in backfill.lacunas(banco) if "Camara" in l.o_que]
    assert len(da_camara) == 1 and da_camara[0].acionavel is False


def test_lacuna_publica_a_candidatura_sem_data_e_as_anuladas_separadas(banco, tmp_raw):
    """Achado 5: o numero que o Ruling 111 criou e que `grep` nao achava sendo lido em `src/`.

    O comentario da migracao 027 diz, por extenso, que `datas_anuladas` "e a perda de aceite que a
    data anulada custa". A irma dele (pessoa da Camara sem data) e publicada desde a rodada 1, e esta
    nao era: na base real sao 488 candidaturas sem data, 47 delas por anulacao, e nenhum comando as
    mostrava. As duas partes vem na MESMA lacuna porque a anulada e um subconjunto da outra.
    """
    coleta = db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2026", "u", "raw/x", "ok", 3, None)
    banco.execute("update coleta set datas_anuladas = 2 where id = %s", (coleta,))
    for i, nascimento in enumerate([None, None, "1990-02-01"]):
        banco.execute(
            "insert into candidatura (ano, turno, cargo, sq_candidato, nome_civil, nascimento, "
            "coleta_id) values (2026, 1, 'DEPUTADO FEDERAL', %s, 'ANA DE TESTE', %s, %s)",
            (f"900{i}", nascimento, coleta))
    achadas = [l for l in backfill.lacunas(banco) if "candidatura" in l.o_que]
    assert len(achadas) == 1
    assert achadas[0].quantas == 2 and achadas[0].acionavel is False
    assert "2 candidatura(s) sem data de nascimento, 2 delas por data anulada" in achadas[0].o_que
    assert "nenhum comando resolve" in achadas[0].como_resolver


def test_freshness_imprime_a_etapa_parada_com_unidades_e_falhas(banco, tmp_raw, capsys):
    """Achado 10: `unidades` e `falhas` da 026 existiam para esta linha e ninguem as lia.

    O comentario da migracao promete "a etapa parou com 1 de 9 fontes fora" sem reler `coleta`, e a
    unica leitura da tabela em `src/` era o `concluida_em` da retomada.
    """
    from portal import cli
    cliente = ClienteFalso()
    cliente.derrubar(senado.FONTE)
    backfill.executar(banco, cliente, eras=[2018], unidades=_unidades_falsas)
    paradas = backfill.etapas_paradas(banco)
    assert [(era, etapa, unidades, falhas) for era, etapa, unidades, falhas, _ in paradas] == [
        (2018, "senado", 1, 1)]
    assert cli.main(["freshness"], conexao=lambda: banco) == 0
    saida = capsys.readouterr().out
    assert "ETAPA DO BACKFILL PARADA (1)" in saida
    assert "senado" in saida
    # a etapa que concluiu NAO aparece: a lista e do que falta, nao do que foi feito
    assert "tse" not in saida.split("ETAPA DO BACKFILL PARADA")[1]


def test_o_banco_carimba_tentada_em_e_o_relogio_anda_na_mesma_transacao(banco, tmp_raw):
    """Achado 10: o `default clock_timestamp()` da 026 era inalcancavel.

    `_gravar_estado` passava `tentada_em` explicitamente, entao a declaracao da migracao (e a
    justificativa escrita nela de por que nao e `now()`) nao valia nada. Agora o banco carimba, e o
    relogio tem de ANDAR dentro da transacao: com `now()` as duas escritas sairiam identicas, que e
    a forma 8 do padrao.
    """
    cliente = ClienteFalso()
    backfill.executar(banco, cliente, eras=[2026], unidades=_unidades_falsas)
    carimbos = banco.execute(
        "select etapa, tentada_em from backfill_estado order by etapa").fetchall()
    assert len(carimbos) == 2 and all(c is not None for _, c in carimbos)
    assert carimbos[0][1] != carimbos[1][1]


def test_sem_lacuna_a_lista_vem_vazia(banco, tmp_raw):
    assert backfill.lacunas(banco) == []


def test_cli_freshness_acusa_a_lacuna_e_o_exigir_tudo_ok_reprova(banco, tmp_raw, capsys):
    from portal import cli
    coleta = db.registrar_coleta(banco, senado.FONTE, senado.RECURSO_SENADORES, "u", "raw/x",
                                 "ok", 81, None)
    db.atualizar_freshness(banco, senado.FONTE, status="ok")
    pessoa = banco.execute(
        "insert into pessoa (nome_civil, coleta_id) values ('ANA DE TESTE', %s) returning id",
        (coleta,)).fetchone()[0]
    banco.execute(
        "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, "
        "coleta_id) values (%s, 'senado', '5672', 1.0, 'fonte_direta', %s)", (pessoa, coleta))
    assert cli.main(["freshness"], conexao=lambda: banco) == 0
    saida = capsys.readouterr().out
    assert "O QUE O PORTAL NAO SABE" in saida
    assert "1 senador(es) sem data de nascimento" in saida
    assert "collect --dependentes" in saida
    # nenhuma fonte caindo, e ainda assim reprova: a lacuna acionavel conta
    assert cli.main(["freshness", "--exigir-tudo-ok"], conexao=lambda: banco) == 1


# ------------------------------------------------------------------------------------------------
# Identidade: a pos-condicao fail-closed, e o reparo que a destrava
# ------------------------------------------------------------------------------------------------
def _pessoa_com_candidatura_ligada_sem_decisao(conn):
    """Planta, DE FORA do modulo, a linha ruim que fez tres rodadas abortarem sem convergir."""
    coleta = db.registrar_coleta(conn, tse.FONTE, "consulta_cand_2026", "u", "raw/x", "ok", 1, None)
    pessoa = conn.execute(
        "insert into pessoa (nome_civil, coleta_id) values ('ANA DE TESTE', %s) returning id",
        (coleta,)).fetchone()[0]
    cand = conn.execute(
        "insert into candidatura (ano, turno, cargo, sq_candidato, nome_civil, pessoa_id, coleta_id) "
        "values (2026, 1, 'DEPUTADO FEDERAL', '9001', 'ANA DE TESTE', %s, %s) returning id",
        (pessoa, coleta)).fetchone()[0]
    return pessoa, cand


def test_diagnostico_acha_a_ligacao_sem_decisao_plantada_de_fora(banco):
    pessoa, cand = _pessoa_com_candidatura_ligada_sem_decisao(banco)
    assert identidade.ligacoes_sem_decisao_ativa(banco) == [(cand, pessoa)]


def test_rodada_de_identidade_recusa_e_nomeia_a_linha_e_o_reparo(banco):
    _pessoa_com_candidatura_ligada_sem_decisao(banco)
    with pytest.raises(backfill.BancoInconsistente) as erro:
        backfill.rodar_identidade(banco, "camara", 2026)
    assert "--reparar" in str(erro.value)
    assert "1 ligacao" in str(erro.value)


def test_reparo_libera_a_ligacao_sem_prova_e_a_rodada_destrava(banco):
    """A linha ruim bloqueava a rodada dos 648. O reparo e liberar a publicacao sem prova."""
    _pessoa_com_candidatura_ligada_sem_decisao(banco)
    assert backfill.reparar_identidade(banco) == 1
    assert identidade.ligacoes_sem_decisao_ativa(banco) == []
    assert identidade.decisoes_sem_ligacao(banco) == []
    # e agora a rodada roda em vez de abortar: zero aceites porque nao ha registro da Camara no
    # banco, e e esse o ponto. Antes do reparo a mesma chamada abortava, em toda rodada
    resumo = backfill.rodar_identidade(banco, "camara", 2026)
    assert resumo.aceites == 0 and resumo.sem_candidato == 0
    assert identidade.ligacoes_sem_decisao_ativa(banco) == []


def test_reparo_solta_o_ponteiro_do_identificador_tambem(banco):
    """Achado 11: o reparo fazia UMA das tres escritas do rebaixamento e dizia fazer "exatamente".

    O Ruling 89 escreve a razao: a linha tem de ficar no estado final, com a chave da pessoa antiga e
    a evidencia morta, SEM apontar para candidatura que nao e mais dela. Sem esta escrita, depois de
    `--reparar` sobrava `pessoa_identificador` apontando para a candidatura com o metodo AUTOMATICO
    intacto, e nenhuma das duas invariantes exportadas pega isso (as duas olham
    `candidatura.pessoa_id` contra `identidade_decisao`): residuo silencioso, nao falha.
    """
    pessoa, candidatura = _pessoa_com_candidatura_ligada_sem_decisao(banco)
    coleta = banco.execute("select coleta_id from candidatura where id = %s",
                           (candidatura,)).fetchone()[0]
    banco.execute(
        "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, "
        "candidatura_id, coleta_id) values (%s, 'tse', '9001', 1.0, %s, %s, %s)",
        (pessoa, identidade.METODO_AUTOMATICO, candidatura, coleta))
    assert backfill.reparar_identidade(banco) == 1
    assert banco.execute(
        "select candidatura_id, metodo from pessoa_identificador where sistema = 'tse'"
    ).fetchone() == (None, identidade.METODO_PERDIDO)
    # e a chave do registro FICA: o identificador e proveniencia, nao a atribuicao
    assert banco.execute(
        "select id_externo, pessoa_id from pessoa_identificador where sistema = 'tse'"
    ).fetchone() == ("9001", pessoa)


def test_reparo_nao_toca_o_ponteiro_de_decisao_humana_nem_de_outra_pessoa(banco):
    """As duas guardas do reparo, que a escrita nova nao pode afrouxar.

    Linha com `revisor` nunca muda (decisao humana nao e reparada por calculo), e linha de OUTRA
    pessoa apontando para a mesma candidatura nao e tomada: o filtro e por (candidatura, pessoa).
    """
    pessoa, candidatura = _pessoa_com_candidatura_ligada_sem_decisao(banco)
    coleta = banco.execute("select coleta_id from candidatura where id = %s",
                           (candidatura,)).fetchone()[0]
    outra = banco.execute(
        "insert into pessoa (nome_civil, coleta_id) values ('BIA DE TESTE', %s) returning id",
        (coleta,)).fetchone()[0]
    banco.execute(
        "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, "
        "revisor, candidatura_id, coleta_id) values (%s, 'tse', '9001', 1.0, %s, 'ana@exemplo', "
        "%s, %s)", (pessoa, identidade.METODO_AUTOMATICO, candidatura, coleta))
    banco.execute(
        "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, "
        "candidatura_id, coleta_id) values (%s, 'tse', '9002', 1.0, %s, %s, %s)",
        (outra, identidade.METODO_AUTOMATICO, candidatura, coleta))
    backfill.reparar_identidade(banco)
    assert banco.execute(
        "select count(*) from pessoa_identificador where candidatura_id = %s", (candidatura,)
    ).fetchone() == (2,)      # as duas intactas: uma por revisor, a outra por ser de outra pessoa


def test_reparo_e_idempotente(banco):
    _pessoa_com_candidatura_ligada_sem_decisao(banco)
    assert backfill.reparar_identidade(banco) == 1
    assert backfill.reparar_identidade(banco) == 0


def test_reparo_recusa_o_ramo_que_e_julgamento_de_merito(banco):
    """Decisao ativa de uma pessoa com a ligacao em outra: escolher quem fica nao e calculo."""
    coleta = db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2026", "u", "raw/x", "ok", 1, None)
    pessoas = [banco.execute(
        "insert into pessoa (nome_civil, coleta_id) values (%s, %s) returning id",
        (nome, coleta)).fetchone()[0] for nome in ("ANA DE TESTE", "BIA DE TESTE")]
    cand = banco.execute(
        "insert into candidatura (ano, turno, cargo, sq_candidato, nome_civil, pessoa_id, coleta_id) "
        "values (2026, 1, 'DEPUTADO FEDERAL', '9002', 'ANA DE TESTE', %s, %s) returning id",
        (pessoas[1], coleta)).fetchone()[0]
    banco.execute(
        "insert into identidade_decisao (sistema, id_externo, candidatura_id, pessoa_id, estado, "
        "metodo, confianca, score, coleta_registro_id, coleta_id) "
        "values ('camara', '1', %s, %s, 'ativa', 'nome_nascimento', 0.99, 0.99, %s, %s)",
        (cand, pessoas[0], coleta, coleta))
    assert identidade.decisoes_sem_ligacao(banco)
    with pytest.raises(backfill.BancoInconsistente, match="julgamento|merito"):
        backfill.reparar_identidade(banco)


# ------------------------------------------------------------------------------------------------
# Fusao: o tamanho do grupo (Ruling 91)
# ------------------------------------------------------------------------------------------------
def test_grupo_grande_nao_virou_par_e_o_tamanho_fica_exposto(banco):
    """Mede a afirmacao do brief de que `candidatas` achataria um grupo de 30 em 29 pares."""
    from portal.pipeline import fusao
    coleta = db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2026", "u", "raw/x", "ok", 3, None)
    cpf_hash = "aa" * 32
    for i in range(3):
        pessoa = banco.execute(
            "insert into pessoa (nome_civil, coleta_id) values (%s, %s) returning id",
            (f"PESSOA {i} DE TESTE", coleta)).fetchone()[0]
        cand = banco.execute(
            "insert into candidatura (ano, turno, cargo, sq_candidato, nome_civil, cpf_hash, "
            "pessoa_id, coleta_id) values (2026, 1, 'DEPUTADO FEDERAL', %s, %s, decode(%s, 'hex'), "
            "%s, %s) returning id",
            (f"900{i}", f"PESSOA {i} DE TESTE", cpf_hash, pessoa, coleta)).fetchone()[0]
        banco.execute(
            "insert into identidade_decisao (sistema, id_externo, candidatura_id, pessoa_id, estado, "
            "metodo, confianca, score, coleta_registro_id, coleta_id) "
            "values ('camara', %s, %s, %s, 'ativa', 'nome_nascimento', 0.99, 0.99, %s, %s)",
            (str(i), cand, pessoa, coleta, coleta))
    assert fusao.candidatas(banco) == []                      # nao virou par nenhum
    grandes = fusao.grupos_grandes(banco)
    assert len(grandes) == 1 and len(grandes[0][1]) == 3       # e o tamanho esta ali


# ------------------------------------------------------------------------------------------------
# CLI
# ------------------------------------------------------------------------------------------------
def test_cli_freshness_imprime_numero_por_fonte(banco, capsys):
    from portal import cli
    db.registrar_coleta(banco, "camara_api", "legislaturas", "u", "raw/x", "ok", 58, None)
    db.atualizar_freshness(banco, "camara_api", status="ok")
    db.atualizar_freshness(banco, "senado_api", status="erro", erro="HTTP 504")
    assert cli.main(["freshness"], conexao=lambda: banco) == 0
    saida = capsys.readouterr().out
    assert "camara_api" in saida and "58" in saida
    assert "senado_api" in saida and "HTTP 504" in saida


def test_cli_freshness_devolve_codigo_de_erro_quando_ha_fonte_caindo(banco):
    from portal import cli
    db.atualizar_freshness(banco, "senado_api", status="erro", erro="HTTP 504")
    assert cli.main(["freshness", "--exigir-tudo-ok"], conexao=lambda: banco) == 1
    db.atualizar_freshness(banco, "senado_api", status="ok",
                           instante=datetime(2030, 1, 1, tzinfo=UTC))
    assert cli.main(["freshness", "--exigir-tudo-ok"], conexao=lambda: banco) == 0


# ------------------------------------------------------------------------------------------------
# Ruling 117: o portao decide POR RECURSO, e a rodada que coletou nada tem como reprovar
# ------------------------------------------------------------------------------------------------
def test_o_portao_reprova_por_recurso_quebrado_mesmo_com_a_fonte_nao_caindo(banco, tmp_raw, capsys):
    """Achado novo 2: o portao imprimia o problema e aprovava.

    Ele decidia por FONTE (`ultimo_erro > ultima_coleta_ok`), e o Ruling 115 existe porque a
    granularidade real e o RECURSO: basta outro recurso da MESMA fonte produzir copia valida depois
    do erro e a fonte deixa de estar "caindo". No backfill isso e o caso normal, nao o excepcional:
    19 eras sao 19 recursos de `tse_cdn`, e a rodada de amanha apagaria do portao o erro de hoje.
    """
    from portal import cli
    dez = datetime(2026, 11, 6, 10, tzinfo=UTC)
    onze = datetime(2026, 11, 6, 11, tzinfo=UTC)
    db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2018", "u", None, "erro", None, None,
                        dt_coleta=dez, erro_classe="ShapeError", erro_msg="width 3 contra 2")
    db.atualizar_freshness(banco, tse.FONTE, status="erro", erro="width 3 contra 2", instante=dez)
    db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2026", "u", "raw/x", "ok", 21017, None,
                        dt_coleta=onze)
    db.atualizar_freshness(banco, tse.FONTE, status="ok", instante=onze)
    _marcar_carregadas(banco)      # senao a lacuna do achado novo 1 entra na conta, e ela tem teste proprio
    # a fonte NAO esta caindo: a copia valida das 11h e mais nova que o erro das 10h
    assert cli._caindo(*db.freshness(banco)[0][1:3]) is False
    # e ainda assim o recurso de 2018 esta quebrado, e o portao tem de reprovar por ele
    razoes = cli.razoes_para_reprovar(banco)
    assert any("recurso(s) quebrado(s) agora" in r and "consulta_cand_2018" in r for r in razoes)
    assert cli.main(["freshness", "--exigir-tudo-ok"], conexao=lambda: banco) == 1
    saida = capsys.readouterr().out
    assert "PORTAO (--exigir-tudo-ok): REPROVOU" in saida
    # e quando o recurso volta, o portao passa: o portao e sobre estado, nao sobre historia
    db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2018", "u", "raw/x", "ok", 29287, None,
                        dt_coleta=datetime(2026, 11, 6, 12, tzinfo=UTC))
    _marcar_carregadas(banco)
    assert cli.razoes_para_reprovar(banco) == []
    assert cli.main(["freshness", "--exigir-tudo-ok"], conexao=lambda: banco) == 0
    assert "PORTAO (--exigir-tudo-ok): PASSOU" in capsys.readouterr().out


def test_o_portao_reprova_por_recurso_quebrado_por_fonte_fora_do_ar_tambem(banco, tmp_raw):
    """A escolha que eu fiz mais larga do que o conserto recomendado, e a razao.

    O revisor recomendou reprovar so por classe diferente de `FonteIndisponivel`. O portao SEMPRE
    reprovou por "fonte caindo", que e exatamente a condicao de fonte fora do ar: isentar fonte fora
    do ar por RECURSO e continuar reprovando por FONTE deixaria o portao mais fraco por recurso do
    que por fonte, e tiraria dele a leitura que torna o Ruling 112 seguro (saida 0 = o portal sabe o
    que devia saber). A classe fica na mensagem, que e onde ela serve.
    """
    from portal import cli
    dez = datetime(2026, 11, 6, 10, tzinfo=UTC)
    db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2018", "u", None, "erro", None, None,
                        dt_coleta=dez, erro_classe="FonteIndisponivel", erro_msg="HTTP 503")
    db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2026", "u", "raw/x", "ok", 21017, None,
                        dt_coleta=datetime(2026, 11, 6, 11, tzinfo=UTC))
    db.atualizar_freshness(banco, tse.FONTE, status="ok",
                           instante=datetime(2026, 11, 6, 11, tzinfo=UTC))
    _marcar_carregadas(banco)
    razoes = cli.razoes_para_reprovar(banco)
    assert any("1 por fonte fora do ar" in r for r in razoes), razoes
    assert cli.main(["freshness", "--exigir-tudo-ok"], conexao=lambda: banco) == 1


def test_backfill_exigir_tudo_ok_reprova_a_rodada_que_coletou_nada(banco, tmp_raw, monkeypatch, capsys):
    """Ruling 117, a outra metade: uma rodada que coletou NADA saia 0.

    Medido pelo revisor: 3 eras, 3 fontes fora do ar, `eras_completas = []`, codigo 0. Isso esta
    certo para o Ruling 112 (a fonte fora do ar nao aborta o resto), e deixa um cron que rode so
    `backfill` verde com o portal sem aprender nada. A bandeira da ao operador um comando so com a
    semantica estrita, pelo MESMO leitor do `freshness`, sem desfazer o 112.
    """
    from portal import cli
    provedor = ProvedorFalso()
    provedor.derrubar(tse.FONTE)
    monkeypatch.setattr(backfill, "Clientes", lambda **_: provedor)
    monkeypatch.setattr(backfill, "unidades_da_era", _unidades_falsas)
    argumentos = ["backfill", "--era", "2026", "--sem-base", "--sem-carga"]

    # sem a bandeira: a regra do Ruling 112 vale, e fonte fora do ar sai 0
    assert cli.main(argumentos, conexao=lambda: banco) == 0
    assert "todas as falhas foram fonte fora do ar" in capsys.readouterr().out
    # com a bandeira: o mesmo comando reprova, e diz por que
    assert cli.main(argumentos + ["--exigir-tudo-ok"], conexao=lambda: banco) == 1
    saida = capsys.readouterr().out
    assert "== portao ==" in saida and "PORTAO (--exigir-tudo-ok): REPROVOU" in saida
    assert "quebrado(s) agora" in saida


def test_o_portao_tem_uma_definicao_so_para_os_dois_comandos(banco, tmp_raw, monkeypatch):
    """A regra do portao nao pode ter duas definicoes divergentes (a licao da janela do Senado)."""
    from portal import cli
    db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2018", "u", None, "erro", None, None,
                        erro_classe="ShapeError", erro_msg="x")
    vistas = []
    real = cli.razoes_para_reprovar
    monkeypatch.setattr(cli, "razoes_para_reprovar",
                        lambda conn: vistas.append("chamado") or real(conn))
    monkeypatch.setattr(backfill, "Clientes", lambda **_: ProvedorFalso())
    monkeypatch.setattr(backfill, "unidades_da_era", lambda era: [])
    cli.main(["freshness", "--exigir-tudo-ok"], conexao=lambda: banco)
    cli.main(["backfill", "--era", "2026", "--sem-base", "--sem-carga", "--exigir-tudo-ok"],
             conexao=lambda: banco)
    assert vistas == ["chamado", "chamado"]


def test_lacuna_acusa_a_coleta_que_a_carga_nunca_promoveu(banco, tmp_raw, zip_amostra):
    """Achado novo 1: o estado que o Ruling 112 tornou alcancavel e que nenhum leitor contava.

    Antes do 112 a falha de carga matava a rodada, entao "coletado e nunca carregado" era
    inalcancavel por acidente. Com `--continuar` continuando de verdade, a lista de falhas da carga
    morre com o processo e o banco ficava sem ninguem dizendo que o recurso nao virou nucleo. O
    detector ja existia: `coleta.descartados` nulo, pela definicao da migracao 018.
    """
    _deputados_no_disco(banco, "29/09/1957")      # formato que o `to_date` estrito recusa
    _candidatos_no_disco(banco, zip_amostra)
    resumo = backfill.carregar_tudo(banco, parar_no_erro=False)
    assert any("InvalidOperationError" in f for f in resumo.falhas)

    nunca = backfill.coletas_nunca_carregadas(banco)
    assert nunca == [(camara.FONTE, camara.RECURSO)]
    acusadas = [l for l in backfill.lacunas(banco) if "nunca promoveu" in l.o_que]
    assert len(acusadas) == 1 and acusadas[0].acionavel is True
    assert "portal load" in acusadas[0].como_resolver
    # e o portao reprova por ela, que e o que fecha a escotilha
    from portal import cli
    assert any("lacuna(s) acionavel(is)" in r for r in cli.razoes_para_reprovar(banco))
    assert cli.main(["freshness", "--exigir-tudo-ok"], conexao=lambda: banco) == 1


def test_o_recurso_de_companheiro_nao_vira_lacuna_permanente(banco, tmp_raw):
    """Medido, nao suposto: `legislaturas.csv` nao tem passo de carga proprio.

    `carregar_camara_mandatos` o le JUNTO com a listagem da legislatura e escreve `descartados` na
    coleta DA LISTAGEM, entao o `descartados` do companheiro nunca e preenchido. Sem a exclusao, o
    relatorio acusaria para sempre um recurso que nao tem como ser carregado sozinho.
    """
    _legislaturas_no_disco(banco, JANELAS_REAIS)
    assert banco.execute(
        "select descartados from coleta where recurso = %s", (camara.RECURSO_LEGISLATURAS,)
    ).fetchone() == (None,)
    assert backfill.coletas_nunca_carregadas(banco) == []
    assert [l for l in backfill.lacunas(banco) if "nunca promoveu" in l.o_que] == []


def test_a_copia_superada_por_uma_carregada_depois_nao_e_lacuna(banco, tmp_raw):
    """A falha de ontem que a coleta de hoje resolveu nao e trabalho pendente.

    `COLETAS_CARREGAVEIS` escolhe a mais recente, e e nela que `load` trabalha; acusar a de ontem
    seria lacuna que nenhum comando fecha, que e o oposto de "acionavel".
    """
    ontem = datetime(2026, 3, 1, 12, tzinfo=UTC)
    hoje = datetime(2026, 4, 1, 12, tzinfo=UTC)
    db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2026", "u", "raw/x", "ok", 1, None,
                        dt_coleta=ontem)
    assert backfill.coletas_nunca_carregadas(banco) == [(tse.FONTE, "consulta_cand_2026")]
    cid = db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2026", "u", "raw/y", "ok", 2, None,
                              dt_coleta=hoje)
    banco.execute("update coleta set descartados = 0 where id = %s", (cid,))
    assert backfill.coletas_nunca_carregadas(banco) == []


def test_cli_sem_comando_explica_os_comandos(capsys):
    from portal import cli
    assert cli.main([]) == 2
    capturado = capsys.readouterr()
    saida = capturado.out + capturado.err
    for comando in ("collect", "load", "backfill", "identity", "freshness"):
        assert comando in saida


def test_cli_backfill_aceita_era_explicita(banco, tmp_raw, monkeypatch):
    from portal import cli
    vistas = []
    monkeypatch.setattr(backfill, "unidades_da_era", lambda era: (vistas.append(era), [])[1])
    # --sem-base e obrigatorio aqui: sem ele a base real sairia para a rede de verdade
    assert cli.main(["backfill", "--era", "2018", "--era", "2014", "--sem-base", "--sem-carga"],
                    conexao=lambda: banco) == 0
    assert vistas == [2018, 2014]


def test_cli_abre_a_conexao_em_autocommit(dsn_concorrencia, sql_dir, monkeypatch):
    """Sem autocommit nada commita ate o fim, e a retomada deixa de existir (medido).

    Toda escrita do projeto ja esta enquadrada no proprio `with conn.transaction()`; e o autocommit
    que faz cada um desses blocos virar um BEGIN/COMMIT de verdade em vez de savepoint dentro de uma
    transacao implicita que nunca fecha. A conexao vai para um banco proprio, nunca para o `portal`.
    """
    import psycopg
    from portal import cli
    with psycopg.connect(dsn_concorrencia, autocommit=True) as preparo:
        db.migrate(preparo, sql_dir)
    vistas = []

    def abrir():
        conexao = psycopg.connect(dsn_concorrencia)
        vistas.append(conexao)
        return conexao

    monkeypatch.setattr(db, "connect", abrir)
    cli.main(["freshness"])
    assert vistas and vistas[0].autocommit is True


def test_cli_identity_em_ano_municipal_explica_em_vez_de_estourar(banco, capsys):
    """`resolver` levanta ValueError em ano sem o cargo do sistema, e isso e USO ERRADO, nao defeito.

    Ano municipal elege prefeito e vereador: nao existe candidatura de DEPUTADO FEDERAL em 2024, e
    `identity --ano 2024` nao tem o que resolver. Sem o ramo de ValueError no `cli` o comando sai
    com traceback no lugar da frase que diz o que houve.
    """
    from portal import cli
    assert cli.main(["identity", "--ano", "2024", "--sistema", "camara"],
                    conexao=lambda: banco) == 1
    capturado = capsys.readouterr()
    assert "nenhuma candidatura" in capturado.err


def test_cli_collect_dependentes_sem_senador_carregado_diz_a_ordem(banco, capsys):
    from portal import cli
    assert cli.main(["collect", "--dependentes"], conexao=lambda: banco) == 1
    assert "collect --dependentes" in capsys.readouterr().out


def test_cli_load_nao_abre_cliente_http(banco, tmp_raw, bloquear_rede):
    from portal import cli
    with pytest.raises(RuntimeError, match="rede bloqueada"):
        socket.socket()
    assert cli.main(["load"], conexao=lambda: banco) == 0


# ------------------------------------------------------------------------------------------------
# Achado 6: as sete superficies do `cli` que nenhum teste chamava
#
# A suite chamava `cli.main` em 7 testes e nao tocava `migrate`, `identity --fusao`,
# `identity --reparar`, `identity --diagnostico`, `collect` (o caminho padrao), `collect --ano` nem
# `collect --legislatura`. Os quatro primeiros nem precisam de rede. E assim que um `return` no
# lugar errado sobrevive a uma suite de 718: ninguem chama o comando.
# ------------------------------------------------------------------------------------------------
class ProvedorFalso(ClienteFalso):
    """`ClienteFalso` no lugar de `backfill.Clientes`: o `cli` o usa como gerenciador de contexto.

    Sem isto o `cli` abre `Cliente` de verdade e a unidade falsa sai para a rede.
    """

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None


def test_cli_migrate_aplica_as_pendentes_e_a_segunda_rodada_nao_reaplica(conn, sql_dir, capsys):
    """`migrate` e o comando sem o qual nenhum outro roda em banco novo, e nao tinha teste.

    A conexao e a do teste (`conexao=lambda: conn`), nunca o banco `portal` real: a fixture desfaz
    tudo por rollback.
    """
    from portal import cli
    assert cli.main(["migrate", "--sql", str(sql_dir)], conexao=lambda: conn) == 0
    saida = capsys.readouterr().out
    assert "001_coleta.sql" in saida and "027_coleta_datas_anuladas.sql" in saida
    aplicadas = conn.execute("select count(*) from schema_migracao").fetchone()[0]
    assert aplicadas == len(sorted(sql_dir.glob("*.sql")))
    # segunda rodada: nenhuma pendente, e nada e reaplicado
    assert cli.main(["migrate", "--sql", str(sql_dir)], conexao=lambda: conn) == 0
    assert "0 migracao(oes) aplicada(s)" in capsys.readouterr().out
    assert conn.execute("select count(*) from schema_migracao").fetchone()[0] == aplicadas


def test_cli_identity_ano_com_fusao_resolve_antes_de_fundir(banco, monkeypatch, capsys):
    """Achado 6: o `return` no ramo `--fusao` fundia SEM resolver e saia 0.

    A fusao consome `identidade_decisao` com estado `ativa`, que e o que a resolucao produz. Medido
    antes do conserto: `rodar_identidade` chamado 0 vez(es), codigo de saida 0, com a tela dizendo
    "fusao: 0 pessoa(s) fundida(s)". E o mesmo zero que custou dez tarefas a este projeto, ausencia
    de ENTRADA parecendo ausencia de caso.
    """
    from portal import cli
    ordem = []

    def resolucao(conn, sistema, ano, **kwargs):
        ordem.append(f"resolver:{sistema}:{ano}")
        return identidade.Resumo(aceites=0, fila=0, rejeicoes=0, sem_candidato=0)

    def fusao(conn):
        ordem.append("fundir")
        return backfill.fusao.Resumo(fundidas=0, recusadas=0)

    monkeypatch.setattr(backfill, "rodar_identidade", resolucao)
    monkeypatch.setattr(backfill, "rodar_fusao", fusao)
    assert cli.main(["identity", "--ano", "2026", "--fusao", "--sistema", "camara"],
                    conexao=lambda: banco) == 0
    assert ordem == ["resolver:camara:2026", "fundir"]
    assert "fusao: 0 pessoa(s) fundida(s)" in capsys.readouterr().out


def test_cli_identity_fusao_sozinha_nao_resolve_e_sai_zero(banco, monkeypatch):
    """`--fusao` sem `--ano` continua sendo so a fusao: quem nao pediu resolucao nao a recebe."""
    from portal import cli

    def nao_pode(*a, **k):
        raise AssertionError("rodar_identidade nao devia ser chamado sem --ano")

    monkeypatch.setattr(backfill, "rodar_identidade", nao_pode)
    assert cli.main(["identity", "--fusao"], conexao=lambda: banco) == 0


def test_cli_collect_recusa_duas_portas_na_mesma_rodada(banco, tmp_raw, monkeypatch, capsys):
    """Adjudicacao 1: a cadeia de `elif` ignorava a segunda porta EM SILENCIO.

    O operador pedia duas coisas, recebia uma, nada reclamava e a saida era 0. E a familia que custou
    cinco defeitos a esta tarefa, e entraria na `main` por um `elif`. O conserto e RECUSAR, nao
    executar as duas: o defeito e o silencio, nao a limitacao.
    """
    from portal import cli
    provedor = ProvedorFalso()
    monkeypatch.setattr(backfill, "Clientes", lambda **_: provedor)
    pedidos = []
    monkeypatch.setattr(backfill, "unidades_de_legislatura",
                        lambda ns: pedidos.append(("legislatura", sorted(ns))) or [])
    monkeypatch.setattr(backfill, "unidades_anuais_da_camara",
                        lambda ano: pedidos.append(("ano", ano)) or [])
    assert cli.main(["collect", "--legislatura", "55", "--ano", "2019"],
                    conexao=lambda: banco) == 2
    saida = capsys.readouterr().out
    assert "--legislatura, --ano pedidas na mesma rodada" in saida
    assert "Nenhuma coleta foi feita." in saida
    assert "A ordem que funciona" in saida
    # e nada foi pedido a registro nenhum, nem a porta de maior precedencia
    assert pedidos == []
    assert banco.execute("select count(*) from coleta").fetchone() == (0,)


def test_cli_collect_com_uma_porta_so_e_com_a_bandeira_repetida_continua_passando(
        banco, tmp_raw, monkeypatch):
    """A recusa e de portas DIFERENTES: a mesma bandeira repetida e uso legitimo."""
    from portal import cli
    provedor = ProvedorFalso()
    monkeypatch.setattr(backfill, "Clientes", lambda **_: provedor)
    pedidos = []
    monkeypatch.setattr(backfill, "unidades_anuais_da_camara",
                        lambda ano: pedidos.append(ano) or [])
    assert cli.main(["collect", "--ano", "2019", "--ano", "2021"], conexao=lambda: banco) == 0
    assert pedidos == [2019, 2021]


def test_cli_identity_fusao_zero_diz_que_e_ausencia_de_entrada(banco, monkeypatch, capsys):
    """Adjudicacao 2: o ultimo lugar onde AQUELE zero aparecia sem contexto.

    A fusao da base real devolveu 0, foi lido como "nao ha o que fundir" e registrado como "a Tarefa
    8b nao resolve o problema do revisor". Era ausencia de ENTRADA: a fusao consome
    `identidade_decisao` no estado `ativa`, e quem a produz e a resolucao.
    """
    from portal import cli
    monkeypatch.setattr(backfill, "rodar_fusao",
                        lambda conn: backfill.fusao.Resumo(fundidas=0, recusadas=0))
    assert cli.main(["identity", "--fusao"], conexao=lambda: banco) == 0
    saida = capsys.readouterr().out
    assert "fusao: 0 pessoa(s) fundida(s)" in saida
    assert "AUSENCIA DE ENTRADA, NAO AUSENCIA DE CASO" in saida
    assert "identity --ano N" in saida


def test_cli_identity_fusao_zero_com_decisao_ativa_diz_que_e_de_caso(banco, monkeypatch, capsys):
    """A outra natureza do mesmo zero, e e a consulta que as distingue que torna a frase honesta."""
    from portal import cli
    coleta = db.registrar_coleta(banco, tse.FONTE, "consulta_cand_2026", "u", "raw/x", "ok", 1, None)
    pessoa = banco.execute(
        "insert into pessoa (nome_civil, coleta_id) values ('ANA DE TESTE', %s) returning id",
        (coleta,)).fetchone()[0]
    candidatura = banco.execute(
        "insert into candidatura (ano, turno, cargo, sq_candidato, nome_civil, coleta_id) "
        "values (2026, 1, 'DEPUTADO FEDERAL', '9001', 'ANA DE TESTE', %s) returning id",
        (coleta,)).fetchone()[0]
    banco.execute(
        "insert into identidade_decisao (sistema, id_externo, candidatura_id, pessoa_id, metodo, "
        "estado, confianca, score, coleta_id, coleta_registro_id) "
        "values ('camara', '1', %s, %s, 'nome_nascimento', 'ativa', 1.0, 1.0, %s, %s)",
        (candidatura, pessoa, coleta, coleta))
    monkeypatch.setattr(backfill, "rodar_fusao",
                        lambda conn: backfill.fusao.Resumo(fundidas=0, recusadas=0))
    assert cli.main(["identity", "--fusao"], conexao=lambda: banco) == 0
    saida = capsys.readouterr().out
    assert "este zero e de CASO, e nao de entrada: ha 1 decisao(oes) `ativa`(s)" in saida
    assert "AUSENCIA DE ENTRADA" not in saida


def test_cli_identity_sem_nada_pedido_recusa_com_codigo_dois(banco, capsys):
    from portal import cli
    assert cli.main(["identity"], conexao=lambda: banco) == 2
    assert "nada a fazer" in capsys.readouterr().out


def test_cli_identity_diagnostico_lista_a_linha_e_reprova(banco, capsys):
    from portal import cli
    pessoa, candidatura = _pessoa_com_candidatura_ligada_sem_decisao(banco)
    assert cli.main(["identity", "--diagnostico"], conexao=lambda: banco) == 1
    saida = capsys.readouterr().out
    assert f"candidatura {candidatura}" in saida and f"pessoa {pessoa}" in saida
    # banco limpo: o diagnostico sai 0 e nao inventa linha
    banco.execute("update candidatura set pessoa_id = null")
    assert cli.main(["identity", "--diagnostico"], conexao=lambda: banco) == 0


def test_cli_identity_reparar_libera_a_ligacao_e_sai_zero(banco, capsys):
    """`--reparar` sozinho FAZ trabalho, entao sai 0: antes caia no "nada a fazer" com codigo 2."""
    from portal import cli
    _, candidatura = _pessoa_com_candidatura_ligada_sem_decisao(banco)
    assert cli.main(["identity", "--reparar"], conexao=lambda: banco) == 0
    assert "1 ligacao(oes) sem prova liberada(s)" in capsys.readouterr().out
    assert banco.execute(
        "select pessoa_id from candidatura where id = %s", (candidatura,)).fetchone() == (None,)


def test_cli_collect_padrao_coleta_a_etapa_base(banco, tmp_raw, monkeypatch):
    """O caminho PADRAO de `collect` (sem flag) e a etapa base, e nenhum teste o chamava."""
    from portal import cli
    provedor = ProvedorFalso()
    monkeypatch.setattr(backfill, "Clientes", lambda **_: provedor)
    monkeypatch.setattr(backfill, "unidades_da_base", lambda: [
        backfill.Etapa("base", [_unidade_de_teste(camara.FONTE, camara.RECURSO, 0)])])
    assert cli.main(["collect"], conexao=lambda: banco) == 0
    assert banco.execute(
        "select fonte, status from coleta").fetchall() == [(camara.FONTE, "ok")]
    assert banco.execute(
        "select era, etapa from backfill_estado").fetchall() == [(backfill.ERA_DA_BASE, "base")]


def test_cli_collect_ano_pede_os_anuais_do_ano_e_nomeia_o_ano_sem_arquivo(banco, tmp_raw, monkeypatch, capsys):
    from portal import cli
    provedor = ProvedorFalso()
    monkeypatch.setattr(backfill, "Clientes", lambda **_: provedor)
    pedidos = []

    def registro(ano):
        pedidos.append(ano)
        if ano == 1998:
            return []           # a Camara nao publica arquivo anual de 1998
        return [backfill.Etapa("camara_anual", [
            _unidade_de_teste(camara.FONTE, f"votos_{ano}", ano)])]

    monkeypatch.setattr(backfill, "unidades_anuais_da_camara", registro)
    assert cli.main(["collect", "--ano", "2019", "--ano", "1998"], conexao=lambda: banco) == 0
    assert pedidos == [2019, 1998]
    assert "anos sem arquivo anual publicado pela Camara: [1998]" in capsys.readouterr().out
    assert banco.execute("select recurso from coleta").fetchall() == [("votos_2019",)]


def test_cli_collect_legislatura_pede_a_listagem_da_legislatura(banco, tmp_raw, monkeypatch):
    """E o comando que a mensagem de lacuna do Ruling 110 manda rodar, e nao tinha teste."""
    from portal import cli
    provedor = ProvedorFalso()
    monkeypatch.setattr(backfill, "Clientes", lambda **_: provedor)
    pedidas = []

    def registro(legislaturas):
        pedidas.append(sorted(legislaturas))
        return [backfill.Etapa(f"camara_legislatura_{n}", [
            _unidade_de_teste(camara.FONTE_API, camara.recurso_deputados_legislatura(n), 0)])
            for n in sorted(legislaturas)]

    monkeypatch.setattr(backfill, "unidades_de_legislatura", registro)
    assert cli.main(["collect", "--legislatura", "55", "--legislatura", "54"],
                    conexao=lambda: banco) == 0
    assert pedidas == [[54, 55]]
    assert banco.execute("select recurso from coleta order by recurso").fetchall() == [
        ("deputados_legislatura_54",), ("deputados_legislatura_55",)]
