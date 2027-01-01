// Compile against the real kernel IOKit ABI with no controller registration.
// The caller owns the fixture's vector array and register state for its lifetime.
#include <IOKit/IOInterruptController.h>
#include <IOKit/IOLib.h>
#include "AICv2.h"

class SFJ314sAICOffline : public IOInterruptController
{
    OSDeclareDefaultStructors(SFJ314sAICOffline)
public:
    struct Fixture {
        uint32_t info1, info3;
        const uint32_t *events;
        uint32_t remaining;
        uint32_t lastOffset, lastBits;
    };
    bool bindFixture(Fixture &, const sf_aic::Range &, uint64_t, IOInterruptVector *, uint32_t);
    bool setSoftwarePending(const void *specifier, unsigned length, bool active);
    IOReturn handleInterrupt(void *, IOService *, int) APPLE_KEXT_OVERRIDE;
    bool vectorCanBeShared(IOInterruptVectorNumber, IOInterruptVector *) APPLE_KEXT_OVERRIDE;
    int getVectorType(IOInterruptVectorNumber, IOInterruptVector *) APPLE_KEXT_OVERRIDE;
    void disableVectorHard(IOInterruptVectorNumber, IOInterruptVector *) APPLE_KEXT_OVERRIDE;
    void enableVector(IOInterruptVectorNumber, IOInterruptVector *) APPLE_KEXT_OVERRIDE;
private:
    friend class sf_aic::AICv2;
    sf_aic::AICv2 layout;
    Fixture *fixture = nullptr;
    uint32_t numIRQs = 0;

    uint32_t read32(uint32_t offset) {
        if (offset == 4) return fixture->info1;
        if (offset == 12) return fixture->info3;
        if (offset != 0xc000 || !fixture->remaining) return 0;
        --fixture->remaining;
        return *fixture->events++;
    }
    void write32(uint32_t offset, uint32_t bits) {
        fixture->lastOffset = offset;
        fixture->lastBits = bits;
    }
};

#define super IOInterruptController
OSDefineMetaClassAndStructors(SFJ314sAICOffline, IOInterruptController);
#undef super

bool SFJ314sAICOffline::bindFixture(Fixture &data, const sf_aic::Range &translated,
                                    uint64_t iack, IOInterruptVector *storage, uint32_t count)
{
    if (fixture || !storage || (data.remaining && !data.events))
        return false;
    fixture = &data;
    if (!layout.probe(*this, 2, 1, &translated, 1, iack) || layout.count() != count) {
        layout = sf_aic::AICv2();
        fixture = nullptr;
        return false;
    }
    vectors = storage;
    numIRQs = count;
    return true;
}

// Only the fixture can be bound here. Never publish an unvalidated
// specifier to IOInterruptController's directly indexed vector array.
bool SFJ314sAICOffline::setSoftwarePending(const void *specifier, unsigned length, bool active)
{
    IOInterruptVectorNumber vector;
    return fixture && layout.appleVector(specifier, length, vector) &&
           layout.softwarePending(*this, vector, active);
}

// Generated from the same pinned, post-SMP source as the host method test.
#include "methods.inc"
