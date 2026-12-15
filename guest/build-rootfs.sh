#!/usr/bin/env bash
# Builds a minimal ext4 rootfs image for Micro-Boxes containing:
#   - Alpine Linux minirootfs (x86_64)
#   - Python 3, bash, git, coreutils
#   - /sbin/init + /opt/microbox/agent.py (vsock runner)
#
# Usage (run as root on Linux host):
#   sudo ./guest/build-rootfs.sh /var/lib/microboxes/rootfs.ext4

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUTPUT_IMG="${1:-/var/lib/microboxes/rootfs.ext4}"
ALPINE_VERSION="${ALPINE_VERSION:-3.21.3}"
ALPINE_MINOR="${ALPINE_VERSION%.*}"
ROOTFS_SIZE_MB="${ROOTFS_SIZE_MB:-256}"

ARCH="$(uname -m)"
ALPINE_TARBALL="alpine-minirootfs-${ALPINE_VERSION}-${ARCH}.tar.gz"
ALPINE_URL="https://dl-cdn.alpinelinux.org/alpine/v${ALPINE_MINOR}/releases/${ARCH}/${ALPINE_TARBALL}"

WORK_DIR="$(mktemp -d)"
ROOT_DIR="${WORK_DIR}/rootfs"
trap 'rm -rf "$WORK_DIR"' EXIT

mkdir -p "$ROOT_DIR" "$(dirname "$OUTPUT_IMG")"

echo "==> Downloading Alpine ${ALPINE_VERSION} minirootfs (${ARCH})..."
curl -fsSL "$ALPINE_URL" -o "${WORK_DIR}/${ALPINE_TARBALL}"
tar -xzf "${WORK_DIR}/${ALPINE_TARBALL}" -C "$ROOT_DIR"

echo "==> Installing Python 3, bash, and git into rootfs..."
cp /etc/resolv.conf "${ROOT_DIR}/etc/resolv.conf"
chroot "$ROOT_DIR" /sbin/apk add --no-cache python3 bash git ca-certificates
rm -f "${ROOT_DIR}/etc/resolv.conf"

echo "==> Installing Micro-Boxes init and vsock agent..."
mkdir -p "${ROOT_DIR}/opt/microbox"
install -m 0755 "${SCRIPT_DIR}/init" "${ROOT_DIR}/sbin/init"
install -m 0755 "${SCRIPT_DIR}/agent.py" "${ROOT_DIR}/opt/microbox/agent.py"

echo "==> Creating ext4 image (${ROOTFS_SIZE_MB} MiB) at ${OUTPUT_IMG}..."
truncate -s "${ROOTFS_SIZE_MB}M" "$OUTPUT_IMG"
mke2fs -t ext4 -d "$ROOT_DIR" -F "$OUTPUT_IMG"

echo "==> Rootfs build complete: ${OUTPUT_IMG}"
