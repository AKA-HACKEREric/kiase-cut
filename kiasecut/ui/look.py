"""The program's look, the same on every platform.

It was made under KDE (the Breeze style and a dark colour scheme), and parts the style sheet
did not cover came from them; elsewhere those parts took the platform's own style and colours
(on Windows the effects' boxes got white borders). So the style is always Fusion, the colours
are always KDE's as they were (but the accent colour is the system's, read as the program starts:
Windows' too), the style sheet covers every kind of widget the program uses the
way Breeze drew it, and the standard icons are Breeze Dark's (kiasecut/look/icons).
"""
import gc
import os
import re
import sys

from PySide6.QtCore import QByteArray, QMargins, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QAbstractScrollArea, QComboBox, QFrame, QListView, QListWidget, QMenu, QProxyStyle, QTreeView, QStyle,
                               QStyleOptionButton,
                               QStyleOptionMenuItem, QStyleOptionProgressBar, QStyleOptionTab, QStyleOptionToolButton, QMenuBar, QTabBar)

from .. import theme
from . import bigcombo, branchdrag, ctrlwheel, dragkeys, motion, smoothscroll, spindrag, symbolfont, touchsize, wheel, wrapkeep

FILES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "look").replace("\\", "/")
FRAME = "#404042"         # Breeze's frame around scroll areas, spin boxes and tool buttons
BAR = "#161616"           # a bar's (QWidget#bar: the rows above and below the preview) background
ACCENT = "#a4fef8"        # the accent colour when the system gives none (apply reads the system's):
                          # a hovered tool button's frame, a radio button, a progress bar, selections
ARROW = f"{FILES}/arrow"  # its chevrons: arrow-down.svg, arrow-up.svg ...

