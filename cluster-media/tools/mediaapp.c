// SPDX-License-Identifier: GPL-3.0-or-later
/* TEST ONLY. Plays MediaApp: the factory libExportClient called the way
 * CAAExportAdapter calls it (IExportAndroidAuto: source 10). One track per line
 * of stdin: application TAB title TAB album TAB artist TAB cover path. */
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* std::string of the NAC's libstdc++ (copy on write): the object is a pointer to
 * the characters, its header sits just before them */
struct rep { size_t length, capacity; int refs; char data[]; };

static void *sym(void *h, const char *name)
{
    void *p = dlsym(h, name);
    if (!p) { fprintf(stderr, "mediaapp: %s\n", dlerror()); exit(1); }
    return p;
}

int main(void)
{
    void *h = dlopen("/usr/lib/ovip/AppFwk/Domains/libExportClient.so.1", RTLD_NOW);
    if (!h) { fprintf(stderr, "mediaapp: %s\n", dlerror()); return 1; }
    void *(*instance)(void);
    void (*set[5])(void *, char **);
    void (*update)(void *);
    *(void **)&instance = sym(h, "_ZN10dataexport18IExportAndroidAuto8InstanceEv");
    *(void **)&set[0] = sym(h, "_ZN10dataexport18IExportAndroidAuto18setApplicationNameERKSs");
    *(void **)&set[1] = sym(h, "_ZN10dataexport18IExportAndroidAuto12setTrackNameERKSs");
    *(void **)&set[2] = sym(h, "_ZN10dataexport18IExportAndroidAuto12setAlbumNameERKSs");
    *(void **)&set[3] = sym(h, "_ZN10dataexport18IExportAndroidAuto13setArtistNameERKSs");
    *(void **)&set[4] = sym(h, "_ZN10dataexport18IExportAndroidAuto13setAlbumCoverERKSs");
    *(void **)&update = sym(h, "_ZN10dataexport19IExportIndexedMedia12updateObjectEv");
    void *aa = instance();
    sleep(1);
    char line[4096];
    while (fgets(line, sizeof line, stdin)) {
        line[strcspn(line, "\n")] = 0;
        char *field = line;
        for (int i = 0; i < 5; i++) {
            char *end = strchr(field, '\t');
            if (end) *end = 0;
            size_t n = strlen(field);
            struct rep *r = malloc(sizeof *r + n + 1);
            r->length = r->capacity = n;
            r->refs = 0;
            memcpy(r->data, field, n + 1);
            char *string = r->data;
            set[i](aa, &string);
            field = end ? end + 1 : field + n;
        }
        update(aa);
        fprintf(stderr, "mediaapp: sent\n");
    }
    return 0;
}
