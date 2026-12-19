"""查詢: 「我想要…」 (finding a feature by what you want to do) and 常見問題 (common problems), at the top of the reference.
wikiref_en.py has the same pages, with the same parts."""

GUIDES_REF = {
    "guide:want": ("我想要…", """<h1>我想要…</h1>
<p>知道想做什麼、不知道功能叫什麼時，從這裡找。每一列連到教它的那一篇。</p>
<h3>剪</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>我想…</th><th>怎麼做</th></tr>
<tr><td>剪掉中間講錯的一句，後面接上來</td><td>開頭 {{key:edit.split|Ctrl+B}} 切開，播放頭移到結尾按 {{key:edit.trim_left_ripple|Q}}（[[guide:start_cut|剪：分割、刪除、波紋裁剪]]）</td></tr>
<tr><td>刪掉一個片段，不留空白</td><td>{{key:edit.ripple_delete|Shift+Delete}} 波紋刪除（[[guide:start_cut|剪：分割、刪除、波紋裁剪]]）</td></tr>
<tr><td>把影片的聲音分開來調</td><td>分離音訊（[[guide:sound_basic|聲音：分離、標準化、降噪]]）</td></tr>
<tr><td>讓一段變快、變慢、停格</td><td>屬性的時間分頁：速度倍率、凍結幀（[[guide:speed|速度]]）</td></tr>
<tr><td>換掉片段的素材，效果和關鍵幀留著</td><td>按住 Alt 把新素材拖到片段上（[[guide:project|專案與素材]]）</td></tr>
<tr><td>幾個片段一起移動、一起加效果</td><td>群組 {{key:edit.group|Ctrl+G}}（[[guide:compound|複合片段與群組]]）</td></tr>
<tr><td>做好的一段在好幾個地方重複用</td><td>複合片段（[[guide:compound|複合片段與群組]]）、元件（[[guide:components|元件]]）</td></tr>
<tr><td>照音樂的拍子剪</td><td>節拍面板和 {{key:edit.toggle_beat|Alt+B}}（[[guide:beats|節拍對齊]]）</td></tr>
<tr><td>做手機的直式影片</td><td>新增專案時選 1080 × 1920 直式（[[guide:start_project|第一個專案]]）</td></tr>
</table>
<h3>文字</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>我想…</th><th>怎麼做</th></tr>
<tr><td>加一行字</td><td>{{key:edit.text|Ctrl+T}}（[[guide:start_text|加字]]）</td></tr>
<tr><td>字有外框、陰影、底色</td><td>外觀分頁（[[guide:text_style|文字樣式]]）</td></tr>
<tr><td>做字幕</td><td>[[guide:subtitles|字幕]]</td></tr>
<tr><td>字一個一個打出來</td><td>文字進階的「逐字顯示 %」打關鍵幀（[[guide:text_layout|文字排版]]）</td></tr>
<tr><td>每個字各自飛進來、波浪</td><td>[[guide:text_anim|文字動畫器]]</td></tr>
<tr><td>畫面上有會跑的計時器</td><td>節點：場景時間 → 時間格式 → 文字（[[guide:nodes_data|字串、數學、列表節點]]）</td></tr>
<tr><td>同一個文字樣式用在別的專案</td><td>存到我的 Library（[[guide:text_style|文字樣式]]）</td></tr>
<tr><td>開專案時字體不見了</td><td>字體對應（[[guide:library|我的 Library 和字體對應]]）</td></tr>
</table>
<h3>畫面</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>我想…</th><th>怎麼做</th></tr>
<tr><td>調色、模糊、扭曲</td><td>加一個效果（[[guide:effects|加一個效果]]）</td></tr>
<tr><td>去掉綠幕</td><td>效果 ▸ 去背 ▸ 色度去背（[[guide:effects|加一個效果]]）</td></tr>
<tr><td>只露出畫面的一部分、挖一個洞</td><td>遮罩（[[guide:masks|遮罩]]）</td></tr>
<tr><td>只模糊畫面的某一塊（例如臉）</td><td>效果自己的遮罩（[[guide:masks|遮罩]]）</td></tr>
<tr><td>子母畫面：小畫面疊在大畫面上</td><td>放在上面的軌道，在預覽上縮小、拖到角落（[[guide:preview|預覽與屬性]]）</td></tr>
<tr><td>兩個片段之間有轉場</td><td>從「轉場」面板拖到接點上，或拖片段時按住 Shift 疊上去（[[guide:transitions|轉場]]）</td></tr>
<tr><td>動得快的東西有殘影</td><td>[[guide:motion_blur|動態模糊]]</td></tr>
<tr><td>火花、紙屑、漂浮的光點</td><td>[[guide:particles|粒子與聲音視覺化]]</td></tr>
<tr><td>畫面在空間裡轉、有景深</td><td>[[guide:scene3d|3D 場景與攝影機]]</td></tr>
<tr><td>有厚度的立體字、有影子</td><td>[[guide:objects3d|3D 物件、燈光、陰影、父子關係]]</td></tr>
<tr><td>自己畫形狀、描一條路徑</td><td>鋼筆 {{key:preview.pen|P}}（[[guide:pen|鋼筆與路徑]]）</td></tr>
</table>
<h3>動畫</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>我想…</th><th>怎麼做</th></tr>
<tr><td>讓東西移動、放大、淡入淡出</td><td>關鍵幀（[[guide:keyframes|第一個動畫：關鍵幀]]）</td></tr>
<tr><td>動作先快後慢、彈一下</td><td>關鍵幀曲線（[[guide:curves|關鍵幀曲線與關鍵幀面板]]）</td></tr>
<tr><td>一直晃、一直閃</td><td>LFO（[[guide:driven|LFO 與全局參數]]）</td></tr>
<tr><td>跟著音樂跳動</td><td>全局參數的 ♪（[[guide:driven|LFO 與全局參數]]）</td></tr>
<tr><td>沿著一條路徑走</td><td>路徑跟隨（[[guide:pen|鋼筆與路徑]]）</td></tr>
<tr><td>很多東西一起改、用算式動</td><td>[[guide:expr|表達式]]</td></tr>
</table>
<h3>聲音</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>我想…</th><th>怎麼做</th></tr>
<tr><td>音樂小聲一點、淡入淡出</td><td>音量線和音量關鍵幀（[[guide:start_music|加音樂、調音量]]）</td></tr>
<tr><td>每段的音量差不多大</td><td>標準化（[[guide:sound_basic|聲音：分離、標準化、降噪]]）</td></tr>
<tr><td>去掉背景的嗡嗡聲</td><td>降噪（[[guide:sound_basic|聲音：分離、標準化、降噪]]）</td></tr>
<tr><td>有人講話時音樂自動變小</td><td>壓縮器的側鏈（[[guide:sound_routing|接線、側鏈和聲音節點]]）</td></tr>
<tr><td>一整條軌道一起調、加效果</td><td>聲音頁和混音台（[[guide:sound|聲音頁與混音台]]）</td></tr>
</table>
<h3>匯出和檔案</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>我想…</th><th>怎麼做</th></tr>
<tr><td>做出一個 MP4</td><td>{{key:file.export|Ctrl+E}}（[[guide:start_export|匯出影片]]）</td></tr>
<tr><td>只匯出一段</td><td>標記的範圍（[[guide:export_more|匯出進階]]）</td></tr>
<tr><td>背景透明的影片</td><td>[[guide:export_more|匯出進階]]</td></tr>
<tr><td>存一張圖當封面</td><td>{{key:file.export_still|Ctrl+Shift+E}}（[[guide:start_export|匯出影片]]）</td></tr>
<tr><td>把剪映、Lunacy 的東西帶進來</td><td>[[guide:import|匯入其他軟體：剪映、Lunacy]]</td></tr>
<tr><td>跟 Resolve、Premiere、Final Cut、Kdenlive、Shotcut 交換時間線</td><td>[[guide:import|匯入其他軟體：剪映、Lunacy]]</td></tr>
<tr><td>換台電腦繼續剪</td><td>檔案 ▸ 整理素材到專案資料夾，再搬整個專案資料夾（[[guide:start_trouble|出問題怎麼辦]]）</td></tr>
</table>
<p>找不到的話，用左邊的搜尋欄找，或看 [[guide:faq|常見問題]]。</p>"""),

    "guide:faq": ("常見問題", """<h1>常見問題</h1>
<p>出錯了、找不到東西時先看這裡。</p>
<h3>按錯了，想回到剛才</h3>
<p>{{key:edit.undo|Ctrl+Z}} 一直按可以往回，{{key:edit.redo|Ctrl+Y}} 再做回來。程式{{setting:autosave_min|每 5 分鐘}}也會替你另外存一份自動存檔（[[guide:start_project|第一個專案]]）。</p>
<h3>片段變成紅色、寫著找不到素材</h3>
<p>原本的檔案被移走、改名或刪掉了。開專案時的「素材找不到」視窗按「指定檔案…」把它連回來，勾「複製到專案的 Media 資料夾」以後就不會再發生（[[guide:start_trouble|出問題怎麼辦]]）。</p>
<h3>沒有聲音</h3>
<ul>
<li>軌道左邊的喇叭按鈕是不是關掉了。</li>
<li>片段的音量線是不是拉到最下面。</li>
<li>預覽的「播放設定」裡的預覽音量。</li>
</ul>
<h3>預覽很卡</h3>
<p>預覽下方的「1×」改成 1/2× 或「自動」；長影片會自動做代理檔；還是很卡就看是不是 CPU 在畫（[[guide:smooth|預覽很卡：代理檔和預覽畫質]]）。匯出的畫質不受這些影響。</p>
<h3>匯出失敗</h3>
<ul>
<li>跳出的「匯出失敗」視窗會寫原因，先看一下。</li>
<li>看存放的磁碟還有沒有空間。</li>
<li>換一個格式或解析度再試一次（[[guide:export_more|匯出進階]]）。NVIDIA 顯卡編碼失敗時，程式會自己改用 CPU 再做一次。</li>
<li>還是不行就回報問題，把視窗裡的訊息一起附上（見下面）。</li>
</ul>
<h3>匯出很久</h3>
<p>每一格都要重畫，效果越多越久，這是正常的（[[guide:start_export|匯出影片]]）。有 NVIDIA 顯卡時 H.264 和 H.265 會用顯卡編碼，快很多（[[guide:export_more|匯出進階]]）。</p>
<h3>面板不見了、排亂了</h3>
<p>「視窗」選單可以再打開每個面板；「視窗 ▸ 重設目前佈局」回到原本的排法。整個視窗只剩一個面板時，滑鼠移到它上面按 {{key:window.panel_maximize|Ctrl+Space}} 還原（[[guide:overview|面板與佈局]]）。</p>
<h3>按快速鍵沒反應</h3>
<ul>
<li>正在欄位裡打字時，按鍵是給欄位的：按 Esc 或點欄位外面再按。</li>
<li>預覽、時間線和節點編輯器的鍵，要滑鼠停在那個面板上才有用（[[guide:preview|預覽與屬性]]）。</li>
<li>鍵可能被改過：看 [[keys|快速鍵一覽]]，或在 [[set:shortcuts|設定 ▸ 快速鍵]] 改回來（[[guide:settings|自訂設定]]）。</li>
</ul>
<h3>開專案時字體不見了</h3>
<p>在另一台電腦、另一個系統做的專案，用到的字體這裡沒有。跳出的視窗可以替每個字體選一個替代（[[guide:library|我的 Library 和字體對應]]）。</p>
<h3>程式當掉了</h3>
<p>再打開 KiaseCut，它會問要不要回復自動存檔：按「回復」，再 {{key:file.save|Ctrl+S}} 存檔（[[guide:start_trouble|出問題怎麼辦]]）。</p>
<h3>電腦有獨立顯卡，卻用到內建顯卡</h3>
<p>[[set:system/gpu_used|設定 ▸ 系統]] 的「正在使用」寫著現在用的顯卡；在同一頁的 [[set:system/adapter|「顯卡」選單]] 換（[[guide:settings|自訂設定]]）。</p>
<h3>介面想換成英文</h3>
<p>[[set:general/language|設定 ▸ 一般 ▸ 語言 / Language]]，重新開啟程式後生效（[[guide:settings|自訂設定]]）。</p>
<h3>在 Android 上</h3>
<p>Android 版還不穩定，請常存檔。讀不到檔案時，看系統設定裡 KiaseCut 的「所有檔案存取權」有沒有打開（[[guide:start_android|Android 版]]）。</p>
<h3>回報問題</h3>
<p>到 KiaseCut 的 GitHub 開一個 issue：做了什麼、發生什麼事、用哪個系統。當掉的紀錄在「文件」的 KiaseCut/crashReport，可以一起附上。</p>"""),
}
