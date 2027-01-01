// SPDX-License-Identifier: MIT
#import <Foundation/NSObject.h>
#include <stdio.h>
#include <dispatch/dispatch.h>
#include <stdint.h>
#include <string.h>
typedef void (^Config)(id);
extern const Config _nw_parameters_configure_protocol_default_configuration;
extern const Config _nw_parameters_configure_protocol_disable;
extern id nw_parameters_create_secure_tcp(Config,Config);
extern id nw_browse_descriptor_create_bonjour_service(const char *, const char *);
extern id nw_browser_create(id,id);
extern void nw_browser_set_queue(id,dispatch_queue_t);
extern void nw_browser_set_state_changed_handler(id,void (^)(int,id));
extern void nw_browser_start(id);
extern void nw_browser_cancel(id);
extern int nw_error_get_error_code(id);
extern uint64_t nw_browse_result_get_changes(id,id);
extern id nw_browse_result_copy_endpoint(id);
extern const char *nw_endpoint_get_bonjour_service_name(id);
typedef struct { uint32_t selector, scope, element; } Address;
extern int32_t CMIOObjectGetPropertyData(uint32_t, const Address *,uint32_t,
                                         const void *,uint32_t,uint32_t *,void *);
int main(void) {
    Address address = {'dev#','glob',0};
    uint32_t used = 99, untouched = 42;
    if (CMIOObjectGetPropertyData(1,&address,0,NULL,4,&used,&untouched) ||
        used || untouched != 42) return 3;
    if (CMIOObjectGetPropertyData(2,&address,0,NULL,0,&used,NULL) != '!obj') return 4;
    address.selector = 0;
    if (CMIOObjectGetPropertyData(1,&address,0,NULL,0,&used,NULL) != 'who?') return 5;
    __block int outcome = 6;
    id p = nw_parameters_create_secure_tcp(_nw_parameters_configure_protocol_disable,
                                         _nw_parameters_configure_protocol_default_configuration);
    id d = nw_browse_descriptor_create_bonjour_service("_http._tcp","local.");
    id b = nw_browser_create(d,p);
    if (!p || !d || !b || nw_browser_create(nil,p)) return 1;
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    nw_browser_set_queue(b,dispatch_get_global_queue(0,0));
    nw_browser_set_state_changed_handler(b, ^(int state,id error) {
        printf("DNS-SD state=%d error=%d\n",state,nw_error_get_error_code(error));
        if (state == 1) nw_browser_cancel(b);
        if (state == 2 || state == 3) {
            outcome = state == 3 ? 0 : 7;
            dispatch_semaphore_signal(done);
        }
    });
    nw_browser_start(b);
    if (dispatch_semaphore_wait(done,dispatch_time(DISPATCH_TIME_NOW,5*NSEC_PER_SEC))) return 2;
    [b release]; [d release]; [p release];
    dispatch_release(done);
    return outcome;
}
