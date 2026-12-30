<p align="center">
  <img src="icon/app-icon/kiase-cut/app-Icon.svg" width="140" alt="KiaseCut icon">
</p>

<h1 align="center">KiaseCut</h1>
<p align="center">一個 AI 生出來、跟剪映一樣簡單、但能做更多事情的剪片軟體</p>

<p align="center">
  <a href="https://github.com/kiasenolo/kiase-cut/releases/tag/v0.6.1b1"><img src="https://img.shields.io/badge/release-v0.6.1b1--beta-orange" alt="release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPLv3%2B-blue" alt="license"></a>
  <img src="https://img.shields.io/badge/python-3.13-blue" alt="python">
  <img src="https://img.shields.io/badge/status-全AI生-ff69b4" alt="all ai generated">
</p>

> ⚠️ **這是一個全 AI 生的專案。** 千萬不要過度依賴、把它當作正式的軟體來用。
> 這個東西是作者自己用的，所以出事了作者自己承擔；但如果你過度依賴、又在某次更新時炸了，那不關作者的事。
> 作者不會 Python，裡面的程式碼作者自己也看不懂；出問題只能「自己復現 → 丟給 AI 修」，不會有太多人工介入。
> 作者也不會推薦你把它當成日用剪片軟體（AI 很難覆蓋全範圍的測試，穩定性不保證）。

## 目錄

