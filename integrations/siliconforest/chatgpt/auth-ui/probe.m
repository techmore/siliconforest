// SPDX-License-Identifier: MIT
#import "view.h"
#include <stdio.h>
#include <string.h>

int main(int argc, char **argv) {
    @autoreleasepool {
        if (![LAAuthenticationView isSubclassOfClass:[NSView class]] ||
            ![LAAuthenticationView instancesRespondToSelector:@selector(initWithContext:)] ||
            ![LAAuthenticationView instancesRespondToSelector:@selector(context)]) return 1;
        LAContext *ctx = [[[LAContext alloc] init] autorelease];
        if (!ctx || [ctx biometryType] != LABiometryTypeNone) return 2;
        NSError *error = nil;
        if ([ctx canEvaluatePolicy:LAPolicyDeviceOwnerAuthenticationWithBiometrics error:&error]
            || !error || [error code] != LAErrorBiometryNotAvailable) return 3;
        error = nil;
        if ([ctx canEvaluatePolicy:LAPolicyDeviceOwnerAuthentication error:&error]
            || !error || [error code] != LAErrorNotInteractive) return 4;
        if (argc == 2 && !strcmp(argv[1], "--view")) {
            LAAuthenticationView *view = [[LAAuthenticationView alloc] initWithContext:ctx];
            if (!view || view.context != ctx || [[view subviews] count] != 1) return 5;
            [view release];
        }
        puts("LAAuthenticationView present, local authentication unavailable, no prompt attempted");
    }
    return 0;
}
