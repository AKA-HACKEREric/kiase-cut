#!/bin/bash
# x.sh [file|-]: run python (from the file, or stdin) inside the running app on its UI thread; print what it printed
S="${KC_SERIAL:-43970cae}"; A=io.github.kiasenolo.kiasecut
adb -s $S shell "run-as $A sh -c 'rm -f files/app/cmd_out.txt; cat > files/app/cmd.tmp; mv files/app/cmd.tmp files/app/cmd.py'" < "${1:-/dev/stdin}"
for i in $(seq 1 ${XWAIT:-60}); do
  sleep 0.5
  out=$(adb -s $S shell "run-as $A sh -c 'cat files/app/cmd_out.txt 2>/dev/null'")
  case "$out" in *CMDDONE*) echo "$out" | grep -v CMDDONE | cut -c1-${XCOLS:-400}; exit 0;; esac
done
echo "NO ANSWER (app busy in a dialog, hung or dead)"; [ -n "$(adb -s $S shell pidof $A)" ] && echo ALIVE || echo DEAD
