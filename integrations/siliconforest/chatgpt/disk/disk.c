// SPDX-License-Identifier: MIT
// One run loop per session. Only mounted BSD devices are visible here.
#include <DiskArbitration/DiskArbitration.h>
#include <CoreFoundation/CFRuntime.h>
#include <sys/mount.h>
#include <stdlib.h>
#include <string.h>

#define KEY(name) const CFStringRef kDADiskDescription##name##Key = CFSTR("DA" #name)
KEY(DeviceModel);
KEY(DeviceRevision);
KEY(DeviceVendor);
KEY(MediaBSDName);
KEY(MediaRemovable);
KEY(MediaSize);
KEY(VolumeName);
KEY(VolumePath);
KEY(VolumeUUID);
KEY(VolumeMountable);

CFDictionaryRef kDADiskDescriptionMatchVolumeMountable;
CFArrayRef kDADiskDescriptionWatchVolumePath;
static CFTypeID sessionType;

static CFMutableDictionaryRef dictionary(CFAllocatorRef allocator) {
    return CFDictionaryCreateMutable(allocator, 0, &kCFTypeDictionaryKeyCallBacks,
                                     &kCFTypeDictionaryValueCallBacks);
}

// Keyed by BSD name. Keep the previous snapshot if enumeration fails or races.
static CFDictionaryRef snapshot(CFAllocatorRef allocator) {
    int cap = getfsstat(NULL, 0, MNT_NOWAIT);
    if (cap < 0 || cap > 16384) return NULL;
    cap += 8;
    struct statfs *fs = calloc(cap, sizeof(*fs));
    if (!fs) return NULL;
    int n = getfsstat(fs, (int)(cap * sizeof(*fs)), MNT_NOWAIT);
    CFMutableDictionaryRef disks = n >= 0 && n < cap ? dictionary(allocator) : NULL;
    for (int i = 0; disks && i < n; ++i) {
        const char *source = fs[i].f_mntfromname, *path = fs[i].f_mntonname;
        if (strncmp(source, "/dev/", 5) || !source[5] || strchr(source + 5, '/') || *path != '/') continue;
        CFStringRef bsd = CFStringCreateWithCString(allocator, source + 5, kCFStringEncodingUTF8);
        CFURLRef url = CFURLCreateFromFileSystemRepresentation(allocator, (const UInt8 *)path, strlen(path), true);
        CFMutableDictionaryRef d = dictionary(allocator);
        if (bsd && url && d) {
            CFDictionarySetValue(d, kDADiskDescriptionMediaBSDNameKey, bsd);
            CFDictionarySetValue(d, kDADiskDescriptionVolumeMountableKey, kCFBooleanTrue);
            CFDictionarySetValue(d, kDADiskDescriptionVolumePathKey, url);
            CFDictionarySetValue(disks, bsd, d);
        }
        if (d) CFRelease(d);
        if (url) CFRelease(url);
        if (bsd) CFRelease(bsd);
    }
    free(fs);
    return disks;
}

DADiskRef DADiskCreateFromBSDName(CFAllocatorRef allocator, DASessionRef session, const char *name) {
    if (!strncmp(name, "/dev/", 5)) name += 5;
    CFStringRef key = CFStringCreateWithCString(allocator, name, kCFStringEncodingUTF8);
    if (!key) return NULL;
    CFDictionaryRef all = snapshot(allocator);
    const void *disk = all ? CFDictionaryGetValue(all, key) : NULL;
    if (disk) CFRetain(disk);
    if (all) CFRelease(all);
    CFRelease(key);
    return (DADiskRef)disk;
}

CFDictionaryRef DADiskCopyDescription(DADiskRef disk) {
    return CFDictionaryCreateCopy(NULL, (CFDictionaryRef)disk);
}

// No physical device identity or parent can be inferred from a mount.
io_service_t DADiskCopyIOMedia(DADiskRef disk) { return MACH_PORT_NULL; }
DADiskRef DADiskCopyWholeDisk(DADiskRef disk) { return NULL; }

