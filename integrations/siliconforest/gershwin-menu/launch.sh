#!/bin/sh
# Run in the Darwin desktop session. Leave ordinary AppKit clients on xdg-shell.
set -eu
app=${1:-/System/Library/CoreServices/MenuBar.app}
exe=$app/Contents/MacOS/MenuBar
if [ ! -x "$exe" ] || [ ! -r "$app/Contents/Info.plist" ]; then
    echo "Missing MenuBar bundle at $app" >&2
    exit 1
fi
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/private/var/run/qemu-desktop}
export WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-0}
export TMPDIR=${TMPDIR:-/private/tmp}
export SF_WS_LAYER_SHELL=1
exec "$exe"
