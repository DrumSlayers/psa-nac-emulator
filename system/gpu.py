#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The PC's graphics card for the programs of the virtual NAC (virtual-nac.sh).

    gpu.py --ask RUNDIR     exit status 0 when the PC has a graphics card to draw with; prints which, or why not
    gpu.py RUNDIR

The second form runs virgl_test_server (virglrenderer) and gives it the connections that the guest's relay (src/virgld.c)
sends over RUNDIR/gpu-link.sock, the virtio serial port "nac.gpu".

The Mesa of the NAC's side normally shares memory with the server, by a descriptor passed on the socket: that
cannot cross to a virtual machine. An older form of the protocol carries the pixels in the stream instead, and
both that Mesa (20.3.5) and today's server still know it: the client falls back to it when its question "which
version?" gets no answer, so that question is taken out of each connection here.
"""
import os, selectors, shutil, signal, socket, struct, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
DATA, OPEN, CLOSE = 0, 1, 2
CREATE_RENDERER, PING = 8, 10


def ask(run):
    """Whether to draw with the graphics card, decided as for the factory screens alone."""
    sys.path.append(f"{HERE}/../hmi")
    from factory import graphics_card
    path = f"{run}/virgl.sock"
    if os.path.exists(path):                # left by a system that was killed
        os.unlink(path)
    gpu, what = graphics_card(path)
    print(f"virtual-nac: drawing {'with the graphics card' if gpu else 'in software'}: {what}", flush=True)
    return gpu


def server(run):
    """virgl_test_server on RUNDIR/virgl.sock, with the preload that ../hmi/src/virglcaps.c explains."""
    if not shutil.which("virgl_test_server"):
        sys.exit("--gpu needs virgl_test_server, which comes with virglrenderer")
    lib, path = f"{run}/libvirglcaps.so", f"{run}/virgl.sock"
    subprocess.run([f"{HERE}/../tools/zig", "cc", "-O2", "-shared", "-fPIC", "-o", lib,
                    f"{HERE}/../hmi/src/virglcaps.c", "-ldl"], check=True)
    if os.path.exists(path):
        os.unlink(path)
    # in its own session, so it ends only when told; told also (SIGTERM) when this script is killed outright
    with open(f"{run}/gpu.log", "w") as log:
        proc = subprocess.Popen(["setpriv", "--pdeathsig", "TERM", "--",
                                 "virgl_test_server", "--use-egl-surfaceless", "--socket-path", path],
                                env={**os.environ, "LD_PRELOAD": lib}, stdout=log, stderr=log, start_new_session=True)
    while not os.path.exists(path):
        if proc.poll() is not None:
            sys.exit(f"virgl_test_server stopped, see {run}/gpu.log")
        time.sleep(0.05)
    return proc, path


class Start:
    """The first bytes a client sends, without its question about the protocol's version."""

    def __init__(self):
        self.held = b""

    def feed(self, data):
        """Bytes to pass on now, and whether the start is over."""
        self.held += data
        if len(self.held) < 8:
            return b"", False
        length, command = struct.unpack_from("<II", self.held)
        if command != CREATE_RENDERER:
            return self.held, True
        end = 8 + length                    # this command counts its length in bytes
        if len(self.held) < end + 8:
            return b"", False
        out = self.held[:end] + (self.held[end + 8:] if struct.unpack_from("<II", self.held, end) == (0, PING)
                                 else self.held[end:])
        return out, True


