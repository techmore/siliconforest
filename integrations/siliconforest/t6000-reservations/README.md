# J314s Linux DT reservation check

Run here with Python 3.10 or newer. The checker reads the loader JSON and
Linux device-tree properties and writes its findings to stdout.

```sh
python3 -B test_reservations.py -v
python3 -B reservations.py ~/Projects/siliconforest-vm/results/j314s/graphics-early-boot.json
```

Use `--dt PATH` for an extracted DT directory instead of the live Linux
`/sys/firmware/devicetree/base`. Keep captures and results outside the repo.

Each interval includes its start and excludes its end. Adjacent layout
boundaries from the T6000 loader define capacities including padding.
The prefix covers the space before the collection. The guest_memory row
checks the entire BootArgs physical span, including space above top.
Each row lists uncovered bytes and intersections with enabled static
reservations. Disabled nodes are skipped. The J314s reader expects two
address and two size cells, with empty reserved-memory ranges.

Exit 0 means no DT conflict, 1 means conflict, and 77 means incomplete
or unsupported input, including an enabled reservation without reg.
The loader uses fixture geometry. Linux DT cannot establish native memory
ownership, firmware carveouts absent from the DT, or runtime loader placement.
Recheck actual launch ranges against the native ADT and live allocations
before using them. This diagnostic grants no install or boot eligibility.

Panel captures now carry explicit panel_base and panel_size layout fields.
The display lies below phys_base and would be missed by the guest_memory
row alone. Regenerate earlier panel reports before checking. The initial
32 MiB offset intersected two ASC firmware reservations on the observed
laptop. A 128 MiB alternative crossed SEP firmware. The updated fixture
uses a 192 MiB offset for simulation only. Never use that offset to select
a physical framebuffer or to infer that the loader owns those pages.
