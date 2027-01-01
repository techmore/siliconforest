# Controller and haptics support in the private desktop prefix

Build with `nix-build --no-out-link` on ARM64 Linux. Transfer the output
into a fresh private guest directory. Do not install system frameworks.
With the prefix set to that directory, run the behavior probe.

```sh
DYLD_FRAMEWORK_PATH="$prefix/Frameworks" "$prefix/bin/test-haptics"
```

The Codex Framework in ChatGPT 26.1218.102019 imports nine CoreHaptics,
nine ForceFeedback and twelve GameController symbols. Comparing
`llvm-nm -m` imports to each built provider's `llvm-nm -gjU` exports
found all 30. The pinned Cocoa CoreHaptics and ForceFeedback implementations
already cover the imports in those frameworks.

* CoreHaptics stores events, parameters and pattern duration. Codex has
  no direct CHHapticEngine import. This prefix supplies no playback engine.
* ForceFeedback rejects device acquisition, effect creation and playback.
* The pinned GameController service returns no controllers and does not
  claim HID devices. The private build adds class identities for the
  [DualShock](https://developer.apple.com/documentation/gamecontroller/gcdualshockgamepad),
  [DualSense](https://developer.apple.com/documentation/gamecontroller/gcdualsensegamepad)
  and [Xbox](https://developer.apple.com/documentation/gamecontroller/gcxboxgamepad)
  profile checks. Allocation returns nil. No controller input or output is emulated.

The probe expects an empty inventory, unavailable profiles, an in-memory
0.75-second pattern and errors when attempting to obtain a feedback device
or start an effect. A successful probe cannot demonstrate hardware support.
