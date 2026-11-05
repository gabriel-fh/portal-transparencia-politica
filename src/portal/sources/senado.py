"""Fonte Senado Federal, API de dados abertos: cadastro de senadores em exercicio e mandatos.

A API responde XML por padrao; JSON so com `Accept: application/json`. O `Cliente` ja manda esse
cabecalho (`tipo_esperado` padrao), entao toda chamada daqui pede JSON. O Senado nao publica CPF.

Medido em 2026-11-05:
- `/senador/lista/atual` traz `ListaParlamentarEmExercicio.Parlamentares.Parlamentar[]`, cada item
  com `IdentificacaoParlamentar` e `Mandato`. NAO traz `DadosBasicosParlamentar`: data de
  nascimento e naturalidade so existem em `/senador/{codigo}`. 81 itens (70 titulares e 11
  suplentes em exercicio).
- `/senador/{codigo}/mandatos` traz `MandatoParlamentar.Parlamentar.Mandatos.Mandato[]`.
- A API oscila: 503 com `application/problem+json` intermitente (o `Cliente` ja trata como falha).
"""
import json

import polars as pl

from portal import db, raw
from portal.http import Cliente, FonteIndisponivel

FONTE = "senado_api"
RECURSO_SENADORES = "senadores_em_exercicio"
BASE = "https://legis.senado.leg.br/dadosabertos"
# Colunas lidas pela carga; sem elas o corpo nao e a lista de senadores em exercicio.
COLUNAS_ESPERADAS = frozenset({"CodigoParlamentar", "NomeParlamentar", "NomeCompletoParlamentar",
                               "SexoParlamentar", "UfParlamentar", "SiglaPartidoParlamentar"})
# Piso de plausibilidade: a lista traz quem esta em EXERCICIO (81 medidos em 2026-11-05), nao as 81
# cadeiras. 70 recusa captura truncada e aceita composicao com cadeira vaga ou licenciada.
MINIMO_SENADORES_PRODUCAO = 70

# Subconjunto que a carga de mandatos le. O Parquet bruto guarda TODO campo da fonte; so isto e exigido.
COLUNAS_MANDATOS_ESPERADAS = ("CodigoParlamentar", "NomeParlamentar", "CodigoMandato", "UfParlamentar",
                              "NumeroLegislatura", "DataInicio", "DataFim", "DescricaoParticipacao")
COLUNAS_DETALHE_ESPERADAS = frozenset({"CodigoParlamentar", "DataNascimento"})
# Presentes sempre no bruto do detalhe (nulas quando a fonte omite: 8 de 81 sem naturalidade em 2026-11-05).
COLUNAS_DETALHE_BASE = ("DataNascimento", "Naturalidade", "UfNaturalidade")


def _recurso_mandatos(codigo: str) -> str:
    return f"mandatos_{codigo}"


def _recurso_detalhe(codigo: str) -> str:
    return f"detalhe_{codigo}"


def _plano(registro: dict) -> dict:
    """Campos escalares como estao; aninhados (dict ou lista) serializados em texto JSON.

    A camada bruta e a copia inteira da fonte: nenhum campo e descartado, so achatado.
    """
    return {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
            for k, v in registro.items()}


def _como_lista(valor) -> list:
    """A conversao XML para JSON do Senado colapsa lista de um item em objeto; ausente vira lista vazia."""
    if valor is None:
        return []
    return valor if isinstance(valor, list) else [valor]


def _desce(payload: bytes, *caminho: str):
    """Desce o envelope pelo caminho; envelope diferente (inclusive JSON de erro) levanta ValueError."""
    no = json.loads(payload)
    percorrido = []
    for chave in caminho:
        percorrido.append(chave)
        if not isinstance(no, dict) or chave not in no:
            raise ValueError(f"envelope inesperado: falta {'.'.join(percorrido)}")
        no = no[chave]
    return no


