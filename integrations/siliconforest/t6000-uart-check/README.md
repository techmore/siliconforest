# T6000 lab kernel UART check

From the source repository root, with Python 3.11+ and the existing lab build, run

```sh
k=../results/j314s/lab/System/Library/Kernels/kernel.development.t6000
d=integrations/siliconforest/t6000-uart-check
python3 -B "$d/check_uart.py" "$k"
python3 -B "$d/test_uart.py" "$k" -v
```

The checker reads a standalone Mach-O and prints JSON. It follows the
LC_UNIXTHREAD PC and immediate branch in file-backed executable text.
It matches the reviewed ARM64 words, including branch displacements,
decodes the physical address and checks the referenced string and the
first three instructions after it. Changes to the layout can require
review even when equivalent. Tests change copies in memory only.

## Observed DEVELOPMENT_ARM64_T6000

SHA-256 `8339b7f778fb2e966d9abdeb7108eefbf58fa5d015aa17d921126aef0af213c6`.
At linked VA `0xfffffe00075ab490`, `__start` branches to
`_start_first_cpu` at `0xfffffe00075ad070`. The MOVZ/MOVK pair at +0x38
selects **Apple /arm-io/uart0 at 0x39b200000**. Compare the
[J314s ADT checks](../j314s-aic/test_aurora_adt.py) and
[Linux fixture](../../../fixtures/apple-platform/t6000-j314s.json).
The M1 text in the line is shared with the older target. Substituting
T8103's 0x235200000 fails even with intact code elsewhere in the file.

* Only MIDR_EL1 implementer 0x61 and parts 0x024 or 0x025 reach MMIO.
  Other cores skip to +0xd4. The check cannot distinguish boards sharing
  these cores or validate the memory map.
* Each byte gets up to 1,048,576 reads of UTRSTAT at +0x10 for bit 1.
  A ready transmitter gets a 32-bit store to UTXH at +0x20 and DSB SY.
  Timeout abandons the rest of the line. After NUL, bit 2 gets the same
  drain budget. Both exits resume at +0xd4. No interrupt is needed.
* A bounded loop only helps if accesses return. A fault or hanging
  transaction can still prevent progress. The routine assumes pre-MMU
  EL1 entry and accessible, powered, clocked and configured UART hardware.
  It sets no baud rate or pin routing. Observing bytes also needs a
  routed receiver with matching settings or a monitor capturing this MMIO.
  No screen or USB log follows automatically. The separate
  [stop-only stage](../t6000-stage/README.md) never enters this kernel.

## Later serial output

Separate manual disassembly of this hash shows `_serial_init` calling
`_get_serial_device_phandle` at 0xfffffe0007bb908c. It consults the Apple
tree's defaults node and serial-device property, with serial-device and
serial-device-name boot argument overrides. The compatible comparisons
include `uart-1,samsung` and `aapl,dock-channels`. The former is a driver
match, not a UART number. At 0xfffffe0007bb99d0, `_apple_uart_setup` reads
reg and maps the SoC base plus the supplied offset. The actual tree and
arguments are needed to identify that later destination.

To inspect those paths again with LLVM, run

```sh
llvm-objdump -d --start-address=0xfffffe0007bb9010 --stop-address=0xfffffe0007bb9ab8 "$k"
llvm-objdump --macho --section=__TEXT,__cstring "$k" | grep -E 'serial-device|uart-1,samsung|aapl,dock-channels'
```

Exit zero covers the early instruction sequence alone. It establishes
neither loader handoff, safe physical access, visible output nor boot.
