"""Resolucao de identidade entre sistemas que nao compartilham chave.

Camara e Senado nao expoem CPF; o TSE expoe. Ligar um parlamentar as decisoes, sancoes e gastos
que falam dele passa, portanto, por casamento probabilistico de nome, e um falso positivo nao
produz relatorio de bug: atribui condenacao criminal, conta julgada irregular ou gasto publico a
outro ser humano, em site publico. Homonimo e comum na politica brasileira.

Consequencia de projeto: o modulo erra para o lado da fila humana, nunca para o lado do aceite.
Todo aceite automatico exige data de nascimento confirmada nos dois lados, e qualquer ambiguidade
rebaixa o par para revisao. Numeros medidos em 2026-11-04 (648 deputados da legislatura 57 contra
15.606 candidatos a deputado federal de 2026): 77,6% de aceite automatico, todos com data igual,
8,8% na fila, 13,6% sem candidato no bloqueio.

Logica pura: sem banco e sem rede. A persistencia (e a tabela que guarda a decisao humana) e da
Task 8; `chave_par` e `casar(..., decididos_por_humano=...)` existem para que ela possa cumprir a
regra de que decisao humana nunca e sobrescrita.
"""
import unicodedata
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from enum import Enum

from rapidfuzz.distance import JaroWinkler

ACEITE_MINIMO = 0.95
REJEICAO_ABAIXO = 0.70
# Peso do bonus de data igual: achata o score do nome em 0,75 e soma 0,25. Um nome fraco nao sobe
# ao aceite so pela data: com data igual, o nome ainda precisa de 0,9334 para cruzar 0,95.
PESO_NOME = 0.75
BONUS_DATA = 0.25


class Decisao(Enum):
    ACEITE = "aceite"
    FILA = "fila"
    REJEICAO = "rejeicao"


@dataclass(frozen=True)
class Registro:
    sistema: str
    id_externo: str
    nome: str
    nascimento: date | None
    cpf_hash: bytes | None = None


def normalizar(nome: str) -> str:
    """NFKD, sem acento, maiusculo, tudo que nao e letra ou espaco vira espaco, espacos colapsados."""
    decomposto = unicodedata.normalize("NFKD", nome)
    sem_acento = "".join(c for c in decomposto if not unicodedata.combining(c))
    letras = (c if c.isalpha() or c.isspace() else " " for c in sem_acento.upper())
    return " ".join("".join(letras).split())


def pontuar(nome_a: str, nome_b: str, nasc_a: date | None, nasc_b: date | None) -> float:
    """Similaridade dos nomes normalizados, elevada quando as datas sao exatamente iguais.

    Formula fechada de proposito: so nome e data. Uma versao anterior somava cinco sinais com peso,
    e a medicao mostrou que nome mais data ja separa os casos. UF e partido ficam disponiveis como
    criterio de desempate mostrado ao revisor HUMANO, nunca no score automatico.

    Duas datas ausentes nao sao "exatamente iguais": `None == None` e True em Python, e cair nessa
    armadilha daria bonus a dois desconhecidos.
    """
    score = JaroWinkler.similarity(normalizar(nome_a), normalizar(nome_b))
    if nasc_a is not None and nasc_b is not None and nasc_a == nasc_b:
        score = min(1.0, score * PESO_NOME + BONUS_DATA)
    return score


def decidir(score: float) -> Decisao:
    if score >= ACEITE_MINIMO:
        return Decisao.ACEITE
    if score < REJEICAO_ABAIXO:
        return Decisao.REJEICAO
    return Decisao.FILA


def chaves_bloqueio(nome: str, nascimento: date | None) -> list[tuple]:
    """Chaves pelas quais dois registros podem ser comparados: data exata e (primeiro, ultimo, ano).

    O ano e replicado em menos um, zero e mais um porque as duas fontes divergem em ano por erro de
    digitacao. O ano dentro da chave de token e obrigatorio: sem ele, a medicao produziu o par falso
    real `JOAO ALBERTO FRAGA SILVA` contra `JOAO ANTONIO DA SILVA`.

    Sem data nao ha chave: nome de um token (`TIRIRICA`) ou nome vazio tambem nao geram chave de
    token. Esses registros nao desaparecem; `casar` os leva a fila.
    """
    if nascimento is None:
        return []
    chaves: list[tuple] = [("nasc", nascimento)]
    tokens = normalizar(nome).split()
    if len(tokens) >= 2:
        chaves += [
            ("tok", tokens[0], tokens[-1], nascimento.year + desvio) for desvio in (-1, 0, 1)
        ]
    return chaves


@dataclass(frozen=True)
class Par:
    registro: Registro
    candidato: Registro
    score: float
    decisao: Decisao
    motivo: str


def chave_par(registro: Registro, candidato: Registro) -> tuple[str, str, str, str]:
    """Identidade estavel de um par entre rodadas.

    E a chave pela qual a Task 8 guarda a decisao humana: o algoritmo nao conhece o veredito, so
    reconhece que aquele par ja foi decidido e sai da frente.
    """
    return (registro.sistema, registro.id_externo, candidato.sistema, candidato.id_externo)


def _data_confirmada(registro: Registro, candidato: Registro) -> bool:
    return (
        registro.nascimento is not None
        and candidato.nascimento is not None
        and registro.nascimento == candidato.nascimento
    )


def _motivo_data(registro: Registro, candidato: Registro) -> str:
    if registro.nascimento is None:
        return "registro sem data de nascimento"
    if candidato.nascimento is None:
        return "candidato sem data de nascimento"
    return f"data de nascimento divergente: {registro.nascimento} contra {candidato.nascimento}"


