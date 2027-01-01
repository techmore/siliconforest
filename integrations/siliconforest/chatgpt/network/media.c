// SPDX-License-Identifier: MIT
// The disposable guest has no CMIO device provider. An empty system device
// list is distinct from a property read on a nonexistent camera.
#include <stdint.h>
typedef struct { uint32_t selector, scope, element; } Address;
int32_t CMIOObjectGetPropertyData(uint32_t object, const Address *address,
                                uint32_t qualifierSize, const void *qualifier,
                                uint32_t size, uint32_t *used, void *data) {
    if (used) *used = 0;
    if (!address || !used || (size && !data) || (qualifierSize && !qualifier))
        return 'nope';
    if (object != 1) return '!obj';
    if (address->selector != 'dev#' || address->scope != 'glob' || address->element)
        return 'who?';
    return qualifierSize ? 'nope' : 0;
}
