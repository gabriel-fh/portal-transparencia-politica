"""Fonte Camara dos Deputados, arquivos abertos: cadastro de todos os deputados da historia.

Usa o CSV em massa e nao a API: a API oscila (504 intermitente, 405 com problem+json em endpoint
valido) e o CSV mostrou-se estavel. A coluna `cpf` existe mas vem vazia nos 7889 registros
(medido em 2026-11-04); e por isso que a identidade e resolvida por nome e nascimento.
"""
import io
import json
import unicodedata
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


def _achatar(registro: dict, prefixo: str = "") -> dict:
    """Achata um registro aninhado em colunas de nome PONTUADO, a convencao da propria fonte.

    `eventos-{ano}.csv` ja vem com `localCamara.nome` e `localCamara.sala`, entao o nome pontuado e
    como a Camara achata objeto em tabela, nao uma convencao inventada aqui. Lista vira texto JSON,
    pelo mesmo motivo de `senado._plano`: a camada bruta e a copia inteira da fonte, entao nenhum
    campo e descartado, so achatado (`/composicao/lideranca` e `/lideres` trazem objeto aninhado, e
    `cast(pl.String)` sobre uma coluna de struct levantaria).
    """
    plano: dict = {}
    for chave, valor in registro.items():
        nome = f"{prefixo}{chave}"
        if isinstance(valor, dict):
            plano |= _achatar(valor, f"{nome}.")
        elif isinstance(valor, list):
            plano[nome] = json.dumps(valor, ensure_ascii=False)
        else:
            plano[nome] = valor
    return plano


def parse_dados(conteudo: bytes) -> pl.DataFrame:
    """`{"dados": [...]}` da API; um registro por item, tudo como texto, nenhum campo descartado."""
    corpo = json.loads(conteudo)
    if not isinstance(corpo, dict) or not isinstance(corpo.get("dados"), list):
        raise ValueError("envelope inesperado: falta dados")
    if not corpo["dados"]:
        return pl.DataFrame()
    return pl.from_dicts([_achatar(i) for i in corpo["dados"]], infer_schema_length=None).cast(pl.String)


def parse_deputados_legislatura(conteudo: bytes) -> pl.DataFrame:
    """A listagem da legislatura e um `{"dados": [...]}` sem campo aninhado: o envelope e o mesmo."""
    return parse_dados(conteudo)


def _proxima_pagina(conteudo: bytes, atual: str) -> str | None:
    corpo = json.loads(conteudo)
    for link in corpo.get("links", []) if isinstance(corpo, dict) else []:
        if link.get("rel") == "next":
            proxima = link.get("href")
            if urlsplit(proxima)[:2] != urlsplit(atual)[:2]:
                raise ValueError(f"a proxima pagina aponta para outro servidor: {proxima}")
            return proxima
    return None


def _paginar(cliente: Cliente, url: str, params: dict | None) -> pl.DataFrame:
    """Concatena todas as paginas de um endpoint paginado da API da Camara, em um quadro de texto.

    UMA definicao do laco, para os tres recursos paginados desta fonte, porque os tres medem coisas
    bem diferentes e duas copias divergiriam no primeiro conserto que um lado recebesse: 9 paginas na
    listagem da legislatura 57, 17 em `/orgaos` e 50 em `/legislaturas/56/lideres` (medidos em
    2026-11-05 e 2026-11-06).

    A proxima pagina vem em `links[rel=next]`, tem de ficar no mesmo servidor e nao pode repetir uma
    pagina ja lida. `params` vale so na primeira chamada: o `href` do `next` ja carrega os dele.
    """
    vistas: set[str] = set()
    paginas: list[pl.DataFrame] = []
    while url is not None:
        if url in vistas or len(vistas) >= PAGINAS_MAXIMAS:
            raise ValueError(f"paginacao em ciclo ou sem fim em {url} depois de {len(vistas)} paginas")
        vistas.add(url)
        conteudo = cliente.obter(url, params=params)
        pagina = parse_dados(conteudo)
        if pagina.height:
            paginas.append(pagina)
        url, params = _proxima_pagina(conteudo, url), None
    return pl.concat(paginas, how="diagonal") if paginas else pl.DataFrame()


def coletar_deputados_legislatura(conn, cliente: Cliente, legislatura: int, *,
                                  minimo_linhas: int = MINIMO_DEPUTADOS_LEGISLATURA_PRODUCAO) -> int:
    """Percorre `GET /deputados?idLegislatura=N` (paginado, 100 por pagina) e grava o bruto concatenado.

    Medido: 504 intermitente (o `Cliente` retenta) e envelope `{dados, links}`. A listagem NAO tem
    datas: o termo vem de `legislaturas.csv`.
    """
    df = _paginar(cliente, URL_DEPUTADOS_API, {"idLegislatura": legislatura, "itens": 100})
    _validar_csv(df, COLUNAS_DEPUTADOS_LEGISLATURA_ESPERADAS, "deputados da legislatura", minimo_linhas)
    return raw.gravar(conn, FONTE_API, recurso_deputados_legislatura(legislatura),
                      f"{URL_DEPUTADOS_API}?idLegislatura={legislatura}", df)


