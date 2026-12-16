#!/usr/bin/env python3
"""Agent d'entrée élevé (admin) : reçoit des commandes JSON sur 127.0.0.1 et exécute souris/clavier.
Lancé via UAC (Start-Process -Verb RunAs). Fichiers d'état dans <projet>/refs/.
"""
from __future__ import annotations

import ctypes
import json
import os
import socket
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REF = ROOT / "refs"
REF.mkdir(exist_ok=True)
TOKEN_FILE = REF / "admin_token.txt"
READY_FILE = REF / "admin_agent_ready.txt"
LOG_FILE = REF / "admin_agent.log"
PORT = int(os.environ.get("TOG_AGENT_PORT", "50557"))


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def log(msg: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    try:
        print(line, flush=True)
    except Exception:
        pass
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


BOTS: dict[str, subprocess.Popen] = {}


def main() -> int:
    global TOKEN, SERVER
    TOKEN = TOKEN_FILE.read_text(encoding="utf-8").strip() if TOKEN_FILE.exists() else ""
    if not TOKEN:
        TOKEN = os.urandom(16).hex()
        TOKEN_FILE.write_text(TOKEN, encoding="utf-8")

    import pyautogui

    pyautogui.FAILSAFE = False
    pyautogui.PAUSE = 0.02

    def dispatch(req: dict) -> dict:
        if req.get("token") != TOKEN:
            return {"ok": False, "error": "bad token"}
        cmd = req.get("cmd")
        if cmd == "ping":
            return {"ok": True, "admin": is_admin(), "cursor": list(pyautogui.position()), "port": PORT}
        if cmd == "cursor":
            return {"ok": True, "cursor": list(pyautogui.position())}
        if cmd == "move":
            pyautogui.moveTo(int(req["x"]), int(req["y"]), duration=float(req.get("duration", 0.1)))
            return {"ok": True, "cursor": list(pyautogui.position())}
        if cmd == "click":
            x, y = req.get("x"), req.get("y")
            if x is not None and y is not None:
                pyautogui.moveTo(int(x), int(y), duration=float(req.get("duration", 0.12)))
                time.sleep(0.05)
            pyautogui.click(button=req.get("button", "left"), clicks=int(req.get("clicks", 1)),
                            interval=float(req.get("interval", 0.06)))
            return {"ok": True, "cursor": list(pyautogui.position())}
        if cmd == "mousedown":
            pyautogui.mouseDown(button=req.get("button", "left"))
            return {"ok": True}
        if cmd == "mouseup":
            pyautogui.mouseUp(button=req.get("button", "left"))
            return {"ok": True}
        if cmd == "key":
            k = req["key"]
            hold = float(req.get("hold", 0.25))
            pyautogui.keyDown(k)
            time.sleep(hold)
            pyautogui.keyUp(k)
            return {"ok": True}
        if cmd == "keydown":
            pyautogui.keyDown(req["key"])
            return {"ok": True}
        if cmd == "keyup":
            pyautogui.keyUp(req["key"])
            return {"ok": True}
        if cmd == "spawn":
            name = req.get("name", "bot")
            args = req.get("args", [])
            cwd = req.get("cwd", str(ROOT))
            out = req.get("out")
            old = BOTS.get(name)
            if old is not None and old.poll() is None:
                return {"ok": False, "error": "already running", "pid": old.pid}
            fh = open(out, "ab") if out else subprocess.DEVNULL
            p = subprocess.Popen([sys.executable, "-u"] + list(args), cwd=cwd,
                                 stdin=subprocess.DEVNULL, stdout=fh, stderr=subprocess.STDOUT,
                                 creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
            BOTS[name] = p
            log(f"spawn {name}: pid={p.pid} args={args}")
            return {"ok": True, "pid": p.pid}
        if cmd == "status":
            return {"ok": True, "bots": {k: {"pid": v.pid, "alive": v.poll() is None, "code": v.poll()} for k, v in BOTS.items()}}
        if cmd == "kill":
            name = req.get("name", "bot")
            p = BOTS.get(name)
            if p is None or p.poll() is not None:
                return {"ok": True, "killed": False}
            try:
                p.terminate()
            except Exception:
                pass
            return {"ok": True, "killed": True}
        if cmd == "stop":
            log("stop demandé")
            threading.Thread(target=SERVER.shutdown, daemon=True).start()
            return {"ok": True}
        return {"ok": False, "error": f"unknown cmd {cmd!r}"}

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            while True:
                try:
                    line = self.rfile.readline()
                except Exception:
                    break
                if not line:
                    break
                try:
                    req = json.loads(line.decode("utf-8"))
                    resp = dispatch(req)
                except Exception as e:  # noqa: BLE001
                    resp = {"ok": False, "error": repr(e)}
                try:
                    self.wfile.write((json.dumps(resp) + "\n").encode("utf-8"))
                    self.wfile.flush()
                except Exception:
                    break

    class Server(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    SERVER = Server(("127.0.0.1", PORT), Handler)
    READY_FILE.write_text(json.dumps({"pid": os.getpid(), "port": PORT, "admin": is_admin()}), encoding="utf-8")
    log(f"agent prêt pid={os.getpid()} port={PORT} admin={is_admin()} token={TOKEN[:6]}…")
    try:
        SERVER.serve_forever()
    finally:
        try:
            READY_FILE.unlink(missing_ok=True)
        except Exception:
            pass
        log("agent arrêté")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
