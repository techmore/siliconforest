# J314s T6000 DART2 address checks

This offline C codec handles one aligned 16 KiB page at a time. It encodes
and decodes root registers, table pointers and full-page leaves. It can
resolve an access within one decoded leaf and rejects disallowed access,
out-of-range addresses and noncanonical encodings. A cacheability flag is
required for every new leaf.

The J314s [fixture](../../../fixtures/apple-platform/t6000-j314s.json)
places memory at 0x10000000000. The T8103 control rejects that address.
For T6000 the TTBR word is 0x90000000, the table pointer is 0x1000000001
and a read-only uncached leaf is 0x000fff1000000007. T6000 keeps the
T8020-style TTBR shift of 12. Table entries put PA bits 41 through 14
in bits 37 through 10. Bits 3, 2 and 1 respectively disable reads,
writes and caching. The T8103 meaning of bit 1 does not carry over.

## Reproduce

Run from this directory with Python 3 and a C11 compiler.

```sh
CC=clang python3 -B test_dart2.py -v
SF_AURORA_LINUX=/path/to/linux-aurora CC=clang python3 -B test_dart2.py -v
clang -target arm64-apple-darwin -ffreestanding -std=c11 -Wall -Wextra -Werror -pedantic -c dart2.c -o /tmp/j314-dart2.o
```

The first command skips the driver comparison. The second checks both
source hashes against the [existing pins](../m1-dart/PROVENANCE.json)
before extracting the real page-init, address conversion and access
functions into a temporary host harness. It supplies scalar kernel types
and macro helpers. It does not run the Linux kernel or any device I/O.
The test covers 58 addresses and 348 leaf combinations, including every
physical page-number bit, boundary addresses, both cache modes, three
access policies, last-byte translation and malformed words.

## Sources and limits

The numeric format references are the Asahi Linux contributors' drivers
in omacom/linux-aurora at 6a08a08e57558083f552733a5276d71b1a4d8ff6,
[apple-dart.c](https://github.com/omacom/linux-aurora/blob/6a08a08e57558083f552733a5276d71b1a4d8ff6/drivers/iommu/apple-dart.c#L3422-L3447)
and [io-pgtable-dart.c](https://github.com/omacom/linux-aurora/blob/6a08a08e57558083f552733a5276d71b1a4d8ff6/drivers/iommu/io-pgtable-dart.c#L46-L137).
The temporary comparison uses GPL-2.0-only source and retains its notice.
The codec is original and uses the sibling T8103 header for common status
codes, page size and access flags.

The existing [PCIe mapper](../m1-apcie-host/dart/sf_dart_map.cpp) still
assumes DART1. It must select a validated format from the device tree
before any widening of physical limits. The caller must establish RAM
ownership, reserved regions, stream selection, cache policy, table
lifetime and TLB invalidation. A representable address is no evidence of
ownership. No boot or installer gate changes here.