class Link:
    def __init__(self, link, path):
        self.link, self.path = link, path
        self.sel = selectors.DefaultSelector()
        self.out = {link: bytearray()}      # what each socket has still to take
        self.conns, self.ids, self.starts = {}, {}, {}
        self.opened = self.to_server = self.to_guest = 0        # for the line written at the end
        self.inbuf = bytearray()
        link.setblocking(False)
        self.sel.register(link, selectors.EVENT_READ)

    def send(self, sock, data):
        if not data:
            return
        self.out[sock] += data
        self.sel.modify(sock, selectors.EVENT_READ | selectors.EVENT_WRITE)

    def frame(self, ident, kind, data=b""):
        self.send(self.link, struct.pack("<BBH", ident, kind, len(data)) + data)

    def drop(self, ident):
        conn = self.conns.pop(ident, None)
        if conn:
            self.sel.unregister(conn)
            del self.ids[conn], self.out[conn]
            self.starts.pop(ident, None)
            conn.close()
        return conn

    def from_guest(self, ident, kind, data):
        if kind == OPEN:
            self.opened += 1
            self.drop(ident)
            conn = socket.socket(socket.AF_UNIX)
            conn.connect(self.path)
            conn.setblocking(False)
            self.conns[ident], self.ids[conn], self.out[conn], self.starts[ident] = conn, ident, bytearray(), Start()
            self.sel.register(conn, selectors.EVENT_READ)
        elif kind == CLOSE:
            if self.drop(ident):            # the guest went first: answer
                self.frame(ident, CLOSE)
        elif ident in self.conns:
            if ident in self.starts:
                data, over = self.starts[ident].feed(data)
                if over:
                    del self.starts[ident]
            self.to_server += len(data)
            self.send(self.conns[ident], data)

    def flush(self, sock):
        buf = self.out[sock]
        try:
            del buf[:sock.send(buf)]
        except BlockingIOError:
            return
        except OSError:
            if sock is self.link:
                raise
            self.frame(self.ids[sock], CLOSE)
            self.drop(self.ids[sock])
            return
        if not buf:
            self.sel.modify(sock, selectors.EVENT_READ)

    def run(self):
        while True:
            for key, events in self.sel.select():
                sock = key.fileobj
                if sock.fileno() < 0 or sock not in self.out:
                    continue                # closed earlier in this round
                if events & selectors.EVENT_WRITE:
                    self.flush(sock)
                    if sock not in self.out:
                        continue
                if not events & selectors.EVENT_READ:
                    continue
                if sock is self.link:
                    data = sock.recv(1 << 20)
                    if not data:
                        return              # the virtual machine has stopped
                    self.inbuf += data
                    while len(self.inbuf) >= 4:
                        ident, kind, length = struct.unpack_from("<BBH", self.inbuf)
                        if len(self.inbuf) < 4 + length:
                            break
                        payload = bytes(self.inbuf[4:4 + length])
                        del self.inbuf[:4 + length]
                        self.from_guest(ident, kind, payload)
                else:
                    ident = self.ids[sock]
                    try:
                        data = sock.recv(60000)
                    except BlockingIOError:
                        continue
                    except OSError:
                        data = b""
                    if data:
                        self.to_guest += len(data)
                        self.frame(ident, DATA, data)
                    else:                   # the server went first; the guest answers with its own "close"
                        self.drop(ident)
                        self.frame(ident, CLOSE)


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--ask":
        sys.exit(0 if ask(sys.argv[2]) else 1)
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    run = sys.argv[1]
    # a closed terminal (SIGHUP) must still end the server, through `finally` (while it starts: its pdeathsig)
    for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(number, lambda *_: sys.exit(0))
    proc, path = server(run)
    carried = None
    try:
        link = socket.socket(socket.AF_UNIX)
        while True:                         # QEMU makes this socket when it starts
            try:
                link.connect(f"{run}/gpu-link.sock")
                break
            except OSError:
                time.sleep(0.2)
        carried = Link(link, path)
        carried.run()
    finally:
        for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):     # a second signal must not skip this
            signal.signal(number, signal.SIG_IGN)
        if carried:     # what was drawn through here, for RUN/gpu.err
            print(f"gpu: {carried.opened} connections, {carried.to_server >> 20} MiB to the server, "
                  f"{carried.to_guest >> 20} MiB back", flush=True)
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass


if __name__ == "__main__":
    main()
