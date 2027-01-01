// SPDX-License-Identifier: MIT
// Private Network.framework subset for DNS-SD, not a TCP or TLS implementation.
#import <Foundation/NSObject.h>
#include <dispatch/dispatch.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <Block.h>

// Public dns_sd.h ABI. SiliconForest exports these from libSystem.
typedef struct _DNSServiceRef_t *DNSServiceRef;
typedef void (*Reply)(DNSServiceRef, uint32_t, uint32_t, int32_t, const char *,
                      const char *, const char *, void *);
extern int32_t DNSServiceBrowse(DNSServiceRef *, uint32_t, uint32_t, const char *,
                                const char *, Reply, void *);
extern int32_t DNSServiceSetDispatchQueue(DNSServiceRef, dispatch_queue_t);
extern void DNSServiceRefDeallocate(DNSServiceRef);

typedef void (^Config)(id);
typedef void (^State)(int,id);
typedef void (^Changed)(id,id,bool);
const Config _nw_parameters_configure_protocol_default_configuration = ^(id unused){};
const Config _nw_parameters_configure_protocol_disable = ^(id unused){ (void)unused; };

@interface SFDiscoveryValue : NSObject {
@public
    char *name, *domain;
    int code;
    uint32_t index;
    bool tls;
}
@end
@implementation SFDiscoveryValue
- (void)dealloc { free(name); free(domain); [super dealloc]; }
@end

id nw_parameters_create_secure_tcp(Config tls, Config tcp) {
    if (tcp != _nw_parameters_configure_protocol_default_configuration ||
        (tls != _nw_parameters_configure_protocol_default_configuration &&
         tls != _nw_parameters_configure_protocol_disable)) return nil;
    SFDiscoveryValue *p = [SFDiscoveryValue new];
    p->tls = tls != _nw_parameters_configure_protocol_disable;
    return p;
}
id nw_browse_descriptor_create_bonjour_service(const char *type, const char *domain) {
    if (!type || !*type) return nil;
    SFDiscoveryValue *d = [SFDiscoveryValue new];
    d->name = strdup(type);
    if (domain) d->domain = strdup(domain);
    if (!d->name || (domain && !d->domain)) { [d release]; return nil; }
    return d;
}
id nw_browse_result_copy_endpoint(id result) { return [result retain]; }
const char *nw_endpoint_get_bonjour_service_name(SFDiscoveryValue *v) {
    return v ? v->name : NULL;
}
int nw_error_get_error_code(SFDiscoveryValue *v) { return v ? v->code : 0; }
uint64_t nw_browse_result_get_changes(SFDiscoveryValue *a, SFDiscoveryValue *b) {
    if (!a) return b ? 2 : 0;
    if (!b) return 4;
    if (!a->name || !b->name || strcmp(a->name,b->name)) return 0;
    if (a->domain && b->domain && strcmp(a->domain,b->domain)) return 0;
    return a->index == b->index ? 1 : 24;
}

@interface SFServiceBrowser : NSObject {
@public
    SFDiscoveryValue *descriptor;
    dispatch_queue_t queue;
    State state;
    Changed change;
    DNSServiceRef service;
    bool started, stopped;
}
@end
@implementation SFServiceBrowser
- (void)dealloc {
    if (service) DNSServiceRefDeallocate(service);
    if (state) Block_release(state);
    if (change) Block_release(change);
    if (queue) dispatch_release(queue);
    [descriptor release];
    [super dealloc];
}
@end

id nw_browser_create(SFDiscoveryValue *desc, id params) {
    if (!desc || !desc->name) return nil;
    SFServiceBrowser *b = [SFServiceBrowser new];
    b->descriptor = [desc retain];
    b->queue = dispatch_queue_create("sf.bonjour", DISPATCH_QUEUE_SERIAL);
    return b;
}
void nw_browser_set_queue(SFServiceBrowser *b, dispatch_queue_t target) {
    if (b && !b->started && target) dispatch_set_target_queue(b->queue,target);
}
void nw_browser_set_state_changed_handler(SFServiceBrowser *b, State handler) {
    if (!b || b->started) return;
    if (b->state) Block_release(b->state);
    b->state = handler ? Block_copy(handler) : NULL;
}
void nw_browser_set_browse_results_changed_handler(SFServiceBrowser *b, Changed handler) {
    if (!b || b->started) return;
    if (b->change) Block_release(b->change);
    b->change = handler ? Block_copy(handler) : NULL;
}
static void finish(SFServiceBrowser *b, int code) {
    if (b->stopped) return;
    b->stopped = true;
    if (b->service) { DNSServiceRefDeallocate(b->service); b->service = NULL; }
    SFDiscoveryValue *error = nil;
    if (code) { error = [SFDiscoveryValue new]; error->code = code; }
    if (b->state) { b->state(code ? 2 : 3, error); Block_release(b->state); b->state = NULL; }
    if (b->change) { Block_release(b->change); b->change = NULL; }
    [error release];
    if (b->started) [b release];
}
static void reply(DNSServiceRef ref, uint32_t flags, uint32_t index, int32_t error,
                  const char *name, const char *type, const char *domain, void *context) {
    SFServiceBrowser *b = context;
    if (error) { finish(b,error); return; }
    if (!b->change || b->stopped) return;
    SFDiscoveryValue *v = nw_browse_descriptor_create_bonjour_service(name, domain);
    if (!v) return;
    v->index = index;
    bool add = (flags & 2) != 0;
    b->change(add ? nil : v, add ? v : nil, !(flags & 1));
    [v release];
}
void nw_browser_start(SFServiceBrowser *b) {
    if (!b || b->started || b->stopped) return;
    b->started = true;
    [b retain]; // Own the raw context until DNS-SD is detached.
    dispatch_async(b->queue, ^{
        if (b->stopped) return;
        int err = DNSServiceBrowse(&b->service,0,0,b->descriptor->name,
                                   b->descriptor->domain,reply,b);
        if (!err) err = DNSServiceSetDispatchQueue(b->service,b->queue);
        if (err) finish(b,err);
        else if (b->state) b->state(1,nil);
    });
}
void nw_browser_cancel(SFServiceBrowser *b) {
    if (b) dispatch_async(b->queue, ^{ finish(b,0); });
}
