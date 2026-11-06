"""Fixtures compartilhadas.

Convencao de linhas: `conn` usa o cursor padrao do psycopg (tuplas), entao `fetchone()[0]`
funciona. Quem quiser acessar por nome de coluna abre o proprio cursor:
`conn.cursor(row_factory=psycopg.rows.dict_row)`.
"""
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psycopg
import pytest
from psycopg import conninfo, sql

DSN_ADMIN = os.environ.get("PORTAL_PG_DSN", "postgresql://portal:portal@localhost:5432/portal")
# Um banco por agente. O padrao `portal_test` nao muda, entao nada no repositorio depende da
# variavel; ela existe porque dois agentes rodando a suite contra o MESMO banco dao
# `OperationalError: connection is lost` e `connection abort` (a fixture `dsn_teste` derruba e
# recria o banco com `force`, o que desconecta o outro agente no meio da rodada). Essa foi a causa,
# medida na Tarefa 10, de um erro intermitente que ficou duas tarefas sem explicacao.
SUFIXO_DO_AGENTE = os.environ.get("PORTAL_TEST_SUFIXO", "")
BANCO_TESTE = "portal_test" + SUFIXO_DO_AGENTE


@pytest.fixture(scope="session")
def dsn_teste():
    """Recria o banco de teste uma vez por sessao."""
    with psycopg.connect(DSN_ADMIN, autocommit=True) as admin:
        admin.execute(
            sql.SQL("drop database if exists {} with (force)").format(sql.Identifier(BANCO_TESTE))
        )
        admin.execute(sql.SQL("create database {}").format(sql.Identifier(BANCO_TESTE)))
    return conninfo.make_conninfo(DSN_ADMIN, dbname=BANCO_TESTE)


@pytest.fixture
def conn(dsn_teste):
    """Conexao ao banco de teste; tudo (inclusive DDL) e desfeito por rollback ao fim."""
    with psycopg.connect(dsn_teste) as c:
        c.execute("select 1")  # abre a transacao externa: transaction() vira savepoint
        yield c
        c.rollback()


BANCO_CONCORRENCIA = "portal_test_concorrencia" + SUFIXO_DO_AGENTE


@pytest.fixture
def dsn_concorrencia():
    """DSN de um banco proprio, para teste de CONCORRENCIA de verdade (duas conexoes).

    A fixture `conn` nao serve para isso: ela desfaz tudo por rollback, e nada do que ela escreve e
    visivel de outra conexao. Aqui o schema e os dados sao commitados, entao o banco e descartavel e
    recriado a cada teste que o pede.
    """
    with psycopg.connect(DSN_ADMIN, autocommit=True) as admin:
        admin.execute(
            sql.SQL("drop database if exists {} with (force)").format(sql.Identifier(BANCO_CONCORRENCIA)))
        admin.execute(sql.SQL("create database {}").format(sql.Identifier(BANCO_CONCORRENCIA)))
    yield conninfo.make_conninfo(DSN_ADMIN, dbname=BANCO_CONCORRENCIA)
    with psycopg.connect(DSN_ADMIN, autocommit=True) as admin:
        admin.execute(
            sql.SQL("drop database if exists {} with (force)").format(sql.Identifier(BANCO_CONCORRENCIA)))


@pytest.fixture
def sql_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "sql"


