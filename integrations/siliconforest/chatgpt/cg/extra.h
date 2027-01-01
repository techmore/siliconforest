// SPDX-License-Identifier: MIT
#import <CoreGraphics/CGContext.h>
#import <CoreGraphics/CGPDFPage.h>
#import <CoreGraphics/CGError.h>
#import <CoreGraphics/CGEvent.h>
#include <mach/mach.h>
CFStringRef CGColorSpaceCopyName(CGColorSpaceRef);
CGColorRef CGColorCreateCopyByMatchingToColorSpace(CGColorSpaceRef, CGColorRenderingIntent, CGColorRef, CFDictionaryRef);
void CGContextShowGlyphsAtPositions(CGContextRef, const CGGlyph *, const CGPoint *, size_t);
int CGPDFPageGetRotationAngle(CGPDFPageRef);
CGPathRef CGPathCreateWithRect(CGRect, const CGAffineTransform *);
CGPathRef CGPathCreateWithRoundedRect(CGRect, CGFloat, CGFloat, const CGAffineTransform *);
CFTypeRef CGRegionCreateWithRect(CGRect);
bool CGDisplayUsesForceToGray(void);
bool CGFontRenderingGetFontSmoothingDisabled(void);
CFDictionaryRef CGSessionCopyCurrentDictionary(void);
CGEventRef CGEventCreateNextEvent(uint32_t);
CGError CGSGetEventPort(uint32_t, mach_port_t *);
CGError CGSSetWindowAlpha(uint32_t, NSInteger, float);
CGError CGSSetWindowCaptureExcludeShape(uint32_t, NSInteger, CFTypeRef);
CGError CGSSetWindowWarp(uint32_t, NSInteger, int, int, const void *);
