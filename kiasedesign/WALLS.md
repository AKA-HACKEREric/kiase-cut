# KiaseDesign 骨架：撞牆清單

這是一個**實驗**，不是產品。用 KiaseCut 現有的 UI kit 拼出一個只有外殼的 KiaseDesign（像 Lunacy 的向量設計程式），
看看 kit 一離開 KiaseCut 會在哪裡壞掉。這份清單就是之後從 `kiasecut/ui/main_window.py`（約 10k 行）抽出
「editing session（編輯階段）」和「canvas interaction（畫布互動）」兩層時的計畫依據。

版面照使用者實際在用的 **Lunacy v15**（只照版面和行為；圖示、顏色、名稱是我們自己的）。

```bash
python -m kiasedesign
```

```bash
QT_QPA_PLATFORM=offscreen python -m kiasedesign --shot kiasedesign/shots
```

## 骨架有什麼

| 檔案 | 內容 |
|---|---|
| `window.py` | 視窗：畫布鋪滿整個視窗，圖示列、側面板、工具列、情境工具列、右側面板都是浮在畫布上的「卡片」；文件分頁；工具；縮放 / 符合；淺色 / 深色。節點編輯器是 KiaseCut 的 dock：預設浮動，可以拖回主視窗停靠。 |
| `topbar.py` | 上方列：選單（檔案 編輯 圖層 文字 檢視 說明）、首頁按鈕、文件分頁（× 關閉、+ 新文件、Ctrl+Tab）、預覽、更多選項（尺規、格線…）、縮放 % 選單、淺色 / 深色。 |
| `rail.py` | 最左邊的圖示列（圖層 Alt+1、元件 Alt+2、樣式／變數 Alt+3）和它打開的側面板（一次一個、再按一次收起、預設收起、寬度可拖）。圖層頁 = 頁面下拉 + 搜尋 + KiaseCut 的 `LayerPanel`。 |
| `toolcard.py` | 直立工具列：一組一個按鈕，右下角小三角形的按鈕有往右展開的工具列；同一個鍵再按一次換到同組下一個工具；Esc 回選取。 |
| `context.py` | 情境工具列：畫布上方中間，有選取時才出現；布林運算下拉（Ctrl+Shift+U / P / I / X）、拼合、建立元件、編輯路徑。 |
| `props.py` | 右側面板：一張張小卡片疊起來（設計 / 匯出分頁自己一張卡片），高度跟著內容、超過視窗才捲動。沒選東西：平台、工作區；選畫板（點畫板名稱）：對齊 / 分佈、自訂尺寸預設、X Y＋翻轉、W H＋長寬比鎖、旋轉 / 圓角、剪輯內容，再來是自動佈局、圖層、填色、邊框、選取範圍、效果、佈局指南；選圖層：同上但沒有尺寸預設與剪輯內容，多一張收起的約束條件。效果卡片裡是 KiaseCut 的整個效果面板。匯出：圖層資訊、匯出列（倍率、後綴、格式）、CSS。 |
| `colorpicker.py` | Lunacy 式顏色選擇器：填色類型、飽和度 / 明度方塊、滴管、色相、不透明度、格式（Hex / RGB / HSL / HSB）＋數值＋%、建立顏色變數。 |
| `prefs.py` | KiaseDesign 自己的設定（最近的檔案、上次用的資料夾：`QSettings("KiaseDesign", "KiaseDesign")`）；使用者自己的 KiaseCut 設定：使用習慣、按鍵行為（沒選過就用 Lunacy / Figma 預設）、快速鍵（KiaseDesign 的指令登記進 KiaseCut 的快速鍵表，預設鍵是 Lunacy 的）；偏好設定對話框。 |
| `options.py` | KiaseDesign 自己的偏好設定（存在 `QSettings("KiaseDesign", "KiaseDesign")` 的 `design/…`）：微調與吸附（方向鍵距離、吸附到物件／像素／參考線／格線、吸附距離、智慧參考線）、格線與參考線（間距、顏色、像素格線從幾 %）、新文件（畫板尺寸、填色、工作區顏色、文字工具字型、記住尺規／格線）、介面（語言、介面縮放、開啟時重開上次的檔案）。設定對話框是 KiaseCut 的，KiaseDesign 的頁用 `extra_pages` 加在前面，KiaseCut 自己的對話框不會有。 |
| `canvas.py` | KiaseCut 的 `Preview` 當靜態畫布，**顯示整頁**（每個畫板在自己的位置＋暫存區）：**用函式庫的畫布互動層 `kiasecut/ui/canvas.py`**（`SessionCanvas` 接 session）。Preview 編輯的是 session「打開的那一層」（最後點到的畫板或暫存區），它的圖由 `LevelSource`（`StaticFrameSource`）畫；其他層由 `LevelPictures` 畫（`plan(kid)` 這一層看得到哪一塊、多少 px，`picture(kid)` 畫出來，`paint(p, kid)` 貼到它現在的位置；只畫看得到的），透過 Preview 的 `paint_under` / `paint_over` 疊上去。`Canvas` 管頁面 ↔ 視窗座標、點到哪一層就打開哪一層（畫面不動）、畫板名稱 / 控制點 / 畫板工具。Lunacy 的畫布操作（空白鍵 / 手、右鍵平移、滾輪縮放、縮放工具、文字工具點一下）是函式庫的 `Navigation`。 |
| `session.py` | KiaseDesign 的 editing session：**繼承函式庫的 `kiasecut/session.py`**（文件、undo / redo、打開的層級、選取模型都是函式庫的），自己只加頁面、一頁的畫板與暫存區（打開的層、畫板的新增 / 刪除 / 複製 / 移動 / 改大小 / 改名 / 排序、圖層跟著落點換層）、選到畫板本身、凍結的影格（見牆 2、3、4、10）。 |
| `document.py` | 文件模型（新增 / 開啟 / 儲存用的就是它）：頁面、畫板（靜態複合片段）、暫存區、畫板在頁面上的位置與操作（`new_artboard`、`delete_artboard`、`duplicate_artboard`、`move_artboard`、`resize_artboard`、`order_artboards`、`move_layers`：圖層換層時位置和大小不變、id 不變）、凍結的影格、畫板的圖片（`picture`、`preview`）、快取資料夾；`new()` 是空白文件，`demo()` 是測試與截圖用的範例文件（畫板 1 1280×840：背景、矩形、橢圓、文字、群組〔星形帶節點效果＋徽章〕、路徑運算群組〔方形減圓〕），程式啟動時不會開它。核心：不載入 QtWidgets。 |
| `kdesign.py` | `.kdesign` 檔：zip 容器（`manifest.json`、`document.json`、`assets/` 用 sha256 命名且不壓縮、`preview.png`）。`read()` / `write()`；版本規則用 KiaseCut 的（`project.Rule`）；寫入是原子的。格式說明在檔案開頭。核心：不載入 QtWidgets。 |
| `clipboard.py` | 複製 / 貼上（純資料，沒有視窗）：圖層（貼在原本畫板裡的位置；放不下就置中；暫存區用頁面座標；貼在滑鼠位置；貼進群組、貼在選取圖層上面）、畫板（整個帶走，貼在其他畫板右邊）、元件跨文件（對方沒有就帶本體和變體組，有就共用、不覆蓋；用圖層 id 認元件，因為 compound id 每個文件各自編號）、複製樣式 / 貼上樣式。 |
| `sysclip.py`、`pastein.py` | 系統剪貼簿：Ctrl+C 同時放自己的格式（`application/x-kiase-layers`，JSON）、PNG（@1x）和 SVG（後兩個等別的程式要才畫）；最後複製的東西贏。從別的程式貼進來：圖片變圖片圖層、SVG 拆成可編輯的路徑（做不成形狀的部分是一張 SVG 圖片）、文字變文字圖層、檔案同樣處理。 |
| `home.py` | 首頁分頁：新增、開啟…、最近的檔案（附 `preview.png` 縮圖）。 |
| `cards.py`、`app.py`、`shots.py`、`qa.py` | 卡片、啟動、離屏截圖、介面檢查。 |

