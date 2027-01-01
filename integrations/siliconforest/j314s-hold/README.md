# J314s strict secondary hold

An offline lab overlay for a private copy of
[pdsf_boot.c](../m1-native-boot/b1/src/pdsf_boot.c). The release routine logs
a core that never starts and accepts the lower count, as the
[m1n1 check](../j314s-m1n1/README.md) records. This one holds all nine J314s
secondaries or refuses. It contacts no device and enables no chip.

[overlay.py](overlay.py) inserts [strict.inc](strict.inc) and calls it for T6000
only. It stops unless the release T8103 check is present, unchanged and ahead
of the call. T6000 is therefore still refused before the new code can run, and
T8103 keeps the release routine.

## Order of checks

1. Before any write: T6000, no EL3, boot core 0, a valid page, no pending call,
   exactly CPUs 0 to 9, and empty acknowledgement slots.
2. Startup must report success and exactly nine secondaries must be alive. No
   core is sent to the page before this.
3. Each core must acknowledge in its own slot. `sf_finish_hold` from
   [aura-hold.inc](../t6000-stage/aura-hold.inc) then rechecks the dispatch and
   the acknowledgement before clearing the call. `smp_forget_call` is not used.
4. Nine cores must be held with no call pending.

## Run

From this directory, on AArch64 Linux:

```sh
export SF_ADT_COLLECTION="$HOME/Projects/siliconforest-vm/aurora-adt"
nix-shell ../j314s-m1n1/shell.nix --pure --keep SF_ADT_COLLECTION \
  --option substitute false --run 'python3 -B test_hold.py -v'
out=$(nix-build --no-out-link --option substitute false)
cat "$out/gate.txt"
```

The tests use the m1n1 harness and its pinned smp.c. [faults.inc](faults.inc)
injects lost cores and bad acknowledgements. Some tests remove a check and
confirm that the result gets worse or that a later check catches it. The Nix
build links the overlay into a complete Aura stage 2, discards the image and
runs the overlaid object under QEMU to see T6000 refused.

## Limits

- A refusal after step 1 is not undone. Started cores keep running and cores
  already in the page stay there. A second attempt is refused once a core has
  acknowledged. Recovery needs a reset.
- After a partial start no call is pending, so m1n1's final pending-call check
  would not stop a next stage. Only the caller's return value does.
- The behaviour tests run m1n1's smp.c. Aura's smp.c is compiled and linked
  here, but not executed.
- Aura keeps four EL3 stacks and the m1n1 stage 2 keeps one. The EL3 check
  covers both, but the EL3 state is simulated.
- The release command-line parser still accepts at most eight CPUs. Lifting
  that limit and the chip check are separate decisions.
- CPU 0 as the boot core is an assumption; the public trees blank `state`.
- Timing, cache coherency, reset vector locking and XNU's release of held cores
  are not tested. A pass is not evidence of a J314s boot.
