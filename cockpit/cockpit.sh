#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# The virtual cockpit. Options: --no-hmi, --no-phone, --photo F.png (see README.md).
here=$(cd "$(dirname "$0")" && pwd) || exit 1
python=$here/../data/venv-ui/bin/python
if [ ! -x "$python" ]; then
    echo "cockpit.sh: $python is missing, run setup.sh" >&2
    exit 1
fi
exec "$python" -B "$here/cockpit.py" "$@"
