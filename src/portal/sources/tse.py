"""Fonte TSE, dados abertos: candidatos por eleicao (um zip por ano).

E a unica fonte que publica CPF (Camara e Senado nao), entao e o pivo que liga o parlamentar a
decisoes, sancoes e gastos. O CPF inteiro NUNCA sai deste modulo: `parse_candidatos` troca a coluna
por `CPF_HASH` e `CPF_4`, de modo que nem a camada bruta em Parquet o guarda.

`CPF_HASH` e HMAC-SHA256(pepper, 11 digitos), nao sha256 puro: o espaco de CPF validos e da ordem de
10^9, entao um sha256 sem segredo e revertido por forca bruta em minutos a partir de um dump do
banco. O pepper vem de `Settings().cpf_pepper` (variavel PORTAL_CPF_PEPPER), nunca e commitado nem
gravado no banco.

ATENCAO, ROTACAO: como o CPF inteiro nao existe em nenhuma camada local (nem no Parquet bruto), o
pepper NAO pode ser rotacionado sem rebaixar todas as eras do TSE. Perder o pepper inutiliza todo
cruzamento por CPF ja gravado. E o preco de nao guardar o CPF; guarde o pepper em cofre.

Formato (medido em 2026-11-04): o zip tem um CSV por UF (`consulta_cand_{ano}_{UF}.csv`), mais
`leiame.pdf` e `consulta_cand_{ano}_BRASIL.csv`, que e a uniao exata dos CSV por UF (21017 linhas
iguais as 21017 do resto em 2026) e dobraria toda contagem se lido junto. Encoding latin-1,
separador ';'. O CDN responde o zip como application/zip.
"""
import hashlib
import hmac
import io
import logging
import zipfile

import polars as pl

from portal import raw
from portal.config import Settings
from portal.http import Cliente

logger = logging.getLogger(__name__)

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
# eleicoes (2026 tem 28% menos linhas que 2022), mas rejeita corpo truncado.
MINIMO_LINHAS_GERAL = 15_000
MINIMO_LINHAS_MUNICIPAL = 350_000
ANO_MAIS_ANTIGO_MEDIDO = 2010
# A partir de 1990 so ha eleicao em ano par (1989 foi a ultima em ano impar); o dado vai de 1933.
ANO_PRIMEIRO_DADO = 1933
ANO_CICLO_PAR = 1990
# 1982 (eleicoes gerais e municipais no mesmo dia) tambem NAO tem piso: o arquivo nunca foi medido, e um
# numero chutado faria uma era legitima ser recusada. Quando alguem coletar e medir 1982, vira piso.


def minimo_linhas_producao(ano: int) -> int | None:
    """Piso de plausibilidade do ano, ou None quando nao ha piso medido.

    Medido a partir de 2010: geral (ano % 4 == 2) ou municipal (ano % 4 == 0). Anos anteriores nao
    tem piso, 1982 inclusive (devolve None; a coleta registra validacao parcial).
    Levanta ValueError so para ano sem eleicao: anterior a 1933 ou impar desde 1990.
    """
    if ano < ANO_PRIMEIRO_DADO or (ano >= ANO_CICLO_PAR and ano % 2 != 0):
        raise ValueError(f"ano {ano} sem eleicao: dados de {ANO_PRIMEIRO_DADO} em diante, ano par desde {ANO_CICLO_PAR}")
    if ano < ANO_MAIS_ANTIGO_MEDIDO:
        return None
    return MINIMO_LINHAS_MUNICIPAL if ano % 4 == 0 else MINIMO_LINHAS_GERAL


def proteger_cpf(df: pl.DataFrame, pepper: str | None = None) -> pl.DataFrame:
    """Troca `NR_CPF_CANDIDATO` por `CPF_HASH` (HMAC-SHA256 hex dos 11 digitos) e `CPF_4`.

    Sentinela, vazio ou valor que nao tenha 11 digitos vira NULL nas duas colunas. Sem pepper
    (argumento ou PORTAL_CPF_PEPPER) levanta RuntimeError: nunca grava hash sem protecao.
    """
    chave = (Settings().cpf_pepper if pepper is None else pepper).encode()
    if not chave:
        raise RuntimeError("PORTAL_CPF_PEPPER nao definido: recusa gerar cpf_hash sem pepper")
    digitos = pl.col("NR_CPF_CANDIDATO").str.replace_all(r"\D", "")
    valido = digitos.str.len_chars() == 11
    return df.with_columns(
        CPF_HASH=pl.when(valido).then(
            digitos.map_elements(
                lambda c: hmac.new(chave, c.encode(), hashlib.sha256).hexdigest(), return_dtype=pl.String
            )
        ),
        CPF_4=pl.when(valido).then(digitos.str.slice(7, 4)),
    ).drop("NR_CPF_CANDIDATO")


