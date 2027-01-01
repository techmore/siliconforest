# Gershwin Stickies for SiliconForest

The unmodified Stickies directory and root LICENSE come from
[gershwin-components at 2251c638b6a35cfc1bed5dadc547023acc9dab24](https://github.com/gershwin-desktop/gershwin-components/tree/2251c638b6a35cfc1bed5dadc547023acc9dab24/Stickies).
All 27 files were compared byte for byte with the GitHub codeload tar.gz for that
commit (SHA-256 4c3073e902c3bb029bb18da46ca60444f1b1704bae104d3ef3db1d0ca4a7fbfd).
The BSD-2-Clause license is also included in the application bundle.

From this directory on ARM64 Linux, run

    nix-build --extra-experimental-features 'nix-command flakes' --no-out-link default.nix

The result contains Applications/Stickies.app. The build reuses the pinned
SiliconForest Cocoa Calculator compile and link flags. WorkArea.m uses
NSScreen.visibleFrame in place of the X11 work area query. The Darwin patch
omits Find commands and setup because the target NSTextView headers lack
the panel methods. It also matches NSWindow parameter types and disambiguates
menu tags and numeric reads. All changes apply only to the Nix build copy.

Verified by cross-linking and inspecting the Mach-O header and load commands.
In a disposable ARM64 SiliconForest guest the port displayed its welcome note and published seven menus to the original server. Editing, persistence and window placement remain untested.