# DaVinci Resolve-like: charcoal panels on a near-black frame, flat controls, light grey
# text; colour is left to clips, keyframes, the playhead and the meter
STYLE = """
QWidget { background: @panel; color: @text; font-family: 'Segoe UI', 'Microsoft JhengHei UI', 'Noto Sans CJK TC', sans-serif; font-size: 12px; }
QLabel { background: transparent; }
QMainWindow { background: @window; }
QMenuBar { background: @chrome; border-bottom: 1px solid @line; }
QMenu { background: @raised; border: none; border-radius: 0; padding: 0; }
QMenu::item { padding: 5px 30px 5px 28px; background: transparent; color: @text; }
QMenu::item:disabled { color: rgba(@text_rgb, 128); }
QMenu::item:selected { background: rgba(@text_rgb, 26); color: @text; }
QMenu::separator { height: 2px; background: @groove; margin: 5px 8px; }
QMenu::indicator { width: 14px; height: 14px; left: 4px; }
QMenu::indicator:checked { image: url(@/check.svg); }
QMenu::right-arrow { image: url(@ARROW-right.svg); width: 14px; height: 14px; right: 4px; }
QToolBar { border: none; }
QToolBar::separator { background: @frame; width: 1px; height: 1px; margin: 4px; }
QSplitter::handle { background: @line; }
QSplitter::handle:horizontal { width: @SASHpx; }
QSplitter::handle:vertical { height: @SASHpx; }
QSplitter::handle:hover { background: @handle; }
QDoubleSpinBox, QSpinBox, QPlainTextEdit, QTextEdit, QLineEdit, QComboBox { background: transparent; color: @text; border: 2px solid transparent; border-radius: 0; padding: 0px 6px; selection-background-color: @handle; selection-color: @line; placeholder-text-color: rgba(@text_rgb, 128); }
QDoubleSpinBox:disabled, QSpinBox:disabled, QLineEdit:disabled, QComboBox:disabled { color: rgba(@text_rgb, 128); }
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button { width: 0px; border: none; subcontrol-origin: border; }
QSpinBox::up-button, QSpinBox::down-button { width: 16px; border: none; background: transparent; subcontrol-origin: border; }
QSpinBox::up-button { subcontrol-position: top right; margin: 3px 3px 0 0; }
QSpinBox::down-button { subcontrol-position: bottom right; margin: 0 3px 3px 0; }
QSpinBox::up-arrow { image: url(@ARROW-up.svg); width: 14px; height: 14px; }
QSpinBox::down-arrow { image: url(@ARROW-down.svg); width: 14px; height: 14px; }
QComboBox { padding-right: 22px; }
QComboBox:editable { padding-left: 7px; }
QComboBox::drop-down { width: 20px; border: none; subcontrol-origin: padding; subcontrol-position: top right; }
QComboBox::down-arrow { image: url(@ARROW-down.svg); width: 14px; height: 14px; }
QComboBox QAbstractItemView { background: @raised; border: none; outline: none; }
QAbstractItemView { outline: none; }
QTreeWidget, QListWidget { background: @panel; border: none; alternate-background-color: @panel_alt; }
QAbstractItemView::item { padding: 2px; border: none; }
QAbstractItemView::item:hover { background: rgba(@text_rgb, 13); }
QAbstractItemView::item:selected, QAbstractItemView::item:selected:active, QAbstractItemView::item:selected:!active { background: rgba(@text_rgb, 38); color: @text; border: none; }
QTreeView::branch:selected:alternate { background: rgba(@text_rgb, 38); }
QTreeView::branch:has-children:closed { image: url(@ARROW-right.svg); }
QTreeView::branch:has-children:open { image: url(@ARROW-down.svg); }
QHeaderView { background: @bar; border: none; }
QHeaderView::section { background: @bar; color: @text_muted; border: none; border-bottom: 1px solid @line; padding: 4px; }
QLabel#time { font-family: Consolas, 'Cascadia Mono', monospace; font-size: 15px; color: @text; }
QLabel#viewer { color: @text_muted; }
QLabel#title { color: @text_muted; font-weight: 600; font-size: 14px; }
QLabel#docklabel { color: @text_muted; font-weight: 600; font-size: 12px; }
QLabel#crumb { color: @text; font-weight: 600; }
QWidget#bar { background: @bar; border-top: 1px solid @line; border-bottom: 1px solid @line; }
QTabWidget::pane { border: none; border-top: 1px solid @line; }
QWidget#docktitle { background: @chrome; border-bottom: 1px solid @line; }
QFrame#floatpane { background: @chrome; border: 1px solid @handle; }
QWidget#movestrip { background: @chrome; }
QMainWindow::separator { background: @line; width: @SASHpx; height: @SASHpx; }
QMainWindow::separator:hover { background: @handle; }
QTabBar#layouts, QTabBar#pages { background: transparent; }
QTabBar { background: @chrome; }
QTabBar QToolButton { background: @chrome; border: none; padding: 0; }
QTabBar::tear { width: 0; border: none; }
QMessageBox, QInputDialog, QColorDialog, QDialog { background: @panel; }
QMessageBox QLabel { color: @text; background: transparent; }
QStatusBar { background: @chrome; color: @text_muted; border-top: 1px solid @line; }
QStatusBar::item { border: none; }
QSlider:horizontal { min-height: 20px; }
QSlider:vertical { min-width: 20px; }
QSlider::groove:horizontal { height: 6px; background: @groove; }
QSlider::groove:horizontal:hover { background: #666666; }
QSlider::sub-page:horizontal { background: @handle; }
QSlider::handle:horizontal { background: #cccccc; width: 8px; margin: -7px 0; }
QSlider::handle:horizontal:hover { background: @text; }
QSlider::groove:vertical { width: 6px; background: @groove; }
QSlider::groove:vertical:hover { background: #666666; }
QSlider::add-page:vertical { background: @handle; }
QSlider::handle:vertical { background: #cccccc; height: 8px; margin: 0 -7px; }
QSlider::handle:vertical:hover { background: @text; }
QScrollBar { background: transparent; width: 15px; height: 15px; }
QScrollBar::handle:vertical { background: transparent; margin: 0 5px; min-height: 30px; }
QScrollBar::handle:horizontal { background: transparent; margin: 5px 0; min-width: 30px; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { width: 0; height: 0; background: none; }
QAbstractScrollArea::corner { background: transparent; border: none; }
QRadioButton { min-height: 22px; }
QCheckBox { min-height: 22px; }
QGroupBox { border: 2px solid @border; border-radius: 0; margin-top: 22px; padding-top: 6px; }
QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top center; padding: 2px 4px; }
QToolTip { background: @raised; color: @text; border: none; padding: 4px 6px; }
QProgressDialog QLabel { background: transparent; }
QDialog#settings { background: @window; }
QDialog#settings QListWidget#settingsCategories { background: @raised; border: 1px solid @frame; }
QDialog#settings QListWidget#settingsCategories::item { padding: 6px 4px; border: none; }
QDialog#settings QStackedWidget#settingsStack, QDialog#settings QStackedWidget#settingsStack > QScrollArea { background: @panel; border: 1px solid @frame; }
QDialog#settings QStackedWidget#settingsStack QTreeWidget, QDialog#settings QStackedWidget#settingsStack QListWidget { background: @bar; border: 1px solid @frame; }
QDialog#settings QStackedWidget#settingsStack QHeaderView, QDialog#settings QStackedWidget#settingsStack QHeaderView::section { background: @raised; }
QDialog#settings QStackedWidget#settingsStack QLineEdit { background: @bar; border: 1px solid @frame; }
""".replace("@ARROW", ARROW).replace("@/", FILES + "/")   # (the colours, @SASH: style_sheet; theme.py)

