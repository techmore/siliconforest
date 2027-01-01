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
ARM64 call sites appear in `edges.txt`. These checks do not execute the
complete firmware, prove a watchdog reset or establish that a physical
stage one passes the expected variable. The test key is disposable.
No installation recipe consumes the result.
