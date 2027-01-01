# J314s payload file transport

Offline run of the path that gets `sf/kernel.bin` from the boot partition into
memory. The [stage checks](../t6000-stage/README.md) compiled that reader and
tested its signature check on bytes already in memory. Here it reads a disk
image. No device is contacted, no chip is enabled, and the output holds only
reports.

```sh
out=$(nix-build --no-out-link --option substitute false)
cat "$out/tests.txt"
```

## What runs

- `pdsf_boot_file`, Aura's `secboot.c` and the record code are the ARM64
  objects of the stage 2 link, with signatures enforced and a disposable key.
- Aura's `chainload.rs`, `gpt.rs`, `nvme.rs` and `secboot.rs`, its FAT library
  and its `nvme.c`, all from the same pinned revision, are built for Linux.
  `nvme.c` cannot be the stage object because that one accesses registers.
- [overlay.py](overlay.py) puts a disk behind the fake controller of the
  [NVMe check](../j314s-nvme/README.md). It aborts on any write command.
- sfdisk, mkfs.fat and mcopy make the disk: 4 KiB sectors, GPT and FAT32. The
  signed file is 1.3 MB of random data in a valid record list, not a kernel.

A good read is one where the signature verifies, the bytes equal the file, the
controller was stopped first, and the unchanged check then refuses chip 0x6000.
Every other case must be refused before the records are looked at.

## Cases

- Contiguous and fragmented files.
- Each I/O command of a fragmented read fails in turn: timeout, wrong tag,
  error status, success with half the data, success with no data. After a
  timeout or a wrong tag nothing more is queued. In the other three the reader
  either recovers the exact bytes or refuses.
- After a lost command, the controller writes to its old buffer once the reader
  has returned. AddressSanitizer would report freed memory. A control build that
  frees those buffers is caught.
- Cluster chains that end early, loop or enter another file, wrong sizes, a
  missing, duplicate, empty, oversized or unsigned file, and one changed bit.
- Damaged or ambiguous partition tables, and a partition that ends inside the
  file.
- An `aura-proxy` file, and an `aura-try` marker, which is refused and not spent.

## Findings

- Aura already has the timeout fix that the pinned m1n1 needs as a
  [patch](../j314s-nvme/README.md), so this path needs no port.
- A command that reports success without writing its data is caught by the
  signature, a GPT checksum or Aura's check of its first multi-block read. The
  record checksums come later, after the chip check, and did not run here.
- For this controller type `nvme_shutdown` returns success even if the
  controller or its firmware did not acknowledge the stop. The reader's "did not
  stop" refusal therefore cannot trigger on a J314s. It relies on the reset.

## Limits

- Nothing in Aura's startup calls `pdsf_boot_file`. The T8103 check and the
  extra lab stop are unchanged.
- The fake controller assumes the ANS reset ends outstanding DMA. Real timing,
  memory ordering, SART and RTKit are not modelled.
- Linux's allocator replaces Aura's. Whether a real collection and root fit in
  Aura's heap next to XNU's memory is not tested. The reader's limit is 256 MiB.
- Which partition stage 1 names, and the layout of a real J314s boot partition,
  are not tested. A pass is not evidence of a J314s boot.

## Replay the compact kernel and RAM disk

Run [signed-root.py](../t6000-stage/signed-root.py) first and save its JSON
report. Use the same signer, kernel collection and RAM disk for this test.
The host needs Nix, Python, sfdisk with 4 KiB sector support, mkfs.fat and
mtools. Run from this directory on AArch64 Linux.

```sh
python3 -B full_transport.py "$aura/tools/secboot_sign.py" "$kc/kernel" \
  "$results/compact.ext4" "$results/verified-root.json"
```

The test compares the two input hashes and the repacked record hash with
the report before building a reader. The report is a local consistency
check. It cannot establish provenance. Each run creates a fresh test key
and sends only the public part to Nix. The private key stays in the Python
process. The disk image and payload are temporary files.

Both contiguous and fragmented reads must match the original records,
verify under the test key and stop at the T8103 check. Separate one-bit
changes in the configuration, kernel and RAM disk must fail signature
verification before reaching that check. The controller is simulated and
allocation uses Linux, so this does not establish the available Aura heap.
