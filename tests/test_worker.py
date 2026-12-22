import io
import json
import subprocess
import sys
from pathlib import Path

from voicefork import worker


def test_worker_response_is_json_line(monkeypatch):
    output = io.StringIO()
    monkeypatch.setattr(worker, "_PROTOCOL_OUT", output)

    worker._response(17, result={"ready": True})

    message = json.loads(output.getvalue())
    assert message == {
        "type": "response",
        "id": 17,
        "ok": True,
        "result": {"ready": True},
        "error": None,
    }


def test_worker_ping_does_not_require_torch():
    result, should_shutdown = worker._dispatch("ping", {}, 4)
    assert result["worker_protocol"] == 1
    assert "python" in result
    assert should_shutdown is False


def test_worker_rejects_unknown_commands():
    try:
        worker._dispatch("not-a-command", {}, 9)
    except ValueError as exc:
        assert "unknown worker command" in str(exc)
    else:
        raise AssertionError("unknown worker command was accepted")


def test_worker_process_ping_and_shutdown():
    project_root = Path(__file__).resolve().parents[1]
    process = subprocess.Popen(
        [sys.executable, "-u", "-m", "voicefork.worker"],
        cwd=project_root,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert process.stdin is not None
    assert process.stdout is not None

    process.stdin.write(json.dumps({"id": 1, "command": "ping", "payload": {}}) + "\\n")
    process.stdin.flush()
    ping = json.loads(process.stdout.readline())
    assert ping["type"] == "response"
    assert ping["id"] == 1
    assert ping["ok"] is True

    process.stdin.write(json.dumps({"id": 2, "command": "shutdown", "payload": {}}) + "\\n")
    process.stdin.flush()
    shutdown = json.loads(process.stdout.readline())
    assert shutdown["id"] == 2
    assert shutdown["result"]["shutting_down"] is True
    assert process.wait(timeout=5) == 0
