#!/usr/bin/env python3
# adapters/claude/sessionstart.py
"""SessionStart hook: give the session the lines of the pinned notes.

The pinned notes are the operating knowledge nearly every session needs,
injected as one line each under the pinned header, newest first, within
PINNED_BUDGET. Each line goes out once per session:

- `startup`, `clear` and `fork` get every pinned line the session was not
  given yet, which for a new session id is all of them.
- `resume` gets only what is new, because its transcript already holds the
  lines it was given before.
- `compact` forgets the session first, because the summary lost the lines,
  so the pinned lines go out again and the prompt hooks may repeat theirs.

A subagent gets nothing. The pinned lines and the log come from
`scripts/inject.py`, shared with the Antigravity adapter; the script modules
are imported inside the handler, so a missing one fails open under `run()`
(see `_common`).
"""
from __future__ import annotations

import _common

EVENT = "SessionStart"


def handle(payload: dict) -> dict | None:
    if _common.is_subagent(payload):
        return None
    import inject
    import state  # imported here, inside the handler, so a missing one fails open

    session = str(payload.get("session_id") or "")
    if payload.get("source") == "compact":
        state.forget(session)
    text = inject.session_start(session, EVENT, _common)
    if not text:
        return None
    return _common.emit(EVENT, text)


if __name__ == "__main__":
    _common.run(handle)
