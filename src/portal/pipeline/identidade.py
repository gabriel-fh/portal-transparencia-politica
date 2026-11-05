"""Pipeline de identidade: liga o parlamentar de um sistema a candidatura do TSE, com fila humana.

A decisao e do `portal.identity` (logica pura); este modulo so persiste. O aceite automatico exige
data de nascimento confirmada nas duas bases, e quem garante isso e `identity.casar`, o unico
caminho capaz de devolver ACEITE. Nada aqui reimplementa limiar, data ou ambiguidade.

Dois fatos, duas tabelas (Ruling 69):
- `pessoa_identificador ('tse', ...)`: quem e a pessoa no TSE. No maximo UM por pessoa (a chave
  `(sistema, id_externo)` e um indice unico parcial no banco o impoem), o da primeira candidatura
  resolvida. Nunca tem o `id_externo` reescrito.
- `identidade_decisao`: a evidencia de UM par (registro, candidatura), em toda eleicao, com metodo,
  confianca, score, as duas coletas (registro e candidatura) e quem decidiu. A auditoria de "todo
  aceite automatico tem data confirmada" roda aqui.
E a fila: item `pendente` em `fila_identidade`, um por par.

Regras de projeto:
- Decisao humana e imutavel para o algoritmo, POR PAR e nao por registro: o par com `revisor` (na
  decisao ou no item de fila) fica fora do bloqueio e nenhuma escrita automatica toca linha com
  `revisor`; os OUTROS pares do mesmo registro sao reavaliados como os de qualquer registro. Dar a
  imutabilidade ao registro inteiro congelava a reavaliacao do Ruling 70 nos demais pares dele, e o
  efeito medido era aceite automatico publicado com data divergente, sem revogacao nem revisao.
- Decisao algoritmica e REAVALIADA a cada rodada (Ruling 70): o aceite cuja data deixou de
  confirmar vira `perdida` (a ligacao fica, o par volta para a fila). Nao reatribuir em silencio:
  uma candidatura que ja pertence a outra pessoa nunca e tomada, o aceite vira fila.
- Escopo (Ruling 66, 68, 74): a poda da fila, as escritas e o `Resumo` respeitam o escopo.

Lacuna conhecida e nomeada: `resolver` NAO funde pessoas. O mesmo ser humano como deputado e como
senador continua sendo duas linhas `pessoa`. O elo para isso e o CPF, que so o TSE publica, e hoje
ele existe de um lado so: `candidatura.cpf_hash` vem preenchido e `pessoa.cpf_hash` NAO, porque
nenhum carregador a preenche (a coluna `cpf` do CSV da Camara vem vazia nas 7889 linhas, medido; o
Senado nao publica CPF). Logo o elo disponivel hoje corre de candidatura para candidatura
(`identity.casar_por_cpf` sobre `candidatura.cpf_hash`), e fundir pessoas por ele e trabalho de uma
tarefa propria, destrutiva (reatribui chaves estrangeiras), que nao esta aqui.
"""
from collections.abc import Collection
from dataclasses import dataclass

from portal import identity
from portal.identity import Decisao, Registro

# sistema -> DS_CARGO da candidatura que o representa
CARGO_DO_SISTEMA = {"camara": "DEPUTADO FEDERAL", "senado": "SENADOR"}
SISTEMA_TSE = "tse"
METODO_AUTOMATICO = "nome_nascimento"
METODO_PERDIDO = "nome_nascimento_perdida"   # so em pessoa_identificador.metodo
METODO_HUMANO = "humano"
MOTIVO_PERDIDO = "aceite automatico perdido: a candidatura deixou de confirmar a data de nascimento"


@dataclass(frozen=True)
class Resumo:
    """Todo registro do escopo cai em exatamente um balde; os seis primeiros campos somam o total.

    Os dois ultimos NAO entram na soma, e nenhum dos dois conta registro.
    """
    aceites: int
    fila: int
    rejeicoes: int
    sem_candidato: int
    # registros com decisao humana. Os pares ALGORITMICOS deles sao reavaliados como os de qualquer
    # registro (a imutabilidade e do par); o balde continua sendo do registro, e e aqui que ele soma
    ja_decididos: int = 0
    reprovados: int = 0     # sem par porque o unico candidato do bloqueio foi reprovado por humano
    # FORA da soma dos baldes: ids pedidos em `escopo` que nao casam com nenhum registro do sistema.
    # Sinal de que quem chamou e o banco discordam (deputado que saiu, id errado); nunca silencioso.
    escopo_nao_casado: int = 0
    # FORA da soma dos baldes, e em outra unidade: PARES (registro, candidatura) que esta rodada
    # deixou pendentes na fila. Difere de `fila` quando o par que espera humano e de um registro que
    # caiu em outro balde: aceite novo em outro par do mesmo registro, ou decisao humana. Sem este
    # numero, um rebaixamento abre item de fila que ninguem que le o `Resumo` fica sabendo.
    itens_de_fila: int = 0


