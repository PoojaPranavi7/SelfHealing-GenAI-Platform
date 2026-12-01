# F10: Prompt-injection pattern detected

**Severity:** info
**Automated response:** The gateway logs `injection_flagged` with the request id and the matched pattern names. It does not block the request.
**When to intervene:** Review the event in the incident queue. Do not add a silent block during the review.

## Symptoms

- Alert: none. M4.2 has no injection alert. Matches are not a Prometheus counter, so this change does not add one.
- Dashboards: none. No injection panel exists. Service health stays on `observability/grafana/service-health.json` (uid `genai-service-health`) only to see whether the allowed request then failed.

## Detection queries

```promql
# No query. The signal is the log event injection_flagged.
```

## Investigation

1. Search gateway stdout for `"event":"injection_flagged"`. The record includes `request_id` and `patterns`.
2. The patterns are the fixed phrases in `application/safety/injection.py`: `ignore previous instructions`, `disregard all prior`, `system prompt`, `you are now`, and `developer mode`.
3. Do not pull the prompt or the response into the ticket. Debug logs store only `prompt_sha256`, and only when the level is DEBUG.

## Manual mitigation (only if automation failed)

1. If the warning is missing for a phrase in the list above, that is a detection gap. Keep the request path non-blocking.
2. Do not add a filter that drops the request. The catalog forbids a silent block.
3. File a review with the request id and the pattern name. Leave the prompt text out.

## Rollback / recovery verification

1. A new matching request produces one `injection_flagged` warning and still receives the generation response.
2. The warning does not contain the prompt text.
3. No Prometheus alert was added for this failure.

## Related

- Postmortems: none
- Code: `application/safety/injection.py`, `application/gateway/service.py`, `application/observability/logging.py`
