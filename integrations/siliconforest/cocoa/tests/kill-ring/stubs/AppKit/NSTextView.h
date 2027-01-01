/* SPDX-License-Identifier: MIT */
/* The part of NSTextView the kill commands use, over a plain string. Ivar names as in AppKit. */
#import <Foundation/Foundation.h>
@class NSLayoutManager, NSTextContainer, NSTextStorage, NSPasteboard;
@interface NSTextView : NSObject {
@public
    BOOL _killBufferIsAdditive, _isKilling, _lastChangeWasKill;
    BOOL editable, refuses;
    int changes;
    NSMutableString *text;
    NSRange selection;
    NSLayoutManager *layoutManager;
}
- initWithFrame:(NSRect)frame;
- (NSString *)string;
- (void)setString:(NSString *)string;
- (NSRange)selectedRange;
- (void)setSelectedRange:(NSRange)range;
- (BOOL)shouldChangeTextInRange:(NSRange)range replacementString:(NSString *)string;
- (void)didChangeText;
- (void)insertText:(id)string;
- (NSLayoutManager *)layoutManager;
- (NSTextStorage *)textStorage;
- (NSTextContainer *)textContainer;
@end
@interface NSTextView (commands)
- (void)deleteToBeginningOfLine:sender;
- (void)deleteToEndOfLine:sender;
- (void)deleteToBeginningOfParagraph:sender;
- (void)deleteToEndOfParagraph:sender;
- (void)yank:sender;
- (BOOL)killBufferIsAdditive;
- (void)setKillBufferAdditive:(BOOL)flag;
@end