def _chave_tse(ano: int, turno: int | None, sg_ue: str | None, sq_candidato: str) -> str:
    """id_externo do identificador 'tse'. Turno e unidade eleitoral entram: o SQ sozinho colide entre
    municipios (91 pares medidos em 2012, migracao 006) e entre turnos."""
    return f"{ano}:{'' if turno is None else turno}:{sg_ue or ''}:{sq_candidato}"


def _confianca(score: float) -> float:
    return min(1.0, round(score, 3))


def _cargo(sistema: str) -> str:
    if sistema not in CARGO_DO_SISTEMA:
        raise ValueError(f"sistema {sistema!r} sem resolucao de identidade (esperado: {sorted(CARGO_DO_SISTEMA)})")
    return CARGO_DO_SISTEMA[sistema]


def resolver(conn, sistema: str, ano_tse: int, *, escopo: Collection[str] | None = None) -> Resumo:
    """Casa os registros de `sistema` com as candidaturas de `ano_tse` e grava aceites e fila.

    Idempotente. Escritas numa transacao: ou grava tudo ou nada.

    `escopo` e uma colecao de `id_externo` (texto) do sistema; o padrao (None) e todos, que e o que um
    backfill quer. Com escopo, so esses registros entram no bloqueio, nas escritas, na poda da fila e
    no `Resumo`; a fila dos demais nao e tocada. Escopo que nao casa com nenhum registro do sistema
    (vazio, inteiros, ids inexistentes) levanta ValueError: quem quer rodar tudo passa None. Se so ALGUNS
    nao casam, a rodada segue com os que casaram e `Resumo.escopo_nao_casado` conta os demais (Ruling 76).

    Falha alto se nao ha NENHUMA candidatura do cargo do sistema no ano pedido: isso e corpo errado ou
    ano sem eleicao desse cargo, nao "nenhum candidato".

    A TAXA DE ACEITE E PROPRIEDADE DO ESCOPO, nao da funcao. Medido em 2026-11-05, ambos corretos:
    77,8% (504 de 648) e o numero de (camara, legislatura 57, TSE 2026), o escopo dos deputados em
    exercicio; 8,9% (701 de 7889) e o do cadastro inteiro da Camara contra 2026, em que 84% nunca
    disputou 2026. O piso de 70% vale so para o primeiro.
    """
    cargo = _cargo(sistema)
    total_cargo = conn.execute(
        "select count(*) from candidatura where ano = %s and upper(btrim(cargo)) = %s", (ano_tse, cargo)
    ).fetchone()[0]
    if total_cargo == 0:
        raise ValueError(f"nenhuma candidatura de {cargo!r} em {ano_tse}: corpo errado, ano sem esse cargo "
                         f"ou candidaturas nao carregadas")

    # id do registro -> pessoa, em memoria (o bloqueio e em memoria)
    linhas = conn.execute(
        "select i.id_externo, p.id, p.nome_civil, p.nascimento, i.coleta_id, "
        "exists (select 1 from pessoa_identificador h where h.pessoa_id = p.id and h.revisor is not null) "
        "or exists (select 1 from identidade_decisao d where d.sistema = i.sistema "
        "and d.id_externo = i.id_externo and d.revisor is not null) "
        "from pessoa_identificador i join pessoa p on p.id = i.pessoa_id "
        "where i.sistema = %s order by p.id, i.id_externo", (sistema,)
    ).fetchall()
    nao_casados = 0
    if escopo is not None:
        nao_texto = [e for e in escopo if not isinstance(e, str)]
        if nao_texto:
            raise ValueError(f"escopo deve ser de id_externo em texto, recebi {nao_texto[:3]!r}")
        pedidos = set(escopo)
        casados = pedidos & {linha[0] for linha in linhas}
        if not casados:
            raise ValueError(
                f"escopo pediu {len(pedidos)} id_externo e 0 casaram com o sistema {sistema!r}"
                + ("; para rodar tudo passe escopo=None, nao uma lista vazia" if not pedidos else ""))
        nao_casados = len(pedidos - casados)
        linhas = [linha for linha in linhas if linha[0] in casados]

    pessoa_de: dict[str, int] = {}
    coleta_do_registro: dict[str, int] = {}
    registros: list[Registro] = []
    # registros com decisao humana: balde `ja_decididos`. NAO saem da reavaliacao (a imutabilidade e
    # do par, e o par humano e protegido par a par, mais abaixo)
    com_humano: set[str] = set()
    for id_externo, pessoa_id, nome, nascimento, coleta_reg, tem_humano in linhas:
        if tem_humano:
            com_humano.add(id_externo)
        pessoa_de[id_externo] = pessoa_id
        coleta_do_registro[id_externo] = coleta_reg
        registros.append(Registro(sistema, id_externo, nome, nascimento))
    # a poda da fila so pode alcancar registro que ESTA rodada avaliou, e nao todo registro lido
    ids_do_escopo = list(pessoa_de)

    # id da candidatura (texto) -> (id, chave tse, dono atual, coleta)
    candidaturas: dict[str, tuple] = {}
    candidatos: list[Registro] = []
    for cid, turno, sg_ue, sq, nome, nascimento, pessoa_id, coleta_id in conn.execute(
        "select id, turno, sg_ue, sq_candidato, nome_civil, nascimento, pessoa_id, coleta_id from candidatura "
        "where ano = %s and upper(btrim(cargo)) = %s and nome_civil is not null order by id", (ano_tse, cargo)
    ):
        candidaturas[str(cid)] = (cid, _chave_tse(ano_tse, turno, sg_ue, sq), pessoa_id, coleta_id)
        candidatos.append(Registro(SISTEMA_TSE, str(cid), nome, nascimento))

    # Pares intocaveis para o algoritmo, UM A UM: ficam fora do resultado de `casar`, entao nenhuma
    # rodada produz linha capaz de sobrescrever a decisao humana. Duas fontes porque sao dois fatos: a
    # decisao humana vive em `identidade_decisao` (Ruling 69) e a reprovacao, que nao gera decisao,
    # vive no item de fila. Nenhuma das duas tira os OUTROS pares do registro da reavaliacao.
    decididos = {
        (sistema, id_externo, SISTEMA_TSE, str(cid))
        for id_externo, cid in conn.execute(
            "select f.id_externo, f.candidatura_id from fila_identidade f "
            "join candidatura c on c.id = f.candidatura_id "
            "where f.sistema = %s and f.estado <> 'pendente' and c.ano = %s", (sistema, ano_tse))
    }
    decididos |= {
        (sistema, id_externo, SISTEMA_TSE, str(cid))
        for id_externo, cid in conn.execute(
            "select d.id_externo, d.candidatura_id from identidade_decisao d "
            "join candidatura c on c.id = d.candidatura_id "
            "where d.sistema = %s and c.ano = %s and d.revisor is not null", (sistema, ano_tse))
    }
    com_par_decidido = {d[1] for d in decididos}
    dono_da_chave = dict(conn.execute(
        "select id_externo, pessoa_id from pessoa_identificador where sistema = %s", (SISTEMA_TSE,)).fetchall())
    ids_tse_da_pessoa: dict[int, set[str]] = {}
    for chave, pessoa_id in dono_da_chave.items():
        ids_tse_da_pessoa.setdefault(pessoa_id, set()).add(chave)
    # Decisoes ALGORITMICAS ativas desta eleicao: sao reavaliadas (Ruling 70). `d.revisor is null` e a
    # imutabilidade da decisao humana neste caminho, e e a unica coisa que a protege aqui: o registro
    # que tem um par humano nao e mais saltado, para que os seus outros pares sejam reavaliados.
    # `id_externo in pessoa_de` e o filtro de ESCOPO (Ruling 68): fora do escopo nada e tocado.
    ativas = {
        (id_externo, cid): (score, coleta_id)
        for id_externo, cid, score, coleta_id in conn.execute(
            "select d.id_externo, d.candidatura_id, d.score, d.coleta_id from identidade_decisao d "
            "join candidatura c on c.id = d.candidatura_id "
            "where d.sistema = %s and c.ano = %s and d.revisor is null and d.estado = 'ativa'", (sistema, ano_tse))
        if id_externo in pessoa_de
    }

    pares = identity.casar(registros, candidatos, decididos_por_humano=decididos)

    desfecho: dict[str, Decisao] = {}   # um Par por registro, logo um desfecho por registro
    aceitos_agora: set[tuple[str, int]] = set()
    para_fila: dict[tuple[str, int], tuple] = {}   # (id_externo, candidatura_id) -> (score, motivo, coleta_id)
    para_decidir: list[tuple] = []
    para_identificar: list[tuple] = []
    para_ligar: list[tuple] = []
    for par in pares:
        id_externo = par.registro.id_externo
        pessoa_id = pessoa_de[id_externo]
        cid, chave, dono_candidatura, coleta_cand = candidaturas[par.candidato.id_externo]
        decisao, motivo = par.decisao, par.motivo
        if decisao is Decisao.ACEITE:
            ocupada = (dono_candidatura not in (None, pessoa_id)
                       or dono_da_chave.get(chave, pessoa_id) != pessoa_id)
            if ocupada:
                decisao = Decisao.FILA
                motivo += "; candidatura ja atribuida a outra pessoa"
        desfecho[id_externo] = decisao
        if decisao is Decisao.ACEITE:
            aceitos_agora.add((id_externo, cid))
            confianca = _confianca(par.score)
            para_decidir.append((sistema, id_externo, cid, pessoa_id, confianca, par.score,
                                 coleta_cand, coleta_do_registro[id_externo]))
            # a candidatura e do registro mesmo que a pessoa ja tenha o seu unico identificador 'tse'
            para_ligar.append((pessoa_id, cid))
            dono_da_chave[chave] = pessoa_id
            if not ids_tse_da_pessoa.get(pessoa_id) or chave in ids_tse_da_pessoa[pessoa_id]:
                ids_tse_da_pessoa.setdefault(pessoa_id, set()).add(chave)
                para_identificar.append((pessoa_id, chave, confianca, cid, coleta_cand))
        elif decisao is Decisao.FILA:
            para_fila[(id_externo, cid)] = (par.score, motivo, coleta_cand)
    com_par = set(desfecho)

    # Ruling 70: aceite algoritmico que nao foi reconfirmado nesta rodada e rebaixado, nao apagado
    perdidos = [(ie, cid, dados) for (ie, cid), dados in ativas.items() if (ie, cid) not in aceitos_agora]
    perdidos_sem_par: set[str] = set()
    for ie, cid, (score, coleta_cand) in perdidos:
        if (ie, cid) not in para_fila:
            para_fila[(ie, cid)] = (score if score is not None else 0, MOTIVO_PERDIDO, coleta_cand)
        if ie not in com_par:
            perdidos_sem_par.add(ie)

    # A soma dos baldes e por REGISTRO (Ruling 47). Registro com decisao humana conta so em
    # `ja_decididos`, inclusive quando esta rodada decidiu outro par dele: a imutabilidade e do par,
    # mas o balde continua sendo do registro. Quantos PARES ficaram esperando humano esta em
    # `itens_de_fila`, fora da soma, porque par e registro nao sao a mesma unidade.
    aceites = fila = rejeicoes = 0
    for id_externo, decisao in desfecho.items():
        if id_externo in com_humano:
            continue
        if decisao is Decisao.ACEITE:
            aceites += 1
        elif decisao is Decisao.FILA:
            fila += 1
        else:
            rejeicoes += 1
    fila += len(perdidos_sem_par - com_humano)

    sem_par = [r.id_externo for r in registros if r.id_externo not in com_par
               and r.id_externo not in perdidos_sem_par and r.id_externo not in com_humano]
    reprovados = sum(1 for ie in sem_par if ie in com_par_decidido)
    sem_candidato = len(sem_par) - reprovados

    with conn.transaction():
        # a fila pendente dos registros DO ESCOPO passa a ser exatamente o que esta rodada achou; o id dos
        # itens que continuam e preservado (o revisor pode estar olhando um deles). Fora do escopo: intacto.
        conn.execute(
            "delete from fila_identidade f using candidatura c "
            "where c.id = f.candidatura_id and c.ano = %s and f.sistema = %s and f.estado = 'pendente' "
            "and f.id_externo = any(%s) "
            "and not exists (select 1 from unnest(%s::text[], %s::bigint[]) as n(ie, ci) "
            "where n.ie = f.id_externo and n.ci = f.candidatura_id)",
            (ano_tse, sistema, ids_do_escopo, [k[0] for k in para_fila], [k[1] for k in para_fila]),
        )
        with conn.cursor() as c:
            c.executemany(
                "insert into fila_identidade (sistema, id_externo, candidatura_id, score, motivo, coleta_id) "
                "values (%s, %s, %s, %s, %s, %s) "
                "on conflict (sistema, id_externo, candidatura_id) do update "
                "set score = excluded.score, motivo = excluded.motivo, coleta_id = excluded.coleta_id "
                "where fila_identidade.estado = 'pendente'",
                [(sistema, ie, ci, score, motivo, coleta) for (ie, ci), (score, motivo, coleta) in para_fila.items()],
            )
            c.executemany(
                "insert into identidade_decisao (sistema, id_externo, candidatura_id, pessoa_id, metodo, estado, "
                "confianca, score, coleta_id, coleta_registro_id) values (%s, %s, %s, %s, 'nome_nascimento', 'ativa', "
                "%s, %s, %s, %s) on conflict (sistema, id_externo, candidatura_id) do update set "
                "pessoa_id = excluded.pessoa_id, metodo = 'nome_nascimento', estado = 'ativa', "
                "confianca = excluded.confianca, score = excluded.score, coleta_id = excluded.coleta_id, "
                "coleta_registro_id = excluded.coleta_registro_id where identidade_decisao.revisor is null",
                para_decidir,
            )
            c.executemany(
                "update identidade_decisao set estado = 'perdida' "
                "where sistema = %s and id_externo = %s and candidatura_id = %s and revisor is null",
                [(sistema, ie, cid) for ie, cid, _ in perdidos],
            )
            c.executemany(
                "update pessoa_identificador set metodo = %s where sistema = 'tse' and candidatura_id = %s "
                "and revisor is null and metodo = %s",
                [(METODO_PERDIDO, cid, METODO_AUTOMATICO) for _, cid, _ in perdidos],
            )
            # so atualiza a propria linha algoritmica da mesma pessoa: linha com revisor nunca muda
            c.executemany(
                "insert into pessoa_identificador "
                "(pessoa_id, sistema, id_externo, confianca, metodo, candidatura_id, coleta_id) "
                "values (%s, 'tse', %s, %s, %s, %s, %s) "
                "on conflict (sistema, id_externo) do update set confianca = excluded.confianca, "
                "metodo = excluded.metodo, candidatura_id = excluded.candidatura_id, coleta_id = excluded.coleta_id "
                "where pessoa_identificador.revisor is null "
                "and pessoa_identificador.pessoa_id = excluded.pessoa_id",
                [(p, chave, conf, METODO_AUTOMATICO, cid, coleta) for p, chave, conf, cid, coleta in para_identificar],
            )
            c.executemany(
                "update candidatura set pessoa_id = %s where id = %s and (pessoa_id is null or pessoa_id = %s)",
                [(p, cid, p) for p, cid in para_ligar],
            )
    return Resumo(aceites, fila, rejeicoes, sem_candidato, len(com_humano), reprovados, nao_casados,
                  len(para_fila))


