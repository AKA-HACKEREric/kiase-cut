#!/bin/sh
# Put KiaseLive into OBS (close OBS first):  install-to-obs.sh            remove it again:  install-to-obs.sh remove
# It goes to the user's folder for added plugins, not into OBS's own: of Flatpak's OBS and of the system's, whichever are there.
# KIASELIVE_TO: another folder instead (.../plugins/kiaselive). build.sh makes the plugin, in out/kiaselive.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
home=$(cd "$here/../.." && pwd)
so=$home/out/kiaselive/kiaselive.so

targets() {
    if [ -n "${KIASELIVE_TO:-}" ]; then
        echo "$KIASELIVE_TO"
        return
    fi
    flatpak=$HOME/.var/app/com.obsproject.Studio/config/obs-studio
    system=${XDG_CONFIG_HOME:-$HOME/.config}/obs-studio
    if [ -d "$flatpak" ]; then echo "$flatpak/plugins/kiaselive"; fi
    if [ -d "$system" ] || command -v obs >/dev/null 2>&1; then echo "$system/plugins/kiaselive"; fi
}

# put FROM TO: whole or not at all
put() {
    cp "$1" "$2.new"
    mv -f "$2.new" "$2"
}

found=$(targets)
if [ -z "$found" ]; then
    echo "OBS was not found: start it once first, or say where with KIASELIVE_TO" >&2
    exit 1
fi

if [ "${1:-}" = remove ]; then
    echo "$found" | while IFS= read -r to; do
        if [ ! -f "$to/bin/64bit/kiaselive.so" ]; then echo "KiaseLive is not there: $to"; continue; fi
        rm -f "$to/bin/64bit/kiaselive.so" "$to/data/home.txt" "$to/data/locale/en-US.ini" "$to/data/locale/zh-TW.ini"
        for d in data/locale data bin/64bit bin .; do rmdir "$to/$d" 2>/dev/null || true; done
        echo "KiaseLive is removed from OBS: $to"
    done
    exit 0
fi

if [ ! -f "$so" ]; then echo "Not built yet: $so (kiaselive/plugin/build.sh)" >&2; exit 1; fi
if [ ! -x "$home/.venv/bin/python" ]; then echo "Start KiaseCut once first: start_kiasecut.sh" >&2; exit 1; fi
echo "$found" | while IFS= read -r to; do
    mkdir -p "$to/bin/64bit" "$to/data/locale"
    put "$so" "$to/bin/64bit/kiaselive.so"
    for f in "$here"/locale/*.ini; do put "$f" "$to/data/locale/$(basename "$f")"; done
    printf '%s' "$home" > "$to/data/home.txt.new"
    mv -f "$to/data/home.txt.new" "$to/data/home.txt"
    echo "KiaseLive is in OBS now: $to"
done
