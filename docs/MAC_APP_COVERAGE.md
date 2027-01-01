# Mac app coverage

`tools/mac_app_coverage.py` compares static import surveys of several Mac apps with one SiliconForest root. It shows which missing libraries and symbols stop more than one app, and fails when a new root loses something an app needs.

This is static analysis. No app was run for it, and "no static blocker" does not mean that an app starts.

## What the preview 12 root shows

- **Brave, Signal, ChatGPT and T3 Code share most of their gaps.** All four carry a Chromium engine. Each needs 12 or 13 libraries the root does not have and 261 to 342 symbols it does not export. Of 374 different blocking symbols, 234 are the same in all four. This is largely one engine counted four times, not four independent results.
- **Claude is unavailable.** The lab has only Linux builds. Nothing here says what the Mac app needs.
- **Firefox is a different case.** Four AVFoundation classes stop it on the plain root. With the private AVFoundation that SiliconForest builds for Firefox, no static blocker is left at startup.
- **Loading the libraries comes first.** dyld loads every strongly linked library before it binds symbols, so an absent library stops an app before any missing symbol does. Ten absent libraries are linked by all four Chromium apps: Quartz, CoreML, CoreMediaIO, DiskArbitration, MediaAccessibility, Network, SecurityInterface, libsandbox, libpmenergy and libpmsample.

### Where to start

1. **`_objc_claimAutoreleasedReturnValue` in libobjc.** It is the first API all four Chromium apps need that no library in the root exports. The [Homebrew scan](../integrations/siliconforest/homebrew/gapscan/wide-after.md) lists it for SDL3 too.
2. **The ten absent libraries above.** Quartz, libpmenergy and libpmsample are linked without any symbol being reported missing at load, so these apps need the library itself before any function in it. The repository rule against success stubs still applies.
3. **CFNetwork and NSUserActivity.** Eleven CFNetwork symbols and one CoreServices symbol are exported by the root's libFoundation, but the apps bind them to CFNetwork and CoreServices. These look like missing re-exports, not missing code. That the existing implementations are good enough has not been checked.
4. **AVFoundation.** `AVSampleBufferDisplayLayer` is the only symbol that blocks all five surveyed apps. Firefox's private copy exports it and the three speech classes. It does not export `AVCapturePhotoOutput`, `AVCapturePhotoSettings`, `AVSampleBufferAudioRenderer` or `AVSampleBufferRenderSynchronizer`, which the Chromium apps also need.
5. **The large shared groups:** accessibility and printing in ApplicationServices, AppKit accessibility names, CUPS, Vision and Security. Each blocks all four Chromium apps, and nearly all of these symbols are the same in each.

## Reading the tables

