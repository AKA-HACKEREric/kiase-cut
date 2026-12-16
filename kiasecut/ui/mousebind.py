"""按鍵行為 in the running program (the map itself is kiasecut/mousemap.py): what a press or the wheel means where it is.

Two parts:

- `pick(area, event, can)` - a view asks what a press (or the wheel) means in its area, and gets the first action of
  the bindings that it can do (`can`: the actions it has), or None: nothing of the map, it does what it always does.
  A view says its area with `mouse_area` (a string, or a method giving one); a value widget's wheel is "fields", the
  inside of a scroll area "panel", anything else "all".
- one watcher on the whole program (`install`) for the bindings no view does itself: 當成另一個鍵 (the press, the
  moves while it is held and the release are made again as of the other button, so a side button is the middle one
  everywhere, Qt's own widgets too), 執行快速鍵指令 (on the press for a drag, the release of a click that did not
  move, a double click, each notch of the wheel) and 不做事 (the press, or the wheel, goes nowhere). With KiaseCut 預設
  there is none of them and the watcher lets every event by at once.
"""
import sys

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QContextMenuEvent, QKeyEvent, QKeySequence, QMouseEvent
from PySide6.QtWidgets import QApplication, QWidget

from .. import mousemap, shortcuts

QT_BUTTONS = {"left": Qt.LeftButton, "middle": Qt.MiddleButton, "right": Qt.RightButton, "back": Qt.BackButton,
              "forward": Qt.ForwardButton}
QT_MODS = (("ctrl", Qt.ControlModifier), ("shift", Qt.ShiftModifier), ("alt", Qt.AltModifier), ("meta", Qt.MetaModifier))


def button_name(button):
    for name, b in QT_BUTTONS.items():
        if b == button:
            return name
    return None


def mods_of(qt_mods):
    """The map's keys of Qt's modifiers (the keypad's flag is not a key held)."""
    return frozenset(name for name, flag in QT_MODS if qt_mods & flag)


def area_of(w, wheel=False):
    """The area of the map widget w is in (see the module's text)."""
    if wheel:
        from . import ctrlwheel
        if ctrlwheel.target(w) is not None:
            return "fields"
    inner = w
    while w is not None:
        a = getattr(w, "mouse_area", None)
        if a is not None:
            return a() if callable(a) else a
        w = w.parentWidget() if isinstance(w, QWidget) else None
    from . import middledrag
    return "panel" if isinstance(inner, QWidget) and middledrag._area_at(inner) is not None else "all"


def pick(area, e, can, gesture=None):
    """The action of event e (a press: its drag; the wheel) in area that the view can do (one of `can`), or None.
    不做事, a remap or a command: None (the watcher does those)."""
    if e.type() == QEvent.Wheel:
        button, gesture = "wheel", "wheel"
        act = pick_mods(area, button, e.modifiers(), gesture, can)
        if act == "scroll" and "zoom" in can and area != "timeline" and e.buttons() & (Qt.LeftButton | Qt.MiddleButton):
            return "zoom"                  # (a button is held down for a drag - something dragged, or the view moved with the middle button: there the wheel zooms, whichever way it scrolls otherwise)
        return act
    button = button_name(e.button())
    gesture = gesture or "drag"
    if button is None:
        return None
    return pick_mods(area, button, e.modifiers(), gesture, can)


def drags(area):
    """The drag actions the view of area does."""
    return tuple(a for a in mousemap.ACTIONS if mousemap.can(area, a, "drag"))


def value_wheel(mods, area="fields"):
    """Whether the wheel with these keys held changes the value under it (數值欄位: Ctrl, as before)."""
    return pick_mods(area, "wheel", mods, "wheel", ("value",)) == "value"


def pick_mods(area, button, qt_mods, gesture, can):
    """pick() of a press given by its parts."""
    for act in mousemap.actions(area, button, mods_of(qt_mods), gesture):
        if act in can:
            return act
        if act == mousemap.NONE or act.startswith((mousemap.REMAP, mousemap.COMMAND)):
            return None
    return None


