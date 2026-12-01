# INC-001: vLLM saturation

**Status:** DRAFT. No Chaos Mesh run has been recorded. Do not fill the timeline until the drill has been executed.

## Summary

Not written. There is no experiment result, alert firing, or recovery time to summarize.

## Timeline (UTC)

| Time (UTC) | Event |
| --- | --- |
| | No Chaos Mesh run has been recorded. |

## Impact

| | |
| --- | --- |
| Users | Not recorded |
| Requests | Not recorded |
| Duration | Not recorded |
| Cost | Not recorded |

## Detection

Not recorded. The runbook for vLLM slowness is `incidents/runbooks/F2-vllm-slow-responses.md`. Its alert is `GenaiVllmLatencySlow`. That alert has not been observed for this incident.

## Response

Not recorded. The experiment that matches this drill is `testing/chaos/network-delay.yaml` (2s delay on vLLM pods in `chaos-testing` for 5 minutes). It has not been applied.

## Root cause (5 whys)

1. Why: Unknown. No drill has been run.
2. Why: Unknown. No drill has been run.
3. Why: Unknown. No drill has been run.
4. Why: Unknown. No drill has been run.
5. Why: Unknown. No drill has been run.

## What went well

- Not recorded.

## What went badly

- Not recorded.

## Where we got lucky

- Not recorded.

## Action items

| Action | Owner | Severity | Due date | Tracking link |
| --- | --- | --- | --- | --- |
| Record the drill timestamps and replace this draft | | | | TODO(gh-issue) |

Run the drill before editing the timeline. From a cluster where Chaos Mesh 2.8.9 is installed, apply `testing/chaos/network-delay.yaml` against pods in `chaos-testing`, watch Prometheus and the service-health dashboard, then delete the experiment. Send the UTC times for apply, first alert, and delete. Those three times are what the timeline needs. This file stays a draft until then.
