/* Original offline T6000 scalar codec. See README.md for sources and limits. */
#include "dart2.h"

#define TTBR_VALID (UINT32_C(1) << 31)
#define TTBR_ADDRESS ((J314_PA_LIMIT - DLD_PAGE) >> 12)
#define PTE_ADDRESS ((J314_PA_LIMIT - DLD_PAGE) >> 4)
#define VALID UINT64_C(1)
#define NO_CACHE UINT64_C(2)
#define NO_WRITE UINT64_C(4)
#define NO_READ UINT64_C(8)
#define FULL_PAGE ((UINT64_C(0xfff) << 40) | VALID)

static int check_page(uint64_t pa)
{
    if (pa >= J314_PA_LIMIT) return DLD_RANGE;
    if (pa & (DLD_PAGE - 1)) return DLD_ALIGNMENT;
    return DLD_OK;
}

static int valid_access(unsigned access)
{
    return access != 0 && !(access & ~(DLD_READ | DLD_WRITE));
}

int j314_ttbr_encode(uint64_t pa, uint32_t *word)
{
    if (!word) return DLD_ARGUMENT;
    int rc = check_page(pa);
    if (rc) return rc;
    *word = TTBR_VALID | (uint32_t)(pa >> 12);
    return DLD_OK;
}

int j314_ttbr_decode(uint32_t word, uint64_t *pa)
{
    if (!pa) return DLD_ARGUMENT;
    if (!word) return DLD_UNMAPPED;
    if (!(word & TTBR_VALID) || (word & ~(TTBR_ADDRESS | TTBR_VALID)))
        return DLD_ENCODING;
    *pa = (word & TTBR_ADDRESS) << 12;
    return DLD_OK;
}

int j314_table_encode(uint64_t pa, uint64_t *word)
{
    if (!word) return DLD_ARGUMENT;
    int rc = check_page(pa);
    if (rc) return rc;
    *word = (pa >> 4) | VALID;
    return DLD_OK;
}

int j314_table_decode(uint64_t word, uint64_t *pa)
{
    if (!pa) return DLD_ARGUMENT;
    if (!word) return DLD_UNMAPPED;
    if (!(word & VALID) || (word & ~(PTE_ADDRESS | VALID))) return DLD_ENCODING;
    *pa = (word & PTE_ADDRESS) << 4;
    return DLD_OK;
}

int j314_leaf_encode(struct j314_leaf leaf, uint64_t *word)
{
    if (!word || !valid_access(leaf.permissions) || leaf.cacheable > 1)
        return DLD_ARGUMENT;
    int rc = check_page(leaf.pa);
    if (rc) return rc;
    *word = FULL_PAGE | (leaf.pa >> 4) |
            (leaf.cacheable ? 0 : NO_CACHE) |
            (leaf.permissions & DLD_READ ? 0 : NO_READ) |
            (leaf.permissions & DLD_WRITE ? 0 : NO_WRITE);
    return DLD_OK;
}

int j314_leaf_decode(uint64_t word, struct j314_leaf *leaf)
{
    if (!leaf) return DLD_ARGUMENT;
    if (!word) return DLD_UNMAPPED;
    if ((word & FULL_PAGE) != FULL_PAGE ||
        (word & ~(FULL_PAGE | PTE_ADDRESS | NO_CACHE | NO_READ | NO_WRITE)))
        return DLD_ENCODING;
    unsigned permissions = (word & NO_READ ? 0 : DLD_READ) |
                           (word & NO_WRITE ? 0 : DLD_WRITE);
    if (!permissions) return DLD_ENCODING;
    *leaf = (struct j314_leaf){(word & PTE_ADDRESS) << 4, permissions, !(word & NO_CACHE)};
    return DLD_OK;
}

int j314_resolve_page(uint64_t word, unsigned offset, unsigned access, uint64_t *pa)
{
    struct j314_leaf leaf;
    if (!pa || !valid_access(access)) return DLD_ARGUMENT;
    if (offset >= DLD_PAGE) return DLD_RANGE;
    int rc = j314_leaf_decode(word, &leaf);
    if (rc) return rc;
    if (access & ~leaf.permissions) return DLD_PERMISSION;
    *pa = leaf.pa + offset;
    return DLD_OK;
}
