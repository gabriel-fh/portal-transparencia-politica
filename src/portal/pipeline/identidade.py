"""Pipeline de identidade: liga o parlamentar de um sistema a candidatura do TSE, com fila humana.

A decisao e do `portal.identity` (logica pura); este modulo so persiste. O aceite automatico exige
data de nascimento confirmada nas duas bases, e quem garante isso e `identity.casar`, o unico
caminho capaz de devolver ACEITE. Nada aqui reimplementa limiar, data ou ambiguidade.

O que e gravado:
- ACEITE: `pessoa_identificador ('tse', '<ano>:<sq_candidato>')` com metodo 'nome_nascimento', a
  candidatura que provou o casamento em `candidatura_id`, e `candidatura.pessoa_id`.
- FILA: item `pendente` em `fila_identidade`, um por par (registro, candidatura).
- REJEICAO e ausencia de candidato: nada, so contagem.

Duas regras de projeto:
- Decisao humana e imutavel para o algoritmo. Registro cuja pessoa ja tem identificador com `revisor`
  e saltado; par ja aprovado ou reprovado na fila sai do bloqueio (`decididos_por_humano`); e
  nenhuma escrita automatica toca linha com `revisor` (o upsert so atualiza a propria linha
  algoritmica da mesma pessoa).
- Uma pessoa tem no maximo UM identificador 'tse' (a chave e `(sistema, id_externo)`, entao uma por
  eleicao violaria a unicidade por pessoa). As demais eleicoes ligam por `candidatura.pessoa_id`.
  Uma candidatura que ja pertence a outra pessoa nunca e tomada: o aceite vira fila.

Limite conhecido: pessoa com decisao humana em qualquer eleicao nao e resolvida de novo, nem para
outra eleicao. E o erro para o lado seguro (o item some da automacao, nao ganha identidade errada).
"""
from collections.abc import Collection
from dataclasses import dataclass

from portal import identity
from portal.identity import Decisao, Registro

# sistema -> DS_CARGO da candidatura que o representa
CARGO_DO_SISTEMA = {"camara": "DEPUTADO FEDERAL", "senado": "SENADOR"}
SISTEMA_TSE = "tse"
METODO_AUTOMATICO = "nome_nascimento"
METODO_HUMANO = "humano"


@dataclass(frozen=True)
class Resumo:
    """Todo registro do sistema cai em exatamente um balde; os cinco campos somam o total."""
    aceites: int
    fila: int
    rejeicoes: int
    sem_candidato: int
    ja_decididos: int = 0   # registros com decisao humana, saltados sem reavaliar


def _chave_tse(ano: int, sq_candidato: str) -> str:
    return f"{ano}:{sq_candidato}"


def _confianca(score: float) -> float:
    return min(1.0, round(score, 3))


