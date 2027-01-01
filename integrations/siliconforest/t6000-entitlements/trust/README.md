# T6000 offline code identity check

Run from this directory with debugfs and Python 3.

```sh
python3 -B check.py ../../../../../results/j314s/compact.ext4 \
  /nix/store/pnii32m9jdahyccyk4nln3ywbqf4bx6v-siliconforest-basesystem-arm64-virt-minimal-release-0.1
python3 -B test_check.py -v
```

The compact root matched both local ARM64 BaseSystem files byte for byte.
All 236 launchd and 773 dyld SHA-256 page slots matched, including partial
last pages. Both have ad-hoc linker signatures with no CMS identity.
The reference comparison assumes an independently trusted reference tree.

An optional `--segment PATH` compares membership in a raw, single-module v1
DT TrustCache region using the pinned XNU layouts in
`bsd/sys/trust_caches.h` and `osfmk/kern/trustcache.h`. It only checks
structure and membership. It cannot validate a publisher, Image4 manifest,
or boot chain. No such region was supplied in the lab. Test fixtures use
unrelated bytes and never leave memory.

The current loader fixture omits `/chosen/memory-map/TrustCache`.
Pinned XNU's `bsd/kern/kern_trustcache.c:load_static_trust_cache` also
returns early without the runtime, Image4 or AMFI. Authentic use needs
a provisioned cache whose origin and coverage are authenticated by the
trusted boot chain, correct mapping, and functioning Image4, AMFI and
entitlement providers. Signing a PDSF envelope alone does not provide them.
