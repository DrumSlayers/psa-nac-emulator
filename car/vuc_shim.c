// SPDX-License-Identifier: GPL-3.0-or-later
/* LD_PRELOAD for the factory SensorFramework under qemu: the two VuC files that
 * libCanPlugIn.so opens are served by bsi.py instead of a kernel driver.
 *
 *   /dev/vuc_can      one SOCK_SEQPACKET connection to $VUC_SOCKET, so read() and
 *                     write() keep one message per call. Every open() is a dup of
 *                     it (the plugin opens it once to read and once to write).
 *   .../sync_state    a pipe holding "1": the VuC is synchronised.
 *
 * Only open() is intercepted; the plugin's own read, write and close are real.
 * Also here: the gyro thread's sleep, see oslib_TaskMilliSleep below. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#define VUC_DEVICE "/dev/vuc_can"
#define VUC_SYNC "/sys/bus/vuc/drivers/vuc_rtp/sync_state"

static int device(void)
{
    static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
    static int fd = -1;
    struct sockaddr_un a = { .sun_family = AF_UNIX };
    const char *path = getenv("VUC_SOCKET");
    int copy = -1;
    if (!path || strlen(path) >= sizeof a.sun_path) {
        errno = ENODEV;
        return -1;
    }
    strcpy(a.sun_path, path);
    pthread_mutex_lock(&lock);
    if (fd < 0) {
        fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0);
        if (fd >= 0 && connect(fd, (struct sockaddr *)&a, sizeof a) != 0) {
            close(fd);
            fd = -1;
            errno = ENODEV;
        }
    }
    if (fd >= 0) copy = dup(fd);
    pthread_mutex_unlock(&lock);
    return copy;
}

static int synchronised(void)
{
    int p[2];
    if (pipe(p)) return -1;
    if (write(p[1], "1", 1) != 1) {
        close(p[0]);
        p[0] = -1;
    }
    close(p[1]);
    return p[0];
}

/* real: the cached libc function (dlsym takes the loader's lock: once per symbol, not at every open) */
static int vuc_open(int (**real)(const char *, int, ...), const char *symbol, const char *path, int flags, mode_t mode)
{
    if (!strcmp(path, VUC_DEVICE)) return device();
    if (!strcmp(path, VUC_SYNC)) return synchronised();
    if (!*real) *(void **)real = dlsym(RTLD_NEXT, symbol);
    return (*real)(path, flags, mode);
}

#define INTERCEPT(name)                                   \
    int name(const char *path, int flags, ...)            \
    {                                                     \
        static int (*real)(const char *, int, ...);       \
        va_list ap;                                       \
        mode_t mode;                                      \
        va_start(ap, flags);                              \
        mode = va_arg(ap, mode_t);                        \
        va_end(ap);                                       \
        return vuc_open(&real, #name, path, flags, mode); \
    }

INTERCEPT(open)
INTERCEPT(open64)

/* SensorFramework's gyro thread sleeps for the time Gyro::doDataAcquisition() gives it (libgyro3dPlugIn.so).
 * There is no gyro here: it gives 0, and the thread ran flat out, most of one processor in nanosleep(0).
 * This stands in for liboslib's function, with a zero sleep lasting 40 ms. */
int oslib_TaskMilliSleep(int ms)
{
    if (ms < 0)
        return 23;
    struct timespec t = { ms / 1000, ms % 1000 * 1000000L };
    if (!ms)
        t.tv_nsec = 40000000;
    while (nanosleep(&t, &t) && errno == EINTR)
        ;
    return 0;
}
