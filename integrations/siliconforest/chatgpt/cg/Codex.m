// SPDX-License-Identifier: MIT
#import "extra.h"
#import <Onyx2D/O2PDFDictionary.h>
#import <Onyx2D/O2PDFPage.h>
#include <math.h>

CFStringRef CGColorSpaceCopyName(CGColorSpaceRef space) {
    CFStringRef name = CGColorSpaceGetName(space);
    return name ? CFRetain(name) : NULL;
}

CGColorRef CGColorCreateCopyByMatchingToColorSpace(CGColorSpaceRef dst, CGColorRenderingIntent intent,
                                                   CGColorRef color, CFDictionaryRef options) {
    if (!dst || !color || (options && CFDictionaryGetCount(options))) return NULL;
    CGColorSpaceRef src = CGColorGetColorSpace(color);
    if (src == dst) return CGColorCreateCopy(color);
    CFStringRef from = CGColorSpaceGetName(src), to = CGColorSpaceGetName(dst);
    if (!from || !to) return NULL;
    const CGFloat *c = CGColorGetComponents(color);
    if (!c) return NULL;
    if (CFEqual(from, to)) return CGColorCreate(dst, c);
    bool linearize = CFEqual(from, kCGColorSpaceSRGB) && CFEqual(to, kCGColorSpaceLinearSRGB);
    bool encode = CFEqual(from, kCGColorSpaceLinearSRGB) && CFEqual(to, kCGColorSpaceSRGB);
    if ((!linearize && !encode) || CGColorGetNumberOfComponents(color) != 4) return NULL;
    CGFloat out[4] = {0, 0, 0, c[3]};
    for (unsigned i = 0; i < 3; ++i) {
        double v = c[i];
        if (!(v >= 0 && v <= 1)) return NULL;
        out[i] = linearize ? (v <= 0.04045 ? v/12.92 : pow((v+0.055)/1.055, 2.4))
                           : (v <= 0.0031308 ? v*12.92 : 1.055*pow(v, 1.0/2.4)-0.055);
    }
    return CGColorCreate(dst, out);
}

void CGContextShowGlyphsAtPositions(CGContextRef c, const CGGlyph *glyphs, const CGPoint *p, size_t n) {
    if (!c || !glyphs || !p || !n) return;
    CGAffineTransform saved = CGContextGetTextMatrix(c);
    for (size_t i = 0; i < n; ++i)
        CGContextShowGlyphsAtPoint(c, p[i].x, p[i].y, glyphs+i, 1);
    CGContextSetTextMatrix(c, saved);
}

int CGPDFPageGetRotationAngle(CGPDFPageRef page) {
    O2PDFDictionary *node = [(O2PDFPage *)page dictionary];
    // /Rotate is inherited. Bound traversal for malformed parent cycles.
    for (unsigned depth = 0; node && depth < 128; ++depth) {
        O2PDFInteger angle;
        if ([node getIntegerForKey:"Rotate" value:&angle])
            return angle % 90 ? 0 : (int)((angle % 360 + 360) % 360);
        if (![node getDictionaryForKey:"Parent" value:&node]) break;
    }
    return 0;
}

CGPathRef CGPathCreateWithRect(CGRect rect, const CGAffineTransform *t) {
    CGMutablePathRef path = CGPathCreateMutable();
    if (!path) return NULL;
    CGPathAddRect(path, t, rect);
    CGPathRef copy = CGPathCreateCopy(path);
    CGPathRelease(path);
    return copy;
}

CGPathRef CGPathCreateWithRoundedRect(CGRect r, CGFloat rx, CGFloat ry, const CGAffineTransform *t) {
    if (!isfinite(rx) || !isfinite(ry) || rx < 0 || ry < 0) return NULL;
    if (!rx || !ry) return CGPathCreateWithRect(r, t);
    CGFloat x = CGRectGetMinX(r), y = CGRectGetMinY(r), X = CGRectGetMaxX(r), Y = CGRectGetMaxY(r);
    rx = fmin(rx, (X-x)/2);
    ry = fmin(ry, (Y-y)/2);
    const CGFloat k = 0.5522847498307936; // cubic quarter ellipse
    CGFloat a = rx*(1-k), b = ry*(1-k);
    CGMutablePathRef p = CGPathCreateMutable();
    if (!p) return NULL;
    CGPathMoveToPoint(p,t,x+rx,y);
    CGPathAddLineToPoint(p,t,X-rx,y);
    CGPathAddCurveToPoint(p,t,X-a,y,X,y+b,X,y+ry);
    CGPathAddLineToPoint(p,t,X,Y-ry);
    CGPathAddCurveToPoint(p,t,X,Y-b,X-a,Y,X-rx,Y);
    CGPathAddLineToPoint(p,t,x+rx,Y);
    CGPathAddCurveToPoint(p,t,x+a,Y,x,Y-b,x,Y-ry);
    CGPathAddLineToPoint(p,t,x,y+ry);
    CGPathAddCurveToPoint(p,t,x,y+b,x+a,y,x+rx,y);
    CGPathCloseSubpath(p);
    CGPathRef copy = CGPathCreateCopy(p);
    CGPathRelease(p);
    return copy;
}

// The only region consumer here is the unsupported capture-exclusion call.
// Store the supplied rect by value in a CF-owned object.
CFTypeRef CGRegionCreateWithRect(CGRect r) {
    return CFDataCreate(NULL, (const UInt8 *)&r, sizeof(r));
}

// Onyx2D has grey antialiasing and no LCD subpixel path. The compositor
// supplies no forced monochrome setting or Apple loginwindow/CGS session.
bool CGDisplayUsesForceToGray(void) { return false; }
bool CGFontRenderingGetFontSmoothingDisabled(void) { return true; }
CFDictionaryRef CGSessionCopyCurrentDictionary(void) { return NULL; }
CGEventRef CGEventCreateNextEvent(uint32_t cid) { return NULL; }
CGError CGSGetEventPort(uint32_t cid, mach_port_t *port) {
    if (!port) return kCGErrorIllegalArgument;
    *port = MACH_PORT_NULL;
    return kCGErrorInvalidConnection;
}
CGError CGSSetWindowAlpha(uint32_t cid, NSInteger wid, float alpha) { return kCGErrorNotImplemented; }
CGError CGSSetWindowCaptureExcludeShape(uint32_t cid, NSInteger wid, CFTypeRef region) { return kCGErrorNotImplemented; }
CGError CGSSetWindowWarp(uint32_t cid, NSInteger wid, int w, int h, const void *mesh) { return kCGErrorNotImplemented; }
