"""Sync Coop receipts via an interactive, locally stored browser session."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
from collections.abc import AsyncIterator
from getpass import getpass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import aiohttp
from lxml import html
from playwright.async_api import APIRequestContext, Page, async_playwright
from playwright.async_api import Error as BrowserError

COOP_ORIGIN = "https://medlem.coop.dk"
RECEIPT_PAGE = f"{COOP_ORIGIN}/din-profil/konto-kvitteringer/kvitteringer/"
API = f"{COOP_ORIGIN}/umbraco/api/receiptsapi"
LOGOUT_LINK = 'a[href*="RedirectToLogout"]'


class SyncError(Exception):
    """A safe message for the terminal."""


class LoginRequired(SyncError):
    """Coop requires another interactive sign-in."""


async def coop_request(
    client: APIRequestContext, endpoint: str, params: dict[str, str | int]
) -> str:
    try:
        response = await client.get(
            f"{API}/{endpoint}",
            params=params,
            headers={"Referer": RECEIPT_PAGE, "X-Requested-With": "XMLHttpRequest"},
            max_redirects=0,
            timeout=30000,
        )
        try:
            if response.status in (301, 302, 303, 307, 308, 401, 403):
                raise LoginRequired("Coop requires MitID sign-in.")
            if not response.ok:
                raise SyncError(f"Coop request failed (HTTP {response.status}).")
            return await response.text()
        finally:
            await response.dispose()
    except BrowserError:
        raise SyncError("Could not complete the Coop browser request.") from None


def normalize(row: dict[str, Any]) -> dict[str, Any]:
    amount = row["totalAmount"]
    return {
        "id": row["receiptId"],
        "postingDate": row["localPurchaseTimestamp"],
        "storeName": row["storeName"],
        "salesTotal": amount["value"],
        "transactionCurrency": amount["currency"],
    }


def parse_receipt(fragment: str) -> str:
    if not fragment.strip():
        raise SyncError("Coop returned an empty receipt.")
    root = html.fromstring(fragment)
    for node in root.xpath("//script|//style"):
        node.drop_tree()
    tables = root.xpath("//table[contains(@style, 'pre-wrap')]")
    if len(tables) != 1:
        raise SyncError("Coop returned an unrecognized receipt layout.")
    lines = []
    for row in tables[0].xpath(".//tr"):
        cells = []
        for cell in row.xpath("./td|./th"):
            for line_break in cell.xpath(".//br"):
                line_break.tail = "\n" + (line_break.tail or "")
            cells.append(cell.text_content().strip())
        lines.append("  ".join(cells))
    text = "\n".join(lines).strip()
    if not text:
        raise SyncError("Coop returned a receipt without text.")
    return text


async def receipt_pages(client: APIRequestContext) -> AsyncIterator[list[dict[str, Any]]]:
    params: dict[str, str | int] = {"limit": 25}
    seen_cursors: set[str] = set()
    while True:
        raw = await coop_request(client, "get", params)
        try:
            payload = json.loads(raw)
            rows = payload["receipts"]
            cursor = payload.get("nextCursor")
            if not isinstance(rows, list) or len(rows) > 25:
                raise ValueError
            page = [normalize(row) for row in rows]
        except (ValueError, KeyError, TypeError):
            raise SyncError("Coop returned an unrecognized receipt list.") from None
        yield page
        if cursor is None or cursor == "":
            break
        if not isinstance(cursor, str) or cursor in seen_cursors:
            raise SyncError("Coop returned an invalid or repeated page cursor.")
        seen_cursors.add(cursor)
        params["cursor"] = cursor


async def ha_request(
    client: aiohttp.ClientSession, method: str, url: str, payload: dict | None = None
) -> dict:
    try:
        async with client.request(method, url, json=payload, allow_redirects=False) as response:
            if response.status != 200:
                raise SyncError(f"Receipt Hub returned HTTP {response.status}.")
            return await response.json()
    except (aiohttp.ClientError, ValueError, TimeoutError):
        raise SyncError("Could not reach the Receipt Hub endpoint.") from None


async def sync(client: APIRequestContext, ha: aiohttp.ClientSession, url: str) -> int:
    known = set((await ha_request(ha, "GET", url))["ids"])
    imported = 0
    async for page in receipt_pages(client):
        pending = []
        for receipt in page:
            receipt_id = receipt["id"]
            if receipt_id in known:
                continue
            fragment = await coop_request(client, "getdetails", {"id": receipt_id})
            receipt["receiptText"] = parse_receipt(fragment)
            pending.append(receipt)
            known.add(receipt_id)
            await asyncio.sleep(1)
        if pending:
            result = await ha_request(ha, "POST", url, {"receipts": pending})
            imported += result["imported"]
    if not imported:
        await ha_request(ha, "POST", url, {"receipts": []})
    return imported


async def open_coop(page: Page) -> None:
    await page.goto(RECEIPT_PAGE, wait_until="domcontentloaded")
    cookie_button = page.get_by_role("button", name="Tillad kun nødvendige", exact=True)
    if await cookie_button.is_visible():
        await cookie_button.click()


async def sign_in(page: Page, ha: aiohttp.ClientSession, url: str) -> None:
    await ha_request(ha, "POST", url, {"login_required": True})
    print("Log in to Coop with MitID in the browser window.", flush=True)
    await open_coop(page)
    await page.locator(LOGOUT_LINK).first.wait_for(state="attached", timeout=0)
    await open_coop(page)


async def run_session(
    profile: Path,
    ha: aiohttp.ClientSession,
    url: str,
    *,
    watch: bool,
    chromium_sandbox: bool = False,
) -> None:
    await asyncio.to_thread(profile.mkdir, parents=True, exist_ok=True, mode=0o700)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch_persistent_context(
            profile,
            headless=False,
            no_viewport=True,
            chromium_sandbox=chromium_sandbox,
            args=["--start-maximized"],
        )
        try:
            page = browser.pages[0] if browser.pages else await browser.new_page()
            await open_coop(page)
            while True:
                try:
                    if await page.locator(LOGOUT_LINK).count() == 0:
                        await sign_in(page, ha, url)
                    try:
                        count = await sync(browser.request, ha, url)
                    except LoginRequired:
                        await sign_in(page, ha, url)
                        count = await sync(browser.request, ha, url)
                    print(f"Imported {count} new Coop receipts.", flush=True)
                    await asyncio.sleep(6 * 60 * 60 if watch else 0)
                except SyncError as err:
                    if not watch:
                        raise
                    print(err, flush=True)
                    await asyncio.sleep(15 * 60)
                if not watch:
                    return
        finally:
            await browser.close()


async def run(args: argparse.Namespace, token: str) -> None:
    profile = Path.home() / ".receipt-hub" / "coop" / args.account
    url = f"{args.ha_url.rstrip('/')}/api/receipt_hub/coop/{args.account}"
    async with aiohttp.ClientSession(
        headers={"Authorization": f"Bearer {token}"},
        timeout=aiohttp.ClientTimeout(total=60),
    ) as ha:
        await ha_request(ha, "GET", url)
        await run_session(profile, ha, url, watch=args.watch)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ha_url", help="Home Assistant HTTPS URL")
    parser.add_argument("--account", default="coop", help="Archive name configured in Receipt Hub")
    parser.add_argument("--watch", action="store_true", help="Sync again every 6 hours")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", args.account):
        parser.error("Invalid Receipt Hub archive name.")
    try:
        origin = urlsplit(args.ha_url)
        valid_url = (
            origin.scheme == "https"
            and origin.hostname
            and not origin.username
            and not origin.password
            and not origin.query
            and not origin.fragment
            and origin.path in ("", "/")
        )
    except ValueError:
        valid_url = False
    if not valid_url:
        parser.error("Use your Home Assistant HTTPS base URL.")
    token = os.environ.get("RECEIPT_HUB_HA_TOKEN") or getpass("Home Assistant access token: ")
    if not token:
        parser.error("A Home Assistant access token is required.")
    try:
        asyncio.run(run(args, token))
    except SyncError as err:
        parser.exit(1, f"{err}\n")
    except BrowserError:
        parser.exit(
            1, "The browser closed or failed. Check the Playwright Chromium installation.\n"
        )
    except KeyboardInterrupt:
        parser.exit(130)


if __name__ == "__main__":
    main()