DADissenterRef DADissenterCreate(CFAllocatorRef allocator, DAReturn status, CFStringRef string) {
    CFMutableDictionaryRef d = dictionary(allocator);
    CFNumberRef code = CFNumberCreate(allocator, kCFNumberSInt32Type, &status);
    if (!d || !code) abort(); // NULL would grant approval.
    CFDictionarySetValue(d, CFSTR("status"), code);
    if (string) CFDictionarySetValue(d, CFSTR("message"), string);
    CFRelease(code);
    return (DADissenterRef)d;
}
DAReturn DADissenterGetStatus(DADissenterRef d) {
    DAReturn status = kDAReturnError;
    CFNumberGetValue(CFDictionaryGetValue((CFDictionaryRef)d, CFSTR("status")),
                     kCFNumberSInt32Type, &status);
    return status;
}
CFStringRef DADissenterGetStatusString(DADissenterRef d) {
    return CFDictionaryGetValue((CFDictionaryRef)d, CFSTR("message"));
}

static void deny(DADiskRef disk, DADiskClaimCallback callback, void *context) {
    if (!callback) return;
    DADissenterRef d = DADissenterCreate(NULL, kDAReturnUnsupported, CFSTR("Read-only mount inventory"));
    callback(disk, d, context);
    CFRelease(d);
}
void DADiskClaim(DADiskRef disk, DADiskClaimOptions options, DADiskClaimReleaseCallback release,
                 void *releaseContext, DADiskClaimCallback callback, void *context) {
    deny(disk, callback, context);
}
void DADiskUnclaim(DADiskRef disk) { /* This provider never owns a claim. */ }
void DADiskUnmount(DADiskRef disk, DADiskUnmountOptions options, DADiskUnmountCallback callback, void *context) {
    deny(disk, callback, context);
}
void DADiskEject(DADiskRef disk, DADiskEjectOptions options, DADiskEjectCallback callback, void *context) {
    deny(disk, callback, context);
}

struct observer {
    struct observer *next;
    CFDictionaryRef match, previous;
    DADiskAppearedCallback appeared;
    DADiskDisappearedCallback disappeared;
    DADiskDescriptionChangedCallback changed;
    void *context;
};

struct __DASession {
    CFRuntimeBase base;
    CFRunLoopTimerRef timer;
    struct observer *observers;
};

static void finalize(CFTypeRef ref) {
    DASessionRef s = (DASessionRef)ref;
    if (s->timer) {
        CFRunLoopTimerInvalidate(s->timer);
        CFRelease(s->timer);
    }
    while (s->observers) {
        struct observer *o = s->observers;
        s->observers = o->next;
        if (o->match) CFRelease(o->match);
        if (o->previous) CFRelease(o->previous);
        free(o);
    }
}

__attribute__((constructor)) static void initialize(void) {
    static const CFRuntimeClass cls = {.className = "SFMountSession", .finalize = finalize};
    sessionType = _CFRuntimeRegisterClass(&cls);
    CFMutableDictionaryRef match = dictionary(NULL);
    CFDictionarySetValue(match, kDADiskDescriptionVolumeMountableKey, kCFBooleanTrue);
    kDADiskDescriptionMatchVolumeMountable = match;
    const void *key = kDADiskDescriptionVolumePathKey;
    kDADiskDescriptionWatchVolumePath = CFArrayCreate(NULL, &key, 1, &kCFTypeArrayCallBacks);
}

struct predicate { CFDictionaryRef disk; bool matches; };
static void compare(const void *key, const void *value, void *context) {
    struct predicate *p = context;
    const void *actual = CFDictionaryGetValue(p->disk, key);
    if (!actual || !CFEqual(actual, value)) p->matches = false;
}
static bool matches(CFDictionaryRef disk, CFDictionaryRef match) {
    if (!disk) return false;
    struct predicate p = {disk, true};
    if (match) CFDictionaryApplyFunction(match, compare, &p);
    return p.matches;
}

