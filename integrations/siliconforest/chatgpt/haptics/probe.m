// SPDX-License-Identifier: MIT
#import "CoreHaptics.h"
#import "GameController.h"
#include "ForceFeedback.h"
#include <stdio.h>

int main(void) {
    @autoreleasepool {
        if (![GCController controllers] || [[GCController controllers] count] ||
            [GCController current] || [GCController supportsHIDDevice:NULL]) return 1;
        for (NSString *name in @[@"GCDualShockGamepad", @"GCDualSenseGamepad", @"GCXboxGamepad"]) {
            Class profile = NSClassFromString(name);
            if (!profile || [profile new]) return 2;
        }
        CHHapticEventParameter *parameter = [[CHHapticEventParameter alloc]
            initWithParameterID:CHHapticEventParameterIDHapticIntensity value:0.5f];
        CHHapticDynamicParameter *dynamic = [[CHHapticDynamicParameter alloc]
            initWithParameterID:CHHapticDynamicParameterIDHapticSharpnessControl value:0.25f relativeTime:0];
        CHHapticEvent *event = [[CHHapticEvent alloc] initWithEventType:CHHapticEventTypeHapticContinuous
            parameters:@[parameter] relativeTime:0.25 duration:0.5];
        NSError *error = nil;
        CHHapticPattern *pattern = [[CHHapticPattern alloc] initWithEvents:@[event]
            parameters:@[dynamic] error:&error];
        BOOL ok = !error && pattern.duration == 0.75 && parameter.value == 0.5f && dynamic.value == 0.25f;
        [pattern release]; [event release]; [dynamic release]; [parameter release];
        if (!ok) return 3;
        FFDeviceObjectReference device = (void *)1;
        FFEffectObjectReference effect = (void *)1;
        if (FFIsForceFeedback(0) != FFERR_NOINTERFACE ||
            FFCreateDevice(0, &device) != FFERR_NOINTERFACE || device ||
            FFDeviceCreateEffect(device, NULL, NULL, &effect) != FFERR_UNSUPPORTED || effect ||
            FFEffectStart(effect, 1, 0) != FFERR_UNSUPPORTED) return 4;
        puts("controller count=0 profile creation unavailable pattern duration=0.75 force feedback unsupported");
    }
    return 0;
}
