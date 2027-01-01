// SPDX-License-Identifier: MIT
#import "capture.h"
#import <CoreMedia/CoreMedia.h>

@interface AVCapturePhotoSettings : NSObject
@property(nonatomic, copy, readonly) NSDictionary *format;
@end
@implementation AVCapturePhotoSettings
+ (instancetype)photoSettings { return [[self alloc] init]; }
+ (instancetype)photoSettingsWithFormat:(NSDictionary *)format {
    AVCapturePhotoSettings *result = [[self alloc] init];
    result->_format = [format copy];
    return result;
}
@end

@protocol SFPhotoResult
- (void)captureOutput:(id)output didFinishCaptureForResolvedSettings:(id)settings error:(NSError *)error;
@end
@interface AVCapturePhotoOutput : AVCaptureOutput
@end
@implementation AVCapturePhotoOutput
- (instancetype)init { return [self _finchInit]; }
- (NSArray *)availablePhotoCodecTypes { return @[]; }
- (NSArray *)availablePhotoPixelFormatTypes { return @[]; }
- (NSInteger)captureReadiness { return 0; } // session not running
- (void)capturePhotoWithSettings:(AVCapturePhotoSettings *)settings delegate:(id)delegate {
    NSError *error = [NSError errorWithDomain:AVFoundationErrorDomain code:AVErrorDeviceNotConnected
        userInfo:@{NSLocalizedDescriptionKey: @"No photo capture device is connected."}];
    if ([delegate respondsToSelector:@selector(captureOutput:didFinishCaptureForResolvedSettings:error:)])
        [(id<SFPhotoResult>)delegate captureOutput:self didFinishCaptureForResolvedSettings:nil error:error];
}
@end

@class AVSampleBufferRenderSynchronizer;
@interface AVSampleBufferAudioRenderer : NSObject
@property float volume;
@property(getter=isMuted) BOOL muted;
@property(copy) NSString *audioOutputDeviceUniqueID;
@property(weak) AVSampleBufferRenderSynchronizer *owner;
@end
@interface AVSampleBufferRenderSynchronizer : NSObject
@property(readonly) CMTimebaseRef timebase;
@end
@implementation AVSampleBufferAudioRenderer
- (instancetype)init {
    if ((self = [super init])) _volume = 1.0f;
    return self;
}
- (NSInteger)status { return 2; } // AVQueuedSampleBufferRenderingStatusFailed
- (NSError *)error {
    return [NSError errorWithDomain:AVFoundationErrorDomain code:AVErrorDeviceNotConnected
        userInfo:@{NSLocalizedDescriptionKey: @"Sample-buffer audio output is unavailable."}];
}
- (BOOL)isReadyForMoreMediaData { return NO; }
- (BOOL)hasSufficientMediaDataForReliablePlaybackStart { return NO; }
- (CMTimebaseRef)timebase { return _owner.timebase; }
- (void)requestMediaDataWhenReadyOnQueue:(dispatch_queue_t)queue usingBlock:(dispatch_block_t)block {
    // No sink can become ready. Do not retain or invoke the producer.
}
- (void)stopRequestingMediaData {}
- (void)enqueueSampleBuffer:(CMSampleBufferRef)sample {}
- (void)flush {}
@end

// A real CoreMedia clock tracks requested time independently of audio output.
@implementation AVSampleBufferRenderSynchronizer {
    NSMutableArray *_renderers;
}
- (instancetype)init {
    if ((self = [super init])) {
        if (CMTimebaseCreateWithSourceClock(kCFAllocatorDefault, CMClockGetHostTimeClock(), &_timebase))
            return nil;
        _renderers = [NSMutableArray array];
    }
    return self;
}
- (void)dealloc { if (_timebase) CFRelease(_timebase); }
- (CMTime)currentTime { return CMTimebaseGetTime(_timebase); }
- (float)rate { return (float)CMTimebaseGetRate(_timebase); }
- (void)setRate:(float)rate { if (rate >= 0) CMTimebaseSetRate(_timebase, rate); }
- (NSArray *)renderers { @synchronized(self) { return [_renderers copy]; } }
- (void)addRenderer:(id)renderer {
    @synchronized(self) {
        if (![renderer isKindOfClass:[AVSampleBufferAudioRenderer class]]) return;
        AVSampleBufferAudioRenderer *audio = renderer;
        if (audio.owner || [_renderers containsObject:audio]) return;
        [_renderers addObject:audio];
        audio.owner = self;
    }
}
@end
