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
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import traceback
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import NoReturn

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

CONTEXT_CAP = 9000


def disabled() -> bool:
    """The kill switch: `AI_MEMORY_DISABLED=1`, and nothing else, means off."""
    return os.environ.get("AI_MEMORY_DISABLED") == "1"


def fallback(event: str) -> dict:
    """The non-blocking reply for `event` when the hook has nothing to say."""
    return {"decision": "allow"} if event == "PreToolUse" else {}


def emit(text: str) -> dict:
    """The Antigravity reply that adds `text` to the context, cut at CONTEXT_CAP."""
    return {"injectSteps": [{"userMessage": text[:CONTEXT_CAP]}]}


def state_root() -> Path:
    """`state.state_root()`, repeated here so a broken `state.py` is logged too.

    A test holds the two to the same answer.
    """
    override = os.environ.get("AI_MEMORY_STATE_ROOT")
    if override:
        return Path(override)
    return Path.home() / ".local" / "state" / "ai-memory"


def _append(text: str) -> None:
    """Append `text` to `hook.log` in the state root, creating the root."""
    root = state_root()
    root.mkdir(parents=True, exist_ok=True)
    with (root / "hook.log").open("a", encoding="utf-8") as fh:
        fh.write(text)


def _stamp() -> str:
    """The time and the hook's script name that open every hook.log entry."""
    return f"{datetime.now().astimezone().isoformat(timespec='seconds')} {Path(sys.argv[0]).name}"


def _log_failure() -> None:
    """Append the exception being handled to `hook.log`, under a stamp.

    A failure to log is swallowed as well: the hook still has to exit 0 when
    the state root cannot be written.
    """
    try:
        _append(f"{_stamp()}\n{traceback.format_exc().rstrip()}\n")
    except BaseException:
        pass


def log_problems(problems: list[tuple[str, str]]) -> None:
    """Append each (rel, reason) pair from `notes.load_notes` to `hook.log`.

    One line each, under the stamp, with the path and the reason and never
    the note's text. A failure to log is swallowed, so it never costs the
    hook what it injects.
    """
    if not problems:
        return
    try:
        stamp = _stamp()
        _append("".join(f"{stamp} {rel}: {' '.join(reason.split())}\n"
                        for rel, reason in problems))
    except BaseException:
        pass


def not_set(exc: Exception) -> None:
    """Say on one stderr line which value to set, and in which file.

    A skill that is not set up is no failure, so nothing goes to `hook.log`
    and nothing is injected. A failure to write is swallowed.
    """
    try:
        print(f"ai-memory: {' '.join(str(exc).split())}", file=sys.stderr, flush=True)
    except BaseException:
        pass


def _nonblank(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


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
    project_dir = first if _nonblank(first) else (cwd if isinstance(cwd, str) else "")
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
