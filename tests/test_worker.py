import io
import json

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
