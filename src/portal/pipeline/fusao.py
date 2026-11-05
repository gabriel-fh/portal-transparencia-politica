"""Fusao de pessoa pelo cpf_hash do TSE (Tarefa 8b): o mesmo ser humano em uma linha so.

Fecha a lacuna que `identidade` nomeia: o mesmo ser humano como deputado e como senador virava DUAS
linhas `pessoa`, com o historico partido em dois, e o teste de unicidade de identificador passava
limpo justamente porque eram pessoas distintas.

O ELO CORRE DE CANDIDATURA PARA CANDIDATURA, nunca de pessoa para pessoa. `pessoa.cpf_hash` existe
no schema desde a 003 e esta morta: nenhum carregador a preenche (a coluna `cpf` do CSV da Camara vem
vazia nas 7889 linhas e o Senado nao publica CPF, medido em 2026-11-04). `candidatura.cpf_hash` e
`HMAC-SHA256(pepper, cpf)` e vem preenchida nos anos em que o TSE publica o CPF (100% das 2630
candidaturas de SP em 2026; 0% em 2024, que o TSE suprime inteiro). O pepper nao pode ser rotacionado
sem rebaixar todas as eras, entao o hash e estavel no tempo, e e isso que torna o elo possivel.

NAO E OPERACAO DE APAGAR. A linha absorvida FICA, com `fundida_em` apontando para a mantida e um
registro em `pessoa_fusao` com a contagem do que moveu. Nenhuma tabela de fato tem linha apagada por
esta operacao, e nenhuma decisao humana e desfeita: onde a fusao nao consegue fazer as duas coisas,
ela RECUSA e devolve o caso para gente.

As tres recusas, e as tres sao julgamento humano disfarcado de conflito de constraint:
- duas pessoas com identificador do MESMO sistema de cadastro ('camara' ou 'senado'): o indice unico
  parcial da 009 as recusa, e qual dos dois registros e o canonico nao se decide por cpf_hash;
- duas candidaturas na MESMA vaga (ano, cargo, turno): o indice da 011 as recusa, e e a constraint
  acertando, porque o mesmo ser humano nao disputa a mesma vaga duas vezes, logo uma das duas
  atribuicoes esta errada e o cpf_hash igual nao diz qual;
- dois mandatos na mesma chave (pessoa, cargo, inicio): fundir pediria deduplicar, e deduplicar e
  apagar.

'tse' e o unico sistema em que a colisao de identificador NAO e julgamento, e a razao esta na
migracao 008: o identificador 'tse' e "o da primeira candidatura resolvida", e as demais eleicoes
ligam so por `candidatura.pessoa_id`. Dois deles para um ser humano nao sao contradicao, sao o
desenho. Medido: o caso central da tarefa (deputado mais senador) colide em 'tse' SEMPRE, porque
`resolver` da um a cada pessoa, entao recusar essa colisao recusaria 100% das candidatas. O
tratamento e o que o Ruling 89 ja definiu para "este identificador aponta para candidatura que nao e
mais desta pessoa": a linha FICA na absorvida, `candidatura_id` vai a nulo e o metodo vira
`nome_nascimento_perdida`. Apagar a linha liberaria a chave `(sistema, id_externo)` e um terceiro
poderia cria-la de novo; e o identificador com esse metodo nao e lixo, e a proveniencia que sobra
quando a evidencia morre (ver a guarda `ocupada` em `identidade`, e o Ruling 86 em `aprovar`).
"""
from dataclasses import dataclass, field

from psycopg.types.json import Jsonb

from portal.pipeline import identidade

# Toda tabela com chave estrangeira para `pessoa`. Medido com `grep -rn "references pessoa" sql/`:
# sao estas seis e mais `pessoa.fundida_em`, que a propria fusao escreve. Uma tabela esquecida e o
# defeito tipico desta operacao, e um teste que so confere o total nao a pega: por isso a lista e
# explicita, `movidos` traz uma chave por tabela mesmo quando a contagem e zero, e a pos-condicao
# `_exigir_nada_sobrou` reconfere linha por linha.
TABELAS = ("pessoa_alias", "pessoa_identificador", "mandato", "candidatura", "filiacao",
           "identidade_decisao")

