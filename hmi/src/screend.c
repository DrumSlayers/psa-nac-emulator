// SPDX-License-Identifier: GPL-3.0-or-later
/* screend: the Wayland compositor of one factory application.
 *
 * The NAC's applications (Qt 5.5 QtWayland, run by qemu-arm with Mesa software GL) draw into
 * wl_shm buffers; this native server composites their surfaces into a shared memory picture and
 * turns commands of a unix socket into real wl_touch events. It also answers the three small
 * protocols of the NAC's ivi shell (tables read from its client libraries with wlif.py).
 *
 * usage: screend DIR      creates DIR/wayland (Wayland), DIR/ctl (commands) and DIR/frame
 *
 * DIR/frame: struct header, then width*height*4 bytes (BGRA, i.e. QImage::Format_RGB32).
 * header.seq is odd while the picture is being written, and grows by 2 per picture.
 * DIR/ctl (stream): "down X Y", "move X Y", "up", "tap X Y" (100 ms), "surfaces",
 * "dump N" (writes the BGRA pixels of the Nth listed surface to DIR/surface).
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>
#include <wayland-server.h>

#define W 1920
#define H 720
#define FRAME_MS 16 /* time between two pictures: the 60 Hz that bind_output() announces to the programs */

struct header {
    char magic[4]; /* "NACF" */
    uint32_t width, height, seq;
    uint32_t mapped, commits; /* surfaces shown, buffers received */
};

struct surface {
    struct wl_list link; /* in `surfaces`, bottom first */
    struct wl_resource *res, *pending_buffer;
    struct wl_listener buffer_gone;
    struct wl_list frames, pending_frames;
    struct surface *parent;
    uint32_t *pixels;
    int w, h, x, y, px, py;
    int attached, opaque;
    char name[128];
    /* set by the NAC's SurfaceManager through the ivi shell */
    double z, alpha, threshold, gx, gy, gw, gh;
};

struct frame_cb {
    struct wl_resource *res;
    struct wl_list link;
};

static struct wl_display *display;
static struct wl_event_loop *loop;
static struct wl_list surfaces;
static struct wl_list touches, ivi_shells;
static struct header *frame;
static uint32_t *screen;
static struct wl_event_source *tick;
struct surface;
static void publish(struct surface *s, int registered);
static int dirty, ticking;
static uint32_t commits;

static uint32_t now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000u + t.tv_nsec / 1000000u;
}

static const struct surface *root(const struct surface *s)
{
    while (s->parent)
        s = s->parent;
    return s;
}

/* where the pixels of `s` land: subsurface offsets inside the ivi rectangle of its toplevel */
static void origin(const struct surface *s, int *x, int *y)
{
    const struct surface *r = root(s);
    *x = r->gx;
    *y = r->gy;
    for (; s->parent; s = s->parent) {
        *x += s->x;
        *y += s->y;
    }
}

static void size(const struct surface *s, int *w, int *h)
{
    *w = !s->parent && s->gw > 0 ? s->gw : s->w;
    *h = !s->parent && s->gh > 0 ? s->gh : s->h;
}

/* shown surfaces, bottom first: by the z order of their toplevel, then by creation order */
static int stacked(struct surface **out, int max)
{
    struct surface *s;
    int n = 0;
    wl_list_for_each(s, &surfaces, link) {
        if (!s->pixels || root(s)->alpha <= 0 || n == max)
            continue;
        int i = n++;
        for (; i > 0 && root(out[i - 1])->z > root(s)->z; i--)
            out[i] = out[i - 1];
        out[i] = s;
    }
    return n;
}

