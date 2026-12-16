#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Somerled.Design
"""Create a HA long-lived access token over the websocket API (stdlib only).
Reads an existing token from env HA_TOKEN; writes ONLY the new token to stdout. Never prints tokens elsewhere.

Usage: HA_TOKEN=... ha-longlived-token.py HOST [PORT] [NAME] [DAYS] | ssh root@station 'umask 077; cat > /etc/drivereport/ha_token'"""
import base64, json, os, socket, struct, sys

argv = sys.argv[1:]
if not argv: sys.stderr.write(__doc__ + "\n"); sys.exit(2)
HOST = argv[0]; PORT = int(argv[1]) if len(argv) > 1 else 8123
NAME = argv[2] if len(argv) > 2 else "DriveReport"; DAYS = int(argv[3]) if len(argv) > 3 else 3650

def send(sock, obj):
    data = json.dumps(obj).encode()
    hdr = bytearray([0x81])
    n = len(data)
    if n < 126: hdr.append(0x80 | n)
    elif n < 65536: hdr.append(0x80 | 126); hdr += struct.pack(">H", n)
    else: hdr.append(0x80 | 127); hdr += struct.pack(">Q", n)
    mask = os.urandom(4); hdr += mask
    sock.sendall(bytes(hdr) + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

def recvn(sock, n):
    buf = b""
    while len(buf) < n:
        c = sock.recv(n - len(buf))
        if not c: raise ConnectionError("connection closed")
        buf += c
    return buf

def recv(sock):
    msg = b""
    while True:
        b1, b2 = recvn(sock, 2)
        n = b2 & 0x7F
        if n == 126: n = struct.unpack(">H", recvn(sock, 2))[0]
        elif n == 127: n = struct.unpack(">Q", recvn(sock, 8))[0]
        mask = recvn(sock, 4) if b2 & 0x80 else None
        p = recvn(sock, n)
        if mask: p = bytes(b ^ mask[i % 4] for i, b in enumerate(p))
        op = b1 & 0x0F
        if op == 8: raise ConnectionError("server closed websocket")
        if op in (9, 10): continue
        msg += p
        if b1 & 0x80: return json.loads(msg)

def main():
    tok = os.environ.get("HA_TOKEN", "")
    if not tok: sys.stderr.write("no admin token in environment\n"); return 2
    s = socket.create_connection((HOST, PORT), timeout=20)
    key = base64.b64encode(os.urandom(16)).decode()
    s.sendall(("GET /api/websocket HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % (HOST, PORT, key)).encode())
    resp = b""
    while b"\r\n\r\n" not in resp: resp += s.recv(1)
    if b" 101 " not in resp.split(b"\r\n")[0]: sys.stderr.write("handshake failed: %s\n" % resp.split(b"\r\n")[0].decode()); return 1
    m = recv(s)
    if m.get("type") != "auth_required": sys.stderr.write("unexpected: %s\n" % m.get("type")); return 1
    send(s, {"type": "auth", "access_token": tok}); tok = None
    m = recv(s)
    if m.get("type") != "auth_ok": sys.stderr.write("auth failed: %s\n" % m.get("type")); return 1
    send(s, {"id": 1, "type": "auth/long_lived_access_token", "client_name": NAME, "lifespan": DAYS})
    m = recv(s)
    if not m.get("success"): sys.stderr.write("token request failed: %s\n" % json.dumps(m.get("error"))); return 1
    sys.stdout.write(m["result"]); sys.stdout.flush()
    sys.stderr.write("created long-lived token '%s' (%d days)\n" % (NAME, DAYS))
    s.close(); return 0

sys.exit(main())
