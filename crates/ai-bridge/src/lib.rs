//! JSON-lines control bridge to the isolated Python RVC worker.
//!
//! This crate is never called from the real-time audio callback. The worker
//! owns model loading, downloads and training in a separate Python process.

use std::ffi::OsStr;
use std::io::{BufRead, BufReader, BufWriter, Write};
use std::path::Path;
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};

use serde::{Deserialize, Serialize};
use serde_json::Value;
use thiserror::Error;

#[derive(Debug, Clone, Serialize)]
pub struct WorkerRequest {
    pub id: u64,
    pub command: String,
    pub payload: Value,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct WorkerEnvelope {
    #[serde(rename = "type")]
    pub kind: String,
    #[serde(default)]
    pub id: Option<u64>,
    #[serde(default)]
    pub job_id: Option<String>,
    #[serde(default)]
    pub ok: Option<bool>,
    #[serde(default)]
    pub result: Option<Value>,
    #[serde(default)]
    pub error: Option<String>,
    #[serde(default)]
    pub event: Option<String>,
    #[serde(default)]
    pub payload: Option<Value>,
}

#[derive(Debug, Error)]
pub enum WorkerError {
    #[error("Python worker I/O failed: {0}")]
    Io(#[from] std::io::Error),
    #[error("Python worker protocol JSON is invalid: {0}")]
    Json(#[from] serde_json::Error),
    #[error("Python worker exited before replying")]
    Exited,
    #[error("Python worker returned an unexpected message: {0}")]
    Protocol(String),
    #[error("Python worker error: {0}")]
    Remote(String),
}

pub struct AiWorker {
    child: Child,
    input: BufWriter<ChildStdin>,
    output: BufReader<ChildStdout>,
    next_id: u64,
}

impl AiWorker {
    /// Launch `python -u -m voicefork.worker` from the Python project root.
    pub fn spawn(
        python: impl AsRef<OsStr>,
        project_root: impl AsRef<Path>,
    ) -> Result<Self, WorkerError> {
        let mut child = Command::new(python)
            .args(["-u", "-m", "voicefork.worker"])
            .current_dir(project_root)
            .env("PYTHONUNBUFFERED", "1")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit())
            .spawn()?;

        let input = child
            .stdin
            .take()
            .ok_or_else(|| WorkerError::Protocol("worker stdin was not piped".into()))?;
        let output = child
            .stdout
            .take()
            .ok_or_else(|| WorkerError::Protocol("worker stdout was not piped".into()))?;

        Ok(Self {
            child,
            input: BufWriter::new(input),
            output: BufReader::new(output),
            next_id: 1,
        })
    }

    /// Send one request and read until its response. Progress/log events are
    /// forwarded to the caller while the request is in flight.
    pub fn request<F>(
        &mut self,
        command: &str,
        payload: Value,
        mut on_event: F,
    ) -> Result<Value, WorkerError>
    where
        F: FnMut(&WorkerEnvelope),
    {
        let id = self.next_id;
        self.next_id = self.next_id.wrapping_add(1).max(1);
        let request = WorkerRequest {
            id,
            command: command.to_owned(),
            payload,
        };

        serde_json::to_writer(&mut self.input, &request)?;
        self.input.write_all(b"\n")?;
        self.input.flush()?;

        let mut line = String::new();
        loop {
            line.clear();
            if self.output.read_line(&mut line)? == 0 {
                return Err(WorkerError::Exited);
            }
            let message: WorkerEnvelope = serde_json::from_str(&line)?;
            match message.kind.as_str() {
                "event" => on_event(&message),
                "response" => {
                    if message.id != Some(id) {
                        return Err(WorkerError::Protocol(format!(
                            "response id mismatch: expected {id}, received {:?}",
                            message.id
                        )));
                    }
                    if message.ok.unwrap_or(false) {
                        return Ok(message.result.unwrap_or(Value::Null));
                    }
                    return Err(WorkerError::Remote(
                        message
                            .error
                            .unwrap_or_else(|| "unspecified worker error".into()),
                    ));
                }
                other => {
                    return Err(WorkerError::Protocol(format!(
                        "unknown message type: {other}"
                    )));
                }
            }
        }
    }

    pub fn ping(&mut self) -> Result<Value, WorkerError> {
        self.request("ping", Value::Null, |_| {})
    }

    pub fn is_running(&mut self) -> Result<bool, WorkerError> {
        Ok(self.child.try_wait()?.is_none())
    }

    pub fn shutdown(&mut self) -> Result<(), WorkerError> {
        if self.child.try_wait()?.is_some() {
            return Ok(());
        }
        let _ = self.request("shutdown", Value::Null, |_| {});
        if self.child.try_wait()?.is_none() {
            self.child.kill()?;
        }
        let _ = self.child.wait()?;
        Ok(())
    }
}

impl Drop for AiWorker {
    fn drop(&mut self) {
        if self.child.try_wait().ok().flatten().is_none() {
            let _ = self.child.kill();
            let _ = self.child.wait();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn request_uses_json_lines_schema() {
        let request = WorkerRequest {
            id: 7,
            command: "ping".into(),
            payload: Value::Null,
        };
        let json = serde_json::to_string(&request).unwrap();
        let decoded: Value = serde_json::from_str(&json).unwrap();
        assert_eq!(decoded["id"], 7);
        assert_eq!(decoded["command"], "ping");
        assert!(decoded["payload"].is_null());
    }

    #[test]
    fn parses_worker_events_and_responses() {
        let event: WorkerEnvelope = serde_json::from_str(
            r#"{"type":"event","job_id":"train-1","event":"progress","payload":{"fraction":0.5}}"#,
        )
        .unwrap();
        assert_eq!(event.kind, "event");
        assert_eq!(event.job_id.as_deref(), Some("train-1"));

        let response: WorkerEnvelope =
            serde_json::from_str(r#"{"type":"response","id":9,"ok":true,"result":{"ready":true}}"#)
                .unwrap();
        assert_eq!(response.id, Some(9));
        assert_eq!(response.ok, Some(true));
        assert!(response.result.unwrap()["ready"].as_bool().unwrap());
    }
}
