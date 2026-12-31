#!/usr/bin/env python3
"""Ask a j5-browser desktop to resize itself, the way the KasmVNC web client does.

Usage: request-resize.py PORT USER PASSWORD WIDTH HEIGHT

Connects to the web desktop on 127.0.0.1:PORT, speaks just enough RFB over a WebSocket
to send a SetDesktopSize request, and prints the size the server reports afterwards
(the server's answer is not trusted: tests check the X display itself with xdpyinfo).
Standard library only.
"""
import base64
import os
import socket
import struct
import sys


def read_exact(sock, count):
    data = b""
    while len(data) < count:
        chunk = sock.recv(count - len(data))
        if not chunk:
            raise ConnectionError("connection closed")
        data += chunk
    return data


class WebSocket:
    def __init__(self, port, user, password):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.buffer = b""
        auth = base64.b64encode(f"{user}:{password}".encode()).decode()
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(
            (
                "GET /websockify HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{port}\r\n"
                f"Origin: http://127.0.0.1:{port}\r\n"
                "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
                "Sec-WebSocket-Protocol: binary\r\n"
                f"Authorization: Basic {auth}\r\n\r\n"
            ).encode()
        )
        head = b""
        while b"\r\n\r\n" not in head:
            head += read_exact(self.sock, 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise ConnectionError(head.split(b"\r\n")[0].decode())

    def send(self, payload):
        mask = os.urandom(4)
        length = len(payload)
        header = bytes([0x82])
        if length < 126:
            header += bytes([0x80 | length])
        else:
            header += bytes([0x80 | 126]) + struct.pack(">H", length)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(header + mask + masked)

    def _frame(self):
        first, second = read_exact(self.sock, 2)
        length = second & 0x7F
        if length == 126:
            (length,) = struct.unpack(">H", read_exact(self.sock, 2))
        elif length == 127:
            (length,) = struct.unpack(">Q", read_exact(self.sock, 8))
        return first & 0x0F, read_exact(self.sock, length)

    def recv(self, count):
        while len(self.buffer) < count:
            opcode, data = self._frame()
            if opcode == 8:
                raise ConnectionError("closed by the server")
            if opcode in (1, 2, 0):
                self.buffer += data
        data, self.buffer = self.buffer[:count], self.buffer[count:]
        return data


def main():
    port, user, password, width, height = sys.argv[1:6]
    width, height = int(width), int(height)
    ws = WebSocket(int(port), user, password)
    ws.recv(12)  # "RFB 003.008\n"
    ws.send(b"RFB 003.008\n")
    (types,) = struct.unpack("B", ws.recv(1))
    kinds = ws.recv(types)
    if 1 not in kinds:
        raise SystemExit(f"the server offers no 'None' security type: {list(kinds)}")
    ws.send(b"\x01")
    (result,) = struct.unpack(">I", ws.recv(4))
    if result != 0:
        raise SystemExit("security handshake failed")
    ws.send(b"\x01")  # ClientInit: shared
    old_w, old_h = struct.unpack(">HH", ws.recv(4))
    ws.recv(16)  # pixel format
    (name_len,) = struct.unpack(">I", ws.recv(4))
    ws.recv(name_len)
    # SetEncodings: ExtendedDesktopSize (-308) and Raw, so the server accepts resizing.
    ws.send(struct.pack(">BxHii", 2, 2, -308, 0))
    # SetDesktopSize: one screen covering the new size.
    ws.send(
        struct.pack(">BxHHBx", 251, width, height, 1)
        + struct.pack(">IHHHHI", 0, 0, 0, width, height, 0)
    )
    print(f"server was {old_w}x{old_h}; asked for {width}x{height}")


if __name__ == "__main__":
    main()
