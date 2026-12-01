-- Tables shared by the four projects.

-- P1 writes here; P3 exposes it (listar_casos); P4 consumes it.
CREATE TABLE IF NOT EXISTS cases (
    case_id         BIGSERIAL PRIMARY KEY,
    review_id       TEXT NOT NULL,
    order_id        TEXT NOT NULL REFERENCES orders (order_id),
    customer_text   TEXT NOT NULL,
    reason          TEXT,
    urgency         TEXT,
    desired_outcome TEXT,
    product         TEXT,
    summary         TEXT,
    queue           TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'open',
    triage_system   TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (review_id, order_id)
);

CREATE INDEX IF NOT EXISTS idx_cases_queue_status ON cases (queue, status);

-- Written only through the P3 write tool (abrir_reembolso).
CREATE TABLE IF NOT EXISTS refunds (
    refund_id       BIGSERIAL PRIMARY KEY,
    case_id         BIGINT REFERENCES cases (case_id),
    order_id        TEXT NOT NULL REFERENCES orders (order_id),
    amount          NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
    reason          TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'pending_approval',
    requested_by    TEXT NOT NULL,
    idempotency_key TEXT UNIQUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_refunds_order ON refunds (order_id);

-- One row per MCP tool call, allowed or not.
CREATE TABLE IF NOT EXISTS audit_log (
    audit_id  BIGSERIAL PRIMARY KEY,
    at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor     TEXT NOT NULL,
    scopes    TEXT[] NOT NULL DEFAULT '{}',
    tool      TEXT NOT NULL,
    arguments JSONB NOT NULL DEFAULT '{}',
    outcome   TEXT NOT NULL CHECK (outcome IN ('ok', 'denied', 'invalid', 'error')),
    detail    TEXT
);

CREATE INDEX IF NOT EXISTS idx_audit_at ON audit_log (at);