# ---------------------------------------------------------------------------------------------
# Rodada 3 (Ruling 99): composicao de bloco partidario, SO dos blocos que a API publica por id.
#
# Medido em 2026-11-05: `/blocos/{id}` traz {id, nome, idLegislatura, federacao} e `/blocos/{id}/partidos`
# traz a lista de partidos ({sigla, nome}); o `nome` do bloco lista os membros na ordem em que a Camara os
# abrevia na orientacao ("UNIÃO, PP, PSD, ..." vira "Bl UniPpPsd..."), e a lista de partidos vem em OUTRA
# ordem. A LISTA `/blocos` e incompleta (4 blocos da legislatura 57, sem o 590) e o 504 e frequente. Nao ha
# chave que ligue `siglaBancada` ao bloco (`uriBancada` vem vazio), entao quais ids coletar e CURADO, e
# cada entrada cita o recurso que a confirma. Entrada sem recurso nao entra.
# ---------------------------------------------------------------------------------------------
URL_BLOCOS = "https://dadosabertos.camara.leg.br/api/v2/blocos"
# id do recurso, o que o confirma (medido em 2026-11-05).
BLOCOS_COM_RECURSO = {
    589: "GET /blocos/589: 'UNIÃO, PP, PSD, REPUBLICANOS, MDB, Federação PSDB CIDADANIA, PODE', legislatura 57",
    590: "GET /blocos/590: 'AVANTE, SOLIDARIEDADE, PRD', legislatura 57 (ausente da lista /blocos)",
}
COLUNAS_BLOCO_ESPERADAS = frozenset({"bloco_id", "bloco_nome", "idLegislatura", "sigla", "origem"})


def recurso_bloco(id_bloco: int) -> str:
    return f"bloco_{id_bloco}"


def parse_bloco(nome_payload: bytes, partidos_payload: bytes) -> pl.DataFrame:
    """Uma linha por partido do bloco, com o nome e a legislatura do bloco repetidos; tudo texto."""
    bloco = json.loads(nome_payload)
    if not isinstance(bloco, dict) or not isinstance(bloco.get("dados"), dict):
        raise ValueError("envelope inesperado: /blocos/{id} sem dados")
    partidos = json.loads(partidos_payload)
    if not isinstance(partidos, dict) or not isinstance(partidos.get("dados"), list):
        raise ValueError("envelope inesperado: /blocos/{id}/partidos sem dados")
    b = bloco["dados"]
    siglas = [p.get("sigla") for p in partidos["dados"]]
    origem = "partidos"
    derivadas = _siglas_do_nome(b.get("nome") or "")
    if siglas:
        # a propria fonte diz o membro de dois jeitos: o nome do bloco e a lista. Se divergem, o corpo e suspeito
        if sorted(derivadas) != sorted(siglas):
            raise ValueError(f"bloco {b.get('id')}: o nome ({sorted(derivadas)}) e /partidos ({sorted(siglas)}) divergem")
    else:
        # MEDIDO: /blocos/590/partidos devolve `dados: []` de forma estavel (8 tentativas), e so o `nome` do bloco
        # traz os membros. O nome e CAMPO DA FONTE (nao uma abreviacao truncada lida por mim) e, no 589, coincide
        # com /partidos; a origem fica registrada para o leitor ver de onde cada composicao vem.
        siglas, origem = derivadas, "nome"
    linhas = [{"bloco_id": str(b.get("id")), "bloco_nome": b.get("nome"), "idLegislatura": str(b.get("idLegislatura")),
               "federacao": str(b.get("federacao")), "sigla": s, "origem": origem} for s in siglas]
    if not linhas:
        return pl.DataFrame(schema={c: pl.String for c in sorted(COLUNAS_BLOCO_ESPERADAS)})
    return pl.from_dicts(linhas, infer_schema_length=None).cast(pl.String)


def _siglas_do_nome(nome: str) -> list[str]:
    """"UNIÃO, PP, Federação PSDB CIDADANIA" vira UNIÃO, PP, PSDB, CIDADANIA (a federacao lista os seus partidos)."""
    siglas = []
    for item in (i.strip() for i in nome.split(",") if i.strip()):
        siglas += item.split()[1:] if item.startswith("Federação ") else [item]
    return siglas


def validar_bloco(df: pl.DataFrame, id_bloco: int) -> None:
    faltando = sorted(COLUNAS_BLOCO_ESPERADAS - set(df.columns))
    if faltando:
        raise ValueError(f"corpo nao e a composicao de bloco: faltam colunas {faltando}")
    # um bloco tem ao menos dois partidos (medido: 8 no 589 e 3 no 590); um so e corpo vazio ou truncado
    if df.height < 2:
        raise ValueError(f"composicao do bloco {id_bloco} implausivel: {df.height} partidos (minimo 2)")
    if set(df["bloco_id"].to_list()) != {str(id_bloco)}:
        raise ValueError(f"corpo nao e o bloco {id_bloco}: {df['bloco_id'].unique().to_list()}")
    if df["sigla"].is_null().any() or df["bloco_nome"].is_null().any() or df["idLegislatura"].is_null().any():
        raise ValueError(f"bloco {id_bloco} sem sigla de partido, nome ou legislatura")
    repetidas = df.filter(pl.col("sigla").is_duplicated())["sigla"].unique().to_list()
    if repetidas:
        raise ValueError(f"bloco {id_bloco} com partido repetido: {sorted(repetidas)}")