# --- commands ---------------------------------------------------------------------------------------------
def run_command(cid, where=None):
    """Do command cid (shortcuts.py) as its key would: its menu action, or - a key a view handles itself - the key sent
    to the view under the pointer. Whether something was done."""
    for bound, ref in list(shortcuts._bound):
        act = ref() if bound == cid else None
        if act is not None:
            try:
                if act.isEnabled():
                    act.trigger()
                    return True
            except RuntimeError:
                continue
    keys = shortcuts.keys(cid)
    if not keys or where is None:
        return False
    seq = QKeySequence(keys[0], QKeySequence.PortableText)
    if seq.isEmpty():
        return False
    combo = seq[0]
    for kind in (QEvent.KeyPress, QEvent.KeyRelease):
        QApplication.sendEvent(where, QKeyEvent(kind, combo.key(), combo.keyboardModifiers()))
    return True


# --- the watcher ------------------------------------------------------------------------------------------
class _Watcher:
    TYPES = (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick, QEvent.MouseMove, QEvent.Wheel,
             QEvent.ContextMenu)

    def __init__(self):
        self.need = False            # (the map has something for the watcher: else every event goes by at once)
        self.sending = False         # (an event made here is going round: not looked at again)
        self.remap = {}              # the physical button held -> the one it is
        self.eaten = set()           # buttons whose press went nowhere: their release and double click too
        self.click = {}              # button -> (command, global position, whether its release is eaten)
        mousemap.state.listeners.append(self.update)
        self.update()

    def update(self):
        self.need = any(b.action == mousemap.NONE or b.action.startswith((mousemap.REMAP, mousemap.COMMAND))
                        for b in mousemap.state.rows)

    def held(self, buttons):
        """Qt's buttons held with the remapped ones as what they are."""
        out = buttons
        for phys, new in self.remap.items():
            if buttons & phys:
                out = (out & ~phys) | new
        return out

    def _send(self, obj, e, kind, button, buttons):
        again = QMouseEvent(kind, e.position(), e.scenePosition(), e.globalPosition(), button, buttons, e.modifiers(),
                            e.pointingDevice())
        self.sending = True
        try:
            QApplication.sendEvent(obj, again)
        finally:
            self.sending = False
        return True

    def __call__(self, obj, e):
        if self.sending or not (self.need or self.remap or self.eaten or self.click) or not isinstance(obj, QWidget) \
                or getattr(obj, "mouse_raw", False):        # (按鍵行為's page: the buttons as they are, to be shown)
            return False
        t = e.type()
        if t == QEvent.ContextMenu:          # (the right button's menu goes with its press: none when that went nowhere or is another button)
            right = Qt.RightButton
            return e.reason() == QContextMenuEvent.Mouse and (
                right in self.eaten or right in self.remap or bool(self.click.get(right, (0, 0, False))[2]))
        if t == QEvent.MouseMove:
            for phys in [p for p in self.remap if not e.buttons() & p]:      # (its release went somewhere unseen)
                del self.remap[phys]
            if self.remap:
                return self._send(obj, e, t, Qt.NoButton, self.held(e.buttons()))
            return False
        if t == QEvent.Wheel:
            return self._wheel(obj, e)
        b = e.button()
        if t == QEvent.MouseButtonRelease:
            if b in self.remap:
                new = self.remap.pop(b)
                self._send(obj, e, t, new, self.held(e.buttons()))
                if new == Qt.RightButton and sys.platform == "win32":
                    self._menu(obj, e)
                return True
            pending = self.click.pop(b, None)
            if pending is not None:
                cmd, at, eat = pending
                if (e.globalPosition() - at).manhattanLength() < QApplication.startDragDistance():
                    run_command(cmd, self._view(obj))
                if eat:
                    return True
            if b in self.eaten:
                self.eaten.discard(b)
                return True
            return False
        name = button_name(b)
        if name is None:
            return False
        if t == QEvent.MouseButtonDblClick:
            to = self._remap_of(obj, e, name)
            if to is not None:
                self.remap[b] = QT_BUTTONS[to]
                return self._send(obj, e, t, QT_BUTTONS[to], self.held(e.buttons()))
            act = self._act(obj, e, name, "double")
            if act is not None:
                self.eaten.add(b)            # (before the command: its dialog's loop sees the release, which goes nowhere too)
                if act.startswith(mousemap.COMMAND):
                    run_command(act[len(mousemap.COMMAND):], self._view(obj))
                return True
            return self._press(obj, e, name, b)      # (no double click of its own: a press again, as the first was)
        return self._press(obj, e, name, b)

    def _menu(self, obj, e):
        """The context menu of a button turned into the right one (Qt makes it for the real right button only)."""
        self.sending = True
        try:
            QApplication.sendEvent(obj, QContextMenuEvent(QContextMenuEvent.Mouse, e.position().toPoint(),
                                                          e.globalPosition().toPoint(), e.modifiers()))
        except RuntimeError:                 # (the widget went with the press)
            pass
        finally:
            self.sending = False

    def _act(self, obj, e, name, gesture):
        area, mods = area_of(obj), mods_of(e.modifiers())
        if area in ("all", "panel") and name == "left" and not mods:
            return None                      # (the plain left button outside the views - buttons, menus, dialogs, panels,
                                             #  this page itself - is never taken away: a row doing so locked the program)
        acts = mousemap.actions(area, name, mods, gesture)
        return acts[0] if acts else None

    def _remap_of(self, obj, e, name):
        act = self._act(obj, e, name, "drag")
        return act[len(mousemap.REMAP):] if act and act.startswith(mousemap.REMAP) else None

    def _press(self, obj, e, name, b):
        self.eaten.discard(b)                # (left from a press whose release never came by: this press starts anew)
        self.click.pop(b, None)
        drag = self._act(obj, e, name, "drag")
        click = self._act(obj, e, name, "click")
        if drag is not None and drag.startswith(mousemap.REMAP):
            new = QT_BUTTONS[drag[len(mousemap.REMAP):]]
            self.remap[b] = new
            self._send(obj, e, QEvent.MouseButtonPress, new, self.held(e.buttons()))
            if new == Qt.RightButton and sys.platform != "win32":      # (the menu Qt opens on the right button's press;
                self._menu(obj, e)                                     #  Windows opens it on the release)
            return True
        if drag is not None and drag.startswith(mousemap.COMMAND):
            self.eaten.add(b)                # (before the command: its dialog's loop sees the release, which goes nowhere too)
            run_command(drag[len(mousemap.COMMAND):], self._view(obj))
            return True
        own = drag is not None and drag != mousemap.NONE         # (a drag the view does: the press goes on to it)
        if click is not None and click.startswith(mousemap.COMMAND):
            self.click[b] = (click[len(mousemap.COMMAND):], e.globalPosition(), not own)
            return not own
        if drag == mousemap.NONE and click in (None, mousemap.NONE) or drag is None and click == mousemap.NONE:
            self.eaten.add(b)
            return True
        return False

    def _wheel(self, obj, e):
        acts = mousemap.actions(area_of(obj, wheel=True), "wheel", mods_of(e.modifiers()), "wheel")
        act = acts[0] if acts else None
        if act == mousemap.NONE:
            return True
        if act is not None and act.startswith(mousemap.COMMAND):
            from . import wheel
            n = wheel.whole_notches(e, ("mousebind", act))
            for _ in range(abs(n)):
                run_command(act[len(mousemap.COMMAND):], self._view(obj))
            return True
        return False

    @staticmethod
    def _view(obj):
        """The widget that handles keys for obj: the nearest with a mouse area, else obj."""
        w = obj
        while w is not None:
            if getattr(w, "mouse_area", None) is not None:
                return w
            w = w.parentWidget()
        return obj


_watcher = None
_on = None                       # (the application the watcher is on)


def held(buttons):
    """Qt's buttons held, the remapped ones as what they are (for a drag that reads buttons() of the events it watches
    before the watcher makes them again)."""
    return _watcher.held(buttons) if _watcher is not None else buttons


def as_button(button):
    """What a button pressed is (a remapped one: the other)."""
    if _watcher is not None:
        return _watcher.remap.get(button, button)
    return button


def forget(button):
    """The physical button was let go where the watcher did not see it."""
    if _watcher is not None:
        _watcher.remap.pop(button, None)


def install():
    """The watcher on the whole program (once); first in line, before the others that look at presses."""
    global _watcher, _on
    from . import appevents
    app = QApplication.instance()
    if _watcher is None:
        _watcher = _Watcher()
    if _on is app:
        return
    _on = app
    appevents.watch(app, _Watcher.TYPES, _watcher, first=True)
