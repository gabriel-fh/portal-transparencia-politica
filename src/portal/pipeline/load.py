"""Carga `raw` -> nucleo. Le so do Parquet da coleta pedida: nenhuma chamada de rede aqui."""
import json
import logging

import polars as pl

from portal.sources import camara, senado, tse
from portal.sources.camara import FONTE, RECURSO

logger = logging.getLogger(__name__)


def _vazio_para_nulo(coluna: str) -> pl.Expr:
    texto = pl.col(coluna).str.strip_chars()
    return pl.when(texto == "").then(None).otherwise(texto)


def _registrar_descartados(conn, coleta_id: int, descartados: int) -> None:
    """Toda carga escreve `coleta.descartados`, com 0 quando nada foi descartado (Rodada 2).

    Assim NULL so significa "nenhuma carga rodou nesta coleta", que e o que o comentario da coluna diz.
    "Descartado" e linha do corpo que NAO virou linha propria no nucleo, por descarte ou por consolidacao
    (a listagem de deputados por legislatura repete o deputado por partido: 163 linhas viram 120 mandatos,
    e as 43 restantes contam aqui).
    """
    conn.execute("update coleta set descartados = %s where id = %s", (descartados, coleta_id))


def _registrar_datas_anuladas(conn, coleta_id: int, anuladas: int) -> None:
    """Grava `coleta.datas_anuladas`: campo de data anulado COM A LINHA GRAVADA (Ruling 111).

    Coluna separada de `descartados` de proposito. `descartados` e "linha que a carga nao promoveu ao
    nucleo" (migracao 018); uma candidatura de data anulada FOI promovida, esta em `candidatura` e e
    publicavel. Somar as duas faria `descartados` mentir sobre o que o portal perdeu.
    """
    conn.execute("update coleta set datas_anuladas = %s where id = %s", (anuladas, coleta_id))


def _caminho_da_coleta(conn, coleta_id: int, fonte: str, aceita_recurso, descricao: str) -> str:
    """Caminho do Parquet da coleta pedida; unico ponto que confere fonte, recurso e status.

    LookupError claro quando a coleta nao existe, nao e do (fonte, recurso) esperado, ou tem status
    `erro` (nenhum corpo chegou e `caminho_raw` e nulo: ler isso estouraria dentro do polars).
    """
    linha = conn.execute(
        "select caminho_raw, fonte, recurso, status from coleta where id = %s", (coleta_id,)
    ).fetchone()
    if linha is None or linha[1] != fonte or not aceita_recurso(linha[2]):
        raise LookupError(f"coleta {coleta_id} nao e {descricao}")
    if linha[3] == "erro" or linha[0] is None:
        raise LookupError(f"coleta {coleta_id} tem status 'erro': nenhum corpo chegou ({descricao})")
    return linha[0]


def carregar_camara_deputados(conn, coleta_id: int) -> int:
    """Insere pessoa e identificador 'camara' de cada deputado ainda desconhecido.

    Idempotente: quem ja tem identificador ('camara', id) e ignorado. Devolve as pessoas inseridas.
    """
    caminho = _caminho_da_coleta(conn, coleta_id, FONTE, lambda r: r == RECURSO,
                                 "um cadastro de deputados da Camara")
    df = pl.read_parquet(caminho).select(
        id_externo=pl.col("uri").str.extract(r"/(\d+)/?$"),
        nome_civil=_vazio_para_nulo("nomeCivil"),
        nome_urna=_vazio_para_nulo("nome"),
        # estrito: formato de data novo na fonte falha alto em vez de virar NULL em silencio
        nascimento=_vazio_para_nulo("dataNascimento").str.to_date("%Y-%m-%d"),
        uf_nascimento=_vazio_para_nulo("ufNascimento"),
        municipio_nasc=_vazio_para_nulo("municipioNascimento"),
        sexo=_vazio_para_nulo("siglaSexo"),
    )
    if df["id_externo"].null_count():
        raise ValueError("deputado sem id numerico no campo uri")
    # sem fallback para o nome de urna: o identity compara nome_civil com nomes civis do TSE, e
    # um nome substituido sem marca poderia casar com outra pessoa
    sem_civil = df.filter(pl.col("nome_civil").is_null())["id_externo"].to_list()
    if sem_civil:
        raise ValueError(f"deputado sem nomeCivil (id_externo {', '.join(sem_civil[:10])})")

    with conn.transaction():
        conn.execute(
            "create temp table stage_camara (pessoa_id bigint, id_externo text, nome_civil text, "
            "nome_urna text, nascimento date, uf_nascimento text, municipio_nasc text, sexo text)"
        )
        with conn.cursor() as c, c.copy(
            "copy stage_camara (id_externo, nome_civil, nome_urna, nascimento, uf_nascimento, "
            "municipio_nasc, sexo) from stdin"
        ) as copia:
            for registro in df.iter_rows():
                copia.write_row(registro)
        # ids reservados antes, para ligar pessoa e identificador sem depender da ordem do insert
        conn.execute(
            "update stage_camara set pessoa_id = nextval(pg_get_serial_sequence('pessoa', 'id')) "
            "where id_externo not in (select id_externo from pessoa_identificador where sistema = 'camara')"
        )
        inseridas = conn.execute(
            "insert into pessoa (id, nome_civil, nome_urna, nascimento, uf_nascimento, municipio_nasc, "
            "sexo, coleta_id) select pessoa_id, nome_civil, nome_urna, nascimento, uf_nascimento, "
            "municipio_nasc, sexo, %s from stage_camara where pessoa_id is not null",
            (coleta_id,),
        ).rowcount
        conn.execute(
            "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, coleta_id) "
            "select pessoa_id, 'camara', id_externo, 1.0, 'fonte_direta', %s from stage_camara "
            "where pessoa_id is not null",
            (coleta_id,),
        )
        # `on commit drop` nao serve: dentro de transacao externa (savepoint) a tabela sobreviveria
        conn.execute("drop table stage_camara")
    _registrar_descartados(conn, coleta_id, 0)
    return inseridas


def _sentinela_para_nulo(coluna: str) -> pl.Expr:
    """Vazio e sentinelas do TSE viram NULL: nunca chegam ao banco como texto."""
    texto = pl.col(coluna).str.strip_chars()
    return pl.when((texto == "") | texto.is_in(list(tse.SENTINELAS))).then(None).otherwise(texto)


ANO_NASCIMENTO_MINIMO = 1900
IDADE_MINIMA_CANDIDATO = 16

# Ruling 109, corrigido pelo Ruling 111: data ruim ANULA O CAMPO e a linha e gravada; o numero vai
# para `coleta.datas_anuladas`. Nao reprova o corpo. O que reprova o corpo e o caso
# que o Ruling 73 realmente queria pegar: MUDANCA DE FORMATO DA FONTE, que nao produz uma linha ruim,
# produz o arquivo inteiro ruim (ano de dois digitos virando 0090 bate em 100% das linhas).
#
# O criterio que separa os dois e a PROPORCAO das datas nao nulas, medida em 2026-11-06 nos seis anos
# reais coletados (ilegivel mais fora da faixa, sobre as datas nao nulas):
#   1994  4 de 12014  0,033%      2018   1 de 29179  0,0034%
#   1998 29 de 15092  0,192%      2022   0 de 29293  0%
#   2002 13 de 17829  0,073%      2026   0 de 21014  0%
# O pior ano real e 1998 com 0,192%. O limite fica em 1%, com cinco vezes de folga sobre o pior caso
# medido e cem vezes de margem abaixo de uma troca de formato. A proporcao e o que decide; o minimo de
# linhas existe porque proporcao sobre corpo minusculo e ruido, nao sinal.
LIMITE_DE_DATA_RUIM = 0.01
MINIMO_PARA_PROPORCAO = 100


