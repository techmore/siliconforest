#!/bin/bash
# Bash 3.2, paired Apple Recovery. Read policy and inspect both Mach-O files.
# No enrollment, policy writes, startup selection or reboot.
set -eu
case "$0" in */*) cd "${0%/*}" ;; esac
fail() { echo "STOPPED: $*" >&2; exit 1; }
read -r group < volume-group
[[ "$group" =~ ^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}$ ]] || fail "Invalid group"
policy=$(bputil -d -v "$group" 2>&1) || fail "No policy for the Aurora volume group"
case "$policy" in *"one true recoveryOS"*) ;; *) fail "Enter Recovery by holding power and choosing Options" ;; esac
case "$policy" in *": Paired"*) ;; *) fail "Recovery is not paired with Aurora" ;; esac
ctrr=$(printf '%s\n' "$policy" | sed -n 's/^.*Kernel CTRR Status: *//p')
[ "$ctrr" = Disabled ] || fail "Kernel CTRR disabled state unconfirmed"
for image in stage1-audit.macho rollback.macho; do
    read -r expected < "$image.md5"
    [ "$(md5 -q "$image")" = "$expected" ] || fail "Copy mismatch for $image"
    props=$(kmutil inspect -z -B "$image" --show-mach-boot-properties 2>&1) || fail "Cannot inspect $image"
    kcbz=$(printf '%s\n' "$props" | sed -n 's/^.*kcbz *: *//p')
    [ "$kcbz" = 0 ] || fail "Unexpected boot properties for $image"
    echo "Checked $image"
done
echo "Paired Recovery and both boot objects checked. No boot settings changed."
