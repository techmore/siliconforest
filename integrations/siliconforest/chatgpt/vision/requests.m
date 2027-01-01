
// SPDX-License-Identifier: MIT
@interface VNDetectBarcodesRequest : VNImageBasedRequest
@property(copy) NSArray *symbologies;
@end
@implementation VNDetectBarcodesRequest
@synthesize symbologies = _symbologies;
- (void)dealloc { [_symbologies release]; [super dealloc]; }
+ (NSArray *)supportedSymbologies { return @[]; }
- (NSArray *)supportedSymbologiesAndReturnError:(NSError **)error {
    if (error) *error = nil;
    return @[];
}
@end

@interface VNDetectFaceLandmarksRequest : VNImageBasedRequest
@property(copy) NSArray *inputFaceObservations;
@end
@implementation VNDetectFaceLandmarksRequest
@synthesize inputFaceObservations = _inputFaceObservations;
- (void)dealloc { [_inputFaceObservations release]; [super dealloc]; }
+ (BOOL)revision:(NSUInteger)revision supportsConstellation:(NSUInteger)constellation { return NO; }
@end

@implementation VNImageRequestHandler (PrivateImageInputs)
- (instancetype)initWithCIImage:(id)image options:(NSDictionary *)options { return [self init]; }
- (instancetype)initWithCIImage:(id)image orientation:(uint32_t)orientation options:(NSDictionary *)options {
    return [self initWithCIImage:image options:options];
}
@end
