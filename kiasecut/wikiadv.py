"""進階: the wiki's new pages of the fourth level (wikidata.SECTIONS["sec:adv"]) - the ones that were not there before; the older
進階 pages (節點、表達式…) stay in wikidata.py. English: wikiadv_en.py, the same pages with the same parts
(tests/test_wiki.py holds them to each other)."""

GUIDES_ADV = {
    "guide:text_anim": ("文字動畫器", """<h1>文字動畫器</h1>
<p>一般的關鍵幀讓整段文字一起動。<b>文字動畫器</b>（和 After Effects 的一樣）讓每個字<b>各自</b>動：一個字一個字飛進來、波浪、隨機閃爍。基礎物件 ▸ 文字裡的「逐字淡入上浮」「逐字放大進場」「波浪」這些會動的樣式，就是用它做的，拖一個出來看它的設定是最快的學法。</p>
<h3>動畫器由兩部分組成</h3>
<ul>
<li><b>做什麼</b>：字的位置 X／Y、字的縮放、字的旋轉、字的不透明度、字的字距、字的模糊。這些是「範圍裡的字」要變成的樣子。</li>
<li><b>範圍選擇器</b>：哪些字、變多少。「起點 %」「終點 %」框出一段字，「偏移 %」把這段整個往後推；範圍外的字不受影響。</li>
</ul>
<p>動畫器在「屬性」▸「文字進階」的最下面，按「新增動畫器」，一段文字最多三個。兩個動畫器的效果會加在一起（位置、旋轉、字距、模糊）或乘在一起（縮放、不透明度）。</p>
<h3>例子：一個字一個字淡入</h3>
<ol>
<li>新增一段文字，在「文字進階」按「新增動畫器」。</li>
<li>把「字的不透明度 %」設成 0：範圍（預設是全部的字）裡的字都看不見了。再把「字的位置 Y px」設成 40，字會往下沉一點。</li>
<li>播放頭放在片段開頭，「偏移 %」設 0 按 ◆；往後 1 秒，「偏移 %」改成 100。</li>
<li>播放：範圍從左邊滑出文字，滑過去的字一個接一個浮上來、變清楚。</li>
</ol>
<p>想要邊緣柔一點（前後幾個字是半透明的），把「平滑度 %」調高，或「範圍形狀」選上斜坡、平滑。</p>
<p align="center"><img src="shot:adv_text_anim"></p>
<h3>範圍的設定</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>設定</th><th>做什麼</th></tr>
<tr><td>範圍單位</td><td>照什麼數：字元、字元（不含空白）、詞、行。選「行」就是一行一行進來</td></tr>
<tr><td>範圍形狀</td><td>範圍裡每個字受多少影響：方形（都一樣）、上斜坡、下斜坡、三角形、圓形、平滑</td></tr>
<tr><td>平滑度 %</td><td>方形範圍的邊緣有多柔</td></tr>
<tr><td>隨機順序</td><td>字被碰到的順序打亂（換「隨機種子」換一種亂法）：隨機閃爍、亂序出現</td></tr>
<tr><td>數量 %</td><td>整個動畫器作用多強，0 等於沒有</td></tr>
</table>
<p>所有數值都能打關鍵幀，也能用 LFO 或表達式讓它自己動（見 [[guide:driven|LFO 與全局參數]]、[[guide:expr|表達式]]）。例如「偏移 %」接一個 LFO，就是一直來回的波浪。</p>"""),

    "guide:nodes_data": ("字串、數學、列表節點", """<h1>字串、數學、列表節點</h1>
<p>節點不只處理圖片，也能算數字、組文字、處理一串東西（列表）。算好的結果接到文字節點的「文字」或任何數字插槽，就能做計分板、計時器、自動標籤、照規律排列的東西。</p>
<p>連線的種類可以互接：數字接到字串會自動變成文字、字串 "12" 接到數字會變成 12、數字接到列表變成一項的列表……規則見 [[rules|連線規則]]。接不起來的線是紅色的，只有那個效果停下來。</p>
<h3>字串</h3>
<p>加節點選單 ▸ 字串：</p>
<ul>
<li>組合和拆開：接合字串、擷取字串、取代字串、拆分字串、取第幾行、行數、字串長度、尋找字串、比對字串。</li>
<li>改樣子：大小寫、去空白、反轉字串、重複字串、[[node:nodes/str_pad|補齊字串]]（padStart、padEnd）。</li>
<li>寫數字和時間：[[node:nodes/str_number|數字轉文字]]（小數位數、補 0、千分位、正負號）、[[node:nodes/str_time|時間格式]]（00:01:23、1:23.45、時間碼）、[[node:nodes/str_format|格式化字串]]（樣板裡的每個 <code>{名字}</code> 變成一個插槽）。</li>
<li>動畫：[[node:nodes/str_typewriter|打字機]]、亂碼解碼。它們只有一個 0～1 的「進度」，自己打關鍵幀或接 LFO、場景時間。</li>
<li>資訊：日期時間（自己設開始的日期，跟著片段的時間走，像監視器畫面上的時間）、名稱（專案、片段、軌道的名稱）、時間線時間。</li>
</ul>
<h3>時間</h3>
<p>加節點選單 ▸ 時間。線上走的是兩種東西：<b>時間</b>（多久：秒數，或打成 <code>00:01:23:15</code>、<code>1:23.45</code> 的字，兩種都能接）和<b>日期時間</b>（<code>2026-12-10 21:30:00</code>）。</p>
<table>
<tr><th>想做什麼</th><th>用哪個</th></tr>
<tr><td>拿到時間</td><td>場景時間、時間線時間、[[node:nodes/time_now|系統時間]]（可以換時區）</td></tr>
<tr><td>秒 ↔ 時間碼</td><td>[[node:nodes/tc_write|秒轉時間碼]]、[[node:nodes/tc_read|時間碼轉秒]]（丟格的也可以）</td></tr>
<tr><td>拆開、組合</td><td>[[node:nodes/tc_split|分離時間碼]]、[[node:nodes/tc_join|組合時間碼]]；日期用[[node:nodes/time_split|分離時間]]、[[node:nodes/date_join|組合日期]]</td></tr>
<tr><td>加減、差多少</td><td>[[node:nodes/tc_math|時間碼運算]]；日期用[[node:nodes/date_add|日期加減]]、[[node:nodes/date_diff|日期相差]]</td></tr>
<tr><td>換影格率、換單位</td><td>[[node:nodes/tc_rate|換影格率]]、[[node:nodes/time_convert|時間換算]]（毫秒、秒、分、時、天、影格、拍）</td></tr>
<tr><td>寫成自己的格式</td><td>時間格式、[[node:nodes/date_format|日期格式]]</td></tr>
<tr><td>時間到了沒</td><td>[[node:nodes/time_range|時間區間]]</td></tr>
<tr><td>第幾週、閏年、Unix 時間</td><td>[[node:nodes/date_info|日期資訊]]、[[node:nodes/date_unix|秒轉日期]]</td></tr>
</table>
<h3>例子：片段上的計時器</h3>
<ol>
<li>在一個片段上加節點效果，打開節點編輯器。</li>
<li>{{key:node.add_menu|Shift+A}} 加「場景時間」（輸入 ▸ 場景）、「時間格式」（字串）和「文字」（輸入）節點。</li>
<li>場景時間的「秒」接到時間格式的「秒」，時間格式的輸出接到文字的「文字」，文字接到輸出（或用「混合」疊在原本的畫面上）。</li>
<li>播放：畫面上的時間跟著片段走。換成「格式化字串」，樣板寫 <code>第 {n} 回合</code>，就能把一個數字放進句子裡。</li>
</ol>
<h3>數學</h3>
<p>工具 ▸ 數學裡有：數學（四十種運算）、整數數學（整除、餘數、最大公因數…）、多輸入統計（任意多個數字的總和、平均、最大、最小、中位數）、映射範圍、限制、比較、布林運算、浮點曲線。工具 ▸ 點與曲線有：兩點關係（距離、角度、方向）、座標轉換（直角座標和極座標、角度和方向）、曲線上取點（兩點之間、貝茲曲線、圓弧上的點）。</p>
<h3>列表</h3>
<p>列表是照順序排的好幾個東西，整個列表是同一種：數字、字串、顏色、向量、圖片或路徑。列表的插槽是<b>方的</b>；數字的列表有自己的顏色，裝別的東西時顏色跟著裡面裝的那一種。加節點選單 ▸ 列表：</p>
<ul>
<li>做出列表：[[node:nodes/list_make|組成列表]]（把很多條線接到它左邊那個長條形的插槽）、列表（自己打 <code>1, 2, 3</code>）、[[node:nodes/list_range|數列]]（從幾開始、每次加多少、幾個）。</li>
<li>拿出來用：[[node:nodes/list_item|取第幾項]]（拿出來的就是列表裝的那一種）、列表長度、列表統計（只算數字）。</li>
<li>改列表：排序列表、接合列表、擷取列表、反轉列表，裝什麼都能用。</li>
</ul>
<p>「組成列表」的插槽可以接很多條線：先接的排前面，線放在某一格上就插在那一格前面，把線頭拖到別格是調順序，拖到空白處放開就拿掉。種類看第一條線接的是什麼，後面接的會轉成那一種，轉不了的那條線是紅的。接進來的如果本身是列表，它的每一項都排進來。</p>
<p>列表直接接到只吃一個東西的插槽時，用的是第一項（數字的列表接到字串例外，會整串寫成 "1, 2, 3"）。圖片和路徑的列表只會運算被拿到的那一項，所以拿來切換素材不會拖慢速度。在 [[guide:loop_zone|迴圈區域]] 裡把「第幾次」接到取第幾項，就能每一輪拿不同的一項。</p>
<h3>例子：三句話輪流出現</h3>
<ol>
<li>加三個「字串」節點（輸入 ▸ 常數），各打一句話。</li>
<li>加「組成列表」，把三個字串一個一個拉到它左邊的長條插槽上，插槽會變成字串的顏色。</li>
<li>加「取第幾項」，列表接到它的「列表」，打開「超過就從頭再數」；它的輸出接到文字節點的「文字」。</li>
<li>加「場景時間」，把「秒」接到取第幾項的「第幾項」：每過一秒換下一句，三句輪完再從頭。</li>
</ol>
<p>把字串換成圖片或影片的節點，取第幾項的輸出接到「輸出」，就變成每秒換一張圖。</p>"""),

    "guide:noise": ("雜訊總覽", """<h1>雜訊總覽</h1>
<p>雜訊是很多效果的原料：雲、煙、火、水面、石頭、磁磚、顆粒、晃動、轉場。節點編輯器的「紋理」選單裡有很多種，這一頁把它們並排比較，挑一個最像你要的，再點進去看它的設定和示範。</p>
<p>它們的用法都一樣：沒接「向量」就鋪滿整個畫面；輸出的灰階接到「Color Ramp」上色、接到「設定透明度」當遮罩、接到「混合」的係數決定哪裡要混合；乘一個小數字加到座標上（向量數學 → UV 貼圖）就能把別的圖扭曲。要讓雜訊動起來，把「場景時間」接到演化、時間、W 或偏移。</p>
<h3>圖樣</h3>
<table cellspacing="0" cellpadding="4">
<tr><td><img src="demo:nodes_tex_truchet/0" width="150"></td><td>[[node:nodes/tex_truchet|Truchet 迷宮]]：管線、迷宮、規則又複雜的拼貼</td></tr>
</table>
<h3>連續的雜訊：雲、煙、地形</h3>
<table cellspacing="0" cellpadding="4">
<tr><td><img src="demo:nodes_tex_noise/0" width="150"></td><td>[[node:nodes/tex_noise|雜訊紋理]]：和 Blender 一樣的 Perlin 雜訊，從 Blender 搬過來的節點圖用它</td></tr>
<tr><td><img src="demo:nodes_tex_fractal_noise/0" width="150"></td><td>[[node:nodes/tex_fractal_noise|分形雜訊]]：可以選 Value／Simplex／Perlin，湍流像火、山脊像閃電</td></tr>
<tr><td><img src="demo:nodes_tex_ae_fractal/0" width="150"></td><td>[[node:nodes/tex_ae_fractal|AE 式分形雜訊]]：照 After Effects 的設定做，演化可以無縫循環</td></tr>
<tr><td><img src="demo:nodes_tex_domain_warp/0" width="150"></td><td>[[node:nodes/tex_domain_warp|域扭曲雜訊]]：捲曲的大理石、煙、墨水</td></tr>
<tr><td><img src="demo:nodes_tex_loop_noise/0" width="150"></td><td>[[node:nodes/tex_loop_noise|循環 Simplex 雜訊]]：一直重播看不出接縫的動畫，或可以拼貼的圖</td></tr>
<tr><td><img src="demo:nodes_tex_wavelet/0" width="150"></td><td>[[node:nodes/tex_wavelet|小波雜訊]]：疊很多層也清楚、縮小不閃的質感</td></tr>
<tr><td><img src="demo:nodes_tex_colored_noise/0" width="150"></td><td>[[node:nodes/tex_colored_noise|粉紅／布朗雜訊]]：照頻譜選的隨機；1D 接時間是自然的晃動</td></tr>
<tr><td><img src="demo:nodes_tex_gabor/0" width="150"></td><td>[[node:nodes/tex_gabor|Gabor 紋理]]：有方向的條紋：髮絲、拉絲金屬</td></tr>
<tr><td><img src="demo:nodes_tex_curl/0" width="150"></td><td>[[node:nodes/tex_curl|Curl 流線]]：像流體一樣打轉的流線和流場</td></tr>
</table>
<h3>格子和細胞</h3>
<table cellspacing="0" cellpadding="4">
<tr><td><img src="demo:nodes_tex_cells/0" width="150"></td><td>[[node:nodes/tex_cells|方塊雜訊]]：馬賽克、像素故障、磁磚</td></tr>
<tr><td><img src="demo:nodes_tex_hex/0" width="150"></td><td>[[node:nodes/tex_hex|六角／三角格雜訊]]：蜂巢、六角磚、低多邊形</td></tr>
<tr><td><img src="demo:nodes_tex_voronoi/0" width="150"></td><td>[[node:nodes/tex_voronoi|Voronoi 紋理]]：和 Blender 一樣的細胞：石紋、泡泡</td></tr>
<tr><td><img src="demo:nodes_tex_voronoi_edge/0" width="150"></td><td>[[node:nodes/tex_voronoi_edge|Voronoi 裂紋]]：細胞的邊：裂紋、龜甲</td></tr>
<tr><td><img src="demo:nodes_tex_worley/0" width="150"></td><td>[[node:nodes/tex_worley|Worley 組合]]：F1、F2−F1、碎裂…一個選單換樣子</td></tr>
<tr><td><img src="demo:nodes_tex_points/0" width="150"></td><td>[[node:nodes/tex_points|撒點紋理]]：星星、灰塵、雪</td></tr>
</table>
<h3>每個像素一個值：顆粒和抖動</h3>
<table cellspacing="0" cellpadding="4">
<tr><td><img src="demo:nodes_tex_white_noise/0" width="150"></td><td>[[node:nodes/tex_white_noise|白噪訊紋理]]：完全隨機的顆粒，像電視雪花</td></tr>
<tr><td><img src="demo:nodes_tex_blue_noise/0" width="150"></td><td>[[node:nodes/tex_blue_noise|藍噪聲紋理]]：最乾淨的抖動、顆粒、溶解轉場</td></tr>
<tr><td><img src="demo:nodes_tex_bayer/0" width="150"></td><td>[[node:nodes/tex_bayer|Bayer 有序抖動]]：老電腦、Game Boy 那種規則的網格</td></tr>
<tr><td><img src="demo:nodes_tex_ign/0" width="150"></td><td>[[node:nodes/tex_ign|交錯梯度噪聲]]：一行公式的抖動，非常快</td></tr>
</table>
<h3>怎麼挑</h3>
<ul>
<li>要會動又要無縫循環：[[node:nodes/tex_loop_noise|循環 Simplex 雜訊]]（時間循環），或 [[node:nodes/tex_ae_fractal|AE 式分形雜訊]] 打開循環演化。</li>
<li>要抖動、去掉漸層斷層：[[node:nodes/tex_blue_noise|藍噪聲紋理]]；要復古的網格感：[[node:nodes/tex_bayer|Bayer 有序抖動]]。</li>
<li>要一個自然晃動的數字（手持攝影、燭光閃爍）：[[node:nodes/tex_colored_noise|粉紅／布朗雜訊]] 選 1D，W 接時間。</li>
<li>從 Blender 搬過來的節點圖：用名字和 Blender 一樣的那幾個（雜訊紋理、Voronoi 紋理、白噪訊紋理、Gabor 紋理），結果和 Blender 一樣。</li>
</ul>"""),

    "guide:loop_zone": ("迴圈區域", """<h1>迴圈區域</h1>
<p><b>迴圈區域</b>讓中間的節點做好幾輪：同一個形狀複製十次、每次轉一點；模糊疊很多層；一個數字一輪一輪加上去。它和 Blender 的 Repeat Zone 很像。</p>
<h3>放一個迴圈區域</h3>
<ol>
<li>{{key:node.add_menu|Shift+A}} ▸ 工具 ▸ 迴圈區域（路徑效果裡也在 路徑 ▸ 重複）。會一次放兩個節點：<b>迴圈輸入</b>和<b>迴圈輸出</b>，中間有一塊紅色的底，那就是區域。</li>
<li>把要重複的東西接到迴圈輸入的「輸入」：圖片、路徑、數字、字串、列表都可以，插槽的顏色會變成接進來的種類。</li>
<li>設「次數」：中間的節點要做幾輪。</li>
<li>在紅色區域裡接節點，最後接到迴圈輸出；迴圈輸出接到後面的節點。</li>
</ol>
<h3>區域裡拿得到什麼</h3>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>插槽</th><th>是什麼</th></tr>
<tr><td>輸入</td><td>接進迴圈輸入的東西，每一輪都一樣</td></tr>
<tr><td>上一次的輸出</td><td>上一輪接到迴圈輸出的結果。第一輪是空的（數字的話就是插槽自己填的值）</td></tr>
<tr><td>第幾次</td><td>從 0 開始數</td></tr>
</table>
<p>迴圈輸出給的是<b>最後一輪</b>的結果。想把每一輪都留下來（例如畫出十個形狀），就在區域裡把「上一次的輸出」和這一輪的結果疊在一起（路徑用「相加」，圖片用「混合」），再接到迴圈輸出。</p>
<h3>每一輪不一樣</h3>
<ul>
<li><b>索引</b>：放在區域裡任何地方都可以（不用拉線），給「目前」是第幾輪、「總共」幾輪。拿它乘一個角度，每一輪就轉不同的角度。</li>
<li><b>隨機值</b>：在區域裡每一輪自己換一個隨機的數字。</li>
<li>要一個點一個點走過一條路徑：「取點數量」接到「次數」，區域裡用「取第幾個點」配「索引」。</li>
</ul>
<h3>例子：一圈花瓣</h3>
<ol>
<li>開一個路徑效果（見 [[guide:pathfx|路徑效果：改輪廓]]），放一個迴圈區域，「次數」設 12。</li>
<li>輸入接一個小的橢圓形狀。區域裡：「旋轉（矢量）」的角度接「索引 × 30」（用「數學」乘）。</li>
<li>「相加」把「上一次的輸出」和轉好的這一片疊起來，接到迴圈輸出：十二片排成一圈。</li>
</ol>"""),

    "guide:objects3d": ("3D 物件、燈光、陰影、父子關係", """<h1>3D 物件、燈光、陰影、父子關係</h1>
<p>[[guide:scene3d|3D 場景與攝影機]] 裡的片段都是平的。這一篇講真的立體的東西：有厚度的文字和形狀、立方體和球、匯入的模型，還有照亮它們的燈和投下的影子。這些都只在 3D 場景裡、而且要用顯卡畫。</p>
<h3>立體的文字和形狀</h3>
<p>在 3D 場景裡選取一個文字、形狀或鋼筆路徑片段，「屬性」的「立體」勾「啟用」：它被拉出<b>厚度 px</b>，邊緣有<b>倒角 px</b>，正面是它的顏色，側面比較暗。立體標題就是這樣做的。（立體的物件上不畫遮罩、效果、外框、陰影和背景；漸層和圖片填色只用第一個顏色。）</p>
<h3>基本形狀和模型</h3>
<ul>
<li>「基礎物件」▸ 3D 有立方體、球體、圓柱體、圓錐體、圓環，拖進場景就是一個立體物件。</li>
<li>「匯入模型…」：選一個 .obj、.gltf 或 .glb 檔（也可以直接把模型檔拖進視窗）。模型會存一份在專案裡。模型的動畫和骨架不會讀進來。</li>
<li>「表面圖片」：把一張圖片或一段影片貼在物件表面（立方體每一面一張，球、圓柱、圓錐、圓環包一圈）。</li>
</ul>
<h3>燈光和材質</h3>
<p>「基礎物件」▸ 3D 有三種燈：<b>平行光</b>（往同一個方向照，用旋轉決定方向，像太陽）、<b>點光源</b>（從它的位置往四面照，越遠越暗）、<b>環境光</b>（整個場景的底光）。場景裡有燈在播時就用這些燈；沒有的時候用內建的兩盞。</p>
<ul>
<li>燈的設定：顏色、強度 %。</li>
<li>物件要勾「<b>進階光照</b>」才會被燈照到、有金屬和反射：<b>金屬度 %</b>越高越像金屬，<b>粗糙度 %</b>越低越亮、越像鏡子。不開進階光照比較省效能。</li>
</ul>
<h3>陰影</h3>
<ol>
<li>選一盞燈，勾「<b>投射陰影</b>」，再調「陰影濃度 %」「陰影柔和 px」。</li>
<li>被這盞燈照到的立體物件和平面（圖片、影片、文字）就會投下陰影、也接收別人的陰影。</li>
<li>每個片段在「3D 陰影」可以分別關掉「投射」或「接收」：例如背景板只接收、不投射。</li>
</ol>
<p>最多四盞燈投射陰影；粒子不投射也不接收。</p>
<h3>父子關係</h3>
<p>「屬性」▸「形變」▸「父物件」選另一個片段：這個片段就跟著它移動、旋轉、縮放（不透明度不跟），像 After Effects。綁定的時候畫面上的位置不變，之後自己的位置、旋轉、縮放是相對父物件的值。</p>
<ul>
<li>想用一個看不見的東西帶著一組片段走：加一個「空物體」（基礎物件 ▸ 空物體）當父物件，只動它。</li>
<li>一般的平面畫面也能用，不一定要 3D；相機和燈光也能綁（例如相機綁在一個轉動的空物體上，就是繞著拍）。</li>
<li>父物件和子物件要在同一層（群組裡的片段只能綁群組裡的）。父物件也可以有自己的父物件。</li>
</ul>"""),
}
