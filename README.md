# Self-healing GenAI platform

## Overview

This repository is a FastAPI gateway that accepts `POST /v1/generate`, applies a per-caller rate limit, flags a fixed set of prompt-injection phrases without blocking, and calls providers in a static order with retries, a timeout, and a circuit breaker. The process that `build_router` constructs uses `MockProvider` entries from `GENAI_MOCK_PROVIDER_CHAIN` (default `mock:healthy`). `VLLMProvider` and `VertexProvider` are implemented and are not constructed there.

Helm charts, Terraform, Argo CD application manifests, Prometheus rules, Grafana dashboard JSON, a Locust file, Chaos Mesh experiment files, runbooks, and two recovery scripts are in the tree. This checkout has no git remote. `INC-001` has no Chaos Mesh timestamps. No cluster apply has been recorded here.

## Architecture

```mermaid
flowchart TD
  caller[HTTP client]
  gw[FastAPI POST /v1/generate]
  rl[SlowAPI rate limit and throttle key]
  safety[Injection phrases logged, request not blocked]
  router[Static provider order]
  mock[MockProvider]
  vllm[VLLMProvider class]
  vertex[VertexProvider class]
  usage[In-memory SQLite usage rows]
  otel[OTLP traces and metrics]
  stdout[JSON logs on stdout]

  caller --> gw
  gw --> rl
  gw --> safety
  gw --> router
  router --> mock
  vllm -.->|not constructed by build_router| router
  vertex -.->|not constructed by build_router| router
  gw --> usage
  gw --> otel
  gw --> stdout
```

There is no chatbot UI. `X-API-Key` selects the rate-limit bucket. It is not checked against a store. The router is not LiteLLM. Postgres is defined in `docker-compose.yml` and `migrations/001_usage_events.sql`; the running gateway writes usage to an in-memory SQLite connection. The process does not serve `/metrics`. OpenTelemetry exports OTLP. `genai_rate_limiter_failed_open_total` is a `prometheus_client` counter and is not mounted on an HTTP route.

Control loops: [docs/architecture.md](docs/architecture.md). SLO text: [docs/slo.md](docs/slo.md). STRIDE notes: [docs/threat-model.md](docs/threat-model.md).

## Quickstart

`docker-compose.yml` requires `POSTGRES_PASSWORD` to parse, including when Postgres is not started. The gateway container listens on port 8000 and uses Redis at `redis://redis:6379/0`.

```bash
export POSTGRES_PASSWORD=local
docker compose up --build gateway redis
```

`model` is required. With the default chain the provider name is `mock`, and `config/pricing.yaml` has no `mock` price, so this call returns HTTP 500 `PricingNotConfiguredError`:

```bash
curl -sS -X POST http://127.0.0.1:8000/v1/generate \
  -H 'content-type: application/json' \
  -d '{"prompt":"hello","model":"{{MODEL_NAME}}","max_tokens":16}'
```

A 200 from the mock provider requires the gateway environment `GENAI_MOCK_PROVIDER_CHAIN=vllm:healthy` so the provider name matches a price in `config/pricing.yaml`. That variable is not set in `docker-compose.yml`. `{{MODEL_NAME}}` is a placeholder string, not a loaded model. Compose also defines `mock-vllm` (nginx on port 8080 inside the network). The gateway process does not call it unless something else is changed to construct `VLLMProvider`.

## Deploy to GKE

Terraform in [terraform/](terraform/) creates an Autopilot cluster, the `genai-gateway` Google service account, `roles/aiplatform.user`, and a Workload Identity binding. It does not create a VPC, a Vault cluster, or a service-account key. `project` and `region` are required variables. The Terraform CLI has not been run in this checkout.

The chart is [helm/genai-platform/](helm/genai-platform/). The gateway is an Argo Rollouts `Rollout` with probes, a PodDisruptionBudget, an HPA on CPU, a NetworkPolicy, and an `AnalysisTemplate` named `error-and-latency`. vLLM is a separate Deployment. The KEDA `ScaledObject` is rendered only when `keda.enabled` is true (default false). `serviceMonitor.enabled` defaults to false. Image repository and model strings still contain `{{OWNER}}` and `{{MODEL_NAME}}`.

Argo CD manifests:

- [gitops/argocd/root-app.yaml](gitops/argocd/root-app.yaml) points at `gitops/argocd/apps/` and uses `https://github.com/{{OWNER}}/self-healing-genai-platform.git`.
- [gitops/argocd/apps/genai-platform.yaml](gitops/argocd/apps/genai-platform.yaml) syncs the chart into namespace `genai` with [gitops/envs/dev.yaml](gitops/envs/dev.yaml) only. There is no production values file. `replicaCount` in that overlay does not set Rollout replicas; the HPA `minReplicas` is 2.

Jaeger values for chart `jaegertracing/jaeger-operator` are in [observability/jaeger/values.yaml](observability/jaeger/values.yaml). Alertmanager routing is in [observability/alerting/alertmanager.yaml](observability/alerting/alertmanager.yaml) and uses `${PAGERDUTY_ROUTING_KEY}`, `${SLACK_WARNINGS_WEBHOOK}`, and `${SLACK_INFO_WEBHOOK}`. Those values are not in Git.

## Running the demo scenarios

The eight items from context.md §12, and what this checkout can actually do:

