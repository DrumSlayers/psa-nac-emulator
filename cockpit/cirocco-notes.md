# Simulated cluster (`cirocco.py`)

`Cirocco(transport="vuc"|"can")`. Views: `dials`, `navigation`, `personal` (`left_widget`/`right_widget`:
`media`, `navigation`, `trip_computer`, `tachometer`, `temperatures`), `minimal` (`view="minimal"`).
Tests: `../data/venv-ui/bin/python cirocco_test.py` (PNG in `/tmp/cirocco-test`).
For the panels: `sources()` (value, origin), `media()`, `call()`, `guidance()`, `emitted`, `capabilities`.

## PROVEN (in the NAC, not in the car)

- Bit positions of the short frames (`can-table.txt`) and of the long ones (`usdt-table.txt`).
- Whole long frames on `/dev/vuc_can` (`42 02 id len data`): the VuC does the ISO-TP.
  `transport="can"` reassembles the 8-byte frames and answers the flow control (0x2DC, 0x269, 0x0E9).
- LVDS tags: title `09`, album `10`, artist `11`, app `12`, cover `04`, call `25`-`29`, `30`,
  `36`-`38`, `43`, `44`, `4A` (hexadecimal, read in `libExportClient`).
- 0x328: origin, start of the text according to the origin, fields separated by a zero (title, album, artist).
- Map picture: framebuffer `/dev/fb2` (feature 06, upstream); the CIROCCO shows the top 354 lines
  of the 800x480 (`base-cirocco.config`).

## DEDUCED (PSA-RE AEE2010, reading of the code, photos)

- Signal names, physical scales, codes (pictograms, distances, lanes, gears, speed cameras).
- Layout of 0x229 (types 1, 2, 3). That of 0x0A9 type 1: positions from the table, roles by analogy.
- Text encoding (UTF-8, else Latin-1). Sub-type 7 = "Android Auto".
- LVDS takes precedence over the CAN text when both arrive; radio, phone or off clear the LVDS.
- Engine and battery warning lights when the ignition is on and the engine stopped.
- Video format asked according to the view (dials 0, navigation 1, window 3).
- Order of the call's rows: texts in the order of the tags (role of each tag unknown).

## INVENTED

- What the cluster declares in 0x2D7 (widgets, state of the pictures and of the database); airbag lights, km unit and
  `CLUSTER_APPEARANCE` of 0x217; picture number acknowledged in 0x31F. `emitted` marks each field.
- The drawing, the personal and minimal views (the personal one takes after a photo of a 3008), the scrolling of the
  side dials, the brightness curve, the blinking.
- Not sent: 0x2E7 (mood identifiers: frame on event, nothing honest to put in it).
- Absent: alert messages 0x1A1, cruise control set speed (fixed "---"), conversion to miles.

## Capturing the map picture on the bench

The NAC's qemu guest only has `/dev/fb0` (no IPU and no `/dev/fb2`, qemu `virt`), so the map does not come from a framebuffer.

1. **Android Auto's map (done)**: the bench loads the library of feature 06 that announces the "cluster" screen to
   the phone; `../android-auto/cluster_map.py` reads the phone's video on its socket and `screens.py` decodes it
   and passes it to `set_map(image)` (tested by `cockpit_test.py`). `set_map` wants the picture already cropped:
   an 800x480 picture is taken for the framebuffer and only its top 354 lines are kept.
2. **Map of the factory navigation**: the guest would need a fake 800x480x32 `/dev/fb2` (`vfb` module, plus the
   `mxcfb`/`mxc_ipu` ioctls used by `WindowManagerService`) copied to the PC. The first pixel carries the view tag
   (feature 06). Not done.
3. In the car (read only): copying `/dev/fb2` during guidance gives a real reference picture.
