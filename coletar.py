"""Coleta editais do PNCP e grava na camada bronze do radar.duckdb."""

import argparse
import json
import os
import ssl
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
import requests
from requests.adapters import HTTPAdapter

PASTA = Path(__file__).resolve().parent
BANCO = PASTA / "radar.duckdb"
LOCK = PASTA / "coleta.lock"
BUSCAS = PASTA / "buscas.txt"
PIPELINE = PASTA / "pipeline.py"

UA = "RadarLicitacoes/1.0"
TIMEOUT = 60
MAX_PAGINAS = 300   # por execução inteira, contando tentativas de todas as modalidades
MAX_DIAS = 7
MAX_BUSCAS_HORA = 3
ENDPOINT = "https://pncp.gov.br/api/consulta/v1/contratacoes/publicacao"


class _AdaptadorPNCP(HTTPAdapter):
    """Mantém verificação da cadeia de CA mas dispensa validação de hostname.

    O servidor do PNCP apresenta certificado para 'www.pncp.gov.br' enquanto
    a API fica em 'pncp.gov.br' — erro de configuração do servidor, não do cliente.
    assert_hostname=False instrui o urllib3 a aceitar o hostname;
    verify_mode permanece CERT_REQUIRED para que a CA ainda seja verificada.
    """
    def init_poolmanager(self, *args, **kwargs):
        ctx = ssl.create_default_context()
        ctx.check_hostname = False          # ssl module
        kwargs["ssl_context"] = ctx
        kwargs["assert_hostname"] = False   # urllib3
        super().init_poolmanager(*args, **kwargs)

    def proxy_manager_for(self, proxy, **proxy_kwargs):
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        proxy_kwargs["ssl_context"] = ctx
        proxy_kwargs["assert_hostname"] = False
        return super().proxy_manager_for(proxy, **proxy_kwargs)


def _nova_sessao():
    s = requests.Session()
    s.headers["User-Agent"] = UA
    s.mount("https://", _AdaptadorPNCP())
    return s


