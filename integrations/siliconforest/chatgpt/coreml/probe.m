// SPDX-License-Identifier: MIT
#import "CoreML.h"
#include <dispatch/dispatch.h>
#include <stdio.h>

int main(void) {
    @autoreleasepool {
        MLModelConfiguration *config = [[[MLModelConfiguration alloc] init] autorelease];
        config.computeUnits = 0;
        MLPredictionOptions *options = [[[MLPredictionOptions alloc] init] autorelease];
        options.outputBackings = [NSDictionary dictionaryWithObject:@"value" forKey:@"key"];
        if (!config || config.computeUnits || ![options.outputBackings objectForKey:@"key"]) return 1;
        NSError *error = nil;
        NSArray *shape = [NSArray arrayWithObjects:@2, @3, nil];
        MLMultiArray *a = [[MLMultiArray alloc] initWithShape:shape dataType:0x10020 error:&error];
        if (!a || error || a.count != 6 || a.dataType != 0x10020) return 2;
        MLFeatureValue *v = [MLFeatureValue featureValueWithMultiArray:a];
        [a release];
        if (!v || v.type != 5 || [v multiArrayValue] != a) return 3;
        __block int ok = 0;
        [a getMutableBytesWithHandler:^(void *data, NSInteger size, NSArray *strides) {
            if (size == 24 && [[strides objectAtIndex:0] intValue] == 3 &&
                [[strides objectAtIndex:1] intValue] == 1) ((float *)data)[5] = 7;
        }];
        [a getBytesWithHandler:^(const void *data, NSInteger size) {
            if (size == 24 && ((const float *)data)[5] == 7) ok = 1;
        }];
        if (!ok) return 4;
        if ([[MLMultiArray alloc] initWithShape:[NSArray arrayWithObject:@(-1)] dataType:0x10020 error:&error] || !error) return 5;
        error = nil;
        if ([MLModel modelWithContentsOfURL:nil configuration:config error:&error] || !error ||
            [[MLModel availableComputeDevices] count]) return 6;
        error = nil;
        MLModel *empty = [[[MLModel alloc] init] autorelease];
        if ([empty predictionFromFeatures:nil options:options error:&error] || !error) return 9;
        dispatch_semaphore_t sem = dispatch_semaphore_create(0);
        __block int rejected = 0;
        SFMLResult done = ^(id value, NSError *reason) {
            rejected = !value && reason && [reason code] == 1;
            dispatch_semaphore_signal(sem);
        };
        [MLModel compileModelAtURL:nil completionHandler:done];
        if (dispatch_semaphore_wait(sem, dispatch_time(DISPATCH_TIME_NOW, 5*NSEC_PER_SEC)) || !rejected) return 7;
        rejected = 0;
        [MLModel loadContentsOfURL:nil configuration:config completionHandler:done];
        if (dispatch_semaphore_wait(sem, dispatch_time(DISPATCH_TIME_NOW, 5*NSEC_PER_SEC)) || !rejected) return 8;
        dispatch_release(sem);
        puts("CoreML private: array round-trip, model errors, zero devices");
    }
    return 0;
}
