# 🧾 agent-receipt

**Your coding agent spent your money. Here's the receipt.**

`agent-receipt` reads your local coding-agent session logs (Claude Code, Codex,
OpenCode and generic JSONL) and prints a shareable receipt showing exactly
where the tokens went:

- total input/output tokens and estimated cost
- the most expensive turns
- 🔁 tool-call loops (same tool, same input, again and again)
- 🐘 giant tool outputs that flooded your context
- 💥 failed calls
- a waste score you can screenshot and share

Zero telemetry. No API key. No dependencies. Everything stays on your machine.

## Try it in 10 seconds

```bash
python3 agent_receipt.py --demo
```

```text
┌──────────────────────────────────────────────────────────┐
│                      🧾  AGENT RECEIPT                    │
│                       demo session                       │
├──────────────────────────────────────────────────────────┤
│ Turns                                           7        │
│ Input tokens                                195,600      │
│ Output tokens                                 5,980      │
│ Estimated cost                                $0.68      │
│ Waste score                                   18/100     │
├──────────────────────────────────────────────────────────┤
│ MOST EXPENSIVE TURNS                                     │
│ #7 assistant Found it: the session cookie was  48,300 tok │
│ ...                                                      │
│ WHERE IT BURNED                                          │
│ 🔁 Loop: Read called with the same input ×3              │
│ 🐘 Giant tool output in turn #3: 24,137 chars            │
└──────────────────────────────────────────────────────────┘
```

## Use it on a real session

```bash
# Claude Code sessions live in ~/.claude/projects/<project>/<session>.jsonl
python3 agent_receipt.py ~/.claude/projects/my-project/session.jsonl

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

Coding agents are amazing — and quietly expensive. One giant log dump, one
loop re-reading the same file, one turn that balloons the context, and your
budget is gone before you notice. `agent-receipt` makes that visible in one
command, with a receipt worth screenshotting.

## Supported logs

- Claude Code JSONL session logs (`message.usage`, `tool_use`, `tool_result`)
- Codex / OpenCode style JSONL (generic `usage`, tool calls and outputs)
- Any JSON/JSONL with `input_tokens`/`output_tokens` or
  `prompt_tokens`/`completion_tokens`

Cost figures are estimates from public list prices; override them with
`--price-input` / `--price-output` for your plan.

## Topics

`ai-agent` · `claude-code` · `codex` · `llm` · `token-usage` ·
`developer-tools` · `cli` · `cost-optimization`

## License

MIT
