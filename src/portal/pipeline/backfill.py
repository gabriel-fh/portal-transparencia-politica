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
   A fronteira captura `Exception`, nao uma lista de classes (Ruling 112): ver `_rodar_unidade`.

2. RETOMADA. `backfill_estado` guarda o par (era, etapa). Etapa com `concluida_em` preenchido e
   saltada QUANDO TODA UNIDADE DELA JA TEM COPIA VALIDA; se o conjunto de unidades cresceu desde a
   ultima rodada, a etapa roda de novo so para o que falta (Ruling 113, ver `_sem_copia_valida`).
   Etapa que teve unidade falhando fica com `concluida_em` nulo e e tentada de novo. Ver a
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
from datetime import date
from functools import partial

import polars as pl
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
    # quantas das `unidades_com_erro` foram `FonteIndisponivel`, que e a condicao ESPERADA
    erros_de_fonte: int = 0

    @property
    def erros_que_nao_sao_da_fonte(self) -> int:
        """Falhas que NAO sao fonte fora do ar: corpo que chegou inteiro e nao presta, ou bug nosso.

        E este numero, e nao `unidades_com_erro`, que decide o codigo de saida da rodada (Ruling 112).
        Fonte fora do ar e condicao esperada e a `freshness` ja a publica, entao ela nao reprova a
        rodada; qualquer outra classe reprova, porque ai o operador precisa saber sem ler o log
        inteiro. "Fonte indisponivel nao falha a rodada" sempre significou que ela nao ABORTA o resto,
        nunca que todo o resto vira silencio.
        """
        return self.unidades_com_erro - self.erros_de_fonte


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
            # Tarefa 13: os dois recursos de orgao e lideranca que NAO dependem de nada do banco
            Unidade(camara.FONTE_API, camara.RECURSO_ORGAOS, camara.URL_ORGAOS, camara.coletar_orgaos),
            Unidade(senado.FONTE, senado.RECURSO_LIDERANCAS, f"{senado.BASE}/composicao/lideranca",
                    senado.coletar_liderancas),
        ]),
        Etapa("camara_legislaturas", [
            Unidade(camara.FONTE_API, camara.recurso_deputados_legislatura(legislatura),
                    camara.URL_DEPUTADOS_API,
                    partial(_coletar_legislatura, legislatura=legislatura))
            for legislatura in LEGISLATURAS_MEDIDAS
        ]),
        # Etapa PROPRIA, e nao junto da listagem, por causa do custo da retomada: medido em
        # 2026-11-06, `/legislaturas/{n}/lideres` e paginado (50 paginas na 56) e responde 504 na
        # maioria das tentativas, inclusive na primeira pagina. Na mesma etapa da listagem, cada
        # rodada recoletaria o cadastro por causa de um 504 da lideranca.
        Etapa("camara_por_legislatura", [
            unidade
            for legislatura in LEGISLATURAS_MEDIDAS
            for unidade in _unidades_da_legislatura_medida(legislatura)
        ]),
        # uma unidade por bloco, nao uma por `coletar_blocos`: o 504 de um bloco nao pode levar os
        # outros, e cada bloco tem a sua propria linha `coleta` e o seu proprio `erro`
        Etapa("blocos", [
            Unidade(camara.FONTE_API, camara.recurso_bloco(id_bloco),
                    f"{camara.URL_BLOCOS}/{id_bloco}", partial(_coletar_bloco, id_bloco=id_bloco))
            for id_bloco in sorted(camara.BLOCOS_COM_RECURSO)
        ]),
    ]


def _unidades_da_legislatura_medida(legislatura: int) -> list[Unidade]:
    """Lideranca de bancada e composicao de orgao de UMA legislatura medida (Tarefa 13).

    So para legislatura de `LEGISLATURAS_MEDIDAS`: `camara.exigir_legislatura_medida` recusa as outras
    com `ValueError` antes da rede (Ruling 135), e uma unidade que nao pode existir gravaria `erro`
    dizendo que a fonte caiu quando a fonte nunca foi chamada. Mesma decisao de
    `unidades_anuais_da_camara` para ano fora da janela.
    """
    return [
        Unidade(camara.FONTE_API, camara.recurso_lideres(legislatura),
                camara.URL_LIDERES.format(legislatura=legislatura),
                partial(_coletar_lideres, legislatura=legislatura)),
        Unidade(camara.FONTE, camara.recurso_orgaos_deputados(legislatura),
                camara.URL_ORGAOS_DEPUTADOS.format(legislatura=legislatura),
                partial(_coletar_orgaos_deputados, legislatura=legislatura)),
    ]


def unidades_dependentes(conn: psycopg.Connection) -> list[Etapa]:
    """Os recursos POR PARLAMENTAR, cujos nomes so existem depois da CARGA.

    `mandatos_{codigo}` e `detalhe_{codigo}` precisam do `CodigoParlamentar`, e o codigo so esta no
    banco depois de `carregar_senado_senadores`. Logo o ciclo e coletar, carregar, COLETAR DE NOVO, e
    `executar` sozinho nao o expressa: ele percorre um registro fixo.

    POR QUE ISSO IMPORTA, medido na base real de 2026: sem `detalhe_{codigo}` nenhum dos 81 senadores
    tem data de nascimento, e sem data de nascimento `identity.casar` nunca devolve ACEITE (o aceite
    automatico exige data confirmada nas duas bases). Sem aceite nao ha decisao `ativa` do lado do
    Senado, e sem ela nenhum `cpf_hash` e provado por duas pessoas distintas: a fusao da Tarefa 8b
    propoe ZERO candidatas, nao porque o algoritmo erre, mas porque a entrada nao foi coletada.

    A TAREFA 13 TROUXE TRES RECURSOS POR PESSOA, e e aqui que eles vivem pela mesma razao (Ruling
    136): `filiacoes_{codigo}` e `comissoes_{codigo}` por senador, e `historico_{id}` por deputado,
    cada um com a sua PROPRIA linha de `coleta`. Uma coleta so para centenas de respostas deixaria a
    retomada sem granularidade e o `freshness` sem saber o que falta.

    O recorte dos deputados e `mandato` de `deputado_federal` nas `LEGISLATURAS_MEDIDAS`, nao os 7889
    do cadastro historico: a legislatura 55 para tras nao foi medida, e `/historico` de deputado do
    seculo passado seria coleta que nenhuma pos-condicao deste projeto confere. Medido em 2026-11-06:
    648 deputados na legislatura 57 e 613 na 56, e os 648 somam 6867 linhas de historico.
    """
    codigos = [linha[0] for linha in conn.execute(
        "select id_externo from pessoa_identificador where sistema = 'senado' order by id_externo")]
    deputados = [linha[0] for linha in conn.execute(
        "select distinct i.id_externo from mandato m "
        "join pessoa_identificador i on i.pessoa_id = m.pessoa_id "
        "where i.sistema = 'camara' and m.cargo = 'deputado_federal' "
        "and m.legislatura = any(%s) order by i.id_externo",
        (list(LEGISLATURAS_MEDIDAS),))]
    etapas = []
    if codigos:
        etapas.append(Etapa("senado_por_parlamentar", [
            unidade
            for codigo in codigos
            for unidade in (
                Unidade(senado.FONTE, f"mandatos_{codigo}",
                        f"{senado.BASE}/senador/{codigo}/mandatos",
                        partial(_coletar_mandatos, codigo=codigo)),
                Unidade(senado.FONTE, f"detalhe_{codigo}", f"{senado.BASE}/senador/{codigo}",
                        partial(_coletar_detalhe, codigo=codigo)),
                Unidade(senado.FONTE, senado._recurso_filiacoes(codigo),
                        f"{senado.BASE}/senador/{codigo}/filiacoes",
                        partial(_coletar_filiacoes, codigo=codigo)),
                Unidade(senado.FONTE, senado._recurso_comissoes(codigo),
                        f"{senado.BASE}/senador/{codigo}/comissoes",
                        partial(_coletar_comissoes, codigo=codigo)),
            )
        ]))
    if deputados:
        # etapa propria: a lista de deputados cresce por outro caminho (a listagem da legislatura) e
        # o custo dela e de centenas de requisicoes, entao a retomada dela nao pode depender do Senado
        etapas.append(Etapa("camara_por_deputado", [
            Unidade(camara.FONTE_API, camara.recurso_historico(id_deputado),
                    camara.URL_HISTORICO.format(id=id_deputado),
                    partial(_coletar_historico, id_deputado=id_deputado))
            for id_deputado in deputados
        ]))
    return etapas


