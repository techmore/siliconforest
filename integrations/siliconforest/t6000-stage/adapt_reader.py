"""Apply the Aura ABI only to an isolated build copy of the installed reader."""
from pathlib import Path


def replace(file, old, new):
    path = Path(file)
    source = path.read_text()
    if source.count(old) != 1:
        raise ValueError(f'Unexpected Aura source in {path}')
    path.write_text(source.replace(old, new))


replace('src/chainload.c', 'void rust_free_image(void *image, size_t size);',
        'void rust_free_image(void *image, size_t size);\n#include "aura-file.h"')
replace('rust/src/chainload.rs', 'if entry.is_file() && entry.eq_name("aura-proxy") {',
        '''if sf_file_refuses_trial(path, trial.is_none(), entry.eq_name("aura-try")) {
                println!("SiliconForest: refusing unsupported trial marker");
                return Err(Error::BadArgs);
            }
            if entry.is_file() && entry.eq_name("aura-proxy") {''')
replace('src/pdsf_file.c', 'int rust_load_image(const char *spec, void **image, size_t *size);',
        '#include "aura-file.h"\n#include "secboot.h"')
replace('src/pdsf_file.c', 'if (strlen(partuuid) != 36)', 'if (!partuuid || strlen(partuuid) != 36)')
replace('src/pdsf_file.c', 'ret = rust_load_image(spec, &image, &size);',
        '''bool proxy_request = false;
    ret = rust_load_image(spec, &image, &size, &proxy_request, NULL, 0);''')
replace('src/pdsf_file.c', '''    if (ret || !image || !size)
        fail("could not read " PDSF_KERNEL_FILE "\\n");
    ret = pdsf_boot_records(image, size, 0);''', r'''    if (ret)
        fail("could not read " PDSF_KERNEL_FILE "\n");
    if (proxy_request) {
        rust_free_image(image, size);
        fail("proxy requests are unsupported for this reader\n");
    }
    u8 *payload = NULL;
    if (!sf_file_envelope(image, size, proxy_request) ||
        secboot_check_payloads(image, &payload) ||
        aura_pdsf_verified_end() != (u8 *)image + size) {
        rust_free_image(image, size);
        fail("expected one verified PDSF payload envelope\n");
    }
    ret = pdsf_boot_records(payload, (u8 *)image + size - payload, 0);
    rust_free_image(image, size);''')
