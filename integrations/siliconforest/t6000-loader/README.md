# J314s address layout and ARM64 entry test

From this directory on aarch64-linux, enter the pinned shell with
`nix-shell --pure`. Supply an existing unmodified RELEASE_ARM64_VIRT
kernel collection for the default control.

```sh
python3 -B check.py /path/to/virt/collection/kernel
```

To select the lab T6000 path, supply both artifacts. This first runs
`t6000-collection/check_collection.py`'s `inspect_pair` on the exact bytes
under test. A mismatched VIRT pair is rejected with exit 77.

```sh
python3 -B check.py --t6000-kernel /path/to/kernel.development.t6000 /path/to/collection/kernel
```

The default run compiles the existing b1 host driver and pdsf.c with ASan
and UBSan. It checks a truncated fileset, compares pdsf_macho_info and every
pdsf_macho_load output byte against the existing b1 model, then compares
pdsf_layout against automatic and fixed placements. It also tests
insufficient RAM, misalignment and overlap with the stage.

The public J314s fixture supplies a 1 TiB base and placeholder 8 GiB size.
The existing test_b1 high-water offset, reserve and payload sizes are model
inputs. The synthetic J314s tree is zero-padded to that startup tree size.
Firmware, trust cache and ramdisk space are reserved in the arithmetic only.

QEMU virt TCG maps a low RAM bank at the modeled addresses via a temporary
EL1 translation table. The harness supplies the boot_args prefix in memory,
sets x0 and branches to the exact loaded entry. The default test observes
the entry and its first direct branch destination via a private Unix GDB
socket, then terminates the VM. The guest needs only the first 512 MiB for
this test. The test exercises neither a native EL2 transition nor a complete
XNU boot. Firmware, real DRAM geometry, device initialization, carve-outs
and hardware support remain unverified.

## Bootstrap check

To exercise the next step in the pinned startup assembly, add
`--bootstrap` to either command. QEMU stops on the DSB ISH immediately
before the branch into common_start. The test checks that x20 still holds
boot_args, that x25 names an aligned four-page allocation, and that
XNU's low and high L1 entries reference L2 tables mapping the same initial
32 MiB block. These are tables built by guest code. QEMU is still using the
harness's translation regime. The test stops before XNU switches to its own
tables or initializes any devices.

`./lab-check` builds the isolated development kernel, verifies its matching
link files, builds the codeless collection, and runs this check. It accepts
an existing absolute lab output directory as its only optional argument.
Run with Nix, Python 3.11+, cc with ASan and UBSan, clang, llvm-objcopy and
qemu-system-aarch64 on PATH. No system installation is performed.

## T6000 MMU checkpoint

Use `--stage2` in place of `--bootstrap` with the matching T6000 pair.
This is a separate QEMU EL2 translation harness. The CPU enters XNU at
EL1 with the stage 1 MMU off. A three-level 4 KiB stage 2 translation
maps 512 MiB of IPA space at 1 TiB to QEMU RAM. The harness stops after
observing XNU enable its own MMU and reading the matching instruction at
the high kernel mapping. It verifies that the Apple CPU_OVRD read then
vectors into the high exception table on generic QEMU. Exit 0 means this
expected stop was observed. No faulting instruction is skipped. This
does not establish arm_init entry, device initialization or hardware boot.
The stage 2 name refers to address translation, not the m1n1 bootloader.

## Optional CPU_OVRD model

```sh
python3 -B check.py --stage2 --cpu-ovrd --t6000-kernel "$lab/System/Library/Kernels/kernel.development.t6000" "$graphics/kernel"
```

