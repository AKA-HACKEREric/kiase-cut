"""The 說明 Wiki: every page of the tree renders, the legend holds the node editor's own socket colours, and the search finds nodes."""
import os
import re
import tempfile
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kiasecut import fx, i18n, wiki, wikidata, wikidata_en  # noqa: E402


def pages(tree):
    for pid, _, children in tree:
        yield pid
        yield from pages(children)


def titles(tree):
    for pid, title, children in tree:
        yield pid, title
        yield from titles(children)


# the keys a guide names, written as Qt writes them: "Ctrl+↑" is Ctrl+Up; "Ctrl+C／Ctrl+X／V" and "Shift+Q／W" name Ctrl+V and
# Shift+W too (a key after ／ with no modifier of its own takes the ones before it)
KEY_WORDS = (("↑", "Up"), ("↓", "Down"), ("←", "Left"), ("→", "Right"), ("＝", "="), ("＋", "+"), ("－", "-"), ("−", "-"), ("／", "/"),
             ("Delete", "Del"), ("PgDn", "PgDown"), ("（", "("), ("）", ")"))
KEY = re.compile(r"(?:Ctrl\+|Shift\+|Alt\+)*(?:F\d+|PgUp|PgDown|Up|Down|Left|Right|Del|Backspace|Home|End|Esc|Tab|Space|[A-Z0-9=,'\-+])(?![a-z])")
KEY_RUN = re.compile(r"((?:Ctrl\+|Shift\+|Alt\+)+)([^\s/、，,()]+)((?:/[^\s/、，,()]+)+)")
# shortcuts no guide teaches yet, by the stage of the wiki plan that will (design/wiki-levels-plan.md)
KEYS_LATER = set()


def keys_named(text):
    for a, b in KEY_WORDS:
        text = text.replace(a, b)
    found = set(KEY.findall(text))
    for m in KEY_RUN.finditer(text):
        found.update(m.group(1) + k for k in m.group(3).split("/")[1:])
    return found


