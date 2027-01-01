// SPDX-License-Identifier: MIT
// Isolated AICv2 discovery build. No controller, event acknowledgement or routing.
#include "SFAppleAIC.h"
#include <IOKit/IORegistryEntry.h>
#include <IOKit/IODeviceTreeSupport.h>
#include <IOKit/IOMemoryDescriptor.h>
#include <IOKit/IOLib.h>
#include <libkern/c++/OSData.h>
#include "J314sProbe.h"

namespace {
struct Header {
    IOMemoryMap *mapping = nullptr;
    ~Header() { if (mapping) mapping->release(); }
    bool open(uint64_t base)
    {
        IOMemoryDescriptor *desc = IOMemoryDescriptor::withPhysicalAddress(base, 16, kIODirectionOut);
        if (!desc) return false;
        mapping = desc->map(kIOMapAnywhere | kIOMapInhibitCache | kIOMapReadOnly);
        desc->release();
        return mapping && mapping->getLength() >= 16 && mapping->getVirtualAddress();
    }
    uint32_t read32(uint32_t offset) const
    {
        const auto p = reinterpret_cast<const volatile uint32_t *>(mapping->getVirtualAddress() + offset);
        const uint32_t word = *p;
        __asm__ volatile("dmb oshld" ::: "memory");
        return word;
    }
};
struct Node {
    IORegistryEntry *entry;
    explicit Node(const char *path) : entry(IORegistryEntry::fromPath(path, gIODTPlane)) {}
    ~Node() { if (entry) entry->release(); }
    sf_aic::Property get(const char *key) const
    {
        OSData *data = entry ? OSDynamicCast(OSData, entry->getProperty(key)) : nullptr;
        if (!data) return {};
        return {data->getBytesNoCopy(), data->getLength()};
    }
};
}

bool SFAppleAIC_init(void)
{
    Node root("/"), arm("/arm-io"), aic("/arm-io/aic"), uart("/arm-io/uart0");
    sf_aic::AppleTree tree = {
        root.get("target-type"), arm.get("compatible"), arm.get("ranges"),
        aic.get("compatible"), aic.get("interrupt-controller"), aic.get("reg"),
        aic.get("#interrupt-cells"), aic.get("aic-iack-offset"), aic.get("AAPL,phandle"),
        uart.get("interrupt-parent"), uart.get("interrupts")
    };
    Header header;
    sf_aic::ProbeResult result;
    if (sf_aic::probeJ314s(tree, header, result)) {
        IOLog("SFAppleAIC: J314s AICv2 probe at 0x%llx, %u sources, routing unavailable\n",
              (unsigned long long)result.range.base, result.sources);
    } else {
        IOLog("SFAppleAIC: rejected J314s AICv2 probe\n");
    }
    // The platform hook asks whether an interrupt controller is operational.
    return false;
}