# Os sistemas do indice unico parcial da 009 (`where sistema in ('camara','senado','tse')`). 'tcu' e
# 'cgu' ficam de fora la porque podem ter varios identificadores por pessoa, e por isso tambem nao
# colidem aqui. Se a 009 mudar, esta lista muda junto, senao a guarda deixa de corresponder ao indice
# que ela existe para nao violar.
SISTEMAS_UNICOS = ("camara", "senado", "tse")
EVIDENCIA_CPF = "cpf_hash"

# Tabelas em que sobrar linha na absorvida e DEFEITO, e nao caso legitimo. Fora da lista ficam
# `pessoa_alias` e `filiacao` (o fato identico nas duas pessoas nao e movido nem apagado) e
# `pessoa_identificador` (o 'tse' retido pelo Ruling 89).
SEM_RESIDUO = ("mandato", "candidatura", "identidade_decisao")

# Uma reatribuicao por tabela, em constante, pelo mesmo motivo que `LIBERAR_LIGACAO_REBAIXADA` em
# `identidade`: o teste da pos-condicao desarma UMA delas para provar que a pos-condicao pega a
# tabela que ficou para tras. Todas recebem o mesmo dicionario de parametros.
MOVER: dict[str, str] = {
    # O MESMO alias nas duas pessoas e o mesmo fato gravado duas vezes; mover pediria deduplicar, e
    # deduplicar e apagar. A linha identica fica onde esta (a absorvida tambem fica) e e contada em
    # `movidos.nao_movidos`. Nada se perde: a mantida ja tem a mesma linha.
    "pessoa_alias":
        "update pessoa_alias set pessoa_id = %(manter)s where pessoa_id = %(absorver)s "
        "and not exists (select 1 from pessoa_alias m where m.pessoa_id = %(manter)s "
        "and m.alias = pessoa_alias.alias)",
    # `retidos` sao os sistemas em que a mantida JA tem identificador; hoje so 'tse' chega aqui,
    # porque os demais fazem a fusao recusar antes.
    "pessoa_identificador":
        "update pessoa_identificador set pessoa_id = %(manter)s where pessoa_id = %(absorver)s "
        "and not (sistema = any(%(retidos)s::text[]))",
    "mandato":
        "update mandato set pessoa_id = %(manter)s where pessoa_id = %(absorver)s",
    "candidatura":
        "update candidatura set pessoa_id = %(manter)s where pessoa_id = %(absorver)s",
    # mesma regra do alias: filiacao identica nas duas e um fato so
    "filiacao":
        "update filiacao set pessoa_id = %(manter)s where pessoa_id = %(absorver)s "
        "and not exists (select 1 from filiacao m where m.pessoa_id = %(manter)s "
        "and m.partido = filiacao.partido and m.inicio is not distinct from filiacao.inicio)",
    # A decisao TEM de acompanhar a ligacao, inclusive a humana: a ligacao da candidatura vai para a
    # mantida, e decisao `ativa` que ficasse atras provaria ligacao de outra pessoa, que e exatamente
    # o que a pos-condicao do Ruling 84 reprova. Mover nao desfaz o veredito do humano: `revisor`
    # continua la e as duas pessoas sao o mesmo ser humano, entao o veredito segue valendo, agora
    # sob um id so.
    "identidade_decisao":
        "update identidade_decisao set pessoa_id = %(manter)s where pessoa_id = %(absorver)s",
}


@dataclass(frozen=True)
class Fusao:
    """Um par proposto. `manter` e sempre a de MENOR id (a mais antiga), por ser deterministico."""
    manter: int
    absorver: int
    cpf_hash: bytes
    evidencia: str = EVIDENCIA_CPF


@dataclass(frozen=True)
class Resumo:
    fundidas: int
    recusadas: int
    movidos: dict[str, int] = field(default_factory=dict)
    # a mensagem de cada recusa, inteira: recusa e trabalho humano pendente, e quem le o Resumo
    # precisa saber qual caso parou e por que, sem ir ao log
    recusas: tuple[str, ...] = ()


class ResiduoDeFusao(RuntimeError):
    """Pos-condicao: sobrou fato apontando para a absorvida numa tabela que nao admite residuo.

    Significa tabela esquecida na reatribuicao, ou linha inserida por outro escritor no meio da
    transacao. A transacao inteira ja foi desfeita: nada parcial ficou publicado.
    """


