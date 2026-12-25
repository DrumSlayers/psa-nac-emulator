// SPDX-License-Identifier: GPL-3.0-or-later
/* Preload for the factory applications under qemu: the persistence client library's key reads
 * are answered straight from the car's erg containers, without the NBA and PCCL daemons.
 * Key name -> erg id by the factory registry CSV; other keys go to the real PCL. A key of the registry that
 * neither the containers nor the real PCL can give gets the default of its registry line.
 * Writes are accepted and dropped; where the persistence daemons run (the whole system: the
 * file /run/pcl-erg-daemons says so), writes of the other keys go to them.
 * Build together with iio_shim.c (images in $IIO_DIR).
 * Your own coding in place of the car's, to try a configuration it does not have: lines NAME=HEX
 * (names of the registry) in /run/nac/coding.txt (factory screens: the run directory) or
 * /qemu/coding.txt (whole system: guest/). They also answer direct reads of the erg containers.
 * PCL_ERG_LOG=1: one line per key on stderr (name and length, never the value). */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define CSV "/usr/share/ovip/Si/OIP_PSA_NAC_WAVE2_ERG_EmbRegistryIDs.csv"

static struct key { char name[96]; uint32_t id; } keys[1300];   /* sorted by name, for bsearch */
static int nkeys;
static pthread_once_t loaded = PTHREAD_ONCE_INIT;
static int (*erg_read)(int, uint32_t, void *, uint32_t, uint32_t *);
static struct coding { uint32_t id; uint32_t size; unsigned char value[256]; } coding[128];
static int ncoding;

static int with_name(const void *name, const void *key)
{
    return strcmp(name, ((const struct key *)key)->name);
}

static int by_name(const void *a, const void *b)
{
    return with_name(((const struct key *)a)->name, b);
}

/* the registry has about 850 keys, each name once; an application reads hundreds of them at start */
static const struct key *lookup(const char *name)
{
    return bsearch(name, keys, nkeys, sizeof *keys, with_name);
}

static void load_coding(const char *path)
{
    char line[1024];
    FILE *f = fopen(path, "r");
    if (!f) return;
    while (ncoding < (int)(sizeof coding / sizeof *coding) && fgets(line, sizeof line, f)) {
        char *hex = strchr(line, '=');
        struct coding *c = &coding[ncoding];
        const struct key *k;
        if (!hex || line[0] == '#') continue;
        *hex++ = 0;
        if (!(k = lookup(line))) continue;
        c->id = k->id & 0xffff;
        for (c->size = 0; c->size < sizeof c->value && sscanf(hex + 2 * c->size, "%2hhx", &c->value[c->size]) == 1;)
            c->size++;
        ncoding++;
    }
    fclose(f);
}

static void load(void)
{
    char line[1024];
    FILE *f;
    void *h = dlopen("libssw_pers_erg_access.so.0", RTLD_NOW);
    if (h) *(void **)&erg_read = dlsym(h, "erg_container_read_key");
    f = fopen(CSV, "r");
    if (!f || !erg_read) { fprintf(stderr, "pcl_erg: no registry or erg library\n"); return; }
    while (nkeys < (int)(sizeof keys / sizeof *keys) && fgets(line, sizeof line, f)) {
        /* 1;NAME;0x0100848e;size;... */
        char *name = strchr(line, ';'), *id;
        if (!name || !(id = strchr(++name, ';'))) continue;
        *id++ = 0;
        if (strncmp(id, "0x", 2) || strlen(name) >= sizeof keys->name) continue;
        strcpy(keys[nkeys].name, name);
        keys[nkeys++].id = (uint32_t)strtoul(id, NULL, 16);
    }
    fclose(f);
    qsort(keys, nkeys, sizeof *keys, by_name);
    load_coding("/run/nac/coding.txt");
    load_coding("/qemu/coding.txt");
}

/* the other threads wait for the first load asleep (they spun on a lock before) */
static const struct key *find(const char *name)
{
    pthread_once(&loaded, load);
    return name ? lookup(name) : NULL;
}

