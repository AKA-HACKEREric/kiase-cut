"""Screenshots of the 說明 Wiki's pages (<img src="shot:name">), drawn from the real window and saved as compressed SVG
(kiasecut/wikishots/<language>/<name>.svgz; the help window draws them sharp at any pixel ratio: ui/wiki_window.shot_image).

    python -m kiasecut.ui.wikishots [--lang zh|en] [name ...]      (no names: all of them; both languages unless --lang)

A tool for whoever changes the interface (run it again and commit the pictures), not something the program runs: each language is
drawn in a process of its own, offscreen, held in a home of its own as a test is (tests/apart.py; so the settings, the Library and the layouts are the defaults and
nothing of the user's is touched), from a scratch project made of the built-in test pictures, a title and a short tune made here.
SHOTS says what each picture is; marks (numbered dots) are drawn into the SVG itself."""
import gzip
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # (the kiasecut package: this file is in its ui/)
OUT = os.path.join(HERE, "wikishots")
LANGS = ("zh", "en")
WINDOW = (1600, 900)
MARK = "#e0a040"

WORDS = {                                             # (the scratch project's own names, in each language)
    "zh": {"title": "城市的一天", "city": "城市", "lines": "線條", "music": "音樂", "trip": "旅行"},
    "en": {"title": "A day in the city", "city": "City", "lines": "Lines", "music": "Music", "trip": "Trip"},
}


