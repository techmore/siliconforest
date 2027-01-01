# SiliconForest installer for J314s development

The installer creates a new FAT32 staging image for the 14-inch M1 Pro.
It needs ARM64 Linux, Python 3.11 or newer, the Nix build inputs, dosfstools,
mtools and the pinned Aura source at revision `11f47bfdc777da4dbbc44524ffe83883099c4c5e`.
The live ESP is read only. Do not flash the image. It contains only the
development files and lacks the existing bootloader and recovery data.

## Build and verify

Use the output directory of [check-boot.sh](../integrations/siliconforest/t6000-entitlements/runtime-validation/check-boot.sh)
for PAIR. It contains kernel-tree, collection and boot.json. Supply the same
compact ext4 RAM root used in that run. Choose a new private output directory
next to the source checkout. Run from the repository root.

```sh
export SF_AURA="$HOME/Projects/aurora-installer/aura"
python3 -B tools/j314s_install.py stage "$PAIR" "$ROOT_IMAGE" "$OUTPUT"
python3 -B tools/j314s_install.py verify "$OUTPUT"
python3 -B tools/j314s_install.py preflight /boot/efi
```

Stage verifies the kernel and collection pair and checks their hashes against
the emulator report. It generates a disposable signing key in memory and
builds the ARM64 Aura loader with that public key. The loader's signed config,
image trailer and kernel envelope use security version 7. The kernel package
requests one core, md0 and the 178-second trial watchdog.

The output contains a sparse 320 MiB FAT32 image with 4 KiB sectors,
`m1n1/sf-j314s.bin` and `sf/kernel.bin`, plus local copies, a public key
and a manifest. Verification checks the FAT directory and filesystem,
signatures, record checksums, decompressed input hashes and absence of a trial
marker. The key identifies a local build only. It is not an enrolled machine
identity. Protect the output directory, and verify provenance separately.

## Physical deployment

Preflight exits 77 while deployment is unavailable. An occupied trial slot
belongs to the existing update. Leave it to Aurora. The next restart may
run that update. No command above schedules a restart or selects a boot target.

Physical deployment still needs a confirmed recovery path, compatible stage-one
trust policy and an independently reviewed boot-storage change. The current
guest reaches the launchd protection denial. This package is for offline
installation tests and cannot provide a working desktop.
