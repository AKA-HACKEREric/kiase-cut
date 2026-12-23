# KiaseLive（原型）

在 OBS 裡做動態畫面：加一個 KiaseLive 來源，就會打開它的編輯器（精簡版的 KiaseCut），改完約半秒後直接出現在 OBS。畫面是透明的，
疊在其他來源上。目前只有 Windows，只有畫面，沒有聲音。

- `plugin/`：OBS 插件（C）。只負責顯示，不畫任何東西。
- `helper.py`、`show.py`：隱藏的程式，用 KiaseCut 的核心畫畫面。每個來源一個，由插件啟動，OBS 關了它就關。
- `editor.py`、`window.py`：編輯器，另一個程式：KiaseCut 的「製圖」頁（圖層、屬性、節點），沒有時間線、匯出和開別的專案。每個專案只會開一個。
- `scenes.py`：專案裡的場景。`pack.py`：場景的匯出和匯入。`texts.py`：只有 KiaseLive 有的字的英文。
- `wire.py`、`plugin/wire.h`：兩邊之間的共享記憶體。兩個檔案要一起改，並把 `VERSION` 加一。

## 怎麼運作

1. OBS 每一格告訴 helper「我要第幾格」，helper 提前 4 格畫好，放進 6 格的環。
2. OBS 的渲染執行緒從不等 helper：有新的就拿，沒有就留著上一格。
3. helper 當掉或卡住 10 秒，插件會重新啟動它（隔 1、2、4… 秒），畫面接回現在該有的時間點。
4. 專案打不開或場景被刪掉時，留著原來的畫面，原因寫在來源的設定裡；檔案一變就再讀一次。

每個 OBS 場景集合一個專案，自動建立在 OBS 設定資料夾的 `plugin_config\kiaselive\projects\`，是普通的 KiaseCut 專案資料夾。每個來源
顯示其中一個場景，在來源的設定裡選；換場景不用重開 helper，讀好新的之前留著原來的畫面。編輯器每次修改後 0.25 秒存檔，helper 每 0.1 秒
看檔案有沒有變。

場景是靜態片段（或靜態元件）：用圖層編輯，沒有開頭、結尾和關鍵幀。在 OBS 裡「讀取時間」永遠開著，所以 LFO 和讀取時間的效果會一直動
下去，編輯器的預覽也一樣會動（最多每秒 60 格，播放頭不動）。裡面什麼都不會動的場景只畫一次。「時間」是文字圖層，內容是會自己走的時間變數（`kiasecut/textvars.py`）：系統時間照那一格被看到的時刻算，持續時間從場景出現
開始算；場景裡只有時間在變的話，字變了才重畫。圖層裡再放的靜態片段，要自己打開「讀取時間」才會動。以前做成時間線的場景，打開編輯器時會自動
轉成靜態片段；片段有先後的不轉，免得弄丟內容。

「檔案 ▸ 匯出場景…」把打開的場景存成一個 `.klive` 檔（zip，`pack.py`）：場景、裡面的複合片段、讀到的全局參數，和用到的圖片、影片、LUT、
自訂效果、字型。Windows 內建的字型不放進去。「匯入場景…」把它加進現在的專案，檔案放進專案的 `Media\場景名稱` 和 `Fonts`；打開著的場景是空的
就直接放進去，不然就多一個場景。OBS 自己的「匯出場景集合」只記得專案在哪，不會帶內容。把字型給別人之前，先看它的授權。

編輯器和 KiaseCut 共用主題、快速鍵、素材庫這些設定，但版面、最近的專案和預覽設定分開存，不會動到 KiaseCut 的。

混色跟 KiaseCut 一樣（直接用 sRGB 數值、預乘透明度），所以疊在 OBS 其他來源上的樣子和在 KiaseCut 裡相同。

## 編譯和安裝

需要 Visual Studio 2022（C++），和跟你的 OBS 同版本的 OBS 原始碼（只用到標頭檔）：

    git clone --depth 1 -b 32.2.2 https://github.com/obsproject/obs-studio.git
    kiaselive\plugin\build.bat OBS原始碼 "C:\Program Files\obs-studio" out\kiaselive
    kiaselive\plugin\install-to-obs.bat

裝好後在 OBS 的「來源」加入 KiaseLive，編輯器會自己打開；之後要改，按來源設定裡的「用 KiaseLive 編輯」。
移除：`install-to-obs.bat remove`。

記錄：OBS 的記錄檔（`[KiaseLive]` 開頭，每 600 格一行統計），和 OBS 設定資料夾的 `plugin_config\kiaselive\helper.log`。

測試用的專案：`python tools/live_testscene.py out/live/test.kiasecut.json`。
