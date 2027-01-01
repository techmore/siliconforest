#!/bin/sh
# SPDX-License-Identifier: MIT
# Guest side of qemu-firefox.py, started by launchd in the disposable disk only. Waits for the
# desktop, starts the installed launcher with its sandbox on a fresh profile, and repeats what
# Firefox's window title says on the serial console. It never selects the desktop itself.
PATH=/opt/homebrew/bin:/bin:/sbin:/usr/bin:/usr/sbin
HOME=/var/root LANG=en_US.UTF-8 TMPDIR=/private/tmp SF_WS_TRACE=1
export PATH HOME LANG TMPDIR SF_WS_TRACE
unset SFFX_DESKTOP
launcher=/Applications/Firefox.app/Contents/MacOS/firefox-sf
proof=/private/var/db/sffx/qemu-proof
say() { printf '\nSFFXQ_%s\n' "$*"; }

count=0
while [ ! -S /private/var/run/qemu-desktop/wayland-0 ]; do
    count=$((count + 1))
    [ "$count" -le 1800 ] || { say "EXIT status=no-desktop"; exit 1; }
    sleep 1
done
sleep "${SFFXQ_SETTLE:-45}"    # the terminal and dock start first; emulation is slow
if ! "$launcher" --sf-plan > "$proof/plan.json" 2> "$proof/plan.err"; then
    say "EXIT status=plan-failed $(tail -1 "$proof/plan.err" | cut -c1-300)"; exit 1
fi
desktop=native
grep -q '"SFFX_DESKTOP": "qemu"' "$proof/plan.json" && desktop=qemu
say "PLAN desktop=$desktop"
[ "$desktop" = qemu ] || { say "EXIT status=wrong-desktop"; exit 1; }
"$launcher" --no-remote --profile "$proof/profile" \
    file:///usr/local/share/sffx-qemu-proof/index.html > "$proof/launcher.log" 2>&1 &
pid=$!
say "STARTED pid=$pid"
# The launcher execs in place, so its log carries this pid.
title() { cat "$HOME"/Library/Logs/SiliconForest/Firefox/firefox-*-"$pid".log 2>/dev/null |
          grep -a 'is titled "SFFXQ ' | tail -1 | cut -c1-300; }
while kill -0 "$pid" 2>/dev/null; do
    line=$(title)
    [ -n "$line" ] && say "TITLE $line"
    sleep 5
done
wait "$pid"
status=$?
cat "$proof/launcher.log" "$HOME"/Library/Logs/SiliconForest/Firefox/firefox-*-"$pid".log 2>/dev/null |
    tail -25 | cut -c1-300 | sed 's/^/SFFXQ_LOG /'
say "EXIT status=$status"
