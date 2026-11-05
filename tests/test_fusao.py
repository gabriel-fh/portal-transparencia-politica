"""Fusao de pessoa pelo cpf_hash do TSE (Tarefa 8b): o mesmo ser humano em uma linha so.

O elo corre de candidatura para candidatura, nunca de pessoa para pessoa: `pessoa.cpf_hash` nunca e
preenchida por carregador nenhum (medido), e `candidatura.cpf_hash` vem preenchida nos anos em que o
TSE publica o CPF. Duas pessoas cujas candidaturas de decisao ATIVA compartilham `cpf_hash` sao o
mesmo ser humano.

Todo `cpf_hash` deste arquivo e SINTETICO (bytes constantes), nunca HMAC de CPF de pessoa real: o
repositorio vai ficar publico e o historico do git vai junto.
"""
from dataclasses import dataclass
from datetime import date

import psycopg
import pytest
from psycopg.rows import dict_row

from portal import db
from portal.pipeline import fusao, identidade

# cpf_hash sinteticos: 32 bytes constantes, nao sao hash de CPF nenhum
CPF_A = b"\xa1" * 32
CPF_B = b"\xb2" * 32


@pytest.fixture
def banco(conn, sql_dir):
    db.migrate(conn, sql_dir)
    return conn


def _coleta(conn, fonte: str = "x") -> int:
    return db.registrar_coleta(conn, fonte, "y", "u", "p", "ok", 0, None)


def _pessoa(conn, nome, nasc, sistema, id_externo) -> int:
    cid = _coleta(conn, f"{sistema}_teste")
    pid = conn.execute(
        "insert into pessoa (nome_civil, nascimento, coleta_id) values (%s, %s, %s) returning id",
        (nome, nasc, cid)).fetchone()[0]
    conn.execute(
        "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, coleta_id) "
        "values (%s, %s, %s, 1, 'fonte_direta', %s)", (pid, sistema, id_externo, cid))
    return pid


def _candidatura(conn, nome, nasc, sq, *, ano=2026, cargo="DEPUTADO FEDERAL", turno=1,
                 cpf_hash=CPF_A) -> int:
    return conn.execute(
        "insert into candidatura (ano, turno, cargo, uf, sg_ue, sq_candidato, nome_civil, nascimento, "
        "cpf_hash, coleta_id) values (%s, %s, %s, 'SP', 'SP', %s, %s, %s, %s, %s) returning id",
        (ano, turno, cargo, sq, nome, nasc, cpf_hash, _coleta(conn, "tse_teste"))).fetchone()[0]


def _ligar(conn, pessoa_id, candidatura_id, sistema, id_externo, *, revisor=None,
           estado="ativa", chave_tse=None):
    """Publica a mesma coisa que `resolver`: a decisao mais a ligacao, concordando.

    Existe porque varios cenarios desta tarefa (duplicata no mesmo sistema, duas candidaturas na
    mesma vaga) precisam de um estado publicado exato, e chegar nele por `resolver` dependeria do
    desempate de `casar` entre registros homonimos, que nao e o que estes testes exercitam. A forma
    escrita aqui e a que a pos-condicao `_exigir_invariante` exige, e os testes a conferem.
    """
    metodo = "humano" if revisor else "nome_nascimento"
    coleta = conn.execute("select coleta_id from candidatura where id = %s", (candidatura_id,)).fetchone()[0]
    conn.execute(
        "insert into identidade_decisao (sistema, id_externo, candidatura_id, pessoa_id, metodo, estado, "
        "confianca, score, revisor, revisado_em, estado_em, coleta_id, coleta_registro_id) "
        "values (%s, %s, %s, %s, %s, %s, 1, 1, %s, case when %s::text is null then null else now() end, "
        "now(), %s, %s)",
        (sistema, id_externo, candidatura_id, pessoa_id, metodo, estado, revisor, revisor, coleta, coleta))
    if estado == "ativa":
        conn.execute("update candidatura set pessoa_id = %s where id = %s", (pessoa_id, candidatura_id))
    if chave_tse:
        conn.execute(
            "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, "
            "candidatura_id, coleta_id) values (%s, 'tse', %s, 1, 'nome_nascimento', %s, %s)",
            (pessoa_id, chave_tse, candidatura_id, coleta))


def _mandato(conn, pessoa_id, cargo, inicio, *, fim=None):
    conn.execute(
        "insert into mandato (pessoa_id, cargo, uf, inicio, fim, coleta_id) values (%s, %s, 'SP', %s, %s, %s)",
        (pessoa_id, cargo, inicio, fim, _coleta(conn, "senado_teste")))