能用的：KiaseCut 的全部內建效果（效果欄位、節點效果、路徑效果）與「套用至背景」「隱藏本體」、匯出 PNG / JPG / WEBP / SVG（SVG 只有內建形狀）、
顏色變數、畫板尺寸 / 填色 / 剪輯內容、使用者的快速鍵 / 按鍵行為 / 使用習慣，以及：選取在畫布 / 圖層 / 右側面板同步、移動 undo / redo、右側面板改數值、路徑運算（情境工具列與選單）、矩形 / 直線 /
箭頭 / 橢圓 / 三角形 / 多邊形 / 星形工具、鋼筆、文字工具、縮放工具、手、多文件分頁（各自的選取與 undo）、多頁面、圖層搜尋、
節點編輯器顯示選取物件的節點圖、`.kdesign` 檔（新增 / 開啟 / 儲存 / 另存新檔、未儲存標記、關閉前詢問、首頁的最近檔案、命令列開檔）。
測試：`tests/test_kiasedesign_skeleton.py`（38 個）、`tests/test_kdesign_format.py`、`tests/test_kdesign_window.py`、`tests/test_kdesign_artboards.py`（畫板）。

## 第三輪（使用者的修改清單）

| # | 要求 | 狀態 |
|---|---|---|
| 1 | 圖示列只到最後一個圖示 | 完成（`IconRail.sizeHint`） |
| 2 | 圖示列左邊有被擠住的文字 | **離屏重現不出來**；唯一有「鋼筆 / 鉛筆」字樣的是工具列的展開列（舊版是 `Qt.Popup` 視窗、有文字）。已改成視窗裡的子元件、只有圖示、關閉就刪掉；測試檢查圖示列左邊沒有任何元件。需要使用者在桌面上確認（見下方「沒辦法驗證的」） |
| 3 | 圖層面板高度可拖、最小 = 圖示列、預設剛好放下內容 | 完成（下緣可拖） |
| 4 | 眼睛 / 鎖圖示、群組只有一個箭頭、名稱太長用「…」 | 完成（填完列表後改 `LayerRow`：牆 12） |
| 5、9 | 右側面板改成一張張小卡片 | 完成；匯出分頁完成。雲端、原型設計沒做（照指示） |
| 6 | 展開列只有圖示 | 完成（名稱和鍵在提示） |
| 7 | 所有卡片都是直角 | 完成 |
| 8 | Lunacy 式顏色選擇器 | 完成，KiaseCut 的選擇器只重用了方塊和棋盤格（牆 16） |
| 10 | 使用者自己的使用習慣、按鍵行為、快速鍵（Lunacy 鍵） | 完成，但都存在 KiaseCut 的設定裡、編輯器裡也看得到 KiaseCut 的指令（牆 9） |
| 11 | 效果的「套用至背景」「隱藏本體」、KiaseCut 全部內建效果 | 完成：效果卡片裡就是 KiaseCut 的效果面板（`EffectsPanel`），新增選單是 KiaseCut 自己的（全部 78 個內建效果＋節點效果＋路徑效果） |

---

## 牆（依重要性排序）

每一面牆：**試了什麼** → **壞在哪**（KiaseCut 才有的假設）→ **骨架怎麼繞過** → **正確的修法在哪一層**
（core、UI kit、editing session、canvas interaction）。

### 1. 面板疊在畫布上：dock 系統做不到　【UI kit：docks.py 的「疊在畫布上」模式】

- **試了什麼**：Lunacy v15 的版面：畫布鋪滿整個視窗，圖示列、側面板、工具列、情境工具列、右側面板都是圓角卡片，浮在畫布上，周圍留空隙。
- **壞在哪**：
  - `ui/docks.py` 的面板只能**並排**（Split）、**分頁**（Group）或**浮動成獨立視窗**（Float）。沒有「疊在另一個面板上面」這種位置。
  - 每個 dock 群組都有標題列（`GroupWidget.title`），沒有選項可以不要；畫布上方不該有「畫布」標題列。
  - Preview 的「全部顯示」（`view_fit`）和縮放以整個元件為準，不知道有一部分被卡片蓋住 → 畫板會跑到卡片底下。
  - 卡片不是 dock，所以不能拖、不會存在版面檔裡，之後 PR #12 的「鎖定版面」也管不到它們。
- **骨架怎麼繞過**：畫布和卡片放在同一個 `Stage` 元件裡，卡片是一般子元件，`relayout()` 手動排位置（`cards.py`、`window.relayout`）。
  `Stage` 本身是 KiaseCut dock 系統裡的一個面板（另一個是節點編輯器），標題列用 `gw.title.hide()` 找出來藏掉。
  「符合 / 100% / 符合寬度」自己算可見區域（`window.visible_rect` / `fit_rect`），用到 Preview 的私有函式（`_rect`、`_fit_size`、`_view_changed`）。
- **正確修法**（UI kit）：`docks.py` 加「疊在畫布上（overlay）」模式：`dockmodel` 多一種節點 `Overlay(group, host, edge, offset)`，
  群組貼在 host 面板（畫布）的某一邊，畫成卡片；拖曳時 DropOverlay 多一組「疊在畫布上」的放置點；存在版面樹裡，
  支援 PR #12 的鎖定版面。`Spec` 可以說某個群組不要標題列。`Panels` 告訴 host 被蓋住的邊距（`covered_insets()`），
  Preview 加 `set_insets()`，讓 `view_fit` / 縮放 % 以沒被蓋住的區域為準。

### 2. 選取狀態住在「時間軸」這個元件裡　【editing session】　✅ 已解（編輯工作階段層）

