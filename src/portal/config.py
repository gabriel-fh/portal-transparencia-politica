"""Configuracao lida de variaveis de ambiente, com padroes para desenvolvimento local."""
import os
from dataclasses import dataclass, field
from pathlib import Path

# Identificavel e descritivo de proposito: APIs federais barram o curl/* padrao (HTTP 403).
USER_AGENT_PADRAO = "portal-transparencia-politica/0.1 (projeto de dados abertos; pesquisa civica; +https://github.com/gabriel-fh/portal-transparencia-politica)"
PG_DSN_PADRAO = "postgresql://portal:portal@localhost:5432/portal"


@dataclass(frozen=True)
class Settings:
    pg_dsn: str = field(default_factory=lambda: os.environ.get("PORTAL_PG_DSN", PG_DSN_PADRAO))
    raw_dir: Path = field(default_factory=lambda: Path(os.environ.get("PORTAL_RAW_DIR", "raw")))
    user_agent: str = field(
        default_factory=lambda: os.environ.get("PORTAL_USER_AGENT", USER_AGENT_PADRAO)
    )