def _alias(conn, pessoa_id, alias):
    conn.execute("insert into pessoa_alias (pessoa_id, alias, coleta_id) values (%s, %s, %s)",
                 (pessoa_id, alias, _coleta(conn, "alias_teste")))


def _filiacao(conn, pessoa_id, partido, inicio):
    conn.execute("insert into filiacao (pessoa_id, partido, inicio, coleta_id) values (%s, %s, %s, %s)",
                 (pessoa_id, partido, inicio, _coleta(conn, "filiacao_teste")))


@dataclass
class Base:
    pid_camara: int
    pid_senado: int
    cand_dep: int
    cand_sen: int

    @property
    def manter(self) -> int:
        return self.pid_camara

    @property
    def absorver(self) -> int:
        return self.pid_senado


NOME = "MARIA DAS DORES PEREIRA"
NASC = date(1965, 3, 12)


@pytest.fixture
def base_deputado_e_senador(banco):
    """O caso que criou a tarefa: o mesmo ser humano como deputado e como senador, em duas linhas.

    O estado publicado vem do `resolver` de verdade, nos dois sistemas, e nao de insert a mao: e ele
    que da a cada pessoa o seu identificador 'tse' (o da primeira candidatura resolvida), e e essa
    colisao de sistema que a fusao tem de atravessar. Os fatos da absorvida (dois mandatos de
    senador, um alias e uma filiacao) sao o que a fusao precisa mover.
    """
    pid_camara = _pessoa(banco, NOME, NASC, "camara", "dep-1")
    pid_senado = _pessoa(banco, NOME, NASC, "senado", "sen-1")
    cand_dep = _candidatura(banco, NOME, NASC, "90000001", cargo="DEPUTADO FEDERAL")
    cand_sen = _candidatura(banco, NOME, NASC, "90000002", cargo="SENADOR")
    assert identidade.resolver(banco, "camara", 2026).aceites == 1
    assert identidade.resolver(banco, "senado", 2026).aceites == 1
    _mandato(banco, pid_senado, "senador", date(2011, 2, 1), fim=date(2019, 1, 31))
    _mandato(banco, pid_senado, "senador", date(2019, 2, 1))
    _alias(banco, pid_senado, "MARIA DORES PEREIRA")
    _filiacao(banco, pid_senado, "PARTIDO X", date(2005, 6, 1))
    return Base(pid_camara, pid_senado, cand_dep, cand_sen)


@pytest.fixture
def base_dois_homonimos_cpf_diferente(banco):
    """Dois seres humanos de mesmo nome e mesma data: cpf_hash diferente, nunca fundir.

    Este e o caso que a fusao NAO pode tocar, e por isso o elo e o cpf_hash e nao o nome.
    """
    pid_a = _pessoa(banco, NOME, NASC, "camara", "dep-1")
    pid_b = _pessoa(banco, NOME, NASC, "senado", "sen-1")
    cand_a = _candidatura(banco, NOME, NASC, "90000001", cpf_hash=CPF_A)
    cand_b = _candidatura(banco, NOME, NASC, "90000002", cargo="SENADOR", cpf_hash=CPF_B)
    _ligar(banco, pid_a, cand_a, "camara", "dep-1", chave_tse="2026:1:SP:90000001")
    _ligar(banco, pid_b, cand_b, "senado", "sen-1", chave_tse="2026:1:SP:90000002")
    return Base(pid_a, pid_b, cand_a, cand_b)


@pytest.fixture
def base_2024_sem_cpf(banco):
    """2024: o TSE suprime o CPF em 100% das linhas (medido), entao nao ha elo nenhum."""
    pid_a = _pessoa(banco, NOME, NASC, "camara", "dep-1")
    pid_b = _pessoa(banco, "MARIA D. PEREIRA", NASC, "senado", "sen-1")
    cand_a = _candidatura(banco, NOME, NASC, "90000001", ano=2024, cpf_hash=None)
    cand_b = _candidatura(banco, "MARIA D. PEREIRA", NASC, "90000002", ano=2024,
                          cargo="SENADOR", cpf_hash=None)
    _ligar(banco, pid_a, cand_a, "camara", "dep-1", chave_tse="2024:1:SP:90000001")
    _ligar(banco, pid_b, cand_b, "senado", "sen-1", chave_tse="2024:1:SP:90000002")
    return Base(pid_a, pid_b, cand_a, cand_b)


@dataclass
class Par:
    a: int
    b: int
    cand_a: int
    cand_b: int

    @property
    def manter(self) -> int:
        return min(self.a, self.b)

    @property
    def absorver(self) -> int:
        return max(self.a, self.b)


