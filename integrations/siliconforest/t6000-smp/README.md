# J314s secondary CPU acknowledgements

Offline sequential and concurrent ARM64 tests of the ten-core T6000 layout. From
this directory, point the two variables at existing source checkouts.

```sh
export SF_AURA="$HOME/Projects/aurora-installer/aura"
export SF_ADT_COLLECTION="$HOME/Projects/siliconforest-vm/aurora-adt"
nix-shell --pure --keep SF_AURA --keep SF_ADT_COLLECTION \
  --option substitute false --run 'python3 -B test_smp.py -v'
```

Tested with Aura revision `11f47bfdc777da4dbbc44524ffe83883099c4c5e`
and Aurora ADT revision `95ab72681e49537014eccc4dcb8ae57774313e9b`.
The [restore-tree hashes](../j314s-aic/test_aurora_adt.py) cover 13.5,
26.6.2, 27.2 and 27.3. No live machine tree or device is opened.

## From inventory to held cores

Aura src/smp.c indexes by cpu-id, decodes core from reg bits 7..0 and
cluster from bits 10..8, and records the cpu-impl-reg base. The planner
accepts each ID once and checks the exact register range, cluster and
[Linux MPIDR](../../../fixtures/apple-platform/t6000-j314s.json). For
the performance cores, Linux's affinity has an additional 0x10000 bit.
The implementation register addresses are compared as numbers only.

| CPUs | Cluster | Apple reg | Linux MPIDR | EL2 offsets |
| --- | --- | --- | --- | --- |
| 0–1 | Icestorm 0 | 0–1 | 0–1 | 0x3f40 reserved, 0x3f48 |
| 2–5 | Firestorm 1 | 0x100–0x103 | 0x10100–0x10103 | 0x3f50–0x3f68 |
| 6–9 | Firestorm 2 | 0x200–0x203 | 0x10200–0x10203 | 0x3f70–0x3f88 |

This profile requires an explicit single `cpus=10 sfcpuheld=1` pair, a
running mask of 1 and an alive mask of 0x3ff. Those masks are test inputs.
The restore trees have placeholder state, so they cannot prove the boot
CPU or liveness. The planner rejects a partial set and publishes no
partial plan. The checker compares each word against both its CPU-specific
magic and the expected acknowledgement mask.

The ARM64 build links the real Aura string implementation, release pdsf.c
and planner. The resident page is assembled separately and checked against
both the release SHA-256 and every byte of native_stub.py. Nine fresh
QEMU virt machines run the planner and enter that page at offset 8.
Each receives the previous page snapshot. The reset vector value lives
in guest RAM. Breakpoints check EL2 at entry and the WFE instruction at
offset 0x250. The test compares all 16 KiB after each write.

## Concurrent shared-page test

The same suite also runs one ten-vCPU QEMU virt machine with GICv3,
virtualization extensions and multithreaded TCG. The boot CPU starts
nine secondaries through PSCI CPU_ON. QEMU MPIDRs 1 through 9 select
virtual CPUs. Apple affinity values are validated as inventory data only.
Each secondary verifies its MPIDR and publishes its own ready word.
After all nine arrive, the primary calls the planner with the observed
mask and uses a release store and SEV to publish the shared plan.
Each secondary uses an acquire load, takes its own slot and enters the
unchanged release EL2 code with a dedicated RAM reset-vector word.

The primary waits for all nine magic words and validates the page before
stopping. The host reads all ten CPU register sets over a private Unix
socket. It checks EL2 on every CPU, each hold-loop PC, reset-word address
and unique magic, plus every byte of the shared resident page. A second
run with a stale page must stop on the refusal path without altering it.

To isolate this test in the same shell, run
`python3 -B test_smp.py SMP.test_shared_el2 -v`.

The experiment tests concurrency in QEMU. It cannot establish Apple
cache coherency, physical reset-vector handling, PMGR power-up, release
to XNU or hardware boot.
The release caller still selects J293. No release gate, image or installer
is modified.
