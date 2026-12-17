#!/usr/bin/env python3
# adapters/antigravity/sessionstart.py
"""SessionStart hook: give the Antigravity session the lines of the pinned notes.

Antigravity sends `conversationId` and no `source` field; the adapter contract
maps `source` to `startup`, so every start gets the pinned lines the
conversation was not given yet, newest first, within PINNED_BUDGET. A second
SessionStart for the same `conversationId` gets nothing. A subagent gets
nothing either: its `rootConversationId` differs from its `conversationId`
(see `_common.is_subagent`). The reply wraps the text in Antigravity's
`injectSteps`. The script modules are imported inside the handler, so a
missing one fails open under `_common.run()`.
"""
from __future__ import annotations

import _common

EVENT = "SessionStart"


def handle(payload: dict) -> dict | None:
    if _common.is_subagent(payload):
        return None
    import notes
    import retrieve
    import state

    session = str(payload.get("conversationId") or "")
    try:
        vault = notes.vault_root()
        memory = notes.memory_dir(vault)
    except LookupError as exc:  # vault.root is not set or vault.area is bad: the skill is off
        _common.not_set(exc)
        return None
    found, problems = notes.load_notes(memory, vault)
    _common.log_problems(problems)
    given = set(state.seen(session)["injected"])
    fresh = [note for note in retrieve.pinned(found) if note.rel not in given]
    text = "\n".join([retrieve.header("pinned", vault), *map(retrieve.line, fresh)])
    # After the text, and on its own: an odd entry in sessions/ must never
    # cost a session its pinned lines.
    try:
        state.prune()
    except Exception:  # noqa: BLE001
        pass
    if not fresh:
        return None
    rels = [note.rel for note in fresh]
    state.remember(session, rels, [])
    state.log(EVENT, session, "pinned", rels, chars=len(text))
    return _common.emit(text)


if __name__ == "__main__":
    _common.run(EVENT, handle)
