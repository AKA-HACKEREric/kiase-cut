"""說明 Wiki: the pages of the help window, made from what the program knows about itself - the node menu's layout (nodemenu.py), every
filter's header (name, description, sockets, parameters: fx.py) and the 效果寫法 document. A page is an id and some HTML for a
QTextBrowser (ui/wiki_window.py shows them); nothing here needs Qt, so it is tested and can be exported alone.

Page ids: "home", "types" (the data types and their socket dots), "nodes" and "cat:<menu>" (a menu of the node editor's Add menu),
"node:<ref or key>" (one node), "fx" and "fxcat:<category>" (KiaseCut's own effects, which are nodes too), "format" (效果寫法).
Page ids and keys are the same (Chinese) in every language; what is shown goes through i18n, and the long words (guides, uses,
wiring rules) come from words_of(): wikidata.py, or wikidata_en.py in English."""
import glob
import html
import os
import re
from urllib.parse import quote, unquote

from . import assets, fx, nodegraph as ng, nodemenu, wikidata, wikidata_en, wikidemo
from .i18n import N_, language, tr

SCHEME = "wiki:"


def words_of():
    """The module with the long words in the interface's language."""
    return wikidata_en if language() == "en" else wikidata


def shown(text):
    """A name of the node menu as the interface shows it."""
    return tr(text, "node")


def listed(texts):
    return tr("、", "wiki").join(texts)


# What the socket dots mean, in the order of the legend: (key of nodegraph/kinds.SOCKET_COLORS, name, what it is)
TYPES = (
    ("image", N_("圖片"), N_("預乘透明度的 RGBA 圖：所有連線其實都是它，下面幾種只是對這張圖的不同解讀")),
    ("color", N_("顏色"), N_("RGBA 原樣；顏色常數是整張圖一個顏色")),
    ("float", N_("浮點（數值）"), N_("圖的明度當成一個數字，透明的地方是 0；遮罩就是黑白的浮點")),
    ("int", N_("整數"), N_("取整數的數值")),
    ("bool", N_("布林"), N_("開關：開是 1（整張白）、關是 0（黑）")),
    ("vector", N_("向量"), N_("圖的紅、綠、藍當成 X、Y、Z（整數向量也屬於這一種）")),
    ("menu", N_("選單"), N_("選項的編號，從 0 開始")),
    ("string", N_("字串"), N_("文字內容。不是圖片：接到文字節點的內容和字串節點；接到數字會讀成它寫的數字，數字、顏色、向量接到字串會寫成字")),
    ("font", N_("字體"), N_("字體檔。不是圖片：只能接到文字節點的字體")),
    ("outline", N_("矢量輪廓"), N_("形狀、文字、SVG 圖片、矢量節點給出的路徑。不是圖片：接到矢量節點（相加、布林運算…）")),
    ("sound", N_("聲音"), N_("一條軌道、bus 或 Master 的聲音。不是圖片：只能從「聲音來源」接到分析節點的「聲音」，中間可以經過繞線點")),
    ("list", N_("列表"), N_("照順序排的好幾個東西，整個列表是同一種：數字、字串、顏色、向量、圖片或路徑。插槽是方的；裝的不是數字時，顏色跟著裡面裝的那一種")),
)
PARAM_TYPES = {"float": (N_("數值"), "float"), "int": (N_("整數"), "int"), "bool": (N_("開關"), "bool"), "color": (N_("顏色"), "color"),
               "vec2": (N_("二維向量"), "vector"), "vec3": (N_("向量"), "vector"), "menu": (N_("選單"), "menu"), "curve": (N_("曲線"), None),
               "sound": (N_("聲音來源"), "sound"),
               "gradient": (N_("漸層"), None)}