static void composite(void)
{
    struct surface *list[64];
    int count = stacked(list, 64);
    __atomic_store_n(&frame->seq, frame->seq | 1, __ATOMIC_SEQ_CST);
    memset(screen, 0, (size_t)W * H * 4);
    for (int k = 0; k < count; k++) {
        struct surface *s = list[k];
        int ox, oy, w, h;
        uint32_t fade = root(s)->alpha >= 1 ? 256 : root(s)->alpha * 256;
        origin(s, &ox, &oy);
        size(s, &w, &h);
        int x0 = ox < 0 ? -ox : 0, x1 = ox + w > W ? W - ox : w;
        for (int row = oy < 0 ? -oy : 0; row < h && oy + row < H; row++) {
            const uint32_t *src = s->pixels + (size_t)(h == s->h ? row : row * s->h / h) * s->w;
            uint32_t *dst = screen + (size_t)(oy + row) * W + ox;
            for (int i = x0; i < x1; i++) {
                uint32_t p = src[w == s->w ? i : i * s->w / w], a;
                if (s->opaque)
                    p |= 0xff000000u;
                if (fade < 256)
                    p = (((p >> 8 & 0xff00ff) * fade) & 0xff00ff00u) | (((p & 0xff00ff) * fade >> 8) & 0xff00ff);
                a = p >> 24;
                if (a == 255) {
                    dst[i] = p;
                } else if (a) { /* premultiplied over */
                    uint32_t d = dst[i], n = 255 - a;
                    uint32_t rb = ((d & 0xff00ff) * n + 0x800080) >> 8 & 0xff00ff;
                    uint32_t g = ((d & 0x00ff00) * n + 0x008000) >> 8 & 0x00ff00;
                    dst[i] = 0xff000000u | ((p & 0xffffff) + rb + g);
                }
            }
        }
    }
    frame->mapped = count;
    frame->commits = commits;
    __atomic_store_n(&frame->seq, (frame->seq | 1) + 1, __ATOMIC_SEQ_CST);
}

/* At most one picture and one frame callback per FRAME_MS; idle when nothing changes. A program draws its next
 * picture only after the callback, so a slower tick also slows down its animations. */
static int on_tick(void *data)
{
    struct surface *s;
    int sent = 0;
    if (dirty) {
        dirty = 0;
        composite();
    }
    wl_list_for_each(s, &surfaces, link) {
        struct frame_cb *cb, *next;
        wl_list_for_each_safe(cb, next, &s->frames, link) {
            wl_callback_send_done(cb->res, now_ms());
            wl_resource_destroy(cb->res);
            sent = 1;
        }
    }
    ticking = sent;
    if (sent)
        wl_event_source_timer_update(tick, FRAME_MS);
    return 0;
}

static void schedule(void)
{
    if (!ticking) {
        ticking = 1;
        wl_event_source_timer_update(tick, 5);
    }
}

/* ------------------------------------------------------------------------- surfaces */
static void destroy_resource(struct wl_client *c, struct wl_resource *r) { wl_resource_destroy(r); }
static void nop() {}

static void buffer_gone(struct wl_listener *l, void *data)
{
    struct surface *s = wl_container_of(l, s, buffer_gone);
    wl_list_remove(&l->link);
    s->pending_buffer = NULL;
}

static void surface_attach(struct wl_client *c, struct wl_resource *r, struct wl_resource *buffer,
                           int32_t x, int32_t y)
{
    struct surface *s = wl_resource_get_user_data(r);
    if (s->pending_buffer)
        wl_list_remove(&s->buffer_gone.link);
    s->pending_buffer = buffer;
    s->attached = 1;
    if (buffer) {
        s->buffer_gone.notify = buffer_gone;
        wl_resource_add_destroy_listener(buffer, &s->buffer_gone);
    }
}

static void frame_cb_gone(struct wl_resource *r)
{
    struct frame_cb *cb = wl_resource_get_user_data(r);
    wl_list_remove(&cb->link);
    free(cb);
}

static void surface_frame(struct wl_client *c, struct wl_resource *r, uint32_t id)
{
    struct surface *s = wl_resource_get_user_data(r);
    struct frame_cb *cb = calloc(1, sizeof *cb);
    cb->res = wl_resource_create(c, &wl_callback_interface, 1, id);
    wl_resource_set_implementation(cb->res, NULL, cb, frame_cb_gone);
    wl_list_insert(s->pending_frames.prev, &cb->link);
}

