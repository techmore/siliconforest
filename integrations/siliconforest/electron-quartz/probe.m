// SPDX-License-Identifier: MIT
#import <AppKit/NSPanel.h>
#import <Foundation/Foundation.h>
#include <dlfcn.h>

@interface QLPreviewPanel : NSPanel
+ (BOOL)sharedPreviewPanelExists;
+ (instancetype)sharedPreviewPanel;
@end

int main(void) {
    @autoreleasepool {
        void *umbrella = dlopen("/System/Library/Frameworks/Quartz.framework/Versions/A/Quartz", RTLD_NOW);
        if (!umbrella) return 6;
        if (dlsym(umbrella, "OBJC_CLASS_$_QLPreviewPanel") != (void *)[QLPreviewPanel class]) return 7;
        if ([QLPreviewPanel superclass] != [NSPanel class]) return 1;
        if ([QLPreviewPanel sharedPreviewPanelExists]) return 2;
        if ([QLPreviewPanel sharedPreviewPanel] != nil) return 3;
        if ([QLPreviewPanel sharedPreviewPanelExists]) return 4;
        if ([QLPreviewPanel alloc] != nil) return 5;
    }
    return 0;
}
