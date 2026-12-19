"""Porta de consulta ao banco do Radar. Uso exclusivo do Hermes (leitura)."""

import re
import sys
import time
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import duckdb

PASTA = Path(__file__).resolve().parent
BANCO = PASTA / "radar.duckdb"
LOCK = PASTA / "coleta.lock"
MAX_LINHAS = 30

# Funções do DuckDB que leem de arquivos externos — bloquear por segurança
_FUNCS_ARQUIVO = frozenset([
    "read_csv", "read_csv_auto", "scan_csv", "csv_scan",
    "read_parquet", "parquet_scan",
    "read_json", "read_json_auto",
    "read_text", "glob",
])


def abrir_banco():
    """Abre o banco em modo leitura. Tenta até 5 vezes com 2s de espera."""
    for tentativa in range(5):
        try:
            return duckdb.connect(str(BANCO), read_only=True)
        except Exception as exc:
            if tentativa >= 4:
                raise SystemExit(f"Banco indisponivel: {exc}")
            print(f"Banco ocupado, aguardando 2s... ({tentativa + 1}/5)")
            time.sleep(2)


def brl(valor):
    """Formata numero como moeda brasileira: R$ 1.234.567,89.
    Retorna 'nao informado' para None ou zero.
    """
    if valor is None or valor == "":
        return "nao informado"
    try:
        v = round(float(valor), 2)
    except (TypeError, ValueError):
        return str(valor)
    # Formata a parte inteira com separador de milhar (ponto no BR)
    partes = f"{v:.2f}".split(".")
    inteiro_fmt = f"{int(partes[0]):,}".replace(",", ".")
    return f"R$ {inteiro_fmt},{partes[1]}"


def _fmt(col, val):
    """Formata um valor para exibicao em texto simples.

    Controles de acesso documentados:
    - O banco e aberto com read_only=True: DuckDB rejeita automaticamente INSERT,
      UPDATE, DELETE, CREATE, DROP e qualquer escrita — controle positivo principal.
    - validar_sql() garante SELECT/WITH como primeira instrucao e bloqueia tabelas
      proibidas e funcoes de arquivo — defesa em profundidade.
    - Apenas uma instrucao e executada por chamada (sem ';' no SQL aceito).
    """
    if val is None:
        return "-"
    if col == "valor_estimado":
        return brl(val)
    # DuckDB retorna float (AVG) ou Decimal (SUM, MAX, MIN) para agregacoes numericas.
    # COUNT(*) retorna int — nao e formatado como moeda.
    # Apenas colunas cujo nome contem "valor" recebem formatacao monetaria.
    if isinstance(val, (float, Decimal)):
        if "valor" in col.lower():
            return brl(val)
        s = f"{round(float(val), 4):.4f}".rstrip("0").rstrip(".")
        return s.replace(".", ",")
    if isinstance(val, datetime):
        return val.strftime("%d/%m/%Y %H:%M")
    if isinstance(val, date):
        return val.strftime("%d/%m/%Y")
    return str(val)


def formatar_linha(row, colunas):
    partes = [f"{col}: {_fmt(col, val)}" for col, val in zip(colunas, row)]
    print(" | ".join(partes))


def validar_sql(sql):
    """Valida que o SQL e um SELECT ou WITH exclusivamente sobre a tabela ouro.

    Estrategia de allowlist + blocklist:
    - Primeira instrucao deve ser SELECT ou WITH.
    - Ponto-e-virgula no meio indica multiplas instrucoes (bloqueado).
    - Tabelas bronze e prata sao bloqueadas por palavra inteira.
    - Funcoes que leiam arquivos externos sao bloqueadas.
    """
    sql_clean = sql.strip().rstrip(";").strip()

    # Multiplas instrucoes
    if ";" in sql_clean:
        return False, "Multiplas instrucoes SQL nao sao permitidas."

    tokens = sql_clean.split()
    if not tokens:
        return False, "Consulta vazia."
    if tokens[0].upper() not in ("SELECT", "WITH"):
        return False, "Apenas SELECT ou WITH sao permitidos."

    # Remove literais de texto e comentarios para evitar falsos positivos
    sem_strings = re.sub(r"'[^']*'", " ", sql_clean, flags=re.DOTALL)
    sem_strings = re.sub(r'"[^"]*"', " ", sem_strings)
    sem_strings = re.sub(r"--[^\n]*", " ", sem_strings)
    sem_strings = re.sub(r"/\*.*?\*/", " ", sem_strings, flags=re.DOTALL)

    for tabela in ("bronze", "prata"):
        if re.search(rf"\b{tabela}\b", sem_strings, re.IGNORECASE):
            return False, f"Acesso a tabela '{tabela}' nao e permitido. Use apenas 'ouro'."

    if not re.search(r"\bouro\b", sem_strings, re.IGNORECASE):
        return False, "Consulta deve referenciar a tabela 'ouro'."

    for func in _FUNCS_ARQUIVO:
        if re.search(rf"\b{func}\b", sem_strings, re.IGNORECASE):
            return False, f"Funcao '{func}' nao e permitida."

    return True, ""


