// SPDX-License-Identifier: GPL-3.0-or-later
/* Software stand-in for the part of Vivante libGAL (galcore 5.0.11) that the NAC's compositor
 * output plugin (libwlxs-viv-output.so) uses, preloaded into winston only. Surfaces are plain
 * memory, "addresses" are pointers (32-bit process) and the 2D engine blits with the CPU.
 * Signatures: Vivante HAL headers and the plugin's call sites. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <linux/fb.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <unistd.h>

enum { OK = 0, ERR_ARG = -1 };
enum { FMT_R5G6B5 = 209, FMT_X8R8G8B8 = 211, FMT_A8R8G8B8 = 212, FMT_A8B8G8R8 = 306, FMT_X8B8G8R8 = 305,
       FMT_R8G8B8A8 = 213, FMT_B8G8R8A8 = 316, FMT_B8G8R8X8 = 315, FMT_R8G8B8X8 = 300 };
enum { BLEND_ZERO, BLEND_ONE, BLEND_STRAIGHT, BLEND_INVERSED };

typedef struct { int32_t left, top, right, bottom; } rect_t;

typedef struct surf {
    int refs, w, h, stride, format, type, color_type, owns;
    uint8_t *mem;
    uint32_t phys;                  /* address the caller uses when it is not the mapping (framebuffer) */
    struct surf *next;
} surf_t;

static surf_t *wrapped;             /* surfaces over foreign memory with a physical address */

typedef struct {
    uint8_t *src, *dst;
    int sstride, sformat, sw, sh, dstride, dwidth, dformat;
    rect_t srect, clip;
    int blend, sfactor, dfactor, sga_mode;
    uint32_t global_color;
    int src_premultiply, global_multiply;
} engine_t;

static engine_t engine;
/* first row of the framebuffer mapping (the lowest wrapped surface), and its end */
static uint8_t *screen_base(uint8_t **end)
{
    uint8_t *base = NULL, *top = NULL;
    for (surf_t *s = wrapped; s; s = s->next) {
        if (!base || s->mem < base)
            base = s->mem;
        if (!top || s->mem + (size_t)s->stride * s->h > top)
            top = s->mem + (size_t)s->stride * s->h;
    }
    if (end)
        *end = top;
    return base;
}

/* rows, relative to their page, drawn into the framebuffer since the last page flip */
static int dirty_lo = INT32_MAX, dirty_hi;

static void mark_dirty(int y0, int y1)
{
    uint8_t *top, *base = screen_base(&top);
    uint8_t *lo = engine.dst + (size_t)y0 * engine.dstride, *hi = engine.dst + (size_t)y1 * engine.dstride;
    if (!base || lo < base || hi > top)
        return;                                 /* off-screen surface */
    int first = (lo - base) / engine.dstride, height = wrapped->h;
    first %= height;
    if (first < dirty_lo)
        dirty_lo = first;
    if (first + (y1 - y0) > dirty_hi)
        dirty_hi = first + (y1 - y0);
}

/* The compositor draws its two pages in turn, layer by layer, and shows a page when it is complete. The fbdev
 * emulation of QEMU's virtio-gpu only ever sends the first screen of the framebuffer to the display, whatever the
 * panning. Drawn in the framebuffer itself, every other picture was therefore on display while it was being made: a
 * layer on top, as the keyboard, went away and came back. So the plugin gets memory of its own in place of the
 * framebuffer, and flip() copies complete pictures only. */
void *mmap(void *address, size_t size, int prot, int flags, int fd, off_t offset)
{
    enum { FB_MAJOR = 29 };                     /* /dev/fb* */
    struct stat st;
    if (fd >= 0 && !fstat(fd, &st) && S_ISCHR(st.st_mode) && major(st.st_rdev) == FB_MAJOR) {
        flags = MAP_PRIVATE | MAP_ANONYMOUS;
        fd = -1;
        offset = 0;
    }
    static void *(*real)(void *, size_t, int, int, int, off_t);
    if (!real)
        *(void **)&real = dlsym(RTLD_NEXT, "mmap");
    return real(address, size, prot, flags, fd, offset);
}

/* A page flip copies what was drawn in the new page to the first screen of the framebuffer, with write(): the
 * emulation does not notice every write through a mapping. */
