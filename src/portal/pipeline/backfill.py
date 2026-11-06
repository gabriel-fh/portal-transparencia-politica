"""Backfill retomavel por era, ordem de carga e a rodada de identidade.

Este modulo e a primeira coisa do projeto que CHAMA os coletores e os carregadores. Dez tarefas
construiram as pecas e nenhuma as ligou, e e por isso que quase tudo que ficou "nao medido" atras
ficou: sem entrypoint nao ha o que medir (Ruling 108).

Tres responsabilidades, e a primeira e a razao de o modulo existir:

1. RESILIENCIA. Os coletores PROPAGAM `FonteIndisponivel` de proposito (Ruling 57): eles nao sabem
   se a rodada quer desistir ou seguir. Quem decide e aqui, e a decisao e seguir: a excecao e
   capturada POR UNIDADE, a falha vira linha `coleta` com `status = 'erro'` mais uma linha em
   `freshness`, e a era continua com as demais unidades. Nenhuma coleta `erro` era gravada em lugar
   nenhum antes desta tarefa, e `freshness` existia desde a Tarefa 1 sem nunca ter sido escrita.

2. RETOMADA. `backfill_estado` guarda o par (era, etapa). Etapa com `concluida_em` preenchido e
   saltada; etapa que teve unidade falhando fica com `concluida_em` nulo e e tentada de novo. Ver a
   justificativa da chave composta na migracao 026.

3. ORDEM DE CARGA. A transformacao do bruto para o nucleo nao e livre: mandato antes de voto e de
   presenca, proposicao antes de autor e de tema, evento antes de presenca. `ORDEM_DE_CARGA` e essa
   ordem escrita como dado, e `carregar_tudo` so a percorre.

O QUE ESTE MODULO NAO FAZ, e nao suponha que faz:

- Nao coleta ano da Camara fora da era. As eras sao anos de ELEICAO do TSE, e os arquivos anuais da
  Camara existem para TODO ano de 2003 em diante. Contado: das 19 eras, 12 caem na janela anual da
  Camara, e os 12 anos IMPARES de 2003 a 2025 ficam de fora. Quem quer um ano qualquer usa
  `cli collect --ano`, que e a porta que existe para isso. Unificar os dois eixos num unico laco e
  trabalho de outra tarefa.
- Nao expressa o ciclo coletar, carregar, COLETAR. `mandatos_{codigo}` e `detalhe_{codigo}` do Senado
  precisam do `CodigoParlamentar`, que so esta no banco depois da carga, entao eles vivem em
  `unidades_dependentes` e num comando separado (`cli collect --dependentes`). Esquecer esse comando
  e silencioso e caro: medido, sem ele os 81 senadores ficam sem data de nascimento, nenhum e aceito,
  e a fusao da Tarefa 8b propoe ZERO candidatas sem que nada reclame.
- Nao decide se a fonte do Senado renumera `CodigoMandato`. Se renumerar, codigo novo insere linha e
  deixa a antiga, e nao existe caminho de delete em lugar nenhum do projeto.
"""
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field
from functools import partial

import psycopg

from portal import db, raw
from portal.http import Cliente, FonteIndisponivel
from portal.pipeline import fusao, identidade, load
from portal.sources import camara, senado, tse

# Ordem da secao 7.1 da spec: do mais recente para tras, e o ciclo GERAL inteiro antes do primeiro
# ano MUNICIPAL. A razao e de produto, nao de fonte: deputado federal e senador, que e o que o portal
# publica, vem dos anos gerais; os municipais entram depois porque custam 20 vezes mais linhas
# (463914 em 2024 contra 21017 em 2026) e nao alimentam nenhuma view do portal hoje.
ERAS_GERAIS = [2026, 2022, 2018, 2014, 2010, 2006, 2002, 1998]
ERAS_MUNICIPAIS = [2024, 2020, 2016, 2012, 2008, 2004, 2000]
# "e entao 1996 para tras": pares, ate 1990. PARA em 1990 de proposito, e nao em 1933. De 1990 em
# diante toda eleicao e em ano par e a regra e aritmetica; antes disso nao e (1989 presidencial, 1986,
# 1985, 1982 com geral e municipal no mesmo dia), e NINGUEM MEDIU quais anos o CDN do TSE publica.
# Chutar a lista faria o backfill gravar `erro` em ano que nunca existiu, e erro que nao e erro de
# fonte polui exatamente o relatorio que esta tarefa existe para produzir. Era anterior a 1990 roda
# quando alguem a nomeia: `executar(conn, clientes, eras=[1982])`.
ERA_PAR_MAIS_ANTIGA_COM_REGRA = 1990
ERAS = ERAS_GERAIS + ERAS_MUNICIPAIS + list(range(1996, ERA_PAR_MAIS_ANTIGA_COM_REGRA - 1, -2))

# A etapa `base` nao pertence a eleicao nenhuma (cadastro das casas, legislaturas, blocos), e toda era
# depois dela precisa dela. Como `backfill_estado.era` e `int not null`, ela ocupa o valor 0.
ERA_DA_BASE = 0