> **已解**：`kiasecut/session.py` 的 `Selection`（只用 QtCore）是獨立的選取模型（ids、primary、`changed` 訊號、`set` / `clear` / `prune`）。
> KiaseCut 的 `Timeline` 的 `selected_id` / `selected_ids` 現在就是 session 的 `Selection` 的欄位（`Timeline(selection=...)`），
> KiaseDesign 的畫布、圖層、右側面板直接看同一個 `Selection`；`DesignSession` 不再自己存選取。
> 還沒做：KiaseCut 的 Preview / LayerPanel / Inspector 仍由 MainWindow 的 `refresh_inspector()` 轉發（為了零行為改變，沒有改成各自接 `changed`）；鎖定過濾還在 `Timeline.set_selection`。

- **試了什麼**：畫布點一個形狀，圖層面板和右側面板跟著選到它；文件分頁各自記得自己的選取。
- **壞在哪**：KiaseCut 沒有獨立的選取模型。選取是 `Timeline` 元件自己的屬性（`timeline.selected_id`、`selected_ids`、
  `set_selection()`、`select()`、`selected_clips_primary_first()`）。`Preview.selectionPicked` 和 `LayerPanel.selectionPicked`
  都是由 MainWindow 轉給 `self.timeline.set_selection(...)`，再由 `refresh_inspector()` 從 timeline 讀回來發給 preview、
  inspector、layers。編輯後清掉已經不存在的片段（`after_edit()`）也是問 timeline。KiaseDesign 沒有時間軸 → 沒有選取。
- **骨架怎麼繞過**：`DesignSession.select / selected_clips / _prune` 重寫一份；每個文件分頁一個 session，所以切換分頁時選取自然各自保留。
  「群組裡的物件被選到時，圖層列表把群組打開」（KiaseCut 的 `pick_in_group` 是打開**時間軸**的群組）在 `window.refresh()` 重寫。
- **正確修法**：editing session 層放一個只用 QtCore 的 `Selection`（ids、primary、打開的群組、鎖定過濾），
  Timeline、LayerPanel、Preview、右側面板都只是它的 view。

### 3. 「做一次編輯」的流程全在 MainWindow；MainWindow 一次只有一個專案　【editing session】　✅ 大部分已解（編輯工作階段層）

> **已解**：`kiasecut/session.py` 的 `Session(proj, path_ids)`：`proj`、`history`、`path_ids`、`container()`、`view()`、`editing_static()`、`open_kid()`、
> `run()`（經過 undo 歷史；靜態層級 `flatten_static`；複合片段跟著內容變長）、`apply()`、`undo()` / `redo()`、`keep_level()`，訊號 `projectChanged` / `levelChanged` / `edited`。
> 一個視窗可以有很多個 session（KiaseDesign 每個文件分頁一個）。KiaseCut 的 `MainWindow.proj` / `history` / `path_ids` 是 `self.session` 的屬性，
> `container()` / `view()` / `editing_static()` / `open_kid()` / `_do()` / `do_undo()` / `do_redo()` / `after_edit()` 的層級檢查都委派給它；`walk_path`、`OPEN_PREFIX` 搬到 session（main_window 照樣匯出）。
> 還在 MainWindow：編輯失敗的狀態列訊息、`after_edit()` 重新整理每個 view、live 數值（`sync`）；全域狀態（`edit.ROOTS`、`gpu.enabled`、`preview.SURROUND`、Inspector 類別屬性、節點 `CLIPBOARD`）沒動。

- **試了什麼**：移動、改數值、群組、路徑運算、新增頁面都要能 undo；多個文件分頁。
- **壞在哪**：`edit.History`（core）本身可以直接用，**但**「編輯 → 靜態複合片段要 `flatten_static` → 失敗時狀態列訊息 →
  重新整理每個 view → 選取保持有效」這條路是 `MainWindow.apply / apply_root / _do / after_edit`；「現在打開的是哪一層」
  是 `path_ids` / `container()` / `view()` / `editing_static()`。這些全部綁在 window 物件上，而且一個 MainWindow 只有一個
  `self.proj`（它的分頁是同一個專案裡的時間線）。kit 裡還有跨文件共用的全域狀態：`edit.ROOTS`、`gpu.enabled`、
  `preview.SURROUND`、`Inspector` 的類別屬性、節點編輯器的 `CLIPBOARD`。
- **骨架怎麼繞過**：`DesignSession.apply / apply_root / undo / redo / view / level` 抄了需要的部分；每個分頁一個
  `Document`（session ＋ 自己的 Preview），共用的面板（圖層、右側面板、情境工具列、節點編輯器）切換分頁時改看前面那份。
- **正確修法**：editing session 層的 `Session(root, path)`：`apply()`、`undo()`、`redo()`、`container()`、`view()`、`changed`；
  一個視窗可以有很多個 session。MainWindow 改成委派給它；全域狀態改成 session 或 canvas 的屬性。

### 4. Preview 自己不畫圖：要有 Player / worker 和 MainWindow.snapshot　【canvas interaction + editing session】　✅ 大部分已解（畫布互動層）

> **已解**：`kiasecut/ui/canvas.py` 的 `FrameSource`（跟著 `renderWidth` 畫、`request()` 重畫、`show_image` 推給 Preview）與 `StaticFrameSource`
> （core 的 CPU renderer、同步、margin 透明、`under(painter, 畫布範圍)` 鉤子畫層級自己的底色 / 剪輯）；拖曳中的暫時數值搬到 editing session
> （`Session.set_live / live / liveChanged / shown_view`，編輯成功時清掉）；`SessionCanvas` 把 Preview 和 session 接起來（場景、選取、拖曳 → 一次編輯、畫布上打字）。
> 還沒做：KiaseCut 的 FrameSource 就是它的 Player（背景執行緒、GPU 貼圖、`MainWindow.on_frame / on_texture / set_render_width`），為了零行為改變沒有包成 `FrameSource`；
> KiaseCut 的 live 數值還是 `livesync`；`gpu.enabled` 仍是全域（`StaticFrameSource` 畫的時候暫時關掉）。

- **試了什麼**：把 `ui/preview.py` 的 `Preview` 當靜態畫布，不要時間軸、不要播放頭。
- **壞在哪**：
  - `Preview` 只負責「顯示一張圖 + 畫控制點 + 發訊號」；圖是 KiaseCut 的 `Player`（`ui/player.py`）的背景執行緒從
    `MainWindow.snapshot()` 畫出來再推過來的。沒有 player 就是黑的。
  - 圖要帶 `"margin"` 文字（畫布外面畫了多少），要跟著 `renderWidth` / `regionChanged` 重畫，這些約定只寫在 player 裡。
  - 影片的畫布外是黑的（`clear_under` 會在最後墊黑）；設計 app 的畫板外應該是工作區的顏色，畫板本身要有底色。
  - 拖曳中的數值要先套進畫面：KiaseCut 是 `MainWindow.sync.holds`（`livesync.py`）在 `snapshot()` 時套上去。
  - GPU 路徑要 player 的 GL context；`gpu.enabled` 是全域開關。