# The nodes that are not filters, by (type, kind, op): what they are
SPECIAL = {
    (ng.INPUT, "", ""): N_("這個效果收到的片段畫面，節點圖的起點。"),
    (ng.PARAMS, "", ""): N_("把效果自己的參數接進節點圖（Blender 的群組輸入）：每個參數一個輸出，接到別的節點的參數欄位就把那個參數綁上來；"
                         "值顯示在「效果」面板，是這個效果自己的欄位。"),
    (ng.SOURCE, "image", ""): N_("一張圖片當來源。它在片段上的位置像遮罩一樣擺放。"),
    (ng.SOURCE, "video", ""): N_("一段影片當來源。位置像遮罩一樣擺放。"),
    (ng.SOURCE, "compound", ""): N_("一個複合片段當來源。"),
    (ng.SOURCE, "track", ""): N_("時間線上的一條軌道當來源。"),
    (ng.SOURCE, "waveform", ""): N_("把接進來的聲音畫成波形：現在這一刻前後一小段（「時間長度」）的樣子。樣式「線」是聲音本身的線；「填滿」是它擺動多寬，上下對稱。"
                                  "滿版高度是滿刻度（0 dB），小聲的聲音畫出來就矮。聲音是左右混合的單聲道。沒有接聲音、還沒選來源或來源已經不在時，畫的是靜音（一條平線）。"
                                  "位置和大小像形狀節點一樣擺放，輸出是透明底的圖片。"),
    (ng.SOURCE, "spectrum", ""): N_("把接進來的聲音畫成頻譜：左邊低頻、右邊高頻，高度是音量在「最低 dB」到「最高 dB」之間的位置。樣式有「長條」和「曲線」；"
                                  "「啟音」和「釋音」讓它升得快、落得慢。長條的數量由框的寬度、長條寬和間隔決定。聲音是左右混合的單聲道，沒有聲音時什麼都不畫（曲線是一條底線）。"
                                  "位置和大小像形狀節點一樣擺放，輸出是透明底的圖片。"),
    (ng.SOURCE, "spectrumdata", ""): N_("把頻譜當資料用：一張蓋滿整個片段的黑白圖，左邊是「最低 Hz」、右邊是「最高 Hz」，每一直欄的亮度是那個頻率現在的音量（黑 0、白 1），上下每一列都一樣。"
                                  "給置換、遮罩、紋理座標這類節點讀，自己做圖形。音量的算法和「頻譜」節點相同：同樣的設定下，亮度就是那裡長條的高度（包括為了好看而把高頻抬高一點）；"
                                  "它不做左右平滑。沒有聲音時整張是黑的。內部固定 1024 欄，所以預覽和匯出讀到的一樣。"),
    (ng.SOURCE, "text", ""): N_("文字產生器：字號、顏色、字距、對齊、外框等。內容可以接字串節點，字體可以接字體節點；也能當矢量輪廓接進矢量節點。"),
    (ng.SOURCE, "image", "svg"): N_("讀進一個 SVG 圖片，給出它的矢量輪廓，可以接到矢量節點。"),
    (ng.SOURCE, "vector", "add"): N_("矢量：把多個矢量（形狀、文字、SVG、其他矢量節點）的輪廓疊在一起。"),
    (ng.SOURCE, "vector", "boolean"): N_("矢量：把輪廓做布林運算：聯集、差集、交集、排除。"),
    (ng.SOURCE, "vector", "rotate"): N_("矢量：旋轉一個矢量，可以繞它自己的中心或畫面中心。"),
    (ng.SOURCE, "vector", "move"): N_("矢量：移動一個矢量。"),
    (ng.SOURCE, "vector", "scale"): N_("矢量：縮放一個矢量。"),
    (ng.SOURCE, "vector", "trim"): N_("路徑：取每條輪廓的一段（從幾 % 到幾 %），變成一條線。"),
    (ng.SOURCE, "vector", "points"): N_("路徑：沿著輪廓平均取幾個點，每個點畫成一個圓點。"),
    (ng.SOURCE, "vector", "instance"): N_("路徑：在「沿路徑取點」的每個點上放一份形狀，可以跟著路徑的方向轉。"),
    (ng.SOURCE, "vector", "loop_in"): N_("路徑：重複區域的輸入，和「重複輸出」之間的節點會被重複做「次數」次。"),
    (ng.SOURCE, "vector", "loop_out"): N_("路徑：重複區域的輸出，每一次的結果接回重複輸入再做一次。"),
    (ng.SOURCE, "vector", "for_in"): N_("路徑：迴圈區域的輸入，給輸入、上一次的輸出和第幾次，中間的節點做「次數」輪。"),
    (ng.SOURCE, "vector", "for_out"): N_("路徑：迴圈區域的輸出，給最後一輪的結果。"),
    (ng.SOURCE, "vector", "pick_point"): N_("路徑：從接進來的點裡拿第幾個點出來。"),
    (ng.SOURCE, "vector", "point_count"): N_("路徑：接進來的點有幾個，輸出一個數值。"),
    (ng.SOURCE, "vector", "line"): N_("路徑：一條直線，可以設定長度、旋轉、顏色和寬度。"),
    (ng.SOURCE, "vector", "iteration"): N_("路徑：迴圈裡現在是第幾次（從 0 開始），輸出一個數值。"),
    (ng.SOURCE, "vector", "iterate"): N_("路徑：把形狀一次次複製成好幾份縮小的自己（複製再複製），做出分形。"),
    (ng.SOURCE, "vector", "measure"): N_("路徑：量輪廓的長度、面積、寬高、中心、點數，輸出一個數值。"),
    (ng.SOURCE, "vector", "scatter"): N_("路徑：在輪廓的面積裡隨機撒點，每個點畫成一個圓點。"),
    (ng.SOURCE, "vector", "grid"): N_("路徑：在輪廓上鋪一張網格，取網格的點。"),
    (ng.SOURCE, "vector", "ripple"): N_("路徑：把輪廓一圈一圈往外（或往內）重複，畫成線。"),
    (ng.SOURCE, "vector", "simplify"): N_("路徑：刪掉輪廓上多餘的點，曲線會變成直線段。"),
    (ng.SOURCE, "vector", "taper"): N_("路徑：把輪廓變成一條粗細漸變的線（起點到終點）。"),
    (ng.SOURCE, "vector", "gradline"): N_("路徑：把輪廓畫成一條顏色從起點漸變到終點的線。"),
    (ng.SOURCE, "vector", "bend"): N_("路徑：把形狀彎到另一條路徑上，形狀的左右變成沿著路徑。"),
    (ng.SOURCE, "vector", "movepoints"): N_("路徑：把路徑自己的每個點推開（固定位移或雜訊），曲線的把手跟著點走。"),
    (ng.SOURCE, "vector", "vertices"): N_("路徑：取路徑自己的點（線和曲線的起點、終點），每個點畫成一個圓點。"),
    (ng.SOURCE, "vector", "appearance"): N_("路徑：改一個矢量的填色、外框色、外框寬、轉角、外框位置、線條端點和線型。"),
    (ng.SOURCE, "vector", "offset"): N_("路徑：把輪廓往外放大或往內縮小一個距離。"),
    (ng.SOURCE, "vector", "outline"): N_("路徑：把輪廓的外框變成一個有填色的形狀。"),
    (ng.SOURCE, "vector", "round"): N_("路徑：把輪廓的轉角磨成圓角。"),
    (ng.SOURCE, "vector", "reverse"): N_("路徑：把輪廓的方向倒過來。"),
    (ng.SOURCE, "vector", "mirror"): N_("路徑：把矢量左右或上下翻過去，可以留著原本的。"),
    (ng.SOURCE, "vector", "array"): N_("路徑：複製好幾份，每一份再位移、轉、縮放一點。"),
    (ng.SOURCE, "vector", "tile"): N_("路徑：把圖案一塊接一塊鋪滿一個範圍：方格、磚塊、六角或三角（Illustrator 的圖樣）。"),
    (ng.SOURCE, "vector", "wave"): N_("路徑：讓輪廓沿著正弦波左右晃。"),
    (ng.SOURCE, "vector", "random"): N_("路徑：把輪廓拆成一項一項，每一項各自隨機一點位置、角度、大小、透明度和顏色。"),
    (ng.SOURCE, "vector", "inked"): N_("路徑：把輪廓畫成一條線，粗細和顏色從起點、中間到終點一起變化，像毛筆或霓虹。"),
    (ng.SOURCE, "vector", "subdivide"): N_("路徑：把每一段線和曲線切成兩半，形狀不變但點數加倍，給膨脹／捏縮、移動點、鋸齒狀更多點可推。"),
    (ng.SOURCE, "vector", "smooth"): N_("路徑：把轉角變成穿過每個點的平滑曲線，方形變成軟墊。"),
    (ng.SOURCE, "vector", "zigzag"): N_("路徑：沿著輪廓一進一出地推，變成尖的鋸齒或圓的起伏（Illustrator 的鋸齒狀）。"),
    (ng.SOURCE, "vector", "warp"): N_("路徑：把整組形狀照樣式彎曲：弧形、拱形、旗形、魚眼、膨脹、擠壓…（Illustrator 的彎曲效果）。"),
    (ng.SOURCE, "vector", "freedistort"): N_("路徑：拉形狀外框的四個角，裡面的形狀跟著拉伸（Illustrator 的自由扭曲）。"),
    (ng.SOURCE, "vector", "blend"): N_("路徑：在兩個形狀之間補出好幾個中間的形狀，位置、形狀、顏色一步一步變（Illustrator 的漸變工具）。"),
    (ng.SOURCE, "vector", "morph"): N_("路徑：一個在兩個形狀之間的形狀，比例從 0 到 100 就是一個形狀變成另一個。"),
    (ng.SOURCE, "vector", "scribble"): N_("路徑：用來回的筆觸填滿形狀，像手畫的排線（Illustrator 的塗鴉）。"),
    (ng.SOURCE, "vector", "dash"): N_("路徑：把輪廓畫成虛線、點線或點劃線，位移接時間就是會走的螞蟻線。"),
    (ng.SOURCE, "vector", "arrow"): N_("路徑：在開放的線兩端加上箭頭；接在修剪路徑後面就是自己畫出來的箭頭。"),
    (ng.SOURCE, "vector", "spiral"): N_("路徑：畫一條從中間往外繞的螺旋線。"),
    (ng.SOURCE, "vector", "pathfinder"): N_("路徑：照疊起來的樣子把形狀切開或合起來：切成每一塊、剪除後方、合併同色、裁切、減去後方、減去前方、全部合成一個（Illustrator 的路徑管理員）。"),
    (ng.SOURCE, "vector", "slice"): N_("路徑：把形狀、文字或圖片隨機切成大小不一的碎片。"),
    (ng.SOURCE, "vector", "carry"): N_("路徑：移動線蓋到的碎片（或圖片亮的地方的碎片）：沿著線、往一個方向、推開或吸過去。"),
    (ng.SOURCE, "vector", "stagger"): N_("路徑：把輪廓拆成一個字、一個詞或一行，讓它們一個接一個從起點的位置、角度、大小、透明度動到定位。"),
    (ng.SOURCE, "vector", "twist"): N_("路徑：以中心為軸把輪廓扭轉，越靠近中心轉得越多，到範圍邊緣不轉。"),
    (ng.SOURCE, "vector", "bulge"): N_("路徑：像 Illustrator 的縮攏與膨脹，膨脹是點往中心縮、曲線往外鼓，捏縮相反。"),
    (ng.SOURCE, "vector", "noise"): N_("路徑：用平滑的雜訊把輪廓的每個點推開。"),
    (ng.SOURCE, "vector", "connect"): N_("路徑：用線把「沿路徑取點」的點一個接一個連起來。"),
    (ng.FONT, "", ""): N_("字體常數：一個字體檔。不是圖片，只能接到文字節點的字體。"),
    (ng.STRING, "", ""): N_("字串常數：一段文字。不是圖片，只能接到文字節點的內容。"),
    (ng.SOUND_SOURCE, "", ""): N_("聲音來源：在節點上選一個時間線或複合片段，再選它的一條軌道、bus 或 Master，給出效果和推桿之後的聲音。"
                               "來源自己的靜音和獨奏不算；送進 bus 的軌道靜音仍然算。聲音是左右混合的單聲道。"
                               "共用的 VFX Node 裡，每個用它的片段預設聽同一個來源。要讓每個片段各選自己的：把「參數輸入」接到這個節點的「來源」插槽"
                               "（或從插槽拉線出來新增「參數輸入」），它就變成效果參數，「效果」面板會出現「聲音來源」選單，每個片段各存各的（不能打關鍵幀）。"
                               "來源是用專案裡的軌道記的，效果搬到別的專案或軌道被刪掉時顯示「（已經不在）」，要重選。"),
    (ng.SOUND_LEVEL, "", ""): N_("電平 → 數值：在節點的頻譜上拉一個框，框裡最大聲的頻率有多大聲變成 0～1 的數值（框的下緣是 0、上緣是 1），"
                              "啟音和釋音是數值升上去、落下來要幾秒。出來的是一般的數值，數學、映射範圍、切換、模糊大小都能接。"
                              "它讀的是「片段在它那一層的位置 + 片段內時間」的聲音：來源在複合片段裡、讀它的片段在外層時，不會跟著那個複合片段在外層的位置或速度移動。"
                              "預覽在背景分析，算完前是 0（改框時先沿用舊的數值）；匯出會等分析完成，來源找不到時匯出報錯。"),
    (ng.VIEWER, "", ""): N_("編輯器的預覽看這個節點的結果。不會被匯出。"),
    (ng.REROUTE, "", ""): N_("繞線點：連線的一個彎，圖片原樣通過。用來整理線路。"),
    (ng.FRAME, "", ""): N_("框架／註解：圈起一群節點並寫上說明，不影響結果。"),
}
HOME = """<h1>離線維基</h1>
<p><b>第一次用 KiaseCut、或從來沒剪過片：從 <a href="wiki:sec%3Astart">入門</a> 開始。</b></p>
<p>知道想做什麼、不知道功能叫什麼：<a href="wiki:guide%3Awant">我想要…</a>。出問題了：<a href="wiki:guide%3Afaq">常見問題</a>。</p>
<h3>照程度學</h3>
<p>四個程度由淺到深，每一篇最上面寫著它的程度和「先看」哪幾篇。</p>
<ul>
<li><a href="wiki:sec%3Astart">入門</a>：剪片是什麼、認識畫面，做出第一支影片</li>
<li><a href="wiki:sec%3Abasic">初階</a>：時間線和預覽、文字樣式和字幕、效果、關鍵幀動畫和轉場、速度、常用的聲音處理</li>
<li><a href="wiki:sec%3Amid">中階</a>：遮罩、製圖頁、文字排版、關鍵幀曲線、效果進階、粒子、3D 場景、節拍對齊、混音台、匯出進階</li>
<li><a href="wiki:sec%3Aadv">進階</a>：自訂設定、文字動畫器、LFO、表達式、節點、迴圈區域、路徑效果、聲音接線、3D 物件和燈光、自己寫效果</li>
</ul>
<h3>查詢</h3>
<p>知道要找什麼時：<a href="wiki:sec%3Aedit">剪輯</a>、<a href="wiki:sec%3Afx">效果</a>、<a href="wiki:sec%3Anodes">節點</a>、<a href="wiki:keys">快速鍵一覽</a>，或用左邊的搜尋欄找節點、參數和說明。
節點和效果的頁面是從程式自己的資料產生的，和你現在用的版本一致。</p>"""
HOME_EN = """<h1>Offline Wiki</h1>
<p><b>New to KiaseCut, or never edited a video before? Start with <a href="wiki:sec%3Astart">Getting started</a>.</b></p>
<p>Know what you want to do but not what it is called: <a href="wiki:guide%3Awant">I want to…</a>. Something went wrong: <a href="wiki:guide%3Afaq">Common problems</a>.</p>
<h3>Learn by level</h3>
<p>Four levels from easy to deep; the top of every page says its level and which pages to read first.</p>
<ul>
<li><a href="wiki:sec%3Astart">Getting started</a>: what editing is, the screen, your first video</li>
<li><a href="wiki:sec%3Abasic">Basics</a>: the timeline and the preview, text styles and subtitles, effects, keyframe animation and transitions, speed, everyday sound work</li>
<li><a href="wiki:sec%3Amid">Intermediate</a>: masks, the Design page, typesetting, keyframe curves, more about effects, particles, 3D scenes, beat alignment, the mixer, more export options</li>
<li><a href="wiki:sec%3Aadv">Advanced</a>: settings, text animators, LFOs, expressions, nodes, loop zones, path effects, sound routing, 3D objects and lights, writing your own filters</li>
</ul>
<h3>Reference</h3>
<p>When you know what you are after: <a href="wiki:sec%3Aedit">Editing</a>, <a href="wiki:sec%3Afx">Effects</a>, <a href="wiki:sec%3Anodes">Nodes</a>, <a href="wiki:keys">All shortcuts</a>, or the search field on the left for nodes, parameters and help.
The node and effect pages are made from what the program knows about itself, so they match the version you are using.</p>"""


SHOTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wikishots")       # (ui/wikishots.py draws them, one folder a language)
SHOT = re.compile(r'src="shot:(\w+)"')


def shot_file(name, lang=None):
    """The screenshot `name` of the pages in the language (the interface's), or None when it is not drawn."""
    path = os.path.join(SHOTS, lang or ("en" if language() == "en" else "zh"), name + ".svgz")
    return path if os.path.exists(path) else None


def link(page, text):
    return f'<a href="{SCHEME}{quote(page, safe=":")}">{html.escape(text)}</a>'


LINK = re.compile(r"\[\[([^|\]]+)\|([^\]]+)\]\]")


SET_LINK = "set:"           # [[set:<page>/<field>|text]]: opens 設定 at that page (settings_dialog's @page key), pointing at the
                            # dialog's widget <field> (WikiWindow.open_settings); drawn with a ⚙ in front
SETTING = re.compile(r"\{\{setting:(\w+)(?:\|([^}]*))?\}\}")


def setting_target(pid):
    """(page, field) of a [[set:page/field|..]] link."""
    page, _, field = pid[len(SET_LINK):].partition("/")
    return page, field


def _settings():
    from PySide6.QtCore import QSettings
    return QSettings("KiaseCut", "KiaseCut")            # (MainWindow.SETTINGS)


