# Global AppKit menu for the SiliconForest desktop

Build from the repository root on the Linux builder.

```sh
out=$(nix-build --no-out-link integrations/siliconforest/gershwin-menu)
app="$out/System/Library/CoreServices/MenuBar.app"
printf '%s\n' "$app"
```

This uses the locked Cocoa tree's ARM64 MenuBar server and its original
SFMenuServer protocol. The Gershwin-inspired variant draws an opaque raised
panel, omits decorative battery and volume indicators and disabled power
commands, and only offers Settings and Terminal when their bundles exist.
Use `--arg stock true` for the unchanged upstream build. Upstream licensing
and resource notices remain in the source and package.

## Run in an existing Darwin desktop

Use a single server per session. Stage the whole bundle at
`/private/tmp/MenuBar.app` including Info.plist (LSUIElement) and Resources.
From a terminal in the graphical session run

```sh
SF_WS_LAYER_SHELL=1 /private/tmp/MenuBar.app/Contents/MacOS/MenuBar
```

Alternatively run `sh launch.sh /private/tmp/MenuBar.app` with the supplied
script. With no argument it uses the installed CoreServices bundle. The
script inherits session variables and supplies the qemu-desktop-session
defaults when absent. Use the same user, bootstrap namespace and Wayland
socket as the desktop. Keep SF_WS_LAYER_SHELL local to the bar. WindowServer
patch 0058 uses it to select a layer surface. Ordinary clients use xdg-shell.

Check for `MenuBar: serving org.siliconforest.MenuServer`. A registration
failure means the visible bar cannot serve clients. Focus a native AppKit app
with a main menu, check for a publication log, then switch between apps and
invoke a menu command such as New in Stickies. Verify the target app acts.
A clock alone does not establish menu transport. Existing in-window strips
are independent. Stop the foreground process with Ctrl-C.
