# Third-party notices / 第三方授權

KiaseCut itself is free software under GPL-3.0-or-later (`LICENSE`). This file lists what an
executable or AppImage of KiaseCut carries besides its own code, and what it uses without
carrying. Hand this file and the `LICENSES/` folder on with every build.
KiaseCut 本身是 GPL-3.0-or-later（見 `LICENSE`）。這份清單列出打包版（執行檔 / AppImage）裡一起帶著的第三方元件，
以及只是「使用、沒有帶著」的元件。發行打包版時請連同 `LICENSES/` 資料夾一起附上。

## Carried inside the executable / AppImage 打包進去的

| Component | Version built with (Linux / Windows) | License | Text |
|---|---|---|---|
| PySide6 / shiboken6 (Qt for Python) | 6.12 | LGPL-3.0-only (or GPL-2.0 / GPL-3.0) | `LICENSES/LGPL-3.0-or-later.txt` |
| Qt 6 (its libraries and plugins, inside the PySide6 wheels) | 6.12 | LGPL-3.0 | same |
| FFmpeg libraries inside Qt (libavcodec, libavformat, libswscale ...) | by Qt | LGPL-2.1-or-later | `LICENSES/LGPL-3.0-or-later.txt` (LGPL-2.1 allows LGPL-3) |
| ICU (inside Qt, Linux build) | 73 | Unicode License (ICU) | <https://github.com/unicode-org/icu/blob/main/icu4c/LICENSE> |
| Python (the interpreter and standard library) | 3.14 / 3.15 | PSF-2.0 | `LICENSES/third-party/Python-PSF-2.0.txt` |
| numpy (with the libraries in its wheel) | 2.5 | BSD-3-Clause and others | `LICENSES/third-party/numpy/` |
| Pillow | 13.0 | MIT-CMU | `LICENSES/third-party/Pillow-LICENSE.txt` |
| moderngl | 5.13 | MIT | `LICENSES/third-party/moderngl-LICENSE.txt` |
| glcontext | 3.1 | MIT | `LICENSES/third-party/glcontext-LICENSE.txt` |
| pyclipper (with Angus Johnson's Clipper library inside it) | 1.4 | MIT (pyclipper), BSL-1.0 (Clipper) | `LICENSES/third-party/pyclipper-LICENSE.txt` |
| onnxruntime (CPU; runs the AI 去背 networks) | 1.32 | MIT | `LICENSES/third-party/onnxruntime-LICENSE.txt`, its own third-party list: `LICENSES/third-party/onnxruntime-ThirdPartyNotices.txt` |
| whisper.cpp (`whisper-cli`, built by `tools/build_whisper.py`; speech to text for 自動字幕) | 1.9.6 | MIT | `LICENSES/third-party/whisper.cpp-LICENSE.txt` |
| Breeze icons (`kiasecut/look/icons/`, KDE) | 6.30 | LGPL-3.0-or-later | `LICENSES/LGPL-3.0-or-later.txt` |
| Shaders from Blender (`kiasecut/filters/`) | 5.2 | GPL-2.0-or-later / CC0 (Blender Studio assets) | `LICENSES/GPL-2.0-or-later.txt`, `LICENSES/CC0-1.0.txt` |
| Hack Nerd Font Regular (`kiasecut/look/fonts/`, the start-up picture's text) | Hack 3.003, Nerd Fonts 3.4.0 | MIT AND Bitstream-Vera (Hack), OFL-1.1 (the patched font) | `LICENSES/third-party/HackNerdFont-LICENSE.txt` |
| GenRyu Font (源流明體; only its letters drawn into the start-up pictures, not shipped as a font file) | ButTaiwan, from Adobe's Source Han Serif | OFL-1.1 | `LICENSES/third-party/GenRyu-LICENSE.txt` |
| GenSeki Font (源石明體; not used yet, listed in the README) | ButTaiwan, from Adobe's Source Han Serif | OFL-1.1 | `LICENSES/third-party/GenSeki-LICENSE.txt` |
| KiaseCut's hand-drawn logo, icons, demo pictures | — | CC-BY-4.0, © 2026 KIASENOLO | `LICENSES/CC-BY-4.0.txt` |
| Start-up pictures (`images/boot-up/01.png`, `03.png`–`05.png`, and their scaled copies in `images/boot-up/small/`) | KIASENOLO | CC-BY-NC-4.0 | `LICENSES/CC-BY-NC-4.0.txt` |
| Start-up picture (`images/boot-up/02.png` and its scaled copy in `images/boot-up/small/`) | KIASENOLO (composition); spidermonkey20000 (artwork, used with permission) | CC-BY-NC-4.0 | `LICENSES/CC-BY-NC-4.0.txt` |

### Hack Nerd Font's icons 字型裡的圖示

The font is carried unmodified. Nerd Fonts added these icon sets to it
([license audit](https://github.com/ryanoasis/nerd-fonts/blob/master/license-audit.md)):
Codicons (CC-BY-4.0, Microsoft), Font Awesome (CC-BY-4.0, Fonticons), Font Awesome Extension, Devicons,
IEC Power Symbols, Octicons (GitHub), Powerline Extra Symbols, Seti-UI (all MIT), Material Design Icons
(Apache-2.0), Pomicons and Weather Icons (OFL-1.1), Powerline Symbols ("free license") and Font Logos
(listed as "unlicensed"; the logos are their owners' trademarks).

### Qt and LGPL: replacing the library 更換 Qt 函式庫

Qt and PySide6 are LGPL-3.0 and are carried as separate shared libraries (`.so` / `.dll`), not
merged into the program. You may replace them with another build of the same Qt / PySide6
version: unpack the AppImage (`./KiaseCut.AppImage --appimage-extract`) or open the Windows
folder, and swap the files in `PySide6/`. The source of Qt and PySide6 is at
<https://code.qt.io/> and <https://pypi.org/project/PySide6/>.
Qt 與 PySide6 是以獨立的動態函式庫帶著，可以自行換成同版本的其他建置；原始碼見上面的連結。

## Downloaded when first used 第一次用才下載

These are not in KiaseCut's download either. KiaseCut fetches them from Hugging Face the first time the feature is used (設定 ▸ 下載), checks them against a SHA-256 it carries, and keeps them in the app's data folder; their own licenses apply to them.
這些也不在 KiaseCut 的下載裡：第一次用到那個功能時才下載（設定 ▸ 下載），用程式裡記著的 SHA-256 檢查，放在程式的資料夾。

| Model | Used for | License | From |
|---|---|---|---|
| Whisper (small / medium / large-v3-turbo, whisper.cpp's quantised ggml files) and the Silero VAD | 自動字幕 | MIT | `ggerganov/whisper.cpp`, `ggml-org/whisper-vad` |
| BiRefNet_lite, 512 × 512 ONNX export (Zheng Peng et al.) | AI 去背: cutting the subject out | MIT | `shozebDev/birefnet-lite-512-onnx` (from `ZhengPeng7/BiRefNet_lite`), rewritten by `tools/birefnet_fast.py` (same network, its deformable convolutions as DeformConv) and served from this repository's `models-1` release |
| MobileSAM, ONNX export (Chaoning Zhang et al.) | AI 去背: clicking to keep or take away a thing | Apache-2.0 | `HRusby/mobilesam-onnx` (from `ChaoningZhang/MobileSAM`) |

## Used, not carried 使用但沒有帶著

These are not part of KiaseCut's download. The user installs them, and KiaseCut loads or runs them
as they are; their own licenses apply to them.
這些不在 KiaseCut 的下載裡，由使用者自己安裝，KiaseCut 載入或呼叫它們。

| Program | Used for | License |
|---|---|---|
| MLT 7 (`libmlt-7`) | the render engine | LGPL-2.1-or-later (some plugins GPL) |
| FFmpeg (`ffmpeg`) | export, video previews | LGPL-2.1+ or GPL, by build |
| Kdenlive / Shotcut | on Windows, the usual source of MLT and FFmpeg | GPL |

The Windows installer (`build_installer.bat`) is built with `--bundle-mlt`, so it carries them. An executable built with `build_exec.bat --bundle-mlt` also carries Kdenlive's MLT, Qt and
FFmpeg: its licenses (Kdenlive's `share/` folder) must go with it, and if that FFmpeg is a GPL
build, the whole download is GPL (KiaseCut already is).
