// SPDX-License-Identifier: MIT
// Read-only certificate details. Never grant trust or edit the keychain.
#import <Foundation/Foundation.h>
#import <AppKit/NSPanel.h>
#import <AppKit/NSApplication.h>
#import <AppKit/NSTextField.h>
#import <AppKit/NSButton.h>
#import <Security/SecCertificate.h>
// Declared in the pinned Security/SecCertificatePriv.h.
extern CFStringRef SecCertificateCopyIssuerSummary(SecCertificateRef);

@interface SFCertificatePanel : NSPanel {
    NSTextField *_details;
}
@end

@implementation SFCertificatePanel
- (id)init {
    self = [super initWithContentRect:NSMakeRect(0, 0, 540, 268)
                           styleMask:NSTitledWindowMask backing:NSBackingStoreBuffered defer:YES];
    if (!self) return nil;
    [self setTitle:@"Certificate details (read only)"];
    _details = [[NSTextField alloc] initWithFrame:NSMakeRect(16, 60, 508, 190)];
    [_details setEditable:NO];
    [_details setSelectable:YES];
    [[self contentView] addSubview:_details];
    [_details release];
    NSButton *button = [[NSButton alloc] initWithFrame:NSMakeRect(424, 12, 100, 36)];
    [button setTitle:@"Close"];
    [button setTarget:self];
    [button setAction:@selector(closeDetails:)];
    [[self contentView] addSubview:button];
    [button release];
    return self;
}

- (void)closeDetails:(id)sender {
    [[self retain] autorelease];
    [NSApp endSheet:self returnCode:NSCancelButton];
    [self orderOut:sender];
}

- (void)beginSheetForWindow:(NSWindow *)window modalDelegate:(id)delegate
             didEndSelector:(SEL)selector contextInfo:(void *)context
               certificates:(NSArray *)certificates showGroup:(BOOL)group {
    NSMutableString *text = [NSMutableString stringWithString:@"Trust has not been evaluated.\n"];
    NSUInteger count = [certificates count];
    if (!count) [text appendString:@"No certificate provided."];
    for (NSUInteger i = 0; i < count && (group || !i); i++) {
        SecCertificateRef cert = (SecCertificateRef)[certificates objectAtIndex:i];
        if (!cert || CFGetTypeID(cert) != SecCertificateGetTypeID()) {
            [text appendString:@"Invalid certificate.\n"];
            continue;
        }
        CFStringRef subject = SecCertificateCopySubjectSummary(cert);
        CFStringRef issuer = SecCertificateCopyIssuerSummary(cert);
        [text appendFormat:@"\nSubject: %@\nIssuer: %@\n",
              (NSString *)subject ?: @"Unavailable", (NSString *)issuer ?: @"Unavailable"];
        if (issuer) CFRelease(issuer);
        if (subject) CFRelease(subject);
    }
    [_details setStringValue:text];
    [NSApp beginSheet:self modalForWindow:window modalDelegate:delegate
       didEndSelector:selector contextInfo:context];
}
@end
