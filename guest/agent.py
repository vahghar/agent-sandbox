#!/usr/bin/env python3
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time

VSOCK_PORT = 5252
VMADDR_CID_ANY = getattr(socket, "VMADDR_CID_ANY", 0xFFFFFFFF)


def recv_exact(conn, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise EOFError("Connection closed")
        buf.extend(chunk)
    return bytes(buf)


def read_frame(conn):
    (length,) = struct.unpack(">I", recv_exact(conn, 4))
    return json.loads(recv_exact(conn, length).decode("utf-8"))


def write_frame(conn, data):
    encoded = json.dumps(data).encode("utf-8")
    conn.sendall(struct.pack(">I", len(encoded)) + encoded)


def run_code(req):
    if req.get("action") == "ping":
        return {"status": "ok"}

    lang = req.get("language", "python")
    cmd = ["python3", "-I"] if lang == "python" else ["bash"]
    timeout_s = min(float(req.get("timeout_s", 5.0)), 60.0)

    workdir = tempfile.mkdtemp(prefix="run_")
    script = os.path.join(workdir, "main.py" if lang == "python" else "main.sh")
    with open(script, "w", encoding="utf-8") as f:
        f.write(req.get("code", ""))

    start = time.perf_counter()
    try:
        proc = subprocess.run(
            [*cmd, script],
            input=req.get("stdin"),
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        return {
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "exit_code": proc.returncode,
            "exec_ms": round((time.perf_counter() - start) * 1000, 2),
            "timed_out": False,
        }
    except subprocess.TimeoutExpired:
        return {
            "stdout": "",
            "stderr": f"Timed out after {timeout_s}s",
            "exit_code": 124,
            "exec_ms": round((time.perf_counter() - start) * 1000, 2),
            "timed_out": True,
        }
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def main():
    sock = socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM)
    sock.bind((VMADDR_CID_ANY, VSOCK_PORT))
    sock.listen(16)
    while True:
        conn, _ = sock.accept()
        try:
            write_frame(conn, run_code(read_frame(conn)))
        except Exception as exc:
            write_frame(conn, {"stdout": "", "stderr": str(exc), "exit_code": 1, "exec_ms": 0.0, "timed_out": False})
        finally:
            conn.close()


if __name__ == "__main__":
    main()
