"""Fonte Camara dos Deputados, arquivos abertos: cadastro de todos os deputados da historia.

Usa o CSV em massa e nao a API: a API oscila (504 intermitente, 405 com problem+json em endpoint
valido) e o CSV mostrou-se estavel. A coluna `cpf` existe mas vem vazia nos 7889 registros
(medido em 2026-11-04); e por isso que a identidade e resolvida por nome e nascimento.
"""
import io
import json
from urllib.parse import urlsplit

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


def parse_csv(conteudo: bytes) -> pl.DataFrame:
    """CSV utf-8-sig separado por ';', tudo como texto (a tipagem e da carga)."""
    texto = conteudo.decode("utf-8-sig")
    return pl.read_csv(io.StringIO(texto), separator=";", infer_schema=False)


def parse_deputados(conteudo: bytes) -> pl.DataFrame:
    return parse_csv(conteudo)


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


# ---------------------------------------------------------------------------------------------
# Tarefa 9: votos, votacoes, orientacoes, legislaturas e a listagem de deputados por legislatura.
#
# Medido em 2026-11-05. Os tres arquivos anuais saem de /arquivos/<recurso>/csv/<recurso>-{ano}.csv,
# utf-8-sig, separador ';', servidos como octet-stream (como o cadastro). Anos publicados: 2001 a 2026
# para votos e votacoes; orientacoes so de 2003 (404 em 2001 e 2002). Antes de 2001, so votacoes.
# `votacoesVotos` NAO traz data da votacao nem se ela e nominal: a data vem de `votacoes`, e "nominal"
# e ter voto individual publicado. Nao existe `/deputados/{id}/votos`.
# ---------------------------------------------------------------------------------------------
URL_VOTOS = "https://dadosabertos.camara.leg.br/arquivos/votacoesVotos/csv/votacoesVotos-{ano}.csv"
URL_ORIENTACOES = "https://dadosabertos.camara.leg.br/arquivos/votacoesOrientacoes/csv/votacoesOrientacoes-{ano}.csv"
URL_VOTACOES = "https://dadosabertos.camara.leg.br/arquivos/votacoes/csv/votacoes-{ano}.csv"
URL_LEGISLATURAS = "https://dadosabertos.camara.leg.br/arquivos/legislaturas/csv/legislaturas.csv"
URL_DEPUTADOS_API = "https://dadosabertos.camara.leg.br/api/v2/deputados"
FONTE_API = "camara_api"
RECURSO_LEGISLATURAS = "legislaturas"

# Primeiro ano em que os tres arquivos existem. Votos e votacoes comecam em 2001, mas 2001 e 2002 tem 386
# e 2295 votos e nao tem arquivo de orientacoes: nao entram no piso, que e de ano completo.
ANO_MINIMO_VOTOS = 2003

COLUNAS_VOTOS_ESPERADAS = frozenset({"idVotacao", "dataHoraVoto", "voto", "deputado_id",
                                     "deputado_siglaPartido", "deputado_siglaUf"})
COLUNAS_VOTACOES_ESPERADAS = frozenset({"id", "data", "dataHoraRegistro", "siglaOrgao", "aprovacao", "descricao"})
COLUNAS_ORIENTACOES_ESPERADAS = frozenset({"idVotacao", "siglaBancada", "orientacao"})
COLUNAS_LEGISLATURAS_ESPERADAS = frozenset({"idLegislatura", "dataInicio", "dataFim"})
COLUNAS_DEPUTADOS_LEGISLATURA_ESPERADAS = frozenset({"id", "nome", "siglaUf", "idLegislatura"})

# Pisos medidos em 2026-11-05 em TODOS os anos de 2003 a 2026: a menor contagem real foi 12380 votos (2003),
# 396 orientacoes (2003) e 1493 votacoes (2020). Cada piso fica abaixo do minimo e nao foi calibrado em
# fixture. Ano em curso no comeco de janeiro pode ficar abaixo: quem coleta passa `minimo_linhas`.
MINIMO_VOTOS_PRODUCAO = 10_000
MINIMO_ORIENTACOES_PRODUCAO = 300
MINIMO_VOTACOES_PRODUCAO = 1_000
# A listagem repete o deputado uma vez por partido (882 itens e 648 ids distintos na legislatura 57, 1073 e
# 613 na 56, unicas medidas): o piso conta LINHAS e e de 480, abaixo das 513 cadeiras. Legislaturas mais
# antigas nao foram medidas.
MINIMO_DEPUTADOS_LEGISLATURA_PRODUCAO = 480
MINIMO_LEGISLATURAS_PRODUCAO = 50    # 58 medidas

