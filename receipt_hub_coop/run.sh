#!/bin/bash
set -euo pipefail
umask 077

# The import bridge holds the Supervisor token. No other service inherits it.
account=$(python app.py account)
trace=$(python app.py trace)
python app.py bridge "$account" &
bridge=$!
unset SUPERVISOR_TOKEN HASSIO_TOKEN

install -d -m 0700 -o coop-browser -g coop-browser /run/receipt-hub-display
install -d -m 1777 -o root -g root /tmp/.X11-unix
install -d -m 0700 -o coop-browser -g coop-browser /data/browser

export DISPLAY=:99
export XAUTHORITY=/run/receipt-hub-display/Xauthority
install -m 0600 -o coop-browser -g coop-browser /dev/null "$XAUTHORITY"
as_browser() {
    setpriv --reuid=coop-browser --regid=coop-browser --init-groups \
        env HOME=/home/coop-browser USER=coop-browser LOGNAME=coop-browser "$@"
}
as_browser xauth add "$DISPLAY" . "$(mcookie)"
as_browser Xvfb "$DISPLAY" -auth "$XAUTHORITY" -screen 0 1280x900x24 -nolisten tcp &
display=$!
for (( attempt=0; attempt<50; attempt++ )); do
    if as_browser xdpyinfo >/dev/null 2>&1; then
        break
    fi
    sleep 0.2
done
as_browser xdpyinfo >/dev/null
as_browser openbox &
windows=$!
as_browser x11vnc -display "$DISPLAY" -auth "$XAUTHORITY" \
    -localhost -listen 127.0.0.1 -no6 -rfbport 5900 -forever -nopw -noclipboard -quiet &
vnc=$!
as_browser websockify 127.0.0.1:6080 127.0.0.1:5900 &
websocket=$!
nginx -g 'daemon off;' &
ingress=$!
as_browser python app.py sync "$account" "$trace" &
worker=$!
trap 'kill -TERM "$worker" "$ingress" "$websocket" "$vnc" "$windows" "$display" "$bridge" 2>/dev/null || true; wait || true' EXIT
trap 'exit 0' TERM INT
wait -n "$worker" "$ingress" "$websocket" "$vnc" "$windows" "$display" "$bridge" || true
echo "A Receipt Hub Coop process stopped. Check the app log." >&2
exit 1
