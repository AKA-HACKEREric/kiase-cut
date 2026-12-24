#!/bin/sh
# Build kiaselive.so (Linux; gcc or clang).
#   build.sh [OBS_INCLUDE [OUT]]
# OBS_INCLUDE: the folder of OBS Studio's headers (obs-module.h, obs-frontend-api.h) of the version installed. Left out, it is looked
# for: the system's (the obs-studio package), then Flatpak's OBS, which brings its own. OUT: the folder it is made in (out/kiaselive).
# (OBS's headers use simde's, looked for beside them: Flatpak's OBS has them there, a system's OBS needs the simde package.)
# Nothing is linked against: OBS has libobs loaded when it loads the plugin.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
home=$(cd "$here/../.." && pwd)
inc=${1:-}
out=${2:-$home/out/kiaselive}
if [ -z "$inc" ]; then
    for d in /usr/include/obs /usr/local/include/obs \
             /var/lib/flatpak/app/com.obsproject.Studio/current/active/files/include/obs \
             "$HOME/.local/share/flatpak/app/com.obsproject.Studio/current/active/files/include/obs"; do
        if [ -f "$d/obs-module.h" ]; then inc=$d; break; fi
    done
fi
if [ -z "$inc" ] || [ ! -f "$inc/obs-module.h" ]; then
    echo "OBS Studio's headers are needed: build.sh OBS_INCLUDE (the folder with obs-module.h)" >&2
    exit 1
fi
mkdir -p "$out"
${CC:-cc} -std=gnu11 -O2 -Wall -Wextra -Wno-unused-parameter -Wno-missing-field-initializers -fPIC -fvisibility=hidden -shared \
    -I "$inc" -I "$(dirname "$inc")" -o "$out/kiaselive.so" "$here/kiaselive.c" "$here/feeds.c" -lpthread
echo "$out/kiaselive.so (with $inc)"
