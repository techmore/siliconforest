# Private ARM64 Network and CoreMediaIO checks

Build on ARM64 Linux from this directory with `nix-build --no-out-link`.
Transfer the output's bin and Frameworks directories together to an empty
private guest directory. Keep the [Quartz](../../electron-quartz/README.md)
and [sandbox](../README.md) outputs in their own prefixes. From the sandbox
prefix run these checks inside a disposable guest without credentials.

```sh
net=/private/tmp/chatgpt-network
DYLD_FRAMEWORK_PATH="$net/Frameworks" "$net/bin/test-path"
bin/run-private chatgpt /private/tmp/qchat "$net"
```

The launcher checks the empty media inventory, starts a DNS-SD browse of
local HTTP services, requests cancellation on readiness and requires the
sandbox denial probe to pass. The stable-interface test is separate because
a real network change during its two-second observation can change the count.

## Limits

* The path monitor polls interfaces once a second. An up, running interface
  with a unicast address indicates local availability. No Internet probe is made.
* The browser uses libSystem's DNSServiceBrowse and dispatch callbacks. The
  guest test establishes subscription and cancellation, not discovery of a
  peer. Each callback represents one service on one interface. It does not
  merge multi-interface records or follow TXT updates.
* Parameter objects only carry the two standard configuration choices for
  browsing. Custom callbacks are rejected. There is no transport or TLS
  implementation and no connection API in this subset.
* The CoreMediaIO device list is empty in this VM. Unknown properties and
  invalid device IDs return errors. There is no camera capture implementation.
* The first Network-only launch moved the unmodified desktop executable to
  the CoreMediaIO dependency. That confirms loader progress only.