def carregar_tse_candidatos(conn, coleta_id: int) -> int:
    """Upsert das candidaturas de uma coleta do TSE em `candidatura`, chave (ano, turno, sg_ue, sq_candidato).

    Idempotente; uma recarga com resultado novo atualiza a situacao e a proveniencia. `pessoa_id`
    fica nulo (a resolucao de identidade e outra etapa) e nunca e tocado aqui. Devolve as linhas
    gravadas.

    Candidatura com `DT_NASCIMENTO` ilegivel ou fora da faixa de plausibilidade tem a DATA ANULADA e
    a LINHA GRAVADA (Ruling 111), com o motivo e os exemplos no log e a contagem em
    `coleta.datas_anuladas`. O corpo inteiro so reprova quando a proporcao de datas ruins passa de
    `LIMITE_DE_DATA_RUIM`, que e o caso que o Ruling 73 queria pegar: mudanca de formato da fonte.

    POR QUE ANULAR E NAO DESCARTAR, e esta ordem importa: a candidatura e o FATO que o portal
    publica (alguem concorreu a um cargo num ano) e ele aconteceu independentemente de a data estar
    podre; a data e EVIDENCIA para casar identidade, nao o fato. Descartar a linha perdia o fato para
    proteger uma heuristica de casamento, que e ao contrario. Medido: a regra anterior fazia
    desaparecerem 29 candidaturas reais de 1998, 13 de 2002, 4 de 1994 e 1 de 2018.

    O desfecho conservador acontece SOZINHO, sem apagar nada: candidatura sem data nao casa
    automaticamente, porque o portao do aceite exige data confirmada nas duas bases. O custo e que
    ela nunca e indexada pela identidade, e e esse o numero que `datas_anuladas` guarda.

    `coleta.descartados` fica em ZERO aqui, e isso nao e descuido: a 018 define aquela coluna como
    linha que a carga nao promoveu ao nucleo, e estas linhas foram promovidas.
    """
    caminho = _caminho_da_coleta(conn, coleta_id, tse.FONTE, lambda r: r.startswith("consulta_cand_"),
                                 "um arquivo de candidatos do TSE")
    df = pl.read_parquet(caminho).select(
        # estrito: valor que nao e inteiro falha alto em vez de virar NULL
        ano=_sentinela_para_nulo("ANO_ELEICAO").cast(pl.Int32),
        turno=_sentinela_para_nulo("NR_TURNO").cast(pl.Int32),
        cargo=_sentinela_para_nulo("DS_CARGO"),
        uf=_sentinela_para_nulo("SG_UF"),
        sg_ue=_sentinela_para_nulo("SG_UE"),
        # NM_UE e o estado nas eleicoes gerais; so na municipal e um municipio
        municipio=pl.when(pl.col("TP_ABRANGENCIA").str.strip_chars() == "MUNICIPAL")
        .then(_sentinela_para_nulo("NM_UE")),
        partido=_sentinela_para_nulo("SG_PARTIDO"),
        coligacao=_sentinela_para_nulo("NM_COLIGACAO"),
        sq_candidato=_sentinela_para_nulo("SQ_CANDIDATO"),
        situacao_cand=_sentinela_para_nulo("DS_SITUACAO_CANDIDATURA"),
        situacao_turno=_sentinela_para_nulo("DS_SIT_TOT_TURNO"),
        cpf_hash=_vazio_para_nulo("CPF_HASH"),
        cpf_4=_vazio_para_nulo("CPF_4"),
        nome_civil=_sentinela_para_nulo("NM_CANDIDATO"),
        # medido: DD/MM/AAAA em 21014 das 21017 linhas de 2026, as 3 restantes vazias. O texto cru fica
        # porque e a UNICA forma de distinguir "a fonte nao publicou data" (nulo legitimo) de "a fonte
        # publicou algo que nao e data" (ilegivel, que ANULA o campo e conta em
        # `coleta.datas_anuladas`): depois do to_date os dois sao nulo.
        nascimento_texto=_sentinela_para_nulo("DT_NASCIMENTO"),
    ).with_columns(
        # `strict=False` de proposito: medido, 1998 traz 12 linhas '00/00/1900' e 2002 traz 6 como
        # '2508196' e '110858'. Em modo estrito o polars levanta `InvalidOperationError`, que NAO e
        # `ValueError` e portanto nem o `--continuar` da carga capturava: o ano inteiro morria com
        # traceback por causa de 12 linhas. Quem julga a data e o bloco abaixo, nao o parser.
        nascimento=pl.col("nascimento_texto").str.to_date("%d/%m/%Y", strict=False)
    )
    # Ruling 73, corrigido pelo Ruling 109 e INVERTIDO de novo pelo Ruling 111. A faixa continua:
    # piso 1900 (126 anos em 2026: nenhum candidato) e teto ano da eleicao menos 16 (margem de dois
    # anos sobre os 18 do minimo legal para vereador). O que mudou duas vezes e a CONSEQUENCIA. Duas
    # naturezas de data ruim, uma so consequencia:
    #   - ilegivel: tinha texto e nao virou data ('00/00/1900', '2508196');
    #   - fora da faixa: virou data impossivel ('1193-12-26' em 2018, '0944-07-21' em 2002).
    # Nas duas o CAMPO E ANULADO e a LINHA E GRAVADA, e a contagem vai para `coleta.datas_anuladas`
    # (Ruling 111). `coleta.descartados` fica em ZERO aqui de proposito: a 018 define aquela coluna
    # como linha que a carga NAO promoveu ao nucleo, e estas foram promovidas. Uma linha podre num
    # corpo bom nao pode reprovar o corpo: medido, uma linha de 29179 impedia 2018 de carregar, e sem
    # 2018 a fusao de pessoas nao tem entrada nenhuma.
    tinha_texto = pl.col("nascimento_texto").is_not_null()
    ilegivel = tinha_texto & pl.col("nascimento").is_null()
    fora_da_faixa = pl.col("nascimento").is_not_null() & (
        (pl.col("nascimento").dt.year() < ANO_NASCIMENTO_MINIMO)
        | (pl.col("nascimento").dt.year() > pl.col("ano") - IDADE_MINIMA_CANDIDATO))
    data_ruim = ilegivel | fora_da_faixa
    com_texto = df.filter(tinha_texto).height
    ruins = df.filter(data_ruim)
    # O corpo inteiro reprova so na MUDANCA DE FORMATO, que e proporcao grande e nao linha solta.
    # Este gatilho NAO mudou com o Ruling 111: o que mudou e o destino da linha individual.
    if com_texto >= MINIMO_PARA_PROPORCAO and ruins.height >= com_texto * LIMITE_DE_DATA_RUIM:
        raise ValueError(
            f"DT_NASCIMENTO ruim em {ruins.height} de {com_texto} datas nao nulas "
            f"({100 * ruins.height / com_texto:.2f}%, limite {100 * LIMITE_DE_DATA_RUIM:.0f}%): isto "
            f"nao e linha podre, e mudanca de formato da fonte. Exemplos: "
            f"{ruins['nascimento_texto'].to_list()[:5]}. Conferir o layout do ano antes de carregar"
        )
    anuladas = ruins.height
    if anuladas:
        logger.warning(
            "%d candidatura(s) com DT_NASCIMENTO ruim: data ANULADA e candidatura GRAVADA, de %d com "
            "data (%.4f%%), %d ilegivel(eis) e %d fora da faixa [%d, %d]; exemplos: %s",
            anuladas, com_texto, 100 * anuladas / max(com_texto, 1),
            df.filter(ilegivel).height, df.filter(fora_da_faixa).height,
            ANO_NASCIMENTO_MINIMO, df["ano"][0] - IDADE_MINIMA_CANDIDATO if df.height else 0,
            ruins["nascimento_texto"].to_list()[:5])
        # Ruling 111: ANULA O CAMPO, nao descarta a linha. A candidatura e o fato que o portal
        # publica e ela aconteceu; a data e evidencia para casar identidade, nao o fato.
        df = df.with_columns(nascimento=pl.when(data_ruim)
                             .then(pl.lit(None, dtype=pl.Date))
                             .otherwise(pl.col("nascimento")))
    df = df.drop("nascimento_texto")
    obrigatorias = ["ano", "cargo", "sq_candidato"]
    vazias = {c: df[c].null_count() for c in obrigatorias if df[c].null_count()}
    if vazias:
        raise ValueError(f"candidatura sem campo obrigatorio: {vazias}")
    repetidas = df.group_by("ano", "turno", "sg_ue", "sq_candidato").len().filter(pl.col("len") > 1)
    if repetidas.height:
        # medido: em 2012 o SQ colide entre candidatos de municipios diferentes; fundir ou descartar
        # em silencio atribuiria uma candidatura a pessoa errada
        raise ValueError(
            f"chave (ano, turno, sg_ue, sq_candidato) repetida em {repetidas.height} grupos; "
            f"exemplo: {repetidas.row(0)[:4]}"
        )

    with conn.transaction():
        conn.execute(
            "create temp table stage_tse_cand (ano int, turno int, cargo text, uf text, sg_ue text, municipio text, "
            "partido text, coligacao text, sq_candidato text, situacao_cand text, situacao_turno text, "
            "cpf_hash text, cpf_4 text, nome_civil text, nascimento date)"
        )
        with conn.cursor() as c, c.copy(
            "copy stage_tse_cand (ano, turno, cargo, uf, sg_ue, municipio, partido, coligacao, sq_candidato, "
            "situacao_cand, situacao_turno, cpf_hash, cpf_4, nome_civil, nascimento) from stdin"
        ) as copia:
            for registro in df.iter_rows():
                copia.write_row(registro)
        gravadas = conn.execute(
            "insert into candidatura (ano, turno, cargo, uf, sg_ue, municipio, partido, coligacao, sq_candidato, "
            "situacao_cand, situacao_turno, cpf_hash, cpf_4, nome_civil, nascimento, coleta_id) "
            "select ano, turno, cargo, uf, sg_ue, municipio, partido, coligacao, sq_candidato, situacao_cand, "
            "situacao_turno, decode(cpf_hash, 'hex'), cpf_4, nome_civil, nascimento, %s from stage_tse_cand "
            "on conflict (ano, turno, sg_ue, sq_candidato) do update set cargo = excluded.cargo, "
            "uf = excluded.uf, municipio = excluded.municipio, partido = excluded.partido, "
            "coligacao = excluded.coligacao, situacao_cand = excluded.situacao_cand, "
            "situacao_turno = excluded.situacao_turno, "
            # um CPF ja conhecido nao some se uma recoleta vier sem ele
            "cpf_hash = coalesce(excluded.cpf_hash, candidatura.cpf_hash), "
            "cpf_4 = coalesce(excluded.cpf_4, candidatura.cpf_4), "
            # idem nome e nascimento: uma recoleta sem o campo nao apaga o que ja se sabe
            "nome_civil = coalesce(excluded.nome_civil, candidatura.nome_civil), "
            "nascimento = coalesce(excluded.nascimento, candidatura.nascimento), coleta_id = excluded.coleta_id",
            (coleta_id,),
        ).rowcount
        conn.execute("drop table stage_tse_cand")
    # `descartados` fica em zero: nenhuma linha deixou de entrar. O que houve esta em
    # `datas_anuladas`, e a separacao e o ponto do Ruling 111.
    _registrar_descartados(conn, coleta_id, 0)
    _registrar_datas_anuladas(conn, coleta_id, anuladas)
    return gravadas


def _coleta_do_senado(conn, coleta_id: int, aceita_recurso) -> str:
    return _caminho_da_coleta(conn, coleta_id, senado.FONTE, aceita_recurso, "do recurso esperado do Senado")


def carregar_senado_senadores(conn, coleta_id: int) -> int:
    """Insere pessoa e identificador 'senado' de cada senador ainda desconhecido.

    Idempotente: quem ja tem identificador ('senado', CodigoParlamentar) e ignorado. A lista atual
    nao traz nascimento nem naturalidade (vivem em /senador/{codigo}), entao ficam nulos. Devolve as
    pessoas inseridas.
    """
    # a lista em exercicio e a lista por legislatura (Ruling 95: ex-senador que votou) tem as mesmas colunas lidas aqui
    caminho = _coleta_do_senado(conn, coleta_id, lambda r: r == senado.RECURSO_SENADORES
                                or r.startswith(senado.RECURSO_LEGISLATURA_PREFIXO))
    df = pl.read_parquet(caminho).select(
        id_externo=_vazio_para_nulo("CodigoParlamentar"),
        nome_civil=_vazio_para_nulo("NomeCompletoParlamentar"),
        nome_urna=_vazio_para_nulo("NomeParlamentar"),
        sexo_fonte=_vazio_para_nulo("SexoParlamentar"),
    )
    if df["id_externo"].null_count():
        raise ValueError("senador sem CodigoParlamentar")
    # sem fallback para o nome de urna: o identity compara nome_civil com nomes civis do TSE
    sem_civil = df.filter(pl.col("nome_civil").is_null())["id_externo"].to_list()
    if sem_civil:
        raise ValueError(f"senador sem NomeCompletoParlamentar (CodigoParlamentar {', '.join(sem_civil[:10])})")
    # estrito: valor novo na fonte falha alto em vez de virar sexo nulo em silencio
    desconhecido = df.filter(
        pl.col("sexo_fonte").is_not_null() & ~pl.col("sexo_fonte").is_in(list(senado.SEXO_PARA_SIGLA))
    )["id_externo"].to_list()
    if desconhecido:
        raise ValueError(f"senador com SexoParlamentar desconhecido (CodigoParlamentar {', '.join(desconhecido[:10])})")
    df = df.with_columns(sexo=pl.col("sexo_fonte").replace_strict(senado.SEXO_PARA_SIGLA, default=None)).drop("sexo_fonte")

    with conn.transaction():
        conn.execute(
            "create temp table stage_senado (pessoa_id bigint, id_externo text, nome_civil text, "
            "nome_urna text, sexo text)"
        )
        with conn.cursor() as c, c.copy(
            "copy stage_senado (id_externo, nome_civil, nome_urna, sexo) from stdin"
        ) as copia:
            for registro in df.iter_rows():
                copia.write_row(registro)
        conn.execute(
            "update stage_senado set pessoa_id = nextval(pg_get_serial_sequence('pessoa', 'id')) "
            "where id_externo not in (select id_externo from pessoa_identificador where sistema = 'senado')"
        )
        inseridas = conn.execute(
            "insert into pessoa (id, nome_civil, nome_urna, sexo, coleta_id) "
            "select pessoa_id, nome_civil, nome_urna, sexo, %s from stage_senado where pessoa_id is not null",
            (coleta_id,),
        ).rowcount
        conn.execute(
            "insert into pessoa_identificador (pessoa_id, sistema, id_externo, confianca, metodo, coleta_id) "
            "select pessoa_id, 'senado', id_externo, 1.0, 'fonte_direta', %s from stage_senado "
            "where pessoa_id is not null",
            (coleta_id,),
        )
        conn.execute("drop table stage_senado")
    _registrar_descartados(conn, coleta_id, 0)
    return inseridas


