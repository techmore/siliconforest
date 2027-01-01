#import <Foundation/NSObject.h>
#import <Foundation/NSURL.h>

@interface SFUniversalLink : NSObject
- (instancetype)initWithWebpageURL:(NSURL *)url;
- (NSURL *)applicationURL;
- (NSURL *)webpageURL;
@end
