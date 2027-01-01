# J314s Aura entry dispatch

An offline test that runs Aura's compiled entry code with the SiliconForest
loader linked in. It contacts no device, enables no chip and keeps no image.

The [link test](../t6000-stage/aura-link.nix) never calls the loader.
[aura-startup.nix](../t6000-stage/aura-startup.nix) adds the missing call, but
checks it only by reading the disassembly and by testing the
[dispatcher](../t6000-stage/aura-startup.c) alone. This test executes it.

## What runs

[stages.nix](stages.nix) links four complete Aura stage 2 images and keeps only
the objects: the unmodified entry and the existing dispatch, each with the audit
and the enforce policy. It reuses the dispatch as it is, without the extra lab
stop after the chip check. The build requires the loader source and
configuration to be identical for both. The saved diffs show the only source
differences: the call in `payload_run`, after Aura's own signature check, and a
function that returns the end of the verified bytes.

[fixture.c](fixture.c) maps 64 MiB as RAM, with a synthetic device tree and a
payload, and calls `get_device_info` and `run_actions` under QEMU user mode.
The chip number comes from the tree. Aura's `payload_run`, signature check,
heap and proxy decision, and the loader, are the compiled ARM64 objects. The
Rust device tree and signature code is the same source built for Linux. Hardware
services are stubs that log their name. Any other Aura service ends the process
and fails the test.

[test_entry.py](test_entry.py) checks that:

- a signed record list on T6000 reaches `this stage boots T8103 only (chip
  0x6000)` exactly once, sets no kernel, then takes Aura's normal failure path.
  A second request is refused again;
- the unmodified entry reports the same bytes as an unknown payload;
- as T8103, the same record list passes the chip check and is refused for its
  contents;
- unsigned, altered and foreign-key lists never reach the loader, and their
  verdicts match the unmodified entry;
- without SiliconForest records, the complete log is identical to the
  unmodified entry for ten payloads, two chips and both policies. These include
  no payload, configuration, chainloading and a Linux kernel with its tree.

## Run

From this directory, on AArch64 Linux:

```sh
out=$(nix-build --no-out-link --option substitute false)
cat "$out/tests.txt" "$out/refusal-audit.txt" "$out/payload-audit.diff"
```

The signing key is made during the build and only its public half is kept.

## Limits

- `_start`, `_start_c` and `aura_main` are not run. The build only checks their
  calls in the linked image. Aura's hardware setup is not tested.
- In audit, Aura continues past a payload it could not verify. The dispatcher
  does not: it refuses unverified records, without a message of its own.
- After a refusal, audit starts USB and the proxy, and enforce reboots after
  ten seconds. That is Aura's existing behavior for a failed payload.
- Aura built without `SECBOOT` is not covered. The dispatch needs the verified
  length, which that build does not have.
- The release build does not contain the dispatch. T6000 stays refused, and
  nothing after the chip check is tested for it. A pass is not evidence of a
  J314s boot.

## Combined Aura link

Run the same comparison with the [CPU count](../j314s-cpuargs/README.md),
[secondary hold](../j314s-hold/README.md), [memory placement](../j314s-handoff/README.md),
[storage shutdown](../j314s-shutdown/README.md) and
[watchdog handoff](../j314s-el2/README.md) changes in each dispatch
build. The stock comparison builds stay unchanged.

```sh
out=$(nix-build combined.nix --no-out-link --option substitute false)
cat "$out/tests.txt" "$out"/cpu-*.txt "$out/refusal-enforce.txt"
```

The audit and enforce builds must agree on the loader source. The build
checks the linked calls for placement, CPU hold and watchdog arming and saves disassembly
and size reports. The entry tests exercise the in-memory payload path.
A separate test uses each build's loader object to exercise the CPU parser
with a simulated chip change after the gate and an invalid kernel.

Neither test executes the NVMe hardware path, starts secondary cores or
transfers control to XNU. The storage shutdown change is compiled into
the same link and has separate fault tests. Both images are discarded.
