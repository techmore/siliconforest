#!/bin/bash
# SPDX-License-Identifier: MIT
# Guest sound in QEMU, captured and measured (no M1, no bench, no sound device on either side): one
# boot of the arm64 `virt` image with the audio server and tools of this tree, sfpcmcap and ../guest/
# qemu-sysaudio-capture.sh, which is typed at the root shell. See that script for what it shows.
# Usage: sa_qemu_capture.sh [name, default sa-capture]  -> runs/qemu-dev/<name>/{serial.log,result.json}
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd); ROOT=$(cd "$HERE/../../../.." && pwd); cd "$ROOT"
Q=integrations/siliconforest/qemu-dev
NAME=${1:-sa-capture}
case "$NAME" in .|..|*[!A-Za-z0-9._-]*|'') echo "name: letters, digits, . _ - only" >&2; exit 2;; esac
OUT=runs/qemu-dev/$NAME; mkdir -p "$OUT"
CAP=$(nix-build --extra-experimental-features 'nix-command flakes' --no-out-link "$HERE/build-sfpcmcap.nix")
python3 -B "$Q/qd_image.py" --output "$OUT/disk.img" --file "$CAP/usr/bin/sfpcmcap=/usr/bin/sfpcmcap" \
  --file "$HERE/guest/qemu-sysaudio-capture.sh=/usr/bin/qemu-sysaudio-capture" > "$OUT/image.json"
rc=0
python3 -B "$Q/qd_run.py" --image "$OUT/disk.img" --out "$OUT" --command /usr/bin/qemu-sysaudio-capture \
  --begin SFQC_BEGIN --end SFQC_END --passed SFQC_PASS --up SFQC_BEGIN --shot-every 0 --timeout "${SA_TIMEOUT:-600}" || rc=$?
grep -a -E '^SFQC_(OUT sfpcmcap|FAIL|FAILED|PASS)' "$OUT/serial.log" | tr -d '\r' || true
rm -f "$OUT/disk.img"
exit $rc
