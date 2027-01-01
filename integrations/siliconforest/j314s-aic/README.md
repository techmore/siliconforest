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

## Emulated interrupt delivery

`AICv2.h` accepts the translated J314s Apple range and a caller-supplied
register interface. It reads INFO1 and INFO3 after validating the event
location. Active sources determine the vector count. Capacity determines
the spacing of the five bitmap banks after each die's configuration words.
The layout must fit below the event offset. A failed probe invalidates
the previous layout. Vector numbers are dense across active dies in this
fixture. This is a local indexing convention, not an Apple DT encoding.

`test_driver.py` verifies the pinned driver hash, applies the platform,
SMP and v1 guard patches to a temporary copy, then applies
`driver-methods.patch` to the interrupt methods. This last patch is **only
for the host fixture**. It relies on the class and register interface in
`emulated.cpp` and cannot be applied as a standalone kext upgrade.
The original handler's registration checks, software disable handling
and barrier calls run with synthetic vectors. The fixture traces calls
to the barrier without modeling concurrent CPUs.

The synthetic two-die case uses 1500 sources per die and 2048 slots.
UART 1097 dispatches to vectors 1097 and 2597. Only the first is
unmasked after dispatch because the second handler disables its vector.
The test also checks an unregistered interrupt, malformed events, mask
word boundaries, event read counts, and rejection of banks that overlap
the event page. The single-die test in `test_aic.py` exercises all 1500
mask and unmask operations without any external source tree.

## Checks from the repository root

Use Python 3, Git and a C++11 compiler. The final two inputs are optional.
Use the live option only on a J314s Linux host. Point SF_AIC_BASE at the
renamed upstream tree containing src/Kernel.

```sh
python3 -B integrations/siliconforest/j314s-aic/test_aic.py -v
SF_AIC_BASE=/path/to/renamed-source SF_ADT_COLLECTION=../aurora-adt \
  python3 -B -m unittest discover -s integrations/siliconforest/j314s-aic -v
SF_J314S_LIVE=1 SF_AIC_BASE=/path/to/renamed-source \
  python3 -B integrations/siliconforest/j314s-aic/test_aic.py -v
```

The layout, probe, event and mask methods also compiled freestanding to
an ARM64 Mach-O object with Clang 21.1.8. Native work still includes ADT
translation, checking real hardware limits, IOKit vector allocation,
ordered mapping and access, and source configuration. No live MMIO,
controller initialization or native boot was attempted.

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