# As duas unicas legislaturas medidas da listagem `/deputados?idLegislatura=N` (882 itens e 648 ids
# distintos na 57, 1073 e 613 na 56). A 57 cobre 2023 em diante e a 56 cobre 2019 a 2023, que e o que
# a pos-condicao de voto e de presenca exige para ano anterior a 2023.
LEGISLATURAS_MEDIDAS = (56, 57)


@dataclass(frozen=True)
class Unidade:
    """Uma coleta: um (fonte, recurso) com a sua url e a funcao que o baixa, valida e grava.

    `coletar(conn, cliente)` devolve o `coleta.id`. A unidade e a granularidade da RESILIENCIA: a
    falha de uma nao afeta as outras, nem as da mesma etapa.

    `fonte` e `recurso` tem de ser os mesmos que o coletor passa a `raw.gravar`, porque sao eles que
    `registrar_coleta` usa para gravar a linha de `erro` quando nenhum corpo chega, e sao eles que
    `ORDEM_DE_CARGA` casa depois. Um par divergente aqui produz linha de erro que nenhuma carga ve.
    """
    fonte: str
    recurso: str
    url: str
    coletar: Callable[[psycopg.Connection, object], int]


@dataclass(frozen=True)
class Etapa:
    """Unidades que so fazem sentido juntas. E a granularidade da RETOMADA.

    Etapa pequena de proposito: a retomada salta a etapa inteira, entao uma etapa grande em que a
    ultima unidade falha recoleta todas as outras na rodada seguinte. Recoletar e idempotente (a
    particao do dia e substituida e a linha `coleta` do dia e a mesma), mas custa rede.
    """
    nome: str
    unidades: list[Unidade]


@dataclass(frozen=True)
class Resumo:
    """O resultado de uma rodada de coleta.

    `eras_concluidas` sao as eras que a rodada PERCORREU ATE O FIM, com ou sem fonte fora do ar. NAO
    e "era cujas etapas gravaram todas copia valida": isso e `eras_completas`, e a diferenca e a
    restricao central da tarefa (fonte indisponivel nao derruba a rodada). Quem quiser saber se pode
    parar de rodar olha `eras_completas`; quem quiser saber se a rodada sobreviveu olha a primeira.
    """
    eras_concluidas: list[int] = field(default_factory=list)
    eras_completas: list[int] = field(default_factory=list)
    eras_sem_unidade: list[int] = field(default_factory=list)
    etapas_saltadas: int = 0
    unidades_ok: int = 0
    unidades_com_erro: int = 0
    # a mensagem de cada unidade que caiu, inteira: a falha e trabalho pendente, e quem le o Resumo
    # precisa saber qual fonte parou e por que, sem ir ao log
    falhas: tuple[str, ...] = ()


class Clientes:
    """Um `Cliente` por fonte, criado quando a fonte e usada pela primeira vez.

    Por que por fonte, e nao um so: o disjuntor abre em 5 falhas seguidas e e por `Cliente`. Com um
    cliente unico, o `/blocos` que da 504 por mais de seis minutos seguidos abriria o disjuntor de
    TODAS as fontes, e a rodada toda pararia por causa de um endpoint.

    E por que o cliente NAO e recriado quando o disjuntor abre: fonte morta fica abandonada pelo
    resto da rodada, e e o que se quer. `DisjuntorAberto` e levantado ANTES de qualquer chamada de
    rede, entao cada era seguinte custa zero e ainda registra o seu `erro` e a sua linha de
    `freshness`, com a mensagem dizendo quantas falhas seguidas houve. Recriar o cliente por era
    faria 15 eras pagarem 5 falhas com 3 tentativas cada contra uma fonte que ja se sabe fora.
    """

    def __init__(self, **kwargs):
        self._kwargs = kwargs
        self._por_fonte: dict[str, Cliente] = {}

    def para(self, fonte: str) -> Cliente:
        if fonte not in self._por_fonte:
            self._por_fonte[fonte] = Cliente(fonte, **self._kwargs)
        return self._por_fonte[fonte]

    def fechar(self) -> None:
        for cliente in self._por_fonte.values():
            cliente.fechar()
        self._por_fonte.clear()

    def __enter__(self) -> "Clientes":
        return self

    def __exit__(self, *_) -> None:
        self.fechar()