@pytest.fixture
def base_duas_camaras(banco):
    """Duas linhas no cadastro da CAMARA para o mesmo ser humano (nome mudou entre as duas).

    As duas pessoas tem identificador 'camara', e e esse o caso que o indice unico parcial da 009
    recusa. Eleicoes diferentes de proposito: o mesmo ser humano nao tem duas candidaturas da mesma
    vaga, e por isso a colisao aqui e so a de identificador.
    """
    pid_a = _pessoa(banco, NOME, NASC, "camara", "dep-1")
    pid_b = _pessoa(banco, "MARIA DAS DORES PEREIRA DA COSTA", NASC, "camara", "dep-2")
    cand_a = _candidatura(banco, NOME, NASC, "90000001", ano=2022)
    cand_b = _candidatura(banco, "MARIA DAS DORES PEREIRA DA COSTA", NASC, "90000002", ano=2026)
    _ligar(banco, pid_a, cand_a, "camara", "dep-1", chave_tse="2022:1:SP:90000001")
    _ligar(banco, pid_b, cand_b, "camara", "dep-2", chave_tse="2026:1:SP:90000002")
    return Par(pid_a, pid_b, cand_a, cand_b)


@pytest.fixture
def base_fusao_com_revisor(banco, base_deputado_e_senador):
    """A absorvida tem decisao HUMANA: a fusao move a linha e o revisor continua la.

    Mover a decisao e obrigatorio, nao opcional: a ligacao da candidatura vai para a mantida, e se a
    decisao ficasse atras a pos-condicao `_exigir_invariante` reprovaria a transacao. Mover nao
    desfaz a decisao, porque as duas pessoas sao o mesmo ser humano: o veredito continua valendo,
    agora sob um id so.
    """
    b = base_deputado_e_senador
    banco.execute(
        "update identidade_decisao set revisor = 'gabriel', revisado_em = now(), metodo = 'humano' "
        "where candidatura_id = %s", (b.cand_sen,))
    return b


@pytest.fixture
def base_fusao_mesma_vaga(banco):
    """As duas pessoas tem candidatura na MESMA vaga (ano, cargo, turno): julgamento humano.

    O mesmo ser humano nao disputa a mesma vaga duas vezes, logo uma das duas atribuicoes esta
    errada, e o cpf_hash igual nao diz qual. A fusao nao escolhe.
    """
    # ids proprios e cpf_hash proprio: esta base coexiste com `base_deputado_e_senador` num teste, e
    # os dois grupos tem de ficar separados
    pid_a = _pessoa(banco, "JOAO BATISTA DE SOUZA", NASC, "camara", "dep-9")
    pid_b = _pessoa(banco, "JOAO B SOUZA", NASC, "senado", "sen-9")
    cand_a = _candidatura(banco, "JOAO BATISTA DE SOUZA", NASC, "90000009", cpf_hash=CPF_B)
    cand_b = _candidatura(banco, "JOAO B SOUZA", NASC, "90000010", cpf_hash=CPF_B)
    _ligar(banco, pid_a, cand_a, "camara", "dep-9", chave_tse="2026:1:SP:90000009")
    _ligar(banco, pid_b, cand_b, "senado", "sen-9", chave_tse="2026:1:SP:90000010")
    return Par(pid_a, pid_b, cand_a, cand_b)


# --------------------------------------------------------------------------------------------
# candidatas: quem e o mesmo ser humano
# --------------------------------------------------------------------------------------------

def test_duas_pessoas_com_cpf_hash_igual_sao_candidatas(banco, base_deputado_e_senador):
    c = fusao.candidatas(banco)
    assert len(c) == 1
    assert {c[0].manter, c[0].absorver} == {base_deputado_e_senador.pid_camara,
                                            base_deputado_e_senador.pid_senado}
    # `manter` e a de menor id (a mais antiga), por ser deterministico
    assert c[0].manter == min(base_deputado_e_senador.pid_camara, base_deputado_e_senador.pid_senado)
    assert c[0].cpf_hash == CPF_A
    assert c[0].evidencia == "cpf_hash"


def test_cpf_hash_diferente_nunca_e_candidata(banco, base_dois_homonimos_cpf_diferente):
    assert fusao.candidatas(banco) == []


def test_candidatura_sem_cpf_hash_nao_gera_candidata(banco, base_2024_sem_cpf):
    # 2024 traz sentinela em 100% das linhas; sem cpf_hash nao ha elo
    assert fusao.candidatas(banco) == []


