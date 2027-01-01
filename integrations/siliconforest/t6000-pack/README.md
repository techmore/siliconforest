# Offline DEVELOPMENT kernel collection

Run from the repository root with the release dependencies already cached.
Supply one existing standalone file. For a completed
[lab build](../t6000-kernel/lab.nix), set `lab` to its output directory.

```sh
recipe=integrations/siliconforest/t6000-pack/build-kc.nix
kernel="$lab/System/Library/Kernels/kernel.development.t6000"
result=$(nix-build --option substitute false --no-out-link "$recipe" --arg kernel "$kernel")
cat "$result/report.json"
```

This uses the locked host-native kc-tools with the
[M1 ARM64 text fix](../m1-bringup/kc-tools-arm64-text.patch), the
kernel 50 collection base, and the pinned XNU 25.5.0 codeless KPI bundles.
The input must pass the [standalone checks](../t6000-collection/check_collection.py)
and contain the matching DEVELOPMENT banner. The output is published as
`kernel` only after the standalone and embedded kernel pass the pair check.
The default recipe accepts exactly one executable member, the supplied kernel.

The lab kernel lacks PPL and CTRR. Each isolated fileset
is for layout inspection only. It cannot establish native support and must
never be installed or booted. There is no integration with release targets.

## Offline control

Pass an existing pinned `kernel.release.virt` file in `virt`.

```sh
control=$(nix-build --option substitute false --no-out-link "$recipe" \
  --arg kernel "$virt" --arg virtControl true)
cat "$control/report.json"
```

The control requires the standalone and embedded kernels to be rejected
specifically as RELEASE_ARM64_VIRT and compares two independent assemblies
byte for byte. It emits only a report. Passing that same kernel to the
ordinary recipe must fail before assembly.

The [codeless placement fix](codeless.patch) uses the aligned kernel end
when every bundle lacks executable code. The old builder selected the
first descriptor's zero address and placed nonempty prelink metadata
there. The original span and member validation checks remain active.

## Optional driver layout experiment

Supply the existing ARM64 kext build's System/Library/Extensions directory.
Use the same standalone DEVELOPMENT kernel as above. No driver build is
started. This option is mutually exclusive with the VIRT control.

```sh
drivers="$kexts/System/Library/Extensions"
layout=$(nix-build --option substitute false --no-out-link "$recipe" \
  --arg kernel "$kernel" --arg drivers "$drivers")
cat "$layout/report.json"
cat "$layout/link.log"
```

The fixed order is SFArmPlatformExpert, IOPCIFamily, IOStorageFamily,
IOHIDFamily and IONVMEFamily. The check compares input bundle identifiers,
ARM64 Mach-O UUIDs and the complete embedded member set. It records input
executable hashes and retains the collection builder's diagnostics.
It rejects other unresolved symbols. The original cached IOGraphicsFamily is excluded
because it requires IOFramebuffer::diagnoseReport and lzvn_decode. Use the
[optional rebuilt graphics family](../t6000-graphics/README.md) to supply both.

The tested bundles each import dyld_stub_binder. The pinned linker resolves
lazy references during assembly and uses its existing panic fallback for
the binder slot. The report counts these warnings. A structural match
does not establish that the fallback is unreachable. No driver execution,
board-specific PCI controller, storage path, HID device or boot was verified.
