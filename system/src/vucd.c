// SPDX-License-Identifier: GPL-3.0-or-later
/* Guest side of the simulated vehicle microcontroller: serves /run/vuc/NAME for the preload
 * shim and multiplexes every connection over the virtio serial port "nac.vuc" to the host
 * (car.py), which plays the microcontroller and the car.
 * Link frame: u8 device (index in NAMES), u8 kind (0 data, 1 open, 2 close), u16 LE length.
 * A message for a program that is behind waits here, in order: most CAN frames are sent once per change (car/vuc.py),
 * a lost one would leave a wrong value until the next change.
 * To try it without a virtual machine: vucd DIR LINK serves DIR/NAME instead, stays in the foreground, and its link
 * is the Unix socket LINK. */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

static const char *const NAMES[] = { "can", "sys", "key", "key2", "pers", "swl", "aud", "dia",
                                     "rad", "spy", "canspy", "engsnd", "tra", "rtp", "test" };
enum { NDEV = sizeof NAMES / sizeof *NAMES, NCLIENT = 64, MAXMSG = 4096,
       WAITING = 256 * 1024 };      /* bytes kept for a program; one that never reads loses the messages after that */

/* late: messages its socket did not take, each after its u16 length */
static struct { int fd, dev, fill, lost; uint8_t *late; } client[NCLIENT];
static int link_fd = -1;

static int open_link(void)
{
    char path[300], name[32];
    DIR *d = opendir("/sys/class/virtio-ports");
    if (!d)
        return -1;
    for (struct dirent *e; (e = readdir(d));) {
        snprintf(path, sizeof path, "/sys/class/virtio-ports/%s/name", e->d_name);
        FILE *f = fopen(path, "r");
        if (!f)
            continue;
        int found = fgets(name, sizeof name, f) && !strcmp(name, "nac.vuc\n");
        fclose(f);
        if (found) {
            snprintf(path, sizeof path, "/dev/%s", e->d_name);
            closedir(d);
            return open(path, O_RDWR | O_CLOEXEC | O_NONBLOCK);
        }
    }
    closedir(d);
    return -1;
}

static void to_host(int dev, int kind, const void *data, int len)
{
    uint8_t frame[4 + MAXMSG] = { (uint8_t)dev, (uint8_t)kind, (uint8_t)len, (uint8_t)(len >> 8) };
    memcpy(frame + 4, data, len);
    for (int off = 0, total = len + 4; off < total;) {
        ssize_t n = write(link_fd, frame + off, total - off);
        if (n > 0)
            off += n;
        else if (errno != EAGAIN || !off)
            return;             /* host absent: drop whole frames only */
        else
            usleep(1000);
    }
}

static void flush_late(int c)
{
    int off = 0;
    while (off < client[c].fill) {
        uint16_t len;
        memcpy(&len, client[c].late + off, sizeof len);
        if (send(client[c].fd, client[c].late + off + sizeof len, len, MSG_DONTWAIT | MSG_NOSIGNAL) < 0 && errno == EAGAIN)
            break;
        off += sizeof len + len;
    }
    memmove(client[c].late, client[c].late + off, client[c].fill -= off);
    if (!client[c].fill) {
        free(client[c].late);
        client[c].late = NULL;
    }
}

static void to_client(int c, const uint8_t *data, int size)
{
    uint16_t len = size;
    if (!client[c].fill && (send(client[c].fd, data, size, MSG_DONTWAIT | MSG_NOSIGNAL) >= 0 || errno != EAGAIN))
        return;                     /* an error other than EAGAIN: it is gone, main() closes it */
    if (!client[c].late)
        client[c].late = malloc(WAITING);
    if (!client[c].late || client[c].fill + (int)sizeof len + size > WAITING) {
        if (!client[c].lost++)
            fprintf(stderr, "vucd: a program does not read /dev/vuc_%s, messages lost\n", NAMES[client[c].dev]);
        return;
    }
    memcpy(client[c].late + client[c].fill, &len, sizeof len);
    memcpy(client[c].late + client[c].fill + sizeof len, data, size);
    client[c].fill += sizeof len + size;
}

