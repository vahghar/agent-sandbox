"""FastAPI Control Plane for Micro-Boxes."""

from __future__ import annotations

import secrets
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.config import Settings
from app.firecracker import SandboxManager
from app.telemetry import configure_logging


class ExecuteRequest(BaseModel):
    """Payload for POST /v1/execute."""

    code: str = Field(..., min_length=1, max_length=512_000)
    language: Literal["python", "bash", "sh"] = "python"
    timeout_s: float = Field(default=5.0, ge=0.1, le=30.0)
    stdin: str | None = Field(default=None, max_length=256_000)


class ExecuteResponse(BaseModel):
    """Execution output and lifecycle timing metrics."""

    request_id: str
    vm_id: str
    stdout: str
    stderr: str
    exit_code: int
    boot_ms: float
    exec_ms: float
    timed_out: bool
    restored_from_snapshot: bool


class HealthResponse(BaseModel):
    """Control plane health and capacity status."""

    status: str
    active_vms: int
    max_concurrent_vms: int
    snapshot_ready: bool


class CreateSandboxRequest(BaseModel):
    """Optional machine configuration when creating a persistent microVM."""

    vcpu_count: int = Field(default=1, ge=1, le=4)
    mem_size_mib: int = Field(default=128, ge=64, le=1024)


class SandboxInfo(BaseModel):
    """Metadata for a running persistent microVM."""

    vm_id: str
    vcpu_count: int
    mem_size_mib: int
    boot_ms: float
    created_at: float
    exec_count: int


def create_app(settings: Settings | None = None, manager: SandboxManager | None = None) -> FastAPI:
    """Application factory for Micro-Boxes Control Plane."""
    cfg = settings or Settings()
    logger = configure_logging(cfg.log_level)
    sandbox_manager = manager or SandboxManager(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        cfg.run_dir.mkdir(parents=True, exist_ok=True)
        app.state.settings = cfg
        app.state.manager = sandbox_manager
        logger.info(
            "Control plane started",
            extra={"max_concurrent_vms": cfg.max_concurrent_vms, "use_snapshots": cfg.use_snapshots},
        )
        yield
        await sandbox_manager.destroy_all_sandboxes()
        logger.info("Control plane shutting down")

    app = FastAPI(
        title="Micro-Boxes Control Plane",
        version="0.1.0",
        lifespan=lifespan,
    )

    def verify_api_key(
        authorization: str | None = Header(default=None),
        x_api_key: str | None = Header(default=None),
    ) -> None:
        if not cfg.api_keys:
            return
        token = x_api_key
        if not token and authorization and authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
        if not token or not any(secrets.compare_digest(token, valid) for valid in cfg.api_keys):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing API key",
            )

    @app.get("/", response_class=HTMLResponse)
    async def ui() -> HTMLResponse:
        html_path = Path(__file__).parent / "static" / "index.html"
        return HTMLResponse(html_path.read_text(encoding="utf-8"))

    @app.get("/health", response_model=HealthResponse)
    async def health(request: Request) -> HealthResponse:
        mgr: SandboxManager = request.app.state.manager
        return HealthResponse(
            status="ok",
            active_vms=mgr.active_vm_count,
            max_concurrent_vms=cfg.max_concurrent_vms,
            snapshot_ready=mgr.has_base_snapshot(),
        )

    @app.post(
        "/v1/execute",
        response_model=ExecuteResponse,
        dependencies=[Depends(verify_api_key)],
    )
    async def execute_code(payload: ExecuteRequest, request: Request) -> ExecuteResponse:
        request_id = uuid.uuid4().hex
        mgr: SandboxManager = request.app.state.manager

        result = await mgr.execute(
            code=payload.code,
            language=payload.language,
            timeout_s=payload.timeout_s,
            stdin=payload.stdin,
        )

        logger.info(
            "Execution completed",
            extra={
                "request_id": request_id,
                "vm_id": result.vm_id,
                "language": payload.language,
                "exit_code": result.exit_code,
                "boot_ms": result.boot_ms,
                "exec_ms": result.exec_ms,
                "timed_out": result.timed_out,
                "restored_from_snapshot": result.restored_from_snapshot,
            },
        )

        return ExecuteResponse(
            request_id=request_id,
            vm_id=result.vm_id,
            stdout=result.stdout,
            stderr=result.stderr,
            exit_code=result.exit_code,
            boot_ms=result.boot_ms,
            exec_ms=result.exec_ms,
            timed_out=result.timed_out,
            restored_from_snapshot=result.restored_from_snapshot,
        )

    @app.post(
        "/v1/sandboxes",
        response_model=SandboxInfo,
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(verify_api_key)],
    )
    async def create_sandbox(payload: CreateSandboxRequest, request: Request) -> SandboxInfo:
        mgr: SandboxManager = request.app.state.manager
        try:
            session = await mgr.create_sandbox(
                vcpu_count=payload.vcpu_count,
                mem_size_mib=payload.mem_size_mib,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
        return SandboxInfo(
            vm_id=session.vm_id,
            vcpu_count=session.vcpu_count,
            mem_size_mib=session.mem_size_mib,
            boot_ms=session.boot_ms,
            created_at=session.created_at,
            exec_count=session.exec_count,
        )

    @app.get(
        "/v1/sandboxes",
        response_model=list[SandboxInfo],
        dependencies=[Depends(verify_api_key)],
    )
    async def list_sandboxes(request: Request) -> list[SandboxInfo]:
        mgr: SandboxManager = request.app.state.manager
        return [
            SandboxInfo(
                vm_id=s.vm_id,
                vcpu_count=s.vcpu_count,
                mem_size_mib=s.mem_size_mib,
                boot_ms=s.boot_ms,
                created_at=s.created_at,
                exec_count=s.exec_count,
            )
            for s in mgr.list_sandboxes()
        ]

    @app.post(
        "/v1/sandboxes/{vm_id}/execute",
        response_model=ExecuteResponse,
        dependencies=[Depends(verify_api_key)],
    )
    async def execute_in_sandbox(
        vm_id: str,
        payload: ExecuteRequest,
        request: Request,
    ) -> ExecuteResponse:
        request_id = uuid.uuid4().hex
        mgr: SandboxManager = request.app.state.manager
        try:
            result = await mgr.execute_in_sandbox(
                vm_id=vm_id,
                code=payload.code,
                language=payload.language,
                timeout_s=payload.timeout_s,
                stdin=payload.stdin,
            )
        except KeyError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Sandbox {vm_id} not found") from exc

        return ExecuteResponse(
            request_id=request_id,
            vm_id=result.vm_id,
            stdout=result.stdout,
            stderr=result.stderr,
            exit_code=result.exit_code,
            boot_ms=result.boot_ms,
            exec_ms=result.exec_ms,
            timed_out=result.timed_out,
            restored_from_snapshot=result.restored_from_snapshot,
        )

    @app.delete(
        "/v1/sandboxes/{vm_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        dependencies=[Depends(verify_api_key)],
    )
    async def delete_sandbox(vm_id: str, request: Request) -> None:
        mgr: SandboxManager = request.app.state.manager
        deleted = await mgr.destroy_sandbox(vm_id)
        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Sandbox {vm_id} not found")

    return app


app = create_app()