struct diff { struct observer *o; CFDictionaryRef current; CFRunLoopTimerRef timer; };
static void notify(const void *key, const void *value, void *context) {
    struct diff *d = context;
    struct observer *o = d->o;
    if (!CFRunLoopTimerIsValid(d->timer) || !matches(value, o->match)) return;
    DADiskRef disk = (DADiskRef)value;
    if (o->disappeared) {
        if (!matches(CFDictionaryGetValue(d->current, key), o->match))
            o->disappeared(disk, o->context);
    } else {
        const void *old = o->previous ? CFDictionaryGetValue(o->previous, key) : NULL;
        if (!matches(old, o->match)) {
            if (o->appeared) o->appeared(disk, o->context);
        } else if (o->changed && !CFEqual(old, value)) {
            o->changed(disk, kDADiskDescriptionWatchVolumePath, o->context);
        }
    }
}
static void tick(CFRunLoopTimerRef timer, void *context) {
    DASessionRef s = (DASessionRef)CFRetain(context);
    CFDictionaryRef current = snapshot(NULL);
    if (current) {
        for (struct observer *o = s->observers; o && CFRunLoopTimerIsValid(timer); o = o->next) {
            struct diff d = {o, current, timer};
            CFDictionaryRef scan = o->disappeared ? o->previous : current;
            if (scan) CFDictionaryApplyFunction(scan, notify, &d);
            if (o->previous) CFRelease(o->previous);
            o->previous = CFRetain(current);
        }
        CFRelease(current);
    }
    CFRelease(s);
}
DASessionRef DASessionCreate(CFAllocatorRef allocator) {
    if (!sessionType) return NULL;
    DASessionRef s = (DASessionRef)_CFRuntimeCreateInstance(allocator, sessionType,
                      sizeof(*s) - sizeof(CFRuntimeBase), NULL);
    if (s) { s->observers = NULL; s->timer = NULL; }
    return s;
}

void DASessionScheduleWithRunLoop(DASessionRef s, CFRunLoopRef loop, CFStringRef mode) {
    if (s->timer) return;
    CFRunLoopTimerContext ctx = {.info = s};
    s->timer = CFRunLoopTimerCreate(NULL, CFAbsoluteTimeGetCurrent(), 1.0, 0, 0, tick, &ctx);
    if (s->timer) CFRunLoopAddTimer(loop, s->timer, mode);
}
void DASessionUnscheduleFromRunLoop(DASessionRef s, CFRunLoopRef loop, CFStringRef mode) {
    if (s->timer && CFRunLoopContainsTimer(loop, s->timer, mode)) {
        CFRunLoopTimerInvalidate(s->timer);
        CFRelease(s->timer);
        s->timer = NULL;
    }
}

static void observe(DASessionRef s, CFDictionaryRef match, void *context,
                    DADiskAppearedCallback appeared, DADiskDisappearedCallback disappeared,
                    DADiskDescriptionChangedCallback changed) {
    struct observer *o = calloc(1, sizeof(*o));
    if (!o) return;
    if (match) o->match = CFRetain(match);
    o->context = context;
    o->appeared = appeared;
    o->disappeared = disappeared;
    o->changed = changed;
    o->next = s->observers;
    s->observers = o;
}
void DARegisterDiskAppearedCallback(DASessionRef s, CFDictionaryRef m, DADiskAppearedCallback cb, void *c) {
    observe(s, m, c, cb, NULL, NULL);
}
void DARegisterDiskDisappearedCallback(DASessionRef s, CFDictionaryRef m, DADiskDisappearedCallback cb, void *c) {
    observe(s, m, c, NULL, cb, NULL);
}
void DARegisterDiskDescriptionChangedCallback(DASessionRef s, CFDictionaryRef m, CFArrayRef watch,
                                             DADiskDescriptionChangedCallback cb, void *c) {
    if (!watch || CFArrayContainsValue(watch, CFRangeMake(0, CFArrayGetCount(watch)), kDADiskDescriptionVolumePathKey))
        observe(s, m, c, NULL, NULL, cb);
}

// Exercise refusal paths privately, without passing any device to an OS framework.
static void refused(DADiskRef disk, DADissenterRef d, void *context) {
    if (d && DADissenterGetStatus(d) == kDAReturnUnsupported && DADissenterGetStatusString(d))
        ++*(int *)context;
}
int SFReadOnlyDiskTest(void) {
    int count = 0;
    DADiskRef token = (DADiskRef)dictionary(NULL);
    if (!token) return 0;
    DADiskClaim(token, 0, NULL, NULL, refused, &count);
    DADiskEject(token, 0, refused, &count);
    DADiskUnmount(token, 0, refused, &count);
    CFRelease(token);
    return count;
}