class WikiTests(unittest.TestCase):
    def test_every_page_renders(self):
        for pid in pages(wiki.tree()):
            with self.subTest(page=pid):
                kind, text = wiki.render(pid)
                self.assertTrue(text.strip())

    def test_every_menu_node_has_a_page(self):
        keys = {e[1] for _, entries in wiki.categories() for e in entries if e[0] == "node"}
        for k in keys:
            with self.subTest(node=k):
                self.assertIn("<h1>", wiki.node_page(k))

    def test_every_builtin_filter_is_in_the_wiki(self):
        listed = {e[1] for _, entries in wiki.categories() for e in entries if e[0] == "node"}
        listed |= {ref for _, items in wiki.effect_categories() for ref, _ in items}
        for ref in wiki.known_refs():
            if ref != "builtin:nodes/picture":
                self.assertIn(ref, listed, ref)

    def test_the_menu_has_no_node_that_is_missing(self):
        for ref in wiki.nodemenu.placed():
            self.assertIn(ref, wiki.known_refs(), ref)

    def test_every_menu_node_says_how_it_is_used(self):
        for _, entries in wiki.categories():
            for e in entries:
                if e[0] == "node" and e[1] != "shapes":
                    with self.subTest(node=e[1]):
                        self.assertIn(e[1].replace("builtin:", "", 1), wiki.wikidata.USAGE)

    def test_usage_is_for_pages_that_exist(self):
        keys = {e[1].replace("builtin:", "", 1) for _, entries in wiki.categories() for e in entries if e[0] == "node"}
        for k in wiki.wikidata.USAGE:
            self.assertIn(k, keys)

    def test_a_node_page_has_its_wiring(self):
        text = wiki.node_page("builtin:nodes/mix")
        for word in ("怎麼用", "接法範例", "怎麼接", "係數（向量）"):
            self.assertIn(word, text)

    def test_guides_link_to_pages_that_exist(self):
        known = set(pages(wiki.tree())) | {"types", "rules", "nodes", "fx", "format", "home"} | set(wiki.wikidata.SECTIONS)
        known |= {"node:" + e[1] for _, entries in wiki.categories() for e in entries if e[0] == "node"}
        known |= {"node:" + ref for _, items in wiki.effect_categories() for ref, _ in items}
        for pid, (title, body) in wiki.wikidata.GUIDES.items():
            for target, _ in wiki.LINK.findall(body):
                if target.startswith("node:") and not target.startswith(("node:builtin:", "node:special:")):
                    target = "node:builtin:" + target[5:]
                if target.startswith(wiki.SET_LINK):
                    continue                                  # (into 設定: test_settings_links_open_a_setting)
                with self.subTest(guide=pid, link=target):
                    self.assertIn(target, known)
        self.assertNotIn("[[", wiki.render("guide:first")[1])

    def test_the_diagrams_of_the_guides_are_drawn(self):
        import re
        for pid, (_, body) in wiki.wikidata.GUIDES.items():
            for name in re.findall(r'src="diagram:(\w+)"', body):
                self.assertIn(name, wiki.wikidata.DIAGRAMS)
                w, h, nodes, links = wiki.wikidata.DIAGRAMS[name]
                for a, o, b, i in links:
                    self.assertEqual(nodes[a][5][o][0], "out")
                    self.assertEqual(nodes[b][5][i][0], "in")

    def test_every_guide_is_in_a_section(self):
        listed = set(pages(wiki.tree()))
        for pid in wiki.wikidata.GUIDES:
            self.assertIn(pid, listed, pid)
        for sec, (_, _, ids) in wiki.wikidata.SECTIONS.items():
            kind, text = wiki.render(sec)
            for pid in ids:
                self.assertIn(pid, listed)
                self.assertIn(wiki.quote(pid, safe=":"), text)

    def test_every_guide_has_one_level(self):
        data = wiki.wikidata
        for pid in data.GUIDES:
            if pid in data.SECTIONS[data.REFERENCE][2]:
                continue                        # (我想要… and 常見問題 are for looking up, at no level)
            with self.subTest(guide=pid):
                self.assertEqual(sum(pid in data.SECTIONS[sec][2] for sec in data.LEVELS), 1)
                self.assertIn(data.SECTIONS[data.LEVEL_OF[pid]][0], wiki.render(pid)[1])

    def test_a_guide_is_read_after_what_it_needs(self):
        data = wiki.wikidata
        order = [pid for sec in data.LEVELS for pid in data.SECTIONS[sec][2]]
        for pid, before in data.BEFORE.items():
            self.assertIn(pid, data.GUIDES)
            for first in before:
                with self.subTest(guide=pid, before=first):
                    self.assertIn(first, data.GUIDES)
                    self.assertLess(order.index(first), order.index(pid))       # (no level sends you to a later one)
                    self.assertIn(wiki.quote(first, safe=":"), wiki.render(pid)[1])

    def test_each_level_page_leads_to_the_next(self):
        order = wiki.reading_order()
        for here, there in zip(order, order[1:]):
            with self.subTest(page=here):
                self.assertTrue(wiki.render(here)[1].rstrip().endswith(
                    wiki.next_line(here) if here != "format" else ")" + wiki.next_step(here)[2]))
                self.assertEqual(wiki.next_step(here)[1], there)
        self.assertEqual(wiki.next_step(order[-1])[1], wiki.wikidata.REFERENCE)
        self.assertIsNone(wiki.next_step("guide:faq"))
        for pid in order:                   # (written by hand nowhere: the line under the page says it)
            if pid in wiki.wikidata.GUIDES:
                self.assertNotRegex(wiki.wikidata.GUIDES[pid][1], r"<p>(下一篇|下一頁)：")

    def test_the_tree_is_the_levels_then_the_reference(self):
        data = wiki.wikidata
        top = [pid for pid, _, _ in wiki.tree()]
        self.assertEqual(top, ["home", *data.LEVELS, data.REFERENCE])
        reference = next(kids for pid, _, kids in wiki.tree() if pid == data.REFERENCE)
        self.assertEqual([pid for pid, _, _ in reference], ["guide:want", "guide:faq", "sec:edit", "sec:fx", "sec:nodes"])
        linked = {wiki.page_of(url) for url in re.findall(r'href="([^"]+)"', wiki.render("home")[1])}
        for sec in data.LEVELS + ("sec:edit", "sec:fx", "sec:nodes", "guide:want", "guide:faq"):
            self.assertIn(sec, linked)

    def test_the_screenshots_of_the_pages_are_drawn(self):
        for lang, data in (("zh", wikidata), ("en", wikidata_en)):
            for pid, (_, body) in data.GUIDES.items():
                for name in wiki.SHOT.findall(body):
                    with self.subTest(lang=lang, guide=pid, shot=name):
                        self.assertIsNotNone(wiki.shot_file(name, lang), "run python -m kiasecut.ui.wikishots " + name)
        names = {n for _, body in wikidata.GUIDES.values() for n in wiki.SHOT.findall(body)}
        self.assertTrue(names)
        from kiasecut.ui import wikishots
        self.assertLessEqual(names, set(wikishots.SHOTS))
        for lang in ("zh", "en"):                                   # (no picture left that no page shows)
            drawn = {f[:-len(".svgz")] for f in os.listdir(os.path.join(wiki.SHOTS, lang))}
            self.assertEqual(drawn, names, lang)

    def test_settings_links_open_a_setting(self):
        try:
            from PySide6.QtWidgets import QApplication, QWidget
            from kiasecut.ui import settings_dialog
        except ImportError:
            self.skipTest("no Qt")
        app = QApplication.instance() or QApplication([])
        root = tempfile.mkdtemp()
        dlg = settings_dialog.SettingsDialog(None, root, root, root, 5, root_dir=root)
        targets = {t for data in (wikidata, wikidata_en) for _, body in data.GUIDES.values()
                   for t, _ in wiki.LINK.findall(body) if t.startswith(wiki.SET_LINK)}
        targets |= {where for where, *_ in wiki.SETTING_VALUES.values()}
        self.assertGreater(len(targets), 15)
        for target in targets:
            page, field = wiki.setting_target(target)
            with self.subTest(link=target):
                self.assertIn(page, dlg.keys)
                if field:
                    self.assertIsInstance(getattr(dlg, field, None), QWidget)
                dlg.show_setting(page, field)
                self.assertEqual(dlg.keys[dlg.categories.currentRow()], page)
        self.assertIn("⚙", wiki.render("guide:settings")[1])
        dlg.show_setting("shortcuts", "command:edit.split")
        self.assertEqual(dlg.keys[dlg.categories.currentRow()], "shortcuts")
        self.assertEqual(dlg.shortcut_editor.current_id(), "edit.split")
        dlg.reject()
        del app

    def test_keys_are_the_users_own(self):
        try:
            from kiasecut import shortcuts
        except ImportError:
            self.skipTest("no Qt")
        tokens = 0
        for data in (wikidata, wikidata_en):           # (every key of a page names its command, and is one of that command's keys)
            for pid, (_, body) in data.GUIDES.items():
                for cid, written, portable in wiki.KEY_TOKEN.findall(body):
                    tokens += 1
                    with self.subTest(guide=pid, command=cid, key=written):
                        self.assertIn(cid, shortcuts.BY_ID)
                        self.assertIn(portable or wiki.key_portable(written), shortcuts.BY_ID[cid].keys)
        self.assertGreater(tokens, 500)
        for data in (wikidata, wikidata_en):           # (a key is a link of its own: never inside another link's words)
            for pid, (_, body) in data.GUIDES.items():
                for _target, words in wiki.LINK.findall(body):
                    self.assertNotIn("{{", words, pid)
        page = wiki.render("guide:start_cut")[1]
        self.assertIn(wiki.quote("key:edit.split", safe=":"), page)                      # (a key opens 設定 ▸ 快速鍵)
        self.assertNotIn("預設 Ctrl+B", page)                                            # (as made: as written)
        try:
            shortcuts.set_changes({"edit.split": ["S"], "edit.trim_left_ripple": [], "node.grab": []})
            page = re.sub("<[^>]+>", "", wiki.render("guide:start_cut")[1])
            self.assertIn("S（預設 Ctrl+B）", page)                                      # (the user's key, the default small)
            self.assertIn("編輯 ▸ " + shortcuts.BY_ID["edit.trim_left_ripple"].label, page)  # (no key: the menu item)
            self.assertIn("（預設 Q，你目前沒有設定鍵）", page)
            self.assertIn("（預設 G，你目前沒有設定鍵）", re.sub("<[^>]+>", "", wiki.render("guide:editor")[1]))  # (no menu)
            i18n.set_language("en")
            try:
                for pid in ("guide:start_cut", "guide:editor"):
                    text = re.sub("<[^>]+>", "", wiki.render(pid)[1])
                    self.assertNotRegex(text, "[\u3400-\u9fff]", pid)
                self.assertIn("S (default Ctrl+B)", re.sub("<[^>]+>", "", wiki.render("guide:start_cut")[1]))
            finally:
                i18n.set_language(i18n.SOURCE)
        finally:
            shortcuts.set_changes({})
        self.assertIn("guide:start_cut", [pid for pid, *_ in wiki.search("Ctrl+B")])           # (a key is found as written)
        self.assertEqual([pid for pid, *_ in wiki.search("edit.split") if pid.startswith("guide:")], [])  # (not the token)

    def test_settings_said_as_they_are_now(self):
        try:
            from PySide6.QtCore import QSettings
        except ImportError:
            self.skipTest("no Qt")
        store = QSettings(os.path.join(tempfile.mkdtemp(), "s.ini"), QSettings.IniFormat)
        self.assertEqual(wiki.setting_words("autosave_min", "每 5 分鐘", store), "每 5 分鐘")      # (as made: as the page says)
        self.assertEqual(wiki.setting_words("inertia_all", "", store), "")
        store.setValue("autosave_min", 7)
        store.setValue("inertia_all", 150)
        store.setValue("export_dir", "/tmp/somewhere")
        said = wiki.setting_words("autosave_min", "每 5 分鐘", store)
        self.assertTrue(said.startswith("預設每 5 分鐘"))
        self.assertIn("每 7 分鐘", said)
        self.assertIn(wiki.quote("set:folders/autosave", safe=":"), said)             # (a link to where it is changed)
        self.assertIn("150%", wiki.setting_words("inertia_all", "", store))
        said = wiki.setting_words("export_dir", "預設放在專案資料夾的 Exports 裡", store)
        self.assertTrue(said.startswith("預設放在"))                                   # (the page says 預設 already)
        self.assertIn("/tmp/somewhere", said)
        i18n.set_language("en")
        try:
            said = wiki.setting_words("autosave_min", "Every 5 minutes", store)
            self.assertIn("every 7 minutes", said)
            self.assertNotRegex(re.sub("<[^>]+>", "", said), "[\u3400-\u9fff]")
        finally:
            i18n.set_language(i18n.SOURCE)
        for data in (wikidata, wikidata_en):                          # (every token names a setting that is known)
            for _, body in data.GUIDES.values():
                for name, _said in wiki.SETTING.findall(body):
                    self.assertIn(name, wiki.SETTING_VALUES)
        for pid in wikidata.GUIDES:
            self.assertNotIn("{{", wiki.render(pid)[1])

    def test_closing_the_help_window_never_quits_the_program(self):
        """F1 over the project manager (a dialog of the hidden editor window): the wiki was the only window that counted, and closing it
        quit everything."""
        try:
            from PySide6.QtCore import QSettings, Qt
            from PySide6.QtWidgets import QApplication
            from kiasecut.ui import wiki_window
        except ImportError:
            self.skipTest("no Qt")
        QApplication.instance() or QApplication([])
        store = QSettings(os.path.join(tempfile.mkdtemp(), "zoom.ini"), QSettings.IniFormat)
        w = wiki_window.WikiWindow(lambda: store)
        self.assertFalse(w.testAttribute(Qt.WA_QuitOnClose))

    def test_the_help_window_zooms_and_keeps_it(self):
        try:
            from PySide6.QtCore import QSettings
            from PySide6.QtWidgets import QApplication
            from kiasecut.ui import wiki_window
        except ImportError:
            self.skipTest("no Qt")
        app = QApplication.instance() or QApplication([])
        store = QSettings(os.path.join(tempfile.mkdtemp(), "zoom.ini"), QSettings.IniFormat)
        w = wiki_window.WikiWindow(lambda: store)
        self.assertEqual(w.view.zoom, wiki_window.ZOOM)                 # (bigger than the interface's text from the start)
        usual = w.view.document().defaultFont().pointSizeF()
        w.zoom_by(1)
        self.assertGreater(w.view.document().defaultFont().pointSizeF(), usual)
        self.assertGreater(w.view.zoom, wiki_window.ZOOM)
        small = wiki_window.shot_image("start_screen", 1.0, 1.0)
        self.assertEqual(wiki_window.shot_image("start_screen", 1.0, 2.0).width(), 2 * small.width())   # (the pictures grow too)
        again = wiki_window.WikiWindow(lambda: store)
        self.assertEqual(again.view.zoom, w.view.zoom)                # (kept for the next time)
        for _ in wiki_window.ZOOMS:
            again.zoom_by(-1)
        self.assertEqual(again.view.zoom, wiki_window.ZOOMS[0])
        self.assertFalse(again.smaller.isEnabled())
        again.zoom_by(0)
        self.assertEqual(again.view.zoom, wiki_window.ZOOM)
        from kiasecut.ui import smoothscroll
        self.assertFalse(smoothscroll.python_wheel(w.view))           # (so the page's wheel glides as the other panels' do)
        w.close(), again.close()
        del app

    def test_the_help_window_draws_a_screenshot(self):
        try:
            from PySide6.QtWidgets import QApplication
            from kiasecut.ui import wiki_window
        except ImportError:
            self.skipTest("no Qt")
        app = QApplication.instance() or QApplication([])
        img = wiki_window.shot_image("start_screen", 2.0)
        self.assertIsNotNone(img)
        self.assertEqual(img.devicePixelRatio(), 2.0)
        self.assertGreater(img.width(), 1000)
        self.assertIsNone(wiki_window.shot_image("no_such_picture"))
        del app

    def test_every_start_page_ends_with_something_to_try(self):
        for pid in wikidata.SECTIONS["sec:start"][2]:
            if pid != "guide:words":
                with self.subTest(guide=pid):
                    self.assertIn("自己試試看", wikidata.GUIDES[pid][1])
                    self.assertIn("Try it yourself", wikidata_en.GUIDES[pid][1])

    def test_search_shows_a_guides_level(self):
        found = [title for pid, title, _ in wiki.search("節點效果") if pid == "guide:first"]
        self.assertTrue(found)
        self.assertIn("進階", found[0])

    def test_search_finds_guides(self):
        self.assertTrue(any(p.startswith("guide:") for p, _, _ in wiki.search("節點效果")))

    def test_filter_format_names_every_header(self):
        import re
        with open(fx.__file__, encoding="utf-8") as fh:
            src = fh.read()
        body = src[src.index("def parse("):src.index("_cache = {}")]
        keys = set(re.findall(r'key == "(\w+)"', body))
        for group in re.findall(r"key in \(([^)]*)\)", body):
            keys |= set(re.findall(r'"(\w+)"', group))
        self.assertTrue({"passes", "socket", "bake", "enable", "param"} <= keys)
        doc = wiki.format_page()
        for key in keys:
            with self.subTest(header=key):
                self.assertIn("// @" + key, doc)

    def test_the_demo_stamp_says_when_they_are_out_of_date(self):
        import tempfile
        old = wiki.wikidemo.DIR
        try:
            with tempfile.TemporaryDirectory() as tmp:
                wiki.wikidemo.DIR = tmp
                self.assertFalse(wiki.wikidemo.current())
                with open(os.path.join(tmp, "stamp.txt"), "w", encoding="utf-8") as fh:
                    fh.write(wiki.wikidemo.stamp())
                os.makedirs(os.path.join(tmp, "blur"))
                open(os.path.join(tmp, "blur", "0.png"), "wb").close()
                with open(os.path.join(tmp, "index.json"), "w", encoding="utf-8") as fh:
                    fh.write('{"blur": [["in", "in"]]}')
                self.assertTrue(wiki.wikidemo.current())
                with open(os.path.join(tmp, "stamp.txt"), "w", encoding="utf-8") as fh:
                    fh.write("old")
                self.assertFalse(wiki.wikidemo.current())
        finally:
            wiki.wikidemo.DIR = old

    def test_no_demos_yet_is_a_page_without_them(self):
        old = wiki.wikidemo.DIR
        try:
            wiki.wikidemo.DIR = os.path.join(os.path.dirname(__file__), "no-such-folder")
            self.assertNotIn("demo:", wiki.node_page("builtin:blur"))
        finally:
            wiki.wikidemo.DIR = old

    def test_legend_colours_are_the_node_editors(self):
        try:
            from kiasecut.ui.node_editor import SOCKET_COLORS
        except ImportError:
            self.skipTest("no Qt")
        for key, _, _ in wiki.TYPES:
            self.assertIn(key, SOCKET_COLORS)
            self.assertIn(SOCKET_COLORS[key].lstrip("#"), wiki.dot(key))

    def test_every_shortcut_is_taught(self):
        """Each command with a key has it named in some guide (when to use it is the guide's job), but the ones of KEYS_LATER."""
        from kiasecut import shortcuts
        named = keys_named("".join(html for _, html in wikidata.GUIDES.values()))
        missing = sorted(c.id for c in shortcuts.COMMANDS if c.keys and c.id not in KEYS_LATER and not set(c.keys) & named)
        self.assertEqual(missing, [])
        self.assertEqual(sorted(KEYS_LATER - set(shortcuts.BY_ID)), [])      # (no command left behind under an old id)

    def test_keys_page(self):
        """快速鍵一覽 lists every command with a key, in both languages."""
        from kiasecut import shortcuts
        for lang in ("zh", "en"):
            i18n.set_language(lang)
            try:
                text = wiki.render("keys")[1]
                for c in shortcuts.COMMANDS:
                    if shortcuts.keys(c.id):
                        self.assertIn(wiki.esc(i18n.tr(c.label)), text)
                self.assertIn("Ctrl+B", text)
            finally:
                i18n.set_language("zh")

    def test_links_round_trip(self):
        ref = "node:builtin:nodes/mix"
        self.assertEqual(wiki.page_of(wiki.SCHEME + wiki.quote(ref, safe=":")), ref)

    def test_search(self):
        self.assertTrue(any("Vignette" in t for _, t, _ in wiki.search("vignette")))
        self.assertEqual(wiki.search("  "), [])


