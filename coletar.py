"""Coleta editais do PNCP e grava em radar.bronze no Supabase."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from psycopg import errors as pgerrors

from db import conectar

PASTA = Path(__file__).resolve().parent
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

# Fuso horario de Brasilia — usado para calcular datas de negocio
_BRT = ZoneInfo("America/Sao_Paulo")


def _nova_sessao():
    s = requests.Session()
    s.headers["User-Agent"] = UA
    return s


# ---------------------------------------------------------------------------
# lock e historico via radar.coletas
# ---------------------------------------------------------------------------

def buscas_recentes_pg(con) -> int:
    """Conta coletas manuais (nao --diaria) iniciadas na ultima hora.

    Coletas com qualquer status (ok, erro, rodando) sao contabilizadas.
    Estimativas e coletas bloqueadas pela trava nao criam linha, logo nao contam.
    """
    with con.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) FROM radar.coletas "
            "WHERE diaria = FALSE AND inicio > now() - interval '1 hour'"
        )
        return cur.fetchone()[0]


def criar_coleta_pg(con, uf: str, dias: int, diaria: bool = False) -> int:
    """Insere linha em radar.coletas com status='rodando'. Retorna o id.

    O indice parcial idx_coletas_lock_ativa garante que so uma linha com
    status='rodando' pode existir. Se outra coleta esta ativa, levanta
    UniqueViolation. Coletas abandonadas (> 90 min) sao marcadas como 'erro'
    e a insercao e refeita automaticamente.
    """
    sql_insert = (
        "INSERT INTO radar.coletas (uf, dias, diaria) VALUES (%s, %s, %s) RETURNING id"
    )
    sql_abandonar = """
        UPDATE radar.coletas SET status = 'erro', erro = 'abandonada'
        WHERE status = 'rodando' AND inicio < now() - interval '90 minutes'
        RETURNING id
    """
    try:
        with con.cursor() as cur:
            cur.execute(sql_insert, (uf, dias, diaria))
            id_coleta = cur.fetchone()[0]
        con.commit()
        return id_coleta
    except pgerrors.UniqueViolation:
        con.rollback()
        # Verifica se a trava ativa esta abandonada (> 90 min)
        with con.cursor() as cur:
            cur.execute(sql_abandonar)
            abandonadas = cur.fetchall()
        if abandonadas:
            con.commit()
            print(f"Aviso: {len(abandonadas)} coleta(s) anterior(es) abandonada(s). Continuando.")
            # Tenta novamente apos liberar a trava abandonada
            with con.cursor() as cur:
                cur.execute(sql_insert, (uf, dias, diaria))
                id_coleta = cur.fetchone()[0]
            con.commit()
            return id_coleta
        con.rollback()
        raise  # Trava ativa e legitima — deixa propagar


def encerrar_coleta_pg(
    con,
    id_coleta: int,
    novos: int,
    atualizados: int,
    paginas: int,
    status: str,
    erro: str | None = None,
) -> None:
    """Atualiza a linha da coleta com resultado final."""
    with con.cursor() as cur:
        cur.execute(
            """
            UPDATE radar.coletas
            SET fim = now(), novos = %s, atualizados = %s,
                paginas = %s, status = %s, erro = %s
            WHERE id = %s
            """,
            (novos, atualizados, paginas, status, erro, id_coleta),
        )
    con.commit()


# ---------------------------------------------------------------------------
# gravacao
# ---------------------------------------------------------------------------

def salvar_lote(
    con, registros: list, uf: str, agora: datetime
) -> tuple[int, int, int, int]:
    """Faz upsert de um lote em radar.bronze usando RETURNING para contagem exata.

    Retorna (novos, atualizados, sem_id, ignorados).
    - novos      : id_pncp inserido pela primeira vez.
    - atualizados: id_pncp existente atualizado (registro recebido era mais recente).
    - sem_id     : registros sem numeroControlePNCP.
    - ignorados  : id_pncp existente preservado (registro recebido era mais antigo).
    """
    batch: list[tuple] = []
    sem_id = 0
    for reg in registros:
        id_pncp = reg.get("numeroControlePNCP")
        if not id_pncp:
            sem_id += 1
            continue
        batch.append((id_pncp, json.dumps(reg, ensure_ascii=False), uf, agora))

    if not batch:
        return 0, 0, sem_id, 0

    # CTE com multi-row INSERT e RETURNING (xmax=0 → inserido; xmax!=0 → atualizado)
    placeholders = ", ".join(["(%s, %s::jsonb, %s, %s)"] * len(batch))
    sql = f"""
        WITH upsert AS (
            INSERT INTO radar.bronze (id_pncp, json, uf_busca, coletado_em)
            VALUES {placeholders}
            ON CONFLICT (id_pncp) DO UPDATE SET
                json        = EXCLUDED.json,
                uf_busca    = EXCLUDED.uf_busca,
                coletado_em = EXCLUDED.coletado_em
            WHERE EXCLUDED.coletado_em > radar.bronze.coletado_em
            RETURNING (xmax = 0) AS foi_inserido
        )
        SELECT
            COUNT(*) FILTER (WHERE foi_inserido)      AS novos,
            COUNT(*) FILTER (WHERE NOT foi_inserido)  AS atualizados
        FROM upsert
    """
    params: list = []
    for b in batch:
        params.extend(b)

    try:
        with con.cursor() as cur:
            cur.execute(sql, params)
            row = cur.fetchone()
        con.commit()
    except Exception:
        try:
            con.rollback()
        except Exception:
            pass
        raise

    novos, atualizados = row[0], row[1]
    ignorados = len(batch) - novos - atualizados
    return novos, atualizados, sem_id, ignorados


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


def modo_coleta(con, sessao, uf, data_ini, data_fim, modalidades):
    """Coleta todos os registros progressivamente e os grava em radar.bronze.

    Retorna (vieram, novos, atualizados, sem_id, ignorados, paginas, saiu_com_erro).
    A linha de coleta em radar.coletas deve ter sido criada antes de chamar esta funcao.
    O limite de MAX_PAGINAS tentativas HTTP e global (todas as modalidades somadas).
    O intervalo de 1s vale entre TODAS as requisicoes.
    """
    # Timestamp com timezone para gravacao correta em TIMESTAMPTZ
    agora = datetime.now(timezone.utc)
    contador = [0]  # contador global de tentativas HTTP compartilhado por buscar_pagina
    vieram = novos_total = atualizados_total = sem_id_total = ignorados_total = 0
    paginas_efetivas = 0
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
                return (vieram, novos_total, atualizados_total,
                        sem_id_total, ignorados_total, paginas_efetivas, saiu_com_erro)
            except Exception as exc:
                print(f"  Erro definitivo na pagina {pagina}: {exc}")
                saiu_com_erro = True
                break  # passa para proxima modalidade; dados ja gravados sao preservados

            if total_paginas is None:
                total_paginas = tp

            if dados:
                vieram += len(dados)
                paginas_efetivas += 1
                try:
                    n, a, s, i = salvar_lote(con, dados, uf, agora)
                    novos_total += n
                    atualizados_total += a
                    sem_id_total += s
                    ignorados_total += i
                except Exception as exc:
                    print(f"  Erro ao gravar lote: {exc}")
                    saiu_com_erro = True
                    break

            if not dados or pagina >= (total_paginas or 1):
                print(f"  {vieram} reg. acumulados ate aqui.")
                break

            pagina += 1

    return (vieram, novos_total, atualizados_total,
            sem_id_total, ignorados_total, paginas_efetivas, saiu_com_erro)


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Coleta editais do PNCP para radar.bronze.")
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

    # Datas calculadas no calendario de Brasilia para evitar desvio de UTC
    hoje_br = datetime.now(_BRT).date()
    data_fim = hoje_br.strftime("%Y%m%d")
    data_ini = (hoje_br - timedelta(days=args.dias - 1)).strftime("%Y%m%d")

    # --- Estimativa: sem banco, sem lock, sem gravacao, nao conta no limite ---
    if args.estimar:
        if not args.diaria and args.dias > MAX_DIAS:
            print(f"Erro: --dias maximo e {MAX_DIAS} para estimativa sem --diaria.")
            sys.exit(1)
        print(f"Estimativa: UF={uf}, periodo {data_ini}-{data_fim}, modalidades {modalidades}")
        ok = modo_estimativa(_nova_sessao(), uf, data_ini, data_fim, modalidades)
        if not ok:
            sys.exit(1)
        return

    # --- Validacoes antes de conectar ao banco ---
    if not args.diaria and args.dias > MAX_DIAS:
        print(f"Erro: --dias maximo e {MAX_DIAS}. Use --diaria para coletar mais.")
        sys.exit(1)

    con = conectar()
    id_coleta = None
    novos = atualizados = ignorados = paginas = 0
    saiu_com_erro = False
    msg_erro: str | None = None
    try:
        # Verificar rate limit antes de tentar a trava (apenas em modo interativo)
        if not args.diaria:
            if buscas_recentes_pg(con) >= MAX_BUSCAS_HORA:
                print(f"Limite de {MAX_BUSCAS_HORA} buscas por hora atingido. Aguarde.")
                sys.exit(1)

        # Adquirir trava distribuida atomicamente via UNIQUE INDEX
        # UniqueViolation indica trava ativa legitima — sai sem criar linha (nao conta no limite)
        try:
            id_coleta = criar_coleta_pg(con, uf, args.dias, diaria=args.diaria)
        except pgerrors.UniqueViolation:
            print("Coleta ja em andamento. Saindo.")
            sys.exit(0)

        print(f"Coletando: UF={uf}, periodo {data_ini}-{data_fim}, modalidades {modalidades}")
        vieram, novos, atualizados, sem_id, ignorados, paginas, saiu_com_erro = modo_coleta(
            con, _nova_sessao(), uf, data_ini, data_fim, modalidades
        )

        partes = [f"Vieram: {vieram}", f"Novos: {novos}", f"Atualizados: {atualizados}"]
        if ignorados:
            partes.append(f"Ignorados (ja mais recentes): {ignorados}")
        if sem_id:
            partes.append(f"Sem id_pncp: {sem_id}")
        if saiu_com_erro:
            partes.append("COLETA INCOMPLETA")
        print("\n" + " | ".join(partes))

        # Chama pipeline ainda com a coleta em andamento
        if not PIPELINE.exists():
            msg_erro = "pipeline.py nao encontrado"
            print(f"ERRO: {msg_erro}")
            saiu_com_erro = True
        else:
            print("Rodando pipeline.py...")
            env = os.environ.copy()
            env["RADAR_COLETA"] = "1"
            try:
                resultado = subprocess.run([sys.executable, str(PIPELINE)], env=env)
                if resultado.returncode != 0:
                    msg_erro = f"pipeline.py codigo {resultado.returncode}"
                    print(f"pipeline.py terminou com erro (codigo {resultado.returncode}).")
                    saiu_com_erro = True
            except Exception as exc:
                msg_erro = f"pipeline.py nao iniciou: {type(exc).__name__}"
                print(f"ERRO ao iniciar pipeline.py: {exc}")
                saiu_com_erro = True

    finally:
        if id_coleta is not None:
            status = "erro" if saiu_com_erro else "ok"
            try:
                encerrar_coleta_pg(con, id_coleta, novos, atualizados, paginas, status, msg_erro)
            except Exception as exc:
                # Nao mascara o erro original, mas avisa
                print(f"Aviso: nao foi possivel registrar resultado em radar.coletas: {exc}")
        try:
            con.close()
        except Exception:
            pass

    if saiu_com_erro:
        sys.exit(1)


if __name__ == "__main__":
    main()
