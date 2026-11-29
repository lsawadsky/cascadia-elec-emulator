"""Web server: serves web/ and a WebSocket at /ws speaking docs/PROTOCOL.md.

Run:  .venv/bin/python -m emulator.server   (then open http://localhost:8642)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging

from aiohttp import web, WSMsgType

from . import config, layout
from .sim import Simulation

WEB = config.ROOT / "web"


def make_app(sim: Simulation) -> web.Application:
    app = web.Application()
    clients: set = set()

    async def index(request):
        return web.FileResponse(WEB / "index.html")

    def layout_msg():
        can_ids = {}
        if sim.can.db is not None:
            can_ids = {f"0x{m.frame_id:X}": m.name for m in sim.can.db.messages}
        return {"type": "layout", "table": layout.TABLE, "devices": layout.DEVICES, "cables": layout.CABLES,
                "boards": config.BOARDS, "can_ids": can_ids}

    async def ws_handler(request):
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=4 * 1024 * 1024)
        await ws.prepare(request)
        clients.add(ws)
        await ws.send_json(layout_msg())
        # replay recent logs so a new page has context
        for entry in list(sim.logs)[-200:]:
            await ws.send_json({"type": "log", "source": entry["source"], "text": entry["text"]})
        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    try:
                        sim.commands.put(json.loads(msg.data))
                    except json.JSONDecodeError:
                        pass
        finally:
            clients.discard(ws)
        return ws

    async def broadcaster(app):
        log_seen = len(sim.logs)
        total_logs = 0
        while True:
            await asyncio.sleep(0.1)
            if not clients:
                continue
            msgs = []
            if sim.snapshot:
                msgs.append(sim.snapshot)
            frames = sim.can.take_ui_frames()
            if frames:
                out = []
                for f in frames:
                    name, sig = sim.can.decode(f)
                    d = f.to_json()
                    d["name"], d["signals"] = name, sig
                    out.append(d)
                msgs.append({"type": "can", "frames": out})
            # new log lines (the deque may have dropped old ones)
            logs = list(sim.logs)
            new = logs[log_seen:] if log_seen <= len(logs) else logs
            log_seen = len(logs)
            if len(logs) == sim.logs.maxlen:
                log_seen = len(logs)  # deque full: positions shift; resend nothing old
            for entry in new:
                msgs.append({"type": "log", "source": entry["source"], "text": entry["text"]})
            pit = list(sim.pit_frames)[-20:]
            if pit:
                msgs.append({"type": "telemetry", "frames": pit, "count": sim.pit_count})
            data = [json.dumps(m) for m in msgs]
            for ws in list(clients):
                try:
                    for d in data:
                        await ws.send_str(d)
                except Exception:
                    clients.discard(ws)

    async def on_startup(app):
        app["bcast"] = asyncio.create_task(broadcaster(app))

    app.router.add_get("/", index)
    app.router.add_get("/ws", ws_handler)
    app.router.add_static("/", WEB, show_index=False)
    app.on_startup.append(on_startup)
    return app


def main():
    ap = argparse.ArgumentParser(description="Cascadia electrical system emulator")
    ap.add_argument("--port", type=int, default=8642)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING)
    print("Starting Renode and loading 7 boards (takes ~20 s)...", flush=True)
    sim = Simulation()
    sim.start()
    print(f"Emulator running: open http://{args.host}:{args.port}", flush=True)
    web.run_app(make_app(sim), host=args.host, port=args.port, print=None)


if __name__ == "__main__":
    main()
