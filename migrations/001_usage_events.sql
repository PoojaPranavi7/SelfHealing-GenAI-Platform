-- Observability log of token usage and the estimate from config/pricing.yaml.
-- Not an invoice ledger.

CREATE TABLE usage_events (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    api_key TEXT NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cost_usd NUMERIC NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX usage_events_provider_model_recorded_at_idx
    ON usage_events (provider, model, recorded_at);
