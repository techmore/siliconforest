# Offline T6000 signature policy probe

This is an additive MACF veto for the thin ARM64 ad hoc lab profile. It
never sets signing flags, signer type, trust level or entitlements. The
context path requires external confirmation that enforcing checks completed.
Both paths check the original single-slot signature structure, selected CD,
XNU cdhash and independently pinned full SHA-256 digest.

The object requires an external trusted snapshot provider (see trust.h).
There is deliberately no fallback, registration or runtime setter. Missing
implementation prevents linking. Returning NULL denies the request. A
trusted caller must independently authenticate the list and verify the
actual immutable vnode snapshot, including page coverage and integrity.
XNU page validation and all other policies remain necessary. This component
cannot enforce anything until integrated with an enforcing MACF configuration
and the other real providers. It rejects CPU_TYPE_ANY and nonzero hook flags,
so it does not currently support library or detached-signature requests.

Run from this directory with host OpenSSL development files and a lab root.

```sh
cc -Wall -Wextra -Werror -I../claims test.c ../claims/claims.c -lcrypto -o /tmp/sf-policy-test
/tmp/sf-policy-test < "$ROOT/sbin/launchd"
nix-build --no-out-link --option substitute false objects.nix
```

The host fixture digest is test data only. The object test compiles in
the pinned T6000 XNU translation unit and checks the verifier, MACF hook and
unresolved trust dependency. It does not boot or install a kernel.
