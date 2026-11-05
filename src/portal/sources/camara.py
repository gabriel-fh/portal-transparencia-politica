"""Fonte Camara dos Deputados, arquivos abertos: cadastro de todos os deputados da historia.

Usa o CSV em massa e nao a API: a API oscila (504 intermitente, 405 com problem+json em endpoint
valido) e o CSV mostrou-se estavel. A coluna `cpf` existe mas vem vazia nos 7889 registros
(medido em 2026-11-04); e por isso que a identidade e resolvida por nome e nascimento.
"""
import io

import polars as pl

from portal import raw
from portal.http import Cliente

FONTE = "camara_arquivos"
RECURSO = "deputados"
URL_DEPUTADOS = "https://dadosabertos.camara.leg.br/arquivos/deputados/csv/deputados.csv"
# O servidor responde este CSV como octet-stream (medido em 2026-11-04), nao como text/csv.
TIPO_CSV = "application/octet-stream"
# Colunas lidas pela carga; sem elas o corpo nao e este cadastro.
COLUNAS_ESPERADAS = frozenset({"uri", "nome", "nomeCivil", "cpf", "siglaSexo", "dataNascimento",
                               "ufNascimento", "municipioNascimento"})
# Piso de plausibilidade da coleta real: 7889 linhas medidas em 2026-11-04. O cadastro e
# cumulativo (lista todo deputado da historia da Camara), entao so cresce; 7000 deixa folga sem
# ser decorativo. Testes com a amostra de 50 linhas passam um piso menor, explicitamente.
MINIMO_LINHAS_PRODUCAO = 7000


def parse_deputados(conteudo: bytes) -> pl.DataFrame:
    """CSV utf-8-sig separado por ';', tudo como texto (a tipagem e da carga)."""
    texto = conteudo.decode("utf-8-sig")
    return pl.read_csv(io.StringIO(texto), separator=";", infer_schema=False)


def validar_deputados(df: pl.DataFrame, *, minimo_linhas: int = MINIMO_LINHAS_PRODUCAO) -> None:
    """Recusa corpo que nao e um cadastro de deputados (pagina de erro, captura truncada).

    octet-stream e tipo guarda-chuva: o content-type nao basta. Uma linha `ok` em `coleta` tem de
    significar copia valida da fonte, entao a validacao vem ANTES de `raw.gravar`.
    """
    faltando = sorted(COLUNAS_ESPERADAS - set(df.columns))
    if faltando:
        raise ValueError(f"corpo nao e o cadastro de deputados: faltam colunas {faltando}")
    if df.height < minimo_linhas:
        raise ValueError(f"cadastro de deputados implausivel: {df.height} linhas (minimo {minimo_linhas})")


def coletar_deputados(conn, cliente: Cliente, *, minimo_linhas: int = MINIMO_LINHAS_PRODUCAO) -> int:
    """Baixa o cadastro, valida, grava o Parquet bruto e devolve o `coleta.id`."""
    conteudo = cliente.obter(URL_DEPUTADOS, tipo_esperado=TIPO_CSV)
    df = parse_deputados(conteudo)
    validar_deputados(df, minimo_linhas=minimo_linhas)
    return raw.gravar(conn, FONTE, RECURSO, URL_DEPUTADOS, df)