static int flip(int fd, const struct fb_var_screeninfo *var)
{
    uint8_t *base = screen_base(NULL);
    if (base && dirty_lo < dirty_hi) {
        size_t stride = wrapped->stride;
        int hi = dirty_hi > (int)var->yres ? (int)var->yres : dirty_hi;
        if (pwrite(fd, base + (var->yoffset + dirty_lo) * stride, (hi - dirty_lo) * stride, dirty_lo * stride) < 0)
            perror("galsw: /dev/fb0");
        dirty_lo = INT32_MAX;
        dirty_hi = 0;
    }
    usleep(16000);                              /* stands for the vertical sync the plugin waits for */
    return 0;
}

int ioctl(int fd, unsigned long request, ...)
{
    va_list ap;
    va_start(ap, request);
    void *arg = va_arg(ap, void *);
    va_end(ap);
    if (request == FBIOPAN_DISPLAY)
        return flip(fd, arg);
    return syscall(SYS_ioctl, fd, request, arg);
}

static int bytes_pp(int format) { return format == FMT_R5G6B5 ? 2 : 4; }

/* address given to the 2D engine -> mapped memory */
static uint8_t *resolve(uint32_t address)
{
    for (surf_t *s = wrapped; s; s = s->next)
        if (address - s->phys < (uint32_t)s->stride * s->h)
            return s->mem + (address - s->phys);
    return (uint8_t *)(uintptr_t)address;
}

/* ---- pixels, always handled as A8R8G8B8 */
static inline uint32_t load(const uint8_t *p, int format)
{
    uint32_t v;
    if (format == FMT_R5G6B5) {
        uint16_t c = *(const uint16_t *)p;
        uint32_t r = c >> 11, g = (c >> 5) & 63, b = c & 31;
        return 0xff000000u | (r << 19 | (r >> 2) << 16) | (g << 10 | (g >> 4) << 8) | b << 3 | b >> 2;
    }
    v = *(const uint32_t *)p;
    switch (format) {
    case FMT_X8R8G8B8: return v | 0xff000000u;
    case FMT_X8B8G8R8: v |= 0xff000000u; /* fall through */
    case FMT_A8B8G8R8: return (v & 0xff00ff00u) | (v & 0xff) << 16 | ((v >> 16) & 0xff);
    case FMT_B8G8R8X8: v |= 0xff; /* fall through */
    case FMT_B8G8R8A8: return __builtin_bswap32(v);
    case FMT_R8G8B8X8: v |= 0xff; /* fall through */
    case FMT_R8G8B8A8: return v >> 8 | v << 24;
    default: return v;
    }
}

static inline void store(uint8_t *p, int format, uint32_t v)
{
    switch (format) {
    case FMT_R5G6B5:
        *(uint16_t *)p = ((v >> 8) & 0xf800) | ((v >> 5) & 0x7e0) | ((v >> 3) & 0x1f);
        return;
    case FMT_A8B8G8R8:
    case FMT_X8B8G8R8: v = (v & 0xff00ff00u) | (v & 0xff) << 16 | ((v >> 16) & 0xff); break;
    case FMT_B8G8R8A8:
    case FMT_B8G8R8X8: v = __builtin_bswap32(v); break;
    case FMT_R8G8B8A8:
    case FMT_R8G8B8X8: v = v << 8 | v >> 24; break;
    }
    *(uint32_t *)p = v;
}

static inline uint32_t mul8(uint32_t a, uint32_t b) { uint32_t t = a * b + 128; return (t + (t >> 8)) >> 8; }

static inline uint32_t scale(uint32_t v, uint32_t f)
{
    return mul8(v >> 24, f) << 24 | mul8((v >> 16) & 0xff, f) << 16 | mul8((v >> 8) & 0xff, f) << 8 | mul8(v & 0xff, f);
}

static inline uint32_t add_sat(uint32_t a, uint32_t b)
{
    uint32_t r = 0;
    for (int shift = 0; shift < 32; shift += 8) {
        uint32_t c = ((a >> shift) & 0xff) + ((b >> shift) & 0xff);
        r |= (c > 255 ? 255 : c) << shift;
    }
    return r;
}

static inline uint32_t factor(int mode, uint32_t other_alpha)
{
    return mode == BLEND_ONE ? 255 : mode == BLEND_STRAIGHT ? other_alpha : mode == BLEND_INVERSED ? 255 - other_alpha : 0;
}

