// SPDX-License-Identifier: MIT
#include "api.h"
#include <Block.h>
#include <pthread.h>
#include <stdlib.h>

OSStatus AudioHardwareCreateAggregateDevice(CFDictionaryRef description, AudioDeviceID *result) {
    if (!result) return kAudioHardwareIllegalOperationError;
    *result = kAudioObjectUnknown;
    return description ? kAudioHardwareUnsupportedOperationError : kAudioHardwareIllegalOperationError;
}

OSStatus AudioHardwareDestroyAggregateDevice(AudioDeviceID device) {
    return device ? kAudioHardwareUnsupportedOperationError : kAudioHardwareBadDeviceError;
}

// Bridge to the existing guest's HAL. Its notify() snapshots callback data
// before releasing the HAL lock. A monotonically increasing key lets a late
// notification miss a removed subscription without dereferencing freed data.
struct Observer {
    uintptr_t key;
    AudioObjectID object;
    AudioObjectPropertyAddress address;
    dispatch_queue_t queue;
    Listener block;
    struct Observer *next;
};
static struct Observer *list;
static uintptr_t lastKey;
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;

static OSStatus changed(AudioObjectID object, UInt32 count,
                        const AudioObjectPropertyAddress *addresses, void *token) {
    if (!count || !addresses) return kAudioHardwareIllegalOperationError;
    Listener block = NULL;
    dispatch_queue_t queue = NULL;
    pthread_mutex_lock(&lock);
    for (struct Observer *o = list; o; o = o->next) {
        if (o->key != (uintptr_t)token || o->object != object) continue;
        block = Block_copy(o->block);
        queue = o->queue;
        if (queue) dispatch_retain(queue);
        break;
    }
    pthread_mutex_unlock(&lock);
    if (!block) return noErr;
    if (queue) {
        // The pinned HAL calls with one address on its stack. Copy values
        // before returning so asynchronous consumers never see that stack.
        for (UInt32 i = 0; i < count; ++i) {
            AudioObjectPropertyAddress value = addresses[i];
            dispatch_async(queue, ^{ block(1, &value); });
        }
        dispatch_release(queue);
    } else {
        block(count, addresses);
    }
    Block_release(block);
    return noErr;
}

OSStatus AudioObjectAddPropertyListenerBlock(AudioObjectID object, const AudioObjectPropertyAddress *addr,
                                            dispatch_queue_t queue, Listener block) {
    if (!block || !addr) return kAudioHardwareIllegalOperationError;
    if (!object) return kAudioHardwareBadObjectError;
    struct Observer *o = calloc(1, sizeof(*o));
    if (!o) return kAudioHardwareUnspecifiedError;
    o->object = object;
    o->address = *addr;
    o->block = Block_copy(block);
    o->queue = queue;
    if (queue) dispatch_retain(queue);
    pthread_mutex_lock(&lock);
    uintptr_t key = lastKey == UINTPTR_MAX ? 0 : ++lastKey;
    o->key = key;
    o->next = list;
    list = o;
    pthread_mutex_unlock(&lock);
    OSStatus err = key ? AudioObjectAddPropertyListener(object, addr, changed, (void *)key)
                       : kAudioHardwareUnspecifiedError;
    if (!err) return noErr;
    pthread_mutex_lock(&lock);
    struct Observer **p = &list;
    while (*p && *p != o) p = &(*p)->next;
    if (*p) *p = o->next;
    pthread_mutex_unlock(&lock);
    if (queue) dispatch_release(queue);
    Block_release(o->block);
    free(o);
    return err;
}

OSStatus AudioObjectRemovePropertyListenerBlock(AudioObjectID object, const AudioObjectPropertyAddress *addr,
                                               dispatch_queue_t queue, Listener block) {
    if (!block || !addr) return kAudioHardwareIllegalOperationError;
    if (!object) return kAudioHardwareBadObjectError;
    pthread_mutex_lock(&lock);
    for (struct Observer **p = &list; *p; p = &(*p)->next) {
        struct Observer *o = *p;
        if (o->object != object || o->queue != queue || o->block != block ||
            o->address.mSelector != addr->mSelector || o->address.mScope != addr->mScope ||
            o->address.mElement != addr->mElement) continue;
        OSStatus err = AudioObjectRemovePropertyListener(object, addr, changed, (void *)o->key);
        if (!err) *p = o->next;
        pthread_mutex_unlock(&lock);
        if (!err) {
            if (queue) dispatch_release(queue);
            Block_release(o->block);
            free(o);
        }
        return err;
    }
    pthread_mutex_unlock(&lock);
    return kAudioHardwareUnknownPropertyError;
}
