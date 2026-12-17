#!/usr/bin/env python3
# adapters/claude/userpromptsubmit.py
"""UserPromptSubmit hook: the memory a prompt points at.

Two kinds of block, in this order:

- A digest for each domain the prompt touches through one of its keywords
  and that the session has not had a digest of, in name order. A digest
  that would push the text past CONTEXT_CAP is not added, and neither is
  any after it. Those domains stay undigested, so a later prompt that
  touches them gets their digest. A domain whose notes the session has all
  seen already has nothing to give and stays undigested too.
- The matches, at most MAX_MATCHES within MATCH_BUDGET, never a note the
  session already got or a digest above holds. When the digests leave too
  little room, the lowest-ranked matches are left out, so no line is ever
  cut off and the log names only what went out.

Nothing is repeated within a session (see `state`). A subagent gets nothing,
nor does a prompt Claude Code generated itself: a system message or one of
the wakeups. A headless `-p` prompt (`sdk`) is treated like a typed one.
The blocks and the log come from `scripts/inject.py`, shared with the
Antigravity adapter; the script modules are imported inside the handler, so
a missing one fails open under `run()` (see `_common`).
"""
from __future__ import annotations

import _common

EVENT = "UserPromptSubmit"
SKIPPED_SOURCES = frozenset({"system", "loop_wakeup", "schedule_wakeup", "poll_event"})


def handle(payload: dict) -> dict | None:
    if _common.is_subagent(payload) or payload.get("source") in SKIPPED_SOURCES:
        return None
    prompt = payload.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        return None
    import inject
    import state  # imported here, inside the handler, so a missing one fails open

    session = str(payload.get("session_id") or "")
    text = inject.prompt_memory(session, prompt, EVENT, _common)
    if not text:
        return None
    return _common.emit(EVENT, text)


if __name__ == "__main__":
    _common.run(handle)
