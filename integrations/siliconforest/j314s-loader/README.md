# T6000/J314s offline loader selection

[development.nix](development.nix) opts two test builds into
`SF_J314S_DEVELOPMENT` in their private Aura sources. The default branch
keeps the T8103 guard. No release recipe imports this overlay.

[platform.h](platform.h) requires T6000 and calls the bounded
[firmware parser](../j314s-handoff/handoff.c) to verify the J314s target,
`arm-io,t6000` compatibility and memory map. The file path checks before
NVMe initialization. The records path checks independently, including for
appended payloads. The later placement and transfer checks still run.

Run the [heap](../j314s-heap/README.md) and
[device tree](../j314s-adt-transfer/README.md) tests on AArch64 Linux.
Both use ARM64 objects with simulated firmware. The checks do not install
a stage, start hardware or execute a kernel.