def resolver(conn, sistema: str, ano_tse: int, *, escopo: Collection[str] | None = None) -> Resumo:
    """Casa os registros de `sistema` com as candidaturas de `ano_tse` e grava aceites e fila.

    Idempotente. Uma transacao: ou grava tudo ou nada.

    `escopo` e uma colecao de `id_externo` do sistema; o padrao (None) e todos os registros, que e o
    que um backfill quer (deputado que disputou 2018 tem de casar quando alguem resolve 2018). Com
    escopo, so esses registros entram no bloqueio, nas escritas e no `Resumo`, e a soma dos baldes e o
    tamanho do escopo que existe no banco.

    A TAXA DE ACEITE E PROPRIEDADE DO ESCOPO, nao da funcao. Medido em 2026-11-05, ambos corretos:
    77,8% (504 de 648) e o numero de (camara, legislatura 57, TSE 2026), o escopo dos deputados em
    exercicio; 8,9% (701 de 7889) e o do cadastro inteiro da Camara contra 2026, em que 84% nunca
    disputou 2026. O piso de 70% vale so para o primeiro. Quem rodar o segundo e ler 8,9% como
    regressao esta enganado.
    """
    if sistema not in CARGO_DO_SISTEMA:
        raise ValueError(f"sistema {sistema!r} sem resolucao de identidade (esperado: {sorted(CARGO_DO_SISTEMA)})")
    cargo = CARGO_DO_SISTEMA[sistema]

    # chave do registro -> pessoa e dados da candidatura, em memoria (o bloqueio e em memoria)
    linhas = conn.execute(
        "select i.id_externo, p.id, p.nome_civil, p.nascimento, "
        "exists (select 1 from pessoa_identificador h where h.pessoa_id = p.id and h.revisor is not null) "
        "from pessoa_identificador i join pessoa p on p.id = i.pessoa_id "
        "where i.sistema = %s order by p.id, i.id_externo", (sistema,)
    ).fetchall()
    pessoa_de: dict[str, int] = {}
    registros: list[Registro] = []
    com_humano = 0
    escopo = None if escopo is None else set(escopo)
    for id_externo, pessoa_id, nome, nascimento, tem_humano in linhas:
        if escopo is not None and id_externo not in escopo:
            continue
        if tem_humano:
            com_humano += 1
            continue
        pessoa_de[id_externo] = pessoa_id
        registros.append(Registro(sistema, id_externo, nome, nascimento))

    candidaturas = {}   # id da candidatura (texto) -> (chave_tse, pessoa_id, coleta_id)
    candidatos: list[Registro] = []
    for cid, sq, nome, nascimento, pessoa_id, coleta_id in conn.execute(
        "select id, sq_candidato, nome_civil, nascimento, pessoa_id, coleta_id from candidatura "
        "where ano = %s and cargo = %s and nome_civil is not null order by id", (ano_tse, cargo)
    ):
        candidaturas[str(cid)] = (cid, _chave_tse(ano_tse, sq), pessoa_id, coleta_id)
        candidatos.append(Registro(SISTEMA_TSE, str(cid), nome, nascimento))

    decididos = {
        (sistema, id_externo, SISTEMA_TSE, str(cid))
        for id_externo, cid in conn.execute(
            "select id_externo, candidatura_id from fila_identidade "
            "where sistema = %s and estado <> 'pendente'", (sistema,))
    }
    dono_da_chave = dict(conn.execute(
        "select id_externo, pessoa_id from pessoa_identificador where sistema = %s", (SISTEMA_TSE,)).fetchall())
    ids_tse_da_pessoa: dict[int, set[str]] = {}
    for chave, pessoa_id in dono_da_chave.items():
        ids_tse_da_pessoa.setdefault(pessoa_id, set()).add(chave)

    pares = identity.casar(registros, candidatos, decididos_por_humano=decididos)

    aceites = fila = rejeicoes = 0
    para_fila: list[tuple] = []        # (id_externo, candidatura_id, score, motivo, coleta_id)
    para_identificar: list[tuple] = []  # upsert do identificador
    para_ligar: list[tuple] = []        # (pessoa_id, candidatura_id)
    for par in pares:
        pessoa_id = pessoa_de[par.registro.id_externo]
        cid, chave, dono_candidatura, coleta_id = candidaturas[par.candidato.id_externo]
        decisao, motivo = par.decisao, par.motivo
        if decisao is Decisao.ACEITE:
            ocupada = (dono_candidatura not in (None, pessoa_id)
                       or dono_da_chave.get(chave, pessoa_id) != pessoa_id)
            if ocupada:
                decisao = Decisao.FILA
                motivo += "; candidatura ja atribuida a outra pessoa"
        if decisao is Decisao.ACEITE:
            aceites += 1
            # a candidatura e do registro mesmo que a pessoa ja tenha o seu unico identificador 'tse'
            para_ligar.append((pessoa_id, cid))
            dono_da_chave[chave] = pessoa_id
            if not ids_tse_da_pessoa.get(pessoa_id) or chave in ids_tse_da_pessoa[pessoa_id]:
                ids_tse_da_pessoa.setdefault(pessoa_id, set()).add(chave)
                para_identificar.append((pessoa_id, chave, _confianca(par.score), cid, coleta_id))
        elif decisao is Decisao.FILA:
            fila += 1
            para_fila.append((par.registro.id_externo, cid, par.score, motivo, coleta_id))
        else:
            rejeicoes += 1

    with conn.transaction():
        # a fila pendente desta eleicao passa a ser exatamente o que esta rodada achou; o id dos itens
        # que continuam e preservado (o revisor pode estar olhando um deles)
        conn.execute(
            "delete from fila_identidade f using candidatura c "
            "where c.id = f.candidatura_id and c.ano = %s and f.sistema = %s and f.estado = 'pendente' "
            "and not exists (select 1 from unnest(%s::text[], %s::bigint[]) as n(ie, ci) "
            "where n.ie = f.id_externo and n.ci = f.candidatura_id)",
            (ano_tse, sistema, [f[0] for f in para_fila], [f[1] for f in para_fila]),
        )
        with conn.cursor() as c:
            c.executemany(
                "insert into fila_identidade (sistema, id_externo, candidatura_id, score, motivo, coleta_id) "
                "values (%s, %s, %s, %s, %s, %s) "
                "on conflict (sistema, id_externo, candidatura_id) do update "
                "set score = excluded.score, motivo = excluded.motivo, coleta_id = excluded.coleta_id "
                "where fila_identidade.estado = 'pendente'",
                [(sistema, ie, ci, score, motivo, coleta) for ie, ci, score, motivo, coleta in para_fila],
            )
            # so atualiza a propria linha algoritmica da mesma pessoa: linha com revisor nunca muda
            c.executemany(
                "insert into pessoa_identificador "
                "(pessoa_id, sistema, id_externo, confianca, metodo, candidatura_id, coleta_id) "
                "values (%s, 'tse', %s, %s, %s, %s, %s) "
                "on conflict (sistema, id_externo) do update set confianca = excluded.confianca, "
                "candidatura_id = excluded.candidatura_id, coleta_id = excluded.coleta_id "
                "where pessoa_identificador.revisor is null "
                "and pessoa_identificador.pessoa_id = excluded.pessoa_id",
                [(p, chave, conf, METODO_AUTOMATICO, cid, coleta) for p, chave, conf, cid, coleta in para_identificar],
            )
            c.executemany(
                "update candidatura set pessoa_id = %s where id = %s and (pessoa_id is null or pessoa_id = %s)",
                [(p, cid, p) for p, cid in para_ligar],
            )
    sem_candidato = len(registros) - len(pares)
    return Resumo(aceites, fila, rejeicoes, sem_candidato, com_humano)


