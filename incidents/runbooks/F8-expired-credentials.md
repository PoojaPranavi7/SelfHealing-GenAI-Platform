# F8: Expired credentials

**Severity:** page
**Automated response:** The catalog says to re-fetch the secret from Vault. `read_secret` reads `/vault/secrets/<name>` on each call, but `get_settings` caches `Settings` for the life of the process, so a re-rendered file is not applied until a new process starts.
**When to intervene:** The new process still fails provider calls after the Vault secret has been replaced and the pod has been restarted.

## Symptoms

- Alert: none. M4.2 has no auth-error alert. `genai_requests_total` status `500` counts every provider failure, so this change does not add an alert on it.
- Dashboards: `observability/grafana/service-health.json` (uid `genai-service-health`)

## Detection queries

```promql
# No query. status="500" on genai_requests_total is not an auth error.
```

## Investigation

1. Search gateway logs for provider errors. Do not log or paste secret values, tokens, or service-account JSON.
2. Confirm the Vault Agent annotations on the gateway pod and that the files under `/vault/secrets` were re-rendered. The gateway policy reads `secret/data/genai/vertex`, `secret/data/genai/postgres`, `secret/data/genai/redis`, and `secret/data/genai/pagerduty`.
3. Vertex generation uses Application Default Credentials. The provider does not read a key file from Git. Workload Identity is `roles/aiplatform.user` on the `genai-gateway` Google service account.

## Manual mitigation (only if automation failed)

1. Replace the Vault secret. Do not commit the new value.
2. Restart the gateway pods so a new process constructs `Settings` and reads the re-rendered files.
3. If Vertex still rejects the identity, the Google service account binding is the next check. Do not create a service-account key.

## Rollback / recovery verification

1. Gateway pods are `Ready` after the restart.
2. Provider calls for the affected provider return status `200` on `genai_requests_total`.
3. `GenaiGatewayErrorBudgetBurnFast` is not firing because of those failures.

## Related

- Postmortems: none
- Code: `application/config.py`, `application/providers/vertex.py`, `security/vault/README.md`, `security/vault/policies/genai-gateway.hcl`, `terraform/main.tf`
