-- Migration 002: Move tudo para o schema radar e cria tabela coletas

-- Schema
CREATE SCHEMA IF NOT EXISTS radar;

-- Move tabelas existentes
ALTER TABLE public.bronze SET SCHEMA radar;
ALTER TABLE public.prata  SET SCHEMA radar;

-- Recria VIEW no schema correto (public.ouro dependia de public.prata)
DROP VIEW IF EXISTS public.ouro;

CREATE OR REPLACE VIEW radar.ouro AS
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
FROM radar.prata
WHERE situacao = 'Divulgada no PNCP';

-- Tabela de controle de coletas (trava + historico)
CREATE TABLE IF NOT EXISTS radar.coletas (
    id                    SERIAL      PRIMARY KEY,
    uf                    TEXT        NOT NULL,
    data_ini              DATE        NOT NULL,
    data_fim              DATE        NOT NULL,
    modalidades           TEXT        NOT NULL,
    iniciada_em           TIMESTAMPTZ NOT NULL DEFAULT now(),
    encerrada_em          TIMESTAMPTZ,
    status                TEXT        NOT NULL DEFAULT 'em_andamento',
    registros_novos       INTEGER,
    registros_atualizados INTEGER,
    erro                  TEXT
);

-- Move controle de migrations para o schema radar
ALTER TABLE public._migrations SET SCHEMA radar;
