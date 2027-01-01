# J314s recovery assessment

From this directory run `python3 -B recovery_check.py assess` with a C compiler on PATH.
Exit 77 means blocked. The command runs offline controls against the existing J293
policy and identifies missing tree and recovery evidence. No result enables execution.

Run `python3 -B -m unittest discover`. Set SF_ADT_COLLECTION to the Aurora device
tree collection checkout to include its board test.

## Watchdog prerequisite

Public Aurora J314s trees keep the watchdog registers at `0x2922b0000` and blank
`wdt-version`. Aura's `wdt_arm` refuses a version it does not know. `wdt_disable`
clears the secondary watchdog only for versions 2 and 3, so a blanked tree can
leave that timer running.

```sh
export SF_ADT_COLLECTION="$HOME/Projects/siliconforest-vm/aurora-adt"
export SF_AURA="$HOME/Projects/aurora-installer/aura"
python3 -B recovery_check.py prerequisite
python3 -B test_prerequisite.py -v
```

The command packs the four hashed restore trees, runs the existing tree checks,
and executes Aura's reviewed `wdt.c` on those packed bytes. A host-only copy with
`wdt-version` set to 2 is a control that the same registers can arm; that value
is not in the public trees. Exit 77 remains blocked. This is not a machine
capture, a reset cycle, or permission to boot.

## Attended reset

For this laptop the acceptable destinations are the existing boot picker or
macOS. Preserve the current boot default. A person can select macOS from the
picker. There is no need to bring up Linux SSH to document an attended return.

The `evidence` command also accepts a private JSON record with schema_version 1,
target `j314s-t6000`, mode `attended`, destination `existing-boot-picker` or
`macos`, elapsed `return_seconds`, boolean `boot_default_unchanged` and
`capture_sha256` for the locally kept recording. The checker records the claim
and leaves the capture open for human review. It cannot verify the contents
from a digest. The unattended Linux recovery checks remain separate.
