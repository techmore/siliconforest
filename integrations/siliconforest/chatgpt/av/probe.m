// SPDX-License-Identifier: MIT
#import <Foundation/Foundation.h>
#include <stdio.h>
@interface AVSampleBufferDisplayLayer : NSObject
- (id)sampleBufferRenderer;
@end
@interface AVSampleBufferAudioRenderer : NSObject
- (NSInteger)status;
- (NSError *)error;
- (BOOL)isReadyForMoreMediaData;
- (void)setVolume:(float)volume;
- (float)volume;
@end
@interface AVSampleBufferRenderSynchronizer : NSObject
- (void)addRenderer:(id)renderer;
- (NSArray *)renderers;
@end
@interface AVCapturePhotoOutput : NSObject
- (NSArray *)availablePhotoCodecTypes;
@end
@interface AVCapturePhotoSettings : NSObject
+ (id)photoSettingsWithFormat:(NSDictionary *)format;
- (NSDictionary *)format;
@end
@interface AVCaptureDevice : NSObject
+ (NSArray *)devices;
+ (NSInteger)authorizationStatusForMediaType:(NSString *)type;
@end
int main(void) {
    @autoreleasepool {
        if (![AVSampleBufferDisplayLayer instancesRespondToSelector:@selector(sampleBufferRenderer)]) return 1;
        if ([[AVCaptureDevice devices] count] || [AVCaptureDevice authorizationStatusForMediaType:@"vide"] != 1) return 2;
        AVCapturePhotoOutput *photo = [[[AVCapturePhotoOutput alloc] init] autorelease];
        if (!photo || [[photo availablePhotoCodecTypes] count]) return 3;
        NSDictionary *format = [NSDictionary dictionaryWithObject:@"jpeg" forKey:@"codec"];
        AVCapturePhotoSettings *settings = [AVCapturePhotoSettings photoSettingsWithFormat:format];
        if (![[settings format] isEqual:format]) return 4;
        AVSampleBufferAudioRenderer *audio = [[[AVSampleBufferAudioRenderer alloc] init] autorelease];
        [audio setVolume:0.25f];
        if ([audio status] != 2 || ![audio error] || [audio isReadyForMoreMediaData] || [audio volume] != 0.25f) return 5;
        AVSampleBufferRenderSynchronizer *sync = [[[AVSampleBufferRenderSynchronizer alloc] init] autorelease];
        [sync addRenderer:audio];
        if ([[sync renderers] count] != 1) return 6;
        puts("AVFoundation: no capture devices, restricted, sample audio unavailable, clock attached");
    }
    return 0;
}
