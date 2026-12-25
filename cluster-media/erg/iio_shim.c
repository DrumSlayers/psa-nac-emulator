// SPDX-License-Identifier: GPL-3.0-or-later
/* Preload for a NAC without Continental's kernel (QEMU): /proc/oip/ssw/shm_access/iio_XXXX,
 * the kernel's shared memory of the persistence images, is replaced by plain files in
 * $IIO_DIR (default /var/lib/nac-iio), filled by extract.py from the car's dump. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define KERNEL "/proc/oip/ssw/shm_access/"
#define GET_SIZE 0x80045f02u

static const char *redirect(const char *path, char *buf, size_t n)
{
    if (strncmp(path, KERNEL, sizeof KERNEL - 1)) return path;
    const char *dir = getenv("IIO_DIR");
    snprintf(buf, n, "%s/%s", dir ? dir : "/var/lib/nac-iio", path + sizeof KERNEL - 1);
    return buf;
}

#define OPEN(name)                                                  \
    int name(const char *path, int flags, ...)                      \
    {                                                               \
        static int (*real)(const char *, int, ...);                 \
        char buf[256];                                              \
        va_list ap; mode_t mode;                                    \
        va_start(ap, flags); mode = va_arg(ap, mode_t); va_end(ap); \
        if (!real) *(void **)&real = dlsym(RTLD_NEXT, #name);       \
        return real(redirect(path, buf, sizeof buf), flags, mode);  \
    }
OPEN(open)
OPEN(open64)

int ioctl(int fd, unsigned long request, ...)
{
    static int (*real)(int, unsigned long, void *);
    va_list ap; void *arg;
    va_start(ap, request); arg = va_arg(ap, void *); va_end(ap);
    if (!real) *(void **)&real = dlsym(RTLD_NEXT, "ioctl");
    if (request == GET_SIZE) {
        struct stat st;
        char link[64], target[256];
        ssize_t n;
        snprintf(link, sizeof link, "/proc/self/fd/%d", fd);
        n = readlink(link, target, sizeof target - 1);
        if (n > 0 && (target[n] = 0, strstr(target, "/iio_")) && !fstat(fd, &st)) {
            *(unsigned *)arg = (unsigned)st.st_size;
            return 0;
        }
    }
    return real(fd, request, arg);
}