def parse_lista_atual(payload: bytes) -> pl.DataFrame:
    """Um registro por parlamentar, com os campos escalares de `IdentificacaoParlamentar`."""
    itens = _como_lista(_desce(payload, "ListaParlamentarEmExercicio", "Parlamentares", "Parlamentar"))
    registros = [
        _plano(item["IdentificacaoParlamentar"])
        | _plano({k: v for k, v in item.items() if k != "IdentificacaoParlamentar"})
        for item in itens
    ]
    if not registros:
        return pl.DataFrame()
    return pl.from_dicts(registros, infer_schema_length=None).cast(pl.String)


def validar_senadores(df: pl.DataFrame, *, minimo_linhas: int = MINIMO_SENADORES_PRODUCAO) -> None:
    """Recusa corpo que nao e a lista de senadores (envelope de erro, captura truncada).

    Um JSON de erro faz parse normalmente e daria um DataFrame vazio: sem esta validacao viraria uma
    linha `coleta` `ok` apontando para um Parquet vazio. Vem ANTES de `raw.gravar`.
    """
    faltando = sorted(COLUNAS_ESPERADAS - set(df.columns))
    if faltando:
        raise ValueError(f"corpo nao e a lista de senadores: faltam colunas {faltando}")
    if df.height < minimo_linhas:
        raise ValueError(f"lista de senadores implausivel: {df.height} linhas (minimo {minimo_linhas})")
    repetidos = df.filter(pl.col("CodigoParlamentar").is_duplicated())["CodigoParlamentar"].unique().to_list()
    if repetidos:
        raise ValueError(f"lista de senadores com CodigoParlamentar repetido: {sorted(repetidos)[:10]}")


def coletar_senadores(conn, cliente: Cliente, *, minimo_linhas: int = MINIMO_SENADORES_PRODUCAO) -> int:
    """Baixa a lista de senadores em exercicio, valida, grava o Parquet bruto e devolve o `coleta.id`."""
    url = f"{BASE}/senador/lista/atual"
    df = parse_lista_atual(cliente.obter(url))
    validar_senadores(df, minimo_linhas=minimo_linhas)
    return raw.gravar(conn, FONTE, RECURSO_SENADORES, url, df)


def parse_mandatos(payload: bytes) -> pl.DataFrame:
    """Um mandato por linha. Inicio na primeira legislatura, fim na ultima (mandato de 8 anos).

    Medido em 2026-11-05: um suplente (6358) vem com um primeiro item "fantasma", sem
    `CodigoMandato` e sem `Exercicios`, com o mesmo inicio do mandato real. Esse item e descartado;
    item sem codigo mas com exercicio e corpo defeituoso e falha alto.
    """
    parlamentar = _desce(payload, "MandatoParlamentar", "Parlamentar")
    linhas = []
    for m in _como_lista((parlamentar.get("Mandatos") or {}).get("Mandato")):
        if not m.get("CodigoMandato"):
            if _como_lista((m.get("Exercicios") or {}).get("Exercicio")):
                raise ValueError(f"mandato sem CodigoMandato mas com exercicio (parlamentar {parlamentar.get('Codigo')})")
            continue
        primeira = m.get("PrimeiraLegislaturaDoMandato") or {}
        ultima = m.get("SegundaLegislaturaDoMandato") or primeira
        linhas.append({
            "CodigoParlamentar": parlamentar.get("Codigo"),
            "NomeParlamentar": parlamentar.get("Nome"),
            "NumeroLegislatura": primeira.get("NumeroLegislatura"),
            "DataInicio": primeira.get("DataInicio"),
            "DataFim": ultima.get("DataFim"),
        } | _plano(m))  # todo campo do Mandato (Exercicios, Partidos, Suplentes...) segue no bruto
    if not linhas:
        return pl.DataFrame(schema={c: pl.String for c in COLUNAS_MANDATOS_ESPERADAS})
    return pl.from_dicts(linhas, infer_schema_length=None).cast(pl.String)