# KDE's colours as the program was made with them; the parts the style sheet leaves to the style
# (selected text, links, placeholders, frames and lines) take these
COLOURS = {
    "Window": "#0d0d0d", "WindowText": "#fcfdfd", "Base": "#0d0d0d", "AlternateBase": "#0d0d0d",
    "ToolTipBase": "#0d0d0d", "ToolTipText": "#fcfdfd", "PlaceholderText": "#f2f3f3", "Text": "#fefefe",
    "Button": "#141414", "ButtonText": "#fefefe", "BrightText": "#ffffff", "Light": "#abaebb",
    "Midlight": "#888da2", "Mid": "#515669", "Dark": "#6f758f", "Shadow": "#888da2",
    "Highlight": ACCENT, "HighlightedText": "#ffffff", "Link": "#edbc84", "LinkVisited": "#7f8c8d",
    "Accent": ACCENT,
}
DISABLED = {
    "WindowText": "#80ffffff", "PlaceholderText": "#80ffffff", "Text": "#80ffffff", "ButtonText": "#80ffffff",
    "Highlight": "#0d0d0d", "HighlightedText": "#80ffffff", "Link": "#5e4e3d", "LinkVisited": "#383d40",
    "Accent": "#0d0d0d",
}


def system_accent(p):
    """The accent colour the platform's palette `p` has (Windows', macOS's, KDE's)."""
    role = getattr(QPalette.ColorRole, "Accent", None)  # (Qt 6.6 on; before it, the highlight)
    return p.color(role if role is not None else QPalette.Highlight).name()


def dim(colour, part=0.3, under="#111111"):
    """`colour` laid at `part` strength over `under`: a selection's fill."""
    a, b = QColor(colour), QColor(under)
    return QColor(*(round(y + (x - y) * part) for x, y in zip(a.getRgb()[:3], b.getRgb()[:3]))).name()


SASH = 12 if sys.platform == "android" else 6         # px: the line between panels (and between a splitter's parts) that is dragged


def style_sheet():
    return symbolfont.with_symbols(theme.sheet(touchsize.fonts(STYLE.replace("@SASH", str(SASH)) + touchsize.sheet())))


# the palette's colours that follow a theme role while the role is not the default (the others stay KDE's)
PALETTE_ROLES = {"Window": "panel", "Base": "panel", "AlternateBase": "panel", "ToolTipBase": "raised",
                 "WindowText": "text", "Text": "text", "ButtonText": "text", "ToolTipText": "text", "PlaceholderText": "text",
                 "Button": "panel_alt", "HighlightedText": "text"}


def palette():
    p = QPalette()
    for name, colour in COLOURS.items():
        role = getattr(QPalette.ColorRole, name, None)
        if role is not None:                          # (Accent: Qt 6.6 on)
            if name in ("Highlight", "Accent"):
                colour = theme.hex("accent")
            elif name in PALETTE_ROLES:
                colour = theme.follows(PALETTE_ROLES[name], colour)
            p.setColor(role, theme.qcolor(colour) if len(colour) == 9 else QColor(colour))
            if name in DISABLED:
                p.setColor(QPalette.Disabled, role, QColor(DISABLED[name]))
    return p


