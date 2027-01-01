# APFS on a second, disposable QEMU disk (opt-in)

Asks one question: can the running guest's own APFS driver mount, write, read, unmount and remount
a volume on a second virtual disk? The system disk stays ext4. Nothing starts this test, no image
contains it, and no default changes.

**Status: not yet run in a guest.** No built system image was available when this was written. What
passed is host-only: fixtures, and the real `mkapfs` and `apfsrw` on image files. That is no
evidence about Darwin's APFS driver.

## Run it

Needs an ordinary user (root is refused), Python 3.11 or later, `debugfs` (e2fsprogs), and the
host tools `mkapfs` and `apfsrw`. Use the bundled tools or
pass any directory that holds both programs.

```sh
nix build -o apfs-tools .#apfs-tools
nix build -o runner .#qemu-runner
nix build -o desktop .#qemu-image         # long; any built image of this kind will do

t=integrations/siliconforest/qemu-dev/apfs-data/apfs_data.py
python3 $t prepare --image desktop/siliconforest-qemu.img --out "$PWD/apfs-run-1" --apfs-tools apfs-tools/bin
python3 $t run --out "$PWD/apfs-run-1" --apfs-tools apfs-tools/bin \
    --runner runner/bin/siliconforest-qemu --boot-disposable-vm      # [--accel kvm] [--timeout 1800]
```

`prepare` needs a directory that does not exist, and each prepared directory boots once. `verify`
repeats the host's read-back. Delete the directory to discard everything. Without `--runner`, set
`QD_AAVMF` as for `qd_run.py`.

| Exit | Status | Meaning |
|---|---|---|
| 0 | PASS | every guest stage passed, and the host read both guest files back from the disk file |
| 1 | FAIL | a stage, the kernel or the host's read-back failed |
| 2 | NOT_RUN | the harness refused, or the guest check never started |
| 77 | BLOCKED | the guest could not do the test safely; no file was written to an APFS volume |

Evidence in the run directory: `result.json`, `vm/serial.log`, `vm/result.json` (the runner's own
view, which also judges the desktop session), `manifest.json`, `sf-apfs-data-check`.

## How the disk is chosen

- **Host.** `prepare` makes `data.img` itself, as a new file, and records its device, inode and
  size. Before the tools or QEMU open it again it must still be that regular file, with one name,
  owned by this user, and hold the container with the recorded random UUID. No option accepts an
  existing disk. The system image is copied; only the copy is edited, with `debugfs`.
- **Guest.** Disk numbers depend on probe order, and `IOVirtIOBlock` does not publish QEMU's
  `serial=`, so neither identifies a disk. The check reads the first 4096 bytes of every
  `/dev/rdisk*` and looks for the recorded magic, block size, block count and UUID. Exactly two
  whole disks (the virtio disk and the container disk the driver synthesizes) and one volume on
  one of them must match, and none may be mounted. Anything else is BLOCKED. There is no fallback.
- After mounting, a random token that the host put on the volume must match before the first file
  is written. The identification is repeated before the remount.

## What the pinned source says

Read in the tree that `release/base-tree.nix` prepares (`src/` paths are in that tree):

- `nix/pkgs/toolchain/kc-arm64.nix` puts `apfs.kext`, `ApfsFileSystemDriver.kext` and
  `IOVirtIOBlock.kext` into the arm64 collection, so no kernel change or kext loading is needed.
- `ApfsFileSystemDriver.cpp` matches whole media, so a bare container without a GPT is enough.
- `mount -t apfs NODE DIR` (`src/Userspace/diskdev_cmds/mount.c`) passes the node straight to the
  driver; there is no `mount_apfs`.
- `apfs_vfsops.c` clears the read-only flag on every mount: `-o ro` gives no protection. That is
  why identification comes before the mount and not after it.
- The guest has no `mkapfs`, `newfs_apfs` or `fsck_apfs`, so the host makes the container. "Create"
  in this test means creating a directory and files, not formatting in the guest.

## Limits

- The expected node layout (two whole disks, one volume) comes from reading the source. If the
  guest publishes something else, the result is BLOCKED and the detail line lists what matched.
- The unmount and remount happen in one boot. Reboots, power loss, snapshots, encryption, several
  volumes, large files and an APFS root are not covered.
- Mounting may itself update APFS metadata (the driver reconciles its space manager) before the
  token is checked. Only this run's container can reach that point.
- No filesystem check is run. Unpatched `apfsck` 0.2.1 fails with "Invalid argument" on hosts with
  16 KiB pages.
- `qd_run.py` always gives the guest QEMU's user network. This test does not use it.
- A virtual disk says nothing about the M1's internal NVMe storage, which this test cannot reach.

## Host tests

```sh
python3 -m unittest tests.test_apfs_data -v
SF_APFS_TOOLS=$PWD/apfs-tools/bin python3 -m unittest tests.test_apfs_data.Host -v
```

The second form adds the real image tools. The staging test runs when `mke2fs` and `debugfs` are on
`PATH`; otherwise both are reported as skipped.