def _coletar_mandatos(conn, cliente, *, codigo: str) -> int:
    return senado.coletar_mandatos(conn, cliente, codigo)


def _coletar_detalhe(conn, cliente, *, codigo: str) -> int:
    return senado.coletar_detalhe(conn, cliente, codigo)


def _coletar_filiacoes(conn, cliente, *, codigo: str) -> int:
    return senado.coletar_filiacoes(conn, cliente, codigo)


def _coletar_comissoes(conn, cliente, *, codigo: str) -> int:
    return senado.coletar_comissoes(conn, cliente, codigo)


def _coletar_historico(conn, cliente, *, id_deputado: str) -> int:
    return camara.coletar_historico(conn, cliente, id_deputado)


def _coletar_lideres(conn, cliente, *, legislatura: int) -> int:
    return camara.coletar_lideres(conn, cliente, legislatura)


def _coletar_orgaos_deputados(conn, cliente, *, legislatura: int) -> int:
    return camara.coletar_orgaos_deputados(conn, cliente, legislatura)


def unidades_de_legislatura(legislaturas: Collection[int]) -> list[Etapa]:
    """A listagem de deputados de legislaturas pedidas a mao, para fechar a lacuna do Ruling 110.

    A etapa base traz so `LEGISLATURAS_MEDIDAS`, que sao as duas que alguem mediu. Era anterior a
    2019 precisa das anteriores, e o piso delas NAO foi medido: `coletar_deputados_legislatura` usa
    `MINIMO_DEPUTADOS_LEGISLATURA_PRODUCAO` (480 linhas, abaixo das 513 cadeiras), e legislatura
    antiga com menos cadeiras pode cair abaixo dele e ser recusada como corpo implausivel. Se isso
    acontecer, a recusa aparece no `freshness` com o motivo, e o piso e que precisa de medicao: nao
    baixe o piso sem medir, porque ele e o que distingue corpo truncado de legislatura pequena.
    """
    return [Etapa(f"camara_legislatura_{n}", [
        Unidade(camara.FONTE_API, camara.recurso_deputados_legislatura(n),
                camara.URL_DEPUTADOS_API, partial(_coletar_legislatura, legislatura=n)),
        # a lideranca e a composicao de orgao da legislatura entram SO quando ela e medida: fora
        # disso `camara.exigir_legislatura_medida` recusaria antes da rede e a unidade gravaria um
        # `erro` que nao e erro de fonte. A listagem de deputados continua valendo para qualquer n,
        # porque e ela que o Ruling 110 manda o operador coletar para fechar a lacuna de mandato.
        *(_unidades_da_legislatura_medida(n) if n in LEGISLATURAS_MEDIDAS else []),
    ]) for n in sorted(set(legislaturas))]


def unidades_de_votacao_do_senado(inicio: date, fim: date) -> list[Etapa]:
    """A janela de votacoes do Senado, que porta nenhuma do entrypoint alcancava (achado 8).

    `ORDEM_DE_CARGA` tem passo para este recurso desde a Tarefa 9 e `senado.coletar_votacoes` tem
    teste proprio, e ainda assim nenhum registro de unidades o produzia: medido na base real, a
    tabela `votacao` tem 17549 linhas da Camara e NENHUMA do Senado, e `senado_api` tem zero
    `votacoes_*`. Fonte implementada e inalcancavel pelo `cli` e exatamente o que o Ruling 108 diz
    que o `cli` existe para acabar.

    A janela e conferida AQUI, antes de existir unidade, pela mesma razao que ano sem eleicao nao
    recebe unidade do TSE: `coletar_votacoes` recusaria com `ValueError` antes da rede, e
    `_rodar_unidade` gravaria isso como `erro` da fonte, que e erro que nao e erro de fonte. A regra
    tem uma definicao so, em `senado.exigir_janela_de_votacao`.

    O nome da etapa inclui a janela, porque o conjunto de unidades dela E a janela: duas janelas
    diferentes sao duas etapas, e a retomada de uma nao salta a outra.
    """
    senado.exigir_janela_de_votacao(inicio, fim)
    return [Etapa(f"senado_votacoes_{inicio:%Y%m%d}_{fim:%Y%m%d}", [
        Unidade(senado.FONTE, senado.recurso_votacoes(inicio, fim), f"{senado.BASE}/votacao",
                partial(_coletar_votacoes_do_senado, inicio=inicio, fim=fim)),
    ])]


