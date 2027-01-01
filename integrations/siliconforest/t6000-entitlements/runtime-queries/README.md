# No-claims entitlement queries

This directory defines the AMFI query, copy and invalidation callbacks for
processes running an image that the [context callback](../runtime-context/README.md)
admitted through the [snapshot backend](../runtime-snapshot/README.md). The host,
object and full kernel builds are offline. None populates a live `amfi_t`
or registers a callback.

## Answers

An admitted image has no entitlements, so no query can succeed.

| Result | Meaning |
| --- | --- |
| `KERN_NOT_FOUND` | The process runs an admitted image, which has no claims |
| `KERN_DENIED` | That could not be established |
| `KERN_INVALID_ARGUMENT` | An argument is missing |

XNU's callers treat all three as "not entitled". A copy always clears the
output pointer first.

`KERN_NOT_FOUND` needs all of the following, read under the text vnode's lock.

- Our context callback is the registered one. `ubc_cs_blob_add` attaches a blob
  only after that callback accepts it, so an attached blob was verified.
- MAC and system-wide code signing enforcement are on.
- The vnode has one blob, and it has the no-claims profile. Its cdhash is that
  of a pinned directory. Admission already compared the full digest.
- The file is still on the read-only root, with no writers.
- The process is signed and valid, and still runs this vnode.

Queries do no file I/O, hashing or allocation. They take the vnode lock, as
`csproc_get_blob` does, so they have the same restrictions on callers. An SMR
hold keeps the vnode's memory valid if another process execs or exits during
the query. With the `ncsmr=0` boot argument, every query is denied.

## Invalidation

Nothing is cached. XNU invalidates a blob by marking the vnode and clearing
`CS_VALID`, and the next query sees either. A failed revalidation or a signature
cache reset also ends the answer, through the generation count.

XNU calls `OSEntitlements_invalidate` only when a blob has an OSEntitlements
object. An admitted blob has none. The callback can only receive another
policy's object, while `ubc_cs_blob_add` cleans up after our refusal. It logs
that and has nothing to change. The dictionary, XML and DER readers panic on an
object, because `csops` would report their "nothing" as success.

## Checks

```sh
nix-build --no-out-link --option substitute false objects.nix
nix-build --no-out-link --option substitute false test.nix
```

The first compiles everything into the enforced T6000 `ubc_subr.c`, with the
callback types checked against the pinned `amfi.h`. With the default empty pin
list the compiler reduces every query to a denial. Pass `manifest`, `signature`
and `publicKey`, as for the snapshot backend, to compile the full path.

The second admits an image through the real policy, context callback and
backend on the host, then queries it under ASan and UBSan. XNU's invalidation,
cleanup and three `IOTaskHas...` functions are copied from the pinned source at
test time. The test also removes guards one at a time and must fail each time.
Locks, SMR, processes and vnodes are stand-ins, and the test has one thread.

## Gaps

- **Nothing calls these functions.** Registration also needs a CoreEntitlements
  V2 implementation, whose layout the pinned headers do not declare, and the
  TrustCache callbacks. `TrustCache.load` has no implementation here at all. See
  the [registration preflight](../runtime-registration/README.md).
- Images with entitlements are not supported. That needs an OSEntitlements
  class, DER and XML parsing and a policy deciding which claims to honour.
- The callbacks that take only an object (`OSEntitlements_query`,
  `queryEntitlementBoolean`, `queryEntitlementString`,
  `copyEntitlementAsOSObject`) are not implemented. Without an object they
  cannot identify a process. The pinned XNU source never calls them.
- After a signature cache reset, queries about a running process stay denied
  until its signature is validated again.
- The guest has not invoked these callbacks. Lock order on every caller's path is unchecked. So is
  the cost of the vnode lock on frequent queries.
- The snapshot backend's gaps still apply: no production pins, an
  unauthenticated lab boot chain, and launchd's dyld has no platform identity.

## Full kernel link and negative boot control

Use `kernel.nix` in place of `../runtime-snapshot/readonly.nix` in the
[loader check](../../t6000-loader/README.md#snapshot-kernel-runtime-check).
It retains both empty pin sets, the read-only RAM disk, signed-code
enforcement and the missing-provider guard. The install check requires all
seven query and object symbols plus the context operation in executable
kernel text. The loader records the name-cache SMR setting and the presence
of AMFI at launchd's Mach-O entry. A populated SMR setting is a prerequisite
only. This test expects LOAD_PROTECT before any query can be authorized.
