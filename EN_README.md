<p align="center">
  <img src="icon/app-icon/kiase-cut/app-Icon.svg" width="140" alt="KiaseCut icon">
</p>

<h1 align="center">KiaseCut</h1>
<p align="center">An AI-vibe-coded video editor — about as simple as Jianying/CapCut, but able to do more</p>

<p align="center">
  <a href="https://github.com/kiasenolo/kiase-cut/releases/tag/v0.6.1b1"><img src="https://img.shields.io/badge/release-v0.6.1b1--beta-orange" alt="release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPLv3%2B-blue" alt="license"></a>
  <img src="https://img.shields.io/badge/python-3.13-blue" alt="python">
  <img src="https://img.shields.io/badge/status-100%25%20AI--generated-ff69b4" alt="all ai generated">
</p>

> ⚠️ **This project is 100% AI-generated.** Please don't over-rely on it or treat it as serious,
> production-grade software. The author made this for their own use, so if something goes wrong,
> the author bears that themselves — but if you over-rely on it and a future update breaks
> something for you, that's not the author's responsibility.
> The author also doesn't recommend using it as your daily video editor (AI can't cover the full
> range of testing, so stability is not guaranteed). The author doesn't know Python and doesn't
> actually understand the code in here; when something breaks, the process is "reproduce it
> myself → hand it to an AI to fix," with very little manual review involved.

## Table of Contents