class FirstStartTests(unittest.TestCase):
    """要不要看入門？ is asked on the first start only, and 看入門 opens the first level."""
    def ask(self, settings, answer):
        from unittest import mock
        try:
            from PySide6.QtCore import QSettings  # noqa: F401
            from PySide6.QtWidgets import QApplication
            from kiasecut.ui import main_window
        except ImportError:
            self.skipTest("no Qt")
        QApplication.instance() or QApplication([])
        opened, asked = [], []

        class Box:
            AcceptRole = RejectRole = Question = 0

            def __init__(self, *a, **k):
                self.buttons = []
                asked.append(a)

            def addButton(self, text, role):
                self.buttons.append(text)
                return text

            def exec(self):
                pass

            def clickedButton(self):
                return self.buttons[0] if answer == "yes" else self.buttons[1]
        win = mock.Mock()
        win.settings.return_value = settings
        win.open_wiki = lambda page=None: opened.append(page)
        with mock.patch.object(main_window, "QMessageBox", Box):
            main_window.MainWindow.offer_start_guide(win)
        return asked, opened

    def test_asked_once(self):
        import tempfile
        from PySide6.QtCore import QSettings
        with tempfile.TemporaryDirectory() as tmp:
            settings = QSettings(os.path.join(tmp, "s.ini"), QSettings.IniFormat)
            asked, opened = self.ask(settings, "yes")
            self.assertEqual((len(asked), opened), (1, ["sec:start"]))
            asked, opened = self.ask(settings, "yes")
            self.assertEqual((asked, opened), ([], []))

    def test_no_thanks_opens_nothing(self):
        import tempfile
        from PySide6.QtCore import QSettings
        with tempfile.TemporaryDirectory() as tmp:
            settings = QSettings(os.path.join(tmp, "s.ini"), QSettings.IniFormat)
            asked, opened = self.ask(settings, "no")
            self.assertEqual((len(asked), opened), (1, []))
            self.assertEqual(self.ask(settings, "no")[0], [])


