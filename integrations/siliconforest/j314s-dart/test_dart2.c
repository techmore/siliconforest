/* Software-only J314s checks. Inputs are numbers, never pointers to physical memory. */
#include "dart2.h"
#include <assert.h>
#include <stdio.h>

#ifdef WITH_AURORA
#include "aurora_oracle.h"
#endif

static void check(uint64_t pa)
{
    uint64_t table, back, word;
    uint32_t ttbr;
    assert(j314_ttbr_encode(pa, &ttbr) == DLD_OK);
    assert(j314_ttbr_decode(ttbr, &back) == DLD_OK && back == pa);
    assert(j314_table_encode(pa, &table) == DLD_OK);
    assert(j314_table_decode(table, &back) == DLD_OK && back == pa);
    for (unsigned perm = 1; perm <= 3; perm++) {
        for (unsigned cache = 0; cache <= 1; cache++) {
            struct j314_leaf in = {pa, perm, cache}, out;
            assert(j314_leaf_encode(in, &word) == DLD_OK);
            assert(j314_leaf_decode(word, &out) == DLD_OK);
            assert(out.pa == pa && out.permissions == perm && out.cacheable == cache);
            assert(j314_table_decode(word, &back) == DLD_ENCODING);
            assert(j314_leaf_decode(table, &out) == DLD_ENCODING);
            for (unsigned access = 1; access <= 3; access++) {
                back = UINT64_MAX;
                int rc = j314_resolve_page(word, DLD_PAGE - 1, access, &back);
                if (access & ~perm) assert(rc == DLD_PERMISSION && back == UINT64_MAX);
                else assert(rc == DLD_OK && back == pa + DLD_PAGE - 1);
            }
#ifdef WITH_AURORA
            struct dart_io_pgtable data = {.iop = {APPLE_DART2, {DLD_PAGE}}};
            dart_iopte ref = 0;
            int prot = (perm & DLD_READ ? IOMMU_READ : 0) |
                       (perm & DLD_WRITE ? IOMMU_WRITE : 0) |
                       (cache ? IOMMU_CACHE : 0);
            assert(!dart_init_pte(&data, 0, pa, dart_prot_to_pte(&data, prot), 1, &ref));
            assert(ref == word && iopte_to_paddr(word, &data) == pa);
            assert(table == (paddr_to_iopte(pa, &data) | APPLE_DART_PTE_VALID));
            assert(ttbr == (DART_T8020_TTBR_VALID |
                ((pa >> DART_T8020_TTBR_SHIFT) << DART_T8020_TTBR_ADDR_FIELD_SHIFT)));
#endif
        }
    }
}

int main(void)
{
    const uint64_t high = UINT64_C(1) << 40; /* J314s fixture DRAM base */
    uint64_t word = 42, back = 42;
    uint32_t ttbr = 42;
    struct j314_leaf leaf = {42, 42, 42};
    assert(dld_leaf_encode(high, DLD_READ, &word) == DLD_RANGE && word == 42);
    assert(dld_ttbr_encode(high, &ttbr) == DLD_RANGE && ttbr == 42);
    assert(j314_ttbr_encode(high, &ttbr) == DLD_OK && ttbr == UINT32_C(0x90000000));
    assert(j314_table_encode(high, &word) == DLD_OK && word == UINT64_C(0x1000000001));
    assert(j314_leaf_encode((struct j314_leaf){high, DLD_READ, 0}, &word) == DLD_OK);
    assert(word == UINT64_C(0x000fff1000000007));
    assert(j314_resolve_page(word, DLD_PAGE, DLD_READ, &back) == DLD_RANGE && back == 42);
    assert(j314_resolve_page(word, 0, 0, &back) == DLD_ARGUMENT && back == 42);
    assert(j314_ttbr_decode(0, &back) == DLD_UNMAPPED && back == 42);
    assert(j314_ttbr_decode(ttbr | 1, &back) == DLD_ENCODING && back == 42);
    assert(j314_ttbr_decode(ttbr | (1u << 30), &back) == DLD_ENCODING && back == 42);
    assert(j314_table_decode(3, &back) == DLD_ENCODING && back == 42);
    assert(j314_table_decode(0, &back) == DLD_UNMAPPED && back == 42);
    assert(j314_leaf_decode(0, &leaf) == DLD_UNMAPPED);
    assert(j314_leaf_decode(word | 8, &leaf) == DLD_ENCODING);
    assert(j314_leaf_decode(word ^ 1, &leaf) == DLD_ENCODING);
    for (unsigned i = 4; i < 64; i++) {
        if (i >= 10 && i < 38) continue;
        assert(j314_leaf_decode(word ^ (UINT64_C(1) << i), &leaf) == DLD_ENCODING);
    }
    assert(leaf.pa == 42 && leaf.permissions == 42 && leaf.cacheable == 42);
    word = 42;
    ttbr = 42;
    assert(j314_leaf_encode((struct j314_leaf){0, 4, 1}, &word) == DLD_ARGUMENT);
    assert(j314_leaf_encode((struct j314_leaf){0, 1, 2}, &word) == DLD_ARGUMENT);
    assert(j314_leaf_encode((struct j314_leaf){high, 1, 0}, NULL) == DLD_ARGUMENT);
    uint64_t bad[] = {high + 1, J314_PA_LIMIT, UINT64_MAX};
    for (unsigned i = 0; i < 3; i++) {
        int rc = i ? DLD_RANGE : DLD_ALIGNMENT;
        assert(j314_leaf_encode((struct j314_leaf){bad[i], 1, 0}, &word) == rc);
        assert(j314_table_encode(bad[i], &word) == rc);
        assert(j314_ttbr_encode(bad[i], &ttbr) == rc);
        assert(word == 42 && ttbr == 42);
    }
    check(0);
    check(J314_PA_LIMIT - DLD_PAGE);
    for (unsigned bit = 14; bit < 42; bit++) {
        check(UINT64_C(1) << bit);
        check((UINT64_C(1) << bit) - DLD_PAGE);
    }
    puts("T6000 scalar checks passed (58 addresses, 348 leaf configurations)");
    return 0;
}
