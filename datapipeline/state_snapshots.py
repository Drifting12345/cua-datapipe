#!/usr/bin/env python3
"""Capture read-only local API snapshots and export value-free state diffs.

Run capture inside a pinned VM. Raw snapshot files contain application data;
store them privately. Compare output contains only counts, field names and
episode-local object ordinals.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from build_graph import PORT_APPS, normalize_route
from build_object_graph import MAX_RESPONSE, record_id, response_records


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def private_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        raise


class RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        raise ValueError("snapshot endpoint redirected; inspect it before capture")


def capture(manifest: dict, image_sha256: str,
            headers_by_name: dict[str, dict[str, str]] | None = None) -> dict:
    if not re.fullmatch(r"[0-9a-fA-F]{64}", image_sha256):
        raise ValueError("image SHA-256 must contain 64 hex characters")
    if headers_by_name is not None and not isinstance(headers_by_name, dict):
        raise ValueError("headers file must contain a JSON object")
    entries = []
    names = set()
    for entry in manifest.get("endpoints", []):
        name, url = entry["name"], entry["url"]
        parsed = urlsplit(url)
        if (name in names or parsed.scheme != "http" or parsed.hostname not in {"localhost", "127.0.0.1"}
                or parsed.port not in PORT_APPS or not parsed.path.startswith("/api/")):
            raise ValueError(f"invalid or duplicate local read endpoint: {name}")
        names.add(name)
        headers = (headers_by_name or {}).get(name, {})
        if not isinstance(headers, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                                    for k, v in headers.items()):
            raise ValueError(f"invalid private headers for {name}")
        with build_opener(RejectRedirects()).open(Request(url, headers=headers, method="GET"), timeout=30) as response:
            if response.status != 200:
                raise ValueError(f"non-200 response for {name}: {response.status}")
            body = response.read(MAX_RESPONSE + 1)
        if len(body) > MAX_RESPONSE:
            raise ValueError(f"response too large for {name}")
        value = json.loads(body)
        entries.append({"name": name, "app": PORT_APPS[parsed.port],
                        "route": normalize_route(parsed.path), "url": url,
                        "value": value})
    if not entries:
        raise ValueError("manifest contains no endpoints")
    return {"schema_version": 1, "image_sha256": image_sha256.lower(),
            "endpoints": entries}


def compare(before: dict, after: dict) -> dict:
    if before["image_sha256"] != after["image_sha256"]:
        raise ValueError("snapshots have different VM image hashes")
    left = {row["name"]: row for row in before["endpoints"]}
    right = {row["name"]: row for row in after["endpoints"]}
    if left.keys() != right.keys() or len(left) != len(before["endpoints"]) or len(right) != len(after["endpoints"]):
        raise ValueError("snapshot endpoints differ or have duplicate names")
    changes = []
    ordinal = 0
    for name in sorted(left):
        old, new = left[name], right[name]
        if (old["app"], old["route"], old["url"]) != (new["app"], new["route"], new["url"]):
            raise ValueError(f"endpoint changed: {name}")
        old_kind, old_rows, old_complete = response_records(old["value"], old["route"])
        new_kind, new_rows, new_complete = response_records(new["value"], new["route"])
        comparable_items = (not old_complete and not new_complete and
                            len(old_rows) == len(new_rows) == 1)
        if old_kind != new_kind or not ((old_complete and new_complete) or comparable_items):
            raise ValueError(f"endpoint is not a complete collection or identified item: {name}")
        old_objects = {record_id(row): row for row in old_rows}
        new_objects = {record_id(row): row for row in new_rows}
        if (None in old_objects or None in new_objects or len(old_objects) != len(old_rows)
                or len(new_objects) != len(new_rows)):
            raise ValueError(f"endpoint has missing or duplicate object IDs: {name}")
        updated = []
        for rid in sorted(old_objects.keys() & new_objects.keys()):
            fields = sorted(key for key in old_objects[rid].keys() | new_objects[rid].keys()
                            if old_objects[rid].get(key) != new_objects[rid].get(key))
            if fields:
                ordinal += 1
                updated.append({"object": f"object:{ordinal}", "changed_fields": fields})
        changes.append({"endpoint": name, "app": old["app"], "object_type": old_kind,
                        "before_count": len(old_objects), "after_count": len(new_objects),
                        "added_count": len(new_objects.keys() - old_objects.keys()),
                        "removed_count": len(old_objects.keys() - new_objects.keys()),
                        "updated": updated})
    return {"schema_version": 1, "image_sha256": before["image_sha256"],
            "evidence": "read_only_api_snapshots; no causal attribution",
            "changes": changes}


def pilot_evidence(before_path: Path, after_path: Path) -> dict:
    from pilot.verify import verify

    before = json.loads(before_path.read_text(encoding="utf-8"))
    after = json.loads(after_path.read_text(encoding="utf-8"))
    checks = verify(before, after)
    if not all(checks.values()):
        raise ValueError("pilot checks failed")
    return {"schema_version": 1, "evidence": "one_pinned_vm_desktop_pilot_with_state_checks",
            "task_id": "situated_action-dp001", "image_sha256": before["image_sha256"],
            "source_operation": "api:hoolimail:POST:/api/drafts",
            "target_operation": "api:hoolimail:GET:/api/drafts",
            "relation": "pilot_state_change_verified",
            "transition": {"object_type": "drafts", "added_count": 1,
                           "sent_count_delta": 0,
                           "matched_subject_draft_count": after["matching_api_drafts_count"]},
            "checks_passed": sorted(checks), "check_count": len(checks),
            "before_sha256": file_hash(before_path), "after_sha256": file_hash(after_path)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    cap = sub.add_parser("capture", help="Run inside a pinned VM; output contains raw application data")
    cap.add_argument("--manifest", type=Path, required=True)
    cap.add_argument("--image-sha256", required=True)
    cap.add_argument("--headers-file", type=Path, help="Private JSON map of endpoint name to request headers")
    cap.add_argument("--output", type=Path, required=True)
    diff = sub.add_parser("compare", help="Export a value-free difference between two snapshots")
    diff.add_argument("--before", type=Path, required=True)
    diff.add_argument("--after", type=Path, required=True)
    diff.add_argument("--output", type=Path, required=True)
    pilot = sub.add_parser("pilot", help="Export the existing verified HooliMail pilot evidence")
    pilot.add_argument("--before", type=Path, default=Path(__file__).parent / "pilot/baseline_drafts.json")
    pilot.add_argument("--after", type=Path, default=Path(__file__).parent / "pilot/after_state.json")
    pilot.add_argument("--output", type=Path, default=Path(__file__).parent / "output/pilot_state_evidence.json")
    args = parser.parse_args()
    if args.command == "capture":
        headers = json.loads(args.headers_file.read_text(encoding="utf-8")) if args.headers_file else None
        result = capture(json.loads(args.manifest.read_text(encoding="utf-8")), args.image_sha256, headers)
    elif args.command == "compare":
        result = compare(json.loads(args.before.read_text(encoding="utf-8")),
                         json.loads(args.after.read_text(encoding="utf-8")))
        result["before_sha256"] = file_hash(args.before)
        result["after_sha256"] = file_hash(args.after)
    else:
        result = pilot_evidence(args.before, args.after)
    private_json(args.output, result)
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
