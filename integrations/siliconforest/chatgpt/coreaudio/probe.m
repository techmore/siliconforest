// SPDX-License-Identifier: MIT
#import <CoreAudio/CATapDescription.h>
#include "api.h"
#include <stdio.h>
int main(void) {
    @autoreleasepool {
        CATapDescription *tap = [[[CATapDescription alloc] initStereoGlobalTapButExcludeProcesses:@[@7]] autorelease];
        [tap setPrivate:YES];
        tap.stream = @2;
        if (!tap.UUID || !tap.isPrivate || !tap.isExclusive || !tap.isMixdown || tap.isMono ||
            [tap.stream intValue] != 2 || [tap.processes count] != 1) return 1;
        AudioDeviceID device = 42;
        if (AudioHardwareCreateAggregateDevice((CFDictionaryRef)@{}, &device) != kAudioHardwareUnsupportedOperationError ||
            device != kAudioObjectUnknown) return 2;
        if (AudioHardwareDestroyAggregateDevice(0) != kAudioHardwareBadDeviceError) return 3;
        AudioObjectPropertyAddress address = {kAudioHardwarePropertyDevices, kAudioObjectPropertyScopeGlobal, 0};
        Listener callback = ^(UInt32 n, const AudioObjectPropertyAddress *a) { (void)n; (void)a; };
        if (AudioObjectAddPropertyListenerBlock(0, &address, NULL, callback) != kAudioHardwareBadObjectError) return 4;
        if (AudioObjectRemovePropertyListenerBlock(1, &address, NULL, callback) != kAudioHardwareUnknownPropertyError) return 5;
        puts("CoreAudio: tap description, no aggregate device, invalid listeners rejected");
    }
    return 0;
}
