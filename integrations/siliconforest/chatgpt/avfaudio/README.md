# Private AVFAudio and AVFoundation pair

Codex imports the speech classes directly from AVFAudio. The older private
AVFoundation defines them locally and already reexports AVFAudio. Load both
frameworks from this build together so each class has a single implementation.

The build extends Finch's retained HAL engine with its voice discovery and
utterance values. It omits the simulated speech scheduler. The browser's
existing synthesizer reports idle and asynchronously cancels utterances.
There are no voices or audio synthesis. The companion AVFoundation retains
the private capture and display implementation and reexports AVFAudio.

Build and audit on the host with llvm-nm and llvm-objdump on PATH. Use the
original guest root and the Codex Framework Mach-O executable.

```sh
out=$(nix-build --no-out-link)
for fw in AVFAudio AVFoundation; do
    check=audit.py
    if [ "$fw" = AVFoundation ]; then check=../av/audit.py; fi
    python3 -B "$check" "$codex" "$root/System/Library/Frameworks/$fw.framework/Versions/A/$fw" "$out"
done
```

Copy both frameworks and the probe to an isolated guest prefix. Put that
prefix first in the application's existing private framework search path.

```sh
export DYLD_FRAMEWORK_PATH="$prefix/Frameworks${DYLD_FRAMEWORK_PATH:+:$DYLD_FRAMEWORK_PATH}"
"$prefix/bin/probe"
```

The probe checks voice discovery, utterance text, rate and volume clamping,
and the inactive synthesizer. It does not request audio output.