def unidades_de_legislatura_do_senado(legislaturas: Collection[int]) -> list[Etapa]:
    """A listagem de quem teve mandato na legislatura do Senado, em exercicio ou nao (achado 8).

    E o que cadastra o EX-SENADOR QUE VOTOU (Ruling 95): `carregar_senado_senadores` aceita esta
    coleta e so cria pessoa para codigo que ainda nao tem identificador 'senado'. Medido na fonte, a
    legislatura 57 contem os 10 codigos que votaram em 2025 e nao estao na lista em exercicio. Sem
    esta porta, a votacao do Senado traz voto de quem nao tem pessoa no banco.
    """
    return [Etapa(f"senado_legislatura_{n}", [
        Unidade(senado.FONTE, senado.recurso_senadores_legislatura(n),
                f"{senado.BASE}/senador/lista/legislatura/{n}",
                partial(_coletar_senadores_legislatura, legislatura=n)),
    ]) for n in sorted(set(legislaturas))]


def _coletar_votacoes_do_senado(conn, cliente, *, inicio: date, fim: date) -> int:
    return senado.coletar_votacoes(conn, cliente, inicio, fim)


def _coletar_senadores_legislatura(conn, cliente, *, legislatura: int) -> int:
    return senado.coletar_senadores_legislatura(conn, cliente, legislatura)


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

    `tentada_em` NAO entra na lista de colunas, e isso e o conserto do achado 10: a 026 declara
    `default clock_timestamp()` e explica por que nao e `now()`, e esta funcao passava o valor
    explicitamente, entao o default era inalcancavel e a declaracao da migracao nao valia nada.
    Agora o banco carimba. `excluded.tentada_em` no update e o valor que o default acabou de produzir
    para a linha proposta, entao a recarimbada continua acontecendo.

    `unidades` e QUANTAS UNIDADES A ETAPA TEM, e nao quantas foram tentadas nesta tentativa, que e o
    que o comentario da coluna na 026 promete e o que o relatorio do `freshness` publica. Com a
    retomada por unidade (Ruling 113) as duas coisas deixaram de coincidir: etapa concluida com uma
    unidade nova pendente roda SO a nova, e gravar o tamanho da tentativa fazia o relatorio dizer "a
    etapa tem 1 unidade e 1 falhou" numa etapa de tres (medido, achado novo 4). `falhas` continua
    sendo da ultima tentativa, como a 026 tambem diz: as duas juntas se leem "a etapa tem N unidades
    e M falharam na ultima vez que ela rodou".
    """
    with conn.transaction():
        conn.execute(
            "insert into backfill_estado (era, etapa, concluida_em, unidades, falhas) "
            "values (%s, %s, case when %s = 0 then clock_timestamp() end, %s, %s) "
            "on conflict (era, etapa) do update set "
            "concluida_em = excluded.concluida_em, unidades = excluded.unidades, "
            "falhas = excluded.falhas, tentada_em = excluded.tentada_em",
            (era, etapa, falhas, unidades, falhas))


# Achado 10: as colunas `unidades` e `falhas` da 026 existem, pelo comentario da propria migracao,
# "para o relatorio do `freshness` dizer 'a etapa parou com 1 de 9 fontes fora' sem reler `coleta`".
# O relatorio nunca as leu: a unica leitura da tabela em `src/` era o `concluida_em` de `_concluida`.
# Este e o leitor, e e o complemento natural da lacuna acionavel: ela diz o que falta no NUCLEO, e
# isto diz em que ponto da COLETA a rodada parou.
ETAPAS_PARADAS = (
    "select era, etapa, unidades, falhas, tentada_em from backfill_estado "
    "where concluida_em is null order by era, etapa"
)


def etapas_paradas(conn: psycopg.Connection) -> list[tuple]:
    """(era, etapa, unidades, falhas, tentada_em) de cada etapa que NAO concluiu.

    Etapa sem `concluida_em` e etapa que teve unidade falhando, ou que foi interrompida no meio. As
    duas significam a mesma coisa para quem opera: a proxima rodada vai tentar esta etapa de novo, e
    ate la o que ela traria nao esta no banco.
    """
    return conn.execute(ETAPAS_PARADAS).fetchall()


@dataclass(frozen=True)
class Falha:
    """A falha de uma unidade: a classe da excecao, a mensagem, e se ela e da FONTE.

    `da_fonte` existe porque as duas naturezas significam a mesma coisa para o banco (nenhuma copia
    valida deste recurso existe hoje) e coisas diferentes para quem le e para o codigo de saida.
    """
    fonte: str
    recurso: str
    classe: str
    da_fonte: bool
    motivo: str

    def __str__(self) -> str:
        return f"{self.fonte}/{self.recurso}: {self.motivo}"


def _classificar(unidade: Unidade, erro: BaseException) -> Falha:
    """Classifica a excecao de uma unidade, SEMPRE carregando o nome da classe para a mensagem.

    O nome da classe e o que torna a captura larga segura: sem ele o operador nao distingue corpo
    ruim de bug nosso sem abrir traceback, e e justamente por isso que a lista de `except` foi
    abolida (Ruling 112). `BadZipFile` e `ShapeError` aparecem na mensagem com esse nome.
    """
    classe = type(erro).__name__
    if isinstance(erro, FonteIndisponivel):
        rotulo, da_fonte = "fonte fora do ar", True
    elif isinstance(erro, ValueError):
        rotulo, da_fonte = "corpo recusado pela validacao", False
    else:
        rotulo, da_fonte = "corpo ilegivel ou defeito de codigo", False
    return Falha(unidade.fonte, unidade.recurso, classe, da_fonte, f"{rotulo} ({classe}): {erro}")


def _rodar_unidade(conn, clientes, unidade: Unidade) -> Falha | None:
    """Roda uma unidade. Devolve None em sucesso, ou a `Falha`, com a classe da excecao dentro.

    A FRONTEIRA CAPTURA `Exception`, e a lista de classes foi ABOLIDA (Ruling 112). Enumerar classes
    de excecao de biblioteca de terceiros e aposta que se perde a cada versao nova, e esta tarefa a
    perdeu tres vezes: `InvalidOperationError` nao e `ValueError` (achado da rodada 1), e nem
    `zipfile.BadZipFile` nem nenhuma excecao do polars e `ValueError` (medido em polars 2.1.0:
    `ShapeError`, `ComputeError`, `SchemaError` e `ColumnNotFoundError` descem direto de
    `PolarsError(Exception)`). Com a lista, um zip truncado de uma era custava as outras dezoito,
    sem deixar linha de `coleta` nem de `freshness`: nada do que a tarefa existe para produzir.

    `KeyboardInterrupt` e `SystemExit` NAO sao `Exception` e seguem subindo, que e o que se quer.

    O preco da captura larga, declarado: um defeito NOSSO num coletor fica registrado como `erro`
    daquela fonte em vez de derrubar a rodada. Ele e pago em dois lugares: o nome da classe vai para
    a mensagem (`ShapeError` nao se confunde com `FonteIndisponivel`), e so `FonteIndisponivel` deixa
    a rodada sair com codigo 0 (ver `Resumo.erros_que_nao_sao_da_fonte`).

    ONDE A CLASSE E A MENSAGEM FICAM (Ruling 115): em `coleta.erro_classe` e `coleta.erro_msg`, por
    (fonte, recurso, dia), que e a granularidade em que o backfill falha; em
    `freshness.ultimo_erro_msg` da fonte, que responde a outra pergunta ("esta caindo agora?"); e em
    `Resumo.falhas`, uma linha por unidade, que o `cli` imprime e que morre com o processo. As duas
    colunas novas tem leitor na mesma rodada em que nasceram (`db.falhas_por_recurso`, impressa por
    `cli freshness`), porque coluna sem leitor e o achado 10 desta mesma revisao.

    O status da `freshness` e LIDO da linha `coleta` em vez de assumido, e o que isso compra e MENOS
    do que ja se afirmou aqui: `db.atualizar_freshness` trata `'ok'` e `'parcial'` de forma IDENTICA
    (as duas movem `ultima_coleta_ok`, e a tabela da migracao 001 nao tem coluna de status), entao
    ler nao publica nada diferente de assumir `'ok'`. A distincao entre copia validada pelo piso e
    copia de ano sem piso vive em `coleta.status`, e so la. A leitura fica porque e de graca e porque
    o dia em que a `freshness` guardar o status (decisao da Tarefa 12, com a tela na mao) ela passa a
    valer; ela nao esta aqui impedindo "publicar validacao que nao houve", porque nao ha o que
    impedir.
    """
    cliente = clientes.para(unidade.fonte)
    try:
        with conn.transaction():
            coleta_id = unidade.coletar(conn, cliente)
            status = conn.execute(
                "select status from coleta where id = %s", (coleta_id,)).fetchone()[0]
            db.atualizar_freshness(conn, unidade.fonte, status=status)
    except Exception as erro:
        falha = _classificar(unidade, erro)
    else:
        return None
    with conn.transaction():
        # `caminho_raw=None` e `status='erro'`: `raw.gravar` recusa 'erro' de proposito (Ruling 63),
        # porque erro significa que nenhum corpo chegou e um Parquet contradiria isso. E a guarda do
        # Ruling 59 ainda vale: este erro nao rebaixa linha `ok` ou `parcial` do mesmo dia.
        db.registrar_coleta(conn, unidade.fonte, unidade.recurso, unidade.url,
                            None, "erro", None, None,
                            erro_classe=falha.classe, erro_msg=falha.motivo)
        db.atualizar_freshness(conn, unidade.fonte, status="erro", erro=falha.motivo)
    return falha


def _sem_copia_valida(conn, unidades: list[Unidade]) -> list[Unidade]:
    """As unidades da etapa que NAO tem copia valida no banco hoje.

    Ruling 113: `concluida_em` marca a ETAPA, e o conjunto de unidades de tres etapas NAO e fixo.
    `senado_por_parlamentar` deriva os codigos de `pessoa_identificador` em tempo de execucao, e
    `blocos` e `camara_legislaturas` saem de constantes que uma tarefa futura pode crescer. Com a
    retomada por etapa sozinha, "concluida" queria dizer "concluida para as unidades que existiam
    naquele dia": senador novo no banco nunca mais era coletado, EM SILENCIO, e a propria `Lacuna`
    que o `freshness` publica mandava rodar `collect --dependentes`, que a retomada saltava. Medido
    na revisao: o conselho impresso dava `ok = 0, saltadas = 1` e a lacuna persistia; so `--refazer`
    coletava, isto e o operador tinha de pedir "refaz tudo" para obter "faz o que falta".

    Entao a etapa concluida nao e mais saltada as cegas: a retomada passa a ser POR UNIDADE, que e o
    que o dado pede. Uma consulta por etapa concluida, e a etapa inteira volta a ser saltada quando
    nada falta, que e o caso normal.

    "Copia valida" e a mesma definicao de `COLETAS_CARREGAVEIS`: `status in ('ok', 'parcial')` com
    `caminho_raw` nao nulo. Linha de `erro` nao conta, e e por isso que uma unidade que falhou
    continua pendente mesmo se a etapa tiver sido marcada concluida por outro caminho.
    """
    if not unidades:
        return []
    fontes = sorted({u.fonte for u in unidades})
    tem = {
        (fonte, recurso) for fonte, recurso in conn.execute(
            "select distinct fonte, recurso from coleta where fonte = any(%s) "
            "and status in ('ok', 'parcial') and caminho_raw is not null", (fontes,))
    }
    return [u for u in unidades if (u.fonte, u.recurso) not in tem]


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
    `coleta`, mesma particao Parquet substituida), entao refazer nao duplica nada. Ele NAO e mais a
    unica forma de coletar unidade nova numa etapa concluida: ver `_sem_copia_valida`.

    `clientes` e um provedor com `para(fonte)`, nao um `Cliente`: ver `Clientes`.
    """
    registro = unidades or unidades_da_era
    concluidas, completas, sem_unidade, falhas = [], [], [], []
    saltadas = ok = com_erro = de_fonte = 0
    for era in ERAS if eras is None else list(eras):
        etapas = registro(era)
        if not etapas:
            sem_unidade.append(era)
            continue
        falhas_da_era = 0
        for etapa in etapas:
            a_rodar = list(etapa.unidades)
            if not refazer and _concluida(conn, era, etapa.nome):
                # etapa concluida salta SO o que ja tem copia valida: ver `_sem_copia_valida`
                a_rodar = _sem_copia_valida(conn, etapa.unidades)
                if not a_rodar:
                    saltadas += 1
                    continue
            da_etapa = [f for f in (_rodar_unidade(conn, clientes, u) for u in a_rodar)
                        if f is not None]
            ok += len(a_rodar) - len(da_etapa)
            com_erro += len(da_etapa)
            de_fonte += sum(1 for f in da_etapa if f.da_fonte)
            falhas_da_era += len(da_etapa)
            falhas += [str(f) for f in da_etapa]
            # `len(etapa.unidades)` e nao `len(a_rodar)`: a coluna significa o TAMANHO DA ETAPA, que
            # e o que a 026 promete e o que o relatorio publica (achado novo 4)
            _gravar_estado(conn, era, etapa.nome, len(etapa.unidades), len(da_etapa))
        concluidas.append(era)
        if falhas_da_era == 0:
            completas.append(era)
    return Resumo(concluidas, completas, sem_unidade, saltadas, ok, com_erro,
                  tuple(falhas), de_fonte)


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
    # Tarefa 13. As arestas novas:
    # - `/orgaos` antes da composicao: e o unico recurso da Camara com o TIPO do orgao, e o upsert da
    #   composicao preserva o tipo por `coalesce` em vez de apaga-lo (59 dos 215 orgaos do CSV nao
    #   estao em `/orgaos`, entao a ordem inversa tambem carrega, so sem tipo em 156 deles).
    # - pessoa antes de tudo aqui: composicao e filiacao resolvem a pessoa por
    #   `pessoa_identificador` e falham alto, nomeadas, quando ela nao esta carregada.
    Passo(load.carregar_orgaos, camara.FONTE_API, _igual(camara.RECURSO_ORGAOS)),
    Passo(load.carregar_orgaos_deputados, camara.FONTE,
          _prefixo(camara.RECURSO_ORGAOS_DEPUTADOS_PREFIXO)),
    Passo(load.carregar_lideres, camara.FONTE_API, _prefixo(camara.RECURSO_LIDERES_PREFIXO)),
    Passo(load.carregar_comissoes, senado.FONTE, _prefixo(senado.RECURSO_COMISSOES_PREFIXO)),
    Passo(load.carregar_liderancas, senado.FONTE, _igual(senado.RECURSO_LIDERANCAS)),
    # `carregar_filiacoes` casa com DOIS (fonte, recurso), e `Passo` tem uma fonte so: duas entradas
    # para a mesma funcao, que e o unico caso do projeto em que isso acontece. A alternativa seria
    # `Passo` com lista de fontes, e ela mudaria a classe por causa de um caso.
    Passo(load.carregar_filiacoes, senado.FONTE, _prefixo(senado.RECURSO_FILIACOES_PREFIXO)),
    Passo(load.carregar_filiacoes, camara.FONTE_API, _prefixo(camara.RECURSO_HISTORICO_PREFIXO)),
)

