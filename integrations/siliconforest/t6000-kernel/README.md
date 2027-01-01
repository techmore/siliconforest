# T6000 board header compile probe

This isolated test uses the pinned XNU sources and the existing diagnostic
configuration from [the kernel check](../../../docs/T6000_KERNEL_CONFIG.md).
No bootable image or launcher uses this patch. It is for offline compilation only.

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

## Assemble the actual startup object on ARM64 Linux

The separate [startup probe](startup.nix) requires both diagnostic patches
and the console switch as explicit inputs. It verifies their SHA-256 values
before building. It uses the checkout's pinned ARM64 Linux toolchain, XNU
sources and development configuration. Run from the repository root.

```sh
cd integrations/siliconforest/t6000-kernel
nix-build startup.nix --no-out-link --max-jobs 1 --cores 5 \
  --arg selection "$(realpath ../t6000-config/kernel-patches/*.patch)" \
  --arg console "$(realpath ../t6000-console/kernel-patches/*.patch)" \
  --argstr consoleFlag DARWIN_LAB_T6000_EARLY_CONSOLE
```

This builds the normal kernel headers, runs XNU's configuration, MIG and
`genassym.c`, and selects the real `osfmk/arm64/start.s` object through XNU's
makefiles. It restricts compilation to the startup target and leaves out the
kernel link, the kernel-wide compilation database and kernel installation.
The output includes `assym.s`, `start.o`, `symbols` and `disassembly`.
The checks require actual boot and CPU offsets, a defined `__start`, an
unresolved `_arm_init` and the instruction pair for the J314s UART address
`0x39b200000`. They reject the T8103 UART constant.

The startup experiment opts into the separate early console patch. Without
it the previous test still checks that startup is rejected. Neither experiment
validates the loader's entry level or supplies an EL2 handoff, cache helpers,
the missing private backends, a platform boot path, or a kernel collection.

## Full development build probe

On aarch64-linux, run `nix-build --no-out-link integrations/siliconforest/t6000-kernel/full-probe.nix`
from the repository root to reproduce the compiler failures. This selects
the ARM64 host packages for the rebase recipe and changes the kernel machine
to T6000. It deliberately leaves the protection backends enabled. The build
reaches DEVELOPMENT_ARM64_T6000. The [opaque types](ce-fix/README.md)
allow unrelated C and C++ consumers to compile while keeping the complete
CoreEntitlements V2 requirements in the implementation files.
The [protected AMCC object](amcc-fix/README.md) now builds using the
published H13 control definitions. The assembly uses the T6000 console
and cache patches plus the corrected SleepToken guard. This build does
not use the separate board probe.

## Protected entry link

From this directory on ARM64 Linux run `nix-build --no-out-link entry-link.nix`.
The build generates XNU offsets with the full T6000 board configuration,
assembles the entry and cache routines, and calls Darwin ld in relocatable
mode. The [other partial link](ce-fix/partial-link.nix) exercises unrelated
C and C++ consumers of the code-signing headers.

Two provider gaps prevent a complete protected build.

* The [CoreEntitlements check](ce-provider/README.md) needs concrete V2
  types, a matching runtime and an implementation that registers the AMFI
  table. The pinned tree has forward declarations. Code-signing consumers
  still fail in pmap_cs.h and ppl.c.
* Compiling locore.o with XNU_MONITOR enabled reaches explicit errors
  for [PPL exception return](https://github.com/apple-oss-distributions/xnu/blob/xnu-12377.121.6/osfmk/arm64/locore.s#L55-L75)
  and [trampoline entry](https://github.com/apple-oss-distributions/xnu/blob/xnu-12377.121.6/osfmk/arm64/locore.s#L2264-L2275).
  These transitions are absent from the published source.

The full probe still requires both. The [offline link checker](../t6000-link/check_link.py)
is for a future kernel and matching link files. No partial object is an
executable kernel.

The eight-object link resolves 14 of the startup object's 17 imports.
The remaining three are `_ExceptionVectorsBase` (locore.s), `_cpu_ttep`
(pmap.c), and `__mh_execute_header` (final executable linker). The
combined object itself still imports 139 names, including those from
the other seven inputs. These numbers are not a completion percentage.
Inspect `startup-imports`, `startup-unresolved` and `entry-imports`
in the build output. The recipe fails on any changed set of outstanding
startup names so that new providers must be reviewed.

## Separate upstream-style lab build

Run `nix-build --no-out-link lab.nix` on aarch64-linux. This private
DEVELOPMENT experiment reuses the public-source board configuration of
the earlier diagnostic. It lacks PPL and CTRR enforcement. There is no
installer target, deployment path, or change to the protected full probe.
The `LAB-ONLY` file marks this output. `lab-padding.nix` checks the
final const padding unit, which is built outside the component makefiles.
It receives DEVELOPMENT only for the DEVELOPMENT_T6000 target.

The linked development kernel passed the [link check](../t6000-link/README.md)
with 1,116 object members, then the [collection](../t6000-pack/README.md)
and [QEMU loader checks](../t6000-loader/README.md). This collection
contains no executable hardware drivers. The emulated MMU test reaches
an unsupported Apple register before C initialization.
