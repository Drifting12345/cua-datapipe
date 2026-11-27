#!/usr/bin/env python3
"""Validate a small hand-reviewed task-intent graph against canonical tasks.

These relations express requested cross-app work, not observed execution or
confirmed API data flow. They are kept separate from trajectory evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from build_graph import PIPELINE_DIR, ROOT, slug


RELATIONS = {"source_to_artifact", "source_to_message", "schedule_notification",
             "expected_notification", "cross_reference"}


def build(tasks_path: Path, annotations_path: Path) -> dict:
    tasks = {row["id"]: row for row in json.loads(tasks_path.read_text(encoding="utf-8"))}
    annotations = json.loads(annotations_path.read_text(encoding="utf-8"))
    nodes = {}
    edges = []
    seen = set()
    for row in annotations:
        task_id = row["task_id"]
        task = tasks.get(task_id)
        if task is None:
            raise ValueError(f"unknown task: {task_id}")
        source, target = row["source"], row["target"]
        if source == target or source not in task["apps_involved"] or target not in task["apps_involved"]:
            raise ValueError(f"apps do not match task metadata: {task_id}")
        if row["relation"] not in RELATIONS or row.get("evidence") != "task_instruction":
            raise ValueError(f"unsupported relation/evidence: {task_id}")
        key = (task_id, source, target, row["relation"])
        if key in seen:
            raise ValueError(f"duplicate annotation: {task_id}")
        seen.add(key)
        for app in (source, target):
            nodes[f"app:{slug(app)}"] = {"id": f"app:{slug(app)}", "kind": "app", "label": app}
        edges.append({"source": f"app:{slug(source)}", "target": f"app:{slug(target)}",
                      "relation": row["relation"], "directed": row["relation"] != "cross_reference",
                      "task_id": task_id, "object": row["object"],
                      "condition": row.get("condition"), "evidence": "task_instruction_only"})
    return {"schema_version": 1, "status": "hand_reviewed_requested_relations_not_observed_dependencies",
            "sources": {"tasks_sha256": hashlib.sha256(tasks_path.read_bytes()).hexdigest(),
                        "annotations_sha256": hashlib.sha256(annotations_path.read_bytes()).hexdigest()},
            "stats": {"annotated_tasks": len({edge["task_id"] for edge in edges}),
                      "app_nodes": len(nodes), "relations": dict(Counter(edge["relation"] for edge in edges))},
            "nodes": sorted(nodes.values(), key=lambda item: item["id"]),
            "edges": edges}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=Path, default=ROOT / "tasks/final/all_tasks_with_grading.json")
    parser.add_argument("--annotations", type=Path, default=PIPELINE_DIR / "requested_relations.json")
    parser.add_argument("--output", type=Path, default=PIPELINE_DIR / "output/intent_graph.json")
    args = parser.parse_args()
    graph = build(args.tasks, args.annotations)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(graph, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(graph["stats"], sort_keys=True))


if __name__ == "__main__":
    main()