# ---------------------------------------------------------------------------
# buscas.txt e coleta.lock
# ---------------------------------------------------------------------------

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
    """Cria coleta.lock atomicamente. Levanta FileExistsError se já existir."""
    fd = os.open(str(LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        os.write(fd, datetime.now().isoformat().encode("utf-8"))
    finally:
        os.close(fd)


def apagar_trava():
    if LOCK.exists():
        LOCK.unlink()


# ---------------------------------------------------------------------------
# banco
# ---------------------------------------------------------------------------

def criar_bronze(con):
    con.execute("""
        CREATE TABLE IF NOT EXISTS bronze (
            id_pncp     TEXT PRIMARY KEY,
            json        TEXT NOT NULL,
            uf_busca    TEXT NOT NULL,
            coletado_em TIMESTAMP NOT NULL
        )
    """)


def salvar_lote(registros, uf, agora):
    """Grava um lote de registros na bronze. Retorna (novos, atualizados, sem_id)."""
    novos = atualizados = sem_id = 0
    with duckdb.connect(str(BANCO)) as con:
        criar_bronze(con)
        for reg in registros:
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
                    "UPDATE bronze SET json = ?, uf_busca = ?, coletado_em = ? WHERE id_pncp = ?",
                    [json_str, uf, agora, id_pncp]
                )
                atualizados += 1
            else:
                con.execute(
                    "INSERT INTO bronze VALUES (?, ?, ?, ?)",
                    [id_pncp, json_str, uf, agora]
                )
                novos += 1
    return novos, atualizados, sem_id


# ---------------------------------------------------------------------------
# coleta de páginas
# ---------------------------------------------------------------------------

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
            resp = sessao.get(ENDPOINT, params=params, timeout=TIMEOUT)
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
                continue  # 429 não consume tentativa de erro normal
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


# ---------------------------------------------------------------------------
# modos de operação
# ---------------------------------------------------------------------------

def modo_estimativa(sessao, uf, data_ini, data_fim, modalidades):
    """Lê só a primeira página de cada modalidade e exibe estimativa. Nada é gravado."""
    total_pags = 0
    for mod in modalidades:
        _, tp = buscar_pagina(sessao, mod, uf, data_ini, data_fim, 1)
        tp = tp or 0
        mins = max(1, tp // 7)
        print(f"  Modalidade {mod}: ~{tp} pag., ~{mins} min.")
        total_pags += tp
    total_mins = max(1, total_pags // 7)
    print(f"  Total: ~{total_pags} pag., ~{total_mins} min. estimados.")


def modo_coleta(sessao, uf, data_ini, data_fim, modalidades):
    """Coleta todos os registros progressivamente e os grava na bronze.

    Retorna (vieram, novos, atualizados, sem_id, saiu_com_erro).
    A trava deve ter sido criada antes de chamar esta função.
    O limite de 300 páginas é global (todas as modalidades somadas).
    O intervalo de 1 segundo vale entre TODAS as requisições, inclusive ao mudar modalidade.
    """
    agora = datetime.now()
    paginas_tentadas = 0  # contador global por execução
    vieram = novos_total = atualizados_total = sem_id_total = 0
    saiu_com_erro = False
    primeira_req = True

    for mod in modalidades:
        print(f"Modalidade {mod}...")
        pagina = 1
        total_paginas = None

        while True:
            if paginas_tentadas >= MAX_PAGINAS:
                print(f"Limite de {MAX_PAGINAS} paginas por execucao atingido.")
                return vieram, novos_total, atualizados_total, sem_id_total, saiu_com_erro

            # Intervalo de 1s entre TODAS as requisições (inclusive mudança de modalidade)
            if not primeira_req:
                time.sleep(1)
            primeira_req = False

            try:
                dados, tp = buscar_pagina(sessao, mod, uf, data_ini, data_fim, pagina)
            except Exception as exc:
                print(f"  Erro definitivo na pagina {pagina}: {exc}")
                saiu_com_erro = True
                paginas_tentadas += 1
                break  # passa para próxima modalidade (mantém o que foi gravado)

            paginas_tentadas += 1

            if total_paginas is None:
                total_paginas = tp

            if dados:
                vieram += len(dados)
                n, a, s = salvar_lote(dados, uf, agora)
                novos_total += n
                atualizados_total += a
                sem_id_total += s

            if not dados or pagina >= (total_paginas or 1):
                print(f"  {vieram} reg. acumulados ate aqui.")
                break

            pagina += 1

    return vieram, novos_total, atualizados_total, sem_id_total, saiu_com_erro


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Coleta editais do PNCP para o banco bronze.")
    parser.add_argument("--uf", required=True, help="Sigla da UF (ex: MG)")
    parser.add_argument("--dias", type=int, default=7,
                        help="Periodo em dias (max 7 sem --diaria; padrao: 7)")
    parser.add_argument("--modalidades", default="6,8,4",
                        help="Modalidades separadas por virgula (padrao: 6,8,4)")
    parser.add_argument("--estimar", action="store_true",
                        help="Estima sem coletar: le apenas a primeira pagina de cada modalidade")
    parser.add_argument("--diaria", action="store_true",
                        help="Coleta diaria automatizada (remove limites de dias e buscas)")
    args = parser.parse_args()

    if not args.uf.isalpha() or len(args.uf) != 2:
        print("Erro: --uf deve ter exatamente 2 letras (ex: MG, SP).")
        sys.exit(1)

    if args.dias < 1:
        print("Erro: --dias deve ser pelo menos 1.")
        sys.exit(1)

    try:
        modalidades = [int(m.strip()) for m in args.modalidades.split(",")]
    except ValueError:
        print("Erro: --modalidades deve conter numeros inteiros separados por virgula.")
        sys.exit(1)

    uf = args.uf.upper()
    hoje = date.today()
    data_fim = hoje.strftime("%Y%m%d")
    data_ini = (hoje - timedelta(days=args.dias - 1)).strftime("%Y%m%d")

    # --- Estimativa: sem busca registrada, sem lock ---
    if args.estimar:
        print(f"Estimativa: UF={uf}, periodo {data_ini}-{data_fim}, modalidades {modalidades}")
        modo_estimativa(_nova_sessao(), uf, data_ini, data_fim, modalidades)
        return

    # --- Validações (antes de registrar busca) ---
    if not args.diaria and args.dias > MAX_DIAS:
        print(f"Erro: --dias maximo e {MAX_DIAS}. Use --diaria para coletar mais.")
        sys.exit(1)

    # Busca barrada pela trava nao conta no limite
    if checar_trava():
        print("Coleta ja em andamento (coleta.lock). Saindo.")
        sys.exit(0)

    if not args.diaria:
        if buscas_recentes() >= MAX_BUSCAS_HORA:
            print(f"Limite de {MAX_BUSCAS_HORA} buscas por hora atingido. Aguarde.")
            sys.exit(1)
        # Registra antes das chamadas: busca que falha ainda conta
        registrar_busca()

    try:
        criar_trava()
    except FileExistsError:
        # Outra instancia criou o lock entre o checar_trava e o criar_trava
        print("Coleta ja em andamento (coleta.lock criado por outra instancia). Saindo.")
        sys.exit(0)

    saiu_com_erro = False
    try:
        print(f"Coletando: UF={uf}, periodo {data_ini}-{data_fim}, modalidades {modalidades}")
        vieram, novos, atualizados, sem_id, saiu_com_erro = modo_coleta(
            _nova_sessao(), uf, data_ini, data_fim, modalidades
        )

        partes = [f"Vieram: {vieram}", f"Novos: {novos}", f"Atualizados: {atualizados}"]
        if sem_id:
            partes.append(f"Sem id_pncp (ignorados): {sem_id}")
        print("\n" + " | ".join(partes))

        # Chama pipeline ainda com a trava
        if PIPELINE.exists():
            print("Rodando pipeline.py...")
            env = os.environ.copy()
            env["RADAR_COLETA"] = "1"
            resultado = subprocess.run([sys.executable, str(PIPELINE)], env=env)
            if resultado.returncode != 0:
                print(f"pipeline.py terminou com erro (codigo {resultado.returncode}).")
                saiu_com_erro = True
        else:
            print("pipeline.py nao encontrado; pulando reconstrucao das camadas.")

    finally:
        apagar_trava()

    if saiu_com_erro:
        sys.exit(1)


if __name__ == "__main__":
    main()
