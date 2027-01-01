# Offline check for a disposable SiliconForest VM

Use a stopped test disk on Linux. Keep the VM stopped during the entire
check. The tool accepts a regular raw GPT image or a qcow2 overlay backed by
regular files. It refuses symlinks, devices and disks that appear to be in use.
For an overlay allow enough free temporary space for a raw copy.

```sh
python3 tools/sf_disk_check.py /path/to/stopped-test.qcow2 --json
```

The check needs e2fsprogs and, for overlays, qemu-img. It runs e2fsck with
read-only checks. It does not mount the guest filesystem or replay a journal.

| Exit | Interpretation |
|---|---|
| 0 | No ext4 metadata errors detected |
| 1 | Check failed. Preserve the original and inspect the reported errors |
| 2 | Disk refused or check could not complete |
| 77 | Unsettled journal or unclean shutdown. Treat the result as inconclusive |

This cannot establish file contents, crash safety or write latency. An orphan
list can account for errors after a guest stopped with open deleted files.
Keep that result separate from a clean shutdown. See [storage notes](roadmap/issues/SF-R-storage.md).
