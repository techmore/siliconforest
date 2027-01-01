// SPDX-License-Identifier: MIT
#import "blit.h"
#include <stdio.h>
#include <stdlib.h>
extern id MTLCreateSystemDefaultDevice(void);
extern NSArray *MTLCopyAllDevices(void);
extern NSArray *MTLCopyAllDevicesWithObserver(id *, void (^)(id, NSString *));
int main(void) {
    @autoreleasepool {
        if (unsetenv("SF_METAL_ENABLE_REAL_DEVICE")) return 1;
        id token = nil;
        NSArray *devices = MTLCopyAllDevices();
        NSArray *observed = MTLCopyAllDevicesWithObserver(&token, ^(id d, NSString *s) {});
        if (MTLCreateSystemDefaultDevice() || !devices || !observed ||
            devices.count || observed.count || token) return 2;
        [devices release];
        [observed release];
        if (![MTLCommonCounterTimestamp isEqualToString:@"GPUTimestamp"] ||
            ![MTLCommonCounterSetTimestamp isEqualToString:@"timestamp"]) return 3;
        MTLBlitPassDescriptor *pass = [MTLBlitPassDescriptor blitPassDescriptor];
        MTLBlitPassSampleBufferAttachmentDescriptor *slot = pass.sampleBufferAttachments[0];
        if (!slot || slot.sampleBuffer || slot.startOfEncoderSampleIndex != ~(NSUInteger)0 ||
            slot.endOfEncoderSampleIndex != ~(NSUInteger)0) return 4;
        slot.startOfEncoderSampleIndex = 5;
        slot.endOfEncoderSampleIndex = 9;
        MTLBlitPassDescriptor *copy = [[pass copy] autorelease];
        slot.startOfEncoderSampleIndex = 1;
        if (copy.sampleBufferAttachments[0].startOfEncoderSampleIndex != 5 ||
            copy.sampleBufferAttachments[0].endOfEncoderSampleIndex != 9) return 5;
        puts("Metal: blit descriptor copies and timestamp names, no GPU advertised");
    }
    return 0;
}
