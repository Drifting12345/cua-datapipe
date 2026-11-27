#!/usr/bin/env python3
"""Extract episode-scoped object and state evidence from structured API calls.

Only complete JSON responses from a single local API call are attributed to
that call. Exported object references are ordinals local to one episode; raw
IDs, field values, commands and response bodies stay in memory only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shlex
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from build_graph import (LOCAL_URL, PIPELINE_DIR, ROOT, WRITE_METHODS, discover_runs,
                         display_path, extract_operations, read_tool_calls,
                         score_file_for_run)


MAX_RESPONSE = 500_000
MAX_RECORDS = 2_000
ID_FIELDS = ("id", "uuid", "canonical_id")
IGNORED_FIELDS = {"created_at", "updated_at", "world_id", "actor_id"}


def response_json(text: str | None):
    if not text or len(text) > MAX_RESPONSE:
        return None
    value = text.strip()
    if value.startswith("```json") and value.endswith("```"):
        value = value[7:-3].strip()
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return None


def resource_type(route: str) -> str:
    parts = [part for part in route.split("/") if part and part != "{id}"]
    return parts[-1] if parts else "unknown"


def response_records(value, route: str) -> tuple[str, list[dict], bool]:
    """Return type, records, and whether the JSON is a complete collection."""
    kind = resource_type(route)
    if isinstance(value, list):
        rows = value
        complete = True
    elif isinstance(value, dict):
        collections = [(key, item) for key, item in value.items()
                       if isinstance(item, list) and key not in {"errors", "warnings"}]
        preferred = next(((key, item) for key, item in collections if key == kind), None)
        if preferred is None and not any(key in value for key in ID_FIELDS) and len(collections) == 1:
            preferred = collections[0]
        if preferred is not None:
            kind, rows = preferred
            complete = True
        elif any(key in value for key in ID_FIELDS):
            rows, complete = [value], False
        else:
            rows, complete = [], False
    else:
        rows, complete = [], False
    if len(rows) > MAX_RECORDS or not all(isinstance(row, dict) for row in rows):
        return kind, [], False
    return kind, rows, complete


def record_id(row: dict) -> str | None:
    for key in ID_FIELDS:
        value = row.get(key)
        if isinstance(value, (str, int)) and str(value):
            return str(value)
    return None


def scalar_fields(row: dict, prefix: str = "") -> dict[str, str]:
    result = {}
    for key, value in row.items():
        if key in IGNORED_FIELDS:
            continue
        name = f"{prefix}.{key}" if prefix else key
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            result[name] = str(value)
        elif isinstance(value, dict) and len(prefix.split(".")) < 2:
            result.update(scalar_fields(value, name))
    return result


def request_fields(command: str) -> tuple[dict[str, str], str | None, str | None]:
    """Parse URL, query and literal JSON data from a simple curl segment."""
    found = LOCAL_URL.search(command)
    if not found:
        return {}, None, None
    url = urlsplit(found.group().rstrip(".,]}"))
    fields = {f"query:{key}": val for key, val in parse_qsl(url.query)}
    fields.update({f"path:{i}": part for i, part in enumerate(url.path.split("/"))
                   if part and (part.isdigit() or "-" in part or "@" in part)})
    try:
        argv = shlex.split(command)
    except ValueError:
        argv = []
    for i, arg in enumerate(argv):
        if arg in {"-d", "--data", "--data-raw", "--data-binary", "--json"} and i + 1 < len(argv):
            body = response_json(argv[i + 1])
            if isinstance(body, dict):
                fields.update({f"body:{key}": value for key, value in scalar_fields(body).items()})
    return fields, url.query, url.path


def eligible_value(value: str, field: str, request_field: str,
                   instruction: str, background: set[str], same_app: bool) -> bool:
    if not value or value.casefold() in background or value.casefold() in instruction.casefold():
        return False
    if field in ID_FIELDS and same_app and (request_field.startswith("path:") or
                                            request_field.endswith(":id")):
        return len(value) >= 2
    if len(value) < 8 or value.isdigit() or value.casefold() in {"true", "false", "null"}:
        return False
    if any(word in field.casefold() or word in request_field.casefold()
           for word in ("token", "secret", "password", "cookie", "authorization", "api_key")):
        return False
    # Ordinary account addresses and machine timestamps are weak provenance.
    if field.endswith("_email") or field in {"email", "created_at", "updated_at"}:
        return False
    return True


def inspect_episode(operations: list, episode: str, task_id: str,
                    instruction: str, background: set[str]) -> dict:
    refs: dict[tuple[str, str, str], str] = {}
    latest_fields: dict[str, list[tuple[int, str, str, str, str]]] = defaultdict(list)
    reads: list[dict] = []
    writes: list[dict] = []
    write_attempts: list[dict] = []
    flows: list[dict] = []
    changes: list[dict] = []
    previous_reads: dict[tuple[str, str, str], tuple[int, dict]] = {}
    intervening_writes: list[tuple[int, str, str, str]] = []
    parsed = 0
    for index, op in enumerate(operations):
        request, query, raw_path = request_fields(op.command)
        for field, value in request.items():
            producers = latest_fields.get(value, [])
            # A common value in several response objects cannot identify a
            # particular source object, even when the scalar matches exactly.
            if len({(item[2], item[3]) for item in producers}) != 1:
                continue
            for src_index, src_app, src_ref, src_field, src_op in producers:
                if operations[src_index].batch >= op.batch:
                    continue
                if not eligible_value(value, src_field, field, instruction, background,
                                      src_app == op.app):
                    continue
                flows.append({"source": src_op, "target": op.node_id,
                              "source_object": src_ref, "source_field": src_field,
                              "target_field": field, "source_call": src_index,
                              "target_call": index, "cross_app": src_app != op.app})
        if op.method in WRITE_METHODS:
            intervening_writes.append((index, op.app, op.route, resource_type(op.route)))
            if raw_path:
                parts = [part for part in raw_path.split("/") if part]
                route_parts = [part for part in op.route.split("/") if part]
                for actual, normalized in zip(parts, route_parts):
                    if normalized != "{id}":
                        continue
                    matches = [(kind, ref) for (app, kind, rid), ref in refs.items()
                               if app == op.app and rid == actual]
                    if len(matches) == 1:
                        kind, ref = matches[0]
                        write_attempts.append({"operation": op.node_id, "object": ref,
                                               "object_type": f"entity:{op.app.lower()}:{kind}",
                                               "call": index, "evidence": "request_targets_seen_id; success_unverified"})
        value = response_json(op.result) if not op.result_error else None
        if value is None:
            continue
        parsed += 1
        kind, rows, complete = response_records(value, op.route)
        identified = {}
        full_rows = {}
        for row in rows:
            rid = record_id(row)
            if rid is None:
                continue
            key = (op.app, kind, rid)
            if key not in refs:
                refs[key] = f"object:{episode}:{len(refs) + 1}"
            ref = refs[key]
            identified[rid] = scalar_fields(row)
            full_rows[rid] = row
            event = {"operation": op.node_id, "object": ref,
                     "object_type": f"entity:{op.app.lower()}:{kind}", "call": index,
                     "fields": sorted(identified[rid])}
            if op.method in {"GET", "HEAD"}:
                reads.append(event)
                for field, item in identified[rid].items():
                    latest_fields[item].append((index, op.app, ref, field, op.node_id))
            elif op.method in WRITE_METHODS:
                writes.append(event)
        raw_command = op.tool_command or ""
        direct_read = bool(re.fullmatch(r"\s*curl\b[^\n;|&]*\s*", raw_command, re.I))
        if (op.method == "GET" and direct_read and len(identified) == len(rows)
                and (complete or len(identified) == 1)):
            snapshot_key = (op.app, raw_path or op.route, query or "")
            prior = previous_reads.get(snapshot_key)
            if prior is not None:
                prior_index, prior_rows = prior
                candidates = [item for item in intervening_writes
                              if prior_index < item[0] < index and item[1] == op.app
                              and (item[2] == op.route or item[3] == kind)]
                if candidates:
                    before_ids, after_ids = set(prior_rows), set(full_rows)
                    changed = {rid: sorted(key for key in prior_rows[rid].keys() | full_rows[rid].keys()
                                           if prior_rows[rid].get(key) != full_rows[rid].get(key))
                               for rid in before_ids & after_ids}
                    changed = {rid: fields for rid, fields in changed.items() if fields}
                    if before_ids != after_ids or changed:
                        changes.append({"read_operation": op.node_id,
                                        "write_operations": sorted({operations[item[0]].node_id for item in candidates}),
                                        "before_call": prior_index, "after_call": index,
                                        "added_objects": [refs[(op.app, kind, rid)] for rid in sorted(after_ids - before_ids)],
                                        "removed_count": len(before_ids - after_ids),
                                        "updated_objects": [{"object": refs[(op.app, kind, rid)], "fields": fields}
                                                            for rid, fields in sorted(changed.items())],
                                        "evidence": "direct_single_curl_json_before_after; write_in_between; causality_unverified"})
            previous_reads[snapshot_key] = (index, full_rows)
    return {"episode": episode, "task_id": task_id, "calls": len(operations),
            "json_responses": parsed, "objects": len(refs),
            "reads": reads, "writes": writes, "write_attempts": write_attempts,
            "field_flows": flows,
            "state_changes": changes}


def build(tasks_path: Path, runs: list[Path], min_score: float) -> tuple[dict, list[dict]]:
    tasks = {row["id"]: row for row in json.loads(tasks_path.read_text(encoding="utf-8"))}
    variables_path = tasks_path.parent / "variables.json"
    variables = json.loads(variables_path.read_text(encoding="utf-8")) if variables_path.exists() else {}
    background = {str(value).casefold() for key, value in variables.items()
                  if isinstance(value, (str, int)) and ("EMAIL" in key or "USER" in key)}
    episodes = []
    sources = []
    stats = Counter()
    for run in runs:
        result_root = run / "results" if (run / "results").is_dir() else run
        run_root = result_root.parent
        score_file = score_file_for_run(run_root)
        if score_file is None:
            continue
        score_data = json.loads(score_file.read_text(encoding="utf-8"))
        scores = {row["task_id"]: row.get("score") for row in score_data.get("rows", [])}
        manifest = run_root / "manifest.json"
        metadata = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else {}
        sources.append({"run": run_root.name, "score_file": display_path(score_file),
                        "score_file_sha256": hashlib.sha256(score_file.read_bytes()).hexdigest(),
                        "base_image_sha256": metadata.get("base_image_sha256")})
        for task_dir in sorted(result_root.iterdir()):
            if task_dir.name not in tasks or not (task_dir / "messages.json").exists():
                continue
            score = scores.get(task_dir.name)
            if not isinstance(score, (int, float)) or score < min_score:
                continue
            try:
                calls = read_tool_calls(task_dir / "messages.json")
            except (OSError, ValueError, TypeError):
                stats["episode_parse_errors"] += 1
                continue
            operations = [op for call in calls for op in extract_operations(call)]
            episode = inspect_episode(operations, f"{run_root.name}/{task_dir.name}",
                                      task_dir.name, tasks[task_dir.name]["instruction"], background)
            episodes.append(episode)
            stats.update({"selected_episodes": 1, "api_calls": episode["calls"],
                          "json_responses": episode["json_responses"],
                          "object_instances": episode["objects"],
                          "object_reads": len(episode["reads"]),
                          "object_writes": len(episode["writes"]),
                          "object_write_attempts": len(episode["write_attempts"]),
                          "field_flows": len(episode["field_flows"]),
                          "cross_app_flows": sum(item["cross_app"] for item in episode["field_flows"]),
                          "state_changes": len(episode["state_changes"])})
    edge_map = {}
    for episode in episodes:
        for relation, items in (("reads_object_type", episode["reads"]),
                                ("writes_object_type", episode["writes"]),
                                ("targets_seen_object", episode["write_attempts"])):
            for item in items:
                key = (item["operation"], item["object_type"], relation, None, None)
                edge_map.setdefault(key, {"weight": 0, "episodes": set()})
                edge_map[key]["weight"] += 1
                edge_map[key]["episodes"].add(episode["episode"])
        for item in episode["field_flows"]:
            relation = "cross_app_field_reuse_observed" if item["cross_app"] else "field_reuse_observed"
            key = (item["source"], item["target"], relation,
                   item["source_field"], item["target_field"])
            edge_map.setdefault(key, {"weight": 0, "episodes": set()})
            edge_map[key]["weight"] += 1
            edge_map[key]["episodes"].add(episode["episode"])
    edges = [{"source": src, "target": dst, "relation": relation,
              "source_field": src_field, "target_field": dst_field,
              "weight": row["weight"], "episode_count": len(row["episodes"]),
              "examples": sorted(row["episodes"])[:3]}
             for (src, dst, relation, src_field, dst_field), row in sorted(edge_map.items())]
    graph = {"schema_version": 1, "status": "candidate_evidence_not_verified_causality",
             "sources": {"tasks": display_path(tasks_path),
                         "tasks_sha256": hashlib.sha256(tasks_path.read_bytes()).hexdigest(),
                         "background_values_sha256": (hashlib.sha256(variables_path.read_bytes()).hexdigest()
                                                      if variables_path.exists() else None),
                         "runs": sources},
             "method": {"objects": "Episode-scoped IDs from complete JSON single-call responses",
                        "field_flows": "Exact field value reuse in a later request; task and background values excluded",
                        "state_changes": "Structured GET snapshots around a same-app write; causality unverified",
                        "privacy": "No raw object IDs, values, commands, response bodies or credentials exported"},
             "stats": dict(sorted(stats.items())), "edges": edges}
    return graph, episodes


def write_report(graph: dict, path: Path) -> None:
    stats = graph["stats"]
    flows = sorted((edge for edge in graph["edges"]
                    if edge["relation"] in {"field_reuse_observed", "cross_app_field_reuse_observed"}),
                   key=lambda edge: -edge["weight"])
    lines = ["# MyPCBench object-level evidence", "",
             "This is trajectory evidence, not a causal or executable task graph.", "",
             f"- Scored episodes: {stats.get('selected_episodes', 0)}",
             f"- Local API calls: {stats.get('api_calls', 0)}; complete JSON responses: {stats.get('json_responses', 0)}",
             f"- Episode-scoped object instances: {stats.get('object_instances', 0)}",
             f"- Object reads / write responses / targeted write attempts: "
             f"{stats.get('object_reads', 0)} / {stats.get('object_writes', 0)} / "
             f"{stats.get('object_write_attempts', 0)}",
             f"- Field reuses: {stats.get('field_flows', 0)}; cross-app: {stats.get('cross_app_flows', 0)}",
             f"- Before/after HTTP state differences in archived rollouts: {stats.get('state_changes', 0)}",
             "", "## Observed field flows", ""]
    for edge in flows[:20]:
        lines.append(f"- `{edge['source']}` `{edge['source_field']}` → "
                     f"`{edge['target']}` `{edge['target_field']}` "
                     f"({edge['weight']} matches in {edge['episode_count']} episodes)")
    if not flows:
        lines.append("- No field flow met the conservative rules.")
    lines += ["", "## Limits", "",
              "Only a complete JSON response attributable to one local API call can create an object instance.",
              "A write attempt targets an observed ID but does not prove HTTP success or a state change.",
              "An archived before/after difference requires comparable reads around a write; no such complete chain was found.",
              "The separate pinned-VM HooliMail pilot is in `pilot_state_evidence.json`.",
              "Cross-app zero means no matching field provenance met these rules; it is not evidence that the benchmark has no cross-app workflows.",
              "No raw IDs, values, commands or response bodies are exported.", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=Path, default=ROOT / "tasks/final/all_tasks_with_grading.json")
    parser.add_argument("--results-root", type=Path, default=ROOT / "results")
    parser.add_argument("--result-dir", type=Path, action="append", default=[])
    parser.add_argument("--min-score", type=float, default=1.0)
    parser.add_argument("--output", type=Path, default=PIPELINE_DIR / "output")
    args = parser.parse_args()
    runs = args.result_dir or discover_runs(args.results_root)
    if not runs:
        parser.error("no result runs found")
    graph, episodes = build(args.tasks.resolve(), [run.resolve() for run in runs], args.min_score)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "object_graph.json").write_text(json.dumps(graph, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_report(graph, args.output / "object_report.md")
    with (args.output / "object_evidence.jsonl").open("w", encoding="utf-8") as handle:
        for episode in episodes:
            if episode["objects"] or episode["field_flows"] or episode["state_changes"]:
                handle.write(json.dumps(episode, ensure_ascii=False) + "\n")
    print(json.dumps(graph["stats"], sort_keys=True))


if __name__ == "__main__":
    main()
