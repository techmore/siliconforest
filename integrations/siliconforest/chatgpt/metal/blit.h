// SPDX-License-Identifier: MIT
#import <Foundation/Foundation.h>
extern NSString *const MTLCommonCounterSetTimestamp;
extern NSString *const MTLCommonCounterTimestamp;

@interface MTLBlitPassSampleBufferAttachmentDescriptor : NSObject <NSCopying>
@property(nonatomic, retain) id sampleBuffer;
@property(nonatomic) NSUInteger startOfEncoderSampleIndex, endOfEncoderSampleIndex;
@end

@interface MTLBlitPassSampleBufferAttachmentDescriptorArray : NSObject <NSCopying>
- (MTLBlitPassSampleBufferAttachmentDescriptor *)objectAtIndexedSubscript:(NSUInteger)index;
- (void)setObject:(MTLBlitPassSampleBufferAttachmentDescriptor *)item atIndexedSubscript:(NSUInteger)index;
@end

@interface MTLBlitPassDescriptor : NSObject <NSCopying>
@property(nonatomic, readonly) MTLBlitPassSampleBufferAttachmentDescriptorArray *sampleBufferAttachments;
+ (instancetype)blitPassDescriptor;
@end