static void surface_commit(struct wl_client *c, struct wl_resource *r)
{
    struct surface *s = wl_resource_get_user_data(r);
    s->x = s->px;
    s->y = s->py;
    if (s->attached) {
        s->attached = 0;
        struct wl_shm_buffer *b = s->pending_buffer ? wl_shm_buffer_get(s->pending_buffer) : NULL;
        if (s->pending_buffer && !b)
            fprintf(stderr, "screend: buffer that is not wl_shm\n");
        if (b) {
            int w = wl_shm_buffer_get_width(b), h = wl_shm_buffer_get_height(b);
            int stride = wl_shm_buffer_get_stride(b);
            if (w != s->w || h != s->h || !s->pixels) {
                free(s->pixels);
                s->pixels = malloc((size_t)w * h * 4);
                s->w = w;
                s->h = h;
            }
            s->opaque = wl_shm_buffer_get_format(b) == WL_SHM_FORMAT_XRGB8888;
            wl_shm_buffer_begin_access(b);
            const char *data = wl_shm_buffer_get_data(b);
            for (int row = 0; row < h; row++)
                memcpy(s->pixels + (size_t)row * w, data + (size_t)row * stride, (size_t)w * 4);
            wl_shm_buffer_end_access(b);
            wl_buffer_send_release(s->pending_buffer);
            commits++;
        } else {
            free(s->pixels);
            s->pixels = NULL;
        }
        if (s->pending_buffer) {
            wl_list_remove(&s->buffer_gone.link);
            s->pending_buffer = NULL;
        }
        dirty = 1;
    }
    wl_list_insert_list(s->frames.prev, &s->pending_frames);
    wl_list_init(&s->pending_frames);
    schedule();
}

static const struct wl_surface_interface surface_impl = {
    .destroy = destroy_resource,
    .attach = surface_attach,
    .damage = (void *)nop,
    .frame = surface_frame,
    .set_opaque_region = (void *)nop,
    .set_input_region = (void *)nop,
    .commit = surface_commit,
    .set_buffer_transform = (void *)nop,
    .set_buffer_scale = (void *)nop,
    .damage_buffer = (void *)nop,
};

static void surface_gone(struct wl_resource *r)
{
    struct surface *s = wl_resource_get_user_data(r), *o;
    struct frame_cb *cb, *next;
    wl_list_for_each_safe(cb, next, &s->frames, link) wl_resource_destroy(cb->res);
    wl_list_for_each_safe(cb, next, &s->pending_frames, link) wl_resource_destroy(cb->res);
    if (s->pending_buffer)
        wl_list_remove(&s->buffer_gone.link);
    if (s->name[0])
        publish(s, 0);
    wl_list_remove(&s->link);
    wl_list_for_each(o, &surfaces, link)
        if (o->parent == s)
            o->parent = NULL;
    free(s->pixels);
    free(s);
    dirty = 1;
    schedule();
}

static void region_impl_destroy(struct wl_client *c, struct wl_resource *r) { wl_resource_destroy(r); }
static const struct wl_region_interface region_impl = {
    .destroy = region_impl_destroy, .add = (void *)nop, .subtract = (void *)nop,
};

static void create_surface(struct wl_client *c, struct wl_resource *r, uint32_t id)
{
    struct surface *s = calloc(1, sizeof *s);
    s->res = wl_resource_create(c, &wl_surface_interface, wl_resource_get_version(r), id);
    wl_list_init(&s->frames);
    wl_list_init(&s->pending_frames);
    wl_list_insert(surfaces.prev, &s->link);
    s->alpha = 1;
    wl_resource_set_implementation(s->res, &surface_impl, s, surface_gone);
}

static void create_region(struct wl_client *c, struct wl_resource *r, uint32_t id)
{
    struct wl_resource *n = wl_resource_create(c, &wl_region_interface, 1, id);
    wl_resource_set_implementation(n, &region_impl, NULL, NULL);
}

static const struct wl_compositor_interface compositor_impl = { create_surface, create_region };

/* ---------------------------------------------------------------------- subsurfaces */
static void sub_position(struct wl_client *c, struct wl_resource *r, int32_t x, int32_t y)
{
    struct surface *s = wl_resource_get_user_data(r);
    s->px = x;
    s->py = y;
}

static void sub_restack(struct wl_resource *r, struct wl_resource *sibling, int above)
{
    struct surface *s = wl_resource_get_user_data(r), *o = wl_resource_get_user_data(sibling);
    if (s == o)
        return;
    wl_list_remove(&s->link);
    wl_list_insert(above ? &o->link : o->link.prev, &s->link);
    dirty = 1;
    schedule();
}

static void sub_above(struct wl_client *c, struct wl_resource *r, struct wl_resource *s) { sub_restack(r, s, 1); }
static void sub_below(struct wl_client *c, struct wl_resource *r, struct wl_resource *s) { sub_restack(r, s, 0); }

static const struct wl_subsurface_interface subsurface_impl = {
    destroy_resource, sub_position, sub_above, sub_below, (void *)nop, (void *)nop,
};

