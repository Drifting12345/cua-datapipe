# MyPCBench object-level evidence

This is trajectory evidence, not a causal or executable task graph.

- Scored episodes: 320
- Local API calls: 1809; complete JSON responses: 49
- Episode-scoped object instances: 123
- Object reads / write responses / targeted write attempts: 117 / 7 / 7
- Field reuses: 12; cross-app: 0
- Before/after HTTP state differences in archived rollouts: 0

## Observed field flows

- `api:hoolicalendar:GET:/api/events` `id` → `api:hoolicalendar:GET:/api/events/{id}` `path:3` (3 matches in 1 episodes)
- `api:hoolicalendar:GET:/api/events` `id` → `api:hoolicalendar:PATCH:/api/events/{id}` `path:3` (2 matches in 1 episodes)
- `api:sprintboard:GET:/api/tasks/{id}` `id` → `api:sprintboard:GET:/api/tasks/{id}` `path:3` (2 matches in 1 episodes)
- `api:sprintboard:GET:/api/tasks/{id}` `id` → `api:sprintboard:GET:/api/tasks/{id}/relations` `path:3` (2 matches in 1 episodes)
- `api:hoolicalendar:GET:/api/events` `id` → `api:hoolicalendar:PUT:/api/events/{id}` `path:3` (1 matches in 1 episodes)
- `api:hoolimail:GET:/api/emails` `id` → `api:hoolimail:GET:/api/emails` `query:id` (1 matches in 1 episodes)
- `api:hoolimail:GET:/api/emails` `id` → `api:hoolimail:GET:/api/emails/{id}` `path:3` (1 matches in 1 episodes)

## Limits

Only a complete JSON response attributable to one local API call can create an object instance.
A write attempt targets an observed ID but does not prove HTTP success or a state change.
An archived before/after difference requires comparable reads around a write; no such complete chain was found.
The separate pinned-VM HooliMail pilot is in `pilot_state_evidence.json`.
Cross-app zero means no matching field provenance met these rules; it is not evidence that the benchmark has no cross-app workflows.
No raw IDs, values, commands or response bodies are exported.
