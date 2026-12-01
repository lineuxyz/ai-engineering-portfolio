-- P4: agent runs and human approvals. Applied after the core migrations (needs `cases`).

CREATE TABLE IF NOT EXISTS agent_runs (
    run_id         BIGSERIAL PRIMARY KEY,
    case_id        BIGINT NOT NULL REFERENCES cases (case_id),
    system         TEXT NOT NULL,                       -- 'agent' | 'rules'
    steps          INTEGER NOT NULL DEFAULT 0,
    cost_usd       NUMERIC(12, 6) NOT NULL DEFAULT 0,
    latency_ms     DOUBLE PRECISION NOT NULL DEFAULT 0,
    outcome        TEXT NOT NULL CHECK (
                       outcome IN ('resolved', 'awaiting_approval', 'escalated', 'rejected', 'failed')),
    failure_reason TEXT,
    action         TEXT NOT NULL,                       -- final action after guardrails
    amount         NUMERIC(12, 2),
    violations     TEXT[] NOT NULL DEFAULT '{}',        -- guardrail rules the raw proposal broke
    trace          JSONB NOT NULL DEFAULT '[]',         -- steps; never customer free text
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_agent_runs_case ON agent_runs (case_id);
CREATE INDEX IF NOT EXISTS idx_agent_runs_created ON agent_runs (created_at);

CREATE TABLE IF NOT EXISTS approvals (
    approval_id BIGSERIAL PRIMARY KEY,
    run_id      BIGINT NOT NULL REFERENCES agent_runs (run_id),
    case_id     BIGINT NOT NULL REFERENCES cases (case_id),
    proposal    JSONB NOT NULL,                         -- ProposedAction as validated by guardrails
    status      TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    decided_by  TEXT,
    decided_at  TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((status = 'pending') = (decided_at IS NULL))
);

CREATE INDEX IF NOT EXISTS idx_approvals_status ON approvals (status);