def _number(key, default):
    return lambda s: int(s.value(key, default))


def _on(key, default=True):
    return lambda s: str(s.value(key, default)).lower() not in ("false", "0")


def _autosave_dir(s):
    from . import recovery
    if s.value("autosave_dir"):
        return str(s.value("autosave_dir"))
    return recovery.folder_in(str(s.value("root_dir"))) if s.value("root_dir") else None


# {{setting:<name>|what the page says by default}}: the default as written, or, when the user's 設定 differs, the default and what
# it is now. name: (where in 設定, read(QSettings) -> value (None: as made), the value as made, the value as words)
SETTING_VALUES = {
    "autosave_min": ("set:folders/autosave", _number("autosave_min", 5), 5, lambda v: tr("每 {n} 分鐘", "wiki").format(n=v)),
    "autosave_limit": ("set:folders/autosave_limit", _number("autosave_limit", 30), 30, lambda v: tr("{n} 份", "wiki").format(n=v)),
    "autosave_dir": ("set:folders/autosave_dir", _autosave_dir, None, str),
    "export_dir": ("set:project/export_dir", lambda s: str(s.value("export_dir") or "") or None, None, str),
    "preview_proxy": ("set:system/preview_proxy", _on("preview_proxy"), True, lambda v: tr("開著", "wiki") if v else tr("關著", "wiki")),
    "inertia_all": ("set:general/inertia_all", _number("inertia_all", 100), 100, lambda v: f"{v}%"),
}


def setting_words(name, said="", store=None):
    """What {{setting:name|said}} becomes: `said` while the setting is as made; else `said` marked as the default, and what it is
    now (with a link into 設定)."""
    where, read, made, words = SETTING_VALUES[name]
    try:
        now = read(store if store is not None else _settings())
    except Exception:                                   # (no Qt, a value that is not a number: as made)
        now = made
    if now is None or now == made:
        return said
    settings = link(where, tr("設定", "wiki"))
    if said and (said.startswith("預設") or "by default" in said):          # (a page that already says it is the default)
        return esc(tr("{said}（{settings}改過，目前是{now}）", "wiki")).replace("{said}", said).replace(
            "{settings}", settings).replace("{now}", esc(words(now)))
    if said:
        return esc(tr("預設{said}（{settings}改過，目前是{now}）", "wiki")).replace("{said}", said).replace(
            "{settings}", settings).replace("{now}", esc(words(now)))
    return esc(tr("（{settings}改過，目前是{now}）", "wiki")).replace("{settings}", settings).replace("{now}", esc(words(now)))


KEY_LINK = "key:"           # a key's link: opens 設定 ▸ 快速鍵 with its command picked
KEY_TOKEN = re.compile(r"\{\{key:([\w.]+)\|([^|}]*)(?:\|([^}]*))?\}\}")
# {{key:<command id>|<the key as the page writes it>[|<the key it is, when the page leaves part of it out: "W" of "Shift+Q／W">]}}
_PORTABLE = (("＋", "+"), (" ", ""), ("←", "Left"), ("→", "Right"), ("↑", "Up"), ("↓", "Down"), ("Delete", "Del"), ("PgDn", "PgDown"),
             ("＝", "="), ("－", "-"), ("−", "-"))
_SHOWN = (("PgDown", "PgDn"), ("Left", "←"), ("Right", "→"), ("Up", "↑"), ("Down", "↓"))


def key_portable(written):
    """"Shift＋←" → "Shift+Left": a key as shortcuts.py keeps it."""
    for a, b in _PORTABLE:
        written = written.replace(a, b)
    return written


def key_shown(portable):
    """"Shift+Left" → "Shift+←", "Del" → "Delete": a key as the pages write it."""
    parts = portable.split("+") if portable != "+" else ["+"]
    *mods, base = parts if not portable.endswith("++") else (portable[:-2].split("+") + ["+"])
    for a, b in _SHOWN:
        if base == a:
            base = b
    if base == "Del":
        base = "Delete"
    return "+".join(mods + [base])


def key_link(cid, text):
    return f'<a class="key" href="{SCHEME}{quote(KEY_LINK + cid, safe=":")}">{text}</a>'


def key_words(cid, written, portable=""):
    """What {{key:..}} becomes: the key as written while it is the user's; else the user's key and, small, the default; with no key
    at all the menu item (window commands) and that there is none. Each is a link into 設定 ▸ 快速鍵."""
    portable = portable or key_portable(written)
    try:
        from . import shortcuts
        cmd = shortcuts.BY_ID[cid]
        now = list(shortcuts.keys(cid))
    except Exception:                                   # (no Qt, an id that is gone: as written)
        return key_link(cid, esc(written))
    if portable in now:
        return key_link(cid, esc(written))
    default = key_shown(portable)
    if now:
        at = list(cmd.keys).index(portable) if portable in cmd.keys else 0
        return key_link(cid, esc(key_shown(now[min(at, len(now) - 1)]))) + \
            f"<small>{esc(tr('（預設 {key}）', 'wiki').format(key=default))}</small>"
    none = tr("（預設 {key}，你目前沒有設定鍵）", "wiki").format(key=default)
    if cmd.scope == "main":
        menu = re.sub(r"\(&\w\)", "", tr(cmd.group)) + " ▸ " + tr(cmd.label)
        return key_link(cid, esc(menu)) + f"<small>{esc(none)}</small>"
    return key_link(cid, f"<small>{esc(none)}</small>")


