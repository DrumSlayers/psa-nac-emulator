// SPDX-License-Identifier: GPL-3.0-or-later
/* Bench only: observes what goes through SSL_read/SSL_write, placed LAST in LD_PRELOAD.
 * What it sees is therefore what really leaves for / arrives from the phone, after any
 * library placed before it has rewritten it. Logs to /tmp/bench-tap.log. No libc headers. */
typedef __builtin_va_list va_list;
#define va_start __builtin_va_start
#define va_end __builtin_va_end
#define RTLD_NEXT ((void *)-1L)

typedef struct { const char *fname; void *fbase; const char *sname; void *saddr; } Dl_info;
struct timespec { long sec, nsec; };

int vsnprintf(char *, unsigned, const char *, va_list);
int snprintf(char *, unsigned, const char *, ...);
long write(int, const void *, unsigned);
int open(const char *, int, ...);
int close(int);
void *dlsym(void *, const char *);
char *getenv(const char *);
int strcmp(const char *, const char *);
int dladdr(const void *, Dl_info *);
int clock_gettime(int, struct timespec *);
int pthread_mutex_lock(void *);
int pthread_mutex_unlock(void *);

#define O_WRONLY 1
#define O_CREAT 0100
#define O_APPEND 02000
#define O_CLOEXEC 02000000

static int lock[16];            /* PTHREAD_MUTEX_INITIALIZER is all zeroes on glibc */
static char line[20000];

/* Each record opens its file: the driver takes away a file it has read, and the next record starts a new one,
 * so that a session of hours stays bounded on disk. */
static void append(const char *path, const void *a, unsigned na, const void *b, unsigned nb)
{
    int fd = open(path, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
    if (fd < 0) return;
    write(fd, a, na);
    if (nb) write(fd, b, nb);
    close(fd);
}

/* everything each TLS session reads, as [u32 length][plaintext], in /tmp/bench-read-<SSL>.bin: the
 * driver rebuilds the projected picture from it and the frame headers seen on the wire */
static void keep(const void *ssl, const unsigned char *p, unsigned n)
{
    char path[64];
    snprintf(path, sizeof path, "/tmp/bench-read-%p.bin", ssl);
    append(path, &n, 4, p, n);
}

static const char *base(const char *p)
{
    const char *b = p;
    for (; p && *p; p++) if (*p == '/') b = p + 1;
    return b ? b : "?";
}

static void record(const char *dir, const void *ssl, const unsigned char *p, int n, const void *caller)
{
    struct timespec ts;
    Dl_info di;
    int id, o, i, dump;

    if (n <= 0) return;
    pthread_mutex_lock(lock);
    clock_gettime(1, &ts);
    di.fname = 0;
    dladdr(caller, &di);
    id = n >= 2 ? p[0] << 8 | p[1] : -1;

    if (dir[0] == 'r') keep(ssl, p, n);

    o = snprintf(line, sizeof line, "%ld.%03ld %s ssl=%p by=%s len=%d id=%04x", ts.sec, ts.nsec / 1000000, dir, ssl,
                 base(di.fname), n, id & 0xffff);
    /* whole payload for the small control messages and the service discovery answer;
     * nothing secret goes through here: TLS records are already decrypted application data */
    dump = id == 6 || (id != 0 && n <= 96) ? n : n < 24 ? n : 24;
    if (dump > 8000) dump = 8000;
    o += snprintf(line + o, sizeof line - o, " data=");
    for (i = 0; i < dump && o < (int)sizeof line - 3; i++) o += snprintf(line + o, sizeof line - o, "%02x", p[i]);
    line[o++] = '\n';
    append("/tmp/bench-tap.log", line, o, 0, 0);
    pthread_mutex_unlock(lock);
}

int SSL_read(void *ssl, void *buf, int num)
{
    static int (*real)(void *, void *, int);
    int r;
    if (!real) *(void **)&real = dlsym(RTLD_NEXT, "SSL_read");
    r = real(ssl, buf, num);
    record("read ", ssl, buf, r, __builtin_return_address(0));
    /* BENCH_SENSOR6: no app of the phone asks for the fuel, so the receiver library is told that the phone's
     * request for the satellites (type 21) was one for the fuel (6): what it then sends really reaches the phone */
    if (r == 6 && getenv("BENCH_SENSOR6")) {
        unsigned char *p = buf;
        if (p[0] == 0x80 && p[1] == 1 && p[2] == 8 && p[3] == 21 && p[4] == 0x10) {
            Dl_info di;
            di.fname = 0;
            dladdr(__builtin_return_address(0), &di);
            if (!strcmp(base(di.fname), "libNmeAndroidAuto.so")) p[3] = 6;
        }
    }
    return r;
}

int SSL_write(void *ssl, const void *buf, int num)
{
    static int (*real)(void *, const void *, int);
    if (!real) *(void **)&real = dlsym(RTLD_NEXT, "SSL_write");
    record("write", ssl, buf, num, __builtin_return_address(0));
    return real(ssl, buf, num);
}
