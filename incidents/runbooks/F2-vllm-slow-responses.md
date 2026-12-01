# F2: vLLM slow responses

**Severity:** ticket
**Automated response:** After 5 failures the provider circuit breaker opens. The router skips an open breaker and tries the next provider in its static order.
**When to intervene:** vLLM provider p95 stays above 2.0s for more than 15 minutes.

## Symptoms

- Alert: `GenaiVllmLatencySlow`
- Dashboards: `observability/grafana/model-performance.json` (uid `genai-model-performance`), `observability/grafana/service-health.json` (uid `genai-service-health`)

`GenaiGatewayErrorBudgetBurnFast` or `GenaiGatewayErrorBudgetBurnSlow` may also be firing if the slow calls become gateway 5xx.

## Detection queries

```promql
histogram_quantile(0.95, sum by (le) (rate(genai_request_duration_seconds_bucket{boundary="provider",provider="vllm"}[15m]))) > 2.0
```

## Investigation

1. Compare provider p95 with gateway p95 on the service-health and model-performance dashboards.
2. Search gateway logs for `circuit_breaker` with `provider=vllm` and `to_state=open`.
3. Check the provider order the process actually loaded. `GENAI_MOCK_PROVIDER_CHAIN` is the router input. The chart does not set a vLLM-then-Vertex order.

Section 4 sets the p95 target at 2.0s. The 15 minute window is the F2 escalation.

## Manual mitigation (only if automation failed)

1. If the breaker stays closed while p95 stays above 2.0s, scale gateway traffic down or stop the canary. Do not add a health-based reorder.
2. If vLLM is the only provider in the chain, there is no next provider to try. Leave the chain unchanged until a reviewed change adds the fallback.
3. Delete `testing/chaos/network-delay.yaml` if that experiment is still applied.

## Rollback / recovery verification

1. `GenaiVllmLatencySlow` is clear.
2. The same p95 query returns a value at or below 2.0.
3. A later log line shows `circuit_breaker` for `provider=vllm` moving `to_state=closed` if the breaker had opened.

## Related

- Postmortems: none
- Code: `application/model_router/router.py`, `application/resilience/circuit_breaker.py`, `application/providers/vllm.py`
- Chaos: `testing/chaos/network-delay.yaml`