def coletar_bloco(conn, cliente: Cliente, id_bloco: int) -> int:
    """Baixa `/blocos/{id}` e `/blocos/{id}/partidos`, valida, grava o bruto e devolve o `coleta.id`.

    So aceita id de `BLOCOS_COM_RECURSO`: a curadoria e o que impede coletar bloco que nao se consegue
    ligar a nenhuma bancada.
    """
    if id_bloco not in BLOCOS_COM_RECURSO:
        raise ValueError(f"bloco {id_bloco} nao esta em BLOCOS_COM_RECURSO: entrada sem recurso confirmado nao entra")
    url = f"{URL_BLOCOS}/{id_bloco}"
    df = parse_bloco(cliente.obter(url), cliente.obter(f"{url}/partidos"))
    validar_bloco(df, id_bloco)
    return raw.gravar(conn, FONTE_API, recurso_bloco(id_bloco), url, df)


def coletar_blocos(conn, cliente: Cliente) -> list[int]:
    """Coleta todos os blocos curados; devolve os `coleta.id`."""
    return [coletar_bloco(conn, cliente, i) for i in BLOCOS_COM_RECURSO]


# ---- ligacao entre a abreviacao da orientacao e o bloco (so para blocos com recurso)

# Bancadas de bloco que a fonte nomeia e que NAO tem recurso na API (medido em 2026-11-05: so os ids 584 a 590
# existem na legislatura 57, e nenhum tem esta composicao). Entram na tabela como "sem composicao publicada" e
# o leitor as ve em vw_infidelidade_bloco_sem_composicao. Fechada: bancada de bloco que nao esta aqui nem casa
# com um recurso FALHA ALTO na carga de orientacoes.
BANCADAS_DE_BLOCO_SEM_COMPOSICAO = {
    "Bl PlFdrPtUniPp...": "2025: sem recurso na API",
    "Bl PlFdrPTUniPp...": "2025: sem recurso na API",
    "Bl PlUniPpPsd...": "2025: sem recurso na API",
    "Bl MdbPsdRepPode": "2023 e 2024: sem recurso na API",
    "Bl MdbPsdRepPodePsc": "2023: sem recurso na API",
    "Bl UniPpFdrPsdbCid...": "2023 e 2024: sem recurso na API",
    "Bloco Parlamentar": "2023: nome generico, sem recurso na API",
}


def eh_bancada_de_bloco(bancada: str) -> bool:
    return bancada.startswith("Bl ") or bancada.startswith("Bloco")


