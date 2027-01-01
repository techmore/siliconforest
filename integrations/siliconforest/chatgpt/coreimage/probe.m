// SPDX-License-Identifier: MIT
#import <Foundation/Foundation.h>
#include <stdio.h>
extern NSString *const CIDetectorAccuracy, *const CIDetectorAccuracyHigh, *const CIDetectorAccuracyLow;
extern NSString *const CIDetectorTypeFace, *const CIDetectorTypeText;
@interface CIDetector : NSObject
+ (instancetype)detectorOfType:(NSString *)type context:(id)context options:(NSDictionary *)options;
@end
int main(void) {
    @autoreleasepool {
        if (!NSClassFromString(@"CIImage") || !NSClassFromString(@"CIDetector")) return 1;
        for (NSString *type in @[CIDetectorTypeFace, CIDetectorTypeText]) {
            for (NSString *accuracy in @[CIDetectorAccuracyHigh, CIDetectorAccuracyLow]) {
                if ([CIDetector detectorOfType:type context:nil options:@{ CIDetectorAccuracy: accuracy }]) return 2;
            }
        }
        puts("CoreImage PASS: retained CIImage present, face and text detection unavailable");
    }
    return 0;
}
