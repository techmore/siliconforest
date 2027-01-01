// SPDX-License-Identifier: MIT
// Run as a separate guest process with a disposable, readable file path.
#include "api.h"
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    int fd = open(argv[1], O_RDONLY);
    if (fd < 0) return 3;
    close(fd);
    char *why = NULL;
    if (sandbox_compile_string("(version 1)(deny unknown-operation)", NULL, &why) || !why)
        return 4;
    free(why);
    if (sandbox_apply(NULL) != -1) return 5;
    struct sandbox_params *params = sandbox_create_params();
    if (!params || sandbox_set_param(params, "TARGET", argv[1]) ||
        sandbox_set_param(params, "TARGET", argv[1]) != -1) return 6;
    struct sandbox_profile *p = sandbox_compile_string(
        "(version 1)(allow default)(deny file-read-data (literal (param \"TARGET\")))", params, &why);
    sandbox_free_params(params);
    if (!p) {
        fprintf(stderr, "compile: %s\n", why ? why : "no diagnostic");
        free(why);
        return 7;
    }
    size_t size = p->size;
    uint8_t *copy = malloc(size);
    if (!copy) return 8;
    memcpy(copy, p->data, size);
    sandbox_free_profile(p);
    struct sandbox_profile child = { NULL, copy, size };
    if (sandbox_apply(&child)) {
        perror("apply");
        return 9;
    }
    free(copy);
    errno = 0;
    int denied = open(argv[1], O_RDONLY), err = errno;
    int control = open("/dev/null", O_RDONLY);
    printf("compiled=%zu denied=%d errno=%d control=%d\n", size, denied, err, control);
    return denied == -1 && (err == EPERM || err == EACCES) && control >= 0 ? 0 : 10;
}
