-- Migration 004: trava atomica e controle de coleta diaria
-- Adiciona coluna 'diaria' para diferenciar coletas automaticas das manuais.
-- Cria indice unico parcial para garantir que apenas uma coleta rode por vez:
-- dois INSERTs concorrentes com status='rodando' resultam em UniqueViolation no segundo.

ALTER TABLE radar.coletas
    ADD COLUMN IF NOT EXISTS diaria BOOLEAN NOT NULL DEFAULT FALSE;

-- Indice sobre a expressao constante (1) filtrado por status='rodando'.
-- Como o valor indexado e sempre 1, so pode existir uma linha com status='rodando'.
CREATE UNIQUE INDEX IF NOT EXISTS idx_coletas_lock_ativa
    ON radar.coletas ((1))
    WHERE status = 'rodando';
