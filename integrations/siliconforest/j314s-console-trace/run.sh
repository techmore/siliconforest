#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Run the trace and every test, three at a time. From this directory on AArch64 Linux:
#   nix-shell --pure ../t6000-loader/shell.nix --run './run.sh RESULTS EL2_REPORTS REPORT_DIRECTORY'
# RESULTS holds queries-*, compact.ext4. EL2_REPORTS is a j314s-el2 run. The last one must be new.
set -euo pipefail
umask 077
results=$(realpath "$1")
export SF_KERNEL=$results/queries-kernel/System/Library/Kernels/kernel.development.t6000
export SF_KC=$results/queries-kc/kernel SF_ROOT=$results/compact.ext4
export SF_REPLAY=$results/queries-replay/summary.json SF_BOOT=$results/queries-boot.json
SF_EL2=$(realpath "$2")
export SF_EL2
mkdir -m 700 "$3"
out=$(realpath "$3")
export out
cd "$(dirname "$0")"
tests=$(sed -n -e 's/^class \([A-Za-z0-9]*\)(.*/\1/p' -e 's/^    def \(test_[a-z0-9_]*\).*/.\1/p' test_console_trace.py |
  awk '/^\./ { print c $0; next } { c = $0 }')
[[ -n "$tests" ]] || { echo "No tests discovered" >&2; exit 1; }
code=0
printf '%s\n' trace $tests | xargs -P 3 -I{} sh -c '
  if [ {} = trace ]; then
    python3 -B console_trace.py "$SF_KERNEL" "$SF_KC" "$SF_ROOT" "$SF_REPLAY" "$SF_EL2/page_to_arm_init.json" \
      "$out/trace" > "$out/trace.log" 2>&1
  else
    python3 -B test_console_trace.py -v {} > "$out/{}.log" 2>&1
  fi' || code=1
# A test counts only when its own log says it ran and passed.
for t in $tests; do
  if grep -q '^Ran 1 test' "$out/$t.log" && grep -qx OK "$out/$t.log"; then
    echo "ok   $t"
  else
    echo "FAIL $t, see $out/$t.log"; code=1
  fi
done
if [[ -s $out/trace/trace.json ]]; then echo "ok   trace"; else echo "FAIL trace, see $out/trace.log"; code=1; fi
exit $code
