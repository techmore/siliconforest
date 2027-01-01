#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Run every test of test_el2.py, four guests at a time. Inside nix-shell, from this directory.
#   run.sh REPORT_DIRECTORY     (new; needs SF_LOADER, SF_KERNEL and SF_KC)
set -euo pipefail
cd "$(dirname "$0")"
mkdir -m 700 "$1"
SF_REPORT=$(cd "$1" && pwd)
export SF_REPORT
tests=$(sed -n 's/^    def \(test_[a-z0-9_]*\).*/\1/p' test_el2.py)
[[ -n "$tests" ]] || { echo "No EL2 tests discovered" >&2; exit 1; }
code=0
printf '%s\n' $tests | xargs -P 4 -I{} sh -c \
  'python3 -B test_el2.py -v --durations 1 EL2Page.{} > "$SF_REPORT/{}.log" 2>&1' || code=1
# A test counts only when its own log says it ran and passed.
for t in $tests; do
  if grep -q '^Ran 1 test' "$SF_REPORT/$t.log" && grep -qx OK "$SF_REPORT/$t.log"; then
    echo "ok   $t $(sed -n 's/^Ran 1 test in //p' "$SF_REPORT/$t.log")"
  else
    echo "FAIL $t, see $SF_REPORT/$t.log"; code=1
  fi
done
exit $code