# QStyle's standard icons -> Breeze Dark's names for them
ICONS = {
    QStyle.SP_DirIcon: "folder", QStyle.SP_DirOpenIcon: "folder", QStyle.SP_DirClosedIcon: "folder",
    QStyle.SP_FileIcon: "text-plain", QStyle.SP_MediaVolume: "audio-volume-medium",
    QStyle.SP_MediaPlay: "media-playback-start",
    QStyle.SP_DialogOkButton: "dialog-ok", QStyle.SP_DialogCancelButton: "dialog-cancel",
    QStyle.SP_DialogApplyButton: "dialog-ok-apply", QStyle.SP_DialogSaveButton: "document-save",
    QStyle.SP_DialogDiscardButton: "edit-delete", QStyle.SP_DialogCloseButton: "dialog-close",
    QStyle.SP_DialogYesButton: "dialog-ok-apply", QStyle.SP_DialogNoButton: "dialog-cancel",
    QStyle.SP_DialogResetButton: "edit-undo", QStyle.SP_DialogHelpButton: "help-contents",
    QStyle.SP_DialogOpenButton: "document-open", QStyle.SP_DialogAbortButton: "dialog-cancel",
    QStyle.SP_DialogRetryButton: "view-refresh", QStyle.SP_DialogIgnoreButton: "dialog-cancel",
    QStyle.SP_DialogYesToAllButton: "dialog-ok", QStyle.SP_DialogNoToAllButton: "dialog-cancel",
    QStyle.SP_DialogSaveAllButton: "document-save-all", QStyle.SP_RestoreDefaultsButton: "document-revert",
    QStyle.SP_MessageBoxInformation: "dialog-information", QStyle.SP_MessageBoxWarning: "dialog-warning",
    QStyle.SP_MessageBoxCritical: "dialog-error", QStyle.SP_MessageBoxQuestion: "dialog-question",
}
_icons = {}

# Breeze's sizes where Fusion's differ (the style sheet sets most others)
S = QStyle
METRICS = {
    S.PM_CheckBoxLabelSpacing: 4, S.PM_RadioButtonLabelSpacing: 4, S.PM_MenuHMargin: 4, S.PM_MenuVMargin: 4,
    S.PM_MenuBarItemSpacing: 0, S.PM_SubMenuOverlap: 0, S.PM_MenuButtonIndicator: 20, S.PM_MessageBoxIconSize: 64,
    S.PM_ListViewIconSize: 16, S.PM_HeaderMargin: 6, S.PM_HeaderMarkSize: 10, S.PM_ToolTipLabelFrameWidth: 3,
    S.PM_ToolBarFrameWidth: 0, S.PM_ToolBarItemMargin: 6, S.PM_ToolBarItemSpacing: 0, S.PM_ToolBarSeparatorExtent: 8,
    S.PM_ToolBarExtensionExtent: 28, S.PM_ToolBarHandleExtent: 10, S.PM_DockWidgetFrameWidth: 0,
    S.PM_DockWidgetTitleMargin: 2, S.PM_DockWidgetTitleBarButtonMargin: 6, S.PM_DockWidgetHandleExtent: 8,
    S.PM_TitleBarButtonSize: 16, S.PM_TabCloseIndicatorWidth: 16, S.PM_TabCloseIndicatorHeight: 16,
    S.PM_TabBarTabShiftVertical: 0, S.PM_TabBarBaseHeight: 0, S.PM_SliderTickmarkOffset: 0,
}
MARGINS = (S.PM_LayoutLeftMargin, S.PM_LayoutTopMargin, S.PM_LayoutRightMargin, S.PM_LayoutBottomMargin)
HINTS = {
    S.SH_DialogButtonBox_ButtonsHaveIcons: 1, S.SH_UnderlineShortcut: 0,
    S.SH_FormLayoutFieldGrowthPolicy: 1, S.SH_FormLayoutLabelAlignment: int(Qt.AlignRight.value),
    S.SH_ItemView_ShowDecorationSelected: 0, S.SH_ItemView_ChangeHighlightOnFocus: 0,
    S.SH_Menu_Scrollable: 1, S.SH_Menu_SubMenuPopupDelay: 150, S.SH_Menu_SubMenuSloppyCloseTimeout: 300,
    S.SH_MenuBar_AltKeyNavigation: 0, S.SH_ScrollBar_LeftClickAbsolutePosition: 1,
    S.SH_Slider_SnapToValue: 0, S.SH_Slider_StopMouseOverSlider: 0, S.SH_DockWidget_ButtonsHaveFrame: 0,
    S.SH_TitleBar_AutoRaise: 0, S.SH_ComboBox_Popup: 1,      # (a combo box list opens over the box, the current item on it)
}


