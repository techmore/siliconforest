# J314s AICv2 event selection

This is an offline driver component and an optional guard for the old driver.
Neither is in a boot recipe. Keep the existing M1 Pro eligibility checks in place.

On this J314s the read-only Linux inventory reported the AICv2 core at
`0x28e100000` (0xc000 bytes) and a four-byte event register at `0x28e10c000`.
UART0 has interrupt 1097. The legacy 10-bit mask would alias it to 73.
`AICEvent.h` selects the second mapping at offset zero for this layout. Its
J293 control uses the first mapping at offset 0x2004. Unknown layouts fail.
The function takes translated Linux physical ranges. Passing raw Apple device
tree offsets would be incorrect.

`decodeV2` uses the supplied INFO1 count and last die. It preserves the
16-bit source number and 8-bit die separately. Only a result tagged IRQ is
an external interrupt. The hardware count is unknown on this machine.
Tests supply synthetic words, including all 65,536 possible source numbers
with a two-die configuration. They do not read or acknowledge any interrupts.

`require-aic-v1.patch` applies to SFAppleAIC.cpp after m1-bringup-platform
and m1-smp 0004. The old driver unconditionally writes AICv1 target and mask
registers. The guard requires the exact NUL-terminated compatible string
`aic,1` before mapping. Counting ranges would misidentify both controllers.
The J293 Apple tree has two pairs and the J314s has one. The guard test
checks patch application and source ordering only. No kext was built.

`selectAppleEvent` takes translated Apple ranges. On the J314s the
`aic,2` range starts at 0x28e100000 and spans 0x50000 bytes. The
`aic-iack-offset` value of 0xc000 selects the same event address as
Linux's second mapping. Test the public references from the repository root
with `SF_ADT_COLLECTION=../aurora-adt python3 -B integrations/siliconforest/j314s-aic/test_aurora_adt.py`
using [Aurora's pinned collection](https://github.com/aurora-silicon/adt-collection/tree/95ab72681e49537014eccc4dcb8ae57774313e9b).

## Checks from the repository root

Use Python 3, Git and a C++11 compiler. The final two inputs are optional.
Use the live option only on a J314s Linux host. Point SF_AIC_BASE at the
renamed upstream tree containing src/Kernel.

```sh
python3 -B integrations/siliconforest/j314s-aic/test_aic.py -v
SF_J314S_LIVE=1 SF_AIC_BASE=/path/to/renamed-source \
  python3 -B integrations/siliconforest/j314s-aic/test_aic.py -v
```

The helper also compiled freestanding to an ARM64 Mach-O object with
Clang 21.1.8. Remaining work includes ADT translation, validating hardware
limits, mapping and ordering event reads, per-die vector routing, source
configuration, masking and interrupt acknowledgement. No native boot was tried.

## Evidence

- [Host inventory](../../../tools/m1_host_inventory.py) and
  [fixture provenance](../../../fixtures/apple-platform/t6000-j314s.json).
- Local Linux 7.2.11 source, `drivers/irqchip/irq-apple-aic.c` (SHA-256
  `2895676d6f5407a72fef8f98d2673e2c124785fa6f9fe565ef334b671494aede`).
  See AIC_EVENT fields, AIC2_INFO1, aic2_info, and the mapping of region 1.
  The layout is also documented in the
  [upstream driver](https://github.com/torvalds/linux/blob/v6.16/drivers/irqchip/irq-apple-aic.c).
- Local Linux 7.2.11 `arch/arm64/boot/dts/apple/t600x-die0.dtsi` (SHA-256
  `c9370fcec9b8527ee7439d5a5a1e60bfa7d72934ad49eb91c9a4780c1a3d3321`),
  interrupt-controller@28e100000. The running host and inspected source have
  different kernel versions.
- [Earlier review and pinned PureDarwin source](../../../docs/M1_PRO_COMPATIBILITY.md).
  The guard test checks the renamed SFAppleAIC.cpp hash before patching a copy.
