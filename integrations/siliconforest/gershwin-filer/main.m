// SiliconForest AppKit front end for the Gershwin Filer Core.
#import <AppKit/AppKit.h>
#import "GWFolderListing.h"
#import "GWItem.h"
#import "GWNavigationHistory.h"


@interface Filer : NSObject <NSTableViewDataSource> {
    NSWindow *window;
    NSTableView *table;
    NSTextField *status;
    NSButton *back, *forward;
    GWNavigationHistory *history;
    NSArray *rows;
}
@end

@implementation Filer
- (NSInteger)numberOfRowsInTableView:(NSTableView *)view
{
    return [rows count];
}

- (id)tableView:(NSTableView *)view objectValueForTableColumn:(NSTableColumn *)column
            row:(NSInteger)row
{
    if ((NSUInteger)row >= [rows count]) return nil;
    GWItem *item = [rows objectAtIndex:row];
    if ([[column identifier] isEqual:@"Name"]) return [item name];
    switch ([item kind]) {
        case GWItemKindFolder: return @"Folder";
        case GWItemKindSymbolicLink: return @"Link";
        case GWItemKindFile: return @"File";
        default: return @"Other";
    }
}

- (void)showFolder:(NSString *)path position:(NSInteger)position
{
    NSArray *items = [GWFolderListing itemsInFolder:path];
    if (!items) {
        [status setStringValue:[NSString stringWithFormat:@"Cannot read %@", path]];
        return;
    }
    if (position == NSNotFound)
        [history addItem:path maxCount:GWNavigationHistoryDefaultLimit];
    else
        [history setPosition:position];
    [back setEnabled:[history canGoBack]];
    [forward setEnabled:[history canGoForward]];
    [table deselectAll:nil];
    [rows release];
    rows = [[items sortedArrayUsingComparator:^NSComparisonResult(id a, id b) {
        return GWCompareNames([(GWItem *)a name], [(GWItem *)b name]);
    }] retain];
    [window setTitle:[NSString stringWithFormat:@"Filer  —  %@", path]];
    [status setStringValue:[NSString stringWithFormat:@"%lu items    •    Double-click a folder to browse", (unsigned long)[rows count]]];
    [table reloadData];
    if ([rows count]) [table scrollRowToVisible:0];
}

- (void)step:(id)sender
{
    NSInteger next = [history positionAfterStep:sender == back ? -1 : 1];
    if (next != NSNotFound)
        [self showFolder:[[history items] objectAtIndex:next] position:next];
}

- (void)up:(id)sender
{
    NSString *parent = [[history currentItem] stringByDeletingLastPathComponent];
    [self showFolder:[parent length] ? parent : @"/" position:NSNotFound];
}

- (void)reload:(id)sender
{
    [self showFolder:[history currentItem] ?: @"/" position:NSNotFound];
}

- (void)open:(id)sender
{
    NSInteger row = [table selectedRow];
    if ((NSUInteger)row >= [rows count]) return;
    GWItem *item = [rows objectAtIndex:row];
    NSString *path = [[history currentItem] stringByAppendingPathComponent:[item name]];
    BOOL folder = NO;
    if ([[NSFileManager defaultManager] fileExistsAtPath:path isDirectory:&folder] && folder)
        [self showFolder:path position:NSNotFound];
    else
        [status setStringValue:path];
}

- (NSButton *)button:(NSString *)title x:(CGFloat)x action:(SEL)action
{
    NSButton *button = [[[NSButton alloc] initWithFrame:NSMakeRect(x, 380, 94, 28)] autorelease];
    [button setTitle:title];
    [button setTarget:self];
    [button setAction:action];
    [[window contentView] addSubview:button];
    return button;
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification
{
    history = [GWNavigationHistory new];
    window = [[NSWindow alloc] initWithContentRect:NSMakeRect(100, 100, 580, 420)
        styleMask:NSTitledWindowMask | NSClosableWindowMask | NSMiniaturizableWindowMask
        backing:NSBackingStoreBuffered defer:NO];
    [window setDelegate:self];
    back = [self button:@"Back" x:12 action:@selector(step:)];
    forward = [self button:@"Forward" x:110 action:@selector(step:)];
    [self button:@"Up" x:208 action:@selector(up:)];
    [self button:@"Reload" x:306 action:@selector(reload:)];
    [self button:@"Open" x:474 action:@selector(open:)];

    status = [[NSTextField alloc] initWithFrame:NSMakeRect(12, 6, 556, 22)];
    [status setEditable:NO];
    [status setBordered:NO];
    [status setDrawsBackground:NO];
    [[window contentView] addSubview:status];

    NSScrollView *scroll = [[NSScrollView alloc] initWithFrame:NSMakeRect(12, 34, 556, 338)];
    [scroll setHasVerticalScroller:YES];
    table = [[NSTableView alloc] initWithFrame:NSMakeRect(0, 0, 532, 338)];
    for (NSString *name in [NSArray arrayWithObjects:@"Name", @"Kind", nil]) {
        NSTableColumn *column = [[NSTableColumn alloc] initWithIdentifier:name];
        [[column headerCell] setStringValue:name];
        [column setWidth:[name isEqual:@"Name"] ? 408 : 110];
        [column setEditable:NO];
        [table addTableColumn:column];
        [column release];
    }
    [table setDataSource:self];
    [table setTarget:self];
    [table setDoubleAction:@selector(open:)];
    [scroll setDocumentView:table];
    [[window contentView] addSubview:scroll];
    [scroll release];
    [self reload:nil];
    [window center];
    [window makeKeyAndOrderFront:nil];
}

- (void)windowWillClose:(NSNotification *)notification
{
    [NSApp terminate:nil];
}
@end

int main(void)
{
    @autoreleasepool {
        NSApplication *app = [NSApplication sharedApplication];
        Filer *delegate = [Filer new];
        [app setDelegate:delegate];
        [app run];
        [delegate release];
    }
    return 0;
}
