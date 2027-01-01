# SPDX-License-Identifier: MIT
# Persistent Linux desktop session. The proof runner keeps its disposable disks.
umask 077
if [[ $# != 1 ]]; then
  echo "Usage: siliconforest-session /nix/store/.../siliconforest-qemu.img" >&2
  exit 2
fi
image=$(realpath -e -- "$1")
if [[ ! -f $image || $image != /nix/store/*/* ]]; then
  echo 'Expected a regular image file in a Nix store output.' >&2
  exit 1
fi
output=${image#/nix/store/}
output=${output%%/*}
state=${XDG_DATA_HOME:-$HOME/.local/share}/siliconforest/$output
mkdir -p -- "$state"
cd -- "$state"
exec 9>session.lock
flock -n 9 || { echo 'This desktop is already running.' >&2; exit 1; }
if [[ ! -e base ]]; then
  nix-store --add-root "$PWD/base" --indirect --realise "/nix/store/$output" >/dev/null
fi
if [[ $(realpath -e base) != "/nix/store/$output" ]]; then
  echo 'Unexpected session base. Refusing to change the disk.' >&2
  exit 1
fi
if [[ ! -e system.qcow2 ]]; then
  qemu-img create -q -f qcow2 -F raw -b "$image" system.new
  mv system.new system.qcow2
else
  qemu-img info --output=json system.qcow2 | python3 -c '
import json, sys
if json.load(sys.stdin).get("full-backing-filename") != sys.argv[1]:
    sys.exit("The saved disk belongs to a different image.")
' "$image"
fi
if [[ ! -e vars.fd ]]; then
  install -m 600 "$QD_AAVMF/AAVMF_VARS.fd" vars.new
  mv vars.new vars.fd
fi
exec qemu-system-aarch64 -machine virt,gic-version=3 -accel tcg,thread=multi,tb-size=1024 \
  -cpu neoverse-n2 -smp 4 -m 3072 -boot order=c,strict=on \
  -drive "if=pflash,format=raw,unit=0,readonly=on,file=$QD_AAVMF/AAVMF_CODE.fd" \
  -drive if=pflash,format=raw,unit=1,file=vars.fd \
  -drive if=none,id=system,file=system.qcow2,format=qcow2 \
  -device virtio-blk-pci,drive=system,bootindex=1 -device ramfb \
  -device virtio-net-pci,netdev=net0 -netdev user,id=net0 \
  -device qemu-xhci,id=xhci -device usb-kbd,bus=xhci.0 -device usb-tablet,bus=xhci.0 \
  -serial file:serial.log -monitor none -display gtk,grab-on-hover=off -name SiliconForest