This first runs the unchanged generic register-fault check. Three additional
single-vCPU TCG runs use HCR_EL2.TIDCP and a separate EL2 vector table.
[QEMU's translator](https://github.com/qemu/qemu/blob/v10.2.4/target/arm/tcg/translate-a64.c#L2775-L2790)
checks that trap before raising an undefined-register exception.
[Inferno's Apple A13 model](https://github.com/ChefKissInc/Inferno/blob/cc4302a99167abec69b714cfd00c38caece7e7de/hw/arm/apple-silicon/a13.c#L551)
provides a precedent for a zero-initialized register at this encoding.
Actual T6000 reset state is not established.

The monitor accepts only the cold startup MRS X9 and corresponding MSR X9
at S3_5_C15_C5_0. It stores the per-CPU value in EL2 RAM. XNU executes the
intervening AND. The test checks syndrome, storage, resume PC and register
preservation. It tests zero, all mask bits set, and both IRQ/FIQ disable
fields with a separate power bit retained. Other trapped encodings and
unexpected writes stop at EL2 with ESR and ELR in x10 and x11.

The checkpoint verifies virtual boot arguments and the stack adjustment
of the first instruction of the pinned arm_init. It stops there. There is
no model for interrupt delivery, power transitions, Apple devices or SMP.
Nothing is written into the kernel or its collection.

## Optional arm_init fault trace

From this directory, reproduce against the local graphics collection with

```sh
nix-shell --pure --run '
  r=../../../../results/j314s
  python3 -B check.py --stage2 --cpu-ovrd --trace-arm-init \
    --t6000-kernel "$r/lab/System/Library/Kernels/kernel.development.t6000" \
    "$r/graphics/kernel"
'
```

The generic CPU_OVRD fault control still runs first. Each modeled reset
continues from the verified prologue through eleven ordered QEMU TCG
breakpoints. The harness checks a 15-second deadline before each continue
and retains the eight-second socket timeout. The linked instruction sites
are specific to lab kernel UUID `10c03e0d28d33be4a7835b5c8aebee0b`.
The guest executes the intervening instructions unchanged.

All three runs copied 0x480 bytes of boot arguments and entered
`PE_init_platform(0, copy)`. In `pe_arm_get_soc_base_phys`,
`SecureDTGetProperty` returned 0xffffffff for the synthetic `arm-io`
node's missing `device_type`. The output pointer was zero. The caller
passed NULL to `strlcpy`, which called `strlen`. Its `ldr q0, [x1]`
at 0xfffffe001266b34c faulted with x1 zero. The trace reads ESR_EL1
0x96000005 (same-EL data abort, level 1 translation fault), FAR_EL1 zero
and ELR_EL1 equal to the load PC at the first vector instruction.

Exit 0 for this command confirms reproduction of the exact abort.

## Aurora restore fixture

Add `--restore-device-type` to the command above to run three more
modeled resets after the generic control and the missing-property tests.
Only the loader's local synthetic tree gains `/arm-io/device_type`.
Aurora ADT revision `95ab72681e49537014eccc4dcb8ae57774313e9b` reports
`zeroes(0x6)` in `extracted/<version>/t6000-j314s.txt` for 13.5, 26.6.2,
27.2 and 27.3. The fixture uses those six zero bytes. Aurora's exporter
can replace values with length-matched zeroes, so the original firmware
string remains unknown.

The same deadline and exception breakpoint cover 13 ordered stops per
corrected run. On the matched graphics collection all three runs returned
status 1 and a non-NULL pointer to the six bytes. `strlcpy` returned 0
and produced an empty string. `pe_arm_get_soc_base_phys` returned
`0x200000000`. The trace follows the returns from `pe_identify_machine`
and `PE_init_platform(0, copy)`, stopping back in `arm_init` at
`0xfffffe0012ca3890`. See `qemu_tcg.restore_device_type` in the JSON.
This checks early control flow only. Device initialization and hardware
boot remain unverified.

## Optional cold PMU initialization

Run the J314s ten-core tree on one TCG vCPU. Include all earlier controls
with the following command.

```sh
nix-shell --pure --run '
  r=../../../../results/j314s
  python3 -B check.py --stage2 --cpu-ovrd --trace-arm-init \
    --restore-device-type --j314s-topology --pmu-init \
    --t6000-kernel "$r/lab/System/Library/Kernels/kernel.development.t6000" \
    "$r/graphics/kernel"
'
```

Without `--pmu-init`, the topology runs stop on the first PMCR0 read in
`_cpc_counter_set_value` (ESR 0x62307ec1). With it, those runs still
execute first. Three additional runs anchor an EL2 register file to that
observed instruction. The pinned kernel disassembly supplies the register
sites, operands and order. The counter numbering follows Linux
`arch/arm64/include/asm/apple_m1_pmu.h`, including CRm 9 and 10 for
PMC8 and PMC9. A disabled zero PMCR0 is a model assumption.

EL2 checks the exact syndrome and PC on each access. Ten PMCR0 reads
alternate with ten PMC writes. At the return from `_cpc_counters_resync`,
the test compares the EL2 slots against XNU's own in-memory snapshots.
A final control read, PMCR1 and PMCR0 writes and eight clears of PMC2–9
complete the 31-access sequence. Physical inspection uses QEMU's read
mode with virtual addressing restored before resuming. No cycles,
instructions, interrupt delivery or active counter reads are modeled.

The reset writes PMCR0 0x3403 and PMCR1 0x30300. XNU returns from
`_cpu_init` and `_processor_bootstrap`. The next unhandled instruction is
`mrs x13, S3_5_C15_C4_0` at `_set_bp_ret+0xc` (ESR 0x62317da9).
The harness verifies this stop and leaves the instruction unhandled.
This is before `arm_vm_init`. No real CPU, firmware or device is accessed.

## J314s virtual memory and serial entry

Append `--bp-ret` to the PMU invocation. The existing stop at
`_set_bp_ret` remains a control. Three further fixtures each run once per
CPU_OVRD reset value. Only the matched kernel and guest EL2 monitor are used.

The monitor services one read and one write of S3_5_C15_C4_0 at the
two verified instruction addresses. The synthetic initial value 0x51
makes preservation of unrelated bits observable. XNU selects bits 3:2
itself. The trace checks the final value and the return PC. This models
register storage only, with no branch prediction behavior.

* `bp_ret` adds the complete 8 GiB fixture's DRAM bounds. XNU copies
  them and enters arm_vm_init, where the missing boot seed triggers
  the expected panic.
* `vm_seed` adds 256 fresh bytes per run and raises the backed guest
  window from 512 MiB to 1 GiB for early VM allocations. The absent
  /chosen/memory-map triggers BRK 0xbffc in arm_vm_prot_init.
* `vm_map` adds DeviceTree, BootArgs and Kernel-mach_header entries and
  /defaults. Without /defaults the observed pmap_bootstrap BRK was at
  linked PC 0xfffffe0007582270. The completed fixture returns from
  arm_vm_init and serial_init. The latter returns x0=0 on all three runs.
  This does not establish console output. Only one virtual CPU executes.

No entropy is committed or included in the JSON. The transient guest tree
lives in the run's temporary directory. The modeled DRAM span is larger
than the backed window. The harness stops before normal startup and
cannot establish a usable root filesystem, display or hardware handoff.

For a shorter development cycle add `--quick` to the command with
`--bp-ret`. This runs every selected fixture at CPU_OVRD reset zero only
and marks the report with `quick: true`. Omit it for all three resets.

### Kernel bootstrap and selected UART

The unselected serial path now continues beyond the return above. In
`vm_map`, XNU returns from early startup and its second platform call,
enters cpu_timebase_init, machine_startup and kernel_bootstrap, then
reads active PMC0 in cpc_cycles_instrs_spec. The harness checks the
instruction, syndrome 0x6230be61 and slid ELR before reporting
`ACTIVE_PMC0_TRAP`. The monitor only holds cold register state. It does
not supply cycle or instruction counts to the kernel's accounting code.

Add `--uart` to also test the selected Samsung-compatible UART independently.
The synthetic /defaults/serial-device selects uart0 by phandle. EL2
stops on the first unmapped write in ml_io_write. The test reconstructs
the guest physical address from HPFAR_EL2 and FAR_EL2 and checks the
32-bit store of 0x405 to UCON at 0x39b200004. No write reaches hardware
or an emulated UART. Run `python3 -B serial_fixture.py` for tree checks.

## Scheduler, UART output and IOKit

To run the later single-CPU checks in the same shell as the PMU example,
set `kernel` to the standalone T6000 lab kernel. Set `graphics` and
`crypto_layout` to the two output directories from the
[graphics build](../t6000-graphics/README.md).

```bash
flags=(--stage2 --cpu-ovrd --trace-arm-init --restore-device-type
       --j314s-topology --pmu-init --bp-ret --active-pmc --iokit
       --uart --uart-model --console --t6000-kernel "$kernel")
python3 -B check.py "${flags[@]}" "$graphics/kernel" > baseline.json
python3 -B check.py "${flags[@]}" --platform "$crypto_layout/kernel" > platform.json
python3 -B serial_fixture.py
python3 -B timer_fixture.py
```

These commands run separate virtual resets for each fixture. A successful
report includes expected failure controls. It never authorizes installation.

* `--active-pmc` models the two verified MRS sites in cpc_cycles_instrs_spec.
  The cycle proxy advances with virtual timer ticks and the instruction
  proxy adds one per snapshot. The monitor rejects other sites and stops
  after at most 512 pairs. Neither value measures hardware performance.
  XNU enters kernel_bootstrap_thread through its continuation.
* `--uart-model` records four setup writes and verifies serial_init returns
  one. `--console` repeats initialization and captures XNU's own early
  kprintf bytes through a synchronous 1 KiB transmit buffer. Each byte
  requires a status poll. There is no receiver or interrupt delivery.
  The console reports no video. The interrupt controller and timer are
  discovered and mapped. The trace stops before actual timer operation.
* `--iokit` traces the scheduler and startup extensions. The first store
  into a pageable OSKext segment faults. The debugger releases its vector
  breakpoint, observes XNU retry the store, and checks the copy returns.
  The six-extension control returns from PE_init_iokit, then faults
  reading the missing context-size callback at address 0x150.
* `--platform` selects the seven-extension comparison. It checks entry
  into register_crypto_functions, context initialization, and the
  calls after PE_init_iokit through the static trust cache call's return.
  The development image reports that Image4/AMFI is unavailable. A return
  does not imply trust cache loading or a production security configuration.

The root compatible strings, AIC phandle 130, UART parent and AIC timebase
phandle 131 follow Aurora's 27.3 t6000-j314s tree at the revision above.
No personal firmware data is required. The timer and console fixtures
model discovery separately from the scheduler and platform checks.

The platform trace supplies a synthetic, empty 8 KiB V3 NVRAM proxy and
an options node, then stops at the first instruction of bsd_init. Run
`python3 -B nvram_fixture.py` to exercise the input checks. XNU accepted
the proxy in three resets. Neither firmware variables nor host disks are
read. The unguarded SFArmPlatformExpert in this experiment is an AICv1
driver. Continuing that build reaches a read of the AICv2 page at
0x28e100004. The lab monitor leaves that range unmapped.

## RAM root

Use the guarded platform expert for the root experiment. Its AICv1
driver rejects the AICv2 controller before legacy register access.
The guest cannot receive device interrupts through this driver.
The synthetic per-cluster ACC and CPM ranges reserve separate unmapped
addresses for discovery. Any access still traps at EL2.

From the loader directory, with a matching stock virt-minimal GPT image
and the same Nix input paths as above, use a new private output path.

```bash
python3 -B ../t6000-stage/extract-root.py "$image" "$root_file"
guarded=$(nix-build --no-out-link ../t6000-graphics/aic-guard.nix --arg drivers "$drivers")
ram_kc=$(nix-build --no-out-link ../t6000-graphics/pthread-kc.nix \
  --arg drivers "$guarded" --arg kernel "$kernel" \
  --arg graphics "$gfx/System/Library/Extensions/IOGraphicsFamily.kext")
python3 -B check.py "${flags[@]}" --platform --ram-root "$root_file" "$ram_kc/kernel"
```

The extractor checks the ext4 volume and ARM64 launchd before and
after shrinking the copy. QEMU loads the raw file into guest RAM. No
host block device is passed through. The loader publishes the physical
byte range at /chosen/memory-map/RAMDisk and supplies rd=md0. The
MD0_REGISTERED stop checks both mdevadd and mdevlookup. This precedes
a filesystem mount.

## Mount and process 1 execution attempt

The next build adds the stock SFDiskImages2 controller. Its IOResources
personality loads IOStorageFamily so that setRootMedia can find the
IOBlockStorageDriver class even for a memory disk. Use the same inputs
as the RAM root example.

```bash
storage=$(nix-build --no-out-link ../t6000-graphics/storage-kc.nix \
  --arg drivers "$guarded" --arg kernel "$kernel" \
  --arg graphics "$gfx/System/Library/Extensions/IOGraphicsFamily.kext")
python3 -B check.py "${flags[@]}" --platform --ram-root "$root_file" \
  --launchd "$storage/kernel" > launchd-attempt.json
```

This test checks that the memory device returned by mdevadd matches
mdevlookup, IOFindBSDRoot reports md0, and vfs_mountroot returns zero.
It observes the actual /sbin/launchd argument and entry to exec_mach_imgact.
The device major is assigned at runtime. The minor must be zero.

A separate continuation of the matched lab collection reported a data
abort at linked PC 0xfffffe0007965738 inside accelerate_entitlement_queries.
The fault address was 0x1a0. The AMFI function table was absent. The
existing permissive stand-in and stub are excluded. The test establishes
neither successful exec nor a running userspace. The 368 MiB root is a
private copy of the ARM64 virt-minimal filesystem. It is never deployed
or included in version control.

## J314s panel and AICv2 discovery

This variant uses the read-only AICv2 probe and the RAM root from the
previous section. Supply the original driver tree in `drivers`. Keep the
generated frames and reports outside the repository.

```bash
v2=$(nix-build --no-out-link ../t6000-graphics/aic-v2.nix --arg drivers "$drivers")
probe_kc=$(nix-build --no-out-link ../t6000-graphics/storage-kc.nix \
  --arg aicProbe true --arg drivers "$v2" --arg kernel "$kernel" \
  --arg graphics "$gfx/System/Library/Extensions/IOGraphicsFamily.kext")
python3 -B check.py "${flags[@]}" --platform --ram-root "$root_file" \
  --launchd --aic-probe --panel-dir "$results/frames" "$probe_kc/kernel" > "$results/boot.json"
ffmpeg -f rawvideo -pixel_format x2rgb10le -video_size 3024x1964 \
  -i "$results/frames/panel-00000000.x2rgb10le" -frames:v 1 "$results/boot.png"
```

The AICv2 model accepts two loads at the matched driver instruction, first
INFO1 then INFO3. Synthetic counts of 1,500 and 2,048 exercise discovery.
The monitor rejects writes and unrecognized accesses. This does not test
interrupt delivery. Without the model the first read traps at 0x28e100004.

The 30-bit, double-scale Boot_Video record points to reserved guest memory
192 MiB above the synthetic DRAM base. The VM uses display mode 2 and
verbose boot. Captures contain XNU's actual console pixels, one per reset,
with hashes in the report. A temporary RAM backing file exists only during
the test. The private output directory must not already exist. No hardware
scanout, DCP initialization or GPU acceleration is implied.

### Reproducing the first executable fault

Add `--trace-amfi` to the `--launchd` run above. This is a negative
control for the matched DEVELOPMENT kernel. The trace follows the Mach-O
loader, code signature and UBC paths, verifies both ARM64 loads and the
empty AMFI table, then observes the guest exception before its handler.
A report ending in `LAUNCHD_AMFI_DATA_ABORT` means the kernel faulted
before userspace. A new provider requires a separate success test.
No guest registers are changed to advance execution.

Run [the DT checker](../t6000-reservations/README.md) on the resulting
report. The panel address is a guest fixture only. Actual display memory
must come from the firmware handoff on each boot.

### Rebuilt kernel process 1 comparison

From this directory use the guarded AICv1 driver set and graphics path
from the storage example. The observer resolves symbols with llvm-nm on
the matching standalone DEVELOPMENT kernel. It runs the real ARM64 guest
under TCG and does not change guest registers. Each run stops before
userspace.

```bash
denial=$(nix-build --no-out-link ../t6000-entitlements)
k="$denial/System/Library/Kernels/kernel.development.t6000"
kc=$(nix-build --no-out-link ../t6000-graphics/storage-kc.nix \
  --arg drivers "$guarded" --arg kernel "$k" \
  --arg graphics "$gfx/System/Library/Extensions/IOGraphicsFamily.kext")
python3 -B runtime.py "$k" "$kc/kernel" "$results/compact.ext4"
python3 -B runtime.py "$kernel" "$storage/kernel" "$results/compact.ext4" --control
```

The control stops at the original entitlement query with both provider
pointers absent. The denial build must emit the missing-provider diagnostic
and return LOAD_PROTECT (6) to the Mach-O caller. Both require a successful
mount and a /sbin/launchd attempt. This checks an error path only. It
does not exercise a registered AMFI runtime or prove a recoverable boot.

### Snapshot kernel runtime check

Using the same guarded extension and IOGraphicsFamily inputs as above:

```bash
lab=$(nix-build --no-out-link ../t6000-entitlements/runtime-snapshot/readonly.nix)
k="$lab/System/Library/Kernels/kernel.development.t6000"
kc=$(nix-build --no-out-link ../t6000-graphics/storage-kc.nix \
  --arg drivers "$guarded" --arg kernel "$k" \
  --arg graphics "$gfx/System/Library/Extensions/IOGraphicsFamily.kext")
python3 -B runtime.py "$k" "$kc/kernel" "$results/compact.ext4" --require-enforcement
```

The test checks the standalone symbols against the matched collection, reads
the system and process signing flags and the MAC process and vnode flags at
Mach-O entry, then checks md0 and the mount reached through rootvnode. It
checks the pinned ARM64 accessor instructions before using structure offsets.
The expected **negative** outcome remains LOAD_PROTECT. No policy or trust
provider is substituted. Omitting the option records these values for the
older control kernels without requiring enforcement.
