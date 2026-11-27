#!/usr/bin/env python3
"""Turn supported graph relations into task blueprints requiring VM validation."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from build_graph import ROOT


TEMPLATES = (
    {
        "id": "hoolichat_conversation_lookup",
        "relation": "data_reuse_inferred",
        "source": "api:hoolichat:GET:/api/conversations",
        "target": "api:hoolichat:GET:/api/conversations/{id}/messages",
        "app": "HooliChat",
        "instruction_template": (
            "在 HooliChat 找到「{conversation_name}」群聊，根据现有消息回答「{question}」。"
            "给出可核对的发言者和消息时间；如果群聊中没有答案，请明确说明。"
        ),
        "slots_to_ground": ["conversation_name", "question"],
        "state_preconditions": [
            "目标群聊在所选 VM 镜像中存在",
            "问题可由该群聊中的消息回答或明确判定无答案",
        ],
        "expected_postconditions": ["无需修改应用状态；最终答复与群聊消息一致"],
        "verification_plan": [
            "从固定镜像读取目标群聊及消息，生成答案与引用依据",
            "检查新题与现有任务的语义重复度",
            "在干净 VM 上用桌面界面执行并核对最终答复",
        ],
    },
    {
        "id": "hoolimail_save_draft",
        "relation": "write_then_read_candidate",
        "source": "api:hoolimail:POST:/api/drafts",
        "target": "api:hoolimail:GET:/api/drafts",
        "app": "HooliMail",
        "instruction_template": (
            "在 HooliMail 给「{recipient}」保存一封未发送草稿，主题为「{subject}」，"
            "正文包含「{required_content}」。保存后确认它出现在草稿箱里。"
        ),
        "slots_to_ground": ["recipient", "subject", "required_content"],
        "state_preconditions": [
            "收件人地址或联系人在所选 VM 镜像中有效",
            "草稿箱中没有同主题的旧草稿，或已设定唯一标识",
        ],
        "expected_postconditions": [
            "新增一封包含指定收件人、主题和正文内容的未发送草稿",
            "已发送邮件中不存在该草稿的副本",
        ],
        "verification_plan": [
            "固定镜像和题目参数，记录草稿箱初始状态",
            "通过桌面界面保存草稿，在新状态中按唯一标识查找",
            "检查未发送标记、正文要求及重复题风险",
        ],
    },
    {
        "id": "lockedin_publish_post",
        "relation": "write_then_read_candidate",
        "source": "api:lockedin:POST:/api/posts",
        "target": "api:lockedin:GET:/api/posts",
        "app": "LockedIn",
        "instruction_template": (
            "在 LockedIn 发布一条关于「{topic}」的动态，文中包含「{required_phrase}」。"
            "发布后确认新动态出现在自己的帖子列表。"
        ),
        "slots_to_ground": ["topic", "required_phrase"],
        "state_preconditions": [
            "所选 VM 镜像中用户可以正常发布动态",
            "指定短语足够独特，可区分已有帖子",
        ],
        "expected_postconditions": ["自己的帖子列表中新增一条满足主题与短语要求的动态"],
        "verification_plan": [
            "在固定镜像中记录已有帖子",
            "通过桌面界面发布并刷新帖子列表",
            "比较前后状态，检查内容与重复题风险",
        ],
    },
    {
        "id": "hoolicalendar_create_event",
        "relation": "write_then_read_candidate",
        "source": "api:hoolicalendar:POST:/api/events",
        "target": "api:hoolicalendar:GET:/api/events",
        "app": "HooliCalendar",
        "instruction_template": (
            "在 HooliCalendar 创建一个名为「{event_title}」的日程，"
            "时间为「{date_and_time}」，时长「{duration}」。保存后在日历里确认。"
        ),
        "slots_to_ground": ["event_title", "date_and_time", "duration"],
        "state_preconditions": [
            "所选 VM 镜像的日期和时区已固定",
            "目标时间没有不允许的冲突，且日程标题可唯一识别",
        ],
        "expected_postconditions": ["日历中新增一条标题和时间均匹配的日程"],
        "verification_plan": [
            "读取镜像中的当前日期、时区和现有日程",
            "通过桌面界面创建日程并检查刷新后状态",
            "比较前后状态，检查时间换算与重复题风险",
        ],
    },
)


def construct(graph: dict, min_observations: int = 2) -> dict:
    """Emit only templates backed by an observed operation-level edge."""
    edge_by_key = {
        (edge["relation"], edge["source"], edge["target"]): edge
        for edge in graph["edges"]
    }
    candidates = []
    for template in TEMPLATES:
        edge = edge_by_key.get((template["relation"], template["source"], template["target"]))
        if edge is None or edge["weight"] < min_observations:
            continue
        candidates.append({
            "candidate_id": template["id"],
            "readiness": "blueprint_requires_state_grounding_and_vm_replay",
            "app": template["app"],
            "instruction_template": template["instruction_template"],
            "slots_to_ground": template["slots_to_ground"],
            "operation_path": [template["source"], template["target"]],
            "relation": template["relation"],
            "evidence": {
                "observations": edge["weight"],
                "source_tasks": edge["task_count"],
                "example_episodes": edge["examples"],
            },
            "state_preconditions": template["state_preconditions"],
            "expected_postconditions": template["expected_postconditions"],
            "verification_plan": template["verification_plan"],
        })
    return {
        "schema_version": 1,
        "status": "unverified_blueprints_not_benchmark_tasks",
        "graph_sources": graph["sources"],
        "min_observations": min_observations,
        "cross_app_data_flow_edges": sum(
            edge["relation"] == "app_data_flow_inferred" for edge in graph["edges"]
        ),
        "candidates": candidates,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, default=ROOT / "datapipeline/output/graph.json")
    parser.add_argument("--output", type=Path, default=ROOT / "datapipeline/output/candidates.json")
    parser.add_argument("--min-observations", type=int, default=2)
    args = parser.parse_args()
    if args.min_observations < 1:
        parser.error("--min-observations must be positive")
    graph_bytes = args.graph.read_bytes()
    result = construct(json.loads(graph_bytes), args.min_observations)
    result["graph_sha256"] = hashlib.sha256(graph_bytes).hexdigest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(result['candidates'])} unverified task blueprints to {args.output}")


if __name__ == "__main__":
    main()
