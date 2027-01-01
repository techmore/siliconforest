# Offline process-1 entitlement inventory

The compact image contains the unchanged ARM64 virt-minimal launchd. Its
LC_CODE_SIGNATURE starts at byte 963808 and spans 7668 bytes. The embedded
SuperBlob contains only slot 0, a 7648-byte CodeDirectory with zero
special hash slots. Neither XML (5) nor DER (7) entitlements are present.

The parser takes an immutable, already bounded LC_CODE_SIGNATURE region
and its file offset. It recognizes absence for a narrow single-directory
profile. It rejects unsupported formats, including every multi-slot input,
without decoding any keys. It grants no claims. An absent entitlement is
distinct from an entitlement with a Boolean false value.

This is structural inventory only. Code page hashes and signature trust
are outside its scope. No return value authorizes execution, registers a
provider, supplies a CoreEntitlements context or relaxes XNU policy.

From this directory, with e2fsprogs, a C compiler and Python on PATH:

```sh
debugfs -R 'cat /sbin/launchd' ../../../../../results/j314s/compact.ext4 | python3 -B test_claims.py
clang --target=arm64-apple-darwin -ffreestanding -fno-builtin -std=c11 -Wall -Wextra -Werror -c claims.c -o /dev/null
```

The test pins the exact binary digest before parsing its Mach-O load
commands. It rejects all proper prefixes, unexpected and duplicate slot
counts, XML and DER slot identifiers, invalid CodeDirectory bounds and
inconsistent page counts.