# -- the scratch project -------------------------------------------------------------------------------------------------------
def tune(path, seconds=12.0, rate=48000):
    """A short tune of plain tones (a chord a beat, a melody over it), so a sound clip has a waveform to show."""
    import numpy as np
    t = np.arange(int(seconds * rate)) / rate
    beat = 0.5
    chords = ((220.0, 277.18, 329.63), (196.0, 246.94, 293.66), (174.61, 220.0, 261.63), (196.0, 246.94, 293.66))
    melody = (440.0, 493.88, 554.37, 493.88, 440.0, 392.0, 440.0, 329.63)
    out = np.zeros_like(t)
    n = int(beat * rate)
    for i in range(int(seconds / beat)):
        s = slice(i * n, (i + 1) * n)
        tt = t[s] - i * beat
        env = np.exp(-tt * 4.0)
        chord = chords[(i // 4) % len(chords)]
        out[s] += sum(np.sin(2 * math.pi * f * tt) for f in chord) * 0.12 * env
        out[s] += np.sin(2 * math.pi * melody[i % len(melody)] * tt) * 0.25 * np.exp(-tt * 2.5)
    data = (np.clip(out, -1, 1) * 32000).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.repeat(data, 2).tobytes())


def make_project(folder, lang):
    """The project the pictures are taken of: two test pictures on V1, a title on V2, the tune on A1 (with a fade-out)."""
    from .. import assets, edit, library, project, workspace
    words = WORDS[lang]
    path = os.path.join(folder, words["title"], words["title"] + workspace.EXT)
    os.makedirs(os.path.dirname(path))
    p = project.new(1920, 1080, 30)
    workspace.ensure_info(p, path)
    media = workspace.media_dir(os.path.dirname(path))
    s = 1_000_000
    os.makedirs(media, exist_ok=True)
    pictures = []
    for key, test in (("city", "example-wiki-scene"), ("lines", "example-wiki-scene2")):
        pictures.append(os.path.join(media, words[key] + ".png"))
        shutil.copyfile(assets.test_source(test), pictures[-1])
    city_item, lines_item = library.add_files(p, pictures)
    city = library.place(p, p, city_item["id"], None, 0)
    city["duration_us"] = 6 * s
    lines = library.place(p, p, lines_item["id"], city_track(p, city), 6 * s)
    lines["duration_us"] = 4 * s
    text = edit.add_text(p, 0, words["title"], 4 * s)
    text["text"]["size"] = 12.0
    text["transform"]["y"] = 0.25
    music = os.path.join(media, words["music"] + ".wav")
    tune(music)
    item = library.add_files(p, [music])[0]
    snd = library.place(p, p, item["id"], None, 0)
    snd["duration_us"] = 10 * s
    edit.set_keys(p, snd["id"], "clip", "volume", [[7 * s, 0.6, 0, 0, 0, 0], [10 * s - 1, 0.0, 0, 0, 0, 0]])
    p["duration_us"] = project.end_us(p["tracks"])
    workspace.save(p, path, backup=False)
    return path, {"city": city["id"], "lines": lines["id"], "text": text["id"], "music": snd["id"]}


def city_track(p, clip):
    return next(t["id"] for t in p["tracks"] if any(c is clip for c in t["clips"]))


# -- drawing -------------------------------------------------------------------------------------------------------------------
def wait(app, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


def save(name, lang, widget, rect=None, width=None, marks=(), raster=False):
    """widget's rect (its own coordinates; all of it when None) as an SVG `width` px wide (its own size when None), with marks
    [(number, QPoint in widget coordinates)] on top, written compressed to OUT/<lang>/<name>.svgz. raster: the widget as one picture
    (twice the shown size) inside the SVG - for a whole window: Qt's SVG output does not clip, so a window's parts drawn as shapes
    spill over each other; a single widget or a dialog is drawn as shapes."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, QRect, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QPainter, QPen, QRegion
    from PySide6.QtSvg import QSvgGenerator
    rect = rect or widget.rect()
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.WriteOnly)
    gen = QSvgGenerator()
    gen.setOutputDevice(buf)
    gen.setSize(rect.size())
    gen.setViewBox(QRect(0, 0, rect.width(), rect.height()))
    p = QPainter(gen)
    if raster:
        from PySide6.QtCore import QRectF as _R
        from PySide6.QtGui import QImage
        scale = 2.0 * (width or rect.width()) / rect.width()
        img = QImage(round(rect.width() * scale), round(rect.height() * scale), QImage.Format_RGB32)
        q = QPainter(img)
        q.setRenderHint(QPainter.SmoothPixmapTransform)
        q.scale(scale, scale)
        widget.render(q, QPoint(0, 0), QRegion(rect))
        q.end()
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(_R(0, 0, rect.width(), rect.height()), img)
    else:
        widget.render(p, QPoint(-rect.x(), -rect.y()))     # (all of it, moved: a source region leaves parts unpainted in an SVG)
    p.setRenderHint(QPainter.Antialiasing)
    font = QFont()
    font.setPixelSize(17)
    font.setBold(True)
    p.setFont(font)
    for number, at in marks:
        c = at - rect.topLeft()
        box = QRectF(c.x() - 14, c.y() - 14, 28, 28)
        p.setPen(QPen(QColor("#1a1a1a"), 2))
        p.setBrush(QColor(MARK))
        p.drawEllipse(box)
        p.setPen(QColor("#1a1a1a"))
        p.drawText(box, Qt.AlignCenter, str(number))
    p.end()
    buf.close()
    text = re.sub(r'data:image/png;base64,([A-Za-z0-9+/=\s]+)', smaller, bytes(data).decode("utf-8"))
    w = width or rect.width()
    h = round(rect.height() * w / rect.width())
    text = re.sub(r'(<svg\b[^>]*?)\swidth="[^"]*"\s+height="[^"]*"', rf'\1 width="{w}px" height="{h}px"', text, count=1)
    os.makedirs(os.path.join(OUT, lang), exist_ok=True)
    with open(os.path.join(OUT, lang, name + ".svgz"), "wb") as fh:
        fh.write(gzip.compress(text.encode("utf-8"), 9, mtime=0))       # (the same bytes every time the picture is the same)
    print(name, lang, w, "x", h, flush=True)


def smaller(m, limit=40_000, quality=88):
    """A big picture inside the SVG (the preview's frame, a thumbnail) as a JPEG: a photo-like PNG barely shrinks."""
    import base64
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImage
    raw = base64.b64decode(re.sub(r"\s", "", m.group(1)))
    if len(raw) < limit or len(raw) > 400_000:              # (small ones, and a whole window drawn as a picture: kept sharp as PNG)
        return m.group(0)
    img = QImage.fromData(raw, "PNG")
    if img.isNull() or img.hasAlphaChannel() and not img.allGray() and _has_holes(img):
        return m.group(0)
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.WriteOnly)
    img.convertToFormat(QImage.Format_RGB32).save(buf, "JPEG", quality)
    buf.close()
    out = bytes(data)
    return m.group(0) if len(out) >= len(raw) else "data:image/jpeg;base64," + base64.b64encode(out).decode("ascii")


def _has_holes(img):
    """Whether a picture is see-through anywhere (then it stays a PNG); looked at on a grid, not every pixel."""
    step = max(1, min(img.width(), img.height()) // 64)
    return any(img.pixelColor(x, y).alpha() < 255 for y in range(0, img.height(), step) for x in range(0, img.width(), step))


def title_middle(widget, window):
    """The middle of a panel's title bar (where no words are), in window coordinates."""
    from PySide6.QtCore import QPoint
    return widget.mapTo(window, QPoint(widget.width() // 2, 12))


def span(window, *widgets, grow=0):
    """The rect (window coordinates) around widgets."""
    from PySide6.QtCore import QPoint, QRect
    r = QRect()
    for w in widgets:
        r = r.united(QRect(w.mapTo(window, QPoint(0, 0)), w.size()))
    return r.adjusted(-grow, -grow, grow, grow).intersected(window.rect())


def panel(widget, window):
    """The panel (dock) a widget is in: its outermost ancestor below the window's central parts that is still a panel's size."""
    w = widget
    while w.parentWidget() is not None and w.parentWidget() is not window and w.parentWidget().width() < window.width() * 0.6 \
            and w.parentWidget().height() < window.height() * 0.75:
        w = w.parentWidget()
    return w


# -- the pictures ------------------------------------------------------------------------------------------------------------
def shot_start_screen(ctx):
    win = ctx.win
    ctx.select("text", 1.0)
    bar = win.menuBar()
    last = bar.actionGeometry(bar.actions()[-1])
    from PySide6.QtCore import QPoint
    marks = [(1, bar.mapTo(win, QPoint(last.right() + 24, last.center().y()))),
             *((n, title_middle(panel(w, win), win)) for n, w in ((2, win.library), (3, win.preview), (4, win.inspector),
                                                                   (5, win.timeline)))]
    save("start_screen", ctx.lang, win, width=680, marks=marks, raster=True)


def shot_start_new_project(ctx):
    from .project_dialogs import NewProjectDialog
    dlg = NewProjectDialog(ctx.win, ctx.folder, place=False)
    dlg.show()
    wait(ctx.app, 0.5)
    save("start_new_project", ctx.lang, dlg, width=min(560, dlg.width()))
    dlg.close()


def shot_start_tracks(ctx):
    ctx.narrow()
    ctx.select(None, 2.0)
    tl = ctx.win.timeline
    save("start_tracks", ctx.lang, tl, rect=ctx.rows(tl), width=640)
    ctx.narrow(None)


def shot_start_ripple(ctx):
    from .. import edit
    win, s = ctx.win, 1_000_000
    ctx.narrow()
    win.apply("分割", edit.split, ctx.ids["city"], 2 * s)
    second = next(c for t in win.container()["tracks"] for c in t["clips"]
                  if c["id"] != ctx.ids["city"] and c["start_us"] == 2 * s and c["type"] == "image")
    ctx.select_id(second["id"], 4.0)
    tl = win.timeline
    save("start_ripple_before", ctx.lang, tl, rect=ctx.rows(tl), width=640)
    win.apply("波紋向左裁剪", edit.trim_to, [second["id"]], 4 * s, "start", True)
    ctx.select_id(second["id"], 2.0)
    save("start_ripple_after", ctx.lang, tl, rect=ctx.rows(tl), width=640)
    win.do_undo()
    win.do_undo()
    ctx.narrow(None)


def shot_start_text(ctx):
    win = ctx.win
    ctx.select("text", 1.0)
    rect = span(win, panel(win.preview, win), panel(win.inspector, win))
    save("start_text", ctx.lang, win, rect=rect, width=680, raster=True)


def shot_start_volume(ctx):
    ctx.narrow()
    ctx.select("music", 8.0)
    tl = ctx.win.timeline
    save("start_volume", ctx.lang, tl, rect=ctx.rows(tl), width=640)
    ctx.narrow(None)


def shot_start_export(ctx):
    from .export_dialog import ExportDialog
    win = ctx.win
    path = "/".join(("~", "Documents", "KiaseCut", ctx.words["title"], "Exports", ctx.words["title"] + ".mp4"))     # (not the scratch folder)
    dlg = ExportDialog(win, path, win.fps, win.length, None, None, 1920, 1080)
    dlg.show()
    wait(ctx.app, 0.5)
    save("start_export", ctx.lang, dlg, width=min(560, dlg.width()))
    dlg.close()


def shot_start_missing(ctx):
    import copy
    from .. import relink
    from .relink_dialog import RelinkDialog
    proj = copy.deepcopy(ctx.win.proj)
    gone = "~/Videos/" + ctx.words["trip"] + ".mp4"                     # (a path that is nowhere, written as people read it)
    for it in proj["library"]["items"]:
        if it.get("kind") == "audio":
            it["path"] = gone
    for t in proj["tracks"]:
        for c in t["clips"]:
            if c["id"] == ctx.ids["music"]:
                c["media"]["path"] = gone
    dlg = RelinkDialog(ctx.win, proj, relink.missing(proj), opening=True)
    dlg.resize(760, dlg.sizeHint().height())
    dlg.show()
    wait(ctx.app, 0.5)
    save("start_missing", ctx.lang, dlg, width=min(600, dlg.width()))
    dlg.close()


def inspector_page(ctx, key, cat, at_s, name):
    """The 屬性 panel on one of its pages (category cat) with clip `key` selected."""
    win = ctx.win
    ctx.select(key, at_s)
    win.panels.show("inspector")
    win.inspector.set_category(cat, remember=False)
    wait(ctx.app, 0.5)
    save(name, ctx.lang, panel(win.inspector, win), width=360)


def shot_basic_text_look(ctx):
    inspector_page(ctx, "text", "look", 1.0, "basic_text_look")


def shot_basic_speed(ctx):
    inspector_page(ctx, "music", "time", 1.0, "basic_speed")


def shot_basic_keyframes(ctx):
    """The title sliding in from the left: halfway, in the preview and the 屬性's 形變 page; then the timeline with its keyframes."""
    from .. import edit
    win, s = ctx.win, 1_000_000
    win.apply("關鍵幀", edit.set_keys, ctx.ids["text"], "transform", "x", [[0, -2.0, 0, 0, 0, 0], [2 * s, 0.0, 0, 0, 0, 0]])
    ctx.select("text", 1.0)
    win.inspector.set_category("transform", remember=False)
    wait(ctx.app, 0.5)
    rect = span(win, panel(win.preview, win), panel(win.inspector, win))
    save("basic_keyframes", ctx.lang, win, rect=rect, width=680, raster=True)
    ctx.narrow()
    ctx.select("text", 1.0)
    tl = win.timeline
    save("basic_keyframes_timeline", ctx.lang, tl, rect=ctx.rows(tl), width=640)
    ctx.narrow(None)
    win.do_undo()


def shot_mid_masks(ctx):
    """The city picture with a soft round mask: the preview and the 遮罩 panel."""
    from .. import edit
    win = ctx.win
    cid = ctx.ids["city"]
    win.apply("遮罩", edit.set_mask, cid, "circle")
    win.apply("羽化", edit.set_param, cid, "mask", "feather", 0.3)
    win.apply("大小", edit.set_param, cid, "mask", "w", 0.6)
    ctx.select("city", 1.0)
    win.panels.show("mask")
    wait(ctx.app, 1.0)
    rect = span(win, panel(win.preview, win), panel(win.mask_panel, win))
    save("mid_masks", ctx.lang, win, rect=rect, width=680, raster=True)
    for _ in range(3):
        win.do_undo()


def shot_mid_keysheet(ctx):
    """The 關鍵幀 panel with the title's keyframes (position X, and opacity)."""
    from .. import edit
    win, s = ctx.win, 1_000_000
    tid = ctx.ids["text"]
    win.apply("關鍵幀", edit.set_keys, tid, "transform", "x", [[0, -2.0, 0, 0, 0, 0], [2 * s, 0.0, 0, 0, 0, 0]])
    win.apply("關鍵幀", edit.set_keys, tid, "transform", "opacity", [[0, 0.0, 0, 0, 0, 0], [1 * s, 1.0, 0, 0, 0, 0],
                                                                    [3 * s, 1.0, 0, 0, 0, 0], [4 * s - 1, 0.0, 0, 0, 0, 0]])
    ctx.narrow()
    ctx.select("text", 1.0)
    win.panels.show("keysheet")
    wait(ctx.app, 1.5)
    save("mid_keysheet", ctx.lang, panel(win.keysheet, win), width=640, raster=True)
    ctx.narrow(None)
    win.do_undo()
    win.do_undo()


def shot_mid_text_adv(ctx):
    inspector_page(ctx, "text", "textadv", 1.0, "mid_text_adv")


def shot_mid_export_more(ctx):
    from .export_dialog import ExportDialog
    win = ctx.win
    path = "/".join(("~", "Documents", "KiaseCut", ctx.words["title"], "Exports", ctx.words["title"] + ".mp4"))
    dlg = ExportDialog(win, path, win.fps, win.length, None, None, 1920, 1080)
    dlg.more.setChecked(True)
    dlg.show()
    wait(ctx.app, 0.5)
    dlg.adjustSize()
    wait(ctx.app, 0.3)
    save("mid_export_more", ctx.lang, dlg, width=min(560, dlg.width()))
    dlg.close()


def shot_adv_text_anim(ctx):
    """A text animator (letters fading up as the range's offset moves): the 文字進階 page scrolled to it, with the preview halfway."""
    from PySide6.QtWidgets import QScrollArea
    from .. import edit, textanim
    win, s = ctx.win, 1_000_000
    tid = ctx.ids["text"]
    win.apply("新增動畫器", edit.add_animator, tid)
    win.apply("動畫器", edit.set_param, tid, "text", textanim.key(1, "opacity"), 0.0)
    win.apply("動畫器", edit.set_param, tid, "text", textanim.key(1, "pos_y"), 40.0)
    win.apply("動畫器", edit.set_keys, tid, "text", textanim.key(1, "offset"), [[0, 0.0, 0, 0, 0, 0], [2 * s, 1.0, 0, 0, 0, 0]])
    ctx.select("text", 1.0)
    win.panels.show("inspector")
    win.inspector.set_category("textadv", remember=False)
    wait(ctx.app, 0.5)
    for area in panel(win.inspector, win).findChildren(QScrollArea):
        area.verticalScrollBar().setValue(area.verticalScrollBar().maximum())
    wait(ctx.app, 0.5)
    rect = span(win, panel(win.preview, win), panel(win.inspector, win))
    save("adv_text_anim", ctx.lang, win, rect=rect, width=680, raster=True)
    for _ in range(4):
        win.do_undo()


SHOTS = {"start_screen": shot_start_screen, "start_new_project": shot_start_new_project, "start_tracks": shot_start_tracks,
         "start_ripple_before": shot_start_ripple, "start_ripple_after": shot_start_ripple, "start_text": shot_start_text,
         "start_volume": shot_start_volume, "start_export": shot_start_export, "start_missing": shot_start_missing,
         "basic_text_look": shot_basic_text_look, "basic_speed": shot_basic_speed, "basic_keyframes": shot_basic_keyframes,
         "basic_keyframes_timeline": shot_basic_keyframes, "mid_masks": shot_mid_masks, "mid_keysheet": shot_mid_keysheet,
         "mid_text_adv": shot_mid_text_adv, "mid_export_more": shot_mid_export_more, "adv_text_anim": shot_adv_text_anim}


class Context:
    def __init__(self, app, win, lang, folder, ids):
        self.app, self.win, self.lang, self.folder, self.ids = app, win, lang, folder, ids
        self.words = WORDS[lang]

    def select_id(self, cid, at_s):
        from .. import edit
        tl = self.win.timeline
        clip = edit.find(self.win.container(), cid)[1] if cid else None
        tl.set_selection({cid} if cid else set(), cid)
        tl.select(clip)
        self.win.seek(round(at_s * self.win.fps))
        self.win.refresh_inspector()
        tl.zoom_fit()
        wait(self.app, 1.5)

    def select(self, key, at_s):
        self.select_id(self.ids[key] if key else None, at_s)

    def narrow(self, width=1000):
        """The window this wide (the timeline's pictures: less shrinking, words that can be read); None puts it back."""
        self.win.resize(width or WINDOW[0], WINDOW[1])
        wait(self.app, 1.0)
        self.win.timeline.zoom_fit()
        wait(self.app, 0.5)

    def rows(self, tl):
        """The timeline down to its last track (not the empty space under it)."""
        from PySide6.QtCore import QRect
        bottom = tl.tops[-1] + tl.row_h(len(tl.tops) - 1) if tl.tops else tl.height()
        return QRect(0, 0, tl.width(), min(tl.height(), bottom + 24))


def run_one(lang, names):
    """In this process (its HOME already of its own): draw the pictures `names` in `lang`."""
    from .. import i18n
    i18n.set_language(lang)
    from PySide6.QtWidgets import QApplication
    app = QApplication([sys.argv[0]])
    from . import fontkeep, look, menuanim, winmenu
    look.apply(app, sheet=False)
    fontkeep.install()
    winmenu.install()
    menuanim.enabled = False
    folder = tempfile.mkdtemp(prefix="wikishots-")
    path, ids = make_project(folder, lang)
    from .main_window import MainWindow
    win = MainWindow()
    win.resize(*WINDOW)
    win.show()
    if not win.open_path(path):
        raise SystemExit("the scratch project did not open")
    wait(app, 4.0)
    ctx = Context(app, win, lang, folder, ids)
    done = set()
    for name in names:
        fn = SHOTS[name]
        if fn not in done:
            fn(ctx)
            done.add(fn)
    win.dirty = False
    sys.stdout.flush()
    os._exit(0)                                           # (no tidy close: the scratch project and its window just go)


def main(argv):
    if argv[:1] == ["--one"]:
        run_one(argv[1], argv[2:] or list(SHOTS))
        return 0
    langs = LANGS
    if argv[:1] == ["--lang"]:
        langs, argv = (argv[1],), argv[2:]
    names = argv or list(SHOTS)
    unknown = [n for n in names if n not in SHOTS]
    if unknown:
        print("unknown:", " ".join(unknown), file=sys.stderr)
        return 2
    code = 0
    for lang in langs:
        home = tempfile.mkdtemp(prefix="kiasecut-test-home-wikishots-")
        # (KIASECUT_TEST_HOME: kiasecut/__init__.py goes by it. On Windows no variable moves the settings, nor 文件)
        env = dict(os.environ, HOME=home, KIASECUT_TEST_HOME=home, QT_QPA_PLATFORM="offscreen",
                   USERPROFILE=home, APPDATA=os.path.join(home, "AppData"), LOCALAPPDATA=os.path.join(home, "AppData", "Local"))
        try:
            code |= subprocess.run([sys.executable, "-m", "kiasecut.ui.wikishots", "--one", lang, *names],
                                   cwd=os.path.dirname(HERE), env=env).returncode
        finally:
            shutil.rmtree(home, ignore_errors=True)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