static void get_subsurface(struct wl_client *c, struct wl_resource *r, uint32_t id,
                           struct wl_resource *surface, struct wl_resource *parent)
{
    struct surface *s = wl_resource_get_user_data(surface);
    s->parent = wl_resource_get_user_data(parent);
    struct wl_resource *n = wl_resource_create(c, &wl_subsurface_interface, 1, id);
    wl_resource_set_implementation(n, &subsurface_impl, s, NULL);
}

static const struct wl_subcompositor_interface subcompositor_impl = { destroy_resource, get_subsurface };

/* ------------------------------------------------------------------------- wl_shell */
static void publish(struct surface *s, int registered)
{
    struct wl_resource *shell;
    wl_resource_for_each(shell, &ivi_shells) wl_resource_post_event(shell, registered ? 0 : 1, s->name);
}

static void shell_title(struct wl_client *c, struct wl_resource *r, const char *title)
{
    struct surface *s = wl_resource_get_user_data(r);
    snprintf(s->name, sizeof s->name, "%s", title);
    fprintf(stderr, "screend: surface %s\n", s->name);
    publish(s, 1);
}

static void shell_class(struct wl_client *c, struct wl_resource *r, const char *name)
{
    fprintf(stderr, "screend: class %s\n", name);
}

static const struct wl_shell_surface_interface shell_surface_impl = {
    .pong = (void *)nop, .move = (void *)nop, .resize = (void *)nop, .set_toplevel = (void *)nop,
    .set_transient = (void *)nop, .set_fullscreen = (void *)nop, .set_popup = (void *)nop,
    .set_maximized = (void *)nop, .set_title = shell_title, .set_class = shell_class,
};

static void get_shell_surface(struct wl_client *c, struct wl_resource *r, uint32_t id, struct wl_resource *surface)
{
    struct wl_resource *n = wl_resource_create(c, &wl_shell_surface_interface, 1, id);
    wl_resource_set_implementation(n, &shell_surface_impl, wl_resource_get_user_data(surface), NULL);
}

static const struct wl_shell_interface shell_impl = { get_shell_surface };

/* ------------------------------------------------------------------------ seat, out */
static void resource_unlink(struct wl_resource *r) { wl_list_remove(wl_resource_get_link(r)); }

static const struct wl_touch_interface touch_impl = { destroy_resource };
static const struct wl_pointer_interface pointer_impl = { (void *)nop, destroy_resource };

static void get_touch(struct wl_client *c, struct wl_resource *r, uint32_t id)
{
    struct wl_resource *n = wl_resource_create(c, &wl_touch_interface, wl_resource_get_version(r), id);
    wl_resource_set_implementation(n, &touch_impl, NULL, resource_unlink);
    wl_list_insert(&touches, wl_resource_get_link(n));
}

static void get_pointer(struct wl_client *c, struct wl_resource *r, uint32_t id)
{
    struct wl_resource *n = wl_resource_create(c, &wl_pointer_interface, wl_resource_get_version(r), id);
    wl_resource_set_implementation(n, &pointer_impl, NULL, NULL);
}

static const struct wl_seat_interface seat_impl = {
    .get_pointer = get_pointer, .get_keyboard = (void *)nop, .get_touch = get_touch,
};

/* -------------------------------------------------------------------------- the ivi */
static const struct wl_interface *no_types[16];

static const struct wl_message ivi_requests[] = { { "register_surface", "os", no_types } };
static const struct wl_interface ivi_interface = { "wl_ivi", 1, 1, ivi_requests, 0, NULL };

static const struct wl_message input_requests[] = { { "disconnect", "ss", no_types }, { "connect", "ss", no_types } };
static const struct wl_interface ivi_input_interface = { "wl_ivi_input_shell", 1, 2, input_requests, 0, NULL };

static const struct wl_message group_requests[] = {
    { "start", "", no_types }, { "stop", "", no_types }, { "finish", "", no_types }, { "destroy", "", no_types },
    { "add_trigger", "u", no_types }, { "animate_scalar", "suuufuu", no_types },
    { "animate_cubicbezier2d", "suuuffffffuu", no_types },
};
static const struct wl_message group_events[] = { { "trigger", "uu", no_types }, { "error", "usus", no_types } };
static const struct wl_interface group_interface = { "wl_ivi_animation_group", 1, 7, group_requests, 2, group_events };

static const struct wl_message observer_requests[] = { { "destroy", "", no_types } };
static const struct wl_message observer_events[] = {
    { "attached", "iiii", no_types }, { "frame", "u", no_types }, { "surface_destroyed", "", no_types },
};
static const struct wl_interface observer_interface = { "wl_ivi_observer", 1, 1, observer_requests, 3, observer_events };

