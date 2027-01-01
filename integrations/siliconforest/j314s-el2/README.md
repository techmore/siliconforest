# J314s EL2 page to T6000 kernel entry

An offline test that runs the loader's real resident EL2 page into the real
T6000 kernel. It contacts no device and builds nothing bootable.

The [emulator path](../t6000-loader/README.md) enters XNU from its own
`el2.S`. The [CPU test](../t6000-smp/README.md) runs the page only as far as a
held core's wait loop. Neither ran the page's boot entry or a release into XNU.

## What runs

- The 16 KiB page is cut from the pinned Aura [link](../t6000-stage/aura-loader.nix)
  and must match the released hash. It is executed unmodified, with the four
  parameter words `pdsf_boot.c` writes.
- [entry.S](entry.S) calls it the way Aura's `main.c` does, with the HCR_EL2,
  timer and DAIF values from Aura's `exception.c`. In the boot and hold tests,
  registers that the page claims to set start with wrong values.
- [vm.py](vm.py) gives QEMU RAM at 1 TiB and at uart0's address. Stage 2 is off
  and XNU runs at its modeled physical addresses. MIDR is an M1 Pro Icestorm.
- QEMU lacks nine Apple registers the page uses. A breakpoint on each access
  reads or stores a value kept by the test, and nothing else is emulated.
  No instruction in the page or kernel is changed.

## Run

On AArch64 Linux, with a matched T6000 development kernel and collection:

```sh
export SF_LOADER=$(nix-build --no-out-link ../t6000-stage/aura-loader.nix)/loader.o
export SF_KERNEL=$k SF_KC=$kc/kernel
nix-shell --pure --keep SF_LOADER --keep SF_KERNEL --keep SF_KC \
  --run './run.sh /path/to/new-report-directory'
nix-build --no-out-link --option substitute false     # watchdog overlay
```

## Results

- The page enters the kernel at EL1 with the MMU and caches off, interrupts
  masked, and the boot arguments in x0. XNU prints its J314s checkpoint line,
  turns its MMU on and reaches `arm_init`, for four CPU_OVRD values and all
  four SPRR/AMX flag settings. One run continues through `PE_init_platform`
  to the first performance counter read.
- **The page needed no change for this path.**
- At `arm_init`, every other compared system register equals the emulator path.
  The differences are EL2 state, MIDR, and a stale SP_EL0 copy in QEMU.
  Counters and exception syndrome registers are not compared.
- The page and XNU both edit S3_5_C15_C5_0. The page clears bits 25:24 and XNU
  clears 23:20. The emulator's third reset value, 0x2a00000, has bit 25 set, a
  state the kernel cannot see after this page.
- With a J314s MIDR, the emulator path stops at XNU's first UART poll, because
  its stage 2 does not map uart0. Its earlier results therefore never ran
  XNU's J314s branch of `start_first_cpu`. The [console trace](../j314s-console-trace/README.md) exercises this branch
  with a modeled UART in a separate harness.
- A held core ignores a change of the RVBAR lock bit alone, then enters
  `LowResetVectorBase` at EL1 when the address changes.
- The page reports an unknown register at EL2, and a kernel fault before XNU
  sets its vectors. Page offset 0 stops without entering XNU.

## Watchdog mismatch

With `wdt=N`, `pdsf_boot.c` arms the SoC watchdog in case the kernel hangs. On
a plain boot, Aura's stage 2 has armed its own boot watchdog in the same
register, and `wdt_disarm_boot` clears it just before calling the page. The
kernel then starts with no watchdog, although the log says one is armed.

[watchdog.py](watchdog.py) fixes a private copy by using Aura's
`wdt_arm_seconds`, which takes ownership and reads the registers back. It goes
on top of the hold and CPU argument overlays. [test_watchdog.py](test_watchdog.py)
runs Aura’s `wdt.c`, both stage initialization branches and the final handoff
block extracted from `main.c` against ordinary memory. It exercises the actual
configuration parser and watchdog blocks for the three loader variants,
and [default.nix](default.nix) links the overlay into a complete stage 2 and
discards the image. Nothing in the release uses the overlay.

The private `j314s-startup` link runs `watchdog.py --startup src/pdsf_boot.c src/pdsf.c`.
The signed configuration must specify exactly one `wdt`. Plain boots require
30–170 seconds and an armed Aura boot watchdog. Trials require `wdt=178`,
matching Aura’s final trial rearm. Resume boots are refused because Aura
can replace the requested timeout on that path. The ordinary lab overlay
keeps the original parser. The host test models an already selected trial
and separate stage state. It does not run trial selection, dispatch, or XNU.

## Limits

- The Apple registers are storage only. Whether SPRR, GXF, AMX, pointer
  authentication keys and timer routing do the right thing on a T6000 is not
  tested. Neither are caches, real UART timing or the watchdog reset itself.
- Aura's shutdown steps before the call are not run, and `entry.S` stands in
  for them. The device tree and boot arguments are the synthetic fixtures.
- The public J314s trees hide the value of `wdt-version`. If Aura does not know
  the version, the overlay refuses to boot.
- The release test uses one core and a RAM word for RVBAR. It stops inside
  `reset_vector`, before the CPU data lookup.
- The T8103 check is unchanged, so T6000 is still refused. A pass is not
  evidence of a J314s boot.
