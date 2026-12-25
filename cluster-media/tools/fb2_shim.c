// SPDX-License-Identifier: GPL-3.0-or-later
/* TEST ONLY. /dev/fb2 of the NAC (the LVDS link to the cluster) replaced by a
 * recorder: ExportProtocol's two private ioctls are printed, with the memory the
 * argument points to.
 * With FB2_DIR set, nothing is printed: every frame sent is written whole, as one
 * file DIR/NNNNNN, for the reader that plays the cluster (../../cockpit). */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#define CREATE 0x40144641u
#define SEND 0x40144643u
#define BUFFER 0x400000
#define PICTURE 1440000u

static int fb = -1;

static void dump(const char *what, const void *p, size_t n)
{
    char line[64 + 2 * 8192];
    const unsigned char *b = p;
    size_t i, o = (size_t)sprintf(line, "fb2 %s ", what);
    if (n > 8192) n = 8192;
    for (i = 0; i < n; i++) o += (size_t)sprintf(line + o, "%02x", b[i]);
    line[o++] = '\n';
    static int log = -1;
    static int (*real)(const char *, int, ...);
    if (!real) *(void **)&real = dlsym(RTLD_NEXT, "open");
    if (log < 0) log = real("/tmp/fb2.log", O_WRONLY | O_CREAT | O_APPEND, 0644);
    if (write(log, line, o) < 0) return;
}

#define OPEN(name)                                        \
    int name(const char *path, int flags, ...)            \
    {                                                     \
        static int (*real)(const char *, int, ...);       \
        va_list ap;                                       \
        mode_t mode;                                      \
        va_start(ap, flags);                              \
        mode = va_arg(ap, mode_t);                        \
        va_end(ap);                                       \
        if (!real) *(void **)&real = dlsym(RTLD_NEXT, #name); \
        if (!strcmp(path, "/dev/fb2"))                    \
            return fb = real("/dev/null", O_RDWR);        \
        return real(path, flags, mode);                   \
    }
OPEN(open)
OPEN(open64)

static void frame(const char *dir, const void *p, size_t n)
{
    static unsigned count;
    char part[512], path[512];
    FILE *f;
    snprintf(part, sizeof part, "%s/.part", dir);
    snprintf(path, sizeof path, "%s/%06u", dir, count++);
    if (!(f = fopen(part, "w"))) return;
    int whole = fwrite(p, 1, n, f) == n;
    if (!fclose(f) && whole) rename(part, path);
}

/* What ExportProtocol has placed in each channel buffer, whether or not it has
 * been sent yet: the text objects, by the channel they are in. */
static unsigned char *channel[8];
static int channels;

static void *watch(void *unused)
{
    static unsigned last[8];
    for (;;) {
        usleep(2000);
        for (int c = 0; c < channels; c++) {
            unsigned sum = 0;
            const unsigned char *at = channel[c] + 0xaf000;
            for (int i = 0; i < 4096; i++) sum = sum * 31 + at[i];
            if (sum != last[c]) {
                char what[48];
                last[c] = sum;
                snprintf(what, sizeof what, "holds channel %d", c);
                dump(what, at, 4096);
            }
        }
    }
    return unused;
}

int ioctl(int fd, unsigned long request, ...)
{
    static int (*real)(int, unsigned long, void *);
    va_list ap;
    void *arg;
    va_start(ap, request);
    arg = va_arg(ap, void *);
    va_end(ap);
    if (!real) *(void **)&real = dlsym(RTLD_NEXT, "ioctl");
    if (fd == fb && (request == CREATE || request == SEND)) {
        const char *dir = getenv("FB2_DIR");
        uint32_t w[5];
        if (request == CREATE) {
            /* out: offset 8 = the channel's shared buffer, filled by ExportProtocol */
            void *buffer = mmap(NULL, BUFFER, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
            if (!dir) dump("create", arg, 3);
            if (!dir && channels < 8) {
                channel[channels++] = buffer;
                if (channels == 1) {
                    pthread_t t;
                    pthread_create(&t, NULL, watch, NULL);
                }
            }
            w[0] = BUFFER;
            w[1] = (uint32_t)(uintptr_t)buffer;
            w[2] = 0;
            memcpy((char *)arg + 4, w, 12);
        } else {
            memcpy(w, arg, sizeof w);
            /* offset 4 = the buffer, offset 16 = bytes to send; the first 1440000
             * bytes are the picture area, objects follow it */
            const unsigned char *buffer = (const void *)(uintptr_t)w[1];
            char what[32];
            snprintf(what, sizeof what, "send %u", w[4]);
            if (dir) {
                if (w[4] <= BUFFER) frame(dir, buffer, w[4]);
            } else if (w[4] <= BUFFER && w[4] > PICTURE)
                dump(what, buffer + PICTURE, w[4] - PICTURE);
            else if (w[4] <= BUFFER)
                dump(what, buffer, w[4]);
        }
        return 0;
    }
    return real(fd, request, arg);
}
