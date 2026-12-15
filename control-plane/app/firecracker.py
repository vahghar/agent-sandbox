"""Firecracker UDS REST client and microVM lifecycle orchestrator."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from app.config import Settings
from app.vsock_client import send_vsock_request, wait_for_guest_ready

logger = logging.getLogger("microboxes.firecracker")


@dataclass
class SandboxSession:
    """A running, persistent Firecracker microVM session."""

    vm_id: str
    vm_dir: Path
    vsock_path: Path
    proc: asyncio.subprocess.Process
    vcpu_count: int
    mem_size_mib: int
    boot_ms: float
    created_at: float
    restored_from_snapshot: bool
    exec_count: int = 0
    lock: asyncio.Lock = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.lock is None:
            self.lock = asyncio.Lock()


@dataclass(frozen=True)
class ExecutionResult:
    """Result returned from a single microVM execution."""

    vm_id: str
    stdout: str
    stderr: str
    exit_code: int
    boot_ms: float
    exec_ms: float
    timed_out: bool
    restored_from_snapshot: bool


class FirecrackerAPIError(RuntimeError):
    """Raised when Firecracker's local UDS REST API returns a non-2xx response."""


class FirecrackerUDSClient:
    """Async HTTP client talking to Firecracker over its Unix Domain Socket."""

    def __init__(self, api_sock_path: Path) -> None:
        self._transport = httpx.AsyncHTTPTransport(uds=str(api_sock_path))
        self._client = httpx.AsyncClient(transport=self._transport, base_url="http://localhost", timeout=5.0)

    async def __aenter__(self) -> FirecrackerUDSClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.close()

    async def close(self) -> None:
        await self._client.aclose()

    async def _request(self, method: str, path: str, json_body: dict[str, Any]) -> None:
        resp = await self._client.request(method, path, json=json_body)
        if resp.status_code >= 400:
            raise FirecrackerAPIError(f"{method} {path} failed ({resp.status_code}): {resp.text}")

    async def set_machine_config(self, vcpu_count: int, mem_size_mib: int) -> None:
        await self._request(
            "PUT",
            "/machine-config",
            {"vcpu_count": vcpu_count, "mem_size_mib": mem_size_mib, "smt": False},
        )

    async def set_boot_source(self, kernel_path: Path, boot_args: str) -> None:
        await self._request(
            "PUT",
            "/boot-source",
            {"kernel_image_path": str(kernel_path), "boot_args": boot_args},
        )

    async def set_rootfs(self, rootfs_path: Path) -> None:
        await self._request(
            "PUT",
            "/drives/rootfs",
            {
                "drive_id": "rootfs",
                "path_on_host": str(rootfs_path),
                "is_root_device": True,
                "is_read_only": False,
            },
        )

    async def set_vsock(self, guest_cid: int, uds_path: Path) -> None:
        await self._request(
            "PUT",
            "/vsock",
            {"guest_cid": guest_cid, "uds_path": str(uds_path)},
        )

    async def start_instance(self) -> None:
        await self._request("PUT", "/actions", {"action_type": "InstanceStart"})

    async def pause_instance(self) -> None:
        await self._request("PATCH", "/vm", {"state": "Paused"})

    async def resume_instance(self) -> None:
        await self._request("PATCH", "/vm", {"state": "Resumed"})

    async def create_snapshot(self, vmstate_path: Path, mem_path: Path) -> None:
        await self._request(
            "PUT",
            "/snapshot/create",
            {
                "snapshot_type": "Full",
                "snapshot_path": str(vmstate_path),
                "mem_file_path": str(mem_path),
            },
        )

    async def load_snapshot(self, vmstate_path: Path, mem_path: Path, resume: bool = True) -> None:
        await self._request(
            "PUT",
            "/snapshot/load",
            {
                "snapshot_path": str(vmstate_path),
                "mem_backend": {"backend_path": str(mem_path), "backend_type": "File"},
                "enable_diff_snapshots": False,
                "resume_vm": resume,
            },
        )