- **骨架怎麼繞過**：`canvas.py` 同步用 `render.Renderer`（CPU、透明底）照 `renderWidth` 的大小畫，自己在畫板範圍墊白色、
  加 margin；拖曳中的數值由 `DesignSession.shown_view()` 深拷貝畫板再套上去。畫的時候暫時把 `gpu.enabled` 關掉。
- **正確修法**：canvas interaction 層定義「畫面來源」介面（`FrameSource`：要畫什麼、多大、margin / region、畫布外要不要墊黑），
  KiaseCut 給 player 版、KiaseDesign 給同步靜態版。拖曳中的暫時數值（holds）和 snapshot 搬到 editing session。

### 5. 屬性面板排不成 Lunacy 的樣子，而且處處假設有時間　【UI kit】

- **試了什麼**：先用 `ui/inspector.py` 的 `Inspector`（第一版就是用它）；Lunacy v15 的右側面板要的是固定順序的區段：
  對齊 / 分佈 → X Y W H、翻轉、長寬比鎖 → 旋轉、圓角 → 約束 → 元件 → 樣式 → 不透明度 / 混合 → 填色 → 邊框 → 效果，
  每個區段標題右邊有 ＋ 或箭頭；沒選東西時是平台、工作區。
- **壞在哪**：
  - Inspector 的列、順序、分類（`CatForm` 的「參數 / 形變 / 外觀」分頁）都寫死在 `_build()` 裡，app 不能選要哪些區段、什麼順序。
  - 最上面固定有「開始」「長度」（靜態圖層只有一格長：顯示 0.03 秒）；每一列都有 ◆ 關鍵幀按鈕和「關鍵幀 / 曲線」區段；
    什麼都沒選時寫「在時間軸上選一個片段」；`show_clips()` 一定要播放頭時間和 fps；狀態放在類別上（兩個 app 會共用）。
  - 沒有 X / Y / W / H（KiaseCut 存的是中心點的半畫布單位和縮放）；「沒選東西時顯示什麼」不能換。
  - 56 個訊號，每個都要 window 接一段 glue。
- **骨架怎麼繞過**：自己做一疊小卡片（`props.py`）。重用 kit 的零件：`inspector.SpinBox`（可拖曳改值的數字欄）、
  `preview.Box`（算 X / Y / W / H）、`edit.set_param`，以及**整個 `EffectsPanel`**（效果卡片的內容）。
- **EffectsPanel 能放進卡片，但有縫**：它要求 300 px 的最小寬度（KiaseCut 側面板的寬）→ 骨架把它設成 0；它的「＋ 新增效果」和
  「視覺 / 路徑」分頁在另一個元件 `header` 裡（KiaseCut 的 MainWindow 把它放在捲動區外面）→ 骨架把按鈕搬到卡片標題、分頁搬到卡片裡；
  它有 35 個訊號，KiaseCut 的 MainWindow 接了 30 多個（骨架接了 15 個，`effectDropped` / 拖放、VFX Node 存檔、預設檔、自訂效果檔沒接）；◆ 關鍵幀還在。
  它的 sizeHint 在 `show_clips()` 之前是 48 px，所以卡片疊的高度要等它填好再量一次。
  **有效果時它至少要 350 px 寬**（一列放標籤、數字欄、◆、「使用遮罩」），比 Lunacy 的右側面板寬；擠窄時它不換行也不截斷，數字欄的開頭和效果名稱直接被切掉
  （第四輪 QA 看到的）→ 骨架讓右側面板在選取有效果時變寬到它要的寬度（最多視窗的三分之一），沒效果時是 300 px。
  正確修法：EffectsPanel 的參數列在窄的時候改成兩行（標籤一行、欄位一行），效果名稱用 elide。
- **正確修法**（UI kit）：Inspector 拆成「區段」元件（形變、外觀、文字、素材參數、效果…），app 用一份清單決定要哪些、什麼順序；
  時間 / 關鍵幀是一個開關（`features={"time": False, "keys": False}`）；X / Y / W / H 的換算放到 core（`Box` 的那套搬出 preview）；
  數值寫入的 glue（批量、中心點換算）搬到 editing session。

### 6. 形狀是「圖片檔」，建立形狀的步驟在 MainWindow；只能有一個填色　【core】

- **試了什麼**：文件裡、形狀工具、鋼筆建立形狀；右側面板的填色 / 邊框。
- **壞在哪**：內建形狀 = 一個 image 片段 + `assets.store()` 寫到**專案資料夾** `Media/.內建素材` 的 SVG 檔 + MainWindow 事後補上
  `c["asset"] = params` + 把畫布像素換成 transform 單位（`on_shape_drawn`、`place_asset`、`new_asset`、`store_asset`、
  `add_path_clips`）。KiaseDesign 沒有專案資料夾。單位不一致：形狀尺寸是畫布 px，文字大小是畫面高度的百分比，
  素材顏色是 `#rrggbb` 字串、文字顏色是 `[r, g, b]` 0–1。一個形狀只有一個填色、一個外框（Lunacy 是清單，可以 ＋ 好幾個）。
  形狀在屬性面板的「類型」是「圖片」。
- **骨架怎麼繞過**：SVG 寫到 KiaseDesign 的快取資料夾（`document.media_dir()`），存檔時跟其他圖片一起用雜湊放進 `.kdesign` 的 `assets/`；建立形狀的 glue 抄了三處；顏色在面板裡兩種格式各自換算；填色 / 邊框的 ＋ 只是打開那唯一的一個。
- **正確修法**（core）：`edit.add_shape(level, params, rect=None)` / `edit.add_path(level, parts, color)` 不需要檔案（renderer 本來就照
  `asset` 參數畫）；單位統一；填色 / 外框變成清單（`fills: [...]`、`strokes: [...]`）。

### 7. 靜態 = 只有 t=0 那一格：沒辦法「凍結在選定的影格」　【core】

- **試了什麼**：KiaseDesign 是靜態的，會隨時間變的效果要停在使用者選的影格。
- **壞在哪**：`edit.flatten_static()` 把靜態複合片段裡每個圖層都設成從 0 開始、長一格。實測第 0 格有畫面、第 1 格和第 30 格全黑。
- **骨架怎麼繞過**：`DesignSession.frame_us` 固定 0。
- **正確修法**（core）：靜態層級一個「設計時間」（例如 `compound["still_at_us"]`），renderer 用它當每個圖層的片段內時間。

### 8. 工具：ToolStrip 綁死 MainWindow；Preview 沒有手、縮放、文字工具，滾輪的意思是 KiaseCut 的設定　【canvas interaction】　✅ 大部分已解（畫布互動層）

