"""Carga `raw` -> nucleo. Le so do Parquet da coleta pedida: nenhuma chamada de rede aqui."""
import polars as pl

from portal.sources import tse
from portal.sources.camara import FONTE, RECURSO


def _vazio_para_nulo(coluna: str) -> pl.Expr:
    texto = pl.col(coluna).str.strip_chars()
    return pl.when(texto == "").then(None).otherwise(texto)


def carregar_camara_deputados(conn, coleta_id: int) -> int:
    """Insere pessoa e identificador 'camara' de cada deputado ainda desconhecido.

    Idempotente: quem ja tem identificador ('camara', id) e ignorado. Devolve as pessoas inseridas.
    """
    linha = conn.execute(
        "select caminho_raw, fonte, recurso from coleta where id = %s", (coleta_id,)
    ).fetchone()
    if linha is None or (linha[1], linha[2]) != (FONTE, RECURSO):
        raise LookupError(f"coleta {coleta_id} nao e um cadastro de deputados da Camara")
    df = pl.read_parquet(linha[0]).select(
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
    return inseridas


def _sentinela_para_nulo(coluna: str) -> pl.Expr:
    """Vazio e sentinelas do TSE viram NULL: nunca chegam ao banco como texto."""
    texto = pl.col(coluna).str.strip_chars()
    return pl.when((texto == "") | texto.is_in(list(tse.SENTINELAS))).then(None).otherwise(texto)


def carregar_tse_candidatos(conn, coleta_id: int) -> int:
    """Upsert das candidaturas de uma coleta do TSE em `candidatura`, chave (ano, turno, sg_ue, sq_candidato).

    Idempotente; uma recarga com resultado novo atualiza a situacao e a proveniencia. `pessoa_id`
    fica nulo (a resolucao de identidade e outra etapa) e nunca e tocado aqui. Devolve as linhas
    gravadas.
    """
    linha = conn.execute(
        "select caminho_raw, fonte, recurso from coleta where id = %s", (coleta_id,)
    ).fetchone()
    if linha is None or linha[1] != tse.FONTE or not linha[2].startswith("consulta_cand_"):
        raise LookupError(f"coleta {coleta_id} nao e um arquivo de candidatos do TSE")
    df = pl.read_parquet(linha[0]).select(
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
    )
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
            "cpf_hash text, cpf_4 text)"
        )
        with conn.cursor() as c, c.copy(
            "copy stage_tse_cand (ano, turno, cargo, uf, sg_ue, municipio, partido, coligacao, sq_candidato, "
            "situacao_cand, situacao_turno, cpf_hash, cpf_4) from stdin"
        ) as copia:
            for registro in df.iter_rows():
                copia.write_row(registro)
        gravadas = conn.execute(
            "insert into candidatura (ano, turno, cargo, uf, sg_ue, municipio, partido, coligacao, sq_candidato, "
            "situacao_cand, situacao_turno, cpf_hash, cpf_4, coleta_id) "
            "select ano, turno, cargo, uf, sg_ue, municipio, partido, coligacao, sq_candidato, situacao_cand, "
            "situacao_turno, decode(cpf_hash, 'hex'), cpf_4, %s from stage_tse_cand "
            "on conflict (ano, turno, sg_ue, sq_candidato) do update set cargo = excluded.cargo, "
            "uf = excluded.uf, municipio = excluded.municipio, partido = excluded.partido, "
            "coligacao = excluded.coligacao, situacao_cand = excluded.situacao_cand, "
            "situacao_turno = excluded.situacao_turno, "
            # um CPF ja conhecido nao some se uma recoleta vier sem ele
            "cpf_hash = coalesce(excluded.cpf_hash, candidatura.cpf_hash), "
            "cpf_4 = coalesce(excluded.cpf_4, candidatura.cpf_4), coleta_id = excluded.coleta_id",
            (coleta_id,),
        ).rowcount
        conn.execute("drop table stage_tse_cand")
    return gravadas
