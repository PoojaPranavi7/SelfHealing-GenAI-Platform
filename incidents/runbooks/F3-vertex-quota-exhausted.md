# F3: Vertex AI quota exhausted

**Severity:** ticket
**Automated response:** A Vertex 429 becomes `ProviderRateLimitError`. The router records the attempt and tries the next provider in its static order.
**When to intervene:** Immediately. This is a sev-3. The catalog does not wait for a sustained window.

## Symptoms

- Alert: `GenaiVertexQuotaExhausted`
- Dashboards: `observability/grafana/service-health.json` (uid `genai-service-health`), `observability/grafana/model-performance.json` (uid `genai-model-performance`)

## Detection queries

```promql
sum(rate(genai_requests_total{boundary="provider",provider="vertex",status="429"}[5m])) > 0
```

## Investigation

1. Confirm the series is `provider="vertex"`, `boundary="provider"`, and `status="429"`. Gateway 429s from the rate limiter are a different series.
2. Read the router attempts on gateway 503 responses. `AllProvidersFailedError` lists each provider that failed.
3. Check whether any provider remains after `vertex` in `GENAI_MOCK_PROVIDER_CHAIN`. The code does not switch models on its own.

## Manual mitigation (only if automation failed)

1. If every provider failed, shed traffic at the caller. The per-key limit is `GENAI_RATE_LIMIT_PER_KEY_PER_MINUTE` (default 60). There is no separate daily cap.
2. Ask the project owner to raise the Vertex quota. Do not put a project id in the ticket.
3. Do not point a load test at Vertex. CI load tests stay on mock-vLLM.

## Rollback / recovery verification

1. `GenaiVertexQuotaExhausted` is clear.
2. The 429 rate query returns 0.
3. Gateway availability on the service-health dashboard is back toward the 99.9% SLO.

## Related

- Postmortems: none
- Code: `application/providers/vertex.py`, `application/model_router/router.py`
