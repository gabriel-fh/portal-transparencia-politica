"""Carga `raw` -> nucleo. Le so do Parquet da coleta pedida: nenhuma chamada de rede aqui."""
import polars as pl

from portal.sources import senado, tse
from portal.sources.camara import FONTE, RECURSO


def _vazio_para_nulo(coluna: str) -> pl.Expr:
    texto = pl.col(coluna).str.strip_chars()
    return pl.when(texto == "").then(None).otherwise(texto)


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
    return inseridas


def _sentinela_para_nulo(coluna: str) -> pl.Expr:
    """Vazio e sentinelas do TSE viram NULL: nunca chegam ao banco como texto."""
    texto = pl.col(coluna).str.strip_chars()
    return pl.when((texto == "") | texto.is_in(list(tse.SENTINELAS))).then(None).otherwise(texto)


ANO_NASCIMENTO_MINIMO = 1900
IDADE_MINIMA_CANDIDATO = 16


def carregar_tse_candidatos(conn, coleta_id: int) -> int:
    """Upsert das candidaturas de uma coleta do TSE em `candidatura`, chave (ano, turno, sg_ue, sq_candidato).

    Idempotente; uma recarga com resultado novo atualiza a situacao e a proveniencia. `pessoa_id`
    fica nulo (a resolucao de identidade e outra etapa) e nunca e tocado aqui. Devolve as linhas
    gravadas.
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
        # medido: DD/MM/AAAA em 21014 das 21017 linhas de 2026, as 3 restantes vazias. Estrito: formato
        # novo falha alto em vez de virar NULL, e NULL aqui fecha o portao da identidade em silencio
        nascimento=_sentinela_para_nulo("DT_NASCIMENTO").str.to_date("%d/%m/%Y"),
    )
    # Ruling 73: to_date aceita '01/02/90' como ano 0090 sem reclamar. Um formato novo de ano com dois
    # digitos colapsaria a taxa de aceite em silencio, entao o ano de nascimento tem faixa. Piso 1900
    # (126 anos em 2026: nenhum candidato) e teto ano da eleicao menos 16 (margem de dois anos sobre
    # os 18 do minimo legal para vereador). Nao foi calibrada na fixture: pega ano truncado e invertido.
    inplausivel = df.filter(
        pl.col("nascimento").is_not_null()
        & ((pl.col("nascimento").dt.year() < ANO_NASCIMENTO_MINIMO)
           | (pl.col("nascimento").dt.year() > pl.col("ano") - IDADE_MINIMA_CANDIDATO))
    )
    if inplausivel.height:
        raise ValueError(
            f"DT_NASCIMENTO com ano implausivel em {inplausivel.height} candidaturas; exemplo: "
            f"{inplausivel['nascimento'][0]} (ano da eleicao {inplausivel['ano'][0]}). Formato novo de data?"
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
    return gravadas


def _coleta_do_senado(conn, coleta_id: int, aceita_recurso) -> str:
    return _caminho_da_coleta(conn, coleta_id, senado.FONTE, aceita_recurso, "do recurso esperado do Senado")


def carregar_senado_senadores(conn, coleta_id: int) -> int:
    """Insere pessoa e identificador 'senado' de cada senador ainda desconhecido.

    Idempotente: quem ja tem identificador ('senado', CodigoParlamentar) e ignorado. A lista atual
    nao traz nascimento nem naturalidade (vivem em /senador/{codigo}), entao ficam nulos. Devolve as
    pessoas inseridas.
    """
    caminho = _coleta_do_senado(conn, coleta_id, lambda r: r == senado.RECURSO_SENADORES)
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
    return inseridas


def carregar_senado_mandatos(conn, coleta_id: int) -> int:
    """Upsert dos mandatos de um senador, chave (pessoa_id, cargo, inicio). Devolve as linhas gravadas.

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
            "create temp table stage_senado_mandato (codigo text, uf text, legislatura int, inicio date, "
            "fim date, condicao text)"
        )
        with conn.cursor() as c, c.copy(
            "copy stage_senado_mandato (codigo, uf, legislatura, inicio, fim, condicao) from stdin"
        ) as copia:
            for registro in df.select("codigo", "uf", "legislatura", "inicio", "fim", "condicao").iter_rows():
                copia.write_row(registro)
        gravadas = conn.execute(
            "insert into mandato (pessoa_id, cargo, uf, legislatura, inicio, fim, condicao, coleta_id) "
            "select i.pessoa_id, 'senador', s.uf, s.legislatura, s.inicio, s.fim, s.condicao, %s "
            "from stage_senado_mandato s join pessoa_identificador i "
            "on i.sistema = 'senado' and i.id_externo = s.codigo "
            "on conflict (pessoa_id, cargo, inicio) do update set uf = excluded.uf, "
            "legislatura = excluded.legislatura, fim = excluded.fim, condicao = excluded.condicao, "
            "coleta_id = excluded.coleta_id",
            (coleta_id,),
        ).rowcount
        conn.execute("drop table stage_senado_mandato")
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
    return atualizadas
