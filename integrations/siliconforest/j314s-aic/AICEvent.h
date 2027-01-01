// Offline AIC decoding. See README.md for the register and device tree sources.
#pragma once
#include <stdint.h>

namespace sf_aic {
struct Range {
    uint64_t base, size;
};
struct EventRegister {
    unsigned range;
    uint32_t offset;
};

// Accept only the two observed Linux DT layouts. This does not translate ADT
// child addresses or grant the caller permission to touch either range.
inline bool selectEvent(unsigned version, unsigned cells, const Range *ranges,
                        unsigned count, EventRegister &out)
{
    if (!ranges)
        return false;
    if (version == 1 && cells == 3 && count == 1 &&
        ranges[0].base == 0x23b100000ULL && ranges[0].size == 0x8000) {
        out = {0, 0x2004};
        return true;
    }
    if (version == 2 && cells == 4 && count == 2 &&
        ranges[0].base == 0x28e100000ULL && ranges[0].size == 0xc000 &&
        ranges[1].base == 0x28e10c000ULL && ranges[1].size == 4) {
        out = {1, 0};
        return true;
    }
    return false;
}

// J314s Apple DT, after translation through /arm-io/ranges. The event
// offset comes from the live aic-iack-offset property, not a Linux DT index.
inline bool selectAppleEvent(unsigned version, unsigned cells, const Range *ranges,
                             unsigned count, uint64_t iackOffset, EventRegister &out)
{
    if (!ranges || version != 2 || cells != 1 || count != 1 ||
        ranges[0].base != 0x28e100000ULL || ranges[0].size != 0x50000 ||
        iackOffset != 0xc000)
        return false;
    out = {0, static_cast<uint32_t>(iackOffset)};
    return true;
}

enum class Kind { None, IRQ, Unsupported, Invalid };
struct Event {
    Kind kind;
    unsigned die, number;
};

// info1 and event are previously acquired words. Only an external IRQ
// can be dispatched. A hardware interrupt number is local to its die.
inline Event decodeV2(uint32_t info1, uint32_t event)
{
    const unsigned count = info1 & 0xffff;
    const unsigned lastDie = (info1 >> 24) & 0xf;
    const unsigned die = event >> 24;
    const unsigned type = (event >> 16) & 0xff;
    const unsigned number = event & 0xffff;
    if (count == 0 || die > lastDie)
        return {Kind::Invalid, die, number};
    if (!event)
        return {Kind::None, 0, 0};
    if (type != 1)
        return {Kind::Unsupported, die, number};
    return {number < count ? Kind::IRQ : Kind::Invalid, die, number};
}
} // namespace sf_aic
