# Manual logging

With file logging allowed, root uses `events.jsonl` for events and `state.md` for current state in the setup directory. If file logging is prohibited, create no directory and keep both in a permitted conversation checkpoint.

Append each event immediately, including scope changes, assignments, phases, findings, decisions, checks, evidence references, questions, notices and releases.

Record [reviewer timing](../orchestrator/setup.md#reviewer-timing) and each reviewer’s assignment phase. In low effort builds retain the first publication checkpoint across switches and recovery.

```json
{"seq":12,"actor":"w_client","checkpoint":"C2","pass":"P4","event":"FIX","id":"F1","evidence":"timeout test passed"}
```

Then refresh state with last sequence, scope, checkpoint, phase, agents and access, pending reports, issue states, checks, final integration and next actions. Log every [integration reset](../orchestrator/review.md#reset-rules) and clear final integration in state even at the same checkpoint. Record fresh integration before CLOSE and confirmed stops and remaining work before each handoff.

Qualify local IDs in public reports when sessions may overlap in numbering. For example, `build1/F1` and `review1/F1` can name distinct issues. For the same issue keep the first public label and record the mapping in the receiving session.

On recovery replay events since the last state update. For a doubtful checkpoint follow [recovery](../protocol.md#recovery). Log the new checkpoint and clear stale passes, candidate and publication credit in state. Record reconciliation before issuing filtered checkpoints and fresh authorizations. Require a fresh submission before closing a recovered build.

Standard build excerpt after initial reports.

```text
root C1 reports validated and acknowledged, all access including helpers stopped | SWITCH WRITE w_client P3
w_client C1 P3 SUBMIT guard POST | timeout test passed | GET untested | all access including helpers stopped
root C2 ADVANCE REVIEW w_client P4 paused | r_retry P5 and r_read P6 read-only
```