def plain_keys(text):
    """The keys of a page's source as it writes them (for searching the text)."""
    return KEY_TOKEN.sub(lambda m: m.group(2), SETTING.sub(lambda m: m.group(2) or "", text))


def expand(text):
    """[[page|text]] of the guides as links; [[node:blur|..]] is the page of builtin:blur; [[set:..|..]] opens 設定 (with a ⚙);
    {{setting:..}} says what a setting is now (setting_words)."""
    def one(m):
        page = m.group(1)
        if page.startswith("node:") and not page.startswith(("node:builtin:", "node:special:")):
            page = "node:builtin:" + page[len("node:"):]
        if page.startswith(SET_LINK):
            return link(page, "⚙ " + m.group(2))
        return link(page, m.group(2))
    text = KEY_TOKEN.sub(lambda m: key_words(m.group(1), m.group(2), m.group(3) or ""), text)
    return LINK.sub(one, SETTING.sub(lambda m: setting_words(m.group(1), m.group(2) or ""), text))


def page_of(url):
    """The page id a link ("wiki:...") points to ('' if it is not one)."""
    return unquote(url[len(SCHEME):]) if url.startswith(SCHEME) else ""


def colors():
    """The socket dots' colours - the node editor's own, so the legend is what is drawn there."""
    return ng.kinds.SOCKET_COLORS


def dot(kind, shape="single", size=14):
    """A socket dot as an image: "socket:<colour>:<shape>" (ui/wiki_window.py draws it as the node editor draws its sockets: "single" is
    a circle, "field" a diamond, "either" a diamond with a dot)."""
    return (f'<img src="socket:{colors().get(kind, "#888888").lstrip("#")}:{shape}" width="{size}" height="{size}" '
            'style="vertical-align: middle">')


# -- the pages as a tree ----------------------------------------------------------------------------
def _key(item):
    t, kind, op = item.get("type"), item.get("kind", ""), ("svg" if item.get("svg") else "path" if ng.is_drawn_path(item) else item.get("op", ""))
    return (t, kind if t in (ng.SOURCE,) else "", op)


def node_key(node):
    return "special:%s|%s|%s" % _key(node)


def node_refs():
    """Refs of the filters made for graphs (filters/nodes/*.glsl): fx.builtin_refs() has not got them, as the node editor's own list."""
    refs = ["builtin:nodes/" + os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(fx.PKG, "nodes", "*.glsl"))]
    return sorted(r for r in refs if r != ng.PICTURE)


def known_refs():
    return set(fx.builtin_refs(nodes=True)) | set(node_refs())


def categories():
    """[(menu label, [entries])] of the Add menu; an entry is ("node", ref or special key, name) or ("sub", label) for a nested menu's heading."""
    known = known_refs()
    out = []

    def walk(items, entries, sub=None):
        for it in items:
            if it == nodemenu.SEP:
                continue
            if it == nodemenu.PARTICLES:
                continue
            if it == nodemenu.SHAPES:
                entries.append(("node", "shapes", "形狀"))
            elif isinstance(it, str):
                if nodemenu.ref_of(it) in known:
                    entries.append(("node", nodemenu.ref_of(it), ng.short_name(fx.get(nodemenu.ref_of(it)).name)))
            elif it[0] == "node":
                ref = it[2].get("ref") if it[2].get("type") == ng.FILTER else None
                entries.append(("node", ref if ref in known else node_key(it[2]), it[1]))
                other = ng.pair_of(it[2])
                if other is not None:                    # (a zone: its output, added with it, has a page too)
                    oref = other.get("ref")
                    entries.append(("node", oref if oref in known else node_key(other),
                                    ng.short_name(fx.get(oref).name) if oref in known else dict(ng.VECOPS)[other["op"]]))
            else:
                entries.append(("sub", it[1]))
                walk(it[2], entries, it[1])
    for it in nodemenu.ROOT + nodemenu.AFTER:
        if not isinstance(it, str) and it[0] == "menu":
            entries = []
            walk(it[2], entries)
            out.append((it[1], entries))
    return out


def effect_categories():
    """[(category, [(ref, name)])] of the built-in filters the Add menu has no place for."""
    placed = nodemenu.placed()
    cats = {}
    for ref in sorted(known_refs()):
        if ref not in placed and ref != ng.PICTURE:
            d = fx.get(ref)
            cats.setdefault(d.category or "其他", []).append((ref, ng.short_name(d.name)))
    return sorted(cats.items())


def tree():
    """[(page id, title, [children])] for the list at the left of the window."""
    data = words_of()
    nodes = [("cat:" + label, shown(label), [("node:" + e[1], entry_name(e[1], e[2]), []) for e in entries if e[0] == "node"])
             for label, entries in categories()]
    effects = [("fxcat:" + cat, category_name(cat), [("node:" + ref, entry_name(ref, name), []) for ref, name in items])
               for cat, items in effect_categories()]
    children_of = {"nodes": nodes, "fx": effects}

    def section(sec):
        title, _, pages = data.SECTIONS[sec]
        return (sec, title, [section(pid) if pid in data.SECTIONS else (pid, page_title(pid), children_of.get(pid, [])) for pid in pages])
    return [("home", tr("首頁"), [])] + [section(sec) for sec in wikidata.LEVELS + (wikidata.REFERENCE,)]


def entry_name(key, name):
    """The shown name of a node of the lists: name is what categories() or effect_categories() gave for key."""
    if key == "shapes" or key.startswith("special:"):
        return shown(name)
    d = fx.get(key)
    return ng.short_name(fx.words(d, d.name))


def category_name(cat):
    """The shown name of a category of the effects list."""
    for ref, _ in dict(effect_categories()).get(cat, [])[:1]:
        d = fx.get(ref)
        if d.category:
            return fx.words(d, cat)
    return tr(cat)


# -- the pages ---------------------------------------------------------------------------------------
def esc(text):
    return html.escape(str(text))


def _default(d, p):
    v = p.default
    if p.type == "color" and isinstance(v, (list, tuple)):
        return "#" + "".join("%02x" % round(max(0, min(1, c)) * 255) for c in v[:3])
    if p.type == "bool":
        return tr("開", "wiki") if v else tr("關", "wiki")
    if p.type in ("curve", "gradient"):
        return "—"
    if isinstance(v, (list, tuple)):
        return ", ".join(("%g" % c) for c in v)
    if isinstance(v, float):
        return "%g" % v
    return fx.words(d, str(v)) if p.type == "menu" else str(v)


def _range(d, p):
    if p.type in ("float", "int", "vec2", "vec3"):
        return "%g ～ %g" % (p.lo, p.hi)
    if p.type == "menu":
        return listed(fx.words(d, i) for i in p.items)
    return ""


