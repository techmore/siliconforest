# Run in the unpacked, pinned Filer tree. Keep upstream notices in each slice.
set -eu
cp Core/{GWFolderListing,GWNavigationHistory}.{h,m} Core/GWHiddenPolicy.h .
sed '/@implementation GWHiddenPolicy/,$d; /#import "GWSettings.h"/d; /#import "GWSort.h"/d' Core/GWHiddenPolicy.m > GWHiddenPolicy.m
sed -n '1,4p;16p;21,26p' Core/GWItem.h > GWItem.h
cat >> GWItem.h <<'HEADER'
@interface GWItem : NSObject
- (NSString *)name;
- (GWItemKind)kind;
@end
NSComparisonResult GWCompareNames(NSString *, NSString *);
HEADER
sed -n '1,9p;51,72p' Core/GWItemPrivate.h > GWItemPrivate.h
echo '@end' >> GWItemPrivate.h

# Listing fields and accessors only. The desktop's lazy metadata, launcher
# and decoration code aren't needed for a read-only list.
sed -n '1,4p; /#import "GWItemPrivate.h"/p;469,474p;495,498p;504,505p;511p;542,558p;601,624p' Core/GWItem.m > GWItem.m
sed -i 's/_folder = folder;/_folder = [folder retain];/;s/_name = name;/_name = [name retain];/' GWItem.m
cat >> GWItem.m <<'IMPL'
- (void)dealloc {
  [_name release];
  [_folder release];
  [super dealloc];
}
@end
@implementation GWItemFolder {
  NSString *_path;
  unsigned long long _device;
}
- (instancetype)initWithPath:(NSString *)path device:(unsigned long long)device {
  if ((self = [super init])) {
    _path = [path copy];
    _device = device;
  }
  return self;
}
- (void)dealloc {
  [_path release];
  [super dealloc];
}
@end
IMPL

# Upstream assumes ARC. Balance ownership on SiliconForest's MRC runtime.
sed -i '/\[sidecars addObject:owner\];/a\          [owner release];
s/addObject:\[\[GWItem/addObject:[[[GWItem/
s/== '\''\.'\''\]\];/== '\''.'\''] autorelease]];/
 /dotName:raw/a\    [name release];
 /closedir(directory);/a\  [shared release];
' GWFolderListing.m
sed -i '/^@end/i- (void)dealloc { [_items release]; [super dealloc]; }' GWNavigationHistory.m
sed -n '1,4p; /#import "GWItem.h"/p; 12,179p' Core/GWSort.m |
  sed '/GWItemReads.folds++/d;s/\[name copy\]/[[name copy] autorelease]/' > GWSort.m
