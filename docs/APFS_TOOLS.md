# APFS image tools on aarch64 Linux

`.#apfs-tools` builds host tools that create, fill, read and check APFS **image files** without
mounting them and without root. It is opt-in: no image, release output, launcher or default uses it.

```sh
nix build .#apfs-tools                     # result/bin/apfsrw, mkapfs, apfsck
nix build .#checks.aarch64-linux.apfs-tools -L   # the image tests, in the build sandbox
SF_APFS_TOOLS=$(nix build .#apfs-tools --no-link --print-out-paths) \
  python3 -m unittest tests.test_apfs_tools -v   # the same tests by hand
```

| Program | Source | Use |
|---|---|---|
| `apfsrw` | PureDarwin's `projects/libapfsrw` in the locked base tree (`baseRename` in `sources.lock`), built by its own recipe; MIT, with vendored decoders under their own licences | `mkcontainer` creates; `write`, `mkdir`, `symlink`, `populate`, `rm` change; `cat`, `ls`, `manifest`, `extract` read |
| `mkapfs`, `apfsck` | apfsprogs 0.2.1 from the base tree's nixpkgs pin; GPL-2.0-only | create an empty volume; check an image |

```sh
apfsrw mkcontainer disk.img 8192 NAME      # 8192 blocks of 4096 bytes, the minimum
apfsrw write disk.img /file < local-file   # the file must not exist yet
apfsrw cat disk.img /file | cmp - local-file
apfsck -cuw disk.img                       # 0 and no output: nothing wrong found
```

`IMAGE` may be `FILE@@BYTEOFFSET` for a partition inside a disk image (`apfsrw` only).

## Use image files only

`mkcontainer` and `mkapfs` format whatever path they are given. **`mkcontainer` replaces an existing
image without asking**, and neither program is limited to regular files. Never give them a device
or an existing volume. The tests only use files in a new temporary directory.

## The apfsck change

apfsck 0.2.1 maps single 4096-byte blocks. A kernel with 16 KiB pages refuses those offsets, so on
Apple Silicon Linux it ended with `Invalid argument` for every image, including a new one from
`mkapfs`. `release/apfs-tools.nix` rounds each mapping down to the page. What apfsck checks is unchanged.

## Limits

- Tested on one aarch64 Linux host with 16 KiB pages, on images of 32 MiB. No image was mounted,
  attached to a guest, or read by macOS or Apple's `fsck_apfs`; this is no boot or driver evidence.
- `apfsrw` handles unencrypted containers with 4096-byte blocks.
- `populate` keeps the owner of the source files (the base tree's image recipe uses `fakeroot`) and
  stores each hard link as a separate copy.
- Container and volume UUIDs are random, so two images with equal contents are not byte-identical.
