# F7: Cost spike

**Severity:** ticket
**Automated response:** The catalog says to throttle the offending key at 80% of the daily cap. No daily cap and no key throttle beyond the per-minute limiter are implemented.
**When to intervene:** Spend for one API key reaches 80% of a daily cap that an owner has set outside this repository. This repository does not define that cap.

## Symptoms

- Alert: none. M4.2 has no cost or token-rate alert. No token, cost, or API-key series is defined, so this change does not add one.
- Dashboards: `observability/grafana/cost-and-usage.json` (uid `genai-cost-and-usage`). Its four panels have empty targets.

## Detection queries

```promql
# No query. genai_requests_total does not carry tokens, cost, or the API key.
```

## Investigation

1. Usage rows are written by `TokenCounter` to Redis and the usage table, not to Prometheus. Read those stores for provider, model, and token counts.
2. The rate limiter key is `key:<api key>` or `ip:<address>`. Do not copy the API key into the incident ticket or into a log query result.
3. Prices come from `config/pricing.yaml`. A missing price is `PricingNotConfiguredError` (HTTP 500), which is not a cost spike.

## Manual mitigation (only if automation failed)

1. There is no 80% switch to flip. Lower `GENAI_RATE_LIMIT_PER_KEY_PER_MINUTE` for the gateway process and roll the gateway so the new limit loads.
2. Do not add a Prometheus recording rule that labels series by raw API key.
3. Keep serving. Cost tracking is observability-grade. Do not build a billing control during the incident.

## Rollback / recovery verification

1. The per-minute limiter is returning 429 for the caller that was over its minute budget.
2. New usage rows for that caller stop growing after the limit holds.
3. The cost-and-usage dashboard stays empty until a real cost series is added. An empty panel is not recovery.

## Related

- Postmortems: none
- Code: `application/token_tracking/counter.py`, `application/cost_calculator/pricing.py`, `application/rate_limiting/limiter.py`, `config/pricing.yaml`