def test_so_decisao_ativa_liga_pessoa_ao_cpf_hash(banco, base_deputado_e_senador):
    """`perdida` e `recusada` NAO ligam: a evidencia que sustentava o par morreu.

    Sem isto, uma ligacao que o Ruling 78 liberou voltaria a valer como prova de identidade pela
    porta da fusao, que e a operacao que menos pode aceitar evidencia caduca.
    """
    b = base_deputado_e_senador
    assert len(fusao.candidatas(banco)) == 1
    banco.execute("update identidade_decisao set estado = 'perdida' where candidatura_id = %s", (b.cand_sen,))
    banco.execute("update candidatura set pessoa_id = null where id = %s", (b.cand_sen,))
    assert fusao.candidatas(banco) == []
    banco.execute("update identidade_decisao set estado = 'recusada', metodo = 'humano', "
                  "revisor = 'gabriel', revisado_em = now() where candidatura_id = %s", (b.cand_sen,))
    assert fusao.candidatas(banco) == []


def test_pessoa_ja_fundida_sai_das_candidatas(banco, base_deputado_e_senador):
    b = base_deputado_e_senador
    fusao.executar(banco, b.manter, b.absorver, "cpf_hash")
    assert fusao.candidatas(banco) == []


# --------------------------------------------------------------------------------------------
# executar: move os fatos, nao apaga nada
# --------------------------------------------------------------------------------------------

def test_fusao_move_os_fatos_e_nao_apaga_a_pessoa(banco, base_deputado_e_senador):
    b = base_deputado_e_senador
    fusao.executar(banco, b.pid_camara, b.pid_senado, "cpf_hash")
    with banco.cursor() as c:
        c.execute("select count(*) from mandato where pessoa_id = %s", (b.pid_senado,))
        assert c.fetchone()[0] == 0
        c.execute("select count(*) from mandato where pessoa_id = %s", (b.pid_camara,))
        assert c.fetchone()[0] == 2
        c.execute("select fundida_em from pessoa where id = %s", (b.pid_senado,))
        assert c.fetchone()[0] == b.pid_camara
        # a linha absorvida CONTINUA no banco, com os seus proprios campos intactos
        c.execute("select nome_civil, nascimento from pessoa where id = %s", (b.pid_senado,))
        assert c.fetchone() == (NOME, NASC)


def test_fusao_reatribui_cada_tabela_de_fato(banco, base_deputado_e_senador):
    """Uma tabela esquecida e o defeito tipico desta operacao, e um total nao a pega.

    Confere POR TABELA que nenhum fato sobrou apontando para a absorvida, e que cada um chegou na
    mantida. `pessoa_identificador` tem a sua propria regra (o identificador 'tse' de colisao fica
    como proveniencia) e e conferido no teste proprio.
    """
    b = base_deputado_e_senador
    fusao.executar(banco, b.manter, b.absorver, "cpf_hash")
    for tabela in ("mandato", "candidatura", "filiacao", "identidade_decisao", "pessoa_alias"):
        sobrou = banco.execute(
            f"select count(*) from {tabela} where pessoa_id = %s", (b.absorver,)).fetchone()[0]
        assert sobrou == 0, f"{tabela} ficou com {sobrou} linha(s) na pessoa absorvida"
    assert banco.execute("select count(*) from candidatura where pessoa_id = %s",
                         (b.manter,)).fetchone()[0] == 2
    assert banco.execute("select count(*) from identidade_decisao where pessoa_id = %s",
                         (b.manter,)).fetchone()[0] == 2
    assert banco.execute("select count(*) from filiacao where pessoa_id = %s",
                         (b.manter,)).fetchone()[0] == 1
    assert banco.execute("select count(*) from pessoa_alias where pessoa_id = %s",
                         (b.manter,)).fetchone()[0] == 1


def test_fusao_registra_o_que_moveu(banco, base_deputado_e_senador):
    b = base_deputado_e_senador
    fusao.executar(banco, b.pid_camara, b.pid_senado, "cpf_hash")
    with banco.cursor(row_factory=dict_row) as c:
        c.execute("select * from pessoa_fusao where absorvida = %s", (b.pid_senado,))
        f = c.fetchone()
    assert f["evidencia"] == "cpf_hash"
    assert f["movidos"]["mandato"] == 2
    assert f["mantida"] == b.pid_camara
    assert f["coleta_id"] is not None
    # toda tabela com chave estrangeira para pessoa aparece, inclusive com zero: chave ausente e
    # indistinguivel de tabela esquecida
    assert set(fusao.TABELAS) <= set(f["movidos"])
    assert f["movidos"]["candidatura"] == 1 and f["movidos"]["identidade_decisao"] == 1
    assert f["movidos"]["pessoa_alias"] == 1 and f["movidos"]["filiacao"] == 1


