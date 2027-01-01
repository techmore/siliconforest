# J314s diagnostic entry from Aura

An offline lab build. On a J314s, a verified SiliconForest payload enters the
existing [stop-only diagnostic](../t6000-stage/README.md) instead of reaching
the loader's T8103 refusal. Nothing is booted and no image is kept. It has not
run on a device.

## What changes

The build takes the two lab stages of [j314s-entry](../j314s-entry/README.md)
and adds one call to `payload_run`:

```
secboot_check_payloads -> j314s_diagnostic_entry -> aura_pdsf_start -> loader
```

[dispatch.c](dispatch.c) returns without effect unless all of this holds:

- the chip is 0x6000, the board is 8 and `target-type` is exactly `J314s`;
- Aura's last signature check was `verified`. The published test key, audit mode
  and unsigned data do not count;
- the boot arguments have revision 1 to 3 and page-aligned RAM inside the
  diagnostic's 32 GiB window at 1 TiB;
- the payload is inside RAM and below `top_of_kernel_data`;
- the device tree is inside RAM, at most 4 MiB, apart from the payload, and the
  same tree Aura read the chip and board from;
- the record list is complete within the verified bytes.

When it returns, the existing dispatcher and the unchanged T8103 check decide.
Otherwise it logs one line and calls `j314_stage`, which never returns. Nothing
in the records is unpacked or run. The function has no result, so a stop cannot
be taken for a successful boot.

`diagnostic.c` is compiled unchanged. Only `j314_stage` stays global, because the
loader links its own copy of the tree reader.

## Run

From this directory, on AArch64 Linux:

```sh
out=$(nix-build --no-out-link --option substitute false)
cat "$out/tests.txt" "$out/mutants.txt" "$out/stop-audit.txt" "$out/emulation.txt"
```

| Check | What it shows |
| --- | --- |
| [check_calls.py](check_calls.py) | In the linked stage, the call order above, a single caller, and that the diagnostic reaches no loader code, indirect branch or system instruction and has no return |
| source comparison | `payload.c` gains two lines. The loader, `main.c`, `secboot.c` and the configuration are identical, and the chip check is the release text |
| [test_diagnostic_entry.py](test_diagnostic_entry.py) | Under QEMU user mode, accepted input ends in the diagnostic's own loop with its status in memory. For refused input the log matches the existing dispatch |
| [check_mutants.py](check_mutants.py) | Removing any one of 18 checks makes those tests fail |
| [run.py](../t6000-emulation/run.py) | The standalone Aura diagnostic runs at EL1 under QEMU's virt machine |

The signing key is made during the build and only its public half is kept.

## Limits

- The complete stage is linked and inspected, but not run as one image. The test
  runs its objects in a Linux process, with Aura's hardware services as stubs.
  `_start`, `_start_c` and `aura_main` do not run.
- The mutants compile `dispatch.c` with the host compiler.
- Trees and boot arguments are synthetic. Board 8 and the layout values have not
  been compared with a tree from a real J314s here.
- The diagnostic's status stays in RAM. Nothing prints it, so a person at the
  machine would see only the line logged before it.
- Aura's ESP stage 2 normally arms a 178 second watchdog, and nothing on this path
  disarms it. A real machine would probably restart after the stop. Other state
  left by Aura's startup is not examined.