def params_table(d):
    rows = []
    for p in d.params:
        name, sock = PARAM_TYPES.get(p.type, (p.type, None))
        where = f'<br><small>{esc(tr("（面板：{panel}）").format(panel=fx.words(d, p.panel)))}</small>' if p.panel else ""
        rows.append(f"<tr><td>{dot(sock) if sock else ''} {esc(fx.words(d, p.label))}{where}</td><td>{esc(tr(name))}</td>"
                    f"<td>{esc(_default(d, p))}</td><td>{esc(_range(d, p))}</td></tr>")
    if not rows:
        return f'<p>{esc(tr("（沒有參數）"))}</p>'
    heads = (tr("參數", "wiki"), tr("種類", "wiki"), tr("預設", "wiki"), tr("範圍／選項"))
    return ('<table border="1" cellspacing="0" cellpadding="4"><tr>' + "".join(f"<th>{esc(h)}</th>" for h in heads) + "</tr>"
            + "".join(rows) + "</table>")


ACCEPTS = {"image": N_("任何圖片（顏色、影片、遮罩都行）"), "float": N_("數值：圖讀成明度，逐像素各讀自己那一點"),
           "color": N_("顏色：一張圖，或顏色常數"), "vector": N_("向量：圖的紅、綠、藍當 X、Y、Z"), "int": N_("整數"), "bool": N_("開關"),
           "menu": N_("選單的編號")}
LINKABLE = ((N_("逐像素（圖讀成明度或顏色）"), ("color", "float")), (N_("單一值（只讀圖的中心一點）"), ("bool", "int", "menu")),
            (N_("向量（讀圖中心的 R、G、B）"), ("vec2", "vec3")))


def wiring(d):
    """怎麼接: the sockets of a filter, what each takes, and which parameters take a link too - from the filter's header."""
    inputs = [("src", d.src_label)] + list(d.inputs)
    by_param = {n: pn for n, pn in d.input_param.items()}
    labels = {p.name: fx.words(d, p.label) for p in d.params}
    rows = []
    for name, label in inputs:
        kind = d.socket_type("in", name)
        notes = [tr(ACCEPTS[kind])] if kind in ACCEPTS else []
        if name in by_param:
            notes.append(tr("沒接線就用欄位「{field}」").format(field=labels.get(by_param[name], by_param[name])))
        if name in d.input_use:
            notes.append(tr("沒被選到時這條線不運算"))
        rows.append(f"<tr><td>{esc(tr('輸入', 'wiki'))}</td><td>{dot(kind)} {esc(fx.words(d, label))}</td>"
                    f"<td>{esc(tr('；', 'wiki').join(notes))}</td></tr>")
    for name, label in (d.outputs or [("", d.out_label)]):
        kind = d.socket_type("out", name)
        what = tr("一張圖片") if kind == "image" else tr(ACCEPTS[kind]) if kind in ACCEPTS else ""
        rows.append(f"<tr><td>{esc(tr('輸出', 'wiki'))}</td><td>{dot(kind)} {esc(fx.words(d, label))}</td><td>{esc(what)}</td></tr>")
    out = (f'<table border="1" cellspacing="0" cellpadding="4"><tr><th></th><th>{esc(tr("插槽"))}</th><th>{esc(tr("接什麼"))}</th></tr>'
           + "".join(rows) + "</table>")
    if len(d.outputs) > 1:
        out += f'<p><small>{esc(tr("每個輸出可以分別拉線；只有被接出去的輸出才會被運算。"))}</small></p>'
    extra = []
    for title, types in LINKABLE:
        names = [fx.words(d, p.label) for p in d.params if p.type in types and p.name not in by_param.values()]
        if names:
            extra.append(f"<li><b>{esc(tr(title))}</b>{esc(tr('：', 'wiki') + listed(names))}</li>")
    if extra:
        out += f'<p>{esc(tr("參數欄位也有自己的插槽，可以接線（接上後欄位由線決定）："))}</p><ul>' + "".join(extra) + "</ul>"
    return out


def recipes(key, name):
    """用法 and 接法範例 of a page from wikidata.USAGE (html; "" if it has none)."""
    got = words_of().USAGE.get(key.replace("builtin:", "", 1))
    if not got:
        return ""
    how, chains = got
    out = f"<h3>{esc(tr('怎麼用'))}</h3><p>{esc(how)}</p>"
    if chains:
        out += f"<h3>{esc(tr('接法範例'))}</h3><ul>" + "".join(f"<li>{esc(c).replace('＊', '<b>' + esc(name) + '</b>')}</li>" for c in chains) + "</ul>"
    note = tr("連線的通則見{rules}。").format(rules=link("rules", tr("連線規則")))
    return out + f"<p><small>{note}</small></p>"


SHOW_W, ARROW_W, ROW_W = 156, 28, 660          # (what was given, an arrow, three results: one row)


def caption_of(d, caption):
    """A demo picture's caption (saved as it was drawn: Chinese) in the interface's language."""
    name, eq, value = caption.partition(" = ")
    if eq and any(p.label == name for p in d.params):
        return fx.words(d, name) + eq + value
    if caption == "B" or any(label == caption for _, label in d.inputs):
        return fx.words(d, caption)
    return tr(caption, "demo")


def demo(ref):
    """示範: the node run on a sample picture - the pictures it was given, an arrow, then what it made (the pictures wikidemo drew)."""
    tiles = wikidemo.index().get(wikidemo.slug(ref))
    if not tiles:
        return ""
    d = fx.get(ref)
    cells, width = [], 0
    rows = []
    arrow_at = next((i for i, (_c, kind) in enumerate(tiles) if kind == "out"), 0) if any(k == "in" for _c, k in tiles) else -1
    for i, (caption, _kind) in enumerate(tiles):
        parts = []
        if i == arrow_at and i > 0:
            parts.append(("arrow", ARROW_W))
        parts.append((i, SHOW_W))
        need = sum(w for _, w in parts)
        if cells and width + need > ROW_W:
            rows.append(cells)
            cells, width = [], 0
        for item, w in parts:
            cells.append((item, w, tiles[item][0] if item != "arrow" else ""))
            width += w
    rows.append(cells)
    slug = wikidemo.slug(ref)
    out = ""
    for row in rows:
        out += '<table cellspacing="0" cellpadding="3"><tr>'
        for item, w, caption in row:
            if item == "arrow":
                out += f'<td width="{w}" align="center" valign="middle"><img src="demo:_arrow" width="22" height="22"></td>'
            else:
                out += f'<td width="{w}" align="center"><img src="demo:{slug}/{item}" width="{w - 6}"><br><small>{esc(caption_of(d, caption))}</small></td>'
        out += "</tr></table>"
    return f"<h3>{esc(tr('示範'))}</h3>" + out


def filter_page(ref):
    d = fx.get(ref)
    name = ng.short_name(fx.words(d, d.name))
    blender = ref.startswith("builtin:nodes/") or ref.startswith("builtin:blender_")
    where = tr("Blender 合成器的節點") if blender else tr("KiaseCut 的效果")
    if d.category:
        where += tr(" ・ 類別：{category}").format(category=fx.words(d, d.category))
    desc = esc(fx.words(d, d.description)).replace("\n", "<br>")
    return (f"<h1>{esc(name)}</h1><p><small>{esc(where)} ・ <code>{esc(ref)}</code></small></p>"
            f"<p>{desc or esc(tr('（沒有說明）'))}</p>{demo(ref)}{recipes(ref, name)}<h3>{esc(tr('怎麼接'))}</h3>{wiring(d)}"
            f"<h3>{esc(tr('參數', 'wiki'))}</h3>{params_table(d)}")