def _cpf_hashes(conn, pessoa_id: int) -> set[bytes]:
    """Os cpf_hash que esta pessoa prova ter, por decisao ATIVA.

    So `ativa`: `perdida` e `recusada` sao evidencia morta (Rulings 78 e 82), e a fusao e a operacao
    que menos pode aceitar evidencia caduca. Sem este filtro, uma ligacao que o rebaixamento liberou
    voltaria a valer como prova de identidade pela porta da fusao.
    """
    return {bytes(h) for (h,) in conn.execute(
        "select distinct c.cpf_hash from identidade_decisao d join candidatura c on c.id = d.candidatura_id "
        "where d.pessoa_id = %s and d.estado = 'ativa' and c.cpf_hash is not null", (pessoa_id,))}


def candidatas(conn) -> list[Fusao]:
    """Os pares que o cpf_hash do TSE diz serem o mesmo ser humano.

    Agrupa por `candidatura.cpf_hash` as pessoas ligadas por decisao ATIVA e devolve os grupos com
    mais de uma pessoa distinta. Pessoa ja fundida fica de fora, e e isso que torna `resolver_todas`
    idempotente: depois da fusao o grupo tem uma pessoa viva so e deixa de ser candidato.

    Grupo de tres pessoas vira DOIS pares, os dois com a mesma `manter` (a de menor id), para que
    nenhuma cadeia de `fundida_em` se forme.
    """
    grupos = conn.execute(
        "select c.cpf_hash, array_agg(distinct d.pessoa_id) from identidade_decisao d "
        "join candidatura c on c.id = d.candidatura_id "
        "join pessoa p on p.id = d.pessoa_id "
        "where d.estado = 'ativa' and c.cpf_hash is not null and p.fundida_em is null "
        "group by c.cpf_hash having count(distinct d.pessoa_id) > 1 order by c.cpf_hash").fetchall()
    propostas = []
    for cpf_hash, pessoas in grupos:
        manter, *absorver = sorted(pessoas)
        propostas += [Fusao(manter, outra, bytes(cpf_hash), EVIDENCIA_CPF) for outra in absorver]
    return propostas


def _travar(conn, pessoa_id: int, papel: str) -> tuple[int | None, int]:
    linha = conn.execute(
        "select fundida_em, coleta_id from pessoa where id = %s for update", (pessoa_id,)).fetchone()
    if linha is None:
        raise LookupError(f"pessoa {pessoa_id} ({papel}) nao existe")
    return linha


def _identificadores(conn, pessoa_id: int) -> dict[str, tuple[str, str | None]]:
    """sistema -> (id_externo, revisor), so dos sistemas que o indice da 009 torna unicos."""
    return {
        sistema: (id_externo, revisor)
        for sistema, id_externo, revisor in conn.execute(
            "select sistema, id_externo, revisor from pessoa_identificador "
            "where pessoa_id = %s and sistema = any(%s::text[])", (pessoa_id, list(SISTEMAS_UNICOS)))
    }


def _exigir_sem_colisao_de_identificador(conn, manter: int, absorver: int) -> list[str]:
    """Devolve os sistemas RETIDOS (nao movidos); levanta ValueError no que e julgamento humano."""
    da_mantida = _identificadores(conn, manter)
    da_absorvida = _identificadores(conn, absorver)
    retidos = []
    for sistema in sorted(set(da_mantida) & set(da_absorvida)):
        chave_mantida, _ = da_mantida[sistema]
        chave_absorvida, revisor_absorvida = da_absorvida[sistema]
        if sistema != identidade.SISTEMA_TSE:
            raise ValueError(
                f"as duas pessoas tem identificador do sistema {sistema!r} ({manter} e {chave_mantida!r}, "
                f"{absorver} e {chave_absorvida!r}): reaponta-lo violaria o indice unico parcial da "
                f"migracao 009, e qual dos dois cadastros e o canonico nao se decide por cpf_hash")
        if revisor_absorvida is not None:
            raise ValueError(
                f"o identificador {sistema!r} {chave_absorvida!r} da pessoa {absorver} e humano "
                f"(revisor {revisor_absorvida!r}) e a mantida {manter} ja tem o {chave_mantida!r}: "
                f"solta-lo desfaria decisao humana, e a fusao nao desfaz decisao humana")
        retidos.append(sistema)
    return retidos