1. Kill the vLLM pod, fall back to Vertex, then return. `testing/chaos/pod-kill.yaml` selects `app.kubernetes.io/name=vllm` in namespace `chaos-testing`. The gateway router does not send traffic to vLLM or Vertex. A pod kill does not move traffic between those providers.
2. Open the circuit breaker by hand, shed, then close it from a health probe. The breaker opens after 5 failures in `application/resilience/circuit_breaker.py`. There is no HTTP route that opens it. `HealthScheduler` probes an open breaker after 3 healthy `health_check` samples. Provider order is not rearranged by health.
3. Broken image, failed canary, Rollouts abort. `helm/genai-platform/templates/rollout.yaml` and `analysistemplate.yaml` define the canary and the `error-and-latency` analysis. No broken release has been pushed from this checkout.
4. Locust load, HPA scale up, then scale down. `testing/load/locustfile.py` posts to `/v1/generate`. CI runs it for 20 seconds against mock-vLLM at `http://127.0.0.1:8080`, not against the gateway, and not against Vertex. The HPA scales the gateway Rollout on CPU. That scale-up has not been recorded.
5. Grafana dashboards. JSON files: `observability/grafana/service-health.json`, `model-performance.json`, `gpu.json`, `cost-and-usage.json`. Service health queries `genai_requests_total` and `genai_request_duration_seconds_bucket`. GPU memory, TTFT, token, and cost panels have empty targets. The app does not expose those series on `/metrics`.
6. Postmortem from alert through corrective action. Runbooks are `incidents/runbooks/F1-*.md` through `F10-*.md`. The template is `incidents/postmortems/TEMPLATE.md`. `INC-001-vllm-saturation.md` is a draft with no timeline. No GitHub issues exist yet (`TODO(gh-issue)`).
7. Rotate a Vault secret and pick it up without a restart. `read_secret` reads `/vault/secrets/<name>` on each call. `get_settings` caches `Settings` for the process lifetime, so a re-rendered file is not applied until a new process starts. See `security/vault/README.md` and `incidents/runbooks/F8-expired-credentials.md`.
8. CI lint, types, tests, image scan, signed image, deploy via Argo CD. `.github/workflows/ci.yml` runs Ruff, mypy, pytest, Bandit, pip-audit, Trivy filesystem scan on pull requests, Checkov, and a 20-second Locust run. `.github/workflows/image.yml` builds on a `v*.*.*` tag, scans the image, attaches an SPDX SBOM, and signs the digest with keyless Cosign. CI does not deploy. Argo CD sync is the manifest in `gitops/argocd/`, and it still has `{{OWNER}}`.

Chaos experiment files and the Chaos Mesh 2.8.9 install command are described in `testing/chaos/` and were previously applied only as YAML. They select namespace `chaos-testing` and are not on a schedule.

## Repo layout

Tree from context.md §10:

```
self-healing-genai-platform/
├── application/
│   ├── api/
│   ├── gateway/
│   ├── model_router/
│   ├── resilience/
│   │   ├── retries.py
│   │   ├── timeouts.py
│   │   ├── circuit_breaker.py
│   │   ├── fallback.py
│   │   └── recovery.py
│   ├── health_checks/
│   ├── rate_limiting/
│   ├── token_tracking/
│   ├── cost_calculator/
│   └── safety/
├── model-serving/
│   ├── vllm/
│   └── vertex_ai/
├── kubernetes/
│   ├── deployments/
│   ├── probes/
│   ├── autoscaling/
│   ├── pdb/
│   ├── network-policies/
│   └── resource-limits/
├── helm/
│   └── genai-platform/
├── gitops/
│   ├── argocd/
│   └── argo-rollouts/
├── terraform/
├── security/
│   ├── vault/
│   ├── scanning/
│   └── policies/
├── observability/
│   ├── prometheus/
│   ├── grafana/
│   ├── opentelemetry/
│   ├── loki/
│   └── alerting/
├── recovery/
│   ├── policies/
│   ├── workflows/
│   └── health_validation/
├── testing/
│   ├── unit/
│   ├── integration/
│   ├── load/
│   └── chaos/
├── incidents/
│   ├── runbooks/
│   ├── postmortems/
│   └── corrective-actions/
├── docs/
│   ├── architecture.md
│   ├── slo.md
│   └── threat-model.md
├── .github/
│   └── workflows/
├── context.md
└── README.md
```

Not in this checkout: `application/resilience/fallback.py`, `application/resilience/recovery.py`, `model-serving/vertex_ai/`, `kubernetes/`, `security/scanning/`, `security/policies/`, `observability/opentelemetry/`, `recovery/policies/`, `recovery/health_validation/`, `testing/unit/`, `testing/integration/`, `incidents/corrective-actions/`, `context.md`. Tests live under `tests/`. Tracing code lives under `application/observability/`. Also present and not in that tree: `Dockerfile`, `docker-compose.yml`, `migrations/`, `config/pricing.yaml`, `gitops/envs/dev.yaml`, `observability/jaeger/`, `checkov.yaml`, `SECURITY.md`.

## Contributing

Python 3.11. Install with `pip install -e . --group dev`. Before a change, run `ruff check .`, `ruff format --check .`, `mypy application`, and `pytest`. Do not commit `.env` files, Vault payloads, cloud credentials, or real API keys. Do not add `pip-audit --ignore-unfixed`, a `.trivyignore`, or a Checkov skip in order to clear a scan. Time-bounded exceptions are described in `SECURITY.md` and need an issue link and an expiry date. Recovery scripts that import the Kubernetes client need `pip install --group ops` (`kubernetes==37.0.3`).

## License

This checkout has no `LICENSE` file.
