// SPDX-License-Identifier: MIT
#import <Foundation/Foundation.h>
@class CIContext, CIImage;
@interface CIDetector : NSObject
@end

@implementation CIDetector
// No detector models are installed. Do not return a successful empty scan.
+ (instancetype)detectorOfType:(NSString *)type context:(CIContext *)context options:(NSDictionary *)options {
    return nil;
}
- (instancetype)init { [self release]; return nil; }
- (NSArray *)featuresInImage:(CIImage *)image { return nil; }
- (NSArray *)featuresInImage:(CIImage *)image options:(NSDictionary *)options { return nil; }
@end