def carregar_senado_mandatos(conn, coleta_id: int) -> int:
    """Upsert dos mandatos de um senador, chave (pessoa_id, cargo, inicio, codigo_mandato). Devolve as linhas gravadas.

    A chave inclui o `CodigoMandato` da fonte (migracao 018): o senador 6295 tem dois mandatos com o
    mesmo inicio, e os dois sao gravados. Linha antiga sem codigo (carregada antes da 018) recebe o codigo
    quando ha UM so mandato na coleta com aquele inicio, em vez de duplicar.

    O senador tem de estar carregado antes (`carregar_senado_senadores`): mandato de codigo sem
    pessoa falha alto, nunca vira linha orfa nem e pulado em silencio. Inicio ausente tambem falha
    (`mandato.inicio` e NOT NULL e mandato sem inicio e corpo defeituoso). Nada e gravado parcialmente.
    """
    caminho = _coleta_do_senado(conn, coleta_id, lambda r: r.startswith("mandatos_"))
    df = pl.read_parquet(caminho).select(
        codigo=_vazio_para_nulo("CodigoParlamentar"),
        codigo_mandato=_vazio_para_nulo("CodigoMandato"),
        uf=_vazio_para_nulo("UfParlamentar"),
        legislatura=_vazio_para_nulo("NumeroLegislatura").cast(pl.Int32),
        # estrito: formato de data novo na fonte falha alto em vez de virar NULL em silencio
        inicio=_vazio_para_nulo("DataInicio").str.to_date("%Y-%m-%d"),
        fim=_vazio_para_nulo("DataFim").str.to_date("%Y-%m-%d"),
        participacao=_vazio_para_nulo("DescricaoParticipacao"),
    )
    if df["codigo_mandato"].null_count():
        raise ValueError("mandato sem CodigoMandato")
    sem_inicio = df.filter(pl.col("inicio").is_null())["codigo_mandato"].to_list()
    if sem_inicio:
        raise ValueError(f"mandato sem data de inicio (CodigoMandato {', '.join(map(str, sem_inicio[:10]))})")
    df = df.with_columns(
        condicao=pl.col("participacao").map_elements(senado.condicao_do_mandato, return_dtype=pl.String)
    )
    sem_condicao = df.filter(pl.col("condicao").is_null())["codigo_mandato"].to_list()
    if sem_condicao:
        raise ValueError(
            f"mandato com participacao desconhecida (CodigoMandato {', '.join(map(str, sem_condicao[:10]))})"
        )
    codigos = df["codigo"].unique().to_list()
    conhecidos = {r[0] for r in conn.execute(
        "select id_externo from pessoa_identificador where sistema = 'senado' and id_externo = any(%s)",
        (codigos,),
    )}
    sem_pessoa = sorted(set(codigos) - conhecidos)
    if sem_pessoa:
        raise ValueError(f"mandato de senador sem pessoa carregada (CodigoParlamentar {', '.join(sem_pessoa[:10])})")

    with conn.transaction():
        conn.execute(
            "create temp table stage_senado_mandato (codigo text, codigo_mandato text, uf text, "
            "legislatura int, inicio date, fim date, condicao text)"
        )
        with conn.cursor() as c, c.copy(
            "copy stage_senado_mandato (codigo, codigo_mandato, uf, legislatura, inicio, fim, condicao) from stdin"
        ) as copia:
            for registro in df.select("codigo", "codigo_mandato", "uf", "legislatura", "inicio", "fim",
                                      "condicao").iter_rows():
                copia.write_row(registro)
        # Linha anterior a 018 (codigo nulo) com VARIOS mandatos da coleta no mesmo inicio (o caso do 6295: 582 e
        # 592): nao ha como saber qual dos codigos e dela, e adivinhar alargaria a janela que o invariante do
        # voto usa. Antes isto abandonava a linha em silencio e a carga criava uma terceira; agora levanta,
        # nomeando, e nada e gravado. O operador decide qual codigo a linha antiga tem (ou a apaga).
        ambiguas = conn.execute(
            "select i.id_externo, s.inicio, array_agg(distinct s.codigo_mandato order by s.codigo_mandato) "
            "from stage_senado_mandato s join pessoa_identificador i on i.sistema = 'senado' and i.id_externo = s.codigo "
            "join mandato m on m.pessoa_id = i.pessoa_id and m.cargo = 'senador' and m.inicio = s.inicio "
            "and m.codigo_mandato is null "
            "group by i.id_externo, s.inicio having count(distinct s.codigo_mandato) > 1").fetchall()
        if ambiguas:
            raise ValueError(
                "mandato anterior a 018 sem codigo, e a coleta traz mais de um mandato no mesmo inicio: "
                + "; ".join(f"senador {c} inicio {i} codigos {cods}" for c, i, cods in ambiguas)
                + ". Nao ha como saber qual codigo e da linha antiga; nada foi gravado")
        conn.execute(
            "update mandato m set codigo_mandato = s.codigo_mandato from stage_senado_mandato s "
            "join pessoa_identificador i on i.sistema = 'senado' and i.id_externo = s.codigo "
            "where m.pessoa_id = i.pessoa_id and m.cargo = 'senador' and m.inicio = s.inicio "
            "and m.codigo_mandato is null")
        gravadas = conn.execute(
            "insert into mandato (pessoa_id, cargo, uf, legislatura, inicio, fim, condicao, codigo_mandato, coleta_id) "
            "select i.pessoa_id, 'senador', s.uf, s.legislatura, s.inicio, s.fim, s.condicao, s.codigo_mandato, %s "
            "from stage_senado_mandato s join pessoa_identificador i "
            "on i.sistema = 'senado' and i.id_externo = s.codigo "
            "on conflict (pessoa_id, cargo, inicio, codigo_mandato) do update set uf = excluded.uf, "
            "legislatura = excluded.legislatura, fim = excluded.fim, condicao = excluded.condicao, "
            "coleta_id = excluded.coleta_id",
            (coleta_id,),
        ).rowcount
        conn.execute("drop table stage_senado_mandato")
    _registrar_descartados(conn, coleta_id, 0)
    return gravadas


def carregar_senado_detalhe(conn, coleta_id: int) -> int:
    """Preenche nascimento, uf_nascimento e municipio_nasc da pessoa ja criada pela lista de senadores.

    Nao cria pessoa: senador sem identificador ('senado', codigo) falha alto. Idempotente.
    `DataNascimento` e obrigatoria (medida em 81 de 81); `Naturalidade` e `UfNaturalidade` sao
    opcionais (ausentes em 8 de 81) e nunca apagam valor ja gravado. `pessoa.nascimento_coleta_id`
    recebe esta coleta sempre que o corpo e carregado (ver a migracao 007). Devolve as linhas
    atualizadas.
    """
    caminho = _coleta_do_senado(conn, coleta_id, lambda r: r.startswith("detalhe_"))
    bruto = pl.read_parquet(caminho)
    # o bruto e copia exata (sem coluna injetada); o default nulo das opcionais e desta carga
    for opcional in ("UfNaturalidade", "Naturalidade"):
        if opcional not in bruto.columns:
            bruto = bruto.with_columns(pl.lit(None, dtype=pl.String).alias(opcional))
    df = bruto.select(
        codigo=_vazio_para_nulo("CodigoParlamentar"),
        # estrito: formato de data novo na fonte falha alto em vez de virar NULL em silencio
        nascimento=_vazio_para_nulo("DataNascimento").str.to_date("%Y-%m-%d"),
        uf_nascimento=_vazio_para_nulo("UfNaturalidade"),
        municipio_nasc=_vazio_para_nulo("Naturalidade"),
    )
    if df["codigo"].null_count():
        raise ValueError("detalhe de senador sem CodigoParlamentar")
    sem_data = df.filter(pl.col("nascimento").is_null())["codigo"].to_list()
    if sem_data:
        raise ValueError(f"detalhe de senador sem DataNascimento (CodigoParlamentar {', '.join(sem_data)})")
    codigos = df["codigo"].to_list()
    conhecidos = {r[0] for r in conn.execute(
        "select id_externo from pessoa_identificador where sistema = 'senado' and id_externo = any(%s)",
        (codigos,),
    )}
    sem_pessoa = sorted(set(codigos) - conhecidos)
    if sem_pessoa:
        raise ValueError(f"detalhe de senador sem pessoa carregada (CodigoParlamentar {', '.join(sem_pessoa)})")
    atualizadas = 0
    with conn.transaction():
        for codigo, nascimento, uf, municipio in df.iter_rows():
            atualizadas += conn.execute(
                "update pessoa set nascimento = %s, uf_nascimento = coalesce(%s, uf_nascimento), "
                "municipio_nasc = coalesce(%s, municipio_nasc), nascimento_coleta_id = %s "
                "from pessoa_identificador i where i.pessoa_id = pessoa.id and i.sistema = 'senado' "
                "and i.id_externo = %s",
                (nascimento, uf, municipio, coleta_id, codigo),
            ).rowcount
    _registrar_descartados(conn, coleta_id, 0)
    return atualizadas


# ---------------------------------------------------------------------------------------------
# Tarefa 9: mandato dos deputados, votacoes, votos, orientacoes e exercicio do senador.
# ---------------------------------------------------------------------------------------------

# Vocabularios FECHADOS: valor novo na fonte falha alto em vez de virar voto ou orientacao sem rotulo.
VOTOS_DA_CAMARA = frozenset({"Sim", "Não", "Abstenção", "Obstrução", "Artigo 17"})
ORIENTACOES_DA_CAMARA = frozenset({"Sim", "Não", "Obstrução", "Liberado"})
RESULTADO_SENADO = {"A": True, "R": False}
FORMATO_DATA_HORA = "%Y-%m-%dT%H:%M:%S"


def _pessoas_por_sistema(conn, sistema: str, ids: list[str], descricao: str) -> dict[str, int]:
    """`id_externo` para `pessoa_id` de quem tem identificador no sistema; o que faltar falha alto, nomeado."""
    achados = dict(conn.execute(
        "select id_externo, pessoa_id from pessoa_identificador where sistema = %s and id_externo = any(%s)",
        (sistema, ids)).fetchall())
    faltando = sorted(set(ids) - set(achados))
    if faltando:
        raise ValueError(f"{descricao} sem pessoa carregada ({sistema}: {', '.join(faltando[:10])}"
                         f"{'...' if len(faltando) > 10 else ''}; {len(faltando)} no total)")
    return achados


def _votacoes_por_casa(conn, casa: str, ids: list[str]) -> dict[str, int]:
    achados = dict(conn.execute(
        "select id_externo, id from votacao where casa = %s and id_externo = any(%s)", (casa, ids)).fetchall())
    faltando = sorted(set(ids) - set(achados))
    if faltando:
        raise ValueError(f"votacao nao carregada ({casa}: {', '.join(faltando[:10])}"
                         f"{'...' if len(faltando) > 10 else ''}; {len(faltando)} no total): "
                         f"carregue as votacoes antes")
    return achados


def _fora_do_vocabulario(df: pl.DataFrame, coluna: str, vocabulario, descricao: str) -> None:
    desconhecidos = sorted(
        df.filter(pl.col(coluna).is_not_null() & ~pl.col(coluna).is_in(list(vocabulario)))[coluna].unique())
    if desconhecidos:
        raise ValueError(f"{descricao} fora do vocabulario conhecido: {desconhecidos[:10]}")


VOTOS_SEM_MANDATO_ATIVO = """
select vo.id_externo, p.id, s.uf, array_agg(distinct m.uf) filter (where m.uf is not null)
from {stage} s join votacao vo on vo.id = s.votacao_id join pessoa p on p.id = s.pessoa_id
left join mandato m on m.pessoa_id = s.pessoa_id and m.cargo = %(cargo)s
where not exists (
    select 1 from mandato m2
    where m2.pessoa_id = s.pessoa_id and m2.cargo = %(cargo)s
      and vo.data between m2.inicio and coalesce(m2.fim, '9999-12-31')
      and (not %(exercicio)s or exists (
            select 1 from mandato_exercicio e where e.mandato_id = m2.id
              and vo.data between e.inicio and coalesce(e.fim, '9999-12-31')))
      and (s.uf is null or m2.uf is null or m2.uf = s.uf))
group by vo.id_externo, p.id, s.uf
order by 1, 2
"""


