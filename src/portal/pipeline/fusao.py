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
registro em `pessoa_fusao` com a identidade de cada linha que moveu. Nenhuma tabela de fato tem linha
apagada por esta operacao, e nenhuma decisao humana e desfeita: onde a fusao nao consegue fazer as
duas coisas, ela RECUSA e devolve o caso para gente.

`cpf_hash` E CONFERIDO SEMPRE, e `evidencia` e ROTULO e nunca controle de fluxo (Rodada de correcao
1). Antes, a conferencia so rodava quando `evidencia` era exatamente a literal `'cpf_hash'`, e
medido: `executar(conn, a, b, "CPF_HASH")` fundia duas pessoas de `cpf_hash` DIFERENTE, com a linha
de auditoria lendo como prova de CPF. O campo que registra a evidencia nao pode ser o mesmo que
decide se ha conferencia. Se um dia houver outro tipo de evidencia, ele entra como enum com
conferencia propria por tipo.

Ruling 91, e a razao e que o hash nao prova que o numero era um CPF: `tse.proteger_cpf` faz HMAC de
QUALQUER sequencia de 11 digitos, sem digito verificador e sem bloquear digitos repetidos (medido:
`000.000.000-00` e `00000000000` dao o mesmo hash). Um preenchedor de 11 digitos repetidos em
qualquer era viraria um grupo unico com N pessoas, e a fusao as juntaria todas gravando prova de CPF.
Daqui saem duas guardas: os dez hashes de digito repetido sao RECUSADOS (lista exata, nao
heuristica), e grupo com mais de duas pessoas NAO funde, recusa com o tamanho registrado. Validar o
digito verificador e divida da Tarefa 6, em `proteger_cpf`, e nao cabe aqui: o Parquet bruto nao
guarda o CPF original (por desenho) e consertar la exige recoletar todas as eras.

As quatro recusas, e todas sao julgamento humano disfarcado de conflito de constraint:
- duas pessoas com identificador do MESMO sistema de cadastro ('camara' ou 'senado'): o indice unico
  parcial da 009 as recusa, e qual dos dois registros e o canonico nao se decide por cpf_hash;
- duas candidaturas na MESMA vaga (ano, cargo, turno): o indice da 011 as recusa, e e a constraint
  acertando, porque o mesmo ser humano nao disputa a mesma vaga duas vezes, logo uma das duas
  atribuicoes esta errada e o cpf_hash igual nao diz qual;
- dois mandatos na mesma chave (pessoa, cargo, inicio): fundir pediria deduplicar, e deduplicar e
  apagar;
- grupo de mais de duas pessoas no mesmo cpf_hash (Rulings 91 e 94), nos DOIS caminhos. Nao e que
  tres seja impossivel (deputado, senador e prefeito poderiam ser tres linhas), e por isso e recusa
  COM REGISTRO do tamanho, e nao exclusao silenciosa. O teto fala do HASH e nao da proposta:
  compartilhado por mais de duas pessoas ele nao e um CPF, e escolha humana nao o transforma em um.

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

DUAS ASSIMETRIAS CONHECIDAS E NAO RESOLVIDAS AQUI, e as duas tem o mesmo sinal: quanto mais revisado
o par, menos ele se unifica.

1. Identificador 'tse' HUMANO na absorvida bloqueia a fusao para sempre, porque soltar o ponteiro
   dele desfaria decisao humana e a fusao nao desfaz decisao humana. O efeito e que os pares mais
   revisados sao justamente os que nao se unificam, e nada avisa o revisor de que a decisao dele e o
   que esta bloqueando. Avisar e requisito da Tarefa 12.
2. Recusa nao e persistida. O caso que o brief chamava de central (duplicata de cadastro no mesmo
   sistema) nunca e fundido, e vai ser reproposto por `candidatas` e recusado em TODA rodada, com a
   recusa vivendo so em `Resumo.recusas`, que morre com o processo. Persistir recusa de fusao, como
   `identidade_decisao` persiste a recusa humana de par (Ruling 82), e requisito da Tarefa 11.
