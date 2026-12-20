"""Exporta a camada ouro para dados/ouro.csv (UTF-8, virgula, ponto decimal)."""

from __future__ import annotations

import csv
import sys
from datetime import date, datetime
from pathlib import Path

from db import conectar_leitura

PASTA = Path(__file__).resolve().parent
DESTINO = PASTA / "dados" / "ouro.csv"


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
    DESTINO.parent.mkdir(parents=True, exist_ok=True)

    con = conectar_leitura()
    try:
        with con.cursor() as cur:
            cur.execute("SELECT * FROM radar.ouro ORDER BY publicado_em DESC, id_pncp")
            colunas = [d.name for d in cur.description]
            linhas = cur.fetchall()
    finally:
        con.close()

    # Escrita atomica: grava em arquivo temporario e renomeia ao final.
    # Garante que o CSV existente nao seja corrompido em caso de erro.
    tmp = DESTINO.with_suffix(".tmp")
    try:
        with tmp.open("w", encoding="utf-8", newline="") as f:
            # QUOTE_ALL garante que campos com quebras de linha, virgulas ou aspas
            # sejam sempre delimitados, facilitando a importacao no Power BI.
            writer = csv.writer(f, delimiter=",", quoting=csv.QUOTE_ALL)
            writer.writerow(colunas)
            for linha in linhas:
                writer.writerow(formatar(v) for v in linha)
        tmp.replace(DESTINO)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise

    print(f"Exportado: {len(linhas)} edital(is) -> {DESTINO}")

    # Validacao rapida: releitura do CSV para confirmar integridade
    total_ouro = len(linhas)
    with DESTINO.open(encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        next(reader)  # cabecalho
        total_csv = sum(1 for _ in reader)

    if total_csv == total_ouro:
        print(f"Validacao OK: {total_csv} linhas no CSV = {total_ouro} registros na ouro.")
    else:
        print(f"ATENCAO: CSV tem {total_csv} linhas mas ouro tem {total_ouro} registros!")
        sys.exit(1)


if __name__ == "__main__":
    main()