def validar_mandatos(df: pl.DataFrame, codigo: str) -> None:
    """Recusa corpo vazio ou de outro parlamentar: a copia `ok` tem de ser a pedida."""
    faltando = sorted(set(COLUNAS_MANDATOS_ESPERADAS) - set(df.columns))
    if faltando:
        raise ValueError(f"corpo nao e a lista de mandatos: faltam colunas {faltando}")
    if df.height == 0:
        raise ValueError(f"nenhum mandato para o senador {codigo}")
    if set(df["CodigoParlamentar"].to_list()) != {codigo}:
        raise ValueError(f"corpo de mandatos nao e do senador {codigo}: {df['CodigoParlamentar'].unique().to_list()}")


def coletar_mandatos(conn, cliente: Cliente, codigo: str) -> int:
    """Baixa os mandatos de um senador, valida, grava o Parquet bruto e devolve o `coleta.id`."""
    url = f"{BASE}/senador/{codigo}/mandatos"
    df = parse_mandatos(cliente.obter(url))
    validar_mandatos(df, codigo)
    return raw.gravar(conn, FONTE, _recurso_mandatos(codigo), url, df)


def parse_detalhe(payload: bytes) -> pl.DataFrame:
    """Uma linha: `IdentificacaoParlamentar` e `DadosBasicosParlamentar` achatados, o resto em JSON.

    Medido em 2026-11-05 (81 de 81 senadores): `DataNascimento` sempre presente; `Naturalidade` e
    `UfNaturalidade` ausentes em 8.
    """
    parlamentar = _desce(payload, "DetalheParlamentar", "Parlamentar")
    if not isinstance(parlamentar.get("IdentificacaoParlamentar"), dict):
        raise ValueError("envelope inesperado: falta DetalheParlamentar.Parlamentar.IdentificacaoParlamentar")
    registro = (
        {c: None for c in COLUNAS_DETALHE_BASE}
        | _plano(parlamentar["IdentificacaoParlamentar"])
        | _plano(parlamentar.get("DadosBasicosParlamentar") or {})
        | _plano({k: v for k, v in parlamentar.items()
                  if k not in ("IdentificacaoParlamentar", "DadosBasicosParlamentar")})
    )
    return pl.from_dicts([registro], infer_schema_length=None).cast(pl.String)


def validar_detalhe(df: pl.DataFrame, codigo: str) -> None:
    """Recusa corpo que nao e o detalhe do parlamentar pedido."""
    faltando = sorted(COLUNAS_DETALHE_ESPERADAS - set(df.columns))
    if faltando:
        raise ValueError(f"corpo nao e o detalhe de senador: faltam colunas {faltando}")
    if df.height != 1 or df["CodigoParlamentar"][0] != codigo:
        raise ValueError(f"corpo do detalhe nao e do senador {codigo}: {df['CodigoParlamentar'].to_list()}")


def coletar_detalhe(conn, cliente: Cliente, codigo: str) -> int:
    """Baixa `/senador/{codigo}` (fonte do nascimento), valida, grava o bruto e devolve o `coleta.id`.

    Fonte fora do ar para este senador nao derruba a rodada: grava uma coleta `erro` (sem Parquet) e
    segue. Corpo que chega mas e defeituoso levanta ValueError. Se o dia ja tem copia `ok`, ela e
    preservada e o erro nao a sobrescreve.
    """
    url = f"{BASE}/senador/{codigo}"
    recurso = _recurso_detalhe(codigo)
    try:
        conteudo = cliente.obter(url)
    except FonteIndisponivel:
        instante = raw.agora()
        boa = conn.execute(
            "select id from coleta where fonte = %s and recurso = %s and status = 'ok' "
            "and (dt_coleta at time zone 'UTC')::date = %s", (FONTE, recurso, instante.date()),
        ).fetchone()
        if boa:
            return boa[0]
        return db.registrar_coleta(conn, FONTE, recurso, url, "", "erro", 0, None, instante)
    df = parse_detalhe(conteudo)
    validar_detalhe(df, codigo)
    return raw.gravar(conn, FONTE, recurso, url, df)
