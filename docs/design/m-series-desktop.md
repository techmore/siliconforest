# M-series desktop and unmodified Mac applications

Our target is an unchanged ARM64 Mach-O app bundle on a Darwin system running
on Apple silicon. Success means the user can complete a task, quit and reopen
the app with their work intact. Report separately where the CPU ran, which
libraries loaded, and which user actions worked. A shared instruction set
alone cannot supply an application framework, a device driver or a permission.

## What to borrow

These are design references and sources to investigate. Only the builds
linked under [boot evidence](../M1_PRO_COMPATIBILITY.md) establish what we
have compiled. Check each component's license and record its revision before
incorporating code. Preserve our own artwork and application identity.

| Project | Useful work | First experiment in SiliconForest |
| --- | --- | --- |
| [Gershwin](https://github.com/gershwin-desktop/gershwin-desktop) | Coordinated GNUstep applications, a global menu and user-installed bundles | Use it as the main interaction reference. Launch an app in a user Applications folder, switch apps and verify that menu commands follow focus. |
| [Gershwin Filer](https://github.com/gershwin-desktop/gershwin-filer) and [Workspace](https://github.com/gershwin-desktop/gershwin-workspace) | File browsing and desktop application management | Treat an app bundle as one item. Offer Show Package Contents separately. Make opening a running app focus it. |
| [Gershwin System Preferences](https://github.com/gershwin-desktop/gershwin-systempreferences) and [Eau](https://github.com/gershwin-desktop/gershwin-eau-theme) | Settings organization and common control styling | Compare labels, spacing, selection and disabled states in Preferences and a file chooser at 1× and 2×. |
| [Gershwin WindowManager](https://github.com/gershwin-desktop/gershwin-windowmanager) | X11 and XCB window behavior | Test focus restoration after closing a sheet. Keep window management in ChonkStep on Wayland. |
| [helloSystem](https://github.com/helloSystem/hello), [Menu](https://github.com/helloSystem/Menu) and [Filer](https://github.com/helloSystem/Filer) | Qt global menu, file manager and desktop in one OS | Study menu placement, window lists and folder behavior. Map actions to real application commands. The [distribution notes](https://hellosystem.github.io/docs/developer/distributions.html) describe portability limits. |
| [ravynOS](https://github.com/ravynsoft/ravynos) | FreeBSD-based Mac compatibility work, desktop conventions, AppKit and bundle behavior | Compare one failing class or selector at a time. Check object layout, ownership and failures against our Darwin runtime. |
| [ChonkStep](https://github.com/chriskearney/chonkstep) | Floating windows, keyboard profiles, decorations and dock | Keep the existing [Darwin integration](../../integrations/siliconforest/chonkstep-darwin/NEEDS.md). Compare active and inactive windows and avoid duplicate title bars. |
| [PureDarwin](https://github.com/PureDarwin/PureDarwin), [kc-tools](https://github.com/PureDarwin/kc-tools) and [xnu-loader](https://github.com/PureDarwin/xnu-loader) | Darwin build sources, kernel collections and loader tooling in [our pins](../../sources.lock) | Compare segment placement, fixups and driver identifiers with the original binaries before starting XNU. |
| [Aurora Aura](https://github.com/aurora-silicon/aura) and [Aurora installer](https://github.com/aurora-silicon/aurora-installer) | Apple board bring-up, display handoff and machine selection | Reuse the pinned [Aura build](../../integrations/siliconforest/t6000-stage/README.md). Keep Linux eligibility separate from [our installer preview](https://github.com/techmore/aurora-installer/tree/feature/siliconforest-preview). |
| [WebKit](https://github.com/WebKit/WebKit) and [SafariServices](https://developer.apple.com/documentation/safariservices/sfuniversallink) | Browser engine source and the documented universal-link contract | Our [private lookup](../../integrations/siliconforest/chatgpt/links/README.md) returns no verified association. Never route a login callback to an arbitrary registered application. |

## Try the lighter desktop

[Wafer](../images/desktop-wafer-activity-monitor.jpg) is the existing light
theme closest to the intended starting point. Compare it with
[Clearing](../images/desktop-clearing.jpg) and [Canopy](../images/desktop-canopy.jpg).
These existing images show the stock compositor themes.
Use a new run directory for each disposable copy of the QEMU image.

```sh
run=$(mktemp -d)
SF_THEME=sf-wafer sh release/image/qemu/prepare-run.sh "$image" "$run" 900 none
python3 integrations/siliconforest/desktop/themes/contrast.py
```

Omitting SF_THEME keeps Canopy. The [theme guide](siliconforest-themes.md)
covers controls and contrast. First verify that focus, title bars, menus,
the dock and keyboard shortcuts agree in Terminal and Firefox. Then test
notch clearance, scale and sleep recovery on the actual panel. Show battery,
Wi-Fi, Bluetooth and audio states only when backed by real service data.

## Compatibility checkpoints

1. Identify the exact board and the ARM64 binaries. Preserve signatures,
   libraries and the original application bundle. Keep test libraries private.
2. Prove startup in stages. Record loader entry, XNU entry, first visible
   output, root storage, input, networking and a repeat boot independently.
   The [J314s](../M1_PRO_COMPATIBILITY.md) and [M4 minis](../M4_MINI_COMPATIBILITY.md)
   have separate evidence. A QEMU desktop and an emulated T6000 startup are different tests.
3. Inspect Mach-O load commands, chained imports, Objective-C selectors and
   calling conventions. Retain negative tests for unavailable permissions and devices.
4. For [ChatGPT](../../integrations/siliconforest/chatgpt/README.md), require
   a real window, sandboxed renderer, working input, authenticated request
   and restart. Keep the CLI, web browser and desktop verdicts separate.
5. Repeat shared framework tests across Signal, Firefox, Brave, IINA, Blender
   and Arduino. Track video decoding, audio routing, file saving and USB
   independently in the [desktop roadmap](../AURORA_DESKTOP_ROADMAP.md).

## First native desktop trial

The [NextBSD ARM64 live image](https://github.com/gershwin-desktop/gershwin-desktop/releases/tag/nextbsd-aarch64-rc)
booted under KVM to Workspace with a top menu and dock. That was the
reference VM. In the separate SiliconForest VM, the [Stickies port](../../integrations/siliconforest/gershwin/README.md)
displayed its welcome note. [Filer](../../integrations/siliconforest/gershwin-filer/README.md)
displayed the guest root directory. The [menu server](../../integrations/siliconforest/gershwin-menu/README.md)
reported Filer's window and menu. Interactive command dispatch still needs
testing. These are ARM64 source ports and an adapted server. The original
Gershwin X11 window manager has not been ported.

The original IINA 1.5.1 ARM64 launch stopped at the private PIP framework.
See the [player inventory](../../integrations/siliconforest/finch/players/README.md)
for broader compatibility gaps. The presence of an app bundle does not
establish playback.
