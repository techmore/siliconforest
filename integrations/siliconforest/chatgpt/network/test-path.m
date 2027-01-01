// SPDX-License-Identifier: MIT
// Cross-compile with path.m and the Network recipe's Objective-C and link flags.
#import <Foundation/NSObject.h>
#include <dispatch/dispatch.h>
#include <stdbool.h>
#include <stdio.h>
#include <unistd.h>

extern id nw_path_monitor_create(void);
extern void nw_path_monitor_set_queue(id, dispatch_queue_t);
extern void nw_path_monitor_set_update_handler(id, void (^)(id));
extern void nw_path_monitor_start(id);
extern void nw_path_monitor_cancel(id);
extern void nw_path_enumerate_interfaces(id, bool (^)(id));
extern int nw_interface_get_type(id);
extern int nw_path_get_status(id);

int main(void) {
    @autoreleasepool {
        dispatch_queue_t q = dispatch_queue_create("sf.network.check", DISPATCH_QUEUE_SERIAL);
        dispatch_semaphore_t got = dispatch_semaphore_create(0);
        id monitor = nw_path_monitor_create();
        __block id path = nil;
        __block int updates = 0;
        nw_path_monitor_set_queue(monitor, q);
        nw_path_monitor_set_update_handler(monitor, ^(id current) {
            ++updates;
            if (!path) {
                path = [current retain];
                dispatch_semaphore_signal(got);
            }
        });
        nw_path_monitor_start(monitor);
        nw_path_monitor_start(monitor);
        if (dispatch_semaphore_wait(got, dispatch_time(DISPATCH_TIME_NOW, 5 * NSEC_PER_SEC))) return 1;
        // Stable test guest. Expect the initial callback and no duplicate.
        sleep(2);
        nw_path_monitor_cancel(monitor);
        nw_path_monitor_cancel(monitor);
        [monitor release];
        dispatch_sync(q, ^{});
        __block int count = 0, first = 0;
        nw_path_enumerate_interfaces(path, ^bool(id interface) {
            ++count;
            printf("type=%d\n", nw_interface_get_type(interface));
            return true;
        });
        nw_path_enumerate_interfaces(path, ^bool(id interface) {
            ++first;
            return false;
        });
        int status = nw_path_get_status(path);
        printf("updates=%d status=%d interfaces=%d first=%d\n", updates, status, count, first);
        [path release];
        dispatch_release(got);
        dispatch_release(q);
        return updates == 1 && first == !!count && status == (count ? 1 : 2) ? 0 : 2;
    }
}
