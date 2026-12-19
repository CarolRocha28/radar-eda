"""Exporta a camada ouro para dados/ouro.csv (UTF-8, virgula, ponto decimal)."""

import csv
import sys
import time
from datetime import date, datetime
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
                raise SystemExit(f"Banco indisponivel: {exc}")
            print(f"Banco ocupado, aguardando 2s... ({tentativa + 1}/5)")
            time.sleep(2)


def formatar(val):
    """Converte valor para string CSV: datas em ISO, decimais com ponto, None vira ''."""
    if val is None:
        return ""
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(val, date):
        return val.strftime("%Y-%m-%d")
    return str(val)


def main():
    if not BANCO.exists():
        print("Banco nao encontrado. Execute a coleta primeiro.")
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
        # QUOTE_ALL garante que campos com quebras de linha, virgulas ou aspas
        # sejam sempre delimitados, facilitando a importacao no Power BI.
        writer = csv.writer(f, delimiter=",", quoting=csv.QUOTE_ALL)
        writer.writerow(colunas)
        for linha in linhas:
            writer.writerow(formatar(v) for v in linha)

    print(f"Exportado: {len(linhas)} edital(is) -> {DESTINO}")

    # Validacao rapida
    total_ouro = linhas.__len__()
    with open(DESTINO, encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        cabecalho = next(reader)
        total_csv = sum(1 for _ in reader)

    if total_csv == total_ouro:
        print(f"Validacao OK: {total_csv} linhas no CSV = {total_ouro} registros na ouro.")
    else:
        print(f"ATENCAO: CSV tem {total_csv} linhas mas ouro tem {total_ouro} registros!")
        sys.exit(1)


if __name__ == "__main__":
    main()
