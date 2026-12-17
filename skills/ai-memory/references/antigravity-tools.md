# Antigravity tool names in this skill

The skill text is shared by Claude Code and Antigravity (`agy`), and some of
the names it uses are Claude Code's. Read them as follows:

| Claude Code | Antigravity |
| --- | --- |
| `Bash` tool | `run_command` |
| `Read`, `Write`, `Edit` | `read_file`, `write_file`, `edit_file` |
| the question dialog (`AskUserQuestion`) | `ask_question` |
| a subagent | `invoke_subagent` |
| headless `--print` | `agy -p` |
| `CLAUDE.md` | `AGENTS.md` where the repository has one, else `CLAUDE.md` |

- `CLAUDE_CODE_SESSION_ID`: Antigravity sets no such variable. Leave the
  session id off the note's provenance line and keep the date, rather than
  write a placeholder.
- `${CLAUDE_SKILL_DIR}`: Claude Code expands it in the skill's `!` line and in
  its commands. In Antigravity, if it is not expanded, the scripts are at
  `skills/ai-memory/scripts/` under the plugin root; run `python3 -B` on
  `skill_values.py`, `lint.py` and `sweep.py` there with `run_command`.
- Memory hooks: `SessionStart` and `PreInvocation` with `invocationNum` 0 run
  the Antigravity adapters in `skills/ai-memory/adapters/antigravity/`.
  Antigravity has no event for `PostToolUseFailure` in practice, so the
  symptom hook does not run there.
- Subagents: the adapter contract has no field that tells a subagent apart
  yet (see galdr's `docs/antigravity-adapters.md`), so the rule that subagents
  get nothing applies to Claude Code only for now.
