# J314s diagnostic entry under ARM64 emulation

From this directory on aarch64-linux, run the pinned Nix test and read its
JSON result. With cached inputs this runs offline.

```sh
out=$(nix-build --no-out-link --option substitute false) && cat "$out"
```

For an existing diagnostic output with Python 3.11+, clang, llvm-objcopy
and qemu-system-aarch64 with TCG on PATH, run
`python3 -B run.py "$diagnostic" --stage1 "$first/sf-stage1.bin"`.
Omitting --stage1 skips only the size comparison.

1. Run the sibling diagnostic verifier. Compare the raw image length with
   the real release stage 1 length using release/boot-stages.nix's 512-byte
   reservation, four-byte terminator, 16 KiB rounding and 32 KiB margin.
2. Load the unchanged raw diagnostic at 0x41000000 in a fresh QEMU virt
   machine for each case. No network or disks are attached. The EL1 harness
   aliases the low RAM bank at 0x10000000000 so the stage's physical address
   calculation reads the synthetic Apple tree. The harness supplies the
   pinned m1n1 boot_args prefix in x0 and branches to offset 0x800.
3. Observe the entry PC and x0 through a private Unix GDB socket. Break at
   the diagnostic's own WFE/back-branch pair, check SP is inside its private
   stack and read j314_log from guest RAM. Require the exact SF_STOPPED
   message for an accepted layout, the wrong board, a truncated tree,
   an out-of-range tree pointer, missing DRAM properties and a DRAM range
   too short for usable RAM. A timeout or unexpected result fails the run.

The loader substitutes for stage 1. The test exercises the stop-only stage
with synthetic boot arguments and ADTs. It does not test firmware, native
Apple memory protection, storage, actual chainloading or XNU. It produces
only a JSON report and leaves hardware eligibility unchanged.
