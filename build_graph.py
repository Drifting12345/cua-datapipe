#!/usr/bin/env python3
"""Build evidence-labelled MyPCBench application and API-operation graphs.

The graph is a candidate-generation aid, not an executable task specification.
Only explicit local HTTP API calls are promoted to operation nodes. Raw GUI
coordinates, shell commands, response bodies, and matched data values are never
written to the output.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import re
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


PIPELINE_DIR = Path(__file__).resolve().parent
ROOT = PIPELINE_DIR.parent if PIPELINE_DIR.name == "datapipeline" else PIPELINE_DIR
PORT_APPS = {
    3001: "Gringotts", 3002: "BatBucks", 3003: "OddsMarket",
    3004: "HooliChat", 3005: "HooliWork", 3006: "ETaxi",
    3007: "HangryDash", 3008: "TableFind", 3009: "Kwik-E-Mart",
    3010: "HooliShop", 3011: "Dinoco Airlines", 3012: "Cheskepdia",
    3013: "SprintBoard", 3014: "LockedIn", 3015: "SpeedTax",
    3016: "HooliMail", 3017: "HooliCalendar",
}
LOCAL_URL = re.compile(r"https?://(?:localhost|127\.0\.0\.1):30\d{2}(?:/[^\s\"'<>|;)]*)?", re.I)
CURL = re.compile(r"\bcurl\b[^\n;|]*", re.I)
PY_HTTP = re.compile(
    r"\b(?:requests|httpx)\.(get|post|put|patch|delete|head)\s*\(\s*[fFrR]*[\"']"
    r"(https?://(?:localhost|127\.0\.0\.1):30\d{2}[^\"']*)[\"']",
    re.I,
)
QWEN_BASH = re.compile(
    r"<function=bash>.*?<parameter=command>\s*(.*?)\s*</parameter>", re.I | re.S
)
TOKEN = re.compile(
    r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"
    r"|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"
    r"|\b[A-Za-z][A-Za-z0-9]{1,24}[-_][A-Za-z0-9_-]*\d[A-Za-z0-9_-]*\b",
    re.I,
)
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@dataclass
class ToolCall:
    batch: int
    name: str
    command: str
    result: str | None = None
    result_error: bool = False


@dataclass
class Operation:
    batch: int
    app: str
    method: str
    route: str
    command: str
    result: str | None
    result_error: bool
    tool_command: str | None = None

    @property
    def node_id(self) -> str:
        return f"api:{slug(self.app)}:{self.method}:{self.route}"


def slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def display_path(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def tokens(text: str) -> set[str]:
    return {match.group().casefold() for match in TOKEN.finditer(text)}


def response_text(block: dict) -> str:
    content = block.get("content", [])
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            item.get("text", "") for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        )
    return ""


def read_tool_calls(path: Path) -> list[ToolCall]:
    messages = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(messages, list):
        return []
    calls: list[ToolCall] = []
    by_id: dict[str, ToolCall] = {}
    for batch, message in enumerate(messages):
        if not isinstance(message, dict):
            continue
        blocks = message.get("content", [])
        if not isinstance(blocks, list):
            continue
        for block in blocks:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use":
                name = str(block.get("name", ""))
                input_data = block.get("input", {})
                command = input_data.get("command", "") if isinstance(input_data, dict) else ""
                call = ToolCall(batch, name, str(command))
                calls.append(call)
                if block.get("id"):
                    by_id[str(block["id"])] = call
            elif block.get("type") == "tool_result":
                call = by_id.get(str(block.get("tool_use_id", "")))
                if call is not None:
                    call.result = response_text(block)
                    call.result_error = bool(block.get("is_error", False))
            elif block.get("type") == "text" and message.get("role") == "assistant":
                # Qwen's archived messages embed tool calls as text and omit
                # structured tool results. These can yield nodes, not data edges.
                for match in QWEN_BASH.finditer(str(block.get("text", ""))):
                    calls.append(ToolCall(batch, "bash", match.group(1)))
    return calls


def curl_method(segment: str) -> str:
    explicit = re.search(r"(?:^|\s)(?:-X|--request)\s+['\"]?(GET|POST|PUT|PATCH|DELETE|HEAD)\b", segment, re.I)
    if explicit:
        return explicit.group(1).upper()
    if re.search(r"(?:^|\s)(?:-G|--get)(?:\s|$)", segment):
        return "GET"
    if re.search(r"(?:^|\s)(?:-I|--head)(?:\s|$)", segment):
        return "HEAD"
    if re.search(r"(?:^|\s)(?:-d|--data(?:-raw|-binary|-urlencode)?|--json|-F|--form)(?:\s|=)", segment):
        return "POST"
    return "GET"


def normalize_route(path: str) -> str:
    parts = []
    for part in path.rstrip("/").split("/"):
        if not part:
            continue
        if (
            any(char.isdigit() for char in part)
            or "@" in part or "$" in part or "{" in part
            or "}" in part or len(part) > 32
            or re.fullmatch(r"[0-9a-f]{8,}", part, re.I)
        ):
            parts.append("{id}")
        else:
            parts.append(part.lower())
    return "/" + "/".join(parts)


def operation_for_url(batch: int, command: str, method: str, url: str,
                      result: str | None, result_error: bool,
                      tool_command: str | None = None) -> Operation | None:
    parsed = urlsplit(url.rstrip(".,]}"))
    try:
        port = parsed.port
    except ValueError:
        return None
    app = PORT_APPS.get(port)
    if app is None or not (parsed.path.startswith("/api/") or parsed.path == "/graphql"):
        return None
    return Operation(batch, app, method, normalize_route(parsed.path), command,
                     result, result_error, tool_command)


def extract_operations(call: ToolCall) -> list[Operation]:
    if call.name != "bash":
        return []
    found: list[tuple[str, str, str]] = []
    for match in CURL.finditer(call.command):
        segment = match.group()
        for url in LOCAL_URL.finditer(segment):
            found.append((curl_method(segment), url.group(), segment))
    for match in PY_HTTP.finditer(call.command):
        found.append((match.group(1).upper(), match.group(2), match.group()))
    # A compound shell call has one combined result; assigning it to a
    # particular endpoint would invent data provenance.
    unique_calls = list(dict.fromkeys(found))
    result = call.result if len(unique_calls) == 1 else None
    operations = []
    for method, url, segment in unique_calls:
        op = operation_for_url(call.batch, segment, method, url,
                               result, call.result_error, call.command)
        if op is not None:
            operations.append(op)
    return operations


def add_edge(edges: dict, source: str, target: str, relation: str,
             episode: str, task_id: str, directed: bool = True) -> None:
    key = (source, target, relation)
    row = edges.setdefault(key, {
        "source": source, "target": target, "relation": relation,
        "directed": directed, "weight": 0, "examples": [], "tasks": set(),
    })
    row["weight"] += 1
    row["tasks"].add(task_id)
    if len(row["examples"]) < 5 and episode not in row["examples"]:
        row["examples"].append(episode)


def add_operation_evidence(operations: list[Operation], task_id: str,
                           episode: str, instruction: str, nodes: dict,
                           edges: dict, background_tokens: set[str] | None = None) -> Counter:
    stats = Counter()
    task_tokens = tokens(instruction) | (background_tokens or set())
    latest_producer: dict[str, int] = {}
    latest_write: dict[tuple[str, str], int] = {}
    for index, op in enumerate(operations):
        node = nodes.setdefault(op.node_id, {
            "id": op.node_id, "kind": "api_operation", "app": op.app,
            "method": op.method, "route": op.route, "calls": 0,
            "tasks": set(), "runs": set(),
        })
        node["calls"] += 1
        node["tasks"].add(task_id)
        node["runs"].add(episode.split("/", 1)[0])
        stats["operation_calls"] += 1
        request_tokens = tokens(op.command) - task_tokens
        sources: set[int] = set()
        for value in request_tokens:
            prior = latest_producer.get(value)
            if prior is not None and operations[prior].batch < op.batch:
                sources.add(prior)
        for prior in sources:
            add_edge(edges, operations[prior].node_id, op.node_id,
                     "data_reuse_inferred", episode, task_id)
            stats["data_edges_observed"] += 1
        key = (op.app, op.route)
        prior_write = latest_write.get(key)
        if op.method in {"GET", "HEAD"} and prior_write is not None:
            if operations[prior_write].batch < op.batch:
                add_edge(edges, operations[prior_write].node_id, op.node_id,
                         "write_then_read_candidate", episode, task_id)
                stats["write_read_edges_observed"] += 1
        if op.method in WRITE_METHODS and op.result is not None and not op.result_error:
            latest_write[key] = index
        if op.result is not None and not op.result_error:
            # Remove identifiers already supplied by the caller or task.
            produced = tokens(op.result[:500_000]) - tokens(op.command) - task_tokens
            if len(produced) <= 500:
                for value in produced:
                    latest_producer[value] = index
                stats["calls_with_usable_result"] += 1
    return stats


def score_file_for_run(run: Path) -> Path | None:
    candidates = list(run.glob("judge-*/scores.json"))
    return max(candidates, key=lambda path: path.stat().st_mtime) if candidates else None


def discover_runs(root: Path) -> list[Path]:
    # Auto-discovery picks completed 184-task batches. Explicit --result-dir
    # can inspect a smaller pilot without changing this default.
    return sorted(
        path for path in root.glob("*/results")
        if sum(1 for p in path.iterdir() if p.is_dir() and (p / "messages.json").is_file()) >= 184
    )


def build(tasks_path: Path, runs: list[Path], min_score: float) -> dict:
    tasks = json.loads(tasks_path.read_text(encoding="utf-8"))
    task_by_id = {task["id"]: task for task in tasks}
    variables_path = tasks_path.parent / "variables.json"
    variables = json.loads(variables_path.read_text(encoding="utf-8")) if variables_path.exists() else {}
    background_tokens = tokens(str(variables.get("MICHAEL_EMAIL", "")))
    nodes: dict[str, dict] = {}
    edges: dict[tuple[str, str, str], dict] = {}
    stats = Counter()
    for task in tasks:
        apps = sorted(set(task.get("apps_involved") or []))
        for app in apps:
            node_id = f"app:{slug(app)}"
            row = nodes.setdefault(node_id, {
                "id": node_id, "kind": "app", "label": app,
                "task_count": 0,
            })
            row["task_count"] += 1
        for i, left in enumerate(apps):
            for right in apps[i + 1:]:
                add_edge(edges, f"app:{slug(left)}", f"app:{slug(right)}",
                         "task_cooccurrence", task["id"], task["id"], False)
    run_sources = []
    for run in runs:
        result_root = run / "results" if (run / "results").is_dir() else run
        run_root = result_root.parent
        score_path = score_file_for_run(run_root)
        scores = {}
        if score_path is not None:
            score_data = json.loads(score_path.read_text(encoding="utf-8"))
            scores = {row["task_id"]: row.get("score") for row in score_data.get("rows", [])}
        manifest_path = run_root / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
        run_sources.append({
            "run": run_root.name,
            "score_file": display_path(score_path) if score_path else None,
            "score_file_sha256": hashlib.sha256(score_path.read_bytes()).hexdigest() if score_path else None,
            "base_image_sha256": manifest.get("base_image_sha256"),
        })
        for task_dir in sorted(result_root.iterdir()):
            if not task_dir.is_dir() or not (task_dir / "messages.json").is_file():
                continue
            stats["episodes_found"] += 1
            task = task_by_id.get(task_dir.name)
            if task is None:
                stats["episodes_unknown_task"] += 1
                continue
            score = scores.get(task_dir.name)
            if not isinstance(score, (int, float)) or score < min_score:
                stats["episodes_below_score_or_unscored"] += 1
                continue
            stats["episodes_selected"] += 1
            try:
                calls = read_tool_calls(task_dir / "messages.json")
            except (OSError, ValueError, TypeError):
                stats["episodes_parse_error"] += 1
                continue
            operations = [op for call in calls for op in extract_operations(call)]
            stats["tool_calls"] += len(calls)
            stats["episodes_with_api_calls"] += bool(operations)
            episode = f"{run_root.name}/{task_dir.name}"
            stats.update(add_operation_evidence(operations, task_dir.name,
                                                episode, task["instruction"],
                                                nodes, edges, background_tokens))
    # Project only observed operation-level data reuse to the app layer.
    # This is kept separate from metadata co-occurrence and is still inferred.
    for edge in list(edges.values()):
        if edge["relation"] != "data_reuse_inferred":
            continue
        source_app = nodes[edge["source"]]["app"]
        target_app = nodes[edge["target"]]["app"]
        if source_app == target_app:
            continue
        source_id = f"app:{slug(source_app)}"
        target_id = f"app:{slug(target_app)}"
        key = (source_id, target_id, "app_data_flow_inferred")
        projected = edges.setdefault(key, {
            "source": source_id, "target": target_id,
            "relation": "app_data_flow_inferred", "directed": True,
            "weight": 0, "examples": [], "tasks": set(),
        })
        projected["weight"] += edge["weight"]
        projected["tasks"].update(edge["tasks"])
        for example in edge["examples"]:
            if len(projected["examples"]) < 5 and example not in projected["examples"]:
                projected["examples"].append(example)
    for node in list(nodes.values()):
        if node["kind"] == "api_operation":
            app_id = f"app:{slug(node['app'])}"
            nodes.setdefault(app_id, {
                "id": app_id, "kind": "app", "label": node["app"], "task_count": 0,
            })
            add_edge(edges, app_id, node["id"], "contains_operation",
                     "catalog", "catalog")
    serial_nodes = []
    for node in sorted(nodes.values(), key=lambda value: value["id"]):
        item = dict(node)
        for key in ("tasks", "runs"):
            if key in item:
                item[key] = sorted(item[key])
        serial_nodes.append(item)
    serial_edges = []
    for edge in sorted(edges.values(), key=lambda value:
                       (value["relation"], value["source"], value["target"])):
        item = dict(edge)
        item["task_count"] = len(item.pop("tasks"))
        serial_edges.append(item)
    return {
        "schema_version": 1,
        "method": {
            "app_edges": "Task metadata co-occurrence; undirected, not a dependency",
            "operation_nodes": "Explicit localhost HTTP /api or /graphql calls in bash tool inputs",
            "data_edges": "Opaque value in one tool result reused in a later HTTP call input; inferred",
            "write_read_edges": "Write call with non-error tool result followed by read of same route; HTTP success and state change unverified",
            "app_data_flow": "Projection of cross-app operation data reuse; inferred, not task co-occurrence",
            "score_filter": f"task-level judge score >= {min_score}; not step-level proof",
            "privacy": "No raw commands, response text, screenshots, or matched values exported",
        },
        "sources": {"tasks": display_path(tasks_path), "runs": run_sources,
                    "task_file_sha256": hashlib.sha256(tasks_path.read_bytes()).hexdigest(),
                    "background_values_file": display_path(variables_path) if variables_path.exists() else None,
                    "background_values_sha256": hashlib.sha256(variables_path.read_bytes()).hexdigest() if variables_path.exists() else None},
        "stats": dict(sorted(stats.items())),
        "nodes": serial_nodes,
        "edges": serial_edges,
    }


def write_report(graph: dict, path: Path) -> None:
    nodes = Counter(node["kind"] for node in graph["nodes"])
    edges = Counter(edge["relation"] for edge in graph["edges"])
    stats = graph["stats"]
    lines = [
        "# MyPCBench trajectory graph", "",
        "This is an offline candidate graph, not a verified task generator.", "",
        f"- App nodes: {nodes['app']}; API operation nodes: {nodes['api_operation']}",
        f"- App co-occurrence edges: {edges['task_cooccurrence']}",
        f"- Directed cross-app data-flow edges: {edges['app_data_flow_inferred']}",
        f"- Inferred data edges: {edges['data_reuse_inferred']}",
        f"- Write/read candidate edges: {edges['write_then_read_candidate']}",
        f"- Episodes found / selected: {stats.get('episodes_found', 0)} / {stats.get('episodes_selected', 0)}",
        f"- Selected episodes with explicit API calls: {stats.get('episodes_with_api_calls', 0)}",
        "", "## Selected runs", "",
    ]
    for run in graph["sources"]["runs"]:
        lines.append(f"- `{run['run']}`; score source: `{run['score_file']}`; "
                     f"base image: `{run['base_image_sha256'] or 'unknown'}`")
    lines += ["", "## Cross-app data-flow candidates", ""]
    app_flows = sorted((edge for edge in graph["edges"]
                        if edge["relation"] == "app_data_flow_inferred"),
                       key=lambda edge: -edge["weight"])
    for edge in app_flows[:10]:
        lines.append(f"- `{edge['source']}` → `{edge['target']}` "
                     f"({edge['weight']} observations, {edge['task_count']} tasks)")
    if not app_flows:
        lines.append("- No cross-app data reuse met the evidence rules.")
    lines += ["", "## Frequent operation relations", ""]
    ranked = sorted((edge for edge in graph["edges"] if edge["relation"] in
                     {"data_reuse_inferred", "write_then_read_candidate"}),
                    key=lambda edge: -edge["weight"])
    for edge in ranked[:15]:
        lines.append(f"- {edge['relation']}: `{edge['source']}` → "
                     f"`{edge['target']}` ({edge['weight']} observations; "
                     f"example `{edge['examples'][0]}`)")
    if not ranked:
        lines.append("- No operation relation met the conservative evidence rules.")
    lines += ["", "## Interpretation", "",
              "App co-occurrence comes from expected apps in task metadata, not observed navigation.",
              "API calls found in multi-command shell steps are nodes but their combined output is not assigned to any one call.",
              "GUI clicks and screenshots are not converted into semantic operations.",
              "Matched values are heuristic evidence; neither judge scores nor this graph prove a state change.",
              "Pin a VM image, replay candidate tasks, and compare state before publishing new tasks.", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def write_app_diagram(graph: dict, output: Path) -> None:
    """Export a small view of inferred cross-app data flow, if Graphviz exists."""
    app_labels = {node["id"]: node["label"] for node in graph["nodes"]
                  if node["kind"] == "app"}
    flows = [edge for edge in graph["edges"]
             if edge["relation"] == "app_data_flow_inferred"]
    used = {endpoint for edge in flows for endpoint in
            (edge["source"], edge["target"])}
    lines = [
        "digraph app_data_flow {",
        '  graph [rankdir=LR, bgcolor="white", label="Inferred cross-app data reuse", labelloc=t];',
        '  node [shape=box, style="rounded,filled", fillcolor="#e8f1ff", color="#5075a5"];',
        '  edge [color="#5075a5", fontcolor="#34506d"];',
    ]
    for node_id in sorted(used):
        lines.append(f"  {json.dumps(node_id)} [label={json.dumps(app_labels[node_id])}];")
    for edge in flows:
        lines.append(f"  {json.dumps(edge['source'])} -> {json.dumps(edge['target'])} "
                     f"[label={json.dumps(str(edge['weight']))}, penwidth={1 + min(edge['weight'], 8) / 3:.2f}];")
    if not flows:
        lines.append('  no_evidence [shape=note, fillcolor="#fff4dc", color="#b08a40", '
                     'label="No cross-app API data reuse met the evidence rules"];')
    lines.append("}")
    dot_path = output / "app_data_flow.dot"
    dot_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if shutil.which("dot"):
        subprocess.run(["dot", "-Tpng", str(dot_path), "-o",
                        str(output / "app_data_flow.png")], check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=Path,
                        default=ROOT / "tasks/final/all_tasks_with_grading.json")
    parser.add_argument("--results-root", type=Path, default=ROOT / "results")
    parser.add_argument("--result-dir", type=Path, action="append", default=[],
                        help="Explicit run directory; repeat for multiple runs")
    parser.add_argument("--min-score", type=float, default=1.0)
    parser.add_argument("--output", type=Path, default=PIPELINE_DIR / "output")
    args = parser.parse_args()
    runs = args.result_dir or discover_runs(args.results_root)
    if not runs:
        parser.error("no result runs found; pass --result-dir")
    graph = build(args.tasks.resolve(), [path.resolve() for path in runs], args.min_score)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "graph.json").write_text(
        json.dumps(graph, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    write_report(graph, args.output / "report.md")
    write_app_diagram(graph, args.output)
    print(f"Wrote graph and report under {args.output}")
    print(json.dumps(graph["stats"], ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
