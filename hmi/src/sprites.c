// SPDX-License-Identifier: GPL-3.0-or-later
/* For DriveApplication, whose energy page turns the wheels with sprites it draws itself (the QML type
 * SpriteAnimation of libdeclarative_drivecomponentsplugin.so). It relies on two liberties of the car's graphics
 * driver (Vivante) that the Mesa of the emulator does not take; without them the wheels stay still:
 *  - its fragment shader gives no precision, which GLSL ES requires: Mesa refuses to compile it;
 *  - it loads the pictures on a context of its own with an offscreen surface (pbuffer) of the window's
 *    configuration, which Mesa does not have under Wayland. That context needs no surface at all. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdlib.h>
#include <string.h>

typedef void *handle;
enum { FRAGMENT_SHADER = 0x8B30, SHADER_TYPE = 0x8B4F };
static const char PRECISION[] = "precision mediump float;\n";
static char surfaceless;            /* its address stands for the surface Mesa does not have */

#define NEXT(name) static __typeof__(&name) next; if (!next) next = (__typeof__(&name))dlsym(RTLD_NEXT, #name)

void glGetShaderiv(unsigned int shader, unsigned int what, int *value);

/* These words must come before a precision, or give one: such a shader is left as it is. */
static int leave(const char *text, int length)
{
    static const char *const words[] = {"precision ", "#version", "#extension"};
    size_t size = length < 0 ? strlen(text) : (size_t)length;
    for (int i = 0; i < 3; i++)
        if (memmem(text, size, words[i], strlen(words[i])))
            return 1;
    return 0;
}

void glShaderSource(unsigned int shader, int count, const char *const *texts, const int *lengths)
{
    NEXT(glShaderSource);
    int type = 0, whole = 0;
    glGetShaderiv(shader, SHADER_TYPE, &type);
    for (int i = 0; i < count; i++)
        whole |= leave(texts[i], lengths ? lengths[i] : -1);
    const char **more_texts = malloc((count + 1) * sizeof *more_texts);
    int *more_lengths = malloc((count + 1) * sizeof *more_lengths);
    if (type != FRAGMENT_SHADER || whole || !more_texts || !more_lengths) {
        next(shader, count, texts, lengths);
    } else {
        more_texts[0] = PRECISION;
        more_lengths[0] = -1;
        for (int i = 0; i < count; i++) {
            more_texts[i + 1] = texts[i];
            more_lengths[i + 1] = lengths ? lengths[i] : -1;
        }
        next(shader, count + 1, more_texts, more_lengths);
    }
    free(more_texts);
    free(more_lengths);
}

handle eglCreatePbufferSurface(handle display, handle config, const int *attributes)
{
    NEXT(eglCreatePbufferSurface);
    handle surface = next(display, config, attributes);
    return surface ? surface : &surfaceless;
}

unsigned int eglMakeCurrent(handle display, handle draw, handle read, handle context)
{
    NEXT(eglMakeCurrent);
    return next(display, draw == &surfaceless ? NULL : draw, read == &surfaceless ? NULL : read, context);
}

unsigned int eglDestroySurface(handle display, handle surface)
{
    NEXT(eglDestroySurface);
    return surface == &surfaceless ? 1 : next(display, surface);
}
