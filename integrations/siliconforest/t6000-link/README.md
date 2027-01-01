# T6000 standalone XNU link check

Run this read-only check after XNU install and before assembling a kernel
collection. From this directory, point `out` at an existing kernel output.

```sh
python3 -B check_link.py "$out/System/Library/Kernels/kernel.development.t6000"
```

For a debug build use `--mode debug` and `kernel.debug.t6000`. Exit 77
means blocked. Exit 0 reports `OFFLINE_LINK_MATCH` and input digests. Neither
result authorizes installation. Use the sibling t6000-collection check on
the packaged output separately.

## What to build and keep

The sibling t6000-kernel/full-probe.nix adapts rebase/kernel.nix to select
T6000. Verify the build log shows `ARCH_CONFIGS=ARM64 MACHINE_CONFIGS=T6000`,
`BUILD_LTO=0` and `KERNEL_CONFIGS=DEVELOPMENT` (or DEBUG). Use the pinned
XNU CMake recipe's native cctools linker. Its CMakeLists.txt documents the
entry point issue with ld64.lld. XNU makedefs/MakeInc.kernel writes the
adjacent `<kernel>.link/` directory. Preserve its `<kernel>.a`,
`<kernel>.linkarguments` and `<kernel>.linkarchives` files.

The check reads those files without executing recorded flags. It compares
the selected mode against the file-backed kernel banner and version.o,
checks ARM64 object headers, required inputs and static PIE flags, and
checks the link base and executable entry. The current T6000 start.s emits a
direct branch from __start to _start_first_cpu. The linked instruction must
match start.o at the same offset modulo 4 KiB. Revisit this assumption if
the platform gains an EL2 prologue. These checks cannot prove every object
came from a specific source revision or verify board support.

## Offline controls

```sh
python3 -B test_link.py -v
SF_VIRT_KERNEL="$virt/System/Library/Kernels/kernel.release.virt" \
SF_T6000_START="$startup/start.o" python3 -B test_link.py -v
```

The second command enables two optional artifact tests. The real VIRT
kernel exercises the archive and entry comparisons before a separate test
rejects its identity. The T6000 input is a compiled startup object. The
T8103 wrong-machine test uses a synthetic Mach-O fixture.
