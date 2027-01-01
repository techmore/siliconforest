#import "StickyWorkArea.h"
#import <AppKit/NSScreen.h>

@implementation StickyWorkArea
+ (NSRect)usableFrameOfScreen:(NSScreen *)screen
{
    return [screen visibleFrame];
}
@end
