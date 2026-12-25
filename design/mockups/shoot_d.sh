#!/bin/sh
# Builds the d/ theme variants into a temp folder and screenshots them. Needs python3 and Google Chrome (macOS).
D=$(cd "$(dirname "$0")" && pwd); C="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
T=${TMPDIR:-/tmp}/mock-d; mkdir -p "$T" "$D/shots/d"
shot() { # name file width height out
  if [ "$3" -lt 500 ]; then
    printf '<!doctype html><body style="margin:0;background:#777"><iframe src="file://%s" width="%s" height="%s" style="border:0;display:block"></iframe>' "$2" "$3" "$4" > "$T/f.html"
    "$C" --headless --disable-gpu --hide-scrollbars --window-size=500,$4 --screenshot="$5" "file://$T/f.html" >/dev/null 2>&1
  else
    "$C" --headless --disable-gpu --hide-scrollbars --window-size=$3,$4 --screenshot="$5" "file://$2" >/dev/null 2>&1
  fi
}
THEMES="concierge command studio midnight clear atelier grove signal"
for th in $THEMES; do for md in light dark; do
  v=$th-$md; mkdir -p "$T/$v"; python3 "$D/d/build.py" "$T/$v" "$th" "$md" "$D/d/style.css"
done; done
for p in chat-empty chat-running chat-details chat-waiting approval-step1 approval-step2 sidebar-open sidebar-closed menu-open devices status history logs signout error signin; do
  shot x "$T/concierge-light/$p.html" 1280 900 "$D/shots/d/$p-concierge-light-1280.png"
  shot x "$T/concierge-light/$p.html" 390 844 "$D/shots/d/$p-concierge-light-390.png"
done
for th in $THEMES; do
  for md in light dark; do v=$th-$md; [ "$v" = concierge-light ] && continue
    for p in chat-running approval-step1; do
      shot x "$T/$v/$p.html" 1280 900 "$D/shots/d/$p-$v-1280.png"
      shot x "$T/$v/$p.html" 390 844 "$D/shots/d/$p-$v-390.png"
    done
  done
  [ "$th" = concierge ] && continue
  shot x "$T/$th-light/chat-empty.html" 1280 900 "$D/shots/d/chat-empty-$th-light-1280.png"
  shot x "$T/$th-light/chat-empty.html" 390 844 "$D/shots/d/chat-empty-$th-light-390.png"
done