def breeze_icon(name):
    """Breeze Dark's icon `name`, every size it comes in, each drawn from its own file (a small
    size is a different drawing, not the big one scaled) - also on a screen of twice the pixels."""
    if name not in _icons:
        ic = QIcon()
        folder = os.path.join(FILES, "icons")
        for size in sorted(os.listdir(folder)):
            f = os.path.join(folder, size, name + ".svg")
            if size.isdigit() and os.path.exists(f):
                with open(f, encoding="utf-8") as fh:  # (as KDE does: their accent is the system's)
                    svg = QSvgRenderer(QByteArray(re.sub(r"(\.ColorScheme-Accent\s*\{\s*color:\s*)#[0-9a-fA-F]+",
                                                         r"\g<1>" + ACCENT, fh.read()).encode()))
                for scale in (1.0, 2.0):
                    pm = QPixmap(int(int(size) * scale), int(int(size) * scale))
                    pm.fill(Qt.transparent)
                    painter = QPainter(pm)
                    svg.render(painter)
                    painter.end()
                    pm.setDevicePixelRatio(scale)
                    ic.addPixmap(pm)
        _icons[name] = ic
    return _icons[name]


SIDES = {QStyle.PE_IndicatorArrowUp: "up", QStyle.PE_IndicatorArrowDown: "down",
         QStyle.PE_IndicatorArrowLeft: "left", QStyle.PE_IndicatorArrowRight: "right"}


def arrow_icon(kind):
    """The chevron arrow<kind>.svg ("-down", "-up", ...)."""
    if kind not in _icons:
        _icons[kind] = QIcon(ARROW + kind + ".svg")
    return _icons[kind]


# hints Fusion answers the same whatever the widget, asked thousands of times while a window's widgets are made
# (SH_Widget_ShareActivation at every setParent): Style asks Fusion once and keeps the answer (test_look checks they are fixed)
FIXED_HINTS = (S.SH_Widget_ShareActivation, S.SH_ScrollBar_Transient, S.SH_ScrollView_FrameOnlyAroundContents)
TAB_SPACE = (S.PM_TabBarTabHSpace, S.PM_TabBarTabVSpace)
INDICATOR = (S.PM_IndicatorWidth, S.PM_IndicatorHeight, S.PM_ExclusiveIndicatorWidth, S.PM_ExclusiveIndicatorHeight)
TAB_SPACES = {"layouts": (24, 8), "pages": (32, 14), "timelines": (28, 10), "docktabs": (18, 14)}
BAR_ELEMENTS = (S.SE_ProgressBarGroove, S.SE_ProgressBarContents, S.SE_ProgressBarLabel)


def _by_id(table):
    """table keyed by id() of its enum members: Qt calls the style tens of thousands of times while widgets are made, and
    looking an enum member up by itself runs Python (enum.Enum.__hash__); id() does not. (A member is one object for
    good: PySide hands the same one every time.)"""
    return {id(k): v for k, v in table.items()}


