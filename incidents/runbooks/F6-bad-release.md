# F6: Bad release (error spike)

**Severity:** page
**Automated response:** The Rollout analysis template `error-and-latency` aborts the canary when the gateway error ratio or p95 fails. Argo Rollouts returns traffic to the stable ReplicaSet.
**When to intervene:** After the rollback completes, confirm the stable revision is the one serving. Section 4 expects rollback within 5 minutes of detection.

## Symptoms

- Alert: `GenaiGatewayErrorBudgetBurnFast` (page). `GenaiGatewayErrorBudgetBurnSlow` (ticket) is the slower pair.
- Dashboards: `observability/grafana/service-health.json` (uid `genai-service-health`)

The catalog detection is the Rollouts analysis, not a third Prometheus alert. The template name is `error-and-latency`.

## Detection queries

```promql
(
  sum(rate(genai_requests_total{boundary="gateway",status=~"5.."}[5m]))
  /
  sum(rate(genai_requests_total{boundary="gateway"}[5m]))
) > (14.4 * 0.001)
and
(
  sum(rate(genai_requests_total{boundary="gateway",status=~"5.."}[1h]))
  /
  sum(rate(genai_requests_total{boundary="gateway"}[1h]))
) > (14.4 * 0.001)
```

## Investigation

1. `kubectl get rollout -A` and read the canary step, the abort message, and the stable ReplicaSet.
2. Open the AnalysisRun that used template `error-and-latency`. The error-rate success condition is `result[0] < 0.02`. The p95 success condition is `result[0] < 2.0`. `failureLimit` is 1.
3. Compare the canary revision label `rollouts-pod-template-hash` with `GENAI_REVISION` on the gateway series.

## Manual mitigation (only if automation failed)

1. If the Rollout is still promoting after a failed analysis, abort that Rollout and leave the stable ReplicaSet in service. Do not promote the canary to clear the alert.
2. Do not change the analysis queries during the incident.
3. Section 4 freezes releases when the error budget is exhausted. Do not start another Rollout while `GenaiGatewayErrorBudgetBurnFast` is firing.

## Rollback / recovery verification

1. The Rollout status shows the stable revision serving and the canary weight at 0.
2. `GenaiGatewayErrorBudgetBurnFast` is clear, or the 5 minute gateway error ratio is back under `14.4 * 0.001`.
3. Gateway p95 on the service-health dashboard is at or below 2.0s.

## Related

- Postmortems: none
- Code: `helm/genai-platform/templates/rollout.yaml`, `helm/genai-platform/templates/analysistemplate.yaml`, `observability/prometheus/rules/genai.yaml`
