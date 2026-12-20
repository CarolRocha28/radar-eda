import json
import os
import time
from pathlib import Path

import psycopg

from db import conectar

from areas import classificar

PASTA = Path(__file__).resolve().parent


def reconstruir(banco):
    # A conex?o confirma tudo junto ou desfaz a atualiza??o em caso de erro.
    banco.execute("""
        SET LOCAL TIME ZONE 'America/Sao_Paulo';
        CREATE TABLE IF NOT EXISTS radar.prata (
            id_pncp text PRIMARY KEY,
            orgao text, municipio text, uf text, modalidade text,
            situacao text, objeto text, valor_estimado numeric(24,4),
            publicado_em date, abre_em timestamptz, encerra_em timestamptz,
            link text, area text NOT NULL
        );
        TRUNCATE radar.prata;
        INSERT INTO radar.prata (
            id_pncp, orgao, municipio, uf, modalidade, situacao, objeto,
            valor_estimado, publicado_em, abre_em, encerra_em, link, area
        )
        WITH dados AS (
            SELECT id_pncp, json AS j,
                json ->> 'valorTotalEstimado' AS valor,
                json ->> 'dataPublicacaoPncp' AS publicado,
                json ->> 'dataAberturaProposta' AS abertura,
                json ->> 'dataEncerramentoProposta' AS fim
            FROM radar.bronze
        )
        SELECT id_pncp,
            j #>> '{orgaoEntidade,razaoSocial}',
            j #>> '{unidadeOrgao,municipioNome}',
            j #>> '{unidadeOrgao,ufSigla}',
            j ->> 'modalidadeNome', j ->> 'situacaoCompraNome', j ->> 'objetoCompra',
            CASE WHEN pg_input_is_valid(valor, 'numeric(24,4)') THEN
                CASE WHEN valor::numeric(24,4) > 0 AND valor::numeric < 'Infinity'::numeric
                     THEN valor::numeric(24,4) END
            END,
            CASE WHEN pg_input_is_valid(publicado, 'date') THEN publicado::date END,
            CASE WHEN pg_input_is_valid(abertura, 'timestamptz') THEN abertura::timestamptz END,
            CASE WHEN pg_input_is_valid(fim, 'timestamptz') THEN fim::timestamptz END,
            'https://pncp.gov.br/app/editais/' ||
                nullif(j #>> '{orgaoEntidade,cnpj}', '') || '/' ||
                nullif(j ->> 'anoCompra', '') || '/' ||
                nullif(j ->> 'sequencialCompra', ''),
            'Outros'
        FROM dados;
    """)
    # Classifica cada objeto uma vez e envia os resultados em lote.
    objetos = banco.execute("SELECT DISTINCT objeto FROM radar.prata WHERE objeto IS NOT NULL")
    areas = {texto: classificar(texto) for texto, in objetos.fetchall()}
    banco.execute("""
        UPDATE radar.prata AS p SET area = item.value
        FROM jsonb_each_text(%s::jsonb) AS item
        WHERE p.objeto = item.key AND p.area <> item.value
    """, (json.dumps(areas, ensure_ascii=False),))

    # A data da consulta deve ser a mesma mesmo quando o leitor usa UTC.
    banco.execute("""
        CREATE OR REPLACE VIEW radar.ouro AS
        SELECT *, (encerra_em AT TIME ZONE 'America/Sao_Paulo')::date
                - (current_timestamp AT TIME ZONE 'America/Sao_Paulo')::date AS dias_para_encerrar
        FROM radar.prata WHERE situacao = 'Divulgada no PNCP';

        REVOKE ALL ON SCHEMA radar FROM radar_leitor;
        GRANT USAGE ON SCHEMA radar TO radar_leitor;
        REVOKE ALL ON ALL TABLES IN SCHEMA radar FROM radar_leitor;
        GRANT SELECT ON radar.ouro, radar.coletas TO radar_leitor;
    """)
    totais = banco.execute("SELECT area, count(*) FROM radar.prata GROUP BY area ORDER BY area")
    return totais.fetchall(), banco.execute("SELECT count(*) FROM radar.ouro").fetchone()[0]


def main():
    trava = PASTA / "coleta.lock"
    if trava.exists() and os.getenv("RADAR_COLETA") != "1":
        if time.time() - trava.stat().st_mtime > 90 * 60:
            print("Trava há mais de 90 minutos. Somente o coletor pode removê-la.")
        else:
            print("Coleta em andamento. Aguarde o término.")
        return

    try:
        with conectar() as banco:
            totais, ouro = reconstruir(banco)
    except (psycopg.Error, RuntimeError) as erro:
        codigo = getattr(erro, "sqlstate", None) or type(erro).__name__
        raise SystemExit(f"Falha no pipeline do Postgres ({codigo}).") from None

    for area, total in totais:
        print(f"{area}: {total}")
    print(f"Prata: {sum(total for _, total in totais)}")
    print(f"Ouro: {ouro}")


if __name__ == "__main__":
    main()
