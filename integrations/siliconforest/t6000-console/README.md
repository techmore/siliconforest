# T6000 early console selection

State: 31 December 2026, for roadmap issue #24 (SF-A). **Opt-in, offline and never run on hardware.**
It answers item 3 of [T6000_KERNEL_CONFIG.md](../../../docs/T6000_KERNEL_CONFIG.md) only. There is
still no T6000 kernel, and this does not permit a boot.

`kernel-patches/0001-xnu-t6000-early-console-selection.patch` lets the one progress line that
`start.s` prints before the MMU is on go to the M1 Pro's uart0. It applies after `m1-bringup` 0001
and `m1-dcp` 0004. No kernel recipe lists it, and a test fails if any tracked file outside this
directory names it, documentation excepted.

| Build | Result |
|---|---|
| T8103 | The same bytes as without the patch: `0x235200000`, no new check |
| T6000 with `DARWIN_LAB_T6000_EARLY_CONSOLE=1` | `0x39b200000`, if `MIDR_EL1` names an M1 Pro core |
| T6000 without it, T6000 and T8103 together, any other board, RELEASE | `#error` |

On any other core a T6000 kernel skips the line before it touches a device. That includes the M1 Max,
whose uart0 is at the same address. J314s and J316s have the same SoC, so this check cannot tell
them apart.

## Tests

```sh
python3 integrations/siliconforest/t6000-console/test_t6000_console.py -v   # git and clang

# With the pinned source (also GNU make), and on a J314s running Linux:
SF_T6000_XNU=/nix/store/1qn67l5nl7kjms0wsik8q3nsp5ncr5gx-siliconforest-upstream-base-source/src/Kernel/xnu \
SF_T6000_DEVICE_TREE=/proc/device-tree \
    python3 integrations/siliconforest/t6000-console/test_t6000_console.py -v
```

Ordinary test discovery does not run them. Without the two variables `PinnedSourceTests` and
`DeviceTreeTests` are not defined, so a run that does not list them says nothing about either.

- The include is assembled for both boards. Its instruction words are then interpreted in Python
  against a simulated UART: which addresses are read and written, what is printed, every other part
  number, and a UART that never gets ready.
- `PinnedSourceTests` preprocesses all of `start.s` with the real makefile flags, with and without
  the patch.
- `DeviceTreeTests` compares a real J314s with the fixture. It reads device tree properties, not
  device registers.

## Where the numbers come from

- uart0 `0x39b200000`, `apple,s5l-uart`, AIC interrupt 1097: `serial@39b200000` of a J314s running
  Linux, the Linux v6.16 fixture `fixtures/apple-platform/t6000-j314s.json`, and the Aurora kernel's
  `t600x-die0.dtsi`, SHA-256 `c9370fcec9b8527ee7439d5a5a1e60bfa7d72934ad49eb91c9a4780c1a3d3321`.
- The register offsets and status bits are those the T8103 code already uses. Linux drives both
  UARTs with the same `apple,s5l-uart` entry of `samsung_tty.c`.
- Parts `0x24` and `0x25`: `APPLE_CPU_PART_M1_ICESTORM_PRO` and `_FIRESTORM_PRO` of Linux's
  `cputype.h`. The J314s above reports `0x612f0240` and `0x612f0250`.

## Not established

- That the line appears on a real M1 Pro. That needs uart0 clocked and configured by the loader, its
  pins routed to a cable, and EL1 entry with the MMU off. None of it was tried.
- The Apple device tree of a J314s, which is what XNU reads; the address is from Linux's.
- That `start.s` assembles for T6000. It was only preprocessed; only the include was assembled.
- Any console after this line. The later one is set up elsewhere, from the Apple device tree.
- The other items of the T6000 list. `caches_asm.s` still refuses T6000, and a test checks that.