COLUNA_CPF = "NR_CPF_CANDIDATO"


def _ler_csv(z: zipfile.ZipFile, nome: str) -> pl.DataFrame:
    return pl.read_csv(
        z.read(nome), separator=";", encoding="latin-1", infer_schema_length=0,
        # medido: o TSE publica linhas com mais campos que o cabecalho
        truncate_ragged_lines=True,
    )


# Quantos CSV por UF cada tipo de ano traz, medido no formato que a fonte publica. Ano GERAL: 27 UF
# mais ZZ (exterior), mais o agregado BRASIL fora desta conta, ou seja 29 arquivos no zip. Ano
# MUNICIPAL: 26, porque o DF NAO TEM MUNICIPIOS e nao entra, e nao ha exterior em eleicao municipal,
# mais o agregado, ou seja 28 no zip. A armadilha e justamente essa assimetria: quem espera 27 em
# ano municipal rejeita corpo bom, e quem espera 26 em ano geral aceita corpo truncado.
CSVS_POR_UF_GERAL = 28
CSVS_POR_UF_MUNICIPAL = 26


def csvs_por_uf_esperados(ano: int) -> int:
    """Quantos CSV por UF o zip deste ano deve trazer, sem contar o agregado BRASIL."""
    minimo_linhas_producao(ano)   # recusa ano sem eleicao com a mesma mensagem do resto do modulo
    return CSVS_POR_UF_MUNICIPAL if ano % 4 == 0 else CSVS_POR_UF_GERAL


def parse_candidatos(zip_bytes: bytes, ano: int | None = None) -> pl.DataFrame:
    """Concatena os CSV por UF do zip (ignora o PDF), tudo como texto.

    O agregado `consulta_cand_{ano}_BRASIL.csv` e a uniao EXATA dos CSV por UF, entao ele e usado
    SO como alternativa, nunca junto: ler os dois contaria cada candidatura duas vezes (foi assim
    que 21017 candidaturas de 2026 foram afirmadas como 42034). Zip que traga so o agregado e corpo
    completo e passa pelo agregado; zip sem nenhum csv levanta.

    `ano` faz a conferencia da CONTAGEM de arquivos por UF, e sem ele a preferencia pelos csv por UF
    pode descartar o agregado completo. O caso: zip MISTO, com alguns csv por UF mais o BRASIL
    inteiro. `por_uf` ganhava, as UF que faltavam sumiam, e em ano SEM PISO DE LINHAS a validacao nao
    olha a altura (medido: `validar_candidatos(5 linhas, 1998)` devolve 'parcial' sem reclamar,
    contra `ValueError` em 2026). Como `ANO_MAIS_ANTIGO_MEDIDO` e 2010, DEZ das 19 eras nao tem piso,
    e o resultado seria 1998 entrando como copia valida com uma fracao do dado, com o mesmo rotulo
    'parcial' do 1998 completo. Com a contagem conferida, o agregado completo ganha do conjunto por
    UF incompleto.

    PONTO CEGO DECLARADO, e ele continua sendo a divida do piso que o brief declarou: zip com
    conjunto por UF incompleto e SEM o agregado, em ano sem piso, ainda entra como 'parcial'. Nao ha
    de onde tirar o dado que falta, e inventar piso de linhas para os dez anos nao medidos faria uma
    era legitima ser recusada por um numero chutado.

    A conferencia da coluna de CPF mora AQUI, e nao em `proteger_cpf`, porque e aqui que ela tem
    como falar do corpo: sem ela, um corpo sem `NR_CPF_CANDIDATO` morria com o `ColumnNotFoundError`
    do polars, que nao diz qual arquivo era nem qual coluna o arquivo devia ter, e morria ANTES de
    `validar_candidatos` poder dar a mensagem do corpo errado. Nao sintetizar a coluna como nula e
    deliberado: `CPF_HASH` esta em `COLUNAS_ESPERADAS`, entao uma coluna nula fabricada aqui faria
    `validar_candidatos` aprovar como 'ok' um corpo em que a coluna que liga o parlamentar ao TSE nem
    existe. CPF ausente por SUPRESSAO da fonte e outra coisa, e continua sendo nulo linha por linha
    (medido: 2024 suprime 100% das 463914 linhas e 1994 nao tem nenhum CPF de 11 digitos nas 12035).
    """
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        csvs = [n for n in sorted(z.namelist()) if n.lower().endswith(".csv")]
        por_uf = [n for n in csvs if not n.lower().endswith("_brasil.csv")]
        agregado = [n for n in csvs if n.lower().endswith("_brasil.csv")]
        usados = por_uf or csvs
        if ano is not None and por_uf and agregado and len(por_uf) < csvs_por_uf_esperados(ano):
            # zip misto com conjunto por UF incompleto: o agregado e a uniao EXATA do conjunto
            # completo, entao ele tem o que falta e as outras UF nao somem em silencio
            logger.warning(
                "zip do TSE %s traz %d csv por UF (esperado %d) mais o agregado: usando o AGREGADO, "
                "porque o conjunto por UF esta incompleto e sumiria com %d UF. Por UF: %s",
                ano, len(por_uf), csvs_por_uf_esperados(ano), csvs_por_uf_esperados(ano) - len(por_uf),
                por_uf[:5])
            usados = agregado
        if not usados:
            raise ValueError("zip do TSE sem nenhum csv")
        quadros = [_ler_csv(z, nome) for nome in usados]
    # concatenacao VERTICAL estrita, de proposito: dois csv do mesmo ano com layout diferente tem de
    # levantar, e nao virar coluna nula por alinhamento diagonal. O layout muda entre ANOS (50 colunas
    # em 1994, 63 em 1998, 64 em 2006, medido), nunca entre UF do mesmo ano.
    df = pl.concat(quadros)
    if COLUNA_CPF not in df.columns:
        raise ValueError(
            f"corpo nao e o arquivo de candidatos do TSE: falta a coluna {COLUNA_CPF} nos "
            f"{len(usados)} csv lidos ({usados[0]}...)")
    return proteger_cpf(df)