"""
import hashlib
import hmac
from collections.abc import Collection
from dataclasses import dataclass, field

from psycopg.types.json import Jsonb

from portal.config import Settings
from portal.pipeline import identidade

# Toda tabela com chave estrangeira para `pessoa`. Eram seis na Tarefa 8b (medido com `grep -rn
# "references pessoa" sql/`) e a Tarefa 9 trouxe `voto`: a lista e escrita a mao, e foi exatamente
# assim que `voto` ficaria para tras. `test_toda_tabela_com_chave_para_pessoa_esta_na_fusao...` le o
# catalogo do Postgres e compara com esta lista, entao a proxima tabela com chave para `pessoa` quebra
# aquele teste em vez de passar em silencio. Mais `pessoa.fundida_em`, que a propria fusao escreve.
# Uma tabela esquecida e o defeito tipico desta operacao, e um teste que so confere o total nao a
# pega: `movidos` traz uma chave por tabela mesmo quando a contagem e zero, e a pos-condicao
# `_exigir_nada_sobrou` reconfere linha por linha.
TABELAS = ("pessoa_alias", "pessoa_identificador", "mandato", "candidatura", "filiacao",
           "identidade_decisao", "voto", "presenca", "proposicao_autoria", "orgao_membro")

# Os sistemas do indice unico parcial da 009 (`where sistema in ('camara','senado','tse')`). 'tcu' e
# 'cgu' ficam de fora la porque podem ter varios identificadores por pessoa, e por isso tambem nao
# colidem aqui. Se a 009 mudar, esta lista muda junto, senao a guarda deixa de corresponder ao indice
# que ela existe para nao violar.
SISTEMAS_UNICOS = ("camara", "senado", "tse")
EVIDENCIA_CPF = "cpf_hash"

# Ruling 91: grupo com mais de duas pessoas distintas no mesmo cpf_hash nao funde automaticamente.
LIMITE_DO_GRUPO = 2

# Tabelas em que sobrar linha na absorvida e DEFEITO, e nao caso legitimo. Fora da lista ficam
# `pessoa_alias`, `filiacao` e `orgao_membro` (fato identico nas duas pessoas nao e movido nem
# apagado) e `pessoa_identificador` (o 'tse' retido pelo Ruling 89).
SEM_RESIDUO = ("mandato", "candidatura", "identidade_decisao", "voto", "presenca", "proposicao_autoria")

# Ruling 93: identidade POR LINHA do que moveu, nao so a contagem, porque desfazer uma fusao errada
# e correcao de dado e nao arqueologia. `mandato`, `filiacao` e `pessoa_alias` nao tem coluna que
# diga de quem a linha veio, entao sem isto a reversao delas era impossivel, nao so trabalhosa.
CHAVE_DA_LINHA = {
    "pessoa_alias": "alias",
    "pessoa_identificador": "sistema || ':' || id_externo",
    "mandato": "id::text",
    "candidatura": "id::text",
    "filiacao": "partido || '|' || coalesce(inicio::text, '') || '|' || coalesce(fim::text, '')",
    "identidade_decisao": "id::text",
    # a chave natural do voto: uma pessoa vota uma vez por votacao
    "voto": "votacao_id::text",
    # presenca: uma pessoa registra presenca uma vez por evento. autoria: a chave unica da tabela
    "presenca": "evento_id::text",
    "proposicao_autoria": "proposicao_id::text || ':' || ordem::text",
    # a chave unica da 034, inteira: (orgao, cargo, inicio, fim) e o que distingue duas participacoes
    # da mesma pessoa no mesmo orgao, e `fim` entra nela porque a fonte publica a mesma participacao
    # aberta e fechada (ver o `comment on` da coluna)
    "orgao_membro": "orgao_id::text || '|' || cargo || '|' || coalesce(inicio::text, '') "
                    "|| '|' || coalesce(fim::text, '')",
}

# Uma reatribuicao por tabela, em constante, pelo mesmo motivo que `LIBERAR_LIGACAO_REBAIXADA` em
# `identidade`: o teste da pos-condicao desarma UMA delas para provar que a pos-condicao pega a
# tabela que ficou para tras. Todas recebem o mesmo dicionario de parametros.
MOVER: dict[str, str] = {
    # O MESMO alias nas duas pessoas e o mesmo fato gravado duas vezes; mover pediria deduplicar, e
    # deduplicar e apagar. A linha identica fica onde esta (a absorvida tambem fica) e e registrada
    # em `movidos.nao_movidos`. Aqui identico e identico: `alias` e a coluna inteira.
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
    # Ruling 92, com o mecanismo que o schema permite. O filtro de NAO MOVER tem de ser a chave
    # UNICA da tabela, `(pessoa_id, partido, inicio)` da 004, que NAO inclui `fim`: medido, pôr `fim`
    # no filtro faz a linha de `fim` diferente ser movida e morrer em
    # `duplicate key value violates unique constraint "filiacao_pessoa_id_partido_inicio_key"`.
    # Entao `fim` nao separa o que move, e sim o que a linha que FICA significa: `fim` igual e
    # duplicata de verdade, `fim` diferente e CONFLITO entre duas fontes sobre a mesma filiacao, e
    # vai para `movidos.conflitos` e para `fusoes_com_fato_na_absorvida`. Antes disto eu chamava de
    # "linha identica" o que era linha de mesma CHAVE, e a pessoa fundida passava a exibir filiacao
    # partidaria sem data de fim, invisivel para quem auditasse.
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
    # o voto acompanha a pessoa: sem isto o historico de votacao do mesmo ser humano ficaria partido em
    # dois, que e a promessa central do portal. Colisao (a mesma votacao nas duas) e recusada antes.
    "voto":
        "update voto set pessoa_id = %(manter)s where pessoa_id = %(absorver)s",
    # a presenca e a autoria acompanham a pessoa, pelo mesmo motivo do voto. Colisao (o mesmo evento, ou a
    # mesma proposicao, nas duas) e recusada antes.
    "presenca":
        "update presenca set pessoa_id = %(manter)s where pessoa_id = %(absorver)s",
    "proposicao_autoria":
        "update proposicao_autoria set pessoa_id = %(manter)s where pessoa_id = %(absorver)s",
    # Mesmo mecanismo de `pessoa_alias`, e pela mesma razao: o filtro de NAO MOVER tem de ser a chave
    # UNICA da tabela, aqui a da 034 inteira, `(orgao_id, cargo, inicio, fim)` ao lado da pessoa.
    # Mover a linha de chave repetida morreria em `duplicate key value violates unique constraint`;
    # deduplicar seria apagar. A participacao identica nas duas pessoas e o mesmo fato gravado duas
    # vezes: ela fica onde esta e entra em `movidos.nao_movidos`.
    "orgao_membro":
        "update orgao_membro set pessoa_id = %(manter)s where pessoa_id = %(absorver)s "
        "and not exists (select 1 from orgao_membro m where m.pessoa_id = %(manter)s "
        "and m.orgao_id = orgao_membro.orgao_id and m.cargo = orgao_membro.cargo "
        "and m.inicio is not distinct from orgao_membro.inicio "
        "and m.fim is not distinct from orgao_membro.fim)",
}

# Ruling 92: mesma `(partido, inicio)` com `fim` diferente NAO e duplicata, e conflito de dado entre
# duas fontes sobre a mesma filiacao. As duas linhas ficam, nenhuma e escolhida (escolher qual `fim`
# vale e julgamento), e o caso aparece em `pessoa_fusao.movidos.conflitos` e em
# `fusoes_com_fato_na_absorvida`.
#
# A chave unica da 004 NAO inclui `fim`, e pôr `fim` nela e decisao de quem CARREGA `filiacao`, com
# dado real na mao (Tarefa 13), nao desta tarefa: depende de a mesma pessoa poder legitimamente ter
# duas linhas de mesmo partido e mesmo inicio com fins diferentes. Se nao puder, a chave atual esta
# CERTA e isto aqui e dado contraditorio da fonte, que e exatamente o que este registro torna
# visivel.
CONFLITO_DE_FILIACAO = """
select a.partido, a.inicio, a.fim, b.fim from filiacao a
join filiacao b on b.pessoa_id = %(manter)s and b.partido = a.partido
  and b.inicio is not distinct from a.inicio and b.fim is distinct from a.fim
