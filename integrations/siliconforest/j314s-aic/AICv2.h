// AICv2 external IRQ register layout for the J314s's single Apple DT window.
// No physical pointers. The caller supplies ordered read32/write32 operations.
#pragma once
#include "AICEvent.h"

namespace sf_aic {
class AICv2 {
    uint32_t info1 = 0, eventOffset = 0, stride = 0;
    uint32_t setOffset = 0, clearOffset = 0, vectorCount = 0;
public:
    // A failed reprobe also invalidates the previous configuration.
    template<class Registers>
    bool probe(Registers &regs, unsigned version, unsigned cells, const Range *ranges,
               unsigned count, uint64_t iackOffset)
    {
        *this = AICv2();
        EventRegister event;
        if (!selectAppleEvent(version, cells, ranges, count, iackOffset, event))
            return false;

        const uint32_t i1 = regs.read32(0x4);
        const uint32_t i3 = regs.read32(0xc);
        const unsigned sources = i1 & 0xffff;
        const unsigned dies = 1 + ((i1 >> 24) & 15);
        const unsigned capacity = i3 & 0xffff;
        // Linux irq-apple-aic.c uses MAX_IRQ, not NR_IRQ, for each bank.
        // All calculations fit uint32_t (capacity <= 65535, dies <= 16).
        if (!sources || sources > capacity || (capacity & 31))
            return false;
        const uint32_t config = 0x2000, bank = 4 * (capacity / 32);
        const uint32_t bytes = 4 * capacity + 5 * bank;
        if (config + dies * bytes > event.offset)
            return false;
        info1 = i1;
        eventOffset = event.offset;
        stride = bytes;
        setOffset = config + 4 * capacity + 2 * bank;
        clearOffset = setOffset + bank;
        vectorCount = dies * sources;
        return true;
    }

    uint32_t count() const { return vectorCount; }

    // Read once. A nonzero IRQ word has already acknowledged and masked it.
    template<class Registers>
    Kind next(Registers &regs, uint32_t &vector) const
    {
        if (!vectorCount)
            return Kind::Invalid;
        const Event event = decodeV2(info1, regs.read32(eventOffset));
        if (event.kind == Kind::IRQ)
            vector = event.die * (info1 & 0xffff) + event.number;
        return event.kind;
    }

    template<class Registers>
    bool mask(Registers &regs, uint64_t vector, bool disable) const
    {
        if (vector >= vectorCount)
            return false;
        const uint32_t local = static_cast<uint32_t>(vector) % (info1 & 0xffff);
        const uint32_t die = static_cast<uint32_t>(vector) / (info1 & 0xffff);
        const uint32_t base = disable ? setOffset : clearOffset;
        regs.write32(base + die * stride + 4 * (local / 32), 1u << (local % 32));
        return true;
    }
};
} // namespace sf_aic
