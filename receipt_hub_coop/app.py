"""Run Coop sync behind Home Assistant Supervisor ingress."""

from __future__ import annotations

import asyncio
import grp
import json
import os
import re
import sys
from pathlib import Path

import aiohttp
from aiohttp import web
from coop_sync import SyncError, ha_request, run_session
from playwright.async_api import Error as BrowserError

SOCKET = Path("/run/receipt-hub-import/core.sock")
OPTIONS = Path("/data/options.json")
ARCHIVE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
SUPERVISOR_IMPORT = "http://supervisor/core/api/receipt_hub/coop/"
PROFILE = Path("/data/browser")
TIMEOUT = aiohttp.ClientTimeout(total=60)


def account_name() -> str:
    account = json.loads(OPTIONS.read_text(encoding="utf-8"))["account"]
    if not isinstance(account, str) or not ARCHIVE.fullmatch(account):
        raise ValueError("Invalid Receipt Hub archive name.")
    return account


async def bridge(account: str, token: str, group: int) -> None:
    url = f"{SUPERVISOR_IMPORT}{account}"

    async with aiohttp.ClientSession(
        headers={"Authorization": f"Bearer {token}"}, timeout=TIMEOUT
    ) as client:

        async def import_receipts(request: web.Request) -> web.Response:
            payload = await request.read() if request.method == "POST" else None
            try:
                async with client.request(
                    request.method,
                    url,
                    data=payload,
                    headers={"Content-Type": "application/json"},
                    allow_redirects=False,
                ) as result:
                    if result.status != 200:
                        return web.Response(status=result.status)
                    return web.Response(body=await result.read(), content_type="application/json")
            except (aiohttp.ClientError, TimeoutError):
                return web.Response(status=502)

        app = web.Application(client_max_size=1024**2)
        app.router.add_get("/import", import_receipts, allow_head=False)
        app.router.add_post("/import", import_receipts)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        await web.UnixSite(runner, str(SOCKET)).start()
        await asyncio.to_thread(os.chown, SOCKET, 0, group)
        await asyncio.to_thread(SOCKET.chmod, 0o660)
        try:
            await asyncio.Event().wait()
        finally:
            await runner.cleanup()


def login_trace() -> bool:
    return json.loads(OPTIONS.read_text(encoding="utf-8")).get("login_trace") is True


async def sync_receipts(account: str, trace: bool = False) -> None:
    url = "http://localhost/import"
    async with aiohttp.ClientSession(
        connector=aiohttp.UnixConnector(path=str(SOCKET)), timeout=TIMEOUT
    ) as client:
        while True:
            try:
                await ha_request(client, "GET", url)
                break
            except SyncError as err:
                print(f"{err} Check that the Coop archive is loaded in Receipt Hub.", flush=True)
                await asyncio.sleep(30)
        await run_session(
            PROFILE / account, client, url, watch=True, chromium_sandbox=True, login_trace=trace
        )


def main() -> None:
    try:
        command = sys.argv[1]
        if command == "account":
            print(account_name())
        elif command == "trace":
            print("1" if login_trace() else "0")
        elif command == "bridge":
            group = grp.getgrnam("coop-browser").gr_gid
            SOCKET.parent.mkdir(exist_ok=True)
            # run.sh sætter umask 077, som ellers fjerner gruppens adgang til mappen,
            # så browser-processen ikke kan nå soklen ("Could not reach ...").
            SOCKET.parent.chmod(0o750)
            os.chown(SOCKET.parent, 0, group)
            SOCKET.unlink(missing_ok=True)
            asyncio.run(bridge(sys.argv[2], os.environ["SUPERVISOR_TOKEN"], group))
        elif command == "sync":
            asyncio.run(sync_receipts(sys.argv[2], sys.argv[3:4] == ["1"]))
        else:
            raise ValueError("Unknown app command.")
    except (KeyError, OSError, ValueError, IndexError):
        sys.exit("Check the Coop archive name and Home Assistant app configuration.")
    except BrowserError:
        sys.exit("The Coop browser closed or could not start with its sandbox enabled.")


if __name__ == "__main__":
    main()