where a.pessoa_id = %(absorver)s order by a.partido, a.inicio
"""

# Ruling 91: os CPF de digitos repetidos sao exatamente dez, de '00000000000' a '99999999999'. Lista
# EXATA, nao heuristica: nao tenta adivinhar o que e preenchedor, so recusa os dez que nao podem ser
# CPF de ninguem.
CPF_DE_PREENCHIMENTO = tuple(str(digito) * 11 for digito in range(10))
_cache_de_hashes: dict[str, frozenset[bytes]] = {}

# UMA definicao de "grupo": as pessoas vivas que provam o mesmo `cpf_hash` por decisao ATIVA. Duas
# consultas a usam, `_grupos` (caminho automatico) e `_tamanho_do_grupo` (teto no caminho manual,
# Ruling 94), e elas nao podem divergir: teto medido sobre uma definicao e proposta feita sobre outra
# recusariam ou aceitariam casos diferentes, em silencio.
GRUPO_DE_CPF_HASH = (
    "from identidade_decisao d join candidatura c on c.id = d.candidatura_id "
    "join pessoa p on p.id = d.pessoa_id "
    "where d.estado = 'ativa' and c.cpf_hash is not null and p.fundida_em is null")


def hashes_de_preenchimento() -> frozenset[bytes]:
    """Os dez `cpf_hash` que `tse.proteger_cpf` produziria para CPF de digito repetido.

    Calculado com o pepper EM VIGOR, e nao em tempo de importacao: o pepper vem do ambiente, a suite
    o troca por fixture, e uma lista congelada no import nao bloquearia nada depois de uma rotacao.
    Mesma construcao de `proteger_cpf` (HMAC-SHA256 dos 11 digitos), em bytes porque e assim que a
    coluna guarda (`decode(cpf_hash, 'hex')` na carga).
    """
    pepper = Settings().cpf_pepper
    if not pepper:
        raise RuntimeError("PORTAL_CPF_PEPPER nao definido: sem ele nao da para reconhecer o "
                           "cpf_hash de preenchimento, e a fusao nao roda as cegas")
    if pepper not in _cache_de_hashes:
        chave = pepper.encode()
        _cache_de_hashes[pepper] = frozenset(
            hmac.new(chave, cpf.encode(), hashlib.sha256).digest() for cpf in CPF_DE_PREENCHIMENTO)
    return _cache_de_hashes[pepper]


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
    voltaria a valer como prova de identidade pela porta da fusao, e no caminho MANUAL (par passado a
    mao para `executar`) este filtro e a unica guarda que existe.
    """
    return {bytes(h) for (h,) in conn.execute(
        "select distinct c.cpf_hash from identidade_decisao d join candidatura c on c.id = d.candidatura_id "
        "where d.pessoa_id = %s and d.estado = 'ativa' and c.cpf_hash is not null", (pessoa_id,))}