async def _wait_for_socket(sock_path: Path, timeout_s: float = 3.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if sock_path.exists():
            return
        await asyncio.sleep(0.01)
    raise TimeoutError(f"Firecracker API socket {sock_path} did not appear within {timeout_s}s")


async def _terminate_process(proc: asyncio.subprocess.Process | None) -> None:
    """Guarantee process termination with SIGKILL so zero orphan processes remain."""
    if proc is None or proc.returncode is not None:
        return
    with contextlib.suppress(ProcessLookupError):
        proc.kill()
    with contextlib.suppress(Exception):
        await asyncio.wait_for(proc.wait(), timeout=2.0)


def _clone_rootfs(src: Path, dst: Path) -> None:
    """Copy rootfs to per-VM run directory (uses CoW reflink if filesystem supports it)."""
    shutil.copyfile(src, dst)


class SandboxManager:
    """Orchestrates isolated, disposable Firecracker microVM executions."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._semaphore = asyncio.Semaphore(settings.max_concurrent_vms)
        self._active_vms: set[str] = set()
        self._sessions: dict[str, SandboxSession] = {}

    @property
    def active_vm_count(self) -> int:
        return len(self._active_vms) + len(self._sessions)

    def has_base_snapshot(self) -> bool:
        vmstate = self.settings.snapshot_dir / "vmstate.bin"
        mem = self.settings.snapshot_dir / "mem.bin"
        rootfs = self.settings.snapshot_dir / "rootfs.ext4"
        return vmstate.exists() and mem.exists() and rootfs.exists()

    async def execute(
        self,
        code: str,
        language: str = "python",
        timeout_s: float | None = None,
        stdin: str | None = None,
    ) -> ExecutionResult:
        """Boot (or restore) a microVM, execute code over vsock, and guarantee teardown."""
        effective_timeout = min(
            timeout_s if timeout_s is not None else self.settings.default_timeout_s,
            self.settings.max_timeout_s,
        )
        vm_id = uuid.uuid4().hex[:12]
        vm_dir = self.settings.run_dir / vm_id
        vm_dir.mkdir(parents=True, exist_ok=True)

        api_sock = vm_dir / "firecracker.sock"
        vsock_uds = vm_dir / "vsock.sock"
        vm_rootfs = vm_dir / "rootfs.ext4"

        proc: asyncio.subprocess.Process | None = None
        restored = False
        boot_ms = 0.0

        async with self._semaphore:
            self._active_vms.add(vm_id)
            try:
                use_snap = self.settings.use_snapshots and self.has_base_snapshot()
                source_rootfs = (
                    self.settings.snapshot_dir / "rootfs.ext4" if use_snap else self.settings.rootfs_path
                )
                await asyncio.to_thread(_clone_rootfs, source_rootfs, vm_rootfs)

                boot_start = time.perf_counter()
                proc = await asyncio.create_subprocess_exec(
                    str(self.settings.firecracker_bin),
                    "--api-sock",
                    str(api_sock),
                    "--id",
                    vm_id,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                    start_new_session=True,
                )
                await _wait_for_socket(api_sock, timeout_s=self.settings.boot_timeout_s)

                async with FirecrackerUDSClient(api_sock) as fc:
                    if use_snap:
                        # Symlink snapshot vsock path expected by vmstate if needed, or load directly
                        await fc.load_snapshot(
                            vmstate_path=self.settings.snapshot_dir / "vmstate.bin",
                            mem_path=self.settings.snapshot_dir / "mem.bin",
                            resume=True,
                        )
                        restored = True
                        snap_vsock = self.settings.snapshot_dir / "vsock.sock"
                        active_vsock = snap_vsock if snap_vsock.exists() else vsock_uds
                    else:
                        await fc.set_machine_config(self.settings.vcpu_count, self.settings.mem_size_mib)
                        await fc.set_boot_source(
                            self.settings.kernel_path,
                            "console=ttyS0 reboot=k panic=1 pci=off quiet init=/sbin/init",
                        )
                        await fc.set_rootfs(vm_rootfs)
                        await fc.set_vsock(self.settings.guest_cid, vsock_uds)
                        await fc.start_instance()
                        active_vsock = vsock_uds

                await wait_for_guest_ready(
                    active_vsock,
                    self.settings.vsock_port,
                    timeout_s=self.settings.boot_timeout_s,
                )
                boot_ms = round((time.perf_counter() - boot_start) * 1000.0, 2)

                try:
                    resp = await send_vsock_request(
                        vsock_uds_path=active_vsock,
                        guest_port=self.settings.vsock_port,
                        payload={
                            "action": "exec",
                            "language": language,
                            "code": code,
                            "timeout_s": effective_timeout,
                            "stdin": stdin,
                        },
                        timeout_s=effective_timeout + 1.0,
                    )
                    return ExecutionResult(
                        vm_id=vm_id,
                        stdout=str(resp.get("stdout", "")),
                        stderr=str(resp.get("stderr", "")),
                        exit_code=int(resp.get("exit_code", 0)),
                        boot_ms=boot_ms,
                        exec_ms=float(resp.get("exec_ms", 0.0)),
                        timed_out=bool(resp.get("timed_out", False)),
                        restored_from_snapshot=restored,
                    )
                except TimeoutError:
                    return ExecutionResult(
                        vm_id=vm_id,
                        stdout="",
                        stderr=f"Host wall-clock timeout exceeded ({effective_timeout:.1f}s)",
                        exit_code=124,
                        boot_ms=boot_ms,
                        exec_ms=round(effective_timeout * 1000.0, 2),
                        timed_out=True,
                        restored_from_snapshot=restored,
                    )
            finally:
                await _terminate_process(proc)
                self._active_vms.discard(vm_id)
                shutil.rmtree(vm_dir, ignore_errors=True)

    async def create_base_snapshot(self) -> Path:
        """Boot a clean microVM, wait for vsock readiness, pause, and save a base snapshot."""
        snap_dir = self.settings.snapshot_dir
        snap_dir.mkdir(parents=True, exist_ok=True)
        vm_dir = self.settings.run_dir / f"snap_{uuid.uuid4().hex[:8]}"
        vm_dir.mkdir(parents=True, exist_ok=True)

        api_sock = vm_dir / "firecracker.sock"
        vsock_uds = snap_dir / "vsock.sock"
        if vsock_uds.exists():
            os.unlink(vsock_uds)

        snap_rootfs = snap_dir / "rootfs.ext4"
        shutil.copyfile(self.settings.rootfs_path, snap_rootfs)

        proc: asyncio.subprocess.Process | None = None
        try:
            proc = await asyncio.create_subprocess_exec(
                str(self.settings.firecracker_bin),
                "--api-sock",
                str(api_sock),
                "--id",
                "snapshot-builder",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True,
            )
            await _wait_for_socket(api_sock, timeout_s=self.settings.boot_timeout_s)

            async with FirecrackerUDSClient(api_sock) as fc:
                await fc.set_machine_config(self.settings.vcpu_count, self.settings.mem_size_mib)
                await fc.set_boot_source(
                    self.settings.kernel_path,
                    "console=ttyS0 reboot=k panic=1 pci=off quiet init=/sbin/init",
                )
                await fc.set_rootfs(snap_rootfs)
                await fc.set_vsock(self.settings.guest_cid, vsock_uds)
                await fc.start_instance()

                await wait_for_guest_ready(
                    vsock_uds,
                    self.settings.vsock_port,
                    timeout_s=self.settings.boot_timeout_s,
                )
                await fc.pause_instance()
                await fc.create_snapshot(
                    vmstate_path=snap_dir / "vmstate.bin",
                    mem_path=snap_dir / "mem.bin",
                )

            logger.info("Base snapshot created", extra={"snapshot_dir": str(snap_dir)})
            return snap_dir
        finally:
            await _terminate_process(proc)
            shutil.rmtree(vm_dir, ignore_errors=True)

    async def create_sandbox(
        self,
        vcpu_count: int | None = None,
        mem_size_mib: int | None = None,
    ) -> SandboxSession:
        """Boot a persistent microVM and keep it alive until destroyed."""
        if self.active_vm_count >= self.settings.max_concurrent_vms:
            raise RuntimeError(f"Concurrency limit reached ({self.settings.max_concurrent_vms} active VMs)")

        vcpus = vcpu_count or self.settings.vcpu_count
        mem_mib = mem_size_mib or self.settings.mem_size_mib
        vm_id = uuid.uuid4().hex[:12]
        vm_dir = self.settings.run_dir / vm_id
        vm_dir.mkdir(parents=True, exist_ok=True)

        api_sock = vm_dir / "firecracker.sock"
        vsock_uds = vm_dir / "vsock.sock"
        vm_rootfs = vm_dir / "rootfs.ext4"

        proc: asyncio.subprocess.Process | None = None
        try:
            await asyncio.to_thread(_clone_rootfs, self.settings.rootfs_path, vm_rootfs)
            boot_start = time.perf_counter()
            proc = await asyncio.create_subprocess_exec(
                str(self.settings.firecracker_bin),
                "--api-sock",
                str(api_sock),
                "--id",
                vm_id,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True,
            )
            await _wait_for_socket(api_sock, timeout_s=self.settings.boot_timeout_s)

            async with FirecrackerUDSClient(api_sock) as fc:
                await fc.set_machine_config(vcpus, mem_mib)
                await fc.set_boot_source(
                    self.settings.kernel_path,
                    "console=ttyS0 reboot=k panic=1 pci=off quiet init=/sbin/init",
                )
                await fc.set_rootfs(vm_rootfs)
                await fc.set_vsock(self.settings.guest_cid, vsock_uds)
                await fc.start_instance()

            await wait_for_guest_ready(
                vsock_uds,
                self.settings.vsock_port,
                timeout_s=self.settings.boot_timeout_s,
            )
            boot_ms = round((time.perf_counter() - boot_start) * 1000.0, 2)
            session = SandboxSession(
                vm_id=vm_id,
                vm_dir=vm_dir,
                vsock_path=vsock_uds,
                proc=proc,
                vcpu_count=vcpus,
                mem_size_mib=mem_mib,
                boot_ms=boot_ms,
                created_at=time.time(),
                restored_from_snapshot=False,
            )
            self._sessions[vm_id] = session
            return session
        except Exception:
            await _terminate_process(proc)
            shutil.rmtree(vm_dir, ignore_errors=True)
            raise

    def list_sandboxes(self) -> list[SandboxSession]:
        """Return all active persistent microVM sessions."""
        return list(self._sessions.values())

    async def execute_in_sandbox(
        self,
        vm_id: str,
        code: str,
        language: str = "python",
        timeout_s: float | None = None,
        stdin: str | None = None,
    ) -> ExecutionResult:
        """Execute code inside an existing persistent microVM."""
        session = self._sessions.get(vm_id)
        if session is None:
            raise KeyError(vm_id)

        effective_timeout = min(
            timeout_s if timeout_s is not None else self.settings.default_timeout_s,
            self.settings.max_timeout_s,
        )

        async with session.lock:
            try:
                resp = await send_vsock_request(
                    vsock_uds_path=session.vsock_path,
                    guest_port=self.settings.vsock_port,
                    payload={
                        "action": "exec",
                        "language": language,
                        "code": code,
                        "timeout_s": effective_timeout,
                        "stdin": stdin,
                    },
                    timeout_s=effective_timeout + 1.0,
                )
                session.exec_count += 1
                return ExecutionResult(
                    vm_id=vm_id,
                    stdout=str(resp.get("stdout", "")),
                    stderr=str(resp.get("stderr", "")),
                    exit_code=int(resp.get("exit_code", 0)),
                    boot_ms=0.0,
                    exec_ms=float(resp.get("exec_ms", 0.0)),
                    timed_out=bool(resp.get("timed_out", False)),
                    restored_from_snapshot=False,
                )
            except TimeoutError:
                return ExecutionResult(
                    vm_id=vm_id,
                    stdout="",
                    stderr=f"Host wall-clock timeout exceeded ({effective_timeout:.1f}s)",
                    exit_code=124,
                    boot_ms=0.0,
                    exec_ms=round(effective_timeout * 1000.0, 2),
                    timed_out=True,
                    restored_from_snapshot=False,
                )

    async def destroy_sandbox(self, vm_id: str) -> bool:
        """Kill a persistent microVM and clean up its files."""
        session = self._sessions.pop(vm_id, None)
        if session is None:
            return False
        await _terminate_process(session.proc)
        shutil.rmtree(session.vm_dir, ignore_errors=True)
        return True

    async def destroy_all_sandboxes(self) -> None:
        """Terminate all persistent microVMs (called on server shutdown)."""
        for vm_id in list(self._sessions.keys()):
            await self.destroy_sandbox(vm_id)
