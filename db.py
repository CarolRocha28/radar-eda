"""Conexao com o Postgres (Supabase) via DATABASE_URL do .env."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
import psycopg

_ENV = Path(__file__).resolve().parent / ".env"


def conectar() -> psycopg.Connection:
    """Abre conexao com o Postgres usando DATABASE_URL do .env.

    - override=True: o .env tem prioridade sobre variaveis de ambiente herdadas.
    - statement_timeout=15000: cancela qualquer query que passe de 15 s.
    - prepare_threshold=None: desabilita prepared statements (compativel com PgBouncer).
    """
    load_dotenv(_ENV, override=True)
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        raise RuntimeError(
            "DATABASE_URL nao definida. Crie o .env a partir do .env.example."
        )
    return psycopg.connect(
        url,
        prepare_threshold=None,
        options="-c statement_timeout=15000",
    )
