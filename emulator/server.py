"""Web server: serves web/ and a WebSocket at /ws speaking docs/PROTOCOL.md.

Run:  .venv/bin/python -m emulator.server   (then open http://localhost:8642)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from aiohttp import web, WSMsgType

from . import config, layout
from .sim import Simulation

WEB = config.ROOT / "web"


LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def checkout_path(data, key: str) -> Path:
    value = data.get(key) if isinstance(data, dict) else None
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError(f"Enter a {key} checkout path.")
    return Path(value.strip()).expanduser().absolute()


def make_app(sim: Simulation | None, startup_error: str | None, restart: Callable[[], None]) -> web.Application:
    app = web.Application()
    clients: set = set()
    restarting = False

    async def index(request):
        return web.FileResponse(WEB / "index.html")

    async def paths_handler(request):
        nonlocal restarting
        # Firmware paths can select local build scripts. Only accept changes from the local UI.
        if request.remote not in LOCAL_HOSTS or request.url.host not in LOCAL_HOSTS:
            raise web.HTTPForbidden()
        if request.method == "GET":
            return web.json_response({
                "firmware": str(config.FIRMWARE_DIR), "sunlink": str(config.SUNLINK_DIR),
                "startup_error": startup_error,
            })
        if request.headers.get("Origin") not in (None, str(request.url.origin())):
            raise web.HTTPForbidden()
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType()
        try:
            data = await request.json()
            firmware = checkout_path(data, "firmware")
            sunlink = checkout_path(data, "sunlink")
            if any(c in str(firmware) for c in '"\r\n'):
                raise ValueError("The firmware path cannot contain double quotes or line breaks.")
            if not (firmware / "firmware/components").is_dir() or not (
                firmware / "sim/emulation/chip/stm32f103rct6.resc"
            ).is_file():
                raise ValueError("Choose the firmware checkout root containing firmware/components and sim/emulation.")
            renode = config.renode_dir(firmware)
            if not (renode / "Renode.dll").is_file():
                raise ValueError(f"Renode is missing from {renode}. Run sim/setup/setup.sh in the firmware checkout.")
            if sunlink != config.SUNLINK_DIR and not (sunlink / config.DBC_REL_PATH).is_file():
                raise ValueError("Choose the Sunlink checkout root containing dbc/cascadia.dbc.")
        except (ValueError, OSError, RuntimeError) as exc:
            return web.json_response({"error": str(exc)}, status=400)

        if restarting or (sim is not None and sim.flashing):
            return web.json_response({"error": "Wait for the current restart or flash to finish."}, status=409)
        try:
            config.save_checkout_paths(firmware, sunlink)
        except OSError as exc:
            return web.json_response({"error": f"Could not save checkout paths: {exc}"}, status=500)
        restarting = True
        response = web.Response(status=204)
        try:
            await response.prepare(request)
            await response.write_eof()
        finally:
            asyncio.get_running_loop().call_soon(restart)
        return response

    def layout_msg():
        can_ids = {}
        if sim is not None and sim.can.db is not None:
            can_ids = {f"0x{m.frame_id:X}": m.name for m in sim.can.db.messages}
        return {"type": "layout", "table": layout.TABLE, "devices": layout.DEVICES, "cables": layout.CABLES,
                "boards": config.BOARDS, "can_ids": can_ids}

    async def ws_handler(request):
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=4 * 1024 * 1024)
        await ws.prepare(request)
        clients.add(ws)
        await ws.send_json(layout_msg())
        # replay recent logs so a new page has context
        if sim is None:
            await ws.send_json({"type": "startup_error"})
        else:
            for entry in list(sim.logs)[-200:]:
                await ws.send_json({"type": "log", "source": entry["source"], "text": entry["text"]})
        try:
            async for msg in ws:
                if sim is not None and msg.type == WSMsgType.TEXT:
                    try:
                        sim.commands.put(json.loads(msg.data))
                    except json.JSONDecodeError:
                        pass
        finally:
            clients.discard(ws)
        return ws

    async def broadcaster():
        log_seen = len(sim.logs)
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

    async def broadcast_updates(app):
        task = asyncio.create_task(broadcaster())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    async def on_shutdown(app):
        await asyncio.gather(*(ws.close() for ws in list(clients)))

    app.router.add_get("/", index)
    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/paths", paths_handler)
    app.router.add_post("/paths", paths_handler)
    app.router.add_static("/", WEB, show_index=False)
    if sim is not None:
        app.cleanup_ctx.append(broadcast_updates)
    app.on_shutdown.append(on_shutdown)
    return app


def main():
    ap = argparse.ArgumentParser(description="Cascadia electrical system emulator")
    ap.add_argument("--port", type=int, default=8642)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING)
    launch_env = dict(os.environ)
    restart_requested = False

    def restart():
        nonlocal restart_requested
        restart_requested = True
        raise web.GracefulExit()

    print("Starting Renode and loading 7 boards (takes ~20 s)...", flush=True)
    sim, startup_error = None, None
    try:
        sim = Simulation()
        sim.start()
    except Exception as exc:
        logging.exception("Emulator startup failed")
        sim, startup_error = None, str(exc)
    print(f"Emulator interface: http://{args.host}:{args.port}", flush=True)
    web.run_app(make_app(sim, startup_error, restart), host=args.host, port=args.port, print=None)
    if sim is not None:
        sim.stop()
    if restart_requested:
        # Renode sets PYRENODE_PATH when it loads. Preserve the original launch environment
        # so the next process can derive it from the newly selected firmware checkout.
        os.execve(sys.executable, [sys.executable, "-m", "emulator.server", *sys.argv[1:]], launch_env)


if __name__ == "__main__":
    main()