def test_fusao_registra_o_identificador_que_a_absorvida_tinha(banco, base_deputado_e_senador):
    """O registro do que havia fica em `pessoa_fusao`, que e o que torna a operacao auditavel."""
    b = base_deputado_e_senador
    antes = sorted(banco.execute(
        "select sistema, id_externo from pessoa_identificador where pessoa_id = %s order by sistema",
        (b.absorver,)).fetchall())
    fusao.executar(banco, b.manter, b.absorver, "cpf_hash")
    with banco.cursor(row_factory=dict_row) as c:
        c.execute("select movidos from pessoa_fusao where absorvida = %s", (b.absorver,))
        movidos = c.fetchone()["movidos"]
    assert [tuple(i) for i in movidos["identificadores_da_absorvida"]] == [tuple(a) for a in antes]


def test_pessoa_fundida_nao_pode_ser_fundida_de_novo(banco, base_deputado_e_senador):
    b = base_deputado_e_senador
    fusao.executar(banco, b.pid_camara, b.pid_senado, "cpf_hash")
    with pytest.raises(ValueError, match="ja fundida"):
        fusao.executar(banco, b.pid_camara, b.pid_senado, "cpf_hash")


def test_nao_funde_dentro_de_pessoa_ja_absorvida(banco, base_deputado_e_senador):
    """Sem isto nasce cadeia (C para B, B para A) e todo consumidor precisa de recursao."""
    b = base_deputado_e_senador
    fusao.executar(banco, b.manter, b.absorver, "cpf_hash")
    terceira = _pessoa(banco, NOME, NASC, "tcu", "tcu-1")
    with pytest.raises(ValueError, match="ja fundida"):
        fusao.executar(banco, b.absorver, terceira, "humano: mesma pessoa")


def test_fusao_exige_evidencia_de_cpf_hash_quando_e_o_que_alega(banco, base_dois_homonimos_cpf_diferente):
    """`executar` nao e uma arma carregada: evidencia alegada e evidencia conferida.

    `candidatas` nunca proporia este par, mas `executar` e publica e um id trocado funde dois seres
    humanos distintos, que e o pior defeito possivel neste projeto.
    """
    b = base_dois_homonimos_cpf_diferente
    with pytest.raises(ValueError, match="cpf_hash"):
        fusao.executar(banco, b.manter, b.absorver, "cpf_hash")
    assert banco.execute("select count(*) from pessoa_fusao").fetchone()[0] == 0
    assert banco.execute("select fundida_em from pessoa where id = %s", (b.absorver,)).fetchone()[0] is None


def test_evidencia_vazia_e_recusada(banco, base_deputado_e_senador):
    b = base_deputado_e_senador
    with pytest.raises(ValueError, match="evidencia"):
        fusao.executar(banco, b.manter, b.absorver, "   ")


# --------------------------------------------------------------------------------------------
# as duas colisoes medidas
# --------------------------------------------------------------------------------------------

def test_identificador_de_sistema_repetido_impede_a_fusao(banco, base_duas_camaras):
    # as duas pessoas tem identificador 'camara': fundir violaria o indice unico parcial da 009
    with pytest.raises(ValueError, match="identificador"):
        fusao.executar(banco, base_duas_camaras.manter, base_duas_camaras.absorver, "cpf_hash")
    assert banco.execute("select count(*) from pessoa_fusao").fetchone()[0] == 0
    assert banco.execute("select fundida_em from pessoa where id = %s",
                         (base_duas_camaras.absorver,)).fetchone()[0] is None


def test_mensagem_da_colisao_de_identificador_nomeia_sistema_e_os_dois_registros(banco, base_duas_camaras):
    b = base_duas_camaras
    with pytest.raises(ValueError) as erro:
        fusao.executar(banco, b.manter, b.absorver, "cpf_hash")
    assert "camara" in str(erro.value) and "dep-1" in str(erro.value) and "dep-2" in str(erro.value)


