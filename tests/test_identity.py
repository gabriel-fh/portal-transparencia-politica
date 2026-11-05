"""Resolucao de identidade: a tarefa de maior risco do projeto.

Um falso positivo aqui nao gera relatorio de bug: atribui condenacao, conta julgada irregular ou
gasto publico a outro ser humano, em site publico. Por isso os testes cobram o lado conservador
(fila em vez de aceite) com mais forca do que o lado permissivo.
"""
import csv
from datetime import date
from pathlib import Path

import pytest

from portal import identity
from portal.identity import Registro

ARQUIVO_OURO = Path(__file__).resolve().parent / "fixtures" / "ouro_identidade.csv"


def _data(valor: str) -> date | None:
    """Converte a data do conjunto de ouro; vazio e None, lixo levanta erro (nunca vira None calado)."""
    valor = valor.strip()
    return date.fromisoformat(valor) if valor else None


def _booleano(valor: str) -> bool:
    """So aceita `true` e `false`.

    Um rotulo escrito errado nao pode virar False em silencio: isso falsearia a precisao medida.
    """
    valor = valor.strip()
    if valor not in ("true", "false"):
        raise ValueError(f"coluna `correto` deve ser true ou false, recebido {valor!r}")
    return valor == "true"


@pytest.fixture
def ouro() -> list[tuple[Registro, Registro, bool]]:
    """Pares verificados a mao: (registro da Camara, candidato do TSE, sao a mesma pessoa).

    Origem dos dados, ambos de 2026-11-04: `deputados.csv` da Camara e `consulta_cand_2026` do TSE.
    `nome_camara` traz o `nomeCivil`, nao o nome parlamentar, porque e o nome civil que corresponde
    ao `NM_CANDIDATO` do TSE (medido: casar pelo nome parlamentar derruba o aceite de 504 para 44).

    O rotulo `correto` NAO saiu do algoritmo sob teste. Veio da UF de nascimento nas duas fontes e
    do nome de urna do TSE contra o nome parlamentar da Camara, campos que `pontuar` nunca le, mais
    revisao de cada linha. Par que nao deu para verificar ficou fora.

    Sem coluna de CPF, por decisao de projeto: o repositorio sera publico e o historico vai com ele.
    """
    with ARQUIVO_OURO.open(encoding="utf-8", newline="") as f:
        linhas = list(csv.DictReader(f))
    return [
        (
            Registro("camara", f"c{i}", linha["nome_camara"], _data(linha["nasc_camara"])),
            Registro("tse", f"t{i}", linha["nome_tse"], _data(linha["nasc_tse"])),
            _booleano(linha["correto"]),
        )
        for i, linha in enumerate(linhas, start=1)
    ]


def test_normalizar_remove_acento_e_pontuacao():
    assert identity.normalizar("José da Silva-Júnior") == "JOSE DA SILVA JUNIOR"
    assert identity.normalizar("  Ana   Maria  ") == "ANA MARIA"


def test_data_exata_eleva_o_score():
    """DESVIO do roteiro da tarefa, explicado.

    O roteiro pedia `com > sem and com == 1.0` com os dois nomes iguais a "ALAN RICK MIRANDA".
    Nenhuma implementacao satisfaz isso: nome identico ja vale 1,0 antes de qualquer bonus, entao
    `sem` tambem e 1,0 e nada pode ser maior. E nao e o teto que atrapalha, porque `com == 1.0`
    exige similaridade 1,0, ou seja nomes identicos. As duas afirmacoes continuam aqui, cada uma
    sobre o dado em que pode valer: o teto com nome identico, o ganho com nome divergente. A
    formula crua (sem penalidade quando as datas diferem) foi conferida contra os dados reais:
    as duas leituras possiveis dao os mesmos 504 aceites nos 648 deputados da legislatura 57.
    """
    nasc = date(1976, 10, 23)
    assert identity.pontuar("ALAN RICK MIRANDA", "ALAN RICK MIRANDA", nasc, nasc) == 1.0
    # par verdadeiro real do conjunto de ouro: sobrenome a mais no cadastro do TSE
    a, b = "MOSES HAENDEL MELO RODRIGUES", "MOSES HAENDEL MELO SPINDOLA RODRIGUES"
    sem = identity.pontuar(a, b, nasc, date(1980, 1, 1))
    com = identity.pontuar(a, b, nasc, nasc)
    assert com > sem
    # numeros medidos: prende os pesos da formula, nao so a direcao do efeito
    assert round(sem, 4) == 0.9228 and round(com, 4) == 0.9421


def test_homonimo_comum_nao_atinge_aceite():
    # medido: par falso real gerado por bloqueio sem o ano
    s = identity.pontuar("JOAO ALBERTO FRAGA SILVA", "JOAO ANTONIO DA SILVA", None, None)
    assert identity.decidir(s) is not identity.Decisao.ACEITE


