-- Radar de Licitações — schema inicial
-- Equivalente ao radar.duckdb: bronze → prata → ouro (VIEW)

CREATE TABLE IF NOT EXISTS bronze (
    id_pncp     TEXT        PRIMARY KEY,
    json        TEXT        NOT NULL,
    uf_busca    TEXT        NOT NULL,
    coletado_em TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS prata (
    id_pncp        TEXT         PRIMARY KEY,
    orgao          TEXT,
    municipio      TEXT,
    uf             TEXT,
    modalidade     TEXT,
    situacao       TEXT,
    objeto         TEXT,
    valor_estimado NUMERIC(24,4),
    publicado_em   DATE,
    abre_em        TIMESTAMPTZ,
    encerra_em     TIMESTAMPTZ,
    link           TEXT,
    area           TEXT
);

CREATE OR REPLACE VIEW ouro AS
SELECT
    id_pncp,
    orgao,
    municipio,
    uf,
    modalidade,
    situacao,
    objeto,
    valor_estimado,
    publicado_em,
    abre_em,
    encerra_em,
    link,
    area,
    (encerra_em::date - CURRENT_DATE)::integer AS dias_para_encerrar
FROM prata
WHERE situacao = 'Divulgada no PNCP';
