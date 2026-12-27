# 版本紀錄

## 還沒發佈
- 可變幀率（VFR）的影片（手機、錄影軟體常見），畫面會跟以前差幾格：是修正，現在預覽、代理檔和匯出都照檔案自己的時間。這類影片的預覽代理檔會重做一次
- 搬 Library 並複製檔案時，新位置已經有的同名檔案不再直接蓋掉：先列出來問，要不要保留它們、只複製其他檔案；程式不會動它們
- 搬 Library 時，設定只會整個改成新的或完全不變：按「取消」、複製失敗或新位置不能用時，根資料夾、Library 位置和新專案預設位置都維持原樣，重開程式後也是。複製到一半失敗或程式被結束時，已經複製的檔案會留在新位置；失敗時會列出是哪些。新舊位置原有的檔案都不會動到
- 搬 Library 並複製檔案時，失效的連結會先列出來，再略過它們複製其他檔案，不再停在一半
- 搬 Library 並複製檔案時，新舊位置是同一個資料夾、或一個在另一個裡面（包括透過連結）會直接說明不能搬，不再一直往下複製；新位置有檔案佔用「videos」這類資料夾名稱時也一樣
- 搬 Library 後改用新位置同名檔案的片段，寬高和長度跟著新的檔案，畫面不再被壓扁。沒開著的專案和 Library 裡存的複合片段，打開時仍記著舊檔的尺寸和長度，要按住 Alt 把那個檔案從 Library 拖到片段上（替換素材）才會更新
- 打開 Library 時不再刪掉裡面的 filters/Example.glsl 和 .soundpresets.part
- 搬 Library 並複製檔案時，以前複製到一半被中斷留下的檔案（.kc-xxxxxxxx.part）不會再複製一份到新位置；它們留在舊位置，不會被刪，搬完時狀態列會說是哪些
- 把舊的聲音效果預設轉成新分類時程式被中斷，留在 Library 裡的暫存資料夾現在也會列在「沒複製完的檔案」裡，一樣只列出來，不會刪
- 搬 Library 並複製檔案後，如果新位置不能用而選了「選擇其他目錄…」，檔案會改成複製到你選的資料夾（那裡有同名的檔案一樣先問），片段不再找不到檔案；已經複製到原本新位置的檔案留在那裡，會列出是哪些。這時如果目前的 Library 也讀不到（例如在同一顆被拔掉的硬碟上），Library 不會搬，會說明原因
- 搬 Library 的小修正：沒用到 Library 的專案不再變成「未存檔」；取消搬移時，會說一起改的根資料夾和新專案預設位置也沒有變；Library 裡的 filters/FORMAT.md 或 Example.glsl.txt 是失效的連結時，不再透過它在別的地方建出檔案；Windows 上複製唯讀檔失敗時，不再留下 .kc-xxxxxxxx.part

## Beta 0.6.1b1 （2026 12 15）
### 自動字幕和字幕列表、AI 去背（這兩個還沒測得很完整）、轉場第二階段和 [KILO] 的轉場、文字多條外框和填充透明度、遮罩顯示被遮住的部分、節點編輯器速度
### 詳細請看這個[Release](https://github.com/kiasenolo/kiase-cut/releases/tag/v0.6.1b1)

## Beta 0.6.0b1 （2026 12 14）
### 鋼筆和鉛筆、轉場、影片硬體解碼和預覽代理檔、節點選擇器、路徑運算改用 Clipper、按鍵行為設定
### 詳細請看這個[Release](https://github.com/kiasenolo/kiase-cut/releases/tag/v0.6.0b1)

## Beta 0.5.0b1 （2026 12 11）
### 眾生平等計劃：節點重寫、所有種類都能接、字串／數學／列表節點、迴圈區域、雜訊紋理、wiki 分四個程度、使用習慣設定
### 詳細請看這個[Release](https://github.com/kiasenolo/kiase-cut/releases/tag/v0.5.0b1)

## Beta 0.4.1b1 （2026 12 09）
### Windows 有安裝程式了、文字動畫器、視窗內選單 Linux / Windows / Android 都有
### 詳細請看這個[Release](https://github.com/kiasenolo/kiase-cut/releases/tag/v0.4.1b1)

## Beta 0.4.0b1 （2026 12 08）
### 這次只有 Linux 的版本 Windows 版晚一點補上 Android 一樣還沒有
### 詳細請看這個[Release](https://github.com/kiasenolo/kiase-cut/releases/tag/v0.4.0b1)

## Beta 0.3.0b1 （2026 12 03）
### 聲音頁面、3D、粒子、英文介面 一樣只有桌面版（Linux / Windows）
### 詳細請看這個[Release](https://github.com/kiasenolo/kiase-cut/releases/tag/v0.3.0b1)

## Beta 0.2.0b1 （2026 11 12）
### 第一個公開 Beta：只有桌面版（Linux / Windows） Android 還沒有 下週之後再說
### 詳細請看這個[Release](https://github.com/kiasenolo/kiase-cut/releases/tag/v0.2.0b1)
