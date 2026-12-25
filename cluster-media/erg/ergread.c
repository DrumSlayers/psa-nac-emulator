// SPDX-License-Identifier: GPL-3.0-or-later
/* erg_container_read_key of the factory libssw_pers_erg_access.
 * usage: ergread ID... (hex). Prints size and, unless ERG_HIDE, the bytes. */
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    void *h = dlopen("libssw_pers_erg_access.so.0", RTLD_NOW);
    if (!h) { fprintf(stderr, "%s\n", dlerror()); return 1; }
    int (*read_key)(int, uint32_t, void *, uint32_t, uint32_t *);
    *(void **)&read_key = dlsym(h, "erg_container_read_key");
    for (int i = 1; i < argc; i++) {
        uint32_t id = strtoul(argv[i], NULL, 16);
        for (int c = 0; c < 3; c++) {
            static unsigned char buf[4096];
            uint32_t n = 0;
            int r = read_key(c, id, buf, sizeof buf, &n);
            if (r < 0) { printf("key %04x container %d: error %d\n", id, c, r); continue; }
            printf("key %04x container %d: %u bytes:", id, c, n);
            for (uint32_t j = 0; j < n && j < 32 && !getenv("ERG_HIDE"); j++) printf(" %02x", buf[j]);
            printf("\n");
        }
    }
    return 0;
}