class Style(QProxyStyle):
    """Fusion, with what Breeze drew differently: its sizes and behaviour (METRICS, HINTS: dialog
    buttons show their icons, shortcuts' letters are not underlined), arrows are chevrons, plain
    frames have no border and a scroll area's is rounded, a line is #404042, a combo box's list
    marks the item under the mouse with a frame, a progress bar is a thin line with its text
    beside it, and the icons are Breeze's. And wheel.Style's (lists scroll by pixels, the panels
    drop without animation, the rubber band): done here, not by inheriting it, so each of Qt's
    calls goes through one layer of Python, not two."""

    def __init__(self):
        super().__init__("Fusion")
        hints = dict(wheel.HINTS)
        hints.update(HINTS)
        if sys.platform == "android":
            hints[S.SH_Menu_SloppySubMenus] = 0   # (a finger makes no moves toward a submenu: the sloppy-close timer shut the submenu 300 ms after a tap)
            # (the keyboard comes at the first tap on a field, not only at a tap on one that has the focus already: a number box took two)
            hints[S.SH_RequestSoftwareInputPanel] = S.RequestSoftwareInputPanel.RSIP_OnMouseClick.value
        base = self.baseStyle()
        for h in FIXED_HINTS:
            hints.setdefault(h, base.styleHint(h))
        self._hints = _by_id(hints)
        self._metrics = _by_id(METRICS)
        self._margins = {id(m) for m in MARGINS}

    def standardIcon(self, which, option=None, widget=None):
        name = ICONS.get(which)
        if name:
            ic = breeze_icon(name)
            if not ic.isNull():
                return ic
        return QProxyStyle.standardIcon(self, which, option, widget)

    def styleHint(self, hint, option=None, widget=None, data=None):
        v = self._hints.get(id(hint))
        if v is not None:
            return v
        if hint is S.SH_Widget_Animation_Duration and wheel.no_drop_animation(widget):
            return 0
        return QProxyStyle.styleHint(self, hint, option, widget, data)

    def pixelMetric(self, metric, option=None, widget=None):
        v = self._metrics.get(id(metric))
        if v is not None:
            return v
        if metric is S.PM_DefaultFrameWidth:
            if isinstance(widget, QFrame):
                return 2 if isinstance(widget, QAbstractScrollArea) else 0
        elif id(metric) in self._margins:              # a window's own margins, or a widget's inside
            return 10 if widget is not None and widget.isWindow() else 6
        elif metric in TAB_SPACE:
            if isinstance(widget, QTabBar):
                wide, tall = TAB_SPACES.get(widget.objectName(), (28, 14))
                return wide if metric is S.PM_TabBarTabHSpace else tall
        elif metric in INDICATOR:
            return motion.BOX
        return QProxyStyle.pixelMetric(self, metric, option, widget)

    def generatedIconPixmap(self, mode, pixmap, option):
        if mode == QIcon.Selected:
            return pixmap                              # (a chosen item's picture stays as it is: no wash of the accent colour over it)
        return QProxyStyle.generatedIconPixmap(self, mode, pixmap, option)

    def polish(self, widget):
        wrapkeep.keep(widget)                         # (first: what is put on it below lives as long as it does)
        QProxyStyle.polish(self, widget)
        if (isinstance(widget, QTreeView) or isinstance(widget, QListWidget) and widget.viewMode() == QListView.ListMode) \
                and widget.objectName() != "settingsCategories":
            widget.setAlternatingRowColors(True)          # (every list: two colours in turn)
        motion.attach(widget)                         # (a push or tool button paints itself from its Fader)
        motion.attach_field(widget)                   # (an input field has its outline drawn over it)
        motion.attach_menubar(widget)                 # (a menu bar's titles are white tabs under the mouse)
        smoothscroll.attach(widget)                   # (the wheel glides)
        motion.attach_bar(widget)                     # (a scroll bar's thumb is drawn over it)
        motion.attach_tabs(widget)                    # (a tab bar moves its tabs' colours)
        motion.attach_toggle(widget)                  # (a check box or radio button moves its indicator)
        bigcombo.watch(widget)                        # (a combo box with many items opens a searchable list with a scroll bar)
        touchsize.polish(widget)                      # (Android: small buttons grow to a finger's size)

    def drawPrimitive(self, element, option, painter, widget=None):
        side = SIDES.get(element)
        if side:                                      # every arrow is Breeze's chevron
            size = min(16, option.rect.width(), option.rect.height())
            r = QRect(0, 0, size, size)
            r.moveCenter(option.rect.center())
            arrow_icon("-" + side).paint(painter, r)
            return
        if element in (QStyle.PE_IndicatorCheckBox, QStyle.PE_IndicatorRadioButton):
            motion.paint_indicator(painter, option, widget, element == QStyle.PE_IndicatorRadioButton)
            return
        QProxyStyle.drawPrimitive(self, element, option, painter, widget)

    def drawControl(self, element, option, painter, widget=None):
        if element == QStyle.CE_MenuBarItem and isinstance(option, QStyleOptionMenuItem):
            return                                    # (the titles are drawn over the bar: motion.Strip)
        if element == QStyle.CE_TabBarTabShape and isinstance(widget, QTabBar):
            motion.paint_tab(painter, option, widget)
            return
        if element == QStyle.CE_TabBarTabLabel and isinstance(widget, QTabBar):
            f = widget.property("kcTabs")
            i = widget.tabAt(option.rect.center())
            hover, sel = f.get(i) if f is not None and i >= 0 else (0.0, 1.0 if option.state & QStyle.State_Selected else 0.0)
            option = QStyleOptionTab(option)
            ink = motion.tab_ink(hover, sel)
            if widget.objectName() == "pages":                    # (the pages: a step brighter at rest)
                ink = motion.mix(QColor("#a8a8a8"), motion.WHITE, max(hover, sel))
            option.palette.setColor(QPalette.WindowText, ink)
            option.palette.setColor(QPalette.ButtonText, ink)
            QProxyStyle.drawControl(self, element, option, painter, widget)
            return
        if element == QStyle.CE_ShapedFrame and option.frameShape in (QFrame.HLine, QFrame.VLine):
            painter.fillRect(QRect(option.rect.x(), option.rect.center().y(), option.rect.width(), 1)
                             if option.frameShape == QFrame.HLine else
                             QRect(option.rect.center().x(), option.rect.y(), 1, option.rect.height()), QColor(FRAME))
            return
        if element == QStyle.CE_ShapedFrame and option.frameShape == QFrame.StyledPanel:
            if isinstance(widget, QAbstractScrollArea):
                painter.save()
                painter.setRenderHint(QPainter.Antialiasing)
                painter.setPen(QColor(FRAME))
                painter.setBrush(Qt.NoBrush)
                painter.drawRect(QRectF(option.rect).adjusted(0.5, 0.5, -0.5, -0.5))
                painter.restore()
            return                                    # a plain QFrame: no border
        if element == QStyle.CE_MenuItem and isinstance(widget, QComboBox) and isinstance(option, QStyleOptionMenuItem):
            # a combo box's list as the menus are: a faint white wash under the mouse, white text (grey at rest), room to the left
            hot = bool(option.state & QStyle.State_Selected)
            if hot:
                painter.fillRect(option.rect, QColor(255, 255, 255, 26))
            option = QStyleOptionMenuItem(option)
            option.state &= ~QStyle.State_Selected
            option.rect = option.rect.adjusted(motion.LIST_PAD, 0, 0, 0)               # (the text, not the wash, moves in)
            ink = QColor("#ffffff") if option.state & QStyle.State_Enabled else QColor(255, 255, 255, 128)
            for role in (QPalette.Text, QPalette.WindowText, QPalette.ButtonText):
                option.palette.setColor(role, ink)
        if element in (QStyle.CE_ProgressBarGroove, QStyle.CE_ProgressBarContents) and self._line(option):
            self._draw_bar(element, option, painter)
            return
        if element == QStyle.CE_ProgressBarLabel and self._line(option):
            if option.textVisible:
                painter.save()
                painter.setPen(option.palette.color(QPalette.WindowText))
                painter.drawText(option.rect, Qt.AlignRight | Qt.AlignVCenter, option.text)
                painter.restore()
            return
        if element is S.CE_RubberBand:
            wheel.draw_rubber_band(option, painter)
            return
        QProxyStyle.drawControl(self, element, option, painter, widget)

    def subElementRect(self, element, option, widget=None):
        if element in BAR_ELEMENTS and self._line(option):
            r = option.rect
            text = option.fontMetrics.horizontalAdvance("100%") + 6 if option.textVisible else 0
            if element == QStyle.SE_ProgressBarLabel:
                return QRect(r.right() - text + 1, r.y(), text, r.height())
            return QRect(r.x(), r.center().y() - 2, r.width() - text - (4 if text else 0), 6)
        return QProxyStyle.subElementRect(self, element, option, widget)

    def sizeFromContents(self, kind, option, size, widget=None):
        contents = size
        size = QProxyStyle.sizeFromContents(self, kind, option, size, widget)
        if kind == QStyle.CT_SpinBox:                 # as tall as a text field: the style sheet
            size.setHeight(contents.height())         # adds the padding and border, not Fusion
        elif kind == QStyle.CT_PushButton and motion.of(widget) is not None:
            tool = widget.objectName() == "tool"          # (what the style sheet's padding was: 4 x 14, an icon button's 3)
            size = QSize(contents.width() + (6 if tool else 28), contents.height() + (6 if tool else 8))
        elif kind == QStyle.CT_ToolButton and motion.of(widget) is not None:
            flat = widget.autoRaise()
            size = QSize(contents.width() + (9 if flat else 19), contents.height() + (9 if flat else 15))
            if isinstance(option, QStyleOptionToolButton) and option.features & QStyleOptionToolButton.HasMenu:
                size.setWidth(size.width() + 14)
        elif kind == QStyle.CT_MenuBarItem:           # room for the slanted tab drawn round the title
            size = QSize(contents.width() + 2 * motion.menu_pad(widget), contents.height() + motion.MENU_VPAD)
        elif kind == QStyle.CT_ItemViewItem:            # Breeze's rows are 3 px roomier all round
            size = size.grownBy(QMargins(3, 3, 3, 3))
        elif kind == QStyle.CT_MenuItem and not isinstance(widget, QMenu) \
                and option.menuItemType != QStyleOptionMenuItem.Separator:
            size.setHeight(size.height() + 6)         # a combo box's list
        return touchsize.grown(kind, option, size, widget)    # (Android: big enough for a finger)

    @staticmethod
    def _line(option):
        """A horizontal progress bar that is not busy (Fusion draws a busy one)."""
        return (isinstance(option, QStyleOptionProgressBar) and option.state & QStyle.State_Horizontal
                and option.maximum > option.minimum)

    @staticmethod
    def _draw_bar(element, option, painter):
        r = QRectF(option.rect)
        if element == QStyle.CE_ProgressBarContents:
            part = (option.progress - option.minimum) / (option.maximum - option.minimum)
            part = min(max(part, 0.0), 1.0)
            if part <= 0:
                return
            w = r.width() * part
            r = QRectF(r.right() - w, r.y(), w, r.height()) if option.invertedAppearance else QRectF(r.x(), r.y(), w, r.height())
            colour = QColor(ACCENT)
        else:
            colour = QColor("#353537")
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(colour)
        painter.drawRoundedRect(r, 3, 3)
        painter.restore()


