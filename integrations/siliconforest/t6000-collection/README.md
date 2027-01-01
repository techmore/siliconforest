# T6000 kernel and collection preflight

Run against a standalone XNU Mach-O and the matching kc-builder output.
All operations are offline. No native J314s kernel pair has been validated.

```sh
python3 -B check_collection.py /path/to/kernel.development.t6000 /path/to/collection/kernel
python3 -B test_collection.py -v
SF_VIRT_KERNEL=/path/to/kernel.release.virt \
  SF_VIRT_COLLECTIONS=/path/to/kc1/kernel:/path/to/kc2/kernel \
  python3 -B test_collection.py -v
```

Exit 77 indicates a blocked pair. Exit 0 only reports an offline layout match.
Both outcomes leave installation disabled. The synthetic test images contain
no usable kernel. The optional final test rejects each real VIRT artifact
separately, so a rejection of one file cannot mask a false match on another.

## What is checked

- Reuse the bounded ARM64 Mach-O parser from
  [normal_image.py](../m1-bringup/normal_image.py). Its existing T8103-only
  manifest check and loader remain untouched.
- Read the version from file-backed kernel text after the load commands.
  Require a single distinct DEBUG or DEVELOPMENT ARM64 T6000 banner.
  Reject the old diagnostic park and compare the bare and embedded UUIDs,
  full banners, entry points, executable digests and selected segment layouts.
- Check the collection header at 0xfffffe0006000000, the embedded XNU
  slide anchor at 0xfffffe0007004000, member mappings, executable entry,
  chained fixup bounds, segment overlaps, destructive zero-fill and
  separation of kernel text from startup data.
- [Kernel 50](../m1-kernel50/build-kc.nix) inherits the
  [kernel 48](../m1-kernel48/build-kc.nix) link recipe. Its T8103 kernel
  is a negative control. The link addresses come from that recipe and the
  [T6000 configuration probe](../../../docs/T6000_KERNEL_CONFIG.md).
  This comparison does not establish that the native kexts support T6000.

This is a structural consistency check. It does not authenticate provenance,
validate the full contents of fixups, select platform drivers, exercise a
loader or grant permission to start a kernel. Final native validation still
requires a separate machine-specific manifest, hardware review and loader.
