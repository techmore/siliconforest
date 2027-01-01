// SPDX-License-Identifier: MIT
// Class identities for controller profile checks. No virtual gamepads.
// The companion GameController returns an empty controller list in this VM.
#import <Foundation/Foundation.h>

@interface GCPhysicalInputProfile : NSObject @end
@interface GCExtendedGamepad : GCPhysicalInputProfile @end
@interface GCDualShockGamepad : GCExtendedGamepad @end
@interface GCDualSenseGamepad : GCExtendedGamepad @end
@interface GCXboxGamepad : GCExtendedGamepad @end

@implementation GCPhysicalInputProfile
+ (instancetype)allocWithZone:(NSZone *)zone { return nil; }
+ (instancetype)alloc { return nil; }
+ (instancetype)new { return nil; }
@end
@implementation GCExtendedGamepad @end
@implementation GCDualShockGamepad @end
@implementation GCDualSenseGamepad @end
@implementation GCXboxGamepad @end