PAGINAS_MAXIMAS = 100   # 9 medidas para a legislatura 57 com 100 itens por pagina


def recurso_votos(ano: int) -> str:
    return f"votos_{ano}"


def recurso_orientacoes(ano: int) -> str:
    return f"orientacoes_{ano}"


def recurso_votacoes(ano: int) -> str:
    return f"votacoes_{ano}"


def recurso_deputados_legislatura(legislatura: int) -> str:
    return f"deputados_legislatura_{legislatura}"


def _exigir_ano(ano) -> None:
    # bool e subclasse de int; 2025.5 e "2025" nao sao ano
    if isinstance(ano, bool) or not isinstance(ano, int) or not ANO_MINIMO_VOTOS <= ano <= raw.agora().year:
        raise ValueError(f"ano {ano!r} fora do que a fonte publica ({ANO_MINIMO_VOTOS} ate o ano corrente)")


def _validar_csv(df: pl.DataFrame, esperadas: frozenset, nome: str, minimo_linhas: int) -> None:
    faltando = sorted(esperadas - set(df.columns))
    if faltando:
        raise ValueError(f"corpo nao e o arquivo de {nome}: faltam colunas {faltando}")
    if df.height < minimo_linhas:
        raise ValueError(f"arquivo de {nome} implausivel: {df.height} linhas (minimo {minimo_linhas})")


def _exigir_sem_repeticao(df: pl.DataFrame, chave: list[str], nome: str) -> None:
    repetidas = df.group_by(chave).len().filter(pl.col("len") > 1)
    if repetidas.height:
        raise ValueError(f"{nome} com chave {tuple(chave)} repetido em {repetidas.height} grupos; "
                         f"exemplo: {repetidas.row(0)[:-1]}")


def validar_votos(df: pl.DataFrame, *, minimo_linhas: int = MINIMO_VOTOS_PRODUCAO) -> None:
    """Recusa corpo que nao e o arquivo de votos. Um deputado so vota uma vez por votacao (0 repetidos medidos)."""
    _validar_csv(df, COLUNAS_VOTOS_ESPERADAS, "votos", minimo_linhas)
    _exigir_sem_repeticao(df, ["idVotacao", "deputado_id"], "votos")


def validar_votacoes(df: pl.DataFrame, *, minimo_linhas: int = MINIMO_VOTACOES_PRODUCAO) -> None:
    _validar_csv(df, COLUNAS_VOTACOES_ESPERADAS, "votacoes", minimo_linhas)
    _exigir_sem_repeticao(df, ["id"], "votacoes")


def validar_orientacoes(df: pl.DataFrame, *, minimo_linhas: int = MINIMO_ORIENTACOES_PRODUCAO) -> None:
    _validar_csv(df, COLUNAS_ORIENTACOES_ESPERADAS, "orientacoes", minimo_linhas)
    _exigir_sem_repeticao(df, ["idVotacao", "siglaBancada"], "orientacoes")


def _coletar_anual(conn, cliente: Cliente, url_modelo: str, ano: int, recurso: str, validar, minimo_linhas: int) -> int:
    _exigir_ano(ano)
    url = url_modelo.format(ano=ano)
    df = parse_csv(cliente.obter(url, tipo_esperado=TIPO_CSV))
    validar(df, minimo_linhas=minimo_linhas)
    return raw.gravar(conn, FONTE, recurso, url, df)


def coletar_votos(conn, cliente: Cliente, ano: int, *, minimo_linhas: int = MINIMO_VOTOS_PRODUCAO) -> int:
    """Baixa o CSV anual de votos individuais, valida, grava o bruto e devolve o `coleta.id`."""
    return _coletar_anual(conn, cliente, URL_VOTOS, ano, recurso_votos(ano), validar_votos, minimo_linhas)


