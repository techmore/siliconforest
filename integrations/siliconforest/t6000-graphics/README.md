# Offline IOGraphicsFamily build

This opt-in recipe adds a sixth driver to the [driver layout experiment](../t6000-pack/README.md).
It does not change the default kernel-only build or any installer. From the
repository root, supply a lab kernel file and the existing ARM64 Extensions
directory in `kernel` and `drivers` respectively.

```sh
sf=integrations/siliconforest
nix-build --no-out-link --option substitute false "$sf/t6000-graphics/test-decoder.nix"
gfx=$(nix-build --no-out-link --option substitute false "$sf/t6000-graphics")
layout=$(nix-build --no-out-link --option substitute false "$sf/t6000-pack/build-kc.nix" \
  --arg kernel "$kernel" --arg drivers "$drivers" \
  --arg graphics "$gfx/System/Library/Extensions/IOGraphicsFamily.kext")
cat "$layout/report.json"
grep -i unresolved "$layout/link.log"
```

The kernel extension builds from the pinned ARM64 kext source. The framebuffer
calls the four-argument buffer adapter from `projects/libapfsrw/src`, which
calls Apple's vendored LZVN decoder with a single state pointer. The two
entry points have distinct names to avoid a calling-convention collision.
Kernel assertions use XNU's exported Assert handler. The host decoder test
checks output lengths, palette bounds, a guard byte and truncated input for
each of the four packed inputs in the pinned framebuffer sources.

The base framebuffer diagnostic hook logs existing registry ID, online
state, resolution, row stride and pixel depth without querying hardware.
It returns not-ready before private state exists and rejects vendor-specific
requests without dereferencing their opaque arguments.

The original kext fails the retained unresolved symbol check. With the rebuilt
family, all six driver UUIDs matched and only the existing dyld_stub_binder
warnings remained. This is a structural check of an offline development
collection. The framework does not supply a J314s display controller or
establish that a display can be driven. Do not deploy this collection.
