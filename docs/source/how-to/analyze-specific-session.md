# Analyze a Specific Session

Use this when you know the path to a session's debug-log directory or its UUID,
and `latest` would pick the wrong session.

## By name regex across all sessions

When you want to analyze several related sessions at once, use `analyze --name`
with a case-insensitive regex. This is more efficient than running `find` or
`list` and then analyzing each session separately.

```bash
# Analyze all sessions whose title matches a PRD or feature
copilot-session-usage analyze --name "feature-x" --format table

# Aggregate them into a single summary
copilot-session-usage analyze --name "feature-x" --aggregate --format table

# Cost-efficiency summary for each matching session
copilot-session-usage analyze --name "feature-x" --summary --format table
```

Add `--since` and `--until` to narrow the date range, or `--workspace` to
restrict to one workspace folder.

## By debug-log path

Each session is a directory inside VS Code's `workspaceStorage`:

```bash
copilot-session-usage analyze \
  "/path/to/workspaceStorage/<hash>/GitHub.copilot-chat/debug-logs/<session-uuid>"
```

The path always ends in a UUID directory. Use `list` to find the right one if
you're unsure.

## By UUID

If you have a session ID from a previous `list` or `find` run:

```bash
copilot-session-usage id 3a91c012-1b4e-4c8a-9f72-ab12cd34ef56
```

The tool searches all workspaceStorage roots automatically.

## By title substring

```bash
copilot-session-usage find "CI pipeline"
```

Matching is case-insensitive substring search. If multiple sessions match,
the tool lists them and exits without analyzing — then use `id` to pick one.

You can also filter `list` and `analyze` by title substring with `--title`:

```bash
# List only sessions whose title contains "get-session-costs"
copilot-session-usage list --title "get-session-costs"

# Analyze the most recent matching session
copilot-session-usage analyze --title "grill-me" --latest --format table
```

## Copilot CLI/App session

Copilot CLI, the Copilot App, and the VS Code Copilot agent host store
sessions as event logs under `~/.copilot/session-state/<session-uuid>/`.
They are discovered automatically by default (`--agent all`), or you can
narrow explicitly with `--agent cli`:

```bash
# Analyze by UUID
copilot-session-usage --agent cli id <session-uuid> --format table

# Use a non-default session root
copilot-session-usage --agent cli \
  --session-root /path/to/session-state \
  latest --format table
```

For an exported or relocated session, pass either the session directory or its
`events.jsonl` file directly:

```bash
copilot-session-usage --agent cli analyze /path/to/session/events.jsonl
```

The source must contain recognizable Copilot CLI event records and a canonical
session UUID. Pricing is loaded offline (user cache or bundled catalog) for
every provider; analysis never refreshes it over the network. Active or
interrupted sessions are analyzed from their per-call usage records; snapshot
counters only feed the `reconciliation` diagnostic.

To opt into a combined report across both providers, use `--agent all` with
discovery commands such as `list`, `latest`, `batch`, or `analyze --name`.
Missing provider roots are ignored, including when both roots are absent.
Path-based analysis requires choosing one provider.

## Skill-aware analysis

When a session invokes a skill (for example `/compendium-generic get-session-costs`),
you can group VS Code request tokens, costs, and tool calls under that skill.

:::{note}
Skill token and cost attribution is limited to the latest explicit slash-command
invocation. It assigns the whole request context, not just the skill text or usage
caused by that skill. Automatically loaded skills, overlapping skills, and later
unrelated work cannot be reliably separated; requests before any invocation are
grouped under `unknown`. CLI/App per-skill tokens and costs remain unavailable.
See [Skill attribution](../explanation/how-cost-estimation-works.md#skill-attribution).
:::

```bash
# Per-skill cost breakdown for a session
copilot-session-usage id 3a91c012-1b4e-4c8a-9f72-ab12cd34ef56 --skill-breakdown

# Per-skill/per-subagent tool-call counts
copilot-session-usage id 3a91c012-1b4e-4c8a-9f72-ab12cd34ef56 --tool-breakdown

# Concise cost for a single skill
copilot-session-usage id 3a91c012-1b4e-4c8a-9f72-ab12cd34ef56 \
  --skill "/compendium-generic get-session-costs" \
  --format json --minimal
```

`--minimal` is an alias for `--detail minimal`; both forms return the stable
single-skill fields without the full session breakdown.

## List skills across sessions

```bash
# Skills used in the last 7 days, with aggregated cost
copilot-session-usage skills --last 7d --format table
```

## Locating workspaceStorage manually

| Platform | Default path |
|----------|-------------|
| macOS | `~/Library/Application Support/Code/User/workspaceStorage/` |
| Linux | `~/.config/Code/User/workspaceStorage/` |
| Windows | `%APPDATA%\Code\User\workspaceStorage\` |

Each subdirectory under `workspaceStorage/` corresponds to one VS Code workspace.
Inside it, `GitHub.copilot-chat/debug-logs/` contains one directory per session.
