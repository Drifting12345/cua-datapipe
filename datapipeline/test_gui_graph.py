"""Meaningful provenance checks for GUI extraction."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from build_gui_graph import build, navigation_app, parse_pyautogui
from cluster_gui_clicks import cluster


class GUIExtractionTests(unittest.TestCase):
    def test_visual_clusters_keep_different_apps_and_states_apart(self):
        base = {"run": "r", "task_id": "t", "step_num": 1, "action": "pyautogui.click(100, 200)",
                "x": 100, "y": 200, "before": "b.png", "after": "a.png",
                "dimensions": (1280, 800), "page_hash": 0, "target_hash": 0}
        rows = [dict(base, app_hint="HooliMail"), dict(base, app_hint="HooliChat"),
                dict(base, app_hint="HooliMail", page_hash=(1 << 64) - 1),
                dict(base, app_hint="HooliMail", target_hash=(1 << 64) - 1)]
        self.assertEqual(len(cluster(rows)), 4)

    def test_literal_navigation_requires_focus_and_enter(self):
        actions = [
            {"action": "pyautogui.hotkey('ctrl', 'l')"},
            {"action": "pyautogui.typewrite('http://localhost:3016/inbox?token=private', interval=0.02)"},
            {"action": "pyautogui.press('enter')"},
        ]
        self.assertEqual(navigation_app(actions, 1), "HooliMail")
        self.assertIsNone(navigation_app(actions[:2], 1))
        self.assertIsNone(navigation_app(actions[1:], 0))
        self.assertIsNone(parse_pyautogui("__import__('os').system('whoami')"))

    def test_review_is_bound_to_action_screenshot_and_score(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run = root / "results/r1"
            score_dir = run / "judge-a"
            task_dir = run / "results/t1"
            score_dir.mkdir(parents=True)
            task_dir.mkdir(parents=True)
            score_path = score_dir / "scores.json"
            score_path.write_text(json.dumps({"rows": [{"task_id": "t1", "score": 1.0}]}))
            screenshot = task_dir / "step_4.png"
            screenshot.write_bytes(b"verified screenshot")
            events = [
                {"step_num": 1, "action": "pyautogui.click(640, 95)"},
                {"step_num": 2, "action": "pyautogui.typewrite('http://localhost:3016/inbox')"},
                {"step_num": 3, "action": "pyautogui.press('enter')"},
                {"step_num": 4, "action": "pyautogui.click(145, 497)", "screenshot_file": "step_4.png"},
            ]
            (task_dir / "traj.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n")
            operation_graph = {
                "sources": {"runs": [{"run": "r1", "score_file": "results/r1/judge-a/scores.json",
                                      "score_file_sha256": hashlib.sha256(score_path.read_bytes()).hexdigest()}]},
                "method": {"score_filter": "task-level judge score >= 1.0; not step-level proof"},
            }
            observation = {"run": "r1", "task_id": "t1", "step_num": 4,
                           "action": "pyautogui.click(145, 497)",
                           "screenshot_file": "step_4.png",
                           "screenshot_sha256": hashlib.sha256(screenshot.read_bytes()).hexdigest(),
                           "operation": "open_drafts_folder", "app": "HooliMail",
                           "label": "Open the Drafts folder"}
            pilot = {"relation": "pilot_state_change_verified", "check_count": 12,
                     "task_id": "pilot", "image_sha256": "pinned-image"}
            graph = build(operation_graph, {"observations": [observation]}, pilot, root)
            node_ids = {node["id"] for node in graph["nodes"]}
            self.assertIn("gui:hoolimail:open_app_page", node_ids)
            self.assertIn("gui:hoolimail:open_drafts_folder", node_ids)
            self.assertEqual(graph["stats"]["confirmed_navigation_sequences"], 1)
            self.assertEqual(graph["stats"]["screenshot_reviewed_observations"], 1)
            member = {"run": "r1", "task_id": "t1", "step_num": 4,
                      "action": observation["action"], "x": 145, "y": 497,
                      "before": "step_4.png", "after": "step_4.png"}
            clusters = {"clusters": [{"id": "g1", "clicks": 1, "episodes": 1,
                                     "app_hint": "HooliMail", "members": [member]}]}
            review_example = {**member, "before_sha256": observation["screenshot_sha256"],
                              "after_sha256": observation["screenshot_sha256"]}
            reviews = {"reviews": [{"cluster_id": "g1", "candidate_clicks": 1,
                                    "candidate_episodes": 1, "app": "HooliMail",
                                    "operation": "open_drafts_folder", "label": "Open the Drafts folder",
                                    "reviewed_examples": [review_example]}]}
            reviewed = build(operation_graph, {"observations": []}, pilot, root,
                             clusters=clusters, cluster_reviews=reviews)
            self.assertEqual(reviewed["stats"]["visual_cluster_reviewed_pairs"], 1)
            review_example["after_sha256"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "reviewed after screenshot changed"):
                build(operation_graph, {"observations": []}, pilot, root,
                      clusters=clusters, cluster_reviews=reviews)
            observation["screenshot_sha256"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "screenshot changed"):
                build(operation_graph, {"observations": [observation]}, pilot, root)
            observation["screenshot_sha256"] = hashlib.sha256(screenshot.read_bytes()).hexdigest()
            score_path.write_text(json.dumps({"rows": [{"task_id": "t1", "score": 0.0}]}))
            with self.assertRaisesRegex(ValueError, "judge source changed"):
                build(operation_graph, {"observations": [observation]}, pilot, root)


if __name__ == "__main__":
    unittest.main()