static void from_host(void)
{
    static uint8_t buf[2 * (4 + MAXMSG)];
    static int fill;
    ssize_t n = read(link_fd, buf + fill, sizeof buf - fill);
    if (n <= 0)
        return;
    fill += n;
    while (fill >= 4) {
        int len = buf[2] | buf[3] << 8, total = 4 + len;
        if (len > MAXMSG) {
            fill = 0;
            return;
        }
        if (fill < total)
            break;
        for (int i = 0; i < NCLIENT; i++)
            if (client[i].fd >= 0 && client[i].dev == buf[0])
                to_client(i, buf + 4, len);
        memmove(buf, buf + total, fill -= total);
    }
}

int main(int argc, char **argv)
{
    struct pollfd p[1 + NDEV + NCLIENT];
    int server[NDEV];
    const char *dir = argc == 3 ? argv[1] : "/run/vuc";
    mkdir(dir, 0755);
    chmod(dir, 0755);
    for (int i = 0; i < NDEV; i++) {
        struct sockaddr_un a = { .sun_family = AF_UNIX };
        snprintf(a.sun_path, sizeof a.sun_path, "%s/%s", dir, NAMES[i]);
        unlink(a.sun_path);
        server[i] = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0);
        if (bind(server[i], (struct sockaddr *)&a, sizeof a) || listen(server[i], 16))
            return perror(a.sun_path), 1;
        chmod(a.sun_path, 0666);
    }
    for (int i = 0; i < NCLIENT; i++)
        client[i].fd = -1;
    if (argc == 3) {
        struct sockaddr_un l = { .sun_family = AF_UNIX };
        snprintf(l.sun_path, sizeof l.sun_path, "%s", argv[2]);
        link_fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
        if (connect(link_fd, (struct sockaddr *)&l, sizeof l))
            return perror(l.sun_path), 1;
        fcntl(link_fd, F_SETFL, O_NONBLOCK);
    } else
        link_fd = open_link();
    if (link_fd < 0)
        return fprintf(stderr, "vucd: no nac.vuc port\n"), 1;
    if (argc != 3 && daemon(0, 1))       /* keeps stderr: the console, RUN/serial.log */
        return 1;
    for (;;) {
        p[0] = (struct pollfd){ link_fd, POLLIN, 0 };
        for (int i = 0; i < NDEV; i++)
            p[1 + i] = (struct pollfd){ server[i], POLLIN, 0 };
        for (int i = 0; i < NCLIENT; i++)
            p[1 + NDEV + i] = (struct pollfd){ client[i].fd, client[i].fill ? POLLIN | POLLOUT : POLLIN, 0 };
        if (poll(p, 1 + NDEV + NCLIENT, -1) < 0)
            continue;
        /* host side gone (car.py stopped): the port says POLLHUP with POLLIN, and read() gives 0. Testing
         * POLLIN first spun a processor at 100% for the rest of the session. */
        if (p[0].revents & (POLLHUP | POLLERR))
            usleep(200000);
        else if (p[0].revents & POLLIN)
            from_host();
        for (int i = 0; i < NDEV; i++) {
            if (!p[1 + i].revents)
                continue;
            int fd = accept4(server[i], 0, 0, SOCK_CLOEXEC);
            int c = 0;
            while (c < NCLIENT && client[c].fd >= 0)
                c++;
            if (fd < 0 || c == NCLIENT) {
                close(fd);
                continue;
            }
            client[c].fd = fd;
            client[c].dev = i;
            client[c].fill = client[c].lost = 0;
            to_host(i, 1, "", 0);
        }
        for (int i = 0; i < NCLIENT; i++) {
            if (client[i].fd < 0 || !p[1 + NDEV + i].revents)
                continue;
            if (p[1 + NDEV + i].revents & POLLOUT)
                flush_late(i);
            uint8_t msg[MAXMSG];
            ssize_t n = recv(client[i].fd, msg, sizeof msg, MSG_DONTWAIT);
            if (n > 0)
                to_host(client[i].dev, 0, msg, n);
            else if (n == 0 || errno != EAGAIN) {
                close(client[i].fd);
                client[i].fd = -1;
                client[i].fill = 0;
                free(client[i].late);
                client[i].late = NULL;
                to_host(client[i].dev, 2, "", 0);
            }
        }
    }
}
