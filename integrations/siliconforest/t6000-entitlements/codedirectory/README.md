# Compact launchd CodeDirectory integrity

This freestanding C component checks the narrow signature layout observed in
the compact ARM64 root. It does not register an AMFI policy or authorize exec.
The file carries an ad-hoc signature, without a CMS signer or entitlement slots.

Call `sf_launchd_integrity` with a complete immutable file snapshot, a separately
authenticated 32-byte SHA-256 digest of the entire CodeDirectory and a trusted
SHA-256 function. The function must fill all 32 output bytes and return zero
only on success. Keep the snapshot bound to the bytes eventually executed.
Only `SF_CD_INTEGRITY_ONLY` indicates a match. Never use a truthiness check
or convert that result into a platform identity, trust decision or permission.

The parser accepts only a thin ARM64 executable under the 16 MiB cap, one
terminal signature containing one v0x20400 primary directory, flags 0x20002,
identifier launchd, SHA-256 and 4096-byte pages. It rejects other profiles
rather than interpreting unsupported metadata. It checks every byte before
the signature, including the partial final page. General Mach-O loading and
signature policy remain separate responsibilities.

Run the host regression from this directory with Python 3, clang and debugfs.

```sh
python3 -B test_image.py /path/to/compact.ext4
clang -target arm64-apple-darwin -ffreestanding -Wall -Werror -c launchd_cd.c -o /dev/null
```

The test reads the image without write access. Its reference digest was
measured from the fixture itself and cannot serve as a trust anchor. It checks
235 full pages and 1248 remaining bytes. Mutations cover truncation, trailing
bytes, malformed headers, altered pages, hash errors, missing or mismatched
digests, and modified code with an updated embedded hash.

Link with `../claims/claims.c`. The directory checker passes the exact
signature range from the immutable snapshot to the claim inspector.
Unrecognized or malformed claim layouts fail before hashing.
