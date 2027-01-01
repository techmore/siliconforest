# SPDX-License-Identifier: MIT
# usage: build.sh AURA NVME_C OUTPUT. Link Aura's real storage stop code with the fake ANS.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
aura=$1 nvme=$2 out=$3
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/src" "$work/build"
cp "$aura/config.h" "$work/"
: > "$work/build/build_cfg.h"
for name in adt asc dart iova nvme pcie pmgr rtkit sart soc types xnuboot; do cp "$aura/src/$name.h" "$work/src/"; done
for name in memory utils; do echo '#include "host.h"' > "$work/src/$name.h"; done
for name in asc rtkit sart pmgr; do cp "$aura/src/$name.c" "$work/src/"; done
cp "$nvme" "$work/src/nvme.c"
cp "$here/host.h" "$here/ans.c" "$work/src/"
for name in nvme rtkit asc sart pmgr ans; do
  clang -std=gnu11 -O1 -g -Wall -Wextra -Werror -Wno-unused-parameter -Wno-multichar -Wno-four-char-constants \
    -Wno-sign-compare -Wno-implicit-fallthrough -ffunction-sections -include "$work/src/host.h" \
    -I"$work/src" -c "$work/src/$name.c" -o "$work/$name.o"
done
clang -Wl,--gc-sections "$work"/*.o -o "$out"
