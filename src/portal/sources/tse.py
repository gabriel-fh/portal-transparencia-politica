"""Fonte TSE, dados abertos: candidatos por eleicao (um zip por ano).

E a unica fonte que publica CPF (Camara e Senado nao), entao e o pivo que liga o parlamentar a
decisoes, sancoes e gastos. O CPF inteiro NUNCA sai deste modulo: `parse_candidatos` troca a coluna
por `CPF_HASH` (sha256) e `CPF_4`, de modo que nem a camada bruta em Parquet o guarda.

Formato (medido em 2026-11-04): o zip tem um CSV por UF (`consulta_cand_{ano}_{UF}.csv`), mais
`leiame.pdf` e `consulta_cand_{ano}_BRASIL.csv`, que e a uniao exata dos CSV por UF (21017 linhas
iguais as 21017 do resto em 2026) e dobraria toda contagem se lido junto. Encoding latin-1,
separador ';'. O CDN responde o zip como application/zip.
"""
import hashlib
import io
import zipfile

import polars as pl

from portal import raw
from portal.http import Cliente

FONTE = "tse_cdn"
URL_CAND = "https://cdn.tse.jus.br/estatistica/sead/odsele/consulta_cand/consulta_cand_{ano}.zip"
TIPO_ZIP = "application/zip"
# Valores que o TSE usa para "sem informacao". Nas formas medidas em 2026 o `#` final falta
# ("#NULO", "#NE") e ha "-4"; as formas com `#` final vem de documentacao antiga e ficam por garantia.
SENTINELAS = frozenset({"#NULO#", "#NULO", "-1", "-3", "-4", "#NE#", "#NE"})
# Colunas lidas pela carga ou pela resolucao de identidade; sem elas o corpo nao e este arquivo.
COLUNAS_ESPERADAS = frozenset({
    "ANO_ELEICAO", "NR_TURNO", "TP_ABRANGENCIA", "SG_UF", "SG_UE", "NM_UE", "DS_CARGO", "SQ_CANDIDATO",
    "NM_CANDIDATO", "NM_URNA_CANDIDATO", "SG_PARTIDO", "NM_COLIGACAO", "DS_SITUACAO_CANDIDATURA",
    "DS_SIT_TOT_TURNO", "DT_NASCIMENTO", "SG_UF_NASCIMENTO", "CPF_HASH", "CPF_4",
})

# Piso de linhas por tipo de ano. Anos gerais (presidente, governador, senado, deputados) e
# municipais (prefeito, vereador) diferem em 15 a 30 vezes, entao uma constante so seria errada.
# Linhas medidas em 2026-11-04 nos zips reais, sem o CSV agregado BRASIL:
#   geral:     2010 22577, 2014 26263, 2018 29287, 2022 29322, 2026 21017
#   municipal: 2012 483741, 2016 498391, 2020 558804, 2024 463914
# O piso fica em cerca de 70% do menor valor medido de cada tipo: folga para variacao real entre
# eleicoes (2026 tem 28% menos linhas que 2022), mas rejeita corpo truncado. O ano de inicio e 2010
# porque e o mais antigo medido.
MINIMO_LINHAS_GERAL = 15_000
MINIMO_LINHAS_MUNICIPAL = 350_000
ANO_MAIS_ANTIGO = 2010


def minimo_linhas_producao(ano: int) -> int:
    """Piso de plausibilidade para o ano: eleicao geral (ano % 4 == 2) ou municipal (ano % 4 == 0)."""
    if ano < ANO_MAIS_ANTIGO or ano % 2 != 0:
        raise ValueError(f"ano {ano} sem piso medido: anos de eleicao a partir de {ANO_MAIS_ANTIGO}")
    return MINIMO_LINHAS_MUNICIPAL if ano % 4 == 0 else MINIMO_LINHAS_GERAL


def proteger_cpf(df: pl.DataFrame) -> pl.DataFrame:
    """Troca `NR_CPF_CANDIDATO` por `CPF_HASH` (sha256 hex dos 11 digitos) e `CPF_4`.

    Sentinela, vazio ou valor que nao tenha 11 digitos vira NULL nas duas colunas.
    """
    digitos = pl.col("NR_CPF_CANDIDATO").str.replace_all(r"\D", "")
    valido = digitos.str.len_chars() == 11
    return df.with_columns(
        CPF_HASH=pl.when(valido).then(
            digitos.map_elements(lambda c: hashlib.sha256(c.encode()).hexdigest(), return_dtype=pl.String)
        ),
        CPF_4=pl.when(valido).then(digitos.str.slice(7, 4)),
    ).drop("NR_CPF_CANDIDATO")


def parse_candidatos(zip_bytes: bytes) -> pl.DataFrame:
    """Concatena os CSV por UF do zip (ignora PDF e o agregado BRASIL), tudo como texto."""
    quadros = []
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        for nome in sorted(z.namelist()):
            minusculo = nome.lower()
            if not minusculo.endswith(".csv") or minusculo.endswith("_brasil.csv"):
                continue
            quadros.append(pl.read_csv(
                z.read(nome), separator=";", encoding="latin-1", infer_schema_length=0,
                # medido: o TSE publica linhas com mais campos que o cabecalho
                truncate_ragged_lines=True,
            ))
    if not quadros:
        raise ValueError("zip do TSE sem nenhum csv por UF")
    return proteger_cpf(pl.concat(quadros))


def validar_candidatos(df: pl.DataFrame, ano: int, *, minimo_linhas: int | None = None) -> None:
    """Recusa corpo que nao e o arquivo de candidatos do ano pedido (truncado, outro ano, outro layout).

    Roda ANTES de `raw.gravar`: uma linha `ok` em `coleta` tem de significar copia valida da fonte.
    """
    minimo = minimo_linhas_producao(ano) if minimo_linhas is None else minimo_linhas
    faltando = sorted(COLUNAS_ESPERADAS - set(df.columns))
    if faltando:
        raise ValueError(f"corpo nao e o arquivo de candidatos do TSE: faltam colunas {faltando}")
    anos = set(df["ANO_ELEICAO"].unique().to_list())
    if anos != {str(ano)}:
        raise ValueError(f"arquivo pedido para {ano} traz ANO_ELEICAO {sorted(anos, key=str)}")
    if df.height < minimo:
        raise ValueError(f"candidatos do TSE {ano} implausivel: {df.height} linhas (minimo {minimo})")


def coletar_candidatos(conn, cliente: Cliente, ano: int, *, minimo_linhas: int | None = None) -> int:
    """Baixa o zip do ano, valida, grava o Parquet bruto (sem CPF) e devolve o `coleta.id`."""
    minimo = minimo_linhas_producao(ano) if minimo_linhas is None else minimo_linhas
    url = URL_CAND.format(ano=ano)
    df = parse_candidatos(cliente.obter(url, tipo_esperado=TIPO_ZIP))
    validar_candidatos(df, ano, minimo_linhas=minimo)
    return raw.gravar(conn, FONTE, f"consulta_cand_{ano}", url, df)