def _grupos(conn) -> list[tuple[bytes, list[int]]]:
    """Agrupa por `cpf_hash` as pessoas ligadas por decisao ATIVA; grupos de duas ou mais.

    Os dez hashes de CPF de digito repetido saem fora aqui (Ruling 91), e nao depois: eles nao
    identificam ninguem, entao nem chegam a ser grupo.
    """
    return [
        (bytes(cpf_hash), sorted(pessoas))
        for cpf_hash, pessoas in conn.execute(
            "select c.cpf_hash, array_agg(distinct d.pessoa_id) " + GRUPO_DE_CPF_HASH
            + " and not (c.cpf_hash = any(%(bloqueados)s::bytea[])) "
            "group by c.cpf_hash having count(distinct d.pessoa_id) > 1 order by c.cpf_hash",
            {"bloqueados": list(hashes_de_preenchimento())})
    ]


def _tamanho_do_grupo(conn, cpf_hashes: Collection[bytes]) -> dict[bytes, int]:
    """Quantas pessoas vivas provam cada um destes `cpf_hash`, pela MESMA definicao de grupo.

    Existe para o teto do Ruling 94 valer no caminho manual. Usa `GRUPO_DE_CPF_HASH`, igual a
    `_grupos`, de proposito: um teto medido sobre definicao diferente da que propoe as candidatas
    recusaria ou aceitaria o caso errado, e as duas divergiriam em silencio.
    """
    if not cpf_hashes:
        return {}
    return {bytes(h): n for h, n in conn.execute(
        "select c.cpf_hash, count(distinct d.pessoa_id) " + GRUPO_DE_CPF_HASH
        + " and c.cpf_hash = any(%(hashes)s::bytea[]) group by c.cpf_hash",
        {"hashes": list(cpf_hashes)})}


def candidatas(conn) -> list[Fusao]:
    """Os pares que o cpf_hash do TSE diz serem o mesmo ser humano.

    Grupo de exatamente duas pessoas; grupo maior nao funde automaticamente (Ruling 91) e sai por
    `grupos_grandes`, para virar recusa registrada em vez de desaparecer.

    `p.fundida_em is null` e REDUNDANTE hoje, e o docstring antes dizia que era ele que tornava
    `resolver_todas` idempotente. Nao e, e a mutacao mostrou: remover o filtro deixa a suite verde.
    Quem da a idempotencia e a reatribuicao da DECISAO, que depois da fusao faz as duas candidaturas
    apontarem para a mesma pessoa, e ai o grupo tem uma pessoa distinta so e nao e mais grupo. O
    filtro fica como cinto, para o caso de alguem reatribuir decisao por fora, e nao ha teste proprio
    dele de proposito: nao se inventa teste para distinguir estados hoje equivalentes.
    """
    propostas = []
    for cpf_hash, pessoas in _grupos(conn):
        if len(pessoas) > LIMITE_DO_GRUPO:
            continue
        manter, *absorver = pessoas
        propostas += [Fusao(manter, outra, cpf_hash, EVIDENCIA_CPF) for outra in absorver]
    return propostas


