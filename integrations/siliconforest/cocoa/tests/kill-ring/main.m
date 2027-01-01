/* SPDX-License-Identifier: MIT */
/* Runs AppKit's own kill ring, NSTextView kill commands, secure text view, key binding and
   pasteboard sources on the build host (../../build-kill-ring-test.nix). This file plays what
   surrounds them: a text view over a plain string and a compositor that holds a selection. It
   shows nothing about windows, key events from a keyboard or the layout manager's lines. */
#import <AppKit/NSSecureTextView.h>
#import <AppKit/NSSecureLayoutManager.h>
#import <AppKit/NSTextStorage.h>
#import <AppKit/NSTextView_killRing.h>
#import <AppKit/NSApplication.h>
#import <AppKit/NSEvent.h>
#import <AppKit/NSKeyboardBinding.h>
#import <AppKit/NSKeyboardBindingManager.h>
#import <AppKit/NSPasteboard.h>
#import <WindowServer/rpc.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// as Chromium and WebKit declare them (no header of ours: this is the ABI they bind)
void _NSInitializeKillRing(void);
void _NSAppendToKillRing(NSString *);
void _NSPrependToKillRing(NSString *);
NSString *_NSYankFromKillRing(void);
void _NSNewKillRingSequence(void);
void _NSSetKillRingToYankedState(void);

