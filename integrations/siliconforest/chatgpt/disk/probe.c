// SPDX-License-Identifier: MIT
#include <DiskArbitration/DiskArbitration.h>
#include <stdio.h>
extern int SFReadOnlyDiskTest(void);
static int count, failed;
static void appeared(DADiskRef disk, void *context) {
    CFDictionaryRef d = DADiskCopyDescription(disk);
    CFStringRef key = d ? CFDictionaryGetValue(d, kDADiskDescriptionMediaBSDNameKey) : NULL;
    char name[1024];
    if (!key || !CFDictionaryGetValue(d, kDADiskDescriptionVolumePathKey) ||
        !CFStringGetCString(key, name, sizeof(name), kCFStringEncodingUTF8)) {
        failed++;
    } else {
        DADiskRef again = DADiskCreateFromBSDName(NULL, context, name);
        if (!again) failed++;
        else { ++count; CFRelease(again); }
    }
    if (d) CFRelease(d);
}
int main(void) {
    int denied = SFReadOnlyDiskTest();
    DASessionRef s = DASessionCreate(NULL);
    if (!s || denied != 3 || !kDADiskDescriptionMatchVolumeMountable) return 1;
    CFRunLoopRef loop = CFRunLoopGetCurrent();
    DARegisterDiskAppearedCallback(s, kDADiskDescriptionMatchVolumeMountable, appeared, s);
    DASessionScheduleWithRunLoop(s, loop, kCFRunLoopDefaultMode);
    CFRunLoopRunInMode(kCFRunLoopDefaultMode, 1.2, false);
    DASessionUnscheduleFromRunLoop(s, loop, kCFRunLoopDefaultMode);
    CFRelease(s);
    printf("DiskArbitration mounted=%d errors=%d refused=%d\n", count, failed, denied);
    return failed ? 1 : count ? 0 : 77;
}
