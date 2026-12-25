#!/bin/sh
# Regenerates screenshots into shots/ (needs Google Chrome on macOS).
# Headless Chrome will not go below 500px wide, so 390 shots render the page inside a 390px iframe.
D=$(cd "$(dirname "$0")" && pwd); C="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
T=${TMPDIR:-/tmp}/mock-frame; mkdir -p "$T"
for d in a b c; do for p in home approval task; do
"$C" --headless --disable-gpu --hide-scrollbars --window-size=1280,900 --screenshot="$D/shots/$d-$p-1280.png" "file://$D/$d/$p.html" >/dev/null 2>&1
printf '<!doctype html><body style="margin:0;background:#888"><iframe src="file://%s/%s/%s.html" width="390" height="844" style="border:0;display:block"></iframe>' "$D" "$d" "$p" > "$T/f.html"
"$C" --headless --disable-gpu --hide-scrollbars --window-size=500,844 --screenshot="$D/shots/$d-$p-390.png" "file://$T/f.html" >/dev/null 2>&1
done; done