static const struct wl_message screenshot_events[] = { { "done", "huiiiu", no_types } };
static const struct wl_interface screenshot_interface = { "wl_ivi_screenshot", 1, 0, NULL, 1, screenshot_events };

static const struct wl_interface *group_types[] = { &group_interface };
static const struct wl_interface *snapshot_types[] = { &screenshot_interface, NULL };
static const struct wl_interface *observe_types[] = { &observer_interface, NULL, NULL };
static const struct wl_interface *output_types[] = { &screenshot_interface, &wl_output_interface };
static const struct wl_interface *focus_types[] = { &wl_surface_interface, NULL };
static const struct wl_message ivi_shell_requests[] = {
    { "create_animation_group", "n", group_types },
    { "set_keyboard_focus", "o?s", focus_types },
    { "surface_snapshot", "ns", snapshot_types },
    { "observe", "nsu", observe_types },
    { "output_snapshot", "no", output_types },
};
static const struct wl_message ivi_shell_events[] = {
    { "surface_registered", "s", no_types }, { "surface_deregistered", "s", no_types },
};
static const struct wl_interface ivi_shell_interface = {
    "wl_ivi_shell", 1, 5, ivi_shell_requests, 2, ivi_shell_events,
};

static void ivi_register(struct wl_client *c, struct wl_resource *r, struct wl_resource *surface, const char *name)
{
    struct surface *s = wl_resource_get_user_data(surface);
    snprintf(s->name, sizeof s->name, "%s", name);
    publish(s, 1);
}

static void (*const ivi_impl[])(void) = { (void (*)(void))ivi_register };

static void input_log(struct wl_client *c, struct wl_resource *r, const char *a, const char *b) {}
static void (*const input_impl[])(void) = { (void (*)(void))input_log, (void (*)(void))input_log };

static void g_start(struct wl_client *c, struct wl_resource *r) { fprintf(stderr, "screend: start\n"); }
static void g_stop(struct wl_client *c, struct wl_resource *r) { fprintf(stderr, "screend: stop\n"); }
static void g_finish(struct wl_client *c, struct wl_resource *r) { fprintf(stderr, "screend: finish\n"); }
static void g_trigger(struct wl_client *c, struct wl_resource *r, uint32_t id) { fprintf(stderr, "screend: trigger %u\n", id); }
/* Property numbers of the animation group, INFERRED from what SurfaceManager sends at start and from the
 * names of its setters: 0 position, 1 z order, 2 opacity, 6 size, 11 picking threshold. */
static void set_property(const char *name, uint32_t property, double first, double second)
{
    struct surface *s;
    wl_list_for_each(s, &surfaces, link) {
        if (strcmp(s->name, name))
            continue;
        switch (property) {
        case 0: s->gx = first; s->gy = second; break;
        case 1: s->z = first; break;
        case 2: s->alpha = first; break;
        case 6: s->gw = first; s->gh = second; break;
        case 11: s->threshold = first; break;
        default: fprintf(stderr, "screend: unknown property %u of %s\n", property, name);
        }
        dirty = 1;
        schedule();
    }
}

/* animations are applied at once: their final value */
static void g_scalar(struct wl_client *c, struct wl_resource *r, const char *name, uint32_t property, uint32_t b,
                     uint32_t d, wl_fixed_t v, uint32_t e, uint32_t f)
{
    fprintf(stderr, "screend: scalar %s %u = %g\n", name, property, wl_fixed_to_double(v));
    set_property(name, property, wl_fixed_to_double(v), 0);
}

static void g_bezier(struct wl_client *c, struct wl_resource *r, const char *name, uint32_t property, uint32_t b,
                     uint32_t d, wl_fixed_t x1, wl_fixed_t y1, wl_fixed_t x2, wl_fixed_t y2, wl_fixed_t x,
                     wl_fixed_t y, uint32_t e, uint32_t f)
{
    fprintf(stderr, "screend: bezier %s %u = %g %g\n", name, property, wl_fixed_to_double(x), wl_fixed_to_double(y));
    set_property(name, property, wl_fixed_to_double(x), wl_fixed_to_double(y));
}

