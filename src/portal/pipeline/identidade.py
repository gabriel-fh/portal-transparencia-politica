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
  Decisao humana sao os DOIS vereditos: `humano/ativa` (aprovou) e `humano/recusada` (recusou,
  Ruling 82), e a recusa vive em `identidade_decisao` justamente para sobreviver a perda do item.
- Decisao algoritmica e REAVALIADA a cada rodada (Ruling 70): o aceite cuja data deixou de
  confirmar vira `perdida` e o par volta para a fila. A LIGACAO (`candidatura.pessoa_id`) e liberada
  na mesma transacao (Ruling 78), porque foi a evidencia que a sustentava que morreu; o registro do
  que houve fica em `identidade_decisao` (quem, quando, por que metodo, com que confianca), que e
  registro melhor que uma chave estrangeira pendurada. Ligacao de decisao HUMANA nunca e liberada,
  porque decisao humana nunca e rebaixada. Nao reatribuir em silencio continua valendo: a candidatura
  liberada nao e tomada por outra pessoa porque existe DECISAO (`ativa` ou `perdida`) daquela pessoa
  para ela, e e isso que `ocupada` consulta (Ruling 81; o identificador 'tse' nao serve para essa
  guarda, porque so existe na primeira eleicao de cada pessoa). O item de fila aberto pelo rebaixamento PERSISTE enquanto
  a decisao estiver `perdida` (Ruling 80): sai quando um humano o decide ou quando a decisao reativa,
  porque par rebaixado e trabalho pendente de revisao, nao proposta velha do algoritmo.
- Uma pessoa tem no maximo UMA candidatura por (ano, cargo, turno) (indice unico na migracao 011):
  duas seriam, necessariamente, de dois seres humanos. O aceite que tomaria vaga ocupada por ligacao
  que esta rodada nao libera vira fila, para a constraint nunca derrubar a rodada.
- Escopo (Ruling 66, 68, 74): a poda da fila, as escritas e o `Resumo` respeitam o escopo.

Lacuna que era deste modulo e agora tem dono: `resolver` NAO funde pessoas, e continua nao fundindo.
O mesmo ser humano como deputado e como senador sai daqui como duas linhas `pessoa`, e quem as junta
e `portal.pipeline.fusao` (Tarefa 8b), numa operacao propria e destrutiva (reatribui chaves
estrangeiras) que nao cabe no meio de uma rodada de resolucao. O elo e o CPF, que so o TSE publica, e
ele existe de um lado so: `candidatura.cpf_hash` vem preenchido e `pessoa.cpf_hash` NAO, porque
nenhum carregador a preenche (a coluna `cpf` do CSV da Camara vem vazia nas 7889 linhas, medido; o
Senado nao publica CPF). Logo o elo corre de candidatura para candidatura, sobre
`candidatura.cpf_hash`, e so por decisao ATIVA.

O que a fusao assume deste modulo, e que portanto nao pode mudar sem olhar para la: a decisao e a
guarda de atribuicao (Ruling 81), o identificador e proveniencia, e o identificador com metodo
`nome_nascimento_perdida` nao e resto descartavel. A fusao reaproveita a pos-condicao
`_exigir_invariante` no fim da transacao dela, porque reatribui os dois lados da invariante.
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
    # Registro cujos pares desta eleicao estao TODOS decididos por humano, ou seja em que a rodada
    # nao teve o que fazer. Nao e "registro que tem decisao humana" (Ruling 79): um registro com
    # decisao humana num par e aceite algoritmico novo em outro conta em `aceites`, porque a
    # prioridade do balde e do par mais recente. Com a prioridade invertida, cada registro revisado
    # sairia de `aceites` para sempre e o piso de 70% cairia a cada revisao, sem ninguem errar nada.
    ja_decididos: int = 0
    reprovados: int = 0     # sem par porque o unico candidato do bloqueio foi reprovado por humano
    # FORA da soma dos baldes: ids pedidos em `escopo` que nao casam com nenhum registro do sistema.
    # Sinal de que quem chamou e o banco discordam (deputado que saiu, id errado); nunca silencioso.
    escopo_nao_casado: int = 0
    # FORA da soma dos baldes, e em outra unidade: PARES (registro, candidatura) do escopo que ficam
    # `pendente` na fila ao fim desta rodada, contados do banco. Difere de `fila` quando o par que
    # espera humano e de um registro que caiu em outro balde (aceite novo em outro par, decisao
    # humana) e quando o par foi rebaixado numa rodada ANTERIOR e segue na fila pelo Ruling 80. Sem
    # este numero, um rebaixamento abre item que ninguem que le o `Resumo` fica sabendo.
    itens_de_fila: int = 0


class InvarianteViolada(RuntimeError):
    """A pos-condicao de `_exigir_invariante` reprovou a transacao, que ja foi desfeita.

    DUAS causas possiveis, e o chamador precisa saber a diferenca:

    1. defeito de codigo, quando uma transicao deste modulo deixou atribuicao e evidencia em desacordo;
    2. corrida perdida, quando outro escritor commitou entre a leitura do bloqueio e a escrita (o
       aceite gravaria decisao sem a ligacao, porque a guarda do `update` nao casa mais).

    Entao: REPETIR UMA VEZ. Se a segunda tentativa passar, era corrida; se levantar de novo, e defeito
    de codigo e precisa de gente. Tratar como defeito na primeira ocorrencia acorda um humano onde
    bastava tentar de novo; tratar como corrida para sempre esconde defeito atras de retentativa.
    """