def _exigir_sem_colisao_de_vaga(conn, manter: int, absorver: int) -> None:
    """Ruling 78 e migracao 011: uma pessoa, uma candidatura por (ano, cargo, turno).

    Mensagem propria em vez de `UniqueViolation` crua: quem le isto precisa saber QUAIS candidaturas
    e QUAL vaga, porque o trabalho que sobra e decidir qual das duas atribuicoes esta errada.
    """
    conflito = conn.execute(
        "select a.id, b.id, a.ano, upper(btrim(a.cargo)), a.turno from candidatura a "
        "join candidatura b on b.pessoa_id = %(manter)s and b.ano = a.ano "
        "and upper(btrim(b.cargo)) = upper(btrim(a.cargo)) and b.turno is not distinct from a.turno "
        "where a.pessoa_id = %(absorver)s order by a.id limit 1",
        {"manter": manter, "absorver": absorver}).fetchone()
    if conflito is not None:
        da_absorvida, da_mantida, ano, cargo, turno = conflito
        raise ValueError(
            f"as duas pessoas tem candidatura na mesma vaga de {ano}, {cargo!r}, turno {turno}: a "
            f"{da_absorvida} e da pessoa {absorver} e a {da_mantida} e da pessoa {manter}. O mesmo ser "
            f"humano nao disputa a mesma vaga duas vezes, logo uma das duas atribuicoes esta errada, e "
            f"o cpf_hash igual nao diz qual: a fusao nao escolhe")


def _exigir_sem_colisao_de_mandato(conn, manter: int, absorver: int) -> None:
    """`mandato` tem unique (pessoa_id, cargo, inicio): duas linhas na mesma chave colidiriam.

    Fundi-las pediria deduplicar, e deduplicar e apagar: fora do desenho desta tarefa. NAO alcancavel
    por carregador nenhum hoje (so `carregar_senado_mandatos` escreve mandato, e duas pessoas com
    identificador 'senado' ja sao recusadas antes), e esta guarda existe porque "nao alcancavel hoje"
    ja deixou de ser verdade duas vezes neste projeto, as duas por causa de um conserto.
    """
    conflito = conn.execute(
        "select a.id, b.id, a.cargo, a.inicio from mandato a "
        "join mandato b on b.pessoa_id = %(manter)s and b.cargo = a.cargo "
        "and b.inicio is not distinct from a.inicio "
        "where a.pessoa_id = %(absorver)s order by a.id limit 1",
        {"manter": manter, "absorver": absorver}).fetchone()
    if conflito is not None:
        da_absorvida, da_mantida, cargo, inicio = conflito
        raise ValueError(
            f"as duas pessoas tem mandato na mesma chave ({cargo!r} desde {inicio}): a linha "
            f"{da_absorvida} da pessoa {absorver} e a {da_mantida} da pessoa {manter}. Mover violaria "
            f"a unicidade de mandato e juntar as duas seria apagar uma: a fusao nao apaga fato")


def _coleta_da_evidencia(conn, absorver: int, coleta_da_pessoa: int) -> int:
    """A coleta do TSE que trouxe o cpf_hash do elo, que e a proveniencia honesta desta linha.

    Sem candidatura com cpf_hash (fusao pedida por humano com outra evidencia), cai para a coleta da
    propria pessoa absorvida: nenhuma linha de `coleta` e inventada para satisfazer o NOT NULL.
    """
    linha = conn.execute(
        "select c.coleta_id from identidade_decisao d join candidatura c on c.id = d.candidatura_id "
        "where d.pessoa_id = %s and d.estado = 'ativa' and c.cpf_hash is not null "
        "order by c.coleta_id desc limit 1", (absorver,)).fetchone()
    return linha[0] if linha is not None else coleta_da_pessoa


def _exigir_nada_sobrou(conn, absorver: int) -> None:
    """Pos-condicao, DENTRO da transacao: nenhum fato ficou apontando para a absorvida.

    Irma da do Ruling 84, e necessaria porque aquela nao ve estas tabelas: `_exigir_invariante`
    confere ligacao contra evidencia (candidatura e identidade_decisao) e nao sabe que `mandato`
    existe. Esquecer `mandato` passaria limpo por ela, e tabela esquecida e o defeito tipico desta
    operacao. `pessoa_alias`, `filiacao` e `pessoa_identificador` ficam de fora porque neles o
    residuo e legitimo e contado.
    """
    sobrou = {
        tabela: conn.execute(
            f"select count(*) from {tabela} where pessoa_id = %s", (absorver,)).fetchone()[0]
        for tabela in SEM_RESIDUO
    }
    faltando = {tabela: n for tabela, n in sobrou.items() if n}
    if faltando:
        raise ResiduoDeFusao(
            f"a fusao da pessoa {absorver} deixou fato para tras: "
            + ", ".join(f"{tabela} com {n} linha(s)" for tabela, n in sorted(faltando.items()))
            + "; a transacao inteira foi desfeita")


