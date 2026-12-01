# F9: Zone outage

**Severity:** page
**Automated response:** The catalog says the workload reschedules across zones. The cluster is GKE Autopilot in one region. The chart does not set `topologySpreadConstraints`. The scheduler can place a pod on another ready node only when that node fits the pod.
**When to intervene:** Pods stay Pending because no remaining node has capacity. vLLM also needs a GPU node and the `nvidia.com/gpu` toleration.

## Symptoms

- Alert: `GenaiNodeNotReady`
- Dashboards: `observability/grafana/service-health.json` (uid `genai-service-health`), `observability/grafana/gpu.json` (uid `genai-gpu`)

## Detection queries

```promql
kube_node_status_condition{condition="Ready",status="true"} == 0
```

## Investigation

1. `kubectl get nodes` and note which nodes are `NotReady`.
2. `kubectl get pods -A -l app.kubernetes.io/name=vllm -o wide` and `kubectl get pods -A -l app.kubernetes.io/name=genai-platform -o wide`.
3. For any Pending pod, `kubectl describe pod` and read the scheduler message. GPU pods will not land on a node without an accelerator.

`testing/chaos/provider-down.yaml` is a pod-failure proxy for this failure. It does not make a node `NotReady`.

## Manual mitigation (only if automation failed)

1. Do not cordon healthy nodes to force a spread during the outage.
2. If the gateway pods are Pending, leave their resource requests as charted and wait for Autopilot to add a node, or reduce replicas only enough to fit the nodes that are still Ready.
3. If vLLM is Pending and no GPU node is Ready, traffic depends on the next provider in the router chain. Do not point those calls at a new project.

## Rollback / recovery verification

1. `GenaiNodeNotReady` is clear for the nodes that returned.
2. Gateway and vLLM pods are `Running` and `Ready`.
3. Gateway error ratio is back under the fast burn threshold in `GenaiGatewayErrorBudgetBurnFast`.

## Related

- Postmortems: none
- Code: `terraform/main.tf`, `helm/genai-platform/templates/vllm-deployment.yaml`, `helm/genai-platform/templates/rollout.yaml`
- Chaos: `testing/chaos/provider-down.yaml`
