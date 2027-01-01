// SPDX-License-Identifier: MIT
#import <AppKit/NSView.h>
#import <LocalAuthentication/LocalAuthentication.h>

@interface LAAuthenticationView : NSView {
    LAContext *_context;
    NSUInteger _controlSize;
}
- (instancetype)initWithContext:(LAContext *)context;
- (instancetype)initWithContext:(LAContext *)context controlSize:(NSUInteger)size;
@property(nonatomic, readonly) LAContext *context;
@property(nonatomic, readonly) NSUInteger controlSize;
@end
