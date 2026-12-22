"""JSON-lines worker process for Rust-owned desktop UI and Python RVC.

Protocol messages are control-plane JSON only. Audio PCM must never be sent
through this process's stdin/stdout channel.
"""
from __future__ import annotations

import json
import platform
import sys
import threading
import traceback
import uuid
from dataclasses import asdict
from pathlib import Path

_PROTOCOL_OUT = None  # assigned in main(); importing this module must not redirect application stdout
_WRITE_LOCK = threading.Lock()
_JOBS_LOCK = threading.Lock()
_JOBS: dict[str, dict] = {}


def _emit(message: dict) -> None:
    with _WRITE_LOCK:
        _PROTOCOL_OUT.write(json.dumps(message, ensure_ascii=False, default=str) + "\n")
        _PROTOCOL_OUT.flush()


def _response(request_id: int, result=None, error: str | None = None) -> None:
    _emit({
        "type": "response",
        "id": request_id,
        "ok": error is None,
        "result": result,
        "error": error,
    })


def _event(event: str, payload: dict, *, request_id: int | None = None,
           job_id: str | None = None) -> None:
    _emit({
        "type": "event",
        "id": request_id,
        "job_id": job_id,
        "event": event,
        "payload": payload,
    })


def _torch_info() -> dict:
    try:
        import torch
        cuda = bool(torch.cuda.is_available())
        return {
            "available": True,
            "version": str(torch.__version__),
            "cuda_available": cuda,
            "cuda_version": str(torch.version.cuda) if torch.version.cuda else None,
            "device_name": torch.cuda.get_device_name(0) if cuda else None,
        }
    except Exception as exc:  # noqa: BLE001 - worker reports optional AI dependency failures
        return {"available": False, "error": str(exc)}


def _start_training(payload: dict) -> dict:
    from .ai.training import Cancelled, Progress, TrainJob

    voice = str(payload.get("voice_name", "")).strip()
    preset = str(payload.get("preset", "Standard"))
    recordings = Path(str(payload.get("recordings", ""))).expanduser()
    if not voice:
        raise ValueError("voice_name is required")
    if not recordings.is_dir():
        raise ValueError(f"recordings folder does not exist: {recordings}")

    job_id = uuid.uuid4().hex
    state = {
        "job_id": job_id,
        "status": "starting",
        "fraction": 0.0,
        "stage": "Starting",
        "detail": "",
        "error": None,
        "output": None,
    }

    def report(progress: Progress) -> None:
        snapshot = asdict(progress)
        with _JOBS_LOCK:
            state.update(snapshot)
        _event("training_progress", snapshot, job_id=job_id)

    def log(line: str) -> None:
        _event("training_log", {"line": str(line)}, job_id=job_id)

    job = TrainJob(voice, preset, report=report, log=log)

    def run() -> None:
        try:
            with _JOBS_LOCK:
                state["status"] = "running"
            result = job.run(recordings)
            with _JOBS_LOCK:
                state.update(status="completed", fraction=1.0, output=str(result))
            _event("training_completed", {"output": str(result)}, job_id=job_id)
        except Cancelled:
            with _JOBS_LOCK:
                state["status"] = "cancelled"
            _event("training_cancelled", {}, job_id=job_id)
        except Exception as exc:  # noqa: BLE001
            with _JOBS_LOCK:
                state.update(status="failed", error=str(exc))
            _event("training_failed", {"error": str(exc), "traceback": traceback.format_exc()},
                   job_id=job_id)

    thread = threading.Thread(target=run, name=f"rvc-training-{job_id[:8]}", daemon=True)
    with _JOBS_LOCK:
        _JOBS[job_id] = {"job": job, "thread": thread, "state": state}
    thread.start()
    return {"job_id": job_id, "status": "starting"}


def _dispatch(command: str, payload: dict, request_id: int):
    if command == "ping":
        return {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "worker_protocol": 1,
        }, False

    if command == "torch_info":
        return _torch_info(), False

    if command == "assets_status":
        from .ai import assets
        return {
            "home": str(assets.home()),
            "voices_dir": str(assets.voices_dir()),
            "voices": assets.list_voices(),
            "missing": assets.missing(),
        }, False

    if command == "list_voices":
        from .ai import assets
        return {"voices": assets.list_voices()}, False

    if command == "search_voices":
        from .ai.catalog import search
        hits = search(str(payload.get("query", "")), int(payload.get("limit", 30)))
        return {"voices": [asdict(hit) | {"url": hit.url} for hit in hits]}, False

    if command == "list_repo_voices":
        from .ai.catalog import repo_voices
        files = repo_voices(str(payload["repo_id"]))
        return {
            "files": [
                asdict(item) | {"label": item.label, "default_name": item.default_name}
                for item in files
            ]
        }, False

    if command == "install_voice":
        from .ai.catalog import VoiceFile, install_from_repo
        voice = VoiceFile(
            path=str(payload["path"]),
            index=payload.get("index"),
            size=int(payload.get("size", 0)),
        )
        result = install_from_repo(
            str(payload["repo_id"]),
            voice,
            str(payload["name"]),
            with_index=bool(payload.get("with_index", True)),
            progress=lambda done, total: _event(
                "download_progress", {"done": done, "total": total}, request_id=request_id
            ),
        )
        return {"path": str(result)}, False

    if command == "install_local_voice":
        from .ai.catalog import install_from_file
        result = install_from_file(
            Path(str(payload["path"])).expanduser(),
            str(payload["name"]),
        )
        return {"path": str(result)}, False

    if command == "start_training":
        return _start_training(payload), False

    if command == "training_status":
        job_id = str(payload["job_id"])
        with _JOBS_LOCK:
            item = _JOBS.get(job_id)
            if item is None:
                raise KeyError(f"unknown training job: {job_id}")
            return dict(item["state"]), False

    if command == "cancel_training":
        job_id = str(payload["job_id"])
        with _JOBS_LOCK:
            item = _JOBS.get(job_id)
            if item is None:
                raise KeyError(f"unknown training job: {job_id}")
            job = item["job"]
            item["state"]["status"] = "cancel_requested"
        job.cancel()
        return {"job_id": job_id, "status": "cancel_requested"}, False

    if command == "shutdown":
        with _JOBS_LOCK:
            jobs = list(_JOBS.values())
        for item in jobs:
            if item["thread"].is_alive():
                item["job"].cancel()
        return {"shutting_down": True}, True

    raise ValueError(f"unknown worker command: {command}")


def main() -> int:
    global _PROTOCOL_OUT
    _PROTOCOL_OUT = sys.stdout
    sys.stdout = sys.stderr  # keep third-party/model logs off the protocol stream
    for line in sys.stdin:
        request = {}
        try:
            request = json.loads(line)
            request_id = int(request["id"])
            command = str(request["command"])
            payload = request.get("payload") or {}
            if not isinstance(payload, dict):
                raise ValueError("payload must be a JSON object")
            result, shutdown = _dispatch(command, payload, request_id)
            _response(request_id, result=result)
            if shutdown:
                return 0
        except Exception as exc:  # noqa: BLE001 - keep protocol alive after request errors
            raw_id = request.get("id", 0) if isinstance(request, dict) else 0
            try:
                request_id = int(raw_id or 0)
            except (TypeError, ValueError):
                request_id = 0
            _response(request_id, error=str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
