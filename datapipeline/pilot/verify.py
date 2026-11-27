#!/usr/bin/env python3
"""Check the HooliMail pilot's before/after state summaries."""

from __future__ import annotations

import json
from pathlib import Path


HERE = Path(__file__).resolve().parent


def verify(before: dict, after: dict) -> dict[str, bool]:
    body = after.get("draft_body", "")
    subject = before["pilot_subject"]
    return {
        "same_image": before["image_sha256"] == after["image_sha256"],
        "subject_absent_before": before["matching_subject_count"] == 0
        and before["matching_sent_subject_count"] == 0,
        "draft_count_increased_by_one": after["email_drafts_count"]
        == before["email_draft_count"] + 1,
        "api_draft_count_increased_by_one": after["api_drafts_count"]
        == before["draft_count"] + 1,
        "one_matching_draft": after["matching_email_drafts_count"] == 1
        and after["matching_api_drafts_count"] == 1,
        "new_draft_id": after["draft_id"] not in before["email_draft_ids"],
        "recipient_is_self": after["draft_recipient"]
        == "michael.scott@dundermifflin.com",
        "exact_subject": after["draft_subject"] == subject,
        "award_categories_in_body": "confirm the Dundies award categories" in body,
        "volunteers_in_body": "identify volunteers for ceremony setup" in body,
        "sent_count_unchanged": after["sent_count"] == before["sent_count"],
        "no_matching_sent_email": after["matching_sent_count"] == 0,
    }


def main() -> None:
    before = json.loads((HERE / "baseline_drafts.json").read_text())
    after = json.loads((HERE / "after_state.json").read_text())
    checks = verify(before, after)
    for name, passed in checks.items():
        print(f"{'PASS' if passed else 'FAIL'} {name}")
    raise SystemExit(0 if all(checks.values()) else 1)


if __name__ == "__main__":
    main()
