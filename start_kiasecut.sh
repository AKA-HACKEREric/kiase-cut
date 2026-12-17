#!/usr/bin/env bash
# Start KiaseCut on Linux. The first run installs the Python packages into .venv beside
# this file (system Pythons refuse a plain pip install). Arguments go on to the program:
#   ./start_kiasecut.sh [project.kiasecut.json | draft_content.dec.json]
# KiaseDesign is started by start_kiasedesign.sh, which runs this file with KIASE_START=kiasedesign.
cd "$(dirname "$(readlink -f "$0")")" || exit 1

# KiaseCut runs on Python 3.13 in .venv beside this file. An existing .venv that already has everything is used as it is;
# otherwise .venv is made from an installed python3.13, or - asked first - from a private copy fetched with uv into .python/
# (nothing on the system changes, no sudo).
PYVER=3.13
UV_VER=0.13.14
PKGS="PySide6 numpy Pillow moderngl pyclipper"
VPY=.venv/bin/python

if ! { [ -x "$VPY" ] && "$VPY" -c "import PySide6, numpy, PIL, moderngl, pyclipper" 2>/dev/null; }; then
    if [ -x "$VPY" ]; then                     # an existing .venv (any version): try to complete it first, never thrown away unasked
        echo "Installing the missing Python packages..."
        if ! "$VPY" -m pip install $PKGS; then
            if "$VPY" -c 'import sys; sys.exit(sys.version_info[:2] == (3, 13))' 2>/dev/null; then
                printf 'The packages do not install on this .venv (%s). Make .venv again with Python %s? [Y/n] ' "$("$VPY" -V 2>&1)" "$PYVER"
                read -r ans
                case "$ans" in n|N) exit 1;; *) rm -rf .venv;; esac
            else
                exit 1
            fi
        fi
    fi
    if [ ! -x "$VPY" ]; then
        if command -v "python$PYVER" >/dev/null 2>&1; then
            echo "Setting up .venv with python$PYVER (first run only)..."
            if ! "python$PYVER" -m venv .venv; then
                echo "Could not make a virtual environment. Install venv, e.g.: sudo apt install python$PYVER-venv"
                rm -rf .venv
                exit 1
            fi
        else
            echo "KiaseCut needs Python $PYVER, and it is not installed."
            echo "It can get its own copy into this folder (.python/, about 30 MB download): nothing else changes, no sudo."
            printf 'Download Python %s for KiaseCut now? [Y/n] ' "$PYVER"
            read -r ans
            case "$ans" in n|N) echo "Install Python $PYVER yourself, then run this again."; exit 1;; esac
            UV=$(command -v uv)
            if [ -z "$UV" ]; then
                UV="$PWD/.tools/uv/uv"
                if [ ! -x "$UV" ]; then
                    case "$(uname -m)" in
                        x86_64) ARCH=x86_64; SHA=7102a7a85acbd33cd847451ead0b1e955ce28029e17ddb6bcc2bbc35f8fa2595;;
                        aarch64|arm64) ARCH=aarch64; SHA=491d65a789c851fd4c05d7bcd053086bcfd0c949f4bacf80dff267da2d2b16bc;;
                        *) echo "No uv download for $(uname -m): install Python $PYVER yourself."; exit 1;;
                    esac
                    echo "Getting uv $UV_VER (the tool that downloads Python)..."
                    tmp=$(mktemp) || exit 1
                    url="https://github.com/astral-sh/uv/releases/download/$UV_VER/uv-$ARCH-unknown-linux-gnu.tar.gz"
                    if ! curl -fsSL -o "$tmp" "$url" 2>/dev/null && ! wget -qO "$tmp" "$url"; then
                        echo "Downloading uv failed. Check the internet connection."; rm -f "$tmp"; exit 1
                    fi
                    if [ "$(sha256sum "$tmp" | cut -d' ' -f1)" != "$SHA" ]; then
                        echo "The uv download does not match its checksum: not used."; rm -f "$tmp"; exit 1
                    fi
                    mkdir -p .tools/uv && tar -xzf "$tmp" -C .tools/uv --strip-components=1 && rm -f "$tmp"
                fi
            fi
            export UV_PYTHON_INSTALL_DIR="$PWD/.python"
            "$UV" python install "$PYVER" || { echo "Downloading Python $PYVER failed."; exit 1; }
            "$UV" venv --seed --python "$PYVER" .venv || { echo "Making .venv failed."; exit 1; }
        fi
        echo "Installing the Python packages (first run only)..."
        "$VPY" -m pip install --upgrade pip
        "$VPY" -m pip install $PKGS || exit 1
    fi
fi

