// SPDX-License-Identifier: MIT
#include <stdio.h>
@interface AVSpeechSynthesizer : NSObject
- (BOOL)isSpeaking;
- (BOOL)isPaused;
- (BOOL)continueSpeaking;
@end
int main(void) {
    @autoreleasepool {
        NSArray *voices = [AVSpeechSynthesisVoice speechVoices];
        if (!voices || voices.count || [AVSpeechSynthesisVoice voiceWithLanguage:@"en-US"] ||
            [AVSpeechSynthesisVoice voiceWithIdentifier:@"unknown"]) return 1;
        AVSpeechUtterance *u = [AVSpeechUtterance speechUtteranceWithString:@"test"];
        if (![u.speechString isEqual:@"test"] || u.rate != AVSpeechUtteranceDefaultSpeechRate) return 2;
        u.rate = 9; u.volume = -1;
        if (u.rate != AVSpeechUtteranceMaximumSpeechRate || u.volume != 0) return 3;
        AVSpeechSynthesizer *s = [[[AVSpeechSynthesizer alloc] init] autorelease];
        if (!s || [s isSpeaking] || [s isPaused] || [s continueSpeaking]) return 4;
        puts("AVFAudio PASS: no voices, utterance values preserved, no speech engine");
    }
    return 0;
}