def _exigir_revisor(revisor: str) -> str:
    if not revisor or not revisor.strip():
        raise ValueError("revisor obrigatorio: decisao humana sem autor nao e decisao")
    return revisor.strip()


def _item_pendente(conn, fila_id: int) -> tuple[str, str, int, float]:
    linha = conn.execute(
        "select sistema, id_externo, candidatura_id, score, estado from fila_identidade where id = %s for update",
        (fila_id,)
    ).fetchone()
    if linha is None:
        raise LookupError(f"item {fila_id} nao existe na fila de identidade")
    if linha[4] != "pendente":
        raise ValueError(f"item {fila_id} nao esta pendente (estado {linha[4]!r}): decisao humana e definitiva")
    return linha[:4]


def aprovar(conn, fila_id: int, candidatura_id: int, revisor: str) -> None:
    """O humano confirma o par do item: o registro do item e a candidatura do item sao a mesma pessoa.

    `candidatura_id` tem de ser o do item (Ruling 71): o item JA e o par, aprovar outro par nao e
    aprovar, e criar. Grava a decisao `humano` em `identidade_decisao` e, so se a pessoa ainda nao tem
    identificador 'tse', o identificador. Nunca reescreve o `id_externo` de identificador existente.
    O `revisor` grava e, dai em diante, nenhuma rodada muda a linha.

    E a ultima barreira do sistema, entao desconfia do proprio item: score abaixo de
    `identity.REJEICAO_ABAIXO` e recusado, porque o algoritmo rejeita essa faixa e nunca a propoe, logo
    o item nao saiu de `resolver`. Nao ha teto: score alto SEM data confirmada vai para a fila
    legitimamente, e e justamente o caso que o portao da data produz.
    """
    revisor = _exigir_revisor(revisor)
    with conn.transaction():
        sistema, id_externo, cand_do_item, score = _item_pendente(conn, fila_id)
        if float(score) < identity.REJEICAO_ABAIXO:
            raise ValueError(
                f"item {fila_id} tem score {float(score):.4f}, abaixo do piso {identity.REJEICAO_ABAIXO} em que "
                f"o algoritmo rejeita: este item nao foi proposto por `resolver` e nao se aprova")
        if candidatura_id != cand_do_item:
            raise ValueError(f"candidatura {candidatura_id} nao e a do item {fila_id} ({cand_do_item}): "
                             f"aprovar e confirmar o par proposto")
        registro = conn.execute(
            "select pessoa_id, coleta_id from pessoa_identificador where sistema = %s and id_externo = %s",
            (sistema, id_externo)).fetchone()
        if registro is None:
            raise LookupError(f"registro {sistema}:{id_externo} do item {fila_id} nao existe mais")
        pessoa_id, coleta_registro = registro
        # serializa revisores concorrentes sobre a mesma pessoa
        conn.execute("select id from pessoa where id = %s for update", (pessoa_id,))
        # `for update` ANTES da checagem de dono, e nao depois: em READ COMMITTED, um `select` simples
        # aqui le a versao anterior ao commit do outro revisor, a checagem passa, e a escrita do
        # primeiro se perde (duas decisoes `humano/ativa` para a mesma candidatura, uma delas provando
        # ligacao que o banco atribui a outra pessoa). Com o lock, o segundo revisor espera e RELE a
        # linha ja commitada, entao a checagem de dono abaixo decide sobre o estado atual. A ordem de
        # lock e sempre item de fila, pessoa, candidatura, igual nos dois revisores.
        cand = conn.execute(
            "select ano, turno, sg_ue, sq_candidato, pessoa_id, coleta_id, cargo from candidatura "
            "where id = %s for update",
            (candidatura_id,)).fetchone()
        if cand is None:
            raise LookupError(f"candidatura {candidatura_id} nao existe")
        ano, turno, sg_ue, sq, dono, coleta_cand, cargo_cand = cand
        if (cargo_cand or "").strip().upper() != _cargo(sistema):
            raise ValueError(f"candidatura {candidatura_id} e de {cargo_cand!r}, nao de {_cargo(sistema)!r}")
        if dono not in (None, pessoa_id):
            raise ValueError(f"candidatura {candidatura_id} ja pertence a outra pessoa ({dono})")
        chave = _chave_tse(ano, turno, sg_ue, sq)
        dono_chave = conn.execute(
            "select pessoa_id from pessoa_identificador where sistema = %s and id_externo = %s",
            (SISTEMA_TSE, chave)).fetchone()
        if dono_chave is not None and dono_chave[0] != pessoa_id:
            raise ValueError(f"identificador tse {chave} ja pertence a outra pessoa ({dono_chave[0]})")
        conn.execute(
            "insert into identidade_decisao (sistema, id_externo, candidatura_id, pessoa_id, metodo, estado, confianca, "
            "score, revisor, revisado_em, coleta_id, coleta_registro_id) "
            "values (%s, %s, %s, %s, 'humano', 'ativa', 1, %s, %s, now(), %s, %s) "
            "on conflict (sistema, id_externo, candidatura_id) do update set pessoa_id = excluded.pessoa_id, "
            "metodo = 'humano', estado = 'ativa', confianca = 1, score = excluded.score, revisor = excluded.revisor, "
            "revisado_em = now(), coleta_id = excluded.coleta_id, coleta_registro_id = excluded.coleta_registro_id",
            (sistema, id_externo, candidatura_id, pessoa_id, score, revisor, coleta_cand, coleta_registro))
        existente = conn.execute(
            "select id_externo, revisor from pessoa_identificador where sistema = %s and pessoa_id = %s",
            (SISTEMA_TSE, pessoa_id)).fetchone()
        if existente is None:
            conn.execute(
                "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, revisor, "
                "revisado_em, candidatura_id, coleta_id) values (%s, %s, %s, 1, %s, %s, now(), %s, %s)",
                (pessoa_id, SISTEMA_TSE, chave, METODO_HUMANO, revisor, candidatura_id, coleta_cand))
        elif existente[0] == chave and existente[1] is None:
            # o identificador algoritmico DESTE mesmo par passa a humano; o id_externo nao muda
            conn.execute(
                "update pessoa_identificador set confianca = 1, metodo = %s, revisor = %s, revisado_em = now(), "
                "candidatura_id = %s, coleta_id = %s where sistema = %s and id_externo = %s",
                (METODO_HUMANO, revisor, candidatura_id, coleta_cand, SISTEMA_TSE, chave))
        # senao: o identificador existente e de outra eleicao e fica como esta; a decisao acima e a prova
        #
        # A guarda abaixo repete a checagem de dono NA ESCRITA, como em `resolver`, e o `rowcount`
        # transforma escrita perdida em erro. Com o `for update` acima ela nunca dispara, e esta aqui
        # de proposito: caminho futuro que escreva sem travar primeiro falha alto em vez de calar.
        ligada = conn.execute(
            "update candidatura set pessoa_id = %s where id = %s and (pessoa_id is null or pessoa_id = %s)",
            (pessoa_id, candidatura_id, pessoa_id))
        if ligada.rowcount != 1:
            raise ValueError(
                f"candidatura {candidatura_id} mudou de dono entre a leitura e a escrita: "
                f"{ligada.rowcount} linha(s) ligada(s) a pessoa {pessoa_id}, esperava 1")
        conn.execute(
            "update fila_identidade set estado = 'aprovado', revisor = %s, revisado_em = now() where id = %s",
            (revisor, fila_id))


