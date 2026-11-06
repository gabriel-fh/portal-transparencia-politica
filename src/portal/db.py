"""Acesso ao Postgres: conexao, migracoes e registro de proveniencia."""
import hashlib
from datetime import date, datetime
from pathlib import Path

import psycopg

from portal.config import Settings


def connect() -> psycopg.Connection:
    return psycopg.connect(Settings().pg_dsn)


class MigracaoEditada(ValueError):
    """Uma migracao JA APLICADA mudou no disco. `migrate` recusa rodar, nomeando o arquivo."""


def _soma_da_migracao(texto: str) -> str:
    """sha256 (hex) do texto da migracao, com as quebras de linha normalizadas para `\\n`.

    A NORMALIZACAO E OBRIGATORIA, nao cosmetica: `core.autocrlf=true` nesta arvore, entao os bytes no
    disco NAO sao os bytes no git e variam por checkout e por plataforma. Somar os bytes crus faria
    o mesmo commit acusar migracao editada em Windows e nao acusar em Linux, que e alarme falso no
    lugar exato onde o alarme precisa ser crivel. Esta e a UNICA definicao da soma.
    """
    return hashlib.sha256(texto.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")).hexdigest()


def _texto_da_migracao(arquivo: Path) -> str:
    """Le os BYTES do arquivo e decodifica, SEM a traducao de quebra de linha do modo texto.

    Nao e preciosismo: `Path.read_text` abre em modo texto com universal newlines, entao ele ja
    devolve `\\n` sozinho e a normalizacao de `_soma_da_migracao` fica INERTE. Medido por mutacao
    nesta tarefa: com a leitura em `read_text`, APAGAR a normalizacao nao quebrava nenhum teste, e a
    guarda do CRLF passava a depender de um efeito colateral da biblioteca padrao em vez da regra
    escrita aqui. Lendo bytes, a regra e a unica coisa que normaliza, e a mutacao morre.
    """
    return arquivo.read_bytes().decode("utf-8")


def _tem_coluna_soma(conn: psycopg.Connection) -> bool:
    """A coluna nasce na migracao 034, entao `migrate` roda em banco que ainda nao a tem."""
    return conn.execute(
        "select 1 from information_schema.columns where table_schema = current_schema() "
        "and table_name = 'schema_migracao' and column_name = 'soma'").fetchone() is not None


def _exigir_aplicadas_intactas(ja: dict[str, str | None], no_disco: dict[str, Path]) -> None:
    """Recusa rodar quando uma migracao com soma gravada diverge do arquivo de hoje (Ruling 134).

    O QUE ISSO CUSTOU SEM A GUARDA, medido nesta sessao: a 004 foi aplicada, o commit 966371f editou
    o arquivo nove minutos depois, e `migrate` passou a morrer com `UndefinedObject: constraint
    "candidatura_ano_turno_sq_candidato_key" does not exist`, sem dizer uma palavra sobre a causa. O
    banco teve de ser derrubado e recriado para destravar.

    Soma nula (linha anterior a 034, ou arquivo que sumiu do disco) nao acusa nada: ver
    `_preencher_somas`. Arquivo ausente tambem nao, porque apagar migracao e outro problema e acusar
    "editada" seria mentir sobre o que aconteceu.
    """
    editadas = sorted(
        nome for nome, soma in ja.items()
        if soma is not None and nome in no_disco
        and _soma_da_migracao(_texto_da_migracao(no_disco[nome])) != soma)
    if editadas:
        raise MigracaoEditada(
            f"{len(editadas)} migracao(oes) ja aplicada(s) mudou(mudaram) no disco: "
            f"{', '.join(editadas)}. A regra violada e 'nunca edite migracao que ja rodou': o banco "
            f"tem o esquema da versao ANTIGA e o disco tem o texto novo, entao nada aqui sabe qual "
            f"dos dois vale. Reverta o arquivo e ponha a mudanca numa migracao NOVA.")


def _preencher_somas(conn: psycopg.Connection, no_disco: dict[str, Path]) -> int:
    """Preenche a soma das linhas que ainda nao a tem; devolve quantas preencheu.

    Duas populacoes caem aqui, e a diferenca entre elas e o que a coluna promete:

    - a migracao que ACABOU de ser aplicada nesta rodada: a soma e do arquivo que de fato rodou, e a
      promessa e exata;
    - a linha ANTERIOR a 034: a soma e do arquivo de hoje, e a promessa e so "igual ao arquivo de
      quando a 034 rodou". Essa confianca e RETROATIVA e nao prova nada sobre o passado; recusar
      essas linhas em vez de preenche-las quebraria todo banco que ja existe, que e o preco de
      chegar tarde. Esta escrito tambem no `comment on` da coluna, para quem le o banco e nao o
      codigo.

    Migracao aplicada cujo arquivo sumiu do disco fica com soma nula: nao ha texto para somar.
    """
    if not _tem_coluna_soma(conn):
        return 0
    pendentes = [nome for (nome,) in conn.execute(
        "select nome from schema_migracao where soma is null order by nome")]
    preenchidas = 0
    with conn.transaction():
        for nome in pendentes:
            arquivo = no_disco.get(nome)
            if arquivo is None:
                continue
            conn.execute(
                "update schema_migracao set soma = %s where nome = %s",
                (_soma_da_migracao(_texto_da_migracao(arquivo)), nome))
            preenchidas += 1
    return preenchidas


def migrate(conn: psycopg.Connection, sql_dir: Path) -> list[str]:
    """Aplica em ordem de nome os .sql ainda nao registrados; devolve os nomes aplicados.

    Cada arquivo roda numa transacao propria junto com o seu registro em schema_migracao.

    ORDEM DAS TRES COISAS (Ruling 134), e ela importa porque a propria 034 cria a coluna da soma:
    conferir o que ja tem soma, aplicar o que falta, e so entao preencher o que ficou sem soma. A
    conferencia vem ANTES de aplicar porque um esquema divergente faz a proxima migracao morrer com
    mensagem que nao fala da causa; o preenchimento vem DEPOIS porque e a 034 que cria a coluna onde
    ele escreve.
    """
    with conn.transaction():
        conn.execute(
            "create table if not exists schema_migracao ("
            "nome text primary key, aplicada_em timestamptz not null default now())"
        )
        if _tem_coluna_soma(conn):
            ja = {nome: soma for nome, soma in conn.execute("select nome, soma from schema_migracao")}
        else:
            ja = {nome: None for (nome,) in conn.execute("select nome from schema_migracao")}
    no_disco = {arquivo.name: arquivo for arquivo in sql_dir.glob("*.sql")}
    _exigir_aplicadas_intactas(ja, no_disco)
    aplicadas = []
    for nome in sorted(no_disco):
        if nome in ja:
            continue
        with conn.transaction():
            conn.execute(no_disco[nome].read_text(encoding="utf-8"))
            conn.execute("insert into schema_migracao (nome) values (%s)", (nome,))
        aplicadas.append(nome)
    _preencher_somas(conn, no_disco)
    return aplicadas


def registrar_coleta(
    conn: psycopg.Connection,
    fonte: str,
    recurso: str,
    url: str,
    caminho_raw: str | None,
    status: str,
    registros: int | None,
    dt_fato: date | None,
    dt_coleta: datetime | None = None,
    erro_classe: str | None = None,
    erro_msg: str | None = None,
) -> int:
    """Registra a coleta e devolve o id (dt_coleta padrao = agora).

    `dt_coleta`, quando dado, deve ser um datetime com fuso (UTC): um naive seria interpretado no
    fuso da sessao e deslocaria o dia da coleta, quebrando a proveniencia.

    Uma linha por (fonte, recurso, dia UTC de dt_coleta): recoletar no mesmo dia atualiza a linha
    existente e devolve o mesmo id, porque a particao Parquet do dia e substituida. Excecao: um
    `status='erro'` nunca rebaixa uma linha `ok` ou `parcial` da mesma chave (a copia boa e a
    proveniencia do dia ficam intactas e o id dela e devolvido); `ok` depois de `erro` promove a linha.

    `erro_classe` e `erro_msg` (Ruling 115) sao o POR QUE da falha, no mesmo lugar que diz QUAL
    recurso falhou. So fazem sentido com `status='erro'`, e a migracao 028 tem o check que recusa o
    contrario. Os dois sao LIMPOS quando a mesma chave volta a ter copia valida, porque motivo de
    falha pendurado em linha `ok` mentiria sobre o estado do recurso; a guarda do Ruling 59 continua
    impedindo o caminho inverso (o `erro` nao sobrescreve a linha boa, entao nao escreve motivo nela).
    """
    if dt_coleta is not None and dt_coleta.tzinfo is None:
        raise ValueError("dt_coleta precisa ter fuso (UTC); datetime sem fuso e ambiguo")
    if status != "erro" and (erro_classe or erro_msg):
        raise ValueError(
            f"coleta com status {status!r} nao carrega motivo de falha: erro_classe e erro_msg sao "
            f"so de status 'erro' (ver o check da migracao 028)")
    with conn.transaction():
        linha = conn.execute(
            "insert into coleta (fonte, recurso, url, caminho_raw, status, registros, dt_fato, dt_coleta, "
            "erro_classe, erro_msg) "
            "values (%s, %s, %s, %s, %s, %s, %s, coalesce(%s, now()), %s, %s) "
            "on conflict (fonte, recurso, ((dt_coleta at time zone 'UTC')::date)) do update set "
            "url = excluded.url, dt_coleta = excluded.dt_coleta, caminho_raw = excluded.caminho_raw, "
            "status = excluded.status, registros = excluded.registros, dt_fato = excluded.dt_fato, "
            "erro_classe = excluded.erro_classe, erro_msg = excluded.erro_msg "
            # um `erro` nunca rebaixa linha `ok` ou `parcial` da mesma chave: a copia boa do dia fica intacta
            "where not (excluded.status = 'erro' and coleta.status in ('ok', 'parcial')) "
            "returning id",
            (fonte, recurso, url, caminho_raw, status, registros, dt_fato, dt_coleta,
             erro_classe, erro_msg),
        ).fetchone()
        if linha is None:  # guarda acionada: devolve o id da linha preservada
            linha = conn.execute(
                "select id from coleta where fonte = %s and recurso = %s "
                "and (dt_coleta at time zone 'UTC')::date = (coalesce(%s, now()) at time zone 'UTC')::date",
                (fonte, recurso, dt_coleta),
            ).fetchone()
    return linha[0]


TAMANHO_DO_ERRO = 500   # cabe numa tela; a mensagem inteira fica no log de quem rodou


def atualizar_freshness(
    conn: psycopg.Connection,
    fonte: str,
    *,
    status: str,
    erro: str | None = None,
    instante: datetime | None = None,
) -> None:
    """Atualiza o resumo por fonte em `freshness` (a tabela existe desde a Tarefa 1 e ninguem escrevia).

    `status` e o mesmo vocabulario de `coleta.status`:
    - 'ok' e 'parcial' movem `ultima_coleta_ok`, porque as duas significam que copia valida chegou
      (ver o `comment on` da coluna, na migracao 026: a distincao exata vive em `coleta.status`, e
      fonte que so produz `parcial` nao pode ficar indistinguivel de fonte nunca coletada);
    - 'erro' move `ultimo_erro` e `ultimo_erro_msg`, e NAO toca `ultima_coleta_ok`.

    Nenhum dos dois lados apaga o outro: o sucesso de hoje nao apaga a falha de ontem. "Velho" se le
    em `ultima_coleta_ok`; "caindo agora" se le em `ultimo_erro > ultima_coleta_ok`. Limpar o erro no
    sucesso esconderia instabilidade medida das fontes (o Senado da 503 e ReadTimeout intermitentes, e
    uma rodada que termina verde depois de tres quedas tem de deixar as tres visiveis).

    `instante` sem fuso levanta, pela mesma razao de `registrar_coleta`: um naive seria interpretado no
    fuso da sessao e deslocaria o dia.

    O relogio e `clock_timestamp()`, NAO `now()`, e isso e load-bearing. `now()` devolve o instante em
    que a TRANSACAO comecou, igual para todas as escritas dela. Medido: com as duas escritas na mesma
    transacao, `ultima_coleta_ok` e `ultimo_erro` saem identicos, a comparacao
    `ultimo_erro > ultima_coleta_ok` da falso, e "a fonte esta caindo agora" para de ser detectavel
    exatamente na rodada em que a fonte caiu. Uma rodada de backfill escreve as duas colunas muitas
    vezes, entao o relogio tem de andar dentro dela.
    """
    if status not in ("ok", "parcial", "erro"):
        raise ValueError(f"status {status!r} fora do vocabulario de coleta.status ('ok', 'parcial', 'erro')")
    if status == "erro" and not (erro or "").strip():
        raise ValueError("freshness com status='erro' exige a mensagem: erro sem motivo nao e diagnostico")
    if instante is not None and instante.tzinfo is None:
        raise ValueError("instante precisa ter fuso (UTC); datetime sem fuso e ambiguo")
    if status == "erro":
        conn.execute(
            "insert into freshness (fonte, ultimo_erro, ultimo_erro_msg) "
            "values (%s, coalesce(%s, clock_timestamp()), %s) "
            "on conflict (fonte) do update set ultimo_erro = excluded.ultimo_erro, "
            "ultimo_erro_msg = excluded.ultimo_erro_msg",
            (fonte, instante, (erro or "").strip()[:TAMANHO_DO_ERRO]),
        )
        return
    conn.execute(
        "insert into freshness (fonte, ultima_coleta_ok) values (%s, coalesce(%s, clock_timestamp())) "
        "on conflict (fonte) do update set ultima_coleta_ok = excluded.ultima_coleta_ok",
        (fonte, instante),
    )


# Ruling 115: o leitor que a coluna de motivo precisava para nao ser a coluna do achado 10.
#
# "Recurso cujo ULTIMO estado e erro": a linha de `erro` que nao tem copia valida mais nova da mesma
# chave. Nao e "toda linha de erro", e a diferenca importa: a fonte que caiu em marco e voltou em
# abril nao e problema de hoje, e listar a queda de marco afogaria o que esta quebrado agora. Tambem
# nao e `freshness.ultimo_erro`, que e por FONTE: aqui a granularidade e o RECURSO, que e a unidade
# em que o backfill falha (19 eras do TSE sao 19 recursos da mesma fonte).
#
# A consulta em si mora na view `vw_coleta_falha_por_recurso` (migracao 029) desde que o portal da
# Tarefa 12 passou a ler o mesmo frescor de TypeScript: duas copias do mesmo texto, em duas
# linguagens, divergem no primeiro conserto que um lado receber e o outro nao. A ordem fica aqui,
# porque view nao garante ordem e e esta funcao que promete uma.
FALHAS_POR_RECURSO = (
    "select fonte, recurso, dt_coleta, erro_classe, erro_msg from vw_coleta_falha_por_recurso "
    "order by dt_coleta desc, fonte, recurso"
)


def falhas_por_recurso(conn: psycopg.Connection, limite: int | None = None) -> list[tuple]:
    """(fonte, recurso, dt_coleta, erro_classe, erro_msg) de cada recurso cujo ultimo estado e erro.

    E o que responde "o que esta quebrado AGORA, e e corpo ruim ou e bug nosso?" sem abrir traceback
    e sem reler o terminal da rodada. `erro_classe` nulo significa linha de erro gravada antes da
    migracao 028, nao falha sem motivo.
    """
    linhas = conn.execute(FALHAS_POR_RECURSO).fetchall()
    return linhas if limite is None else linhas[:limite]


def freshness(conn: psycopg.Connection) -> list[tuple]:
    """O que o portal sabe e o que ele nao sabe, por fonte, lido do banco.

    Junta `freshness` (o resumo que as rodadas escrevem) com `coleta` (o registro por recurso e por
    dia), porque nenhuma das duas sozinha responde a pergunta: a primeira nao conta recursos e a
    segunda nao sabe quando a fonte falhou sem corpo (a guarda do Ruling 59 preserva a linha boa do
    dia, entao o `erro` do dia pode nao estar em `coleta`).

    Devolve (fonte, ultima_coleta_ok, ultimo_erro, ultimo_erro_msg, recursos, ok, parcial, erro,
    registros), em ordem de fonte. `recursos` conta recursos distintos, nao linhas de coleta.

    A consulta mora na view `vw_freshness_fonte` (migracao 029), com a razao do `full outer join`
    junto dela, porque o rodape do portal (Tarefa 12) le o mesmo frescor de TypeScript e duas copias
    do mesmo texto divergem no primeiro conserto que um lado receber e o outro nao. A ordem fica
    aqui: view nao garante ordem e esta funcao promete uma.
    """
    return conn.execute(
        "select fonte, ultima_coleta_ok, ultimo_erro, ultimo_erro_msg, recursos, ok, parcial, "
        "erro, registros from vw_freshness_fonte order by fonte"
    ).fetchall()