static int failures, checks;
#define CHECK(ok) do { checks++; if (!(ok)) { failures++; printf("FAIL line %d: %s\n", __LINE__, #ok); } } while (0)
#define SAME(value, expected) do { NSString *actualString = (value), *expectedString = (expected); checks++; \
    if (![actualString isEqualToString:expectedString]) { failures++; \
        printf("FAIL line %d: %s is \"%s\", not \"%s\"\n", __LINE__, #value, [actualString UTF8String], [expectedString UTF8String]); } } while (0)

/* ---- the text view around the kill commands ---- */

@implementation NSLayoutManager
- (void)addTextContainer:container {}
- (NSRange)_softLineRangeForCharacterAtIndex:(unsigned)location { return line; }
@end
@implementation NSSecureLayoutManager
- (void)setEchosBullets:(BOOL)flag {}
@end
@implementation NSTextStorage
- (void)addLayoutManager:manager {}
- (void)removeLayoutManager:manager {}
@end

@implementation NSTextView
- initWithFrame:(NSRect)frame {
    text = [[NSMutableString alloc] init];
    layoutManager = [[NSLayoutManager alloc] init];
    editable = YES;
    return self;
}
- (NSString *)string { return [[text copy] autorelease]; }
- (NSRange)selectedRange { return selection; }
- (void)setSelectedRange:(NSRange)range { selection = range; [self _selectionWasSetForKillRing]; }
- (void)_replaceCharactersInRange:(NSRange)range withString:(id)string {
    [text replaceCharactersInRange:range withString:string];
    [self setSelectedRange:NSMakeRange(range.location + [string length], 0)];
}
- (void)setString:(NSString *)string {
    [self _replaceCharactersInRange:NSMakeRange(0, [text length]) withString:string];
}
- (BOOL)shouldChangeTextInRange:(NSRange)range replacementString:(NSString *)string { return editable && !refuses; }
- (void)didChangeText { changes++; }
- (void)insertText:(id)string {
    if (![self shouldChangeTextInRange:selection replacementString:string]) return;
    [self _replaceCharactersInRange:selection withString:string];
    [self didChangeText];
}
- (NSLayoutManager *)layoutManager { return layoutManager; }
- (NSTextStorage *)textStorage { return nil; }
- (NSTextContainer *)textContainer { return nil; }
@end

static id view(Class class, NSString *string, NSUInteger caret) {
    NSTextView *v = [[[class alloc] initWithFrame:NSZeroRect] autorelease];
    [v setString:string];
    [v setSelectedRange:NSMakeRange(caret, 0)];
    return v;
}
#define VIEW(string, caret) ((NSTextView *)view([NSTextView class], string, caret))

/* ---- the compositor ---- */

NSString *const NSEventTrackingRunLoopMode = @"NSEventTrackingRunLoopMode";
NSString *const NSModalPanelRunLoopMode = @"NSModalPanelRunLoopMode";
static unsigned generation;
static const char *otherClientsText;
int _windowServerSetSelection(const char *const *types, int count, WSSelectionSendHandler handler) { return 1; }
int _windowServerSelectionIsOurs(void) { return otherClientsText == NULL; }
unsigned _windowServerSelectionGeneration(void) { return generation; }
int _windowServerCopySelectionMimeTypes(char ***out) {
    *out = malloc(sizeof(char *));
    (*out)[0] = strdup("text/plain;charset=utf-8");
    return 1;
}
void *_windowServerReadSelection(const char *type, size_t *length) {
    *length = strlen(otherClientsText);
    return strdup(otherClientsText);
}
int _windowServerCopyDragMimeTypes(char ***out, uint32_t *actions) { *out = NULL; return 0; }
void *_windowServerReadDrag(const char *type, size_t *length) { *length = 0; return NULL; }

/* ---- the tests ---- */

// the calls a browser's editor makes
static void testRing(void) {
    SAME(_NSYankFromKillRing(), @"");
    _NSInitializeKillRing();
    SAME(_NSYankFromKillRing(), @"");

    _NSNewKillRingSequence();
    _NSAppendToKillRing(@"two ");
    _NSAppendToKillRing(@"three");
    _NSPrependToKillRing(@"one ");
    SAME(_NSYankFromKillRing(), @"one two three");

    _NSInitializeKillRing(); // a second client in the process
    SAME(_NSYankFromKillRing(), @"one two three");

    _NSSetKillRingToYankedState();
    SAME(_NSYankFromKillRing(), @"one two three"); // yanking again
    _NSAppendToKillRing(nil);
    _NSPrependToKillRing(@"");
    SAME(_NSYankFromKillRing(), @"one two three"); // killing nothing loses nothing
    _NSPrependToKillRing(@"new");
    SAME(_NSYankFromKillRing(), @"new");

    _NSNewKillRingSequence();
    SAME(_NSYankFromKillRing(), @"new");
    NSMutableString *mutable = [NSMutableString stringWithString:@"caf\u00e9 \U0001F600"];
    _NSAppendToKillRing(mutable);
    NSString *yanked = _NSYankFromKillRing();
    [mutable setString:@"changed"];
    _NSAppendToKillRing(@"!");
    SAME(yanked, @"caf\u00e9 \U0001F600"); // the caller's string does not follow the ring
    SAME(_NSYankFromKillRing(), @"caf\u00e9 \U0001F600!");
}

static void testParagraphs(void) {
    NSTextView *v = VIEW(@"alpha\nbeta", 2);
    [v deleteToEndOfParagraph:nil];
    SAME([v string], @"al\nbeta");
    [v deleteToEndOfParagraph:nil]; // the separator, as on macOS
    SAME([v string], @"albeta");
    [v deleteToEndOfParagraph:nil]; // all of the last paragraph: the old code left its last character
    SAME([v string], @"al");
    CHECK(v->changes == 3);
    [v deleteToEndOfParagraph:nil]; // the end of the text: the old code's length wrapped round
    SAME([v string], @"al");
    CHECK(v->changes == 3);
    [v yank:nil];
    SAME([v string], @"alpha\nbeta"); // one sequence, in the text's order
    CHECK(NSEqualRanges([v selectedRange], NSMakeRange(10, 0)));
    [v yank:nil];
    SAME([v string], @"alpha\nbetapha\nbeta");

    v = VIEW(@"one\r\ntwo", 3);
    [v deleteToEndOfParagraph:nil];
    SAME([v string], @"onetwo"); // both characters of the separator
    v = VIEW(@"", 0);
    [v deleteToEndOfParagraph:nil];
    [v deleteToBeginningOfParagraph:nil];
    SAME([v string], @"");

    v = VIEW(@"one\ntwo three", 7);
    [v deleteToBeginningOfParagraph:nil];
    SAME([v string], @"one\n three");
    SAME(_NSYankFromKillRing(), @"two");
}

static void testLinesAndDirection(void) {
    NSTextView *v = VIEW(@"first second", 6);
    v->layoutManager->line = NSMakeRange(0, 12);
    [v deleteToBeginningOfLine:nil];
    SAME([v string], @"second");
    v->layoutManager->line = NSMakeRange(0, 6);
    [v deleteToEndOfLine:nil];
    SAME([v string], @"");
    [v yank:nil];
    SAME([v string], @"first second");

    v = VIEW(@"abcdef", 4); // backward kills in one sequence keep the text's order
    [v setSelectedRange:NSMakeRange(2, 2)];
    [v deleteToBeginningOfLine:nil];
    [v deleteToBeginningOfParagraph:nil];
    SAME([v string], @"ef");
    SAME(_NSYankFromKillRing(), @"abcd");

    v = VIEW(@"abc", 1); // a line the layout manager places elsewhere deletes nothing
    v->layoutManager->line = NSMakeRange(3, 0);
    [v deleteToBeginningOfLine:nil];
    v->layoutManager->line = NSMakeRange(0, 0);
    [v deleteToEndOfLine:nil];
    SAME([v string], @"abc");
}

static void testSequences(void) {
    NSTextView *v = VIEW(@"one\ntwo\nthree", 0), *other = VIEW(@"other", 0);
    [v deleteToEndOfParagraph:nil];
    [v setSelectedRange:NSMakeRange(1, 0)]; // moving the insertion point
    [v deleteToEndOfParagraph:nil];
    SAME(_NSYankFromKillRing(), @"two");
    [v insertText:@"x"]; // typing
    [v deleteToEndOfParagraph:nil];
    SAME(_NSYankFromKillRing(), @"\n");
    [other deleteToEndOfParagraph:nil]; // another view
    SAME(_NSYankFromKillRing(), @"other");
    [v yank:nil]; // killed there, yanked here
    SAME([v string], @"\nxotherthree");
    [v deleteToEndOfParagraph:nil]; // after a yank
    SAME(_NSYankFromKillRing(), @"three");

    v = VIEW(@"keep me", 0);
    v->refuses = YES; // the delegate said no
    [v deleteToEndOfParagraph:nil];
    v->refuses = NO;
    v->editable = NO;
    [v deleteToEndOfParagraph:nil];
    SAME([v string], @"keep me");
    SAME(_NSYankFromKillRing(), @"three");
    CHECK(v->changes == 0);

    v = VIEW(@"one\ntwo", 0);
    [v setKillBufferAdditive:YES];
    CHECK([v killBufferIsAdditive]);
    [v deleteToEndOfParagraph:nil];
    [v setSelectedRange:NSMakeRange(1, 0)];
    [v deleteToEndOfParagraph:nil];
    SAME(_NSYankFromKillRing(), @"onetwo"); // adds up across moves
    [v yank:nil];
    [v setSelectedRange:NSMakeRange(0, 0)];
    [v deleteToEndOfParagraph:nil];
    SAME(_NSYankFromKillRing(), @"\n"); // until a yank
}

static void testPasswords(void) {
    _NSNewKillRingSequence();
    _NSAppendToKillRing(@"public");
    NSTextView *v = view([NSSecureTextView class], @"hunter2", 3);
    [v deleteToEndOfParagraph:nil];
    SAME([v string], @"hun");
    [v deleteToBeginningOfParagraph:nil];
    SAME([v string], @"");
    SAME(_NSYankFromKillRing(), @"public");
}

static NSString *binding(NSKeyboardBindingManager *manager, NSString *key, unsigned flags) {
    return [[[manager keyBindingWithString:key modifierFlags:flags] selectorNames] componentsJoinedByString:@" "];
}

static void testKeys(const char *table) {
    NSDictionary *keys = [NSDictionary dictionaryWithContentsOfFile:[NSString stringWithUTF8String:table]];
    NSKeyboardBindingManager *manager = [[[NSKeyboardBindingManager alloc] initWithDictionary:keys] autorelease];
    CHECK([keys count] > 50);
    SAME(binding(manager, @"k", NSControlKeyMask), @"deleteToEndOfParagraph:");
    SAME(binding(manager, @"y", NSControlKeyMask), @"yank:");
    CHECK(binding(manager, @"k", 0) == nil);
    CHECK(binding(manager, @"k", NSCommandKeyMask) == nil);
    SAME(binding(manager, @"a", NSControlKeyMask), @"selectAll:"); // unchanged

    NSTextView *v = VIEW(@"type here", 4);
    [v performSelector:NSSelectorFromString(binding(manager, @"k", NSControlKeyMask)) withObject:nil];
    SAME([v string], @"type");
    [v performSelector:NSSelectorFromString(binding(manager, @"y", NSControlKeyMask)) withObject:nil];
    SAME([v string], @"type here");
}

static void testPasteboards(void) {
    CHECK([NSPasteboard pasteboardWithName:NSPasteboardNameGeneral] == [NSPasteboard generalPasteboard]);
    CHECK([NSPasteboard pasteboardWithName:NSPasteboardNameDrag] == [NSPasteboard pasteboardWithName:NSDragPboard]);
    CHECK([NSPasteboard pasteboardWithName:NSPasteboardNameFind] == [NSPasteboard pasteboardWithName:NSFindPboard]);
    CHECK([NSPasteboard pasteboardWithName:NSPasteboardNameFont] == [NSPasteboard pasteboardWithName:NSFontPboard]);
    CHECK([NSPasteboard pasteboardWithName:NSPasteboardNameRuler] == [NSPasteboard pasteboardWithName:NSRulerPboard]);
    NSSet *names = [NSSet setWithObjects:NSPasteboardNameGeneral, NSPasteboardNameDrag, NSPasteboardNameFind,
                                         NSPasteboardNameFont, NSPasteboardNameRuler, nil];
    CHECK([names count] == 5);

    // the named general board is the one that follows the compositor's selection, the drag board does not
    otherClientsText = "from another application";
    generation++;
    SAME([[NSPasteboard pasteboardWithName:NSPasteboardNameGeneral] stringForType:NSPasteboardTypeString],
         @"from another application");
    CHECK([[NSPasteboard pasteboardWithName:NSPasteboardNameDrag] stringForType:NSPasteboardTypeString] == nil);

    NSPasteboard *drag = [NSPasteboard pasteboardWithName:NSPasteboardNameDrag];
    [drag declareTypes:[NSArray arrayWithObject:NSPasteboardTypeString] owner:nil];
    [drag setString:@"dragged" forType:NSPasteboardTypeString];
    SAME([[NSPasteboard pasteboardWithName:NSDragPboard] stringForType:NSPasteboardTypeString], @"dragged");
}

int main(int argc, char **argv) {
    NSAutoreleasePool *pool = [[NSAutoreleasePool alloc] init];
    if (argc != 2) {
        fprintf(stderr, "usage: %s StandardKeyBindings.keyBindings\n", argv[0]);
        return 2;
    }
    testRing();
    testParagraphs();
    testLinesAndDirection();
    testSequences();
    testPasswords();
    testKeys(argv[1]);
    testPasteboards();
    [pool drain];
    printf("kill ring: %d checks, %d failures\n", checks, failures);
    return failures != 0;
}
