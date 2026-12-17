#!/usr/bin/env python3
# adapters/antigravity/preinvocation.py
"""PreInvocation hook: the memory the Antigravity prompt points at.

Antigravity fires PreInvocation before every model step, with `invocationNum`
0 at the start of a turn and growing on later steps. Only `invocationNum` 0 is
Claude Code's UserPromptSubmit; a later step replies `{}` without running any
shared logic, so the memory lines go out once per turn. A missing or
non-number `invocationNum` counts as 0, as the shim treats it.

The prompt is `lastUserInput`. Two kinds of block go out in this order, as
under Claude Code: a digest for each domain the prompt touches and the turn
has not had a digest of, in name order, then the matching lines, within
CONTEXT_CAP. Nothing is repeated within a conversation. A subagent gets
nothing: `_common.is_subagent` stands down when `rootConversationId` differs
from `conversationId`. The blocks and the log come from `scripts/inject.py`,
shared with the Claude adapter; the script modules are imported inside the
handler (see `_common`).
"""
from __future__ import annotations

import _common

EVENT = "PreInvocation"


def _invocation_num(payload: dict) -> float:
    """The step number: a JSON number, else 0. A boolean is not a number."""
    value = payload.get("invocationNum")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return value


def handle(payload: dict) -> dict | None:
    if _common.is_subagent(payload) or _invocation_num(payload) > 0:
        return None
    prompt = payload.get("lastUserInput")
    if not isinstance(prompt, str) or not prompt.strip():
        return None
    import inject
    import state  # imported here, inside the handler, so a missing one fails open

    session = str(payload.get("conversationId") or "")
    text = inject.prompt_memory(session, prompt, EVENT, _common)
    if not text:
        return None
    return _common.emit(text)


if __name__ == "__main__":
    _common.run(EVENT, handle)