> **已解**：`kiasecut/ui/canvas.py` 的 `Tools`（目前工具、`set / key / next_in_group`、形狀 / 鋼筆的開始與結束、畫完回選取、V 回選取、游標、`changed` 訊號；
> app 給工具群組和「能不能用」）與 `Navigation`（手、空白鍵、右鍵平移、滾輪縮放開關、縮放工具、文字工具點一下 → `textAt`）。Preview 有公開的
> `zoom_percent()` / `set_zoom_percent(p, within)` / `fit_canvas_rect(l, r, t, b, within)` / `centre_on()` / `canvas_rect()` / `to_canvas()` / `view_changed()` / `selection_rect()`，
> `within` 是沒被卡片蓋住的區域（牆 1 的一半）。KiaseDesign 的 `ToolCard` 跟著 `Tools.changed`，不再碰 Preview 的私有函式。
> 還沒做：KiaseCut 的 `ToolStrip` / `select_tool` / `toggle_pen` 沒有改成用 `Tools`（零行為改變）；快速鍵登錄表仍只有一張。

- **試了什麼**：Lunacy 的直立工具列（6 組、往右展開、同鍵循環、Esc 回選取）和畫布操作（滾輪捲動、Shift 橫捲、Ctrl 縮放、
  空白鍵 / 中鍵平移、右鍵平移、滾輪縮放開關、縮放 % 選單）。
- **壞在哪**：
  - `ToolStrip(win)` 直接讀 `win.pen_btn`、`win.guides_btn`、`win.overflow_btn`、`win.mask_panel`、`win.do_text`、`win.settings()`…；
    工具的邏輯（`select_tool`、`toggle_pen`、`on_shape_drawn`、`on_pen_finished`、`path_boolean`）在 MainWindow。
  - Preview 有形狀工具和鋼筆，但沒有手、縮放工具，文字只能從按鈕加在中間；空白鍵拖曳不會平移。
  - 滾輪是縮放還是捲動，由 KiaseCut 的「按鍵行為」設定決定（`mousebind.pick("preview", …)`），app 不能自己定。
  - 縮放 % 沒有公開的 API：Preview 的 `zoom` 是「1 = 剛好放進元件」，要換算成 % 得用私有的 `_rect()` / `_fit_size()`。
  - Preview 的快速鍵（V、P…）是 KiaseCut 的登錄表，和 app 自己的鍵會撞。
- **骨架怎麼繞過**：自己寫 `toolcard.ToolCard`；滾輪交給 Preview 自己（照使用者的按鍵行為；沒選過就用 KiaseCut 內建的
  「Lunacy / Figma」預設，`prefs.load`），`canvas.Navigator` 只管「滾輪縮放」開關、空白鍵 / 手、右鍵平移、縮放工具、文字工具；
  縮放 % 用私有函式算。展開列原本是 `Qt.Popup` 視窗：offscreen 下 Qt 會自己把它關掉，Wayland 上位置由系統決定 →
  改成視窗裡的子元件（`cards.Floating`，牆 16）。未做的工具（滴管、畫板、切圖、鉛筆、圖片）放著但停用。
- **正確修法**（canvas interaction）：`Tools` 物件（目前工具、開始 / 結束、結果變成 session 的編輯），ToolStrip 和 ToolCard 都綁它；
  Preview 的導覽（滾輪、平移、縮放 %、符合）變成可設定的 `Navigation` 物件，公開 `zoom_percent()` / `set_zoom_percent()`；
  手 / 縮放 / 文字工具放進 canvas interaction；快速鍵登錄表讓 app 註冊自己的指令。

### 9. 啟動、設定、主題都是 KiaseCut 的；沒有淺色主題　【UI kit】

- **試了什麼**：在 KiaseCut 之外開一個有同樣外觀的程式；右上角淺色 / 深色切換。
- **壞在哪**：
  - 啟動要做的事（`look.apply`、各種 `install()`、語言、縮放）寫在 `main_window.run()` 裡；語言和縮放從 KiaseCut 的設定讀。
  - 設定寫死成 `QSettings("KiaseCut", "KiaseCut")`（`preview._gl_wanted` 在 **import 時**決定 Preview 的基底類別、`node_editor`）；
    `habits.state` 是全域的。KiaseDesign 會讀寫 KiaseCut 的設定。
  - 主題只有內建的深色；`theme.use()` 是整個程式共用的（所有視窗一起變）；要跟著主題變的顏色得用 `theme.bind` 綁模組常數或自己在
    paint 時讀，style sheet 裡的 `@role` 要整份重套（`look.restyle`）。
- **使用者要的「帶入自己的 KiaseCut 設定」**：做到了，正因為設定是共用的。快速鍵：`shortcuts.add_command` 可以登記新指令 →
  KiaseDesign 的 38 個指令用 Lunacy 的鍵當預設、用 `shortcuts.bind` 綁到視窗的動作，使用者的快速鍵組（`keysets.load_active`）照常套上去，
  快速鍵編輯器也改得到。但**登記表只有一張**：KiaseCut 的 150 多個指令也列在編輯器裡、Ctrl+Z 之類會被當成衝突；快速鍵組存在 KiaseCut 的設定裡，
  兩個程式共用。按鍵行為：`mousemap` 已經有「Lunacy / Figma」預設，直接用。使用習慣：`habits.load`。
  偏好設定對話框：`SettingsDialog` 不能只建某幾頁 → 整個建出來、把其他分類藏起來（它要的根資料夾、Library 等參數也要給）；
  `MainWindow.app_root()` 是 window 的方法 → 抄進 `prefs.app_root`。
- **骨架怎麼繞過**：`app.py` 抄了需要的那幾行；設定共用 KiaseCut 的；淺色主題是 `window.LIGHT`（自己定的一組顏色）＋
  `theme.use()` ＋ `look.restyle()`；卡片在 paint 時讀主題色，所以切換時跟著變。
- **正確修法**（UI kit）：`kiasecut.ui.boot(app, settings)`；設定物件由 app 傳入、鍵依 app 分開；快速鍵登錄表分 app（或指令帶 app 標籤，
  編輯器只列這個 app 的）；`SettingsDialog(pages=[...])`；內建一套淺色主題，
  主題可以只套在某個視窗（或至少由 app 決定預設）。

### 10. 模型裡沒有「畫板 / 頁面」、約束、元件庫、共用樣式　【core + canvas interaction】　✅ 畫板的部分已解（畫板區塊）

> **已解**：一頁很多個畫板＋暫存區都顯示在畫布上（`canvas.py`）；畫板工具（A）拖出畫板、常用尺寸、點名稱選取、拖名稱移動、控制點 / W H 改大小、改名、複製、刪除、排序；
> 圖層拖到另一個畫板（或全部畫板外）就換到那一層（一次 undo、id 不變、畫面上位置不變）；圖層面板最上層是畫板。
> 做法：Preview 還是一次只編輯一層（打開的那個畫板或暫存區），其他層是畫在它周圍的圖；所以**選取一次只在一層裡**（不能同時選兩個畫板上的圖層、框選只選打開那一層）。
> 函式庫只加了：`Preview.paint_under / paint_over / canvas_fill / canvas_edge / dim_outside / zoom_range`（預設值 = KiaseCut 原本的樣子）和 `edit.resize_compound(scale=)`。
> 還沒做：畫板的對齊 / 分佈、畫板隱藏 / 鎖定、跨畫板多選、畫板拖曳時即時跟著動（現在是虛線框，放開才動）；約束、元件庫、共用樣式照舊。