def _exigir_voto_com_mandato(conn, stage: str, cargo: str, exercicio: bool) -> None:
    """Pos-condicao (Ruling 97), DENTRO da transacao, sobre as linhas que ESTA transacao inseriu.

    Todo voto tem de ter, na data da votacao, mandato do cargo da casa (e, no Senado, janela de exercicio
    aberta) e na UF que a propria fonte diz no voto. Quebrou: levanta nomeando as linhas e a transacao
    inteira e desfeita. Era so um teste; invariante mantido so por teste nao se mantem.

    O QUE ELA NAO PEGA, e e dito aqui para ninguem supor mais: um voto movido para OUTRO parlamentar da
    mesma UF no mesmo termo (o teste so pelo termo na Camara) tem mandato ativo e passa. A UF pega a troca
    entre estados, que e a maioria das trocas, e nao as de dentro da bancada estadual.
    """
    orfaos = conn.execute(VOTOS_SEM_MANDATO_ATIVO.format(stage=stage), {"cargo": cargo, "exercicio": exercicio}).fetchall()
    if orfaos:
        amostra = "; ".join(f"votacao {v} pessoa {p} (uf do voto {u}, uf dos mandatos {ufs})" for v, p, u, ufs in orfaos[:10])
        raise ValueError(
            f"{len(orfaos)} voto(s) sem mandato de {cargo} ativo na data da votacao"
            f"{' e em exercicio' if exercicio else ''}, na UF do voto: {amostra}. "
            f"A identidade pode ter grudado o voto na pessoa errada; nada foi gravado")


def carregar_camara_mandatos(conn, coleta_id: int, coleta_legislaturas_id: int) -> int:
    """Upsert do mandato de deputado federal por legislatura, chave (pessoa_id, cargo, inicio).

    Duas coletas, porque a fonte e dividida: a listagem `/deputados?idLegislatura=N` da QUEM (sem datas)
    e `legislaturas.csv` da as datas. O mandato guarda o TERMO (a legislatura inteira), o mesmo nivel do
    Senado: titular e suplente da mesma cadeira ficam com a mesma janela, e `condicao` fica nulo (so
    `/deputados/{id}/historico` traz titular ou suplente, e a Tarefa 13 o coleta). `partido` e o mais
    recente da listagem (ver o comentario na agregacao); o partido de CADA voto vive em voto.partido.

    O deputado tem de estar carregado antes (`carregar_camara_deputados`): id sem pessoa falha alto.
    Legislatura sem data de inicio falha alto (`mandato.inicio` e NOT NULL). Nada e gravado parcialmente.
    """
    caminho = _caminho_da_coleta(conn, coleta_id, camara.FONTE_API, lambda r: r.startswith("deputados_legislatura_"),
                                 "uma listagem de deputados por legislatura")
    caminho_legs = _caminho_da_coleta(conn, coleta_legislaturas_id, FONTE, lambda r: r == camara.RECURSO_LEGISLATURAS,
                                      "o arquivo de legislaturas da Camara")
    bruto = pl.read_parquet(caminho)
    if "siglaPartido" not in bruto.columns:
        bruto = bruto.with_columns(pl.lit(None, dtype=pl.String).alias("siglaPartido"))
    lista = bruto.select(
        id_externo=_vazio_para_nulo("id"),
        uf=_vazio_para_nulo("siglaUf"),
        partido=_vazio_para_nulo("siglaPartido"),
        legislatura=_vazio_para_nulo("idLegislatura").cast(pl.Int32),
    )
    if lista["id_externo"].null_count() or lista["legislatura"].null_count():
        raise ValueError("deputado sem id ou sem idLegislatura na listagem")
    ufs = lista.group_by("id_externo", "legislatura").agg(pl.col("uf").drop_nulls().n_unique().alias("n"))
    com_varias = ufs.filter(pl.col("n") > 1)["id_externo"].to_list()
    if com_varias:
        raise ValueError(f"deputado com mais de uma UF na listagem (id {', '.join(com_varias[:10])})")
    # A listagem repete o deputado por partido, em ordem CRONOLOGICA (medido na legislatura 57: dos 177
    # deputados que trocaram e votaram em 2026, o ULTIMO item e o partido do ultimo voto em 175, e o primeiro
    # so em 4; e o primeiro e o partido do primeiro voto de 2023 em 155). `partido` e entao o mais recente da
    # listagem, o do FIM do termo, e nao "o partido do mandato", que quem troca de partido nao tem.
    lista = lista.group_by("id_externo", "legislatura", maintain_order=True).agg(
        pl.col("uf").drop_nulls().first(), pl.col("partido").drop_nulls().last())

    legs = pl.read_parquet(caminho_legs).select(
        legislatura=_vazio_para_nulo("idLegislatura").cast(pl.Int32),
        # estrito: formato de data novo na fonte falha alto em vez de virar NULL em silencio
        inicio=_vazio_para_nulo("dataInicio").str.to_date("%Y-%m-%d"),
        fim=_vazio_para_nulo("dataFim").str.to_date("%Y-%m-%d"),
    )
    datas = {r["legislatura"]: r for r in legs.iter_rows(named=True)}
    for leg in sorted(lista["legislatura"].unique().to_list()):
        if leg not in datas:
            raise ValueError(f"legislatura {leg} sem linha em legislaturas.csv")
        if datas[leg]["inicio"] is None:
            raise ValueError(f"legislatura {leg} sem dataInicio em legislaturas.csv")
    pessoas = _pessoas_por_sistema(conn, "camara", lista["id_externo"].unique().to_list(), "mandato de deputado")

    with conn.transaction():
        conn.execute(
            "create temp table stage_camara_mandato (pessoa_id bigint, uf text, partido text, legislatura int, "
            "inicio date, fim date)")
        with conn.cursor() as c, c.copy(
            "copy stage_camara_mandato (pessoa_id, uf, partido, legislatura, inicio, fim) from stdin"
        ) as copia:
            for id_externo, legislatura, uf, partido in lista.select(
                    "id_externo", "legislatura", "uf", "partido").iter_rows():
                copia.write_row((pessoas[id_externo], uf, partido, legislatura, datas[legislatura]["inicio"],
                                 datas[legislatura]["fim"]))
        # `condicao` fica fora do conflito: a Tarefa 13 a preenche, e uma recarga nao a apaga
        gravadas = conn.execute(
            "insert into mandato (pessoa_id, cargo, uf, partido, legislatura, inicio, fim, coleta_id) "
            "select pessoa_id, 'deputado_federal', uf, partido, legislatura, inicio, fim, %s from stage_camara_mandato "
            "on conflict (pessoa_id, cargo, inicio, codigo_mandato) do update set uf = excluded.uf, "
            "partido = excluded.partido, legislatura = excluded.legislatura, fim = excluded.fim, "
            "coleta_id = excluded.coleta_id",
            (coleta_id,),
        ).rowcount
        conn.execute("drop table stage_camara_mandato")
    _registrar_descartados(conn, coleta_id, bruto.height - lista.height)
    return gravadas


def carregar_camara_votacoes(conn, coleta_id: int) -> int:
    """Upsert das votacoes de um ano, chave (casa, id_externo). NAO mexe em `nominal`.

    `nominal` da Camara e ligado por `carregar_votos`, quando ha voto individual; recarregar a lista de
    votacoes nao pode rebaixa-lo (o banco recusaria, ha voto apontando para a votacao). Devolve as linhas
    gravadas.
    """
    caminho = _caminho_da_coleta(conn, coleta_id, FONTE, lambda r: r.startswith("votacoes_"),
                                 "um arquivo de votacoes da Camara")
    df = pl.read_parquet(caminho).select(
        id_externo=_vazio_para_nulo("id"),
        data=_vazio_para_nulo("data").str.to_date("%Y-%m-%d"),
        data_hora=_vazio_para_nulo("dataHoraRegistro").str.to_datetime(FORMATO_DATA_HORA),
        orgao=_vazio_para_nulo("siglaOrgao"),
        descricao=_vazio_para_nulo("descricao"),
        aprovacao_fonte=_vazio_para_nulo("aprovacao"),
    )
    if df["id_externo"].null_count() or df["data"].null_count():
        raise ValueError("votacao sem id ou sem data")
    _fora_do_vocabulario(df, "aprovacao_fonte", {"0", "1"}, "aprovacao")
    df = df.with_columns(
        aprovacao=pl.when(pl.col("aprovacao_fonte").is_null()).then(None).otherwise(pl.col("aprovacao_fonte") == "1")
    ).drop("aprovacao_fonte")

    with conn.transaction():
        conn.execute(
            "create temp table stage_votacao (id_externo text, data date, data_hora timestamp, orgao text, "
            "descricao text, aprovacao boolean)")
        with conn.cursor() as c, c.copy(
            "copy stage_votacao (id_externo, data, data_hora, orgao, descricao, aprovacao) from stdin"
        ) as copia:
            for registro in df.select("id_externo", "data", "data_hora", "orgao", "descricao", "aprovacao").iter_rows():
                copia.write_row(registro)
        gravadas = conn.execute(
            "insert into votacao (casa, id_externo, data, data_hora, orgao, descricao, aprovacao, coleta_id) "
            "select 'camara', id_externo, data, data_hora, orgao, descricao, aprovacao, %s from stage_votacao "
            "on conflict (casa, id_externo) do update set data = excluded.data, data_hora = excluded.data_hora, "
            "orgao = excluded.orgao, descricao = excluded.descricao, aprovacao = excluded.aprovacao, "
            "coleta_id = excluded.coleta_id",
            (coleta_id,),
        ).rowcount
        conn.execute("drop table stage_votacao")
    _registrar_descartados(conn, coleta_id, 0)
    return gravadas


def carregar_votos(conn, coleta_id: int) -> int:
    """Upsert dos votos individuais de um ano da Camara, chave (votacao_id, pessoa_id). Devolve as linhas gravadas.

    Tres falhas altas, todas antes de gravar: votacao que nao foi carregada, deputado sem pessoa e voto
    fora do vocabulario. Voto com campo vazio nao e voto: e descartado e CONTADO em `coleta.descartados` (e no
    log), que sobrevive ao processo (medido: 421 linhas da votacao 2576389-4, de 2025-10-29, vem inteiras
    sem o campo). A votacao so vira `nominal` se
    sobrar voto com conteudo: o banco impede voto em votacao nao nominal (migracao 017).
    """
    caminho = _caminho_da_coleta(conn, coleta_id, FONTE, lambda r: r.startswith("votos_"),
                                 "um arquivo de votos da Camara")
    df = pl.read_parquet(caminho).select(
        id_votacao=_vazio_para_nulo("idVotacao"),
        deputado=_vazio_para_nulo("deputado_id"),
        voto=_vazio_para_nulo("voto"),
        partido=_vazio_para_nulo("deputado_siglaPartido"),
        uf=_vazio_para_nulo("deputado_siglaUf"),
        data_hora=_vazio_para_nulo("dataHoraVoto").str.to_datetime(FORMATO_DATA_HORA),
    )
    if df["id_votacao"].null_count() or df["deputado"].null_count():
        raise ValueError("voto sem idVotacao ou sem deputado_id")
    _fora_do_vocabulario(df, "voto", VOTOS_DA_CAMARA, "voto")
    vazios = df.filter(pl.col("voto").is_null())
    if vazios.height:
        logger.warning("%d voto(s) com campo vazio descartado(s), de %d votacao(oes): %s", vazios.height,
                       vazios["id_votacao"].n_unique(), ", ".join(sorted(vazios["id_votacao"].unique())[:10]))
    df = df.filter(pl.col("voto").is_not_null())
    votacoes = _votacoes_por_casa(conn, "camara", df["id_votacao"].unique().to_list())
    pessoas = _pessoas_por_sistema(conn, "camara", df["deputado"].unique().to_list(), "voto de deputado")

    with conn.transaction():
        conn.execute(
            "create temp table stage_voto (votacao_id bigint, pessoa_id bigint, voto text, partido text, "
            "uf text, data_hora timestamp)")
        with conn.cursor() as c, c.copy(
            "copy stage_voto (votacao_id, pessoa_id, voto, partido, uf, data_hora) from stdin"
        ) as copia:
            for id_votacao, deputado, voto, partido, uf, data_hora in df.iter_rows():
                copia.write_row((votacoes[id_votacao], pessoas[deputado], voto, partido, uf, data_hora))
        # ANTES do insert: a chave estrangeira composta de `voto` so aceita votacao ja nominal
        conn.execute("update coleta set descartados = %s where id = %s", (vazios.height, coleta_id))
        conn.execute("update votacao set nominal = true where id in (select votacao_id from stage_voto) and not nominal")
        gravadas = conn.execute(
            "insert into voto (votacao_id, pessoa_id, voto, partido, uf, data_hora, coleta_id) "
            "select votacao_id, pessoa_id, voto, partido, uf, data_hora, %s from stage_voto "
            "on conflict (votacao_id, pessoa_id) do update set voto = excluded.voto, partido = excluded.partido, "
            "uf = excluded.uf, data_hora = excluded.data_hora, coleta_id = excluded.coleta_id",
            (coleta_id,),
        ).rowcount
        _exigir_voto_com_mandato(conn, "stage_voto", "deputado_federal", exercicio=False)
        conn.execute("drop table stage_voto")
    return gravadas


