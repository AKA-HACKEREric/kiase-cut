#!/bin/bash
# t.sh <command...>: drive the tablet in half-size screenshot coordinates (1600 x 1068)
#   tap X Y | hold X Y [ms] | drag X1 Y1 X2 Y2 [ms] | text STR | key CODE | wait S | shot NAME | log | start | stop
S="${KC_SERIAL:-43970cae}"; A=io.github.kiasenolo.kiasecut; SP="${KC_SHOTS:-/tmp/kiasecut-tablet}"
while [ $# -gt 0 ]; do
  c=$1; shift
  case $c in
    tap) adb -s $S shell input tap $(($1*2)) $(($2*2)); shift 2; sleep 0.8;;
    dtap) adb -s $S shell "input tap $(($1*2)) $(($2*2)); input tap $(($1*2)) $(($2*2))"; shift 2; sleep 0.8;;
    hold) adb -s $S shell input swipe $(($1*2)) $(($2*2)) $(($1*2)) $(($2*2)) ${3:-900}; shift 3; sleep 0.8;;
    drag) adb -s $S shell input swipe $(($1*2)) $(($2*2)) $(($3*2)) $(($4*2)) ${5:-900}; shift 5; sleep 0.8;;
    text) adb -s $S shell input text "$1"; shift; sleep 0.5;;
    key) adb -s $S shell input keyevent $1; shift; sleep 0.5;;
    wait) sleep $1; shift;;
    shot) adb -s $S exec-out screencap -p > $SP/shots/$1-full.png; magick $SP/shots/$1-full.png -resize 50% $SP/shots/$1.png; rm $SP/shots/$1-full.png; shift;;
    start) adb -s $S logcat -c; adb -s $S shell am start -n $A/org.kivy.android.PythonActivity >/dev/null; sleep 14;;
    stop) adb -s $S shell am force-stop $A;;
    menu) xy=$(echo "menu_at('$1')" | "$(dirname "$0")/x.sh" | grep AT | cut -d' ' -f2,3); shift; [ -n "$xy" ] && adb -s $S shell input tap $(( $(echo $xy | cut -d' ' -f1)*2 )) $(( $(echo $xy | cut -d' ' -f2)*2 )) || echo "NO MENU ITEM"; sleep 0.8;;
    alive) [ -n "$(adb -s $S shell pidof $A)" ] && echo ALIVE || echo "DEAD"; adb -s $S shell dumpsys window | grep -o "mCurrentFocus=.*" | cut -c1-120;;
    log) adb -s $S logcat -d -s python:I | sed 's/^.*python  : //' | grep -v "menudbg" | tail -${LOGN:-25} | cut -c1-300; adb -s $S logcat -d | grep -E "F libc|AndroidRuntime: FATAL|has died" | tail -3 | cut -c1-200;;
  esac
done
