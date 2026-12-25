// SPDX-License-Identifier: GPL-3.0-or-later
/* Guest daemon: the QEMU virtio tablet (mouse in the window, or QMP input events) becomes the
 * multi-touch device of the car's touch screen driver lvds_ts.ko, which the compositor reads as
 * /dev/input/localgestures0. One finger. */
#include <dirent.h>
#include <fcntl.h>
#include <linux/input.h>
#include <linux/uinput.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <unistd.h>

enum { W = 1920, H = 720 };

static int open_tablet(void)
{
    char path[64], name[128];
    for (int i = 0; i < 16; i++) {
        snprintf(path, sizeof path, "/dev/input/event%d", i);
        int fd = open(path, O_RDONLY | O_CLOEXEC);
        if (fd < 0)
            continue;
        if (ioctl(fd, EVIOCGNAME(sizeof name), name) > 0 && strstr(name, "Tablet"))
            return fd;
        close(fd);
    }
    return -1;
}

static void axis(int fd, int code, int max)
{
    struct uinput_abs_setup a = { .code = code, .absinfo = { .maximum = max } };
    ioctl(fd, UI_ABS_SETUP, &a);
}

/* creates the device and returns its event node in node[] */
static int create(const char *device_name, char *node, size_t size)
{
    int fd = open("/dev/uinput", O_WRONLY | O_CLOEXEC);
    if (fd < 0)
        return -1;
    ioctl(fd, UI_SET_EVBIT, EV_KEY);
    ioctl(fd, UI_SET_EVBIT, EV_ABS);
    ioctl(fd, UI_SET_KEYBIT, BTN_TOUCH);
    ioctl(fd, UI_SET_PROPBIT, INPUT_PROP_DIRECT);
    axis(fd, ABS_X, W - 1);
    axis(fd, ABS_Y, H - 1);
    axis(fd, ABS_MT_SLOT, 4);
    axis(fd, ABS_MT_TRACKING_ID, 65535);
    axis(fd, ABS_MT_POSITION_X, W - 1);
    axis(fd, ABS_MT_POSITION_Y, H - 1);
    struct uinput_setup s = { .id = { .bustype = BUS_I2C } };
    strcpy(s.name, device_name);
    if (ioctl(fd, UI_DEV_SETUP, &s) || ioctl(fd, UI_DEV_CREATE))
        return -1;
    char sys[64], path[128];
    if (ioctl(fd, UI_GET_SYSNAME(sizeof sys), sys) < 0)
        return -1;
    snprintf(path, sizeof path, "/sys/devices/virtual/input/%s", sys);
    DIR *d = opendir(path);
    for (struct dirent *e; d && (e = readdir(d));)
        if (!strncmp(e->d_name, "event", 5))
            snprintf(node, size, "/dev/input/%s", e->d_name);
    if (d)
        closedir(d);
    return fd;
}

static void emit(int fd, int type, int code, int value)
{
    struct input_event e = { .type = type, .code = code, .value = value };
    if (write(fd, &e, sizeof e) != sizeof e)
        perror("touchbridge: uinput");
}

int main(void)
{
    char node[64], other[64];
    int tablet = open_tablet();
    if (tablet < 0)
        return fprintf(stderr, "touchbridge: no tablet\n"), 1;
    ioctl(tablet, EVIOCGRAB, 1);
    int out = create("Continental Local Gestures", node, sizeof node);
    int hw = create("Continental Handwriting", other, sizeof other);
    if (out < 0 || hw < 0)
        return fprintf(stderr, "touchbridge: uinput failed\n"), 1;
    mkdir("/dev/input", 0755);
    unlink("/dev/input/localgestures0");
    unlink("/dev/input/handwriting0");
    if (symlink(node, "/dev/input/localgestures0") || symlink(other, "/dev/input/handwriting0"))
        perror("touchbridge: symlink");
    chmod(node, 0666);
    chmod(other, 0666);
    if (daemon(0, 0))
        return 1;

    int x = 0, y = 0, down = 0, was_down = 0, moved = 0, id = 0;
    struct input_event e;
    while (read(tablet, &e, sizeof e) == sizeof e) {
        if (e.type == EV_ABS && e.code == ABS_X)
            x = (long long)e.value * (W - 1) / 32767, moved = 1;
        else if (e.type == EV_ABS && e.code == ABS_Y)
            y = (long long)e.value * (H - 1) / 32767, moved = 1;
        else if (e.type == EV_KEY && (e.code == BTN_LEFT || e.code == BTN_TOUCH))
            down = e.value;
        else if (e.type == EV_SYN && e.code == SYN_REPORT) {
            if (down && !was_down) {
                emit(out, EV_ABS, ABS_MT_SLOT, 0);
                emit(out, EV_ABS, ABS_MT_TRACKING_ID, id = (id + 1) & 0xffff);
                moved = 1;
            }
            if (down && moved) {
                emit(out, EV_ABS, ABS_MT_POSITION_X, x);
                emit(out, EV_ABS, ABS_MT_POSITION_Y, y);
                if (!was_down)
                    emit(out, EV_KEY, BTN_TOUCH, 1);
                emit(out, EV_ABS, ABS_X, x);
                emit(out, EV_ABS, ABS_Y, y);
                emit(out, EV_SYN, SYN_REPORT, 0);
            } else if (!down && was_down) {
                emit(out, EV_ABS, ABS_MT_TRACKING_ID, -1);
                emit(out, EV_KEY, BTN_TOUCH, 0);
                emit(out, EV_SYN, SYN_REPORT, 0);
            }
            was_down = down;
            moved = 0;
        }
    }
    return 1;
}
