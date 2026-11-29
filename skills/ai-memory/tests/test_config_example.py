"""config.example.json, checked against the README and the skill's renderer.

What it pins: every key path in the example has a row in the README key
table, and `skill_values.py render` run on the example exits 0 and prints
no Stop or Step line, so the example sets every key the skill reads.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "config.example.json"
README = ROOT / "README.md"
SCRIPT = ROOT / "skills" / "ai-memory" / "scripts" / "skill_values.py"


def key_paths(node, prefix=""):
    """Dotted paths of the example; objects are descended, anything else is a leaf."""
    if isinstance(node, dict) and node:
        for key, value in node.items():
            yield from key_paths(value, f"{prefix}.{key}" if prefix else key)
    else:
        yield prefix


def readme_keys():
    keys = set()
    for line in README.read_text(encoding="utf-8").splitlines():
        if line.startswith("| `"):
            keys.add(line.split("`")[1])
    return keys


class ExampleKeys(unittest.TestCase):
    def test_every_example_key_has_a_readme_row(self):
        keys = readme_keys()
        example = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        for path in key_paths(example):
            with self.subTest(key=path):
                self.assertTrue(
                    any(path == k or path.startswith(k + ".") for k in keys),
                    f"no README key-table row for {path}",
                )

    def test_example_renders_without_a_stop(self):
        env = dict(os.environ, AI_MEMORY_CONFIG=str(EXAMPLE))
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "render"],
            env=env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        for line in result.stdout.splitlines():
            self.assertFalse(line.startswith("**Stop.**"), line)
            self.assertFalse(line.startswith("**Step"), line)


if __name__ == "__main__":
    unittest.main()
