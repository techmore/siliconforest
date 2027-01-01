// SPDX-License-Identifier: MIT
#import <Foundation/Foundation.h>

@interface MLModelConfiguration : NSObject <NSCopying> {
    NSInteger _computeUnits;
}
@property(nonatomic) NSInteger computeUnits;
@end

@interface MLPredictionOptions : NSObject {
    BOOL _usesCPUOnly;
    NSDictionary *_outputBackings;
}
@property(nonatomic) BOOL usesCPUOnly;
@property(nonatomic, copy) NSDictionary *outputBackings;
@end

@interface MLMultiArray : NSObject {
    NSArray *_shape, *_strides;
    NSInteger _count, _dataType, _bytes;
    void *_dataPointer;
}
- (id)initWithShape:(NSArray *)shape dataType:(NSInteger)type error:(NSError **)error;
- (id)initWithPixelBuffer:(void *)buffer shape:(NSArray *)shape;
@property(nonatomic, readonly) NSArray *shape, *strides;
@property(nonatomic, readonly) NSInteger count, dataType;
@property(nonatomic, readonly) void *dataPointer;
- (void)getBytesWithHandler:(void (^)(const void *, NSInteger))handler;
- (void)getMutableBytesWithHandler:(void (^)(void *, NSInteger, NSArray *))handler;
@end

@interface MLFeatureValue : NSObject {
    id _value;
    NSInteger _type;
}
@property(nonatomic, readonly) NSInteger type;
+ (id)featureValueWithMultiArray:(MLMultiArray *)array;
+ (id)featureValueWithInt64:(int64_t)n;
+ (id)featureValueWithDouble:(double)n;
+ (id)featureValueWithString:(NSString *)s;
- (MLMultiArray *)multiArrayValue;
- (int64_t)int64Value;
- (double)doubleValue;
- (NSString *)stringValue;
@end

typedef void (^SFMLResult)(id, NSError *);
@interface MLModel : NSObject
+ (NSArray *)availableComputeDevices;
+ (id)compileModelAtURL:(NSURL *)url error:(NSError **)error;
+ (void)compileModelAtURL:(NSURL *)url completionHandler:(SFMLResult)handler;
+ (id)modelWithContentsOfURL:(NSURL *)url error:(NSError **)error;
+ (id)modelWithContentsOfURL:(NSURL *)url configuration:(MLModelConfiguration *)config error:(NSError **)error;
+ (void)loadContentsOfURL:(NSURL *)url configuration:(MLModelConfiguration *)config completionHandler:(SFMLResult)handler;
- (id)modelDescription;
- (id)predictionFromFeatures:(id)input error:(NSError **)error;
- (id)predictionFromFeatures:(id)input options:(MLPredictionOptions *)options error:(NSError **)error;
@end
