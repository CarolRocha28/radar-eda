"""Coleta editais do PNCP e grava na camada bronze do radar.duckdb."""

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
import requests

PASTA = Path(__file__).resolve().parent
BANCO = PASTA / "radar.duckdb"
LOCK = PASTA / "coleta.lock"
BUSCAS = PASTA / "buscas.txt"
PIPELINE = PASTA / "pipeline.py"

UA = "RadarLicitacoes/1.0"
TIMEOUT = 60
MAX_PAGINAS = 300   # tentativas HTTP por execucao (inclui retries e 429)
MAX_DIAS = 7
MAX_BUSCAS_HORA = 3

# www.pncp.gov.br tem certificado valido para o hostname.
# pncp.gov.br apresenta certificado de www.pncp.gov.br — erro de config do servidor.
ENDPOINT = "https://www.pncp.gov.br/api/consulta/v1/contratacoes/publicacao"

# Codigos de modalidade aceitos pelo PNCP (Lei 14.133/2021 e normativas SEGES)
MODALIDADES_VALIDAS = frozenset(range(1, 14))  # 1 a 13 inclusive

# Siglas validas do IBGE
UFS_VALIDAS = frozenset([
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA",
    "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN",
    "RS", "RO", "RR", "SC", "SP", "SE", "TO",
])


def _nova_sessao():
    s = requests.Session()
    s.headers["User-Agent"] = UA
    return s


# ---------------------------------------------------------------------------
# buscas.txt e coleta.lock
# ---------------------------------------------------------------------------

def buscas_recentes():
    """Conta quantas buscas ocorreram na ultima hora em buscas.txt."""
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
    """Retorna True se ha trava ativa. Avisa e apaga se abandonada (> 90 min)."""
    if not LOCK.exists():
        return False
    try:
        conteudo = LOCK.read_text(encoding="utf-8").strip()
        # Formato do conteudo: "PID:ISOFORMAT"
        partes = conteudo.split(":", 1)
        iso = partes[1] if len(partes) == 2 and partes[0].isdigit() else conteudo
        inicio = datetime.fromisoformat(iso)
        if (datetime.now() - inicio).total_seconds() > 90 * 60:
            print("Aviso: trava abandonada (mais de 90 minutos). Apagando e continuando.")
            LOCK.unlink()
            return False
    except Exception:
        pass
    return True


