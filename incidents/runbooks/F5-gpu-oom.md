# F5: GPU OOM

**Severity:** ticket
**Automated response:** The catalog says to shed concurrent requests and reduce batch size. The gateway does not implement that control.
**When to intervene:** The vLLM container is OOMKilled, or it stays memory-starved for more than 5 minutes.

## Symptoms

- Alert: none. M4.2 has no GPU memory alert. No GPU memory series is defined, so this change does not add one.
- Dashboards: `observability/grafana/gpu.json` (uid `genai-gpu`). The "GPU memory used" panel has an empty target. "Inference queue depth" is `genai_inference_queue_depth{job="vllm"}` and is not a memory gauge.

## Detection queries

```promql
# No query. A DCGM memory series is not defined in M4.2.
```

## Investigation

1. `kubectl describe pod -n <namespace> -l app.kubernetes.io/name=vllm` and look for `OOMKilled` in the last state.
2. Compare that with the chart limits: memory limit `32Gi`, shared memory emptyDir `1Gi`, GPU limit `nvidia.com/gpu: 1`.
3. Do not treat queue depth as proof of OOM.

## Manual mitigation (only if automation failed)

1. There is no batch or concurrency shed to turn on. Lower incoming traffic, or scale the vLLM Deployment only if another GPU node is free.
2. Leave the memory limit in place until a reviewed chart change. Do not raise it from the node shell.
3. Delete `testing/chaos/provider-down.yaml` if that pod-failure is still applied. It is a proxy for this class of outage, not a memory fault.

## Rollback / recovery verification

1. The vLLM pod is `Ready` and its last state is not `OOMKilled`.
2. `GenaiVllmPodRestarting` is not firing because of repeated OOM kills.
3. Provider `vllm` p95 is at or below 2.0s when traffic returns.

## Related

- Postmortems: none
- Code: `helm/genai-platform/templates/vllm-deployment.yaml`, `observability/grafana/gpu.json`