def test_identificador_tse_das_duas_nao_impede_a_fusao_e_fica_como_proveniencia(
        banco, base_deputado_e_senador):
    """Medido: o caso central da tarefa SEMPRE colide em 'tse', porque `resolver` da um a cada pessoa.

    Recusar toda colisao de identificador recusaria 100% das candidatas, e `executar` seria codigo
    morto. O 'tse' e o unico sistema em que a colisao nao e julgamento: a migracao 008 diz que ele e
    "o da primeira candidatura resolvida" e que as demais eleicoes ligam so por `candidatura.pessoa_id`,
    logo dois deles para um ser humano nao sao contradicao, sao o desenho. O tratamento e o do Ruling
    89, que ja existe para "este identificador aponta para candidatura que nao e mais desta pessoa":
    a linha FICA, `candidatura_id` vai a nulo e o metodo vira `nome_nascimento_perdida`. Nada e
    apagado, e o indice unico parcial da 009 continua valendo para as duas pessoas.
    """
    b = base_deputado_e_senador
    chave_absorvida = banco.execute(
        "select id_externo from pessoa_identificador where pessoa_id = %s and sistema = 'tse'",
        (b.absorver,)).fetchone()[0]
    fusao.executar(banco, b.manter, b.absorver, "cpf_hash")
    linha = banco.execute(
        "select pessoa_id, metodo, candidatura_id from pessoa_identificador "
        "where sistema = 'tse' and id_externo = %s", (chave_absorvida,)).fetchone()
    assert linha == (b.absorver, identidade.METODO_PERDIDO, None)
    # a chave continua OCUPADA: apagar a linha a liberaria, e um terceiro poderia cria-la de novo
    assert banco.execute(
        "select count(*) from pessoa_identificador where sistema = 'tse' and id_externo = %s",
        (chave_absorvida,)).fetchone()[0] == 1
    # o identificador 'senado' da absorvida, que nao colide, foi movido
    assert banco.execute(
        "select pessoa_id from pessoa_identificador where sistema = 'senado'").fetchone()[0] == b.manter
    # uma pessoa, um identificador por sistema: o indice da 009 segue valendo
    assert banco.execute(
        "select count(*) from (select pessoa_id, sistema from pessoa_identificador "
        "where sistema in ('camara','senado','tse') group by 1,2 having count(*) > 1) x"
    ).fetchone()[0] == 0


def test_identificador_tse_humano_da_absorvida_impede_a_fusao(banco, base_deputado_e_senador):
    """O tratamento do Ruling 89 filtra `revisor is null`. Com revisor, aplica-lo desfaria decisao
    humana, e a fusao nao desfaz decisao humana: ela recusa e devolve o caso para gente."""
    b = base_deputado_e_senador
    banco.execute("update pessoa_identificador set revisor = 'gabriel', revisado_em = now(), "
                  "metodo = 'humano' where pessoa_id = %s and sistema = 'tse'", (b.absorver,))
    with pytest.raises(ValueError, match="identificador"):
        fusao.executar(banco, b.manter, b.absorver, "cpf_hash")
    assert banco.execute("select count(*) from pessoa_fusao").fetchone()[0] == 0


def test_vaga_disputada_pelas_duas_impede_a_fusao_e_nomeia_o_conflito(banco, base_fusao_mesma_vaga):
    b = base_fusao_mesma_vaga
    with pytest.raises(ValueError, match="mesma vaga"):
        fusao.executar(banco, b.manter, b.absorver, "cpf_hash")
    with banco.cursor() as c:
        c.execute("select count(*) from pessoa_fusao")
        assert c.fetchone()[0] == 0        # nada foi fundido
        c.execute("select fundida_em from pessoa where id = %s", (b.absorver,))
        assert c.fetchone()[0] is None


def test_mensagem_da_colisao_de_vaga_nomeia_as_duas_candidaturas_e_a_vaga(banco, base_fusao_mesma_vaga):
    b = base_fusao_mesma_vaga
    with pytest.raises(ValueError) as erro:
        fusao.executar(banco, b.manter, b.absorver, "cpf_hash")
    msg = str(erro.value)
    assert str(b.cand_a) in msg and str(b.cand_b) in msg
    assert "2026" in msg and "DEPUTADO FEDERAL" in msg


def test_mandato_na_mesma_chave_impede_a_fusao(banco, base_deputado_e_senador):
    """`mandato` tem unique (pessoa_id, cargo, inicio): duas linhas iguais colidiriam.

    NAO alcancavel por carregador nenhum hoje (medido: so `carregar_senado_mandatos` escreve
    mandato, e duas pessoas com identificador 'senado' ja sao recusadas antes), entao a base e
    forjada de proposito. Esta aqui porque "nao alcancavel hoje" ja deixou de ser verdade duas vezes
    neste projeto, e porque sem a guarda o caso sai como `UniqueViolation` crua.
    """
    b = base_deputado_e_senador
    _mandato(banco, b.manter, "senador", date(2019, 2, 1))
    with pytest.raises(ValueError, match="mandato"):
        fusao.executar(banco, b.manter, b.absorver, "cpf_hash")
    assert banco.execute("select count(*) from pessoa_fusao").fetchone()[0] == 0
    assert banco.execute("select count(*) from mandato where pessoa_id = %s",
                         (b.absorver,)).fetchone()[0] == 2