def test_limiares():
    assert identity.decidir(0.95) is identity.Decisao.ACEITE
    assert identity.decidir(0.94) is identity.Decisao.FILA
    assert identity.decidir(0.70) is identity.Decisao.FILA
    assert identity.decidir(0.69) is identity.Decisao.REJEICAO


def test_bloqueio_usa_data_exata_e_tokens_com_ano_mais_menos_um():
    ks = identity.chaves_bloqueio("ALAN RICK MIRANDA", date(1976, 10, 23))
    assert ("nasc", date(1976, 10, 23)) in ks
    assert ("tok", "ALAN", "MIRANDA", 1975) in ks
    assert ("tok", "ALAN", "MIRANDA", 1976) in ks
    assert ("tok", "ALAN", "MIRANDA", 1977) in ks


def test_nome_de_um_token_vai_para_fila_sem_excecao():
    assert identity.chaves_bloqueio("TIRIRICA", date(1965, 5, 11)) == [("nasc", date(1965, 5, 11))]
    assert identity.chaves_bloqueio("", None) == []


def test_sem_data_de_nascimento_cai_na_fila_com_motivo():
    pares = identity.casar(
        [Registro("camara", "1", "MARIA DA SILVA", None)],
        [Registro("tse", "9", "MARIA DA SILVA", date(1970, 3, 2))],
    )
    assert pares == [] or pares[0].decisao is identity.Decisao.FILA
    if pares:
        assert "sem data de nascimento" in pares[0].motivo


def test_mesmo_cpf_nomes_diferentes_vira_uma_pessoa():
    pares = identity.casar_por_cpf([
        Registro("tse", "1", "MARIA SOUZA", date(1980, 1, 1), cpf_hash=b"h"),
        Registro("tse", "2", "MARIA SOUZA LIMA", date(1980, 1, 1), cpf_hash=b"h"),
    ])
    assert len({p.pessoa_chave for p in pares}) == 1


def test_conjunto_de_ouro_atinge_precisao_e_revocacao(ouro):
    m = identity.avaliar(ouro)
    assert m.precisao >= 0.98, f"precisao caiu para {m.precisao}"
    assert m.revocacao >= 0.95, f"revocacao caiu para {m.revocacao}"


# --- Alem do roteiro: cada teste abaixo guarda uma propriedade de seguranca declarada ---


def test_conjunto_de_ouro_tem_a_composicao_exigida(ouro):
    """Sem esta checagem, o teste de precisao passaria com um conjunto vazio ou sem armadilhas.

    Nenhum rotulo foi gerado pelo algoritmo sob teste: a verificacao usou UF de nascimento e nome
    civil, campos que `pontuar` nao le.
    """
    assert len(ouro) >= 100, f"o conjunto tem {len(ouro)} pares, minimo 100"
    assert all(r.nascimento and c.nascimento for r, c, _ in ouro), "todo par precisa das duas datas"

    def tokens(nome):
        partes = identity.normalizar(nome).split()
        return (partes[0], partes[-1]) if partes else ()

    armadilhas = [
        (r, c) for r, c, correto in ouro
        if not correto and tokens(r.nome) == tokens(c.nome) and r.nascimento != c.nascimento
    ]
    divergentes = [
        (r, c) for r, c, correto in ouro
        if correto
        and r.nascimento == c.nascimento
        and identity.normalizar(r.nome) != identity.normalizar(c.nome)
    ]
    assert len(armadilhas) >= 5, f"so {len(armadilhas)} armadilhas de homonimo"
    assert len(divergentes) >= 5, f"so {len(divergentes)} pares verdadeiros de nome divergente"
    # precisao e revocacao precisam de denominador real nos dois lados
    assert sum(1 for *_, correto in ouro if correto) >= 20
    assert sum(1 for *_, correto in ouro if not correto) >= 20


def test_duas_datas_ausentes_nao_ganham_bonus_de_data():
    """`None == None` e True em Python: duas datas desconhecidas nao sao "exatamente iguais".

    O par escolhido cruza o limiar justamente com o bonus (0,9378 sem, 0,9533 com), entao o teste
    falha se o bonus escapar.
    """
    a, b = "ANTONIO JOSE RIBEIRO", "ANTONIO JOSE RIBAS"
    assert identity.pontuar(a, b, None, None) == identity.pontuar(a, b, date(1970, 1, 1), None)
    assert identity.decidir(identity.pontuar(a, b, None, None)) is identity.Decisao.FILA


