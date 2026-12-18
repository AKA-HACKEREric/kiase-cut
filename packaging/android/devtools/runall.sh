#!/bin/bash
# keep restarting the on-device test run until every module is done (a module that crashed or hung keeps its BEGIN without an END)
S="${KC_SERIAL:-43970cae}"; A=io.github.kiasenolo.kiasecut; SP="${KC_SHOTS:-/tmp/kiasecut-tablet}"
for round in $(seq 1 80); do
  adb -s $S logcat -c
  adb -s $S shell am force-stop $A
  adb -s $S shell am start -n $A/org.kivy.android.PythonActivity >/dev/null
  last=""; same=0
  while true; do
    sleep 10
    cur=$(adb -s $S shell "run-as $A sh -c 'grep -c ^ files/app/selftest_out.txt; tail -1 files/app/selftest_out.txt'" | tr '\n' ' ')
    echo "$cur" | grep -q ALLDONE && { echo "round $round: done"; exit 0; }
    if [ -z "$(adb -s $S shell pidof $A)" ]; then
       echo "round $round: died at: $cur"; adb -s $S logcat -d | grep -E "F libc|F default|F DEBUG.*(Abort message|signal)" | head -4 | cut -c1-300; break; fi
    if [ "$cur" = "$last" ]; then same=$((same+1)); else same=0; last="$cur"; fi
    if [ $same -ge 18 ]; then echo "round $round: hung at: $cur"; adb -s $S shell "run-as $A sh -c 'tail -25 files/app/selftest_frames.txt'" | cut -c1-200; break; fi
  done
done
