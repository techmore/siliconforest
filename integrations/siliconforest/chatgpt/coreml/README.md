# Private CoreML compatibility check

Build from this directory with `nix-build --no-out-link`. Keep the output
in its own prefix. In a disposable SiliconForest guest, use the prefix
only for the process being tested.

```sh
ml=/private/tmp/chatgpt-coreml
DYLD_FRAMEWORK_PATH="$ml/Frameworks" "$ml/bin/probe"
```

Codex Framework 159.0.8154.113 imports MLModel, MLModelConfiguration,
MLFeatureValue, MLMultiArray and MLPredictionOptions strongly. All five
are provided here. MLComputePlan and the three compute-device classes
are weak imports and intentionally absent. There are no available devices.

Configuration and output backings retain the caller's preferences.
Multi-arrays have contiguous row-major storage, element strides and byte
callbacks. Supported formats are Float16, Float32, Double, Int32 and Int8.
The fixture limits rank to 64 and storage to 256 MiB per array. Empty
dimensions and unsupported types fail. Pixel-buffer-backed initialization
returns nil because this framework cannot alias CoreVideo storage.
Feature values support strings, integers, doubles and multi-arrays.

There is no inference engine. Model compilation and loading return errors,
including asynchronous completion callbacks on a global dispatch queue.
Predictions fail explicitly. The provider never opens model URLs.
The probe checks a retained multi-array round trip, invalid dimensions,
option storage, unavailable inference, synchronous loading failure and
both asynchronous failures. Building a probe does not demonstrate guest
execution or an application launch.