def grupos_grandes(conn) -> list[tuple[bytes, list[int]]]:
    """Ruling 91: grupos com mais de `LIMITE_DO_GRUPO` pessoas no mesmo cpf_hash.

    Nao fundem, e nao desaparecem: `resolver_todas` os registra como recusa com o tamanho do grupo,
    porque o numero e sinal para humano. Tres linhas PODEM ser o mesmo ser humano (deputado, senador
    e prefeito), e podem tambem ser N pessoas coladas por um preenchedor que passou pelo bloqueio
    exato; distinguir as duas coisas nao e calculo.
    """
    return [(cpf_hash, pessoas) for cpf_hash, pessoas in _grupos(conn)
            if len(pessoas) > LIMITE_DO_GRUPO]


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

    `turno is not distinct from` e nao `=`, porque `turno` e anulavel e o indice da 011 e
    `nulls not distinct`: com `=`, duas candidaturas de turno NULL na mesma vaga escapariam desta
    guarda e a fusao morreria de `UniqueViolation` crua, que e exatamente o que o brief proibe.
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
    """`mandato` tem unique (pessoa_id, cargo, inicio, codigo_mandato) desde a 018: duas linhas na mesma chave colidiriam.

    Fundi-las pediria deduplicar, e deduplicar e apagar: fora do desenho desta tarefa. NAO alcancavel
    por carregador nenhum hoje (so os carregadores de mandato do Senado e da Camara escrevem mandato, o
    cargo de cada um e outro, e duas pessoas com identificador do mesmo sistema ja sao recusadas
    antes), e esta guarda existe porque "nao alcancavel hoje"
    ja deixou de ser verdade duas vezes neste projeto, as duas por causa de um conserto.
    """
    # POR QUE a guarda considera o `codigo_mandato` (e por que dois mandatos de senador no mesmo dia, na
    # mesma pessoa, sao legitimos): a FONTE publica isso. Medido em 2026-11-05, o senador 6295 tem dois
    # Titulares (CodigoMandato 582 e 592) com o mesmo inicio, a mesma UF e as mesmas duas legislaturas, e
    # janelas de exercicio complementares (1 em 2020 e 11 de 2020 em diante). Uma pessoa com duas cadeiras
    # comecando no mesmo dia e dado real, e depois de uma fusao e a mesma situacao. O que continua
    # impossivel e o MESMO codigo nas duas pessoas (ou ambos sem codigo, como na Camara), e e isso que
    # esta consulta recusa. A 018 afrouxou a guarda de proposito; a razao fica aqui porque e ela que envelhece.
    conflito = conn.execute(
        "select a.id, b.id, a.cargo, a.inicio from mandato a "
        "join mandato b on b.pessoa_id = %(manter)s and b.cargo = a.cargo "
        "and b.inicio is not distinct from a.inicio and b.codigo_mandato is not distinct from a.codigo_mandato "
        "where a.pessoa_id = %(absorver)s order by a.id limit 1",
        {"manter": manter, "absorver": absorver}).fetchone()
    if conflito is not None:
        da_absorvida, da_mantida, cargo, inicio = conflito
        raise ValueError(
            f"as duas pessoas tem mandato na mesma chave ({cargo!r} desde {inicio}): a linha "
            f"{da_absorvida} da pessoa {absorver} e a {da_mantida} da pessoa {manter}. Mover violaria "
            f"a unicidade de mandato e juntar as duas seria apagar uma: a fusao nao apaga fato")


def _exigir_sem_colisao_de_voto(conn, manter: int, absorver: int) -> None:
    """`voto` tem unique (votacao_id, pessoa_id): o mesmo ser humano nao vota duas vezes na mesma votacao.

    Se as duas pessoas tem voto na mesma votacao, uma das duas atribuicoes esta errada (a identidade
    grudou o voto na pessoa errada) e o cpf_hash igual nao diz qual: a fusao nao escolhe e nao apaga.
    """
    conflito = conn.execute(
        "select a.id, b.id, a.votacao_id from voto a join voto b on b.pessoa_id = %(manter)s "
        "and b.votacao_id = a.votacao_id where a.pessoa_id = %(absorver)s order by a.id limit 1",
        {"manter": manter, "absorver": absorver}).fetchone()
    if conflito is not None:
        da_absorvida, da_mantida, votacao = conflito
        raise ValueError(
            f"as duas pessoas tem voto na mesma votacao ({votacao}): o voto {da_absorvida} e da pessoa "
            f"{absorver} e o {da_mantida} e da pessoa {manter}. O mesmo ser humano nao vota duas vezes "
            f"na mesma votacao, logo uma das atribuicoes esta errada, e a fusao nao escolhe nem apaga fato")


def _exigir_sem_colisao_de(conn, tabela: str, coluna: str, manter: int, absorver: int, o_que: str) -> None:
    """`tabela` tem unique (`coluna`, pessoa_id) (para `proposicao_autoria`, so com pessoa): o mesmo ser humano
    nao registra presenca duas vezes no mesmo evento nem assina duas vezes a mesma proposicao. Se as duas
    pessoas tem linha na mesma `coluna`, uma das duas atribuicoes esta errada e a fusao nao escolhe nem apaga."""
    conflito = conn.execute(
        f"select a.id, b.id, a.{coluna} from {tabela} a join {tabela} b on b.pessoa_id = %(manter)s "
        f"and b.{coluna} = a.{coluna} where a.pessoa_id = %(absorver)s order by a.id limit 1",
        {"manter": manter, "absorver": absorver}).fetchone()
    if conflito is not None:
        da_absorvida, da_mantida, chave = conflito
        raise ValueError(
            f"as duas pessoas tem {tabela} {o_que} ({chave}): a linha {da_absorvida} e da pessoa {absorver} e a "
            f"{da_mantida} e da pessoa {manter}. O mesmo ser humano nao aparece duas vezes ai, logo uma das "
            f"atribuicoes esta errada, e a fusao nao escolhe nem apaga fato")


