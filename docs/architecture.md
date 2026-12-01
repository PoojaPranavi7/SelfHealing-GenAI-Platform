# Architecture

context.md §5 names four loops: observe, decide, act, verify. Each diagram is the code and manifests in this repository. A step that is only a class or a chart, and is not on the default path, is labeled as such.

## Provider-health loop

`HealthScheduler` polls every provider from `build_router` every 5 seconds. `ModelRouter.generate` skips a provider whose breaker is open, then tries the next name in `GENAI_MOCK_PROVIDER_CHAIN`. The default chain is `mock:healthy`. `VLLMProvider` and `VertexProvider` are not in that list. The scheduler does not reorder providers.

```mermaid
flowchart TD
  tick[HealthScheduler poll every 5s]
  sample[provider.health_check]
  streak{Open breaker and 3 healthy samples}
  probe[generate a health-probe inside the breaker]
  request[POST /v1/generate]
  open{Breaker open}
  skip[Skip this provider]
  call[with_retries and run_with_timeout]
  next[Next provider in the static chain]
  done[First success, or 503 if all fail]

  tick --> sample --> streak
  streak -->|yes| probe
  request --> open
  open -->|yes| skip --> next
  open -->|no| call
  call -->|error| next
  call -->|ok| done
  next --> open
```

`make_breaker` opens after 5 failures and uses a 30 second reset timeout. The probe calls `provider.generate` with prompt `health-probe`. pybreaker, not a separate recovery module, moves the breaker state. There is no `application/resilience/recovery.py`.

## Pod-health loop

The gateway container in `helm/genai-platform/templates/rollout.yaml` has startup, liveness, and readiness probes (`/healthz`, `/healthz`, `/readyz`). The vLLM container in `templates/vllm-deployment.yaml` has startup and readiness probes on `/health`. It has no liveness probe. A vLLM process that exits is restarted by the Deployment. A hung vLLM process is not restarted by a liveness probe. The PodDisruptionBudget selects the gateway.

```mermaid
flowchart TD
  gwProbe[Gateway startup, liveness, readiness]
  vllmProbe[vLLM startup and readiness on /health]
  gwFail{Gateway liveness fails}
  vllmExit{vLLM process exits}
  restart[kubelet restarts that container]
  ready[Readiness removes or returns the pod on the Service]
  pdb[PodDisruptionBudget limits voluntary disruption]

  gwProbe --> gwFail
  gwFail -->|yes| restart --> ready
  vllmProbe --> vllmExit
  vllmExit -->|yes| restart
  ready --> pdb
```

## Capacity loop

The HPA targets the gateway Rollout and uses CPU. It is on by default (`autoscaling.minReplicas` 2). The KEDA `ScaledObject` targets Deployment `vllm` and queries `genai_inference_queue_depth{job="vllm"}`. The chart renders it only when `keda.enabled` is true. That flag defaults to false, and `keda.serverAddress` has no default. The gateway does not export `genai_inference_queue_depth`.

`recovery/workflows/scale_up_on_queue.py` reads the same series from `PROMETHEUS_URL`. If `min_over_time(...[2m])` is above `QUEUE_DEPTH_THRESHOLD`, it sets Deployment `vllm` replicas to the current count plus one, and not above `VLLM_MAX_REPLICAS`. If the current count is already at the cap, it does not patch.

```mermaid
flowchart TD
  cpu[Gateway CPU]
  hpa[HPA min 2 max from values]
  rollout[Rollout pod count]
  queue[Prometheus series genai_inference_queue_depth]
  keda[KEDA ScaledObject when keda.enabled]
  script[scale_up_on_queue.py]
  cap{Current replicas less than VLLM_MAX_REPLICAS}
  patch[Patch Deployment/vllm replicas plus 1]
  hold[Leave replicas unchanged]

  cpu --> hpa --> rollout
  queue --> keda
  queue --> script --> cap
  cap -->|yes| patch
  cap -->|no| hold
```

## Release loop

`templates/rollout.yaml` is a canary: weights 10, 25, 50, then 100. After each `setWeight` it runs `AnalysisTemplate` `error-and-latency`. The error-rate query is the gateway 5xx ratio for `revision={{ .canary }}` and succeeds below 0.02. The p95 query uses `genai_request_duration_seconds_bucket` with `boundary="gateway"` and succeeds below 2.0. `failureLimit` is 1, so the second failed measurement aborts the Rollout. `interval` is 1 minute and `consecutiveSuccessLimit` is 2. No canary has been run from this checkout. The analysis address is `.Values.analysis.prometheusAddress`, default empty.

```mermaid
flowchart TD
  step[Canary setWeight 10, 25, 50, 100]
  analysis[AnalysisTemplate error-and-latency]
  metrics{Gateway 5xx ratio under 0.02 and p95 under 2.0s}
  advance[Next step]
  abort[Rollout aborts the canary]
  stable[Stable ReplicaSet keeps serving]

  step --> analysis --> metrics
  metrics -->|two successes| advance --> step
  metrics -->|second failure| abort --> stable
```
