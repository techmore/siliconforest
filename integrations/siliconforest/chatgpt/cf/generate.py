"""Select only the missing Codex symbols from the release's Finch sources."""
from pathlib import Path
import re
import sys

src = Path(sys.argv[1])
constants = (src / 'NSConstants_Finch.c').read_text()
print('''// Copyright (c) 2026 The Finch Project contributors.
// SPDX-License-Identifier: MIT OR Apache-2.0
#import <Foundation/Foundation.h>
#import <CoreFoundation/CoreFoundation.h>''')
for key in ('NSURLContentTypeKey', 'NSURLFileSizeKey', 'NSURLHasHiddenExtensionKey',
            'NSURLIsExcludedFromBackupKey', 'NSURLQuarantinePropertiesKey'):
    values = re.findall(r'^NS_CONSTANT\(' + key + r', "([^"]+)"\)$', constants, re.M)
    if values != [key]:
        raise ValueError(f'Review pinned value for {key}: {values}')
    print(f'NSString *const {key} = @"{values[0]}";')

# This guest has no language-specific hyphenation dictionaries. Reuse
# Finch's documented absence behavior without adding unsupported locales.
source = (src / 'CFPrivateMore_Finch.m').read_text()
start = source.index('/* (no hyphenation dictionaries')
end = source.index("/* Apple's ICU", start)
section = source[start:end]
if section.count('CFStringGetHyphenationLocationBeforeIndex(') != 1 or section.count('CFStringIsHyphenationAvailableForLocale(') != 1:
    raise ValueError('Review Finch hyphenation section')
print(section.replace('FINCH_EXPORT ', ''))
