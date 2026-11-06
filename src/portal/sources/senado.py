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

from portal import raw
from portal.http import Cliente

FONTE = "senado_api"
RECURSO_SENADORES = "senadores_em_exercicio"
RECURSO_LEGISLATURA_PREFIXO = "senadores_legislatura_"
BASE = "https://legis.senado.leg.br/dadosabertos"
# Colunas lidas pela carga; sem elas o corpo nao e a lista de senadores em exercicio.
COLUNAS_ESPERADAS = frozenset({"CodigoParlamentar", "NomeParlamentar", "NomeCompletoParlamentar",
                               "SexoParlamentar", "UfParlamentar", "SiglaPartidoParlamentar"})
# Piso de plausibilidade: a lista traz quem esta em EXERCICIO (81 medidos em 2026-11-05), nao as 81
# cadeiras. 70 recusa captura truncada e aceita composicao com cadeira vaga ou licenciada.
MINIMO_SENADORES_PRODUCAO = 70

# Subconjunto que a carga de mandatos le. O Parquet bruto guarda TODO campo da fonte; so isto e exigido.
COLUNAS_MANDATOS_ESPERADAS = ("CodigoParlamentar", "CodigoMandato", "UfParlamentar",
                              "NumeroLegislatura", "DataInicio", "DataFim", "DescricaoParticipacao")
# Obrigatorias, com valor, em toda linha de mandato: sem elas a carga nao tem como gravar a linha.
CAMPOS_MANDATO_COM_VALOR = ("CodigoMandato", "NumeroLegislatura", "DataInicio")
# `DataNascimento` medida em 81 de 81 detalhes (2026-11-05), por isso exigida com valor.
# `Naturalidade` e `UfNaturalidade` ficam opcionais: ausentes em 8 de 81.
COLUNAS_DETALHE_ESPERADAS = frozenset({"CodigoParlamentar", "DataNascimento"})

# Vocabulario do Senado, traduzido aqui (como tse.SENTINELAS); o `load` so consome.
SEXO_PARA_SIGLA = {"Masculino": "M", "Feminino": "F"}


def condicao_do_mandato(descricao: str | None) -> str | None:
    """'Titular' vira titular; '1º Suplente' e '2º Suplente' viram suplente; o resto e desconhecido."""
    texto = (descricao or "").strip().lower()
    if texto.startswith("titular"):
        return "titular"
    if "suplente" in texto:
        return "suplente"
    return None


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
    for item in itens:
        if not isinstance(item, dict) or not isinstance(item.get("IdentificacaoParlamentar"), dict):
            raise ValueError("envelope inesperado: item sem IdentificacaoParlamentar")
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
        derivadas = {
            "CodigoParlamentar": parlamentar.get("Codigo"),
            "NomeParlamentar": parlamentar.get("Nome"),
            "NumeroLegislatura": primeira.get("NumeroLegislatura"),
            "DataInicio": primeira.get("DataInicio"),
            "DataFim": ultima.get("DataFim"),
        }
        # so o que a fonte mandou: coluna ausente na fonte nao pode existir no bruto, ou a validacao
        # por presenca de coluna nunca poderia recusar. Todo campo do Mandato segue no bruto.
        linhas.append({k: v for k, v in derivadas.items() if v is not None} | _plano(m))
    if not linhas:
        return pl.DataFrame(schema={c: pl.String for c in COLUNAS_MANDATOS_ESPERADAS})
    return pl.from_dicts(linhas, infer_schema_length=None).cast(pl.String)


