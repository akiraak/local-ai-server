#!/usr/bin/env bash
# local-ai-server の窓口を、ユーザーの systemd に入れる。
#   systemd/install.sh              入れて起こす(入れ直しも同じ)
#   systemd/install.sh --uninstall  止めて外す
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
dest="$HOME/.config/systemd/user"
unit=local-ai-server.service

if [[ "${1:-}" == "--uninstall" ]]; then
  systemctl --user disable --now "$unit" || true
  rm -f "$dest/$unit"
  systemctl --user daemon-reload
  echo "外した: $unit"
  exit 0
fi

# ユニットは %h で書いてあるので、クローンは ~/local-ai-server にあるものとする
if [[ "$here" != "$HOME/local-ai-server/systemd" ]]; then
  echo "クローンが ~/local-ai-server に無い($here)。ユニットのパスを直してから入れる" >&2
  exit 1
fi
if [[ "$(loginctl show-user "$USER" -p Linger --value 2>/dev/null)" != "yes" ]]; then
  echo "注意: linger が無効。誰もログインしていないと上がらない(sudo loginctl enable-linger $USER)" >&2
fi

mkdir -p "$dest"
install -m 644 "$here/$unit" "$dest/$unit"
systemctl --user daemon-reload
systemctl --user enable "$unit"
systemctl --user restart "$unit"
systemctl --user --no-pager status "$unit" | grep -E '●|Active:' || true