def carregar_bloco(conn, coleta_id: int) -> int:
    """Upsert da composicao de um bloco (`/blocos/{id}` e `/partidos`), chave (bloco_id, sigla).

    So existe composicao para o que `camara.BLOCOS_COM_RECURSO` cura. O bloco e a legislatura dele vem do corpo.
    """
    caminho = _caminho_da_coleta(conn, coleta_id, camara.FONTE_API, lambda r: r.startswith("bloco_"),
                                 "a composicao de um bloco da Camara")
    df = pl.read_parquet(caminho).select(
        bloco_id=_vazio_para_nulo("bloco_id"), legislatura=_vazio_para_nulo("idLegislatura").cast(pl.Int32),
        bloco_nome=_vazio_para_nulo("bloco_nome"), sigla=_vazio_para_nulo("sigla"), origem=_vazio_para_nulo("origem"))
    if any(df[c].null_count() for c in df.columns):
        raise ValueError("bloco sem id, legislatura, nome ou sigla de partido")
    with conn.transaction():
        conn.execute("create temp table stage_bloco (bloco_id text, legislatura int, bloco_nome text, sigla text, origem text)")
        with conn.cursor() as c, c.copy(
            "copy stage_bloco (bloco_id, legislatura, bloco_nome, sigla, origem) from stdin"
        ) as copia:
            for registro in df.iter_rows():
                copia.write_row(registro)
        gravadas = conn.execute(
            "insert into bloco_partido (bloco_id, legislatura, bloco_nome, sigla, origem, coleta_id) "
            "select bloco_id, legislatura, bloco_nome, sigla, origem, %s from stage_bloco "
            "on conflict (bloco_id, sigla) do update set legislatura = excluded.legislatura, "
            "bloco_nome = excluded.bloco_nome, origem = excluded.origem, coleta_id = excluded.coleta_id", (coleta_id,)).rowcount
        conn.execute("drop table stage_bloco")
    _registrar_descartados(conn, coleta_id, 0)
    return gravadas


def _ligar_bancadas_de_bloco(conn, bancadas: list[str], coleta_id: int) -> None:
    """Conclui, para cada bancada de bloco, se ha composicao publicada (Ruling 99).

    - o nome casa com UM bloco com recurso: ligada a ele;
    - o nome casa com MAIS DE UM: falha alto, nao escolhe;
    - nao casa com nenhum e esta em `BANCADAS_DE_BLOCO_SEM_COMPOSICAO`: registrada como sem composicao;
    - nao casa com nenhum e nao esta na tabela: falha alto (string nova, sem deriva silenciosa).
    Casar e contradizer a tabela fechada tambem falha alto.
    """
    blocos = conn.execute("select distinct bloco_id, bloco_nome from bloco_partido order by bloco_id").fetchall()
    for bancada in bancadas:
        casam = [b for b, nome in blocos if camara.abreviacao_casa_com_bloco(bancada, nome)]
        conhecida = camara.BANCADAS_DE_BLOCO_SEM_COMPOSICAO.get(bancada)
        if len(casam) > 1:
            raise ValueError(f"a bancada {bancada!r} casa com mais de um bloco com recurso ({casam}): nao escolho")
        if casam and conhecida:
            raise ValueError(f"a bancada {bancada!r} esta em BANCADAS_DE_BLOCO_SEM_COMPOSICAO mas casa com o bloco {casam[0]}")
        if not casam and not conhecida:
            raise ValueError(
                f"bancada de bloco {bancada!r} sem recurso na API e fora de BANCADAS_DE_BLOCO_SEM_COMPOSICAO: "
                f"string nova da fonte, ou o bloco ainda nao foi carregado (carregar_bloco antes de carregar_orientacoes)")
        conn.execute(
            "insert into bancada_bloco (bancada, bloco_id, motivo, coleta_id) values (%s, %s, %s, %s) "
            "on conflict (bancada) do update set bloco_id = excluded.bloco_id, motivo = excluded.motivo, "
            "coleta_id = excluded.coleta_id",
            (bancada, casam[0] if casam else None, None if casam else conhecida, coleta_id))
        conn.execute("delete from bancada_bloco_membro where bancada = %s", (bancada,))
        if casam:
            # Ruling 100: so os partidos que o nome DESTE ano nomeia (prefixo) tem evidencia datada
            nome = next(n for b, n in blocos if b == casam[0])
            nomeados = {camara._normaliza(u) for u in camara.membros_nomeados(bancada, nome)}
            siglas = [s for (s,) in conn.execute("select sigla from bloco_partido where bloco_id = %s", (casam[0],))
                      if camara._normaliza(s) in nomeados]
            if not siglas:
                raise ValueError(f"a bancada {bancada!r} casa com o bloco {casam[0]} mas nomeia nenhum partido dele")
            for sigla in siglas:
                conn.execute("insert into bancada_bloco_membro (bancada, sigla, bloco_id, coleta_id) values (%s, %s, %s, %s)",
                             (bancada, sigla, casam[0], coleta_id))


BLOCO_COM_MEMBRO_DE_LINHA_PROPRIA = """
select vo.id_externo, ob.bancada, bp.sigla, op.bancada
from orientacao ob
join bancada_bloco_membro bp on bp.bancada = ob.bancada
join votacao vo on vo.id = ob.votacao_id
join orientacao op on op.votacao_id = ob.votacao_id and op.bancada <> ob.bancada
 and (coalesce((select a.sigla from partido_apelido a where a.nome = upper(op.bancada)), upper(op.bancada)) = upper(bp.sigla)
      or (op.bancada like 'Fdr %%' and upper(bp.sigla) = any (string_to_array(upper(substr(op.bancada, 5)), '-'))))
where ob.votacao_id = any(%s)
order by 1, 2, 3
"""


def carregar_orientacoes(conn, coleta_id: int) -> int:
    """Upsert da orientacao de bancada de um ano da Camara, chave (votacao_id, bancada).

    Orientacao vazia (a bancada nao orientou: 1205 de 4947 linhas em 2025) nao e orientacao e nao e
    gravada. A votacao tem de existir; valor fora do vocabulario falha alto.
    """
    caminho = _caminho_da_coleta(conn, coleta_id, FONTE, lambda r: r.startswith("orientacoes_"),
                                 "um arquivo de orientacoes da Camara")
    df = pl.read_parquet(caminho).select(
        id_votacao=_vazio_para_nulo("idVotacao"),
        bancada=_vazio_para_nulo("siglaBancada"),
        orientacao=_vazio_para_nulo("orientacao"),
    )
    if df["id_votacao"].null_count() or df["bancada"].null_count():
        raise ValueError("orientacao sem idVotacao ou sem siglaBancada")
    _fora_do_vocabulario(df, "orientacao", ORIENTACOES_DA_CAMARA, "orientacao")
    vazias = df["orientacao"].null_count()
    df = df.filter(pl.col("orientacao").is_not_null())
    votacoes = _votacoes_por_casa(conn, "camara", df["id_votacao"].unique().to_list())

    with conn.transaction():
        conn.execute("update coleta set descartados = %s where id = %s", (vazias, coleta_id))
        _ligar_bancadas_de_bloco(conn, sorted(b for b in df["bancada"].unique().to_list() if camara.eh_bancada_de_bloco(b)),
                                 coleta_id)
        conn.execute("create temp table stage_orientacao (votacao_id bigint, bancada text, orientacao text)")
        with conn.cursor() as c, c.copy(
            "copy stage_orientacao (votacao_id, bancada, orientacao) from stdin"
        ) as copia:
            for id_votacao, bancada, orientacao in df.iter_rows():
                copia.write_row((votacoes[id_votacao], bancada, orientacao))
        gravadas = conn.execute(
            "insert into orientacao (votacao_id, bancada, orientacao, coleta_id) "
            "select votacao_id, bancada, orientacao, %s from stage_orientacao "
            "on conflict (votacao_id, bancada) do update set orientacao = excluded.orientacao, "
            "coleta_id = excluded.coleta_id",
            (coleta_id,),
        ).rowcount
        # Guarda da composicao: a API publica a composicao de HOJE, e a orientacao e de uma data. Se um membro do
        # bloco tem linha PROPRIA (ou da federacao) na mesma votacao em que o bloco orientou, ele nao estava no
        # bloco naquele dia, e a composicao nao vale para aquela votacao. Falha alto, nomeando.
        conflitos = conn.execute(BLOCO_COM_MEMBRO_DE_LINHA_PROPRIA, (list(votacoes.values()),)).fetchall()
        if conflitos:
            raise ValueError(
                f"{len(conflitos)} caso(s) de membro do bloco com linha propria na mesma votacao, o que contradiz a "
                "composicao publicada: " + "; ".join(f"votacao {v} bloco {b} membro {s} bancada {o}"
                                                     for v, b, s, o in conflitos[:10]))
        conn.execute("drop table stage_orientacao")
    return gravadas