# ------------------------------------------------------------------------------------------------
# O registro de unidades
# ------------------------------------------------------------------------------------------------
def unidades_da_base() -> list[Etapa]:
    """O que nao pertence a eleicao nenhuma e de que toda era depende.

    Tres etapas, e nao uma, por causa do custo da retomada: `/blocos` da 504 por mais de seis minutos
    seguidos (medido), e com tudo numa etapa so cada rodada recoletaria o cadastro inteiro das casas
    por causa de um bloco.
    """
    return [
        Etapa("base", [
            Unidade(camara.FONTE, camara.RECURSO, camara.URL_DEPUTADOS, camara.coletar_deputados),
            Unidade(camara.FONTE, camara.RECURSO_LEGISLATURAS, camara.URL_LEGISLATURAS,
                    camara.coletar_legislaturas),
            Unidade(senado.FONTE, senado.RECURSO_SENADORES, f"{senado.BASE}/senador/lista/atual",
                    senado.coletar_senadores),
        ]),
        Etapa("camara_legislaturas", [
            Unidade(camara.FONTE_API, camara.recurso_deputados_legislatura(legislatura),
                    camara.URL_DEPUTADOS_API,
                    partial(_coletar_legislatura, legislatura=legislatura))
            for legislatura in LEGISLATURAS_MEDIDAS
        ]),
        # uma unidade por bloco, nao uma por `coletar_blocos`: o 504 de um bloco nao pode levar os
        # outros, e cada bloco tem a sua propria linha `coleta` e o seu proprio `erro`
        Etapa("blocos", [
            Unidade(camara.FONTE_API, camara.recurso_bloco(id_bloco),
                    f"{camara.URL_BLOCOS}/{id_bloco}", partial(_coletar_bloco, id_bloco=id_bloco))
            for id_bloco in sorted(camara.BLOCOS_COM_RECURSO)
        ]),
    ]


def unidades_dependentes(conn: psycopg.Connection) -> list[Etapa]:
    """Os recursos POR PARLAMENTAR do Senado, cujos nomes so existem depois da CARGA.

    `mandatos_{codigo}` e `detalhe_{codigo}` precisam do `CodigoParlamentar`, e o codigo so esta no
    banco depois de `carregar_senado_senadores`. Logo o ciclo e coletar, carregar, COLETAR DE NOVO, e
    `executar` sozinho nao o expressa: ele percorre um registro fixo.

    POR QUE ISSO IMPORTA, medido na base real de 2026: sem `detalhe_{codigo}` nenhum dos 81 senadores
    tem data de nascimento, e sem data de nascimento `identity.casar` nunca devolve ACEITE (o aceite
    automatico exige data confirmada nas duas bases). Sem aceite nao ha decisao `ativa` do lado do
    Senado, e sem ela nenhum `cpf_hash` e provado por duas pessoas distintas: a fusao da Tarefa 8b
    propoe ZERO candidatas, nao porque o algoritmo erre, mas porque a entrada nao foi coletada.
    """
    codigos = [linha[0] for linha in conn.execute(
        "select id_externo from pessoa_identificador where sistema = 'senado' order by id_externo")]
    if not codigos:
        return []
    return [Etapa("senado_por_parlamentar", [
        unidade
        for codigo in codigos
        for unidade in (
            Unidade(senado.FONTE, f"mandatos_{codigo}",
                    f"{senado.BASE}/senador/{codigo}/mandatos",
                    partial(_coletar_mandatos, codigo=codigo)),
            Unidade(senado.FONTE, f"detalhe_{codigo}", f"{senado.BASE}/senador/{codigo}",
                    partial(_coletar_detalhe, codigo=codigo)),
        )
    ])]


def _coletar_mandatos(conn, cliente, *, codigo: str) -> int:
    return senado.coletar_mandatos(conn, cliente, codigo)


def _coletar_detalhe(conn, cliente, *, codigo: str) -> int:
    return senado.coletar_detalhe(conn, cliente, codigo)


def _coletar_legislatura(conn, cliente, *, legislatura: int) -> int:
    return camara.coletar_deputados_legislatura(conn, cliente, legislatura)


def _coletar_bloco(conn, cliente, *, id_bloco: int) -> int:
    return camara.coletar_bloco(conn, cliente, id_bloco)


def _coletar_candidatos(conn, cliente, *, ano: int) -> int:
    return tse.coletar_candidatos(conn, cliente, ano)


# Os arquivos anuais da Camara, na ordem em que a CARGA os quer (coletar fora de ordem nao quebra
# nada, mas ler a lista na ordem da dependencia e o que impede alguem de reordenar sem perceber).
ANUAIS_DA_CAMARA = (
    ("votacoes", camara.URL_VOTACOES, camara.recurso_votacoes, camara.coletar_votacoes),
    ("votos", camara.URL_VOTOS, camara.recurso_votos, camara.coletar_votos),
    ("orientacoes", camara.URL_ORIENTACOES, camara.recurso_orientacoes, camara.coletar_orientacoes),
    ("eventos", camara.URL_EVENTOS, camara.recurso_eventos, camara.coletar_eventos),
    ("presenca", camara.URL_PRESENCA, camara.recurso_presenca, camara.coletar_presenca),
    ("proposicoes", camara.URL_PROPOSICOES, camara.recurso_proposicoes, camara.coletar_proposicoes),
    ("autores", camara.URL_AUTORES, camara.recurso_autores, camara.coletar_autores),
    ("temas", camara.URL_TEMAS, camara.recurso_temas, camara.coletar_temas),
)


def _coletar_anual(conn, cliente, *, coletor, ano: int) -> int:
    return coletor(conn, cliente, ano)


