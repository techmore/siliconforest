# J314s one-time trial compatibility

Offline check of Aura Stage 1's `aura-try` path against a J314s trial that
must return to the existing loader and leave no persistent change.

```sh
export SF_AURA="$HOME/Projects/aurora-installer/aura"
python3 -B trial_check.py assess
python3 -B -m unittest test_trial.py -v
```

Exit 77 means blocked. The command reads the pinned Aura sources and
`config/j314s.json`, then models the marker in memory. It does not mount an
ESP, write storage, reboot, or contact a device.

## What Aura already does

An `aura-try` file at the ESP root holds `armed\n<path>\n`. Stage 1 rewrites
the first line to `spent`, flushes that block, and only then boots `<path>`.
A later stage never takes another marker. A spent marker is ignored, so the
next boot loads the configured image. If the trial image cannot be placed,
Stage 1 loads the configured image in the same boot. A host-less trial that
would stop in the proxy waits 15 s and reboots. The trial watchdog is 178 s.

That path does not change boot policy. The existing Stage 1 remains the
loader. The return target is the configured Stage 2.

## Why this is blocked here

J314s policy forbids internal storage writes, automatic reboot and
unattended retry. Arming, spending and leaving the spent marker are ESP
writes. The fallback reboot is automatic. The base file reader refuses trial markers.
The development startup overlay only reads a spent marker for its own
dedicated path. It never consumes the marker. Recovery on this machine is
unverified. No J314s trial return has been observed.

A source match is not a boot, a reset, or permission to arm a marker.

## Check for another pending trial

Run `python3 -B esp_state.py /boot/efi` against an already mounted ESP.
An existing marker, including a spent or unfamiliar marker, occupies the
slot and gives exit 77. A matching update digest only means the staged
image agrees with the local JSON record. It cannot establish trust or
bootability. Leave that update to Aurora. An absent marker still requires
review of the active loader, fallback and recovery evidence.