static void shell_group(struct wl_client *c, struct wl_resource *r, uint32_t id)
{
    static void (*const impl[])(void) = {
        (void (*)(void))g_start, (void (*)(void))g_stop, (void (*)(void))g_finish,
        (void (*)(void))destroy_resource, (void (*)(void))g_trigger, (void (*)(void))g_scalar,
        (void (*)(void))g_bezier,
    };
    struct wl_resource *n = wl_resource_create(c, &group_interface, 1, id);
    wl_resource_set_implementation(n, impl, NULL, NULL);
}

static void shell_focus(struct wl_client *c, struct wl_resource *r, struct wl_resource *s, const char *n)
{
    fprintf(stderr, "screend: focus %s\n", n);
}

static void shell_snapshot(struct wl_client *c, struct wl_resource *r, uint32_t id, const char *name)
{
    fprintf(stderr, "screend: surface snapshot %s\n", name);
    wl_resource_create(c, &screenshot_interface, 1, id);
}

static void shell_observe(struct wl_client *c, struct wl_resource *r, uint32_t id, const char *name, uint32_t f)
{
    static void (*const impl[])(void) = { (void (*)(void))destroy_resource };
    struct wl_resource *n = wl_resource_create(c, &observer_interface, 1, id);
    fprintf(stderr, "screend: observe %s %u\n", name, f);
    wl_resource_set_implementation(n, impl, NULL, NULL);
}

static void shell_output(struct wl_client *c, struct wl_resource *r, uint32_t id, struct wl_resource *output)
{
    fprintf(stderr, "screend: output snapshot\n");
    wl_resource_create(c, &screenshot_interface, 1, id);
}

static void (*const ivi_shell_impl[])(void) = {
    (void (*)(void))shell_group, (void (*)(void))shell_focus, (void (*)(void))shell_snapshot,
    (void (*)(void))shell_observe, (void (*)(void))shell_output,
};

/* -------------------------------------------------------------------------- globals */
static void bind_compositor(struct wl_client *c, void *d, uint32_t v, uint32_t id)
{
    wl_resource_set_implementation(wl_resource_create(c, &wl_compositor_interface, v, id), &compositor_impl, NULL, NULL);
}

static void bind_subcompositor(struct wl_client *c, void *d, uint32_t v, uint32_t id)
{
    wl_resource_set_implementation(wl_resource_create(c, &wl_subcompositor_interface, v, id), &subcompositor_impl,
                                   NULL, NULL);
}

static void bind_shell(struct wl_client *c, void *d, uint32_t v, uint32_t id)
{
    wl_resource_set_implementation(wl_resource_create(c, &wl_shell_interface, v, id), &shell_impl, NULL, NULL);
}

static void bind_seat(struct wl_client *c, void *d, uint32_t v, uint32_t id)
{
    struct wl_resource *r = wl_resource_create(c, &wl_seat_interface, v, id);
    wl_resource_set_implementation(r, &seat_impl, NULL, NULL);
    wl_seat_send_capabilities(r, WL_SEAT_CAPABILITY_TOUCH);
    if (v >= 2)
        wl_seat_send_name(r, "nac");
}

static void bind_output(struct wl_client *c, void *d, uint32_t v, uint32_t id)
{
    struct wl_resource *r = wl_resource_create(c, &wl_output_interface, v, id);
    /* the NAC's panel: 1920x720, about 10 inches wide */
    wl_output_send_geometry(r, 0, 0, 236, 88, 0, "PSA", "NAC", 0);
    wl_output_send_mode(r, WL_OUTPUT_MODE_CURRENT | WL_OUTPUT_MODE_PREFERRED, W, H, 60000);
    if (v >= 2)
        wl_output_send_done(r);
}

static void bind_ivi(struct wl_client *c, void *d, uint32_t v, uint32_t id)
{
    wl_resource_set_implementation(wl_resource_create(c, &ivi_interface, 1, id), ivi_impl, NULL, NULL);
}

static void bind_ivi_input(struct wl_client *c, void *d, uint32_t v, uint32_t id)
{
    wl_resource_set_implementation(wl_resource_create(c, &ivi_input_interface, 1, id), input_impl, NULL, NULL);
}

static void bind_ivi_shell(struct wl_client *c, void *d, uint32_t v, uint32_t id)
{
    struct wl_resource *r = wl_resource_create(c, &ivi_shell_interface, 1, id);
    struct surface *s;
    wl_resource_set_implementation(r, ivi_shell_impl, NULL, resource_unlink);
    wl_list_insert(&ivi_shells, wl_resource_get_link(r));
    wl_list_for_each(s, &surfaces, link)
        if (s->name[0])
            wl_resource_post_event(r, 0, s->name);
}

