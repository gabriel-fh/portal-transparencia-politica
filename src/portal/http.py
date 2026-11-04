"""Cliente HTTP educado para as APIs federais.

Transforma o comportamento instavel das fontes (504 intermitente, 405 com problem+json,
HTML de verificacao humana com status 200, 429, 503 por fila cheia) em uma unica excecao,
`FonteIndisponivel`, para que lixo nunca chegue a camada de Parquet.
"""
import threading
import time
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone

import httpx

from portal.config import Settings

ESPERA_BASE_PADRAO = 0.5  # segundos; dobra a cada tentativa
ESPERA_TETO = 30.0  # teto do backoff e do Retry-After
TENTATIVAS_PADRAO = 3
TIMEOUT = 30.0
STATUS_TRANSITORIOS = frozenset({429, 500, 502, 503, 504})


class FonteIndisponivel(Exception):
    def __init__(self, fonte: str, url: str, motivo: str):
        super().__init__(f"{fonte}: {motivo} ({url})")
        self.fonte = fonte
        self.url = url
        self.motivo = motivo


class DisjuntorAberto(FonteIndisponivel):
    """Falhas demais em sequencia: nao chama a rede ate o cliente ser recriado."""


def _segundos_retry_after(valor: str | None) -> float | None:
    """Interpreta Retry-After (segundos ou data HTTP). None se ausente ou ilegivel."""
    if not valor:
        return None
    try:
        return max(0.0, float(valor))
    except ValueError:
        pass
    try:
        data = parsedate_to_datetime(valor)
    except (TypeError, ValueError):
        return None
    if data.tzinfo is None:
        data = data.replace(tzinfo=timezone.utc)
    return max(0.0, (data - datetime.now(timezone.utc)).total_seconds())


def _tipo_base(content_type: str | None) -> str:
    return (content_type or "").split(";", 1)[0].strip().lower()


class Cliente:
    def __init__(
        self,
        fonte: str,
        limite_concorrencia: int = 4,
        falhas_para_abrir: int = 5,
        tentativas: int = TENTATIVAS_PADRAO,
        espera_base: float | None = None,
    ):
        if tentativas < 1:
            raise ValueError(f"tentativas deve ser >= 1, recebido {tentativas}")
        self.fonte = fonte
        self.falhas_para_abrir = falhas_para_abrir
        self.tentativas = tentativas
        self.espera_base = ESPERA_BASE_PADRAO if espera_base is None else espera_base
        self._vagas = threading.BoundedSemaphore(limite_concorrencia)
        self._trava = threading.Lock()
        self._falhas_seguidas = 0
        self._http = httpx.Client(
            headers={"User-Agent": Settings().user_agent},
            timeout=TIMEOUT,
            follow_redirects=True,
        )

    def obter(
        self,
        url: str,
        *,
        tipo_esperado: str = "application/json",
        params: dict | None = None,
    ) -> bytes:
        """GET com retentativas. Levanta FonteIndisponivel (ou DisjuntorAberto) em qualquer falha."""
        ultimo: FonteIndisponivel | None = None
        for tentativa in range(self.tentativas):
            # O disjuntor e checado antes de cada requisicao, nunca depois.
            if self._falhas_seguidas >= self.falhas_para_abrir:
                raise DisjuntorAberto(
                    self.fonte, url, f"disjuntor aberto apos {self._falhas_seguidas} falhas seguidas"
                )
            espera_servidor = None
            try:
                corpo = self._requisitar(url, tipo_esperado, params)
            except _Falha as f:
                ultimo = FonteIndisponivel(self.fonte, url, f.motivo)
                if not f.transitoria:
                    # 404 e afins dizem que o recurso nao existe, nao que a fonte morreu.
                    if f.fonte_doente:
                        self._registrar_falha()
                    raise ultimo from None
                espera_servidor = f.retry_after
            else:
                with self._trava:
                    self._falhas_seguidas = 0
                return corpo
            if tentativa < self.tentativas - 1:
                backoff = self.espera_base * (2**tentativa)
                time.sleep(min(ESPERA_TETO, max(backoff, espera_servidor or 0.0)))
        # O disjuntor conta chamadas que desistiram, nao tentativas: a retentativa absorve
        # a falha transitoria dentro da chamada; o disjuntor abandona a fonte morta entre chamadas.
        self._registrar_falha()
        raise ultimo  # tentativas >= 1 garante que ha uma falha registrada

    def _registrar_falha(self) -> None:
        with self._trava:
            self._falhas_seguidas += 1

    def _requisitar(self, url: str, tipo_esperado: str, params: dict | None) -> bytes:
        with self._vagas:
            try:
                r = self._http.get(url, params=params, headers={"Accept": tipo_esperado})
            except httpx.HTTPError as e:
                raise _Falha(f"erro de rede: {type(e).__name__}: {e}", transitoria=True) from e
        if not r.is_success:
            raise _Falha(
                f"HTTP {r.status_code} ({_tipo_base(r.headers.get('content-type')) or 'sem tipo'})",
                transitoria=r.status_code in STATUS_TRANSITORIOS,
                retry_after=_segundos_retry_after(r.headers.get("retry-after")),
            )
        recebido = _tipo_base(r.headers.get("content-type"))
        if recebido != _tipo_base(tipo_esperado):
            raise _Falha(
                f"tipo de conteudo inesperado: {recebido or 'ausente'}, esperado {tipo_esperado}",
                fonte_doente=True,
            )
        return r.content

    def fechar(self) -> None:
        self._http.close()

    def __enter__(self) -> "Cliente":
        return self

    def __exit__(self, *_) -> None:
        self.fechar()


class _Falha(Exception):
    def __init__(
        self,
        motivo: str,
        transitoria: bool = False,
        retry_after: float | None = None,
        fonte_doente: bool = False,
    ):
        super().__init__(motivo)
        self.motivo = motivo
        self.transitoria = transitoria
        # Transitoria (429, 5xx, rede) sempre indica fonte doente; o resto so se marcado.
        self.fonte_doente = fonte_doente or transitoria
        self.retry_after = retry_after