def _exigir_revisor(revisor: str) -> str:
    if not revisor or not revisor.strip():
        raise ValueError("revisor obrigatorio: decisao humana sem autor nao e decisao")
    return revisor.strip()


def _item_pendente(conn, fila_id: int) -> tuple[str, str]:
    linha = conn.execute(
        "select sistema, id_externo, estado from fila_identidade where id = %s for update", (fila_id,)
    ).fetchone()
    if linha is None:
        raise LookupError(f"item {fila_id} nao existe na fila de identidade")
    if linha[2] != "pendente":
        raise ValueError(f"item {fila_id} nao esta pendente (estado {linha[2]!r}): decisao humana e definitiva")
    return linha[0], linha[1]


def aprovar(conn, fila_id: int, candidatura_id: int, revisor: str) -> None:
    """O humano confirma que o registro do item e a pessoa da candidatura escolhida.

    A candidatura pode ser outra que a proposta pelo algoritmo (o revisor ve o bloco inteiro). Grava o
    identificador 'tse' com metodo 'humano' e `revisor`, que desse momento nao muda por rodada alguma.
    """
    revisor = _exigir_revisor(revisor)
    with conn.transaction():
        sistema, id_externo = _item_pendente(conn, fila_id)
        pessoa_id = conn.execute(
            "select pessoa_id from pessoa_identificador where sistema = %s and id_externo = %s",
            (sistema, id_externo)).fetchone()[0]
        cand = conn.execute(
            "select ano, sq_candidato, pessoa_id, coleta_id from candidatura where id = %s", (candidatura_id,)
        ).fetchone()
        if cand is None:
            raise LookupError(f"candidatura {candidatura_id} nao existe")
        ano, sq, dono, coleta_id = cand
        if dono not in (None, pessoa_id):
            raise ValueError(f"candidatura {candidatura_id} ja pertence a outra pessoa ({dono})")
        chave = _chave_tse(ano, sq)
        dono_chave = conn.execute(
            "select pessoa_id from pessoa_identificador where sistema = %s and id_externo = %s",
            (SISTEMA_TSE, chave)).fetchone()
        if dono_chave is not None and dono_chave[0] != pessoa_id:
            raise ValueError(f"identificador tse {chave} ja pertence a outra pessoa ({dono_chave[0]})")
        existente = conn.execute(
            "select id_externo, revisor from pessoa_identificador where sistema = %s and pessoa_id = %s",
            (SISTEMA_TSE, pessoa_id)).fetchone()
        if existente is None:
            conn.execute(
                "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, revisor, "
                "revisado_em, candidatura_id, coleta_id) values (%s, %s, %s, 1, %s, %s, now(), %s, %s)",
                (pessoa_id, SISTEMA_TSE, chave, METODO_HUMANO, revisor, candidatura_id, coleta_id))
        elif existente[1] is None:
            # a decisao humana substitui a algoritmica da mesma pessoa
            conn.execute(
                "update pessoa_identificador set id_externo = %s, confianca = 1, metodo = %s, revisor = %s, "
                "revisado_em = now(), candidatura_id = %s, coleta_id = %s "
                "where sistema = %s and id_externo = %s",
                (chave, METODO_HUMANO, revisor, candidatura_id, coleta_id, SISTEMA_TSE, existente[0]))
        # senao: a pessoa ja tem o seu identificador humano de outra eleicao; esta liga so por candidatura
        conn.execute("update candidatura set pessoa_id = %s where id = %s", (pessoa_id, candidatura_id))
        conn.execute(
            "update fila_identidade set estado = 'aprovado', candidatura_id = %s, revisor = %s, "
            "revisado_em = now() where id = %s", (candidatura_id, revisor, fila_id))


def reprovar(conn, fila_id: int, revisor: str) -> None:
    """O humano recusa o par do item: o algoritmo nunca mais o propoe."""
    revisor = _exigir_revisor(revisor)
    with conn.transaction():
        _item_pendente(conn, fila_id)
        conn.execute(
            "update fila_identidade set estado = 'reprovado', revisor = %s, revisado_em = now() where id = %s",
            (revisor, fila_id))
