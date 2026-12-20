"""Aplica as migrations do Radar no banco Supabase.

Uso:
    python supabase/aplicar_migration.py

    Requer DATABASE_URL no .env. Use a string do connection pooler:
    DATABASE_URL=postgresql://postgres.akdbiachbqrzadstmzlu:SENHA@aws-0-us-east-2.pooler.supabase.com:6543/postgres

    Encontre em: Supabase -> Settings -> Database -> Connection pooling -> Connection string
"""

import os
import sys
from pathlib import Path

# Carrega .env (tem prioridade sobre variaveis de ambiente herdadas)
env_file = Path(__file__).resolve().parent.parent / ".env"
if env_file.exists():
    for linha in env_file.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if linha and not linha.startswith("#") and "=" in linha:
            chave, _, valor = linha.partition("=")
            os.environ[chave.strip()] = valor.strip()

DATABASE_URL = os.environ.get("DATABASE_URL", "")
if not DATABASE_URL:
    print("Erro: DATABASE_URL nao definida.")
    print("Crie o arquivo .env a partir do .env.example.")
    sys.exit(1)

try:
    import psycopg2
except ImportError:
    print("Erro: psycopg2-binary nao instalado. Execute: pip install psycopg2-binary")
    sys.exit(1)

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
arquivos = sorted(MIGRATIONS_DIR.glob("*.sql"))

if not arquivos:
    print("Nenhuma migration encontrada em supabase/migrations/")
    sys.exit(0)

try:
    con = psycopg2.connect(DATABASE_URL, sslmode="require")
    con.autocommit = False
except Exception as exc:
    print(f"Erro ao conectar ao banco: {exc}")
    sys.exit(1)

try:
    with con.cursor() as cur:
        # Tabela de controle no schema radar (apos migration 002)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS radar._migrations (
                nome        TEXT        PRIMARY KEY,
                aplicada_em TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)

        for arq in arquivos:
            nome = arq.stem
            cur.execute("SELECT 1 FROM radar._migrations WHERE nome = %s", (nome,))
            if cur.fetchone():
                print(f"  ja aplicada: {nome}")
                continue

            print(f"  aplicando:   {nome} ...", end=" ", flush=True)
            sql = arq.read_text(encoding="utf-8")
            cur.execute(sql)
            cur.execute("INSERT INTO radar._migrations (nome) VALUES (%s)", (nome,))
            print("OK")

    con.commit()
    print("\nMigrations concluidas.")
except Exception as exc:
    con.rollback()
    print(f"\nErro: {exc}")
    sys.exit(1)
finally:
    con.close()
