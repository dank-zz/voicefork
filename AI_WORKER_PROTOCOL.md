# Python AI worker protocol

The Rust desktop application owns the UI, device selection, audio streams and DSP. Python remains isolated for RVC/PyTorch/HuBERT/RMVPE, model search and training.

## Process startup

From the repository root:

```powershell
python -u -m voicefork.worker
```

The Rust bridge crate `voicefork-ai-bridge` starts the same process with piped stdin/stdout and inherited stderr. Standard output is reserved exclusively for protocol messages; Python/model logs go to stderr.

## Transport

Control messages use newline-delimited JSON (one JSON object per line).

Request:

```json
{"id":1,"command":"ping","payload":{}}
```

Response:

```json
{"type":"response","id":1,"ok":true,"result":{"worker_protocol":1},"error":null}
```

Progress and training notifications are asynchronous event lines:

```json
{"type":"event","job_id":"...","event":"training_progress","payload":{"stage":"Training","fraction":0.42}}
```

The Rust client forwards event messages received while waiting for a command response. Training runs on a Python background thread, so the worker can continue accepting status and cancellation requests.

## Implemented commands

| Command | Purpose |
|---|---|
| `ping` | Python/platform/protocol handshake |
| `torch_info` | PyTorch and CUDA availability |
| `assets_status` | Shared HuBERT/RMVPE assets and installed voices |
| `list_voices` | List installed RVC voices |
| `search_voices` | Search Hugging Face voice repositories |
| `list_repo_voices` | List installable files in a repository |
| `install_voice` | Download and install a selected repository voice |
| `install_local_voice` | Install a local .pth or .zip bundle |
| `start_training` | Start an asynchronous RVC training job |
| `training_status` | Read a training job snapshot |
| `cancel_training` | Cancel a training job |
| `shutdown` | Cancel active jobs and exit |

## Important boundary

This is the AI control-plane foundation. It does **not yet** stream live microphone PCM to RVC or route converted audio back into CPAL. PCM must not be encoded as JSON lines. A future real-time inference bridge will use a bounded shared-memory/ring-buffer transport with explicit sample format, channel count, sample rate and frame sequence metadata.

All worker calls run outside the audio callback. The callback never starts Python, performs file/network I/O, parses JSON or waits on a lock.