def criar_trava():
    """Cria coleta.lock atomicamente com 'PID:isoformat'.
    Retorna o conteudo gravado (necessario para apagar_trava).
    Levanta FileExistsError se outro processo ja criou a trava.
    """
    conteudo = f"{os.getpid()}:{datetime.now().isoformat()}"
    fd = os.open(str(LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        os.write(fd, conteudo.encode("utf-8"))
    finally:
        os.close(fd)
    return conteudo


def apagar_trava(meu_conteudo: str):
    """Remove coleta.lock somente se o conteudo for o que esta instancia gravou.
    Nao apaga trava de outro processo (ex.: processo A nao apaga trava do B).
    """
    if not LOCK.exists():
        return
    try:
        if LOCK.read_text(encoding="utf-8").strip() == meu_conteudo:
            LOCK.unlink()
    except Exception:
        pass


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
    """Grava um lote de registros na bronze. Retorna (novos, atualizados, sem_id).
    Abre e fecha a conexao a cada lote para liberar o banco imediatamente.
    """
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
# coleta de paginas
# ---------------------------------------------------------------------------

def buscar_pagina(sessao, modalidade, uf, data_ini, data_fim, pagina, contador):
    """Busca uma pagina. Retorna (registros, total_paginas).

    contador e uma lista [n] compartilhada pelo chamador.
    Cada tentativa HTTP (inclusive 429 e retries por erro) e contabilizada
    incrementando contador[0] ANTES de ser realizada.
    Levanta RuntimeError quando o limite global e atingido.
    Levanta requests.RequestException em falha definitiva apos 3 tentativas.
    """
    params = {
        "dataInicial": data_ini,
        "dataFinal": data_fim,
        "codigoModalidadeContratacao": modalidade,
        "uf": uf,
        "pagina": pagina,
        "tamanhoPagina": 50,
    }
    esperas = [5, 10, 20]
    tentativa_erro = 0

    while True:
        # Contabiliza ANTES de realizar — garante que nenhuma execucao ultrapasse o limite
        contador[0] += 1
        if contador[0] > MAX_PAGINAS:
            raise RuntimeError(
                f"Limite de {MAX_PAGINAS} tentativas HTTP atingido. "
                "Coleta encerrada; dados anteriores foram preservados."
            )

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
                print(f"  429 — aguardando {secs}s...")
                time.sleep(secs)
                continue  # 429 ja foi contabilizado; proxima iteracao incrementa de novo
            resp.raise_for_status()
            dados = resp.json()
            if not dados or not dados.get("data"):
                return [], dados.get("totalPaginas", 0) if dados else 0
            return dados["data"], dados.get("totalPaginas", 1)
        except RuntimeError:
            raise
        except requests.RequestException as exc:
            if tentativa_erro >= 3:
                raise
            espera = esperas[tentativa_erro]
            print(f"  Falha ({exc}). Aguardando {espera}s (tentativa {tentativa_erro + 1}/3).")
            time.sleep(espera)
            tentativa_erro += 1
            # proxima iteracao do while incrementa o contador antes da nova tentativa


# ---------------------------------------------------------------------------
# modos de operacao
# ---------------------------------------------------------------------------

def modo_estimativa(sessao, uf, data_ini, data_fim, modalidades):
    """Le so a primeira pagina de cada modalidade e exibe estimativa. Nada e gravado.
    Respeita o intervalo de 1s entre requisicoes e o limite global de tentativas.
    Retorna True se todas as modalidades foram consultadas, False se houve erro.
    """
    contador = [0]
    total_pags = 0
    primeira_req = True
    completo = True

    for mod in modalidades:
        if not primeira_req:
            time.sleep(1)  # 1s entre todas as requisicoes, inclusive na estimativa
        primeira_req = False

        try:
            _, tp = buscar_pagina(sessao, mod, uf, data_ini, data_fim, 1, contador)
        except RuntimeError as exc:
            print(f"  {exc}")
            completo = False
            break
        except Exception as exc:
            print(f"  Erro na modalidade {mod}: {exc}")
            completo = False
            break

        tp = tp or 0
        mins = max(1, tp // 7)
        print(f"  Modalidade {mod}: ~{tp} pag., ~{mins} min.")
        total_pags += tp

    total_mins = max(1, total_pags // 7)
    print(f"  Total: ~{total_pags} pag., ~{total_mins} min. estimados.")
    if not completo:
        print("  Aviso: estimativa incompleta — nem todas as modalidades foram consultadas.")
    return completo


def modo_coleta(sessao, uf, data_ini, data_fim, modalidades):
    """Coleta todos os registros progressivamente e os grava na bronze.

    Retorna (vieram, novos, atualizados, sem_id, saiu_com_erro).
    A trava deve ter sido criada antes de chamar esta funcao.
    O limite de MAX_PAGINAS tentativas HTTP e global (todas as modalidades somadas).
    O intervalo de 1s vale entre TODAS as requisicoes.
    """
    agora = datetime.now()
    contador = [0]  # contador global de tentativas HTTP compartilhado por buscar_pagina
    vieram = novos_total = atualizados_total = sem_id_total = 0
    saiu_com_erro = False
    primeira_req = True

    for mod in modalidades:
        print(f"Modalidade {mod}...")
        pagina = 1
        total_paginas = None

        while True:
            if not primeira_req:
                time.sleep(1)
            primeira_req = False

            try:
                dados, tp = buscar_pagina(sessao, mod, uf, data_ini, data_fim, pagina, contador)
            except RuntimeError as exc:
                # Limite de tentativas atingido — encerra tudo e marca como incompleto
                print(str(exc))
                saiu_com_erro = True
                return vieram, novos_total, atualizados_total, sem_id_total, saiu_com_erro
            except Exception as exc:
                print(f"  Erro definitivo na pagina {pagina}: {exc}")
                saiu_com_erro = True
                break  # passa para proxima modalidade; dados ja gravados sao preservados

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

    # Validacao da UF contra lista IBGE
    uf = args.uf.upper()
    if uf not in UFS_VALIDAS:
        print(f"Erro: '{uf}' nao e uma UF valida. Use a sigla de um estado brasileiro (ex: MG, SP).")
        sys.exit(1)

    if args.dias < 1:
        print("Erro: --dias deve ser pelo menos 1.")
        sys.exit(1)

    try:
        modalidades_raw = [int(m.strip()) for m in args.modalidades.split(",")]
        if not modalidades_raw:
            raise ValueError("lista vazia")
    except ValueError:
        print("Erro: --modalidades deve conter numeros inteiros separados por virgula (ex: 6,8,4).")
        sys.exit(1)

    # Deduplica preservando ordem e valida contra codigos PNCP conhecidos
    vistos: set[int] = set()
    modalidades: list[int] = []
    invalidos: list[int] = []
    for m in modalidades_raw:
        if m not in MODALIDADES_VALIDAS:
            invalidos.append(m)
        elif m not in vistos:
            modalidades.append(m)
            vistos.add(m)
    if invalidos:
        print(f"Erro: modalidade(s) invalida(s): {invalidos}. Valores aceitos: 1 a 13.")
        sys.exit(1)
    if not modalidades:
        print("Erro: nenhuma modalidade valida informada.")
        sys.exit(1)

    hoje = date.today()
    data_fim = hoje.strftime("%Y%m%d")
    data_ini = (hoje - timedelta(days=args.dias - 1)).strftime("%Y%m%d")

    # --- Estimativa: sem busca registrada, sem lock, sem gravacao ---
    if args.estimar:
        if not args.diaria and args.dias > MAX_DIAS:
            print(f"Erro: --dias maximo e {MAX_DIAS} para estimativa sem --diaria.")
            sys.exit(1)
        print(f"Estimativa: UF={uf}, periodo {data_ini}-{data_fim}, modalidades {modalidades}")
        ok = modo_estimativa(_nova_sessao(), uf, data_ini, data_fim, modalidades)
        if not ok:
            sys.exit(1)
        return

    # --- Validacoes antes de registrar busca ou criar trava ---
    if not args.diaria and args.dias > MAX_DIAS:
        print(f"Erro: --dias maximo e {MAX_DIAS}. Use --diaria para coletar mais.")
        sys.exit(1)

    # Busca barrada pela trava nao conta no limite de buscas
    if checar_trava():
        print("Coleta ja em andamento (coleta.lock). Saindo.")
        sys.exit(0)

    if not args.diaria:
        if buscas_recentes() >= MAX_BUSCAS_HORA:
            print(f"Limite de {MAX_BUSCAS_HORA} buscas por hora atingido. Aguarde.")
            sys.exit(1)

    # Cria trava ANTES de registrar busca:
    # se a criacao falhar (outra instancia ganhou a corrida), nao registramos busca.
    try:
        meu_lock = criar_trava()
    except FileExistsError:
        print("Coleta ja em andamento (coleta.lock criado por outra instancia). Saindo.")
        sys.exit(0)

    saiu_com_erro = False
    try:
        # Busca registrada dentro do bloco protegido: se falhar, a trava ainda e liberada
        if not args.diaria:
            registrar_busca()

        print(f"Coletando: UF={uf}, periodo {data_ini}-{data_fim}, modalidades {modalidades}")
        vieram, novos, atualizados, sem_id, saiu_com_erro = modo_coleta(
            _nova_sessao(), uf, data_ini, data_fim, modalidades
        )

        partes = [f"Vieram: {vieram}", f"Novos: {novos}", f"Atualizados: {atualizados}"]
        if sem_id:
            partes.append(f"Sem id_pncp (ignorados): {sem_id}")
        if saiu_com_erro:
            partes.append("COLETA INCOMPLETA")
        print("\n" + " | ".join(partes))

        # Chama pipeline ainda com a trava ativa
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
        apagar_trava(meu_lock)

    if saiu_com_erro:
        sys.exit(1)


if __name__ == "__main__":
    main()
