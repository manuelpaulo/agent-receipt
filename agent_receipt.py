#!/usr/bin/env python3
"""
agent-receipt — see where your coding agent wasted your quota, context and time.

Reads local coding-agent session logs (Claude Code JSONL, Codex rollout
JSONL, OpenCode export JSON, Antigravity transcript JSONL, plus generic
JSON/JSONL with usage fields) and prints a shareable receipt:
total tokens, estimated cost, most expensive turns, tool-call loops,
giant tool outputs entering the context, and failed calls.

Zero telemetry. No API key. No dependencies. Local only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import unicodedata
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

__version__ = "0.1.0"

# Rough public list prices, USD per 1M tokens (input, output).
# Estimates only — override with --price-input / --price-output.
MODEL_PRICES: list[tuple[str, float, float]] = [
    ("claude-opus", 15.0, 75.0),
    ("claude-sonnet", 3.0, 15.0),
    ("claude-haiku", 0.8, 4.0),
    ("claude", 3.0, 15.0),
    ("gpt-5", 1.25, 10.0),
    ("gpt-4o-mini", 0.15, 0.60),
    ("gpt-4o", 2.50, 10.0),
    ("gpt-4", 30.0, 60.0),
    ("o1", 15.0, 60.0),
    ("o3", 2.0, 8.0),
    ("gemini", 1.25, 10.0),
    ("deepseek", 0.27, 1.10),
]
DEFAULT_PRICE = (3.0, 15.0)


def price_for(model: str | None) -> tuple[float, float]:
    if model:
        m = model.lower()
        for needle, pin, pout in MODEL_PRICES:
            if needle in m:
                return pin, pout
    return DEFAULT_PRICE


@dataclass
class Turn:
    index: int
    timestamp: str = ""
    role: str = ""
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    text_chars: int = 0
    tools: list[str] = field(default_factory=list)
    tool_signatures: list[str] = field(default_factory=list)
    tool_output_chars: int = 0
    errors: int = 0
    preview: str = ""

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def cost(self, price_in: float | None = None, price_out: float | None = None) -> float:
        pin, pout = price_for(self.model)
        if price_in is not None:
            pin = price_in
        if price_out is not None:
            pout = price_out
        # Cache reads are usually ~10% of input price; writes ~125%.
        return (
            self.input_tokens * pin
            + self.cache_read_tokens * pin * 0.1
            + self.cache_write_tokens * pin * 1.25
            + self.output_tokens * pout
        ) / 1_000_000


def _as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                if isinstance(item.get("text"), str):
                    parts.append(item["text"])
                elif isinstance(item.get("content"), (str, list)):
                    parts.append(_text_of(item["content"]))
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)
    if isinstance(content, dict):
        return _text_of(content.get("text") or content.get("content") or "")
    return ""


def _walk(obj: Any) -> Iterable[dict]:
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from _walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v)


def parse_record(index: int, record: dict) -> Turn:
    turn = Turn(index=index)
    turn.timestamp = str(record.get("timestamp") or record.get("created_at") or record.get("ts") or record.get("time") or "")
    message = record.get("message") if isinstance(record.get("message"), dict) else {}
    payload = record.get("payload") if isinstance(record.get("payload"), dict) else {}
    # OpenCode export: {"info": {role, modelID, tokens{...}}, "parts": [...]}
    info = record.get("info") if isinstance(record.get("info"), dict) else {}
    turn.role = str(message.get("role") or payload.get("role") or info.get("role") or record.get("role") or "")
    if not turn.role:
        # Antigravity transcript: source USER_EXPLICIT / MODEL / SYSTEM
        turn.role = {"USER_EXPLICIT": "user", "MODEL": "assistant"}.get(str(record.get("source") or ""), str(record.get("type") or ""))
    turn.model = str(message.get("model") or payload.get("model") or info.get("modelID") or record.get("model") or record.get("modelID") or "")

    usage = {}
    for node in _walk(record):
        # Codex rollout logs: event_msg/token_count with last_token_usage
        # (per-turn; total_token_usage is cumulative, so never sum that).
        u = node.get("last_token_usage")
        if isinstance(u, dict) and any(k in u for k in ("input_tokens", "output_tokens")):
            usage = u
            break
        u = node.get("usage")
        if isinstance(u, dict) and any(k in u for k in ("input_tokens", "output_tokens", "prompt_tokens", "completion_tokens")):
            usage = u
            break
        # OpenCode: tokens {input, output, reasoning, cache{read, write}}
        u = node.get("tokens")
        if isinstance(u, dict) and any(k in u for k in ("input", "output")):
            usage = u
            break
    turn.input_tokens = _as_int(usage.get("input_tokens") or usage.get("prompt_tokens") or usage.get("input"))
    turn.output_tokens = _as_int(usage.get("output_tokens") or usage.get("completion_tokens") or usage.get("output"))
    cache = usage.get("cache") if isinstance(usage.get("cache"), dict) else {}
    turn.cache_read_tokens = _as_int(usage.get("cache_read_input_tokens") or usage.get("cache_read_tokens") or usage.get("cached_input_tokens") or cache.get("read"))
    turn.cache_write_tokens = _as_int(usage.get("cache_creation_input_tokens") or usage.get("cache_write_tokens") or cache.get("write"))

    content = message.get("content", payload.get("content", record.get("content", "")))
    text = _text_of(content)
    if not text and isinstance(record.get("parts"), list):
        text = "\n".join(str(part.get("text") or "") for part in record["parts"] if isinstance(part, dict) and part.get("type") == "text")
    if "<USER_REQUEST>" in text and "</USER_REQUEST>" in text:
        text = text.split("<USER_REQUEST>", 1)[1].split("</USER_REQUEST>", 1)[0].strip()
    turn.text_chars = len(text)
    turn.preview = " ".join(text.split())[:90]
    # Antigravity tool-result entries (SEARCH_WEB, RUN_COMMAND, VIEW_FILE, ...):
    # MODEL entries that are neither planner responses nor user input.
    if record.get("source") == "MODEL" and record.get("type") not in ("PLANNER_RESPONSE", "USER_INPUT") and text:
        turn.tool_output_chars += len(text)

    # Antigravity: PLANNER_RESPONSE entries carry tool_calls [{name, args}]
    if isinstance(record.get("tool_calls"), list):
        for call in record["tool_calls"]:
            if isinstance(call, dict) and call.get("name"):
                name = str(call["name"])
                sig_src = name + ":" + json.dumps(call.get("args") or "", sort_keys=True, default=str)
                turn.tools.append(name)
                turn.tool_signatures.append(hashlib.sha1(sig_src.encode("utf-8", "ignore")).hexdigest()[:10] + f" {name}")
    # Tool uses / calls and tool results, in Claude Code and generic shapes.
    for node in _walk(record):
        ntype = str(node.get("type") or "")
        if ntype in ("tool_use", "tool_call", "function_call") or ("name" in node and "input" in node and ntype):
            name = str(node.get("name") or node.get("tool") or "tool")
            payload = node.get("input") or node.get("arguments") or node.get("args") or ""
            sig_src = name + ":" + (payload if isinstance(payload, str) else json.dumps(payload, sort_keys=True, default=str))
            turn.tools.append(name)
            turn.tool_signatures.append(hashlib.sha1(sig_src.encode("utf-8", "ignore")).hexdigest()[:10] + f" {name}")
        if ntype in ("tool_result", "tool_output", "function_call_output"):
            out = _text_of(node.get("content") or node.get("output") or "")
            turn.tool_output_chars += len(out)
            if node.get("is_error") or node.get("error"):
                turn.errors += 1
        if ntype == "tool" and isinstance(node.get("state"), dict):
            # OpenCode tool part: {type:"tool", tool:"bash", state:{input, output, status}}
            name = str(node.get("tool") or "tool")
            state = node["state"]
            sig_src = name + ":" + json.dumps(state.get("input") or "", sort_keys=True, default=str)
            turn.tools.append(name)
            turn.tool_signatures.append(hashlib.sha1(sig_src.encode("utf-8", "ignore")).hexdigest()[:10] + f" {name}")
            turn.tool_output_chars += len(_text_of(state.get("output") or ""))
            if state.get("status") == "error":
                turn.errors += 1
        if node.get("is_error") is True or (isinstance(node.get("error"), (str, dict)) and node.get("error")):
            # Counted once above for tool results; count standalone errors too.
            if ntype not in ("tool_result", "tool_output", "function_call_output"):
                turn.errors += 1
    # De-duplicate identical tool entries created by nested walking.
    seen: set[str] = set()
    tools, sigs = [], []
    for name, sig in zip(turn.tools, turn.tool_signatures):
        if sig not in seen:
            seen.add(sig)
            tools.append(name)
            sigs.append(sig)
    turn.tools, turn.tool_signatures = tools, sigs
    return turn


def load_turns(path: Path) -> list[Turn]:
    raw = path.read_text(encoding="utf-8", errors="ignore").strip()
    records: list[dict] = []
    if not raw:
        return []
    # JSON array / object
    if raw[0] in "[{":
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                records = [r for r in data if isinstance(r, dict)]
            elif isinstance(data, dict):
                for key in ("messages", "turns", "events", "session"):
                    if isinstance(data.get(key), list):
                        records = [r for r in data[key] if isinstance(r, dict)]
                        break
                else:
                    records = [data]
        except json.JSONDecodeError:
            records = []
    if not records:
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                records.append(obj)
    turns: list[Turn] = []
    current_model = ""
    for r in records:
        t = parse_record(len(turns) + 1, r)
        if t.model:
            current_model = t.model
        elif current_model:
            t.model = current_model
        if t.total_tokens or t.tools or t.tool_output_chars or t.preview or t.errors:
            turns.append(t)
    return turns


@dataclass
class Receipt:
    source: str
    turns: list[Turn]
    price_in: float | None = None
    price_out: float | None = None

    @property
    def input_tokens(self) -> int:
        return sum(t.input_tokens for t in self.turns)

    @property
    def output_tokens(self) -> int:
        return sum(t.output_tokens for t in self.turns)

    @property
    def total_cost(self) -> float:
        return sum(t.cost(self.price_in, self.price_out) for t in self.turns)

    @property
    def models(self) -> Counter:
        # Count a model on token-bearing turns: one agent turn is often split
        # across several records (message, tool call, token_count), and the
        # parser propagates the current model to all of them, so counting
        # every record inflates the total. Fall back to assistant turns only
        # when the log records no tokens at all.
        counted = Counter(t.model for t in self.turns if t.model and t.total_tokens)
        if counted:
            return counted
        return Counter(t.model for t in self.turns if t.model and t.role == "assistant")

    @property
    def duration_seconds(self) -> float | None:
        """Wall-clock span between first and last timestamped record.

        This is the session span, not pure agent waiting time: it includes
        any time the human spent reading or typing between turns.
        """
        stamps = []
        for t in self.turns:
            if not t.timestamp:
                continue
            try:
                stamps.append(datetime.fromisoformat(t.timestamp.replace("Z", "+00:00")))
            except ValueError:
                continue
        if len(stamps) < 2:
            return None
        span = (max(stamps) - min(stamps)).total_seconds()
        return span if span > 0 else None

    @property
    def tool_counts(self) -> Counter:
        c: Counter = Counter()
        for t in self.turns:
            c.update(t.tools)
        return c

    @property
    def loops(self) -> list[tuple[str, int]]:
        c: Counter = Counter()
        for t in self.turns:
            c.update(t.tool_signatures)
        return [(sig, n) for sig, n in c.most_common() if n >= 3]

    @property
    def giant_outputs(self) -> list[Turn]:
        return sorted((t for t in self.turns if t.tool_output_chars >= 8000),
                      key=lambda t: t.tool_output_chars, reverse=True)

    @property
    def errors(self) -> int:
        return sum(t.errors for t in self.turns)

    @property
    def expensive(self) -> list[Turn]:
        return sorted(self.turns, key=lambda t: t.cost(self.price_in, self.price_out), reverse=True)[:5]

    def waste_score(self) -> int:
        """0-100, higher = more obvious waste. A shareable hook, not science."""
        score = 0
        score += min(40, sum(n - 2 for _, n in self.loops) * 8)
        score += min(30, len(self.giant_outputs) * 10)
        score += min(20, self.errors * 5)
        if self.turns and self.expensive and self.total_cost > 0:
            top_share = self.expensive[0].cost(self.price_in, self.price_out) / self.total_cost
            if top_share > 0.35:
                score += 10
        return min(100, score)


def _money(x: float) -> str:
    return f"${x:,.2f}" if x >= 0.01 else f"${x:.4f}"


def _duration(seconds: float) -> str:
    seconds = int(round(seconds))
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}h {minutes:02d}m {secs:02d}s"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def _disp_width(text: str) -> int:
    """Terminal display width: emoji / East-Asian wide chars take 2 columns."""
    width = 0
    for ch in text:
        if unicodedata.combining(ch):
            continue
        if unicodedata.east_asian_width(ch) in ("W", "F") or ord(ch) >= 0x1F300:
            width += 2
        else:
            width += 1
    return width


def _pad(text: str, width: int, align: str = "left") -> str:
    gap = max(0, width - _disp_width(text))
    if align == "right":
        return " " * gap + text
    if align == "center":
        left = gap // 2
        return " " * left + text + " " * (gap - left)
    return text + " " * gap


def _truncate(text: str, width: int) -> str:
    while _disp_width(text) > width:
        text = text[:-1]
    return text


def render_text(r: Receipt) -> str:
    w = 58
    line = "─" * w
    out = []
    out.append("┌" + line + "┐")
    out.append("│" + _pad("🧾  AGENT RECEIPT", w, "center") + "│")
    out.append("│" + _pad(_truncate(r.source, w), w, "center") + "│")
    out.append("├" + line + "┤")

    def row(label: str, value: str) -> None:
        out.append("│ " + _pad(_truncate(label, 34), 34) + _pad(value, w - 36, "right") + " │")

    row("Turns", f"{len(r.turns):,}")
    if r.input_tokens + r.output_tokens == 0:
        row("Tokens", "n/a (not in log)")
        row("Est. API cost (if pay-per-token)", "n/a")
    else:
        row("Input tokens", f"{r.input_tokens:,}")
        row("Output tokens", f"{r.output_tokens:,}")
        row("Total tokens", f"{r.input_tokens + r.output_tokens:,}")
        row("Est. API cost (if pay-per-token)", _money(r.total_cost))
    row("Waste score", f"{r.waste_score()}/100")
    if r.duration_seconds is not None:
        row("Session span", _duration(r.duration_seconds))
    if r.models:
        row("Models", _truncate(", ".join(f"{m} ×{n}" for m, n in r.models.most_common(3)), 22))
    if any(t.total_tokens for t in r.expensive):
        out.append("├" + line + "┤")
        out.append("│ " + _pad("MOST EXPENSIVE TURNS", w - 2) + " │")
    for t in r.expensive:
        if t.total_tokens == 0 and t.cost(r.price_in, r.price_out) == 0:
            continue
        label = f"#{t.index} {t.role or 'turn'} {t.preview[:24]}"
        row(label[:34], f"{t.total_tokens:,} tok  {_money(t.cost(r.price_in, r.price_out))}")
    if r.tool_counts:
        out.append("├" + line + "┤")
        out.append("│ " + _pad("TOOL CALLS", w - 2) + " │")
        for name, n in r.tool_counts.most_common(8):
            row(name[:34], f"×{n}")
    warnings = []
    for sig, n in r.loops:
        warnings.append(f"🔁 Loop: {sig.split(' ', 1)[-1]} called with the same input ×{n}")
    for t in r.giant_outputs[:5]:
        warnings.append(f"🐘 Giant tool output in turn #{t.index}: {t.tool_output_chars:,} chars entered the context")
    if r.errors:
        warnings.append(f"💥 {r.errors} failed/error call(s)")
    if warnings:
        out.append("├" + line + "┤")
        out.append("│ " + _pad("WHERE IT BURNED", w - 2) + " │")
        import textwrap

        for warn in warnings:
            for i, chunk in enumerate(textwrap.wrap(warn, width=w - 4) or [""]):
                prefix = "" if i == 0 else "   "
                out.append("│ " + _pad(_truncate(prefix + chunk, w - 2), w - 2) + " │")
    out.append("├" + line + "┤")
    out.append("│" + _pad("Local only · no telemetry · no API key", w, "center") + "│")
    out.append("│" + _pad("github.com/manuelpaulo/agent-receipt", w, "center") + "│")
    out.append("└" + line + "┘")
    return "\n".join(out)


def render_markdown(r: Receipt) -> str:
    if r.input_tokens + r.output_tokens == 0:
        # e.g. Antigravity transcripts log no tokens: say n/a, never 0/$0.
        usage = "**Tokens:** n/a (not in log) · **Est. API cost (if pay-per-token):** n/a"
    else:
        usage = (
            f"**Tokens:** {r.input_tokens + r.output_tokens:,} "
            f"({r.input_tokens:,} in / {r.output_tokens:,} out) · "
            f"**Est. API cost (if pay-per-token):** {_money(r.total_cost)}"
        )
    span = f" · **Session span:** {_duration(r.duration_seconds)}" if r.duration_seconds is not None else ""
    lines = [
        "# 🧾 Agent Receipt",
        "",
        f"**Source:** `{r.source}`  ",
        f"**Turns:** {len(r.turns):,} · {usage} · **Waste score:** {r.waste_score()}/100{span}",
        "",
        "## Most expensive turns",
        "",
        "| Turn | Role | Tokens | Est. cost | Preview |",
        "|---:|---|---:|---:|---|",
    ]
    for t in r.expensive:
        if t.total_tokens == 0:
            continue
        preview = t.preview.replace("|", "\\|")
        lines.append(f"| #{t.index} | {t.role} | {t.total_tokens:,} | {_money(t.cost(r.price_in, r.price_out))} | {preview} |")
    if r.tool_counts:
        lines += ["", "## Tool calls", ""]
        lines += [f"- `{name}` ×{n}" for name, n in r.tool_counts.most_common()]
    warnings = []
    for sig, n in r.loops:
        warnings.append(f"- 🔁 Loop: `{sig.split(' ', 1)[-1]}` called with the same input ×{n}")
    for t in r.giant_outputs[:5]:
        warnings.append(f"- 🐘 Giant tool output in turn #{t.index}: {t.tool_output_chars:,} chars")
    if r.errors:
        warnings.append(f"- 💥 {r.errors} failed/error call(s)")
    if warnings:
        lines += ["", "## Where it burned", ""] + warnings
    lines += ["", "_Generated locally with agent-receipt. No telemetry, no API key._", ""]
    return "\n".join(lines)


def receipt_dict(r: Receipt) -> dict:
    has_tokens = (r.input_tokens + r.output_tokens) > 0
    return {
        "source": r.source,
        "turns": len(r.turns),
        # null, not 0, when the log records no tokens (e.g. Antigravity)
        "input_tokens": r.input_tokens if has_tokens else None,
        "output_tokens": r.output_tokens if has_tokens else None,
        "total_tokens": (r.input_tokens + r.output_tokens) if has_tokens else None,
        "estimated_cost_usd": round(r.total_cost, 6) if has_tokens else None,
        "waste_score": r.waste_score(),
        "session_span_seconds": r.duration_seconds,
        "models": dict(r.models),
        "tool_calls": dict(r.tool_counts),
        "loops": [{"signature": s, "count": n} for s, n in r.loops],
        "giant_tool_outputs": [{"turn": t.index, "chars": t.tool_output_chars} for t in r.giant_outputs],
        "errors": r.errors,
        "most_expensive_turns": [
            {"turn": t.index, "role": t.role, "model": t.model, "tokens": t.total_tokens,
             "estimated_cost_usd": round(t.cost(r.price_in, r.price_out), 6), "preview": t.preview}
            for t in r.expensive if t.total_tokens
        ],
    }


DEMO = """\
{"type":"user","timestamp":"2026-12-12T09:00:00Z","message":{"role":"user","content":"Fix the failing tests and ship it"}}
{"type":"assistant","timestamp":"2026-12-12T09:00:20Z","message":{"role":"assistant","model":"claude-sonnet-4","usage":{"input_tokens":18400,"output_tokens":920},"content":[{"type":"text","text":"Running the test suite first."},{"type":"tool_use","name":"Bash","input":{"command":"pytest -q"}}]}}
{"type":"user","timestamp":"2026-12-12T09:01:00Z","message":{"role":"user","content":[{"type":"tool_result","content":"FAILED tests/test_api.py::test_login - AssertionError ... (imagine 24000 chars of logs here)"}]}}
{"type":"assistant","timestamp":"2026-12-12T09:01:30Z","message":{"role":"assistant","model":"claude-sonnet-4","usage":{"input_tokens":42100,"output_tokens":1400},"content":[{"type":"tool_use","name":"Read","input":{"file_path":"src/api.py"}}]}}
{"type":"assistant","timestamp":"2026-12-12T09:02:00Z","message":{"role":"assistant","model":"claude-sonnet-4","usage":{"input_tokens":43800,"output_tokens":800},"content":[{"type":"tool_use","name":"Read","input":{"file_path":"src/api.py"}}]}}
{"type":"assistant","timestamp":"2026-12-12T09:02:30Z","message":{"role":"assistant","model":"claude-sonnet-4","usage":{"input_tokens":45100,"output_tokens":760},"content":[{"type":"tool_use","name":"Read","input":{"file_path":"src/api.py"}}]}}
{"type":"assistant","timestamp":"2026-12-12T09:03:00Z","message":{"role":"assistant","model":"claude-sonnet-4","usage":{"input_tokens":46200,"output_tokens":2100},"content":[{"type":"text","text":"Found it: the session cookie was never set. Patching now."}]}}
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="agent-receipt",
        description="See where your coding agent wasted your quota, context and time. Local only, no telemetry, no API key.",
    )
    parser.add_argument("path", nargs="?", help="Session log: Claude Code/Codex/Antigravity .jsonl, OpenCode export .json, or generic JSON/JSONL")
    parser.add_argument("--demo", action="store_true", help="Print a receipt for a built-in demo session")
    parser.add_argument("--md", metavar="FILE", help="Also write a Markdown receipt to FILE")
    parser.add_argument("--json", action="store_true", help="Print JSON instead of the receipt")
    parser.add_argument("--price-input", type=float, default=None, help="USD per 1M input tokens (override)")
    parser.add_argument("--price-output", type=float, default=None, help="USD per 1M output tokens (override)")
    parser.add_argument("--version", action="version", version=f"agent-receipt {__version__}")
    args = parser.parse_args(argv)

    if args.demo:
        turns = [parse_record(i + 1, json.loads(line)) for i, line in enumerate(DEMO.splitlines()) if line.strip()]
        # Make the demo's giant output actually giant for the receipt.
        for t in turns:
            if t.tool_output_chars:
                t.tool_output_chars = 24137
        receipt = Receipt("demo session", turns, args.price_input, args.price_output)
    elif args.path:
        path = Path(args.path).expanduser()
        if not path.is_file():
            print(f"agent-receipt: file not found: {path}", file=sys.stderr)
            return 2
        turns = load_turns(path)
        if not turns:
            print(f"agent-receipt: no turns found in {path} (expected JSONL/JSON session log)", file=sys.stderr)
            return 2
        receipt = Receipt(path.name, turns, args.price_input, args.price_output)
    else:
        parser.print_help()
        print("\nTry:  agent-receipt --demo")
        return 0

    if args.json:
        print(json.dumps(receipt_dict(receipt), indent=2, ensure_ascii=False))
    else:
        print(render_text(receipt))
    if args.md:
        Path(args.md).write_text(render_markdown(receipt), encoding="utf-8")
        print(f"\nMarkdown receipt written to {args.md}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
