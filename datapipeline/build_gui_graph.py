#!/usr/bin/env python3
"""Add conservatively grounded GUI operations to the MyPCBench evidence graph.

An arbitrary click is not a semantic operation. Automatic extraction recognizes
only an address-bar focus, typed localhost app URL, and Enter sequence. The
individual and visual-cluster reviews pin before/after screenshot evidence.
Neither source proves durable task success; the pinned VM pilot is separate.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit

from build_graph import PORT_APPS, ROOT, slug


def parse_pyautogui(action: str) -> tuple[str, tuple] | None:
    """Read literal single-call actions without executing trajectory code."""
    if not action.startswith("pyautogui.") or len(action) > 2000:
        return None
    try:
        tree = ast.parse(action, mode="eval").body
        if not isinstance(tree, ast.Call) or not isinstance(tree.func, ast.Attribute):
            return None
        if not isinstance(tree.func.value, ast.Name) or tree.func.value.id != "pyautogui":
            return None
        return tree.func.attr, tuple(ast.literal_eval(arg) for arg in tree.args)
    except (SyntaxError, ValueError, TypeError, RecursionError):
        return None


def read_trajectory(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def address_bar_focus(parsed: tuple[str, tuple] | None) -> bool:
    if parsed is None:
        return False
    name, args = parsed
    if name == "hotkey":
        keys = tuple(str(arg).lower() for arg in args)
        return keys in {("ctrl", "l"), ("ctrl", "t")}
    if name == "click" and len(args) >= 2:
        x, y = args[:2]
        return isinstance(x, (int, float)) and isinstance(y, (int, float)) and 240 <= x <= 1100 and 55 <= y <= 115
    return False


def is_enter(parsed: tuple[str, tuple] | None) -> bool:
    if parsed is None:
        return False
    name, args = parsed
    return name in {"press", "hotkey"} and len(args) == 1 and str(args[0]).lower() in {"enter", "return"}


def navigation_app(events: list[dict], index: int) -> str | None:
    parsed = parse_pyautogui(str(events[index].get("action", "")))
    if parsed is None or parsed[0] not in {"typewrite", "write"} or not parsed[1]:
        return None
    raw = parsed[1][0]
    if not isinstance(raw, str) or not raw.startswith(("http://", "https://")):
        return None
    url = urlsplit(raw)
    try:
        port = url.port
    except ValueError:
        return None
    if url.hostname not in {"localhost", "127.0.0.1"} or port not in PORT_APPS:
        return None
    if not any(address_bar_focus(parse_pyautogui(str(events[j].get("action", ""))))
               for j in range(max(0, index - 3), index)):
        return None
    if not any(is_enter(parse_pyautogui(str(events[j].get("action", ""))))
               for j in range(index + 1, min(len(events), index + 3))):
        return None
    return PORT_APPS[port]


def add_observation(nodes: dict, node_id: str, app: str, operation: str,
                    label: str, evidence: str, episode: str) -> None:
    row = nodes.setdefault(node_id, {"id": node_id, "kind": "gui_semantic_operation",
                                     "app": app, "operation": operation, "label": label,
                                     "evidence": evidence, "observations": 0,
                                     "tasks": set(), "runs": set(), "examples": []})
    if row["app"] != app or row["operation"] != operation or row["evidence"] != evidence:
        raise ValueError(f"conflicting GUI node: {node_id}")
    row["observations"] += 1
    run, task = episode.split("/", 1)
    row["tasks"].add(task)
    row["runs"].add(run)
    if episode not in row["examples"] and len(row["examples"]) < 5:
        row["examples"].append(episode)


def build(operation_graph: dict, annotations: dict, pilot: dict,
          root: Path = ROOT, clusters: dict | None = None,
          cluster_reviews: dict | None = None) -> dict:
    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    stats = Counter()
    action_counts = Counter()
    selected: dict[tuple[str, str], tuple[Path, list[dict]]] = {}
    for source in operation_graph["sources"]["runs"]:
        run = source["run"]
        score_name = source.get("score_file")
        if not score_name:
            continue
        score_path = root / score_name
        actual_hash = hashlib.sha256(score_path.read_bytes()).hexdigest()
        if actual_hash != source.get("score_file_sha256"):
            raise ValueError(f"judge source changed since API graph build: {run}")
        rows = json.loads(score_path.read_text(encoding="utf-8")).get("rows", [])
        threshold = float(operation_graph["method"]["score_filter"].split(">=")[-1].split(";")[0].strip())
        for row in rows:
            task = row.get("task_id")
            score = row.get("score")
            if not isinstance(task, str) or not isinstance(score, (int, float)) or score < threshold:
                continue
            path = root / "results" / run / "results" / task / "traj.jsonl"
            if not path.is_file():
                stats["selected_without_traj"] += 1
                continue
            events = read_trajectory(path)
            selected[(run, task)] = (path.parent, events)
            stats["selected_with_traj"] += 1
            for event in events:
                action = str(event.get("action", ""))
                stats["raw_pyautogui_actions"] += action.startswith("pyautogui.")
                parsed = parse_pyautogui(action)
                if parsed is not None:
                    stats["parsed_literal_actions"] += 1
                    action_counts[parsed[0]] += 1
            episode = f"{run}/{task}"
            for index in range(len(events)):
                app = navigation_app(events, index)
                if app is None:
                    continue
                add_observation(nodes, f"gui:{slug(app)}:open_app_page", app,
                                "open_app_page", f"Open {app} in the browser",
                                "trajectory_action_pattern", episode)
                stats["confirmed_navigation_sequences"] += 1
    reviewed_by_episode: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for annotation in annotations["observations"]:
        run, task = annotation["run"], annotation["task_id"]
        episode = f"{run}/{task}"
        if (run, task) not in selected:
            raise ValueError(f"GUI review refers to an unselected episode: {episode}")
        directory, events = selected[(run, task)]
        if not any(e.get("step_num") == annotation["step_num"] and
                   e.get("action") == annotation["action"] for e in events):
            raise ValueError(f"GUI review action is absent: {episode}/{annotation['step_num']}")
        screenshot = directory / annotation["screenshot_file"]
        if screenshot.name != annotation["screenshot_file"] or not screenshot.is_file():
            raise ValueError(f"GUI review screenshot is absent: {episode}")
        if hashlib.sha256(screenshot.read_bytes()).hexdigest() != annotation["screenshot_sha256"]:
            raise ValueError(f"GUI review screenshot changed: {episode}")
        app, operation = annotation["app"], annotation["operation"]
        node_id = f"gui:{slug(app)}:{operation}"
        add_observation(nodes, node_id, app, operation, annotation["label"],
                        "trajectory_screenshot_reviewed", episode)
        stats["screenshot_reviewed_observations"] += 1
        reviewed_by_episode[episode].append((annotation["step_num"], node_id))
        if annotation.get("object_type"):
            edges.append({"source": node_id, "target": annotation["object_type"],
                          "relation": annotation["object_relation"], "directed": True,
                          "weight": 1, "task_id": task, "example": episode,
                          "evidence_layer": "trajectory_gui_screenshot_reviewed"})
    if cluster_reviews is not None:
        if clusters is None:
            raise ValueError("cluster reviews require the cluster manifest")
        cluster_by_id = {group["id"]: group for group in clusters["clusters"]}
        for review in cluster_reviews["reviews"]:
            group = cluster_by_id.get(review["cluster_id"])
            if group is None or group["clicks"] != review["candidate_clicks"] or group["episodes"] != review["candidate_episodes"]:
                raise ValueError(f"reviewed click cluster changed: {review['cluster_id']}")
            if group["app_hint"] is not None and group["app_hint"] != review["app"]:
                raise ValueError(f"reviewed click cluster app conflicts: {review['cluster_id']}")
            for example in review["reviewed_examples"]:
                member = {key: example[key] for key in
                          ("run", "task_id", "step_num", "action", "x", "y", "before", "after")}
                if member not in group["members"]:
                    raise ValueError(f"reviewed example is absent from cluster: {review['cluster_id']}")
                run, task = example["run"], example["task_id"]
                if (run, task) not in selected:
                    raise ValueError(f"reviewed example is not a scored trajectory: {run}/{task}")
                directory, _ = selected[(run, task)]
                for phase in ("before", "after"):
                    filename = example[phase]
                    if Path(filename).name != filename:
                        raise ValueError("invalid reviewed screenshot path")
                    screenshot = directory / filename
                    if not screenshot.is_file() or hashlib.sha256(screenshot.read_bytes()).hexdigest() != example[f"{phase}_sha256"]:
                        raise ValueError(f"reviewed {phase} screenshot changed: {run}/{task}")
                app, operation = review["app"], review["operation"]
                node_id = f"gui:{slug(app)}:{operation}"
                episode = f"{run}/{task}"
                add_observation(nodes, node_id, app, operation, review["label"],
                                "trajectory_screenshot_reviewed", episode)
                stats["visual_cluster_reviewed_pairs"] += 1
                reviewed_by_episode[episode].append((example["step_num"], node_id))
                if review.get("object_type"):
                    edges.append({"source": node_id, "target": review["object_type"],
                                  "relation": review["object_relation"], "directed": True,
                                  "weight": 1, "task_id": task, "example": episode,
                                  "evidence_layer": "trajectory_gui_visual_cluster_reviewed"})
            stats["visual_clusters_reviewed"] += 1
            stats["visual_cluster_candidate_clicks"] += group["clicks"]
    for episode, observations in reviewed_by_episode.items():
        for (_, left), (_, right) in zip(sorted(observations), sorted(observations)[1:]):
            edges.append({"source": left, "target": right,
                          "relation": "gui_sequence_observed", "directed": True,
                          "weight": 1, "example": episode,
                          "evidence_layer": "trajectory_gui_screenshot_reviewed"})
    if pilot.get("relation") != "pilot_state_change_verified" or pilot.get("check_count", 0) < 1:
        raise ValueError("missing pinned VM GUI pilot")
    pilot_id = "gui:hoolimail:create_draft"
    nodes[pilot_id] = {"id": pilot_id, "kind": "gui_semantic_operation",
                       "app": "HooliMail", "operation": "create_draft",
                       "label": "Create a draft through the desktop UI",
                       "evidence": "pinned_vm_state_verified", "observations": 1,
                       "tasks": [pilot["task_id"]], "runs": ["pinned_vm_pilot"],
                       "examples": [pilot["task_id"]]}
    edges.append({"source": pilot_id, "target": "entity:hoolimail:drafts",
                  "relation": "creates_object_type", "directed": True, "weight": 1,
                  "task_id": pilot["task_id"], "image_sha256": pilot["image_sha256"],
                  "check_count": pilot["check_count"], "evidence_layer": "pinned_vm_pilot"})
    stats["pinned_vm_verified_observations"] = 1
    for node in nodes.values():
        edges.append({"source": f"app:{slug(node['app'])}", "target": node["id"],
                      "relation": "contains_operation", "directed": True, "weight": 1,
                      "evidence_layer": "catalog"})
        for key in ("tasks", "runs"):
            if isinstance(node[key], set):
                node[key] = sorted(node[key])
    return {"schema_version": 1,
            "status": "gui_semantic_candidates_with_separate_evidence_levels",
            "method": "Explicit navigation sequences, individual screenshot reviews, and two reviewed examples per visual cluster; candidate members are not automatically semantic. Pinned VM pilot is separate.",
            "stats": dict(sorted(stats.items())),
            "action_counts": dict(sorted(action_counts.items())),
            "nodes": sorted(nodes.values(), key=lambda n: n["id"]),
            "edges": sorted(edges, key=lambda e: (e["relation"], e["source"], e["target"]))}


def write_report(graph: dict, path: Path, vm_probe: dict | None = None,
                 cluster_stats: dict | None = None) -> None:
    stats = graph["stats"]
    by_evidence = Counter(node["evidence"] for node in graph["nodes"])
    lines = [
        "# MyPCBench GUI operation review", "",
        "This is an evidence-labelled addition to the API graph, not a complete UI catalog.", "",
        f"- Selected episodes with trajectory files: {stats.get('selected_with_traj', 0)}",
        f"- Simple GUI actions seen: {stats.get('raw_pyautogui_actions', 0)}",
        f"- Literal actions parsed: {stats.get('parsed_literal_actions', 0)}",
        f"- Frequent raw actions: {', '.join(f'{name} {count}' for name, count in Counter(graph['action_counts']).most_common(5))}",
        f"- Browser navigation sequences: {stats.get('confirmed_navigation_sequences', 0)}",
        f"- Screenshot-reviewed actions: {stats.get('screenshot_reviewed_observations', 0)}",
        f"- Visual click clusters reviewed: {stats.get('visual_clusters_reviewed', 0)}; reviewed before/after pairs: {stats.get('visual_cluster_reviewed_pairs', 0)}",
        f"- Remaining clicks in those clusters are candidates only: {stats.get('visual_cluster_candidate_clicks', 0) - stats.get('visual_cluster_reviewed_pairs', 0)}",
        f"- GUI nodes: {len(graph['nodes'])} ({dict(sorted(by_evidence.items()))})", "",
        "## Reviewed semantic operations", "",
    ]
    if cluster_stats:
        lines[8:8] = [f"- Coordinate clicks paired with before/after images: {cluster_stats.get('paired_clicks', 0)}",
                       f"- Visual candidate clusters: {cluster_stats.get('clusters', 0)}; cross-app groups split by OCR: {cluster_stats.get('mixed_app_clusters_split', 0)}"]
    for node in graph["nodes"]:
        if node["evidence"] == "trajectory_screenshot_reviewed":
            lines.append(f"- `{node['id']}` — {node['label']} ({node['examples'][0]})")
    lines += ["", "## Pinned VM result", "",
              "- `gui:hoolimail:create_draft` created a draft in one clean VM; "
              "12 read-only checks passed. This is image-specific pilot evidence."]
    if vm_probe is not None:
        if vm_probe.get("new_vm_booted"):
            lines.append(f"- New VM state checks: {vm_probe.get('new_state_checks_completed', 0)}.")
        else:
            reason = vm_probe.get("create_result", {})
            lines.append(f"- New send/save VM check could not start: sandbox create returned HTTP {reason.get('http_status')} "
                         f"`{reason.get('code')}`; project CPU {reason.get('project_cpu_used')}/{reason.get('project_cpu_limit')} used. "
                         "No new send or SprintBoard save state is claimed.")
    lines += ["",
              "## Interpretation", "",
              "- `open_app_page` records a UI navigation attempt, not successful loading.",
              "- Screenshot review establishes visible UI transitions; it does not establish durable state changes. The SprintBoard Save changes node means the button was pressed only.",
              "- Complex Qwen code, arbitrary clicks, typed content, and screenshots without a reviewed action are not assigned business semantics.",
              "- GUI sequence edges show observed order only, not required dependencies.", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "datapipeline/output")
    parser.add_argument("--annotations", type=Path, default=ROOT / "datapipeline/gui_annotations.json")
    parser.add_argument("--clusters", type=Path, default=ROOT / "datapipeline/output/gui_click_clusters.json")
    parser.add_argument("--cluster-reviews", type=Path, default=ROOT / "datapipeline/gui_cluster_reviews.json")
    parser.add_argument("--output", type=Path, default=ROOT / "datapipeline/output/gui_graph.json")
    parser.add_argument("--report", type=Path, default=ROOT / "datapipeline/output/gui_report.md")
    args = parser.parse_args()
    operation_graph = json.loads((args.input / "graph.json").read_text(encoding="utf-8"))
    annotations = json.loads(args.annotations.read_text(encoding="utf-8"))
    clusters = json.loads(args.clusters.read_text(encoding="utf-8"))
    cluster_reviews = json.loads(args.cluster_reviews.read_text(encoding="utf-8"))
    if hashlib.sha256(args.clusters.read_bytes()).hexdigest() != cluster_reviews["cluster_file_sha256"]:
        raise ValueError("reviewed click cluster source changed")
    pilot = json.loads((args.input / "pilot_state_evidence.json").read_text(encoding="utf-8"))
    result = build(operation_graph, annotations, pilot, clusters=clusters,
                   cluster_reviews=cluster_reviews)
    result["source_sha256"] = {
        "graph.json": hashlib.sha256((args.input / "graph.json").read_bytes()).hexdigest(),
        "gui_annotations.json": hashlib.sha256(args.annotations.read_bytes()).hexdigest(),
        "gui_click_clusters.json": hashlib.sha256(args.clusters.read_bytes()).hexdigest(),
        "gui_cluster_reviews.json": hashlib.sha256(args.cluster_reviews.read_bytes()).hexdigest(),
        "pilot_state_evidence.json": hashlib.sha256((args.input / "pilot_state_evidence.json").read_bytes()).hexdigest(),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    vm_probe_path = args.input / "gui_vm_probe.json"
    vm_probe = json.loads(vm_probe_path.read_text()) if vm_probe_path.is_file() else None
    write_report(result, args.report, vm_probe, clusters.get("stats"))
    print(json.dumps({"nodes": len(result["nodes"]), "edges": len(result["edges"]),
                      **result["stats"]}, sort_keys=True))


if __name__ == "__main__":
    main()
