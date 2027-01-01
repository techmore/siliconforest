// SPDX-License-Identifier: MIT
#include "aura-file.h"
#include <assert.h>
#include <string.h>
int main(void)
{
    // Shape checks only. No signatures or storage operations.
    u8 blob[148] = "aura_sig";
    blob[8] = 116;
    blob[36] = 32;
    assert(sf_file_envelope(blob, sizeof blob, false));
    assert(!sf_file_envelope(blob, sizeof blob, true));
    assert(!sf_file_envelope(NULL, sizeof blob, false));
    for (size_t i = 0; i < sizeof blob; i++)
        assert(!sf_file_envelope(blob, i, false));
    blob[36] = 33;
    assert(!sf_file_envelope(blob, sizeof blob, false));
    blob[36] = 32;
    blob[8] = 115;
    assert(!sf_file_envelope(blob, sizeof blob, false));
    blob[8] = 149;
    assert(!sf_file_envelope(blob, sizeof blob, false));
    blob[8] = 116;
    blob[0] = 'X';
    assert(!sf_file_envelope(blob, sizeof blob, false));
}
