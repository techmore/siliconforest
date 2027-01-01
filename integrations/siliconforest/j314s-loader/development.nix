# Private, object-only Aura builds. The default and release loader stay T8103-only.
stage: stage.overrideAttrs (old: {
  postPatch = old.postPatch + ''
    install -m644 ${./platform.h} src/sf_platform.h
    python3 -B ${./activate.py}
    export EXTRA_CFLAGS="-DSF_J314S_DEVELOPMENT"
  '';
})
