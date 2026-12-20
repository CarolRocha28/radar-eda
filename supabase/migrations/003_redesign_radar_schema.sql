-- Migration 003: Redesenho do schema radar com estrutura definitiva
-- Tabelas estao vazias — drop e recriacao limpa

DROP VIEW  IF EXISTS radar.ouro;
DROP TABLE IF EXISTS radar.prata;
DROP TABLE IF EXISTS radar.coletas;
DROP TABLE IF EXISTS radar.bronze;

CREATE TABLE radar.bronze (
    id_pncp     TEXT        PRIMARY KEY,
    json        JSONB       NOT NULL,
    uf_busca    TEXT,
    coletado_em TIMESTAMPTZ NOT NULL
);

CREATE TABLE radar.coletas (
    id          INTEGER     GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    inicio      TIMESTAMPTZ NOT NULL DEFAULT now(),
    fim         TIMESTAMPTZ,
    uf          TEXT,
    dias        INTEGER,
    paginas     INTEGER,
    novos       INTEGER     NOT NULL DEFAULT 0,
    atualizados INTEGER     NOT NULL DEFAULT 0,
    status      TEXT        NOT NULL DEFAULT 'rodando'
                            CHECK (status IN ('rodando', 'ok', 'erro')),
    erro        TEXT
);
