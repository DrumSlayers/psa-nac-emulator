// SPDX-License-Identifier: GPL-3.0-or-later
/* TEST ONLY. Stands for the persistence daemon that is absent on the PC: the vehicle
 * coding keys ExportController reads at start come from the environment
 * (CODING_<key name>, one byte). */
#include <stdio.h>
#include <stdlib.h>

int pclInitLibrary(const char *app, int mode)
{
    (void)app; (void)mode;
    return 0;
}

int pclKeyReadData(unsigned ldbid, const char *name, unsigned user, unsigned seat,
                   unsigned char *buf, int size)
{
    char var[128];
    (void)ldbid; (void)user; (void)seat;
    snprintf(var, sizeof var, "CODING_%s", name);
    const char *v = getenv(var);
    fprintf(stderr, "coding_shim: %s = %s\n", name, v ? v : "(unset)");
    if (!v || size < 1)
        return -1;
    buf[0] = (unsigned char)atoi(v);
    return 1;
}
