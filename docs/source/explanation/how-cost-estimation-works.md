# How Cost Estimation Works

`copilot-session-usage` estimates session costs from local VS Code Copilot
debug logs (`--agent vscode`) and local Copilot CLI/Copilot App session logs
(`--agent cli`), combined by default under `--agent all`. This page explains
each step for both.

Both providers feed **one per-call pipeline**: each provider turns its logs
into a list of normalized call records (one per billed LLM call), and every
total, model row, subagent row, skill row and initiator row is a sum of those
records. The records are exported as-is by the `calls` command (JSONL) and
`list_calls`/`iter_calls` in the Python API. JSON reports (`span`, `batch`,
single-session analysis) carry `"schema_version": 2`.

(dont-recompute-costs)=
## Don't recompute costs yourself

The tool is the reference calculation. Scripts that re-derive costs from token
counts usually get one of these wrong, so use `span`, `calls` and the
`reconciliation` block instead:

- **`input_tokens` already includes cache reads *and* cache writes.**
  `cached_tokens` (cache read) and `cache_write_tokens` are subsets of it.
  `uncached_input_tokens = input_tokens − cached_tokens − cache_write_tokens`.
  Adding `cached_tokens` to `input_tokens` double-counts, which is why the old
  `total_tokens` field was removed.
- **Cache writes are billed at a premium** over the base input rate, and cache
  reads at a discount. A single "input" and "cached" rate misprices Anthropic
  and GPT-5.6+ models.
- **VS Code does not log a cache-write count.** `cache_write_tokens` is `null`
  there, and `uncached_input_tokens` is `input_tokens − cached_tokens`.
- **CLI compactions are separate events** (`session.compaction_complete`), not
  `session.usage_record` entries. They are real billed calls and are included
  as records with `kind: "compaction"`; `total.compaction` reports their
  `calls` and `estimated_usd`.
- **CLI shutdown/checkpoint snapshots are incomplete.** They can omit
  compactions and anything after the last shutdown. They are used only for the
  `snapshot_usd`/`snapshot_delta_usd` reconciliation diagnostic, never for
  totals.
- **Utility models are free** on the VS Code path (GPT-4o, GPT-4.1, GPT-5.4
  nano) and are excluded from every total.
- **The long-context tier is chosen per call** from that call's own input
  size, never from a session or average size.
- Billed nanoAIU is used whenever the log has it (`cost_source: "billed"`); the
  price table is only a fallback (`"estimated"`). A `mixed` source means both
  occurred.

Every session, batch summary and span carries a `reconciliation` block:
`billed_usd` (sum of billed nanoAIU), `estimated_from_tokens_usd` (the price
table applied to the same calls, cache-write aware), `delta_pct`,
`calls_without_billing`, `auto_calls` and `calls_not_estimated`. For CLI it also
has `snapshot_usd` and `snapshot_delta_usd`. A small `delta_pct` shows the token
formula is sound; the billed figure remains the one reported as `estimated_usd`.

`delta_pct` is a diagnostic, not an accuracy guarantee. It can drift when
billing applies a discount the log does not mark, or when the price table is
missing a model. Known causes are handled as follows:

- **Billed discounts (Auto model selection).** Copilot CLI and Copilot App
  billing records carry the per-token rates actually charged
  (`copilotUsage.tokenDetails`). When the billed input rate is below the table
  rate (by more than 1 %), the token estimate is reduced by the same ratio.
  No discount rate is hardcoded: a promotion such as the Auto model discount
  (30 % in December 2026) is applied while it lasts, and estimates return to
  the table rate when it ends, without a package update. Such calls count as
  Auto in `auto_calls`, as do calls explicitly marked `isAuto` (marked calls
  without billed rates keep the table estimate). On local logs from December
  2026 this brought `delta_pct` from about +12 % to +0.2 %. Because the input
  rate comes from billing, `delta_pct` then mainly checks token counts and the
  output and cache rates.
- **One-hour cache writes.** When `tokenDetails` reports `cache_write_1h`
  tokens, they are priced at twice the input rate; the remaining cache writes
  use the table's `cache_write` rate.
