// SPDX-License-Identifier: MIT
#import "extra.h"
#import <Foundation/NSAutoreleasePool.h>
#include <stdio.h>
#include <math.h>
int main(void) {
    NSAutoreleasePool *pool = [NSAutoreleasePool new];
    CGRect rect = CGRectMake(2,4,20,30);
    CGAffineTransform transform = {1,0,0,1,5,6};
    CGPathRef p = CGPathCreateWithRoundedRect(rect, 3, 4, &transform);
    if (!p) return 1;
    CGRect b = CGPathGetBoundingBox(p);
    if (b.origin.x != 7 || b.origin.y != 10 || b.size.width != 20 || b.size.height != 30) {
        fprintf(stderr, "Rounded bounds %g %g %g %g\n", b.origin.x,b.origin.y,b.size.width,b.size.height);
        return 2;
    }
    CGPathRelease(p);
    CGAffineTransform scale = {2,0,0,3,5,6};
    p = CGPathCreateWithRect(rect, &scale);
    if (!p) return 6;
    b = CGPathGetBoundingBox(p);
    if (b.origin.x != 9 || b.origin.y != 18 || b.size.width != 40 || b.size.height != 90) return 7;
    CGPathRelease(p);
    CGColorSpaceRef s = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGColorSpaceRef l = CGColorSpaceCreateWithName(kCGColorSpaceLinearSRGB);
    CFStringRef name = CGColorSpaceCopyName(l);
    if (!name || !CFEqual(name,kCGColorSpaceLinearSRGB)) return 3;
    CFRelease(name);
    CGColorRef c = CGColorCreate(s, (CGFloat[]){0.5,0.2,0.1,0.75});
    CGColorRef linear = CGColorCreateCopyByMatchingToColorSpace(l,0,c,NULL);
    if (!linear || fabs(CGColorGetComponents(linear)[0]-0.21404114) > 1e-5 ||
        CGColorGetComponents(linear)[3] != 0.75) return 4;
    CGColorRelease(linear); CGColorRelease(c);
    CGColorSpaceRelease(s); CGColorSpaceRelease(l);
    mach_port_t port = 1;
    CFTypeRef region = CGRegionCreateWithRect(rect);
    if (!region || CGSGetEventPort(0,&port) == 0 || port || !CGSSetWindowCaptureExcludeShape(0,1,region)) return 5;
    CFRelease(region);
    puts("CoreGraphics bounds, sRGB, alpha and unavailable CGS checks passed");
    [pool drain];
    return 0;
}
