import json
import os
import time
from pathlib import Path

import duckdb

from areas import classificar

PASTA = Path(__file__).resolve().parent


def reconstruir(banco):
    # Publica as duas camadas juntas. Em caso de erro, mantém a versão anterior.
    banco.execute("""
        BEGIN TRANSACTION;
        CREATE OR REPLACE TABLE prata AS
        WITH dados AS (
            SELECT id_pncp, CAST(json AS JSON) AS j
            FROM bronze
            QUALIFY row_number() OVER (
                PARTITION BY id_pncp ORDER BY coletado_em DESC
            ) = 1
        )
        SELECT id_pncp,
            j ->> '$.orgaoEntidade.razaoSocial' AS orgao,
            j ->> '$.unidadeOrgao.municipioNome' AS municipio,
            j ->> '$.unidadeOrgao.ufSigla' AS uf,
            j ->> 'modalidadeNome' AS modalidade,
            j ->> 'situacaoCompraNome' AS situacao,
            j ->> 'objetoCompra' AS objeto,
            CASE WHEN valor > 0 THEN valor END AS valor_estimado,
            try_cast(j ->> 'dataPublicacaoPncp' AS DATE) AS publicado_em,
            try_cast(j ->> 'dataAberturaProposta' AS TIMESTAMP) AS abre_em,
            try_cast(j ->> 'dataEncerramentoProposta' AS TIMESTAMP) AS encerra_em,
            'https://pncp.gov.br/app/editais/' ||
                nullif(j ->> '$.orgaoEntidade.cnpj', '') || '/' ||
                nullif(j ->> 'anoCompra', '') || '/' ||
                nullif(j ->> 'sequencialCompra', '') AS link,
            'Outros' AS area
        FROM (
            SELECT *, try_cast(j ->> 'valorTotalEstimado' AS DECIMAL(24,4)) AS valor
            FROM dados
        );
    """)
    # Classifica cada objeto uma vez e envia os resultados em lote.
    objetos = banco.execute("SELECT DISTINCT objeto FROM prata WHERE objeto IS NOT NULL")
    areas = {texto: classificar(texto) for texto, in objetos.fetchall()}
    banco.execute("""
        UPDATE prata SET area = json_extract_string(item.value, '$')
        FROM json_each(?) AS item WHERE prata.objeto = item.key
    """, [json.dumps(areas, ensure_ascii=False)])
    banco.execute("""
        CREATE OR REPLACE VIEW ouro AS
        SELECT *, CAST(encerra_em AS DATE) - current_date AS dias_para_encerrar
        FROM prata WHERE situacao = 'Divulgada no PNCP';
        COMMIT;
    """)
    return banco.execute("SELECT area, count(*) FROM prata GROUP BY area ORDER BY area").fetchall()


def main():
    trava = PASTA / "coleta.lock"
    if trava.exists() and os.getenv("RADAR_COLETA") != "1":
        if time.time() - trava.stat().st_mtime > 90 * 60:
            print("Trava há mais de 90 minutos. Somente o coletor pode removê-la.")
        else:
            print("Coleta em andamento. Aguarde o término.")
        return

    arquivo = PASTA / "radar.duckdb"
    if not arquivo.exists():
        raise SystemExit("Banco ausente. Execute a coleta primeiro.")
    with duckdb.connect(str(arquivo)) as banco:
        totais = reconstruir(banco)
    for area, total in totais:
        print(f"{area}: {total}")


if __name__ == "__main__":
    main()
