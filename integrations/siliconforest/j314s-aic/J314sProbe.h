// SPDX-License-Identifier: MIT
#pragma once
#include "AICv2.h"

namespace sf_aic {
// Borrowed Apple DT property bytes, which may be only 4-byte aligned.
struct Property {
    const void *data;
    unsigned size;

    template<class T> bool copy(T &out) const
    {
        if (!data || size != sizeof(out)) return false;
        __builtin_memcpy(&out, data, sizeof(out));
        return true;
    }
    template<unsigned N> bool matches(const char (&s)[N]) const
    {
        return data && size == N && !__builtin_memcmp(data, s, N);
    }
};

struct AppleTree {
    Property target, soc, ranges, controller, master, reg, cells, iack;
    Property phandle, uartParent, uartInterrupt;
};

struct ProbeResult {
    Range range;
    uint32_t sources;
    bool accepts(uint32_t irq) const { return irq < sources; }
};

// Only the J314s one-cell, single-die interrupt domain is represented here.
// INFO1 gives live source count. INFO3 capacity is not a valid IRQ limit.
template<class Header>
bool probeJ314s(const AppleTree &dt, Header &header, ProbeResult &out)
{
    out = {};
    Range reg;
    uint32_t cells, handle, parent, irq;
    uint64_t iack;
    if (!dt.target.matches("J314s") || !dt.soc.matches("arm-io,t6000") ||
        !dt.controller.matches("aic,2") || !dt.master.matches("master") ||
        !dt.reg.copy(reg) || !dt.cells.copy(cells) || !dt.iack.copy(iack) ||
        !dt.phandle.copy(handle) || !handle || !dt.uartParent.copy(parent) ||
        parent != handle || !dt.uartInterrupt.copy(irq) || irq != 1097 ||
        !dt.ranges.data || !dt.ranges.size || dt.ranges.size % 24)
        return false;

    Range translated = {};
    unsigned matches = 0;
    const auto bytes = static_cast<const uint8_t *>(dt.ranges.data);
    for (unsigned pos = 0; pos < dt.ranges.size; pos += 24) {
        uint64_t row[3];
        __builtin_memcpy(row, bytes + pos, sizeof(row));
        const uint64_t bus = row[0], base = row[1], span = row[2];
        if (!span || span > ~uint64_t(0) - bus || span > ~uint64_t(0) - base)
            return false;
        if (reg.base < bus || reg.base - bus >= span) continue;
        const uint64_t delta = reg.base - bus;
        if (reg.size > span - delta) return false;
        translated = {base + delta, reg.size};
        ++matches;
    }
    EventRegister event;
    if (!selectAppleEvent(2, cells, &translated, matches, iack, event)) return false;
    if (!header.open(translated.base)) return false;
    struct Snapshot {
        uint32_t info1, info3;
        uint32_t read32(uint32_t offset) const
        {
            return offset == 4 ? info1 : offset == 12 ? info3 : 0;
        }
    } snapshot = {header.read32(4), header.read32(12)};
    AICv2 layout;
    if ((snapshot.info1 & 0x0f000000u) ||
        !layout.probe(snapshot, 2, cells, &translated, matches, iack) ||
        irq >= layout.count())
        return false;
    out = {translated, layout.count()};
    return true;
}
} // namespace sf_aic
