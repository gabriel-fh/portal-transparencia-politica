"""Camada bruta: copia imutavel de cada resposta das fontes, em Parquet particionado por coleta.

Tudo entra como texto: a tipagem e da camada `stage`, para que mudanca de tipo na fonte nao
rejeite a coleta. `ler` so le do disco (a transformacao deve rodar sem rede).
"""
import os
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

import polars as pl

from portal.config import Settings
from portal.db import registrar_coleta

ARQUIVO = "dados.parquet"


def agora() -> datetime:
    """Instante real da coleta, em UTC. Ponto de injecao: testes substituem `raw.agora`.

    O dia da coleta deriva SEMPRE deste instante em UTC, nunca da data local da maquina (nao usar
    `date.today()`): uma particao cujo significado muda com o fuso do host nao e reproduzivel, e o
    servidor pode rodar em outra regiao. Consequencia aceita: uma coleta as 21h em Brasilia cai na
    particao do dia UTC seguinte.
    """
    return datetime.now(UTC)


def caminho(fonte: str, recurso: str, dt_coleta: date) -> Path:
    return Settings().raw_dir / fonte / recurso / f"dt_coleta={dt_coleta.isoformat()}"


def gravar(conn, fonte: str, recurso: str, url: str, df: pl.DataFrame, dt_fato: date | None = None,
           status: Literal["ok", "parcial", "erro"] = "ok") -> int:
    """Grava o Parquet da particao do dia (substituindo o anterior) e so entao registra em `coleta`.

    Ordem importa: uma linha em `coleta` afirma que a copia bruta existe.

    `status` descreve a validacao que o CHAMADOR ja fez ('ok' = corpo validado, 'parcial' = validacao
    mais fraca); `gravar` nao tem como verificar isso. Todo o invariante de que `ok` significa copia
    valida (Ruling 27) depende de o chamador validar ANTES de chamar esta funcao.

    O dia da particao, o dia do indice unico de `coleta` e o dia dentro de `dt_coleta` saem todos do
    mesmo instante UTC (`agora()`), para concordarem. Nunca derivar o dia da data local.
    """
    if status == "erro":
        # `erro` = nenhum corpo chegou: gravar um DataFrame contradiz isso e sobrescreveria no disco a
        # copia boa do dia (a guarda de `registrar_coleta` so protege a linha, nao o arquivo).
        raise ValueError("raw.gravar nao aceita status='erro': registre a falha com "
                         "db.registrar_coleta(..., caminho_raw=None, status='erro')")
    instante = agora()
    pasta = caminho(fonte, recurso, instante.date())
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / ARQUIVO
    temporario = pasta / (ARQUIVO + ".tmp")
    try:
        df.cast(pl.String).write_parquet(temporario)
        os.replace(temporario, destino)  # troca atomica: nunca fica Parquet pela metade
    finally:
        temporario.unlink(missing_ok=True)
    # dt_coleta e o instante real; o dia UTC dele e o da particao e o do indice unico
    return registrar_coleta(
        conn, fonte, recurso, url, destino.as_posix(), status, df.height, dt_fato, instante
    )


def ler(fonte: str, recurso: str, dt_coleta: date | None = None) -> pl.DataFrame:
    """Le uma coleta do disco; sem `dt_coleta`, a mais recente."""
    if dt_coleta is None:
        base = Settings().raw_dir / fonte / recurso
        # nomes dt_coleta=YYYY-MM-DD ordenam cronologicamente como texto
        particoes = sorted(base.glob("dt_coleta=*/" + ARQUIVO)) if base.is_dir() else []
        if not particoes:
            raise FileNotFoundError(f"nenhuma coleta bruta de {fonte}/{recurso} em {base}")
        return pl.read_parquet(particoes[-1])
    arquivo = caminho(fonte, recurso, dt_coleta) / ARQUIVO
    if not arquivo.is_file():
        raise FileNotFoundError(f"coleta bruta ausente: {arquivo}")
    return pl.read_parquet(arquivo)
