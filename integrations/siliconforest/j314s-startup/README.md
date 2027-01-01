# J314s stage-two startup link

Run `nix-build --no-out-link` here on ARM64 Linux. It produces reports only.
The build combines the development platform checks, signed external file
reader, ANS shutdown, heap reservation, transfer validation and watchdog
ownership change in one Aura link.

Aura stage one passes `chosen.aurora,efi-system-partition`. The upstream
installer used the Asahi spelling. The dispatcher accepts one explicit
Aurora partition UUID after Aura checks the payloads and offers its debug
window. It rejects missing, duplicate or malformed values, conflicting
boot choices and a failed reader. Failure clears the next entry.

The host test replaces the file read with a controlled result. The linked
ARM64 call sites appear in `edges.txt`. `test_handoff.py` checks Aura Stage 1
marker spend, `aura-trial`, `chosen.aurora,trial`, the lowercase ESP UUID and
the 178-second trial watchdog against this overlay. These checks do not
execute the complete firmware, prove a watchdog reset or establish that a
physical stage one passes the expected variable. The test key is disposable.
No installation recipe consumes the result.

The trial path requires Aura trial mode and exactly one matching
`chosen.aurora,trial` variable. The file reader accepts only the exact
spent marker for `m1n1/sf-j314s.bin` in that mode. An armed marker,
another update, a second marker or an absent trial marker stops the read.
A trial re-arms the watchdog before storage access, requires a signed
`wdt=178` and stops on a failed final re-arm. A plain boot requires
watchdog ownership and a signed timeout of 30 through 170 seconds.
Hibernation resume is unsupported. Existing heap fixtures without a
timeout exercise placement only and cannot serve as startup payloads.

## Opt-in local image

With the pinned dependencies cached on ARM64 Linux, supply a Nix path to
a raw 32-byte Ed25519 **public** key. Never pass a signing seed to Nix.
The key becomes public in the store and in the linked image.

```sh
nix-build --option substitute false --no-out-link image.nix --arg key ./lab.pub
```

The separate recipe emits `aura.bin` and reports. It uses the same startup
link and call-site checks as the default build, with Aura signature
enforcement and minimum security version 7. `image.txt` records the checked
entry, footprint, vital data boundary and SHA-256 digests. The ARM64 entry
at 0x800 skips the load header at 0x808. Aura limits the vital region to
0x120000 bytes. Fonts, logos, BSS and stacks extend beyond that region.

This is the raw head for a local signer. Its length equals the offset of
`_payload_start`. A signed payload region must follow it even when
`sf/kernel.bin` has its own signature. Stage-one image authentication is a
separate step. The build neither signs nor installs anything and does
not demonstrate execution.
