// SPDX-License-Identifier: MIT
#include <CoreAudio/AudioHardware.h>
#include <dispatch/dispatch.h>
typedef void (^Listener)(UInt32, const AudioObjectPropertyAddress *);
OSStatus AudioHardwareCreateAggregateDevice(CFDictionaryRef, AudioDeviceID *);
OSStatus AudioHardwareDestroyAggregateDevice(AudioDeviceID);
OSStatus AudioObjectAddPropertyListenerBlock(AudioObjectID, const AudioObjectPropertyAddress *, dispatch_queue_t, Listener);
OSStatus AudioObjectRemovePropertyListenerBlock(AudioObjectID, const AudioObjectPropertyAddress *, dispatch_queue_t, Listener);
