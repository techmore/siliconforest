# SPDX-License-Identifier: MIT
# Copyright (c) 2026 SiliconForest contributors
# Host tools for APFS image files: PureDarwin's apfsrw from the locked base
# tree, and mkapfs/apfsck from that tree's own nixpkgs pin. image.nix in the
# base tree fills images with the same pair. Nothing here mounts or needs root.
{ base }:
let
  inherit (base) pkgs;
  # Upstream's recipe takes projects/libapfsrw alone, not the whole tree.
  apfsrw = (pkgs.callPackage (base.renamed + "/nix/pkgs/apple/libapfsrw.nix") { }).overrideAttrs (old: {
    postInstall = (old.postInstall or "") + ''
      doc="$out/share/doc/libapfsrw"
      install -Dm444 ../README.md -t "$doc"
      install -Dm444 ${base.renamed + "/PUREDARWIN_LICENSE.txt"} "$doc/PUREDARWIN_LICENSE.txt"
      for part in lzfse libzbitmap utf8proc; do
        install -Dm444 ../third_party/$part/LICENSE* -t "$doc/$part"
      done
    '';
  });
  # apfsck 0.2.1 maps single 4096-byte blocks. mmap refuses those offsets on a
  # kernel with 16 KiB pages (Apple Silicon Linux), so every image failed there
  # with "Invalid argument". Map from the page start and return the block in it.
  pageMap = pkgs.writeText "page-map.h" ''
    /* SPDX-License-Identifier: GPL-2.0-only */
    #ifndef SF_PAGE_MAP_H
    #define SF_PAGE_MAP_H
    #include <stdint.h>
    #include <sys/mman.h>
    #include <unistd.h>

    static inline void *sf_mmap(void *addr, size_t len, int prot, int flags, int fd, off_t off)
    {
        size_t skip = (size_t)off & ((size_t)sysconf(_SC_PAGESIZE) - 1);
        char *map = mmap(addr, len + skip, prot, flags, fd, off - (off_t)skip);

        return map == MAP_FAILED ? MAP_FAILED : map + skip;
    }

    static inline int sf_munmap(void *addr, size_t len)
    {
        size_t skip = (uintptr_t)addr & ((size_t)sysconf(_SC_PAGESIZE) - 1);

        return munmap((char *)addr - skip, len + skip);
    }

    #define mmap sf_mmap
    #define munmap sf_munmap
    #endif
  '';
  apfsprogs = pkgs.apfsprogs.overrideAttrs (old: {
    postPatch = (old.postPatch or "") + ''
      cp ${pageMap} apfsck/page-map.h
      for file in $(grep -lE '\<(mmap|munmap)\(' apfsck/*.[ch] | grep -v page-map.h); do
        substituteInPlace "$file" --replace-fail '#include <sys/mman.h>' '#include "page-map.h"'
      done
    '';
    postInstall = (old.postInstall or "") + ''
      install -Dm444 LICENSE -t "$out/share/doc/apfsprogs"
    '';
  });
  tools = pkgs.symlinkJoin {
    name = "siliconforest-apfs-tools";
    paths = [ apfsrw apfsprogs ];
    passthru = {
      inherit apfsrw apfsprogs;
      # Disposable images in the build sandbox: no mounts, devices or root.
      tests.images = pkgs.runCommand "siliconforest-apfs-tools-images" {
        nativeBuildInputs = [ pkgs.python3 ];
        SF_APFS_TOOLS = tools;
      } ''
        python3 ${../tests/test_apfs_tools.py} -v 2>&1 | tee "$out"
      '';
    };
    meta = {
      description = "Create, write, read and check APFS image files without mounting them";
      mainProgram = "apfsrw";
      platforms = [ "aarch64-linux" ];
    };
  };
in tools
