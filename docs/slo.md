# SLOs

## Non-functional requirements

Copied from context.md §4.

These are the numbers the platform commits to. Every monitor, alert, and rollback gate should map to one of them.

| SLI | SLO target | Notes |
|---|---|---|
| Gateway availability | 99.9% monthly | Measured from gateway entry, not per-provider |
| P95 end-to-end latency | ≤ 2.0 s | For prompts ≤ 500 input tokens |
| P95 time-to-first-token | ≤ 1.0 s | For streaming responses |
| Successful fallback rate | ≥ 99% | When primary provider is unhealthy |
| Error budget burn rate alert | 2× over 1 h or 10× over 5 min | Multi-window multi-burn-rate alerting |
| Deployment rollback time | ≤ 5 min from detection | Automated, no human in the loop |

An error-budget policy must be documented: when the budget is exhausted, releases are frozen until it recovers.

## What is measured in this repository

Gateway availability and the 2.0s gateway p95 are the only rows with queries.

- `observability/prometheus/rules/genai.yaml` records `genai:request_rate:rate5m`, `genai:error_rate:ratio5m`, and `genai:latency_p95:5m` from `genai_requests_total` and `genai_request_duration_seconds_bucket`.
- `GenaiGatewayErrorBudgetBurnFast` pages when the gateway 5xx ratio is above `14.4 * 0.001` on both the 5 minute and 1 hour windows. `GenaiGatewayErrorBudgetBurnSlow` opens a ticket when both the 30 minute and 6 hour windows are above `6 * 0.001`. Those are the rules in the file. They are not the "2× over 1 h or 10× over 5 min" sentence in the table above.
- The Rollout analysis treats gateway p95 under 2.0 seconds as success. `GenaiVllmLatencySlow` tickets when the `provider="vllm"` p95 over 15 minutes is above 2.0 seconds. The gateway does not stream, and it does not record time to first token. No series records a fallback-success rate. No release in this checkout has a measured rollback time.

The process does not serve `/metrics`. Those Prometheus names exist only if a collector turns the OTLP export into them, or if another job emits them. `genai_inference_queue_depth` is referenced by the KEDA template and `recovery/workflows/scale_up_on_queue.py`. The application code does not increment it.

## Error-budget policy

The monthly availability target is 99.9 percent, so the error budget is 0.1 percent of gateway requests (`boundary="gateway"`). The budget is exhausted when that month's gateway 5xx ratio has passed 0.001, or while `GenaiGatewayErrorBudgetBurnFast` is firing.

While the budget is exhausted, do not start another Rollout and do not promote a canary. Leave the stable ReplicaSet in service until the fast burn alert is clear and the month-to-date gateway error ratio is back under 0.001.

An exception is a release that starts anyway. It needs a GitHub issue opened before the Rollout, a named approver on that issue, and a date by which the exception expires. A missing issue, a missing approver, or a past date means the freeze still applies. This checkout has no such issue (`TODO(gh-issue)`).