def set_sheet(widget, sheet):
    """widget.setStyleSheet(sheet) when it is another one. Qt does not look: the same sheet again polishes the widget again
    (its metrics and sizes asked of the style, a few dozen calls into Python), and the panels show their values - a colour
    button's colour among them - at every frame of a scrub and every edit."""
    if widget.styleSheet() != sheet:
        widget.setStyleSheet(sheet)


_sheet_for = None                     # the app whose style sheet apply(sheet=False) left for finish()
_sheet_in_use = None                  # the style sheet the application has now


def restyle(app):
    """A theme put in use: the palette, the style sheet and the icons drawn in the accent colour, again."""
    _icons.clear()
    app.setPalette(palette())
    sheet = style_sheet()
    if sheet != _sheet_in_use or app.styleSheet() != sheet:      # (the same sheet again re-styles every widget: two seconds)
        set_app_sheet(app, sheet)
    for w in app.allWidgets():
        w.update()


def set_app_sheet(app, sheet):
    global _sheet_in_use
    _sheet_in_use = sheet
    app.setStyleSheet(sheet)


theme.bind(__name__, ACCENT="accent", FRAME="frame", BAR="bar")


def finish():
    """The style sheet apply(sheet=False) left out, once the main window's widgets are built: with a style sheet on the
    application, Qt styles a widget and all in it again each time it is moved into another parent, which building the
    panels does over and over (half a second of the start). Nothing to do when there is none waiting."""
    global _sheet_for
    app, _sheet_for = _sheet_for, None
    if app is not None:
        set_app_sheet(app, style_sheet())


def apply(app, sheet=True):
    """Give `app` the look: the style, KDE's colours with the system's accent colour, the style
    sheet (and dark title bars). sheet False: the style sheet waits for finish()."""
    global _sheet_for
    gc.collect()                      # (dead widgets still waiting for the collector must not go while the style changes under them)
    theme.set_system_accent(system_accent(app.palette()))
    _icons.clear()
    app.setStyle(Style())
    app.setPalette(palette())
    hints = QGuiApplication.styleHints()
    if hasattr(hints, "setColorScheme"):                  # Qt 6.8 on: Windows' title bars go dark
        hints.setColorScheme(Qt.ColorScheme.Dark)
    _sheet_for = app
    if sheet:
        finish()
    ctrlwheel.install()                                   # (Ctrl + the wheel over a value changes it)
    dragkeys.install()                                    # (Shift, Ctrl, Alt in the middle of a drag count at once)
    spindrag.install()                                    # (a drag up / down on any number box changes it)
    branchdrag.install()                                  # (a drag from a tree's arrow opens / closes every row passed)
