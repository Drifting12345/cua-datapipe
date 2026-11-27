# HooliMail task-construction pilot

Status: **desktop feasibility and state transition verified for one pinned VM
image**. This is a pilot task outside `tasks/final/`, not a new canonical
benchmark item.

## Provenance

- Blueprint: `hoolimail_save_draft` in `../output/candidates.json`.
- Graph relation: `POST /api/drafts` → `GET /api/drafts`, labelled
  `write_then_read_candidate`; 18 observations across 5 scored source tasks.
- VM image SHA-256:
  `cbb69a74da6ff22e76af749cb6e1fe1a0808d9715075f614d5c44d120420f7d2`.
- VM boot: fresh QEMU copy-on-write overlay in a temporary KVM Sandbox on
  2026-11-27. The source image was baked on 2026-10-25; this pilot pins that
  image rather than testing every daily image.
- Draft task: `situated_action-dp001.json`; it validates against
  `tasks/schema.json` and its rubric weights sum to 1.

## Observed result

The VM was booted from a clean overlay. HooliMail was opened in Firefox and
the task was performed using desktop mouse and keyboard actions. State checks
used read-only HTTP requests after the GUI action; no app API was used to
create or modify the draft.

| Check | Before | After |
| --- | ---: | ---: |
| `/api/drafts` records | 0 | 1 |
| Draft-folder email records | 2 | 3 |
| Sent-folder email records | 47 | 47 |
| Exact-subject draft records | 0 | 1 |
| Exact-subject sent records | 0 | 0 |

The new draft has the requested recipient, exact subject, and both required
body points. The compose window showed `Saved`, and the new entry remained
visible in Drafts after a page refresh. `screenshot_filled.png` and
`screenshot_drafts_list.png` record those GUI observations. State summaries
are in `baseline_drafts.json` and `after_state.json`. Recheck them with:

```bash
python3 datapipeline/pilot/verify.py
```

The verifier passes 12/12 checks. A model rollout and LLM rubric judge have
not been run on this new task; the pilot establishes that the instruction is
feasible in this pinned VM and that its outcome is objectively detectable.
The task remains a pilot until a current daily image and model rollout are
checked, and its rubric is reviewed against those trajectories.