def executar(conn, manter: int, absorver: int, evidencia: str) -> int:
    """Funde `absorver` em `manter` e devolve quantas linhas de fato moveram.

    Tudo numa transacao: ou move tudo e grava `pessoa_fusao`, ou nada. A linha absorvida NAO e
    apagada: ganha `fundida_em` e fica.

    ORDEM DE LOCK: as duas pessoas em ordem CRESCENTE de id, depois candidatura, depois o resto. A
    ordem crescente e o que impede duas fusoes simultaneas de travarem uma na outra; a ordem pessoa,
    candidatura e a mesma de `identidade.aprovar`, entao fusao e tela de revisao nao invertem a ordem
    entre si. `resolver` faz a poda da fila depois da candidatura, e e so essa aresta que inverte: o
    Postgres pode abortar uma das duas com `deadlock detected`, que e falha segura (nada parcial fica
    publicado) e o chamador deve REPETIR.

    `evidencia` e texto livre porque uma fusao pode vir de um humano com outra prova na mao. Quando
    ela diz ser `cpf_hash`, a prova e CONFERIDA aqui: `executar` e publica, um id trocado funde dois
    seres humanos distintos, e esse e o pior defeito possivel neste projeto. Evidencia alegada que
    nao se confirma recusa a fusao.
    """
    if manter == absorver:
        raise ValueError(f"pessoa {manter} e a mesma pessoa dos dois lados: fusao precisa de duas linhas")
    if not evidencia or not evidencia.strip():
        raise ValueError("evidencia obrigatoria: fusao sem o que a justifique nao e auditavel")
    evidencia = evidencia.strip()
    with conn.transaction():
        primeiro, segundo = sorted((manter, absorver))
        travadas = {primeiro: _travar(conn, primeiro, "mantida" if primeiro == manter else "absorvida"),
                    segundo: _travar(conn, segundo, "mantida" if segundo == manter else "absorvida")}
        fundida_da_absorvida, coleta_da_absorvida = travadas[absorver]
        fundida_da_mantida, _ = travadas[manter]
        if fundida_da_absorvida is not None:
            raise ValueError(
                f"pessoa {absorver} ja fundida em {fundida_da_absorvida}: uma pessoa e absorvida uma "
                f"vez so, e a segunda fusao moveria fato que nao esta mais nela")
        if fundida_da_mantida is not None:
            raise ValueError(
                f"pessoa {manter}, que receberia a fusao, ja fundida em {fundida_da_mantida}: fundir "
                f"dentro dela criaria cadeia, e cadeia obriga todo consumidor a seguir o ponteiro em "
                f"recursao. Funda em {fundida_da_mantida}")
        if evidencia == EVIDENCIA_CPF:
            comum = _cpf_hashes(conn, manter) & _cpf_hashes(conn, absorver)
            if not comum:
                raise ValueError(
                    f"as pessoas {manter} e {absorver} nao compartilham cpf_hash nenhum por decisao "
                    f"ativa: a evidencia {EVIDENCIA_CPF!r} alegada nao se confirma, e fundir dois seres "
                    f"humanos distintos e o pior defeito deste projeto")

        retidos = _exigir_sem_colisao_de_identificador(conn, manter, absorver)
        _exigir_sem_colisao_de_vaga(conn, manter, absorver)
        _exigir_sem_colisao_de_mandato(conn, manter, absorver)

        # Lidos ANTES de mover, senao nao ha o que ler depois: as candidaturas que esta transacao
        # toca (para a pos-condicao do Ruling 84) e o que a absorvida tinha de identificador (para o
        # registro em `pessoa_fusao`, que e o que torna a operacao auditavel).
        tocadas = [cid for (cid,) in conn.execute(
            "select c.id from candidatura c where c.pessoa_id = %(absorver)s "
            "union select d.candidatura_id from identidade_decisao d where d.pessoa_id = %(absorver)s",
            {"absorver": absorver})]
        identificadores = conn.execute(
            "select sistema, id_externo from pessoa_identificador where pessoa_id = %s "
            "order by sistema, id_externo", (absorver,)).fetchall()

        parametros = {"manter": manter, "absorver": absorver, "retidos": retidos}
        movidos: dict[str, object] = {}
        for tabela in TABELAS:
            with conn.cursor() as c:
                c.execute(MOVER[tabela], parametros)
                movidos[tabela] = c.rowcount

        # Ruling 89, aplicado ao identificador 'tse' que ficou com a absorvida: a candidatura dele
        # agora e da mantida, entao o ponteiro sai e o metodo diz que a evidencia morreu. A linha
        # FICA, e com ela a chave `(sistema, id_externo)`, que apagada poderia ser recriada por um
        # terceiro. `revisor is null` e a mesma guarda do Ruling 89: linha humana nunca e tocada (e
        # aqui ela nem chega, porque a colisao com revisor ja recusou a fusao acima).
        if retidos:
            conn.execute(
                "update pessoa_identificador set candidatura_id = null, metodo = %s "
                "where pessoa_id = %s and sistema = any(%s::text[]) and revisor is null",
                (identidade.METODO_PERDIDO, absorver, retidos))

        movidos["nao_movidos"] = {
            tabela: conn.execute(
                f"select count(*) from {tabela} where pessoa_id = %s", (absorver,)).fetchone()[0]
            for tabela in TABELAS
        }
        movidos["identificadores_da_absorvida"] = [list(linha) for linha in identificadores]

        conn.execute("update pessoa set fundida_em = %s where id = %s", (manter, absorver))
        conn.execute(
            "insert into pessoa_fusao (mantida, absorvida, evidencia, movidos, coleta_id) "
            "values (%s, %s, %s, %s, %s)",
            (manter, absorver, evidencia, Jsonb(movidos),
             _coleta_da_evidencia(conn, absorver, coleta_da_absorvida)))

        # Ruling 84: a fusao reatribui os DOIS lados da invariante (`candidatura.pessoa_id` e
        # `identidade_decisao.pessoa_id`), entao esquecer um dos dois e exatamente o que ela pega.
        # Vem ANTES de `_exigir_nada_sobrou` de proposito: quando as duas reprovam, a mensagem util
        # e a que nomeia a candidatura e as duas pessoas, nao a que conta linhas.
        identidade._exigir_invariante(conn, tocadas)
        _exigir_nada_sobrou(conn, absorver)
    return sum(movidos[tabela] for tabela in TABELAS)


