#!/bin/bash
# push.sh file...: copy changed python files of the worktree into the installed app
S="${KC_SERIAL:-43970cae}"; A=io.github.kiasenolo.kiasecut; cd "$(cd "$(dirname "$0")/../../.." && pwd)"
for f in "$@"; do adb -s $S shell "run-as $A sh -c 'cat > files/app/$f'" < $f; done