- **Startup** means the main program, the bundle libraries it links strongly, and the engine it opens with `dlopen` where that is known (Firefox's XUL). Helpers, updaters and plug-ins are counted under "outside startup". A browser needs its helpers to show a page, so clearing startup is not enough.
- **Blocking symbols** are strong imports that dyld binds at load. **Missing at first call** are strong but bound lazily: the app can start and then stop when it calls them.
- **Weak imports** do not stop dyld and are never counted as blockers.
- **First blocking symbol** follows the order of the survey. dyld may name another one. The order of the "no library exports" column is exact only within one library.
- **Shared frameworks** are sorted by how many apps they stop, then by demand: each blocking symbol counts once for every app that needs it. A `0` means that the app links the absent library but has no blocking symbol in it; `–` means that the library does not block that app.

## Limits

- The survey does not see `dlopen`, `dlsym`, Objective-C classes or selectors looked up by name, or flat-namespace imports. A present symbol may still behave wrongly.
- Only `/usr/lib` and `/System/Library` of the root were surveyed. Frameworks the image keeps privately are not counted, except in the separate Firefox row.
- The survey does not record library search paths, so bundle links are matched by name. A link that cannot be matched makes the result `incomplete`.
- The surveyed bundles are local lab copies. The Brave copy has an ad-hoc signature. ChatGPT here is the app with bundle identifier `com.openai.codex`, not ChatGPT Classic.

## Running it

`LAB` is the directory that holds `firefox-lab` and `catalog`. [`tools/mac_app_coverage_apps.json`](../tools/mac_app_coverage_apps.json) lists the apps and where each survey is expected. Surveys and bundles stay out of git.

Make a missing survey, here T3 Code. This reads the bundle and does not run it:

```sh
python3 -I -B integrations/siliconforest/cocoa/cocoa_survey.py \
  --app "T3 Code (Beta).app" --sysroot "$ROOT_DIR" --out "$LAB/firefox-lab/t3-code"
```

Write the report. `--sysroot` must be the root the surveys used:

```sh
python3 tools/mac_app_coverage.py report --lab "$LAB" --sysroot "$ROOT_DIR" \
  --json tools/mac_app_coverage_baseline.json --markdown report.md
```

To test a new root, survey the same bundles against it and compare with the baseline:

```sh
python3 tools/mac_app_coverage.py check --lab "$LAB" --survey brave=new/brave.json --survey signal=new/signal.json ...
```

| Exit | Meaning |
|---|---|
| 0 | No new gap at startup. Closed gaps and new weak gaps are listed. |
| 1 | An app lost a library or a strong import at startup. |
| 2 | Not comparable: a survey is gone, an app bundle changed, or the surveys used different or empty roots. |

Blockers outside startup are compared by count and only reported. After an app update, write a new baseline.

The ordinary tests use synthetic surveys. `SF_MAC_APP_LAB="$LAB" python3 -m unittest tests.test_mac_app_coverage` also checks the real ones; set `SF_MAC_APP_SURVEYS="t3-code=FILE"` for a survey kept elsewhere.

## Report

These tables come from `tools/mac_app_coverage_baseline.json`, and a test compares the two. To refresh them, paste the output of `python3 tools/mac_app_coverage.py render tools/mac_app_coverage_baseline.json` between the markers.

<!-- generated: begin -->
### Data

| App | Version | Data | Images | Survey SHA-256 |
|---|---|---|---|---|
| Brave | 159.1.101.68 | surveyed | 26 | `daac43b0fcfa` |
| Signal | 8.39.3 | surveyed | 21 | `3f9baadd30db` |
| ChatGPT | 26.1218.102019 | surveyed | 92 | `6d8d5b3d44cb` |
| Claude | – | **unavailable**: no native Mac bundle or survey in the lab; the Linux build cannot stand in for it | – | – |
| T3 Code | 0.1.18 | surveyed | 40 | `bd5864780875` |
| Firefox | 160.0 | surveyed | 27 | `93fc7deb06b0` |
| Firefox + private AVFoundation | 160.0 | surveyed (overlay, not ranked) | 27 | `77f55a634799` |

System root: `root.2j0LaB`.

### Startup

| App | Static result | Absent libraries | Blocking symbols | Missing at first call | Weak symbols missing | Weak libraries absent | Blocking symbols outside startup |
|---|---|---|---|---|---|---|---|
| Brave | blocked | 13 | 337 | 0 | 14 | 1 | 12 |
| Signal | blocked | 12 | 285 | 0 | 17 | 2 | 6 |
| ChatGPT | blocked | 13 | 342 | 0 | 17 | 2 | 3763 |
| Claude | **unavailable** | – | – | – | – | – | – |
| T3 Code | blocked | 12 | 261 | 0 | 15 | 1 | 111 |
| Firefox | blocked | 0 | 4 | 7 | 1 | 0 | 7 |
| Firefox + private AVFoundation | no static blocker | 0 | 0 | 7 | 1 | 0 | 7 |

### First missing

| App | First absent library | First blocking symbol | First API no library in the root exports |
|---|---|---|---|
| Brave | `libsandbox.1` | `_sandbox_apply` (libsandbox.1) | `_objc_claimAutoreleasedReturnValue` (libobjc.A) |
| Signal | `Quartz` | `_objc_claimAutoreleasedReturnValue` (libobjc.A) | `_objc_claimAutoreleasedReturnValue` (libobjc.A) |
| ChatGPT | `libsandbox.1` | `_sandbox_apply` (libsandbox.1) | `_objc_claimAutoreleasedReturnValue` (libobjc.A) |
| T3 Code | `Quartz` | `_objc_claimAutoreleasedReturnValue` (libobjc.A) | `_objc_claimAutoreleasedReturnValue` (libobjc.A) |
| Firefox | – | `_OBJC_CLASS_$_AVSampleBufferDisplayLayer` (AVFoundation) | `_OBJC_CLASS_$_AVSampleBufferDisplayLayer` (AVFoundation) |

### Shared frameworks

| Library | In root | Brave | Signal | ChatGPT | T3 Code | Firefox | Distinct symbols | Needed by every app in the row | Exported by another library |
|---|---|---|---|---|---|---|---|---|---|
| `AVFoundation` | present | 5 | 5 | 5 | 5 | 4 | 8 | 1 | 0 |
| `ApplicationServices` | present | 41 | 43 | 43 | 43 | – | 43 | 41 | 0 |
| `AppKit` | present | 32 | 36 | 32 | 36 | – | 38 | 30 | 0 |
| `libcups.2` | present | 31 | 31 | 31 | 31 | – | 31 | 31 | 0 |
| `DiskArbitration` | absent | 28 | 22 | 28 | 0 | – | 28 | 0 | – |
| `Vision` | present | 19 | 19 | 19 | 19 | – | 19 | 19 | 0 |
| `Security` | present | 25 | 12 | 25 | 12 | – | 29 | 8 | 0 |
| `Network` | absent | 22 | 8 | 22 | 6 | – | 22 | 6 | – |
| `CoreServices` | present | 15 | 11 | 15 | 11 | – | 15 | 11 | 1 |
| `CoreGraphics` | present | 12 | 10 | 15 | 10 | – | 15 | 10 | 0 |
| `libSystem.B` | present | 10 | 10 | 10 | 10 | – | 12 | 8 | 0 |
| `CFNetwork` | present | 10 | 9 | 9 | 9 | – | 12 | 7 | 11 |
| `CoreFoundation` | present | 8 | 7 | 7 | 7 | – | 9 | 6 | 0 |
| `IOBluetooth` | present | 7 | 7 | 7 | 7 | – | 7 | 7 | 0 |
| `MediaAccessibility` | absent | 11 | 1 | 11 | 1 | – | 11 | 1 | – |
| `libsandbox.1` | absent | 6 | 5 | 6 | 5 | – | 6 | 5 | – |
| `CoreAudio` | present | 5 | 5 | 5 | 5 | – | 5 | 5 | 0 |
| `CoreMIDI` | present | 5 | 5 | 5 | 5 | – | 5 | 5 | 0 |
| `CoreML` | absent | 5 | 5 | 5 | 5 | – | 5 | 5 | – |
| `Foundation` | present | 5 | 4 | 5 | 4 | – | 8 | 1 | 0 |
| `Carbon` | present | 4 | 3 | 4 | 3 | – | 4 | 3 | 0 |
| `AVFAudio` | present | 3 | 3 | 3 | 3 | – | 3 | 3 | 0 |
| `GameController` | present | 3 | 3 | 3 | 3 | – | 3 | 3 | 0 |
| `Metal` | present | 3 | 3 | 3 | 3 | – | 3 | 3 | 0 |
| `CoreText` | present | 2 | 2 | 2 | 2 | – | 2 | 2 | 0 |
| `QuartzCore` | present | 1 | 1 | 3 | 1 | – | 3 | 1 | 0 |
| `SecurityInterface` | absent | 1 | 2 | 1 | 2 | – | 2 | 1 | – |
| `CoreImage` | present | 1 | 1 | 1 | 1 | – | 1 | 1 | 0 |
| `CoreMediaIO` | absent | 1 | 1 | 1 | 1 | – | 1 | 1 | – |
| `CoreVideo` | present | 1 | 1 | 1 | 1 | – | 1 | 1 | 0 |
| `IOSurface` | present | 1 | 1 | 1 | 1 | – | 1 | 1 | 0 |
| `MediaPlayer` | present | 1 | 1 | 1 | 1 | – | 1 | 1 | 0 |
| `libobjc.A` | present | 1 | 1 | 1 | 1 | – | 1 | 1 | 0 |
| `libresolv.9` | present | 1 | 1 | 1 | 1 | – | 1 | 1 | 0 |
| `Quartz` | absent | 0 | 0 | 0 | 0 | – | 0 | 0 | – |
| `libpmenergy` | absent | 0 | 0 | 0 | 0 | – | 0 | 0 | – |
| `libpmsample` | absent | 0 | 0 | 0 | 0 | – | 0 | 0 | – |
| `AudioToolbox` | present | 4 | – | 4 | – | – | 4 | 4 | 0 |
| `StoreKit` | absent | – | 3 | – | 3 | – | 3 | 3 | – |
| `ServiceManagement` | present | – | 2 | – | 2 | – | 2 | 2 | 0 |
| `LocalAuthenticationEmbeddedUI` | absent | 1 | – | 1 | – | – | 1 | 1 | – |
| `QuickLookUI` | absent | – | 1 | – | 1 | – | 1 | 1 | – |
| `SafariServices` | absent | 1 | – | 1 | – | – | 1 | 1 | – |

Blocking one app only: `Intents` (ChatGPT, 5), `NetworkExtension` (Brave, 5).

### Symbols shared by every app in the row

Libraries in the root only. *Italic*: another library in the root exports the name.

- **AVFoundation** (5 apps): `_OBJC_CLASS_$_AVSampleBufferDisplayLayer`
- **ApplicationServices** (4 apps): `_AXObserverAddNotification`, `_AXObserverCreateWithInfoCallback`, `_AXObserverGetRunLoopSource`, `_AXUIElementCopyActionNames`, `_AXUIElementCopyAttributeNames`, `_AXUIElementCopyAttributeValue`, `_AXUIElementCopyParameterizedAttributeNames`, `_AXUIElementCopyParameterizedAttributeValue`, `_AXUIElementCreateApplication`, `_AXUIElementGetTypeID`, `_AXUIElementPerformAction`, `_AXUIElementSetAttributeValue`, `_AXValueCreate`, `_AXValueGetType`, `_AXValueGetTypeID`, `_AXValueGetValue`, `_PMCopyPageFormat`, `_PMCopyPrintSettings`, `_PMCreatePageFormatWithPMPaper`, `_PMGetPageFormatPaper`, `_PMPageFormatCreateDataRepresentation`, `_PMPageFormatCreateWithDataRepresentation`, `_PMPaperCreateCustom`, `_PMPaperGetHeight`, `_PMPaperGetMargins`, `_PMPaperGetPPDPaperName`, `_PMPaperGetWidth`, `_PMPrintSettingsCreateDataRepresentation`, `_PMPrintSettingsCreateWithDataRepresentation`, `_PMPrintSettingsSetValue`, `_PMPrinterCreateFromPrinterID`, `_PMPrinterGetID`, `_PMPrinterGetIndexedPrinterResolution`, `_PMPrinterGetPaperList`, `_PMPrinterGetPrinterResolutionCount`, `_PMPrinterSetOutputResolution`, `_PMSessionCopyDestinationFormat`, `_PMSessionSetCurrentPMPrinter`, `_PMSetCollate`, `_PMSetDuplex`, `_SetApplicationIsDaemon`
- **AppKit** (4 apps): `_NSAccessibilityChildrenInNavigationOrderAttribute`, `_NSAccessibilityLayoutChangedNotification`, `_NSAccessibilityRequiredAttribute`, `_NSAccessibilitySearchCurrentElementKey`, `_NSAccessibilitySearchDirectionKey`, `_NSAccessibilitySearchDirectionNext`, `_NSAccessibilitySearchDirectionPrevious`, `_NSAccessibilitySearchIdentifiersKey`, `_NSAccessibilitySearchResultsLimitKey`, `_NSAccessibilitySearchTextKey`, `_NSAccessibilityTabButtonSubrole`, `_NSAccessibilityUnignoredChildren`, `_NSApplicationLaunchUserNotificationKey`, `_NSDocumentTypeDocumentAttribute`, `_NSHTMLTextDocumentType`, `_NSPasteboardNameDrag`, `_NSTouchBarItemIdentifierCandidateList`, `_NSWorkspaceScreensDidSleepNotification`, `_NSWorkspaceScreensDidWakeNotification`, `_NSWritingDirectionAttributeName`, `_OBJC_CLASS_$_NSAccessibilityRemoteUIElement`, `_OBJC_CLASS_$_NSCandidateListTouchBarItem`, `_OBJC_CLASS_$_NSColorSampler`, `_OBJC_CLASS_$_NSGroupTouchBarItem`, `_OBJC_CLASS_$_NSPreviewRepresentingActivityItem`, `__NSAppendToKillRing`, `__NSInitializeKillRing`, `__NSNewKillRingSequence`, `__NSSetKillRingToYankedState`, `__NSYankFromKillRing`
- **libcups.2** (4 apps): `_cupsCancelJob2`, `_cupsFindDestDefault`, `_cupsFindDestSupported`, `_cupsGetResponse`, `_cupsLastErrorString`, `_cupsLocalizeDestValue`, `_cupsSendRequest`, `_cupsUser`, `_cupsUserAgent`, `_cupsWriteRequestData`, `_httpConnect2`, `_ippAddBoolean`, `_ippAddCollection`, `_ippAddCollections`, `_ippAddInteger`, `_ippAddRange`, `_ippCopyAttribute`, `_ippDeleteAttribute`, `_ippFirstAttribute`, `_ippGetCollection`, `_ippGetGroupTag`, `_ippGetInteger`, `_ippGetName`, `_ippGetRange`, `_ippGetResolution`, `_ippGetStatusCode`, `_ippNew`, `_ippNextAttribute`, `_ippSetVersion`, `_ippValidateAttributes`, `_pwgMediaForSize`
- **Vision** (4 apps): `_OBJC_CLASS_$_VNDetectBarcodesRequest`, `_OBJC_CLASS_$_VNDetectFaceLandmarksRequest`, `_VNBarcodeSymbologyAztec`, `_VNBarcodeSymbologyCode128`, `_VNBarcodeSymbologyCode39`, `_VNBarcodeSymbologyCode39Checksum`, `_VNBarcodeSymbologyCode39FullASCII`, `_VNBarcodeSymbologyCode39FullASCIIChecksum`, `_VNBarcodeSymbologyCode93`, `_VNBarcodeSymbologyCode93i`, `_VNBarcodeSymbologyDataMatrix`, `_VNBarcodeSymbologyEAN13`, `_VNBarcodeSymbologyEAN8`, `_VNBarcodeSymbologyI2of5`, `_VNBarcodeSymbologyI2of5Checksum`, `_VNBarcodeSymbologyITF14`, `_VNBarcodeSymbologyPDF417`, `_VNBarcodeSymbologyQR`, `_VNBarcodeSymbologyUPCE`
- **Security** (4 apps): `_SecCodeCheckValidity`, `_SecCodeCopyGuestWithAttributes`, `_SecCodeCopySelf`, `_SecKeychainAddCallback`, `_kSecGuestAttributeAudit`, `_kSecGuestAttributeDynamicCode`, `_kSecGuestAttributeDynamicCodeInfoPlist`, `_kSecGuestAttributePid`
- **CoreServices** (4 apps): `_AECreateAppleEvent`, `_AECreateDesc`, `_AEDisposeDesc`, `_AEGetParamDesc`, `_AEInstallEventHandler`, `_AEPutParamDesc`, `_AERemoveEventHandler`, `_AESendMessage`, *`_OBJC_CLASS_$_NSUserActivity`*, `__CSCheckFixDisable`, `__LSSetApplicationLaunchServicesServerConnectionStatus`
- **CoreGraphics** (4 apps): `_CGColorCreateCopyByMatchingToColorSpace`, `_CGColorSpaceCopyName`, `_CGContextShowGlyphsAtPositions`, `_CGDisplayUsesForceToGray`, `_CGFontRenderingGetFontSmoothingDisabled`, `_CGPDFPageGetRotationAngle`, `_CGRegionCreateWithRect`, `_CGSSetWindowAlpha`, `_CGSSetWindowCaptureExcludeShape`, `_CGSSetWindowWarp`
- **libSystem.B** (4 apps): `_APP_SANDBOX_READ`, `_APP_SANDBOX_READ_WRITE`, `___atomic_load`, `___atomic_store`, `_responsibility_get_pid_responsible_for_pid`, `_sandbox_extension_consume`, `_sandbox_extension_issue_file`, `_sandbox_extension_release`
- **CFNetwork** (4 apps): *`_OBJC_CLASS_$_NSHTTPURLResponse`*, *`_OBJC_CLASS_$_NSMutableURLRequest`*, *`_OBJC_CLASS_$_NSURLProtocol`*, *`_OBJC_CLASS_$_NSURLRequest`*, *`_OBJC_CLASS_$_NSURLSession`*, *`_OBJC_CLASS_$_NSURLSessionConfiguration`*, *`_OBJC_METACLASS_$_NSURLProtocol`*
- **CoreFoundation** (4 apps): `_CFStringGetHyphenationLocationBeforeIndex`, `_CFStringIsHyphenationAvailableForLocale`, `_NSURLContentTypeKey`, `_NSURLFileSizeKey`, `_NSURLHasHiddenExtensionKey`, `_NSURLIsExcludedFromBackupKey`
- **IOBluetooth** (4 apps): `_IOBluetoothPreferenceSetControllerPowerState`, `_OBJC_CLASS_$_IOBluetoothDeviceInquiry`, `_OBJC_CLASS_$_IOBluetoothHostController`, `_OBJC_CLASS_$_IOBluetoothL2CAPChannel`, `_OBJC_CLASS_$_IOBluetoothRFCOMMChannel`, `_OBJC_CLASS_$_IOBluetoothSDPServiceRecord`, `_OBJC_CLASS_$_IOBluetoothSDPUUID`
- **CoreAudio** (4 apps): `_AudioHardwareCreateAggregateDevice`, `_AudioHardwareDestroyAggregateDevice`, `_AudioObjectAddPropertyListenerBlock`, `_AudioObjectRemovePropertyListenerBlock`, `_OBJC_CLASS_$_CATapDescription`
- **CoreMIDI** (4 apps): `_MIDIEventListAdd`, `_MIDIEventListInit`, `_MIDIInputPortCreateWithProtocol`, `_MIDISendEventList`, `_kMIDIPropertyDriverVersion`
- **Foundation** (4 apps): `_NSKeyedArchiveRootObjectKey`
- **Carbon** (4 apps): `_AEProcessEvent`, `_LMGetKbdLast`, `_ReceiveNextEvent`
- **AVFAudio** (4 apps): `_OBJC_CLASS_$_AVSpeechSynthesisVoice`, `_OBJC_CLASS_$_AVSpeechSynthesizer`, `_OBJC_CLASS_$_AVSpeechUtterance`
- **GameController** (4 apps): `_OBJC_CLASS_$_GCDualSenseGamepad`, `_OBJC_CLASS_$_GCDualShockGamepad`, `_OBJC_CLASS_$_GCXboxGamepad`
- **Metal** (4 apps): `_MTLCommonCounterSetTimestamp`, `_MTLCommonCounterTimestamp`, `_OBJC_CLASS_$_MTLBlitPassDescriptor`
- **CoreText** (4 apps): `_CTFontCopyVariationAxesInternal`, `_CTFontDescriptorIsSystemUIFont`
- **QuartzCore** (4 apps): `_OBJC_CLASS_$_CATransformLayer`
- **CoreImage** (4 apps): `_OBJC_CLASS_$_CIDetector`
- **CoreVideo** (4 apps): `_CVDisplayLinkGetCurrentTime`
- **IOSurface** (4 apps): `_IOSurfaceSetPurgeable`
- **MediaPlayer** (4 apps): `_MPNowPlayingInfoPropertyCurrentPlaybackDate`
- **libobjc.A** (4 apps): `_objc_claimAutoreleasedReturnValue`
- **libresolv.9** (4 apps): `_res_9_getservers`
- **AudioToolbox** (2 apps): `_AudioFileClose`, `_AudioFileInitializeWithCallbacks`, `_AudioFileSetProperty`, `_AudioFileWritePackets`
- **ServiceManagement** (2 apps): `_SMJobSubmit`, `_kSMErrorDomainLaunchd`

### Weak imports

These do not stop dyld. An app is expected to test for them before use.

| Library | Symbol | Apps |
|---|---|---|
| `AppKit` | `_OBJC_CLASS_$_NSNextStepFrame` | Brave, Signal, ChatGPT, T3 Code |
| `AppKit` | `_OBJC_CLASS_$__NSThemeWidget` | Brave, Signal, ChatGPT, T3 Code |
| `AppKit` | `_OBJC_METACLASS_$_NSNextStepFrame` | Brave, Signal, ChatGPT, T3 Code |
| `CoreAudio` | `_AudioHardwareCreateProcessTap` | Brave, Signal, ChatGPT, T3 Code |
| `CoreAudio` | `_AudioHardwareDestroyProcessTap` | Brave, Signal, ChatGPT, T3 Code |
| `CoreML` | `_OBJC_CLASS_$_MLCPUComputeDevice` | Brave, Signal, ChatGPT, T3 Code |
| `CoreML` | `_OBJC_CLASS_$_MLComputePlan` | Brave, Signal, ChatGPT, T3 Code |
| `CoreML` | `_OBJC_CLASS_$_MLGPUComputeDevice` | Brave, Signal, ChatGPT, T3 Code |
| `CoreML` | `_OBJC_CLASS_$_MLNeuralEngineComputeDevice` | Brave, Signal, ChatGPT, T3 Code |
| `Metal` | `_OBJC_CLASS_$_MTLCommandQueueDescriptor` | Brave, Signal, ChatGPT, T3 Code |
| `Metal` | `_OBJC_CLASS_$_MTLLogStateDescriptor` | Brave, Signal, ChatGPT, T3 Code |
| `ScreenCaptureKit` | `_OBJC_CLASS_$_SCScreenshotManager` | Brave, Signal, ChatGPT, T3 Code |
| `libSystem.B` | `_posix_spawn_file_actions_addchdir` | Brave, Signal, ChatGPT, T3 Code |
| `QuickLookThumbnailing` | `(whole library)` | Signal, ChatGPT, T3 Code |
| `QuickLookThumbnailing` | `_OBJC_CLASS_$_QLThumbnailGenerationRequest` | Signal, ChatGPT, T3 Code |
| `QuickLookThumbnailing` | `_OBJC_CLASS_$_QLThumbnailGenerator` | Signal, ChatGPT, T3 Code |
| `SkyLight` | `(whole library)` | Brave, Signal, ChatGPT |
| `SkyLight` | `_SLSGetDisplayLink` | Brave, Signal, ChatGPT |
| `Accessibility` | `_AXAnimatedImagesEnabled` | Signal |
| `AppKit` | `_OBJC_CLASS_$_NSPreviewRepresentingActivityItem` | Firefox |
| `libSystem.B` | `_thread_selfcounts` | ChatGPT |
<!-- generated: end -->

### Brave provider comparison

A separate static check of the 26 ARM64 images in Brave 159.1.101.68
compared the survey root with the best matching private ChatGPT and Quartz
exports per install name. Under that check, 198 of 370 distinct required
gaps remain across the bundle. Chained import gaps in Brave Browser
Framework fell from 336 to 165. All 32 previously missing AppKit names
matched. Remaining gaps include ApplicationServices (41), libcups (31),
Security (25), CoreServices (15) and NetworkExtension (5).
These counts use the bundle survey's baseline and counting rules. The
providers have not been loaded together in Brave. Matching names alone
cannot establish ABI compatibility or a working window.
