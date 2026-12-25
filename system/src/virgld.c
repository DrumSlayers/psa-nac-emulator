// SPDX-License-Identifier: GPL-3.0-or-later
/* Guest side of drawing with the PC's graphics card (virtual-nac.sh --gpu): serves /tmp/.virgl_test,
 * where the Mesa of the NAC's programs looks for a virgl server (GALLIUM_DRIVER=virpipe), and carries
 * every connection over the virtio serial port "nac.gpu" to the host (gpu.py), which has the server.
 * Link frame: u8 connection, u8 kind (0 data, 1 open, 2 close), u16 LE length.
 * A connection number is used again only once both sides have said "close" for it.
 * To try it without a virtual machine: virgld SOCKET LINK serves SOCKET instead, stays in the foreground, and
 * its link is the Unix socket LINK. */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

enum { NCLIENT = 64, MAXMSG = 32768, DATA = 0, OPEN = 1, CLOSE = 2 };
enum { FREE, LIVE, CLOSING };       /* CLOSING: we said "close", the host has not yet */

static struct { int fd, state; } client[NCLIENT];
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
        int found = fgets(name, sizeof name, f) && !strcmp(name, "nac.gpu\n");
        fclose(f);
        if (found) {
            snprintf(path, sizeof path, "/dev/%s", e->d_name);
            closedir(d);
            return open(path, O_RDWR | O_CLOEXEC);
        }
    }
    closedir(d);
    return -1;
}

static int write_all(int fd, const uint8_t *data, int len, int flags)
{
    while (len > 0) {
        ssize_t n = flags ? send(fd, data, len, flags) : write(fd, data, len);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0)
            return -1;
        data += n;
        len -= n;
    }
    return 0;
}

static void to_host(int id, int kind, const uint8_t *data, int len)
{
    uint8_t head[4] = { (uint8_t)id, (uint8_t)kind, (uint8_t)len, (uint8_t)(len >> 8) };
    write_all(link_fd, head, 4, 0);         /* blocks while the host is busy: that is the flow control */
    write_all(link_fd, data, len, 0);
}

static void hang_up(int id)                 /* our side goes first */
{
    close(client[id].fd);
    client[id].state = CLOSING;
    to_host(id, CLOSE, 0, 0);
}

static int read_link(uint8_t *data, int len)
{
    while (len > 0) {
        ssize_t n = read(link_fd, data, len);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0)
            return -1;
        data += n;
        len -= n;
    }
    return 0;
}

static void from_host(void)
{
    static uint8_t msg[65536];
    uint8_t head[4];
    if (read_link(head, 4))
        return;
    int id = head[0], len = head[2] | head[3] << 8;
    if (read_link(msg, len) || id >= NCLIENT)
        return;
    if (head[1] == CLOSE) {
        if (client[id].state == LIVE) {     /* the host goes first: answer */
            close(client[id].fd);
            to_host(id, CLOSE, 0, 0);
        }
        client[id].state = FREE;
    } else if (head[1] == DATA && client[id].state == LIVE && write_all(client[id].fd, msg, len, MSG_NOSIGNAL)) {
        hang_up(id);
    }
}

int main(int argc, char **argv)
{
    static uint8_t msg[MAXMSG];
    struct pollfd p[2 + NCLIENT];
    struct sockaddr_un a = { .sun_family = AF_UNIX, .sun_path = "/tmp/.virgl_test" }, l = { .sun_family = AF_UNIX };
    if (argc == 3 && strlen(argv[1]) < sizeof a.sun_path && strlen(argv[2]) < sizeof l.sun_path) {
        strcpy(a.sun_path, argv[1]);
        strcpy(l.sun_path, argv[2]);
        link_fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
        if (connect(link_fd, (struct sockaddr *)&l, sizeof l))
            return perror(l.sun_path), 1;
    } else {
        link_fd = open_link();
    }
    if (link_fd < 0)
        return fprintf(stderr, "virgld: no nac.gpu port\n"), 1;
    unlink(a.sun_path);
    int server = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (bind(server, (struct sockaddr *)&a, sizeof a) || listen(server, 16))
        return perror(a.sun_path), 1;
    chmod(a.sun_path, 0666);
    if (argc != 3 && daemon(0, 0))
        return 1;
    for (;;) {
        p[0] = (struct pollfd){ link_fd, POLLIN, 0 };
        p[1] = (struct pollfd){ server, POLLIN, 0 };
        for (int i = 0; i < NCLIENT; i++)
            p[2 + i] = (struct pollfd){ client[i].state == LIVE ? client[i].fd : -1, POLLIN, 0 };
        if (poll(p, 2 + NCLIENT, -1) < 0)
            continue;
        /* host side gone (gpu.py stopped): POLLHUP with POLLIN, and read() gives 0; POLLIN first spun */
        if (p[0].revents & (POLLHUP | POLLERR))
            usleep(200000);
        else if (p[0].revents & POLLIN)
            from_host();
        if (p[1].revents) {
            int fd = accept4(server, 0, 0, SOCK_CLOEXEC), id = 0;
            while (id < NCLIENT && client[id].state != FREE)
                id++;
            if (fd < 0 || id == NCLIENT) {
                close(fd);
            } else {
                client[id].fd = fd;
                client[id].state = LIVE;
                to_host(id, OPEN, 0, 0);
            }
        }
        for (int i = 0; i < NCLIENT; i++) {
            if (client[i].state != LIVE || !p[2 + i].revents)
                continue;                   /* (from_host may have closed it: its events are then skipped) */
            ssize_t n = recv(client[i].fd, msg, sizeof msg, MSG_DONTWAIT);
            if (n > 0)
                to_host(i, DATA, msg, n);
            else if (n == 0 || (errno != EAGAIN && errno != EINTR))
                hang_up(i);
        }
    }
}
