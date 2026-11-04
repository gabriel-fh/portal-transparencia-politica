import pytest

from portal import http
from portal.config import Settings

settings = Settings()


@pytest.fixture(autouse=True)
def sem_espera_de_backoff(monkeypatch):
    """Backoff quase nulo nos testes; o Retry-After continua sendo respeitado de verdade."""
    monkeypatch.setattr(http, "ESPERA_BASE_PADRAO", 0.001)


def test_envia_user_agent_proprio(servidor_falso):
    c = http.Cliente("teste")
    c.obter(servidor_falso.url("/ok"))
    assert "curl" not in servidor_falso.ultimo_user_agent.lower()
    assert servidor_falso.ultimo_user_agent == settings.user_agent


def test_respeita_retry_after_no_429(servidor_falso):
    servidor_falso.responder("/limite", status=429, headers={"Retry-After": "1"}, depois_ok=True)
    c = http.Cliente("teste")
    assert c.obter(servidor_falso.url("/limite")) == b'{"ok":true}'
    assert servidor_falso.esperou_ao_menos(1.0)


def test_corpo_html_quando_espera_json_é_falha(servidor_falso):
    # WAF devolve HTML de verificacao humana com status 200
    servidor_falso.responder(
        "/waf", status=200, tipo="text/html", corpo=b"<html>Human Verification</html>"
    )
    with pytest.raises(http.FonteIndisponivel) as e:
        http.Cliente("teste").obter(servidor_falso.url("/waf"), tipo_esperado="application/json")
    assert "text/html" in e.value.motivo


def test_405_com_problem_json_é_falha(servidor_falso):
    # Medido na API da Camara em 2026-11-04
    servidor_falso.responder(
        "/prob", status=405, tipo="application/problem+json",
        corpo=b'{"status":405,"title":"Method Not Allowed"}',
    )
    with pytest.raises(http.FonteIndisponivel):
        http.Cliente("teste").obter(servidor_falso.url("/prob"))


def test_disjuntor_abre_apos_5_chamadas_falhas_sem_tocar_a_rede(servidor_falso):
    servidor_falso.responder("/morto", status=503)
    c = http.Cliente("teste", falhas_para_abrir=5, tentativas=1)
    for _ in range(5):
        with pytest.raises(http.FonteIndisponivel) as e:
            c.obter(servidor_falso.url("/morto"))
        assert not isinstance(e.value, http.DisjuntorAberto)
    assert servidor_falso.chamadas("/morto") == 5
    with pytest.raises(http.DisjuntorAberto):
        c.obter(servidor_falso.url("/morto"))
    assert servidor_falso.chamadas("/morto") == 5  # a sexta chamada nao foi a rede


def test_retentativas_nao_alimentam_o_disjuntor(servidor_falso):
    # 504 intermitente: falhas dentro de uma chamada que acaba dando certo nao contam
    servidor_falso.responder("/morto", status=503)
    c = http.Cliente("teste", falhas_para_abrir=5, tentativas=3)
    for _ in range(4):
        with pytest.raises(http.FonteIndisponivel) as e:
            c.obter(servidor_falso.url("/morto"))
        assert not isinstance(e.value, http.DisjuntorAberto)
    assert servidor_falso.chamadas("/morto") == 12  # 4 chamadas x 3 tentativas
    servidor_falso.responder("/morto", status=200)
    assert c.obter(servidor_falso.url("/morto")) == b'{"ok":true}'


def test_uma_chamada_retenta_ate_o_limite_de_tentativas(servidor_falso):
    servidor_falso.responder("/instavel", status=504)
    c = http.Cliente("teste", tentativas=3)
    with pytest.raises(http.FonteIndisponivel):
        c.obter(servidor_falso.url("/instavel"))
    assert servidor_falso.chamadas("/instavel") == 3