# Ruling 84: a invariante e EXIGIDA em toda escrita, nao prometida em docstring.
#
# Quatro defeitos graves desta tarefa nasceram do mesmo jeito: um conserto acrescentou transicao e
# ninguem re-deduziu se o conjunto de transicoes ainda cobria "quem libera a ligacao" e "quem barra
# reatribuicao". Os quatro foram achados por revisao, rodadas depois. As duas implicacoes abaixo sao
# o que o desenho promete, e agora elas sao conferidas no fim de cada transacao que escreve.
#
# So nas linhas QUE A TRANSACAO TOCOU: a tabela inteira seria centenas de milhares de linhas por
# rodada em ano municipal. `candidatura.id = any(...)` usa a chave primaria e
# `identidade_decisao.candidatura_id = any(...)` usa o indice da 009.
# A liberacao da ligacao quando a evidencia morre, nos dois caminhos que matam evidencia: o
# rebaixamento do Ruling 78 (em `resolver`) e a recusa humana do Ruling 85 (em `reprovar`). Constante
# porque e UMA regra em dois lugares, e porque o teste da pos-condicao a desarma para provar que a
# pos-condicao pega a transicao faltando.
LIBERAR_LIGACAO_REBAIXADA = "update candidatura set pessoa_id = null where id = %s and pessoa_id = %s"

# A TERCEIRA escrita do rebaixamento, pela chave que quem parte da LIGACAO tem (candidatura e
# pessoa) em vez da chave do registro (sistema e id_externo), que e a que `resolver` usa na linha
# equivalente. Ruling 89, com a razao escrita la: a linha tem de ficar no estado final (chave da
# pessoa antiga, evidencia morta) SEM apontar para candidatura que nao e mais dela.
#
# Constante porque o reparo de `backfill.reparar_identidade` precisa dela: ele parte de
# `ligacoes_sem_decisao_ativa`, que devolve (candidatura, pessoa), e nao do registro. Sem esta
# escrita o reparo fazia UMA das tres e a docstring dele dizia que fazia "exatamente" o mesmo que o
# rebaixamento, o que deixava identificador apontando para candidatura que nao e mais daquela
# pessoa, com o metodo automatico intacto: o estado que o Ruling 89 foi escrito para impedir, e que
# nenhuma das duas invariantes exportadas pega (as duas olham `candidatura.pessoa_id` contra
# `identidade_decisao`).
SOLTAR_PONTEIRO_REBAIXADO = (
    "update pessoa_identificador set candidatura_id = null, metodo = %s "
    "where sistema = %s and candidatura_id = %s and pessoa_id = %s and revisor is null"
)

INVARIANTE_ATRIBUICAO = """
select 'ligacao publicada sem decisao ativa que a prove' as falha, c.id, c.pessoa_id, null::bigint
from candidatura c
where c.id = any(%(ids)s) and c.pessoa_id is not null
  and not exists (select 1 from identidade_decisao d where d.candidatura_id = c.id
                  and d.pessoa_id = c.pessoa_id and d.estado = 'ativa')
union all
select 'decisao ativa sem a ligacao correspondente', c.id, c.pessoa_id, d.pessoa_id
from identidade_decisao d join candidatura c on c.id = d.candidatura_id
where d.candidatura_id = any(%(ids)s) and d.estado = 'ativa'
  and c.pessoa_id is distinct from d.pessoa_id
order by 2, 1
limit 20
"""