def special_page(key):
    t, kind, op = key[len("special:"):].split("|")
    label = shown(next((e[2] for _, entries in categories() for e in entries if e[0] == "node" and e[1] == key), kind or t))
    out = {ng.FONT: "font", ng.STRING: "string", ng.SOUND_SOURCE: "sound", ng.SOUND_LEVEL: "float"}.get(t, "outline" if t == ng.SOURCE and (kind in ("vector", "text") or op in ("svg", "path")) else "image")
    ins = ""
    if t == ng.SOURCE and kind == "vector":
        ins = tr("輸入：矢量輪廓（{dot}）").format(dot=dot("outline"))
    elif t == ng.SOUND_SOURCE:
        ins = tr("輸入：來源（{dot}，只接「聲音來源」種類的效果參數）").format(dot=dot("sound"))
    elif t == ng.SOUND_LEVEL or (t == ng.SOURCE and kind in ng.SOUND_PICTURES):
        ins = tr("輸入：聲音（{dot}）").format(dot=dot("sound"))
    if ins:
        ins = f"<p>{ins}</p>"
    what = tr(next((n for k, n, _ in TYPES if k == out), out))
    gives = tr("輸出：{dot} {type}").format(dot=dot(out), type=esc(what))
    if out == "outline":
        gives += esc(tr("（也可以當圖片用）"))
    text = SPECIAL.get((t, kind, op), "")
    return f"<h1>{esc(label)}</h1><p>{esc(tr(text) if text else '')}</p>{ins}<p>{gives}</p>{recipes(key, label)}"


def shapes_page():
    rows = [f"<li>{esc(tr(a.name, 'asset'))}</li>" for a in assets.ASSETS if a.cat == "shape"]
    intro = tr("內建的形狀來源，填充和外框都可以設定，也能換成圖片。輸出圖片，也能當矢量輪廓接進矢量節點。")
    return f"<h1>{esc(shown('形狀'))}</h1><p>{esc(intro)}</p><ul>" + "".join(rows) + "</ul>"


def node_page(key):
    if key == "shapes":
        return shapes_page()
    if key.startswith("special:"):
        return special_page(key)
    return filter_page(key)


def legend_row():
    """The dots in a row, each with its name below."""
    cells = "".join(f'<td align="center" width="70">{dot(k, size=24)}<br><small>{esc(re.split("（| [(]", tr(n))[0])}</small></td>'
                    for k, n, _ in TYPES)
    return f'<table cellspacing="0" cellpadding="4"><tr>{cells}</tr></table><br>'


def page_title(pid):
    titles = {"nodes": N_("節點目錄"), "fx": N_("效果清單"), "format": N_("效果寫法"), "types": N_("資料類型"), "rules": N_("連線規則"),
              "keys": N_("快速鍵一覽")}
    if pid in titles:
        return tr(titles[pid])
    data = words_of()
    return data.SECTIONS[pid][0] if pid in data.SECTIONS else data.GUIDES[pid][0]


def level_line(pid):
    """The line under a guide's title: its level, and the pages to read first."""
    sec = wikidata.LEVEL_OF.get(pid)
    if sec is None:
        return ""
    text = f'<b>{link(sec, words_of().SECTIONS[sec][0])}</b>'
    before = wikidata.BEFORE.get(pid)
    if before:
        text += esc(tr("　先看：", "wiki")) + listed([link(p, page_title(p)) for p in before])
    return f"<p>{text}</p>"


def reading_order():
    """Every page of the four levels, in the order they are meant to be read."""
    return [pid for sec in wikidata.LEVELS for pid in wikidata.SECTIONS[sec][2]]


def next_step(pid):
    """(text before, page, text after) of the line at the foot of a level's page: the next page to read; None at the very
    end; ('', None, ...) on pages not in a level."""
    order = reading_order()
    if pid not in order:
        return None
    at = order.index(pid)
    if at + 1 == len(order):
        return tr("四個程度到這裡全部結束。之後要找什麼，用搜尋或看", "wiki"), "sec:ref", tr("。", "wiki")
    nxt = order[at + 1]
    if wikidata.LEVEL_OF[nxt] == wikidata.LEVEL_OF[pid]:
        return tr("下一篇：", "wiki"), nxt, tr("。", "wiki")
    level, then = page_title(wikidata.LEVEL_OF[pid]), page_title(wikidata.LEVEL_OF[nxt])
    return (tr("{level}到這裡結束。下一篇：", "wiki").format(level=level), nxt,
            tr("（{level}的第一篇）。", "wiki").format(level=then))


def next_line(pid):
    """The 下一篇 line under a level's page, as HTML ('' for a page outside the levels)."""
    step = next_step(pid)
    if step is None:
        return ""
    before, page, after = step
    return f"<p>{esc(before)}{link(page, page_title(page))}{esc(after)}</p>"


def guide_page(pid):
    body = expand(words_of().GUIDES[pid][1])
    line = level_line(pid)
    at = body.find("</h1>")
    return (body[:at + 5] + line + body[at + 5:] if at >= 0 else line + body) + next_line(pid)


def section_page(sec):
    title, intro, pages = words_of().SECTIONS[sec]
    return f"<h1>{esc(title)}</h1><p>{esc(intro)}</p><ol>" + "".join(f"<li>{link(pid, page_title(pid))}</li>" for pid in pages) + "</ol>"


def shapes_row():
    """The three shapes of a socket, drawn, each with what it means."""
    cells = "".join(f'<td align="center" width="170">{dot("float", shape, 28)}<br><b>{esc(tr(n))}</b><br><small>{esc(tr(text))}</small></td>'
                    for shape, n, text in (("single", N_("圓點"), N_("整張圖一個值")), ("field", N_("菱形"), N_("每個像素各一個值（場）")),
                                           ("either", N_("菱形帶點"), N_("兩種都可以")), ("list", N_("方形"), N_("一個列表"))))
    return f'<table cellspacing="0" cellpadding="4"><tr>{cells}</tr></table>'


def types_page():
    rows = "".join(f"<tr><td>{dot(k)}</td><td>{esc(tr(name))}</td><td>{esc(tr(text))}</td></tr>" for k, name, text in TYPES)
    intro = tr("節點插槽上的點，顏色是資料類型。圖片、數字、顏色、遮罩可以互相接，接上去會自動轉換；字串、字體、矢量輪廓、聲音和列表不是圖片，能轉換的才接得上，轉不了的線會變紅。")
    kind = esc(tr("類型", "wiki"))
    return (f"<h1>{esc(tr('資料類型'))}</h1><p>{esc(intro)}</p>"
            + legend_row() + f"<h3>{esc(tr('點的形狀'))}</h3>" + shapes_row() + f"<h3>{kind}</h3>"
            + f'<table border="1" cellspacing="0" cellpadding="4"><tr><th></th><th>{kind}</th><th>{esc(tr("是什麼"))}</th></tr>'
            + rows + "</table>")