def carregar_senado_votos(conn, coleta_id: int) -> int:
    """Upsert das votacoes do Senado e dos votos nominais de um intervalo. Devolve os votos gravados.

    Uma coleta traz as duas coisas (`GET /votacao` aninha `votos` na votacao), entao esta carga grava
    `votacao` e `voto` juntas. `nominal` e o que a fonte declara (`votacaoSecreta = 'N'`); em votacao
    secreta `votos` e so presenca e nada vira voto. Em votacao nominal, Sim, Não, Abstenção e
    "Presidente (art. 51 RISF)" sao voto, as ausencias e presencas (P-NRV, AP, MIS, LS, LP, NCom, NA) sao
    descartadas, e sigla fora desses dois conjuntos falha alto. O senador tem de estar carregado
    (`carregar_senado_senadores`): codigo sem pessoa falha alto, nomeado.
    """
    caminho = _coleta_do_senado(conn, coleta_id, lambda r: r.startswith(senado.RECURSO_VOTACOES_PREFIXO))
    bruto = pl.read_parquet(caminho)
    for opcional in ("informeLegislativo", "descricaoVotacao", "resultadoVotacao"):
        if opcional not in bruto.columns:
            bruto = bruto.with_columns(pl.lit(None, dtype=pl.String).alias(opcional))
    df = bruto.select(
        id_externo=_vazio_para_nulo("codigoSessaoVotacao"),
        data=_vazio_para_nulo("dataSessao").str.to_date("%Y-%m-%d"),
        secreta=_vazio_para_nulo("votacaoSecreta"),
        descricao=_vazio_para_nulo("descricaoVotacao"),
        resultado=_vazio_para_nulo("resultadoVotacao"),
        informe=pl.col("informeLegislativo"),
        votos=pl.col("votos"),
    )
    if df["id_externo"].null_count() or df["data"].null_count():
        raise ValueError("votacao do Senado sem codigoSessaoVotacao ou sem dataSessao")
    _fora_do_vocabulario(df, "secreta", {"S", "N"}, "votacaoSecreta")
    _fora_do_vocabulario(df, "resultado", set(RESULTADO_SENADO), "resultadoVotacao")

    votacoes: list[tuple] = []
    votos: list[tuple] = []     # (id_externo, codigo, voto, partido, uf)
    ausencias = 0               # presenca e ausencia de votacao nominal: descartadas, e contadas em coleta.descartados
    for r in df.iter_rows(named=True):
        informe = json.loads(r["informe"]) if r["informe"] else {}
        nominal = r["secreta"] == "N"
        votacoes.append((r["id_externo"], r["data"], (informe or {}).get("siglaColegiado"), r["descricao"],
                         RESULTADO_SENADO.get(r["resultado"]), nominal))
        if not nominal:
            continue
        for v in (json.loads(r["votos"]) if r["votos"] else []):
            sigla = v.get("siglaVotoParlamentar")
            if sigla in senado.VOTO_SEM_VOTO:
                ausencias += 1
                continue
            if sigla not in senado.VOTOS_DO_SENADO:
                raise ValueError(f"voto do Senado fora do vocabulario conhecido: {sigla!r} "
                                 f"(votacao {r['id_externo']}, senador {v.get('codigoParlamentar')})")
            votos.append((r["id_externo"], str(v["codigoParlamentar"]), sigla,
                          v.get("siglaPartidoParlamentar"), v.get("siglaUFParlamentar")))
    # A descricao diz COMO OBTER, e agora pode: quem vota e nao esta na lista em exercicio e o
    # ex-senador do Ruling 95, e a porta que o traz passou a existir. Antes dela a mensagem nomeava
    # os codigos e nao tinha conselho possivel.
    #
    # SAO DOIS PASSOS, e medi isso executando o conselho: `--senado-legislatura` traz a PESSOA, e a
    # carga passa a reprovar na pos-condicao seguinte ("sem mandato de senador ativo na data"),
    # porque o mandato do ex-senador vem de `mandatos_{codigo}`, que e recurso DEPENDENTE (o nome
    # dele precisa do codigo, e o codigo so esta no banco depois do primeiro passo). Conselho de um
    # passo so trocaria uma parede por outra, que e o defeito que esta tarefa ja pagou tres vezes.
    pessoas = _pessoas_por_sistema(
        conn, "senado", sorted({v[1] for v in votos}),
        "voto de senador (quem votou e nao esta em exercicio e o ex-senador do Ruling 95, e ele "
        "precisa de DOIS passos, nesta ordem: `portal collect --senado-legislatura N` com a "
        "legislatura da votacao e `portal load` criam a pessoa; so entao `portal collect "
        "--dependentes` e `portal load` de novo trazem o mandato dele, sem o qual a pos-condicao do "
        "voto reprova)")

    with conn.transaction():
        conn.execute("update coleta set descartados = %s where id = %s", (ausencias, coleta_id))
        conn.execute(
            "create temp table stage_votacao_senado (id_externo text, data date, orgao text, descricao text, "
            "aprovacao boolean, nominal boolean)")
        with conn.cursor() as c, c.copy(
            "copy stage_votacao_senado (id_externo, data, orgao, descricao, aprovacao, nominal) from stdin"
        ) as copia:
            for registro in votacoes:
                copia.write_row(registro)
        conn.execute(
            "insert into votacao (casa, id_externo, data, orgao, descricao, aprovacao, nominal, coleta_id) "
            "select 'senado', id_externo, data, orgao, descricao, aprovacao, nominal, %s from stage_votacao_senado "
            "on conflict (casa, id_externo) do update set data = excluded.data, orgao = excluded.orgao, "
            "descricao = excluded.descricao, aprovacao = excluded.aprovacao, nominal = excluded.nominal, "
            "coleta_id = excluded.coleta_id",
            (coleta_id,),
        )
        conn.execute("drop table stage_votacao_senado")
        ids = _votacoes_por_casa(conn, "senado", [v[0] for v in votacoes])
        conn.execute(
            "create temp table stage_voto_senado (votacao_id bigint, pessoa_id bigint, voto text, partido text, uf text)")
        with conn.cursor() as c, c.copy(
            "copy stage_voto_senado (votacao_id, pessoa_id, voto, partido, uf) from stdin"
        ) as copia:
            for id_externo, codigo, sigla, partido, uf in votos:
                copia.write_row((ids[id_externo], pessoas[codigo], sigla, partido, uf))
        gravadas = conn.execute(
            "insert into voto (votacao_id, pessoa_id, voto, partido, uf, coleta_id) "
            "select votacao_id, pessoa_id, voto, partido, uf, %s from stage_voto_senado "
            "on conflict (votacao_id, pessoa_id) do update set voto = excluded.voto, partido = excluded.partido, "
            "uf = excluded.uf, coleta_id = excluded.coleta_id",
            (coleta_id,),
        ).rowcount
        _exigir_voto_com_mandato(conn, "stage_voto_senado", "senador", exercicio=True)
        conn.execute("drop table stage_voto_senado")
    return gravadas


def _data_estrita(texto: str):
    return pl.Series([texto]).str.to_date("%Y-%m-%d")[0]


def carregar_senado_exercicios(conn, coleta_id: int) -> int:
    """Upsert das janelas de exercicio de um senador, chave (mandato_id, codigo_exercicio).

    Sai do Parquet bruto de `mandatos_{codigo}`, onde `Exercicios` e texto JSON: nada e recoletado. O
    mandato tem de estar carregado (`carregar_senado_mandatos`): o exercicio sem mandato falha alto,
    nomeado. `DataFim` ausente e janela aberta. Devolve as linhas gravadas.
    """
    caminho = _coleta_do_senado(conn, coleta_id, lambda r: r.startswith("mandatos_"))
    bruto = pl.read_parquet(caminho)
    if "Exercicios" not in bruto.columns:
        bruto = bruto.with_columns(pl.lit(None, dtype=pl.String).alias("Exercicios"))
    linhas = []
    for r in bruto.select(codigo=_vazio_para_nulo("CodigoParlamentar"),
                          codigo_mandato=_vazio_para_nulo("CodigoMandato"),
                          exercicios=pl.col("Exercicios")).iter_rows(named=True):
        for e in senado.exercicios_do_mandato(r["exercicios"]):
            linhas.append((r["codigo"], r["codigo_mandato"], str(e["CodigoExercicio"]), _data_estrita(e["DataInicio"]),
                           _data_estrita(e["DataFim"]) if e.get("DataFim") else None,
                           e.get("SiglaCausaAfastamento")))
    if not linhas:
        _registrar_descartados(conn, coleta_id, 0)
        return 0
    with conn.transaction():
        conn.execute(
            "create temp table stage_exercicio (codigo text, codigo_mandato text, codigo_exercicio text, "
            "inicio date, fim date, causa text)")
        with conn.cursor() as c, c.copy(
            "copy stage_exercicio (codigo, codigo_mandato, codigo_exercicio, inicio, fim, causa) from stdin"
        ) as copia:
            for registro in linhas:
                copia.write_row(registro)
        sem_mandato = [r[0] for r in conn.execute(
            "select distinct s.codigo from stage_exercicio s left join pessoa_identificador i "
            "on i.sistema = 'senado' and i.id_externo = s.codigo left join mandato m on m.pessoa_id = i.pessoa_id "
            "and m.cargo = 'senador' and m.codigo_mandato = s.codigo_mandato where m.id is null order by 1")]
        if sem_mandato:
            raise ValueError(f"exercicio de senador sem mandato carregado (CodigoParlamentar {', '.join(sem_mandato[:10])})")
        gravadas = conn.execute(
            "insert into mandato_exercicio (mandato_id, codigo_exercicio, inicio, fim, causa_afastamento, coleta_id) "
            "select m.id, s.codigo_exercicio, s.inicio, s.fim, s.causa, %s from stage_exercicio s "
            "join pessoa_identificador i on i.sistema = 'senado' and i.id_externo = s.codigo "
            "join mandato m on m.pessoa_id = i.pessoa_id and m.cargo = 'senador' and m.codigo_mandato = s.codigo_mandato "
            "on conflict (mandato_id, codigo_exercicio) do update set inicio = excluded.inicio, fim = excluded.fim, "
            "causa_afastamento = excluded.causa_afastamento, coleta_id = excluded.coleta_id",
            (coleta_id,),
        ).rowcount
        conn.execute("drop table stage_exercicio")
    _registrar_descartados(conn, coleta_id, 0)
    return gravadas


# ---------------------------------------------------------------------------------------------
# Tarefa 10: eventos, presenca de deputado em evento, proposicoes, autoria e tema.
# ---------------------------------------------------------------------------------------------

def _stage_e_copia(conn, tabela: str, colunas: str, linhas) -> None:
    """Cria a tabela temporaria `tabela` e a enche por COPY; `colunas` e `nome tipo, ...`."""
    conn.execute(f"create temp table {tabela} ({colunas})")
    nomes = ", ".join(c.split()[0] for c in colunas.split(","))
    with conn.cursor() as c, c.copy(f"copy {tabela} ({nomes}) from stdin") as copia:
        for registro in linhas:
            copia.write_row(registro)


def carregar_eventos(conn, coleta_id: int) -> int:
    """Upsert dos eventos de um ano da Camara, chave (casa, id_externo). Devolve as linhas gravadas.

    `deliberativo` sai do tipo do evento por `camara.TIPOS_DE_EVENTO`, que e fechada: tipo novo da fonte
    falha alto, nomeado, em vez de virar "nao deliberativo" em silencio. Evento cancelado e gravado (e a
    coluna `cancelado` o marca); a view de presenca o ignora. O LOCAL (`localCamara.*`, `localExterno`) tambem e
    gravado: a view do Plenario filtra por ele, e a premissa "Sessao Deliberativa e no Plenario" (4105 de 4105 em
    2001 a 2026) tem de ser conferivel no banco.
    """
    caminho = _caminho_da_coleta(conn, coleta_id, FONTE, lambda r: r.startswith("eventos_"),
                                 "um arquivo de eventos da Camara")
    df = pl.read_parquet(caminho).select(
        id_externo=_vazio_para_nulo("id"),
        # estrito: formato de data novo na fonte falha alto em vez de virar NULL em silencio
        data_hora=_vazio_para_nulo("dataHoraInicio").str.to_datetime(FORMATO_DATA_HORA),
        tipo=_vazio_para_nulo("descricaoTipo"),
        situacao=_vazio_para_nulo("situacao"),
        descricao=_vazio_para_nulo("descricao"),
        local_nome=_vazio_para_nulo("localCamara.nome"),
        local_predio=_vazio_para_nulo("localCamara.predio"),
        local_sala=_vazio_para_nulo("localCamara.sala"),
        local_andar=_vazio_para_nulo("localCamara.andar"),
        local_externo=_vazio_para_nulo("localExterno"),
    )
    if (df["id_externo"].null_count() or df["data_hora"].null_count() or df["tipo"].null_count()
            or df["situacao"].null_count()):
        raise ValueError("evento sem id, dataHoraInicio, descricaoTipo ou situacao")
    _fora_do_vocabulario(df, "tipo", camara.TIPOS_DE_EVENTO, "tipo de evento")
    df = df.with_columns(
        data=pl.col("data_hora").dt.date(),
        deliberativo=pl.col("tipo").replace_strict(camara.TIPOS_DE_EVENTO, return_dtype=pl.Boolean),
    )
    colunas = ("id_externo", "data", "data_hora", "tipo", "situacao", "descricao", "deliberativo", "local_nome",
               "local_predio", "local_sala", "local_andar", "local_externo")
    with conn.transaction():
        _stage_e_copia(conn, "stage_evento", "id_externo text, data date, data_hora timestamp, tipo text, "
                       "situacao text, descricao text, deliberativo boolean, local_nome text, local_predio text, "
                       "local_sala text, local_andar text, local_externo text", df.select(*colunas).iter_rows())
        gravadas = conn.execute(
            "insert into evento (casa, id_externo, data, data_hora, tipo, situacao, descricao, deliberativo, "
            "local_nome, local_predio, local_sala, local_andar, local_externo, coleta_id) "
            "select 'camara', id_externo, data, data_hora, tipo, situacao, descricao, deliberativo, local_nome, "
            "local_predio, local_sala, local_andar, local_externo, %s from stage_evento "
            "on conflict (casa, id_externo) do update set data = excluded.data, data_hora = excluded.data_hora, "
            "tipo = excluded.tipo, situacao = excluded.situacao, descricao = excluded.descricao, "
            "deliberativo = excluded.deliberativo, local_nome = excluded.local_nome, "
            "local_predio = excluded.local_predio, local_sala = excluded.local_sala, "
            "local_andar = excluded.local_andar, local_externo = excluded.local_externo, "
            "coleta_id = excluded.coleta_id",
            (coleta_id,),
        ).rowcount
        conn.execute("drop table stage_evento")
        _registrar_descartados(conn, coleta_id, 0)
    return gravadas


