# Private AVFoundation for Codex

This rebuilds [the Finch asset and capture provider](../../finch/media/bottle/avfoundation.nix)
as one ARM64 library. It adds the [browser display implementation](../../firefox/avfoundation.nix),
the browser's restricted authorization category and four classes for the
remaining strong imports. The browser source is taken from its pinned
build artifact. No second AVFoundation image is loaded.

Build in this directory. For the audit use the Codex Framework executable
and the original guest root's AVFoundation executable. LLVM_NM can select
an llvm-nm outside PATH.

```sh
out=$(nix-build --no-out-link)
python3 -B audit.py "$codex" "$root/System/Library/Frameworks/AVFoundation.framework/Versions/A/AVFoundation" "$out"
```

In an isolated guest, put the entire private AVFoundation before any
Firefox compatibility directory. Keep the other private prerequisites
in the search paths, including QuartzCore. Never overwrite a system copy.

```sh
export DYLD_FRAMEWORK_PATH="$prefix/Frameworks${DYLD_FRAMEWORK_PATH:+:$DYLD_FRAMEWORK_PATH}"
"$prefix/bin/probe"
```

* AVSampleBufferDisplayLayer uses the existing immediate decoded-image path.
  Its sampleBufferRenderer accessor shares the same queue. A protected
  presentation request clears the layer and rejects new samples because
  capture protection cannot be enforced. Compressed decoding and timed
  video presentation are unavailable.
* AVCapturePhotoSettings copies the format dictionary. AVCapturePhotoOutput
  offers no codecs and reports a disconnected-device error to a completion
  delegate. Device discovery stays empty and authorization stays restricted.
* AVSampleBufferAudioRenderer preserves requested settings but stays failed
  and never requests media or reports playback. No audio device is opened.
* AVSampleBufferRenderSynchronizer maintains a CoreMedia host-clock timebase
  and a list of audio renderers. Advancing a clock cannot establish playback.

The guest probe checks class presence, restricted capture, photo settings,
unavailable audio and renderer attachment. There is no full AVFoundation
conformance claim or test of visible pixels.
