# Vault

The gateway policy is `security/vault/policies/genai-gateway.hcl`. It grants `read` on these KV v2 paths and no others:

- `secret/data/genai/vertex`
- `secret/data/genai/postgres`
- `secret/data/genai/redis`
- `secret/data/genai/pagerduty`

No service-account JSON is stored in Git. The files below are rendered at runtime.

## Dev and test

Dev does not require these secrets. For a file-based test, write the secret document to `/vault/secrets/<name>` (`vertex.json`, `postgres.json`, `redis.json`, or `pagerduty.json`). If that file is missing, the process uses the matching environment variable: `GENAI_VERTEX`, `GENAI_POSTGRES`, `GENAI_REDIS_URL`, or `GENAI_PAGERDUTY`. When `redis.json` is a `redis://` or `rediss://` URL, it replaces `GENAI_REDIS_URL`. A JSON document still counts as present, and the connection string stays the environment variable.

## Production

`staging` and `prod` refuse to start when a secret is missing from both the file and the environment variable. The gateway pod annotations run the Vault Agent Injector with role `genai-gateway`. The agent renders each path to `/vault/secrets/<name>.json` as JSON. The application reads that file first.

## Rotation

Replace the value at the same Vault path. The Vault Agent re-renders `/vault/secrets/<name>.json`. The application reads the file on the next `read_secret` call; the secret body is not cached.

## Alertmanager credentials

`observability/alerting/alertmanager.yaml` is a template. The PagerDuty routing key and the Slack webhook URLs are not in Git. Vault Agent Injector substitutes them when it renders the Alertmanager config.

## Vault path

KV v2 path: `secret/data/observability/alertmanager`

| Field | Placeholder |
|---|---|
| `PAGERDUTY_ROUTING_KEY` | `${PAGERDUTY_ROUTING_KEY}` |
| `SLACK_WARNINGS_WEBHOOK` | `${SLACK_WARNINGS_WEBHOOK}` |
| `SLACK_INFO_WEBHOOK` | `${SLACK_INFO_WEBHOOK}` |

The Kubernetes auth role `alertmanager` may read this path. Bind that role to the Alertmanager service account. Do not store the Vault root token or unseal keys in this repo.

## Injector

Annotate the Alertmanager pod:

```yaml
vault.hashicorp.com/agent-inject: "true"
vault.hashicorp.com/role: "alertmanager"
vault.hashicorp.com/agent-inject-secret-alertmanager.env: "secret/data/observability/alertmanager"
vault.hashicorp.com/agent-inject-template-alertmanager.env: |
  {{- with secret "secret/data/observability/alertmanager" -}}
  PAGERDUTY_ROUTING_KEY={{ .Data.data.PAGERDUTY_ROUTING_KEY }}
  SLACK_WARNINGS_WEBHOOK={{ .Data.data.SLACK_WARNINGS_WEBHOOK }}
  SLACK_INFO_WEBHOOK={{ .Data.data.SLACK_INFO_WEBHOOK }}
  {{- end }}
```

The injector writes those three fields to `/vault/secrets/alertmanager.env`. It does not commit them and it does not write them into Git.

## Secret

kube-prometheus-stack loads Alertmanager config from a Secret key named `alertmanager.yaml`. Render the template with the injected values and store only that rendered document in the Secret:

```bash
set -a
. /vault/secrets/alertmanager.env
set +a
envsubst < observability/alerting/alertmanager.yaml > /tmp/alertmanager.yaml
kubectl create secret generic alertmanager \
  --namespace monitoring \
  --from-file=alertmanager.yaml=/tmp/alertmanager.yaml \
  --dry-run=client -o yaml | kubectl apply -f -
rm /tmp/alertmanager.yaml
```

Point the chart at that Secret (`alertmanager.alertmanagerSpec.configSecret: alertmanager`). The apply runs in the cluster, where the env file exists. The rendered file is deleted after the Secret is updated. Re-run the render when a Vault field changes; the injector refreshes `/vault/secrets/alertmanager.env` on its own.
