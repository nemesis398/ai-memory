#!/usr/bin/env python3
# adapters/antigravity/sessionstart.py
"""SessionStart hook: give the Antigravity session the lines of the pinned notes.

Antigravity sends `conversationId` and no `source` field; the adapter contract
maps `source` to `startup`, so every start gets the pinned lines the
conversation was not given yet, newest first, within PINNED_BUDGET. A second
SessionStart for the same `conversationId` gets nothing. A subagent gets
nothing either: `_common.is_subagent` stands down when `rootConversationId`
differs from `conversationId`. The reply wraps the text in Antigravity's
`injectSteps`. The pinned lines and the log come from `scripts/inject.py`,
shared with the Claude adapter; the script modules are imported inside the
handler, so a missing one fails open under `_common.run()`.
"""
from __future__ import annotations

import _common

EVENT = "SessionStart"


def handle(payload: dict) -> dict | None:
    if _common.is_subagent(payload):
        return None
    import inject
    import state  # imported here, inside the handler, so a missing one fails open

    session = str(payload.get("conversationId") or "")
    text = inject.session_start(session, EVENT, _common)
    if not text:
        return None
    return _common.emit(text)


if __name__ == "__main__":
    _common.run(EVENT, handle)