def _mandato_de_deputado_na_data(pessoa: str | None, data: str) -> str:
    """Predicado SQL: existe mandato de deputado federal (da `pessoa`, se dada) cobrindo `data`.

    UMA definicao para o filtro do insert e para a checagem de legislatura carregada (eram duas copias, e enfraquecer
    uma deixava a outra estrita). A pos-condicao NAO usa esta funcao: ela tem o proprio predicado.
    """
    condicao = f"m.cargo = 'deputado_federal' and {data} between m.inicio and coalesce(m.fim, '9999-12-31')"
    if pessoa is not None:
        condicao = f"m.pessoa_id = {pessoa} and " + condicao
    return f"exists (select 1 from mandato m where {condicao})"


# Constante pelo mesmo motivo de `LIBERAR_LIGACAO_REBAIXADA`: o teste da pos-condicao a desarma para provar que a
# pos-condicao pega o que o filtro deixou passar.
PRESENCA_COM_MANDATO = _mandato_de_deputado_na_data("s.pessoa_id", "e.data")

# Eventos da carga em data que NENHUMA legislatura carregada cobre: sem mandato carregado para aquela data,
# "pessoa sem mandato" nao diz se e convidado ou se falta a legislatura, e descartar apagaria deputado de verdade.
EVENTOS_SEM_LEGISLATURA_CARREGADA = (
    "select distinct e.id_externo, e.data from evento e "
    "where e.id in (select evento_id from stage_presenca) and not " + _mandato_de_deputado_na_data(None, "e.data")
    + " order by 2, 1")

# O predicado da pos-condicao e PROPRIO, escrito de outro jeito (intervalo de datas) e sem compartilhar texto com o
# filtro: se o filtro for enfraquecido (tirar o cargo ou a data), a pos-condicao continua exigindo os dois.
PRESENCA_GRAVADA_SEM_MANDATO = """
select e.id_externo, p.id, e.data
from stage_presenca s
join presenca pr on pr.evento_id = s.evento_id and pr.pessoa_id = s.pessoa_id
join evento e on e.id = s.evento_id join pessoa p on p.id = s.pessoa_id
where not exists (select 1 from mandato m where m.pessoa_id = pr.pessoa_id and m.cargo = 'deputado_federal'
                  and daterange(m.inicio, m.fim, '[]') @> e.data)
order by 3, 1, 2
"""


def _exigir_presenca_com_mandato(conn) -> None:
    """Pos-condicao, DENTRO da transacao, sobre as linhas que ESTA transacao tocou (as de `stage_presenca`).

    Toda presenca gravada tem de ter, na data do evento, mandato de deputado federal. O filtro do insert ja
    deveria garanti-lo; esta confere o ESTADO GRAVADO, por outra consulta com predicado proprio, e levanta nomeando
    as linhas. Nao levanta por presenca sem mandato na origem: isso e esperado (ex-deputado convidado, 16 linhas
    de 110046 em 2025) e e descartado e contado, nao gravado.

    O QUE ELA NAO PEGA, dito aqui para ninguem supor mais:
    - presenca gravada na PESSOA ERRADA que tem mandato de deputado na mesma data (a identidade grudou o
      `idDeputado` em outro parlamentar da mesma legislatura). Nao ha UF no arquivo de presenca, entao nem a
      troca entre estados, que a pos-condicao do voto pega, e pega aqui. O buraco e MAIOR que o do voto;
    - a data do evento: ela vem de `evento.data`, e a unica conferencia contra evento errado e a de
      `dataHoraInicio` do arquivo de presenca contra `evento.data_hora`, feita antes do insert (1132 de 1132 e 110044
      de 110044 em 2025 concordam; 0 divergentes em 2003 a 2026 nos anos medidos);
    - presenca sem mandato por mandato NAO CARREGADO: isso falha antes, em `EVENTOS_SEM_LEGISLATURA_CARREGADA`, mas
      so quando NENHUMA legislatura cobre a data. Com a legislatura carregada e a pessoa fora dela, e descartada.
    """
    orfas = conn.execute(PRESENCA_GRAVADA_SEM_MANDATO).fetchall()
    if orfas:
        amostra = "; ".join(f"evento {e} pessoa {p} em {d}" for e, p, d in orfas[:10])
        raise ValueError(f"{len(orfas)} presenca(s) gravada(s) sem mandato de deputado federal na data do evento: "
                         f"{amostra}. A identidade pode ter grudado a presenca na pessoa errada; nada foi gravado")


def carregar_presenca(conn, coleta_id: int) -> int:
    """Upsert da presenca de deputado em evento de um ano, chave (evento_id, pessoa_id). Devolve as gravadas.

    O arquivo lista SO os presentes. Duas coisas ficam de fora e entram em `coleta.descartados`, com o motivo no
    log: presenca em evento que `eventos` do ano nao traz (2 linhas em 2025, 37 em 2023: o evento nao existe em
    nenhum ano, e sem o tipo nao se sabe se e deliberativo), e presenca de pessoa sem mandato de deputado na
    data (ex-deputado convidado). Falha alto, antes de gravar: deputado sem pessoa carregada; `dataHoraInicio` da
    presenca diferente da do evento (o unico cruzamento que a fonte oferece contra evento ou data errados); evento
    em data que nenhuma legislatura carregada cobre; e NENHUM evento encontrado com presenca descartada por evento ausente, que
    e a assinatura de carga na ordem errada (orfa real nunca produz zero gravadas). O evento tem de estar carregado
    (`carregar_eventos`).
    """
    caminho = _caminho_da_coleta(conn, coleta_id, FONTE, lambda r: r.startswith("presenca_"),
                                 "um arquivo de presenca da Camara")
    df = pl.read_parquet(caminho).select(
        id_evento=_vazio_para_nulo("idEvento"), deputado=_vazio_para_nulo("idDeputado"),
        data_hora=_vazio_para_nulo("dataHoraInicio").str.to_datetime(FORMATO_DATA_HORA))
    if df["id_evento"].null_count() or df["deputado"].null_count() or df["data_hora"].null_count():
        raise ValueError("presenca sem idEvento, idDeputado ou dataHoraInicio")
    achados = dict(conn.execute("select id_externo, id from evento where casa = 'camara' and id_externo = any(%s)",
                                (df["id_evento"].unique().to_list(),)).fetchall())
    sem_evento = df.filter(~pl.col("id_evento").is_in(list(achados)))
    if sem_evento.height:
        logger.warning("%d presenca(s) em %d evento(s) que o arquivo de eventos nao traz, descartada(s): %s",
                       sem_evento.height, sem_evento["id_evento"].n_unique(),
                       ", ".join(sorted(sem_evento["id_evento"].unique())[:10]))
    df = df.filter(pl.col("id_evento").is_in(list(achados)))
    if not df.height and sem_evento.height:
        raise ValueError(f"nada foi gravado e {sem_evento.height} presenca(s) foram descartadas por evento nao carregado: "
                         f"carregue os eventos do ano (carregar_eventos) antes da presenca")
    pessoas = _pessoas_por_sistema(conn, "camara", df["deputado"].unique().to_list(), "presenca de deputado")

    with conn.transaction():
        _stage_e_copia(conn, "stage_presenca", "evento_id bigint, pessoa_id bigint, data_hora timestamp",
                       ((achados[e], pessoas[d], h) for e, d, h in df.select("id_evento", "deputado", "data_hora").iter_rows()))
        divergentes = conn.execute(
            "select e.id_externo, e.data_hora, s.data_hora from stage_presenca s join evento e on e.id = s.evento_id "
            "where e.data_hora <> s.data_hora order by 1").fetchall()
        if divergentes:
            raise ValueError(
                f"{len(divergentes)} presenca(s) com dataHoraInicio diferente da do evento (evento, do evento, da presenca): "
                + "; ".join(f"{e} {a} {b}" for e, a, b in divergentes[:10]))
        sem_legislatura = conn.execute(EVENTOS_SEM_LEGISLATURA_CARREGADA).fetchall()
        if sem_legislatura:
            raise ValueError(
                f"{len(sem_legislatura)} evento(s) com presenca em data que nenhuma legislatura carregada cobre "
                f"({'; '.join(f'{e} em {d}' for e, d in sem_legislatura[:10])}): carregue os mandatos da "
                f"legislatura antes, senao o descarte por falta de mandato apagaria deputado de verdade")
        gravadas = conn.execute(
            "insert into presenca (evento_id, pessoa_id, coleta_id) select s.evento_id, s.pessoa_id, %s "
            "from stage_presenca s join evento e on e.id = s.evento_id where " + PRESENCA_COM_MANDATO + " "
            "on conflict (evento_id, pessoa_id) do update set coleta_id = excluded.coleta_id",
            (coleta_id,),
        ).rowcount
        sem_mandato = df.height - gravadas
        if sem_mandato:
            logger.warning("%d presenca(s) de pessoa sem mandato de deputado na data do evento, descartada(s)", sem_mandato)
        _exigir_presenca_com_mandato(conn)
        _registrar_descartados(conn, coleta_id, sem_evento.height + sem_mandato)
        conn.execute("drop table stage_presenca")
    return gravadas


def carregar_proposicoes(conn, coleta_id: int) -> int:
    """Upsert das proposicoes de um ano da Camara, chave (casa, id_externo). Devolve as linhas gravadas.

    `ano` 0 (a fonte o grava em emenda e similares: 59259 de 107587 em 2025) e sentinela e vira NULL.
    """
    caminho = _caminho_da_coleta(conn, coleta_id, FONTE, lambda r: r.startswith("proposicoes_"),
                                 "um arquivo de proposicoes da Camara")
    df = pl.read_parquet(caminho).select(
        id_externo=_vazio_para_nulo("id"),
        sigla_tipo=_vazio_para_nulo("siglaTipo"),
        # estrito: valor que nao e inteiro falha alto em vez de virar NULL
        numero=_vazio_para_nulo("numero").cast(pl.Int32),
        ano=_vazio_para_nulo("ano").cast(pl.Int32),
        ementa=_vazio_para_nulo("ementa"),
        data_apresentacao=_vazio_para_nulo("dataApresentacao").str.to_datetime(FORMATO_DATA_HORA).dt.date(),
    )
    if df["id_externo"].null_count() or df["sigla_tipo"].null_count() or df["data_apresentacao"].null_count():
        raise ValueError("proposicao sem id, siglaTipo ou dataApresentacao")
    df = df.with_columns(ano=pl.when(pl.col("ano") == 0).then(None).otherwise(pl.col("ano")))
    with conn.transaction():
        _stage_e_copia(conn, "stage_proposicao", "id_externo text, sigla_tipo text, numero int, ano int, "
                       "ementa text, data_apresentacao date", df.iter_rows())
        gravadas = conn.execute(
            "insert into proposicao (casa, id_externo, sigla_tipo, numero, ano, ementa, data_apresentacao, coleta_id) "
            "select 'camara', id_externo, sigla_tipo, numero, ano, ementa, data_apresentacao, %s from stage_proposicao "
            "on conflict (casa, id_externo) do update set sigla_tipo = excluded.sigla_tipo, numero = excluded.numero, "
            "ano = excluded.ano, ementa = excluded.ementa, data_apresentacao = excluded.data_apresentacao, "
            "coleta_id = excluded.coleta_id",
            (coleta_id,),
        ).rowcount
        conn.execute("drop table stage_proposicao")
        _registrar_descartados(conn, coleta_id, 0)
    return gravadas


