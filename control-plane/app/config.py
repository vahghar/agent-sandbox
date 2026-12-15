"""Configuration for the Micro-Boxes FastAPI Control Plane."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables prefixed with MICROBOX_."""

    model_config = SettingsConfigDict(env_prefix="MICROBOX_", env_file=".env", extra="ignore")

    firecracker_bin: Path = Path("/usr/local/bin/firecracker")
    kernel_path: Path = Path("/var/lib/microboxes/vmlinux")
    rootfs_path: Path = Path("/var/lib/microboxes/rootfs.ext4")
    snapshot_dir: Path = Path("/var/lib/microboxes/snapshots")
    run_dir: Path = Path("/var/lib/microboxes/runs")

    api_keys: list[str] = Field(default_factory=list)
    vcpu_count: int = 1
    mem_size_mib: int = 128
    vsock_port: int = 5252
    guest_cid: int = 3

    max_concurrent_vms: int = 8
    default_timeout_s: float = 5.0
    max_timeout_s: float = 30.0
    boot_timeout_s: float = 5.0
    use_snapshots: bool = True
    log_level: str = "INFO"