def validar_candidatos(df: pl.DataFrame, ano: int, *, minimo_linhas: int | None = None) -> str:
    """Recusa corpo que nao e o arquivo de candidatos do ano pedido (outro ano, outro layout, truncado).

    Roda ANTES de `raw.gravar`: uma linha `ok` em `coleta` tem de significar copia valida da fonte.
    Devolve o status da coleta: 'ok' quando o piso de linhas foi aplicado, 'parcial' quando o ano
    nao tem piso medido e so as colunas e o ANO_ELEICAO foram conferidos.
    """
    minimo = minimo_linhas_producao(ano) if minimo_linhas is None else minimo_linhas
    faltando = sorted(COLUNAS_ESPERADAS - set(df.columns))
    if faltando:
        raise ValueError(f"corpo nao e o arquivo de candidatos do TSE: faltam colunas {faltando}")
    anos = set(df["ANO_ELEICAO"].unique().to_list())
    if anos != {str(ano)}:
        raise ValueError(f"arquivo pedido para {ano} traz ANO_ELEICAO {sorted(anos, key=str)}")
    if minimo is None:
        return "parcial"
    if df.height < minimo:
        raise ValueError(f"candidatos do TSE {ano} implausivel: {df.height} linhas (minimo {minimo})")
    return "ok"


def coletar_candidatos(conn, cliente: Cliente, ano: int, *, minimo_linhas: int | None = None) -> int:
    """Baixa o zip do ano, valida, grava o Parquet bruto (sem CPF) e devolve o `coleta.id`.

    O status da coleta e 'parcial' para ano sem piso de linhas medido (validacao mais fraca).
    """
    minimo_linhas_producao(ano)   # recusa ano sem eleicao antes de baixar
    url = URL_CAND.format(ano=ano)
    df = parse_candidatos(cliente.obter(url, tipo_esperado=TIPO_ZIP), ano)
    status = validar_candidatos(df, ano, minimo_linhas=minimo_linhas)
    return raw.gravar(conn, FONTE, f"consulta_cand_{ano}", url, df, status=status)
