# F4: Redis unavailable

**Severity:** page
**Automated response:** The rate limiter fails open, counts `genai_rate_limiter_failed_open_total`, and logs `rate_limiter_failed_open`. The request is allowed.
**When to intervene:** Immediately. The catalog marks this sev-2.

## Symptoms

- Alert: `GenaiRateLimiterFailedOpen`
- Dashboards: `observability/grafana/service-health.json` (uid `genai-service-health`)

## Detection queries

```promql
increase(genai_rate_limiter_failed_open_total[5m]) > 0
```

## Investigation

1. Read gateway logs for `event=rate_limiter_failed_open`. The `reason` field is the Redis exception type and message.
2. Check the Redis address the process is using. In dev it is `GENAI_REDIS_URL`. Outside dev, `read_secret` may replace it when `/vault/secrets/redis.json` is a `redis://` or `rediss://` URL.
3. From a gateway pod, confirm the Redis endpoint accepts a connection. Do not print the URL if it contains a password.

## Manual mitigation (only if automation failed)

1. Fail-open is the success path for this failure. Intervene when Redis stays down, not when a single request was allowed.
2. Restore Redis, or delete `testing/chaos/redis-outage.yaml` if that partition is still applied. The experiment namespace is `chaos-testing`, not `genai`.
3. Do not turn fail-open off to hide the alert.

## Rollback / recovery verification

1. `GenaiRateLimiterFailedOpen` is clear.
2. `increase(genai_rate_limiter_failed_open_total[5m])` stays 0.
3. New gateway logs do not contain `rate_limiter_failed_open`.

## Related

- Postmortems: none
- Code: `application/rate_limiting/limiter.py`
- Chaos: `testing/chaos/redis-outage.yaml`