def unidades_anuais_da_camara(ano: int) -> list[Etapa]:
    """Os oito arquivos anuais da Camara de um ano, ou nada quando a fonte nao publica aquele ano.

    Lista VAZIA fora de `camara.ANO_MINIMO_VOTOS` ate o ano corrente, e nao unidade que falha: o
    `camara._exigir_ano` recusa ano fora disso com `ValueError`, e uma unidade que nao pode existir
    gravaria 8 linhas de `erro` por ano antigo, cada uma dizendo que a fonte caiu quando a fonte
    nunca foi chamada. Erro que nao e erro de fonte estraga exatamente o relatorio do `freshness`.

    Este eixo e SEPARADO do eixo das eras de proposito: os anuais existem para todo ano de 2003 em
    diante, e as eras sao anos pares de eleicao. `cli collect --ano` e a porta do ano impar.
    """
    if not (camara.ANO_MINIMO_VOTOS <= ano <= raw.agora().year):
        return []
    return [Etapa("camara_anual", [
        Unidade(camara.FONTE, recurso(ano), url.format(ano=ano),
                partial(_coletar_anual, coletor=coletor, ano=ano))
        for _, url, recurso, coletor in ANUAIS_DA_CAMARA
    ])]


def _tem_eleicao(ano: int) -> bool:
    """O TSE tem eleicao neste ano? Pergunta ao proprio modulo, sem reimplementar a regra.

    `minimo_linhas_producao` levanta ValueError para ano sem eleicao (anterior a 1933, ou impar desde
    1990) e devolve piso ou None para ano com eleicao. Reimplementar a aritmetica aqui criaria duas
    definicoes de "ano com eleicao" que podem divergir em silencio.
    """
    try:
        tse.minimo_linhas_producao(ano)
    except ValueError:
        return False
    return True


def unidades_da_era(era: int) -> list[Etapa]:
    """As unidades de uma era, que e um ano de ELEICAO do TSE: o TSE do ano mais os anuais da Camara.

    Era sem eleicao nenhuma (impar desde 1990, por exemplo `--era 2025`) nao recebe a unidade do TSE,
    pela MESMA razao que ano fora da janela nao recebe a etapa anual da Camara: `coletar_candidatos`
    recusaria o ano com `ValueError` antes de chamar a rede, e `_rodar_unidade` gravaria isso como
    `erro` da fonte. Erro que nao e erro de fonte estraga exatamente o relatorio que esta tarefa
    existe para produzir, e `--era 2025` passa a devolver "era sem unidade nenhuma", que e a verdade.
    """
    etapas = []
    if _tem_eleicao(era):
        etapas.append(Etapa("tse", [
            Unidade(tse.FONTE, f"consulta_cand_{era}", tse.URL_CAND.format(ano=era),
                    partial(_coletar_candidatos, ano=era)),
        ]))
    return etapas + unidades_anuais_da_camara(era)


# ------------------------------------------------------------------------------------------------
# A rodada de coleta
# ------------------------------------------------------------------------------------------------
def _concluida(conn, era: int, etapa: str) -> bool:
    linha = conn.execute(
        "select concluida_em is not null from backfill_estado where era = %s and etapa = %s",
        (era, etapa)).fetchone()
    return bool(linha and linha[0])


def _gravar_estado(conn, era: int, etapa: str, unidades: int, falhas: int) -> None:
    """Grava o resultado da etapa. `concluida_em` so e preenchido com ZERO falhas.

    Etapa que teve unidade caindo fica com `concluida_em` nulo de proposito: e o que faz a retomada
    tentar de novo. Marcar a era como concluida com o Senado fora do ar e exatamente o estado que a
    chave por era sozinha produziria, e e o oposto do que a tarefa existe para resolver.

    Transacao PROPRIA, e `clock_timestamp()` em vez de `now()`, pela mesma razao das duas coisas: a
    retomada so e retomada se o estado estiver COMMITADO quando a maquina cair. Com uma transacao
    unica para a rodada inteira, um backfill de 15 eras interrompido no meio perderia o estado de
    todas elas e recomecaria do zero, que e exatamente o que esta tabela existe para evitar. Em
    `conn` com transacao externa aberta (a fixture da suite) isto e savepoint e nada commita, o que
    preserva o isolamento dos testes.
    """
    with conn.transaction():
        conn.execute(
            "insert into backfill_estado (era, etapa, concluida_em, unidades, falhas, tentada_em) "
            "values (%s, %s, case when %s = 0 then clock_timestamp() end, %s, %s, clock_timestamp()) "
            "on conflict (era, etapa) do update set "
            "concluida_em = excluded.concluida_em, unidades = excluded.unidades, "
            "falhas = excluded.falhas, tentada_em = excluded.tentada_em",
            (era, etapa, falhas, unidades, falhas))


