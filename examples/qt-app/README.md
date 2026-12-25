# examples/qt-app — the smallest native application for the NAC

One Qt 5.5 window drawn by a QML file, built on the PC and shown in the emulator. Tap it: the counter goes up.

![The example on the emulated NAC screen](../../docs/img/native-app.webp)

```sh
examples/qt-app/build.sh                    # needs ./nac-emu setup DUMP first; about 40 s
./nac-emu hmi --bind examples/qt-app:/opt/example \
    --run "/opt/example/build/nac-emu-example -platform wayland /opt/example/app.qml" nsm
./nac-emu hmi-ctl shot app.png              # from another terminal; also: tap X Y
```

`nsm` starts the screen with no factory application, so the example has it for itself. `app.qml` is read at each start: change it and run again, no rebuild.

## How it is built

- **Libraries**: the Qt 5.5.0 of your dump (`data/rootfs/usr/lib/libQt5*.so.5`), and its GNU C++ library. Nothing of Qt is copied into the program.
- **Headers**: a NAC has none. `build.sh` downloads those of Qt 5.5.1 from Ubuntu 16.04 armhf (LGPL), checks their checksums and keeps them in `data/qt55-headers`. One line of them is changed there, for today's compilers. OpenGL ES headers are those of the PC (`libglvnd`).
- **Compiler**: `tools/zig c++` for the Cortex-A9 and glibc 2.18 of the NAC; linked as C so that zig's own C++ library stays out.

Written without exceptions, RTTI or the standard C++ containers: the program is compiled with the headers of one C++ library and runs with another, which is safe only as long as none of their types cross. Classes with `Q_OBJECT` need Qt's `moc`, which this example does not set up.

## Tried, and not tried

Tried on 2026-12-24 with firmware 44.07.33.32: the window shows, the animation runs, touches arrive.

Not tried: the application next to the factory ones (their window manager places and stacks surfaces by name, and does not know this one), an entry in the applications menu, the car's services from QML, and the real unit, where the graphics chip replaces the software rendering used here.