/* the library's own function: also for the programs that read the containers without the PCL */
int erg_container_read_key(int container, uint32_t id, void *buf, uint32_t size, uint32_t *n)
{
    find(NULL);
    for (int i = 0; i < ncoding; i++) {
        if (coding[i].id != (id & 0xffff)) continue;
        uint32_t len = coding[i].size < size ? coding[i].size : size;
        memcpy(buf, coding[i].value, len);
        if (n) *n = len;
        return 0;
    }
    return erg_read ? erg_read(container, id, buf, size, n) : -1;
}

/* The default of a key: "data":"HEX" at the end of its registry line. On the car the persistence daemons hold
 * these for the keys that the containers do not have; where they do not run, a failed read left the
 * applications with whatever was in their buffer (the Drive application then showed its parking view over
 * every page with the ignition on: it took 0xFF for "obstacle detection present"). Bytes, or -1. */
static int registry_default(const char *name, unsigned char *buf, int size)
{
    char line[4096];
    size_t len = strlen(name);
    int n = -1;
    FILE *f = fopen(CSV, "r");
    if (!f) return -1;
    while (n < 0 && fgets(line, sizeof line, f)) {
        char *data, *end;
        if (strncmp(line, "1;", 2) || strncmp(line + 2, name, len) || line[2 + len] != ';') continue;
        if (!(data = strstr(line, "\"data\":\"")) || !(end = strchr(data += 8, '"'))) break;
        for (n = 0; n < size && data + 2 * n + 1 < end && sscanf(data + 2 * n, "%2hhx", &buf[n]) == 1;) n++;
        if (!n) n = -1;
    }
    fclose(f);
    return n;
}

/* bytes read, or -1: secured container first (coding, calibration), then hwinfo, early */
static int from_erg(uint32_t id, void *buf, uint32_t size)
{
    static const int order[] = { 1, 0, 2 };
    for (int i = 0; i < 3; i++) {
        uint32_t n = 0;
        if (erg_container_read_key(order[i], id & 0xffff, buf, size, &n) >= 0) return (int)n;
    }
    return -1;
}

#define REAL(fn) static __typeof__(&fn) real; if (!real) *(void **)&real = dlsym(RTLD_NEXT, #fn)

int pclInitLibrary(const char *app, int mode)
{
    REAL(pclInitLibrary);
    if (real) real(app, mode); /* fails without the persistence daemons: not needed here */
    return 0;
}

int pclKeyReadData(unsigned ldbid, const char *name, unsigned user, unsigned seat, unsigned char *buf, int size)
{
    const struct key *k = find(name);
    int n;
    REAL(pclKeyReadData);
    n = k && size > 0 ? from_erg(k->id, buf, (uint32_t)size) : -1;
    if (n < 0 && real) n = real(ldbid, name, user, seat, buf, size);
    if (n < 0 && k && size > 0) n = registry_default(name, buf, size);
    if (getenv("PCL_ERG_LOG")) fprintf(stderr, "pcl_erg: %s -> %d%s\n", name, n, k ? "" : " (not erg)");
    return n;
}

int pclKeyGetSize(unsigned ldbid, const char *name, unsigned user, unsigned seat)
{
    unsigned char buf[8192];
    const struct key *k = find(name);
    int n;
    REAL(pclKeyGetSize);
    n = k ? from_erg(k->id, buf, sizeof buf) : -1;
    if (n < 0 && real) n = real(ldbid, name, user, seat);
    return n < 0 && k ? registry_default(name, buf, sizeof buf) : n;
}

int pclKeyWriteData(unsigned ldbid, const char *name, unsigned user, unsigned seat, unsigned char *buf, int size)
{
    static int daemons = -1;
    REAL(pclKeyWriteData);
    if (daemons < 0) daemons = !access("/run/pcl-erg-daemons", F_OK);
    if (daemons && real && !find(name)) return real(ldbid, name, user, seat, buf, size);
    if (getenv("PCL_ERG_LOG")) fprintf(stderr, "pcl_erg: write %s dropped\n", name);
    return size;
}
