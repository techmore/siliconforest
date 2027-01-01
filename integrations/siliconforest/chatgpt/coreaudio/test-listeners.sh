#!/bin/sh
# SPDX-License-Identifier: MIT
# Linux host test. Use Swift's Linux libdispatch with the guest's public HAL declarations.
set -eu
cd "$(dirname "$0")"
: "${SWIFT_LIB:?path to Swift toolchain lib/swift}"
: "${HAL_HEADERS:?path to the guest CoreAudio.framework/Headers directory}"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/CoreAudio"
cat "$HAL_HEADERS/AudioHardware.h" > "$tmp/CoreAudio/AudioHardware.h"
# Pull only the address struct, callback signature and status constants. Avoid
# Darwin's unrelated PCM types and CoreFoundation in the Linux host exercise.
sed -i '/#include <CoreAudio\/CoreAudioTypes.h>/d; /kAudioDeviceUnsupportedFormatError/,$d' "$tmp/CoreAudio/AudioHardware.h"
cat > "$tmp/CoreAudio/CoreAudioTypes.h" <<'HDR'
#include <stdint.h>
typedef uint32_t UInt32;
typedef int32_t OSStatus;
typedef const void *CFDictionaryRef;
enum { noErr = 0 };
HDR
sed -i '1i#include <CoreAudio/CoreAudioTypes.h>' "$tmp/CoreAudio/AudioHardware.h"
cat >> "$tmp/CoreAudio/AudioHardware.h" <<'HDR'
};
OSStatus AudioObjectAddPropertyListener(AudioObjectID, const AudioObjectPropertyAddress *,
                                        AudioObjectPropertyListenerProc, void *);
OSStatus AudioObjectRemovePropertyListener(AudioObjectID, const AudioObjectPropertyAddress *,
                                           AudioObjectPropertyListenerProc, void *);
#endif
HDR
"${CC:-clang}" -Wall -Wextra -Werror -fblocks -I"$tmp" -I"$SWIFT_LIB" -I"$SWIFT_LIB/Block" \
  test-listeners.c -L"$SWIFT_LIB/linux" -Wl,-rpath,"$SWIFT_LIB/linux" \
  -ldispatch -lBlocksRuntime -lpthread -o "$tmp/test"
"$tmp/test"
