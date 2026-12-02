# Receipt Hub Coop

This experimental Home Assistant app runs on 64-bit Home Assistant OS
(`amd64` or `aarch64`) with an up-to-date Supervisor. It requires
Receipt Hub 1.0.0b6 or later with a loaded Coop archive.

## Install as a local app

1. Download the repository from GitHub using your own access. Copy
   the whole `receipt_hub_coop` folder to the Home Assistant server
   under `/addons/receipt_hub_coop`. For example, use the `addons`
   share if you already have the Samba app configured.
2. Open **Settings → Apps → App store**, then **⋮ → Check for updates**.
   Open **Receipt Hub Coop** under **Local apps** and select **Install**.
3. In **Configuration**, set `account` to the exact name of your existing
   Receipt Hub Coop archive (`coop` by default). Select **Start**.
4. Select **Open Web UI** and complete the Coop sign-in with MitID yourself.
   You can enable **Show in sidebar** to open it later as **Coop login**.
   Enable the app's **Watchdog** to restart it if a process stops.

The app logs the number of receipts imported. The first import may take
several minutes. If the login window stays blank, check the app log and
verify that the archive is loaded under **Settings → Devices & services →
Receipt Hub**. If you closed the browser window inside the panel, restart
the app to open it again. You can close the outer Home Assistant tab
without closing the server browser.

The app uses the Supervisor's internal Home Assistant API. The browser
profile stays in the app's persistent storage and is excluded from app
backups. After restoring the app from a backup, sign in again. The
Receipt Hub integration retains receipts in its own archive.

## Desktop helper

To use the optional desktop client, run the following from this repository
in a Python environment with Playwright, aiohttp and lxml. The desktop
client requires a Home Assistant administrator access token and opens a
local browser for MitID.

~~~bash
python -m pip install playwright aiohttp lxml
python -m playwright install chromium
python tools/coop_sync.py https://your-ha.example --account coop --watch
~~~

## Login trace (for development)

Set `login_trace` to `true` and restart the app to write Coop's sign-in flow
to the app log: page addresses, redirects, sign-in related requests and the
names and expiry of the cookies Coop sets. Codes, tokens, unknown parameter
values and cookie values are never logged. Sign out of Coop in the browser
window and sign in again with MitID to record the whole flow. Turn the option
off again afterwards.
