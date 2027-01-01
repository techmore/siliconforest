// SPDX-License-Identifier: MIT
#import "blit.h"
// Match Finch MTLDescriptors.m's disabled sampling defaults and lazy attachment values.
// No device, sample buffer, or GPU timestamps are produced by this descriptor.
@implementation MTLBlitPassSampleBufferAttachmentDescriptor
- (instancetype)init {
    if ((self = [super init])) {
        _startOfEncoderSampleIndex = _endOfEncoderSampleIndex = ~(NSUInteger)0;
    }
    return self;
}
- (id)copyWithZone:(NSZone *)zone {
    MTLBlitPassSampleBufferAttachmentDescriptor *item = [[[self class] allocWithZone:zone] init];
    item.sampleBuffer = _sampleBuffer;
    item.startOfEncoderSampleIndex = _startOfEncoderSampleIndex;
    item.endOfEncoderSampleIndex = _endOfEncoderSampleIndex;
    return item;
}
- (void)dealloc { [_sampleBuffer release]; [super dealloc]; }
@end

@implementation MTLBlitPassSampleBufferAttachmentDescriptorArray {
    MTLBlitPassSampleBufferAttachmentDescriptor *_slots[4];
}
- (MTLBlitPassSampleBufferAttachmentDescriptor *)objectAtIndexedSubscript:(NSUInteger)i {
    if (i >= 4) [NSException raise:NSRangeException format:@"Blit pass attachment index out of range"];
    if (!_slots[i]) _slots[i] = [[MTLBlitPassSampleBufferAttachmentDescriptor alloc] init];
    return _slots[i];
}
- (void)setObject:(MTLBlitPassSampleBufferAttachmentDescriptor *)item atIndexedSubscript:(NSUInteger)i {
    if (i >= 4) [NSException raise:NSRangeException format:@"Blit pass attachment index out of range"];
    id copy = [item copy];
    [_slots[i] release];
    _slots[i] = copy;
}
- (id)copyWithZone:(NSZone *)zone {
    MTLBlitPassSampleBufferAttachmentDescriptorArray *array = [[[self class] allocWithZone:zone] init];
    for (NSUInteger i = 0; i < 4; ++i)
        if (_slots[i]) [array setObject:_slots[i] atIndexedSubscript:i];
    return array;
}
- (void)dealloc {
    for (NSUInteger i = 0; i < 4; ++i) [_slots[i] release];
    [super dealloc];
}
@end

@implementation MTLBlitPassDescriptor
+ (instancetype)blitPassDescriptor { return [[[self alloc] init] autorelease]; }
- (instancetype)init {
    if ((self = [super init])) _sampleBufferAttachments = [[MTLBlitPassSampleBufferAttachmentDescriptorArray alloc] init];
    return self;
}
- (id)copyWithZone:(NSZone *)zone {
    MTLBlitPassDescriptor *copy = [[[self class] allocWithZone:zone] init];
    [copy->_sampleBufferAttachments release];
    copy->_sampleBufferAttachments = [_sampleBufferAttachments copy];
    return copy;
}
- (void)dealloc { [_sampleBufferAttachments release]; [super dealloc]; }
@end
