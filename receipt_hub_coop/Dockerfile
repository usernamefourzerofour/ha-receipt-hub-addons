FROM python:3.13-slim-trixie

ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        nginx-light novnc openbox util-linux websockify x11-utils x11vnc xauth xvfb \
    && pip install --no-cache-dir "playwright==1.64.1" "aiohttp>=3.12,<4" "lxml>=6,<7" \
    && playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/* /etc/nginx/sites-enabled/default \
    && useradd --system --user-group --create-home coop-browser

WORKDIR /opt/receipt-hub
COPY coop_sync.py app.py run.sh ./
COPY novnc.json /usr/share/novnc/defaults.json
COPY ingress.conf /etc/nginx/conf.d/receipt-hub.conf

ENTRYPOINT ["/bin/bash", "/opt/receipt-hub/run.sh"]
