
# Keep the vendored decoder state ABI private. IOFramebuffer needs the
# four-argument buffer ABI already provided by the APFS reader.
set(lzvn_dir "${CMAKE_CURRENT_SOURCE_DIR}/../../../../projects/libapfsrw")
set(lzvn_src "${lzvn_dir}/third_party/lzfse/lzvn_decode_base.c" "${lzvn_dir}/src/apfsrw_lzvn.c")
target_sources(IOGraphicsFamily.kext PRIVATE ${lzvn_src})
set_source_files_properties(${lzvn_src} PROPERTIES
    INCLUDE_DIRECTORIES "${lzvn_dir}/third_party/lzfse"
    COMPILE_DEFINITIONS "lzvn_decode=sf_iog_decode_state;apfsrw_lzvn_decode=sf_iog_decode_buffer")
