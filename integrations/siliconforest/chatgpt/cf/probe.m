// SPDX-License-Identifier: MIT
#import <CoreFoundation/CoreFoundation.h>
#import <Foundation/Foundation.h>
#include <stdio.h>
extern NSString *const NSURLContentTypeKey, *const NSURLFileSizeKey, *const NSURLHasHiddenExtensionKey;
extern NSString *const NSURLIsExcludedFromBackupKey, *const NSURLQuarantinePropertiesKey;

int main(void) {
    NSAutoreleasePool *pool = [NSAutoreleasePool new];
    if (!CFEqual((CFStringRef)NSURLQuarantinePropertiesKey, kCFURLQuarantinePropertiesKey)) return 1;
    if (!CFEqual((CFStringRef)NSURLFileSizeKey, kCFURLFileSizeKey)) return 2;
    if (!CFEqual((CFStringRef)NSURLHasHiddenExtensionKey, kCFURLHasHiddenExtensionKey)) return 3;
    if (!CFEqual((CFStringRef)NSURLIsExcludedFromBackupKey, kCFURLIsExcludedFromBackupKey)) return 4;
    if (![NSURLContentTypeKey isEqualToString:@"NSURLContentTypeKey"]) return 5;
    CFLocaleRef locale = CFLocaleCreate(NULL, CFSTR("en_US"));
    if (!locale || CFStringIsHyphenationAvailableForLocale(locale) ||
        CFStringGetHyphenationLocationBeforeIndex(CFSTR("binding"), 6, CFRangeMake(0,7),
                                                  0, locale, NULL) != kCFNotFound) return 6;
    CFRelease(locale);
    puts("CoreFoundation five URL keys matched, hyphenation unavailable");
    [pool drain];
    return 0;
}
