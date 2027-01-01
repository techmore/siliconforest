# Gershwin Filer for SiliconForest

This read-only folder browser uses [Gershwin Filer at 7e285692](https://github.com/gershwin-desktop/gershwin-filer/tree/7e285692ae30d62fb1771baa96cfeeadf96bc7e8)
by Simon Peter (copyright 2026, BSD-2-Clause). The Nix recipe pins the
commit and unpacked tree hash, reuses the Stickies toolchain, and installs
upstream LICENSE and Filer/Resources/Filer.png in the bundle.

From this directory on ARM64 Linux, run

    nix-build --extra-experimental-features 'nix-command flakes' --no-out-link default.nix

The output contains Applications/Filer.app/Contents/MacOS/Filer.
The binary needs SiliconForest's AppKit, Foundation and WindowServer.

## Source mapping

The build runs prepare.sh in the unpacked source tree. Line ranges refer
only to the pinned revision. All extracted files retain upstream notices.

- Core/GWFolderListing.m scans directories and Core/GWNavigationHistory.m
  manages Back and Forward. Both use explicit memory management here.
- Core/GWItem.h, GWItemPrivate.h and GWItem.m supply the listing kind,
  fields, initializer and accessors. A small folder container replaces the
  desktop metadata and stall detection dependencies.
- Core/GWHiddenPolicy.m supplies GWIsAlwaysHiddenRawName. Ordinary dotfiles
  remain visible. Core/GWSort.m supplies natural name ordering without
  test counters or the unrelated metadata sort keys.
- main.m implements the SiliconForest AppKit window and table. Info.plist
  follows the SiliconForest Calculator bundle format.

## Guest check

Launch Filer in a graphical session and compare the rows with the guest's
root directory. Double-click a folder or select it and click Open. Check
the window title and contents, then try Back, Forward, Up and Reload.
Selecting a regular file and clicking Open shows its path. The browser
does not launch documents, modify files, or provide the Dock or desktop.

Cross-linking and Mach-O inspection establish an ARM64 executable.
Interactive behavior requires a guest run.
