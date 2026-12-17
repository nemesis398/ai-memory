# adapters/antigravity/_common.py
"""The harness every ai-memory Antigravity hook adapter runs under.

Antigravity runs a plugin hook with the plugin root as its working directory,
hands it one JSON object on stdin and expects one JSON object on stdout. The
rule is the same as under Claude Code: fail open. Whatever goes wrong, the
adapter prints the non-blocking reply for its event and exits 0: `{}` on every
event, and `{"decision":"allow"}` on `PreToolUse`, because an empty object
denies the tool call in Antigravity. The traceback goes to `hook.log` in the
state root, never to stdout.

A vault that is not configured is not wrong: the hook says on one stderr line
which key to set in which file, and injects nothing. The script modules
(`notes`, `retrieve`, `state`) are imported inside the handler, never at
module level, so a missing one fails open under `run`. A hook that prints
anything but its one JSON line breaks the turn, so `run` catches
BaseException and drops whatever the handler printed.

The fail-open helpers (the kill switch, the state root, the `hook.log`
logging and `not_set`) are the Claude adapter's, loaded from
`adapters/claude/_common.py` so they exist once. The reply shapes, the
fallback, the input mapping and `run` are Antigravity's own.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NoReturn

_CLAUDE_COMMON = Path(__file__).resolve().parents[1] / "claude" / "_common.py"
try:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    _spec = importlib.util.spec_from_file_location("_ai_memory_claude_common", _CLAUDE_COMMON)
    _claude = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_claude)
except BaseException:
    # The Claude module is missing or broken. Every hook in this tree answers
    # `{}` as its fallback, so print that and leave.
    print("{}", flush=True)
    os._exit(0)

CONTEXT_CAP = _claude.CONTEXT_CAP
disabled = _claude.disabled
state_root = _claude.state_root
_append = _claude._append
_stamp = _claude._stamp
_log_failure = _claude._log_failure
log_problems = _claude.log_problems
not_set = _claude.not_set


def fallback(event: str) -> dict:
    """The non-blocking reply for `event` when the hook has nothing to say."""
    return {"decision": "allow"} if event == "PreToolUse" else {}


def is_subagent(payload: dict) -> bool:
    """Whether the hook fired inside a subagent, which gets no memory.

    The two ids are equal in a main session (seen live); that they differ in
    a subagent is not yet captured. A missing or blank `rootConversationId`
    counts as a main session.
    """
    root = payload.get("rootConversationId")
    if not isinstance(root, str) or not root:
        return False
    return payload.get("conversationId") != root


def emit(text: str) -> dict:
    """The Antigravity reply that adds `text` to the context, cut at CONTEXT_CAP."""
    return {"injectSteps": [{"userMessage": text[:CONTEXT_CAP]}]}


def prepare_environment(payload: dict) -> None:
    """Set the environment the shared modules would see through the shim.

    Antigravity sets `PLUGIN_ROOT` and `PLUGIN_DATA` and does not set
    `CLAUDE_PLUGIN_ROOT`. The plugin root is `PLUGIN_ROOT`, or the working
    directory when it is unset. The project directory is `workspacePaths[0]`,
    or `cwd` when the list is empty or its first entry is blank.
    """
    plugin_root = os.environ.get("PLUGIN_ROOT") or os.getcwd()
    paths = payload.get("workspacePaths")
    first = paths[0] if isinstance(paths, list) and paths else None
    cwd = payload.get("cwd")
    project_dir = first if isinstance(first, str) and first.strip() else (cwd if isinstance(cwd, str) else "")
    os.environ["CLAUDE_PLUGIN_ROOT"] = plugin_root
    os.environ["CLAUDE_PROJECT_DIR"] = project_dir
    os.environ["AGENT_HARNESS"] = "antigravity"


def run(event: str, handler: Callable[[dict], dict | None]) -> NoReturn:
    """Run `handler` on the payload from stdin and exit 0, whatever happens.

    The reply is always one JSON object on stdout: the handler's result when
    it has one, else the event's fallback reply. Whatever the handler prints
    is dropped. stdin is read first, also under the kill switch, which then
    skips the rest. Anything raised on the way is logged, never printed.
    """
    result = fallback(event)
    try:
        raw = sys.stdin.read()
        if not disabled():
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise ValueError("the hook input is not a JSON object")
            prepare_environment(payload)
            with contextlib.redirect_stdout(io.StringIO()):
                reply = handler(payload)
            if isinstance(reply, dict) and reply:
                result = reply
    except BaseException:
        _log_failure()
    try:
        print(json.dumps(result, separators=(",", ":")), flush=True)
    except BaseException:
        _log_failure()
    # Not SystemExit(0): when the flush of stdout at exit fails, as it does
    # once the reader has closed the pipe, Python exits 120. os._exit skips
    # that flush, and the line was flushed above.
    os._exit(0)
