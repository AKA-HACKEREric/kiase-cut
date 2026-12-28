# 版本紀錄

## 還沒發佈
- 可變幀率（VFR）的影片（手機、錄影軟體常見），畫面會跟以前差幾格：是修正，現在預覽、代理檔和匯出都照檔案自己的時間。這類影片的預覽代理檔會重做一次
- 搬 Library 並複製檔案時，新位置已經有的同名檔案不再直接蓋掉：先列出來問，要不要保留它們、只複製其他檔案；程式不會動它們
- 搬 Library 時，設定只會整個改成新的或完全不變：按「取消」、複製失敗或新位置不能用時，根資料夾、Library 位置和新專案預設位置都維持原樣，重開程式後也是。複製到一半失敗或程式被結束時，已經複製的檔案會留在新位置；失敗時會列出是哪些。新舊位置原有的檔案都不會動到
- 匯出 TIFF、WebP 圖片不會再偶爾變成全白（Linux 上走 MLT 匯出時）。超過 2.68 億像素的圖片走 MLT 也匯得出來：會先縮小到約 1 億像素，匯出完成時列出是哪幾張、從多大縮到多大
- 走 MLT 匯出時，會用到的檔案讀不到（檔案壞掉），先列出是哪些檔案、影響時間線上哪幾段，再選「取消」或「仍然匯出」；仍然匯出的話那幾段是空的。以前那幾段是白的，也不會說。走 MLT 的是專案沒有特效、轉場、混合模式、變速、群組、靜態片段這類東西，而且輸出 MP4（H.264）的匯出
- 走 KiaseCut 渲染器的匯出（專案有上面任何一種，或是其他格式）還不會問：壞掉的圖片仍然是洋紅色塊，也不會說。匯出進度上寫著這次用的是哪一個
- 命令列匯出（不走 MLT）遇到壞掉的素材檔案會直接失敗並列出來，加 `--allow-errors` 才照樣輸出，那幾段是空的；特效和遮罩用的圖片、轉場時在匯出範圍外的片段等還沒有檢查
- 搬 Library 並複製檔案時，失效的連結會先列出來，再略過它們複製其他檔案，不再停在一半
- 搬 Library 並複製檔案時，新舊位置是同一個資料夾、或一個在另一個裡面（包括透過連結）會直接說明不能搬，不再一直往下複製；新位置有檔案佔用「videos」這類資料夾名稱時也一樣
- 搬 Library 後改用新位置同名檔案的片段，寬高和長度跟著新的檔案，畫面不再被壓扁。沒開著的專案和 Library 裡存的複合片段，打開時仍記著舊檔的尺寸和長度，要按住 Alt 把那個檔案從 Library 拖到片段上（替換素材）才會更新
- KiaseLive：場景太重、OBS 來不及拿到畫面時，編輯器的預覽會自動少畫：OBS 在直播或錄影時每秒 8 格，沒有時約 75%。可以在「檢視 ▸ OBS 來不及時的預覽」改。OBS 的插件要重新安裝才知道有沒有在直播或錄影
- 選取圖層比較快：看不到的「效果」面板打開時才重建；群組的屬性在沒有修改時不重做；節點面板內容沒變時不重畫（KiaseCut 也是）
- 打開 Library 時不再刪掉裡面的 filters/Example.glsl 和 .soundpresets.part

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
