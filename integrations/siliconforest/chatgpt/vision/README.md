# Private Vision provider

The ARM64 build extends the pinned browser Vision implementation with barcode
and face landmark request classes and Finch's barcode identifiers. A caller can
configure requests but the provider advertises no usable barcode formats.
Performing either request returns NO, reports VNErrorUnsupportedRequest to the
caller and each completion handler, and returns no observations. This slice has
no image processing engine and does not open camera devices.

Run the host audit with llvm-nm on PATH and the original guest Firefox
compatibility framework as baseline.

```sh
out=$(nix-build --no-out-link)
python3 -B audit.py "$codex" "$compat/Vision.framework/Versions/A/Vision" "$out"
```

In the guest, stage the framework and probe privately and run

```sh
DYLD_FRAMEWORK_PATH="$prefix/Frameworks${DYLD_FRAMEWORK_PATH:+:$DYLD_FRAMEWORK_PATH}" "$prefix/bin/probe"
```

The probe checks copied options, empty capabilities, unsupported-request
errors and both failure callbacks. Do not replace any shared framework.
