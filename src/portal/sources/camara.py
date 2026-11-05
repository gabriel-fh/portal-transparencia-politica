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
# Piso de plausibilidade (a fonte tem 7889 linhas; a amostra de contrato tem 50). Pega captura
# truncada de forma grosseira, nao uma perda parcial.
MINIMO_LINHAS = 50


def parse_deputados(conteudo: bytes) -> pl.DataFrame:
    """CSV utf-8-sig separado por ';', tudo como texto (a tipagem e da carga)."""
    texto = conteudo.decode("utf-8-sig")
    return pl.read_csv(io.StringIO(texto), separator=";", infer_schema=False)


def validar_deputados(df: pl.DataFrame) -> None:
    """Recusa corpo que nao e um cadastro de deputados (pagina de erro, captura truncada).

    octet-stream e tipo guarda-chuva: o content-type nao basta. Uma linha `ok` em `coleta` tem de
    significar copia valida da fonte, entao a validacao vem ANTES de `raw.gravar`.
    """
    faltando = sorted(COLUNAS_ESPERADAS - set(df.columns))
    if faltando:
        raise ValueError(f"corpo nao e o cadastro de deputados: faltam colunas {faltando}")
    if df.height < MINIMO_LINHAS:
        raise ValueError(f"cadastro de deputados implausivel: {df.height} linhas (minimo {MINIMO_LINHAS})")


def coletar_deputados(conn, cliente: Cliente) -> int:
    """Baixa o cadastro, valida, grava o Parquet bruto e devolve o `coleta.id`."""
    conteudo = cliente.obter(URL_DEPUTADOS, tipo_esperado=TIPO_CSV)
    df = parse_deputados(conteudo)
    validar_deputados(df)
    return raw.gravar(conn, FONTE, RECURSO, URL_DEPUTADOS, df)
