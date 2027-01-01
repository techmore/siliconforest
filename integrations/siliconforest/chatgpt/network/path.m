// SPDX-License-Identifier: MIT
// Process-private Network.framework subset. A satisfied path means at least
// one running, non-loopback interface has a usable unicast address. This
// local observation cannot establish Internet or endpoint reachability.
#import <Foundation/Foundation.h>
#include <Block.h>
#include <dispatch/dispatch.h>
#include <sys/socket.h>
#include <sys/ioctl.h>
#include <sys/sockio.h>
#include <net/if.h>
#include <netinet/in.h>
#include <ifaddrs.h>
#include <stdbool.h>
#include <string.h>
#include <unistd.h>

#define PATH_API __attribute__((visibility("default")))
enum { SFInvalid, SFSatisfied, SFUnsatisfied };
enum { SFOther, SFWifi, SFCellular, SFWired, SFLoopback };
typedef void (^SFPathHandler)(id);
typedef bool (^SFInterfaceVisitor)(id);

@interface SFPathInterface : NSObject {
@public
    int type;
}
@end
@implementation SFPathInterface
@end

@interface SFNetworkPath : NSObject {
@public
    int status;
    NSArray *interfaces;
    NSDictionary *signature;
}
@end
@implementation SFNetworkPath
- (void)dealloc {
    [interfaces release];
    [signature release];
    [super dealloc];
}
@end

static int interfaceType(int fd, const char *name) {
    struct ifreq req = {0};
    if (fd < 0 || strlen(name) >= sizeof(req.ifr_name)) return SFOther;
    strcpy(req.ifr_name, name);
    if (ioctl(fd, SIOCGIFFUNCTIONALTYPE, &req) < 0) return SFOther;
    switch (req.ifr_ifru.ifru_functional_type) {
    case IFRTYPE_FUNCTIONAL_WIFI_INFRA:
    case IFRTYPE_FUNCTIONAL_WIFI_AWDL: return SFWifi;
    case IFRTYPE_FUNCTIONAL_CELLULAR: return SFCellular;
    case IFRTYPE_FUNCTIONAL_WIRED: return SFWired;
    case IFRTYPE_FUNCTIONAL_LOOPBACK: return SFLoopback;
    default: return SFOther;
    }
}

static bool usable(const struct ifaddrs *a) {
    if (!a->ifa_addr || !a->ifa_name ||
        (a->ifa_flags & (IFF_UP | IFF_RUNNING | IFF_LOOPBACK)) != (IFF_UP | IFF_RUNNING))
        return false;
    if (a->ifa_addr->sa_family == AF_INET) {
        uint32_t ip = ntohl(((const struct sockaddr_in *)a->ifa_addr)->sin_addr.s_addr);
        return ip && ip >> 24 != 127 && ip >> 16 != 0xa9fe && ip >> 28 < 14;
    }
    if (a->ifa_addr->sa_family != AF_INET6) return false;
    const struct in6_addr *ip = &((const struct sockaddr_in6 *)a->ifa_addr)->sin6_addr;
    return !IN6_IS_ADDR_UNSPECIFIED(ip) && !IN6_IS_ADDR_LOOPBACK(ip) &&
           !IN6_IS_ADDR_MULTICAST(ip) && !IN6_IS_ADDR_LINKLOCAL(ip);
}

static SFNetworkPath *snapshot(void) {
    SFNetworkPath *path = [[SFNetworkPath alloc] init];
    struct ifaddrs *list = NULL;
    if (getifaddrs(&list) != 0) return path;
    NSMutableDictionary *state = [NSMutableDictionary dictionary];
    NSMutableArray *available = [NSMutableArray array];
    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    for (struct ifaddrs *a = list; a; a = a->ifa_next) {
        if (!usable(a)) continue;
        NSString *name = [NSString stringWithUTF8String:a->ifa_name];
        if (!name) continue;
        NSMutableSet *addresses = [state objectForKey:name];
        if (!addresses) {
            SFPathInterface *interface = [[SFPathInterface alloc] init];
            interface->type = interfaceType(fd, a->ifa_name);
            [available addObject:interface];
            addresses = [NSMutableSet setWithObject:[NSNumber numberWithInt:interface->type]];
            [interface release];
            [state setObject:addresses forKey:name];
        }
        [addresses addObject:[NSData dataWithBytes:a->ifa_addr length:a->ifa_addr->sa_len]];
    }
    if (fd >= 0) close(fd);
    freeifaddrs(list);
    path->status = [available count] ? SFSatisfied : SFUnsatisfied;
    path->interfaces = [available copy];
    path->signature = [state copy];
    return path;
}

