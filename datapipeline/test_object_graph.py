"""Checks for object identity, value provenance and observed state differences."""

from __future__ import annotations

import json
import io
import unittest
from unittest.mock import patch

from build_graph import ToolCall, extract_operations
from build_object_graph import inspect_episode, response_records
from state_snapshots import capture, compare
from build_intent_graph import build as build_intent_graph
from build_graph import ROOT
from assemble_evidence_graph import assemble


def op(batch: int, command: str, result: str | None = None):
    result_ops = extract_operations(ToolCall(batch, "bash", command, result))
    assert len(result_ops) == 1
    return result_ops[0]


class ObjectGraphTests(unittest.TestCase):
    def inspect(self, operations, instruction="Make a note", background=None):
        return inspect_episode(operations, "run/example-f001", "example-f001",
                               instruction, background or set())

    def test_object_id_links_read_to_write_attempt(self):
        evidence = self.inspect([
            op(1, "curl http://localhost:3017/api/events", '[{"id":748,"title":"Review"}]'),
            op(3, "curl -X PATCH http://localhost:3017/api/events/748 -d '{\"title\":\"Updated\"}'", "ok"),
        ])
        self.assertEqual(len(evidence["write_attempts"]), 1)
        self.assertEqual(evidence["reads"][0]["object"], evidence["write_attempts"][0]["object"])

    def test_cross_app_field_transfer_requires_later_request(self):
        evidence = self.inspect([
            op(1, "curl http://localhost:3004/api/conversations", '[{"id":"conv-9123","topic":"quarterly design summit"}]'),
            op(3, "curl -X POST http://localhost:3016/api/drafts -d '{\"subject\":\"quarterly design summit\"}'", "ok"),
        ])
        self.assertEqual(len(evidence["field_flows"]), 1)
        self.assertTrue(evidence["field_flows"][0]["cross_app"])
        self.assertNotIn("quarterly design summit", json.dumps(evidence))

    def test_given_value_cannot_be_attributed_to_prior_response(self):
        operations = [
            op(1, "curl http://localhost:3004/api/conversations", '[{"id":"conv-9123","topic":"quarterly design summit"}]'),
            op(3, "curl -X POST http://localhost:3016/api/drafts -d '{\"subject\":\"quarterly design summit\"}'", "ok"),
        ]
        self.assertFalse(self.inspect(operations, "Use quarterly design summit")["field_flows"])

    def test_empty_before_snapshot_and_new_record_are_detected(self):
        evidence = self.inspect([
            op(1, "curl http://localhost:3016/api/drafts", "[]"),
            op(2, "curl -X POST http://localhost:3016/api/drafts -d '{\"subject\":\"New\"}'", '{"id":"draft-1234"}'),
            op(3, "curl http://localhost:3016/api/drafts", '[{"id":"draft-1234","subject":"New"}]'),
        ])
        self.assertEqual(len(evidence["state_changes"]), 1)
        self.assertEqual(len(evidence["state_changes"][0]["added_objects"]), 1)
        self.assertNotIn("draft-1234", json.dumps(evidence))

    def test_different_item_urls_do_not_form_before_after_pair(self):
        evidence = self.inspect([
            op(1, "curl http://localhost:3017/api/events/748", '{"id":748,"title":"A"}'),
            op(2, "curl -X PATCH http://localhost:3017/api/events/748 -d '{\"title\":\"B\"}'", "ok"),
            op(3, "curl http://localhost:3017/api/events/710", '{"id":710,"title":"B"}'),
        ])
        self.assertFalse(evidence["state_changes"])

    def test_snapshot_diff_hides_values_and_requires_same_image(self):
        base = {"image_sha256": "a" * 64, "endpoints": [{
            "name": "drafts", "app": "HooliMail", "route": "/api/drafts",
            "url": "http://localhost:3016/api/drafts", "value": []}]}
        after = json.loads(json.dumps(base))
        after["endpoints"][0]["value"] = [{"id": "private-draft-123", "subject": "Secret text"}]
        diff = compare(base, after)
        self.assertEqual(diff["changes"][0]["added_count"], 1)
        self.assertNotIn("private-draft-123", json.dumps(diff))
        self.assertNotIn("Secret text", json.dumps(diff))
        after["image_sha256"] = "b" * 64
        with self.assertRaises(ValueError):
            compare(base, after)

    def test_identified_detail_with_nested_list_stays_one_object(self):
        kind, rows, complete = response_records(
            {"id": 748, "title": "Review", "attendees": [{"id": 3}]},
            "/api/events/{id}")
        self.assertEqual(kind, "events")
        self.assertEqual(rows[0]["id"], 748)
        self.assertFalse(complete)

    def test_single_object_snapshot_reports_changed_field_only(self):
        before = {"image_sha256": "a" * 64, "endpoints": [{
            "name": "event", "app": "HooliCalendar", "route": "/api/events/{id}",
            "url": "http://localhost:3017/api/events/748",
            "value": {"id": 748, "title": "Before", "attendees": [{"id": 3}]}}]}
        after = json.loads(json.dumps(before))
        after["endpoints"][0]["value"]["title"] = "After"
        result = compare(before, after)
        self.assertEqual(result["changes"][0]["updated"][0]["changed_fields"], ["title"])
        self.assertNotIn("Before", json.dumps(result))

    def test_requested_relations_are_separate_from_observed_flows(self):
        graph = build_intent_graph(ROOT / "datapipeline/examples/intent_task_apps.json",
                                   ROOT / "datapipeline/requested_relations.json")
        self.assertEqual(graph["stats"]["annotated_tasks"], 13)
        self.assertTrue(all(edge["evidence"] == "task_instruction_only" for edge in graph["edges"]))

    def test_capture_accepts_only_read_only_local_app_endpoint(self):
        class FakeResponse(io.BytesIO):
            status = 200

        manifest = {"endpoints": [{"name": "drafts", "url": "http://localhost:3016/api/drafts"}]}
        class FakeOpener:
            def open(self, request, timeout):
                self.method = request.get_method()
                self.cookie = request.get_header("Cookie")
                return FakeResponse(b'[{"id":1}]')

        opener = FakeOpener()
        with patch("state_snapshots.build_opener", return_value=opener):
            snapshot = capture(manifest, "a" * 64, {"drafts": {"Cookie": "private-session"}})
        self.assertEqual(snapshot["endpoints"][0]["app"], "HooliMail")
        self.assertEqual(opener.method, "GET")
        self.assertEqual(opener.cookie, "private-session")
        self.assertNotIn("private-session", json.dumps(snapshot))
        manifest["endpoints"][0]["url"] = "https://example.com/api/drafts"
        with self.assertRaises(ValueError):
            capture(manifest, "a" * 64)

    def test_assembled_graph_keeps_evidence_layers_distinct(self):
        op_graph = {"nodes": [{"id": "app:x", "kind": "app"}], "edges": [{
            "source": "app:x", "target": "app:y", "relation": "task_cooccurrence"}]}
        obj_graph = {"edges": [{"source": "api:x:GET:/api/items", "target": "entity:x:items",
                                "relation": "reads_object_type"}]}
        intent_graph = {"nodes": [], "edges": [{"source": "app:x", "target": "app:y",
                                                  "relation": "source_to_artifact"}]}
        pilot = {"source_operation": "api:x:POST:/api/items", "target_operation": "api:x:GET:/api/items",
                 "relation": "pilot_state_change_verified", "check_count": 1,
                 "task_id": "example-f001", "image_sha256": "a" * 64}
        result = assemble(op_graph, obj_graph, intent_graph, pilot)
        self.assertEqual(len(result["layer_counts"]), 4)
        self.assertEqual(result["layer_counts"]["pinned_vm_pilot"], 1)


if __name__ == "__main__":
    unittest.main()
