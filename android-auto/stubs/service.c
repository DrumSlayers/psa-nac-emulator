// SPDX-License-Identifier: GPL-3.0-or-later
/* Bench only, preloaded LAST (after the libraries under test):
 *  - replaces the DLT writer, so that the factory logs land on stderr;
 *  - prints where a crash happened;
 *  - injects touches.
 * No libc headers: clang cross build against the NAC's own libraries. */
typedef __builtin_va_list va_list;
#define va_start __builtin_va_start
#define va_end __builtin_va_end
int snprintf(char *, unsigned, const char *, ...);
int vsnprintf(char *, unsigned, const char *, va_list);
long write(int, const void *, unsigned);
char *getenv(const char *);

static __thread char line[2048];
static __thread unsigned len;

static void add(const char *fmt, ...)
{
    va_list ap;
    int n;
    if (len >= sizeof line - 1) return;
    va_start(ap, fmt);
    n = vsnprintf(line + len, sizeof line - len, fmt, ap);
    va_end(ap);
    if (n > 0) len += (unsigned)n < sizeof line - len ? (unsigned)n : sizeof line - 1 - len;
}

/* DltContext of libdlt 2.11: id[4], log_level_pos, log_level_ptr, ... The factory code tests
 * *log_level_ptr before calling the writer, so the stub has to fill it. */
struct dltctx { char id[4]; int pos; signed char *level; signed char *trace; unsigned char mcnt; };
static signed char bench_level = 6, bench_trace = 0;

int dlt_check_library_version(const char *a, const char *b) { (void)a; (void)b; return 0; }
int dlt_register_app(const char *a, const char *b) { (void)a; (void)b; return 0; }
int dlt_register_context(struct dltctx *h, const char *id, const char *d)
{
    const char *e = getenv("BENCH_DLT_LEVEL");
    unsigned i;
    (void)d;
    if (e && e[0] >= '0' && e[0] <= '6') bench_level = e[0] - '0';
    for (i = 0; i < 4; i++) { h->id[i] = *id; if (*id) id++; }
    h->level = &bench_level;
    h->trace = &bench_trace;
    return 0;
}
int dlt_register_context_ll_ts(struct dltctx *h, const char *id, const char *d, int l, int t) { (void)l; (void)t; return dlt_register_context(h, id, d); }
int dlt_user_log_write_start(struct dltctx *h, void *log, int level)
{
    (void)log;
    if (level > bench_level) return 0;
    len = 0;
    add("DLT %.4s %d:", h->id, level);
    return 1;
}
int dlt_user_log_write_finish(void *log)
{
    (void)log;
    if (len >= sizeof line - 1) len = sizeof line - 2;
    line[len++] = '\n';
    write(2, line, len);
    len = 0;
    return 0;
}
int dlt_user_log_write_string(void *l, const char *s) { (void)l; add(" %s", s ? s : "(null)"); return 0; }
int dlt_user_log_write_utf8_string(void *l, const char *s) { return dlt_user_log_write_string(l, s); }
int dlt_user_log_write_constant_string(void *l, const char *s) { return dlt_user_log_write_string(l, s); }
int dlt_user_log_write_int(void *l, int v) { (void)l; add(" %d", v); return 0; }
int dlt_user_log_write_int32(void *l, int v) { (void)l; add(" %d", v); return 0; }
int dlt_user_log_write_uint(void *l, unsigned v) { (void)l; add(" %u", v); return 0; }
int dlt_user_log_write_uint8(void *l, unsigned char v) { (void)l; add(" %u", v); return 0; }
int dlt_user_log_write_uint32(void *l, unsigned v) { (void)l; add(" %u", v); return 0; }
int dlt_user_log_write_uint64(void *l, unsigned long long v) { (void)l; add(" %llu", v); return 0; }
int dlt_user_log_write_bool(void *l, unsigned char v) { (void)l; add(" %s", v ? "true" : "false"); return 0; }
int dlt_user_log_write_float32(void *l, float v) { (void)l; add(" %f", (double)v); return 0; }
int dlt_user_log_write_raw(void *l, void *p, unsigned short n)
{
    const unsigned char *b = p;
    unsigned i;
    (void)l;
    add(" [%u]", n);
    for (i = 0; i < n && i < 64; i++) add("%02x", b[i]);
    return 0;
}

/* A crash of the service leaves pc, lr and the code addresses found on the stack, each with the
 * module and offset it falls in, in service.log. */
struct sigact { void (*fn)(int, void *, void *); unsigned long mask[32]; int flags; void (*restorer)(void); };
typedef struct { const char *fname; void *fbase; const char *sname; void *saddr; } Dl_info;
int sigaction(int, const struct sigact *, struct sigact *);
int dladdr(const void *, Dl_info *);
int raise(int);

static void where(const char *what, unsigned long a)
{
    Dl_info d;
    char out[300];
    int n;
    if (!dladdr((void *)a, &d) || !d.fname) return;
    n = snprintf(out, sizeof out, "BENCH CRASH %s %08lx %s+0x%lx %s\n", what, a, d.fname, a - (unsigned long)d.fbase,
                 d.sname ? d.sname : "");
    write(2, out, n < (int)sizeof out ? n : (int)sizeof out - 1);
}