def _exigir_invariante(conn, candidaturas: Collection[int]) -> None:
    """Pos-condicao, DENTRO da transacao: atribuicao publicada e evidencia viva andam juntas.

    `candidatura.pessoa_id` nao nulo implica decisao `ativa` daquela pessoa para aquela candidatura, e
    decisao `ativa` implica a ligacao apontando para a mesma pessoa. Quebrou, levanta nomeando as
    linhas e a transacao inteira desfaz: nada parcial fica publicado.

    Pega tambem o caso de concorrencia em que a ligacao foi para outra pessoa entre a leitura do
    bloqueio e a escrita: ali o aceite gravaria decisao sem ligacao, e agora a rodada falha alto e e
    repetida (ver `InvarianteViolada`: repetir uma vez, reincidencia e defeito), em vez de publicar
    evidencia que o banco contradiz.

    O QUE ELA NAO COBRE, e nao suponha que cobre: ela confere CONSISTENCIA (a ligacao concorda com a
    evidencia viva), e nao AUTORIZACAO (se a pessoa certa recebeu a atribuicao). Estado com a forma
    certa atribuido a pessoa ERRADA passa por aqui sem uma reclamacao: medido, desarmar a guarda de
    candidatura ocupada do Ruling 81 nao produz nenhuma `InvarianteViolada`. Quem garante autorizacao
    e aquela guarda, pela decisao, mais as guardas de `aprovar`. Esta funcao e a rede da forma, nao
    do merito.
    """
    ids = sorted({int(cid) for cid in candidaturas})
    if not ids:
        return
    falhas = conn.execute(INVARIANTE_ATRIBUICAO, {"ids": ids}).fetchall()
    if falhas:
        detalhe = "; ".join(
            f"{falha}: candidatura {cid}, pessoa da ligacao {pessoa_ligacao}, pessoa da decisao {pessoa_decisao}"
            for falha, cid, pessoa_ligacao, pessoa_decisao in falhas)
        raise InvarianteViolada(
            f"atribuicao e evidencia em desacordo em {len(falhas)} linha(s) desta transacao (ate 20 "
            f"mostradas), de {len(ids)} candidatura(s) tocada(s): {detalhe}")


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

    ORDEM DE LOCK: aqui e fila (upsert), decisao, identificador, candidatura e fila de novo (a poda,
    que e a ultima escrita); em `aprovar` e item de fila, pessoa, candidatura, decisao. A aresta
    irredutivel e a poda no fim: ela pega linha de fila DEPOIS de a rodada ja ter a candidatura,
    enquanto `aprovar` pega o item antes da candidatura, e e so isso que inverte. Rodada e tela de
    revisao ao mesmo tempo sobre a mesma candidatura podem levar o Postgres a abortar uma das duas com
    `deadlock detected`: e falha segura (nada parcial fica publicado) e o chamador deve REPETIR.

    Existe ordem unica disponivel, e nao foi implementada aqui: travar as candidaturas da rodada com
    `select id from candidatura where id = any(%s) order by id for update` logo DEPOIS do upsert da
    fila deixa as duas rotinas em fila, candidatura, resto, e a posicao da poda deixa de importar. O
    custo e um select e uma lista de ids. Ver a mesma nota em `aprovar`.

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
        "select i.id_externo, p.id, p.nome_civil, p.nascimento, i.coleta_id "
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
    for id_externo, pessoa_id, nome, nascimento, coleta_reg in linhas:
        pessoa_de[id_externo] = pessoa_id
        coleta_do_registro[id_externo] = coleta_reg
        registros.append(Registro(sistema, id_externo, nome, nascimento))
    # a poda da fila so pode alcancar registro que ESTA rodada avaliou, e nao todo registro lido
    ids_do_escopo = list(pessoa_de)

    # id da candidatura (texto) -> (id, chave tse, dono atual, coleta, turno)
    candidaturas: dict[str, tuple] = {}
    candidatos: list[Registro] = []
    for cid, turno, sg_ue, sq, nome, nascimento, pessoa_id, coleta_id in conn.execute(
        "select id, turno, sg_ue, sq_candidato, nome_civil, nascimento, pessoa_id, coleta_id from candidatura "
        "where ano = %s and upper(btrim(cargo)) = %s and nome_civil is not null order by id", (ano_tse, cargo)
    ):
        candidaturas[str(cid)] = (cid, _chave_tse(ano_tse, turno, sg_ue, sq), pessoa_id, coleta_id, turno)
        candidatos.append(Registro(SISTEMA_TSE, str(cid), nome, nascimento))

    # Pares intocaveis para o algoritmo, UM A UM: ficam fora do resultado de `casar`, entao nenhuma
    # rodada produz linha capaz de sobrescrever a decisao humana. Duas fontes, e desde o Ruling 82 as
    # duas sao decisao: `identidade_decisao` com `revisor` (os dois vereditos, `ativa` e `recusada`) e
    # o item de fila ja decidido, que sobrevive a casos de dado antigo em que a recusa nao gerou linha
    # de decisao. Nenhuma das duas tira os OUTROS pares do registro da reavaliacao.
    decididos = {
        (sistema, id_externo, SISTEMA_TSE, str(cid))
        for id_externo, cid in conn.execute(
            "select f.id_externo, f.candidatura_id from fila_identidade f "
            "join candidatura c on c.id = f.candidatura_id "
            "where f.sistema = %s and f.estado <> 'pendente' and c.ano = %s", (sistema, ano_tse))
    }
    # decisao humana cobre os dois vereditos: aprovada (`ativa`) e recusada (`recusada`, Ruling 82).
    # As duas sao intocaveis para o algoritmo; so a aprovada e evidencia viva do registro.
    pares_humanos = conn.execute(
        "select d.id_externo, d.candidatura_id, d.estado from identidade_decisao d "
        "join candidatura c on c.id = d.candidatura_id "
        "where d.sistema = %s and c.ano = %s and d.revisor is not null", (sistema, ano_tse)).fetchall()
    decididos |= {(sistema, ie, SISTEMA_TSE, str(cid)) for ie, cid, _ in pares_humanos}
    com_par_decidido = {d[1] for d in decididos}
    # registros cujo par desta eleicao o humano APROVOU: balde `ja_decididos` quando a rodada nao tem
    # mais nada a avaliar neles. Recusa nao entra: ela deixa o registro sem par, em `reprovados`
    com_aprovacao_humana = {ie for ie, _, estado in pares_humanos if estado == "ativa"}
    # `pessoa_do_identificador` NAO e guarda contra reatribuicao: a guarda e a decisao (Ruling 81), e
    # ela nao muda. Este mapa existe para achar o identificador PERDEDOR quando a candidatura passa de
    # uma pessoa para outra, e limpar o ponteiro dele (Ruling 89).
    pessoa_do_identificador: dict[str, int] = {}
    ids_tse_da_pessoa: dict[int, set[str]] = {}
    for chave, pessoa_id in conn.execute(
            "select id_externo, pessoa_id from pessoa_identificador where sistema = %s", (SISTEMA_TSE,)):
        pessoa_do_identificador[chave] = pessoa_id
        ids_tse_da_pessoa.setdefault(pessoa_id, set()).add(chave)

    # Ruling 81: QUEM JA TEM DECISAO para esta candidatura, em qualquer estado que afirme um par
    # (`ativa` ou `perdida`). E esta a guarda de "candidatura ja atribuida a outra pessoa", e nao o
    # identificador 'tse' da chave, que so existe para a PRIMEIRA eleicao de cada pessoa (regra de um
    # identificador por pessoa) e por isso nao cobria o caso comum, o do reeleito.
    #
    # `recusada` fica FORA desta lista de proposito, e a ausencia nao e esquecimento: recusa e o humano
    # dizendo "estas duas NAO sao a mesma pessoa", entao ela nao pode ser razao para barrar OUTRA
    # pessoa de tomar aquela candidatura. Incluir `recusada` prenderia a candidatura para sempre, e
    # prenderia justamente no caso em que um humano ja disse qual era o erro.
    pessoas_com_decisao: dict[int, set[int]] = {}
    for cid_dec, pessoa_dec in conn.execute(
        "select d.candidatura_id, d.pessoa_id from identidade_decisao d "
        "join candidatura c on c.id = d.candidatura_id "
        "where c.ano = %s and upper(btrim(c.cargo)) = %s and d.estado in ('ativa', 'perdida')",
        (ano_tse, cargo)
    ):
        pessoas_com_decisao.setdefault(cid_dec, set()).add(pessoa_dec)
    # Decisoes ALGORITMICAS ativas desta eleicao: sao reavaliadas (Ruling 70). `d.revisor is null` e a
    # imutabilidade da decisao humana neste caminho, e e a unica coisa que a protege aqui: o registro
    # que tem um par humano nao e mais saltado, para que os seus outros pares sejam reavaliados.
    # `id_externo in pessoa_de` e o filtro de ESCOPO (Ruling 68): fora do escopo nada e tocado.
    ativas = {
        (id_externo, cid): (score, coleta_id, pessoa_decisao)
        for id_externo, cid, score, coleta_id, pessoa_decisao in conn.execute(
            "select d.id_externo, d.candidatura_id, d.score, d.coleta_id, d.pessoa_id from identidade_decisao d "
            "join candidatura c on c.id = d.candidatura_id "
            "where d.sistema = %s and c.ano = %s and d.revisor is null and d.estado = 'ativa'", (sistema, ano_tse))
        if id_externo in pessoa_de
    }

    # Vaga `(pessoa, ano, cargo, turno)` ocupada por ligacao que esta rodada NAO libera. A ligacao de
    # decisao algoritmica ativa sai sozinha (ou e reconfirmada, e ai o par do registro e ela mesma, ou
    # e rebaixada, e o Ruling 78 a libera na mesma transacao), entao essas nao bloqueiam. Sobra a de
    # decisao humana, que nunca e liberada: o aceite que tomaria essa vaga vira fila, porque uma
    # pessoa com duas candidaturas do mesmo ano, cargo e turno tem uma delas de outro ser humano, e
    # porque sem isso o indice unico da 011 derrubaria a rodada inteira.
    cids_reavaliados = {cid for _, cid in ativas}
    vaga_ocupada: dict[tuple[int, int | None], int] = {}
    for pessoa_ligada, turno, cid in conn.execute(
        "select pessoa_id, turno, id from candidatura where pessoa_id is not null "
        "and ano = %s and upper(btrim(cargo)) = %s", (ano_tse, cargo)
    ):
        if cid not in cids_reavaliados:
            vaga_ocupada[(pessoa_ligada, turno)] = cid

    pares = identity.casar(registros, candidatos, decididos_por_humano=decididos)

    desfecho: dict[str, Decisao] = {}   # um Par por registro, logo um desfecho por registro
    aceitos_agora: set[tuple[str, int]] = set()
    para_fila: dict[tuple[str, int], tuple] = {}   # (id_externo, candidatura_id) -> (score, motivo, coleta_id)
    para_decidir: list[tuple] = []
    para_identificar: list[tuple] = []
    para_ligar: list[tuple] = []
    para_soltar_ponteiro: list[str] = []   # chaves de identificador perdedor (Ruling 89)
    for par in pares:
        id_externo = par.registro.id_externo
        pessoa_id = pessoa_de[id_externo]
        cid, chave, dono_candidatura, coleta_cand, turno_cand = candidaturas[par.candidato.id_externo]
        decisao, motivo = par.decisao, par.motivo
        if decisao is Decisao.ACEITE:
            # A GUARDA CONTRA REATRIBUICAO SILENCIOSA E A DECISAO, e nao o identificador 'tse'. Desde
            # o Ruling 78 a ligacao `candidatura.pessoa_id` sai no rebaixamento, e o identificador so
            # existe para a primeira eleicao de cada pessoa, entao da segunda em diante (o caso comum,
            # o do reeleito) nao havia nada barrando: medido em tres rodadas, a candidatura passava de
            # um ser humano para outro em silencio, com as duas auditorias do modulo verdes.
            # `identidade_decisao` e o dado que o desenho promete nunca apagar, e por isso a guarda
            # mora nele. O caminho humano continua aberto: `aprovar` move a candidatura com revisor
            # registrado.
            outras_pessoas = pessoas_com_decisao.get(cid, frozenset()) - {pessoa_id}
            ocupada = dono_candidatura not in (None, pessoa_id) or bool(outras_pessoas)
            if ocupada:
                decisao = Decisao.FILA
                motivo += "; candidatura ja atribuida a outra pessoa"
        if decisao is Decisao.ACEITE:
            na_vaga = vaga_ocupada.get((pessoa_id, turno_cand))
            if na_vaga not in (None, cid):
                decisao = Decisao.FILA
                motivo += (f"; a vaga deste ano, cargo e turno ja esta com a candidatura {na_vaga} "
                           f"desta pessoa, e uma das duas e de outro ser humano")
        desfecho[id_externo] = decisao
        if decisao is Decisao.ACEITE:
            aceitos_agora.add((id_externo, cid))
            vaga_ocupada[(pessoa_id, turno_cand)] = cid
            confianca = _confianca(par.score)
            para_decidir.append((sistema, id_externo, cid, pessoa_id, confianca, par.score,
                                 coleta_cand, coleta_do_registro[id_externo]))
            # a candidatura e do registro mesmo que a pessoa ja tenha o seu unico identificador 'tse'
            para_ligar.append((pessoa_id, cid))
            # claim desta rodada: dois registros identicos nao levam a mesma candidatura, e agora e a
            # decisao (que esta rodada vai gravar) que os separa, nao o identificador
            pessoas_com_decisao.setdefault(cid, set()).add(pessoa_id)
            # Ruling 89: a candidatura passou de outra pessoa para esta, entao o identificador dela
            # para de apontar para evidencia que nao e mais sua. `aprovar` ja fazia isso e `resolver`
            # limpava de menos: mesmo principio do Ruling 78 (a ligacao sai quando a evidencia morre),
            # aplicado ao identificador. O `revisor is null` da escrita mantem linha humana intocada.
            if pessoa_do_identificador.get(chave, pessoa_id) != pessoa_id:
                para_soltar_ponteiro.append(chave)
            if not ids_tse_da_pessoa.get(pessoa_id) or chave in ids_tse_da_pessoa[pessoa_id]:
                ids_tse_da_pessoa.setdefault(pessoa_id, set()).add(chave)
                para_identificar.append((pessoa_id, chave, confianca, cid, coleta_cand))
        elif decisao is Decisao.FILA:
            para_fila[(id_externo, cid)] = (par.score, motivo, coleta_cand)
    com_par = set(desfecho)

    # Ruling 70: aceite algoritmico que nao foi reconfirmado nesta rodada e rebaixado, nao apagado
    perdidos = [(ie, cid, dados) for (ie, cid), dados in ativas.items() if (ie, cid) not in aceitos_agora]
    perdidos_sem_par: set[str] = set()
    for ie, cid, (score, coleta_cand, _) in perdidos:
        if (ie, cid) not in para_fila:
            para_fila[(ie, cid)] = (score if score is not None else 0, MOTIVO_PERDIDO, coleta_cand)
        if ie not in com_par:
            perdidos_sem_par.add(ie)

    # Todo registro do escopo em exatamente um balde (Ruling 47), e a prioridade e do PAR MAIS
    # RECENTE (Ruling 79): quem recebeu aceite nesta rodada conta em `aceites`, mesmo tendo decisao
    # humana em outro par. `ja_decididos` e o registro em que a rodada nao teve o que fazer porque os
    # pares desta eleicao estao todos decididos por humano. Quantos PARES ficaram esperando humano
    # esta em `itens_de_fila`, fora da soma, porque par e registro nao sao a mesma unidade.
    aceites = fila = rejeicoes = 0
    for decisao in desfecho.values():
        if decisao is Decisao.ACEITE:
            aceites += 1
        elif decisao is Decisao.FILA:
            fila += 1
        else:
            rejeicoes += 1
    fila += len(perdidos_sem_par)

    sem_par = [r.id_externo for r in registros
               if r.id_externo not in com_par and r.id_externo not in perdidos_sem_par]
    # sem par porque o humano JA decidiu (aprovou) o par desta eleicao, ou porque reprovou o unico
    # candidato do bloqueio. Aprovacao na frente: ela e a evidencia viva do registro
    ja_decididos = sum(1 for ie in sem_par if ie in com_aprovacao_humana)
    reprovados = sum(1 for ie in sem_par
                     if ie not in com_aprovacao_humana and ie in com_par_decidido)
    sem_candidato = len(sem_par) - ja_decididos - reprovados

    with conn.transaction():
        with conn.cursor() as c:
            c.executemany(
                "insert into fila_identidade (sistema, id_externo, candidatura_id, score, motivo, coleta_id) "
                "values (%s, %s, %s, %s, %s, %s) "
                "on conflict (sistema, id_externo, candidatura_id) do update "
                "set score = excluded.score, motivo = excluded.motivo, coleta_id = excluded.coleta_id "
                "where fila_identidade.estado = 'pendente'",
                [(sistema, ie, ci, score, motivo, coleta) for (ie, ci), (score, motivo, coleta) in para_fila.items()],
            )
            # O REBAIXAMENTO VEM ANTES do upsert de aceite, de proposito: inserir uma decisao `ativa`
            # antes de rebaixar a `ativa` antiga da MESMA candidatura e o que violaria o indice unico
            # da 010. Hoje nenhum teste depende da ordem (medido pelo revisor, invertida da a suite
            # inteira verde) e `ocupada` chega antes, mas `ocupada` ja teve furo uma vez (Ruling 81) e
            # esta e a ordem que nao depende dele.
            c.executemany(
                "update identidade_decisao set estado = 'perdida', estado_em = now() "
                "where sistema = %s and id_externo = %s and candidatura_id = %s and revisor is null",
                [(sistema, ie, cid) for ie, cid, _ in perdidos],
            )
            c.executemany(
                "insert into identidade_decisao (sistema, id_externo, candidatura_id, pessoa_id, metodo, estado, "
                "confianca, score, estado_em, coleta_id, coleta_registro_id) "
                "values (%s, %s, %s, %s, 'nome_nascimento', 'ativa', %s, %s, now(), %s, %s) "
                "on conflict (sistema, id_externo, candidatura_id) do update set "
                "pessoa_id = excluded.pessoa_id, metodo = 'nome_nascimento', estado = 'ativa', "
                "confianca = excluded.confianca, score = excluded.score, coleta_id = excluded.coleta_id, "
                # so avanca o instante quando o estado MUDA: rodada idempotente nao reescreve historia
                "estado_em = case when identidade_decisao.estado <> 'ativa' then now() "
                "else identidade_decisao.estado_em end, "
                "coleta_registro_id = excluded.coleta_registro_id where identidade_decisao.revisor is null",
                para_decidir,
            )
            c.executemany(
                "update pessoa_identificador set metodo = %s where sistema = 'tse' and candidatura_id = %s "
                "and revisor is null and metodo = %s",
                [(METODO_PERDIDO, cid, METODO_AUTOMATICO) for _, cid, _ in perdidos],
            )
            # Ruling 78: a ligacao publicada vive da evidencia, e sai na MESMA transacao em que a
            # evidencia morre. Antes do update de `para_ligar`, de proposito: a pessoa que ganha
            # candidatura nova na mesma vaga precisa encontra-la livre. O `and pessoa_id = %s` so
            # libera a ligacao de quem perdeu a evidencia, nunca a de outra pessoa; decisao humana
            # nunca chega aqui, porque `ativas` exclui linha com revisor.
            c.executemany(
                LIBERAR_LIGACAO_REBAIXADA,
                [(cid, dados[2]) for _, cid, dados in perdidos],
            )
            # Ruling 89: o ponteiro do identificador perdedor sai ANTES do upsert abaixo, para a linha
            # ficar no estado final (chave da pessoa antiga, evidencia morta, sem apontar para
            # candidatura que nao e mais dela).
            c.executemany(
                "update pessoa_identificador set candidatura_id = null, metodo = %s "
                "where sistema = %s and id_externo = %s and revisor is null",
                [(METODO_PERDIDO, SISTEMA_TSE, chave) for chave in para_soltar_ponteiro],
            )
            # So atualiza a propria linha algoritmica da mesma pessoa: linha com revisor nunca muda, e
            # linha de OUTRA pessoa nunca e tomada (`pessoa_id = excluded.pessoa_id`). Esta segunda
            # metade e a que impede publicar atribuicao viva no nome errado: sem ela, a rodada que toma
            # a candidatura de outra pessoa reescreve a linha DELA para `nome_nascimento`, apontando
            # para candidatura que o banco atribui a terceiros. Medido, e sem item forjado.
            #
            # SEM `rowcount`, e a razao e que o filtro aqui tem caso LEGITIMO: a chave ja e a linha de
            # OUTRA pessoa com evidencia morta (o cenario acima), a nova dona nao herda `id_externo` de
            # ninguem, e a entrada e descartada de proposito. Exigir uma linha por entrada derrubaria
            # rodada correta. O que torna o silencio aceitavel e que o identificador e PROVENIENCIA e
            # nao a atribuicao: a atribuicao e decisao mais ligacao, e e isso que a pos-condicao do
            # Ruling 84 confere no fim desta transacao. (`resolver` tem tres upserts filtrados sem
            # `rowcount`: fila, decisao e este; os dois primeiros nunca podem perder linha que importe,
            # porque o par decidido por humano nem chega a `casar`.)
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
        # A poda da fila, e ela e a ULTIMA escrita de proposito: le o estado que esta rodada acabou de
        # gravar. A fila pendente dos registros DO ESCOPO passa a ser o que esta rodada achou, mais os
        # pares de decisao `perdida`; o id dos itens que continuam e preservado (o revisor pode estar
        # olhando um deles). Fora do escopo: intacto.
        #
        # Ruling 80: item de par cuja decisao esta `perdida` NAO e podado. A fila nao e relatorio do
        # que o algoritmo propoe agora, e a lista de trabalho de quem revisa, e aceite rebaixado e
        # trabalho pendente: alguem teve candidatura atribuida, a evidencia morreu, e decidir se
        # continua sendo a mesma pessoa e julgamento, nao calculo. O item sai quando um humano o decide
        # (ai o estado nao e mais `pendente`) ou quando a decisao REATIVA porque o dado voltou (ai o
        # upsert acima ja a deixou `ativa`, e por isso esta consulta tem de rodar depois dele).
        conn.execute(
            "delete from fila_identidade f using candidatura c "
            "where c.id = f.candidatura_id and c.ano = %s and f.sistema = %s and f.estado = 'pendente' "
            "and f.id_externo = any(%s) "
            "and not exists (select 1 from unnest(%s::text[], %s::bigint[]) as n(ie, ci) "
            "where n.ie = f.id_externo and n.ci = f.candidatura_id) "
            "and not exists (select 1 from identidade_decisao d where d.sistema = f.sistema "
            "and d.id_externo = f.id_externo and d.candidatura_id = f.candidatura_id "
            "and d.estado = 'perdida')",
            (ano_tse, sistema, ids_do_escopo, [k[0] for k in para_fila], [k[1] for k in para_fila]),
        )
        # Ruling 84: as candidaturas que esta rodada ligou, aceitou ou rebaixou
        _exigir_invariante(conn, [cid for _, cid in para_ligar] + [cid for _, cid, _ in perdidos])
    # contado do banco, e nao de `para_fila`: com o Ruling 80 a fila guarda tambem os pares rebaixados
    # em rodadas anteriores, que esta rodada nao reavaliou e nao pode apagar
    itens_de_fila = conn.execute(
        "select count(*) from fila_identidade f join candidatura c on c.id = f.candidatura_id "
        "where f.sistema = %s and c.ano = %s and f.estado = 'pendente' and f.id_externo = any(%s)",
        (sistema, ano_tse, ids_do_escopo)).fetchone()[0]
    return Resumo(aceites, fila, rejeicoes, sem_candidato, ja_decididos, reprovados, nao_casados,
                  itens_de_fila)