def _rodar_unidade(conn, clientes, unidade: Unidade) -> str | None:
    """Roda uma unidade. Devolve None em sucesso, ou a mensagem da falha.

    DUAS naturezas de falha sao capturadas, e as duas significam a mesma coisa para o banco (nenhuma
    copia valida deste recurso existe hoje), mas coisas diferentes para quem le:

    - `FonteIndisponivel`: a fonte nao respondeu, ou respondeu lixo. 503, ReadTimeout, 504, disjuntor
      aberto, tipo de conteudo inesperado.
    - `ValueError`: a fonte respondeu e o corpo foi RECUSADO pela validacao (colunas faltando, ano
      errado, menos linhas que o piso). Tambem nao derruba a rodada, pela mesma razao: um arquivo com
      layout diferente em 1998 nao pode custar as outras quatorze eras. A distincao fica na mensagem,
      que vai para `freshness.ultimo_erro_msg` e para o `Resumo`.

    O que NAO e capturado, e nao deve ser: `InvarianteViolada`, `ResiduoDeFusao`, `LookupError` e o
    resto. Esses sao defeito de codigo, e defeito de codigo para a rodada (a mesma regra de
    `fusao.resolver_todas`).

    O status da `freshness` e LIDO da linha `coleta` que o coletor gravou, em vez de assumido: o TSE
    grava `parcial` em ano sem piso medido, e assumir 'ok' aqui publicaria validacao que nao houve.
    """
    cliente = clientes.para(unidade.fonte)
    try:
        with conn.transaction():
            coleta_id = unidade.coletar(conn, cliente)
            status = conn.execute(
                "select status from coleta where id = %s", (coleta_id,)).fetchone()[0]
            db.atualizar_freshness(conn, unidade.fonte, status=status)
    except FonteIndisponivel as erro:
        motivo = f"fonte fora do ar: {erro}"
    except ValueError as erro:
        motivo = f"corpo recusado: {erro}"
    else:
        return None
    with conn.transaction():
        # `caminho_raw=None` e `status='erro'`: `raw.gravar` recusa 'erro' de proposito (Ruling 63),
        # porque erro significa que nenhum corpo chegou e um Parquet contradiria isso. E a guarda do
        # Ruling 59 ainda vale: este erro nao rebaixa linha `ok` ou `parcial` do mesmo dia.
        db.registrar_coleta(conn, unidade.fonte, unidade.recurso, unidade.url,
                            None, "erro", None, None)
        db.atualizar_freshness(conn, unidade.fonte, status="erro", erro=motivo)
    return f"{unidade.fonte}/{unidade.recurso}: {motivo}"


def executar(
    conn: psycopg.Connection,
    clientes,
    eras: Collection[int] | None = None,
    *,
    unidades: Callable[[int], list[Etapa]] | None = None,
    refazer: bool = False,
) -> Resumo:
    """Coleta as eras pedidas (padrao: `ERAS`), salta o que ja concluiu e sobrevive a fonte fora do ar.

    NAO coleta a etapa base: ela nao pertence a era nenhuma e tem a sua propria funcao
    (`coletar_base`), porque uma rodada que pede `eras=[2018]` nao deve rebaixar nem recoletar o
    cadastro das casas sem pedir.

    `unidades` existe para teste: e o registro, e o padrao e `unidades_da_era`. A orquestracao
    (resiliencia, retomada, estado) e o que esta funcao faz, e e isso que os testes medem com um
    registro pequeno; o registro real e medido declarativamente.

    `refazer` ignora `backfill_estado` e recoleta. A coleta e idempotente por dia (mesma linha
    `coleta`, mesma particao Parquet substituida), entao refazer nao duplica nada.

    `clientes` e um provedor com `para(fonte)`, nao um `Cliente`: ver `Clientes`.
    """
    registro = unidades or unidades_da_era
    resumo = Resumo()
    concluidas, completas, sem_unidade, falhas = [], [], [], []
    saltadas = ok = com_erro = 0
    for era in ERAS if eras is None else list(eras):
        etapas = registro(era)
        if not etapas:
            sem_unidade.append(era)
            continue
        falhas_da_era = 0
        for etapa in etapas:
            if not refazer and _concluida(conn, era, etapa.nome):
                saltadas += 1
                continue
            da_etapa = [m for m in (_rodar_unidade(conn, clientes, u) for u in etapa.unidades)
                        if m is not None]
            ok += len(etapa.unidades) - len(da_etapa)
            com_erro += len(da_etapa)
            falhas_da_era += len(da_etapa)
            falhas += da_etapa
            _gravar_estado(conn, era, etapa.nome, len(etapa.unidades), len(da_etapa))
        concluidas.append(era)
        if falhas_da_era == 0:
            completas.append(era)
    return Resumo(concluidas, completas, sem_unidade, saltadas, ok, com_erro, tuple(falhas))


def coletar_base(conn: psycopg.Connection, clientes, *, refazer: bool = False) -> Resumo:
    """A etapa base, com a mesma resiliencia e a mesma retomada das eras (era 0 em `backfill_estado`)."""
    return executar(conn, clientes, eras=[ERA_DA_BASE],
                    unidades=lambda _: unidades_da_base(), refazer=refazer)


# ------------------------------------------------------------------------------------------------
# A ordem de carga
# ------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Passo:
    """Um carregador, o (fonte, recurso) que ele aceita, e a sua posicao na ordem.

    `companheiro` e o (fonte, recurso) de uma SEGUNDA coleta que o carregador precisa:
    `carregar_camara_mandatos` le a listagem da legislatura E o `legislaturas.csv`, porque a listagem
    nao tem datas e o termo do mandato sai do segundo arquivo.
    """
    loader: Callable
    fonte: str
    aceita: Callable[[str], bool]
    companheiro: tuple[str, str] | None = None

    def casa(self, fonte: str, recurso: str) -> bool:
        return fonte == self.fonte and self.aceita(recurso)


