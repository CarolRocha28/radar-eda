"""Porta de consulta ao banco do Radar. Uso exclusivo do Hermes (leitura)."""

import re
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb

PASTA = Path(__file__).resolve().parent
BANCO = PASTA / "radar.duckdb"
LOCK = PASTA / "coleta.lock"
MAX_LINHAS = 30


def abrir_banco():
    """Abre o banco em modo leitura. Tenta até 5 vezes com 2s de espera."""
    for tentativa in range(5):
        try:
            return duckdb.connect(str(BANCO), read_only=True)
        except Exception as exc:
            if tentativa >= 4:
                raise SystemExit(f"Banco indisponível: {exc}")
            print(f"Banco ocupado, aguardando 2s... ({tentativa + 1}/5)")
            time.sleep(2)


def brl(valor):
    """Formata número como moeda brasileira: R$ 1.234.567,89."""
    if valor is None or valor == "":
        return "não informado"
    try:
        v = float(valor)
    except (TypeError, ValueError):
        return str(valor)
    inteiro = int(v)
    centavos = round((v - inteiro) * 100)
    s = f"{inteiro:,}".replace(",", ".")
    return f"R$ {s},{centavos:02d}"


def formatar_linha(row, colunas):
    """Imprime uma linha com formatação básica."""
    partes = []
    for col, val in zip(colunas, row):
        if val is None:
            partes.append(f"{col}: —")
        elif col == "valor_estimado":
            partes.append(f"{col}: {brl(val)}")
        elif isinstance(val, (datetime, date)):
            partes.append(f"{col}: {val.strftime('%d/%m/%Y')}")
        else:
            partes.append(f"{col}: {val}")
    print(" | ".join(partes))


def validar_sql(sql):
    """Aceita só SELECT ou WITH, apenas sobre a tabela ouro."""
    tokens = sql.strip().split()
    if not tokens:
        return False, "Consulta vazia."
    inicio = tokens[0].upper()
    if inicio not in ("SELECT", "WITH"):
        return False, "Apenas SELECT ou WITH são permitidos."

    # Remove literais de texto para evitar falsos positivos
    sem_strings = re.sub(r"'[^']*'", " ", sql, flags=re.IGNORECASE)
    sem_strings = re.sub(r'"[^"]*"', " ", sem_strings)

    for tabela in ("bronze", "prata"):
        if re.search(rf"\b{tabela}\b", sem_strings, re.IGNORECASE):
            return False, f"Acesso à tabela '{tabela}' não permitido. Use apenas 'ouro'."

    return True, ""


def cmd_query(sql):
    ok, motivo = validar_sql(sql)
    if not ok:
        print(f"Recusado: {motivo}")
        sys.exit(1)

    con = abrir_banco()
    try:
        cur = con.execute(sql)
        colunas = [d[0] for d in cur.description]
        linhas = cur.fetchmany(MAX_LINHAS)
        if not linhas:
            print("Nenhum resultado.")
            return
        for linha in linhas:
            formatar_linha(linha, colunas)
        if len(linhas) == MAX_LINHAS:
            print(f"[Exibindo até {MAX_LINHAS} linhas. Adicione filtros para refinar.]")
    except Exception as exc:
        print(f"Erro na consulta: {exc}")
        sys.exit(1)
    finally:
        con.close()


def cmd_resumo():
    """Editais publicados ontem, total por área e destaques com maior edital."""
    try:
        from areas import DESTAQUES
    except ImportError:
        DESTAQUES = []

    ontem = (date.today() - timedelta(days=1)).isoformat()

    con = abrir_banco()
    try:
        # Total por área
        rows = con.execute("""
            SELECT area, COUNT(*) AS total
            FROM ouro
            WHERE publicado_em = ?
            GROUP BY area
            ORDER BY total DESC
        """, [ontem]).fetchall()

        total = sum(r[1] for r in rows)
        print(f"Editais publicados em {ontem}: {total}")
        for area, qtd in rows:
            print(f"  {area}: {qtd}")

        if not DESTAQUES:
            return

        print()
        print("Áreas em destaque (base completa):")
        for area in DESTAQUES:
            qtd = con.execute(
                "SELECT COUNT(*) FROM ouro WHERE area = ? AND publicado_em = ?",
                [area, ontem]
            ).fetchone()[0]

            maior = con.execute("""
                SELECT objeto, valor_estimado, link
                FROM ouro
                WHERE area = ? AND publicado_em = ?
                ORDER BY valor_estimado DESC NULLS LAST
                LIMIT 1
            """, [area, ontem]).fetchone()

            print(f"\n{area}: {qtd} edital(is) ontem")
            if maior and maior[2]:
                obj, val, link = maior
                print(f"  Maior: {(obj or '')[:100]}")
                print(f"  Valor: {brl(val)}")
                print(f"  Link:  {link}")
            else:
                print("  Sem editais com link disponível ontem.")
    finally:
        con.close()


def cmd_esquema():
    """Lista as colunas da tabela ouro."""
    con = abrir_banco()
    try:
        colunas = con.execute("DESCRIBE ouro").fetchall()
        print("Colunas da tabela ouro:")
        for col in colunas:
            print(f"  {col[0]}: {col[1]}")
    finally:
        con.close()


def cmd_status():
    """Data da última coleta, total de editais e situação da trava."""
    if not BANCO.exists():
        print("Banco não encontrado. Execute a coleta primeiro.")
        return

    con = abrir_banco()
    try:
        try:
            ultima, total_bronze = con.execute(
                "SELECT MAX(coletado_em), COUNT(*) FROM bronze"
            ).fetchone()
        except Exception:
            ultima, total_bronze = None, 0

        try:
            total_ouro = con.execute("SELECT COUNT(*) FROM ouro").fetchone()[0]
        except Exception:
            total_ouro = 0
    finally:
        con.close()

    if ultima:
        print(f"Última coleta: {ultima.strftime('%d/%m/%Y %H:%M')}")
    else:
        print("Última coleta: nenhuma")
    print(f"Total na bronze: {total_bronze} edital(is)")
    print(f"Total na ouro (divulgados): {total_ouro} edital(is)")

    if LOCK.exists():
        try:
            inicio = datetime.fromisoformat(LOCK.read_text(encoding="utf-8").strip())
            minutos = int((datetime.now() - inicio).total_seconds() / 60)
            if minutos > 90:
                print(f"Aviso: coleta em andamento há {minutos} min (possivelmente abandonada).")
            else:
                print(f"Coleta em andamento (iniciada há {minutos} min).")
        except Exception:
            print("coleta.lock presente (estado desconhecido).")
    else:
        print("Sem coleta em andamento.")


def main():
    if len(sys.argv) < 2:
        print("Uso:")
        print('  python consultar.py "SELECT ..."')
        print("  python consultar.py --resumo")
        print("  python consultar.py --esquema")
        print("  python consultar.py --status")
        sys.exit(1)

    comando = sys.argv[1]

    if comando == "--resumo":
        cmd_resumo()
    elif comando == "--esquema":
        cmd_esquema()
    elif comando == "--status":
        cmd_status()
    elif comando.startswith("--"):
        print(f"Opção desconhecida: {comando}")
        sys.exit(1)
    else:
        cmd_query(comando)


if __name__ == "__main__":
    main()