- [KiaseCut 是什麼？](#kiasecut-是什麼)
- [各平台目前狀態](#各平台目前狀態)
- [為什麼會有這個東西](#為什麼會有這個東西)
- [具體縫了什麼邏輯進去](#具體縫了什麼邏輯進去)
- [特色功能](#特色功能)
- [安裝與執行](#安裝與執行)
- [專案資料夾結構](#專案資料夾結構)
- [貢獻 / 回報問題](#貢獻--回報問題)
- [圖片與字體來源](#圖片與字體來源)
- [License](#license)

---

## KiaseCut 是什麼？

就是一個作者自己覺得「跟剪映差不多簡單、但能做更多事情」的剪片軟體。
生出它的理由很單純：解決作者長期以來的作業系統問題（Linux 上沒有好用的剪映替代品），
以及一直沒有一套屬於自己的剪片工作流程。

## 各平台目前狀態

> Beta 0.6.1b1（2026/12/15）；平台狀態最後更新：2026/12/13。詳見 [Beta 0.6.1b1 Release](https://github.com/kiasenolo/kiase-cut/releases/tag/v0.6.1b1)，更早的版本請看 [CHANGELOG.md](CHANGELOG.md)。

| 平台 | 狀態 | 備註 |
|---|---|---|
| 🐧 Arch Linux | ✅ 最穩定 | 測試機：HP Laptop 15 fd0218tu（記憶體多 8GB，共 16GB），環境為 KDE Plasma Wayland |
| 🪟 Windows | 🟡 穩定但有效能問題 | 近期已明顯改善，偶爾仍有莫名其妙的小問題，但大致可用 |
| 🤖 Android | 🔴 極度不穩定 | 測試機：2410CRP4CG。影片不要太複雜，並建議外接鍵盤滑鼠 |
| 🍎 macOS | ⚫ 尚未支援 | 需要有人贊助一台 Mac 才能測試（見下方說明） |
| 📱 iPadOS | ⚫ 尚未支援 | 同 macOS，且 iOS/iPadOS 發佈另有一堆額外門檻 |

<details>
<summary>為什麼 macOS / iPadOS 還沒有支援？（點開看作者碎碎念 + Claude 的技術說明）</summary>

作者沒有 Mac，虛擬機測試對這種專案也不太夠用，所以 macOS 支援目前卡在「等贊助」。
iOS / iPadOS 又更麻煩一層，以下是請 Claude 整理的技術限制（憑印象整理，沒有逐項查證）：

1. **要有 Mac**：iOS / iPadOS 只能用 Xcode 編譯，沒有 Mac 連編譯都不行。
2. **要錢**：上架需要 Apple Developer Program（每年 99 美元），免費帳號裝的 App 7 天就過期。
3. **技術門檻**：PySide6 沒有官方 iOS 版，numpy / Pillow / ffmpeg / MLT 都要重新交叉編譯，OpenGL 也要改走 Metal。
4. **審核風險**：App Store 對內嵌 Python 直譯器的規定不確定能不能過審。

簡單說，等於把 Android 那條路再走一次，還多一台 Mac 的門檻。
</details>

## 為什麼會有這個東西

作者慣用系統是 Linux，作曲用的 FL Studio 和一堆 VST、繪圖用的 Blender / Lunacy，
透過 AI 協助部署後幾乎都能在 Linux 上跑。唯獨剪映在 Wine 底下完全跑不起來，
AI 也束手無策；但每次為了剪片重開回 Windows，程式碼和 Blender 專案又全部留在 Linux 上，
兩邊切換非常痛苦。於是作者決定用 AI「vibe」出一套剪片軟體。

這套軟體基本上是個縫合怪：縫了很多作者習慣用的操作邏輯、也縫了一些比較神奇的設計，
不一定適合所有人，但對作者自己來說很好用。

<details>
<summary>作者之前試過哪些剪片軟體、為什麼都不合用？（點開看完整心路歷程）</summary>

作者以前是玩平面設計軟體起家的，對操作手感特別敏感，長期找不到適合自己的剪片工具：

- **Blender**：剪片介面的邏輯不直覺，簡單效果有時需要很複雜的步驟。
- **剪映**：幾乎完美、效能也不錯，但偏大、有不必要的功能；草稿會加密（後來發現
  [有人做了個工具](https://github.com/zzz1999/jy-draft-port) 可以解密，才鬆一口氣）；
  特效需要先用 Blender 算好，部分素材還要靠 Lunacy 處理。
- **達文西（DaVinci Resolve）**：筆電跑不動，且對一般使用者不太友善，但對專業使用者來說應該很好用。
- **其他免費軟體**：大多沒有關鍵幀、關鍵幀能調的參數太少、預覽窗不能直接編輯、
  拖拉沒有對齊……達文西的時間線概念很棒，但其他軟體都沒有類似的東西。

AE、PR 這類專業軟體則因為「用不習慣 Adobe 的邏輯」+「沒有訂閱預算」而一開始就沒有考慮。
</details>

## 具體縫了什麼邏輯進去

- **播放列表操作**：抄自 FL Studio 的拖拽 / 滾輪邏輯（因為平常用作曲軟體的時間比剪片軟體多）。
- **版面與排版手感**：參照 Lunacy 的操作邏輯（作者用習慣的設計軟體），目前尚未支援 Auto Layout。
- **片段上色**：類似達文西，但不像達文西只有固定幾種顏色，可以自由選色。
- **字幕批次編輯**：多選文字片段後，可以在同一個輸入區裡一次編輯多個字幕，不用一個一個找。

## 特色功能

- 🎨 可以用 Blender 的合成器做自訂視覺特效，直接導入 KiaseCut 使用。
- 🔺 內建自訂幾何形狀工具，做圖形效果會輕鬆很多。
- 🖼️ **靜態複合片段**：用剪片軟體的邏輯直接「畫」一張圖，並在時間軸上當素材使用（也可以直接匯出成圖片）。
- 🧩 `tools/converters/compositor_to_hyprshade.py`：作者寫的 Blender 合成器 → GLSL 轉換工具
  （原本是為 Hyprshade 服務的，名字因此而來）。
- 🌈 效果器分類裡有一組叫 **KILO** 的特效，是作者自己用 Blender 做、再轉出來給 KiaseCut 用的手工特效。

## 安裝與執行

需要 **Python 3.13**（啟動腳本會自動準備：裝過就直接用，沒裝會問你要不要幫你下載一份 KiaseCut 專用的）。

```bash
pip install PySide6 numpy Pillow moderngl pyclipper
pip install onnxruntime   # AI 去背用，啟動腳本會自動安裝；沒裝不影響其他功能
```

- `moderngl`：負責跑效果器，預覽和匯出都靠它。
- `pyclipper`：處理複雜路徑運算，沒有它會退回 Qt 內建演算法。

另外 PATH 裡需要有 **ffmpeg** 和 **MLT 7**：

- Windows：用 Kdenlive 或 Shotcut 附帶的那份即可（會自動偵測；找不到就把 `KIASECUT_MLT` 設成它的安裝資料夾）。
- Linux：用系統套件（`mlt` / `libmlt7`）。

### 最簡單的方式：一鍵啟動腳本

```bash
./start_kiasecut.sh     # Linux
start_kiasecut.bat      # Windows
```

第一次執行會用 Python 3.13 建立 `.venv` 並安裝套件（已經有能用的 `.venv` 就直接沿用，不會亂刪）。
沒裝 ffmpeg / MLT 會詢問是否安裝，Windows 用 winget 裝完立刻可用，不需要重開視窗，後面的參數會原封不動傳進去。
Windows 版準備完成後會自動關閉終端機視窗，並在旁邊建立 `KiaseCut.lnk` 捷徑（可複製到桌面，從捷徑開啟完全不會跳出終端機）。
程式輸出會寫在 `.cache\console.log`；想留著終端機視窗看輸出，先 `set KIASECUT_CONSOLE=1`。

`update.bat` / `./update.sh` 會把最新版本拉進 git 資料夾（只做 fast-forward，你自己改的東西不會被蓋掉），
下次啟動會自動補裝缺的套件。

### 指令列用法

```bash
python -m kiasecut                         # 專案管理器：選一個專案
python -m kiasecut draft_content.dec.json  # 匯入解密後的剪映草稿
python -m kiasecut project.kiasecut.json   # 開啟已存好的專案
```

不開視窗渲染（給腳本用，只會讀專案檔不會改；完整參數見 `python -m kiasecut render -h`）：

```bash
python -m kiasecut marks 專案.kiasecut.json
python -m kiasecut render 專案.kiasecut.json -f png_seq --from 循環 --to 結尾 -o 輸出/loop
```

- `--set 名稱=值`：這次渲染改用別的全域參數值（可重複使用；顏色寫 `#rrggbb`，向量寫 `1,2`，開關寫「開」/「關」）。
- `--from` / `--to`：填標記名稱，範圍不含 `--to` 那一格，共用同一個標記的兩段不會重疊也不會漏格。
- 圖片序列的 `-o` 是資料夾，檔名從 `loop_00000.png` 起跳；重新渲染只會換掉同名舊畫格，其他檔案不動。
- 渲染失敗、素材找不到、讀不到或有片段畫不出來時，原本的輸出會保留（加 `--allow-errors` 可以照樣輸出）。

### 不想裝 Python？打包成執行檔

```bash
./build_exec.sh     # Linux
build_exec.bat      # Windows
```

會用 PyInstaller（`packaging/kiasecut.spec`）在 `app-build-exec/kiasecut/` 產生執行檔，整個資料夾複製走即可，
裡面的 `kiasecut` / `kiasecut.exe` 就是程式本體。建置時會用 `tools/svg_to_ico.py`
（Windows、Linux 皆可執行）把 `icon/app-icon/kiase-cut/app-Icon.svg` 轉成多尺寸 ICO：
Windows 的 `kiasecut.exe` 會嵌入這個圖示，Linux 的 AppImage 則直接使用 SVG。

MLT 和 ffmpeg 不包在執行檔裡（找法同上）：MLT 外掛需要搭配它自己編譯時的 Qt / FFmpeg 版本，
所以渲染引擎（`engine/`）是獨立程式，不會碰到編輯器自己的 Qt / FFmpeg。
`build_exec.bat --bundle-mlt` 會把 Kdenlive 的 MLT、Qt 和 ffmpeg 一併複製進 `mlt/` 資料夾，
給沒裝 Kdenlive 的電腦使用。

## 專案資料夾結構

「檔案 > 新專案」會詢問名稱和位置，一個專案就是一個資料夾：

```
My Video/
    My Video.kiasecut.json   專案檔（媒體路徑存成相對於此資料夾的相對路徑）
    Media/                   媒體庫（子資料夾即對應媒體庫的分類）
    Cache/                   波形、代理檔（僅當「設定 > 緩存位置 > 專案內」時才會放這裡）
    Exports/                 匯出的影片（匯出視窗預設從這裡開始）
    Backup/                  專案檔的舊副本，每次存檔會新增一份
```

**自動存檔與復原：**
專案有未存檔的修改時，每隔幾分鐘（設定 > 自動存檔間隔）會寫一份副本到 `~/Documents/KiaseCut/auto-save`，
檔名為專案名稱加時間戳，只保留最新幾份（設定 > 自動存檔上限，預設 30，可直接開資料夾查看）；
專案檔本身不會被動到。
若 KiaseCut 非正常關閉（當機、斷電），下次啟動會詢問是否要復原最新的自動存檔，
復原後會以「未儲存的修改」開啟，照平常存檔即可（若原本的專案資料夾已不存在，則視為沒有資料夾的專案）。
每個執行中的 KiaseCut 會在同一目錄放一個 `session-<pid>.json`，正常關閉時會自動刪除；
旁邊的 `crash.log` 記錄 Python 當機時每個執行緒的堆疊資訊，回報 issue 時可以附上。

## 貢獻 / 回報問題

- 🐛 **回報問題**：歡迎開 [Issues](https://github.com/kiasenolo/kiase-cut/issues)，附上 `crash.log` 會更好處理。
  作者的修復流程基本上是「自己重現 → 丟給 AI 修」，不會有太多人工介入，請保持耐心。
- 🙅 **Pull Request 暫不收**：作者必須先自己完整審核過才敢收，目前還沒有時間 / 把握建立這套審核流程。作者也認為，要做出符合使用者需求的東西，最好先自己成為使用者。
  如果你很想自己改，歡迎自行 fork 使用或用 AI 生一份屬於你自己的版本。
- 👤 **作者 / 主要開發者**：[KIASENOLO](https://github.com/kiasenolo)（專案發起人，美術素材出自本人）

## 圖片與字體來源

- [`images/`](./images/) 底下的圖片（啟動畫面除外）皆為作者本人製作。
- 啟動畫面使用的字體：
  - [Hack Nerd Font](https://github.com/source-foundry/Hack)
  - [GenRyu Font](https://github.com/ButTaiwan/genryu-font)
  - [GenSeki Font](https://github.com/ButTaiwan/genseki-font)（目前尚未使用，但很好看先放上）
- [第二張啟動畫面圖](./images/boot-up/02.png) 由 KIASENOLO 製作，插畫由
  [spidermonkey20000](https://www.instagram.com/spidermonkey20000) 繪製，經同意以
  CC BY-NC 4.0 授權整張圖；其餘啟動畫面圖片由 KIASENOLO 繪製。
  啟動畫面圖片均可非商業使用、分享與改作，但須標示作者，並說明是否修改。

## License

KiaseCut 以 **GNU General Public License v3 或（您可選擇）之後任何版本** 發佈自由軟體，詳見
[`LICENSE`](LICENSE)，涵蓋自第一次 commit 以來發佈過的所有版本，不提供任何擔保。

例外是 KIASENOLO 親手繪製的部分：logo 與 wiki 展示用圖片（`images/`，`images/boot-up/` 除外）、
介面圖示（`kiasecut/look/glyphs/`、箭頭 `kiasecut/look/arrow-*.svg` 與 `partial.svg`；
來源檔在 `icon/`）、以及繪製這些圖的 Lunacy 文件（`images/images.free`、`icon/` 下的 `.free` 檔）。
程式自動產生的展示圖（`kiasecut/wikibuild.py`，存在使用者快取資料夾、不在版本庫內）也屬於這個範圍。
以上內容 © 2026 KIASENOLO，以 CC BY 4.0 授權（[`LICENSES/CC-BY-4.0.txt`](LICENSES/CC-BY-4.0.txt)）：
可自由使用、修改與分享（包含商業用途），但須標示「KIASENOLO」為作者；詳細規則見 `REUSE.toml`。

`images/boot-up/` 的啟動畫面圖片（及其縮圖版本 `images/boot-up/small/`）另以
CC BY-NC 4.0 授權（[`LICENSES/CC-BY-NC-4.0.txt`](LICENSES/CC-BY-NC-4.0.txt)）：
可供非商業用途分享與改作，並須標示作者。第 01、03、04、05 張圖為 © 2026 KIASENOLO；
第 02 張由 KIASENOLO 構圖，並包含經授權使用的 [spidermonkey20000](https://www.instagram.com/spidermonkey20000) 插畫。

### 取自其他專案的程式碼

| KiaseCut 內 | 來源 | 授權 |
|---|---|---|
| `kiasecut/filters/blender_glare.glsl` | Blender Glare 合成器節點（`node_composite_glare.cc`, `compositor_glare_*.glsl`） | GPL-2.0-or-later |
| `kiasecut/filters/blender_lens_distortion.glsl` | Blender Lens Distortion 合成器節點 | GPL-2.0-or-later |
| `kiasecut/filters/oil_paint.glsl` | Blender Kuwahara 合成器節點 | GPL-2.0-or-later |
| `kiasecut/filters/nodes/dilate_erode.glsl`、`nodes/filter.glsl`、`blur.glsl` | Blender Dilate/Erode、Filter、Blur 合成器節點 | GPL-2.0-or-later |
| `kiasecut/filters/blender_color_ramp.glsl` | Blender Color Ramp（`colorband.cc`） | GPL-2.0-or-later |
| `kiasecut/filters/nodes/tex_*.glsl` | Blender 貼圖節點（含對應 socket、設定與 shader 程式碼） | GPL-2.0-or-later |
| `kiasecut/filters/nodes/*.glsl`（`picture.glsl`、`tex_*.glsl` 除外）、`posterize.glsl`、`invert.glsl` | 對照 Blender 5.2 重新實作的同名合成器節點（Math、Mix、Map Range、Vector Math、Value、Switch 等） | GPL-2.0-or-later |
| `kiasecut/nodemenu.py` | Blender 合成器 Add 選單的版面配置 | GPL-2.0-or-later |
| `kiasecut/filters/blender_sensor_noise.glsl` | Blender Studio Essentials 資產的 Sensor Noise 節點群組 | CC0（公眾領域） |
| `kiasecut/filters/blender_vignette.glsl`、`nodes/rounded_square_mask.glsl` | Blender Studio Essentials 資產的 Vignette、Rounded Square Mask 節點群組 | CC0（公眾領域） |

以上皆以 `compositor_to_hyprshade.py` 匯出或直接參考 Blender shader 後手動改寫，各檔案開頭皆標註來源的
Blender 檔案。GPL-2.0-or-later 的程式碼可在 GPL-3.0 下使用，KiaseCut 即以此方式收錄。
完整授權文字見 [`LICENSES/`](LICENSES/)（`GPL-2.0-or-later.txt`、`CC0-1.0.txt`、`CC-BY-4.0.txt`；
KiaseCut 本身的授權見 `LICENSE`）。Blender：<https://www.blender.org>，原始碼於
<https://projects.blender.org/blender/blender>，© Blender Authors。

完整的第三方授權清單（含授權全文）見 [`THIRD-PARTY-NOTICES.md`](THIRD-PARTY-NOTICES.md)。

**使用但未隨附**：PySide6 / Qt（LGPL-3.0）、MLT（LGPL-2.1）、FFmpeg（依編譯選項為 LGPL 或 GPL）、
numpy（BSD）、Pillow（MIT-CMU）、moderngl（MIT）、pyclipper（MIT；內含的 Clipper 函式庫為
BSL-1.0）、onnxruntime（MIT；用於執行 AI 去背模型）。透過 `build_exec.bat --bundle-mlt`
產生的執行檔會額外內含 Kdenlive 的 MLT、Qt 與 FFmpeg，相關授權請見其 `share/` 目錄。
