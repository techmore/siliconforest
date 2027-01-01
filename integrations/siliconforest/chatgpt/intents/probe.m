// SPDX-License-Identifier: MIT
#import <Intents/Intents.h>
#include <stdio.h>

int main(void) {
    @autoreleasepool {
        INImage *image = [INImage imageWithImageData:[NSData dataWithBytes:"abc" length:3]];
        if (!image) return 1;
        INPersonHandle *handle = [[[INPersonHandle alloc] initWithValue:@"fixture" type:1] autorelease];
        if (handle.type != 1 || ![handle.value isEqualToString:@"fixture"]) return 2;
        INPerson *person = [[[INPerson alloc] initWithPersonHandle:handle nameComponents:nil
                    displayName:@"Example" image:image contactIdentifier:nil customIdentifier:nil] autorelease];
        if (![person.displayName isEqualToString:@"Example"]) return 3;
        INSendMessageIntent *intent = [[[INSendMessageIntent alloc]
            initWithRecipients:[NSArray arrayWithObject:person] outgoingMessageType:1 content:@"Test"
            speakableGroupName:nil conversationIdentifier:@"conversation" serviceName:@"Fixture"
            sender:person attachments:[NSArray array]] autorelease];
        if (intent.outgoingMessageType != 1 || ![intent.content isEqualToString:@"Test"] ||
            ![intent.sender.personHandle.value isEqualToString:@"fixture"] ||
            [intent.recipients count] != 1 || ![intent.serviceName isEqualToString:@"Fixture"] ||
            ![intent.conversationIdentifier isEqualToString:@"conversation"] || !intent.attachments) return 4;
        INInteraction *interaction = [[[INInteraction alloc] initWithIntent:intent response:nil] autorelease];
        interaction.direction = 1;
        if (interaction.direction != 1 || ![interaction.intent isKindOfClass:[INSendMessageIntent class]] ||
            ![interaction respondsToSelector:@selector(donateInteractionWithCompletion:)]) return 5;
        puts("Finch Intents: five classes, message values and interaction present, no donation attempted");
    }
    return 0;
}
