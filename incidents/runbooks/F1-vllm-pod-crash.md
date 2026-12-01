# F1: vLLM pod crash

**Severity:** page
**Automated response:** The kubelet restarts the vLLM container when its process exits.
**When to intervene:** The vLLM container has restarted more than 3 times in 10 minutes.

## Symptoms

- Alert: `GenaiVllmPodRestarting`
- Dashboards: `observability/grafana/gpu.json` (uid `genai-gpu`), `observability/grafana/service-health.json` (uid `genai-service-health`)

## Detection queries

```promql
sum by (namespace, pod) (
  increase(kube_pod_container_status_restarts_total{container="vllm"}[10m])
) > 3
```

## Investigation

1. List vLLM pods and restart counts: `kubectl get pods -A -l app.kubernetes.io/name=vllm`.
2. Read the last terminated state: `kubectl describe pod -n <namespace> <pod>`.
3. Read the container log for the current and previous instance: `kubectl logs -n <namespace> <pod> -c vllm --previous`.

The vLLM container has startup and readiness probes on `/health`. It has no liveness probe. A restart in this alert is a process exit, not a failed liveness probe.

## Manual mitigation (only if automation failed)

1. If the pod stays `CrashLoopBackOff` after the restarts above, confirm a node with `cloud.google.com/gke-accelerator` can schedule it.
2. Confirm the container args still point at the configured model. The chart default is the placeholder `{{MODEL_NAME}}`.
3. Delete the pod so the Deployment recreates it once: `kubectl delete pod -n <namespace> <pod>`.

## Rollback / recovery verification

1. `GenaiVllmPodRestarting` is clear.
2. The pod is `Ready` and `/health` succeeds.
3. `sum(rate(genai_requests_total{boundary="provider",provider="vllm",status="200"}[5m]))` is present when traffic is flowing.

## Related

- Postmortems: none
- Code: `helm/genai-platform/templates/vllm-deployment.yaml`
- Chaos: `testing/chaos/pod-kill.yaml`
