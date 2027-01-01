# J314s framebuffer above usable RAM

Offline check that early XNU can map and draw on a framebuffer that lies above
the memory it was given, which is where the [handoff](../j314s-handoff/README.md)
leaves it. The existing [panel fixture](../t6000-loader/README.md) only covers a
framebuffer below that memory. Nothing here is bootable, and the kernel is not
changed.

```sh
probe=$(nix-build --no-out-link ../j314s-handoff)
nix-shell ../t6000-loader/shell.nix --run \
  "python3 -B fbmap.py $probe /path/to/kernel.development.t6000 /path/to/collection/kernel"
```

The kernel and its collection must be a matching T6000 lab pair. The run takes
a few seconds. `--frames DIR` keeps the raw 10-bit frames. Exit 77 means a check
failed or the inputs were refused.

## What runs

The handoff suite's synthetic firmware (16 and 32 GiB) goes through the built
planner. Its layout and finished boot arguments start the unmodified lab kernel
in QEMU. Only 1 GiB from XNU's base and the 2 MiB blocks around `/vram` and
`/pram` have memory behind them. Any other access stops the run.

XNU's own `PE_create_console` maps the panic log in `/pram` and then the
framebuffer. The test reads the page tables XNU built and checks every page,
continues to `bsd_init`, and checks the framebuffer's pages again. All of the
scanout must have been drawn on. The rest of `/vram` and the memory after the
panic log must be untouched.

| Case | Result |
| --- | --- |
| Four firmware layouts | 1,450 pages, normal uncached memory, writable, not executable. Console text drawn |
| No memory behind the framebuffer | First write faults at the framebuffer's first page |
| `dram-size` ends at the framebuffer | Still maps, but as device memory |
| `dram-size` ends inside the framebuffer | XNU panics, `range crosses DRAM boundary` |

## Why it works

`initialize_screen` calls `io_map`, which takes address space and not RAM.
`pmap_map_bd_with_options` looks only at `/chosen` `dram-base` and `dram-size`
to choose the memory type. It does not compare the address with `physBase` or
`memSize`. `arm_vm_init` sizes the early page tables from Boot_Video's height
and row bytes. So those two DRAM properties must describe all of DRAM, not the
usable part. The handoff already refuses a framebuffer outside them, and no
kernel or loader change was needed.

## Limits

- The firmware addresses are synthetic. An earlier rehearsal found this
  laptop's framebuffer above usable RAM, but no original boot record was used.
- The lab kernel has no PPL or CTRR. With PPL, `pmap_map_bd_with_options` takes
  another path for addresses outside managed memory. That path was not run.
- The panic log address and its size are assumptions. Aurora's public trees have
  zeroes for the first and do not list the second.
- The trust cache, SEP firmware and log entries are left out of the guest's
  tree, as the lab has no contents for them.
- QEMU does not model Apple's caches, write combining or memory controller
  protection. The test supplies storage for the one cache control register XNU
  toggles when it cleans the panic log.
- The run stops at `bsd_init`. A display driver mapping the framebuffer later
  is not covered. Drawn bytes in memory are not visible output on a panel.
