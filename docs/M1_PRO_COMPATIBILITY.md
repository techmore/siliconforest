# M1 Pro (J314s, T6000): what the code assumes and what blocks it

State: 31 December 2026, for roadmap issue #24 (SF-A, shared Apple platform services).
**The M1 Pro is not supported.** Nothing here has been built for it or booted on it, and the
existing hardware gates still refuse it. This is a host-side comparison of device tree facts with
constants in this repository.

```sh
python3 tools/m1_host_inventory.py inventory            # this machine, from /proc/device-tree
python3 tools/m1_host_inventory.py check                # exit 0 match, 77 blocked, 1 unreadable
python3 tools/m1_host_inventory.py check fixtures/apple-platform/t8103-j293.json
python3 tools/m1_host_inventory.py compare fixtures/apple-platform/t8103-j293.json \
    fixtures/apple-platform/t6000-j314s.json
python3 -m unittest tests.test_m1_host_inventory -v
```

The tool opens an allowlist of structural properties read-only, and the CPU part numbers in sysfs.
It does not open serial numbers or `/chosen`, and it rounds memory outwards to 1 GiB.

## Result

| Check | T8103 J293 | T6000 J314s | Needed before the M1 Pro can pass |
|---|---|---|---|
| `device-tree.board` | `apple,j293` | `apple,j314s` | A target profile of its own, after the rest |
| `device-tree.uart0` | `0x235200000` | `0x39b200000` | Per-target console address |
| `device-tree.pmgr` | `0x23b700000` | `0x28e080000` and further blocks | SF-A A2: domains from the device tree, several PMGR blocks |
| `device-tree.dart` | T8020 type | T6000 type | SF-A A5: the T6000 page-table format (42-bit output addresses) |
| `memory.dram-base` | `0x800000000` | `0x10000000000` | MCC carveout decoding for T6000; the register layout is not established here |
| `memory.physical-limit` | below 2^36 | above 2^40 | A 42-bit physical address kernel, and a review of every 2^36 check |
| `memory.proxy-window` | inside | outside | Launcher bounds per target |
| `aic.version` | 1 | 2 | An AICv2 driver |
| `aic.event-register` | in the one range | in a second range | The driver must map both |
| `aic.irq-number` | 605 (uart0) | 1097 (uart0) | Wider numbers, and the die field |
| `boot.soc-kernel` | T8103 | T6000 | A T6000 kernel configuration, build and image identity |
| `boot.cpu-count` | 8 | 10 | Launcher and hold page for more than 8 cores |
| `boot.cpu-clusters` | 2 | 3 | Comes with the T6000 kernel configuration |
| `boot.midr-parts` | `0x22`, `0x23` | `0x24`, `0x25` | Preflight and per-core settings for these parts |
| `boot.cpu-start` | run | **unproven** | The table has the offset for `0x6000`; nobody has run it |
| `boot.watchdog` | `0x23d2b0000` | `0x2922b0000` | Per-target address; it is the recovery path of a native boot |

Each entry of the check output names the file and text that makes the assumption. A test fails if
that text goes away, so a changed assumption has to be changed in the table too.

The AIC rows are the ones to respect most. The driver finds the controller through the device tree
without checking its version. By source reading, nothing in it would stop on an AICv2, and its
initial target writes at `0x3000` would land in the per-interrupt configuration array there.

## Not established

- The Apple device tree of a J314s. The kernel boots from that one, not from Linux's. The AIC
  version string, register lists, `/arm-io` ranges, `cpu-impl-reg` and the MCC layout are unread.
- The iBoot and OS firmware profile, and with it the GPU, SMC and DCP firmware interfaces.
- External reset and recovery on this machine. No boot experiment is justified without them.
- Other assumptions. The table covers the memory, AIC, device tree and boot constants found by
  searching this tree; the PCIe, GPU, display, sound and storage drivers have more of their own.
- Real T8103 output of this tool. The J293 column is from the public Linux sources.

## Sources

- Fixtures: Linux v6.16 device trees; file hashes are in each fixture.
- AIC register layouts: Linux v6.16 `drivers/irqchip/irq-apple-aic.c`, SHA-256
  `3adaa8053c14ac2cbdba011e2707aff80d4a857d9df363c47e6efb2292c8f062`.
- AIC driver and kernel limits: PureDarwin `c713d8fb9b048a38e2242d67e29b9957ced8c495`,
  [PDAppleAIC.cpp](https://github.com/PureDarwin/PureDarwin/blob/c713d8fb9b048a38e2242d67e29b9957ced8c495/src/Kernel/Extensions/PDArmPlatformExpert/PDAppleAIC.cpp) `5b49f84b2ae86c5f64f54b267f535cea551b9d43475bb71d66f5f6ad9821797a` and
  `board_config.h` `7d380bbfa94a59f041bef924bf77a9f18a2d5a19aca1b9237b0bb0b87dc4674d`. That
  `board_config.h` has a T6000 section (20 CPUs, 6 clusters, 42-bit physical addresses); no
  kernel recipe selects or builds it. [T6000_KERNEL_CONFIG.md](T6000_KERNEL_CONFIG.md) has an opt-in
  patch that selects it for a configuration check only.
- A J314s running Linux gave the same answer for every check as the T6000 fixture.
