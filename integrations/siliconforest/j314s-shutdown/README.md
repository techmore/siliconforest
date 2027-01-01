# J314s storage handoff when ANS was not reset

Offline test and private patch for a finding of the
[file transport check](../j314s-transport/README.md). ANS is the storage
coprocessor. On controllers of the M1 type, pinned Aura's `nvme_shutdown()`
returns success whatever happened. It drops the result of the reset that its
safety depends on, then frees the queues. With
[nvme-t6000-handoff.patch](nvme-t6000-handoff.patch) a T6000 refuses the handoff
if the ANS CPU still reports running or the reset request fails. Aura cannot
detect an accepted reset request that has no effect.

Nothing outside this directory uses the patch. No device is contacted, no chip
is enabled, and the output holds only reports.

```sh
out=$(nix-build --no-out-link --option substitute false)
cat "$out/shutdown.txt" "$out/reader.txt"
```

`-A shutdown`, `-A reader`, `-A transport` and `-A aura` build one part each.

## What is optional and what is mandatory

| Step on T6000 | If it fails | Why |
|---|---|---|
| Delete the I/O queues, controller shutdown, controller disable | continue | The model assumes a successful reset ends outstanding writes. |
| Firmware acknowledges sleep | continue | Aura then stops the CPU itself before the reset. |
| CPU stopped (RUN reads 0) | refuse | Aura's own comment: after a reset under a running CPU, the next stage gets no HELLO. |
| PMGR reset of `ANS2` | refuse | The only step left that ends DMA when the ones above failed. |

The reset is mandatory even after a complete set of acknowledgements.

Evidence for `ANS2`, which Aura tries after `ANS` because names differ by chip:

- Linux names one storage domain for T6000, `ps_ans2`, and resets that one
  (`t600x-pmgr.dtsi`, `t600x-nvme.dtsi`). The public J314s trees have their
  domain table blanked, so the name in Apple's tree is not confirmed.
- On the M1, which has the same domain name, the registers were read after
  this shutdown sequence: `ANS2=0x0f0020ff`, so on and out of reset, and
  `CPU_CONTROL=0` ([storage notes](../../../docs/roadmap/issues/SF-R-storage.md)).
  A normal stop there meets both conditions.

Linux is stricter about sleep: its driver gives up without resetting if the
firmware does not acknowledge. The patch keeps Aura's choice. Memory safety still
depends on the reset taking effect. The next start of ANS may also fail.

## The patch

It changes `src/nvme.c` only, and every new condition needs chip 0x6000. T6001
and T6002 are not included.

- A failed stop or reset sets Aura's existing `nvme_reboot_required`. The
  queues, firmware buffers and SART entries stay allocated, `nvme_shutdown()`
  returns false, and so does every later call. `main.c` asks again before the
  jump and already refuses on false. Starting storage again is refused too.
- A failed `nvme_init()` used the same cleanup and had the same hole: the next
  `nvme_shutdown()` reported success. It now refuses if the cleanup could not
  reset ANS, or if ANS is still running because it never said HELLO.
- An accepted shutdown makes the same register writes as before and one more
  read.

## What runs

- Aura's real `nvme.c`, `rtkit.c`, `asc.c`, `sart.c` and `pmgr.c` on a
  [fake ANS](ans.c) at register level. It can withhold each acknowledgement,
  crash, and refuse, ignore or lose the reset. After the handoff it performs the
  DMA that nothing has ended.
  - All 256 combinations of missing acknowledgements and a lost read are
    accepted when the stop and the reset work.
  - The same 256 are refused, with all memory kept, for each of five ways the
    stop or the reset can fail. The pinned source reports success for all 1280,
    and in 448 of them the controller then writes to freed memory.
  - Twelve other chip IDs of this controller type behave the same with and
    without the patch, down to every register access.
- The transport check's signed file reader. If the reset is refused, the
  pinned reader goes on to the records and only the chip check stops it. The
  patched one stops with "the storage controller did not stop" before it looks at
  the signature.
- The whole transport check on the patched source, and Aura's own 40 NVMe tests
  on both sources. Those cover the M4 and later paths.
- The stage link with its signature tests and the unchanged T8103 check.

To check the model's register addresses against the public trees, run from this
directory with `programs` holding the two outputs of [build.sh](build.sh):

```sh
python3 -B test_shutdown.py --programs programs --trees "$HOME/Projects/siliconforest-vm/aurora-adt"
```

## Limits

- `pmgr_reset()` reads nothing back. A reset that the power controller accepts
  but does not perform still passes. A test records this.
- That a reset ends ANS's DMA is an assumption of the model, and of Aura. Real
  timing, memory ordering and firmware behaviour are not tested.
- If the domain is not called `ANS2` in a real J314s tree, or is gated when the
  reset comes, every handoff after storage use is refused.
- A refusal needs a reboot. There is no retry, and no forced power-up before
  the reset.
- Only this Aura revision is covered, not the m1n1 in the release build.
- A pass is not evidence of a J314s boot.

## Check the actual reset mapping

Run `python3 -B check_ans.py` on J314s Linux. It follows the NVMe reset and
power-domain references to the same provider, checks its label and computes
the address from the two register ranges. Linux alone returns 77 (incomplete).
With `--stdin` supply the packed firmware ADT on standard input. The checker
also resolves Aura's die-zero ANS2 entry through devices and ps-regs or
ps-groups. Both sides must resolve to 0x28e5803b8. Only fixed hardware facts
and check statuses are printed. Keep the raw firmware tree private.

Run `python3 -B test_ans.py` for independent fixtures. Address agreement
does not demonstrate reset or DMA quiescence. No register is accessed.
