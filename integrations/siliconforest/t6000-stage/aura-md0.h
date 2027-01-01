// SPDX-License-Identifier: MIT
// Offline companion to aura-j314s.c. Physical addresses are data only.
static int check_md0(const char *path, const struct pdsf_item *rd, const struct pdsf_config *cfg,
                     const struct pdsf_layout_in *in, const struct pdsf_layout *l, const u8 *incoming,
                     const u8 *kernel, unsigned int kernel_size, const struct pdsf_macho *m, const u64 *fields, size_t header)
{
    CHECK(l->guest_base + in->image_size <= l->sepfw && l->sepfw + in->sepfw_size <= l->preoslog &&
          l->preoslog + in->preoslog_size <= l->bootargs && l->bootargs + PDSF_PAGE <= l->adt &&
          l->adt + in->adt_capacity <= l->tc && l->tc + in->tc_size <= l->ramdisk &&
          l->ramdisk + rd->raw == l->top && l->top <= in->ram_end, "overlapping ranges");
    unsigned int total = rd->raw, compressed = rd->stored;
    u8 *disk = malloc(total);
    CHECK(disk && tinf_gzip_uncompress(disk, &total, rd->data, &compressed) == TINF_OK &&
          total == rd->raw && compressed == rd->stored, "RAM root gzip");
    CHECK(total >= PDSF_PAGE && disk[1080] == 0x53 && disk[1081] == 0xef, "ext4 signature");
    FILE *file = fopen(path, "rb");
    CHECK(file, "root reference");
    u8 block[PDSF_PAGE];
    for (unsigned int off = 0; off < total; off += sizeof block)
        CHECK(fread(block, 1, sizeof block, file) == sizeof block &&
              !memcmp(block, disk + off, sizeof block), "root difference");
    CHECK(fgetc(file) == EOF && !ferror(file), "root length");
    fclose(file);
    free(disk);

    u8 *image = malloc(in->image_size), *tree = calloc(1, in->adt_capacity);
    CHECK(image && tree && !pdsf_macho_load(kernel, kernel_size, m, image), "mapping");
    const char *map = "/chosen/memory-map";
    const u64 devtree[] = {l->adt, in->adt_capacity}, args[] = {l->bootargs, PDSF_PAGE};
    const u64 mach[] = {l->guest_base, 0}, root[] = {l->ramdisk, total};
    struct pdsf_adt_set props[] = {
        {map, "DeviceTree", devtree, 16, 0, 0}, {map, "BootArgs", args, 16, 0, 0},
        {map, "Kernel-mach_header", mach, 16, 1, 0}, {map, "RAMDisk", root, 16, 0, 0},
    };
    struct pdsf_adt_rules rules = {.set = props, .nset = 4};
    long length = pdsf_adt_rebuild(incoming, in->devtree_size, tree, in->adt_capacity, &rules);
    CHECK(length > 0 && (u64)length <= in->adt_capacity, "tree rewrite");
    for (unsigned i = 0; i < rules.nset; i++)
        CHECK(props[i].used == 1, "missing memory map entry");

    struct boot_args ba = {.revision = 3, .version = 2,
        .virt_base = l->virt_base, .phys_base = l->phys_base, .mem_size = l->mem_size,
        .top_of_kernel_data = l->top, .devtree = (void *)(l->virt_base + l->adt - l->phys_base),
        .devtree_size = length, .video.display = cfg->display};
    CHECK(cfg->display == 0 || cfg->display == 2, "unknown lab display");
    if (cfg->display == 2) {
        ba.video = (struct boot_video){.base = (1ull << 40) + (192ull << 20), .display = 2,
            .stride = 12096, .width = 3024, .height = 1964, .depth = 0x1001e};
        CHECK(ba.video.base + ba.video.stride * ba.video.height <= l->phys_base, "framebuffer overlaps XNU");
    }
    CHECK(strlen(cfg->bootargs) < sizeof ba.rv3.cmdline, "command length");
    memcpy(ba.rv3.cmdline, cfg->bootargs, strlen(cfg->bootargs) + 1);
    const char *err = NULL;
    int kind;
    CHECK(!pdsf_root_check((const char *)&ba + 0x6c, 1, "", &kind, &err) && kind == 1, "XNU root");
    // Binary test protocol, consumed only by the parent process via pipe.
    CHECK(fwrite(fields, 1, header, stdout) == header &&
          fwrite(&ba, 1, sizeof ba, stdout) == sizeof ba &&
          fwrite(tree, 1, length, stdout) == (size_t)length &&
          fwrite(image, 1, in->image_size, stdout) == in->image_size && !fflush(stdout), "output");
    free(image);
    free(tree);
    return 0;
}