def _prefixo(p: str) -> Callable[[str], bool]:
    return lambda recurso: recurso.startswith(p)


def _igual(nome: str) -> Callable[[str], bool]:
    return lambda recurso: recurso == nome


# A ORDEM, que nao e livre. Cada aresta abaixo tem a medicao que a obriga:
#
# - mandato antes de voto e antes de presenca: a pos-condicao das duas distingue "nao e deputado" de
#   "ainda nao temos o dado", e sem o mandato da legislatura que cobre o ano ela falha alto, de
#   proposito. Ano anterior a 2023 precisa da legislatura 56.
# - proposicao antes de autor e antes de tema: ordem errada levanta quando nada foi gravado e houve
#   descarte por pai ausente (Ruling 105).
# - evento antes de presenca: mesma regra.
# - pessoa antes de tudo: `carregar_camara_deputados` e `carregar_senado_senadores` criam as linhas
#   `pessoa` que mandato, voto e presenca referenciam.
# - votacao antes de voto e de orientacao: o voto aponta para a votacao.
# - bloco antes de orientacao: bancada de bloco que nao casa com recurso nem com a lista de "sem
#   composicao" FALHA ALTO na carga de orientacoes.
# - mandato do Senado antes do exercicio: os dois saem do MESMO corpo (`mandatos_{codigo}`), e o
#   exercicio sem mandato carregado falha alto, nomeado. E o unico recurso que casa com dois passos.
ORDEM_DE_CARGA: tuple[Passo, ...] = (
    Passo(load.carregar_camara_deputados, camara.FONTE, _igual(camara.RECURSO)),
    Passo(load.carregar_senado_senadores, senado.FONTE,
          lambda r: r == senado.RECURSO_SENADORES or r.startswith(senado.RECURSO_LEGISLATURA_PREFIXO)),
    Passo(load.carregar_senado_detalhe, senado.FONTE, _prefixo("detalhe_")),
    Passo(load.carregar_tse_candidatos, tse.FONTE, _prefixo("consulta_cand_")),
    Passo(load.carregar_camara_mandatos, camara.FONTE_API, _prefixo("deputados_legislatura_"),
          companheiro=(camara.FONTE, camara.RECURSO_LEGISLATURAS)),
    Passo(load.carregar_senado_mandatos, senado.FONTE, _prefixo("mandatos_")),
    Passo(load.carregar_senado_exercicios, senado.FONTE, _prefixo("mandatos_")),
    Passo(load.carregar_bloco, camara.FONTE_API, _prefixo("bloco_")),
    Passo(load.carregar_camara_votacoes, camara.FONTE, _prefixo("votacoes_")),
    Passo(load.carregar_votos, camara.FONTE, _prefixo("votos_")),
    Passo(load.carregar_orientacoes, camara.FONTE, _prefixo("orientacoes_")),
    Passo(load.carregar_senado_votos, senado.FONTE, _prefixo(senado.RECURSO_VOTACOES_PREFIXO)),
    Passo(load.carregar_eventos, camara.FONTE, _prefixo("eventos_")),
    Passo(load.carregar_presenca, camara.FONTE, _prefixo("presenca_")),
    Passo(load.carregar_proposicoes, camara.FONTE, _prefixo("proposicoes_")),
    Passo(load.carregar_autores, camara.FONTE, _prefixo("autores_")),
    Passo(load.carregar_temas, camara.FONTE, _prefixo("temas_")),
)

# `legislaturas.csv` nao tem passo proprio: ele e carregado COMO COMPANHEIRO de
# `deputados_legislatura_*`, porque `carregar_camara_mandatos` precisa dos dois corpos na mesma
# chamada. Sem esta excecao a carga recusaria o recurso por "nenhum passo de carga".
RECURSOS_SO_DE_COMPANHEIRO = frozenset({(camara.FONTE, camara.RECURSO_LEGISLATURAS)})


@dataclass(frozen=True)
class ResumoDeCarga:
    coletas_carregadas: int = 0
    linhas: dict[str, int] = field(default_factory=dict)
    falhas: tuple[str, ...] = ()


# A coleta mais recente de cada (fonte, recurso) com copia valida. `distinct on` com `dt_coleta desc`
# e o que escolhe a mais recente; recoletar o mesmo recurso em outro dia NAO faz a carga rodar duas
# vezes sobre corpos de dias diferentes.
COLETAS_CARREGAVEIS = (
    "select distinct on (fonte, recurso) id, fonte, recurso from coleta "
    "where status in ('ok', 'parcial') order by fonte, recurso, dt_coleta desc"
)


