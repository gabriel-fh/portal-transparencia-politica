from datetime import date, datetime
import hashlib
import hmac
import io
import zipfile

import polars as pl
import pytest

from portal import db, raw
from portal.http import Cliente
from portal.pipeline import load
from portal.sources import tse

PEPPER = "pepper-somente-de-teste"   # igual ao autouse do conftest


def _hmac(cpf: bytes, pepper: str = PEPPER) -> str:
    return hmac.new(pepper.encode(), cpf, hashlib.sha256).hexdigest()

# Linhas por ano medidas em 2026-11-04 nos zips reais (sem o CSV agregado BRASIL).
MEDIDO = {2010: 22577, 2012: 483741, 2014: 26263, 2016: 498391, 2018: 29287,
          2020: 558804, 2022: 29322, 2024: 463914, 2026: 21017}


@pytest.fixture
def banco(conn, sql_dir):
    db.migrate(conn, sql_dir)
    return conn


def _gravar(conn, df):
    return raw.gravar(conn, tse.FONTE, "consulta_cand_2026", "u", df)


def _zip_com(membros: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for nome, conteudo in membros.items():
            z.writestr(nome, conteudo)
    return buf.getvalue()


def test_parse_concatena_um_csv_por_uf_e_ignora_pdf(zip_amostra):
    df = tse.parse_candidatos(zip_amostra)
    assert df.height == 400
    assert set(df["SG_UF"].unique()) == {"SP", "RJ"}   # a amostra tem duas UFs


def test_parse_ignora_o_csv_agregado_brasil(zip_amostra):
    # medido: consulta_cand_2026_BRASIL.csv repete todas as linhas dos CSV por UF (21017 = 21017)
    with zipfile.ZipFile(io.BytesIO(zip_amostra)) as z:
        membros = {n: z.read(n) for n in z.namelist()}
    membros["consulta_cand_2026_BRASIL.csv"] = membros["consulta_cand_2026_SP.csv"]
    df = tse.parse_candidatos(_zip_com(membros))
    assert df.height == 400


# --- os dois bloqueadores do backfill pre-2010, registrados desde a Tarefa 6 (Tarefa 11) ---

def test_zip_com_so_o_agregado_brasil_e_corpo_completo_e_nao_levanta(zip_amostra):
    """Bloqueador 2: ano cujo zip traz SO o agregado levantava "sem csv" num corpo completo.

    O agregado e a uniao exata dos CSV por UF, entao ele serve de ALTERNATIVA, nunca de adicional:
    somar os dois contaria cada candidatura duas vezes (foi assim que 21017 viraram 42034). Com os
    dois presentes vale o por UF, que e o outro teste; aqui so o agregado existe.
    """
    with zipfile.ZipFile(io.BytesIO(zip_amostra)) as z:
        pdf = {n: z.read(n) for n in z.namelist() if not n.lower().endswith(".csv")}
        so_agregado = dict(pdf)
        so_agregado["consulta_cand_2026_BRASIL.csv"] = z.read("consulta_cand_2026_SP.csv")
    df = tse.parse_candidatos(_zip_com(so_agregado))
    assert df.height == 200                      # as 200 linhas de SP, lidas pelo agregado
    assert "CPF_HASH" in df.columns              # e passou por proteger_cpf


def test_zip_sem_nenhum_csv_continua_levantando(zip_amostra):
    with zipfile.ZipFile(io.BytesIO(zip_amostra)) as z:
        pdf = {n: z.read(n) for n in z.namelist() if not n.lower().endswith(".csv")}
    assert pdf, "a amostra precisa ter o leiame.pdf para este teste medir algo"
    with pytest.raises(ValueError, match="sem nenhum csv"):
        tse.parse_candidatos(_zip_com(pdf))


def test_corpo_sem_a_coluna_de_cpf_diz_qual_coluna_falta(zip_amostra):
    """Bloqueador 1: sem esta conferencia o corpo morria no `ColumnNotFoundError` do polars.

    O erro do polars nao diz qual arquivo era nem qual coluna o arquivo devia ter, e morria ANTES de
    `validar_candidatos` poder dar a mensagem do corpo errado. A coluna NAO e sintetizada como nula
    de proposito: `CPF_HASH` esta em `COLUNAS_ESPERADAS`, entao uma coluna fabricada aqui faria
    `validar_candidatos` aprovar como 'ok' um corpo em que a coluna que liga o parlamentar ao TSE
    nem existe.
    """
    with zipfile.ZipFile(io.BytesIO(zip_amostra)) as z:
        membros = {n: z.read(n) for n in z.namelist()}
    sem_cpf = {}
    for nome, conteudo in membros.items():
        if not nome.lower().endswith(".csv"):
            sem_cpf[nome] = conteudo
            continue
        quadro = pl.read_csv(conteudo, separator=";", encoding="latin-1", infer_schema_length=0,
                             truncate_ragged_lines=True).drop("NR_CPF_CANDIDATO")
        buf = io.BytesIO()
        quadro.write_csv(buf, separator=";")
        sem_cpf[nome] = buf.getvalue().decode("utf-8").encode("latin-1")
    with pytest.raises(ValueError, match="NR_CPF_CANDIDATO"):
        tse.parse_candidatos(_zip_com(sem_cpf))


def test_latin1_decodifica_cedilha(zip_amostra):
    df = tse.parse_candidatos(zip_amostra)
    assert df.filter(pl.col("NM_CANDIDATO").str.contains("Ç")).height > 0


def test_cpf_vem_preenchido(zip_amostra):
    # medido: 1132 de 1132 candidatos a deputado federal em SP, 2026. Preenchido = virou hash.
    df = tse.parse_candidatos(zip_amostra)
    assert df["CPF_HASH"].null_count() == 0
    assert df["CPF_HASH"].str.contains(r"^[0-9a-f]{64}$").all()
    assert df["CPF_4"].str.contains(r"^\d{4}$").all()


def test_proteger_cpf_hash_e_ultimos_quatro_digitos():
    df = pl.DataFrame({"NR_CPF_CANDIDATO": ["12345678909", "123.456.789-09", "-4", "#NULO", "", "123"]})
    saida = tse.proteger_cpf(df)
    esperado = _hmac(b"12345678909")
    assert saida["CPF_HASH"].to_list() == [esperado, esperado, None, None, None, None]
    # nao e sha256 puro: sem o pepper o hash de um dump nao se reverte por forca bruta
    assert esperado != hashlib.sha256(b"12345678909").hexdigest()
    assert saida["CPF_4"].to_list() == ["8909", "8909", None, None, None, None]


def test_pepper_diferente_gera_hash_diferente():
    df = pl.DataFrame({"NR_CPF_CANDIDATO": ["12345678909"]})
    a = tse.proteger_cpf(df, pepper="um")["CPF_HASH"][0]
    b = tse.proteger_cpf(df, pepper="outro")["CPF_HASH"][0]
    assert a == _hmac(b"12345678909", "um")
    assert b == _hmac(b"12345678909", "outro")
    assert a != b


def test_sem_pepper_recusa_gerar_hash(monkeypatch):
    monkeypatch.delenv("PORTAL_CPF_PEPPER")
    with pytest.raises(RuntimeError, match="PORTAL_CPF_PEPPER"):
        tse.proteger_cpf(pl.DataFrame({"NR_CPF_CANDIDATO": ["12345678909"]}))


def test_cpf_completo_nao_chega_ao_parse_nem_ao_parquet_bruto(banco, tmp_raw, zip_amostra):
    df = tse.parse_candidatos(zip_amostra)
    assert "NR_CPF_CANDIDATO" not in df.columns
    cid = _gravar(banco, df)
    caminho = banco.execute("select caminho_raw from coleta where id = %s", (cid,)).fetchone()[0]
    no_disco = pl.read_parquet(caminho)
    assert "NR_CPF_CANDIDATO" not in no_disco.columns
    # os CPF da fixture sao sinteticos, mas passam pelo mesmo caminho dos reais
    with zipfile.ZipFile(io.BytesIO(zip_amostra)) as z:
        cpfs = {c for n in z.namelist() if n.endswith(".csv")
                for c in pl.read_csv(z.read(n), separator=";", encoding="latin-1",
                                     infer_schema_length=0)["NR_CPF_CANDIDATO"]}
    assert len(cpfs) == 400
    celulas = {v for col in no_disco.columns for v in no_disco[col].to_list()}
    assert not cpfs & celulas


def test_sentinelas_viram_nulo_na_carga(banco, tmp_raw, zip_amostra, bloquear_rede):
    df = tse.parse_candidatos(zip_amostra)
    # a entrada precisa conter sentinelas nas colunas que a carga grava, senao o teste nao prova nada
    esperados = df.filter(pl.col("DS_SIT_TOT_TURNO").is_in(list(tse.SENTINELAS))).height
    assert esperados > 0
    assert df.filter(pl.col("DS_SITUACAO_CANDIDATURA").is_in(list(tse.SENTINELAS))).height > 0
    cid = _gravar(banco, df)
    load.carregar_tse_candidatos(banco, cid)
    colunas = ["cargo", "uf", "municipio", "partido", "coligacao", "sq_candidato",
               "situacao_cand", "situacao_turno"]
    sentinelas = sorted(tse.SENTINELAS)
    for coluna in colunas:
        n = banco.execute(f"select count(*) from candidatura where {coluna} = any(%s)", (sentinelas,)).fetchone()[0]
        assert n == 0, coluna
    nulos = banco.execute("select count(*) from candidatura where situacao_turno is null").fetchone()[0]
    assert nulos == esperados


def test_linha_com_campos_extras_nao_derruba_a_carga(banco, tmp_raw, zip_com_linha_ragged):
    df = tse.parse_candidatos(zip_com_linha_ragged)
    assert df.height == 4
    assert df.width == 51   # 50 colunas da fonte + CPF_HASH e CPF_4 - NR_CPF_CANDIDATO
    assert not any("EXTRA" in str(v) for v in df.row(2))
    assert df["SQ_CANDIDATO"].null_count() == 0
    load.carregar_tse_candidatos(banco, _gravar(banco, df))
    assert banco.execute("select count(*) from candidatura").fetchone()[0] == 4


def test_chave_unica_ano_turno_sq_candidato(banco, tmp_raw, zip_amostra):
    df = tse.parse_candidatos(zip_amostra)
    cid = _gravar(banco, df)
    load.carregar_tse_candidatos(banco, cid)
    load.carregar_tse_candidatos(banco, cid)   # idempotente
    assert banco.execute("select count(*) from candidatura").fetchone()[0] == 400
    n = banco.execute("select count(*) from (select ano, turno, sg_ue, sq_candidato from candidatura "
                      "group by 1,2,3,4 having count(*)>1) x").fetchone()[0]
    assert n == 0


def test_mesmo_sq_em_dois_turnos_gera_duas_candidaturas(banco, tmp_raw, zip_amostra):
    # no 2026 real, governador e presidente repetem o SQ nos turnos 1 e 2 (a amostra SP/RJ nao tem
    # segundo turno, entao a linha de turno 2 e fabricada a partir de uma real)
    df = tse.parse_candidatos(zip_amostra)
    segundo = df.head(1).with_columns(NR_TURNO=pl.lit("2"), DS_SIT_TOT_TURNO=pl.lit("2º TURNO"))
    cid = _gravar(banco, pl.concat([df, segundo]))
    load.carregar_tse_candidatos(banco, cid)
    load.carregar_tse_candidatos(banco, cid)
    sq = df["SQ_CANDIDATO"][0]
    linhas = banco.execute("select turno from candidatura where sq_candidato = %s order by turno", (sq,)).fetchall()
    assert linhas == [(1,), (2,)]
    assert banco.execute("select count(*) from candidatura").fetchone()[0] == 401


def test_mesmo_sq_em_unidades_eleitorais_diferentes_nao_se_funde(banco, tmp_raw, zip_amostra):
    # medido em 2012: municipios diferentes reusam (turno, SQ); sg_ue na chave os mantem separados
    df = tse.parse_candidatos(zip_amostra)
    outra = df.head(1).with_columns(SG_UE=pl.lit("99999"), NM_CANDIDATO=pl.lit("OUTRA PESSOA"))
    cid = _gravar(banco, pl.concat([df, outra]))
    load.carregar_tse_candidatos(banco, cid)
    load.carregar_tse_candidatos(banco, cid)
    sq = df["SQ_CANDIDATO"][0]
    ues = banco.execute("select sg_ue from candidatura where sq_candidato = %s order by sg_ue", (sq,)).fetchall()
    assert ues == sorted([(df["SG_UE"][0],), ("99999",)])
    assert banco.execute("select count(*) from candidatura").fetchone()[0] == 401


def test_chave_repetida_no_mesmo_lote_falha_alto(banco, tmp_raw, zip_amostra):
    # medido: em 2012 o SQ_CANDIDATO colide entre candidatos de municipios diferentes
    df = tse.parse_candidatos(zip_amostra)
    cid = _gravar(banco, pl.concat([df, df.head(2)]))
    with pytest.raises(ValueError, match="chave"):
        load.carregar_tse_candidatos(banco, cid)
    assert banco.execute("select count(*) from candidatura").fetchone()[0] == 0


def test_carga_grava_campos_e_hash_do_cpf(banco, tmp_raw, zip_amostra):
    df = tse.parse_candidatos(zip_amostra)
    conhecido = tse.proteger_cpf(pl.DataFrame({"NR_CPF_CANDIDATO": ["12345678909"]}))
    # linha com resultado real (nao sentinela), para comparar os campos de texto sem ambiguidade
    indice = df["DS_SIT_TOT_TURNO"].is_in(list(tse.SENTINELAS)).not_().arg_max()
    alvo = pl.int_range(pl.len()) == indice
    df = df.with_columns(
        CPF_HASH=pl.when(alvo).then(pl.lit(conhecido["CPF_HASH"][0])).otherwise(pl.col("CPF_HASH")),
        CPF_4=pl.when(alvo).then(pl.lit("8909")).otherwise(pl.col("CPF_4")),
    )
    cid = _gravar(banco, df)
    load.carregar_tse_candidatos(banco, cid)
    r = df.row(indice, named=True)
    linha = banco.execute(
        "select ano, turno, cargo, uf, municipio, partido, coligacao, situacao_cand, situacao_turno, "
        "cpf_hash, cpf_4, coleta_id, pessoa_id from candidatura where sq_candidato = %s",
        (r["SQ_CANDIDATO"],)).fetchone()
    assert linha[:3] == (2026, 1, r["DS_CARGO"])
    assert linha[3] == r["SG_UF"]
    assert linha[4] is None   # eleicao estadual: NM_UE e o estado, nao um municipio
    assert linha[5] == r["SG_PARTIDO"]
    assert linha[8] == r["DS_SIT_TOT_TURNO"]
    assert bytes(linha[9]) == bytes.fromhex(_hmac(b"12345678909"))
    assert linha[10:] == ("8909", cid, None)


def test_situacao_cand_nula_em_2026_e_valor_real_quando_publicado(banco, tmp_raw, zip_amostra):
    # medido: DS_SITUACAO_CANDIDATURA e '#NE' em 21017 de 21017 linhas de 2026 (400 de 400 na amostra).
    # NULL significa "nao publicado", nunca "deferida"; o semaforo nao pode ler NULL como limpo.
    df = tse.parse_candidatos(zip_amostra)
    assert df.filter(pl.col("DS_SITUACAO_CANDIDATURA") == "#NE").height == 400
    load.carregar_tse_candidatos(banco, _gravar(banco, df))
    assert banco.execute("select count(*) from candidatura where situacao_cand is null").fetchone()[0] == 400
    # com valor publicado (como em 2022) a coluna tem de ser gravada: sem isto o teste acima e vazio
    publicado = df.with_columns(DS_SITUACAO_CANDIDATURA=pl.when(pl.int_range(pl.len()) < 3)
                                .then(pl.lit("INAPTO")).otherwise(pl.lit("APTO")))
    load.carregar_tse_candidatos(banco, _gravar(banco, publicado))
    contagem = dict(banco.execute("select situacao_cand, count(*) from candidatura group by 1").fetchall())
    assert contagem == {"INAPTO": 3, "APTO": 397}


def test_coligacao_e_gravada_como_a_fonte_publica(banco, tmp_raw, zip_amostra):
    df = tse.parse_candidatos(zip_amostra)
    esperado = {sq: (None if c in tse.SENTINELAS else c)
                for sq, c in zip(df["SQ_CANDIDATO"], df["NM_COLIGACAO"])}
    assert any(v is not None for v in esperado.values())   # a amostra tem coligacao real
    load.carregar_tse_candidatos(banco, _gravar(banco, df))
    gravado = dict(banco.execute("select sq_candidato, coligacao from candidatura").fetchall())
    assert gravado == esperado


def test_recarga_sem_cpf_preserva_o_hash_ja_conhecido(banco, tmp_raw, zip_amostra):
    # o caso comum: em 2024 o TSE traz '-4' no CPF de 100% das linhas
    df = tse.parse_candidatos(zip_amostra)
    load.carregar_tse_candidatos(banco, _gravar(banco, df))
    antes = dict(banco.execute("select sq_candidato, cpf_hash from candidatura").fetchall())
    assert all(v is not None for v in antes.values())
    sem_cpf = df.with_columns(CPF_HASH=pl.lit(None, dtype=pl.String), CPF_4=pl.lit(None, dtype=pl.String))
    cid2 = _gravar(banco, sem_cpf)
    load.carregar_tse_candidatos(banco, cid2)
    depois = banco.execute("select sq_candidato, cpf_hash, cpf_4, coleta_id from candidatura").fetchall()
    assert {sq: h for sq, h, _, _ in depois} == antes
    assert all(c4 is not None and cid == cid2 for _, _, c4, cid in depois)   # a coleta avanca, o CPF fica


def test_municipio_so_em_eleicao_municipal(banco, tmp_raw, zip_amostra):
    df = tse.parse_candidatos(zip_amostra).head(2).with_columns(
        TP_ABRANGENCIA=pl.Series(["MUNICIPAL", "ESTADUAL"]), NM_UE=pl.Series(["SANTOS", "SÃO PAULO"]))
    load.carregar_tse_candidatos(banco, _gravar(banco, df))
    linhas = dict(banco.execute("select sq_candidato, municipio from candidatura").fetchall())
    assert linhas[df["SQ_CANDIDATO"][0]] == "SANTOS"
    assert linhas[df["SQ_CANDIDATO"][1]] is None


def test_recarga_atualiza_resultado_e_proveniencia(banco, tmp_raw, zip_amostra):
    df = tse.parse_candidatos(zip_amostra)
    load.carregar_tse_candidatos(banco, _gravar(banco, df))
    sq = df["SQ_CANDIDATO"][0]
    atualizado = df.with_columns(DS_SIT_TOT_TURNO=pl.when(pl.col("SQ_CANDIDATO") == sq)
                                 .then(pl.lit("ELEITO")).otherwise(pl.col("DS_SIT_TOT_TURNO")))
    cid2 = _gravar(banco, atualizado)
    load.carregar_tse_candidatos(banco, cid2)
    assert banco.execute("select situacao_turno, coleta_id from candidatura where sq_candidato = %s",
                         (sq,)).fetchone() == ("ELEITO", cid2)
    assert banco.execute("select count(*) from candidatura").fetchone()[0] == 400


def test_carga_recusa_coleta_de_outra_fonte(banco, tmp_raw):
    cid = raw.gravar(banco, "camara_arquivos", "deputados", "u", pl.DataFrame({"a": ["1"]}))
    with pytest.raises(LookupError):
        load.carregar_tse_candidatos(banco, cid)


# ---- coleta e validacao ----

def _servir(servidor_falso, monkeypatch, corpo):
    # o CDN do TSE serve o zip como application/zip (medido em 2026-11-04)
    servidor_falso.responder("/c.zip", tipo="application/zip", corpo=corpo)
    monkeypatch.setattr(tse, "URL_CAND", servidor_falso.url("/c.zip") + "?ano={ano}")


def test_coletar_baixa_grava_e_registra(banco, tmp_raw, servidor_falso, zip_amostra, monkeypatch):
    _servir(servidor_falso, monkeypatch, zip_amostra)
    with Cliente("tse_cdn") as cliente:
        cid = tse.coletar_candidatos(banco, cliente, 2026, minimo_linhas=400)
    linha = banco.execute("select fonte, recurso, status, registros, url from coleta where id = %s", (cid,)).fetchone()
    assert linha == ("tse_cdn", "consulta_cand_2026", "ok", 400, servidor_falso.url("/c.zip") + "?ano=2026")
    gravado = raw.ler("tse_cdn", "consulta_cand_2026")
    assert gravado.height == 400
    assert "NR_CPF_CANDIDATO" not in gravado.columns


def test_default_de_producao_recusa_corpo_truncado(banco, tmp_raw, servidor_falso, zip_amostra, monkeypatch):
    _servir(servidor_falso, monkeypatch, zip_amostra)   # 400 linhas: um zip de 2026 truncado
    with Cliente("tse_cdn") as cliente, pytest.raises(ValueError, match="implausivel"):
        tse.coletar_candidatos(banco, cliente, 2026)    # sem minimo_linhas: vale o piso de producao
    assert banco.execute("select count(*) from coleta where fonte = 'tse_cdn'").fetchone()[0] == 0
    assert not list(tmp_raw.rglob("*.parquet"))


@pytest.mark.parametrize("ano", sorted(MEDIDO))
def test_piso_fica_abaixo_do_medido_e_acima_de_um_corpo_truncado(ano):
    piso = tse.minimo_linhas_producao(ano)
    assert piso <= MEDIDO[ano] * 0.8     # nao rejeita um ano real
    assert piso >= MEDIDO[ano] * 0.3     # rejeita corpo cortado a menos de um terco
    assert piso > 400                    # e a amostra de 400 linhas nunca passa por real


def test_piso_municipal_e_maior_que_o_geral():
    assert tse.minimo_linhas_producao(2024) > 10 * tse.minimo_linhas_producao(2026)
    assert tse.minimo_linhas_producao(2020) == tse.minimo_linhas_producao(2024)


@pytest.mark.parametrize("ano", [2009, 2025, 2027, 1991, 1932, 1900])
def test_ano_sem_eleicao_e_recusado(ano):
    with pytest.raises(ValueError, match="sem eleicao"):
        tse.minimo_linhas_producao(ano)


@pytest.mark.parametrize("ano", [2006, 2002, 1998, 2008, 2004, 2000, 1994, 1989, 1945])
def test_era_antiga_nao_e_recusada_e_nao_tem_piso(ano):
    # eras que o plano enumera: a coleta tem de poder chegar a elas (1989 foi eleicao em ano impar)
    assert tse.minimo_linhas_producao(ano) is None


def test_1982_nao_tem_piso_porque_nunca_foi_medido():
    assert tse.minimo_linhas_producao(1982) is None


def _zip_de_ano(zip_amostra: bytes, ano: int) -> bytes:
    with zipfile.ZipFile(io.BytesIO(zip_amostra)) as z:
        membros = {n: z.read(n).replace(b'"2026";', f'"{ano}";'.encode()) for n in z.namelist()}
    return _zip_com(membros)


def test_ano_sem_piso_grava_coleta_parcial(banco, tmp_raw, servidor_falso, zip_amostra, monkeypatch):
    corpo = _zip_de_ano(zip_amostra, 1998)
    assert set(tse.parse_candidatos(corpo)["ANO_ELEICAO"]) == {"1998"}   # a troca atingiu a coluna certa
    _servir(servidor_falso, monkeypatch, corpo)
    with Cliente("tse_cdn") as cliente:
        cid = tse.coletar_candidatos(banco, cliente, 1998)
    assert banco.execute("select status, registros, recurso from coleta where id = %s", (cid,)).fetchone() == (
        "parcial", 400, "consulta_cand_1998")


def test_sem_pepper_a_coleta_nao_deixa_linha_nem_parquet(banco, tmp_raw, servidor_falso, zip_amostra,
                                                         monkeypatch):
    # a ordem e o que protege: o CPF so vira hash em parse_candidatos, antes de raw.gravar
    _servir(servidor_falso, monkeypatch, zip_amostra)
    monkeypatch.delenv("PORTAL_CPF_PEPPER")
    with Cliente("tse_cdn") as cliente, pytest.raises(RuntimeError, match="PORTAL_CPF_PEPPER"):
        tse.coletar_candidatos(banco, cliente, 2026, minimo_linhas=400)
    assert banco.execute("select count(*) from coleta where fonte = 'tse_cdn'").fetchone()[0] == 0
    assert not list(tmp_raw.rglob("*.parquet"))


def test_ano_com_piso_grava_coleta_ok(banco, tmp_raw, servidor_falso, zip_amostra, monkeypatch):
    _servir(servidor_falso, monkeypatch, zip_amostra)
    with Cliente("tse_cdn") as cliente:
        cid = tse.coletar_candidatos(banco, cliente, 2026, minimo_linhas=400)
    assert banco.execute("select status from coleta where id = %s", (cid,)).fetchone() == ("ok",)


def test_validacao_parcial_ainda_confere_colunas_e_ano(zip_amostra):
    df = tse.parse_candidatos(_zip_de_ano(zip_amostra, 1998))
    assert tse.validar_candidatos(df, 1998) == "parcial"
    with pytest.raises(ValueError, match="2002"):
        tse.validar_candidatos(df, 2002)
    with pytest.raises(ValueError, match="SQ_CANDIDATO"):
        tse.validar_candidatos(df.drop("SQ_CANDIDATO"), 1998)


def test_validar_recusa_corpo_sem_as_colunas_da_carga(zip_amostra):
    df = tse.parse_candidatos(zip_amostra).drop("SQ_CANDIDATO")
    with pytest.raises(ValueError, match="SQ_CANDIDATO"):
        tse.validar_candidatos(df, 2026, minimo_linhas=1)


def test_validar_recusa_arquivo_de_outro_ano(zip_amostra):
    df = tse.parse_candidatos(zip_amostra)
    with pytest.raises(ValueError, match="2022"):
        tse.validar_candidatos(df, 2022, minimo_linhas=1)


def test_parse_recusa_zip_sem_csv():
    with pytest.raises(ValueError, match="csv"):
        tse.parse_candidatos(_zip_com({"leiame.pdf": b""}))


# ---------------------------------------------------------------- Tarefa 8: nome e nascimento da candidatura

def test_nascimento_do_tse_e_lido_como_dia_mes_ano(banco, tmp_raw, zip_amostra):
    # medido na amostra real: DT_NASCIMENTO vem como DD/MM/AAAA em 400 de 400 linhas. A primeira
    # linha, 29/09/1957, tem dia > 12: so a leitura dia-mes-ano a transforma em data valida.
    df = tse.parse_candidatos(zip_amostra)
    assert df["DT_NASCIMENTO"][0] == "29/09/1957"
    load.carregar_tse_candidatos(banco, _gravar(banco, df))
    gravado = dict(banco.execute("select sq_candidato, nascimento from candidatura").fetchall())
    esperado = {sq: datetime.strptime(d, "%d/%m/%Y").date()
                for sq, d in zip(df["SQ_CANDIDATO"], df["DT_NASCIMENTO"])}
    assert gravado == esperado
    assert gravado[df["SQ_CANDIDATO"][0]] == date(1957, 9, 29)


def _zip_com(arquivos: dict[str, bytes]) -> bytes:
    import io
    import zipfile
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for nome, conteudo in arquivos.items():
            z.writestr(nome, conteudo)
    return buffer.getvalue()


def _csv_de(df: pl.DataFrame) -> bytes:
    return df.write_csv(separator=";").encode("latin-1")


def test_zip_misto_incompleto_usa_o_agregado_em_vez_de_perder_as_uf(banco, tmp_raw, zip_amostra):
    """Achado 12: `por_uf or csvs` podia escolher o corpo parcial e descartar o agregado completo.

    O caso: zip com alguns csv por UF mais o `BRASIL` inteiro. `por_uf` ganhava, as outras UF sumiam,
    e em ano SEM PISO a validacao nao olha a altura. Dez das 19 eras nao tem piso, entao 1998 podia
    entrar como copia valida com uma fracao do dado e o mesmo rotulo 'parcial' do 1998 completo.
    """
    completo = tse.parse_candidatos(zip_amostra)
    parcial = completo.head(5)
    misto = _zip_com({
        "consulta_cand_1998_SP.csv": _csv_de(parcial.with_columns(
            NR_CPF_CANDIDATO=pl.lit("#NULO"), ANO_ELEICAO=pl.lit("1998")).drop("CPF_HASH", "CPF_4")),
        "consulta_cand_1998_BRASIL.csv": _csv_de(completo.with_columns(
            NR_CPF_CANDIDATO=pl.lit("#NULO"), ANO_ELEICAO=pl.lit("1998")).drop("CPF_HASH", "CPF_4")),
    })
    # com o ano, a contagem por UF (1 de 28 esperados) reprova o conjunto e o agregado ganha
    assert tse.parse_candidatos(misto, 1998).height == completo.height
    # sem o ano, o comportamento antigo: quem nao diz o ano nao tem como conferir a contagem
    assert tse.parse_candidatos(misto).height == parcial.height


def test_contagem_de_csv_por_uf_difere_entre_ano_geral_e_municipal():
    """A armadilha que o brief descreve: o DF nao tem municipios e nao entra no ano municipal.

    Ano geral: 27 UF mais ZZ (exterior). Ano municipal: 26, sem o DF e sem exterior. Esperar 27 em
    ano municipal rejeitaria corpo bom; esperar 26 em ano geral aceitaria corpo truncado.
    """
    assert tse.csvs_por_uf_esperados(2026) == 28      # geral: 27 UF + ZZ
    assert tse.csvs_por_uf_esperados(2024) == 26      # municipal: 27 UF menos o DF
    with pytest.raises(ValueError, match="sem eleicao"):
        tse.csvs_por_uf_esperados(2025)


def test_zip_so_com_o_agregado_continua_passando_pelo_agregado(banco, tmp_raw, zip_amostra):
    """O caso que ja funcionava nao pode quebrar: zip sem nenhum csv por UF usa o BRASIL."""
    completo = tse.parse_candidatos(zip_amostra)
    so_agregado = _zip_com({"consulta_cand_2026_BRASIL.csv": _csv_de(
        completo.with_columns(NR_CPF_CANDIDATO=pl.lit("#NULO")).drop("CPF_HASH", "CPF_4"))})
    assert tse.parse_candidatos(so_agregado, 2026).height == completo.height


def test_nascimento_sentinela_ou_vazio_vira_nulo(banco, tmp_raw, zip_amostra):
    df = tse.parse_candidatos(zip_amostra).head(3).with_columns(
        DT_NASCIMENTO=pl.Series(["#NULO", "", "01/02/1990"]))
    load.carregar_tse_candidatos(banco, _gravar(banco, df))
    gravado = dict(banco.execute("select sq_candidato, nascimento from candidatura").fetchall())
    assert [gravado[sq] for sq in df["SQ_CANDIDATO"]] == [None, None, date(1990, 2, 1)]


def test_formato_novo_de_data_reprova_o_corpo(banco, tmp_raw, zip_amostra):
    """Ruling 109: o que reprova o corpo e MUDANCA DE FORMATO, e ela nao e uma linha, e o arquivo.

    400 linhas em ISO: 100% ilegiveis, cem vezes acima do limite de 1%. Nada e gravado. Antes do
    Ruling 109 isto levantava `InvalidOperationError` de dentro do polars, que nao e `ValueError` e
    por isso nem o `--continuar` da carga capturava.
    """
    df = tse.parse_candidatos(zip_amostra).with_columns(DT_NASCIMENTO=pl.lit("1957-09-29"))
    with pytest.raises(ValueError, match="mudanca de formato"):
        load.carregar_tse_candidatos(banco, _gravar(banco, df))
    assert banco.execute("select count(*) from candidatura").fetchone()[0] == 0


def test_a_proporcao_acima_do_limite_reprova_o_corpo(banco, tmp_raw, zip_amostra):
    """Achado 4 (B1): o limite de 1% e PROPRIEDADE, e nenhum teste o fixava.

    O unico teste de troca de formato usa corpo 100% ruim, e com `>=` isso mantem o gatilho verde
    para qualquer limite entre 1% e 100%: medido, `LIMITE_DE_DATA_RUIM` de 0.01 para 1.0 sobreviveu
    a suite inteira com 718 passed. O que isso valeria na aritmetica dos anos reais: com 50% de
    limite, metade do arquivo seria anulada sem nada levantar, e pelo achado 5 ninguem leria o
    numero.

    Aqui sao 8 datas ruins de 400 nao nulas, 2%, o dobro do limite e muito acima do minimo de 100.
    """
    df = tse.parse_candidatos(zip_amostra)
    datas = df["DT_NASCIMENTO"].to_list()
    for i in range(8):
        datas[i] = "01/01/1850"
    with pytest.raises(ValueError, match="ruim em 8 de 400 datas nao nulas"):
        load.carregar_tse_candidatos(
            banco, _gravar(banco, df.with_columns(DT_NASCIMENTO=pl.Series(datas))))
    assert banco.execute("select count(*) from candidatura").fetchone()[0] == 0


def test_a_proporcao_abaixo_do_limite_anula_e_grava(banco, tmp_raw, zip_amostra):
    """O outro lado da fronteira, sem o qual o de cima e satisfeito por limite errado para baixo.

    2 de 400 e 0,5%: linha podre, nao troca de formato. As candidaturas ficam, com a data nula.
    """
    df = tse.parse_candidatos(zip_amostra)
    datas = df["DT_NASCIMENTO"].to_list()
    datas[0], datas[1] = "01/01/1850", "00/00/1900"
    cid = _gravar(banco, df.with_columns(DT_NASCIMENTO=pl.Series(datas)))
    assert load.carregar_tse_candidatos(banco, cid) == df.height
    assert banco.execute(
        "select descartados, datas_anuladas from coleta where id = %s", (cid,)).fetchone() == (0, 2)


def test_o_denominador_do_gatilho_e_datas_nao_nulas_e_nao_linhas(banco, tmp_raw, zip_amostra):
    """Achado 4 (B2): trocar o denominador por `df.height` nao derrubava teste nenhum.

    Os dois corpos de teste que existiam tinham data em TODAS as linhas, entao os dois denominadores
    davam o mesmo numero. O corpo que os separa e o de ano com muita data suprimida pela fonte:
    120 datas nao nulas em 400 linhas, 2 delas ruins. Sobre as datas nao nulas da 1,67% e reprova;
    sobre as linhas da 0,5% e nao reprova. A troca enfraquece o gatilho exatamente no ano em que a
    fonte publica menos data, que e o ano mais antigo.
    """
    df = tse.parse_candidatos(zip_amostra)
    datas = [""] * 280 + ["01/02/1990"] * 118 + ["01/01/1850", "00/00/1900"]
    assert len(datas) == df.height
    with pytest.raises(ValueError, match="ruim em 2 de 120 datas nao nulas"):
        load.carregar_tse_candidatos(
            banco, _gravar(banco, df.with_columns(DT_NASCIMENTO=pl.Series(datas))))


def test_uma_linha_ruim_num_corpo_bom_anula_a_data_e_grava_a_candidatura(banco, tmp_raw, zip_amostra):
    """Ruling 111: a candidatura e o FATO publicado e ela fica; a data e evidencia e ela sai.

    `26/12/1193` e a linha real do arquivo do TSE 2018, e era ela que impedia o ano de carregar.
    """
    df = tse.parse_candidatos(zip_amostra)
    datas = df["DT_NASCIMENTO"].to_list()
    datas[7] = "26/12/1193"
    cid = _gravar(banco, df.with_columns(DT_NASCIMENTO=pl.Series(datas)))
    assert load.carregar_tse_candidatos(banco, cid) == df.height
    assert banco.execute("select count(*) from candidatura").fetchone()[0] == df.height
    # a candidatura EXISTE, com a data nula: o fato sobrevive e a evidencia ruim nao
    assert banco.execute("select nascimento from candidatura where sq_candidato = %s",
                         (df["SQ_CANDIDATO"][7],)).fetchone() == (None,)
    # e os dois numeros ficam em colunas diferentes, que e o ponto do ruling
    assert banco.execute(
        "select descartados, datas_anuladas from coleta where id = %s", (cid,)).fetchone() == (0, 1)


def test_data_ilegivel_tambem_e_anulada_e_contada(banco, tmp_raw, zip_amostra):
    """Medido nos arquivos reais: 1998 traz 12 linhas `00/00/1900` e 2002 traz `2508196`.

    Estas nao sao "fora da faixa": nao viram data nenhuma. Em modo estrito o polars levantava
    `InvalidOperationError`, que nao e `ValueError`, entao nem `load --continuar` salvava o ano.
    """
    df = tse.parse_candidatos(zip_amostra)
    datas = df["DT_NASCIMENTO"].to_list()
    datas[1], datas[2] = "00/00/1900", "2508196"
    cid = _gravar(banco, df.with_columns(DT_NASCIMENTO=pl.Series(datas)))
    assert load.carregar_tse_candidatos(banco, cid) == df.height
    assert banco.execute(
        "select descartados, datas_anuladas from coleta where id = %s", (cid,)).fetchone() == (0, 2)
    nulas = banco.execute("select count(*) from candidatura where nascimento is null").fetchone()[0]
    assert nulas == 2 + sum(1 for d in df["DT_NASCIMENTO"] if not d.strip())


def test_a_data_anulada_nao_casa_automaticamente_e_o_desfecho_conservador_sai_de_graca(
        banco, tmp_raw, zip_amostra):
    """Por que anular e seguro, e qual e o preco. Medido, nao deduzido.

    SEGURO: o portao do aceite exige data confirmada nas duas bases, e sem data a candidatura nao e
    nem INDEXADA pelo bloqueio, entao `casar` nao devolve par nenhum para ela. A linha gravada nao
    pode produzir aceite errado, e o desfecho conservador sai de graca: nao e preciso apagar a linha.

    O PRECO, que e o outro lado da mesma medida: ela tambem nunca e proposta para revisao humana por
    este caminho. E por isso que `coleta.datas_anuladas` existe como numero, e nao como linha de log.
    """
    from portal import identity
    df = tse.parse_candidatos(zip_amostra)
    datas = df["DT_NASCIMENTO"].to_list()
    datas[7] = "26/12/1193"
    load.carregar_tse_candidatos(banco, _gravar(banco, df.with_columns(
        DT_NASCIMENTO=pl.Series(datas))))
    nome, = banco.execute("select nome_civil from candidatura where sq_candidato = %s",
                          (df["SQ_CANDIDATO"][7],)).fetchone()
    sem_data = identity.Registro("tse", "x", nome, None)
    com_data = identity.Registro("camara", "y", nome, date(1957, 9, 29))
    # nome identico e data so de um lado nao chega a ACEITE nem na funcao pura
    assert identity.decidir(
        identity.pontuar(nome, nome, None, date(1957, 9, 29))) is not identity.Decisao.ACEITE
    # e o candidato sem data nao e indexado: nao sai par nenhum, nem para a fila
    assert identity.casar([com_data], [sem_data]) == []
    # com data dos dois lados, o mesmo nome casa: o que bloqueia e a data ausente, nao o nome
    assert identity.casar([com_data], [identity.Registro("tse", "x", nome, date(1957, 9, 29))])


def test_corpo_minusculo_nao_e_julgado_pela_proporcao(banco, tmp_raw, zip_amostra):
    """Abaixo de `MINIMO_PARA_PROPORCAO` a proporcao e ruido: 1 de 3 e 33% e nao e formato novo.

    PONTO CEGO DECLARADO: corpo minusculo com formato novo tem as datas anuladas em vez de reprovar.
    Nao e cenario real (de 2010 em diante o piso de linhas da coleta recusa corpo desse tamanho antes
    de chegar aqui), e o preco de nao ter o ponto cego seria reprovar corpo bom por uma linha.
    """
    base = tse.parse_candidatos(zip_amostra).head(3)
    cid = _gravar(banco, base.with_columns(
        DT_NASCIMENTO=pl.Series(["01/02/1990", "01/02/1990", "01/02/90"])))
    assert load.carregar_tse_candidatos(banco, cid) == 3
    assert banco.execute(
        "select descartados, datas_anuladas from coleta where id = %s", (cid,)).fetchone() == (0, 1)


def test_nome_civil_da_candidatura_vem_de_nm_candidato(banco, tmp_raw, zip_amostra):
    df = tse.parse_candidatos(zip_amostra)
    load.carregar_tse_candidatos(banco, _gravar(banco, df))
    gravado = dict(banco.execute("select sq_candidato, nome_civil from candidatura").fetchall())
    assert gravado == dict(zip(df["SQ_CANDIDATO"], df["NM_CANDIDATO"]))
    assert any(not n.isascii() for n in gravado.values())   # a amostra tem acento de verdade


def test_recarga_sem_nascimento_preserva_o_ja_conhecido(banco, tmp_raw, zip_amostra):
    df = tse.parse_candidatos(zip_amostra)
    load.carregar_tse_candidatos(banco, _gravar(banco, df))
    antes = dict(banco.execute("select sq_candidato, nascimento from candidatura").fetchall())
    assert all(v is not None for v in antes.values())
    sem = df.with_columns(DT_NASCIMENTO=pl.lit("#NULO"))
    cid2 = _gravar(banco, sem)
    load.carregar_tse_candidatos(banco, cid2)
    assert dict(banco.execute("select sq_candidato, nascimento from candidatura").fetchall()) == antes
    # e a mesma coleta duas vezes tambem mantem
    load.carregar_tse_candidatos(banco, cid2)
    assert dict(banco.execute("select sq_candidato, nascimento from candidatura").fetchall()) == antes


def test_a_faixa_de_plausibilidade_continua_e_so_a_consequencia_mudou(banco, tmp_raw, zip_amostra):
    """Ruling 73 classifica, Ruling 109 e 111 decidem o que fazer. A faixa nao foi afrouxada.

    `to_date("%d/%m/%Y")` aceita '01/02/90' como 0090-02-01 sem erro, entao a faixa continua sendo o
    que pega ano de dois digitos. Os limites exatos (1900 e ano da eleicao menos 16) continuam
    validos; um dia alem deles continua sendo recusado, agora por ANULACAO contada em
    `coleta.datas_anuladas` (Ruling 111) em vez de por reprovacao do corpo: a candidatura e gravada,
    so a data sai. E o que os `assert` deste teste conferem.
    """
    base = tse.parse_candidatos(zip_amostra).head(3)
    nos_limites = base.with_columns(
        DT_NASCIMENTO=pl.Series(["01/01/1900", "31/12/2010", "01/02/1990"]))
    cid = _gravar(banco, nos_limites)
    assert load.carregar_tse_candidatos(banco, cid) == 3
    assert banco.execute(
        "select datas_anuladas from coleta where id = %s", (cid,)).fetchone() == (0,)
    for ruim in ("01/02/90", "29/09/0057", "01/01/1850", "01/01/2020"):   # o ultimo: 6 anos em 2026
        cid = _gravar(banco, base.with_columns(
            DT_NASCIMENTO=pl.Series(["01/02/1990", "01/02/1990", ruim])))
        load.carregar_tse_candidatos(banco, cid)
        assert banco.execute(
            "select datas_anuladas from coleta where id = %s", (cid,)).fetchone() == (1,), ruim
    assert banco.execute("select count(*) from candidatura").fetchone()[0] == 3
