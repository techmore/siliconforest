// SPDX-License-Identifier: MIT
#include <cassert>
#include "J314sProbe.h"

namespace {
struct Header {
    uint32_t info1, info3;
    unsigned calls;
    bool mapped;

    bool open(uint64_t base)
    {
        assert(!calls && base == 0x28e100000ULL);
        calls++;
        return mapped;
    }
    uint32_t read32(uint32_t offset)
    {
        assert((calls == 1 && offset == 4) || (calls == 2 && offset == 12));
        calls++;
        return offset == 4 ? info1 : info3;
    }
};
}

// Exercise the same C++ template as the IOKit build with no write interface.
extern "C" uint32_t probe(const sf_aic::AppleTree *dt, uint32_t info1, uint32_t info3,
                          bool mapped, unsigned *calls)
{
    Header header = {info1, info3, 0, mapped};
    sf_aic::ProbeResult out = {{1, 1}, 1};
    bool valid = sf_aic::probeJ314s(*dt, header, out);
    *calls = header.calls;
    if (!valid) {
        assert(!out.range.base && !out.range.size && !out.sources && !out.accepts(0));
        return 0;
    }
    assert(out.range.base == 0x28e100000ULL && out.range.size == 0x50000);
    for (uint32_t irq = 0; irq < 65536; ++irq)
        assert(out.accepts(irq) == (irq < (info1 & 0xffff)));
    assert(!out.accepts(0xffffffffu));
    return out.sources;
}
