// SPDX-License-Identifier: MIT
// Private status label. All policy decisions belong to the existing LAContext.
#import "view.h"
#import <AppKit/NSTextField.h>

@implementation LAAuthenticationView
@synthesize context = _context, controlSize = _controlSize;
- (instancetype)initWithFrame:(NSRect)frame {
    LAContext *context = [[[LAContext alloc] init] autorelease];
    return [self initWithFrame:frame context:context size:0];
}
- (instancetype)initWithContext:(LAContext *)context {
    return [self initWithContext:context controlSize:0];
}
- (instancetype)initWithContext:(LAContext *)context controlSize:(NSUInteger)size {
    return [self initWithFrame:NSMakeRect(0, 0, 280, 26) context:context size:size];
}
- (instancetype)initWithFrame:(NSRect)frame context:(LAContext *)context size:(NSUInteger)size {
    if (!context) {
        [self release];
        return nil;
    }
    self = [super initWithFrame:frame];
    if (!self) return nil;
    _context = [context retain];
    _controlSize = size;
    NSTextField *label = [[NSTextField alloc] initWithFrame:[self bounds]];
    [label setEditable:NO];
    [label setSelectable:NO];
    [label setBezeled:NO];
    [label setBordered:NO];
    [label setDrawsBackground:NO];
    [label setAutoresizingMask:NSViewWidthSizable | NSViewHeightSizable];
    [label setStringValue:@"Local authentication is unavailable."];
    [self addSubview:label];
    [label release];
    return self;
}
- (void)dealloc {
    [_context release];
    [super dealloc];
}
@end
