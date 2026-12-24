#!/bin/sh
# Build KiaseLive and put it into OBS, in one go:    ./install_kiaselive.sh
# Take it out of OBS again:                          ./install_kiaselive.sh remove
# OBS's headers are looked for by kiaselive/plugin/build.sh (OBS_INCLUDE: another folder of them). KIASELIVE_TO: see install-to-obs.sh.
set -eu
plugin=$(cd "$(dirname "$0")" && pwd)/kiaselive/plugin

if [ -z "${KIASELIVE_TO:-}" ] && command -v pgrep >/dev/null 2>&1 && pgrep -x obs >/dev/null; then
    echo "OBS is open. Close it, then run this again." >&2
    exit 1
fi
if [ "${1:-}" = remove ]; then
    exec sh "$plugin/install-to-obs.sh" remove
fi
sh "$plugin/build.sh" ${OBS_INCLUDE:+"$OBS_INCLUDE"}
sh "$plugin/install-to-obs.sh"
echo "Now open OBS and add the KiaseLive source."
