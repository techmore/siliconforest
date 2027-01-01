// SPDX-License-Identifier: MIT
#import <Foundation/Foundation.h>
#include <stdio.h>
extern NSString *const VNErrorDomain, *const VNBarcodeSymbologyQR;
@interface VNRequest : NSObject
- (instancetype)initWithCompletionHandler:(void (^)(VNRequest *, NSError *))callback;
- (NSArray *)results;
@end
@interface VNDetectBarcodesRequest : VNRequest
@property(copy) NSArray *symbologies;
- (NSArray *)supportedSymbologiesAndReturnError:(NSError **)error;
@end
@interface VNDetectFaceLandmarksRequest : VNRequest @end
@interface VNImageRequestHandler : NSObject
- (instancetype)initWithCIImage:(id)image options:(NSDictionary *)options;
- (BOOL)performRequests:(NSArray *)requests error:(NSError **)error;
@end
int main(void) {
    @autoreleasepool {
        __block int failed = 0;
        void (^completion)(VNRequest *, NSError *) = ^(VNRequest *request, NSError *error) {
            if (!request.results && [error.domain isEqual:VNErrorDomain] && error.code == 6) failed++;
        };
        VNDetectBarcodesRequest *codes = [[VNDetectBarcodesRequest alloc] initWithCompletionHandler:completion];
        VNDetectFaceLandmarksRequest *faces = [[VNDetectFaceLandmarksRequest alloc] initWithCompletionHandler:completion];
        NSError *error = nil;
        NSArray *available = [codes supportedSymbologiesAndReturnError:&error];
        if (!available || available.count || error) return 1;
        NSMutableArray *requested = [NSMutableArray arrayWithObject:VNBarcodeSymbologyQR];
        codes.symbologies = requested;
        [requested removeAllObjects];
        if (![codes.symbologies isEqual:@[@"VNBarcodeSymbologyQR"]]) return 2;
        VNImageRequestHandler *handler = [[VNImageRequestHandler alloc] initWithCIImage:nil options:@{}];
        if ([handler performRequests:@[codes, faces] error:&error]) return 3;
        if (![error.domain isEqual:VNErrorDomain] || error.code != 6 || failed != 2) return 4;
        [handler release]; [codes release]; [faces release];
        puts("Vision PASS: no detectors, barcode and face requests both report unsupported");
    }
    return 0;
}
