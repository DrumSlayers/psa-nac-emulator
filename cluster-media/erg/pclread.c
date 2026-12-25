// SPDX-License-Identifier: GPL-3.0-or-later
/* pclKeyReadData of the factory persistence client library, as application argv[1].
 * usage: pclread APP KEY... */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv)
{
    void *h = dlopen("libpersistence_client_library.so.7", RTLD_NOW | RTLD_GLOBAL);
    if (!h || argc < 3) { fprintf(stderr, "%s\n", h ? "usage" : dlerror()); return 1; }
    int (*init)(const char *, int);
    int (*read_data)(unsigned, const char *, unsigned, unsigned, unsigned char *, int);
    int (*deinit)(void);
    *(void **)&init = dlsym(RTLD_DEFAULT, "pclInitLibrary");
    *(void **)&read_data = dlsym(RTLD_DEFAULT, "pclKeyReadData");
    *(void **)&deinit = dlsym(RTLD_DEFAULT, "pclDeinitLibrary");
    setvbuf(stdout, NULL, _IONBF, 0);
    printf("init %d\n", init(argv[1], 0));
    for (int i = 2; i < argc; i++) {
        unsigned char buf[256];
        int n = read_data(0, argv[i], 0, 0, buf, sizeof buf);
        printf("result %s: %d", argv[i], n);
        for (int j = 0; j < n && j < 16; j++) printf(" %02x", buf[j]);
        printf("\n");
    }
    deinit();
    return 0;
}
