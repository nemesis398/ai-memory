"""The two Antigravity hook adapters, driven the way Antigravity drives them.

Each test runs a real adapter as a subprocess with an Antigravity payload on
stdin. The payloads come from the captured fixtures in
`tests/fixtures/antigravity/` (copied from galdr's shim captures, anonymized).
The environment is pinned by `subprocess_env`: the vault and the domain file
are fixtures, and the state root is the test's own temp dir.

Antigravity expects exactly one JSON object on stdout and exit 0: `injectSteps`
for injected text, `{}` for nothing, and `{"decision":"allow"}` as the
PreToolUse fail-open reply.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
ANTIGRAVITY = SKILL / "adapters" / "antigravity"
CLAUDE = SKILL / "adapters" / "claude"
PLUGIN = SKILL.parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "antigravity"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import front, write_note  # noqa: E402
from subprocess_env import subprocess_env  # noqa: E402

START, PRE = "sessionstart.py", "preinvocation.py"
HOOKS = (START, PRE)
CAP = 9000

SHOWN = "~/vault/AI/memory"
PINNED_HEADER = f"Pinned memory (notes in {SHOWN}; open one only when its line is not enough):"
MATCH_HEADER = f"Memory that may apply to this prompt (notes in {SHOWN}):"


def digest_header(domain: str) -> str:
    return f"Memory digest for {domain}, most recently verified first (notes in {SHOWN}):"


DAILY_LINE = "- daily-note-lives-in-the-vault: Daily notes: daily-notes/ at the vault root, one per day."
PLANE_LINE = "- plane-answers-in-json: Plane answers every query in JSON, so ask for fields."
PINNED_TEXT = "\n".join([PINNED_HEADER, DAILY_LINE, PLANE_LINE])
UGREP_LINE = ("- ugrep-is-grep-in-the-bash-tool: In the Bash tool, grep is ugrep,"
              " so call command grep for GNU behavior.")
UGREP_TEXT = "\n".join([MATCH_HEADER, UGREP_LINE])
HOMELAB_TEXT = "\n".join([
    digest_header("homelab"),
    "- caddy-reloads-config-on-sighup: Caddy reloads its Caddyfile on SIGHUP without dropping"
    " connections.",
    "- traefik-labels-need-a-network: Traefik routes a container only when its labels name the"
    " shared network.",
])


def build_vault(memory: Path) -> None:
    shared = front(domain="[filler]", updated="2026-01-01",
                   description='"An unrelated filler note."')
    for i in range(300):
        write_note(memory, f"filler-{i:04d}.md", shared)
    write_note(memory, "plane-answers-in-json.md", front(
        domain="[plane]", updated="2026-10-10", tags="[reference, pinned]",
        description='"Plane answers every query in JSON, so ask for fields."'))
    write_note(memory, "daily-note-lives-in-the-vault.md", front(
        domain="[obsidian]", updated="2026-10-12", tags="[reference, pinned]",
        description='"Daily notes: daily-notes/ at the vault root, one per day."'))
    write_note(memory, "caddy-reloads-config-on-sighup.md", front(
        domain="[homelab]", updated="2026-10-05",
        description='"Caddy reloads its Caddyfile on SIGHUP without dropping connections."'))
    write_note(memory, "traefik-labels-need-a-network.md", front(
        domain="[homelab]", updated="2026-09-20",
        description='"Traefik routes a container only when its labels name the shared network."'))
    write_note(memory, "ugrep-is-grep-in-the-bash-tool.md", front(
        domain="[desktop]", updated="2026-10-01",
        description='"In the Bash tool, grep is ugrep, so call command grep for GNU behavior."'))


DOMAINS = {"homelab": ["docker", "caddy"], "desktop": ["sway"]}

ROOT = Path()


def setUpModule() -> None:
    global ROOT
    ROOT = Path(tempfile.mkdtemp(prefix="ai-memory-antigravity-"))
    build_vault(ROOT / "home" / "vault" / "AI" / "memory")
    (ROOT / "domains.json").write_text(json.dumps(DOMAINS), encoding="utf-8")


def tearDownModule() -> None:
    shutil.rmtree(ROOT, ignore_errors=True)


def fixture(name: str, **changes) -> dict:
    data = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    data.update(changes)
    return data


class AdapterCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.state = self.tmp / "state"

    def drive(self, script: str, payload: dict | None = None, adapters: Path = ANTIGRAVITY,
              stdin: str | None = None, **env: str) -> subprocess.CompletedProcess:
        pinned = {"AI_MEMORY_VAULT": str(ROOT / "home" / "vault"),
                  "AI_MEMORY_DOMAINS": str(ROOT / "domains.json"),
                  "HOME": str(ROOT / "home")}
        data = json.dumps(payload) if stdin is None else stdin
        return subprocess.run(
            [sys.executable, "-B", str(adapters / script)],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, env=subprocess_env(self.tmp, **{**pinned, **env}),
            cwd=self.tmp, timeout=30,
        )

    def reply(self, script: str, payload: dict, **env: str) -> dict:
        done = self.drive(script, payload, **env)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(done.stdout.count("\n"), 1, done.stdout)
        output = json.loads(done.stdout)
        self.assertIsInstance(output, dict)
        return output

    def injected(self, script: str, payload: dict, **env: str) -> str:
        output = self.reply(script, payload, **env)
        self.assertEqual(list(output), ["injectSteps"])
        self.assertEqual(len(output["injectSteps"]), 1)
        step = output["injectSteps"][0]
        self.assertEqual(list(step), ["userMessage"])
        self.assertLessEqual(len(step["userMessage"]), CAP)
        return step["userMessage"]

    def assertQuiet(self, done: subprocess.CompletedProcess) -> None:
        """Exit 0 and the empty reply, with nothing on stderr."""
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "{}\n", ""))

    def logged(self) -> list[dict]:
        path = self.state / "injections.jsonl"
        if not path.exists():
            return []
        return [json.loads(row) for row in path.read_text(encoding="utf-8").splitlines()]

    def hook_log(self) -> str:
        path = self.state / "hook.log"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def sessions(self) -> list[Path]:
        folder = self.state / "sessions"
        return list(folder.iterdir()) if folder.exists() else []


class SessionStartTest(AdapterCase):
    def test_the_fixture_injects_the_pinned_lines_once_per_conversation(self):
        payload = fixture("SessionStart")
        self.assertEqual(self.reply(START, payload),
                         {"injectSteps": [{"userMessage": PINNED_TEXT}]})
        [entry] = self.logged()
        self.assertEqual(
            {k: entry[k] for k in ("session", "event", "reason", "rels", "chars", "detail")},
            {"session": payload["conversationId"], "event": "SessionStart", "reason": "pinned",
             "rels": ["AI/memory/daily-note-lives-in-the-vault.md",
                      "AI/memory/plane-answers-in-json.md"],
             "chars": len(PINNED_TEXT), "detail": ""})
        self.assertNotIn("Traceback", self.hook_log())
        # The same conversation gets nothing again.
        self.assertQuiet(self.drive(START, payload))
        # Another conversation gets the pinned lines.
        other = {**payload, "conversationId": "11111111-1111-1111-1111-111111111111"}
        self.assertEqual(self.injected(START, other), PINNED_TEXT)

    def test_a_subagent_gets_nothing(self):
        payload = fixture("SessionStart",
                          rootConversationId="11111111-1111-1111-1111-111111111111")
        self.assertQuiet(self.drive(START, payload))
        self.assertEqual(self.logged(), [])
        self.assertEqual(self.sessions(), [])
        self.assertEqual(self.hook_log(), "")

    def test_a_matching_root_conversation_id_is_a_main_session(self):
        payload = fixture("SessionStart")
        payload["rootConversationId"] = payload["conversationId"]
        self.assertEqual(self.reply(START, payload),
                         {"injectSteps": [{"userMessage": PINNED_TEXT}]})

    def test_a_missing_root_conversation_id_is_a_main_session(self):
        payload = fixture("SessionStart")
        self.assertNotIn("rootConversationId", payload)
        self.assertEqual(self.reply(START, payload),
                         {"injectSteps": [{"userMessage": PINNED_TEXT}]})


class PreInvocationTest(AdapterCase):
    def test_invocation_zero_gets_the_digest_and_matches(self):
        first = fixture("PreInvocation",
                        lastUserInput="Why does docker restart caddy every night?")
        self.assertEqual(self.reply(PRE, first),
                         {"injectSteps": [{"userMessage": HOMELAB_TEXT}]})
        second = fixture("PreInvocation", lastUserInput="docker again, and ugrep")
        self.assertEqual(self.reply(PRE, second),
                         {"injectSteps": [{"userMessage": UGREP_TEXT}]})
        digest, match = self.logged()
        self.assertEqual(
            {k: digest[k] for k in ("session", "event", "reason", "rels", "chars", "detail")},
            {"session": first["conversationId"], "event": "PreInvocation", "reason": "digest",
             "rels": ["AI/memory/caddy-reloads-config-on-sighup.md",
                      "AI/memory/traefik-labels-need-a-network.md"],
             "chars": len(HOMELAB_TEXT), "detail": "homelab"})
        self.assertEqual(
            {k: match[k] for k in ("event", "reason", "rels", "chars")},
            {"event": "PreInvocation", "reason": "match",
             "rels": ["AI/memory/ugrep-is-grep-in-the-bash-tool.md"],
             "chars": len(UGREP_TEXT)})

    def test_later_steps_reply_nothing_without_side_effects(self):
        payload = fixture("PreInvocation", invocationNum=2,
                          lastUserInput="Why does docker restart caddy every night?")
        done = self.drive(PRE, payload)
        self.assertQuiet(done)
        self.assertEqual(self.logged(), [])
        self.assertEqual(self.sessions(), [])
        self.assertEqual(self.hook_log(), "")

    def test_missing_or_non_number_invocation_num_counts_as_zero(self):
        for i, value in enumerate(("absent", "2", True, None, 0.0)):
            with self.subTest(value=value):
                payload = fixture("PreInvocation",
                                  conversationId=f"00000000-0000-0000-0000-00000000000{i}")
                payload["lastUserInput"] = "docker caddy"
                if value == "absent":
                    payload.pop("invocationNum")
                else:
                    payload["invocationNum"] = value
                self.assertEqual(self.injected(PRE, payload), HOMELAB_TEXT)

    def test_a_subagent_gets_nothing(self):
        payload = fixture("PreInvocation",
                          lastUserInput="Why does docker restart caddy every night?",
                          rootConversationId="11111111-1111-1111-1111-111111111111")
        self.assertQuiet(self.drive(PRE, payload))
        self.assertEqual(self.logged(), [])
        self.assertEqual(self.sessions(), [])
        self.assertEqual(self.hook_log(), "")

    def test_a_matching_root_conversation_id_is_a_main_session(self):
        payload = fixture("PreInvocation",
                          lastUserInput="Why does docker restart caddy every night?")
        payload["rootConversationId"] = payload["conversationId"]
        self.assertEqual(self.reply(PRE, payload),
                         {"injectSteps": [{"userMessage": HOMELAB_TEXT}]})

    def test_a_missing_root_conversation_id_is_a_main_session(self):
        payload = fixture("PreInvocation",
                          lastUserInput="Why does docker restart caddy every night?")
        self.assertNotIn("rootConversationId", payload)
        self.assertEqual(self.reply(PRE, payload),
                         {"injectSteps": [{"userMessage": HOMELAB_TEXT}]})


class FailOpenTest(AdapterCase):
    def test_a_broken_vault_path_replies_nothing_and_logs_a_traceback(self):
        for script in HOOKS:
            with self.subTest(script=script):
                (self.state / "hook.log").unlink(missing_ok=True)
                payload = (fixture("SessionStart") if script == START
                           else fixture("PreInvocation", lastUserInput="docker caddy"))
                done = self.drive(script, payload, AI_MEMORY_VAULT="~nosuchuser_ai_memory/vault")
                self.assertQuiet(done)
                trace = self.hook_log()
                self.assertIn("Traceback (most recent call last)", trace)
                self.assertIn("RuntimeError", trace)

    def test_malformed_and_empty_stdin_get_the_fallback_reply(self):
        for script in HOOKS:
            for raw in ("", "{not json", "[1, 2]", '"text"', "3"):
                with self.subTest(script=script, raw=raw):
                    done = self.drive(script, stdin=raw)
                    self.assertQuiet(done)
                    self.assertIn("Traceback (most recent call last)", self.hook_log())

    def test_each_adapter_fails_open_without_its_script_modules(self):
        skill = self.tmp / "skill"
        (skill / "scripts").mkdir(parents=True)
        copied = skill / "adapters" / "antigravity"
        copied.mkdir(parents=True)
        (skill / "adapters" / "claude").mkdir(parents=True)
        shutil.copy(CLAUDE / "_common.py", skill / "adapters" / "claude")
        for name in ("_common.py", *HOOKS):
            shutil.copy(ANTIGRAVITY / name, copied)
        cases = ((START, fixture("SessionStart")),
                 (PRE, fixture("PreInvocation", lastUserInput="ugrep")))
        for script, payload in cases:
            with self.subTest(script=script):
                self.assertQuiet(self.drive(script, payload, adapters=copied))
        trace = self.hook_log()
        for script in HOOKS:
            self.assertIn(f" {script}\nTraceback (most recent call last)", trace)
        self.assertEqual(trace.count("ModuleNotFoundError: No module named"), 2)
        self.assertEqual(self.logged(), [])

    def test_a_missing_claude_common_answers_the_fallback(self):
        # Without the Claude module the Antigravity harness has nothing to
        # load its helpers from; it still prints `{}` and exits 0.
        skill = self.tmp / "skill"
        (skill / "scripts").mkdir(parents=True)
        copied = skill / "adapters" / "antigravity"
        copied.mkdir(parents=True)
        (skill / "adapters" / "claude").mkdir(parents=True)
        for name in ("_common.py", *HOOKS):
            shutil.copy(ANTIGRAVITY / name, copied)
        cases = ((START, fixture("SessionStart")),
                 (PRE, fixture("PreInvocation", lastUserInput="ugrep")))
        for script, payload in cases:
            with self.subTest(script=script):
                done = self.drive(script, payload, adapters=copied)
                self.assertEqual((done.returncode, done.stdout, done.stderr),
                                 (0, "{}\n", ""))
        self.assertEqual(self.logged(), [])
        self.assertEqual(self.sessions(), [])
        self.assertEqual(self.hook_log(), "")

    def test_a_missing_config_is_one_stderr_line_and_no_injection(self):
        config = self.tmp / "absent" / "config.json"
        cases = ((START, fixture("SessionStart")),
                 (PRE, fixture("PreInvocation", lastUserInput="docker caddy")))
        for script, payload in cases:
            with self.subTest(script=script):
                done = self.drive(script, payload, AI_MEMORY_VAULT="",
                                  AI_MEMORY_CONFIG=str(config))
                self.assertEqual((done.returncode, done.stdout), (0, "{}\n"))
                self.assertEqual(done.stderr,
                                 f"ai-memory: set `vault.root` in `{config}`\n")
        self.assertEqual(self.hook_log(), "")
        self.assertEqual(self.logged(), [])

    def test_the_kill_switch_replies_nothing(self):
        for script, payload in ((START, fixture("SessionStart")),
                                (PRE, fixture("PreInvocation", lastUserInput="ugrep"))):
            with self.subTest(script=script):
                self.assertQuiet(self.drive(script, payload, AI_MEMORY_DISABLED="1"))
        self.assertEqual(self.logged(), [])
        self.assertEqual(self.sessions(), [])


class CommonTest(AdapterCase):
    def run_code(self, event: str, handler: str, stdin: str, **env: str
                 ) -> subprocess.CompletedProcess:
        code = ("import os, sys\n"
                f"sys.path.insert(0, {str(ANTIGRAVITY)!r})\n"
                "import _common\n"
                f"{handler}\n"
                f"_common.run({event!r}, handler)\n")
        return subprocess.run(
            [sys.executable, "-B", "-c", code],
            input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            env=subprocess_env(self.tmp, **env), cwd=self.tmp, timeout=30,
        )

    def test_pre_tool_use_fails_open_with_allow(self):
        handler = "def handler(payload):\n    raise RuntimeError('boom')\n"
        for stdin in ("", "{bad", "[]"):
            with self.subTest(stdin=stdin):
                done = self.run_code("PreToolUse", handler, stdin)
                self.assertEqual((done.returncode, done.stdout, done.stderr),
                                 (0, '{"decision":"allow"}\n', ""))

    def test_an_exception_inside_the_body_prints_no_traceback(self):
        handler = "def handler(payload):\n    raise RuntimeError('handler blew up')\n"
        done = self.run_code("SessionStart", handler, "{}")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "{}\n", ""))
        self.assertIn("RuntimeError: handler blew up", self.hook_log())
        self.assertNotIn("Traceback", done.stdout + done.stderr)

    def test_a_chatty_handler_still_prints_one_json_object(self):
        handler = ("def handler(payload):\n"
                   "    print('debug')\n"
                   "    return _common.emit('Remember this.')\n")
        done = self.run_code("SessionStart", handler, "{}")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(json.loads(done.stdout),
                         {"injectSteps": [{"userMessage": "Remember this."}]})
        self.assertEqual(done.stdout.count("\n"), 1)

    def test_the_environment_matches_the_shim(self):
        handler = ("def handler(payload):\n"
                   "    return _common.emit('|'.join([\n"
                   "        os.environ.get('CLAUDE_PLUGIN_ROOT', ''),\n"
                   "        os.environ.get('CLAUDE_PROJECT_DIR', ''),\n"
                   "        os.environ.get('AGENT_HARNESS', ''),\n"
                   "    ]))\n")

        def text_of(payload: dict, **env: str) -> str:
            done = self.run_code("SessionStart", handler, json.dumps(payload), **env)
            self.assertEqual((done.returncode, done.stderr), (0, ""))
            return json.loads(done.stdout)["injectSteps"][0]["userMessage"]

        cases = (
            ({"workspacePaths": ["/work/project"], "cwd": "/work"},
             {"PLUGIN_ROOT": "/plugin/root"}, "/plugin/root|/work/project|antigravity"),
            ({"workspacePaths": [], "cwd": "/work"},
             {"PLUGIN_ROOT": "/plugin/root"}, "/plugin/root|/work|antigravity"),
            ({"workspacePaths": ["   "], "cwd": "/work"},
             {"PLUGIN_ROOT": "/plugin/root"}, "/plugin/root|/work|antigravity"),
            ({"workspacePaths": ["/work/project"], "cwd": "/work"},
             {"PLUGIN_ROOT": ""}, str(self.tmp) + "|/work/project|antigravity"),
        )
        for payload, env, expected in cases:
            with self.subTest(payload=payload, env=env):
                self.assertEqual(text_of(payload, **env), expected)


def module_level_imports(tree: ast.AST) -> list[str]:
    """The top-level names imported where a module runs on import: anywhere
    but inside a function body."""
    names: list[str] = []

    def visit(node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            if isinstance(child, ast.Import):
                names.extend(alias.name.split(".")[0] for alias in child.names)
            elif isinstance(child, ast.ImportFrom):
                names.append("." if child.level else (child.module or "").split(".")[0])
            visit(child)

    visit(tree)
    return names


class StructureTest(unittest.TestCase):
    def test_the_shared_helpers_come_from_the_claude_module(self):
        spec = importlib.util.spec_from_file_location(
            "_antigravity_common_in_test", ANTIGRAVITY / "_common.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        claude = CLAUDE / "_common.py"
        for name in ("disabled", "state_root", "_append", "_stamp", "_log_failure",
                     "log_problems", "not_set"):
            with self.subTest(name=name):
                self.assertEqual(
                    Path(getattr(module, name).__code__.co_filename).resolve(), claude)

    def test_the_antigravity_tree_holds_the_two_adapters(self):
        self.assertEqual(sorted(p.name for p in ANTIGRAVITY.glob("*.py") if p.name != "_common.py"),
                         sorted(HOOKS))

    def test_adapters_import_only_common_and_the_stdlib_at_module_level(self):
        allowed = set(sys.stdlib_module_names) | {"__future__", "_common"}
        for script in HOOKS:
            with self.subTest(script=script):
                tree = ast.parse((ANTIGRAVITY / script).read_text(encoding="utf-8"))
                top = module_level_imports(tree)
                self.assertIn("_common", top)
                self.assertEqual([name for name in top if name not in allowed], [])
                every = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import)
                         for alias in node.names}
                self.assertIn("state", every)


class PluginWiringTest(unittest.TestCase):
    def test_the_native_manifest_matches_the_claude_one(self):
        claude = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        native = json.loads(
            (PLUGIN / ".antigravity-plugin" / "plugin.json").read_text(encoding="utf-8"))
        for key in ("name", "version", "description"):
            self.assertEqual(native.get(key), claude.get(key), key)

    def test_the_root_hooks_name_each_adapter_in_antigravity_shape(self):
        hooks = json.loads((PLUGIN / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(list(hooks), ["ai-memory"])
        plugin = hooks["ai-memory"]
        expected = {"SessionStart": "sessionstart.py", "PreInvocation": "preinvocation.py"}
        self.assertEqual(set(plugin), set(expected))
        command = re.compile(
            r"^python3 -B \./skills/ai-memory/adapters/antigravity/([a-z]+\.py)$")
        for event, script in expected.items():
            with self.subTest(event=event):
                [entry] = plugin[event]
                self.assertEqual(set(entry), {"type", "command", "timeout"})
                self.assertEqual(entry["type"], "command")
                match = command.match(entry["command"])
                self.assertIsNotNone(match, entry["command"])
                self.assertEqual(match[1], script)
                self.assertTrue((PLUGIN / "skills" / "ai-memory" / "adapters"
                                 / "antigravity" / script).is_file())
                self.assertEqual(entry["timeout"], 5)

    @unittest.skipUnless(shutil.which("agy"),
                         "agy is not on PATH; the strict plugin validation skipped")
    def test_agy_plugin_validate_strict_passes(self):
        # A multi-tool repository: agy's own docs list a root AGENTS.md and a
        # Claude hooks/hooks.json as warnings ("Warnings in multi-tool
        # repositories"), and strict fails on those. Every other warning and
        # every error still fails this test.
        allowed = {"AGENTS.md", "hooks/hooks.json"}
        done = subprocess.run(
            ["agy", "plugin", "validate", "--strict", "--json", str(PLUGIN)],
            capture_output=True, text=True, timeout=60)
        report = json.loads(done.stdout)
        self.assertEqual(report["name"], "ai-memory")
        self.assertEqual(report["components"]["hooks"], 1)
        self.assertEqual(report["components"]["skills"], 1)
        problems = [f for f in report["findings"]
                    if f["severity"] == "error"
                    or (f["severity"] == "warning" and f["file"] not in allowed)]
        self.assertEqual(problems, [], done.stdout + done.stderr)

    def test_the_readme_has_the_antigravity_install_line(self):
        readme = (PLUGIN / "README.md").read_text(encoding="utf-8")
        self.assertIn("## Antigravity", readme)
        self.assertIn("agy plugin install https://github.com/nemesis398/ai-memory", readme)

    def test_the_tool_reference_lists_antigravity_names(self):
        ref = SKILL / "references" / "antigravity-tools.md"
        self.assertTrue(ref.is_file())
        content = ref.read_text(encoding="utf-8")
        for name in ("run_command", "ask_question", "AGENTS.md"):
            with self.subTest(name=name):
                self.assertIn(name, content)

    def test_the_docs_say_subagents_get_nothing_under_antigravity(self):
        for rel in (PLUGIN / "README.md", SKILL / "references" / "antigravity-tools.md"):
            with self.subTest(path=rel.name):
                content = rel.read_text(encoding="utf-8")
                self.assertNotIn("no field that tells a subagent apart", content)
                self.assertIn("rootConversationId", content)


if __name__ == "__main__":
    unittest.main()
