/* SPDX-License-Identifier: MIT */
/* See handoff.h. Property names follow pinned Aura src/{kboot,display,mcc,chainload}.c. */
#include "handoff.h"

#define PAGE  PDSF_PAGE
#define NONE  (~(u64)0)
#define NAME  32
#define TRY(x) do { const char *why_ = (x); if (why_) return why_; } while (0)

struct prop {
    const char *name;
    const u8 *p;
    u32 len, count; /* count: properties of this name; any use needs exactly one */
    int template;   /* unfilled syscfg template, not a value */
};

static u32 get32(const u8 *p)
{
    u32 v;
    memcpy(&v, p, sizeof v);
    return v;
}

static u64 get64(const u8 *p)
{
    u64 v;
    memcpy(&v, p, sizeof v);
    return v;
}

/* These walkers only run on a tree pdsf_adt_size has already bounded, depth included. */
static u64 prop_next(const u8 *t, u64 off, struct prop *out)
{
    u32 raw = get32(t + off + NAME), len = raw & 0x7fffffffu;
    *out = (struct prop){(const char *)t + off, t + off + NAME + 4, len, 1, raw >> 31};
    return off + NAME + 4 + (((u64)len + 3) & ~3ull);
}

static u64 children(const u8 *t, u64 node)
{
    struct prop p;
    u64 off = node + 8;
    for (u32 i = get32(t + node); i; i--)
        off = prop_next(t, off, &p);
    return off;
}

static u64 node_after(const u8 *t, u64 node)
{
    u64 off = children(t, node);
    for (u32 i = get32(t + node + 4); i; i--)
        off = node_after(t, off);
    return off;
}

static struct prop find(const u8 *t, u64 node, const char *name)
{
    struct prop p, out = {0};
    if (node == NONE)
        return out;
    u64 off = node + 8;
    for (u32 i = get32(t + node); i; i--) {
        off = prop_next(t, off, &p);
        if (!strcmp(p.name, name)) {
            p.count += out.count;
            out = p;
        }
    }
    return out;
}

static int ok(struct prop p, u32 len)
{
    return p.count == 1 && !p.template && p.len == len;
}

static int is(struct prop p, const char *value)
{
    return ok(p, strlen(value) + 1) && !memcmp(p.p, value, p.len);
}

static u64 child(const u8 *t, u64 node, const char *name)
{
    if (node == NONE)
        return NONE;
    u64 off = children(t, node), found = NONE;
    for (u32 i = get32(t + node + 4); i; i--) {
        if (is(find(t, off, "name"), name)) {
            if (found != NONE)
                return NONE;
            found = off;
        }
        off = node_after(t, off);
    }
    return found;
}

static int inside(struct j314s_range r, struct j314s_range outer)
{
    return r.base >= outer.base && r.base < r.end && r.end <= outer.end;
}

static int meets(struct j314s_range a, struct j314s_range b)
{
    return a.base < b.end && b.base < a.end;
}

static int span(u64 base, u64 size, struct j314s_range *out)
{
    *out = (struct j314s_range){base, base + size};
    return size && size <= NONE - base;
}

static int pair(struct prop p, struct j314s_range *out)
{
    return ok(p, 16) && span(get64(p.p), get64(p.p + 8), out);
}

const char *j314s_reserve(struct j314s_firmware *fw, u64 base, u64 size)
{
    struct j314s_range r;
    if (!size)
        return NULL;
    if (!span(base, size, &r))
        return "RANGE_WRAPS";
    if (!meets(r, fw->dram)) { /* coprocessor SRAM and the like; XNU is not given it */
        fw->outside_dram++;
        return NULL;
    }
    if (!inside(r, fw->dram))
        return "RANGE_CROSSES_DRAM";
    if (fw->count == J314S_MAX_RANGES)
        return "TOO_MANY_RANGES";
    /* DRAM bounds are page aligned, so rounding cannot leave them or wrap. */
    fw->range[fw->count++] =
        (struct j314s_range){r.base & ~(PAGE - 1), (r.end + PAGE - 1) & ~(PAGE - 1)};
    return NULL;
}

/* Every 16-byte property of a /chosen map is a base and a size. Zero size reserves nothing. */
static const char *read_map(struct j314s_firmware *fw, const u8 *t, u64 node, int carveouts)
{
    struct prop p;
    if (node == NONE)
        return carveouts ? "CARVEOUT_MAP" : "MEMORY_MAP";
    u64 off = node + 8;
    for (u32 i = get32(t + node); i; i--) {
        off = prop_next(t, off, &p);
        int region = carveouts && !strncmp(p.name, "region-id-", 10);
        if (!region && p.len != 16)
            continue;
        if (p.len != 16 || p.template)
            return "MAP_ENTRY";
        if (region && !strcmp(p.name, "region-id-24")) {
            /* Usable RAM itself, per Aura's T8103 and T8142 checks. Used as a bound. */
            if (fw->usable.end || !pair(p, &fw->usable))
                return "USABLE_RAM";
            continue;
        }
        TRY(j314s_reserve(fw, get64(p.p), get64(p.p + 8)));
    }
    return NULL;
}

