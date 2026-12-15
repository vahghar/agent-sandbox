#!/usr/bin/env python3
"""In-guest vsock execution daemon for Micro-Boxes.

Listens on AF_VSOCK (CID_ANY, port 5252) using 4-byte big-endian length-prefixed
JSON frames, executes untrusted code in an isolated subprocess, and returns
stdout, stderr, exit_code, and execution duration.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time
from typing import Any

VSOCK_PORT = int(os.environ.get("MICROBOX_VSOCK_PORT", "5252"))
VMADDR_CID_ANY = getattr(socket, "VMADDR_CID_ANY", 0xFFFFFFFF)
MAX_PAYLOAD_BYTES = 8 * 1024 * 1024  # 8 MiB
MAX_OUTPUT_BYTES = 1024 * 1024  # 1 MiB per stream

LANGUAGE_COMMANDS: dict[str, list[str]] = {
    "python": ["python3", "-I", "-B"],
    "bash": ["bash", "--noprofile", "--norc"],
    "sh": ["sh"],
}


def recv_exact(conn: socket.socket, n: int) -> bytes:
    """Read exactly n bytes from a socket or raise EOFError."""
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise EOFError("Connection closed while reading frame")
        buf.extend(chunk)
    return bytes(buf)


def read_frame(conn: socket.socket) -> dict[str, Any]:
    """Read a length-prefixed JSON frame."""
    header = recv_exact(conn, 4)
    (length,) = struct.unpack(">I", header)
    if length > MAX_PAYLOAD_BYTES:
        raise ValueError(f"Payload too large: {length} bytes")
    payload = recv_exact(conn, length)
    return json.loads(payload.decode("utf-8"))


def write_frame(conn: socket.socket, data: dict[str, Any]) -> None:
    """Write a length-prefixed JSON frame."""
    encoded = json.dumps(data).encode("utf-8")
    conn.sendall(struct.pack(">I", len(encoded)) + encoded)


def _truncate(text: str, limit: int = MAX_OUTPUT_BYTES) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "\n...[truncated]"


def execute_request(req: dict[str, Any]) -> dict[str, Any]:
    """Execute a code payload in a temporary directory and capture output."""
    action = req.get("action", "exec")
    if action == "ping":
        return {"status": "ok"}

    if action != "exec":
        return {"error": f"Unsupported action: {action}", "exit_code": 1}

    language = str(req.get("language", "python")).lower()
    if language not in LANGUAGE_COMMANDS:
        return {
            "stdout": "",
            "stderr": f"Unsupported language: {language}",
            "exit_code": 2,
            "exec_ms": 0.0,
            "timed_out": False,
        }

    code = str(req.get("code", ""))
    stdin_data = req.get("stdin")
    timeout_s = float(req.get("timeout_s", 5.0))
    timeout_s = max(0.1, min(timeout_s, 60.0))

    workdir = tempfile.mkdtemp(prefix="microbox_run_")
    script_ext = ".py" if language == "python" else ".sh"
    script_path = os.path.join(workdir, f"main{script_ext}")

    with open(script_path, "w", encoding="utf-8") as f:
        f.write(code)

    cmd = [*LANGUAGE_COMMANDS[language], script_path]
    env = {
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "HOME": workdir,
        "TMPDIR": workdir,
        "PYTHONDONTWRITEBYTECODE": "1",
    }

    start = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            input=stdin_data,
            cwd=workdir,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        exec_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return {
            "stdout": _truncate(proc.stdout),
            "stderr": _truncate(proc.stderr),
            "exit_code": proc.returncode,
            "exec_ms": exec_ms,
            "timed_out": False,
        }
    except subprocess.TimeoutExpired as exc:
        exec_ms = round((time.perf_counter() - start) * 1000.0, 2)
        stdout = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return {
            "stdout": _truncate(stdout),
            "stderr": _truncate(stderr + f"\nExecution timed out after {timeout_s:.1f}s"),
            "exit_code": 124,
            "exec_ms": exec_ms,
            "timed_out": True,
        }
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def serve_forever(port: int = VSOCK_PORT) -> None:
    """Bind AF_VSOCK and handle incoming execution requests sequentially."""
    sock = socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((VMADDR_CID_ANY, port))
    sock.listen(16)

    while True:
        conn, _ = sock.accept()
        try:
            req = read_frame(conn)
            resp = execute_request(req)
            write_frame(conn, resp)
        except Exception as exc:
            try:
                write_frame(conn, {"stdout": "", "stderr": str(exc), "exit_code": 1, "exec_ms": 0.0, "timed_out": False})
            except Exception:
                pass
        finally:
            conn.close()


if __name__ == "__main__":
    serve_forever()