def _normaliza(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFD", texto)
    return "".join(c for c in sem_acento if unicodedata.category(c) != "Mn").lower()


def _unidades_do_nome(nome_do_bloco: str) -> list[str]:
    """"UNIÃO, PP, Federação PSDB CIDADANIA" vira UNIÃO, PP, Federação, PSDB, CIDADANIA (a ordem do nome)."""
    return [p for item in nome_do_bloco.split(",") for p in item.split()]


def _quantidades_de_membros_nomeados(bancada: str, nome_do_bloco: str) -> set[int]:
    """Para cada leitura possivel da abreviacao, quantos membros (do inicio do nome) ela nomeia."""
    s = _normaliza(bancada.removeprefix("Bl ").removesuffix("..."))
    unidades = [_normaliza(u) for u in _unidades_do_nome(nome_do_bloco)]

    def leituras(resto: str, i: int) -> set[int]:
        if not resto:
            return {i} if i > 0 else set()
        if i >= len(unidades):
            return set()
        u = unidades[i]
        achadas: set[int] = set()
        for n in range(min(len(u), len(resto)), 1, -1):
            if resto.startswith(u[:n]):
                achadas |= leituras(resto[n:], i + 1)
        return achadas

    return leituras(s, 0)


def abreviacao_casa_com_bloco(bancada: str, nome_do_bloco: str) -> bool:
    """A abreviacao ("Bl UniPpPsd...") e uma sequencia de PREFIXOS (2 letras ou mais) dos primeiros membros do
    nome do bloco, na ordem. Conferivel: casa ou nao casa, sem escolher por aproximacao."""
    return bool(_quantidades_de_membros_nomeados(bancada, nome_do_bloco))


def membros_nomeados(bancada: str, nome_do_bloco: str) -> list[str]:
    """Os membros que a abreviacao NOMEIA (Ruling 100): so eles tem evidencia datada de pertencer ao bloco.

    O arquivo de orientacoes de cada ano e artefato datado, e o prefixo de um partido nele atesta o partido
    NAQUELE ano. Quem a abreviacao nao nomeia (a "..." esconde o resto) nao tem evidencia: a composicao de
    `/blocos/{id}/partidos` e de HOJE. A leitura vale para os partidos nomeados, nunca para completar.
    Mais de uma leitura com quantidades diferentes de membros e ambiguo e falha, em vez de escolher.
    """
    quantidades = _quantidades_de_membros_nomeados(bancada, nome_do_bloco)
    if len(quantidades) != 1:
        raise ValueError(f"a abreviacao {bancada!r} tem leituras com quantidades diferentes de membros "
                         f"({sorted(quantidades)}) no bloco {nome_do_bloco!r}: nao escolho")
    return _unidades_do_nome(nome_do_bloco)[:next(iter(quantidades))]


# ---------------------------------------------------------------------------------------------
# Tarefa 10: eventos, presenca e proposicoes (autoria e tema).
#
# Medido em 2026-11-05, de 2001 a 2026, nos mesmos CSV em massa, utf-8-sig, ';', octet-stream. Os cinco
# arquivos tem UM conjunto de colunas em todos os anos. `eventosPresencaDeputados` lista SO os presentes
# (idEvento, idDeputado, dataHoraInicio): nao ha coluna nem linha de ausencia, e 25% dos eventos de 2025
# (788 de 3225) nao tem nenhuma linha de presenca. `eventos` nao repete id e nao tem data vazia.
# ---------------------------------------------------------------------------------------------
URL_EVENTOS = "https://dadosabertos.camara.leg.br/arquivos/eventos/csv/eventos-{ano}.csv"
URL_PRESENCA = "https://dadosabertos.camara.leg.br/arquivos/eventosPresencaDeputados/csv/eventosPresencaDeputados-{ano}.csv"
URL_AUTORES = "https://dadosabertos.camara.leg.br/arquivos/proposicoesAutores/csv/proposicoesAutores-{ano}.csv"
URL_PROPOSICOES = "https://dadosabertos.camara.leg.br/arquivos/proposicoes/csv/proposicoes-{ano}.csv"
URL_TEMAS = "https://dadosabertos.camara.leg.br/arquivos/proposicoesTemas/csv/proposicoesTemas-{ano}.csv"

COLUNAS_EVENTOS_ESPERADAS = frozenset({"id", "dataHoraInicio", "situacao", "descricao", "descricaoTipo", "localExterno",
                                         "localCamara.nome", "localCamara.predio", "localCamara.sala",
                                         "localCamara.andar"})
COLUNAS_PRESENCA_ESPERADAS = frozenset({"idEvento", "idDeputado", "dataHoraInicio"})
COLUNAS_PROPOSICOES_ESPERADAS = frozenset({"id", "siglaTipo", "numero", "ano", "ementa", "dataApresentacao"})
COLUNAS_AUTORES_ESPERADAS = frozenset({"idProposicao", "idDeputadoAutor", "codTipoAutor", "tipoAutor", "nomeAutor",
                                       "siglaPartidoAutor", "siglaUFAutor", "ordemAssinatura", "proponente"})
COLUNAS_TEMAS_ESPERADAS = frozenset({"uriProposicao", "codTema", "tema", "relevancia"})

# Menor contagem real de 2003 a 2026 (2026 em curso), medida em 2026-11-05: eventos 693 (2020, ano de
# pandemia), presenca 63752 (2026), autores 21269 (2014), proposicoes 17401 (2014), temas 4093 (2014). Cada
# piso fica entre 40% e 100% (exclusive) do menor valor medido e nao foi calibrado em fixture.
MINIMO_EVENTOS_PRODUCAO = 500
MINIMO_PRESENCA_PRODUCAO = 40_000
MINIMO_AUTORES_PRODUCAO = 15_000
MINIMO_PROPOSICOES_PRODUCAO = 12_000
MINIMO_TEMAS_PRODUCAO = 3_000

# Tipo de evento -> admite deliberacao. Os 40 nomes distintos de `/referencias/eventos/codTipoEvento` (41 codigos:
# "Sessão Deliberativa" tem dois; medido em 2026-11-05; 37 nomes aparecem em 2001 a 2026 e 3 nao). A referencia so traz o nome: quais deliberam e leitura do
# nome, e esta tabela e FECHADA, entao um tipo novo da fonte falha alto em vez de virar "nao deliberativo" em
# silencio. "Audiencia Publica e Deliberacao" e as de depoimento com deliberacao admitem deliberar e contam
# como deliberativas; "Sessao Nao Deliberativa ..." e "Reuniao de Instalacao e Eleicao" nao.
TIPOS_DE_EVENTO: dict[str, bool] = {
    "Sessão Deliberativa": True,
    "Reunião Deliberativa": True,
    "Audiência Pública e Deliberação": True,
    "Tomada de Depoimento e Deliberação": True,
    "Tom. Depoimento, Aud. Pública e Delib.": True,
    "Sessão Não Deliberativa Solene": False,
    "Sessão Não Deliberativa de Debates": False,
    "Trabalho de Comissões": False,
    "Audiência Pública": False,
    "Tomada de Depoimento": False,
    "Tomada de Depoimento e Audiência Pública": False,
    "Seminário": False,
    "Mesa Redonda": False,
    "Reunião de Debate": False,
    "Visita Técnica": False,
    "Visita Oficial": False,
    "Painel": False,
    "Simpósio": False,
    "Sessão Preparatória - Posse": False,
    "Sessão Preparatória - Eleição": False,
    "Reunião de Instalação e Eleição": False,
    "Reunião de Instalação": False,
    "Reunião de Eleição": False,
    "Comissão Geral": False,
    "Debate": False,
    "Outro Evento": False,
    "Diligência": False,
    "Sessão de Eleição": False,
    "Palestra": False,
    "Conferência": False,
    "Ato Solene de Instalação": False,
    "Reunião": False,
    "Sessão Solene": False,
    "Sessão de Debates": False,
    "Teste do Painel Eletrônico": False,
    "Reunião Técnica": False,
    "Reunião de Comparecimento de Ministro(a)": False,
    "Evento Técnico": False,
    "Homenagem": False,
    "Prévia Ordem do Dia": False,
}


def recurso_eventos(ano: int) -> str:
    return f"eventos_{ano}"


def recurso_presenca(ano: int) -> str:
    return f"presenca_{ano}"


def recurso_proposicoes(ano: int) -> str:
    return f"proposicoes_{ano}"


def recurso_autores(ano: int) -> str:
    return f"autores_{ano}"


def recurso_temas(ano: int) -> str:
    return f"temas_{ano}"


def validar_eventos(df: pl.DataFrame, *, minimo_linhas: int = MINIMO_EVENTOS_PRODUCAO) -> None:
    _validar_csv(df, COLUNAS_EVENTOS_ESPERADAS, "eventos", minimo_linhas)
    _exigir_sem_repeticao(df, ["id"], "eventos")


def validar_presenca(df: pl.DataFrame, *, minimo_linhas: int = MINIMO_PRESENCA_PRODUCAO) -> None:
    """Uma pessoa registra presenca uma vez por evento (0 repetidos em 2001 a 2026)."""
    _validar_csv(df, COLUNAS_PRESENCA_ESPERADAS, "presenca", minimo_linhas)
    _exigir_sem_repeticao(df, ["idEvento", "idDeputado"], "presenca")


def validar_proposicoes(df: pl.DataFrame, *, minimo_linhas: int = MINIMO_PROPOSICOES_PRODUCAO) -> None:
    _validar_csv(df, COLUNAS_PROPOSICOES_ESPERADAS, "proposicoes", minimo_linhas)
    _exigir_sem_repeticao(df, ["id"], "proposicoes")


def validar_autores(df: pl.DataFrame, *, minimo_linhas: int = MINIMO_AUTORES_PRODUCAO) -> None:
    """`ordemAssinatura` e unico por proposicao. O mesmo deputado pode repetir (com ordens diferentes): a carga consolida."""
    _validar_csv(df, COLUNAS_AUTORES_ESPERADAS, "autores", minimo_linhas)
    _exigir_sem_repeticao(df, ["idProposicao", "ordemAssinatura"], "autores")


def validar_temas(df: pl.DataFrame, *, minimo_linhas: int = MINIMO_TEMAS_PRODUCAO) -> None:
    _validar_csv(df, COLUNAS_TEMAS_ESPERADAS, "temas", minimo_linhas)
    # (proposicao, tema, relevancia): a mesma proposicao e tema com duas relevancias existe na fonte (2006)
    _exigir_sem_repeticao(df, ["uriProposicao", "codTema", "relevancia"], "temas")


def coletar_eventos(conn, cliente: Cliente, ano: int, *, minimo_linhas: int = MINIMO_EVENTOS_PRODUCAO) -> int:
    return _coletar_anual(conn, cliente, URL_EVENTOS, ano, recurso_eventos(ano), validar_eventos, minimo_linhas)


def coletar_presenca(conn, cliente: Cliente, ano: int, *, minimo_linhas: int = MINIMO_PRESENCA_PRODUCAO) -> int:
    return _coletar_anual(conn, cliente, URL_PRESENCA, ano, recurso_presenca(ano), validar_presenca, minimo_linhas)


def coletar_proposicoes(conn, cliente: Cliente, ano: int, *, minimo_linhas: int = MINIMO_PROPOSICOES_PRODUCAO) -> int:
    return _coletar_anual(conn, cliente, URL_PROPOSICOES, ano, recurso_proposicoes(ano), validar_proposicoes, minimo_linhas)


def coletar_autores(conn, cliente: Cliente, ano: int, *, minimo_linhas: int = MINIMO_AUTORES_PRODUCAO) -> int:
    return _coletar_anual(conn, cliente, URL_AUTORES, ano, recurso_autores(ano), validar_autores, minimo_linhas)


def coletar_temas(conn, cliente: Cliente, ano: int, *, minimo_linhas: int = MINIMO_TEMAS_PRODUCAO) -> int:
    return _coletar_anual(conn, cliente, URL_TEMAS, ano, recurso_temas(ano), validar_temas, minimo_linhas)


# ---------------------------------------------------------------------------------------------
# Tarefa 13: orgaos, composicao de comissao, lideranca e o historico do deputado.
#
# Medido em 2026-11-06:
# - `GET /orgaos` e PAGINADO: 17 paginas de 100, 1659 orgaos, ids distintos nos 1659, 21 valores de
#   `tipoOrgao` e 2 orgaos sem sigla. O apendice da tarefa orcou UMA requisicao para este recurso.
# - `GET /legislaturas/{id}/lideres` tambem e paginado, e e o recurso MAIS INSTAVEL do projeto: por
#   horas ele respondeu 504 text/plain em toda tentativa nas duas legislaturas, inclusive na PRIMEIRA
#   pagina, com 8 tentativas e espera base de 2s. Depois, no mesmo dia, respondeu inteiro: 3063
#   designacoes na legislatura 57 (31 paginas) e 4967 na 56 (50 paginas). As duas leituras sao
#   verdadeiras, e e por isso que a coleta parcial de recurso paginado nao grava nada: o 504 no meio
#   da paginacao vira `FonteIndisponivel`, linha de `coleta` com `erro` e aviso no `freshness`.
#   O item traz `parlamentar` (objeto), `titulo` ('Líder'), `bancada` ({tipo, nome, uri}) e as datas.
#   `bancada.uri` falta em 692 das 3063 linhas da 57 e em 300 das 4967 da 56 (as bancadas de
#   lideranca, como 'Governo na CD' e 'Minoria no CN', nao tem recurso proprio na API).
# - `GET /deputados/{id}/historico` traz `{"dados": [...]}`, uma linha por mudanca de nome, partido ou
#   exercicio, com `dataHora`, `siglaPartido`, `idLegislatura`, `situacao`, `condicaoEleitoral` e
#   `descricaoStatus`. NAO e paginado (so `links[rel=self]`). O deputado 204426 tem 6 linhas, 3 delas
#   com o mesmo `dataHora` e `idLegislatura` diferente (56, 57 e 58), entao a ordem total precisa dos
#   dois campos.
# - `orgaosDeputados-L{n}.csv`: 13343 linhas na L57, utf-8-sig, ';', octet-stream, 215 orgaos e 663
#   deputados. Nenhuma linha sem `cargo` nem sem `dataInicio`; 3078 sem `dataFim`; 59 dos 215 orgaos
#   NAO estao em `/orgaos`. O download caiu uma vez no meio do corpo (`RemoteProtocolError`), e o
#   `Cliente` trata isso como falha de rede e retenta.
# ---------------------------------------------------------------------------------------------
URL_ORGAOS = "https://dadosabertos.camara.leg.br/api/v2/orgaos"
URL_LIDERES = "https://dadosabertos.camara.leg.br/api/v2/legislaturas/{legislatura}/lideres"
URL_HISTORICO = "https://dadosabertos.camara.leg.br/api/v2/deputados/{id}/historico"
URL_ORGAOS_DEPUTADOS = "https://dadosabertos.camara.leg.br/arquivos/orgaosDeputados/csv/orgaosDeputados-L{legislatura}.csv"

RECURSO_ORGAOS = "orgaos"
RECURSO_LIDERES_PREFIXO = "lideres_"
RECURSO_HISTORICO_PREFIXO = "historico_"
RECURSO_ORGAOS_DEPUTADOS_PREFIXO = "orgaos_deputados_"

# O `descricaoStatus` do RETRATO de legislatura, que nao e um evento datado e por isso nao entra na
# derivacao de filiacao. Medido em 2026-11-06 nos 648 deputados da legislatura 57: as 1801 linhas com
# este status, de legislaturas 48 a 58, trazem todas o MESMO `dataHora` (2023-02-01T00:00, o inicio da
# legislatura CORRENTE), e as mesmas 1801 sao as unicas com `situacao` nula. A razao inteira esta em
# `load._filiacoes_do_historico`, que e quem depende disto.
STATUS_RETRATO_DA_LEGISLATURA = "Nome no início da legislatura / Partido no início da legislatura"

COLUNAS_ORGAOS_ESPERADAS = frozenset({"id", "sigla", "nome", "codTipoOrgao", "tipoOrgao"})
COLUNAS_LIDERES_ESPERADAS = frozenset({"parlamentar.id", "titulo", "bancada.tipo", "bancada.nome", "dataInicio"})
COLUNAS_HISTORICO_ESPERADAS = frozenset({"id", "siglaPartido", "dataHora", "idLegislatura", "descricaoStatus"})
COLUNAS_ORGAOS_DEPUTADOS_ESPERADAS = frozenset({"uriOrgao", "siglaOrgao", "nomeOrgao", "uriDeputado",
                                                "cargo", "dataInicio", "dataFim"})

# 1659 orgaos medidos. O cadastro e cumulativo (lista todo orgao da historia, 1404 deles comissoes de
# medida provisoria), entao so cresce; 1000 recusa captura truncada com folga e nao foi calibrado em
# fixture.
MINIMO_ORGAOS_PRODUCAO = 1000
# MEDIDO em 2026-11-06, depois de o endpoint voltar: 3063 designacoes na legislatura 57 e 4967 na 56.
# O piso fica em 1000, DELIBERADAMENTE abaixo da faixa de 40% a 100% que os pisos anuais usam, e a
# razao e que o menor dos dois numeros vem de uma legislatura EM CURSO: a 57 ainda recebe designacao,
# e no comeco de uma legislatura a contagem e pequena de verdade. Quem coletar uma legislatura
# recem-instalada passa `minimo_linhas` de proposito, como nos arquivos anuais.
#
# O QUE ESTE PISO NAO FAZ: ele NAO recusa captura truncada. A comparacao e `df.height < minimo_linhas`
# (ver `_validar_csv`), entao 1000 linhas PASSA, e 1000 e 33% das 3063 da L57. Medido: `validar_lideres`
# aceita 10 das 31 paginas da legislatura 57 como copia valida, e recusa 9 (900 linhas). A unica
# protecao real contra truncamento e ESTRUTURAL e esta em `_paginar`: a paginacao termina quando a
# fonte para de declarar `links[rel=next]`, e 504, link para outro servidor ou pagina repetida
# levantam. Se a fonte parar de emitir `rel=next` antes do fim, o laco termina normal e so a contagem
# decide, e ai este piso aceita o corpo curto. Isso fica declarado, nao consertado: exigir que a
# ultima pagina seja a do `links[rel=last]` e o conserto, e ele precisa de medicao do envelope, que a
# camada bruta nao guarda (ela guarda so `dados`).
MINIMO_LIDERES_PRODUCAO = 1000
# 13343 linhas medidas na L57 (unica legislatura medida). 5000 fica bem abaixo e acima de uma captura
# truncada; legislatura antiga, com menos orgaos, pode cair abaixo dele e ser recusada como corpo
# implausivel, e nesse dia o piso e que precisa de medicao.
MINIMO_ORGAOS_DEPUTADOS_PRODUCAO = 5_000


def recurso_lideres(legislatura: int) -> str:
    return f"{RECURSO_LIDERES_PREFIXO}{legislatura}"


def recurso_historico(id_deputado: str) -> str:
    return f"{RECURSO_HISTORICO_PREFIXO}{id_deputado}"


def recurso_orgaos_deputados(legislatura: int) -> str:
    return f"{RECURSO_ORGAOS_DEPUTADOS_PREFIXO}{legislatura}"


def exigir_legislatura_medida(legislatura) -> None:
    """Recusa legislatura fora das medidas, dizendo o que falta e como obter (Ruling 135).

    `coletar_lideres` e `coletar_orgaos_deputados` sao o primeiro codigo deste projeto que recebe a
    legislatura DO CHAMADOR e nao de uma constante, e o piso das legislaturas 54 para tras continua
    nao medido. Buscar a URL de uma legislatura nao medida devolveria 404 ou corpo implausivel, e
    `backfill._rodar_unidade` gravaria isso como erro DA FONTE, que e erro que nao e erro de fonte e
    estraga o relatorio do `freshness`. Recusar antes da rede e a mesma decisao que
    `unidades_anuais_da_camara` toma para ano fora da janela.

    A lista vive em `backfill.LEGISLATURAS_MEDIDAS`, onde ela ja decide quais listagens a etapa base
    coleta, e e IMPORTADA aqui em vez de copiada: duas listas de "legislaturas medidas" divergiriam
    no primeiro dia em que alguem medisse a 55, e a divergencia seria silenciosa (uma coleta que a
    base faz e o coletor recusa). O import fica DENTRO da funcao porque `backfill` importa este
    modulo: no topo seria ciclo de importacao. A alternativa, mover a constante para ca, trocaria uma
    linha de import por mexer no alvo de `monkeypatch` de dois testes da Tarefa 11.
    """
    from portal.pipeline.backfill import LEGISLATURAS_MEDIDAS
    if isinstance(legislatura, bool) or not isinstance(legislatura, int):
        raise ValueError(f"legislatura invalida: {legislatura!r}")
    if legislatura not in LEGISLATURAS_MEDIDAS:
        raise ValueError(
            f"legislatura {legislatura} nao esta entre as medidas {LEGISLATURAS_MEDIDAS}: o piso de "
            f"plausibilidade dela nao foi medido, e coletar sem piso aceitaria corpo truncado como "
            f"copia valida. Para incluir a {legislatura}, meca quantos orgaos e quantos lideres a "
            f"fonte publica nela, ponha o piso em MINIMO_LIDERES_PRODUCAO ou "
            f"MINIMO_ORGAOS_DEPUTADOS_PRODUCAO e acrescente-a a backfill.LEGISLATURAS_MEDIDAS")


def validar_orgaos(df: pl.DataFrame, *, minimo_linhas: int = MINIMO_ORGAOS_PRODUCAO) -> None:
    """Recusa corpo que nao e a lista de orgaos. O `id` nao repete (1659 distintos em 1659 medidos)."""
    _validar_csv(df, COLUNAS_ORGAOS_ESPERADAS, "orgaos", minimo_linhas)
    _exigir_sem_repeticao(df, ["id"], "orgaos")
    if df["nome"].is_null().any() or (df["nome"].str.strip_chars() == "").any():
        raise ValueError("orgao sem nome")


def coletar_orgaos(conn, cliente: Cliente, *, minimo_linhas: int = MINIMO_ORGAOS_PRODUCAO) -> int:
    """Percorre `GET /orgaos` (paginado) e grava o bruto concatenado; devolve o `coleta.id`."""
    df = _paginar(cliente, URL_ORGAOS, {"itens": 100})
    validar_orgaos(df, minimo_linhas=minimo_linhas)
    return raw.gravar(conn, FONTE_API, RECURSO_ORGAOS, URL_ORGAOS, df)


def validar_lideres(df: pl.DataFrame, legislatura: int, *, minimo_linhas: int = MINIMO_LIDERES_PRODUCAO) -> None:
    """Recusa corpo que nao e a lista de lideres, ou designacao sem parlamentar, bancada ou inicio."""
    _validar_csv(df, COLUNAS_LIDERES_ESPERADAS, f"lideres da legislatura {legislatura}", minimo_linhas)
    for campo in ("parlamentar.id", "titulo", "bancada.tipo", "bancada.nome", "dataInicio"):
        if df[campo].is_null().any() or (df[campo].str.strip_chars() == "").any():
            raise ValueError(f"lideranca sem {campo} (legislatura {legislatura})")


def coletar_lideres(conn, cliente: Cliente, legislatura: int, *,
                    minimo_linhas: int = MINIMO_LIDERES_PRODUCAO) -> int:
    """Percorre `GET /legislaturas/{id}/lideres` (paginado) e grava o bruto; devolve o `coleta.id`.

    Legislatura fora das medidas recusa ANTES da rede (Ruling 135). Uma pagina que caia no meio da
    paginacao sobe como `FonteIndisponivel` e NADA e gravado: copia parcial de recurso paginado nao e
    copia valida. Isso aconteceu de verdade em 2026-11-06, por horas, nas duas legislaturas, e depois
    o mesmo endpoint entregou as 31 e as 50 paginas: o furo era da fonte e era temporario, e e a linha
    de `coleta` com `erro` que diz ao operador qual recurso ficou sem copia naquele dia.
    """
    exigir_legislatura_medida(legislatura)
    url = URL_LIDERES.format(legislatura=legislatura)
    df = _paginar(cliente, url, {"itens": 100})
    validar_lideres(df, legislatura, minimo_linhas=minimo_linhas)
    return raw.gravar(conn, FONTE_API, recurso_lideres(legislatura), url, df)


def validar_historico(df: pl.DataFrame, id_deputado: str) -> None:
    """Recusa corpo vazio, de outro deputado, ou com linha sem data, partido ou legislatura.

    Piso de UMA linha: todo deputado do cadastro tem historico (ao menos a posse), e corpo vazio e
    indistinguivel de captura truncada.
    """
    faltando = sorted(COLUNAS_HISTORICO_ESPERADAS - set(df.columns))
    if faltando:
        raise ValueError(f"corpo nao e o historico do deputado: faltam colunas {faltando}")
    if df.height == 0:
        raise ValueError(f"historico vazio para o deputado {id_deputado}")
    if set(df["id"].to_list()) != {str(id_deputado)}:
        raise ValueError(f"corpo do historico nao e do deputado {id_deputado}: {df['id'].unique().to_list()}")
    for campo in ("dataHora", "siglaPartido", "idLegislatura"):
        if df[campo].is_null().any() or (df[campo].str.strip_chars() == "").any():
            raise ValueError(f"historico sem {campo} (deputado {id_deputado})")


def coletar_historico(conn, cliente: Cliente, id_deputado: str) -> int:
    """Baixa `GET /deputados/{id}/historico`, valida, grava o bruto e devolve o `coleta.id`.

    E a UNICA fonte de filiacao partidaria do deputado: a Camara nao publica endpoint de filiacao, e
    o TSE nao publica filiacao nenhuma (so o partido de cada candidatura). Por isso o corpo INTEIRO
    vai para a camada bruta, sem recorte de campo (Ruling 133): `condicao` e o exercicio real saem
    dele na tarefa seguinte, e recoletar custa uma requisicao por deputado.
    """
    url = URL_HISTORICO.format(id=id_deputado)
    df = parse_dados(cliente.obter(url))
    validar_historico(df, id_deputado)
    return raw.gravar(conn, FONTE_API, recurso_historico(id_deputado), url, df)


def validar_orgaos_deputados(df: pl.DataFrame, *,
                             minimo_linhas: int = MINIMO_ORGAOS_DEPUTADOS_PRODUCAO) -> None:
    """Recusa corpo que nao e a composicao dos orgaos, ou participacao sem orgao, cargo ou inicio.

    NAO exige chave sem repeticao, e isso e medicao: 16 grupos de
    (uriOrgao, uriDeputado, cargo, dataInicio) aparecem duas vezes na L57, sempre com um `dataFim`
    vazio e um preenchido. Com `dataFim` na chave, zero repeticao. Quem decide o que fazer com isso e
    a carga, e a decisao esta na migracao 034: as duas linhas ficam.
    """
    _validar_csv(df, COLUNAS_ORGAOS_DEPUTADOS_ESPERADAS, "composicao dos orgaos", minimo_linhas)
    for campo in ("uriOrgao", "nomeOrgao", "uriDeputado", "cargo", "dataInicio"):
        if df[campo].is_null().any() or (df[campo].str.strip_chars() == "").any():
            raise ValueError(f"participacao em orgao sem {campo}")
    _exigir_sem_repeticao(df, ["uriOrgao", "uriDeputado", "cargo", "dataInicio", "dataFim"],
                          "composicao dos orgaos")


def coletar_orgaos_deputados(conn, cliente: Cliente, legislatura: int, *,
                             minimo_linhas: int = MINIMO_ORGAOS_DEPUTADOS_PRODUCAO) -> int:
    """Baixa `orgaosDeputados-L{n}.csv` (a composicao dos orgaos da Camara na legislatura).

    E o recurso que torna a composicao de comissao BARATA: uma requisicao traz as 13343 participacoes
    da L57, contra uma por deputado se ela saisse de `/deputados/{id}/orgaos`.
    """
    exigir_legislatura_medida(legislatura)
    url = URL_ORGAOS_DEPUTADOS.format(legislatura=legislatura)
    df = parse_csv(cliente.obter(url, tipo_esperado=TIPO_CSV))
    validar_orgaos_deputados(df, minimo_linhas=minimo_linhas)
    return raw.gravar(conn, FONTE, recurso_orgaos_deputados(legislatura), url, df)
