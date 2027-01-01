# J314s NVMe timeout fix for the pinned m1n1

Offline port of one m1n1 change that is not in this repository's pin. If an
NVMe read times out, the controller may still write to its buffer later. The
pinned Rust file reader frees that buffer, so the write can land in memory
that something else now uses. The patch keeps the buffer allocated and
refuses further reads from that reader.

Nothing in the release build uses this directory. No image from it has been
run or installed.

## Source

[patches/0001](patches/0001-nvme-Retain-Rust-destinations-after-uncertain-DMA.patch)
is the unmodified commit
[3b1db8241961](https://github.com/chriskearney/siliconforest-m1n1/commit/3b1db8241961f0ca3624b1ca7e675cb4cec6ab9e)
by Ryan Murray, with its sign-off and its "Assisted-by: LLM" line. m1n1 is
[MIT licensed](../../../LICENSES/third-party/m1n1-LICENSE.txt), copyright The
Asahi Linux Contributors.

The commit comes from a branch that diverged from the pin `121fcbf35d45`, but
it applies without fuzz. The patched nvme.rs and nvme.h equal the upstream
files at that commit. nvme.c only gains `nvme_dma_uncertain()`. Its other
differences from the upstream file are the pin's own and are kept.

## Run

From this directory, on AArch64 Linux:

```sh
export SF_ADT_COLLECTION="$HOME/Projects/siliconforest-vm/aurora-adt"
nix-shell --pure --keep SF_ADT_COLLECTION --run 'python3 -B test_nvme.py -v'
nix-build stage2.nix -A stage2 --no-out-link
```

[stage2.nix](stage2.nix) applies the patch before the release patches and
otherwise uses the [release recipe](../../../release/boot-stages.nix),
including its check that stage 2 fits in stage 1's space. That check uses the
unpatched stage 1. `-A stage1` builds the patched stage 1, which has the same
reader. Both builds check that the Rust reader uses the new C function. Both images
have `j314s-nvme-offline` in their version tag. Stage 2
still accepts T8103 only, so it cannot start XNU on a J314s.

## What the tests cover

- The three upstream Rust tests, in the patched tree.
- The real nvme.c and nvme.rs, linked with [a fake controller](controller.c).
  It reads the queued commands and their page lists, and performs the late
  write after the reader has been dropped.
- Single-block, 64-block read-ahead, two-block and 256-block reads. In the
  pinned source every late page hits freed memory. With the patch none does,
  after a timeout or after a completion with the wrong tag.
- After a timeout no further read is queued. Shutdown, a new start and new
  reads then work in the model.
- A read that completes with an error does not keep its buffer.
- Removing either of the two retention steps brings the bug back.
- All four J314s restore trees describe the controller type and register
  window that the model uses.

## Limits

- The fake controller assumes that the ANS reset in `nvme_shutdown` ends all
  outstanding DMA. On this controller type the pin frees its queues after that
  reset even if the shutdown commands failed. The patch does not change this.
- The separate APFS reader in apfs.rs still frees its one-block buffer after a
  timeout. Only the m1n1 proxy's gigalocker request uses it. Upstream's commit
  does not cover it either.
- Each timeout loses at most one buffer, 256 KiB or 1 MiB, until reboot.
- Memory ordering, SART, RTKit and real timing are not modelled.