class ServidorFalso:
    """Servidor HTTP real em thread, com respostas roteirizadas por caminho.

    Caminho sem roteiro responde 200 com `{"ok":true}`. Usado pelos testes de cliente HTTP
    (nao ha mock de httpx: o que importa e o comportamento real no fio).
    """

    CORPO_OK = b'{"ok":true}'

    def __init__(self):
        self._roteiros: dict[str, dict] = {}
        self._contagem: dict[str, int] = {}
        self._instantes: dict[str, list[float]] = {}
        self._trava = threading.Lock()
        self.ultimo_user_agent: str | None = None
        self.ultimo_accept: str | None = None
        servidor = self
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), self._criar_handler(servidor))
        self._httpd.daemon_threads = True
        self._thread = threading.Thread(target=self._httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        self._thread.start()

    @staticmethod
    def _criar_handler(servidor):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                caminho = self.path.split("?", 1)[0]
                status, headers, tipo, corpo = servidor._registrar(
                    caminho, self.headers.get("User-Agent"), self.headers.get("Accept")
                )
                self.send_response(status)
                self.send_header("Content-Type", tipo)
                self.send_header("Content-Length", str(len(corpo)))
                for nome, valor in headers.items():
                    self.send_header(nome, valor)
                self.end_headers()
                self.wfile.write(corpo)

            def log_message(self, *args):
                pass

        return Handler

    def _registrar(self, caminho, user_agent, accept):
        with self._trava:
            self.ultimo_user_agent = user_agent
            self.ultimo_accept = accept
            self._contagem[caminho] = self._contagem.get(caminho, 0) + 1
            self._instantes.setdefault(caminho, []).append(time.monotonic())
            r = self._roteiros.get(caminho)
            if r is None:
                return 200, {}, "application/json", self.CORPO_OK
            resposta = (r["status"], r["headers"], r["tipo"], r["corpo"])
            if r["depois_ok"]:
                del self._roteiros[caminho]
            return resposta

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self._httpd.server_address[1]}{path}"

    def responder(self, path, *, status=200, headers=None, tipo="application/json",
                  corpo=CORPO_OK, depois_ok=False):
        """Roteiriza a resposta de `path`; com `depois_ok`, so a primeira chamada usa o roteiro."""
        with self._trava:
            self._roteiros[path] = {
                "status": status, "headers": headers or {}, "tipo": tipo,
                "corpo": corpo, "depois_ok": depois_ok,
            }

    def chamadas(self, path: str) -> int:
        with self._trava:
            return self._contagem.get(path, 0)

    def esperou_ao_menos(self, segundos: float) -> bool:
        """True se algum par de chamadas consecutivas ao mesmo caminho teve intervalo >= segundos."""
        with self._trava:
            for instantes in self._instantes.values():
                for antes, depois in zip(instantes, instantes[1:]):
                    if depois - antes >= segundos:
                        return True
        return False

    def fechar(self):
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)


@pytest.fixture
def servidor_falso():
    s = ServidorFalso()
    yield s
    s.fechar()


@pytest.fixture
def tmp_raw(tmp_path, monkeypatch) -> Path:
    """Aponta `Settings.raw_dir` para um diretorio temporario, para nenhum teste escrever no `raw/` real."""
    destino = tmp_path / "raw"
    monkeypatch.setenv("PORTAL_RAW_DIR", str(destino))
    return destino


@pytest.fixture
def congelar_data(monkeypatch):
    """Devolve uma funcao que fixa o dia (UTC) de coleta usado por `raw.gravar` (via `raw.agora`)."""
    from datetime import UTC, datetime, time

    from portal import raw

    def _congelar(dia):
        instante = datetime.combine(dia, time(12, 0), tzinfo=UTC)
        monkeypatch.setattr(raw, "agora", lambda: instante)

    return _congelar


@pytest.fixture
def bloquear_rede(monkeypatch):
    """Faz qualquer abertura de socket levantar erro: prova que a transformacao roda sem rede.

    O psycopg fala com o Postgres pela libpq (C), fora do modulo `socket` do Python, entao o banco
    continua acessivel; ja httpx e qualquer chamada HTTP falham.
    """

    class SocketBloqueado:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("rede bloqueada neste teste: socket aberto")

    monkeypatch.setattr(socket, "socket", SocketBloqueado)


@pytest.fixture
def amostra_camara() -> bytes:
    """Bytes das 50 primeiras linhas reais de deputados.csv (utf-8-sig, separador ';')."""
    return (Path(__file__).resolve().parent / "fixtures" / "camara_deputados_amostra.csv").read_bytes()


PEPPER_TESTE = "pepper-somente-de-teste"


@pytest.fixture(autouse=True)
def pepper_do_cpf(monkeypatch):
    """Todo teste roda com um pepper conhecido; o real nunca entra no repositorio."""
    monkeypatch.setenv("PORTAL_CPF_PEPPER", PEPPER_TESTE)
    return PEPPER_TESTE


@pytest.fixture
def zip_amostra() -> bytes:
    """Zip no formato do TSE: leiame.pdf vazio e um CSV por UF (SP e RJ, 200 linhas cada), latin-1.

    Dados reais de consulta_cand_2026 (2026-11-04), exceto CPF, titulo e e-mail, que sao sinteticos.
    """
    return (Path(__file__).resolve().parent / "fixtures" / "tse_cand_amostra.zip").read_bytes()


@pytest.fixture
def zip_com_linha_ragged() -> bytes:
    """Zip com um CSV de 4 linhas cuja terceira tem dois campos a mais que o cabecalho."""
    return (Path(__file__).resolve().parent / "fixtures" / "tse_cand_ragged.zip").read_bytes()
