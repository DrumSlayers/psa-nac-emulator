#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Shows the example in the emulated NAC: makes the changed menu from your dump, draws an icon, starts the
# factory screens with both laid over the factory files for this run. Options after it go to hmi/factory.py.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
E=$here/../..
M=media/datastore/ui/HMIApplications/Conn/Internet/qml/InternetHMILib/INTERNET_0006SkinLogic.qml
mkdir -p "$here/build"
awk -v dir=/opt/example -v label="My App" -f "$here/menu.awk" "$E/hmi/build/p2/$M" > "$here/build/menu.qml" ||
    { echo "run.sh: the applications menu of this firmware is not the one menu.awk knows" >&2; exit 1; }
# the three states of the button's icon, 192x140, as the menu reads them: NAME, NAME_click, NAME_disable
/usr/bin/python3 - "$here/build/icon" <<'PY'
import sys
from PIL import Image, ImageDraw
for suffix, colour in (("", "#ededff"), ("_click", "#048ee5"), ("_disable", "#55606e")):
    image = Image.new("RGBA", (192, 140))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((56, 30, 136, 110), radius=14, outline=colour, width=6)
    draw.polygon(((84, 52), (84, 88), (114, 70)), fill=colour)
    image.save(sys.argv[1] + suffix, "PNG")
PY
exec /usr/bin/python3 "$E/hmi/factory.py" --stock --bind "$here:/opt/example" \
    --bind "$here/build/menu.qml:/mnt/mmc_ovip/$M" "$@"
