// SPDX-License-Identifier: GPL-3.0-or-later
/* Preloaded into every process of the virtual NAC: the character devices of the vehicle
 * microcontroller (/dev/vuc_NAME, driver ntw.ko) become SOCK_SEQPACKET connections to vucd
 * (/run/vuc/NAME), one message per read/write. Only open() is intercepted. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

static int vuc_connect(const char *name, int flags)
{
    struct sockaddr_un a = { .sun_family = AF_UNIX };
    if (strlen(name) >= sizeof a.sun_path - 10)
        return -1;
    strcpy(a.sun_path, "/run/vuc/");
    strcat(a.sun_path, name);
    int fd = socket(AF_UNIX, SOCK_SEQPACKET | (flags & O_CLOEXEC ? SOCK_CLOEXEC : 0) |
                             (flags & O_NONBLOCK ? SOCK_NONBLOCK : 0), 0);
    if (fd >= 0 && connect(fd, (struct sockaddr *)&a, sizeof a) != 0) {
        close(fd);
        errno = ENODEV;
        return -1;
    }
    return fd;
}

static int redirect(const char *symbol, const char *path, int flags, mode_t mode)
{
    static int (*real_open)(const char *, int, ...), (*real_open64)(const char *, int, ...);
    int (**real)(const char *, int, ...) = symbol[4] ? &real_open64 : &real_open;
    if (path) {
        if (!strncmp(path, "/dev/vuc_", 9))
            return vuc_connect(path + 9, flags);
        if (!strcmp(path, "/sys/bus/vuc/drivers/vuc_rtp/sync_state"))
            path = "/run/vuc.sync_state";
        else if (!strcmp(path, "/sys/class/block/mmcblk1boot0/force_ro"))      /* made by early-init-qemu.sh */
            path = "/run/emmcboot0.force_ro";
    }
    if (!*real)
        *(void **)real = dlsym(RTLD_NEXT, symbol);
    return (*real)(path, flags, mode);
}

#define INTERCEPT(name, symbol)                          \
    int name(const char *path, int flags, ...)           \
    {                                                    \
        va_list ap;                                      \
        va_start(ap, flags);                             \
        mode_t mode = va_arg(ap, mode_t);                \
        va_end(ap);                                      \
        return redirect(symbol, path, flags, mode);      \
    }                                                    \
    int __##name##_2(const char *path, int flags) { return redirect(symbol, path, flags, 0); }

INTERCEPT(open, "open")
INTERCEPT(open64, "open64")

/* virtual-nac.sh --gpu: the programs' Mesa draws through the server that virgld reaches on the PC, and each
 * program keeps one drawing thread (that Mesa uses its one connection to the server without a lock) */
__attribute__((constructor)) static void gpu(void)
{
    if (!access("/qemu/gpu", F_OK)) {
        setenv("GALLIUM_DRIVER", "virpipe", 1);
        setenv("QSG_RENDER_LOOP", "basic", 1);
    }
}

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

/* uifwk::zones::DistriDog::bark(): the UIFramework kills an application whose zone does not answer
 * in time, which under emulation (no GPU, emulated CPU) happens to healthy applications. */
void _ZN5uifwk5zones9DistriDog4barkEv(void *self) {}
