# KiaseLive（原型）

在 OBS 裡做動態畫面：加一個 KiaseLive 來源，就會打開它的編輯器（精簡版的 KiaseCut）。拖曳、調數值、打字時 OBS 的畫面會跟著動，
其他修改約半秒後出現。畫面是透明的，疊在其他來源上。Windows 和 Linux（含 Flatpak 的 OBS），只有畫面，沒有聲音。

- `plugin/`：OBS 插件（C）。只負責顯示，不畫任何東西。
- `helper.py`、`show.py`：隱藏的程式，用 KiaseCut 的核心畫畫面。每個來源一個，由插件啟動，OBS 關了它就關。
- `editor.py`、`window.py`：編輯器，另一個程式：KiaseCut 的「製圖」頁（圖層、屬性、節點），沒有時間線、匯出和開別的專案。每個專案只會開一個。
- `follow.py`：編輯器正在改的東西，還沒存檔就先送給 helper。
- `pace.py`：helper 告訴編輯器 OBS 有沒有準時拿到畫面，跟不上時編輯器的預覽少畫多少（使用者設定）。
- `scenes.py`：專案裡的場景。`pack.py`：場景的匯出和匯入。`texts.py`：只有 KiaseLive 有的字的英文。
- `wire.py`、`plugin/wire.h`：兩邊之間的共享記憶體。兩個檔案要一起改，並把 `VERSION` 加一。
- `plugin/plat.h`：Windows 和 Linux 不一樣的地方（共享記憶體、啟動 helper 和編輯器、叫醒 helper）。
- `feeds.py`、`share.py`、`plugin/feeds.c`、`plugin/feeds.h`：反方向，OBS 自己的來源給場景用（OBS 物件）。`feeds.py` 和 `feeds.h` 也要一起改。

## 怎麼運作

1. OBS 每一格告訴 helper「我要第幾格」，helper 提前 4 格畫好，放進 6 格的環。
2. OBS 的渲染執行緒從不等 helper：有新的就拿，沒有就留著上一格。
3. helper 當掉或卡住 10 秒，插件會重新啟動它（隔 1、2、4… 秒），畫面接回現在該有的時間點。
4. 專案打不開或場景被刪掉時，留著原來的畫面，原因寫在來源的設定裡；檔案一變就再讀一次。