static void crashed(int sig, void *info, void *context)
{
    const unsigned long *r = (const unsigned long *)((const char *)context + 32);   /* ARM mcontext: r0... */
    const unsigned long *sp = (const unsigned long *)r[13];
    char out[80];
    int i;
    (void)info;
    write(2, out, snprintf(out, sizeof out, "BENCH CRASH signal %d\n", sig));
    where("pc", r[15]);
    where("lr", r[14]);
    for (i = 0; i < 512 && ((unsigned long)(sp + i) & 0xfff) != 0; i++) where("stack", sp[i]);
    raise(sig);                                                  /* SA_RESETHAND: now the default action */
}

__attribute__((constructor)) static void watch_crashes(void)
{
    static const int sigs[] = { 4, 6, 7, 8, 11 };                /* ILL ABRT BUS FPE SEGV */
    struct sigact a = { crashed, { 0 }, 4 | (int)0x80000000, 0 };   /* SA_SIGINFO | SA_RESETHAND */
    unsigned i;
    for (i = 0; i < sizeof sigs / sizeof sigs[0]; i++) sigaction(sigs[i], &a, 0);
}

/* Touches, as the NAC sends them: the service's own wl_touch listener (down, up, motion) is called, the
 * one Wayland would call. Coordinates are NAC screen pixels (1920x1080); the service takes the video
 * margins off and hands the event to Cinemo, which sends it on the phone's input channel.
 * Commands appended to /tmp/bench-touch: "tap X Y" or "swipe X1 Y1 X2 Y2".
 * Addresses of conn_AndroidAutoProjection.out (ET_EXEC) of firmware 44.07.33.32, read with Ghidra:
 * the listener table and the "cookie" the service puts in the window name (cookie=0xab828). */
#define TOUCH_TABLE ((const unsigned long *)0xa221c)
#define TOUCH_DOWN 0x7a5d8
#define TOUCH_UP 0x7a7a8
#define TOUCH_MOTION 0x7a950
#define COOKIE 0xab828

typedef void down_fn(void *, void *, unsigned, unsigned, void *, int, int, int);
typedef void up_fn(void *, void *, unsigned, unsigned, int);
typedef void motion_fn(void *, void *, unsigned, int, int, int);
int pthread_create(unsigned long *, const void *, void *(*)(void *), void *);
int open(const char *, int, ...);
long read(int, void *, unsigned);
int close(int);
long lseek(int, long, int);
int usleep(unsigned);
int sscanf(const char *, const char *, ...);
int memcmp(const void *, const void *, unsigned);

static void say(const char *what, int x, int y)
{
    char out[128];
    int n = snprintf(out, sizeof out, "BENCH TOUCH %s %d %d\n", what, x, y);
    write(2, out, n);
}

static void touch(int x1, int y1, int x2, int y2)
{
    static unsigned serial = 1, ms = 1000;
    void *cookie = (void *)COOKIE;
    int i;
    if (TOUCH_TABLE[0] != TOUCH_DOWN || TOUCH_TABLE[1] != TOUCH_UP || TOUCH_TABLE[2] != TOUCH_MOTION) {
        say("refused: not the known service binary", 0, 0);
        return;
    }
    if (!*(void **)(COOKIE + 0x20)) {
        say("refused: the service has no input handler yet", 0, 0);
        return;
    }
    say("down", x1, y1);
    ((down_fn *)TOUCH_DOWN)(cookie, 0, serial++, ms += 100, 0, 0, x1 * 256, y1 * 256);
    if (x1 != x2 || y1 != y2)
        for (i = 1; i <= 10; i++) {
            usleep(20000);
            ((motion_fn *)TOUCH_MOTION)(cookie, 0, ms += 20, 0, (x1 + (x2 - x1) * i / 10) * 256, (y1 + (y2 - y1) * i / 10) * 256);
        }
    usleep(80000);
    ((up_fn *)TOUCH_UP)(cookie, 0, serial++, ms += 80, 0);
    say("up", x2, y2);
}

static void *touch_loop(void *unused)
{
    long done = 0;
    char buf[256];
    (void)unused;
    for (;;) {
        int fd = open("/tmp/bench-touch", 0), x1, y1, x2, y2, end;
        long n;
        usleep(100000);
        if (fd < 0) continue;
        lseek(fd, done, 0);
        n = read(fd, buf, sizeof buf - 1);
        close(fd);
        if (n <= 0) continue;
        for (end = 0; end < n && buf[end] != '\n'; end++) {}
        if (end == n) continue;                                 /* line not complete yet */
        buf[end] = 0;
        done += end + 1;
        if (sscanf(buf, "tap %d %d", &x1, &y1) == 2) touch(x1, y1, x1, y1);
        else if (sscanf(buf, "swipe %d %d %d %d", &x1, &y1, &x2, &y2) == 4) touch(x1, y1, x2, y2);
    }
    return 0;
}

__attribute__((constructor)) static void start_touch(void)
{
    unsigned long thread;
    pthread_create(&thread, 0, touch_loop, 0);
}