def test_nome_identico_com_data_diferente_nunca_e_aceite():
    """A armadilha que arruinaria a reputacao de alguem: mesmo nome, outra pessoa.

    So o nome ja da score 1,0, e o limiar aceitaria. O aceite exige data confirmada.
    """
    registro = Registro("camara", "1", "JOSE CARLOS DA SILVA", date(1970, 4, 12))
    candidato = Registro("tse", "9", "JOSE CARLOS DA SILVA", date(1971, 8, 30))
    pares = identity.casar([registro], [candidato])
    assert pares, "o par esta no bloqueio pelo ano mais ou menos um e precisa aparecer na fila"
    assert pares[0].score == 1.0, "o score vem do nome e nao esconde o risco"
    assert pares[0].decisao is identity.Decisao.FILA
    assert "data" in pares[0].motivo


def test_sem_data_nao_aceita_nem_com_nome_identico():
    """Complementa o teste do roteiro: o par precisa APARECER na fila, nao desaparecer.

    Com nome identico o score e 1,0, logo o limiar sozinho aceitaria; a falta de data rebaixa.
    """
    registro = Registro("camara", "1", "MARIA DA SILVA", None)
    pares = identity.casar([registro], [Registro("tse", "9", "MARIA DA SILVA", date(1970, 3, 2))])
    assert len(pares) == 1
    assert pares[0].score == 1.0
    assert pares[0].decisao is identity.Decisao.FILA
    assert "sem data de nascimento" in pares[0].motivo


def test_dois_candidatos_aceitaveis_viram_fila():
    """Dois candidatos com nome e data iguais: ou ha duplicata na fonte, ou sao duas pessoas.

    Escolher o primeiro em silencio e exatamente o erro que o projeto nao pode cometer.
    """
    nasc = date(1980, 2, 29)
    pares = identity.casar(
        [Registro("camara", "1", "ANA LUCIA FERREIRA", nasc)],
        [
            Registro("tse", "8", "ANA LUCIA FERREIRA", nasc),
            Registro("tse", "9", "ANA LUCIA FERREIRA", nasc),
        ],
    )
    assert len(pares) == 1
    assert pares[0].decisao is identity.Decisao.FILA
    assert "ambigu" in pares[0].motivo


def test_decisao_humana_nao_e_redecidida():
    """Regra global: decisao humana nunca e sobrescrita por rodada posterior do algoritmo."""
    nasc = date(1975, 6, 1)
    registro = Registro("camara", "1", "CARLOS EDUARDO BARROS", nasc)
    candidato = Registro("tse", "9", "CARLOS EDUARDO BARROS", nasc)
    sem_humano = identity.casar([registro], [candidato])
    assert sem_humano[0].decisao is identity.Decisao.ACEITE  # o algoritmo aceitaria

    chave = identity.chave_par(registro, candidato)
    assert identity.casar([registro], [candidato], decididos_por_humano={chave}) == []


def test_decisao_humana_em_um_candidato_rebaixa_os_demais_do_registro():
    """Se um humano ja decidiu a identidade deste deputado, o algoritmo nao aceita outro candidato.

    A colecao traz so a chave do par, nao o veredito; o conservador vale para aceite e rejeicao.
    """
    nasc = date(1975, 6, 1)
    registro = Registro("camara", "1", "CARLOS EDUARDO BARROS", nasc)
    decidido = Registro("tse", "8", "CARLOS EDUARDO BARROS", nasc)
    outro = Registro("tse", "9", "CARLOS EDUARDO BARROS", nasc)
    pares = identity.casar(
        [registro], [decidido, outro], decididos_por_humano={identity.chave_par(registro, decidido)}
    )
    assert [p.candidato.id_externo for p in pares] == ["9"]
    assert pares[0].decisao is identity.Decisao.FILA
    assert "decisao humana" in pares[0].motivo


def test_registro_sem_candidato_no_bloqueio_nao_gera_par():
    """Medido: 13,6% dos deputados nao tem candidato no bloqueio (nao disputaram o cargo em 2026).

    Isso e comportamento correto, nao falha; o par nao pode ser inventado.
    """
    pares = identity.casar(
        [Registro("camara", "1", "ALAN RICK MIRANDA", date(1976, 10, 23))],
        [Registro("tse", "9", "FERNANDA MELCHIONNA", date(1983, 11, 20))],
    )
    assert pares == []


def test_cpf_ausente_nao_agrupa_pessoas_distintas():
    """Sem CPF nao ha prova de identidade: dois homonimos nao podem virar uma pessoa."""
    pares = identity.casar_por_cpf([
        Registro("tse", "1", "JOSE CARLOS DA SILVA", date(1970, 4, 12)),
        Registro("tse", "2", "JOSE CARLOS DA SILVA", date(1970, 4, 12)),
    ])
    assert len({p.pessoa_chave for p in pares}) == 2


def test_cpf_diferente_nao_agrupa():
    pares = identity.casar_por_cpf([
        Registro("tse", "1", "MARIA SOUZA", date(1980, 1, 1), cpf_hash=b"h1"),
        Registro("tse", "2", "MARIA SOUZA", date(1980, 1, 1), cpf_hash=b"h2"),
    ])
    assert len({p.pessoa_chave for p in pares}) == 2