static inline void put(uint8_t *d, uint32_t s)
{
    uint32_t ga = engine.global_color >> 24;
    if (engine.src_premultiply)
        s = (s & 0xff000000u) | (scale(s, s >> 24) & 0x00ffffffu);
    if (engine.global_multiply == 1 && ga != 255)
        s = scale(s, ga);
    if (!engine.blend) {
        store(d, engine.dformat, s);
        return;
    }
    uint32_t sa = s >> 24, dv = load(d, engine.dformat), da = dv >> 24;
    uint32_t fs = factor(engine.sfactor, da), fd = factor(engine.dfactor, sa);
    if (fs == 255 && fd == 0)
        store(d, engine.dformat, s);
    else if (fs == 255 && fd == 255 - sa)
        store(d, engine.dformat, sa == 255 ? s : sa == 0 && !(s & 0x00ffffffu) ? dv : add_sat(s, scale(dv, fd)));
    else
        store(d, engine.dformat, add_sat(scale(s, fs), scale(dv, fd)));
}

/* copy dst rectangle (already clipped to the target) from a source sampled at (sx0 + x*fx, sy0 + y*fy), 16.16 */
static void composite(int x0, int y0, int x1, int y1, int64_t sx0, int64_t sy0, int32_t fx, int32_t fy)
{
    int sbpp = bytes_pp(engine.sformat), dbpp = bytes_pp(engine.dformat);
    int straight_copy = !engine.blend && !engine.src_premultiply && engine.global_multiply != 1 && fx == 65536 &&
                        fy == 65536 && sbpp == 4 && dbpp == 4 &&
                        (engine.sformat == engine.dformat ||
                         (engine.sformat == FMT_A8R8G8B8 && engine.dformat == FMT_X8R8G8B8));
    mark_dirty(y0, y1);
    for (int y = y0; y < y1; y++) {
        int sy = (int)((sy0 + (int64_t)(y - y0) * fy) >> 16);
        if (sy < 0 || sy >= engine.sh)
            continue;
        const uint8_t *srow = engine.src + (size_t)sy * engine.sstride;
        uint8_t *d = engine.dst + (size_t)y * engine.dstride + x0 * dbpp;
        if (straight_copy) {
            int sx = (int)(sx0 >> 16), n = x1 - x0;
            if (sx >= 0 && sx + n <= engine.sw)
                memcpy(d, srow + sx * 4, (size_t)n * 4);
            continue;
        }
        int64_t fsx = sx0;
        for (int x = x0; x < x1; x++, d += dbpp, fsx += fx) {
            int sx = (int)(fsx >> 16);
            if (sx >= 0 && sx < engine.sw)
                put(d, load(srow + sx * sbpp, engine.sformat));
        }
    }
}

static int intersect(rect_t *r, const rect_t *c)
{
    if (r->left < c->left) r->left = c->left;
    if (r->top < c->top) r->top = c->top;
    if (r->right > c->right) r->right = c->right;
    if (r->bottom > c->bottom) r->bottom = c->bottom;
    return r->left < r->right && r->top < r->bottom;
}

/* ---- gco2D */
int gco2D_SetClipping(void *e, const rect_t *r) { engine.clip = *r; return OK; }
int gco2D_SetSource(void *e, const rect_t *r) { engine.srect = *r; return OK; }

int gco2D_SetGenericSource(void *e, const uint32_t *addr, uint32_t naddr, const uint32_t *stride, uint32_t nstride,
                           int tiling, int format, int rotation, uint32_t w, uint32_t h)
{
    engine.src = resolve(addr[0]);
    engine.sstride = stride[0];
    engine.sformat = format;
    engine.sw = w;
    engine.sh = h;
    return OK;
}

int gco2D_SetTarget(void *e, uint32_t address, uint32_t stride, int rotation, uint32_t width)
{
    engine.dst = resolve(address);
    engine.dstride = stride;
    return OK;
}

