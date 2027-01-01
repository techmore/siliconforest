// SPDX-License-Identifier: MIT
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "AppleLogo.h"
#include "AppleLogo2X.h"
#include "apfsrw_lzvn.h"

static int verify(const uint8_t *src, size_t length, size_t expected, size_t colors)
{
    uint8_t output[kAppleLogo2XUnpackedSize + 1];
    memset(output, 0xff, sizeof(output));
    if (apfsrw_lzvn_decode(output, expected, src, length) != expected ||
        output[expected] != 0xff) return 1;
    for (size_t i = 0; i < expected; i++)
        if (output[i] >= colors) return 1;
    if (apfsrw_lzvn_decode(output, expected, src, 1) != 0) return 1;
    printf("decoded %zu bytes to %zu palette indices\n", length, expected);
    return 0;
}
#define CHECK(name, size) verify(name##Packed, sizeof(name##Packed), size, sizeof(name##Clut)/3)
int main(void) {
    return CHECK(gAppleLogo, kAppleLogoUnpackedSize) ||
           CHECK(gAppleLogoBlack, kAppleLogoUnpackedSize) ||
           CHECK(gAppleLogo2X, kAppleLogo2XUnpackedSize) ||
           CHECK(gAppleLogoBlack2X, kAppleLogo2XUnpackedSize);
}
