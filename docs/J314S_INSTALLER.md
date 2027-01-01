# SiliconForest installer for J314s development

On the prepared J314s, double-click [Open-SiliconForest.command](../Open-SiliconForest.command)
in a local checkout on macOS. The launcher looks for the prepared handoff and
may ask for administrator access to mount its EFI partition read-only. It verifies
the pinned archive checksums, extracts a fresh copy in Downloads, lists signing
identities, opens the Swift package in Xcode and runs the SiliconForest tests.
The archives live on this machine. The launcher does not enroll firmware or
change the boot target. Xcode signing identities are separate from Aura keys.

## Preparing the diagnostic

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

## Separate stage-one signing

The default package uses a disposable development key. To prepare a package
for an independent image signer, export only the covered stage-two bytes.
Use new paths on the workspace filesystem outside the checkout.

```sh
python3 -B tools/j314s_install.py export-image "$OUTPUT" "$BODY"
# After independent review and Aura sign-image signing at security version 7
python3 -B tools/j314s_install.py import-image "$OUTPUT" "$SIGNED" "$IMAGE_PUB" "$NEW_OUTPUT"
python3 -B tools/j314s_install.py verify "$NEW_OUTPUT"
python3 -B tools/j314s_install.py rehearse "$NEW_OUTPUT"
```

The signer returns the complete signed image and its raw 32-byte public key.
Authenticate that key independently. The importer compares every covered byte,
checks the outer signature, retains the inner configuration and kernel signatures,
then builds and reads back a new FAT image. It never needs an authority's private
key. A successful import establishes package consistency only. It cannot enroll
a key, establish firmware trust, replace an installed loader, or select a trial.

## J314s hardware checkpoint

The inactive copy on the M1 Pro matched the package byte for byte. A second
install plan listed zero missing files and zero writes. The configured loader,
Aurora update, receipt and trial marker retained their original hashes.
The read-only activation check exited 77. Aurora had an armed update targeting
`m1n1/boot.bin.next`. The running firmware reported policy `off` and state
`unverified`. The installer requires verified measurements and attended
recovery. No SiliconForest boot was attempted. Resolve the Aurora update
through its own lifecycle before planning a trial. Recheck the actual device
state each time. These observations are specific to that run.

## Deferring an Aurora update

The J314s checkpoint above preceded a separate deferral. The updater normally
consumes the marker, renames the candidate to the configured loader, and leaves
a receipt. The installer accepts a leftover receipt only when the configured
loader digest matches, the previous loader exists, the candidate is absent and
Aurora's independently stored attempt matches with a committed result.

To review a reversible deferral or its inverse, use the original verified
package. Both commands default to inspection.

```sh
python3 -B tools/j314s_install.py defer "$OUTPUT"
python3 -B tools/j314s_install.py restore "$OUTPUT"
```

Apply only the intended operation with its own reviewed plan digest and EFI
write access. Before deferral, keep a private verified copy of the ESP.
Deferral renames the armed Aurora marker to a name bound to the configured
loader and receipt hashes. The configured boot path, update image and receipt
stay in place. A restart without a trial marker uses the configured loader.
Avoid staging another Aurora update until the deferred trial is restored.
Restoration refuses a competing marker, changed candidate or changed loader.
After a SiliconForest trial, retire its spent marker before restoring Aurora.
Neither operation changes firmware policy, selects SiliconForest or reboots.

The physical J314s deferral preserved all 34 EFI file hashes, accounting for
the renamed marker. The restore plan passed without writing. The activation
check still rejected the current firmware measurements and recovery state.

## Paired Recovery check

The live J314s Apple device tree reported watchdog version 2. The host harness
ran Aura's watchdog code against that tree with simulated registers. It cleared
both controls and accepted the arm request. The hardware timer was never armed
by this check. An observed reset and return still require physical testing.

The local owner audit build uses Aurora's secure-flavour Stage 1 in audit mode.
The isolated copies of the Aurora and SiliconForest loaders share the new
outer signing key. The active boot files remain unchanged. Audit enrollment
and enforcement are separate operations. Do not enable enforcement based on
a package rehearsal. The signed fallback, updater, deferred candidate and
EFI loader need independent validation before that change.

The check-only kit under `sf/recovery` on the EFI partition contains
[check.sh](../tools/j314s_recovery_check.sh), the audit and rollback Mach-O
files, their copy checksums and the local volume group. The group must
match both the Aurora stub and the chosen APFS preboot UUID. Keep all
device-specific artifacts outside Git. Use Apple Recovery Terminal after
mounting the Aurora EFI volume and run the check via its full path.
The script reads the paired policy with bputil and inspects both objects
with kmutil. It makes no policy changes and cannot enroll any image.
A pass does not establish a successful watchdog reset or a native boot.

## Replace the inactive diagnostic signature

Use the Linux installer’s `rotate OLD_PACKAGE NEW_PACKAGE --image-key-sha256 HASH`
with the SHA-256 digest of the independently retained raw Aura public key.
Both packages need their FAT images. Review the plan before repeating with
`--apply REVIEWED_PLAN_SHA256`. For rollback keep the same package order and
add `--reverse` to both the planning and apply calls. The transaction retains
a verified backup and refuses different kernel bytes, different loader code,
an occupied trial slot or a running trial. It never arms a boot.