/* ---------------------------------------------------------------------------- touch */
static struct wl_resource *finger; /* surface the finger is down on */

static struct surface *surface_at(int x, int y)
{
    struct surface *list[64];
    for (int k = stacked(list, 64) - 1; k >= 0; k--) {
        struct surface *s = list[k];
        int ox, oy, w, h;
        origin(s, &ox, &oy);
        size(s, &w, &h);
        if (x >= ox && y >= oy && x < ox + w && y < oy + h &&
            (s->opaque || s->pixels[(size_t)((y - oy) * s->h / h) * s->w + (x - ox) * s->w / w] >> 24 > s->threshold))
            return s;
    }
    return NULL;
}

static struct wl_listener finger_gone;
static void on_finger_gone(struct wl_listener *l, void *data)
{
    wl_list_remove(&l->link);
    finger = NULL;
}

static void touch(const char *what, int x, int y)
{
    struct wl_resource *t;
    uint32_t serial = wl_display_next_serial(display);
    if (!strcmp(what, "down")) {
        struct surface *s = surface_at(x, y);
        if (!s || finger)
            return;
        finger = s->res;
        finger_gone.notify = on_finger_gone;
        wl_resource_add_destroy_listener(finger, &finger_gone);
    }
    if (!finger)
        return;
    struct surface *s = wl_resource_get_user_data(finger);
    int ox, oy;
    origin(s, &ox, &oy);
    wl_resource_for_each(t, &touches) {
        if (wl_resource_get_client(t) != wl_resource_get_client(finger))
            continue;
        if (!strcmp(what, "down"))
            wl_touch_send_down(t, serial, now_ms(), finger, 0, wl_fixed_from_int(x - ox), wl_fixed_from_int(y - oy));
        else if (!strcmp(what, "move"))
            wl_touch_send_motion(t, now_ms(), 0, wl_fixed_from_int(x - ox), wl_fixed_from_int(y - oy));
        else
            wl_touch_send_up(t, serial, now_ms(), 0);
        wl_touch_send_frame(t);
    }
    if (!strcmp(what, "up")) {
        wl_list_remove(&finger_gone.link);
        finger = NULL;
    }
    wl_display_flush_clients(display);
}

static int tap_up(void *data)
{
    touch("up", 0, 0);
    return 0;
}

/* ----------------------------------------------------------------------------- ctl */
struct ctl {
    int fd, len;
    struct wl_event_source *source;
    char buf[256];
};

static struct wl_event_source *tap_timer;

static void command(struct ctl *c, char *line)
{
    char what[16];
    int x = 0, y = 0;
    int n = sscanf(line, "%15s %d %d", what, &x, &y);
    if (n == 3 && (!strcmp(what, "down") || !strcmp(what, "move"))) {
        touch(what, x, y);
    } else if (n >= 1 && !strcmp(what, "up")) {
        touch("up", 0, 0);
    } else if (n == 3 && !strcmp(what, "tap")) {
        touch("down", x, y);
        wl_event_source_timer_update(tap_timer, 100);
    } else if (n == 2 && !strcmp(what, "dump")) {
        struct surface *s;
        wl_list_for_each(s, &surfaces, link) {
            if (x--)
                continue;
            FILE *f = fopen("surface", "w");
            if (f && s->pixels)
                fwrite(s->pixels, 4, (size_t)s->w * s->h, f);
            if (f)
                fclose(f);
            break;
        }
        dprintf(c->fd, ".\n");
    } else if (n >= 1 && !strcmp(what, "surfaces")) {
        struct surface *s;
        wl_list_for_each(s, &surfaces, link) {
            int ox, oy;
            pid_t pid;
            origin(s, &ox, &oy);
            wl_client_get_credentials(wl_resource_get_client(s->res), &pid, NULL, NULL);
            long opaque = 0;
            for (long i = 0; s->pixels && i < (long)s->w * s->h; i++)
                opaque += s->pixels[i] >> 24 != 0;
            dprintf(c->fd, "%dx%d+%d+%d pid=%d pixels=%ld z=%g alpha=%g %s%s %s\n", s->w, s->h, ox, oy, pid,
                    opaque, s->z, s->alpha, s->pixels ? "shown" : "empty", s->parent ? " sub" : "", s->name);
        }
        dprintf(c->fd, ".\n");
    } else {
        dprintf(c->fd, "err %s\n", line);
    }
}

