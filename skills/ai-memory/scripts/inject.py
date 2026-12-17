"""The shared body of the memory injection hooks.

    session_start(session, event, common)   the pinned lines a session has not got
    prompt_memory(session, prompt, event, common)   the digests and matches a prompt points at

Both read the vault, build the blocks, remember what went out and log it, and
return the text to inject or None. Each adapter maps its own input fields onto
these arguments and wraps the returned text in its harness's reply shape.
`common` is the adapter's `_common` module, which holds the harness's
`not_set`, `log_problems` and `CONTEXT_CAP`. The script modules are imported
inside the functions, so a missing one fails open under the adapter's `run()`.

Stdlib only, because the hooks import this on every prompt.
"""
from __future__ import annotations


def _joined(blocks: list[str]) -> str:
    return "\n\n".join(blocks)


def session_start(session: str, event: str, common) -> str | None:
    """The pinned lines the session was not given yet, or None."""
    import notes
    import retrieve
    import state

    try:
        vault = notes.vault_root()
        memory = notes.memory_dir(vault)
    except LookupError as exc:  # vault.root is not set or vault.area is bad: the skill is off
        common.not_set(exc)
        return None
    found, problems = notes.load_notes(memory, vault)
    common.log_problems(problems)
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
    state.log(event, session, "pinned", rels, chars=len(text))
    return text


def prompt_memory(session: str, prompt: str, event: str, common) -> str | None:
    """The digest and match blocks a prompt points at, or None."""
    import notes
    import retrieve
    import state

    try:
        vault = notes.vault_root()
        memory = notes.memory_dir(vault)
    except LookupError as exc:  # vault.root is not set or vault.area is bad: the skill is off
        common.not_set(exc)
        return None
    found, problems = notes.load_notes(memory, vault)
    common.log_problems(problems)
    try:
        domains = notes.load_domains()
    except ValueError as exc:  # a mistyped memory.domains: no digests, matches still go
        common.not_set(exc)
        domains = {}
    seen = state.seen(session)
    taken = set(seen["injected"])
    blocks: list[str] = []

    def block(head: str, chosen: list) -> str:
        return "\n".join([head, *map(retrieve.line, chosen)])

    def fits(new: str) -> bool:
        return len(_joined([*blocks, new])) <= common.CONTEXT_CAP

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
        state.log(event, session, "digest", rels, domain, chars=len(digested))
    if hits:
        state.log(event, session, "match", match_rels, chars=len(matched))
    return _joined(blocks)