# `legislaturas.csv` nao tem passo proprio: ele e carregado COMO COMPANHEIRO de
# `deputados_legislatura_*`, porque `carregar_camara_mandatos` precisa dos dois corpos na mesma
# chamada. Sem esta excecao a carga recusaria o recurso por "nenhum passo de carga".
RECURSOS_SO_DE_COMPANHEIRO = frozenset({(camara.FONTE, camara.RECURSO_LEGISLATURAS)})


# Ruling 110: o corte de legislatura e DECLARACAO NO CODIGO, nao nota de relatorio.
#
# `votos_{ano}` e `presenca_{ano}` tem pos-condicao que exige mandato de deputado ativo na data, e ela
# esta certa em falhar alto: e ela que distingue "nao e deputado" de "ainda nao temos o dado". O que
# estava errado era o CAMINHO ate a mensagem. Medido com a base so das legislaturas 56 e 57:
# `votos_2018` reprovava 45568 votos e `presenca_2018` achava 1515 eventos em datas que nenhuma
# legislatura carregada cobre, e o operador descobria o que faltava lendo 45568 linhas de erro.
# Agora a carga confere ANTES e diz qual legislatura falta e como obte-la.
RECURSOS_QUE_EXIGEM_MANDATO = ("votos_", "presenca_")