def category_page(label):
    for lab, entries in categories():
        if lab == label:
            body = ""
            for kind, key, *rest in entries:
                if kind == "sub":
                    body += f"<h3>{esc(shown(key))}</h3>"
                else:
                    body += f"<p>{link('node:' + key, entry_name(key, rest[0]))}<br><small>{esc(_summary(key))}</small></p>"
            return f"<h1>{esc(shown(label))}</h1>{body}"
    return ""


def _description(key):
    """All of what a node is for, in the interface's language."""
    if key == "shapes":
        return tr("內建的形狀")
    if key.startswith("special:"):
        t, kind, op = key[len("special:"):].split("|")
        text = SPECIAL.get((t, kind, op), "")
        return tr(text) if text else ""
    d = fx.get(key)
    return fx.words(d, d.description)


def _summary(key):
    text = _description(key)
    if key == "shapes" or key.startswith("special:"):
        return text
    text = text.replace("節點用：", "").replace("For nodes: ", "")
    limit = 90 if language() != "en" else 170
    return text if len(text) < limit else text[:limit - 2] + "…"


def effects_page(cat=None):
    if cat is None:
        intro = tr("KiaseCut 自己的效果（Blender 的合成器沒有的），依類別列出。它們也都能在節點編輯器的「KiaseCut 效果」選單加成節點。")
        return f"<h1>{esc(tr('效果清單'))}</h1><p>{esc(intro)}</p>" + "".join(
            f"<p>{link('fxcat:' + c, category_name(c))}{esc(tr('（{n}）').format(n=len(items)))}</p>" for c, items in effect_categories())
    items = dict(effect_categories()).get(cat, [])
    return f"<h1>{esc(category_name(cat))}</h1>" + "".join(
        f"<p>{link('node:' + ref, entry_name(ref, name))}<br><small>{esc(_summary(ref))}</small></p>" for ref, name in items)


def keys_page():
    """Every command that has a key, by group, with the keys in use now (the shortcut set chosen in the settings)."""
    from . import shortcuts                   # (it needs Qt for the key names: only when the page is opened)
    intro = tr("KiaseCut 每一個有快速鍵的指令，照類別列出；顯示的是現在用的鍵，改過的也照改過的列。"
               "預覽、時間線、節點編輯器這些類別的鍵，只在滑鼠停在那個地方時有用。鍵可以在 設定 ▸ 快速鍵 改。")
    groups = {}
    for c in shortcuts.COMMANDS:
        keys = shortcuts.text(c.id)
        if keys:
            groups.setdefault(c.group, []).append((tr(c.label), keys))
    head = f'<tr><th>{esc(tr("指令", "wiki"))}</th><th>{esc(tr("鍵", "wiki"))}</th></tr>'
    body = "".join(f"<h3>{esc(tr(g))}</h3>" + '<table border="1" cellspacing="0" cellpadding="4">' + head
                   + "".join(f"<tr><td>{esc(label)}</td><td>{esc(keys)}</td></tr>" for label, keys in rows) + "</table>"
                   for g, rows in groups.items())
    return f"<h1>{esc(tr('快速鍵一覽'))}</h1><p>{esc(intro)}</p>" + body


def format_page():
    try:
        with open(fx.doc_path(), encoding="utf-8") as fh:
            return fh.read()
    except OSError as exc:
        return tr("找不到說明文件：{exc}").format(exc=exc)


def render(page):
    """(kind, text) of a page: ("html", ...) or ("markdown", ...)."""
    data = words_of()
    home = HOME_EN if language() == "en" else HOME
    if page == "format":
        step = next_step(page)
        foot = f"\n\n{step[0]}[{page_title(step[1])}]({SCHEME}{quote(step[1], safe=':')}){step[2]}\n" if step else ""
        return "markdown", format_page() + foot
    if page == "home" or not page:
        return "html", home
    if page in data.SECTIONS:
        return "html", section_page(page)
    if page in data.GUIDES:
        return "html", guide_page(page)
    if page == "types":
        return "html", types_page() + next_line(page)
    if page == "keys":
        return "html", keys_page()
    if page == "rules":
        return "html", expand(data.RULES) + next_line(page)
    if page == "nodes":
        intro = tr("每個節點的用法、接法、插槽和參數，照 Blender 5.2 合成器 Add 選單的順序。")
        return "html", f"<h1>{esc(tr('節點目錄'))}</h1><p>{esc(intro)}</p>" + "".join(
            f"<p>{link('cat:' + lab, shown(lab))}{esc(tr('（{n}）').format(n=sum(1 for k, *_ in entries if k == 'node')))}</p>"
            for lab, entries in categories())
    if page == "fx":
        return "html", effects_page()
    kind, _, rest = page.partition(":")
    if kind == "cat":
        return "html", category_page(rest)
    if kind == "fxcat":
        return "html", effects_page(rest)
    if kind == "node":
        return "html", node_page(rest)
    return "html", home


def search(text, limit=60):
    """[(page id, title, what matched)] of the nodes whose name, description or parameter names hold `text` (as they are shown;
    the nodes' own names find them too)."""
    text = text.strip().lower()
    if not text:
        return []
    data = words_of()
    found = []
    for lab, entries in categories():
        for kind, key, *rest in entries:
            if kind == "node":
                found.append((key, rest[0], shown(lab)))
    for cat, items in effect_categories():
        found += [(ref, name, tr("KiaseCut 效果 ▸ {category}").format(category=category_name(cat))) for ref, name in items]
    out = []
    for pid, (title, body) in data.GUIDES.items():
        plain = re.sub(r"<[^>]+>", "", plain_keys(body))
        if text in title.lower() or text in plain.lower():
            level = data.SECTIONS[wikidata.LEVEL_OF[pid]][0] if pid in wikidata.LEVEL_OF else tr("說明", "wiki")
            out.append((pid, tr("{title}　（{level}）").format(title=title, level=level), ""))
    for key, original, where in found:
        name = entry_name(key, original)
        hay = [name, original, key]
        if key.startswith("special:") or key == "shapes":
            hay.append(_summary(key))
        else:
            d = fx.get(key)
            labels = [p.label for p in d.params] + [lbl for _, lbl in d.inputs]
            hay += [_description(key)] + [fx.words(d, lbl) for lbl in labels]
            hay += list(data.USAGE.get(key.replace("builtin:", "", 1), ("", ()))[:1])
        hit = next((h for h in hay if text in h.lower()), None)
        if hit is not None:
            out.append(("node:" + key, tr("{name}　（{where}）").format(name=name, where=where), "" if hit in (name, original) else hit))
            if len(out) >= limit:
                break
    return out