def _exigir_revisor(revisor: str) -> str:
    if not revisor or not revisor.strip():
        raise ValueError("revisor obrigatorio: decisao humana sem autor nao e decisao")
    return revisor.strip()


def _gravar_decisao_humana(conn, par: tuple[str, str, int], pessoa_id: int, *, estado: str,
                           confianca: int, score, revisor: str, coletas: tuple[int, int]) -> None:
    """Grava a decisao humana do par. Um lugar so para os dois vereditos.

    `aprovar` passa `estado='ativa'` e `confianca=1`; `reprovar` passa `'recusada'` e `0`. Estavam
    duplicados, e o Ruling 83 cobrou a duplicacao em dobro: a mesma clausula de `revisor` e o mesmo
    `rowcount` escritos duas vezes.

    A guarda de `revisor` (Ruling 83) impede sobrescrever decisao de OUTRO humano; o mesmo revisor
    continua podendo corrigir a propria, senao a guarda viraria prisao. So e alcancavel por item
    forjado (o pipeline nunca deixa item `pendente` em par decidido, porque `decididos` o exclui de
    `casar`), e e exatamente por isso que precisa falhar alto: "nao alcancavel hoje" ja deixou de ser
    verdade duas vezes nesta tarefa, nas duas por causa de um conserto (Rulings 71 e 78).
    """
    sistema, id_externo, candidatura_id = par
    coleta_cand, coleta_registro = coletas
    gravada = conn.execute(
        "insert into identidade_decisao (sistema, id_externo, candidatura_id, pessoa_id, metodo, estado, "
        "confianca, score, revisor, revisado_em, estado_em, coleta_id, coleta_registro_id) "
        "values (%s, %s, %s, %s, 'humano', %s, %s, %s, %s, now(), now(), %s, %s) "
        "on conflict (sistema, id_externo, candidatura_id) do update set pessoa_id = excluded.pessoa_id, "
        "metodo = 'humano', estado = excluded.estado, confianca = excluded.confianca, "
        "score = excluded.score, revisor = excluded.revisor, revisado_em = now(), estado_em = now(), "
        "coleta_id = excluded.coleta_id, coleta_registro_id = excluded.coleta_registro_id "
        # `on conflict ... where` filtrado nao falha, CALA: sem o `rowcount` abaixo, o item de fila e a
        # ligacao da candidatura seriam escritos sem decisao nova por tras
        "where identidade_decisao.revisor is null or identidade_decisao.revisor = excluded.revisor",
        (sistema, id_externo, candidatura_id, pessoa_id, estado, confianca, score, revisor,
         coleta_cand, coleta_registro))
    if gravada.rowcount != 1:
        raise ValueError(
            f"par {sistema}:{id_externo} / candidatura {candidatura_id} ja tem decisao de outro revisor: "
            f"decisao humana nao e sobrescrita, nem por {revisor!r}")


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

    ORDEM DE LOCK, e isto importa para quem orquestrar: aqui e item de fila, pessoa, candidatura, e so
    depois as escritas de decisao e identificador. Em `resolver` a poda da fila e a ultima escrita,
    entao ela pega linha de fila depois de a rodada ja ter a candidatura, e e essa aresta que inverte
    a ordem dos dois caminhos. Se uma rodada e a tela de revisao correrem ao mesmo tempo sobre a mesma
    candidatura, o Postgres pode abortar uma das duas transacoes com `deadlock detected`. E falha
    segura (nada parcial fica publicado, porque as duas escrevem em uma transacao), e o chamador deve
    REPETIR. Existe ordem unica disponivel, descrita no docstring de `resolver`, ao custo de um select
    e uma lista de ids; a Tarefa 11 decide se rodada e revisao podem se sobrepor.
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
        # uma pessoa, uma candidatura por (ano, cargo, turno): o indice da 011 tambem recusaria, mas
        # quem esta na tela de revisao precisa de erro de identidade, nao de violacao de constraint
        na_vaga = conn.execute(
            "select id from candidatura where pessoa_id = %s and ano = %s and upper(btrim(cargo)) = %s "
            "and turno is not distinct from %s and id <> %s",
            (pessoa_id, ano, _cargo(sistema), turno, candidatura_id)).fetchone()
        if na_vaga is not None:
            raise ValueError(
                f"a pessoa {pessoa_id} ja tem a candidatura {na_vaga[0]} de {ano}, {cargo_cand!r}, turno "
                f"{turno}: aprovar a {candidatura_id} poria duas candidaturas da mesma vaga na mesma "
                f"pessoa, e uma das duas e de outro ser humano")
        chave = _chave_tse(ano, turno, sg_ue, sq)
        dono_chave = conn.execute(
            "select pessoa_id, metodo, revisor from pessoa_identificador where sistema = %s and id_externo = %s",
            (SISTEMA_TSE, chave)).fetchone()
        chave_de_outra_pessoa = dono_chave is not None and dono_chave[0] != pessoa_id
        if chave_de_outra_pessoa:
            # Ruling 86: UM HUMANO NUNCA TEM MENOS AUTORIDADE QUE O ALGORITMO. Identificador cuja
            # evidencia morreu (`nome_nascimento_perdida`, ou par `recusada`) nao bloqueia o revisor:
            # se o algoritmo pode reatribuir a candidatura com evidencia nova, quem tem a mesma
            # evidencia na mao tambem pode. Antes disto, com a data nova conferindo o algoritmo tomava
            # a candidatura, e sem conferir o revisor levava erro e o item dele ficava pendente para
            # sempre, sem saida. Evidencia VIVA (decisao `ativa`) continua barrando, e identificador
            # humano de outra pessoa tambem: dois humanos em desacordo e caso de humano, nao de
            # tomada automatica.
            viva = conn.execute(
                "select 1 from identidade_decisao where candidatura_id = %s and pessoa_id = %s "
                "and estado = 'ativa'", (candidatura_id, dono_chave[0])).fetchone()
            if viva is not None or dono_chave[2] is not None:
                raise ValueError(
                    f"identificador tse {chave} ja pertence a outra pessoa ({dono_chave[0]}) com evidencia "
                    f"viva ({'decisao ativa' if viva is not None else 'identificador humano'}): tomar esta "
                    f"candidatura exige resolver a atribuicao dela primeiro")
            # a evidencia da outra pessoa morreu: o ponteiro dela para esta candidatura sai, senao fica
            # identificador apontando para candidatura que nao e mais daquela pessoa
            conn.execute(
                "update pessoa_identificador set candidatura_id = null, metodo = %s "
                "where sistema = %s and id_externo = %s and revisor is null",
                (METODO_PERDIDO, SISTEMA_TSE, chave))
        _gravar_decisao_humana(conn, (sistema, id_externo, candidatura_id), pessoa_id, estado="ativa",
                               confianca=1, score=score, revisor=revisor,
                               coletas=(coleta_cand, coleta_registro))
        existente = conn.execute(
            "select id_externo, revisor from pessoa_identificador where sistema = %s and pessoa_id = %s",
            (SISTEMA_TSE, pessoa_id)).fetchone()
        if existente is None and not chave_de_outra_pessoa:
            conn.execute(
                "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, revisor, "
                "revisado_em, candidatura_id, coleta_id) values (%s, %s, %s, 1, %s, %s, now(), %s, %s)",
                (pessoa_id, SISTEMA_TSE, chave, METODO_HUMANO, revisor, candidatura_id, coleta_cand))
        elif existente is None:
            # a chave ja e a linha de outra pessoa (evidencia morta) e `id_externo` nunca e reescrito:
            # esta pessoa fica sem identificador 'tse', e a decisao humana e a prova (Ruling 69). A
            # proxima eleicao que ela resolver cria o dela.
            pass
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
        _exigir_invariante(conn, [candidatura_id])   # Ruling 84