- **試了什麼**：頁面下拉（＋ 新增頁面）、畫板名稱和尺寸標在畫板左上角上方、畫板工具、約束、元件、樣式／變數。
- **壞在哪**：KiaseCut 裡一張圖 = 一個靜態複合片段，它的寬高就是「畫板」；沒有「頁面」、也沒有一頁上放好幾個畫板；
  `Preview.set_scene()` 一次只顯示一個層級；層級沒有自己的底色（畫板的白底）；沒有約束（resizing constraints）；
  元件是「靜態元件」（複合片段＋參數），沒有元件庫面板；沒有共用樣式（全局參數架最接近變數）。
- **骨架怎麼繞過**：頁面 = 另一個靜態複合片段，清單放在 `root["pages"]`（新增頁面可以 undo）；一頁一個畫板；點畫板名稱 = 選取畫板
  （`session.artboard_selected`，選取模型沒有「層級本身」這種東西）；畫板的填色、剪輯內容存成複合片段上 KiaseDesign 自己的鍵
  （`design_fill`、`design_fill_on`、`design_clip`），在 `canvas.redraw` 自己畫；畫板的不透明度 / 混合 / 邊框 / 效果 / 旋轉 / 位置停用；
  畫板名稱是疊在 Preview 上的 `QLabel`，跟著 `regionChanged` 移動；白底在 `canvas.redraw` 自己墊；畫板工具、約束、元件、樣式先停用 / 放說明。
- **正確修法**：core 加「頁面」：多個畫板放在頁面座標上，畫板有自己的底色；約束、共用樣式進模型；canvas interaction 讓 Preview
  顯示整頁（多個層級）、畫出畫板名稱，並在畫板之間切換編輯目標。

### 11. 節點編輯器：元件可以用，但 62 段 glue 在 MainWindow；拼合、建立元件也在 MainWindow　【editing session】

- **試了什麼**：浮動的節點編輯器顯示選取物件的節點效果；右側面板「效果」的「節點編輯器…」按鈕；情境工具列的拼合、建立元件。
- **能用的**：`NodeEditor.show_clip()` 直接能用，浮動 / 停靠都正常。
- **壞在哪**：它有 69 個訊號，MainWindow 接了 62 個，而且處理裡有邏輯（`node_clip()`、`fx_each` 批量、`carry()`、VFX data-block、
  `set_media`、節點縮圖要 player）。「拼合」是 `MainWindow.flatten_booleans`，「建立元件」是 `MainWindow.component_kind`。
- **骨架怎麼繞過**：只接了 6 個節點編輯器訊號；拼合、建立元件先停用。
- **正確修法**（editing session）：`NodeGraphController(session)`；`flatten_booleans` / `component_kind` 變成 session 的操作。

### 12. 圖層面板：重用得不錯，但 Lunacy 要的東西要從外面補　【UI kit + editing session】

- **能用的**：`LayerPanel.set_layers(level, selected, primary)` 加上它的訊號就是一個完整的圖層樹（群組展開、類型圖示、眼睛、鎖、拖曳排序）。
- **壞在哪**：
  - 沒有搜尋 / 過濾；路徑運算群組的子圖層前面沒有運算圖示（`LayerRow` 沒有地方放）。
  - 它自己的按鈕列（文字 / 形狀 / 上移 / 下移…）、「轉為元件」、參數清單、標題都是固定的；按鈕列甚至不是屬性（只能用 `findChildren`
    找 `FlowLayout` 藏起來），而且 `set_layers()` 每次都把「轉為元件」和參數清單再顯示出來。
  - 縮圖是 hook：`lp.thumb = MainWindow.layer_thumb`；25 個訊號的處理在 MainWindow；`layers.py` 會 import `ui/timeline.py`。
  - 眼睛和鎖是文字（●／○／🔒／·），不是圖示；群組列有 ▸ / ▾ 按鈕，**又**有群組的類型字元「▾」，看起來像兩個箭頭；名稱不會截斷
    （列尾有一個 stretch 把空間吃掉）。
- **骨架怎麼繞過**：`rail.LayersPage`：頁面下拉、搜尋欄（填完列表後把不符的列藏起來，群組自動展開）、填完後在子圖層的列裡插入運算圖示、
  每次 `set_layers` 後再藏一次；填完後把眼睛 / 鎖換成畫出來的圖示（`cards.drawn_icon`）、群組的類型字元換掉、拿掉列尾的 stretch 讓名字用「…」截斷；
  同步版的縮圖；抄了上移 / 下移 / 群組 / 刪除 / 路徑運算。
- **正確修法**：UI kit：`LayerPanel` 的工具列、元件區、標題做成可選的；加 `set_filter()`；`LayerRow` 加「前綴圖示」的位置、眼睛 / 鎖用圖示、
  群組不要第二個箭頭、名稱用 elide；MIME 常數搬出 timeline.py。editing session：圖層操作（排序、上下移、移入群組）變成 session 的方法。

### 13. Dock 系統的小縫　【UI kit】

- **能用的**：`Spec` 可以給自己的面板、標題、排列；節點編輯器浮動、停靠回去都正常（測試有驗）。
- **小縫**：`dock_back` 把浮動的群組放回視窗邊緣時很窄（節點編輯器的工具列在 1280 寬的視窗裡被切掉）→ 骨架停靠後把比例設成 6:4；
  `Spec.arrange(ident)` 不能描述浮動（排好後再 `float_dock()`、自己設位置）；關窗時 Dock 的訊號打到已刪除的 `Panels`
  （`RuntimeError: Signal source has been deleted`，骨架用 `shutdown()` 繞過）；停靠回去時有 `QStackedWidget` 警告；工具列要
  「橫躺 / 直立」靠 duck typing（`set_lying`）。
- **正確修法**（UI kit）：`arrange` 回傳含浮動的 `Layout`；`Panels` 在 `destroyed` 時斷訊號；工具列介面寫清楚。

### 14. Preview 其他的 KiaseCut 習慣　【canvas interaction】

- ✅ 工作區顏色（畫布外的顏色）原本是模組常數 `preview.SURROUND`：所有 Preview 共用，主題一變就被蓋回去。**已解**：`Preview.surround`（每個畫布自己的，None = 主題的 `SURROUND`）；KiaseDesign 每個文件的畫布各自設。
- 右鍵（`contextRequested`）只發訊號，選單是 window 的；`accept_media` 由 window 設。
- 文字在畫布上直接打字接得起來，但 KiaseCut 版本的 `keep_aligned_edge`、批量沒抄。
- 「預覽更新已停用（CapsLock）」、3D 視角、遮罩模式都還在 Preview 裡，靜態設計 app 用不到但會一起載入。

### 15. kit 的按鈕全部由 `motion.Fader` 代畫，子類別的 paintEvent 不會被呼叫　【UI kit】