def validar_mandatos(df: pl.DataFrame, codigo: str) -> None:
    """Recusa corpo vazio ou de outro parlamentar: a copia `ok` tem de ser a pedida."""
    if df.height == 0:
        raise ValueError(f"nenhum mandato para o senador {codigo}")
    faltando = sorted(set(COLUNAS_MANDATOS_ESPERADAS) - set(df.columns))
    if faltando:
        raise ValueError(f"corpo nao e a lista de mandatos: faltam colunas {faltando}")
    for campo in CAMPOS_MANDATO_COM_VALOR:
        if df[campo].is_null().any() or (df[campo].str.strip_chars() == "").any():
            raise ValueError(f"mandato sem {campo} (senador {codigo})")
    # Ruling 96: o MESMO inicio em dois mandatos nao e defeito. Medido: o senador 6295 tem dois mandatos de
    # Titular (582 e 592) com o mesmo inicio, UF e legislaturas, e a chave de `mandato` inclui o codigo. O
    # que e defeito e o MESMO CodigoMandato duas vezes.
    repetidos = df.filter(pl.col("CodigoMandato").is_duplicated())
    if repetidos.height:
        ofensores = "; ".join(
            f"{r['CodigoParlamentar']} inicio {r['DataInicio']} mandato {r['CodigoMandato']}"
            for r in repetidos.iter_rows(named=True))
        raise ValueError(f"mandatos com o mesmo CodigoMandato para o mesmo senador: {ofensores}")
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
    # copia exata: nenhuma coluna e injetada, para validar_detalhe poder recusar corpo sem DataNascimento
    registro = (
        _plano(parlamentar["IdentificacaoParlamentar"])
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
    nascimento = df["DataNascimento"][0]
    if nascimento is None or not nascimento.strip():
        raise ValueError(f"detalhe do senador {codigo} sem DataNascimento (medida em 81 de 81)")


def coletar_detalhe(conn, cliente: Cliente, codigo: str) -> int:
    """Baixa `/senador/{codigo}` (fonte do nascimento), valida, grava o bruto e devolve o `coleta.id`.

    Propaga `FonteIndisponivel` como os outros coletores: capturar por fonte, gravar `erro` e
    atualizar `freshness` e papel do orquestrador (Tarefa 11), nao de um coletor de um senador.
    """
    url = f"{BASE}/senador/{codigo}"
    df = parse_detalhe(cliente.obter(url))
    validar_detalhe(df, codigo)
    return raw.gravar(conn, FONTE, _recurso_detalhe(codigo), url, df)


# ---------------------------------------------------------------------------------------------
# Tarefa 9: votacoes nominais e secretas, e as janelas de exercicio do mandato.
#
# Medido em 2026-11-05 em `GET /dadosabertos/votacao` (o endpoint atual; `/senador/{codigo}/votacoes` esta
# DEPRECATED na especificacao e nao e usado):
# - aceita `dataInicio` e `dataFim` no formato AAAA-MM-DD, e SEM os dois a fonte devolve 400. O intervalo
#   vai ate 1 ano: 2025-01-01 a 2026-01-01 respondeu 200, a 2026-01-02 respondeu 400 ("Limite o periodo a 1
#   ano"), e 2024-01-01 a 2025-01-01 (366 dias) respondeu 200, entao o limite e de calendario.
# - o corpo e uma LISTA JSON (sem envelope), um item por votacao, com `votos` (lista) dentro. Janela sem
#   votacao (recesso) devolve `[]` com 200.
# - 128 votacoes em 2025, `codigoSessaoVotacao` distinto em todas. `votacaoSecreta` 'S' em 72 e 'N' em 56.
#   Em votacao secreta a lista `votos` traz so presenca ("Votou", "P-NRV"...), nunca o voto.
# - `siglaVotoParlamentar` em votacao nominal: Sim, Não, Abstenção, "Presidente (art. 51 RISF)" e as
#   ausencias/presencas P-NRV, AP, MIS, LS, LP, NCom, NA.
# ---------------------------------------------------------------------------------------------
RECURSO_VOTACOES_PREFIXO = "votacoes_"
COLUNAS_VOTACOES_ESPERADAS = frozenset({"codigoSessaoVotacao", "dataSessao", "votacaoSecreta", "votos"})
# Votar de verdade. O resto de `siglaVotoParlamentar` em votacao nominal e presenca ou ausencia (ver
# VOTO_SEM_VOTO) e nao entra em `voto`: ausencia nao e "como votou".
VOTOS_DO_SENADO = frozenset({"Sim", "Não", "Abstenção", "Presidente (art. 51 RISF)"})
# Presenca e ausencia que a fonte coloca no mesmo campo. Vocabulario FECHADO: sigla nova falha alto.
VOTO_SEM_VOTO = frozenset({"P-NRV", "AP", "MIS", "LS", "LP", "NCom", "NA"})
# Medido: o teto do intervalo e de um ano de calendario (ver o cabecalho).
def _um_ano_depois(dia):
    try:
        return dia.replace(year=dia.year + 1)
    except ValueError:    # 29 de fevereiro: o limite da fonte nesse caso nao foi medido, fica o conservador
        return dia.replace(year=dia.year + 1, day=28)


def recurso_votacoes(inicio, fim) -> str:
    return f"{RECURSO_VOTACOES_PREFIXO}{inicio:%Y%m%d}_{fim:%Y%m%d}"


def exigir_janela_de_votacao(inicio, fim) -> None:
    """Recusa janela invertida ou maior que 1 ano, que e o limite MEDIDO da fonte (400).

    Existe como funcao propria, e nao so dentro de `coletar_votacoes`, porque quem monta a unidade do
    backfill precisa da MESMA regra antes de a unidade existir: unidade que nao pode ser coletada
    gravaria linha `coleta` com `status='erro'` dizendo que a fonte caiu quando a fonte nunca foi
    chamada, e erro que nao e erro de fonte estraga o relatorio do `freshness`. Duas definicoes da
    regra divergiriam em silencio; esta e a unica.
    """
    if inicio > fim:
        raise ValueError(f"intervalo invertido: {inicio} depois de {fim}")
    if fim > _um_ano_depois(inicio):
        raise ValueError(f"intervalo de {inicio} a {fim} passa de 1 ano: a fonte recusa com 400")


def parse_votacoes(payload: bytes) -> pl.DataFrame:
    """Um registro por votacao; `votos` e `informeLegislativo` ficam como texto JSON (nada e descartado)."""
    itens = json.loads(payload)
    if not isinstance(itens, list):
        raise ValueError("envelope inesperado: a fonte devolve uma lista de votacoes")
    if not all(isinstance(i, dict) for i in itens):
        raise ValueError("envelope inesperado: item de votacao que nao e objeto")
    if not itens:
        # janela sem votacao (recesso): zero linhas, mas com as colunas, para a carga ler o Parquet
        return pl.DataFrame(schema={c: pl.String for c in sorted(COLUNAS_VOTACOES_ESPERADAS)})
    return pl.from_dicts([_plano(i) for i in itens], infer_schema_length=None).cast(pl.String)


def validar_votacoes(df: pl.DataFrame, *, minimo_linhas: int = 1) -> None:
    """Recusa corpo que nao e a lista de votacoes (JSON de erro, janela vazia, item sem as colunas da carga)."""
    if df.height < minimo_linhas:
        raise ValueError(f"lista de votacoes implausivel: {df.height} itens (minimo {minimo_linhas})")
    faltando = sorted(COLUNAS_VOTACOES_ESPERADAS - set(df.columns))
    if faltando:
        raise ValueError(f"corpo nao e a lista de votacoes: faltam colunas {faltando}")
    for campo in ("codigoSessaoVotacao", "dataSessao", "votacaoSecreta"):
        if df[campo].is_null().any():
            raise ValueError(f"votacao sem {campo}")
    repetidos = df.filter(pl.col("codigoSessaoVotacao").is_duplicated())["codigoSessaoVotacao"].unique().to_list()
    if repetidos:
        raise ValueError(f"lista de votacoes com codigoSessaoVotacao repetido: {sorted(repetidos)[:10]}")


def coletar_votacoes(conn, cliente: Cliente, inicio, fim, *, minimo_linhas: int = 1) -> int:
    """Baixa as votacoes de [inicio, fim] em `GET /votacao`, valida, grava o bruto e devolve o `coleta.id`.

    O piso padrao e 1: uma janela sem votacao (recesso, medido: `[]` com 200) e INDISTINGUIVEL de
    corpo vazio por defeito, e `coleta` com `ok` tem de significar copia valida. Quem coleta recesso
    de proposito passa `minimo_linhas=0`. O limite de 1 ano e da fonte e e conferido antes da rede.
    """
    exigir_janela_de_votacao(inicio, fim)
    url = f"{BASE}/votacao"
    df = parse_votacoes(cliente.obter(url, params={"dataInicio": inicio.isoformat(), "dataFim": fim.isoformat()}))
    validar_votacoes(df, minimo_linhas=minimo_linhas)
    return raw.gravar(conn, FONTE, recurso_votacoes(inicio, fim), url, df)


def exercicios_do_mandato(texto: str | None) -> list[dict]:
    """Janelas de exercicio de um mandato, do texto JSON de `Exercicios` no Parquet bruto.

    Medido em 2026-11-05 (suplente 6358): `{"Exercicio": [{CodigoExercicio, DataInicio, DataFim?,
    SiglaCausaAfastamento?, ...}]}`, em que `DataFim` ausente e a janela aberta. Exercicio sem
    `CodigoExercicio` ou `DataInicio` e corpo defeituoso.
    """
    if texto is None or not texto.strip():
        return []
    itens = _como_lista((json.loads(texto) or {}).get("Exercicio"))
    for item in itens:
        if not item.get("CodigoExercicio") or not item.get("DataInicio"):
            raise ValueError(f"exercicio sem CodigoExercicio ou DataInicio: {item}")
    return itens


# ---------------------------------------------------------------------------------------------
# Ruling 95: quem votou e nao esta mais em exercicio. Medido em 2026-11-05:
# `GET /senador/lista/legislatura/{n}` (200, JSON) traz `ListaParlamentarLegislatura.Parlamentares.Parlamentar[]`
# com `IdentificacaoParlamentar` e `Mandatos`: 245 senadores nas legislaturas 56 e 57 (codigos distintos),
# sempre com NomeCompletoParlamentar e SexoParlamentar, mas SEM UfParlamentar e, na 57, sem partido. A 57
# contem os 10 codigos que votaram em 2025 e nao estao na lista em exercicio (453, 5732, 5976, 5979, 6027,
# 6304, 6305, 6345, 6350, 6372); a 56 contem 7 deles.
# ---------------------------------------------------------------------------------------------
COLUNAS_LEGISLATURA_ESPERADAS = frozenset({"CodigoParlamentar", "NomeParlamentar", "NomeCompletoParlamentar",
                                           "SexoParlamentar"})
# 81 cadeiras, e a lista traz titulares e suplentes: 245 medidos nas legislaturas 56 e 57. 100 fica acima das
# cadeiras e bem abaixo do medido. Legislaturas anteriores nao foram medidas.
MINIMO_SENADORES_LEGISLATURA_PRODUCAO = 100


def recurso_senadores_legislatura(legislatura: int) -> str:
    return f"{RECURSO_LEGISLATURA_PREFIXO}{legislatura}"


def parse_lista_legislatura(payload: bytes) -> pl.DataFrame:
    """Um registro por senador: `IdentificacaoParlamentar` achatada, `Mandatos` como texto JSON."""
    itens = _como_lista(_desce(payload, "ListaParlamentarLegislatura", "Parlamentares", "Parlamentar"))
    for item in itens:
        if not isinstance(item, dict) or not isinstance(item.get("IdentificacaoParlamentar"), dict):
            raise ValueError("envelope inesperado: item sem IdentificacaoParlamentar")
    if not itens:
        return pl.DataFrame()
    registros = [
        _plano(item["IdentificacaoParlamentar"])
        | _plano({k: v for k, v in item.items() if k != "IdentificacaoParlamentar"})
        for item in itens
    ]
    return pl.from_dicts(registros, infer_schema_length=None).cast(pl.String)


def validar_senadores_legislatura(df: pl.DataFrame, *, minimo_linhas: int = MINIMO_SENADORES_LEGISLATURA_PRODUCAO) -> None:
    faltando = sorted(COLUNAS_LEGISLATURA_ESPERADAS - set(df.columns))
    if faltando:
        raise ValueError(f"corpo nao e a lista de senadores da legislatura: faltam colunas {faltando}")
    if df.height < minimo_linhas:
        raise ValueError(f"lista de senadores da legislatura implausivel: {df.height} linhas (minimo {minimo_linhas})")
    repetidos = df.filter(pl.col("CodigoParlamentar").is_duplicated())["CodigoParlamentar"].unique().to_list()
    if repetidos:
        raise ValueError(f"lista de senadores da legislatura com CodigoParlamentar repetido: {sorted(repetidos)[:10]}")


def coletar_senadores_legislatura(conn, cliente: Cliente, legislatura: int, *,
                                  minimo_linhas: int = MINIMO_SENADORES_LEGISLATURA_PRODUCAO) -> int:
    """Baixa `/senador/lista/legislatura/{n}` (quem teve mandato na legislatura, em exercicio ou nao).

    E o que cadastra o ex-senador que votou: `carregar_senado_senadores` aceita esta coleta e so cria
    pessoa para codigo que ainda nao tem identificador 'senado'.
    """
    if isinstance(legislatura, bool) or not isinstance(legislatura, int) or legislatura < 1:
        raise ValueError(f"legislatura invalida: {legislatura!r}")
    url = f"{BASE}/senador/lista/legislatura/{legislatura}"
    df = parse_lista_legislatura(cliente.obter(url))
    validar_senadores_legislatura(df, minimo_linhas=minimo_linhas)
    return raw.gravar(conn, FONTE, recurso_senadores_legislatura(legislatura), url, df)


# ---------------------------------------------------------------------------------------------
# Tarefa 13: filiacao partidaria, composicao de comissoes e a lideranca das duas casas.
#
# Medido em 2026-11-06:
# - `/senador/{codigo}/filiacoes` traz `FiliacaoParlamentar.Parlamentar.Filiacoes.Filiacao[]`, cada
#   item com `Partido` ({CodigoPartido, SiglaPartido, NomePartido}) e `DataFiliacao`, mais
#   `DataDesfiliacao` quando a filiacao terminou. A ordem vem DECRESCENTE por `DataFiliacao`, entao
#   quem quiser cronologia ordena (a view `vw_trocas_partido` o faz no banco).
# - 219 filiacoes nos 81 senadores em exercicio, nenhum com zero, nenhuma sem `SiglaPartido` nem sem
#   `DataFiliacao`, e 81 sem `DataDesfiliacao` (a filiacao de hoje).
# - O senador 5672 tem REPUBLICANOS, DEM, UNIÃO e REPUBLICANOS de novo: o RETORNO a um partido
#   anterior existe no dado real, e e por isso que `trocas` conta transicoes e nao partidos
#   distintos (Ruling 129). Com `distinct` ele responderia 2 em vez de 3. No recorte inteiro, 17 dos
#   81 voltaram a um partido anterior, e a definicao por `distinct` perderia 21 das 136 transicoes.
# - ZERO grupos de (partido, inicio) repetidos na MESMA fonte, nos 81: a chave unica da migracao 004
#   (pessoa_id, partido, inicio) nao colide com o dado real, e o Ruling 132 continua de pe.
# - `/senador/{codigo}/comissoes` traz
#   `MembroComissaoParlamentar.Parlamentar.MembroComissoes.Comissao[]`, com `IdentificacaoComissao`
#   ({CodigoComissao, SiglaComissao, NomeComissao, SiglaCasaComissao}), `DescricaoParticipacao` e
#   `DataInicio`; `DataFim` aparece em 56 dos 82 itens do senador 5672 (participacao em aberto nao
#   traz o campo). Nos 81 senadores: 7173 linhas, nenhum com zero, 5504 com `DataFim`, participacao
#   em 'Titular' (4663), 'Suplente' (2508) e 'Nato' (2), e casa 'SF' (4580) ou 'CN' (2593).
#   38 grupos repetem (senador, comissao, cargo, DataInicio) com `DataFim` diferente e 3 repetem a
#   quintupla INTEIRA: por isso `fim` entra na chave de `orgao_membro` (duas linhas, nenhuma
#   escolhida) e o upsert consolida a duplicata exata.
# - `/composicao/lideranca` e uma LISTA JSON sem envelope, 292 itens, e e a composicao de HOJE: so
#   `dataDesignacao`, nunca fim. `casa` e 'CD' em 219 itens, 'CN' em 37 e 'SF' em 36, ou seja o
#   Senado publica a lideranca de partido NA CAMARA, e e `formaTratamentoParlamentar` (nao a casa,
#   nem a presenca de `codigoDeputado`) que diz em qual sistema o parlamentar tem identificador:
#   medido, 27 dos 47 registros de senador tambem trazem `codigoDeputado`, que e um id antigo da
#   Camara e nao esta no cadastro de hoje.
# ---------------------------------------------------------------------------------------------
RECURSO_FILIACOES_PREFIXO = "filiacoes_"
RECURSO_COMISSOES_PREFIXO = "comissoes_"
RECURSO_LIDERANCAS = "liderancas"

COLUNAS_FILIACOES_ESPERADAS = frozenset({"CodigoParlamentar", "SiglaPartido", "DataFiliacao"})
COLUNAS_COMISSOES_ESPERADAS = frozenset({"CodigoParlamentar", "CodigoComissao", "NomeComissao",
                                         "SiglaCasaComissao", "DescricaoParticipacao", "DataInicio"})
COLUNAS_LIDERANCA_ESPERADAS = frozenset({"casa", "codigoParlamentar", "formaTratamentoParlamentar",
                                         "dataDesignacao", "descricaoTipoLideranca",
                                         "descricaoTipoUnidadeLideranca", "idTipoUnidadeLideranca"})
# Piso de plausibilidade: 292 registros medidos em 2026-11-06, de 18 unidades de lideranca. 150 fica
# bem abaixo do medido e ainda recusa captura truncada; a composicao e de HOJE e encolhe entre
# legislaturas, entao um piso perto de 292 recusaria recesso legitimo.
MINIMO_LIDERANCAS_PRODUCAO = 150
# Vocabulario FECHADO de quem a lideranca nomeia. Sigla nova falha alto, em vez de a carga escolher
# um sistema errado e pendurar a lideranca na pessoa de outra casa.
TRATAMENTO_PARA_SISTEMA = {"Deputado": "camara", "Deputada": "camara",
                           "Senador": "senado", "Senadora": "senado"}
# `casa` da lideranca, no vocabulario de `orgao.casa`. Tambem FECHADO.
CASA_DA_LIDERANCA = {"CD": "camara", "SF": "senado", "CN": "congresso"}


def _recurso_filiacoes(codigo: str) -> str:
    return f"{RECURSO_FILIACOES_PREFIXO}{codigo}"


def _recurso_comissoes(codigo: str) -> str:
    return f"{RECURSO_COMISSOES_PREFIXO}{codigo}"


def _linhas_do_parlamentar(parlamentar: dict, itens: list[dict], aninhado: str | None) -> list[dict]:
    """Uma linha por item, com o codigo e o nome do parlamentar repetidos e `aninhado` achatado.

    `CodigoParlamentar` e `NomeParlamentar` sao DERIVADOS (o corpo os traz uma vez, fora da lista), e
    sem eles a carga nao sabe de quem e a linha. O resto e copia: nenhum campo da fonte e descartado.
    """
    derivadas = {"CodigoParlamentar": parlamentar.get("Codigo"), "NomeParlamentar": parlamentar.get("Nome")}
    linhas = []
    for item in itens:
        interno = (item.get(aninhado) or {}) if aninhado else {}
        linhas.append({k: v for k, v in derivadas.items() if v is not None}
                      | _plano({k: v for k, v in item.items() if k != aninhado})
                      | _plano(interno))
    return linhas


def _quadro(linhas: list[dict], colunas) -> pl.DataFrame:
    """DataFrame de texto; sem linhas, um quadro VAZIO mas com as colunas, para a carga poder ler."""
    if not linhas:
        return pl.DataFrame(schema={c: pl.String for c in sorted(colunas)})
    return pl.from_dicts(linhas, infer_schema_length=None).cast(pl.String)


def parse_filiacoes(payload: bytes) -> pl.DataFrame:
    """Uma linha por filiacao partidaria, com o `Partido` achatado na propria linha."""
    parlamentar = _desce(payload, "FiliacaoParlamentar", "Parlamentar")
    itens = _como_lista((parlamentar.get("Filiacoes") or {}).get("Filiacao"))
    return _quadro(_linhas_do_parlamentar(parlamentar, itens, "Partido"), COLUNAS_FILIACOES_ESPERADAS)


def validar_filiacoes(df: pl.DataFrame, codigo: str, *, minimo_linhas: int = 1) -> None:
    """Recusa corpo de outro parlamentar, sem as colunas da carga, ou com filiacao sem data.

    O piso padrao e 1, pela mesma razao de `coletar_votacoes`: corpo vazio e INDISTINGUIVEL de
    captura truncada, e `coleta` com `ok` tem de significar copia valida. Medido em 2026-11-06, os
    81 senadores em exercicio tem ao menos uma filiacao (219 linhas no total), entao o piso de 1 nao
    recusa nenhum caso real conhecido. Quem coletar parlamentar antigo, de quem a fonte pode nao
    publicar filiacao nenhuma, passa `minimo_linhas=0` de proposito.
    """
    faltando = sorted(COLUNAS_FILIACOES_ESPERADAS - set(df.columns))
    if faltando:
        raise ValueError(f"corpo nao e a lista de filiacoes: faltam colunas {faltando}")
    if df.height < minimo_linhas:
        raise ValueError(f"lista de filiacoes implausivel: {df.height} linhas (minimo {minimo_linhas}, "
                         f"senador {codigo})")
    if df.height == 0:
        return
    if set(df["CodigoParlamentar"].to_list()) != {codigo}:
        raise ValueError(f"corpo de filiacoes nao e do senador {codigo}: "
                         f"{df['CodigoParlamentar'].unique().to_list()}")
    for campo in ("SiglaPartido", "DataFiliacao"):
        if df[campo].is_null().any() or (df[campo].str.strip_chars() == "").any():
            raise ValueError(f"filiacao sem {campo} (senador {codigo})")


def coletar_filiacoes(conn, cliente: Cliente, codigo: str, *, minimo_linhas: int = 1) -> int:
    """Baixa as filiacoes partidarias de um senador, valida, grava o bruto e devolve o `coleta.id`."""
    url = f"{BASE}/senador/{codigo}/filiacoes"
    df = parse_filiacoes(cliente.obter(url))
    validar_filiacoes(df, codigo, minimo_linhas=minimo_linhas)
    return raw.gravar(conn, FONTE, _recurso_filiacoes(codigo), url, df)


def parse_comissoes(payload: bytes) -> pl.DataFrame:
    """Uma linha por participacao em comissao, com `IdentificacaoComissao` achatada na linha."""
    parlamentar = _desce(payload, "MembroComissaoParlamentar", "Parlamentar")
    itens = _como_lista((parlamentar.get("MembroComissoes") or {}).get("Comissao"))
    return _quadro(_linhas_do_parlamentar(parlamentar, itens, "IdentificacaoComissao"),
                   COLUNAS_COMISSOES_ESPERADAS)


def validar_comissoes(df: pl.DataFrame, codigo: str, *, minimo_linhas: int = 1) -> None:
    """Recusa corpo de outro parlamentar, sem as colunas da carga, ou com participacao sem cargo/inicio.

    Piso padrao 1, pela mesma razao de `validar_filiacoes`: medido em 2026-11-06, os 81 senadores em
    exercicio tem ao menos uma participacao (7173 linhas no total, de 'Titular', 'Suplente' e 'Nato').
    """
    faltando = sorted(COLUNAS_COMISSOES_ESPERADAS - set(df.columns))
    if faltando:
        raise ValueError(f"corpo nao e a lista de comissoes: faltam colunas {faltando}")
    if df.height < minimo_linhas:
        raise ValueError(f"lista de comissoes implausivel: {df.height} linhas (minimo {minimo_linhas}, "
                         f"senador {codigo})")
    if df.height == 0:
        return
    if set(df["CodigoParlamentar"].to_list()) != {codigo}:
        raise ValueError(f"corpo de comissoes nao e do senador {codigo}: "
                         f"{df['CodigoParlamentar'].unique().to_list()}")
    for campo in ("CodigoComissao", "NomeComissao", "DescricaoParticipacao", "DataInicio"):
        if df[campo].is_null().any() or (df[campo].str.strip_chars() == "").any():
            raise ValueError(f"participacao em comissao sem {campo} (senador {codigo})")


def coletar_comissoes(conn, cliente: Cliente, codigo: str, *, minimo_linhas: int = 1) -> int:
    """Baixa as comissoes de um senador, valida, grava o bruto e devolve o `coleta.id`."""
    url = f"{BASE}/senador/{codigo}/comissoes"
    df = parse_comissoes(cliente.obter(url))
    validar_comissoes(df, codigo, minimo_linhas=minimo_linhas)
    return raw.gravar(conn, FONTE, _recurso_comissoes(codigo), url, df)


def parse_liderancas(payload: bytes) -> pl.DataFrame:
    """Uma linha por designacao de lideranca; `observacoes` (lista) fica como texto JSON."""
    itens = json.loads(payload)
    if not isinstance(itens, list):
        raise ValueError("envelope inesperado: /composicao/lideranca devolve uma lista")
    if not all(isinstance(i, dict) for i in itens):
        raise ValueError("envelope inesperado: item de lideranca que nao e objeto")
    return _quadro([_plano(i) for i in itens], COLUNAS_LIDERANCA_ESPERADAS)


def validar_liderancas(df: pl.DataFrame, *, minimo_linhas: int = MINIMO_LIDERANCAS_PRODUCAO) -> None:
    """Recusa corpo que nao e a composicao de lideranca, e vocabulario novo de casa ou tratamento.

    Os dois vocabularios sao FECHADOS aqui, na coleta, e nao na carga: e a carga que escolhe em qual
    sistema procurar a pessoa, e uma sigla nova que chegasse a ela penduraria a lideranca na pessoa
    de outra casa, em silencio. Falhar na coleta deixa o motivo gravado e o nucleo intacto.
    """
    if df.height < minimo_linhas:
        raise ValueError(f"composicao de lideranca implausivel: {df.height} itens (minimo {minimo_linhas})")
    faltando = sorted(COLUNAS_LIDERANCA_ESPERADAS - set(df.columns))
    if faltando:
        raise ValueError(f"corpo nao e a composicao de lideranca: faltam colunas {faltando}")
    for campo in ("casa", "codigoParlamentar", "formaTratamentoParlamentar", "dataDesignacao",
                  "descricaoTipoLideranca", "descricaoTipoUnidadeLideranca", "idTipoUnidadeLideranca"):
        if df[campo].is_null().any() or (df[campo].str.strip_chars() == "").any():
            raise ValueError(f"lideranca sem {campo}")
    for coluna, vocabulario, o_que in (("casa", CASA_DA_LIDERANCA, "casa"),
                                       ("formaTratamentoParlamentar", TRATAMENTO_PARA_SISTEMA, "tratamento")):
        fora = sorted(set(df[coluna].to_list()) - set(vocabulario))
        if fora:
            raise ValueError(f"lideranca com {o_que} fora do vocabulario conhecido: {fora} "
                             f"(conhecidos: {sorted(vocabulario)})")


def coletar_liderancas(conn, cliente: Cliente, *, minimo_linhas: int = MINIMO_LIDERANCAS_PRODUCAO) -> int:
    """Baixa `/composicao/lideranca` (a composicao de HOJE das duas casas), valida e grava o bruto."""
    url = f"{BASE}/composicao/lideranca"
    df = parse_liderancas(cliente.obter(url))
    validar_liderancas(df, minimo_linhas=minimo_linhas)
    return raw.gravar(conn, FONTE, RECURSO_LIDERANCAS, url, df)