def carregar_tudo(conn: psycopg.Connection, *, parar_no_erro: bool = True) -> ResumoDeCarga:
    """Transforma o bruto em nucleo, na ordem de `ORDEM_DE_CARGA`. NAO faz chamada de rede.

    Nenhuma rede: os carregadores leem Parquet do disco. O teste prova isso com a fixture
    `bloquear_rede`, e assertando que ela esta armada (sem a assertiva o teste passa sem exercitar
    nada).

    `parar_no_erro` e True por padrao, e e deliberado: `LookupError` e `ValueError` de um carregador
    quase sempre significam ORDEM ERRADA ou pai ausente (Ruling 105), e esconder isso atras de uma
    contagem foi como quatro defeitos desta sessao viveram rodadas inteiras. O operador que precisa
    terminar a carga com um corpo ruim no meio passa `--continuar` no `cli`.
    """
    carregaveis = conn.execute(COLETAS_CARREGAVEIS).fetchall()
    _exigir_todo_recurso_com_passo(carregaveis)
    por_recurso = {(fonte, recurso): cid for cid, fonte, recurso in carregaveis}
    linhas: dict[str, int] = {}
    falhas: list[str] = []
    carregadas = 0
    for passo in ORDEM_DE_CARGA:
        # dentro do passo, por recurso: `votos_2003` antes de `votos_2026`, que e a ordem natural do
        # dado (o nome do recurso termina no ano em quatro digitos, entao a ordem de texto e a cronologica)
        for cid, fonte, recurso in sorted(carregaveis, key=lambda linha: linha[2]):
            if not passo.casa(fonte, recurso):
                continue
            argumentos = [cid]
            if passo.companheiro is not None:
                companheiro = por_recurso.get(passo.companheiro)
                if companheiro is None:
                    falhas.append(
                        f"{passo.loader.__name__} de {fonte}/{recurso}: falta a coleta de "
                        f"{passo.companheiro[0]}/{passo.companheiro[1]}, que este carregador le junto")
                    if parar_no_erro:
                        raise LookupError(falhas[-1])
                    continue
                argumentos.append(companheiro)
            try:
                with conn.transaction():
                    gravadas = passo.loader(conn, *argumentos)
            except (LookupError, ValueError) as erro:
                falhas.append(f"{passo.loader.__name__} de {fonte}/{recurso}: {erro}")
                if parar_no_erro:
                    raise
                continue
            linhas[passo.loader.__name__] = linhas.get(passo.loader.__name__, 0) + gravadas
            carregadas += 1
    return ResumoDeCarga(carregadas, linhas, tuple(falhas))


def _exigir_todo_recurso_com_passo(carregaveis: Iterable[tuple]) -> None:
    """Recurso coletado que nenhum passo conhece e carga que nunca aconteceria, em silencio.

    Falha alto de proposito: a alternativa e um recurso novo (coletor novo sem carregador, nome de
    recurso mudado) ficar no banco com `status = 'ok'` e nunca virar nucleo, e o portal publicar
    menos do que coletou sem ninguem saber.
    """
    orfas = sorted({
        (fonte, recurso) for _, fonte, recurso in carregaveis
        if (fonte, recurso) not in RECURSOS_SO_DE_COMPANHEIRO
        and not any(passo.casa(fonte, recurso) for passo in ORDEM_DE_CARGA)
    })
    if orfas:
        raise LookupError(
            f"{len(orfas)} recurso(s) coletado(s) sem nenhum passo de carga que os conheca: "
            f"{orfas[:5]}. Coletor novo sem carregador, ou nome de recurso mudado")


# ------------------------------------------------------------------------------------------------
# A rodada de identidade, e o reparo que ela precisava para convergir
# ------------------------------------------------------------------------------------------------
class BancoInconsistente(RuntimeError):
    """O banco viola a invariante de atribuicao ANTES de a rodada comecar.

    E diferente de `identidade.InvarianteViolada`, que e a pos-condicao reprovando uma transacao que
    a rodada acabou de fazer. Esta diz que o estado ja estava quebrado, e por isso a rodada nao vai
    convergir repetindo: medido, uma linha ruim plantada de fora do modulo fez as rodadas 1, 2 e 3
    abortarem todas, sem convergir, e UMA linha bloqueia a rodada dos 648.
    """