# ---------------------------------------------------------------------------
# comandos
# ---------------------------------------------------------------------------

def cmd_query(sql):
    ok, motivo = validar_sql(sql)
    if not ok:
        print(f"Recusado: {motivo}")
        sys.exit(1)

    con = abrir_banco()
    try:
        cur = con.execute(sql)
        colunas = [d[0] for d in cur.description]
        linhas = cur.fetchmany(MAX_LINHAS + 1)
        if not linhas:
            print("Nenhum resultado.")
            return
        excedeu = len(linhas) > MAX_LINHAS
        for linha in linhas[:MAX_LINHAS]:
            formatar_linha(linha, colunas)
        if excedeu:
            print(f"[Exibindo ate {MAX_LINHAS} linhas. Adicione filtros para refinar.]")
    except Exception as exc:
        print(f"Erro na consulta: {exc}")
        sys.exit(1)
    finally:
        con.close()


def cmd_resumo():
    """Editais publicados ontem, total por area e, nos destaques, o maior edital com link."""
    try:
        from areas import DESTAQUES
    except ImportError:
        DESTAQUES = []

    ontem = (date.today() - timedelta(days=1)).isoformat()

    con = abrir_banco()
    try:
        # Total por area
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
        print(f"Areas em destaque (ontem, {ontem}):")
        for area in DESTAQUES:
            qtd = con.execute(
                "SELECT COUNT(*) FROM ouro WHERE area = ? AND publicado_em = ?",
                [area, ontem]
            ).fetchone()[0]

            # So exibe "maior" se houver valor estimado nao nulo
            maior = con.execute("""
                SELECT objeto, valor_estimado, link
                FROM ouro
                WHERE area = ? AND publicado_em = ? AND valor_estimado IS NOT NULL
                ORDER BY valor_estimado DESC
                LIMIT 1
            """, [area, ontem]).fetchone()

            print(f"\n{area}: {qtd} edital(is) ontem")
            if maior and maior[2]:
                obj, val, link = maior
                print(f"  Maior: {(obj or '')[:100]}")
                print(f"  Valor: {brl(val)}")
                print(f"  Link:  {link}")
            else:
                print("  Sem editais com valor informado ontem.")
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
    """Data da ultima coleta, total de editais e situacao da trava."""
    if not BANCO.exists():
        print("Banco nao encontrado. Execute a coleta primeiro.")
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
        print(f"Ultima coleta: {ultima.strftime('%d/%m/%Y %H:%M')}")
    else:
        print("Ultima coleta: nenhuma")
    print(f"Total na bronze: {total_bronze} edital(is)")
    print(f"Total na ouro (divulgados): {total_ouro} edital(is)")

    if LOCK.exists():
        try:
            conteudo = LOCK.read_text(encoding="utf-8").strip()
            partes = conteudo.split(":", 1)
            iso = partes[1] if len(partes) == 2 and partes[0].isdigit() else conteudo
            inicio = datetime.fromisoformat(iso)
            minutos = int((datetime.now() - inicio).total_seconds() / 60)
            if minutos > 90:
                print(f"Aviso: coleta em andamento ha {minutos} min (possivelmente abandonada).")
            else:
                print(f"Coleta em andamento (iniciada ha {minutos} min).")
        except Exception:
            print("coleta.lock presente (estado desconhecido).")
    else:
        print("Sem coleta em andamento.")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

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
        print(f"Opcao desconhecida: {comando}")
        sys.exit(1)
    else:
        cmd_query(comando)


if __name__ == "__main__":
    main()
