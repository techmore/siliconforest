// SPDX-License-Identifier: MIT
#include <MediaAccessibility/MediaAccessibility.h>
#include <stdio.h>

static int check(MACaptionAppearanceDomain domain) {
    MACaptionAppearanceBehavior behavior = -1;
    CGFloat fg = MACaptionAppearanceGetForegroundOpacity(domain, &behavior);
    CGFloat bg = MACaptionAppearanceGetBackgroundOpacity(domain, NULL);
    CGFloat window = MACaptionAppearanceGetWindowOpacity(domain, NULL);
    CGFloat size = MACaptionAppearanceGetRelativeCharacterSize(domain, NULL);
    CGFloat radius = MACaptionAppearanceGetWindowRoundedCornerRadius(domain, NULL);
    MACaptionAppearanceTextEdgeStyle edge = MACaptionAppearanceGetTextEdgeStyle(domain, NULL);
    CGColorRef f = MACaptionAppearanceCopyForegroundColor(domain, NULL);
    CGColorRef b = MACaptionAppearanceCopyBackgroundColor(domain, NULL);
    CGColorRef w = MACaptionAppearanceCopyWindowColor(domain, NULL);
    CTFontDescriptorRef font = MACaptionAppearanceCopyFontDescriptorForStyle(domain, NULL, 0);
    int ok = fg >= 0 && fg <= 1 && bg >= 0 && bg <= 1 && window >= 0 && window <= 1 &&
             size > 0 && radius >= 0 && edge >= 0 && f && b && w && font &&
             behavior == kMACaptionAppearanceBehaviorUseContentIfAvailable &&
             kMACaptionAppearanceSettingsChangedNotification &&
             CFStringGetLength(kMACaptionAppearanceSettingsChangedNotification) > 0;
    printf("caption domain=%ld colors=%d font=%d range=%d\n", (long)domain, !!(f && b && w),
           !!font, ok);
    if (f) CGColorRelease(f);
    if (b) CGColorRelease(b);
    if (w) CGColorRelease(w);
    if (font) CFRelease(font);
    return ok;
}

int main(void) {
    return !(check(kMACaptionAppearanceDomainDefault) && check(kMACaptionAppearanceDomainUser));
}
