"""Conexao com o Postgres (Supabase) via DATABASE_URL / DATABASE_URL_LEITURA do .env."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
import psycopg

_ENV = Path(__file__).resolve().parent / ".env"

_OPTS = dict(prepare_threshold=None, options="-c statement_timeout=15000")


def conectar() -> psycopg.Connection:
    """Abre conexao de escrita usando DATABASE_URL do .env.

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
    return psycopg.connect(url, **_OPTS)


def conectar_leitura() -> psycopg.Connection:
    """Abre conexao de somente leitura usando DATABASE_URL_LEITURA do .env.

    Destinada a consultar.py e ao Hermes. Nunca deve ser usada para escrita
    nem como alternativa automatica caso DATABASE_URL falhe.
    search_path=radar permite que consultas usem 'ouro' sem prefixo de schema.
    """
    load_dotenv(_ENV, override=True)
    url = os.environ.get("DATABASE_URL_LEITURA", "")
    if not url:
        raise RuntimeError(
            "DATABASE_URL_LEITURA nao definida. Adicione ao .env."
        )
    return psycopg.connect(
        url,
        prepare_threshold=None,
        options="-c statement_timeout=15000 -c search_path=radar",
    )
