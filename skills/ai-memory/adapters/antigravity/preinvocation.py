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
nothing: its `rootConversationId` differs from its `conversationId` (see
`_common.is_subagent`). The script modules are imported inside the handler
(see `_common`).
"""
from __future__ import annotations

import _common

EVENT = "PreInvocation"


def _joined(blocks: list[str]) -> str:
    return "\n\n".join(blocks)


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
    try:
        domains = notes.load_domains()
    except ValueError as exc:  # a mistyped memory.domains: no digests, matches still go
        _common.not_set(exc)
        domains = {}
    seen = state.seen(session)
    taken = set(seen["injected"])
    blocks: list[str] = []

    def block(head: str, chosen: list) -> str:
        return "\n".join([head, *map(retrieve.line, chosen)])

    def fits(new: str) -> bool:
        return len(_joined([*blocks, new])) <= _common.CONTEXT_CAP

    digests: list[tuple[str, list[str], str]] = []
    touched = retrieve.touched_domains(retrieve.tokens(prompt), domains)
    for domain in sorted(touched - set(seen["digested"])):
        chosen = retrieve.digest(domain, found, taken)
        if not chosen:
            continue
        digested = block(retrieve.header("digest", vault, domain), chosen)
        if not fits(digested):
            break
        blocks.append(digested)
        rels = [note.rel for note in chosen]
        taken.update(rels)
        digests.append((domain, rels, digested))

    hits = retrieve.match_prompt(prompt, found, domains, taken)
    head = retrieve.header("match", vault)
    while hits and not fits(block(head, hits)):
        hits.pop()
    matched = block(head, hits)
    if hits:
        blocks.append(matched)

    if not blocks:
        return None
    match_rels = [note.rel for note in hits]
    state.remember(session, [rel for _, rels, _ in digests for rel in rels] + match_rels,
                   [domain for domain, _, _ in digests])
    for domain, rels, digested in digests:
        state.log(EVENT, session, "digest", rels, domain, chars=len(digested))
    if hits:
        state.log(EVENT, session, "match", match_rels, chars=len(matched))
    return _common.emit(_joined(blocks))


if __name__ == "__main__":
    _common.run(EVENT, handle)
