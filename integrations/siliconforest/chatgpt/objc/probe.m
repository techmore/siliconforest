// SPDX-License-Identifier: MIT
#import <Foundation/NSObject.h>
#include <stdio.h>

extern id objc_claimAutoreleasedReturnValue(id);
extern id objc_autoreleaseReturnValue(id);
static unsigned freed;
@interface SFClaimTest : NSObject
@end
@implementation SFClaimTest
- (void)dealloc {
    ++freed;
    [super dealloc];
}
@end

__attribute__((noinline)) static id produce(void) {
    return objc_autoreleaseReturnValue([[SFClaimTest alloc] init]);
}

int main(void) {
    @autoreleasepool {
        if (objc_claimAutoreleasedReturnValue(nil) != nil) return 1;
        for (unsigned i = 0; i < 100; ++i) {
            id retained;
            @autoreleasepool {
                id original = produce();
                retained = objc_claimAutoreleasedReturnValue(original);
                if (!retained || retained != original) return 2;
            }
            if (freed != i) return 3;
            [retained release];
            if (freed != i + 1) return 4;
        }
    }
    puts("libobjc claim: nil and 100 balanced +1 returns");
    return 0;
}
