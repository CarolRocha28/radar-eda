"""Coleta editais do PNCP e grava na camada bronze do radar.duckdb."""

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import urllib3

import duckdb
import requests

# O PNCP usa certificado que não cobre o hostname raiz; verificação SSL desativada.
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

PASTA = Path(__file__).resolve().parent
BANCO = PASTA / "radar.duckdb"
LOCK = PASTA / "coleta.lock"
BUSCAS = PASTA / "buscas.txt"
PIPELINE = PASTA / "pipeline.py"

UA = "RadarLicitacoes/1.0"
TIMEOUT = 60
MAX_PAGINAS = 300
MAX_DIAS = 7
MAX_BUSCAS_HORA = 3
ENDPOINT = "https://pncp.gov.br/api/consulta/v1/contratacoes/publicacao"


def buscas_recentes():
    """Conta quantas buscas ocorreram na última hora em buscas.txt."""
    if not BUSCAS.exists():
        return 0
    agora = datetime.now()
    total = 0
    for linha in BUSCAS.read_text(encoding="utf-8").splitlines():
        try:
            if (agora - datetime.fromisoformat(linha.strip())).total_seconds() < 3600:
                total += 1
        except ValueError:
            pass
    return total


def registrar_busca():
    with BUSCAS.open("a", encoding="utf-8") as f:
        f.write(datetime.now().isoformat() + "\n")


def checar_trava():
    """Retorna True se há trava ativa. Avisa e apaga se abandonada (> 90 min)."""
    if not LOCK.exists():
        return False
    try:
        inicio = datetime.fromisoformat(LOCK.read_text(encoding="utf-8").strip())
        if (datetime.now() - inicio).total_seconds() > 90 * 60:
            print("Aviso: trava abandonada (mais de 90 minutos). Apagando e continuando.")
            LOCK.unlink()
            return False
    except Exception:
        pass
    return True


def criar_trava():
    LOCK.write_text(datetime.now().isoformat(), encoding="utf-8")


def apagar_trava():
    if LOCK.exists():
        LOCK.unlink()


def criar_bronze(con):
    con.execute("""
        CREATE TABLE IF NOT EXISTS bronze (
            id_pncp     TEXT PRIMARY KEY,
            json        TEXT NOT NULL,
            uf_busca    TEXT NOT NULL,
            coletado_em TIMESTAMP NOT NULL
        )
    """)


def buscar_pagina(sessao, modalidade, uf, data_ini, data_fim, pagina):
    """Busca uma página. Retorna (registros, total_paginas). Levanta em falha definitiva."""
    params = {
        "dataInicial": data_ini,
        "dataFinal": data_fim,
        "codigoModalidadeContratacao": modalidade,
        "uf": uf,
        "pagina": pagina,
        "tamanhoPagina": 50,
    }
    esperas = [5, 10, 20]
    tentativa = 0
    while True:
        try:
            resp = sessao.get(ENDPOINT, params=params, timeout=TIMEOUT, verify=False)
            if resp.status_code == 204:
                return [], 0
            if resp.status_code == 429:
                after = resp.headers.get("Retry-After", "55")
                try:
                    secs = int(after)
                except ValueError:
                    try:
                        dt = datetime.strptime(after, "%a, %d %b %Y %H:%M:%S %Z")
                        secs = max(1, int((dt - datetime.utcnow()).total_seconds()))
                    except Exception:
                        secs = 55
                print(f"  429 – aguardando {secs}s...")
                time.sleep(secs)
                continue  # 429 não consume tentativa de erro
            resp.raise_for_status()
            dados = resp.json()
            if not dados or not dados.get("data"):
                return [], dados.get("totalPaginas", 0) if dados else 0
            return dados["data"], dados.get("totalPaginas", 1)
        except requests.RequestException as exc:
            if tentativa >= 3:
                raise
            espera = esperas[tentativa]
            print(f"  Falha ({exc}). Aguardando {espera}s (tentativa {tentativa + 1}/3).")
            time.sleep(espera)
            tentativa += 1