- **BYOK and custom endpoints.** A call billed at zero nanoAIU that is marked
  `isByok`, or whose model is absent from the price table, is billed outside
  Copilot. It is not estimated, is excluded from the reconciliation and from
  `fallback_pricing_models`, and is counted in `calls_not_estimated`.

---

## Where the logs live

VS Code stores one directory per workspace under `workspaceStorage`. Inside
each workspace directory, the Copilot extension writes debug logs:

```
workspaceStorage/
└── <workspace-hash>/
    └── GitHub.copilot-chat/
        └── debug-logs/
            └── <session-uuid>/
                ├── *.jsonl      ← token events
                └── ...
```

Default locations by platform:

| Platform | Path |
|----------|------|
| macOS | `~/Library/Application Support/Code/User/workspaceStorage/` |
| Linux | `~/.config/Code/User/workspaceStorage/` |
| Windows | `%APPDATA%\Code\User\workspaceStorage\` |
| WSL2 (remote) | `~/.vscode-server/data/User/workspaceStorage/` |

The tool also checks `Code - Insiders` variants automatically.

---

## How sessions are discovered

The tool reads the session title from VS Code's SQLite workspace database
(`state.vscdb`). Sessions are sorted by the last-modified time of their
debug-log directory, most recent first.

The `list` command reads only metadata (no JSONL parsing). The `analyze`,
`id`, and `batch` commands parse the full JSONL files.

---

## Parsing JSONL logs

Each `.jsonl` file contains one JSON object per line. The tool extracts
token-count events emitted by the Copilot extension for each LLM call:

- `input_tokens` — tokens sent to the model
- `output_tokens` — tokens generated by the model
- `cached_tokens` — input tokens served from the provider's prompt cache
- `model` — the model name as reported by the provider

A single session may call multiple models (e.g., Claude Sonnet for the main
request and Claude Haiku for a subagent). Each request is priced separately,
then its tokens and cost are aggregated by model, subagent, and active skill.
Requests that failed (`attrs.error`) carry no token fields and are not counted
as LLM calls. Requests whose debug name starts with
`summarizeConversationHistory` are flagged `kind: "compaction"`.

Every token field is explicit: `input_tokens` (includes cache), `cached_tokens`,
`cache_write_tokens` (`null` for VS Code), `uncached_input_tokens`,
`output_tokens`, plus `llm_calls`, `estimated_usd` and `cost_source`.
Per-session `cache_ratio` is token-weighted (`cached / input`).

### Time windows

`--since`, `--until` and `--last` select **calls by their own timestamp**, not
sessions by creation date. A session is included when at least one of its calls
falls in the window, and its totals then reflect only the in-window calls;
sessions with no in-window call are dropped. Discovery may skip files not
modified since `--since` because they cannot hold later calls.

### Utility models

GitHub Copilot may log background requests made by utility models such as GPT-4o
mini, GPT-4o, GPT-4.1, and GPT-5.4 nano. GitHub documents that these models do
not consume premium request units or usage-based billing tokens. They are
therefore excluded from token totals, cost estimates, model and skill
breakdowns, subagent summaries, and commit-usage trailers even when their
requests appear in the local debug logs. See GitHub's
[utility-model documentation](https://docs.github.com/en/copilot/concepts/models/utility-models)
for the current list.

---

## Cost calculation

The VS Code debug log reports `inputTokens` as the **total** prompt sent
(cached + non-cached combined). `cachedTokens` is the subset served from
the provider's cache. The non-cached portion is `inputTokens − cachedTokens`.

An `llm_request` event can also carry `copilotUsageNanoAiu` — VS Code's own
cost for that call in nano-AI Credits (nanoAIU). Recent logs expose it for
Copilot-plan models (Claude, GPT, and others), but it can be missing.
Absence alone does not establish a zero bill or identify an external provider.

When `copilotUsageNanoAiu` is present, including zero, the tool uses it directly:

```
cost_usd = copilotUsageNanoAiu / 100_000_000_000   (1 nanoAIU = 1e-11 USD)
```

For individual requests without `copilotUsageNanoAiu`, the tool falls back to
token-based computation. An unknown model uses the generic fallback rate and is
listed in `fallback_pricing_models`; it is not automatically treated as free:

```
cost_usd = (
    (inputTokens - cachedTokens) × rate.input          # fresh tokens
  +  cachedTokens                × rate.cached_input   # cache-read tokens
  +  outputTokens                × rate.output
) / 1_000_000
```

plus the cache-write premium approximation when the rate card defines one,
including Anthropic and GPT-5.6 and later models. Fallback tiers are selected
from each request's input tokens, not a model's accumulated session tokens.
Billed and estimated requests can coexist without either being dropped
(`cost_source` is then `mixed`).

On 2026-10-07, an audit of 34 fully billed local sessions matched the sum of
VS Code's billed nano-credit telemetry at the output's four-decimal USD precision.
The inspected VS Code 1.140.0 debug-summary implementation sums this same field.
The audit included GPT and Claude requests; it did not verify every model against
an invoice. Exact parity requires complete billing telemetry. Token-only cache
estimates cannot guarantee it. Breakdowns round to six decimals, so their sums
can differ slightly from the four-decimal session total.

---

## Subagent attribution

`runSubagent` calls appear in the JSONL as a distinct event type. The tool
tracks them separately so `--detail full` can show which fraction of tokens
was consumed by subagents vs. the main conversation.

Subagent names are extracted from the JSONL filename
(`runSubagent-<Name>-functions.runSubagent:<id>.jsonl`) and from
`child_session_ref` events in `main.jsonl`.

(skill-attribution)=
## Skill attribution

Skills are detected from four sources in the debug logs:

- `user_message` events containing slash commands such as `/skill-name` or
  `/namespace skill-name`.
- `discovery` events of type `Skill Discovery` that list loaded skills.
- `generic` events named `Custom Instructions` that enumerate on-demand skills.
- `system_prompt_*.json` skill blocks and `tools_*.json` skill definitions.

Each `llm_request` and `tool_call` is attributed to the most recently invoked
skill at that timestamp. The result is included in the session report under the
`skills` key and can be surfaced with `--skill-breakdown`, `--tool-breakdown`,
or `--skill <name>`.

System-prompt and tool artifacts establish detected or available skills only;
timestamped slash-command user messages establish the active-skill timeline.
Session metadata discovery uses a local workspace-hash index keyed by the
`state.vscdb` mtime. The cache contains metadata such as titles and log paths,
not raw debug logs or user message content.

Skill costs preserve the same billed request amounts as the other breakdowns,
but **skill token and cost attribution is limited**. Each request's full token
counts and cost are assigned to the latest slash-command skill until another
invocation occurs. These tokens include conversation history, instructions, and
tool results, not just the skill's own text or incremental token consumption.

Detection does not establish attribution: discovery events identify skills but
do not independently assign request usage to them. Automatically loaded or read
skills and overlapping skill use cannot be separated. Unrelated work after a
skill invocation can remain attributed to that skill, while requests before any
invocation belong to `unknown`. Exact billed request costs do not make the skill
assignment causal or exact. CLI/App calls are attributed to the active skill of
their own agent (`skill.invoked` events are per `agentId`) at the call timestamp,
so the CLI provider also has a costed `skills.breakdown`, with the same
limitations.

---

## Copilot CLI / Copilot App provider (`--agent cli`)

Everything above this section describes the `vscode` provider. The `cli`
provider reads a different local log format, but reuses the same pricing,
cache, and long-context logic described below.

### Where the logs live

Copilot CLI and the Copilot App store one directory per session under
`~/.copilot/session-state/<session-uuid>/` (override the root with
`--session-root`):

```
session-state/
└── <session-uuid>/
    ├── events.jsonl      ← structured event log (primary evidence)
    └── workspace.yaml    ← optional sidecar: title, cwd, git branch, timestamps