def test_fato_identico_nas_duas_nao_e_apagado_e_e_contado(banco, base_deputado_e_senador):
    """Alias e filiacao identicos nas duas pessoas: a fusao NAO apaga, e registra o que ficou.

    O alias e a filiacao sao o MESMO fato gravado duas vezes, entao fundir pediria deduplicar, e
    deduplicar e apagar. O desenho desta tarefa nao apaga: a linha identica fica na absorvida (que
    tambem fica, com `fundida_em`), e `pessoa_fusao.movidos.nao_movidos` diz quantas sao. Nenhuma
    informacao se perde, porque a mantida ja tem a mesma linha. Deduplicar e decisao do controlador.
    """
    b = base_deputado_e_senador
    _alias(banco, b.manter, "MARIA DORES PEREIRA")          # identico ao da absorvida
    _filiacao(banco, b.manter, "PARTIDO X", date(2005, 6, 1))
    fusao.executar(banco, b.manter, b.absorver, "cpf_hash")
    with banco.cursor(row_factory=dict_row) as c:
        c.execute("select movidos from pessoa_fusao where absorvida = %s", (b.absorver,))
        movidos = c.fetchone()["movidos"]
    assert movidos["pessoa_alias"] == 0 and movidos["nao_movidos"]["pessoa_alias"] == 1
    assert movidos["filiacao"] == 0 and movidos["nao_movidos"]["filiacao"] == 1
    # nada apagado: as duas linhas continuam existindo
    assert banco.execute("select count(*) from pessoa_alias").fetchone()[0] == 2
    assert banco.execute("select count(*) from filiacao").fetchone()[0] == 2


# --------------------------------------------------------------------------------------------
# decisao humana e pos-condicao
# --------------------------------------------------------------------------------------------

def test_decisao_humana_sobre_a_absorvida_e_preservada(banco, base_fusao_com_revisor):
    b = base_fusao_com_revisor
    fusao.executar(banco, b.manter, b.absorver, "cpf_hash")
    with banco.cursor() as c:
        c.execute("select revisor from identidade_decisao where revisor is not null")
        assert c.fetchone()[0] == "gabriel"
    # e a linha dela foi para a mantida, senao a decisao ficaria provando ligacao de outra pessoa
    assert banco.execute(
        "select pessoa_id from identidade_decisao where candidatura_id = %s", (b.cand_sen,)
    ).fetchone()[0] == b.manter


def test_fusao_deixa_ligacao_e_evidencia_concordando(banco, base_deputado_e_senador):
    """As duas auditorias do modulo de identidade, lidas de fora, depois da fusao."""
    b = base_deputado_e_senador
    fusao.executar(banco, b.manter, b.absorver, "cpf_hash")
    assert identidade.ligacoes_sem_decisao_ativa(banco) == []
    assert identidade.decisoes_sem_ligacao(banco) == []


def test_pos_condicao_pega_tabela_esquecida_e_desfaz_a_transacao(banco, base_deputado_e_senador,
                                                                 monkeypatch):
    """Desarma a reatribuicao da decisao e assevera que a pos-condicao do Ruling 84 pega e desfaz.

    E a resposta a "a fusao deve chamar `_exigir_invariante`?": ela reatribui os DOIS lados da
    invariante (`candidatura.pessoa_id` e `identidade_decisao.pessoa_id`), e esquecer um dos dois e
    o defeito tipico desta operacao. Com a pos-condicao, esse esquecimento falha alto na hora.
    """
    b = base_deputado_e_senador
    antes = banco.execute("select pessoa_id from identidade_decisao order by id").fetchall()
    monkeypatch.setitem(fusao.MOVER, "identidade_decisao",
                        "update identidade_decisao set pessoa_id = pessoa_id "
                        "where pessoa_id = %(absorver)s and %(manter)s::bigint is not null")
    with pytest.raises(identidade.InvarianteViolada, match="decisao ativa sem a ligacao"):
        fusao.executar(banco, b.manter, b.absorver, "cpf_hash")
    # nada parcial ficou publicado
    assert banco.execute("select pessoa_id from identidade_decisao order by id").fetchall() == antes
    assert banco.execute("select count(*) from pessoa_fusao").fetchone()[0] == 0
    assert banco.execute("select fundida_em from pessoa where id = %s", (b.absorver,)).fetchone()[0] is None
    assert banco.execute("select count(*) from mandato where pessoa_id = %s", (b.absorver,)).fetchone()[0] == 2