static const char *read_regs(struct j314s_firmware *fw, const u8 *t, const char *name)
{
    u64 node = child(t, 0, name);
    if (node == NONE)
        return NULL;
    struct prop reg = find(t, node, "reg");
    if (reg.count != 1 || reg.template || reg.len % 16)
        return "RAM_NODE";
    for (u32 off = 0; off < reg.len; off += 16)
        TRY(j314s_reserve(fw, get64(reg.p + off), get64(reg.p + off + 8)));
    return NULL;
}

/* Firmware a device or its nub runs from or shares with the OS. *segments counts DRAM ones. */
static const char *read_device(struct j314s_firmware *fw, const u8 *t, u64 node, u32 *segments)
{
    static const char *const names[][2] = {
        {"region-base", "region-size"},
        {"gpu-region-base", "gpu-region-size"},
        {"gfx-shared-region-base", "gfx-shared-region-size"},
        {"gfx-shared-l2-region-base", "gfx-shared-l2-region-size"},
        {"gfx-handoff-base", "gfx-handoff-size"},
    };
    struct prop seg = find(t, node, "segment-ranges");
    if (seg.count) {
        if (seg.count != 1 || seg.template || seg.len % 32)
            return "SEGMENT_RANGES";
        for (u32 off = 0; off < seg.len; off += 32) { /* phys, iova, remap, u32 size, u32 flags */
            u32 before = fw->count;
            TRY(j314s_reserve(fw, get64(seg.p + off), get32(seg.p + off + 24)));
            *segments += fw->count - before;
        }
    }
    for (u32 i = 0; i < sizeof names / sizeof *names; i++) {
        struct prop base = find(t, node, names[i][0]), size = find(t, node, names[i][1]);
        if (!base.count && !size.count)
            continue;
        if (!ok(base, 8) || !ok(size, 8))
            return "DEVICE_REGION";
        TRY(j314s_reserve(fw, get64(base.p), get64(size.p)));
    }
    return NULL;
}

static const char *read_video(struct j314s_firmware *fw, const u8 *t)
{
    const struct boot_video *v = &fw->video;
    struct prop reg = find(t, child(t, 0, "vram"), "reg");
    if (v->width != 3024 || v->height != 1964)
        return "VIDEO_PANEL";
    if (v->stride % 4 || v->stride < v->width * 4 || v->stride > 0xffffffffu / v->height)
        return "VIDEO_STRIDE";
    if (v->depth != 30 && v->depth != 0x1001e) /* 10-bit channels, unrotated, 1x or 2x text */
        return "VIDEO_DEPTH";
    if (reg.count != 1 || reg.template || reg.len < 16 || reg.len % 16 ||
        !span(get64(reg.p), get64(reg.p + 8), &fw->vram) || !inside(fw->vram, fw->dram))
        return "VRAM";
    if (v->base % PAGE || v->base != fw->vram.base ||
        v->stride * v->height > fw->vram.end - fw->vram.base)
        return "VIDEO_NOT_VRAM";
    return j314s_reserve(fw, fw->vram.base, fw->vram.end - fw->vram.base);
}

const char *j314s_read(const struct boot_args *ba, const u8 *adt, u64 size,
                       struct j314s_firmware *fw)
{
    /* region-id-2/4 are the TZ windows mcc.c requires, the rest kboot.c's t600x display set */
    static const char *const required[] = {"region-id-2",  "region-id-4",  "region-id-50",
                                           "region-id-57", "region-id-94", "region-id-95",
                                           "region-id-157"};
    struct j314s_range r;

    memset(fw, 0, sizeof *fw);
    if (!ba || !adt || ba->revision < 1 || ba->revision > 3 ||
        !span(ba->phys_base, ba->mem_size, &fw->ram) || (fw->ram.base | fw->ram.end) % PAGE)
        return "BOOT_ARGS";
    fw->data_top = ba->top_of_kernel_data;
    if (fw->data_top <= fw->ram.base || fw->data_top > fw->ram.end)
        return "BOOT_ARGS";
    u64 tree = (u64)ba->devtree - ba->virt_base;
    if ((u64)ba->devtree < ba->virt_base || !size || ba->devtree_size != size ||
        size > (4u << 20) || size > NONE - (u64)ba->devtree ||
        size > ba->mem_size || tree > ba->mem_size - size)
        return "ADT_POINTER";
    if (pdsf_adt_size(adt, size) < 0)
        return "ADT_INVALID";
    fw->adt_size = size;
    fw->video = ba->video;

    u64 chosen = child(adt, 0, "chosen"), arm = child(adt, 0, "arm-io");
    if (!is(find(adt, 0, "target-type"), "J314s") ||
        !is(find(adt, arm, "compatible"), "arm-io,t6000"))
        return "BOARD";
    struct prop base = find(adt, chosen, "dram-base"), length = find(adt, chosen, "dram-size");
    if (!ok(base, 8) || !ok(length, 8) || !span(get64(base.p), get64(length.p), &fw->dram) ||
        (fw->dram.base | fw->dram.end) % PAGE || fw->dram.base != (1ull << 40) ||
        get64(length.p) > (32ull << 30) ||
        !inside(fw->ram, fw->dram))
        return "DRAM";

