# Offline link test only. Keep the guard and both empty pin lists. Do not
# register an incomplete AMFI table or call the object readers.
(import ../runtime-module-pins/kernel.nix).overrideAttrs (old: {
  name = "siliconforest-t6000-query-lab";
  postPatch = old.postPatch + ''
    d=src/Kernel/xnu/bsd/kern
    cp ${./sf_queries.h} "$d/sf_queries.h"
    cp ${./sf_queries.inc} "$d/sf_queries.inc"
    printf '\n#include "sf_queries.inc"\n' >> "$d/ubc_subr.c"
  '';
  postInstall = old.postInstall + ''
    for sym in sf_query_entitlement_boolean sf_query_entitlement_string sf_copy_entitlement \
      sf_entitlements_invalidate sf_entitlements_as_dictionary sf_entitlements_get_transmuted \
      sf_entitlements_get_xml sf_adjust_no_claims; do
      grep -E " F __TEXT_EXEC,__text _$sym$" runtime-sections
    done
  '';
})
