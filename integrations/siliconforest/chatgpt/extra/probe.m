// SPDX-License-Identifier: MIT
#import <AppKit/NSPanel.h>
#include <stdio.h>
@interface SFCertificatePanel : NSPanel
@end
int main(void) {
    SEL sheet = @selector(beginSheetForWindow:modalDelegate:didEndSelector:contextInfo:certificates:showGroup:);
    if (![SFCertificatePanel instancesRespondToSelector:sheet]) return 1;
    puts("SecurityInterface certificate sheet selector available");
    return 0;
}