def reparar_identidade(conn: psycopg.Connection) -> int:
    """Repara o ramo da invariante que TEM reparo seguro. Devolve quantas ligacoes foram liberadas.

    A invariante do Ruling 84 tem dois ramos, e so um deles tem reparo que nao e julgamento:

    1. LIGACAO PUBLICADA SEM DECISAO ATIVA: o portal mostra atribuicao sem prova. O reparo seguro e
       tirar a publicacao (`pessoa_id = null`), que e exatamente o que o rebaixamento do Ruling 78 ja
       faz quando a evidencia morre, pela mesma constante (`LIBERAR_LIGACAO_REBAIXADA`). Nada e
       perdido: se a pessoa certa for aquela, a proxima rodada religa COM evidencia.
    2. DECISAO ATIVA SEM A LIGACAO CORRESPONDENTE: a decisao diz uma pessoa e a ligacao diz outra (ou
       ninguem). Aqui nao existe reparo por calculo. Escolher qual das duas vale e julgamento de
       MERITO, e este modulo nao o faz: a funcao RECUSA, nomeia as linhas, e para.

    O ramo 2 e conferido PRIMEIRO, para nunca fazer meio reparo e deixar o banco em terceiro estado.

    O que esta funcao NAO faz: tocar decisao humana. Ela so apaga `candidatura.pessoa_id`, e nunca
    escreve nem apaga linha de `identidade_decisao`. Ligacao de decisao humana tem decisao `ativa`
    por construcao, entao o ramo 1 nunca a alcanca.
    """
    merito = identidade.decisoes_sem_ligacao(conn)
    if merito:
        detalhe = "; ".join(
            f"candidatura {cid}: decisao da pessoa {da_decisao}, ligacao em {da_ligacao}"
            for cid, da_decisao, da_ligacao in merito[:20])
        raise BancoInconsistente(
            f"{len(merito)} decisao(oes) ativa(s) sem a ligacao correspondente, e isso nao tem "
            f"reparo por calculo: escolher se vale a decisao ou a ligacao e julgamento de merito, de "
            f"gente. Nenhum reparo foi feito. Linhas (ate 20): {detalhe}")
    sem_prova = identidade.ligacoes_sem_decisao_ativa(conn)
    with conn.transaction():
        for candidatura_id, pessoa_id in sem_prova:
            conn.execute(identidade.LIBERAR_LIGACAO_REBAIXADA, (candidatura_id, pessoa_id))
    return len(sem_prova)


def rodar_identidade(
    conn: psycopg.Connection,
    sistema: str,
    ano_tse: int,
    *,
    escopo: Collection[str] | None = None,
    reparar: bool = False,
) -> identidade.Resumo:
    """Resolve a identidade de um sistema contra um ano do TSE, com pre-condicao e uma retentativa.

    DUAS coisas que `identidade.resolver` nao faz e que uma rodada precisa:

    1. PRE-CONDICAO. `resolver` e fail-closed e nao tem caminho de reparo: estado ja quebrado faz a
       pos-condicao abortar toda rodada, sem convergir, e a mensagem fala da transacao, nao do estado
       anterior. Aqui o banco e diagnosticado ANTES, com as duas consultas que o modulo exporta, e a
       rodada recusa nomeando as linhas e o comando do reparo, em vez de abortar tres vezes seguidas.
    2. A RETENTATIVA UNICA. O docstring de `InvarianteViolada` diz: repetir uma vez (pode ser corrida
       perdida com a tela de revisao); se a segunda levantar, e defeito de codigo e precisa de gente.
       Isso estava escrito e nenhum chamador existia para obedecer.

    `aprovar`/`resolver` tem ordem de lock inversa e o Postgres pode abortar um lado com
    `deadlock detected`. E falha segura e o chamador deve repetir, entao `deadlock_detected` entra na
    mesma retentativa.
    """
    if reparar:
        reparar_identidade(conn)
    _exigir_banco_consistente(conn)
    try:
        return identidade.resolver(conn, sistema, ano_tse, escopo=escopo)
    except (identidade.InvarianteViolada, psycopg.errors.DeadlockDetected):
        # exatamente UMA vez: se passar era corrida, se levantar de novo e defeito e sobe
        return identidade.resolver(conn, sistema, ano_tse, escopo=escopo)


def _exigir_banco_consistente(conn) -> None:
    sem_prova = identidade.ligacoes_sem_decisao_ativa(conn)
    merito = identidade.decisoes_sem_ligacao(conn)
    if not sem_prova and not merito:
        return
    raise BancoInconsistente(
        f"a invariante de atribuicao esta violada ANTES desta rodada: {len(sem_prova)} ligacao(oes) "
        f"publicada(s) sem decisao ativa {[c for c, _ in sem_prova[:10]]} e {len(merito)} decisao(oes) "
        f"ativa(s) sem a ligacao {[c for c, _, _ in merito[:10]]}. A rodada NAO vai convergir "
        f"repetindo, porque ela nao tem transicao que repare estado anterior a ela. Rode com "
        f"`--reparar` (libera a ligacao sem prova) ou `cli identity --diagnostico` para ver as linhas. "
        f"O segundo numero, se nao for zero, exige gente: nao tem reparo por calculo")


# ------------------------------------------------------------------------------------------------
# Fusao: a rodada, e o numero que ninguem mediu em dez tarefas
# ------------------------------------------------------------------------------------------------
def rodar_fusao(conn: psycopg.Connection) -> fusao.Resumo:
    """Funde as pessoas que o `cpf_hash` do TSE prova serem a mesma, e CONTA as recusas.

    So existe para dar um chamador a `fusao.resolver_todas`: nada em `src/` a chamava, e e por isso
    que "quantas fusoes a base real produziria" nunca foi medido em dez tarefas (Ruling 108).

    A recusa NAO e persistida: ela vive no `Resumo` que esta funcao devolve e morre com o processo.
    O `cli` a imprime inteira, que e o que existe hoje; uma tabela de recusa e trabalho de outra tarefa.
    """
    return fusao.resolver_todas(conn)
