#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Build an offline enforcing T6000 pair. Reuse the caller's guarded kexts and compact root.
set -euo pipefail
ulimit -c 0
if (( $# != 4 )); then
    echo "usage: $0 GUARDED_EXTENSIONS GRAPHICS_KEXT COMPACT_ROOT NEW_REPORT_DIR" >&2
    exit 2
fi
drivers=$(realpath -e "$1")
graphics=$(realpath -e "$2")
SF_ROOT=$(realpath -e "$3")
export SF_ROOT
test -f "$SF_ROOT"
mkdir -m 700 "$4"
out=$(realpath "$4")
cd "$(dirname "$0")"
nix-build --option substitute false --cores 8 kernel.nix -o "$out/kernel-tree"
export SF_KERNEL="$out/kernel-tree/System/Library/Kernels/kernel.development.t6000"
test -s "$SF_KERNEL"
nix-build --option substitute false ../../t6000-graphics/storage-kc.nix \
    --arg kernel "$(realpath "$SF_KERNEL")" --arg drivers "$drivers" --arg graphics "$graphics" \
    -o "$out/collection"
export SF_KC="$out/collection/kernel"
cd ../../t6000-loader
nix-shell --pure --keep SF_KERNEL --keep SF_KC --keep SF_ROOT shell.nix \
    --run 'python3 -B runtime.py "$SF_KERNEL" "$SF_KC" "$SF_ROOT" --require-enforcement --quick' \
    > "$out/boot.tmp"
mv "$out/boot.tmp" "$out/boot.json"
