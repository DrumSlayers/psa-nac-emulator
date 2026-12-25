# SPDX-License-Identifier: GPL-3.0-or-later
import os, socket, sys
from PIL import Image
R = f"{os.environ.get('XDG_RUNTIME_DIR', '/tmp')}/nac-emu-hmi/screen"


def ctl(line):
    s = socket.socket(socket.AF_UNIX)
    s.connect(R + '/ctl')
    s.sendall((line + '\n').encode())
    s.settimeout(3)
    out = b''
    while not out.endswith(b'.\n'):
        out += s.recv(4096)
    return out.decode()


rows = ctl('surfaces').splitlines()[:-1]
for i, row in enumerate(rows):
    ctl(f'dump {i}')
    w, h = map(int, row.split('+')[0].split('x'))
    if 'shown' in row:
        im = Image.frombuffer('RGBA', (w, h), open(R + '/surface', 'rb').read(), 'raw', 'BGRA', 0, 1)
        im.save(f'surface{i}.png')
        print(row, im.getextrema())
    else:
        print(row)
