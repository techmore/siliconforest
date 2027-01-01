// SPDX-License-Identifier: MIT
// In-process activity values following Finch's NSAccessoryClasses.m.
// The guest may have no NSItemProvider implementation. In that case
// keep the shared item/title and return no image or icon provider.
#import <Foundation/Foundation.h>
#import <AppKit/NSImage.h>

@interface NSObject (SFActivityProvider)
- (id)initWithItem:(id)item typeIdentifier:(NSString *)type;
@end

@interface NSPreviewRepresentingActivityItem : NSObject
- (instancetype)initWithItem:(id)item title:(NSString *)title imageProvider:(id)image iconProvider:(id)icon;
@end

static id SFImageProvider(NSImage *image) {
    Class provider = NSClassFromString(@"NSItemProvider");
    if (!provider || !image ||
        ![provider instancesRespondToSelector:@selector(initWithItem:typeIdentifier:)]) return nil;
    NSData *data = [image TIFFRepresentation];
    return data ? [[[provider alloc] initWithItem:data typeIdentifier:@"public.tiff"] autorelease] : nil;
}

@implementation NSPreviewRepresentingActivityItem {
    id _item, _image, _icon;
    NSString *_title;
}
- (instancetype)initWithItem:(id)item title:(NSString *)title image:(NSImage *)image icon:(NSImage *)icon {
    return [self initWithItem:item title:title imageProvider:SFImageProvider(image) iconProvider:SFImageProvider(icon)];
}
- (instancetype)initWithItem:(id)item title:(NSString *)title imageProvider:(id)image iconProvider:(id)icon {
    if ((self = [super init])) {
        _item = [item retain];
        _title = [title copy];
        _image = [image retain];
        _icon = [icon retain];
    }
    return self;
}
- (id)item { return _item; }
- (NSString *)title { return _title; }
- (id)imageProvider { return _image; }
- (id)iconProvider { return _icon; }
- (void)dealloc {
    [_item release];
    [_title release];
    [_image release];
    [_icon release];
    [super dealloc];
}
@end
