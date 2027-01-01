/* Original offline T6000 scalar codec. See README.md for sources and limits. */
#ifndef SF_J314S_DART2_H
#define SF_J314S_DART2_H

#include "../m1-dart/dart_codec.h"

#define J314_PA_LIMIT (UINT64_C(1) << 42)

/* In-memory words only. Preserve every output on failure, including DLD_UNMAPPED.
 * Permissions use DLD_READ and DLD_WRITE. Cacheability is separate from access.
 * The T8103 snapshot validator is deliberately NOT used for DART2. */
struct j314_leaf {
    uint64_t pa;
    unsigned permissions;
    unsigned cacheable;
};

#ifdef __cplusplus
extern "C" {
#endif
int j314_ttbr_encode(uint64_t pa, uint32_t *word);
int j314_ttbr_decode(uint32_t word, uint64_t *pa);
int j314_table_encode(uint64_t pa, uint64_t *word);
int j314_table_decode(uint64_t word, uint64_t *pa);
int j314_leaf_encode(struct j314_leaf leaf, uint64_t *word);
int j314_leaf_decode(uint64_t word, struct j314_leaf *leaf);
int j314_resolve_page(uint64_t word, unsigned offset, unsigned access, uint64_t *pa);
#ifdef __cplusplus
}
#endif
#endif
