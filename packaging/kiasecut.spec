# PyInstaller spec for build_exec.sh / build_exec.bat: two programs, each with its own
# libraries, the second moved into the first's folder by the scripts:
#   kiasecut/kiasecut[.exe]                  the editor (entry.py)
#   kiasecut/engine/kiasecut-engine[.exe]    the render engine (engine_entry.py)
# The engine gets a folder of its own because the launcher puts its folder first in the
# library search path (LD_LIBRARY_PATH on Linux): next to the editor's PySide6 Qt and
# Qt's FFmpeg, MLT's plugins would load those instead of the Qt and FFmpeg they were built
# with. MLT itself is never built in: its plugins must come with it.
import os
import sys

ROOT = os.path.dirname(SPECPATH)
WIN = sys.platform == "win32"
APP_ICON = os.path.join(ROOT, ".cache", "app-icon.ico")


def no_mlt(binaries):
    return [b for b in binaries if not os.path.basename(b[0]).lower().startswith(("libmlt", "mlt"))]


# the sound effects' C library: built here when there is a compiler, else the ready-made one
# (Windows has one committed: tools/build_dsp.py). Its sources are left out, so it is used as it is.
sys.path.insert(0, ROOT)
from kiasecut import commitid, dsp  # noqa: E402

# the icons exported into icon/ are what is built in (what start_kiasecut does before each start: tools/sync_icons.py)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import sync_icons  # noqa: E402
for _changed in sync_icons.sync(ROOT):
    print("icon updated:", os.path.relpath(_changed, ROOT))

# the commit built from, for the start-up picture (commitid.py: a built program has no repository)
commit_stamp = os.path.join(ROOT, ".cache", "commit", commitid.STAMP)
os.makedirs(os.path.dirname(commit_stamp), exist_ok=True)
with open(commit_stamp, "w", encoding="utf-8") as f:
    f.write(commitid.from_repository(ROOT))

dsp_name = "kcdsp" + dsp.SUFFIX
dsp_lib = os.path.join(ROOT, "kiasecut", "dsp", "bin", dsp.platform_tag(), dsp_name)
if dsp.compiler():
    dsp_lib = dsp.compile_to(os.path.join(ROOT, ".cache", "dsp", dsp_name))
elif dsp._read(dsp_lib + ".stamp") != dsp._stamp():
    raise SystemExit("No C compiler, and no up-to-date sound library for " + dsp.platform_tag())

# whisper.cpp's whisper-cli for 自動字幕 (tools/build_whisper.py): without git / cmake / a compiler the build goes on without it,
# and 自動字幕 then looks for one the user put in tools/ or set in KIASECUT_WHISPER
import build_whisper  # noqa: E402
import subprocess  # noqa: E402
whisper_files = []
try:
    whisper_exe = build_whisper.build()
    whisper_files = [(whisper_exe, "whisper")]
    whisper_license = (build_whisper.LICENSE, "LICENSES/third-party")
except (SystemExit, subprocess.CalledProcessError, OSError) as _why:
    print("WARNING: whisper-cli not built in (" + str(_why) + "): 自動字幕 needs one set up by hand")
    whisper_license = None

app = Analysis([os.path.join(SPECPATH, "entry.py")], pathex=[ROOT],
               hiddenimports=["kiasecut.fxthumbs", "kiasecut.prewarm", "kiasecut.wikibuild"],
               datas=[(os.path.join(ROOT, "kiasecut", "filters"), "kiasecut/filters"),
                      (os.path.join(ROOT, "kiasecut", "builtin_transitions"), "kiasecut/builtin_transitions"),     # ([KILO]'s transitions)
                      (os.path.join(ROOT, "kiasecut", "look"), "kiasecut/look"),
                      (os.path.join(ROOT, "kiasecut", "wikishots"), "kiasecut/wikishots"),     # (the help's screenshots)
                      (os.path.join(ROOT, "images"), "images"),
                      (os.path.join(ROOT, "icon", "app-icon"), "icon/app-icon"),     # (the programs' logos: kiasecut/logo.py)
                      (commit_stamp, "kiasecut"),
                      (os.path.join(ROOT, "LICENSE"), "."),
                      (os.path.join(ROOT, "THIRD-PARTY-NOTICES.md"), "."),
                      (os.path.join(ROOT, "LICENSES"), "LICENSES"), *([whisper_license] if whisper_license else [])],
               binaries=[(dsp_lib, "kiasecut/dsp/bin/" + dsp.platform_tag()), *whisper_files],
              excludes=["tkinter", "kiasecut.engine", "kiasedesign"])     # (KiaseDesign does not ship yet: kiasecut/features.py)
app.binaries = no_mlt(app.binaries)
import slim_qt  # noqa: E402  (tools/: the Qt the program never uses - Quick, QML, Pdf, Qt's own FFmpeg... - stays out)
app.binaries = slim_qt.keep_toc(app.binaries)
app.datas = slim_qt.keep_toc(app.datas)
app_exe = EXE(PYZ(app.pure), app.scripts, [], exclude_binaries=True, name="kiasecut",
              console=not WIN, icon=APP_ICON if WIN else None)
COLLECT(app_exe, app.binaries, app.datas, name="kiasecut")

eng = Analysis([os.path.join(SPECPATH, "engine_entry.py")], pathex=[ROOT],
               hiddenimports=["kiasecut.engine"],
               excludes=["tkinter", "PySide6", "shiboken6", "numpy", "PIL", "moderngl", "glcontext", "pyclipper"])
eng.binaries = no_mlt(eng.binaries)
eng_exe = EXE(PYZ(eng.pure), eng.scripts, [], exclude_binaries=True, name="kiasecut-engine",
              console=True)
COLLECT(eng_exe, eng.binaries, eng.datas, name="kiasecut-engine")
