/* SPDX-License-Identifier: MIT */
#import <Foundation/Foundation.h>
@interface NSLayoutManager : NSObject {
@public
    NSRange line; // the visual line every index is on
}
- (void)addTextContainer:container;
@end
