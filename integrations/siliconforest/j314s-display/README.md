# J314s firmware display handoff

Run the fixture suite from this directory. The checker accepts an offline
Linux device-tree directory, or the read-only exported tree of a J314s.

```sh
python3 -B test_handoff.py -v
python3 -B handoff.py /proc/device-tree
python3 -B handoff.py /path/to/tree --video /path/to/Boot_Video.bin
```

Only compare records from the same handoff. The optional input is exactly
six little-endian ARM64 words (base, display, row bytes, width, height,
packed depth). No kernel memory, framebuffer device or pixel data is read.
A tree alone cannot establish actual XNU arguments, scale or visible output.

The observed Linux chosen framebuffer is 3024 × 1964, x2r10g10b10 with
12,096 bytes per row. The 23,756,544-byte scanout fits inside a 91,930,624-byte
no-map reservation. The active Linux appledrmfb reports 3024 × 1890 with
the same pitch. The 74-row difference agrees with the notch calculation
in pinned m1n1 src/kboot.c get_notchless_fb. A cropped view would move the
base by 895,104 bytes. This check intentionally accepts only the observed
full boot layout. Do not infer the boot range from DRM or reuse addresses
between boots. A Linux reservation check cannot prove the loader excludes
the same span from XNU-managed memory.

The [stage](../m1-native-boot/b1/src/pdsf_boot.c) writes video.display
from its configuration. The [default](../m1-native-boot/b1/src/pdsf.h)
is 1, graphics with console on UART. XNU pexpert/arm/pe_init.c interprets
2 as visible verbose framebuffer text. Mode 1 can therefore leave a quiet
screen even when a boot progresses. The validator accepts either and reports
which was captured. It never changes configuration.

The packed depth and 2× scale fields come from XNU pexpert/pexpert/arm/boot.h.
See [IOGOPFramebuffer's color layout](../m1-display/FRAMEBUFFER_30BIT.md)
for the 10-bit channels in each 32-bit pixel. A valid descriptor cannot
establish framebuffer mapping attributes, display-controller state, real
console output or native boot readiness.
