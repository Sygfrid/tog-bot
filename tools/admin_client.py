#!/usr/bin/env python3
"""Client pour parler à admin_agent.py (processus élevé). Usage CLI :
  python tools/admin_client.py ping
  python tools/admin_client.py move 960 540
  python tools/admin_client.py click 1084 237
  python tools/admin_client.py key z 0.25
  python tools/admin_client.py stop
"""
from __future__ import annotations

import json
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REF = ROOT / "refs"
TOKEN_FILE = REF / "admin_token.txt"
PORT = 50557


def send(req: dict, timeout: float = 30.0) -> dict:
    global PORT
    token = TOKEN_FILE.read_text(encoding="utf-8").strip()
    req = dict(req)
    req["token"] = token
    try:
        port = int(json.loads((REF / "admin_agent_ready.txt").read_text(encoding="utf-8"))["port"])
    except Exception:
        port = PORT
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
        s.sendall((json.dumps(req) + "\n").encode("utf-8"))
        data = b""
        while not data.endswith(b"\n"):
            chunk = s.recv(4096)
            if not chunk:
                break
            data += chunk
    return json.loads(data.decode("utf-8"))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: admin_client.py ping|move x y|click x y|key k hold|stop")
        raise SystemExit(2)
    cmd = sys.argv[1]
    if cmd == "move":
        req = {"cmd": "move", "x": int(sys.argv[2]), "y": int(sys.argv[3])}
    elif cmd == "click":
        req = {"cmd": "click", "x": int(sys.argv[2]), "y": int(sys.argv[3])}
    elif cmd == "key":
        req = {"cmd": "key", "key": sys.argv[2], "hold": float(sys.argv[3]) if len(sys.argv) > 3 else 0.25}
    else:
        req = {"cmd": cmd}
    print(json.dumps(send(req), ensure_ascii=False))
