#!/usr/bin/env python3
"""Group scored GUI clicks by page hint, location, and pre-click visual state.

The output is a review queue, not a semantic operation graph. Image hashes are
used only to find similar controls; each proposed label still needs review.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from build_graph import PIPELINE_DIR, PORT_APPS, ROOT, slug
from build_gui_graph import navigation_app, parse_pyautogui, read_trajectory


def ahash(image: np.ndarray, size: int = 8) -> int:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    resized = cv2.resize(gray, (size, size), interpolation=cv2.INTER_AREA)
    bits = resized > float(resized.mean())
    return int.from_bytes(np.packbits(bits.flatten()).tobytes(), "big")


def hamming(left: int, right: int) -> int:
    return (left ^ right).bit_count()


def image_features(path: Path, x: int, y: int) -> tuple[int, int, tuple[int, int]] | None:
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if image is None:
        return None
    height, width = image.shape[:2]
    if not (0 <= x < width and 0 <= y < height):
        return None
    # Exclude browser chrome and the varying page body from the page signature.
    page = image[120:min(310, height), 0:min(430, width)]
    target = image[max(0, y - 38):min(height, y + 38),
                   max(0, x - 66):min(width, x + 66)]
    if not page.size or not target.size:
        return None
    return ahash(page), ahash(target), (width, height)


def click_position(parsed: tuple[str, tuple] | None) -> tuple[int, int] | None:
    if parsed is None or parsed[0] not in {"click", "doubleClick", "rightClick"}:
        return None
    args = parsed[1]
    if len(args) < 2 or not all(isinstance(v, (int, float)) for v in args[:2]):
        return None
    return round(args[0]), round(args[1])


def selected_episodes(graph: dict, root: Path):
    threshold = float(graph["method"]["score_filter"].split(">=")[-1].split(";")[0].strip())
    for source in graph["sources"]["runs"]:
        score_path = root / source["score_file"]
        if hashlib.sha256(score_path.read_bytes()).hexdigest() != source["score_file_sha256"]:
            raise ValueError(f"score source changed: {score_path}")
        for row in json.loads(score_path.read_text())["rows"]:
            if not isinstance(row.get("score"), (int, float)) or row["score"] < threshold:
                continue
            run, task = source["run"], row["task_id"]
            directory = root / "results" / run / "results" / task
            if (directory / "traj.jsonl").is_file():
                yield run, task, directory, read_trajectory(directory / "traj.jsonl")


def collect(graph: dict, root: Path) -> tuple[list[dict], Counter]:
    rows, stats = [], Counter()
    task_apps = {task["id"]: task.get("apps_involved", []) for task in
                 json.loads((root / "tasks/final/all_tasks_with_grading.json").read_text())}
    for run, task, directory, events in selected_episodes(graph, root):
        apps = task_apps.get(task, [])
        app_hint = apps[0] if len(apps) == 1 else None
        hint_source = "single_app_task" if app_hint else None
        previous = None
        for index, event in enumerate(events):
            navigated = navigation_app(events, index)
            if navigated:
                app_hint = navigated
                hint_source = "address_bar_navigation"
            parsed = parse_pyautogui(str(event.get("action", "")))
            position = click_position(parsed)
            screenshot = event.get("screenshot_file")
            after = directory / screenshot if isinstance(screenshot, str) else None
            if position:
                stats["coordinate_clicks"] += 1
                if previous and after and previous.is_file() and after.is_file():
                    features = image_features(previous, *position)
                    if features:
                        page_hash, target_hash, dimensions = features
                        rows.append({"run": run, "task_id": task, "step_num": event.get("step_num"),
                                     "action": event.get("action"), "x": position[0], "y": position[1],
                                     "app_hint": app_hint, "app_hint_source": hint_source,
                                     "before": previous.name, "after": after.name,
                                     "page_hash": page_hash, "target_hash": target_hash,
                                     "dimensions": dimensions})
                    else:
                        stats["invalid_image_or_position"] += 1
                else:
                    stats["missing_pair"] += 1
            if after and after.is_file():
                previous = after
    stats["paired_clicks"] = len(rows)
    return rows, stats


def cluster(rows: list[dict]) -> list[dict]:
    # Only near positions and matching page/control appearance can merge.
    buckets: dict[tuple, list[dict]] = defaultdict(list)
    clusters = []
    for row in rows:
        x, y = row["x"], row["y"]
        base = (row["app_hint"], row["dimensions"][0], row["dimensions"][1], x // 40, y // 40)
        choices = []
        for bx in (base[3] - 1, base[3], base[3] + 1):
            for by in (base[4] - 1, base[4], base[4] + 1):
                choices.extend(buckets[(base[0], base[1], base[2], bx, by)])
        match = next((group for group in choices
                      if abs(x - group["x"]) <= 22 and abs(y - group["y"]) <= 22
                      and hamming(row["page_hash"], group["page_hash"]) <= 9
                      and hamming(row["target_hash"], group["target_hash"]) <= 11), None)
        if match is None:
            match = {"id": f"click_cluster_{len(clusters) + 1:04d}", "app_hint": row["app_hint"],
                     "x": x, "y": y, "page_hash": row["page_hash"],
                     "target_hash": row["target_hash"], "members": []}
            clusters.append(match)
            buckets[base].append(match)
        match["members"].append(row)
    result = []
    for group in clusters:
        members = group["members"]
        distinct = sorted({f"{m['run']}/{m['task_id']}" for m in members})
        # Evenly spaced examples reveal cluster impurity better than first-only.
        indexes = sorted({0, len(members) // 2, len(members) - 1})
        examples = [{key: members[i][key] for key in
                     ("run", "task_id", "step_num", "action", "x", "y", "before", "after")}
                    for i in indexes]
        result.append({"id": group["id"], "app_hint": group["app_hint"],
                       "center": [group["x"], group["y"]], "clicks": len(members),
                       "episodes": len(distinct), "examples": examples,
                       "members": [{key: m[key] for key in
                                    ("run", "task_id", "step_num", "action", "x", "y", "before", "after")}
                                   for m in members]})
    return sorted(result, key=lambda c: (-c["clicks"], -c["episodes"], c["id"]))


def screenshot_app(path: Path, tesseract: str) -> str | None:
    """Read only the browser URL or active LibreOffice window title."""
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if image is None or image.shape[1] < 1050 or image.shape[0] < 200:
        return None
    env = os.environ.copy()
    env["OMP_THREAD_LIMIT"] = "1"
    if tesseract.startswith("/tmp/mypc-tesseract/"):
        env["LD_LIBRARY_PATH"] = "/tmp/mypc-tesseract/usr/lib/x86_64-linux-gnu"
        env["TESSDATA_PREFIX"] = "/tmp/mypc-tesseract/usr/share/tesseract-ocr/4.00/tessdata"
    def read_crop(crop: np.ndarray) -> str:
        scaled = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        encoded = cv2.imencode(".png", scaled)[1].tobytes()
        try:
            result = subprocess.run([tesseract, "stdin", "stdout", "--psm", "7"],
                                    input=encoded, capture_output=True, timeout=12, env=env)
        except subprocess.TimeoutExpired:
            return ""
        return result.stdout.decode("utf-8", "replace") if result.returncode == 0 else ""
    url = read_crop(image[78:114, 270:1000])
    match = re.search(r"(?:localhost|127\.0\.0\.1)\s*:\s*(30\d\d)", url, re.I)
    if match and int(match.group(1)) in PORT_APPS:
        return PORT_APPS[int(match.group(1))]
    title = read_crop(image[30:70, 240:1050]).lower()
    if "libreoffice writer" in title:
        return "LibreOffice Writer"
    if "libreoffice calc" in title:
        return "LibreOffice Calc"
    return None


def refine_unknown_pages(groups: list[dict], root: Path, tesseract: str,
                         minimum_clicks: int = 4) -> tuple[list[dict], Counter]:
    """Split high-frequency unknown groups when screenshots reveal different apps."""
    stats = Counter()
    candidates = [g for g in groups if g["app_hint"] is None and g["clicks"] >= minimum_clicks]
    candidate_ids = {g["id"] for g in candidates}
    paths = sorted({root / "results" / m["run"] / "results" / m["task_id"] / m["before"]
                    for g in candidates for m in g["members"]})
    with ThreadPoolExecutor(max_workers=4) as pool:
        page_apps = dict(zip(paths, pool.map(lambda p: screenshot_app(p, tesseract), paths)))
    stats["ocr_screenshots"] = len(paths)
    output = []
    for group in groups:
        if group["id"] not in candidate_ids:
            output.append(group)
            continue
        partition: dict[str | None, list[dict]] = defaultdict(list)
        for member in group["members"]:
            path = root / "results" / member["run"] / "results" / member["task_id"] / member["before"]
            partition[page_apps[path]].append(member)
        if len(partition) > 1:
            stats["mixed_app_clusters_split"] += 1
        for app, members in partition.items():
            row = dict(group)
            row["id"] = group["id"] if len(partition) == 1 else group["id"] + "--" + (slug(app) if app else "unknown")
            row["app_hint"] = app
            row["app_hint_source"] = "screenshot_url_or_window_title_ocr" if app else "unresolved"
            row["clicks"] = len(members)
            row["episodes"] = len({(m["run"], m["task_id"]) for m in members})
            row["members"] = members
            indexes = sorted({0, len(members) // 2, len(members) - 1})
            row["examples"] = [members[i] for i in indexes]
            if app:
                stats["ocr_classified_clicks"] += len(members)
            output.append(row)
    return sorted(output, key=lambda g: (-g["clicks"], -g["episodes"], g["id"])), stats


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, default=PIPELINE_DIR / "output/graph.json")
    parser.add_argument("--output", type=Path, default=PIPELINE_DIR / "output/gui_click_clusters.json")
    local_ocr = "/tmp/mypc-tesseract/usr/bin/tesseract"
    parser.add_argument("--ocr-binary", type=str,
                        default=shutil.which("tesseract") or (local_ocr if Path(local_ocr).is_file() else None))
    args = parser.parse_args()
    source = json.loads(args.graph.read_text())
    rows, stats = collect(source, ROOT)
    groups = cluster(rows)
    ocr_stats = Counter()
    if args.ocr_binary:
        groups, ocr_stats = refine_unknown_pages(groups, ROOT, args.ocr_binary)
    output = {"schema_version": 1, "status": "unreviewed_visual_clusters",
              "method": "Near click position and matching pre-click page/target hashes; high-frequency unknown-app groups are split by OCR of screenshot browser URL or LibreOffice title. Clusters are review candidates.",
              "stats": {**dict(stats), **dict(ocr_stats), "clusters": len(groups),
                        "clusters_with_two_episodes": sum(g["episodes"] >= 2 for g in groups)},
              "clusters": groups}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(output["stats"], sort_keys=True))


if __name__ == "__main__":
    main()
