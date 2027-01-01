// SPDX-License-Identifier: MIT
#import <Foundation/Foundation.h>
extern const float AVSpeechUtteranceDefaultSpeechRate, AVSpeechUtteranceMinimumSpeechRate, AVSpeechUtteranceMaximumSpeechRate;
typedef NSInteger AVSpeechSynthesisVoiceQuality, AVSpeechSynthesisVoiceGender;
typedef NSUInteger AVSpeechSynthesisVoiceTraits;
@interface AVSpeechSynthesisVoice : NSObject
+ (NSArray *)speechVoices;
+ (instancetype)voiceWithLanguage:(NSString *)language;
+ (instancetype)voiceWithIdentifier:(NSString *)identifier;
@end
@interface AVSpeechUtterance : NSObject <NSCopying>
+ (instancetype)speechUtteranceWithString:(NSString *)string;
- (instancetype)initWithString:(NSString *)string;
- (instancetype)initWithAttributedString:(NSAttributedString *)string;
- (instancetype)initWithSSMLRepresentation:(NSString *)string;
@property(retain) AVSpeechSynthesisVoice *voice;
@property(readonly) NSString *speechString;
@property float rate, volume, pitchMultiplier;
@end
