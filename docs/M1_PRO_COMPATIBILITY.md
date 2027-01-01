# M1 Pro (J314s, T6000): what the code assumes and what blocks it

The development target is [MacBookPro18,3](../config/j314s.json). Run `make target`
on the 10-core laptop to compare the Linux device tree, AIC, CPU clusters, UART and
watchdog against this profile. Other configurations can differ. `make plan` reports
the offline installation decision. The original `check` command still compares with J293.

**Native boot remains blocked.** The release loader expects T8103.
The [offline development stage](../integrations/siliconforest/j314s-startup/) selects J314s directly. Run `make j314s-startup` for the linked call report.
The pinned J293 firmware, reset procedure and recovery records cannot certify T6000. The
[recovery assessment](../integrations/siliconforest/j314s-recovery/) lists outstanding checks.
The [first-core simulation](../integrations/siliconforest/j314s-first-core/) mounts the
compact root and stops at LAUNCHD_LOAD_PROTECT. It models Apple registers in QEMU.
`make j314s-kernel` builds a development link test only. It does not produce an installer.

Run `make target-audit` to index tracked references by file and line. This includes
historical reports, pinned controller copies and deliberate refusal tests. Numeric matches
need review before changes. The shell bench scripts require explicit addresses.
SF_HOST is the SiliconForest guest. SF_J293_LINUX and SF_J293_CONTROLLER are SSH
destinations for the original bench only. SF_J293_WORK is its reviewed controller directory.
Never substitute the laptop for a controller or redirect the old recovery flow to it.

```sh
python3 tools/m1_host_inventory.py identify             # read only board and SoC names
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

## Apple device tree check

Four Aurora J314s references and the live Apple device tree agree on the
AICv2 layout. Apple describes a single range and an event offset of 0xc000.
The translated event address is 0x28e10c000, matching Linux's second range.
The [offline checks](../integrations/siliconforest/j314s-aic/README.md)
also cover the CPU layout. These results do not demonstrate interrupt delivery.

## Not established

- The T6000 MCC register layout and carveout decoding.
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

## Rebuilding the loader on the J314s Linux host

`nix build --no-link --print-out-paths .#boot-stage1 .#boot-stage2` builds both
m1n1 stages on aarch64 Linux, with the RAM-root restriction. The second result's
`fit.txt` records the chainload size check. These are **T8103** stages.
They must not be installed on a J314s. The preview 12 catalog lists J313 only.
Aurora's preflight rejects both that catalog and the generic QEMU image on J314s.

The stage's CPU parser and EL2 acknowledgement helper accept an explicit board
capacity. The J314s test exercises IDs 1 through 9. The J293 runtime still
passes eight and rejects a count above eight. The two extra acknowledgement
words occupy zero padding in the same 16 KiB EL2 page. Assembling it still
reproduces the pinned page hash. Run these from the checkout with a C compiler,
ASan, UBSan, Clang, llvm-objcopy and Python available.

```sh
bash integrations/siliconforest/m1-native-boot/stub/build.sh --check
python3 -B integrations/siliconforest/m1-native-boot/b1/test_b1.py -v
```

The following offline components exercise the J314s differences. None changes
the installer allowlist or proves that a CPU starts.

- [Board selection](../integrations/siliconforest/t6000-kernel/README.md)
  compiles ARM64 objects against pinned XNU. Private AMCC code is excluded
  from the probe. The startup and cache paths remain blocked.
- [AICv2](../integrations/siliconforest/j314s-aic/README.md) checks the second
  event range and preserves UART interrupt 1097. Interrupt routing, masking
  and acknowledgement still need a driver.
- [DART2](../integrations/siliconforest/j314s-dart/README.md) compares entries
  with Aurora's pinned driver. The PCIe mapper still needs to select the
  format and validate RAM ownership, carveouts and device streams.

Before changing the stage's chip guard, verify the actual Apple device tree,
the kernel collection identity, reset vectors, per-core startup and the
independent recovery path. The Linux device tree cannot establish those.

### Development graphics collection progress

The [J314s lab loader](../integrations/siliconforest/t6000-loader/README.md)
now exercises the development T6000 kernel through processor bootstrap,
arm_vm_init and the return from serial_init on one emulated CPU. The
[Aura checks](../integrations/siliconforest/t6000-stage/README.md) compare
the ARM64 loader's graphics collection bytes and boot arguments with
the lab layout, and test both eight- and ten-CPU profiles offline.
Production still targets T8103. No J314s hardware boot has been observed.

### Disposable root test

The [RAM root experiment](../integrations/siliconforest/t6000-loader/README.md#mount-and-process-1-execution-attempt)
uses the T6000 kernel, a synthetic J314s device tree and an ARM64
virt-minimal filesystem. The guarded AICv1 driver declines AICv2.
The guest mounts md0 as ext4 and reaches a launchd execution attempt.
An entitlement-provider fault still blocks process 1. There is no verified
hardware boot, display driver, AICv2 delivery or installation path.

## J314s hardware and kernel observations

On the development laptop, the packed firmware tree and Linux both mapped
the NVMe reset provider to ANS2 at 0x28e5803b8. Firmware matched the board,
chip, single running CPU, UART, watchdog registers, watchdog version predicate
and USB0/USB1 checks. USB2 was not polled. No reset was performed. Neither
the raw tree nor device identifiers are included here.

The [runtime validation check](../integrations/siliconforest/t6000-entitlements/runtime-validation/check-boot.sh)
links the T6000 kernel, builds the storage collection and runs the guarded
QEMU test with signing enforcement enabled. Its inputs are the guarded
Extensions directory, graphics kext, compact RAM root and a new report
directory. A successful test currently means the root mounted and XNU
refused launchd with LOAD_PROTECT because the AMFI/CoreEntitlements provider
is missing. No userspace success is implied.
