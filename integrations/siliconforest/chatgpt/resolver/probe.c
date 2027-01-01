// SPDX-License-Identifier: MIT
#include <resolv.h>
#include <stdio.h>
#include <string.h>
#include <arpa/inet.h>

int main(void) {
    struct __res_state state = {0};
    union res_sockaddr_union in[2] = {0}, out[2] = {0};
    if (res_ninit(&state)) return 1;
    int status = 2;
    const int initial = res_getservers(&state, NULL, 0);
    if (initial < 0 || initial != state.nscount) goto done;
    in[0].sin.sin_len = sizeof(in[0].sin);
    in[0].sin.sin_family = AF_INET;
    in[0].sin.sin_port = htons(53);
    in[1].sin6.sin6_len = sizeof(in[1].sin6);
    in[1].sin6.sin6_family = AF_INET6;
    in[1].sin6.sin6_port = htons(5353);
    if (inet_pton(AF_INET, "192.0.2.53", &in[0].sin.sin_addr) != 1 ||
        inet_pton(AF_INET6, "2001:db8::53", &in[1].sin6.sin6_addr) != 1) goto done;
    res_setservers(&state, in, 2);
    status = 3;
    if (res_getservers(&state, out, 1) != 2 || memcmp(out, in, sizeof(in[0])) ||
        out[1].sin.sin_family != 0) goto done;
    status = 4;
    if (res_getservers(&state, out, 2) != 2 || memcmp(out, in, sizeof(in))) goto done;
    printf("resolver configured=%d count=2 bounded=1 IPv4=1 IPv6=1\n", initial);
    status = 0;
done:
    res_ndestroy(&state);
    return status;
}
