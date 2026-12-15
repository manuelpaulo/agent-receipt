# 🧾 agent-receipt

**Your coding agent wasted your quota, your context and your time. Here's the receipt.**

`agent-receipt` reads your local coding-agent session logs (Claude Code JSONL,
Codex rollout JSONL, OpenCode export JSON, Antigravity transcript JSONL,
and generic JSONL with usage fields) and prints a shareable receipt showing exactly
where your quota, context and time went — even on a flat subscription, where
waste doesn't cost you dollars, it costs you usage limits, context quality
and waiting time:

- total input/output tokens (and estimated API cost, if you pay per token)
- session span, from the first to the last timestamped record (wall-clock,
  including your own reading/typing time — not pure agent waiting time)
- the most expensive turns
- 🔁 tool-call loops (same tool, same input, again and again)
- 🐘 giant tool outputs that flooded your context
- 💥 failed calls
- a waste score you can screenshot and share

Zero telemetry. No API key. No dependencies. Everything stays on your machine.

## In plain words

**The problem.** Your coding assistant works in long sessions and you never
see where the effort went. It may read the same file again and again, pull a
huge output into its memory, or fail at the same call several times — and the
session just feels slow and expensive.

**Why it matters.** Even on a flat subscription, waste is not free: it eats
your usage limits, fills the assistant's context with noise, and costs you
waiting time. If you pay per token, it also costs real money. You cannot fix
what you cannot see.

**What this repo does.** It reads the session log already saved on your
machine and prints a receipt: how many tokens were used, which turns were the
most expensive, where the assistant looped, which outputs flooded its context
and which calls failed. Everything runs locally — no account, no API key,
nothing is sent anywhere.

**Who it is for.** Anyone who uses a coding assistant (Claude Code, Codex,
OpenCode or Antigravity) and wants to know, in ten seconds, whether a session
was well spent or wasted — and to show the receipt to others.

## Try it in 10 seconds

```bash
python3 agent_receipt.py --demo
```

```text
┌──────────────────────────────────────────────────────────┐
│                    🧾  AGENT RECEIPT                     │
│                       demo session                       │
├──────────────────────────────────────────────────────────┤
│ Turns                                                  7 │
│ Input tokens                                     195,600 │
│ Output tokens                                      5,980 │
│ Total tokens                                     201,580 │
│ Est. API cost (if pay-per-token)                   $0.68 │
│ Waste score                                       18/100 │
│ Session span                                      3m 00s │
│ Models                                claude-sonnet-4 ×5 │
├──────────────────────────────────────────────────────────┤
│ MOST EXPENSIVE TURNS                                     │
│ #7 assistant Found it: the session     48,300 tok  $0.17 │
│ #4 assistant                           43,500 tok  $0.15 │
│ #6 assistant                           45,860 tok  $0.15 │
│ #5 assistant                           44,600 tok  $0.14 │
│ #2 assistant Running the test suit     19,320 tok  $0.07 │
├──────────────────────────────────────────────────────────┤
│ TOOL CALLS                                               │
│ Read                                                  ×3 │
│ Bash                                                  ×1 │
├──────────────────────────────────────────────────────────┤
│ WHERE IT BURNED                                          │
│ 🔁 Loop: Read called with the same input ×3              │
│ 🐘 Giant tool output in turn #3: 24,137 chars entered    │
│    the context                                           │
├──────────────────────────────────────────────────────────┤
│          Local only · no telemetry · no API key          │
│           github.com/manuelpaulo/agent-receipt           │
└──────────────────────────────────────────────────────────┘
```

## Use it on a real session

```bash
# Claude Code sessions live in ~/.claude/projects/<project>/<session>.jsonl
python3 agent_receipt.py ~/.claude/projects/my-project/session.jsonl

# Codex sessions live in ~/.codex/sessions/<year>/<month>/<day>/rollout-*.jsonl
python3 agent_receipt.py ~/.codex/sessions/2026/12/12/rollout-....jsonl

# OpenCode: export a session first, then read the export
opencode export <sessionID> > opencode-session.json
python3 agent_receipt.py opencode-session.json

# Google Antigravity (IDE / CLI): transcript under ~/.gemini/antigravity*/brain/
python3 agent_receipt.py ~/.gemini/antigravity/brain/<uuid>/.system_generated/logs/transcript.jsonl

# Save a Markdown receipt to share in an issue or PR
python3 agent_receipt.py session.jsonl --md receipt.md

# Machine-readable output
python3 agent_receipt.py session.jsonl --json

# Override prices (USD per 1M tokens)
python3 agent_receipt.py session.jsonl --price-input 3 --price-output 15
```

Install as a command:

```bash
pip install .
agent-receipt --demo
```

## Why?

Coding agents are amazing — and quietly wasteful. On a subscription you pay
the same either way, but one giant log dump, one loop re-reading the same
file, or one turn that balloons the context still burns your usage quota,
forces context compaction, degrades the next answers and makes you wait.
If you pay per token via API, it burns money too. `agent-receipt` makes all
of that visible in one command, with a receipt worth screenshotting.

## Supported logs

- Claude Code JSONL session logs (`message.usage`, `tool_use`, `tool_result`)
- Codex rollout JSONL (`~/.codex/sessions/.../rollout-*.jsonl`, `token_count` / `last_token_usage`, `function_call` / `function_call_output`)
- OpenCode session export JSON (`opencode export <sessionID>`, `info.tokens`, tool parts) — not the OpenCode SQLite database directly
- Google Antigravity transcript JSONL (`~/.gemini/antigravity*/brain/<uuid>/.system_generated/logs/transcript.jsonl`) — turns, tool calls, loops and giant tool outputs; the Antigravity transcript contains **no token counts and no model name**, so tokens/cost show as `n/a (not in log)`
- Any JSON/JSONL with `input_tokens`/`output_tokens` or
  `prompt_tokens`/`completion_tokens`

API cost figures are estimates from public list prices, for pay-per-token users; override them with
`--price-input` / `--price-output` for your plan.


## License

MIT
