# Private DiskArbitration mount inventory

Use the SiliconForest ARM64 guest and private framework search path only.
The Nix build uses the pinned DiskArbitration C declarations. It installs
no service, daemon or global framework.

```sh
prefix=$(nix-build --option substitute false --no-out-link)
./check-imports "$codex_framework_binary" "$prefix"
```

The host check uses LLVM nm. It verifies the 28 imports of the inspected
Codex Framework and checks for common mutation APIs in the built library.
This static check does not establish runtime behavior.

In a disposable guest, after copying the prefix, run

```sh
DYLD_FRAMEWORK_PATH="$prefix/Frameworks" "$prefix/bin/probe"
```

The probe tests the three rejection callbacks against an internal token.
It then requires an appeared callback, a mount URL and a matching BSD-name
lookup. Exit 77 means no device-backed mount was observed and is inconclusive.
Exit 1 indicates a failed check.

Each session supports one run loop and mode. Register, schedule, unschedule
and release on that loop's thread. A one-second timer compares successful
`getfsstat(MNT_NOWAIT)` snapshots. Only mounted `/dev/<name>` entries appear,
with one snapshot per BSD name. Rapid changes between polls can be missed.
Descriptions contain BSD name, mount URL and mountability only. A mount
does not establish a filesystem label, UUID, physical size, removable
status, device manufacturer, whole disk or IOMedia identity. Those values
remain unavailable. New snapshots report mount URL changes and removal.

Claim, eject and unmount immediately return a `kDAReturnUnsupported`
dissenter through the completion callback. No claim can exist to release.
This is a read-only compatibility subset, unsuitable for managing disks.
