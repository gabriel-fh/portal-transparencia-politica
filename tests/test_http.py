import pytest

from portal import http
from portal.config import Settings

settings = Settings()


@pytest.fixture(autouse=True)
def sem_espera_de_backoff(monkeypatch):
    """Backoff quase nulo nos testes; o Retry-After continua sendo respeitado de verdade."""
    monkeypatch.setattr(http, "ESPERA_BASE_PADRAO", 0.001)


def test_envia_user_agent_proprio(servidor_falso):
    with http.Cliente("teste") as c:
        c.obter(servidor_falso.url("/ok"))
    assert "curl" not in servidor_falso.ultimo_user_agent.lower()
    assert servidor_falso.ultimo_user_agent == settings.user_agent
    assert "https://github.com/" in settings.user_agent  # contato identificavel


def test_respeita_retry_after_no_429(servidor_falso):
    servidor_falso.responder("/limite", status=429, headers={"Retry-After": "1"}, depois_ok=True)
    with http.Cliente("teste") as c:
        assert c.obter(servidor_falso.url("/limite")) == b'{"ok":true}'
    # limite 0.9: timers do Windows podem acordar um pouco antes de 1s
    assert servidor_falso.esperou_ao_menos(0.9)


def test_corpo_html_quando_espera_json_é_falha(servidor_falso):
    # WAF devolve HTML de verificacao humana com status 200
    servidor_falso.responder(
        "/waf", status=200, tipo="text/html", corpo=b"<html>Human Verification</html>"
    )
    with http.Cliente("teste") as c:
        with pytest.raises(http.FonteIndisponivel) as e:
            c.obter(servidor_falso.url("/waf"), tipo_esperado="application/json")
    assert "text/html" in e.value.motivo


def test_405_com_problem_json_é_falha(servidor_falso):
    # Medido na API da Camara em 2026-11-04
    servidor_falso.responder(
        "/prob", status=405, tipo="application/problem+json",
        corpo=b'{"status":405,"title":"Method Not Allowed"}',
    )
    with http.Cliente("teste") as c:
        with pytest.raises(http.FonteIndisponivel):
            c.obter(servidor_falso.url("/prob"))


def test_disjuntor_abre_apos_5_chamadas_falhas_sem_tocar_a_rede(servidor_falso):
    servidor_falso.responder("/morto", status=503)
    with http.Cliente("teste", falhas_para_abrir=5, tentativas=1) as c:
        for _ in range(5):
            with pytest.raises(http.FonteIndisponivel) as e:
                c.obter(servidor_falso.url("/morto"))
            assert not isinstance(e.value, http.DisjuntorAberto)
        assert servidor_falso.chamadas("/morto") == 5
        with pytest.raises(http.DisjuntorAberto):
            c.obter(servidor_falso.url("/morto"))
        assert servidor_falso.chamadas("/morto") == 5  # a sexta chamada nao foi a rede


def test_retentativas_dentro_da_chamada_nao_abrem_o_disjuntor(servidor_falso):
    # Cada chamada faz 3 tentativas, mas so a chamada que desiste conta: 4 chamadas < 5
    servidor_falso.responder("/morto", status=503)
    with http.Cliente("teste", falhas_para_abrir=5, tentativas=3) as c:
        for _ in range(4):
            with pytest.raises(http.FonteIndisponivel) as e:
                c.obter(servidor_falso.url("/morto"))
            assert not isinstance(e.value, http.DisjuntorAberto)
        assert servidor_falso.chamadas("/morto") == 12  # 4 chamadas x 3 tentativas
        servidor_falso.responder("/morto", status=200)
        assert c.obter(servidor_falso.url("/morto")) == b'{"ok":true}'


def test_sucesso_zera_a_contagem_do_disjuntor(servidor_falso):
    servidor_falso.responder("/morto", status=503)
    with http.Cliente("teste", falhas_para_abrir=5, tentativas=1) as c:
        for _ in range(4):
            with pytest.raises(http.FonteIndisponivel):
                c.obter(servidor_falso.url("/morto"))
        c.obter(servidor_falso.url("/ok"))
        for _ in range(4):
            with pytest.raises(http.FonteIndisponivel) as e:
                c.obter(servidor_falso.url("/morto"))
            assert not isinstance(e.value, http.DisjuntorAberto)


def test_404_repetidos_nao_abrem_o_disjuntor(servidor_falso):
    # Id inexistente e caso normal ao iterar parlamentares: recurso ausente, fonte viva
    servidor_falso.responder("/sumiu", status=404, tipo="application/problem+json", corpo=b"{}")
    with http.Cliente("teste", falhas_para_abrir=5, tentativas=1) as c:
        for _ in range(8):
            with pytest.raises(http.FonteIndisponivel) as e:
                c.obter(servidor_falso.url("/sumiu"))
            assert not isinstance(e.value, http.DisjuntorAberto)
        assert servidor_falso.chamadas("/sumiu") == 8
        assert c.obter(servidor_falso.url("/ok")) == b'{"ok":true}'


def test_html_do_waf_conta_para_o_disjuntor(servidor_falso):
    servidor_falso.responder("/waf", tipo="text/html", corpo=b"<html></html>")
    with http.Cliente("teste", falhas_para_abrir=2, tentativas=1) as c:
        for _ in range(2):
            with pytest.raises(http.FonteIndisponivel):
                c.obter(servidor_falso.url("/waf"))
        with pytest.raises(http.DisjuntorAberto):
            c.obter(servidor_falso.url("/waf"))


def test_uma_chamada_retenta_ate_o_limite_de_tentativas(servidor_falso):
    servidor_falso.responder("/instavel", status=504)
    with http.Cliente("teste", tentativas=3) as c:
        with pytest.raises(http.FonteIndisponivel):
            c.obter(servidor_falso.url("/instavel"))
    assert servidor_falso.chamadas("/instavel") == 3


def test_tentativas_menor_que_1_e_rejeitada():
    with pytest.raises(ValueError):
        http.Cliente("teste", tentativas=0)