def _indexar(candidatos: list[Registro]) -> tuple[dict, dict]:
    """Indice de bloqueio: por chave exata e a projecao (primeiro, ultimo) sem o ano.

    A projecao serve somente aos registros sem data, que nao tem chave propria e que portanto
    nunca chegam ao aceite; existe para que eles aparecam na fila em vez de desaparecer.
    """
    por_chave: dict[tuple, list[Registro]] = {}
    sem_ano: dict[tuple, list[Registro]] = {}
    for candidato in candidatos:
        chaves = chaves_bloqueio(candidato.nome, candidato.nascimento)
        for chave in chaves:
            por_chave.setdefault(chave, []).append(candidato)
            if chave[0] == "tok" and chave[3] == candidato.nascimento.year:
                sem_ano.setdefault((chave[1], chave[2]), []).append(candidato)
    return por_chave, sem_ano


def _candidatos_de(registro: Registro, indice: tuple[dict, dict]) -> list[Registro]:
    por_chave, sem_ano = indice
    if registro.nascimento is None:
        tokens = normalizar(registro.nome).split()
        return list(sem_ano.get((tokens[0], tokens[-1]), [])) if len(tokens) >= 2 else []
    achados: dict[tuple[str, str], Registro] = {}
    for chave in chaves_bloqueio(registro.nome, registro.nascimento):
        for candidato in por_chave.get(chave, ()):
            achados[(candidato.sistema, candidato.id_externo)] = candidato
    return list(achados.values())


def casar(
    registros: list[Registro],
    candidatos: list[Registro],
    *,
    decididos_por_humano: Collection[tuple] = (),
) -> list[Par]:
    """Um Par por registro, com o melhor candidato do bloqueio, ou nenhum se o bloqueio nao achou.

    Medido: 13,6% dos deputados nao tem candidato algum: nao disputaram o cargo naquele ano. Par
    ausente e resposta correta, e inventar um seria o erro caro.

    Tres guardas rebaixam um aceite para a fila, porque errar aqui precisa ser alto, nao silencioso:
    data nao confirmada nos dois lados, mais de um candidato no limiar de aceite, e registro que ja
    tem decisao humana em outro candidato. Nenhuma delas mexe no score, so na decisao: o revisor ve
    o numero cheio.

    `decididos_por_humano` recebe chaves de `chave_par`. Esses pares ficam fora do resultado, logo
    nenhuma rodada posterior produz linha capaz de sobrescrever a decisao humana.
    """
    indice = _indexar(candidatos)
    decididos = set(decididos_por_humano)
    pares: list[Par] = []
    for registro in registros:
        achados = _candidatos_de(registro, indice)
        ja_decidido = any(chave_par(registro, c) in decididos for c in achados)
        achados = [c for c in achados if chave_par(registro, c) not in decididos]
        if not achados:
            continue
        # desempate estavel: maior score, depois id, para a mesma entrada dar sempre a mesma saida
        avaliados = sorted(
            ((pontuar(registro.nome, c.nome, registro.nascimento, c.nascimento), c) for c in achados),
            key=lambda par: (-par[0], par[1].sistema, par[1].id_externo),
        )
        score, melhor = avaliados[0]
        decisao = decidir(score)
        motivos = [f"score {score:.4f}", f"{len(achados)} candidato(s) no bloqueio"]
        if decisao is Decisao.ACEITE:
            aceitaveis = [c for s, c in avaliados if s >= ACEITE_MINIMO and _data_confirmada(registro, c)]
            if not _data_confirmada(registro, melhor):
                decisao = Decisao.FILA
                motivos.append(_motivo_data(registro, melhor))
            elif len(aceitaveis) > 1:
                decisao = Decisao.FILA
                motivos.append(f"ambiguidade: {len(aceitaveis)} candidatos no limiar de aceite")
            elif ja_decidido:
                decisao = Decisao.FILA
                motivos.append("decisao humana registrada para outro candidato deste registro")
        pares.append(Par(registro, melhor, score, decisao, f"{decisao.value}; " + "; ".join(motivos)))
    return pares


@dataclass(frozen=True)
class ParCpf:
    registro: Registro
    pessoa_chave: str


def casar_por_cpf(registros: list[Registro]) -> list[ParCpf]:
    """Agrupa por `cpf_hash` identico: o grupo recebe a mesma `pessoa_chave`.

    Sem `cpf_hash` nao ha prova de identidade, entao cada registro fica sozinho em seu grupo: dois
    homonimos sem CPF nunca viram uma pessoa.
    """
    return [
        ParCpf(
            registro,
            f"cpf:{registro.cpf_hash.hex()}"
            if registro.cpf_hash is not None
            else f"reg:{registro.sistema}:{registro.id_externo}",
        )
        for registro in registros
    ]


@dataclass(frozen=True)
class Metricas:
    precisao: float
    revocacao: float


def avaliar(ouro: list[tuple[Registro, Registro, bool]]) -> Metricas:
    """Precisao e revocacao do aceite automatico sobre pares verificados a mao.

    Roda o `casar` de verdade, um par por chamada, em vez de reimplementar a decisao: assim a
    medida inclui o bloqueio e as guardas, ou seja, mede o que o site vai publicar. Um par
    verdadeiro que o bloqueio nem encontra conta como perda, e nao como acerto.
    """
    vp = fp = fn = 0
    for registro, candidato, correto in ouro:
        pares = casar([registro], [candidato])
        aceito = bool(pares) and pares[0].decisao is Decisao.ACEITE
        if aceito and correto:
            vp += 1
        elif aceito:
            fp += 1
        elif correto:
            fn += 1
    # denominador zero: nada foi aceito errado, nada verdadeiro havia para achar
    return Metricas(vp / (vp + fp) if vp + fp else 1.0, vp / (vp + fn) if vp + fn else 1.0)
