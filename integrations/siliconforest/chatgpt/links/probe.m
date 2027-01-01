#import "links.h"
#import <Foundation/NSAutoreleasePool.h>
#include <stdio.h>
int main(void) {
    NSAutoreleasePool *pool = [NSAutoreleasePool new];
    if (![SFUniversalLink instancesRespondToSelector:@selector(applicationURL)] ||
        ![SFUniversalLink instancesRespondToSelector:@selector(webpageURL)]) return 1;
    NSURL *web = [NSURL URLWithString:@"https://example.invalid/"];
    NSURL *file = [NSURL URLWithString:@"file:///tmp/"];
    if (!web || !file || [[SFUniversalLink alloc] initWithWebpageURL:web] ||
        [[SFUniversalLink alloc] initWithWebpageURL:file]) return 2;
    [pool drain];
    puts("No verified app associations for test URLs");
    return 0;
}
