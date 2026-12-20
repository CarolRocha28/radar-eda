"""Migra a bronze do radar.duckdb e do bronze_base.parquet para radar.bronze no Supabase.

Uso:
    python migrar_duckdb.py
    python migrar_duckdb.py --duckdb outro/caminho.duckdb --parquet outro/base.parquet

Pode ser rodado varias vezes sem duplicar dados: o upsert por id_pncp
mantem sempre o registro com coletado_em mais recente.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

import duckdb

from db import conectar

PASTA = Path(__file__).resolve().parent


# ---------------------------------------------------------------------------
# Leitura das fontes
# ---------------------------------------------------------------------------

def ler_duckdb(caminho: Path) -> list[tuple]:
    """Le todos os registros de bronze no DuckDB. Retorna lista de tuplas."""
    if not caminho.exists():
        print(f"  {caminho.name} nao encontrado — pulando.")
        return []
    con = duckdb.connect(str(caminho), read_only=True)
    try:
        return con.execute(
            "SELECT id_pncp, json, uf_busca, coletado_em FROM bronze"
        ).fetchall()
    except Exception as exc:
        print(f"  Erro ao ler DuckDB: {exc}")
        return []
    finally:
        con.close()


def ler_parquet(caminho: Path) -> list[tuple]:
    """Le todos os registros do parquet via DuckDB. Retorna lista de tuplas."""
    if not caminho.exists():
        print(f"  {caminho.name} nao encontrado — pulando.")
        return []
    con = duckdb.connect()
    try:
        p = str(caminho.resolve()).replace("\\", "/")
        return con.execute(
            f"SELECT id_pncp, json, uf_busca, coletado_em FROM read_parquet('{p}')"
        ).fetchall()
    except Exception as exc:
        print(f"  Erro ao ler parquet: {exc}")
        return []
    finally:
        con.close()


# ---------------------------------------------------------------------------
# Mesclagem e upsert
# ---------------------------------------------------------------------------

def _utc(ts: object) -> datetime | None:
    """Garante datetime com fuso UTC, ou None."""
    if ts is None:
        return None
    if isinstance(ts, datetime):
        return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
    return ts


def mesclar(duckdb_rows: list[tuple], parquet_rows: list[tuple]) -> list[tuple]:
    """Combina as duas fontes mantendo o registro com coletado_em mais recente."""
    merged: dict[str, tuple] = {}
    for row in duckdb_rows + parquet_rows:
        id_pncp, json_str, uf_busca, coletado_em = row
        if not id_pncp:
            continue
        ts = _utc(coletado_em)
        registro = (id_pncp, str(json_str), uf_busca, ts)
        if id_pncp not in merged:
            merged[id_pncp] = registro
        else:
            ts_atual = merged[id_pncp][3]
            if ts and (ts_atual is None or ts > ts_atual):
                merged[id_pncp] = registro
    return list(merged.values())


def upsert_bronze(con: object, registros: list[tuple]) -> None:
    """Upsert em lotes de 500. Atualiza so se coletado_em for mais recente."""
    if not registros:
        return
    sql = """
        INSERT INTO radar.bronze (id_pncp, json, uf_busca, coletado_em)
        VALUES (%s, %s::jsonb, %s, %s)
        ON CONFLICT (id_pncp) DO UPDATE SET
            json        = EXCLUDED.json,
            uf_busca    = EXCLUDED.uf_busca,
            coletado_em = EXCLUDED.coletado_em
        WHERE EXCLUDED.coletado_em > radar.bronze.coletado_em
    """
    with con.cursor() as cur:
        for i in range(0, len(registros), 500):
            cur.executemany(sql, registros[i : i + 500])
    con.commit()


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Migra bronze DuckDB/Parquet para radar.bronze no Supabase."
    )
    parser.add_argument(
        "--duckdb", default=str(PASTA / "radar.duckdb"),
        help="Caminho do radar.duckdb (padrao: radar.duckdb na pasta do script)"
    )
    parser.add_argument(
        "--parquet", default=str(PASTA / "bronze_base.parquet"),
        help="Caminho do bronze_base.parquet (padrao: bronze_base.parquet na pasta do script)"
    )
    args = parser.parse_args()

    print("Lendo fontes...")
    rows_duck = ler_duckdb(Path(args.duckdb))
    rows_parquet = ler_parquet(Path(args.parquet))

    print(f"  DuckDB:  {len(rows_duck):,} registros")
    print(f"  Parquet: {len(rows_parquet):,} registros")

    ids_duck = {r[0] for r in rows_duck if r[0]}
    ids_parquet = {r[0] for r in rows_parquet if r[0]}
    print(f"  IDs presentes nas duas fontes: {len(ids_duck & ids_parquet):,}")

    registros = mesclar(rows_duck, rows_parquet)
    print(f"  Apos mesclar (sem duplicatas): {len(registros):,}")

    if not registros:
        print("\nNenhum registro para migrar.")
        return

    con = conectar()
    try:
        with con.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM radar.bronze")
            antes = cur.fetchone()[0]
        print(f"\nradar.bronze antes:  {antes:,}")

        upsert_bronze(con, registros)

        with con.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM radar.bronze")
            depois = cur.fetchone()[0]
        print(f"radar.bronze depois: {depois:,}")
        print(f"Diferenca: +{depois - antes:,} inseridos | {len(registros) - (depois - antes):,} ja existiam ou mais antigos")
    finally:
        con.close()

    print("\nMigracao concluida.")


if __name__ == "__main__":
    main()
