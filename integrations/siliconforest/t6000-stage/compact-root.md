# J314s process 1 diagnostic image

Use a trusted local ext4 build of the lab root. The script reads files via
debugfs without mounting the image. Install e2fsprogs, fakeroot, llvm-objdump
and gzip on PATH. The destination must be new.

    python3 -B compact-root.py "$results/root.ext4" "$results/compact.ext4"

Use compact.ext4 for both the loader test's --ram-root and the offline
test_aura_md0.py input. Give each run a new frame directory. Only compare
against the JSON trace generated with that same root and kernel collection.

The 80 MiB filesystem contains the original launchd, dyld and their library
closure. The builder compares extracted bytes, checks symlink targets and
runs e2fsck. In the ten-extension AIC probe configuration, this reduced the
packed records from 117,816,816 to 30,022,144 bytes, below the 60 MiB packer
warning. Exact sizes can vary. The VM mounted md0 and attempted to execute
/sbin/launchd. The offline Aura inspection agreed on the new top of kernel
data, 0x10018dec000, and rejected a damaged root.

This tests the first executable only. It provides no working services,
shell, desktop, signature provider or proof of physical boot.