- **試了什麼**：工具群組按鈕右下角的小三角形，寫在 `QToolButton` 子類別的 `paintEvent` 裡。
- **壞在哪**：`look.apply()` 之後，每個按鈕都被 `motion.Fader`（event filter）接手：它攔下 `QEvent.Paint` 自己畫，回傳 True，
  所以子類別的 `paintEvent` 永遠不會執行，而且沒有任何錯誤訊息。
- **骨架怎麼繞過**：小三角形改成按鈕裡的子元件（`toolcard.Corner`）。
- **正確修法**（UI kit）：Fader 畫完之後呼叫一個 hook（例如按鈕的 `paint_extra(painter)`），或讓按鈕可以標記「自己畫」而不被接手。

### 16. 彈出的東西：`Qt.Popup` 視窗靠不住，KiaseCut 的 `inplace.Overlay` 是模態的；顏色選擇器排不成 Lunacy 的　【UI kit】

- **試了什麼**：工具列的展開列、顏色選擇器。
- **壞在哪**：
  - `Qt.Popup` 是另一個視窗：位置用全域座標算（Wayland 上由系統決定），offscreen 下 Qt 會在事件迴圈裡自己把它關掉。
  - KiaseCut 自己的彈出框（`inplace.Overlay`，顏色選擇器用的）是視窗裡的子元件，但 `run()` 是模態的（自己跑一個事件迴圈等它關掉）。
  - KiaseCut 的 `ColorPopup` 是固定的排法（預設色、最近用過、方塊＋直立色相條、透明度、hex），沒有填色類型、色相條只能直立（`_Field("h")`）、
    沒有格式選單。
  - 「建立顏色變數」：最接近的是全局參數架（`edit.add_rack_param`，種類 color），但名稱只能是運算式名稱（英文、數字、_），而且填色還不能綁到它
    （要透過屬性運算式）。角度、菱形漸變 KiaseCut 沒有。
- **骨架怎麼繞過**：`cards.Floating`：非模態、視窗裡的子元件、點外面或 Esc 關掉並刪除。`colorpicker.ColorPicker` 自己排，重用 `colorpick._Field`
  （方塊）和 `_checker`（棋盤格）；顏色變數叫 color1、color2…；角度 / 菱形停用；圖片填色用 `fill_type = image` ＋ 選檔。
- **位置**：Lunacy 的選擇器開在右側面板的左邊、絕不蓋住面板。第三輪的版本開在色塊下面、往左對齊，結果蓋住了右側卡片（使用者看到的）→
  `cards.Floating.place_beside`：開在指定元件（右側面板）的左邊、上緣對齊色塊、超出視窗底就往上移、左邊放不下就翻到右邊；測試從每個色塊、兩種視窗大小檢查。
  方塊原本是固定 230 px、色相 / 不透明度條比它寬 → 全部用同一個寬度（`colorpicker.WIDTH`）。
- **正確修法**（UI kit）：`inplace.Overlay` 加非模態用法、加「開在某個元件旁邊」的定位；`ColorPopup` 拆成零件（方塊、色相條可橫可直、透明度、格式欄、填色類型列）讓 app 自己排；
  顏色變數：全局參數架加「顏色樣式」並能直接綁到填色（core）。

### 17. 匯出：KiaseCut 的匯出是影片的　【core】

- **試了什麼**：Lunacy 的匯出卡片（倍率、後綴、格式）、CSS。
- **壞在哪**：KiaseCut 的匯出（`renderexport`）是整段影片 / 圖片序列；沒有「一個圖層各自匯出、裁到它的範圍」；SVG 只有內建形狀有（`assets.svg`），
  文字、群組、畫板沒有向量輸出。
- **骨架怎麼繞過**：`window.export_files`：每個圖層單獨畫一張、裁到它的外框；PNG / JPG / WEBP 用 `QImage.save`；SVG 只寫內建形狀；CSS 自己組。
- **正確修法**（core）：`renderexport` 加「單一圖層 / 範圍」的靜態匯出；向量輸出（SVG / PDF）走 `render` 的路徑（`clip_outline` 已經有外框）。
- **2026-12-13**：SVG / PDF 改成 `kiasedesign/vectorout.py`：形狀用它自己的 SVG（`assets.svg`，算圖也是從這裡來），文字和布林群組用外框，
  群組和元件實例往裡走；不能保持向量的圖層（效果、遮罩、混合模式、邊緣淡出…）照畫布畫成點陣圖，匯出前列出來、選 DPI（`rasterdialog.py`）。
  還沒做：漸層填色以外的文字樣式、遮罩保持向量、PDF 裡可以選取的文字（現在文字是外框）。

---

## 第四輪：介面檢查（`python -m kiasedesign.qa`）

`kiasedesign/qa.py` 把每個面板、卡片、展開列、彈出框、分頁都走一遍（圖示列三頁、右側面板的「沒選 / 畫板 / 形狀 / 文字 / 群組 / 布林 / 兩個以上」、
匯出、加了效果、顏色選擇器從每個色塊、四個展開列、節點編輯器浮動 / 停靠、偏好設定三頁），在 1600×960 和 1280×720 各拍一張，並檢查卡片互相重疊、
彈出框蓋到右側面板或超出視窗、卡片跑出畫布區。截圖總表：`shots/qa-1600x960.png`、`shots/qa-1280x720.png`。修好的：

1. 顏色選擇器的方塊比色相 / 不透明度條窄 → 同一個寬度。
2. 顏色選擇器蓋住右側卡片 → 開在右側面板左邊、留在視窗內（新測試）。
3. 星形下面的深色長方形：不是殘留的元件，是範例文件裡的「Badge」圖層（#222222 的長方形），看起來像殘留物 → 改成黃色圓角膠囊。
4. 效果卡片裡的文字 / 欄位被切掉 → 原因是 KiaseCut 的效果面板有效果時要 350 px（牆 5）；右側面板在有效果時變寬。
5. 對齊列的分佈按鈕：原本是文字字元（很小、看起來像停用）→ 改成畫出來的圖示，選兩個以上就能按（新測試）。
6. 畫板的右側卡片比欄寬（尺寸預設的長名稱撐開下拉選單）→ 下拉選單不再用最長的項目決定寬度（新測試）。
7. 群組 / 布林群組顯示了不存在的白色填色 / 0 寬邊框 → 改成說明文字。
8. 節點編輯器停靠回去時太窄 → 停靠後給它四成寬度。

## 沒辦法驗證的（這個環境沒有桌面）

- **牆 2 那串被擠住的文字**：offscreen 在 1000×700、1280×720、1600×960、1920×1080、150% 縮放都重現不出來，視窗裡圖示列左邊沒有任何元件（測試有檢查）。
  推測是舊版 `Qt.Popup` 的展開列（唯一有「鋼筆 / 鉛筆」字的元件）；已改。請在桌面上確認。