# A pergunta por LEGISLATURA: existe mandato de deputado cobrindo a janela inteira que ela ocupa
# dentro do ano? Uma consulta por legislatura, que e o que a mensagem de erro sempre afirmou.
MANDATO_DE_DEPUTADO_COBRINDO = (
    "select count(*) from mandato where cargo = 'deputado_federal' "
    "and inicio <= %s and coalesce(fim, date '9999-12-31') >= %s"
)

# Usada SO quando o `legislaturas.csv` nao foi coletado: sem ele nao da para nomear legislatura
# nenhuma, e a unica pergunta possivel e a fraca ("existe mandato de deputado tocando um dia do ano").
MANDATO_DE_DEPUTADO_NO_ANO = (
    "select count(*) from mandato where cargo = 'deputado_federal' "
    "and inicio <= make_date(%s, 12, 31) and coalesce(fim, date '9999-12-31') >= make_date(%s, 1, 1)"
)


def _janelas_de_legislatura(conn: psycopg.Connection) -> list[tuple[int, date, date]]:
    """(legislatura, inicio, fim) de cada legislatura do `legislaturas.csv` coletado.

    Lido da fonte e nao calculado de proposito. A aritmetica (legislatura 57 comeca em 2023, uma a
    cada quatro anos) daria o numero certo para o periodo recente e seria uma regra inventada aqui,
    divergente da fonte no passado: as 58 legislaturas reais comecam em 1826 e varias duram menos de
    quatro anos (a 7a vai de 1848-04-25 a 1849-02-19, medido).

    Lista vazia quando o arquivo nao foi coletado, e quem chama tem de dizer isso em vez de inventar
    um numero. Legislatura sem `inicio` fica de fora: sem inicio nao ha janela. `fim` nulo vira
    9999-12-31, a mesma convencao de mandato em aberto.
    """
    linha = conn.execute(
        "select caminho_raw from coleta where fonte = %s and recurso = %s "
        "and status in ('ok', 'parcial') and caminho_raw is not null "
        "order by dt_coleta desc limit 1",
        (camara.FONTE, camara.RECURSO_LEGISLATURAS)).fetchone()
    if linha is None:
        return []
    df = pl.read_parquet(linha[0]).select(
        legislatura=pl.col("idLegislatura").str.strip_chars().cast(pl.Int32),
        inicio=pl.col("dataInicio").str.strip_chars().str.to_date("%Y-%m-%d", strict=False),
        fim=pl.col("dataFim").str.strip_chars().str.to_date("%Y-%m-%d", strict=False),
    ).filter(pl.col("inicio").is_not_null())
    return sorted((r["legislatura"], r["inicio"], r["fim"] or date(9999, 12, 31))
                  for r in df.iter_rows(named=True))


def _janelas_que_cobrem(conn: psycopg.Connection, ano: int) -> list[tuple[int, date, date]]:
    return [(n, inicio, fim) for n, inicio, fim in _janelas_de_legislatura(conn)
            if inicio <= date(ano, 12, 31) and fim >= date(ano, 1, 1)]


def legislaturas_que_cobrem(conn: psycopg.Connection, ano: int) -> list[int]:
    """As legislaturas que cobrem algum dia do ano, LIDAS do `legislaturas.csv` coletado.

    Ano de virada e coberto por DUAS, que e por que isto devolve lista: a legislatura muda em
    fevereiro, nao em janeiro. Lista vazia quando o arquivo nao foi coletado.
    """
    return [n for n, _, _ in _janelas_que_cobrem(conn, ano)]


