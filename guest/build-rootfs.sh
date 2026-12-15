#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUTPUT_IMG="${1:-/var/lib/microboxes/rootfs.ext4}"
ALPINE_URL="https://dl-cdn.alpinelinux.org/alpine/v3.21/releases/x86_64/alpine-minirootfs-3.21.3-x86_64.tar.gz"

WORK_DIR="$(mktemp -d)"
ROOT_DIR="${WORK_DIR}/rootfs"
trap 'rm -rf "$WORK_DIR"' EXIT

mkdir -p "$ROOT_DIR" "$(dirname "$OUTPUT_IMG")"

curl -fsSL "$ALPINE_URL" -o "${WORK_DIR}/alpine.tar.gz"
tar -xzf "${WORK_DIR}/alpine.tar.gz" -C "$ROOT_DIR"

cp /etc/resolv.conf "${ROOT_DIR}/etc/resolv.conf"
chroot "$ROOT_DIR" /sbin/apk add --no-cache python3 bash git
rm -f "${ROOT_DIR}/etc/resolv.conf"

mkdir -p "${ROOT_DIR}/opt/microbox"
install -m 0755 "${SCRIPT_DIR}/init" "${ROOT_DIR}/sbin/init"
install -m 0755 "${SCRIPT_DIR}/agent.py" "${ROOT_DIR}/opt/microbox/agent.py"

truncate -s 256M "$OUTPUT_IMG"
mke2fs -t ext4 -d "$ROOT_DIR" -F "$OUTPUT_IMG"
echo "Built $OUTPUT_IMG"