def reprovar(conn, fila_id: int, revisor: str) -> None:
    """O humano recusa o par do item: o algoritmo nunca mais o propoe.

    Grava a recusa em `identidade_decisao` com `estado = 'recusada'` (Ruling 82). Recusa E decisao, e
    e a mais importante delas, porque e o humano dizendo que estas duas NAO sao a mesma pessoa; a
    `confianca` 0 e exatamente isso. Antes, `reprovar` escrevia apenas o estado do item de fila, e o
    item e artefato operacional que o desenho autoriza apagar (Ruling 69): apagado o item e corrigida
    a data no TSE, a rodada seguinte aceitava e publicava o par recusado. A aprovacao sobrevivia a
    perda do item e a recusa nao, porque nao havia onde ela sobreviver.

    `recusada` tambem distingue o que `perdida` nao distinguia: rebaixada esperando revisao contra
    rebaixada e recusada por humano.

    SEM piso de score, ao contrario de `aprovar`, e a assimetria e deliberada: nao a "conserte"
    achando que foi esquecimento. Recusar um item forjado nao publica nada, so grava uma recusa, entao
    o pior caso e sujeira na tabela; aprovar um item forjado publica atribuicao de identidade, e e por
    isso que la o piso existe. As consequencias dos dois lados sao diferentes.
    """
    revisor = _exigir_revisor(revisor)
    with conn.transaction():
        sistema, id_externo, candidatura_id, score = _item_pendente(conn, fila_id)
        registro = conn.execute(
            "select pessoa_id, coleta_id from pessoa_identificador where sistema = %s and id_externo = %s",
            (sistema, id_externo)).fetchone()
        if registro is None:
            raise LookupError(f"registro {sistema}:{id_externo} do item {fila_id} nao existe mais")
        pessoa_id, coleta_registro = registro
        cand = conn.execute("select coleta_id from candidatura where id = %s", (candidatura_id,)).fetchone()
        if cand is None:
            raise LookupError(f"candidatura {candidatura_id} nao existe")
        _gravar_decisao_humana(conn, (sistema, id_externo, candidatura_id), pessoa_id, estado="recusada",
                               confianca=0, score=score, revisor=revisor,
                               coletas=(cand[0], coleta_registro))
        # Ruling 85, espelho do Ruling 78: a recusa humana tambem mata a evidencia daquele par, entao a
        # ligacao sai na MESMA transacao e o identificador daquele par e rebaixado. Sem isto o estado
        # publicado ficava sendo "a candidatura e desta pessoa" com a unica decisao do registro dizendo
        # que ela NAO e esse candidato, o que e pior que a ligacao sem evidencia que o 78 fechou.
        conn.execute(LIBERAR_LIGACAO_REBAIXADA, (candidatura_id, pessoa_id))
        conn.execute(
            "update pessoa_identificador set metodo = %s where sistema = %s and candidatura_id = %s "
            "and pessoa_id = %s and revisor is null and metodo = %s",
            (METODO_PERDIDO, SISTEMA_TSE, candidatura_id, pessoa_id, METODO_AUTOMATICO))
        conn.execute(
            "update fila_identidade set estado = 'reprovado', revisor = %s, revisado_em = now() where id = %s",
            (revisor, fila_id))
        _exigir_invariante(conn, [candidatura_id])   # Ruling 84


