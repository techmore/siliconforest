// SPDX-License-Identifier: MIT
// Additional Finch generator declarations for Codex Framework 159.
@interface INPersonHandle (SFShortHandle)
- (instancetype)initWithValue:(NSString *)value type:(INPersonHandleType)type;
@end

@interface INSendMessageIntent : INIntent <NSCopying, NSSecureCoding>
@property(copy) NSArray *recipients;
@property NSInteger outgoingMessageType;
@property(copy) NSString *content;
@property(copy) INSpeakableString *speakableGroupName;
@property(copy) NSString *conversationIdentifier;
@property(copy) NSString *serviceName;
@property(copy) INPerson *sender;
@property(copy) NSArray *attachments;
- (instancetype)initWithRecipients:(NSArray *)recipients
               outgoingMessageType:(NSInteger)outgoingMessageType
                           content:(NSString *)content
                speakableGroupName:(INSpeakableString *)speakableGroupName
            conversationIdentifier:(NSString *)conversationIdentifier
                       serviceName:(NSString *)serviceName
                            sender:(INPerson *)sender
                       attachments:(NSArray *)attachments;
@end
