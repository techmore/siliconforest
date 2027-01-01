# M4 and M4 Pro Mac mini against the M1 Pro (J314s)

Checked 31 December 2026, for a first SiliconForest boot that can be undone. This is source and
public-record research. No Mac was contacted, nothing was built, and no gate was changed.

**No SiliconForest boot is recorded on any of these three Macs. Port the J314s first.** Both M4 minis
can boot Linux, so their hardware is reachable, but Apple's XNU refuses to compile for their cores
without SPTM, and the published source lacks the SPTM interface it needs. The M1 Pro has no such
block. If an M4 mini is used, take the base model (J773g) before the M4 Pro (J773s): its reset and USB
proxy have been used in a lab.

## Which Mac is it?

"M4 Mac mini" names two boards with different chips. Nothing here says which one anybody owns.

| | J314s (reference) | Base M4 mini | M4 Pro mini |
|---|---|---|---|
| Model identifier (`hw.model`) | `MacBookPro18,3` | `Mac16,10` | `Mac16,11` |
| Board (`hw.targettype`) | `J314s` | `J773g` | `J773s` |
| Board ID | `0x08` | `0x2a` | `0x02` |
| SoC and chip ID | T6000, `0x6000` | T8132, `0x8132` | T6040, `0x6040` |
| CPU parts (MIDR) | `0x24`, `0x25` | `0x52`, `0x53` | `0x54`, `0x55` |
| CPU cores sold | 8 or 10 | 10 (4P+6E) | 12 (8P+4E) or 14 (10P+4E) |
| XNU kernel configuration | `T6000` | `T8132` | **`T6041`** |
| `/arm-io` compatible in the Apple tree | `arm-io,t6000` | `arm-io,t8132` | **`arm-io,t6041`** |

The M4 Pro is T6040 in hardware and Linux, but uses the T6041 (M4 Max) name in XNU and in parts of
Apple's device tree. Code must check board and chip ID, not that string. To identify a Mac, run
`sysctl hw.model hw.targettype` in macOS, or read the `compatible` property in Linux.

Sources: [S1], [S2], [S3], [S4].

## What has booted, and what is only configured

| | J314s | J773g | J773s |
|---|---|---|---|
| **SiliconForest boot** | None found | None found | None found |
| SiliconForest profile | None | None | None |
| **Linux boot, observed** | Yes: a contributor's 8-core unit resumed from deep sleep [S5] | Yes: to the desktop, 16 and 17 December [S6] | Yes: owner reports for 12- and 14-core units, 11 and 12 December [S7] |
| Aurora validation board, desktop-boot row | Untested | Working on an older build | Untested; the owner reports are not entered there |
| Aurora installer | Enabled, marked experimental | Same | Same |
| Asahi installer | Supported | No | No |
| Mainline Linux device tree | Yes | Yes | Yes |

Limits on those results:

- They are **Linux** results. They show that the boot loader, memory setup, interrupts, storage and
  reset can work on the board. They do not show that XNU can.
- The validation board's current release has no confirmed rows on either mini: 0 of 55 on J773g (40
  are passes on older builds) and 0 of 57 on J773s.
- The first J773s installs failed. The boot loader rejected the board's memory controller, and the
  watchdog reset the Mac after about 125 seconds. That was fixed on 20 November [S7].
- A device tree, an installer entry or an XNU board section is configuration, not a boot.

SiliconForest itself has run on two Macs, both T8103: natively on the J293, and once from RAM under the
m1n1 hypervisor on the J313 (24 November) [S8]. `docs/M1_PRO_COMPATIBILITY.md` covers the J314s.

## Hardware differences that matter for a first boot

Addresses are CPU physical addresses from mainline Linux [S3]. The UART, watchdog and AIC addresses
of the three targets match their Apple device trees [S4], where they appear `0x200000000` lower.