def coletar_orientacoes(conn, cliente: Cliente, ano: int, *, minimo_linhas: int = MINIMO_ORIENTACOES_PRODUCAO) -> int:
    return _coletar_anual(conn, cliente, URL_ORIENTACOES, ano, recurso_orientacoes(ano), validar_orientacoes, minimo_linhas)


def coletar_votacoes(conn, cliente: Cliente, ano: int, *, minimo_linhas: int = MINIMO_VOTACOES_PRODUCAO) -> int:
    """Baixa o CSV anual de votacoes (data, orgao, descricao, aprovacao), que o de votos nao traz."""
    return _coletar_anual(conn, cliente, URL_VOTACOES, ano, recurso_votacoes(ano), validar_votacoes, minimo_linhas)


def coletar_legislaturas(conn, cliente: Cliente, *, minimo_linhas: int = MINIMO_LEGISLATURAS_PRODUCAO) -> int:
    """Baixa legislaturas.csv (dataInicio e dataFim por legislatura), de onde sai o termo do mandato."""
    df = parse_csv(cliente.obter(URL_LEGISLATURAS, tipo_esperado=TIPO_CSV))
    _validar_csv(df, COLUNAS_LEGISLATURAS_ESPERADAS, "legislaturas", minimo_linhas)
    _exigir_sem_repeticao(df, ["idLegislatura"], "legislaturas")
    return raw.gravar(conn, FONTE, RECURSO_LEGISLATURAS, URL_LEGISLATURAS, df)


def parse_deputados_legislatura(conteudo: bytes) -> pl.DataFrame:
    """`{"dados": [...]}` da listagem; um registro por item, tudo como texto, nenhum campo descartado."""
    corpo = json.loads(conteudo)
    if not isinstance(corpo, dict) or not isinstance(corpo.get("dados"), list):
        raise ValueError("envelope inesperado: falta dados")
    if not corpo["dados"]:
        return pl.DataFrame()
    return pl.from_dicts(corpo["dados"], infer_schema_length=None).cast(pl.String)


def _proxima_pagina(conteudo: bytes, atual: str) -> str | None:
    corpo = json.loads(conteudo)
    for link in corpo.get("links", []) if isinstance(corpo, dict) else []:
        if link.get("rel") == "next":
            proxima = link.get("href")
            if urlsplit(proxima)[:2] != urlsplit(atual)[:2]:
                raise ValueError(f"a proxima pagina aponta para outro servidor: {proxima}")
            return proxima
    return None


def coletar_deputados_legislatura(conn, cliente: Cliente, legislatura: int, *,
                                  minimo_linhas: int = MINIMO_DEPUTADOS_LEGISLATURA_PRODUCAO) -> int:
    """Percorre `GET /deputados?idLegislatura=N` (paginado, 100 por pagina) e grava o bruto concatenado.

    A proxima pagina vem em `links[rel=next]`; ela tem de ficar no mesmo servidor e nao pode repetir
    uma pagina ja lida. Medido: 504 intermitente (o `Cliente` retenta) e envelope `{dados, links}`.
    A listagem NAO tem datas: o termo vem de `legislaturas.csv`.
    """
    url = URL_DEPUTADOS_API
    params = {"idLegislatura": legislatura, "itens": 100}
    vistas: set[str] = set()
    paginas: list[pl.DataFrame] = []
    while url is not None:
        if url in vistas or len(vistas) >= PAGINAS_MAXIMAS:
            raise ValueError(f"paginacao em ciclo ou sem fim em {url} depois de {len(vistas)} paginas")
        vistas.add(url)
        conteudo = cliente.obter(url, params=params)
        pagina = parse_deputados_legislatura(conteudo)
        if pagina.height:
            paginas.append(pagina)
        url, params = _proxima_pagina(conteudo, url), None
    df = pl.concat(paginas, how="diagonal") if paginas else pl.DataFrame()
    _validar_csv(df, COLUNAS_DEPUTADOS_LEGISLATURA_ESPERADAS, "deputados da legislatura", minimo_linhas)
    return raw.gravar(conn, FONTE_API, recurso_deputados_legislatura(legislatura),
                      f"{URL_DEPUTADOS_API}?idLegislatura={legislatura}", df)