def lacunas_de_mandato(conn: psycopg.Connection, anos: Collection[int]) -> dict[int, list[int]]:
    """Os anos sem o mandato que os cobre, e QUAIS legislaturas faltam. Vazio quando esta coberto.

    Devolve `{ano: [legislaturas que faltam]}`. Lista VAZIA significa outra coisa, e so acontece sem
    o `legislaturas.csv`: nao da para nomear nada (ver `_mensagem_de_lacuna`).

    A GUARDA, E O QUE ELA VALE (Ruling 114). Para cada legislatura que cobre o ano, a pergunta e se
    existe mandato de deputado cobrindo a JANELA dela dentro do ano. Uma consulta por legislatura. E
    o que a mensagem de erro ja afirmava por extenso ("2018 precisa da legislatura [55]"). Antes a
    pergunta era `count(*) > 0` de mandato de deputado tocando UM DIA do ano, que e bem mais fraca
    do que a frase promete: um mandato de tres meses satisfazia o ano inteiro, a carga passava pela
    guarda e o operador recebia a falha linha a linha da pos-condicao, que e exatamente o beco que o
    Ruling 110 existe para remover.

    O FILTRO QUE A RODADA 1 REMOVEU, E A RAZAO CERTA. A rodada 1 removeu um filtro de "legislatura ja
    carregada" e registrou que ele MENTIA, com o exemplo de um mandato curto de suplente de 2016
    fazendo a legislatura 55 contar como carregada. Essa justificativa NAO se sustenta com os
    carregadores de hoje. Os unicos dois escritores de `mandato` sao `carregar_senado_mandatos`
    (cargo `senador`, que o filtro de cargo desta consulta ja exclui) e `carregar_camara_mandatos`,
    que grava `inicio` e `fim` do TERMO INTEIRO da legislatura, lidos do `legislaturas.csv`, para
    TODO deputado. Logo o mandato parcial que a justificativa descreve NAO e produzivel hoje: o
    filtro era INERTE, nao mentiroso. Remove-lo continua certo, porque ele nao ajudava; o que estava
    errado era a razao. Conferido na base real: as legislaturas 55, 56 e 57 tem 623, 613 e 648
    mandatos de deputado, todos com a janela exata do termo.

    POR QUE A RAZAO IMPORTA MAIS QUE O FILTRO: a Tarefa 13 traz `condicao` e o exercicio real do
    `/historico`, e nesse dia o mandato parcial passa a existir. Ai esta guarda vira CONSERVADORA (e
    nao mentirosa): ela exige UM mandato cobrindo a janela inteira, entao varios mandatos curtos que
    juntos cobrem a janela sem buraco serao contados como lacuna. O conserto daquele dia e conferir
    cobertura por DIA, nao por mandato, e isso custa mais do que uma consulta por legislatura. Nao
    faca antes de `condicao` entrar.
    """
    faltando: dict[int, list[int]] = {}
    for ano in sorted(set(anos)):
        janelas = _janelas_que_cobrem(conn, ano)
        if not janelas:
            # sem o `legislaturas.csv` so resta a pergunta fraca, e a mensagem diz isso
            if not conn.execute(MANDATO_DE_DEPUTADO_NO_ANO, (ano, ano)).fetchone()[0]:
                faltando[ano] = []
            continue
        sem_mandato = [
            n for n, inicio, fim in janelas
            if not conn.execute(
                MANDATO_DE_DEPUTADO_COBRINDO,
                (max(inicio, date(ano, 1, 1)), min(fim, date(ano, 12, 31)))).fetchone()[0]
        ]
        if sem_mandato:
            faltando[ano] = sem_mandato
    return faltando


