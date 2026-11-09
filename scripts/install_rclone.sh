#!/usr/bin/env bash
# Install a recent rclone binary for the MEGA upload step.
#
# The self-hosted runner is ARM64, but this also handles x86_64 so the workflow
# keeps working if the runner is replaced. If rclone is already on PATH, the
# script is a no-op.
set -euo pipefail

if command -v rclone >/dev/null 2>&1; then
  echo "rclone already installed: $(rclone version | head -n 1)"
  exit 0
fi
if [ -x "${HOME}/.local/bin/rclone" ]; then
  echo "rclone already installed: $("${HOME}/.local/bin/rclone" version | head -n 1)"
  exit 0
fi

case "$(uname -s)" in
  Linux) ;;
  *)
    echo "install_rclone.sh only supports Linux." >&2
    exit 1
    ;;
esac

case "$(uname -m)" in
  aarch64|arm64) arch="arm64" ;;
  x86_64|amd64) arch="amd64" ;;
  *)
    echo "Unsupported architecture: $(uname -m)" >&2
    exit 1
    ;;
esac

tmp_dir="$(mktemp -d)"
trap 'rm -rf "$tmp_dir"' EXIT

url="https://downloads.rclone.org/rclone-current-linux-${arch}.zip"
echo "Downloading ${url}"
if command -v curl >/dev/null 2>&1; then
  curl -fsSL "$url" -o "$tmp_dir/rclone.zip"
elif command -v wget >/dev/null 2>&1; then
  wget -qO "$tmp_dir/rclone.zip" "$url"
else
  echo "curl or wget is required to download rclone." >&2
  exit 1
fi

python3 -m zipfile -e "$tmp_dir/rclone.zip" "$tmp_dir/unpacked"
rclone_bin="$(find "$tmp_dir/unpacked" -type f -name rclone | head -n 1)"
if [ -z "$rclone_bin" ]; then
  echo "The rclone archive did not contain a binary." >&2
  exit 1
fi

dest_dir="${RCLONE_INSTALL_DIR:-/usr/local/bin}"
if [ ! -d "$dest_dir" ] || [ ! -w "$dest_dir" ]; then
  dest_dir="${HOME}/.local/bin"
fi
mkdir -p "$dest_dir"
install -m 0755 "$rclone_bin" "$dest_dir/rclone"

echo "Installed rclone to ${dest_dir}/rclone"
"${dest_dir}/rclone" version | head -n 1
if ! command -v rclone >/dev/null 2>&1; then
  echo "Add ${dest_dir} to PATH to call rclone directly." >&2
fi