- [What is KiaseCut?](#what-is-kiasecut)
- [Current platform status](#current-platform-status)
- [Why this exists](#why-this-exists)
- [What logic got stitched in, specifically](#what-logic-got-stitched-in-specifically)
- [Features](#features)
- [Installation & usage](#installation--usage)
- [Project folder structure](#project-folder-structure)
- [Contributing / reporting issues](#contributing--reporting-issues)
- [Image & font credits](#image--font-credits)
- [License](#license)

---

## What is KiaseCut?

It's a video editor the author considers "about as simple as Jianying/CapCut, but able to do more."
It exists to solve a very specific, long-standing problem: there wasn't a good CapCut-style editor
on Linux, and the author never had an editing workflow that really fit.

## Current platform status

> Beta 0.6.1b1 (2026-12-15); platform status last updated 2026-12-13. See the [Beta 0.6.1b1 release](https://github.com/kiasenolo/kiase-cut/releases/tag/v0.6.1b1)
> for details, and [CHANGELOG.md](CHANGELOG.md) for older versions.

| Platform | Status | Notes |
|---|---|---|
| 🐧 Arch Linux | ✅ Most stable | Test machine: HP Laptop 15 fd0218tu (16GB RAM, 8GB more than stock), KDE Plasma on Wayland |
| 🪟 Windows | 🟡 Stable, but has performance issues | Noticeably better recently; occasional odd issues remain, but it's usable |
| 🤖 Android | 🔴 Extremely unstable | Test device: 2410CRP4CG. Keep clips simple, and use an external keyboard/mouse |
| 🍎 macOS | ⚫ Not supported | Needs someone to sponsor a Mac for testing (see below) |
| 📱 iPadOS | ⚫ Not supported | Same as macOS, plus extra iOS/iPadOS release hurdles |

<details>
<summary>Why no macOS / iPadOS support yet? (click for the author's rant + a technical rundown)</summary>

The author doesn't own a Mac, and a VM isn't really adequate for testing a project like this, so
macOS support is effectively blocked on sponsorship. iOS/iPadOS has even more hurdles on top of
that — here's a rough, not fully verified rundown:

1. **You need a Mac**: iOS/iPadOS can only be built with Xcode, and without a Mac you can't even compile it.
2. **It costs money**: shipping requires an Apple Developer Program membership ($99/year); apps
   installed with a free account expire after 7 days.
3. **Technical hurdles**: PySide6 has no official iOS build, so numpy/Pillow/ffmpeg/MLT would all
   need to be cross-compiled from scratch, and OpenGL would need to move to Metal.
4. **Review risk**: it's unclear whether App Store review would even allow an app with an embedded
   Python interpreter.

In short: it's basically redoing the Android effort, plus the added requirement of owning a Mac.
</details>

## Why this exists

The author's daily driver OS is Linux. With some AI-assisted setup, FL Studio and a whole pile of
VSTs, plus Blender and Lunacy for art, all run on Linux now (if a bit flaky at times). The one
holdout was Jianying (CapCut's mainland China counterpart), which flatly refuses to run under
Wine — even AI couldn't find a workaround, short of switching software or rebooting into Windows.
But every reboot into Windows meant losing access to all the author's code and Blender projects,
which live on Linux. So: the author decided to vibe-code a video editor with AI instead.

Think of it as a Frankenstein's monster of an editor — stitched together from a bunch of habits and
workflows the author actually uses, plus some genuinely odd design choices. It won't suit everyone,
but it works well for the author.

<details>
<summary>What editors did the author try before this, and why didn't they stick? (click for the full story)</summary>

The author got their start with graphic design software, so they're particularly sensitive to
interaction feel, and never found a video editor that fit:

- **Blender**: the editing timeline's logic doesn't feel intuitive, and even simple effects can
  require convoluted steps.
- **Jianying/CapCut**: nearly perfect, solid performance, but bulky with some unnecessary features.
  It also encrypts its project drafts (though [someone built a tool](https://github.com/zzz1999/jy-draft-port)
  to decrypt them, which was a relief — old projects weren't lost after all). Fancy effects still
  need to be pre-rendered in Blender, and some assets still need Lunacy.
- **DaVinci Resolve**: the author's laptop simply can't run it. Not very friendly for casual users,
  though it's presumably excellent for professionals.
- **Other free editors**: generally suffer from some combination of no keyframes, keyframes with
  very few adjustable parameters, a preview window you can't edit directly in, drag-and-drop with
  no snapping/alignment… DaVinci's timeline concept is great, but nothing else really has it.

Professional tools like After Effects and Premiere were never really in consideration — the author
never got used to Adobe's interaction logic, and subscription costs weren't an option either.
</details>

## What logic got stitched in, specifically

- **Playlist interactions**: borrowed directly from FL Studio's drag/scroll logic, since the author
  spends more time in a DAW than in video editors.
- **Layout & panel feel**: modeled on Lunacy (the author's design tool of choice); auto-layout isn't
  implemented yet (AI-generating it without a very precise prompt doesn't work well).
- **Clip coloring**: similar to DaVinci, but instead of a fixed small palette, any color can be used.
- **Batch subtitle editing**: multi-select text clips, then edit several subtitles at once in a
  single input field instead of hunting them down one by one.

## Features

- 🎨 Build custom visual effects with Blender's compositor and import them straight into KiaseCut.
- 🔺 Built-in custom shape tools make geometric effects much less painful.
- 🖼️ **Static composite clips**: use the editor's own logic to "paint" an image, then use that image
  as a clip on the timeline (exporting it back out as an image works too).
- 🧩 `tools/converters/compositor_to_hyprshade.py`: an AI-written tool that converts Blender
  compositor graphs to GLSL (named after Hyprshade, the project it originally served).
- 🌈 The effects library has a category called **KILO** — hand-made effects the author built in
  Blender and converted over for KiaseCut.

## Installation & usage

Requires **Python 3.13** (the launch scripts handle this automatically: if it's already installed
they'll use it, otherwise they'll offer to download a copy just for KiaseCut).

```bash
pip install PySide6 numpy Pillow moderngl pyclipper
pip install onnxruntime   # for AI background removal; the launch script installs it automatically,
                          # and other features work fine without it
```

- `moderngl` drives the effects engine — used for both preview and export.
- `pyclipper` handles complex path math; without it, KiaseCut falls back to Qt's built-in algorithm.

You'll also need **ffmpeg** and **MLT 7** on your `PATH`:

- Windows: the copies bundled with Kdenlive or Shotcut work fine (auto-detected; if not found, set
  `KIASECUT_MLT` to their install folder).
- Linux: install via your system's package manager (`mlt` / `libmlt7`).

### Easiest route: the one-click launch scripts

```bash
./start_kiasecut.sh     # Linux
start_kiasecut.bat       # Windows
```

On first run, this creates a `.venv` with Python 3.13 and installs the required packages (an
existing working `.venv` is reused as-is, never wiped). If ffmpeg or MLT are missing, it'll offer
to install them — on Windows via winget, usable immediately without reopening the window. Any arguments you pass are forwarded through unchanged.

On Windows, once setup finishes, `start_kiasecut.bat` closes its own terminal window and creates a
`KiaseCut.lnk` shortcut next to it (copy it to your desktop); launching from the shortcut never
shows a terminal at all. Program output is written to `.cache\console.log`; to keep the terminal
window visible instead, set `KIASECUT_CONSOLE=1` first.

`update.bat` / `./update.sh` pull the latest version into the git folder (fast-forward only — local
changes in the folder are never overwritten) and the next launch installs any newly required
packages.

### Command-line usage

```bash
python -m kiasecut                         # Project manager: pick a project
python -m kiasecut draft_content.dec.json  # Import a decrypted Jianying/CapCut draft
python -m kiasecut project.kiasecut.json   # Open a saved project
```

Headless rendering (for scripting — only reads the project file, never modifies it; see
`python -m kiasecut render -h` for the full parameter list):

```bash
python -m kiasecut marks project.kiasecut.json
python -m kiasecut render project.kiasecut.json -f png_seq --from loop_start --to loop_end -o out/loop
```

- `--set name=value`: override a global parameter for this render (repeatable — colors as
  `#rrggbb`, vectors as `1,2`, toggles as `on`/`off`).
- `--from` / `--to`: take marker names; the range excludes the `--to` marker's frame, so two
  segments sharing the same marker never overlap or skip a frame.
- For image sequences, `-o` is a folder; filenames start at `loop_00000.png`. Re-rendering only
  overwrites frames with matching names — other files are left alone.
- If a render fails, media is missing, media can't be read, or a clip can't be drawn, the previous output is kept
  (pass `--allow-errors` to render anyway).

### Don't want to install Python? Build a standalone executable

```bash
./build_exec.sh     # Linux
build_exec.bat       # Windows
```

This uses PyInstaller (`packaging/kiasecut.spec`) to produce an executable under
`app-build-exec/kiasecut/` — copy the whole folder; `kiasecut` / `kiasecut.exe` inside it is the
program itself. The build step uses `tools/svg_to_ico.py` (runs on both Windows and Linux) to
convert `icon/app-icon/kiase-cut/app-Icon.svg` into a multi-size ICO: the Windows `kiasecut.exe`
embeds this icon, while the Linux AppImage uses the SVG directly.

MLT and ffmpeg are not bundled by default (same lookup rules as above): MLT plugins need to match
the Qt/FFmpeg versions they were built against, so the render engine (`engine/`) runs as a
separate process and never touches the editor's own Qt/FFmpeg. `build_exec.bat --bundle-mlt` will
additionally copy Kdenlive's MLT, Qt, and ffmpeg into an `mlt/` folder, for machines without
Kdenlive installed.

## Project folder structure

"File > New Project" asks for a name and location; each project is a single folder:

```
My Video/
    My Video.kiasecut.json   Project file (media paths stored relative to this folder)
    Media/                   Media library (subfolders map to library bins)
    Cache/                   Waveforms, proxy files (only used when "Settings > Cache Location >
                              In Project" is enabled)
    Exports/                 Rendered videos (export dialog defaults to starting here)
    Backup/                  Old copies of the project file — one saved per save action
```

**Auto-save & recovery**: whenever a project has unsaved changes, every few minutes (configurable
under Settings > Auto-save Interval) a copy is written to `~/Documents/KiaseCut/auto-save`, named
after the project plus a timestamp; only the most recent copies are kept (Settings > Auto-save
Limit, default 30 — open the folder to browse them). The project file itself is never touched by
this process. If KiaseCut didn't shut down cleanly (crash, power loss), the next launch will offer
to restore the latest auto-save — it opens as "unsaved changes," so just save normally afterward
(if the original project folder no longer exists, it's treated as a project with no folder). Each
running instance of KiaseCut writes a `session-<pid>.json` next to the auto-saves, deleted on a
clean exit; `crash.log` sits alongside it, recording each thread's stack trace on a Python crash —
attach it when filing an issue.

## Contributing / reporting issues

- 🐛 **Reporting bugs**: please open an [Issue](https://github.com/kiasenolo/kiase-cut/issues) —
  attaching `crash.log` helps a lot. The fix process is essentially "reproduce it → hand it to an
  AI to fix," with little manual review, so please be patient.
- 🙅 **Pull requests aren't currently accepted**: the author needs to be able to fully review
  changes before merging, and doesn't yet have the time or confidence to do that reliably. The
  author also believes that to build something that truly fits users' needs, it's best to first
  become a user yourself. If you'd like to make changes yourself, feel free to fork the project or
  vibe-code your own version with AI.
- 👤 **Author / primary developer**: [KIASENOLO](https://github.com/kiasenolo) — project creator,
  responsible for all artwork.

## Image & font credits

- Everything under [`images/`](./images/) (except the boot-up screens) was made by the author.
- Fonts used in the boot-up screens:
  - [Hack Nerd Font](https://github.com/source-foundry/Hack)
  - [GenRyu Font](https://github.com/ButTaiwan/genryu-font)
  - [GenSeki Font](https://github.com/ButTaiwan/genseki-font) (not in use yet, but included anyway — it's nice-looking)
- [The second boot-up image](./images/boot-up/02.png) was composed by KIASENOLO, with artwork by
  [spidermonkey20000](https://www.instagram.com/spidermonkey20000), used by permission and licensed
  in full under CC BY-NC 4.0. The remaining boot-up images were drawn by KIASENOLO.
  All boot-up images may be used, shared, and adapted non-commercially, with attribution, and with
  a note of whether changes were made.

## License

KiaseCut is free software under the **GNU General Public License, version 3 or (at your option)
any later version** — see [`LICENSE`](LICENSE). This covers every version published so far, from
the first commit on. It comes with no warranty.

The exception is what KIASENOLO drew by hand: the logo and the pictures used for the wiki's demos
(`images/`, except `images/boot-up/`), the interface's icons (`kiasecut/look/glyphs/`, the arrows
`kiasecut/look/arrow-*.svg` and `partial.svg`; their source files in `icon/`), and the Lunacy
documents they were drawn in (`images/images.free`, the `.free` files in `icon/`). The demo
pictures the program generates from them (`kiasecut/wikibuild.py`, written to the user's cache
folder, not in the repository) belong to this category too. These are © 2026 KIASENOLO, licensed
under CC BY 4.0 ([`LICENSES/CC-BY-4.0.txt`](LICENSES/CC-BY-4.0.txt)): use, modify, and share them,
including commercially, with credit to "KIASENOLO." `REUSE.toml` states this per file.

The boot-up images in `images/boot-up/` (and their scaled copies in `images/boot-up/small/`) are
separately licensed under CC BY-NC 4.0 ([`LICENSES/CC-BY-NC-4.0.txt`](LICENSES/CC-BY-NC-4.0.txt)):
they may be shared and adapted for non-commercial purposes with attribution. Images 01, 03, 04, and
05 are © 2026 KIASENOLO; image 02 was composed by KIASENOLO and includes artwork by
[spidermonkey20000](https://www.instagram.com/spidermonkey20000), used with permission.

### Code taken from elsewhere

| In KiaseCut | From | License |
|---|---|---|
| `kiasecut/filters/blender_glare.glsl` | Blender's Glare compositor node (`node_composite_glare.cc`, `compositor_glare_*.glsl`) | GPL-2.0-or-later |
| `kiasecut/filters/blender_lens_distortion.glsl` | Blender's Lens Distortion compositor node (`node_composite_lens_distortion.cc`, `compositor_*_lens_distortion.glsl`) | GPL-2.0-or-later |
| `kiasecut/filters/oil_paint.glsl` | Blender's Kuwahara compositor node (`compositor_kuwahara_*.glsl`) | GPL-2.0-or-later |
| `kiasecut/filters/nodes/dilate_erode.glsl`, `nodes/filter.glsl`, `blur.glsl` | Blender's Dilate/Erode, Filter and Blur compositor nodes (`compositor_morphological_*.glsl`, `compositor_filter.glsl`, `RE_filter_value`) | GPL-2.0-or-later |
| `kiasecut/filters/blender_color_ramp.glsl` | Blender's Color Ramp (`colorband.cc`) | GPL-2.0-or-later |
| `kiasecut/filters/nodes/tex_*.glsl` | Blender's texture nodes as compositor nodes, with Blender's sockets, settings and shader code (`gpu_shader_material_tex_*.glsl`, `gpu_shader_material_noise.glsl`, `..._fractal_noise.glsl`, `..._voronoi.glsl`, `gpu_shader_common_hash.glsl`) | GPL-2.0-or-later |
| `kiasecut/filters/nodes/*.glsl` (all but `picture.glsl` and `tex_*.glsl`), `posterize.glsl`, `invert.glsl` | reimplementations of the Blender compositor nodes of the same names (Math, Mix, Map Range, Vector Math, Value, Switch ...): their behaviour and constants, checked against Blender 5.2 | GPL-2.0-or-later |
| `kiasecut/nodemenu.py` | the layout of Blender's compositor Add menu (`node_add_menu_compositor.py`) | GPL-2.0-or-later |
| `kiasecut/filters/blender_sensor_noise.glsl` | the Sensor Noise node group of Blender's Essentials assets (`compositing_nodes_essentials.blend`), by Blender Studio | CC0 (public domain) |
| `kiasecut/filters/blender_vignette.glsl`, `nodes/rounded_square_mask.glsl` | the Vignette and Rounded Square Mask node groups of Blender's Essentials assets (`compositing_nodes_essentials.blend`), by Blender Studio | CC0 (public domain) |

Each was exported with `compositor_to_hyprshade.py` or read from Blender's shaders, then rewritten
by hand; its header names the source Blender files. GPL-2.0-or-later code can be used under
GPL-3.0, which is how KiaseCut carries it. License texts are in [`LICENSES/`](LICENSES/)
(`GPL-2.0-or-later.txt`, `CC0-1.0.txt`, `CC-BY-4.0.txt`; KiaseCut's own license is in `LICENSE`).
Blender: <https://www.blender.org>, source at <https://projects.blender.org/blender/blender>,
© Blender Authors.

The full list of what a given build carries, with license texts, is
[`THIRD-PARTY-NOTICES.md`](THIRD-PARTY-NOTICES.md).

**Used, not bundled**: PySide6 / Qt (LGPL-3.0), MLT (LGPL-2.1), FFmpeg (LGPL or GPL, depending on
build), numpy (BSD), Pillow (MIT-CMU), moderngl (MIT), pyclipper (MIT; the Clipper library inside
it: BSL-1.0), onnxruntime (MIT; runs the background-removal models). An executable built with
`build_exec.bat --bundle-mlt` additionally carries Kdenlive's MLT, Qt and FFmpeg — their licenses
ship alongside it (in Kdenlive's `share/` folder).
