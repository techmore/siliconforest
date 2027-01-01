# T6000 board header compile probe

This isolated test uses the pinned XNU sources and the existing diagnostic
configuration from [the kernel check](../../../docs/T6000_KERNEL_CONFIG.md).
No build recipe or launcher uses this patch. It is for offline compilation only.

Run from the repository root with Python 3, Git, GNU make, clang with the
Darwin ARM64 target, tcsh, unifdef, awk and sed available.

```sh
export SF_T6000_XNU=/nix/store/1qn67l5nl7kjms0wsik8q3nsp5ncr5gx-siliconforest-upstream-base-source/src/Kernel/xnu
python3 -B integrations/siliconforest/t6000-kernel/test_board.py -v
```

The test requires the source path. It checks the existing pinned file hashes,
applies the lab and diagnostic patches in temporary storage, and obtains T6000
flags from the real makefile. Before opt-in, the dependency scan finds the
unavailable private header `memmap_types.h`. The probe follows the T8103 lab
configuration's separation of hardware facts from unavailable private backends.
It preserves `HAS_CTRR`, IOA, CPU limits and 42-bit physical addressing. It
does **not** implement CTRR, PMAP code signing or the PPL monitor.

With the explicit probe flag in DEBUG and DEVELOPMENT, clang emits two arm64
Mach-O objects per mode. A small C translation unit checks the geometry and
returns the translation register field. The actual XNU `amcc_rorgn.c` compiles
with its private body excluded, so its object supplies no AMCC implementation.
The test neither supplies a fake private header nor links any objects.

Without the flag, the T6000 and T8103 macro sets remain unchanged. Invalid
modes and mixed T8103/T6000 selection fail. The T8103-only guards in startup
and cache assembly still stop a kernel build. The separate
[early console experiment](../t6000-console/README.md) is intentionally
not applied here. Entry level, cache helpers, platform services, memory
carveouts and a bootable T6000 kernel remain unverified.