def reprovar(conn, fila_id: int, revisor: str) -> None:
    """O humano recusa o par do item: o algoritmo nunca mais o propoe."""
    revisor = _exigir_revisor(revisor)
    with conn.transaction():
        _item_pendente(conn, fila_id)
        conn.execute(
            "update fila_identidade set estado = 'reprovado', revisor = %s, revisado_em = now() where id = %s",
            (revisor, fila_id))


# consulta de auditoria do residuo do Ruling 70 (a de "todo aceite ativo tem data confirmada" roda
# sobre `identidade_decisao` e e dos testes; esta precisa existir no modulo porque o portal a chama)
LIGACAO_SEM_DECISAO_ATIVA = (
    "select c.id, c.pessoa_id from candidatura c where c.pessoa_id is not null "
    "and not exists (select 1 from identidade_decisao d where d.candidatura_id = c.id "
    "and d.pessoa_id = c.pessoa_id and d.estado = 'ativa') order by c.id"
)


def ligacoes_sem_decisao_ativa(conn) -> list[tuple[int, int]]:
    """Candidaturas com `pessoa_id` publicado e NENHUMA decisao ativa que prove essa ligacao.

    Residuo do Ruling 70, que manda nao apagar a ligacao quando o aceite e rebaixado: sobra
    candidatura publicada cuja decisao esta `perdida`, e nenhuma ativa no lugar. A auditoria de
    divergencia nao enxerga esse caso, porque filtra `estado = 'ativa'` e a linha perdida sai do
    filtro; nenhuma outra consulta do repositorio olhava para ele.

    E uma atribuicao que o portal mostra sem evidencia viva, entao a Tarefa 12 precisa dela para
    decidir entre esconder a ligacao e marca-la como nao confirmada. Devolve (candidatura_id,
    pessoa_id) em ordem de candidatura; zero depois de uma rodada limpa.
    """
    return conn.execute(LIGACAO_SEM_DECISAO_ATIVA).fetchall()
