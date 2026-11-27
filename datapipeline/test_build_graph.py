"""Small provenance checks for the offline graph extractor."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from build_graph import (
    ToolCall, add_operation_evidence, extract_operations, normalize_route,
    read_tool_calls,
)
from construct_candidates import construct


class GraphExtractionTests(unittest.TestCase):
    def test_result_value_used_later_creates_data_edge(self):
        source = extract_operations(ToolCall(
            1, "bash", "curl http://localhost:3004/api/conversations",
            '{"id":"conv-9123"}',
        ))[0]
        target = extract_operations(ToolCall(
            3, "bash", "curl http://localhost:3004/api/conversations/conv-9123/messages",
        ))[0]
        nodes, edges = {}, {}
        add_operation_evidence([source, target], "example-f001", "run/example-f001",
                               "Find the conversation", nodes, edges)
        self.assertIn((source.node_id, target.node_id, "data_reuse_inferred"), edges)

    def test_given_value_or_parallel_call_does_not_create_data_edge(self):
        source = extract_operations(ToolCall(
            1, "bash", "curl http://localhost:3004/api/conversations",
            '{"id":"conv-9123"}',
        ))[0]
        target = extract_operations(ToolCall(
            1, "bash", "curl http://localhost:3004/api/conversations/conv-9123/messages",
        ))[0]
        _, edges = {}, {}
        add_operation_evidence([source, target], "example-f001", "run/example-f001",
                               "Check conv-9123", {}, edges)
        self.assertFalse(any(key[2] == "data_reuse_inferred" for key in edges))

    def test_compound_result_is_not_assigned_to_each_endpoint(self):
        call = ToolCall(1, "bash",
                        "curl http://localhost:3004/api/conversations; "
                        "curl http://localhost:3017/api/events",
                        '{"id":"conv-9123"}')
        operations = extract_operations(call)
        self.assertEqual(len(operations), 2)
        self.assertTrue(all(op.result is None for op in operations))

    def test_compound_command_does_not_leak_other_request_values(self):
        source = extract_operations(ToolCall(
            1, "bash", "curl http://localhost:3004/api/conversations",
            '{"id":"conv-9123"}',
        ))[0]
        target = extract_operations(ToolCall(
            3, "bash", "curl http://localhost:3017/api/events; "
               "curl http://localhost:3016/api/drafts -d 'conv-9123'",
        ))[0]
        self.assertEqual(target.app, "HooliCalendar")
        self.assertNotIn("conv-9123", target.command)
        edges = {}
        add_operation_evidence([source, target], "example-f001", "run/example-f001",
                               "Find a conversation", {}, edges)
        self.assertFalse(any(key[2] == "data_reuse_inferred" for key in edges))

    def test_shared_background_value_does_not_create_data_edge(self):
        source = extract_operations(ToolCall(
            1, "bash", "curl http://localhost:3004/api/conversations",
            '{"email":"michael@example.com"}',
        ))[0]
        target = extract_operations(ToolCall(
            3, "bash", "curl http://localhost:3017/api/events?email=michael@example.com",
        ))[0]
        edges = {}
        add_operation_evidence([source, target], "example-f001", "run/example-f001",
                               "Check events", {}, edges,
                               background_tokens={"michael@example.com"})
        self.assertFalse(any(key[2] == "data_reuse_inferred" for key in edges))

    def test_route_hides_runtime_identifiers(self):
        self.assertEqual(normalize_route("/api/conversations/$conv/messages"),
                         "/api/conversations/{id}/messages")
        self.assertEqual(normalize_route("/api/conversations/conv-9123/messages"),
                         "/api/conversations/{id}/messages")

    def test_qwen_embedded_call_yields_input_without_result(self):
        messages = [{"role": "assistant", "content": [{"type": "text", "text":
            "<tool_call><function=bash><parameter=command>"
            "curl http://localhost:3016/api/emails"
            "</parameter></function></tool_call>"}]}]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "messages.json"
            path.write_text(json.dumps(messages), encoding="utf-8")
            calls = read_tool_calls(path)
        self.assertEqual(len(calls), 1)
        self.assertIsNone(calls[0].result)
        self.assertEqual(extract_operations(calls[0])[0].method, "GET")

    def test_candidate_requires_observed_edge(self):
        graph = {"sources": {}, "edges": [{
            "relation": "data_reuse_inferred",
            "source": "api:hoolichat:GET:/api/conversations",
            "target": "api:hoolichat:GET:/api/conversations/{id}/messages",
            "weight": 2, "task_count": 1, "examples": ["run/example-f001"],
        }]}
        result = construct(graph)
        self.assertEqual([item["candidate_id"] for item in result["candidates"]],
                         ["hoolichat_conversation_lookup"])
        self.assertIn("requires_state_grounding", result["candidates"][0]["readiness"])


if __name__ == "__main__":
    unittest.main()
