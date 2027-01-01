# J314s offline evidence replay

Regenerates the handoff, signature and file transport reports for one exact
kernel collection and RAM root. Everything runs in QEMU or Linux user mode.
No device, boot partition or firmware is touched.

From `../t6000-loader` on AArch64 Linux, with sfdisk, mkfs.fat, mtools and
debugfs on PATH:

```sh
nix-shell shell.nix --run 'python3 -B ../j314s-replay/replay.py \
  "$kernel" "$kc/kernel" "$results/compact.ext4" "$results/queries-boot.json" \
  "$results/verified-root.json" "$aura/tools/secboot_sign.py" "$basesystem" "$new_output"'
```

1. Input hashes must match the collection's own `report.json`, the `runtime.py`
   boot report and the earlier root report. Nix verifies both store paths.
2. [trace.py](trace.py) boots the pair to its first launchd attempt with the lab
   panel, once per CPU_OVRD reset value. `check.py` cannot do this because it
   follows linked addresses of an older kernel. Symbols come from the matching
   standalone kernel and signing enforcement is required.
3. The existing `test_aura_md0.py --display`, `signed-root.py` and
   `full_transport.py` run unchanged, each on the previous step's new report.
4. Hashes are compared across all reports and the inputs are hashed again.

The output directory must not exist. A failed step leaves its log and no
`summary.json`. Keep the output private. The signing key is disposable and is
never saved.

The expected guest result is still negative. The kernel denies launchd with
LOAD_PROTECT because no AMFI provider is registered, and the loader refuses
chip 0x6000. A match is not evidence of userspace, a J314s boot or trusted
input provenance. Storage is simulated and allocation uses Linux, so Aura's
real heap is not tested.