static int on_ctl(int fd, uint32_t mask, void *data)
{
    struct ctl *c = data;
    ssize_t n = read(fd, c->buf + c->len, sizeof c->buf - 1 - c->len);
    if (n <= 0) {
        wl_event_source_remove(c->source);
        close(fd);
        free(c);
        return 0;
    }
    c->len += n;
    c->buf[c->len] = 0;
    char *line = c->buf, *end;
    while ((end = strchr(line, '\n'))) {
        *end = 0;
        command(c, line);
        line = end + 1;
    }
    c->len = strlen(line);
    memmove(c->buf, line, c->len + 1);
    if (c->len >= (int)sizeof c->buf - 1)
        c->len = 0;
    return 0;
}

static int on_accept(int fd, uint32_t mask, void *data)
{
    int client = accept4(fd, NULL, NULL, SOCK_CLOEXEC);
    if (client < 0)
        return 0;
    struct ctl *c = calloc(1, sizeof *c);
    c->fd = client;
    c->source = wl_event_loop_add_fd(loop, client, WL_EVENT_READABLE, on_ctl, c);
    return 0;
}

static int on_signal(int sig, void *data)
{
    wl_display_terminate(display);
    return 0;
}

static int unix_listen(const char *path)
{
    struct sockaddr_un a = { .sun_family = AF_UNIX };
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    snprintf(a.sun_path, sizeof a.sun_path, "%s", path);
    unlink(path);
    if (fd < 0 || bind(fd, (struct sockaddr *)&a, sizeof a) || listen(fd, 8)) {
        perror(path);
        exit(1);
    }
    return fd;
}

int main(int argc, char **argv)
{
    char path[256];
    if (argc != 2 || chdir(argv[1])) { /* relative names: unix socket paths are short */
        fprintf(stderr, "usage: screend DIR\n");
        return 2;
    }
    signal(SIGPIPE, SIG_IGN);
    size_t size = sizeof *frame + (size_t)W * H * 4;
    int fd = open("frame", O_RDWR | O_CREAT | O_CLOEXEC, 0600);
    if (fd < 0 || ftruncate(fd, size) ||
        (frame = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0)) == MAP_FAILED) {
        perror("frame");
        return 1;
    }
    memcpy(frame->magic, "NACF", 4);
    frame->width = W;
    frame->height = H;
    frame->seq = frame->mapped = frame->commits = 0;
    screen = (uint32_t *)(frame + 1);
    memset(screen, 0, (size_t)W * H * 4);

    wl_list_init(&surfaces);
    wl_list_init(&touches);
    wl_list_init(&ivi_shells);
    display = wl_display_create();
    loop = wl_display_get_event_loop(display);
    unlink("wayland");
    if (!getcwd(path, sizeof path - 16) || wl_display_add_socket_fd(display, unix_listen("wayland"))) {
        fprintf(stderr, "screend: cannot serve wayland\n");
        return 1;
    }
    wl_display_init_shm(display);
    wl_global_create(display, &wl_compositor_interface, 3, NULL, bind_compositor);
    wl_global_create(display, &wl_subcompositor_interface, 1, NULL, bind_subcompositor);
    wl_global_create(display, &wl_shell_interface, 1, NULL, bind_shell);
    wl_global_create(display, &wl_seat_interface, 3, NULL, bind_seat);
    wl_global_create(display, &wl_output_interface, 2, NULL, bind_output);
    wl_global_create(display, &ivi_interface, 1, NULL, bind_ivi);
    wl_global_create(display, &ivi_input_interface, 1, NULL, bind_ivi_input);
    wl_global_create(display, &ivi_shell_interface, 1, NULL, bind_ivi_shell);
    tick = wl_event_loop_add_timer(loop, on_tick, NULL);
    tap_timer = wl_event_loop_add_timer(loop, tap_up, NULL);
    wl_event_loop_add_fd(loop, unix_listen("ctl"), WL_EVENT_READABLE, on_accept, NULL);
    wl_event_loop_add_signal(loop, SIGINT, on_signal, NULL);
    wl_event_loop_add_signal(loop, SIGTERM, on_signal, NULL);
    wl_display_run(display);
    unlink("ctl");
    unlink("wayland");
    wl_display_destroy_clients(display);
    wl_display_destroy(display);
    return 0;
}