每個 OBS 場景集合一個專案，自動建立在 OBS 設定資料夾的 `plugin_config\kiaselive\projects\`，是普通的 KiaseCut 專案資料夾。每個來源
顯示其中一個場景，在來源的設定裡選；換場景不用重開 helper，讀好新的之前留著原來的畫面。編輯器每次修改後 0.25 秒存檔，helper 每 0.1 秒
看檔案有沒有變。

拖曳、調數值、打字的時候，編輯器把正在改的值直接送給 helper（`follow.py`，走編輯器的本機連線），不等存檔：60 fps 時約 0.1 秒後出現在 OBS，
大半是上面說的提前 4 格。放開之後，在 helper 讀到有這次修改的檔案之前，值會一直蓋在上面，所以畫面不會跳回去再跳過來。取消（Esc）就回到原來的
樣子；編輯器關掉就只看檔案。

「檢視 ▸ 在 OBS 顯示編輯畫面」開著時（預設開），選取框、控制點、對齊線，和打字時的游標、反白、輸入法還沒選好的字，也會出現在 OBS，跟編輯器的
預覽一樣；沒選東西就只有畫面。它只畫在正在編輯的那個場景上，關掉編輯器就消失。關掉這個選項，OBS 只有畫面本身。

場景太重、顯示卡不夠兩邊用時，OBS 和編輯器的預覽誰優先，看 OBS 在做什麼。helper 連續兩次（每次半秒）沒有準時畫完，編輯器的預覽才會
少畫：直播或錄影時每秒 8 格，讓 OBS 優先；沒有直播也沒有錄影時約 75%，讓編輯器優先。兩種都可以在「檢視 ▸ OBS 來不及時的預覽」改。
OBS 跟得上時不少畫。拖曳中的東西至少每秒 8 格。插件要是這一版才會說有沒有在直播或錄影；舊的插件一律當成沒有。

場景是靜態片段（或靜態元件）：用圖層編輯，沒有開頭、結尾和關鍵幀。在 OBS 裡「讀取時間」永遠開著，所以 LFO 和讀取時間的效果會一直動
下去，編輯器的預覽也一樣會動（最多每秒 60 格，播放頭不動）。裡面什麼都不會動的場景只畫一次。「時間」是文字圖層，內容是會自己走的時間變數（`kiasecut/textvars.py`）：系統時間照那一格被看到的時刻算，持續時間從場景出現
開始算；場景裡只有時間在變的話，字變了才重畫。圖層裡再放的靜態片段，要自己打開「讀取時間」才會動。以前做成時間線的場景，打開編輯器時會自動
轉成靜態片段；片段有先後的不轉，免得弄丟內容。

「檔案 ▸ 匯出場景…」把打開的場景存成一個 `.klive` 檔（zip，`pack.py`）：場景、裡面的複合片段、讀到的全局參數，和用到的圖片、影片、LUT、
自訂效果、字型。Windows 內建的字型不放進去。「匯入場景…」把它加進現在的專案，檔案放進專案的 `Media\場景名稱` 和 `Fonts`；打開著的場景是空的
就直接放進去，不然就多一個場景。OBS 自己的「匯出場景集合」只記得專案在哪，不會帶內容。把字型給別人之前，先看它的授權。

編輯器和 KiaseCut 共用主題、快速鍵、素材庫這些設定，但版面、最近的專案和預覽設定分開存，不會動到 KiaseCut 的。

混色跟 KiaseCut 一樣（直接用 sRGB 數值、預乘透明度），所以疊在 OBS 其他來源上的樣子和在 KiaseCut 裡相同。

## OBS 物件

「新增 OBS 物件」把 OBS 裡已經有的來源（鏡頭、遊戲擷取、視窗、瀏覽器、媒體、整個 OBS 場景…）放進場景當一個圖層，可以移動、縮放、疊在其他
圖層之間，遮罩、圓角、陰影和節點效果都能用。之後在「屬性 ▸ OBS 物件」可以換成別的來源。

- 來源不必放在正在播的 OBS 場景裡，有 KiaseLive 場景用到它，插件就會讓它保持運作；沒人用時不畫。只有畫面，聲音還是由 OBS 播。
- 比 OBS 直接顯示它慢 6 格（60 fps 時 0.1 秒）：OBS 畫好、下一格交出來、helper 再提前 4 格畫。要對嘴的鏡頭，把麥克風在 OBS「進階音訊
  屬性」的同步偏移加 100 ms。
- 畫面放在顯示卡的共用貼圖裡，不經過電腦的記憶體。打不開時（OBS 用另一張顯示卡、沒有 OpenGL）才經記憶體傳，helper.log 會寫原因。
  Linux 還沒有共用貼圖，一律經記憶體傳。
- 靠 OBS 的識別碼找來源，找不到再用名稱找，所以 `.klive` 帶到別台電腦後，有同名的來源就會接上。
- 找不到來源時，在 OBS 裡那一塊是透明的；在編輯器和 KiaseCut 裡是一塊寫著名稱的深色面板，匯出影片也是。
- 比 OBS 畫布大的來源縮到畫布大小。一個場景最多 8 個不同來源，全部加起來最多 16 個。KiaseLive 自己的來源不能選。

## 編譯和安裝

先開過一次 KiaseCut，關掉 OBS，然後在 repo 的資料夾裡執行 `install_kiaselive.bat`（Linux：`./install_kiaselive.sh`），
它會編譯並裝進 OBS。移除：後面加 `remove`。下面是分開做的步驟。

### Windows

需要 Visual Studio 2022（C++），和跟你的 OBS 同版本的 OBS 原始碼（只用到標頭檔；`install_kiaselive.bat` 會自己抓）：

    git clone --depth 1 -b 32.2.2 https://github.com/obsproject/obs-studio.git
    kiaselive\plugin\build.bat OBS原始碼 "C:\Program Files\obs-studio" out\kiaselive
    kiaselive\plugin\install-to-obs.bat

裝好後在 OBS 的「來源」加入 KiaseLive，編輯器會自己打開；之後要改，按來源設定裡的「用 KiaseLive 編輯」。
移除：`install-to-obs.bat remove`。

### Linux

需要 gcc 或 clang，和 OBS 的標頭檔：Flatpak 的 OBS 自己帶著；系統套件的 OBS 要另外裝 `simde`。

    kiaselive/plugin/build.sh
    kiaselive/plugin/install-to-obs.sh

裝到使用者自己的插件資料夾（Flatpak 的 OBS 是 `~/.var/app/com.obsproject.Studio/config/obs-studio/plugins/kiaselive`，系統的是
`~/.config/obs-studio/plugins/kiaselive`），兩種都有就都裝。移除：`install-to-obs.sh remove`。

Flatpak 的 OBS 關在沙盒裡，看不到 KiaseCut 的 Python，所以 helper 和編輯器是用 `flatpak-spawn --host` 在沙盒外面啟動的（Flathub 的
OBS 本來就有這個權限），共享記憶體放在兩邊都看得到的 `$XDG_RUNTIME_DIR/app/com.obsproject.Studio`；不是 Flatpak 時放在 `/dev/shm`。
OBS 當掉會把這些檔留下（一個 1080p 的來源約 50 MB），下次開 OBS 時插件會清掉。

記錄：OBS 的記錄檔（`[KiaseLive]` 開頭，每 600 格一行統計），和 OBS 設定資料夾的 `plugin_config\kiaselive\helper.log`。

測試用的專案：`python tools/live_testscene.py out/live/test.kiasecut.json`。