CHINESE = re.compile("[　-〿㐀-鿿＀-／：-？]")      # (and full-width punctuation)


class EnglishWikiTests(unittest.TestCase):
    """wikidata_en.py and FORMAT.en.md are held to the Chinese they translate."""
    def setUp(self):
        self.addCleanup(i18n.set_language, i18n.language())
        i18n.set_language("en")

    def test_every_page_is_in_english(self):
        for pid, title in titles(wiki.tree()):
            with self.subTest(page=pid):
                self.assertEqual(CHINESE.findall(title + wiki.render(pid)[1]), [])

    def test_the_search_is_in_english(self):
        for words in ("blur", "kick", "node effect"):
            found = wiki.search(words)
            self.assertTrue(found, words)
            self.assertEqual(CHINESE.findall("".join(title + hit for _, title, hit in found)), [], words)

    def test_the_same_uses_guides_and_sections(self):
        self.assertEqual(list(wikidata_en.USAGE), list(wikidata.USAGE))
        for key, (_, chains) in wikidata.USAGE.items():
            with self.subTest(use=key):
                self.assertEqual(len(wikidata_en.USAGE[key][1]), len(chains))
                self.assertEqual([c.count("＊") for c in wikidata_en.USAGE[key][1]], [c.count("＊") for c in chains])
        self.assertEqual(sorted(wikidata_en.GUIDES), sorted(wikidata.GUIDES))
        self.assertEqual({k: v[2] for k, v in wikidata_en.SECTIONS.items()}, {k: v[2] for k, v in wikidata.SECTIONS.items()})

    def test_the_pages_have_the_same_parts(self):
        def parts(body):
            tags = {tag: len(re.findall(f"<{tag}[ >]", body)) for tag in ("h1", "h3", "p", "li", "tr", "td", "th", "code")}
            return (tags, sorted(target for target, _ in wiki.LINK.findall(body)), re.findall(r'src="diagram:(\w+)"', body),
                    wiki.SHOT.findall(body), body.count('class="android"'))
        pages_ = {"rules": (wikidata.RULES, wikidata_en.RULES)}
        pages_.update({pid: (body, wikidata_en.GUIDES[pid][1]) for pid, (_, body) in wikidata.GUIDES.items()})
        for pid, (chinese, english) in pages_.items():
            with self.subTest(page=pid):
                self.assertEqual(parts(english), parts(chinese))

    def test_filter_format_has_the_same_parts(self):
        def parts(path):
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            lines = text.splitlines()
            return ([line.split()[0] for line in lines if line.startswith("#")], text.count("```"),
                    sum(line.startswith("|") for line in lines), sorted(re.findall(r"// @([a-z]+)", text.replace("// @name content", ""))))     # (that one stands for any)
        self.assertNotEqual(fx.doc_path(), fx.DOC_PATH)
        self.assertEqual(parts(fx.doc_path()), parts(fx.DOC_PATH))


if __name__ == "__main__":
    unittest.main()
