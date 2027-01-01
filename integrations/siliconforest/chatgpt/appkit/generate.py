"""Select the pinned Finch metadata and supported AppKit behavior."""
from pathlib import Path
import re
import sys

src = Path(sys.argv[1])
app = src / 'AppKit'
text = '\n'.join((app / (name + '.m')).read_text() for name in
                 ['NSAccessibilityConstants', 'NSApplication', 'NSTouchBar', 'NSWorkspace'])
text += (src / 'UIFoundation/NSConstants.m').read_text()
print('''// Sources from Finch AppKit and UIFoundation (MIT OR Apache-2.0).
#import <Foundation/Foundation.h>
#import <AppKit/NSTouchBar.h>
#import <dispatch/dispatch.h>
@class NSColor, NSUserInterfaceCompressionOptions;
@interface NSObject (SFAXRead)
- (BOOL)isAccessibilityElement;
- (NSArray *)accessibilityChildren;
@end
@interface NSGroupTouchBarItem : NSTouchBarItem
- (void)setGroupTouchBar:(NSTouchBar *)bar;
- (void)setPrefersEqualWidths:(BOOL)value;
@end
@interface NSCandidateListTouchBarItem : NSTouchBarItem @end
@interface NSColorSampler : NSObject @end
#pragma GCC visibility push(default)
''')
for name in Path(sys.argv[2]).read_text().splitlines():
    matches = re.findall(r'\b' + name + r'\s*=\s*@"([^"]+)";', text)
    if len(matches) != 1:
        raise ValueError(name)
    print('NSString *const %s = @"%s";' % (name, matches[0]))


def excerpt(file, start, end):
    raw = (app / (file + '.m')).read_text()
    pos = raw.index(start)
    return raw[pos:raw.index(end, pos) + len(end)]


print(excerpt('NSAccessibility', 'static BOOL\nignored(', '\n}'))
print(excerpt('NSAccessibility', 'NSArray *\nNSAccessibilityUnignoredChildren(', '\n}'))
print(excerpt('NSAccessibilityElement', '@interface NSAccessibilityRemoteUIElement', '@implementation NSAccessibilityRemoteUIElement\n+ (BOOL)isRemoteUIApp { return NO; }\n@end'))
for name in ['NSGroupTouchBarItem', 'NSCandidateListTouchBarItem']:
    print(excerpt('NSTouchBar', '@implementation ' + name, '\n@end')
          .replace('NSArray<NSTouchBarItem *> *', 'NSArray *')
          .replace('NSUserInterfaceLayoutDirection', 'NSInteger'))
print(excerpt('NSDraggingItem', '@implementation NSColorSampler', '\n@end'))
print('#pragma GCC visibility pop')