def _coleta_da_evidencia(conn, absorver: int, coleta_da_pessoa: int) -> int:
    """A coleta do TSE que trouxe o cpf_hash do elo, que e a proveniencia honesta desta linha.

    TEM DE SER CHAMADA ANTES DE MOVER `identidade_decisao`. Na primeira versao a chamada estava
    depois do laco de `MOVER`, entao a absorvida ja nao tinha decisao, a consulta nunca achava nada e
    TODA linha caia no fallback: `pessoa_fusao.coleta_id` guardava o `pessoa.coleta_id` da absorvida
    enquanto o comentario da coluna prometia a coleta do TSE. Era codigo morto com docstring falsa, e
    o teste so conferia `is not None`.

    Sem candidatura com cpf_hash (fusao pedida por humano com outra evidencia), cai para a coleta da
    propria pessoa absorvida: nenhuma linha de `coleta` e inventada para satisfazer o NOT NULL.
    """
    linha = conn.execute(
        "select c.coleta_id from identidade_decisao d join candidatura c on c.id = d.candidatura_id "
        "where d.pessoa_id = %s and d.estado = 'ativa' and c.cpf_hash is not null "
        "order by c.coleta_id desc limit 1", (absorver,)).fetchone()
    return linha[0] if linha is not None else coleta_da_pessoa


def _chaves(conn, tabela: str, pessoa_id: int) -> set[str]:
    """A identidade de cada linha da tabela que aponta para esta pessoa (Ruling 93)."""
    return {chave for (chave,) in conn.execute(
        f"select {CHAVE_DA_LINHA[tabela]} from {tabela} where pessoa_id = %s", (pessoa_id,))}