int gco2D_Blit(void *e, uint32_t count, const rect_t *rects, uint8_t fg, uint8_t bg, int dformat)
{
    engine.dformat = dformat;
    for (uint32_t i = 0; i < count; i++) {
        rect_t r = rects[i];
        if (!intersect(&r, &engine.clip))
            continue;
        composite(r.left, r.top, r.right, r.bottom,
                  (int64_t)(engine.srect.left + r.left - rects[i].left) << 16,
                  (int64_t)(engine.srect.top + r.top - rects[i].top) << 16, 65536, 65536);
    }
    return OK;
}

int gco2D_FilterBlitEx2(void *e, const uint32_t *saddr, uint32_t nsaddr, const uint32_t *sstride, uint32_t nsstride,
                        int stiling, int sformat, int srot, uint32_t sw, uint32_t sh, const rect_t *srect,
                        const uint32_t *daddr, uint32_t ndaddr, const uint32_t *dstride, uint32_t ndstride,
                        int dtiling, int dformat, int drot, uint32_t dw, uint32_t dh, const rect_t *drect,
                        const rect_t *dsub)
{
    int width = drect->right - drect->left, height = drect->bottom - drect->top;
    if (width <= 0 || height <= 0)
        return OK;
    engine.src = resolve(saddr[0]);
    engine.sstride = sstride[0];
    engine.sformat = sformat;
    engine.sw = sw;
    engine.sh = sh;
    engine.dst = resolve(daddr[0]);
    engine.dstride = dstride[0];
    engine.dformat = dformat;
    int32_t fx = (int32_t)(((int64_t)(srect->right - srect->left) << 16) / width);
    int32_t fy = (int32_t)(((int64_t)(srect->bottom - srect->top) << 16) / height);
    rect_t r = { drect->left + dsub->left, drect->top + dsub->top, drect->left + dsub->right, drect->top + dsub->bottom };
    rect_t bounds = { 0, 0, (int)dw, (int)dh };
    if (!intersect(&r, &bounds))
        return OK;
    composite(r.left, r.top, r.right, r.bottom,
              ((int64_t)srect->left << 16) + (int64_t)(r.left - drect->left) * fx + fx / 2,
              ((int64_t)srect->top << 16) + (int64_t)(r.top - drect->top) * fy + fy / 2, fx, fy);
    return OK;
}

int gco2D_EnableAlphaBlendAdvanced(void *e, int salpha, int dalpha, int sga, int dga, int sfactor, int dfactor)
{
    engine.blend = 1;
    engine.sga_mode = sga;
    engine.sfactor = sfactor;
    engine.dfactor = dfactor;
    return OK;
}
int gco2D_DisableAlphaBlend(void *e) { engine.blend = 0; return OK; }
int gco2D_SetSourceGlobalColorAdvanced(void *e, uint32_t color) { engine.global_color = color; return OK; }
int gco2D_SetPixelMultiplyModeAdvanced(void *e, int spre, int dpre, int sglobal, int ddemul)
{
    engine.src_premultiply = spre;
    engine.global_multiply = sglobal;
    return OK;
}
int gco2D_Flush(void *e) { return OK; }

/* ---- HAL, OS */
int gcoHAL_Commit(void *hal, int stall) { return OK; }
int gcoHAL_Get2DEngine(void *hal, void **e)
{
    engine.global_color = 0xff000000u;
    *e = &engine;
    return OK;
}
int gcoOS_InitLocalDisplayInfo(void *in, void *out) { return OK; }
int gcoOS_DeviceControl(void *os, uint32_t code, void *in, size_t insize, void *out, size_t outsize)
{
    /* only the version query: gcsHAL_INTERFACE, version union at 0x20 */
    uint32_t *o = out;
    o[8] = 5, o[9] = 0, o[10] = 11, o[11] = 41671;
    return OK;
}

/* ---- gcoSURF */
static surf_t *new_surf(int w, int h, int type, int format)
{
    surf_t *s = calloc(1, sizeof *s);
    s->refs = 1;
    s->w = w;
    s->h = h;
    s->type = type;
    s->format = format;
    s->stride = ((w + 15) & ~15) * bytes_pp(format);
    return s;
}

int gcoSURF_Construct(void *hal, int w, int h, int depth, int type, int format, int pool, surf_t **out)
{
    surf_t *s = new_surf(w, h, type, format);
    if (pool != 8) {                /* 8: the caller maps its own memory right after */
        s->mem = calloc((size_t)s->h, s->stride);
        s->owns = 1;
        if (!s->mem) {
            free(s);
            return -3;
        }
    } else {
        s->stride = w * bytes_pp(format);
    }
    *out = s;
    return OK;
}

