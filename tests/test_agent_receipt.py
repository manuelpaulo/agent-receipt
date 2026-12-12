import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent_receipt import Receipt, load_turns, main, parse_record, receipt_dict, render_markdown, render_text


def test_demo_runs(capsys):
    assert main(["--demo"]) == 0
    out = capsys.readouterr().out
    assert "AGENT RECEIPT" in out
    assert "Loop" in out
    assert "Giant tool output" in out


def test_parse_claude_code_turn():
    record = {
        "type": "assistant",
        "message": {
            "role": "assistant",
            "model": "claude-sonnet-4",
            "usage": {"input_tokens": 1000, "output_tokens": 200},
            "content": [{"type": "tool_use", "name": "Read", "input": {"file_path": "a.py"}}],
        },
    }
    turn = parse_record(1, record)
    assert turn.input_tokens == 1000
    assert turn.output_tokens == 200
    assert turn.tools == ["Read"]
    assert turn.cost() > 0


def test_loop_and_giant_output(tmp_path):
    path = tmp_path / "session.jsonl"
    lines = []
    for _ in range(3):
        lines.append(json.dumps({
            "message": {"role": "assistant", "model": "claude-sonnet-4",
                        "usage": {"input_tokens": 5000, "output_tokens": 100},
                        "content": [{"type": "tool_use", "name": "Read", "input": {"file_path": "x.py"}}]},
        }))
    lines.append(json.dumps({
        "message": {"role": "user", "content": [{"type": "tool_result", "content": "x" * 9000, "is_error": True}]},
    }))
    path.write_text("\n".join(lines), encoding="utf-8")
    receipt = Receipt("session.jsonl", load_turns(path))
    assert receipt.loops and receipt.loops[0][1] == 3
    assert receipt.giant_outputs
    assert receipt.errors == 1
    assert receipt.waste_score() > 0
    assert "Agent Receipt" in render_markdown(receipt)
    assert "AGENT RECEIPT" in render_text(receipt)


def test_json_output(capsys):
    assert main(["--demo", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["total_tokens"] > 0
    assert data["loops"]


def test_codex_rollout(tmp_path):
    log = tmp_path / "rollout.jsonl"
    log.write_text("\n".join([
        '{"type":"session_meta","payload":{"id":"x"}}',
        '{"type":"turn_context","payload":{"model":"gpt-5-codex"}}',
        '{"type":"response_item","payload":{"type":"function_call","name":"shell","arguments":"{}"}}',
        '{"type":"event_msg","payload":{"type":"token_count","info":{"total_token_usage":{"input_tokens":12000,"cached_input_tokens":8000,"output_tokens":500},"last_token_usage":{"input_tokens":12000,"cached_input_tokens":8000,"output_tokens":500}}}}',
    ]))
    turns = load_turns(log)
    assert sum(t.input_tokens for t in turns) == 12000
    assert sum(t.output_tokens for t in turns) == 500
    assert any(t.model == "gpt-5-codex" for t in turns)
    assert any("shell" in t.tools for t in turns)


def test_opencode_export(tmp_path):
    import json as _json
    log = tmp_path / "opencode.json"
    log.write_text(_json.dumps({"info": {"id": "ses_1"}, "messages": [
        {"info": {"role": "assistant", "modelID": "claude-sonnet-4",
                  "tokens": {"input": 1500, "output": 800, "cache": {"read": 9000, "write": 0}}},
         "parts": [{"type": "text", "text": "Running"},
                   {"type": "tool", "tool": "bash", "state": {"status": "completed", "input": {"command": "pytest"}, "output": "ok"}}]},
    ]}))
    turns = load_turns(log)
    assert sum(t.input_tokens for t in turns) == 1500
    assert sum(t.output_tokens for t in turns) == 800
    assert any("bash" in t.tools for t in turns)


def test_antigravity_transcript(tmp_path):
    log = tmp_path / "transcript.jsonl"
    log.write_text("\n".join([
        '{"step_index":0,"source":"USER_EXPLICIT","type":"USER_INPUT","content":"<USER_REQUEST>run tests</USER_REQUEST>"}',
        '{"step_index":1,"source":"SYSTEM","type":"CONVERSATION_HISTORY"}',
        '{"step_index":2,"source":"MODEL","type":"PLANNER_RESPONSE","tool_calls":[{"name":"run_command","args":{"command":"pytest"}}]}',
        '{"step_index":3,"source":"MODEL","type":"RUN_COMMAND","content":"ok"}',
    ]))
    turns = load_turns(log)
    assert any("run_command" in t.tools for t in turns)
    assert sum(t.total_tokens for t in turns) == 0  # Antigravity logs no tokens
    assert turns[0].preview == "run tests"


def test_session_span_and_model_count(tmp_path):
    log = tmp_path / "session.jsonl"
    log.write_text("\n".join([
        '{"timestamp":"2026-12-12T09:00:00Z","message":{"role":"user","content":"go"}}',
        '{"timestamp":"2026-12-12T09:01:00Z","message":{"role":"assistant","model":"claude-sonnet-4","usage":{"input_tokens":100,"output_tokens":10},"content":[{"type":"tool_use","name":"Read","input":{"file_path":"a.py"}}]}}',
        '{"timestamp":"2026-12-12T09:03:30Z","message":{"role":"user","content":[{"type":"tool_result","content":"ok"}]}}',
    ]))
    receipt = Receipt("session.jsonl", load_turns(log))
    assert receipt.duration_seconds == 210
    assert "Session span" in render_text(receipt)
    assert "3m 30s" in render_text(receipt)
    # The propagated model on the user/tool-result record must not inflate the count.
    assert receipt.models["claude-sonnet-4"] == 1
    assert receipt_dict(receipt)["session_span_seconds"] == 210


def test_no_token_log_is_na_everywhere(tmp_path):
    log = tmp_path / "transcript.jsonl"
    log.write_text("\n".join([
        '{"step_index":0,"source":"USER_EXPLICIT","type":"USER_INPUT","created_at":"2026-12-12T10:00:00Z","content":"<USER_REQUEST>run tests</USER_REQUEST>"}',
        '{"step_index":1,"source":"MODEL","type":"PLANNER_RESPONSE","created_at":"2026-12-12T10:00:05Z","tool_calls":[{"name":"run_command","args":{"command":"pytest"}}]}',
    ]))
    receipt = Receipt("transcript.jsonl", load_turns(log))
    md = render_markdown(receipt)
    assert "n/a (not in log)" in md
    assert "$0" not in md
    data = receipt_dict(receipt)
    assert data["total_tokens"] is None
    assert data["estimated_cost_usd"] is None


def test_receipt_box_alignment():
    import unicodedata
    from agent_receipt import Receipt, Turn, render_text
    def width(t):
        return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") or ord(c) >= 0x1F300
                   else 0 if unicodedata.combining(c) else 1 for c in t)
    turn = Turn(index=1, role="assistant", model="claude-sonnet-4",
                input_tokens=1000, output_tokens=100,
                tools=["Read"] * 3,
                tool_signatures=["abc Read"] * 3,
                tool_output_chars=9000, preview="hi")
    out = render_text(Receipt(source="demo", turns=[turn]))
    assert len({width(line) for line in out.splitlines()}) == 1