    u64 map = child(adt, chosen, "memory-map"), carve = child(adt, chosen, "carveout-memory-map");
    TRY(read_map(fw, adt, map, 0));
    TRY(read_map(fw, adt, carve, 1));
    for (u32 i = 0; i < sizeof required / sizeof *required; i++)
        if (!pair(find(adt, carve, required[i]), &r) || !inside(r, fw->dram) ||
            (r.base | r.end) % PAGE)
            return "REQUIRED_CARVEOUT";
    if (!pair(find(adt, map, "SEPFW"), &fw->sepfw) || !inside(fw->sepfw, fw->ram) ||
        !pair(find(adt, map, "TrustCache"), &fw->tc) || !inside(fw->tc, fw->ram))
        return "FIRMWARE_BLOBS";
    struct prop log = find(adt, map, "preoslog");
    if (log.count) {
        if (!ok(log, 16))
            return "FIRMWARE_BLOBS";
        if (get64(log.p + 8) && (!pair(log, &fw->preoslog) || !inside(fw->preoslog, fw->ram)))
            return "FIRMWARE_BLOBS";
    }
    TRY(j314s_reserve(fw, fw->ram.base + tree, size));
    TRY(read_regs(fw, adt, "pram"));
    TRY(read_regs(fw, adt, "socd-trace-ram"));

    u32 dcp = 0;
    u64 dev = children(adt, arm);
    for (u32 i = get32(adt + arm + 4); i; i--, dev = node_after(adt, dev)) {
        u32 segments = 0;
        TRY(read_device(fw, adt, dev, &segments));
        u64 nub = children(adt, dev);
        for (u32 j = get32(adt + dev + 4); j; j--, nub = node_after(adt, nub))
            TRY(read_device(fw, adt, nub, &segments));
        if (is(find(adt, dev, "name"), "dcp"))
            dcp += segments;
    }
    /* iBoot started the display coprocessor for this framebuffer. A tree that does not say
     * where it runs is not the tree of this boot, or not one these rules understand. */
    if (!dcp)
        return "DCP_FIRMWARE";
    return read_video(fw, adt);
}

const char *j314s_place(const struct j314s_firmware *fw, const struct pdsf_layout_in *in,
                        struct pdsf_layout *out)
{
    const u64 ram = fw->ram.end - fw->ram.base;
    struct pdsf_layout_in above = *in;

    memset(out, 0, sizeof *out);
    if (!fw->count || in->ram_end != fw->ram.end || in->devtree_size != fw->adt_size ||
        in->sepfw_size != fw->sepfw.end - fw->sepfw.base ||
        in->tc_size != fw->tc.end - fw->tc.base ||
        in->preoslog_size != fw->preoslog.end - fw->preoslog.base)
        return "FIRMWARE_SIZES";
    if (in->stage_top < fw->data_top || in->stage_top > fw->ram.end ||
        in->reserve > fw->ram.end - in->stage_top)
        return "STAGE_TOP";
    if (in->image_size > ram || in->ramdisk_size > ram || in->adt_capacity > ram)
        return "NO_ROOM";

    /* XNU is given everything from its base to ram_end and treats what it was not told about
     * as free, so its base has to be above every firmware range below ram_end. */
    u64 floor = in->stage_top + in->reserve;
    for (u32 i = 0; i < fw->count; i++)
        if (fw->range[i].base < fw->ram.end && fw->range[i].end > floor)
            floor = fw->range[i].end;
    if (floor >= fw->ram.end)
        return "NO_ROOM";
    above.stage_top = floor - in->reserve;
    int ret = pdsf_layout(&above, out);
    if (ret)
        return ret == -3 ? "FIXED_BASE" : "NO_ROOM";

    struct j314s_range guest = {out->phys_base, out->phys_base + out->mem_size};
    if (!inside(guest, fw->ram) || guest.end != fw->ram.end || out->top > guest.end)
        return "GUEST_RANGE";
    if (fw->usable.end && !inside(guest, fw->usable))
        return "USABLE_RAM";
    for (u32 i = 0; i < fw->count; i++)
        if (meets(guest, fw->range[i]))
            return "RESERVED_IN_GUEST";
    return NULL;
}

const char *j314s_finish(const struct j314s_firmware *fw, const struct pdsf_layout *lay,
                         const struct boot_args *ba, u32 display)
{
    const struct boot_video *v = &ba->video, *f = &fw->video;
    if (display != 1 && display != 2)
        return "DISPLAY_MODE";
    if (v->base != f->base || v->stride != f->stride || v->width != f->width ||
        v->height != f->height || v->depth != f->depth || v->display != display)
        return "VIDEO_CHANGED";
    if (ba->phys_base != lay->phys_base || ba->virt_base != lay->virt_base ||
        ba->mem_size != lay->mem_size || ba->top_of_kernel_data != lay->top ||
        (u64)ba->devtree != lay->virt_base + (lay->adt - lay->phys_base) ||
        !ba->devtree_size || ba->devtree_size > lay->tc - lay->adt)
        return "BOOT_ARGS_LAYOUT";
    return NULL;
}