def resolver_todas(conn) -> Resumo:
    """Executa toda candidata; recusa e CONTADA, nao levantada.

    Recusa e trabalho humano pendente (vaga disputada pelas duas, cadastro repetido no mesmo
    sistema), nao falha da rodada: derrubar a rodada inteira por um caso de julgamento deixaria as
    demais pessoas partidas em duas por tempo indefinido. Cada fusao tem a sua transacao, entao a
    recusa de uma nao desfaz as outras. `ResiduoDeFusao` e `InvarianteViolada` NAO sao capturadas:
    sao defeito de codigo, e defeito de codigo para a rodada.
    """
    fundidas = recusadas = 0
    total: dict[str, int] = {tabela: 0 for tabela in TABELAS}
    recusas: list[str] = []
    for proposta in candidatas(conn):
        try:
            executar(conn, proposta.manter, proposta.absorver, proposta.evidencia)
        except (ValueError, LookupError) as erro:
            recusadas += 1
            recusas.append(f"pessoas {proposta.manter} e {proposta.absorver}: {erro}")
            continue
        fundidas += 1
        movidos = conn.execute(
            "select movidos from pessoa_fusao where absorvida = %s", (proposta.absorver,)).fetchone()[0]
        for tabela in TABELAS:
            total[tabela] += movidos[tabela]
    return Resumo(fundidas, recusadas, total, tuple(recusas))


def fusoes_com_fato_na_absorvida(conn) -> list[tuple[int, int, str, int]]:
    """INVARIANTE, lida de fora: tem de devolver lista vazia, sempre.

    Irma de `identidade.ligacoes_sem_decisao_ativa`. A pos-condicao confere a transacao e aborta;
    esta responde "o banco esta consistente agora?", que e o que um operador precisa depois de
    alguem escrever nestas tabelas por fora do modulo. Devolve (mantida, absorvida, tabela, linhas).
    """
    consulta = " union all ".join(
        f"select f.mantida, f.absorvida, '{tabela}', count(*) from pessoa_fusao f "
        f"join {tabela} t on t.pessoa_id = f.absorvida group by 1, 2"
        for tabela in SEM_RESIDUO)
    return conn.execute(consulta + " order by 2, 3").fetchall()
