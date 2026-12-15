"""Host-side Firecracker vsock Unix Domain Socket client."""

from __future__ import annotations

import asyncio
import contextlib
import json
import struct
import time
from pathlib import Path
from typing import Any

MAX_FRAME_BYTES = 8 * 1024 * 1024


class VsockError(RuntimeError):
    """Raised when vsock handshake or framing fails."""


async def send_vsock_request(
    vsock_uds_path: Path,
    guest_port: int,
    payload: dict[str, Any],
    timeout_s: float,
) -> dict[str, Any]:
    """Connect to guest over Firecracker's vsock UDS proxy and exchange a JSON frame."""
    open_unix = getattr(asyncio, "open_unix_connection", None)
    if open_unix is None:
        raise VsockError("Unix domain sockets are not supported on this platform")

    async def _exchange() -> dict[str, Any]:
        reader, writer = await open_unix(str(vsock_uds_path))
        try:
            # Firecracker vsock host-initiated handshake: "CONNECT <port>\n" -> "OK <port>\n"
            writer.write(f"CONNECT {guest_port}\n".encode("ascii"))
            await writer.drain()

            ack = await reader.readline()
            if not ack.startswith(b"OK "):
                raise VsockError(f"Unexpected vsock handshake response: {ack!r}")

            encoded = json.dumps(payload).encode("utf-8")
            writer.write(struct.pack(">I", len(encoded)) + encoded)
            await writer.drain()

            header = await reader.readexactly(4)
            (resp_len,) = struct.unpack(">I", header)
            if resp_len > MAX_FRAME_BYTES:
                raise VsockError(f"Response frame exceeds limit: {resp_len} bytes")

            body = await reader.readexactly(resp_len)
            return json.loads(body.decode("utf-8"))
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()

    return await asyncio.wait_for(_exchange(), timeout=timeout_s)


async def wait_for_guest_ready(
    vsock_uds_path: Path,
    guest_port: int,
    timeout_s: float = 5.0,
    poll_interval_s: float = 0.02,
) -> None:
    """Poll the guest vsock agent with ping requests until it responds or times out."""
    deadline = time.monotonic() + timeout_s
    last_err: Exception | None = None

    while time.monotonic() < deadline:
        remaining = max(0.05, deadline - time.monotonic())
        try:
            resp = await send_vsock_request(
                vsock_uds_path=vsock_uds_path,
                guest_port=guest_port,
                payload={"action": "ping"},
                timeout_s=min(0.5, remaining),
            )
            if resp.get("status") == "ok":
                return
        except Exception as exc:
            last_err = exc
        await asyncio.sleep(poll_interval_s)

    raise TimeoutError(f"Guest vsock agent not ready within {timeout_s}s: {last_err}")
