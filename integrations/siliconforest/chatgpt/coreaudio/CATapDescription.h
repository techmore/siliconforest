// SPDX-License-Identifier: MIT
#import <Foundation/Foundation.h>
typedef NSInteger CATapMuteBehavior;
@interface CATapDescription : NSObject
@property(copy) NSString *name, *deviceUID;
@property(copy) NSUUID *UUID;
@property(copy) NSArray *processes, *bundleIDs;
@property(copy) NSNumber *stream;
@property CATapMuteBehavior muteBehavior;
@property(getter=isMono) BOOL mono;
@property(getter=isExclusive) BOOL exclusive;
@property(getter=isMixdown) BOOL mixdown;
@property(getter=isPrivate, setter=setPrivate:) BOOL privateTap;
@property(getter=isProcessRestoreEnabled) BOOL processRestoreEnabled;
- (instancetype)initStereoMixdownOfProcesses:(NSArray *)processes;
- (instancetype)initStereoGlobalTapButExcludeProcesses:(NSArray *)processes;
@end
