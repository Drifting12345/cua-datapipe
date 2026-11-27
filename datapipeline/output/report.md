# MyPCBench trajectory graph

This is an offline candidate graph, not a verified task generator.

- App nodes: 24; API operation nodes: 238
- App co-occurrence edges: 220
- Directed cross-app data-flow edges: 0
- Inferred data edges: 21
- Write/read candidate edges: 17
- Episodes found / selected: 552 / 320
- Selected episodes with explicit API calls: 162

## Selected runs

- `full-glm53flash-claude-20261027`; score source: `results/full-glm53flash-claude-20261027/judge-gemini31flashlite-tensoris-20261030-v5/scores.json`; base image: `unknown`
- `full-kimik3-max-tensoris-20261120`; score source: `results/full-kimik3-max-tensoris-20261120/judge-gemini31flashlite-tensoris-20261120-v1/scores.json`; base image: `cbb69a74da6ff22e76af749cb6e1fe1a0808d9715075f614d5c44d120420f7d2`
- `full-qwen38max-tensoris-20261031`; score source: `results/full-qwen38max-tensoris-20261031/judge-gemini31flashlite-tensoris-20261031-v1/scores.json`; base image: `cbb69a74da6ff22e76af749cb6e1fe1a0808d9715075f614d5c44d120420f7d2`

## Cross-app data-flow candidates

- No cross-app data reuse met the evidence rules.

## Frequent operation relations

- data_reuse_inferred: `api:hoolichat:GET:/api/conversations` → `api:hoolichat:GET:/api/conversations/{id}/messages` (24 observations; example `full-glm53flash-claude-20261027/aggregation-f010`)
- write_then_read_candidate: `api:hoolimail:POST:/api/drafts` → `api:hoolimail:GET:/api/drafts` (18 observations; example `full-glm53flash-claude-20261027/long_horizon-f014`)
- write_then_read_candidate: `api:lockedin:POST:/api/posts` → `api:lockedin:GET:/api/posts` (15 observations; example `full-glm53flash-claude-20261027/long_horizon-f041`)
- data_reuse_inferred: `api:hoolichat:GET:/api/conversations` → `api:hoolichat:GET:/api/messages` (8 observations; example `full-glm53flash-claude-20261027/long_horizon-f049`)
- write_then_read_candidate: `api:hoolimail:POST:/api/emails` → `api:hoolimail:GET:/api/emails` (7 observations; example `full-glm53flash-claude-20261027/long_horizon-f051`)
- data_reuse_inferred: `api:hoolichat:GET:/api/conversations/{id}/messages` → `api:hoolichat:GET:/api/conversations/{id}/messages` (6 observations; example `full-kimik3-max-tensoris-20261120/hard_app-f007`)
- write_then_read_candidate: `api:hoolicalendar:POST:/api/events` → `api:hoolicalendar:GET:/api/events` (5 observations; example `full-glm53flash-claude-20261027/long_horizon-f038`)
- data_reuse_inferred: `api:hoolichat:GET:/api/messages` → `api:hoolichat:GET:/api/conversations/{id}/messages` (4 observations; example `full-glm53flash-claude-20261027/long_horizon-f048`)
- data_reuse_inferred: `api:hoolichat:POST:/api/messages` → `api:hoolichat:GET:/api/conversations/{id}/messages` (4 observations; example `full-glm53flash-claude-20261027/long_horizon-f049`)
- write_then_read_candidate: `api:hoolimail:PUT:/api/emails` → `api:hoolimail:GET:/api/emails` (4 observations; example `full-kimik3-max-tensoris-20261120/long_horizon-f042`)
- write_then_read_candidate: `api:hooliwork:POST:/api/channels/{id}/messages` → `api:hooliwork:GET:/api/channels/{id}/messages` (3 observations; example `full-glm53flash-claude-20261027/long_horizon-f020`)
- write_then_read_candidate: `api:hooliwork:POST:/api/dms/{id}/messages` → `api:hooliwork:GET:/api/dms/{id}/messages` (3 observations; example `full-glm53flash-claude-20261027/hard_app-f033`)
- data_reuse_inferred: `api:hoolichat:GET:/api/messages` → `api:hoolichat:GET:/api/messages` (2 observations; example `full-glm53flash-claude-20261027/long_horizon-f048`)
- write_then_read_candidate: `api:hangrydash:POST:/api/cart` → `api:hangrydash:GET:/api/cart` (2 observations; example `full-kimik3-max-tensoris-20261120/long_horizon-f050`)
- write_then_read_candidate: `api:hoolicalendar:PATCH:/api/events/{id}` → `api:hoolicalendar:GET:/api/events/{id}` (2 observations; example `full-glm53flash-claude-20261027/hard_app-f033`)

## Interpretation

App co-occurrence comes from expected apps in task metadata, not observed navigation.
API calls found in multi-command shell steps are nodes but their combined output is not assigned to any one call.
GUI clicks and screenshots are not converted into semantic operations.
Matched values are heuristic evidence; neither judge scores nor this graph prove a state change.
Pin a VM image, replay candidate tasks, and compare state before publishing new tasks.