int gcoSURF_ConstructWrapper(void *hal, surf_t **out)
{
    *out = new_surf(0, 0, 0, FMT_A8R8G8B8);
    return OK;
}

int gcoSURF_SetBuffer(surf_t *s, int type, int format, uint32_t stride, void *logical, uint32_t physical)
{
    s->type = type;
    s->format = format;
    s->stride = stride;
    s->mem = logical;
    s->phys = physical;
    return OK;
}

int gcoSURF_SetWindow(surf_t *s, int x, int y, int w, int h)
{
    s->w = w;
    s->h = h;
    if (s->phys != 0xffffffffu) {
        s->next = wrapped;
        wrapped = s;
    }
    return OK;
}

int gcoSURF_MapUserSurface(surf_t *s, uint32_t alignment, void *logical, uint32_t physical)
{
    s->mem = logical;
    return OK;
}

int gcoSURF_ReferenceSurface(surf_t *s) { s->refs++; return OK; }

int gcoSURF_Destroy(surf_t *s)
{
    if (--s->refs)
        return OK;
    for (surf_t **p = &wrapped; *p; p = &(*p)->next)
        if (*p == s) {
            *p = s->next;
            break;
        }
    if (s->owns)
        free(s->mem);
    free(s);
    return OK;
}

int gcoSURF_Lock(surf_t *s, uint32_t *address, void **memory)
{
    if (address)
        address[0] = (uint32_t)(uintptr_t)s->mem;
    if (memory)
        memory[0] = s->mem;
    return OK;
}
int gcoSURF_Unlock(surf_t *s, void *memory) { return OK; }

int gcoSURF_GetSize(surf_t *s, int *w, int *h, int *depth)
{
    if (w) *w = s->w;
    if (h) *h = s->h;
    return OK;
}
int gcoSURF_GetAlignedSize(surf_t *s, int *w, int *h, int *stride)
{
    if (w) *w = s->stride / bytes_pp(s->format);
    if (h) *h = s->h;
    if (stride) *stride = s->stride;
    return OK;
}
int gcoSURF_GetFormat(surf_t *s, int *type, int *format)
{
    if (type) *type = s->type;
    if (format) *format = s->format;
    return OK;
}
int gcoSURF_GetTiling(surf_t *s, int *tiling) { *tiling = 1; return OK; }
int gcoSURF_SetColorType(surf_t *s, int type) { s->color_type = type; return OK; }
int gcoSURF_GetColorType(surf_t *s, int *type) { *type = s->color_type; return OK; }

/* format description, of which the plugin reads class (+8), bits per pixel (+0x10) and the
 * alpha field offset (+0x30) and width (+0x31) */
int gcoSURF_QueryFormat(int format, void **info)
{
    static uint32_t rgb565[16], xrgb[16], argb[16];
    uint32_t *p = format == FMT_R5G6B5 ? rgb565 : format == FMT_A8R8G8B8 || format == FMT_A8B8G8R8 ? argb : xrgb;
    p[2] = 0x1194;
    *(uint8_t *)(p + 4) = bytes_pp(format) * 8;
    ((uint8_t *)p)[0x30] = p == argb ? 24 : 0;
    ((uint8_t *)p)[0x31] = p == argb ? 8 : 0;
    *info = p;
    return OK;
}

/* gcoSURF_CopyPixels(source, target, source x, y, target x, y, width, height) */
int gcoSURF_CopyPixels(surf_t *src, surf_t *dst, int sx, int sy, int tx, int ty, int w, int h)
{
    int sbpp = bytes_pp(src->format), dbpp = bytes_pp(dst->format);
    for (int y = 0; y < h; y++) {
        const uint8_t *s = src->mem + (size_t)(sy + y) * src->stride + sx * sbpp;
        uint8_t *d = dst->mem + (size_t)(ty + y) * dst->stride + tx * dbpp;
        if (src->format == dst->format)
            memcpy(d, s, (size_t)w * sbpp);
        else
            for (int x = 0; x < w; x++)
                store(d + x * dbpp, dst->format, load(s + x * sbpp, src->format));
    }
    return OK;
}
