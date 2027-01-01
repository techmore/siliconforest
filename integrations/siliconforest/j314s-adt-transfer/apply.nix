# Attach the transfer check to an Aura link that already has the J314s handoff.
stage: stage.overrideAttrs (old: {
    postPatch = old.postPatch + ''
      install -m644 ${./transfer.h} src/transfer.h
      install -m644 ${./transfer.c} src/transfer.c
      python3 ${./overlay.py} src/pdsf_boot.c
      sed -i '/^BUILD_OBJS :=/i OBJECTS += transfer.o' Makefile
    '';
    buildPhase = old.buildPhase + ''
      grep -q " T j314s_transfer$" build/symbols.txt
      grep -qE "[[:space:]]bl[[:space:]].*<j314s_transfer>" build/calls.txt
      # The object may use nothing but string routines.
      llvm-nm -u build/transfer.o | sed 's/.* //' | sort > build/transfer-imports.txt
      if grep -vxE 'memcpy|memcmp|memchr|memset|strcmp|strncmp|strlen' build/transfer-imports.txt; then exit 1; fi
    '';
    installPhase = old.installPhase + ''
      cp build/transfer.o "$out/objects/"
      cp src/transfer.[ch] "$out/src/"
      cp build/transfer-imports.txt "$out/"
    '';
  })
