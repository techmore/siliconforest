// SPDX-License-Identifier: MIT
// Host-only HAL event source. Include the actual adapter in this translation unit.
#include "api.c"
#include <assert.h>
#include <stdio.h>

static AudioObjectPropertyListenerProc saved;
static void *token;
static OSStatus registrationResult;

OSStatus AudioObjectAddPropertyListener(AudioObjectID object, const AudioObjectPropertyAddress *addr,
                                        AudioObjectPropertyListenerProc callback, void *key) {
    assert(object == 1 && addr->mSelector == 99);
    if (registrationResult) return registrationResult;
    saved = callback;
    token = key;
    return noErr;
}
OSStatus AudioObjectRemovePropertyListener(AudioObjectID object, const AudioObjectPropertyAddress *addr,
                                           AudioObjectPropertyListenerProc callback, void *key) {
    assert(object == 1 && addr->mSelector == 99 && saved == callback && token == key);
    return noErr;
}

int main(void) {
    dispatch_queue_t queue = dispatch_queue_create("test", DISPATCH_QUEUE_SERIAL);
    AudioObjectPropertyAddress addr = {99, 1, 0}, other = {99, 1, 8};
    __block unsigned calls = 0;
    Listener observer = Block_copy(^(UInt32 count, const AudioObjectPropertyAddress *change) {
        assert(count == 1 && change->mSelector == 99 && change->mElement == 0);
        ++calls;
    });
    registrationResult = kAudioHardwareUnspecifiedError;
    assert(AudioObjectAddPropertyListenerBlock(1, &addr, queue, observer) == registrationResult);
    assert(!list);
    registrationResult = noErr;
    assert(AudioObjectAddPropertyListenerBlock(1, &addr, queue, observer) == noErr);
    assert(AudioObjectRemovePropertyListenerBlock(1, &other, queue, observer) == kAudioHardwareUnknownPropertyError);
    assert(AudioObjectRemovePropertyListenerBlock(1, &addr, NULL, observer) == kAudioHardwareUnknownPropertyError);
    dispatch_suspend(queue);
    AudioObjectPropertyAddress event = addr;
    assert(saved(1, 1, &event, token) == noErr);
    event.mSelector = 101;
    void *stale = token;
    assert(AudioObjectRemovePropertyListenerBlock(1, &addr, queue, observer) == noErr);
    dispatch_resume(queue);
    dispatch_sync(queue, ^{});
    assert(calls == 1);
    assert(AudioObjectAddPropertyListenerBlock(1, &addr, NULL, observer) == noErr);
    assert(saved(1, 1, &addr, stale) == noErr && calls == 1);
    assert(saved(1, 1, &addr, token) == noErr && calls == 2);
    assert(AudioObjectRemovePropertyListenerBlock(1, &addr, NULL, observer) == noErr);
    assert(!list);
    Block_release(observer);
    dispatch_release(queue);
    puts("CoreAudio listeners: failed registration, queued delivery, removal and stale token passed");
}