def _exigir_nada_sobrou(conn, absorver: int) -> None:
    """Pos-condicao, DENTRO da transacao: nenhum fato ficou apontando para a absorvida.

    Irma da do Ruling 84, e necessaria porque aquela nao ve estas tabelas: `_exigir_invariante`
    confere ligacao contra evidencia (candidatura e identidade_decisao) e nao sabe que `mandato`
    existe. Esquecer `mandato` passaria limpo por ela, e tabela esquecida e o defeito tipico desta
    operacao. `pessoa_alias`, `filiacao`, `orgao_membro` e `pessoa_identificador` ficam de fora
    porque neles o residuo e legitimo e registrado.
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

    `evidencia` e ROTULO: texto livre que vai para a auditoria, e nunca controle de fluxo. O elo de
    `cpf_hash` e conferido SEMPRE, porque e a unica evidencia que esta tarefa suporta, e porque
    `executar` e publica: um id trocado funde dois seres humanos distintos, que e o pior defeito
    possivel neste projeto.

    As duas guardas da EVIDENCIA valem nos dois caminhos (Ruling 94): os dez hashes de digito
    repetido e o teto de grupo. A primeira versao deixava o teto so no caminho automatico, com o
    argumento de que um humano que escolhe duas das tres esta exercendo julgamento. O argumento esta
    errado, e a razao e que o teto nao fala da proposta, fala do HASH: compartilhado por mais de
    duas pessoas, ele nao e um CPF, e nenhuma escolha humana o transforma em um.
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

        # O elo, SEMPRE conferido. `evidencia` nao participa desta decisao.
        comum = _cpf_hashes(conn, manter) & _cpf_hashes(conn, absorver)
        if not comum:
            raise ValueError(
                f"as pessoas {manter} e {absorver} nao compartilham cpf_hash nenhum por decisao "
                f"ativa: o elo desta tarefa corre de candidatura para candidatura, e sem ele fundir "
                f"seria juntar dois seres humanos sem prova nenhuma")
        # `comum and ...`, e o `comum` NAO e redundante com o `if not comum` acima: sem ele, duas
        # pessoas que nao compartilham cpf_hash NENHUM caem nesta mensagem, que afirma que o unico
        # hash compartilhado e de digito repetido. Seria mensagem falsa no caso mais perigoso da
        # tarefa, e foi uma mutacao que mostrou: esta guarda mascarava a de cima, e o teste do elo
        # passava pela mensagem errada.
        legitimos = comum - hashes_de_preenchimento()
        if comum and not legitimos:
            raise ValueError(
                f"o unico cpf_hash que as pessoas {manter} e {absorver} compartilham e de CPF de "
                f"digito repetido (Ruling 91): e preenchimento, nao identidade, e o hash dele nao "
                f"prova que as duas sao a mesma pessoa")
        # Ruling 94: o teto de grupo vale AQUI tambem, e nao so no caminho automatico. Um hash
        # compartilhado por mais de duas pessoas e sinal de que aquele hash NAO E UM CPF, e isso e
        # propriedade da EVIDENCIA e nao da proposta: um humano nomear duas pessoas nao transforma um
        # preenchedor em CPF. Depois que a conferencia do elo passou a rodar sempre, nao existe
        # caminho de fundir por outra evidencia, entao elo lixo tem de recusar nos dois caminhos.
        # Deixar o teto so no automatico protegeria o caminho fraco e abriria o forte, e o manual e o
        # perigoso: foi nele que `evidencia` como controle de fluxo fundiu dois seres humanos.
        tamanhos = _tamanho_do_grupo(conn, legitimos)
        grandes = {h: n for h, n in tamanhos.items() if n > LIMITE_DO_GRUPO}
        if legitimos and len(grandes) == len(legitimos):
            maior = max(grandes.values())
            raise ValueError(
                f"o cpf_hash que liga as pessoas {manter} e {absorver} e compartilhado por {maior} "
                f"pessoas (Ruling 94), acima do teto de {LIMITE_DO_GRUPO}: um hash de {maior} pessoas "
                f"nao e um CPF, e nomear duas delas a mao nao muda isso. As {maior} estao em "
                f"`grupos_grandes` e o caso e de gente, nao de fusao")

        retidos = _exigir_sem_colisao_de_identificador(conn, manter, absorver)
        _exigir_sem_colisao_de_vaga(conn, manter, absorver)
        _exigir_sem_colisao_de_mandato(conn, manter, absorver)
        _exigir_sem_colisao_de_voto(conn, manter, absorver)
        _exigir_sem_colisao_de(conn, "presenca", "evento_id", manter, absorver, "no mesmo evento")
        _exigir_sem_colisao_de(conn, "proposicao_autoria", "proposicao_id", manter, absorver, "na mesma proposicao")

        # Lido ANTES de mover, senao nao ha o que ler depois. A coleta da evidencia depende de a
        # absorvida AINDA ter as decisoes dela: era aqui que estava o defeito da primeira versao.
        coleta_id = _coleta_da_evidencia(conn, absorver, coleta_da_absorvida)
        tocadas = [cid for (cid,) in conn.execute(
            "select c.id from candidatura c where c.pessoa_id = %(absorver)s "
            "union select d.candidatura_id from identidade_decisao d where d.pessoa_id = %(absorver)s",
            {"absorver": absorver})]
        identificadores = conn.execute(
            "select sistema, id_externo from pessoa_identificador where pessoa_id = %s "
            "order by sistema, id_externo", (absorver,)).fetchall()
        # Ruling 93: o 'tse' retido e sobrescrito no lugar, entao os valores anteriores precisam ser
        # gravados ANTES, senao a reversao e impossivel e nao so trabalhosa.
        tse_retido = conn.execute(
            "select id_externo, candidatura_id, metodo from pessoa_identificador "
            "where pessoa_id = %s and sistema = any(%s::text[])", (absorver, retidos)).fetchall()
        conflitos = {"filiacao": [
            {"partido": partido, "inicio": str(inicio) if inicio else None,
             "fim_da_absorvida": str(fim_a) if fim_a else None,
             "fim_da_mantida": str(fim_b) if fim_b else None}
            for partido, inicio, fim_a, fim_b in conn.execute(
                CONFLITO_DE_FILIACAO, {"manter": manter, "absorver": absorver})]}
        antes = {tabela: _chaves(conn, tabela, absorver) for tabela in TABELAS}

        parametros = {"manter": manter, "absorver": absorver, "retidos": retidos}
        for tabela in TABELAS:
            with conn.cursor() as c:
                c.execute(MOVER[tabela], parametros)

        # Ruling 89, aplicado ao identificador 'tse' que ficou com a absorvida: a candidatura dele
        # agora e da mantida, entao o ponteiro sai e o metodo diz que a evidencia morreu. A linha
        # FICA, e com ela a chave `(sistema, id_externo)`, que apagada poderia ser recriada por um
        # terceiro.
        #
        # `revisor is null` NAO e redundante com a recusa de identificador humano acima, e esta e a
        # RAZAO e nao a conclusao: hoje nenhuma linha humana chega aqui porque a recusa vem primeiro,
        # mas a recusa existe por causa do indice unico parcial da 009, e a opcao 2 que o brief
        # ofereceu era justamente RELAXAR esse indice. Relaxado o indice, a recusa deixa de disparar,
        # linha humana passa a chegar, e sem este filtro a fusao soltaria o ponteiro de uma decisao
        # humana. O filtro e o que mantem a promessa viva depois de um conserto que ninguem reconferiu.
        if retidos:
            conn.execute(
                "update pessoa_identificador set candidatura_id = null, metodo = %s "
                "where pessoa_id = %s and sistema = any(%s::text[]) and revisor is null",
                (identidade.METODO_PERDIDO, absorver, retidos))

        depois = {tabela: _chaves(conn, tabela, absorver) for tabela in TABELAS}
        movidos: dict[str, object] = {tabela: len(antes[tabela] - depois[tabela]) for tabela in TABELAS}
        movidos["linhas"] = {tabela: sorted(antes[tabela] - depois[tabela]) for tabela in TABELAS}
        movidos["nao_movidos"] = {tabela: len(depois[tabela]) for tabela in TABELAS}
        movidos["nao_movidos_linhas"] = {tabela: sorted(depois[tabela]) for tabela in TABELAS}
        movidos["identificadores_da_absorvida"] = [list(linha) for linha in identificadores]
        movidos["identificador_tse_retido"] = [
            {"id_externo": chave, "candidatura_id_anterior": cand, "metodo_anterior": metodo}
            for chave, cand, metodo in tse_retido]
        movidos["conflitos"] = conflitos

        conn.execute("update pessoa set fundida_em = %s where id = %s", (manter, absorver))
        conn.execute(
            "insert into pessoa_fusao (mantida, absorvida, evidencia, movidos, coleta_id) "
            "values (%s, %s, %s, %s, %s)",
            (manter, absorver, evidencia, Jsonb(movidos), coleta_id))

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
    sistema, grupo grande do Ruling 91), nao falha da rodada: derrubar a rodada inteira por um caso
    de julgamento deixaria as demais pessoas partidas em duas por tempo indefinido. Cada fusao tem a
    sua transacao, entao a recusa de uma nao desfaz as outras. `ResiduoDeFusao` e `InvarianteViolada`
    NAO sao capturadas: sao defeito de codigo, e defeito de codigo para a rodada.

    A recusa so vive no `Resumo` que esta funcao devolve, e nao no banco: ver a assimetria 2 no
    docstring do modulo.
    """
    fundidas = recusadas = 0
    total: dict[str, int] = {tabela: 0 for tabela in TABELAS}
    recusas: list[str] = []
    # Ruling 91: grupo grande nao funde E NAO DESAPARECE. Vem antes das fusoes para que o sinal
    # apareca no `Resumo` mesmo que uma fusao posterior levante.
    for cpf_hash, pessoas in grupos_grandes(conn):
        recusadas += 1
        recusas.append(
            f"grupo de {len(pessoas)} pessoas no mesmo cpf_hash {cpf_hash.hex()[:16]}...: "
            f"{pessoas}. Mais de {LIMITE_DO_GRUPO} linhas no mesmo CPF nao fundem automaticamente "
            f"(Ruling 91): pode ser o mesmo ser humano em tres cadastros, ou um preenchedor colando "
            f"gente distinta, e distinguir as duas coisas nao e calculo")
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
    """O que ficou na absorvida depois da fusao, lido de fora. Duas naturezas, de proposito.

    Irma de `identidade.ligacoes_sem_decisao_ativa`. A pos-condicao confere a transacao e aborta;
    esta responde "o banco esta consistente agora?", que e o que um operador precisa depois de
    alguem escrever nestas tabelas por fora do modulo.

    - `mandato`, `candidatura`, `identidade_decisao`: qualquer linha aqui e DEFEITO, e esta lista
      tem de vir vazia delas.
    - `filiacao (conflito de fim)` (Ruling 92): NAO e defeito, e trabalho humano. As duas fontes
      discordam sobre o `fim` da mesma filiacao, as duas linhas ficam, e escolher qual vale e
      julgamento. Antes deste ramo o conflito era invisivel aqui, e era a forma mais grave de
      invisibilidade do desenho: filiacao partidaria publicada sem data de fim.

      O QUE A PESSOA VIVA MOSTRA ENQUANTO O CONFLITO EXISTE (Ruling 145, medido na Tarefa 13): a
      linha que FICA na mantida e a dela, e ela pode ser a PERDEDORA da precedencia de
      `load.PRECEDENCIA_DA_FILIACAO` (data explicita do Senado vence data inferida da Camara). Nos 9
      conflitos das 25 fusoes da base de medicao a mantida era sempre o lado da Camara, e em 4 deles
      a pessoa viva fica com `fim` NULO no lugar da data que o Senado publica. Isso e TRANSITORIO de
      proposito: a fusao move linha, nao reconsulta fonte, e `backfill.carregar_tudo` recarrega todas
      as coletas a cada rodada (Senado antes da Camara), entao a proxima `portal load` reconverge as
      9 chaves para a data do Senado. Quem ler o banco logo depois de `identity --fusao` ve o estado
      invertido, e e esta frase que explica por que.

    Devolve (mantida, absorvida, natureza, linhas).
    """
    consulta = " union all ".join(
        f"select f.mantida, f.absorvida, '{tabela}', count(*) from pessoa_fusao f "
        f"join {tabela} t on t.pessoa_id = f.absorvida group by 1, 2"
        for tabela in SEM_RESIDUO)
    consulta += (
        " union all select f.mantida, f.absorvida, 'filiacao (conflito de fim)', count(*) "
        "from pessoa_fusao f join filiacao a on a.pessoa_id = f.absorvida "
        "join filiacao b on b.pessoa_id = f.mantida and b.partido = a.partido "
        "and b.inicio is not distinct from a.inicio and b.fim is distinct from a.fim group by 1, 2")
    return conn.execute(consulta + " order by 2, 3").fetchall()
