// SPDX-License-Identifier: GPL-3.0-or-later
/* For the PC's virgl_test_server (virglrenderer), preloaded into it by factory.py --gpu: the capability
 * block it sends, cut to the size the Mesa of the emulated side knows.
 *
 * That Mesa is 20.3.5 (2021). Its vtest client reads the part of the block it does not know into a
 * buffer of 308 bytes on its stack (virgl_vtest_send_get_caps, "struct virgl_caps_v1 dummy"): with a
 * server of today the unknown part is longer than that, and the program stops with "stack smashing
 * detected". The block only ever grew at its end, so its first 692 bytes are what that Mesa expects. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

enum { KNOWN = 692 };       /* sizeof(struct virgl_caps_v2) in Mesa 20.3.5 */

static uint32_t full_size(uint32_t set, uint32_t *version)
{
    static void (*real)(uint32_t, uint32_t *, uint32_t *);
    uint32_t size = 0;
    if (!real)
        real = (void (*)(uint32_t, uint32_t *, uint32_t *))dlsym(RTLD_NEXT, "virgl_renderer_get_cap_set");
    real(set, version, &size);
    return size;
}

void virgl_renderer_get_cap_set(uint32_t set, uint32_t *max_ver, uint32_t *max_size)
{
    uint32_t size = full_size(set, max_ver);
    *max_size = set == 2 && size > KNOWN ? KNOWN : size;
}

void virgl_renderer_fill_caps(uint32_t set, uint32_t version, void *caps)
{
    static void (*real)(uint32_t, uint32_t, void *);
    uint32_t ignored, size = full_size(set, &ignored);
    if (!real)
        real = (void (*)(uint32_t, uint32_t, void *))dlsym(RTLD_NEXT, "virgl_renderer_fill_caps");
    if (set != 2 || size <= KNOWN) {
        real(set, version, caps);
        return;
    }
    void *whole = calloc(1, size);      /* the caller's buffer has the size we announced */
    if (!whole)
        abort();
    real(set, version, whole);
    memcpy(caps, whole, KNOWN);
    free(whole);
}