# AI 去背 runs its networks with onnxruntime (1.25 or newer: DeformConv): fetched when it is missing or older (not needed to start,
# so a failed install does not stop anything)
if ! "$VPY" -c "import onnxruntime as o, sys; sys.exit(tuple(map(int, o.__version__.split('.')[:2])) < (1, 25))" 2>/dev/null; then
    echo "Installing onnxruntime (for AI 去背)..."
    "$VPY" -m pip install -q -U --retries 1 --timeout 15 "onnxruntime>=1.25" || echo "Warning: onnxruntime did not install; AI 去背 will not work"
fi
# RAW photos are developed with rawpy (LibRaw): fetched when it is missing (not needed to start)
if ! "$VPY" -c "import rawpy" 2>/dev/null; then
    echo "Installing rawpy (for RAW photos)..."
    "$VPY" -m pip install -q --retries 1 --timeout 15 rawpy || echo "Warning: rawpy did not install; RAW photos cannot be imported"
fi

# ffmpeg and MLT 7 are needed for export and video previews: install what is missing (asks first)
need=""
command -v ffmpeg >/dev/null 2>&1 || need="$need ffmpeg"
if [ -z "$KIASECUT_MLT" ] && ! ldconfig -p 2>/dev/null | grep -q "libmlt-7"; then need="$need mlt"; fi
if [ -n "$need" ]; then
    echo "Missing:$need"
    SUDO=""; [ "$(id -u)" -ne 0 ] && command -v sudo >/dev/null 2>&1 && SUDO="sudo"
    if command -v apt-get >/dev/null 2>&1; then
        INST="$SUDO apt-get install -y"; PKG_FFMPEG="ffmpeg"; PKG_MLT="melt"
    elif command -v pacman >/dev/null 2>&1; then
        INST="$SUDO pacman -S --needed --noconfirm"; PKG_FFMPEG="ffmpeg"; PKG_MLT="mlt"
    elif command -v dnf >/dev/null 2>&1; then
        INST="$SUDO dnf install -y"; PKG_FFMPEG="ffmpeg-free"; PKG_MLT="mlt"
    elif command -v zypper >/dev/null 2>&1; then
        INST="$SUDO zypper install -y"; PKG_FFMPEG="ffmpeg"; PKG_MLT="libmlt-7"
    else
        INST=""
    fi
    pkgs=""
    case "$need" in *ffmpeg*) pkgs="$pkgs $PKG_FFMPEG";; esac
    case "$need" in *mlt*) pkgs="$pkgs $PKG_MLT";; esac
    if [ -n "$INST" ]; then
        printf 'Install%s now? [Y/n] ' "$pkgs"
        read -r ans
        case "$ans" in
            n|N) echo "Skipped: export and video previews will not work without them." ;;
            *) $INST $pkgs || echo "Warning: install failed; export and video previews need ffmpeg and MLT 7 (or set KIASECUT_MLT)" ;;
        esac
    else
        echo "Warning: please install$need yourself (or set KIASECUT_MLT)"
    fi
fi

# Wayland taskbars show the icon of the desktop entry named like the program (kiasecut, kiasedesign),
# not the window's own: (re)write both to point at this folder, which may have moved. They are also the
# programs' entries in the applications menu.
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
entry() {      # entry <file name> <the entry's text>
    if [ "$(cat "$APPS/$1" 2>/dev/null)" != "$2" ]; then
        mkdir -p "$APPS" && printf '%s\n' "$2" > "$APPS/$1"
    fi
}
entry kiasecut.desktop "[Desktop Entry]
Type=Application
Name=KiaseCut
Comment=Video editor
Exec=\"$PWD/start_kiasecut.sh\" %f
Icon=$PWD/icon/app-icon/kiase-cut/app-Icon.svg
Terminal=false
Categories=AudioVideo;Video;AudioVideoEditing;
StartupWMClass=kiasecut"
[ -f start_kiasedesign.sh ] && entry kiasedesign.desktop "[Desktop Entry]
Type=Application
Name=KiaseDesign
Comment=Vector design
Exec=\"$PWD/start_kiasedesign.sh\" %f
Icon=$PWD/icon/app-icon/kiase-design/app-Icon.svg
Terminal=false
Categories=Graphics;VectorGraphics;2DGraphics;
StartupWMClass=kiasedesign"

# development: an icon exported into icon/ (Lunacy) is copied to where the program reads it (tools/sync_icons.py)
[ -f tools/sync_icons.py ] && .venv/bin/python tools/sync_icons.py

# KIASE_START: the program to start (start_kiasedesign.sh sets it: kiasedesign); everything above is the same for both
exec .venv/bin/python -m "${KIASE_START:-kiasecut}" "$@"
