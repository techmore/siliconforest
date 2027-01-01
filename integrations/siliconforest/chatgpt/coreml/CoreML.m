// SPDX-License-Identifier: MIT
#import "CoreML.h"
#include <dispatch/dispatch.h>
#include <stdlib.h>

static NSError *failure(NSInteger code, NSString *message) {
    return [NSError errorWithDomain:@"org.siliconforest.private.CoreML" code:code
                            userInfo:[NSDictionary dictionaryWithObject:message forKey:NSLocalizedDescriptionKey]];
}
static id unavailable(NSError **error) {
    if (error) *error = failure(1, @"Core ML compilation, loading and inference are unavailable on SiliconForest.");
    return nil;
}
static void reject(SFMLResult handler) {
    if (handler) dispatch_async(dispatch_get_global_queue(0, 0), ^{
        @autoreleasepool {
            NSError *reason = nil;
            unavailable(&reason);
            handler(nil, reason);
        }
    });
}

@implementation MLModelConfiguration
@synthesize computeUnits = _computeUnits;
- (id)init {
    if ((self = [super init])) _computeUnits = 2; // MLComputeUnitsAll is a preference only.
    return self;
}
- (id)copyWithZone:(NSZone *)zone {
    MLModelConfiguration *copy = [[MLModelConfiguration allocWithZone:zone] init];
    copy.computeUnits = _computeUnits;
    return copy;
}
@end

@implementation MLPredictionOptions
@synthesize usesCPUOnly = _usesCPUOnly, outputBackings = _outputBackings;
- (void)dealloc {
    [_outputBackings release];
    [super dealloc];
}
@end

@implementation MLMultiArray
@synthesize shape = _shape, strides = _strides, count = _count, dataType = _dataType, dataPointer = _dataPointer;
- (id)initWithShape:(NSArray *)shape dataType:(NSInteger)type error:(NSError **)error {
    if (!(self = [super init])) return nil;
    NSUInteger width = 0;
    switch (type) {
        case 0x10040: width = 8; break;
        case 0x10020: case 0x20020: width = 4; break;
        case 0x10010: width = 2; break;
        case 0x20008: width = 1; break;
    }
    NSUInteger rank = [shape count];
    if (!width || !rank || rank > 64) goto invalid;
    NSNumber *steps[64];
    NSUInteger count = 1;
    // Private compatibility layer: bound each allocation to 256 MiB.
    const NSUInteger capacity = (256u * 1024 * 1024) / width;
    for (NSUInteger i = rank; i-- > 0;) {
        NSNumber *d = [shape objectAtIndex:i];
        if (![d isKindOfClass:[NSNumber class]]) goto invalid;
        double n = [d doubleValue];
        if (!(n >= 1 && n <= capacity / count) || n != (NSUInteger)n) goto invalid;
        steps[i] = [NSNumber numberWithUnsignedLong:count];
        count *= (NSUInteger)n;
    }
    _dataPointer = calloc(count, width);
    if (!_dataPointer) {
        if (error) *error = failure(3, @"Unable to allocate multi-array storage.");
        [self release];
        return nil;
    }
    _count = count;
    _bytes = count * width;
    _dataType = type;
    _shape = [shape copy];
    _strides = [[NSArray arrayWithObjects:steps count:rank] retain];
    return self;
invalid:
    if (error) *error = failure(2, @"Invalid or unsupported multi-array shape, size or element type.");
    [self release];
    return nil;
}
- (id)initWithPixelBuffer:(void *)buffer shape:(NSArray *)shape {
    // No CoreVideo backing store here. A detached copy would violate aliasing.
    [self release];
    return nil;
}
- (void)getBytesWithHandler:(void (^)(const void *, NSInteger))handler {
    if (handler) handler(_dataPointer, _bytes);
}
- (void)getMutableBytesWithHandler:(void (^)(void *, NSInteger, NSArray *))handler {
    if (handler) handler(_dataPointer, _bytes, _strides);
}
- (void)dealloc {
    free(_dataPointer);
    [_shape release];
    [_strides release];
    [super dealloc];
}
@end

@implementation MLFeatureValue
@synthesize type = _type;
+ (id)value:(id)value kind:(NSInteger)kind {
    if (!value) return nil;
    MLFeatureValue *result = [[[self alloc] init] autorelease];
    result->_value = [value retain];
    result->_type = kind;
    return result;
}
+ (id)featureValueWithMultiArray:(MLMultiArray *)array { return [self value:array kind:5]; }
+ (id)featureValueWithInt64:(int64_t)n { return [self value:[NSNumber numberWithLongLong:n] kind:1]; }
+ (id)featureValueWithDouble:(double)n { return [self value:[NSNumber numberWithDouble:n] kind:2]; }
+ (id)featureValueWithString:(NSString *)s { return [self value:[[s copy] autorelease] kind:3]; }
- (MLMultiArray *)multiArrayValue { return _type == 5 ? _value : nil; }
- (int64_t)int64Value { return _type == 1 ? [_value longLongValue] : 0; }
- (double)doubleValue { return _type == 2 ? [_value doubleValue] : 0; }
- (NSString *)stringValue { return _type == 3 ? _value : nil; }
- (void)dealloc {
    [_value release];
    [super dealloc];
}
@end

@implementation MLModel
+ (NSArray *)availableComputeDevices { return [NSArray array]; }
+ (id)compileModelAtURL:(NSURL *)url error:(NSError **)error { return unavailable(error); }
+ (void)compileModelAtURL:(NSURL *)url completionHandler:(SFMLResult)handler { reject(handler); }
+ (id)modelWithContentsOfURL:(NSURL *)url error:(NSError **)error { return unavailable(error); }
+ (id)modelWithContentsOfURL:(NSURL *)url configuration:(MLModelConfiguration *)config error:(NSError **)error {
    return unavailable(error);
}
+ (void)loadContentsOfURL:(NSURL *)url configuration:(MLModelConfiguration *)config completionHandler:(SFMLResult)handler {
    reject(handler);
}
- (id)modelDescription { return nil; }
- (id)predictionFromFeatures:(id)input error:(NSError **)error { return unavailable(error); }
- (id)predictionFromFeatures:(id)input options:(MLPredictionOptions *)options error:(NSError **)error {
    return unavailable(error);
}
@end
