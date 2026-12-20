"""Porta de consulta ao banco do Radar. Uso exclusivo do Hermes (leitura)."""

from __future__ import annotations

import re
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from db import conectar_leitura

MAX_LINHAS = 30

_BRT = ZoneInfo("America/Sao_Paulo")

# Funcoes PostgreSQL que acessam recursos externos ou causam efeitos colaterais
_FUNCS_BLOQUEADAS = frozenset([
    "pg_read_file", "pg_read_binary_file", "pg_ls_dir", "pg_stat_file",
    "pg_sleep", "dblink", "lo_import", "lo_export",
])


def _abrir():
    """Abre conexao de leitura com search_path=radar para que 'ouro' resolva sem prefixo."""
    return conectar_leitura()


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
    partes = f"{v:.2f}".split(".")
    inteiro_fmt = f"{int(partes[0]):,}".replace(",", ".")
    return f"R$ {inteiro_fmt},{partes[1]}"


def _fmt(col, val):
    """Formata um valor para exibicao em texto simples.

    Controles de acesso documentados:
    - A conexao usa o usuario radar_leitor (somente leitura): o Postgres rejeita
      automaticamente INSERT, UPDATE, DELETE, CREATE, DROP e qualquer escrita.
    - validar_sql() garante SELECT/WITH como primeira instrucao e bloqueia tabelas
      proibidas e funcoes perigosas — defesa em profundidade.
    - Apenas uma instrucao e executada por chamada (sem ';' no SQL aceito).
    """
    if val is None:
        return "-"
    if col == "valor_estimado":
        return brl(val)
    if isinstance(val, (float, Decimal)):
        if "valor" in col.lower():
            return brl(val)
        # Decimal preserva precisao total; float usa formatacao padrao
        if isinstance(val, Decimal):
            s = format(round(val, 4), "f").rstrip("0").rstrip(".")
        else:
            s = f"{round(val, 4):.4f}".rstrip("0").rstrip(".")
        return s.replace(".", ",")
    if isinstance(val, datetime):
        return val.astimezone(_BRT).strftime("%d/%m/%Y %H:%M")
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
    - Funcoes que causam efeitos colaterais ou leem recursos externos sao bloqueadas.
    """
    sql_clean = sql.strip().rstrip(";").strip()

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

    for func in _FUNCS_BLOQUEADAS:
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

    con = _abrir()
    try:
        with con.cursor() as cur:
            cur.execute(sql)
            colunas = [d.name for d in cur.description]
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

    ontem = (datetime.now(_BRT) - timedelta(days=1)).date()

    con = _abrir()
    try:
        with con.cursor() as cur:
            cur.execute("""
                SELECT area, COUNT(*) AS total
                FROM radar.ouro
                WHERE publicado_em = %s
                GROUP BY area
                ORDER BY total DESC
            """, (ontem,))
            rows = cur.fetchall()

        total = sum(r[1] for r in rows)
        print(f"Editais publicados em {ontem.strftime('%d/%m/%Y')}: {total}")
        for area, qtd in rows:
            print(f"  {area}: {qtd}")

        if not DESTAQUES:
            return

        print()
        print(f"Areas em destaque (ontem, {ontem.strftime('%d/%m/%Y')}):")
        for area in DESTAQUES:
            with con.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) FROM radar.ouro WHERE area = %s AND publicado_em = %s",
                    (area, ontem),
                )
                qtd = cur.fetchone()[0]

                cur.execute("""
                    SELECT objeto, valor_estimado, link
                    FROM radar.ouro
                    WHERE area = %s AND publicado_em = %s AND valor_estimado IS NOT NULL
                    ORDER BY valor_estimado DESC
                    LIMIT 1
                """, (area, ontem))
                maior = cur.fetchone()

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
    con = _abrir()
    try:
        with con.cursor() as cur:
            cur.execute("""
                SELECT column_name, data_type
                FROM information_schema.columns
                WHERE table_schema = 'radar' AND table_name = 'ouro'
                ORDER BY ordinal_position
            """)
            colunas = cur.fetchall()
        print("Colunas da tabela ouro:")
        for col in colunas:
            print(f"  {col[0]}: {col[1]}")
    finally:
        con.close()


def cmd_status():
    """Ultima coleta, total de editais e situacao atual."""
    con = _abrir()
    try:
        with con.cursor() as cur:
            # Ultima coleta bem-sucedida
            cur.execute("""
                SELECT uf, inicio, novos, atualizados, paginas
                FROM radar.coletas WHERE status = 'ok'
                ORDER BY inicio DESC LIMIT 1
            """)
            ultima_ok = cur.fetchone()

            # Ultima tentativa (qualquer status)
            cur.execute("""
                SELECT uf, inicio, status, erro
                FROM radar.coletas
                ORDER BY inicio DESC LIMIT 1
            """)
            ultima = cur.fetchone()

            # Total na ouro + intervalo de publicacoes disponivel
            cur.execute("""
                SELECT COUNT(*), MIN(publicado_em), MAX(publicado_em) FROM radar.ouro
            """)
            total_ouro, pub_min, pub_max = cur.fetchone()

            # Coleta em andamento?
            cur.execute("""
                SELECT uf, inicio FROM radar.coletas
                WHERE status = 'rodando' AND inicio > now() - interval '90 minutes'
                LIMIT 1
            """)
            rodando = cur.fetchone()
    finally:
        con.close()

    # Caso especial: radar.coletas vazia mas ouro tem dados migrados
    if ultima is None:
        if total_ouro:
            print(f"Base disponivel: {total_ouro:,} editais migrados da base historica.")
            if pub_min and pub_max:
                print(f"  Publicacoes de {pub_min.strftime('%d/%m/%Y')} "
                      f"a {pub_max.strftime('%d/%m/%Y')}")
            print("  Nenhuma coleta registrada pelo novo coletor PostgreSQL.")
        else:
            print("Base sem dados. Execute a coleta primeiro.")
        print("Sem coleta em andamento.")
        return

    # Ultima coleta bem-sucedida
    if ultima_ok:
        uf_col, inicio, novos, atualizados, paginas = ultima_ok
        inicio_br = inicio.astimezone(_BRT) if inicio.tzinfo else inicio
        print(f"Ultima coleta ok: {inicio_br.strftime('%d/%m/%Y %H:%M')} (UF: {uf_col})")
        if novos is not None:
            print(f"  Novos: {novos} | Atualizados: {atualizados} | Paginas: {paginas}")
    else:
        print("Ultima coleta ok: nenhuma")

    # Ultima tentativa se foi erro
    if ultima and ultima[2] == "erro":
        uf_col, inicio, _, erro = ultima
        inicio_br = inicio.astimezone(_BRT) if inicio.tzinfo else inicio
        print(f"Ultima tentativa: {inicio_br.strftime('%d/%m/%Y %H:%M')} (UF: {uf_col}) — ERRO")
        if erro:
            print(f"  Erro: {erro[:120]}")

    print(f"Total na ouro (divulgados): {total_ouro:,} edital(is)")
    if pub_min and pub_max:
        print(f"  Publicacoes de {pub_min.strftime('%d/%m/%Y')} "
              f"a {pub_max.strftime('%d/%m/%Y')}")

    if rodando:
        uf_col, inicio = rodando
        minutos = int((datetime.now(_BRT) - inicio.astimezone(_BRT)).total_seconds() / 60)
        print(f"Coleta em andamento: UF={uf_col}, iniciada ha {minutos} min.")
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