- Preview 在真的桌面上是 `QOpenGLWidget`（offscreen 是一般元件）：卡片疊在 GL 元件上的效果、滴管抓 GL 畫面的顏色（用的是 `window.grab()`）。
- 偏好設定按「確定」會寫進使用者真正的 KiaseCut 設定（測試只開對話框，不按確定）。
- 快速鍵、按鍵行為讀的是使用者真正的設定；CI 的乾淨環境裡是預設值。
- 拖曳面板寬度 / 高度、展開列「按住」打開，都只用訊號測，沒有真的拖滑鼠。

## 直接重用、沒有撞牆的

- **core**：`edit.History`（undo / redo）、`edit.make_group`、`set_group_boolean`、`set_param`、`pivot_value`、`set_layer_order`、
  `set_track_flag`、`delete_many`、`add_text`、`add_effect`、`remove_effect`、`set_effect_enabled`、`add_compound`、節點圖的 `edit.*`、
  `assets.make / store / item / path_params`、`library.place_item`、`render.Renderer`（不開視窗也能畫、透明底）、`fx.label`。
- **UI kit**：`look.apply` + `theme`（一行就有整套外觀；`theme.use` + `look.restyle` 就能換主題）、`docks.Panels` / `Spec` / `dockmodel`、
  `LayerPanel.set_layers`、`EffectsPanel`（整個）、`inspector.SpinBox`、`colorpick._Field`、`preview.Box`、`shortcuts.add_command / bind`、
  `keysets.load_active`、`mousemap`（含 Lunacy 預設）、`habits`、`SettingsDialog` 的三頁、`Preview` 的選取 / 控制點 / 拖曳 / 對齊 /
  分佈 / 形狀工具 / 鋼筆（全部用訊號講話）、`NodeEditor.show_clip`、`icons.icon`（含 `shape:<key>`）、`pentool.OPS`、`i18n.tr`。
- 沒有建立、也不需要：`MainWindow`、`Timeline` 元件、`Player`、`Inspector`（換成自己的薄面板）。

## 抄了 / 重寫了 main_window.py 的哪些 glue

| 骨架裡 | 對應 main_window.py | 牆 |
|---|---|---|
| ~~`DesignSession.select / selected_clips / _prune`~~ → `session.Selection`、`Session.selected_clips / prune_selection`（函式庫） | `timeline.set_selection`、`refresh_inspector`、`after_edit` | 2 ✅ |
| ~~`DesignSession.apply / apply_root / undo / redo / view / level`~~ → `Session.run / apply / undo / redo / view / container`（函式庫）；骨架只剩頁面、畫板選取、`Document` | `apply`、`apply_root`、`_do`、`after_edit`、`view`、`container` | 3 ✅ |
| ~~`DesignSession.set_live / shown_view`、`Canvas.redraw`~~ → `Session.set_live / shown_view`、`ui.canvas.StaticFrameSource`（函式庫）；骨架只剩畫板底色 `Canvas._under` | `sync.holds`（livesync）、`snapshot`、Player / worker | 4 ✅ |
| ~~`Canvas.on_params / on_moves`~~ → `ui.canvas.SessionCanvas`（函式庫） | `on_preview_params`、`on_preview_moves`（去掉 parenting / 批量 / take_commit） | 4 ✅ |
| `props.DesignPanel._set`、`_flip` | `on_param_edited`、`on_text_edited` | 5 |
| `document._shape`、`window.add_shape`、`on_pen_finished` | `on_shape_drawn`、`place_asset`、`new_asset`、`store_asset`、`add_path_clips` | 6 |
| `toolcard.ToolCard`（外觀）、`window.boolean`；~~`window.set_tool / key_tool` 的邏輯、`canvas.Navigator`、`zoom_percent / fit_rect / _centre_on`（私有函式）~~ → `ui.canvas.Tools / Navigation`、`Preview.set_zoom_percent / fit_canvas_rect`（函式庫） | `ToolStrip`、`select_tool`、`toggle_pen`、`path_boolean` | 8 ✅ |
| `app.make_app`、`window.set_light` | `run`、`ui_language`、theme_editor 的套用 | 9 |
| `prefs.load / app_root / run_dialog` | `app_root`、啟動時的 `habits.load` / `keysets.load_active` / `mousemap.load_active`、`open_settings` | 9 |
| `window._wire_effects`、`on_backdrop` | `ef.*` 的 30 多個連線、`fx_each`、`on_fx_param_edited`、`on_backdrop_chosen` | 5 |
| `window.export_files`、`add_colour_variable` | （KiaseCut 沒有） | 16、17 |
| `DesignSession.pages / add_page / set_page` | （KiaseCut 沒有） | 10 |
| `window.node_edit` + 6 個連線 | `node_clip`、`on_node_*`、`fx_each` | 11 |
| `window.layer_thumb`、`layer_action`、`restack`、群組展開 | `layer_thumb`、`layer_action`、`restack_layers`、`pick_in_group` | 12 |
| `window.refresh` | `refresh_inspector`、`_update_layers` | 2、5、12 |

## 抽取計畫（從這份清單推出來的）

1. **UI kit：docks.py 的「疊在畫布上」模式**（牆 1）：卡片也是 dock，能拖、會存、受鎖定版面管；Preview 知道被蓋住的邊距。
   這是 KiaseDesign 版面的前提，排第一。
2. ✅（PR：編輯工作階段層）**editing session 層**（只用 QtCore）：`Session`、`Selection` 已抽出；holds / snapshot、圖層操作、`NodeGraphController`、拼合 / 建立元件、數值寫入的 glue 還沒搬。原計畫：`Session`（多個並存）、`Selection`、holds、snapshot、圖層操作、`NodeGraphController`、
   拼合 / 建立元件、數值寫入的 glue。→ 牆 2、3、4、5、11、12。
3. **core 補洞**：`edit.add_shape` / `add_path` 不需要檔案、單位統一、填色 / 外框清單、靜態層級的設計時間、頁面與多畫板、畫板底色、約束。
   → 牆 6、7、10。
4. ✅（PR：畫布互動層）**canvas interaction 層**：`kiasecut/ui/canvas.py`（`FrameSource` / `StaticFrameSource`、`Tools`、`Navigation`、`SessionCanvas`）、`kiasecut/canvasgeo.py`（core：`Box`、`GroupBox`、`LayerFrame`、`lift` / `unlift` / `inner_xf`、`MaskGeo`、對齊用的 `snap_*` / `gap_snaps`，從 preview.py 搬出）、Preview 的公開縮放 API 與每個畫布自己的 `surround`。畫板名稱、整頁多畫板還沒做。原計畫：`FrameSource`、`Tools`、`Navigation`（縮放 %、符合、滾輪、手）、畫板名稱、工作區顏色每個畫布各自的。
   → 牆 4、8、10、14。
5. **UI kit 小修**：`ui.boot()`、設定由 app 傳入、淺色主題、Inspector 拆成可選區段、LayerPanel 可選工具列 / 過濾 / 前綴圖示、
   `Spec.arrange` 可描述浮動、`Panels` 拆除時斷訊號、Fader 的 hook。→ 牆 5、9、12、13、15。
