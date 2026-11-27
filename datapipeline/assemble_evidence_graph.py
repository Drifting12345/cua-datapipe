#!/usr/bin/env python3
"""Assemble separate graph evidence layers without merging their certainty."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from build_graph import ROOT


def assemble(operation_graph: dict, object_graph: dict,
             intent_graph: dict, pilot: dict, gui_graph: dict | None = None) -> dict:
    nodes = {node["id"]: dict(node) for node in operation_graph["nodes"]}
    edges = []
    for edge in operation_graph["edges"]:
        item = dict(edge)
        item["evidence_layer"] = ("task_metadata" if item["relation"] == "task_cooccurrence"
                                  else "catalog" if item["relation"] == "contains_operation"
                                  else "trajectory_heuristic")
        edges.append(item)
    for node in intent_graph["nodes"]:
        nodes.setdefault(node["id"], node)
    for edge in intent_graph["edges"]:
        edges.append({**edge, "evidence_layer": "task_instruction_intent"})
    for edge in object_graph["edges"]:
        if edge["target"].startswith("entity:"):
            nodes.setdefault(edge["target"], {"id": edge["target"], "kind": "entity_type"})
        edges.append({**edge, "evidence_layer": "trajectory_structured_json"})
    if pilot.get("relation") != "pilot_state_change_verified" or pilot.get("check_count", 0) < 1:
        raise ValueError("missing verified pilot evidence")
    edges.append({"source": pilot["source_operation"], "target": pilot["target_operation"],
                  "relation": pilot["relation"], "directed": True, "weight": 1,
                  "task_id": pilot["task_id"], "image_sha256": pilot["image_sha256"],
                  "check_count": pilot["check_count"], "evidence_layer": "pinned_vm_pilot"})
    if gui_graph is not None:
        for node in gui_graph["nodes"]:
            if node["id"] in nodes:
                raise ValueError(f"duplicate GUI node: {node['id']}")
            nodes[node["id"]] = dict(node)
        for edge in gui_graph["edges"]:
            for endpoint in (edge["source"], edge["target"]):
                if endpoint.startswith("entity:"):
                    nodes.setdefault(endpoint, {"id": endpoint, "kind": "entity_type"})
                if endpoint not in nodes:
                    raise ValueError(f"GUI edge has missing endpoint: {endpoint}")
            edges.append(dict(edge))
    return {"schema_version": 1, "status": "layered_evidence_graph_not_executable_task_graph",
            "layer_counts": dict(sorted(Counter(edge["evidence_layer"] for edge in edges).items())),
            "nodes": sorted(nodes.values(), key=lambda node: node["id"]), "edges": edges}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "datapipeline/output")
    parser.add_argument("--output", type=Path, default=ROOT / "datapipeline/output/evidence_graph.json")
    args = parser.parse_args()
    names = ["graph.json", "object_graph.json", "intent_graph.json",
             "pilot_state_evidence.json", "gui_graph.json"]
    contents = [(args.input / name).read_bytes() for name in names]
    graph = assemble(*(json.loads(data) for data in contents))
    graph["source_sha256"] = dict(zip(names, (hashlib.sha256(data).hexdigest() for data in contents)))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(graph, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(graph["layer_counts"], sort_keys=True))


if __name__ == "__main__":
    main()
