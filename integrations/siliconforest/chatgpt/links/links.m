#import "links.h"

// No verified associated-domain registry exists in the guest. Never
// turn a URL scheme registration into authorization to receive a link.
@implementation SFUniversalLink
- (instancetype)initWithWebpageURL:(NSURL *)url {
    (void)url;
    [self release];
    return nil;
}
- (NSURL *)applicationURL { return nil; }
- (NSURL *)webpageURL { return nil; }
@end
