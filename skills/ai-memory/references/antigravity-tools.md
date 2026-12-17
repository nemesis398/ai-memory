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

- `CLAUDE_CODE_SESSION_ID`: Antigravity sets no such variable. Under `agy`
  the session id for the provenance line is `$ANTIGRAVITY_CONVERSATION_ID`;
  read it with `echo` in `run_command`, and leave it off rather than write a
  placeholder only when it is empty.
- `${CLAUDE_SKILL_DIR}`: Claude Code expands it in the skill's `!` line and in
  its commands. Antigravity expands nothing in a skill and its shell has no
  such variable (agy 1.5.32), so put the absolute path of this skill's
  directory in its place: the scripts are in its `scripts/`. Run `python3 -B`
  on `skill_values.py`, `lint.py` and `sweep.py` there with `run_command`.
- Memory hooks: `SessionStart` and `PreInvocation` with `invocationNum` 0 run
  the Antigravity adapters in `skills/ai-memory/adapters/antigravity/`.
  Antigravity has no event for `PostToolUseFailure` in practice, so the
  symptom hook does not run there.
- Subagents: the memory adapters inject nothing when a hook's `conversationId`
  differs from its `rootConversationId`, as in Claude Code. The two are equal
  in a main session (seen live); that they differ in a subagent is not yet
  captured.
