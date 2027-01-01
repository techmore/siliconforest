// SPDX-License-Identifier: MIT
#import <Foundation/Foundation.h>
#import <AppKit/NSTouchBar.h>
#import <AppKit/NSKillRing.h>
#include <stdio.h>

extern NSString *const NSAccessibilitySearchDirectionPrevious;
extern NSString *const NSDocumentTypeDocumentAttribute;
extern NSString *const NSHTMLTextDocumentType;
extern NSString *const NSPasteboardNameDrag;
extern NSString *const NSPasteboardNameGeneral;
extern NSArray *NSAccessibilityUnignoredChildren(NSArray *);
@interface NSAccessibilityRemoteUIElement : NSObject
+ (BOOL)isRemoteUIApp;
@end
@interface NSCandidateListTouchBarItem : NSTouchBarItem
- (NSArray *)candidates;
- (void)setCandidates:(NSArray *)values forSelectedRange:(NSRange)r inString:(NSString *)s;
- (BOOL)isCandidateListVisible;
@end
@interface NSGroupTouchBarItem : NSTouchBarItem
+ (instancetype)groupItemWithIdentifier:(NSString *)key items:(NSArray *)items;
- (NSTouchBar *)groupTouchBar;
@end
@interface NSPreviewRepresentingActivityItem : NSObject
- (instancetype)initWithItem:(id)item title:(NSString *)title imageProvider:(id)image iconProvider:(id)icon;
- (id)item;
- (NSString *)title;
@end
@interface SFContainer : NSObject @end
@implementation SFContainer
- (BOOL)isAccessibilityElement { return NO; }
- (NSArray *)accessibilityChildren { return @[@"leaf"]; }
@end

int main(void) {
    @autoreleasepool {
        if (![NSAccessibilitySearchDirectionPrevious isEqual:@"AXDirectionPrevious"] ||
            ![NSDocumentTypeDocumentAttribute isEqual:@"DocumentType"] ||
            ![NSHTMLTextDocumentType isEqual:@"NSHTML"] ||
            ![NSPasteboardNameGeneral length] || ![NSPasteboardNameDrag length]) return 1;
        if ([NSAccessibilityRemoteUIElement isRemoteUIApp] ||
            ![NSAccessibilityUnignoredChildren(@[[[[SFContainer alloc] init] autorelease]]) isEqual:@[@"leaf"]]) return 2;
        _NSInitializeKillRing();
        _NSNewKillRingSequence();
        _NSAppendToKillRing(@"first");
        _NSAppendToKillRing(@" second");
        if (![_NSYankFromKillRing() isEqual:@"first second"]) return 3;
        _NSSetKillRingToYankedState();
        _NSAppendToKillRing(@"fresh");
        if (![_NSYankFromKillRing() isEqual:@"fresh"]) return 4;
        NSCandidateListTouchBarItem *candidate = [[NSCandidateListTouchBarItem alloc] initWithIdentifier:@"test"];
        [candidate setCandidates:@[@"a"] forSelectedRange:NSMakeRange(0, 1) inString:@"a"];
        if (![[candidate candidates] isEqual:@[@"a"]] || [candidate isCandidateListVisible]) return 5;
        NSGroupTouchBarItem *group = [NSGroupTouchBarItem groupItemWithIdentifier:@"group" items:@[candidate]];
        if (![[[group groupTouchBar] defaultItemIdentifiers] isEqual:@[@"test"]]) return 6;
        NSPreviewRepresentingActivityItem *share = [[NSPreviewRepresentingActivityItem alloc]
            initWithItem:@"payload" title:@"title" imageProvider:nil iconProvider:nil];
        if (![[share item] isEqual:@"payload"] || ![[share title] isEqual:@"title"]) return 7;
        [candidate release];
        [share release];
        puts("AppKit metadata, AX descendants, kill ring, activity values and hidden Touch Bar items passed");
    }
    return 0;
}
