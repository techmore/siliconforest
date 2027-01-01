#!/bin/bash
# Bring the M1 back to verified Linux after chained boots (tools/pcie_iterate.sh PCIE_CHAIN=1)
# left it in the m1n1 proxy: one external reset, then a new Linux boot checked against the
# chain's baseline, by the bring-up controller's --return-only mode on the M5. With nothing
# pending it only checks that Linux is up. The bench keeper runs this by itself (tools/bench.py);
# by hand: tools/bench.sh run tools/m1_return_linux.sh
set -euo pipefail
ROOT=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
# This path is embedded in privileged remote commands.
[[ ${SF_J293_WORK:-} =~ ^/Users/[a-zA-Z0-9_-]+/darwin-lab-firstboot-007$ ]] || { echo "Set the reviewed SF_J293_WORK path" >&2; exit 2; }
W=${SF_J293_WORK}
SSH="ssh -o BatchMode=yes"
M5=${SF_J293_CONTROLLER:?set J293 controller}
tar -C "$ROOT/runs/m1-desktop-010/pcie-m2-host-001" --exclude=__pycache__ -cf - lab | $SSH $M5 "sudo -n sh -c 'rm -rf $W/lab-bench-return && mkdir -m 700 $W/lab-bench-return && tar -xf - -C $W/lab-bench-return --strip-components 1 && chown -R root:staff $W/lab-bench-return'"
OUT=$($SSH -o ServerAliveInterval=15 $M5 "sudo -n sh -c 'cd $W/lab-bench-return && exec caffeinate -dimsu $W/venv/bin/python -B tools/m1_bringup_cycle.py --execute --confirm-recovery J293_RECOVERY_READY --return-only --private-root $W/pcie-m2-cycles'" | tail -1) || true
echo "$OUT"
case "$OUT" in *'"linux_verified": true'*) exit 0;; esac
exit 1