def _mensagem_de_lacuna(faltando: dict[int, list[int]]) -> str:
    partes = []
    for ano, legislaturas in sorted(faltando.items()):
        if legislaturas:
            comandos = " ".join(f"--legislatura {n}" for n in legislaturas)
            # "nenhuma delas", e nao "nenhuma": a lista e a das que FALTAM, e num ano de virada a
            # outra legislatura do ano pode estar carregada
            partes.append(f"{ano} precisa do mandato da legislatura {legislaturas} e nenhuma delas "
                          f"esta carregada cobrindo o ano; obtenha com `portal collect {comandos}` "
                          f"e rode `portal load` de novo")
        else:
            partes.append(
                f"{ano} nao tem nenhum mandato de deputado carregado e o `legislaturas.csv` nao foi "
                f"coletado, entao nao da para dizer qual legislatura o cobre; rode `portal collect` "
                f"(a etapa base traz o `legislaturas.csv`) antes")
    return "; ".join(partes)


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

    Com `parar_no_erro=True` a excecao sobe COMO VEIO, com a classe original: `cli.main` tem ramo
    para `LookupError`, `ValueError` e `BancoInconsistente` e imprime a frase; qualquer outra classe
    sai com traceback, de proposito, porque `load` sem `--continuar` existe para falhar alto. Com
    `parar_no_erro=False` nenhuma classe escapa e toda falha entra em `ResumoDeCarga.falhas` com o
    nome da classe.
    """
    carregaveis = conn.execute(COLETAS_CARREGAVEIS).fetchall()
    _exigir_todo_recurso_com_passo(carregaveis)
    por_recurso = {(fonte, recurso): cid for cid, fonte, recurso in carregaveis}
    linhas: dict[str, int] = {}
    falhas: list[str] = []
    carregadas = 0
    # Ruling 110: a conferencia e POR RECURSO, dentro do laco, e nao antes dele. Medido: conferindo
    # antes, a carga recusava por falta da legislatura 55 e nunca chegava a carregar os mandatos da
    # propria legislatura 55 que o operador acabara de coletar, entao seguir a instrucao da mensagem
    # nao destravava nada. Aqui a checagem roda quando o laco alcanca `votos_`/`presenca_`, e nessa
    # altura os passos de mandato (que vem antes na ordem) ja rodaram.
    ja_conferidos: dict[int, dict[int, list[int]]] = {}
    for passo in ORDEM_DE_CARGA:
        # dentro do passo, por recurso: `votos_2003` antes de `votos_2026`, que e a ordem natural do
        # dado (o nome do recurso termina no ano em quatro digitos, entao a ordem de texto e a cronologica)
        for cid, fonte, recurso in sorted(carregaveis, key=lambda linha: linha[2]):
            if not passo.casa(fonte, recurso):
                continue
            sufixo = recurso.rsplit("_", 1)[-1]
            if recurso.startswith(RECURSOS_QUE_EXIGEM_MANDATO) and sufixo.isdigit():
                ano = int(sufixo)
                if ano not in ja_conferidos:
                    ja_conferidos[ano] = lacunas_de_mandato(conn, [ano])
                lacuna = ja_conferidos[ano]
                if lacuna:
                    aviso = (f"{passo.loader.__name__} de {fonte}/{recurso}: sem o mandato que cobre "
                             f"o ano. {_mensagem_de_lacuna(lacuna)}")
                    if parar_no_erro:
                        raise LookupError(aviso)
                    # com --continuar o ano SAI da carga em vez de reprovar linha por linha
                    if aviso not in falhas:
                        falhas.append(aviso)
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
            except Exception as erro:
                # `Exception`, e nao uma lista de classes (Ruling 112). `--continuar` prometia
                # "segue apos corpo recusado" e nao seguia na forma MAIS COMUM de corpo ruim: a fonte
                # troca o formato de data, o `to_date` estrito levanta `InvalidOperationError`, que
                # nao e `ValueError` nem `LookupError`, e a carga INTEIRA morria (todos os recursos,
                # nao so o ruim). `FileNotFoundError` (particao bruta movida) e `OSError` e fazia o
                # mesmo. O nome da classe entra na mensagem para o operador distinguir corpo ruim de
                # bug nosso sem abrir traceback.
                falhas.append(
                    f"{passo.loader.__name__} de {fonte}/{recurso} ({type(erro).__name__}): {erro}")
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
       tirar a publicacao (`pessoa_id = null`) E SOLTAR O PONTEIRO do identificador daquele par
       (`pessoa_identificador.candidatura_id = null`, com o metodo rebaixado), que e o que o
       rebaixamento do Ruling 78 faz quando a evidencia morre, pelas mesmas duas constantes
       (`LIBERAR_LIGACAO_REBAIXADA` e `SOLTAR_PONTEIRO_REBAIXADO`). Nada e perdido: se a pessoa certa
       for aquela, a proxima rodada religa COM evidencia, e o upsert de `resolver` reescreve o
       ponteiro.

       A SEGUNDA ESCRITA NAO E OPCIONAL, e a revisao mediu a falta dela: sem o ponteiro soltar, um
       `pessoa_identificador` segue apontando para candidatura que nao e mais daquela pessoa, com o
       metodo automatico intacto. E o estado que o Ruling 89 foi escrito para impedir, e NENHUMA das
       duas invariantes exportadas o pega (as duas olham `candidatura.pessoa_id` contra
       `identidade_decisao`), entao ele e residuo silencioso e nao falha. Que o residuo PROVAVELMENTE
       se apague sozinho na proxima rodada nao basta: invariante mantida por implicacao em vez de
       imposta foi a origem de quatro defeitos da Tarefa 8.

       A chave aqui e (candidatura, pessoa), e nao (sistema, id_externo) como em `resolver`, porque o
       reparo parte da LIGACAO: `ligacoes_sem_decisao_ativa` devolve o par, nao o registro.
    2. DECISAO ATIVA SEM A LIGACAO CORRESPONDENTE: a decisao diz uma pessoa e a ligacao diz outra (ou
       ninguem). Aqui nao existe reparo por calculo. Escolher qual das duas vale e julgamento de
       MERITO, e este modulo nao o faz: a funcao RECUSA, nomeia as linhas, e para.

    O ramo 2 e conferido PRIMEIRO, para nunca fazer meio reparo e deixar o banco em terceiro estado.

    O que esta funcao NAO faz: tocar decisao humana. Ela nunca escreve nem apaga linha de
    `identidade_decisao`, e as duas escritas que ela faz filtram `revisor is null`. Ligacao de decisao
    humana tem decisao `ativa` por construcao, entao o ramo 1 nunca a alcanca.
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
            conn.execute(identidade.SOLTAR_PONTEIRO_REBAIXADO,
                         (identidade.METODO_PERDIDO, identidade.SISTEMA_TSE,
                          candidatura_id, pessoa_id))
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
@dataclass(frozen=True)
class Lacuna:
    """Uma coisa que o portal NAO sabe, com numero e com o que fazer a respeito.

    `acionavel` separa as duas naturezas, e a distincao e o que torna a lista util: lacuna acionavel
    e etapa que o operador esqueceu de rodar, e `como_resolver` e o comando; lacuna nao acionavel e
    propriedade da fonte, e nenhum comando a conserta.
    """
    o_que: str
    quantas: int
    como_resolver: str
    acionavel: bool = True


SENADORES_SEM_NASCIMENTO = (
    "select count(*) from pessoa p join pessoa_identificador i on i.pessoa_id = p.id "
    "where i.sistema = 'senado' and p.nascimento is null"
)

PESSOAS_SEM_NASCIMENTO_POR_SISTEMA = (
    "select i.sistema, count(*) from pessoa p "
    "join pessoa_identificador i on i.pessoa_id = p.id "
    "where p.nascimento is null and i.sistema in ('camara', 'senado') group by i.sistema"
)

# Achado 5: o numero que o Ruling 111 criou e que ninguem lia. `grep -rn datas_anuladas src/` achava
# so a escrita. O comentario da migracao 027 diz, por extenso, que este numero "e a perda de aceite
# que a data anulada custa", e perda de aceite sem leitor e exatamente o que `lacunas` existe para
# acabar: a irma dele (pessoa da Camara sem data) e publicada desde a rodada 1.
CANDIDATURAS_SEM_NASCIMENTO = "select count(*) from candidatura where nascimento is null"
DATAS_ANULADAS_NA_CARGA = "select coalesce(sum(datas_anuladas), 0) from coleta"

# Achado novo 1: o estado que o Ruling 112 tornou ALCANCAVEL, e que nenhum leitor contava.
#
# Antes do 112, falha de carga matava a rodada, entao "coletado e nunca carregado" era inalcancavel
# por acidente. Com `--continuar` continuando de verdade, o recurso que falhou fica com a linha
# `coleta` intacta em `status='ok'` e a lista de falhas morre com o processo, que e a mesma forma dos
# achados 5 e 10 um eixo adiante.
#
# O detector ja existia: pela definicao da migracao 018, `coleta.descartados` nulo significa
# "nenhuma carga rodou nesta coleta" (toda carga a escreve, com 0 quando nada foi descartado).
#
# `distinct on` pela mais recente, e nao toda linha: a copia de ontem que falhou e foi SUPERADA pela
# de hoje ja carregada nao e trabalho pendente, porque `COLETAS_CARREGAVEIS` escolhe a mais recente e
# e nela que `load` trabalha. Sem isso a lacuna acusaria para sempre uma falha que ja passou.
COLETAS_NUNCA_CARREGADAS = (
    "select fonte, recurso from ("
    "  select distinct on (fonte, recurso) fonte, recurso, descartados from coleta "
    "  where status in ('ok', 'parcial') order by fonte, recurso, dt_coleta desc) mais_recente "
    "where descartados is null order by fonte, recurso"
)


def coletas_nunca_carregadas(conn: psycopg.Connection) -> list[tuple[str, str]]:
    """(fonte, recurso) com copia valida que a carga nunca promoveu ao nucleo.

    O RECURSO DE COMPANHEIRO fica de fora, e isso e medido, nao suposto: `legislaturas.csv` nao tem
    passo de carga proprio (`carregar_camara_mandatos` o le JUNTO com a listagem da legislatura e
    escreve `descartados` na coleta DA LISTAGEM), entao o `descartados` dele nunca e preenchido e ele
    seria lacuna permanente. Sem esta exclusao o relatorio passaria a acusar, para sempre, um recurso
    que nao tem como ser carregado sozinho.
    """
    return [(fonte, recurso) for fonte, recurso in conn.execute(COLETAS_NUNCA_CARREGADAS)
            if (fonte, recurso) not in RECURSOS_SO_DE_COMPANHEIRO]


def lacunas(conn: psycopg.Connection) -> list[Lacuna]:
    """O que o portal NAO sabe, com numero, lido do nucleo e nao de `coleta`.

    Existe porque `freshness` sozinha responde "a fonte esta velha?" e nao responde "faltou uma
    etapa?". As duas lacunas abaixo sao SILENCIOSAS e caras, e foram medidas nesta tarefa:

    - senador sem data de nascimento: sem `collect --dependentes` os 81 ficam sem data, nenhum e
      aceito pela identidade (o aceite automatico exige data confirmada nas duas bases), e a fusao de
      pessoas propoe ZERO candidatas sem que nada reclame. O operador que rodasse so `backfill` veria
      zero fusoes e nao teria como saber que a causa foi uma etapa que ele nao rodou.
    - coleta com copia valida que a carga nunca promoveu: o estado que o Ruling 112 tornou
      alcancavel, porque `--continuar` passou a continuar de verdade e a lista de falhas da carga
      morre com o processo (achado novo 1).
    - ano de voto ou presenca sem o mandato que o cobre: Ruling 110.

    E DUAS que NAO sao acionaveis, e estao aqui para nao serem confundidas com as outras: pessoa da
    Camara sem data de nascimento na propria fonte (medido, 11,2% das linhas) e candidatura sem data,
    com a parte que a carga ANULOU separada dentro dela (Ruling 111, achado 5: medido na base real,
    488 candidaturas sem data, 47 delas por anulacao). Nenhum comando conserta nenhuma das duas; quem
    nao tem data nunca e indexado pela identidade, entao os dois numeros sao o tamanho da perda
    silenciosa de aceite, de cada lado do portao.
    """
    achadas: list[Lacuna] = []
    senadores = conn.execute(SENADORES_SEM_NASCIMENTO).fetchone()[0]
    if senadores:
        achadas.append(Lacuna(
            f"{senadores} senador(es) sem data de nascimento",
            senadores,
            "portal collect --dependentes && portal load: sem a data nenhum senador e aceito pela "
            "identidade e a fusao de pessoas propoe zero candidatas, em silencio"))
    nunca_carregadas = coletas_nunca_carregadas(conn)
    if nunca_carregadas:
        achadas.append(Lacuna(
            f"{len(nunca_carregadas)} coleta(s) com copia valida que a carga nunca promoveu ao "
            f"nucleo: {[f'{fonte}/{recurso}' for fonte, recurso in nunca_carregadas[:5]]}",
            len(nunca_carregadas),
            "portal load (ou `portal load --continuar`, se outro recurso estiver travando a rodada): "
            "o corpo esta no disco e o nucleo nao tem as linhas dele. Com `--continuar` a lista de "
            "falhas morre com o processo, e e por isso que esta lacuna existe"))
    anos = {
        int(recurso.rsplit("_", 1)[1])
        for (recurso,) in conn.execute(
            "select distinct recurso from coleta where fonte = %s and status in ('ok', 'parcial')",
            (camara.FONTE,))
        if recurso.startswith(RECURSOS_QUE_EXIGEM_MANDATO) and recurso.rsplit("_", 1)[1].isdigit()
    }
    faltando = lacunas_de_mandato(conn, anos)
    if faltando:
        achadas.append(Lacuna(
            f"{len(faltando)} ano(s) de voto ou presenca sem o mandato que os cobre: "
            f"{sorted(faltando)}",
            len(faltando),
            _mensagem_de_lacuna(faltando)))
    sem_data = dict(conn.execute(PESSOAS_SEM_NASCIMENTO_POR_SISTEMA).fetchall())
    da_camara = sem_data.get("camara", 0)
    if da_camara:
        achadas.append(Lacuna(
            f"{da_camara} pessoa(s) da Camara sem data de nascimento na fonte",
            da_camara,
            "nenhum comando resolve: a fonte nao publica a data destas linhas. Quem nao tem data "
            "nunca e indexado pela identidade, entao este numero e a perda silenciosa de aceite",
            acionavel=False))
    candidaturas_sem_data = conn.execute(CANDIDATURAS_SEM_NASCIMENTO).fetchone()[0]
    anuladas = conn.execute(DATAS_ANULADAS_NA_CARGA).fetchone()[0]
    if candidaturas_sem_data or anuladas:
        achadas.append(Lacuna(
            f"{candidaturas_sem_data} candidatura(s) sem data de nascimento, {anuladas} delas por "
            f"data anulada na carga",
            candidaturas_sem_data,
            "nenhum comando resolve: as duas partes vem da fonte. A maior parte e data que o TSE "
            "nao publica; as anuladas sao data que ele publicou podre e que o Ruling 111 troca por "
            "nulo para a candidatura sobreviver. Candidatura sem data nao e indexada pela "
            "identidade, entao este numero e a perda de aceite que ela custa",
            acionavel=False))
    return achadas


def rodar_fusao(conn: psycopg.Connection) -> fusao.Resumo:
    """Funde as pessoas que o `cpf_hash` do TSE prova serem a mesma, e CONTA as recusas.

    So existe para dar um chamador a `fusao.resolver_todas`: nada em `src/` a chamava, e e por isso
    que "quantas fusoes a base real produziria" nunca foi medido em dez tarefas (Ruling 108).

    A recusa NAO e persistida: ela vive no `Resumo` que esta funcao devolve e morre com o processo.
    O `cli` a imprime inteira, que e o que existe hoje; uma tabela de recusa e trabalho de outra tarefa.
    """
    return fusao.resolver_todas(conn)
