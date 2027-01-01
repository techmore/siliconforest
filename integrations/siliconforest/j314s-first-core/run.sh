#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Write the trace, then run every test. One guest at a time. From this directory on AArch64 Linux:
#   nix-shell --pure --keep SF_LOADER ../t6000-loader/shell.nix --run './run.sh RESULTS REPORT_DIRECTORY'
# SF_LOADER is loader.o from ../t6000-stage/aura-loader.nix. RESULTS holds queries-* and compact.ext4.
# REPORT_DIRECTORY must be new.
set -euo pipefail
umask 077
ulimit -c 0
: "${SF_LOADER:?}"
results=$(realpath "$1")
export SF_KERNEL=$results/queries-kernel/System/Library/Kernels/kernel.development.t6000
export SF_KC=$results/queries-kc/kernel SF_ROOT=$results/compact.ext4
export SF_REPLAY=$results/queries-replay/summary.json SF_BOOT=$results/queries-boot.json
mkdir -m 700 "$2"
out=$(realpath "$2")
cd "$(dirname "$0")"
code=0
if python3 -B first_core.py "$SF_KERNEL" "$SF_KC" "$SF_ROOT" "$SF_REPLAY" "$out/trace.json" > "$out/trace.log" 2>&1 &&
   [[ -s $out/trace.json ]]; then
  echo "ok   trace"
else
  echo "FAIL trace, see $out/trace.log"; code=1
fi
want=$(grep -c '^    def test_' test_first_core.py)
# The tests count only when the log says every one of them ran and passed.
if python3 -B test_first_core.py -v > "$out/tests.log" 2>&1 &&
   grep -q "^Ran $want tests in" "$out/tests.log" && grep -qx OK "$out/tests.log"; then
  echo "ok   $want tests"
else
  echo "FAIL tests, see $out/tests.log"; code=1
fi
exit $code