# consulta de auditoria do residuo do Ruling 70 (a de "todo aceite ativo tem data confirmada" roda
# sobre `identidade_decisao` e e dos testes; esta precisa existir no modulo porque o portal a chama)
LIGACAO_SEM_DECISAO_ATIVA = (
    "select c.id, c.pessoa_id from candidatura c where c.pessoa_id is not null "
    "and not exists (select 1 from identidade_decisao d where d.candidatura_id = c.id "
    "and d.pessoa_id = c.pessoa_id and d.estado = 'ativa') order by c.id"
)


DECISAO_SEM_LIGACAO = (
    "select d.candidatura_id, d.pessoa_id, c.pessoa_id from identidade_decisao d "
    "join candidatura c on c.id = d.candidatura_id "
    "where d.estado = 'ativa' and c.pessoa_id is distinct from d.pessoa_id order by d.candidatura_id"
)


def decisoes_sem_ligacao(conn) -> list[tuple[int, int, int | None]]:
    """INVARIANTE, o outro ramo: decisao `ativa` cuja ligacao nao aponta para a mesma pessoa.

    Irma de `ligacoes_sem_decisao_ativa`, que ve so o ramo oposto (ligacao sem evidencia). As duas
    juntas sao a invariante do Ruling 84 lida de fora, sobre a tabela inteira: a pos-condicao confere
    as linhas de uma transacao e aborta, e estas duas respondem "o banco esta consistente agora?", que
    e o que um operador precisa depois de um aborto que nao converge, ou depois de alguem escrever na
    tabela por fora do modulo.

    Devolve (candidatura_id, pessoa da decisao, pessoa da ligacao) em ordem de candidatura; a terceira
    coluna vem nula quando a candidatura nao esta ligada a ninguem. Tem de devolver lista vazia.
    """
    return conn.execute(DECISAO_SEM_LIGACAO).fetchall()


def ligacoes_sem_decisao_ativa(conn) -> list[tuple[int, int]]:
    """INVARIANTE: tem de devolver lista vazia, sempre.

    Candidatura com `pessoa_id` publicado e nenhuma decisao ativa daquela pessoa para aquela
    candidatura e atribuicao que o portal mostra sem prova. Era residuo do Ruling 70 (a ligacao
    sobrevivia ao rebaixamento) e um numero a monitorar; com o Ruling 78 o rebaixamento libera a
    ligacao na mesma transacao, e isto passou a ser invariante estrutural, inclusive depois de um
    rebaixamento. A auditoria de divergencia nao substitui esta: ela filtra `estado = 'ativa'` e a
    linha perdida sai do filtro.

    Nao e cosmetico que seja zero: enquanto um numero e monitorado, alguem decide o que fazer com
    ele; invariante estrutural nao precisa de decisao. Devolve (candidatura_id, pessoa_id) em ordem de
    candidatura, para que a Tarefa 12 possa checar e para que a falha, se houver, nomeie as linhas.
    """
    return conn.execute(LIGACAO_SEM_DECISAO_ATIVA).fetchall()
