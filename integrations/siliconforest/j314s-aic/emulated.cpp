// Host fixture for SFAppleAIC's actual patched interrupt methods only.
#include "AICv2.h"
#include <assert.h>
using namespace sf_aic;

struct IOService {};
using IOReturn = int;
using IOInterruptVectorNumber = long;
enum { kIOReturnSuccess, kIOReturnNotReady, kIOInterruptTypeLevel };
struct IOInterruptVector {
    bool interruptActive, interruptDisabledSoft, interruptDisabledHard, interruptRegistered;
    void (*handler)(void *, void *, IOService *, int);
    void *target, *refCon;
    IOService *nub;
    int source;
};
static unsigned barriers;
static void OSMemoryBarrier() { ++barriers; } // trace calls only, single-threaded
struct SFAppleAIC {
    AICv2 layout;
    uint32_t numIRQs, info1, info3;
    struct Write { uint32_t offset, bits; } writes[8];
    unsigned nwrite, reads, cursor, delivered;
    uint32_t events[8];
    IOInterruptVector vectors[3000];

    uint32_t read32(uint32_t offset) {
        ++reads;
        if (offset == 4) return info1;
        if (offset == 12) return info3;
        assert(offset == 0xc000 && cursor < 8);
        return events[cursor++];
    }
    void write32(uint32_t offset, uint32_t bits) {
        assert(nwrite < 8);
        writes[nwrite++] = {offset, bits};
    }
    IOReturn handleInterrupt(void *, IOService *, int);
    bool vectorCanBeShared(IOInterruptVectorNumber, IOInterruptVector *);
    int getVectorType(IOInterruptVectorNumber, IOInterruptVector *);
    void disableVectorHard(IOInterruptVectorNumber, IOInterruptVector *);
    void enableVector(IOInterruptVectorNumber, IOInterruptVector *);
};
#include "methods.inc"

static void handle(void *target, void *, IOService *, int source) {
    SFAppleAIC &d = *static_cast<SFAppleAIC *>(target);
    assert(d.vectors[source].interruptActive && barriers);
    if (source == 1097) {
        assert(d.delivered == 0 && !d.nwrite);
    } else {
        assert(source == 1500 + 1097 && d.delivered == 1 && d.nwrite == 1);
        d.vectors[source].interruptDisabledSoft = true;
    }
    ++d.delivered;
}

int main() {
    SFAppleAIC d = {};
    const Range range = {0x28e100000ULL, 0x50000};
    auto probe = [&]() { return d.layout.probe(d, 2, 1, &range, 1, 0xc000); };
    assert(!d.layout.probe(d, 1, 1, &range, 1, 0xc000));
    assert(!d.layout.probe(d, 2, 1, &range, 1, 0x2004));
    assert(!d.reads);
    d.info1 = (1u << 24) | 1500; // two dies, 1500 active IRQs per die
    d.info3 = 2048;
    assert(probe() && d.reads == 2 && d.layout.count() == 3000);
    assert(d.handleInterrupt(nullptr, nullptr, 0) == kIOReturnNotReady);
    assert(d.cursor == 0);
    d.numIRQs = d.layout.count();
    for (unsigned i = 1097; i < 3000; i += 1500) {
        auto &v = d.vectors[i];
        v.interruptRegistered = true;
        v.handler = handle;
        v.source = i;
        v.target = &d;
    }
    d.events[0] = 0x10000 | 1097;
    d.events[1] = 0x01010000 | 1097;
    d.events[2] = 0x01010000 | 31; // unregistered, hard mask
    d.events[3] = 0x02010000 | 1097; // invalid die
    d.events[4] = 0x10000 | 1500; // invalid local source
    d.events[5] = 0x40000 | 1097; // unsupported
    d.events[6] = 0;
    assert(d.handleInterrupt(nullptr, nullptr, 0) == kIOReturnSuccess);
    assert(d.delivered == 2 && d.cursor == 7 && d.reads == 9);
    assert(!d.vectors[1097].interruptActive && !d.vectors[2597].interruptActive);
    assert(d.vectors[2597].interruptDisabledHard && d.vectors[1531].interruptDisabledHard);
    assert(barriers == 7 && d.nwrite == 2);
    // 0x2000 config, 0x100 bitmap banks, 0x2500 stride.
    assert(d.writes[0].offset == 0x4388 && d.writes[0].bits == 0x200);
    assert(d.writes[1].offset == 0x6700 && d.writes[1].bits == 0x80000000);
    d.enableVector(2999, nullptr);
    assert(d.writes[2].offset == 0x68b8 && d.writes[2].bits == (1u << 27));
    d.disableVectorHard(-1, nullptr);
    d.enableVector(3000, nullptr);
    assert(d.nwrite == 3);

    d.info3 = 8192; // both dies together would overlap event page
    assert(!probe() && !d.layout.count());
    d.info3 = 1499;
    assert(!probe());
    d.info3 = 1501; // no whole number of bitmap words
    assert(!probe());
    d.info1 = 0;
    d.info3 = 2048;
    assert(!probe());
    assert(d.handleInterrupt(nullptr, nullptr, 0) == kIOReturnNotReady);
    d.enableVector(0, nullptr);
    assert(d.nwrite == 3 && d.cursor == 7);
}
