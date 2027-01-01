# SiliconForest installer for J314s development

The installer creates a new FAT32 staging image for the 14-inch M1 Pro.
It needs ARM64 Linux, Python 3.11 or newer, the Nix build inputs, dosfstools,
mtools and the pinned Aura source at revision `11f47bfdc777da4dbbc44524ffe83883099c4c5e`.
Building and verifying leave the live ESP untouched. Do not flash the image. It contains only the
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

Run the rehearsal on a temporary layout and review the live plan separately.

```sh
python3 -B tools/j314s_install.py rehearse "$OUTPUT"
python3 -B tools/j314s_install.py install "$OUTPUT"
```

The rehearsal uses a copy of the configured loader and simulated trial markers.
The live commands take Aurora's stage-two lock and check the board and mounted
EFI partition. Without `--apply` they only report a plan. A blocked plan exits
77. The older `preflight` command always exits 77 and reports offline readiness.

For an authorized inactive copy, pass `--apply` with the reviewed install
plan's exact SHA-256 to the same install command with EFI write access.
Review both file digests and the configured loader digest first. The installer
creates only missing files and refuses to replace differing contents. It can
preserve an armed Aurora update when the marker names `m1n1/boot.bin.next`
and its receipt matches the path and digest. The plan pins all three update
files and the transaction checks them before and after publication. Other
occupied states block installation. After interruption rerun the plan and
inspect any partial files. Each file is published separately.

Verify both installed files against the package and rerun the install plan.
Expect empty missing and writes lists. This does not select SiliconForest.
Use `arm "$OUTPUT"` without an apply argument for a read-only readiness check.
Activation requires a free trial slot, verified stage-one policy and matching
key, and verified attended recovery. Aurora's update guard does not provide
recovery for this experiment. The retire operation only removes a spent
SiliconForest marker after checking the installed files. No operation reboots.

The development guest reaches a launchd protection denial. A successful
file installation provides no evidence of native boot or a working desktop.