def test_pos_condicao_de_residuo_pega_mandato_esquecido(banco, base_deputado_e_senador, monkeypatch):
    """A invariante do Ruling 84 NAO sabe que `mandato` existe: esquece-lo passa limpo por ela.

    Este teste nasceu de um mutante sobrevivente: remover a chamada de `_exigir_nada_sobrou`
    deixava a suite inteira verde, porque os outros testes conferem `mandato` pelo RESULTADO e
    nenhum conferia a GUARDA. Sem ele a pos-condicao era decorativa.
    """
    b = base_deputado_e_senador
    monkeypatch.setitem(fusao.MOVER, "mandato",
                        "select 1 where %(manter)s::bigint is null and %(absorver)s::bigint is null")
    with pytest.raises(fusao.ResiduoDeFusao, match="mandato com 2 linha"):
        fusao.executar(banco, b.manter, b.absorver, "cpf_hash")
    # nada parcial ficou publicado: a transacao inteira foi desfeita
    assert banco.execute("select count(*) from pessoa_fusao").fetchone()[0] == 0
    assert banco.execute("select fundida_em from pessoa where id = %s", (b.absorver,)).fetchone()[0] is None
    assert banco.execute("select count(*) from candidatura where pessoa_id = %s",
                         (b.absorver,)).fetchone()[0] == 1
    assert banco.execute("select count(*) from mandato where pessoa_id = %s",
                         (b.absorver,)).fetchone()[0] == 2


def test_residuo_na_absorvida_e_visivel_de_fora(banco, base_deputado_e_senador):
    """A mesma invariante lida de fora, para o operador depois de alguem escrever por fora."""
    b = base_deputado_e_senador
    fusao.executar(banco, b.manter, b.absorver, "cpf_hash")
    assert fusao.fusoes_com_fato_na_absorvida(banco) == []
    _mandato(banco, b.absorver, "deputado_federal", date(2023, 2, 1))   # escrita por fora do modulo
    assert fusao.fusoes_com_fato_na_absorvida(banco) == [(b.manter, b.absorver, "mandato", 1)]


# --------------------------------------------------------------------------------------------
# resolver_todas, rede e schema
# --------------------------------------------------------------------------------------------

def test_resolver_todas_funde_o_grupo_e_e_idempotente(banco, base_deputado_e_senador):
    r = fusao.resolver_todas(banco)
    assert (r.fundidas, r.recusadas) == (1, 0)
    assert r.movidos["mandato"] == 2
    assert banco.execute("select fundida_em from pessoa where id = %s",
                         (base_deputado_e_senador.absorver,)).fetchone()[0] is not None
    de_novo = fusao.resolver_todas(banco)
    assert (de_novo.fundidas, de_novo.recusadas) == (0, 0)


def test_resolver_todas_conta_a_recusa_e_nao_derruba_as_outras(banco, base_deputado_e_senador,
                                                               base_fusao_mesma_vaga):
    """Uma recusa e trabalho humano, nao falha da rodada: as demais fusoes seguem."""
    r = fusao.resolver_todas(banco)
    assert (r.fundidas, r.recusadas) == (1, 1)
    assert any("mesma vaga" in m for m in r.recusas)
    assert banco.execute("select fundida_em from pessoa where id = %s",
                         (base_deputado_e_senador.absorver,)).fetchone()[0] is not None
    assert banco.execute("select fundida_em from pessoa where id = %s",
                         (base_fusao_mesma_vaga.absorver,)).fetchone()[0] is None


def test_fusao_nao_faz_chamada_de_rede(banco, base_deputado_e_senador, bloquear_rede):
    import socket
    with pytest.raises(RuntimeError, match="rede bloqueada"):   # a fixture esta de fato armada
        socket.socket()
    fusao.resolver_todas(banco)
    assert banco.execute("select count(*) from pessoa_fusao").fetchone()[0] == 1


def test_uma_pessoa_e_absorvida_uma_vez_so(banco, base_deputado_e_senador):
    """Unicidade em `absorvida`, no banco: nem operador com SQL na mao grava a segunda."""
    b = base_deputado_e_senador
    fusao.executar(banco, b.manter, b.absorver, "cpf_hash")
    linha = banco.execute("select mantida, evidencia, coleta_id from pessoa_fusao").fetchone()
    with pytest.raises(psycopg.errors.UniqueViolation), banco.transaction():
        banco.execute(
            "insert into pessoa_fusao (mantida, absorvida, evidencia, movidos, coleta_id) "
            "values (%s, %s, %s, %s, %s)", (linha[0], b.absorver, linha[1], "{}", linha[2]))


def test_pessoa_nao_pode_ser_fundida_em_si_mesma(banco, base_deputado_e_senador):
    b = base_deputado_e_senador
    with pytest.raises(ValueError, match="mesma pessoa"):
        fusao.executar(banco, b.manter, b.manter, "cpf_hash")


def test_pessoa_inexistente_falha_alto(banco, base_deputado_e_senador):
    b = base_deputado_e_senador
    with pytest.raises(LookupError, match="pessoa"):
        fusao.executar(banco, b.manter, 10_000_000, "cpf_hash")