PATH_API int nw_path_get_status(SFNetworkPath *path) {
    return path ? path->status : SFInvalid;
}
PATH_API int nw_interface_get_type(SFPathInterface *interface) {
    return interface ? interface->type : SFOther;
}
PATH_API void nw_path_enumerate_interfaces(SFNetworkPath *path, SFInterfaceVisitor visit) {
    if (!path || !visit) return;
    for (SFPathInterface *interface in path->interfaces)
        if (!visit(interface)) break;
}

// Timer events are serialized by the dispatch source. Capture the observation
// state separately so releasing a monitor can cancel and free its own timer.
@interface SFPathObservation : NSObject {
@public
    SFNetworkPath *previous;
    SFPathHandler update;
}
- (void)poll;
@end
@implementation SFPathObservation
- (void)poll {
    @autoreleasepool {
        SFNetworkPath *next = snapshot();
        if (previous && previous->status == next->status &&
            (next->signature == previous->signature ||
             [previous->signature isEqualToDictionary:next->signature])) {
            [next release];
            return;
        }
        [previous release];
        previous = next;
        update(next);
    }
}
- (void)dealloc {
    [previous release];
    if (update) Block_release(update);
    [super dealloc];
}
@end

@interface SFPathMonitor : NSObject {
@public
    dispatch_queue_t queue;
    dispatch_source_t timer;
    SFPathObservation *observation;
    BOOL cancelled;
}
@end

PATH_API void nw_path_monitor_cancel(SFPathMonitor *m) {
    if (!m) return;
    @synchronized (m) {
        if (m->cancelled) return;
        m->cancelled = YES;
        if (m->timer) {
            dispatch_source_cancel(m->timer);
            dispatch_release(m->timer);
            m->timer = NULL;
        }
        if (m->queue) dispatch_release(m->queue);
        m->queue = NULL;
        [m->observation release];
        m->observation = nil;
    }
}
@implementation SFPathMonitor
- (void)dealloc {
    nw_path_monitor_cancel(self);
    [super dealloc];
}
@end

PATH_API SFPathMonitor *nw_path_monitor_create(void) {
    SFPathMonitor *m = [[SFPathMonitor alloc] init];
    m->observation = [[SFPathObservation alloc] init];
    return m;
}
PATH_API void nw_path_monitor_set_queue(SFPathMonitor *m, dispatch_queue_t q) {
    if (!m || !q) return;
    @synchronized (m) {
        if (m->cancelled || m->timer) return;
        dispatch_retain(q);
        if (m->queue) dispatch_release(m->queue);
        m->queue = q;
    }
}
PATH_API void nw_path_monitor_set_update_handler(SFPathMonitor *m, SFPathHandler handler) {
    if (!m) return;
    @synchronized (m) {
        if (m->cancelled || m->timer) return;
        SFPathHandler copy = handler ? Block_copy(handler) : NULL;
        if (m->observation->update) Block_release(m->observation->update);
        m->observation->update = copy;
    }
}
PATH_API void nw_path_monitor_start(SFPathMonitor *m) {
    if (!m) return;
    @synchronized (m) {
        if (m->cancelled || m->timer || !m->queue || !m->observation->update) return;
        SFPathObservation *state = m->observation;
        m->timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, m->queue);
        if (!m->timer) return;
        dispatch_source_set_event_handler(m->timer, ^{ [state poll]; });
        dispatch_source_set_timer(m->timer, DISPATCH_TIME_NOW, NSEC_PER_SEC, NSEC_PER_SEC / 10);
        dispatch_resume(m->timer);
    }
}
