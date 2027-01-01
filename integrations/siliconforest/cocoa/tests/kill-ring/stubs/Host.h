/* SPDX-License-Identifier: MIT */
#import <Foundation/NSBundle.h>
#import <Foundation/NSException.h>
#import <Foundation/NSThread.h>
static inline int pthread_main_np(void) { return [NSThread isMainThread]; }