def _proposicoes_por_casa(conn, ids: list[str]) -> dict[str, int]:
    return dict(conn.execute("select id_externo, id from proposicao where casa = 'camara' and id_externo = any(%s)",
                             (ids,)).fetchall())


def _exigir_pai_carregado(gravaveis: int, orfas: int, o_que: str, carga_antes: str) -> None:
    """Ruling 105: nada gravado e descarte por pai ausente e a assinatura exata de carga na ordem errada.

    Orfa real nunca produz zero linhas gravadas (56 autorias orfas em 154579, 0,036%, em 2025), entao nao ha limiar:
    abaixo de "zero gravadas" conta e segue; em zero, levanta dizendo qual carga vem antes.
    """
    if not gravaveis and orfas:
        raise ValueError(f"nada foi gravado e {orfas} {o_que} foram descartadas por proposicao nao carregada: "
                         f"carregue as proposicoes do ano ({carga_antes}) antes")


def carregar_autores(conn, coleta_id: int) -> int:
    """Upsert da autoria de proposicoes de um ano da Camara, chave (proposicao_id, ordem). Devolve as gravadas.

    Autor que nao e pessoa (Poder Executivo, comissao, o Senado, bancada, partido) ENTRA com `pessoa_id` nulo,
    com o nome e o tipo da fonte: descarta-lo apagaria a autoria de toda proposicao do Executivo. Quem a fonte
    identifica como deputado (`idDeputadoAutor` preenchido) tem de ter pessoa carregada, senao falha alto,
    nomeado; o tipo 10000 (Deputado(a)) sem `idDeputadoAutor` tambem falha.

    Entram em `coleta.descartados`, com o motivo no log: autoria de proposicao que o arquivo de proposicoes
    nao traz (56 de 154579 linhas em 2025, quase todas PROC) e a segunda linha da MESMA pessoa na mesma
    proposicao (a fonte a lista como Senador(a) e como Deputado(a): 54 grupos em 2025). Quando todas as linhas
    sao de proposicao ausente, levanta (ordem de carga errada).

    QUAL DAS DUAS LINHAS FICA (Ruling 104): a que tem `rotulo_verificado`, isto e, cujo tipo (Deputado(a) ou
    Senador(a)) casa com mandato da pessoa na data de apresentacao; se nenhuma verifica, a de menor `ordem`, com
    `rotulo_verificado` falso. A posicao sozinha escolhia o rotulo certo so por sorte da ordem.

    NAO HA pos-condicao de mandato na autoria, DE PROPOSITO: 396 de 139397 autorias de 2025 sao de pessoa sem
    mandato de deputado na data de apresentacao (senador ex-deputado que a fonte rotula "Deputado(a)" com o id antigo).
    A pessoa esta certa, o cargo no momento nao; a guarda levantaria em dado real. Nao acrescente por analogia com a
    presenca: o teste `test_autoria_sem_mandato_na_data_e_aceita_e_marcada_nao_verificada` falha se alguem o fizer.
    A proposicao tem de estar carregada (`carregar_proposicoes`).
    """
    caminho = _caminho_da_coleta(conn, coleta_id, FONTE, lambda r: r.startswith("autores_"),
                                 "um arquivo de autores de proposicoes da Camara")
    df = pl.read_parquet(caminho).select(
        id_proposicao=_vazio_para_nulo("idProposicao"),
        ordem=_vazio_para_nulo("ordemAssinatura").cast(pl.Int32),
        deputado=_vazio_para_nulo("idDeputadoAutor"),
        codigo_tipo=_vazio_para_nulo("codTipoAutor"),
        tipo=_vazio_para_nulo("tipoAutor"),
        nome=_vazio_para_nulo("nomeAutor"),
        partido=_vazio_para_nulo("siglaPartidoAutor"),
        uf=_vazio_para_nulo("siglaUFAutor"),
        proponente=_vazio_para_nulo("proponente"),
    )
    if (df["id_proposicao"].null_count() or df["ordem"].null_count() or df["codigo_tipo"].null_count()
            or df["tipo"].null_count() or df["nome"].null_count()):
        raise ValueError("autoria sem idProposicao, ordemAssinatura, codTipoAutor, tipoAutor ou nomeAutor")
    _fora_do_vocabulario(df, "proponente", {"0", "1"}, "proponente")
    if df["proponente"].null_count():
        raise ValueError("autoria sem proponente")
    sem_id = df.filter((pl.col("codigo_tipo") == "10000") & pl.col("deputado").is_null())
    if sem_id.height:
        raise ValueError(f"{sem_id.height} autoria(s) de Deputado(a) sem idDeputadoAutor (proposicao "
                         f"{', '.join(sorted(sem_id['id_proposicao'].unique())[:10])})")
    df = df.with_columns(proponente=pl.col("proponente") == "1")

    proposicoes = _proposicoes_por_casa(conn, df["id_proposicao"].unique().to_list())
    orfas = df.filter(~pl.col("id_proposicao").is_in(list(proposicoes)))
    if orfas.height:
        logger.warning("%d autoria(s) de %d proposicao(oes) que o arquivo de proposicoes nao traz, descartada(s): %s",
                       orfas.height, orfas["id_proposicao"].n_unique(), ", ".join(sorted(orfas["id_proposicao"].unique())[:10]))
    df = df.filter(pl.col("id_proposicao").is_in(list(proposicoes)))
    _exigir_pai_carregado(df.height, orfas.height, "autoria(s)", "carregar_proposicoes")
    pessoas = _pessoas_por_sistema(conn, "camara", df.filter(pl.col("deputado").is_not_null())["deputado"].unique().to_list(),
                                   "autoria de deputado")

    with conn.transaction():
        _stage_e_copia(
            conn, "stage_autoria",
            "proposicao_id bigint, ordem int, pessoa_id bigint, codigo_tipo text, tipo text, nome text, partido text, "
            "uf text, proponente boolean, verificado boolean",
            ((proposicoes[r["id_proposicao"]], r["ordem"], pessoas.get(r["deputado"]), r["codigo_tipo"], r["tipo"],
              r["nome"], r["partido"], r["uf"], r["proponente"], None) for r in df.iter_rows(named=True)))
        # o rotulo (Deputado(a) / Senador(a)) casa com mandato da pessoa na data de apresentacao?
        conn.execute(
            "update stage_autoria s set verificado = exists ("
            "select 1 from proposicao p join mandato m on m.pessoa_id = s.pessoa_id where p.id = s.proposicao_id "
            "and m.cargo = case s.codigo_tipo when '10000' then 'deputado_federal' when '20000' then 'senador' end "
            "and p.data_apresentacao between m.inicio and coalesce(m.fim, '9999-12-31')) where s.pessoa_id is not null")
        # a mesma pessoa na mesma proposicao: fica a de rotulo verificado, depois a de menor ordem
        repetidas = conn.execute(
            "delete from stage_autoria where ctid in (select ctid from (select ctid, row_number() over ("
            "partition by proposicao_id, pessoa_id order by coalesce(verificado, false) desc, ordem) as r "
            "from stage_autoria where pessoa_id is not null) x where r > 1)").rowcount
        if repetidas:
            logger.warning("%d autoria(s) repetida(s) da mesma pessoa na mesma proposicao, consolidada(s)", repetidas)
        # Recarga em que a escolha mudou (o mandato que verifica o rotulo foi carregado depois): a linha gravada antes,
        # da MESMA pessoa na MESMA proposicao com outra ordem, e substituida, senao o indice unico por pessoa a recusaria.
        conn.execute(
            "delete from proposicao_autoria a using stage_autoria s where a.proposicao_id = s.proposicao_id "
            "and a.pessoa_id = s.pessoa_id and a.ordem <> s.ordem")
        gravadas = conn.execute(
            "insert into proposicao_autoria (proposicao_id, ordem, pessoa_id, codigo_tipo_autor, tipo_autor, nome_autor, "
            "partido, uf, proponente, rotulo_verificado, coleta_id) select proposicao_id, ordem, pessoa_id, codigo_tipo, "
            "tipo, nome, partido, uf, proponente, verificado, %s from stage_autoria "
            "on conflict (proposicao_id, ordem) do update set pessoa_id = excluded.pessoa_id, "
            "codigo_tipo_autor = excluded.codigo_tipo_autor, tipo_autor = excluded.tipo_autor, "
            "nome_autor = excluded.nome_autor, partido = excluded.partido, uf = excluded.uf, "
            "proponente = excluded.proponente, rotulo_verificado = excluded.rotulo_verificado, "
            "coleta_id = excluded.coleta_id",
            (coleta_id,),
        ).rowcount
        conn.execute("drop table stage_autoria")
        _registrar_descartados(conn, coleta_id, orfas.height + repetidas)
    return gravadas


def carregar_temas(conn, coleta_id: int) -> int:
    """Upsert dos temas de proposicoes de um ano da Camara, chave (proposicao_id, codigo_tema, relevancia).

    A proposicao vem do fim de `uriProposicao`. Tema de proposicao que o arquivo de proposicoes nao traz e
    descartado e contado em `coleta.descartados`; se todos forem assim, levanta (ordem de carga errada). A proposicao
    tem de estar carregada (`carregar_proposicoes`).
    """
    caminho = _caminho_da_coleta(conn, coleta_id, FONTE, lambda r: r.startswith("temas_"),
                                 "um arquivo de temas de proposicoes da Camara")
    df = pl.read_parquet(caminho).select(
        id_proposicao=_vazio_para_nulo("uriProposicao").str.extract(r"/(\d+)$"),
        codigo=_vazio_para_nulo("codTema").cast(pl.Int32),
        tema=_vazio_para_nulo("tema"),
        relevancia=_vazio_para_nulo("relevancia").cast(pl.Int32),
    )
    if (df["id_proposicao"].null_count() or df["codigo"].null_count() or df["tema"].null_count()
            or df["relevancia"].null_count()):
        raise ValueError("tema sem id de proposicao no uriProposicao, codTema, tema ou relevancia")
    proposicoes = _proposicoes_por_casa(conn, df["id_proposicao"].unique().to_list())
    orfas = df.filter(~pl.col("id_proposicao").is_in(list(proposicoes)))
    if orfas.height:
        logger.warning("%d tema(s) de proposicao que o arquivo de proposicoes nao traz, descartado(s)", orfas.height)
    df = df.filter(pl.col("id_proposicao").is_in(list(proposicoes)))
    _exigir_pai_carregado(df.height, orfas.height, "tema(s)", "carregar_proposicoes")
    with conn.transaction():
        _stage_e_copia(conn, "stage_tema", "proposicao_id bigint, codigo int, tema text, relevancia int",
                       ((proposicoes[i], c, t, r) for i, c, t, r in df.iter_rows()))
        gravadas = conn.execute(
            "insert into proposicao_tema (proposicao_id, codigo_tema, tema, relevancia, coleta_id) "
            "select proposicao_id, codigo, tema, relevancia, %s from stage_tema "
            "on conflict (proposicao_id, codigo_tema, relevancia) do update set tema = excluded.tema, "
            "coleta_id = excluded.coleta_id",
            (coleta_id,),
        ).rowcount
        conn.execute("drop table stage_tema")
        _registrar_descartados(conn, coleta_id, orfas.height)
    return gravadas
