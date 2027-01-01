# J314s device tree transfer

Offline build and test of what the loader does to Apple's device tree between
choosing where everything goes and jumping to XNU. It runs the loader's own
ARM64 objects on J314s-shaped trees, gives the result to XNU's own parsing
code, and adds one read-only check for the handoffs XNU would die on. No chip
is enabled, and the output has no bootable image. No native boot has been
attempted.

```sh
export SF_ADT_COLLECTION=/path/to/aurora-adt   # a checkout of Aurora's device tree collection
out=$(nix-build --no-out-link)
cat "$out"/tests-*.txt "$out/loader.diff"
```

[Memory placement](../j314s-handoff/README.md) and the
[diagnostic](../t6000-stage/README.md) have their own tests. This one starts
with a placement they accept.

## What runs

Two loaders are compared. `before` is the combined lab loader of
[j314s-entry](../j314s-entry/README.md). `after` is the same with
[transfer.c](transfer.c) and the call [overlay.py](overlay.py) adds. The call
runs on the finished tree, after the unchanged T8103 check and before the
secondary CPUs are started. `loader.diff` shows that nothing else in
`pdsf_boot.c` changed.

[harness.c](harness.c) runs `pdsf_boot_records()` under QEMU user mode with
memory mapped at the J314s addresses, and saves everything from the kernel to
`top_of_kernel_data` where the loader would clean it from the caches. T6000 is
still refused at the chip check, so the harness passes that check as T8103 and
changes the simulated chip afterwards.

Each result is read twice:

- [test_transfer.py](test_transfer.py) rebuilds the expected tree with the
  separate Python model in `test_b1.py` and compares every byte.
- [xnu_view.c](xnu_view.c) runs code [cut](cut.py) unchanged from the pinned
  XNU: its device tree reader, `ml_parse_cpu_topology()`,
  `get_serial_device_phandle()` and `phystokv()`. The calls around them, and
  the checks for DRAM size, random seed, `device_type` and the UART's
  `compatible`, are short transcriptions.

## Trees

Aurora has no live J314s tree. [fixtures.py](fixtures.py) uses the J314s
trees of four macOS restore images (13.5, 26.6.2, 27.2, 27.3) and the live
13.5 tree of a J316s, the 16-inch machine with the same chip. Their hashes are
pinned and they are not copied into this repository. Addresses, sizes, CPU
states and segment lists that iBoot fills in or Aurora redacts are synthetic.

## Results

These needed no change:

- **Capacity.** The loader reserves the tree's size plus 1 KiB, rounded up to
  16 KiB. The most it adds is 528 bytes.
- **Edits.** All five trees come out as modelled, including one CPU, either
  removable USB port, and `__OS_LOG` entries in segment lists.
- **CPUs.** XNU reads ten CPUs in clusters of 2, 4 and 4, with cpu0 booting.
- **Boot arguments.** Only the fields the loader owns change.

These were handed to XNU, and `after` refuses them:

| Label | Handoff | XNU |
| --- | --- | --- |
| `ADT_TEMPLATE` | A property still marked as an unfilled template. The J314s restore trees have 50 or 51. | Takes the mark as part of the length and panics |
| `MAP_STALE` | `AuxKC`, `BootCLUT`, `Pict-FailedBoot` or `Driver-*` left from iBoot's own kernel | Panics in `phystokv()`, as the address is below its memory |
| `CPU_STATE` | No CPU, or more than one, marked running. An empty state counts as running. | Assertion |
| `CPU_STATE` | A truncated running state or a running CPU with a nonzero CPU ID | Accepts a prefix or selects a different boot CPU than the [hold code](../j314s-hold/README.md) expects |
| `CPU_REG` | `reg` missing | Panics |
| `CPU_REG`, `CPU_COUNT` | Two CPUs with one `reg`, or nine CPUs | Goes on with a wrong topology |
| `SERIAL` | `serial-device` names no Samsung UART | Panics |
| `ARM_IO` | No `device_type` | Copies from a null pointer |
| `MEMORY_SIZE` | `memSizeActual` above the DRAM size or below the usable size | Goes on with a wrong size |
| `RAMDISK` | Size not a multiple of 4 KiB | Drops the end of the disk |

`ADT_INVALID`, `RANDOM_SEED` and `MAP_ENTRY` check the loader's own work. No
tree tried here made it fail them.

The check refuses and never repairs. Whether iBoot leaves any of these on a
J314s is unknown, and removing an entry would hide it. A template ahead of a
node the loader looks up is refused without the check too, but the message
blames that node, because Aura's lookup also misreads the length.

## Limits

- This shows that the tree is one XNU's parser accepts, not that XNU boots.
  Drivers read far more of it than this does.
- The live tree hides 20 names in `/chosen/memory-map`. If one is an entry
  from the `MAP_STALE` row, a native boot will be refused there. The next step
  would then be to remove it, as iBoot's data is of no use to this kernel.
- `usb-nodes` can only remove ports 0 and 1, as on the M1. J314s has a third
  port, and `remove2` is refused. After a removal no labelled interrupt or
  IOMMU parent points to a removed node, but Aurora redacts `function-*`
  values, so those are unchecked.
- The trust cache is placed after the kernel. Only DEVELOPMENT and DEBUG XNU
  accept that, on this chip as on the M1.
- On T8103 the check does not run and the output is unchanged.