def coletar_modalidade(sessao, modalidade, uf, data_ini, data_fim, apenas_estimar=False):
    """Percorre todas as páginas de uma modalidade. Retorna lista de registros."""
    registros = []
    pagina = 1
    total_paginas = None
    paginas_tentadas = 0

    while True:
        if paginas_tentadas >= MAX_PAGINAS:
            print(f"  Limite de {MAX_PAGINAS} páginas atingido.")
            break

        dados, tp = buscar_pagina(sessao, modalidade, uf, data_ini, data_fim, pagina)
        paginas_tentadas += 1

        if total_paginas is None:
            total_paginas = tp

        if apenas_estimar:
            mins = max(1, (tp or 1) // 7)
            print(f"  Modalidade {modalidade}: ~{tp} página(s) estimada(s), ~{mins} min.")
            break

        registros.extend(dados)

        if not dados or pagina >= (total_paginas or 1):
            break

        pagina += 1
        time.sleep(1)

    return registros


def main():
    parser = argparse.ArgumentParser(description="Coleta editais do PNCP para o banco bronze.")
    parser.add_argument("--uf", required=True, help="Sigla da UF (ex: MG)")
    parser.add_argument("--dias", type=int, default=7,
                        help="Período em dias (máx 7 sem --diaria; padrão: 7)")
    parser.add_argument("--modalidades", default="6,8,4",
                        help="Modalidades separadas por vírgula (padrão: 6,8,4)")
    parser.add_argument("--estimar", action="store_true",
                        help="Estima sem coletar: lê apenas a primeira página de cada modalidade")
    parser.add_argument("--diaria", action="store_true",
                        help="Coleta diária automatizada (remove limites de dias e buscas)")
    args = parser.parse_args()

    modalidades = [int(m.strip()) for m in args.modalidades.split(",")]

    # --- Estimativa: não registra busca, não usa lock ---
    if args.estimar:
        hoje = date.today()
        data_fim = hoje.strftime("%Y%m%d")
        data_ini = (hoje - timedelta(days=args.dias - 1)).strftime("%Y%m%d")
        print(f"Estimativa: UF={args.uf.upper()}, período {data_ini}–{data_fim}, "
              f"modalidades {modalidades}")
        sessao = requests.Session()
        sessao.headers["User-Agent"] = UA
        for mod in modalidades:
            coletar_modalidade(sessao, mod, args.uf.upper(), data_ini, data_fim,
                               apenas_estimar=True)
        return

    # --- Validações antes de registrar busca ---
    if not args.diaria and args.dias > MAX_DIAS:
        print(f"Erro: --dias máximo é {MAX_DIAS}. Use --diaria para coletar mais.")
        sys.exit(1)

    # Busca barrada pela trava não conta no limite
    if checar_trava():
        print("Coleta já em andamento (coleta.lock). Saindo.")
        sys.exit(0)

    if not args.diaria:
        if buscas_recentes() >= MAX_BUSCAS_HORA:
            print(f"Limite de {MAX_BUSCAS_HORA} buscas por hora atingido. Aguarde.")
            sys.exit(1)
        # Registra antes das chamadas: busca que falha ainda conta
        registrar_busca()

    criar_trava()
    saiu_com_erro = False

    try:
        hoje = date.today()
        data_fim = hoje.strftime("%Y%m%d")
        data_ini = (hoje - timedelta(days=args.dias - 1)).strftime("%Y%m%d")
        uf = args.uf.upper()
        print(f"Coletando: UF={uf}, período {data_ini}–{data_fim}, modalidades {modalidades}")

        sessao = requests.Session()
        sessao.headers["User-Agent"] = UA

        todos = []
        for mod in modalidades:
            print(f"Modalidade {mod}...")
            try:
                regs = coletar_modalidade(sessao, mod, uf, data_ini, data_fim)
                print(f"  {len(regs)} registro(s) recebido(s).")
                todos.extend(regs)
            except Exception as exc:
                print(f"  Erro definitivo na modalidade {mod}: {exc}")
                saiu_com_erro = True
                break

        # --- Gravação na bronze ---
        agora = datetime.now()
        novos = atualizados = sem_id = 0

        con = duckdb.connect(str(BANCO))
        try:
            criar_bronze(con)
            for reg in todos:
                id_pncp = reg.get("numeroControlePNCP")
                if not id_pncp:
                    sem_id += 1
                    continue
                json_str = json.dumps(reg, ensure_ascii=False)
                existe = con.execute(
                    "SELECT 1 FROM bronze WHERE id_pncp = ?", [id_pncp]
                ).fetchone()
                if existe:
                    con.execute(
                        "UPDATE bronze SET json = ?, uf_busca = ?, coletado_em = ? "
                        "WHERE id_pncp = ?",
                        [json_str, uf, agora, id_pncp]
                    )
                    atualizados += 1
                else:
                    con.execute(
                        "INSERT INTO bronze VALUES (?, ?, ?, ?)",
                        [id_pncp, json_str, uf, agora]
                    )
                    novos += 1
        finally:
            con.close()

        partes = [f"Vieram: {len(todos)}", f"Novos: {novos}", f"Atualizados: {atualizados}"]
        if sem_id:
            partes.append(f"Sem id_pncp (ignorados): {sem_id}")
        print("\n" + " | ".join(partes))

        # --- Chama pipeline ainda com a trava ---
        if PIPELINE.exists():
            print("Rodando pipeline.py...")
            env = os.environ.copy()
            env["RADAR_COLETA"] = "1"
            subprocess.run([sys.executable, str(PIPELINE)], env=env)
        else:
            print("pipeline.py não encontrado; pulando reconstrução das camadas.")

    finally:
        apagar_trava()

    if saiu_com_erro:
        sys.exit(1)


if __name__ == "__main__":
    main()
