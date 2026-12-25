// SPDX-License-Identifier: GPL-3.0-or-later
/* GENIVI persistence, whose storage daemons are not run here: only what a program cannot do without.
 * Preloaded into the HMI master for its "last user context" (which application takes the screen after
 * the welcome logo), kept in two keys: the systemd unit of the application from LUC_UNIT, and its
 * validity flag. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdlib.h>
#include <string.h>

int pclKeyGetSize(unsigned int ldbid, const char *resource, unsigned int user, unsigned int seat)
{
    static int (*next)(unsigned int, const char *, unsigned int, unsigned int);
    const char *unit = getenv("LUC_UNIT");
    if (unit && resource && !strcmp(resource, "ERG_OVIP_HMI_LAST_APP_ID"))
        return strlen(unit);
    if (!next)
        next = dlsym(RTLD_NEXT, "pclKeyGetSize");
    return next(ldbid, resource, user, seat);
}

int pclKeyReadData(unsigned int ldbid, const char *resource, unsigned int user, unsigned int seat,
                   unsigned char *buffer, int size)
{
    static int (*next)(unsigned int, const char *, unsigned int, unsigned int, unsigned char *, int);
    const char *unit = getenv("LUC_UNIT");
    if (unit && resource && !strcmp(resource, "ERG_OVIP_HMI_LAST_APP_ID")) {
        int n = strlen(unit) < (size_t)size ? (int)strlen(unit) : size;
        memcpy(buffer, unit, n);
        return n;
    }
    if (!next)
        next = dlsym(RTLD_NEXT, "pclKeyReadData");
    return next(ldbid, resource, user, seat, buffer, size);
}

/* The settings application asks for the folder of the profile pictures and reads the pointer it was not
 * given when that fails. */
int pclFileCreatePath(unsigned int ldbid, const char *resource, unsigned int user, unsigned int seat,
                      char **path, unsigned int *size)
{
    static int (*next)(unsigned int, const char *, unsigned int, unsigned int, char **, unsigned int *);
    if (!next)
        next = dlsym(RTLD_NEXT, "pclFileCreatePath");
    int handle = next(ldbid, resource, user, seat, path, size);
    if (handle >= 0)
        return handle;
    *path = strdup("/tmp");
    *size = strlen(*path);
    return 0;
}
