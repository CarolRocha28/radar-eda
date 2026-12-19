"""Exporta a camada ouro para dados/ouro.csv (UTF-8, vírgula, ponto decimal)."""

import csv
import sys
import time
from pathlib import Path

import duckdb

PASTA = Path(__file__).resolve().parent
BANCO = PASTA / "radar.duckdb"
DESTINO = PASTA / "dados" / "ouro.csv"


def abrir_banco():
    for tentativa in range(5):
        try:
            return duckdb.connect(str(BANCO), read_only=True)
        except Exception as exc:
            if tentativa >= 4:
                raise SystemExit(f"Banco indisponível: {exc}")
            print(f"Banco ocupado, aguardando 2s... ({tentativa + 1}/5)")
            time.sleep(2)


def main():
    if not BANCO.exists():
        print("Banco não encontrado. Execute a coleta primeiro.")
        sys.exit(1)

    DESTINO.parent.mkdir(parents=True, exist_ok=True)

    con = abrir_banco()
    try:
        cur = con.execute("SELECT * FROM ouro ORDER BY publicado_em DESC, id_pncp")
        colunas = [d[0] for d in cur.description]
        linhas = cur.fetchall()
    finally:
        con.close()

    with DESTINO.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, delimiter=",", quoting=csv.QUOTE_MINIMAL)
        writer.writerow(colunas)
        for linha in linhas:
            # Converte decimais para string com ponto (padrão CSV / Power BI)
            writer.writerow(
                (str(v) if v is not None else "") for v in linha
            )

    print(f"Exportado: {len(linhas)} edital(is) -> {DESTINO}")


if __name__ == "__main__":
    main()