```

An explicit session directory, or a relocated/exported `events.jsonl` file, can
also be analyzed directly without discovery — useful for sharing a single
session's logs without exposing the rest of the session-state tree.

### How sessions are discovered

A session directory is valid when its name is a session UUID and it contains
`events.jsonl`. `workspace.yaml` is optional sidecar metadata (title, working
directory, git branch, creation/update timestamps); its absence does not make
a session invalid, it only means that metadata is unavailable.

An explicit path (a relocated directory or a bare `events.jsonl` file) is
analyzed only when its evidence is recognizable and its identity is
verifiable: the file must contain at least one recognized event record (a
JSON object with a `type` field), and a canonical session UUID must be
determinable — from the session directory's name, or otherwise from a
`session.start` event's `sessionId`. A source that fails either check is
rejected with an actionable error rather than being silently analyzed with an
identity fabricated from the file name, or as an empty/zero-evidence session.

### Parsing `events.jsonl`

Each line is one JSON event with a `type`, a `data` payload, and a
`timestamp`. The events used for cost analysis:

- `session.start` / `session.resume` — session UUID, selected model, working
  directory, and start time.
- `skill.invoked` — skill name and invocation time, used to attribute
  subsequent tool calls to the active skill.
- `tool.execution_start` / `tool.execution_complete` — per-tool-call counts.
- `session.usage_record` — **one per LLM call**: model, `inputTokens` (includes
  cache reads and writes), `cacheReadTokens`, `cacheWriteTokens`,
  `outputTokens`, `initiator` (`user`/`agent`/`sub-agent`), `agentId` (null for
  the main agent), `copilotUsage.totalNanoAiu` (billed cost) and
  `accounting.usageId`, which is used to de-duplicate records.
- `session.compaction_complete` — a compaction LLM call that is **not** in
  `session.usage_record`: `compactionTokensUsed` (tokens and nanoAIU) with the
  model in `behaviorModelId`. Included as `kind: "compaction"`.
- `session.shutdown` / `session.usage_checkpoint` — cumulative accounting
  snapshots. They are incomplete (compactions can be omitted, and the tail of a
  session after the last shutdown is missing), so they are used **only** for the
  reconciliation diagnostic, never for totals.

Records are authoritative. A diagnostic is added when the last snapshot total
exceeds the records total by more than $0.005 (`reconciliation.snapshot_usd`,
`snapshot_delta_usd`). Because totals come from records, a session that never
shut down (active or interrupted), or whose records continue after the last
shutdown, is fully analyzed.

Known event types that never carry billing (assistant messages, hooks,
permissions, `model.*` debug events, UI and session-state events) are ignored
silently. Event types this parser does not recognize, and schema versions other
than the currently validated one, are skipped rather than treated as fatal — the
session is still analyzed from the events it does understand, and a note is
added to `diagnostics` explaining what was skipped.

### Cost calculation

Copilot CLI's billed figures are used first, mirroring the VS Code
provider's use of `copilotUsageNanoAiu` (1 nanoAIU = 1e-11 USD). Each call is
costed on its own:

- A call with `copilotUsage.totalNanoAiu` is **billed** (`cost_source:
  "billed"`); otherwise it is priced from the table (`"estimated"`), using the
  reported cache-write count: `inputTokens` includes cache reads and cache
  writes, so fresh input is `inputTokens - cacheReadTokens - cacheWriteTokens`,
  and only `cacheWriteTokens` are charged at the cache-write rate (1-hour cache
  writes from `tokenDetails` at twice the input rate). The pricing tier is
  chosen from that call's own input size. Calls marked `isAuto` receive the
  Auto discount; zero-billed BYOK or custom-endpoint calls are not estimated.
- `total.estimated_usd` is the sum of all call costs (requests and
  compactions); `model_breakdown` row USD sums exactly to it.
- `subagents` rows are built from the calls' `agentId` (name from
  `subagent.started`; `main` for a null `agentId`): name, model, tokens,
  `llm_calls`, `estimated_usd`.
- `initiator_breakdown` groups calls by initiator (`user`, `agent`,
  `sub-agent`, `compaction`).
- `reconciliation` compares billed USD with the price table applied to the same
  calls, and the last cumulative snapshot with the records total.

A local investigation on 2026-10-07 found that billed totals and breakdowns
reconciled across 101 CLI/App sessions. Pricing tokens with the reported
cache-write count at the base tier reproduced per-model billed amounts for
89 of 96 model entries. These are dated observations, not guarantees for future
sessions; see the [recorded finding](https://github.com/gsemet/copilot-session-usage/blob/5142026b2ec4c46432c4ff037ebea37030f3b56f/knowledge/findings/2026.10.07-17.30-cli-billed-nanoaiu-and-cache-write.md).

### When usage is unavailable

If a session has neither `session.usage_record` events nor compaction usage,
its totals are unavailable:

- Token totals, the model breakdown and the skill cost breakdown are
  `null`/missing, **never** a fabricated zero.
- `diagnostics` explains what is unavailable and why.
- Batch/aggregate operations exclude such sessions from their sums (rather
  than counting them as zero) and report how many were excluded via
  `sessions_with_unavailable_cost`.

A session that is merely active or interrupted (no `session.shutdown`) is **not**
unavailable: its records are summed like any other.

### Skill and tool attribution

Skills are detected from `skill.invoked` events (no slash-command guessing).
Tool calls are attributed to the most recently invoked skill at that
timestamp, the same way the VS Code provider attributes LLM calls. Attribution
is scoped per `agentId` (see "Subagent attribution" below), so a subagent's
skill invocations never bleed into the main session's tool attribution, or
vice versa, when their events interleave in the log. Per-skill **cost** is
attributed per call: each record carries the active skill of its own agent at
the call timestamp, so `skills.breakdown` and `--skill-breakdown` report tokens
and USD for `cli` sessions too (calls before any invocation belong to
`unknown`).

### Subagent attribution

`subagent.started` and `subagent.completed` events, plus each event's
top-level `agentId` field, are the evidence this provider currently parses for
subagent activity. Other subagent event types are retained as unknown-event
diagnostics. `agentId` is present on `tool.execution_start`/
`tool.execution_complete`/`skill.invoked` events that happened inside a
subagent's own execution, and absent for the top-level session. This is used
to:

- attribute `--tool-breakdown` rows to the subagent's display name (falling
  back to the raw `agentId` if its `subagent.started` event wasn't captured),
  instead of collapsing every tool call into `main`;
- name the `subagents` cost rows (each call's `agentId` is mapped to the
  display name from `subagent.started`).

The `subagents` block has one row for `main` and one per subagent, each with
the explicit token fields, `llm_calls`, `estimated_usd` and `cost_source`,
all summed from that agent's calls.

### Provider-native counters

`provider_usage` carries `total_premium_requests` (the sum of
`session.usage_record` premium-request multipliers), `total_nano_aiu`,
`shutdown_type`, `resume_count`, and `code_changes`. These are informational;
they are never used for the cost totals and there is no
`provider_usage.subagents` block.

---

## Accuracy

For Copilot-plan models (Claude, GPT, etc.), the tool reads
`copilotUsageNanoAiu` — VS Code's own per-call cost field — directly from the
JSONL, so the session total matches the VS Code AIC panel at **0% error**.

For models billed outside the Copilot plan (BYOK or custom endpoints), the
Copilot CLI and App record a zero billed cost; the tool keeps that zero and
reports these calls as not estimated in the reconciliation. VS Code logs carry
no billed cost for them, so unknown models fall back to the generic default
rate and are listed in `fallback_pricing_models`. Add them to
`custom-models-pricing.yml` (for example at `$0.00`) to price them explicitly.

### Why the LLM-call count differs by 1 from the panel

The VS Code Agent Debug panel excludes the `title-*.jsonl` file (background
title-generation calls). `copilot-session-usage` counts them because they
consume real tokens. A session with one title-generation call will show one
more LLM call and the corresponding (small) token counts compared to the panel.

### Why token counts can differ between tool and panel

Token counts in the tool include `title-*.jsonl`; the VS Code panel does not.
For session `438d24a8`, the delta is exactly one Kimi call: +441 input, +1,245
output.

### Pricing table updates

The bundled pricing table (`data/models-and-pricing.yml`) is updated with each
release. The table is a **fallback only**: it is never consulted for a call that
has billed nanoAIU. Analysis commands load pricing offline (user cache if
present, else the bundled table) and never touch the network; run
`copilot-session-usage pricing refresh` (or `just refresh-pricing`) to pull the
latest rates. Stale rates only affect the token-based fallback path and the
`reconciliation.estimated_from_tokens_usd` check; billed costs are unaffected.