| | J293 (today's code) | J314s | J773g | J773s |
|---|---|---|---|---|
| DRAM base | `0x800000000` | `0x10000000000` | `0x10000000000` | `0x10000000000` |
| Interrupt controller | AICv1 | AICv2 | **AICv3** | **AICv3** |
| AIC address | `0x23b100000` | `0x28e100000` | `0x381000000` | `0x502400000` |
| UART0 | `0x235200000` | `0x39b200000` | `0x3ad200000` | `0x429200000` |
| Watchdog | `0x23d2b0000` | `0x2922b0000` | `0x3882b0000` | `0x50836c000` |
| CPU clusters | 2 | 3 | 2 | 3 |
| XNU page-table protection | PPL or none | PPL or none | **SPTM required** | **SPTM required** |
| `CYC_OVRD` register | Usable | Usable | **Undefined** | **Undefined** |
| Execution window on secondary CPUs | No | No | **Yes** | **Yes** |
| Oldest macOS for the board | 11 | 12.0.1 | **15.1** | **15.1** |

- **Trap:** mainline's shared M4 file carries a placeholder `memory@800000000`. A live J773g tree gives
  a DRAM base of `0x10000000000`. Take it from the boot arguments, never from the DTS.
- All three targets need 42-bit physical addresses, so that J314s work carries over to the minis.
- The installer's macOS 13.5 stub firmware cannot be used on the minis.

## The main blocker: XNU on M4

Apple's newest public XNU is `xnu-12377.121.6` (17 June 2026) [S1]. It names both chips, which looks like
support but is not enough:

1. `board_config.h` has `T8132` (10 CPUs, 2 clusters) and `T6041` (16 CPUs, 3 clusters) sections. Both
   include `H16.h`.
2. `H16.h` stops a kernel build without SPTM: `#error "This platform requires SPTM; PPL has been
   deprecated."`
3. An SPTM build includes `<sptm/sptm_xnu.h>` and links `-lsptm_xnu` and
   `-lTrustedExecutionMonitor_Kernel`. The header is not in the tag, and no library source was found.
4. SiliconForest's base (PureDarwin `c713d8fb`) has a byte-identical `H16.h`. PureDarwin `main` on 31
   December (`d475298d`) has the same `#error`.

The M1 Pro is different. Its `T6000` section keeps a non-SPTM path, the same kind SiliconForest uses on
T8103. Apple's makefile turns SPTM on for T6000 in macOS builds, but the source does not require it.

There are two ways past this on M4. Neither has been shown with an open XNU:

- **Run without SPTM.** Use the base's own page-table code (`nos_arm_pmap`) and remove the guard in a
  reviewed patch. Every `HAS_*` feature in `H16.h` then needs review, because Apple no longer builds
  that combination. This is the smaller experiment.
- **Run with Apple's SPTM.** m1n1 and Aura can run stock macOS with SPTM under a hypervisor. That uses
  Apple's own binaries and is useful for tracing. An open kernel would still need the missing
  interface, and those binaries cannot be put in this repository.

## Boot loader differences on M4

- **Boot object.** iBoot starts SPTM only if the enrolled Mach-O has a nonzero `__TEXT_BOOT_EXEC` size
  (`kcbz`). Aura's object sets it to zero, so iBoot jumps straight to the loader [S9].
- **Secondary CPUs.** On such a boot, iBoot can lock a window (`CTXR_D`) on them. Aura measured on T8140
  that at EL2 they execute only inside it, **and at EL1 only outside it**. SiliconForest enters XNU at
  EL1, so Aura's Linux layout, with the kernel inside the window, would be wrong for it. The EL1 rule
  is not recorded for T8132 or T6040. The boot CPU is not confined, so **start with one CPU**.
- **The EL2 drop will fault.** `m1-native-boot/stub/el2_drop.S` reads and writes `CYC_OVRD`, which Aura
  documents as undefined from M4 on. That access must be skipped. The stub's SPRR, GXF and AMX setup
  also needs review; m1n1's M4 feature table omits the SPRR and AMX flags that M3 has.
- **The pinned m1n1 does not cover J773s.** `121fcbf3` knows both chip IDs and handles the T8132 memory
  controller, but not `mcc,t6041`, which T6040 uses. AsahiLinux m1n1 has had that since 11 October
  (`e9920b9`). Neither version has been tried here on a mini.

## Can a failed boot be undone?

| Means | J314s | J773g | J773s |
|---|---|---|---|
| Reset over USB-C from another Mac | Not tested | **Used in a lab**: reset, then USB proxy, 16 December [S6] | No record found |
| SoC watchdog returns the Mac | Not tested for this | Armed under Linux; expiry not recorded | **Used**: two kernels panicked and rebooted in about 15 s [S7] |
| USB proxy without touching the installed system | Not tested | Used, with a proxy-capable Stage 1 | Used, GravityLinux chain |
| DFU restore as last resort | Possible, outside `AGENTS.md` scope | Same | Same |

These are other people's setups, not evidence for a particular Mac. SiliconForest's recovery tool is
pinned to one J293, and the J293 result says nothing about a mini.

**Port conflict:** [Aurora's macvdmtool README][S10] says the debug port on an M4 mini is the **middle**
rear USB-C port. Apple's [DFU page][S10], dated 5 November 2026, gives the middle port only for minis
"introduced in 2025 or later", which puts these 2024 models at the **leftmost**. The redacted J773g tree
favours the middle: the port with the UART property has a 12-byte location name, which fits
`back-middle`. Confirm it on the machine before relying on it.

A mini also has no built-in screen or keyboard. Early display on J773s was unreliable, so plan for
serial or the USB proxy, not HDMI.

## What can be reused

| Piece | J314s | M4 minis |
|---|---|---|
| `tools/m1_host_inventory.py` | Works now: 16 blocked checks | Method reusable. Needs a fixture per board and checks for AICv3, SPTM and the execution window |
| One-entry diagnostic kernel (`m1-firstboot`) | Needs a T6000 build, UART, CPU parts | Same, plus the `H16.h` guard |
| m1n1 RAM launcher and J313 runbook | Reuse the procedure | Reuse the procedure; J773s needs a newer m1n1 |
| Native boot (`m1-native-boot`) | Rework addresses and CPU count | Also rework the EL2 stub and CPU start |
| `b1` boot stage | Refuses any chip but T8103. Keep that until a target passes | Same |
| AIC driver | Needs AICv2 | Needs AICv3. Mainline Linux drives both, so design one driver for v2 and v3 |
| Watchdog and UART drivers | New address | New address; Linux reuses its T8103 watchdog and S5L UART matches |
| J293 display, GPU, sound, Wi-Fi drivers | Not needed for first boot | Not needed for first boot |
| Aura boot object, memory-controller and CPU-start code | Not needed | Best reference. Check the licence before copying |

## Ranked next steps

Steps 1 to 5 need no device. Steps 6 to 8 need the owner's approval for a named Mac.

1. **Identify the machine.** Record `hw.model` and `hw.targettype`. Stop if it is not one of the three.
2. **Finish the J314s path first.** Build the T6000 diagnostic kernel without SPTM, with 42-bit addresses
   and per-board UART and watchdog values. It tests most of what the minis also need.
3. **Answer the M4 compile question cheaply.** In a throwaway tree, compile only the `T8132` kernel
   objects with the guard removed and `nos_arm_pmap` selected. List each failure. Do not stub any. If
   this does not converge, the minis stop here.
4. **Add J773g and J773s fixtures** and the missing checks to the inventory tool. Keep both boards
   blocked. Use separate fixtures; never derive one from the other.
5. **Design the interrupt driver for AICv2 and AICv3 together**, with the version check the current
   driver lacks.
6. **Prove recovery before any XNU.** On the chosen Mac: confirm the debug port, reset into the USB proxy
   and back to the normal system three times, then let the watchdog expire once. macOS must stay
   installed and remain the default.
7. **Run the diagnostic entry from RAM, on one CPU.** It prints one line and parks, as on the J293. Arm
   the watchdog first. Write nothing to internal storage.
8. **Only then** try kernel initialization, and after that secondary CPUs. Measure the EL1 window rule
   on T8132 before releasing one.

J773s goes last. It has everything hard about J773g, plus a third cluster, two core counts and no
recorded external reset.

## Not established

- Whether the M4 kernel compiles or runs without SPTM. Step 3 answers the first half.
- Whether the EL1 window rule from T8140 holds on T8132 and T6040.
- Whether an external reset works on J314s or J773s.
- The live Apple tree of a J314s. The published one comes from a restore image, with board and chip IDs
  zeroed. It does settle one point `docs/M1_PRO_COMPATIBILITY.md` left open: its AIC is `aic,2`.
- The exact firmware on any Mac that would be used.

## Sources

All read on 31 December 2026. Dates are commit or publication dates.

- **[S1]** Apple XNU [`xnu-12377.121.6`](https://github.com/apple-oss-distributions/xnu/tree/ac9718fb1af618d5ce8678d0dc6e8a58f252216f),
  `ac9718fb`, 17 June 2026:
  [`H16.h`](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/pexpert/pexpert/arm64/H16.h),
  [`board_config.h`](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/pexpert/pexpert/arm64/board_config.h),
  [`MakeInc.def`](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/makedefs/MakeInc.def),
  [model list in `README.md`](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/README.md).
  PureDarwin base `c713d8fb9b048a38e2242d67e29b9957ced8c495`, as pinned by `sources.lock` for the kernel. Its `H16.h` is git blob
  `5605b3081735137cbcac4fd64684153dac2fd6a8` in both.
- **[S2]** Apple [Mac mini (2024) specifications](https://support.apple.com/en-us/121555). Aurora
  hardware-validation `c35d3f73`, 1 January 2027 UTC:
  [J773g](https://github.com/aurora-silicon/hardware-validation/blob/c35d3f7361a8145721914cb344cb85f302a7735e/Boards/j773g.md),
  [J773s](https://github.com/aurora-silicon/hardware-validation/blob/c35d3f7361a8145721914cb344cb85f302a7735e/Boards/j773s.md),
  [J314s](https://github.com/aurora-silicon/hardware-validation/blob/c35d3f7361a8145721914cb344cb85f302a7735e/Boards/j314s.md).
- **[S3]** Linux mainline `4282ca89`, 31 December 2026:
  [`t8132.dtsi`](https://github.com/torvalds/linux/blob/4282ca8931bb8199f569bb2bb46752b22b6b31f4/arch/arm64/boot/dts/apple/t8132.dtsi),
  [`t6041.dtsi`](https://github.com/torvalds/linux/blob/4282ca8931bb8199f569bb2bb46752b22b6b31f4/arch/arm64/boot/dts/apple/t6041.dtsi),
  [`t8132-j773g.dts`](https://github.com/torvalds/linux/blob/4282ca8931bb8199f569bb2bb46752b22b6b31f4/arch/arm64/boot/dts/apple/t8132-j773g.dts),
  [`t6040-j773s.dts`](https://github.com/torvalds/linux/blob/4282ca8931bb8199f569bb2bb46752b22b6b31f4/arch/arm64/boot/dts/apple/t6040-j773s.dts).
  J293 and J314s values are from this repository's v6.16 fixtures.
- **[S4]** Apple device trees, aurora-silicon/adt-collection `95ab7268`, 26 December 2026:
  [live J773g, 27.2](https://github.com/aurora-silicon/adt-collection/blob/95ab72681e49537014eccc4dcb8ae57774313e9b/live/27.2/t8132-j773g.txt),
  [live J773s, 26.6.2](https://github.com/aurora-silicon/adt-collection/blob/95ab72681e49537014eccc4dcb8ae57774313e9b/live/26.6.2/t6040-j773s.txt),
  [restore-image J314s, 27.2](https://github.com/aurora-silicon/adt-collection/blob/95ab72681e49537014eccc4dcb8ae57774313e9b/extracted/27.2/t6000-j314s.txt).
- **[S5]** [J314s deep-sleep report](https://github.com/aurora-silicon/hardware-validation/blob/c35d3f7361a8145721914cb344cb85f302a7735e/evidence/j314s/20261214-linux5923-deep-resume.md),
  14 December 2026. Its board page calls the start "only partly shown".
- **[S6]** J773g lab records:
  [16 December](https://github.com/aurora-silicon/hardware-validation/blob/c35d3f7361a8145721914cb344cb85f302a7735e/evidence/j773g/rtb1-e5ad5200.txt)
  (reset from another Mac, USB proxy, watchdog armed) and
  [17 December](https://github.com/aurora-silicon/hardware-validation/blob/c35d3f7361a8145721914cb344cb85f302a7735e/evidence/j773g/20261217-paired-74.md).
- **[S7]** J773s, aurora-silicon/linux issue 1479:
  [12-core, 12 December](https://github.com/aurora-silicon/linux/issues/1479#issuecomment-7646963222),
  [14-core, 11 December](https://github.com/aurora-silicon/linux/issues/1479#issuecomment-7630012802),
  [watchdog returns, 11 December](https://github.com/aurora-silicon/linux/issues/1479#issuecomment-7613940612),
  [first failure explained, 14 November](https://github.com/aurora-silicon/linux/issues/1479#issuecomment-6880335545).
  Fix: [aura#253](https://github.com/aurora-silicon/aura/pull/253), merged 20 November.
- **[S8]** SiliconForest upstream `main`
  [`3f6aa4d2`](https://github.com/chriskearney/siliconforest/tree/3f6aa4d2452e9fae47377df2606d12dd3b33ee41),
  26 November 2026. Its published branches, `origin` at `5073a6af` and the fork's `m6-lab` at `03ac56e6`
  (a QEMU check on an M6) hold no M4 mini port. J313 run:
  [`95cd8f43`](https://github.com/chriskearney/siliconforest/commit/95cd8f431d698fd8d3dfdeb7f8b824b2e6a98b8b).
- **[S9]** Aura `a32c0cea`, 1 January 2027 UTC:
  [`macho-boot-object.md`](https://github.com/aurora-silicon/aura/blob/a32c0cea365bc8c3cf30b13a03fdcca3327ca06d/docs/macho-boot-object.md).
  AsahiLinux m1n1 [`e7183b64`](https://github.com/AsahiLinux/m1n1/tree/e7183b6424838460052e637ffd0222bee0804fd7),
  30 December 2026: `src/chickens.c`, `src/mcc.c`, `src/smp.c`, `proxyclient/tools/run_guest.py`.
  Pinned omacom/m1n1 `121fcbf35d4501814b58ca5347926a4173b6a512`, 3 November 2026.
- **[S10]** [Aurora macvdmtool](https://github.com/aurora-silicon/macvdmtool/tree/ef448917f36e2d51bea6bc4fefb9dfcf2faa4656),
  `ef448917`, 29 December 2026. Apple,
  [How to identify the DFU port on Mac](https://support.apple.com/en-us/120694), 5 November 2026.
- **Installers.** Aurora `main`
  [`6268e594`](https://github.com/aurora-silicon/aurora-installer/tree/6268e59467ec0971b2beb8fd76dbcbf0fb3e15dd),
  31 December 2026: `NativeInspectionPolicySource.swift` and `ExperimentalMac.swift`. Asahi
  [`26f184ef`](https://github.com/AsahiLinux/asahi-installer/tree/26f184ef994d85bfc0041eb3f82d4a7c48d76272),
  30 December 2026: `src/main.py`.
- **Asahi support status.** [M4 table](https://asahilinux.org/docs/platform/feature-support/m4/), last changed
  16 November 2026 (`779c562c`). It lists AICv3, UART and watchdog for M4 and M4 Pro, DART as not started,
  and no installer.

[S1]: #sources
[S2]: #sources
[S3]: #sources
[S4]: #sources
[S5]: #sources
[S6]: #sources
[S7]: #sources
[S8]: #sources
[S9]: #sources
[S10]: #sources
