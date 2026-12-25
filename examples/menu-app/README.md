# examples/menu-app — your application in the NAC's Applications menu

A button of your own in the *My apps* tab of the factory Applications menu, and the page it opens: QML loaded by the factory program itself, with the factory colours and fonts. This is how a mod such as a settings page gets on the screen of a NAC.

| The button, next to the factory one | The page |
|---|---|
| ![Button in the Applications menu](../../docs/img/menu-app-button.webp) | ![The page of the example](../../docs/img/menu-app-page.webp) |

```sh
examples/menu-app/run.sh            # needs ./nac-emu setup DUMP first
# from another terminal (the cockpit does not show the example: it starts its own stock screens):
./nac-emu hmi-ctl tap 1330 665      # second tab of the menu ("My apps")
./nac-emu hmi-ctl tap 1120 270      # the button
./nac-emu hmi-ctl shot page.png
```

`Page.qml` is read at each start: change it and run again.

## How it works

- **No factory file is shipped or changed.** `menu.awk` makes a copy of *your* NAC's menu file (`INTERNET_0006SkinLogic.qml`) with four additions: the tab always shown, a `Loader` for the page, a button in the grid, and the tabs hidden while the page is open. It refuses a menu file that is not the one it knows.
- **In the emulator**, `run.sh` lays that copy and this folder over the factory paths for one run (`hmi --bind`).
- **On a NAC**, an installer would do the same at each boot: a bind mount of the copy over the factory file, before the menu is read, with a way back to the factory menu if it fails to start.
- **The icon** is three PNG files of 192x140 without extension (`icon`, `icon_click`, `icon_disable`), drawn by `run.sh`.
- **The page** closes itself with `parent.active = false`. It can use what the factory pages use: `UiKit` for the style, `XMLHttpRequest` to talk to a daemon of yours on `127.0.0.1`.

## Tried, and not tried

Tried on 2026-12-24 with firmware 44.07.33.32, in the emulator: the button shows, the page opens, touches arrive, *Back* returns to the menu.

Not tried here: the installer for a real NAC and its safeguards, the day style, the home key and other applications coming over the page. Another firmware may have another menu file: `menu.awk` then stops instead of guessing.
